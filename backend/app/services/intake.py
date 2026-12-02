"""航标灯检验收入册：表格导入灯检后的结果台账，供航标登记逐行办理合格/返检。"""
from __future__ import annotations

from typing import Any

from app.services.base import BaseModuleService
from app.services.intake_flow import process_intake_book
from app.store import store


class IntakeBookService(BaseModuleService):
    MODULE = "light_book"
    ENTITY = "航标灯检验收入册"
    OPERATION_TERM = "办理收入册"
    ACTION_HOLD = None
    LIST_FIELDS = [
        "收入册号", "批次号", "航标编号", "采样编号", "检测日期", "原读数", "光强读数",
        "源文件型号", "原灯型", "航标所用型号", "航标当前型号", "型号核验结果",
        "办理结论", "灯检记录id", "返检单号", "源文件", "导入时间", "办理时间",
        "经办人", "办理人", "附注",
    ]
    REQUIRED_FIELDS: list[str] = []
    STATUS_ORDER = ["待办理", "已办理"]
    ACTION_RULES = {"办理收入册": "已办理"}
    NEGATIVE_ACTIONS: list[str] = []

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

    def run_action(self, entry_id: int, action: str) -> tuple[dict[str, Any] | None, str]:
        # 行内「办理收入册」必须跨模块回写灯检待办，交给工作流在独立事务中完成，
        # 避免与基类单模块事务形成嵌套写锁。
        if action == "办理收入册":
            result = process_intake_book(book_id=entry_id, operator="航标登记")
            entry = store.find(self.MODULE, entry_id)
            if not result.get("ok"):
                return None, result.get("message", "收入册办理失败")
            return entry, result["message"]
        return super().run_action(entry_id, action)
