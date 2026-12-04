// Memory page logic
window.loadMemoryPage = async function() {
  await apiLoadMemory();
  renderMemoryStats();
  if (_memView === 'timeline') await loadMemoryTimeline();
  else renderMemoryList();
  renderProfileList();
  loadMemoryCurve();
};

let _memFilter = 'all';
let _memSearch = '';
let _memView = 'list';
let _timelineItems = [];
const MEM_CAT_LABELS = { identity: '身份', preference: '偏好', habit: '习惯', emotional: '情感', work: '工作', social: '社交', other: '其他' };

function renderMemoryStats() {
  const facts = window._memoryFacts || [];
  const profile = window._userProfile || [];
  const el = document.getElementById('memoryStats');
  if (!el) return;

  const catCounts = {};
  facts.forEach(f => { catCounts[f.category || 'other'] = (catCounts[f.category || 'other'] || 0) + 1; });

  el.innerHTML = `
    <div class="stat-card"><div class="stat-num">${facts.length}</div><div class="stat-label">事实条数</div></div>
    <div class="stat-card"><div class="stat-num">${profile.length}</div><div class="stat-label">画像字段</div></div>
    <div class="stat-card"><div class="stat-num">${Object.keys(catCounts).length}</div><div class="stat-label">记忆分类</div></div>
    <div class="stat-card"><div class="stat-num">${facts.filter(f => f.importance >= 0.7).length}</div><div class="stat-label">高重要度</div></div>
  `;
}

function renderMemoryList() {
  if (_memView === 'timeline') { renderMemoryTimeline(); return; }
  const facts = window._memoryFacts || [];
  const el = document.getElementById('memoryList');
  if (!el) return;

  let filtered = facts;
  if (_memFilter !== 'all') filtered = filtered.filter(f => (f.category || 'other') === _memFilter);
  if (_memSearch) filtered = filtered.filter(f => f.fact.includes(_memSearch));

  if (filtered.length === 0) {
    const hint = facts.length === 0
      ? '还没有记忆。多聊几次，她会把重要的事记在这里。'
      : '没有匹配的记忆，试试换个关键词或分类。';
    el.innerHTML = `<div style="text-align:center;color:var(--text3);padding:40px;font-size:0.84rem;line-height:1.7">${hint}</div>`;
    return;
  }

  el.innerHTML = filtered.map((f, i) => `
    <div class="memory-item" data-id="${f.id}">
      <span class="mem-cat">${escapeHtml(MEM_CAT_LABELS[f.category] || f.category || '其他')}</span>
      <span class="mem-text">${escapeHtml(f.fact)}</span>
      <span class="mem-importance">${(f.importance || 0.5).toFixed(1)}</span>
      <button class="mem-delete" onclick="deleteMemory(${i})" title="删除">✕</button>
    </div>
  `).join('');
}

const PROFILE_KEY_LABELS = {
  persona_growth: '人格成长', personality: '性格', intimacy: '亲密度',
  name: '名字', nickname: '称呼', preference: '偏好', preferences: '偏好',
  mood: '心情', style: '说话风格', speaking_style: '说话风格', growth: '成长记录',
};

const PROFILE_FIELD_LABELS = {
  share: '分享欲', exclusive: '专属感', warmth: '温柔度', humor: '幽默感',
  patience: '耐心', curiosity: '好奇心', initiative: '主动性',
  level: '等级', stage: '阶段', description: '描述', summary: '概述',
  style: '风格', tone: '语气', length: '回复长度', topics: '常聊话题',
};

function escapeHtml(s) {
  return String(s).replace(/[&<>"']/g, c => ({
    '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;'
  }[c]));
}

