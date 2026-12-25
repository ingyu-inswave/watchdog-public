"""이슈 #106 판 1/2 — 결함·안전장치 3건.

축은 셋이다. ① **브리프 상한이 거짓 양성을 냈다**: 브라우저가 textarea 개행을
CRLF 로 바꿔 보내므로 저장본(LF)과 같은 글을 되보내도 줄 수만큼 길어진다
(실사례 site-a 3998자 + 75줄 = 정확히 4073자) — 브리프를 안 고친 편집까지
막혔고, 막다른 alert 라 입력도 유실됐다. ② **끝난 세션의 종료 버튼**: 누를
데가 없는 버튼은 조작이 아니라 오해다. ③ **재발사 가드**: 살아 있는 세션이
있는데 또 띄우면 두 세션이 같은 파일을 만진다 — 옛 판은 프리플라이트의 경고였고, 이슈
#841 부터 수동 발사의 거절 화면이다(`pf_force` 로 못 지나간다).

각 축은 반대 방향(정상 통과)까지 함께 잰다 — 막아야 할 것만 재면 다 막는
변이가 초록이다.
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import pytest

import dispatch
import issues
import preflight
import projects
import sessguard
import tracker
import ui
from helpers import capture_notes, notices_to_phone, write_session


@pytest.fixture
def conn():
    c = tracker.connect()
    yield c
    c.close()


def _form(**kw):
    return {k: [v] for k, v in kw.items()}


# --- 1) 브리프 상한 거짓 양성(2항) ------------------------------------------

def _brief_of(n_lines, per_line):
    """줄 수와 줄 길이로 브리프를 짓는다 — CRLF 부풀림은 **줄 수**에 비례한다."""
    return "\n".join("가" * per_line for _ in range(n_lines))


def test_crlf_inflation_does_not_block_unchanged_brief(conn):
    """저장본과 같은 글을 CRLF 로 되보내도 상한에 걸리지 않는다(실사례 재현).

    LF 기준 3998자 · 75줄 → 브라우저 제출본은 4073자. 종전 코드는 이 값을
    그대로 세어 이름만 고치는 편집까지 막았다."""
    body = _brief_of(76, 52)[:3998]
    assert len(body) == 3998 and body.count("\n") == 75
    assert len(body.replace("\n", "\r\n")) == 4073   # 사용자가 본 그 숫자
    pid = tracker.project_create(conn, "pj106", "이름")
    assert tracker.brief_set(conn, pid, body, author="test")
    code, page, loc = projects.handle_edit(
        "pj106", _form(name="새 이름", state="active", app_id="",
                       brief=body.replace("\n", "\r\n"), note=""))
    assert (code, loc) == (200, "/projects/pj106") and page == ""
    row = tracker.project_get(conn, "pj106")
    assert row["name"] == "새 이름"
    assert "\r" not in row["brief"]               # 저장본은 LF 만
    # 같은 본문이면 새 판을 안 남긴다 — 정규화가 빠지면 CRLF 본문이 '다른
    # 글'이 되어 판본이 한 장 더 쌓이고, diff 가 모든 줄을 바뀐 줄로 낸다.
    assert len(tracker.project_revs(conn, pid)) == 1


def test_trailing_whitespace_is_not_counted_against_limit(conn):
    """딱 상한인 브리프 + 끝 개행은 초과가 아니다 — 앞뒤 공백은 세지 않는다.

    브라우저·편집기는 textarea 끝에 개행을 얹기 쉽다. `norm_brief` 가 앞뒤를
    털지 않으면 그 한 글자로 거짓 초과가 나, #106 이 고친 그 갇힘이 되살아난다."""
    pid = tracker.project_create(conn, "pj-ws", "이름")
    exact = "마" * tracker.MAX_BRIEF_CHARS
    code, page, loc = projects.handle_edit(
        "pj-ws", _form(name="이름", state="active", app_id="",
                       brief="\r\n" + exact + "\r\n\r\n  ", note=""))
    assert (code, loc) == (200, "/projects/pj-ws") and page == ""
    assert tracker.project_get(conn, "pj-ws")["brief"] == exact


