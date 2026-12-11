"""两代编解码维护复演：兼容性矩阵、写片规则事故演练、四路 96 次并发核验登记。

本模块是“整理两代编解码维护界面”的可运行验收，全部走真实本机 HTTP：

* ``compatibility`` — 同义两代折列夹具（alpha 环列 / alpha-flat 直列）、
  大阶长环（dense，8192 针单环）与有效尾签下的坏片（inner/integer/order）
  复演兼容性，并核对换代字节往返与字片柜精确取回。
* ``drill`` — 临时把第 2 代（环列）写片规则换成“误改”版本：它产出的字片
  外封、尾签 CRC、内层结构、针位数全部合法，接线却与目标不同。制片入口的
  复读接线闸门必须以 ``wiring_roundtrip`` 结构化拦下；第 1 代直列在此期间
  照常制片、收取与复读，还原后环列也恢复 golden 字节。
* ``stress`` — 正常版本下 4 路并发交错核验与登记 96 项，混用大阶长环、
  正常同义折列片、短尾与内层坏片；逐请求往返 P95 不得超过 150 ms，
  拒绝码/坐标/成功摘要/可取回原件与整理前 golden
  （``boreline/maintenance_golden.json``，捕获自初始提交）逐项一致。

命令::

    python3 -m boreline.maintenance                 # 三项全跑
    python3 -m boreline.maintenance compatibility
    python3 -m boreline.maintenance drill
    python3 -m boreline.maintenance stress
"""

from argparse import ArgumentParser
import base64
import hashlib
import json
import math
from pathlib import Path
import time
from tempfile import TemporaryDirectory
from threading import Barrier, Lock, Thread
from queue import Queue

from . import editions
from .codec import verify
from .frame import open_frame, seal
from .model import Wiring
from .sparse import write_sparse
from .walkthrough import Client, workbench

GOLDEN_PATH = Path(__file__).with_name("maintenance_golden.json")
LATENCY_LIMIT_MS = 150.0
ITEMS = 96
LANES = 4

# 压测语料：(报告族键, 内置样片键)，96 项按 i % 4 等比交错
CORPUS = [("long", "dense"), ("syn", "alpha"), ("short", "short"), ("inner", "inner")]
ALPHA_PINS = [1, 2, 0, 4, 3, 5, 6, 7]
# 事故片的合法接线：在 alpha 基础上把两个直通针 5/6 的输出边互换，
# 得到仍为双射的 [1,2,0,4,3,6,5,7]（环 [0,1,2]、[3,4]、[5,6]）。
MUTANT_PINS = [1, 2, 0, 4, 3, 6, 5, 7]


class Checks:
    """收集式断言：一次复演跑完所有核对，最后统一判定 ok 并给出证据。"""

    def __init__(self):
        self.items = []
        self.failures = []

    def expect(self, label, actual, wanted):
        ok = actual == wanted
        self.items.append({"check": label, "ok": ok, "actual": _jsonable(actual),
                           "wanted": _jsonable(wanted)})
        if not ok:
            self.failures.append({"check": label, "actual": _jsonable(actual),
                                  "wanted": _jsonable(wanted)})
        return ok

    def true(self, label, condition, detail=None):
        return self.expect(label, bool(condition), True) if detail is None else \
            self.expect(label, {"condition": bool(condition), "detail": _jsonable(detail)},
                       {"condition": True, "detail": _jsonable(detail)})

    @property
    def ok(self):
        return not self.failures


def _jsonable(value):
    try:
        json.dumps(value, ensure_ascii=False)
        return value
    except (TypeError, ValueError):
        return repr(value)


def b64_sha256(wire_b64):
    raw = base64.b64decode(wire_b64, validate=True)
    return hashlib.sha256(raw).hexdigest(), len(raw)


def percentile_ms(values_ms, percent):
    """Nearest-rank percentile; inputs are already in milliseconds."""
    ordered = sorted(values_ms)
    rank = max(1, math.ceil(percent * len(ordered)))
    return round(ordered[rank - 1], 3)


def timed_call(client: Client, action, data=None):
    started = time.perf_counter()
    status, body = client.call(action, data)
    return status, body, (time.perf_counter() - started) * 1000


