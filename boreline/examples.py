"""Deterministic demonstration artifacts; all are synthetic BOF inputs."""

from functools import lru_cache

from .codec import make
from .faults import Refusal
from .frame import seal
from .model import Wiring
from .topology import inverse

EXAMPLES = {
    "alpha": "折列夹具 · 环列", "alpha-flat": "折列夹具 · 直列", "beta": "交列夹具 · 环列",
    "alpha-back": "折列夹具 · 反向", "identity": "八针直通", "sparse": "大阶疏环",
    "dense": "大阶长环", "dense-back": "大阶长环 · 反向", "dense-swap01": "大阶长环 · 互易 0、1 针",
    "wide-identity": "大阶直通", "magic": "坏外封标记", "short": "短尾样片", "checksum": "坏尾签",
    "inner": "尾签有效 · 环内重复", "dense-inner": "尾签有效 · 大阶环内重复",
    "integer": "尾签有效 · 整数截断", "order": "尾签有效 · 环序不符",
}


@lru_cache(maxsize=len(EXAMPLES))
def example(name):
    alpha = Wiring.checked([1, 2, 0, 4, 3, 5, 6, 7])
    if name in ("alpha", "alpha-flat", "magic", "short", "checksum"):
        raw = make(alpha, 1 if name == "alpha-flat" else 2).raw
        if name == "magic":
            return b"VOID" + raw[4:]
        if name == "short":
            return raw[:-1]
        if name == "checksum":
            return raw[:-1] + bytes([raw[-1] ^ 1])
        return raw
    if name == "beta":
        return make(Wiring.checked([0, 2, 1, 3, 4, 5, 7, 6]), 2).raw
    if name == "alpha-back":
        return make(inverse(alpha), 2).raw
    if name == "identity":
        return make(Wiring.checked(range(8)), 2).raw
    if name in ("sparse", "dense", "dense-back", "dense-swap01", "wide-identity"):
        width = 8192
        pins = list(range(width))
        if name == "sparse":
            pins[0], pins[-1] = pins[-1], pins[0]
            pins[127], pins[128] = pins[128], pins[127]
        if name in ("dense", "dense-back", "dense-swap01"):
            pins = pins[1:] + pins[:1]
        wiring = Wiring.checked(pins)
        if name == "dense-back":
            wiring = inverse(wiring)
        elif name == "dense-swap01":
            # Same order, same width, only the two leading positions exchanged.
            swapped = list(wiring.destinations)
            swapped[0], swapped[1] = swapped[1], swapped[0]
            wiring = Wiring.checked(swapped)
        return make(wiring, 2).raw
    if name in ("inner", "dense-inner"):
        return seal(2, 8, bytes([1, 3, 0, 1, 1])) if name == "inner" else \
            seal(2, 8192, b"\x01\x02\x00\x00\x00")
    if name == "integer":
        return seal(2, 8, bytes([1, 2, 0, 128]))
    if name == "order":
        return seal(2, 8, bytes([1, 2, 2, 1]))
    raise Refusal("example", "找不到该内置样片。")
