"""返检委托（返检单）服务：型号不符/更正在途时由核验员发出，关联航标与采样。"""
from __future__ import annotations

from typing import Any

from app.services.base import BaseModuleService
from app.services.intake_flow import create_recheck_order
from app.store import store


class RecheckService(BaseModuleService):
    MODULE = "recheck"
    ENTITY = "返检单"
    OPERATION_TERM = "发出返检委托"
    ACTION_HOLD = None
    LIST_FIELDS = [
        "委托编号", "委托单号", "单据类型", "航标编号", "关联采样", "采样编号",
        "收入册号", "灯检记录id", "原读数", "原灯型", "办理灯型", "档案型号",
        "委托依据", "委托状态", "经办人", "登记编号", "负责人", "创建时间",
        "发出时间", "附注",
    ]
    REQUIRED_FIELDS = ["航标编号"]
    STATUS_ORDER = ["待发出", "已发出", "办理中", "已确认", "已撤回"]
    ACTION_RULES = {
        "发出委托": "已发出",
        "开始返检": "办理中",
        "完成返检": "已确认",
        "撤回委托": "已撤回",
    }
    NEGATIVE_ACTIONS = ["撤回委托"]

    def list_entries(
        self,
        *,
        filters: dict[str, str] | None = None,
        keyword: str | None = None,
        status: str | None = None,
        page: int = 1,
        size: int = 20,
    ) -> tuple[list[dict[str, Any]], int]:
        rows = list(store.rows(self.MODULE))
        for field, expected in (filters or {}).items():
            if field in self.LIST_FIELDS:
                rows = [
                    row for row in rows
                    if expected.casefold() in str(row.get(field, "")).casefold()
                ]
        if keyword:
            kw = keyword.casefold()
            rows = [
                row for row in rows
                if any(kw in str(row.get(field, "")).casefold() for field in self.LIST_FIELDS)
            ]
        if status:
            rows = [row for row in rows if row.get("status") == status]
        total = len(rows)
        start = (page - 1) * size
        return rows[start:start + size], total

    def create_order(self, values: dict[str, Any], operator: str = "核验员") -> dict[str, Any]:
        return create_recheck_order(values=values, operator=operator)
