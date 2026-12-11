"""改接求解器的独立校验：穷举小规模最优解、基准夹具、冲突见证与并发隔离。

运行：python3 -I -m tests.test_reconnect
"""

import itertools
import random
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from boreline.codec import make, verify
from boreline.faults import Refusal
from boreline.model import Wiring
from boreline.reconnect import reconnect, Unreachable


def brute_force(original, admit):
    """穷举全部合法置换，返回 (最小改动数, 字典序最小序列) 或 None。"""
    width = len(original)
    best = None
    for perm in itertools.permutations(range(width)):
        legal = True
        for pin, ports in admit.items():
            if perm[pin] not in ports:
                legal = False
                break
        if not legal:
            continue
        for pin in range(width):
            if pin not in admit and perm[pin] != original[pin]:
                legal = False
                break
        if not legal:
            continue
        changed = sum(1 for pin in range(width) if perm[pin] != original[pin])
        if best is None or changed < best[0] or (changed == best[0] and perm < best[1]):
            best = (changed, perm)
    return best


def artifact(destinations, version=2):
    return verify(make(Wiring.checked(destinations), version).raw)


def check_random_cases():
    random.seed(20261211)
    for width in range(1, 9):
        for trial in range(300):
            destinations = list(range(width))
            random.shuffle(destinations)
            source = artifact(destinations)
            pins = random.sample(range(width), random.randrange(width + 1))
            admit = {}
            for pin in pins:
                count = random.randint(1, min(width, 3))
                admit[pin] = sorted(random.sample(range(width), count))
            expected = brute_force(destinations, admit)
            try:
                result, report = reconnect(source, {"admit": {str(k): v for k, v in admit.items()}})
            except Unreachable as exc:
                assert expected is None, (width, trial, admit, "求解器误报无法交付")
                _check_witness(exc.witness, destinations, admit)
                continue
            assert expected is not None, (width, trial, admit, "求解器漏报冲突")
            assert result.destinations == expected[1], (width, trial, admit, result.destinations, expected)
            assert report["changed"] == expected[0]
            # 回传改表可逐针核对
            for row in report["changes"]:
                assert destinations[row["pin"]] == row["from"]
                assert result.destinations[row["pin"]] == row["to"]
                assert row["from"] != row["to"]
            assert report["changed"] == len(report["changes"])
    print("随机穷举对照：全部一致（含冲突见证）")


def _check_witness(witness, original, admit):
    pins = witness["pins"]
    assert pins and pins == sorted(pins)
    # 见证针必须全是准用表内的针
    assert all(pin in admit for pin in pins)
    open_ports = set()
    for pin in pins:
        for port in admit[pin]:
            open_ports.add(port)
    # 被固定针占住的口要能追到占用针
    for item in witness["blocked"]:
        holder = next(pin for pin in range(len(original))
                      if pin not in admit and original[pin] == item["port"])
        assert holder == item["held_by"]
        open_ports.discard(item["port"])
    assert open_ports == set(witness["open_ports"])
    assert witness["shortage"] == len(pins) - len(open_ports) > 0


def check_fixture_4096():
    width = 4096
    identity = list(range(width))
    source = artifact(identity)

    # 每针允许原口或下一口，末针只允许下一口，末口之后回到零
    admit = {str(i): [i, (i + 1) % width] for i in range(width - 1)}
    admit[str(width - 1)] = [0]

    started = time.perf_counter()
    result, report = reconnect(source, {"admit": admit})
    elapsed = time.perf_counter() - started

    expected = [(i + 1) % width for i in range(width)]
    assert list(result.destinations) == expected
    assert report["changed"] == width and report["moved"] == width and report["kept"] == 0
    assert len(report["changes"]) == width
    assert report["changes"][0] == {"pin": 0, "from": 0, "to": 1}
    assert report["changes"][-1] == {"pin": width - 1, "from": width - 1, "to": 0}
    print(f"4096 针全直通改接：{elapsed * 1000:.1f} ms，改动 {report['changed']} 针，整体轮转正确")
    return elapsed


def check_conflict_4096():
    width = 4096
    source = artifact(list(range(width)))
    admit = {str(i): [i, (i + 1) % width] for i in range(width - 1)}
    admit[str(width - 1)] = [0]
    admit["0"] = [0]  # 零号针限定只接零号输出
    try:
        reconnect(source, {"admit": admit})
    except Unreachable as exc:
        witness = exc.witness
        assert witness["pins"] == [0, width - 1], witness
        assert witness["open_ports"] == [0], witness
        assert witness["shortage"] == 1
        _check_witness(witness, list(range(width)),
                       {int(k): v for k, v in admit.items()})
        print(f"4096 针冲突：无法交付，冲突针 {witness['pins']}，争用口 {witness['open_ports']}")
        return
    raise AssertionError("应当无法交付")


