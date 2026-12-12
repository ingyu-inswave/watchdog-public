"""머지 큐 「지금 push」(이슈 #240 B) — 판정·발사·화면·배선.

그물의 축: ① `push_window` 경계(07:59/08:00/18:59/19:00/토/공휴일/판정 실패)
② 근무 창 상수가 `push-time-gate.py` 와 같다(복제가 아니라 읽기) ③ `run_one
(prefix=, mark=)` 가 프리픽스를 첫 줄로 싣고 스케줄을 사칭하지 않으며 이력
접두가 자동 정리의 파서에 읽힌다 ④ `handle_push` 확인 페이지 2종과 "강행
없는 창 밖 confirm 은 발사 0회" ⑤ 카드가 대기 0건·진행 중엔 버튼을 안
그린다 ⑥ 라우트 배선.
"""
import datetime as dt
import html as _html
import os
import pathlib
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import pytest

import batch
import config
import console
import dispatch
import merge_queue
import notify
import tracker
from helpers import LiveConsole, _require, claude_home_here, in_work_checkout, mark_catalog_registered

WD = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _t(y, m, d, hh, mm):
    return dt.datetime(y, m, d, hh, mm)


# 2026-09-02 는 수요일, 09-05 는 토요일.
WED = (2026, 9, 2)
SAT = (2026, 9, 5)


# ── ① push_window 경계 ──────────────────────────────────────────────────

@pytest.mark.parametrize("hh,mm,ok", [
    (7, 59, False), (8, 0, True), (18, 59, True), (19, 0, False),
])
def test_push_window_weekday_hour_boundaries(hh, mm, ok):
    got_ok, reason = merge_queue.push_window(_t(*WED, hh, mm))
    assert got_ok is ok
    if ok:
        assert reason == ""
    else:
        assert reason == "근무외 19:00~08:00"


def test_push_window_out_of_hours_does_not_ask_the_holiday_guard(monkeypatch):
    """창 밖은 subprocess 없이 답한다 — 사유는 하나면 된다."""
    monkeypatch.setattr(merge_queue, "_holiday_rc",
                        lambda: pytest.fail("창 밖인데 휴일 가드를 불렀다"))
    assert merge_queue.push_window(_t(*WED, 7, 59)) == (False, "근무외 19:00~08:00")
    assert merge_queue.push_window(_t(*SAT, 10, 0)) == (False, "주말")


def test_push_window_saturday_is_weekend():
    assert merge_queue.push_window(_t(*SAT, 10, 0)) == (False, "주말")


def test_push_window_holiday_by_guard_rc(monkeypatch):
    monkeypatch.setattr(merge_queue, "_holiday_rc", lambda: 1)
    assert merge_queue.push_window(_t(*WED, 10, 0)) == (False, "공휴일")


def test_push_window_guard_failure_is_weekday_with_reason(monkeypatch):
    def _boom():
        raise OSError("no python")
    monkeypatch.setattr(merge_queue, "_holiday_rc", _boom)
    ok, reason = merge_queue.push_window(_t(*WED, 10, 0))
    assert ok is True and "휴일 판정 실패" in reason


def test_push_window_accepts_iso_string(monkeypatch):
    monkeypatch.setattr(merge_queue, "_holiday_rc", lambda: 0)
    assert merge_queue.push_window("2026-09-02T10:30:00") == (True, "")


# ── ② 상수 정합 ─────────────────────────────────────────────────────────

def test_work_hours_match_push_time_gate():
    """숫자를 복제하지 않는다 — 훅 파일의 상수를 읽은 값과 같아야 한다. 훅 파일은 claude-home
    에만 있다 — 없는 트리(공개 레포)에서는 잴 것이 없다(폴백은 아래 테스트가 잰다). 작업 체크아웃에서
    없으면 빨강이다 — 이 파일은 글로벌 trip-wire 라(휴일 push 그물의 상수 SOT) 사라지면 창이 폴백으로
    조용히 굳는다. 있나 없나는 `merge_queue` 가 상수를 읽는 바로 그 자리(`PUSH_TIME_GATE`, `config.CLAUDE_HOME_PATH`
    아래)에서 잰다 — 표지가 다른 자리(1단계의 워크트리)를 보면 본문과 판정이 갈린다(`needs_claude_home` 규칙, 리뷰 Minor 2)."""
    gate = pathlib.Path(merge_queue.PUSH_TIME_GATE)
    # 실패는 이 머신에 claude-home 이 있을 때만이다 — 등록 PC 의 스냅숏 체크아웃은 작업 체크아웃이지만 claude-home 이
    # 없어 건너뛴다(`claude_home_here`, 이슈 #20228 판 4 lg 실측).
    outside = "이 머신에 claude-home 이 없다" if in_work_checkout() else "작업 체크아웃 밖 사본"
    src = _require(gate.parent, (gate.name,), "claude-home", strict=claude_home_here(),
                   outside=outside).read_text(encoding="utf-8")
    start = int(re.search(r"^WORK_START_HOUR\s*=\s*(\d+)", src, re.M).group(1))
    end = int(re.search(r"^WORK_END_HOUR\s*=\s*(\d+)", src, re.M).group(1))
    assert (merge_queue.WORK_START_HOUR, merge_queue.WORK_END_HOUR) == (start, end)
    assert (start, end) == (8, 19), "훅의 창이 바뀌었다 — 폴백 8·19 도 같이 봐라"


