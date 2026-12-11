from time import perf_counter

from .model import Wiring, same_width
from .faults import Refusal
from .limits import MAX_PINS

# 工位对右片刻度偏移只在有限候选格内搜索；本轮任务的候选范围为 -32..+32。
DEFAULT_OFFSET_LOW = -32
DEFAULT_OFFSET_HIGH = 32
# 接单校验用的候选数护栏，避免异常范围把本机对照拖出秒级预算。
MAX_CANDIDATES = 4097

_RANGE_KEYS = ("offset_range", "candidate_range", "search_range", "range")
_MIN_KEYS = ("offset_min", "min_offset")
_MAX_KEYS = ("offset_max", "max_offset")


def inverse(wiring):
    sources = [0] * wiring.width
    for source, target in enumerate(wiring.destinations):
        sources[target] = source
    return Wiring(tuple(sources))


def compose(first, second):
    same_width(first, second)
    return Wiring(tuple(second.destinations[mid] for mid in first.destinations))


def rings(wiring):
    visited = bytearray(wiring.width)
    for start, target in enumerate(wiring.destinations):
        if visited[start] or target == start:
            continue
        ring = []
        pin = start
        while not visited[pin]:
            visited[pin] = 1
            ring.append(pin)
            pin = wiring.destinations[pin]
        yield ring


def compare(reference, incoming, offsets=None):
    """原口径对照：两片针号视为同一套刻度，报告原件同异与相对错位环。

    传入 ``offsets`` 候选序列（如 ``range(-32, 33)``）时，额外返回刻度偏移
    搜索结论，结构等价于 :func:`compare_aligned`；不传时与旧版完全一致。
    """
    if offsets is not None:
        return compare_aligned(reference, incoming, offsets)
    relative = compose(inverse(reference.wiring), incoming.wiring)
    movement = list(rings(relative))
    return {"same_bytes": reference.receipt == incoming.receipt,
            "same_wiring": not movement, "rings": movement,
            "moved": sum(len(ring) for ring in movement)}


def _integer_pair(value, what):
    if isinstance(value, bool) or type(value) is not int:
        raise Refusal("offset_range", f"偏移{what}须为整数格数。")
    return value


def normalize_range(low, high):
    low = _integer_pair(low, "下限")
    high = _integer_pair(high, "上限")
    if low > high:
        raise Refusal("offset_range", "偏移候选范围的下限不得大于上限。")
    if abs(low) > MAX_PINS or abs(high) > MAX_PINS:
        raise Refusal("offset_range", f"偏移格数不得超出 ±{MAX_PINS}。")
    if high - low + 1 > MAX_CANDIDATES:
        raise Refusal("offset_range",
                      f"单次偏移候选至多 {MAX_CANDIDATES} 个刻度，请缩小范围。")
    return tuple(range(low, high + 1))


def extract_offset_spec(data):
    """从对照请求中识别偏移候选；不填任何偏移字段时返回 None，走原口径。

    支持：``offset_range``/``candidate_range``/``search_range``/``range``
    为 ``[lo, hi]``；``offset_min``+``offset_max``（或 ``min_offset`` 等）；
    ``candidates``/``offsets`` 为显式整数候选数组；单个 ``offset``；
    以及 ``align``/``offset_search`` 为真时使用默认 -32..+32。
    """
    if not isinstance(data, dict):
        return None

    for key in ("candidates", "offsets"):
        if key in data:
            value = data[key]
            if (not isinstance(value, list) or not value or
                    any(isinstance(item, bool) or type(item) is not int for item in value)):
                raise Refusal("offset_range", "偏移候选须为非空整数数组。")
            if len(value) > MAX_CANDIDATES:
                raise Refusal("offset_range",
                              f"单次偏移候选至多 {MAX_CANDIDATES} 个刻度。")
            return tuple(value)

    if any(key in data for key in _MIN_KEYS + _MAX_KEYS):
        low = next((data[key] for key in _MIN_KEYS if key in data), None)
        high = next((data[key] for key in _MAX_KEYS if key in data), None)
        if low is None or high is None:
            raise Refusal("offset_range", "偏移范围须同时给出下限与上限。")
        return normalize_range(low, high)

    for key in _RANGE_KEYS:
        if key in data:
            value = data[key]
            if isinstance(value, dict):
                low = value.get("min", value.get("low"))
                high = value.get("max", value.get("high"))
                if low is None or high is None:
                    raise Refusal("offset_range", f"{key} 须为 [下限, 上限] 或含 min/max 的对象。")
                return normalize_range(low, high)
            if isinstance(value, (list, tuple)) and len(value) == 2:
                return normalize_range(value[0], value[1])
            raise Refusal("offset_range", f"{key} 须为两个整数组成的 [下限, 上限]。")

    if data.get("align") is True or data.get("offset_search") is True:
        return tuple(range(DEFAULT_OFFSET_LOW, DEFAULT_OFFSET_HIGH + 1))

    if "offset" in data:
        return normalize_range(data["offset"], data["offset"])

    return None


