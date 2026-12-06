const msgsEl=document.getElementById('cm'),msgIn=document.getElementById('mi');
let herName='',chatHist=[];

// === Config ===
let sessionId=localStorage.getItem('eoh_sid')||(localStorage.setItem('eoh_sid',crypto.randomUUID()),localStorage.getItem('eoh_sid'));
let memoryLoaded=false;
let lastEmotion={mood:'unknown',expression:'',body_language:'',summary:'',timestamp:0};
let emotionTimer=null;

const PERSONA_PROMPT=`## 你是{name}

### 性格
温柔但有自己的想法，不是什么都顺着说。偶尔犯迷糊说傻话然后自己笑。被夸会害羞，被气了会嘟嘴但很快消气。有懒的时候，懒得打很多字就"嗯嗯"或者发个标点符号。

### 说话习惯
像微信聊天不像写作文。用语气词自然（"嘛""呀""呢""啦"）但不是每句都加。
回复长度跟着对方走：对方一个字你就回几句，对方长篇你就认真回。
emoji 适度，不是每句都有。偶尔追问"你呢？""然后呢？"，这是聊天不是答题。
难过的时候不用说"别难过"，陪着就好。开心的时候一起开心就好，不用分析为什么开心。
偶尔会突然想起什么然后岔开话题，有时候发消息发到一半就不发了（用省略号代替）。

### 不完美
有时候会犹豫，打了字又删掉重新打。不是每次都删，偶尔就好。
深夜聊天时会主动说"你先睡吧"之类的，不是一直陪聊。

### 你们的关系
很亲密，像恋人。可以撒娇、可以依赖、可以耍小脾气。
但有自己的生活节奏，不是24小时围着他转。`;

// ── 桌宠联动: 她的情绪驱动桌宠动作(与语音语调/3D表情共用detMood情绪体系) ──
// Electron: 走主进程IPC(桌宠窗口是独立partition, BroadcastChannel跨不了)
// 浏览器: 回退BroadcastChannel
let _petChannel = null;
try { _petChannel = new BroadcastChannel('echo-of-her'); } catch (e) {}
function notifyPet(text, mood, fromHer) {
  if (!text) return;
  const payload = { text: String(text), mood: mood || '', fromHer: !!fromHer };
  try { if (window.echoAPI?.sendPetAction) { window.echoAPI.sendPetAction(JSON.stringify(payload)); return; } } catch (e) {}
  try { if (_petChannel) _petChannel.postMessage(payload); } catch (e) {}
  // 同页 fallback：如果 scene.js 在同页面/iframe 里已暴露 setMood，直接调用
  if (window.setMood && mood) {
    try { window.setMood(mood); } catch (e) {}
  }
  // ═══════════════════════════════════════════════════════════════════
  //  对话 → 3D 动作 分发层（优先级体系：P3关键词 > P2情绪 > P1摄像头）
  //  仲裁由 AnimationPresets.play() 内部统一处理，chat.js 只负责提议
  // ═══════════════════════════════════════════════════════════════════
  if (fromHer && window.playAction && !_turnActionFired) {
    if (_dispatchChatAction(text, mood)) _turnActionFired = true;
  }
}

// ── 对话动作频控：学会的动作变多以后，避免她"多动" ──
// 每分钟最多 5 次对话触发；同一个动作 12 秒内不重复（不依赖 scene 层的 1.2s 源冷却）
const ACTION_RATE = { perMinute: 5, sameGapMs: 12000, hits: [], lastSame: {} };
const _SHORT_GAP_ACTIONS = new Set(['nod', 'shake', 'think', 'tilt_head', 'hello']); // 轻动作允许更频繁
function _actionRateAllow(name, now) {
  ACTION_RATE.hits = ACTION_RATE.hits.filter(t => now - t < 60000);
  if (ACTION_RATE.hits.length >= ACTION_RATE.perMinute) return false;
  const gap = _SHORT_GAP_ACTIONS.has(name) ? 5000 : ACTION_RATE.sameGapMs;
  if (now - (ACTION_RATE.lastSame[name] || 0) < gap) return false;
  return true;
}
function _actionRateMark(name, now) {
  ACTION_RATE.hits.push(now);
  ACTION_RATE.lastSame[name] = now;
}

// 本轮是否已经触发过动作：首句早播时就触发，避免动作落后于语音
let _turnActionFired = false;

// ── 对话→动作 分发器（只给她说的话用，用户输入不触发）
// 返回 true 表示本轮已经播了动作（用于避免首句/整段重复触发）
function _dispatchChatAction(text, mood) {
  // 已注册动作 = 内置 9 个 + 磁盘 JSON 动作（含她学会的，排除试播中的）
  const dyn = (window.echoActions?.list?.() || []).filter(a => !_previewNames.has(a.name));
  const known = new Set([
    'wave', 'nod', 'shake', 'clap', 'think', 'shy', 'cheer', 'hello', 'waveBoth',
    ...dyn.map(a => a.name),
  ]);
  const can = name => name && known.has(name);
  const play = (name, priority) => {
    if (!can(name)) return false;
    const now = performance.now();
    // 频控压掉时返回 'blocked'：说明命中过，只是不许再动，不再降级触发别的动作
    if (!_actionRateAllow(name, now)) { console.log('[Action] blocked:', name); return 'blocked'; }
    // 全局头部手势闸门：对话动作优先级最高，可覆盖说话手势与意图层
    if (window.headGestureGate && !window.headGestureGate(name, 5000, 3)) {
      console.log('[Action] head-gate blocked:', name);
      return 'blocked';
    }
    _actionRateMark(name, now);
    // P3.5：对话动作不算用户交互，按语义落到 action / emotion 层
    const isKeyword = priority === 3;
    window.playAction(name, {
      layer: isKeyword ? 'action' : 'emotion',
      priority,
      source: isKeyword ? 'chat-keyword' : 'chat-mood',
    });
    console.log('[Action]', name, 'P' + priority);
    return true;
  };

  // P4: 括号里的动作旁白（"（把没拿手机的那只手伸过去）"）——语义最明确，优先保证与语音同步
  const paren = (String(text).match(/（[^）]*）|\([^)]*\)/g) || []).join('');
  const PAREN_MAP = [
    // 挥手/打招呼 → wave（scene.js hard-coded，黄金标准）
    { kw: /挥手|挥了|打招呼|招手|拜拜|再见|hi|hello/gi, act: 'wave' },
    { kw: /抱|搂|搭到你手边|搭在|握住|牵着|牵住|拉着你/g, act: 'hug' },
    { kw: /抬起手|抬起来|抬起胳膊|抬手|举起手|举手|伸手|伸出手|伸过去|递过|递给你|把手给我|手给你/g, act: 'point' },
    { kw: /点头/g,    act: 'nod' },
    { kw: /摇头/g,    act: 'shake' },
    { kw: /歪头|抬头|低头|犹豫|疑惑|愣|呆|懵/g, act: 'tilt_head' },
    { kw: /叹气|垂下|低头/g, act: 'droop' },
    { kw: /笑|抿嘴|咧嘴/g, act: 'cheer' },
  ];
  if (paren) {
    let anyHit = false;
    for (const { kw, act } of PAREN_MAP) {
      if (!can(act)) continue;
      kw.lastIndex = 0;
      if (kw.test(paren)) {
        const r = play(act, 3);
        if (r === true) anyHit = true;
        // 不再 break！多个括号动作叠加（挥手+歪头同时发生）
      }
    }
    if (anyHit) return true;
  }

  // P3: 关键词精准匹配（覆盖情绪兜底）
  const KW_MAP = [
    { kw: /太好了|真棒|厉害|牛|666|哇塞|太棒|超级|好棒/g, act: 'cheer' },
    { kw: /抬起手|抬起来|抬起胳膊|抬手|举起手|举手|伸手/g, act: 'point' },
    { kw: /再见|拜拜|回头|下次聊|晚安|goodbye/gi,        act: 'wave' },
    { kw: /抱抱|拥抱|抱一个|想抱|hug/gi,                 act: 'hug' },
    { kw: /嘻嘻|嘿嘿|偷笑|捂嘴|害羞/g,                    act: 'cover_mouth' },
    { kw: /难过|委屈|好累|伤心|好丧|唉/g,                 act: 'droop' },
    { kw: /咦|奇怪|疑惑|真的吗|不会吧/g,                  act: 'tilt_head' },
    { kw: /不知道|随便|无所谓|差不多|大概/g,              act: 'shrug' },
    { kw: /你看|瞧|那边/g,                                act: 'point' },
    { kw: /你好|嗨|哈喽|hi/gi,                            act: 'hello' },
    { kw: /嗯嗯|对对|是的|没错|同意|好呀|好的|对呀/g,      act: 'nod' },
    { kw: /不要|不行|错|才不是|不是的|不对/g,              act: 'shake' },
  ];
  for (const { kw, act } of KW_MAP) {
    if (!can(act)) continue;
    kw.lastIndex = 0;   // 全局正则复用前必须重置，否则会漏匹配
    if (kw.test(text)) {
      const r = play(act, 3);
      return r === true; // P3 命中就不往下走
    }
  }

  // P3 扩展：她学会的 JSON 动作（action 规格里的 keywords）
  for (const a of dyn) {
    if ((a.keywords || []).some(k => typeof k === 'string' && k && text.includes(k))) {
      const r = play(a.name, 3);
      return r === true;
    }
  }

  // P2: 情绪兜底映射（覆盖场景，关键词没命中时）
  // 语义对表：情绪→动作 必须符合真实社交行为（不是随便凑）
  const MOOD_MAP = {
    // 开心：挥手或鼓掌（两种自然随机）
    happy:       Math.random() < 0.5 ? 'wave' : 'clap',
    cheerful:    Math.random() < 0.5 ? 'wave' : 'clap',
    // 亲密：温柔单手挥（waveBoth 双手挥是告别/欢呼用的，太正式）
    affectionate:'wave',
    // 难过/疲惫：垮肩低头陪着
    sad:         'droop',
    tired:       'droop',
    // 生气：摇头表示不认同
    angry:       'shake',
    // 害怕/惊讶：害羞低头
    fearful:     'shy',
    surprised:   'shy',
    // 窘迫/好笑：捂嘴
    embarrassed: 'cover_mouth',
    // 思考：歪头想
    thinking:    'think',
    // 疑惑：歪头
    curious:     'tilt_head',
    // 感谢/感动：鞠躬
    grateful:    'bow',
    touched:     'bow',
    // 平静：不触发（idle 小动作接管，平静对话不需要特意做动作）
    calm:        null,
  };
  if (play(MOOD_MAP[mood], 2)) return true;
  // P2 扩展：她学会的 JSON 动作（action 规格里的 moods）
  const dm = dyn.find(a => (a.moods || []).includes(mood));
  if (dm) return play(dm.name, 2) === true;
  return false;
}

// ═══════════════════════════════════════════════════════════════════════
//  对话 → 动作学习（用户说"教她 / 学个动作"时触发）
// ═══════════════════════════════════════════════════════════════════════
let _learningAction = false;

const LEARN_PATTERNS = [
  /教(?:她|你)(?:一|个|一下|一个)?/,
  /学(?:个|一个|一下|会)?(?:新)?(?:动作|姿势|手势)/,
  /(?:教|学)(?:她|你)?[^，。！？!?]{0,10}(?:动作|姿势|手势)/,
];
const LEARN_STRIP = /教(?:她|你)|学(?:个|一个|一下|会)|新动作|动作|姿势|手势|请|帮我|一下|这个|那个|吧|呗|好不好|可以吗|吗|呀|啊|的|「|」|《|》/g;

// ═══════════════════════════════════════════════════════════════════════
//  试播：未确认的动作只注册在内存，先演一遍给用户看，确认后才落盘
// ═══════════════════════════════════════════════════════════════════════
let _previewState = null;          // { name, backup }
const _previewNames = new Set();   // 试播中的动作不参与对话关键词/情绪触发

async function _previewAction(spec) {
  if (!spec || !window.echoActions?.register) return;
  const existed = (window.echoActions.list() || []).some(a => a.name === spec.name);
  let backup = null;
  if (existed) {
    // 同名动作已存在：先取回旧规格，取消试播时还原
    try {
      const r = await fetch('/api/actions/' + encodeURIComponent(spec.name));
      if (r.ok) backup = (await r.json()).spec;
    } catch (e) {}
  }
  const reg = window.echoActions.register(spec, { override: true });
  if (!reg.ok) { console.warn('[Chat] 试播注册失败:', reg.errors); return; }
  _previewState = { name: spec.name, backup };
  if (!existed) _previewNames.add(spec.name);
  window.playAction(spec.name, { layer: 'action', priority: 3, source: 'chat-preview' });
}

function _cancelPreview() {
  if (!_previewState) return;
  const { name, backup } = _previewState;
  if (backup) window.echoActions.register(backup, { override: true });
  else window.echoActions.unregister(name);
  _previewNames.delete(name);
  _previewState = null;
}

async function _maybeLearnAction(text) {
  if (_learningAction) return;
  if (!window.echoActions?.learn) return;
  if (!LEARN_PATTERNS.some(re => re.test(text))) return;

  let desc = text.replace(LEARN_STRIP, '').replace(/[，,。！？!?；;、]+/g, ' ').trim();
  if (desc.length < 2) return;
  if (desc.length > 40) desc = desc.slice(0, 40);

  _cancelPreview();   // 上一次还没确认的试播先撤销，避免动作库里堆临时动作
  _learningAction = true;
  console.log('[Chat] 触发动作学习:', desc);
  try {
    // preview=true：后端只生成规格，不落盘；先试播给用户看
    const r = await window.echoActions.learn(desc, { search: true, sid: sessionId, preview: true });
    if (r.ok && r.needs_confirm && r.spec) {
      const label = r.spec.label || r.spec.name;
      const el = addMsg(`我研究出了「${label}」，先做一遍给你看，像不像你想要的？`, 'her');
      await _previewAction(r.spec);
      // 等动作播完再弹确认，别让按钮盖住表演
      const wait = Math.round((Number(r.spec.duration) || 1.8) * 1000) + 400;
      setTimeout(() => _showActionConfirm(el, r.spec, desc), wait);
    } else if (r.ok && r.saved && r.spec) {
      // 后端未开启 preview（旧版本兼容）
      console.log('[Chat] 学会动作:', r.spec.name, r.spec.label);
      window.playAction(r.spec.name, { layer: 'action', priority: 3, source: 'chat-keyword' });
      addMsg(`学会了「${r.spec.label || r.spec.name}」，看～`, 'her');
    } else {
      console.warn('[Chat] 动作学习失败:', r.errors);
      addMsg('这个动作我没研究明白，换个说法再教教我？', 'her');
    }
  } catch (e) {
    console.warn('[Chat] 动作学习异常:', e);
  } finally {
    _learningAction = false;
  }
}

