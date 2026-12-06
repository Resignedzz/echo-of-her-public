/* Perception —— 统一感知层
 *
 * 职责：把文本 / 语音 / 人脸 / 动作的原始检测结果统一成 Observation，
 *      再按"来源可靠性 × 信号置信度 × 质量 × 样本支持 × 新鲜度"融合成
 *      带不确定度的 PerceptionState。策略层只消费 snapshot()。
 *
 * 设计约束：
 *  - 只输出证据与不确定度，不直接向用户宣布"你是什么情绪"；
 *  - 文本是强证据，语音/人脸是弱证据；
 *  - 动作事件是上下文，不参与情绪向量融合；
 *  - 全部本地计算。
 */
(function (global) {
  'use strict';

  const VERSION = 1;

  const CFG = {
    // 各来源新鲜度半衰期 / 默认有效期
    halfLifeMs: { text: 12000, voice: 15000, face: 6000 },
    ttlMs:      { text: 12000, voice: 15000, face: 6000, action: 10000 },
    // 来源可靠性先验（长期可被 feedback 校准）
    reliability: { text: 0.85, voice: 0.45, face: 0.55 },
    // 样本支持度满值：文本字数 / 语音秒数 / 人脸帧数
    supportFull: { text: 6, voice: 1.5, face: 12 },
    weightGamma: 1.5,       // 强证据加权，弱证据进一步压低
    qualityMin: 0.35,       // 低于此质量直接丢弃
    conflictValence: 0.25,  // 正负效价都超过该值 → 判定冲突
    labelMargin: 0.12,      // 最高与次高标签差不足 → 不确定
    neutralDiscount: 0.6,   // neutral 是默认态，投票时降权
    dwellMs: 1500,          // 标签切换最小驻留
    negativeDwellMs: 2500,  // 负性情绪更谨慎
    negativeConfMin: 0.50,  // 负性标签要求的最低融合置信度
    switchMargin: 0.08,     // 切换时至少领先旧标签多少
    lowConfidence: 0.45,
  };

  const NEGATIVE = new Set(['sad', 'angry', 'fear', 'fearful', 'disgust', 'embarrassed']);
  const REL_KEY = 'eoh_perception_reliability_v1';
  const PRIOR = { text: { a: 8, b: 2 }, voice: { a: 4, b: 6 }, face: { a: 5, b: 5 } };

  const clamp = (x, lo, hi) => Math.max(lo, Math.min(hi, x));
  const round = (x, n = 3) => {
    const p = Math.pow(10, n);
    return Math.round((Number(x) || 0) * p) / p;
  };

  // ── 状态 ──────────────────────────────────────────────
  let _obs = { text: null, voice: null, face: null };
  let _actions = [];
  let _context = { inConversation: true, quietHours: false, lastUserMsgAgeMs: null };
  let _dominant = null;
  let _dominantSince = 0;
  let _now = () => Date.now();
  let _rel = _loadReliability();

  function _loadReliability() {
    try {
      const raw = global.localStorage && global.localStorage.getItem(REL_KEY);
      if (raw) {
        const o = JSON.parse(raw);
        if (o && o.text && o.voice && o.face) return o;
      }
    } catch (e) {}
    return JSON.parse(JSON.stringify(PRIOR));
  }

  function _saveReliability() {
    try {
      if (global.localStorage) global.localStorage.setItem(REL_KEY, JSON.stringify(_rel));
    } catch (e) {}
  }

  function reliability() {
    const out = {};
    for (const s of ['text', 'voice', 'face']) {
      const r = _rel[s] || PRIOR[s];
      out[s] = round(clamp(r.a / Math.max(1, r.a + r.b), 0.2, 0.95), 3);
    }
    return out;
  }

  // ── 观测 ──────────────────────────────────────────────
  function _normalizeScores(scores, label) {
    const out = {};
    if (scores && typeof scores === 'object') {
      for (const k of Object.keys(scores)) {
        const v = Number(scores[k]);
        if (Number.isFinite(v) && v > 0) out[k] = v;
      }
    }
    if (!Object.keys(out).length && label) out[label] = 1;
    return out;
  }

  function ingest(obs) {
    if (!obs || !obs.source) return null;
    const src = obs.source;
    if (src === 'action') return ingestAction(obs);
    if (!Object.prototype.hasOwnProperty.call(CFG.halfLifeMs, src)) return null;

    const now = _now();
    const ts = Number.isFinite(obs.ts) ? obs.ts : now;
    const va = obs.va || {};
    const o = {
      id: obs.id || (src + '_' + now + '_' + Math.random().toString(36).slice(2, 7)),
      source: src,
      ts,
      ttlMs: obs.ttlMs || CFG.ttlMs[src],
      va: {
        valence: clamp(Number(va.valence) || 0, -1, 1),
        arousal: clamp(Number(va.arousal) || 0, 0, 1),
      },
      label: obs.label || null,
      labelScores: _normalizeScores(obs.labelScores, obs.label),
      signalConfidence: clamp(Number(obs.signalConfidence) || 0, 0, 1),
      quality: clamp(obs.quality == null ? 1 : Number(obs.quality), 0, 1),
      support: obs.support || {},
      evidence: obs.evidence || {},
      profileId: obs.profileId || 'default',
    };
    _obs[src] = o;
    return o;
  }

  function ingestText(o) { return ingest(Object.assign({}, o, { source: 'text' })); }
  function ingestVoice(o) { return ingest(Object.assign({}, o, { source: 'voice' })); }
  function ingestFace(o) { return ingest(Object.assign({}, o, { source: 'face' })); }

  function ingestAction(evt) {
    const now = _now();
    const e = {
      type: (evt && evt.type) || 'unknown',
      ts: Number.isFinite(evt && evt.ts) ? evt.ts : now,
      ttlMs: (evt && evt.ttlMs) || CFG.ttlMs.action,
      confidence: clamp(Number(evt && evt.confidence) || 0.7, 0, 1),
      source: (evt && evt.source) || 'pose',
    };
    _actions.push(e);
    _actions = _actions.filter(x => now - x.ts <= x.ttlMs);
    return e;
  }

  // ── 单条观测评估 ──────────────────────────────────────
  function _supportFactor(o) {
    const s = o.support || {};
    if (Number.isFinite(s.norm)) return clamp(s.norm, 0, 1);
    let n = 0;
    if (Number.isFinite(s.samples)) n = s.samples;
    else if (Number.isFinite(s.durationMs)) n = s.durationMs / 1000;
    const full = CFG.supportFull[o.source] || 1;
    return Math.min(1, 0.3 + 0.7 * Math.min(1, n / full));
  }

  function _evaluate(o, now) {
    const age = Math.max(0, now - o.ts);
    const expired = age > o.ttlMs;
    const quality = o.quality;
    const freshness = Math.pow(0.5, age / CFG.halfLifeMs[o.source]);
    const support = _supportFactor(o);
    const rel = reliability()[o.source];
    const conf = clamp(rel * o.signalConfidence * quality * support * freshness, 0, 1);
    const weight = Math.pow(conf, CFG.weightGamma);
    const valid = !expired && quality >= CFG.qualityMin && conf > 0.02;
    let reason = null;
    if (!valid) reason = expired ? 'expired' : (quality < CFG.qualityMin ? 'low_quality' : 'weak');
    return { obs: o, age, expired, quality, freshness, support, rel, conf, weight, valid, reason };
  }

  // ── 标签聚合与驻留 ────────────────────────────────────
  function _labelScores(evals) {
    const scores = {};
    let wsum = 0;
    for (const ev of evals) {
      for (const k of Object.keys(ev.obs.labelScores)) {
        // 语音/人脸的 neutral 表示"没有表达"，是缺失证据，不参与 neutral 投票
        if (k === 'neutral' && ev.obs.source !== 'text') continue;
        scores[k] = (scores[k] || 0) + ev.weight * ev.obs.labelScores[k];
      }
      wsum += ev.weight;
    }
    if (wsum <= 0) return {};
    for (const k of Object.keys(scores)) {
      scores[k] = scores[k] / wsum;
      if (k === 'neutral') scores[k] *= CFG.neutralDiscount;
    }
    return scores;
  }

  function _updateDominant(scores, confidence, now, evals) {
    const entries = Object.entries(scores).sort((a, b) => b[1] - a[1]);
    if (!entries.length) return null;
    const topLabel = entries[0][0];
    const topScore = entries[0][1];
    const second = entries[1] ? entries[1][1] : 0;
    if (topScore - second < CFG.labelMargin) return _dominant;

    // 首次获得结论：直接采用（文本往往是一句话给出明确信号）
    if (!_dominant) {
      _dominant = topLabel;
      _dominantSince = now;
      return _dominant;
    }
    if (topLabel === _dominant) return _dominant;

    // 强文本是离散事件，语义明确，立即切换；驻留只约束连续信号（人脸/语音）
    const strongText = (evals || []).some(ev =>
      ev.obs.source === 'text' &&
      ev.obs.label === topLabel &&
      ev.obs.signalConfidence >= 0.5 &&
      ev.obs.quality >= CFG.qualityMin
    );

    // 切换：当前标签已稳定一段时间才允许，负性情绪更谨慎
    const dwell = NEGATIVE.has(topLabel) ? CFG.negativeDwellMs : CFG.dwellMs;
    if (now - _dominantSince < dwell && !strongText) return _dominant;
    if (NEGATIVE.has(topLabel) && confidence < CFG.negativeConfMin && !strongText) return _dominant;
    const prevScore = scores[_dominant] || 0;
    if (topScore - prevScore < CFG.switchMargin) return _dominant;

    _dominant = topLabel;
    _dominantSince = now;
    return _dominant;
  }

  // ── 快照 ──────────────────────────────────────────────
  function snapshot() {
    const now = _now();
    const evals = [];
    const sources = {};

    for (const src of ['text', 'voice', 'face']) {
      const o = _obs[src];
      if (!o) {
        sources[src] = { present: false, reason: 'none' };
        continue;
      }
      const ev = _evaluate(o, now);
      sources[src] = ev.valid
        ? {
            present: true,
            va: { valence: round(o.va.valence), arousal: round(o.va.arousal) },
            confidence: round(ev.conf),
            label: o.label,
            quality: round(o.quality),
            ageMs: Math.round(ev.age),
          }
        : { present: false, reason: ev.reason, ageMs: Math.round(ev.age) };
      if (ev.valid) evals.push(ev);
    }

    _actions = _actions.filter(x => now - x.ts <= x.ttlMs);
    sources.action = _actions.length
      ? {
          present: true,
          events: _actions.map(x => x.type),
          confidence: round(Math.max.apply(null, _actions.map(x => x.confidence))),
        }
      : { present: false, reason: 'none' };

    let valence = 0, arousal = 0, wsum = 0, coverage = 1, freshness = 0, wstd = 0;
    if (evals.length) {
      for (const ev of evals) {
        const v = ev.obs.va.valence;
        const a = ev.obs.va.arousal;
        valence += ev.weight * v;
        arousal += ev.weight * a;
        wsum += ev.weight;
        coverage *= (1 - ev.conf);
        freshness += ev.weight * ev.freshness;
      }
      valence /= wsum;
      arousal /= wsum;
      coverage = 1 - coverage;
      freshness /= wsum;
      let variance = 0;
      for (const ev of evals) {
        const d = ev.obs.va.valence - valence;
        variance += ev.weight * d * d;
      }
      wstd = Math.sqrt(variance / wsum);
    }

    const agreement = wsum > 0 ? clamp(1 - wstd, 0, 1) : 0;
    const confidence = wsum > 0 ? clamp(coverage * (0.5 + 0.5 * agreement), 0, 1) : 0;

    const valenceList = evals.map(ev => ev.obs.va.valence);
    const conflict = valenceList.length >= 2 &&
      Math.max.apply(null, valenceList) > CFG.conflictValence &&
      Math.min.apply(null, valenceList) < -CFG.conflictValence;

    const scores = _labelScores(evals);
    let dominant = conflict ? null : _updateDominant(scores, confidence, now, evals);
    if (!evals.length) {
      _dominant = null;
      _dominantSince = 0;
      dominant = null;
    }

    const top = Object.entries(scores).sort((a, b) => b[1] - a[1])[0];
    const dominantConfidence = (dominant && top) ? round(top[1]) : null;

    return {
      version: VERSION,
      ts: now,
      valence: round(valence),
      arousal: round(arousal),
      confidence: round(confidence),
      dominant: dominant || null,
      dominantConfidence,
      uncertainty: {
        coverage: round(coverage),
        agreement: round(agreement),
        conflict,
        freshness: round(freshness),
      },
      sources,
      flags: {
        lowConfidence: confidence < CFG.lowConfidence,
        conflicting: conflict,
        stale: evals.length === 0 || freshness < 0.3,
        calibrated: !!(global.EmotionProfile &&
          (global.EmotionProfile.faceReady && global.EmotionProfile.faceReady() ||
           global.EmotionProfile.voiceReady && global.EmotionProfile.voiceReady())),
      },
      context: {
        inConversation: !!_context.inConversation,
        quietHours: !!_context.quietHours,
        lastUserMsgAgeMs: _context.lastUserMsgAgeMs,
      },
    };
  }

  // ── 用户纠正 → 来源可靠性在线校准 ─────────────────────
  function feedback(correctLabel) {
    if (!correctLabel) return reliability();
    const now = _now();
    let touched = false;
    for (const src of ['text', 'voice', 'face']) {
      const o = _obs[src];
      if (!o || !o.label) continue;
      const ev = _evaluate(o, now);
      if (!ev.valid) continue;
      if (o.label === correctLabel) _rel[src].a += 1;
      else _rel[src].b += 1;
      touched = true;
    }
    if (touched) _saveReliability();
    return reliability();
  }

  function setContext(patch) {
    Object.assign(_context, patch || {});
  }

  /** 清除单个来源（用于本轮没有该来源证据时，避免上一轮残留） */
  function clear(source) {
    if (!source) {
      _obs = { text: null, voice: null, face: null };
      _actions = [];
      _dominant = null;
      _dominantSince = 0;
      return;
    }
    if (source === 'action') { _actions = []; return; }
    if (Object.prototype.hasOwnProperty.call(_obs, source)) _obs[source] = null;
  }

  function reset() {
    _obs = { text: null, voice: null, face: null };
    _actions = [];
    _context = { inConversation: true, quietHours: false, lastUserMsgAgeMs: null };
    _dominant = null;
    _dominantSince = 0;
    _rel = JSON.parse(JSON.stringify(PRIOR));
    try {
      if (global.localStorage) global.localStorage.removeItem(REL_KEY);
    } catch (e) {}
  }

  // 测试/调试用：接管时间
  function _setNow(fn) {
    if (typeof fn === 'function') _now = fn;
  }

  global.Perception = {
    VERSION,
    config: CFG,
    ingest,
    ingestText,
    ingestVoice,
    ingestFace,
    ingestAction,
    snapshot,
    feedback,
    reliability,
    setContext,
    clear,
    reset,
    _setNow,
  };
})('undefined' !== typeof window ? window : globalThis);
