"""맡길 거리 그림(이슈 #1228) — 목록·확인 줄·쪽(Task 4), 옛 「지금」 화면 카드(Task 8), 스크립트 계약(Task 9)."""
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
            "archived_n": 0, "sess": "ok", "note": "", "at": AT}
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


def _place(stop=False):
    return {"key": "aa", "picked": True, "to_team": False, "repo": {"name": "AA"}, "why": "x" if stop else ""}


def test_tidy_row_keeps_its_main_and_adds_give_anyway(monkeypatch):
    """정리 묶음(이슈 #20619) — 주 동작은 「정리하러」 그대로이고 줄 하나가 맡기기 폼(`.dlg-give`)이라 10초 되돌리기를 탄다. 세션을 못 띄우는
    저장소의 이슈에는 그 줄도 띄우기 줄도 안 선다."""
    monkeypatch.setattr(dv.repo_pick, "blocked", lambda st: st["why"])
    monkeypatch.setattr(dv.repo_pick, "launch_line", lambda st: "여기서 뜬다")
    h = dv._acts({**_row(877, size="L"), "place": _place()}, "tidy", "T")
    form = h[h.index('<form class="dlg-give"'):h.index("</form>")]
    assert 'action="/delegate/give/877"' in form and "outbox" in form and "그래도 맡기기 — 크기 L · 10초 안에 되돌릴 수 있다" in form
    assert h.count("정리하러") == 1 and h.index("그래도 맡기기") < h.index("나중에") < h.index("이슈 열기")
    main = h[h.index("data-rp-main"):] if "data-rp-main" in h else h.split("이슈 열기")[1]
    assert "정리하러" in main and "dlg-give" not in main
    assert "여기서 뜬다" in dv._place_info({**_row(877), "place": _place()}, "tidy")
    stop = {**_row(878), "place": _place(True)}
    assert "dlg-give" not in dv._acts(stop, "tidy", "T") and dv._place_info(stop, "tidy") == ""


def test_proposed_blocker_row_says_why():
    h = dv.render_list(_m(other=[{**_row(92), "proposed": [7, 8]}, _row(93, size="M")]), token="T")
    assert h.count(">선행 제안 #7 #8</span>") == 2                    # 데스크톱 표와 폰 목록 두 벌
    assert "이슈를 열어 선행 제안을 확정하거나 지운다" in h and "먼저 끝낼 이슈가 제안만 된 것" in h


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
           queue_n=0, active_n=4, archived_n=3)
    h = dv.render_list(m, token="T")
    assert "묶음 도는 중" in h and "남은 6건" in h and "10-20 18:42 띄움" in h and 'href="/issues/1225/talk"' in h
    assert "위임 큐 0건" in h and 'href="/issues?t=work">클로드가 진행 중·보류 4건' in h and "분류 제안만 붙은" not in h
    assert "보관 중 3건" in h and 'href="/issues?view=made&amp;archived=1"' in h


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


# ── Task 9: 스크립트 계약·토큰 ────────────────────────────────────────────────

import pathlib  # noqa: E402

import ui  # noqa: E402

JS = pathlib.Path(__file__).resolve().parent.parent.joinpath("web", "delegate.js")


def test_delegate_js_contract():
    s = JS.read_text(encoding="utf-8")
    for needle in ("data-src", ".dlg-give", ".dlg-later", ".dlg-prow", "closest('.rp-row')", "RA.defer(row,f,",
                   "dlg-cf", "requestSubmit"):
        assert needle in s, needle
    # 유예와 글은 다른 목록의 ⋯ 와 함께 쓴다(web/rowacts.js, 이슈 #20619)
    assert "S.defer(f," in ui.ROWACTS_JS and "맡김 — 10초 뒤 세션을 띄운다" in ui.ROWACTS_JS
    # 맡기기는 바로 보내지 않는다(판단 14) — 옛 제자리 fetch 와 오른쪽 밀기·행 펼침이 없다
    for gone in ("redirect:'manual'", "data-swipe-r", "classList.toggle('open')", "S.detail("):
        assert gone not in s, gone
    assert ui.DELEGATE_JS == s


def test_page_loads_delegate_js():
    assert ui.DELEGATE_JS in dv.render_page("T", m=_m())


def test_swipe_js_loads_before_delegate_js():
    """「방금 처리」 목록·밀기 엔진·행 메뉴가 먼저(이슈 #1229 Task 3, #20619) — delegate.js 가 읽자마자 `esqRecent`·`esqSwipe`·`esqRowActs` 를 쓴다."""
    h = dv.render_page("T", m=_m())
    at = [h.index(f"<script>{js}</script>") for js in (ui.ROWMENU_JS, ui.RECENT_DONE_JS, ui.SWIPE_JS, ui.ROWPANEL_JS, ui.ROWACTS_JS, ui.DELEGATE_JS)]
    assert at == sorted(at) and h.count("<template data-ra-menu") == 1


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
    assert "RA.defer(row,f,name," in s and "window.esqRecent.add(iid,kind)" in s      # 그림은 web/recent_done.js(test_swipe_js)


def test_control_border_token_lives_only_in_theme_blocks():
    """선 토큰은 테마 덩이에만 선다 — 밝음 `:root`·어두움 `data-scheme` 과 그 OS 폴백(같은 값) 둘, 터미널 팔레트 아홉의 `var(--muted)`
    (이슈 #20317). 부품 규칙이 다시 정하지 않는다."""
    import view
    css = ui.CSS
    assert css.count("--control-border:") == 3 + len(view.THEMES) - 1 and ".dlg-t" in css and ".dlg-prow" in css
    assert css.count("--control-border:#7b8591") == 1 and css.count("--control-border:#6b7785") == 2
    assert css.count("--control-border:var(--muted)") == len(view.THEMES) - 1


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


