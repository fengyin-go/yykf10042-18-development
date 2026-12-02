"""现场灯检表格导入与航标灯检验收入册领域流程。

业务链路：

1. 按航标在表格中批量导入现场灯检读数（``POST /api/light/import``）。
2. 每行保留文件原读数与原灯型，并注明导入时航标档案所用型号，形成
   「航标灯检验收入册」（模块 ``light_book``）交给航标登记办理。
3. 重复导入同一次采样（同一幂等键）只保留一项有效验收，不重复登记。
4. 航标登记按当前可用的航标资料逐行核验灯具型号：
   一致 → 合格；不符 → 返检；型号不明 → 待核（原文件读数仍可复核）。
   实际结论回写到灯光检测待办（``light`` 记录）。
5. 型号更正与返检委托可同时送出；返检单（模块 ``recheck``）关联航标与采样，
   旧 A 型行在档案更正为 B 后不能再验收 B 型灯具（见 ``acceptance_guard``）。
"""
from __future__ import annotations

import csv
import io
import json
import re
import uuid
from datetime import datetime
from typing import Any

from app.store import store

LIGHT_MODULE = "light"
BOOK_MODULE = "light_book"
RECHECK_MODULE = "recheck"
BEACON_MODULE = "beacon"

# 表格列名别名：现场表格可能使用不同表头，统一归一到领域字段。
BEACON_CODE_FIELDS = [
    "航标编号", "航标号", "航标代码", "航标", "beacon_no", "beacon_id", "beacon",
]
SAMPLE_FIELDS = [
    "采样编号", "采样号", "读数编号", "记录编号", "检测编号", "灯检编号",
    "样品编号", "灯检号", "sample_no", "sample_id", "record_no",
]
READING_FIELDS = [
    "光强读数", "光强值", "光强", "读数", "光强lx", "光强（lx）", "光强(lx)",
    "intensity", "reading", "lux",
]
MODEL_FIELDS = [
    "灯器型号", "灯具型号", "灯型", "预审灯型", "型号", "灯型号",
    "lamp_model", "model",
]
DATE_FIELDS = ["检测日期", "检测时间", "日期", "date", "test_date"]
FREQ_FIELDS = ["闪烁频率", "频率", "flash_frequency", "frequency"]
REMARK_FIELDS = ["附注", "备注", "说明", "remark", "note"]

MODEL_MATCH = "一致"
MODEL_MISMATCH = "不符"
MODEL_UNKNOWN = "型号不明"

CONCLUSION_BY_RESULT = {
    MODEL_MATCH: "合格",
    MODEL_MISMATCH: "返检",
    MODEL_UNKNOWN: "待核",
}


def now_text() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def now_iso() -> str:
    return datetime.now().isoformat(timespec="seconds")


def _norm_key(value: Any) -> str:
    text = str(value or "").strip().casefold()
    for ch in (" ", "\t", "\n", "_", "-", "（", "）", "(", ")", "【", "】", "[", "]", "　"):
        text = text.replace(ch, "")
    return text


def pick_field(row: dict[str, Any], aliases: list[str]) -> Any:
    """按别名优先级从一行表格/字典中取第一个非空值。"""
    if not isinstance(row, dict):
        return None
    for alias in aliases:
        if alias in row and str(row[alias] or "").strip() != "":
            return row[alias]
    normalized = {_norm_key(k): v for k, v in row.items()}
    for alias in aliases:
        key = _norm_key(alias)
        if key in normalized and str(normalized[key] or "").strip() != "":
            return normalized[key]
    for alias in aliases:
        key = _norm_key(alias)
        for header, value in normalized.items():
            if not header or str(value or "").strip() == "":
                continue
            if key and (key in header or header in key):
                return value
    return None


def parse_reading(value: Any) -> Any:
    """光强读数归一为数值；无法解析时保留原文本供复核。"""
    if value is None:
        return None
    if isinstance(value, bool):
        return str(value)
    if isinstance(value, (int, float)):
        return value
    text = str(value).strip()
    if not text:
        return None
    match = re.search(r"-?\d+(?:\.\d+)?", text.replace(",", ""))
    if not match:
        return text
    number = float(match.group(0))
    return int(number) if number.is_integer() else number


