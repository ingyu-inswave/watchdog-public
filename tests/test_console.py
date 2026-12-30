import gc, inspect, os, re, shlex, sys, threading, weakref
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import pytest
import console
import dispatch
import plugin_registry
from helpers import _REAL_TMUX_SESSIONS, fake_infra, fake_ops
import tracker
import ui


def _dash_snap():
    return {"ts": 1781478000, "checks": [
        {"name": "wg_tunnel", "ok": False, "severity": "urgent", "detail": "handshake 6m"},
        {"name": "disk", "ok": True, "severity": "info", "detail": "42%"}]}


def test_render_dashboard(monkeypatch):
    fake_infra(monkeypatch)   # 현황 제공자 대역 — 관제소 레인엔 개인 home 이 없다
    h = console.render_dashboard(_dash_snap())
    assert "wg_tunnel" in h and "disk" in h
    assert "handshake 6m" in h and "42%" in h
    assert "<meta http-equiv" in h.lower()


def test_render_dashboard_marks_failure_visually_and_in_words(monkeypatch):
    """실패 점검은 색 클래스와 **글자** 양쪽으로 구분돼야 한다.

    색만으로 말하면 야간 화면·흑백 캡처·색맹에서 읽히지 않는다. 그리고 실패가
    0건일 때와 있을 때의 머리말이 서로 달라야 한 눈에 갈린다."""
    fake_infra(monkeypatch)   # 현황 제공자 대역 — 관제소 레인엔 개인 home 이 없다
    bad = console.render_dashboard(_dash_snap())
    assert "실패" in bad and 'class="kr bad"' in bad
    ok_snap = {"ts": 1781478000, "checks": [
        {"name": "disk", "ok": True, "severity": "info", "detail": "42%"}]}
    good = console.render_dashboard(ok_snap)
    assert 'class="kr bad"' not in good
    assert "모두 정상" in good and "모두 정상" not in bad


def test_render_dashboard_empty(monkeypatch):
    fake_infra(monkeypatch)   # 현황 제공자 대역 — 관제소 레인엔 개인 home 이 없다
    assert "snapshot" in console.render_dashboard(None).lower()

def test_parse_post_length_rejects_oversize_without_truncation():
    # 64KB 초과는 잘라 읽지 않고 413 — 잘라 저장하면 말없는 절단이 된다(ESQD-141).
    assert console.parse_post_length(str(console.MAX_POST_BYTES)) == (console.MAX_POST_BYTES, False)
    assert console.parse_post_length(str(console.MAX_POST_BYTES + 1)) == (console.MAX_POST_BYTES + 1, True)
    assert console.parse_post_length("-5") == (0, False)   # 음수 → read(-1) EOF 블로킹 방지
    assert console.parse_post_length(None) == (0, False)
    assert console.parse_post_length("abc") == (0, False)


def test_hub_tiles_follow_subnav_order_and_keep_ttyd(monkeypatch):
    """타일과 하단 탭이 같은 목적지를 **두 목록**에 따로 나열하면 순서가 갈려
    손가락 기억이 어긋난다(ESQD-141). 2026-08-11 엔 내부 링크를 아예 뺐고,
    이슈 #240 E3-7 은 `ui.NAV`·`ui.SUBNAV` 를 순회해 만드는 형태로 되살렸다 —
    목록이 하나라 갈릴 수 없다. 순서 그 자체는 test_issue240_ux_alpha 가 잰다.

    **모집단은 `ui.GROUP` 이다** — 타일·드로어·등재표가 전부 `drawer_items()`
    하나를 돌므로(이슈 #412) GROUP 의 키와 타일의 링크가 같은 집합이어야 한다.
    한때 `/dev` 가 GROUP 에만 있고 타일엔 없어 이 단언이 빨갰다 — 답은 모집단을
    좁히는 게 아니라 타일이 같은 목록을 돌게 하는 것이었다."""
    monkeypatch.setattr(ui, "_APP_PHONE", True)  # 「폰 녹음」 칸은 이은 폰이 있을 때만 선다(이슈 #20594) — 전 화면이 다 서는 꼴로 잰다
    tiles = console.all_screens_fold()           # 현황 맨 아래 접힌 「모든 화면」(이슈 #2350)
    assert len(ui.GROUP) > 20                    # 모집단이 비면 이 단언은 공허하다
    for path in ui.GROUP:
        if path in ("/projects", "/usage", "/customers"):      # 메뉴 칸 없는 화면(이슈 #2348 판 2, test_menu_absorb · #20436 · #20796)
            continue
        assert f'href="{path}"' in tiles, path
    # 외부(ttyd) 진입 타일은 home 플러그인 조각이다(이슈 #1051) — home tests 가 잰다.


def test_every_page_is_reachable_from_nav_or_subnav():
    """타일에서 내부 링크를 뺀 대가로, 모든 내부 화면이 탭·서브탭 어딘가에 있어야
    한다. 하나라도 빠지면 그 화면은 주소를 아는 사람만 가는 유령이 된다.

    `/work`·`/ai`·`/relay`·`/sessions`·`/claude-run`·`/verdict` 는 의도적으로
    뺐다(흡수·접기) — 여기 없어야 정상이라 목록에서 지웠다. **접힌 화면이
    등재돼 있지 않은지도 함께 본다** — 목록에서 지우는 것만으로는 되살아난
    등재를 못 잡고, 그러면 눌러서 302 를 맞는 탭이 생긴다."""
    reachable = {p for p, _, _ in ui.NAV}
    reachable |= {p for items in ui.SUBNAV.values() for p, _l, _ic in items}
    for path in ("/issues", "/meetings", "/inbox", "/assist", "/infra"):
        assert path in reachable, path
    assert "/" not in reachable      # 「지금」은 이슈로 합쳐 메뉴에서 빠졌다 — `/` 는 첫 화면으로 302 하는 들머리다(#20145 판 2)
    assert not (reachable & set(console.ABSORBED)), "접힌 화면이 내비에 있다"


def test_sessions_cmd_quotes_pipes_for_remote_shell():
    # ssh 는 argv 를 공백 join 해 원격 셸에 넘긴다 — `|` 가 인용 없이 나가면 원격에서
    # 파이프가 되어 목록이 항상 비었다(2026-08-08 실측). 포맷 인자는 인용된 한 덩어리여야 한다.
    fmt = console.sessions_cmd()[-1]
    assert "|" in fmt
    assert shlex.split(fmt) == ["#{session_name}|#{session_created}|#{session_attached}"]


def test_parse_tmux_ls_keeps_all_sessions():
    # subexec 필터는 2026-08-10 폐지 — url-arg 로 연 세션이 목록에 안 보이면
    # '실패했나' 싶어진다. 그룹 구분은 렌더 몫.
    raw = "subexec-5-fix|1781478154|0\nother-session|1781470000|1\nsubexec-6-run|1781479000|0"
    rows = console.parse_tmux_ls(raw)
    assert [r["name"] for r in rows] == ["subexec-5-fix", "other-session", "subexec-6-run"]
    assert rows[0]["attached"] is False
    assert rows[1]["attached"] is True


def _agent(bg_id="0a1b2c3d", state="done", name="i1x1 제목"):
    return {"id": bg_id, "sid": f"{bg_id}-x", "name": name, "kind": "background",
            "cwd": "/srv/u/git/EdgeSquare", "state": state,
            "status": "idle" if state != "working" else "busy"}


def test_cleanup_spares_unknown_states(monkeypatch):
    """모르는 상태는 '끝난 것'이 아니다. parse_agents 가 형식 변화에 관대해
    state 를 ''로 채우는데, 정리가 블랙리스트면 그 관용이 곱해져 **일하는
    세션을 쓸어간다**(리뷰 I3)."""
    rows = {}
    for i, st in enumerate(("", "starting", "resuming")):
        a = _agent(f"{i}{i}{i}{i}{i}{i}{i}{i}", state=st)
        rows[a["id"]] = a
    monkeypatch.setattr(console, "live_agents", lambda force=False: rows)
    stopped = []
    monkeypatch.setattr(dispatch, "stop_session",
                        lambda bid: (stopped.append(bid), (True, "stopped"))[1])
    assert console._finished(rows) == []
    console.handle_sessions_cleanup({})
    assert stopped == []


def test_cleanup_and_stop_spare_interactive_sessions(monkeypatch):
    """대화형 세션(지금은 `parse_agents` 게이트에서 버려져 화면에 닿지 않지만,
    그 게이트를 완화하면 닿는다 — claude_run.agents_argv 트립와이어)은 사람이
    터미널에서 쓰고 있는 것이다 — 일괄 정리에도,
    폼으로 직접 찍어도 꺼지면 안 된다."""
    inter = _agent("44444444", state="done")
    inter["kind"] = "interactive"
    rows = {inter["id"]: inter}
    monkeypatch.setattr(console, "live_agents", lambda force=False: rows)
    stopped = []
    monkeypatch.setattr(dispatch, "stop_session",
                        lambda bid: (stopped.append(bid), (True, "stopped"))[1])
    console.handle_sessions_cleanup({})
    code, _body, loc = console.handle_sessions_stop({"bg_id": ["44444444"]})
    assert stopped == [] and code == 403 and loc == ""


def test_sessions_stop_rejects_bad_id(monkeypatch):
    """형식 검증이 첫 관문 — ssh 경계 너머로 임의 문자열을 보내지 않는다."""
    called = {"n": 0}
    monkeypatch.setattr(dispatch, "stop_session",
                        lambda *a: called.__setitem__("n", 1) or (True, ""))
    code, _body, loc = console.handle_sessions_stop({"bg_id": ["; rm -rf ~"]})
    assert code == 400 and loc == "" and called["n"] == 0


def test_sessions_stop_requires_live_membership(monkeypatch):
    """살아 있는 목록에 없는 id 는 실행하지 않는다 — 폼 조작으로 남의 세션을
    겨냥하는 표면을 여기서 닫는다."""
    called = {"n": 0}
    monkeypatch.setattr(console, "live_agents", lambda force=False: {})
    monkeypatch.setattr(dispatch, "stop_session",
                        lambda *a: called.__setitem__("n", 1) or (True, ""))
    code, body, loc = console.handle_sessions_stop({"bg_id": ["0a1b2c3d"]})
    assert code == 200 and loc == "" and called["n"] == 0 and "이미 끝난" in body