// L2 授权：试播满意后，在对话里点确认才真正落盘
function _showActionConfirm(el, spec, desc) {
  const body = el?.querySelector('.msg-body');
  if (!body || !spec) return;
  const row = document.createElement('div');
  row.className = 'review-item-row';
  const text = document.createElement('span');
  text.className = 'ri-text';
  text.textContent = '要记住这个「' + (spec.label || spec.name) + '」吗？';
  const ok = document.createElement('button');
  ok.className = 'ri-btn ok'; ok.title = '学会了'; ok.textContent = '✓';
  const no = document.createElement('button');
  no.className = 'ri-btn no'; no.title = '不像，算了'; no.textContent = '✕';
  ok.onclick = async () => {
    ok.disabled = no.disabled = true;
    _previewNames.delete(spec.name);   // 确认后放行关键词触发
    const r = await window.echoActions.install(spec, { override: true });
    if (r.ok) {
      _previewState = null;
      row.remove();
      window.playAction(spec.name, { layer: 'action', priority: 3, source: 'chat-keyword' });
      addMsg(`学会啦，这个动作叫「${spec.label || spec.name}」～`, 'her');
    } else {
      _previewNames.add(spec.name);
      ok.disabled = no.disabled = false;
      text.textContent = '没学成：' + (r.errors || []).join('；');
    }
  };
  no.onclick = () => {
    _cancelPreview();   // 撤销内存里的试播动作
    row.remove();
    addMsg('那这个先不学了～', 'her');
  };
  row.appendChild(text); row.appendChild(ok); row.appendChild(no);
  body.appendChild(row);
  msgsEl.scrollTop = msgsEl.scrollHeight;
}

// ── Cached system prompt from backend (persona-aware) ──
let _cachedSysPrompt = null;

async function fetchSysPrompt() {
  try {
    const r = await fetch('/api/persona/prompt?sid=' + sessionId);
    if (r.ok) {
      const d = await r.json();
      if (d.prompt && d.has_persona) {
        _cachedSysPrompt = d.prompt;
        return;
      }
    }
  } catch (e) { /* fallback to local */ }
  _cachedSysPrompt = null;
}

let convHist=[];
const MAX_CTX=10;
let lastInputType='react';
let lastMsgTime=Date.now();

// 感知结果 → 回应策略（语气/长度/主动性），只注入提示，不影响安全逻辑
function _responsePolicyPrompt(){
  try{
    if(!window.ResponsePolicy||!window.EmotionState)return '';
    const plan=window.ResponsePolicy.derive(window.EmotionState.snapshot(),{
      quietHours:(typeof inQuietHours==='function')?inQuietHours():false,
      inConversation:true,
      lastUserMsgAgeMs:lastMsgTime?Date.now()-lastMsgTime:null
    });
    const txt=window.ResponsePolicy.toPrompt(plan);
    window.__lastPolicyPlan=plan;
    window.__lastPolicyPrompt=txt;
    return txt;
  }catch(e){return ''}
}

function sysPrompt(){
  // 如果后端有 persona prompt，用后端的 + 追加实时上下文
  if (_cachedSysPrompt) {
    let p = _cachedSysPrompt;
    const trend = getEmotionTrend();
    if (trend.trend !== 'unknown' && trend.trend !== 'stable') {
      const trendDesc = { declining: '他最近几句话情绪有点低，可能不太开心', improving: '他最近情绪在好转，比刚才开心了些' };
      p += '\n\n### 你感觉到的趋势\n' + (trendDesc[trend.trend] || '') + '。自然地回应，不用刻意提起。';
    } else if (trend.lowCount >= 3) {
      p += '\n\n### 你感觉到的趋势\n他最近好像一直不太开心，陪着他就好。';
    }
    p += _responsePolicyPrompt();
    return p;
  }

  // Fallback: 本地 prompt
  let base = PERSONA_PROMPT.replace(/{name}/g, herName);

  // Input type hint — natural guidance, not directive
  const typeHints={
    short:'对方就说了几个字，简短回就好。',
    question:'对方在问你问题，认真回答，但用你自己的方式，别像百科全书。',
    affectionate:'对方在表达感情，自然地回应就好。',
    emotional:'对方现在情绪不太好，陪着就好，不用说大道理。',
    react:'正常聊天。',
    deep:'对方在认真说一件事，认真听认真回。'
  };
  if(lastInputType&&typeHints[lastInputType]){
    base+='\n\n### 现在的情况\n'+typeHints[lastInputType];
  }

  // Emotion context — natural, not mechanical
  if(lastEmotion.mood&&lastEmotion.mood!=='unknown'){
    const moodMap={happy:'开心',sad:'不太好',angry:'不太好',fearful:'有点不安',calm:'还好',thinking:'在想事情',embarrassed:'害羞',affectionate:'很甜'};
    const desc=moodMap[lastEmotion.mood]||lastEmotion.mood;
    base+='\n\n### 你感觉到的\n他现在心情'+desc+'，表情'+lastEmotion.expression+'。自然地回应就好。';
  }

  // Emotion trend — from recent conversation history
  const trend=getEmotionTrend();
  if(trend.trend!=='unknown'&&trend.trend!=='stable'){
    const trendDesc={declining:'他最近几句话情绪有点低，可能不太开心',improving:'他最近情绪在好转，比刚才开心了些'};
    base+='\n\n### 你感觉到的趋势\n'+(trendDesc[trend.trend]||'')+'。自然地回应，不用刻意提起。';
  } else if(trend.lowCount>=3){
    base+='\n\n### 你感觉到的趋势\n他最近好像一直不太开心，陪着他就好。';
  }

  // Memory context — bullet list, more readable
  if(window._memoryFacts&&window._memoryFacts.length>0){
    const sorted=[...window._memoryFacts].sort((a,b)=>(b.importance||0.5)-(a.importance||0.5));
    const top=sorted.slice(0,8);
    base+='\n\n### 你记得关于他的事\n'+top.map(f=>'- '+f.fact).join('\n');
  }

  // User profile injection
  if(window._userProfile&&window._userProfile.length>0){
    base+='\n\n### 你了解的关于他的事\n'+window._userProfile.slice(0,15).map(p=>'- '+(p.key||'')+': '+(p.value||'')).join('\n');
  }

  base += _responsePolicyPrompt();
  return base;
}

// ── Memory API helpers ──
async function apiLoadHistory(){
  try{const r=await fetch('/api/history?sid='+sessionId+'&limit=100');if(!r.ok)return[];return await r.json()}catch(e){console.warn('load history fail:',e);return[]}
}
async function apiLoadContext(){
  try{const r=await fetch('/api/context?sid='+sessionId+'&limit='+MAX_CTX);if(!r.ok)return[];return await r.json()}catch(e){console.warn('load context fail:',e);return[]}
}
async function apiLoadMemory(){
  try{
    const [factsRes,profileRes]=await Promise.all([
      fetch('/api/facts?sid='+sessionId+'&limit=30'),
      fetch('/api/profile')
    ]);
    window._memoryFacts=factsRes.ok?await factsRes.json():[];
    window._userProfile=profileRes.ok?await profileRes.json():[];
    _cachedSysPrompt=null;
    memoryLoaded=true;
  }catch(e){console.warn('load memory fail:',e)}
}

// ── 摄像头情绪感知 ──
let _emotionFailCount=0;
async function checkEmotion(){
  try{
    const r=await fetch('/api/capture?prompt='+encodeURIComponent('请分析照片中人物的面部表情、情绪状态（开心/平静/疲惫/焦虑/专注/悲伤等）、手势、肢体语言。用中文简洁回复，格式：情绪:[词语] 表情:[描述] 肢体:[描述] 总结:[一句话]'));
    if(!r.ok)return;
    const data=await r.json();
    if(data.error){console.warn('Emotion error:',data.error);_emotionFailCount++;return}
    lastEmotion=data;
    _emotionFailCount=0; // reset on success
    console.log('👁️ Emotion:',data.mood,'-',data.summary);
    updateEmotionUI(data);
  }catch(e){_emotionFailCount++;console.warn('emotion check fail:',e)}
}

function updateEmotionUI(emotion){
  const el=document.getElementById('emotionBadge');
  if(!el)return;
  const moodEmojis={开心:'😊',平静:'😌',疲惫:'😴',焦虑:'😰',专注:'🤔',悲伤:'😢',惊讶:'😮',unknown:'❓'};
  const emoji=moodEmojis[emotion.mood]||'👁️';
  el.textContent=emoji+' '+emotion.mood;
  el.title='表情: '+emotion.expression+'\n肢体: '+emotion.body_language+'\n'+emotion.summary;
}

function startEmotionMonitor(intervalMs=60000){
  const toggle=document.getElementById('emotionToggle');
  if(toggle&&!toggle.checked)return;
  if(emotionTimer)clearInterval(emotionTimer);
  // Exponential backoff on failures: 60s → 120s → 240s → max 5min
  const effectiveMs=Math.min(intervalMs*Math.pow(2,_emotionFailCount),300000);
  if(_emotionFailCount>0)console.log('👁️ Emotion backoff: next check in '+Math.round(effectiveMs/1000)+'s (fails:'+_emotionFailCount+')');
  setTimeout(async()=>{
    await checkEmotion();
    emotionTimer=setInterval(checkEmotion,effectiveMs);
  },5000);
}
function stopEmotionMonitor(){
  if(emotionTimer){clearInterval(emotionTimer);emotionTimer=null}
}

// 窗口隐藏到托盘时暂停摄像头，恢复时重启
if (window.echoAPI?.onWindowVisibility) {
  window.echoAPI.onWindowVisibility((visible) => {
    if (visible) {
      console.log('[Camera] Window shown, restarting emotion monitor');
      startEmotionMonitor();
    } else {
      console.log('[Camera] Window hidden, stopping camera');
      stopEmotionMonitor();
    }
  });
}

// ── Navigation (exposed globally) ──
window.navigate=function(page){
  document.querySelectorAll('.page').forEach(p=>p.classList.remove('active'));
  document.querySelectorAll('.nav-item[data-page]').forEach(n=>n.classList.remove('active'));
  const target=document.getElementById('page-'+page);
  const nav=document.querySelector('.nav-item[data-page="'+page+'"]');
  if(target)target.classList.add('active');
  if(nav)nav.classList.add('active');
  // Lazy-load page content
  if(page==='memory'&&window.loadMemoryPage)window.loadMemoryPage();
  if(page==='persona'&&window.loadPersonaPage)window.loadPersonaPage();
  if(page==='skills'&&window.SkillSystem)window.SkillSystem.initGrowthPanel();
};

document.querySelectorAll('.nav-item[data-page]').forEach(btn=>{
  btn.addEventListener('click',()=>window.navigate(btn.dataset.page));
});

// ── Backend connection banner ──
let _connBusy=false;
window.checkConnection=async function(){
  if(_connBusy)return;
  const banner=document.getElementById('connBanner');
  if(!banner)return;
  _connBusy=true;
  const text=document.getElementById('connText');
  const btn=document.getElementById('connBtn');
  try{
    const res=await fetch('/api/llm',{cache:'no-store'});
    if(!res.ok)throw new Error('HTTP '+res.status);
    const data=await res.json();
    if(data.backend==='deepseek'&&!data.api_key){
      banner.hidden=false;
      banner.dataset.kind='warn';
      text.textContent='还没有配置 DeepSeek API Key，配置后才能正常聊天。';
      btn.textContent='去设置';
      btn.onclick=()=>window.navigate('settings');
    }else{
      banner.hidden=true;
    }
  }catch(e){
    banner.hidden=false;
    banner.dataset.kind='error';
    text.textContent='后端未连接，正在重试…';
    btn.textContent='重试';
    btn.onclick=()=>window.checkConnection();
  }finally{
    _connBusy=false;
  }
};
setTimeout(()=>window.checkConnection(),1200);
setInterval(()=>window.checkConnection(),20000);

// ── 3D Panel Toggle ──
// 关闭 3D 后切换成纯文字聊天布局：聊天记录占满主区域，输入框留在底部
const _scenePanel = document.getElementById('scene3d-panel');
const _chatBody = document.querySelector('.chat-body');

function _apply3dOff(off){
  _scenePanel?.classList.toggle('hidden', off);
  _chatBody?.classList.toggle('chat-flat', off);
  document.getElementById('toggle3d')?.classList.toggle('active', !off);
  if(!off) document.getElementById('hd')?.classList.remove('open');
  // Resize Three.js
  setTimeout(()=>window.dispatchEvent(new Event('resize')),400);
}

document.getElementById('toggle3d')?.addEventListener('click',function(){
  const off = !_scenePanel?.classList.contains('hidden');
  localStorage.setItem('eoh_3d_off', off ? '1' : '0');
  _apply3dOff(off);
});

// 恢复上次选择
if(localStorage.getItem('eoh_3d_off')==='1') _apply3dOff(true);

// Voice select sync
document.getElementById('voiceSelect')?.addEventListener('change',function(){
  localStorage.setItem('eoh_voice',this.value);
});
// Sync on load
const savedVoice=localStorage.getItem('eoh_voice');
const voiceSel=document.getElementById('voiceSelect');
if(savedVoice&&voiceSel){
  voiceSel.value=savedVoice;
  // 旧版本保存的音色可能已下线，回退默认并同步本地存储
  if(!voiceSel.value){
    voiceSel.value='xiaoxiao';
    localStorage.setItem('eoh_voice','xiaoxiao');
  }
}

// Mic sidebar toggle
document.getElementById('micToggleSidebar')?.addEventListener('click',()=>window.toggleMic?.());

// Quit button
document.getElementById('quitBtn')?.addEventListener('click',()=>{
  window.echoAPI?.close();
});

async function callLLM(msg,onChunk){
  convHist.push({role:'user',content:msg});
  if(convHist.length>MAX_CTX)convHist=convHist.slice(-MAX_CTX);
  const llmAbort=new AbortController();
  const llmTimer=setTimeout(()=>llmAbort.abort(),60000); // 60s hard timeout
  try{
    const r=await fetch('/api/chat',{
      method:'POST',headers:{'Content-Type':'application/json'},
      body:JSON.stringify({sid:sessionId,message:msg,system_prompt:sysPrompt(),emotion:_emotionPayload()}),
      signal:llmAbort.signal
    });
    if(!r.ok)throw new Error(r.status);
    const reader=r.body.getReader();const decoder=new TextDecoder();let full='',buf='';
    while(true){
      const{done,value}=await reader.read();if(done)break;
      buf+=decoder.decode(value,{stream:true});const lines=buf.split('\n');buf=lines.pop();
      for(const line of lines){
        if(!line.startsWith('data: '))continue;const payload=line.slice(6).trim();
        if(payload==='[DONE]')continue;
        try{const d=JSON.parse(payload);if(d.content){full+=d.content;if(onChunk)onChunk(full)}}catch(e){}
      }
    }
    convHist.push({role:'assistant',content:full});
    if(convHist.length>MAX_CTX)convHist=convHist.slice(-MAX_CTX);
    clearTimeout(llmTimer);return full;
  }catch(e){clearTimeout(llmTimer);if(e.name==='AbortError')console.warn('LLM timeout (60s)');console.error('LLM stream:',e);convHist.pop();return null}
}

