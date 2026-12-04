"""첫 화면 「지금」 라우트(이슈 #1214, 판 1 Task 5 → #2349) — 조각 `/now/cards`·`/now/done`, 조각 자리 `now.tokens`·`now.tiles`.

#2349 부터 지금 쪽은 두 플러그인 자리를 부르지 않는다(고정 결정) — 자리 등록과 그 자리를 쓰는 다른 화면은 그대로다."""
from helpers import LiveConsole

import now_view
import plugin_registry


def test_cards_fragment_route():
    with LiveConsole() as lc:
        code, body = lc.get("/now/cards")
    assert code == 200 and body.lstrip().startswith('<div class="nw-c')


def test_done_fragment_route():
    """오늘 끝남 조각(#2349 Task 7) — 라우트를 지나 뿌리 `nw-done` 이 선다."""
    with LiveConsole() as lc:
        code, body = lc.get("/now/done")
    assert code == 200 and body.lstrip().startswith('<div class="nw-done"')


def test_now_tokens_is_a_fragment_slot():
    assert "now.tokens" in plugin_registry.FRAGMENT_SLOTS


def _slots(**fill):
    return {**{s: [] for s in plugin_registry.FRAGMENT_SLOTS}, **fill}


def test_tiles_slot_is_registered():
    assert "now.tiles" in plugin_registry.FRAGMENT_SLOTS


def test_root_does_not_call_token_or_tile_slots(monkeypatch):
    """채운 자리든 터지는 자리든 지금 쪽은 부르지 않는다 — 칩 줄·토큰 카드·신호 띠 자리가 없다."""
    called = []

    def tok(place):
        called.append(place)
        return f'<a class="nchip me">{place}</a>'

    def tiles():
        called.append("tiles")
        return '<div class="tiles sig"><a class="tile" href="/decisions">x</a></div>'

    def boom(*_a):
        called.append("boom")
        raise RuntimeError("x")
    for fill in ({"now.tokens": [("p", tok)], "now.tiles": [("g", tiles)]},
                 {"now.tokens": [("p", boom)], "now.tiles": [("g", boom)]}):
        monkeypatch.setattr(plugin_registry, "FRAGMENTS", _slots(**fill))
        h = now_view.render_page("T")
        assert "<title>관제소 · 지금</title>" in h and '<div class="nw-pg" data-own-ptr>' in h
        for cls in ("nw-chips", "nw-tiles", "nw-tok", "nchip", "tiles sig"):
            assert cls not in h, cls
    assert called == []


def test_root_route_is_the_new_page():
    """라우트를 지나 `/` 를 한 번 그린다 — 새 골격이고 플러그인 두 자리(칩·띠)가 없다. 14px/1.5 는 쪽 안 규칙(`.nw-pg`)뿐."""
    with LiveConsole() as lc:
        code, body = lc.get("/")
    assert code == 200 and '<div class="nw-pg" data-own-ptr>' in body
    for cls in ('class="nw-tiles"', 'class="nw-chips"', 'class="nw-tok"', 'class="nw-grid"'):
        assert cls not in body, cls
    assert 'data-frag="/now/done"' in body and 'data-frag="/now/next"' in body
