# Debug Session: audio-service-crash

- Session ID: `audio-service-crash`
- PROJECT_ROOT: `F:\echo-of-her`
- DEBUG_EVIDENCE_DIR: `C:\Users\ASUS\AppData\Local\Temp\trae-debug\echo-of-her\audio-service-crash`
- NDJSON 日志: `C:\Users\ASUS\AppData\Local\Temp\trae-debug\echo-of-her\audio-service-crash\trae-debug-log-audio-service-crash.ndjson`
- env 文件: `C:\Users\ASUS\AppData\Local\Temp\trae-debug\echo-of-her\audio-service-crash\audio-service-crash.env`
- Chromium 日志: `C:\Users\ASUS\AppData\Local\Temp\trae-debug\echo-of-her\audio-service-crash\chromium.log`
- progress_status: in_progress

## 症状

Electron 主进程日志：

```
[2026-11-12T12:46:15.625Z] CHILD GONE: {"type":"Utility","reason":"crashed","exitCode":-1,
 "serviceName":"audio.mojom.AudioService","name":"Audio Service"}
[2026-11-12T12:40:46.927Z] RENDERER GONE: 3 reason=crashed exit=-1
```

表现为偶发：约 6 分钟内出现一次 Audio Service 崩溃，期间伴随 STT 空结果、rAF 帧间隔长期 >100ms。

## 假设（可证伪）

| ID | 假设 | 观测点 | 判定条件 |
|----|------|--------|----------|
| A | 音频图节点泄漏：每次 `beginLis()` 新建 MediaStreamSource + ScriptProcessor，`stopLis()` 只断开 processor 输出，src/mute 未断开；`aCtx` suspended 时被整体替换但旧实例未 close，多轮后节点/上下文持续累积 | 每轮聆听结束上报：AudioContext 实例数、ScriptProcessor 创建数、source 节点数、`aCtx.state` | 计数随对话轮次单调增长，且崩溃前处于高位 → CONFIRMED |
| B | TTS 播放侧过载：流式 TTS 用 `new Audio(blobURL)` 频繁创建/释放 + `interruptHer()` 批量 revoke，播放与打断密集时压垮 audio service | Audio 元素创建数、打断次数、崩溃时刻与 TTS 播放/打断的时间相关性 | 崩溃集中在 TTS 播放/打断窗口，且 Audio 元素创建速率高 → CONFIRMED |
| C | 系统音频设备/驱动层：WASAPI 设备切换、采样率不匹配、独占模式、USB/蓝牙设备热插拔 | Chromium 日志中 audio service 崩溃前后设备/格式相关行；崩溃是否与切设备同时发生 | Chromium 日志出现设备/格式错误或设备变更记录 → CONFIRMED |
| D | CPU 饥饿触发看门狗：ScriptProcessor(4096) + MediaPipe + 3D 渲染，音频实时线程得不到调度，audio service 心跳超时被判崩溃 | 崩溃前后 rAF 帧间隔均值/长任务数量、audio service 存活时长 | 崩溃均发生在持续低帧率（>100ms/帧）区间 → CONFIRMED |
| E | 多渲染进程音频竞争：主窗口 + 宠物窗口同时占用音频会话，Electron 多 webContents 冲突 | 崩溃时 pet 窗口音频播放状态、webContents 音频状态 | 仅在宠物窗口同时播放音频时崩溃 → CONFIRMED |

## 运行记录

### runId: pre-fix（插桩 + Chromium verbose 日志）

启动方式：`electron . --enable-logging --log-file=<证据目录>/chromium.log --v=1 --remote-debugging-port=9222`，chat.js 内置计数上报 Debug Server（7777）。

