"""A self-contained relabel history: physical endpoints survive label changes.

The fixture itself never changes.  A handover only records, for one end at a
time, which physical pin now carries which panel label.  The original artifact
travels inside the handover file, so a receiving workbench needs nothing else to
trace by the labels in use at any handover and to derive that handover's piece.
"""

from dataclasses import dataclass
from hashlib import sha256
from struct import Struct, pack
from zlib import crc32, compress, decompressobj

from .codec import make, verify
from .faults import Refusal
from .limits import MAX_HANDOVER, MAX_HANDOVER_RAW, MAX_PINS, MAX_HANDOVER_STAGES
from .model import Wiring
from .topology import inverse
from .varword import varword

MAGIC = b"BHL1"
FORMAT_VERSION = 1
HEADER = Struct(">4sBHI")
FOOTER = Struct(">I")
SIDES = ("input", "output")
SIDE_TEXT = {"input": "输入端", "output": "输出端"}
OPS = ("shift", "swap", "restore", "changes")


class Reader:
    """Bounded reader for the decompressed handover payload."""

    def __init__(self, payload):
        self.payload = payload
        self.position = 0

    def take(self, count):
        end = self.position + count
        if end > len(self.payload):
            raise Refusal("handover_inner", "交接文件内容未收齐。", self.position)
        chunk = self.payload[self.position:end]
        self.position = end
        return chunk

    def byte(self):
        return self.take(1)[0]

    def u16(self):
        return int.from_bytes(self.take(2), "big")

    def u32(self):
        return int.from_bytes(self.take(4), "big")

    def number(self):
        start = self.position
        value = 0
        for shift in (0, 7, 14):
            if self.position == len(self.payload):
                raise Refusal("handover_inner", "交接文件整数未收齐。", self.position)
            current = self.payload[self.position]
            self.position += 1
            value |= (current & 127) << shift
            if current < 128:
                if value > MAX_PINS or (shift and current == 0):
                    break
                return value
        raise Refusal("handover_word", "交接文件整数超界或写法不规范。", start)

    def finish(self):
        if self.position != len(self.payload):
            raise Refusal("handover_tail", "交接文件尾部有未声明字节。", self.position)


def _identity(width):
    return {pin: pin for pin in range(width)}


def _labels(state, width):
    """Canonical labels indexed by physical pin."""
    labels = [0] * width
    for label, pin in state.items():
        labels[pin] = label
    return labels


def _label_digest(state, width):
    return sha256(b"boreline-labels\0" + pack(f">{width}H", *_labels(state, width))).hexdigest()


def _number(value, code, message, side, index):
    if type(value) is not int or not 0 <= value < MAX_PINS:
        raise Refusal(code, message, side=side, stage=index)
    return value


def _int_list(value, code, message, side, index):
    if not isinstance(value, (list, tuple)):
        raise Refusal(code, message, side=side, stage=index)
    result = []
    for item in value:
        if type(item) is not int:
            raise Refusal(code, message, side=side, stage=index)
        result.append(item)
    return result


def _apply(state, changes, keep, width, side, index):
    """Apply one end's relabeling; changes maps new label -> current label."""
    changes = {new: old for new, old in changes.items() if new != old}
    if len(set(changes.values())) != len(changes):
        repeated = next(old for old in changes.values()
                        if list(changes.values()).count(old) > 1)
        raise Refusal("handover_source",
                      f"{SIDE_TEXT[side]} · 第 {index} 次交接有两个待贴号取自同一原号 {repeated}。",
                      side=side, label=repeated, stage=index)
    for old in changes.values():
        if old not in state:
            raise Refusal("handover_source",
                          f"{SIDE_TEXT[side]} · 第 {index} 次交接的原号 {old} 当前没有标签。",
                          side=side, label=old, stage=index)
    removed = set(changes.values())
    for label in keep:
        if label in removed:
            raise Refusal("label_reserved",
                          f"{SIDE_TEXT[side]} · 第 {index} 次交接的保留号 {label} 被换标挪动。",
                          side=side, label=label, stage=index)
    remaining = {label: pin for label, pin in state.items() if label not in removed}
    for new in sorted(changes):
        if new in remaining:
            if new in keep:
                raise Refusal("label_reserved",
                              f"{SIDE_TEXT[side]} · 第 {index} 次交接的待贴号 {new} 与保留号冲突。",
                              side=side, label=new, stage=index)
            raise Refusal("label_collision",
                          f"{SIDE_TEXT[side]} · 第 {index} 次交接的待贴号 {new} 已有针在使用。",
                          side=side, label=new, stage=index)
    result = remaining
    for new, old in changes.items():
        result[new] = state[old]
    for label in keep:
        if label not in result:
            raise Refusal("keep_missing",
                          f"{SIDE_TEXT[side]} · 第 {index} 次交接的保留号 {label} 换标后不存在。",
                          side=side, label=label, stage=index)
    if len(result) != width:
        raise Refusal("handover_state", "换标结果不再覆盖全部针位。", side=side, stage=index)
    return result


