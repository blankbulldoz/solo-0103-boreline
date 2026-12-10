from .topology import compose, inverse, rings


def compare(reference, incoming):
    relative = compose(inverse(reference.wiring), incoming.wiring)
    movement = list(rings(relative))
    return {"same_bytes": reference.receipt == incoming.receipt,
            "same_wiring": not movement, "rings": movement,
            "moved": sum(len(ring) for ring in movement)}