def test_work_hours_fallback_when_gate_file_is_missing(tmp_path, monkeypatch):
    monkeypatch.setattr(merge_queue, "PUSH_TIME_GATE", str(tmp_path / "nope.py"))
    assert merge_queue._work_hours() == (8, 19)


def test_work_hours_reads_without_importing_the_hook(monkeypatch):
    """훅은 import 시점에 TZ 를 바꾼다 — 읽기가 그 부작용을 안 낸다."""
    before = os.environ.get("TZ")
    merge_queue._work_hours()
    assert os.environ.get("TZ") == before


# ── ③ run_one(prefix=, mark=) ───────────────────────────────────────────
#
# 배치 push 잡을 당기는 그물(프리픽스 첫 줄·이력 접두·확인 페이지 발사)은 판 D(#998)에서
# `plugins/edgesquare/tests/test_esq_merge_push.py` 로 옮겼다 — push 잡(`edge-push`)과
# 그 저장소 행이 edgesquare 의 것이다. 여기는 잡이 무엇이든 같은 성질만 남는다.

def _job_row(conn, *scheds):
    """배치 잡 한 행 — 발사 이력과 세션 판정만 재는 자리는 어느 잡이어도 된다(핵심 잡)."""
    jid = tracker.batch_job_create(conn, "cut-gate-effect", "cut-gate-effect",
                                   "절단 보류 게이트 효과 측정")
    for dow, at in scheds:
        tracker.batch_sched_add(conn, jid, dow, at)
    mark_catalog_registered(conn)
    return jid


def _out_window(monkeypatch, reason="주말"):
    monkeypatch.setattr(merge_queue, "push_window",
                        lambda now=None: (False, reason))


def test_merge_queue_history_mark_is_readable_by_the_sweeper():
    """`[수동·머지큐] 세션 x 발사` 를 자동 정리의 파서가 읽어야 그 세션이
    화이트리스트에 든다 — 못 읽으면 영영 안 닫힌다(조용한 실패)."""
    line = merge_queue.PUSH_HISTORY_MARK + tracker.LAUNCH_DETAIL_FMT.format(
        bg="deadbeef")
    assert tracker.launch_bg_id(line) == "deadbeef"
    assert tracker.launch_bg_id("[수동] 세션 cafebabe 발사") == "cafebabe"
    assert tracker.launch_bg_id("세션 01234567 발사") == "01234567"
    assert tracker.launch_bg_id("발사 실패 rc=1: 세션 01234567 발사 x") == ""
    conn = tracker.connect()
    jid = _job_row(conn, ("0,1,2,3,4", "09:00"))
    tracker.batch_mark_run(conn, jid, None, "", True, line, consume=False)
    assert "deadbeef" in tracker.owned_bg_ids(conn)
    conn.close()


def test_catalog_job_id_answers_by_key():
    assert batch.catalog_job_id("cut-gate-effect") is None
    conn = tracker.connect()
    jid = _job_row(conn, ("0,1,2,3,4", "09:00"))
    conn.close()
    assert batch.catalog_job_id("cut-gate-effect") == jid
    assert batch.catalog_job_id("") is None


# ── push_pending ────────────────────────────────────────────────────────

def test_push_pending_counts_after_fetch(monkeypatch):
    seen = []

    def _git(path, *args, **kw):
        seen.append(args)
        if args[0] == "fetch":
            return 0, ""
        return 0, "3\n"
    monkeypatch.setattr(merge_queue, "_git", _git)
    assert merge_queue.push_pending("edge") == (3, "")
    assert seen[0][:2] == ("fetch", "-q")
    assert seen[1] == ("rev-list", "--count", "origin/develop..develop")


def test_push_pending_fetch_failure_is_fail_open(monkeypatch):
    monkeypatch.setattr(merge_queue, "_git",
                        lambda *a, **k: (128, "fatal: could not read"))
    n, err = merge_queue.push_pending("edge")
    assert n is None and "fetch 실패" in err


def test_push_pending_unknown_repo(monkeypatch):
    n, err = merge_queue.push_pending("nope")
    assert n is None and "모르는 저장소" in err


# ── ④ handle_push — 배치 push 잡을 당기는 갈래는 플러그인 tests(위 ③ 머리말) ──

# ── ⑤ 카드 ──────────────────────────────────────────────────────────────

def _render(monkeypatch, pending, err="", window=(True, ""), running=""):
    monkeypatch.setattr(merge_queue, "push_pending",
                        lambda repo="edge": (pending, err))
    monkeypatch.setattr(merge_queue, "push_window", lambda now=None: window)
    monkeypatch.setattr(merge_queue, "running_push_session",
                        lambda jid, agents=None: running)
    return merge_queue.render_page("tok")


def _has_push_button(body, repo):
    """그 저장소 카드에 push 버튼이 섰나. 앵커는 폼 안의 hidden `repo` 다 —
    제목 글자로 재면 도움말·확인 페이지가 같이 잡힌다(공통 함정 4)."""
    return f'<input type="hidden" name="repo" value="{repo}">' in body