def test_crlf_normalized_before_limit_and_store(conn):
    """개행만으로 상한을 넘긴 새 브리프도 통과하고, CR 없이 저장된다."""
    pid = tracker.project_create(conn, "pj-nl", "이름")
    body = _brief_of(120, 32)                     # LF 3959자 · CRLF 4078자
    assert len(body) < tracker.MAX_BRIEF_CHARS
    assert len(body.replace("\n", "\r\n")) > tracker.MAX_BRIEF_CHARS
    code, page, loc = projects.handle_edit(
        "pj-nl", _form(name="이름", state="active", app_id="",
                       brief=body.replace("\n", "\r\n"), note=""))
    assert (code, loc) == (200, "/projects/pj-nl") and page == ""
    assert tracker.project_get(conn, "pj-nl")["brief"] == body


def test_over_limit_still_blocked_but_input_survives(conn):
    """진짜 초과는 계속 막는다 — 다만 입력을 되싣는 편집 폼으로 돌려준다."""
    tracker.project_create(conn, "pj-big", "이름")
    big = "다" * (tracker.MAX_BRIEF_CHARS + 10)
    code, page, loc = projects.handle_edit(
        "pj-big", _form(token="TOK123", name="새 이름", state="paused",
                        app_id="app1", branch="브랜치값", brief=big,
                        note="메모"))
    assert code == 200 and loc == ""
    assert "브리프가 너무 길다" in page
    # 입력 보존 — 친 글이 폼 안에 그대로 있고 다시 제출할 수 있다.
    assert big in page
    assert 'action="/projects/pj-big/edit"' in page
    assert 'value="새 이름"' in page and 'value="app1"' in page
    assert 'value="메모"' in page
    # CSRF 토큰이 함께 실려야 한다(독립 리뷰 I-3) — /projects/* POST 는
    # console 이 _token_ok 로 403 게이트하므로, 이 hidden 이 빠지면 "줄여서
    # 그 화면에서 저장"이 토큰 불일치로 죽는다. 조용히, 초록인 채로.
    assert ui.hidden("token", "TOK123") in page
    # **편집 카드의 필드 전부**를 되실어야 한다 — 한쪽에만 필드가 늘면
    # 초과 화면에서 재제출하는 순간 그 값이 조용히 지워진다. 실제로 #124 가
    # 편집 카드에만 branch 를 더해 그 상태가 될 뻔했다(공용 빌더로 닫음).
    assert 'value="브랜치값"' in page
    assert tracker.project_get(conn, "pj-big")["brief"] == ""   # 저장은 안 됐다


def test_over_limit_form_carries_every_edit_field(conn):
    """되싣기 폼과 편집 카드의 입력칸 이름 집합이 같다(구조 앵커).

    글자 비교가 아니라 **name= 집합**을 잰다 — 어느 쪽에 필드가 늘어도 여기서
    갈린다. 텍스트로 한 필드만 단언하면 다음 필드가 또 빠진다."""
    import re
    pid = tracker.project_create(conn, "pj-parity", "이름")
    tracker.project_update(conn, pid, branch="develop")
    row = tracker.project_get(conn, "pj-parity")
    card = projects._brief_card("T", row)
    page = projects._edit_over_limit_page(
        row, _form(token="T", name="이름", app_id="", branch="develop",
                   state="active", note=""), "다" * 4010)
    def edit_form_names(html):
        """`/edit` 폼 **안**의 입력칸 이름만 — 페이지 전체를 훑으면 맥락 쌓기
        폼(text)·머리의 meta(viewport)까지 섞여 비교가 무의미해진다."""
        i = html.index('action="/projects/pj-parity/edit"')
        return set(re.findall(r'name="([a-z_]+)"',
                              html[i:html.index("</form>", i)]))
    assert edit_form_names(card) == edit_form_names(page)
    assert "branch" in edit_form_names(page)     # 집합이 둘 다 비면 통과한다


