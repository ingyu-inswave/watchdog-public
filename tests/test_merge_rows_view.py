"""머지 큐 행·줄·절 그리기(이슈 #2413 판 1) — `merge_rows_view` 와 `web/mq.css`.

그물의 축: ① 행 summary 안에 링크·단추·폼 0(판단 3·4), 앵커·열쇠·꼬리 머리 「큐 N · 저장소 · 」 ② 몸통 또는 빈 자리
③ 상태 여섯 아이콘·색 클래스 ④ 줄 행의 칸 일곱과 꼬리 ⑤ 빈 절은 빠지고 줄 절은 j/k 밖 ⑥ `mq.css` 는 `.mq` 아래 토큰만.
"""
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import merge_rows_view as V  # noqa: E402
import ui  # noqa: E402

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CSS = open(os.path.join(HERE, "web", "mq.css"), encoding="utf-8").read()


def _band():
    return {"state": "running", "idx": 2, "total": 3, "current": {"name": "pytest"}, "normal": {"sec": 100.0},
            "stages": [{"name": "준비", "state": "done", "normal_sec": 10, "took_sec": 9},
                       {"name": "pytest", "state": "run", "normal_sec": 80},
                       {"name": "올리기", "state": "todo", "normal_sec": 10}]}


def _item(rid=5, kind="queue", word="자동 차례", **over):
    it = {"id": rid, "kind": kind, "word": word, "issue": 7, "title": "#7 제목", "repo": "edge",
          "repo_label": "EdgeSquare", "tail": "다음 차례 · 15:06 시작", "time": "15:18쯤 머지", "band": None,
          "two": True, "folded": [], "row": {}}
    it.update(over)
    return it


def _summary(h):
    """행 머리 — 판 2 부터 `<button type="button" class="mq-row…">`(옛 summary 자리)."""
    m = re.search(r'<button type="button" class="mq-row[^"]*"[^>]*>(.*?)</button>', h, re.S)
    assert m, h
    return m.group(0)


def _sheet(h):
    m = re.search(r'<template class="mq-sheet">(.*?)</template>', h, re.S)
    assert m, h
    return m.group(1)


def _lane(**over):
    ln = {"key": "edge", "label": "EdgeSquare", "kind": "halt", "word": "정지", "q": 2,
          "tail": ["#2351 jsTest 실패로 정지 · 수리 없음 — 눌러서 정지 해제", "push 대기 3"],
          "cells": {"now": ("halt", "정지 — #2351 jsTest 실패"), "gate": "보통 12분 48초", "batch": "—",
                    "out": "push 대기 3"}, "kick": None}
    ln.update(over)
    return ln


def test_item_row_is_a_button_and_body_is_a_template():
    items = [_item(1, "run", "도는 중", band=_band(), tail="pytest 2/3 · 1분째 / 보통 1분 40초", sig="running|"),
             _item(2, "queue", "자동 차례", sig="approved||b"),
             _item(3, "fail", "실패", tail="게이트 종료코드 1", sig="failed|repairing"),
             _item(4, "ok", "머지됨", two=False, tail="게이트 6분 29초", sig="merged"),
             _item(6, "unc", "확인 불가", tail="워커가 멈췄다", sig="running|u")]
    for it in items:
        h = V.item_html(it, "<p>B</p>")
        s = _summary(h)
        inner = s[s.index(">") + 1:-len("</button>")]
        for bad in ("<a", "<button", "<form", "<div"):
            assert bad not in inner, (it["kind"], bad)
        rid = it["id"]
        assert f'id="mq{rid}"' in h and 'tabindex="-1"' in h and f'data-mpkeep="mq{rid}"' in h
        assert f'data-mpsig="{it["sig"]}"' in h
        assert f'class="mq-l2" title="큐 {rid} · EdgeSquare · ' in s
        assert f'>큐 {rid} · EdgeSquare · {it["tail"]}</span>' in s
        assert f'aria-label="{it["word"]} {it["title"]}"' in s
        assert f'data-kind="{it["kind"]}"' in h
        sh = _sheet(h)
        assert f'class="mq-sh-t" title="{it["title"]}">{it["title"]}</h3>' in sh
        assert 'data-close="1" aria-label="닫기"' in sh
        assert f'class="mq-sh-m">큐 {rid} · EdgeSquare · {it["word"]} · {it["tail"]}</p>' in sh
        assert 'data-mpbody="1"><p>B</p></div>' in sh
        assert h.endswith("</template></div>")
    assert '<span class="mp-track mq-track" role="img"' in _summary(V.item_html(items[0]))
    assert "mp-track" not in V.item_html(items[1])
    assert 'class="mq-row two"' in V.item_html(items[1])
    assert 'class="mq-row"' in V.item_html(items[3])
    assert "<details" not in V.item_html(items[1]) and "<summary" not in V.item_html(items[1])