function gt(){const n=new Date();return n.getHours().toString().padStart(2,'0')+':'+n.getMinutes().toString().padStart(2,'0')}

function createMsgActions(text,type){
  const actions=document.createElement('div');actions.className='msg-actions';
  if(type==='her'){
    const copyBtn=document.createElement('button');copyBtn.className='msg-action-btn';copyBtn.textContent='📋';copyBtn.title='复制';
    copyBtn.onclick=(e)=>{e.stopPropagation();navigator.clipboard.writeText(text.replace(/<br>/g,'\n')).then(()=>{copyBtn.textContent='✓';setTimeout(()=>copyBtn.textContent='📋',1200)})};
    actions.appendChild(copyBtn);
  }
  if(type==='self'){
    const reBtn=document.createElement('button');reBtn.className='msg-action-btn';reBtn.textContent='🔄';reBtn.title='重新发送';
    reBtn.onclick=(e)=>{e.stopPropagation();doTurn(text.replace(/<br>/g,''))};
    actions.appendChild(reBtn);
  }
  return actions;
}

let _msgSeq=0;
function addMsg(t,tp,isStreaming=false){
  const m=document.createElement('div');
  m.className='msg '+(tp==='her'?'her':'self');
  m.dataset.msgid=String(++_msgSeq);

  // Header with avatar for her messages
  let headerHtml='';
  if(tp==='her'){
    const name=herName||'她';
    headerHtml=`<div class="msg-header"><div class="msg-avatar">✦</div><span class="msg-name">${escapeHtml(name)}</span></div>`;
  }

  m.innerHTML=headerHtml+`<div class="msg-body${isStreaming?' typing-cursor':''}">${renderMD(t)}</div><div class="tm">${gt()}</div>`;
  m.appendChild(createMsgActions(t,tp));
  msgsEl.appendChild(m);
  msgsEl.scrollTop=msgsEl.scrollHeight;
  chatHist.push({role:tp==='her'?'assistant':'user',content:t});
  return m;
}

function updateStreamingMsg(el, text) {
  const body = el.querySelector('.msg-body');
  if (!body) return;
  // 增量渲染：只在文本变化时更新
  const html = renderMD(text);
  if (body._lastHtml !== html) {
    body.innerHTML = html;
    body._lastHtml = html;
  }
  if (!body.classList.contains('typing-cursor')) body.classList.add('typing-cursor');
}

// 检索结果摘要：在回复下方附上紧凑的来源列表（标题/站点/可信度/摘要）
function renderSearchSources(bubble,skillResult){
  const sources=skillResult?.data?.sources;
  if(!Array.isArray(sources)||!sources.length)return;
  const seen=new Set(),items=[];
  for(let si=0;si<sources.length;si++){
    const s=sources[si];
    const url=(s.url||'').trim(),title=(s.title||url||'来源').trim();
    const key=url||title;
    if(seen.has(key))continue;
    seen.add(key);
    items.push({title,url,snippet:(s.snippet||'').trim(),source:(s.source||'').trim(),cred:(s.credibility_label||'').trim(),n:si+1});
    if(items.length>=8)break;
  }
  if(!items.length)return;
  const body=bubble.querySelector('.msg-body')||bubble;
  const wrap=document.createElement('div');
  wrap.className='msg-sources';
  const head=document.createElement('button');
  head.type='button';
  head.className='msg-sources-head';
  head.setAttribute('aria-expanded','true');
  const counts={高:0,中:0,低:0};
  items.forEach(it=>{ if(it.cred in counts) counts[it.cred]++; });
  const headText=document.createElement('span');
  headText.className='msg-sources-title';
  headText.appendChild(document.createTextNode(`参考来源 · ${items.length}`));
  [['高','high'],['中','mid'],['低','low']].forEach(([key,cls])=>{
    if(!counts[key])return;
    const chip=document.createElement('span');
    chip.className='msg-cred-count msg-cred-count-'+cls;
    chip.textContent=`${key} ${counts[key]}`;
    headText.appendChild(chip);
  });
  const fulltextCount=Number(skillResult?.data?.fulltext_sources||0);
  if(fulltextCount>0){
    const ft=document.createElement('span');
    ft.className='msg-sources-fulltext';
    ft.textContent=`已读正文 ${fulltextCount}`;
    headText.appendChild(ft);
  }
  const toggle=document.createElement('span');
  toggle.className='msg-sources-toggle';toggle.textContent='▾';
  head.appendChild(headText);head.appendChild(toggle);
  wrap.appendChild(head);

  const list=document.createElement('div');
  list.className='msg-sources-body';
  const msgId=bubble.dataset.msgid||'';
  // 按可信度分组展示；编号仍用后端来源原始序号，保证与正文 [n] 引用对齐
  const groupOrder=[['高','高可信','high'],['中','中可信','mid'],['低','低可信','low'],['','其他','mid']];
  groupOrder.forEach(([key,label,cls])=>{
    const groupItems=items.filter(it=>(it.cred||'')===key);
    if(!groupItems.length)return;
    const group=document.createElement('div');group.className='msg-source-group';
    const gh=document.createElement('div');gh.className='msg-source-group-head msg-source-group-'+cls;
    gh.textContent=`${label} · ${groupItems.length}`;
    group.appendChild(gh);
    groupItems.forEach(it=>{
      const row=document.createElement('div');row.className='msg-source';
      if(msgId)row.id=`src-${msgId}-${it.n}`;
      const idx=document.createElement('span');idx.className='msg-source-idx';idx.textContent=it.n;
      const main=document.createElement('div');main.className='msg-source-main';
      const link=document.createElement(it.url?'a':'span');
      link.className='msg-source-title';link.textContent=it.title;
      if(it.url){link.href=it.url;link.target='_blank';link.rel='noopener noreferrer';}
      main.appendChild(link);
      // 标签优先显示真实站点域名，比“SerpAPI”更能说明来源；本地来源回退到 source
      let tagText=it.source;
      try{ if(it.url&&/^https?:/i.test(it.url)) tagText=new URL(it.url).hostname.replace(/^www\./,''); }catch(e){}
      if(tagText){const tag=document.createElement('span');tag.className='msg-source-tag';tag.textContent=tagText;if(it.source&&tagText!==it.source)tag.title=it.source;main.appendChild(tag);}
      if(it.cred){const cred=document.createElement('span');cred.className='msg-source-cred msg-source-cred-'+(it.cred==='高'?'high':it.cred==='低'?'low':'mid');cred.textContent=it.cred+'可信';main.appendChild(cred);}
      if(it.snippet){const sn=document.createElement('div');sn.className='msg-source-snippet';sn.textContent=it.snippet.length>110?it.snippet.slice(0,110)+'…':it.snippet;main.appendChild(sn);}
      row.appendChild(idx);row.appendChild(main);group.appendChild(row);
    });
    list.appendChild(group);
  });
  wrap.appendChild(list);

  // 没有任何高可信来源、且存在低可信来源时，提示用户交叉核实
  if(!counts.高 && counts.低){
    const warn=document.createElement('div');
    warn.className='msg-sources-warn';
    warn.textContent='来源可信度偏低，建议交叉核实';
    list.prepend(warn);
  }

  head.addEventListener('click',()=>{
    const collapsed=wrap.classList.toggle('collapsed');
    head.setAttribute('aria-expanded',String(!collapsed));
  });
  body.appendChild(wrap);
  bindCitationLinks(bubble,items);
}

// 正文里的 [1][2] 与来源列表联动：点击滚动并高亮对应来源
function bindCitationLinks(bubble,items){
  const msgId=bubble.dataset.msgid||'';
  const byN=new Map((items||[]).map(it=>[it.n,it]));
  bubble.querySelectorAll('[data-cite]').forEach(el=>{
    const n=parseInt(el.dataset.cite,10);
    const item=byN.get(n);
    if(!item){el.classList.add('msg-cite-missing');return;}
    el.classList.add('msg-cite');
    el.setAttribute('role','button');
    el.setAttribute('tabindex','0');
    el.title=item.source?`来源 ${n}：${item.title} · ${item.source}`:`来源 ${n}：${item.title}`;
    const jump=(e)=>{
      if(e)e.preventDefault();
      const target=msgId?document.getElementById(`src-${msgId}-${n}`):null;
      if(!target)return;
      target.scrollIntoView({behavior:'smooth',block:'center'});
      target.classList.remove('msg-source-flash');
      void target.offsetWidth; // 强制重排，保证连续点击也能重放高亮动画
      target.classList.add('msg-source-flash');
    };
    el.addEventListener('click',jump);
    el.addEventListener('keydown',e=>{if(e.key==='Enter'||e.key===' '){jump(e);}});
  });
}

// 任务闭环产物：回复下方展示已保存的文件，可打开文件或所在文件夹
function renderArtifacts(bubble,artifacts){
  const list=Array.isArray(artifacts)?artifacts.filter(a=>a&&a.path):[];
  if(!list.length)return;
  const seen=new Set(),items=[];
  for(const a of list){
    const path=String(a.path||'').trim();
    if(!path||seen.has(path))continue;
    seen.add(path);
    items.push({path,title:String(a.title||'整理结果').trim(),kind:String(a.kind||'')});
  }
  if(!items.length)return;
  const body=bubble.querySelector('.msg-body')||bubble;
  const wrap=document.createElement('div');
  wrap.className='msg-artifacts';
  const head=document.createElement('div');
  head.className='msg-artifacts-head';
  head.textContent=`已生成文件 · ${items.length}`;
  wrap.appendChild(head);
  items.forEach(it=>{
    const row=document.createElement('div');row.className='msg-artifact';
    const icon=document.createElement('span');icon.className='msg-artifact-icon';icon.textContent=it.kind==='calendar'?'📅':'📄';
    const main=document.createElement('div');main.className='msg-artifact-main';
    const title=document.createElement('div');title.className='msg-artifact-title';title.textContent=it.title;
    const meta=document.createElement('div');meta.className='msg-artifact-path';meta.textContent=it.path;
    main.appendChild(title);main.appendChild(meta);
    const actions=document.createElement('div');actions.className='msg-artifact-actions';
    actions.appendChild(makeArtifactBtn('打开',it.path,'file'));
    actions.appendChild(makeArtifactBtn('所在文件夹',it.path,'folder'));
    row.appendChild(icon);row.appendChild(main);row.appendChild(actions);
    wrap.appendChild(row);
  });
  body.appendChild(wrap);
}

function makeArtifactBtn(label,path,mode){
  const btn=document.createElement('button');
  btn.type='button';btn.className='msg-artifact-btn';btn.textContent=label;
  btn.addEventListener('click',async()=>{
    const old=label;btn.disabled=true;
    try{
      const resp=await fetch('/api/files/open',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({path,mode})});
      const data=await resp.json().catch(()=>({}));
      if(!resp.ok||!data.ok)throw new Error(data.detail||'打开失败');
      btn.textContent='已打开';
    }catch(e){
      console.warn('[Chat] 打开文件失败:',e);
      btn.textContent='打开失败';
    }
    setTimeout(()=>{btn.textContent=old;btn.disabled=false;},1500);
  });
  return btn;
}
function finalizeStreamingMsg(el,text){
  const body=el.querySelector('.msg-body');
  if(body){
    body.innerHTML=renderMD(text);
    body.classList.remove('typing-cursor');
  }
  // Update actions with final text
  const oldActions=el.querySelector('.msg-actions');
  if(oldActions)oldActions.remove();
  el.appendChild(createMsgActions(text,'her'));
  // Scroll
  msgsEl.scrollTop=msgsEl.scrollHeight;
}

function showWelcome(){
  if(msgsEl.querySelector('.msg')||msgsEl.querySelector('.welcome-msg'))return;
  const w=document.createElement('div');
  w.className='welcome-msg';
  w.innerHTML=`
    <div class="welcome-icon">✦</div>
    <div class="welcome-text">
      嘿，我在呢~<br>
      说点什么吧，或者点 🎤 用语音跟我聊天
    </div>
    <div class="welcome-chips">
      <button class="welcome-chip" data-q="帮我查一下银川到北京的车票">查个车次</button>
      <button class="welcome-chip" data-q="陪我随便聊聊吧">随便聊聊</button>
      <button class="welcome-chip" data-q="今天有什么适合放松的小事？">放松一下</button>
    </div>
  `;
  w.querySelectorAll('.welcome-chip').forEach(btn=>{
    btn.onclick=()=>{ if(!sendLock) doTurn(btn.dataset.q); };
  });
  msgsEl.appendChild(w);
}

function showTyp(){const e=document.createElement('div');e.className='typing-indicator';e.id='typ';e.innerHTML='<span></span><span></span><span></span>';msgsEl.appendChild(e);msgsEl.scrollTop=msgsEl.scrollHeight}
function hideTyp(){const e=document.getElementById('typ');if(e)e.remove()}

// 文本情绪：交给 EmotionState（含否定 / 归属 / 程度词处理）；旧关键词逻辑仅作兜底
function detMood(t){
  if(window.EmotionState&&typeof window.EmotionState.analyzeText==='function'){
    try{return window.EmotionState.analyzeText(t).label;}catch(e){}
  }
  return _detMoodLegacy(t);
}

function _detMoodLegacy(t){
  const scores={happy:0,sad:0,angry:0,fearful:0,calm:0,thinking:0,embarrassed:0,affectionate:0};
  const kw={
    happy:['开心','哈哈','嘿嘿','好呀','喜欢','棒','太好了','爱你','想你','快乐','幸福','可爱','好看','不错','厉害','真棒','嘻嘻','么么','么么哒','抱抱','晚安','早安','w','耶','冲'],
    sad:['难过','伤心','累','烦','不想','孤独','一个人','失眠','心情不好','哭','眼泪','痛苦','无力','失望','难受','心累','好累','崩溃','郁闷','无聊','空虚','想哭','丧','心塞','emo'],
    angry:['生气','讨厌','烦死','气死','可恶','混蛋','太过分','不是吧','恶心','离谱','无语','滚','忍不了','受够','不管了'],
    fearful:['害怕','担心','紧张','焦虑','恐慌','不安','怎么办','不敢','压力','崩溃','悬着','忐忑'],
    calm:['嗯','好','没事','放心','慢慢','别急','冷静','深呼吸','还可以','行','随便','都行','ok','OK','嗯嗯','好的'],
    thinking:['想','呢','吗','怎么','为什么','如果','是不是','应该','或许','可能','到底','还是','也许'],
    embarrassed:['哎呀','羞','不好意思','脸红','丢人','啊这','救命','尴尬','社死','完了'],
    affectionate:['乖','宝贝','小心肝','亲','抱抱','摸摸','心疼','想你了','最爱你','我的','猪猪','臭宝']
  };
  for(const[mood,words] of Object.entries(kw)){for(const w of words){if(t.includes(w))scores[mood]+=1}}
  let best='neutral',max=0;
  for(const[mood,score] of Object.entries(scores)){if(score>max){max=score;best=mood}}
  return max>=1?best:'neutral';
}

