"""팀으로 올려 번호가 바뀐 대화(이슈 #20544) — 옛 번호와 새 번호의 대화는 하나다.

운영에서 EdgeSquare 대화가 머지 큐로 올라가며 번호가 바뀌자 대화 글이 「세션 … 가 이 이슈에 커밋」 한 줄로 접히고, 목록은 닫힌 옛 번호를
말했다."""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import pytest  # noqa: E402

import commits  # noqa: E402
import migrate  # noqa: E402
import plainchat  # noqa: E402
import plainlist  # noqa: E402
import talk_data as tk  # noqa: E402
import talkfind  # noqa: E402
import talkflow  # noqa: E402
import talkmine  # noqa: E402
import talkview  # noqa: E402
import tracker  # noqa: E402
import transcript_data as td  # noqa: E402
from helpers import LiveConsole  # noqa: E402

FIRST = "주석 두 줄을 고쳐 줘"
MINE = "고친 뒤에 머지 큐로 올려 줘"


@pytest.fixture(autouse=True)
def _quiet(monkeypatch):
    monkeypatch.setattr(commits, "discover", lambda i: ([], ""))


@pytest.fixture
def conn():
    c = tracker.connect()
    yield c
    c.close()


def _seal(conn, old, new):
    (src,) = conn.execute("SELECT * FROM issue_session WHERE issue_id=?", (old,)).fetchall()
    conn.execute("INSERT INTO issue_session(issue_id, tmux, claude_sid, created, bg_id, origin, attached_at)"
                 " VALUES(?, ?, ?, ?, ?, 'promote', ?)", (new, src["tmux"], src["claude_sid"], src["created"], src["bg_id"], tk.loc(90)))
    conn.execute(migrate.MAP_SCHEMA)
    conn.commit()
    migrate.seal_one(conn, old, new, f"/issues/{new}")


@pytest.fixture
def moved(conn, tmp_path, monkeypatch):
    """대화 → 이슈 → 팀 번호. 사람 글 하나(파일 하나)는 올리기 전에 옛 번호로 보냈다 → (옛 번호, 새 번호, sid, 첨부 번호)."""
    import issue_file
    old, _ = plainchat.create(conn, FIRST, repo="none", nonce="")
    conn.execute("UPDATE issue SET created=? WHERE id=?", (tk.loc(-5), old))
    conn.commit()
    sid, _bg = tk.session(conn, old, 0, n=1)
    fid = issue_file.save(conn, old, "메모.txt", b"x")
    mid = "c0000000a"
    tk.chat(conn, old, 60, sid, mid, MINE, fids=(fid,))
    sent = f"[관제소 이슈 #{old} 대화 {mid} · 사용자가 보냄 · 2026-12-19 05:00]\n\n{MINE}"
    tk.transcript(tmp_path, monkeypatch, sid, [
        td.turn_user(FIRST + plainchat.tail(old), "p1", ts=tk.z(1)), td.answer("고쳤다.", ts=tk.z(30)),
        td.turn_user(sent, "p2", ts=tk.z(61)), td.answer("올렸다.", ts=tk.z(80))])
    plainchat.promote(conn, old, "주석 고침", body="무엇을 고쳤다")
    new = tracker.create(conn, "주석 고침", size="S", tags="repo:none")
    _seal(conn, old, new)
    return old, new, sid, fid


def _flow(conn, iid):
    code, h = talkview.render_flow(conn, iid, sid="", frm=tk.loc(-60), token="tok", agents={}, registry=(), now=tk.T0 + 3600)
    assert code == 200
    return h


@pytest.mark.parametrize("side", (0, 1))
def test_the_conversation_stands_on_both_numbers(conn, moved, side):
    old, new, _sid, fid = moved
    h = _flow(conn, moved[side])
    for text in (FIRST, "고쳤다.", MINE, "올렸다."):
        assert text in h, text
    assert talkview.SHARED_BTN not in h and h[h.index('class="sc-log"'):h.index('class="tk-pairx"')].count(MINE) == 1
    assert 'data-k="m:first"' in h and 'data-k="m:c0000000a"' in h
    assert f"/issues/{old}/file/{fid}" in h and f"/issues/{new}/file/{fid}" not in h        # 파일은 옛 번호에 있다


def test_my_messages_and_find_cover_both_numbers(conn, moved):
    _old, new, _sid, fid = moved
    ths = talkflow.threads(conn, new, agents={}, registry=())
    (it,) = talkmine.items(conn, new, threads=ths)
    assert it["text"] == MINE and [f["id"] for f in it["files"]] == [fid]
    assert talkmine.count(conn, new) == 1 and talkmine.version(conn, new).startswith("1:")
    assert MINE in str(talkfind.find(conn, new, "머지 큐로", agents={}, registry=()))


def test_a_session_shared_with_a_real_other_issue_still_folds(conn, moved):
    _old, new, _sid, _fid = moved
    other = tracker.create(conn, "남의 이슈", size="S", tags="repo:none")
    tracker.add_session(conn, other, "o", bg_id=talkflow.threads(conn, new, agents={}, registry=())[0]["bg"])
    assert talkflow.only_here(conn, new) == set() and talkview.SHARED_BTN in _flow(conn, new)


def test_list_row_names_the_team_number_and_its_state(conn, moved):
    old, new, _sid, _fid = moved

    def row():
        page = plainlist.build(conn, scope=None, agents={}, registry=lambda: [])
        return next(r for _n, rs in page.groups for r in rs if r.id == old)
    assert (row().issue_no, row().issue_closed) == (new, False)
    conn.execute("UPDATE issue SET state='done' WHERE id=?", (new,))
    conn.commit()
    assert (row().issue_no, row().issue_closed) == (new, True)


def test_old_addresses_open_the_team_number(conn, moved):
    old, new, _sid, _fid = moved
    with LiveConsole() as c:
        for path in (f"/talk/{old}", f"/issues/{old}/talk?wdiw=1", f"/issues/{old}/talk"):
            code, to, _b = c.get_raw(path)
            assert code in (302, 303) and to.split("?")[0].endswith(f"/issues/{new}/talk"), path
