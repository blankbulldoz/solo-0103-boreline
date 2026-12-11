"""Supplementary probe-table planning for the bench work order.

The merged review names the output pins that no round ever covered (the blind
spots).  The shift supplies up to 32 optional probe tables, each with an id
and the output pins its probe can see.  This module finds the *minimum*
number of tables whose visible ranges cover every blind pin (an exact set
cover, not a greedy approximation) and applies the remaining-rounds budget:
if the minimum needs more rounds than the shift has left -- or no table set
can cover a blind pin -- the shift cannot finish verification.

A planned selection is only a plan: pins it would cover stay unverified until
the actual supplementary readings are submitted through ``bench``.
"""

from .faults import Refusal
from .limits import MAX_ROUNDS
from .pulse import check_pin_list

MAX_CANDIDATES = 32


def validate_remaining(remaining):
    if remaining is None:
        return None
    if type(remaining) is not int or not 0 <= remaining <= MAX_ROUNDS:
        raise Refusal("plan_remaining", "当班剩余轮数须为 0 至 32 的整数。")
    return remaining


def validate_candidates(candidates, width):
    if not isinstance(candidates, list) or not 1 <= len(candidates) <= MAX_CANDIDATES:
        raise Refusal("plan_candidates", "可选补测表须为 1 至 32 项的数组。")
    tables = []
    seen_ids = set()
    for position, item in enumerate(candidates, 1):
        if not isinstance(item, dict):
            raise Refusal("plan_candidate_shape",
                          f"第 {position} 张补测表须为含 id 与 scope 的对象。")
        candidate_id = item.get("id")
        if type(candidate_id) is not str or not candidate_id.strip() or len(candidate_id) > 64:
            raise Refusal("plan_candidate_id",
                          f"第 {position} 张补测表缺少合法编号（1 至 64 字符字符串）。")
        if candidate_id in seen_ids:
            raise Refusal("plan_candidate_id_dup", f"补测编号重复：{candidate_id}。")
        seen_ids.add(candidate_id)
        if "scope" not in item:
            raise Refusal("plan_candidate_scope", f"补测表 {candidate_id} 缺少可见范围 scope。")
        scope = check_pin_list(
            item["scope"], width, what="补测可见范围针号",
            shape_code="plan_scope_shape", count_code="plan_scope_count",
            pin_code="plan_scope_pin", repeat_code="plan_scope_repeat")
        tables.append({"id": candidate_id, "scope": sorted(scope), "scope_set": scope})
    return tables


def _minimum_cover(masks):
    """Return the sorted candidate indices of a minimum-cardinality cover.

    Exact branch-and-bound over the blind-pin bit masks.  Branching on the
    first uncovered pin with the fewest covering tables is complete: every
    cover must pick one of those tables.  Ties are broken by the
    lexicographically smallest sorted index tuple, which makes the suggested
    ids deterministic for identical coverage.
    """
    count = len(masks)
    full = 0
    for mask in masks:
        full |= mask
    # The caller guarantees the union is the full blind mask, but compute the
    # target as the OR of the restricted masks here.
    target = full

    def greedy_seed():
        covered = 0
        chosen = []
        while covered != target:
            best_index = None
            best_gain = 0
            for index, mask in enumerate(masks):
                gain = (mask & ~covered).bit_count()
                if gain > best_gain:
                    best_gain = gain
                    best_index = index
            if best_index is None:
                return None
            chosen.append(best_index)
            covered |= masks[best_index]
        return tuple(sorted(chosen))

    best = greedy_seed()
    best_size = len(best) if best is not None else count + 1

    def search(covered, chosen_set, chosen_list):
        nonlocal best, best_size
        if covered == target:
            choice = tuple(sorted(chosen_list))
            size = len(choice)
            if size < best_size or (size == best_size and (best is None or choice < best)):
                best = choice
                best_size = size
            return
        if len(chosen_list) >= best_size:
            return

        remaining_bits = target & ~covered
        branch_options = None
        bit = remaining_bits
        while bit:
            pin_bit = bit & -bit
            bit -= pin_bit
            options = [index for index, mask in enumerate(masks)
                       if index not in chosen_set and mask & pin_bit]
            if not options:
                return
            if branch_options is None or len(options) < len(branch_options):
                branch_options = options
                if len(options) == 1:
                    break
        for index in branch_options:  # ascending candidate order
            search(covered | masks[index], chosen_set | {index}, chosen_list + [index])

    search(0, set(), [])
    return best


def plan_coverage(width, blind_pins, candidates, remaining=None):
    remaining = validate_remaining(remaining)
    tables = validate_candidates(candidates, width)

    blind = sorted(set(blind_pins))
    for pin in blind:
        if type(pin) is not int or not 0 <= pin < width:
            raise Refusal("plan_blind_pin", "盲区针号含本片范围之外的值。")

    bit_of = {pin: 1 << position for position, pin in enumerate(blind)}
    full_mask = (1 << len(blind)) - 1
    masks = []
    union = 0
    for table in tables:
        mask = 0
        for pin in table["scope"]:
            bit = bit_of.get(pin)
            if bit is not None:
                mask |= bit
        table["mask"] = mask
        masks.append(mask)
        union |= mask

    catalog = [
        {"id": table["id"], "scope": table["scope"],
         "covers": [pin for pin in blind if table["mask"] & bit_of[pin]]}
        for table in tables
    ]
    missing_pins = [pin for pin in blind if not (union & bit_of[pin])]

    if not blind:
        minimum = 0
        choice = ()
        feasible = True
        selection = []
    elif missing_pins:
        minimum = None
        choice = None
        feasible = False
        selection = []
    else:
        choice = _minimum_cover(masks)
        minimum = len(choice)
        feasible = True
        selection = [catalog[index] for index in choice]

    if remaining is None:
        within = None
        budget_text = "未给当班剩余轮数，仅给出最少轮数。"
    else:
        within = feasible and minimum <= remaining
        budget_text = f"当班剩余 {remaining} 轮。"

    if not feasible:
        verdict = "本班无法核清"
        reason = ("以下盲区针没有任何候选表覆盖：" + "、".join(map(str, missing_pins))
                  + "；候选表无法补齐全部盲区。" + budget_text)
    elif within:
        verdict = "可在当班剩余轮数内核清"
        ids = "、".join(item["id"] for item in selection)
        reason = (f"最少需要 {minimum} 轮（建议编号：{ids}），"
                  f"不超过当班剩余 {remaining} 轮，实测回来后即可逐针复核。")
    else:
        verdict = "本班无法核清"
        reason = (f"补齐全部盲区最少需要 {minimum} 轮（建议编号："
                  + "、".join(item["id"] for item in selection)
                  + f"），超出当班剩余 {remaining} 轮。")

    return {
        "blind": blind,
        "remaining_rounds": remaining,
        "candidates": catalog,
        "feasible": feasible,
        "minimum_rounds": minimum,
        "selection": selection,
        "missing_pins": missing_pins,
        "within_remaining": within,
        "verdict": verdict,
        "reason": reason,
        # Planned coverage is not evidence: the caller must submit real readings.
        "planned_only": True,
    }
