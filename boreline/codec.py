from dataclasses import dataclass

from .dense import read_dense, write_dense
from .faults import Refusal
from .frame import open_frame, seal
from .model import Wiring
from .sparse import read_sparse, write_sparse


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
    envelope = open_frame(raw)
    reader = read_dense if envelope.version == 1 else read_sparse
    return Verified(raw, envelope.version, envelope.receipt, reader(envelope.payload, envelope.width))


def make(wiring, version):
    if type(version) is not int or version not in (1, 2):
        raise Refusal("version", "请选择直列或环列一代。")
    writer = write_dense if version == 1 else write_sparse
    result = verify(seal(version, wiring.width, writer(wiring)))
    if result.wiring != wiring:
        raise RuntimeError("encoded artifact failed exact round trip")
    return result