def parse_table_text(text: str) -> list[dict[str, Any]]:
    """把上传的 CSV/TSV/JSON 表格文本解析为行字典列表。"""
    if text is None:
        return []
    text = text.lstrip("﻿").strip()
    if not text:
        return []
    if text[0] in "[{":
        data = json.loads(text)
        return extract_rows(data)
    first_line = text.splitlines()[0] if text.splitlines() else ""
    delimiter = "\t" if "\t" in first_line and "," not in first_line else ","
    reader = csv.DictReader(io.StringIO(text), delimiter=delimiter)
    rows: list[dict[str, Any]] = []
    for raw in reader:
        row = {
            (str(k).strip() if k is not None else f"列{idx}"): v
            for idx, (k, v) in enumerate(raw.items())
        }
        rows.append(row)
    return rows


def extract_rows(data: Any) -> list[dict[str, Any]]:
    """从 JSON 请求体中取出表格行，兼容多种包裹结构。"""
    if isinstance(data, list):
        return [row for row in data if isinstance(row, dict)]
    if isinstance(data, dict):
        for key in ("rows", "records", "items", "data", "list", "light_rows", "import_rows"):
            if isinstance(data.get(key), list):
                return [row for row in data[key] if isinstance(row, dict)]
        for key in ("content", "csv", "text", "table", "file_content"):
            if isinstance(data.get(key), str) and data[key].strip():
                return parse_table_text(data[key])
        # 兜底：在任意值里找第一个“字典列表”，且列表行带表格列特征。
        for value in data.values():
            if isinstance(value, list) and value and all(isinstance(row, dict) for row in value):
                sample = value[0]
                if any(pick_field(sample, aliases) is not None
                       for aliases in (BEACON_CODE_FIELDS, SAMPLE_FIELDS, READING_FIELDS)):
                    return value
        if any(k in data for k in BEACON_CODE_FIELDS + SAMPLE_FIELDS + READING_FIELDS):
            return [data]
    return []


def find_beacon(code: Any, beacons: list[dict[str, Any]] | None = None) -> dict[str, Any] | None:
    """按航标编号（或登记编号）精确、再模糊匹配航标档案。"""
    if code is None or str(code).strip() == "":
        return None
    wanted = str(code).strip().casefold()
    rows = beacons if beacons is not None else store.rows(BEACON_MODULE)
    for beacon in rows:
        for field in ("航标编号", "登记编号"):
            if str(beacon.get(field, "") or "").strip().casefold() == wanted:
                return beacon
    for beacon in rows:
        for field in ("航标编号", "登记编号"):
            value = str(beacon.get(field, "") or "").strip().casefold()
            if value and (wanted in value or value in wanted):
                return beacon
    return None


def beacon_model(beacon: dict[str, Any] | None) -> str:
    if not beacon:
        return ""
    value = pick_field(beacon, MODEL_FIELDS)
    return str(value).strip() if value is not None else ""


def evaluate_model(original_model: Any, current_model: Any) -> tuple[str, str]:
    """返回（核验结果, 办理结论建议）。"""
    original = str(original_model or "").strip()
    current = str(current_model or "").strip()
    if not original or not current:
        return MODEL_UNKNOWN, CONCLUSION_BY_RESULT[MODEL_UNKNOWN]
    if original.casefold() == current.casefold():
        return MODEL_MATCH, CONCLUSION_BY_RESULT[MODEL_MATCH]
    return MODEL_MISMATCH, CONCLUSION_BY_RESULT[MODEL_MISMATCH]


def _sample_key(beacon_code: str, sample_no: str) -> str:
    if sample_no:
        return f"sample|{beacon_code.casefold()}|{sample_no.strip().casefold()}" if beacon_code else f"sample|{sample_no.strip().casefold()}"
    return ""


def _find_existing_light(lights: list[dict[str, Any]], key: str, sample_no: str, beacon_code: str) -> dict[str, Any] | None:
    if key:
        for row in lights:
            if row.get("幂等键") == key:
                return row
    if sample_no:
        for row in lights:
            if str(row.get("采样编号", "") or "").strip().casefold() == sample_no.strip().casefold():
                if not beacon_code or str(row.get("航标编号", "") or "").strip().casefold() == beacon_code.strip().casefold():
                    return row
    return None


def _find_existing_book(books: list[dict[str, Any]], key: str, sample_no: str) -> dict[str, Any] | None:
    if key:
        for row in books:
            if row.get("幂等键") == key:
                return row
    if sample_no:
        for row in books:
            if str(row.get("采样编号", "") or "").strip().casefold() == sample_no.strip().casefold():
                return row
    return None


