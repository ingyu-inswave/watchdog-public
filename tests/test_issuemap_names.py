"""#20806 판 3 「전체 지도 이름 짓기」(`issuemap_names`) — 이름이 필요한 곳을 모아 한 번 묻고, 답을 하나씩 걸러 `map_day` 의 이름만 고친다.

진짜 SQLite 와 진짜 `map_day` 로 재고 모델 부름만 지어낸 답으로 갈아 끼운다. 이슈는 지어낸 것만 쓴다."""
import datetime
import json
import subprocess

import pytest

import batch
import claude_run
import driver
import errand
import issue_summary
import issuemap_job
import issuemap_names
import merge_queue
import pcpick
import team_fixture
import tracker

TODAY = datetime.datetime(2026, 6, 30, 5, 10, 0)
TOMORROW = TODAY + datetime.timedelta(days=1)
_REAL_SPAWN = issuemap_names._spawn        # conftest 가 갈아 끼우기 전의 것


@pytest.fixture(autouse=True)
def today(monkeypatch):
    monkeypatch.setattr(issuemap_job, "clock", lambda: TODAY)


def _issues(conn, word, count):
    return [tracker.create(conn, f"{word} 손보기 {n}", size="S") for n in range(count)]


def _body(places, *, least=2):
    """`{곳 번호: [이슈 번호]}` → `map_day.body`. 자리는 이름 짓기가 안 보므로 곳 번호에서 낸다."""
    return {"v": 1, "size": 100, "last": max(places, default=0), "least": least,
            "at": {str(i): [place, place, place] for place, ids in places.items() for i in ids},
            "mid": {str(place): [place, place] for place in places}, "lone": {}}


def _lay(conn, places, *, day="2026-06-30", least=2):
    issuemap_job.write_day(conn, day, _body(places, least=least), {str(p): f"낱말 {p}" for p in places})


def _two(conn):
    places = {1: _issues(conn, "게이트", 3), 2: _issues(conn, "달력", 2)}
    _lay(conn, places)
    return places


def _names(conn):
    return issuemap_job.read(conn)["names"]


def _envelope(result, **more):
    return json.dumps({"result": result, **more}, ensure_ascii=False)


def _answer(reply, calls=None):
    """모델 대역 — 부른 인자를 `calls` 에 적고 `reply`(사전이면 JSON 글)를 답한다."""
    text = reply if isinstance(reply, str) else json.dumps(reply, ensure_ascii=False)

    def run(argv, prompt):
        if calls is not None:
            calls.append((argv, prompt))
        return 0, _envelope(text), ""
    return run


def _never(argv, prompt):
    pytest.fail("모델을 부르면 안 된다")


# ── 답 거르기 ────────────────────────────────────────────────────────────────────────────────────────

STORED = {"1": {"w": "낱말 1"}, "2": {"w": "낱말 2", "t": "회의록", "n": 4, "on": "2026-06-01"}, "3": {"w": "낱말 3"}}


@pytest.mark.parametrize("reply", [
    {"9": "모르는 번호"},
    {"곳": "번호가 아니다"},
    {"1": 5},
    {"1": None},
    {"1": ["게이트"]},
    {"1": ""},
    {"1": "   "},
    {"1": "가" * 21},
    {"1": "게이트\n시험"},
    {"1": "회의록"},          # 다른 곳의 AI 이름
    {"1": "낱말 3"},          # 다른 곳에 서 있는 낱말 이름
    {"1": "게이\x00트"},
    {"1": "게이\t트"},
    {"1": "\x1b[31m게이트"},
    {"1": "\u202e게이트"},      # 글 방향 뒤집기
    {"1": "\u200b"},           # 빈 이름표로 보인다
    {"1": "\ud800게이트"},      # 짝 없는 대리 문자 — 저장하다 죽는다
    {"1": "<b>게이트</b>"},
    {"1": "a>b"},
], ids=["unknown", "not-a-number", "number", "null", "list", "empty", "blank", "too-long", "two-lines", "ai-name", "word-name",
        "nul", "tab", "escape", "bidi", "zero-width", "surrogate", "tag", "angle"])