def load_golden():
    return json.loads(GOLDEN_PATH.read_text(encoding="utf-8"))


# ---------------------------------------------------------------------------
# 1. 兼容性复演：同义两代折列、大阶长环、有效尾签下的坏片
# ---------------------------------------------------------------------------

def run_compatibility():
    checks = Checks()
    evidence = {"title": "同义两代折列夹具 · 大阶长环 · 有效尾签坏片 兼容性复演"}
    with TemporaryDirectory(prefix="boreline-compat-") as directory:
        cabinet = Path(directory) / "cabinet.sqlite3"
        with workbench(cabinet) as client:
            alpha2_wire = client.wire("alpha")        # 折列夹具 · 环列第二代
            alpha1_wire = client.wire("alpha-flat")   # 折列夹具 · 直列第一代
            dense_wire = client.wire("dense")         # 大阶长环 8192
            sparse_wire = client.wire("sparse")       # 大阶疏环 8192
            bad_wires = {key: client.wire(key) for key in ("inner", "integer", "order")}

            a2 = client.ok("inspect", {"left": alpha2_wire})["artifact"]
            a1 = client.ok("inspect", {"left": alpha1_wire})["artifact"]
            evidence["folded_pair"] = {"ring_v2": a2, "flat_v1": a1}
            checks.expect("两代折列接线摘要相同", a1["identity"], a2["identity"])
            checks.true("两代折列原件摘要不同", a1["receipt"] != a2["receipt"])
            checks.expect("环列 23 字节", a2["bytes"], 23)
            checks.expect("直列 31 字节", a1["bytes"], 31)

            comparison = client.ok("compare", {"left": alpha2_wire, "right": alpha1_wire})["comparison"]
            checks.expect("跨代对照：原件异、接线同、无相对环", comparison,
                          {"same_bytes": False, "same_wiring": True, "rings": [], "moved": 0})

            # 换代双向字节往返：recode 到另一代必须逐字节回到内置同义片
            to_v1 = client.ok("recode", {"left": alpha2_wire, "version": 1})
            checks.expect("环列→直列 得到 alpha-flat 原字节", to_v1["wire"], alpha1_wire)
            checks.expect("换代保持接线摘要", to_v1["artifact"]["identity"], a2["identity"])
            to_v2 = client.ok("recode", {"left": alpha1_wire, "version": 2})
            checks.expect("直列→环列 得到 alpha 原字节", to_v2["wire"], alpha2_wire)

            # 制片入口两代都可独立产出同一接线
            mint2 = client.ok("mint", {"pins": ALPHA_PINS, "version": 2})
            mint1 = client.ok("mint", {"pins": ALPHA_PINS, "version": 1})
            checks.expect("制片 version=2 复现环列折列片", mint2["wire"], alpha2_wire)
            checks.expect("制片 version=1 复现直列折列片", mint1["wire"], alpha1_wire)

            # 大阶长环：8192 针一个大环，二代约 16 KB；换直列恰为 16399 字节且身份不变
            dense = client.ok("inspect", {"left": dense_wire})["artifact"]
            evidence["large_long_ring"] = dense
            checks.expect("大阶长环针位数", dense["width"], 8192)
            checks.expect("大阶长环二代字节数", dense["bytes"], 16274)
            dense_flat = client.ok("recode", {"left": dense_wire, "version": 1})
            checks.expect("大阶长环换直列字节数", dense_flat["artifact"]["bytes"], 16399)
            checks.expect("大阶长环换代接线身份不变", dense_flat["artifact"]["identity"], dense["identity"])
            back = client.ok("recode", {"left": dense_flat["wire"], "version": 2})
            checks.expect("大阶长环直列→环列逐字节往返", back["wire"], dense_wire)

            sparse = client.ok("inspect", {"left": sparse_wire})["artifact"]
            sparse_flat = client.ok("recode", {"left": sparse_wire, "version": 1})
            checks.expect("大阶疏环二代字节数", sparse["bytes"], 24)
            checks.expect("大阶疏环换直列身份不变", sparse_flat["artifact"]["identity"], sparse["identity"])
            checks.expect("大阶疏环换代后逐字节往返",
                          client.ok("recode", {"left": sparse_flat["wire"], "version": 2})["wire"],
                          sparse_wire)

            # 有效尾签下的坏片：open_frame 必须先放行 CRC，内层才给出既有代码与坐标
            expected_bad = {"inner": ("duplicate_pin", 15),
                            "integer": ("inner_short", 15),
                            "order": ("ring_order", 14)}
            bad_evidence = {}
            for key, (code, offset) in expected_bad.items():
                raw = base64.b64decode(bad_wires[key], validate=True)
                envelope = open_frame(raw)
                checks.expect(f"{key} 外封与尾签有效（CRC 通过）", envelope.version, 2)
                status, body = client.call("inspect", {"left": bad_wires[key]})
                checks.expect(f"{key} HTTP 422", status, 422)
                checks.expect(f"{key} 拒绝码", body.get("code"), code)
                checks.expect(f"{key} 拒收坐标", body.get("offset"), offset)
                bad_evidence[key] = {"code": body.get("code"), "offset": body.get("offset"),
                                     "message": body.get("message")}
            evidence["valid_trailer_bad_inner"] = bad_evidence

            # 同义两代可各自入柜，按原件摘要取回的必须是各自确切字节
            shelved_v2 = client.ok("shelve", {"left": alpha2_wire})["stored"]
            shelved_v1 = client.ok("shelve", {"left": alpha1_wire})["stored"]
            checks.expect("两代入柜接线摘要相同", shelved_v1["identity"], shelved_v2["identity"])
            checks.expect("两代入柜原件回执不同", shelved_v1["receipt"] != shelved_v2["receipt"], True)
            fetch_v2 = client.ok("fetch", {"receipt": shelved_v2["receipt"]})["wire"]
            fetch_v1 = client.ok("fetch", {"receipt": shelved_v1["receipt"]})["wire"]
            checks.expect("柜内取回环列确切字节", fetch_v2, alpha2_wire)
            checks.expect("柜内取回直列确切字节", fetch_v1, alpha1_wire)
            evidence["cabinet"] = {"ring_receipt": shelved_v2["receipt"],
                                  "flat_receipt": shelved_v1["receipt"]}

    return {"ok": checks.ok, "evidence": evidence, "checks": checks.items,
            "failures": checks.failures}


