from spk import transcribe as tr


class _Seg:
    def __init__(self, start, end, text):
        self.start, self.end, self.text = start, end, text


def test_format_blocks_groups_and_timestamps():
    segs = [_Seg(0.0, 4.0, "첫 문장"), _Seg(4.5, 9.0, "둘째 문장"),
            _Seg(30.0, 34.0, "새 블록"), _Seg(3700.0, 3705.0, "한 시간 뒤")]
    txt = tr.format_blocks(segs, block_len=20.0, gap=2.0)
    blocks = txt.strip().split("\n\n")
    # 0~9초는 한 블록, 30초는 gap 으로 분리, 1시간 뒤는 H:MM:SS
    assert blocks[0] == "00:00\n첫 문장 둘째 문장"
    assert blocks[1] == "00:30\n새 블록"
    assert blocks[2].startswith("1:01:40\n")


def test_format_blocks_splits_on_length():
    segs = [_Seg(i * 10.0, i * 10.0 + 9.0, f"문장{i}") for i in range(4)]
    txt = tr.format_blocks(segs, block_len=20.0, gap=2.0)
    assert txt.count("\n\n") >= 1        # 39초 연속 발화도 20초 단위로 쪼개짐


def test_format_blocks_empty():
    assert tr.format_blocks([]) == ""