def test_a_bad_answer_is_dropped(reply):
    assert issuemap_names.accept(reply, [1, 2], STORED) == ({}, 1)


def test_a_name_of_twenty_characters_is_kept_and_trimmed():
    assert issuemap_names.accept({"1": "  " + "가" * 20 + " "}, [1], STORED) == ({"1": "가" * 20}, 0)


def test_the_second_of_two_equal_answers_is_dropped():
    assert issuemap_names.accept({"1": "게이트", "3": "게이트"}, [1, 3], STORED) == ({"1": "게이트"}, 1)


def test_a_grown_place_may_keep_its_old_name():
    assert issuemap_names.accept({"2": "회의록"}, [2], STORED) == ({"2": "회의록"}, 0)


@pytest.mark.parametrize("text", ['{"1": "게이트"}', '```json\n{"1": "게이트"}\n```'])
def test_reply_is_read_with_or_without_a_fence(text):
    assert issuemap_names.parse_reply(text) == {"1": "게이트"}


@pytest.mark.parametrize("text", ["게이트", '["게이트"]', '{"1": "게이트"', ""])
def test_reply_that_is_not_an_object_is_nothing(text):
    assert issuemap_names.parse_reply(text) is None


# ── 무엇을 묻나 ──────────────────────────────────────────────────────────────────────────────────────

def test_names_are_written_with_the_size_and_day(conn):
    _two(conn)
    calls = []

    got = issuemap_names.name_places(run=_answer({"1": "시험과 게이트", "2": "달력"}, calls))

    assert got == (True, "2곳의 이름을 지었다")
    assert _names(conn)["1"] == {"w": "낱말 1", "t": "시험과 게이트", "n": 3, "on": "2026-06-30"}
    assert len(calls) == 1
    argv, prompt = calls[0]
    assert argv == issuemap_names.build_argv("sonnet", "-")
    assert prompt.index("place 1\n") < prompt.index("place 2\n") and "- 게이트 손보기 0" in prompt


def test_dropped_answers_are_counted(conn):
    _two(conn)

    got = issuemap_names.name_places(run=_answer({"1": "게이트", "2": "게이트", "7": "없는 곳"}))

    assert got == (True, "1곳의 이름을 지었다, 버린 답 2")
    assert "t" not in _names(conn)["2"]


def test_one_broken_name_does_not_lose_the_others(conn):
    _two(conn)

    got = issuemap_names.name_places(run=_answer({"1": "\ud800x", "2": "달력"}))

    assert got == (True, "1곳의 이름을 지었다, 버린 답 1")
    assert _names(conn)["2"]["t"] == "달력"


def test_a_named_place_is_asked_again_only_when_it_doubled(conn, monkeypatch):
    places = _two(conn)
    issuemap_names.name_places(run=_answer({"1": "게이트", "2": "달력"}))
    assert issuemap_names.name_places(run=_never) == (True, "지을 이름이 없다")

    monkeypatch.setattr(issuemap_job, "clock", lambda: TOMORROW)
    _lay(conn, {1: places[1] + _issues(conn, "워커", 3), 2: places[2] + _issues(conn, "알림", 1)}, day="2026-07-01")
    calls = []
    issuemap_names.name_places(run=_answer({"1": "게이트와 워커"}, calls))

    assert "place 1\n" in calls[0][1] and "place 2" not in calls[0][1]
    assert _names(conn)["1"]["t"] == "게이트와 워커" and _names(conn)["1"]["n"] == 6


def test_the_names_on_the_map_go_in_front_of_the_places(conn, monkeypatch):
    places = _two(conn)
    calls = []
    issuemap_names.name_places(run=_answer({"1": "게이트", "2": "달력"}, calls))
    assert calls[0][1].startswith("place 1\n")        # 선 이름이 없으면 그 줄도 없다

    monkeypatch.setattr(issuemap_job, "clock", lambda: TOMORROW)
    _lay(conn, {1: places[1] + _issues(conn, "워커", 3), 2: places[2], 3: _issues(conn, "알림", 2)}, day="2026-07-01")
    issuemap_names.name_places(run=_answer({"1": "게이트", "3": "알림"}, calls))

    head, rest = calls[1][1].split("\n\n", 1)
    assert head == "Names already on the map, do not use them again: 달력"        # 이번에 묻는 곳의 옛 이름과 낱말 이름은 없다
    assert rest.startswith("place 1\n") and "place 3\n" in rest
    assert _names(conn)["1"]["t"] == "게이트"
    assert "Names already on the map" in issuemap_names.SYSTEM_PROMPT


