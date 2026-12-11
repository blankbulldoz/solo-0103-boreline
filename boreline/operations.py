from .codec import make, verify
from .compare import compare
from .derive import cascade_route, recode, reverse
from .faults import Refusal
from .intake import artifact_bytes
from .limits import MAX_ROUTE
from .model import Wiring
from .pulse import bench
from .reply import artifact_payload, byte_payload
from .trace import follow


class Workbench:
    def __init__(self, cabinet):
        self.cabinet = cabinet
        self.actions = {name: getattr(self, name) for name in
                        ('mint', 'inspect', 'trace', 'compare', 'cascade', 'route', 'reverse',
                         'recode', 'shelve', 'fetch', 'bench')}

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
    def route_legs(data):
        """Verify every route leg, naming the first station that refuses.

        The whole route is verified before any leg is composed, so a bad leg
        can neither publish a product nor leave an earlier station's sheet
        behind as this run's result.
        """
        values = data.get("route")
        if not isinstance(values, list):
            raise Refusal("route_shape", "请按交付顺序提供路线字片数组。")
        if not 1 <= len(values) <= MAX_ROUTE:
            raise Refusal("route_count", "请提供 1 至 256 段的串接路线。")
        legs = []
        for index, value in enumerate(values, 1):
            try:
                leg = verify(artifact_bytes(value))
            except Refusal as exc:
                raise exc.at(index) from exc
            if legs and leg.wiring.width != legs[0].wiring.width:
                raise Refusal("joint_width", "路线中各字片的针位数量不一致。", station=index)
            legs.append(leg)
        return legs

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
        result = cascade_route([left, right], [], data.get("version", 2))[0]
        return {**artifact_payload(result), "parents": [left.receipt, right.receipt]}

    def route(self, data):
        legs = self.route_legs(data)
        result, witnesses = cascade_route(legs, data.get("keep"), data.get("version", 2))
        return {"artifact": result.summary(), "wire": byte_payload(result.raw),
                "parents": [leg.receipt for leg in legs],
                "stations": [{"station": entry["station"],
                              "artifact": entry["artifact"],
                              "wire": byte_payload(entry["wire"]),
                              "parents": entry["parents"]} for entry in witnesses]}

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
