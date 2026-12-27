"""사본 PC 의 설정 칸, 화면 한 줄, 10분 tick, 점검(이슈 #20676). 보내는 모듈은 대역이다."""
import datetime
import os
import sys
import types

import pytest

import batch
import copystate
import defaults
import pc_view
import pcs
import selfcheck
import settings_page
import tracker

NOW = 1_800_000_000.0
MIN, HOUR = 60.0, 3600.0
_PC = {"name": "lg", "ssh": "u@lg", "slots": 1, "jobs": "run", "session_slots": 0, "on_mode": "always", "rank": 2,
       "only_on_power": 0, "only_on_net": "", "wd_dir": ""}


@pytest.fixture(autouse=True)
def _home(tmp_path, monkeypatch):
    monkeypatch.setenv("WATCHDOG_HOME", str(tmp_path))


@pytest.fixture
def conn():
    c = tracker.connect()
    pcs.add(c, _PC, NOW)
    pcs.add(c, {**_PC, "name": "tower", "ssh": "local", "rank": 1}, NOW)
    yield c
    c.close()


@pytest.fixture
def sender(monkeypatch):
    """다음 판이 만드는 `consolecopy` 대역. `answer` 를 갈면 띄우기 결과가 바뀐다."""
    fake = types.ModuleType("consolecopy")
    fake.answer, fake.calls = (True, "사본 회차를 띄웠다"), []

    def run_batch():
        fake.calls.append(1)
        return fake.answer
    fake.run_batch = run_batch
    monkeypatch.setitem(sys.modules, "consolecopy", fake)
    return fake


# ── 설정 칸 ──────────────────────────────────────────────────────────────────

def test_options_are_registered_remote_pcs(conn):
    s = defaults.spec("copy.pc")
    assert (s.label, s.default, s.group) == ("사본을 둘 PC", "", "pccopy")
    assert defaults.options_of(s, conn) == (("", "없음"), ("lg", "lg"))
    assert defaults.session_options(conn)["copy.pc"] == (("", "없음"), ("lg", "lg"))
    for word in ("이슈 DB", "첨부", "리포트", "대화 기록", "브랜치", "커밋 안 한 변경", "10분", "디스크"):
        assert word in s.help


def test_unregistered_name_is_kept_and_labelled(conn):
    s = defaults.spec("copy.pc")
    defaults.put(conn, "copy.pc", "gone")
    assert defaults.get(conn, "copy.pc") == "gone"
    opts = defaults.with_value(s, defaults.options_of(s, conn), "gone")
    assert opts[-1] == ("gone", "등록 안 된 PC: gone")
    assert not defaults.accepts("copy.pc", "Bad Name")
    assert defaults.accepts("copy.pc", "")


def _row(conn, monkeypatch):
    monkeypatch.setattr(settings_page.time, "time", lambda: NOW)
    return settings_page.row_html(conn, "copy.pc")


def test_settings_row_off_has_no_status_line(conn, monkeypatch):
    h = _row(conn, monkeypatch)
    assert "<option value=\"\" selected>없음</option>" in h and "data-copy" not in h and "data-mp-" not in h


def test_settings_row_status_line(conn, monkeypatch):
    defaults.put(conn, "copy.pc", "lg")
    assert "아직 다 보낸 사본이 없다" in _row(conn, monkeypatch)
    copystate.begin("lg", NOW - MIN)
    h = _row(conn, monkeypatch)
    assert "처음 사본을 보내는 중" in h and "set-err" not in h
    copystate.finish(NOW - 30, True)
    h = _row(conn, monkeypatch)
    assert "마지막 사본" in h and "보내는 중" not in h and "set-err" not in h
    copystate.begin("lg", NOW - 20)
    assert "보내는 중" in _row(conn, monkeypatch)
    copystate.step("DB", False, NOW - 10, err="<공간 부족>")
    copystate.finish(NOW - 5, False)
    h = _row(conn, monkeypatch)
    assert "set-err" in h and "실패 — DB: &lt;공간 부족&gt;" in h and "마지막 사본" in h


def test_settings_row_late(conn, monkeypatch):
    defaults.put(conn, "copy.pc", "lg")
    copystate.begin("lg", NOW - 2 * HOUR)
    copystate.finish(NOW - HOUR, True)
    h = _row(conn, monkeypatch)
    assert "늦음" in h and "set-err" in h


