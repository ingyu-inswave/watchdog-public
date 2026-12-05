"""머지 큐 행·줄·절 그리기(이슈 #2413 판 1) — `merge_rows_view` 와 `web/mq.css`.

그물의 축: ① 행 summary 안에 링크·단추·폼 0(판단 3·4), 앵커·열쇠·꼬리 머리 「큐 N · 저장소 · 」 ② 몸통 또는 빈 자리
③ 상태 여섯 아이콘·색 클래스 ④ 줄 행의 칸 다섯과 꼬리 ⑤ 빈 절은 빠지고 줄 절은 j/k 밖 ⑥ `mq.css` 는 `.mq` 아래 토큰만.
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
    m = re.search(r"<summary[^>]*>(.*?)</summary>", h, re.S)
    assert m, h
    return m.group(0)


def _lane(**over):
    ln = {"key": "edge", "label": "EdgeSquare", "kind": "halt", "word": "정지", "q": 2,
          "tail": ["#2351 jsTest 실패로 정지 · 수리 없음 — 눌러서 정지 해제", "push 대기 3"],
          "cells": {"now": ("halt", "정지 — #2351 jsTest 실패"), "gate": "보통 12분 48초", "batch": "—",
                    "out": "push 대기 3"}, "kick": None}
    ln.update(over)
    return ln


def test_item_summary_has_no_controls():
    items = [_item(1, "run", "도는 중", band=_band(), tail="pytest 2/3 · 1분째 / 보통 1분 40초"),
             _item(2, "queue", "자동 차례"), _item(3, "fail", "실패", tail="게이트 종료코드 1"),
             _item(4, "ok", "머지됨", two=False, tail="게이트 6분 29초")]
    for it in items:
        h = V.item_html(it)
        s = _summary(h)
        for bad in ("<a", "<button", "<form"):
            assert bad not in s, (it["kind"], bad)
        rid = it["id"]
        assert f'id="mq{rid}"' in h and 'tabindex="-1"' in h and f'data-mpkeep="mq{rid}"' in h
        assert f'class="mq-l2" title="큐 {rid} · EdgeSquare · ' in s
        assert f'>큐 {rid} · EdgeSquare · {it["tail"]}</span>' in s
        assert f'aria-label="{it["word"]} {it["title"]}"' in s
        assert f'data-kind="{it["kind"]}"' in h
    assert "mp-track mq-track" in _summary(V.item_html(items[0]))
    assert "mp-track" not in V.item_html(items[1])
    assert 'class="mq-row two"' in V.item_html(items[1])
    assert 'class="mq-row"' in V.item_html(items[3])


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
        assert f'<span class="mq-ic {cls}"><span class="msr" aria-hidden="true">{ic}</span></span>' in s, kind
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
    for bad in ("<a", "<button", "<form"):
        assert bad not in s
    assert ('<span class="mq-l2" title="#2351 jsTest 실패로 정지 · 수리 없음 — 눌러서 정지 해제 · push 대기 3">'
            in s)
    cells = re.search(r'<span class="mq-cells">(.*?)</span><span class="mq-tm', s, re.S).group(1)
    assert cells.count('class="mq-c') == 5
    assert "정지 — #2351 jsTest 실패" in cells and ">2<" in cells and "보통 12분 48초" in cells
    assert ">—<" in cells and "push 대기 3" in cells
    assert '<span class="mq-tm num">차례 2</span>' in s
    assert '<span class="w">EdgeSquare</span>' in s and '<span class="w">정지</span>' in s
    assert 'aria-label="EdgeSquare 줄 정지"' in s
    ok = V.lane_html(_lane(key="claude", label="claude-home", kind="ok", word="쉼", q=0))
    assert 'class="mq-item mq-lane"' in ok and "차례 0" in ok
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
            assert size.strip() in ("14px", "12px") or (".msr" in sel and size.strip() == "20px"), (sel, size)
        for w in re.findall(r"font-weight:\s*([^;]+)", decl):
            assert w.strip() in ("400", "600"), (sel, w)
        for prop, val in re.findall(r"\b(padding|margin|gap|column-gap|row-gap)(?:-\w+)?:\s*([^;]+)", decl):
            for px in re.findall(r"(-?\d+)px", val):
                n = abs(int(px))
                assert n == 2 or n % 4 == 0, (sel, prop, val)
    assert ".mq .mq-item:target{" in CSS
    assert ".mq .mq-live:not(.is-stale) .mq-stale{display:none}" in CSS
    assert "@container (min-width:860px)" in CSS and "@media (prefers-reduced-motion:reduce)" in CSS
    assert ".mq{container-type:inline-size;font-size:14px;line-height:1.5" in CSS
    # 셸 이름을 새로 정의하지 않는다
    for shell in (".row", ".drow", ".sec", ".panel", ".sheet", ".btn"):
        assert not re.search(r"\.mq\s+\%s[\s{,:.]" % re.escape(shell), CSS), shell


def test_ui_carries_mq_css():
    assert ui.MQ_CSS == CSS
