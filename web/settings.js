// Settings page logic
window.initSettingsPage = function() {
  loadLLMSettings();
  loadTTSSettings();
  loadWindowSettings();
  initEmotionToggle();
  initOpacityRange();
  initAvatarSelector();
  loadAutonomyGrants();
  loadLearningFeed();
  loadSttHotwords();
};

// ── 语音热词（保存后下一次识别立即生效） ──
async function loadSttHotwords() {
  const el = document.getElementById('sttHotwords');
  if (!el) return;
  try {
    const r = await fetch('/api/stt/hotwords');
    if (!r.ok) return;
    const d = await r.json();
    el.value = d.hotwords || '';
  } catch (e) {}
}

window.saveSttHotwords = async function() {
  const el = document.getElementById('sttHotwords');
  const status = document.getElementById('sttHotwordStatus');
  if (!el || !status) return;
  status.textContent = '保存中...';
  try {
    const r = await fetch('/api/stt/hotwords', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ hotwords: el.value }),
    });
    const d = await r.json();
    if (r.ok && d.ok) {
      el.value = d.hotwords || '';
      status.textContent = '✓ 已生效';
      setTimeout(() => { status.textContent = ''; }, 2000);
    } else {
      status.textContent = '✕ 保存失败';
    }
  } catch (e) {
    status.textContent = '✕ 保存出错: ' + e.message;
  }
};

// ── LLM Settings ──
async function loadLLMSettings() {
  try {
    const res = await fetch('/api/llm');
    if (!res.ok) return;
    const data = await res.json();
    const backend = document.getElementById('llmBackend');
    if (data.backend && backend) backend.value = data.backend;
    if (data.api_key) document.getElementById('apiKey').value = data.api_key;
    if (data.ollama_url) document.getElementById('ollamaUrl').value = data.ollama_url;
    if (data.model) document.getElementById('ollamaModel').value = data.model;
  } catch (e) {}

  // Backend toggle
  document.getElementById('llmBackend')?.addEventListener('change', function() {
    const isOllama = this.value === 'ollama';
    document.getElementById('apiKeyRow').style.display = isOllama ? 'none' : 'flex';
    document.getElementById('ollamaUrlRow').style.display = isOllama ? 'flex' : 'none';
    document.getElementById('ollamaModelRow').style.display = isOllama ? 'flex' : 'none';
  });
}

window.saveLLMSettings = async function() {
  const backend = document.getElementById('llmBackend').value;
  const statusEl = document.getElementById('llmStatus');
  statusEl.textContent = '保存中...';

  try {
    const body = { backend };
    if (backend === 'deepseek') {
      body.api_key = document.getElementById('apiKey').value;
    } else {
      body.ollama_url = document.getElementById('ollamaUrl').value;
      body.model = document.getElementById('ollamaModel').value;
    }
    const res = await fetch('/api/llm', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(body)
    });
    if (res.ok) statusEl.textContent = '✓ 已保存';
    else statusEl.textContent = '✕ 保存失败';
  } catch (e) {
    statusEl.textContent = '✕ 保存出错: ' + e.message;
  }
};

// ── TTS Settings ──
function loadTTSSettings() {
  const select = document.getElementById('ttsVoice');
  if (!select) return;
  select.value = localStorage.getItem('eoh_voice') || 'xiaoxiao';
  // 旧版本保存的音色可能已下线，回退默认并同步本地存储
  if (!select.value) {
    select.value = 'xiaoxiao';
    localStorage.setItem('eoh_voice', 'xiaoxiao');
  }
  select.addEventListener('change', function() {
    localStorage.setItem('eoh_voice', this.value);
    document.getElementById('voiceSelect').value = this.value;
  });
}

window.previewVoice = function() {
  const voice = document.getElementById('ttsVoice').value;
  localStorage.setItem('eoh_voice', voice);
  speak('你好呀，这是我试听的声音~');
};

// ── Emotion Settings ──
function initEmotionToggle() {
  document.getElementById('emotionToggle')?.addEventListener('change', function() {
    if (this.checked) {
      const interval = parseInt(document.getElementById('emotionInterval').value) || 60000;
      startEmotionMonitor(interval);
    } else {
      stopEmotionMonitor();
      document.getElementById('emotionBadge').textContent = '⏸ 已关闭';
    }
  });
}

// ── Window Settings ──
function loadWindowSettings() {
  document.getElementById('alwaysOnTop')?.addEventListener('change', async function() {
    try {
      const pinned = await window.electron?.ipcRenderer?.invoke('window-toggle-pin');
    } catch (e) {}
  });
}

