"""最少改针的一次改接：在准用口表下求最小费用、字典序最小的置换。

原字片是输入针到输出口的双射。未列入准用口表的针保持原接法；列入的针
只能接到各自准用的输出口。费用为改动针数（接原口为 0，其余准用口为 1），
先求改动最少的完美匹配，再在全部最优解中取按输入针从小到大的输出序列
字典序最小者。

可行性先用 Hopcroft-Karp 在真实准用边上判定，不可行时由自由针的可达
邻域给出 Hall 冲突见证。可行后用稀疏匈牙利标号法求最小费用完美匹配：
松弛只走每行真实邻接边，并以活跃列、树列两个列表替代全列扫描；标号
u[针]、v[口] 满足 u+v <= 费用且匹配边取等，取等边构成等势子图。字典序
阶段在等势子图上逐针固定，用增量交替路为每根针取最小可行口。
"""

from collections import deque

from .faults import Refusal
from .model import Wiring
from .limits import MAX_PINS

import sys as _sys
_sys.setrecursionlimit(MAX_PINS * 2 + 100)


class Unreachable(Refusal):
    """无法交付：携带可复核的 Hall 冲突证据。"""

    def __init__(self, witness):
        super().__init__("no_delivery", "准用口表无法交付一张全表双射字片。")
        self.witness = witness

    def public(self):
        payload = super().public()
        payload["conflict"] = self.witness
        return payload


def parse_admit(data, width):
    raw = data.get("admit")
    if not isinstance(raw, dict):
        raise Refusal("admit_shape", "请以对象给出各输入针的准用输出口表。")
    if len(raw) > width:
        raise Refusal("admit_shape", "准用口表的针号多于字片针位。")
    table = {}
    for key, ports in raw.items():
        if not isinstance(key, str) or not key.isascii() or not key.isdecimal():
            raise Refusal("admit_pin", "准用口表的针号须为非负整数字符串。")
        pin = int(key)
        if not 0 <= pin < width:
            raise Refusal("admit_pin", "准用口表含超出字片范围的针号。")
        if not isinstance(ports, list) or not ports:
            raise Refusal("admit_ports", "每根针的准用口须为非空数组。")
        allowed = []
        for port in ports:
            if type(port) is not int or not 0 <= port < width:
                raise Refusal("admit_ports", "准用输出口超出字片范围。")
            if port not in allowed:
                allowed.append(port)
        table[pin] = allowed
    return table


def _feasibility(edges, m):
    """Hopcroft-Karp 判定真实准用边是否存在完美匹配，返回 (是否可行, 可达左集)。"""
    adjacency = [[right for right, _cost in choices] for choices in edges]
    pair_left = [-1] * m
    pair_right = [-1] * m

    def layered():
        distance = [-1] * m
        queue = deque()
        for left in range(m):
            if pair_left[left] == -1:
                distance[left] = 0
                queue.append(left)
        found = -1
        while queue:
            left = queue.popleft()
            if found != -1 and distance[left] >= found:
                continue
            for right in adjacency[left]:
                holder = pair_right[right]
                if holder == -1:
                    found = distance[left] + 1
                elif distance[holder] == -1:
                    distance[holder] = distance[left] + 1
                    queue.append(holder)
        return found, distance

    def augment(left, distance):
        for right in adjacency[left]:
            holder = pair_right[right]
            if holder == -1 or (distance[holder] == distance[left] + 1
                                and augment(holder, distance)):
                pair_left[left] = right
                pair_right[right] = left
                return True
        distance[left] = -1
        return False

    while True:
        found, distance = layered()
        if found == -1:
            break
        for left in range(m):
            if pair_left[left] == -1:
                augment(left, distance)

    if -1 not in pair_left:
        return True, []
    reachable = [left for left in range(m) if distance[left] != -1]
    # layered 结束后的 distance 只反映最后一层；重扫一次自由左可达集。
    seen_left = bytearray(m)
    seen_right = bytearray(m)
    stack = [left for left in range(m) if pair_left[left] == -1]
    for left in stack:
        seen_left[left] = 1
    while stack:
        left = stack.pop()
        for right in adjacency[left]:
            if seen_right[right]:
                continue
            seen_right[right] = 1
            holder = pair_right[right]
            if holder != -1 and not seen_left[holder]:
                seen_left[holder] = 1
                stack.append(holder)
    return False, [left for left in range(m) if seen_left[left]]


