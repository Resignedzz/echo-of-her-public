/**
 * Echo Pet — 独立桌面宠物（双模式）
 * 联动模式: 探测到 Echo of Her 服务器时直接加载其 /web/pet.html，聊天与情绪联动全功能
 * 本地模式: 无服务器时由内置迷你静态服务器托管项目里同一份 pet.html，动作/标签/本地情绪触发可用
 */
const { app, BrowserWindow, Tray, Menu, screen, nativeImage, ipcMain } = require('electron');
const path = require('path');
const http = require('http');
const fs = require('fs');
const net = require('net');

// 打包态: extraResources 把 web 和 assets 放在 process.resourcesPath 下
// 开发态: pet-standalone/.. 是项目根，下面有 web/ assets/
const RESOURCES_ROOT = app.isPackaged
  ? process.resourcesPath
  : path.resolve(__dirname, '..');
// 主应用用 findFreePort(17580) 起服务器; 手动跑 server.py 默认 8080
const PROBE_PORTS = [17580, 17581, 17582, 17583, 17584, 8080];
const MIME = {
  '.html': 'text/html; charset=utf-8',
  '.js': 'text/javascript',
  '.css': 'text/css',
  '.png': 'image/png',
  '.jpg': 'image/jpeg',
  '.json': 'application/json',
  '.glb': 'model/gltf-binary',
  '.svg': 'image/svg+xml',
  '.mp3': 'audio/mpeg',
  '.wav': 'audio/wav',
};

let petWindow = null;
let tray = null;
let miniServer = null;
let miniPort = null;
let linkedBase = null; // 联动模式服务器地址; null = 本地模式

// ════════════════════════════════════════
//  位置记忆: 保存/读取窗口位置到 userData/settings.json
// ════════════════════════════════════════
const SETTINGS_PATH = path.join(app.getPath('userData'), 'settings.json');
function loadSettings() {
  try {
    if (fs.existsSync(SETTINGS_PATH)) return JSON.parse(fs.readFileSync(SETTINGS_PATH, 'utf8'));
  } catch (e) { console.warn('[pet-main] 读取设置失败:', e.message); }
  return {};
}
function saveSettings(obj) {
  try {
    fs.mkdirSync(path.dirname(SETTINGS_PATH), { recursive: true });
    fs.writeFileSync(SETTINGS_PATH, JSON.stringify(obj, null, 2), 'utf8');
  } catch (e) { console.warn('[pet-main] 保存设置失败:', e.message); }
}
let settings = loadSettings();

function getSavedPos() {
  if (!settings.windowPos) return null;
  const { x, y } = settings.windowPos;
  // 验证位置在某个显示器工作区内, 防止多显示器拔了后窗口飞出屏幕外
  const displays = screen.getAllDisplays();
  for (const d of displays) {
    const wa = d.workArea;
    if (x >= wa.x && x <= wa.x + wa.width - 50 && y >= wa.y && y <= wa.y + wa.height - 50) {
      return { x, y };
    }
  }
  return null; // 位置不在任何屏幕上, 丢弃
}

function findFreePort(startPort) {
  return new Promise((resolve) => {
    const srv = net.createServer();
    srv.listen(startPort, '127.0.0.1', () => {
      const port = srv.address().port;
      srv.close(() => resolve(port));
    });
    srv.on('error', () => resolve(findFreePort(startPort + 1)));
  });
}

function probe(port, timeout = 800) {
  return new Promise((resolve) => {
    const req = http.get({ host: '127.0.0.1', port, path: '/api/llm', timeout }, (res) => {
      res.resume();
      resolve(res.statusCode === 200 ? `http://127.0.0.1:${port}` : null);
    });
    req.on('timeout', () => { req.destroy(); resolve(null); });
    req.on('error', () => resolve(null));
  });
}

async function findLinkedBase() {
  for (const p of PROBE_PORTS) {
    const base = await probe(p);
    if (base) return base;
  }
  return null;
}

