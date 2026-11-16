/**
 * Echo of Her — Electron 主进程
 * 桌面悬浮窗 + 内嵌 Python 服务器
 */

const { app, BrowserWindow, Tray, Menu, screen, ipcMain, nativeImage, session } = require('electron');
const path = require('path');
const { spawn, execSync } = require('child_process');
const net = require('net');
const fs = require('fs');

// 开 CDP，方便外部脚本直接调用 window.playAction 做精确验证
app.commandLine.appendSwitch('remote-debugging-port', '9222');

// ─── 启动日志（排查闪退用） ────────────────────────────
const LOG_DIR = app.getPath('userData');
const LOG_FILE = path.join(LOG_DIR, 'echo-boot.log');
try { fs.mkdirSync(LOG_DIR, { recursive: true }); } catch {}
function L(msg) {
  const line = `[${new Date().toISOString()}] ${msg}`;
  console.log(line);
  try { fs.appendFileSync(LOG_FILE, line + '\n'); } catch {}
}
process.on('uncaughtException', (e) => L('UNCAUGHT: ' + (e && e.stack || e)));
process.on('unhandledRejection', (e) => L('UNHANDLED_REJ: ' + (e && e.stack || e)));
app.on('render-process-gone', (ev, wc, details) => L('RENDERER GONE: ' + wc.id + ' reason=' + details.reason + ' exit=' + details.exitCode));
app.on('child-process-gone', (ev, details) => L('CHILD GONE: ' + JSON.stringify(details)));
L('=== App starting === v' + app.getVersion());

// ─── 配置 ──────────────────────────────────────────────
const CONFIG = {
  width: 820,
  height: 720,
  minWidth: 480,
  minHeight: 520,
  alwaysOnTop: true,
  frame: false,          // 无边框
  transparent: true,      // 透明背景
  backgroundColor: '#00000000',
  resizable: true,
  skipTaskbar: false,
  opacity: 0.97,
};

// ─── 全局状态 ──────────────────────────────────────────
let mainWindow = null;
let petWindow = null;
let tray = null;
let pythonProcess = null;
let serverPort = null;

// ─── 找到 Python ──────────────────────────────────────
function findPython() {
  // 方法1: 环境变量
  if (process.env.PYTHON) return process.env.PYTHON;

  // 方法0: 随安装包分发的内置运行时（评委机器无需安装 Python）
  const bundled = [
    path.join(process.resourcesPath || '', 'runtime', 'python', 'python.exe'),
    path.join(__dirname, 'build-res', 'runtime', 'python', 'python.exe'),
    path.join(__dirname, '..', 'runtime', 'python', 'python.exe'),
  ];
  for (const exe of bundled) {
    try {
      if (fs.existsSync(exe)) {
        execSync(`"${exe}" --version`, { stdio: 'pipe' });
        return exe;
      }
    } catch {}
  }

  // 方法2: 常见路径优先（避免 AutoClaw 嵌入式 Python 的问题）
  const candidates = [
    'E:\\python\\python.exe',
    'D:\\python\\python.exe',
    'C:\\python\\python.exe',
    'C:\\Python314\\python.exe',
    'C:\\Python313\\python.exe',
    'C:\\Python312\\python.exe',
    'C:\\Python311\\python.exe',
    'C:\\Python310\\python.exe',
    'D:\\Python312\\python.exe',
  ];
  for (const exe of candidates) {
    try {
      execSync(`"${exe}" --version`, { stdio: 'pipe' });
      return exe;
    } catch {}
  }

  // 方法3: execSync where python
  try {
    const where = execSync('where python', { encoding: 'utf8' }).trim().split('\n')[0];
    if (where) return where;
  } catch {}

  // 方法4: execSync where python3
  try {
    const where = execSync('where python3', { encoding: 'utf8' }).trim().split('\n')[0];
    if (where) return where;
  } catch {}

  return null;
}

// ─── 找空闲端口 ────────────────────────────────────────
function findFreePort(startPort = 17580) {
  return new Promise((resolve, reject) => {
    const server = net.createServer();
    server.listen(startPort, '127.0.0.1', () => {
      const port = server.address().port;
      server.close(() => resolve(port));
    });
    server.on('error', () => {
      resolve(findFreePort(startPort + 1));
    });
  });
}

