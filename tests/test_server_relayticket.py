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


# ── 손님 표(이슈 #20059 판 4) ─────────────────────────────────────────

def _guest(b, sess="g1", share=7, now=100, until=10**9, **kw):
    return b.issue(sess, 1, "alice", "/show/k/", now, viewer_id=kw.pop("viewer_id", 2), share=share, until=until, **kw)


def test_owner_ticket_defaults():
    t = _book().issue("s1", 1, "alice", "/p", 50)
    assert (t.viewer_id, t.share, t.write, t.anon) == (0, 0, True, False)
    assert (t.expires, t.checked) == (50 + relayproto.TICKET_TTL_SEC, 50)


def test_guest_ticket_expiry_and_first_check():
    b, ttl = _book(), relayproto.TICKET_TTL_SEC
    assert _guest(b, "g1", until=100 + ttl + 9).expires == 100 + ttl            # 로그인한 손님 — 12시간과 기한 중 이른 쪽
    assert _guest(b, "g2", until=130).expires == 130
    week = 100 + 7 * 86400
    assert _guest(b, "link:x", until=week, viewer_id=0, anon=True).expires == week   # 링크 — 기한 그대로
    assert all(t.checked == 0 for t in b._by_value.values())                    # 첫 쓰기에서 공유가 산 줄 다시 본다
    t = _guest(b, "g3", until=130)
    assert b.get(t.value, 129) is t and b.get(t.value, 130) is None


def test_book_key_keeps_consoles_and_shares_apart():
    """같은 세션·같은 앞부분이라도 콘솔 주인이 다르거나 공유가 다르면 다른 표다 — 보기 표가 쓰기 표로 되살지 않는다."""
    b = _book()
    own = b.issue("g1", 2, "bob", "/show/k/", 100, viewer_id=2)
    view, write = _guest(b, share=7, write=False), _guest(b, share=8, write=True)
    assert len({own.value, view.value, write.value}) == 3
    assert (view.write, write.write) == (False, True)
    assert _guest(b, share=7, write=False) is view
    b.drop_shares([7])
    assert b.get(view.value, 101) is None and b.get(write.value, 101) is write and b.get(own.value, 101) is own
    assert _guest(b, share=7).value != view.value


def test_drop_user_person_and_shares_scope():
    def fill():
        b = _book()
        return b, {"alice": b.issue("a", 1, "alice", "/show/k/", 100, viewer_id=1),
                   "bob@alice": _guest(b, "g1", share=7, viewer_id=2),
                   "carol@alice": _guest(b, "g2", share=8, viewer_id=3),
                   "link@alice": _guest(b, "link:x", share=9, viewer_id=0, anon=True),
                   "bob": b.issue("g1", 2, "bob", "/show/k/", 100, viewer_id=2)}

    def live(b, ts):
        return {k for k, t in ts.items() if b.get(t.value, 101) is t}
    b, ts = fill()
    b.drop_user(2)                                             # 콘솔 주인 기준 — bob 이 손님인 표는 산다
    assert live(b, ts) == set(ts) - {"bob"}
    b, ts = fill()
    b.drop_person(2)                                           # 주인이거나 보는 사람
    assert live(b, ts) == set(ts) - {"bob", "bob@alice"}
    b, ts = fill()
    b.drop_person(1)
    assert live(b, ts) == {"bob"}
    b, ts = fill()
    b.drop_shares([7, 9])
    assert live(b, ts) == {"alice", "carol@alice", "bob"}
    b, ts = fill()
    b.drop_shares([])
    b.drop_shares([0])                                         # 0 은 공유가 아니다 — 주인 표를 쓸어 내지 않는다
    b.drop_person(0)                                           # 로그인 없는 손님은 사람이 아니다
    assert live(b, ts) == set(ts)


def test_link_tickets_are_capped_per_share_oldest_first():
    b, n = _book(), relayticket.LINK_TICKETS_MAX
    assert n == 300
    person, other = _guest(b, "g1", share=7), _guest(b, "link:other", share=8, viewer_id=0, anon=True)
    made = [_guest(b, f"link:{i}", share=7, viewer_id=0, anon=True) for i in range(n + 2)]
    live = [t for t in made if b.get(t.value, 101) is t]
    assert live == made[2:]                                    # 먼저 낸 둘이 나갔다
    assert b.get(person.value, 101) is person and b.get(other.value, 101) is other
    assert _guest(b, f"link:{n}", share=7, viewer_id=0, anon=True) is made[n]      # 있던 표를 다시 열면 아무도 안 나간다
    assert b.get(made[2].value, 101) is made[2] and len(b._by_key) == len(b._by_value)
