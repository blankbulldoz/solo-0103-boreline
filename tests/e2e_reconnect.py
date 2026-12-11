"""改接工艺卡的真实 HTTP 端到端复读：提交、成品、冲突见证与并发隔离。

在临时本机服务上：
1. 4096 针全直通夹具，每针允许原口或下一口、末针只允许下一口，
   要求从提交到取回成品复读在 1 秒内完成；
2. 零号针限定只接零号输出时报无法交付，给出可复核冲突针与占用口，
   且字片柜没有任何成品写入（无需人工撤回）；
3. 同时提交两张工艺卡，各自只得到本卡结果。

运行：python3 -I tests/e2e_reconnect.py
"""

import base64
import json
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.error import HTTPError
from urllib.request import Request, urlopen

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from boreline.server import BASE, Server  # noqa: E402
from threading import Thread  # noqa: E402

WIDTH = 4096


def post(base, action, payload):
    request = Request(base + "api/" + action,
                      json.dumps(payload).encode(),
                      {"Content-Type": "application/json"})
    try:
        with urlopen(request, timeout=10) as response:
            return response.status, json.load(response)
    except HTTPError as error:
        return error.code, json.load(error)


def fixture_admit(pin_zero_only=False):
    admit = {str(i): [i, (i + 1) % WIDTH] for i in range(WIDTH - 1)}
    admit[str(WIDTH - 1)] = [0]
    if pin_zero_only:
        admit["0"] = [0]
    return admit


def main():
    with TemporaryDirectory(prefix="boreline-e2e-") as directory:
        cabinet = Path(directory) / "cabinet.sqlite3"
        server = Server(0, cabinet)
        thread = Thread(target=server.serve_forever, kwargs={"poll_interval": 0.02})
        thread.start()
        base = f"http://127.0.0.1:{server.server_port}{BASE}"
        try:
            # 原字片：4096 针全直通（环列原件，省略即直通）。
            status, made = post(base, "mint", {"pins": list(range(WIDTH)), "version": 2})
            assert status == 200 and made["ok"], made
            source_wire = made["wire"]

            # 场景一：可交付的轮转改接，端到端计时。
            payload = {"left": source_wire, "admit": fixture_admit()}
            started = time.perf_counter()
            status, result = post(base, "reconnect", payload)
            elapsed = time.perf_counter() - started
            assert status == 200 and result["ok"], result
            assert elapsed < 1.0, f"端到端耗时 {elapsed:.3f}s 超过 1 秒"

            report = result["reconnect"]
            assert report["changed"] == WIDTH, report["changed"]
            assert report["moved"] == WIDTH and report["kept"] == 0
            assert report["changes"][0] == {"pin": 0, "from": 0, "to": 1}
            assert report["changes"][-1] == {"pin": WIDTH - 1,
                                              "from": WIDTH - 1, "to": 0}

            # 成品必须通过完整字片核验，且接线正是整体轮转。
            status, inspected = post(base, "inspect", {"left": result["wire"]})
            assert status == 200 and inspected["ok"], inspected
            status, traced = post(base, "trace",
                                  {"left": result["wire"], "side": "in", "pin": 7})
            assert traced["trace"]["opposite"] == 8
            status, traced = post(base, "trace",
                                  {"left": result["wire"], "side": "in", "pin": WIDTH - 1})
            assert traced["trace"]["opposite"] == 0
            print(f"场景一 · 可交付：端到端 {elapsed * 1000:.0f} ms，"
                  f"改动 {report['changed']} 针，成品核验与追针通过")

            # 场景二：零号针限定只接零号输出，无法交付。
            bad_payload = {"left": source_wire, "admit": fixture_admit(True)}
            status, refusal = post(base, "reconnect", bad_payload)
            assert status == 422 and not refusal["ok"], refusal
            assert refusal["code"] == "no_delivery", refusal
            conflict = refusal["conflict"]
            assert conflict["pins"] == [0, WIDTH - 1], conflict
            assert conflict["open_ports"] == [0], conflict
            assert conflict["shortage"] == 1, conflict
            # 争用口 0 的可复核占用证据。
            assert conflict["blocked"] == [], conflict
            print(f"场景二 · 无法交付：冲突针 {conflict['pins']}，"
                  f"争用口 {conflict['open_ports']}，缺口 {conflict['shortage']}")

            # 拒收不得写入任何成品：字片柜为空。
            with urlopen(base + "api/cabinet", timeout=10) as response:
                cabinet_view = json.load(response)
            assert cabinet_view["ok"] and cabinet_view["recent"] == [], cabinet_view
            print("场景二 · 拒收无成品入柜，无需人工撤回")

            # 场景三：两张工艺卡并发，各自只得到本卡结果。
            outcomes = []

            def job(kind):
                data = bad_payload if kind == "bad" else payload
                return kind, *post(base, "reconnect", data)

            with ThreadPoolExecutor(max_workers=4) as pool:
                futures = [pool.submit(job, "ok" if i % 2 == 0 else "bad")
                           for i in range(8)]
                for future in futures:
                    outcomes.append(future.result())

            ok_results = [item for item in outcomes if item[0] == "ok"]
            bad_results = [item for item in outcomes if item[0] == "bad"]
            assert len(ok_results) == 4 and len(bad_results) == 4
            for _, status_code, body in ok_results:
                assert status_code == 200 and body["reconnect"]["changed"] == WIDTH
                assert body["wire"] == result["wire"]
            for _, status_code, body in bad_results:
                assert status_code == 422 and body["code"] == "no_delivery"
                assert body["conflict"]["pins"] == [0, WIDTH - 1]
            print("场景三 · 并发 8 张工艺卡：4 张同一轮转成品、4 张同一冲突拒收，互不串卡")
        finally:
            server.shutdown()
            thread.join()


if __name__ == "__main__":
    main()