def _text(body):
    """태그를 걷고 엔티티를 푼 본문 — git 출력의 `->` 는 화면에서 `-&gt;` 라
    글자 그대로 재려면 한 번 풀어야 한다."""
    return _html.unescape(re.sub(r"<[^>]+>", " ", body))


def _card_of(body, repo):
    """저장소 하나의 push 행 HTML — 상태 카드의 `data-repo` 행 처음부터 그 행 끝까지(이슈 #1139 마크 3 — 카드 셋이
    한 카드의 행 셋이 됐다). 알약이 **어느 행 것인지**는 통짜 body 로는 못 가른다. 행 안엔 div 가 없다."""
    i = body.index(f'<div class="mq-srow" data-repo="{repo}">')
    return body[i:body.index('</div>', i)]


def test_card_has_no_button_when_nothing_is_pending(monkeypatch):
    body = _render(monkeypatch, 0)
    assert 'action="/merge/push"' not in body
    assert "밀 커밋이 없다" in body and "대기 커밋 0건" in body


def test_card_shows_button_when_commits_wait(monkeypatch):
    body = _render(monkeypatch, 3)
    assert 'action="/merge/push"' in body and "대기 커밋 3건" in body
    assert "근무 창 안" in body


def test_card_keeps_button_when_count_is_unknown(monkeypatch):
    body = _render(monkeypatch, None, err="fetch 실패: offline")
    assert 'action="/merge/push"' in body
    assert "확인 못 함" in body and "offline" in body


def test_card_window_pill_warns_out_of_window(monkeypatch):
    body = _render(monkeypatch, 3, window=(False, "주말"))
    assert "창 밖 — 주말" in body and 'action="/merge/push"' in body


def test_card_links_merge_settings_instead_of_button_while_running(monkeypatch):
    """진행 중이면 버튼 대신 **살아 있는 화면**으로 보낸다. 옛 `/sessions` 는
    이슈 #354 에서 `/verdict` 로 302 하는데 거기엔 도는 세션이 안 뜬다
    (라이브 필터가 빼는 것이 정확히 그것들이다) — 이 push 세션의 지난 실행이
    보이는 자리는 설정 화면 머지 큐 카드다(이슈 #20168, 배치 화면 목록에서는 빠졌다)."""
    body = _render(monkeypatch, 3, running="deadbeef")
    assert not _has_push_button(body, "edge")
    edge = _card_of(body, "edge")
    assert 'href="/settings#merge-edge">머지 큐 설정</a>' in edge and "deadbeef" in edge
    assert 'href="/batch"' not in edge
    # 카드 안만 본다 — `/sessions` 는 #1024 로 세션 목록이 되어 메뉴(드로어)에 산다.
    assert 'href="/sessions"' not in edge
    # 진행 중 판정은 배치 갈래의 것이다 — 직접 push 카드는 그 세션과 무관해
    # 버튼이 그대로 서 있어야 한다(같이 감추면 남의 세션이 내 push 를 막는다).
    assert _has_push_button(body, "claude")


def test_help_sentence_replaced(monkeypatch):
    # 평상시(잡·스케줄이 켜짐)의 문장이다 — 꺼짐·조회 실패 갈래는 test_ux_r3_iss 의
    # G3-5 가 잰다(잡이 없는 DB 는 이제 「자동 push 는 지금 안 돈다」 로 말한다).
    # 잡 키는 기본 저장소 행이 선언한 것을 읽는다 — 핵심 테스트가 플러그인 잡 이름을 적지 않는다.
    job = merge_queue.push_spec(merge_queue.PUSH_REPO)["job"]
    conn = tracker.connect()
    jid = tracker.batch_job_create(conn, job, job, "배치 push")
    tracker.batch_sched_add(conn, jid, "0,1,2,3,4", "09:00")
    conn.commit()
    conn.close()
    body = _render(monkeypatch, 0)
    assert "push 는 이 큐가 하지 않는다" not in body
    assert "「지금 push」로" in body and "Discord 알림이 1회 더 간다" in body


def test_pushed_and_raced_banners(monkeypatch):
    monkeypatch.setattr(merge_queue, "push_pending", lambda repo="edge": (0, ""))
    monkeypatch.setattr(merge_queue, "push_window", lambda now=None: (True, ""))
    monkeypatch.setattr(merge_queue, "running_push_session", lambda jid, agents=None: "")
    assert "지금 push 세션을 띄웠다" in merge_queue.render_page("t", pushed=True)
    assert "방금 먼저" in merge_queue.render_page("t", raced=True)
    plain = merge_queue.render_page("t")
    assert "지금 push 세션을 띄웠다" not in plain and "방금 먼저" not in plain


def test_running_push_session_reads_last_run_and_agents(monkeypatch):
    """판정의 정본은 `batch.running_push_session` 이다(이슈 #2059) — 머지 큐의 이름은 그것을 부른다."""
    conn = tracker.connect()
    jid = _job_row(conn, ("0,1,2,3,4", "09:00"))
    tracker.batch_mark_run(conn, jid, None, "", True,
                           "[수동·머지큐] 세션 deadbeef 발사", consume=False)
    conn.close()
    rows = [{"id": "deadbeef", "kind": "background", "state": "working"}]
    monkeypatch.setattr(dispatch, "agents", lambda: rows)
    assert batch.running_push_session(jid) == "deadbeef"
    assert merge_queue.running_push_session(jid) == "deadbeef"
    rows[0]["state"] = "done"
    assert batch.running_push_session(jid) == ""
    monkeypatch.setattr(dispatch, "agents", lambda: [])
    assert batch.running_push_session(jid) == ""


