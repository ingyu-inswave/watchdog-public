"""결정 답 그림(이슈 #2394) — 결정 페이지·이슈 화면 결정 카드의 답에 그림을 붙이면 그 이슈의 첨부로 남고, 답을 받는
세션(산 세션 전달 글·새 회차의 `issue-decisions`·발사문 로그 창)이 저장 경로로 그 그림을 연다."""
import io
import os
import urllib.error
import urllib.parse
import urllib.request

import pytest

import batch
import console
import decisions as dmod
import issue_file
import tracker
from helpers import LiveConsole

PNG = (b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01\x08\x06\x00\x00\x00\x1f\x15\xc4\x89"
       b"\x00\x00\x00\rIDATx\x9cc\xf8\x0f\x00\x00\x01\x01\x00\x05\x18\xd8N\x00\x00\x00\x00IEND\xaeB`\x82")
JPEG = b"\xff\xd8\xff\xe0\x00\x10JFIF\x00\x01" + b"\x00" * 64 + b"\xff\xd9"
BOUNDARY = "----WebKitFormBoundaryD2394"


@pytest.fixture()
def conn(monkeypatch, tmp_path):
    monkeypatch.setattr(issue_file, "FILES_DIR", str(tmp_path / "files"))
    monkeypatch.setattr(batch, "resume_on_decision", lambda *a, **k: ("", ""))
    c = tracker.connect()
    try:
        yield c
    finally:
        c.close()


def _decision(conn, options=("가", "나")):
    iid = tracker.create(conn, "그림 답 시험", size="S")
    did = tracker.add_decision(conn, iid, title="어느 쪽", body="b", options=list(options))
    return iid, did


def _img(name, data):
    return {"name": "img", "filename": name, "data": data}


def test_answer_with_option_and_images_saves_attachments_and_paths(conn):
    iid, did = _decision(conn)
    code, _b, loc = dmod.handle_answer(did, {"opt": ["2"]}, [_img("사진.png", PNG), _img("image.jpg", JPEG)])
    assert code == 200 and loc
    row = tracker.get_decision(conn, did)
    files = tracker.files_for(conn, iid)
    assert len(files) == 2
    assert all(f["note"] == f"결정 {iid}.1 답 그림" for f in files)
    text, img = dmod.split_answer_tail(row["answer"])
    assert text == "2) 나" and row["answer_opt"] == 2
    assert img.startswith("답 그림 2장(Read 도구로 열어 봐라): ")
    for f in files:
        p = issue_file.path_for(iid, f["id"])
        assert p in img and os.path.isfile(p)
    # 로그 줄(새 회차 발사문의 로그 창)에도 경로가 실린다
    logs = [e["text"] for e in tracker.logs(conn, iid)]
    assert any(t.startswith("[결정] 어느 쪽 → 2) 나 — 답 그림 2장") for t in logs)


def test_image_only_answer_is_accepted(conn):
    iid, did = _decision(conn)
    code, _b, _loc = dmod.handle_answer(did, {}, [_img("a.png", PNG)])
    assert code == 200
    row = tracker.get_decision(conn, did)
    assert row["state"] == "answered"
    assert dmod.split_answer_tail(row["answer"])[0] == "(그림으로 답했다)"


def test_file_that_cannot_be_taken_rejects_whole_answer_and_saves_nothing(conn):
    """못 받는 파일(빈 파일)이 하나라도 있으면 답도 다른 파일도 저장하지 않는다 — 대화 첨부와 같은 규칙(`prepare_files`)."""
    iid, did = _decision(conn)
    code, body, _loc = dmod.handle_answer(did, {"text": ["이걸로"]},
                                          [_img("a.png", PNG), _img("메모.txt", b"")])
    assert code == 400 and "메모.txt" in body
    assert tracker.get_decision(conn, did)["state"] == "open"
    files = tracker.files_for(conn, iid)
    assert files == [] or len(files) == 0


def test_validation_error_before_saving_images(conn):
    """번호가 범위 밖이면 그림을 저장하기 전에 거절한다 — 거절된 답의 그림이 첨부로 남지 않는다."""
    iid, did = _decision(conn)
    code, _b, _loc = dmod.handle_answer(did, {"opt": ["9"]}, [_img("a.png", PNG)])
    assert code == 400
    files = tracker.files_for(conn, iid)
    assert len(files) == 0


def test_answer_without_images_is_unchanged(conn):
    iid, did = _decision(conn)
    code, _b, _loc = dmod.handle_answer(did, {"text": ["그냥 글"]})
    assert code == 200
    assert tracker.get_decision(conn, did)["answer"] == "그냥 글"


def test_live_session_text_carries_full_image_paths(conn):
    """산 세션 글은 답을 80자에서 자른다 — 그림 꼬리는 잘리지 않고 따로 실린다."""
    iid, did = _decision(conn)
    dmod.handle_answer(did, {"text": ["가" * 120]}, [_img("a.png", PNG)])
    msg = batch._decision_answer_text(conn, iid)
    f = tracker.files_for(conn, iid)[0]
    assert issue_file.path_for(iid, f["id"]) in msg
    assert "답 그림 1장(Read 도구로 열어 봐라)" in msg
    assert "가" * 81 not in msg


