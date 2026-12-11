"""Versioned feedback compatibility replay and field handling card.

Every claim in docs/handoff.md is checked here against a real local HTTP
service and an isolated cabinet. Run:

    python3 -m boreline.handoff            # verify, print JSON summary
    python3 -m boreline.handoff --write    # regenerate docs/handoff-records.md
    python3 -m boreline.handoff --check    # fail if the generated doc is stale

All synthetic requests together must finish within five seconds; every
individual request also carries the client's five second socket timeout.
"""

from argparse import ArgumentParser
from base64 import b64decode, b64encode
from hashlib import sha256
from pathlib import Path
from struct import pack
from tempfile import TemporaryDirectory
from time import monotonic
from zlib import crc32
import json
import sys

from .compat import (COORDINATES, DISPOSITIONS, GUIDE, HEADER_CODES, INNER_CODES,
                     REGISTRY, STABLE_FIELDS, status_for)
from .examples import example
from .frame import HEADER, MAGIC, seal
from .limits import MAX_FRAME
from .walkthrough import workbench


DUAL_ACTIONS = frozenset({"cascade", "compare"})


def entry_hint(code, slot, action, offset):
    """Next step using only response fields; no message parsing."""
    row = REGISTRY[code]
    if action in DUAL_ACTIONS and slot in ("left", "right") and \
            row["stage"] in ("envelope", "inner"):
        # In a two-card request the failing slot tells us which card to check.
        return DISPOSITIONS["other_right" if slot == "right" else "other_left"]
    if code == "frame_limit" and offset == MAX_FRAME:
        # Received bytes already exceed the limit: resending cannot repair it.
        return DISPOSITIONS["remake"]
    return DISPOSITIONS[row["disposition"]]


def coordinate_of(code, offset, raw):
    """Classify a refusal coordinate and check it against the received bytes."""
    length = len(raw)
    if offset is None:
        return {"kind": "none", "valid": True, "detail": COORDINATES["none"]}
    if code in HEADER_CODES:
        kind, valid = "header", 0 <= offset < HEADER.size
    elif code == "frame_short":
        kind, valid = "received_end", offset == length
    elif code == "frame_size":
        if offset == length:
            kind, valid = "received_end", True
        else:
            kind, valid = "declared_end", 0 <= offset < length
    elif code == "frame_limit":
        kind, valid = "limit", offset in (7, MAX_FRAME)
    elif code == "crc":
        kind, valid = "trailer", length >= 4 and offset == length - 4
    elif code in INNER_CODES:
        kind, valid = "payload", HEADER.size <= offset <= length - 4
    else:
        kind, valid = "none", True
    return {"kind": kind, "valid": bool(valid), "detail": COORDINATES[kind]}


class Evidence:
    def __init__(self, client):
        self.client = client
        self.records = []
        self.times = []
        self.started = monotonic()

    def call(self, action, data=None):
        status, body = self.client.call(action, data)
        self.times.append(monotonic())
        return status, body

    def record(self, ident, fixture, action, slot, status, body, raw=None):
        code = "ok" if body.get("ok") else body.get("code")
        summary = body.get("artifact") or body.get("stored") or {}
        if body.get("ok"):
            coordinate = {"kind": "none", "valid": True, "detail": COORDINATES["none"]}
            disposition = "可签收" if action in (
                "inspect", "cascade", "reverse", "recode") else "已取证"
            next_step = "整片核验成功才可签收；不凭尾签单独签收"
        else:
            coordinate = coordinate_of(code, body.get("offset"), raw)
            label, text = entry_hint(code, body.get("slot"), action, body.get("offset"))
            disposition, next_step = label, text
            if status != status_for(code):
                raise RuntimeError(f"{ident}: HTTP {status} 与兼容表 {status_for(code)} 不符")
        row = {
            "id": ident,
            "fixture": fixture,
            "action": action,
            "input_slot": slot,
            "http_status": status,
            "code": code,
            "offset": body.get("offset"),
            "response_slot": body.get("slot"),
            "coordinate": coordinate,
            "disposition": disposition,
            "next_step": next_step,
            "receipt": summary.get("receipt"),
            "identity": summary.get("identity"),
            "version": summary.get("version"),
            "width": summary.get("width"),
            "bytes": len(raw) if raw is not None else summary.get("bytes"),
            "original_retrievable": None,
        }
        self.records.append(row)
        return body

    def by_id(self, ident):
        return next(row for row in self.records if row["id"] == ident)


