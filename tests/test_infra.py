"""`/infra` 현황 화면의 핵심 몫 — 화면 틀·점검 카드·relay 요약과 현황 제공자 자리(결정 947.24).

스냅숏은 현황 제공자(`plugin_registry.PROVIDERS["infra"]`)가 주고 머신·슬롯 카드는 `infra.body`
조각이 그린다 — 둘 다 home 플러그인 몫이라 그 테스트는 개인 플러그인 트리의 home 플러그인 `tests/` 에 있다.
여기서는 가짜 제공자를 꽂아 핵심 화면만 잰다(home 의 존재에 기대지 않는다).
"""
import os, sys
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import pytest
import console
import claude_run
import config
import dispatch
import plugin_registry
from helpers import _REAL_TMUX_SESSIONS, argv_hosts, skip_without_claude_home, stray_ipv4


class _FakeInfra:
    """현황 제공자 자리를 채우는 가짜 — 스냅숏은 각 테스트가 인자로 직접 넘긴다."""
    def snapshot(self):
        return None


@pytest.fixture(autouse=True)
def _fake_infra_provider(monkeypatch):
    monkeypatch.setitem(plugin_registry.PROVIDERS, "infra", _FakeInfra())


# --- 새 세션은 타워에서 ---

def test_claude_run_targets_the_tower_not_the_laptop():
    """세션은 소스·빌드·슬롯이 있는 머신에서 떠야 한다. 노트북 주소로 되돌아가면
    정작 일할 것이 없는 데서 뜬다.

    노트북 주소는 루트 conftest 가 덮기 전에 laptop-run 설정에서 읽은 `_REAL_LAPTOP_HOSTS` 와
    대조한다(이슈 #1054) — 설정한 대상(`CLAUDE_RUN_SSH`)이 노트북이어도 잡힌다. laptop-run 설정이
    없는 머신에선 그 한 벌이 비어 이 대조는 공허하다."""
    argv, _ = claude_run.build_argv("안녕", 1)
    assert claude_run.SSH[-1] in argv       # ssh 대상, 또는 로컬 길의 자리표시 이름(config `run_ssh`)
    assert argv_hosts(argv, sys.modules["conftest"]._REAL_LAPTOP_HOSTS) == []
    # 설정한 대상 말고 다른 주소를 손으로 박지 않는다.
    assert stray_ipv4(argv, claude_run.SSH[-1]) == []
    assert argv[argv.index(claude_run.SSH[-1]) + 1].strip("'").endswith("subexec-claude-run")


def test_session_list_and_claude_run_share_one_target(monkeypatch):
    """둘이 갈리면 방금 띄운 세션이 목록에 안 나와 '실패했나' 싶게 된다.

    옛 단언은 `console.CLAUDE_RUN_SSH == claude_run.CLAUDE_RUN_SSH` 였는데, 같은
    config 객체를 두 번 임포트한 것이라 `is` 로도 True 였다 — `list_sessions()` 가
    실제로 무엇을 쓰는지는 안 봤다. 거기서 LIGX1_SSH 로 되돌려도 통과했다.
    이제 **실제로 만들어진 argv** 를 잡아 대조한다."""
    seen = {}

    class _R:
        stdout = ""
        stderr = ""
        returncode = 0

    # tmux 조회 본체는 2026-08-24 부터 dispatch 에 있다(자동 정리가 같은 입력을
    # 쓰는데 console→batch import 가 이미 있어 반대 방향은 순환이다). 잡는 자리는
    # 그래서 dispatch 이고, 재는 것은 그대로 **console.list_sessions() 가 실제로
    # 만드는 argv** 다.
    monkeypatch.setattr(dispatch, "tmux_sessions", _REAL_TMUX_SESSIONS)
    monkeypatch.setattr(dispatch.subprocess, "run",
                        lambda argv, **kw: (seen.setdefault("argv", argv), _R())[1])
    console.list_sessions()
    run_argv, _ = claude_run.build_argv("안녕", 1)
    # ssh 옵션 개수에 기대는 인덱스 산술을 쓰지 않는다 — fetch_pending_question 의
    # docstring 이 경고하는 바로 그 패턴이다(옵션 하나만 늘어도 호스트가 어긋난다).
    assert claude_run.SSH[-1] in seen["argv"]
    assert claude_run.SSH[-1] in run_argv
    # 둘이 함께 노트북(laptop-run 설정의 호스트 — 설정이 없으면 공허)으로 가도 안 된다.
    assert argv_hosts(seen["argv"], sys.modules["conftest"]._REAL_LAPTOP_HOSTS) == []
    assert stray_ipv4(seen["argv"], claude_run.SSH[-1]) == []