def test_run_tail_fold_span_is_phone_only():
    """도는 행 꼬리의 「 / 보통 …」 토막은 `.mq-pn` 으로 감싸고(글은 그대로, title 은 전문) 폰 질의만 숨긴다(판단 4 두 줄)."""
    it = _item(5, "run", "도는 중", tail="pytest 2/7 · 4분 33초째 / 보통 6분 29초 · 13% 느림", tail_fold=" / 보통 6분 29초")
    s = _summary(V.item_html(it))
    assert ('<span class="mq-l2" title="큐 5 · EdgeSquare · pytest 2/7 · 4분 33초째 / 보통 6분 29초 · 13% 느림">'
            '큐 5 · EdgeSquare · pytest 2/7 · 4분 33초째<span class="mq-pn"> / 보통 6분 29초</span> · 13% 느림</span>') in s
    assert "mq-pn" not in V.item_html(_item(6))
    css = V.__dict__.get("CSS") or open(os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                                                     "web", "mq.css"), encoding="utf-8").read()
    coarse = css[css.index("@media (max-width:1179px) and (pointer:coarse){"):]
    coarse = coarse[:coarse.index("\n}\n")]
    assert ".mq .mq-l2 .mq-pn{display:none}" in coarse
    assert css.count(".mq-pn") == 1, "데스크톱·판·시트에는 숨김 규칙이 없다"


def test_item_body_or_placeholder(monkeypatch):
    it = _item(9)
    assert 'data-mpbody="1"><p>X</p></div>' in V.item_html(it, "<p>X</p>")
    monkeypatch.setattr(ui, "base", lambda: "/b")
    h = V.item_html(it, None)
    assert 'data-mpbody="0"' in h and 'href="/b/merge#mq9"' in h and "지금 새로 고침" in h
    monkeypatch.setattr(ui, "base", lambda: "")
    assert 'href="/merge#mq9"' in V.item_html(it, None)


def test_icons_and_classes_are_the_six():
    want = {"run": ("progress_activity", "k-run"), "queue": ("schedule", "k-queue"), "wait": ("priority_high", "k-wait"),
            "fail": ("warning", "k-fail"), "ok": ("check_circle", "k-ok"), "off": ("delete_outline", "k-off")}
    for kind, (ic, cls) in want.items():
        s = _summary(V.item_html(_item(1, kind, "w")))
        spin = " spin" if kind == "run" else ""      # 도는 중만 돈다(이슈 #20252)
        assert f'<span class="mq-ic {cls}"><span class="msr{spin}" aria-hidden="true">{ic}</span></span>' in s, kind
    fix = _summary(V.item_html(_item(1, "fix", "w")))
    assert '<span class="mq-ic k-run"><span class="msr spin" aria-hidden="true">progress_activity</span>' in fix, \
        "수리 중 행은 수리 중 알약과 같은 도는 아이콘이다"
    lane = V.lane_html(_lane(kind="halt"))
    assert '<span class="mq-ic k-halt"><span class="msr" aria-hidden="true">pause_circle</span>' in lane
    post = V.lane_html(_lane(kind="post", word="머지 뒤 작업"))
    assert '<span class="mq-ic k-queue"><span class="msr" aria-hidden="true">schedule</span>' in post
    have = set(open(os.path.join(HERE, "assets", "msr-icons.txt"), encoding="utf-8").read().split())
    assert set(V.ICON.values()) <= have
    assert {"sync", "expand_more"} <= have