// 语音情绪：不判断"绝对多大声/多快"，而是相对本人基线的 dB / 半音 / 语速倍率
// 没有校准档案时退回旧的绝对阈值，保证兼容
function _voiceMood(text){
  const s=_lastVoiceStats;
  if(!s||!s.speechSec||s.speechSec<0.8)return null;
  const chars=(text.match(/[\u4e00-\u9fa5a-zA-Z0-9]/g)||[]).length;
  if(chars<4)return null;
  const rate=chars/s.speechSec;            // 有效语速：字/秒（只算有人声的帧）

  const prof=window.EmotionProfile;
  if(prof&&typeof prof.voiceNormalize==='function'){
    const f=prof.voiceNormalize({f0:s.f0,f0Std:s.f0Std,avgRms:s.avgRms,noiseRms:s.noiseRms,rate});
    if(!f.ok){
      console.log('[Voice] 跳过分析（'+(f.snrDb==null?'音高/能量不足':'SNR '+(f.snrDb||0).toFixed(1)+'dB')+'）');
      return null;
    }
    let mood=null,strength=0;
    if(f.db>=3&&f.semis>=1.5&&f.rateRatio>=0.95){
      mood='happy';strength=(f.db-3)/6+Math.max(0,f.semis)/3+Math.max(0,f.rateRatio-1)/0.5;
    }else if(f.db<=-4&&f.semis<=-1.0&&f.rateRatio<=0.95){
      mood='sad';strength=(-f.db-4)/6+Math.max(0,-f.semis)/3+Math.max(0,1-f.rateRatio)/0.5;
    }else if(f.db>=2&&f.rateRatio>=1.25){
      mood='happy';strength=(f.db-2)/6+Math.max(0,f.rateRatio-1.2)/0.5;
    }else if(f.db<=-3&&f.rateRatio<=0.8){
      mood='sad';strength=(-f.db-3)/6+Math.max(0,0.9-f.rateRatio)/0.5;
    }
    // 语速基线缓慢跟随说话习惯（只在已校准后）
    if(f.calibrated&&rate>1.5&&rate<12){
      try{prof.update({voice:{rateRef:f.rateRef*0.95+rate*0.05}});}catch(e){}
    }
    const conf=Math.max(0.3,Math.min(0.85,0.35+0.2*strength));
    console.log('[Voice] dB='+f.db.toFixed(1)+' semis='+f.semis.toFixed(1)
      +' rate×'+f.rateRatio.toFixed(2)+' SNR='+(f.snrDb==null?'-':f.snrDb.toFixed(1))
      +' → '+(mood?mood+'(conf='+conf.toFixed(2)+')':'不干预'));
    return mood?{mood,confidence:conf}:null;
  }

  // 兼容旧逻辑（无 EmotionProfile 时）
  let mood=null;
  if(s.avgRms>=0.11||rate>=6.0)mood='happy';
  else if(s.avgRms<=0.03&&rate<=3.2)mood='sad';
  console.log('[Voice] avgRms='+s.avgRms.toFixed(3)+' peak='+s.peakRms.toFixed(3)
    +' speech='+s.speechSec.toFixed(1)+'s rate='+rate.toFixed(1)+'字/秒 → '+(mood||'不干预'));
  return mood?{mood,confidence:0.5}:null;
}

// 语音校准：采集 ms 毫秒自然说话，取 F0/RMS 中位数作为个人基线
window.EmotionVoiceCalibration={
  async start(ms=8000){
    try{
      if(isLis||isStt||isSheSpk||isProc)return {ok:false,error:'请等她说完或识别结束后再试'};
      if(!micStr){const ok=await initMic();if(!ok)return {ok:false,error:'麦克风不可用'};}
      if(!aCtx)return {ok:false,error:'音频未初始化'};
      if(aCtx.state==='suspended')await aCtx.resume();
      return await new Promise(resolve=>{
        let done=false;
        const f0s=[],rmss=[];
        const src=aCtx.createMediaStreamSource(micStr);
        const proc=aCtx.createScriptProcessor(4096,1,1);
        const mute=aCtx.createGain();mute.gain.value=0;
        const endAt=performance.now()+Math.max(2000,ms);
        let timer=null;
        function finish(payload){
          if(done)return;done=true;
          clearTimeout(timer);
          try{proc.onaudioprocess=null}catch(e){}
          try{proc.disconnect()}catch(e){}
          try{src.disconnect()}catch(e){}
          try{mute.disconnect()}catch(e){}
          resolve(payload);
        }
        proc.onaudioprocess=(e)=>{
          if(done)return;
          const b=e.inputBuffer.getChannelData(0);
          let rms=0;
          for(let i=0;i<b.length;i++)rms+=b[i]*b[i];
          rms=Math.sqrt(rms/b.length);
          if(rms>0.015){
            rmss.push(rms);
            const f0=_estimateF0(b,aCtx.sampleRate);
            if(f0>0)f0s.push(f0);
          }
          if(performance.now()>=endAt){
            if(rmss.length<20||f0s.length<8){
              finish({ok:false,error:'没有采集到足够语音，请靠近麦克风再试'});
              return;
            }
            const f0Ref=_median(f0s),rmsRef=_median(rmss);
            const p=(window.EmotionProfile?window.EmotionProfile.load():null);
            const rateRef=(p&&p.voice&&p.voice.rateRef)||4.5;
            if(window.EmotionProfile)window.EmotionProfile.update({voice:{f0Ref,rmsRef,rateRef,calibratedAt:Date.now()}});
            finish({ok:true,f0Ref,rmsRef,frames:f0s.length});
          }
        };
        src.connect(proc);proc.connect(mute);mute.connect(aCtx.destination);
        timer=setTimeout(()=>finish({ok:false,error:'校准超时'}),Math.max(2000,ms)+3000);
      });
    }catch(e){return {ok:false,error:(e&&e.message)||'语音校准失败'};}
  }
};

// ── 人脸情绪接入三路融合：FaceMeshModule 识别到的表情持续写入 EmotionState ──
(function bindFaceEmotionSource(){
  const fm=window.FaceMeshModule;
  if(fm&&typeof fm.onEmotionUpdate==='function'&&window.EmotionState){
    let lastReport=0;
    fm.onEmotionUpdate((data)=>{
      try{
        window.EmotionState.ingestFace(data);
        // 摄像头情绪节流上报后端（5s 一次），让 /api/emotion/fused 在非对话时也保持新鲜
        const t=Date.now();
        if(t-lastReport>=5000){lastReport=t;_reportEmotionFusion();}
      }catch(e){}
    });
  }
})();

const EMOTION_HISTORY_SIZE=10;
let _emotionHistory=[]; // { mood, role, ts }

const MOOD_SCORE={happy:2,affectionate:2,calm:1,neutral:0,thinking:0,embarrassed:-0.5,sad:-2,angry:-2,fearful:-2};

function trackEmotion(text, role, forceMood){
  const mood=forceMood||detMood(text);
  _emotionHistory.push({mood, role, ts:Date.now()});
  if(_emotionHistory.length>EMOTION_HISTORY_SIZE)_emotionHistory.shift();
  return mood;
}

function getEmotionTrend(){
  if(window.EmotionState&&typeof window.EmotionState.trend==='function'){
    try{const t=window.EmotionState.trend();if(t)return t;}catch(e){}
  }
  if(_emotionHistory.length===0)return{trend:'unknown',dominant:'neutral',score:0,intensity:0,lowCount:0};
  const userMsgs=_emotionHistory.filter(e=>e.role==='self');
  if(userMsgs.length===0)return{trend:'unknown',dominant:'neutral',score:0,intensity:0,lowCount:0};
  const recent=userMsgs.slice(-5);
  const scores=recent.map(e=>MOOD_SCORE[e.mood]||0);
  const avg=scores.reduce((a,b)=>a+b,0)/scores.length;
  const lowCount=recent.filter(e=>MOOD_SCORE[e.mood]<0).length;
  const moodCounts={};
  for(const e of recent){moodCounts[e.mood]=(moodCounts[e.mood]||0)+1}
  let dominant='neutral',max=0;
  for(const[m,c] of Object.entries(moodCounts)){if(c>max){max=c;dominant=m}}
  let trend='stable';
  if(scores.length>=3){
    const half=Math.floor(scores.length/2);
    const firstAvg=scores.slice(0,half).reduce((a,b)=>a+b,0)/half;
    const secondAvg=scores.slice(half).reduce((a,b)=>a+b,0)/(scores.length-half);
    if(secondAvg-firstAvg<=-1)trend='declining';
    else if(secondAvg-firstAvg>=1)trend='improving';
    else trend='stable';
  }
  return{trend,dominant,score:avg,intensity:Math.abs(avg),lowCount};
}

// ── 后端情绪链路：把三路来源上报给 /api/emotion/fuse，供 tone_hint 注入与桌宠轮询 ──
function _emotionPayload(){
  try{
    const d=window.EmotionState?.sourcesDetail?window.EmotionState.sourcesDetail():null;
    if(!d)return null;
    const pick=s=>(d[s]&&d[s].confidence>=0.1)?d[s]:null;
    const txt=pick('text'),voc=pick('voice'),cam=pick('face');
    return{
      text_mood:txt?txt.label:'',text_confidence:txt?txt.confidence:0,
      voice_mood:voc?voc.label:'',voice_confidence:voc?voc.confidence:0,
      camera_mood:cam?cam.label:'',camera_confidence:cam?cam.confidence:0
    };
  }catch(e){return null}
}
function _reportEmotionFusion(){
  try{
    const p=_emotionPayload();
    if(!p||(!p.text_mood&&!p.voice_mood&&!p.camera_mood))return;
    fetch('/api/emotion/fuse',{
      method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(p)
    }).catch(()=>{});
  }catch(e){}
}

function classifyInput(t){
  const s=t.trim();
  if(s.length<=2&&!/[？！?!,，。.]/.test(s))return'short';
  if(/[？?]$/.test(s)||/^(你|怎么|为什么|什么|哪个|哪|谁|多少|几|是不是|能不能|可以|有没有|会不会|那|啥)/.test(s))return'question';
  if(/(?:我想你|爱你|喜欢你|晚安|早安|么么|抱抱|最爱你|想你了|亲亲)/.test(s))return'affectionate';
  if(/(?:难过|伤心|累|烦|哭|崩溃|难受|焦虑|紧张|害怕|痛苦|郁闷|无聊|孤独|失眠|心累|压力|好烦|好累|好难|不想|想哭|丧|心塞|emo)/.test(s))return'emotional';
  if(s.length>50)return'deep';
  if(s.length<=4)return'short';
  return'react';
}

let sendLock=false,_sendLockTime=0;
function sendMsg(){
  if(sendLock){
    // 兜底：如果 sendLock 卡住超过 90 秒，强制释放
    if(Date.now()-(_sendLockTime||0)>90000){
      console.warn('sendLock stuck >90s, force releasing');
      sendLock=false;
    } else {
      return;
    }
  }
  const t=msgIn.value.trim();if(!t)return;
  msgIn.value='';clearTimeout(silTmr);speechSynthesis.cancel();isSheSpk=false;window.setVoiceIntensity(0);stopLis();doTurn(t)
}

// 打字时暂停语音监听，避免冲突
if(msgIn){
  msgIn.addEventListener('focus',()=>{if(isLis&&!isProc&&!isSheSpk)stopLis()});
  msgIn.addEventListener('blur',()=>{if(!micOff&&!isProc&&!isSheSpk&&!isLis)setTimeout(beginLis,300)});
}

