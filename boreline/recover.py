"""从分轮点亮/实测记录反求针位双射字片。

夹具把每只输出整体向后挪一针并回绕（正向 +1），因此先把实测读数
前挪一针，再按「针在哪些轮出现」给两端的针各编一个轮次签名。
双射只能在签名相同的针之间成立：同名类两端数量相等时，类内 k 针
有 k! 种接线；全部为单针类时接线唯一。两端同名类数量不等即记录打架。
"""

from .codec import make
from .faults import Refusal
from .limits import MAX_OBSERVATIONS, MAX_PINS, MAX_ROUNDS
from .model import Wiring
from .reply import byte_payload

FIXTURE_SHIFT = 1
GROUP_PREVIEW = 20


def _check_pins(values, width, code):
    if not isinstance(values, list):
        raise Refusal(code, "每轮针号必须写为数组。")
    if len(values) > width:
        raise Refusal(code, "单轮针数超过本片容量。")
    pins = set()
    for pin in values:
        if type(pin) is not int or not 0 <= pin < width:
            raise Refusal(code, "读数含本片范围之外的针号。")
        if pin in pins:
            raise Refusal(code, "同一轮同一端的针号重复。")
        pins.add(pin)
    return pins


def _admit(rounds):
    if not isinstance(rounds, list) or not 1 <= len(rounds) <= MAX_ROUNDS:
        raise Refusal("pulse_rounds", "请提供 1 至 32 轮点亮记录。")
    rows = []
    observations = 0
    width = 0
    for row in rounds:
        if not isinstance(row, dict) or not {"light", "seen"} <= set(row):
            raise Refusal("pulse_shape", "每轮均需填写点亮与实测输出。")
        light_pins, seen_pins = row["light"], row["seen"]
        if not isinstance(light_pins, list) or not isinstance(seen_pins, list):
            raise Refusal("pulse_shape", "每轮针号必须写为数组。")
        for pin in (*light_pins, *seen_pins):
            if type(pin) is not int or pin < 0:
                raise Refusal("pulse_pin", "读数含非针号或负值。")
            if pin >= width:
                width = pin + 1
        rows.append((light_pins, seen_pins))
        observations += len(light_pins) + len(seen_pins)
    if width == 0:
        raise Refusal("recover_empty", "记录里没有任何针号，无法反求字片。")
    if width > MAX_PINS:
        raise Refusal("width", "针位数量超出字片约定。")
    if observations > MAX_OBSERVATIONS:
        raise Refusal("pulse_limit", "本次读数总量超过上限。")
    normalized = []
    for light_pins, seen_pins in rows:
        light = _check_pins(light_pins, width, "pulse_light")
        seen = _check_pins(seen_pins, width, "pulse_seen")
        normalized.append((light, seen))
    return width, normalized


def _signatures(width, rows):
    in_mask = [0] * width
    out_mask = [0] * width
    round_reports = []
    for index, (light, seen) in enumerate(rows, 1):
        bit = 1 << (index - 1)
        for pin in light:
            in_mask[pin] |= bit
        # 夹具整体后挪一针，回退一针后才是字片输出坐标上的读数。
        corrected = {(pin - FIXTURE_SHIFT) % width for pin in seen}
        for pin in corrected:
            out_mask[pin] |= bit
        round_reports.append({"round": index, "lit": len(light), "seen": len(seen),
                              "balanced": len(light) == len(seen)})
    return in_mask, out_mask, round_reports


def _groups(masks):
    grouped = {}
    for pin, mask in enumerate(masks):
        grouped.setdefault(mask, []).append(pin)
    return grouped


def _factorial_text(size):
    if size > 20:
        return "超过 20!（不逐一枚举）"
    value = 1
    for factor in range(2, size + 1):
        value *= factor
    return str(value)