def test_answer_html_counts_and_strip_shows_attachments_instead_of_paths(conn):
    """이슈 #2403 판단 25 — 결정 화면 기록 보기의 답 글은 「· 그림 n장」, 그림은 곁의 48px 줄(`answer_strip`)이 덮개 칸으로."""
    iid, did = _decision(conn)
    dmod.handle_answer(did, {"opt": ["1"]}, [_img("a.png", PNG)])
    row = tracker.get_decision(conn, did)
    html = dmod.answer_html(row)
    f = tracker.files_for(conn, iid)[0]
    assert html == "1) 가 · 그림 1장"
    strip = dmod.answer_strip(row)
    assert f'data-shot="/issues/{iid}/file/{f["id"]}/img"' in strip
    assert issue_file.path_for(iid, f["id"]) not in html + strip


def test_open_row_free_form_still_takes_multipart_but_has_no_picker(conn):
    """이슈 #2403 판단 26·35 — 정보 면 「그림 붙이기」 칸(#2394 `_img_pick`)은 걷었다. 「이 글로 답」 폼은 multipart 그대로라
    서버가 받는 `img` 파트(`console._post_decision_answer`)는 막히지 않는다."""
    iid, did = _decision(conn)
    row = tracker.get_decision(conn, did)
    html = dmod._open_row("tok", row, dmod.decision_model(row), af="", dk="", kept="")
    assert f'id="dfree{did}"' in html and 'enctype="multipart/form-data"' in html
    assert 'type="file"' not in html and "dimg" not in html and "그림 붙이기" not in html
    assert not hasattr(dmod, "_img_pick")


@pytest.mark.parametrize("default_opt", [None, 1])
def test_open_row_links_to_talk_card_instead_of_picker(conn, default_opt):
    """정보 면 결정 카드의 그림 칸 자리는 「글·파일로 답하기 — 대화에서」 한 줄(그 결정에서 대화 결정 카드를 편다). 답 단추는
    그대로다 — 제안 있는 결정은 접이 밖, 직접 답할 결정은 꼬리 줄 뒤."""
    iid = tracker.create(conn, "제안 결정", size="S")
    did = tracker.add_decision(conn, iid, title="t", body="b", options=["가", "나"], default_opt=default_opt)
    row = tracker.get_decision(conn, did)
    m = dmod.decision_model(row)
    html = dmod._open_row("tok", row, m, af="", dk="", kept="")
    link = f'<a class="totalk" href="/issues/{iid}/talk#dec-{did}">'
    assert link in html and dmod.TALK_ANSWER in html
    assert 'name="opt" value="1"' in html
    if m["proposal"]:
        assert html.index(link) < html.index('<details class="more">') and "제안대로 답</button>" in html


# --- 라우트 — do_POST 의 multipart·urlencoded 두 갈래를 진짜 소켓 위에서 지나간다

def _multipart(fields, files):
    buf = io.BytesIO()
    for k, v in fields.items():
        buf.write(f'--{BOUNDARY}\r\nContent-Disposition: form-data; name="{k}"\r\n\r\n{v}\r\n'.encode())
    for name, filename, data in files:
        buf.write(f'--{BOUNDARY}\r\nContent-Disposition: form-data; name="{name}"; '
                  f'filename="{filename}"\r\nContent-Type: application/octet-stream\r\n\r\n'.encode())
        buf.write(data + b"\r\n")
    buf.write(f"--{BOUNDARY}--\r\n".encode())
    return buf.getvalue(), f"multipart/form-data; boundary={BOUNDARY}"


def _post(base, path, body, ctype):
    req = urllib.request.Request(base + path, data=body, method="POST", headers={"Content-Type": ctype})

    class _NR(urllib.request.HTTPRedirectHandler):
        def redirect_request(self, *a, **kw):
            return None
    try:
        with urllib.request.build_opener(_NR).open(req, timeout=15) as r:
            return r.status, r.headers, r.read()
    except urllib.error.HTTPError as e:
        return e.code, e.headers, e.read()


@pytest.fixture()
def live(monkeypatch, conn):
    monkeypatch.setattr(console, "_read_token", lambda: "tok")
    with LiveConsole() as c:
        yield c


def test_route_multipart_answer_with_image(live, conn):
    iid, did = _decision(conn)
    body, ct = _multipart({"token": "tok", "opt": "1"}, [("img", "a.png", PNG)])
    code, hdr, _b = _post(live.base, f"/decisions/{did}/answer", body, ct)
    assert code == 302, _b[:300]
    row = tracker.get_decision(conn, did)
    assert row["answer_opt"] == 1 and "답 그림 1장" in row["answer"]