def test_a_very_long_title_is_cut(conn):
    long = tracker.create(conn, "가" * 5000, size="S")
    _lay(conn, {1: [long, *_issues(conn, "게이트", 1)]})

    assert max(map(len, issuemap_names.askable(conn, issuemap_job.read(conn))[1])) == 200


def test_one_call_asks_sixty_places_and_the_smallest_waits(conn):
    places = {n: _issues(conn, f"곳{n}", 3) for n in range(2, 62)}
    places[1] = _issues(conn, "작은", 2)
    _lay(conn, places)

    asked = issuemap_names.askable(conn, issuemap_job.read(conn))

    assert len(asked) == 60 and 1 not in asked


# ── 하루 한 번 ───────────────────────────────────────────────────────────────────────────────────────

def test_after_a_name_was_written_today_a_press_does_not_call(conn, monkeypatch, _isolate_issuemap_names):
    _two(conn)
    issuemap_names.name_places(run=_answer({"1": "게이트", "2": "게이트"}))        # 둘째 곳은 아직 이름이 필요하다

    assert issuemap_names.name_places(run=_never) == (True, "오늘은 이미 이름을 지었다")
    assert issuemap_names.run_batch() == (True, "오늘은 이미 이름을 지었다")
    assert _isolate_issuemap_names == []

    monkeypatch.setattr(issuemap_job, "clock", lambda: TOMORROW)
    assert issuemap_names.name_places(run=_answer({"2": "달력"})) == (True, "1곳의 이름을 지었다")


def test_after_a_failure_a_press_tries_again(conn, _isolate_issuemap_names):
    _two(conn)
    assert not issuemap_names.name_places(run=_fails(1, _envelope("Please run /login", is_error=True)))[0]

    assert issuemap_names.run_batch() == (True, "2곳의 이름을 짓기 시작했다")
    assert issuemap_names.name_places(run=_answer({"1": "게이트", "2": "달력"})) == (True, "2곳의 이름을 지었다")


def test_the_sixty_first_place_waits_for_the_next_day(conn, monkeypatch, _isolate_issuemap_names):
    places = {n: _issues(conn, f"곳{n}", 3) for n in range(2, 62)}
    places[1] = _issues(conn, "작은", 2)
    _lay(conn, places)
    issuemap_names.name_places(run=_answer({str(n): f"이름 {n}" for n in range(2, 62)}))

    assert issuemap_names.name_places(run=_never) == (True, "오늘은 이미 이름을 지었다")
    assert issuemap_names.run_batch() == (True, "오늘은 이미 이름을 지었다")

    monkeypatch.setattr(issuemap_job, "clock", lambda: TOMORROW)
    calls = []
    assert issuemap_names.name_places(run=_answer({"1": "작은 곳"}, calls)) == (True, "1곳의 이름을 지었다")
    assert calls[0][1].count("\nplace ") == 1


def test_the_fifteen_most_linked_titles_are_sent(conn):
    hub = tracker.create(conn, "바퀴통", size="S")
    linked = [tracker.create(conn, f"딸린 {n}", size="S", parent_id=hub) for n in range(14)]
    loose = _issues(conn, "외톨이", 5)
    _lay(conn, {1: loose + linked + [hub]})

    titles = issuemap_names.askable(conn, issuemap_job.read(conn))[1]

    assert len(titles) == 15 and titles[0] == "바퀴통"
    assert set(titles[1:]) == {f"딸린 {n}" for n in range(14)}


