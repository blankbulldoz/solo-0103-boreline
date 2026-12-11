#!/usr/bin/env python3
"""r007 台架可见范围 / 补测选表 / P95 / 双组并发 全流程复演。

只使用 Python 标准库与仓内 boreline 包。脚本会在本机起一个真实的
ThreadingHTTPServer（临时端口、临时字片柜），所有结论都来自真实 HTTP
往返，并把请求记录、判定和报告写到本目录 out/ 与 REPORT.md。

复演：
    python3 runs/r007/run_r007.py
"""

from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from threading import Barrier
from tempfile import TemporaryDirectory
from time import perf_counter
from urllib.error import HTTPError
from urllib.request import Request, urlopen
import json
import math
import sys
import threading

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[1]
sys.path.insert(0, str(REPO))

from boreline.server import BASE, Server  # noqa: E402

OUT = HERE / "out"
GROUPS = OUT / "groups"

# ---------------------------------------------------------------- 场景常量

LIGHT_FIRST_64 = list(range(64))                 # 大阶长环前 64 个输入针
HIST_SCOPE = list(range(1, 57))                  # 八轮每轮只覆盖输出 1..56
HIST_SEEN = list(range(1, 57))                   # 且确实读到 1..56
HIST_ROUNDS = [
    {"light": LIGHT_FIRST_64, "seen": HIST_SEEN, "scope": HIST_SCOPE}
    for _ in range(8)
]
REMAINING = 2
CANDIDATES = [
    {"id": "T1", "scope": [57, 58, 59, 60, 61]},          # 探头表一
    {"id": "T2", "scope": [57, 58, 59, 62]},              # 探头表二
    {"id": "T3", "scope": [60, 61, 63, 64]},              # 探头表三
    {"id": "S57", "scope": [57]},
    {"id": "S58", "scope": [58]},
    {"id": "S59", "scope": [59]},
    {"id": "S60", "scope": [60]},
    {"id": "S61", "scope": [61]},
]
RETEST_ROUNDS_CORRECT = HIST_ROUNDS + [
    {"tag": "T2", "light": LIGHT_FIRST_64,
     "seen": [57, 58, 59, 62], "scope": [57, 58, 59, 62]},
    {"tag": "T3", "light": LIGHT_FIRST_64,
     "seen": [60, 61, 63, 64], "scope": [60, 61, 63, 64]},
]
RETEST_ROUNDS_MISS64 = HIST_ROUNDS + [
    {"tag": "T2", "light": LIGHT_FIRST_64,
     "seen": [57, 58, 59, 62], "scope": [57, 58, 59, 62]},
    # 表 T3 仍覆盖 64，但实测少读 64：seen 只有 60、61、63。
    {"tag": "T3", "light": LIGHT_FIRST_64,
     "seen": [60, 61, 63], "scope": [60, 61, 63, 64]},
]

checks = []


def check(name, condition, detail=""):
    checks.append({"name": name, "ok": bool(condition), "detail": detail})
    if not condition:
        raise AssertionError(f"检查失败：{name} {detail}")


def write_json(name, value):
    path = OUT / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n",
                    encoding="utf-8")
    return path


class Client:
    def __init__(self, port):
        self.base = f"http://127.0.0.1:{port}{BASE}"

    def post(self, action, data, timeout=20):
        body = json.dumps(data, ensure_ascii=False).encode("utf-8")
        request = Request(self.base + "api/" + action, data=body,
                          headers={"Content-Type": "application/json"}, method="POST")
        started = perf_counter()
        try:
            with urlopen(request, timeout=timeout) as response:
                raw = response.read()
                status = response.status
        except HTTPError as error:
            raw = error.read()
            status = error.code
        elapsed_ms = (perf_counter() - started) * 1000.0
        return status, json.loads(raw.decode("utf-8")), elapsed_ms

    def ok(self, action, data):
        status, result, ms = self.post(action, data)
        if status != 200 or not result.get("ok"):
            raise RuntimeError(f"{action} 被拒绝：HTTP {status} {result}")
        return result, ms

    def get(self, route):
        with urlopen(self.base + route, timeout=10) as response:
            return response.status, response.read()