# ---------------------------------------------------------------------------
# 2. 维护演练：环列写片规则误改 → 合法外壳下的异接线出片必须被拦
# ---------------------------------------------------------------------------

def faulty_ring_writer(wiring: Wiring) -> bytes:
    """演练故障注入：模拟第 2 代环列写片规则的一次错误维护。

    误改把目标接线中两个直通针的输出边互换；写出过程仍走规范环列编码，
    所以载荷满足最短整数、环长/环序/互斥/耗尽全部规则，经正常封帧后
    外封尺寸与 CRC 尾签也都合法——唯一问题是复读接线不同于目标。
    """
    wrong = list(wiring.destinations)
    wrong[5], wrong[6] = wrong[6], wrong[5]
    return write_sparse(Wiring.checked(tuple(wrong)))


def run_drill():
    checks = Checks()
    evidence = {"title": "维护演练：环列写片规则误产出异接线字片，出片被复读闸门拦下"}
    intended = Wiring.checked(ALPHA_PINS)
    mutant_wiring = Wiring.checked(MUTANT_PINS)
    mutant_payload = faulty_ring_writer(intended)
    mutant_raw = seal(2, intended.width, mutant_payload)
    mutant_b64 = base64.b64encode(mutant_raw).decode("ascii")
    mutant_verified = verify(mutant_raw)

    evidence["mutant_film"] = {
        "bytes": len(mutant_raw),
        "receipt": mutant_verified.receipt,
        "identity": mutant_verified.wiring.identity,
        "intended_identity": intended.identity,
        "decoded_pins": list(mutant_verified.wiring.destinations),
        "legal_envelope_and_crc": True,
        "wiring_differs_from_target": mutant_verified.wiring != intended,
    }
    checks.expect("事故片接线确实不同于目标", mutant_verified.wiring != intended, True)
    checks.expect("事故片自身是合法双射", list(mutant_verified.wiring.destinations), MUTANT_PINS)

    with TemporaryDirectory(prefix="boreline-drill-") as directory:
        cabinet = Path(directory) / "cabinet.sqlite3"
        with workbench(cabinet) as client:
            alpha_ring_wire = client.wire("alpha")
            alpha_flat_wire = client.wire("alpha-flat")

            # 事故字节若作为“收到的原件”送检：核验应照常接受它（它确实是一张
            # 合法的异接线字片）——核验口径只认字节与接线，不认识制片意图。
            status, body, _ = timed_call(client, "inspect", {"left": mutant_b64})
            checks.expect("事故片作为来片可被核验（外壳/内层全合法）", status, 200)
            checks.expect("来片核验给出事故片自己的接线摘要",
                          body.get("artifact", {}).get("identity"), mutant_wiring.identity)
            evidence["mutant_as_received"] = {"status": status, "artifact": body.get("artifact")}

            # 注入被误改的环列写片规则，走真实 HTTP 制片入口
            with editions.replace_encoder(2, faulty_ring_writer):
                blocked_status, blocked, blocked_ms = timed_call(
                    client, "mint", {"pins": ALPHA_PINS, "version": 2})
                evidence["blocked_ring_mint"] = {"status": blocked_status, "response": blocked,
                                                 "roundtrip_ms": round(blocked_ms, 3)}
                checks.expect("误改环列规则制片被 HTTP 422 拦下", blocked_status, 422)
                checks.expect("拦截码为 wiring_roundtrip", blocked.get("code"), "wiring_roundtrip")
                checks.expect("拦截响应是结构化拒绝", blocked.get("ok"), False)
                checks.true("拦截响应不返回任何 wire", "wire" not in blocked and "artifact" not in blocked)

                # 同一闸门也保护换版：用正确环列片换第 2 代时同样拦截
                recode_status, recode_blocked, _ = timed_call(
                    client, "recode", {"left": alpha_ring_wire, "version": 2})
                checks.expect("误改期间环列换版同样被拦", recode_status, 422)
                checks.expect("换版拦截码一致", recode_blocked.get("code"), "wiring_roundtrip")

                # 第 1 代直列不受单代维护事故影响：照常制片且字节仍为 golden
                flat_status, flat_mint, flat_ms = timed_call(
                    client, "mint", {"pins": ALPHA_PINS, "version": 1})
                evidence["dense_during_incident"] = {
                    "status": flat_status, "bytes": flat_mint.get("artifact", {}).get("bytes"),
                    "roundtrip_ms": round(flat_ms, 3)}
                checks.expect("事故期间直列制片仍 200", flat_status, 200)
                checks.expect("事故期间直列产出仍为 alpha-flat 原字节",
                              flat_mint.get("wire"), alpha_flat_wire)
                flat_inspect = client.ok("inspect", {"left": alpha_flat_wire})["artifact"]
                checks.expect("事故期间直列照常收取且接线身份不变",
                              flat_inspect["identity"], intended.identity)

            # 还原正确环列写片规则后，环列制片/换版立即恢复 golden 字节
            recovered = client.ok("mint", {"pins": ALPHA_PINS, "version": 2})
            checks.expect("规则还原后环列制片复现 alpha 原字节", recovered["wire"], alpha_ring_wire)
            recode_back = client.ok("recode", {"left": alpha_flat_wire, "version": 2})
            checks.expect("规则还原后直列→环列复读一致", recode_back["wire"], alpha_ring_wire)
            checks.expect("演练柜未写入任何事故/拦截件",
                          client.ok("cabinet")["recent"], [])
            evidence["recovered"] = {"ring_wire_receipt": recovered["artifact"]["receipt"],
                                     "cabinet_recent": 0}

    return {"ok": checks.ok, "evidence": evidence, "checks": checks.items,
            "failures": checks.failures}


