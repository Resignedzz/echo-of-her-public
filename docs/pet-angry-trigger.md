# 桌宠"生气"动作触发逻辑

本文描述生气（angry）动作从消息产生到桌宠播放的完整链路、判定规则与边界情况。生气是继开心、难过、思考之后第四个由情绪驱动的桌宠动作，与语音语调、3D 表情共用同一套情绪判定，三通道同时联动。

## 触发链路总览

生气动作的触发链路由五个环节组成，跨两个窗口和一个主进程：

```
主窗口 (index.html + chat.js)
  doTurn / LLM回复 / fallback / 主动消息
    -> detMood(text)            情绪判定（词表计分）
    -> notifyPet(text, mood, fromHer)
         Electron: echoAPI.sendPetAction (IPC)
         浏览器:   BroadcastChannel('echo-of-her')

Electron 主进程 (main.js)
  ipcMain.on('pet-action') -> petWindow.webContents.send('pet-action')

桌宠窗口 (pet.html)
  echoAPI.onPetAction / petChannel.onmessage
    -> triggerActionFromText(text, mood, fromHer)
    -> fireAction('angry', source)   带 3 秒冷却
    -> triggerAction('angry')        切换精灵图并播放
```

桌宠窗口使用独立 partition（`pet-session`），与主窗口的 session 隔离，BroadcastChannel 和 localStorage 无法跨窗口，因此 Electron 下必须走主进程 IPC 中转；浏览器直开时才用 BroadcastChannel 回退。两条路径的 payload 均为 `{ text, mood, fromHer }`（IPC 侧序列化为 JSON 字符串）。

## 消息来源与 fromHer 语义

`notifyPet` 在 chat.js 中有四个调用点，覆盖全部消息来源：

| 调用点 | fromHer | 含义 |
|---|---|---|
| `doTurn`（用户发送消息） | `false` | 用户说的话，情绪作"共情"响应 |
| LLM 回复完成 | `true` | 她说的话，情绪直接驱动动作 |
| fallback 兜底回复 | `true` | LLM 失败时的固定话术 |
| 主动消息定时器 | `true` | 闲时主动搭话 |

`fromHer` 决定判定优先级（见下节）：她说的话情绪优先，用户说的话问候优先、情绪次之。

## 情绪判定

### 第一层：detMood（chat.js，主窗口）

`detMood` 对文本做关键词计分：每个词表命中一次记 1 分，取最高分情绪；无命中返回 `neutral`。angry 词表共 15 词：

```
生气, 讨厌, 烦死, 气死, 可恶, 混蛋, 太过分, 不是吧,
恶心, 离谱, 无语, 滚, 忍不了, 受够, 不管了
```

同一情绪多词命中会叠加分数，因此"气死我了，太过分了"（angry 2 分）会压过 incidental 的其他命中。

计分存在两个已知特性：

- **平局按词表迭代顺序裁决**。scores 的迭代顺序是 happy → sad → angry → fearful → calm → thinking → embarrassed → affectionate，`score > max` 的严格大于使得平局时靠前的情绪获胜。例如"烦死了"同时命中 sad 的"烦"和 angry 的"烦死"，各 1 分，sad 在前获胜——这条消息会触发难过而非生气。
- **"嗯让我想想"这类短句**曾在 calm 与 thinking 平局时被判为 calm（已知小 bug，与生气无关但同源）。

### 第二层：classifyMood（pet.html，桌宠侧兜底）

桌宠收到消息后，若 mood 为空或不被 `MOOD_ACTIONS` 认识（如 `neutral`、`fearful`、`calm`、`embarrassed`），会用本地正则重新判定文本：

```
/(生气|气死|气人|讨厌|烦死|可恶|太过分|离谱|无语|忍不了|受够)/
```

这张词表与 detMood 的 angry 词表同源但更窄（少了"混蛋、不是吧、恶心、滚、不管了"），另加了"气人"。它只在 mood 通道失效时兜底，因此存在一条补充路径：detMood 判为 neutral 的消息（如只含"气人"），仍可由桌宠侧兜底触发生气。

### 判定优先级

`triggerActionFromText(text, mood, fromHer)` 的完整判定顺序：