// 画像值可能是 JSON 字符串（如人格成长档案），统一转成可读的键值行
function formatProfileValue(value) {
  let v = value;
  if (typeof v === 'string') {
    const t = v.trim();
    if ((t.startsWith('{') && t.endsWith('}')) || (t.startsWith('[') && t.endsWith(']'))) {
      try { v = JSON.parse(t); } catch (e) { return escapeHtml(v); }
    } else {
      return escapeHtml(v);
    }
  }
  if (Array.isArray(v)) {
    return v.map(item => (item && typeof item === 'object') ? formatProfileValue(item) : escapeHtml(item)).join('、');
  }
  if (v && typeof v === 'object') {
    return Object.entries(v).map(([k, val]) => {
      const label = PROFILE_FIELD_LABELS[k] || k;
      const text = (val && typeof val === 'object') ? formatProfileValue(val) : escapeHtml(val);
      return `<div style="display:flex;gap:8px;font-size:0.78rem;color:var(--text2);margin-top:3px">` +
        `<span style="flex-shrink:0;color:var(--text3)">${escapeHtml(label)}</span><span>${text}</span></div>`;
    }).join('');
  }
  return escapeHtml(v);
}

function renderProfileList() {
  const profile = window._userProfile || [];
  const el = document.getElementById('profileList');
  if (!el) return;

  if (profile.length === 0) {
    el.innerHTML = '<div style="color:var(--text3);font-size:0.8rem;padding:12px;line-height:1.7">还没有画像。多聊几次后，这里会逐渐出现你的偏好和相处方式。</div>';
    return;
  }

  el.innerHTML = profile.map(p => `
    <div class="profile-item">
      <span class="prof-key">${escapeHtml(PROFILE_KEY_LABELS[p.key] || p.key)}</span>
      <span class="prof-val" style="flex:1">${formatProfileValue(p.value)}</span>
    </div>
  `).join('');
}

window.deleteMemory = async function(index) {
  const facts = window._memoryFacts || [];
  if (index < 0 || index >= facts.length) return;

  // Find the actual index in the filtered list
  let filtered = facts;
  if (_memFilter !== 'all') filtered = filtered.filter(f => (f.category || 'other') === _memFilter);
  if (_memSearch) filtered = filtered.filter(f => f.fact.includes(_memSearch));

  const fact = filtered[index];
  if (!fact) return;
  if (!confirm('确定删除这条记忆吗？\n\n' + fact.fact)) return;

  try {
    const res = await fetch('/api/facts', {
      method: 'DELETE',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ sid: sessionId, fact: fact.fact })
    });
    if (!res.ok) throw new Error('HTTP ' + res.status);
    window._memoryFacts = window._memoryFacts.filter(f => f !== fact);
    renderMemoryStats();
    renderMemoryList();
    loadMemoryCurve();
  } catch (e) {
    console.warn('delete memory fail:', e);
    alert('删除失败，请稍后重试。');
  }
};

// ── 时间线视图 ──
function _timelineFiltered() {
  let items = (_timelineItems || []).slice();
  if (_memFilter !== 'all') items = items.filter(i => (i.category || 'other') === _memFilter);
  if (_memSearch) items = items.filter(i => String(i.fact || '').includes(_memSearch));
  // 置顶优先，其余按时间倒序；与后端排序保持一致
  items.sort((a, b) => (Number(b.pinned) - Number(a.pinned)) || (Number(b.ts) - Number(a.ts)));
  return items;
}

function _timelineDay(ts) {
  const d = new Date(Number(ts) * 1000);
  return `${d.getFullYear()}年${d.getMonth() + 1}月${d.getDate()}日`;
}

function _timelineTime(ts) {
  const d = new Date(Number(ts) * 1000);
  return `${String(d.getHours()).padStart(2, '0')}:${String(d.getMinutes()).padStart(2, '0')}`;
}

function _timelineType(item) {
  if (item.event_type === 'event') return '事件';
  return MEM_CAT_LABELS[item.category] || '记忆';
}

function _eventDateLabel(value) {
  if (!value) return '';
  const d = new Date(value + 'T00:00:00');
  if (Number.isNaN(d.getTime())) return value;
  const today = new Date();
  today.setHours(0, 0, 0, 0);
  const diff = Math.round((d - today) / 86400000);
  if (diff === 0) return '今天';
  if (diff === 1) return '明天';
  if (diff > 1) return `${diff} 天后`;
  if (diff === -1) return '昨天';
  return value;
}

