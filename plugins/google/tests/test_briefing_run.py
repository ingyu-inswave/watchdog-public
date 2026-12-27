"""`bin/briefing` 과 콘솔의 `/briefing/run/<collect|note|publish>`(이슈 #20676) — 배치 세션은 DB 와 리포트 파일을 직접 열지 않고 콘솔에 시킨다.

콘솔은 `briefing.py` 를 자식으로 돌린다. 자식은 시험의 monkeypatch 를 못 받아 환경변수로 가둔다."""
import json
import os
import subprocess
import sys

import ghelpers  # noqa: F401 — 플러그인·관제소 루트·핵심 tests 를 sys.path 에 얹는다

import pytest  # noqa: E402

import briefing  # noqa: E402
import briefing_paths  # noqa: E402
import gscreens  # noqa: E402
import tracker  # noqa: E402
from helpers import LiveConsole  # noqa: E402

BIN = os.path.join(ghelpers.WD, "bin", "briefing")
NOTE = json.dumps({"schema": 2, "verdict": "오늘은 밀린 결정부터", "first": "결정 1 답하기", "suggestions": []}, ensure_ascii=False)


@pytest.fixture
def lc(monkeypatch, tmp_path):
    import console
    monkeypatch.setattr(console, "_read_token", lambda: "tok")
    monkeypatch.setenv("HOME", str(tmp_path / "home"))           # 자식이 이 PC 의 저장소와 메모리를 안 읽는다
    monkeypatch.setenv("WATCHDOG_HOME", str(tmp_path / "wd"))
    monkeypatch.setenv("WATCHDOG_NOTIFY_SINKS", "")
    tracker.connect().close()
    with LiveConsole() as live:
        yield live


def cli(lc, *args, stdin=None):
    env = dict(os.environ, WATCHDOG_OPS=lc.base, WATCHDOG_TOKEN="tok")
    env.pop("WATCHDOG_LINK", None)
    return subprocess.run([sys.executable, BIN, *args], input=stdin, env=env, capture_output=True, text=True, timeout=120)


def test_세_명령이_콘솔을_거쳐_한_벌을_돈다(lc):
    r = cli(lc, "collect", "마감")
    assert r.returncode == 0, r.stderr
    facts = json.loads(r.stdout)
    assert facts["slot"] == "close" and os.path.isfile(briefing.facts_path(facts["day"], "close"))

    r = cli(lc, "note", "마감", stdin=NOTE)
    assert r.returncode == 0, r.stderr
    with open(briefing.note_path(facts["day"], "close"), encoding="utf-8") as f:
        assert json.load(f)["verdict"] == "오늘은 밀린 결정부터"

    r = cli(lc, "publish", "마감")
    assert r.returncode == 0, r.stderr
    assert "/briefing/%s/close" % facts["day"] in r.stdout
    with open(briefing_paths.report_path(facts["day"], "close"), encoding="utf-8") as f:
        assert "오늘은 밀린 결정부터" in f.read()


def test_버려질_note_는_까닭을_돌려주고_1_로_끝난다(lc):
    r = cli(lc, "note", "개시", stdin="{깨진 글")
    assert r.returncode == 1 and "깨짐" in r.stderr
    r = cli(lc, "note", "개시", stdin="")
    assert r.returncode == 1 and "표준 입력" in r.stderr


def test_발행_앞에_수집이_없으면_1(lc):
    r = cli(lc, "publish", "개시")
    assert r.returncode == 1 and "collect" in r.stderr


def test_콘솔이_안_닿으면_1(lc):
    env = dict(os.environ, WATCHDOG_OPS="http://127.0.0.1:9", WATCHDOG_TOKEN="tok")
    env.pop("WATCHDOG_LINK", None)
    r = subprocess.run([sys.executable, BIN, "collect", "마감"], env=env, capture_output=True, text=True, timeout=60)
    assert r.returncode == 1 and "관제소" in r.stderr


