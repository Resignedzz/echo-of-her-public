// Settings page logic
window.initSettingsPage = function() {
  loadLLMSettings();
  loadTTSSettings();
  loadWindowSettings();
  initEmotionToggle();
  initProactiveSettings();
  initQuietHoursSettings();
  initOpacityRange();
  initAvatarSelector();
  loadAutonomyGrants();
  loadCapabilities();
  bindReloadSkills();
  loadTools();
  loadMcpServers();
  bindMcpAdd();
  loadLearningFeed();
  loadSttHotwords();
};

// ── 重新扫描技能目录（新增/覆盖同名技能，不删除） ──
function bindReloadSkills() {
  const btn = document.getElementById('reloadSkillsBtn');
  if (!btn || btn.dataset.bound) return;
  btn.dataset.bound = '1';
  btn.addEventListener('click', async () => {
    const note = document.getElementById('toolNote');
    const old = btn.textContent;
    btn.disabled = true;
    btn.textContent = '扫描中…';
    try {
      const r = await fetch('/api/skills/reload', { method: 'POST' });
      const d = await r.json();
      const parts = [];
      if ((d.added || []).length) parts.push(`新增 ${d.added.length}`);
      if ((d.updated || []).length) parts.push(`更新 ${d.updated.length}`);
      if ((d.errors || []).length) parts.push(`失败 ${d.errors.length}`);
      if (note) note.textContent = parts.length ? parts.join(' · ') : '没有发现可加载的技能';
      await loadTools();
    } catch (e) {
      if (note) note.textContent = '扫描失败：' + e.message;
    } finally {
      btn.disabled = false;
      btn.textContent = old;
    }
  });
}

// ── MCP 工具服务器（stdio） ──
async function loadMcpServers() {
  const box = document.getElementById('mcpServers');
  if (!box) return;
  try {
    const r = await fetch('/api/mcp/servers');
    const d = await r.json();
    box.innerHTML = '';
    const servers = d.servers || [];
    if (!servers.length) {
      const empty = document.createElement('div');
      empty.style.cssText = 'font-size:0.68rem;color:var(--text-secondary);';
      empty.textContent = '还没有安装 MCP 服务器';
      box.appendChild(empty);
    }
    servers.forEach(s => box.appendChild(mcpServerRow(s)));
  } catch (e) {
    box.textContent = '读取失败：' + e.message;
  }
}

function _mcpBtn(text, onClick) {
  const b = document.createElement('button');
  b.textContent = text;
  b.style.cssText = 'font-size:0.66rem;padding:2px 8px;border-radius:6px;border:1px solid var(--border-color);background:transparent;color:var(--text-secondary);cursor:pointer;flex:none;';
  b.addEventListener('click', onClick);
  return b;
}

function mcpServerRow(s) {
  const row = document.createElement('div');
  row.style.cssText = 'display:flex;align-items:center;gap:6px;padding:5px 0;border-bottom:1px dashed var(--border-color);opacity:' + (s.enabled ? '1' : '0.5');

  const info = document.createElement('div');
  info.style.cssText = 'flex:1;min-width:0;';
  const name = document.createElement('div');
  name.style.cssText = 'font-size:0.72rem;font-weight:600;';
  name.textContent = `${s.name} · ${(s.tools || []).length} 个工具`;
  const meta = document.createElement('div');
  meta.style.cssText = 'font-size:0.64rem;color:var(--text-secondary);white-space:nowrap;overflow:hidden;text-overflow:ellipsis;';
  meta.textContent = s.last_error || `${s.command} ${(s.args || []).join(' ')}`;
  info.append(name, meta);

  const toggle = _mcpBtn(s.enabled ? '停用' : '启用', async () => {
    await fetch(`/api/mcp/servers/${encodeURIComponent(s.name)}/enabled`, {
      method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ enabled: !s.enabled }),
    });
    await loadMcpServers();
    await loadTools();
  });

  const refresh = _mcpBtn('刷新', async () => {
    const note = document.getElementById('mcpNote');
    if (note) note.textContent = '正在连接…';
    const r = await fetch(`/api/mcp/servers/${encodeURIComponent(s.name)}/refresh`, { method: 'POST' });
    const d = await r.json();
    if (note) {
      note.textContent = d.ok
        ? `已刷新：${(d.server.tools || []).length} 个工具`
        : ('刷新失败：' + (d.detail || r.status));
    }
    await loadMcpServers();
    await loadTools();
  });

  const del = _mcpBtn('卸载', async () => {
    if (!confirm(`卸载 MCP 服务器「${s.name}」？`)) return;
    await fetch(`/api/mcp/servers/${encodeURIComponent(s.name)}`, { method: 'DELETE' });
    await loadMcpServers();
    await loadTools();
  });

  row.append(info, toggle, refresh, del);
  return row;
}

