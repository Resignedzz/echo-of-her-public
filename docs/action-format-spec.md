# Echo Action 格式规范 v1

> 让她能从文字描述"学会"新动作的声明式骨骼动画格式。
> 运行时：`web/scene.js` 的 `AnimationPresets`，叠加在 `baseRot`（HOME 姿态）之上。

---

## 1. 设计原则

1. **叠加而非绝对**：所有数值都是相对于 `baseRot`（待机姿态）的**偏移量**，与现有硬编码动作一致
2. **关键帧 + 振荡**：姿态用关键帧插值，重复动作用正弦振荡叠加
3. **LLM 可生成**：结构简单，字段语义明确，她搜到动作说明后能直接产出 JSON
4. **安全钳制**：运行时校验骨骼名、轴向、偏移上限，防止穿模/崩坏

---

## 2. 文件结构

```
assets/actions/
├── heart.json          # 比心
├── bow.json            # 鞠躬
├── salute.json         # 敬礼
└── ...
```

每个 JSON 文件 = 一个动作。运行时启动时扫描目录、校验、注册。

---

## 3. 格式定义

```jsonc
{
  "format": "echo-action/v1",          // 固定，格式版本
  "name": "heart",                     // 动作唯一 ID（英文小写）
  "label": "比心",                      // 显示名
  "description": "双手在胸前比出爱心",   // 动作说明
  "duration": 2.0,                     // 时长（秒），0.5 ~ 6.0
  "loop": false,                       // 是否循环（待机类用 true）
  "priority": 2,                       // 优先级 1=camera 2=chat-mood 3=chat-keyword
  "source": "chat-keyword",            // 触发源标签
  "keywords": ["比心", "爱心", "love"], // 关键词触发
  "moods": ["happy", "affectionate"],  // 情绪触发
  "transition": {                      // 过渡配置（可选，有默认值）
    "transIn": 0.25,                   // 入场过渡时长（秒）
    "transOut": 0.3,                   // 出场过渡时长（秒）
    "ease": "spring",                  // 缓动：ease | snappy | spring | bounce
    "layerDelay": 0.8                  // 分层延迟系数（头快身慢）
  },
  "bones": {                           // 骨骼轨道（核心）
    "<boneName>": {
      "<axis>": <轨道定义>,            // axis = x | y | z
      "<axis>_osc": <振荡定义>          // 可选，叠加在轴轨道上的正弦振荡
    }
  }
}
```

### 3.1 骨骼名（`<boneName>`）

完整列表（来自 VRM Humanoid 映射）：

| 部位 | 骨骼名 |
|---|---|
| 躯干 | `hips` `spine` `chest` `upperChest` `neck` `head` `jaw` |
| 眼睛 | `leftEye` `rightEye` |
| 左臂 | `leftShoulder` `leftArm` `leftForeArm` `leftHand` + `leftThumb0-2` `leftIndex1-3` `leftMiddle1-3` `leftRing1-3` `leftLittle1-3` |
| 右臂 | `rightShoulder` `rightArm` `rightForeArm` `rightHand` + 手指（命名同上） |
| 左腿 | `leftUpLeg` `leftLeg` `leftFoot` `leftToes` |
| 右腿 | `rightUpLeg` `rightLeg` `rightFoot` `rightToes` |

### 3.2 轴向（`<axis>`）与偏移方向

偏移量 = 叠加到 `baseRot` 上的弧度。方向遵循现有 WaveSpec 规范：

| 骨骼 | x | y | z |
|---|---|---|---|
| `head` | +低头 | +右转 | +右歪 |
| `neck` | +低头 | +右转 | +右歪 |
| `spine` / `chest` | +弓背 | +右转 | +右倾 |
| `rightArm` | +前摆 | +旋前(掌心朝内) | +外展(抬手) |
| `rightForeArm` | — | +旋前 | — |
| `leftArm` | +前摆 | -旋前 | +外展(抬手) |
| `leftForeArm` | — | -旋前 | — |
| 腿部 | — | — | — |

> 左手是右手的镜像：同样的"抬手"动作，`leftArm.z` 用负值。

### 3.3 轨道定义（两种写法）

#### 写法 A：关键帧数组（灵活）

```jsonc
"z": [
  { "t": 0.0,  "v": 0.0,  "ease": "spring" },
  { "t": 0.3,  "v": 0.40 },
  { "t": 1.8,  "v": 0.40 }
]
```

- `t`：时间点（秒），必须在 `[0, duration]` 内，按升序排列
- `v`：该时刻的偏移量（弧度）
- `ease`：从**上一个关键帧**到本帧的缓动（首帧的 ease 无效，默认 `linear`）
- 未写 `ease` 的帧继承线性插值

