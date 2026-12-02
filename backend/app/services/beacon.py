"""航标登记领域服务：航标档案持有灯具型号，型号更正留痕并驱动灯检核验。"""
from __future__ import annotations

from typing import Any

from app.services.base import BaseModuleService
from app.services.intake_flow import correct_beacon_model


class BeaconService(BaseModuleService):
    MODULE = "beacon"
    ENTITY = "航标"
    OPERATION_TERM = "核验航标"
    ACTION_HOLD = None
    LIST_FIELDS = [
        "航标编号", "航标类型", "灯器型号", "安装位置", "所属航道",
        "登记编号", "负责人", "型号备注", "附注",
    ]
    REQUIRED_FIELDS = ["航标编号", "航标类型", "安装位置"]
    STATUS_ORDER = ["草稿", "待确认", "已确认", "已撤回"]
    ACTION_RULES = {"核验航标": "已确认", "提交确认": "待确认", "撤回记录": "已撤回"}
    NEGATIVE_ACTIONS = ["撤回记录"]

    def correct_model(
        self,
        entry_id: int,
        to_model: str,
        from_model: str | None = None,
        reason: str = "",
        operator: str = "航标档案",
    ) -> tuple[dict[str, Any] | None, str]:
        """航标档案型号更正（A → B），更正轨迹写入该航标行的「型号更正记录」。"""
        return correct_beacon_model(
            entry_id,
            to_model=to_model,
            from_model=from_model,
            reason=reason,
            operator=operator,
        )
