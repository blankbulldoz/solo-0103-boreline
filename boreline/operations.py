from .codec import make, verify
from .compare import compare
from .derive import cascade, recode, reverse
from .faults import Refusal
from .intake import artifact_bytes
from .model import Wiring
from .pulse import bench
from .recover import reconstruct
from .reply import artifact_payload
from .trace import follow


class Workbench:
    def __init__(self, cabinet):
        self.cabinet = cabinet
        self.actions = {name: getattr(self, name) for name in
                        ('mint', 'inspect', 'trace', 'compare', 'cascade', 'reverse', 'recode',
                         'shelve', 'fetch', 'bench', 'derive')}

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
        return {"artifact": artifact.summary(), "bench": bench(artifact.wiring, data.get('rounds'))}

    def derive(self, data):
        version = data.get("version", 2)
        if type(version) is not int or version not in (1, 2):
            raise Refusal("version", "请选择直列或环列一代。")
        if "stacks" in data:
            stacks = data.get("stacks")
            if not isinstance(stacks, list) or not 1 <= len(stacks) <= 8:
                raise Refusal("recover_stacks", "请提交 1 至 8 组点亮记录。")
            return {"results": [reconstruct(stack, version) for stack in stacks]}
        return reconstruct(data.get("rounds"), version)