#### 写法 B：raise-hold-release 简写（LLM 友好）

```jsonc
"z": { "raise": 0.40, "at": 0.3, "hold": 1.2, "release": 0.3, "ease": "spring" }
```

展开为关键帧：
```
[{t:0, v:0, ease:spring}, {t:0.3, v:0.40}, {t:1.5, v:0.40}, {t:1.8, v:0}]
```
（`at` + `hold` + `release` 应 ≤ `duration`，超出自动截断）

### 3.4 振荡定义（`<axis>_osc`）

在轴轨道值上叠加正弦波，用于挥手、拍手等重复动作：

```jsonc
"y_osc": { "freq": 3.0, "amp": 0.18, "phase": 0 }
```

- `freq`：频率（Hz，每秒次数）
- `amp`：振幅（弧度）
- `phase`：相位（弧度，默认 0）

叠加公式：`final_offset = keyframe_value(el) + sin(el * freq * 2π + phase) * amp`

### 3.5 transition 默认值

```jsonc
{ "transIn": 0.25, "transOut": 0.3, "ease": "ease", "layerDelay": 1.0 }
```

### 3.6 接触目标（`contacts`，可选）

声明手的目标位置（可贴近身体，也可指向外部），由 BodyController 的 IK 层在动作姿态与碰撞修正之后求解。
坐标使用锚点朝向坐标 `[右, 上, 前]`（单位米），`右` 分量按手侧自动镜像。

```jsonc
"contacts": [
  {
    "side": "right",              // 必填：right | left
    "anchor": "chest",            // head | chest，默认 head
    "offset": [0.02, 0.10, 0.24], // 目标点相对锚点，默认 [0, 0, 0]
    "handAim": [0, 1, 0.35],      // 手掌朝向，省略则不调整
    "elbow": [0.15, 0.95, 0.02],  // [外, 下, 前] 相对肩，默认 [0.45, 0.55, 0.05]
    "handPose": "heart",          // 手型预设：heart | point | cheek
    "weight": 1,                  // 0 ~ 1，默认 1
    "osc": {                      // 可选：目标点动态振荡
      "axis": "right", "amp": 0.06, "freq": 5, "base": 0, "start": 0.35
    }
  }
]
```

- `weight` 会与动作入场过渡相乘，再由 IK 层权重仲裁
- `handPose`：`heart` 比心 / `point` 伸食指 / `cheek` 虚握贴脸
- `osc.amp` 单位为米，`freq` 单位为 Hz，`start` 为动作内起始秒数

---

## 4. 安全钳制（运行时强制）

| 项 | 限制 |
|---|---|
| 骨骼名 | 必须在 3.1 列表内，否则忽略该轨道 |
| 轴向 | 仅 `x` `y` `z`，否则忽略 |
| 偏移量 `v` | 单轴最大 ±1.5 rad（约 ±86°），超出钳制 |
| 振荡 `amp` | 最大 0.5 rad，超出钳制 |
| `duration` | 0.5 ~ 6.0 秒 |
| `freq` | 0.1 ~ 15 Hz |
| 接触偏移 `offset` / `elbow` | 单轴最大 ±1.0 m |
| 手掌朝向 `handAim` | 单轴最大 ±2.0 |
| 接触振荡 `osc.amp` | 最大 0.2 m |
| `osc.start` | 0 ~ duration 秒 |

校验失败的动作**不注册**，日志输出原因，不影响已有动作。

---

## 5. 示例

### 示例 1：比心（双手胸前合拢）

```jsonc
{
  "format": "echo-action/v1",
  "name": "heart",
  "label": "比心",
  "description": "双手抬到胸前，指尖相触比出爱心",
  "duration": 2.0,
  "keywords": ["比心", "爱心", "love", "比个心"],
  "moods": ["happy", "affectionate"],
  "transition": { "transIn": 0.3, "transOut": 0.4, "ease": "spring", "layerDelay": 0.8 },
  "contacts": [
    {
      "side": "right", "anchor": "chest",
      "offset": [0.02, 0.10, 0.24],
      "handAim": [0, 1, 0.35],
      "elbow": [0.15, 0.95, 0.02],
      "handPose": "heart"
    },
    {
      "side": "left", "anchor": "chest",
      "offset": [0.02, 0.10, 0.24],
      "handAim": [0, 1, 0.35],
      "elbow": [0.15, 0.95, 0.02],
      "handPose": "heart"
    }
  ],
  "bones": {
    "rightArm": {
      "z": { "raise": 0.55, "at": 0.3, "hold": 1.4, "release": 0.3, "ease": "spring" },
      "x": { "raise": 0.30, "at": 0.3, "hold": 1.4, "release": 0.3, "ease": "spring" }
    },
    "rightForeArm": {
      "y": { "raise": 1.0, "at": 0.3, "hold": 1.4, "release": 0.3, "ease": "spring" }
    },
    "leftArm": {
      "z": { "raise": -0.55, "at": 0.3, "hold": 1.4, "release": 0.3, "ease": "spring" },
      "x": { "raise": 0.30, "at": 0.3, "hold": 1.4, "release": 0.3, "ease": "spring" }
    },
    "leftForeArm": {
      "y": { "raise": -1.0, "at": 0.3, "hold": 1.4, "release": 0.3, "ease": "spring" }
    },
    "head": {
      "z": { "raise": 0.08, "at": 0.3, "hold": 1.4, "release": 0.3, "ease": "ease" }
    }
  }
}
```