def test_settings_row_unregistered(conn, monkeypatch):
    defaults.put(conn, "copy.pc", "gone")
    h = _row(conn, monkeypatch)
    assert ">등록 안 된 PC: gone</option>" in h and "사본을 보내지 않는다" in h and "set-err" in h


def test_pc_page_line(conn):
    board = pcs.board(pcs.rows(conn), {}, NOW)

    def page():
        return pc_view.render_page(board, bad=None, warn="", now=NOW, token="T")
    assert '<div class="meta" data-copy>' not in page() and 'class="band dg" data-copy' not in page()      # 「명령 복사」의 `data-copy="…"` 와 다른 것이다
    defaults.put(conn, "copy.pc", "lg")
    copystate.begin("lg", NOW - MIN)
    h = page()
    assert "처음 사본을 보내는 중" in h and h.index("data-copy") < h.index('class="pgrid"')
    copystate.finish(NOW, False, "닿지 않는다")
    assert 'class="band dg" data-copy' in page() and "실패 — 닿지 않는다" in page()


# ── 배치 화면 타일 ───────────────────────────────────────────────────────────

def _tile(conn):
    """「사본 보내기」 타일을 (접힌 꼬리, 펼친 칸)으로 — 화면이 짓는 것 그대로다."""
    _job(conn)
    h = batch.render_page("T", now=datetime.datetime.fromtimestamp(NOW).isoformat(timespec="seconds"))
    job = tracker.batch_job_by_key(conn, "console-copy")
    art = h[h.index(f'data-key="job-{job["id"]}"'):]
    art = art[:art.index("</article>")]
    return art[art.index('class="bt-tail"'):art.index("</summary>")], art[art.index('class="bt-x'):]


def _hm(ts):
    return datetime.datetime.fromtimestamp(ts).strftime("%m-%d %H:%M")


def test_batch_tile_says_last_copy_without_a_run_row(conn):
    defaults.put(conn, "copy.pc", "lg")
    copystate.begin("lg", NOW - 3 * MIN)
    copystate.finish(NOW - 2 * MIN, True)
    tail, x = _tile(conn)
    said = f"마지막 사본 {_hm(NOW - 2 * MIN)}"
    assert said in tail and said in x and "<dt>사본</dt><dd>사본 PC <b>lg</b>" in x
    assert "실행 기록 없음" not in tail and "아직 실행 기록이 없다" not in x and batch.COPY_RUNS_NOTE in x
    assert "bt-warn" not in tail + x and _runs(conn, _job(conn)) == []


def test_batch_tile_late_and_failed_do_not_look_healthy(conn):
    defaults.put(conn, "copy.pc", "lg")
    copystate.begin("lg", NOW - 2 * HOUR)
    copystate.finish(NOW - HOUR, True)
    tail, x = _tile(conn)
    assert 'class="bt-warn">마지막 사본' in tail and "늦음" in tail and 'class="bt-warn">사본 PC' in x and "늦음" in x
    copystate.begin("lg", NOW - MIN)
    copystate.finish(NOW, False, "<공간 부족>")
    tail, x = _tile(conn)
    assert "실패" in tail and "공간 부족" not in tail and "실패 — &lt;공간 부족&gt;" in x
    # 진 줄이 `batch_run` 에 남아 타일이 「지금도 실패」가 돼도 꼬리는 마지막 사본을 말한다
    job = _job(conn)
    tracker.batch_mark_run(conn, job["id"], None, "", False, "[10분 차례] 공간 부족", consume=False)
    tail, x = _tile(conn)
    assert "지금도 실패" in tail and f"마지막 사본 {_hm(NOW - HOUR)}" in tail and "공간 부족" in x


def test_batch_tile_broken_state_says_unknown(conn):
    defaults.put(conn, "copy.pc", "lg")
    os.makedirs(os.path.dirname(copystate.path()), exist_ok=True)
    with open(copystate.path(), "w", encoding="utf-8") as f:
        f.write("{깨짐")
    tail, x = _tile(conn)
    assert "보낸 사본이 있는지 모른다" in tail and "아직 다 보낸 사본이 없다" not in tail + x and "bt-warn" in tail


