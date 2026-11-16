/**
 * pet-page.js — 主应用内桌宠页面逻辑
 * 在主窗口 #page-pet 中展示精灵图、亲密度、天气、动作按钮
 * 与 pet-standalone 的 pet.html 共享精灵图资源
 */

// ════════════════════════════════════════
//  精灵图配置（从 pet.html 同步）
// ════════════════════════════════════════
const PET_ACTIONS = {
  sleep:    { sheet: '/assets/pet-actions/pet-action-sleep.png',     cols: 8, rows: 6, frames: 48,  fps: 12, loop: true,  label: '休息' },
  wave:     { sheet: '/assets/pet-actions/pet-action-wave.png',      cols: 16, rows: 8, frames: 121, fps: 24, loop: false, returnAfter: 2000, label: '挥手', greet: true },
  happy:    { sheet: '/assets/pet-actions/pet-action-happy.png',     cols: 16, rows: 8, frames: 121, fps: 24, loop: false, returnAfter: 2000, label: '开心', moods: ['happy','cheerful'] },
  agree:    { sheet: '/assets/pet-actions/pet-action-agree.png',     cols: 16, rows: 6, frames: 91,  fps: 24, loop: false, returnAfter: 2000, label: '同意', agree: true },
  think:    { sheet: '/assets/pet-actions/pet-action-think.png',     cols: 16, rows: 8, frames: 121, fps: 24, loop: false, returnAfter: 2000, label: '疑惑', moods: ['thinking'] },
  sad:      { sheet: '/assets/pet-actions/pet-action-sad.png',       cols: 16, rows: 8, frames: 121, fps: 24, loop: false, returnAfter: 2000, label: '难过', moods: ['sad'] },
  angry:    { sheet: '/assets/pet-actions/pet-action-angry.png',     cols: 16, rows: 7, frames: 104, fps: 24, loop: false, returnAfter: 2000, label: '生气', moods: ['angry'] },
  stretch:  { sheet: '/assets/pet-actions/pet-action-stretch.png',   cols: 16, rows: 8, frames: 121, fps: 24, loop: false, returnAfter: 2000, label: '伸懒腰', idle: true },
  idle:     { sheet: '/assets/pet-actions/pet-action-idle.png',      cols: 16, rows: 8, frames: 121, fps: 24, loop: true,  label: '待机', idle: true },
};

const PET_CELL_W = 180;
const PET_CELL_H = 240;

// ════════════════════════════════════════
//  状态
// ════════════════════════════════════════
let _petState = 'sleep';
let _petFrame = 0;
let _petStartTs = -1;
let _petRafId = null;
let _petReturnTimer = null;

// 亲密度等级
const INTIMACY_LEVELS = [
  { level: 1,  pts: 0,    name: '初识' },
  { level: 2,  pts: 20,   name: '熟悉' },
  { level: 3,  pts: 60,   name: '朋友' },
  { level: 4,  pts: 120,  name: '好友' },
  { level: 5,  pts: 200,  name: '亲密' },
  { level: 6,  pts: 320,  name: '知心' },
  { level: 7,  pts: 480,  name: '默契' },
  { level: 8,  pts: 700,  name: '羁绊' },
  { level: 9,  pts: 1000, name: '守护' },
  { level: 10, pts: 1500, name: '永恒' },
];

const INTIMACY_KEY = 'echo_intimacy';

function _loadIntimacy() {
  try {
    const raw = localStorage.getItem(INTIMACY_KEY);
    if (raw) return JSON.parse(raw);
  } catch (e) {}
  return { pts: 0, dailyClicks: 0, lastLoginDate: '', streakDays: 0, lastLevel: 1 };
}
function _saveIntimacy(data) {
  try { localStorage.setItem(INTIMACY_KEY, JSON.stringify(data)); } catch (e) {}
}
function _intimacyLevel(pts) {
  let lv = INTIMACY_LEVELS[0];
  for (const l of INTIMACY_LEVELS) { if (pts >= l.pts) lv = l; }
  return lv;
}
function _nextLevelPts(pts) {
  const lv = _intimacyLevel(pts);
  const next = INTIMACY_LEVELS.find(l => l.level === lv.level + 1);
  return next ? next.pts : null;
}

