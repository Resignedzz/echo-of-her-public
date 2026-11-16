/**
 * Echo Pet — Standalone Preload
 * petWin: 点击捕获层的窗口拖拽通道(主进程读光标屏幕坐标移动窗口)
 */
const { contextBridge, ipcRenderer } = require('electron');

contextBridge.exposeInMainWorld('petWin', {
  dragStart: () => ipcRenderer.send('pet-drag-start'),
  dragEnd: () => ipcRenderer.send('pet-drag-end'),
});