function initOpacityRange() {
  const range = document.getElementById('opacityRange');
  const val = document.getElementById('opacityVal');
  range?.addEventListener('input', function() {
    val.textContent = this.value + '%';
    try {
      window.electron?.ipcRenderer?.invoke('window-toggle-opacity', this.value / 100);
    } catch (e) {}
  });
}

// ── Data Management ──
window.exportData = async function() {
  const statusEl = document.getElementById('dataStatus');
  statusEl.textContent = '导出中...';
  try {
    const [facts, profile, history] = await Promise.all([
      fetch('/api/facts?sid=' + sessionId).then(r => r.json()),
      fetch('/api/profile').then(r => r.json()),
      apiLoadHistory()
    ]);
    const data = { sessionId, facts, profile, history, exportTime: new Date().toISOString() };
    const blob = new Blob([JSON.stringify(data, null, 2)], { type: 'application/json' });
    const url = URL.createObjectURL(blob);
    const a = document.createElement('a');
    a.href = url; a.download = 'echo-of-her-export-' + Date.now() + '.json';
    a.click(); URL.revokeObjectURL(url);
    statusEl.textContent = '✓ 已导出';
  } catch (e) {
    statusEl.textContent = '✕ 导出失败: ' + e.message;
  }
};

window.clearAllData = async function() {
  const statusEl = document.getElementById('dataStatus');
  if (!confirm('确定要清除所有数据吗？此操作不可恢复。')) return;
  statusEl.textContent = '清除中...';
  try {
    await fetch('/api/facts', {
      method: 'DELETE',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ sid: sessionId, fact: '__all__' })
    });
    window._memoryFacts = [];
    window._userProfile = [];
    statusEl.textContent = '✓ 已清除';
  } catch (e) {
    statusEl.textContent = '✕ 清除失败: ' + e.message;
  }
};

// ── Avatar Selector ──
function initAvatarSelector() {
  const sel = document.getElementById('avatarSelect');
  if (!sel) return;

  // 等待 scene.js 暴露列表
  const populate = () => {
    const list = window.getAvatarList?.();
    if (!list) { setTimeout(populate, 200); return; }

    sel.innerHTML = '';
    list.forEach(a => {
      const opt = document.createElement('option');
      opt.value = a.url;
      opt.textContent = a.name;
      sel.appendChild(opt);
    });

    // 选中当前模型
    const cur = window.getCurrentAvatar();
    const match = list.find(a => a.url === cur);
    if (match) sel.value = match.url;
  };
  populate();

  sel.addEventListener('change', function() {
    if (this.value === 'custom') return;
    window.switchAvatar(this.value);
  });
}

// ── Autonomy Grants（学习系统 P2） ──
const GRANT_LABELS = {
  'memory.write':      '写入/更新记忆',
  'preference.adjust': '调整回复偏好',
  'skill.tips':        '沉淀技能技巧',
  'persona.shift':     '修改人格档案',
  'memory.delete':     '删除记忆',
};
const LEVEL_LABELS = { L0: '自主', L1: '告知', L2: '先问我' };

async function loadAutonomyGrants() {
  const box = document.getElementById('grantsList');
  if (!box) return;
  try {
    const res = await fetch('/api/learning/grants');
    const data = await res.json();
    if (!data.ok) return;
    box.innerHTML = '';
    data.grants.forEach(g => {
      const row = document.createElement('div');
      row.className = 'setting-row';
      const label = document.createElement('label');
      label.textContent = GRANT_LABELS[g.scope] || g.scope;
      const sel = document.createElement('select');
      sel.style.cssText = 'background:var(--bg-surface);border:1px solid var(--border);border-radius:var(--radius-sm);padding:4px 8px;color:var(--text-secondary);font-size:0.78rem;outline:none;';
      ['L0', 'L1', 'L2'].forEach(lv => {
        const opt = document.createElement('option');
        opt.value = lv;
        opt.textContent = lv + ' ' + LEVEL_LABELS[lv];
        if (g.level === lv) opt.selected = true;
        sel.appendChild(opt);
      });
      sel.addEventListener('change', async function() {
        try {
          await fetch('/api/learning/grants', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ scope: g.scope, level: this.value }),
          });
        } catch (e) {}
      });
      row.appendChild(label);
      row.appendChild(sel);
      box.appendChild(row);
    });
  } catch (e) {}
}

