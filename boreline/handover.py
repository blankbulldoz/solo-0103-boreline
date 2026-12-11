"""整排夹具的一件交接文件（BRH1 排件）。

台架工程师把整排工位交给另一台工位时，需要随文件带走每一站的三样东西：
名字、顺序、所用那一代原件的字节身份。本模块把这三样与确切 BOF 字节
打包成**一个**二进制文件：

* 站目表：每站一条自校验记录，写明名字、站序、BOF 代号（1 直列 / 2 环列）、
  整片原件摘要（SHA-256）、接线摘要与所引用的原件块；
* 原件块区：按原件摘要去重存放确切 BOF 字节。同一路线八次重复使用同一
  原件时只存一份字节，但 32 条站记录各占一个位置；接线相同、代号不同的
  两代字片摘要不同，自然成为两个独立原件块；
* 完整性分层：每条站记录带 CRC，每个原件块带 SHA-256 与 CRC，整件再有
  覆盖全部正文的外封 CRC。收件端按“首部与尺寸 → 外封 → 站记录 → 原件块
  身份与 BOF 全量核验 → 站目交叉一致”的顺序核验，任一不符都整件拒收，
  并通过 ``Refusal.offset`` / ``details`` 指出站号与字节位置。

标准路线为「大阶长环两代（环列、直列）、大阶疏环环列、大阶直通环列」
依序重复八次，共 32 站；共享四个原件块后整件约 35 KiB，满足 40 KiB 上限。

命令行：``python3 -m boreline.handover standard OUT`` 生成标准路线件；
``verify FILE`` 核验；``extract FILE ORDER OUT`` 按站取回确切 BOF。
"""

from argparse import ArgumentParser
from base64 import b64decode, b64encode
from binascii import Error as BinasciiError
from dataclasses import dataclass
from hashlib import sha256
import json
from pathlib import Path
from struct import Struct, error as StructError
from zlib import crc32

from .codec import make, verify
from .examples import example
from .faults import Refusal
from .limits import MAX_FRAME

HANDOVER_MAGIC = b"BRH1"
HANDOVER_VERSION = 1
MAGIC_TEXT = "BRH1"

#: 题目规定的 32 站整件体积上限（40 KiB）。
ROUTE_STATIONS = 32
ROUTE_CYCLES = 8
ROUTE_LIMIT = 40 * 1024

MAX_STATIONS = 256
MAX_NAME_BYTES = 255
MAX_DOCUMENT = 1024 * 1024

HEADER = Struct(">4sBBHIII")          # 标记, 版本, 保留标志, 站数, 站目长, 块区长, 总长
RECORD_BODY = Struct(">HB32s32sH")    # 站序, 代号, 原件摘要, 接线摘要, 块号
CRC_FIELD = Struct(">I")
U16 = Struct(">H")
U32 = Struct(">I")

assert HEADER.size == 20
assert RECORD_BODY.size == 69


@dataclass(frozen=True)
class StationSeed:
    """打包输入：一站的名字与尚未核验的 BOF 原件字节。"""

    name: str
    raw: bytes


@dataclass(frozen=True)
class BlockView:
    index: int
    receipt: str
    identity: str
    code: int
    width: int
    raw: bytes
    artifact: object
    stations: tuple[int, ...]


@dataclass(frozen=True)
class StationView:
    order: int
    name: str
    code: int
    receipt: str
    identity: str
    width: int
    byte_count: int
    block: int

    @property
    def cycle(self):
        return (self.order - 1) // 4 + 1

    @property
    def role(self):
        return (self.order - 1) % 4 + 1


@dataclass(frozen=True)
class HandoverBundle:
    raw: bytes
    digest: str
    stations: tuple[StationView, ...]
    blocks: tuple[BlockView, ...]
    route: str | None = None
    limit_bytes: int | None = None

    def station_wire(self, order):
        view = self.stations[order - 1]
        return b64encode(self.blocks[view.block].raw).decode("ascii")


# ---------------------------------------------------------------------------
# 标准路线
# ---------------------------------------------------------------------------

def _dense_two_generations():
    """大阶长环的两代同义字片：内置环列原件（代号 2）与其直列代（代号 1）。"""
    ring = verify(example("dense"))
    flat = make(ring.wiring, 1)
    return ring.raw, flat.raw