def import_field_rows(
    *,
    rows: list[dict[str, Any]],
    source_file: str = "",
    batch_id: str | None = None,
    book_no: str | None = None,
    operator: str = "核验员",
) -> dict[str, Any]:
    """批量导入现场灯检表格，生成灯检待办与航标灯检验收入册。

    同一采样重复导入只返回既有有效记录（``duplicate=True``），不新增验收项。
    """
    if not isinstance(rows, list):
        raise ValueError("导入行必须是表格行字典列表")
    moment = datetime.now()
    batch_id = batch_id or f"IMP-{moment.strftime('%Y%m%d%H%M%S')}-{uuid.uuid4().hex[:6]}"
    source_file = source_file or "现场灯检表"
    imported_at = now_iso()

    with store.edit_modules([BEACON_MODULE, LIGHT_MODULE, BOOK_MODULE]) as (_, state):
        beacons = state[BEACON_MODULE]
        lights = state[LIGHT_MODULE]
        books = state[BOOK_MODULE]

        if not book_no:
            day_prefix = f"SR-{moment.strftime('%Y%m%d')}-"
            seq = sum(1 for book in books if str(book.get("收入册号", "")).startswith(day_prefix)) + 1
            book_no = f"{day_prefix}{seq:03d}"

        light_seq = max((int(row.get("id", 0)) for row in lights), default=0)
        book_seq = max((int(row.get("id", 0)) for row in books), default=0)
        seen_keys: set[str] = set()
        items: list[dict[str, Any]] = []
        created = duplicated = failed = 0

        for raw in rows:
            beacon_code = str(pick_field(raw, BEACON_CODE_FIELDS) or "").strip()
            sample_no = str(pick_field(raw, SAMPLE_FIELDS) or "").strip()
            reading = parse_reading(pick_field(raw, READING_FIELDS))
            source_model = str(pick_field(raw, MODEL_FIELDS) or "").strip()
            test_date = str(pick_field(raw, DATE_FIELDS) or moment.date().isoformat()).strip()
            frequency = str(pick_field(raw, FREQ_FIELDS) or "").strip()
            remark = str(pick_field(raw, REMARK_FIELDS) or "").strip()

            item_base = {
                "采样编号": sample_no or None,
                "航标编号": beacon_code or None,
                "原读数": reading,
                "光强读数": reading,
                "源文件型号": source_model or None,
                "源文件": source_file,
                "批次号": batch_id,
            }

            if not beacon_code or reading is None or str(reading) == "":
                failed += 1
                items.append({
                    **item_base,
                    "ok": False,
                    "duplicate": False,
                    "created": False,
                    "航标所用型号": None,
                    "型号核验": "无法导入",
                    "结论建议": "退回补全",
                    "message": "缺少航标编号或光强读数，未登记；原表行已保留在导入结果中可供复核",
                })
                continue

            beacon = find_beacon(beacon_code, beacons)
            archive_model = beacon_model(beacon)
            key = _sample_key(beacon_code, sample_no) or f"row|{beacon_code.casefold()}|{test_date}|{str(reading).casefold()}"

            existing_light = _find_existing_light(lights, key, sample_no, beacon_code)
            if existing_light is not None or key in seen_keys:
                target_light = existing_light or next(
                    (row for row in lights if row.get("幂等键") == key), None
                )
                existing_book = _find_existing_book(books, key, sample_no)
                duplicated += 1
                seen_keys.add(key)
                preserved_model = str(
                    (target_light or {}).get("原灯型")
                    or (target_light or {}).get("源文件型号")
                    or (target_light or {}).get("航标型号")
                    or source_model
                    or archive_model
                    or ""
                ).strip()
                result_label, suggestion = evaluate_model(preserved_model, archive_model)
                items.append({
                    **item_base,
                    "ok": True,
                    "duplicate": True,
                    "created": False,
                    "light_id": (target_light or {}).get("id"),
                    "book_id": (existing_book or {}).get("id"),
                    "原灯型": preserved_model or None,
                    "航标所用型号": (target_light or {}).get("航标型号") or archive_model or None,
                    "航标当前型号": archive_model or None,
                    "型号核验": result_label,
                    "结论建议": suggestion,
                    "收入册号": (existing_book or {}).get("收入册号") or book_no,
                    "message": f"同一次采样「{sample_no or key}」已导入，保留原有一项有效验收，未重复登记",
                })
                continue

            seen_keys.add(key)
            light_seq += 1
            book_seq += 1
            # 行内登记型号优先取表格预审灯型；缺省时以导入时航标档案型号作为该行依据并永久快照。
            original_model = source_model or archive_model
            result_label, suggestion = evaluate_model(original_model, archive_model)

            light_entry: dict[str, Any] = {
                "id": light_seq,
                "status": "待确认",
                "pending": True,
                "abnormal": False,
                "来源": "表格导入",
                "批次号": batch_id,
                "收入册号": book_no,
                "收入册行id": book_seq,
                "源文件": source_file,
                "导入时间": imported_at,
                "航标编号": beacon_code,
                "采样编号": sample_no or f"LIGH-ROW-{light_seq}",
                "检测日期": test_date,
                "光强读数": reading,
                "原读数": reading,
                "闪烁频率": frequency,
                "源文件型号": source_model,
                "原灯型": original_model,
                "灯器型号": original_model,
                "航标型号": archive_model,
                "航标当前型号": archive_model,
                "型号核验": result_label,
                "检验结论": "待办理",
                "委托单号": "",
                "登记编号": sample_no or f"LIGH-{light_seq:04d}",
                "负责人": operator,
                "经办人": operator,
                "附注": remark or f"表格导入：{source_file}",
                "幂等键": key,
            }
            book_entry: dict[str, Any] = {
                "id": book_seq,
                "status": "待办理",
                "pending": True,
                "abnormal": False,
                "收入册号": book_no,
                "批次号": batch_id,
                "源文件": source_file,
                "导入时间": imported_at,
                "经办人": operator,
                "航标编号": beacon_code,
                "采样编号": light_entry["采样编号"],
                "检测日期": test_date,
                "原读数": reading,
                "光强读数": reading,
                "闪烁频率": frequency,
                "源文件型号": source_model,
                "原灯型": original_model,
                "航标所用型号": archive_model,
                "航标当前型号": archive_model,
                "型号核验结果": result_label,
                "办理结论": "待办理",
                "灯检记录id": light_seq,
                "返检单号": "",
                "幂等键": key,
                "附注": remark,
            }
            lights.append(light_entry)
            books.append(book_entry)
            created += 1
            items.append({
                **item_base,
                "ok": True,
                "duplicate": False,
                "created": True,
                "light_id": light_seq,
                "book_id": book_seq,
                "原灯型": original_model or None,
                "航标所用型号": archive_model or None,
                "航标当前型号": archive_model or None,
                "型号核验": result_label,
                "结论建议": suggestion,
                "收入册号": book_no,
                "message": f"已登记 {beacon_code} / {light_entry['采样编号']} 读数 {reading}，航标所用型号 {archive_model or '不明'}",
            })

    # 全部为重复采样时不新建收入册，回传既有行所属的册号，避免冒出空册号。
    effective_book_no = book_no
    if created == 0:
        effective_book_no = next(
            (item.get("收入册号") for item in items if item.get("收入册号")), book_no
        )

    summary = {
        "收入册号": effective_book_no,
        "批次号": batch_id,
        "源文件": source_file,
        "收到行数": len(rows),
        "新增有效验收": created,
        "重复跳过": duplicated,
        "无法导入": failed,
        "初步结论汇总": {
            "合格": sum(1 for i in items if i.get("结论建议") == "合格"),
            "返检": sum(1 for i in items if i.get("结论建议") == "返检"),
            "待核": sum(1 for i in items if i.get("结论建议") == "待核"),
        },
    }
    message = (
        f"导入完成：共 {len(rows)} 行，新增有效验收 {created} 项，"
        f"重复采样保留原记录 {duplicated} 项，无法导入 {failed} 行；"
        f"收入册 {effective_book_no} 已交航标登记办理。"
    )
    return {
        "ok": not (failed == len(rows) and len(rows) > 0 and created == 0),
        "message": message,
        "batch_id": batch_id,
        "book_no": effective_book_no,
        "source_file": source_file,
        "total": len(rows),
        "created": created,
        "duplicated": duplicated,
        "failed": failed,
        "items": items,
        "book": summary,
    }


