from .codec import make, verify
from .compare import compare
from .derive import cascade, recode, reverse
from .examples import example
from .faults import Refusal
from .handover import (
    StationSeed,
    build_document,
    build_standard,
    decode_file_field,
    describe,
    open_document,
    station_row,
)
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
                         'shelve', 'fetch', 'bench', 'handover', 'receive', 'handover_station')}
        # 交接操作的同义入口，便于按「打包 / 开件」「导出 / 导入」的习惯调用。
        self.actions['pack'] = self.handover
        self.actions['export'] = self.handover
        self.actions['open'] = self.receive
        self.actions['import'] = self.receive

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

    # ---- 整排夹具交接件（BRH1）-------------------------------------------

    def _handover_seeds(self, stations):
        if not isinstance(stations, list) or not stations:
            raise Refusal("handover_stations_shape", "请提供按交付顺序排列的站点数组。")
        seeds = []
        for position, item in enumerate(stations, start=1):
            if not isinstance(item, dict):
                raise Refusal("station_shape", f"第 {position} 站的描述形状无法识别。")
            name = item.get("name")
            if not isinstance(name, str) or not name.strip():
                raise Refusal("station_name", f"第 {position} 站缺少名字。")
            if isinstance(item.get("wire"), str):
                raw = artifact_bytes(item["wire"])
            elif isinstance(item.get("example"), str):
                raw = example(item["example"])
            elif isinstance(item.get("receipt"), str):
                raw = self.cabinet.get(item["receipt"]).raw
            else:
                raise Refusal("station_original",
                              f"第 {position} 站「{name}」须提供 wire、example 或 receipt 之一。",
                              None, {"station": position})
            seeds.append(StationSeed(name=name, raw=raw))
        return seeds

    def handover(self, data):
        """把一站站的名字、顺序与代际原件打包成一件 BRH1 文件。"""
        if not isinstance(data, dict):
            raise Refusal("request_json", "请求内容须为 JSON 对象。")
        if data.get("stations") is not None:
            seeds = self._handover_seeds(data["stations"])
            bundle = build_document(seeds, route=data.get("route"))
        else:
            cycles = data.get("cycles", 8)
            if type(cycles) is not int or not 1 <= cycles <= 32:
                raise Refusal("route_cycles", "标准路线重复轮数须为 1 至 32 的整数。")
            bundle = build_standard(cycles)
        return {"handover": describe(bundle), "file": byte_payload(bundle.raw)}

    @staticmethod
    def _station_payload(bundle, view):
        artifact = bundle.blocks[view.block].artifact
        return {"order": view.order, "name": view.name, "block": view.block,
                "artifact": artifact.summary(), "wire": byte_payload(artifact.raw)}

    def receive(self, data):
        """打开收件文件：整件分层核验后，逐站返回字节一模一样的 BOF。"""
        raw = decode_file_field(data.get("file"))
        bundle = open_document(raw)
        registered = []
        if data.get("shelve") or data.get("register") or data.get("import"):
            for block in bundle.blocks:
                registered.append(self.cabinet.put(block.artifact))
        return {"handover": describe(bundle),
                "stations": [self._station_payload(bundle, view) for view in bundle.stations],
                "registered": registered}

    def handover_station(self, data):
        """从已核验交接件中按站序取回单站 BOF（不依赖本机字片柜）。"""
        raw = decode_file_field(data.get("file"))
        bundle = open_document(raw)
        order = data.get("order")
        if type(order) is not int or not 1 <= order <= len(bundle.stations):
            raise Refusal("station_order", f"请给出 1 至 {len(bundle.stations)} 的站序。")
        view = bundle.stations[order - 1]
        artifact = bundle.blocks[view.block].artifact
        return {"station": station_row(view), **artifact_payload(artifact)}