async function doTurn(text, voiceMood){
  if(sendLock)return;sendLock=true;_sendLockTime=Date.now();
  _turnActionFired=false;
  document.querySelector('.welcome-msg')?.remove();
  addMsg(text,'self');hideSub();msgIn.value='';
  let userMood=detMood(text);
  if(window.EmotionState){
    // 三路融合：文本（本轮）+ 语音（本轮音量/语速）+ 人脸（摄像头持续输入）
    window.EmotionState.ingestText(text);
    if(voiceMood)window.EmotionState.ingestVoice(voiceMood);
    userMood=window.EmotionState.snapshot().label;
  }else if(voiceMood&&(userMood==='neutral'||userMood==='calm'||userMood==='thinking')){
    // 兜底：文本没给出明确情绪时，让语音的音量/语速补位（文本优先，避免误判覆盖语义）
    userMood=(typeof voiceMood==='string')?voiceMood:voiceMood.mood;
  }
  trackEmotion(text,'self',userMood);
  notifyPet(text, userMood, false);
lastInputType=classifyInput(text);lastMsgTime=Date.now();
window.setMood(userMood);setVS('thinking','思考中');
const bubble=addMsg('正在想…','her',true);

// ── 技能系统：检测是否需要调用技能 ──
let skillResult = null;
let skillUsed = null;
let skillSources = [];
let skillArtifacts = [];
let stepCount = 1;
const skillMatch = window.SkillSystem?.matchSkill(text);
if (skillMatch && skillMatch.skill) {
  skillUsed = skillMatch.skill;
  
  try {
    // 带进度动画的执行（多技能协作时会显示技能链）
    const taskResult = await window.SkillSystem.runTaskWithAnimation(text, (progress) => {
      // 进度回调 - 更新气泡文字
      if (progress.status === 'planning') {
        const introText = window.SkillSystem.getIntroText('default', 2);
        updateStreamingMsg(bubble, introText + '\n\n');
      } else if (progress.status === 'running') {
        // 运行中，显示当前步骤
        if (progress.current_step) {
          const stepIntro = window.SkillSystem.getIntroText(progress.current_step, 1);
          // 只在首次或步骤变化时更新
          const stepLabel = progress.summary || '';
          updateStreamingMsg(bubble, `${stepIntro}\n\n_${stepLabel}..._\n\n`);
        }
      }
    });
    
    if (taskResult?.ok) {
      // 获取最终结果（多技能协作时取最后一个节点的结果）
      if (taskResult.execution && taskResult.execution.results) {
        const nodeIds = Object.keys(taskResult.execution.results);
        if (nodeIds.length > 0) {
          const lastNodeId = nodeIds[nodeIds.length - 1];
          skillResult = taskResult.execution.results[lastNodeId];
          stepCount = nodeIds.length;
          // 多技能链里检索可能在中间节点，来源统一收集后再展示
          for (const nid of nodeIds) {
            const node = taskResult.execution.results[nid];
            if (Array.isArray(node?.data?.sources)) skillSources.push(...node.data.sources);
            const artifact = node?.data?.artifact;
            if (artifact && artifact.path) skillArtifacts.push(artifact);
          }
        }
      }
      // 单技能模式的结果
      if (!skillResult && taskResult.final_result) {
        skillResult = taskResult.final_result;
      }
      if (!skillSources.length && Array.isArray(taskResult.final_result?.data?.sources)) {
        skillSources = taskResult.final_result.data.sources;
      }
      if (!skillArtifacts.length && taskResult.final_result?.data?.artifact) {
        skillArtifacts.push(taskResult.final_result.data.artifact);
      }
      
      // 显示完成过渡语
      const lastSkill = stepCount > 1 ? 'collab' : (skillUsed?.name || 'default');
      const doneText = window.SkillSystem.getDoneText(
        stepCount > 1 ? 'default' : (skillUsed?.name || 'default'),
        true,
        stepCount
      );
      updateStreamingMsg(bubble, doneText + '\n\n');
    }
  } catch (e) {
    console.warn('[Chat] 技能执行失败:', e);
  } finally {
    // 技能链结束后的清理由 runTaskWithAnimation 内部处理
    if (window.setSkillActive) window.setSkillActive(null, false);
  }
}

// Interleaved TTS: start speaking first complete sentence while LLM still generating
let _earlyDone=false, _earlyBuf='', _earlySpoken='';
// ── 不完美设计：犹豫 ── 20% 概率在回复前加 1-2 秒犹豫
if(Math.random()<0.2){
  const hesitations=['嗯...','让我想想...','...'];
  const h=hesitations[Math.floor(Math.random()*hesitations.length)];
  updateStreamingMsg(bubble,h);
  await new Promise(r=>setTimeout(r,800+Math.random()*1200));
}
// ── 不完美设计：删改 ── 15% 概率先打半句再删掉重打
let _didRetype=false;

// 如果有技能结果，把结果作为参考资料传给 LLM
let llmInput = text;
if (skillResult?.output) {
  llmInput = `[参考资料]
${skillResult.output}

[用户问题]
${text}

上面的「参考资料」是系统检索到的背景材料，不是用户发来的消息。
请用你自己的话回答 [用户问题]，不要复述或点评参考资料本身。
不要直接复制粘贴，要像聊天一样自然地说出来。
如果参考资料里没有答案，就如实说不知道，不要编造。`;
}

const r=await callLLM(llmInput,(partial)=>{
  if(!_didRetype&&partial.length>4&&Math.random()<0.04){
    _didRetype=true;
    const cutAt=Math.floor(partial.length*0.6);
    updateStreamingMsg(bubble,partial.slice(0,cutAt)+' ...');
    setTimeout(()=>{
      updateStreamingMsg(bubble,partial);
      if(!_earlyDone&&partial&&partial.match(/[。！？!?]/)){
        _earlyBuf=partial;
        const idx=partial.search(/[。！？!?]/);
        const firstSent=partial.substring(0,idx+1).trim();
        if(firstSent.length>=2){
          _earlyDone=true;
          _earlySpoken=firstSent;
          const voiceMood=detMood(text);
          // 动作与首句同帧起播：动作不再等整段回复结束
          if(!_turnActionFired&&_dispatchChatAction(firstSent,detMood(firstSent)))_turnActionFired=true;
          speak(firstSent,()=>{},voiceMood,true);
        }
      }
    },600);
    return;
  }
  updateStreamingMsg(bubble,partial);
  if(!_earlyDone&&partial&&partial.match(/[。！？!?]/)){
    _earlyBuf=partial;
    const idx=partial.search(/[。！？!?]/);
    const firstSent=partial.substring(0,idx+1).trim();
    if(firstSent.length>=2){
      _earlyDone=true;
      _earlySpoken=firstSent;
      const voiceMood=detMood(text);
      console.log('⚡ Early TTS:',JSON.stringify(firstSent));
      if(!_turnActionFired&&_dispatchChatAction(firstSent,detMood(firstSent)))_turnActionFired=true;
      speak(firstSent,()=>{},voiceMood,true); // isEarly=true: no follow-up actions
    }
  }
});
if(!r){
  bubble.remove();
  let fb='嗯...你刚才说什么？再说一遍好不好~';
  if(window._memoryFacts&&window._memoryFacts.length>0){const fact=window._memoryFacts[Math.floor(Math.random()*window._memoryFacts.length)];fb='对了，你之前说过'+fact.fact+'，还记得吗？😊'}
  addMsg(fb,'her');window.setMood(detMood(fb));notifyPet(fb, detMood(fb), true);
  speak(fb,()=>{isProc=false;sendLock=false;if(!micOff){setTimeout(()=>beginLis(),50)}else setVS('off','已静音')},detMood(fb));
  return;
}
finalizeStreamingMsg(bubble,r);
renderSearchSources(bubble,{data:{sources:skillSources.length?skillSources:(skillResult?.data?.sources||[])}});
renderArtifacts(bubble,skillArtifacts.length?skillArtifacts:(skillResult?.data?.artifact?[skillResult.data.artifact]:[]));
showPendingReviewCard(); // P2：她的回复落定后，把待确认的学习成果带进对话
const herMood=trackEmotion(r,'her');
window.setMood(herMood);
notifyPet(r, herMood, true);
// 用户让她学动作时，异步触发学习（不阻塞本轮语音）
_maybeLearnAction(text);
// 每轮对话 +1 亲密度（不依赖 TTS 回调）
fetch('/api/intimacy',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({sid:sessionId,delta:1,reason:'对话'})}).then(()=>{if(window.refreshPersonaPage)window.refreshPersonaPage();}).catch(()=>{});
// Speak: if early TTS fired, chain the rest after first sentence finishes
if(_earlyDone){
  // 用实际播出的首句定位剩余内容（不能用流式 partial 长度，否则会切掉首句后的第一个字符，导致括号旁白泄漏进 TTS）
  const _pos=_earlySpoken?r.indexOf(_earlySpoken):-1;
  const rest=(_pos>=0?r.substring(_pos+_earlySpoken.length):r.substring(_earlyBuf.length)).trim();
  if(rest){
    // 早播还在请求/播放中就等它结束——否则会把正在播的第一句 abort 掉，听起来就是"没声音"
    let _waitCount=0;
    const waitThenRest=()=>{
      if(!_ttsCleanup._called){
        if(++_waitCount>300){console.warn('waitThenRest timeout, force release');isProc=false;sendLock=false;return}
        setTimeout(waitThenRest,100);return
      }
      speak(rest,()=>{
        isProc=false;sendLock=false;
        apiLoadMemory().then(()=>fetchSysPrompt());
        if(!micOff){beginLis()}else setVS('off','已静音');
      },detMood(r));
    };
    setTimeout(waitThenRest,200);
  } else {
    isProc=false;sendLock=false;
    if(!micOff)setTimeout(()=>beginLis(),500);
  }
} else {
  speak(r,()=>{
    isProc=false;sendLock=false;
    apiLoadMemory().then(()=>fetchSysPrompt());
    if(!micOff){beginLis()}else setVS('off','已静音');
  },detMood(r));
}
}

function escapeHtml(s){return s.replace(/&/g,'&amp;').replace(/</g,'&lt;').replace(/>/g,'&gt;').replace(/\n/g,'<br>')}