// ── Learning Feed（学习系统 P2） ──
function _fmtTime(ts) {
  if (!ts) return '';
  const d = new Date(ts * 1000);
  return (d.getMonth() + 1) + '/' + d.getDate() + ' ' +
    String(d.getHours()).padStart(2, '0') + ':' + String(d.getMinutes()).padStart(2, '0');
}

const REVIEW_KIND_LABELS = {
  preference: '偏好', memory_fact: '记忆', skill_tip: '技巧',
  skill_orchestration: '编排', proactive_question: '主动提问', refusal: '拒答',
};

function _reviewSummary(item) {
  let p = item.payload;
  if (typeof p === 'string') { try { p = JSON.parse(p); } catch (e) { p = {}; } }
  if (item.kind === 'preference') return p.preference || '';
  if (item.kind === 'memory_fact') return p.fact || '';
  if (item.kind === 'skill_tip') return '[' + (p.skill || '') + '] ' + (p.tip || '');
  if (item.kind === 'skill_orchestration') {
    const chain = (p.steps || []).map(s => s.skill).join(' → ');
    return (p.name || '编排') + '：' + chain + '（' + (p.query || '').slice(0, 40) + '）';
  }
  if (item.kind === 'proactive_question') return p.question || '';
  if (item.kind === 'refusal') return '她拒绝了「' + (p.user || p.request || '').slice(0, 40) + '」' + (p.evidence_hit ? '（有依据）' : '（未见依据）');
  return JSON.stringify(p).slice(0, 80);
}

async function loadLearningFeed() {
  const pendBox = document.getElementById('reviewPending');
  const jourBox = document.getElementById('learningJournal');
  if (!pendBox || !jourBox) return;
  try {
    const [revRes, jourRes] = await Promise.all([
      fetch('/api/learning/review?status=pending'),
      fetch('/api/learning/journal?limit=30'),
    ]);
    const rev = await revRes.json();
    const jour = await jourRes.json();

    // 待确认
    pendBox.innerHTML = '';
    if (rev.ok && rev.items.length) {
      const title = document.createElement('div');
      title.style.cssText = 'font-size:0.78rem;color:var(--text-primary);margin-bottom:6px;';
      title.textContent = '⏳ 待你确认（' + rev.items.length + '）';
      pendBox.appendChild(title);
      rev.items.forEach(item => {
        const row = document.createElement('div');
        row.style.cssText = 'display:flex;align-items:center;gap:6px;padding:6px 0;border-bottom:1px solid var(--border);font-size:0.75rem;';
        const text = document.createElement('span');
        text.style.cssText = 'flex:1;color:var(--text-secondary);line-height:1.4;';
        text.textContent = '【' + (REVIEW_KIND_LABELS[item.kind] || item.kind) + '】' + _reviewSummary(item);
        const okBtn = document.createElement('button');
        okBtn.className = 'action-btn';
        okBtn.style.cssText = 'padding:3px 10px;font-size:0.72rem;';
        okBtn.textContent = '✓';
        okBtn.onclick = () => resolveReview(item.id, true);
        const noBtn = document.createElement('button');
        noBtn.className = 'action-btn danger';
        noBtn.style.cssText = 'padding:3px 10px;font-size:0.72rem;';
        noBtn.textContent = '✕';
        noBtn.onclick = () => resolveReview(item.id, false);
        row.appendChild(text); row.appendChild(okBtn); row.appendChild(noBtn);
        pendBox.appendChild(row);
      });
    }

    // 时间线
    jourBox.innerHTML = '';
    if (jour.ok && jour.journal.length) {
      jour.journal.forEach(j => {
        const row = document.createElement('div');
        row.style.cssText = 'padding:5px 0;border-bottom:1px solid var(--border);font-size:0.72rem;color:var(--text-secondary);line-height:1.5;';
        row.textContent = _fmtTime(j.ran_at) + ' · ' + j.kind + ' · ' + (j.output_summary || '');
        jourBox.appendChild(row);
      });
    } else if (!rev.ok || !rev.items.length) {
      jourBox.innerHTML = '<div style="font-size:0.75rem;color:var(--text-secondary);">还没有学习记录，和她多聊聊吧。</div>';
    }
  } catch (e) {}
}

async function resolveReview(id, approve) {
  try {
    await fetch('/api/learning/review/' + (approve ? 'approve' : 'reject'), {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ id }),
    });
  } catch (e) {}
  loadLearningFeed();
  if (typeof refreshReviewEntry === 'function') refreshReviewEntry(); // 联动聊天页角标/卡片
}
