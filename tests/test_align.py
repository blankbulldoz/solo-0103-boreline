"""r005 刻度偏移对照的独立验收测试（仅标准库）。

运行：python3 -m unittest discover -s tests -v
或：  python3 tests/test_align.py
"""

import sys
import tempfile
import time
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from boreline.codec import make
from boreline.compare import (DEFAULT_OFFSET_HIGH, DEFAULT_OFFSET_LOW,
                              alignment_search, compare, compare_aligned,
                              extract_offset_spec)
from boreline.faults import Refusal
from boreline.model import Wiring
from boreline.walkthrough import align as align_workflow
from boreline.walkthrough import workbench

WIDTH = 8192
SHIFT = 9
RANGE = tuple(range(DEFAULT_OFFSET_LOW, DEFAULT_OFFSET_HIGH + 1))


def sparse_pins(swap_300_301=False):
    pins = list(range(WIDTH))
    pins[0], pins[-1] = pins[-1], pins[0]
    pins[127], pins[128] = pins[128], pins[127]
    if swap_300_301:
        pins[300], pins[301] = pins[301], pins[300]
    return pins


def rotate_scale(pins, shift):
    return [(pins[(i - shift) % WIDTH] + shift) % WIDTH for i in range(WIDTH)]


def verified(pins, version=2):
    return make(Wiring.checked(pins), version)


class OffsetScenarioTests(unittest.TestCase):
    def setUp(self):
        self.left = verified(sparse_pins())
        self.shifted = verified(rotate_scale(sparse_pins(), SHIFT))
        self.swapped = verified(rotate_scale(sparse_pins(True), SHIFT))
        self.long_ring = verified([(i + 1) % WIDTH for i in range(WIDTH)])

    def test_plain_compare_keeps_original_caliber(self):
        old = compare(self.left, self.shifted)
        self.assertEqual(old, {
            "same_bytes": False,
            "same_wiring": False,
            "rings": [[0, 8191], [8, 9], [127, 128], [136, 137]],
            "moved": 8,
        })
        # 不填偏移的请求识别结果必须是 None，操作层据此走原路径。
        self.assertIsNone(extract_offset_spec({"left": "x", "right": "y"}))

    def test_sparse_shift_nine_unique_best_zero_rewire(self):
        result = alignment_search(self.left.wiring, self.shifted.wiring, RANGE)
        self.assertEqual(result["best_offsets"], [SHIFT])
        self.assertEqual(result["best_corrections"], [-SHIFT])
        self.assertEqual(result["min_rewired"], 0)
        self.assertEqual(result["rings"], [])
        self.assertFalse(result["tie"])
        self.assertEqual(len(result["candidates"]), 65)
        # 代价谷底形状：真实刻度唯一零代价，相邻刻度各有 6 针错位。
        scores = {item["offset"]: item["rewired"] for item in result["candidates"]}
        self.assertEqual(scores[9], 0)
        self.assertEqual(scores[8], 6)
        self.assertEqual(scores[10], 6)
        self.assertEqual(scores[0], 8)

    def test_acceptance_swap_300_301_remains_as_residual_ring(self):
        result = alignment_search(self.left.wiring, self.swapped.wiring, RANGE)
        self.assertEqual(result["best_offsets"], [SHIFT])
        self.assertEqual(result["min_rewired"], 2)
        self.assertEqual(result["rings"], [[300, 301]])
        self.assertEqual(result["best"][0]["rings"], [[300, 301]])
        # 原口径下该互换被共同偏移带到 (309,310)，不能与对齐后的残余环混淆。
        raw = compare(self.left, self.swapped)
        self.assertIn([309, 310], raw["rings"])
        self.assertEqual(raw["moved"], 10)

    def test_long_ring_lists_every_tied_best_scale(self):
        # 大阶长环是 8192 针单环，对整刻度旋转不变；范围内 65 个刻度并列最佳。
        result = alignment_search(self.long_ring.wiring, self.long_ring.wiring, RANGE)
        self.assertTrue(result["tie"])
        self.assertEqual(result["best_offsets"], list(RANGE))
        self.assertEqual(result["min_rewired"], 0)
        self.assertEqual(result["rings"], [])
        for detail in result["best"]:
            self.assertEqual(detail["rings"], [])

    def test_aligned_compare_is_superset_of_original(self):
        combined = compare_aligned(self.left, self.swapped, RANGE)
        for key in ("same_bytes", "same_wiring", "rings", "moved"):
            self.assertIn(key, combined)
        self.assertEqual(combined["rings"], compare(self.left, self.swapped)["rings"])
        self.assertEqual(combined["best_offsets"], [9])
        self.assertEqual(combined["aligned_rings"], [[300, 301]])

    def test_search_finishes_within_one_second(self):
        started = time.perf_counter()
        alignment_search(self.left.wiring, self.swapped.wiring, RANGE)
        elapsed = time.perf_counter() - started
        self.assertLess(elapsed, 1.0, f"搜索耗时 {elapsed:.3f}s 超过 1 秒预算")

    def test_range_spec_validation(self):
        self.assertEqual(extract_offset_spec({"offset_range": [-32, 32]}), RANGE)
        self.assertEqual(extract_offset_spec({"range": [0, 0]}), (0,))
        self.assertEqual(
            extract_offset_spec({"offset_min": -9, "offset_max": -9}), (-9,))
        self.assertEqual(extract_offset_spec({"align": True}), RANGE)
        self.assertEqual(extract_offset_spec({"offset": 9}), (9,))
        with self.assertRaises(Refusal) as ctx:
            extract_offset_spec({"offset_range": [9, -9]})
        self.assertEqual(ctx.exception.code, "offset_range")
        with self.assertRaises(Refusal):
            extract_offset_spec({"offset_range": "32"})
        with self.assertRaises(Refusal):
            extract_offset_spec({"candidates": []})
        with self.assertRaises(Refusal):
            extract_offset_spec({"offset_min": -32})


class HttpReplayTests(unittest.TestCase):
    def test_align_workflow_over_real_http(self):
        with tempfile.TemporaryDirectory(prefix="boreline-test-") as directory:
            cabinet = Path(directory) / "cabinet.sqlite3"
            with workbench(cabinet) as client:
                observed = align_workflow(client)
        self.assertEqual(observed["sparse_shift_best"], [9])
        self.assertEqual(observed["swap_residual_rings"], [[300, 301]])
        self.assertEqual(observed["dense_best_count"], 65)
        self.assertLess(observed["sparse_compare_elapsed_ms"], 1000)
        self.assertEqual(observed["concurrent_plain"], 5)


if __name__ == "__main__":
    unittest.main(verbosity=2)