function startMiniServer() {
  return new Promise((resolve) => {
    findFreePort(17590).then((port) => {
      miniServer = http.createServer((req, res) => {
        if (req.url.startsWith('/api/')) {
          res.writeHead(503, { 'Content-Type': 'application/json' });
          res.end('{"detail":"local mode"}');
          return;
        }
        const rel = decodeURIComponent(req.url.split('?')[0]).replace(/^\/+/, '');
        const file = path.normalize(path.join(RESOURCES_ROOT, rel));
        // 只允许 web/ 和 assets/ 下的文件，防止 ../ 穿越
        const allowed = path.normalize(path.join(RESOURCES_ROOT, 'web')).toLowerCase();
        const allowed2 = path.normalize(path.join(RESOURCES_ROOT, 'assets')).toLowerCase();
        const low = file.toLowerCase();
        if (!(low.startsWith(allowed + path.sep) || low.startsWith(allowed2 + path.sep) || low === allowed || low === allowed2)
            || !fs.existsSync(file) || !fs.statSync(file).isFile()) {
          res.writeHead(404);
          res.end('not found');
          return;
        }
        res.writeHead(200, {
          'Content-Type': MIME[path.extname(file).toLowerCase()] || 'application/octet-stream',
          'Cache-Control': 'no-cache',
        });
        fs.createReadStream(file).pipe(res);
      });
      miniServer.listen(port, '127.0.0.1', () => {
        miniPort = port;
        resolve(port);
      });
    });
  });
}

function petUrl() {
  return linkedBase ? `${linkedBase}/web/pet.html` : `http://127.0.0.1:${miniPort}/web/pet.html`;
}

function createPetWindow(url) {
  const { width: screenWidth } = screen.getPrimaryDisplay().workAreaSize;
  const savedPos = getSavedPos();
  const winOpts = {
    width: 152,
    height: 165,
    x: savedPos ? savedPos.x : screenWidth - 172,
    y: savedPos ? savedPos.y : 10,
    frame: false,
    transparent: true,
    backgroundColor: '#00000000',
    alwaysOnTop: true,
    resizable: false,
    skipTaskbar: true,
    hasShadow: false,
    webPreferences: {
      preload: path.join(__dirname, 'preload.js'),
      contextIsolation: true,
      nodeIntegration: false,
      partition: 'pet-standalone-session',
      autoplayPolicy: 'no-user-gesture-required',
    },
  };
  petWindow = new BrowserWindow(winOpts);
  // 授权 geolocation 请求(浏览器定位)
  petWindow.webContents.session.setPermissionRequestHandler((wc, permission, callback) => {
    callback(permission === 'geolocation');
  });
  petWindow.webContents.session.setPermissionCheckHandler((wc, permission) => {
    return permission === 'geolocation';
  });
  petWindow.webContents.session.clearCache().finally(() => petWindow.loadURL(url));
  petWindow.on('closed', () => { petWindow = null; });
  petWindow.on('moved', () => {
    if (!petWindow) return;
    const b = petWindow.getBounds();
    settings.windowPos = { x: b.x, y: b.y };
    saveSettings(settings);
  });
}

// ── IPC拖拽: 页面只发dragStart/dragEnd; 主进程16ms定时器读光标屏幕坐标移动窗口.
//    显式尺寸setBounds防透明窗口移动时DWM拉伸变形.
//    PET_DRAG_MAX_MS硬超时: 渲染进程漏发dragEnd(松手事件丢失)时自动停,
//    否则窗口会永远追着光标跑, 表现为"鼠标被锁住" ──
let petDragTimer = null;
const PET_DRAG_MAX_MS = 10000;
ipcMain.on('pet-drag-start', () => {
  if (!petWindow) return;
  if (petDragTimer) clearInterval(petDragTimer); // 重复dragStart重新锚定(上次卡死的自愈路径)
  const s = { start: Date.now(), cursor: screen.getCursorScreenPoint(), win: petWindow.getBounds() };
  petDragTimer = setInterval(() => {
    if (!petWindow) { clearInterval(petDragTimer); petDragTimer = null; return; }
    if (Date.now() - s.start > PET_DRAG_MAX_MS) {
      clearInterval(petDragTimer); petDragTimer = null;
      console.log('[pet-main] 拖拽超时兜底停止');
      return;
    }
    const c = screen.getCursorScreenPoint();
    const b = petWindow.getBounds();
    const x = Math.round(s.win.x + c.x - s.cursor.x);
    const y = Math.round(s.win.y + c.y - s.cursor.y);
    if (b.x !== x || b.y !== y) {
      petWindow.setBounds({ x, y, width: s.win.width, height: s.win.height });
    }
  }, 16);
});
ipcMain.on('pet-drag-end', () => {
  if (petDragTimer) { clearInterval(petDragTimer); petDragTimer = null; }
});

