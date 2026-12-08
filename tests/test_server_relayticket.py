"""서버 표 장부(`server/relayticket.py`) — 이슈 #20059 판 1. 장부 단위 시험(훅과 맞물림은 `test_server_relay.py`)."""
import relayproto

from server import relayticket


def _book():
    b = relayticket.Book()
    return b


def test_issue_reuses_same_session_and_prefix():
    b = _book()
    t1 = b.issue("s1", 1, "alice", "/c/alice/~", 0)
    t2 = b.issue("s1", 1, "alice", "/c/alice/~", 5)
    assert t1.value == t2.value and len(t1.value) == 32
    t3 = b.issue("s1", 1, "alice", "/c/alice/other", 5)
    assert t3.value != t1.value
    assert b.get(t1.value, 6) is t1 and b.get(t3.value, 6) is t3


def test_expired_ticket_is_gone():
    b = _book()
    t = b.issue("s1", 1, "alice", "/p", 0)
    assert b.get(t.value, relayproto.TICKET_TTL_SEC + 1) is None
    assert b.get(t.value, 0) is None                       # 지운 뒤라 시각을 되돌려도 없다


def test_viewer_is_stable_across_reissue():
    b = _book()
    old = b.issue("s1", 1, "alice", "/p", 0)
    new = b.issue("s1", 1, "alice", "/p", relayproto.TICKET_TTL_SEC + 1)
    assert new.value != old.value and new.viewer == old.viewer
    assert len(new.viewer) == 32
    assert b.issue("s2", 1, "alice", "/p", 0).viewer != old.viewer


def test_drop_session_keeps_other_browser():
    b = _book()
    t1 = b.issue("s1", 1, "alice", "/p", 0)
    t2 = b.issue("s2", 1, "alice", "/p", 0)
    b.drop_session("s1")
    assert b.get(t1.value, 1) is None and b.get(t2.value, 1) is t2


def test_drop_user_and_all():
    b = _book()
    a = b.issue("s1", 1, "alice", "/p", 0)
    c = b.issue("s3", 2, "bob", "/p", 0)
    b.drop_user(1)
    assert b.get(a.value, 1) is None and b.get(c.value, 1) is c
    b.drop_all()
    assert b.get(c.value, 1) is None


def test_issue_sweeps_expired_tickets():
    b = _book()
    olds = [b.issue(f"s{i}", 1, "alice", f"/p{i}", 0) for i in range(4)]
    assert len(b) == 4
    keep = b.issue("s9", 1, "alice", "/keep", relayproto.TICKET_TTL_SEC - 1)
    new = b.issue("s9", 1, "alice", "/new", relayproto.TICKET_TTL_SEC + 1)
    assert len(b) == 2 and len(b._by_key) == 2             # 만료된 넷은 두 맵에서 다 빠졌다
    assert all(b.get(o.value, relayproto.TICKET_TTL_SEC + 1) is None for o in olds)
    assert b.get(keep.value, relayproto.TICKET_TTL_SEC + 1) is keep and b.get(new.value, relayproto.TICKET_TTL_SEC + 1) is new
