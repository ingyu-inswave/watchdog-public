"""#20836 — 대화 면 말풍선 아래의 「다르게 한 것」 줄과 `GET /api/issues/<id>/said`, 리포트 업로드의 경고. 사람 글은 모두 지어낸 글이다."""
import json
import os
import re
import runpy
import sys

import pytest

import auth
import decision_graph
import decisions
import issue_report_view
import issues
import said
import settle
import talk_data as tk
import talkflow
import talkview
import tracker
from helpers import LiveConsole
from test_said_flip import WHY, WORD, _off, notes, pair, word  # noqa: F401
from test_settle_flip import SID, launches, posts  # noqa: F401
from test_talk_routes import env  # noqa: F401

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _flow(conn, iid):
    f = talkflow.build(conn, iid, frm=tk.loc(0), registry=[])
    return "".join(talkview.render_items(iid, f, token="t"))


def _plain(html):
    """말풍선 아래 줄의 글 — 줄(`<a>`)마다 태그를 뗀 것."""
    return [(re.sub(r"<[^>]+>", "", a), h.replace("&amp;", "&"))
            for h, a in re.findall(r'<a href="([^"]*)" class="said-ln">(.*?)</a>', html)]


def _lines(conn, mid=WORD):
    return said.lines(conn, [mid]).get(mid, [])


def _answer_bubble(conn, iid, text="보기 말고 이 말대로 해 달라"):
    did = tracker.add_decision(conn, iid, title="고를 것", body="", options=["가", "나"])
    tracker.answer_decision(conn, did, answer=text, answer_opt=None, by="user")
    return did


# ---- 줄 ----

def test_one_deviation_says_how_and_offers_to_flip(conn, word):
    iid, other = word
    did = _off(conn, iid, act="넘김", now="", to=other)
    [line] = _lines(conn)
    assert line["text"] == f"{said.moved_now(other)} · 뒤집기"
    assert line["href"] == f"/decisions?f=revert&day={line['href'].split('day=')[1].split('&')[0]}&row={did}"


def test_two_deviations_name_what(conn, word):
    iid, other = word
    _off(conn, iid, act="넘김", what="게이트", now="", to=other)
    _off(conn, iid, what="야간 시험", now="안 한다")
    assert [l["text"] for l in _lines(conn)] == [f"게이트: {said.moved_now(other)} · 뒤집기", "야간 시험: 안 한다 · 뒤집기"]


def test_kept_as_told_has_no_line(conn, word):
    iid, _other = word
    said.mark(conn, iid, WORD, "그대로", line="말한 대로 줄였다")
    assert _lines(conn) == []


def test_later_done_as_told_has_no_line(conn, word):
    iid, _other = word
    _off(conn, iid)
    said.mark(conn, iid, WORD, "그대로", line="뒤에 줄였다")
    assert _lines(conn) == []


def test_flip_then_started(conn, word):
    iid, _other = word
    did = _off(conn, iid)
    new = settle.flip(conn, did, opt=2)["did"]
    assert [l["text"] for l in _lines(conn)] == ["뒤집음 — 세션이 받음"]
    said.mark(conn, iid, f"dec-{new}", "그대로", line="말한 대로 줄인다")
    assert [l["text"] for l in _lines(conn)] == ["말한 대로 시작함"]


def test_flip_then_deviated_again_links_the_new_row(conn, word):
    iid, _other = word
    did = _off(conn, iid)
    new = settle.flip(conn, did, opt=2)["did"]
    again = _off(conn, iid, mid=f"dec-{new}", what="게이트", now="미룬다", act="미룸")
    [line] = _lines(conn)
    assert line["text"] == "또 다르게 함" and line["href"].endswith(f"&row={again}")


def test_replaced_row_is_skipped(conn, word):
    iid, other = word
    _off(conn, iid)
    new = _off(conn, iid, act="넘김", to=other, now="")
    [line] = _lines(conn)
    assert line["href"].endswith(f"&row={new}")


def test_lines_without_mids_is_empty(conn):
    assert said.lines(conn, []) == {} and said.lines(conn, ["", None]) == {}


# ---- 말풍선 ----

