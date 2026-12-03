/**
 * BodyIntent — 有意识的身体控制（意图层 + 身体自检）
 *
 * 解决"她为什么动、什么时候动"：
 *   - 每 ~300ms 评估一次候选意图（看你/移开思考/点头/换重心/安抚/静止）
 *   - 用语境 × 情绪活跃度 × 新鲜度 × 身体可用性打分，静止也是正式候选
 *   - 执行仍走 BodyController，保持与预设动作、说话手势的仲裁一致
 *   - 身体自检：最近碰撞或手臂被占用时，自动回避大幅动作
 *
 * 只做决策，不直接写骨骼；渲染层仍是 scene.js。
 */
(function (global) {
  // 情绪 → 整体活跃度（"随情绪变化"的总开关）
  const MOOD_ACTIVITY = {
    happy: 1.35, cheer: 1.3, excited: 1.3, surprised: 1.2,
    sad: 0.45, angry: 0.85, relaxed: 0.7,
    shy: 0.6, embarrassed: 0.6, thinking: 0.9,
    neutral: 1.0,
  };

  // 预设动作型意图（时长用于占用与停顿）
  const ACTIONS = {
    nod:       { dur: 900 },
    shake:     { dur: 1000 },
    tilt_head: { dur: 1400 },
    think:     { dur: 2200 },
    shy:       { dur: 2200 },
  };

  // 姿态型意图（走 Proprioception 的高层意图，平滑且可回正）
  const POSTURES = {
    look_away:       { lean: 0.04, twist: 0.05, headYaw: 0.42, headPitch: -0.10, dur: 2000 },
    look_away_think: { lean: 0.10, twist: 0.10, headYaw: 0.50, headPitch: -0.18, dur: 2400 },
    shift_weight:    { lean: 0.03, twist: 0.28, headYaw: 0.06, headPitch: 0.02, dur: 3600 },
  };

  let _enabled = true;
  let _nextEval = 0;
  let _busyUntil = 0;
  let _postureUntil = 0;
  let _lastPick = '';
  const _lastAt = new Map();

  const nowMs = () => performance.now();

  function _mood() {
    try { return (global.getMood && global.getMood()) || 'neutral'; } catch (e) { return 'neutral'; }
  }
  function _vs() { return global.__echoVS || 'off'; }
  function _voice() {
    try { return (global.getVoiceIntensity && global.getVoiceIntensity()) || 0; } catch (e) { return 0; }
  }
  function _armsFree() {
    return !global.BodyController || global.BodyController.owner('arms') === 'base';
  }
  function _headFree() {
    return !global.BodyController || global.BodyController.owner('head') === 'reflex';
  }
  function _collisionRecent() {
    try {
      const c = global.Proprioception && global.Proprioception.getCollision && global.Proprioception.getCollision();
      return !!(c && c.active && (Date.now() - (c.at || 0) < 2500));
    } catch (e) { return false; }
  }

  /** 候选意图打分：分数即"此刻做这件事的理由强度" */
  function _scores(now) {
    const mood = _mood();
    const vs = _vs();
    const listening = vs === 'listening';
    const thinking = vs === 'thinking';
    const speaking = vs === 'speaking' || _voice() > 0.1;
    const act = MOOD_ACTIVITY[mood] ?? 1;

    const s = {
      still: 0.70,
      shift_weight: 0.42 * act,
      look_away: 0.22,
      look_away_think: 0,
      nod: 0.10 * act,
      tilt_head: 0.14 * act,
      think: 0,
      shy: 0,
      shake: 0,
    };

    if (listening) {
      s.still *= 0.55;
      s.nod += 0.55 * act;
      s.tilt_head += 0.45 * act;
      s.look_away *= 0.3;
    }
    if (thinking) {
      s.still *= 0.5;
      s.look_away_think += 0.90;
      s.think += 0.30;
      s.nod *= 0.2;
    }
    if (speaking) {
      s.nod *= 0.3;
      s.tilt_head *= 0.35;
      s.shift_weight *= 0.6;
      s.look_away_think = 0;
      s.think = 0;
    }
    if (!listening && !thinking && !speaking) {
      // 独处时更偏向换重心/看别处/歪头，点头留给交流语境
      s.nod += 0.06 * act;
      s.tilt_head += 0.20 * act;
      s.look_away += 0.12;
    }

    if (mood === 'happy' || mood === 'cheer' || mood === 'excited') s.nod += 0.45;
    if (mood === 'sad') { s.look_away += 0.45; s.nod *= 0.4; s.shift_weight *= 0.5; }
    if (mood === 'shy' || mood === 'embarrassed') { s.shy += 0.35; s.tilt_head += 0.20; }
    if (mood === 'angry') { s.shake += 0.25; s.nod *= 0.5; }
    if (mood === 'thinking') { s.look_away_think += 0.45; }

    // 身体自检：最近发生碰撞 → 回避涉及手臂的大幅动作
    if (_collisionRecent()) { s.think = 0; s.shy = 0; s.nod *= 0.5; }
    // 手臂被动作占用 → 只保留头部/躯干/静止
    if (!_armsFree()) { s.think = 0; s.shy = 0; s.shake = 0; s.nod = 0; }
    // 头被摄像头交互或动作占用 → 只保留躯干/静止
    if (!_headFree()) { s.nod = 0; s.tilt_head = 0; s.look_away = 0; s.look_away_think = 0; }

    // 新鲜度：同类动作冷却，避免反复做同一个动作
    for (const id of Object.keys(s)) {
      if (id === 'still') continue;
      const gap = (id === 'nod' || id === 'tilt_head') ? 6000 : 12000;
      if (now - (_lastAt.get(id) || 0) < gap) s[id] = 0;
    }
    // 刚动过 → 提高"静止"权重，让动作之间有呼吸
    if (now - (_lastAt.get(_lastPick) || 0) < 2500) s.still += 0.3;

    return s;
  }

  function _execute(id, now) {
    if (id === 'still') {
      _busyUntil = now + 2200 + Math.random() * 2600;
      return true;
    }
    if (POSTURES[id]) {
      const p = POSTURES[id];
      const sign = Math.random() < 0.5 ? -1 : 1;
      const headFree = _headFree();   // 头部被摄像头/动作占用时，姿态意图不写头部
      if (global.setBodyIntent) {
        global.setBodyIntent({
          lean: p.lean,
          twist: p.twist * sign,
          headYaw: headFree ? p.headYaw * sign : 0,
          headPitch: headFree ? p.headPitch : 0,
        });
      }
      _postureUntil = now + p.dur;
      _busyUntil = now + p.dur + 400;
      return true;
    }
    const a = ACTIONS[id];
    if (!a || !global.BodyController) return false;
    // 与说话手势/对话动作共用头部手势闸门；意图层权重最低，主动让位
    if (global.headGestureGate && !global.headGestureGate(id, 6000, 1)) return false;
    const ok = global.BodyController.request(id, {
      layer: 'emotion', priority: 2, source: 'body-intent',
    });
    if (ok) {
      _busyUntil = now + a.dur + 600 + Math.random() * 800;
      return true;
    }
    return false;
  }

  function _clearPosture() {
    if (!_postureUntil || nowMs() < _postureUntil) return;
    _postureUntil = 0;
    if (global.setBodyIntent) global.setBodyIntent({ lean: 0, twist: 0, headYaw: 0, headPitch: 0 });
  }

  function update() {
    if (!_enabled || !global.__echoAvatarReady) return;
    const now = nowMs();
    _clearPosture();
    if (now < _nextEval) return;
    _nextEval = now + 260 + Math.random() * 260;
    if (now < _busyUntil) return;
    // 任何预设动作在播时都不打断（含纯头部动作）
    if (global.BodyController && global.BodyController.current && global.BodyController.current()) return;
    if (!_armsFree()) return;

    const s = _scores(now);
    let best = 'still', bestScore = -1;
    for (const id of Object.keys(s)) {
      const sc = s[id] * (0.85 + Math.random() * 0.3);   // 轻微随机，避免呆板
      if (sc > bestScore) { bestScore = sc; best = id; }
    }
    if (bestScore <= 0) return;
    if (_execute(best, now)) {
      _lastPick = best;
      _lastAt.set(best, now);
      if (best !== 'still') {
        console.log('[BodyIntent]', best, 'score=' + bestScore.toFixed(2), 'mood=' + _mood());
      }
    }
  }

  global.BodyIntent = {
    update,
    enable(v) { _enabled = !!v; },
    stats() {
      return {
        enabled: _enabled,
        lastPick: _lastPick,
        busyUntil: _busyUntil,
        postureUntil: _postureUntil,
        last: Object.fromEntries(_lastAt),
        mood: _mood(),
        vs: _vs(),
        collisionRecent: _collisionRecent(),
        armsFree: _armsFree(),
        headFree: _headFree(),
      };
    },
  };
})(typeof window !== 'undefined' ? window : globalThis);