// ─── 等服务器就绪 ──────────────────────────────────────
// Python冷启动可能导入重型库(whisper等)耗时数分钟, 5分钟内不算失败
function waitForServer(port, maxRetries = 600) {
  return new Promise((resolve, reject) => {
    let stableCount = 0;
    const STABLE_THRESHOLD = 3;
    let retries = 0;
    const check = () => {
      const socket = net.createConnection({ port, host: '127.0.0.1' }, () => {
        socket.destroy();
        stableCount++;
        if (stableCount >= STABLE_THRESHOLD) {
          resolve();
        } else {
          setTimeout(check, 500);
        }
      });
      socket.on('error', () => {
        stableCount = 0;
        retries++;
        if (retries >= maxRetries) {
          reject(new Error('服务器启动超时'));
        } else {
          setTimeout(check, 500);
        }
      });
      socket.setTimeout(3000, () => {
        socket.destroy();
        stableCount = 0;
        retries++;
        if (retries >= maxRetries) {
          reject(new Error('服务器启动超时'));
        } else {
          setTimeout(check, 500);
        }
      });
    };
    check();
  });
}

// ─── 检查服务器是否已在运行 ──────────────────────────
function checkExistingServer(port) {
  return new Promise((resolve) => {
    const socket = net.createConnection({ port, host: '127.0.0.1' }, () => {
      socket.destroy();
      resolve(true);
    });
    socket.on('error', () => resolve(false));
    socket.setTimeout(2000, () => { socket.destroy(); resolve(false); });
  });
}

// ─── 启动 Python 服务器 ──────────────────────────────
async function startServer() {
  // 1. 先检查是否已有服务器在 17580 运行（start.bat 可能已启动）
  const existing = await checkExistingServer(17580);
  if (existing) {
    serverPort = 17580;
    console.log(`[Echo] 使用已运行的服务器: port ${serverPort}`);
    return true;
  }

  const python = findPython();
  if (!python) {
    console.error('未找到 Python！请安装 Python 3.8+ 或将 python.exe 放到项目目录。');
    return false;
  }

  // 检查 edge_tts
  try {
    execSync(`"${python}" -c "import edge_tts"`, { stdio: 'pipe' });
  } catch {
    console.log('正在安装 edge_tts ...');
    execSync(`"${python}" -m pip install edge_tts --quiet`, { stdio: 'inherit' });
  }

  serverPort = await findFreePort();

  // 定位项目根目录
  const projectRoot = path.join(__dirname, '..');
  console.log(`[Echo] Python: ${python}`);
  console.log(`[Echo] Project: ${projectRoot}`);
  console.log(`[Echo] Port: ${serverPort}`);

  // 用 uvicorn module 启动服务器
  const isWin = process.platform === 'win32';
  const spawnOpts = isWin
    ? { stdio: 'pipe', windowsHide: true, shell: false, cwd: projectRoot, env: { ...process.env } }
    : { stdio: 'pipe', cwd: projectRoot, env: { ...process.env } };

  pythonProcess = spawn(python, ['-m', 'uvicorn', 'src.server:app', '--port', String(serverPort)], spawnOpts);
  pythonProcess.stdout.pipe(process.stdout);
  pythonProcess.stderr.pipe(process.stderr);

  try {
    await waitForServer(serverPort);
    console.log('[Echo] 服务器就绪');
    return true;
  } catch (e) {
    console.error(`[Echo] 服务器启动失败: ${e.message}`);
    return false;
  }
}



// ─── 创建桌面宠物窗口 ──────────────────────────────────
function createPetWindow() {
  const { width: screenWidth } = screen.getPrimaryDisplay().workAreaSize;

  petWindow = new BrowserWindow({
    width: 192,
    height: 208,
    x: screenWidth - 212,
    y: 10,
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
      partition: 'pet-session',
      autoplayPolicy: 'no-user-gesture-required',
    },
  });

  // 禁用缓存
  petWindow.webContents.session.clearCache();

  // pet-session 权限: 自动允许本地页面的媒体/定位权限
  const petSess = session.fromPartition('pet-session');
  petSess.setPermissionRequestHandler((webContents, permission, callback) => {
    const url = webContents.getURL();
    if ((permission === 'media' || permission === 'geolocation') && url.startsWith('http://127.0.0.1')) {
      callback(true);
    } else {
      callback(false);
    }
  });

  petWindow.loadURL(`http://127.0.0.1:${serverPort}/web/pet.html`);

    // 拖拽由 pet.html 点击捕获层经 petWin IPC 驱动(主进程按光标屏幕坐标移动窗口)
    petWindow.setIgnoreMouseEvents(false);

  petWindow.on('closed', () => { petWindow = null; });
}

// ── IPC拖拽(仅桌宠窗口发送): 页面只发dragStart/dragEnd; 主进程16ms定时器跟光标.
//    显式尺寸setBounds防透明窗口移动时DWM拉伸变形.
//    PET_DRAG_MAX_MS硬超时: 渲染进程漏发dragEnd时自动停, 防"窗口追光标锁鼠标" ──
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
      console.log('[main] 桌宠拖拽超时兜底停止');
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