# --- 리뷰 반영: 실패가 초기상태·정상으로 위장하지 않는다 ---

import time as _time


def test_dashboard_flags_stale_snapshot():
    """watch.timer 가 죽어도 meta refresh 가 낡은 내용을 계속 다시 내주므로 화면은
    **살아 있는 전면 초록**으로 읽힌다. 시각만 찍는 것으로는 부족하다."""
    old = {"ts": int(_time.time()) - console.STALE_AFTER_SEC - 60,
           "checks": [{"name": "disk", "ok": True, "detail": "42%"}]}
    out = console.render_dashboard(old)
    assert "갱신되지 않는다" in out
    fresh = dict(old, ts=int(_time.time()))
    assert "갱신되지 않는다" not in console.render_dashboard(fresh)


def test_live_infra_reads_an_unreadable_or_future_ts_as_stale(monkeypatch):
    """`ts` 를 못 읽거나 미래여도 `/infra` 는 뜨고, 그 점검을 싱싱한 초록으로
    세우지 않는다(#568). `json.load` 는 `Infinity`·`1e400` 을 inf 로 받고, 종전
    코드는 `localtime(inf)` 의 OverflowError 로 화면 전체가 실패했다.

    **실제 라우트로 잰다** — 렌더 함수를 직접 부르면 예외가 테스트 밖으로 새어
    '화면이 실패한다' 가 단언이 아니라 크래시로만 드러난다."""
    import json
    from helpers import LiveConsole
    checks = [{"name": "disk", "ok": True, "detail": "42%"}]
    monkeypatch.setattr(console, "fetch_relay_status", lambda: [])
    cases = ["Infinity", "-Infinity", "1e400", '"엉망"', "null",
             str(int(_time.time()) + 3600)]
    with LiveConsole() as c:
        for raw in cases:
            snap = dict(json.loads('{"ts": %s}' % raw), checks=checks)
            monkeypatch.setattr(console, "_load_snapshot", lambda s=snap: s)
            code, body = c.get("/infra")
            assert code == 200, raw
            assert "갱신되지 않는다" in body, raw
            assert "시각을 알 수 없다" in body, raw


def test_dashboard_without_track_argument_does_not_claim_none_exist():
    """인자를 빠뜨린 호출자는 경고를 받아야지 거짓말을 받으면 안 된다."""
    snap = {"ts": int(_time.time()), "checks": [{"name": "disk", "ok": True, "detail": "x"}]}
    out = console.render_dashboard(snap)
    assert "미조회" in out
    assert "등록된 트랙이 없다" not in out
    # 진짜로 물어봤고 0건이면 그때는 '없다'가 맞다
    assert "등록된 트랙이 없다" in console.render_dashboard(snap, [], None)


# --- 이름: 화면은 관제소, 알림 제목엔 발신자 접두 없음 ---

def test_screen_is_named_and_tab_carries_the_brand():
    """폰 북마크·브라우저 탭은 브랜드로 찾는다. 탭까지 섹션 이름이면 북마크가
    '판단 대기함'이 되어 무엇을 저장했는지 안 보인다."""
    import ui
    snap = {"ts": int(_time.time()), "checks": [{"name": "disk", "ok": True, "detail": "x"}]}
    dash = console.render_dashboard(snap)
    # 현황(/infra)도 같은 규칙이다(#760 G6-13) — 이 단언을 쓸 때 대시보드는 루트(`/`)의
    # 브랜드 화면이었고, 2026-08-11 /infra 로 옮겨 서브탭 이름이 「현황」이 됐다.
    assert f"<title>{ui.BRAND} · 현황</title>" in dash
    assert "<h1>현황</h1>" in dash
    sub = console.render_relay([], "tok")
    assert f"<title>{ui.BRAND} · relay 트랙</title>" in sub   # 탭엔 브랜드가 남는다
    assert "<h1>relay 트랙</h1>" in sub                        # 화면엔 섹션이 뜬다


def test_notifications_carry_no_sender_prefix():
    """알림 제목은 사건만 말한다 — 발신자 접두("<이름> · ")를 되살리지 마라
    (2026-08-20 제거). 접두가 돌아오면 폰 잠금화면처럼 좁은 곳에서 매번 같은
    단어가 제목 앞을 먹어 정작 무슨 일인지가 잘린다. relay 와 ntfy 세션 알림이 같은
    규약을 쓰므로 여기서 함께 붙든다(인프라 전이 알림의 제목은 home `test_recovery` 가 잰다)."""
    import importlib, sys
    wd = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    sys.path.insert(0, os.path.join(wd, "plugins", "ntfy"))    # publish 는 ntfy 플러그인 안에 있다
    import publish
    # 상수가 되살아나면 접두도 따라 돌아온다 — 이름 자체를 막는다.
    assert not hasattr(publish, "SENDER")
    assert publish.build_note("배치 실패", "본문")["title"] == "배치 실패"
    # relay 는 claude-home 도구다 — 없는 사본(공개 레포)은 여기서 건너뛴다(4단계 판 A · 이슈 #2294 판 A).
    sys.path.insert(0, str(skip_without_claude_home("tools", "relay", "relay.py").parent))
    relay = importlib.import_module("relay")
    assert not hasattr(relay, "NOTIFY_SENDER")