def test_sessions_stop_returns_to_the_rounds_list(monkeypatch):
    """종료 뒤 되돌아가는 곳은 세션별 목록이다 — 맨 `/sessions` 는 개인 모드에서 「대화」 보기다."""
    monkeypatch.setattr(console, "live_agents", lambda force=False: {"0a1b2c3d": _agent("0a1b2c3d", state="done")})
    monkeypatch.setattr(dispatch, "stop_session", lambda bid: (True, "stopped"))
    code, _body, loc = console.handle_sessions_stop({"bg_id": ["0a1b2c3d"]})
    assert code == 200 and loc == "/sessions?view=rounds"


def test_sessions_cleanup_spares_working_and_blocked(monkeypatch):
    """대상 판정은 화면 값이 아니라 **다시 물어본 목록**으로 한다 — 화면을 그린
    뒤 일을 다시 시작한 세션을 죽이면 안 된다. blocked 는 사람 차례라 끝난 게
    아니다."""
    rows = {a["id"]: a for a in (_agent("11111111", state="working"),
                                 _agent("22222222", state="blocked"),
                                 _agent("33333333", state="done"))}
    monkeypatch.setattr(console, "live_agents", lambda force=False: rows)
    stopped = []
    monkeypatch.setattr(dispatch, "stop_session",
                        lambda bid: (stopped.append(bid), (True, "stopped"))[1])
    code, _body, loc = console.handle_sessions_cleanup({})
    assert code == 200 and loc == "/sessions?view=rounds"
    assert stopped == ["33333333"]


# --- /sessions 타임라인 카드 (스펙 2026-08-17 C) ---

def _conn():
    # 프로젝트 관례(test_fragments.py 등) — autouse _isolate_tracker_db 픽스처가
    # tracker.DB_PATH 를 임시화하므로 인자 없이 연다.
    return tracker.connect()


def test_render_feed_card():
    evs = [
        {"id": 2, "at": "2026-08-17T10:05:00", "kind": "close",
         "issue_id": 7, "bg_id": "", "detail": ""},
        {"id": 1, "at": "2026-08-17T10:00:00", "kind": "launch",
         "issue_id": 7, "bg_id": "abcd1234", "detail": "i7x1"},
    ]
    html = console.render_feed_card(evs, {7: "작업"}, all_shown=False)
    assert "타임라인" in html
    assert "닫힘" in html and "발사" in html and "abcd1234" in html
    assert 'href="/issues/7"' in html
    assert "feed=all" in html                      # 더보기 링크
    assert html.index("닫힘") < html.index("발사")  # 최신이 위


def test_render_feed_card_empty():
    assert console.render_feed_card([], {}, all_shown=False) == ""


def test_render_feed_card_deleted_issue():
    evs = [{"id": 1, "at": "2026-08-17T10:00:00", "kind": "close",
            "issue_id": 99, "bg_id": "", "detail": ""}]
    html = console.render_feed_card(evs, {}, all_shown=True)
    assert "#99(삭제됨)" in html and "feed=all" not in html


def test_cleanup_records_event(monkeypatch):
    """정리 성공이 cleanup 이벤트를 남긴다 — live_agents·stop 은 가짜로."""
    conn = _conn()
    monkeypatch.setattr(console, "live_agents", lambda force=False: {
        "dead0001": {"id": "dead0001", "state": "done", "name": "x",
                     "kind": "background"}})
    monkeypatch.setattr(dispatch, "stop_session", lambda b: (True, "stopped"))
    code, _body, loc = console.handle_sessions_cleanup({})
    assert code == 200 and loc == "/sessions?view=rounds"
    evs = tracker.events(conn, kinds=("cleanup",))
    assert len(evs) == 1 and "dead0001" in evs[0]["detail"]


def test_cleanup_survives_event_write_failure(monkeypatch):
    """이벤트 기록이 죽어도 정리는 성공으로 끝난다 — 세션은 이미 죽었는데 화면에
    '정리 실패'가 뜨면 사람이 다시 누른다(없는 세션을 또 끄러 간다)."""
    monkeypatch.setattr(console, "live_agents", lambda force=False: {
        "dead0001": {"id": "dead0001", "state": "done", "name": "x",
                     "kind": "background"}})
    monkeypatch.setattr(dispatch, "stop_session", lambda b: (True, "stopped"))
    monkeypatch.setattr(tracker, "connect",
                        lambda *a, **k: (_ for _ in ()).throw(
                            RuntimeError("db 잠김")))
    code, body, loc = console.handle_sessions_cleanup({})
    # loc 이 있으면 라우터가 302 로 보낸다(code 는 안 쓰인다) = 성공 경로
    assert loc == "/sessions?view=rounds" and code == 200
    assert body == ""                             # 실패 문구 페이지가 아니다


def test_cleanup_records_no_event_when_nothing_stopped(monkeypatch):
    """정리 대상이 없으면(=stopped==0) 이벤트를 안 남긴다 — 소음 회피."""
    conn = _conn()
    monkeypatch.setattr(console, "live_agents", lambda force=False: {})
    console.handle_sessions_cleanup({})
    assert tracker.events(conn, kinds=("cleanup",)) == []


def test_session_mutating_routes_invalidate_the_agents_cache():
    """발사·종료 라우트가 캐시를 비우지 않으면, 방금 바꾼 것이 8초 동안 화면에
    안 나타난다 — 발사 직후 상세가 '종료됨'을 보여 주고 사람은 재발사한다.

    `invalidate_agents()` 를 지워도 단위 테스트는 전부 초록이었다(변이로 실증) —
    호출 자체가 단언 대상인 적이 없었기 때문이다. 배선을 소스에서 강제한다."""
    src = open(os.path.join(os.path.dirname(os.path.dirname(
        os.path.abspath(__file__))), "console.py"), encoding="utf-8").read()
    body = src.split("def do_POST", 1)[1]
    for marker in ("issues.handle_session_launch", "issues.handle_session_kill"):
        blk = body.split(marker, 1)[1][:400]
        assert "invalidate_agents()" in blk, f"{marker} 뒤에 캐시 무효화가 없다"


def test_invalidate_wins_over_inflight_refill(monkeypatch):
    """조회는 락 밖에서 돈다 — 그 사이 들어온 무효화를 무시하고 결과를 쓰면
    **무효화가 되메움에 덮인다**(cache.py 의 _GEN 이 막는 것과 같은 경합).
    발사 직후 화면이 발사 *전* 스냅샷을 보고 '종료됨'을 붙이던 자리다."""
    console.invalidate_agents()

    def slow_agents():
        console.invalidate_agents()          # 조회 도중 발사가 끼어든 상황
        return []                            # 발사 전 스냅샷(빈 목록)

    monkeypatch.setattr(dispatch, "agents", slow_agents)
    console.live_agents()                    # 낡은 결과 — 캐시에 남으면 안 된다
    monkeypatch.setattr(dispatch, "agents",
                        lambda: [{"id": "0a1b2c3d", "sid": "", "name": "",
                                  "kind": "background", "cwd": "",
                                  "state": "working", "status": "busy"}])
    assert "0a1b2c3d" in console.live_agents()   # 되메움에 덮였다면 여기서 빈다
    console.invalidate_agents()


def test_live_agents_cache_and_invalidate(monkeypatch):
    """8초 캐시가 목적이지만, 발사·종료 직후엔 반드시 다시 물어봐야 한다 —
    캐시가 방금 띄운 세션을 가리면 사람이 한 번 더 발사한다."""
    calls = {"n": 0}

    def fake_agents():
        calls["n"] += 1
        return [{"id": "0a1b2c3d", "sid": "", "name": "", "kind": "",
                 "cwd": "", "state": "working", "status": "busy"}]

    monkeypatch.setattr(dispatch, "agents", fake_agents)
    console.invalidate_agents()
    console.live_agents()
    console.live_agents()
    assert calls["n"] == 1                    # 두 번째는 캐시
    console.live_agents(force=True)
    assert calls["n"] == 2                    # force 는 캐시를 건너뛴다
    console.invalidate_agents()
    console.live_agents()
    assert calls["n"] == 3
    console.invalidate_agents()               # 다른 테스트로 캐시를 흘리지 않는다


class _Body:
    """요청 하나가 쥔 본문 대역 — 약한 참조로 풀렸는지 본다."""


@pytest.fixture()
def _agents_always_fail(monkeypatch):
    """조회가 늘 실패하는 콘솔(이슈 #20712). `calls` 는 실제로 물은 횟수, `clock` 은 콘솔이 보는 시각."""
    st = {"calls": 0, "clock": 1000.0}

    def fail():
        st["calls"] += 1
        raise RuntimeError(f"agents 조회 실패(rc=1): {st['calls']}")

    monkeypatch.setattr(dispatch, "agents", fail)
    monkeypatch.setattr(console.time, "time", lambda: st["clock"])
    console.invalidate_agents()
    yield st
    console.invalidate_agents()


def _failing_request(refs):
    """화면 요청 하나 — 본문을 지역 변수로 쥔 채 `live_agents` 의 실패를 받는다. 사유 글을 돌려준다."""
    body = _Body()
    refs.append(weakref.ref(body))
    try:
        console.live_agents()
    except Exception as e:  # noqa: BLE001
        return str(e)
    raise AssertionError("실패가 예외로 올라오지 않았다")


def test_live_agents_failure_inside_window_keeps_no_request(_agents_always_fail):
    """2초 창 안에서 되풀이해 던져도 앞 요청의 프레임이 남지 않는다 — 같은 예외 객체를 다시 던지면
    traceback 이 이어 붙어 요청마다 본문이 쌓였다(이슈 #20712)."""
    refs = []
    said = {_failing_request(refs) for _ in range(5)}
    assert _agents_always_fail["calls"] == 1                    # 창 안에서는 다시 묻지 않는다
    assert said == {"agents 조회 실패(rc=1): 1"}                # 사유 글은 처음 그대로다
    gc.collect()
    assert [r() for r in refs] == [None] * 5


def test_live_agents_failure_across_windows_keeps_no_chain(_agents_always_fail):
    """창을 넘겨 새로 실패할 때마다 앞 실패를 쥔 사슬이 길어지지 않는다(이슈 #20712)."""
    refs = []
    for n in range(1, 6):
        assert _failing_request(refs) == f"agents 조회 실패(rc=1): {n}"
        _agents_always_fail["clock"] += console._AGENTS_ERR_TTL + 0.1
    assert _agents_always_fail["calls"] == 5                    # 창이 지나면 다시 묻는다
    gc.collect()
    assert [r() for r in refs] == [None] * 5