def test_unchanged_over_limit_brief_is_grandfathered(conn):
    """저장본이 이미 상한을 넘어도(옛 데이터) 그 브리프 그대로면 통과한다.

    **실제 신고 건을 고친 건 `norm_brief` 단독이다.** 이 조항은 전방 방어다 —
    `project.brief` 를 쓰는 곳은 `brief_set` 하나뿐이고 그 앞에 독립 상한
    가드가 있어, 앱이 만든 데이터로는 초과 저장본이 생길 수 없다(그래서 이
    테스트가 raw SQL 로 그 상태를 손수 만든다). 상한을 낮추는 날 이 조항이
    없으면 넘긴 프로젝트 전부가 편집 불가가 된다."""
    pid = tracker.project_create(conn, "pj-old", "이름")
    big = "라" * (tracker.MAX_BRIEF_CHARS + 10)
    conn.execute("UPDATE project SET brief=? WHERE id=?", (big, pid))
    conn.commit()
    # 브라우저는 textarea 끝에 개행을 얹기 쉽고 저장본은 strip 되어 있다 —
    # norm_brief 가 앞뒤를 안 털면 그 한 글자로 기득 인정이 어긋나 다시 갇힌다.
    code, page, loc = projects.handle_edit(
        "pj-old", _form(name="바뀐 이름", state="active", app_id="",
                        brief=big + "\r\n", note=""))
    assert (code, loc) == (200, "/projects/pj-old") and page == ""
    assert tracker.project_get(conn, "pj-old")["name"] == "바뀐 이름"


def test_context_add_normalizes_crlf(conn):
    """맥락 쌓기도 같은 정규화를 탄다 — 안 그러면 브리프에 CR 이 섞인다."""
    pid = tracker.project_create(conn, "pj-ctx", "이름")
    tracker.brief_set(conn, pid, "본문", author="test")
    code, page, loc = projects.handle_context_add(
        "pj-ctx", _form(text="첫 줄\r\n둘째 줄"))
    assert (code, loc) == (200, "/projects/pj-ctx")
    assert "\r" not in tracker.project_get(conn, "pj-ctx")["brief"]


def test_brief_raw_cli_normalizes_and_stays_idempotent(conn):
    """CLI raw 경로도 같은 자를 쓴다 — 안 그러면 CRLF 파일이 매번 새 판이 된다.

    `bin/project-brief set` 은 파일을 그대로 POST 한다(독립 리뷰 I-2)."""
    pid = tracker.project_create(conn, "pj-cli", "이름")
    code, text = projects.handle_brief_raw("pj-cli", "가\r\n나\r\n다".encode())
    assert code == 200
    assert tracker.project_get(conn, "pj-cli")["brief"] == "가\n나\n다"
    # 같은 파일 재전송은 판본을 안 늘린다(세션 재실행이 이력을 오염시키지 않는다)
    projects.handle_brief_raw("pj-cli", "가\r\n나\r\n다".encode())
    assert len(tracker.project_revs(conn, pid)) == 1


def test_revert_normalizes_old_rev(conn):
    """CR 이 섞인 옛 판으로 되돌려도 CR 이 되살아나지 않는다(리뷰 Minor)."""
    pid = tracker.project_create(conn, "pj-rev", "이름")
    tracker.brief_set(conn, pid, "새 본문", author="test")
    conn.execute("INSERT INTO project_rev(project_id,brief,note,author,at)"
                 " VALUES(?,?,?,?,?)", (pid, "옛\r\n본문", "", "test",
                                        "2026-08-01T00:00:00"))
    conn.commit()
    old = [r for r in tracker.project_revs(conn, pid) if "\r" in r["brief"]][0]
    projects.handle_revert("pj-rev", _form(rev=str(old["id"])))
    assert tracker.project_get(conn, "pj-rev")["brief"] == "옛\n본문"