def test_모르는_종류는_명령도_콘솔도_안_받는다(lc):
    assert cli(lc, "collect", "close").returncode == 2
    assert cli(lc, "guide", "마감").returncode == 2
    code = lc.post("/briefing/run/collect", {"token": ["tok"], "slot": ["../etc"]})[0]
    assert code == 400
    assert lc.post("/briefing/run/guide", {"token": ["tok"], "slot": ["open"]})[0] == 404
    assert not os.path.exists(briefing_paths.BRIEFING_DIR)


def test_토큰이_틀리면_자식을_안_띄운다(lc, monkeypatch):
    ran = []
    monkeypatch.setattr(gscreens.subprocess, "run", lambda *a, **k: ran.append(a))
    for name in ("collect", "note", "publish"):
        assert lc.post(f"/briefing/run/{name}", {"slot": ["open"], "token": ["틀림"]})[0] == 403
    assert ran == []


def test_자식이_시한을_넘기면_1_과_까닭(lc, monkeypatch):
    def slow(*a, **k):
        raise subprocess.TimeoutExpired(a[0], k["timeout"])
    monkeypatch.setattr(gscreens.subprocess, "run", slow)
    code, _loc, body = lc.post("/briefing/run/collect", {"token": ["tok"], "slot": ["open"]})
    got = json.loads(body)
    assert code == 200 and got["rc"] == 1 and "시한" in got["err"]


def test_지침은_파일_대신_명령으로_보내라고_한다():
    for slot, label in (("open", "개시"), ("close", "마감")):
        text = briefing.guide_text(slot, briefing.today())
        assert f"briefing note {label}" in text
        assert briefing_paths.BRIEFING_DIR not in text and "@" not in text.split("## 필드")[0]
    assert "--day 2026-01-02" in briefing.guide_text("open", "2026-01-02")


def test_긴_한글_note_도_받는다(lc):
    assert cli(lc, "collect", "마감").returncode == 0
    note = json.dumps({"schema": 2, "verdict": "밀린 결정부터", "suggestions": [], "filler": "가" * 20000}, ensure_ascii=False)
    assert len(note.encode("utf-8")) > 60_000
    r = cli(lc, "note", "마감", stdin=note)
    assert r.returncode == 0, r.stderr
    assert os.path.getsize(briefing.note_path(briefing.today(), "close")) == len(note.encode("utf-8"))


def test_깨진_note_는_앞의_note_를_안_덮는다(lc):
    assert cli(lc, "note", "마감", stdin=NOTE).returncode == 0
    path = briefing.note_path(briefing.today(), "close")
    r = cli(lc, "note", "마감", stdin="{깨진 글")
    assert r.returncode == 1 and "깨짐" in r.stderr
    with open(path, encoding="utf-8") as f:
        assert f.read() == NOTE
    assert os.listdir(os.path.dirname(path)).count("note.json") == 1
    assert [n for n in os.listdir(os.path.dirname(path)) if n.endswith((".new", ".tmp"))] == []


def test_앞_것이_도는_동안_같은_것은_안_띄우고_쥔_자식이_죽으면_풀린다(lc, monkeypatch):
    real_popen = subprocess.Popen
    held = []

    def fake(argv, **k):
        if not held:                                # 첫 자식은 콘솔이 손을 놓은 뒤에도 남는다(자물쇠를 물려받는다)
            held.append(real_popen([sys.executable, "-c", "import time\nwhile True: time.sleep(1)"], pass_fds=k["pass_fds"]))
        return subprocess.CompletedProcess(argv, 0, "", "")

    def run(name, slot):
        return json.loads(gscreens.briefing_run(f"/briefing/run/{name}", {"slot": [slot]})[1])

    monkeypatch.setattr(gscreens.subprocess, "run", fake)
    try:
        assert run("collect", "close")["rc"] == 0
        got = run("collect", "close")
        assert got["rc"] == 1 and "앞 것이 돈다" in got["err"]
        assert run("publish", "close")["rc"] == 0          # 다른 명령, 다른 슬롯은 안 막는다
        assert run("collect", "open")["rc"] == 0
    finally:
        for p in held:
            p.kill()
            p.wait()
    assert run("collect", "close")["rc"] == 0
