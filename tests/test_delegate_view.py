"""맡길 거리 그림(이슈 #1228) — 목록·확인 줄·쪽(Task 4), 지금 화면 카드(Task 8), 스크립트 계약(Task 9)."""
import datetime as dt

import config
import delegate_view as dv
import issues
import sessionlist

AT = dt.datetime(2026, 10, 20, 18, 40)


def _row(iid, title="제목", *, size="S", hint="", prio="normal", age=0):
    return {"id": iid, "title": title, "size": size, "owner_hint": hint, "prio": prio, "age": age,
            "owner": "", "tags": "", "created": "2026-10-20T00:00:00"}


def _m(**kw):
    base = {"queue": [], "chunks": [], "singles": [], "tidy": [], "other": [], "bundles": [],
            "counts": {"ready": 0, "tidy": 0, "other": 0, "total": 0}, "queue_n": 0, "active_n": 0,
            "hint_n": 0, "archived_n": 0, "sess": "ok", "note": "", "at": AT}
    base.update(kw)
    return base


H = "배치 게이트 빨강"
CHUNK = {"head": H, "rows": [_row(1094, f"{H} — wpack-fresh · a", hint="drop", age=5),
                             _row(1134, f"{H} — gradle · b", hint="drop"), _row(1195, f"{H} — node · c", hint="claude")]}


def _desk(html):
    return html.split('<div class="dlg-phone')[0]


def test_chunk_head_rows_and_single_fill():
    h = dv.render_list(_m(chunks=[CHUNK], singles=[_row(1222, "결정 파서")]), token="T")
    assert "제목이 「배치 게이트 빨강」로 시작하는 3건" in h and "안 함 2 · 클로드 1" in h
    assert "3건을 한 세션에 묶어 맡기기" in h and ">wpack-fresh · a<" in h
    assert _desk(h).count("dlg-fill") == 1 and 'action="/delegate/give/1222"' in h


def test_no_filled_button_in_rows_without_chunk():
    """행 안에는 단추가 없다(이슈 #2308 판단 4·5) — 덩어리가 없으면 화면에 채운 단추가 없고, 맡기기는 각 행 판의 주 동작이다."""
    h = dv.render_list(_m(singles=[_row(1222), _row(1300)]), token="T")
    assert "dlg-fill" not in h and 'action="/delegate/give/1300"' in h and 'action="/delegate/give/1222"' in h


def test_empty_ready_offers_first_tidy():
    h = dv.render_list(_m(tidy=[_row(877, prio="high", size="L")], counts={"ready": 0, "tidy": 1, "other": 0, "total": 1}), token="T")
    assert "지금 바로 맡길 이슈가 없다" in h and "#877 정리하러" in h
    assert 'href="/issues/877?back=/delegate&amp;edit=1"' in h
    assert "높음" in h


def test_tidy_shows_eight_then_more_link():
    rows = [_row(i) for i in range(1, 11)]
    h = dv.render_list(_m(tidy=rows), token="T")
    assert "나머지 2건 보기" in h and "/delegate?more=1#dlg-tidy" in h and _desk(h).count("dlg-more") >= 2
    assert "나머지" not in dv.render_list(_m(tidy=rows), token="T", more=True)


def test_other_row_open_main_and_give_anyway():
    h = dv.render_list(_m(other=[_row(92, size=None), _row(716, size="M")]), token="T")
    assert "그래도 맡기기 — 크기 없음" in h and "그래도 맡기기 — 크기 M" in h
    assert 'href="/issues/92?back=/delegate"' in h


def test_later_form_and_hint_none():
    h = dv.render_list(_m(singles=[_row(1222)]), token="T")
    day = issues._archive_default()
    assert 'action="/issues/1222/archive"' in h and f'value="{day}"' in h and 'name="back" value="/delegate"' in h
    assert f"나중에 — {day[5:]} 까지 보관" in h and "제안 없음" in h


def test_pending_line_and_refetch():
    h = dv.render_list(_m(sess="pending", note=""), token="T")
    assert 'data-refetch="/delegate/list"' in h and 'data-frag="/delegate/list"' in h
    assert "세션 상태를 모으는 중 — 끊긴 회차가 섞여 있을 수 있다" in h
    assert "data-refetch" not in dv.render_list(_m(sess="failed", note=sessionlist.pending_failed(2, "x")), token="T")