def _spec_changes(part, state, width, side, index):
    """Turn one end's declarative spec into a compact canonical relabel op."""
    if not isinstance(part, dict):
        raise Refusal("handover_spec", "每一端的换标须写成对象。", side=side, stage=index)
    unknown = set(part) - set(OPS) - {"keep"}
    if unknown:
        raise Refusal("handover_spec", f"无法识别的换标项：{sorted(unknown)[0]}。",
                      side=side, stage=index)
    chosen = [name for name in OPS if name in part]
    if len(chosen) > 1:
        raise Refusal("handover_spec", "每次交接的每一端只能选择一种换标写法。",
                      side=side, stage=index)
    op = None
    if "shift" in part:
        spec = part["shift"]
        if not isinstance(spec, (list, tuple)) or len(spec) != 3 or any(type(v) is not int for v in spec):
            raise Refusal("handover_spec", "循环挪号须写为 [起, 止, 位移]。", side=side, stage=index)
        start, stop, by = spec
        if not 0 <= start < stop <= width:
            raise Refusal("handover_spec", "循环挪号的区间超出本片范围。", side=side, stage=index)
        if by == 0 or by % (stop - start) == 0:
            raise Refusal("handover_spec", "循环挪号的位移须使区间内至少移动一位。",
                          side=side, stage=index)
        op = ("shift", start, stop, by)
    elif "swap" in part:
        spec = part["swap"]
        if not isinstance(spec, (list, tuple)) or len(spec) != 2 or any(type(v) is not int for v in spec):
            raise Refusal("handover_spec", "两两互换须写为 [起, 止]。", side=side, stage=index)
        start, stop = spec
        if not 0 <= start < stop <= width or (stop - start) % 2:
            raise Refusal("handover_spec", "两两互换的区间须为片内的偶数长度。", side=side, stage=index)
        op = ("swap", start, stop)
    elif "restore" in part and part["restore"] is not True:
        raise Refusal("handover_spec", "换回原号须写为 restore: true。", side=side, stage=index)
    elif part.get("restore"):
        op = ("restore",)
    elif "changes" in part:
        values = part["changes"]
        if isinstance(values, dict):
            pairs = list(values.items())
        elif isinstance(values, (list, tuple)):
            pairs = list(values)
        else:
            raise Refusal("handover_change", "改过的号须写成 [新号, 原号] 数组。",
                          side=side, stage=index)
        changes = {}
        for pair in pairs:
            if not isinstance(pair, (list, tuple)) or len(pair) != 2:
                raise Refusal("handover_change", "改过的号须写成 [新号, 原号] 数组。",
                              side=side, stage=index)
            new = _number(pair[0], "handover_change", "待贴号超出本片范围。", side, index)
            old = _number(pair[1], "handover_change", "原号超出本片范围。", side, index)
            if new >= width or old >= width:
                raise Refusal("handover_change", "改过的号超出本片范围。",
                              side=side, label=new if new >= width else old, stage=index)
            if new in changes:
                raise Refusal("handover_change", f"待贴号 {new} 重复出现。",
                              side=side, label=new, stage=index)
            changes[new] = old
        op = ("changes", tuple(sorted(changes.items())))
    elif chosen:
        raise Refusal("handover_spec", f"换标项 {chosen[0]} 写法不完整。", side=side, stage=index)

    keep = _int_list(part.get("keep", []), "handover_keep", "保留号须写为针号数组。",
                     side, index)
    for label in keep:
        _number(label, "handover_keep", "保留号超出本片范围。", side, index)
        if label >= width:
            raise Refusal("handover_keep", "保留号超出本片范围。",
                          side=side, label=label, stage=index)
    if len(set(keep)) != len(keep):
        raise Refusal("handover_keep", "同一保留号重复出现。", side=side, stage=index)
    return op, tuple(sorted(keep))


