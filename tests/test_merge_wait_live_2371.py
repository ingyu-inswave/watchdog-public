"""이슈 #2371 — `merge-request --wait` 를 건 세션이 살아 있어도 상대 머지 뒤 재개가 막히지 않는다.

12-04 #2348 실측: 세션 8ccb854f 가 큐 2104(#2344)와의 충돌 예측으로 `--wait` 를 걸고 턴을 끝냈다. bg 세션은 턴을 끝내도
살아 있어, #2344 머지 뒤 머지 재개가 대기자 #2348 을 `issues._auto_launch` 로 띄우려다 「산 세션 하나」 가드에
`launch-blocked` 로 막혔고 다시 깨울 이벤트가 없어 50분 넘게 서 있었다.

고친 뒤: 대기자에 산 세션이 있으면 띄우지 않고 그 세션에 깨우기 글을 넣는다(`batch._wake_waiter_live`). 양 상태 매트릭스로
잰다 — 산 세션 있음(넣음·못 넣음·승인 창)과 없음(종전 발사), 곧 멈출 세션 하나뿐(인계 잠금 발사), 레지스트리 못 읽음.
발사(`issues._auto_launch`)·레지스트리·소켓 찾기·전달은 대역이다 — 발사 대역은 진짜 가드처럼 산 세션이 있으면 막는다."""
import pytest

import batch
import dispatch
import issues
import merge_worker
import notify
import peersock
import sessguard
import tracker

BG = "8ccb854f"
SHA = "efa907b1234567"


@pytest.fixture
def notes(monkeypatch):
    """알림 대역 — 종류·제목·본문을 모은다(통지 보류 설정과 상관없이 무엇을 내려 했나를 잰다)."""
    sent = []
    monkeypatch.setattr(notify, "emit", lambda kind, title, **kw: sent.append(
        {"kind": kind, "title": title, "body": kw.get("body", "")}) or True)
    return sent


@pytest.fixture
def registry(monkeypatch):
    rows = []
    monkeypatch.setattr(sessguard, "registry_rows", lambda *a, **k: list(rows))
    return rows


@pytest.fixture
def launches(monkeypatch, registry):
    """발사 대역 — 진짜 가드(`sessguard.check_start`)처럼 caller 말고 산 세션이 있으면 `launch-blocked` 다."""
    seen = []

    def _launch(conn, iid, last, **k):
        seen.append({"iid": iid, **k})
        live = [s for s in sessguard.live_bound(conn, iid, registry) if s["bg"] != k.get("caller")]
        if live:
            return f"launch-blocked: 이 이슈에 산 세션이 있다 — {sessguard.describe(live)}"
        return "launched · zzzz9999 (머지 재개)"
    monkeypatch.setattr(issues, "_auto_launch", _launch)
    return seen


@pytest.fixture
def chats(monkeypatch):
    sent = []
    monkeypatch.setattr(dispatch, "post_chat", lambda sock, text, **k: sent.append((sock, text)) or "ok")
    return sent


def _live(registry, bg=BG, status="idle"):
    registry.append({"sid": f"sid-{bg}", "bg": bg, "pid": 1, "status": status, "status_at": 0,
                     "sock": f"/tmp/{bg}.sock"})


def _sock_of(monkeypatch, bg=BG):
    monkeypatch.setattr(batch, "_decision_live_session",
                        lambda c, i, only=None: {"bg": bg, "sid": f"sid-{bg}", "sock": f"/tmp/{bg}.sock", "status": "idle"})


def _pair(conn):
    """상대 이슈(머지되는 쪽)와 `--wait` 로 그 머지를 기다리는 대기자 — 대기자에는 `--wait` 를 건 세션이 붙어 있다."""
    rival = tracker.create(conn, "상대 판", size="M")
    waiter = tracker.create(conn, "기다리는 판", size="M", tags="wait:merge")
    assert tracker.add_dep(conn, waiter, rival, allow_done=True) is None
    tracker.add_session(conn, waiter, "t", bg_id=BG, claude_sid=f"sid-{BG}", origin="launch")
    return rival, waiter


def _tags(conn, iid):
    return (tracker.get(conn, iid)["tags"] or "").split(",")


def _logs(conn, iid):
    return [r["text"] for r in tracker.logs(conn, iid)]


# ── 산 세션이 있다 ──────────────────────────────────────────────────

def test_live_waiter_session_gets_wake_not_launch(conn, registry, launches, chats, monkeypatch):
    """12-04 #2348 재현 — 고치기 전에는 발사가 `launch-blocked` 로 끝나고 아무것도 깨우지 않았다."""
    rival, waiter = _pair(conn)
    _live(registry)
    _sock_of(monkeypatch)

    r = batch.resume_on_merge(rival, SHA, branch="i1-rival", conn=conn)

    assert launches == []
    assert len(chats) == 1 and chats[0][0] == f"/tmp/{BG}.sock"
    text = chats[0][1]
    assert f"#{rival} 의 머지가 착지했다({SHA[:10]})" in text
    assert f"{{wd_bin}}/merge-request {waiter} <브랜치>" in text      # 자리표시자는 전달 처리기가 채운다
    assert "wait:merge" not in _tags(conn, waiter)
    assert (r[0], r.delivered) == (0, 1)
    assert f"#{waiter} delivered — 산 세션 {BG} 에 깨우기 글을 전했다" in r[1]
    assert any(t.startswith(f"[머지 재개] #{rival} i1-rival 머지 완료({SHA[:7]}) — 산 세션 {BG} 에 깨우기 글을 전했다")
               for t in _logs(conn, waiter))
    assert not any("launch-blocked" in t for t in _logs(conn, waiter))