def nearest_rank_p95(samples_ms):
    """最近秩 P95：rank = ceil(0.95 * n)，取升序第 rank 个（1 起）。"""
    ordered = sorted(samples_ms)
    rank = math.ceil(0.95 * len(ordered))
    return ordered[rank - 1], rank, ordered


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    GROUPS.mkdir(parents=True, exist_ok=True)
    summary = {"task": "r007-run-u_kwgops"}

    with TemporaryDirectory(prefix="r007-cabinet-") as cabinet_dir:
        cabinet = Path(cabinet_dir) / "cabinet.sqlite3"
        server = Server(0, cabinet, quiet=True)
        thread = threading.Thread(target=server.serve_forever,
                                  kwargs={"poll_interval": 0.02}, daemon=True)
        thread.start()
        client = Client(server.server_port)
        try:
            run_stages(client, summary)
        finally:
            server.shutdown()
            thread.join(timeout=5)

    write_report(summary)
    write_json("summary.json", summary)
    answer = {
        "fixture": "大阶长环 dense（8192 针单长环），前 64 输入针 0..63 点亮 -> 预期输出 1..64",
        "history_rounds": 8,
        "history_scope": HIST_SCOPE,
        "history_verified_outputs": summary["history"]["verified"],
        "blind_spots_never_covered": summary["history"]["blind"],
        "remaining_shift_rounds": REMAINING,
        "candidate_count": len(CANDIDATES),
        "minimum_recheck_rounds": summary["plan"]["minimum_rounds"],
        "recommended_ids": [item["id"] for item in summary["plan"]["selection"]],
        "recommended_tables": [{"id": item["id"], "scope": item["scope"]}
                               for item in summary["plan"]["selection"]],
        "initial_shift_verdict": summary["plan"]["verdict"],
        "latency_p95_nearest_rank_8th_ms": summary["latency"]["p95_ms"],
        "latency_limit_ms": 200,
        "latency_pass": summary["latency"]["pass"],
        "after_submitting_actual_retest": {
            "rounds_total": 10, "verified_outputs": list(range(1, 65)),
            "all_verified": summary["retest_correct"]["all_verified"]},
        "remove_pin_64": summary["drop64"]["by_pin_removal"]["plan"]["verdict"],
        "remove_table_T3": summary["drop64"]["by_table_removal"]["plan"]["verdict"],
        "keep_64_but_read_missing": {
            "round": summary["miss64"]["round"], "candidate_id": summary["miss64"]["tag"],
            "round_missing": summary["miss64"]["round_missing"],
            "pin64_status": summary["miss64"]["pin64"]["status"]},
        "concurrent_groups": [g["group"] for g in summary["concurrent_groups"]["groups"]],
        "rule_checks_all_passed": all(c["ok"] for c in summary["rule_checks"]),
    }
    write_json("answer.json", answer)
    failed = [c for c in checks if not c["ok"]]
    print("\n=== r007 复演结果 ===")
    for item in checks:
        print(("PASS" if item["ok"] else "FAIL"), item["name"])
    print(f"产物目录：{OUT}")
    if failed:
        raise SystemExit(1)


