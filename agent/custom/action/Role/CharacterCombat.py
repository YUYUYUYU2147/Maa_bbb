"""短周期角色执行器。每次输入前重新检查战斗 HUD，支持随时停止。"""
import json
import time
import re

from maa.custom_action import CustomAction
from ...utils import DesktopInput, MoveInput
from ...utils.CharacterProfiles import CHARACTER_PROFILES, MUMU_TOUCH_ACTIONS

# 安卓端（模拟器）只能走触摸坐标；桌面端资源包会提供 角色战斗-按键-<动作> 节点改用键码。
TOUCH_NODE = "角色战斗-触摸"
# 长按使用独立触摸点：周期性点按走 contact=0，其 touch_up 会把同一 touch 的按住一起抬起。
HOLD_CONTACT = 1
# 按住期间定期刷新一次（松开→立即重按）：修复误判战斗后"幽灵按住"导致下一层不普攻。
HOLD_REFRESH_S = 5.0


class CharacterCombat(CustomAction):
    def __init__(self):
        super().__init__()
        self.input_nodes = {}
        self.support_at = {}
        self.signet_check_at = {}
        self.ultimate_at = {}
        self.star_ring_at = {}
        self.dodge_at = {}
        self.target_lock_at = {}
        self.movement_at = {}
        self.movement_index = {}
        self.branch_at = {}
        self.step_index = {}
        self.once_keys = {}          # 本场只执行一次的动作记录的 key
        self.conditional_at = {}     # 带条件动作的最近执行时间
        self.holding = False
        self.hold_key = None
        self.hold_release = True
        self.hold_at = 0.0

    @staticmethod
    def _is_desktop(context):
        """桌面端判定：沿用 MoveInput/DesktopInput 的节点存在性检测，异常时按安卓端处理。"""
        try:
            return DesktopInput.available(context)
        except Exception:
            return False

    @staticmethod
    def _still_fighting(context, image):
        """仍在战斗：任一判据命中即可，避免单一识别抖动就停手。

        「战斗中」模板与血量 HUD 都可能偶发漏检：血量文本在低血量/特效遮挡时
        会被读成没有斜杠的串（如 "1366"），只认它会误判战斗结束导致原地站桩。
        """
        for node in ("战斗逻辑-战斗中", "角色战斗-生命HUD"):
            try:
                result = context.run_recognition(node, image)
            except Exception:
                continue
            if result and result.hit:
                return True
        return False

    def _drop_hold(self, context):
        """画面已不是战斗：立即松开并清掉记账，避免把"幽灵按住"带进下一层。"""
        if self.hold_key is None:
            return
        self.holding = False
        self.hold_key = None
        self._release_attack(context)

    def run(self, context, argv):
        self.holding = False
        self.hold_release = True
        try:
            return self._run(context, argv)
        except Exception as exc:
            # 异常不得越过 ctypes 回调边界，否则框架可能继续高速重试。
            print(f"CharacterCombat stopped: {type(exc).__name__}: {exc}", flush=True)
            return False
        finally:
            # 只有判定为战斗结束/停止/异常时才松开；动作跑完会保持按住，
            # 由下一次节点重入接着按住并轮转周期动作。
            if self.holding and self.hold_release:
                self.holding = False
                self.hold_key = None
                self._release_attack(context)

    def _run(self, context, argv):
        raw_params = getattr(argv, "custom_action_param", None)
        if isinstance(raw_params, str):
            try:
                params = json.loads(raw_params or "{}")
            except json.JSONDecodeError:
                params = {}
        else:
            params = raw_params or {}
        if not isinstance(params, dict):
            params = {}
        role = params.get("character")
        variant = params.get("variant")
        profile = CHARACTER_PROFILES.get(role, {}).get("variants", {}).get(variant)
        if not profile or params.get("confirmed_signet") != profile["requires_signet"]:
            print("CharacterCombat: 角色/变体/核心刻印未确认，停止输入", flush=True)
            return False
        # battle 为当前楼层（ElysianRun 传入），让 once/step 记账按每层战斗重置。
        battle = params.get("battle", "")
        key = (argv.task_detail.task_id, role, variant, battle)
        actions = self._next_cycle(context, key, profile)
        now = time.monotonic()
        # 可选的按条件触发的动作（例如能量够时放大招、检测到标记时先分支）：
        # 由 characters 配置里的 conditional 列表描述，条件未满足时不插入，
        # 不依赖角色硬编码；interval 控制最短间隔，once 表示每场仅一次。
        for entry in profile.get("conditional", []):
            name = entry.get("action")
            if not name or (entry.get("once") and self._once_done(key, name)):
                continue
            interval = float(entry.get("interval_s", 0))
            if interval and now - self.conditional_at.get((key, name), -1e9) < interval:
                continue
            if not self._condition_met(context, entry.get("condition", {})):
                continue
            actions.insert(0, name)
            self.conditional_at[(key, name)] = now
            if entry.get("once"):
                self.once_keys[(key, name)] = True
            break
        # 必杀释放：按周期尝试（能量不足时按键无效）。首次不立即触发，
        # 避免开局大招动画把随后的武器技按键吞掉；第一次在间隔到期后才按。
        if profile.get("ultimate") and now - self.ultimate_at.get(key, -1e9) >= profile.get("ultimate_interval_s", 15):
            actions.insert(0, "ultimate")
        fallback = profile.get("ultimate_fallback_interval_s")
        if fallback:
            # 首次以本场战斗开始时间为起点，之后以最近一次释放时间为起点。
            started = self.conditional_at.setdefault((key, "battle_start"), now)
            last = self.ultimate_at.get(key, started)
            if now - last >= float(fallback) and "ultimate" not in actions:
                actions.insert(0, "ultimate")
        if profile.get("star_ring") and now - self.star_ring_at.get(key, -1000) >= profile.get("star_ring_interval_s", 18):
            actions.insert(0, "star_ring")
        if profile.get("dodge") and now - self.dodge_at.get(key, -1000) >= profile.get("dodge_interval_s", 2.2):
            actions.insert(0, "dodge")
        if profile.get("target_lock") and now - self.target_lock_at.get(key, -1000) >= profile.get("target_lock_interval_s", 3.0):
            actions.insert(0, "target_lock")
        if profile.get("movement") and now - self.movement_at.get(key, -1000) >= profile.get("movement_interval_s", 1.8):
            # 可选的定时移动；华裳配置不启用，不能替代场景中的接敌判断。
            actions.insert(0, "movement")
        if profile.get("branch") and not profile.get("hold_attack") and now - self.branch_at.get(key, -1000) >= profile.get("branch_interval_s", 6.0):
            # 出招表中的“攻击（长按）”是分支·无声的利刃；它不能用一次
            # Click 代替，否则只会继续普通攻击而丢失高倍率分支。
            actions.insert(0, "branch")
        if profile.get("elysian_support") and time.monotonic()-self.signet_check_at.get(key,-1000)>=3:
            actions.insert(0,"elysian_support")
        if time.monotonic() - self.support_at.get(key, -1000) >= profile["support_interval_s"]:
            actions = list(profile["opening"]) + actions
        if profile.get("hold_attack"):
            # 全程按住普攻：按住期间不再点攻击；其他动作走不同按钮，与按住互不冲突。
            actions = [
                a for a in actions
                if (a.get("action") if isinstance(a, dict) else a) != "attack"
            ]
            if self.hold_key is not None and self.hold_key != key:
                # 上一场没松开（异常退出等）先补一次松开，避免按键残留。
                self._release_attack(context)
                self.hold_key = None
            self.holding = True
            self.hold_release = True          # 任何提前返回都松手；正常跑完会改回 False
            if self.hold_key != key:
                if not self._press_attack(context):
                    return False
                self.hold_key = key
                self.hold_at = time.monotonic()
            elif time.monotonic() - self.hold_at >= HOLD_REFRESH_S:
                # 两个节点无 pre/post_delay：松开后立刻重按，空档只有一次 adb 往返（约 10~40ms）。
                self._release_attack(context)
                self.hold_at = time.monotonic()
                if not self._press_attack(context):
                    return False
            if not actions:
                # cycle 为空且没有其它待执行动作：只做一轮 HUD 检查就返回，
                # 由节点重入去执行到期的周期动作；按住状态通过跨调用保持。
                print(f"CharacterCombat: {role}/{variant} hold_attack 持续按住，直到战斗结束", flush=True)
                if context.tasker.stopping:
                    return False
                image = context.tasker.controller.post_screencap().wait().get()
                if not self._still_fighting(context, image):
                    self._drop_hold(context)
                    return True
                disabled = context.run_recognition("角色战斗-战后禁用", image)
                if disabled and disabled.hit:
                    print("CharacterCombat: post-battle HUD, no input", flush=True)
                    return False
                time.sleep(profile["interval_ms"] / 1000.0)
                self.hold_release = False     # 战斗仍在：保持按住
                return True
        # 桌面端每动作都要截图+识别三次，单次开销 150~300ms，会把配置的 interval_ms
        # 拉长到 1.6~2.1 倍，连招窗口对不上；这里只在桌面端改成每轮 cycle 检查一次，
        # 循环内仅做轻量的 stopping 判断（安卓端仍按原逻辑逐动作检查）。
        desktop = self._is_desktop(context)
        if desktop:
            image = context.tasker.controller.post_screencap().wait().get()
            # 血量 OCR 在低血量/特效遮挡时会读成没有斜杠的串（如 "1366"）而漏检，
            # 不能单凭它判定战斗结束；「战斗中」模板命中同样说明还在打。
            if not self._still_fighting(context, image):
                return True
            disabled = context.run_recognition("角色战斗-战后禁用", image)
            if disabled and disabled.hit:
                print("CharacterCombat: post-battle HUD, no input", flush=True)
                return False
        for action in actions:
            if context.tasker.stopping:
                return False
            # 动作项可以是字符串，也可以是 steps 给出的 dict（带本步每步间隔/按住时长）。
            step = action if isinstance(action, dict) else {}
            interval_ms = float(step.get("interval_ms", profile["interval_ms"]))
            if not isinstance(action, str):
                action = step.get("action")
                if not action:
                    continue
            if not desktop:
                # 安卓端保持原逻辑：每个动作前都确认战斗状态，及时收手。
                image = context.tasker.controller.post_screencap().wait().get()
                if not self._still_fighting(context, image):
                    return True
                disabled = context.run_recognition("角色战斗-战后禁用", image)
                if disabled and disabled.hit:
                    print("CharacterCombat: post-battle HUD, no input", flush=True)
                    return False
            if action == "elysian_support":
                self.signet_check_at[key]=time.monotonic()
                # 安卓端每个动作前都截图，直接用当前帧；桌面端 image 是整轮开始时的帧，
                # 可能是几秒前的画面，充能条要按当下状态判断，所以单独取一帧。
                charge=context.run_recognition(
                    "角色战斗-英桀助战充能",
                    context.tasker.controller.post_screencap().wait().get() if desktop else image)
                values=re.findall(r"(\d{2,4})[/7](\d{2,4})", "".join(r.text for r in charge.all_results)) if charge and charge.hit else []
                if not any(a==b and int(a)>0 for a,b in values):continue
            if action == "movement":
                if not self._move_short(context, key, profile):
                    return False
                self.movement_at[key] = time.monotonic()
                print(f"CharacterCombat: {role}/{variant} movement", flush=True)
                deadline = time.monotonic() + interval_ms / 1000
                while time.monotonic() < deadline:
                    if context.tasker.stopping:
                        return False
                    time.sleep(0.02)
                continue
            if action == "branch":
                if not self._hold_attack(context, profile, step.get("hold_ms")):
                    return False
                self.branch_at[key] = time.monotonic()
                print(f"CharacterCombat: {role}/{variant} branch", flush=True)
                deadline = time.monotonic() + interval_ms / 1000
                while time.monotonic() < deadline:
                    if context.tasker.stopping:
                        return False
                    time.sleep(0.02)
                continue
            # 战后仍有生命条，但武器位已变成刷新门按钮，必须单独拒绝。
            node = self._input_node(context, action)
            if node == TOUCH_NODE:
                # 触摸坐标优先取道具表里的本步覆盖 / 角色默认 touch_actions。
                point = step.get("touch") or profile.get("touch_actions", {}).get(action) \
                    or MUMU_TOUCH_ACTIONS.get(action)
                if not point:
                    print(f"CharacterCombat: 未知动作 {action} 没有触摸坐标", flush=True)
                    continue
                result = context.run_action(node, pipeline_override={
                    node: {"action": {"type": "Click", "param": {
                        "target": [*point, 1, 1]
                    }}}
                })
            else:
                result = context.run_action(node)
            if not result or not result.success:
                return False
            print(f"CharacterCombat: {role}/{variant} {action}", flush=True)
            if action == "support_2":
                self.support_at[key] = time.monotonic()
            elif action == "ultimate":
                self.ultimate_at[key] = time.monotonic()
            elif action == "star_ring":
                self.star_ring_at[key] = time.monotonic()
            elif action == "dodge":
                self.dodge_at[key] = time.monotonic()
            elif action == "target_lock":
                self.target_lock_at[key] = time.monotonic()
            deadline = time.monotonic() + interval_ms / 1000
            while time.monotonic() < deadline:
                if context.tasker.stopping:
                    return False
                time.sleep(0.02)
        self.hold_release = False  # 动作跑完、战斗仍在：保持按住
        return True

    def _next_cycle(self, context, key, profile):
        """按 profile 生成一轮待执行动作。

        默认直接展开 cycle；若 profile 提供 steps（对象列表：
        {"action": ..., "repeat": n, "interval_ms": n, "hold_ms": n, "wait_ms": n}），
        则通过 step_index 逐项推进，每轮只取一项并展开 repeat 次，用于需要
        精确控制按住时间/间隔的连招（如符华的普攻→分支→武器技循环）。
        """
        cycle = list(profile.get("cycle", []))
        steps = profile.get("steps")
        if not steps:
            self.step_index.pop(key, None)
            return cycle
        index = self.step_index.get(key, 0) % len(steps)
        step = steps[index]
        action = step.get("action")
        if not action:
            return cycle
        if step.get("once"):
            # 只执行一次（或每 every_s 秒重试一次）的步骤：如开局武器技。
            # every_s 存在时，若距上次执行已超过该秒数则重试，
            # 防止开局按键被入场动画吞掉后整层都不再按武器。
            marker = f"step:{index}:{action}"
            every = step.get("every_s")
            if every:
                last = self.conditional_at.get((key, marker), None)
                if last is not None and time.monotonic() - last < float(every):
                    self.step_index[key] = index + 1
                    return self._next_cycle(context, key, profile)
                self.conditional_at[(key, marker)] = time.monotonic()
            else:
                if self._once_done(key, marker):
                    self.step_index[key] = index + 1
                    return self._next_cycle(context, key, profile)
                self.once_keys[(key, marker)] = True
        self.step_index[key] = index + 1
        repeat = max(1, int(step.get("repeat", 1)))
        item = dict(step) if any(
            k in step for k in ("interval_ms", "hold_ms", "touch")
        ) else action
        return [item] * repeat

    def _once_done(self, key, name):
        return bool(self.once_keys.get((key, name)))

    def _condition_met(self, context, condition):
        """按配置判断条件：ocr 命中文本 / 节点命中 / 能量阈值。

        条件均为可选：condition={"node": "节点名"} 直接跑识别；
        condition={"expected": "正则", "roi": [...]} 用 OCR 判断；
        condition={"energy": {"node": ..., "min": 1.0}} 判断能量比。
        无法判断时返回 False，避免误放关键技能。
        """
        if not isinstance(condition, dict) or not condition:
            return False
        try:
            if condition.get("node"):
                result = context.run_recognition(condition["node"], self._frame(context))
                return bool(result and result.hit)
            if condition.get("template"):
                # 模板匹配条件（如「可开大」图标）：roi 缺省全屏，threshold 缺省 0.7。
                templates = condition["template"]
                if isinstance(templates, str):
                    templates = [templates]
                result = context.run_recognition(
                    "乐土自动-OCR", self._frame(context),
                    pipeline_override={"乐土自动-OCR": {"recognition": {
                        "type": "TemplateMatch", "param": {
                            "roi": list(condition.get("roi", [0, 0, 1280, 720])),
                            "template": list(templates),
                            "threshold": float(condition.get("threshold", 0.7)),
                            "green_mask": bool(condition.get("green_mask", False)),
                        }}}},
                )
                return bool(result and result.hit)
            if condition.get("expected"):
                result = context.run_recognition(
                    "乐土自动-OCR", self._frame(context),
                    pipeline_override={"乐土自动-OCR": {"recognition": {
                        "type": "OCR", "param": {
                            "roi": list(condition.get("roi", [0, 0, 1280, 720])),
                            "expected": [condition["expected"]],
                        }}}},
                )
                return bool(result and result.hit)
            energy = condition.get("energy")
            if isinstance(energy, dict) and energy.get("node"):
                result = context.run_recognition(energy["node"], self._frame(context))
                if result and result.hit and getattr(result, "best_result", None):
                    text = getattr(result.best_result, "text", "")
                    values = re.findall(r"(\d+)\s*/\s*(\d+)", text)
                    if values:
                        current, maximum = map(int, values[-1])
                        return maximum > 0 and current / maximum >= float(energy.get("min", 1.0))
                    number = re.findall(r"\d+", text)
                    if number:
                        # 单数字节点（如 技能_必杀能量 的 OCR 值）按阈值判断。
                        return int(number[-1]) >= int(energy.get("single_value", 0))
        except Exception as exc:
            print(f"CharacterCombat: 条件检查失败 {condition}: {exc}", flush=True)
        return False

    def _frame(self, context):
        return context.tasker.controller.post_screencap().wait().get()

    def _input_node(self, context, action):
        """返回该动作要执行的节点名：桌面端用键码节点，缺失时回退触摸点击。"""
        cached = self.input_nodes.get(action)
        if cached:
            return cached
        candidate = f"角色战斗-按键-{action}"
        try:
            name = candidate if context.get_node_data(candidate) else TOUCH_NODE
        except Exception:
            name = TOUCH_NODE
        self.input_nodes[action] = name
        return name

    def _touch_based(self, context, node):
        """桌面端按键节点没有接触点概念；只有触摸型节点才需要指定 contact。"""
        try:
            data = context.get_node_data(node) or {}
        except Exception:
            return True
        action = data.get("action") if isinstance(data, dict) else None
        action_type = action.get("type") if isinstance(action, dict) else action
        return action_type in (None, "TouchDown", "TouchUp")

    def _press_attack(self, context):
        """按下普攻并保持；触摸型节点用独立 contact，避免被点按的 touch_up 抬起。"""
        override = None
        if self._touch_based(context, "按下攻击_action"):
            override = {"按下攻击_action": {"action": {"param": {"contact": HOLD_CONTACT}}}}
        result = context.run_action("按下攻击_action", pipeline_override=override)
        return bool(result and result.success)

    def _release_attack(self, context):
        try:
            override = None
            if self._touch_based(context, "松开攻击_action"):
                override = {"松开攻击_action": {"action": {"param": {"contact": HOLD_CONTACT}}}}
            context.run_action("松开攻击_action", pipeline_override=override)
        except Exception as exc:
            print(f"CharacterCombat release stopped: {type(exc).__name__}: {exc}", flush=True)

    def _move_short(self, context, key, profile):
        """相对当前视角短走；不代表已锁定敌人。"""
        controller = context.tasker.controller
        vectors = profile.get("movement_vectors") or ((0, -62), (38, -50), (-38, -50), (0, -62))
        index = self.movement_index.get(key, 0)
        dx, dy = vectors[index % len(vectors)]
        self.movement_index[key] = index + 1
        if MoveInput.walk(context, dx, float(profile.get("movement_hold_ms", 260)) / 1000.0, dy):
            return True                                     # 桌面端没有摇杆，改用 WASD
        held = DesktopInput.hold(context)  # 桌面端要先按住 Alt 才能拖视角，安卓端恒为 False
        try:
            if not controller.post_touch_down(153, 571).wait().succeeded:
                return False
            if not controller.post_touch_move(153 + int(dx), 571 + int(dy)).wait().succeeded:
                controller.post_touch_up().wait()
                return False
            time.sleep(float(profile.get("movement_hold_ms", 260)) / 1000.0)
            return controller.post_touch_up().wait().succeeded
        except Exception as exc:
            print(f"CharacterCombat movement stopped: {type(exc).__name__}: {exc}", flush=True)
            try:
                controller.post_touch_up().wait()
            except Exception:
                pass
            return False
        finally:
            DesktopInput.release(context, held)

    def _hold_attack(self, context, profile, hold_ms=None):
        """长按攻击：桌面端用长按节点，安卓端用触摸按下-抬起。"""
        node = self._input_node(context, "branch")
        duration = int(hold_ms or profile.get("branch_hold_ms", 520))
        if node != TOUCH_NODE:
            override = None
            if hold_ms is not None:
                override = {node: {"action": {"param": {"duration": duration}}}}
            result = context.run_action(node, pipeline_override=override)
            return bool(result and result.success)
        controller = context.tasker.controller
        x, y = MUMU_TOUCH_ACTIONS["attack"]
        try:
            if not controller.post_touch_down(x, y).wait().succeeded:
                return False
            time.sleep(duration / 1000.0)
            return controller.post_touch_up().wait().succeeded
        except Exception as exc:
            print(f"CharacterCombat branch stopped: {type(exc).__name__}: {exc}", flush=True)
            try:
                controller.post_touch_up().wait()
            except Exception:
                pass
            return False
