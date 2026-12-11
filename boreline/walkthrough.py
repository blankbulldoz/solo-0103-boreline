"""Bounded production workflow examples against an isolated HTTP service."""

from argparse import ArgumentParser
from base64 import b64decode, b64encode
from contextlib import contextmanager
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Thread
from urllib.error import HTTPError
from urllib.request import Request, urlopen
import json

from .handover import ROUTE_LIMIT, canonical_seeds
from .server import BASE, Server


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


def _receive_reject(client, file_b64):
    status, result = client.call('receive', {'file': file_b64})
    if status != 422 or result.get('ok') is not False:
        raise RuntimeError(f'篡改交接件应整件拒收：{status} {result}')
    if result.get('offset') is None:
        raise RuntimeError(f'拒收必须指出字节位置：{result}')
    return result


def handover(client):
    # 原柜先有一张可按回执取回的片；交接打包不得影响它。
    alpha = client.wire('alpha')
    alpha_receipt = client.ok('shelve', {'left': alpha})['stored']['receipt']

    # 题目规定的 32 站标准路线：四种站依序重复八次，整件不超过 40 KiB。
    built = client.ok('handover', {'route': 'standard'})
    meta = built['handover']
    expect(meta['stations'], 32)
    expect(meta['blocks'], 4)
    expect(meta['bytes'] <= ROUTE_LIMIT, True)
    document = b64decode(built['file'])
    expect(len(document), meta['bytes'])
    rows = meta['station_rows']
    expect([row['order'] for row in rows], list(range(1, 33)))
    seeds = canonical_seeds()
    expect([row['receipt'] for row in rows], [sha256(seed.raw).hexdigest() for seed in seeds])
    dense_rows = [rows[0], rows[1]]
    expect(dense_rows[0]['identity'], dense_rows[1]['identity'])
    expect(dense_rows[0]['receipt'] != dense_rows[1]['receipt'], True)
    expect([row['code'] for row in dense_rows], [2, 1])
    expect([block['stations'] for block in meta['block_rows']],
           [[1, 5, 9, 13, 17, 21, 25, 29], [2, 6, 10, 14, 18, 22, 26, 30],
            [3, 7, 11, 15, 19, 23, 27, 31], [4, 8, 12, 16, 20, 24, 28, 32]])

    # 最后一站换成「有效尾签但环内重复」的坏片：打包即整件拒收并定位到第 32 站。
    dense = client.wire('dense')
    dense_flat = client.ok('recode', {'left': dense, 'version': 1})['wire']
    roles = [('大阶长环·第一代·环列', dense), ('大阶长环·第二代·直列', dense_flat),
             ('大阶疏环环列', client.wire('sparse')),
             ('大阶直通环列', client.wire('wide-identity'))]
    stations = [{'name': name, 'wire': wire} for _ in range(8) for name, wire in roles]
    stations[-1] = {'name': '第 32 站 · 环内重复坏片', 'wire': client.wire('inner')}
    bad = client.reject('handover', {'stations': stations}, 'duplicate_pin')
    expect(bad['offset'], 15)
    expect(bad['details']['station'], 32)
    expect('file' in bad, False)

    # 打包失败不留写入：原柜回执仍可照常取回，最近件仍是当初一张。
    expect(client.ok('fetch', {'receipt': alpha_receipt})['wire'], alpha)
    expect([row['receipt'] for row in client.ok('cabinet')['recent']], [alpha_receipt])

    # 收件文件改动一处字节：开件整件拒收并给出位置（首部、正文、尾签三种落点）。
    tamper_offsets = {
        'magic': 0,
        'body': len(document) // 2,
        'outer_tail': len(document) - 1,
    }
    tampered = {}
    for label, offset in tamper_offsets.items():
        mutated = bytearray(document)
        mutated[offset] ^= 0x01
        refusal = _receive_reject(client, b64encode(bytes(mutated)).decode())
        tampered[label] = {'code': refusal['code'], 'offset': refusal['offset']}

    # 另一端换一个空柜重新打开：不依赖原柜，逐站取回字节一模一样的 BOF。
    with TemporaryDirectory(prefix='boreline-handover-') as directory:
        empty_path = Path(directory) / 'empty-cabinet.sqlite3'
        with workbench(empty_path) as receiver:
            opened = receiver.ok('receive', {'file': built['file']})
            expect(len(opened['stations']), 32)
            for station, seed in zip(opened['stations'], seeds):
                expect(station['wire'], b64encode(seed.raw).decode('ascii'))
            last = receiver.ok('handover_station', {'file': built['file'], 'order': 32})
            expect(last['wire'], b64encode(seeds[-1].raw).decode('ascii'))
            registered = receiver.ok('receive', {'file': built['file'], 'shelve': True})['registered']
            expect(len(registered), 4)
            for row in registered:
                fetched = receiver.ok('fetch', {'receipt': row['receipt']})
                expect(fetched['artifact']['receipt'], row['receipt'])

    return {'document_bytes': meta['bytes'], 'sha256': meta['sha256'],
            'stations': 32, 'unique_blocks': 4, 'tamper_rejections': tampered,
            'bad_last': {'code': bad['code'], 'offset': bad['offset'], 'station': 32},
            'empty_cabinet': '32 stations exact; 4 blocks registered and fetched'}


WORKFLOWS = {action.__name__: action for action in
             (mint, inspect, trace, compare, cascade, reverse, recode, shelve, fetch, bench, handover)}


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
