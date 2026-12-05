"""#2348 판 4 Task 4 — 비서의 「브리핑」 줄(판단 5·64·31).

오늘 발행된 브리핑이 있을 때만 선다. 하나면 행이 그 브리핑으로 바로 가고(행 자체가 링크), 둘이면 행을 눌러 판에
「개시」·「마감」 두 줄이 선다. 발행은 `report.html` 파일이 있느냐로 본다(옛 오늘 화면 카드와 같은 규칙)."""
import os

import ghelpers  # noqa: F401 — 플러그인·관제소 루트·핵심 tests 를 sys.path 에 얹는다
import pytest

import assist
import briefing_paths
import config

DAY = "2026-12-05"


@pytest.fixture
def bdir(tmp_path, monkeypatch):
    monkeypatch.setattr(briefing_paths, "BRIEFING_DIR", str(tmp_path / "briefing"))
    return tmp_path / "briefing"


def _publish(bdir, *slots):
    for s in slots:
        d = bdir / DAY / s
        d.mkdir(parents=True)
        (d / "report.html").write_text("<p>x</p>", encoding="utf-8")


def test_briefing_row_absent_when_none_published(bdir):
    assert assist.briefing_row(DAY) == ""


def test_briefing_row_one_slot_links_straight(bdir):
    _publish(bdir, "open")
    html = assist.briefing_row(DAY)
    assert '<a class="rp-row rp-1' in html and f'href="/briefing/{DAY}/open"' in html and "개시" in html
    assert "마감" not in html and "rp-acts" not in html
    assert "오늘 브리핑 — 개시" in html
    assert html.startswith('<div class="card">') and "브리핑" in html.split("rp-list")[0]


def test_briefing_row_close_only(bdir):
    _publish(bdir, "close")
    html = assist.briefing_row(DAY)
    assert f'href="/briefing/{DAY}/close"' in html and "오늘 브리핑 — 마감" in html and "개시" not in html


def test_briefing_row_both_slots_open_panel(bdir):
    _publish(bdir, "open", "close")
    html = assist.briefing_row(DAY)
    assert '<div class="rp-row rp-1' in html and "오늘 브리핑 — 개시 · 마감" in html
    assert f'<a class="mi" href="/briefing/{DAY}/open">개시</a>' in html          # 판 줄 둘
    assert f'<a class="mi" href="/briefing/{DAY}/close">마감</a>' in html
    assert html.index("/open") < html.index("/close")                            # 개시 → 마감
    assert "data-rp-primary" not in html                                         # 주 단추는 없다


def test_briefing_row_default_day_is_today(bdir, monkeypatch):
    monkeypatch.setattr(assist.tracker, "today_str", lambda: DAY)
    _publish(bdir, "open")
    assert f"/briefing/{DAY}/open" in assist.briefing_row()


def test_briefing_row_swallows_fs_error(bdir, monkeypatch):
    def boom(_p):
        raise OSError("io")
    monkeypatch.setattr(os.path, "exists", boom)
    assert assist.briefing_row(DAY) == ""


def test_briefing_row_carries_base_prefix(bdir, monkeypatch):
    monkeypatch.setattr(config, "BASE_PATH", "/wd")
    _publish(bdir, "open", "close")
    both = assist.briefing_row(DAY)
    assert 'href="/wd/briefing/' in both and 'href="/briefing/' not in both and "/wd/wd/" not in both
    (bdir / DAY / "close" / "report.html").unlink()    # 하나짜리 링크 행도 접두를 한 번만 받는다
    one = assist.briefing_row(DAY)
    assert one.count('href="/wd/briefing/') == 1 and "/wd/wd/" not in one


def test_assist_page_section_order(bdir, monkeypatch):
    monkeypatch.setattr(assist.tracker, "today_str", lambda: DAY)
    _publish(bdir, "open", "close")
    html = assist.render_assist_page("tok")
    order = [html.index('data-frag="/fragment/assist-chat"'), html.index("오늘 브리핑"), html.index('action="/inbox/new"')]
    assert order == sorted(order)


def test_assist_page_has_no_briefing_when_none(bdir, monkeypatch):
    monkeypatch.setattr(assist.tracker, "today_str", lambda: DAY)
    assert "오늘 브리핑" not in assist.render_assist_page("tok")
