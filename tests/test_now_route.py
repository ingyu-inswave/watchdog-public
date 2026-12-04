"""첫 화면 「지금」 라우트(이슈 #1214, 판 1 Task 5) — 왼쪽 카드 조각 `/now/cards`, 토큰 조각 자리 `now.tokens`.

google 이 켜진 스위트에서 `/` 는 아직 google 의 오늘 화면이라(판 1 Task 6 이 옮긴다) 이 파일은 `/now/cards` 와 렌더
함수로 잰다. google 을 끈 `/` 는 `test_all_plugins_off` 가 잰다."""
import re

from helpers import LiveConsole

import now_view
import plugin_registry


def test_cards_fragment_route():
    with LiveConsole() as lc:
        code, body = lc.get("/now/cards")
    assert code == 200 and body.lstrip().startswith('<div class="nw-c')


def test_root_renders_when_token_slot_raises(monkeypatch):
    def boom(place): raise RuntimeError("x")
    monkeypatch.setattr(plugin_registry, "FRAGMENTS", {**{s: [] for s in plugin_registry.FRAGMENT_SLOTS}, "now.tokens": [("p", boom)]})
    h = now_view.render_page("T")
    assert "<title>관제소 · 지금</title>" in h and "nw-chips" not in h


def test_token_slot_fills_head_and_card(monkeypatch):
    monkeypatch.setattr(plugin_registry, "FRAGMENTS", {**{s: [] for s in plugin_registry.FRAGMENT_SLOTS},
                        "now.tokens": [("p", lambda place: f'<a class="nchip me">{place}</a>')]})
    h = now_view.render_page("T")
    assert re.search(r'class="nw-chips">.*?>head<', h) and re.search(r'class="nw-tok">.*?>card<', h)


def test_now_tokens_is_a_fragment_slot():
    assert "now.tokens" in plugin_registry.FRAGMENT_SLOTS


# ── 눈 확인 라운드 2(결정 1214.2): 오늘 화면의 신호 띠 여섯 칸을 지금 머리에도 ──

def _slots(**fill):
    return {**{s: [] for s in plugin_registry.FRAGMENT_SLOTS}, **fill}


def test_tiles_slot_is_registered():
    assert "now.tiles" in plugin_registry.FRAGMENT_SLOTS


def test_empty_tiles_slot_leaves_no_row(monkeypatch):
    monkeypatch.setattr(plugin_registry, "FRAGMENTS", _slots())
    assert "nw-tiles" not in now_view.render_page("T")


def test_tiles_row_sits_between_chips_and_columns(monkeypatch):
    monkeypatch.setattr(plugin_registry, "FRAGMENTS", _slots(**{
        "now.tokens": [("p", lambda place: '<a class="nchip me">c</a>' if place == "head" else "")],
        "now.tiles": [("g", lambda: '<div class="tiles sig"><a class="tile" href="/decisions">x</a></div>')]}))
    h = now_view.render_page("T")
    assert h.index('class="nw-chips"') < h.index('class="nw-tiles"') < h.index('class="nw-grid"')


def test_tiles_slot_raising_keeps_page(monkeypatch):
    def boom(): raise RuntimeError("x")
    monkeypatch.setattr(plugin_registry, "FRAGMENTS", _slots(**{"now.tiles": [("g", boom)]}))
    h = now_view.render_page("T")
    assert "<title>관제소 · 지금</title>" in h and "nw-tiles" not in h