def _min_cost_matching(edges, m):
    """0/1 权二分图最小费用完美匹配（稀疏匈牙利标号法）。

    先由 Hopcroft-Karp 确认真实准用边存在完美匹配（同时给出 Hall 见证的
    可达左集），再用 e-maxx 匈牙利标号法。松弛只走每行真实邻接边，并用
    「活跃列」（取得过有限松弛的口）与「树列」（交替树中的口）两个列表
    替代全列扫描，使复杂度随真实边数而非 m² 增长。标号 u[左]、v[右]
    满足 u[left] + v[right] <= 费用，匹配边取等，等势子图即取等的边。
    返回 (左->右匹配, 费用, u, v, None)；不可行时匹配为 None。
    """
    feasible, reachable = _feasibility(edges, m)
    if not feasible:
        return None, 0, None, None, reachable

    barrier = m + 1
    u = [0] * (m + 1)
    v = [0] * (m + 1)
    p = [0] * (m + 1)    # p[右] = 匹配到该右节点的左节点
    way = [0] * (m + 1)  # way[右] = 增广路上该右节点的前驱右节点

    for root in range(1, m + 1):
        p[0] = root
        min_slack = [barrier] * (m + 1)
        used = bytearray(m + 1)
        active = []  # 取得过有限松弛值的右节点
        tree = []    # 已进入交替树的右节点（含虚拟列 0）
        column = 0
        while True:
            used[column] = 1
            tree.append(column)
            row = p[column]
            row_dual = u[row]
            delta = barrier
            next_column = 0
            for right, edge_cost in edges[row - 1]:
                j = right + 1
                if used[j]:
                    continue
                current = edge_cost - row_dual - v[j]
                if current < min_slack[j]:
                    if min_slack[j] == barrier:
                        active.append(j)
                    min_slack[j] = current
                    way[j] = column
            for j in active:
                if not used[j] and min_slack[j] < delta:
                    delta = min_slack[j]
                    next_column = j
            # 树中列的对偶更新保持匹配边取等；其余活跃列只递减松弛量。
            for j in tree:
                u[p[j]] += delta
                v[j] -= delta
            for j in active:
                if not used[j]:
                    min_slack[j] -= delta
            column = next_column
            if p[column] == 0:
                break

        while True:
            previous = way[column]
            p[column] = p[previous]
            column = previous
            if column == 0:
                break

    matching = [0] * m
    for right in range(1, m + 1):
        matching[p[right] - 1] = right - 1
    u_out = u[1:]
    v_out = v[1:]  # 约定 u[left] + v[right] <= cost，匹配边取等
    cost = 0
    for left, right in enumerate(matching):
        edge_cost = next((c for r, c in edges[left] if r == right), None)
        if edge_cost is None:
            raise RuntimeError("匹配使用了不存在的准用边。")
        cost += edge_cost
        if u_out[left] + v_out[right] != edge_cost:
            raise RuntimeError("匹配边不在等势子图上。")
    for left, choices in enumerate(edges):
        for right, edge_cost in choices:
            if u_out[left] + v_out[right] > edge_cost:
                raise RuntimeError("标号违反 u+v <= 费用。")
    return matching, cost, u_out, v_out, None