def test_batch_tile_never_finished_and_off(conn):
    tail, x = _tile(conn)
    assert "보낼 PC 없음(설정 「없음」)" in tail and "보내지 않는다" in x and "bt-warn" not in tail + x
    defaults.put(conn, "copy.pc", "lg")
    tail, x = _tile(conn)
    assert "아직 다 보낸 사본이 없다" in tail and "아직 다 보낸 사본이 없다" in x
    defaults.put(conn, "copy.pc", "gone")
    tail, x = _tile(conn)
    assert "등록 안 된 PC: gone" in tail and "등록 안 된 PC: gone" in x and "bt-warn" in tail
    # 다른 잡의 타일은 그대로다
    assert "마지막 사본" not in batch.render_page("T").split('data-key="job-%d"' % _job(conn)["id"])[0]


def test_setting_note_under_select_has_a_gap_on_wide_rows():
    """나란한 줄(720px 이상)은 select 여백이 0 이라, 밑의 한 줄에 4px 를 준다 — 착지 테두리(2px+2px)에 안 가린다."""
    with open(os.path.join(os.path.dirname(batch.__file__), "web", "settings.css"), encoding="utf-8") as f:
        css = f.read()
    wide = css[css.index("@media (min-width:720px){\n  .set-row{display:grid"):]
    assert ".set-row select+.meta{margin-top:4px}" in wide[:wide.index("\n}\n")]


# ── tick ─────────────────────────────────────────────────────────────────────

def _job(conn):
    batch.ensure_catalog_jobs(conn)
    return tracker.batch_job_by_key(conn, "console-copy")


def _runs(conn, job):
    return [(r["ok"], r["detail"]) for r in tracker.batch_runs(conn, job_id=job["id"])][::-1]


def test_catalog_entry(conn):
    job = _job(conn)
    assert job["name"] == "사본 보내기(10분마다)" and job["enabled"]
    assert batch.CATALOG["console-copy"]["run"] == "console_copy"
    assert "console_copy" in batch.RUNNERS


def test_tick_off_does_nothing(conn, sender):
    job = _job(conn)
    assert batch.console_copy_tick(NOW) == (0, "")
    assert not sender.calls and _runs(conn, job) == []
    ok, line = batch.RUNNERS["console_copy"]()
    assert ok and "설정 「사본을 둘 PC」" in line and not sender.calls


def test_tick_job_off_does_nothing(conn, sender):
    job = _job(conn)
    defaults.put(conn, "copy.pc", "lg")
    tracker.batch_set_enabled(conn, job["id"], False)
    assert batch.console_copy_tick(NOW) == (0, "") and not sender.calls


def test_tick_launches_and_records_only_changes(conn, sender):
    job = _job(conn)
    defaults.put(conn, "copy.pc", "lg")
    assert batch.console_copy_tick(NOW) == (0, "")
    assert len(sender.calls) == 1 and _runs(conn, job) == []
    sender.answer = (False, "유닛을 못 띄웠다")
    assert batch.console_copy_tick(NOW + 10 * MIN)[0] == 1
    assert batch.console_copy_tick(NOW + 20 * MIN) == (0, "")
    assert _runs(conn, job) == [(0, "[10분 차례] 유닛을 못 띄웠다")]
    # 못 띄운 까닭은 상태에도 남아 점검이 말한다
    assert copystate.status("lg", NOW + 20 * MIN)["error"] == "유닛을 못 띄웠다"
    sender.answer = (True, "띄웠다")
    assert batch.console_copy_tick(NOW + 30 * MIN) == (0, "")    # 띄우기만으로는 나은 것이 아니다
    copystate.begin("lg", NOW + 31 * MIN)
    copystate.finish(NOW + 35 * MIN, True)
    assert batch.console_copy_tick(NOW + 40 * MIN)[0] == 1
    assert _runs(conn, job)[-1][0] == 1 and "나았다" in _runs(conn, job)[-1][1]


def test_tick_records_a_failed_run_once(conn, sender):
    job = _job(conn)
    defaults.put(conn, "copy.pc", "lg")
    copystate.begin("lg", NOW)
    copystate.step("저장소", False, NOW, err="거절")
    copystate.finish(NOW + 1, False)
    batch.console_copy_tick(NOW + 10 * MIN)
    batch.console_copy_tick(NOW + 20 * MIN)
    assert _runs(conn, job) == [(0, "[10분 차례] 저장소: 거절")]