def test_confirm_row_lists_checked_ids():
    h = dv.render_list(_m(chunks=[CHUNK]), token="T", bundle=H)
    assert 'action="/delegate/bundle"' in h and f'name="head" value="{H}"' in h
    assert h.count('name="ids" value="1094" checked') == 2 and "3건 묶어 맡기기" in h and 'data-min="2"' in h


def test_bundle_link_quotes_head():                              # Review Focus 5
    assert dv.bundle_href('A&B "#1" 머리') == "/delegate?bundle=A%26B%20%22%231%22%20%EB%A8%B8%EB%A6%AC"


def test_running_bundle_and_foot_lines():
    m = _m(bundles=[{"id": 1225, "title": f"{H} 6건 묶음", "kind": "run", "left": 6, "at": "2026-10-20T18:42:00"}],
           queue_n=0, active_n=4, hint_n=57, archived_n=3)
    h = dv.render_list(m, token="T")
    assert "묶음 도는 중" in h and "남은 6건" in h and "10-20 18:42 띄움" in h and 'href="/issues/1225/talk"' in h
    assert "위임 큐 0건" in h and "/issues?owner=claude" in h and "분류 제안만 붙은 이슈 57건" in h
    assert "보관 중 3건" in h and "/issues?archived=1" in h


def test_lead_counts_and_page_shell():
    m = _m(singles=[_row(1)], counts={"ready": 7, "tidy": 37, "other": 7, "total": 51})
    h = dv.render_page("T", m=m)
    # 머리 부제(총수)는 걷었다(이슈 #2308) — 목록 머리 줄의 「바로·정리·그 밖」이 같은 수를 나눠 싣는다
    assert "<title>관제소 · 맡길 거리</title>" in h and 'class="sub"' not in h
    assert "바로 <b>7</b>" in h and "정리 <b>37</b>" in h and "그 밖 <b>7</b>" in h and "18:40 기준" in h


def test_forms_and_fragment_carry_base_path(monkeypatch):        # Review Focus 4
    monkeypatch.setattr(config, "BASE_PATH", "/watchdog")
    h = dv.render_list(_m(chunks=[CHUNK], singles=[_row(1222)]), token="T")
    assert 'action="/watchdog/delegate/give/1222"' in h and 'data-src="/watchdog/delegate/list"' in h
    assert 'href="/watchdog/delegate?bundle=' in h and 'action="/watchdog/issues/1222/archive"' in h


# ── Task 8: 지금 화면 카드 ────────────────────────────────────────────────────

def test_card_three_lines_and_bundle_link():
    m = _m(chunks=[CHUNK], singles=[_row(1222, "결정 파서")], tidy=[_row(877, "보안 점검", prio="high"), _row(1210, "하나카드")],
           other=[_row(92, "납품"), _row(716, "설치형 앱"), _row(724, "야간")],
           counts={"ready": 4, "tidy": 2, "other": 3, "total": 9})
    h = dv.render_card(m)
    assert '맡길 거리 <span class="num">9</span>' in h and "모두 보기" in h
    assert "배치 게이트 빨강 3건 · #1222 결정 파서" in h and "/delegate?bundle=" in h
    assert "높음 #877 보안 점검" in h and "최근 #1210 하나카드" in h
    assert "#92 납품 · #716 설치형 앱" in h and "#724" not in h
    assert "바로 4 · 정리 2 · 그 밖 3" in h and "18:40 기준" in h and "dlg-fill" not in h


def test_card_empty_keeps_card():
    h = dv.render_card(_m())
    assert "묶이지 않은 대기 이슈가 없다" in h and "<h2>새로 맡기기</h2>" in h and 'data-key="dlg"' in h