function _upcomingEvents(items) {
  const today = new Date();
  today.setHours(0, 0, 0, 0);
  return items
    .filter(item => {
      if (!item.event_at) return false;
      const d = new Date(item.event_at + 'T00:00:00');
      return !Number.isNaN(d.getTime()) && d >= today;
    })
    .sort((a, b) => String(a.event_at).localeCompare(String(b.event_at)));
}

function _timelineCard(item) {
  const pinned = Number(item.pinned) === 1;
  const source = String(item.source_excerpt || '').trim();
  const sourceShort = source.length > 120 ? source.slice(0, 120) + '…' : source;
  const eventDate = item.event_at
    ? `<span class="timeline-event-date" title="事件日期 ${escapeHtml(item.event_at)}">${escapeHtml(_eventDateLabel(item.event_at))}</span>`
    : '';
  return `<div class="timeline-card${pinned ? ' is-pinned' : ''}" data-id="${item.id}">
    <div class="timeline-card-head">
      <span class="timeline-type${item.event_type === 'event' ? ' is-event' : ''}">${escapeHtml(_timelineType(item))}</span>
      <span class="timeline-time">${_timelineTime(item.ts)}</span>
      ${eventDate}
      ${pinned ? '<span class="timeline-pin-badge">置顶</span>' : ''}
    </div>
    <div class="timeline-content">${escapeHtml(item.fact)}</div>
    ${source ? `<div class="timeline-source" title="${escapeHtml(source)}">因为你说过：“${escapeHtml(sourceShort)}”</div>` : ''}
    <div class="timeline-actions">
      <button type="button" onclick="toggleTimelinePin(${item.id})">${pinned ? '取消置顶' : '置顶'}</button>
      <button type="button" onclick="startTimelineEdit(${item.id})">编辑</button>
      <button type="button" class="is-danger" onclick="forgetTimelineItem(${item.id})">忘记</button>
    </div>
  </div>`;
}

function renderMemoryTimeline() {
  const el = document.getElementById('memoryTimeline');
  if (!el) return;
  const items = _timelineFiltered();
  if (!items.length) {
    const hint = (_timelineItems || []).length === 0
      ? '还没有可以组成时间线的记忆。多聊几次，她会把重要的事记在这里。'
      : '没有匹配的记忆，试试换个关键词或分类。';
    el.innerHTML = `<div class="timeline-empty">${hint}</div>`;
    return;
  }

  const upcoming = _upcomingEvents(items);
  const upcomingHtml = upcoming.length
    ? `<div class="timeline-upcoming">
        <div class="timeline-upcoming-title">接下来</div>
        ${upcoming.map(item => `<button type="button" class="timeline-upcoming-item" onclick="focusTimelineItem(${item.id})">
          <span class="timeline-upcoming-date">${escapeHtml(_eventDateLabel(item.event_at))}</span>
          <span class="timeline-upcoming-text">${escapeHtml(item.fact)}</span>
        </button>`).join('')}
      </div>`
    : '';

  const groups = new Map();
  items.forEach(item => {
    const day = _timelineDay(item.ts);
    if (!groups.has(day)) groups.set(day, []);
    groups.get(day).push(item);
  });

  el.innerHTML = upcomingHtml + Array.from(groups.entries()).map(([day, list]) => `
    <div class="timeline-group">
      <div class="timeline-date">${escapeHtml(day)}</div>
      ${list.map(_timelineCard).join('')}
    </div>
  `).join('');
}

window.focusTimelineItem = function(id) {
  const card = document.querySelector(`.timeline-card[data-id="${id}"]`);
  if (!card) return;
  card.scrollIntoView({ behavior: 'smooth', block: 'center' });
  card.classList.remove('timeline-flash');
  void card.offsetWidth;
  card.classList.add('timeline-flash');
  setTimeout(() => card.classList.remove('timeline-flash'), 1200);
};

async function loadMemoryTimeline() {
  const el = document.getElementById('memoryTimeline');
  if (!el) return;
  el.hidden = false;
  el.innerHTML = '<div class="timeline-empty">正在整理记忆…</div>';
  try {
    const resp = await fetch(`/api/timeline?sid=${encodeURIComponent(sessionId)}&limit=100`);
    if (!resp.ok) throw new Error('HTTP ' + resp.status);
    const data = await resp.json();
    _timelineItems = Array.isArray(data.items) ? data.items : [];
    renderMemoryTimeline();
  } catch (e) {
    console.warn('timeline load fail:', e);
    el.innerHTML = '<div class="timeline-empty">时间线加载失败，请稍后再试。</div>';
  }
}

