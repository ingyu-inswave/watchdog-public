#!/usr/bin/env python3
"""가상 PC 의 장면을 노는 PC 에서 돌린다(이슈 #20676 판 8) — `[pcrun.kinds.vpc]` 의 몸통. 저장소 뿌리에서 돈다.

    bin/pc-run vpc --pc lg --out <자리> -- move fails            # `tests/test_vpc_seat.py` 의 장면
    bin/pc-run vpc --out <자리> -- --long tests/test_vpc_move.py # 다른 파일이나 시험 이름. `--long` 은 긴 장면까지

낱말에 `.py` 가 있으면 pytest 에 그대로 준다. 나온 글은 표준 출력과 `<자리>/pytest.log` 에, 장면이 남긴 상태 폴더와 기록은 `<자리>/<장면>/` 에 있다(파일마다
받는 환경변수가 다르다: `VPC_SEAT_KEEP`, `VPC_MOVE_KEEP`). 종료코드는 pytest 의 것이고, 건너뛴 것만 있으면 3 이다 — 못 세운 PC 를 됐다고 읽지 않게.
남기는 것은 없다: 가상 PC 는 이 프로세스가 끝나면 커널이 거두고 폴더는 `Lab(sweep=True)` 의 딸린 프로세스가 지운다."""
import os
import subprocess
import sys
import tempfile

WD = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


def main(words):
    out, long = os.environ.get("WATCHDOG_PCRUN_OUT"), "--long" in words
    words = [w for w in words if w != "--long"]
    if not out or not words:
        sys.exit("run: WATCHDOG_PCRUN_OUT 과 장면이 있어야 한다 — bin/pc-run vpc --out <자리> -- <장면>…")
    os.makedirs(out, exist_ok=True)
    scenes = [w for w in words if ".py" not in w]
    env = {**os.environ, "VPC_SEAT_KEEP": out, "VPC_MOVE_KEEP": out, **({"WATCHDOG_VPC_LONG": "1"} if long else {}), **({"VPC_SEAT_ONLY": " ".join(scenes)} if scenes else {})}
    with tempfile.TemporaryDirectory(prefix="b") as base, open(os.path.join(out, "pytest.log"), "wb") as log:       # 짧은 자리 — 유닉스 소켓의 길이 107자다
        p = subprocess.Popen([sys.executable, "-m", "pytest", "-q", "-s", "-p", "no:cacheprovider", f"--basetemp={base}/t", *[w for w in words if ".py" in w],
                              *(["tests/test_vpc_seat.py"] if scenes else [])], cwd=WD, env=env, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
        last = b""
        for line in p.stdout:
            log.write(line)
            sys.stdout.buffer.write(line[:3000])
            sys.stdout.flush()
            last = line if line.strip() else last
        rc = p.wait()
    return rc if rc or b" passed" in last else 3


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
