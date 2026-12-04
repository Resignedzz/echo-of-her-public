/* EmotionState —— 文本 / 语音 / 人脸 三路情绪融合
 *
 * 目标：
 *   1. 文本否定处理：修掉子串匹配硬伤（"不开心"命中 happy、"不想去"命中 thinking、
 *      "他说他很开心"被当成用户自己的情绪），加入否定窗口 / 归属与引用过滤 / 程度词加权。
 *   2. 三路融合：文本 + 语音 + 人脸 → 统一输出 { valence, arousal, confidence, label, sources }，
 *      按来源置信度加权、指数平滑、主导情绪迟滞。
 *
 * 对外 API（window.EmotionState）：
 *   analyzeText(text)            纯分析，不改状态 → {label,valence,arousal,confidence,hits}
 *   ingestText(text)             写入文本源并融合 → snapshot()
 *   ingestVoice(moodOrObj)       写入语音源（'happy'/'sad' 或 {mood,confidence}）
 *   ingestFace(payload)          写入人脸源（FaceMeshModule.onEmotionUpdate 的 payload）
 *   snapshot()                   读取当前融合结果
 *   trend()                      近期用户情绪趋势（兼容 chat.js 旧 getEmotionTrend 返回结构）
 *   reset()                      清空所有状态
 */
