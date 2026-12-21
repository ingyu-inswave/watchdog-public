"""결정 답에 붙인 그림 아닌 파일(이슈 #20600) — 이슈 첨부로 남고, 답을 받는 세션이 이름과 저장 경로를 그림과 똑같이 받고, 기록에는 이름
있는 링크로 보인다. 이미 저장된 그림만 있는 꼬리는 전과 같이 읽힌다."""
import pytest

import batch
import decisions as dmod
import issue_file
import talkmine
import tracker

PNG = b"\x89PNG\r\n\x1a\n" + b"0" * 64
NAME = "점검·결과 (3차).log"            # 가운뎃점·빈칸·괄호가 든 이름


@pytest.fixture()
def conn(tmp_path, monkeypatch):
    monkeypatch.setattr(tracker, "DB_PATH", tmp_path / "t.db")
    c = tracker.connect()
    yield c
    c.close()


def _f(name, data):
    return {"name": "img", "filename": name, "data": data}


def _answered(conn, form, files):
    iid = tracker.create(conn, "파일 답 시험", size="S")
    did = tracker.add_decision(conn, iid, title="어느 쪽", body="b", options=["가", "나"])
    code, body, _loc = dmod.handle_answer(did, form, files)
    assert code == 200, body
    return iid, tracker.get_decision(conn, did), {f["name"]: f for f in tracker.files_for(conn, iid)}


def test_mixed_answer_carries_both_tails_to_every_reader(conn):
    iid, row, got = _answered(conn, {"opt": ["2"]}, [_f(NAME, b"log"), _f("a.png", PNG)])
    assert got[NAME]["note"] == f"결정 {iid}.1 답 파일" and got["a.png"]["note"] == f"결정 {iid}.1 답 그림"
    text, tail = dmod.split_answer_tail(row["answer"])
    assert text == "2) 나"
    line = f"{NAME}(#{got[NAME]['id']}) → {issue_file.path_for(iid, got[NAME]['id'])}"
    assert tail.startswith("답 그림 1장(Read 도구로 열어 봐라): a.png(#") and " — 답 파일 1개(형식을 확인하고 읽어라" in tail and line in tail
    assert any(e["text"].startswith("[결정] 어느 쪽 → 2) 나") and line in e["text"] for e in tracker.logs(conn, iid))   # 새 회차
    assert line in batch._decision_answer_text(conn, iid)                                                                # 산 세션
    assert issue_file.read(conn, iid, got[NAME]["id"]) == b"log"
    assert dmod.answer_attached(row["answer"]) == ([("a.png", got["a.png"]["id"])], [(NAME, got[NAME]["id"])])


@pytest.mark.parametrize("files,only,label", [
    ([_f("r.zip", b"PK12")], dmod.FILE_ONLY_TEXT, "파일 1개"),
    ([_f("r.zip", b"PK12"), _f("a.png", PNG)], dmod.BOTH_ONLY_TEXT, "그림 1장 · 파일 1개"),
    ([_f("a.png", PNG)], dmod.IMAGE_ONLY_TEXT, "그림 1장")])
def test_files_alone_are_an_answer_but_not_typed_text(conn, files, only, label):
    iid, row, _got = _answered(conn, {}, files)
    assert dmod.answer_html(row) == f"{only} · {label}"
    assert dmod.typed_text(row) == ""
    log = [e["text"] for e in tracker.logs(conn, iid) if e["text"].startswith("[결정]")][0]
    assert dmod.log_line_text(log) == f"[결정] 어느 쪽 → {only} — 답 {label}"


def test_record_shows_named_link_not_a_picture_box(conn):
    iid, row, got = _answered(conn, {"text": ["이걸 봐"]}, [_f("<b>.log", b"x"), _f("a.png", PNG)])
    fid = got["<b>.log"]["id"]
    html = dmod.answer_strip(row)
    assert f'<a class="dgot-f" href="/issues/{iid}/file/{fid}" download="&lt;b&gt;.log">' in html and "&lt;b&gt;.log" in html and "<b>" not in html
    assert html.count("tm-shot") == 1 and f"/file/{fid}/img" not in html
    issue_file.delete(conn, iid, fid)
    gone = dmod.gone_map(conn, [row])[row["id"]]
    html = dmod.answer_strip(row, gone)
    assert f'/file/{fid}"' not in html and dmod.GOT_FILE_GONE in html and "&lt;b&gt;.log" in html
    assert "tm-shot" not in dmod.answer_got_html(iid, dmod.answer_files_suffix([], [("r.pdf", 7, "/x/7")]))


def test_my_words_list_says_which_attachments_are_pictures(conn):
    iid, _row, got = _answered(conn, {"text": ["이걸 봐"]}, [_f("r.pdf", b"%PDF"), _f("a.png", PNG)])
    item = talkmine.dec_items(conn, iid, threads=[])[0]
    assert item["files"] == [{"id": got["a.png"]["id"], "name": "a.png", "img": True},
                             {"id": got["r.pdf"]["id"], "name": "r.pdf", "img": False}]


def test_old_picture_tail_and_quoted_file_tail_read_as_before():
    old = "이걸로 — 답 그림 2장(Read 도구로 열어 봐라): a.png(#31) → /x/31 · b.png(#32) → /x/32"
    assert dmod.split_answer_tail(old) == ("이걸로", old[len("이걸로 — "):])
    assert dmod.answer_attached(old) == ([("a.png", 31), ("b.png", 32)], [])
    assert dmod.log_line_text("[결정] 물음 → " + old) == "[결정] 물음 → 이걸로 — 답 그림 2장"
    # 사람이 옛 답의 파일 꼬리를 글에 옮겨 적고 그림을 붙였으면 끝의 그림 꼬리만 꼬리다
    quoted = "전에 — 답 파일 1개" + dmod._FILE_NOTE[1:] + "x.log(#9) → /x/9"
    assert dmod.answer_attached(quoted + " — 답 그림 1장(Read 도구로 열어 봐라): a.png(#31) → /x/31") == ([("a.png", 31)], [])
    # 그림 꼬리를 옮겨 적고 딴 글을 더 쓴 뒤 파일을 붙였으면 끝의 파일 꼬리만 꼬리다
    mine = "전에 — 답 그림 1장(Read 도구로 열어 봐라): a.png(#31) → /x/31 그리고 새 글"
    assert dmod.split_answer_tail(mine + dmod.answer_files_suffix([], [("x.log", 9, "/x/9")]))[0] == mine
    assert dmod.split_answer_tail("A안 — 답 파일 보고 정함") == ("A안 — 답 파일 보고 정함", "")


def test_limits_are_the_chat_limits(conn, monkeypatch):
    iid = tracker.create(conn, "상한", size="S")
    did = tracker.add_decision(conn, iid, title="어느 쪽", body="b", options=["가", "나"])
    monkeypatch.setattr(issue_file, "MAX_UPLOAD_FILES", 2)
    code, body, _ = dmod.handle_answer(did, {}, [_f(f"{i}.txt", b"x") for i in range(3)])
    assert code == 400 and body == "파일은 한 번에 2개까지다" and not tracker.files_for(conn, iid)
    monkeypatch.setattr(issue_file, "MAX_FILE_BYTES", 4)
    code, body, _ = dmod.handle_answer(did, {}, [_f("big.zip", b"12345")])
    assert code == 400 and "big.zip" in body and tracker.get_decision(conn, did)["state"] == "open"