// ── 桌宠缩放: 主窗口发来 scale (0.5~2.0), 调整窗口尺寸并转发给 pet.html ──
const PET_BASE_W = 192;
const PET_BASE_H = 208;
ipcMain.on('pet-resize', (_e, scale) => {
  if (!petWindow) return;
  const w = Math.round(PET_BASE_W * scale);
  const h = Math.round(PET_BASE_H * scale);
  const b = petWindow.getBounds();
  petWindow.setBounds({ x: b.x, y: b.y, width: w, height: h });
});

ipcMain.on('pet-scale', (_e, scale) => {
  if (!petWindow) return;
  const w = Math.round(PET_BASE_W * scale);
  const h = Math.round(PET_BASE_H * scale);
  const b = petWindow.getBounds();
  petWindow.setBounds({ x: b.x, y: b.y, width: w, height: h });
  petWindow.webContents.send('pet-scale-apply', scale);
});

// ─── 创建托盘图标 ──────────────────────────────────────
function createTray() {
  // 生成默认图标（16x16 粉色圆点）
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
      'JH+vBnH7HDt2zJIlS5YsWbJkyZIlS5YsWbJkyZIlS5YsWbJkyZIlS5YsWbL8NwzDV5f+qx+' +
      'ew3f//O3/Y3PDnbn//X3T7QK/vrvRzTQAAAABJRU5ErkJggg==',
      'base64'
    )
  );

  tray = new Tray(icon);
  tray.setToolTip('Echo of Her');

  const contextMenu = Menu.buildFromTemplate([
    { label: '💕 显示窗口', click: () => showWindow() },
    { label: '🐱 显示/隐藏宠物', click: () => togglePet() },
    { type: 'separator' },
    { label: '🔔 开机自启', type: 'checkbox', checked: true, click: (item) => {
      app.setLoginItemSettings({ path: app.getPath('exe'), args: [], openAtLogin: item.checked });
    }},
    { type: 'separator' },
    { label: '🔄 重启服务器', click: () => restartServer() },
    { type: 'separator' },
    { label: '❌ 退出', click: () => quitApp() },
  ]);

  tray.setContextMenu(contextMenu);
  tray.on('double-click', () => showWindow());
}

// ─── 启动加载页/错误页(不依赖服务器端口, data URL直接渲染) ──
const LOADING_HTML = `
  <html><body style="margin:0;height:100vh;display:flex;flex-direction:column;align-items:center;justify-content:center;background:rgba(30,20,40,0.95);font-family:sans-serif;">
    <div style="width:36px;height:36px;border:3px solid rgba(196,168,130,0.25);border-top-color:#c4a882;border-radius:50%;animation:spin 0.9s linear infinite;"></div>
    <p style="color:#c4a882;font-size:14px;margin-top:18px;letter-spacing:2px;">正在唤醒她…</p>
    <style>@keyframes spin{to{transform:rotate(360deg)}}</style>
  </body></html>`;

const ERROR_HTML = `
  <html><body style="margin:0;height:100vh;display:flex;align-items:center;justify-content:center;background:rgba(30,20,40,0.95);color:#ff8899;font-family:sans-serif;text-align:center;padding:20px;">
    <div><h2>😔 启动失败</h2><p>找不到 Python 或服务器启动失败</p><p style="font-size:12px;margin-top:10px;color:#888;">请确保已安装 Python 3.8+</p></div>
  </body></html>`;

// ─── 创建主窗口 ──────────────────────────────────────
function createWindow() {
  const { width: screenWidth } = screen.getPrimaryDisplay().workAreaSize;

  mainWindow = new BrowserWindow({
    ...CONFIG,
    x: screenWidth - CONFIG.width - 20,  // 默认右上角
    y: 80,
    webPreferences: {
      preload: path.join(__dirname, 'preload.js'),
      contextIsolation: true,
      nodeIntegration: false,
      speechRecognition: true,
      autoplayPolicy: 'no-user-gesture-required',
    },
  });

  // 先显示加载页, 服务器就绪后再切真实页面(见 loadMainWindowContent)
  mainWindow.loadURL(`data:text/html;charset=utf-8,${encodeURIComponent(LOADING_HTML)}`);

  // 窗口关闭时隐藏到托盘
  mainWindow.on('close', (e) => {
    if (!app.isQuitting) {
      e.preventDefault();
      hideWindow();
    }
  });

  mainWindow.on('closed', () => {
    mainWindow = null;
  });
}

// 服务器就绪后加载真实页面
function loadMainWindowContent() {
  if (!mainWindow) return;
  // 清缓存: 默认session的HTTP缓存会加载旧JS, 导致前端改动不生效
  mainWindow.webContents.session.clearCache().finally(() => {
    mainWindow.loadURL(`http://127.0.0.1:${serverPort}/index.html`);
  });
}

