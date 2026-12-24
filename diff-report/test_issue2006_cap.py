"""캡처 상한 거절문의 갈래(이슈 #2006 판 2 리뷰) — 갈래는 확인자 몫이 정한다. 대칭 픽스처(세션 2·확인자 2)로는
어느 몫이 갈래를 정하는지 못 가린다."""
import diff_report as dr


def _ev(s, c):
    return {'items': [{'id': 1,
                       'files': {'before': [], 'after': [f'/p/after/s{i}.png' for i in range(s)]},
                       'view': {'before': [], 'after': [f'/p/check/1/c{i}.png' for i in range(c)], 'round': 1}}]}


def test_session_share_over_asks_the_session_to_shrink(monkeypatch):
    monkeypatch.setattr(dr, 'MAX_IMAGES', 2)
    msg = dr._board_cap_message(_ev(3, 1), 4)
    assert '세션 몫 3장 · 확인자 몫 1장' in msg
    assert '대표 1~2장으로 줄여라' in msg and '새 회차' not in msg


def test_checker_share_equal_to_cap_leaves_no_room_for_the_session(monkeypatch):
    monkeypatch.setattr(dr, 'MAX_IMAGES', 2)
    msg = dr._board_cap_message(_ev(1, 2), 3)
    assert '세션 캡처를 줄여서는 못 맞춘다' in msg and '새 회차' in msg
    assert '대표 1~2장으로 줄여라' not in msg


def test_one_montage_in_both_sides_counts_once(tmp_path):
    """전후를 한 장에 담은 합본은 전 칸과 후 칸에 함께 설 수 있다 — 한 장이다."""
    from PIL import Image
    p = str(tmp_path / 'all-1280.png')
    Image.new('RGB', (40, 30), 'white').save(p)
    ev = {'items': [{'id': 1, 'files': {'before': [p], 'after': [p]}, 'view': {'before': [], 'after': []}}]}
    assert dr.encode_board(ev)[1] == 1