def list_book(
    *,
    batch_id: str | None = None,
    book_no: str | None = None,
    beacon_code: str | None = None,
    sample_no: str | None = None,
) -> list[dict[str, Any]]:
    """读取收入册行，并附带航标当前型号与返检单状态。"""
    rows = list(store.rows(BOOK_MODULE))
    beacons = store.rows(BEACON_MODULE)
    orders = store.rows(RECHECK_MODULE)
    result: list[dict[str, Any]] = []
    for book in rows:
        if batch_id and str(book.get("批次号", "")) != batch_id:
            continue
        if book_no and str(book.get("收入册号", "")) != book_no:
            continue
        if beacon_code and beacon_code.strip().casefold() not in str(book.get("航标编号", "")).casefold():
            continue
        if sample_no and sample_no.strip().casefold() not in str(book.get("采样编号", "")).casefold():
            continue
        beacon = find_beacon(book.get("航标编号"), beacons)
        current_model = beacon_model(beacon)
        order_no = str(book.get("返检单号", "") or "")
        if not order_no:
            order = next(
                (o for o in orders
                 if str(o.get("航标编号", "")).casefold() == str(book.get("航标编号", "")).casefold()
                 and str(o.get("关联采样") or o.get("采样编号") or "").casefold() == str(book.get("采样编号", "")).casefold()
                 and o.get("status") != "已撤回"),
                None,
            )
            if order:
                order_no = str(order.get("委托编号") or order.get("委托单号") or "")
        enriched = dict(book)
        enriched["航标当前型号"] = current_model or book.get("航标当前型号", "")
        enriched["返检单号"] = order_no or book.get("返检单号", "")
        result.append(enriched)
    return result


