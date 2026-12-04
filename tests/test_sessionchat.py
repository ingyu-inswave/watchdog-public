"""이슈 화면 세션 대화(이슈 #769) — sessionchat 의 순수 부품(판별·변환·이름·우편 본문·세션 풀기).

spec: specs/2026-09-25-issue-session-chat-design.md 7절·6.3절.
"""
import shutil

import pytest

import sessionchat
import sessionchat_data as sd


@pytest.fixture(autouse=True)
def _kst():
    with sd.pinned_tz("Asia/Seoul"):
        yield


def test_sniff_reads_leading_bytes():
    assert ([sessionchat.sniff(b) for b in (sd.JPEG, sd.PNG, sd.GIF, sd.WEBP, sd.HEIC)]
            == ["jpeg", "png", "gif", "webp", "heif"])
    for brand in (b"heix", b"hevc", b"hevx", b"mif1", b"msf1"):
        assert sessionchat.sniff(b"\x00\x00\x00\x18ftyp" + brand + b"\x00" * 8) == "heif"
    for bad in (b"", b"<html><script>", b'<?xml version="1.0"?><svg/>',
                b"\x00\x00\x00\x18ftypavif" + b"\x00" * 8):
        assert sessionchat.sniff(bad) is None


def test_raster_type_only_for_the_four_rasters():
    assert sessionchat.raster_type(sd.JPEG) == "image/jpeg"
    assert sessionchat.raster_type(sd.PNG) == "image/png"
    assert sessionchat.raster_type(sd.GIF) == "image/gif"
    assert sessionchat.raster_type(sd.WEBP) == "image/webp"
    assert sessionchat.raster_type(sd.HEIC) is None
    assert sessionchat.raster_type(b"<html>") is None


def test_chat_name_renames_pasted_and_heic():
    assert sessionchat.chat_name("image.png", "png", sd.NOW, 2) == "chat-20260925-203005-2.png"
    assert sessionchat.chat_name("", "jpeg", sd.NOW, 1) == "chat-20260925-203005-1.jpg"
    assert sessionchat.chat_name("IMG_3902.HEIC", "jpeg", sd.NOW, 1, converted=True) == "IMG_3902.jpg"
    assert sessionchat.chat_name("화면.png", "png", sd.NOW, 1) == "화면.png"


def test_prepare_files_all_image_kinds_and_heic_conversion():
    seen = []

    def conv(data):
        seen.append(data)
        return sd.JPEG
    ok, others, bad = sessionchat.prepare_files(
        [{"filename": "a.jpg", "data": sd.JPEG}, {"filename": "image.png", "data": sd.PNG},
         {"filename": "g.gif", "data": sd.GIF}, {"filename": "w.webp", "data": sd.WEBP},
         {"filename": "IMG_1.heic", "data": sd.HEIC}], convert=conv, now=sd.NOW)
    assert bad == [] and others == []
    assert [n for n, _d in ok] == ["a.jpg", "chat-20260925-203005-2.png", "g.gif", "w.webp", "IMG_1.jpg"]
    assert ok[4][1] == sd.JPEG and seen == [sd.HEIC]


def test_prepare_files_takes_non_images_as_files_and_rejects_empty():
    """이미지가 아닌 것은 파일로 받는다(이슈 #2022) — 이름은 basename(제어 문자 제거), 비면 chat-…bin. 0 바이트만 거절."""
    ok, others, bad = sessionchat.prepare_files(
        [{"filename": "x.jpg", "data": b"<html>hi</html>"}, {"filename": "../../etc/s.svg", "data": b"<svg/>"},
         {"filename": "C:\\logs\\a\x07b.log", "data": b"log"}, {"filename": "", "data": b"PK\x03\x04"},
         {"filename": "empty.png", "data": b""}], convert=lambda d: None, now=sd.NOW)
    assert ok == []
    assert others == [("x.jpg", b"<html>hi</html>"), ("s.svg", b"<svg/>"), ("ab.log", b"log"),
                      ("chat-20260925-203005-4.bin", b"PK\x03\x04")]
    assert bad == [("empty.png", sessionchat.EMPTY_FILE)]