// ─── 窗口控制 ──────────────────────────────────────
function showWindow() {
  if (mainWindow) {
    mainWindow.show();
    mainWindow.focus();
  }
}

function hideWindow() {
  if (mainWindow) {
    mainWindow.hide();
  }
}

function togglePet() {
  if (!petWindow) {
    createPetWindow();
  } else if (petWindow.isVisible()) {
    petWindow.hide();
  } else {
    petWindow.show();
  }
}

async function restartServer() {
  console.log('[Echo] 重启服务器...');
  if (pythonProcess) {
    pythonProcess.kill();
    pythonProcess = null;
  }
  const ok = await startServer();
  if (ok && mainWindow) {
    mainWindow.loadURL(`http://127.0.0.1:${serverPort}/index.html`);
  }
}

function quitApp() {
  app.isQuitting = true;
  if (pythonProcess) pythonProcess.kill();
  if (mainWindow) mainWindow.destroy();
  if (petWindow) petWindow.destroy();
  app.quit();
}

// ─── IPC 通信 ──────────────────────────────────────
ipcMain.handle('window-minimize', () => {
  if (mainWindow) mainWindow.minimize();
});

ipcMain.handle('window-close', () => {
  if (mainWindow) mainWindow.close();
});

ipcMain.handle('window-maximize', () => {
  if (!mainWindow) return;
  if (mainWindow.isMaximized()) mainWindow.unmaximize();
  else mainWindow.maximize();
});

ipcMain.handle('window-toggle-pin', () => {
  if (mainWindow) {
    const pinned = !mainWindow.isAlwaysOnTop();
    mainWindow.setAlwaysOnTop(pinned);
    return pinned;
  }
  return false;
});

ipcMain.handle('window-toggle-opacity', (e, level) => {
  if (mainWindow) {
    mainWindow.setOpacity(level);
  }
});

ipcMain.handle('get-server-port', () => serverPort);

// ── Pet action relay: 双向同步 主窗口 <-> 桌宠窗口 ──
ipcMain.on('pet-action', (_e, text) => {
  // 主窗口 -> 桌宠窗口
  if (petWindow && !petWindow.isDestroyed() && text) {
    petWindow.webContents.send('pet-action', String(text));
  }
});
ipcMain.on('pet-action-back', (_e, text) => {
  // 桌宠窗口 -> 主窗口
  if (mainWindow && !mainWindow.isDestroyed() && text) {
    mainWindow.webContents.send('pet-action', String(text));
  }
});

// ── Pet drag ── (native -webkit-app-region: drag in CSS, no IPC needed)

// ─── App 生命周期 ──────────────────────────────────
app.whenReady().then(async () => {
  L('whenReady fired');
  // 单实例锁: 开机自启+手动双击会重复开多份窗口, 第二实例直接退出
  const gotTheLock = app.requestSingleInstanceLock();
  L('singleInstanceLock=' + gotTheLock);
  if (!gotTheLock) {
    L('no lock, quitting');
    app.quit();
    return;
  }
  app.on('second-instance', () => {
    L('second-instance fired');
    showWindow();
  });

  // 自动授予媒体/定位权限，桌宠是本地应用
  session.defaultSession.setPermissionRequestHandler((webContents, permission, callback) => {
    const url = webContents.getURL();
    if ((permission === 'media' || permission === 'geolocation') && url.startsWith('http://127.0.0.1')) { callback(true); }
    else { callback(false); }
  });

  L('creating main window...');
  createWindow();
  L('main window created');

  L('starting server...');
  const ok = await startServer();
  L('startServer returned ' + ok);
  if (!ok) {
    if (mainWindow) mainWindow.loadURL(`data:text/html;charset=utf-8,${encodeURIComponent(ERROR_HTML)}`);
    return;
  }

  L('loading main content...');
  loadMainWindowContent();
  L('creating pet window...');
  createPetWindow();
  L('creating tray...');
  createTray();
  L('=== App fully started ===');
});

app.on('window-all-closed', () => { L('window-all-closed (NOT quitting)'); });
app.on('before-quit', () => { L('before-quit fired'); });
app.on('will-quit', () => { L('will-quit'); });
app.on('quit', (e, exitCode) => { L('quit exitCode=' + exitCode); });
app.on('exit', (e, exitCode) => { L('exit exitCode=' + exitCode); });

app.on('before-quit', () => {
  app.isQuitting = true;
  if (pythonProcess) {
    if (process.platform === 'win32') {
      // Windows: taskkill /T 杀整个进程树（uvicorn 子线程也一起杀）
      try { execSync(`taskkill /PID ${pythonProcess.pid} /T /F`, { stdio: 'pipe' }); } catch(e) {}
    } else {
      pythonProcess.kill('SIGTERM');
    }
  }
});
