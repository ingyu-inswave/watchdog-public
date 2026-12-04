"""gcal_core(순수 로직) 테스트 — 구글 API 없이 판정만 검증한다.

gcal_core 는 google 플러그인의 gapi 디렉터리에 살지만(런타임이 google venv) 로직은 구글
의존이 없어 시스템 python 으로 여기(왓치독 스위트)에서 돈다. test_gtasks_core
와 같은 자리다.

**경로는 `~` 가 아니라 이 파일 기준으로 푼다.** test_gtasks_core 처럼
`expanduser("~/.claude/tools/gmail")` 로 박으면 워크트리에서 돌려도 **메인
체크아웃의 코드**를 재게 되어, 워크트리에서 고친 것이 안 잡히고 초록만 뜬다.
"""
import os
import sys

_GAPI = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "gapi"))
sys.path.insert(0, _GAPI)
import gcal_core as core  # noqa: E402

GCAL_PY = os.path.join(_GAPI, "gcal.py")

APP = "https://www.googleapis.com/auth/calendar.app.created"
RO = "https://www.googleapis.com/auth/calendar.readonly"
EV = "https://www.googleapis.com/auth/calendar.events"


def test_app_created_is_required():
    """전용 캘린더를 만들고 그 안의 일정을 고치려면 app.created 가 필요하다."""
    assert APP in core.SCOPES


def test_missing_scopes_reports_the_gap():
    assert core.missing_scopes([RO, EV]) == [APP]


def test_missing_scopes_empty_when_all_granted():
    assert core.missing_scopes(list(core.SCOPES)) == []


def test_missing_scopes_treats_none_as_nothing_granted():
    """토큰 파일에 scopes 키가 없을 수 있다 — 전부 없는 것으로 본다."""
    assert set(core.missing_scopes(None)) == set(core.SCOPES)


def test_scope_help_names_the_command_to_run():
    """사람이 무엇을 해야 하는지 문장에 있어야 한다 — 없으면 게이트가 벽이다."""
    msg = core.scope_help([APP])
    assert "gcal.py auth" in msg
    # config 없이 도는 자리라 경로는 제 옆 gcal.py 의 절대경로다(이슈 #1052 판 C)
    assert f" {os.path.join(_GAPI, 'gcal.py')} auth" in msg
    assert APP in msg


def test_scopes_tuple_is_the_only_source():
    """gcal.py 가 제 SCOPES 리스트를 따로 들면 둘이 갈린다 — 소스에서 막는다."""
    import re
    src = open(GCAL_PY, encoding="utf-8").read()
    assert not re.search(r'"https://www\.googleapis\.com/auth/calendar', src), \
        "gcal.py 가 scope 를 직접 나열한다 — gcal_core.SCOPES 를 써라"
    assert "gcal_core" in src, "gcal.py 가 gcal_core 를 안 쓴다"


def test_gcal_gate_exits_on_missing_scope():
    """권한 부족을 조용히 넘기면 안 된다 — 종료코드 2 로 멈춰야 한다."""
    src = open(GCAL_PY, encoding="utf-8").read()
    assert "missing_scopes(" in src, "gcal.py 가 부여 여부를 안 묻는다"
    assert "sys.exit(2)" in src, "권한 부족에서 멈추지 않는다"


def _func_body(src, name):
    """함수 하나의 **코드만** 낸다 — 독스트링·주석은 뺀다.

    문자열 자르기로 하면 그물이 설명 문장을 코드로 오인한다: "옛 구현은
    get_credentials() 만 불렀다" 라고 *적어 둔* 독스트링이 "아직 
    get_credentials 를 쓰고 있다" 로 읽혀 초록이어야 할 것이 빨강이 됐다
    (2026-08-24 실측). ast 는 gcal.py 를 실행하지 않으므로 구글 라이브러리가
    없는 이 스위트에서도 안전하다."""
    import ast
    for node in ast.walk(ast.parse(src)):
        if isinstance(node, ast.FunctionDef) and node.name == name:
            body = node.body
            if (body and isinstance(body[0], ast.Expr)
                    and isinstance(getattr(body[0].value, "value", None), str)):
                body = body[1:]
            return "\n".join(ast.get_source_segment(src, n) or "" for n in body)
    raise AssertionError(f"{name} 이 없다")


