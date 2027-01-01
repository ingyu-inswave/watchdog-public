"""`heic.py` — HEVC 디코더 꾸러미가 없는 PC 에서 `ffmpeg` 로 HEIC 를 바꾼다(이슈 #20889).

`fixtures/heic-grid-turn.heic` 은 폰 원본의 꼴이다: 300×200 그림을 타일 3×2 로 나눠 격자로 붙이고 반시계로 90도 돌려 보이라고 적었다.
왼쪽 위 빨강, 오른쪽 위 초록, 왼쪽 아래 파랑, 오른쪽 아래 하양이다. 다시 만들 때는 `tests/live/make-heic.py --grid 3x2 --turn 1` 이다."""
import os
import shutil
import struct
import subprocess

import pytest

import heic
import imgcap
import sessionchat

GRID = os.path.join(os.path.dirname(__file__), "fixtures", "heic-grid-turn.heic")
needs_ffmpeg = pytest.mark.skipif(not shutil.which("ffmpeg"), reason="ffmpeg 가 없다")


@pytest.fixture
def grid():
    with open(GRID, "rb") as f:
        return f.read()


def colors(jpeg, w, h):
    """네 귀퉁이 쪽 한 점씩의 색 이름 — 왼쪽 위, 오른쪽 위, 왼쪽 아래, 오른쪽 아래."""
    raw = subprocess.run(["ffmpeg", "-v", "error", "-f", "jpeg_pipe", "-i", "-", "-f", "rawvideo", "-pix_fmt", "rgb24", "-"],
                         input=jpeg, capture_output=True, check=True).stdout
    assert len(raw) == w * h * 3
    names = {(1, 0, 0): "red", (0, 1, 0): "green", (0, 0, 1): "blue", (1, 1, 1): "white"}
    at = [(x, y) for y in (h // 4, h * 3 // 4) for x in (w // 4, w * 3 // 4)]
    return [names.get(tuple(int(c > 127) for c in raw[(y * w + x) * 3:][:3])) for x, y in at]


def size_of(jpeg, tmp_path):
    p = tmp_path / "o.jpg"
    p.write_bytes(jpeg)
    return imgcap.info(str(p))[:3]


def test_plan_reads_the_whole_grid_and_the_turn(grid):
    p = heic.plan(grid)
    assert (p.count, p.size) == (6, (200, 300))
    assert p.filters == "tile=3x2,crop=300:200:0:0:exact=1,transpose=2"


@needs_ffmpeg
def test_grid_comes_out_whole_and_upright(grid, tmp_path):
    out = heic.to_jpeg(grid)
    assert size_of(out, tmp_path) == ("jpeg", 200, 300)
    assert colors(out, 200, 300) == ["green", "white", "red", "blue"]


@needs_ffmpeg
def test_heif_convert_without_a_decoder_falls_back_to_ffmpeg(grid, tmp_path, monkeypatch):
    """`heif-convert` 는 있는데 HEVC 디코더 꾸러미가 없는 기계 — 그 도구는 rc 1 로 끝나고 파일을 안 남긴다."""
    bin_ = tmp_path / "bin"
    bin_.mkdir()
    tool = bin_ / "heif-convert"
    tool.write_text(f"#!/bin/sh\necho called >> {tmp_path}/called\n"
                    "echo 'No decoding plugin installed for this compression format' >&2\nexit 1\n")
    tool.chmod(0o755)
    monkeypatch.setenv("PATH", f"{bin_}{os.pathsep}{os.environ['PATH']}")
    out = sessionchat.heif_to_jpeg(grid)
    assert (tmp_path / "called").exists()
    assert size_of(out, tmp_path) == ("jpeg", 200, 300)


def test_no_tool_at_all_is_none(grid, monkeypatch):
    monkeypatch.setattr(shutil, "which", lambda name: None)
    assert sessionchat.heif_to_jpeg(grid) is None and not sessionchat.heif_tools()


def test_a_working_heif_convert_is_not_done_twice(monkeypatch):
    monkeypatch.setattr(sessionchat, "_heif_convert", lambda data: b"\xff\xd8\xff")
    monkeypatch.setattr(heic, "to_jpeg", lambda data: pytest.fail("ffmpeg 를 또 불렀다"))
    assert sessionchat.heif_to_jpeg(b"x") == b"\xff\xd8\xff"


def test_a_wrong_size_from_ffmpeg_is_thrown_away(grid, tmp_path, monkeypatch):
    """타일 하나짜리 그림이 나오면 버린다 — 아무 말 없이 잘린 사진이 붙는 것보다 거절이 낫다."""
    def one_tile(argv, **kw):
        head = b"\xff\xd8\xff\xc0" + struct.pack(">HBHHB", 11, 8, 128, 128, 1) + b"\1\x11\0\xff\xd9"
        with open(argv[-1].removeprefix("file:"), "wb") as f:
            f.write(head)
    monkeypatch.setattr(shutil, "which", lambda name: "/usr/bin/" + name)
    monkeypatch.setattr(heic.subprocess, "run", one_tile)
    assert heic.to_jpeg(grid) is None


@pytest.mark.parametrize("breaks", [
    lambda d: b"", lambda d: d[:600], lambda d: d[:-40],
    lambda d: d.replace(b"hvc1", b"av01"), lambda d: d.replace(b"dimg", b"xxxx"),
    lambda d: d.replace(b"grid", b"iovl"), lambda d: d.replace(b"hvcC", b"xxxx")])
def test_what_it_does_not_know_is_refused(grid, breaks):
    with pytest.raises(heic.Unsupported):
        heic.plan(breaks(grid))
    assert heic.to_jpeg(breaks(grid)) is None


def test_color_profile_goes_in_after_the_jfif_head():
    jfif = b"\xff\xd8\xff\xe0\x00\x10JFIF\0\1\1\0\0\1\0\1\0\0"
    out = heic._with_icc(jfif + b"REST", b"P" * 70000)
    assert out.startswith(jfif + b"\xff\xe2\xff\xffICC_PROFILE\0\1\2P") and out.endswith(b"P" * 4481 + b"REST")
    assert heic._with_icc(jfif, b"") == jfif