1. **她的消息（fromHer=true）**：情绪映射命中即触发，最高优先级
2. **问候词**（WAVE_WORDS：你好/嗨/晚安/拜拜等）→ 挥手
3. **用户消息的情绪**（共情响应）→ 对应情绪动作
4. **同意词**（AGREE_WORDS，且有 AGREE_NEG 否定词保护）→ 同意动作

对生气动作而言，这意味着一个边界情况：用户消息"你好，我快气死了"会先命中问候词触发挥手，而非生气。她的消息不存在此问题，"太过分了！"直接触发生气。

## 触发与播放

### 冷却

`fireAction` 对每个动作维护独立时间戳，同一动作 3 秒内不重复触发。判定链已命中但处于冷却期时静默丢弃，不影响后续消息。

### 播放配置

```
angry: { sheet: '../assets/pet-actions/pet-action-angry.png',
         cols: 16, rows: 8, frames: 104, fps: 24,
         loop: false, returnAfter: 2000 }
```

精灵图 16×8 网格（180×240 单元），104 帧按 24fps 播放约 4.33 秒，播完停 2 秒自动回休息。素材为萌系委屈式生气（嘟嘴 + 握拳），源视频 207 帧隔帧采样而来，结尾定格在情绪顶点。

### 三通道联动

同一 `detMood` 结果同时驱动三个表现层：

| 通道 | 实现 | 生气时的表现 |
|---|---|---|
| 桌宠动作 | pet.html `MOOD_ACTIONS` | 生气嘟嘴精灵图动画 |
| 语音语调 | chat.js `bMoods` | angry = [1.20, 1.15]（语速、音调上扬） |
| 3D 表情 | scene.js `moodExprs` | browDown 0.6 + mouthPress 0.3 + noseSneer 0.25 |

另有顶栏情绪徽标（`moodMap.angry → '不太好'`）作辅助反馈。

## 手动触发与调试

- 标签栏点击"生气嘟嘴"标签（`renderTags` 生成的入口，与情绪链路无关，直接调用 `triggerAction`）
- 控制台：`window.triggerAction('angry')`
- 模拟她的生气消息（浏览器直开时）：

```js
new BroadcastChannel('echo-of-her')
  .postMessage({ text: '太过分了，气死我了！', mood: 'angry', fromHer: true })
```

- 验证情绪兜底（不带 mood，由 classifyMood 判文本）：

```js
new BroadcastChannel('echo-of-her')
  .postMessage({ text: '哼，讨厌！', fromHer: true })
```

## 相关文件

| 文件 | 内容 |
|---|---|
| `web/chat.js` | `detMood`、`notifyPet`、TTS 语调映射 |
| `web/pet.html` | `MOOD_ACTIONS`、`classifyMood`、`triggerActionFromText`、`fireAction`、`ACTION_CONFIG` |
| `web/scene.js` | `moodExprs.angry` 3D 表情 |
| `electron-app/main.js` | `pet-action` IPC 中转 |
| `electron-app/preload.js` | `sendPetAction` / `onPetAction` 桥接 |
| `assets/pet-actions/pet-action-angry.png` | 生气精灵图 |

## 扩展新情绪动作

2026-08-24 起 pet.html 改为单一动作注册表 `ACTIONS`（`ANIMATIONS`/`TAG_LABELS`/`ACTION_CLASSES`/`ACTION_CONFIG`/`MOOD_ACTIONS`/问候/同意动作名全部自动派生，CSS 也无需逐动作添加规则）。补一个新情绪（如 fearful、embarrassed）只需两步：

1. **生成精灵图**：`_gen_new_actions_v4.py` 的 `VIDEOS` 登记源视频并运行；
2. **登记动作**：pet.html 的 `ACTIONS` 加一条（label/sheet/cols/rows/frames/fps/returnAfter + `moods: ['fearful']`），并在 `MOOD_WORDS` 登记该情绪的本地词表（顺序即判定优先级，明确情绪词排在 thinking 前）。

非情绪动作（如纯展示动作）更简单，只登记 `ACTIONS` 一条即可。detMood 与 3D 表情、TTS 语调的对应情绪通道通常已预先就绪，无需改动。
