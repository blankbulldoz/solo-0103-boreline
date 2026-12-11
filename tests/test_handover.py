"""BRH1 整排交接件的独立验收测试（仅标准库）。

运行：``python3 -m unittest discover -s tests -v``
覆盖题目全部可观察要求：32 站标准路线与 40 KiB 上限、每站名字/顺序/代际身份、
重复原件各留槽位、同接线不同代号各有身份、空柜逐站取对、坏尾签环内重复拒收、
单字节篡改拒收并定位、原柜回执不受影响，以及 CLI 真实入口。
"""

import base64
import json
import os
import subprocess
import sys
import tempfile
import unittest
from hashlib import sha256
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from boreline.cabinet import Cabinet  # noqa: E402
from boreline.examples import example  # noqa: E402
from boreline.faults import Refusal  # noqa: E402
from boreline.handover import (  # noqa: E402
    ROUTE_LIMIT,
    StationSeed,
    build_document,
    build_standard,
    canonical_seeds,
    open_document,
)
from boreline.walkthrough import workbench  # noqa: E402


def b64(raw):
    return base64.b64encode(raw).decode("ascii")


class StandardRouteTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.bundle = build_standard()
        cls.seeds = canonical_seeds()

    def test_thirty_two_stations_four_shared_blocks_under_limit(self):
        self.assertEqual(len(self.bundle.stations), 32)
        self.assertEqual(len(self.bundle.blocks), 4)
        self.assertLessEqual(len(self.bundle.raw), ROUTE_LIMIT)
        self.assertEqual(len(self.bundle.raw), 36081)  # 格式与名字固定后的确定体积
        self.assertTrue(self.bundle.raw.startswith(b"BRH1"))

    def test_order_names_and_cyclic_sequence(self):
        rows = [
            (v.order, v.name, v.code, v.block)
            for v in self.bundle.stations
        ]
        self.assertEqual([order for order, _, _, _ in rows], list(range(1, 33)))
        expected_names = [
            "大阶长环·第一代·环列",
            "大阶长环·第二代·直列",
            "大阶疏环环列",
            "大阶直通环列",
        ] * 8
        self.assertEqual([name for _, name, _, _ in rows], expected_names)
        self.assertEqual([block for _, _, _, block in rows], [0, 1, 2, 3] * 8)

    def test_repeated_originals_keep_distinct_slots(self):
        # 同一原件在八轮中被 8 个站引用，但站记录是 32 条、顺序各不相同。
        for block in self.bundle.blocks:
            self.assertEqual(len(block.stations), 8)
        self.assertEqual(
            [list(b.stations) for b in self.bundle.blocks],
            [[1, 5, 9, 13, 17, 21, 25, 29],
             [2, 6, 10, 14, 18, 22, 26, 30],
             [3, 7, 11, 15, 19, 23, 27, 31],
             [4, 8, 12, 16, 20, 24, 28, 32]],
        )
        orders = [v.order for v in self.bundle.stations]
        self.assertEqual(len(set(orders)), 32)

    def test_same_wiring_different_code_have_separate_identities(self):
        ring, flat = self.bundle.blocks[0], self.bundle.blocks[1]
        self.assertEqual(ring.code, 2)
        self.assertEqual(flat.code, 1)
        self.assertNotEqual(ring.receipt, flat.receipt)  # 原件摘要按整片字节
        self.assertEqual(ring.identity, flat.identity)   # 接线摘要相同
        self.assertEqual(ring.raw, example("dense"))
        self.assertEqual(len(ring.raw), 16274)
        self.assertEqual(len(flat.raw), 16399)

    def test_reopen_returns_byte_identical_bof_for_every_station(self):
        reopened = open_document(self.bundle.raw)
        self.assertEqual(reopened.digest, self.bundle.digest)
        for view, seed in zip(reopened.stations, self.seeds):
            raw = reopened.blocks[view.block].raw
            self.assertEqual(raw, seed.raw)
            self.assertEqual(sha256(raw).hexdigest(), view.receipt)
            self.assertEqual(len(raw), view.byte_count)

    def test_document_sha_is_stable(self):
        again = build_standard()
        self.assertEqual(again.raw, self.bundle.raw)
        self.assertEqual(again.digest, self.bundle.digest)

    def test_checked_in_fixture_is_canonical_and_openable(self):
        fixture = ROOT / "tests" / "fixtures" / "route-32.brh"
        raw = fixture.read_bytes()
        self.assertEqual(raw, self.bundle.raw)
        opened = open_document(raw)
        self.assertEqual(len(opened.stations), 32)
        self.assertLessEqual(len(raw), ROUTE_LIMIT)


