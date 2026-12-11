"""Bounded production workflow examples against an isolated HTTP service."""

from argparse import ArgumentParser
from contextlib import contextmanager
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Barrier, Thread
from urllib.error import HTTPError
from urllib.request import Request, urlopen
import json
import time

from .server import BASE, Server

ALIGN_WIDTH = 8192
ALIGN_SHIFT = 9
ALIGN_LOW = -32
ALIGN_HIGH = 32


class Client:
    def __init__(self, port):
        self.base = f'http://127.0.0.1:{port}{BASE}'

    def call(self, action, data=None):
        payload = None if data is None else json.dumps(data).encode()
        request = Request(self.base + 'api/' + action, payload, {'Content-Type': 'application/json'})
        try:
            response = urlopen(request, timeout=5)
        except HTTPError as error:
            response = error
        with response:
            return response.code, json.load(response)

    def ok(self, action, data=None):
        status, result = self.call(action, data)
        if status != 200 or not result['ok']:
            raise RuntimeError(f'{action}: {status} {result}')
        return result

    def reject(self, action, data, code, status=422):
        observed_status, result = self.call(action, data)
        expect((observed_status, result.get('code')), (status, code))
        return result

    def wire(self, name):
        return self.ok('example/' + name)['wire']


@contextmanager
def workbench(path):
    with Server(0, path) as server:
        thread = Thread(target=server.serve_forever, kwargs={'poll_interval': 0.05})
        thread.start()
        try:
            yield Client(server.server_port)
        finally:
            server.shutdown()
            thread.join()


def expect(actual, wanted):
    if actual != wanted:
        raise RuntimeError(f'预期 {wanted!r}，实际 {actual!r}')


def mint(client):
    made = client.ok('mint', {'pins': [1, 2, 0, 4, 3, 5, 6, 7], 'version': 2})
    expect(made['wire'], client.wire('alpha'))
    client.reject('mint', {'pins': [1, 1]}, 'duplicate_pin')
    return made['artifact']


def inspect(client):
    a = client.ok('inspect', {'left': client.wire('alpha')})['artifact']
    b = client.ok('inspect', {'left': client.wire('alpha-flat')})['artifact']
    expect(a['identity'], b['identity'])
    expect(a['receipt'] != b['receipt'], True)
    faults = {}
    for sample, code in [('magic', 'magic'), ('short', 'frame_size'), ('checksum', 'crc'),
                         ('inner', 'duplicate_pin'), ('integer', 'inner_short'), ('order', 'ring_order')]:
        faults[sample] = client.reject('inspect', {'left': client.wire(sample)}, code)['offset']
    expect(client.ok('inspect', {'left': client.wire('alpha')})['artifact'], a)
    return {'versions': [a['bytes'], b['bytes']], 'rejected_at': faults}


def trace(client):
    raw = client.wire('alpha')
    forward = client.ok('trace', {'left': raw, 'side': 'in', 'pin': 0})['trace']
    backward = client.ok('trace', {'left': raw, 'side': 'out', 'pin': 0})['trace']
    expect((forward['opposite'], backward['opposite']), (1, 2))
    client.reject('trace', {'left': raw, 'side': 'out', 'pin': 8}, 'trace_pin')
    return {'forward': forward, 'backward': backward}


def compare(client):
    alpha = client.wire('alpha')
    equivalent = client.ok('compare', {'left': alpha, 'right': client.wire('alpha-flat')})['comparison']
    moved = client.ok('compare', {'left': alpha, 'right': client.wire('beta')})['comparison']
    expect(equivalent, {'same_bytes': False, 'same_wiring': True, 'rings': [], 'moved': 0})
    expect(moved['rings'], [[0, 1], [3, 4], [6, 7]])
    client.reject('compare', {'left': alpha, 'right': client.wire('dense')}, 'joint_width')
    return {'equivalent': equivalent, 'moved': moved}


def sparse_pins(swap_300_301=False):
    """与内置「大阶疏环」同构的 8192 针底样：两端大阶环 (0,8191) 与 (127,128)。"""
    pins = list(range(ALIGN_WIDTH))
    pins[0], pins[-1] = pins[-1], pins[0]
    pins[127], pins[128] = pins[128], pins[127]
    if swap_300_301:
        # 验收变体：共同偏移保留，另让原直通的 300、301 互换。
        pins[300], pins[301] = pins[301], pins[300]
    return pins


def rotate_scale_pins(pins, shift):
    """把右片两端针号共同偏 shift 格并回绕（对输入、输出坐标的共轭重标）。"""
    width = len(pins)
    return [(pins[(index - shift) % width] + shift) % width for index in range(width)]