function bindMcpAdd() {
  const btn = document.getElementById('mcpAddBtn');
  if (!btn || btn.dataset.bound) return;
  btn.dataset.bound = '1';
  btn.addEventListener('click', async () => {
    const note = document.getElementById('mcpNote');
    const name = (document.getElementById('mcpName').value || '').trim();
    const command = (document.getElementById('mcpCommand').value || '').trim();
    const args = (document.getElementById('mcpArgs').value || '').trim()
      .split(/\s+/).filter(Boolean);
    if (!name || !command) {
      if (note) note.textContent = '名称和命令不能为空';
      return;
    }
    const old = btn.textContent;
    btn.disabled = true;
    btn.textContent = '安装中…';
    try {
      const r = await fetch('/api/mcp/servers', {
        method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ name, command, args }),
      });
      const d = await r.json();
      if (!r.ok) {
        if (note) note.textContent = '安装失败：' + (d.detail || r.status);
        return;
      }
      if (note) note.textContent = `已安装：发现 ${(d.server.tools || []).length} 个工具`;
      document.getElementById('mcpName').value = '';
      document.getElementById('mcpCommand').value = '';
      document.getElementById('mcpArgs').value = '';
      await loadMcpServers();
      await loadTools();
    } catch (e) {
      if (note) note.textContent = '安装失败：' + e.message;
    } finally {
      btn.disabled = false;
      btn.textContent = old;
    }
  });
}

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
function syncLLMRows() {
  const backendEl = document.getElementById('llmBackend');
  if (!backendEl) return;
  const isOllama = backendEl.value === 'ollama';
  const apiKeyRow = document.getElementById('apiKeyRow');
  const ollamaUrlRow = document.getElementById('ollamaUrlRow');
  const ollamaModelRow = document.getElementById('ollamaModelRow');
  if (apiKeyRow) apiKeyRow.style.display = isOllama ? 'none' : 'flex';
  if (ollamaUrlRow) ollamaUrlRow.style.display = isOllama ? 'flex' : 'none';
  if (ollamaModelRow) ollamaModelRow.style.display = isOllama ? 'flex' : 'none';
}

async function loadLLMSettings() {
  const backendEl = document.getElementById('llmBackend');
  try {
    const res = await fetch('/api/llm');
    if (!res.ok) return;
    const data = await res.json();
    if (data.backend && backendEl) backendEl.value = data.backend;
    if (data.api_key) document.getElementById('apiKey').value = data.api_key;
    if (data.ollama_url) document.getElementById('ollamaUrl').value = data.ollama_url;
    if (data.model) document.getElementById('ollamaModel').value = data.model;
  } catch (e) {
    console.warn('load LLM settings fail:', e);
  }

  syncLLMRows();
  if (backendEl && !backendEl.dataset.bound) {
    backendEl.dataset.bound = '1';
    backendEl.addEventListener('change', syncLLMRows);
  }
}

window.checkLLMConnection = async function() {
  const statusEl = document.getElementById('llmStatus');
  if (!statusEl) return;
  statusEl.textContent = '检查中...';
  try {
    const res = await fetch('/api/llm', { cache: 'no-store' });
    if (!res.ok) throw new Error('HTTP ' + res.status);
    const data = await res.json();
    if (data.backend === 'deepseek' && !data.api_key) {
      statusEl.textContent = '✕ 还没配置 API Key';
      return;
    }
    const name = data.backend === 'ollama' ? (data.model || 'Ollama') : 'DeepSeek';
    statusEl.textContent = '✓ 配置完整：' + name;
  } catch (e) {
    statusEl.textContent = '✕ 后端未连接';
  }
};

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
    if (res.ok) {
      statusEl.textContent = '✓ 已保存';
      if (window.checkConnection) window.checkConnection();
      setTimeout(() => {
        if (statusEl.textContent === '✓ 已保存') statusEl.textContent = '';
      }, 2000);
    } else {
      let detail = '';
      try {
        const data = await res.json();
        detail = data.detail || data.error || '';
      } catch (e) {}
      statusEl.textContent = '✕ 保存失败' + (detail ? '：' + detail : '');
    }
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