function setMemoryView(view) {
  _memView = view === 'timeline' ? 'timeline' : 'list';
  document.querySelectorAll('.mem-view-btn').forEach(btn =>
    btn.classList.toggle('active', btn.dataset.view === _memView)
  );
  const list = document.getElementById('memoryList');
  const timeline = document.getElementById('memoryTimeline');
  if (list) list.hidden = _memView === 'timeline';
  if (timeline) timeline.hidden = _memView !== 'timeline';
  if (_memView === 'timeline') loadMemoryTimeline();
  else renderMemoryList();
}

async function _refreshMemoryAfterChange() {
  try {
    await apiLoadMemory();
    renderMemoryStats();
    renderProfileList();
    loadMemoryCurve();
  } catch (e) {
    console.warn('refresh memory fail:', e);
  }
}

window.toggleTimelinePin = async function(id) {
  const item = (_timelineItems || []).find(i => Number(i.id) === Number(id));
  if (!item) return;
  const next = Number(item.pinned) === 1 ? 0 : 1;
  try {
    const resp = await fetch('/api/facts/update', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ sid: sessionId, id: item.id, pinned: next === 1 })
    });
    if (!resp.ok) throw new Error('HTTP ' + resp.status);
    item.pinned = next;
    renderMemoryTimeline();
  } catch (e) {
    console.warn('pin memory fail:', e);
    alert('置顶失败，请稍后重试。');
  }
};

window.forgetTimelineItem = async function(id) {
  const item = (_timelineItems || []).find(i => Number(i.id) === Number(id));
  if (!item) return;
  if (!confirm('让她忘记这条记忆吗？\n\n' + item.fact)) return;
  try {
    const resp = await fetch('/api/facts/forget', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ sid: sessionId, id: item.id })
    });
    if (!resp.ok) throw new Error('HTTP ' + resp.status);
    _timelineItems = _timelineItems.filter(i => Number(i.id) !== Number(id));
    renderMemoryTimeline();
    await _refreshMemoryAfterChange();
  } catch (e) {
    console.warn('forget memory fail:', e);
    alert('忘记失败，请稍后重试。');
  }
};

window.startTimelineEdit = function(id) {
  const item = (_timelineItems || []).find(i => Number(i.id) === Number(id));
  const card = document.querySelector(`.timeline-card[data-id="${id}"]`);
  if (!item || !card) return;
  const content = card.querySelector('.timeline-content');
  if (!content) return;
  content.innerHTML = `<textarea class="timeline-edit-input" rows="3">${escapeHtml(item.fact)}</textarea>` +
    `<div class="timeline-edit-actions">` +
    `<button type="button" onclick="saveTimelineEdit(${id})">保存</button>` +
    `<button type="button" onclick="renderMemoryTimeline()">取消</button>` +
    `</div>`;
  const input = content.querySelector('textarea');
  if (input) {
    input.focus();
    input.setSelectionRange(input.value.length, input.value.length);
  }
};

window.saveTimelineEdit = async function(id) {
  const item = (_timelineItems || []).find(i => Number(i.id) === Number(id));
  const card = document.querySelector(`.timeline-card[data-id="${id}"]`);
  const input = card?.querySelector('textarea');
  if (!item || !input) return;
  const value = input.value.trim();
  if (!value) {
    alert('记忆内容不能为空。');
    return;
  }
  try {
    const resp = await fetch('/api/facts/update', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ sid: sessionId, id: item.id, fact: value })
    });
    if (!resp.ok) throw new Error('HTTP ' + resp.status);
    item.fact = value;
    renderMemoryTimeline();
    await _refreshMemoryAfterChange();
  } catch (e) {
    console.warn('edit memory fail:', e);
    alert('保存失败，请稍后重试。');
  }
};

