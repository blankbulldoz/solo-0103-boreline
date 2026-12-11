"""Bounded production workflow examples against an isolated HTTP service."""

from argparse import ArgumentParser
from contextlib import contextmanager
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Thread
from urllib.error import HTTPError
from urllib.request import Request, urlopen
import json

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
    expect(report['rounds'][1], {
        'round': 2, 'tag': None, 'scope': None, 'scope_full': True,
        'expected': [2, 4], 'missing': [4], 'extra': [6],
        'not_visible': [], 'contradiction': [], 'matches': False})
    rounds[1]['seen'] = [2, 2]
    client.reject('bench', {'left': raw, 'rounds': rounds}, 'pulse_repeat')

    # 可见范围：范围外的预期不算少亮；范围外的实测使该轮记录自相矛盾。
    scoped = client.ok('bench', {'left': raw, 'label': '复演-可见范围', 'rounds': [
        {'light': [1, 3], 'seen': [2], 'scope': [2, 4]},
        {'light': [1, 3], 'seen': [2, 4], 'scope': [2], 'tag': '边界轮'},
    ]})['bench']
    first, second = scoped['rounds']
    expect((first['missing'], first['not_visible'], first['contradiction']), ([4], [], []))
    expect((second['missing'], second['not_visible'], second['contradiction']),
           ([], [4], [4]))
    group = scoped['review']['groups'][0]
    expect(group['fewer_lit'], [{'pin': 4, 'rounds': [1]}])
    pin4 = next(p for p in group['pins'] if p['pin'] == 4)
    expect(pin4['status'], 'fewer_lit')
    expect([b['observation'] for b in pin4['basis']], ['missing', 'contradiction'])
    client.reject('bench', {'left': raw, 'rounds': [
        {'light': [0], 'seen': [0], 'scope': [99]}]}, 'pulse_scope_pin')
    client.reject('bench', {'left': raw, 'rounds': [
        {'light': [0], 'seen': [0], 'scope': [0, 0]}]}, 'pulse_scope_repeat')

    # 补测规划：历史轮只覆盖输出 0，盲区为 1；两张表都能覆盖时取最少 1 轮且编号确定。
    planned = client.ok('bench-plan', {'left': raw, 'remaining': 2, 'rounds': [
        {'light': [0, 2], 'seen': [0], 'scope': [0]}],
        'candidates': [{'id': 'a', 'scope': [1]}, {'id': 'b', 'scope': [1, 2]}]})['plan']
    expect(planned['blind'], [1])
    expect((planned['minimum_rounds'], planned['selection'][0]['id'],
            planned['within_remaining'], planned['feasible']), (1, 'a', True, True))
    over_budget = client.ok('bench-plan', {'left': raw, 'remaining': 0, 'rounds': [
        {'light': [0, 1, 2, 3, 4, 5, 6, 7], 'seen': [], 'scope': [0]}],
        'candidates': [{'id': 'x', 'scope': [1, 2]}, {'id': 'y', 'scope': [3, 4]},
                       {'id': 'z', 'scope': [5, 6, 7]}]})['plan']
    expect((over_budget['minimum_rounds'], over_budget['within_remaining'],
            over_budget['verdict']), (3, False, '本班无法核清'))
    impossible = client.ok('bench-plan', {'left': raw, 'remaining': 3, 'rounds': [
        {'light': [0, 2], 'seen': [0], 'scope': [0]}],
        'candidates': [{'id': 'c', 'scope': [2]}]})['plan']
    expect((impossible['feasible'], impossible['missing_pins']), (False, [1]))
    return {'legacy': report, 'scoped': scoped['review'], 'planned': planned,
            'over_budget': over_budget, 'impossible': impossible}


WORKFLOWS = {action.__name__: action for action in
             (mint, inspect, trace, compare, cascade, reverse, recode, shelve, fetch, bench)}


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