# --- 현황 제공자·조각 자리 ---

def test_infra_body_fragment_renders_after_checks_card(monkeypatch):
    """`infra.body` 조각은 점검 카드 뒤에 선다(머신·슬롯 카드 자리). 조각은 snap 과 host 를 받는다."""
    import plugin_registry
    seen = []

    def frag(snap, host):
        seen.append((snap, host))
        return '<div class="card">조각-머신카드</div>'
    monkeypatch.setitem(plugin_registry.FRAGMENTS, "infra.body", [("hm", frag)])
    snap = {"ts": int(_time.time()),
            "checks": [{"name": "disk", "ok": True, "detail": "42%"}]}
    out = console.render_dashboard(snap, [], None, host="h:1")
    assert seen == [(snap, "h:1")]
    assert out.index('<span class="card-title">점검</span>') < out.index("조각-머신카드")


def test_load_snapshot_asks_the_infra_provider_when_one_is_registered(monkeypatch):
    """제공자가 있으면 그에게 묻고, 그 예외는 None 이다(「어떤 실패도 None」 계약 그대로).
    제공자가 없으면 None 이다 — 핵심은 스냅숏 파일을 모른다(그 자리는 home 이 갖는다)."""
    monkeypatch.delitem(plugin_registry.PROVIDERS, "infra", raising=False)
    assert console._load_snapshot() is None
    assert not hasattr(console, "SNAPSHOT_PATH")

    class P:
        def snapshot(self):
            return {"ts": 2, "checks": [], "from": "provider"}
    monkeypatch.setitem(plugin_registry.PROVIDERS, "infra", P())
    assert console._load_snapshot()["from"] == "provider"

    class Boom:
        def snapshot(self):
            raise OSError("ssh 끊김")
    monkeypatch.setitem(plugin_registry.PROVIDERS, "infra", Boom())
    assert console._load_snapshot() is None


def test_infra_dashboard_without_provider_has_tiles_and_relay_only(monkeypatch):
    """현황 제공자가 없는 콘솔(home 을 끈 팀원 콘솔) — 허브 타일, `infra.row` 조각, relay 요약만 선다.
    「snapshot 없음」 경고와 점검 카드, 머신 카드 조각은 없다(못 쓰는 감시를 기다리라고 하지 않는다)."""
    monkeypatch.delitem(plugin_registry.PROVIDERS, "infra", raising=False)
    monkeypatch.setitem(plugin_registry.FRAGMENTS, "infra.row",
                        [("t", lambda host: '<div class="card">조각-행</div>')])
    monkeypatch.setitem(plugin_registry.FRAGMENTS, "infra.body",
                        [("t", lambda snap, host: '<div class="card">조각-머신카드</div>')])
    snap = {"ts": int(_time.time()), "checks": [{"name": "disk", "ok": True, "detail": "42%"}]}
    for given in (None, snap):
        out = console.render_dashboard(given, [], None, host="h:1")
        assert console.render_hub_tiles() in out and "조각-행" in out
        assert "relay 트랙" in out and "등록된 트랙이 없다" in out
        assert "snapshot 없음" not in out and "최초 실행 대기" not in out
        assert '<span class="card-title">점검</span>' not in out and "조각-머신카드" not in out
        assert "<h1>현황</h1>" in out


def test_live_infra_without_provider_is_200(monkeypatch):
    """제공자 없는 `/infra` 라우트도 뜬다 — `_load_snapshot` 이 None 을 주고 화면은 틀만 선다."""
    from helpers import LiveConsole
    monkeypatch.delitem(plugin_registry.PROVIDERS, "infra", raising=False)
    monkeypatch.setattr(console, "fetch_relay_status", lambda: [])
    with LiveConsole() as c:
        code, body = c.get("/infra")
    assert code == 200 and "snapshot 없음" not in body and "<h1>현황</h1>" in body


def test_infra_provider_slot_requires_snapshot():
    import plugin_registry
    import pytest
    reg = plugin_registry.Reg("hm")
    with pytest.raises(ValueError, match="snapshot"):
        reg.provider("infra", object())
    reg.provider("infra", type("P", (), {"snapshot": lambda self: None})())
    assert "infra" in reg.providers
