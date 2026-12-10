from .faults import Refusal
from .topology import inverse


def follow(wiring, side, pin):
    if side not in ("in", "out"):
        raise Refusal("side", "请选择起始端。")
    if type(pin) is not int or not 0 <= pin < wiring.width:
        raise Refusal("trace_pin", "起始针号不在字片范围内。")
    active = wiring if side == "in" else inverse(wiring)
    return {"side": side, "pin": pin, "opposite": active.destinations[pin]}
