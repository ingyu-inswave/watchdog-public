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
    새로 짓지 않고 같은 꼴을 쓴다. 허용은 `plan.py` 의 이 셋과, 보기 바꾸기 줄 공용 함수(`ui.view_bar`, #20007 판 3)의
    `wf-seg` 뿐이다(그 밖의 이름·파일은 그대로 겹침 금지)."""
    mine = set(re.findall(r"\.(wf-[a-z0-9-]+)", CSS))
    assert {"wf-ring", "wf-cells", "wf-cx", "wf-mark"} <= mine
    shared = {"plan.py": {"wf-bar", "wf-seg", "wf-tools"}, "ui.py": {"wf-seg"}}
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


# ── 끝남 뒤 단계(이슈 #2415 Task 7) — 고리 가운데 표식(R25)·최근 끝남 꼬리(판단 22·R17)·시트 판(pC2) ──

def _code(k, word="낱말", det="근거", items=(), none=False):
    return {"k": k, "word": word, "det": det, "items": list(items), "worst": None, "none": none}


def _ctr(h):
    m = re.search(r'<g class="wf-ctr wf-s-([a-z]+)">(.*?)</g>', h)
    return (m.group(1), m.group(2)) if m else None


def _merged_done():
    return dict(_row("done", reqs=[_req(5, "merged")], done_at="2026-10-14T12:00:00"))


def test_ring_center_follows_code_r25():
    base = _merged_done()
    want = {"ok": ("ok", fv.CENTER_D["ok"], "쓸 수 있음"), "wait": ("t", "M10 8.1V10.1L11.4 11.1", "기다림"),
            "fail": ("f", fv.CENTER_D["f"], "실패"), "me": ("w", fv.CENTER_D["w"], "내 차례")}
    for k, (cls, d, word) in want.items():
        g = _ctr(fv.ring(dict(base, code=_code(k, "쓸 수 있음" if k == "ok" else "낱말"))))
        assert g and g[0] == cls, k
        assert f'<path d="{d}"/>' in g[1] and f"<title>{word}</title>" in g[1], k
    run = _ctr(fv.ring(dict(base, code=_code("run"))))
    assert run == ("r", '<circle cx="10" cy="10" r="3.2"/><title>도는 중</title>')      # 경로 없는 채운 점
    assert "wf-ctr" not in fv.ring(dict(base, code=_code("none")))
    # code 없는 행은 지금 그대로 — 재지 못한 머지 행이 「쓸 수 있음」이라 말하지 않는다(판단 16)
    assert _ctr(fv.ring(base))[0] == "ok" and "<title>머지됨</title>" in fv.ring(base)


def test_ok_center_uses_stage_word_r25():
    """리뷰 반영 7 — 코드 변경 없음(k=ok)도 체크 표식이지만 「쓸 수 있음」이라 말하지 않는다 — 단계 자신의 낱말."""
    base = _merged_done()
    nochange = dict(base, code=_code("ok", "코드 변경 없음", ""))
    g = _ctr(fv.ring(nochange))
    assert g[0] == "ok" and "<title>코드 변경 없음</title>" in g[1] and "쓸 수 있음" not in fv.ring(nochange)
    assert fv.label(nochange).endswith("코드 변경 없음")
    assert "<title>쓸 수 있음</title>" in fv.ring(dict(base, code=_code("ok", "쓸 수 있음")))
    assert "<b>" not in fv.ring(dict(base, code=_code("ok", "<b>")))


def test_merged_check_narrowed_to_usable():
    merged = _merged_done()
    assert merged["center"] == "ok"
    h = fv.ring(dict(merged, code=_code("wait", "배포 전")))
    assert _ctr(h)[0] == "t" and fv.CENTER_D["ok"] not in h
    assert fv.label(dict(merged, code=_code("wait"))).endswith("기다림")


def test_center_colors_in_css():
    assert "var(--muted)" in css_rule(CSS, ".wf-s-t")
    assert "var(--accent)" in css_rule(CSS, ".wf-s-c,.wf-s-g,.wf-s-r")


def test_done_tail_word_r17():
    closed = _merged_done()
    assert closed["layer"] == "closed" and closed["status"] == "닫힘 · 3시간 전"
    closed["code"] = _code("wait", "배포 전", "관제소 배포 21:00 예정")
    assert fv.tail(closed) == '<span class="nw-k st-mute">배포 전</span> · 관제소 배포 21:00 예정 · 닫힘 3시간 전'
    rnd = dict(closed, layer="round", status="회차 끝 · 2시간 전 · 세션 글", code=_code("me", "머지 요청 전", ""))
    assert fv.tail(rnd) == '<span class="nw-k st-warn">머지 요청 전</span> · 회차 끝 2시간 전 · 세션 글'
    esc = dict(closed, code=_code("ok", "쓸 수 있음", "<b>"))
    assert "<b>" not in fv.tail(esc) and ui.esc("<b>") in fv.tail(esc)
    # 다른 구획 행은 code 가 있어도 꼬리 그대로
    other = _row(reqs=[_req(5, "merged")])
    assert other["bucket"] != "done" and fv.tail(dict(other, code=_code("wait"))) == fv.tail(other)


def _sheet_lines(h):
    acts = re.search(r'<div class="rp-acts" hidden>(.*?)</div>(?:<div class="rp-info"|$)', h, re.S).group(1)
    return [n.strip() for n in re.findall(r'<span class="msr"[^>]*>[a-z_]+</span> ([^<]+)</(?:a|button)>', acts)]


def test_sheet_has_code_panel_first(monkeypatch):
    import decision_panel
    r = _merged_done()
    item = {"repo": "watchdog", "label": "관제소", "rid": 5, "iid": 1, "k": "fail", "word": "배포 실패", "fix": "deploy",
            "done": 1, "n": 3, "end": "배포 확인", "steps": [("ok", "머지 게이트", "", ""), ("fail", "배포", "", "")]}
    r["code"] = _code("fail", "배포 실패", "관제소", items=[item])
    r["code_meta"] = {"state": "done", "end_kind": "완료", "done_at": "2026-10-14T12:00:00"}
    lp, sheet = fv._sheet(r, token="T", now=NOW)
    assert lp == " data-lp"
    info = sheet[sheet.index('<div class="rp-info" hidden>'):]
    assert '<p class="cd-sub">코드: 배포 실패 · 이슈: 12:00 닫힘(완료)</p>' in info and 'class="cd-pipe"' in info
    names = _sheet_lines(sheet)
    assert names[:2] == ["배포 기록 — 마지막 줄", "머지 큐 관제소 줄 — 손 배포 명령과 다시 배포"]
    # 다음 걸음 둘 · 대화 · 열기(주 단추) — 최근 끝남 시트에는 행 동작 줄이 없다(이슈 #2417 판단 24)
    # 고정 줄(이슈 #20011)은 대화 앞
    assert names[-3:] == [fv.SHEET_PIN, fv.SHEET_TALK, fv.SHEET_OPEN] and len(names) == 5
    # 결정 판이 있는 행은 결정 판이 이긴다 — 코드 판 없음
    monkeypatch.setattr(decision_panel, "go", lambda iid, rows: "<b>GO</b>")
    monkeypatch.setattr(fv, "_board", lambda token, d: "<p>판</p>")
    _lp, sheet2 = fv._sheet(dict(r, board={"issue": {"id": 1}, "rows": []}), token="T", now=NOW)
    assert "cd-sub" not in sheet2 and "<p>판</p>" in sheet2 and "배포 기록" not in sheet2
    # 다른 구획 행은 code 가 있어도 시트 그대로
    other = dict(_row(reqs=[_req(5, "merged")]), code=_code("wait"))
    assert "cd-sub" not in fv._sheet(other, token="T", now=NOW)[1]


def test_row_html_carries_now_to_sheet():
    r = _merged_done()
    r["code"] = _code("ok", "쓸 수 있음", "")
    r["code_meta"] = {"state": "done", "end_kind": "", "done_at": "2026-10-13T12:00:00"}
    h = fv.row_html(r, token="T", now=NOW)
    assert "이슈: 화 12:00 닫힘" in h                                  # 어제 → 요일 글(판단 28)


def test_build_attaches_code_to_done_and_merged_rows(monkeypatch):
    import codestage_facts
    rows = [dict(_merged_done(), key="a"), dict(_row(reqs=[_req(6, "merged")]), key="b"), dict(_row(), key="c")]
    rows[1]["center"], rows[2]["center"] = "ok", ""
    seen = []

    def fake(conn, rs, now):
        seen.extend(r["key"] for r in rs)
        for r in rs:
            r["code"] = _code("ok")
    monkeypatch.setattr(flow, "build", lambda conn, now=None, **kw: (rows, [], ""))
    monkeypatch.setattr(fv, "_attach_boards", lambda conn, rs: rs)
    monkeypatch.setattr(codestage_facts, "for_rows", fake)
    got, _n, _s = fv._build(NOW)
    assert seen == ["a", "b"] and "code" not in got[2]

    def boom(conn, rs, now):
        rs[0]["code"] = _code("ok")
        raise RuntimeError("git")
    for r in rows:
        r.pop("code", None)
    monkeypatch.setattr(codestage_facts, "for_rows", boom)
    got, _n, _s = fv._build(NOW)                    # 단계 셈이 터져도 목록은 지금 꼴로 선다
    assert all("code" not in r for r in got)


def test_bucket_counts_counts_folded_done_rows_only_while_filtering():
    """거르는 동안은 접이를 펴고 맞는 행을 보이므로(판단 35) 알약이 그 행도 센다 — 화면 거르기 셈과 같게(판단 29)."""
    import flow_view as fv
    rows = [{"bucket": "done", "old": True}, {"bucket": "done", "old": False}, {"bucket": "run"}]
    assert fv.bucket_counts(rows)["done"] == 1
    assert fv.bucket_counts(rows, filtering=True)["done"] == 2