def test_titles_kept_from_the_model_are_never_in_the_prompt(conn):
    team_fixture.joined(conn, login="me")
    team_fixture.team_issue(conn, 301, assignee="you", title="남이 맡은 일")
    team_fixture.team_issue(conn, 302, assignee="me", title="내가 맡은 일")
    asked = tracker.create(conn, "받은 화면 요청", size="S")
    conn.execute("UPDATE issue SET src_kind='web', src_detail=? WHERE id=?", (tracker.PORTAL_MARK_HEAD + " 1", asked))
    conn.commit()
    mine = _issues(conn, "내 것", 1)
    _lay(conn, {1: [301, 302, asked, *mine]})
    calls = []

    issuemap_names.name_places(run=_answer({"1": "내 일"}, calls))

    prompt = calls[0][1]
    assert "내가 맡은 일" in prompt and "내 것 손보기 0" in prompt
    assert "남이 맡은 일" not in prompt and "받은 화면 요청" not in prompt


def test_nothing_to_send_is_no_call(conn):
    iid = tracker.create(conn, "받은 화면 요청", size="S")
    conn.execute("UPDATE issue SET src_kind='web', src_detail=? WHERE id=?", (tracker.PORTAL_MARK_HEAD + " 1", iid))
    conn.commit()
    team_fixture.joined(conn, login="me")
    _lay(conn, {1: [iid]}, least=1)

    assert issuemap_names.name_places(run=_never) == (True, "지을 이름이 없다")


# ── 겹쳐 쓰기 ────────────────────────────────────────────────────────────────────────────────────────

def _layout_meanwhile(places, reply):
    """답이 오는 사이에 다른 연결에서 자리 셈이 다음 날 행을 쓴다."""
    def run(argv, prompt):
        other = tracker.connect()
        try:
            _lay(other, places, day="2026-07-01")
        finally:
            other.close()
        return 0, _envelope(json.dumps(reply, ensure_ascii=False)), ""
    return run


def test_a_layout_written_meanwhile_and_the_names_both_survive(conn):
    places = _two(conn)
    grown = {1: places[1] + _issues(conn, "워커", 1), 2: places[2]}

    got = issuemap_names.name_places(run=_layout_meanwhile(grown, {"1": "게이트", "2": "달력"}))

    last = issuemap_job.read(conn)
    assert got == (True, "2곳의 이름을 지었다")
    assert last["day"] == "2026-07-01" and last["body"] == _body(grown)
    assert last["names"]["1"]["t"] == "게이트" and last["names"]["1"]["n"] == 4


def test_a_place_gone_meanwhile_is_skipped(conn):
    places = _two(conn)

    got = issuemap_names.name_places(run=_layout_meanwhile({1: places[1]}, {"1": "게이트", "2": "달력"}))

    assert got == (True, "1곳의 이름을 지었다")
    assert list(_names(conn)) == ["1"]


# ── 못 짓는 날 ───────────────────────────────────────────────────────────────────────────────────────

def _fails(rc, out="", err=""):
    return lambda argv, prompt: (rc, out, err)


def _times_out(argv, prompt):
    raise subprocess.TimeoutExpired(argv, 180)


@pytest.mark.parametrize("run, line", [
    (_fails(1, _envelope("Failed to authenticate. Please run /login", is_error=True)),
     "이름을 못 지었다 — claude 종료코드 1 — Failed to authenticate. Please run /login"),
    (_fails(1, _envelope("You've hit your session limit", is_error=True)), "이름을 못 지었다 — claude 종료코드 1 — You've hit your session limit"),
    (_times_out, "이름을 못 지었다 — 180초 상한을 넘겨 끊었다"),
    (_answer("게이트라고 부르면 된다"), "이름을 못 지었다 — 답을 못 읽었다"),
    (_answer(""), "이름을 못 지었다 — result 가 비었다"),
    (_answer({}), "이름을 하나도 못 지었다 — 답이 비었다"),
    (_answer({"1": ""}), "이름을 하나도 못 지었다, 버린 답 1"),
], ids=["login", "limit", "timeout", "broken-json", "empty", "no-names", "all-dropped"])
def test_a_failed_day_says_why_and_keeps_word_names(conn, run, line):
    _two(conn)
    before = _names(conn)

    assert issuemap_names.name_places(run=run) == (False, line)
    assert _names(conn) == before


