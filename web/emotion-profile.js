/* EmotionProfile —— 个体情绪基线（人脸 rest/span、语音 F0/RMS/语速基线）
 *
 * 目的：情绪判断不依赖绝对阈值，而是判断"相对本人常态偏离了多少"。
 * 存储：localStorage（仅本地，不参与任何上传）
 */
(function (global) {
  'use strict';

  const KEY = 'eoh_emotion_profile_v1';

  const DEFAULTS = {
    face: { rest: null, span: null, calibratedAt: 0 },
    voice: { f0Ref: 170, rmsRef: 0.05, rateRef: 4.5, calibratedAt: 0 },
  };

  function _clone(o) { return JSON.parse(JSON.stringify(o)); }

  function _merge(base, patch) {
    const out = _clone(base);
    for (const k of Object.keys(patch || {})) {
      const v = patch[k];
      if (v && typeof v === 'object' && !Array.isArray(v)) {
        out[k] = _merge(out[k] && typeof out[k] === 'object' ? out[k] : {}, v);
      } else {
        out[k] = v;
      }
    }
    return out;
  }

  function load() {
    try {
      const raw = localStorage.getItem(KEY);
      if (!raw) return _clone(DEFAULTS);
      return _merge(DEFAULTS, JSON.parse(raw));
    } catch (e) {
      return _clone(DEFAULTS);
    }
  }

  function save(profile) {
    try { localStorage.setItem(KEY, JSON.stringify(profile || DEFAULTS)); } catch (e) {}
    return profile;
  }

  function update(patch) {
    return save(_merge(load(), patch || {}));
  }

  function clear() {
    try { localStorage.removeItem(KEY); } catch (e) {}
  }

  const faceReady = () => {
    const f = load().face;
    return !!(f && f.rest && f.span && f.calibratedAt);
  };
  const voiceReady = () => {
    const v = load().voice;
    return !!(v && v.calibratedAt && v.f0Ref > 0 && v.rmsRef > 0);
  };

  /**
   * 语音特征归一化：把绝对值变成相对本人基线的半音/dB/倍率。
   * @param {{f0,f0Std,avgRms,noiseRms,rate}} stats
   */
  function voiceNormalize(stats) {
    const p = load().voice;
    const f0Ref = p.f0Ref > 0 ? p.f0Ref : 170;
    const rmsRef = p.rmsRef > 0 ? p.rmsRef : 0.05;
    const rateRef = p.rateRef > 0 ? p.rateRef : 4.5;

    const f0 = stats && stats.f0 > 0 ? stats.f0 : 0;
    const avgRms = stats && stats.avgRms > 0 ? stats.avgRms : 0;
    const noiseRms = stats && stats.noiseRms > 0 ? stats.noiseRms : 0;
    const rate = stats && stats.rate > 0 ? stats.rate : 0;

    const semis = f0 > 0 ? 12 * Math.log2(f0 / f0Ref) : 0;
    const f0StdSemis = (f0 > 0 && stats.f0Std > 0) ? 12 * Math.log2(1 + stats.f0Std / f0) : 0;
    const db = avgRms > 0 ? 20 * Math.log10(avgRms / rmsRef) : -60;
    const rateRatio = rate > 0 ? rate / rateRef : 1;
    const snrDb = (avgRms > 0 && noiseRms > 0) ? 20 * Math.log10(avgRms / noiseRms) : null;

    // 有效语音不足 / 信噪比过低：不给结论，交给文本
    const ok = !!(f0 > 0 && avgRms > 0 && (snrDb == null || snrDb >= 8));
    return {
      ok,
      f0, f0Ref, semis, f0StdSemis,
      avgRms, rmsRef, db,
      rate, rateRef, rateRatio,
      noiseRms, snrDb,
      calibrated: !!p.calibratedAt,
    };
  }

  global.EmotionProfile = { KEY, load, save, update, clear, faceReady, voiceReady, voiceNormalize };
})('undefined' !== typeof window ? window : globalThis);