// ── 陪伴节奏（主动消息 / 事件前提醒） ──
function initProactiveSettings() {
  const proactiveEl = document.getElementById('proactiveToggle');
  const eventEl = document.getElementById('eventReminderToggle');

  if (proactiveEl && !proactiveEl.dataset.bound) {
    proactiveEl.dataset.bound = '1';
    proactiveEl.checked = localStorage.getItem('eoh_proactive_enabled') !== '0';
    proactiveEl.addEventListener('change', function() {
      if (window.setProactiveEnabled) window.setProactiveEnabled(this.checked);
      else localStorage.setItem('eoh_proactive_enabled', this.checked ? '1' : '0');
      if (!this.checked && eventEl) {
        // 关闭主动消息时，事件提醒也一并停掉，避免她仍突然开口
        eventEl.checked = false;
        if (window.setEventRemindersEnabled) window.setEventRemindersEnabled(false);
        else localStorage.setItem('eoh_event_reminders_enabled', '0');
      }
    });
  }

  if (eventEl && !eventEl.dataset.bound) {
    eventEl.dataset.bound = '1';
    eventEl.checked = localStorage.getItem('eoh_event_reminders_enabled') !== '0';
    eventEl.addEventListener('change', function() {
      if (window.setEventRemindersEnabled) window.setEventRemindersEnabled(this.checked);
      else localStorage.setItem('eoh_event_reminders_enabled', this.checked ? '1' : '0');
      // 打开事件提醒时，总开关也要有主动消息能力
      if (this.checked && proactiveEl && !proactiveEl.checked) {
        proactiveEl.checked = true;
        if (window.setProactiveEnabled) window.setProactiveEnabled(true);
        else localStorage.setItem('eoh_proactive_enabled', '1');
      }
    });
  }
}

