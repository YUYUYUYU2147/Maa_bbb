"""桌面端输入修饰：鼠标拖动前按住 Alt。

安卓端只有触摸，没有修饰键。桌面端（键鼠/纯键盘）必须先把 Alt 按住，
鼠标拖拽才会变成拖动视角——见 真寻路处理逻辑.json:23 的「键鼠按住ALT后滑动视角」。

这两个节点只定义在 resource_win32 系列资源包里，安卓端 context.get_node_data
探测不到 → 整段跳过，行为与原来完全一致。

注意顺序：必须先松开摇杆/结束滑动，再松开 Alt。反过来会让鼠标停在拖动状态，
所以调用方用 try/finally 显式配对，这里不做上下文管理器。
"""

HOLD_NODE = "桌面-按住Alt"
RELEASE_NODE = "桌面-松开Alt"


def _node(context, name):
    try:
        return context.get_node_data(name)
    except Exception:
        return None


def _keyed(node):
    """节点是否真的会发按键：纯键盘包把这两个节点覆盖成 DoNothing，
    get_node_data 仍能查到节点，只看存在性会把「不需要 Alt」误判成「可按住 Alt」。"""
    if not node:
        return False
    action = node.get("action") if isinstance(node, dict) else None
    action_type = action.get("type") if isinstance(action, dict) else action
    return action_type not in (None, "DoNothing")


def available(context):
    """只有桌面端资源包的键鼠节点才需要 Alt；安卓端与纯键盘包返回 False。"""
    return _keyed(_node(context, HOLD_NODE)) and _keyed(_node(context, RELEASE_NODE))


def hold(context):
    """按住 Alt，返回是否真的按下了（安卓端恒为 False）。"""
    if not available(context):
        return False
    try:
        result = context.run_action(HOLD_NODE)
    except Exception as exc:
        print(f"DesktopInput: 按住 Alt 失败：{exc}", flush=True)
        return False
    return bool(result and getattr(result, "success", True))


def release(context, held):
    """松开 Alt；held 为假时什么都不做。"""
    if not held:
        return
    try:
        context.run_action(RELEASE_NODE)
    except Exception as exc:
        print(f"DesktopInput: 松开 Alt 失败：{exc}", flush=True)