def test_lane_html_cells_and_tail():
    h = V.lane_html(_lane())
    assert 'class="mq-item mq-lane halt"' in h and 'id="lane-edge"' in h and 'data-mpkeep="lane-edge"' in h
    assert 'data-kind="halt"' in h
    s = _summary(h)
    for bad in ("<a", "<form", "<div"):
        assert bad not in s
    assert s.count("<button") == 1
    assert ('<span class="mq-l2" title="#2351 jsTest 실패로 정지 · 수리 없음 — 눌러서 정지 해제 · push 대기 3">'
            in s)
    cells = re.search(r'<span class="mq-cells">(.*?)</span><span class="mq-tm', s, re.S).group(1)
    assert cells.count('class="mq-c') == 7
    assert "정지 — #2351 jsTest 실패" in cells and ">2<" in cells and "보통 12분 48초" in cells
    assert ">—<" in cells and "push 대기 3" in cells
    # 오늘 머지(오른쪽 수)·오늘 정지(보통 글자 — 빨강은 「지금」 칸 몫) 칸이 내보내기 뒤에 선다(이슈 #20179 판 3)
    lane = _lane(cells=dict(_lane()["cells"], today_merged="3", today_halts="2번 · 39분"))
    c2 = re.search(r'<span class="mq-cells">(.*?)</span><span class="mq-tm', V.lane_html(lane), re.S).group(1)
    assert c2.endswith('<span class="mq-c r num" title="3"><span class="tx">3</span></span>'
                       '<span class="mq-c num" title="2번 · 39분"><span class="tx">2번 · 39분</span></span>')
    assert c2.index("push 대기 3") < c2.index(">3<")
    assert cells.endswith('<span class="mq-c r num" title="—"><span class="tx">—</span></span>'
                          '<span class="mq-c num" title="—"><span class="tx">—</span></span>')
    assert '<span class="mq-tm num">대기 2</span>' in s
    assert '<span class="w">EdgeSquare</span>' in s and '<span class="w">정지</span>' in s
    assert 'aria-label="EdgeSquare 머지 정지"' in s
    assert '<button type="button" class="mq-row"' in h
    sh = _sheet(h)
    assert 'class="mq-sh-t" title="EdgeSquare 머지 · 정지">EdgeSquare 머지 · 정지</h3>' in sh
    assert 'class="mq-sh-m">#2351 jsTest 실패로 정지 · 수리 없음 — 눌러서 정지 해제 · push 대기 3</p>' in sh
    ok = V.lane_html(_lane(key="claude", label="claude-home", kind="ok", word="쉼", q=0))
    assert 'class="mq-item mq-lane"' in ok and "대기 0" in ok
    assert 'data-mpbody="1">B</div>' in V.lane_html(_lane(), "B")


def test_sections_drop_when_empty_and_lanes_are_not_walkable():
    assert V.list_section("needs", "손댈 것", "1", [], {}) == ""
    h = V.list_section("needs", "손댈 것", "2", [_item(1), _item(2)], {"mq1": "<i>B1</i>"}, more_html="<p>M</p>")
    assert h.count('<div class="mq-list" data-rows>') == 1
    assert 'data-sec="needs"' in h and '손댈 것 <span class="n num">2</span>' in h
    assert 'data-mpbody="1"><i>B1</i>' in h and h.count('data-mpbody="0"') == 1
    assert h.endswith("<p>M</p></section>")
    lanes = V.lanes_section([_lane(), _lane(key="claude", label="claude-home", kind="ok", word="쉼")],
                            {"lane-claude": "<b>C</b>"})
    assert "data-rows" not in lanes
    assert 'data-sec="lanes"' in lanes and 'id="lane-edge"' in lanes and 'id="lane-claude"' in lanes
    assert 'data-mpbody="1"><b>C</b>' in lanes
    assert 'class="mq-lanehead" aria-hidden="true"' in lanes
    assert V.CELL_HEAD == ("저장소", "지금", "대기", "머지 게이트", "배치 게이트", "내보내기", "오늘 머지", "오늘 정지")
    head = re.search(r'<div class="mq-lanehead" aria-hidden="true">(.*?)</div>', lanes).group(1)
    assert head == ('<span>저장소</span><span>지금</span><span class="r">대기</span><span>머지 게이트</span>'
                    '<span>배치 게이트</span><span>내보내기</span><span class="r">오늘 머지</span>'
                    '<span title="오늘 서 있었던 횟수와 시간 — 지금 상태는 「지금」 칸">오늘 정지</span>')