def test_running_push_session_uses_given_agents_list(monkeypatch):
    """화면 길은 콘솔 캐시를 함수로 준다 — 주면 ssh 를 안 탄다(이슈 #20060). 그 함수가 던지면 지금처럼 ""."""
    conn = tracker.connect()
    jid = _job_row(conn, ("0,1,2,3,4", "09:00"))
    tracker.batch_mark_run(conn, jid, None, "", True, "세션 deadbeef 발사", consume=False)
    conn.close()
    monkeypatch.setattr(dispatch, "agents", lambda: (_ for _ in ()).throw(AssertionError("화면 길이 ssh 를 쳤다")))
    rows = [{"id": "deadbeef", "kind": "background", "state": "working"}]
    assert batch.running_push_session(jid, agents=lambda: rows) == "deadbeef"
    assert merge_queue.running_push_session(jid, agents=lambda: rows) == "deadbeef"
    rows[0]["state"] = "done"
    assert batch.running_push_session(jid, agents=lambda: rows) == ""

    def unknown():
        raise RuntimeError("못 물어봄")
    rows[0]["state"] = "working"
    assert batch.running_push_session(jid, agents=unknown) == ""


def test_render_page_hands_agents_to_the_push_lane(monkeypatch):
    seen = []
    monkeypatch.setattr(merge_queue, "push_pending", lambda repo="edge": (3, ""))
    monkeypatch.setattr(merge_queue, "push_window", lambda now=None: (True, ""))
    monkeypatch.setattr(merge_queue, "running_push_session",
                        lambda jid, agents=None: seen.append(agents) or "deadbeef")

    def fn():
        return []
    body = merge_queue.render_page("tok", agents=fn)
    assert seen and all(a is fn for a in seen) and not _has_push_button(body, "edge")
    seen.clear()
    merge_queue.render_page("tok")
    assert seen and all(a is None for a in seen)      # 함수를 안 주면 지금처럼 그 자리에서 묻는다


def test_running_push_session_skips_folded_and_failed_rows(monkeypatch):
    """발사 줄 위에 접힌 회차·발사 실패 행이 쌓여도 그 발사 줄의 세션을 본다(이슈 #2059) — 「마지막 행」만
    보면 게이트가 한 번 접은 뒤 다음 누름이 두 번째 세션을 띄운다. 더 옛 발사 줄은 보지 않는다."""
    conn = tracker.connect()
    jid = _job_row(conn, ("0,1,2,3,4", "09:00"))
    tracker.batch_mark_run(conn, jid, None, "", True, "세션 01dc0ffe 발사", consume=False)
    tracker.batch_mark_run(conn, jid, None, "", True, "[수동] 세션 deadbeef 발사", consume=False)
    tracker.batch_mark_run(conn, jid, None, "", None,
                           "[수동] 게이트 — 발사 안 함: 진행 중인 push 세션 deadbeef 이 있다", consume=False)
    tracker.batch_mark_run(conn, jid, None, "", False, "ssh: connect timed out", consume=False)
    conn.close()
    rows = [{"id": "deadbeef", "kind": "background", "state": "working"},
            {"id": "01dc0ffe", "kind": "background", "state": "working"}]
    monkeypatch.setattr(dispatch, "agents", lambda: rows)
    assert batch.running_push_session(jid) == "deadbeef"
    rows[0]["state"] = "done"
    assert batch.running_push_session(jid) == "", "더 옛 발사 줄의 세션이 판정을 막으면 안 된다"


def test_running_push_session_query_failure_keeps_button():
    """conftest 의 agents 스텁은 던진다 — 조회 실패는 "" (버튼 유지·발사 게이트 통과)."""
    conn = tracker.connect()
    jid = _job_row(conn, ("0,1,2,3,4", "09:00"))
    tracker.batch_mark_run(conn, jid, None, "", True,
                           "세션 deadbeef 발사", consume=False)
    conn.close()
    assert batch.running_push_session(jid) == ""
    assert batch.running_push_session(None) == ""
    assert batch.push_session_idle(job={"id": jid})[0] is True
    assert batch.push_session_idle(job=None)[0] is True


# ── ⑥ 배선 ──────────────────────────────────────────────────────────────

def test_route_is_wired_before_parse_merge_path():
    src = open(os.path.join(WD, "console.py"), encoding="utf-8").read()
    # do_POST 안에서만 잰다 — do_GET 의 `/merge/<id>/log`(spec 4-2) 도 parse_merge_path 를
    # 부르는데 그건 이 그물이 지키는 순서(컬렉션 경로 → 개별 경로)와 무관하다.
    post = src[src.index("def do_POST"):]
    i = post.index('u.path == "/merge/push"')
    j = post.index("merge_queue.parse_merge_path(u.path)")
    assert i < j, "컬렉션 경로는 parse_merge_path 앞에서 잡아야 404 로 안 떨어진다"
    assert "merge_queue.handle_push(form)" in src