def run_stages(client, summary):
    # 0. 取内置「大阶长环」样片（dense：8192 针单长环，输入 i -> 输出 i+1）。
    status, wire_payload = client.get("api/example/dense")
    check("取大阶长环样片 HTTP 200", status == 200)
    wire = json.loads(wire_payload.decode("utf-8"))["wire"]
    inspected, _ = client.ok("inspect", {"left": wire})
    width = inspected["artifact"]["width"]
    check("大阶长环为 8192 针", width == 8192, f"width={width}")
    summary["fixture"] = {"key": "dense", "width": width,
                          "identity": inspected["artifact"]["identity"]}

    history_request = {"left": wire, "label": "r007-八轮历史记录",
                       "rounds": HIST_ROUNDS}
    write_json("record-history.json",
               {"description": "大阶长环前 64 针点亮，八轮，每轮可见并读到输出 1..56",
                "left_wire": wire, "label": history_request["label"],
                "rounds": HIST_ROUNDS})
    write_json("candidates.json",
               {"remaining_rounds": REMAINING,
                "note": "三张多针探头表 + 五张单针表，共 8 项；编号按题目枚举顺序。",
                "candidates": CANDIDATES})

    # 1. 原有点亮核对：登记每轮可见范围，合并八轮证据。
    hist_resp, hist_ms = client.ok("bench", history_request)
    write_json("01-history-review.json", hist_resp)
    review = hist_resp["bench"]["review"]
    group = review["groups"][0]
    check("历史只有同一个点亮组", len(review["groups"]) == 1)
    check("点亮 0..63 的预期输出恰为 1..64",
          group["expected"] == list(range(1, 65)), str(group["expected"][:3]))
    check("八轮在可见范围内均无少亮", group["fewer_lit"] == [], str(group["fewer_lit"]))
    check("八轮在可见范围内均无多亮", group["more_lit"] == [], str(group["more_lit"]))
    check("八轮均无范围外实测矛盾", not review["has_contradiction"])
    check("历史确实验过输出 1..56", group["verified"] == list(range(1, 57)))
    check("从未覆盖盲区恰为 57..64", group["never_covered"] == list(range(57, 65)),
          str(group["never_covered"]))
    check("每轮都保留轮号 1..8", group["rounds"] == list(range(1, 9)))
    summary["history"] = {
        "rounds": 8, "scope": HIST_SCOPE, "seen": HIST_SEEN,
        "verified": group["verified"], "blind": group["never_covered"],
        "fewer_lit": group["fewer_lit"], "more_lit": group["more_lit"],
        "contradictions": group["contradictions"], "request_ms": round(hist_ms, 3)}

    # 2. 候选表最小覆盖规划（一次性全量请求，留存判定）。
    plan_payload = {"left": wire, "label": "r007-补测规划",
                     "rounds": HIST_ROUNDS, "candidates": CANDIDATES,
                     "remaining": REMAINING}
    plan_resp, _ = client.ok("bench-plan", plan_payload)
    write_json("02-plan.json", plan_resp)
    plan = plan_resp["plan"]
    selected_ids = [item["id"] for item in plan["selection"]]
    check("盲区为 57..64", plan["blind"] == list(range(57, 65)))
    check("最少补测轮数为 2", plan["minimum_rounds"] == 2, str(plan["minimum_rounds"]))
    check("建议编号为 T2 与 T3", selected_ids == ["T2", "T3"], str(selected_ids))
    check("两轮均在当班剩余额度内", plan["within_remaining"] is True)
    check("规划结论为本班可核清", plan["verdict"] == "可在当班剩余轮数内核清", plan["verdict"])
    check("规划仅为计划、未算验过", plan["planned_only"] is True)
    # 覆盖组合的穷举式旁证：T1+T3 漏 62；T2+T1 漏 63/64；只有 T2+T3 全覆盖。
    cover = lambda ids: {p for c in CANDIDATES if c["id"] in ids for p in c["scope"]}
    check("T1+T3 确实漏掉 62", 62 not in cover({"T1", "T3"}) and 64 in cover({"T1", "T3"}))
    check("T2+T1 确实漏掉 63、64", {63, 64}.isdisjoint(cover({"T1", "T2"})))
    check("T2+T3 恰好覆盖全部盲区", cover({"T2", "T3"}) == set(range(57, 65)))
    summary["plan"] = {"minimum_rounds": plan["minimum_rounds"],
                       "selection": plan["selection"], "verdict": plan["verdict"],
                       "within_remaining": plan["within_remaining"], "reason": plan["reason"]}

    # 3. 同一份记录与候选表发起八次本机请求，最近秩 P95 取第八个值，限 200ms。
    samples = []
    for index in range(1, 9):
        _, result, ms = client.post("bench-plan", plan_payload)
        if not (result.get("ok") and result["plan"]["minimum_rounds"] == 2):
            raise RuntimeError(f"第 {index} 次请求异常：{result}")
        samples.append(round(ms, 3))
    p95, rank, ordered = nearest_rank_p95(samples)
    latency = {"n": 8, "percentile": 95, "rank_rule": "ceil(0.95*n)",
               "rank": rank, "samples_ms": samples, "sorted_ms": [round(x, 3) for x in ordered],
               "p95_ms": round(p95, 3), "limit_ms": 200, "pass": p95 <= 200}
    write_json("03-latency.json", latency)
    check("八次往返 P95（最近秩第 8 个值）不超过 200ms", p95 <= 200,
          f"p95={p95:.3f}ms samples={samples}")
    summary["latency"] = latency

    # 4. 按建议补测并提交实测（第 9 轮 T2、第 10 轮 T3，读数等于各自覆盖范围）。
    retest_request = {"left": wire, "label": "r007-按建议补测实测",
                      "rounds": RETEST_ROUNDS_CORRECT}
    write_json("04-retest-request.json", retest_request)
    retest_resp, _ = client.ok("bench", retest_request)
    write_json("04-retest-submission.json", retest_resp)
    rg = retest_resp["bench"]["review"]["groups"][0]
    check("补测提交后十轮全部读数吻合", retest_resp["bench"]["matches"] is True)
    check("补测后 64 针全部有实测依据", rg["all_verified"] is True and len(rg["verified"]) == 64)
    check("补测后无盲区", rg["never_covered"] == [])
    check("T2 负责的 57/58/59/62 由第 9 轮读对",
          all(next(p for p in rg["pins"] if p["pin"] == pin)["seen_rounds"] == [9]
              for pin in (57, 58, 59, 62)))
    check("T3 负责的 60/61/63/64 由第 10 轮读对",
          all(next(p for p in rg["pins"] if p["pin"] == pin)["seen_rounds"] == [10]
              for pin in (60, 61, 63, 64)))
    pin_basis = [{"pin": p["pin"], "status": p["status"],
                  "coverage_rounds": p["coverage_rounds"],
                  "seen_rounds": p["seen_rounds"], "miss_rounds": p["miss_rounds"],
                  "basis": p["basis"]} for p in rg["pins"]]
    write_json("pin-basis.json", pin_basis)
    summary["retest_correct"] = {
        "rounds_total": 10, "all_verified": rg["all_verified"],
        "verified_count": len(rg["verified"]),
        "round9_tag": "T2", "round10_tag": "T3", "pin_basis": pin_basis}

    # 5. 从候选表里去掉 64：确认当班无法核清。
    candidates_no64 = [
        {"id": c["id"], "scope": [pin for pin in c["scope"] if pin != 64]}
        for c in CANDIDATES]
    drop_payload = {"left": wire, "label": "r007-候选去掉64",
                    "rounds": HIST_ROUNDS, "candidates": candidates_no64,
                    "remaining": REMAINING}
    drop_resp, _ = client.ok("bench-plan", drop_payload)
    write_json("05-drop64-plan.json", drop_resp)
    drop = drop_resp["plan"]
    check("去掉 64 后无候选可覆盖该针", drop["feasible"] is False)
    check("去掉 64 后缺失针恰为 [64]", drop["missing_pins"] == [64])
    check("去掉 64 后结论为本班无法核清", drop["verdict"] == "本班无法核清", drop["verdict"])
    # 另一种理解：把唯一含 64 的整张表 T3 从候选中撤下（同时失去 63）。
    candidates_without_t3 = [c for c in CANDIDATES if c["id"] != "T3"]
    drop_t3_resp, _ = client.ok("bench-plan", {"left": wire, "label": "r007-撤掉T3表",
                                                "rounds": HIST_ROUNDS,
                                                "candidates": candidates_without_t3,
                                                "remaining": REMAINING})
    write_json("05b-drop-table-T3.json", drop_t3_resp)
    drop_t3 = drop_t3_resp["plan"]
    check("撤掉含 64 的 T3 整表后 [63,64] 无表覆盖，同样无法核清",
          drop_t3["feasible"] is False and drop_t3["missing_pins"] == [63, 64]
          and drop_t3["verdict"] == "本班无法核清", str(drop_t3["missing_pins"]))
    summary["drop64"] = {"by_pin_removal": {"candidates": candidates_no64, "plan": drop},
                          "by_table_removal": {"candidates": candidates_without_t3, "plan": drop_t3}}

    # 6. 保留 64 在 T3 表中，但实测少读 64：第 10 轮应确少。
    miss_request = {"left": wire, "label": "r007-保留64但少读",
                    "rounds": RETEST_ROUNDS_MISS64}
    miss_resp, _ = client.ok("bench", miss_request)
    write_json("06-miss64.json", miss_resp)
    mround10 = miss_resp["bench"]["rounds"][9]
    mg = miss_resp["bench"]["review"]["groups"][0]
    pin64 = next(p for p in mg["pins"] if p["pin"] == 64)
    check("少读 64 的第 10 轮 scope 仍含 64", mround10["scope"] == [60, 61, 63, 64])
    check("第 10 轮报告少亮 [64]", mround10["missing"] == [64], str(mround10["missing"]))
    check("64 在第 10 轮可见范围内（故少读算确少而非未观测）",
          64 not in mround10["not_visible"] and 64 in mround10["scope"])
    check("第 10 轮无矛盾", mround10["contradiction"] == [])
    check("合并复核中 64 为少亮且轮号 10",
          pin64["status"] == "fewer_lit" and pin64["miss_rounds"] == [10]
          and pin64["seen_rounds"] == [])
    check("少读变体不能宣称 64 已验", mg["all_verified"] is False and 64 not in mg["verified"])
    summary["miss64"] = {"round": 10, "tag": mround10["tag"],
                          "scope": mround10["scope"],
                          "round_missing": mround10["missing"],
                          "round_not_visible": mround10["not_visible"],
                          "round_contradiction": mround10["contradiction"],
                          "pin64": {k: pin64[k] for k in
                                    ("status", "coverage_rounds", "seen_rounds", "miss_rounds")}}

    # 7. 两组同时提交：各自保留记录与判定（并发 HTTP + 独立落盘）。
    run_concurrent_groups(client, wire, summary)

    # 8. 规则自检：跨轮保留前错、矛盾定位、老记录全可见、拒收与预算门槛。
    run_rule_checks(client, summary)