def _changes(op, state, width, side, index):
    """Expand a compact relabel op into new-label -> current-label pairs."""
    if op is None:
        return {}
    if op[0] == "shift":
        _, start, stop, by = op
        span = stop - start
        return {old: start + ((old - start + by) % span) for old in range(start, stop)}
    if op[0] == "swap":
        _, start, stop = op
        changes = {}
        for old in range(start, stop, 2):
            changes[old + 1] = old
            changes[old] = old + 1
        return changes
    if op[0] == "restore":
        return {pin: label for label, pin in state.items()}
    return dict(op[1])


def _encode_stages(base_raw, stages):
    payload = bytearray()
    payload.append(len(stages))
    payload.extend(pack(">I", len(base_raw)))
    payload.extend(base_raw)
    for stage in stages:
        for side in SIDES:
            part = stage[side]
            op = part["op"]
            if op is None:
                payload.append(0)
            elif op[0] == "shift":
                payload.append(1)
                for value in op[1:]:
                    payload.extend(varword(value))
            elif op[0] == "swap":
                payload.append(2)
                for value in op[1:]:
                    payload.extend(varword(value))
            elif op[0] == "restore":
                payload.append(3)
            else:
                payload.append(4)
                payload.extend(pack(">H", len(op[1])))
                for new, old in op[1]:
                    payload.extend(varword(new))
                    payload.extend(varword(old))
            keep = part["keep"]
            payload.extend(pack(">H", len(keep)))
            for label in keep:
                payload.extend(varword(label))
    return bytes(payload)


def _read_stage(reader, width, side, index):
    kind = reader.byte()
    if kind == 0:
        op = None
    elif kind == 1:
        start = reader.number()
        stop = reader.number()
        by = reader.number()
        if not 0 <= start < stop <= width or by % (stop - start) == 0:
            raise Refusal("handover_spec", "循环挪号的区间或位移不规范。",
                          side=side, stage=index)
        op = ("shift", start, stop, by)
    elif kind == 2:
        start = reader.number()
        stop = reader.number()
        if not 0 <= start < stop <= width or (stop - start) % 2:
            raise Refusal("handover_spec", "两两互换的区间须为片内的偶数长度。",
                          side=side, stage=index)
        op = ("swap", start, stop)
    elif kind == 3:
        op = ("restore",)
    elif kind == 4:
        amount = reader.u16()
        if amount > width:
            raise Refusal("handover_inner", "换标条数超过本片针位。", side=side, stage=index)
        changes = {}
        previous = -1
        for _ in range(amount):
            new = reader.number()
            old = reader.number()
            if new <= previous:
                raise Refusal("handover_order", "换标记录未按待贴号递增。",
                              side=side, stage=index, label=new)
            previous = new
            if new >= width or old >= width:
                raise Refusal("handover_change", "换标记录含本片范围之外的针号。",
                              side=side, stage=index, label=new if new >= width else old)
            changes[new] = old
        op = ("changes", tuple(changes.items()))
    else:
        raise Refusal("handover_op", "无法识别的换标写法。", side=side, stage=index)
    keep_amount = reader.u16()
    if keep_amount > width:
        raise Refusal("handover_inner", "保留号条数超过本片针位。", side=side, stage=index)
    keep = []
    previous = -1
    for _ in range(keep_amount):
        label = reader.number()
        if label <= previous or label >= width:
            raise Refusal("handover_order", "保留号未按升序记录或超出本片范围。",
                          side=side, stage=index, label=label)
        previous = label
        keep.append(label)
    return {"op": op, "keep": tuple(keep)}