def test_merge_queue_does_not_name_the_job_table():
    """`tests/test_batch_eff_net.py` 의 불변식과 같은 것 — 여기서도 한 번 더
    잰다(그쪽이 지워지면 이 파일이 남는다)."""
    src = open(os.path.join(WD, "merge_queue.py"), encoding="utf-8").read()
    assert "batch_" + "job" not in src


# ── ⑦ 리뷰 반영(이중 발사 차단·fetch 캐시·휴일 rc 판정) ──────────────────

def test_push_window_guard_rc2_is_a_failed_verdict_not_a_holiday(monkeypatch):
    """rc 1 만 휴일이다 — rc 2(스크립트 없음·인자 오류)·크래시는 "판정 못 함"
    (평일 간주 + 사유). 안 가르면 스크립트가 사라진 날부터 매일이 공휴일이다."""
    monkeypatch.setattr(merge_queue, "_holiday_rc", lambda: 2)
    ok, reason = merge_queue.push_window(_t(*WED, 10, 0))
    assert ok is True and "휴일 판정 실패" in reason and "rc=2" in reason
    monkeypatch.setattr(merge_queue, "_holiday_rc", lambda: 1)
    assert merge_queue.push_window(_t(*WED, 10, 0)) == (False, "공휴일")


def test_render_page_fetches_at_most_once_a_minute(monkeypatch):
    """`/merge` GET 마다 `git fetch origin`(60초 timeout)을 치지 않는다 —
    `push_pending` 은 60초 캐시(cache.cached)를 지나 화면에 마지막 값을 낸다.
    확인 단계(handle_push)는 종전대로 캐시 없이 센다."""
    seen = []

    def _git(path, *args, **kw):
        seen.append(args[0])
        return (0, "") if args[0] == "fetch" else (0, "3\n")
    monkeypatch.setattr(merge_queue, "_git", _git)
    monkeypatch.setattr(merge_queue, "push_window", lambda now=None: (True, ""))
    monkeypatch.setattr(merge_queue, "running_push_session", lambda jid, agents=None: "")
    a = merge_queue.render_page("tok")
    b = merge_queue.render_page("tok")
    assert "대기 커밋 3건" in a and "대기 커밋 3건" in b
    # 캐시는 **저장소마다** 한 벌이다(키가 `merge-push-pending-<repo>`) —
    # 첫 렌더가 저장소 수만큼 세고, 두 번째 렌더는 한 번도 안 센다.
    assert seen.count("fetch") == len(merge_queue.push_repos()), seen
    # 확인 페이지는 캐시를 안 탄다 — 사람이 "지금 값" 을 보고 누른다
    n = seen.count("fetch")
    merge_queue.handle_push({"token": ["t"]})
    assert seen.count("fetch") == n + 1, seen


# ── ⑧ push 게이트를 저장소 축으로(이슈 #477 6항) ─────────────────────────
#
# 축은 둘이다 — ① 발사 방식(`how`: batch = 배치 잡을 당긴다 / direct = 콘솔이
# 직접 `git push`) ② 근무 창 판정 여부(`window`). 여기 그물이 지키는 것:
# 저장소마다 카드 한 장 · 제목에 저장소 이름 · claude-home 엔 근무창 경고도
# 강행 체크박스도 없음 · 모르는 repo 는 fail-closed · 직접 push 는 실패를
# 봉합하지 않음 · edge 는 오늘 동작 그대로.

def test_config_carries_the_two_push_axes():
    """성질은 `config.MERGE_REPOS` 가 정본이다 — merge_queue 가 복제하면
    저장소가 늘 때 두 곳을 고쳐야 하고, 한 곳만 고친 날 카드가 거짓말한다."""
    # edge 행의 축(`batch`·`edge-push`·창 봄)은 그 행을 선언한 플러그인 tests 가 잰다.
    claude = merge_queue.push_spec("claude")
    assert (claude["how"], claude.get("window")) == ("direct", False)
    assert claude.get("job") is None, "직접 push 는 배치 잡을 안 탄다"
    assert merge_queue.push_repos() == ["edge", "claude"], "edge 가 먼저다"
    assert merge_queue.push_spec("nope") is None, "모르는 키는 fail-closed"


def test_push_spec_is_a_copy_not_the_registry(monkeypatch):
    """`config.merge_repo` 의 deepcopy 계약을 그대로 물려받는가 — 호출부가
    손대면 그 뒤 모든 렌더가 오염된 성질로 돈다."""
    spec = merge_queue.push_spec("claude")
    spec["how"] = "batch"
    assert merge_queue.push_spec("claude")["how"] == "direct"


def test_card_per_repo_names_the_repo_in_the_title(monkeypatch):
    """카드가 「지금 push」라고만 말하던 동안 사용자가 주말 경고를 보고
    claude-home 까지 막힌 줄 알았다(#477 6항) — 제목이 저장소를 말한다."""
    body = _render(monkeypatch, 3)
    assert "<b>EdgeSquare push</b>" in body and "<b>claude-home push</b>" in body
    assert _has_push_button(body, "edge") and _has_push_button(body, "claude")