def _disambiguation(width, in_groups, destinations):
    """按二进制位补轮：第 b 轮点亮每个多针类内序号第 b 位为 1 的针。

    同一轮同时切开所有多针类，因此只需 ceil(log2(最大类规模)) 轮，
    每轮任意子集点亮都合法，预期实测按夹具 +1 回绕给出。
    """
    max_size = max((len(pins) for pins in in_groups.values() if len(pins) > 1), default=0)
    suggestions = []
    for bit_index in range((max_size - 1).bit_length()):
        light = []
        for pins in in_groups.values():
            if len(pins) > 1:
                light.extend(pin for order, pin in enumerate(pins) if order >> bit_index & 1)
        light.sort()
        expected = sorted((destinations[pin] + FIXTURE_SHIFT) % width for pin in light)
        suggestions.append({"bit": bit_index, "light": light, "expected_seen": expected})
    return suggestions


def _cross_check(width, rows, destinations):
    """用原始记录逐轮复核成品，给出可复查证据。"""
    per_round = []
    matches = True
    for index, (light, seen) in enumerate(rows, 1):
        expected = {(destinations[pin] + FIXTURE_SHIFT) % width for pin in light}
        missing = sorted(expected - seen)
        extra = sorted(seen - expected)
        if missing or extra:
            matches = False
        per_round.append({"round": index, "expected_seen": sorted(expected),
                          "missing": missing, "extra": extra})
    return {"matches": matches, "rounds": per_round}


def reconstruct(rounds, version=2):
    width, rows = _admit(rounds)
    in_mask, out_mask, round_reports = _signatures(width, rows)
    in_groups, out_groups = _groups(in_mask), _groups(out_mask)

    contradictions = []
    for report in round_reports:
        if not report["balanced"]:
            contradictions.append({"kind": "round_count", "round": report["round"],
                                   "lit": report["lit"], "seen": report["seen"],
                                   "message": "该轮点亮针数与实测针数不同，双射不可能同时满足两端。"})
    for mask in sorted(set(in_groups) | set(out_groups)):
        left_pins = in_groups.get(mask, [])
        right_pins = out_groups.get(mask, [])
        if len(left_pins) != len(right_pins):
            contradictions.append({
                "kind": "signature_class", "signature": mask,
                "inputs": left_pins[:GROUP_PREVIEW], "input_count": len(left_pins),
                "outputs": right_pins[:GROUP_PREVIEW], "output_count": len(right_pins),
                "message": "同一轮次签名的输入针与输出针数量不等，没有任何双射能对上这批记录。"})
    if contradictions:
        return {"status": "conflict", "width": width, "fixture_shift": FIXTURE_SHIFT,
                "rounds": round_reports, "contradictions": contradictions}

    destinations = [0] * width
    ambiguous = []
    factorial_product = 1
    for mask, pins in sorted(in_groups.items()):
        targets = out_groups[mask]
        for pin, target in zip(pins, targets):
            destinations[pin] = target
        if len(pins) > 1:
            size = len(pins)
            value = 1
            for factor in range(2, size + 1):
                value *= factor
            factorial_product *= value
            ambiguous.append({"signature": mask, "size": size,
                              "inputs": pins[:GROUP_PREVIEW],
                              "outputs": targets[:GROUP_PREVIEW],
                              "local_wirings": _factorial_text(size)})
    if ambiguous:
        suggestions = _disambiguation(width, in_groups, destinations)
        count_text = f"{factorial_product:,}"
        if len(str(factorial_product)) > 500:
            count_text = f"多解（共 {len(str(factorial_product))} 位十进制数，未全量展示）"
        return {"status": "ambiguous", "width": width, "fixture_shift": FIXTURE_SHIFT,
                "rounds": round_reports, "ambiguous_classes": ambiguous,
                "ambiguous_class_count": len(ambiguous),
                "swap_pairs": sum(1 for item in ambiguous if item["size"] == 2),
                "solution_count": count_text,
                "suggestion": suggestions}

    artifact = make(Wiring.checked(destinations), version)
    return {"status": "unique", "width": width, "fixture_shift": FIXTURE_SHIFT,
            "rounds": round_reports, "artifact": artifact.summary(),
            "wire": byte_payload(artifact.raw),
            "check": _cross_check(width, rows, destinations)}
