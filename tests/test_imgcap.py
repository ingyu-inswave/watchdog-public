"""imgcap — 첨부 그림을 줄인 사본(이슈 #20568 판 3)."""
import os
import shutil
import subprocess
import time
import urllib.request

import pytest

import decisions
import defaults
import imgcap
import issue_file
import issue_file_view
import plainchat
import sessionchat
import state_backup
import talkmedia
import teampush
import tracker
from helpers import LiveConsole

ff = pytest.mark.skipif(not shutil.which("ffmpeg"), reason="ffmpeg 없음")


@pytest.fixture
def conn():
    c = tracker.connect()
    yield c
    c.close()


def pic(tmp_path, w, h, kind="png"):
    p = tmp_path / f"{w}x{h}.{kind}"
    subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", f"testsrc=s={w}x{h}", "-frames:v", "1", "-y", str(p)], check=True)
    return p.read_bytes()


def with_exif(jpeg, turn):
    tiff = b"MM\0*\0\0\0\x08\0\x01\x01\x12\0\x03\0\0\0\x01" + turn.to_bytes(2, "big") + b"\0\0\0\0\0\0"
    seg = b"Exif\0\0" + tiff
    return jpeg[:2] + b"\xff\xe1" + (len(seg) + 2).to_bytes(2, "big") + seg + jpeg[2:]


def test_tokens_and_target():
    assert imgcap.tokens(1080, 2102) == 39 * 76 and imgcap.tokens(28, 28) == 1 and imgcap.tokens(29, 28) == 2
    for w, h in ((1080, 2102), (2560, 1440), (4032, 2268), (3000, 200), (1920, 1080)):
        for cap in (1000, 1500, 2000):
            got = imgcap.target(w, h, cap)
            if got is None:
                assert imgcap.tokens(w, h) <= cap
                continue
            assert cap * 0.93 <= imgcap.tokens(*got) <= cap                   # 상한 안에서 되도록 크게
            assert abs(got[0] / got[1] - w / h) / (w / h) < 0.01              # 비율이 그대로다
    assert imgcap.target(1080, 2102, 0) is None and imgcap.target(800, 600, 1500) is None
    assert imgcap.target(1280, 20000, 1500) is None                            # 긴 변 상한에서 이미 작다


@ff
@pytest.mark.parametrize("kind", ["png", "jpeg", "webp"])
def test_small_copy_keeps_original(conn, tmp_path, kind):
    iid = tracker.create(conn, "이슈", size="S")
    data = pic(tmp_path, 1080, 2102, kind)
    fid = issue_file.save(conn, iid, f"a.{kind}", data)
    p = imgcap.small(iid, fid)
    assert p == issue_file.small_path(iid, fid) and issue_file.read(conn, iid, fid) == data
    _k, w, h, _t = imgcap.info(p)
    assert (w, h) == imgcap.target(1080, 2102, 1500) and imgcap.tokens(w, h) <= 1500
    assert os.stat(p).st_mode & 0o777 == 0o600
    at = os.stat(p).st_mtime_ns
    assert imgcap.small(iid, fid) == p and os.stat(p).st_mtime_ns == at        # 다시 만들지 않는다
    tracker.setting_set(conn, "image.cap", "1000")
    assert imgcap.small(iid, fid) == p and imgcap.tokens(*imgcap.info(p)[1:3]) <= 1000     # 상한이 바뀌면 새로
    tracker.setting_set(conn, "image.cap", "0")
    assert imgcap.small(iid, fid) is None and imgcap.swap([issue_file.path_for(iid, fid)]) == ([issue_file.path_for(iid, fid)], "")
    issue_file.delete(conn, iid, fid)
    assert not os.path.exists(p)


@ff
def test_exif_turned_photo_stands_up(conn, tmp_path):
    iid = tracker.create(conn, "이슈", size="S")
    fid = issue_file.save(conn, iid, "a.jpg", with_exif(pic(tmp_path, 2000, 1000, "jpeg"), 6))
    assert imgcap.info(issue_file.path_for(iid, fid)) == ("jpeg", 2000, 1000, 6)
    _k, w, h, turn = imgcap.info(imgcap.small(iid, fid))
    assert h > w and turn == 1


def test_no_ffmpeg_or_broken_picture_gives_original(conn, tmp_path, monkeypatch):
    iid = tracker.create(conn, "이슈", size="S")
    head = b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR" + (3000).to_bytes(4, "big") * 2 + b"\x08\x02\x00\x00\x00"
    fid = issue_file.save(conn, iid, "a.png", head)
    path = issue_file.path_for(iid, fid)
    assert imgcap.swap([path]) == ([path], "")                                  # 머리만 있는 그림
    assert not [f for _r, _d, fs in os.walk(os.path.dirname(issue_file.small_path(iid, fid))) for f in fs]    # 만들다 만 것이 안 남는다
    monkeypatch.setattr(imgcap.shutil, "which", lambda _x: None)
    assert sessionchat.images_block([("a.png", path)]) == f"첨부 이미지 1장 — Read 도구로 열어 봐라:\n- a.png → {path}"
    for bad in (b"", b"\xff\xd8\xff", b"\xff\xd8\xff\xe1\x00", b"RIFF\0\0\0\0WEBPVP8X", b"GIF89a" + b"\0" * 40):
        fid = issue_file.save(conn, iid, "b", bad)
        assert imgcap.small(iid, fid) is None