def test_auth_forces_new_consent():
    """`auth` 는 **항상 새로 동의를 받아야** 한다.

    옛 구현은 get_credentials() 만 불렀는데, 그 함수는 토큰이 아직 안
    만료됐으면 흐름을 안 돌리고 그대로 돌려준다. 그래서 scope 를 늘린 뒤
    auth 를 쳐도 브라우저가 안 뜨는데 "인증 완료" 가 찍혔다 — 2026-08-24
    실측으로 사용자가 두 번 헛돌았다. 재동의가 이 명령의 존재 이유다.
    """
    body = _func_body(open(GCAL_PY, encoding="utf-8").read(), "cmd_auth")
    assert "InstalledAppFlow" in body or "_run_consent" in body, \
        "cmd_auth 가 동의 흐름을 직접 돌리지 않는다 — 유효한 토큰이 있으면 no-op 이 된다"
    assert "get_credentials()" not in body, \
        "cmd_auth 가 get_credentials 에 기대면 토큰이 유효할 때 아무 일도 안 한다"


def test_auth_reports_granted_scopes():
    """무엇이 부여됐는지 눈으로 확인할 수 있어야 한다 — '인증 완료' 한 줄은
    방금 그 거짓 성공과 구분이 안 된다."""
    body = _func_body(open(GCAL_PY, encoding="utf-8").read(), "cmd_auth")
    assert "scopes" in body, "부여된 scope 를 안 보여준다"


# ---- 브라우저 없는 자리에서의 동의 ----

def test_auth_port_is_fixed_without_browser():
    """터널 대상이라 고정이어야 한다 — 매번 바뀌면 터널을 못 판다."""
    assert core.pick_auth_port(None, has_browser=False) == core.DEFAULT_AUTH_PORT


def test_auth_port_is_ephemeral_with_browser():
    """브라우저가 있으면 빈 포트 아무거나 쓴다(충돌 회피)."""
    assert core.pick_auth_port(None, has_browser=True) == 0


def test_auth_port_env_wins_either_way():
    assert core.pick_auth_port("5555", has_browser=True) == 5555
    assert core.pick_auth_port("5555", has_browser=False) == 5555


def test_auth_port_ignores_garbage_env():
    """숫자가 아니면 조용히 0 이 되면 안 된다 — 브라우저 없는 자리에선
    고정값으로 떨어져야 터널이 산다."""
    assert core.pick_auth_port("포트", has_browser=False) == core.DEFAULT_AUTH_PORT


def test_headless_hint_tells_the_tunnel_first():
    """URL 만 주면 마지막 단계에서 조용히 실패한다 — 터널을 먼저 말해야 한다."""
    msg = core.headless_auth_hint(9876, "devbox")      # 호스트는 부르는 쪽이 넘긴다(기본값 없음, 이슈 #1051)
    assert "ssh -N -L 9876:localhost:9876 devbox" in msg
    assert msg.index("ssh -N -L") < msg.index("URL")


def test_gcal_exposes_calendars_subcommand():
    """전용 캘린더를 만드는 경로가 CLI 에 있어야 한다.

    **파서 조립은 독립 리뷰 C1 이후 `gcal_core.build_parser()` 에 산다**
    (`gcal.py:main()` 에서 뺐다 — 구글 의존이 없어야 이 시스템 python3
    스위트에서 import 된다). 그래서 여기는 `gcal.py` 소스 문자열이 아니라
    실제 조립된 파서로 잰다 — 문자열 grep 은 파서가 어느 파일에 있든
    상관없이 "커맨드가 실제로 파싱되는가"를 더 정확히 본다."""
    ns = core.build_parser().parse_args(["calendars", "list"])
    assert ns.command == "calendars" and ns.sub == "list"
    src = open(GCAL_PY, encoding="utf-8").read()
    assert "def cmd_calendars(" in src


