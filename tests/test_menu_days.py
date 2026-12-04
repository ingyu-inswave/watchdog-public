"""30일 연 날 셈(이슈 #1647 설계 6.7) — 정의·창·캐시 세 상태·열쇠."""
import datetime
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import pytest  # noqa: E402

import cache  # noqa: E402
import config  # noqa: E402
import menu_days  # noqa: E402
import ui  # noqa: E402

TODAY = datetime.date(2026, 11, 28)


def line(d, p, m="GET", t="N", s="200", x=""):
    return f"{d} 10:00:00 {m} {p} hdr_token={t} -> {s}{x}\n"


def test_window_is_thirty_days_ending_yesterday():
    assert menu_days.window(TODAY) == ("2026-10-29", "2026-11-27")
    assert menu_days.window(datetime.date(2027, 1, 5)) == ("2026-12-06", "2027-01-04")


def test_open_days_definition():
    lines = [
        line("2026-11-27", "/issues"), line("2026-11-27", "/issues"),      # 같은 날 두 번 = 하루
        line("2026-11-26", "/issues?view=list"),                             # 질의는 떼고 잰다
        line("2026-11-25", "/issues", x=" ua=headless"),                     # 상태 뒤에 붙은 headless(처음 스크립트가 놓친 꼴)
        line("2026-11-24", "/issues", s="302"), line("2026-11-23", "/issues", s="403"),
        line("2026-11-22", "/issues", t="Y"), line("2026-11-21", "/issues", m="POST"),
        line("2026-11-28", "/issues"), line("2026-10-28", "/issues"),      # 창 밖 — 오늘·31일 전
        line("2026-10-29", "/issues"),                                       # 창 첫날
        line("2026-11-20", "/issues/12"), line("2026-11-20", "/"),
        "깨진 줄\n", "",
    ]
    got = menu_days.open_days(lines, "2026-10-29", "2026-11-27", {"/", "/issues", "/plan"})
    assert got == {"/": 1, "/issues": 3, "/plan": 0}


def test_open_days_strips_base_path():
    lines = [line("2026-11-27", "/wd/issues"), line("2026-11-26", "/wd"), line("2026-11-25", "/wdx/issues")]
    got = menu_days.open_days(lines, "2026-10-29", "2026-11-27", {"/", "/issues"}, base="/wd")
    assert got == {"/": 1, "/issues": 1}


def test_missing_log_counts_zero(tmp_path):
    assert menu_days.read_days(str(tmp_path / "none.log"), "2026-10-29", "2026-11-27", {"/"}) == {"/": 0}


def test_counts_keys_are_sorted(tmp_path):
    paths = ["/plan", "/", "/issues"]
    assert list(menu_days.open_days([], "2026-10-29", "2026-11-27", set(paths))) == ["/", "/issues", "/plan"]
    assert list(menu_days.read_days(str(tmp_path / "none.log"), "2026-10-29", "2026-11-27", paths)) == ["/", "/issues", "/plan"]


def test_key_changes_with_day_and_paths():
    a = menu_days.cache_key("2026-11-27", ["/", "/issues"])
    assert a.startswith("menu-days-2026-11-27-") and len(a) == len("menu-days-2026-11-27-") + 8
    assert menu_days.cache_key("2026-11-27", ["/issues", "/"]) == a                 # 순서 무관
    assert menu_days.cache_key("2026-11-28", ["/", "/issues"]) != a                 # 날이 바뀌면
    assert menu_days.cache_key("2026-11-27", ["/", "/issues", "/zz-off"]) != a      # 세는 경로가 바뀌면


@pytest.fixture
def log(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "CONSOLE_MODE", "personal")
    monkeypatch.setattr(config, "BASE_PATH", "")
    monkeypatch.setattr(ui, "_MINE", ("/zz-off",))
    p = tmp_path / "ops.log"
    p.write_text(line("2026-11-27", "/issues") + line("2026-11-26", "/zz-off"), encoding="utf-8")
    return str(p)


def test_count_paths_are_population_and_saved(log):
    paths = menu_days.count_paths()
    assert "/issues" in paths and "/zz-off" in paths and "/search" not in paths and paths == sorted(paths)


def test_state_counting_then_ok(log, monkeypatch):
    kicked = []
    monkeypatch.setattr(cache, "_refresh_async", lambda name, fetch: kicked.append((name, fetch)))
    st = menu_days.state(log, today=TODAY)
    assert (st["state"], st["days"], st["lo"], st["hi"], st["at"]) == ("counting", {}, "2026-10-29", "2026-11-27", None)
    name, fetch = kicked[0]
    assert name == menu_days.cache_key("2026-11-27", menu_days.count_paths())
    cache.save(name, fetch())
    st = menu_days.state(log, today=TODAY)
    assert st["state"] == "ok" and st["days"]["/issues"] == 1 and st["days"]["/zz-off"] == 1
    assert len(st["at"]) == len("2026-11-28 09:32")


def test_state_failed(log, monkeypatch):
    monkeypatch.setattr(cache, "_refresh_async", lambda name, fetch: None)
    key = menu_days.cache_key("2026-11-27", menu_days.count_paths())
    monkeypatch.setitem(cache._FAILS, key, (1, "boom"))
    st = menu_days.state(log, today=TODAY)
    assert st["state"] == "failed" and st["days"] == {} and st["err"] == "boom"


def test_read_days_directory_raises_and_state_fails(tmp_path, monkeypatch):
    """없는 파일만 0 으로 삼킨다 — 그 밖의 OSError(디렉터리 경로 등)는 던지고, 그 결과 상태는 failed 다."""
    import time
    monkeypatch.setattr(config, "CONSOLE_MODE", "personal")
    monkeypatch.setattr(config, "BASE_PATH", "")
    monkeypatch.setattr(ui, "_MINE", ())
    with pytest.raises(OSError):
        menu_days.read_days(str(tmp_path), "2026-10-29", "2026-11-27", {"/"})
    deadline, st = time.time() + 5, None
    while time.time() < deadline:
        st = menu_days.state(str(tmp_path), today=TODAY)
        if st["state"] == "failed":
            break
        time.sleep(0.05)
    assert st["state"] == "failed" and st["days"] == {} and st["err"]
