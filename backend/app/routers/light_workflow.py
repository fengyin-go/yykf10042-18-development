"""灯检表格导入工作流路由：导入现场灯检、读取收入册、办理结论、型号更正与返检委托。

路由层只做协议解析与分派，业务规则全部在 ``app.services`` 中。
"""
from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Body, HTTPException, Query, Request

from app.services import service_for
from app.services.intake_flow import extract_rows, parse_table_text

router = APIRouter(prefix="/api", tags=["灯检导入工作流"])


def _light_service():
    service = service_for("light")
    assert service is not None
    return service


def _beacon_service():
    service = service_for("beacon")
    assert service is not None
    return service


def _recheck_service():
    service = service_for("recheck")
    assert service is not None
    return service


async def _parse_import_request(request: Request) -> tuple[list[dict[str, Any]], str, str | None, str | None]:
    """兼容 JSON 行、JSON 包裹、multipart 文件上传与原始 CSV/TSV 文本。"""
    content_type = request.headers.get("content-type", "").lower()
    source_file = ""
    batch_id: str | None = None
    book_no: str | None = None

    if content_type.startswith("application/json"):
        data = await request.json()
        rows = extract_rows(data)
        if isinstance(data, dict):
            batch_id = data.get("batch_id") or data.get("批次号") or None
            book_no = data.get("book_no") or data.get("收入册号") or None
            source_file = str(data.get("source_file") or data.get("源文件") or "")
        return rows, source_file, batch_id, book_no

    if content_type.startswith("multipart/form-data"):
        form = await request.form()
        batch_id = (form.get("batch_id") or form.get("批次号")) or None
        book_no = (form.get("book_no") or form.get("收入册号")) or None
        source_file = str(form.get("source_file") or form.get("源文件") or "")
        upload = (
            form.get("file") or form.get("upload") or form.get("表格文件")
            or form.get("csv") or form.get("table")
        )
        # 字段名不确定时，取表单里第一个上传文件。
        if upload is None:
            for value in form.values():
                if hasattr(value, "read") and hasattr(value, "filename"):
                    upload = value
                    break
        if upload is not None and hasattr(upload, "read"):
            raw = (await upload.read()).decode("utf-8-sig", errors="replace")
            source_file = source_file or getattr(upload, "filename", "") or "现场灯检表.csv"
            return parse_table_text(raw), source_file, batch_id, book_no
        text = form.get("text") or form.get("content") or form.get("表格内容") or ""
        if text:
            return parse_table_text(str(text)), source_file or "粘贴的现场灯检表", batch_id, book_no
        return [], source_file, batch_id, book_no

    raw = (await request.body()).decode("utf-8-sig", errors="replace")
    if raw.strip():
        return parse_table_text(raw), source_file or "现场灯检表", batch_id, book_no
    return [], source_file, batch_id, book_no


@router.post("/light/import")
@router.post("/light/import-file")
@router.post("/light/batch-import")
async def import_light_inspections(request: Request) -> dict[str, Any]:
    rows, source_file, batch_id, book_no = await _parse_import_request(request)
    if not rows:
        raise HTTPException(
            status_code=400,
            detail="未收到可导入的表格内容：支持 JSON 行数组、CSV/TSV 文本或 multipart 文件上传",
        )
    return _light_service().import_rows(
        rows=rows,
        source_file=source_file,
        batch_id=batch_id,
        book_no=book_no,
    )


@router.get("/light/intake-book")
def get_intake_book(
    batch_id: str | None = Query(default=None),
    book_no: str | None = Query(default=None),
    beacon_code: str | None = Query(default=None, alias="航标编号"),
    sample_no: str | None = Query(default=None, alias="采样编号"),
) -> dict[str, Any]:
    items = _light_service().intake_book(
        batch_id=batch_id,
        book_no=book_no,
        beacon_code=beacon_code,
        sample_no=sample_no,
    )
    return {"items": items, "total": len(items)}


@router.post("/light/intake-book/process")
def process_intake_book(body: dict[str, Any] = Body(default_factory=dict)) -> dict[str, Any]:
    result = _light_service().process_book(
        book_id=body.get("book_id") or body.get("收入册行id"),
        book_no=body.get("book_no") or body.get("收入册号"),
        batch_id=body.get("batch_id") or body.get("批次号"),
        beacon_code=body.get("航标编号") or body.get("beacon_code"),
        operator=str(body.get("operator") or body.get("办理人") or "航标登记办理"),
    )
    if not result.get("ok"):
        raise HTTPException(status_code=400, detail=result.get("message", "收入册办理失败"))
    return result


@router.post("/beacon/{entry_id}/model-correction")
def correct_beacon_model(entry_id: int, body: dict[str, Any] = Body(default_factory=dict)) -> dict[str, Any]:
    entry, message = _beacon_service().correct_model(
        entry_id,
        to_model=str(body.get("to_model") or body.get("新型号") or body.get("灯器型号") or ""),
        from_model=body.get("from_model") or body.get("原型号"),
        reason=str(body.get("reason") or body.get("原因") or ""),
        operator=str(body.get("operator") or body.get("操作人") or "航标档案"),
    )
    if entry is None:
        raise HTTPException(status_code=404, detail=message)
    return {"ok": True, "message": message, "entry": entry}


@router.post("/recheck/orders")
def create_recheck_order(body: dict[str, Any] = Body(default_factory=dict)) -> dict[str, Any]:
    result = _recheck_service().create_order(values=body)
    if not result.get("ok"):
        raise HTTPException(status_code=400, detail=result.get("message", "返检委托发出失败"))
    return result


@router.get("/recheck/orders")
def list_recheck_orders(
    beacon_code: str | None = Query(default=None, alias="航标编号"),
    sample_no: str | None = Query(default=None, alias="关联采样"),
) -> dict[str, Any]:
    service = _recheck_service()
    filters: dict[str, str] = {}
    if beacon_code:
        filters["航标编号"] = beacon_code
    if sample_no:
        filters["关联采样"] = sample_no
    items, total = service.list_entries(filters=filters)
    return {"items": items, "total": total}