def process_intake_book(
    *,
    book_id: int | None = None,
    book_no: str | None = None,
    batch_id: str | None = None,
    beacon_code: str | None = None,
    operator: str = "航标登记办理",
) -> dict[str, Any]:
    """航标登记依据收入册办理合格/返检，并把实际结论回写到灯检待办。"""
    with store.edit_modules([BOOK_MODULE, LIGHT_MODULE, BEACON_MODULE]) as (_, state):
        books = state[BOOK_MODULE]
        lights = state[LIGHT_MODULE]
        beacons = state[BEACON_MODULE]

        targets: list[dict[str, Any]] = []
        for book in books:
            if book_id is not None and int(book.get("id", -1)) != int(book_id):
                continue
            if book_no and str(book.get("收入册号", "")) != book_no:
                continue
            if batch_id and str(book.get("批次号", "")) != batch_id:
                continue
            if beacon_code and str(beacon_code).strip().casefold() != str(book.get("航标编号", "")).strip().casefold():
                continue
            targets.append(book)

        processed: list[dict[str, Any]] = []
        for book in targets:
            beacon = find_beacon(book.get("航标编号"), beacons)
            current_model = beacon_model(beacon)
            light = next(
                (row for row in lights if int(row.get("id", -1)) == int(book.get("灯检记录id", -2))),
                None,
            )
            if light is None:
                light = _find_existing_light(
                    lights, str(book.get("幂等键", "")), str(book.get("采样编号", "")),
                    str(book.get("航标编号", "")),
                )
            original_model = (
                (light or {}).get("原灯型")
                or book.get("原灯型")
                or book.get("源文件型号")
                or book.get("航标所用型号")
                or ""
            )
            result_label, conclusion = evaluate_model(original_model, current_model)
            stamp = now_text()

            book["航标当前型号"] = current_model
            book["型号核验结果"] = result_label
            book["办理结论"] = conclusion
            book["status"] = "已办理"
            book["pending"] = False
            book["abnormal"] = conclusion == "返检"
            book["办理时间"] = stamp
            book["办理人"] = operator

            if light is not None:
                light["航标当前型号"] = current_model
                light["型号核验"] = result_label
                light["检验结论"] = conclusion
                light["办理时间"] = stamp
                light["办理人"] = operator
                if conclusion == "合格":
                    light["status"] = "已确认"
                    light["pending"] = False
                    light["abnormal"] = False
                elif conclusion == "返检":
                    light["status"] = "返检"
                    light["pending"] = True
                    light["abnormal"] = True
                else:
                    light["status"] = "待确认"
                    light["pending"] = True
                    light["abnormal"] = False

            processed.append({
                "book_id": book.get("id"),
                "light_id": (light or {}).get("id"),
                "收入册号": book.get("收入册号"),
                "航标编号": book.get("航标编号"),
                "采样编号": book.get("采样编号"),
                "原读数": book.get("原读数"),
                "原灯型": str(original_model or ""),
                "航标当前型号": current_model,
                "型号核验": result_label,
                "办理结论": conclusion,
            })

    if not processed:
        return {"ok": False, "message": "收入册中没有符合条件的待办理行", "processed": 0, "results": []}
    conclusions = {item["办理结论"] for item in processed}
    message = f"航标登记已办理收入册 {len(processed)} 行：" + "、".join(
        f"{item['航标编号']}/{item['采样编号']} → {item['办理结论']}" for item in processed
    )
    return {"ok": True, "message": message, "processed": len(processed),
            "conclusions": sorted(conclusions), "results": processed}


