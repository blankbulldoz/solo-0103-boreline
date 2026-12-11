"""Bounded production workflow examples against an isolated HTTP service."""

from argparse import ArgumentParser
from contextlib import contextmanager
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Thread
from time import perf_counter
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


def _route(client, legs, keep=None, version=2):
    data = {'route': [client.wire(leg) for leg in legs], 'version': version}
    if keep is not None:
        data['keep'] = keep
    return data


def _prefix_receipt(client, legs, station, version=2):
    """The sheet a station-by-station run holds after that station, recomposed."""
    return client.ok('route', _route(client, legs[:station], version=version))['artifact']['receipt']


def route(client):
    # One ordered sixteen-station route: the wide long ring and its reverse.
    legs = ['dense' if index % 2 == 0 else 'dense-back' for index in range(16)]
    keep = [2, 7, 15]
    started = perf_counter()
    delivered = client.ok('route', _route(client, legs, keep))
    expect([entry['station'] for entry in delivered['stations']], keep)
    product_raw = delivered['wire']
    kept_raw = {entry['station']: entry['wire'] for entry in delivered['stations']}
    # Keep the delivered product and each named station sheet, then read them
    # back by exact original receipt and check the bytes survive the cabinet.
    product_receipt = client.ok('shelve', {'left': product_raw})['stored']['receipt']
    kept_receipts = {station: client.ok('shelve', {'left': raw})['stored']['receipt']
                     for station, raw in kept_raw.items()}
    expect(client.ok('fetch', {'receipt': product_receipt})['wire'], product_raw)
    for station, receipt in kept_receipts.items():
        expect(client.ok('fetch', {'receipt': receipt})['wire'], kept_raw[station])
        summary = client.ok('inspect', {'left': kept_raw[station]})['artifact']
        expect(summary['receipt'], receipt)
        # Each kept sheet must re-read as the ordered prefix product of its
        # own route segment, not as some later or all-station composition.
        expect(summary['receipt'], _prefix_receipt(client, legs, station))
    expect(client.ok('inspect', {'left': product_raw})['artifact']['receipt'],
           _prefix_receipt(client, legs, 16))
    elapsed = perf_counter() - started
    expect(elapsed < 1.0, True)

    # Same route, station 7 replaced by a same-order sheet whose only change
    # is that positions 0 and 1 are exchanged, then stations 7 and 8 swapped.
    replaced = list(legs)
    replaced[6] = 'dense-swap01'
    replaced[6], replaced[7] = replaced[7], replaced[6]
    altered = client.ok('route', _route(client, replaced, keep))
    expect(altered['wire'] != delivered['wire'], True)
    expect(altered['artifact']['receipt'] != delivered['artifact']['receipt'], True)
    before = {entry['station']: entry['artifact']['receipt'] for entry in delivered['stations']}
    after = {entry['station']: entry['artifact']['receipt'] for entry in altered['stations']}
    # The swapped segment pair both differ in wiring, but they can be inverse
    # partners whose prefix ends up identical; make sure at least one kept
    # station carries the real order, and that every kept sheet matches its
    # own route's ordered prefix.
    expect(before[7] != after[7] or before[15] != after[15], True)
    for order, entries in (('first', delivered['stations']), ('second', altered['stations'])):
        for entry in entries:
            legs_for = legs if order == 'first' else replaced
            expect(entry['artifact']['receipt'], _prefix_receipt(client, legs_for, entry['station']))

    # A tail-valid but inner-broken sheet at station 12: only the failing
    # station and its refusal evidence come back, with no early station sheet
    # that could be taken for this run's product.
    broken = list(legs)
    broken[11] = 'dense-inner'
    refusal = client.reject('route', _route(client, broken, keep), 'duplicate_pin')
    expect(refusal['station'], 12)
    expect('wire' in refusal or 'stations' in refusal or 'artifact' in refusal, False)

    # Another operator running the original two-segment cascade at the same
    # time still gets the correct ordered result.
    baseline = client.ok('cascade', {'left': client.wire('alpha'), 'right': client.wire('beta')})
    outcomes = {}

    def parallel_route():
        outcomes['route'] = client.call('route', _route(client, broken, keep))

    def parallel_cascade():
        outcomes['cascade'] = client.call('cascade', {
            'left': client.wire('alpha'), 'right': client.wire('beta')})

    threads = [Thread(target=parallel_route), Thread(target=parallel_cascade)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    expect(outcomes['route'][0], 422)
    expect(outcomes['cascade'][1]['wire'], baseline['wire'])

    return {'product': delivered['artifact'], 'kept': kept_receipts, 'seconds': round(elapsed, 3),
            'altered': {'product': altered['artifact'], 'kept': after},
            'refused': refusal, 'parallel': baseline['artifact']}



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
             (mint, inspect, trace, compare, cascade, route, reverse, recode, shelve, fetch, bench)}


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