class RejectionTests(unittest.TestCase):
    def test_bad_last_station_duplicate_ring_is_refused_with_station(self):
        good = [StationSeed(f"好站 {i}", example("wide-identity")) for i in range(31)]
        route = good + [StationSeed("第 32 站 · 环内重复坏片", example("inner"))]
        with self.assertRaises(Refusal) as ctx:
            build_document(route)
        exc = ctx.exception
        self.assertEqual(exc.code, "duplicate_pin")
        self.assertEqual(exc.offset, 15)  # 与直接 inspect 内置 inner 样片同一位置
        self.assertEqual(exc.details["station"], 32)
        self.assertIn("第 32 站", str(exc))

    def test_bad_piece_in_small_route_also_rejected(self):
        route = [StationSeed("alpha", example("alpha")),
                 StationSeed("坏片", example("inner"))]
        with self.assertRaises(Refusal) as ctx:
            build_document(route)
        self.assertEqual(ctx.exception.code, "duplicate_pin")
        self.assertEqual(ctx.exception.details["station"], 2)

    def test_every_single_byte_flip_on_small_route_is_rejected_and_located(self):
        seeds = [
            StationSeed("折列环", example("alpha")),
            StationSeed("折列直", example("alpha-flat")),
            StationSeed("八针直通", example("identity")),
            StationSeed("交列环", example("beta")),
        ]
        bundle = build_document(seeds)
        doc = bundle.raw
        self.assertLess(len(doc), 2048)
        codes = {}
        for offset in range(len(doc)):
            mutated = bytearray(doc)
            mutated[offset] ^= 0x01
            try:
                open_document(bytes(mutated))
            except Refusal as exc:
                self.assertIsNotNone(
                    exc.offset, f"翻转偏移 {offset} 被拒但没有字节位置：{exc.public()}")
                codes[exc.code] = codes.get(exc.code, 0) + 1
            else:  # pragma: no cover - 任何一处改动都必须拒收
                self.fail(f"翻转偏移 {offset} 的交接件竟被接受")
        self.assertTrue(codes)
        # 至少覆盖外封、站记录、块/BOF 三类定位代码。
        self.assertIn("handover_crc", codes)

    def test_truncated_and_garbage_documents(self):
        bundle = build_standard()
        with self.assertRaises(Refusal) as ctx:
            open_document(bundle.raw[:10])
        self.assertEqual(ctx.exception.code, "handover_short")
        with self.assertRaises(Refusal) as ctx:
            open_document(b"NOT-A-HANDOVER" + bundle.raw[13:])
        self.assertEqual(ctx.exception.code, "handover_magic")

    def test_open_rejects_non_bytes(self):
        with self.assertRaises(Refusal):
            open_document("not bytes")


class HttpEndToEndTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory(prefix="boreline-test-")
        self.tmp = Path(self._tmp.name)
        self.sender = self.tmp / "sender.sqlite3"
        self.receiver = self.tmp / "empty.sqlite3"

    def tearDown(self):
        self._tmp.cleanup()

    def test_http_route_receive_tamper_bad_and_cabinet_survival(self):
        with workbench(self.sender) as sender:
            alpha_wire = sender.wire("alpha")
            alpha_receipt = sender.ok("shelve", {"left": alpha_wire})["stored"]["receipt"]

            built = sender.ok("handover", {"route": "standard"})
            meta = built["handover"]
            self.assertEqual((meta["stations"], meta["blocks"]), (32, 4))
            self.assertLessEqual(meta["bytes"], ROUTE_LIMIT)
            document = base64.b64decode(built["file"])

            # 坏尾签环内重复作为最后一站：HTTP 422 结构化拒收。
            dense = sender.wire("dense")
            dense_flat = sender.ok("recode", {"left": dense, "version": 1})["wire"]
            roles = [("大阶长环·第一代·环列", dense),
                     ("大阶长环·第二代·直列", dense_flat),
                     ("大阶疏环环列", sender.wire("sparse")),
                     ("大阶直通环列", sender.wire("wide-identity"))]
            stations = [{"name": n, "wire": w} for _ in range(8) for n, w in roles]
            stations[-1] = {"name": "第 32 站坏片", "wire": sender.wire("inner")}
            status, bad = sender.call("handover", {"stations": stations})
            self.assertEqual(status, 422)
            self.assertFalse(bad["ok"])
            self.assertEqual(bad["code"], "duplicate_pin")
            self.assertEqual(bad["offset"], 15)
            self.assertEqual(bad["details"]["station"], 32)

            # 原柜已有回执照常取回，且坏打包没有写入任何新件。
            fetched = sender.ok("fetch", {"receipt": alpha_receipt})
            self.assertEqual(fetched["wire"], alpha_wire)
            recent = sender.ok("cabinet")["recent"]
            self.assertEqual([r["receipt"] for r in recent], [alpha_receipt])

            # 单字节改动：收件端拒收并带位置。
            tampered = bytearray(document)
            tampered[len(document) // 2] ^= 0xFF
            status, rejected = sender.call(
                "receive", {"file": b64(bytes(tampered))})
            self.assertEqual(status, 422)
            self.assertFalse(rejected["ok"])
            self.assertIsNotNone(rejected["offset"])

            # 别名入口 pack/open 同样可用。
            packed = sender.ok("pack", {"route": "standard"})
            self.assertEqual(packed["handover"]["sha256"], meta["sha256"])

        # 另一端：全新空柜、新进程式的新服务，只凭文件逐站取对。
        with workbench(self.receiver) as receiver:
            opened = receiver.ok("receive", {"file": built["file"]})
            seeds = canonical_seeds()
            self.assertEqual(len(opened["stations"]), 32)
            for station, seed in zip(opened["stations"], seeds):
                self.assertEqual(station["wire"], b64(seed.raw))
            one = receiver.ok("handover_station", {"file": built["file"], "order": 32})
            self.assertEqual(one["wire"], b64(seeds[-1].raw))

            registered = receiver.ok(
                "receive", {"file": built["file"], "shelve": True})["registered"]
            self.assertEqual(len(registered), 4)
            for row in registered:
                got = receiver.ok("fetch", {"receipt": row["receipt"]})
                self.assertEqual(got["artifact"]["receipt"], row["receipt"])

            # 空柜上篡改同样整件拒收。
            status, rejected = receiver.call(
                "open", {"file": b64(bytes(tampered))})
            self.assertEqual(status, 422)
            self.assertEqual(rejected["ok"], False)
            self.assertIn("code", rejected)


class CabinetAssemblyTests(unittest.TestCase):
    def test_build_from_cabinet_receipts(self):
        with tempfile.TemporaryDirectory(prefix="boreline-cab-") as directory:
            cabinet = Cabinet(Path(directory) / "cab.sqlite3")
            from boreline.codec import verify
            stored = cabinet.put(verify(example("alpha")))
            bundle = build_document([StationSeed("柜中站", cabinet.get(stored["receipt"]).raw)])
            self.assertEqual(bundle.stations[0].receipt, stored["receipt"])
            self.assertEqual(len(bundle.blocks), 1)


class CliTests(unittest.TestCase):
    def _run(self, *args):
        env = dict(os.environ, PYTHONPATH=str(ROOT))
        return subprocess.run(
            [sys.executable, "-m", "boreline.handover", *args],
            cwd=str(ROOT), env=env, capture_output=True, text=True, timeout=60)

    def test_standard_verify_extract_and_tamper_exit_codes(self):
        with tempfile.TemporaryDirectory(prefix="boreline-cli-") as directory:
            out = Path(directory) / "route.brh"
            done = self._run("standard", str(out))
            self.assertEqual(done.returncode, 0, done.stderr)
            report = json.loads(done.stdout)
            self.assertTrue(report["ok"])
            self.assertEqual(report["stations"], 32)
            self.assertLessEqual(report["bytes"], ROUTE_LIMIT)
            self.assertEqual(out.read_bytes(), build_standard().raw)

            verified = self._run("verify", str(out))
            self.assertEqual(verified.returncode, 0, verified.stderr)
            opened = json.loads(verified.stdout)
            self.assertTrue(opened["ok"])
            self.assertEqual(len(opened["stations_detail"]), 32)

            piece = Path(directory) / "station-32.bof"
            extracted = self._run("extract", str(out), "32", str(piece))
            self.assertEqual(extracted.returncode, 0, extracted.stderr)
            self.assertEqual(piece.read_bytes(), example("wide-identity"))

            bad = Path(directory) / "tampered.brh"
            mutated = bytearray(out.read_bytes())
            mutated[1234] ^= 0x01
            bad.write_bytes(mutated)
            rejected = self._run("verify", str(bad))
            self.assertEqual(rejected.returncode, 2)
            payload = json.loads(rejected.stdout)
            self.assertFalse(payload["ok"])
            self.assertIsNotNone(payload.get("offset"))

            bad_last_spec = Path(directory) / "bad-spec.json"
            bad_last_spec.write_text(json.dumps({"stations": [
                {"name": "好站", "example": "alpha"},
                {"name": "坏片", "example": "inner"},
            ]}), encoding="utf-8")
            bad_pack = self._run("pack", str(Path(directory) / "should-not-exist.brh"),
                                 "--spec", str(bad_last_spec))
            self.assertEqual(bad_pack.returncode, 2)
            payload = json.loads(bad_pack.stdout)
            self.assertEqual(payload["code"], "duplicate_pin")
            self.assertEqual(payload["offset"], 15)
            self.assertFalse((Path(directory) / "should-not-exist.brh").exists())


if __name__ == "__main__":
    unittest.main(verbosity=2)