def canonical_seeds(cycles=ROUTE_CYCLES):
    """返回题目路线的站种子：每轮四站，顺序固定，共 4*cycles 站。"""
    dense_ring, dense_flat = _dense_two_generations()
    roles = (
        ("大阶长环·第一代·环列", dense_ring),
        ("大阶长环·第二代·直列", dense_flat),
        ("大阶疏环环列", example("sparse")),
        ("大阶直通环列", example("wide-identity")),
    )
    seeds = []
    for _ in range(cycles):
        for name, raw in roles:
            seeds.append(StationSeed(name=name, raw=raw))
    return seeds


def build_standard(cycles=ROUTE_CYCLES):
    seeds = canonical_seeds(cycles)
    route = "standard-32" if cycles == ROUTE_CYCLES else f"standard-{4 * cycles}"
    limit = ROUTE_LIMIT if cycles == ROUTE_CYCLES else None
    return build_document(seeds, route=route, limit_bytes=limit)


# ---------------------------------------------------------------------------
# 打包
# ---------------------------------------------------------------------------

def _check_name(name, position):
    if not isinstance(name, str) or not name.strip():
        raise Refusal("station_name", f"第 {position} 站缺少名字。")
    encoded = name.encode("utf-8")
    if len(encoded) > MAX_NAME_BYTES:
        raise Refusal("station_name_length", f"第 {position} 站名字超过 {MAX_NAME_BYTES} 字节。",
                      None, {"station": position})
    return name


def build_document(seeds, *, route=None, limit_bytes=None):
    """把有序站点打包成一件 BRH1 文件；任一站原件非法则整件拒绝且不留文件。"""
    if not isinstance(seeds, (list, tuple)) or not 1 <= len(seeds) <= MAX_STATIONS:
        raise Refusal("handover_count", f"交接件须包含 1 至 {MAX_STATIONS} 站。")

    verified = []
    for position, seed in enumerate(seeds, start=1):
        if isinstance(seed, StationSeed):
            name, raw = seed.name, seed.raw
        elif isinstance(seed, dict):
            name, raw = seed.get("name"), seed.get("raw")
        else:
            raise Refusal("station_shape", f"第 {position} 站的描述形状无法识别。")
        name = _check_name(name, position)
        if not isinstance(raw, (bytes, bytearray)):
            raise Refusal("station_original", f"第 {position} 站「{name}」缺少 BOF 字节。",
                          None, {"station": position})
        raw = bytes(raw)
        try:
            artifact = verify(raw)
        except Refusal as exc:
            # 保留 BOF 内的原始代码与字节位置（与直接 inspect 同一判定），
            # 另在 details 里标明所属站，便于整件拒收时定位。
            raise Refusal(
                exc.code,
                f"第 {position} 站「{name}」所用原件未通过核验：{exc}",
                exc.offset,
                {"station": position, "station_name": name,
                 "bof_offset": exc.offset, **(exc.details or {})},
            ) from exc
        verified.append((name, artifact))

    block_index = {}
    blocks = []
    station_blocks = []
    for name, artifact in verified:
        index = block_index.get(artifact.receipt)
        if index is None:
            index = len(blocks)
            block_index[artifact.receipt] = index
            blocks.append(artifact)
        station_blocks.append(index)

    manifest = bytearray()
    for position, ((name, artifact), bidx) in enumerate(zip(verified, station_blocks), start=1):
        name_bytes = name.encode("utf-8")
        prefix = U16.pack(len(name_bytes)) + name_bytes + RECORD_BODY.pack(
            position, artifact.version,
            bytes.fromhex(artifact.receipt),
            bytes.fromhex(artifact.wiring.identity),
            bidx,
        )
        manifest.extend(prefix)
        manifest.extend(CRC_FIELD.pack(crc32(prefix)))

    block_section = bytearray()
    for artifact in blocks:
        digest = bytes.fromhex(artifact.receipt)
        prefix = U32.pack(len(artifact.raw)) + digest + artifact.raw
        block_section.extend(prefix)
        block_section.extend(CRC_FIELD.pack(crc32(prefix)))

    total_length = HEADER.size + len(manifest) + len(block_section) + CRC_FIELD.size
    header = HEADER.pack(HANDOVER_MAGIC, HANDOVER_VERSION, 0, len(verified),
                         len(manifest), len(block_section), total_length)
    prefix = header + bytes(manifest) + bytes(block_section)
    document = prefix + CRC_FIELD.pack(crc32(prefix))

    if limit_bytes is not None and len(document) > limit_bytes:
        raise Refusal(
            "handover_limit",
            f"{len(verified)} 站整件为 {len(document)} 字节，超过 {limit_bytes} 字节上限。",
            len(document), {"limit_bytes": limit_bytes, "stations": len(verified)},
        )

    station_views = tuple(StationView(
        order=position, name=name, code=artifact.version, receipt=artifact.receipt,
        identity=artifact.wiring.identity, width=artifact.wiring.width,
        byte_count=len(artifact.raw), block=bidx,
    ) for position, ((name, artifact), bidx) in enumerate(
        zip(verified, station_blocks), start=1))
    block_views = tuple(BlockView(
        index=index, receipt=artifact.receipt, identity=artifact.wiring.identity,
        code=artifact.version, width=artifact.wiring.width, raw=artifact.raw,
        artifact=artifact,
        stations=tuple(view.order for view in station_views if view.block == index),
    ) for index, artifact in enumerate(blocks))

    return HandoverBundle(raw=document, digest=sha256(document).hexdigest(),
                          stations=station_views, blocks=block_views,
                          route=route, limit_bytes=limit_bytes)


