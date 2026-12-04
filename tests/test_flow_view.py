"""작업 흐름 고리와 아홉 칸(이슈 #1082, spec 1055 §5.4 태스크 4). 행은 `flow.rows` 로 만든다 — 그림이 행 모델과
같은 어휘를 쓰는지 함께 잰다."""
import datetime as dt
import pathlib
import re

import flow
import flow_view as fv
import tracker
import ui
from helpers import css_rule, media_block

WD = pathlib.Path(__file__).resolve().parent.parent
NOW = dt.datetime(2026, 10, 14, 15, 0, 0)


def _row(state="open", *, sess=None, reqs=(), **kw):
    issue = {"id": 1, "title": "t", "state": state, "_rep_state": state, "done_at": kw.pop("done_at", None)}
    got = flow.rows([issue], [sess] if sess else [], list(reqs), kw.pop("dcounts", {}),
                    today="2026-10-14", now=NOW, **kw)
    return got[0]


def _sess(group, kind, iid=1, **states):
    return {"key": "aaaaaaaa", "bg": "aaaaaaaa1111", "sid": "s", "iid": iid, "title": "잡 이름", "n": 1, "gen": 1,
            "group": group, "kind": kind, "status": "일하는 중", "cost": "", "run": "", "bar": [],
            "start": "2026-10-14T09:00:00", "ended_at": "", "live": True, "wait_min": 3,
            "steps": {"phases": [{"name": n, "state": states.get(n, "u"), "steps": []} for n in tracker.STEPS]}}


def _req(rid, state):
    return {"id": rid, "issue_id": 1, "repo": "", "branch": "b", "base": "develop", "state": state,
            "created": "2026-10-14T14:00:00", "updated": "2026-10-14T14:30:00"}


def _classes(html, tag_cls):
    return re.findall(rf'class="{tag_cls} wf-s-([a-z]+)"', html)


# ── 고리 ────────────────────────────────────────────────────────────────────

def test_ring_geometry_matches_mockup():
    assert fv.SLICE_D[0] == "M10 10L10.00 3.30A6.7 6.7 0 0 1 16.37 7.93Z"
    assert fv.SLICE_D[4] == "M10 10L3.63 7.93A6.7 6.7 0 0 1 10.00 3.30Z"
    assert fv.ARC_D[0] == "M11.39 1.21A8.9 8.9 0 0 1 18.79 8.61"
    assert fv.ARC_D[3] == "M1.21 8.61A8.9 8.9 0 0 1 8.61 1.21"


def test_ring_is_20px_svg_with_five_slices_and_four_arcs():
    r = _row(sess=_sess("work", "working", 계획="d", 리뷰="c"), reqs=[])
    h = fv.ring(r)
    assert h.startswith('<svg class="wf-ring" viewBox="0 0 20 20" width="20" height="20" role="img"')
    assert _classes(h, "wf-sl") == ["k", "d", "k", "c", "u"]
    assert _classes(h, "wf-ar") == ["q", "u", "u", "u"]
    assert "<title>설계 · 건너뜀</title>" in h and "<title>리뷰 · 하는 중</title>" in h
    assert "<title>대기 · 머지 요청 전</title>" in h
    assert "wf-ctr" not in h


def test_ring_center_marks():
    assert 'class="wf-ctr wf-s-w"' in fv.ring(_row(sess=_sess("wait", "decision", 설계="w")))
    merged = _row("done", reqs=[_req(5, "merged")], done_at="2026-10-14T10:00:00")
    assert 'class="wf-ctr wf-s-ok"' in fv.ring(merged) and "<title>머지됨</title>" in fv.ring(merged)
    failed = _row(reqs=[_req(5, "failed")])
    h = fv.ring(failed)
    assert 'class="wf-ctr wf-s-f"' in h and _classes(h, "wf-ar") == ["d", "d", "f", "u"]


def test_ring_center_is_drawn_not_icon_font():
    h = fv.ring(_row(sess=_sess("wait", "decision", 설계="w")))
    assert "msr" not in h and "<text" not in h          # 아이콘 글꼴(97개 subset)도 글자도 아니다 — SVG 선


def test_prior_failures_in_titles_and_badge():
    reqs = [_req(793, "failed"), _req(795, "failed"), _req(796, "merged")]
    r = _row("done", reqs=reqs, done_at="2026-10-14T18:00:00")
    assert "<title>진행 · 끝남 · 앞선 실패 2</title>" in fv.ring(r)
    c = fv.cells(r)
    assert '<i class="wf-cx wf-mg wf-s-d" title="진행 · 끝남 · 앞선 실패 2"><b class="wf-n">2</b></i>' in c
    assert c.count("wf-n") == 1


def test_no_merge_axis_circle_and_dash_cell():
    r = _row("done", done_at="2026-10-14T08:00:00")
    assert '<circle class="wf-no"' in fv.ring(r) and "<title>요청 없이 닫힌 이슈</title>" in fv.ring(r)
    assert "wf-ar" not in fv.ring(r)
    assert f'<span class="wf-none" title="{flow.NO_MERGE_CLOSED}">—</span>' in fv.cells(r)