document.querySelectorAll('.mem-view-btn').forEach(btn => {
  btn.addEventListener('click', () => setMemoryView(btn.dataset.view));
});

// Search
document.getElementById('memorySearch')?.addEventListener('input', function() {
  _memSearch = this.value.trim();
  if (_memView === 'timeline') renderMemoryTimeline();
  else renderMemoryList();
});

// Filters
document.querySelectorAll('.filter-tag').forEach(btn => {
  btn.addEventListener('click', function() {
    document.querySelectorAll('.filter-tag').forEach(b => b.classList.remove('active'));
    this.classList.add('active');
    _memFilter = this.dataset.cat;
    if (_memView === 'timeline') renderMemoryTimeline();
    else renderMemoryList();
  });
});

// ── 为什么记得：语义召回可视化 ──
const RECALL_EXAMPLES = ['我有什么忌口？', '我最近在忙什么？', '我喜欢什么？'];
const RECALL_STOP_CHARS = new Set('的了是在吗呢吧啊和与就都也很个这那我你他她它什'.split(''));

function _sharedBigrams(query) {
  const text = String(query || '');
  const grams = new Set();
  for (let i = 0; i < text.length - 1; i++) {
    const gram = text.slice(i, i + 2);
    // 过滤"的吗/我了/是你"这类无信息量的虚词组合
    if (gram.trim().length === 2 && [...gram].some(c => !RECALL_STOP_CHARS.has(c))) {
      grams.add(gram);
    }
  }
  return grams;
}

function _hasOverlap(fact, query) {
  const grams = _sharedBigrams(query);
  if (!grams.size) return false;
  const text = String(fact || '');
  return [...grams].some(gram => text.includes(gram));
}

// 命中的两字片段高亮，让"为什么想起它"一眼可见
function _highlightFact(fact, query) {
  const text = String(fact || '');
  const grams = _sharedBigrams(query);
  if (!grams.size) return escapeHtml(text);

  let html = '';
  let i = 0;
  while (i < text.length) {
    if (i < text.length - 1 && grams.has(text.slice(i, i + 2))) {
      let end = i + 2;
      while (end < text.length - 1 && grams.has(text.slice(end, end + 2))) end += 1;
      html += `<mark>${escapeHtml(text.slice(i, end))}</mark>`;
      i = end;
    } else {
      html += escapeHtml(text[i]);
      i += 1;
    }
  }
  return html;
}

// 用堆叠条展示三分量各自贡献了多少分
function _stackBar(match) {
  const breakdown = match.breakdown || {};
  const segments = [
    ['semantic', '语义', Number(breakdown.semantic) || 0, match.cosine],
    ['importance', '重要度', Number(breakdown.importance) || 0, match.importance],
    ['recency', '新鲜度', Number(breakdown.recency) || 0, match.recency],
  ];
  const bar = segments.map(([key, label, value]) =>
    `<span class="recall-seg recall-seg-${key}" style="width:${(value * 100).toFixed(2)}%" title="${label}贡献 ${value.toFixed(2)}"></span>`
  ).join('');
  const legend = segments.map(([key, label, value, raw]) =>
    `<span class="recall-legend-item"><i class="recall-dot recall-dot-${key}"></i>${label} <b>${value.toFixed(2)}</b>` +
    (raw != null ? `<em>${Math.round(Number(raw) * 100)}%</em>` : '') + `</span>`
  ).join('');
  return `<div class="recall-stack">${bar}</div><div class="recall-legend">${legend}</div>`;
}

function _examplesHtml(query) {
  return `<div class="recall-examples">` + RECALL_EXAMPLES
    .filter(q => q !== query)
    .slice(0, 3)
    .map(q => `<button type="button" data-q="${escapeHtml(q)}">${escapeHtml(q)}</button>`)
    .join('') + `</div>`;
}