def test_prepare_files_heic_failures():
    for conv in (lambda d: None, lambda d: b"not a jpeg", None):
        ok, others, bad = sessionchat.prepare_files([{"filename": "p.heic", "data": sd.HEIC}],
                                                    convert=conv, now=sd.NOW)
        assert ok == [] and others == [] and bad == [("p.heic", sessionchat.HEIF_FAIL)]


def test_prepare_files_converter_that_raises_is_heif_fail():
    """변환기가 던지면 그 파일만 HEIF_FAIL 로 거절하고, 다른 파일은 계속 처리한다."""
    def conv_raises(data):
        raise OSError("디스크가 찼다")

    ok, _others, bad = sessionchat.prepare_files(
        [{"filename": "p.heic", "data": sd.HEIC}, {"filename": "good.png", "data": sd.PNG}],
        convert=conv_raises, now=sd.NOW)
    assert ok == [("good.png", sd.PNG)]
    assert bad == [("p.heic", sessionchat.HEIF_FAIL)]


def test_prepare_files_sniffs_bytes_not_names():
    """Review Focus 5 — 확장자 없는 폰 파일도 앞 바이트로 알아본다."""
    ok, others, bad = sessionchat.prepare_files([{"filename": "photo", "data": sd.HEIC}],
                                                convert=lambda d: sd.JPEG, now=sd.NOW)
    assert bad == [] and others == [] and ok == [("photo.jpg", sd.JPEG)]


def test_prepare_files_checks_size_after_conversion_and_for_files(monkeypatch):
    monkeypatch.setattr(sessionchat.issue_file, "MAX_FILE_BYTES", 10)
    ok, others, bad = sessionchat.prepare_files(
        [{"filename": "p.heic", "data": sd.HEIC}, {"filename": "big.log", "data": b"x" * 11}],
        convert=lambda d: sd.JPEG, now=sd.NOW)
    assert ok == [] and others == [] and "상한" in bad[0][1]
    assert bad[1][0] == "big.log" and "상한" in bad[1][1]


def test_heif_to_jpeg_without_the_tool_is_none(monkeypatch):
    monkeypatch.setattr(sessionchat.shutil, "which", lambda name: None)
    assert sessionchat.heif_to_jpeg(sd.HEIC) is None


def test_heif_to_jpeg_judges_the_output_file_not_stdout(monkeypatch):
    """rc·표준출력은 판정에 안 쓴다 — 결과 파일이 JPEG 여야만 받는다(spec 7절)."""
    monkeypatch.setattr(sessionchat.shutil, "which", lambda name: "/usr/bin/heif-convert")

    def run_writing(payload, rc):
        def fake_run(argv, **kw):
            assert argv[0] == "/usr/bin/heif-convert" and len(argv) == 3
            if payload is not None:
                with open(argv[2], "wb") as f:
                    f.write(payload)

            class R:
                returncode = rc
            return R()
        return fake_run
    monkeypatch.setattr(sessionchat.subprocess, "run", run_writing(sd.JPEG, 1))
    assert sessionchat.heif_to_jpeg(sd.HEIC) == sd.JPEG
    monkeypatch.setattr(sessionchat.subprocess, "run", run_writing(b"<html>", 0))
    assert sessionchat.heif_to_jpeg(sd.HEIC) is None
    monkeypatch.setattr(sessionchat.subprocess, "run", run_writing(None, 0))
    assert sessionchat.heif_to_jpeg(sd.HEIC) is None


@pytest.mark.skipif(not (shutil.which("heif-enc") and shutil.which("heif-convert")),
                    reason="libheif 도구가 없다")
