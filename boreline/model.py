"""A total bijection with an unambiguous side and logical identity."""

from dataclasses import dataclass
from hashlib import sha256
from struct import pack

from .faults import Refusal
from .limits import MAX_PINS


@dataclass(frozen=True)
class Wiring:
    destinations: tuple

    @property
    def width(self):
        return len(self.destinations)

    @property
    def identity(self):
        canonical = pack(f">{self.width}H", *self.destinations)
        return sha256(b"boreline-map\0" + canonical).hexdigest()

    @classmethod
    def checked(cls, destinations, offset_for=None):
        width = len(destinations)
        if not 1 <= width <= MAX_PINS:
            raise Refusal("width", "针位数量超出字片约定。")
        seen = bytearray(width)
        for index, pin in enumerate(destinations):
            offset = offset_for(index) if offset_for else None
            if type(pin) is not int or not 0 <= pin < width:
                raise Refusal("pin_range", "针号超出本片范围。", offset)
            if seen[pin]:
                raise Refusal("duplicate_pin", "多个输入指向同一输出。", offset)
            seen[pin] = 1
        return cls(tuple(destinations))


def same_width(first, second):
    if first.width != second.width:
        raise Refusal("joint_width", "两张字片的针位数量不一致。")
