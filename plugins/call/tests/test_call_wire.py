"""엔진 소켓의 틀과 조각 본문 읽기."""
import io
import os
import struct
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import call_wire  # noqa: E402


def test_round_trip():
    blob = call_wire.pack({"t": "say", "id": 3, "text": "네, 했어요"}) + call_wire.pack({"t": "audio"}, b"\x00\x01\xffPCM")
    f = io.BytesIO(blob)
    assert call_wire.read(f) == ({"t": "say", "id": 3, "text": "네, 했어요", "bin": 0}, b"")
    head, data = call_wire.read(f)
    assert (head["t"], head["bin"], data) == ("audio", len(data), b"\x00\x01\xffPCM")
    assert call_wire.read(f) is None


def test_pack_leaves_the_head_alone():
    head = {"t": "audio"}
    call_wire.pack(head, b"12")
    assert head == {"t": "audio"}


@pytest.mark.parametrize("cut", [1, 3, 4, 10, -1])
def test_cut_frame_is_the_end(cut):
    """상대가 죽어 틀 가운데서 끊기면 끝난 것이다. 반만 온 소리를 넘기지 않는다."""
    assert call_wire.read(io.BytesIO(call_wire.pack({"t": "audio"}, b"123456")[:cut])) is None


@pytest.mark.parametrize("blob", [struct.pack(">I", 1 << 30) + b"x", struct.pack(">I", 2) + b"[]", struct.pack(">I", 3) + b"{x}",
                                  struct.pack(">I", 10) + b'{"bin":-1}', struct.pack(">I", 18) + b'{"bin":9999999999}'])
def test_broken_frame_raises(blob):
    with pytest.raises(ValueError):
        call_wire.read(io.BytesIO(blob + b" " * 40))


def test_packets():
    blob = b"".join(struct.pack(">H", len(p)) + p for p in (b"abc", b"d", b"e" * 300))
    assert call_wire.packets(blob) == [b"abc", b"d", b"e" * 300]
    assert call_wire.packets(b"") == []


@pytest.mark.parametrize("blob", [b"\x00", b"\x00\x05abc", b"\x00\x01a\x00", b"\x00\x00"])
def test_broken_packets_raise(blob):
    with pytest.raises(ValueError):
        call_wire.packets(blob)
