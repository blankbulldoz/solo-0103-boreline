from .model import Wiring, same_width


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