1. 启动 12:50:59Z，`[Mic] ready — aec=true ns=true agc=true sr=48000`，输入设备 Realtek，输出设备 Realtek，`endpoint_buffer_size_frames=4800 (100ms)`，无任何设备/格式错误。
2. 音频图压力：CDP 驱动 27 轮 beginLis/stopLis → `spCreated 0→28`、`srcCreated 1→29`、`ctxCreated` 恒为 1；`aCtx.state` 始终 running，无 `statechange`，Audio Service 无异常。
3. TTS 压力：6 轮 speak + interruptHer → `interrupts=6`，aCtx 保持 running，无崩溃。
4. 稳定性窗口：插桩实例连续运行 3.5 分钟（含真实对话、STT/TTS、MediaPipe），全程无 `CHILD GONE`。
5. 主线程帧间隔心跳：`avgFrameMs=136.2 / 161.6`（约 6~7fps），与 scene.js `large frame delta streak` 日志一致。
6. 强制结束对照：`Stop-Process electron -Force` 后，主进程输出以 `Command failed with exit code -1` 结束，本次未打印 `CHILD GONE`。

### 历史日志时间线对照（关键）

| 主进程日志 | 时间 | 同一时刻发生了什么 |
|---|---|---|
| `RENDERER GONE: 3 reason=crashed exit=-1` | 12:40:46.927Z | 紧接 `Stop-Process electron,python -Force`（12:40:44 左右），8 秒后启动下一实例 |
| `CHILD GONE: Audio Service reason=crashed exit=-1` | 12:46:15.625Z | 紧接 `Stop-Process electron,python -Force`（12:46:15 左右），9 秒后启动下一实例 |
| 其余 3 次强制结束 | 12:47~12:48、12:54:29 | 均只出现 `Command failed with exit code -1`，未出现 GONE 行 |

即：每一条 `GONE ... reason=crashed` 都发生在「应用被外部强杀」的同一秒内，且正常运行的多个窗口期（4 分钟 / 5 分钟 / 3.5 分钟）内一次都没有出现。

## 结论

| ID | 假设 | 判定 | 依据 |
|----|------|------|------|
| A | 音频图节点泄漏导致 Audio Service 崩溃 | REJECTED（作为崩溃原因）/ 泄漏本身 CONFIRMED（独立缺陷） | 27 轮聆听使 `srcCreated` 1→29、`spCreated` 0→28 持续增长且 source/mute 节点从未 disconnect（`stopLis` 只断开 processor 输出），但 aCtx 始终 running、Audio Service 未崩 |
| B | TTS 播放/打断密集压垮 audio service | REJECTED | 6 轮 speak+interrupt 压力测试无异常；真实对话期间 TTS 数十次请求亦无崩溃 |
| C | 系统音频设备/驱动层问题 | REJECTED | Chromium verbose 日志中设备枚举、WASAPI 打开/格式协商全部成功（Realtek，48k，PCM_LOW_LATENCY），无设备错误或热插拔记录 |
| D | CPU 饥饿触发 audio service 看门狗 | REJECTED（作为崩溃原因） | 低帧率确实存在（136~161ms/帧），但该状态下持续运行 3.5 分钟未崩溃 |
| E | 多渲染进程音频竞争 | REJECTED | 主窗口 + 宠物窗口并存期间无音频会话冲突；压力测试期间宠物窗口持续存在 |

**根因**：`CHILD GONE ... audio.mojom.AudioService reason=crashed exit=-1` 不是运行时自发崩溃，而是**应用被外部强制结束（Stop-Process -Force）时的进程回收产物**：浏览器主进程被直接杀掉，Chromium 来不及有序关闭音频服务子进程，Electron 的 `child-process-gone` 便把它报告为 crashed/-1。是否打印取决于回收时序，因此只偶尔出现。

**附带发现（真实但与本崩溃无关）**：

1. 音频图泄漏（假设 A）：每次聆听都会新建 `MediaStreamAudioSourceNode` + `ScriptProcessorNode`，`stopLis` 既没有断开 source 也没有断开 mute 增益节点，长时间使用会累积节点。
2. 主线程帧率仅 6~7fps（MediaPipe Pose + 4 万粒子/706 骨骼渲染），会放大 STT/TTS 的响应延迟与 `large frame delta` 告警。

**建议**：无需为「Audio Service 崩溃」改代码；若要减少 `GONE` 噪音，重启应用时用托盘「退出」/正常关闭，而不是强制杀进程。音频图泄漏与帧率问题可作为独立优化项。

progress_status: resolved