def _seal(width, payload):
    packed = compress(payload, 9)
    prefix = HEADER.pack(MAGIC, FORMAT_VERSION, width, len(packed)) + packed
    raw = prefix + FOOTER.pack(crc32(prefix))
    if len(raw) > MAX_HANDOVER:
        raise Refusal("handover_limit",
                      f"交接文件为 {len(raw)} 字节，超过 40 KiB 上限。", MAX_HANDOVER)
    return raw


def _decode(raw):
    """Open the envelope and return (width, base artifact, canonical stages)."""
    if len(raw) > MAX_HANDOVER:
        raise Refusal("handover_limit", "交接文件超过 40 KiB 上限。", MAX_HANDOVER)
    if len(raw) < HEADER.size:
        raise Refusal("handover_short", "交接文件首部未收齐。", len(raw))
    magic, version, width, size = HEADER.unpack_from(raw)
    if magic != MAGIC:
        raise Refusal("handover_magic", "交接文件标记不匹配。", 0)
    if version != FORMAT_VERSION:
        raise Refusal("handover_version", "工位无法读取该代交接文件。", 4)
    if not 1 <= width <= MAX_PINS:
        raise Refusal("handover_width", "交接文件的针位数量超出范围。", 5)
    end = HEADER.size + size
    expected = end + FOOTER.size
    if expected > MAX_HANDOVER:
        raise Refusal("handover_limit", "交接文件超过 40 KiB 上限。", 7)
    if len(raw) != expected:
        raise Refusal("handover_size", "交接文件长度与声明不符。", min(len(raw), expected))
    view = memoryview(raw)
    if crc32(view[:end]) != FOOTER.unpack_from(view, end)[0]:
        raise Refusal("handover_crc", "交接文件尾签不匹配。", end)
    inflater = decompressobj()
    try:
        payload = inflater.decompress(view[HEADER.size:end], MAX_HANDOVER_RAW)
    except Exception as exc:  # zlib.error, and defensive against odd builds
        raise Refusal("handover_inner", "交接文件内容无法还原。", HEADER.size) from exc
    if not inflater.eof or inflater.unused_data:
        raise Refusal("handover_inner", "交接文件压缩内容之后有多余字节。", HEADER.size)

    reader = Reader(payload)
    count = reader.byte()
    if count > MAX_HANDOVER_STAGES:
        raise Refusal("handover_stages", "交接次数超过可接收上限。", 0)
    base_length = reader.u32()
    if base_length > len(payload):
        raise Refusal("handover_inner", "交接文件中的原片长度不实。", reader.position)
    base = verify(reader.take(base_length))
    if base.wiring.width != width:
        raise Refusal("handover_width", "原片的针位数量与交接文件不一致。", 5)

    stages = []
    for index in range(1, count + 1):
        stage = {}
        for side in SIDES:
            stage[side] = _read_stage(reader, width, side, index)
        stages.append(stage)
    reader.finish()
    return width, base, stages