# ---------------------------------------------------------------------------
# 开件与逐层核验
# ---------------------------------------------------------------------------

def _refuse(code, message, offset=None, **details):
    raise Refusal(code, message, offset, details or None)


def open_document(data):
    """核验一件 BRH1 文件并返回带确切 BOF 字节的 HandoverBundle；失败即拒收。"""
    if isinstance(data, str):
        raise Refusal("handover_file_shape", "交接件须为字节内容。")
    raw = bytes(data)
    if len(raw) > MAX_DOCUMENT:
        _refuse("handover_limit", f"交接件超过 {MAX_DOCUMENT} 字节接收上限。", len(raw))
    if len(raw) < HEADER.size:
        _refuse("handover_short", "交接件首部未收齐。", len(raw))

    try:
        magic, version, _flags, count, manifest_len, blocks_len, total_len = HEADER.unpack_from(raw, 0)
    except StructError as exc:
        _refuse("handover_header", "交接件首部无法解析。", 0)
    if magic != HANDOVER_MAGIC:
        _refuse("handover_magic", "交接件标记不匹配，不是孔列交接件。", 0)
    if version != HANDOVER_VERSION:
        _refuse("handover_version", "工位无法读取该代交接件。", 4)
    if not 1 <= count <= MAX_STATIONS:
        _refuse("handover_count", f"交接件站数须在 1 至 {MAX_STATIONS} 之间。", 6)
    if total_len != len(raw):
        _refuse("handover_size", "交接件实际长度与首部声明不符，整件拒收。",
                min(len(raw), total_len))
    if HEADER.size + manifest_len + blocks_len + CRC_FIELD.size != total_len:
        _refuse("handover_layout", "交接件的站目、块区与外封长度不能闭合。", 16)

    manifest_start = HEADER.size
    manifest_end = manifest_start + manifest_len
    blocks_start = manifest_end
    blocks_end = blocks_start + blocks_len
    if manifest_end > len(raw) - CRC_FIELD.size or blocks_end > len(raw) - CRC_FIELD.size:
        _refuse("handover_bounds", "交接件分段超出文件边界。", min(manifest_end, blocks_end))

    outer_stored = CRC_FIELD.unpack_from(raw, len(raw) - CRC_FIELD.size)[0]
    outer_ok = crc32(raw[:-CRC_FIELD.size]) == outer_stored

    # ---- 站目表：逐条记录自校验 ----
    records = []
    pos = manifest_start
    for position in range(1, count + 1):
        if pos + U16.size > manifest_end:
            _refuse("handover_record_short", f"第 {position} 站记录的名字长度未收齐。", pos,
                    station=position)
        name_len = U16.unpack_from(raw, pos)[0]
        if not 1 <= name_len <= MAX_NAME_BYTES:
            _refuse("handover_name_length", f"第 {position} 站名字长度不合规。", pos,
                    station=position)
        name_start = pos + U16.size
        body_pos = name_start + name_len
        crc_at = body_pos + RECORD_BODY.size
        record_end = crc_at + CRC_FIELD.size
        if record_end > manifest_end:
            _refuse("handover_record_short", f"第 {position} 站记录未收齐。", manifest_end,
                    station=position)
        record_prefix = raw[pos:crc_at]
        stored_crc = CRC_FIELD.unpack_from(raw, crc_at)[0]
        if crc32(record_prefix) != stored_crc:
            _refuse("handover_station_crc",
                    f"第 {position} 站站目记录尾签不匹配，该站信息可能被改动，整件拒收。",
                    crc_at, station=position, section="station-table")
        name_bytes = raw[name_start:body_pos]
        try:
            name = name_bytes.decode("utf-8")
        except UnicodeDecodeError as exc:
            _refuse("handover_name", f"第 {position} 站名字不是有效 UTF-8。",
                    name_start + exc.start, station=position)
        order, code, receipt_b, identity_b, block_index = RECORD_BODY.unpack_from(raw, body_pos)
        if order != position:
            _refuse("handover_order",
                    f"第 {position} 条站记录写明站序 {order}，与交付位置不符。",
                    body_pos, station=position)
        if code not in (1, 2):
            _refuse("handover_code", f"第 {position} 站的 BOF 代号 {code} 无法识别。",
                    body_pos + 2, station=position)
        records.append({
            "position": position, "name": name, "order": order, "code": code,
            "receipt": receipt_b.hex(), "identity": identity_b.hex(),
            "block": block_index, "order_offset": body_pos, "code_offset": body_pos + 2,
            "receipt_offset": body_pos + 3, "identity_offset": body_pos + 35,
            "block_offset": body_pos + 67,
        })
        pos = record_end
    if pos != manifest_end:
        _refuse("handover_manifest_tail", "站目表末尾有未声明字节。", pos, section="station-table")

    # ---- 原件块区：逐块做 BOF 全量核验、身份与块尾签 ----
    blocks = []
    p = blocks_start
    block_index = 0
    while p < blocks_end:
        frame_start = p
        if p + U32.size > blocks_end:
            _refuse("handover_block_short", f"原件块 {block_index} 的长度未收齐。", p,
                    block=block_index)
        raw_len = U32.unpack_from(raw, p)[0]
        length_offset = p
        p += U32.size
        if raw_len > MAX_FRAME:
            _refuse("handover_block_limit",
                    f"原件块 {block_index} 声明 {raw_len} 字节，超过 BOF 接收上限。",
                    length_offset, block=block_index)
        hash_offset = p
        if p + 32 > blocks_end:
            _refuse("handover_block_short", f"原件块 {block_index} 的摘要未收齐。", p,
                    block=block_index)
        stored_hash = raw[p:p + 32]
        p += 32
        data_start = p
        data_end = p + raw_len
        crc_at = data_end
        frame_end = crc_at + CRC_FIELD.size
        if frame_end > blocks_end:
            _refuse("handover_block_short", f"原件块 {block_index} 内容未收齐。",
                    blocks_end, block=block_index)
        block_raw = raw[data_start:data_end]
        stored_crc = CRC_FIELD.unpack_from(raw, crc_at)[0]
        referencing = [r["position"] for r in records if r["block"] == block_index]

        try:
            artifact = verify(block_raw)
        except Refusal as exc:
            absolute = data_start + exc.offset if exc.offset is not None else None
            station_text = "、".join(f"第 {n} 站" for n in referencing) or f"块 {block_index}"
            raise Refusal(
                exc.code,
                f"{station_text}所用原件（块 {block_index}）核验失败：{exc}；整件拒收。",
                absolute,
                {"block": block_index, "stations": referencing,
                 "bof_offset": exc.offset, "block_data_offset": data_start},
            ) from exc
        if sha256(block_raw).digest() != stored_hash:
            _refuse("handover_block_identity",
                    f"原件块 {block_index} 的 SHA-256 与站目绑定的原件摘要不符。",
                    hash_offset, block=block_index, stations=referencing)
        if crc32(raw[frame_start:crc_at]) != stored_crc:
            _refuse("handover_block_crc",
                    f"原件块 {block_index} 的块尾签不匹配，块字节可能被改动。",
                    crc_at, block=block_index, stations=referencing)
        blocks.append(BlockView(
            index=block_index, receipt=artifact.receipt,
            identity=artifact.wiring.identity, code=artifact.version,
            width=artifact.wiring.width, raw=block_raw, artifact=artifact,
            stations=tuple(referencing),
        ))
        p = frame_end
        block_index += 1
    if p != blocks_end:
        _refuse("handover_blocks_tail", "原件块区末尾有未声明字节。", p, section="blocks")
    if not blocks:
        _refuse("handover_blocks_empty", "交接件没有任何原件块。", blocks_start)

    # ---- 站目与块的交叉身份核对 ----
    stations = []
    for rec in records:
        bidx = rec["block"]
        if not 0 <= bidx < len(blocks):
            _refuse("handover_station_ref",
                    f"第 {rec['position']} 站引用了不存在的原件块 {bidx}。",
                    rec["block_offset"], station=rec["position"])
        block = blocks[bidx]
        if rec["receipt"] != block.receipt:
            _refuse("handover_station_identity",
                    f"第 {rec['position']} 站记录的原件摘要与块 {bidx} 不一致。",
                    rec["receipt_offset"], station=rec["position"])
        if rec["code"] != block.code:
            _refuse("handover_station_code",
                    f"第 {rec['position']} 站记录的代号与原件实际代号不一致。",
                    rec["code_offset"], station=rec["position"])
        if rec["identity"] != block.identity:
            _refuse("handover_station_wiring",
                    f"第 {rec['position']} 站记录的接线摘要与原件接线不一致。",
                    rec["identity_offset"], station=rec["position"])
        stations.append(StationView(
            order=rec["order"], name=rec["name"], code=rec["code"],
            receipt=block.receipt, identity=block.identity, width=block.width,
            byte_count=len(block.raw), block=bidx,
        ))

    # ---- 整件外封最后把关（覆盖首部、站目与块区）----
    if not outer_ok:
        _refuse("handover_crc",
                "交接件整体外封尾签不匹配：文件有字节被改动或传输不完整，整件拒收。",
                len(raw) - CRC_FIELD.size, checked="outer-crc32")

    return HandoverBundle(raw=raw, digest=sha256(raw).hexdigest(),
                          stations=tuple(stations), blocks=tuple(blocks))


