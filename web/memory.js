// Memory page logic
window.loadMemoryPage = async function() {
  await apiLoadMemory();
  renderMemoryStats();
  renderMemoryList();
  renderProfileList();
};

let _memFilter = 'all';
let _memSearch = '';

function renderMemoryStats() {
  const facts = window._memoryFacts || [];
  const profile = window._userProfile || [];
  const el = document.getElementById('memoryStats');
  if (!el) return;

  const catCounts = {};
  facts.forEach(f => { catCounts[f.category || 'other'] = (catCounts[f.category || 'other'] || 0) + 1; });

  el.innerHTML = `
    <div class="stat-card"><div class="stat-num">${facts.length}</div><div class="stat-label">记忆总数</div></div>
    <div class="stat-card"><div class="stat-num">${profile.length}</div><div class="stat-label">画像标签</div></div>
    <div class="stat-card"><div class="stat-num">${Object.keys(catCounts).length}</div><div class="stat-label">分类数</div></div>
    <div class="stat-card"><div class="stat-num">${facts.filter(f => f.importance >= 0.7).length}</div><div class="stat-label">重要记忆</div></div>
  `;
}

function renderMemoryList() {
  const facts = window._memoryFacts || [];
  const el = document.getElementById('memoryList');
  if (!el) return;

  let filtered = facts;
  if (_memFilter !== 'all') filtered = filtered.filter(f => (f.category || 'other') === _memFilter);
  if (_memSearch) filtered = filtered.filter(f => f.fact.includes(_memSearch));

  const catLabels = { identity: '身份', preference: '偏好', habit: '习惯', emotional: '情感', work: '工作', social: '社交', other: '其他' };

  if (filtered.length === 0) {
    el.innerHTML = '<div style="text-align:center;color:var(--text3);padding:40px;font-size:0.84rem">暂无记忆</div>';
    return;
  }

  el.innerHTML = filtered.map((f, i) => `
    <div class="memory-item">
      <span class="mem-cat">${catLabels[f.category] || f.category || '其他'}</span>
      <span class="mem-text">${f.fact}</span>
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
    el.innerHTML = '<div style="color:var(--text3);font-size:0.8rem;padding:12px">暂无画像数据</div>';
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

  try {
    await fetch('/api/facts', {
      method: 'DELETE',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ sid: sessionId, fact: fact.fact })
    });
    window._memoryFacts = window._memoryFacts.filter(f => f !== fact);
    renderMemoryStats();
    renderMemoryList();
  } catch (e) {
    console.warn('delete memory fail:', e);
  }
};

// Search
document.getElementById('memorySearch')?.addEventListener('input', function() {
  _memSearch = this.value.trim();
  renderMemoryList();
});

// Filters
document.querySelectorAll('.filter-tag').forEach(btn => {
  btn.addEventListener('click', function() {
    document.querySelectorAll('.filter-tag').forEach(b => b.classList.remove('active'));
    this.classList.add('active');
    _memFilter = this.dataset.cat;
    renderMemoryList();
  });
});
