"""Round-by-round lighting observations with per-round visible ranges.

Each round declares the input pins that are lit (``light``) and the output
pins actually read (``seen``).  A probe table may only see part of the output
domain, so a round may additionally carry ``scope``: the output pins that the
probe covered in that round.  Pins outside ``scope`` are *not* judgements of
missing lights -- they are simply unobserved.  Records without ``scope`` are
legacy records and are treated as fully visible.

The HTTP operation stays successful for explainable reading discrepancies;
the merged review keeps every round's evidence and round numbers so an error
inside an earlier visible range remains queryable after a later correct read.
"""

from dataclasses import dataclass

from .faults import Refusal
from .limits import MAX_OBSERVATIONS, MAX_ROUNDS

ROUND_KEYS = {"light", "seen", "scope", "tag"}
MAX_TAG = 64


def check_pin_list(values, width, *, what="针号", shape_code="pulse_shape",
                   count_code="pulse_count", pin_code="pulse_pin",
                   repeat_code="pulse_repeat"):
    """Validate a pin array and return the de-duplicated set of pin numbers."""
    if not isinstance(values, list):
        raise Refusal(shape_code, f"{what}必须写为数组。")
    if len(values) > width:
        raise Refusal(count_code, f"单轮{what}数量超过本片容量。")
    pins = set()
    for pin in values:
        if type(pin) is not int or not 0 <= pin < width:
            raise Refusal(pin_code, f"{what}含本片范围之外的针号。")
        if pin in pins:
            raise Refusal(repeat_code, f"同一轮同一端的{what}重复。")
        pins.add(pin)
    return pins


def _check_pins(values, width):
    return check_pin_list(values, width)


def _check_tag(tag):
    if tag is None:
        return None
    if type(tag) is not str or not tag.strip() or len(tag) > MAX_TAG:
        raise Refusal("pulse_tag", f"轮次编号须为 1 至 {MAX_TAG} 字符的字符串。")
    return tag


@dataclass(frozen=True)
class RoundView:
    index: int
    tag: object
    width: int
    light: frozenset
    expected: frozenset
    seen: frozenset
    # None means a legacy record: the whole output domain was visible.
    scope: object
    missing: tuple
    extra: tuple
    not_visible: tuple
    contradiction: tuple

    @property
    def visible(self):
        return frozenset(range(self.width)) if self.scope is None else self.scope

    def public(self):
        return {
            "round": self.index,
            "tag": self.tag,
            "scope": None if self.scope is None else sorted(self.scope),
            "scope_full": self.scope is None,
            "expected": sorted(self.expected),
            "missing": list(self.missing),
            "extra": list(self.extra),
            "not_visible": list(self.not_visible),
            "contradiction": list(self.contradiction),
            "matches": not (self.missing or self.extra or self.contradiction),
        }


def evaluate_round(wiring, row, index):
    if not isinstance(row, dict):
        raise Refusal("pulse_shape", "每轮记录必须是对象。")
    keys = set(row)
    if not {"light", "seen"} <= keys or not keys <= ROUND_KEYS:
        raise Refusal("pulse_shape",
                      "每轮均需填写点亮与实测输出；可选字段仅支持 scope（可见范围）与 tag（轮次编号）。")
    tag = _check_tag(row.get("tag"))
    light = _check_pins(row["light"], wiring.width)
    seen = _check_pins(row["seen"], wiring.width)
    has_scope = "scope" in row and row["scope"] is not None
    if has_scope:
        scope = check_pin_list(
            row["scope"], wiring.width, what="可见范围针号",
            shape_code="pulse_scope_shape", count_code="pulse_scope_count",
            pin_code="pulse_scope_pin", repeat_code="pulse_scope_repeat")
    else:
        scope = None

    expected = {wiring.destinations[pin] for pin in light}
    visible = set(range(wiring.width)) if scope is None else scope
    in_scope_expected = expected & visible
    # 少亮：预期点亮且在本轮可见范围内，却没有读到。
    missing = sorted(in_scope_expected - seen)
    # 多亮：读到了预期之外、且在可见范围内的输出。
    extra = sorted((seen & visible) - expected)
    # 预期但本轮探头覆盖不到：不是缺失判定，只是未观测。
    not_visible = sorted(expected - visible)
    # 实测列出了声明可见范围以外的针：本轮记录自相矛盾。
    contradiction = sorted(seen - visible)
    return RoundView(
        index=index, tag=tag, width=wiring.width, light=frozenset(light),
        expected=frozenset(expected), seen=frozenset(seen),
        scope=None if scope is None else frozenset(scope),
        missing=tuple(missing), extra=tuple(extra),
        not_visible=tuple(not_visible), contradiction=tuple(contradiction))