def aligned_wiring(reference, incoming, offset):
    """把右片按候选刻度旋回左片刻度后的接线。

    ``offset`` 是右片编号相对左片同位置编号的共同格数：右片某处的针号等于
    左刻度针号加 ``offset``（按针位数回绕）。夹具两端同时旋转，因此输入端与
    输出端做同一共轭重标：

        B_align(p) = (B[(p + offset) mod n] - offset) mod n

    当右片只是同一接线整体旋了 ``offset`` 格时，取到真实刻度即还原为原接线。
    """
    width = reference.width
    destinations = incoming.destinations
    return Wiring(tuple(
        (destinations[(pin + offset) % width] - offset) % width
        for pin in range(width)
    ))


def rewired_at(reference, incoming, offset):
    """某候选刻度下对齐后仍需改接的针数（对齐相对置换的非固定点数）。"""
    left = reference.destinations
    right = incoming.destinations
    width = len(left)
    count = 0
    for pin in range(width):
        if right[(pin + offset) % width] != (left[pin] + offset) % width:
            count += 1
    return count


def alignment_search(reference, incoming, offsets):
    """在候选刻度中找改接针数最少的全部刻度，并给出各最佳刻度的残余错位环。

    返回纯 JSON 安全的数据；``best_offsets`` 按候选升序包含所有并列最佳刻度，
    调用方不得只取其中一个开具返工单。
    """
    same_width(reference, incoming)
    offsets = tuple(offsets)
    if not offsets:
        raise Refusal("offset_range", "偏移候选范围不能为空。")

    started = perf_counter()
    scores = [(offset, rewired_at(reference, incoming, offset)) for offset in offsets]
    search_ms = round((perf_counter() - started) * 1000, 2)

    minimum = min(cost for _, cost in scores)
    best_offsets = [offset for offset, cost in scores if cost == minimum]

    inverse_left = inverse(reference)
    best_detail = []
    for offset in best_offsets:
        aligned = aligned_wiring(reference, incoming, offset)
        relative = compose(inverse_left, aligned)
        residual = [list(ring) for ring in rings(relative)]
        best_detail.append({
            "offset": offset,
            "rewired": minimum,
            "moved": sum(len(ring) for ring in residual),
            "rings": residual,
        })

    return {
        "range": [min(offsets), max(offsets)],
        "candidate_count": len(offsets),
        "convention": "right_pin_plus_offset_mod_width",
        "note": "offset 为右片针号相对左片同位置刻度的共同格数（回绕）；"
                "best_corrections 是把右片旋回左刻度所需的反向格数。",
        "candidates": [{"offset": offset, "rewired": cost} for offset, cost in scores],
        "min_rewired": minimum,
        "best_offsets": best_offsets,
        "best_offset": best_offsets[0],
        "best_corrections": [-offset for offset in best_offsets],
        "tie": len(best_offsets) > 1,
        "best": best_detail,
        # 唯一最佳时即该刻度的残余环；并列时取升序首个，逐刻度明细见 best。
        "rings": best_detail[0]["rings"],
        "search_ms": search_ms,
    }


def compare_aligned(reference, incoming, offsets):
    """原口径对照结论 + 有限刻度偏移搜索结论。

    顶层 ``same_bytes``/``same_wiring``/``rings``/``moved`` 仍按不做偏移的
    原有口径判定；偏移对齐的答案放在 ``alignment`` 及扁平便捷字段中。
    """
    result = compare(reference, incoming)
    alignment = alignment_search(reference.wiring, incoming.wiring, offsets)
    result["alignment"] = alignment
    result["best_offsets"] = alignment["best_offsets"]
    result["best_offset"] = alignment["best_offset"]
    result["min_rewired"] = alignment["min_rewired"]
    result["aligned_rings"] = alignment["rings"]
    return result
