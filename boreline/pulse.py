from .faults import Refusal
from .limits import MAX_OBSERVATIONS, MAX_ROUNDS


def _check_pins(values, width):
    if not isinstance(values, list):
        raise Refusal("pulse_shape", "每轮针号必须写为数组。")
    if len(values) > width:
        raise Refusal("pulse_count", "单轮针数超过本片容量。")
    pins = set()
    for pin in values:
        if type(pin) is not int or not 0 <= pin < width:
            raise Refusal("pulse_pin", "读数含本片范围之外的针号。")
        if pin in pins:
            raise Refusal("pulse_repeat", "同一轮同一端的针号重复。")
        pins.add(pin)
    return pins


def bench(wiring, rounds):
    if not isinstance(rounds, list) or not 1 <= len(rounds) <= MAX_ROUNDS:
        raise Refusal("pulse_rounds", "请提供 1 至 32 轮点亮记录。")
    results = []
    observations = 0
    for index, row in enumerate(rounds, 1):
        if not isinstance(row, dict) or set(row) != {"light", "seen"}:
            raise Refusal("pulse_shape", "每轮均需填写点亮与实测输出。")
        light = _check_pins(row["light"], wiring.width)
        seen = _check_pins(row["seen"], wiring.width)
        observations += len(light) + len(seen)
        if observations > MAX_OBSERVATIONS:
            raise Refusal("pulse_limit", "本次读数总量超过上限。")
        expected = {wiring.destinations[pin] for pin in light}
        results.append({"round": index, "expected": sorted(expected),
                        "missing": sorted(expected - seen), "extra": sorted(seen - expected)})
    return {"matches": all(not r["missing"] and not r["extra"] for r in results), "rounds": results}
