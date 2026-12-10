"""Canonical, bounded unsigned integers in the second representation."""

from .faults import Refusal
from .frame import HEADER
from .limits import MAX_PINS


def varword(value):
    result = bytearray()
    while value >= 128:
        result.append((value & 127) | 128)
        value >>= 7
    result.append(value)
    return result


class Cursor:
    def __init__(self, payload):
        self.payload = payload
        self.position = 0

    @property
    def offset(self):
        return HEADER.size + self.position

    def number(self):
        start = self.offset
        value = 0
        for bit_offset in (0, 7, 14):
            if self.position == len(self.payload):
                raise Refusal("inner_short", "环内整数未收齐。", self.offset)
            current = self.payload[self.position]
            self.position += 1
            value |= (current & 127) << bit_offset
            if current < 128:
                if value > MAX_PINS or (bit_offset and current == 0):
                    break
                return value
        raise Refusal("integer", "环内整数超界或写法不规范。", start)

    def finish(self):
        if self.position != len(self.payload):
            raise Refusal("inner_tail", "环列尾部有未声明字节。", self.offset)