// ════════════════════════════════════════
//  精灵图动画
// ════════════════════════════════════════
function _petUpdateFrame(ts) {
  const cfg = PET_ACTIONS[_petState];
  if (!cfg) { _petRafId = null; return; }

  if (_petStartTs < 0) _petStartTs = ts;
  const elapsed = ts - _petStartTs;
  let frame;
  if (cfg.loop) {
    frame = Math.floor((elapsed / 1000) * cfg.fps) % cfg.frames;
  } else {
    frame = Math.min(Math.floor((elapsed / 1000) * cfg.fps), cfg.frames - 1);
    if (frame >= cfg.frames - 1) {
      // 动作播完
      if (cfg.returnAfter) {
        _petReturnTimer = setTimeout(() => _petPlay('sleep'), cfg.returnAfter);
        _petRafId = null;
        return;
      } else {
        _petRafId = null;
        return;
      }
    }
  }

  if (frame !== _petFrame) {
    _petFrame = frame;
    _renderPetFrame(frame, cfg);
  }
  _petRafId = requestAnimationFrame(_petUpdateFrame);
}

function _renderPetFrame(frame, cfg) {
  const col = frame % cfg.cols;
  const row = Math.floor(frame / cfg.cols);
  const x = -col * PET_CELL_W;
  const y = -row * PET_CELL_H;

  const canvas = document.getElementById('pet-sprite-canvas');
  const sidebar = document.getElementById('sidebar-pet-sprite');
  if (canvas) {
    canvas.style.backgroundPosition = `${x}px ${y}px`;
  }
  if (sidebar) {
    // 侧边栏缩放: 48px 容器，单元格 180px → 缩放 0.267
    const sx = -col * 48;
    const sy = -row * 48;
    sidebar.style.backgroundPosition = `${sx}px ${sy}px`;
    sidebar.style.backgroundSize = `${cfg.cols * 48}px ${cfg.rows * 48}px`;
  }
}

function _petPlay(action) {
  const cfg = PET_ACTIONS[action];
  if (!cfg) return;
  if (_petReturnTimer) { clearTimeout(_petReturnTimer); _petReturnTimer = null; }
  if (_petRafId) { cancelAnimationFrame(_petRafId); _petRafId = null; }

  _petState = action;
  _petFrame = 0;
  _petStartTs = -1;

  const url = cfg.sheet;
  const canvas = document.getElementById('pet-sprite-canvas');
  const sidebar = document.getElementById('sidebar-pet-sprite');

  if (canvas) {
    canvas.style.backgroundImage = `url(${url})`;
    canvas.style.backgroundSize = `${cfg.cols * PET_CELL_W}px ${cfg.rows * PET_CELL_H}px`;
  }
  if (sidebar) {
    sidebar.style.backgroundImage = `url(${url})`;
  }

  _renderPetFrame(0, cfg);
  _petRafId = requestAnimationFrame(_petUpdateFrame);

  // 更新心情标签
  const moodBadge = document.getElementById('petMoodBadge');
  if (moodBadge) {
    const moodMap = { sleep: '😴 休息', wave: '👋 打招呼', happy: '😊 开心', agree: '👍 同意', think: '🤔 疑惑', sad: '😢 难过', angry: '😤 生气', stretch: '🤗 伸懒腰', idle: '😌 待机' };
    moodBadge.textContent = moodMap[action] || '😊 开心';
  }
}