def correct_beacon_model(
    entry_id: int,
    to_model: str,
    from_model: str | None = None,
    reason: str = "",
    operator: str = "航标档案",
) -> tuple[dict[str, Any] | None, str]:
    """航标档案把灯具型号从旧值更正为新值，并在航标行内保留更正轨迹。"""
    to_model = str(to_model or "").strip()
    if not to_model:
        return None, "缺少更正后的新型号（to_model）"
    with store.edit(BEACON_MODULE):
        beacon = store.find(BEACON_MODULE, entry_id)
        if beacon is None:
            return None, f"航标 {entry_id} 不存在或已归档"
        old_model = beacon_model(beacon)
        if from_model and old_model and str(from_model).strip().casefold() != old_model.casefold():
            # 调用方声明的旧型号与档案现值不一致时仍记录，但以档案现值为准。
            pass
        correction = {
            "时间": now_text(),
            "操作人": operator,
            "航标编号": beacon.get("航标编号"),
            "原型号": old_model,
            "申报旧型号": str(from_model or "").strip(),
            "新型号": to_model,
            "原因": reason or "航标档案型号更正",
        }
        history = beacon.setdefault("型号更正记录", [])
        history.append(correction)
        beacon["灯器型号"] = to_model
        beacon["型号备注"] = f"已于 {correction['时间']} 由 {old_model or '未登记'} 更正为 {to_model}"
        beacon["status"] = "待确认"
        beacon["pending"] = True
        return beacon, (
            f"航标 {beacon.get('航标编号')} 的灯具型号已由 {old_model or '未登记'} "
            f"更正为 {to_model}，更正记录在途/归档可查；关联灯检需按可用档案型号重新核验。"
        )