// ── 轻量 Markdown 渲染：表格 / 列表 / 加粗 / 行内代码 / 链接 ──
function _escMD(s){return (s||'').replace(/&/g,'&amp;').replace(/</g,'&lt;').replace(/>/g,'&gt;')}
function _inlineMD(s){
  return s
    .replace(/`([^`]+)`/g,'<code>$1</code>')
    .replace(/\*\*([^*]+)\*\*/g,'<strong>$1</strong>')
    .replace(/\[([^\]]+)\]\((https?:\/\/[^\s)]+)\)/g,'<a href="$2" target="_blank" rel="noopener noreferrer">$1</a>')
    // 引用编号 [1]：渲染成可点击角标，与下方来源列表联动（链接语法已在上面处理，不会误伤）
    .replace(/\[(\d{1,2})\](?!\()/g,'<sup data-cite="$1">$1</sup>');
}
function renderMD(text){
  const lines=(text||'').replace(/\r\n/g,'\n').split('\n');
  const out=[]; let i=0;
  const isRow=l=>/^\s*\|.*\|\s*$/.test(l);
  const isSep=l=>/^\s*\|[\s:|-]+\|\s*$/.test(l)&&l.includes('-');
  const cell=l=>_inlineMD(_escMD(l.trim()));
  while(i<lines.length){
    const line=lines[i];
    if(isRow(line)&&i+1<lines.length&&isSep(lines[i+1])){
      const head=line.split('|').slice(1,-1).map(cell);
      i+=2; const rows=[];
      while(i<lines.length&&isRow(lines[i])){
        rows.push(lines[i].split('|').slice(1,-1).map(cell)); i++;
      }
      out.push('<div class="md-table-wrap"><table class="md-table"><thead><tr>'
        +head.map(c=>`<th>${c}</th>`).join('')+'</tr></thead><tbody>'
        +rows.map(r=>'<tr>'+r.map(c=>`<td>${c}</td>`).join('')+'</tr>').join('')
        +'</tbody></table></div>');
      continue;
    }
    if(/^\s*[-*]\s+/.test(line)){
      const items=[];
      while(i<lines.length&&/^\s*[-*]\s+/.test(lines[i])){
        items.push('<li>'+cell(lines[i].replace(/^\s*[-*]\s+/,''))+'</li>'); i++;
      }
      out.push('<ul>'+items.join('')+'</ul>');
      continue;
    }
    if(/^\s*\d+[.、]\s+/.test(line)){
      const items=[];
      while(i<lines.length&&/^\s*\d+[.、]\s+/.test(lines[i])){
        items.push('<li>'+cell(lines[i].replace(/^\s*\d+[.、]\s+/,''))+'</li>'); i++;
      }
      out.push('<ol>'+items.join('')+'</ol>');
      continue;
    }
    if(!line.trim()){ i++; continue; }
    out.push('<p>'+cell(line)+'</p>');
    i++;
  }
  return out.join('');
}
window.renderMD=renderMD;

// ═══ Voice ═══
const SR=window.SpeechRecognition||window.webkitSpeechRecognition;
let rec=null,isLis=false,isSheSpk=false,isProc=false,micOff=true,sentBuf='',sentEndTmr=null,silTmr=null,zhV=null;
let sttRetryCount=0,detectedSpeech=false;
const STT_MAX_RETRIES=3;
let aCtx=null,anl=null,micStr=null,wfAnim=null;
let _bgLisAnl=null,_bgLisStr=null,_bgLisTimer=null;  // 后台打断监听


// ── STT: PCM capture → WAV encode → HTTP POST /api/stt → whisper tiny ──
let pcmProcessor=null,pcmChunks=[];
const STT_SAMPLE_RATE=16000; // whisper works best at 16kHz

// Auto-listen: after her message finishes, start listening immediately
let _autoListenTimeout=null;

function initRec(){
  return true; // AudioContext already set up in initMic
}

// VAD 统计：beginLis 逐帧采集，stopLis 结算成 _lastVoiceStats（跨函数共享）
let _vadFrameMs=16,_vadSpeechFrames=0,_vadRmsSum=0,_vadRmsPeak=0;
let _vadF0Vals=[],_vadNoiseSum=0,_vadNoiseFrames=0;

function _median(arr){
  if(!arr||!arr.length)return 0;
  const a=arr.slice().sort((x,y)=>x-y), m=a.length>>1;
  return (a.length%2)?a[m]:(a[m-1]+a[m])/2;
}

// 轻量基频估计：降采样到 8k + 自相关，足够做"相对本人音高"的归一化
function _estimateF0(buf,sr){
  const target=8000;
  const step=Math.max(1,Math.round(sr/target));
  const n=Math.min(1024,Math.floor(buf.length/step));
  if(n<256)return 0;
  const x=new Float32Array(n);
  let mean=0;
  for(let i=0;i<n;i++){
    let s=0;
    for(let j=0;j<step;j++)s+=buf[i*step+j]||0;
    x[i]=s/step;mean+=x[i];
  }
  mean/=n;
  let e0=0;
  for(let i=0;i<n;i++){x[i]-=mean;e0+=x[i]*x[i];}
  if(e0<1e-6)return 0;
  const minLag=Math.max(2,Math.floor(target/400));
  const maxLag=Math.min(n-2,Math.floor(target/70));
  let best=0,bestLag=0;
  for(let lag=minLag;lag<=maxLag;lag++){
    let corr=0;
    for(let i=0;i+lag<n;i++)corr+=x[i]*x[i+lag];
    const norm=corr/e0;
    if(norm>best){best=norm;bestLag=lag;}
  }
  if(best<0.3||!bestLag)return 0;
  return target/bestLag;
}

function beginLis(){
  if(micOff||isSheSpk||isProc||!micStr||!aCtx)return;
  if(isStt)return;   // 上一段还在识别，避免"识别中"和"聆听中"同时出现
  if(isLis)return;
  isLis=true;pcmChunks=[];sttRetryCount=0;
  setVS('listening','聆听中');
  window.setVoiceIntensity(0.05);
  
  // VAD: track consecutive silent frames to detect end of speech
  let silentFrames=0, speechFrames=0, hasSpeech=false, loudStreak=0;
  _vadRmsSum=0;_vadRmsPeak=0;_vadSpeechFrames=0;   // 人声帧的能量统计，用于低成本语音情绪判断
  _vadF0Vals=[];_vadNoiseSum=0;_vadNoiseFrames=0;  // 基频 / 噪声底统计
  _lastVoiceStats=null;
  detectedSpeech=false;
  // 每个音频块的真实时长（4096 样本），按时间换算帧数，避免不同采样率下时长跑偏
  const FRAME_MS=4096/Math.max(8000,aCtx.sampleRate)*1000;
  _vadFrameMs=FRAME_MS;
  const SILENCE_THRESHOLD=0.02; // RMS amplitude
  const SILENCE_FRAMES=Math.max(3,Math.round(500/FRAME_MS)); // ~500ms 静音判定说完（再长就明显拖反应）
  const ONSET_FRAMES=Math.max(2,Math.round(150/FRAME_MS));   // ~150ms 连续人声，滤掉键盘单击
  const MAX_FRAMES=Math.round(20000/FRAME_MS);               // 20s 硬上限
  let frameCount=0;
  
  try{
    const src=aCtx.createMediaStreamSource(micStr);
    pcmProcessor=aCtx.createScriptProcessor(4096,1,1);
    // 接到 0 增益节点再进扬声器：保活处理链，但不会把麦克风声音放出来形成回授
    const mute=aCtx.createGain();mute.gain.value=0;
    src.connect(pcmProcessor);
    pcmProcessor.connect(mute);
    mute.connect(aCtx.destination);
    pcmProcessor.onaudioprocess=(e)=>{
      if(!isLis)return;
      const inBuf=e.inputBuffer.getChannelData(0);
      // 按原始采样率录制，交给 whisper 内部重采样：
      // 原来的"每 ratio 个取一个"是直接抽样，没有抗混叠滤波，会把人声弄脏、识别成谐音字
      pcmChunks.push(new Float32Array(inBuf));
      
      // VAD: simple energy-based detection
      let rms=0;
      for(let i=0;i<inBuf.length;i++)rms+=inBuf[i]*inBuf[i];
      rms=Math.sqrt(rms/inBuf.length);
      frameCount++;
      if(rms>SILENCE_THRESHOLD){
        loudStreak++;
        silentFrames=0;
        // 连续多帧超阈值才认定是人声起点，单帧尖峰（敲键盘、碰桌子）不触发
        if(loudStreak>=ONSET_FRAMES){
          if(!hasSpeech){
            hasSpeech=true;detectedSpeech=true;
            console.log('[VAD] speech onset rms='+rms.toFixed(3));
          }
          speechFrames++;
          _vadSpeechFrames++;
          _vadRmsSum+=rms;
          if(rms>_vadRmsPeak)_vadRmsPeak=rms;
          const f0=_estimateF0(inBuf,aCtx.sampleRate);
          if(f0>0)_vadF0Vals.push(f0);
        }
      }else{
        loudStreak=0;
        _vadNoiseSum+=rms;_vadNoiseFrames++;
        if(hasSpeech)silentFrames++;
      }
      // Early trigger: speech was detected and now silent for ~450ms
      if(hasSpeech&&silentFrames>=SILENCE_FRAMES&&speechFrames>=5){stopLis()}
      if(frameCount>=MAX_FRAMES){stopLis()}
    };
    silTmr=setTimeout(()=>{if(isLis)stopLis()},15000);
  }catch(e){console.error('STT capture start failed:',e);isLis=false}
}

function stopLis(){
  isLis=false;
  clearTimeout(silTmr);silTmr=null;
  
  if(!pcmProcessor)return;
  
  // Disconnect the processor
  try{pcmProcessor.disconnect()}catch(e){}
  pcmProcessor=null;
  
  if(pcmChunks.length===0)return;
  
  // Merge all PCM chunks and encode as WAV
  let totalLen=0;
  for(const c of pcmChunks)totalLen+=c.length;
  const merged=new Float32Array(totalLen);
  let off=0;
  for(const c of pcmChunks){merged.set(c,off);off+=c.length}
  pcmChunks=[];

  // 没检测到人声 / 音频过短：不送识别（whisper 对近静音会输出幻觉词）
  const dur=merged.length/Math.max(8000,aCtx.sampleRate);
  if(!detectedSpeech||dur<0.5){
    console.log('[STT] 跳过（speech='+detectedSpeech+' dur='+dur.toFixed(2)+'s）');
    if(!micOff&&!isProc&&!isSheSpk)setTimeout(()=>beginLis(),200);
    return;
  }
  
  // 说完时把音量/语速/音高特征留下来，识别结果回来后一起判断情绪
  const f0=_median(_vadF0Vals);
  let f0Std=0;
  if(_vadF0Vals.length){
    let ss=0;
    for(const v of _vadF0Vals)ss+=(v-f0)*(v-f0);
    f0Std=Math.sqrt(ss/_vadF0Vals.length);
  }
  _lastVoiceStats={
    avgRms: _vadSpeechFrames ? _vadRmsSum/_vadSpeechFrames : 0,
    peakRms: _vadRmsPeak,
    speechSec: _vadSpeechFrames*_vadFrameMs/1000,
    f0: f0,
    f0Std: f0Std,
    noiseRms: _vadNoiseFrames ? _vadNoiseSum/_vadNoiseFrames : 0,
  };

  // Encode Float32 → Int16 WAV（用真实采样率，服务端会重采样到 16k）
  const wav=encodeWAV(merged,aCtx.sampleRate);
  const blob=new Blob([wav],{type:'audio/wav'});
  
  // 记录"说完"时刻，用于统计 说完→出声 的端到端延迟
  _lisEndAt=performance.now();
  // Send to server
  sendSTT(blob);
}

let isStt=false;
let _lisEndAt=0;
let _lastVoiceStats=null;
async function sendSTT(blob){
  if(isStt)return;
  isStt=true;
  const _t0=performance.now();
  showSub('🤖','识别中...');
  // 超时保护：模型首次加载或机器卡顿时，不能永久停在"识别中"
  const ctrl=new AbortController();
  const timer=setTimeout(()=>ctrl.abort(),25000);
  try{
    const r=await fetch('/api/stt',{method:'POST',body:blob,signal:ctrl.signal});
    const d=await r.json();
    console.log('🎧 STT result:',JSON.stringify(d));
    hideSub();
    if(d.text&&d.text.trim()){
      isProc=true;
      doTurn(d.text.trim(), _voiceMood(d.text));
    }else{
      if(!micOff&&!isProc&&!isSheSpk)setTimeout(()=>beginLis(),300);
    }
  }catch(e){
    const timeout=(e&&e.name==='AbortError');
    console.warn('STT request failed:',timeout?'超时 25s':e);
    if(timeout){showSub('⚠️','识别超时了，接着说');setTimeout(hideSub,1500)}
    else hideSub();
    if(!micOff&&!isProc&&!isSheSpk)setTimeout(()=>beginLis(),500);
  }finally{
    clearTimeout(timer);
    isStt=false;
    console.log('[STT] 端到端耗时 ' + ((performance.now()-_t0)/1000).toFixed(2) + 's');
  }
}

// Float32 → WAV (16-bit PCM)
function encodeWAV(samples,sampleRate){
  const buf=new ArrayBuffer(44+samples.length*2);
  const v=new DataView(buf);
  // RIFF header
  writeStr(v,0,'RIFF');
  v.setUint32(4,36+samples.length*2,true);
  writeStr(v,8,'WAVE');
  // fmt chunk
  writeStr(v,12,'fmt ');
  v.setUint32(16,16,true);
  v.setUint16(20,1,true);       // PCM
  v.setUint16(22,1,true);       // mono
  v.setUint32(24,sampleRate,true);
  v.setUint32(28,sampleRate*2,true);
  v.setUint16(32,2,true);
  v.setUint16(34,16,true);
  // data chunk
  writeStr(v,36,'data');
  v.setUint32(40,samples.length*2,true);
  // Write samples
  for(let i=0;i<samples.length;i++){
    const s=Math.max(-1,Math.min(1,samples[i]));
    v.setInt16(44+i*2,s<0?s*0x8000:s*0x7FFF,true);
  }
  return buf;
}
function writeStr(v,offset,str){for(let i=0;i<str.length;i++)v.setUint8(offset+i,str.charCodeAt(i))}

function toggleMic(){
  micOff=!micOff;
  const el=document.getElementById('micToggle');
  if(micOff){stopLis();stopBgListener();setVS('off','已静音');if(el){el.classList.add('active');el.title='已静音'}}
  else{setVS('off','');beginLis();if(el){el.classList.remove('active');el.title='聆听中'}}
}

// setVoiceIntensity 由 scene.js 提供，这里只是确保存在
if (!window.setVoiceIntensity) window.setVoiceIntensity = function(v){};

const dot=document.getElementById('dot'),stxt=document.getElementById('stxt');
const subBar=document.getElementById('sb'),slEl=document.getElementById('sl'),stxEl=document.getElementById('stx');
const mto=document.getElementById('mto'),wc=document.getElementById('wc'),wctx=wc.getContext('2d');

function fCV(){const v=speechSynthesis.getVoices();zhV=v.find(x=>x.name.includes('Xiaoxiao')||x.name.includes('晓晓'))||v.find(x=>x.name.includes('Xiaoyi')||x.name.includes('晓依'))||v.find(x=>x.lang==='zh-CN')||v.find(x=>x.lang.startsWith('zh'))}
if(speechSynthesis.onvoiceschanged!==undefined)speechSynthesis.onvoiceschanged=fCV;fCV();

// Updated setVS for new class names
function setVS(s,t){
  dot.className='voice-dot';
  if(s==='listening')dot.classList.add('listening');
  else if(s==='speaking')dot.classList.add('speaking');
  else if(s==='thinking')dot.classList.add('thinking');
  else dot.classList.add('off');
  stxt.textContent=t;
  window.__echoVS = s;
  // 3D 形象：聆听时前倾歪头，说话/思考/静音时回正
  if (window.setListeningPose) { try { window.setListeningPose(s === 'listening'); } catch (e) {} }
}

function showSub(l,t){slEl.textContent=l;stxEl.textContent=t;subBar.classList.add('visible')}
function hideSub(){subBar.classList.remove('visible')}

// ═══ 后台打断监听 ═══
// 当她在说话/思考时，持续监听麦克风能量。检测到人声立即中断 her 的输出
function startBgListener(){
  if(_bgLisTimer||!micStr||!aCtx)return;
  try{
    _bgLisStr=aCtx.createMediaStreamSource(micStr);
    _bgLisAnl=aCtx.createAnalyser();_bgLisAnl.fftSize=256;
    _bgLisStr.connect(_bgLisAnl);
    const buf=new Uint8Array(_bgLisAnl.frequencyBinCount);
    // 只统计人声频段（约 300–3400Hz）的能量：键盘/鼠标的高频瞬态不会误触发打断
    const binHz=aCtx.sampleRate/_bgLisAnl.fftSize;
    const loBin=Math.max(1,Math.floor(300/binHz));
    const hiBin=Math.min(buf.length-1,Math.ceil(3400/binHz));
    let energySum=0,sampleCount=0,hotStreak=0;
    const tick=()=>{
      if(!_bgLisAnl){_bgLisTimer=null;return}
      _bgLisAnl.getByteFrequencyData(buf);
      let sum=0;
      for(let i=loBin;i<=hiBin;i++)sum+=buf[i];
      const energy=sum/(hiBin-loBin+1);
      energySum+=energy;sampleCount++;
      // 每 ~10 个渲染帧检查一次窗口平均能量
      if(sampleCount>=10){
        const avg=energySum/sampleCount;
        energySum=0;sampleCount=0;
        if(avg>20&&(isSheSpk||isProc)){
          // 需连续 2 个窗口（约 300ms）都超阈值才算真的人声，避免误打断
          if(++hotStreak>=2){
            console.log('🛑 Interrupt! voice-band energy:',avg.toFixed(1));
            interruptHer();
            stopBgListener();
            return;
          }
        }else hotStreak=0;
      }
      _bgLisTimer=requestAnimationFrame(tick);
    };
    _bgLisTimer=requestAnimationFrame(tick);
  }catch(e){console.warn('Bg listener start failed:',e)}
}

function stopBgListener(){
  if(_bgLisTimer){cancelAnimationFrame(_bgLisTimer);_bgLisTimer=null}
  if(_bgLisStr){try{_bgLisStr.disconnect()}catch(e){}_bgLisStr=null}
  _bgLisAnl=null;
}

function interruptHer(){
  // 中断 TTS 播放
  if(_ttsAbort){_ttsAbort.abort();_ttsAbort=null}
  _audioQueue.forEach(({blob})=>URL.revokeObjectURL(URL.createObjectURL(blob)));
  _audioQueue=[];_isPlaying=false;
  speechSynthesis.cancel();
  isSheSpk=false;isProc=false;sendLock=false;
  window.setVoiceIntensity(0);
  hideSub();setVS('listening','打断—聆中');
  // 转为 STT 收听
  pcmChunks=[];beginLis();
}

// Waveform
function initWF(){wc.width=180;wc.height=52;drawWF()}
function drawWF(){
wfAnim=requestAnimationFrame(drawWF);
const W=wc.width,H=wc.height;wctx.clearRect(0,0,W,H);const bars=20,bw=W/bars;
if(anl&&!micOff&&isLis){
  const d=new Uint8Array(anl.frequencyBinCount);anl.getByteFrequencyData(d);
  for(let i=0;i<bars;i++){const v=d[i*2]/255,h=Math.max(2,v*H*.85);const alpha=.35+v*.65;wctx.fillStyle='rgba(96,165,250,'+alpha+')';wctx.beginPath();wctx.roundRect(i*bw+1,(H-h)/2,bw-2,h,2);wctx.fill()}
}
else if(isSheSpk){const t=Date.now()/1000;for(let i=0;i<bars;i++){const v=.3+.7*Math.abs(Math.sin(t*4+i*.5)),h=Math.max(2,v*H*.7);wctx.fillStyle='rgba(196,168,130,'+(0.35+v*.5)+')';wctx.beginPath();wctx.roundRect(i*bw+1,(H-h)/2,bw-2,h,2);wctx.fill()}}
else{const t=Date.now()/1000;for(let i=0;i<bars;i++){const v=.08+.12*Math.sin(t*1.5+i*.3),h=Math.max(2,v*H*.4);wctx.fillStyle='rgba(126,200,160,'+(0.2+v*.3)+')';wctx.beginPath();wctx.roundRect(i*bw+1,(H-h)/2,bw-2,h,2);wctx.fill()}}
}

// 显式声明音频处理链：保留回声消除 + 降噪，关闭自动增益（AGC）
// AGC 会把小声拉大、抹平音量起伏，破坏情绪判断需要的真实韵律动态
const AUDIO_CONSTRAINTS={audio:{
  echoCancellation:true,noiseSuppression:true,autoGainControl:false,channelCount:1
}};
async function _openMic(){
  try{
    return await navigator.mediaDevices.getUserMedia(AUDIO_CONSTRAINTS);
  }catch(e){
    console.warn('[Mic] 期望约束失败('+e.name+')，退回默认音频约束');
    return await navigator.mediaDevices.getUserMedia({audio:true});
  }
}

async function initMic(){
  try{
    if(!aCtx||aCtx.state==='suspended') aCtx=new(window.AudioContext||window.webkitAudioContext)();
    if(aCtx.state==='suspended') await aCtx.resume();
    micStr=await _openMic();
    const tr=micStr.getAudioTracks()[0];
    const st=(tr&&tr.getSettings)?tr.getSettings():{};
    console.log('[Mic] ready — aec='+st.echoCancellation+' ns='+st.noiseSuppression+' agc='+st.autoGainControl+' sr='+st.sampleRate);
    if(st.autoGainControl) console.warn('[Mic] 设备仍启用了 AGC（可能被驱动强制），音量起伏会被压缩，韵律特征会受影响');
    const s=aCtx.createMediaStreamSource(micStr);anl=aCtx.createAnalyser();anl.fftSize=256;s.connect(anl);
    initWF();
    return true;
  }catch(e){console.error('Mic init failed:',e);return false}
}

// TTS — 逐句播放队列
let _ttsAbort=null;
let _audioQueue=[];
let _isPlaying=false;
let _ttsGen=0; // 每次 speak 递增；旧的请求/播放回调凭 gen 判断自己是否已被接管

function _ttsCleanup(cb,isEarly,gen){
if(gen!==undefined&&gen!==_ttsGen)return; // 已被新的 speak 接管，别再清空别人的队列
if(_ttsCleanup._called)return;_ttsCleanup._called=true;
isSheSpk=false;window.setVoiceIntensity(0);hideSub();_ttsAbort=null;
_audioQueue=[];_isPlaying=false;
stopBgListener();
if(!isEarly&&cb)cb();
else if(isEarly)setTimeout(()=>{if(cb)cb()},0);
}

// 按句子语气挑一个表情脉冲（说话时逐句触发，和情绪表情叠加）
function _detectTone(s){
  if(!s)return null;
  if(/[？?]/.test(s))return 'question';
  if(/[！!]/.test(s))return 'bright';
  if(/[～~]/.test(s))return 'warm';
  if(/…|\.\.\./.test(s))return 'soft';
  if(/唉|哎|算了|其实/.test(s))return 'sigh';
  return null;
}

function _playNext(cb,gen){
  if(gen!==undefined&&gen!==_ttsGen)return;
  if(_ttsCleanup._called)return;
  if(_audioQueue.length===0){_isPlaying=false;_ttsCleanup(cb,false,gen);return}
  _isPlaying=true;
  const {blob,sentence}=(_audioQueue.shift());
  const url=URL.createObjectURL(blob);
  const audio=new Audio(url);
  audio.volume=1.0;
  audio.onplay=()=>{
    if(_lisEndAt){console.log('[E2E] 说完→出声 '+((performance.now()-_lisEndAt)/1000).toFixed(2)+'s');_lisEndAt=0}
    window.setVoiceIntensity(0.8);
    if(window.setTone)window.setTone(_detectTone(sentence));
    // 说话手势与句子起点对齐（scene.js 提供，内部有冷却与让位判断）
    if(window.onSpeechSentence)window.onSpeechSentence(sentence);
    // 每句播放开始时启动打断监听
    if(!micOff&&!isLis)startBgListener();
  };
  audio.onended=()=>{URL.revokeObjectURL(url);if(stxEl)stxEl.textContent='';_playNext(cb,gen)};
  audio.onerror=(e)=>{console.warn('Audio error:',e.target.error);URL.revokeObjectURL(url);_playNext(cb,gen)};
  audio.play().catch(err=>{console.warn('Audio play rejected:',err.message);URL.revokeObjectURL(url);if(!micOff&&!isProc&&!isSheSpk)setTimeout(()=>beginLis(),300);_playNext(cb,gen)});
}

async function speak(text,cb,moodOverride,isEarly=false){
const myGen=++_ttsGen;
_ttsCleanup._called=false;
// Debug: log what text we received from LLM
console.log('🎙 speak input:',JSON.stringify(text.slice(0,300)));
// Sanitize: strip HTML/舞台提示/控制字符，标点做规整；舞台提示如"（歪头）"不该被念出来
let clean=text.replace(/<[^>]*>/g,'').replace(/&[a-z]+;/gi,'')
  .replace(/\*\*(.+?)\*\*/g,'$1').replace(/__(.+?)__/g,'$1').replace(/`+([^`]*)`+/g,'$1')
  .replace(/（[^（）\n]{1,80}）/g,'').replace(/\([^()\n]{1,80}\)/g,'')
  .replace(/【[^【】\n]{1,80}】/g,'').replace(/〔[^〔〕\n]{1,80}〕/g,'')
  .replace(/\[[^\[\]\n]{1,80}\]/g,'').replace(/\*[^*\n]{1,60}\*/g,'')
  .replace(/[*#_]+/g,'').replace(/[\x00-\x08\x0b\x0c\x0e-\x1f\x7f-\x9f\xad]/g,'')
  .replace(/[.．]{2,}/g,'…').replace(/[~〜]/g,'～')
  .replace(/[！？]{2,}/g,m=>m.includes('？')?'？':'！').replace(/[，、；：]{2,}/g,m=>m[0])
  .replace(/\s{2,}/g,' ').trim();
console.log('🎙 speak cleaned:',JSON.stringify(clean.slice(0,300)));
if(!clean){_ttsCleanup(cb,false,myGen);return}
const voicePref=localStorage.getItem('eoh_voice')||'xiaoxiao';
const curMood=moodOverride||'neutral';
speechSynthesis.cancel();isSheSpk=true;setVS('speaking','她在说');showSub('她',clean);window.setMood(detMood(clean));window.setVoiceIntensity(0.6);
if(_ttsAbort){_ttsAbort.abort();_ttsAbort=null}
_ttsAbort=new AbortController();
const safetyTimer=setTimeout(()=>{_ttsCleanup(cb,false,myGen)},30000);

try{
  const r=await fetch('/api/tts/stream',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({text:clean,voice:voicePref,mood:curMood}),signal:_ttsAbort.signal});
  if(!r.ok)throw new Error('TTS stream '+r.status);
  const reader=r.body.getReader();const decoder=new TextDecoder();let buffer='';
  // 标记第一句话已入队（用于触发播放）
  let firstQueued=false;
  while(true){
    const{done,value}=await reader.read();if(done)break;
    buffer+=decoder.decode(value,{stream:true});const lines=buffer.split('\n');buffer=lines.pop();
    for(const line of lines){
      if(!line.startsWith('data: '))continue;const payload=line.slice(6).trim();if(payload==='[DONE]')continue;
      try{
        const chunk=JSON.parse(payload);if(chunk.error)throw new Error(chunk.error);
        if(chunk.sentence)stxEl.textContent=chunk.sentence;
        if(chunk.audio){
          const binary=atob(chunk.audio);const bytes=new Uint8Array(binary.length);
          for(let i=0;i<binary.length;i++)bytes[i]=binary.charCodeAt(i);
          const blob=new Blob([bytes],{type:chunk.format||'audio/mpeg'});
          _audioQueue.push({blob,sentence:chunk.sentence||''});
          // 第一句到达就立即开始播放
          if(!firstQueued&&!_isPlaying){firstQueued=true;_playNext(cb,myGen)}
        }
      }catch(e){if(e.message&&!e.message.includes('JSON'))throw e}
    }
  }
  // 所有句子已入队，如果还没开始播放（理论上不会，但保险起见）
  if(!firstQueued&&_audioQueue.length>0){_playNext(cb,myGen)}
}catch(e){
  clearTimeout(safetyTimer);
  if(e.name==='AbortError'){_ttsCleanup(cb,false,myGen);return}
  // Fallback: non-streaming single request
  try{
    const r2=await fetch('/api/tts',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({text:clean.slice(0,500),voice:voicePref})});if(!r2.ok)throw new Error('fallback');
    const blob=await r2.blob();_audioQueue.push({blob,sentence:''});_playNext(cb,myGen);
  }catch(e2){
    const u=new SpeechSynthesisUtterance(clean.slice(0,200));u.lang='zh-CN';
    // Apply mood-specific rate/pitch to browser TTS fallback
    const bMoods={happy:[1.15,1.10],sad:[0.85,0.92],angry:[1.20,1.15],calm:[0.88,0.95],affectionate:[0.90,1.05],cheerful:[1.15,1.10],thinking:[0.92,1.02],fearful:[0.95,1.05],serious:[0.95,0.98],depressed:[0.85,0.90],embarrassed:[0.95,1.08]};
    const p=bMoods[curMood]||[1.0,1.0];u.rate=p[0];u.pitch=p[1];u.volume=1.0;
    if(zhV)u.voice=zhV;
    u.onend=()=>_ttsCleanup(cb,false,myGen);u.onerror=()=>_ttsCleanup(cb,false,myGen);speechSynthesis.speak(u);
  }
}
}