def decode_file_field(value):
    """HTTP/CLI 共用的 Base64 交接件解码。"""
    if not isinstance(value, str):
        raise Refusal("handover_file_shape", "请提供交接件的 Base64 字节。")
    try:
        return b64decode(value, validate=True)
    except (ValueError, BinasciiError) as exc:
        raise Refusal("handover_file", "交接件传送内容无法还原为字节。") from exc


# ---------------------------------------------------------------------------
# 报告与 JSON 规格
# ---------------------------------------------------------------------------

def station_row(view):
    return {
        "order": view.order, "name": view.name, "code": view.code,
        "generation": f"{'直列' if view.code == 1 else '环列'}代",
        "receipt": view.receipt, "identity": view.identity, "width": view.width,
        "bytes": view.byte_count, "block": view.block,
        "cycle": view.cycle, "role": view.role,
    }


def block_row(block):
    return {
        "index": block.index, "code": block.code,
        "generation": f"{'直列' if block.code == 1 else '环列'}代",
        "receipt": block.receipt, "identity": block.identity, "width": block.width,
        "bytes": len(block.raw), "stations": list(block.stations),
    }


def describe(bundle):
    return {
        "format": MAGIC_TEXT, "version": HANDOVER_VERSION,
        "route": bundle.route, "stations": len(bundle.stations),
        "blocks": len(bundle.blocks), "bytes": len(bundle.raw),
        "limit_bytes": bundle.limit_bytes,
        "route_limit_bytes": ROUTE_LIMIT if bundle.route == "standard-32" else None,
        "within_limit": bundle.limit_bytes is None or len(bundle.raw) <= bundle.limit_bytes,
        "sha256": bundle.digest,
        "station_rows": [station_row(v) for v in bundle.stations],
        "block_rows": [block_row(b) for b in bundle.blocks],
    }


