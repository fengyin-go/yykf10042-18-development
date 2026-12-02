#!/usr/bin/env python3
"""S11 验收场景驱动（可重复运行，幂等）。

执行链路（对应任务叙述）：
1. 备齐航标档案：B9 预审灯型 A、B8 灯型 A（若不存在则登记）。
2. 表格导入 B9/L22 光强 80、B8/L23 光强 60，返回每行原读数与航标所用型号，
   形成「航标灯检验收入册」。
3. 重复传同一文件：同一次采样只保留一项有效验收，B8 不多一笔。
4. B9 型号 A→B 更正与返检委托同时送出（并发请求）。
5. 航标登记按当前可用档案办理收入册，结论回写灯检待办（L22 返检、L23 合格）。
6. 旧 A 行 L22 尝试验收必须被型号闸门拦截；打开 B9 返检单核对办理灯型为 B。
7. 回查 L22 保留原读数 80 与原型号 A；L23 仅一条、读数 60。

用法：python3 scripts/run_s11_scenario.py [base_url]
"""
from __future__ import annotations

import json
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from urllib.error import HTTPError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

BASE = sys.argv[1] if len(sys.argv) > 1 else "http://127.0.0.1:8000"
BATCH = "BATCH-S11-LIGHT-20261202"
BOOK_NO = "SR-S11-20261202"
SRC = "现场灯检表-S11.csv"

checks: list[tuple[str, bool, str]] = []


def check(name: str, cond: bool, detail: str = "") -> None:
    checks.append((name, bool(cond), detail))
    print(f"[{'PASS' if cond else 'FAIL'}] {name}" + (f" — {detail}" if detail else ""))


def call(method: str, path: str, body=None, query=None):
    url = BASE + path
    if query:
        url += "?" + urlencode(query, encoding="utf-8")
    data = None
    headers = {}
    if body is not None:
        data = json.dumps(body, ensure_ascii=False).encode("utf-8")
        headers["Content-Type"] = "application/json"
    req = Request(url, data=data, headers=headers, method=method)
    try:
        with urlopen(req, timeout=30) as resp:
            return resp.status, json.loads(resp.read().decode("utf-8"))
    except HTTPError as exc:
        return exc.code, json.loads(exc.read().decode("utf-8"))


def wait_health(retries=30):
    for _ in range(retries):
        try:
            status, payload = call("GET", "/api/health")
            if status == 200 and payload.get("ok"):
                return True
        except Exception:
            pass
        time.sleep(1)
    return False


def find_beacon(code: str):
    _, payload = call("GET", "/api/beacon", query={"航标编号": code, "size": 200})
    items = payload.get("items", [])
    exact = [b for b in items if str(b.get("航标编号")) == code]
    return (exact or items or [None])[0]


def ensure_beacon(code: str, model: str, location: str):
    beacon = find_beacon(code)
    if beacon:
        print(f"  航标 {code} 已存在 id={beacon['id']} 灯器型号={beacon.get('灯器型号')}")
        return beacon
    status, payload = call("POST", "/api/beacon", {
        "values": {
            "航标编号": code,
            "航标类型": "现场灯检航标",
            "灯器型号": model,
            "安装位置": location,
            "所属航道": "S11 灯检航道",
            "登记编号": f"BEAC-{code}",
            "负责人": "航标登记员",
            "附注": f"{code} 现场灯检配套航标，预审灯型 {model}",
        }
    })
    assert status == 200 and payload.get("ok"), (status, payload)
    print(f"  登记航标 {code} id={payload['entry']['id']} 灯器型号={model}")
    return payload["entry"]


def import_file():
    body = {
        "batch_id": BATCH,
        "book_no": BOOK_NO,
        "source_file": SRC,
        "rows": [
            {"航标编号": "B9", "采样编号": "L22", "检测日期": "2026-12-02",
             "光强读数": 80, "闪烁频率": "12 次/分", "灯器型号": "A"},
            {"航标编号": "B8", "采样编号": "L23", "检测日期": "2026-12-02",
             "光强读数": 60, "闪烁频率": "12 次/分", "灯器型号": "A"},
        ],
    }
    status, payload = call("POST", "/api/light/import", body)
    assert status == 200, (status, payload)
    return payload


def light_by_sample(sample: str):
    _, payload = call("GET", "/api/light", query={"采样编号": sample, "size": 200})
    return payload.get("items", [])