def merge_review(views):
    """Merge evidence of rounds sharing one lighting group.

    Round numbers are preserved on every finding and on every pin's basis so
    that a later correct read cannot hide an earlier in-scope discrepancy.
    """
    order = []
    groups = {}
    for view in views:
        key = tuple(sorted(view.light))
        if key not in groups:
            groups[key] = []
            order.append(key)
        groups[key].append(view)

    group_reports = []
    contradictions = []
    verified_union = set()
    blind_union = set()

    for group_number, key in enumerate(order, 1):
        group_views = groups[key]
        expected = set()
        for view in group_views:
            expected |= view.expected

        pins = []
        verified = []
        never_covered = []
        for pin in sorted(expected):
            coverage_rounds = []
            seen_rounds = []
            miss_rounds = []
            contradiction_rounds = []
            basis = []
            for view in group_views:
                visible = view.visible
                if pin in visible:
                    coverage_rounds.append(view.index)
                if pin in view.seen and pin in visible:
                    seen_rounds.append(view.index)
                if pin in visible and pin not in view.seen:
                    miss_rounds.append(view.index)
                if pin in view.seen and pin not in visible:
                    contradiction_rounds.append(view.index)
                    observation = "contradiction"
                elif pin in view.seen:
                    observation = "seen"
                elif pin in visible:
                    observation = "missing"
                else:
                    observation = "out_of_scope"
                basis.append({"round": view.index, "tag": view.tag,
                              "observation": observation})

            if seen_rounds:
                status = "verified"
                verified.append(pin)
            elif miss_rounds:
                status = "fewer_lit"
            else:
                status = "never_covered"
                never_covered.append(pin)

            pins.append({
                "pin": pin,
                "status": status,
                "coverage_rounds": coverage_rounds,
                "seen_rounds": seen_rounds,
                "miss_rounds": miss_rounds,
                "contradiction_rounds": contradiction_rounds,
                "basis": basis,
            })

        extra_map = {}
        for view in group_views:
            for pin in view.extra:
                extra_map.setdefault(pin, []).append(view.index)
        more_lit = [{"pin": pin, "rounds": rounds_}
                    for pin, rounds_ in sorted(extra_map.items())]
        fewer_lit = [{"pin": pin["pin"], "rounds": pin["miss_rounds"]}
                     for pin in pins if pin["miss_rounds"]]
        group_contradictions = [
            {"round": view.index, "tag": view.tag, "pins": list(view.contradiction)}
            for view in group_views if view.contradiction
        ]
        contradictions.extend(group_contradictions)
        verified_union.update(verified)
        blind_union.update(never_covered)

        group_reports.append({
            "group": group_number,
            "light": list(key),
            "expected": sorted(expected),
            "rounds": [view.index for view in group_views],
            "verified": verified,
            "fewer_lit": fewer_lit,
            "more_lit": more_lit,
            "never_covered": never_covered,
            "contradictions": group_contradictions,
            "pins": pins,
            "all_verified": bool(expected) and all(
                pin["status"] == "verified" for pin in pins),
            "clean": not fewer_lit and not more_lit and not group_contradictions,
        })

    return {
        "groups": group_reports,
        "verified_pins": sorted(verified_union),
        "blind_pins": sorted(blind_union),
        "contradictions": contradictions,
        "has_contradiction": bool(contradictions),
    }


def bench(wiring, rounds, label=None):
    if not isinstance(rounds, list) or not 1 <= len(rounds) <= MAX_ROUNDS:
        raise Refusal("pulse_rounds", "请提供 1 至 32 轮点亮记录。")
    label = _check_tag(label)
    views = []
    observations = 0
    for index, row in enumerate(rounds, 1):
        view = evaluate_round(wiring, row, index)
        observations += len(view.light) + len(view.seen)
        if view.scope is not None:
            observations += len(view.scope)
        if observations > MAX_OBSERVATIONS:
            raise Refusal("pulse_limit", "本次读数总量超过上限。")
        views.append(view)
    results = [view.public() for view in views]
    return {
        "label": label,
        "matches": all(result["matches"] for result in results),
        "rounds": results,
        "review": merge_review(views),
    }
