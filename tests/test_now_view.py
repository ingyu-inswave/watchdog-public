"""옛 첫 화면 「지금」의 남은 조각 함수(이슈 #1214 → #2349) — 「끝나면 →」 사슬 줄, 멈춤 행 메타, `nw-` 꼴 규칙.
「지금」 쪽과 조각 다섯은 #20145 판 2 로 걷었다 — 그 그림을 재던 시험도 함께 걷었다."""
import now_view


def _stall_row(iid, stall, *, bg8, stall_min, stall_src="round"):
    return {"iid": iid, "title": f"이슈 {iid}", "free": False, "now": "stall", "stall": stall, "bg8": bg8,
            "stall_min": stall_min, "stall_src": stall_src, "stall_at": "2026-10-02T09:00:00",
            "member_ids": [iid], "bucket": "me" if stall == "cut" else "wait",
            "action": {"kind": "relaunch" if stall == "cut" else "launch", "label": "띄우기", "iid": iid,
                       "bg": bg8, "rid": None, "report": None, "report_iid": None, "dec_iid": None}}


def test_chain_line_compresses_over_five():
    pans = [{"id": 1160 + i, "title": f"[{8 + i}/14] 판 {i}", "auto": True} for i in range(6)]
    h = now_view.chain_html(pans)
    assert h.count('class="s"') == 6 and ">#1161<" in h and "판 0" in h and "판 5" in h and "판 2" not in h
    assert "머지되면 자동 이어 실행" in h and "다음 #1160 외 5판" in h


def test_chain_tail_human_and_last():
    h = now_view.chain_html([{"id": 1150, "title": "[7/7] P5", "auto": False}])
    assert "사람이 띄워야 함" in h and "마지막 판" in h


def test_chain_empty():
    assert now_view.chain_html([]) == ""


def _css():
    return open(now_view.__file__.replace("now_view.py", "web/shell.css"), encoding="utf-8").read()


def test_now_css_scoped_14px():
    """셸 body 15px 는 그대로. 지금 쪽(`.nw-pg`)의 14px/1.5·고른 행 낱말 색 규칙은 그 쪽과 함께 걷었고(#20145 판 2),
    옛 지금 규칙도 지웠다. 상태 낱말 색 다섯은 토큰."""
    import re
    css = _css()
    assert not re.search(r"\.nw-pg[\s{.>:,\[]", css)          # 규칙이 없다(머리 주석의 이름만 남는다)
    body = re.search(r"(?m)^body\{[^}]*\}", css).group(0)
    assert "font:calc(15px * var(--uz, 1))/1.45" in body and "14px" not in body
    assert not re.search(r"(?<![\w.-])(html|body|:root)\{[^}]*font-size:14px", css)
    for old in (".nw-grid{", ".nw-tiles .tiles.sig", ".nw-chips{", ".nw-row{", ".nw-a{", ".nw-tok", ".dlg-nowrow{",
                ".dlg-card "):
        assert old not in css, old
    for rule in (".st-warn{color:var(--warn)}", ".st-acc{color:var(--accent)}", ".st-ok{color:var(--ok)}",
                 ".st-mute{color:var(--muted)}", ".st-bad{color:var(--danger)}"):
        assert rule in css, rule






def test_now_css_rules_for_emitted_classes():
    """지금 쪽 조각이 내는 클래스마다 규칙이 있다(조각 뿌리·데이터 표식은 일부러 꼴이 없다)."""
    css = _css()
    for c in ("nw-sect", "nw-head", "nw-cnt", "nw-more", "nw-fold", "nw-empty", "nw-link", "nw-wait", "nw-k",
              "nw-ic", "nw-chain", "nw-next", "st-acc", "st-bad", "st-warn", "st-mute", "st-ok", "rp-dim"):
        assert f".{c}" in css, c


# ── 눈 확인 라운드 1(시안 ①·proto 대조) ─────────────────────────────────────────

def test_stall_age_and_stamps_do_not_break():
    h = now_view._stall_meta(_stall_row(890, "cut", bg8="abcd1234", stall_min=11 * 1440))
    assert '<span class="nw-nb"><b class="bad">11일째 멈춤</b></span>' in h
    assert '<span class="nw-nb">마지막 세션 ' in h


def test_free_session_href_escapes_bg8():
    import next_action as na
    import next_view as nv
    hit = {"kind": "ask", "iid": None, "title": "", "free": True, "bg": 'ab"<x', "bg8": 'ab"<x', "act": "reply",
           "word": "세션 물음", "wait_min": 1, "q": "", "also": []}
    d = na.decide([hit])
    d["iid"] = None
    h = nv.row_html(d, token="T")
    assert 'ab"<x' not in h and "ab&quot;&lt;x" in h


def test_subnav_row_names_its_group_for_screen_paging():
    """서브탭 칩 줄에 그 묶음 경로 `data-subnav`(이슈 #1229 Task 5). 옛 「지금」 서브탭 넘기기(web/swipe.js)는 「지금」 묶음과 함께
    걷었다(#20145 판 2)."""
    import ui
    assert ui.subnav("/") == ""                     # 「지금」 묶음은 이슈로 합쳐 메뉴에서 빠졌다(#20145 판 2) — 줄이 없다
    assert ui.subnav("/issues").startswith('<div class="chips" data-subnav="/issues">')
    assert "S.hint(" not in ui.NEXT_JS               # 지금 화면의 첫 행 힌트(이슈 #2349 판단 27)도 그 쪽과 함께 걷었다