def test_live_agents_failure_force_invalidate_and_wordless_reason(_agents_always_fail, monkeypatch):
    """`force` 와 무효화는 실패 기억을 건너뛰고, 글 없는 예외는 창 안에서도 종류 이름으로 읽힌다."""
    st = _agents_always_fail
    _failing_request([])
    with pytest.raises(RuntimeError):
        console.live_agents(force=True)
    assert st["calls"] == 2
    console.invalidate_agents()
    _failing_request([])
    assert st["calls"] == 3

    def silent():
        raise TimeoutError()

    monkeypatch.setattr(dispatch, "agents", silent)
    console.invalidate_agents()
    assert [console._agents_or_none() for _ in range(2)] == [(None, "TimeoutError")] * 2


# --- list_sessions: ssh 전송 실패와 tmux 빈 결과 구분 (2R finding 2) ---
# ssh 실패(rc=255)가 빈 stdout 을 내면 parse_tmux_ls 가 그대로 []를 돌려주고,
# 그러면 살아 있는 세션도 alive=set() 에 안 걸려 "종료됨" 뱃지로 뜬다 — 긍정
# 오류(RelayUnreachable 사고와 같은 계열). tmux 자체의 "no server running"은
# rc=1 + 빈 stdout 인데 이건 진짜 빈 결과라 예외로 올리면 안 된다. 계약:
# list_sessions 는 rc==255 일 때만 예외를 던진다.

def test_list_sessions_ssh_failure_raises_instead_of_silently_empty(monkeypatch):
    def fake_run(*a, **kw):
        return console.subprocess.CompletedProcess(
            args=console.sessions_cmd(), returncode=255, stdout="",
            stderr="ssh: connect to host esq-tower port 22: Connection timed out")
    monkeypatch.setattr(console.subprocess, "run", fake_run)
    with pytest.raises(RuntimeError):
        console.list_sessions()


def test_list_sessions_tmux_no_server_running_is_legitimate_empty(monkeypatch):
    def fake_run(*a, **kw):
        return console.subprocess.CompletedProcess(
            args=console.sessions_cmd(), returncode=1, stdout="",
            stderr="no server running on /tmp/tmux-1000/default")
    # 본체는 dispatch 로 옮겼다(2026-08-24) — 계약은 그대로다
    monkeypatch.setattr(dispatch, "tmux_sessions", _REAL_TMUX_SESSIONS)
    monkeypatch.setattr(dispatch.subprocess, "run", fake_run)
    assert console.list_sessions() == []


def test_claude_run_rejects_bad_token(monkeypatch):
    called = {"n": 0}
    monkeypatch.setattr(dispatch, "run_claude", lambda *a: called.__setitem__("n", 1))
    monkeypatch.setattr(console, "_read_token", lambda: "REAL")
    code, body = console.handle_claude_run("WRONG", "do stuff")
    assert code == 403 and called["n"] == 0

def test_claude_run_runs_on_good_token(monkeypatch):
    monkeypatch.setattr(dispatch, "run_claude", lambda prompt, seq, **kw: ("subexec-9-x", 0, ""))
    monkeypatch.setattr(console, "_read_token", lambda: "REAL")
    code, body = console.handle_claude_run("REAL", "do stuff")
    assert code == 200 and "subexec-9-x" in body

def test_op_rejects_bad_token(monkeypatch):
    called = {"n": 0}
    monkeypatch.setattr(dispatch, "resolve", lambda *a: called.__setitem__("n", 1))
    monkeypatch.setattr(console, "_read_token", lambda: "REAL")
    code, body = console.handle_op("WRONG", "ntfy-restart", {}, False)
    assert code == 403 and called["n"] == 0


class _FakeTerminal:
    def __init__(self, base):
        self._base = base

    def base(self):
        return self._base


def test_hub_tiles_come_from_home_plugin(monkeypatch):
    """허브의 ttyd 「워크스페이스」 카드는 핵심이 아니라 조각 자리 `infra.hub` 에서 온다(이슈 #1051,
    결정 1049.11 — home 플러그인이 건다). 순서는 `infra.hub` → `infra.row` → 접힌 「모든 화면」이다(이슈 #2350 —
    화면 칩 묶음이 맨 위에서 맨 아래 접힘으로 갔다)."""
    monkeypatch.setitem(plugin_registry.FRAGMENTS, "infra.hub", [])
    bare = console.render_dashboard(None)
    assert "워크스페이스" not in bare and ":8098" not in bare
    monkeypatch.setitem(plugin_registry.FRAGMENTS, "infra.hub",
                        [("t", lambda: '<div class="card">조각-허브</div>')])
    monkeypatch.setitem(plugin_registry.FRAGMENTS, "infra.row",
                        [("t", lambda host: '<div class="card">조각-행</div>')])
    out = console.render_dashboard(None)
    assert out.index("조각-허브") < out.index("조각-행") < out.index('data-infra-fold="screens"')


def test_ttyd_base_reads_env_then_terminal_provider(monkeypatch):
    """`console.ttyd_base()` 는 env `WATCHDOG_TTYD_BASE` → 제공자 `terminal` 의 `base()` → 빈 값. 핵심 화면은 이 값을 더
    안 쓰지만(이슈 #2395) home 플러그인 계약이라 이름이 남는다."""
    monkeypatch.delenv("WATCHDOG_TTYD_BASE", raising=False)
    monkeypatch.setitem(plugin_registry.PROVIDERS, "terminal", _FakeTerminal("https://192.0.2.5"))
    assert console.ttyd_base() == "https://192.0.2.5"
    monkeypatch.setenv("WATCHDOG_TTYD_BASE", "https://192.0.2.6")
    assert console.ttyd_base() == "https://192.0.2.6"
    monkeypatch.delenv("WATCHDOG_TTYD_BASE", raising=False)
    monkeypatch.delitem(plugin_registry.PROVIDERS, "terminal", raising=False)
    assert console.ttyd_base() == ""


def test_agent_card_has_no_terminal_link_even_with_a_terminal_provider(monkeypatch):
    """세션 카드에 웹 터미널 링크가 없다(이슈 #2395) — 터미널 제공자가 있어도."""
    monkeypatch.setitem(plugin_registry.PROVIDERS, "terminal", _FakeTerminal("https://192.0.2.5"))
    a = {"id": "0a1b2c3d", "sid": "", "kind": "background", "name": "n", "state": "working",
         "cwd": "/x"}
    card = console._agent_card(a, "tok")
    assert "터미널" not in card and ":8098" not in card
    assert "0a1b2c3d" in card


def test_ai_sessions_never_exposed_on_8100():
    # AI 세션은 내부 /ai 페이지 — 8100 껍데기(agmon UI 노출)는 2026-08-10 은퇴.
    # 8100 링크가 되살아나면 mangru 를 다시 UI 로 노출한다는 뜻이라 여기서 잡는다.
    # /ai 는 이슈 #354 에서 내비 등재가 빠졌다(판정으로 흡수) — subnav() 는
    # 미등재 경로에 빈 문자열을 내므로 아래 검사는 그대로 유효하다(빈 문자열도
    # :8100 을 포함하지 않는다). "/ai 가 SUBNAV 에 있다"는 낡은 전제라 뺐다.
    assert ":8100" not in console.all_screens_fold()
    assert ":8100" not in ui.subnav("/ai")


def test_dashboard_includes_hub_tiles_even_without_snapshot():
    assert console.all_screens_fold() in console.render_dashboard(None)


def test_issue_path_id_parsing():
    """/issues/12/state 에서 12 를 뽑고, 숫자가 아니면 None(404 로 접는다)."""
    assert console.parse_issue_path("/issues/12") == (12, "")
    assert console.parse_issue_path("/issues/12/state") == (12, "state")
    assert console.parse_issue_path("/issues/12/delete") == (12, "delete")
    assert console.parse_issue_path("/issues/12/session") == (12, "session")
    assert console.parse_issue_path("/issues/abc") == (None, "")
    assert console.parse_issue_path("/issues/12/../etc") == (None, "")
    assert console.parse_issue_path("/issues/12/evil") == (None, "")
    assert console.parse_issue_path("/issues/12/state/x") == (None, "")
    assert console.parse_issue_path("/issues") == (None, "")
    assert console.parse_issue_path("/") == (None, "")


def test_issue_path_session_kill_parsing():
    """/issues/<id>/session/kill 은 4 세그먼트 특례 — Task 4(log)·Task 7
    (session) 과 같은 이유로 trailing slash 도 파싱돼야 catch-all 의 action
    분기 안전망이 handle_update 로 안 떨어진다(브리프 지시).

    `session/send`(tmux send-keys)는 2026-08-14 bg 전환으로 사라졌다 — 라우터가
    아직 받아 주면 죽은 핸들러로 떨어지므로 거부로 고정한다."""
    assert console.parse_issue_path("/issues/12/session/kill") == (12, "session/kill")
    assert console.parse_issue_path("/issues/12/session/kill/") == (12, "session/kill")
    assert console.parse_issue_path("/issues/12/session/send") == (None, "")
    # 임의 4세그먼트는 여전히 거부 — session/kill 만 특례다
    assert console.parse_issue_path("/issues/12/session/evil") == (None, "")
    assert console.parse_issue_path("/issues/12/state/send") == (None, "")
    assert console.parse_issue_path("/issues/12/session/kill/extra") == (None, "")


def test_root_is_now_and_infra_holds_dashboard():
    """루트는 첫 화면(지금 — 처음엔 오늘 화면이었다)이다 — 폰 바로가기가 가리키는 곳이 자주 여는 화면.
    인프라 현황은 /infra 로 이사했고 대시보드의 탭 강조도 함께 옮겨야 한다."""
    dash = console.render_dashboard(None)
    assert 'active="/infra"' not in dash          # 렌더 결과엔 속성이 아니라
    assert '<a href="/infra" class="on">' in dash  # 탭 강조로 나타난다


def test_issue_path_rejects_nonascii_digits_and_huge_numbers():
    """`'²'.isdigit()` 은 True 인데 `int('²')` 는 ValueError — 요청줄이 latin-1 로
    디코드되므로 바이트 0xB2 하나면 닿는다. 404 여야 할 입력이 500 이 되던 자리."""
    assert console.parse_issue_path("/issues/\xb2") == (None, "")
    assert console.parse_issue_path("/issues/\xb9") == (None, "")
    assert console.parse_issue_path("/issues/" + "9" * 4400) == (None, "")


