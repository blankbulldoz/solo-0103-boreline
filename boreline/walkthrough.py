"""Bounded production workflow examples against an isolated HTTP service."""

from argparse import ArgumentParser
from contextlib import contextmanager
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Thread
from urllib.error import HTTPError
from urllib.request import Request, urlopen
import base64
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
    expect(report['rounds'][1], {'round': 2, 'expected': [2, 4], 'missing': [4], 'extra': [6]})
    rounds[1]['seen'] = [2, 2]
    client.reject('bench', {'left': raw, 'rounds': rounds}, 'pulse_repeat')
    return report


def handover(path, receiving):
    """Send one handover file; reopen a workbench with an empty cabinet to receive."""
    with workbench(path) as client:
        raw = client.wire('dense')
        base = client.ok('inspect', {'left': raw})['artifact']
        expect(base['width'], 8192)
        stages = [{'input': {'shift': [0, 4096, 1]}},
                  {'output': {'swap': [0, 8192]}},
                  {'input': {'restore': True}}]
        made = client.ok('handout', {'left': raw, 'stages': stages})
        expect(made['handover']['bytes'] <= 40 * 1024, True)
        expect(made['handover']['width'], 8192)
        Path(receiving).write_bytes(base64.b64decode(made['handover_wire']))
        only_file = Path(receiving).read_bytes()
    # Receiver starts from a fresh workbench and its own empty cabinet.
    with workbench(Path(receiving).with_suffix('.sqlite3')) as receiver:
        client = receiver
        expect(client.ok('cabinet')['recent'], [])
        file = base64.b64encode(only_file).decode('ascii')
        expect(client.ok('handinspect', {'handover': file})['handover']['width'], 8192)
        seen = []
        for stage in range(4):
            report = client.ok('handtrace',
                               {'handover': file, 'stage': stage, 'side': 'in', 'pin': 0})['trace']
            seen.append(report['opposite'])
        expect(seen, [1, 2, 3, 0])
        second = client.ok('handartifact', {'handover': file, 'stage': 2, 'version': 2})
        first = client.ok('handartifact', {'handover': file, 'stage': 2, 'version': 1})
        expect(first['artifact']['identity'], second['artifact']['identity'])
        checked = client.ok('trace', {'left': second['wire'], 'side': 'in', 'pin': 0})['trace']
        expect(checked['opposite'], 3)
        refusal = client.reject('handnext', {'handover': file,
                                             'stage': {'input': {'changes': [[1, 0]], 'keep': [1]}}},
                                'label_reserved')
        expect((refusal['side'], refusal['label']), ('input', 1))
        # The refused edition leaves the untouched file and its issued stages traceable.
        with TemporaryDirectory(prefix='boreline-receiver-') as spare:
            with workbench(Path(spare) / 'cabinet.sqlite3') as reopened:
                expect(reopened.ok('handinspect', {'handover': file})['handover']['receipt'],
                       made['handover']['receipt'])
                again = reopened.ok('handartifact', {'handover': file, 'stage': 2, 'version': 2})
                expect(again['artifact'], second['artifact'])
                expect(reopened.ok('handtrace', {'handover': file, 'stage': 3, 'side': 'in',
                                                 'pin': 0})['trace']['opposite'], 0)
        return {'bytes': made['handover']['bytes'], 'traced': seen, 'refused': refusal['message']}


WORKFLOWS = {action.__name__: action for action in
             (mint, inspect, trace, compare, cascade, reverse, recode, shelve, fetch, bench,
              handover)}


def main():
    parser = ArgumentParser(description='复演孔列生产流程。')
    parser.add_argument('workflow', nargs='?', choices=WORKFLOWS)
    args = parser.parse_args()
    for action in ([args.workflow] if args.workflow else WORKFLOWS):
        with TemporaryDirectory(prefix='boreline-demo-') as directory:
            path = Path(directory) / 'cabinet.sqlite3'
            if action == 'fetch':
                data = fetch(path)
            elif action == 'handover':
                data = handover(path, Path(directory) / 'handover.bhl')
            else:
                with workbench(path) as client:
                    data = WORKFLOWS[action](client)
            print(json.dumps({'workflow': action, 'observed': data}, ensure_ascii=False))


if __name__ == '__main__':
    main()