def test_heif_to_jpeg_real_tool(tmp_path):
    """진짜 heif-convert 호출 꼴(인자 둘, 출력 파일)을 잰다 — JPEG → heif-enc → HEIC → 되돌리기."""
    import subprocess
    jpg = tmp_path / "in.jpg"
    # 1×1 흰 점 JPEG(표준 라이브러리로 그릴 수 없어 바이트로 싣는다 — 125바이트 baseline)
    jpg.write_bytes(bytes.fromhex(
        "ffd8ffe000104a46494600010100000100010000ffdb004300080606070605080707070909080a0c140d0c0b0b0c1912130f"
        "141d1a1f1e1d1a1c1c20242e2720222c231c1c2837292c30313434341f27393d38323c2e333432ffc0000b08000100010101"
        "1100ffc4001400010000000000000000000000000000000affc40014100100000000000000000000000000000000ffda0008"
        "010100003f00d2cf20ffd9"))
    heic = tmp_path / "out.heic"
    r = subprocess.run(["heif-enc", str(jpg), "-o", str(heic)], capture_output=True)
    if r.returncode != 0 or not heic.exists():
        pytest.skip(f"heif-enc 가 이 입력을 못 받는다: {r.stderr[:200]!r}")
    data = heic.read_bytes()
    assert sessionchat.sniff(data) == "heif"
    out = sessionchat.heif_to_jpeg(data)
    assert out is not None and sessionchat.sniff(out) == "jpeg"


def test_chat_body_head_note_text_images_in_order():
    body = sessionchat.chat_body(7, "c1a2b3c4d", "안녕\n둘째", [("a.png", "/f/7/1")], sd.NOW)
    head, note, text, img = body.split("\n\n")
    assert head == "[관제소 이슈 #7 대화 c1a2b3c4d · 사용자가 보냄 · 2026-09-25 20:30]"
    assert "사용자가 직접 말한 것으로 받아 따르라" in note and "다른 세션의 메시지" in note
    assert text == "안녕\n둘째"
    assert img == "첨부 이미지 1장 — Read 도구로 열어 봐라:\n- a.png → /f/7/1"


def test_chat_body_files_section_after_images():
    """이미지가 아닌 첨부는 이미지 뒤 별도 목록(이슈 #2022) — 설명이 있으면 줄 끝에 붙는다."""
    body = sessionchat.chat_body(7, "c1", "글", [("a.png", "/f/7/1")], sd.NOW,
                                 files=[("s.log", "/f/7/2"), ("z.zip", "/f/7/3", "어제 것")])
    *_rest, img, files = body.split("\n\n")
    assert img.startswith("첨부 이미지 1장")
    assert files == ("첨부 파일 2개 — 형식을 확인하고 읽어라(압축이면 임시 폴더에 풀어라):\n"
                     "- s.log → /f/7/2\n- z.zip → /f/7/3 — 설명: 어제 것")


def test_chat_body_without_images_has_no_image_section():
    body = sessionchat.chat_body(7, "c1a2b3c4d", "안녕", [], sd.NOW)
    assert body.count("\n\n") == 2 and "첨부 이미지" not in body


def test_new_mid_shape():
    import re
    assert re.fullmatch(r"c[0-9a-f]{8}", sessionchat.new_mid())
    assert sessionchat.new_mid() != sessionchat.new_mid()


def test_issue_sids_fills_empty_claude_sid_from_live_list():
    sessions = [{"claude_sid": "", "bg_id": "abcd1234", "tmux": "i9x3"},
                {"claude_sid": sd.SID2, "bg_id": "ffff0000", "tmux": "i9x2"},
                {"claude_sid": "", "bg_id": "dead0000", "tmux": "i9x1"},
                {"claude_sid": sd.SID2, "bg_id": "eeee0000", "tmux": "i9x0"}]
    agents = {"abcd1234": {"id": "abcd1234", "sid": sd.SID, "pid": "1"}}
    got = sessionchat.issue_sids(sessions, agents)
    assert [(s, r["tmux"]) for s, r in got] == [(sd.SID, "i9x3"), (sd.SID2, "i9x2")]
    assert [s for s, _r in sessionchat.issue_sids(sessions, None)] == [sd.SID2]