def test_route_urlencoded_answer_still_works(live, conn):
    iid, did = _decision(conn)
    body = urllib.parse.urlencode({"token": "tok", "text": "폼 답"}).encode()
    code, _h, _b = _post(live.base, f"/decisions/{did}/answer", body, "application/x-www-form-urlencoded")
    assert code == 302
    assert tracker.get_decision(conn, did)["answer"] == "폼 답"


def test_route_rejects_bad_token(live, conn):
    iid, did = _decision(conn)
    body, ct = _multipart({"token": "nope", "opt": "1"}, [("img", "a.png", PNG)])
    code, _h, _b = _post(live.base, f"/decisions/{did}/answer", body, ct)
    assert code == 403
    assert tracker.get_decision(conn, did)["state"] == "open"


def test_post_limit_is_upload_size_only_for_multipart():
    assert console.post_max_bytes("/decisions/5/answer", "multipart/form-data; boundary=x") == issue_file.MAX_UPLOAD_BYTES
    assert console.post_max_bytes("/decisions/5/answer", "application/x-www-form-urlencoded") == console.MAX_POST_BYTES
    assert console.post_max_bytes("/decisions/5/reopen", "application/x-www-form-urlencoded") == console.MAX_POST_BYTES


def test_rejected_file_name_is_escaped(conn):
    """오류 글은 text/html 로 나간다 — 사람이 고른 파일 이름이 태그로 먹히면 안 된다(리뷰 Important 1)."""
    iid, did = _decision(conn)
    code, body, _loc = dmod.handle_answer(did, {"opt": ["1"]}, [_img("<img src=x onerror=1>.txt", b"")])
    assert code == 400 and "<img" not in body and "&lt;img" in body


def test_human_text_with_marker_words_is_not_cut(conn):
    """사람이 글에 「— 답 그림」 을 써도 거기서 자르지 않는다 — 꼬리 머리 전체로 찾는다."""
    a = "A안 — 답 그림 보고 정함"
    assert dmod.split_answer_tail(a) == (a, "")
    iid, did = _decision(conn)
    dmod.handle_answer(did, {"text": [a]}, [_img("p.png", PNG)])
    row = tracker.get_decision(conn, did)
    assert dmod.split_answer_tail(row["answer"])[0] == a
    assert dmod.answer_html(row) == f"{a} · 그림 1장"


def test_timeline_answer_counts_and_strip_shows_tiles_not_paths(conn):
    """이슈 #2403 판단 25 — 정보 면 기록의 답 칸은 「· 그림 n장」, 그림은 물음 상자 접이 밖 48px 줄."""
    import timeline
    iid, did = _decision(conn)
    dmod.handle_answer(did, {"opt": ["1"]}, [_img("p.png", PNG)])
    d = dict(tracker.get_decision(conn, did))
    html = timeline._answer_html(d)
    fid = tracker.files_for(conn, iid)[0]["id"]
    assert html.endswith("가 · 그림 1장") and issue_file.path_for(iid, fid) not in html
    assert f'data-shot="/issues/{iid}/file/{fid}/img"' in timeline._answer_strip(d)


def test_answer_parts_count_shortens_the_tail_and_got_row_opens_in_overlay(conn):
    """이슈 #2403 판단 24 — 대화 흐름·대화 결정 카드는 꼬리를 「· 그림 n장」 하나로 줄이고, 곁의 48px 그림 줄이 `[data-flow]`
    로 묶인 `a.tm-shot[data-shot]` 이라 대화 면 덮개가 그 답의 그림만 넘긴다. 기록 보기(`count` 없음)는 링크 그대로다."""
    iid, did = _decision(conn)
    dmod.handle_answer(did, {"opt": ["1"]}, [_img(f"p{i}.png", PNG) for i in range(7)])
    ans = tracker.get_decision(conn, did)["answer"]
    fids = [f["id"] for f in tracker.files_for(conn, iid)]
    assert dmod.answer_parts(ans, iid, count=True) == "1) 가 · 그림 7장"
    assert "그림 1</a>" in dmod.answer_parts(ans, iid)
    assert [f for _n, f in dmod.answer_attached(ans)[0]] == sorted(fids)
    got = dmod.answer_got_html(iid, ans)
    assert got.startswith('<div class="dgot" data-flow>') and got.count('class="tm-shot"') == 7
    assert f'data-shot="/issues/{iid}/file/{min(fids)}/img"' in got and issue_file.path_for(iid, min(fids)) not in got
    assert got.count(" hidden") == 2 and '<span class="n">+3</span>' in got      # 다섯째 칸에 「+N」, 나머지는 숨은 채 목록에
    assert dmod.answer_got_html(iid, "그냥 답") == "" and dmod.answer_parts("그냥 답", iid, count=True) == "그냥 답"


def test_pasted_image_gets_answer_name(conn):
    iid, did = _decision(conn)
    dmod.handle_answer(did, {"opt": ["1"]}, [_img("image.png", PNG)])
    name = tracker.files_for(conn, iid)[0]["name"]
    assert name.startswith("answer-") and name.endswith(".png")