def test_a_console_without_claude_is_not_a_failure(conn):
    _two(conn)

    assert issuemap_names.name_places(run=_fails(127, "", "claude: command not found")) == (True, "AI 계정이 없어 낱말 이름을 쓴다")


@pytest.mark.parametrize("refusal", [driver.Refused, driver.DriverError])
def test_a_refusing_driver_is_said_in_the_line(conn, monkeypatch, refusal):
    """설정이 API 길을 가리키는데 못 가는 것은 「계정 없음」이 아니다 — 사람이 설정을 고칠 수 있게 까닭을 남긴다."""
    _two(conn)

    def refuse(model, effort, conn=None):
        raise refusal("구동기 「API」 가 없다 — 그것을 넣는 플러그인이 켜져 있지 않다\n둘째 줄")
    monkeypatch.setattr(driver, "short_route", refuse)

    assert issuemap_names.name_places(run=_never) == (
        True, "낱말 이름을 쓴다 — 구동기 「API」 가 없다 — 그것을 넣는 플러그인이 켜져 있지 않다")


def test_another_driver_gets_the_same_prompt(conn, monkeypatch):
    _two(conn)
    calls = []
    monkeypatch.setattr(driver, "short_route", lambda model, effort, conn=None: ("apirun", "small", "-"))

    def short(name, system, text, **kw):
        calls.append((name, system, kw["what"], kw["model"]))
        return {"state": "done", "body": '{"1": "게이트"}', "error": "", "stop": "", "cost_usd": None, "duration_ms": 1}
    monkeypatch.setattr(issue_summary, "short_call", short)

    assert issuemap_names.name_places(run=_never) == (True, "1곳의 이름을 지었다")
    assert calls == [("apirun", issuemap_names.SYSTEM_PROMPT, "names", "small")]


def test_the_issue_summary_model_is_used(conn):
    _two(conn)
    tracker.setting_set(conn, "brief.model", "opus")
    tracker.setting_set(conn, "brief.effort", "high")
    calls = []

    issuemap_names.name_places(run=_answer({"1": "게이트"}, calls))

    assert calls[0][0] == issuemap_names.build_argv("opus", "high")


# ── 다른 PC 에서 ─────────────────────────────────────────────────────────────────────────────────────

def _say_args(**more):
    return {"what": "names", "model": "sonnet", "effort": "-", "prompt": "place 1\n- 가", "limit": 180, **more}


def test_the_errand_takes_names_and_builds_this_modules_argv(monkeypatch):
    ran = []
    monkeypatch.setattr(issue_summary, "_run", lambda argv, text, limit: ran.append((argv, text, limit)) or (0, "답", ""))

    state, got = errand._say(errand.TABLE["say"].check(_say_args()))

    assert (state, got["out"]) == ("done", "답")
    assert ran == [(issuemap_names.build_argv("sonnet", "-"), "place 1\n- 가", 180)]


def test_a_console_without_sessions_asks_a_worker(conn, monkeypatch):
    _two(conn)
    asked = []
    monkeypatch.setattr(pcpick, "short_pcs", lambda conn, key=None: (["w1"], ""))

    def say(pcs, what, model, effort, text, limit, why=""):
        asked.append((pcs, what))
        return 0, _envelope('{"1": "게이트"}'), ""
    monkeypatch.setattr(errand, "say", say)

    assert issuemap_names.name_places() == (True, "1곳의 이름을 지었다")
    assert asked == [(["w1"], "names")]


def test_a_worker_with_older_code_is_named_in_the_line(conn, monkeypatch):
    _two(conn)
    monkeypatch.setattr(pcpick, "short_pcs", lambda conn, key=None: (["w1"], ""))
    with pytest.raises(errand.Refused) as old:
        errand._only(what=errand._like("summary|triage"))({"what": "names"})        # `names` 를 모르던 때의 판정
    monkeypatch.setattr(errand, "say", lambda *a, **kw: (255, _envelope(f"w1: {old.value}"), ""))

    ok, line = issuemap_names.name_places()

    assert (ok, line) == (False, "이름을 못 지었다 — 작업자 PC 의 코드가 낡아 이름 짓기를 모른다")


