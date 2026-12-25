"""bin/deploy-console 이 작업자 PC 의 코드를 챙기는 자리(이슈 #20676 판 4 과제 4).

울타리 `worker-code` 의 함수 둘을 떼어 가짜 python3 으로 돌리고, 끝에서 샌드박스(`test_deploy_console.Box`)로 배포 전체를 한 번 돌린다."""
import contextlib
import fcntl
import json
import os
import subprocess
import threading
import time

import pytest

import pccode
from test_deploy_console import GOLDEN, SCRIPT_TEXT, _personal_box, _snapshot, wd_template  # noqa: F401 — fixture

LINES = SCRIPT_TEXT.splitlines()


def _at(text):
    return [i for i, s in enumerate(LINES) if s.strip().startswith(text)]


def _block():
    [a], [b] = _at("# >>> worker-code"), _at("# <<< worker-code")
    return "\n".join(LINES[a + 1:b])


def _run(tmp_path, links, rc=0):
    (tmp_path / "run").mkdir(exist_ok=True)
    for n in links:
        (tmp_path / "run" / n).touch()
    (tmp_path / "python3").write_text(f'#!/bin/sh\necho "$@" >> {tmp_path}/called\nexit {rc}\n')
    (tmp_path / "python3").chmod(0o755)
    script = f'set -euo pipefail\nWD_HOME="{tmp_path}"\nSRC=/src\nDST=/dst\n{_block()}\nworker_code_prepare\nworker_code_watch\necho rc-ok\n'
    p = subprocess.run(["bash", "-c", script], env=dict(os.environ, PATH=f"{tmp_path}:{os.environ['PATH']}"), capture_output=True, text=True, timeout=30)
    called = tmp_path / "called"
    return p, called.read_text().splitlines() if called.exists() else []


@pytest.mark.parametrize("links", [[], ["units.json"], ["units.json", "link-loopback.json", "link-loopback.lock"]])
def test_without_a_worker_nothing_runs_and_nothing_is_said(tmp_path, links):
    p, called = _run(tmp_path, links)
    assert (p.returncode, p.stdout, p.stderr, called) == (0, "rc-ok\n", "", [])


def test_with_a_worker_the_code_is_prepared_and_watched(tmp_path):
    p, called = _run(tmp_path, ["link-loopback.json", "link-w1.json"])
    assert p.returncode == 0 and p.stderr == ""
    assert called == ["/src/pccode.py prepare --deploy /dst --src /src", "/src/pccode.py watch"]


def test_a_failure_is_a_note_and_the_deploy_goes_on(tmp_path):
    p, called = _run(tmp_path, ["link-w1.json"], rc=1)
    assert p.returncode == 0 and "rc-ok" in p.stdout and p.stderr.count("주의:") == 1
    assert len(called) == 1                             # 못 지었으면 옛 묶음을 두고 「맞췄다」고 말하지 않는다


@pytest.mark.parametrize("links,rc,left", [(["link-w1.json"], 0, True), (["link-w1.json"], 1, False), (["link-loopback.json"], 0, False)])
def test_code_that_was_not_packed_by_this_deploy_is_not_left_to_send(tmp_path, links, rc, left):
    """못 지었거나 작업자가 없어 안 지은 배포는 앞 배포가 적은 「보낼 것」을 지운다. 다리는 없으면 스스로 짓는다."""
    want = tmp_path / "run" / "pc-code" / "want.json"
    want.parent.mkdir(parents=True)
    want.write_text("{}")
    p, _called = _run(tmp_path, links, rc=rc)
    assert (p.returncode, want.exists()) == (0, left) and p.stdout == "rc-ok\n" and p.stderr.count("주의:") == (1 if rc else 0)


def test_a_step_that_ignores_the_signal_is_killed():
    lines = [s for s in _block().splitlines() if "pccode.py" in s and "timeout" in s]
    assert len(lines) == 2 and all("timeout -k 5 " in s for s in lines)


def test_the_order_in_the_script():
    """새 콘솔이 답한 뒤에 짓고, 다리를 다시 띄우고, 그다음에 본다. 복사할 것이 없는 배포도 본다 — `bin/` 만 바뀌면 배포 사본은 그대로다."""
    early, prepare = _at("worker_code_prepare")[-2:]
    early_watch, watch = _at("worker_code_watch")[-2:]
    [a], [b] = _at("# >>> pc-link-restart"), _at("# <<< pc-link-restart")
    assert max(_at("rb_disarm")) < prepare < a < b < watch
    [same] = _at('echo "변경 없음')
    assert _at("write_deployed_from")[0] < early < early_watch < same < prepare


@contextlib.contextmanager
def _bridge(home, name):
    """이어진 척하는 다리 — `want.json` 을 보면 그 코드를 놓았다고 적는다(진짜 다리와 짝의 몫)."""
    run, stop = home / ".watchdog" / "run", threading.Event()
    run.mkdir(parents=True)
    row = {"name": name, "state": "이어짐", "why": "", "since": "", "code": {"at": "0" * 32, "why": ""}}
    (run / f"link-{name}.json").write_text(json.dumps(row))

    def follow():
        while not stop.is_set():
            with contextlib.suppress(OSError, ValueError):
                row["code"]["at"] = json.loads((run / "pc-code" / "want.json").read_text())["code"]
                (run / ".new").write_text(json.dumps(row))
                os.replace(run / ".new", run / f"link-{name}.json")
            time.sleep(0.2)
    with open(run / f"link-{name}.lock", "w") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        t = threading.Thread(target=follow, daemon=True)
        t.start()
        try:
            yield run
        finally:
            stop.set()
            t.join()


def test_a_whole_deploy_hands_the_code_to_the_worker(tmp_path, wd_template, tls_pki):  # noqa: F811
    """배포 전체. 작업자가 있어도 다른 줄은 그대로이고, 두 번째 배포(복사할 것 없음)는 원본의 `bin/` 만 바뀐 것도 나른다."""
    box = _personal_box(tmp_path, wd_template, tls_pki)
    with _bridge(box.home, "w1") as run:
        r = box.run(rules=box.rules("https://192.0.2.8:8097"))
        got = _snapshot(box, r)
        assert r.returncode == 0, r.stderr
        code = json.loads((run / "pc-code" / "want.json").read_text())
        assert code["facts"] == {"url": "https://192.0.2.8:8097", "bind": "192.0.2.8", "port": 8097}
        line = f"작업자의 코드: w1 — {code['code'][:8]}"
        assert line in got["stdout"] and [s for s in got["stdout"] if s != line] == GOLDEN["stdout"] and got["stderr"] == GOLDEN["stderr"]
        with open(box.wd / "bin" / "issue-log", "a", encoding="utf-8") as f:
            f.write("# 고침\n")
        r = box.run(rules=box.rules("https://192.0.2.8:8097"))
        now = json.loads((run / "pc-code" / "want.json").read_text())["code"]
        assert r.returncode == 0 and "변경 없음" in r.stdout and now != code["code"] and f"w1 — {now[:8]}" in r.stdout, r.stdout + r.stderr
    assert pccode.WATCH_SEC == 60