def run_concurrent_groups(client, wire, summary):
    barrier = Barrier(2)

    def submit(group_name, rounds, label):
        payload = {"left": wire, "label": label, "rounds": rounds}
        barrier.wait(timeout=10)
        status, response, ms = client.post("bench", payload)
        (GROUPS / f"{group_name}-request.json").write_text(
            json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        (GROUPS / f"{group_name}-judgment.json").write_text(
            json.dumps(response, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        return {"group": group_name, "label": label, "status": status, "ms": round(ms, 3),
                "response": response}

    with ThreadPoolExecutor(max_workers=2) as pool:
        future_a = pool.submit(submit, "group-A-all-correct", RETEST_ROUNDS_CORRECT,
                               "甲组-两轮补测全读对")
        future_b = pool.submit(submit, "group-B-miss64", RETEST_ROUNDS_MISS64,
                               "乙组-T3少读64")
        a = future_a.result(timeout=30)
        b = future_b.result(timeout=30)

    a_bench, b_bench = a["response"]["bench"], b["response"]["bench"]
    a_g = a_bench["review"]["groups"][0]
    b_g = b_bench["review"]["groups"][0]
    check("甲组并发提交 HTTP 200 且 ok", a["status"] == 200 and a["response"]["ok"])
    check("乙组并发提交 HTTP 200 且 ok", b["status"] == 200 and b["response"]["ok"])
    check("甲组判定 64 针全验、无差异", a_g["all_verified"] and a_g["clean"]
          and len(a_g["verified"]) == 64 and a_bench["label"] == "甲组-两轮补测全读对")
    check("乙组判定第 10 轮少 64",
          b_bench["rounds"][9]["missing"] == [64] and b_g["all_verified"] is False
          and b_bench["label"] == "乙组-T3少读64")
    check("两组判定互不串扰",
          a_bench["rounds"][9]["missing"] == [] and b_bench["rounds"][9]["missing"] == [64]
          and a_g["fewer_lit"] == []
          and any(x["pin"] == 64 and x["rounds"] == [10] for x in b_g["fewer_lit"]))
    record = {"concurrent": True, "barrier": "Barrier(2) 同时放行",
              "groups": [
                  {"group": a["group"], "label": a["label"], "http_status": a["status"],
                   "round_trip_ms": a["ms"],
                   "judgment": {"matches": a_bench["matches"],
                                "all_verified": a_g["all_verified"],
                                "clean": a_g["clean"], "verified_count": len(a_g["verified"]),
                                "round10_missing": a_bench["rounds"][9]["missing"]},
                   "record_file": f"out/groups/{a['group']}-request.json",
                   "judgment_file": f"out/groups/{a['group']}-judgment.json"},
                  {"group": b["group"], "label": b["label"], "http_status": b["status"],
                   "round_trip_ms": b["ms"],
                   "judgment": {"matches": b_bench["matches"],
                                "all_verified": b_g["all_verified"],
                                "clean": b_g["clean"], "verified_count": len(b_g["verified"]),
                                "round10_missing": b_bench["rounds"][9]["missing"],
                                "fewer_lit": b_g["fewer_lit"]},
                   "record_file": f"out/groups/{b['group']}-request.json",
                   "judgment_file": f"out/groups/{b['group']}-judgment.json"},
              ]}
    write_json("07-concurrent-groups.json", record)
    summary["concurrent_groups"] = record


def run_rule_checks(client, summary):
    alpha = json.loads(client.get("api/example/alpha")[1].decode("utf-8"))["wire"]
    rule_results = []

    def rule(name, condition, detail=""):
        ok = bool(condition)
        checks.append({"name": name, "ok": ok, "detail": detail})
        rule_results.append({"name": name, "ok": ok, "detail": detail})

    # R1 后轮读对，先前可见范围内的少亮仍保留轮号。
    resp, _ = client.ok("bench", {"left": alpha, "label": "规则-后读对保留前错", "rounds": [
        {"light": [1, 3], "seen": [2], "scope": [2, 4]},
        {"light": [1, 3], "seen": [2, 4], "scope": [2, 4]},
    ]})
    br = resp["bench"]
    g = br["review"]["groups"][0]
    p4 = next(p for p in g["pins"] if p["pin"] == 4)
    rule("R1 早轮少亮在晚轮读对后仍可查",
         br["rounds"][0]["missing"] == [4] and br["rounds"][1]["matches"] is True
         and p4["status"] == "verified" and p4["seen_rounds"] == [2]
         and p4["miss_rounds"] == [1]
         and g["fewer_lit"] == [{"pin": 4, "rounds": [1]}],
         json.dumps(g["fewer_lit"], ensure_ascii=False))

    # R2 实测列出范围外针，定位到具体矛盾轮（含 tag）。
    resp, _ = client.ok("bench", {"left": alpha, "label": "规则-矛盾定位", "rounds": [
        {"tag": "矛盾轮-A", "light": [1, 3], "seen": [2, 7], "scope": [2]},
    ]})
    br = resp["bench"]
    rule("R2 范围外实测指出矛盾轮号与针号",
         br["rounds"][0]["contradiction"] == [7]
         and br["review"]["contradictions"] == [
             {"round": 1, "tag": "矛盾轮-A", "pins": [7]}],
         json.dumps(br["review"]["contradictions"], ensure_ascii=False))

    # R3 老记录不带 scope，按全可见处理，行为与旧契约一致。
    resp, _ = client.ok("bench", {"left": alpha, "rounds": [
        {"light": [1, 3], "seen": [2]}]})
    r0 = resp["bench"]["rounds"][0]
    rule("R3 老记录按全可见处理",
         r0["scope"] is None and r0["scope_full"] is True
         and r0["missing"] == [4] and r0["extra"] == []
         and r0["not_visible"] == [] and r0["contradiction"] == [],
         json.dumps(r0, ensure_ascii=False))

    # R4 范围越界 / 范围重复 / 候选编号重复 / 候选超 32 均结构化拒收。
    def reject(payload):
        status, result, _ = client.post("bench", payload)
        return status, result
    status, result = reject({"left": alpha, "rounds": [
        {"light": [0], "seen": [0], "scope": [99]}]})
    rule("R4a 可见范围越界拒收 pulse_scope_pin",
         status == 422 and result.get("code") == "pulse_scope_pin", result.get("code"))
    status, result = reject({"left": alpha, "rounds": [
        {"light": [0], "seen": [0], "scope": [0, 0]}]})
    rule("R4b 可见范围重复拒收 pulse_scope_repeat",
         status == 422 and result.get("code") == "pulse_scope_repeat", result.get("code"))
    status, result, _ = client.post("bench-plan", {"left": alpha, "rounds": [
        {"light": [0], "seen": [0], "scope": [0]}],
        "candidates": [{"id": "x", "scope": [0]}, {"id": "x", "scope": [1]}]})
    rule("R4c 候选编号重复拒收 plan_candidate_id_dup",
         status == 422 and result.get("code") == "plan_candidate_id_dup", result.get("code"))
    too_many = [{"id": f"P{i}", "scope": [i % 8]} for i in range(33)]
    status, result, _ = client.post("bench-plan", {"left": alpha, "rounds": [
        {"light": [0], "seen": [0], "scope": [0]}], "candidates": too_many})
    rule("R4d 候选超过 32 项拒收 plan_candidates",
         status == 422 and result.get("code") == "plan_candidates", result.get("code"))

    # R5 最少轮数超过当班剩余时给出无法核清（三表各管一段，需 3 轮，只剩 2）。
    resp, _ = client.ok("bench-plan", {"left": alpha, "remaining": 2, "rounds": [
        {"light": list(range(8)), "seen": [], "scope": [0]}],
        "candidates": [{"id": "x", "scope": [1, 2]}, {"id": "y", "scope": [3, 4]},
                       {"id": "z", "scope": [5, 6, 7]}]})
    p = resp["plan"]
    rule("R5 最少 3 轮超出剩余 2 轮时报本班无法核清",
         p["minimum_rounds"] == 3 and p["within_remaining"] is False
         and p["verdict"] == "本班无法核清", p["verdict"])

    write_json("08-rule-checks.json", {"checks": rule_results})
    check("规则自检全部通过", all(item["ok"] for item in rule_results),
          str([item["name"] for item in rule_results if not item["ok"]]))
    summary["rule_checks"] = rule_results


def write_report(summary):
    lat = summary["latency"]
    plan = summary["plan"]
    hist = summary["history"]
    rc = summary["retest_correct"]
    drop = summary["drop64"]["by_pin_removal"]["plan"]
    drop_t3 = summary["drop64"]["by_table_removal"]["plan"]
    miss = summary["miss64"]
    groups = summary["concurrent_groups"]["groups"]
    basis = rc["pin_basis"]

    lines = []
    a = lines.append
    a("# r007 台架可见范围与补测决策复演报告")
    a("")
    a("> 数据为合成台架记录；全部结论由 `runs/r007/run_r007.py` 对本机真实 HTTP 服务复演产生，"
      "原始请求与判定见 `runs/r007/out/`。")
    a("")
    a("## 一、结论速览")
    a("")
    a(f"1. **历史记录已登记可见范围**：大阶长环（dense，8192 针单长环，输入 `i`→输出 `i+1`）"
      f"前 64 个输入针 `0..63` 点亮，预期输出 `1..64`；八轮每轮 `scope = seen = [1..56]`，"
      f"轮号 1–8 全部保留。")
    a(f"2. **合并证据**：输出 **1–56** 在八轮中均被确实读到（每针 `seen_rounds=[1..8]`），"
      f"判定已验；输出 **57–64** 没有任何一轮的可见范围覆盖，列为**从未覆盖盲区**。"
      f"历史八轮内无少亮、无多亮、无矛盾。")
    a(f"3. **最少补测 = {plan['minimum_rounds']} 轮，编号 "
      f"{'、'.join('`' + s['id'] + '`' for s in plan['selection'])}**："
      f"即探头表二 `T2={{57,58,59,62}}` 与探头表三 `T3={{60,61,63,64}}`；"
      f"恰好等于当班剩余 {REMAINING} 轮，结论：**{plan['verdict']}**。"
      f"（表一 T1 与 T3 组合漏 62；T1 与 T2 组合漏 63、64；任何单表或五张单针表都不能更少。）")
    a(f"4. **八次本机请求 P95（最近秩，n=8，rank=ceil(0.95×8)=8，取升序第八个值）"
      f"= {lat['p95_ms']:.3f} ms，限 200 ms：{'通过' if lat['pass'] else '未通过'}**。"
      f"八次往返样本（ms）：{lat['samples_ms']}")
    a("5. **按建议提交实测后**：第 9 轮（T2）读到 `57,58,59,62`，第 10 轮（T3）读到 `60,61,63,64`；"
      f"合并复核 **64 针全部有实测依据**（`all_verified=true`，无盲区、无差异）。逐针依据见下表与 "
      f"`out/pin-basis.json`。计划覆盖在实测返回前不计验过，本流程中两次补测均以真实 `bench` 提交为准。")
    a(f"6. **从候选表去掉针 64 后**：按从各表覆盖中剔除 64 理解，没有任何候选表覆盖 64，"
      f"`feasible=false`、`missing_pins=[64]`，结论 **{drop['verdict']}**；"
      f"若理解为撤下唯一含 64 的整张 T3 表，则 `missing_pins={drop_t3['missing_pins']}`，"
      f"同样 **{drop_t3['verdict']}**（证据 `out/05-drop64-plan.json`、`out/05b-drop-table-T3.json`）。")
    a(f"7. **保留 64 在 T3 表但第 10 轮实测少读 64**：该轮 `scope={miss['scope']}`、"
      f"`seen=[60,61,63]`；64 位于可见范围内，故 `missing={miss['round_missing']}` 属**确少**，"
      f"`contradiction={miss['round_contradiction']}`；该轮 `not_visible` 为 T3 表外的 "
      f"{len(miss['round_not_visible'])} 个预期针（由第 1–9 轮的覆盖承担，不计本轮缺失）。"
      f"合并复核中 64 为 `fewer_lit`，`miss_rounds=[10]`，仍未验过。")
    a("8. **两组同时提交**：甲组（全对补测）与乙组（少读 64）经 Barrier 同时发往同一本机服务，"
      "各自的请求记录与判定分别落盘于 `out/groups/`，判定互不串扰（甲组 64 针全验；乙组第 10 轮少 64）。")
    a("")
    a("## 二、候选探头表与覆盖")
    a("")
    a("| 编号 | 可见范围（输出针） | 覆盖的盲区 57–64 | 是否入选 |")
    a("|---|---|---|---|")
    selected = {s["id"] for s in plan["selection"]}
    for c in json.loads((OUT / "candidates.json").read_text(encoding="utf-8"))["candidates"]:
        covers = [p for p in c["scope"] if 57 <= p <= 64]
        a(f"| `{c['id']}` | {','.join(map(str, c['scope']))} | {','.join(map(str, covers))} | "
          f"{'✅ 建议' if c['id'] in selected else '—'} |")
    a("")
    a("精确集合覆盖由 `boreline/benchplan.py` 分支限界求解（按最少表数；等优取编号字典序最小），"
      "不是贪心近似。")
    a("")
    a("## 三、八次请求往返时延（最近秩 P95）")
    a("")
    a("| # | 往返 ms |")
    a("|---|---|")
    for i, ms in enumerate(lat["samples_ms"], 1):
        a(f"| {i} | {ms:.3f} |")
    a("")
    a(f"升序：{[round(x, 3) for x in lat['sorted_ms']]}；最近秩第 {lat['rank']} 个值 "
      f"**P95 = {lat['p95_ms']:.3f} ms**，门槛 200 ms，"
      f"**{'满足' if lat['pass'] else '不满足'}**。八次请求载荷相同：同一份 dense 记录"
      f"（含 Base64 字片与八轮 scope）与全部 8 张候选表，端点 `POST /boreline/api/bench-plan`。")
    a("")
    a("## 四、补测实测后逐针依据（第 4 阶段，全对提交）")
    a("")
    status_text = {"verified": "已验", "fewer_lit": "少亮", "never_covered": "从未覆盖"}
    a("| 输出针 | 判定 | 覆盖轮 | 确实读对轮 | 少亮轮 |")
    a("|---|---|---|---|---|")
    for p in basis:
        a(f"| {p['pin']} | {status_text.get(p['status'], p['status'])} "
          f"| {','.join(map(str, p['coverage_rounds']))} "
          f"| {','.join(map(str, p['seen_rounds']))} | "
          f"{','.join(map(str, p['miss_rounds'])) or '—'} |")
    a("")
    a("## 五、规则自检（真实 HTTP）")
    a("")
    a("| 检查 | 结果 | 证据 |")
    a("|---|---|---|")
    for c in summary["rule_checks"]:
        a(f"| {c['name']} | {'通过' if c['ok'] else '失败'} | {c['detail']} |")
    a("")
    a("## 六、并发两组的独立记录")
    a("")
    for g in groups:
        j = g["judgment"]
        a(f"- **{g['group']}**（{g['label']}）：HTTP {g['http_status']}，往返 {g['round_trip_ms']} ms；"
          f"all_verified={j['all_verified']}，clean={j['clean']}，已验 {j['verified_count']} 针，"
          f"第 10 轮 missing={j['round10_missing']}。")
        a(f"  - 记录：`{g['record_file']}`")
        a(f"  - 判定：`{g['judgment_file']}`")
    a("")
    a("## 七、实现与复演")
    a("")
    a("- 核心：`boreline/pulse.py`（每轮 `scope/tag`、逐轮少亮/多亮/范围外/矛盾、跨轮合并复核 `review`，"
      "无 scope 老记录按全可见）。")
    a("- 规划：`boreline/benchplan.py`（候选校验、精确最小集合覆盖、剩余轮数门槛与结论）。")
    a("- 接口：`POST /boreline/api/bench` 扩展；新增 `POST /boreline/api/bench-plan`；"
      "契约见 `docs/wire.md`；网页工位「分轮点亮」新增可见范围输入与「补测选表」表单。")
    a("- 机器可读结论：`out/answer.json`；完整逐请求证据：`out/` 下编号 JSON 与 `out/groups/`。")
    a("- 复演命令：")
    a("")
    a("```bash")
    a("python3 -m compileall -q boreline")
    a("python3 -m boreline.walkthrough            # 含 bench 可见范围/规划新断言，全部 10 个流程")
    a("python3 runs/r007/run_r007.py              # 本报告与 out/ 全部证据")
    a("```")
    a("")
    (HERE / "REPORT.md").write_text("\n".join(lines) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