# ── 배치와 자식 ──────────────────────────────────────────────────────────────────────────────────────

def test_the_batch_starts_no_child_when_there_is_nothing_to_name(conn, _isolate_issuemap_names):
    assert issuemap_names.run_batch() == (True, "지을 이름이 없다")        # 자리 행이 아직 없다
    _two(conn)
    issuemap_names.name_places(run=_answer({"1": "게이트", "2": "달력"}))

    assert issuemap_names.run_batch() == (True, "지을 이름이 없다")
    assert _isolate_issuemap_names == []


def test_the_batch_starts_one_child_and_says_how_many(conn, _isolate_issuemap_names):
    _two(conn)

    assert batch.RUNNERS["map_names"]() == (True, "2곳의 이름을 짓기 시작했다")
    assert len(_isolate_issuemap_names) == 1


@pytest.mark.parametrize("spawn, line", [
    (lambda: (False, "이미 도는 중이다"), "이미 도는 중이다"),
    (lambda: (_ for _ in ()).throw(OSError("자원이 없다")), "작업 유닛을 못 띄웠다: 자원이 없다"),
], ids=["refused", "raised"])
def test_a_child_that_cannot_start_fails_the_run(conn, monkeypatch, spawn, line):
    _two(conn)
    monkeypatch.setattr(issuemap_names, "_spawn", spawn)

    assert issuemap_names.run_batch() == (False, line)


def test_the_catalog_runs_it_every_day_after_the_layout():
    job = batch.CATALOG["map-names"]
    assert (job["name"], job["where"], job["run"], job["seed"]) == ("전체 지도 이름 짓기", "console", "map_names", [("*", "05:10")])


def test_the_child_leaves_its_line_in_the_batch_history(conn):
    batch.ensure_catalog_jobs(conn)
    _two(conn)

    issuemap_names.run_child(run=_answer({"1": "게이트", "2": "달력"}))

    job = tracker.batch_job_by_key(conn, "map-names")
    row = conn.execute("SELECT ok, detail FROM batch_run WHERE job_id=? ORDER BY id DESC", (job["id"],)).fetchone()
    assert (row["ok"], row["detail"]) == (1, "2곳의 이름을 지었다")


def test_a_child_that_dies_still_leaves_a_line(conn, monkeypatch):
    _two(conn)
    noted = []
    monkeypatch.setattr(batch, "note_child_run", lambda *a: noted.append(a))

    def die(argv, prompt):
        raise RuntimeError("터졌다")
    issuemap_names.run_child(run=die)

    assert noted == [("map-names", False, "이름을 못 지었다 — 처리 중 죽었다: RuntimeError: 터졌다")]


def test_the_child_is_a_niced_unit_with_a_time_limit(monkeypatch):
    ran = []

    def fake(argv, **kw):
        ran.append(argv)
        return subprocess.CompletedProcess(argv, 0, "inactive", "")
    monkeypatch.setattr(claude_run, "systemd_user_ok", lambda: True)
    monkeypatch.setattr(subprocess, "run", fake)

    ok, _detail = _REAL_SPAWN()

    unit = ran[-1]
    assert ok and unit[:2] == ["systemd-run", "--user"]
    assert "--property=Nice=10" in unit and any(a.startswith("--property=RuntimeMaxSec=") for a in unit)
    assert unit[-2:] == [issuemap_names.__file__, "--child"]


def test_without_systemd_the_child_is_detached_once(monkeypatch):
    started = []
    monkeypatch.setattr(claude_run, "systemd_user_ok", lambda: False)
    monkeypatch.setattr(merge_queue, "_spawn_detached", lambda cwd, argv, **kw: started.append(argv) or True)

    assert _REAL_SPAWN()[0] and started[0][-1] == "--child"

    held = issuemap_names._try_lock()
    try:
        ok, detail = _REAL_SPAWN()
    finally:
        held.close()
    assert not ok and "이미 도는 중" in detail and len(started) == 1
