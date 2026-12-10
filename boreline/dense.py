from struct import pack, unpack

from .faults import Refusal
from .frame import HEADER
from .model import Wiring


def read_dense(payload, width):
    if len(payload) != 2 * width:
        raise Refusal("dense_size", "直列长度与针位数量不一致。", HEADER.size)
    return Wiring.checked(unpack(f">{width}H", payload), lambda pin: HEADER.size + pin * 2)


def write_dense(wiring):
    return pack(f">{wiring.width}H", *wiring.destinations)