@dataclass(frozen=True)
class Handover:
    raw: bytes
    receipt: str
    width: int
    base: object
    base_inverse: object
    stages: tuple
    states: tuple

    @property
    def count(self):
        return len(self.stages)

    def _stage(self, stage):
        if type(stage) is not int or not 0 <= stage <= self.count:
            raise Refusal("handover_stage", "请选择换标前或某一次交接时点。")
        return stage

    def summary(self):
        rows = [{"stage": 0, "input_changed": 0, "output_changed": 0,
                 "input_labels": _label_digest(self.states[0][0], self.width),
                 "output_labels": _label_digest(self.states[0][1], self.width)}]
        for index, stage in enumerate(self.stages, 1):
            rows.append({"stage": index,
                         "input_changed": self._count(index, "input"),
                         "output_changed": self._count(index, "output"),
                         "input_labels": _label_digest(self.states[index][0], self.width),
                         "output_labels": _label_digest(self.states[index][1], self.width)})
        return {"receipt": self.receipt, "bytes": len(self.raw), "width": self.width,
                "base": self.base.summary(), "stages": rows}

    def _count(self, index, side):
        state = self.states[index - 1][SIDES.index(side)]
        changes = _changes(self.stages[index - 1][side]["op"], state, self.width, side, index)
        return sum(1 for new, old in changes.items() if new != old)

    def stage_wiring(self, stage):
        stage = self._stage(stage)
        input_state, output_state = self.states[stage]
        incoming = _labels(input_state, self.width)
        outgoing = _labels(output_state, self.width)
        base = self.base.wiring.destinations
        destinations = [0] * self.width
        for pin in range(self.width):
            destinations[incoming[pin]] = outgoing[base[pin]]
        return Wiring.checked(tuple(destinations))

    def trace(self, stage, side, pin):
        stage = self._stage(stage)
        if side not in ("in", "out"):
            raise Refusal("side", "请选择起始端。")
        if type(pin) is not int or not 0 <= pin < self.width:
            raise Refusal("trace_pin", "起始针号不在字片范围内。")
        wiring = self.stage_wiring(stage)
        input_state, output_state = self.states[stage]
        if side == "in":
            opposite = wiring.destinations[pin]
            origin = input_state[pin]
            partner = self.base.wiring.destinations[origin]
        else:
            opposite = inverse(wiring).destinations[pin]
            partner = output_state[pin]
            origin = self.base_inverse[partner]
        return {"stage": stage, "side": side, "pin": pin, "opposite": opposite,
                "entity": {"input": origin, "output": partner},
                "artifact_identity": wiring.identity}

    def artifact(self, stage, version):
        return make(self.stage_wiring(stage), version)

    def with_stage(self, spec, version):
        """Append one handover, or refuse the whole edition."""
        if not isinstance(spec, dict) or set(spec) - set(SIDES) or not spec:
            raise Refusal("handover_spec", "请选择换标的一端并写明换标内容。")
        for side in spec:
            if side not in SIDES:
                raise Refusal("side", "请选择换标的一端。")
        index = self.count + 1
        if index > MAX_HANDOVER_STAGES:
            raise Refusal("handover_stages", "交接次数超过可接收上限。")
        stage = {}
        next_states = []
        for end in SIDES:
            state = self.states[-1][SIDES.index(end)]
            op, kept = _spec_changes(spec.get(end) or {}, state, self.width, end, index)
            next_states.append(_apply(state, _changes(op, state, self.width, end, index),
                                      set(kept), self.width, end, index))
            stage[end] = {"op": op, "keep": kept}
        raw = _seal(self.width, _encode_stages(self.base.raw, self.stages + (stage,)))
        result = open_handover(raw)
        return result, result.artifact(index, version)


def plan_handover(base, specs):
    """Build a handover file from declarative stage specs against a base piece."""
    if not isinstance(specs, list) or len(specs) > MAX_HANDOVER_STAGES:
        raise Refusal("handover_spec", f"请提供至多 {MAX_HANDOVER_STAGES} 次交接。")
    width = base.wiring.width
    states = [(_identity(width), _identity(width))]
    stages = []
    for index, spec in enumerate(specs, 1):
        if not isinstance(spec, dict) or set(spec) - set(SIDES):
            raise Refusal("handover_spec", f"第 {index} 次交接须写成输入端或输出端对象。",
                          stage=index)
        stage = {}
        next_states = []
        for end in SIDES:
            state = states[-1][SIDES.index(end)]
            part = spec.get(end) or {}
            op, kept = _spec_changes(part, state, width, end, index)
            next_states.append(_apply(state, _changes(op, state, width, end, index),
                                      set(kept), width, end, index))
            stage[end] = {"op": op, "keep": kept}
        stages.append(stage)
        states.append(tuple(next_states))
    raw = _seal(width, _encode_stages(base.raw, stages))
    return open_handover(raw)


def open_handover(raw):
    width, base, stages = _decode(raw)
    base_inverse = inverse(base.wiring).destinations
    states = [(_identity(width), _identity(width))]
    for index, stage in enumerate(stages, 1):
        pair = []
        for end in SIDES:
            state = states[-1][SIDES.index(end)]
            part = stage[end]
            pair.append(_apply(state, _changes(part["op"], state, width, end, index),
                               set(part["keep"]), width, end, index))
        states.append(tuple(pair))
    return Handover(raw, sha256(raw).hexdigest(), width, base, base_inverse,
                    tuple(stages), tuple(states))