def test_bubble_shows_the_line_as_one_link_without_icon(conn, word):
    iid, _other = word
    did = _off(conn, iid)
    h = _flow(conn, iid)
    [(text, url)] = _plain(h)
    assert text == "안 한다 · 뒤집기" and url.endswith(f"&row={did}")
    block = h.split('class="said-off"')[1].split("</p>")[0]
    assert "msr" not in block and block.count("<a ") == 1
    mine = h.split(f'data-mid="{WORD}"')[1]
    assert "said-off" in mine


def test_answer_bubble_shows_its_line(conn, word):
    iid, _other = word
    did = _answer_bubble(conn, iid)
    off = _off(conn, iid, mid=f"dec-{did}", what="화면", now="안 고친다")
    h = _flow(conn, iid)
    block = h.split(f'data-decmine="{did}"')[1].split('data-k=')[0]
    assert "said-off" in block and f"row={off}" in block


def test_relayed_word_shows_in_the_asking_talk(conn, word):
    """조수가 옮긴 말 — 처리는 받은 이슈에 남고 말풍선은 사람이 말한 대화에 선다."""
    iid, other = word
    tracker.add_log(conn, other, "옮긴 말", src_mid=WORD)
    did = _off(conn, other, what="게이트")
    assert [(t, u.split("row=")[1]) for t, u in _plain(_flow(conn, iid))] == [("안 한다 · 뒤집기", str(did))]


def test_one_screen_asks_once(conn, word, monkeypatch):
    iid, _other = word
    for n in range(2, 5):
        tracker.add_session_chat(conn, iid, SID, f"c0000000{n}", "socket", f"말 {n}", ())
    _answer_bubble(conn, iid)
    calls, real = [], said.lines
    monkeypatch.setattr(said, "lines", lambda c, mids: (calls.append(list(mids)), real(c, mids))[1])
    f = talkflow.build(conn, iid, frm=tk.loc(0), registry=[])
    talkview.render_items(iid, f, token="t")
    assert len(calls) == 1 and WORD in calls[0]


def test_screen_without_human_words_does_not_ask(conn, monkeypatch):
    iid = tracker.create(conn, "말 없는 이슈", size="S")
    monkeypatch.setattr(said, "lines", lambda *a: pytest.fail("말이 없는 화면이 물었다"))
    f = talkflow.build(conn, iid, frm=tk.loc(0), registry=[])
    talkview.render_items(iid, f, token="t")


def test_stamp_moves_with_mark_and_flip(conn, word):
    iid, _other = word
    a = said.stamp(conn)
    did = _off(conn, iid)
    b = said.stamp(conn)
    assert a != b
    settle.flip(conn, did, opt=2)
    assert said.stamp(conn) != b
    assert re.fullmatch(r"[0-9a-f]{16}", said.stamp(conn))       # 처리 글을 이어 붙이지 않는다 — 도장은 짧다


def test_a_mark_wakes_the_talk_face(conn, word, env):
    """「말한 대로」 처리는 결정도 기록도 안 남긴다 — 도장이 처리 표를 안 재면 열린 대화 면이 304 만 받는다."""
    iid, _other = word
    with LiveConsole() as c:
        st = c.get(f"/issues/{iid}/talk/flow")[1].split('data-stamp="')[1].split('"')[0]
        assert c.get(f"/issues/{iid}/talk/flow?stamp={st}") == (304, "")
        said.mark(conn, iid, WORD, "그대로", line="말한 대로 줄였다")
        assert c.get(f"/issues/{iid}/talk/flow?stamp={st}")[0] == 200


def test_line_tap_height_on_touch_is_44():
    with open(os.path.join(ROOT, "web", "talk.css"), encoding="utf-8") as f:
        css = f.read()
    blocks = re.findall(r"@media \(pointer:coarse\)\{(.*?)\n\}", css, re.S)
    assert any(re.search(r"\.said-ln\{[^}]*min-height:44px", b) for b in blocks)


# ---- 읽는 주소 ----

def test_api_lists_deviations_and_counts_bare(conn, word):
    iid, _other = word
    tracker.add_session_chat(conn, iid, SID, "c00000002", "socket", "또 한 마디", ())
    did = _off(conn, iid)
    code, text = issues.handle_api_said(iid)
    got = json.loads(text)
    assert code == 200 and got["bare"] == 1
    [row] = got["off"]
    assert row["title"] == said.title("게이트", "안 한다") and row["why"] == WHY and row["state"] == ""
    assert row["href"].startswith("/decisions?f=revert&day=") and row["href"].endswith(f"&row={did}")


