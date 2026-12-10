"""The complete, versioned envelope and its independent byte identity."""

from dataclasses import dataclass
from hashlib import sha256
from struct import Struct
from zlib import crc32

from .faults import Refusal
from .limits import MAX_FRAME, MAX_PINS

HEADER = Struct(">4sBHI")
FOOTER = Struct(">I")
MAGIC = b"BOF1"


@dataclass(frozen=True)
class Envelope:
    version: int
    width: int
    payload: memoryview
    receipt: str


def seal(version, width, payload):
    prefix = HEADER.pack(MAGIC, version, width, len(payload)) + payload
    return prefix + FOOTER.pack(crc32(prefix))


def open_frame(raw):
    if len(raw) > MAX_FRAME:
        raise Refusal("frame_limit", "字片超过接收上限。", MAX_FRAME)
    if len(raw) < HEADER.size:
        raise Refusal("frame_short", "字片首部未收齐。", len(raw))
    magic, version, width, size = HEADER.unpack_from(raw)
    if magic != MAGIC:
        raise Refusal("magic", "字片标记不匹配。", 0)
    if version not in (1, 2):
        raise Refusal("version", "工位无法读取该代字片。", 4)
    if not 1 <= width <= MAX_PINS:
        raise Refusal("width", "针位数量超出字片约定。", 5)
    end = HEADER.size + size
    expected = end + FOOTER.size
    if expected > MAX_FRAME:
        raise Refusal("frame_limit", "声明的字片长度超过接收上限。", 7)
    if len(raw) != expected:
        raise Refusal("frame_size", "实际字片长度与声明不符。", min(len(raw), expected))
    view = memoryview(raw)
    if crc32(view[:end]) != FOOTER.unpack_from(view, end)[0]:
        raise Refusal("crc", "字片尾签不匹配。", end)
    return Envelope(version, width, view[HEADER.size:end], sha256(view).hexdigest())