def b64(raw):
    return b64encode(raw).decode("ascii")


def make_fixtures():
    folded = example("alpha")
    bad_tail = bytearray(folded)
    bad_tail[-1] ^= 1
    repeated = example("inner")
    repaired = repeated[:-4] + pack(">I", crc32(repeated[:-4]))
    return {
        "folded": folded,
        "folded_flat": example("alpha-flat"),
        "counterpart": example("beta"),
        "short_tail": example("short"),
        "bad_tail": bytes(bad_tail),
        "truncated_integer": example("integer"),
        "repeated_ring_pin": repeated,
        "bad_order": example("order"),
        "bad_magic": example("magic"),
        "short_header": folded[:5],
        "bad_version": seal(3, 8, b"\x00\x08\x00\x01\x02\x03\x04"),
        "zero_width": seal(2, 0, b"\x00"),
        "limit_declared": MAGIC + pack(">BHI", 2, 8, MAX_FRAME),
        "limit_actual": MAGIC + pack(">BHI", 2, 8, 0) + bytes(MAX_FRAME),
        "empty_ring_payload": seal(2, 8, b""),
        "repaired_tail_only": repaired,
        "other_width": example("sparse"),
        "valid_repaired": bytes(bad_tail[:-4] + pack(">I", crc32(bad_tail[:-4]))),
    }