def test_calendars_create_sets_timezone():
    """시간대를 안 주면 구글 계정 기본을 따르는데, 그게 KST 가 아니면 종일
    일정의 날짜가 하루 밀린다. 만들 때 못박는다."""
    src = open(GCAL_PY, encoding="utf-8").read()
    body = _func_body(src, "cmd_calendars")
    assert "Asia/Seoul" in body


def test_calendars_is_dispatched():
    """파서에만 있고 cmd_map 에 없으면 도움말만 뜨고 조용히 아무 일도 안 한다."""
    src = open(GCAL_PY, encoding="utf-8").read()
    assert '"calendars": cmd_calendars,' in src


# ---- 소유권과 미러 레코드 ----

def _gev(**kw):
    ev = {"id": "e1", "summary": "회의",
          "start": {"dateTime": "2026-08-24T14:00:00+09:00"},
          "end": {"dateTime": "2026-08-24T15:00:00+09:00"},
          "etag": '"abc"'}
    ev.update(kw)
    return ev


def test_to_record_keeps_times_and_marks_not_allday():
    r = core.to_record(_gev(), "cal-1")
    assert r["id"] == "e1" and r["cal_id"] == "cal-1" and r["title"] == "회의"
    assert r["start_at"] == "2026-08-24T14:00:00+09:00"
    assert r["end_at"] == "2026-08-24T15:00:00+09:00"
    assert r["allday"] == 0


def test_to_record_detects_allday_by_date_key():
    """종일은 dateTime 이 아니라 date 로 온다 — 놓치면 종일 일정이 자정 0분
    블록으로 그려진다."""
    r = core.to_record(_gev(start={"date": "2026-08-24"},
                            end={"date": "2026-08-25"}), "cal-1")
    assert r["allday"] == 1
    assert r["start_at"] == "2026-08-24" and r["end_at"] == "2026-08-25"


def test_to_record_title_defaults_when_summary_missing():
    """제목 없는 일정이 실제로 온다 — KeyError 로 동기화 한 사이클이 통째로
    죽으면 안 된다."""
    ev = _gev(); del ev["summary"]
    assert core.to_record(ev, "cal-1")["title"] == "(제목 없음)"


def test_owned_is_read_from_google_not_guessed():
    """소유권은 **구글 쪽 사실**이어야 한다 — 로컬 추측으로 정하면 남의 일정을
    우리 것으로 오인해 지운다."""
    assert core.owned_of(_gev()) is False
    mine = _gev(extendedProperties={"private": {core.ESQ_MARK: "1"}})
    assert core.owned_of(mine) is True
    assert core.to_record(mine, "cal-1")["owned"] == 1


def test_owned_survives_missing_extended_properties():
    assert core.owned_of({"id": "x"}) is False


def test_to_record_carries_issue_id_when_marked():
    mine = _gev(extendedProperties={"private": {core.ESQ_MARK: "1",
                                                core.ESQ_ISSUE: "42"}})
    assert core.to_record(mine, "cal-1")["issue_id"] == 42


def test_to_record_issue_id_is_none_when_unparsable():
    mine = _gev(extendedProperties={"private": {core.ESQ_MARK: "1",
                                                core.ESQ_ISSUE: "쓰레기"}})
    assert core.to_record(mine, "cal-1")["issue_id"] is None


def test_to_record_survives_missing_start_end():
    """취소된 일정은 start/end 가 없이 오기도 한다 — 사이클을 죽이지 마라."""
    r = core.to_record({"id": "x"}, "cal-1")
    assert r["start_at"] == "" and r["end_at"] == ""


def test_gcal_has_update_and_marks_ownership():
    src = open(GCAL_PY, encoding="utf-8").read()
    assert "def cmd_update(" in src, "옮길 수단이 없다"
    assert '"update": cmd_update,' in src, "cmd_map 에 없다"
    create = _func_body(src, "cmd_create")
    assert "extendedProperties" in create, "만들 때 소유권 표식을 안 심는다"