def test_tick_unregistered_fails_with_reason(conn, sender):
    job = _job(conn)
    defaults.put(conn, "copy.pc", "gone")
    batch.console_copy_tick(NOW)
    assert not sender.calls
    assert _runs(conn, job)[0][0] == 0 and "등록 안 된 PC: gone" in _runs(conn, job)[0][1]


def test_launch_failure_leaves_a_running_copy_alone(conn, sender):
    _job(conn)
    defaults.put(conn, "copy.pc", "lg")
    copystate.begin("lg", NOW)
    copystate.step("DB", True, NOW)
    sender.answer = (False, "시한")
    batch.console_copy_tick(NOW + 10 * MIN)
    s = copystate.status("lg", NOW + 10 * MIN)
    assert s["running"] and s["started"] == NOW and [x["name"] for x in s["steps"]] == ["DB"]


def test_missing_sender_is_a_launch_failure(conn, monkeypatch):
    monkeypatch.setitem(sys.modules, "consolecopy", None)        # import 가 ImportError 를 낸다
    defaults.put(conn, "copy.pc", "lg")
    ok, line = batch.RUNNERS["console_copy"]()
    assert not ok and line.startswith("사본 회차를 못 띄웠다")


# ── 점검 ─────────────────────────────────────────────────────────────────────

def _check(now):
    got = [c for c in selfcheck.gather(now) if c["name"] == "console_copy"]
    return got[0] if got else None


def test_check_absent_when_off(conn):
    assert _check(NOW) is None


def test_check_states(conn):
    defaults.put(conn, "copy.pc", "lg")
    r = _check(NOW)
    assert r["ok"] and "첫 사본" in r["detail"] and r["path"] == "/infra/pc"
    copystate.begin("lg", NOW)
    copystate.finish(NOW + 5 * MIN, True)
    r = _check(NOW + 10 * MIN)
    assert r["ok"] and r["severity"] == "high" and "5분 전" in r["detail"]
    copystate.begin("lg", NOW + 15 * MIN)
    copystate.step("DB", False, NOW + 16 * MIN, err="공간 부족")
    copystate.finish(NOW + 17 * MIN, False)
    assert _check(NOW + 20 * MIN)["ok"]                          # 40분 안이면 아직 초록
    r = _check(NOW + HOUR)
    assert not r["ok"] and "DB: 공간 부족" in r["detail"] and "lg" in r["detail"]
    assert r["detail"].index("진 걸음: DB") < r["detail"].index("DB: 공간 부족")      # 폰은 앞쪽만 보인다
    assert r["say"]["fail"] == "lg 의 사본이 늦다"                 # 알림 제목이 점검 이름(`console_copy`)으로 뜨지 않는다


def test_check_broken_state_is_red(conn):
    defaults.put(conn, "copy.pc", "lg")
    copystate.begin("lg", NOW)
    with open(copystate.path(), "w", encoding="utf-8") as f:
        f.write("{")
    r = _check(NOW)
    assert not r["ok"] and "상태 파일" in r["detail"]


def test_check_alert_links_to_pc_page(conn, monkeypatch, tmp_path):
    monkeypatch.setattr(selfcheck.config, "SELFCHECK_STATE_PATH", str(tmp_path / "s.json"))
    monkeypatch.setattr(selfcheck.config, "SELFCHECK_SNAPSHOT_PATH", str(tmp_path / "c.json"))
    res = selfcheck._result("console_copy", False, "high", "x")
    res["path"] = "/infra/pc"
    cur, sent = [res], []
    monkeypatch.setattr(selfcheck, "gather", lambda now: cur)
    monkeypatch.setattr(selfcheck, "_publish", lambda ev, r, url=None: r["name"] == "console_copy" and sent.append((ev, url)))
    selfcheck.run(int(NOW))
    cur[0] = {**res, "ok": True}
    selfcheck.run(int(NOW) + 300)
    assert [ev for ev, _u in sent] == ["to_fail", "to_ok"]
    assert {u for _e, u in sent} == {selfcheck.config.OPS_SVC_BASE + "/infra/pc"}