def test_deploy_gate_checks_body_marker_not_just_status():
    """게이트가 상태코드만 재면 화면이 통째로 죽어도 통과한다 — 핸들러들이 예외를
    200 + '조회 실패' 페이지로 접기 때문이다(리뷰 I1)."""
    src = open(os.path.join(os.path.dirname(os.path.dirname(
        os.path.abspath(__file__))), "bin", "deploy-console")).read()
    # `/` 는 본문이 아니라 302 의 갈 곳을 잰다 — 첫 화면은 콘솔 코드(`ui.home_path`)에 묻는다(#20145 판 2)
    assert "ui.home_path()" in src and '[ "$loc" = "$base$home" ]' in src
    assert "<nav>" in src               # /infra 본문 마커
    assert "$base/infra" in src         # 도달 판정은 외부 의존 없는 화면으로


def _post_routes_with_token_check():
    """do_POST 소스에서 '토큰을 검사하는 경로' 목록을 뽑는다.

    라우팅이 Handler 메서드 안에 있어 함수 단위로 못 부르므로, 구조를 소스에서
    읽어 강제한다. 파괴적 라우트가 이 목록에서 빠지면 무토큰으로 실행된다."""
    src = open(os.path.join(os.path.dirname(os.path.dirname(
        os.path.abspath(__file__))), "console.py"), encoding="utf-8").read()
    body = src.split("def do_POST", 1)[1]
    blocks = re.split(r"\n            elif |\n            if ", body)
    out = set()
    for b in blocks:
        # 인증 표지는 두 가지다 — 폼 토큰(auth.form_ok)과 헤더 토큰
        # (auth.header_ok, CLI 전용 경로). 앞의 하나만 보면 헤더 경로가
        # 통째로 그물 밖에 남는다(리뷰 I4: close 라우트 인증을 지워도 초록이었다).
        if "form_ok" not in b and "header_ok" not in b:
            continue
        out.update(re.findall(r'u\.path (?:==|\.endswith\(|\.startswith\()\s*'
                              r'\(?"([^"]+)"', b))
        head = re.split(r"form_ok|header_ok", b)[0]
        out.update(re.findall(r'"(/[a-z/-]+)"', head))
        # `/issues/<id>/<동작>`(owner 등, 이슈 #200)은 `/issues/` 버킷의 공용
        # 토큰 검사(head)를 지난 **뒤** 동작 표(`issue_form_action`, 이슈 #737)가
        # 고른다 — `u.path` 리터럴이 없어 위 두 regex 어디에도 안 걸린다. 블록
        # 전체(b)에서 그 호출이 토큰 검사 **뒤**에 있는지 보고, 표의 동작을
        # 경로 틀로 더한다. 호출을 토큰 검사 앞으로 옮기거나 빼면 여기서 빠진다.
        call = b.find("issue_form_action(")
        tok = re.search(r"form_ok", b)
        if call >= 0 and tok and tok.start() < call:
            out.update(f"/issues/<id>/{a}"
                       for a in console.ISSUE_FORM_ACTIONS if a)
    # 라우트 표(이슈 #737)로 옮긴 경로는 소스 블록이 아니라 **행의 auth** 가 인증
    # 표지다 — header 는 표(`_run_post_route`)가 핸들러 앞에서 재고, field 는
    # 핸들러가 multipart 필드로 잰다. 행 이름이 곧 경로 틀(`/issues/<id>/close`)
    # 이다. 행의 auth 를 none 으로 바꾸면 아래 목록에서 빠져 여기서 선다. 표가
    # 실제로 재는지는 test_route_post_header_auth_runs_before_handler 가 잰다.
    for r in console.POST_ROUTES.routes():
        if r.auth != "none":
            out.add(r.label)
    return out


def test_route_post_header_auth_runs_before_handler():
    """표의 헤더 토큰 검사가 핸들러 **앞**에 있어야 한다 — 뒤에 두면 무토큰
    요청이 핸들러를 한 번 돌고 나서 403 을 받는다(이미 저질렀다). 옛 사슬에서
    라우트마다 재던 순서를 이제 이 한 자리가 진다."""
    src = inspect.getsource(console.Handler._run_post_route)
    i_tok = src.index("header_ok")
    i_call = src.index("self._route_fn(route)(u, length)")
    assert i_tok < i_call
    # 403 뒤에 핸들러로 떨어지지 않는다 — 검사 블록이 return 으로 끝난다.
    assert "return" in src[i_tok:i_call]


def test_every_destructive_post_route_checks_token():
    """CLAUDE.md 구속 규약: 모든 POST 는 auth.form_ok·auth.header_ok. 특히 외부 데이터를 되돌릴 수
    없게 지우는 라우트가 빠지면 무토큰 삭제가 된다(리뷰 2R I-5)."""
    guarded = _post_routes_with_token_check()
    # **정확 일치**로 본다. 부분일치를 허용하면 '/assist/event' 하나가
    # '/assist/event/delete' 까지 지켜주는 것처럼 보여, 삭제 라우트의 토큰
    # 검사를 통째로 지워도 초록이었다(2R I-5 변이 R3 로 실증).
    # 비서 POST 넷(`/assist/event`·`/assist/event/delete`·`/assist/mail-to-issue`·`/memo`)은 google
    # 플러그인 행이라 콘솔의 POST 어댑터가 토큰을 잰다 — 그물은 google `tests/test_today_plugin.py`(판 G).
    for path in ("/issues/new",
                 # 세션을 죽이는 라우트 3종(이슈 #25) — 무토큰이면 남의 세션을
                 # 끄거나, 이슈를 닫고 그 세션 정리까지 유발할 수 있다.
                 "/sessions/stop", "/sessions/cleanup", "/issues/<id>/close",
                 # 프로젝트(이슈 #26) — 폼 3종은 "/projects/new"+startswith 로,
                 # CLI raw 브리프는 술어(is_brief_upload)로 지켜진다.
                 "/projects/new", "/projects/<key>/brief",
                 # 커밋 기록(이슈 #139) — 무토큰이면 누구나 임의 이슈에 커밋
                 # 행과 로그 줄을 밀어 넣는다. append-only 라 지울 길도 없다.
                 "/issues/<id>/commits",
                 # 처리 주체 확정(이슈 #200) — 무토큰이면 남의 이슈를
                 # 임의로 위임 큐(owner='claude')에 넣거나 뺄 수 있다.
                 "/issues/<id>/owner"):
        assert path in guarded, \
            f"{path} 가 토큰 검사 블록에 없다 — guarded={sorted(guarded)}"


# 배포 게이트 마커가 실제 화면(홈·`/infra`)에 나오는지는 홈을 그리는 google 플러그인 tests 가 잰다
# (`plugins/google/tests/test_today_plugin.py::test_deploy_gate_markers_exist_in_rendered_pages`, 판 G).


def test_deploy_gate_fails_hard_on_5xx():
    """/ 가 5xx 인데 배포가 성공으로 끝나면 안 된다 — 이전 판은 `|| html=''` 로
    5xx 까지 경고로 강등했다(리뷰 2R I-4)."""
    src = open(os.path.join(os.path.dirname(os.path.dirname(
        os.path.abspath(__file__))), "bin", "deploy-console"),
        encoding="utf-8").read()
    assert "%{http_code}" in src          # 상태코드를 실제로 읽고
    assert 'case "$code" in' in src       # 코드별로 갈라
    assert "000)" in src                  # 시간 초과만 관용하고
    assert re.search(r'\*\)\s+echo "실패', src)   # 나머지는 실패


def test_deploy_gate_counts_the_shell_assets_instead_of_testing_non_emptiness():
    """**비었나가 아니라 몇 건을 확인했나.**

    `[ -n "$assets" ]` 는 공백만 있는 값을 통과시킨다(실측: `print("", "")` →
    `assets=" "` → `-n` 통과 → `for` 가 0회 → "배포 완료"). 오늘은 `_register_asset`
    이 언제나 `/assets/…` 를 내므로 닿지 않는 갈래지만, 세는 쪽이 비었는지 재는
    쪽보다 **언제나 강하다** — 0건 확인이 초록으로 나가는 길 자체가 닫힌다.

    기대치는 **URL 을 찍는 쪽에서 되읽는다**: 자산을 하나 더 외부화하고 여기를
    안 고치면 이 그물이 먼저 빨개진다(손으로 적은 숫자는 낡고, 낡은 게이트는
    곧 지워진다 — 이 블록 주석이 이미 든 논거다)."""
    src = open(os.path.join(os.path.dirname(os.path.dirname(
        os.path.abspath(__file__))), "bin", "deploy-console"),
        encoding="utf-8").read()
    # **주석은 뺀다** — 위 블록 주석이 `[ -n "$assets" ]` 를 *왜 버렸는지*
    # 설명하며 그 문자열을 그대로 인용한다(`_deploy_gate_markers` 와 같은 처방).
    src = "\n".join(l for l in src.splitlines()
                    if not l.lstrip().startswith("#"))
    m = re.search(r"assets=\"\$\(python3 -c '([^']+)'\)\"", src)
    assert m, "셸 자산 URL 을 읽는 줄의 형태가 바뀌었으면 이 그물도 같이 고쳐라"
    # 판 G 부터 기대 건수는 리터럴이 아니라 **같은 python 이 앞머리에 찍은 개수**다(플러그인
    # 스크립트 자산이 설치마다 다르다). 고정 셋(CSS·JS·manifest)은 그대로 다 묻는다.
    assert all(f"ui.{n}" in m.group(1)
               for n in ("SHELL_CSS_URL", "SHELL_JS_URL", "MANIFEST_URL"))
    assert '[ "$n" -eq "$want" ]' in src, \
        "게이트가 확인한 건수를 기대 건수와 맞추지 않는다 — 0건 확인이 초록으로 나간다"
    assert "[ -n \"$assets\" ]" not in src, "세는 검사가 있으면 -n 은 군더더기다"


def test_deploy_gate_counts_the_static_assets_too():
    """③(고정 자산)의 하한도 **코드에서 되읽는다**.

    ④ 는 URL 을 찍는 줄에서 기대치를 계산하는데 ③ 은 `-ge 4` 라는 리터럴이라,
    자산을 늘리고 하한을 안 올려도 아무 데도 안 걸렸다(독립 리뷰 실측: `-ge 0`
    으로 바꿔도 전체 초록). `-ge` 는 **관대하게 썩는다** — 자산이 8개가 되는 날
    4개를 잃어도 통과한다. 그래서 하한을 오늘의 목록 길이와 맞춰 둔다."""
    src = open(os.path.join(os.path.dirname(os.path.dirname(
        os.path.abspath(__file__))), "bin", "deploy-console"),
        encoding="utf-8").read()
    src = "\n".join(l for l in src.splitlines()
                    if not l.lstrip().startswith("#"))
    assert "print(*console.ASSET_STATIC)" in src, \
        "목록을 손으로 적으면 자산을 늘린 날 게이트가 낡는다"
    want = len(console.ASSET_STATIC)
    assert re.search(r'\[ "\$n" -ge %d \]' % want, src), \
        f"고정 자산이 {want}건인데 게이트 하한이 그 수가 아니다 — 늘렸으면 같이 올려라"