// ════════════════════════════════════════
//  亲密度面板
// ════════════════════════════════════════
function _updateIntimacyPanel() {
  const data = _loadIntimacy();
  const lv = _intimacyLevel(data.pts);
  const nextPts = _nextLevelPts(data.pts);

  const levelEl = document.getElementById('petLevel');
  const ptsEl = document.getElementById('petPts');
  const barEl = document.getElementById('petIntimacyBar');
  const streakEl = document.getElementById('petStreak');
  const nextEl = document.getElementById('petNextLevel');

  if (levelEl) levelEl.textContent = `Lv.${lv.level} ${lv.name}`;
  if (ptsEl) ptsEl.textContent = `${data.pts} pts`;
  if (barEl) {
    const prevPts = lv.pts;
    const range = nextPts ? nextPts - prevPts : 1;
    const progress = nextPts ? Math.min((data.pts - prevPts) / range, 1) : 1;
    barEl.style.width = `${progress * 100}%`;
  }
  if (streakEl) streakEl.textContent = `连续登录 ${data.streakDays || 0} 天`;
  if (nextEl) nextEl.textContent = nextPts ? `下一级: ${nextPts} pts` : '已满级 ✦';
}

// ════════════════════════════════════════
//  天气面板
// ════════════════════════════════════════
const WEATHER_CACHE_KEY = 'echo_weather_cache';
const WEATHER_CITY_KEY = 'echo_weather_city';

function _saveWeatherCache(w) {
  try { localStorage.setItem(WEATHER_CACHE_KEY, JSON.stringify(w)); } catch (e) {}
}
function _saveWeatherCity(city) {
  try { localStorage.setItem(WEATHER_CITY_KEY, city || ''); } catch (e) {}
}
function _loadWeatherCity() {
  try { return localStorage.getItem(WEATHER_CITY_KEY) || ''; } catch (e) { return ''; }
}

function _initWeatherCard() {
  // 让天气卡片可点击 → 设置城市
  const tempEl = document.getElementById('petWeatherTemp');
  const card = tempEl?.closest('.pet-info-card');
  if (!card) return;
  card.style.cursor = 'pointer';
  card.title = '点击设置城市';
  card.addEventListener('click', () => {
    const current = _loadWeatherCity();
    const input = prompt('设置天气城市（留空=自动定位）\n支持中文: 北京 上海 广州\n支持英文: Beijing Shanghai', current);
    if (input === null) return;
    const trimmed = input.trim();
    _saveWeatherCity(trimmed);
    localStorage.removeItem(WEATHER_CACHE_KEY); // 清缓存强制重拉
    _updateWeatherPanel();
  });
}

async function _fetchWeather() {
  try {
    // 1️⃣ 手动指定城市 → 直接传参
    const manualCity = _loadWeatherCity();
    const url = manualCity
      ? `/api/weather?city=${encodeURIComponent(manualCity.trim())}`
      : `/api/weather`;

    const res = await fetch(url, { signal: AbortSignal.timeout(8000) });
    if (!res.ok) throw new Error('HTTP ' + res.status);
    const w = await res.json();
    console.log('[PetPage] 天气:', w.tempC + '°', w.desc, '(' + (w._source || '') + ')');
    return w;
  } catch (e) {
    console.warn('[PetPage] 天气获取失败:', e.message);
    return null;
  }
}

function _weatherIcon(code) {
  const sunny = [113];
  const cloudy = [116, 119];
  const partly = [122, 143, 248, 260];
  const rainy = [176, 179, 182, 185, 200, 263, 266, 281, 284, 293, 296, 299, 302, 305, 308, 311, 314, 317, 320, 323, 326, 329, 332, 335, 338, 350, 353, 356, 359, 362, 365, 374, 377, 386, 389, 392, 395];
  const snowy = [227, 230, 323, 326, 329, 332, 335, 338];
  if (sunny.includes(code)) return '☀️';
  if (rainy.includes(code)) return '🌧️';
  if (snowy.includes(code)) return '❄️';
  if (partly.includes(code)) return '⛅';
  if (cloudy.includes(code)) return '☁️';
  return '🌤️';
}

