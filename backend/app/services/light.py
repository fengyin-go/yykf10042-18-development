"""灯光检测领域服务：逐条登记之外，提供按航标表格批量导入现场灯检的入口。

导入、收入册办理、型号核验与返检联动的领域流程在 ``app.services.intake_flow``，
本类保留模块注册所需的字段/状态/动作配置，并在验收动作上施加型号一致性闸门。
"""
from __future__ import annotations

from datetime import datetime
from typing import Any

from app.services.base import BaseModuleService
from app.services.intake_flow import (
    acceptance_guard,
    import_field_rows,
    list_book,
    process_intake_book,
)
from app.store import store


class LightService(BaseModuleService):
    MODULE = "light"
    ENTITY = "灯光检测"
    OPERATION_TERM = "确认检测"
    ACTION_HOLD = None
    LIST_FIELDS = [
        "航标编号", "采样编号", "检测日期", "光强读数", "原读数", "闪烁频率",
        "源文件型号", "原灯型", "灯器型号", "航标型号", "航标当前型号",
        "型号核验", "检验结论", "收入册号", "返检单号", "批次号", "来源",
        "登记编号", "负责人", "经办人", "附注",
    ]
    REQUIRED_FIELDS = ["检测日期", "光强读数", "闪烁频率"]
    STATUS_ORDER = ["草稿", "待确认", "返检", "已确认", "已撤回"]
    ACTION_RULES = {
        "确认检测": "已确认",
        "收录验收": "已确认",
        "提交确认": "待确认",
        "撤回记录": "已撤回",
    }
    NEGATIVE_ACTIONS = ["撤回记录"]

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

    def _run_action(self, entry_id: int, action: str) -> tuple[dict[str, Any] | None, str]:
        entry = store.find(self.MODULE, entry_id)
        if entry is None:
            return None, f"{self.ENTITY} {entry_id} 不存在或已归档"
        target = self.ACTION_RULES.get(action)
        if target is None:
            return None, f"动作「{action}」不属于{self.MODULE}可执行范围"

        # 收录/验收前按航标当前档案核验灯具型号：A 行遇到档案更正为 B 时必须拦截。
        if action in ("确认检测", "收录验收"):
            allowed, reason = acceptance_guard(entry)
            if not allowed:
                return None, reason

        entry["status"] = target
        entry["pending"] = target not in ("已确认", self.STATUS_ORDER[-1])
        entry["abnormal"] = action in self.NEGATIVE_ACTIONS
        if action in ("确认检测", "收录验收"):
            entry["检验结论"] = "合格"
            entry["验收时间"] = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        return entry, f"{self.ENTITY}已{action}"

    # ---- 表格导入 / 收入册工作流（路由层只做分派） ----

    def import_rows(self, **kwargs: Any) -> dict[str, Any]:
        return import_field_rows(**kwargs)

    def intake_book(self, **kwargs: Any) -> list[dict[str, Any]]:
        return list_book(**kwargs)

    def process_book(self, **kwargs: Any) -> dict[str, Any]:
        return process_intake_book(**kwargs)