def _deploy_block(name):
    """`bin/deploy-console` 에서 `# >>> name` ~ `# <<< name` 사이를 뗀다
    (test_deploy_residue 의 `_block` 과 같은 표식 규약)."""
    lines = open(os.path.join(os.path.dirname(os.path.dirname(
        os.path.abspath(__file__))), "bin", "deploy-console"),
        encoding="utf-8").read().splitlines()
    begin = [i for i, s in enumerate(lines) if s.startswith(f"# >>> {name}")]
    end = [i for i, s in enumerate(lines) if s.startswith(f"# <<< {name}")]
    assert len(begin) == 1 and len(end) == 1 and begin[0] < end[0], \
        f"{name} 블록의 표식이 한 쌍이어야 테스트가 그 블록을 뗀다"
    return "\n".join(lines[begin[0] + 1:end[0]])


def _run_gate(block, fakes, tmp_path):
    """게이트 블록을 가짜 `curl`·`python3` 로 돌린다. `fakes` 는 셸 함수 본문 사전이다."""
    import subprocess
    script = ("set -euo pipefail\nbase=https://gate.test:1\n"
              f"tmp_body={str(tmp_path / 'body')!r}; : > \"$tmp_body\"\n"
              + fakes.pop("__pre", "") + "\n"
              + "".join(f"{n}() {{ {body}; }}\n" for n, body in fakes.items())
              + _deploy_block(block) + "\necho GATE-PASSED\n")
    return subprocess.run(["bash", "-c", script], capture_output=True, text=True,
                          timeout=30)


def _root_gate(tmp_path, answer, home="/issues"):
    """root-gate 를 가짜 `python3`(첫 화면 경로)·`curl`(`코드 redirect_url`)로 돌린다."""
    return _run_gate("root-gate", {"python3": f"printf '%s\\n' {shlex.quote(home)}",
                                   "curl": f"printf '%s' {shlex.quote(answer)}"}, tmp_path)


def test_deploy_root_gate_wants_redirect_to_the_first_screen(tmp_path):
    """`/` 는 늘 첫 화면으로 302 한다(#20145 판 2) — 기대 경로는 콘솔 코드(`ui.home_path`)에 묻는다. 그 경로로 가는 302 만
    통과하고, 다른 곳으로 가는 302·다른 3xx·200·5xx 는 실패다."""
    for home in ("/issues", "/merge"):
        r = _root_gate(tmp_path, f"302 https://gate.test:1{home}", home)
        assert r.returncode == 0 and "GATE-PASSED" in r.stdout, (home, r.stderr)
        assert f"확인: / → 첫 화면 {home}" in r.stdout
    for answer, home in (("302 https://gate.test:1/issues", "/merge"),      # 고른 첫 화면이 아닌 곳
                         ("302 https://gate.test:1/login", "/issues"),
                         ("301 https://gate.test:1/issues", "/issues"),
                         ("302 ", "/issues"), ("200 ", "/issues"), ("500 ", "/issues")):
        r = _root_gate(tmp_path, answer, home)
        assert r.returncode != 0 and "GATE-PASSED" not in r.stdout, (answer, home)
        assert "실패" in r.stderr, (answer, home)


def test_deploy_root_gate_fails_without_first_screen(tmp_path):
    """첫 화면 경로를 못 읽거나(파이썬 실패) 저장된 설정을 못 읽거나(`mymenu.warm` 거짓 → rc 3) 경로 꼴이 아니면 curl 전에
    실패다. 설정을 못 읽고 기본값 `/issues` 로 견주면 첫 화면을 고른 설치가 거짓 빨강으로 되돌려진다. `/` 는 제자리 고리다."""
    r = _run_gate("root-gate", {"python3": "return 1", "curl": "printf '302 https://gate.test:1/issues'"}, tmp_path)
    assert r.returncode != 0 and "첫 화면 경로(ui.home_path)를 못 읽었다" in r.stderr
    r = _run_gate("root-gate", {"python3": "return 3", "curl": "printf '302 https://gate.test:1/issues'"}, tmp_path)
    assert r.returncode != 0 and "첫 화면 설정을 못 읽었다" in r.stderr and "GATE-PASSED" not in r.stdout
    for home in ("issues", "/", ""):
        r = _root_gate(tmp_path, f"302 https://gate.test:1{home if home.startswith('/') else '/issues'}", home=home)
        assert r.returncode != 0 and "첫 화면 경로가 이상하다" in r.stderr, home


def test_deploy_reach_gate_waits_through_connection_refused(tmp_path):
    """재시작 직후 콘솔이 포트를 열기 전엔 curl 이 연결 거부(rc=7, -w 는 000)로 끝난다(#1561 — 143 은
    14초 넘게 거부였다). 게이트는 그동안 다시 묻고, 열리면 평소 판정을 탄다. 끝까지 거부면 **에러 줄을 찍고**
    rc=1 이다 — 옛 판은 `set -e` 아래 대입이 rc=7 을 받아 메시지 없이 죽었다."""
    count = tmp_path / "n"
    body = tmp_path / "body"

    screens = 'data-infra-fold="screens"'

    def run(refuse, answer="200", tries=None):
        count.write_text("0")
        curl = (f'local n=$(( $(cat {str(count)!r}) + 1 )); echo $n > {str(count)!r}; '
                f'if [ {shlex.quote(str(refuse))} = always ] || [ $n -le {0 if refuse == "always" else refuse} ]; '
                f"then printf 000; return 7; fi; "
                f"printf '%s' {shlex.quote(screens)} > {str(body)!r}; printf '%s' {answer}")
        pre = f"DEPLOY_UP_TRIES={tries}; " if tries is not None else ""
        return _run_gate("reach-gate", {"curl": curl, "sleep": ":",
                                        "__pre": pre}, tmp_path)

    r = run(3)
    assert r.returncode == 0 and "GATE-PASSED" in r.stdout, r.stderr
    assert count.read_text().strip() == "4"
    r = run("always", tries=5)
    assert r.returncode == 1 and "GATE-PASSED" not in r.stdout
    assert "실패: /infra/check 가 000" in r.stderr, r.stderr
    assert count.read_text().strip() == "5"
    # 역프록시가 기동 중에 내는 502·503·504 도 기다린다 — 끝까지면 그 코드로 실패한다.
    r = run(0, answer="503", tries=4)
    assert r.returncode == 1 and "/infra/check 가 503" in r.stderr
    assert count.read_text().strip() == "4"
    # 그 밖의 답은 200 이 아니어도 더 기다리지 않고 그 코드로 실패한다(500 을 60번 두드리지 않는다).
    r = run(0, answer="500")
    assert r.returncode == 1 and "/infra/check 가 500" in r.stderr
    assert count.read_text().strip() == "1"


def test_deploy_root_gate_reports_curl_failure(tmp_path):
    """`/` 확인에서 curl 이 0 아닌 코드로 끝나도(시간 초과 rc=28 등) 조용히 죽지 않고 000 갈래로 간다(#1561)."""
    r = _run_gate("root-gate", {"python3": "printf '/issues\\n'", "curl": "printf '000 '; return 28"}, tmp_path)
    assert r.returncode == 0 and "GATE-PASSED" in r.stdout, r.stderr
    assert "시간 초과" in r.stderr


def test_deploy_gate_checks_plugin_page_scripts(tmp_path):
    """플러그인의 전 화면 스크립트(`ui.PAGE_SCRIPT_URLS`, 판 G 의 달력 드래그)도 셸 자산이다 —
    404 면 그 동작이 화면마다 조용히 빠진다. URL 은 `import console` 뒤의 ui 에 묻는다(console
    import 가 플러그인을 싣는다). 기대 건수는 같은 python 이 앞머리에 찍은 개수이고, 3(CSS·JS·
    manifest) 미만이거나 확인한 건수가 그와 다르면 실패다 — 「센 건수」 꼴을 지킨다."""
    import subprocess
    block = _deploy_block("shell-assets-gate")
    code = "\n".join(l for l in block.splitlines() if not l.lstrip().startswith("#"))
    m = re.search(r"assets=\"\$\(python3 -c '([^']+)'\)\"", code)
    assert m, "자산 URL 을 묻는 줄이 블록에 없다"
    py = m.group(1)
    assert "import console" in py and "*ui.PAGE_SCRIPT_URLS" in py
    # 실제 그 python 이 내는 꼴: 앞머리 개수 + URL. 이 저장소의 google 은 caldrag 하나를 싣는다.
    out = subprocess.run(["python3", "-c", py], capture_output=True, text=True,
                         timeout=60, cwd=os.path.dirname(os.path.dirname(
                             os.path.abspath(__file__))))
    assert out.returncode == 0, out.stderr
    head, *urls = out.stdout.split()
    assert int(head) == len(urls) >= 4
    assert any("caldrag" in u for u in urls), urls
    assert all(u.startswith("/assets/") for u in urls)

    def run(py_out, curl_code="200"):
        return _run_gate("shell-assets-gate",
                         {"python3": f"printf '%s\\n' {shlex.quote(py_out)}",
                          "curl": f"printf '%s' {curl_code}"}, tmp_path)

    r = run("4 /assets/a.css /assets/b.js /assets/m.webmanifest /assets/p.js")
    assert r.returncode == 0 and "GATE-PASSED" in r.stdout, r.stderr
    r = run("3 /assets/a.css /assets/b.js /assets/m.webmanifest")   # 플러그인 스크립트 없음
    assert r.returncode == 0 and "GATE-PASSED" in r.stdout, r.stderr
    for bad in ("4 /assets/a.css /assets/b.js /assets/m.webmanifest",   # 하나 빈 URL
                "2 /assets/a.css /assets/b.js",                          # 셋 미만
                " ", "", "x /assets/a.css"):
        r = run(bad)
        assert r.returncode != 0 and "GATE-PASSED" not in r.stdout, repr(bad)
    r = run("4 /assets/a.css /assets/b.js /assets/m.webmanifest /assets/p.js", "404")
    assert r.returncode != 0 and "/assets/a.css" in r.stderr