def main() -> int:
    if not wait_health():
        print("后端未就绪")
        return 2
    print("== 0. 健康检查通过 ==")

    print("== 1. 备齐航标档案（B9 预审 A，B8 为 A） ==")
    b9 = ensure_beacon("B9", "A", "B9 灯位（北口）")
    b8 = ensure_beacon("B8", "A", "B8 灯位（南口）")
    b9_id = b9["id"]

    print("== 2. 首次导入 L22=80(B9)、L23=60(B8) ==")
    first = import_file()
    print(json.dumps(first.get("items"), ensure_ascii=False, indent=2))
    check("导入返回 ok", first.get("ok") is True or first.get("created", 0) >= 2, first.get("message", ""))
    check("首次导入新增 2 项", first.get("created") == 2, f"created={first.get('created')} duplicated={first.get('duplicated')}")
    by_sample = {item.get("采样编号"): item for item in first.get("items", [])}
    l22_item = by_sample.get("L22", {})
    l23_item = by_sample.get("L23", {})
    check("L22 注明原读数 80", l22_item.get("原读数") == 80, str(l22_item.get("原读数")))
    check("L22 注明航标所用型号 A（导入时）", l22_item.get("航标所用型号") == "A", str(l22_item.get("航标所用型号")))
    check("L23 注明原读数 60", l23_item.get("原读数") == 60, str(l23_item.get("原读数")))
    check("L23 注明航标所用型号 A", l23_item.get("航标所用型号") == "A", str(l23_item.get("航标所用型号")))
    check("形成收入册", first.get("book_no") == BOOK_NO and first.get("book", {}).get("收入册号") == BOOK_NO)

    l22_rows = light_by_sample("L22")
    l23_rows = light_by_sample("L23")
    check("L22 灯检待办恰好 1 条", len(l22_rows) == 1, f"count={len(l22_rows)}")
    check("L23 灯检待办恰好 1 条", len(l23_rows) == 1, f"count={len(l23_rows)}")
    l22_id = l22_rows[0]["id"]
    l23_id = l23_rows[0]["id"]

    print("== 3. 重复传同一文件（幂等） ==")
    second = import_file()
    print("第二次导入:", second.get("message"))
    check("重复导入新增 0", second.get("created") == 0, f"created={second.get('created')}")
    check("重复导入跳过 2 项", second.get("duplicated") == 2, f"duplicated={second.get('duplicated')}")
    check("重复导入行均标记 duplicate", all(i.get("duplicate") for i in second.get("items", [])))
    l22_rows2 = light_by_sample("L22")
    l23_rows2 = light_by_sample("L23")
    check("重复后 L22 仍只 1 条", len(l22_rows2) == 1, f"count={len(l22_rows2)}")
    check("重复传文件 B8/L23 不多一笔", len(l23_rows2) == 1, f"count={len(l23_rows2)}")

    print("== 4. B9 型号 A→B 更正 与 返检委托 同时送出 ==")
    correction_body = {
        "to_model": "B", "from_model": "A",
        "reason": "核验员准备收录时，航标档案把 B9 灯具型号由预审 A 更正为 B",
        "operator": "航标档案管理员",
    }
    order_body = {
        "航标编号": "B9", "关联采样": "L22", "原读数": 80, "原灯型": "A",
        "办理灯型": "B", "经办人": "核验员",
        "委托依据": "B9 型号 A→B 更正与返检提交同时送出；L22 原 A 行光强 80 保留供复核，需按 B 型灯具返检",
    }
    with ThreadPoolExecutor(max_workers=2) as pool:
        fut_corr = pool.submit(call, "POST", f"/api/beacon/{b9_id}/model-correction", correction_body)
        fut_order = pool.submit(call, "POST", "/api/recheck/orders", order_body)
        corr_status, corr = fut_corr.result()
        ord_status, order = fut_order.result()
    print("更正响应:", corr_status, corr.get("message"))
    print("返检响应:", ord_status, order.get("message"))
    check("型号更正接口成功", corr_status == 200 and corr.get("ok") is True, str(corr.get("message")))
    check("更正后 B9 档案型号为 B", corr.get("entry", {}).get("灯器型号") == "B")
    check("更正留痕含 A→B", any(h.get("原型号") == "A" and h.get("新型号") == "B"
                                for h in corr.get("entry", {}).get("型号更正记录", [])),
          json.dumps(corr.get("entry", {}).get("型号更正记录", []), ensure_ascii=False))
    check("返检委托发出成功", ord_status == 200 and order.get("ok") is True, str(order.get("message")))
    order_entry = order.get("order", {})
    order_no = order_entry.get("委托编号")
    check("返检单关联 B9/L22", order_entry.get("航标编号") == "B9" and order_entry.get("关联采样") == "L22",
          str({k: order_entry.get(k) for k in ("航标编号", "关联采样", "委托编号")}))
    check("返检单正在办理 B 型灯具", order_entry.get("办理灯型") == "B", f"办理灯型={order_entry.get('办理灯型')}")
    check("返检单保留原 A 型与读数 80", order_entry.get("原灯型") == "A" and order_entry.get("原读数") == 80,
          f"原灯型={order_entry.get('原灯型')} 原读数={order_entry.get('原读数')}")

    print("== 5. 航标登记依据收入册办理，结论回写灯检待办 ==")
    p_status, processed = call("POST", "/api/light/intake-book/process",
                               {"batch_id": BATCH, "operator": "航标登记办理"})
    print(processed.get("message"))
    check("收入册办理成功", p_status == 200 and processed.get("ok") is True, str(processed.get("message")))
    results = {r["采样编号"]: r for r in processed.get("results", [])}
    check("L22 办理结论为返检", results.get("L22", {}).get("办理结论") == "返检", str(results.get("L22")))
    check("L22 核验为型号不符(A vs B)", results.get("L22", {}).get("型号核验") == "不符")
    check("L23 办理结论为合格", results.get("L23", {}).get("办理结论") == "合格", str(results.get("L23")))

    print("== 6. 旧 A 行 L22 不能验收 B 型（型号闸门） ==")
    g_status, gate = call("POST", f"/api/light/{l22_id}/actions", {"action": "确认检测"})
    print("闸门响应:", g_status, gate.get("message"))
    check("L22 确认检测被拦截(ok=False)", gate.get("ok") is False, gate.get("message", ""))
    check("拦截信息点明 A 行不能验收 B 型",
          "A" in gate.get("message", "") and "B" in gate.get("message", "") and "不能验收" in gate.get("message", ""),
          gate.get("message", ""))
    g2_status, gate2 = call("POST", f"/api/light/{l22_id}/actions", {"action": "收录验收"})
    check("L22 收录验收同样被拦截", gate2.get("ok") is False, gate2.get("message", ""))

    l23_action_status, l23_action = call("POST", f"/api/light/{l23_id}/actions", {"action": "确认检测"})
    check("L23 型号一致可验收合格", l23_action.get("ok") is True, l23_action.get("message", ""))

    print("== 7. 打开关联航标 B9 的返检单核对 ==")
    o_status, orders = call("GET", "/api/recheck/orders", query={"航标编号": "B9"})
    order_items = orders.get("items", [])
    check("B9 返检单恰好 1 张", len(order_items) == 1, f"count={len(order_items)}")
    if order_items:
        opened = order_items[0]
        print("  返检单内容:", json.dumps(
            {k: opened.get(k) for k in ("委托编号", "航标编号", "关联采样", "原读数", "原灯型",
                                        "办理灯型", "档案型号", "status", "委托状态")},
            ensure_ascii=False))
        check("打开返检单核对正在办理 B 型", opened.get("办理灯型") == "B" and opened.get("档案型号") == "B")
        check("返检单状态为已发出/办理中", opened.get("status") in ("已发出", "办理中"))

    print("== 8. 回查 L22 保留原读数和型号；L23 仍只一笔 ==")
    l22_final = light_by_sample("L22")
    l23_final = light_by_sample("L23")
    check("L22 最终仍仅 1 条", len(l22_final) == 1)
    row22 = l22_final[0]
    check("L22 原读数保留 80", row22.get("原读数") == 80 and row22.get("光强读数") == 80,
          f"原读数={row22.get('原读数')} 光强={row22.get('光强读数')}")
    check("L22 原型号保留 A（旧 A 行未被改写成 B）", row22.get("原灯型") == "A" and row22.get("灯器型号") == "A",
          f"原灯型={row22.get('原灯型')} 灯器型号={row22.get('灯器型号')} 航标当前={row22.get('航标当前型号')}")
    check("L22 结论回写为返检、待办状态返检", row22.get("检验结论") == "返检" and row22.get("status") == "返检",
          f"结论={row22.get('检验结论')} status={row22.get('status')}")
    check("L22 已回链返检单", bool(row22.get("返检单号")), str(row22.get("返检单号")))
    check("L23 最终仍仅 1 条且读数 60", len(l23_final) == 1 and l23_final[0].get("原读数") == 60)
    check("L23 结论合格/已确认", l23_final[0].get("检验结论") == "合格" and l23_final[0].get("status") == "已确认",
          f"结论={l23_final[0].get('检验结论')} status={l23_final[0].get('status')}")

    print("== 9. 收入册结果复核 ==")
    _, book = call("GET", "/api/light/intake-book", query={"batch_id": BATCH})
    book_items = book.get("items", [])
    check("收入册 2 行", len(book_items) == 2, f"count={len(book_items)}")
    book_map = {b.get("采样编号"): b for b in book_items}
    check("收入册 L22 注明原读数 80/原型号 A/当前 B/返检",
          book_map.get("L22", {}).get("原读数") == 80
          and book_map["L22"].get("原灯型") == "A"
          and book_map["L22"].get("航标当前型号") == "B"
          and book_map["L22"].get("办理结论") == "返检")
    check("收入册 L23 读数 60/型号 A/合格",
          book_map.get("L23", {}).get("原读数") == 60
          and book_map["L23"].get("航标当前型号") == "A"
          and book_map["L23"].get("办理结论") == "合格")

    failed = [name for name, ok, _ in checks if not ok]
    print(f"\n== 验收汇总：{len(checks) - len(failed)}/{len(checks)} 通过 ==")
    if failed:
        print("失败项：")
        for name, _, detail in checks:
            if not dict((n, ok) for n, ok, _ in checks)[name]:
                print(f"  - {name} {detail}")
        return 1
    print("S11 场景全部断言通过。")
    return 0


if __name__ == "__main__":
    sys.exit(main())
