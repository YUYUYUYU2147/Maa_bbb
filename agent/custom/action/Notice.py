"""
完成后通知
作者:overflow65537
"""

from maa.context import Context
from maa.custom_action import CustomAction
from maa.define import OCRResult
import json


class Notice(CustomAction):
    def _read_crystal(self, context: Context) -> str:
        """读取当前画面水晶数；读不到返回空字符串（而非 0，避免把失败当 0 收益）。"""
        image = context.tasker.controller.post_screencap().wait().get()
        if image is None:
            return ""
        reco = context.run_recognition("识别水晶", image)
        if reco and reco.hit and isinstance(reco.best_result, OCRResult):
            text = (reco.best_result.text or "").strip()
            # OCR 偶尔把水晶读成带逗号/空格的串，只取连续数字。
            import re as _re

            m = _re.search(r"\d+", text)
            return m.group(0) if m else ""
        return ""

    def run(
        self, context: Context, argv: CustomAction.RunArg
    ) -> CustomAction.RunResult:
        param: dict = json.loads(argv.custom_action_param)
        action = param.get("action")
        if action == "set_crystal":
            crystal = self._read_crystal(context)
            if not crystal:
                # 读不到就保留旧值，不能把 0 写进去污染后续收益计算。
                return CustomAction.RunResult(success=True)
            context.tasker.resource.override_pipeline(
                {"资源变量": {"focus": {"start_crystal": crystal}}}
            )
        elif action == "show_crystal":
            end_crystal = self._read_crystal(context)

            resource = context.get_node_object("资源变量")
            if resource is None:
                return CustomAction.RunResult(success=True)
            start_crystal = resource.focus.get("start_crystal", "") or ""

            if not end_crystal:
                self.custom_notify(context, "结束水晶读取失败，无法计算收益")
                return CustomAction.RunResult(success=True)

            # 收益
            if not start_crystal or not start_crystal.isdigit():
                self.custom_notify(
                    context, f"未记录初始水晶，无法计算收益（结束水晶: {end_crystal}）"
                )
                return CustomAction.RunResult(success=True)

            profit = int(end_crystal) - int(start_crystal)
            self.custom_notify(
                context,
                f"初始水晶: {start_crystal}, 结束水晶: {end_crystal}, 收益: {profit}",
            )
        return CustomAction.RunResult(success=True)

    def custom_notify(self, context: Context, msg: str):
        """自定义通知"""
        context.override_pipeline(
            {"custom通知": {"focus": {"Node.Recognition.Succeeded": msg}}}
        )
        context.run_task("custom通知")