def check_lexicographic_tie():
    # 无原口边的四针夹具，存在两个同费用完美匹配，取字典序最小
    source = artifact(list(range(4)))
    admit = {"0": [2, 3], "1": [2, 3], "2": [0, 1], "3": [0, 1]}
    result, report = reconnect(source, {"admit": admit})
    assert list(result.destinations) == [2, 3, 0, 1], result.destinations
    assert report["changed"] == 4
    print("并列字典序：[2,3,0,1] 优先于 [3,2,1,0]")


def check_kept_pins():
    # 未列出的针保持原接法，固定针占口会挤压可动针
    source = artifact([2, 0, 1, 3])
    # 固定针 1->0、2->1、3->3，占住口 0/1/3，只剩口 2；针 0 准用口含 2
    admit = {"0": [0, 1, 2]}
    result, report = reconnect(source, {"admit": admit})
    assert list(result.destinations) == [2, 0, 1, 3]
    assert report["changed"] == 0 and report["kept"] == 3 and report["moved"] == 1
    # 准用口全被固定针占死
    try:
        reconnect(source, {"admit": {"0": [0]}})
    except Unreachable as exc:
        assert exc.witness["pins"] == [0]
        assert exc.witness["blocked"] == [{"port": 0, "held_by": 1}]
        assert exc.witness["shortage"] == 1
        print("固定针占死准用口：给出占用针与口的见证")
    else:
        raise AssertionError("应当无法交付")


def check_input_refusals():
    source = artifact(list(range(4)))
    for bad, code in [
        ({"admit": []}, "admit_shape"),
        ({"admit": {"x": [0]}}, "admit_pin"),
        ({"admit": {"4": [0]}}, "admit_pin"),
        ({"admit": {"0": []}}, "admit_ports"),
        ({"admit": {"0": [4]}}, "admit_ports"),
        ({"admit": {"0": "0"}}, "admit_ports"),
        ({}, "admit_shape"),
    ]:
        try:
            reconnect(source, bad)
        except Refusal as exc:
            assert exc.code == code, (bad, exc.code)
        else:
            raise AssertionError(f"坏输入未拒收：{bad}")
    print("输入拒收：码位全部正确")


def check_concurrent_isolation():
    width = 256
    source = artifact(list(range(width)))
    admit_a = {str(i): [i, (i + 1) % width] for i in range(width - 1)}
    admit_a[str(width - 1)] = [0]
    admit_b = {"0": [0]}
    admit_b.update({str(i): [i, (i + 1) % width] for i in range(1, width - 1)})
    admit_b[str(width - 1)] = [0]

    outcomes = []

    def job(kind):
        if kind == "ok":
            result, report = reconnect(source, {"admit": admit_a})
            return kind, list(result.destinations), report["changed"]
        try:
            reconnect(source, {"admit": admit_b})
        except Unreachable as exc:
            return kind, exc.witness["pins"], exc.witness["shortage"]
        raise AssertionError("冲突卡应失败")

    with ThreadPoolExecutor(max_workers=8) as pool:
        jobs = [pool.submit(job, "ok" if i % 2 == 0 else "bad") for i in range(16)]
        for future in jobs:
            outcomes.append(future.result())

    ok = [item for item in outcomes if item[0] == "ok"]
    bad = [item for item in outcomes if item[0] == "bad"]
    assert len(ok) == 8 and len(bad) == 8
    expected = [(i + 1) % width for i in range(width)]
    assert all(item[1] == expected and item[2] == width for item in ok)
    assert all(item[1] == [0, width - 1] and item[2] == 1 for item in bad)
    print("并发 16 张工艺卡：8 张轮转成品、8 张冲突拒收，各自只得到本卡结果")


def main():
    check_random_cases()
    check_lexicographic_tie()
    check_kept_pins()
    check_input_refusals()
    elapsed = check_fixture_4096()
    check_conflict_4096()
    check_concurrent_isolation()
    assert elapsed < 1.0, "纯求解耗时超过 1 秒预算"
    print("全部校验通过")


if __name__ == "__main__":
    main()