def run(client):
    ev = Evidence(client)

    status, cabinet = ev.call("cabinet")
    expect((status, cabinet["recent"]), (200, []), "空柜起始")

    fx = make_fixtures()
    named = {
        "folded": "折列夹具 alpha",
        "folded_flat": "折列夹具 alpha 直列",
        "counterpart": "交列夹具 beta",
        "short_tail": "短尾 short",
        "bad_tail": "折列夹具·尾签翻转",
        "truncated_integer": "尾签有效·整数截断 integer",
        "repeated_ring_pin": "尾签有效·环内重复 inner",
        "bad_order": "尾签有效·环序不符 order",
        "bad_magic": "坏外封标记 magic",
        "short_header": "alpha 前 5 字节",
        "bad_version": "代号 3·本机合成",
        "zero_width": "0 针·本机合成",
        "limit_declared": "声明 128 KiB·本机合成",
        "limit_actual": "实收超 128 KiB·本机合成",
        "empty_ring_payload": "尾签有效·载荷为空",
        "repaired_tail_only": "inner·仅重算尾签",
        "other_width": "大阶疏环 sparse",
        "valid_repaired": "alpha·尾签翻转后重算",
    }
    wires = {key: b64(raw) for key, raw in fx.items()}

    def call(ident, key, action, data, slot="left", raw=None):
        status, body = ev.call(action, data)
        ev.record(ident, named[key], action, slot, status, body,
                  fx[key] if raw is None else raw)
        return status, body

    # Baselines: same wiring, two representations, and a different fixture.
    call("R01", "folded", "inspect", {"left": wires["folded"]})
    call("R02", "folded_flat", "inspect", {"left": wires["folded_flat"]})
    call("R03", "counterpart", "inspect", {"left": wires["counterpart"]})

    # Envelope and tail signature.
    call("R04", "short_tail", "inspect", {"left": wires["short_tail"]})
    call("R05", "bad_tail", "inspect", {"left": wires["bad_tail"]})
    call("R06", "bad_magic", "inspect", {"left": wires["bad_magic"]})
    call("R10", "short_header", "inspect", {"left": wires["short_header"]})
    call("R11", "bad_version", "inspect", {"left": wires["bad_version"]})
    call("R12", "limit_declared", "inspect", {"left": wires["limit_declared"]})

    # Inner faults under a valid tail signature.
    call("R07", "repeated_ring_pin", "inspect", {"left": wires["repeated_ring_pin"]})
    call("R08", "truncated_integer", "inspect", {"left": wires["truncated_integer"]})
    call("R09", "bad_order", "inspect", {"left": wires["bad_order"]})

    # A trimmed inner payload keeps a valid tail but drops the ring payload.
    short_payload = seal(2, 8, b"")
    call("R36", "empty_ring_payload", "inspect", {"left": b64(short_payload)})

    # Request-level faults: no frame entered verification. An oversized body is
    # cut at the Base64 admission gate before any byte is decoded.
    call("R14", "folded", "inspect", {}, raw=b"")
    call("R15", "folded", "inspect", {"left": "!!!"}, raw=b"")
    call("R32", "zero_width", "inspect", {"left": wires["zero_width"]})
    call("R33", "limit_actual", "inspect", {"left": b64(bytes(MAX_FRAME + 1))}, raw=b"")

    # Joint failures: each card passes alone; the combination does not.
    call("R13", "other_width", "compare",
         {"left": wires["folded"], "right": wires["other_width"]}, slot="both",
         raw=fx["folded"])

    # Dual-card operations: which slot failed, and in which order.
    call("R16", "repeated_ring_pin", "cascade",
         {"left": wires["folded"], "right": wires["repeated_ring_pin"]}, slot="right")
    call("R17", "repeated_ring_pin", "cascade",
         {"left": wires["repeated_ring_pin"], "right": wires["repeated_ring_pin"]}, slot="left")
    call("R18", "short_tail", "cascade",
         {"left": wires["short_tail"], "right": wires["repeated_ring_pin"]}, slot="left")
    call("R19", "short_tail", "cascade",
         {"left": wires["folded"], "right": wires["short_tail"]}, slot="right")
    call("R34", "repeated_ring_pin", "compare",
         {"left": wires["folded"], "right": wires["repeated_ring_pin"]}, slot="right")

    # Tail-only repair: top-level CRC fixed, inner check still mandatory.
    call("R20", "repaired_tail_only", "inspect", {"left": wires["repaired_tail_only"]})
    call("R30", "bad_tail", "inspect", {"left": wires["bad_tail"]})
    call("R31", "valid_repaired", "inspect", {"left": wires["valid_repaired"]})

    # Cabinet: emptiness already observed; create, repeat, synonym, retrieve.
    status, stored = call("R21", "folded", "shelve", {"left": wires["folded"]})
    alpha_receipt = stored["stored"]["receipt"]
    expect(stored["stored"]["created"], True, "首次登记 created")
    status, again = call("R22", "folded", "shelve", {"left": wires["folded"]})
    expect(again["stored"]["created"], False, "重复登记 created")
    expect(again["stored"]["receipt"], alpha_receipt, "重复登记同回执")
    status, flat = call("R23", "folded_flat", "shelve", {"left": wires["folded_flat"]})
    expect(flat["stored"]["created"], True, "同义另一代单独入柜")
    expect(flat["stored"]["identity"], stored["stored"]["identity"], "同义接线摘要一致")
    expect(flat["stored"]["receipt"] != alpha_receipt, True, "原件摘要不同")
    flat_receipt = flat["stored"]["receipt"]

    def fetch_record(ident, key, receipt, expected):
        status, body = ev.call("fetch", {"receipt": receipt})
        ev.record(ident, named[key], "fetch", "none", status, body, expected)
        row = ev.records[-1]
        row["original_retrievable"] = status == 200 and b64decode(body["wire"]) == expected
        return body

    fetch_record("R24", "folded", alpha_receipt, fx["folded"])
    fetch_record("R35", "folded_flat", flat_receipt, fx["folded_flat"])

    unknown = sha256(fx["counterpart"]).hexdigest()
    status, missing = call("R25", "counterpart", "fetch", {"receipt": unknown}, slot="none",
                           raw=fx["counterpart"])
    expect((status, missing["code"]), (404, "receipt_missing"), "未知回执")
    call("R26", "counterpart", "fetch", {"receipt": "0" * 64}, slot="none", raw=fx["counterpart"])
    call("R27", "counterpart", "fetch", {"receipt": "abc"}, slot="none", raw=fx["counterpart"])

    # A refused card leaves no row and no receipt.
    before = ev.call("cabinet")[1]["recent"]
    call("R28", "repeated_ring_pin", "shelve", {"left": wires["repeated_ring_pin"]})
    status, after = ev.call("cabinet")
    expect(len(before), 2, "两次成功登记")
    expect([row["receipt"] for row in after["recent"]],
           [row["receipt"] for row in before], "拒收不改柜")
    refused_receipt = sha256(fx["repeated_ring_pin"]).hexdigest()
    status, refused = call("R29", "repeated_ring_pin", "fetch", {"receipt": refused_receipt},
                           slot="none", raw=fx["repeated_ring_pin"])
    expect((status, refused["code"]), (404, "receipt_missing"), "拒收字节无回执")

    # Every refusal code observed must exist in the table, with a valid coordinate.
    for row in ev.records:
        if row["code"] != "ok":
            expect(row["code"] in REGISTRY, True, f"{row['id']} 拒绝码在兼容表")
            expect(row["coordinate"]["valid"], True, f"{row['id']} 坐标自洽")
    expect(all(row["coordinate"]["valid"] for row in ev.records), True, "全部坐标有效")

    elapsed = ev.times[-1] - ev.started
    expect(elapsed <= GUIDE["evidence_budget_seconds"], True,
           f"取证总时长 {elapsed:.3f}s 未超过 5s")
    expect(len(ev.records) >= 16, True, "至少 16 条记录")

    drill = drill_card(ev)
    covered = {ident for row in ev.records for ident in (row["id"],)}
    rows_with_evidence = [row for row in REGISTRY.values()
                          if row["covered"] and set(row["covered"].split(",")) <= covered]
    return {
        "guide": GUIDE,
        "records": ev.records,
        "drill": drill,
        "evidence_seconds": round(elapsed, 3),
        "registry": list(REGISTRY.values()),
        "covered_rows": len(rows_with_evidence),
        "total_rows": len(REGISTRY),
        "stable_fields": [dict(zip(("field", "where", "type", "since", "meaning"), row))
                          for row in STABLE_FIELDS],
    }