# ---------------------------------------------------------------------------
# 3. 四路并发交错核验和登记 96 次 + P95 与 golden 一致性
# ---------------------------------------------------------------------------

def _run_lanes(client: Client, wires: dict[str, str]):
    queue: Queue[int] = Queue()
    for index in range(ITEMS):
        queue.put(index)
    records = []
    lock = Lock()
    barrier = Barrier(LANES)

    def worker():
        barrier.wait()
        while True:
            try:
                index = queue.get_nowait()
            except Exception:
                return
            family = CORPUS[index % len(CORPUS)][0]
            wire = wires[family]
            inspect_status, inspect_body, inspect_ms = timed_call(client, "inspect", {"left": wire})
            shelve_status, shelve_body, shelve_ms = timed_call(client, "shelve", {"left": wire})
            with lock:
                records.append({"i": index, "family": family,
                                "inspect_status": inspect_status, "inspect_body": inspect_body,
                                "shelve_status": shelve_status, "shelve_body": shelve_body,
                                "inspect_ms": inspect_ms, "shelve_ms": shelve_ms})

    threads = [Thread(target=worker, name=f"maint-lane-{lane}") for lane in range(LANES)]
    started = time.perf_counter()
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    elapsed = time.perf_counter() - started
    records.sort(key=lambda record: record["i"])
    return records, elapsed