### 示例 2：鞠躬（躯干前倾）

```jsonc
{
  "format": "echo-action/v1",
  "name": "bow",
  "label": "鞠躬",
  "description": "上身前倾鞠躬致意",
  "duration": 1.8,
  "keywords": ["鞠躬", "谢谢", "感谢", "bow"],
  "moods": ["grateful"],
  "transition": { "transIn": 0.4, "transOut": 0.5, "ease": "ease", "layerDelay": 1.0 },
  "bones": {
    "spine": {
      "x": { "raise": 0.35, "at": 0.4, "hold": 0.8, "release": 0.6, "ease": "ease" }
    },
    "chest": {
      "x": { "raise": 0.25, "at": 0.4, "hold": 0.8, "release": 0.6, "ease": "ease" }
    },
    "head": {
      "x": { "raise": 0.20, "at": 0.4, "hold": 0.8, "release": 0.6, "ease": "ease" }
    },
    "rightArm": {
      "z": { "raise": 0.15, "at": 0.3, "hold": 1.2, "release": 0.3, "ease": "ease" }
    },
    "leftArm": {
      "z": { "raise": -0.15, "at": 0.3, "hold": 1.2, "release": 0.3, "ease": "ease" }
    }
  }
}
```

### 示例 3：敬礼（右手举到眉边）

```jsonc
{
  "format": "echo-action/v1",
  "name": "salute",
  "label": "敬礼",
  "description": "右手抬起至眉边行礼",
  "duration": 1.6,
  "keywords": ["敬礼", "salute"],
  "transition": { "transIn": 0.2, "transOut": 0.25, "ease": "snappy", "layerDelay": 0.6 },
  "bones": {
    "rightArm": {
      "z": { "raise": 0.70, "at": 0.2, "hold": 1.1, "release": 0.3, "ease": "snappy" },
      "x": { "raise": 0.15, "at": 0.2, "hold": 1.1, "release": 0.3, "ease": "snappy" },
      "y": { "raise": 0.40, "at": 0.2, "hold": 1.1, "release": 0.3, "ease": "snappy" }
    },
    "rightForeArm": {
      "y": { "raise": 1.1, "at": 0.2, "hold": 1.1, "release": 0.3, "ease": "snappy" }
    },
    "head": {
      "z": { "raise": -0.05, "at": 0.2, "hold": 1.1, "release": 0.3, "ease": "ease" }
    }
  }
}
```

---

## 6. 与现有系统的映射

| 规范字段 | scene.js 对应 |
|---|---|
| `bones.*.*` 关键帧插值 | `actions[name](el, total)` 内 `bone.rotation.axis = baseRot + offset` |
| `*_osc` 振荡 | `Math.sin(el * freq * 2π + phase) * amp` |
| `transition` | `_actionConfig[name]` |
| `duration` | `play()` 内 duration 映射表 |
| `keywords` / `moods` | 对话情绪/关键词触发层 |
| `priority` / `source` | `play(name, opts)` 的仲裁层 |

运行时会把 JSON 动作编译成一个 `fn(el, total)` 函数，注册进 `actions` dict，与硬编码动作同等对待。

---

## 7. 自主学习流程（方案 2 完整链路）

```
1. 用户说"教她一个比心" / 她自主搜到"爱心手势怎么做"
2. researcher 技能搜索 → 得到文字描述
3. LLM 把描述转成 echo-action/v1 JSON
4. 运行时校验 JSON（骨骼名/轴向/数值钳制）
5. 校验通过 → 写入 assets/actions/<name>.json → 热加载注册
6. 她回复"学会了比心 ❤️"，下次关键词/情绪触发时表演
```

权限：新增 `action.create` 授权项，默认 L2（生成后需用户确认才注册），可调到 L1（自动注册+告知）。