# --- 2) 끝난 세션의 종료 버튼(3항) ------------------------------------------

def _srow(bg_id="abc12345"):
    return {"tmux": "sess-1", "bg_id": bg_id, "created": "2026-08-21T09:00:00",
            "claude_sid": "", "model": "opus", "effort": "", "ctx_max": 70,
            "auto_next": 0, "notify": 0, "skip_perms": 0}


def _agent(state):
    return {"id": "abc12345", "state": state, "kind": "background", "sid": "s1", "pid": "1"}


def test_kill_button_hidden_for_finished_session():
    """agents 에 없는 세션 = 「끝남」 — 종료 버튼을 그리지 않는다."""
    html = issues._session_row(1, "T", _srow(), {}, "이슈")
    assert ">끝남</span>" in html
    assert "/session/kill" not in html


def test_kill_button_kept_when_registry_knows_a_session_the_list_misses():
    """세션 목록은 60초까지 낡을 수 있다(이슈 #20027) — 배치가 방금 띄워 목록에 없는 세션도 등록부에 살아 있으면 안 끝났다."""
    reg = [{"bg": "abc12345", "sid": "s1", "status": "busy"}]
    html = issues._session_row(1, "T", _srow(), {}, "이슈", reg=reg)
    assert "끝남" not in html and "/session/kill" in html
    assert "/session/kill" not in issues._session_row(1, "T", _srow(), {"abc12345": _agent("done")}, "이슈", reg=reg)


def test_kill_button_hidden_for_done_state():
    """'완료' 상태로 남아 있는 세션도 끝난 것이다 — 화이트리스트(done)만."""
    html = issues._session_row(1, "T", _srow(), {"abc12345": _agent("done")},
                               "이슈")
    assert "/session/kill" not in html


def test_kill_button_kept_for_live_session():
    for state in ("working", "blocked"):
        html = issues._session_row(1, "T", _srow(),
                                   {"abc12345": _agent(state)}, "이슈")
        assert "/session/kill" in html, state


def test_session_that_ended_blocked_reads_as_ended():
    """막힌 채 끝난 세션은 목록에 `pid` 없이 남는다(이슈 #20150) — 목록에 없는 세션과 같이 「끝남」이고 종료 버튼이 없다.
    이 기기 등록부가 살아 있다고 하면 안 끝났다."""
    ended = {"abc12345": {**_agent("blocked"), "pid": ""}}
    html = issues._session_row(1, "T", _srow(), ended, "이슈")
    assert ">끝남</span>" in html and "/session/kill" not in html
    reg = [{"bg": "abc12345", "sid": "s1", "status": "busy"}]
    html = issues._session_row(1, "T", _srow(), ended, "이슈", reg=reg)
    assert "끝남" not in html and "/session/kill" in html


def test_kill_button_kept_when_agents_unknown():
    """조회 실패(None)면 현행 유지 — 모르는 상태에서 수단을 뺏지 않는다."""
    html = issues._session_row(1, "T", _srow(), None, "이슈")
    assert "/session/kill" in html


def test_kill_button_kept_for_unknown_state():
    """모르는 상태는 끝난 것으로 접지 않는다(_finished 화이트리스트와 같은 판단)."""
    html = issues._session_row(1, "T", _srow(),
                               {"abc12345": _agent("starting")}, "이슈")
    assert "/session/kill" in html


# --- 3) 재발사 가드(4항 → 이슈 #841) ----------------------------------------
# 옛 경고 카드는 프리플라이트가 아니라 수동 발사의 거절 화면(`issues._guard_page`)이 낸다.