def test_confirm_page_names_the_target(monkeypatch):
    """확인 화면이 대상(slot=N·워크트리명)을 숨기면 확인이 아니다 — 이름만 보고
    누른 버튼이 엉뚱한 슬롯을 내리는 것을 여기서 막는다."""
    fake_ops(monkeypatch)   # 동작 대역 — 실제 동작은 개인 플러그인이 넣는다
    code, body = console.handle_confirm("slot-down", token="SRV-TOK",
                                        params={"slot": "2", "wt": "wt-a"})
    assert code == 200
    assert "slot=2" in body and "wt=wt-a" in body
    assert 'name="token"' in body and "SRV-TOK" in body


def test_confirm_page_names_claude_switch_target(monkeypatch):
    """전환(이슈 #284) 확인 화면 — 어느 계정으로 바뀌는지가 버튼에 보여야 한다."""
    fake_ops(monkeypatch)   # 동작 대역 — 실제 동작은 개인 플러그인이 넣는다
    code, body = console.handle_confirm("claude-switch", token="SRV-TOK",
                                        params={"acct": "edge04"})
    assert code == 200
    assert "acct=edge04" in body and 'name="acct"' in body


def test_claude_run_passes_bypass_and_trusted_cwd(monkeypatch, tmp_path):
    """/claude-run 세션은 권한 프롬프트에 답할 창구가 없다 — 명시 bypass(이슈 #267). 이슈 없는 세션이라 등록 저장소가
    있어도 그리로 가지 않고 중립 작업 폴더에서 뜬다(이슈 #20179)."""
    from helpers import launch_from_registry
    conn = tracker.connect()
    launch_from_registry(monkeypatch, conn, tmp_path)
    conn.close()
    import config
    cwd = config.NEUTRAL_DIR
    sent = {}
    monkeypatch.setattr(dispatch, "run_claude",
                        lambda prompt, seq, **kw: (sent.update(kw)
                                                   or ("subexec-9-x", 0, "")))
    monkeypatch.setattr(console, "_read_token", lambda: "REAL")
    code, _body = console.handle_claude_run("REAL", "do stuff")
    assert code == 200
    assert sent.get("skip_perms") is True
    assert sent.get("cwd") == cwd


def test_claude_run_goes_to_the_session_pc(monkeypatch):
    """관제소만 도는 PC 에서는 세션 PC 의 이름이 온다(이슈 #20676). 떴는지 모르면 떴다고도 안 떴다고도 안 한다."""
    import errand
    sent = {}

    def run_claude(prompt, seq, cwd="~", skip_perms=False, pc=""):
        sent["pc"] = pc
        if pc == "w2":
            raise errand.Unsure("launch", 1, "w2 가 답하지 않는다")
        return "subexec-9-x", 0, ""
    monkeypatch.setattr(dispatch, "run_claude", run_claude)
    monkeypatch.setattr(console, "_read_token", lambda: "REAL")
    monkeypatch.setattr(dispatch, "launch_place_open", lambda: ("/srv/n", "w1"))
    assert "subexec-9-x" in console.handle_claude_run("REAL", "do stuff")[1] and sent == {"pc": "w1"}
    monkeypatch.setattr(dispatch, "launch_place_open", lambda: ("/srv/n", "w2"))
    code, body = console.handle_claude_run("REAL", "do stuff")
    assert code == 200 and "떴는지 모른다" in body and "w2 가 답하지 않는다" in body and "세션 시작됨" not in body


# ── 죽은 화면 흡수·접기(이슈 #354 Task 9) ─────────────────────────────────

ABSORBED_EXPECTED = {
    "/memos": "/inbox", "/claude-run": "/inbox",
    # 판정(`/verdict`)은 이슈 #354 로 세웠다가 되접었다 — 회차 204건에 판정
    # 클릭 1건. 그때 판정을 흡수처로 삼았던 셋도 함께 `/issues` 직행으로
    # 옮겼다(흡수처가 접히면 302 가 두 번 튄다 —
    # `test_absorbed_targets_are_live_screens` 가 그 사슬을 막는다).
    "/verdict": "/issues",
    "/relay": "/issues", "/ai": "/issues",
    # `/sessions` 는 #1024 로 되살림(세션 목록) — 표에서 빠졌다.
    "/work": "/merge",
    "/recent": "/issues?view=made&order=done",   # 최근 처리 → 만든 순 「처리된 순」(#2348 판 2)
    # 채팅 → 비서(#2348 판 2). 방을 가리키는 질의는 `absorbed_dest` 가 방 화면 `/assist/chat` 으로 옮긴다
    "/chat": "/assist",
    # 달력 → 일정 보기(#2348 판 3). 보기가 등록돼 있으면 `absorbed_dest` 가 `view`·`off`·`src` 를 옮긴다
    "/calendar": "/plan",
    "/roadmap": "/issues",   # 로드맵 폐기(#2348 판 3, U1) — 질의는 버린다
    "/ai/usage": "/usage",   # 옛 사용량 화면 → 토큰 사용량(#20436 판 3)
    "/today": "/issues",     # 오늘 흡수(#2348 판 4, U3) — 질의는 버린다. 「지금」도 이슈로(#20145 판 2)
    "/requests": "/issues?asked=1",   # 내 요청 화면 → 이슈 목록의 「내 요청」 칩(#20558). 찾던 글 `q` 는 `absorbed_dest` 가 잇는다
}


def test_absorbed_table_matches_plan():
    """폰 북마크·옛 알림 링크가 죽지 않게 302 로 보낸다 — `/pending` 이
    2026-08-07 에 쓴 것과 같은 방식이다(console.py 의 ABSORBED 주석)."""
    assert console.ABSORBED == ABSORBED_EXPECTED


def test_absorbed_targets_are_live_screens():
    """보내는 곳이 살아 있어야 한다 — 접힌 화면으로 보내면 302 사슬이 된다."""
    for dst in set(console.ABSORBED.values()):
        assert dst not in console.ABSORBED, f"{dst} 는 그 자신이 접힌 화면이다"
        # 메뉴 칸이 없는 화면(`/usage`, #20436)은 단축키 표에 없고 켜짐 묶음(`ui.GROUP`)에만 선다
        assert dst.partition("?")[0] in {*ui.HOTKEY_DEFAULTS, *ui.GROUP}, f"{dst} 가 등재된 화면이 아니다"


def test_absorbed_screens_left_no_subnav_entry():
    """접은 화면이 서브탭에 남아 있으면 눌러서 302 를 맞는다."""
    listed = {path for group in ui.SUBNAV.values()
              for path, _l, _ic in group}
    assert not (set(console.ABSORBED) & listed)


def test_ai_session_detail_survives():
    """`/ai/s/<id>` 는 회차 카드가 가리키는 근거다 — 목록만 접고 상세는 남긴다.
    상세는 mangru 플러그인의 접두 행이 받는다(판 B). 흡수 표는 정확 일치라 그 행을 안 가리고,
    표 행이 사슬보다 먼저 맞으므로 순서도 방패다(배선은 mangru 의 플러그인 테스트가 잰다)."""
    assert "/ai/s/" not in console.ABSORBED
    assert not any(p.startswith("/ai/s") for p in console.ABSORBED)         # 옛 사용량 `/ai/usage` 는 흡수했다(#20436)


def test_live_get_absorbed_paths_redirect(monkeypatch):
    """라우트를 지나가며(LiveConsole) 실제로 302 가 나가는지 — 표만 보고
    분기 배선을 놓치면(do_GET 이 안 물어봄) 표는 초록인데 화면은 안 바뀐다."""
    from helpers import LiveConsole
    monkeypatch.setattr(console, "_read_token", lambda: "tok")
    with LiveConsole() as live:
        for src, dst in ABSORBED_EXPECTED.items():
            code, loc, _b = live.get_raw(src)
            assert (code, loc) == (302, dst), src


@pytest.mark.parametrize("path,query,want", [
    ("/chat", "", "/assist"),
    ("/chat", "issue=5", "/assist"),
    ("/chat", "space=", "/assist"),
    ("/chat", "space=spaces/A&label=%EC%8B%9C&msg=spaces/A/messages/1&at=2026-12-04T10%3A00%3A00%2B09%3A00",
     "/assist/chat?space=spaces/A&label=%EC%8B%9C&msg=spaces/A/messages/1&at=2026-12-04T10%3A00%3A00%2B09%3A00"),
    ("/recent", "p=30&n=100", "/issues?view=made&order=done"),
    ("/ai", "q=x", "/issues"),
    ("/roadmap", "off=4", "/issues"),
    ("/requests", "view=res", "/issues?asked=1"),
    ("/requests", "q=", "/issues?asked=1"),
    ("/requests", "q=+", "/issues?asked=1"),
    ("/requests", "view=sent&q=%EB%A9%94%EB%89%B4+a%26b", "/issues?asked=1&q=%EB%A9%94%EB%89%B4+a%26b")])
def test_absorbed_dest(path, query, want):
    """방을 가리키는 옛 채팅 주소는 질의를 한 글자도 안 바꾸고 방 화면으로 간다 — 다시 인코딩하면
    KST 오프셋의 `+` 가 공백으로 뭉개진다(`plugins/google/chat.py` 의 `_q`). 그 밖은 표 값 그대로다."""
    assert console.absorbed_dest(path, query) == want


def test_live_old_chat_room_address_keeps_its_query(monkeypatch):
    from helpers import LiveConsole
    monkeypatch.setattr(console, "_read_token", lambda: "tok")
    with LiveConsole() as live:
        assert live.get_raw("/chat?space=spaces/A&label=x")[:2] == (302, "/assist/chat?space=spaces/A&label=x")
        assert live.get_raw("/chat")[:2] == (302, "/assist")


def test_live_old_requests_address_opens_the_asked_list(monkeypatch):
    """내 요청 화면(#20558) — 칸 모드(`wdslot=1`)와 패널(`chrome=0`) 표시를 잇고, 화면만 부르던 조각 둘은 없는 주소다."""
    from helpers import LiveConsole
    monkeypatch.setattr(console, "_read_token", lambda: "tok")
    with LiveConsole() as live:
        assert live.get_raw("/requests?q=x")[:2] == (302, "/issues?asked=1&q=x")
        assert live.get_raw("/requests?wdslot=1")[:2] == (302, "/issues?asked=1&wdslot=1")
        assert live.get_raw("/requests?chrome=0")[:2] == (302, "/issues?asked=1&chrome=0")
        assert live.get("/requests/rows")[0] == 404 and live.get("/requests/item?key=u:1")[0] == 404
        code, body = live.get("/issues?asked=1")
        assert code == 200 and 'data-asked="1"' in body and 'href="/requests"' not in body