def drill_card(ev):
    """Walk the card from the empty cabinet using response fields only."""
    steps = []

    def note(observation, action, disposition, next_step):
        steps.append({"step": len(steps) + 1, "observation": observation, "action": action,
                      "disposition": disposition, "next_step": next_step})

    right_fault = ev.by_id("R16")
    left_also = ev.by_id("R18")
    right_tail = ev.by_id("R19")
    left_tail = ev.by_id("R18")
    joint = ev.by_id("R13")
    tail_only = ev.by_id("R20")
    repaired = ev.by_id("R31")
    unknown = ev.by_id("R25")

    note("空柜 recent 为空", "先逐张核验，不先猜故障", "开始", "成功回执是后续判断的基线")
    note("alpha 单独核验成功，记下 receipt 与 identity", "两位分开核验后再组合",
         "可签收", "只有整片核验成功才签收")
    note("左片成功、后半片(inner)异常：返回 slot=right、duplicate_pin", "先试左片有效",
         right_fault["disposition"], right_fault["next_step"])
    note("同一后半片(inner)异常、左片也异常：返回 slot=left、frame_size",
         "再试左片也异常", left_also["disposition"], left_also["next_step"])
    expect((right_fault["next_step"] != left_also["next_step"]), True,
           "左右异常指向不同下一步")
    expect((right_fault["response_slot"], left_also["response_slot"]), ("right", "left"),
           "两个槽位可区分")
    expect((right_tail["next_step"], left_tail["next_step"]),
           (DISPOSITIONS["other_right"][1], DISPOSITIONS["other_left"][1]),
           "尾签故障在双片操作中也按槽位分派")
    expect(right_tail["next_step"] != left_tail["next_step"], True,
           "双片尾签故障左右也指向不同下一步")
    note("两片各自核验成功，对照返回 joint_width", "换同阶对照片，不重做任一片",
         joint["disposition"], joint["next_step"])
    note("单独核验时尾签不符：crc、offset 指向尾签首字节，slot=left",
         "单张操作按 code 处置，不按槽位转给另一张片", "重传",
         DISPOSITIONS["resend"][1])
    note("仅重算尾签后 inspect 仍返回 duplicate_pin", "先复验内层，再决定是否签收",
         "先复验内层", "内层拒绝则请供片方重做，本次不签收")
    note("干净原件翻转尾签再重算，整片 inspect 成功", "完整核验成功后才允许签收",
         "可签收", repaired["next_step"])
    note("空柜登记：created=true；重试 created=false 且回执相同", "以 receipt 为唯一取回凭据",
         "已登记", "重试取原回执，不生成新件")
    note("按 receipt 取回字节与原件逐字节相同", "交付前复算 SHA-256", "可取回",
         "交付时随附 receipt")
    note("形状正确的未登记回执返回 404 receipt_missing", "先查柜内回执与登记记录",
         unknown["disposition"], unknown["next_step"])
    note("inner 登记被拒后柜内行数与摘要均不变", "拒收字节没有回执", "不写柜",
         "重新核验来源，不得用拒收字节取回")
    return steps