def test_busy_waiter_session_also_gets_wake(conn, registry, launches, chats, monkeypatch):
    """일하는 중으로 보이는 세션(실측 8ccb854f 의 표시)도 같다 — 글은 그 세션의 다음 턴에 들어간다."""
    rival, waiter = _pair(conn)
    _live(registry, status="busy")
    _sock_of(monkeypatch)
    r = batch.resume_on_merge(rival, SHA, conn=conn)
    assert launches == [] and len(chats) == 1 and r.delivered == 1


def test_delivery_failure_keeps_tag_and_logs_failure(conn, registry, launches, monkeypatch, notes):
    rival, waiter = _pair(conn)
    _live(registry)
    _sock_of(monkeypatch)

    def _boom(sock, text, **k):
        raise peersock.PeerError("연결 거절")
    monkeypatch.setattr(dispatch, "post_chat", _boom)

    r = batch.resume_on_merge(rival, SHA, conn=conn)

    assert launches == [] and r.delivered == 0 and r[0] == 0
    assert "wait:merge" in _tags(conn, waiter)
    line = next(t for t in _logs(conn, waiter) if t.startswith("[머지 재개 실패]"))
    assert f"산 세션 {BG} 전달 실패: 연결 거절" in line and "태그 유지" in line
    assert any(n["kind"] == "merge_resume" and "전달 실패" in n["body"] for n in notes)


def test_socket_pointing_elsewhere_is_failure(conn, registry, launches, chats, monkeypatch):
    """소켓 찾기가 이 이슈의 산 세션이 아닌 곳(다른 이슈로 옮긴 세션)을 가리키면 넣지 않는다."""
    rival, waiter = _pair(conn)
    _live(registry)
    monkeypatch.setattr(batch, "_decision_live_session", lambda c, i, only=None: None)
    batch.resume_on_merge(rival, SHA, conn=conn)
    assert chats == [] and launches == []
    assert "wait:merge" in _tags(conn, waiter)
    assert any("그 세션의 소켓을 못 찾았다" in t for t in _logs(conn, waiter))


def test_held_in_approval_window_notifies_and_keeps_tag(conn, registry, launches, chats, monkeypatch, notes):
    rival, waiter = _pair(conn)
    _live(registry)
    _sock_of(monkeypatch)
    monkeypatch.setattr(batch, "_post_live", lambda live, text: True)
    r = batch.resume_on_merge(rival, SHA, conn=conn)
    assert launches == [] and r.delivered == 0
    assert "wait:merge" in _tags(conn, waiter)
    assert any(t.startswith("[머지 재개 실패]") and "승인 창에 걸렸다" in t for t in _logs(conn, waiter))
    assert any(n["kind"] == "decision_resume" and "승인 창에 걸림" in n["title"] for n in notes)


# ── 산 세션이 없다 / 곧 멈춘다 / 모른다 ─────────────────────────────────

def test_no_live_session_launches_as_before(conn, registry, launches, chats):
    rival, waiter = _pair(conn)
    r = batch.resume_on_merge(rival, SHA, conn=conn)
    assert [x["iid"] for x in launches] == [waiter] and "caller" not in launches[0]
    assert chats == [] and (r[0], r.delivered) == (1, 0)
    assert "wait:merge" not in _tags(conn, waiter)


def test_only_stopping_session_launches_with_caller(conn, registry, launches, chats):
    """정지가 큐에 선 세션 하나뿐이면 글을 넣지 않는다(곧 멈춘다) — 그 세션을 가드에서 빼고 인계 잠금으로 띄운다."""
    rival, waiter = _pair(conn)
    _live(registry)
    dispatch.schedule_stop(conn, BG, issue_id=waiter)
    r = batch.resume_on_merge(rival, SHA, conn=conn)
    assert chats == []
    assert len(launches) == 1 and launches[0]["caller"] == BG and launches[0]["lease_kind"] == "continue"
    assert r[0] == 1


def test_registry_error_falls_to_launch_guard(conn, launches, chats, monkeypatch):
    """레지스트리를 못 읽으면 넣지 않고 발사로 넘긴다 — 발사 가드가 같은 조회로 fail-closed 거절하고 그 줄을 남긴다."""
    def _broken(*a, **k):
        raise sessguard.RegistryError("폴더를 못 읽음")
    monkeypatch.setattr(sessguard, "registry_rows", _broken)
    rival, waiter = _pair(conn)
    batch.resume_on_merge(rival, SHA, conn=conn)
    assert chats == [] and [x["iid"] for x in launches] == [waiter]


# ── 머지된 이슈 로그의 머리 ──────────────────────────────────────────

def test_worker_head_counts_delivered_as_success(conn, registry, launches, chats, monkeypatch):
    """대기 후속을 산 세션에 깨웠으면 머지된 이슈 로그가 `[머지 재개 실패]` 로 서지 않는다 — 실패 머리는 이슈 상세의
    「자동 길이 못 띄운」 줄과 끊긴 사슬 점검에 선다."""
    rival, waiter = _pair(conn)
    _live(registry)
    _sock_of(monkeypatch)
    merge_worker._resume_waiters(conn, {"id": 0, "issue_id": rival, "branch": "i1-rival", "pan": 0, "base": "main"},
                                 SHA)
    heads = [t for t in _logs(conn, rival) if "대기 후속" in t]
    assert len(heads) == 1 and heads[0].startswith("[머지 재개] 대기 후속 0건 발사 — "), heads