// ── 免打扰时段（仅影响她主动开口，不影响正常回复） ──
function initQuietHoursSettings() {
  const toggle = document.getElementById('quietHoursToggle');
  const start = document.getElementById('quietStart');
  const end = document.getElementById('quietEnd');
  const row = document.getElementById('quietHoursRange');
  if (!toggle || !start || !end) return;

  toggle.checked = localStorage.getItem('eoh_quiet_hours_enabled') !== '0';
  start.value = localStorage.getItem('eoh_quiet_start') || '23:00';
  end.value = localStorage.getItem('eoh_quiet_end') || '08:00';

  const sync = () => {
    start.disabled = !toggle.checked;
    end.disabled = !toggle.checked;
    if (row) row.style.opacity = toggle.checked ? '1' : '0.45';
  };
  sync();

  if (!toggle.dataset.bound) {
    toggle.dataset.bound = '1';
    toggle.addEventListener('change', function() {
      localStorage.setItem('eoh_quiet_hours_enabled', this.checked ? '1' : '0');
      sync();
    });
    const save = () => {
      localStorage.setItem('eoh_quiet_start', start.value || '23:00');
      localStorage.setItem('eoh_quiet_end', end.value || '08:00');
    };
    start.addEventListener('change', save);
    end.addEventListener('change', save);
  }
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

// ── 能力清单（D：会什么 / 缺什么 / 待批） ──
const CAP_STATUS_LABELS = {
  available: '现在能做', granted: '已授权', pending: '待你确认',
  missing: '还没有', blocked: '授权也做不到', disabled: '已停用',
};

async function loadCapabilities() {
  const box = document.getElementById('capabilityList');
  if (!box) return;
  try {
    const sid = (typeof sessionId !== 'undefined' && sessionId)
      || localStorage.getItem('eoh_sid') || '';
    const r = await fetch('/api/capabilities?sid=' + encodeURIComponent(sid));
    const d = await r.json();
    if (!d.ok) return;
    box.innerHTML = '';
    (d.capabilities || []).forEach(c => {
      const row = document.createElement('div');
      row.style.cssText = 'padding:6px 0;border-bottom:1px solid var(--border);font-size:0.75rem;line-height:1.45;';
      const head = document.createElement('div');
      head.style.cssText = 'display:flex;align-items:center;gap:6px;';
      const name = document.createElement('span');
      name.style.cssText = 'flex:1;color:var(--text-primary);';
      name.textContent = c.display_name || c.name;
      const tag = document.createElement('span');
      tag.textContent = CAP_STATUS_LABELS[c.status] || c.status;
      tag.style.cssText = 'font-size:0.68rem;color:var(--text-secondary);border:1px solid var(--border);border-radius:8px;padding:1px 6px;white-space:nowrap;';
      if (c.status === 'missing') tag.style.color = '#e0a800';
      if (c.status === 'pending') tag.style.color = '#2f9e44';
      if (c.status === 'blocked') tag.style.color = '#c92a2a';
      head.appendChild(name);
      head.appendChild(tag);
      if (c.status === 'missing') {
        const btn = document.createElement('button');
        btn.textContent = '授权获取';
        btn.style.cssText = 'font-size:0.66rem;padding:1px 8px;border-radius:8px;border:1px solid var(--border);background:transparent;color:#2f9e44;cursor:pointer;white-space:nowrap;';
        btn.onclick = async () => {
          if (c.risk === 'high' && !window.confirm(
            '「' + (c.display_name || c.name) + '」涉及账号或支付，授权后也不会自动执行，只在需要时逐次确认。继续？')) return;
          btn.disabled = true;
          btn.textContent = '授权中…';
          const note = document.getElementById('capabilityNote');
          try {
            const resp = await fetch('/api/capabilities/' + encodeURIComponent(c.name) + '/request', {
              method: 'POST',
              headers: { 'Content-Type': 'application/json' },
              body: JSON.stringify({ sid })
            });
            const data = await resp.json();
            if (note) note.textContent = data.note || data.detail || (resp.ok ? '已提交' : '操作失败');
          } catch (e) {
            if (note) note.textContent = '授权失败，请稍后再试';
          }
          loadCapabilities();
        };
        head.appendChild(btn);
      }
      if (c.status === 'pending') {
        const btn = document.createElement('button');
        btn.textContent = '批准';
        btn.style.cssText = 'font-size:0.66rem;padding:1px 8px;border-radius:8px;border:1px solid var(--border);background:transparent;color:#2f9e44;cursor:pointer;white-space:nowrap;';
        btn.onclick = async () => {
          btn.disabled = true;
          btn.textContent = '批准中…';
          const note = document.getElementById('capabilityNote');
          try {
            const resp = await fetch('/api/capabilities/' + encodeURIComponent(c.name) + '/approve', {
              method: 'POST',
              headers: { 'Content-Type': 'application/json' },
              body: JSON.stringify({ sid })
            });
            const data = await resp.json();
            if (note) note.textContent = data.note || data.detail || (resp.ok ? '已批准' : '操作失败');
          } catch (e) {
            if (note) note.textContent = '批准失败，请稍后再试';
          }
          loadCapabilities();
        };
        head.appendChild(btn);
      }
      const desc = document.createElement('div');
      desc.style.cssText = 'color:var(--text-secondary);';
      desc.textContent = (c.status === 'missing' || c.status === 'blocked')
        ? (c.limits || c.description || '')
        : (c.provides || c.description || '');
      row.appendChild(head);
      row.appendChild(desc);
      box.appendChild(row);
    });
    if (!(d.capabilities || []).length) box.textContent = '还没有记录。';
  } catch (e) {}
}

// ── 可调用工具（统一工具层） ──
const TOOL_RISK_LABELS = { low: '低风险', medium: '中风险', high: '高风险' };

function _toolMeta(t) {
  const schema = t.params_schema || {};
  const keys = Object.keys(schema);
  const params = keys.length
    ? keys.map(k => k + (schema[k] && schema[k].required ? '*' : '')).join(', ')
    : '无参数';
  return '超时 ' + Math.round(t.timeout) + 's · ' + (TOOL_RISK_LABELS[t.risk] || t.risk) + ' · 参数：' + params;
}

function _toolHealthText(h) {
  if (!h || !h.calls) return '还没有调用记录';
  const pct = Math.round((h.success_rate == null ? 0 : h.success_rate) * 100);
  let text = '近 ' + h.calls + ' 次成功率 ' + pct + '%';
  if (h.last_error) text += ' · 最近错误：' + h.last_error.slice(0, 60);
  return text;
}

async function loadTools() {
  const box = document.getElementById('toolList');
  if (!box) return;
  try {
    const r = await fetch('/api/tools');
    const d = await r.json();
    if (!d.ok) return;
    box.innerHTML = '';
    (d.tools || []).forEach(t => {
      const row = document.createElement('div');
      row.style.cssText = 'padding:6px 0;border-bottom:1px solid var(--border);font-size:0.75rem;line-height:1.45;';

      const head = document.createElement('div');
      head.style.cssText = 'display:flex;align-items:center;gap:6px;';
      const name = document.createElement('span');
      name.style.cssText = 'flex:1;color:var(--text-primary);';
      name.textContent = (t.icon ? t.icon + ' ' : '') + (t.display_name || t.name);
      const id = document.createElement('span');
      id.textContent = t.name;
      id.style.cssText = 'font-size:0.66rem;color:var(--text-secondary);font-family:monospace;';
      const btn = document.createElement('button');
      btn.textContent = t.enabled ? '停用' : '启用';
      btn.style.cssText = 'font-size:0.66rem;padding:1px 8px;border-radius:8px;border:1px solid var(--border);background:transparent;color:'
        + (t.enabled ? '#c92a2a' : '#2f9e44') + ';cursor:pointer;';
      btn.onclick = async () => {
        btn.disabled = true;
        btn.textContent = '…';
        try {
          await fetch('/api/tools/' + encodeURIComponent(t.name) + '/enabled', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ enabled: !t.enabled })
          });
        } catch (e) {}
        loadTools();
      };
      head.appendChild(name);
      head.appendChild(id);
      if (t.source === 'mcp') {
        const aliasBtn = document.createElement('button');
        aliasBtn.textContent = '别名';
        aliasBtn.style.cssText = 'font-size:0.66rem;padding:1px 8px;border-radius:8px;border:1px solid var(--border);background:transparent;color:var(--text-secondary);cursor:pointer;';
        aliasBtn.onclick = async () => {
          const input = prompt(`给「${t.display_name || t.name}」设置中文别名（逗号分隔）`, '');
          if (input === null) return;
          const aliases = input.split(/[,，]/).map(x => x.trim()).filter(Boolean);
          let baseDir = '';
          const keys = Object.keys(t.params_schema || {}).map(k => k.toLowerCase());
          if (keys.some(k => ['path', 'file', 'filename', 'dir', 'directory'].includes(k))) {
            const dir = prompt('路径基准目录（可留空；相对路径会基于它解析）', '');
            if (dir === null) return;
            baseDir = dir.trim();
          }
          try {
            const r = await fetch('/api/mcp/tools/' + encodeURIComponent(t.name) + '/alias', {
              method: 'POST',
              headers: { 'Content-Type': 'application/json' },
              body: JSON.stringify({ aliases, base_dir: baseDir }),
            });
            const d = await r.json();
            alert(d.ok ? '别名已保存' : ('保存失败：' + (d.detail || r.status)));
          } catch (e) {
            alert('保存失败：' + e.message);
          }
        };
        head.appendChild(aliasBtn);
      }
      head.appendChild(btn);

      const desc = document.createElement('div');
      desc.style.cssText = 'color:var(--text-secondary);';
      desc.textContent = t.description || '';

      const meta = document.createElement('div');
      meta.style.cssText = 'color:var(--text-secondary);font-size:0.68rem;margin-top:1px;';
      meta.textContent = _toolMeta(t);

      const health = document.createElement('div');
      health.style.cssText = 'font-size:0.68rem;margin-top:1px;color:'
        + (t.health && t.health.last_error ? '#c92a2a' : 'var(--text-secondary)') + ';';
      health.textContent = _toolHealthText(t.health);
      if (t.health && t.health.last_error) health.title = t.health.last_error;

      row.appendChild(head);
      row.appendChild(desc);
      row.appendChild(meta);
      row.appendChild(health);
      if (!t.enabled) row.style.opacity = '0.55';
      box.appendChild(row);
    });
    if (!(d.tools || []).length) box.textContent = '还没有加载工具（服务启动时注册）。';
  } catch (e) {
    box.textContent = '工具清单加载失败。';
  }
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
  capability_request: '能力申请',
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
  if (item.kind === 'capability_request') {
    return '缺「' + (p.display_name || p.capability || '') + '」：' + (p.user || '').slice(0, 40);
  }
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