def expect(actual, wanted, label):
    if actual != wanted:
        raise RuntimeError(f"{label}: 预期 {wanted!r}，实际 {actual!r}")


def _cell(value):
    return str(value).replace("|", "\\|")


def render(result):
    lines = []
    add = lines.append
    add("<!-- generated by python3 -m boreline.handoff --write; do not edit by hand -->")
    add("")
    add(f"# 交接复演记录 · {result['guide']['guide']}")
    add("")
    add(f"- 兼容表修订：{result['guide']['revision']}")
    add(f"- 字片字节代际：{', '.join(map(str, result['guide']['wire_formats']))}")
    add(f"- 取证预算：全部本机请求合计不超过 {result['guide']['evidence_budget_seconds']} 秒"
        f"（本次通过）；单请求超时 {result['guide']['request_timeout_seconds']} 秒")
    add(f"- 记录数：{len(result['records'])}；兼容表 {result['total_rows']} 行，"
        f"其中 {result['covered_rows']} 行由本文件记录覆盖")
    add("")
    add("## 可复查记录")
    add("")
    add("| 编号 | 样片 | 操作 | 输入位 | HTTP | 响应码 | slot | 坐标类 | offset | "
        "坐标有效 | 处置 | 原件取回核对 |")
    add("|---|---|---|---|---|---|---|---|---|---|---|---|")
    for row in result["records"]:
        offset = "—" if row["offset"] is None else str(row["offset"])
        slot = row["input_slot"] or "—"
        shown = row["response_slot"] or "—"
        retrievable = {True: "是·逐字节一致", False: "否", None: "未核对"}[row["original_retrievable"]]
        add(f"| {row['id']} | {_cell(row['fixture'])} | {row['action']} | {slot} | "
            f"{row['http_status']} | `{row['code']}` | {shown} | "
            f"{row['coordinate']['kind']} | {offset} | "
            f"{'是' if row['coordinate']['valid'] else '否'} | "
            f"{_cell(row['disposition'])} | {retrievable} |")
    add("")
    add("## 空柜处置卡演练")
    add("")
    add("| 步 | 观察（仅用响应字段） | 动作 | 处置 | 下一步 |")
    add("|---|---|---|---|---|")
    for step in result["drill"]:
        add(f"| {step['step']} | {_cell(step['observation'])} | {_cell(step['action'])} | "
            f"{_cell(step['disposition'])} | {_cell(step['next_step'])} |")
    add("")
    add("## 换版后可长期依赖的字段")
    add("")
    add("| 字段 | 位置 | 类型 | 固定于修订 | 含义 |")
    add("|---|---|---|---|---|")
    for row in result["stable_fields"]:
        add(f"| `{_cell(row['field'])}` | {_cell(row['where'])} | {_cell(row['type'])} | "
            f"{row['since']} | {_cell(row['meaning'])} |")
    add("")
    return "\n".join(lines)


def main(argv=None):
    parser = ArgumentParser(description="复演反馈兼容表与现场处置卡。")
    parser.add_argument("--write", action="store_true", help="重写 docs/handoff-records.md")
    parser.add_argument("--check", action="store_true", help="文档过期则失败")
    args = parser.parse_args(argv)
    target = Path(__file__).resolve().parent.parent / "docs" / "handoff-records.md"
    with TemporaryDirectory(prefix="boreline-handoff-") as directory:
        with workbench(Path(directory) / "cabinet.sqlite3") as client:
            result = run(client)
    text = render(result)
    if args.write:
        target.write_text(text, encoding="utf-8")
        print(f"wrote {target}")
    elif args.check:
        if not target.exists() or target.read_text(encoding="utf-8") != text:
            print("docs/handoff-records.md 已过期，请运行 --write。", file=sys.stderr)
            return 1
        print("handoff docs up to date")
    else:
        print(json.dumps({"guide": result["guide"], "records": len(result["records"]),
                          "drill": len(result["drill"]),
                          "evidence_seconds": result["evidence_seconds"]},
                         ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