def test_stale_and_fold():
    s = V.stale_line()
    assert 'class="mq-stale"' in s and 'class="mp-seen num"' in s and "갱신 끊김" in s and ">sync<" in s
    f = V.fold_html("help", "이 화면 도움말", "<p>H</p>")
    assert f.startswith('<details class="mq-fold" data-fold="help"><summary>')
    assert ">expand_more<" in f and '<span class="t">이 화면 도움말</span>' in f and '<div class="mq-fold-b"><p>H</p>' in f


# ── web/mq.css ────────────────────────────────────────────────────────────────

def _root_tokens():
    shell = open(os.path.join(HERE, "web", "shell.css"), encoding="utf-8").read()
    m = re.search(r":root\{(.*?)\n\}", shell, re.S)
    return set(re.findall(r"(--[\w-]+)\s*:", m.group(1)))


def _rules(css):
    """(선택자, 선언) — @container·@media 안까지 편다. 주석은 뺀다."""
    css = re.sub(r"/\*.*?\*/", "", css, flags=re.S)
    out = []
    for m in re.finditer(r"([^{}]+)\{([^{}]*)\}", css):
        sel = m.group(1).strip()
        sel = re.sub(r"^@[^{]*$", "", sel).strip()
        if sel.startswith("@"):
            continue
        out.append((sel, m.group(2)))
    return out


def test_lane_grid_has_a_track_per_head_and_fits_the_narrowest_desktop():
    """줄 표 grid 는 머리 칸마다 한 열이고, 열 바닥 합이 컨테이너 바닥 860(줄 절 테두리 둘 빼고 858) 안이다 — 넘치면
    좁은 데스크톱에서 끝 칸이 `.mq-sec` 의 overflow 로 잘린다(이슈 #20179 판 3 — 6열 → 8열)."""
    decl = next(d for s, d in _rules(CSS) if ".mq .mq-lanehead" in s and "grid-template-columns" in d)
    cols = re.search(r"grid-template-columns:([^;]+)", decl).group(1).strip()
    tracks = re.findall(r"minmax\([^)]*\)|\S+", cols)
    assert len(tracks) == len(V.CELL_HEAD), tracks
    floor = sum(int(re.match(r"(?:minmax\()?(\d+)px", t).group(1)) if re.match(r"(?:minmax\()?\d+px", t) else 0
                for t in tracks)
    assert floor <= 858, floor


def _lane_widths(width):
    """줄 표 grid 를 `width`(px) 에 풀었을 때 열 폭 — 고정 `Npx` 와 `minmax(Npx,Kfr)` 만 안다(그 밖 꼴이면 시험이 진다).
    fr 풀기는 CSS Grid 의 「fr 크기 찾기」 그대로다 — 바닥이 제 몫보다 큰 열은 바닥에 묶고 남는 폭을 다시 나눈다."""
    decl = next(d for s, d in _rules(CSS) if ".mq .mq-lanehead" in s and "grid-template-columns" in d)
    cols = re.search(r"grid-template-columns:([^;]+)", decl).group(1).strip()
    spec = []
    for t in re.findall(r"minmax\([^)]*\)|\S+", cols):
        m = re.fullmatch(r"(\d+)px", t) or re.fullmatch(r"minmax\((\d+)px,\s*(\d*\.?\d+)fr\)", t)
        assert m, t
        spec.append((int(m.group(1)), float(m.group(2)) if m.lastindex == 2 else 0.0))
    size = [b if k == 0 else None for b, k in spec]
    while True:
        flex = [i for i, s in enumerate(size) if s is None]
        left = width - sum(s for s in size if s is not None)
        fr = left / sum(spec[i][1] for i in flex) if flex else 0
        tight = [i for i in flex if spec[i][0] > fr * spec[i][1]]
        if not tight:
            return [s if s is not None else fr * spec[i][1] for i, s in enumerate(size)]
        for i in tight:
            size[i] = spec[i][0]


