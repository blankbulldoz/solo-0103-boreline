"""Complete artifact verification and production across the two editions.

代际选择只有两处入口：核验时由外封代号分派（:func:`verify`），制片时由
请求 ``version`` 分派（:func:`make`），两者都走 :mod:`boreline.editions`
注册表。制片在封外封后必须重新核验并比对复读接线——这是“哪一步保障
复读后的接线”的唯一闸门：写片规则若改变接线，这里以结构化拒收拦下，
调用方拿不到任何 ``wire``，字片柜也不会收到该片。
"""

from dataclasses import dataclass

from . import editions
from .faults import Refusal
from .frame import open_frame, seal
from .model import Wiring


@dataclass(frozen=True)
class Verified:
    raw: bytes
    version: int
    receipt: str
    wiring: Wiring

    def summary(self):
        return {"version": self.version, "bytes": len(self.raw), "receipt": self.receipt,
                "width": self.wiring.width, "identity": self.wiring.identity}


def verify(raw):
    """打开外封、验尾签，再按代号交给对应代的载荷表示核验。"""
    envelope = open_frame(raw)
    wiring = editions.decode_payload(envelope.version, envelope.payload, envelope.width)
    return Verified(raw, envelope.version, envelope.receipt, wiring)


def make(wiring, version):
    """按指定代编码接线，封外封并完整复读；复读接线不一致即拦截出片。"""
    if type(version) is not int or version not in editions.REGISTRY:
        raise Refusal("version", "请选择直列或环列一代。")
    codec = editions.edition(version)
    payload = codec.encode(wiring)
    result = verify(seal(version, wiring.width, payload))
    if result.wiring != wiring:
        raise Refusal(
            "wiring_roundtrip",
            f"第 {version} 代「{codec.name}」写片规则复读后的接线与目标不一致，"
            "已拦下该出片；请检查该代载荷表示的维护改动。",
        )
    return result