def test_live_ai_session_detail_not_redirected(monkeypatch):
    """`/ai` 는 302 지만 `/ai/s/<id>` 는 아니다 — 존재하지 않는 세션이라
    404 든 200 이든, 302 로 접히지만 않으면 된다."""
    from helpers import LiveConsole
    monkeypatch.setattr(console, "_read_token", lambda: "tok")
    with LiveConsole() as live:
        code, loc, _b = live.get_raw("/ai/s/nope/nope")
        assert loc != console.ABSORBED["/ai"]


# 테스트가 쓰는 감사 로그(이슈 #753). 위 테스트의 `/ai/s/nope/nope` 가 라이브
# `~/.watchdog/ops.log` 에 1,099줄(09-23 실측) 쌓여 있었다 — 이 파일이 격리를
# 스스로 걸지 않는다는 점이 아래 두 테스트의 요점이다(`tests/conftest.py` 의
# `_isolate_ops_log` 가 닿는지를 잰다).
LIVE_OPS_LOG = os.path.expanduser("~/.watchdog/ops.log")


def test_ops_log_is_isolated_by_shared_conftest_fixture(tmp_path):
    assert console.OPS_LOG != LIVE_OPS_LOG
    assert console.OPS_LOG.startswith(str(tmp_path) + os.sep)


def test_live_console_request_lands_in_the_isolated_log(monkeypatch):
    """라우트를 실제로 지나간 요청 줄이 격리된 파일에 적히고 라이브 파일에는
    안 적히는지. 라이브 파일은 크기로 재지 않는다 — 운영 콘솔이 같은 파일에
    계속 덧붙이므로, 이 요청만의 표지를 재기 시작한 자리 뒤에서 찾는다."""
    import time
    import uuid

    from helpers import LiveConsole
    # 격리가 빠졌으면 요청 전에 멈춘다 — 재겠다고 라이브에 한 줄 더 쓰지 않는다.
    assert console.OPS_LOG != LIVE_OPS_LOG
    probe = f"/ai/s/ops-log-probe/{uuid.uuid4().hex}/x"   # 곧장 404 로 접히는 모양
    start = os.path.getsize(LIVE_OPS_LOG) if os.path.exists(LIVE_OPS_LOG) else 0
    monkeypatch.setattr(console, "_read_token", lambda: "tok")
    with LiveConsole() as live:
        code, _loc, _b = live.get_raw(probe)
        assert code == 404
        # 줄은 응답을 보낸 **뒤** 처리 스레드가 쓴다 — 받자마자 읽으면 경합이다.
        seen = ""
        for _ in range(100):
            if os.path.exists(console.OPS_LOG):
                with open(console.OPS_LOG, encoding="utf-8") as f:
                    seen = f.read()
                if probe in seen:
                    break
            time.sleep(0.05)
    assert f" GET {probe} hdr_token=N -> 404" in seen
    if os.path.exists(LIVE_OPS_LOG):
        with open(LIVE_OPS_LOG, "rb") as f:
            f.seek(start)
            assert probe.encode() not in f.read()


def test_pending_redirects_straight_to_the_live_screen(monkeypatch):
    """`/pending` 은 중간 기착지를 거치지 않고 **살아 있는** 화면으로 바로
    간다. 사슬이 두 번 자랐다 — `/pending`→`/relay` 였다가 `/relay` 가 판정에
    흡수됐고(이슈 #354), 그 판정마저 접혔다. 그때마다 옛 목적지를 그대로 두면
    폰 북마크가 302 를 두 번, 세 번 탄다."""
    from helpers import LiveConsole
    monkeypatch.setattr(console, "_read_token", lambda: "tok")
    with LiveConsole() as live:
        code, loc, _b = live.get_raw("/pending")
        assert (code, loc) == (302, "/issues")
        assert loc not in console.ABSORBED, "목적지가 그 자신 접힌 화면이다"


# ── TLS 배선(이슈 #732 spec 3.3) ─────────────────────────────────────────
# `main()` 을 부르되 바깥 I/O 를 전부 끊는다 — 진짜 8097·8100 을 잡지 않는다.

def _quiet_main(monkeypatch):
    monkeypatch.setattr(console, "_read_token", lambda: "tok")
    monkeypatch.setattr(console.cache, "sweep_tmp", lambda: None)
    monkeypatch.setattr(console.cache, "sweep_old", lambda: None)
    monkeypatch.setattr(console.mylinks, "warm", lambda: None)
    monkeypatch.setattr(console.hotkeys, "warm", lambda: None)


def test_main_refuses_to_start_without_a_cert(monkeypatch, tmp_path):
    """인증서가 없으면 토큰이 없을 때와 같이 기동을 거부한다 — 평문 폴백은 없다.

    `start_preview` 만 스텁하고 `tlsserve.Server`(관제소 자신의 서버)는 안 막으면,
    `load_context_or_exit` 의 방어가 회귀로 빠졌을 때(예: 예외 대신 None 을 반환)
    이 테스트가 **진짜 운영 주소** `console.HOST:console.PORT` 에 소켓을 묶으려
    든다(리뷰 I-2) — 라이브 콘솔이 그 주소를 쥐고 있어 지금은 EADDRINUSE 로만
    끝나지만, 콘솔이 죽어 있는 순간(깨진 인증서가 정확히 그 상태를 만든다)엔
    토큰 "tok" 로 운영 주소에 실제로 떠 버린다. `tlsserve.Server` 를 여기서
    막아 두면 회귀가 나도 실 소켓 대신 `pytest.fail` 로 죽는다."""
    _quiet_main(monkeypatch)
    # 루프백이 아닌 바인드(문서용 대역) — 루프백은 인증서 없이 평문으로 뜬다(이슈 #1050,
    # tests/test_tls_bind_rule.py). 거부 규칙은 그 밖의 바인드에 남는다.
    monkeypatch.setattr(console, "HOST", "192.0.2.1")
    monkeypatch.setattr(console.config, "TLS_CERT", str(tmp_path / "none.crt"))
    monkeypatch.setattr(console.config, "TLS_KEY", str(tmp_path / "none.key"))
    started = []
    monkeypatch.setattr(console, "start_preview", lambda *a, **k: started.append(1))
    monkeypatch.setattr(console.tlsserve, "Server",
                        lambda *a, **k: pytest.fail("인증서 없이 서버를 지었다"))
    with pytest.raises(SystemExit) as e:
        console.main()
    assert "인증서" in str(e.value)
    assert started == []            # 미리보기도 뜨기 전에 멈춘다


def test_main_serves_console_and_preview_with_one_context(monkeypatch, tmp_path):
    _quiet_main(monkeypatch)
    monkeypatch.setattr(console, "HOST", "192.0.2.1")   # 루프백이 아니면 인증서를 싣는다(이슈 #1050)
    ctx = object()
    monkeypatch.setattr(console.tlsserve, "load_context_or_exit",
                        lambda cert, key, who: ctx)
    got = {}
    monkeypatch.setattr(console, "start_preview",
                        lambda ssl_ctx=None: got.setdefault("preview", ssl_ctx))

    class FakeServer:
        def __init__(self, addr, handler, ssl_ctx=None, log=None, redirect=""):
            got.update(console=ssl_ctx, log=log, addr=addr)

        def serve_forever(self):
            pass

    monkeypatch.setattr(console.tlsserve, "Server", FakeServer)
    assert console.coord.IN_CONSOLE is False      # conftest 가 테스트마다 꺼 둔다
    console.main()
    # 조정자 호출은 콘솔 프로세스에서만 돈다(이슈 #841) — 표지를 켜는 곳은 이 기동 하나다
    assert console.coord.IN_CONSOLE is True
    assert got["preview"] is ctx and got["console"] is ctx
    assert got["addr"] == (console.HOST, console.PORT)
    # 평문 요청(옛 링크)의 308 이 ops.log 에 남는다 — 옛 링크 사용량을 재는 유일한 자리
    monkeypatch.setattr(console, "OPS_LOG", str(tmp_path / "ops.log"))
    got["log"]("GET", "/issues/732", 308)
    assert "GET /issues/732 hdr_token=N -> 308" in (tmp_path / "ops.log").read_text()


def _run_main_with_fake_server(monkeypatch):
    _quiet_main(monkeypatch)
    monkeypatch.setattr(console, "HOST", "192.0.2.1")
    monkeypatch.setattr(console.tlsserve, "load_context_or_exit", lambda cert, key, who: object())
    started = []
    monkeypatch.setattr(console, "start_preview", lambda ssl_ctx=None: started.append(1))

    class FakeServer:
        def __init__(self, *a, **k):
            pass

        def serve_forever(self):
            pass

    monkeypatch.setattr(console.tlsserve, "Server", FakeServer)
    console.main()
    return started


def test_main_starts_preview(monkeypatch, capsys):
    """콘솔 기동은 :8100 미리보기를 함께 띄운다."""
    assert _run_main_with_fake_server(monkeypatch) == [1]
    assert "미리보기 서버" not in capsys.readouterr().out


def test_main_leaves_no_real_thread_behind(monkeypatch):
    """시험이 부른 `console.main()` 은 진짜 스레드를 하나도 안 띄운다(이슈 #20552) — 남은 스레드는 뒤 시험의 임시 DB 와 모듈 전역을 함께 쓴다.
    남은 `mark-batch` 가 `markbatch._WAKE` 를 먼저 내려 그 고리를 재는 시험이 졌다. 기동에 스레드를 더하면 루트 conftest 의
    `_no_console_threads` 에도 한 줄 더한다."""
    started = []
    monkeypatch.setattr(threading.Thread, "start", lambda self: started.append(self.name))
    _run_main_with_fake_server(monkeypatch)
    assert started == []