def _lexicographic(equality, m, initial):
    """等势子图上求字典序最小的完美匹配（逐针固定 + 增量交替路）。

    equality[left] 为该针在零约化费用子图上的右节点（已升序）。维护剩余
    针与未锁定口之间的完美匹配；处理针 left 时按口编号升序，第一个能沿
    交替增广路腾退出来的口即最小可行口，锁定后继续下一针。先序针与其口
    不参与重配。
    """
    owner = [-1] * m  # 口 -> 当前占用针
    for left, right in enumerate(initial):
        owner[right] = left
    locked = bytearray(m)
    answer = [-1] * m

    def relocate(holder, left, seen):
        # 被挤出的 holder 在剩余子图找新口；left 原占口视为空闲。
        for right in equality[holder]:
            if locked[right] or seen[right]:
                continue
            seen[right] = 1
            current = owner[right]
            if current == -1 or current == left or relocate(current, left, seen):
                owner[right] = holder
                return True
        return False

    for left in range(m):
        chosen = -1
        for right in equality[left]:
            if locked[right]:
                continue
            holder = owner[right]
            if holder == left:
                chosen = right
                break
            seen = bytearray(m)
            seen[right] = 1
            if relocate(holder, left, seen):
                owner[right] = left
                chosen = right
                break
        if chosen == -1:
            raise RuntimeError("等势子图不存在完美匹配。")
        answer[left] = chosen
        locked[chosen] = 1
    return answer


def _holder_of(original, fixed_set, port):
    for pin in fixed_set:
        if original[pin] == port:
            return pin
    return None


def _conflict(pins, admit, occupied, original, fixed_set, free_neighbors):
    ports = sorted({port for pin in pins for port in admit[pin]})
    blocked = [{"port": port, "held_by": _holder_of(original, fixed_set, port)}
               for port in ports if occupied[port]]
    open_ports = sorted(set(free_neighbors))
    return {"pins": sorted(pins), "ports": ports, "open_ports": open_ports,
            "blocked": blocked, "shortage": len(pins) - len(open_ports)}


def reconnect(artifact, data):
    """依据原字片与准用口表提出一次改接，返回 (成品字片, 实际改表)。"""
    wiring = artifact.wiring
    width = wiring.width
    original = wiring.destinations
    admit = parse_admit(data, width)

    fixed_set = [pin for pin in range(width) if pin not in admit]
    occupied = bytearray(width)
    for pin in fixed_set:
        occupied[original[pin]] = 1

    free_ports = [port for port in range(width) if not occupied[port]]
    port_index = {port: index for index, port in enumerate(free_ports)}
    mobile = sorted(admit)
    m = len(mobile)
    if m != len(free_ports):
        raise RuntimeError("固定针占用口与空闲口计数不一致。")

    edges = []
    for pin in mobile:
        choices = []
        for port in admit[pin]:
            if not occupied[port]:
                choices.append((port_index[port], 0 if port == original[pin] else 1))
        if not choices:
            witness = _conflict([pin], admit, occupied, original, fixed_set, [])
            raise Unreachable(witness)
        edges.append(choices)

    matching, cost, u, v, reachable = _min_cost_matching(edges, m)
    if matching is None:
        pins = [mobile[left] for left in reachable]
        neighbors = {free_ports[right]
                     for left in reachable for right, _cost in edges[left]}
        witness = _conflict(pins, admit, occupied, original, fixed_set, neighbors)
        if witness["shortage"] <= 0:
            raise RuntimeError("Hall 见证集合不构成冲突。")
        raise Unreachable(witness)

    equality = []
    for left, choices in enumerate(edges):
        reachable_ports = [right for right, edge_cost in choices
                           if u[left] + v[right] == edge_cost]
        reachable_ports.sort()
        equality.append(reachable_ports)
    ordered = _lexicographic(equality, m, matching)

    destinations = list(original)
    for left, right_index in enumerate(ordered):
        destinations[mobile[left]] = free_ports[right_index]
    result = Wiring.checked(destinations)

    changes = [{"pin": pin, "from": original[pin], "to": destinations[pin]}
               for pin in mobile if destinations[pin] != original[pin]]
    if len(changes) != cost:
        raise RuntimeError("改表针数与最小费用不一致。")
    report = {"changed": len(changes), "moved": len(mobile), "kept": len(fixed_set),
              "changes": changes}
    return result, report
