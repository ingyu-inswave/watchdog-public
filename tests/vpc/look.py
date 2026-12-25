"""관제소 PC 안에서 지켜본다 — PC 마다 거울의 판정이 언제 바뀌나, 그때 이 기계의 타이머가 얼마나 밀렸나.

    python3 look.py <기록 파일> <PC>...

한 줄에 하나씩 JSON 이다. `{"t", "pc", "lost", "n", "age"}` 는 판정이나 산 세션의 수가 바뀐 때이고(콘솔이 읽는 `mirror.live` 그대로다),
`{"t", "late"}` 는 10ms 를 쉬려던 것이 20ms 넘게 밀린 때다. `t` 는 단조 시각(깬 때), `late` 는 밀린 초다. 화면이 늦은 것과 기계가 멎은 것을
가르는 데 쓴다."""
import json
import os
import sys
import threading
import time

if not os.environ.get("WATCHDOG_HOME") or not os.path.exists(os.path.expanduser("~/.vpc")):
    sys.exit("look: 가상 PC 안에서만 돈다")
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
import mirror  # noqa: E402


def main(path, *pcs):
    out = open(path, "a", buffering=1, encoding="utf-8")

    def timer():
        while True:
            t = time.monotonic()
            time.sleep(0.01)
            late = time.monotonic() - t - 0.01
            if late > 0.02:
                print(json.dumps({"t": round(time.monotonic(), 3), "late": round(late, 3)}), file=out)
    threading.Thread(target=timer, daemon=True).start()
    was = {}
    while True:
        for pc in pcs:
            got = mirror.live(pc)
            now = (got.lost, None if got.rows is None else len(got.rows))
            if was.get(pc) != now:
                was[pc] = now
                print(json.dumps({"t": round(time.monotonic(), 3), "pc": pc, "lost": now[0], "n": now[1],
                                  "age": got.age and round(got.age, 1)}), file=out)
        time.sleep(0.05)


main(*sys.argv[1:])