def _bound_session(conn, iid, monkeypatch, status="busy", live=True, bg="abc12345"):
    """이슈에 묶인 세션 하나와 그 레지스트리 파일 하나를 세운다(이슈 #841).

    새 가드의 정본은 CLI 레지스트리와 /proc 이라 옛 테스트가 `_launch_agents` 를 바꿔
    「도는 세션」을 흉내 내던 것을 이걸로 갈았다. `status` 는 레지스트리 값(`busy`=일하는 중,
    `idle`=쉬는 중), `live=False` 는 파일만 남고 프로세스는 없는 끝난 세션이다."""
    sid = f"{bg}-1111-4222-8333-944455556666"
    tracker.add_session(conn, iid, "sess-1", sid, bg)
    write_session(sessguard.root(), sid, pid=11, status=status)
    monkeypatch.setattr(sessguard, "proc_start", {11: "100"}.get if live else {}.get)


def test_launch_shows_the_live_session_and_offers_no_force_button(conn, monkeypatch):
    """옛 `test_preflight_warns_when_live_session_exists` — 살아 있는 세션이 있으면 그 세션을 발사 앞의
    화면에 보인다. 옛 판은 프리플라이트 카드가 그 세션을 말하고 「그대로 발사」(`pf_force`, 지금 이름 「그래도 띄우기」)를 남겼다 —
    지금은 거절 화면이고 지나갈 단추가 없다."""
    monkeypatch.setattr(preflight, "check_body", lambda b: ([], ""))
    monkeypatch.setattr(dispatch, "run_claude",
                        lambda *a, **kw: pytest.fail("거절 화면에서 멈춰야 한다"))
    iid = tracker.create(conn, "이슈", body=issues.apply_milestone("본문", "계획"), size="M")
    _bound_session(conn, iid, monkeypatch, status="busy")
    code, page, loc = issues.handle_session_launch(iid, _form(token="T"))
    assert code == 409 and loc == ""
    assert "이 이슈에 산 세션이 있다" in page and "abc12345 — 일하는 중" in page
    assert "이미 도는 세션" not in page
    assert 'name="pf_force"' not in page and "그래도 띄우기" not in page and "그대로 발사" not in page


@pytest.mark.parametrize("registry_file", [True, False], ids=["dead-pid-file", "no-file"])
def test_launch_passes_the_guard_when_the_session_finished(conn, monkeypatch, registry_file):
    """옛 `test_preflight_silent_when_session_finished` — 끝난 세션은 막지 않는다. 레지스트리에 그 세션이
    없거나(`no-file`), 파일만 남고 pid 의 프로세스가 죽었으면(`dead-pid-file`) 거절 화면 없이 발사 흐름으로 간다."""
    monkeypatch.setattr(preflight, "check_body", lambda b: ([], ""))
    calls = []
    monkeypatch.setattr(dispatch, "run_claude",
                        lambda *a, **kw: calls.append(kw) or ("nm", 0, "backgrounded · def45678"))
    iid = tracker.create(conn, "이슈", body=issues.apply_milestone("본문", "계획"), size="M")
    if registry_file:
        _bound_session(conn, iid, monkeypatch, live=False)
    else:
        tracker.add_session(conn, iid, "sess-1", "", "abc12345")
    code, page, loc = issues.handle_session_launch(iid, _form(token="T"))
    assert loc.startswith(f"/issues/{iid}") and len(calls) == 1


def test_launch_refused_when_the_registry_cannot_be_read(conn, monkeypatch, tmp_path):
    """옛 `test_preflight_silent_when_agents_unknown` — 옛 판은 조회 실패를 통과시켰다(검사가 발사를 죽이면
    본말전도). 새 가드의 정본은 레지스트리라 그 폴더를 **못 읽으면 거절 화면**이다(spec 13, fail-closed) —
    못 물어본 것을 「없다」로 접으면 가드가 조용히 꺼진다. `pf_force` 로도 못 지나간다."""
    monkeypatch.setattr(preflight, "check_body", lambda b: ([], ""))
    monkeypatch.setattr(dispatch, "run_claude",
                        lambda *a, **kw: pytest.fail("조회 실패면 띄우지 않는다"))
    monkeypatch.setenv("WATCHDOG_CLAUDE_SESSIONS", os.path.join(__file__, "registry"))  # 폴더 아님 = 못 읽음(없음은 빈 목록, #20089)
    iid = tracker.create(conn, "이슈", body=issues.apply_milestone("본문", "계획"), size="M")
    tracker.add_session(conn, iid, "sess-1", "", "abc12345")
    for form in (_form(token="T"), _form(token="T", pf_force="1")):
        code, page, loc = issues.handle_session_launch(iid, form)
        assert code == 409 and loc == "" and "레지스트리" in page


