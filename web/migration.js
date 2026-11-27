// 升级用户首次启动：询问是否把安装目录里的旧数据库导入到用户数据目录
(async function () {
  const modal = document.getElementById('migrationModal');
  if (!modal) return;

  let status = null;
  try {
    const res = await fetch('/api/migration/status');
    if (!res.ok) return;
    status = await res.json();
  } catch (e) {
    return;
  }
  if (!status || !status.pending) return;

  const desc = document.getElementById('migrationDesc');
  const importBtn = document.getElementById('migrationImport');
  const skipBtn = document.getElementById('migrationSkip');
  const sizeText = status.size ? (status.size / 1024 / 1024).toFixed(1) + ' MB' : '';
  desc.textContent = `发现旧版本的数据（${sizeText}）。导入后旧的对话与记忆会出现在新位置，原文件不会被删除。`;
  modal.style.display = 'flex';

  importBtn.addEventListener('click', async () => {
    importBtn.disabled = true;
    skipBtn.disabled = true;
    desc.textContent = '正在导入…';
    try {
      const res = await fetch('/api/migration/import', { method: 'POST' });
      if (res.ok) {
        location.reload();
        return;
      }
      const detail = await res.json().catch(() => ({}));
      desc.textContent = '导入失败：' + (detail.detail || '请稍后重试');
    } catch (e) {
      desc.textContent = '导入失败：' + e.message;
    }
    importBtn.disabled = false;
    skipBtn.disabled = false;
  });

  skipBtn.addEventListener('click', async () => {
    try {
      await fetch('/api/migration/decline', { method: 'POST' });
    } catch (e) {
      // 忽略网络错误：本次先关闭，下次启动还会再问
    }
    modal.style.display = 'none';
  });
})();