def test_claude_card_shows_no_work_window_warning_even_on_a_weekend(monkeypatch):
    """근무 창은 **edge 것**이다. 주말에도 claude-home 카드엔 창 경고가
    없고 버튼이 그대로 선다 — 이 판이 고치는 오독이 정확히 그 자리다."""
    body = _render(monkeypatch, 3, window=(False, "주말"))
    edge, claude = _card_of(body, "edge"), _card_of(body, "claude")
    assert "창 밖 — 주말" in edge
    assert "창 밖" not in claude and "근무 창" not in claude and "주말" not in claude
    assert "콘솔이 직접 push" in claude
    assert _has_push_button(body, "claude") and _has_push_button(body, "edge")


def test_render_does_not_ask_the_window_for_a_windowless_repo(monkeypatch):
    """판정을 **안 부른다** — 부르면 `holiday_guard.py` subprocess 가 한 번
    더 돌고(화면 한 장에 두 번), 그 답이 카드에 샐 여지가 생긴다."""
    calls = []
    monkeypatch.setattr(merge_queue, "push_window",
                        lambda now=None: (calls.append(1), (True, ""))[1])
    monkeypatch.setattr(merge_queue, "push_pending", lambda repo="edge": (3, ""))
    monkeypatch.setattr(merge_queue, "running_push_session", lambda jid, agents=None: "")
    merge_queue.render_page("tok")
    assert len(calls) == 1, "창을 보는 저장소는 edge 하나뿐이다"


def test_zero_pending_hides_the_button_on_both_cards(monkeypatch):
    body = _render(monkeypatch, 0)
    assert not _has_push_button(body, "edge")
    assert not _has_push_button(body, "claude")
    # 사유는 갈린다 — 직접 push 엔 태울 게이트 빌드가 없다.
    assert "게이트 빌드(약 20분)를 빈손으로" in _card_of(body, "edge")
    assert "누를 것이 없다" in _card_of(body, "claude")


# ── 직접 push(claude-home) ──────────────────────────────────────────────

@pytest.fixture
def claude_push(monkeypatch):
    """직접 push 갈래의 공통 판 — git 호출을 전부 기록하고, 대기 2건."""
    seen = []

    def _git(path, *args, **kw):
        seen.append((path, args, kw))
        if args[0] == "fetch":
            return 0, ""
        if args[0] == "rev-list":
            return 0, "2\n"
        return 0, "To github.com:example-org/claude-home.git\n   a1b2c3d..e4f5a6b  main -> main\n"
    monkeypatch.setattr(merge_queue, "_git", _git)
    emitted = []
    monkeypatch.setattr(notify, "emit",
                        lambda kind, title, **kw: (emitted.append((kind, title, kw)), True)[1])
    return {"seen": seen, "emitted": emitted}


def test_direct_confirm_page_is_one_step_without_a_force_checkbox(
        claude_push, monkeypatch):
    """주말이어도 한 단이다 — 근무외 경고도 강행 체크박스도 없다(#477 6항)."""
    _out_window(monkeypatch, "주말")
    code, body, loc = merge_queue.handle_push(
        {"token": ["t"], "repo": ["claude"]})
    assert (code, loc) == (200, "")
    assert "정말 지금 push 할까 — claude-home" in body
    assert "git push origin main" in body and "2건" in body
    assert 'name="force"' not in body and "근무외" not in body and "주말" not in body
    assert "pull·merge·force 를 콘솔이 대신 치지 않는다" in body
    assert [a[0] for _p, a, _k in claude_push["seen"]] == ["fetch", "rev-list"], \
        "확인 단계는 세기만 한다 — push 는 안 친다"


def test_direct_confirm_page_has_no_gate_skip_checkbox(claude_push, monkeypatch):
    """직접 갈래엔 게이트가 없다 — 「게이트 생략」 체크박스를 달지 않는다(#2067)."""
    _out_window(monkeypatch, "주말")
    _code, body, _loc = merge_queue.handle_push({"token": ["t"], "repo": ["claude"]})
    assert 'name="gate"' not in body and "게이트를 건너뛰고" not in body


def test_direct_push_runs_git_push_and_shows_the_output(claude_push, monkeypatch,
                                                        _isolate_dispatch_run_claude):
    code, body, loc = merge_queue.handle_push(
        {"token": ["t"], "repo": ["claude"], "confirm": ["1"]})
    assert (code, loc) == (200, ""), "결과는 리다이렉트가 아니라 화면이다"
    pushes = [(p, a, k) for p, a, k in claude_push["seen"] if a[0] == "push"]
    assert len(pushes) == 1
    path, args, kw = pushes[0]
    assert args == ("push", "origin", "main")
    assert path == config.MERGE_REPOS["claude"]["path"]
    assert kw.get("timeout") == merge_queue.PUSH_DIRECT_TIMEOUT
    assert "claude-home push 완료" in body
    assert "main -> main" in _text(body), "git 출력을 그대로 보여준다"
    assert _isolate_dispatch_run_claude == [], "직접 push 는 세션을 안 띄운다"
    assert len(claude_push["emitted"]) == 1
    kind, title, kw = claude_push["emitted"][0]
    assert kind == "merge" and "claude-home push 완료" in title and "2건" in title
    assert "prio" not in kw, "성공 통지는 기본 우선순위(3)다"