def test_lane_grid_keeps_out_cell_wide_at_1280():
    """1280 뷰포트의 `.mq` 984(테두리 빼고 982)에서 내보내기 칸이 「push 대기 세는 중 · 배포 최신」(글 약 185 + 여백 24)을,
    배치 게이트 칸이 「17:20부터 도는 중」(여백 포함 약 139)을 싣는다 — 새 오늘 칸 둘이 옛 칸을 좁히지 않게(이슈 #20179
    판 3 리뷰·1280 캡처, 시안 판단 30). 860 에서도 넘치지 않는다."""
    w = dict(zip(V.CELL_HEAD, _lane_widths(982)))
    assert w["내보내기"] >= 208.5, w           # 358 × 1.4/2.4 = 208.8
    assert w["머지 게이트"] >= 148, w           # 358 × 1/2.4 = 149.2
    assert w["배치 게이트"] >= 148, w
    assert sum(_lane_widths(858)) <= 858 + 0.5


def test_mq_css_tokens_only():
    code = re.sub(r"/\*.*?\*/", "", CSS, flags=re.S)       # 주석의 이슈 번호(#2413)는 색이 아니다
    assert not re.search(r"#[0-9a-fA-F]{3,8}\b", code)
    tokens = _root_tokens()
    used = set(re.findall(r"var\((--[\w-]+)\)", CSS))
    assert used and used <= tokens, used - tokens
    rules = _rules(CSS)
    assert len(rules) > 20
    for sel, decl in rules:
        for part in sel.split(","):
            part = part.strip()
            # @container/@media 머리는 _rules 가 지운다 — 남는 것은 선택자뿐
            assert part.startswith(".mq"), (sel, part)
        for size in re.findall(r"font-size:\s*([^;]+)", decl):
            size = re.sub(r"^calc\((\d+px) \* var\(--uz, 1\)\)$", r"\1", size.strip())   # 글자 크기 곱 토큰(이슈 #20317 판 2)
            ok = (size.strip() in ("14px", "12px") or (".msr" in sel and size.strip() == "20px")
                  or (".mq-sh-t" in sel and size.strip() == "16px"))     # 시트·판 제목만 16(§3)
            assert ok, (sel, size)
        for w in re.findall(r"font-weight:\s*([^;]+)", decl):
            assert w.strip() in ("400", "600"), (sel, w)
        for prop, val in re.findall(r"\b(padding|margin|gap|column-gap|row-gap)(?:-\w+)?:\s*([^;]+)", decl):
            for px in re.findall(r"(-?\d+)px", val):
                n = abs(int(px))
                assert n == 2 or n % 4 == 0, (sel, prop, val)
    assert ".mq .mq-item:target{" in CSS
    assert ".mq .mq-live:not(.is-stale) .mq-stale{display:none}" in CSS
    assert "@container (min-width:860px)" in CSS and "@media (prefers-reduced-motion:reduce)" in CSS
    assert ".mq{container-type:inline-size;font-size:calc(14px * var(--uz, 1));line-height:1.5" in CSS
    # 셸 이름을 새로 정의하지 않는다
    for shell in (".row", ".drow", ".sec", ".panel", ".sheet", ".btn"):
        assert not re.search(r"\.mq\s+\%s[\s{,:.]" % re.escape(shell), CSS), shell


def test_mq_css_covers_shell_parts_in_the_sheet():
    """판·시트는 보이므로 셸 부품(카드·단추·알약·알림)도 14/12·400/600·4의 배수로 덮는다(판단 42, 코드 대조)."""
    rules = _rules(CSS)
    for want in (".mq .mq-sh .btn.sm", ".mq .mq-sh .pill", ".mq .mq-sh .card-title", ".mq .mq-sh .meta",
                 ".mq .mq-sh .mq-srow", ".mq .mq-sh .alert", ".mq.mq-side .mq-grid", ".mq .mq-cf-box",
                 ".mq .mq-panel", ".mq .mq-sh-t", ".mq .mq-x"):
        assert any(want in [p.strip() for p in sel.split(",")] for sel, _d in rules), want
    assert ".mq .mq-cf.is-on [data-mqcf-go]{display:none}" in CSS
    # 상태 행 오른쪽(.mq-sr, 안 접힌다) 안의 「지금 push」 둘째 걸음 — 열리면 .mq-sr 를 풀어 상자가 행 아래 온 폭으로 접힌다
    # (판 2 점검기: 판·시트 scrollWidth 1262~1576px)
    assert ".mq .mq-srow:has(.mq-cf.is-on)>.mq-sr{display:contents}" in CSS
    assert ".mq .mq-cf.is-on{flex-basis:100%;min-width:0}" in CSS
    assert re.search(r"\.mq \.mq-cf-t\{[^}]*overflow-wrap:anywhere", CSS)