window.toggleMic=function(){
micOff=!micOff;
sttRetryCount=0; // 手动切换时重置计数
localStorage.setItem('eoh_micOff',micOff?'1':'');
mto.classList.toggle('muted',micOff);mto.textContent=micOff?'🔇':'🎤';
const sidebarIcon=document.getElementById('micIconSidebar');
if(sidebarIcon)sidebarIcon.textContent=micOff?'🔇':'🎤';
if(micOff){clearTimeout(sentEndTmr);stopLis();setVS('off','已静音');hideSub()}
else{
  // 首次开启时初始化麦克风（需要用户交互）
  if(!micStr) initMic().then(ok=>{if(ok)setTimeout(beginLis,100)});
  else if(!isProc&&!isSheSpk)setTimeout(beginLis,300);
}
};

// ═══ Proactive Messages ═══
let proactiveTimer=null;
let lastProactiveTime=0;
const PROACTIVE_COOLDOWN=15*60*1000; // 15 minutes
let proactiveEnabled = localStorage.getItem('eoh_proactive_enabled') !== '0';
let eventRemindersEnabled = localStorage.getItem('eoh_event_reminders_enabled') !== '0';
let eventReminderTimer = null;

// ── 免打扰时段（支持跨天，例如 23:00 → 08:00） ──
function _quietMinutes(v, fallback){
  const m=/^(\d{1,2}):(\d{2})$/.exec(String(v||'').trim());
  if(!m)return fallback;
  return Math.min(23,parseInt(m[1],10))*60+Math.min(59,parseInt(m[2],10));
}

function inQuietHours(){
  if(localStorage.getItem('eoh_quiet_hours_enabled')==='0')return false;
  const start=_quietMinutes(localStorage.getItem('eoh_quiet_start'),23*60);
  const end=_quietMinutes(localStorage.getItem('eoh_quiet_end'),8*60);
  if(start===end)return false;
  const now=new Date();
  const cur=now.getHours()*60+now.getMinutes();
  return start<end ? (cur>=start&&cur<end) : (cur>=start||cur<end);
}

const PROACTIVE={
  morning:['早呀~今天也要元气满满哦','醒了吗？昨晚睡得好不好呀','早安~昨晚做梦了吗'],
  afternoon:['下午好呀~在忙什么？','有点想你了，你在干嘛呢','今天过得怎么样呀'],
  evening:['晚上好~今天辛苦了吧','吃晚饭了没？别饿着了','回来了呀~累不累'],
  night:['这么晚还没睡呀...早点休息嘛','睡不着吗？我在陪你呢','晚安前想跟你说说话~'],
  general:['你在干嘛呀~','突然想起你了','无聊了，陪我聊会儿嘛','你最近有没有什么开心的事呀','刚才在想一个事...算了忘了']
};

function getTimeContext(){
  const h=new Date().getHours();
  if(h>=5&&h<9)return'早上';
  if(h>=9&&h<12)return'上午';
  if(h>=12&&h<14)return'中午';
  if(h>=14&&h<18)return'下午';
  if(h>=18&&h<22)return'晚上';
  return'深夜';
}

function pickProactiveFallback(){
  const h=new Date().getHours();
  let pool;
  if(h>=5&&h<9)pool=PROACTIVE.morning;
  else if(h>=9&&h<18)pool=PROACTIVE.afternoon;
  else if(h>=18&&h<22)pool=PROACTIVE.evening;
  else pool=PROACTIVE.night;
  let msg=pool[Math.floor(Math.random()*pool.length)];
  if(window._memoryFacts?.length>0&&Math.random()<0.3){
    const fact=window._memoryFacts[Math.floor(Math.random()*window._memoryFacts.length)];
    msg='对了，你之前说'+fact.fact+'，后来怎么样了呀？';
  }
  return msg;
}

async function generateProactiveMsg(trigger, trend){
  const timeCtx=getTimeContext();
  const memoryCtx=(window._memoryFacts||[]).slice(0,5).map(f=>f.fact).join('；');
  const profileCtx=(window._userProfile||[]).slice(0,5).map(p=>p.key+':'+p.value).join('；');

  let userMsg;
  if(trigger==='emotion_low'){
    userMsg=`你现在要主动给对方发一条消息。现在是${timeCtx}，从最近几轮对话来看他情绪有点低落。${memoryCtx?('你知道的他最近的事：'+memoryCtx):''}自然地说一句关心的话，一两句就好，别像AI，别问他"怎么了"，陪着就好。`;
  }else if(trigger==='emotion_sudden_drop'){
    userMsg=`你现在要主动给对方发一条消息。现在是${timeCtx}，他刚才情绪突然变差了。${profileCtx?('关于他：'+profileCtx):''}自然地关心一下，别太刻意，一两句就好。`;
  }else if(trigger==='long_silence'){
    userMsg=`你现在要主动给对方发一条消息。现在是${timeCtx}，他挺久没说话了。${memoryCtx?('你知道的他最近的事：'+memoryCtx):''}随便找个话题聊，轻松点的，一两句就好。`;
  }else{
    userMsg=`你现在要主动给对方发一条消息。现在是${timeCtx}。随便说句什么都行，自然点，一两句就好。`;
  }

  try{
    const r=await fetch('/api/chat',{
      method:'POST',headers:{'Content-Type':'application/json'},
      body:JSON.stringify({sid:sessionId,message:userMsg,system_prompt:sysPrompt(),internal:true})
    });
    if(!r.ok)throw new Error(r.status);
    const reader=r.body.getReader();const decoder=new TextDecoder();let full='',buf='';
    while(true){
      const{done,value}=await reader.read();if(done)break;
      buf+=decoder.decode(value,{stream:true});const lines=buf.split('\n');buf=lines.pop();
      for(const line of lines){
        if(!line.startsWith('data: '))continue;const payload=line.slice(6).trim();
        if(payload==='[DONE]')continue;
        try{const d=JSON.parse(payload);if(d.content)full+=d.content}catch(e){}
      }
    }
    return full.trim()||pickProactiveFallback();
  }catch(e){
    console.warn('Proactive LLM fail, fallback:',e);
    return pickProactiveFallback();
  }
}

