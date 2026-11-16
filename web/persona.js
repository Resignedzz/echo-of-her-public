// Persona page logic
window.loadPersonaPage = async function() {
  // Load persona data
  try {
    const [personaRes, relRes, growthRes] = await Promise.all([
      fetch('/api/persona?sid=' + sessionId),
      fetch('/api/relationship?sid=' + sessionId),
      fetch('/api/persona-growth?sid=' + sessionId)
    ]);
    const persona = personaRes.ok ? await personaRes.json() : {};
    const relationship = relRes.ok ? await relRes.json() : {};
    const growth = growthRes.ok ? await growthRes.json() : {};
    renderPersonaInfo(persona, relationship);
    renderPromptPreview(persona);
    renderGrowth(growth);
  } catch (e) {
    console.warn('load persona fail:', e);
  }
};

window.refreshPersonaPage = async function() {
  try {
    const [relRes, growthRes] = await Promise.all([
      fetch('/api/relationship?sid=' + sessionId),
      fetch('/api/persona-growth?sid=' + sessionId)
    ]);
    const relationship = relRes.ok ? await relRes.json() : {};
    const growth = growthRes.ok ? await growthRes.json() : {};
    const personaRes = await fetch('/api/persona?sid=' + sessionId);
    const persona = personaRes.ok ? await personaRes.json() : {};
    renderPersonaInfo(persona, relationship);
    renderGrowth(growth);
  } catch (e) {}
};

function renderPersonaInfo(persona, relationship) {
  const infoEl = document.getElementById('personaInfo');
  const styleEl = document.getElementById('personaStyle');
  if (!infoEl) return;

  const name = herName || localStorage.getItem('eoh_n') || '她';

  const fields = [
    { label: '名字', value: name },
    { label: '身份', value: persona.name || 'AI 伴侣' },
    { label: '关系阶段', value: relationship.stage || '初识' },
    { label: '亲密度', value: relationship.intimacy || 0 },
    { label: '对话次数', value: (relationship.message_count || 0) + ' 条' },
  ];

  infoEl.innerHTML = fields.map(f => `
    <div class="persona-info-item">
      <span class="info-label">${f.label}</span>
      <span class="info-value">${f.value}</span>
    </div>
  `).join('');

  if (styleEl) {
    styleEl.innerHTML = `
      <div class="persona-info-grid">
        <div class="persona-info-item"><span class="info-label">对话风格</span><span class="info-value">温柔、自然、口语化</span></div>
        <div class="persona-info-item"><span class="info-label">情感模式</span><span class="info-value">共情、体贴、有情绪感知</span></div>
        <div class="persona-info-item"><span class="info-label">依恋类型</span><span class="info-value">${persona.attachment_style || '温柔型'}</span></div>
        <div class="persona-info-item"><span class="info-label">回复长度</span><span class="info-value">简短自然（1-2句）</span></div>
      </div>
    `;
  }
}

function renderPromptPreview(persona) {
  const el = document.getElementById('promptPreview');
  if (!el) return;
  const name = herName || localStorage.getItem('eoh_n') || '她';
  el.textContent = typeof sysPrompt === 'function' ? sysPrompt() : `你叫${name}，一个温柔、体贴、有点俏皮的虚拟女孩...`;
}

function renderGrowth(growth) {
  if (!growth || !growth.ok) return;

  const stageEl = document.getElementById('growthStageBanner');
  const dimsEl = document.getElementById('growthDimensions');
  if (!stageEl || !dimsEl) return;

  const stage = growth.stage || {};
  const next = stage.next_stage;

  // 阶段横幅
  let progressHtml = '';
  if (next) {
    const pct = Math.round((stage.progress || 0) * 100);
    progressHtml = `
      <div class="growth-stage-progress">
        <div class="growth-stage-progress-bar">
          <div class="growth-stage-progress-fill" style="width: ${pct}%"></div>
        </div>
        <div class="growth-stage-progress-text">距离「${next.icon} ${next.stage}」还差 ${next.threshold - (growth.intimacy || 0)} 点亲密度</div>
      </div>
    `;
  } else {
    progressHtml = `<div class="growth-stage-progress-text" style="color: var(--accent); font-weight: 600;">✨ 已达到最高阶段「永恒」</div>`;
  }

  stageEl.innerHTML = `
    <div class="growth-stage-icon">${stage.icon || '🌱'}</div>
    <div class="growth-stage-info">
      <div class="growth-stage-name">${stage.stage || '初识'} · ${stage.icon || ''}</div>
      <div class="growth-stage-desc">${stage.description || ''}</div>
      ${progressHtml}
    </div>
  `;

  // 成长维度
  const dims = growth.dimensions || {};
  const dimOrder = ['openness', 'expressiveness', 'dependency', 'warmth', 'sharing', 'exclusivity'];
  dimsEl.innerHTML = dimOrder.map(key => {
    const d = dims[key];
    if (!d) return '';
    const biasText = d.level ? `${d.level}偏${d.bias}` : d.bias;
    return `
      <div class="growth-dim">
        <div class="growth-dim-header">
          <span class="growth-dim-name">${d.icon} ${d.name}</span>
          <span class="growth-dim-bias">${biasText}</span>
        </div>
        <div class="growth-dim-bar">
          <div class="growth-dim-fill" style="width: ${d.value}%"></div>
        </div>
        <div class="growth-dim-labels">
          <span>${d.left}</span>
          <span>${d.right}</span>
        </div>
      </div>
    `;
  }).join('');
}

// Import file handling
document.getElementById('importFile')?.addEventListener('change', async function() {
  const file = this.files[0];
  if (!file) return;

  const statusEl = document.getElementById('importStatus');
  if (statusEl) statusEl.textContent = '解析中...';

  try {
    const text = await file.text();
    const res = await fetch('/api/import/parse', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ content: text, filename: file.name, sid: sessionId })
    });
    const data = await res.json();
    if (data.ok) {
      statusEl.textContent = `✓ 解析完成：${data.messages || 0} 条消息`;
      // Reload persona
      window.loadPersonaPage();
    } else {
      statusEl.textContent = '✕ 解析失败：' + (data.error || '未知错误');
    }
  } catch (e) {
    statusEl.textContent = '✕ 解析出错：' + e.message;
  }
});

window.triggerExtract = async function() {
  const statusEl = document.getElementById('extractStatus');
  if (statusEl) statusEl.textContent = '提取中...';

  try {
    const history = await apiLoadHistory();
    if (history.length === 0) {
      statusEl.textContent = '暂无对话记录可提取';
      return;
    }

    const recent = history.slice(-20);
    const pairs = [];
    for (let i = 0; i < recent.length - 1; i += 2) {
      if (recent[i].role === 'user' && recent[i + 1]?.role === 'assistant') {
        pairs.push({ user: recent[i].content, assistant: recent[i + 1].content });
      }
    }

    const res = await fetch('/api/extract-facts', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        sid: sessionId,
        user_msg: pairs.map(p => p.user).join('\n'),
        ai_reply: pairs.map(p => p.assistant).join('\n')
      })
    });
    const data = await res.json();
    if (data.ok && data.facts?.length > 0) {
      statusEl.textContent = `✓ 提取到 ${data.facts.length} 条记忆`;
      await apiLoadMemory();
    } else {
      statusEl.textContent = '未提取到新记忆';
    }
  } catch (e) {
    statusEl.textContent = '✕ 提取出错：' + e.message;
  }
};