async function _updateWeatherPanel() {
  const tempEl = document.getElementById('petWeatherTemp');
  const descEl = document.getElementById('petWeatherDesc');
  const iconEl = document.querySelector('.pet-weather-icon');
  if (!tempEl || !descEl) return;

  try {
    // 先读缓存显示
    const raw = localStorage.getItem(WEATHER_CACHE_KEY);
    let w = raw ? JSON.parse(raw) : null;
    let fromCache = !!w;

    // 缓存过期（>30分钟）则重新 fetch
    if (w && (Date.now() - (w.fetchedAt || 0)) > 30 * 60 * 1000) {
      w = await _fetchWeather();
    } else if (!w) {
      w = await _fetchWeather();
    }

    if (w) {
      tempEl.textContent = `${w.tempC}°`;
      descEl.textContent = w.desc || '';
      // 找到对应的天气 icon（info-card-icon 在 pet-weather 附近）
      const card = tempEl.closest('.pet-info-card') || descEl.closest('.pet-info-card');
      const iconEl = card?.querySelector('.info-card-icon');
      if (iconEl) iconEl.textContent = _weatherIcon(w.code);
    } else if (!fromCache) {
      descEl.textContent = '获取失败';
    }
  } catch (e) {}
}

// ════════════════════════════════════════
//  对外接口
// ════════════════════════════════════════
window.triggerPetAction = function(action) {
  _petPlay(action);
  _petAnimate(action);
  _petFireButton(action);
  // 同步到桌宠窗口
  if (window.echoAPI?.sendPetAction) {
    window.echoAPI.sendPetAction(JSON.stringify({ action, sync: true }));
  }
};

// 监听来自桌宠窗口的动作同步
if (window.echoAPI?.onPetAction) {
  window.echoAPI.onPetAction((data) => {
    try {
      const msg = JSON.parse(data);
      if (msg.action && msg.sync) {
        _petPlay(msg.action);
        _petAnimate(msg.action);
        _petFireButton(msg.action);
      }
    } catch (e) {}
  });
}

window.refreshPetPage = function() {
  _updateIntimacyPanel();
  _updateWeatherPanel();
};

// ════════════════════════════════════════
//  互动动画效果
// ════════════════════════════════════════
const PARTICLE_EMOJIS = ['💕', '✨', '🌟', '💫', '🍃', '🌸'];
const ACTION_ANIM_MAP = {
  wave: 'bounce',
  happy: 'heartbeat',
  agree: 'bounce',
  think: 'shake',
  sad: 'shake',
  angry: 'shake',
  stretch: 'spin',
};

function _petAnimate(action) {
  const canvas = document.getElementById('pet-sprite-canvas');
  if (!canvas) return;

  const animClass = ACTION_ANIM_MAP[action];
  if (animClass) {
    canvas.classList.remove('bounce', 'heartbeat', 'spin', 'shake', 'mood-transition');
    void canvas.offsetWidth;
    canvas.classList.add(animClass);
    setTimeout(() => canvas.classList.remove(animClass), 800);
  }

  // 粒子效果
  const display = document.querySelector('.pet-sprite-display');
  if (display) {
    _spawnParticles(display, action);
  }

  // 心情切换过渡
  canvas.classList.remove('mood-transition');
  void canvas.offsetWidth;
  canvas.classList.add('mood-transition');
  setTimeout(() => canvas.classList.remove('mood-transition'), 400);
}

