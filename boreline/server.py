from argparse import ArgumentParser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
import sqlite3
from threading import BoundedSemaphore
from urllib.parse import urlsplit

from .assets import asset
from .cabinet import Cabinet
from .examples import EXAMPLES, example
from .faults import Refusal
from .handover import build_standard
from .intake import request_json
from .operations import Workbench
from .reply import byte_payload, download_reply, json_reply, respond

BASE = '/boreline/'


class Server(ThreadingHTTPServer):
    request_queue_size = 16
    daemon_threads = False

    def __init__(self, port, cabinet, quiet=True):
        self.quiet = quiet
        self.slots = BoundedSemaphore(8)
        self.workbench = Workbench(Cabinet(cabinet))
        super().__init__(('127.0.0.1', port), Handler)

    def process_request(self, request, client_address):
        self.slots.acquire()
        try:
            super().process_request(request, client_address)
        except BaseException:
            self.slots.release()
            raise

    def process_request_thread(self, request, client_address):
        try:
            super().process_request_thread(request, client_address)
        finally:
            self.slots.release()


class Handler(BaseHTTPRequestHandler):
    def setup(self):
        self.request.settimeout(3)
        super().setup()

    def log_message(self, format, *args):
        if not self.server.quiet:
            super().log_message(format, *args)

    @property
    def route(self):
        try:
            path = urlsplit(self.path).path
        except ValueError:
            return None
        if path.startswith(BASE):
            return path[len(BASE):]
        return None

    def missing(self):
        json_reply(self, 404, {"ok": False, "code": "route", "message": "找不到该操作。"})

    def do_GET(self):
        route = self.route
        try:
            if result := asset(route):
                respond(self, 200, *result)
            elif route == 'api/examples':
                json_reply(self, 200, {"ok": True, "examples": EXAMPLES})
            elif route and route.startswith('api/example/'):
                charset_key = route[len('api/example/'):]
                json_reply(self, 200, {"ok": True, "wire": byte_payload(example(charset_key))})
            elif route == 'api/cabinet':
                rows = self.server.workbench.cabinet.recent()
                json_reply(self, 200, {"ok": True, "recent": rows})
            elif route == 'api/handover/standard':
                payload = self.server.workbench.handover({"route": "standard"})
                json_reply(self, 200, {"ok": True, **payload})
            elif route == 'api/handover/standard-file':
                bundle = build_standard()
                download_reply(self, 200, bundle.raw, "boreline-route-32.brh")
            else:
                self.missing()
        except Refusal as exc:
            json_reply(self, 404, exc.public())
        except sqlite3.Error:
            self.storage_error()

    def do_POST(self):
        route = self.route
        app = self.server.workbench
        if not route or not route.startswith('api/') or route[4:] not in app.actions:
            self.missing()
            return
        try:
            result = app.run(route[4:], request_json(self))
        except Refusal as exc:
            status = {"receipt_missing": 404, "cabinet_integrity": 503, "request_limit": 413,
                      "request_length": 400, "request_json": 400, "request_timeout": 408}
            json_reply(self, status.get(exc.code, 422), exc.public())
        except sqlite3.Error:
            self.storage_error()
        else:
            json_reply(self, 200, {"ok": True, **result})

    def storage_error(self):
        json_reply(self, 503, {"ok": False, "code": "cabinet", "message": "字片柜暂时不可用。"})


def main():
    parser = ArgumentParser(description="启动孔列工位。")
    parser.add_argument('--port', type=int, default=18743)
    parser.add_argument('--cabinet', type=Path, default=Path('.boreline/cabinet.sqlite3'))
    args = parser.parse_args()
    with Server(args.port, args.cabinet, quiet=False) as server:
        print(f"孔列工位 http://127.0.0.1:{server.server_port}{BASE}", flush=True)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass


if __name__ == '__main__':
    main()
