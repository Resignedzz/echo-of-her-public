/* ResponsePolicy —— 把感知结果翻译成"怎么回应"
 *
 * 输入：Perception.snapshot()（或 EmotionState.snapshot() 的兼容结构）
 * 输出：{ tone, length, pace, askBack, initiative, directives, reason, confidence }
 *
 * 原则：感知层只提供证据，策略层只决定表达方式；
 *      低置信/冲突时不贴标签，宁可不判断。
 */
(function (global) {
  'use strict';

  const NEGATIVE = new Set(['sad', 'angry', 'fear', 'fearful', 'disgust', 'embarrassed']);
  const num = (v, d) => (Number.isFinite(Number(v)) ? Number(v) : d);

  function derive(state, ctx) {
    const s = state || {};
    const c = ctx || {};
    const confidence = num(s.confidence, 0);
    const valence = num(s.valence, 0);
    const arousal = num(s.arousal, 0);
    const label = s.dominant || s.label || null;
    const conflict = !!((s.flags && s.flags.conflicting) || (s.uncertainty && s.uncertainty.conflict));
    const stale = !!(s.flags && s.flags.stale);

    const plan = {
      tone: 'steady',
      length: 'medium',
      pace: 'normal',
      askBack: false,
      initiative: 'normal',
      directives: [],
      reason: 'neutral',
      confidence: +confidence.toFixed(3),
    };

    if (stale || confidence < 0.35) {
      plan.reason = 'low_confidence';
      plan.directives.push('情绪信号不确定，不要说出"你看起来…"这类判断', '按字面意思自然回应即可');
    } else if (conflict) {
      plan.reason = 'conflict';
      plan.length = 'short';
      plan.askBack = 'light';
      plan.directives.push('几个信号互相矛盾，不要下结论', '必要时用一句轻问确认，而不是替他说感受');
    } else if (label === 'angry' || (valence < -0.35 && arousal > 0.65)) {
      plan.reason = 'angry';
      plan.tone = 'calm';
      plan.length = 'short';
      plan.pace = 'slow';
      plan.askBack = false;
      plan.initiative = 'low';
      plan.directives.push('先降火，不争辩、不讲道理', '给他一点空间，等他愿意再说');
    } else if (NEGATIVE.has(label)) {
      plan.reason = 'negative';
      plan.tone = 'gentle';
      plan.length = 'short';
      plan.pace = 'slow';
      plan.askBack = 'gentle';
      plan.initiative = 'low';
      plan.directives.push('先接住情绪，不急着分析或给建议', '可以轻轻问一句，但不要追问原因');
      if (arousal > 0.75) plan.directives.push('句子短一点，语速慢一点');
    } else if (label === 'happy' || label === 'affectionate' || valence > 0.4) {
      plan.reason = 'positive';
      plan.tone = 'bright';
      plan.length = 'medium';
      plan.askBack = false;
      plan.directives.push('可以自然地分享一点自己的感受，但别抢话');
    } else if (label === 'calm' || label === 'neutral' || !label) {
      plan.reason = 'neutral';
    } else {
      plan.reason = 'other';
      plan.length = 'medium';
    }

    // 免打扰只影响主动开口，不影响正常回复
    if (c.quietHours) {
      plan.initiative = 'silent';
      plan.directives.push('现在是免打扰时段，除非他主动找你，不要主动开启新话题');
    } else if (c.away) {
      plan.initiative = 'none';
      plan.directives.push('他暂时不在，不要自说自话');
    } else if (plan.initiative === 'low' && c.inConversation === false) {
      plan.initiative = 'low';
    }

    if (c.lastUserMsgAgeMs != null && c.lastUserMsgAgeMs > 120000) {
      plan.length = 'short';
      plan.directives.push('他隔了一会儿才回来，先简短回应，不要一次说太多');
    }

    return plan;
  }

  function toPrompt(plan) {
    if (!plan || !plan.directives || !plan.directives.length) return '';
    return '\n\n### 现在怎么回应\n' + plan.directives.join('；') + '。';
  }

  global.ResponsePolicy = { derive, toPrompt };
})('undefined' !== typeof window ? window : globalThis);