def align(client):
    left = client.wire('sparse')
    range_spec = [ALIGN_LOW, ALIGN_HIGH]

    # 场景一：大阶疏环两端共同偏 9 格回绕；范围内唯一最佳刻度 +9，零残余环。
    shifted = rotate_scale_pins(sparse_pins(), ALIGN_SHIFT)
    right = client.ok('mint', {'pins': shifted, 'version': 2})['wire']
    started = time.perf_counter()
    report = client.ok('compare', {'left': left, 'right': right,
                                   'offset_range': range_spec})['comparison']
    elapsed_ms = round((time.perf_counter() - started) * 1000, 1)
    alignment = report['alignment']
    expect(elapsed_ms < 1000, True)
    expect(report['same_bytes'], False)
    expect(report['moved'], 8)
    expect(report['rings'], [[0, 8191], [8, 9], [127, 128], [136, 137]])
    expect(alignment['range'], range_spec)
    expect(alignment['candidate_count'], 65)
    expect(alignment['best_offsets'], [ALIGN_SHIFT])
    expect(alignment['best_corrections'], [-ALIGN_SHIFT])
    expect(alignment['min_rewired'], 0)
    expect(alignment['rings'], [])

    # 场景二（验收变体）：保留 +9 共同偏移，再把原直通 300/301 互换。
    swapped = rotate_scale_pins(sparse_pins(True), ALIGN_SHIFT)
    right_swap = client.ok('mint', {'pins': swapped, 'version': 2})['wire']
    swap_report = client.ok('compare', {'left': left, 'right': right_swap,
                                         'offset_min': ALIGN_LOW,
                                         'offset_max': ALIGN_HIGH})['comparison']
    swap_alignment = swap_report['alignment']
    expect(swap_report['rings'], [[0, 8191], [8, 9], [127, 128], [136, 137], [309, 310]])
    expect(swap_alignment['best_offsets'], [ALIGN_SHIFT])
    expect(swap_alignment['min_rewired'], 2)
    expect(swap_alignment['rings'], [[300, 301]])
    expect(swap_alignment['best'][0]['rings'], [[300, 301]])

    # 独立 align 动作与显式候选数组入参，结论一致。
    dedicated = client.ok('align', {'left': left, 'right': right_swap,
                                    'candidates': list(range(ALIGN_LOW, ALIGN_HIGH + 1))})
    expect(dedicated['alignment']['best_offsets'], [ALIGN_SHIFT])
    expect(dedicated['alignment']['rings'], [[300, 301]])

    # 场景三：大阶长环是 8192 针单环，对整刻度旋转不变；范围内 65 个刻度并列最佳，
    # 必须全部列出，不能只凭其中一个开返工单。
    dense = client.wire('dense')
    dense_report = client.ok('compare', {'left': dense, 'right': dense,
                                         'offset_range': range_spec})['comparison']
    dense_alignment = dense_report['alignment']
    expect(dense_alignment['tie'], True)
    expect(len(dense_alignment['best_offsets']), 65)
    expect(dense_alignment['best_offsets'], list(range(ALIGN_LOW, ALIGN_HIGH + 1)))
    expect(dense_alignment['min_rewired'], 0)
    expect(dense_alignment['rings'], [])

    # 并发：偏移搜索进行的同时，不填偏移的对照必须仍按原口径返回。
    errors = []
    plain_reports, aligned_bests = [], []
    barrier = Barrier(8)

    def plain_compare():
        try:
            barrier.wait()
            plain_reports.append(client.ok('compare', {'left': left, 'right': left})['comparison'])
        except BaseException as exc:  # noqa: BLE001 - 复演线程收集后统一断言
            errors.append(exc)

    def aligned_compare():
        try:
            barrier.wait()
            data = client.ok('compare', {'left': left, 'right': right_swap,
                                         'offset_range': range_spec})['comparison']
            aligned_bests.append(data['alignment']['best_offsets'])
        except BaseException as exc:  # noqa: BLE001
            errors.append(exc)

    threads = [Thread(target=plain_compare) for _ in range(5)]
    threads += [Thread(target=aligned_compare) for _ in range(3)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    expect(errors, [])
    expect(plain_reports, [{'same_bytes': True, 'same_wiring': True, 'rings': [], 'moved': 0}] * 5)
    expect(aligned_bests, [[ALIGN_SHIFT]] * 3)

    # 非法范围走结构化拒收，而不是影响其他请求。
    client.reject('compare', {'left': left, 'right': right, 'offset_range': [9, -9]},
                  'offset_range')
    client.reject('compare', {'left': left, 'right': right, 'offset_range': 'x'},
                  'offset_range')

    return {'sparse_shift_best': alignment['best_offsets'],
            'sparse_shift_min_rewired': alignment['min_rewired'],
            'sparse_compare_elapsed_ms': elapsed_ms,
            'swap_best': swap_alignment['best_offsets'],
            'swap_residual_rings': swap_alignment['rings'],
            'dense_best_count': len(dense_alignment['best_offsets']),
            'dense_best_offsets': dense_alignment['best_offsets'],
            'concurrent_plain': len(plain_reports),
            'concurrent_aligned': aligned_bests}


def cascade(client):
    alpha, beta = client.wire('alpha'), client.wire('beta')
    blank = client.ok('cascade', {'left': alpha, 'right': client.wire('alpha-back')})
    expect(blank['wire'], client.wire('identity'))
    first = client.ok('cascade', {'left': alpha, 'right': beta})
    second = client.ok('cascade', {'left': beta, 'right': alpha})
    expect(first['wire'] != second['wire'], True)
    refusal = client.reject('cascade', {'left': alpha, 'right': client.wire('inner')}, 'duplicate_pin')
    expect('wire' in refusal, False)
    return {'canceled': blank['artifact'], 'ordered': first['parents']}


def reverse(client):
    raw = client.wire('alpha')
    result = client.ok('reverse', {'left': raw})
    expect(result['wire'], client.wire('alpha-back'))
    expect(client.ok('reverse', {'left': result['wire']})['wire'], raw)
    client.reject('reverse', {'left': client.wire('short')}, 'frame_size')
    return result['artifact']


def recode(client):
    sizes = {}
    for sample in ('sparse', 'dense'):
        raw = client.wire(sample)
        flat = client.ok('recode', {'left': raw, 'version': 1})
        expect(flat['source']['identity'], flat['artifact']['identity'])
        expect(client.ok('recode', {'left': flat['wire'], 'version': 2})['wire'], raw)
        sizes[sample] = [flat['source']['bytes'], flat['artifact']['bytes']]
    expect(sizes['sparse'][0] < sizes['sparse'][1], True)
    client.reject('recode', {'left': client.wire('integer'), 'version': 1}, 'inner_short')
    return sizes


def shelve(client):
    raw = client.wire('alpha')
    stored = client.ok('shelve', {'left': raw})['stored']
    expect(stored['created'], True)
    expect(client.ok('shelve', {'left': raw})['stored']['created'], False)
    flat = client.ok('shelve', {'left': client.wire('alpha-flat')})['stored']
    expect(flat['identity'], stored['identity'])
    client.reject('shelve', {'left': client.wire('inner')}, 'duplicate_pin')
    expect(len(client.ok('cabinet')['recent']), 2)
    return {'stored': stored, 'separate_representation': flat['receipt']}


def fetch(path):
    with workbench(path) as client:
        raw = client.wire('beta')
        receipt = client.ok('shelve', {'left': raw})['stored']['receipt']
    with workbench(path) as reopened:
        expect(reopened.ok('fetch', {'receipt': receipt})['wire'], raw)
        reopened.reject('fetch', {'receipt': '0' * 64}, 'receipt_missing', 404)
        expect(len(reopened.ok('cabinet')['recent']), 1)
    return {'reopened': receipt}


def bench(client):
    raw = client.wire('alpha')
    rounds = [{'light': [0, 2], 'seen': [0, 1]}, {'light': [1, 3], 'seen': [2, 4]}]
    expect(client.ok('bench', {'left': raw, 'rounds': rounds})['bench']['matches'], True)
    rounds[1]['seen'] = [2, 6]
    report = client.ok('bench', {'left': raw, 'rounds': rounds})['bench']
    expect(report['rounds'][1], {'round': 2, 'expected': [2, 4], 'missing': [4], 'extra': [6]})
    rounds[1]['seen'] = [2, 2]
    client.reject('bench', {'left': raw, 'rounds': rounds}, 'pulse_repeat')
    return report


WORKFLOWS = {action.__name__: action for action in
             (mint, inspect, trace, compare, align, cascade, reverse, recode, shelve, fetch, bench)}


def main():
    parser = ArgumentParser(description='复演孔列生产流程。')
    parser.add_argument('workflow', nargs='?', choices=WORKFLOWS)
    args = parser.parse_args()
    for action in ([args.workflow] if args.workflow else WORKFLOWS):
        with TemporaryDirectory(prefix='boreline-demo-') as directory:
            path = Path(directory) / 'cabinet.sqlite3'
            if action == 'fetch':
                data = fetch(path)
            else:
                with workbench(path) as client:
                    data = WORKFLOWS[action](client)
            print(json.dumps({'workflow': action, 'observed': data}, ensure_ascii=False))


if __name__ == '__main__':
    main()
