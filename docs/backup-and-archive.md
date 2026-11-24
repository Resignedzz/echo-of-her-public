# 备份与归档策略

> 适用：Echo of Her（本地优先桌面应用 + 实验证据链 + 敏感运行数据）
> 原则：3-2-1；按“能否重建”分层；隐私数据永不上云；先定 RPO 再定频率。

## 1. 目标

| 对象 | RPO | RTO | 说明 |
|---|---|---|---|
| 代码与文档 | 0（每次 push） | 30 分钟 | 远端 + bundle 双保险 |
| 实验报告 / 规划文档 | 0（随提交） | 30 分钟 | 必须在 git 内，不能只在本机 |
| 发布产物（exe / 视频） | 1 个版本 | 2 小时 | GitHub Release + 冷备 |
| 运行数据库 `echo.db` | ≤ 24 小时 | 30 分钟 | 每日在线备份 |
| `.env` | 变更即备份 | 1 小时 | 加密后离线存放 |

## 2. 资产分层

| 层级 | 内容 | 存放位置 | 是否入库 |
|---|---|---|---|
| L1 版本库 | 源码、测试、`reports/`、规划文档、`.trae` 技能、软著 md 源 | 仓库 + GitHub 远端 | 是 |
| L2 发布产物 | 安装包 exe、demo mp4、软著 pdf、`SHA256SUMS.txt` | GitHub Release | 否（大二进制） |
| L3 运行数据 | `echo.db`、`.env`、`data/`、`voice_samples/` | 仅本机加密备份 | 否（隐私 / 高频变化） |
| L4 冷备 | bundle、整树 zip、L2/L3 归档 | 移动硬盘 / 另一块盘 | 不适用 |

**入库判定**：文本、体积小、长期有价值、不含隐私、不随运行自动变化。
**不入库判定**：大二进制、含隐私、每次运行变化、可重新生成。

## 3. 备份脚本

### 3.1 数据库每日备份

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File scripts\backup_db.ps1
```

- 使用 `VACUUM INTO` 做在线一致快照，不直接复制正在写入的库。
- 产物：`<BackupDir>\db\echo-YYYYMMDD.db`（默认 `F:\echo-backups\db`）。
- 保留：最近 14 天全留；更早的每月保留最早一份；超过 12 个月删除。

### 3.2 每周全历史 bundle

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File scripts\weekly_bundle.ps1
```

- `git bundle --all` 生成含全部分支与 tag 的单文件，可在无网络、无远端时完整恢复。
- 产物：`<BackupDir>\git\eoh-YYYYMMDD.bundle`，保留最近 12 份。
- 整树归档：每月 1–7 号自动执行，或加 `-WithTree` 强制；产物 `tree\eoh-tree-YYYYMMDD.zip`，保留 6 份。
- 整树排除：`.git`、`node_modules`、`dist`、`build-res`、`data`、`voice_samples`、`*.db`、`.env`。

## 4. 计划任务

| 任务名 | 时间 | 命令 |
|---|---|---|
| `EchoOfHer\BackupDB` | 每日 23:30 | `scripts\backup_db.ps1` |
| `EchoOfHer\WeeklyBundle` | 每周日 20:00 | `scripts\weekly_bundle.ps1` |

注册命令（当前用户，无需管理员）：

```powershell
$repo = "F:\echo-of-her"
schtasks /Create /F /SC DAILY /ST 23:30 /TN "EchoOfHer\BackupDB" `
  /TR "powershell.exe -NoProfile -ExecutionPolicy Bypass -File `"$repo\scripts\backup_db.ps1`""
schtasks /Create /F /SC WEEKLY /D SUN /ST 20:00 /TN "EchoOfHer\WeeklyBundle" `
  /TR "powershell.exe -NoProfile -ExecutionPolicy Bypass -File `"$repo\scripts\weekly_bundle.ps1`""
```

> 仓库路径变化（例如迁移到 `F:\echo-of-her`）后，用上面的命令重新注册即可覆盖旧任务。

## 5. 周期表

| 周期 | 动作 |
|---|---|
| 每次任务结束 | 提交 + push；报告与规划同批入库 |
| 每日 23:30 | `echo.db` 在线备份 |
| 每周日 20:00 | git bundle（每月首个周日含整树 zip） |
| 每月首个周日 | 冷备盘整树归档 + `.env` 加密备份 |
| 每季度 | 恢复演练、清理过期备份、校验 Release 校验和 |
| 每次发版 | `rebuild.bat` → 冒烟 → `SHA256SUMS.txt` → Release → 只留最新 dist |

## 6. 恢复演练（每季度一次）

1. 从 bundle 克隆：`git clone <bundle> eoh-restore`
2. 运行 `python -m pytest`，必须 **214 passed**。
3. 用最新 `echo-YYYYMMDD.db` 替换 `echo.db`，启动后端，打开记忆页并完成一轮对话。
4. 记录演练日期、bundle 文件、恢复耗时，写入 `learning_journal` 或提交说明。

## 7. 红线

- `.env`、`echo.db`、`resume/` 不推任何远端。
- 不删除唯一冷备副本；删除前先确认另一份可用。
- 不改写 git 历史、不 force push。
- 发布前必须冒烟通过；冒烟失败不得上传安装包。