function _spawnParticles(container, action) {
  const count = action === 'happy' ? 8 : action === 'angry' || action === 'sad' ? 4 : 5;
  const emojis = action === 'happy' ? ['💕', '✨', '🌟'] :
                 action === 'sad' ? ['💧', '💦'] :
                 action === 'angry' ? ['💢', '⚡'] :
                 action === 'wave' ? ['👋', '✨'] :
                 action === 'stretch' ? ['💫', '🔄'] :
                 ['✨', '🌟', '💫'];

  for (let i = 0; i < count; i++) {
    setTimeout(() => {
      const p = document.createElement('div');
      p.className = 'pet-particle' + (Math.random() > 0.5 ? ' star' : '');
      p.textContent = emojis[Math.floor(Math.random() * emojis.length)];
      p.style.left = `${20 + Math.random() * 60}%`;
      p.style.top = `${40 + Math.random() * 30}%`;
      p.style.setProperty('--dx', `${(Math.random() - 0.5) * 60}px`);
      p.style.setProperty('--dy', `${-20 - Math.random() * 40}px`);
      container.appendChild(p);
      setTimeout(() => p.remove(), 1600);
    }, i * 80);
  }
}

function _petFireButton(action) {
  const btns = document.querySelectorAll('.pet-action-btn');
  for (const btn of btns) {
    if (btn.textContent.includes(PET_ACTIONS[action]?.label || '')) {
      btn.classList.remove('firing');
      void btn.offsetWidth;
      btn.classList.add('firing');

      // 涟漪
      const ripple = document.createElement('span');
      ripple.className = 'ripple';
      const rect = btn.getBoundingClientRect();
      ripple.style.left = '50%';
      ripple.style.top = '50%';
      ripple.style.width = '20px';
      ripple.style.height = '20px';
      ripple.style.marginLeft = '-10px';
      ripple.style.marginTop = '-10px';
      btn.appendChild(ripple);
      setTimeout(() => ripple.remove(), 600);
      setTimeout(() => btn.classList.remove('firing'), 400);
      break;
    }
  }
}

// 点击精灵图互动
function _initSpriteClick() {
  const canvas = document.getElementById('pet-sprite-canvas');
  if (!canvas) return;
  canvas.style.pointerEvents = 'auto';
  canvas.style.cursor = 'pointer';
  canvas.addEventListener('click', () => {
    canvas.classList.remove('bounce', 'heartbeat', 'spin', 'shake');
    void canvas.offsetWidth;
    canvas.classList.add('bounce');
    setTimeout(() => canvas.classList.remove('bounce'), 500);

    // 随机粒子
    const display = document.querySelector('.pet-sprite-display');
    if (display) {
      _spawnParticles(display, 'happy');
    }

    // 增加亲密度（每日上限）
    const data = _loadIntimacy();
    if ((data.dailyClicks || 0) < 5) {
      data.dailyClicks = (data.dailyClicks || 0) + 1;
      data.pts += 1;
      _saveIntimacy(data);
      _updateIntimacyPanel();
      _checkLevelUp(data);
    }
  });
}

// ════════════════════════════════════════
//  亲密度升级庆祝
// ════════════════════════════════════════
let _lastLevel = 1;
function _checkLevelUp(data) {
  const lv = _intimacyLevel(data.pts);
  if (lv.level > _lastLevel) {
    _lastLevel = lv.level;
    _showLevelUpCelebration(lv);
  }
}

function _showLevelUpCelebration(lv) {
  const display = document.querySelector('.pet-sprite-display');
  if (!display) return;

  const overlay = document.createElement('div');
  overlay.className = 'pet-levelup-overlay';

  const text = document.createElement('div');
  text.className = 'pet-levelup-text';
  text.textContent = `Lv.${lv.level} ${lv.name}!`;
  overlay.appendChild(text);

  // 爆炸粒子
  for (let i = 0; i < 12; i++) {
    const burst = document.createElement('div');
    burst.className = 'pet-levelup-burst';
    const angle = (i / 12) * Math.PI * 2;
    const dist = 60 + Math.random() * 40;
    burst.style.setProperty('--bx', `${Math.cos(angle) * dist}px`);
    burst.style.setProperty('--by', `${Math.sin(angle) * dist}px`);
    burst.style.left = '50%';
    burst.style.top = '50%';
    burst.style.background = i % 2 === 0 ? 'var(--accent)' : 'var(--warm)';
    overlay.appendChild(burst);
  }

  display.appendChild(overlay);
  setTimeout(() => overlay.remove(), 2600);
}

