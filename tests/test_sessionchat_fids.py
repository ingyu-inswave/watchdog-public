"""고친 글의 첨부를 다시 싣는 폼 칸 `fids`(이슈 #20289 — 고치기로 글 칸에 돌아온 이 이슈 첨부 번호)."""
import pytest

import issue_file
import sessionchat
import sessionchat_data as sd
import tracker


@pytest.fixture(autouse=True)
def _kst():
    with sd.pinned_tz("Asia/Seoul"):
        yield


def _send(conn, iid, form, files=(), posts=None):
    posts = [] if posts is None else posts

    def post(sock, text, **kw):
        posts.append((sock, text))
    return sessionchat.send(conn, iid, form, list(files), agents=sd.live(), agents_err="",
                            agents_all=lambda: ([], ""), resume=None,
                            lookup=lambda s: {"pid": 4242, "sock": "/tmp/s.sock", "status": "idle", "cwd": "/tmp", "name": "t"},
                            post=post, sock_exists=lambda p: True, now=sd.NOW)


def _last(conn):
    return dict(conn.execute("SELECT * FROM issue_session_chat ORDER BY id DESC LIMIT 1").fetchone())


def test_form_fids_alone_reuse_the_files(conn):
    iid = sd.issue_with_session(conn)
    fid = issue_file.save(conn, iid, "a.png", sd.PNG)
    posts = []
    code, obj = _send(conn, iid, {"sid": [sd.SID], "text": ["다시"], "fids": [str(fid)]}, posts=posts)
    assert code == 200 and obj["state"] == "sent"
    assert _last(conn)["fids"] == str(fid) and len(tracker.files_for(conn, iid)) == 1
    assert issue_file.path_for(iid, fid) in posts[0][1]


def test_form_fids_and_an_upload_keep_both(conn):
    iid = sd.issue_with_session(conn)
    fid = issue_file.save(conn, iid, "a.png", sd.PNG)
    posts = []
    code, obj = _send(conn, iid, {"sid": [sd.SID], "text": ["둘"], "fids": [str(fid)]},
                      [{"name": "img", "filename": "b.png", "data": sd.PNG}], posts=posts)
    assert code == 200
    new = max(f["id"] for f in tracker.files_for(conn, iid))
    assert _last(conn)["fids"] == f"{fid},{new}"
    assert issue_file.path_for(iid, fid) in posts[0][1] and issue_file.path_for(iid, new) in posts[0][1]
    log = conn.execute("SELECT text FROM issue_log WHERE issue_id=? ORDER BY id DESC LIMIT 1", (iid,)).fetchone()[0]
    assert "이미지 2장" in log


@pytest.mark.parametrize("raw", ["1,a", "-1", "１"])
def test_bad_form_fids_are_400(conn, raw):
    iid = sd.issue_with_session(conn)
    code, obj = _send(conn, iid, {"sid": [sd.SID], "text": ["x"], "fids": [raw]})
    assert code == 400 and "첨부 번호" in obj["error"]


def test_form_fids_of_another_issue_are_400(conn):
    iid = sd.issue_with_session(conn)
    other = tracker.create(conn, "남의 이슈", size="S")
    fid = issue_file.save(conn, other, "x.png", sd.PNG)
    code, obj = _send(conn, iid, {"sid": [sd.SID], "text": ["x"], "fids": [str(fid)]})
    assert code == 400 and "이 이슈의 첨부가 아닌" in obj["error"]
    assert conn.execute("SELECT COUNT(*) FROM issue_session_chat").fetchone()[0] == 0