def test_direct_push_failure_is_not_papered_over(claude_push, monkeypatch):
    """**실패를 자동으로 봉합하지 마라** — non-fast-forward 에 콘솔이
    pull·merge·force 를 치면 사람이 못 본 충돌 해결이 조용히 선다."""
    def _git(path, *args, **kw):
        claude_push["seen"].append((path, args, kw))
        if args[0] == "fetch":
            return 0, ""
        if args[0] == "rev-list":
            return 0, "2\n"
        return 1, ("To github.com:x/claude-home.git\n"
                   " ! [rejected]  main -> main (non-fast-forward)\n"
                   "error: failed to push some refs")
    monkeypatch.setattr(merge_queue, "_git", _git)
    code, body, loc = merge_queue.handle_push(
        {"token": ["t"], "repo": ["claude"], "confirm": ["1"]})
    assert (code, loc) == (200, "")
    assert "claude-home push 실패" in body
    assert "non-fast-forward" in body and "failed to push some refs" in body
    ran = [a[0] for _p, a, _k in claude_push["seen"]]
    assert ran == ["fetch", "rev-list", "push"], ran
    for forbidden in ("pull", "merge", "rebase", "reset"):
        assert forbidden not in ran
    assert not any("--force" in a or "-f" in a
                   for _p, args, _k in claude_push["seen"] for a in args)
    kind, title, _kw = claude_push["emitted"][0]
    # 실패는 사람이 풀어야 하는 요구라 통지(`merge`)가 아니다(이슈 #1231)
    assert kind == "merge_fail" and "push 실패" in title
    assert _kw.get("prio") == 4, "실패는 배너(prio 4)다(이슈 #1231)"
    assert len(claude_push["emitted"]) == 1


def test_direct_push_timeout_becomes_a_failure_not_a_crash(claude_push, monkeypatch):
    """상주 프로세스가 끊긴 원격에 매달리지 않는다 — 그리고 그 예외가
    콘솔 500 이 아니라 화면의 사유가 된다."""
    import subprocess as sp

    def _boom(path, *args, **kw):
        if args[0] in ("fetch", "rev-list"):
            return (0, "") if args[0] == "fetch" else (0, "2\n")
        raise sp.TimeoutExpired(["git", "push"], merge_queue.PUSH_DIRECT_TIMEOUT)
    monkeypatch.setattr(merge_queue, "_git", _boom)
    code, body, loc = merge_queue.handle_push(
        {"token": ["t"], "repo": ["claude"], "confirm": ["1"]})
    assert (code, loc) == (200, "")
    assert "claude-home push 실패" in body and "TimeoutExpired" in body


def test_push_direct_unknown_repo_never_reaches_git(monkeypatch):
    seen = []
    monkeypatch.setattr(merge_queue, "_git",
                        lambda *a, **k: (seen.append(a), (0, ""))[1])
    assert merge_queue.push_direct("nope") == (False, "모르는 저장소: nope")
    assert seen == []


def test_push_direct_empty_output_still_says_something(monkeypatch):
    """빈 출력을 그대로 올리면 화면이 "됐다는 건가" 가 된다."""
    monkeypatch.setattr(merge_queue, "_git", lambda *a, **k: (0, "  \n"))
    assert merge_queue.push_direct("claude") == (True, "출력 없음")
    monkeypatch.setattr(merge_queue, "_git", lambda *a, **k: (3, ""))
    ok, detail = merge_queue.push_direct("claude")
    assert ok is False and "rc=3" in detail


def test_direct_push_live_route_takes_the_repo_from_the_form(
        claude_push, monkeypatch, _isolate_dispatch_run_claude):
    """라우트는 컬렉션 경로 하나 그대로다(`console.py` 무변경) — 대상은
    **폼**이 말한다."""
    monkeypatch.setattr(console, "_read_token", lambda: "tok")
    with LiveConsole() as c:
        code, loc, body = c.post("/merge/push", {"repo": "claude"}, token="tok")
        assert code == 200 and "정말 지금 push 할까 — claude-home" in body
        code, loc, body = c.post("/merge/push",
                                 {"repo": "claude", "confirm": "1"}, token="tok")
        assert code == 200 and "claude-home push 완료" in body
    assert [a[0] for _p, a, _k in claude_push["seen"] if a[0] == "push"] == ["push"]


# ── 판 2(이슈 #2413): 「지금 push」 둘째 걸음 — 확인 화면과 같은 말 ─────────────────