function _emptyRecall(data, query) {
  if (data?.degraded) {
    return '<div class="recall-empty">语义模型还在准备中，稍后再试</div>';
  }

  const considered = Number(data?.considered || 0);
  const nearest = data?.nearest;
  const nearestHtml = nearest
    ? `<button type="button" class="recall-nearest" data-id="${nearest.id}">` +
      `最接近的是「${escapeHtml(nearest.fact)}」· 相似度 ${Number(nearest.cosine || 0).toFixed(2)}</button>`
    : '';
  const title = considered
    ? `在 ${considered} 条记忆里没有足够相关的`
    : '她还没有记住什么';

  return `<div class="recall-empty"><div>${title}</div>${nearestHtml}${_examplesHtml(query)}</div>`;
}

function _bindRecallExtras() {
  document.querySelectorAll('#memoryRecallResults .recall-examples button').forEach(btn => {
    btn.addEventListener('click', () => {
      const input = document.getElementById('memoryRecallInput');
      if (!input) return;
      input.value = btn.dataset.q || '';
      runMemoryRecall();
    });
  });
  document.querySelectorAll('#memoryRecallResults .recall-nearest[data-id]').forEach(btn => {
    btn.addEventListener('click', () => _focusMemoryFact(Number(btn.dataset.id)));
  });
}

function renderRecallIntro() {
  const el = document.getElementById('memoryRecallResults');
  if (!el) return;
  el.innerHTML = '<div class="recall-empty"><div>输入一句话，看看她为什么想起某条记忆</div>' +
    _examplesHtml('') + '</div>';
  _bindRecallExtras();
}

// 点击召回结果，定位到下方对应的记忆并短暂高亮
function _focusMemoryFact(id) {
  if (_memView !== 'list') setMemoryView('list');
  _memFilter = 'all';
  _memSearch = '';
  const search = document.getElementById('memorySearch');
  if (search) search.value = '';
  document.querySelectorAll('.filter-tag').forEach(b =>
    b.classList.toggle('active', b.dataset.cat === 'all')
  );
  renderMemoryList();

  requestAnimationFrame(() => {
    const item = document.querySelector(`.memory-item[data-id="${id}"]`);
    if (!item) return;
    item.scrollIntoView({ behavior: 'smooth', block: 'center' });
    item.classList.add('mem-flash');
    setTimeout(() => item.classList.remove('mem-flash'), 1200);
  });
}

function renderMemoryRecall(data, query) {
  const el = document.getElementById('memoryRecallResults');
  if (!el) return;

  const items = Array.isArray(data?.items) ? data.items : [];
  if (!items.length) {
    el.innerHTML = _emptyRecall(data, query);
    _bindRecallExtras();
    return;
  }

  const threshold = Number(data?.threshold ?? 0.3);
  const considered = Number(data?.considered || 0);
  const degradedNote = data?.degraded
    ? '<span class="recall-note">语义模型未就绪，当前为字面匹配</span>'
    : '';

  el.innerHTML =
    `<div class="recall-summary">从 ${considered || '若干'} 条记忆里筛出 ${items.length} 条` +
    `<span class="recall-threshold">相似度低于 ${threshold.toFixed(2)} 的不计入</span>${degradedNote}</div>` +
    `<div class="recall-hint">这几条会作为上下文带进下一轮对话</div>` +
    items.map(item => {
      const match = item.match || {};
      const overlap = _hasOverlap(item.fact, query);
      return `<div class="recall-item" data-id="${item.id}" title="点击定位到下方记忆">
        <div class="recall-top">
          <span class="recall-fact">${_highlightFact(item.fact, query)}</span>
          <span class="recall-badge ${overlap ? 'is-lexical' : 'is-semantic'}">${overlap ? '字面重合' : '语义相近'}</span>
          <span class="recall-score">${Number(item.score || 0).toFixed(2)}</span>
        </div>
        <div class="recall-reason">${escapeHtml(match.reason || '')}</div>
        ${_stackBar(match)}
      </div>`;
    }).join('');

  el.querySelectorAll('.recall-item[data-id]').forEach(node => {
    node.addEventListener('click', () => _focusMemoryFact(Number(node.dataset.id)));
  });
}