def test_delegate_card_is_one_row():
    """지금 「새로 맡기기」 절(#2349 Task 8) — 두 줄 행 하나 + 목록 줄. 행 안 보이는 단추 0, 판 줄은 숨은 .rp-acts 안."""
    import re
    h = dv.render_card(_m(chunks=[CHUNK], counts={"ready": 2, "tidy": 1, "other": 0, "total": 3}))
    assert h.startswith('<div class="nw-dlg">') and h.count('class="rp-row rp-2"') == 1
    row = h[h.index('<div class="rp-row'):]
    vis, acts = row.split('<div class="rp-acts" hidden>')
    assert "바로 2 · 정리 1 · 그 밖 0" in vis and not re.search(r"<(a|button|form)\b", vis)
    acts = acts.split("</div>")[0]
    assert "묶어 맡기기" in acts and "맡길 거리 모두 보기" in acts
    assert 'class="nw-link" href="/delegate"' in h and h.rindex("맡길 거리 모두 보기") > h.index('<div class="rp-info"')
    # 덩어리가 없으면 「묶어 맡기기」 줄이 없다
    h = dv.render_card(_m(singles=[_row(5)], counts={"ready": 1, "tidy": 0, "other": 0, "total": 1}))
    assert "묶어 맡기기" not in h and "맡길 거리 모두 보기" in h


def test_card_links_carry_base_path(monkeypatch):               # Review Focus 4
    monkeypatch.setattr(config, "BASE_PATH", "/watchdog")
    h = dv.render_card(_m(chunks=[CHUNK], counts={"ready": 3, "tidy": 0, "other": 0, "total": 3}))
    assert 'href="/watchdog/delegate"' in h and 'href="/watchdog/delegate?bundle=' in h


# ── Task 9: 스크립트 계약·토큰 ────────────────────────────────────────────────

import pathlib  # noqa: E402

import ui  # noqa: E402

JS = pathlib.Path(__file__).resolve().parent.parent.joinpath("web", "delegate.js")


def test_delegate_js_contract():
    s = JS.read_text(encoding="utf-8")
    for needle in ("data-src", ".dlg-give", ".dlg-later", ".dlg-prow", "closest('.rp-row')", "S.defer(f,",
                   "dlg-cf", "requestSubmit", "맡김 — 10초 뒤 세션을 띄운다"):
        assert needle in s, needle
    # 맡기기는 바로 보내지 않는다(판단 14) — 옛 제자리 fetch 와 오른쪽 밀기·행 펼침이 없다
    for gone in ("redirect:'manual'", "data-swipe-r", "classList.toggle('open')", "S.detail("):
        assert gone not in s, gone
    assert ui.DELEGATE_JS == s


def test_page_loads_delegate_js():
    assert ui.DELEGATE_JS in dv.render_page("T", m=_m())


def test_swipe_js_loads_before_delegate_js():
    """「방금 처리」 목록·밀기 엔진이 먼저(이슈 #1229 Task 3) — delegate.js 가 읽자마자 `esqRecent`·`esqSwipe` 를 쓴다."""
    h = dv.render_page("T", m=_m())
    assert (f"<script>{ui.RECENT_DONE_JS}</script><script>{ui.SWIPE_JS}</script><script>{ui.ROWPANEL_JS}</script>"
            f"<script>{ui.DELEGATE_JS}</script>") in h


def test_page_has_hidden_recent_row_outside_list_root():
    """「방금 처리」 줄 자리(D2=1) — 목록 뿌리 `.dlg-l` 밖(목록을 다시 받아도 산다), 그 위, 숨긴 채."""
    h = dv.render_page("T", m=_m(singles=[_row(1222)]))
    i = h.index('class="dlg-recent"')
    tag = h[h.rindex("<", 0, i):h.index(">", i)]
    assert tag.startswith("<div") and " hidden" in tag and 'data-issues="/issues/"' in tag
    assert i < h.index('class="dlg dlg-l"')
    assert 'class="dlg-recent"' not in dv.render_list(_m(singles=[_row(1222)]), token="T")


def test_delegate_js_defers_give_and_later_and_draws_recent():
    s = JS.read_text(encoding="utf-8")
    assert "S.bind('.dlg-plist','.dlg-prow[data-swipe-l]'," in s and "if(dir!=='l')return null;" in s
    assert "S.defer(f," in s and "window.esqRecent.add(iid,kind)" in s      # 그림은 web/recent_done.js(test_swipe_js)