_PUSH_CASES = (("edge", (False, "주말")), ("edge", (True, "")), ("claude", (True, "")))
# Step 3(bits 로 다시 짜기) 전에 지금 `_push_confirm_page` 출력을 떠 둔 기대 글 — 그 화면은 바이트 그대로다.
_PUSH_PAGE_BYTES = (
    '<div class="alert"><b><span class="msr" aria-hidden="true">warning</span> 근무외 push — EdgeSquare</b>주말 — 대기 커밋 3건. 무인 발사라 강행하면 **실제로 push 되고** 팀 Discord 에 근무외 알림이 간다. 근무외 push 를 막던 훅은 해제됐으니 이 경고가 마지막 자리다. 강행 체크 없이 누르면 아무것도 안 띄운다.</div><div class="card"><form action="/merge/push" method="post"><input type="hidden" name="token" value="tok"><input type="hidden" name="confirm" value="1"><input type="hidden" name="repo" value="edge"><label class="meta" style="display:block;margin:.6em 0"><input type="checkbox" name="force" value="1"> 경고를 보았다 — 그래도 지금 push 한다(강행)</label><label class="meta" style="display:block;margin:.6em 0"><input type="checkbox" name="gate" value="skip"> 게이트를 건너뛰고 머지 큐 초록 커밋을 바로 민다(통합 시험·node 임계 레인은 다음 정기 회차가 잰다)</label><div class="btns"><button type="submit" class="btn wide">강행 — 지금 push</button></div></form><p class="meta"><a href="/merge">← 그만두기</a></p></div>',
    '<div class="alert"><b><span class="msr" aria-hidden="true">warning</span> 정말 지금 push 할까 — EdgeSquare</b>대기 커밋 3건 — 게이트 빌드(약 20분)를 돌고 push 하는 배치 세션을 지금 띄운다. 팀 Discord 알림이 1회 더 간다.</div><div class="card"><form action="/merge/push" method="post"><input type="hidden" name="token" value="tok"><input type="hidden" name="confirm" value="1"><input type="hidden" name="repo" value="edge"><label class="meta" style="display:block;margin:.6em 0"><input type="checkbox" name="gate" value="skip"> 게이트를 건너뛰고 머지 큐 초록 커밋을 바로 민다(통합 시험·node 임계 레인은 다음 정기 회차가 잰다)</label><div class="btns"><button type="submit" class="btn wide">지금 push</button></div></form><p class="meta"><a href="/merge">← 그만두기</a></p></div>',
    '<div class="alert"><b><span class="msr" aria-hidden="true">warning</span> 정말 지금 push 할까 — claude-home</b>대기 커밋 3건 — 콘솔이 직접 민다: `git push origin main`. 실패하면 거기서 멈추고 사유를 그대로 낸다 — pull·merge·force 를 콘솔이 대신 치지 않는다.</div><div class="card"><form action="/merge/push" method="post"><input type="hidden" name="token" value="tok"><input type="hidden" name="confirm" value="1"><input type="hidden" name="repo" value="claude"><div class="btns"><button type="submit" class="btn wide">지금 push — claude-home</button></div></form><p class="meta"><a href="/merge">← 그만두기</a></p></div>',
)


def test_push_confirm_page_bytes_unchanged(monkeypatch):
    import ui
    monkeypatch.setattr(ui, "page", lambda title, body, **k: body)
    got = tuple(merge_queue._push_confirm_page("tok", repo, 3, w) for repo, w in _PUSH_CASES)
    assert got == _PUSH_PAGE_BYTES


def test_push_step_carries_the_confirm_page_content(monkeypatch):
    import ui
    monkeypatch.setattr(ui, "page", lambda title, body, **k: body)
    for (repo, w), page in zip(_PUSH_CASES, _PUSH_PAGE_BYTES):
        step = merge_queue._push_step("tok", repo, 3, w)
        assert 'name="confirm" value="1"' in step and f'name="repo" value="{repo}"' in step
        assert "data-mqcf" in step and 'action="/merge/push"' in step
        title = re.search(r"</span> (.*?)</b>", page).group(1)
        msg = re.search(r"</b>(.*?)</div>", page).group(1)
        ok = re.search(r'class="btn wide">(.*?)</button>', page).group(1)
        raw = re.search(r'class="mq-cf-t">(.*?)</p>', step).group(1)
        cf = _html.unescape(re.sub(r"</?(?:b|code)>", "", raw))
        plain = re.sub(r"\*\*|`", "", _html.unescape(msg))     # 둘째 걸음은 표지를 굵게·코드로 그린다
        assert _html.unescape(title) in cf and plain in cf, (repo, w)
        assert "**" not in raw and "`" not in raw, raw
        assert re.search(r'<button type="submit"[^>]*>.*?</span> (.*?)</button>', step).group(1) == ok
        out_of_window = repo == "edge" and not w[0]
        assert ('name="force" value="1" data-mqcf-need' in step) == out_of_window
        assert ('type="submit" class="btn sm" disabled' in step) == out_of_window
        assert ('name="gate" value="skip"' in step) == (repo == "edge")
        assert "style=" not in step


def test_push_step_renders_bold_and_code_marks():
    """둘째 걸음 글의 `**…**`·`` `…` `` 는 글자가 아니라 굵게·코드다(판 2 점검기) — 표지 안 글도 이스케이프를 지난다."""
    out = merge_queue._push_step("tok", "edge", 2, (False, "주말"))
    assert "<b>실제로 push 되고</b>" in out
    direct = merge_queue._push_step("tok", "claude", 2, (True, ""))
    assert "<code>git push origin main</code>" in direct
    assert merge_queue._cf_marks("**<a>** `x&y`") == "<b>&lt;a&gt;</b> <code>x&amp;y</code>"



def test_window_pills_carry_no_icon(monkeypatch):
    """근무 창 알약은 글만(#2413 판 3, 결정 §5 — `schedule` 은 자동 차례·다음 회차 뜻 하나)."""
    edge = _card_of(_render(monkeypatch, 3), "edge")
    assert '<span class="pill ok">근무 창 안' in edge
    pill = edge[edge.index('<span class="pill ok">'):]
    assert "schedule" not in pill[:pill.index("</span>") + 7]
    edge = _card_of(_render(monkeypatch, 3, window=(False, "주말")), "edge")
    assert '<span class="pill warn">창 밖 — 주말</span>' in edge
