/**
 * Proprioception — 本体感觉（P3.3）
 *
 * 解决"她不知道自己手在哪"：把关键关节状态定时回传，并提供少量高层姿态意图，
 * 上层（LLM / 交互）只给意图，不需要关心骨骼欧拉角。
 *
 * 职责边界：
 *   applyIntent(t)     意图 → 骨骼偏移（在 PoseSystem 之后、预设动作之前，被动作覆盖属于预期）
 *   tick(t)            关节限位（所有写入之后）+ 每 100ms 采样一次
 *   reportCollision()  接收 scene.js 自碰撞检测结果，只记录，不改姿态
 *
 * 限位是安全网：范围按"正常动作不触发"设定，只拦截 NaN / 发散 / 极端角度，不参与动作塑形。
 */
(function (global) {
  const SAMPLE_INTERVAL_MS = 100;

  // 关节安全限位（弧度，绝对范围）。数值刻意放宽，避免改变既有动作观感。
  const LIMITS = {
    head:         { x: [-0.8, 0.8],  y: [-1.2, 1.2],  z: [-0.7, 0.7] },
    neck:         { x: [-0.6, 0.6],  y: [-0.8, 0.8],  z: [-0.5, 0.5] },
    spine:        { x: [-0.5, 0.5],  y: [-0.6, 0.6],  z: [-0.4, 0.4] },
    chest:        { x: [-0.5, 0.5],  y: [-0.6, 0.6],  z: [-0.4, 0.4] },
    hips:         { x: [-0.5, 0.5],  y: [-0.5, 0.5],  z: [-0.4, 0.4] },
    leftArm:      { x: [-2.6, 2.6],  y: [-2.6, 2.6],  z: [-2.9, 2.9] },
    rightArm:     { x: [-2.6, 2.6],  y: [-2.6, 2.6],  z: [-2.9, 2.9] },
    leftForeArm:  { x: [-1.6, 1.6],  y: [-2.4, 2.4],  z: [-1.2, 1.2] },
    rightForeArm: { x: [-1.6, 1.6],  y: [-2.4, 2.4],  z: [-1.2, 1.2] },
    leftHand:     { x: [-1.2, 1.2],  y: [-1.2, 1.2],  z: [-1.2, 1.2] },
    rightHand:    { x: [-1.2, 1.2],  y: [-1.2, 1.2],  z: [-1.2, 1.2] },
    leftUpLeg:    { x: [-2.0, 2.0],  y: [-0.6, 0.6],  z: [-0.8, 0.8] },
    rightUpLeg:   { x: [-2.0, 2.0],  y: [-0.6, 0.6],  z: [-0.8, 0.8] },
    leftLeg:      { x: [-0.2, 2.2],  y: [-0.2, 0.2],  z: [-0.2, 0.2] },
    rightLeg:     { x: [-0.2, 2.2],  y: [-0.2, 0.2],  z: [-0.2, 0.2] },
  };

  // 高层意图参数：LLM 只出这 4 个目标角（-1 ~ 1 归一化）
  //   lean      + 前倾 / - 后靠
  //   twist     + 躯干回转（左）/ -（右）
  //   headYaw   + 头转向（左）/ -（右）
  //   headPitch + 低头 / - 抬头
  const INTENT_RANGE = {
    lean:      { min: -1, max: 1 },
    twist:     { min: -1, max: 1 },
    headYaw:   { min: -1, max: 1 },
    headPitch: { min: -1, max: 1 },
  };
  const INTENT_ANGLE = { lean: 0.20, twist: 0.22, headYaw: 0.45, headPitch: 0.30 };
  const INTENT_SMOOTH_RATE = 6;   // 指数收敛速率，越大越快

  let _getBones = null;
  let _prevT = 0;
  let _lastSampleMs = 0;
  let _clampedLast = 0;
  let _snapshot = null;

  const _intent = { lean: 0, twist: 0, headYaw: 0, headPitch: 0 };
  const _intentCurrent = { lean: 0, twist: 0, headYaw: 0, headPitch: 0 };

  const _collision = {
    active: false,
    at: 0,
    sides: { left: [], right: [] },
  };

  function _bones() {
    return _getBones ? _getBones() : null;
  }

  function _round(v) {
    return Number.isFinite(v) ? Math.round(v * 1000) / 1000 : 0;
  }

  function init(hooks) {
    _getBones = hooks && typeof hooks.getBones === 'function' ? hooks.getBones : null;
    _prevT = 0;
    _lastSampleMs = 0;
    _clampedLast = 0;
    _snapshot = null;
  }

  // ── 姿态意图 ──────────────────────────────────────────────

  function setIntent(patch) {
    if (patch && typeof patch === 'object') {
      for (const key of Object.keys(_intent)) {
        const v = patch[key];
        if (typeof v !== 'number' || !Number.isFinite(v)) continue;
        const r = INTENT_RANGE[key];
        _intent[key] = Math.max(r.min, Math.min(r.max, v));
      }
    }
    return getIntent();
  }

  function getIntent() {
    return {
      target: Object.assign({}, _intent),
      current: Object.assign({}, _intentCurrent),
    };
  }

  function _hasIntent() {
    for (const key of Object.keys(_intentCurrent)) {
      if (Math.abs(_intentCurrent[key]) > 0.001) return true;
    }
    return false;
  }

  /** 意图 → 骨骼偏移；全零时完全不写骨骼，保证零视觉回归 */
  function applyIntent(t) {
    const b = _bones();
    if (!b) return;
    const dt = Math.min(Math.max(t - _prevT, 0), 0.1);
    _prevT = t;
    const k = 1 - Math.exp(-INTENT_SMOOTH_RATE * dt);
    for (const key of Object.keys(_intentCurrent)) {
      _intentCurrent[key] += (_intent[key] - _intentCurrent[key]) * k;
    }
    if (!_hasIntent()) return;

    const lean = _intentCurrent.lean * INTENT_ANGLE.lean;
    const twist = _intentCurrent.twist * INTENT_ANGLE.twist;
    const hy = _intentCurrent.headYaw * INTENT_ANGLE.headYaw;
    const hp = _intentCurrent.headPitch * INTENT_ANGLE.headPitch;

    // 躯干分担：髋 30% / 脊柱 50% / 胸 20%，动作播放时会被预设动作覆盖（预期行为）
    if (b.hips) { b.hips.rotation.x += lean * 0.3; b.hips.rotation.y += twist * 0.3; }
    if (b.spine) { b.spine.rotation.x += lean * 0.5; b.spine.rotation.y += twist * 0.4; }
    if (b.chest) { b.chest.rotation.x += lean * 0.2; b.chest.rotation.y += twist * 0.3; }
    if (b.head) { b.head.rotation.y += hy; b.head.rotation.x += hp; }
    if (b.neck) {
      b.neck.rotation.y += hy * 0.25;
      b.neck.rotation.x += hp * 0.2;
    }
  }

  // ── 关节限位 ──────────────────────────────────────────────

  /** 把关键骨骼欧拉角夹进安全范围，返回本帧被修正的分量数 */
  function applyLimits() {
    const b = _bones();
    if (!b) return 0;
    let clamped = 0;
    for (const name of Object.keys(LIMITS)) {
      const bone = b[name];
      if (!bone || !bone.rotation) continue;
      const lim = LIMITS[name];
      for (const axis of ['x', 'y', 'z']) {
        const v = bone.rotation[axis];
        if (!Number.isFinite(v)) {
          bone.rotation[axis] = 0;
          clamped++;
          continue;
        }
        const lo = lim[axis][0], hi = lim[axis][1];
        if (v < lo) { bone.rotation[axis] = lo; clamped++; }
        else if (v > hi) { bone.rotation[axis] = hi; clamped++; }
      }
    }
    _clampedLast = clamped;
    return clamped;
  }

  // ── 状态采样（每 100ms）────────────────────────────────────

  function _worldPos(bone) {
    if (!bone) return null;
    bone.updateWorldMatrix(true, false);
    const e = bone.matrixWorld.elements;
    return { x: _round(e[12]), y: _round(e[13]), z: _round(e[14]) };
  }

  function sample() {
    const b = _bones();
    if (!b) return null;
    const joints = {};
    for (const name of Object.keys(LIMITS)) {
      const bone = b[name];
      if (!bone || !bone.rotation) continue;
      joints[name] = {
        x: _round(bone.rotation.x),
        y: _round(bone.rotation.y),
        z: _round(bone.rotation.z),
      };
    }
    _snapshot = {
      at: Date.now(),
      intervalMs: SAMPLE_INTERVAL_MS,
      joints,
      hands: {
        left: _worldPos(b.leftHand),
        right: _worldPos(b.rightHand),
      },
      intent: getIntent(),
      collisions: getCollision(),
      clamped: _clampedLast,
    };
    return _snapshot;
  }

  /** 每帧调用（放在所有骨骼写入之后） */
  function tick(t) {
    applyLimits();
    const now = performance.now();
    if (now - _lastSampleMs >= SAMPLE_INTERVAL_MS) {
      _lastSampleMs = now;
      sample();
    }
  }

  // ── 自碰撞状态回传 ────────────────────────────────────────

  function reportCollision(side, hits) {
    if (side !== 'left' && side !== 'right') return;
    _collision.sides[side] = Array.isArray(hits) ? hits.slice(0, 4) : [];
    _collision.active = !!(_collision.sides.left.length || _collision.sides.right.length);
    if (_collision.active) _collision.at = Date.now();
  }

  function getCollision() {
    return {
      active: _collision.active,
      at: _collision.at,
      sides: {
        left: _collision.sides.left.slice(),
        right: _collision.sides.right.slice(),
      },
    };
  }

  function stats() {
    if (!_snapshot) {
      return {
        at: 0,
        intervalMs: SAMPLE_INTERVAL_MS,
        joints: {},
        hands: { left: null, right: null },
        intent: getIntent(),
        collisions: getCollision(),
        clamped: 0,
      };
    }
    return JSON.parse(JSON.stringify(_snapshot));
  }

  global.Proprioception = {
    init,
    setIntent,
    getIntent,
    applyIntent,
    applyLimits,
    tick,
    sample,
    reportCollision,
    getCollision,
    stats,
    LIMITS,
    INTENT_ANGLE,
  };

  // 方便控制台 / 上层直接调用
  global.setBodyIntent = patch => global.Proprioception.setIntent(patch);
  global.getBodyIntent = () => global.Proprioception.getIntent();
})(typeof window !== 'undefined' ? window : globalThis);