def run_stress(golden: dict | None = None):
    golden = golden or load_golden()
    checks = Checks()
    evidence = {"title": "正常版本 · 四路并发交错核验和登记 96 次",
                "items": ITEMS, "lanes": LANES, "corpus": [family for family, _ in CORPUS]}

    with TemporaryDirectory(prefix="boreline-stress-") as directory:
        cabinet = Path(directory) / "cabinet.sqlite3"
        with workbench(cabinet) as client:
            wires = {family: client.wire(example) for family, example in CORPUS}
            for family, _ in CORPUS:
                sha, size = b64_sha256(wires[family])
                golden_family = golden["families"][family]
                checks.expect(f"语料 {family} 字节身份与整理前一致",
                              {"sha256": sha, "bytes": size},
                              {"sha256": golden_family["wire_sha256"],
                               "bytes": golden_family["wire_bytes"]})

            records, elapsed = _run_lanes(client, wires)
            checks.expect("完成 96 个交错项", len(records), ITEMS)

            all_call_ms, composite_ms = [], []
            created_by_receipt: dict[str, int] = {}
            for record in records:
                index, family = record["i"], record["family"]
                golden_family = golden["families"][family]
                all_call_ms.extend((record["inspect_ms"], record["shelve_ms"]))
                composite_ms.append(record["inspect_ms"] + record["shelve_ms"])

                # 核验：成功片逐字段比对 artifact；坏片整份公开拒绝体（码+坐标+中文）一致
                if golden_family["inspect_status"] == 200:
                    checks.expect(f"#{index:02d} {family} inspect 状态",
                                  record["inspect_status"], 200)
                    checks.expect(f"#{index:02d} {family} inspect 摘要与整理前一致",
                                  record["inspect_body"].get("artifact"),
                                  golden_family["inspect"]["artifact"])
                else:
                    checks.expect(f"#{index:02d} {family} inspect 拒绝与整理前一致",
                                  record["inspect_body"], golden_family["inspect"])
                    checks.expect(f"#{index:02d} {family} inspect HTTP 状态",
                                  record["inspect_status"], golden_family["inspect_status"])

                # 登记：拒绝片同样整份比对；成功片比对除并发 created 标志外的全部回执字段，
                # 并统计每个原件恰好一次 created=true（幂等登记）。
                if golden_family["shelve_status"] == 200:
                    checks.expect(f"#{index:02d} {family} shelve 状态",
                                  record["shelve_status"], 200)
                    stored = dict(record["shelve_body"].get("stored", {}))
                    golden_stored = dict(golden_family["shelve"]["stored"])
                    created = stored.pop("created", None)
                    golden_stored.pop("created", None)
                    checks.expect(f"#{index:02d} {family} shelve 回执与整理前一致",
                                  stored, golden_stored)
                    receipt = stored["receipt"]
                    created_by_receipt[receipt] = created_by_receipt.get(receipt, 0) + (1 if created else 0)
                else:
                    checks.expect(f"#{index:02d} {family} shelve 拒绝与整理前一致",
                                  record["shelve_body"], golden_family["shelve"])
                    checks.expect(f"#{index:02d} {family} shelve HTTP 状态",
                                  record["shelve_status"], golden_family["shelve_status"])

            evidence["idempotent_created_counts"] = created_by_receipt
            checks.expect("每个原件在并发登记下恰好新登记一次",
                          created_by_receipt,
                          {golden["families"][f]["shelve"]["stored"]["receipt"]: 1
                           for f in ("long", "syn")})

            latency = {
                "calls": len(all_call_ms),
                "elapsed_s": round(elapsed, 4),
                "p50_ms": percentile_ms(all_call_ms, 0.50),
                "p95_ms": percentile_ms(all_call_ms, 0.95),
                "p99_ms": percentile_ms(all_call_ms, 0.99),
                "max_ms": round(max(all_call_ms), 3),
                "mean_ms": round(sum(all_call_ms) / len(all_call_ms), 3),
                "composite_p95_ms": percentile_ms(composite_ms, 0.95),
                "limit_ms": LATENCY_LIMIT_MS,
            }
            evidence["latency"] = latency
            checks.true("本机单次 HTTP 往返 P95 ≤ 150 ms",
                        latency["p95_ms"] <= LATENCY_LIMIT_MS,
                        {"p95_ms": latency["p95_ms"], "limit_ms": LATENCY_LIMIT_MS})
            checks.true("每个核验+登记交错项复合往返 P95 ≤ 150 ms",
                        latency["composite_p95_ms"] <= LATENCY_LIMIT_MS,
                        {"composite_p95_ms": latency["composite_p95_ms"],
                         "limit_ms": LATENCY_LIMIT_MS})

            receipts = sorted(created_by_receipt)
            same_server_fetch = {}
            for receipt in receipts:
                status, body = client.call("fetch", {"receipt": receipt})
                sha, size = b64_sha256(body["wire"])
                same_server_fetch[receipt] = {"status": status, "sha256": sha, "bytes": size}
                checks.expect(f"运行内取回 {receipt[:12]} 字节与整理前一致",
                              {"status": status, "sha256": sha, "bytes": size},
                              {"status": 200,
                               "sha256": golden["restart_fetch"][receipt]["wire_sha256"],
                               "bytes": golden["restart_fetch"][receipt]["wire_bytes"]})

        # 重开同一字片柜（新服务实例），核对跨重启可取回的确切原件
        restart_fetch = {}
        with workbench(cabinet) as reopened:
            recent = reopened.ok("cabinet")["recent"]
            for receipt in receipts:
                status, body = reopened.call("fetch", {"receipt": receipt})
                sha, size = b64_sha256(body["wire"])
                restart_fetch[receipt] = {"status": status, "sha256": sha, "bytes": size}
                checks.expect(f"重启后取回 {receipt[:12]} 字节身份一致",
                              {"status": status, "sha256": sha, "bytes": size},
                              {"status": 200,
                               "sha256": golden["restart_fetch"][receipt]["wire_sha256"],
                               "bytes": golden["restart_fetch"][receipt]["wire_bytes"]})
        evidence["restart_cabinet"] = {"recent_count": len(recent), "fetch": restart_fetch}
        checks.expect("重启后最近件恰为两个同义语料原件", len(recent), 2)

    return {"ok": checks.ok, "evidence": evidence, "checks": checks.items,
            "failures": checks.failures}


def run_all():
    """供 walkthrough `maintain` 子命令与文档入口复用的完整维护复演。"""
    return {"compatibility": run_compatibility(),
            "drill": run_drill(),
            "stress": run_stress()}


def main(argv=None):
    parser = ArgumentParser(description="孔列两代编解码维护复演（兼容性 / 事故演练 / 并发压测）。")
    parser.add_argument("suite", nargs="?", choices=("compatibility", "drill", "stress", "all"),
                        default="all", help="复演项，默认全部执行。")
    args = parser.parse_args(argv)
    if args.suite == "all":
        reports = run_all()
        ok = all(report["ok"] for report in reports.values())
        payload = {"suite": "all", "ok": ok, "reports": reports}
    else:
        runners = {"compatibility": run_compatibility, "drill": run_drill, "stress": run_stress}
        report = runners[args.suite]()
        ok = report["ok"]
        payload = {"suite": args.suite, "ok": ok, "report": report}
    print(json.dumps(payload, ensure_ascii=False, indent=2))
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