function modeLabel() {
  return linkedBase ? `联动模式 (${linkedBase})` : `本地模式 (mini :${miniPort})`;
}

function updateTray() {
  if (!tray) return;
  tray.setToolTip(`Echo Pet — ${modeLabel()}`);
  tray.setContextMenu(Menu.buildFromTemplate([
    { label: `当前：${modeLabel()}`, enabled: false },
    { type: 'separator' },
    { label: '🐱 显示/隐藏宠物', click: () => {
        if (!petWindow) return;
        petWindow.isVisible() ? petWindow.hide() : petWindow.show();
      } },
    { label: '🔄 重连服务器', click: () => reconnect() },
    { type: 'separator' },
    { label: '❌ 退出', click: () => { app.isQuitting = true; app.quit(); } },
  ]));
}

async function boot() {
  linkedBase = await findLinkedBase();
  if (!linkedBase) await startMiniServer();
  console.log(`[pet] ${modeLabel()}`);
  createPetWindow(petUrl());
  createTray();
  updateTray();
}

async function reconnect() {
  linkedBase = await findLinkedBase();
  if (!linkedBase && !miniServer) await startMiniServer();
  console.log(`[pet] 重连 -> ${modeLabel()}`);
  if (petWindow) petWindow.loadURL(petUrl());
  updateTray();
}

function createTray() {
  const icon = nativeImage.createFromBuffer(
    Buffer.from(
      'iVBORw0KGgoAAAANSUhEUgAAABAAAAAQCAYAAAAf8/9hAAAABHNCSVQICAgIfAhkiAAAA' +
      'AlwSFlzAAAAbwAAAG8B8aLcQwAAABl0RVh0U29mdHdhcmUAd3d3Lmlua3NjYXBlLm9yZ5vuP' +
      'BoAAAFTSURBVDiNY/j//z8DAwMDw38GBgZGRkYGBlZmZmYWJiYGBgYGBkY2BkYWJmYGBgYW' +
      'BgZGdgYGBmY2FgZGBgYGBgYWdgZGdgYGBmY2BgYGBgZ2BgZGBgYGBgYWdgZGdgYGBmY2BgY' +
      'GBgZ2BgZGBgYGBgYWdgZGdgYGBmY2BgYGBgZ2BgZGBgYGBgYWdgZGdgYGBmY2BgYGBgZ2Bg' +
      'ZGBgYGBgYWdgZGdgYGBmY2BgYGBgZ2BgZGBgYGBgYWdgZGdgYGBmY2BgYGBgZ2BgZGBgYGB' +
      'gYWdgZGdgYGBmY2BgYGBgZ2BgZGBgYGBgYWdgZGdgYGBmY2BgYGBgZ2BgZGBgYGBgYWf4DA' +
      'wMDCxkYGBj8D8wMDD8wMjIyMjIzM/Pz8zOzM/J+/vx+/v7+//j4+Pj4+Pb29vb29vT09PT0' +
      '9Pn5+fn5+ff39/f39/b19XUDAwMDA9+vq6urq6uvr6+vr6+rq6uvr6+vn5+fn5+fn5+QIGBg' +
      'YGBkeGBgYGBj+C8wMDAwM/xrYGBgYGPwXmJgYGPxbYGD4nxkYGPwfMDD8XxiY+B8ZGPwPDA' +
      'z+C8z8fwRg2Mfi0sCAAALvklEQVQ4y2WQ227jNhCFRbdW7vu9Etk0s27YRu8uXIkSOH+Q/Z' +
      'JH+vBnH7HDt2zJIlS5YsWbJkyZIlS5YsWbJkyZIlS5YsWbL8NwzDV5f+qx+' +
      'ew3d//O3/Y3PDnbn//X3T7QK/vrvRzTQAAAABJRU5ErkJggg==',
      'base64'
    )
  );
  tray = new Tray(icon);
  tray.on('double-click', () => { if (petWindow) petWindow.show(); });
}

const gotLock = app.requestSingleInstanceLock();
if (!gotLock) {
  app.quit();
} else {
  app.on('second-instance', () => { if (petWindow) petWindow.show(); });
  app.whenReady().then(boot);
  app.on('window-all-closed', () => { app.isQuitting = true; app.quit(); });
}