def test_post_500_leaves_traceback_in_journal(monkeypatch, capfd, tmp_path):
    """POST 의 바깥 except 도 GET 처럼 journal 에 traceback 을 남긴다(이슈
    #734 발견 6). `_log` 는 코드만 적으므로 안 남기면 500 이 흔적 0 으로
    묻힌다. 진짜 소켓을 지나야 `_do_post` 의 바깥 except 에 닿는다."""
    import issues
    from helpers import LiveConsole

    def boom(iid, form):
        raise RuntimeError("발견6 그물")

    monkeypatch.setattr(console, "_read_token", lambda: "tok")
    monkeypatch.setattr(console, "OPS_LOG", str(tmp_path / "ops.log"))
    monkeypatch.setattr(issues, "handle_state", boom)
    with LiveConsole() as c:
        status, _loc, _body = c.post("/issues/1/state", {"state": "done"},
                                     token="tok")
    assert status == 500
    err = capfd.readouterr().err
    assert "Traceback" in err and "발견6 그물" in err


def test_dev_routes_are_gone():
    """`/dev` 셸은 #748 에서 걷었다 — 옛 북마크·최근 화면 칩으로 와도 500 이 아니라
    콘솔의 보통 404 화면이 떠야 한다(라우트를 반만 걷으면 `devshell` 이름 오류로
    500 이 난다)."""
    from helpers import LiveConsole
    with LiveConsole() as c:
        for path in ("/dev", "/dev?l=%2Fissues", "/dev/wt/EdgeSquare"):
            s, body = c.get(path)
            assert s == 404, (path, s)
            assert "없는 주소다" in body, path     # 콘솔 404 문구(#760 G1-21)


@pytest.mark.parametrize("query,want", [
    ("", "/plan"),
    ("view=week&off=2", "/plan?view=week&off=2"),
    ("view=day&off=-3&src=issue%2Cdone&remember=1&d=2026-12-01", "/plan?view=day&off=-3&src=issue%2Cdone"),
    ("remember=1", "/plan")])
def test_absorbed_calendar_carries_view_off_src(monkeypatch, query, want):
    """옛 달력 주소는 일정에 보기가 등록돼 있으면 `view`·`off`·`src` 만 원문 그대로 옮긴다 — 플러그인 없이도 같은 결과여야
    하므로 보기를 가짜로 꽂는다(핵심 시험은 플러그인을 켰든 껐든 같다)."""
    monkeypatch.setattr(plugin_registry, "SCREEN_VIEWS",
                        {"/plan": [plugin_registry.View("t", "week", "주", lambda *a, **k: "")]})
    assert console.absorbed_dest("/calendar", query) == want


def test_absorbed_calendar_drops_query_without_plan_views(monkeypatch):
    monkeypatch.setattr(plugin_registry, "SCREEN_VIEWS", {"/plan": []})
    assert console.absorbed_dest("/calendar", "view=week&off=2") == "/plan"


def test_period_matches_the_timer_that_actually_writes_the_snapshot():
    """**값을 진짜 출처에 묶는다**(옛 오늘 화면 시험에서 옮겼다 — #2348 판 4).

    `/infra` 와 같은 값인지만 재면 둘 다 같은 상수에서 파생되므로, 그 상수를 50분으로 바꾸는 변이가 스위트
    전체를 통과한다. 그러면 감시가 죽어도 두 화면이 사이좋게 50분 동안 「모두 정상」이라 말한다.

    스냅샷을 실제로 쓰는 것은 핵심 `systemd/watchdog.timer.in` 이다. 거기 적힌 주기와 상수가 어긋나면 RED —
    타이머를 10분으로 바꾸는 날 상수도 같이 고치게 된다."""
    import pathlib
    import config
    root = pathlib.Path(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    unit = (root / "systemd" / "watchdog.timer.in").read_text(encoding="utf-8")
    m = re.search(r"OnUnitActiveSec=(\d+)min", unit)
    assert m, "watchdog.timer 에서 주기를 못 읽었다 — 형식이 바뀌었나"
    assert config.WATCH_PERIOD_SEC == int(m.group(1)) * 60


def test_peek_agents_reports_the_age_it_found():
    """`peek_agents` 가 나이를 상수로 거짓말해도 다른 그물은 전부 초록이었다(옛 오늘 화면 시험에서 옮겼다 —
    #2348 판 4). 나이 자체를 여기서 잰다. 120초는 옛 `DASH_AGENTS_MAX_AGE`(표시용 지평)다."""
    import time
    saved = dict(console._agents_cache)
    try:
        console._agents_cache.update(
            {"rows": {"a": {"id": "a"}}, "at": time.time() - 100,
             "gen": 0, "err": None, "err_at": 0.0})
        rows, age = console.peek_agents(120)
        assert rows is not None
        assert 95 <= age <= 105, age
        # 지평 밖이면 둘 다 None — 나이만 남기면 호출부가 헷갈린다.
        assert console.peek_agents(10) == (None, None)
    finally:
        console._agents_cache.clear()
        console._agents_cache.update(saved)


def test_issue_list_warms_agents_and_issue_screens_do_not_wait(monkeypatch):
    """배선(이슈 #20027) — 목록 쪽과 30초 조각은 20초 지난 세션 상태를 뒤에서 데우고, 이슈·대화 화면은 60초 안 캐시로 그린다."""
    import time

    import tracker
    from helpers import LiveConsole
    monkeypatch.setattr(console, "_read_token", lambda: "tok")
    conn = tracker.connect()
    iid = tracker.create(conn, "느린 이슈", size="S")
    conn.close()
    asked, bg = [], []
    monkeypatch.setattr(console, "live_agents", lambda force=False: asked.append(1) or {})
    monkeypatch.setattr(console, "_agents_refresh_bg", lambda min_gap=0.0, **kw: bg.append(min_gap))
    saved = dict(console._agents_cache)
    try:
        with LiveConsole() as live:
            for path, age, warm in (("/issues", 5, False), ("/issues", 25, True), ("/issues/flow", 5, False),
                                    ("/issues/flow", 25, True), ("/issues/flow", 300, True)):
                bg.clear()
                console._agents_cache.update({"rows": {"a": {"id": "a", "state": "working"}}, "at": time.time() - age, "err": None})
                assert live.get(path)[0] == 200 and bool(bg) is warm, (path, age, bg)
            for path in (f"/issues/{iid}", f"/issues/{iid}/talk"):
                asked.clear()
                console._agents_cache.update({"rows": {}, "at": time.time() - 30, "err": None})
                assert live.get(path)[0] == 200 and not asked, path
    finally:
        console._agents_cache.clear()
        console._agents_cache.update(saved)


def test_agents_shown_does_not_wait_when_rows_are_recent(monkeypatch):
    """읽는 화면은 60초 안 캐시로 그리고 8초 넘었으면 뒤에서 갱신한다(이슈 #20027). 비었으면(발사·종료 직후) 묻는다."""
    import time
    asked, bg = [], []
    monkeypatch.setattr(console, "live_agents", lambda force=False: asked.append(1) or {"new": {}})
    monkeypatch.setattr(console, "_agents_refresh_bg", lambda min_gap=0.0: bg.append(min_gap))
    saved = dict(console._agents_cache)
    try:
        for age, want_bg in ((2, []), (30, [console._AGENTS_TTL])):
            console._agents_cache.update({"rows": {"a": {}}, "at": time.time() - age, "err": None})
            assert console._agents_shown() == ({"a": {}}, "") and not asked and bg == want_bg
        console._agents_cache.update({"at": time.time() - console.PANEL_AGENTS_AGE - 5})
        assert console._agents_shown() == ({"new": {}}, "") and len(asked) == 1
        console._agents_cache.update({"at": time.time()})
        console.invalidate_agents()
        assert console._agents_shown() == ({"new": {}}, "") and len(asked) == 2
    finally:
        console._agents_cache.clear()
        console._agents_cache.update(saved)


def test_merge_agents_reads_the_cache_and_never_waits(monkeypatch):
    """`/merge` 의 「도는 push 세션」 재료는 콘솔 세션 캐시다(이슈 #20060). 비었거나 낡았으면 요청 밖 갱신만 걸고 묻지 않는다 —
    비었으면 던져 판정이 ""로 접힌다(리뷰 Minor 1)."""
    row = {"id": "deadbeef", "kind": "background", "state": "working"}
    kicks = []
    monkeypatch.setattr(console, "_agents_refresh_bg", lambda min_gap=0.0: kicks.append(min_gap))
    monkeypatch.setattr(console, "_agents_or_none", lambda: pytest.fail("/merge 는 묻느라 기다리지 않는다"))
    monkeypatch.setattr(console, "peek_agents", lambda max_age=None: ({"deadbeef": row}, 1))
    assert console._merge_agents() == {"deadbeef": row} and kicks == []
    monkeypatch.setattr(console, "peek_agents", lambda max_age=None: ({"deadbeef": row}, console._AGENTS_TTL + 1))
    assert console._merge_agents() == {"deadbeef": row} and kicks == [console._AGENTS_TTL]
    monkeypatch.setattr(console, "peek_agents", lambda max_age=None: (None, None))
    assert console._merge_agents() is None
    assert kicks == [console._AGENTS_TTL, console._AGENTS_TTL]


def test_merge_route_passes_the_cache_reader(monkeypatch):
    """`/merge` 라우트는 캐시 행을 ctx 에 실어 그린다(`render_target`, 이슈 #20060 판 3) — 판정 함수는 그 행을 목록으로 내고,
    캐시가 비었으면 던진다(판정이 ""로 접힌다)."""
    import merge_queue
    from helpers import LiveConsole
    row = {"id": "deadbeef", "kind": "background", "state": "working"}
    seen = {}
    monkeypatch.setattr(console, "_read_token", lambda: "tok")
    monkeypatch.setattr(console, "_agents_refresh_bg", lambda min_gap=0.0: None)
    monkeypatch.setattr(merge_queue, "render_page", lambda token, **kw: seen.update(kw) or "<p>mq</p>")
    monkeypatch.setattr(console, "peek_agents", lambda max_age=None: ({"deadbeef": row}, 1))
    with LiveConsole() as c:
        code, _html = c.get("/merge?all=1")
    assert code == 200 and seen["agents"]() == [row] and seen["show_all"] is True
    assert seen["page"] == "1" and seen["at"] is None
    with LiveConsole() as c:
        c.get("/merge?all=1&page=3&at=55")
    assert (seen["page"], seen["at"]) == ("3", "55"), "전부 보기 쪽과 at 을 그대로 넘긴다(이슈 #20252)"
    monkeypatch.setattr(console, "peek_agents", lambda max_age=None: (None, None))
    with LiveConsole() as c:
        code, _html = c.get("/merge")
    assert code == 200 and seen["show_all"] is False
    with pytest.raises(RuntimeError, match="비었다"):
        seen["agents"]()