def test_issueless_session_band_and_unknown_slices():
    (r,) = flow.rows([], [_sess("work", "working", iid=None)], [], {}, today="2026-10-14", now=NOW)
    h = fv.ring(r)
    assert _classes(h, "wf-sl") == ["g"] * 5 and "<title>설계 · 단계 모름</title>" in h
    assert flow.NO_MERGE_FREE in h
    c = fv.cells(r)
    assert c.count("wf-cx") == 1 and "wf-band wf-s-g" in c and "wf-none" in c


def test_label_reads_both_axes():
    r = _row(sess=_sess("wait", "relaunch", 계획="d"), reqs=[])
    lab = fv.label(r)
    assert lab.startswith("세션 설계 건너뜀, 계획 내 차례, 띄우기") and "머지 대기 머지 요청 전" in lab
    assert lab.endswith("내 차례")


def test_titles_are_escaped():
    r = _row(sess=_sess("work", "working", 설계="c"))
    r["slices"][0] = dict(r["slices"][0], word='<x"')
    assert "<x" not in fv.ring(r) and ui.esc('<x"') in fv.ring(r) and ui.esc('<x"') in fv.cells(r)


# ── 아홉 칸 ─────────────────────────────────────────────────────────────────

def test_cells_nine_with_gap_between_axes():
    r = _row(sess=_sess("work", "working", 구현="c"), reqs=[_req(9, "approved")])
    c = fv.cells(r)
    assert c.startswith('<span class="wf-cells" aria-hidden="true">')
    assert c.count('class="wf-cx') == 9 and c.count('class="wf-zg"') == 1
    assert c.index("wf-zg") > c.index('title="리포트') and c.index("wf-zg") < c.index('title="대기')
    assert re.findall(r'class="wf-cx(?: wf-mg)? wf-s-([a-z]+)"', c) == ["k", "k", "c", "k", "k", "d", "r", "u", "u"]
    assert c.count("wf-mg") == 4


def test_mark_wraps_ring_and_cells():
    r = _row()
    assert fv.mark(r) == f'<span class="wf-mark">{fv.ring(r)}{fv.cells(r)}</span>'


# ── CSS ─────────────────────────────────────────────────────────────────────

CSS = (WD / "web" / "shell.css").read_text(encoding="utf-8")


def test_cells_hidden_by_default_and_open_on_hover_focus_sel():
    assert "display:none" in css_rule(CSS, ".wf-cells")
    sel = ",".join(fv._SEL_OPEN)
    assert sel == ".wf-row:hover .wf-cells,.wf-row:focus-within .wf-cells,.wf-row.sel .wf-cells"
    assert "display:inline-flex" in css_rule(CSS, sel)


def test_every_state_key_has_a_color_rule():
    for k in flow.WORD:
        if k == "u":
            continue                                   # 아직 = 색 없음(점선·빈 조각)
        assert f".wf-s-{k}" in CSS, k


def test_stripes_stop_under_reduced_motion():
    assert "animation:wf-flow" in CSS
    block = media_block(CSS[CSS.index(".wf-mark{"):], "@media (prefers-reduced-motion: reduce){")
    assert ".wf-cx{animation:none}" in block


def test_symbols_drawn_by_css_not_icon_font():
    for k, glyph in (("w", "!"), ("ok", "✓"), ("f", "✕")):
        assert f'content:"{glyph}"' in css_rule(CSS, f".wf-cx.wf-s-{k}::before")


def test_new_class_names_do_not_collide():
    """wf- 이름은 이 판이 처음 쓴다 — 다른 CSS 본문(셸·화면 모듈)과 JS 에 같은 이름이 없어야 한다.

    예외는 도구줄 셋(`wf-bar`·`wf-seg`·`wf-tools`)이다 — 일정 화면의 보기 나눔(`plan.view_bar`, #2348 판 3)이 셸 CSS 를
    새로 짓지 않고 같은 꼴을 쓴다. 허용은 `plan.py` 하나, 이 셋뿐이다(그 밖의 이름·파일은 그대로 겹침 금지)."""
    mine = set(re.findall(r"\.(wf-[a-z0-9-]+)", CSS))
    assert {"wf-ring", "wf-cells", "wf-cx", "wf-mark"} <= mine
    shared = {"plan.py": {"wf-bar", "wf-seg", "wf-tools"}}
    others = []
    for f in sorted(WD.glob("*.py")) + sorted((WD / "web").glob("*.js")) + sorted((WD / "web").glob("*.css")):
        if f.name in ("flow_view.py", "shell.css"):
            continue
        text = f.read_text(encoding="utf-8")
        others += [(f.name, n) for n in mine - shared.get(f.name, set()) if re.search(rf"(?<![\w-]){re.escape(n)}(?![\w-])", text)]
    assert not others
    # 셸 CSS 안에서도 wf- 규칙은 이 절 하나에만 산다
    first = CSS.index(".wf-mark{")
    assert not re.search(r"\.wf-", CSS[:first])