def test_api_carries_the_state_after_flip(conn, word):
    iid, _other = word
    did = _off(conn, iid)
    settle.flip(conn, did, opt=2)
    assert json.loads(issues.handle_api_said(iid)[1])["off"][0]["state"] == "뒤집음 — 세션이 받음"


def test_api_unknown_issue_is_404():
    assert issues.handle_api_said(999999)[0] == 404


def test_api_route_needs_the_token(conn, word, env):
    iid, _other = word
    with LiveConsole() as c:
        assert c.get(f"/api/issues/{iid}/said")[0] == 403


def test_graph_leaves_out_what_the_report_already_says(conn, word):
    iid, _other = word
    _off(conn, iid)
    decisions.record_self_decision(conn, iid, title="다른 갈림길", chose="이쪽", over=("저쪽",), why="까닭")
    assert "시킨 말과 다르게" in decision_graph.fragment(conn, iid)["html"]
    html = json.loads(issues.handle_api_decision_graph(iid, "open", "out")[1])["html"]
    assert "시킨 말과 다르게" not in html and "다른 갈림길" in html


def test_graph_leaves_out_the_persons_flip_of_those_rows(conn, word):
    """뒤집기 결정은 원래 줄의 `flip_did` 다 — 리포트의 절이 그 줄의 지금 상태를 이미 말한다. 다시 뒤집어 물러난 뒤집기도 같다."""
    iid, _other = word
    did = _off(conn, iid)
    settle.flip(conn, did, opt=2)
    out = lambda: json.loads(issues.handle_api_decision_graph(iid, "open", "out")[1])["html"]     # noqa: E731
    decisions.record_self_decision(conn, iid, title="다른 갈림길", chose="이쪽", over=("저쪽",), why="까닭")
    assert "[뒤집음]" in decision_graph.fragment(conn, iid)["html"]              # 평소 그림에는 그대로 선다
    assert "[뒤집음]" not in out() and "다른 갈림길" in out()
    settle.flip(conn, did, opt=1)
    assert "[뒤집음]" not in out()


def test_report_upload_warns_about_bare_words(conn, word):
    iid, _other = word
    code, text = issue_report_view.handle_upload(iid, "결과", b"<html>ok</html>")
    url, _, warn = text.partition("\n")
    assert code == 200 and url.endswith(f"/issues/{iid}/report/1")
    assert WORD in warn and "issue-said" in warn
    said.mark(conn, iid, WORD, "그대로", line="말한 대로 줄였다")
    assert "\n" not in issue_report_view.handle_upload(iid, "결과", b"<html>ok</html>")[1]


def test_report_upload_survives_a_broken_warning(conn, word, monkeypatch, capsys):
    """경고는 리포트를 저장한 뒤에 만든다 — 여기서 500 이 나면 세션이 같은 리포트를 또 올린다."""
    iid, _other = word

    def boom(c, i):
        raise RuntimeError("목록을 못 냈다")
    monkeypatch.setattr(said, "bare", boom)
    code, text = issue_report_view.handle_upload(iid, "결과", b"<html>ok</html>")
    assert code == 200 and text.endswith(f"/issues/{iid}/report/1")
    assert "목록을 못 냈다" in capsys.readouterr().err


def test_report_cli_prints_only_the_url_on_stdout(conn, word, env, tmp_path, monkeypatch, capsys):
    iid, _other = word
    report = tmp_path / "report.html"
    report.write_text('<html><meta name="generator" content="diff-report">ok</html>', encoding="utf-8")
    with LiveConsole() as live:
        monkeypatch.setenv("WATCHDOG_OPS", live.base)
        monkeypatch.setenv("WATCHDOG_TOKEN", "tok")
        monkeypatch.setattr(auth, "_shared_token", lambda: "tok")
        monkeypatch.setattr(sys, "argv", ["issue-report", str(iid), str(report), "1차"])
        capsys.readouterr()
        try:
            runpy.run_path(os.path.join(ROOT, "bin", "issue-report"), run_name="__main__")
        except SystemExit as e:
            assert not e.code, e.code
    got = capsys.readouterr()
    [url] = got.out.splitlines()
    assert url.endswith(f"/issues/{iid}/report/1")
    assert WORD in got.err and "issue-said" in got.err
