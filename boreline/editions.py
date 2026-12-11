"""两代字片载荷表示的维护界面（代际注册表与统一验收分派）。

维护约定（接手人单独维护某一代时只碰对应模块）
------------------------------------------------
* 代号 ``1`` 是「直列」：载荷逐输入保存 2 字节大端输出针号，载荷长度
  必须恰为 ``2 * width``，输出全域唯一。实现位于 :mod:`boreline.dense`。
* 代号 ``2`` 是「环列」：载荷用小端七位组最短无符号整数依次保存环数、
  每环长度与沿接线方向排列的针号，规则见 ``docs/wire.md``。实现位于
  :mod:`boreline.sparse`，整数读写位于 :mod:`boreline.varword`。

每一代用一个 :class:`EditionCodec` 声明自己的载荷表示，契约只有两个函数：

* ``decode(payload, width) -> Wiring``：外封与尾签已由
  :func:`boreline.frame.open_frame` 验过，这里只解析该代载荷并完成内层
  字段、最短整数、环次序与双射核验；拒收抛 :class:`boreline.faults.Refusal`，
  ``offset`` 必须是整片字节位置（首部占 ``HEADER.size`` 字节）。
* ``encode(wiring) -> bytes``：把已核验接线写成该代规范载荷（最短表达、
  约定环序），不得改变接线。

核验 :func:`boreline.codec.verify` 与制片 :func:`boreline.codec.make`
都只经过本注册表分派。修改某一代的载荷表示时，只需改对应模块并保持上述
契约；外封、HTTP 接单、串接/反向/换版、字片柜与另一代均不受影响。
"""

from contextlib import contextmanager
from dataclasses import dataclass
from typing import Callable, Iterator

from .dense import read_dense, write_dense
from .faults import Refusal
from .model import Wiring
from .sparse import read_sparse, write_sparse


@dataclass
class EditionCodec:
    """一代载荷表示的维护条目。"""

    version: int
    key: str
    name: str
    representation: str
    selection: tuple[str, ...]
    owner: str
    decode: Callable[[memoryview, int], Wiring]
    encode: Callable[[Wiring], bytes]
    gate: str = (
        "制片/串接/反向/换版一律先 seal 再 verify 复读，"
        "复读 Wiring 与目标不等即发 wiring_roundtrip 结构化拒收，绝不出片。"
    )

    def public(self) -> dict:
        """供 ``GET api/editions`` 与工作台维护面板使用的只读口径。"""
        return {
            "version": self.version,
            "key": self.key,
            "name": self.name,
            "representation": self.representation,
            "selection": list(self.selection),
            "owner": self.owner,
            "roundtrip_gate": self.gate,
        }


REGISTRY: dict[int, EditionCodec] = {
    1: EditionCodec(
        version=1,
        key="dense",
        name="直列 · 第一代",
        representation=(
            "逐输入 2 字节大端无符号输出针号；载荷恰为 2×width 字节，"
            "每个输出在 0..width-1 中出现且仅出现一次。"
        ),
        selection=(
            "外封首部代号字节（从零起偏移 4）",
            "请求字段 version=1（mint / cascade / reverse / recode）",
            "工作台「输出格式 · 直列 · 1」下拉项",
        ),
        owner="boreline/dense.py",
        decode=read_dense,
        encode=write_dense,
    ),
    2: EditionCodec(
        version=2,
        key="ring",
        name="环列 · 第二代",
        representation=(
            "小端七位组无符号整数（高位续组、使用最短表达）；依次保存环数、"
            "每环长度及沿接线方向的针号。环长至少 2、以最小针号开头、环间按"
            "起点递增、针号互斥、输入耗尽，省略针位直通；单位接线环数为 0。"
        ),
        selection=(
            "外封首部代号字节（从零起偏移 4）",
            "请求字段 version=2（mint / cascade 缺省值，recode 显式指定）",
            "工作台「输出格式 · 环列 · 2」下拉项（默认）",
        ),
        owner="boreline/sparse.py ＋ boreline/varword.py",
        decode=read_sparse,
        encode=write_sparse,
    ),
}


def edition(version: int) -> EditionCodec:
    """按外封/请求代号取得一代维护条目；未知代号沿用既有拒收口径。"""
    try:
        return REGISTRY[version]
    except KeyError:
        raise Refusal("version", "工位无法读取该代字片。", 4) from None


def decode_payload(version: int, payload: memoryview, width: int) -> Wiring:
    """核验入口的代际分派：载荷 → 接线（含该代内层拒收位置）。"""
    return edition(version).decode(payload, width)


def encode_payload(version: int, wiring: Wiring) -> bytes:
    """制片入口的代际分派：接线 → 该代规范载荷。"""
    return edition(version).encode(wiring)


def catalog() -> list[dict]:
    """两代维护口径的只读清单（按代号升序）。"""
    return [REGISTRY[version].public() for version in sorted(REGISTRY)]


@contextmanager
def replace_encoder(version: int, encoder: Callable[[Wiring], bytes]) -> Iterator[EditionCodec]:
    """维护演练专用：临时替换某一代的写片规则，退出（含异常）时还原。

    演练通过真实 HTTP 制片入口调用，服务器在同进程线程中运行，
    因此替换注册表条目即可模拟“该代写片规则被误改”的维护事故。
    """
    codec = edition(version)
    original = codec.encode
    codec.encode = encoder
    try:
        yield codec
    finally:
        codec.encode = original
