"""리포트의 「내 PC」 주소 링크(이슈 #20826) — 사용자가 누르는 링크는 열리거나, 열 수 없으면 링크가 아니다.

독립 확인자에게 준 자리(작업하는 동안만 뜬 사본의 127.0.0.1 주소)가 리포트의 「어디서 보나」에 그대로 실려, 폰에서도
이슈가 닫힌 뒤의 관제소 PC 에서도 안 열렸다. 올릴 때 거절하고, 이미 있는 리포트는 열 때 바꿔 보인다."""
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import pytest

import config
import issue_report
import issue_report_view as view
import tracker

MARK = '<meta name="generator" content="diff-report">'


@pytest.fixture(autouse=True)
def _console(monkeypatch):
    monkeypatch.setattr(config, "console_bases", lambda: ["https://192.0.2.5:8097"])


@pytest.fixture
def conn():
    c = tracker.connect()
    yield c
    c.close()


def _a(url, text=None):
    return f'<a href="{url}">{text or url}</a>'


def _doc(where, kind="화면", rest=""):
    return (f'<!doctype html><html><head>{MARK}</head><body><div class="pv-q">1. 목록이 보인다'
            f'<span class="pv-kind">{kind} · 어디서 보나: {where}</span></div>{rest}</body></html>').encode()


def _line(data):
    return re.search(r'어디서 보나: (.*?)</span>', data.decode(), re.S)[1]


def test_same_screen_links_to_the_live_console_and_drops_the_checkers_words():
    got = _line(view.with_open_links(7, _doc(
        _a("https://127.0.0.1:8361/issues?view=list&amp;tag=zz") + " 자체 서명 인증서다. 캡처는 폭마다 한 장만 남긴다")))
    assert '<a href="/issues">이슈</a>' in got
    assert "127.0.0.1" not in got and "인증서" not in got and "폭마다" not in got and "view=list" not in got


def test_links_carry_the_prefix_of_the_domain(monkeypatch):
    monkeypatch.setattr(config, "base_path", lambda: "/c/me")
    assert 'href="/c/me/settings#sec-door"' in _line(view.with_open_links(7, _doc(_a("http://localhost:9/settings#sec-door"))))


@pytest.mark.parametrize("url", [
    "https://127.0.0.1:9571/issues/1/talk",         # 사본의 시험 이슈 — 운영의 #1 은 딴 이슈다
    "https://127.0.0.1:9571/merge/2/gate",
    "http://localhost:8182/esq/ui/websquare/websquare.html",
    "http://127.0.0.1:28196/",
    "https://127.0.0.1:&lt;포트&gt;",
    "https://127.0.0.1:8713)에서",
    "http://[::1]:8/x", "http://0.0.0.0:8/x",
])
def test_place_only_the_copy_has_is_not_a_link(url):
    got = _line(view.with_open_links(7, _doc(_a(url))))
    assert "<a" not in got and "아래 캡처로 본다" in got


def test_tool_item_points_at_evidence_not_captures():
    assert "아래 증거로 본다" in _line(view.with_open_links(7, _doc(_a("http://127.0.0.1:1/x"), kind="도구·스크립트")))


def test_the_reports_own_issue_number_is_the_same_place():
    got = _line(view.with_open_links(7, _doc(_a("https://127.0.0.1:1/issues/7/talk") + _a("https://127.0.0.1:1/issues/8"))))
    assert re.findall(r'href="([^"]+)"', got) == ["/issues/7/talk"]


def test_issue_of_a_live_copy_links_only_when_it_is_really_that_issue():
    """사본이 운영 DB 를 뜬 것이면 이슈 번호가 진짜다. 시험이 지어 쓰는 번호는 운영에 있어도 딴 이슈다."""
    where = " ".join(_a(f"https://127.0.0.1:1/issues/{n}") for n in ("20663/around", "2393/talk", "3", "20001", "990001", "20663/report/5"))
    got = _line(view.with_open_links(7, _doc(where), known=lambda n: n != 990001))
    assert re.findall(r'href="([^"]+)">([^<]+)', got) == [("/issues/20663/around", "#20663 둘레"), ("/issues/2393/talk", "#2393 대화")]


def test_links_elsewhere_become_text():
    data = _doc("이슈 목록", rest=f'<p>{_a("http://localhost:8182/esq/", "<b>슬롯</b>")} {_a("https://x.y/z")}</p>')
    got = view.with_open_links(7, data).decode()
    assert "<p><b>슬롯</b> " + _a("https://x.y/z") + "</p>" in got


def test_report_without_such_links_is_byte_identical():
    data = _doc(_a("https://192.0.2.5:8097/issues") + " 127.0.0.1:8 은 글자다", rest="<pre>&lt;a href=\"http://127.0.0.1/\"&gt;</pre>")
    assert view.with_open_links(7, data) is data
    assert issue_report.check_loop_links(data) == ""


def test_console_on_loopback_keeps_its_own_links(monkeypatch):
    """관제소를 루프백으로 쓰는 PC(혼자 쓰는 설치)에서는 그 주소가 여는 주소다."""
    monkeypatch.setattr(config, "console_bases", lambda: ["https://127.0.0.1:8097"])
    own = _doc(_a("https://127.0.0.1:8097/issues/3"))
    assert view.with_open_links(7, own) is own and issue_report.check_loop_links(own) == ""
    assert issue_report.loop_links(_doc(_a("https://127.0.0.1:8361/issues")))


def test_upload_is_refused_and_leaves_nothing(conn):
    iid = tracker.create(conn, "이슈", size="M")
    code, text = view.handle_upload(iid, "1차", _doc(_a("https://127.0.0.1:8361/issues")))
    assert code == 400 and "127.0.0.1:8361" in text and "place" in text
    assert len(text) <= 300                     # CLI 가 300자에서 자른다
    assert tracker.reports_for(conn, iid) == []
    assert view.handle_upload(iid, "1차", _doc(_a("https://192.0.2.5:8097/issues")))[0] == 200


def test_opening_an_old_report_rewrites_but_the_file_stays(conn):
    iid = tracker.create(conn, "이슈", size="M")
    old = _doc(_a("https://127.0.0.1:8361/decisions"))
    rid = issue_report.save(conn, iid, "옛 리포트", old)
    shown = view.with_view_bar(conn, iid, rid, view.body(conn, iid, rid), "n0nce").decode()
    assert "127.0.0.1" not in shown and 'href="/decisions"' in shown
    assert issue_report.read(conn, iid, rid) == old