def create_recheck_order(
    *,
    values: dict[str, Any],
    operator: str = "核验员",
) -> dict[str, Any]:
    """发出一张航标返检委托（返检单），关联航标与采样并回链收入册/灯检行。

    委托可按当时有效型号发出，也可在型号确认后接续；这里以航标档案当前型号
    作为「正在办理的灯具型号」，同时永久保留原行型号与原读数供复核。
    """
    beacon_code = str(pick_field(values, BEACON_CODE_FIELDS) or values.get("航标编号") or "").strip()
    sample_no = str(
        pick_field(values, SAMPLE_FIELDS)
        or values.get("关联采样")
        or values.get("采样编号")
        or ""
    ).strip()
    if not beacon_code:
        return {"ok": False, "message": "返检委托缺少航标编号"}

    with store.edit_modules([RECHECK_MODULE, LIGHT_MODULE, BOOK_MODULE, BEACON_MODULE]) as (_, state):
        orders = state[RECHECK_MODULE]
        lights = state[LIGHT_MODULE]
        books = state[BOOK_MODULE]
        beacons = state[BEACON_MODULE]

        idempotent_key = f"recheck|{beacon_code.casefold()}|{sample_no.strip().casefold()}"
        existing = next(
            (o for o in orders
             if o.get("幂等键") == idempotent_key and o.get("status") != "已撤回"),
            None,
        )
        if existing is not None:
            return {
                "ok": True, "duplicate": True,
                "message": f"航标 {beacon_code} / {sample_no or '未指定采样'} 的返检单 {existing.get('委托编号')} 已在办理，未重复发单",
                "order": existing,
                "entry": existing,
            }

        beacon = find_beacon(beacon_code, beacons)
        current_model = beacon_model(beacon)
        light = next(
            (row for row in lights
             if str(row.get("航标编号", "")).strip().casefold() == beacon_code.casefold()
             and (not sample_no or str(row.get("采样编号", "")).strip().casefold() == sample_no.casefold())),
            None,
        )
        book = next(
            (row for row in books
             if str(row.get("航标编号", "")).strip().casefold() == beacon_code.casefold()
             and (not sample_no or str(row.get("采样编号", "")).strip().casefold() == sample_no.casefold())),
            None,
        )

        original_model = str(
            values.get("原灯型")
            or (light or {}).get("原灯型")
            or (book or {}).get("原灯型")
            or (book or {}).get("源文件型号")
            or ""
        ).strip()
        reading = values.get("原读数") or (light or {}).get("原读数") or (book or {}).get("原读数") or ""
        handle_model = str(
            values.get("办理灯型")
            or values.get("灯型")
            or values.get("新型号")
            or current_model
            or original_model
            or ""
        ).strip()
        reason = str(values.get("委托依据") or values.get("附注") or values.get("reason") or "").strip()
        order_id = max((int(o.get("id", 0)) for o in orders), default=0) + 1
        order_no = str(values.get("委托编号") or values.get("委托单号") or f"{beacon_code}-{sample_no or 'SAMPLE'}-FJ{order_id:02d}")
        stamp = now_iso()

        order: dict[str, Any] = {
            "id": order_id,
            "status": "已发出",
            "pending": True,
            "abnormal": True,
            "委托编号": order_no,
            "委托单号": order_no,
            "单据类型": "返检委托",
            "航标编号": beacon_code,
            "关联采样": sample_no,
            "采样编号": sample_no,
            "收入册号": (book or {}).get("收入册号") or values.get("收入册号", ""),
            "灯检记录id": (light or {}).get("id") or values.get("灯检记录id"),
            "原读数": reading,
            "原灯型": original_model,
            "办理灯型": handle_model,
            "档案型号": current_model,
            "委托依据": reason or (
                f"航标 {beacon_code} 灯具型号更正/不符：原行 {original_model or '不明'}，"
                f"档案当前 {current_model or '不明'}，需按 {handle_model or '档案型号'} 重新返检"
            ),
            "委托状态": "已发出",
            "经办人": operator,
            "登记编号": order_no,
            "负责人": operator,
            "附注": reason,
            "创建时间": stamp,
            "发出时间": stamp,
            "幂等键": idempotent_key,
        }
        orders.append(order)

        if light is not None:
            light["返检单号"] = order_no
            light["检验结论"] = "返检"
            light["status"] = "返检"
            light["pending"] = True
            light["abnormal"] = True
        if book is not None:
            book["返检单号"] = order_no
            book["办理结论"] = "返检"
            book["status"] = "已办理"
            book["pending"] = False
            book["abnormal"] = True
            book["办理时间"] = stamp
            book["办理人"] = operator

    return {
        "ok": True,
        "duplicate": False,
        "message": f"返检委托 {order_no} 已发出：关联航标 {beacon_code}，正在办理 {handle_model or '型号不明'} 型灯具"
                   + (f"（原 {original_model} 行读数 {reading} 保留供复核）" if original_model else ""),
        "order": order,
        "entry": order,
    }


def acceptance_guard(entry: dict[str, Any]) -> tuple[bool, str]:
    """收录/验收灯检行前核验型号：档案已更正后，旧型号行不得验收新型号。"""
    code = str(entry.get("航标编号", "") or "").strip()
    original = str(
        entry.get("原灯型")
        or entry.get("源文件型号")
        or entry.get("申报型号")
        or entry.get("航标型号")
        or ""
    ).strip()
    if not code or not original:
        return True, ""
    beacon = find_beacon(code)
    current = beacon_model(beacon) if beacon else ""
    if current and original and current.casefold() != original.casefold():
        sample = entry.get("采样编号") or entry.get("登记编号") or entry.get("id")
        order_no = entry.get("返检单号") or ""
        hint = f"请打开关联航标 {code} 的返检单 {order_no or ''} 按 {current} 型办理返检".strip()
        return False, (
            f"灯光检测 {sample} 的原登记灯型为 {original}，航标 {code} 档案当前型号已更正为 {current}；"
            f"型号更正后旧 {original} 行不能验收 {current} 型。{hint}，原读数 {entry.get('原读数', entry.get('光强读数'))} 仍可供复核。"
        )
    return True, ""