def seeds_from_spec(spec, cabinet=None):
    """从 JSON 规格构造站种子；站项支持 name+wire/example/receipt。"""
    if isinstance(spec, str):
        spec = json.loads(spec)
    if not isinstance(spec, dict) or not isinstance(spec.get("stations"), list):
        raise Refusal("spec_shape", "交接规格须是含 stations 数组的 JSON 对象。")
    seeds = []
    for position, item in enumerate(spec["stations"], start=1):
        if not isinstance(item, dict):
            raise Refusal("station_shape", f"第 {position} 站规格形状无法识别。")
        name = item.get("name")
        if not isinstance(name, str) or not name.strip():
            raise Refusal("station_name", f"第 {position} 站缺少名字。")
        if isinstance(item.get("wire"), str):
            raw = decode_file_field(item["wire"])
        elif isinstance(item.get("example"), str):
            raw = example(item["example"])
        elif isinstance(item.get("receipt"), str):
            if cabinet is None:
                raise Refusal("cabinet_required", "按回执组件需要提供字片柜路径。")
            raw = cabinet.get(item["receipt"]).raw
        else:
            raise Refusal("station_original",
                          f"第 {position} 站须提供 wire、example 或 receipt 之一。")
        seeds.append(StationSeed(name=name, raw=raw))
    return seeds