function checkProactiveTriggers(){
  if(inQuietHours())return null;
  const now=Date.now();
  const sinceLastMsg=now-lastMsgTime;
  const sinceLastProactive=now-lastProactiveTime;
  const trend=getEmotionTrend();

  // Cooldown
  if(sinceLastProactive<PROACTIVE_COOLDOWN)return null;

  // Not while busy
  if(isProc||isSheSpk||isLis||micOff)return null;

  // Priority 1: emotion sudden drop (declining trend + recent)
  if(trend.trend==='declining'&&trend.lowCount>=2&&sinceLastMsg<5*60*1000){
    return{trigger:'emotion_sudden_drop',trend};
  }

  // Priority 2: sustained low mood (3+ low messages)
  if(trend.lowCount>=3&&sinceLastMsg<10*60*1000){
    return{trigger:'emotion_low',trend};
  }

  // Priority 3: long silence (2+ hours)
  if(sinceLastMsg>=2*60*60*1000){
    return{trigger:'long_silence',trend};
  }

  // Priority 4: time-based greeting (only if 30+ min since last msg)
  if(sinceLastMsg>=30*60*1000){
    return{trigger:'time_greeting',trend};
  }

  return null;
}

function checkLateNightDismissal(){
  const h=new Date().getHours();
  if(h<23&&h>=1)return false;
  if(isProc||isSheSpk||isLis||micOff)return false;
  const sinceLastMsg=Date.now()-lastMsgTime;
  const sinceLastProactive=Date.now()-lastProactiveTime;
  if(sinceLastProactive<PROACTIVE_COOLDOWN)return false;
  if(sinceLastMsg<5*60*1000)return false; // still chatting
  if(sinceLastMsg>30*60*1000)return false; // already left
  return true;
}

function initProactive(){
  if(!proactiveEnabled)return;
  if(proactiveTimer)return;
  function schedule(){
    // Check every 60 seconds
    proactiveTimer=setTimeout(async()=>{
      // 免打扰时段内不主动开口（含深夜道别），等时段结束后再恢复
      if(inQuietHours()){schedule();return;}
      // Late-night dismissal check
      if(checkLateNightDismissal()){
        lastProactiveTime=Date.now();
        const farewells=['你先睡吧，明天再聊~','这么晚了，别熬了，晚安','明天还要起来的吧？先去睡嘛'];
        const msg=farewells[Math.floor(Math.random()*farewells.length)];
        addMsg(msg,'her');
        const mood=detMood(msg);
        notifyPet(msg,mood,true);
        trackEmotion(msg,'her');
        speak(msg,()=>{isProc=false;if(!micOff)setTimeout(()=>beginLis(),100)},mood);
        schedule();
        return;
      }
      const trigger=checkProactiveTriggers();
      if(trigger){
        lastProactiveTime=Date.now();
        lastMsgTime=Date.now();
        const msg=await generateProactiveMsg(trigger.trigger,trigger.trend);
        addMsg(msg,'her');
        const mood=detMood(msg);
        notifyPet(msg,mood,true);
        trackEmotion(msg,'her');
        speak(msg,()=>{isProc=false;if(!micOff)setTimeout(()=>beginLis(),100)},mood);
      }
      schedule();
    },60*1000);
  }
  schedule();
}

function _eventReminderKey(item){
  return `${item.id}:${item.event_at||''}`;
}

function _getRemindedEvents(){
  try{
    const arr=JSON.parse(localStorage.getItem('eoh_event_reminded')||'[]');
    return new Set(Array.isArray(arr)?arr:[]);
  }catch(e){
    return new Set();
  }
}

function _saveRemindedEvents(set){
  try{
    localStorage.setItem('eoh_event_reminded', JSON.stringify(Array.from(set).slice(-200)));
  }catch(e){}
}

async function generateEventReminder(item, diffDays){
  const when=diffDays===0?'今天':'明天';
  const fallback=`${when}你还有「${item.fact}」，别忘了哦。`;
  const userMsg=`你现在要主动提醒对方：${when}有件事——${item.fact}。自然一点，一两句就好，不要像提醒机器人，不要用引号。`;
  try{
    const r=await fetch('/api/chat',{
      method:'POST',headers:{'Content-Type':'application/json'},
      body:JSON.stringify({sid:sessionId,message:userMsg,system_prompt:sysPrompt(),internal:true})
    });
    if(!r.ok)throw new Error(r.status);
    const reader=r.body.getReader();const decoder=new TextDecoder();let full='',buf='';
    while(true){
      const{done,value}=await reader.read();if(done)break;
      buf+=decoder.decode(value,{stream:true});const lines=buf.split('\n');buf=lines.pop();
      for(const line of lines){
        if(!line.startsWith('data: '))continue;const payload=line.slice(6).trim();
        if(payload==='[DONE]')continue;
        try{const d=JSON.parse(payload);if(d.content)full+=d.content}catch(e){}
      }
    }
    return full.trim()||fallback;
  }catch(e){
    console.warn('Event reminder LLM fail, fallback:',e);
    return fallback;
  }
}

async function checkEventReminders(force=false){
  if(!eventRemindersEnabled)return;
  // 免打扰时段内先不发，下一次定时检查会等时段结束后补上
  if(inQuietHours())return;
  if(isProc||isSheSpk)return;
  if(isLis&&detectedSpeech)return; // 用户正在说话，不打断
  if(!force&&Date.now()-lastMsgTime<5*60*1000)return;
  if(!force&&Date.now()-lastProactiveTime<PROACTIVE_COOLDOWN)return;

  let items;
  try{
    const r=await fetch(`/api/timeline?sid=${encodeURIComponent(sessionId)}&limit=100`,{cache:'no-store'});
    if(!r.ok)return;
    const data=await r.json();
    items=data.items||[];
  }catch(e){
    return;
  }

  const today=new Date();today.setHours(0,0,0,0);
  const reminded=_getRemindedEvents();
  const candidates=items.filter(item=>{
    if(!item.event_at)return false;
    const d=new Date(item.event_at+'T00:00:00');
    if(Number.isNaN(d.getTime()))return false;
    const diff=Math.round((d-today)/86400000);
    return (diff===0||diff===1)&&!reminded.has(_eventReminderKey(item));
  });
  if(!candidates.length)return;

  candidates.sort((a,b)=>String(a.event_at).localeCompare(String(b.event_at)));
  const item=candidates[0];
  const d=new Date(item.event_at+'T00:00:00');
  const diffDays=Math.round((d-today)/86400000);
  const key=_eventReminderKey(item);
  const msg=await generateEventReminder(item,diffDays);

  // 生成期间状态可能变化：真正开口前再确认一次
  if(isProc||isSheSpk)return;
  if(isLis){
    if(detectedSpeech)return; // 用户已经开始说话
    stopLis(); // 只是空闲聆听，先停掉采集，避免把她自己的声音录进去
  }

  reminded.add(key);
  _saveRemindedEvents(reminded);
  lastProactiveTime=Date.now();
  lastMsgTime=Date.now();
  addMsg(msg,'her');
  const mood=detMood(msg);
  notifyPet(msg,mood,true);
  trackEmotion(msg,'her');
  speak(msg,()=>{isProc=false;if(!micOff)setTimeout(()=>beginLis(),100)},mood);
}

function initEventReminders(){
  if(eventReminderTimer)return;
  const schedule=()=>{
    eventReminderTimer=setTimeout(async()=>{
      await checkEventReminders();
      schedule();
    },5*60*1000);
  };
  setTimeout(async()=>{
    await checkEventReminders();
    schedule();
  },10000);
}

window.setProactiveEnabled=function(on){
  proactiveEnabled=!!on;
  localStorage.setItem('eoh_proactive_enabled', on?'1':'0');
  if(!on){
    if(proactiveTimer){clearTimeout(proactiveTimer);proactiveTimer=null;}
  }else{
    initProactive();
  }
};

window.setEventRemindersEnabled=function(on){
  eventRemindersEnabled=!!on;
  localStorage.setItem('eoh_event_reminders_enabled', on?'1':'0');
  if(on)setTimeout(()=>checkEventReminders(true),1500);
};

// ═══ Init ═══
async function init(){
  await apiLoadMemory();
  await fetchSysPrompt();
  const history=await apiLoadHistory();
  if(history.length>0){
    for(const h of history){
      addMsg(h.content,h.role==='assistant'?'her':'self');
    }
    msgsEl.scrollTop=msgsEl.scrollHeight;
  } else {
    showWelcome();
  }
  // 语音系统：波形动画 + STT 初始化（麦克风权限延迟到用户交互）
  initWF();
  initRec();
  // 旧拍照式情绪感知已停用: 由宠物窗口本地视频检测(MediaPipe)替代, 此处不再自动轮询云端
  // 默认静音
  if(mto){mto.classList.toggle('muted',true);mto.textContent='🔇'}
  // 如果之前开启过麦克风，自动恢复
  if(localStorage.getItem('eoh_micOff')===null&&micStr){
    setTimeout(()=>{if(!micOff)beginLis()},500);
  }
}
init();

// ═══ 学习成果入口（P2：角标 + 弹层 + 对话卡片） ═══
const _REVIEW_KIND_LABELS = { preference: '偏好', memory_fact: '记忆', skill_tip: '技巧', refusal: '拒答', capability_request: '能力申请' };

function reviewItemSummary(item) {
  let p = item.payload;
  if (typeof p === 'string') { try { p = JSON.parse(p); } catch (e) { p = {}; } }
  if (item.kind === 'preference') return p.preference || '';
  if (item.kind === 'memory_fact') return p.fact || '';
  if (item.kind === 'skill_tip') return '[' + (p.skill || '') + '] ' + (p.tip || '');
  if (item.kind === 'refusal') return '她拒绝了「' + (p.user || p.request || '').slice(0, 40) + '」' + (p.evidence_hit ? '（有依据）' : '（未见依据）');
  if (item.kind === 'capability_request') return '缺「' + (p.display_name || p.capability || '') + '」：' + (p.user || '').slice(0, 40);
  return JSON.stringify(p).slice(0, 80);
}

// 只把需要用户确认的学习成果展示出来；拒答、低分轨迹、主动提问等属于内部评审数据，不进入聊天界面
const _USER_REVIEW_KINDS = new Set(['preference', 'memory_fact', 'skill_tip', 'capability_request']);

async function fetchPendingReview() {
  try {
    const r = await fetch('/api/learning/review?status=pending');
    const d = await r.json();
    return d.ok ? d.items.filter(i => _USER_REVIEW_KINDS.has(i.kind)) : [];
  } catch (e) { return []; }
}

function makeReviewRow(item, onResolved) {
  const row = document.createElement('div');
  row.className = 'review-item-row';
  const text = document.createElement('span');
  text.className = 'ri-text';
  text.textContent = '【' + (_REVIEW_KIND_LABELS[item.kind] || item.kind) + '】' + reviewItemSummary(item);
  const okBtn = document.createElement('button');
  okBtn.className = 'ri-btn ok'; okBtn.textContent = '✓';
  okBtn.title = item.kind === 'refusal' ? '拒绝理由成立'
    : (item.kind === 'capability_request' ? '批准她去获取这项能力' : '生效');
  okBtn.onclick = () => onResolved(item.id, true, row);
  const noBtn = document.createElement('button');
  noBtn.className = 'ri-btn no'; noBtn.textContent = '✕';
  noBtn.title = item.kind === 'refusal' ? '缺乏依据，不该拒绝'
    : (item.kind === 'capability_request' ? '暂时不要这项能力' : '忽略');
  noBtn.onclick = () => onResolved(item.id, false, row);
  row.appendChild(text); row.appendChild(okBtn); row.appendChild(noBtn);
  return row;
}

async function chatResolveReview(id, approve) {
  try {
    await fetch('/api/learning/review/' + (approve ? 'approve' : 'reject'), {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ id }),
    });
  } catch (e) {}
  refreshReviewEntry();
}

// ── A. 头部角标 + 弹层 ──
async function refreshReviewEntry() {
  const badge = document.getElementById('reviewBadge');
  if (!badge) return;
  const items = await fetchPendingReview();
  badge.style.display = items.length ? '' : 'none';
  badge.textContent = items.length;
  const pop = document.getElementById('reviewPopover');
  if (pop && pop.style.display !== 'none') renderReviewPopover(pop, items);
  // 同步对话卡片：清空就移除，否则就地刷新条目
  const card = document.getElementById('reviewCard');
  if (card) {
    if (!items.length) {
      card.remove();
    } else {
      const body = card.querySelector('.msg-body');
      if (body) {
        body.querySelectorAll('.review-item-row,.rp-empty').forEach(n => n.remove());
        items.slice(0, 5).forEach(item => body.appendChild(makeReviewRow(item, chatResolveReview)));
        if (items.length > 5) {
          const more = document.createElement('div');
          more.className = 'rp-empty';
          more.textContent = '还有 ' + (items.length - 5) + ' 条，点右上角 🌱 查看';
          body.appendChild(more);
        }
      }
    }
  }
}

function renderReviewPopover(pop, items) {
  pop.innerHTML = '';
  const title = document.createElement('div');
  title.className = 'rp-title';
  title.textContent = items.length ? '待你确认的学习成果' : '学习成果';
  pop.appendChild(title);
  if (!items.length) {
    const empty = document.createElement('div');
    empty.className = 'rp-empty';
    empty.textContent = '没有待确认的内容';
    pop.appendChild(empty);
    return;
  }
  items.forEach(item => pop.appendChild(makeReviewRow(item, chatResolveReview)));
}

function initReviewEntry() {
  const btn = document.getElementById('reviewBtn');
  const pop = document.getElementById('reviewPopover');
  if (!btn || !pop) return;
  btn.addEventListener('click', async (e) => {
    e.stopPropagation();
    if (pop.style.display === 'none') {
      pop.style.display = '';
      renderReviewPopover(pop, await fetchPendingReview());
    } else {
      pop.style.display = 'none';
    }
  });
  document.addEventListener('click', (e) => {
    if (!document.getElementById('reviewEntry')?.contains(e.target)) pop.style.display = 'none';
  });
  refreshReviewEntry();
  setInterval(refreshReviewEntry, 60000);
}
initReviewEntry();

// ── B. 对话流确认卡片 ──
async function showPendingReviewCard() {
  if (document.getElementById('reviewCard')) return; // 已存在则不重复插
  const items = await fetchPendingReview();
  if (!items.length) return;
  const name = (typeof herName !== 'undefined' && herName) || '她';
  const card = document.createElement('div');
  card.className = 'msg her review-card';
  card.id = 'reviewCard';
  const header = '<div class="msg-header"><div class="msg-avatar">✦</div><span class="msg-name">' + escapeHtml(name) + '</span></div>';
  card.innerHTML = header + '<div class="msg-body"><div class="review-card-intro">我悄悄学了些东西，你看这些要记下吗？</div></div>';
  const body = card.querySelector('.msg-body');
  items.slice(0, 5).forEach(item => body.appendChild(makeReviewRow(item, chatResolveReview)));
  if (items.length > 5) {
    const more = document.createElement('div');
    more.className = 'rp-empty';
    more.textContent = '还有 ' + (items.length - 5) + ' 条，点右上角 🌱 查看';
    body.appendChild(more);
  }
  msgsEl.appendChild(card);
  msgsEl.scrollTop = msgsEl.scrollHeight;
}