// ════════════════════════════════════════
//  环境氛围 — 飘落叶子
// ════════════════════════════════════════
function _initLeafFall() {
  const display = document.querySelector('.pet-sprite-display');
  if (!display) return;

  const leaves = ['🍃', '🌿', '🍂', '✿'];
  setInterval(() => {
    if (Math.random() > 0.3) return;
    const leaf = document.createElement('div');
    leaf.className = 'pet-leaf';
    leaf.textContent = leaves[Math.floor(Math.random() * leaves.length)];
    leaf.style.left = `${Math.random() * 100}%`;
    leaf.style.top = '-10px';
    leaf.style.setProperty('--lx', `${(Math.random() - 0.5) * 60}px`);
    leaf.style.animationDuration = `${5 + Math.random() * 4}s`;
    display.appendChild(leaf);
    setTimeout(() => leaf.remove(), 9000);
  }, 3000);
}

// ════════════════════════════════════════
//  每日登录奖励 + 连续天数
// ════════════════════════════════════════
function _dailyLoginBonus() {
  const data = _loadIntimacy();
  const today = new Date().toDateString();
  if (data.lastLoginDate === today) return; // 今天已经领过
  const yesterday = new Date(Date.now() - 86400000).toDateString();
  if (data.lastLoginDate === yesterday) {
    data.streakDays = (data.streakDays || 0) + 1;
  } else {
    data.streakDays = 1;
  }
  data.lastLoginDate = today;
  data.dailyClicks = 0;
  const bonus = 5 + Math.min(data.streakDays - 1, 5);
  data.pts += bonus;
  _saveIntimacy(data);
  _updateIntimacyPanel();
  _checkLevelUp(data);
  console.log(`[PetPage] 每日登录 +${bonus} (连续${data.streakDays}天), 当前: ${data.pts} pts`);
}

// ════════════════════════════════════════
//  初始化
// ════════════════════════════════════════
function initPetPage() {
  _lastLevel = _intimacyLevel(_loadIntimacy().pts).level;
  _petPlay('sleep');
  _updateIntimacyPanel();
  _initWeatherCard();
  _updateWeatherPanel();
  _initSpriteClick();
  _initLeafFall();
  _initSizeSlider();
  // 每日登录奖励（等几秒让面板先渲染）
  setTimeout(_dailyLoginBonus, 1500);

  setInterval(() => {
    _updateIntimacyPanel();
    const data = _loadIntimacy();
    _checkLevelUp(data);
  }, 5000);
  setInterval(() => { _updateWeatherPanel(); }, 5 * 60 * 1000);
}

function _initSizeSlider() {
  const slider = document.getElementById('petSizeSlider');
  const valueEl = document.getElementById('petSizeValue');
  if (!slider || !valueEl) return;

  const saved = parseFloat(localStorage.getItem('echo_pet_scale') || '1');
  slider.value = saved;
  valueEl.textContent = Math.round(saved * 100) + '%';

  slider.addEventListener('input', () => {
    const scale = parseFloat(slider.value);
    valueEl.textContent = Math.round(scale * 100) + '%';
    localStorage.setItem('echo_pet_scale', String(scale));
    if (window.petScale) window.petScale.send(scale);
  });
}

// 启动延迟，等页面加载完
if (document.readyState === 'complete') {
  setTimeout(initPetPage, 500);
} else {
  window.addEventListener('load', () => setTimeout(initPetPage, 500));
}

// 监听页面切换，切换到桌宠页时恢复动画
document.addEventListener('click', (e) => {
  const navItem = e.target.closest('.nav-item[data-page="pet"]');
  if (navItem) {
    setTimeout(() => {
      if (!_petRafId && PET_ACTIONS[_petState]) {
        _petStartTs = -1;
        _petRafId = requestAnimationFrame(_petUpdateFrame);
      }
      _updateIntimacyPanel();
      _updateWeatherPanel();
    }, 100);
  }
});