# ---------------------------------------------------------------------------
# 命令行
# ---------------------------------------------------------------------------

def _print_json(payload):
    print(json.dumps(payload, ensure_ascii=False, separators=(",", ":")))


def main(argv=None):
    parser = ArgumentParser(prog="python3 -m boreline.handover",
                           description="孔列整排夹具交接件（BRH1）打包、核验与按站取回。")
    sub = parser.add_subparsers(dest="command", required=True)

    p_standard = sub.add_parser("standard", help="生成题目规定的 32 站标准路线交接件。")
    p_standard.add_argument("out", type=Path)
    p_standard.add_argument("--cycles", type=int, default=ROUTE_CYCLES)

    p_pack = sub.add_parser("pack", help="按 JSON 规格把任意站点排成交接件。")
    p_pack.add_argument("out", type=Path)
    p_pack.add_argument("--spec", type=Path, required=True)
    p_pack.add_argument("--cabinet", type=Path, default=None)

    p_verify = sub.add_parser("verify", help="核验一件交接件并逐站报告身份。")
    p_verify.add_argument("file", type=Path)

    p_extract = sub.add_parser("extract", help="按站序（从 1 开始）取出确切 BOF 字节。")
    p_extract.add_argument("file", type=Path)
    p_extract.add_argument("order", type=int)
    p_extract.add_argument("out", type=Path)

    args = parser.parse_args(argv)
    try:
        if args.command == "standard":
            bundle = build_standard(args.cycles)
            args.out.parent.mkdir(parents=True, exist_ok=True)
            args.out.write_bytes(bundle.raw)
            report = describe(bundle)
            report["ok"] = True
            report["written"] = str(args.out)
            _print_json(report)
            return 0

        if args.command == "pack":
            spec = json.loads(args.spec.read_text(encoding="utf-8"))
            cabinet = None
            if args.cabinet is not None:
                from .cabinet import Cabinet
                cabinet = Cabinet(args.cabinet)
            if spec.get("route") == "standard":
                bundle = build_standard(int(spec.get("cycles", ROUTE_CYCLES)))
            else:
                seeds = seeds_from_spec(spec, cabinet)
                bundle = build_document(seeds, route=spec.get("route"))
            args.out.parent.mkdir(parents=True, exist_ok=True)
            args.out.write_bytes(bundle.raw)
            report = describe(bundle)
            report["ok"] = True
            report["written"] = str(args.out)
            _print_json(report)
            return 0

        if args.command == "verify":
            bundle = open_document(args.file.read_bytes())
            report = describe(bundle)
            report["ok"] = True
            report["stations_detail"] = [
                {"order": v.order, "name": v.name, "wire": b64encode(
                    bundle.blocks[v.block].raw).decode("ascii")}
                for v in bundle.stations
            ]
            _print_json(report)
            return 0

        if args.command == "extract":
            bundle = open_document(args.file.read_bytes())
            if not 1 <= args.order <= len(bundle.stations):
                raise Refusal("station_order",
                              f"站序须在 1 至 {len(bundle.stations)} 之间。")
            view = bundle.stations[args.order - 1]
            args.out.parent.mkdir(parents=True, exist_ok=True)
            args.out.write_bytes(bundle.blocks[view.block].raw)
            _print_json({"ok": True, "order": view.order, "name": view.name,
                         "receipt": view.receipt, "code": view.code,
                         "bytes": view.byte_count, "written": str(args.out),
                         "sha256": sha256(bundle.blocks[view.block].raw).hexdigest()})
            return 0

    except Refusal as exc:
        _print_json(exc.public())
        return 2
    except (OSError, json.JSONDecodeError) as exc:
        refusal = Refusal("handover_io", f"交接件文件读写失败：{exc}")
        _print_json(refusal.public())
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
