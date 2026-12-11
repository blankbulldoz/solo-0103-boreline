from .benchplan import plan_coverage
from .codec import make, verify
from .compare import compare
from .derive import cascade, recode, reverse
from .faults import Refusal
from .intake import artifact_bytes
from .model import Wiring
from .pulse import bench
from .reply import artifact_payload
from .trace import follow


class Workbench:
    def __init__(self, cabinet):
        self.cabinet = cabinet
        self.actions = {name: getattr(self, name) for name in
                        ('mint', 'inspect', 'trace', 'compare', 'cascade', 'reverse', 'recode',
                         'shelve', 'fetch', 'bench')}
        # HTTP route names may use a hyphen while Python method names use underscore.
        self.actions['bench-plan'] = self.bench_plan

    def run(self, action, data):
        return self.actions[action](data)

    @staticmethod
    def wire(data, name='left'):
        try:
            return verify(artifact_bytes(data.get(name)))
        except Refusal as exc:
            label = {'left': '左位', 'right': '右位'}[name]
            raise Refusal(exc.code, f"{label} · {exc}", exc.offset) from exc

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
        return {"artifact": artifact.summary(),
                "bench": bench(artifact.wiring, data.get('rounds'), data.get('label'))}

    def bench_plan(self, data):
        artifact = self.wire(data)
        report = bench(artifact.wiring, data.get('rounds'), data.get('label'))
        plan = plan_coverage(artifact.wiring.width, report['review']['blind_pins'],
                              data.get('candidates'), data.get('remaining'))
        return {"artifact": artifact.summary(), "bench": report, "plan": plan}
