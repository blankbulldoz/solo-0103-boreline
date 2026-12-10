from .faults import Refusal
from .model import Wiring
from .topology import rings
from .varword import Cursor, varword


def read_sparse(payload, width):
    cursor = Cursor(payload)
    count = cursor.number()
    if count > width // 2:
        raise Refusal("ring_count", "环数超过本片可容纳的范围。", cursor.offset)
    destinations = list(range(width))
    used = bytearray(width)
    previous_start = -1
    for _ in range(count):
        start_offset = cursor.offset
        size = cursor.number()
        if not 2 <= size <= width:
            raise Refusal("ring_size", "环长度超出范围。", start_offset)
        ring = []
        for _ in range(size):
            offset = cursor.offset
            pin = cursor.number()
            if pin >= width:
                raise Refusal("pin_range", "针号超出本片范围。", offset)
            if used[pin]:
                raise Refusal("duplicate_pin", "同一针号在环列中重复。", offset)
            if (not ring and pin <= previous_start) or (ring and pin < ring[0]):
                raise Refusal("ring_order", "环起点或环间次序不规范。", offset)
            used[pin] = 1
            ring.append(pin)
        previous_start = ring[0]
        for source, target in zip(ring, ring[1:]):
            destinations[source] = target
        destinations[ring[-1]] = ring[0]
    cursor.finish()
    return Wiring(tuple(destinations))


def write_sparse(wiring):
    blocks = list(rings(wiring))
    payload = varword(len(blocks))
    for ring in blocks:
        payload.extend(varword(len(ring)))
        for pin in ring:
            payload.extend(varword(pin))
    return bytes(payload)
