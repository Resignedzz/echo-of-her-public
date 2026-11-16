/**
 * Echo of Her — Preload Script
 */

const { contextBridge, ipcRenderer } = require('electron');

contextBridge.exposeInMainWorld('echoAPI', {
  // 窗口控制
  minimize: () => ipcRenderer.invoke('window-minimize'),
  maximize: () => ipcRenderer.invoke('window-maximize'),
  close: () => ipcRenderer.invoke('window-close'),
  togglePin: () => ipcRenderer.invoke('window-toggle-pin'),
  setOpacity: (level) => ipcRenderer.invoke('window-toggle-opacity'),
  getPort: () => ipcRenderer.invoke('get-server-port'),
  // 桌宠联动: 双向同步 主窗口 <-> 桌宠窗口
  sendPetAction: (text) => ipcRenderer.send('pet-action', text),
  onPetAction: (callback) => {
    ipcRenderer.on('pet-action', (_e, text) => callback(text));
    return () => { /* cleanup not critical */ };
  },
});

// 桌宠窗口专用: 反向同步到主窗口
contextBridge.exposeInMainWorld('petSync', {
  backToMain: (text) => ipcRenderer.send('pet-action-back', text),
});

// 桌宠窗口拖拽通道(pet.html点击捕获层使用; 主窗口不发送)
contextBridge.exposeInMainWorld('petWin', {
  dragStart: () => ipcRenderer.send('pet-drag-start'),
  dragEnd: () => ipcRenderer.send('pet-drag-end'),
  resize: (scale) => ipcRenderer.send('pet-resize', scale),
});

// 桌宠缩放同步: 主窗口 → 桌宠窗口
contextBridge.exposeInMainWorld('petScale', {
  send: (scale) => ipcRenderer.send('pet-scale', scale),
  onReceive: (callback) => {
    ipcRenderer.on('pet-scale-apply', (_e, scale) => callback(scale));
  },
});