def test_delegate_subnav_is_the_issues_group_and_hints_the_first_give_row():
    """맡길 거리는 이슈 묶음 칩 — 칩 줄 `data-subnav="/issues"`(「지금」 묶음이 이슈로 합쳐졌다, #20145 판 2 판단 21). 첫 행
    힌트는 첫 왼쪽 밀기(나중에) 줄(이슈 #2308 — 오른쪽 밀기가 없어졌다)."""
    assert ui.subnav("/delegate").startswith('<div class="chips" data-subnav="/issues">')
    assert ui.SUBNAV["/issues"][-1] == ("/delegate", "맡길 거리", "outbox")       # 코어 묶음 끝(관전 뒤)
    assert "S.hint('.dlg-plist .dlg-prow[data-swipe-l]')" in ui.DELEGATE_JS


def test_other_tail_line():
    """#20152 판 1 — 「그 밖」 끝에 걷은 담당 직접 수 줄(이슈 목록 「내가 할 일」 탭으로). 0 이면 줄이 없다."""
    tail = '<a href="/issues?t=mine">직접 맡은 일 2건 — 이슈에서</a>'
    h = dv.render_list(_m(other=[_row(716, size="M")], counts={"ready": 0, "tidy": 0, "other": 1, "total": 1, "direct": 2}),
                       token="T")
    other = h[h.index('id="dlg-other"'):]
    other = other[:other.index("</section>")]
    assert tail in other
    assert "직접 맡은 일" not in dv.render_list(_m(other=[_row(716, size="M")]), token="T")
    # 「그 밖」이 비어도 줄은 선다
    h = dv.render_list(_m(singles=[_row(1222)], counts={"ready": 1, "tidy": 0, "other": 0, "total": 1, "direct": 3}), token="T")
    other = h[h.index('id="dlg-other"'):]
    assert "그 밖 이슈가 없다" in other and '<a href="/issues?t=mine">직접 맡은 일 3건 — 이슈에서</a>' in other[:other.index("</section>")]
    # 걷은 뒤 맡길 거리가 하나도 없어도 줄은 남는다
    h = dv.render_list(_m(counts={"ready": 0, "tidy": 0, "other": 0, "total": 0, "direct": 1}), token="T")
    assert dv.EMPTY_ALL in h and '<a href="/issues?t=mine">직접 맡은 일 1건 — 이슈에서</a>' in h


def test_delegate_has_row_find_bar_and_row_attrs():
    """필터 칸(#20485 6-1, 판단 56) — 목록 위 칸, 표·폰 두 벌이 같은 `data-at`, 목록은 칸 바깥 뿌리 안, 폰 ＋ 칸, 접힌 행 규칙."""
    m = _m(singles=[_row(7, "일곱 <번>")], tidy=[_row(s, f"정리 {s}") for s in range(20, 31)],
           counts={"ready": 1, "tidy": 11, "other": 0, "total": 12})
    h = dv.render_page("T", m=m, q="정리")
    bar = h[h.index('data-wd-fbar'):h.index('<div data-wd-rows>')]
    assert 'placeholder="번호·제목 필터"' in bar and 'data-unit="이슈"' in bar and 'value="정리"' in bar
    assert 'data-wd-total-all="12"' in bar and 'data-fk="find"' in h
    assert h.count('data-at="7"') == 2 and 'data-title="#7 일곱 &lt;번&gt;" data-ids="7" data-at="7"' in h
    root = h[h.index('<div data-wd-rows>'):h.index("data-wd-fzero")]
    assert 'class="dlg-desk"' in root and 'class="dlg-phone"' in root and root.count('data-wd-fgroup') >= 2
    assert h.index(ui.ROWFIND_JS[:40]) < h.index(ui.DELEGATE_JS[:40])
    css = ui._web("shell.css")
    assert "[data-wd-filtering] .dlg-morebar" in css and "[data-wd-filtering] tr.dlg-more" in css


def test_delegate_total_rides_on_the_list_fragment_and_zero_line_stays_hidden():
    """분모(`data-wd-total-all`)는 목록 조각이 `data-wd-total-n` 으로 싣는다 — 조각을 다시 받으면 칸이 그 수로 고친다(web/rowfind.js).
    서버는 q 로 거르지 않으므로 `?q=` 로 열어도 0건 줄은 숨은 채다."""
    m = _m(singles=[_row(7), _row(8)], tidy=[_row(20), _row(21), _row(7)], counts={"ready": 2, "tidy": 3, "other": 0, "total": 5})
    frag = dv.render_list(m, token="T")
    assert 'data-wd-total-n="4"' in frag                         # 7 은 두 곳에 서도 한 번
    page = dv.render_page("T", m=m, q="없는글")
    assert 'data-wd-total-all="4"' in page and 'value="없는글"' in page
    z = page[page.index("data-wd-fzero"):][:200]
    assert " hidden>" in z and "에 맞는" not in z
    m2 = _m(singles=[_row(7), _row(8), _row(9)], counts={"ready": 3, "tidy": 0, "other": 0, "total": 3})
    assert 'data-wd-total-n="3"' in dv.render_list(m2, token="T")
