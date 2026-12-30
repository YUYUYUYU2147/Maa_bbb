# 角色出招表

每个 JSON 文件描述一个角色的一个乐土流派。文件名可以自定义，但必须放在本目录并使用 `.json` 后缀。

最小结构如下：

```json
{
  "character": "角色名",
  "variant": "流派标识",
  "profile": {
    "requires_signet": "核心刻印名",
    "opening": ["support_1", "support_2"],
    "cycle": ["weapon"],
    "interval_ms": 120,
    "support_interval_s": 30
  },
  "touch_actions": {
    "weapon": [1045, 512]
  }
}
```

`cycle` 和 `opening` 使用 `CharacterCombat` 支持的动作名。常用动作包括 `attack`、`weapon`、`support_1`、`support_2`、`elysian_support`、`ultimate`、`star_ring`、`dodge`、`movement` 和 `branch`。新增配置后，需要在 `tasks/周常/往世乐土.json` 的角色下拉框中注册对应的 `character` 和 `variant`。

可选字段 `hold_attack`（布尔，默认 `false`）：为 `true` 时战斗中**全程按住普攻**——开始战斗时按下、战斗结束/停止/异常时自动松开；按住期间不执行 `attack` 点按，也不触发 `branch`（两者共用普攻按钮，互斥）。按下与松开分别使用资源包节点 `按下攻击_action` / `松开攻击_action`，安卓端为触摸、桌面端为按键。

## 连招序列 `steps`（可选）

当普攻与分支/武器技需要固定节奏时，用 `steps` 代替 `cycle`。每个元素是一条动作，每次重入只推进一步，`repeat` 次重复执行：

```json
"steps": [
  { "action": "attack", "repeat": 4, "interval_ms": 110 },
  { "action": "weapon", "repeat": 1, "interval_ms": 220 },
  { "action": "branch", "repeat": 1, "hold_ms": 620, "interval_ms": 260 }
]
```

- `interval_ms`：本步每个动作后的间隔（缺省用 `profile.interval_ms`）。
- `hold_ms`：仅 `branch` 使用，长按普攻的按住时长（桌面端覆盖 `LongPressKey` 的 `duration`，安卓端为触摸按下-抬起时长）。
- `touch`：仅触摸端使用，覆盖 GLOBAL `touch_actions` 中该动作的坐标，如 `[x, y]`。
- `once`：该步每场战斗只执行一次（例如符华开局点一次武器技，之后一直平 A）；跳过后自动进入下一步。

## 条件动作 `conditional`（可选）

按屏幕条件插入动作，未满足时不插入，适合"能量够才开大""出现标记才分支"：

```json
"conditional": [
  { "action": "ultimate", "once": true,
    "condition": { "energy": { "node": "技能_能量条", "min": 1.0 } } },
  { "action": "branch", "interval_s": 5.0,
    "condition": { "node": "战斗逻辑-浮生·渡尘之羽-分支就绪" } }
]
```

- `once`：每场战斗只触发一次（按 task_id 记录）。
- `interval_s`：两次触发的最小间隔。
- `condition.node`：自定义识别节点命中即满足；`condition.expected` + `roi`：OCR 文本匹配；`condition.energy`：`当前/上限` 比值达到 `min`。