def test_launch_blocked_by_live_session_even_when_forced(conn, monkeypatch):
    """옛 `test_launch_blocked_by_live_session_until_forced` — 살아 있는 세션이 있으면 발사 앞에서 거절
    화면이고, 옛 판과 달리 `pf_force=1` 로도 못 지나간다(#691 — 경고를 지나간 둘째 세션이 28분 겹쳤다).
    세션이 끝나면 지나간다(반대 방향)."""
    monkeypatch.setattr(preflight, "check_body", lambda b: ([], ""))
    monkeypatch.setattr(dispatch, "run_claude",
                        lambda *a, **kw: pytest.fail("발사 전에 막혀야 한다"))
    iid = tracker.create(conn, "이슈", body=issues.apply_milestone("본문", "계획"), size="M")
    _bound_session(conn, iid, monkeypatch, status="busy")
    for form in (_form(token="T"), _form(token="T", pf_force="1")):
        code, page, loc = issues.handle_session_launch(iid, form)
        assert code == 409 and loc == "" and "이 이슈에 산 세션이 있다" in page

    calls = []
    monkeypatch.setattr(dispatch, "run_claude",
                        lambda *a, **kw: calls.append(kw) or
                        ("nm", 0, "backgrounded · def45678"))
    monkeypatch.setattr(sessguard, "proc_start", {}.get)      # 세션이 끝났다
    code, page, loc = issues.handle_session_launch(
        iid, _form(token="T", pf_force="1"))
    assert loc.startswith(f"/issues/{iid}") and len(calls) == 1


def test_auto_launch_blocked_by_live_session(conn, monkeypatch):
    """자동 발사(push 재개·이어발사)는 경고가 아니라 **접는다**(리뷰 I-5).

    `launch-blocked` 여야 batch.resume_on_push 가 wait:push 태그를 유지해
    다음 push 에 다시 시도한다 — `launched` 로 나가면 태그가 떨어져 재개
    의사가 증발한다.

    산 세션의 정본은 CLI 레지스트리다(이슈 #841) — `claude agents` 의 상태는 이 판정에
    안 쓰인다(부르면 이 테스트가 실패한다)."""
    monkeypatch.setattr(preflight, "check_body", lambda b: ([], ""))
    monkeypatch.setattr(issues, "_launch_agents",
                        lambda: pytest.fail("가드는 agents 를 안 본다"))
    monkeypatch.setattr(dispatch, "run_claude",
                        lambda *a, **kw: pytest.fail("발사하면 안 된다"))
    sent = capture_notes(monkeypatch)
    notices_to_phone()      # 기록 갈래 종류의 발송을 잰다(#20415 판 2 — 공장값 알림함만)
    iid = tracker.create(conn, "이슈", body="본문", size="M")
    _bound_session(conn, iid, monkeypatch, status="busy")
    line = issues._auto_launch(conn, iid, {})
    assert line.startswith("launch-blocked") and "abc12345(일하는 중)" in line
    assert any("[재발사 차단]" in e["text"] for e in tracker.logs(conn, iid))
    assert len(sent) == 1