(function (global) {
  'use strict';

  // ================================================================
  // 情绪词典：word → { label, v(效价 -1~1), a(唤醒 0~1), conf(基础置信度) }
  // 匹配时按词长倒序，保证"好累""烦死""不想"不会被单字词抢先命中。
  // ================================================================
  const RAW_LEX = [
    // ── 开心 ──
    ['开心','happy',0.75,0.55,0.62], ['高兴','happy',0.7,0.5,0.6],
    ['快乐','happy',0.75,0.55,0.6], ['幸福','happy',0.8,0.5,0.62],
    ['哈哈','happy',0.65,0.55,0.55], ['嘿嘿','happy',0.6,0.45,0.52],
    ['嘻嘻','happy',0.6,0.45,0.52], ['好呀','happy',0.55,0.4,0.45],
    ['太好了','happy',0.8,0.65,0.62], ['真棒','happy',0.75,0.55,0.58],
    ['厉害','happy',0.65,0.5,0.52], ['不错','happy',0.5,0.35,0.45],
    ['好看','happy',0.55,0.4,0.45], ['兴奋','happy',0.7,0.75,0.6],
    ['激动','happy',0.65,0.75,0.58], ['惊喜','happy',0.75,0.7,0.6],
    ['满足','happy',0.6,0.3,0.52], ['踏实','happy',0.5,0.25,0.48],
    ['舒服','happy',0.55,0.25,0.5], ['放松','happy',0.5,0.2,0.5],
    ['期待','happy',0.6,0.55,0.52], ['爽','happy',0.6,0.55,0.45],
    ['耶','happy',0.6,0.6,0.4], ['冲','happy',0.5,0.6,0.35],
    ['棒','happy',0.6,0.45,0.4],

    // ── 亲密 ──
    ['爱你','affectionate',0.85,0.5,0.68], ['喜欢你','affectionate',0.8,0.5,0.65],
    ['想你','affectionate',0.7,0.45,0.6], ['想你了','affectionate',0.75,0.45,0.65],
    ['最爱你','affectionate',0.9,0.55,0.7], ['么么哒','affectionate',0.75,0.45,0.6],
    ['么么','affectionate',0.7,0.45,0.58], ['抱抱','affectionate',0.7,0.4,0.58],
    ['亲亲','affectionate',0.7,0.4,0.55], ['摸摸','affectionate',0.6,0.3,0.5],
    ['心疼','affectionate',-0.2,0.35,0.55], ['宝贝','affectionate',0.7,0.4,0.5],
    ['亲爱的','affectionate',0.75,0.4,0.55], ['臭宝','affectionate',0.65,0.4,0.5],
    ['晚安','affectionate',0.5,0.15,0.5], ['早安','affectionate',0.5,0.2,0.5],
    ['可爱','affectionate',0.65,0.45,0.5],

    // ── 平静 ──
    ['放心','calm',0.35,0.1,0.45], ['没事的','calm',0.3,0.1,0.42],
    ['没事','calm',0.28,0.1,0.4], ['還好','calm',0.3,0.15,0.4],
    ['还好','calm',0.3,0.15,0.4], ['还行','calm',0.25,0.1,0.38],
    ['慢慢来','calm',0.3,0.1,0.4], ['冷静','calm',0.2,0.1,0.4],
    ['深呼吸','calm',0.2,0.1,0.4], ['都可以','calm',0.2,0.05,0.35],
    ['都行','calm',0.2,0.05,0.35], ['好的','calm',0.2,0.05,0.32],
    ['嗯嗯','calm',0.15,0.05,0.3], ['安心','calm',0.45,0.15,0.45],

    // ── 思考（低唤醒，非负面） ──
    ['怎么办','thinking',0.05,0.45,0.4], ['为什么','thinking',0.05,0.35,0.4],
    ['怎么','thinking',0.05,0.35,0.38], ['什么','thinking',0.02,0.3,0.32],
    ['是不是','thinking',0.02,0.3,0.34], ['能不能','thinking',0.05,0.3,0.35],
    ['可不可以','thinking',0.05,0.3,0.35], ['要不要','thinking',0.02,0.3,0.33],
    ['应该','thinking',0.02,0.25,0.3], ['或许','thinking',0.02,0.25,0.3],
    ['也许','thinking',0.02,0.25,0.3], ['可能','thinking',0.02,0.25,0.3],
    ['到底','thinking',0.02,0.3,0.3], ['如果','thinking',0.02,0.25,0.28],
    ['吗','thinking',0.0,0.25,0.18], ['呢','thinking',0.0,0.2,0.16],

    // ── 害羞 / 尴尬 ──
    ['尴尬','embarrassed',-0.1,0.5,0.55], ['社死','embarrassed',-0.2,0.65,0.6],
    ['丢人','embarrassed',-0.2,0.5,0.55], ['不好意思','embarrassed',-0.05,0.4,0.5],
    ['脸红','embarrassed',0.0,0.45,0.5], ['害羞','embarrassed',0.05,0.45,0.5],
    ['救命','embarrassed',-0.1,0.6,0.45], ['啊这','embarrassed',-0.1,0.5,0.45],
    ['哎呀','embarrassed',-0.05,0.45,0.4], ['完了','embarrassed',-0.35,0.55,0.4],

    // ── 愤怒 ──
    ['烦死了','angry',-0.8,0.75,0.7], ['烦死','angry',-0.8,0.75,0.68],
    ['气死了','angry',-0.85,0.8,0.7], ['气死','angry',-0.85,0.8,0.68],
    ['生气','angry',-0.75,0.7,0.62], ['讨厌','angry',-0.7,0.6,0.58],
    ['可恶','angry',-0.8,0.7,0.6], ['混蛋','angry',-0.85,0.75,0.62],
    ['太过分','angry',-0.8,0.7,0.6], ['恶心','angry',-0.75,0.6,0.55],
    ['离谱','angry',-0.6,0.55,0.5], ['无语','angry',-0.55,0.45,0.48],
    ['忍不了','angry',-0.75,0.7,0.6], ['受够','angry',-0.75,0.7,0.6],
    ['不管了','angry',-0.55,0.5,0.45], ['火大','angry',-0.75,0.75,0.6],
    ['气人','angry',-0.7,0.65,0.55], ['恼火','angry',-0.75,0.7,0.58],
    ['烦躁','angry',-0.65,0.65,0.55], ['烦','angry',-0.6,0.5,0.45],
    ['滚','angry',-0.85,0.8,0.55],

    // ── 悲伤 / 低落 ──
    ['开心不起来','sad',-0.7,0.2,0.65], ['高兴不起来','sad',-0.7,0.2,0.65],
    ['笑不出来','sad',-0.65,0.2,0.6], ['心情不好','sad',-0.7,0.35,0.65],
    ['不想说话','sad',-0.6,0.2,0.6], ['不想去','sad',-0.5,0.2,0.55],
    ['不想','sad',-0.45,0.25,0.45], ['难过','sad',-0.75,0.35,0.65],
    ['伤心','sad',-0.8,0.4,0.66], ['痛苦','sad',-0.9,0.55,0.7],
    ['难受','sad',-0.75,0.45,0.62], ['委屈','sad',-0.7,0.4,0.6],
    ['失望','sad',-0.75,0.35,0.62], ['心累','sad',-0.75,0.25,0.62],
    ['好累','sad',-0.65,0.25,0.58], ['累死','sad',-0.8,0.4,0.62],
    ['累','sad',-0.5,0.25,0.45], ['疲惫','sad',-0.65,0.25,0.58],
    ['孤独','sad',-0.75,0.25,0.62], ['孤单','sad',-0.7,0.25,0.6],
    ['一个人','sad',-0.45,0.2,0.45], ['失眠','sad',-0.6,0.3,0.58],
    ['眼泪','sad',-0.7,0.4,0.55], ['哭','sad',-0.75,0.45,0.55],
    ['想哭','sad',-0.75,0.45,0.6], ['无力','sad',-0.7,0.2,0.58],
    ['崩溃','sad',-0.9,0.7,0.68], ['郁闷','sad',-0.65,0.35,0.58],
    ['无聊','sad',-0.4,0.2,0.4], ['空虚','sad',-0.65,0.2,0.55],
    ['丧','sad',-0.6,0.2,0.5], ['心塞','sad',-0.65,0.35,0.55],
    ['emo','sad',-0.6,0.3,0.5], ['压抑','sad',-0.7,0.35,0.58],
    ['低落','sad',-0.65,0.25,0.58], ['失落','sad',-0.65,0.3,0.56],
    ['脆弱','sad',-0.5,0.3,0.48], ['麻木','sad',-0.6,0.15,0.5],

    // ── 恐惧 / 焦虑 ──
    ['害怕','fearful',-0.75,0.65,0.62], ['好怕','fearful',-0.75,0.65,0.6],
    ['担心','fearful',-0.55,0.5,0.55], ['紧张','fearful',-0.55,0.6,0.55],
    ['焦虑','fearful',-0.7,0.65,0.62], ['恐慌','fearful',-0.85,0.8,0.68],
    ['不安','fearful',-0.6,0.55,0.55], ['不敢','fearful',-0.55,0.5,0.5],
    ['压力','fearful',-0.6,0.55,0.55], ['忐忑','fearful',-0.55,0.5,0.55],
    ['心慌','fearful',-0.7,0.65,0.6], ['恐惧','fearful',-0.85,0.75,0.68],
    ['慌','fearful',-0.6,0.6,0.45], ['发愁','fearful',-0.55,0.5,0.5],
    ['忧虑','fearful',-0.6,0.5,0.55],
  ];

  // 长词优先，避免"开心"抢走"不开心"中的匹配位置等重叠问题
  const LEX = RAW_LEX
    .map(([word, label, v, a, conf]) => ({ word, label, v, a, conf }))
    .sort((x, y) => y.word.length - x.word.length);

  const MOOD_SCORE = {
    happy: 2, affectionate: 2, calm: 1, neutral: 0, thinking: 0,
    embarrassed: -0.5, sad: -2, angry: -2, fearful: -2,
  };

  const FACE_MAP = {
    happy:      { label: 'happy',      v:  0.70, a: 0.55 },
    sad:        { label: 'sad',        v: -0.70, a: 0.25 },
    angry:      { label: 'angry',      v: -0.70, a: 0.75 },
    surprised:  { label: 'thinking',   v:  0.10, a: 0.70 },
    fear:       { label: 'fearful',    v: -0.65, a: 0.80 },
    disgust:    { label: 'angry',      v: -0.60, a: 0.55 },
    contempt:   { label: 'angry',      v: -0.45, a: 0.40 },
    neutral:    { label: 'neutral',    v:  0.00, a: 0.00 },
  };

  // 来源基础权重 & 记忆半衰期（人脸的瞬时性最强）
  const SOURCE_BASE = { text: 1.0, voice: 0.65, face: 0.7 };
  const HALF_LIFE = { text: 12000, voice: 15000, face: 6000 };

  const NEG_RE = /(不|没|没有|别|无|非|未|勿)/;
  const ATTR_RE = /(他说|她说|朋友说|同事说|别人说|有人说|听说|据说|书上说|网上说|新闻说|歌词|电影里|歌里)/;
  const STRONG_DEG = /(超级|非常|特别|十分|真的|太|很|好|巨|超|贼)/;
  const WEAK_DEG = /(有点|有些|一点|稍微|些许|略)/;
  const TAIL_DEG = /(死了|爆了|极了|坏了|透了)/;

  const clamp = (v, lo, hi) => Math.max(lo, Math.min(hi, v));
  const now = () => Date.now();

  // ================================================================
  // 文本分析
  // ================================================================
  /** 判断 idx 是否处于引号内容中（引号内的情绪不是本人在表达） */
  function _inQuote(t, idx) {
    const pre = t.slice(0, idx);
    const pairs = [['“', '”'], ['「', '」'], ['『', '』'], ['《', '》'], ["'", "'"]];
    for (const [open, close] of pairs) {
      const o = pre.split(open).length - 1;
      const c = pre.split(close).length - 1;
      if (o > c) return true;
    }
    // 英文双引号：同一字符，成对判断
    if ((pre.split('"').length - 1) % 2 === 1) return true;
    return false;
  }

  /** 否定窗口：关键词前 4 个字符，遇到标点截断 */
  function _isNegated(t, start) {
    const near = t.slice(Math.max(0, start - 4), start);
    const seg = near.split(/[，。！？、；：,.!?;\s~～]/).pop() || '';
    if (!seg) return false;
    // "特别""分别""告别"里的"别"不是否定；"不但""不仅"也不是
    const cleaned = seg.replace(/特别|非常|无比|分别|告别|性别|区别|个别|别人|别的|别墅|不但|不仅/g, '');
    if (!cleaned) return false;
    if (NEG_RE.test(cleaned)) return true;
    // "不是很开心""不太开心""不怎么开心" 之类的跨字否定
    return /(不|没)(是|太|怎|怎么|大|多|很|什么)?$/.test(cleaned);
  }

  /** 程度词：紧跟关键词前的 2~3 字 + 关键词后的 2 字 */
  function _intensity(t, start, end) {
    const pre = t.slice(Math.max(0, start - 3), start);
    const post = t.slice(end, end + 2);
    let k = 1;
    if (STRONG_DEG.test(pre)) k = 1.35;
    else if (WEAK_DEG.test(pre)) k = 0.6;
    if (TAIL_DEG.test(post)) k *= 1.25;
    return k;
  }

  /** 归属过滤：第三人称转述、面向"你"的情绪描述不算用户自身情绪 */
  function _isAttributed(t, start) {
    const pre = t.slice(Math.max(0, start - 6), start);
    if (ATTR_RE.test(pre)) return true;
    // "你开心就好""您别生气" —— 描述对方
    const pre3 = t.slice(Math.max(0, start - 3), start);
    if (/(你|您)(也|真|很|好|特别|超|太|不|别|要)?$/.test(pre3)) return true;
    return false;
  }

  /**
   * 纯文本情绪分析（不改状态）
   * @returns {{label:string, valence:number, arousal:number, confidence:number, hits:Array}}
   */
  function analyzeText(text) {
    const t = String(text == null ? '' : text);
    const hits = [];
    if (!t) return { label: 'neutral', valence: 0, arousal: 0, confidence: 0, hits };

    let sumW = 0, sumV = 0, sumA = 0;
    const labelW = {};
    let i = 0;

    while (i < t.length) {
      let found = null;
      for (const e of LEX) {
        if (t.startsWith(e.word, i)) { found = e; break; } // LEX 已按词长倒序
      }
      if (!found) { i++; continue; }

      const start = i;
      const end = i + found.word.length;
      i = end; // 匹配过的片段不再重复计入

      if (_inQuote(t, start)) continue;
      if (_isAttributed(t, start)) continue;

      const neg = _isNegated(t, start);
      const inten = _intensity(t, start, end);

      let label = found.label;
      // 程度词放大/收窄情绪强度（不只是置信度），再进入否定翻转
      let v = found.v * Math.min(1.25, inten);
      let a = clamp(found.a * (0.85 + 0.25 * inten), 0, 1);
      let conf = found.conf * inten;

      if (neg) {
        if (label === 'thinking' || label === 'calm') continue; // "不想去""不怎么" 不是思考/平静
        v = -v * 0.75;
        a = Math.min(0.55, a * 0.6 + 0.1);
        label = v > 0.25 ? 'calm' : (v < -0.2 ? 'sad' : 'neutral');
        conf *= 0.9;
      }

      v = clamp(v, -1, 1);
      a = clamp(a, 0, 1);
      conf = clamp(conf, 0.05, 1);

      sumW += conf;
      sumV += v * conf;
      sumA += a * conf;
      labelW[label] = (labelW[label] || 0) + conf;
      hits.push({ word: found.word, label, valence: v, arousal: a, confidence: conf, negated: neg, intensity: inten });
    }

    if (!hits.length) return { label: 'neutral', valence: 0, arousal: 0, confidence: 0, hits };

    const valence = clamp(sumV / sumW, -1, 1);
    const arousal = clamp(sumA / sumW, 0, 1);

    let label = 'neutral', best = 0;
    for (const [m, w] of Object.entries(labelW)) {
      if (w > best) { best = w; label = m; }
    }
    // 标签与效价严重冲突时，按效价兜底
    if (label === 'neutral' && Math.abs(valence) > 0.25) {
      label = valence < 0 ? 'sad' : 'calm';
    }

    const confidence = clamp(0.35 + 0.32 * sumW, 0.1, 0.92);
    return { label, valence, arousal, confidence, hits };
  }

  // ================================================================
  // 三路融合
  // ================================================================
  const sources = { text: null, voice: null, face: null };
  let fused = { valence: 0, arousal: 0, confidence: 0, label: 'neutral', sources: [], updatedAt: 0 };
  let labelSince = 0;
  const history = [];
  const HISTORY_MAX = 20;

  function _eff(source, state, ts) {
    if (!state || state.conf <= 0) return 0;
    const age = ts - state.ts;
    if (age < 0 || age > HALF_LIFE[source] * 3) return 0;
    return SOURCE_BASE[source] * state.conf * Math.pow(0.5, age / HALF_LIFE[source]);
  }

  const SAME_FAMILY = {
    sad: ['sad', 'fearful', 'angry', 'embarrassed'],
    fearful: ['sad', 'fearful', 'angry'],
    angry: ['angry', 'sad', 'fearful'],
    embarrassed: ['embarrassed', 'sad'],
    happy: ['happy', 'affectionate'],
    affectionate: ['happy', 'affectionate'],
    calm: ['calm', 'neutral'],
  };
  function _sameFamily(a, b) {
    return a === b || (SAME_FAMILY[a] || []).includes(b);
  }

  function recompute() {
    const ts = now();
    const entries = [];
    for (const s of ['text', 'voice', 'face']) {
      const w = _eff(s, sources[s], ts);
      if (w > 0.01) entries.push({ source: s, state: sources[s], w });
    }

    const totalW = entries.reduce((a, e) => a + e.w, 0);
    const targetV = totalW > 0 ? entries.reduce((a, e) => a + e.state.v * e.w, 0) / totalW : 0;
    const targetA = totalW > 0 ? entries.reduce((a, e) => a + e.state.a * e.w, 0) / totalW : 0;
    const targetC = clamp(totalW, 0, 1);

    const first = fused.confidence <= 0.001 && fused.updatedAt === 0;
    const alpha = first ? 1 : 0.35;
    fused.valence = clamp(fused.valence + alpha * (targetV - fused.valence), -1, 1);
    fused.arousal = clamp(fused.arousal + alpha * (targetA - fused.arousal), 0, 1);
    fused.confidence = clamp(fused.confidence + (first ? 1 : 0.45) * (targetC - fused.confidence), 0, 1);

    // 主导标签迟滞：各来源按有效权重投票
    const support = {};
    for (const e of entries) {
      support[e.state.label] = (support[e.state.label] || 0) + e.w;
    }
    let candidate = 'neutral', bestSup = 0;
    for (const [m, w] of Object.entries(support)) {
      if (w > bestSup) { bestSup = w; candidate = m; }
    }
    if (targetC < 0.15) { candidate = 'neutral'; bestSup = 0; }

    const cur = fused.label;
    const curSup = support[cur] || 0;
    const dwell = ts - labelSince;

    if (cur === 'neutral') {
      if (candidate !== 'neutral' && bestSup >= 0.2) {
        fused.label = candidate;
        labelSince = ts;
      }
    } else if (candidate === 'neutral') {
      if (curSup < 0.2 && dwell > 2500) {
        fused.label = 'neutral';
        labelSince = ts;
      }
    } else if (candidate !== cur) {
      const margin = _sameFamily(cur, candidate) ? 0.08 : 0.14;
      if (dwell < 1500) {
        // 最小驻留时间，避免逐帧抖动
      } else if (bestSup >= curSup + margin || dwell > 8000) {
        fused.label = candidate;
        labelSince = ts;
      }
    }

    fused.sources = entries.map(e => e.source);
    fused.updatedAt = ts;
    return fused;
  }

  function snapshot() {
    return {
      valence: +fused.valence.toFixed(3),
      arousal: +fused.arousal.toFixed(3),
      confidence: +fused.confidence.toFixed(3),
      label: fused.label,
      sources: fused.sources.slice(),
      updatedAt: fused.updatedAt,
    };
  }

  /** 各来源明细（含时间衰减后的实时置信度，供上报后端） */
  function sourcesDetail() {
    const ts = now();
    const out = {};
    for (const s of ['text', 'voice', 'face']) {
      const st = sources[s];
      if (!st) { out[s] = null; continue; }
      const age = ts - st.ts;
      const conf = st.conf * Math.pow(0.5, Math.max(0, age) / HALF_LIFE[s]);
      out[s] = { label: st.label, confidence: +conf.toFixed(3), ageMs: age };
    }
    return out;
  }

  function _pushHistory(mood, valence, conf) {
    history.push({ mood, valence, confidence: conf, ts: now() });
    if (history.length > HISTORY_MAX) history.shift();
  }

  /** 写入文本源 */
  function ingestText(text, meta) {
    const res = analyzeText(text);
    if (!res.hits.length || res.confidence < 0.18) {
      sources.text = null; // 本轮没有文本情绪证据，避免上一轮残留
    } else {
      sources.text = {
        label: res.label, v: res.valence, a: res.arousal,
        conf: res.confidence, ts: now(),
      };
      _pushHistory(res.label, res.valence, res.confidence);
    }
    recompute();
    return Object.assign({}, snapshot(), { text: res, meta: meta || null });
  }

  /** 写入语音源：'happy' / 'sad' 或 { mood, confidence } */
  function ingestVoice(input) {
    const mood = typeof input === 'string' ? input : (input && input.mood);
    const extraConf = (input && typeof input === 'object' && input.confidence != null) ? input.confidence : 0.5;
    if (!mood || mood === 'neutral') {
      sources.voice = null;
      recompute();
      return snapshot();
    }
    let st;
    if (mood === 'happy') st = { label: 'happy', v: 0.6, a: 0.7 };
    else if (mood === 'sad') st = { label: 'sad', v: -0.6, a: 0.2 };
    else st = { label: 'neutral', v: 0, a: 0 };
    sources.voice = {
      label: st.label, v: st.v, a: st.a,
      conf: clamp(extraConf, 0.1, 1), ts: now(),
    };
    recompute();
    return snapshot();
  }

  /** 写入人脸源：FaceMeshModule.onEmotionUpdate 的 payload */
  function ingestFace(data) {
    if (!data || data.facePresent === false) {
      sources.face = null;
      recompute();
      return snapshot();
    }
    let best = 'neutral', bestVal = 0;
    for (const k of Object.keys(FACE_MAP)) {
      if (k === 'neutral') continue;
      const v = data[k] || 0;
      if (v > bestVal) { bestVal = v; best = k; }
    }
    const conf = clamp(Math.max(1 - (data.neutral || 0), bestVal), 0, 1);
    if (conf < 0.15) {
      sources.face = null;
    } else {
      const m = FACE_MAP[best];
      sources.face = { label: m.label, v: m.v, a: m.a, conf, ts: now() };
    }
    recompute();
    return snapshot();
  }

  /** 近期用户情绪趋势（兼容 chat.js 旧 getEmotionTrend 结构） */
  function trend() {
    const recent = history.slice(-5);
    if (!recent.length) {
      return { trend: 'unknown', dominant: 'neutral', score: 0, intensity: 0, lowCount: 0 };
    }
    const scores = recent.map(h => MOOD_SCORE[h.mood] || 0);
    const avg = scores.reduce((a, b) => a + b, 0) / scores.length;
    const lowCount = recent.filter(h => (MOOD_SCORE[h.mood] || 0) < 0).length;
    const counts = {};
    for (const h of recent) counts[h.mood] = (counts[h.mood] || 0) + 1;
    let dominant = 'neutral', max = 0;
    for (const [m, c] of Object.entries(counts)) {
      if (c > max) { max = c; dominant = m; }
    }
    let t = 'stable';
    if (scores.length >= 3) {
      const half = Math.floor(scores.length / 2);
      const firstAvg = scores.slice(0, half).reduce((a, b) => a + b, 0) / half;
      const secondAvg = scores.slice(half).reduce((a, b) => a + b, 0) / (scores.length - half);
      if (secondAvg - firstAvg <= -1) t = 'declining';
      else if (secondAvg - firstAvg >= 1) t = 'improving';
    }
    return { trend: t, dominant, score: avg, intensity: Math.abs(avg), lowCount };
  }

  function reset() {
    sources.text = sources.voice = sources.face = null;
    fused = { valence: 0, arousal: 0, confidence: 0, label: 'neutral', sources: [], updatedAt: 0 };
    labelSince = 0;
    history.length = 0;
  }

  global.EmotionState = {
    analyzeText, ingestText, ingestVoice, ingestFace, snapshot, sourcesDetail, trend, reset,
    _debug: { sources, get fused() { return fused; }, history },
  };
})('undefined' !== typeof window ? window : globalThis);
