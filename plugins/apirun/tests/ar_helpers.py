"""`apirun` 시험의 준비(이슈 #20637) — 가짜 OpenCode 로 도는 구동기를 시험의 상태 뿌리에 싣는다. 핵심의 계약 시험도 이것을 쓴다."""
import contextlib
import json
import os
import signal
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
SITE = """[plugins.apirun.places.lab]
base_url = "http://127.0.0.1:9/v1"
models = ["small", "big"]
efforts = ["low", "high"]
"""


def api_driver(monkeypatch, tmp_path, **knobs):
    """켠 구동기 객체. 다 쓰면 `reap()` 을 부른다. 못 부르고 죽으면 감독이 스스로 끝난다(`fake_super.die_with`)."""
    import driver
    import tracker
    monkeypatch.syspath_prepend(os.path.dirname(HERE))
    import ar_driver
    import ar_state
    monkeypatch.setenv("WATCHDOG_HOME", str(tmp_path / "wdhome"))
    monkeypatch.setenv("WATCHDOG_TRACKER_DB", tracker.DB_PATH)      # 감독은 다른 프로세스라 conftest 의 덮개가 안 닿는다
    tracker.connect().close()                                       # 설정(`api.*`)은 읽기로만 연다. 파일이 없으면 못 읽는 관제소다
    api_specs()
    monkeypatch.setattr(ar_driver, "SUPER", os.path.join(HERE, "fake_super.py"))
    monkeypatch.setattr(ar_driver, "scope", lambda sid: [])
    monkeypatch.setattr(ar_driver, "why_not", lambda: "")
    monkeypatch.setenv("AR_FAKE_OWNER", f"{os.getpid()} {ar_state.proc_start(os.getpid())}")      # 이 프로세스가 죽으면 감독도 죽는다
    monkeypatch.setenv("WATCHDOG_PLUGINS", "apirun")                # 감독도 이 구동기를 싣는다. 안 실으면 새 세션을 못 띄우는 관제소로 안다
    set_knobs(monkeypatch, **knobs)
    site = tmp_path / "site.toml"
    site.write_text(SITE, encoding="utf-8")
    monkeypatch.setenv("WATCHDOG_SITE", str(site))
    obj = ar_driver.ApiDriver()
    driver.add([("apirun", obj)])
    assert ar_state.folder().startswith(str(tmp_path))
    return obj


def api_specs():
    """설정 칸 `api.*` 을 이 시험에 넣는다. 싣기는 프로세스마다 한 번인데 루트 conftest 가 시험마다 칸을 되돌려, 앞 시험이 실은 뒤에는 저절로 안
    들어온다(진짜 프로세스는 되돌리지 않는다)."""
    import ar_set
    import defaults
    if ar_set.KEYS[0] not in defaults._BY_KEY:
        defaults.add_specs([(s, (ar_set.GROUP, ar_set.TITLE)) for s in ar_set.SPECS])


def set_knobs(monkeypatch, **knobs):
    monkeypatch.setenv("AR_FAKE", json.dumps(knobs))


def reap():
    """이 상태 뿌리의 감독을 모두 죽인다. 상자 자리의 가짜는 함께 죽는다."""
    st = sys.modules.get("ar_state")
    if st is None:
        return
    for sid in st.sids():
        s = st.read(sid)
        with contextlib.suppress(ProcessLookupError):
            if s and st.alive(s):
                os.kill(s["pid"], signal.SIGKILL)


def until(fn, sec=10, why=""):
    end = time.monotonic() + sec
    while time.monotonic() < end:
        got = fn()
        if got:
            return got
        time.sleep(0.02)
    raise AssertionError(f"{sec}초 안에 안 됐다 {why}")