def test_auto_launch_proceeds_when_session_finished(conn, monkeypatch):
    """반대 방향 — 끝난 세션뿐이면 자동 발사는 그대로 나간다. 끝났다는 것은 그 pid 의
    프로세스가 없다는 뜻이다 — 레지스트리 파일만 남은 죽은 세션은 산 것으로 안 센다."""
    monkeypatch.setattr(preflight, "check_body", lambda b: ([], ""))
    monkeypatch.setattr(dispatch, "run_claude",
                        lambda *a, **kw: ("nm", 0, "backgrounded · def45678"))
    iid = tracker.create(conn, "이슈", body="본문", size="M")
    _bound_session(conn, iid, monkeypatch, live=False)
    assert issues._auto_launch(conn, iid, {}).startswith("launched")


def test_launch_agents_failure_is_fail_open(conn, monkeypatch):
    """`_launch_agents()` 는 agents 조회가 터져도 None(모름)을 돌려준다 — 판 밖 발사 상한
    (`_spawn_live_count`)은 이 None 을 빈 목록으로 접는 fail-open 이고, 동시 상한
    (`_live_claude_active_count`)은 이슈 #914 부터 이 None 을 「모름」으로 받아 안 띄운다.

    자동 발사 가드는 더 이 조회를 안 본다(이슈 #841) — 그쪽의 조회 실패 갈래는
    `test_registry_failure_is_fail_closed` 가 잰다(레지스트리를 못 읽으면 막는다)."""
    def boom():
        raise RuntimeError("ssh down")
    monkeypatch.setattr(dispatch, "agents", boom)
    assert issues._launch_agents() is None


def test_registry_failure_is_fail_closed(conn, monkeypatch, tmp_path):
    """옛 가드는 agents 조회가 터지면 통과시켰다(위 fail-open). 새 가드의 정본은 CLI
    레지스트리라 그걸 **못 읽으면 막는다** — 못 물어본 것을 '없다'로 접으면 가드가 조용히
    꺼진다(이슈 #841, spec 13). 막힌 자동 발사는 로그·알림을 남기고 `launch-blocked` 를
    돌려줘 push 재개가 태그를 유지한다."""
    monkeypatch.setattr(preflight, "check_body", lambda b: ([], ""))
    monkeypatch.setattr(dispatch, "run_claude",
                        lambda *a, **kw: pytest.fail("발사하면 안 된다"))
    sent = capture_notes(monkeypatch)
    notices_to_phone()      # 기록 갈래 종류의 발송을 잰다(#20415 판 2 — 공장값 알림함만)
    monkeypatch.setenv("WATCHDOG_CLAUDE_SESSIONS", os.path.join(__file__, "registry"))  # 폴더 아님 = 못 읽음(없음은 빈 목록, #20089)
    iid = tracker.create(conn, "이슈", body="본문", size="M")
    line = issues._auto_launch(conn, iid, {})
    assert line.startswith("launch-blocked") and "레지스트리" in line
    assert any("[재발사 차단]" in e["text"] for e in tracker.logs(conn, iid))
    assert len(sent) == 1


def test_unsavable_value_is_refused_in_place_and_keeps_the_input(conn):
    """저장소가 거절하는 값(기술지원 주소의 꼴, 모르는 상태)은 말없이 돌려보내지 않고 까닭과 친 글을 그린다 — 브리프도 안 바뀐다."""
    pid = tracker.project_create(conn, "pj-url", "이름")
    good = dict(token="T", name="새 이름", app_id="", brief="새 브리프", note="메모")
    for bad, why in ((dict(state="active", support_url="ftp://x/1"), "기술지원"), (dict(state="없는상태", support_url=""), "상태")):
        code, page, loc = projects.handle_edit("pj-url", _form(**good, **bad))
        assert (code, loc) == (200, "") and why in page and "저장하지 못했다" in page
        assert "새 브리프" in page and 'value="새 이름"' in page and 'value="메모"' in page and "data-draft-redrawn" in page
        assert ui.hidden("token", "T") in page
        row = tracker.project_get(conn, "pj-url")
        assert row["name"] == "이름" and not row["brief"]
    assert tracker.project_revs(conn, pid) == []