async function runMemoryRecall() {
  const input = document.getElementById('memoryRecallInput');
  const results = document.getElementById('memoryRecallResults');
  const btn = document.getElementById('memoryRecallBtn');
  if (!input || !results || !btn) return;

  const query = input.value.trim();
  if (!query) {
    renderRecallIntro();
    return;
  }

  btn.disabled = true;
  btn.textContent = '正在回忆…';
  results.innerHTML = '<div class="recall-empty">正在回忆…</div>';
  try {
    const resp = await fetch(
      `/api/facts/recall?sid=${encodeURIComponent(sessionId)}&q=${encodeURIComponent(query)}&k=8`
    );
    renderMemoryRecall(await resp.json(), query);
  } catch (e) {
    results.innerHTML = '<div class="recall-empty">回忆失败，请稍后再试</div>';
    console.warn('memory recall fail:', e);
  } finally {
    btn.disabled = false;
    btn.textContent = '看她想起什么';
  }
}

document.getElementById('memoryRecallBtn')?.addEventListener('click', runMemoryRecall);
document.getElementById('memoryRecallInput')?.addEventListener('keydown', function(e) {
  if (e.key === 'Enter') runMemoryRecall();
});

// 首次进入记忆页就给示例，而不是一片空白
renderRecallIntro();

// ── 记忆曲线 ──
const TIER_LABELS = { core: '核心', active: '活跃', stable: '稳固', fading: '淡化', dormant: '沉睡' };

function _sparkline(curve, nowIndex) {
  if (!Array.isArray(curve) || curve.length < 2) return '';
  const width = 120, height = 32, pad = 2;
  const innerW = width - pad * 2, innerH = height - pad * 2;
  const points = curve.map((value, i) => {
    const x = pad + innerW * (i / (curve.length - 1));
    const y = pad + innerH * (1 - Math.max(0, Math.min(1, Number(value) || 0)));
    return `${x.toFixed(1)},${y.toFixed(1)}`;
  }).join(' ');
  const idx = Math.max(0, Math.min(curve.length - 1, Number(nowIndex) || 0));
  const nowX = pad + innerW * (idx / (curve.length - 1));
  return `<svg class="curve-spark" viewBox="0 0 ${width} ${height}" preserveAspectRatio="none" aria-hidden="true">
    <line x1="${pad}" y1="${(pad + innerH * 0.7).toFixed(1)}" x2="${width - pad}" y2="${(pad + innerH * 0.7).toFixed(1)}" class="curve-baseline"/>
    <polyline points="${points}" class="curve-line"/>
    <line x1="${nowX.toFixed(1)}" y1="${pad}" x2="${nowX.toFixed(1)}" y2="${height - pad}" class="curve-now"/>
  </svg>`;
}

function renderMemoryCurve(items) {
  const el = document.getElementById('memoryCurveList');
  if (!el) return;

  if (!items.length) {
    el.innerHTML = '<div class="curve-empty">还没有可以展示的记忆</div>';
    return;
  }

  el.innerHTML = items.map(item => `
    <div class="curve-row" data-id="${item.id}" title="点击定位到下方记忆">
      <div class="curve-main">
        <div class="curve-top">
          <span class="curve-fact">${escapeHtml(item.fact)}</span>
          <span class="curve-tier tier-${item.tier}">${TIER_LABELS[item.tier] || item.tier}</span>
        </div>
        <div class="curve-meta">印记 ${Math.round((item.retention || 0) * 100)}% · 半衰期 ${Math.round(item.half_life_days || 0)} 天 · 想起 ${item.ref_count || 0} 次</div>
      </div>
      ${_sparkline(item.curve, item.now_index)}
    </div>
  `).join('');

  el.querySelectorAll('.curve-row[data-id]').forEach(node => {
    node.addEventListener('click', () => _focusMemoryFact(Number(node.dataset.id)));
  });
}

async function loadMemoryCurve() {
  const el = document.getElementById('memoryCurveList');
  if (!el) return;
  try {
    const resp = await fetch(
      `/api/facts/strength?sid=${encodeURIComponent(sessionId)}&limit=8&horizon_days=90`
    );
    renderMemoryCurve((await resp.json())?.items || []);
  } catch (e) {
    console.warn('memory curve fail:', e);
    el.innerHTML = '<div class="curve-empty">加载记忆曲线失败</div>';
  }
}

