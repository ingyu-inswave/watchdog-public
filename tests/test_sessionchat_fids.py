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


# ── 팀으로 올려 번호가 바뀐 대화(이슈 #20705) — 파일 행은 옛 번호에 남는다 ────────

def _promoted_with_file(conn):
    import migrate
    import teampromote
    old = sd.issue_with_session(conn)
    fid = issue_file.save(conn, old, "a.png", sd.PNG)
    new = tracker.create(conn, "올린 것", size="S")
    conn.execute(migrate.MAP_SCHEMA)
    conn.commit()
    teampromote.rebind_after_promote(conn, old, new)
    migrate.seal_one(conn, old, new, f"/issues/{new}")
    return old, new, fid


def test_old_number_file_goes_again_from_the_new_number(conn):
    old, new, fid = _promoted_with_file(conn)
    posts = []
    code, obj = _send(conn, new, {"sid": [sd.SID], "text": ["다시"], "fids": [str(fid)]}, posts=posts)
    assert code == 200 and obj["state"] == "sent", obj
    assert _last(conn)["fids"] == str(fid) and _last(conn)["issue_id"] == new
    assert issue_file.path_for(old, fid) in posts[0][1] and issue_file.path_for(new, fid) not in posts[0][1]
    info = sessionchat.chat_files(conn, new, [_last(conn)])
    assert info[fid] == ("a.png", True)                                   # 새 행에서도 지워진 파일이 아니다


def test_file_of_an_unrelated_issue_is_still_400_after_a_promotion(conn):
    _old, new, _fid = _promoted_with_file(conn)
    other = tracker.create(conn, "남의 이슈", size="S")
    theirs = issue_file.save(conn, other, "x.png", sd.PNG)
    code, obj = _send(conn, new, {"sid": [sd.SID], "text": ["x"], "fids": [str(theirs)]})
    assert code == 400 and "이 이슈의 첨부가 아닌" in obj["error"]
    assert sessionchat.chat_files(conn, new, [{"fids": str(theirs)}]) == {}


def test_temp_secretary_copies_an_old_number_file(conn):
    import tempsec
    _old, new, fid = _promoted_with_file(conn)
    assert tempsec._files(conn, new, {"fids": str(fid)}) == [("a.png", "image/", sd.PNG)]