def test_mq_js_dims_other_primaries_while_a_step_is_open():
    """둘째 걸음이 열리면 같은 판·시트의 다른 주 단추는 테두리 단추로(주 단추 하나), 닫으면 돌아온다(판 2 점검기)."""
    js = ui.MQ_JS
    assert "function cfDim(f,on)" in js and "cfDim(f,on)" in js.split("function cfShow")[1].split("}")[0] + "}"
    body = js.split("function cfDim(f,on)")[1].split("function cfShow")[0]
    assert "closest('.mq-sh')" in body and "data-mqcf-dim" in body and "classList.add('ghost')" in body
    assert "classList.remove('ghost')" in body and "f.contains(b)" in body


def test_ui_carries_mq_css():
    assert ui.MQ_CSS == CSS


def test_unc_icon_and_class():
    assert V.ICON["unc"] == "warning"
    html = V.item_html({"id": 5, "kind": "unc", "word": "확인 불가", "title": "#7", "repo_label": "E",
                                      "tail": "t", "time": "14:40", "two": True})
    assert 'mq-ic k-fail' in html and "warning</span>" in html



def test_mq_css_covers_lane_steps():
    rules = _rules(CSS)
    sels = {p.strip() for sel, _d in rules for p in sel.split(",")}
    for want in (".mq .mq-steps", ".mq .mq-step", ".mq .mq-bars", ".mq .mq-bars i.ov", ".mq .mq-runs"):
        assert want in sels, want


def test_halt_row_points_at_its_lane_without_sharing_its_key():
    """정지 행(이슈 #20115) — 줄의 열쇠를 겹쳐 달지 않고 `data-mqlane` 으로만 잇는다. 몸통(template)이 없다."""
    it = {"lane": "edge", "kind": "halt", "word": "정지", "title": "머지 큐가 멈췄다 · E<dge · 18:16 부터", "tail": "#9 정지"}
    h = V.list_section("needs", "손댈 것", "2", [it, _item(5)], {"mq5": "<p>B</p>"})
    assert h.index('id="halt-edge"') < h.index('id="mq5"') and h.count("data-mpkeep=") == 2
    row = h[h.index('<div class="mq-item" id="halt-edge"'):h.index('<div class="mq-item" id="mq5"')]
    assert 'data-mpkeep="halt-edge" data-mqlane="lane-edge"' in row and 'tabindex="-1"' in row
    assert "<template" not in row and "data-mpbody" not in row and "E&lt;dge" in row and "E<dge" not in row
    assert 'aria-label="정지 머지 큐가 멈췄다' in row and "k-halt" in _summary(row)


def test_row_without_tail_has_no_dangling_dot():
    """꼬리 글이 빈 행(머지됨)의 둘째 줄이 가운뎃점으로 끝나지 않는다."""
    h = V.item_html({"id": 7, "title": "t", "word": "머지됨", "kind": "ok", "repo_label": "appone", "tail": ""})
    assert 'title="큐 7 · appone"' in h and "appone · <" not in h


def test_a_row_of_another_pc_names_it_once():
    """브랜치가 있는 다른 PC 를 한 번 댄다. 까닭이 이미 그 이름으로 시작하면 표지가 없고, 이 PC 의 것에는 아무것도 없다."""
    mark = '<span class="pc-n">w1</span>'
    assert mark in V.item_html(_item(pc="w1", tail="다음 차례"))
    assert mark not in V.item_html(_item(pc="w1", tail="보류 — w1 에 닿지 않아 브랜치 a 를 못 받았다"))
    assert "pc-n" not in V.item_html(_item(pc="")) + V.item_html(_item())