@ff
def test_every_way_into_a_session_gets_the_small_copy(conn, tmp_path):
    """대화·조수 창·화면 보내기·마킹은 `images_block`, 첨부 카드 넘기기는 `files_block`, 결정 답은 `answer_files_suffix`."""
    iid = tracker.create(conn, "이슈", size="S")
    big = issue_file.save(conn, iid, "폰.png", pic(tmp_path, 1080, 2102))
    tiny = issue_file.save(conn, iid, "작은.png", pic(tmp_path, 300, 200))
    paths = [issue_file.path_for(iid, big), issue_file.path_for(iid, tiny)]
    small, folder = issue_file.small_path(iid, big), os.path.dirname(paths[0])
    body = sessionchat.images_block([("폰.png", paths[0]), ("작은.png", paths[1])])
    assert f"- 폰.png → {small}\n- 작은.png → {paths[1]}" in body and f"원본은 {folder}/<같은 번호>" in body
    got = plainchat.read_prompt("글\n\n" + body + f"\n{plainchat.TAIL_HEAD}\n꼬리")
    assert got == ("글", [big, tiny], True)                                     # 대화 면은 사람 글과 첨부 번호를 그대로 읽는다
    card = sessionchat.files_block([("폰.png", paths[0], "설명글"), ("a.log", "/x/9")])
    assert f"- 폰.png → {small} — 설명: 설명글\n- a.log → /x/9" in card and f"원본은 {folder}/<같은 번호>" in card
    tail = decisions.answer_files_suffix([("폰.png", big, paths[0]), ("작은.png", tiny, paths[1])], [("a.log", 9, "/x/9")])
    assert small in tail and f"원본은 {folder}/<같은 번호>" in tail
    assert decisions.answer_attached("이걸로" + tail) == ([("폰.png", big), ("작은.png", tiny)], [("a.log", 9)])
    assert decisions.split_answer_tail("이걸로" + tail)[0] == "이걸로"
    assert talkmedia.sent_fid(small, iid) == big == talkmedia.sent_fid(paths[0], iid) and talkmedia.sent_fid(small, iid + 1) is None


@ff
def test_launch_prompt_and_route(conn, tmp_path, request):
    iid = tracker.create(conn, "이슈", size="S")
    data = pic(tmp_path, 1080, 2102)
    fid = issue_file.save(conn, iid, "폰.png", data)
    log = issue_file.save(conn, iid, "a.log", b"log")
    out = issue_file_view.prompt_block(iid, tracker.files_for(conn, iid))
    assert f"/file/{fid}/small'" in out and f"/file/{log}'" in out and "/small 을 떼고 원본을" in out
    con = LiveConsole().__enter__()
    request.addfinalizer(lambda: con.__exit__(None, None, None))
    get = lambda p: urllib.request.urlopen(con.base + p)
    r = get(f"/issues/{iid}/file/{fid}/small")
    got = r.read()
    assert r.headers["Content-Type"] == "application/octet-stream" and "attachment" in r.headers["Content-Disposition"]
    assert got != data and imgcap.tokens(*_dims(got)) <= 1500 and get(f"/issues/{iid}/file/{fid}").read() == data
    assert get(f"/issues/{iid}/file/{log}/small").read() == b"log"              # 그림이 아니면 원본
    tracker.setting_set(conn, "image.cap", "0")
    assert "small" not in issue_file_view.prompt_block(iid, tracker.files_for(conn, iid))


@ff
def test_copy_sits_inside_the_attachment_folder_but_not_in_backup(conn, tmp_path):
    """세션의 읽기 허용 줄은 `files/**` 하나라 사본도 그 안이어야 한다. 백업은 사본만 뺀다."""
    iid = tracker.create(conn, "이슈", size="S")
    fid = issue_file.save(conn, iid, "a.png", pic(tmp_path, 1080, 2102))
    p = imgcap.small(iid, fid)
    assert p.startswith(issue_file.FILES_DIR.rstrip("/") + f"/{iid}/")
    rep = state_backup._copy_tree(issue_file.FILES_DIR, str(tmp_path / "bk"), (issue_file.SMALL_DIR,))
    assert [f for _r, _d, fs in os.walk(tmp_path / "bk") for f in fs] == [str(fid)] and rep["files"] == 1
    teampush._move_file(conn, iid, fid, fid + 1, "")
    assert not os.path.exists(p) and imgcap.small(iid, fid + 1)
    issue_file.delete_all_files(iid)
    assert not os.path.exists(os.path.dirname(os.path.dirname(p)))


def test_all_pictures_share_one_deadline(conn, tmp_path, monkeypatch):
    """`ffmpeg` 가 멈춰도 글 하나는 마감 안에 원본으로 나간다."""
    fake = tmp_path / "ffmpeg"
    fake.write_text("#!/bin/sh\nexec sleep 30\n")
    fake.chmod(0o755)
    iid = tracker.create(conn, "이슈", size="S")
    png = b"\x89PNG\r\n\x1a\n\0\0\0\rIHDR" + (3000).to_bytes(4, "big") * 2 + b"\x08\x02\0\0\0"
    paths = [issue_file.path_for(iid, issue_file.save(conn, iid, "a.png", png)) for _ in range(12)]
    monkeypatch.setattr(imgcap.shutil, "which", lambda _n: str(fake))
    monkeypatch.setattr(imgcap, "SWAP_BUDGET_S", 0.5)
    t0 = time.monotonic()
    assert imgcap.swap(paths) == (paths, "") and 0.4 < time.monotonic() - t0 < 3


def test_endless_jpeg_head_gives_up(tmp_path):
    for name, body in (("junk", b"\0" * (12 << 20)), ("neg", b"\xff\xe1\0\0" * 9)):
        (tmp_path / name).write_bytes(b"\xff\xd8\xff" + body)
        assert imgcap.info(str(tmp_path / name)) is None


def _dims(png):
    return int.from_bytes(png[16:20], "big"), int.from_bytes(png[20:24], "big")


def test_setting():
    assert defaults.factory("image") == {"image.cap": "1500"} and defaults.choices("image.cap") == ("1000", "1500", "2000", "0")
