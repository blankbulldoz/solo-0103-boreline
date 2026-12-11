from .codec import make, verify
from .compare import compare
from .derive import cascade, recode, reverse
from .faults import Refusal
from .handover import open_handover, plan_handover
from .intake import artifact_bytes
from .model import Wiring
from .pulse import bench
from .reply import artifact_payload, byte_payload
from .trace import follow


class Workbench:
    def __init__(self, cabinet):
        self.cabinet = cabinet
        self.actions = {name: getattr(self, name) for name in
                        ('mint', 'inspect', 'trace', 'compare', 'cascade', 'reverse', 'recode',
                         'shelve', 'fetch', 'bench', 'handout', 'handinspect', 'handtrace',
                         'handartifact', 'handnext')}

    def run(self, action, data):
        return self.actions[action](data)

    @staticmethod
    def wire(data, name='left'):
        try:
            return verify(artifact_bytes(data.get(name)))
        except Refusal as exc:
            label = {'left': '左位', 'right': '右位'}[name]
            raise Refusal(exc.code, f"{label} · {exc}", exc.offset) from exc

    @staticmethod
    def handover(data, name='handover'):
        try:
            return open_handover(artifact_bytes(data.get(name)))
        except Refusal as exc:
            label = {'handover': '交接文件', 'base': '原片'}[name]
            raise Refusal(exc.code, f"{label} · {exc}", exc.offset, **exc.details) from exc

    @staticmethod
    def handover_payload(handover):
        return {"handover": handover.summary(), "handover_wire": byte_payload(handover.raw)}

    def mint(self, data):
        if not isinstance(data.get("pins"), list):
            raise Refusal("pins_shape", "请填写输出针号数组。")
        return artifact_payload(make(Wiring.checked(data["pins"]), data.get("version", 2)))

    def inspect(self, data):
        return {"artifact": self.wire(data).summary()}

    def trace(self, data):
        artifact = self.wire(data)
        return {"artifact": artifact.summary(),
                "trace": follow(artifact.wiring, data.get("side"), data.get("pin"))}

    def compare(self, data):
        left, right = self.wire(data), self.wire(data, 'right')
        return {"left": left.summary(), "right": right.summary(), "comparison": compare(left, right)}

    def cascade(self, data):
        left, right = self.wire(data), self.wire(data, 'right')
        result = cascade(left, right, data.get("version", 2))
        return {**artifact_payload(result), "parents": [left.receipt, right.receipt]}

    def reverse(self, data):
        source = self.wire(data)
        result = reverse(source, data.get("version", source.version))
        return {**artifact_payload(result), "parents": [source.receipt]}

    def recode(self, data):
        source = self.wire(data)
        result = recode(source, data.get("version"))
        return {**artifact_payload(result), "source": source.summary()}

    def shelve(self, data):
        return {"stored": self.cabinet.put(self.wire(data))}

    def fetch(self, data):
        return artifact_payload(self.cabinet.get(data.get('receipt')))

    def bench(self, data):
        artifact = self.wire(data)
        return {"artifact": artifact.summary(), "bench": bench(artifact.wiring, data.get('rounds'))}

    def handout(self, data):
        base = self.wire(data)
        handover = plan_handover(base, data.get("stages", []))
        return self.handover_payload(handover)

    def handinspect(self, data):
        return {"handover": self.handover(data).summary()}

    def handtrace(self, data):
        handover = self.handover(data)
        return {"handover": handover.summary(),
                "trace": handover.trace(data.get("stage", 0), data.get("side"), data.get("pin"))}

    def handartifact(self, data):
        handover = self.handover(data)
        result = handover.artifact(data.get("stage", 0), data.get("version", 2))
        return {**artifact_payload(result), "handover": handover.summary()}

    def handnext(self, data):
        handover = self.handover(data)
        if not isinstance(data.get("stage"), dict):
            raise Refusal("handover_spec", "请写明本次交接的换标内容。")
        result, artifact = handover.with_stage(data["stage"], data.get("version", 2))
        return {**artifact_payload(artifact), **self.handover_payload(result)}