def test_shell_has_control_border_token_twice():
    assert ui.CSS.count("--control-border:") == 2 and ".dlg-t" in ui.CSS and ".dlg-prow" in ui.CSS


# ── 리뷰 반영 4(b): 확인 줄이 열린 동안 목록을 다시 받지 않는다 ────────────────

def test_pending_with_open_confirm_does_not_refetch():
    h = dv.render_list(_m(chunks=[CHUNK], sess="pending"), token="T", bundle=H)
    root = h[:h.index(">")]
    assert "data-refetch" not in root and "data-frag" not in root and 'name="ids"' in h
    assert "bundle=" in root                                     # 맡긴 뒤 다시 받기(delegate.js)도 확인 줄을 잇는다


def test_pending_without_confirm_still_refetches():               # 양 상태 — 옛 길 그대로
    h = dv.render_list(_m(chunks=[CHUNK], sess="pending"), token="T", bundle="없는 머리")
    assert 'data-refetch="/delegate/list?bundle=' in h[:h.index(">")]


def _prows(html):
    """폰 줄(`dlg-prow`) id → (여는 태그, 그 줄 html). 폰 줄 html 은 다음 줄 앞까지라 끝 줄 몫에는 뒤 구역이 따라온다."""
    import re
    out = {}
    for m in re.finditer(r'<div class="rp-row rp-2 dlg-prow[^"]*"[^>]*data-id="(\d+)"[^>]*>', html):
        end = html.find('<div class="rp-row rp-2 dlg-prow', m.end())
        out[int(m.group(1))] = (m.group(0), html[m.start(): end if end > 0 else len(html)])
    return out


def test_swipe_marks_on_phone_rows_follow_the_direction_table():
    """방향 표(이슈 #2308 판단 13) — 세 묶음 모두 왼쪽 나중에뿐. 오른쪽 맡기기는 없다(세션을 띄우는 바깥 영향은 밀기에 두지
    않는다 — 판의 주 단추와 10초 유예가 그 길). 표식이 선 줄 안에 그 폼이 하나."""
    h = dv.render_list(_m(singles=[_row(1222)], tidy=[_row(877, size="L")], other=[_row(716, size="M")]), token="T")
    rows = _prows(h)
    assert set(rows) == {1222, 877, 716}
    want = {1222: ("later", None), 877: ("later", None), 716: ("later", None)}
    import re
    for iid, (tag, row) in rows.items():
        left = re.search(r'data-swipe-l="([^"]*)"', tag)
        right = re.search(r'data-swipe-r="([^"]*)"', tag)
        assert (left and left.group(1), right and right.group(1)) == want[iid], (iid, tag)
        for name in want[iid]:
            if name:
                assert row.count(f'data-sw="{name}"') == 1, (iid, name)
        assert row.count("data-sw=") == sum(1 for n in want[iid] if n)
    # 「그 밖」: 오른쪽 밀기도, 「그래도 맡기기」 폼의 data-sw="give" 도 없다(결정 64)
    assert "data-swipe-r" not in rows[716][0] and 'data-sw="give"' not in rows[716][1]
    assert "그래도 맡기기" in rows[716][1] and rows[716][1].count('data-sw="later"') == 1


def test_swipe_marks_never_on_desktop_rows():
    h = dv.render_list(_m(singles=[_row(1222)], tidy=[_row(877)], other=[_row(716)]), token="T")
    desk = _desk(h)
    assert "data-swipe-" not in desk and "data-sw=" not in desk and 'data-swipe="' not in h


def test_delegate_subnav_is_the_now_group_and_hints_the_first_give_row():
    """맡길 거리는 「지금」 묶음 둘째 칩 — 칩 줄 `data-subnav="/"`(이슈 #1229 Task 5). 첫 행 힌트는 첫 왼쪽 밀기(나중에) 줄
    (이슈 #2308 — 오른쪽 밀기가 없어졌다)."""
    assert ui.subnav("/delegate").startswith('<div class="chips" data-subnav="/">')
    assert "S.hint('.dlg-plist .dlg-prow[data-swipe-l]')" in ui.DELEGATE_JS
