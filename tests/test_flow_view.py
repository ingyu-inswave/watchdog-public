"""작업 흐름 고리와 아홉 칸(이슈 #1082, spec 1055 §5.4 태스크 4). 행은 `flow.rows` 로 만든다 — 그림이 행 모델과
같은 어휘를 쓰는지 함께 잰다."""
import datetime as dt
import pathlib
import re

import flow
import menucount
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
    c = fv.big_cells(r)                                      # 판 끝 「이번 회차가 한 일」의 머지 칸
    assert '<i class="wf-cx wf-mg wf-s-d"><b class="wf-n">2</b></i>진행' in c
    assert c.count("wf-n") == 1


def test_no_merge_axis_circle_and_dash_cell():
    r = _row("done", done_at="2026-10-14T08:00:00")
    assert '<circle class="wf-no"' in fv.ring(r) and "<title>요청 없이 닫힌 이슈</title>" in fv.ring(r)
    assert "wf-ar" not in fv.ring(r)
    assert f'<span class="wf-bnone">{flow.NO_MERGE_CLOSED}</span>' in fv.big_cells(r)


def test_issueless_session_band_and_unknown_slices():
    (r,) = flow.rows([], [_sess("work", "working", iid=None)], [], {}, today="2026-10-14", now=NOW)
    h = fv.ring(r)
    assert _classes(h, "wf-sl") == ["g"] * 5 and "<title>설계 · 단계 모름</title>" in h
    assert flow.NO_MERGE_FREE in h


def test_label_reads_both_axes():
    r = _row(sess=_sess("wait", "relaunch", 계획="d"), reqs=[])
    lab = fv.label(r)
    assert lab.startswith("세션 설계 건너뜀, 계획 내 차례, 띄우기") and "머지 대기 머지 요청 전" in lab
    assert lab.endswith("내 차례")


def test_titles_are_escaped():
    r = _row(sess=_sess("work", "working", 설계="c"))
    r["slices"][0] = dict(r["slices"][0], word='<x"')
    assert "<x" not in fv.ring(r) and ui.esc('<x"') in fv.ring(r) and ui.esc('<x"') in fv.big_cells(r)


# ── 행에 올리면 펴지던 아홉 칸은 걷었다(이슈 #20145 작업 6) ─────────────────────────────

def test_row_cells_are_gone_and_the_panel_keeps_nine():
    r = _row(sess=_sess("work", "working", 구현="c"), reqs=[_req(9, "approved")])
    assert not hasattr(fv, "cells") and not hasattr(fv, "mark") and not hasattr(fv, "_SEL_OPEN")
    assert "wf-cells" not in fv.row_html(r, token="T")
    assert fv.big_cells(r).count('class="wf-cx') == 9                # 판 끝 「이번 회차가 한 일」은 아홉 칸 그대로


# ── CSS ─────────────────────────────────────────────────────────────────────

CSS = (WD / "web" / "shell.css").read_text(encoding="utf-8")


def test_no_hover_cells_rules_left():
    for name in ("wf-cells", "wf-mark", "wf-zg", "wf-band"):
        assert f".{name}" not in CSS, name


def test_every_state_key_has_a_color_rule():
    for k in flow.WORD:
        if k == "u":
            continue                                   # 아직 = 색 없음(점선·빈 조각)
        assert f".wf-s-{k}" in CSS, k


def test_stripes_stop_under_reduced_motion():
    assert "animation:wf-flow" in CSS
    block = media_block(CSS[CSS.index(".wf-ring{"):], "@media (prefers-reduced-motion: reduce){")
    assert ".wf-cx{animation:none}" in block


def test_symbols_drawn_by_css_not_icon_font():
    for k, glyph in (("w", "!"), ("ok", "✓"), ("f", "✕")):
        assert f'content:"{glyph}"' in css_rule(CSS, f".wf-cx.wf-s-{k}::before")


def test_new_class_names_do_not_collide():
    """wf- 이름은 이 판이 처음 쓴다 — 다른 CSS 본문(셸·화면 모듈)과 JS 에 같은 이름이 없어야 한다.

    예외는 도구줄 셋(`wf-bar`·`wf-seg`·`wf-tools`)이다 — 일정 화면의 보기 나눔(`plan.view_bar`, #2348 판 3)이 셸 CSS 를
    새로 짓지 않고 같은 꼴을 쓴다. 허용은 `plan.py` 의 이 셋과, 보기 바꾸기 줄 공용 함수(`ui.view_bar`, #20007 판 3)의
    `wf-seg`, 폰 위쪽 손잡이 표(`ui.PHONE_TOP`, 이슈 #20111 판 3)가 이 화면 손잡이를 고르는 선택자의 `wf-bar`·`wf-tools`·`wf-hint`, 그리고 서버 조각이 없는 판(이슈 없는 세션·받기 실패)을 같은 꼴로 짓고 갱신으로 빠진 행의 표지(`wf-left`)를 세우는 이 화면의
    스크립트 `flow.js`(이슈 #20145), 거르기 칸이 칠할 자리로 이 화면 행의 꼬리 값(`wf-v` — 「처음 이슈 #N」, 이슈 #20134 판단 46·#20284)을 고르는
    `issuefind.js` 뿐이다(그 밖의 이름·파일은 그대로 겹침 금지).
    키 표(`keytable.py`, 이슈 #20619)는 도구줄의 짜임 단추와 ⋯ 에 `.` 를 안 다는 줄의 선택자에 `wf-bar` 를 쓴다.
    제목 줄 탭(이슈 #20145 판 3 작업 3)의 `wf-tabs` 는 폰 위쪽 표 선택자(`ui.py`)와 수를 고치는 `flow.js` 가, 수 칸 `wf-tn` 과 「오늘 」 낱말
    `wf-tnw`(이슈 #20152 판 1)는 `flow.js` 가 함께 쓴다. 스카이라인(`skyline.js`, 이슈 #20328 판 2)은 셸 하단 탭을 고를 때 이 탭 줄을 빼려고 `wf-tabs` 를 선택자에만 쓴다.
    키(`keys.js`·`keytable.py`, 이슈 #20485 1-1)는 첫 행과 보기 칩, 이 탭 줄을 ↑↓ 로 오가려고 `wf-tabs` 를 선택자에만 쓴다.
    조수 창(`secwin.css`, 이슈 #20243)은 창이 본문을 미는 동안 오른쪽 고정 상세 판 `wf-detail` 을 창 왼쪽으로 옮긴다(선택자만, 규칙은 이 절).
    `mine_view.py`(이슈 #20152 판 1)는 이 화면의 「내가 할 일」 탭 본문을 그리며 구획·행 꼴 이름(표의 열둘)만 빌린다 — 새 이름은 `mb-` 다.
    처음 한 번 안내(폰 손짓 `web/minememo.js` 작업 5, 데스크톱 끌기 `mine_view.py` 작업 6)는 이 화면의 안내 줄 꼴(`wf-hint`)을 그대로 빌린다.
    `nextcard.py`(이슈 #20421)는 이 화면 작업 탭 맨 위 「다음 처리」 카드를 그리는 `flow_view` 의 갈래 모듈이라 `flow_view.py` 와 같이 친다.
    `pulse_view.py`(이슈 #20699)도 같다 — 진행 중 줄의 출력 칸 `wf-tk` 와 머리의 합 `wf-tka` 를 그린다.
    이슈 창(`issuewin.css`·`issuewin.js`, 이슈 #20445 판 1)은 창이 열린 동안(`html.iw-open`) 목록을 좁히려고 이 화면 행의 이름(`wf-row`·`wf-st`·`wf-v`·`wf-cost`·`wf-rp`·`wf-md`)과
    동작 판 `wf-detail` 을 선택자로만 고르고, 받는 중 안내가 행이 든 값 표(`wf-vt`)를 읽는다 — 새 규칙·새 이름은 `iw-` 이고 이 절의 규칙은 건드리지 않는다.
    행 CPU 알약(`issueload.js`, 이슈 #20268)은 이 화면 행(`wf-row`)의 제목 칸(`wf-t`)에 알약(`wf-ld`, 규칙은 이 절)을 넣는 이 화면의 스크립트다.
    출력 칸 고치기(`outpulse.js`, 이슈 #20699)도 이 화면의 스크립트다 — 칸(`wf-tk`)의 값을 고치고, 출력이 멈춘 행은 표지(`wf-mk`)와 꼬리(`wf-st`·`wf-v`)의 까닭을 바꾼다.
    하단 칸으로 보기 바꾸기(`navviews.js`, 이슈 #20564)는 보기 줄이 선 도구줄 `wf-bar` 뒤의 목록을 흐리려고 그 이름을 선택자에만 쓴다.
    탭 줄 맞춤(`tabrow.js`, 이슈 #20619)은 `flow.js` 를 안 싣는 이슈 화면의 것이라 `wf-tabs` 를 선택자에만 쓴다.
    결정 답의 파일(`decpanel.js`, 이슈 #20600)은 붙여넣기·끌어 놓기가 닿은 결정 판을 찾으려고 `wf-panel` 을 선택자에만 쓴다.
    행의 ⋯ 메뉴(`rowacts.js`, 이슈 #20619)는 목록 다섯이 함께 쓰는 스크립트라 이 화면의 행을 선택자로 찾고, 맡기기 전에 펼침 칸(`wf-xp`)을 접는다.
    화면 마킹(`mark.js`, 이슈 #20568)은 「가기」로 연 동작 판이 닫힐 때 초점이 돌아갈 행을 찾으려고 `wf-row` 를 선택자에만 쓴다.
    관제소 앱의 이름표(`appbridge.js`, 이슈 #20594)는 이 탭 줄 오른쪽 남는 자리를 재려고 `wf-tabs` 를 선택자에만 쓴다."""
    mine = set(re.findall(r"\.(wf-[a-z0-9-]+)", CSS))
    assert {"wf-ring", "wf-cx"} <= mine
    shared = {"plan.py": {"wf-bar", "wf-seg", "wf-tools"}, "ui.py": {"wf-seg", "wf-bar", "wf-tools", "wf-hint", "wf-tabs"},
              "flow.js": {"wf-panel", "wf-pb", "wf-dh", "wf-dm", "wf-dt", "wf-ls", "wf-pf", "wf-left", "wf-tabs", "wf-tn", "wf-tnw"},
              "issuefind.js": {"wf-v"},
              "skyline.js": {"wf-tabs"},
              "keys.js": {"wf-tabs"}, "keytable.py": {"wf-tabs", "wf-bar"}, "appbridge.js": {"wf-tabs"},
              "tabrow.js": {"wf-tabs"},
              "minememo.js": {"wf-hint"},
              "navviews.js": {"wf-bar"},
              "decpanel.js": {"wf-panel"},
              "mark.js": {"wf-row"},
              "rowacts.js": {"wf-row", "wf-xp"},
              "secwin.css": {"wf-detail"},
              "issuewin.css": {"wf-detail", "wf-row", "wf-st", "wf-v", "wf-cost", "wf-rp", "wf-md", "wf-vt"},
              "issuewin.js": {"wf-vt"},
              "issueload.js": {"wf-row", "wf-t", "wf-ld"},
              "outpulse.js": {"wf-row", "wf-mk", "wf-st", "wf-v", "wf-tk"},
              # 「내가 할 일」 탭 본문(이슈 #20152 판 1) — 다른 탭과 같은 구획·행 꼴·키 층·시트 엔진을 받으려고 빌리는 이름만
              "mine_view.py": {"wf-b", "wf-bl", "wf-g", "wf-row", "wf-go", "wf-ic", "wf-mk", "wf-t", "wf-pin-h", "wf-empty", "wf-ends",
                               "wf-more", "wf-hint"}}
    others = []
    for f in sorted(WD.glob("*.py")) + sorted((WD / "web").glob("*.js")) + sorted((WD / "web").glob("*.css")):
        if f.name in ("flow_view.py", "shell.css", "nextcard.py", "pulse_view.py"):
            continue
        # 낱말을 한 번만 뽑아 집합으로 견준다 — 이름(155개)마다 파일(523개)을 다시 훑으면 CPU 80초가 넘어 게이트 시한을 먹는다(이슈 #20605)
        words = set(re.findall(r"(?<![\w-])wf-[\w-]*", f.read_text(encoding="utf-8")))
        others += [(f.name, n) for n in sorted((mine & words) - shared.get(f.name, set()))]
    assert not others
    # 셸 CSS 안에서도 wf- 규칙은 이 절 하나에만 산다
    first = CSS.index(".wf-ring{")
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


def test_tail_draws_reason_and_notes_not_the_chain_code_stage():
    """꼬리는 흐름이 낸 까닭과 덧말만 그린다(이슈 #20145 r2 7절) — 사슬의 끝남 뒤 단계(`code`, #2415)는 꼬리에 안 쓴다. 단계 낱말은 단계
    열이, 그 이슈 자신의 코드 근거는 `issuestage.finish` 가 까닭 앞에 붙인다."""
    closed = _merged_done()
    assert closed["layer"] == "closed" and closed["why"] == "닫힘 3시간 전" and closed["lead"] == "done"
    assert fv.tail(closed) == '<span class="nw-k st-mute">닫힘 3시간 전</span>'
    assert fv.tail(dict(closed, code=_code("wait", "배포 전", "관제소 배포 21:00 예정"))) == fv.tail(closed)
    noted = dict(closed, lead="quiet", why="조용함 28분", note=["안 닫힘"])
    assert fv.tail(noted) == '<span class="nw-k st-mute">조용함 28분</span> · 안 닫힘'
    esc = dict(closed, why="<b>")
    assert "<b>" not in fv.tail(esc) and ui.esc("<b>") in fv.tail(esc)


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
    assert lp == " data-lp data-rp-full"
    info = sheet[sheet.index('<div class="rp-info" hidden>'):]
    assert '<p class="cd-sub">코드: 배포 실패 · 이슈: 12:00 닫힘(완료)</p>' in info and 'class="cd-pipe"' in info
    names = _sheet_lines(sheet)
    assert names[:2] == ["배포 기록 — 마지막 줄", "머지 큐 관제소 줄 — 손 배포 명령과 다시 배포"]
    # 결정 판이 있는 행은 결정 판이 이긴다 — 코드 판 없음
    monkeypatch.setattr(decision_panel, "go", lambda iid, rows: "<b>GO</b>")
    monkeypatch.setattr(fv, "_dec_html", lambda token, row, d: "<p>판</p>")
    _lp, sheet2 = fv._sheet(dict(r, board={"issue": {"id": 1}, "rows": []}), token="T", now=NOW)
    assert "cd-sub" not in sheet2 and "<p>판</p>" in sheet2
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
    got, _n, _s, _e, _w = fv._build(NOW)
    assert seen == ["a", "b"] and "code" not in got[2]

    def boom(conn, rs, now):
        rs[0]["code"] = _code("ok")
        raise RuntimeError("git")
    for r in rows:
        r.pop("code", None)
    monkeypatch.setattr(codestage_facts, "for_rows", boom)
    got, _n, _s, _e, _w = fv._build(NOW)                # 단계 셈이 터져도 목록은 지금 꼴로 선다
    assert all("code" not in r for r in got)


def test_bucket_counts_counts_folded_done_rows_only_while_filtering():
    """거르는 동안은 접이를 펴고 맞는 행을 보이므로(판단 35) 알약이 그 행도 센다 — 화면 거르기 셈과 같게(판단 29). 작업 탭의 최근 끝남에는 접이가
    없어 오래된 행(안 본 리포트·고정)도 센다."""
    rows = [_tpl(1, "done", old=True), _tpl(2, "done", old=False), _tpl(3, "run")]
    assert fv.bucket_counts(rows)["done"] == 1
    assert fv.bucket_counts(rows, filtering=True)["done"] == 2
    assert fv.bucket_counts([_tpl(1, "done", old=True, unseen=[1]), _tpl(2, "done", old=True, pin=True)])["done"] == 2


# ── 행이 가는 곳(이슈 #20145 판단 3·4·38) ───────────────────────────────────

def _aim(state="doing", **kw):
    """`row_href` 가 읽는 칸만 손으로 지은 행."""
    return {"free": False, "key": "issue-7", "iid": 7, "state": state, "session": None, "sess_n": 0, "ask_iid": None,
            "talk_href": "/issues/7/talk", "action": {"kind": "open"}, "pending": False, **kw}


def test_open_issue_with_past_session_goes_to_talk():
    assert fv.row_href(_aim(sess_n=2)) == "/issues/7/talk"
    assert fv.row_href(_aim(sess_n=2, talk_href="/issues/7/talk#s-abcd1234")) == "/issues/7/talk#s-abcd1234"


def test_done_issue_without_live_session_goes_to_info():
    assert fv.row_href(_aim("done", sess_n=2)) == "/issues/7"
    assert fv.row_href(_aim("done", sess_n=2, session={"live": False})) == "/issues/7"


def test_done_issue_with_live_session_goes_to_talk():
    assert fv.row_href(_aim("done", sess_n=1, session={"live": True})) == "/issues/7/talk"


def test_never_launched_goes_to_info():
    assert fv.row_href(_aim("open")) == "/issues/7"


def test_open_decision_goes_to_card_of_the_holder():
    assert fv.row_href(_aim(ask_iid=9)) == "/issues/9/talk#dec"


def test_running_row_with_open_decision_goes_to_card():
    row = _aim(ask_iid=7, sess_n=1, session={"live": True}, action={"kind": "terminal", "dec_iid": None})
    assert fv.row_href(row) == "/issues/7/talk#dec"


def test_permission_row_goes_to_talk_before_the_decision():
    row = _aim(ask_iid=9, sess_n=1, session={"live": True}, action={"kind": "perm", "dec_iid": 9})
    assert fv.row_href(row) == "/issues/7/talk"


def test_deferred_decision_only_follows_session_rule():
    row = _aim("open", decisions=1, deferred=True, action={"kind": "answer", "dec_iid": 7})
    assert fv.row_href(row) == "/issues/7"
    assert fv.row_href(dict(row, sess_n=1)) == "/issues/7/talk"


def test_free_session_goes_to_session_list():
    (r,) = flow.rows([], [_sess("work", "working", iid=None)], [], {}, today="2026-10-14", now=NOW)
    assert r["ask_iid"] is None and fv.row_href(r) == "/sessions?s=aaaaaaaa"


def test_href_same_while_sessions_pending():
    """콘솔이 막 떠서 세션 목록이 없을 때도 모은 뒤와 같은 곳이다 — 세션 수는 DB 가 안다."""
    assert fv.row_href(_aim(sess_n=2, pending=True)) == fv.row_href(_aim(sess_n=2)) == "/issues/7/talk"


def test_ask_iid_is_the_latest_member_with_a_decision_not_deferred():
    chain = [{"id": n, "state": "doing", "done_at": None} for n in (1, 2, 3)]
    issue = {"id": 1, "title": "t", "state": "doing", "_rep_state": "doing", "done_at": None, "_members": chain}

    def ask(dcounts, pending, *sess):
        (r,) = flow.rows([issue], list(sess), [], dcounts, pending=pending, today="2026-10-14", now=NOW)
        return r["ask_iid"], r["action"]["dec_iid"]
    assert ask({1: 1, 2: 1, 3: 1}, {1: 1, 2: 1}) == (2, 3)             # 3 은 밀어 둔 것뿐이다
    assert ask({2: 1}, {}) == (None, 2)
    assert ask({2: 1}, {2: 1}, _sess("work", "working")) == (2, None)  # 도는 세션 행은 「답하기」가 없어도 안다
    assert ask({2: 1}, None) == (2, 2)                                 # 밀어 둔 것을 모르는 호출은 열린 것 전부


# ── 단계 열과 앞자리 표지(이슈 #20145 r2 4·6·12절) ─────────────────────────────

import issuestage  # noqa: E402
import pan_ledger  # noqa: E402
import pytest  # noqa: E402
import scope  # noqa: E402


def _stage(**f):
    f.setdefault("sess_n", 1)
    return issuestage.judge(f)


def _cls(h):
    return re.findall(r'<i(?: class="([a-z]+)")?(?: style="--a:([0-9.]+)%")?></i>', h)


@pytest.mark.parametrize("f,want", [
    ({"live": True}, [("c", ""), ("", ""), ("", ""), ("", "")]),
    ({"folder": "code"}, [("d", ""), ("c", ""), ("", ""), ("", "")]),
    ({"pans": [pan_ledger.Pan(1, 2, "a", state="끝남"), pan_ledger.Pan(2, 2, "b")], "folder": "code"},
     [("d", ""), ("c", "50.0"), ("", ""), ("", "")]),
    ({"reqs": [{"id": 1, "state": "waiting"}]}, [("d", ""), ("d", ""), ("c", ""), ("", "")]),
    ({"closed": True, "reqs": [{"id": 1, "state": "merged"}],
      "code": {"k": "wait", "none": False, "worst": {"k": "wait", "rid": 1}}}, [("d", ""), ("d", ""), ("d", ""), ("c", "")]),
    ({"closed": True, "reqs": [{"id": 1, "state": "merged"}],
      "code": {"k": "ok", "none": False, "worst": {"k": "ok", "rid": 1}}}, [("d", "")] * 4),
])
def test_stage_bar_fills_what_is_done_and_rings_the_current_cell(f, want):
    assert _cls(fv.stage_bar(_stage(**f))) == want


def test_stage_column_word_tip_and_empty_slots():
    s = _stage(pans=[pan_ledger.Pan(1, 3, "a", state="끝남"), pan_ledger.Pan(2, 3, "b"), pan_ledger.Pan(3, 3, "c")],
               reqs=[{"id": 1, "state": "merged", "pan": 1}])
    h = fv.stage_col({"stage": s})
    assert h.startswith(f'<span class="wf-sg" title="{s["tip"]}"><span class="wf-sb" aria-hidden="true">')
    assert h.endswith('<b class="wf-sw">구현 1/3<span class="pan">판</span></b></span>')    # 「판」은 폰 꼴이 숨기는 `span.pan`(이슈 #20361)
    none = fv.stage_col({"stage": _stage(sess_n=0)})
    assert '<span class="wf-sb no" aria-hidden="true"></span><b class="wf-sw m">시작 전</b>' in none     # 칸 없는 단계도 낱말 자리가 같다
    assert fv.stage_col({"stage": None}) == fv.stage_col({}) == '<span class="wf-sg"></span>'           # 기술지원 · 이슈 없는 세션
    assert 'class="wf-sw m"' in fv.stage_col({"stage": _stage(closed=True), "closed": True})            # 다 끝난 닫힌 행은 흐리다
    assert 'class="wf-sw m"' not in fv.stage_col({"stage": _stage(folder="code"), "closed": True})      # 지금 칸이 있으면 아니다(S5)


@pytest.mark.parametrize("k,icon,name", [("bad", "warning", "문제"), ("me", "person", "내 차례"),
                                         ("work", "progress_activity", "진행 중"), ("quiet", "progress_activity", "조용함"),
                                         ("wait", "schedule", "기다림"), ("block", "block", "막힘"), ("done", "check", "끝남")])
def test_lead_marks(k, icon, name):
    h = fv.lead_mark({"lead": k})
    fill = " msr--fill" if k == "bad" else ""
    fill += " spin" if k == "work" else ""        # 일하는 중만 돈다 — 조용함은 같은 글리프여도 서 있다(이슈 #20252)
    assert h == f'<span class="msr wf-mk m-{k}{fill}" role="img" aria-label="{name}" title="{name}">{icon}</span>'
    assert icon in (WD / "assets" / "msr-icons.txt").read_text(encoding="utf-8").split()
    assert fv.lead_mark({"lead": ""}) == fv.lead_mark({}) == ""


def _flow_rows(*a, **kw):
    """`flow.rows` 행 — 「내가 할 일」 행에는 판 재료 `mb` 의 기본값(DB 없이 행 값만, `mine_view.item_of`)을 심는다(R4, 이슈 #20152 판 1)."""
    import mine_view
    import test_flow
    rows = test_flow._rows(*a, **kw)
    for r in rows:
        if fv.tab_of(r) == "mine":
            r["mb"] = mine_view.item_of(r, NOW.date())
    return rows


def test_problem_row_is_red_and_section_head_counts_it():
    import test_flow
    rows = _flow_rows([test_flow._issue(1, "doing"), test_flow._issue(2, "doing")],
                      [test_flow._sess(1, "wait", "blocked", wait_min=12), test_flow._sess(2, "wait", "ask", bg="bbbbbbbb11112222")])
    h = fv.render_list(rows, token="T", now=NOW)
    me = h.split('id="wf-g-me"')[1].split("</section>")[0]
    assert '<span class="wf-gbad"><span class="msr msr--fill" aria-hidden="true">warning</span>문제 1</span>' in me[:me.index("</h2>")]
    assert me.count('<div class="wf-row bad"') == 1 and 'aria-label="문제"' in me
    halts = fv.render_list(rows, token="T", now=NOW, halts=[("관제소", "2026-10-14T10:00:00 · 게이트")])
    assert "문제 2</span>" in halts and '<div class="wf-row wf-stop bad"' in halts      # 정지 행도 든다
    calm = fv.render_list(_flow_rows([test_flow._issue(1, "doing")], [test_flow._sess(1, "wait", "ask")]), token="T", now=NOW)
    assert "wf-gbad" not in calm and "wf-row bad" not in calm


def test_field_rows_have_an_empty_stage_column():
    """기술지원 창은 단계 열이 비고(판단 32) 이슈 목록에 안 선다(이슈 #20243 판단 1 — 거를 때 끝 층에만)."""
    import test_flow
    facts = {1: {"tags": ["기술지원"]}, 2: {"tags": [], "folder": "code"}}
    rows = _flow_rows([test_flow._issue(1, "doing", tags="기술지원"), test_flow._issue(2, "doing")],
                      [test_flow._sess(1, "wait", "ask"), test_flow._sess(2, "wait", "ask", bg="bbbbbbbb11112222")],
                      stages=facts, sessions={1: (2, ""), 2: (1, "")})
    field = fv.row_html(next(r for r in rows if r["key"] == "issue-1"), token="T", now=NOW, hide=True)
    assert '<span class="wf-sg"></span><span class="wf-t"' in field and "wf-sb" not in field
    work = fv.render_list(rows, token="T", now=NOW)
    assert 'data-key="issue-1"' not in work and '<b class="wf-sw">구현</b>' in work[work.index('data-key="issue-2"'):]


def test_hint_reads_the_cells_with_a_small_picture():
    h = fv.talk_hint()
    assert '<span class="wf-how"><span class="wf-sb" aria-hidden="true"><i class="d"></i><i class="c" style="--a:50.0%"></i>' in h
    assert fv.HINT_CELLS in h and fv.HINT_CELLS.count(".") == 2 and fv.TALK_HINT in h


def test_panel_ladder_names_the_cells_and_lists_the_pans():
    pans = [pan_ledger.Pan(1, 2, "셀과 <칸>", state="끝남", sha="abc1234"), pan_ledger.Pan(2, 2, "나란히", state="진행")]
    row = {"stage": _stage(pans=pans, reqs=[{"id": 1, "state": "merged", "pan": 1}]), "ledger": pans}
    h = fv.issue_ladder(row)
    assert h.startswith('<h3 class="wf-sub">이 이슈의 단계</h3><div class="wf-lad" role="img"')
    assert '<div class="wf-lad-n"><span>설계</span><span class="on">구현</span><span>머지</span><span>내보내기</span></div>' in h
    assert '<div class="wf-pn"><span>판 1</span><span title="셀과 &lt;칸&gt;">셀과 &lt;칸&gt;</span><span>끝남 abc1234</span></div>' in h
    assert "판 2</span>" in h
    assert fv.issue_ladder({"stage": _stage(sess_n=0)}).endswith('<p class="wf-lad-w">시작 전 — 띄운 세션이 없다</p>')
    assert fv.issue_ladder({}) == ""


def test_stage_css_uses_tokens_and_tail_gives_way_first():
    sb = css_rule(CSS, ".wf-sb")
    assert "width:66px" in sb and "height:10px" in sb
    assert "var(--control-border)" in css_rule(CSS, ".wf-sb i") and "var(--muted)" in css_rule(CSS, ".wf-sb i.d")
    assert "2px solid var(--accent)" in css_rule(CSS, ".wf-sb i.c")
    assert "grid-template-columns:20px 144px minmax(0,1fr) auto" in css_rule(CSS, ".wf-go")       # 데스크톱 단계 열 144px
    assert "grid-column:2;grid-row:2" in css_rule(CSS, ".wf-sg")
    bad = css_rule(CSS, ".wf-row.bad,.wf-row.bad:hover")
    assert "var(--danger-bg)" in bad and "inset 4px 0 0 var(--danger)" in bad
    block = CSS[CSS.index("/* 이슈의 단계(이슈 #20145"):CSS.index("/* 대화 목록 줄의")]
    block = re.sub(r"/\*.*?\*/", "", block, flags=re.S)
    assert not re.search(r"#[0-9a-fA-F]{3,8}\b|rgb\(", block)                    # 새 색 없이 토큰만


# ── 목록의 꼴(이슈 #20145 작업 6 — 1회차 판단 9·10·11·26, r2 판단 19) ───────────────────

def test_list_shape_follows_list_width_not_window():
    """행 꼴은 창 폭이 아니라 목록 폭으로 가른다 — 판은 목록을 덮을 뿐이라 열어도 꼴이 안 바뀐다. 목록 폭 900px 밑 두 줄 48px,
    1200px 밑 비용 칸 접기, 데스크톱 목록 폭 1280px 가운데."""
    assert "container:wflist/inline-size" in css_rule(CSS, ".wf-list")
    two = media_block(CSS, "@container wflist (max-width:899px){")
    assert re.search(r"\.wf-row:not\(\.mb-row\)>\.wf-go\{display:grid;[^}]*min-height:max\(var\(--rowfloor, 24px\), calc\(48px \* var\(--uz, 1\)\)\)", two) and ".wf-cost{display:none}" in two
    assert ".wf-cost{display:none}" in media_block(CSS, "@container wflist (max-width:1199px){")
    assert ".wf-row.d .wf-rep{grid-column:-4/-3" in media_block(CSS, "@container wflist (min-width:900px){")   # 모델 열 72px 가 끝에 붙어 하나씩 밀렸다
    assert "\n@media (min-width:1180px){body:has(>.wf-cols){--colcap:1280px}}" in CSS
    # 창 폭으로 두 줄을 세우던 옛 블록은 없다
    assert "@media (max-width:1179px){\n  .wf-go{display:grid" not in CSS


def test_title_and_tail_take_their_own_lines():
    """데스크톱 꼴은 제목이 1줄(단계 열부터 비용 앞까지), 꼬리가 2줄(본문 열부터 끝까지) — 둘이 한 줄에서 자리를 다투던 「꼬리가 먼저
    112px 까지 준다」(판단 10)는 이슈 #20284 에서 걷혔다."""
    st, t = css_rule(CSS, ".wf-st"), css_rule(CSS, ".wf-t")
    assert "grid-column:-3/-1;grid-row:2" in st and "min-width:0" in st and "flex" not in st
    assert "grid-column:2/-2;grid-row:1" in t and "min-width:0" in t and "flex" not in t
    assert ".wf-row.bad .wf-st{" not in CSS


def test_row_divider_starts_after_the_lead_mark():
    assert "border-top" not in css_rule(CSS, ".wf-row")
    rule = css_rule(CSS, ".wf-row+.wf-row::before")
    assert "left:44px" in rule and "border-top:1px solid var(--border)" in rule
    head = "@media (max-width:1179px) and (pointer:coarse){"
    phone = media_block(CSS[CSS.index(head + "\n  .wf-bl{"):], head)
    assert ".wf-row+.wf-row::before{left:52px}" in phone


def test_section_head_sits_inside_the_frame():
    g = css_rule(CSS, ".wf-g")
    assert "min-height:max(min(var(--rowfloor, 24px), 40px), calc(40px * var(--uz, 1)))" in g and "border-bottom:1px solid var(--border)" in g and "margin:0" in g


def test_pin_handle_shows_only_on_the_hovered_row_on_mouse():
    """고정 손잡이는 마우스 창에서 올린 행(또는 초점·끌기)에만 보이고 폰은 늘 보인다(1회차 판단 26). 이슈 행(`.pin`)의 손잡이는 오른쪽 끝이다 —
    데스크톱 꼴은 오른쪽 44px 틈 위에 떠 있고(32px), 좁은 꼴은 칸 하나로 선다(이슈 #20361 판단 5). 옛 왼쪽 떠 있는 손잡이는 내가 할 일 보드 행만 쓴다."""
    head = "@media (hover:hover) and (pointer:fine){"
    m = media_block(CSS[CSS.index(head + "\n  .wf-row.mb-row[data-pin-iid]"):], head)
    assert re.search(r"\.wf-row\.mb-row\[data-pin-iid\]>\.wf-pin-h\{position:absolute;left:0[^}]*visibility:hidden", m)
    assert ".wf-row.pin>.wf-pin-h{min-width:32px;min-height:0;visibility:hidden}" in m
    assert ".wf-row:hover>.wf-pin-h,.wf-row:focus-within>.wf-pin-h,.wf-row.dragging>.wf-pin-h," in m
    # 보드 행 숨김(0,4,0)은 일반 펼침(0,3,0)보다 세다 — 같은 힘의 펼침 줄이 없으면 마우스 창에서 보드 손잡이가 영영 안 보인다(#2294)
    assert (".wf-row.mb-row[data-pin-iid]:hover>.wf-pin-h,.wf-row.mb-row[data-pin-iid]:focus-within>.wf-pin-h,"
            ".wf-row.mb-row[data-pin-iid].dragging>.wf-pin-h{visibility:visible}") in m
    assert ".wf-row.mb-row[data-pin-iid]>.wf-go{padding-left:12px}" in m
    assert "visibility" not in css_rule(CSS, ".wf-pin-h")


def test_hint_has_a_new_key_and_shows_on_desktop_too():
    """안내 줄은 폰과 데스크톱에 다 서고, 열쇠는 폭마다 하나다(이슈 #20255) — 글이 바뀌면 열쇠를 새로 받아 한 번 더 뜬다. 이슈 #20284 가
    숨은 값·관련 이슈 펼침을 더해 둘 다 새 열쇠다. 앞 안내(`wd:tap-talk-hint2`·`wd:one-list-hint`·`wd:row-press-hint`)와 다르다."""
    old = ("wd:tap-talk-hint2", "wd:one-list-hint", "wd:row-press-hint", "wd:row-values-hint", "wd:row-values-hint2",
           "wd:row-values-hint-desk")   # 끝 셋은 #20361·#20681 이 글을 바꾸기 전 열쇠
    assert fv.HINT_KEY == "wd:row-values-hint3" and fv.HINT_KEY_DESK not in (fv.HINT_KEY, *old) and fv.HINT_KEY not in old
    assert "wd:tap-talk-hint2" not in ui.FLOW_JS
    js = ui.FLOW_JS[ui.FLOW_JS.index("[data-talk-hint]"):]
    assert f"KEY = PHONE.matches ? '{fv.HINT_KEY}' : '{fv.HINT_KEY_DESK}';" in js[:200]
    assert "if (!h) return;" in js[:300]
    h = fv.talk_hint()
    assert (f'<span class="wf-hp">{fv.TALK_HINT} {fv.HINT_PHONE}</span><span class="wf-hd">{fv.HINT_DESK}</span>') in h
    assert "흐린" not in fv.TALK_HINT and "대화" in fv.TALK_HINT and "정보" in fv.TALK_HINT
    # 데스크톱 글은 새 누름을 말한다 — 한 번은 판(값과 동작), 두 번은 대화·정보. 걷은 점 셋은 말하지 않는다
    assert "한 번 누르면" in fv.HINT_DESK and "두 번 누르면" in fv.HINT_DESK and "대화" in fv.HINT_DESK and "점 셋" not in fv.HINT_DESK
    assert "\n@media (max-width:1179px) and (pointer:coarse){.wf-hint .wf-hp{display:inline}.wf-hint .wf-hd{display:none}}" in CSS


# ── 안 본 리포트 표지 · 최근 끝남 끝 줄 · 빈 목록(이슈 #20145 판 2 작업 6 — 1회차 판단 17·18·30·43·44) ─────────

def _report(c, iid, created):
    rid = tracker.add_report(c, iid, "판", 10, "")
    c.execute("UPDATE issue_report SET created=? WHERE id=?", (created, rid))
    c.commit()
    return rid


def _ago(**kw):
    return (NOW - dt.timedelta(**kw)).strftime("%Y-%m-%dT%H:%M:%S")


def _unseen_rows(c):
    """행 둘 — 홀로 선 이슈 a, 사슬 대표 b(구성원 m). 목록에 없는 이슈 x 하나."""
    import test_flow
    a, b, m, x = (tracker.create(c, t, size="S") for t in ("a", "b", "m", "x"))
    rows = _flow_rows([test_flow._issue(a),
                       test_flow._issue(b, members=[{"id": b, "state": "open"}, {"id": m, "state": "open"}])])
    return rows, a, b, m, x


def _st(h):
    return re.search(r'<span class="wf-st[^"]*" data-lp-m title="([^"]*)">(.*?)</span>(?:<span class="wf-cost|<span class="wf-md|</a>)', h)


def test_unseen_marker_leads_tail():
    import next_action
    c = tracker.connect()
    try:
        rows, a, b, m, _x = _unseen_rows(c)
        _report(c, a, _ago(hours=2))
        _report(c, m, _ago(hours=3))                       # 사슬 구성원의 리포트는 대표 행에 선다
        assert fv._attach_unseen(c, rows, NOW) == 0
        ra, rb = (next(r for r in rows if r["iid"] == i) for i in (a, b))
        assert ra["unseen"] == [a] and rb["unseen"] == [m]
        mark = (f'<span class="wf-unseen" data-unseen="{a}"><span class="msr" aria-hidden="true">description</span>'
                '안 본 리포트</span>')
        unseen = f'<span class="wf-v m1" data-v="unseen">{mark}</span>'            # 까닭이 없으면 첫 보이는 값(`m1`)
        unseen_after = f'<span class="wf-v" data-v="unseen">{mark}</span>'
        assert unseen in fv.row_tail(ra) and fv.tail_values(ra)[0] == ("unseen", mark)        # 까닭이 없으면 맨 앞
        said = dict(ra, why="물음 3분", note=["머지 실패"])                                  # 까닭과 덧말이 있는 꼬리
        title, body = _st(fv.row_html(said, token="T", now=NOW)).groups()
        assert body == fv.row_tail(said) and [k for k, _h in fv.tail_values(said)] == ["why", "unseen", "note"]
        assert f'물음 3분</span></span>{unseen_after}<span class="wf-v" data-v="note">머지 실패</span>' in body   # 까닭 뒤, 덧말 앞(이슈 #20284 S1)
        assert title == "물음 3분 · 안 본 리포트 · 머지 실패" == fv.st_title(said)
        assert fv.tail_text(said) == "안 본 리포트 · 물음 3분 · 머지 실패"                     # 표시줄·대화 목록 글은 그대로(판 밖)
        assert f'data-unseen="{m}"' in fv.row_html(rb, token="T", now=NOW)
        # 본 뒤면 없다 — 리포트 뒤에 연 열람(할 일과 같은 판정)
        tracker.seen_set(c, a, next_action.reader(c), _ago(hours=1))
        fv._attach_unseen(c, rows, NOW)
        assert ra["unseen"] == [] and "wf-unseen" not in fv.row_html(ra, token="T", now=NOW)
        assert "안 본 리포트" not in fv.tail_text(ra)
        # 24시간 창 밖은 안 본 것으로 치지 않는다(할 일과 같은 창)
        assert rb["unseen"] == [m]
        c.execute("UPDATE issue_report SET created=? WHERE issue_id=?", (_ago(hours=30), m))
        c.commit()
        fv._attach_unseen(c, rows, NOW)
        assert rb["unseen"] == []
    finally:
        c.close()


def test_unseen_judgment_failure_draws_no_marker(monkeypatch):
    import next_action
    import test_flow

    def boom(*a, **k):
        raise RuntimeError("db")
    monkeypatch.setattr(next_action, "report_hits", boom)
    rows = _flow_rows([test_flow._issue(1)])
    assert fv._attach_unseen(None, rows, NOW) == 0 and rows[0]["unseen"] == []


def test_panel_unseen_reads_only_the_row_members(monkeypatch):
    """판 하나(`render_panel` 의 `only=True`)는 24시간 창 전체가 아니라 그 행의 번호와 구성원만 이슈마다 읽는다 — 판정은 목록과 같다."""
    import next_action
    c = tracker.connect()
    try:
        rows, a, b, m, x = _unseen_rows(c)
        for i in (a, m, x):                                  # a 는 다른 행, x 는 목록 밖
            _report(c, i, _ago(hours=1))
        asked, real = [], next_action.report_hits

        def spy(conn, now, who, **kw):
            asked.append(kw.get("iid"))
            return real(conn, now, who, **kw)
        monkeypatch.setattr(next_action, "report_hits", spy)
        rb = next(r for r in rows if r["iid"] == b)
        assert fv._attach_unseen(c, [rb], NOW, only=True) == 0 and rb["unseen"] == [m]
        assert sorted(asked) == sorted([b, m]) and None not in asked          # x(목록 밖)와 창 전체는 안 읽는다
    finally:
        c.close()


def test_unseen_more_counts_issues_not_in_list():
    c = tracker.connect()
    try:
        rows, a, _b, m, x = _unseen_rows(c)
        y = tracker.create(c, "y", size="S")
        for i in (a, m, x, y):
            _report(c, i, _ago(hours=1))
        _report(c, x, _ago(minutes=30))                    # 리포트가 둘이어도 이슈 하나(판단 43)
        assert fv._attach_unseen(c, rows, NOW) == 2         # x, y — 행 a 와 구성원 m 은 목록에 있다
        h = fv.render_list(rows, token="T", now=NOW, ends={"unseen_more": 2, "today": None})
        sec = h[h.index('id="wf-g-unseen"'):]
        assert '<a class="wf-more wf-more-un" href="/todos" data-wmore' in sec and ">안 본 리포트 2건 더 — 할 일에서</a>" in sec
    finally:
        c.close()


def _done_rows(n=1):
    import test_flow
    return _flow_rows([test_flow._issue(i, "done", done_at=f"2026-10-14T1{i}:00:00") for i in range(1, n + 1)])


def _ends_of(h):
    m = re.search(r'<div class="wf-ends">(.*?)</div></section>', h)
    return m and re.findall(r"<a [^>]*>(?:<span[^>]*>[^<]*</span>)?([^<]*)</a>", m.group(1))


def test_done_section_end_links_today_counts():
    import flow
    import recent
    today = {"close": 23, "merge": 30, "report": 24}
    h = fv.render_list(_done_rows(), tab="done", token="T", now=NOW, ends={"unseen_more": 0, "today": today})
    assert _ends_of(h) == ["오늘 처리 전부 — 닫힘 23 · 머지 30 · 리포트 24"]
    assert re.search(r'<a class="wf-more" href="/issues\?view=made&amp;order=done" data-wmore[^>]*>오늘 처리 전부', h)
    # 끝 줄 차례 — 목록 밖 안 본 리포트가 위
    both = fv.render_list(_done_rows(), tab="done", token="T", now=NOW, ends={"unseen_more": 43, "today": today})
    assert _ends_of(both) == ["안 본 리포트 43건 더 — 할 일에서", "오늘 처리 전부 — 닫힘 23 · 머지 30 · 리포트 24"]
    # 오늘 수는 사건 수 — `recent.today_counts` 를 `_build` 가 한 번 읽는다
    c = tracker.connect()
    try:
        a = tracker.create(c, "a", size="S")
        tracker.add_report(c, a, "판", 10, "")
        tracker.update(c, a, state="done")
        got = fv._today_counts(c, dt.datetime.now())
        assert got == recent.today_counts(recent._rows(c, recent.today_since(), recent.MAX_N))
        assert got["report"] >= 1 and got["close"] >= 1
    finally:
        c.close()
    # 오늘 수를 못 읽었거나 모두 0이면 늦게 닫힌 것이 잘렸을 때만 옛 「더 보기」
    many = _done_rows(flow.DONE_CAP + 2)
    assert _ends_of(fv.render_list(many, tab="done", token="T", ends={"unseen_more": 0, "today": None})) == ["최근 처리에서 더 보기"]
    zero = {"close": 0, "merge": 0, "report": 0}
    assert "wf-ends" not in fv.render_list(_done_rows(), tab="done", token="T", ends={"unseen_more": 0, "today": zero})
    # 거르는 동안은 두 줄 모두 없다
    hq = fv.render_list(_done_rows(), tab="done", token="T", q="이슈", ends={"unseen_more": 3, "today": today})
    assert "wf-ends" not in hq and "오늘 처리 전부" not in hq and "할 일에서" not in hq


def test_done_section_stands_with_only_end_lines():
    """판단 44 — 행이 0이어도 끝 줄이 있으면 구획이 선다. 끝남 탭은 최근 끝남 구획(`wf-g-done`)에 두 줄, 작업 탭은 「안 본 리포트」 구획(`wf-g-unseen`)에
    안 본 리포트 줄만 선다 — 작업 탭에는 `wf-g-done` 이 없다(그 id 는 끝남 탭 몫). 줄이 없으면 구획이 없다."""
    import test_flow
    rows = _flow_rows([test_flow._issue(1)])
    ends = {"unseen_more": 5, "today": {"close": 1, "merge": 0, "report": 2}}
    d = fv.render_list(rows, token="T", now=NOW, ends=ends, tab="done")
    sec = d[d.index('id="wf-g-done"'):d.index("</section>", d.index('id="wf-g-done"'))]
    assert "wf-row" not in sec and '<span class="pill ok">0</span>' in sec
    assert _ends_of(d) == ["안 본 리포트 5건 더 — 할 일에서", "오늘 처리 전부 — 닫힘 1 · 머지 0 · 리포트 2"]
    w = fv.render_list(rows, token="T", now=NOW, ends=ends)
    assert 'id="wf-g-done"' not in w and 'id="wf-g-unseen"' in w and "wf-row" not in w[w.index('id="wf-g-unseen"'):]
    assert _ends_of(w) == ["안 본 리포트 5건 더 — 할 일에서"]
    assert 'id="wf-g-done"' not in fv.render_list(rows, token="T", ends={"unseen_more": 0, "today": {"close": 0}}, tab="done")
    assert 'id="wf-g-unseen"' not in fv.render_list(rows, token="T", ends={"unseen_more": 0, "today": {"close": 0}})
    # 작업 탭 목록이 비어도 안 본 리포트 줄이 있으면 빈 목록 글 대신 그 구획이고, 오늘 처리 줄만 있으면 작업 탭은 빈 글(+ 끝남 탭 안내)이다
    only = fv.render_list([], token="T", ends={"unseen_more": 1, "today": None})
    assert 'id="wf-g-unseen"' in only and 'id="wf-g-done"' not in only and fv.EMPTY not in only
    today_only = fv.render_list([], token="T", ends={"unseen_more": 0, "today": {"close": 1, "merge": 0, "report": 0}})
    assert fv.EMPTY in today_only and "wf-ends" not in today_only and 'id="wf-g-done"' not in today_only
    only_d = fv.render_list([], token="T", ends={"unseen_more": 1, "today": None}, tab="done")
    assert 'id="wf-g-done"' in only_d and fv.EMPTY not in only_d


def test_no_todos_line_without_todos_screen(monkeypatch):
    import hotkeys
    import test_flow
    ends = {"unseen_more": 4, "today": {"close": 1, "merge": 0, "report": 0}}
    assert "할 일에서" in fv.render_list(_done_rows(), tab="done", token="T", ends=ends)
    monkeypatch.setattr(hotkeys, "screens", lambda: [("/issues", "이슈", "이슈"), ("/merge", "머지 큐", "이슈")])
    h = fv.render_list(_done_rows(), tab="done", token="T", ends=ends)
    assert "할 일에서" not in h and 'href="/todos"' not in h and _ends_of(h) == ["오늘 처리 전부 — 닫힘 1 · 머지 0 · 리포트 0"]
    # 할 일 화면도 없고 오늘 처리도 없으면 행 없는 구획은 서지 않는다
    lone = fv.render_list(_flow_rows([test_flow._issue(1)]), token="T", ends={"unseen_more": 4, "today": None})
    assert 'id="wf-g-done"' not in lone and 'id="wf-g-unseen"' not in lone


# ── 셋째 목록 탭 「끝남」(이슈 #20361 판단 31·32, 설계 7.1) ─────────────────────────────

def test_list_tab_splits_done():
    """작업 갈래의 최근 끝남 행은 끝남 탭 — 고정·안 본 리포트·막힘이면 작업 탭. `tab_of` 는 그대로다(`DONE_CAP`·메뉴 수·기술지원이 쓴다)."""
    (done,) = _done_rows()
    assert fv.tab_of(done) == "work" and done["bucket"] == "done" and fv.list_tab(done) == "done"
    for k, v in (("pin", 1), ("unseen", [5]), ("blocked", True)):
        r = dict(done, **{k: v})
        assert (fv.tab_of(r), fv.list_tab(r)) == ("work", "work"), k
    (me,) = _flow_rows([_me(3)])
    assert (fv.tab_of(me), fv.list_tab(me)) == ("mine", "mine")
    (opened,) = _flow_rows([__import__("test_flow")._issue(4, "doing")])
    assert fv.list_tab(opened) == "work"
    (sec_,) = _done_rows()
    assert fv.list_tab(dict(sec_, tags="기술지원", field=True)) == fv.tab_of(dict(sec_, tags="기술지원", field=True))


def test_render_list_done_tab():
    rows = _done_rows(2)
    work, done = fv.render_list(rows, token="T", now=NOW), fv.render_list(rows, token="T", now=NOW, tab="done")
    assert 'id="wf-g-done"' not in work and 'id="wf-g-done"' in done and ' data-tab="done"' in done
    assert _keys(work) == [] and sorted(_keys(done)) == ["issue-1", "issue-2"]
    # 작업 탭에서 거르면 끝난 행은 「끝남 탭에서 n」 층 — 거르기는 탭을 가로지른다
    q = fv.render_list(rows, token="T", now=NOW, q="이슈")
    assert 'data-xtab="done"' in q and "끝남 탭에서 2" in q and sorted(_keys(q)) == ["issue-1", "issue-2"]
    # 끝남 탭에서는 작업 행이 「작업 탭에서 n」 층
    import test_flow
    mixed = _flow_rows([test_flow._issue(1, "done", done_at="2026-10-14T11:00:00"), test_flow._issue(2, "doing")])
    x = fv.render_list(mixed, token="T", now=NOW, tab="done", q="이슈")
    assert 'data-xtab="work"' in x and "작업 탭에서 1" in x


def test_tab_counts_done_and_menu_unchanged():
    import test_flow
    rows = _flow_rows([test_flow._issue(1, "done", done_at="2026-10-14T11:00:00"), test_flow._issue(2, "done", done_at="2026-10-14T12:00:00"),
                       _pin(test_flow._issue(3, "done", done_at="2026-10-14T10:00:00"), 1), test_flow._issue(4, "doing")],
                      [test_flow._sess(4, "wait", "ask", bg="aaaaaaaa11112222")])
    got = fv.tab_counts(rows)
    assert got["done"] == {"n": sum(1 for r in rows if fv.list_tab(r) == "done"), "bad": 0} == {"n": 2, "bad": 0}
    only = fv.tab_counts([r for r in rows if fv.list_tab(r) != "done"])
    assert got["work"] == only["work"] == {"n": 1, "bad": 0}              # 메뉴 수(work 칸)는 끝남 탭이 안 건드린다
    assert fv.done_ids(rows) == [1, 2]
    h = fv.tabs_html(got, "done", mines=fv.mine_ids(rows), dones=fv.done_ids(rows))
    assert ' data-doneids="1 2"' in h and 'aria-selected="true" href="/issues?t=done" data-wtab="done"' in h
    assert "data-doneids" not in fv.tabs_html(got, "work")
    # 목록 뿌리 속성에도 실린다
    assert '"done":[2,0]' in fv.render_list(rows, token="T", now=NOW)


def test_done_tab_empty_line():
    """끝남 탭에 7일 넘은 행만 있으면 「최근 7일 동안 끝난 이슈 없음」과 7일 넘은 접이 둘 다. 행이 0이면 그 한 줄만 — 빈 목록 글은 없다."""
    old = [dict(r, old=True) for r in _done_rows(2)]
    h = fv.render_list(old, token="T", now=NOW, tab="done")
    assert fv.DONE_NONE == "최근 7일 동안 끝난 이슈 없음" and f'<p class="wf-none">{fv.DONE_NONE}</p>' in h and "7일 넘은" in h
    assert h.index(fv.DONE_NONE) < h.index("7일 넘은")
    fresh = fv.render_list(_done_rows(), token="T", now=NOW, tab="done")
    assert fv.DONE_NONE not in fresh
    none = fv.render_list([], token="T", now=NOW, tab="done")
    assert fv.DONE_NONE in none and fv.EMPTY not in none and "wf-empty" not in none and "7일 넘은" not in none
    # 거르는 동안은 한 줄을 안 세운다 — 길잡이가 맡는다
    assert fv.DONE_NONE not in fv.render_list(old, token="T", now=NOW, tab="done", q="이슈")


def test_work_empty_points_to_done():
    """작업 탭이 비었는데 끝남 탭에 행이 있으면 빈 글이 「끝난 것은 「끝남」 탭에」를 붙인다. 둘 다 비면 옛 빈 글 그대로."""
    h = fv.render_list(_done_rows(), token="T", now=NOW)
    assert fv.EMPTY_OPEN in h and "끝난 것은 「끝남」 탭에" in h and fv.EMPTY not in h and "data-wd-new" in h
    assert fv.EMPTY_DONE == "끝난 것은 「끝남」 탭에" and fv.EMPTY_OPEN == "열린 이슈도 도는 세션도 없다"
    both_empty = fv.render_list([], token="T", now=NOW)
    assert fv.EMPTY in both_empty and "끝남」 탭에" not in both_empty


def test_subtitle_counts_the_rows_of_its_tab():
    """작업 탭 부제는 그 탭에 선 행만 센다 — 칸 알약과 같은 수(이슈 #20619). 끝남 탭은 작업 갈래 전부다(이슈 #20361)."""
    rows = _done_rows(2) + _flow_rows([__import__("test_flow")._issue(5, "doing")])
    assert "최근 끝남 2" in fv.subtitle(rows, "done")
    assert fv.subtitle(rows, "work") == fv.subtitle(rows) and "최근 끝남 0" in fv.subtitle(rows)


def test_empty_list_offers_new_issue():
    import newissue
    h = fv.render_list([], token="T")
    assert (f'<div class="wf-empty">{ui.empty(fv.EMPTY)}<p class="wf-empty-how">세션을 띄우기 전에는 정보가, 띄운 뒤에는 대화가 열린다</p>'
            f'{newissue.button(empty=True)}</div>') in h
    assert h.count("data-wd-new") == 1 and 'data-keep-label="next"' in newissue.button(empty=True)     # 빈 목록 자리는 글자를 남긴다(1-8)
    assert "새 이슈</a>" not in newissue.button() and "새 이슈</a>" in newissue.button(empty=True)
    assert "wf-empty" not in fv.render_list([], token="T", q="없는말")             # 거르다 0건이면 길잡이 줄이 맡는다


def test_unseen_and_end_line_css():
    """표지는 꼬리 글줄 안(inline)이라 112px 바닥에서 아이콘과 글이 말줄임 하나로 함께 줄고, 색은 강조 토큰이다(1회차 판단 10·토큰 계획).
    끝 줄은 한 줄씩, 폰은 누를 자리 44px. 빈 목록의 「새 이슈」는 도구줄 단추가 숨는 폭에서도 선다."""
    un = css_rule(CSS, ".wf-unseen")
    assert "color:var(--accent)" in un and "display" not in un and "flex" not in un
    assert "display:grid" in css_rule(CSS, ".wf-ends")
    assert ("@media (max-width:1179px) and (pointer:coarse){.wf-ends>.wf-more{display:inline-flex;align-items:center;"
            "min-height:max(var(--rowfloor, 24px), calc(44px * var(--uz, 1)));") in CSS
    assert "display:inline-flex" in css_rule(CSS, ".wf-empty>.ni-new")
    assert "@media (max-width:1179px) and (pointer:coarse){.wf-empty>.ni-new{min-height:44px}}" in CSS
    for sel in (".wf-unseen", ".wf-ends", ".wf-more-un>.msr", ".wf-empty", ".wf-empty-how"):
        assert not re.search(r"#[0-9a-fA-F]{3,8}\b|rgb\(", css_rule(CSS, sel))
    assert "description" in (WD / "assets" / "msr-icons.txt").read_text(encoding="utf-8").split()


# ── 작업·기술지원 탭의 수(이슈 #20145 판 3, r2 8.2) ────────────────────────────

def _pin(issue, rank):
    return dict(issue, pinned=1, pin_rank=rank)


def test_tab_of_reads_field_tag():
    import test_flow
    rows = _flow_rows([test_flow._issue(1, "doing", tags="기술지원"), test_flow._issue(2, "doing", title="[기술지원] 현장")],
                      [test_flow._sess(None, "wait", "ask", bg="cccccccc11112222")])
    by = {r["key"]: r for r in rows}
    assert fv.tab_of(by["issue-1"]) == "field"
    assert fv.tab_of(by["issue-2"]) == "work"                      # 제목만 「[기술지원]」은 작업이다(판단 23)
    assert by["bg-cccccccc"]["free"] and fv.tab_of(by["bg-cccccccc"]) == "work"


def test_pinned_counts_only_asks_and_problems():
    """고정한 작업 이슈는 묻거나 막혔을 때만 센다 — 띄울 차례와 결정 칸이 세는 결정 답 기다림은 안 센다."""
    import test_flow
    from test_flow_turn import _t, _turn
    idle = _turn("idle", "띄울 차례", "1회차 끝남", ran=1)
    rows = _flow_rows([_pin(test_flow._issue(1, "doing"), 1), _pin(test_flow._issue(2, "doing"), 2), _pin(_t(3, idle), 3),
                       _pin(test_flow._issue(4, "doing"), 4)],
                      [test_flow._sess(1, "wait", "ask", bg="aaaaaaaa11112222"),
                       test_flow._sess(2, "wait", "relaunch", bg="bbbbbbbb11112222"),
                       test_flow._done_round(3)], dcounts={4: 1})
    by = {r["iid"]: r for r in rows}
    assert (by[1]["asks"], by[2]["lead"], by[3]["lead"], by[4]["other"]) == (True, "bad", "me", "dec")
    assert by[3]["why"].startswith("띄울 차례 · 1회차 끝남") and not by[3]["asks"] and by[4]["asks"]
    assert fv.tab_counts(rows) == {"work": {"n": 2, "bad": 1}, "mine": {"n": 0, "bad": 0}, "done": {"n": 0, "bad": 0}, "field": {"n": 0, "bad": 0}}


def test_field_count_ignores_other_and_pin():
    import test_flow
    from test_flow_turn import _t, _turn
    f = lambda i: test_flow._issue(i, "doing", tags="기술지원")      # noqa: E731
    idle = dict(_t(3, _turn("idle", "띄울 차례", "1회차 끝남", ran=1)), tags="기술지원")
    rows = _flow_rows([f(1), _pin(f(2), 1), idle],
                      [test_flow._sess(1, "wait", "ask", bg="aaaaaaaa11112222"),
                       test_flow._sess(2, "wait", "relaunch", bg="bbbbbbbb11112222"),
                       test_flow._done_round(3)])
    assert fv.tab_counts(rows) == {"work": {"n": 0, "bad": 0}, "mine": {"n": 0, "bad": 0}, "done": {"n": 0, "bad": 0}, "field": {"n": 2, "bad": 1}}


def test_deploy_failure_counts_in_work_tab():
    """안 닫힌 이슈의 배포 실패(산 세션 없음)는 「내 차례」에 빨갛게 서고 탭 수에 든다. 닫힌 이슈면 최근 끝남에 남고 안 센다."""
    import test_flow
    w = {"k": "fail", "rid": 1, "label": "관제소", "fix": "deploy", "det": "관제소 복사 전에 멈춤"}
    code = {"k": "fail", "word": "배포 실패", "det": "관제소 복사 전에 멈춤", "items": [w], "worst": w, "none": False}
    facts = {1: {"tags": [], "reqs": [{"id": 1, "state": "merged", "pan": 0, "repo": ""}], "folder": "none", "code": code}}
    (r,) = _flow_rows([test_flow._issue(1, "doing")], stages=facts, sessions={1: (1, "")})
    assert (r["bucket"], r["lead"], r["why"]) == ("me", "bad", "배포 실패 · 관제소 복사 전에 멈춤")
    assert fv.tab_counts([r])["work"] == {"n": 1, "bad": 1}
    (done,) = _flow_rows([test_flow._issue(1, "done", done_at="2026-10-14T14:00:00")], stages=facts, sessions={1: (1, "")})
    assert (done["bucket"], done["lead"]) == ("done", "bad")
    assert fv.tab_counts([done])["work"] == {"n": 0, "bad": 0}


# ── 작업·기술지원 탭으로 가르기(이슈 #20145 판 3, r2 8절·판단 28·34~36) ──────────────

def _keys(h):
    return re.findall(r'data-nav-item data-key="([^"]+)"', h)


def _tab_rows():
    import test_flow
    return _flow_rows([test_flow._issue(1, "doing"), test_flow._issue(2, "doing"),
                       test_flow._issue(3, "doing", tags="기술지원")],
                      [test_flow._sess(1, "wait", "ask", bg="aaaaaaaa11112222"),
                       test_flow._sess(2, "wait", "ask", bg="bbbbbbbb11112222"),
                       test_flow._sess(3, "wait", "ask", bg="cccccccc11112222")])


def test_render_list_work_rows_only():
    """목록은 작업 행만(이슈 #20243 판단 1) — 기술지원 행은 안 서고 머지 큐 정지 행은 선다. 뿌리에는 탭 속성이 없다(작업 13)."""
    rows, halts = _tab_rows(), [("관제소", "2026-10-14T10:00:00 · 게이트")]
    work = fv.render_list(rows, token="T", now=NOW, halts=halts)
    assert _keys(work) == ["issue-1", "issue-2", "halt-관제소"] and "머지 큐 몫" in work
    assert fv.render_list(rows, token="T", now=NOW) == fv.render_list(rows, token="T", now=NOW, tab="work")
    # 뿌리에 지금 탭과 두 탭의 수(`tab_counts` — 거르기 전 전체 행, 이슈 #20152 판 1) — 제목 줄 탭과 탭 맞춤이 읽는다
    tabs = ' data-tabcount=\'{"work":[2,0],"mine":[0,0],"done":[0,0]}\'>'
    mine = fv.render_list(rows, token="T", now=NOW, halts=halts, tab="mine")
    assert _keys(mine) == [] and "머지 큐 몫" not in mine and "wf-stop" not in mine
    assert f' data-tab="mine"{tabs}' in mine and f' data-tab="work"{tabs}' in work
    # 뿌리는 `[data-tabs]` 에 맞지 않는다 — keys.js `viewTab` 이 보이는 첫 `[data-tabs]` 를 보기 칩 줄로 고르기 때문이다
    for h in (mine, work):
        root = h[:h.index(">") + 1]
        assert not re.search(r"\sdata-tabs(?=[\s=>])", root), root
    assert f' data-tab="work"{tabs}' in fv.render_list(rows, token="T", now=NOW, q="없는말")
    # 걷은 기술지원 탭(`t=field`, #20243 판 3)과 모르는 값은 작업 탭이다(console 이 먼저 302 한다)
    assert [fv.tab_param(q) for q in ({}, {"t": ["field"]}, {"t": ["work"]}, {"t": ["x"]}, {"t": [""]}, {"t": ["mine"]}, {"t": ["done"]})] == \
        ["work", "work", "work", "work", "work", "mine", "done"]
    # 쪽 머리 줄은 보이는 탭의 작업 행으로 센다 — 기술지원 행은 안 센다
    assert fv.subtitle(rows).startswith("내 차례 2 · ")


def test_tabs_html():
    """제목 줄 탭(판단 24, r2 8.3 → #20152 판 1) — 작업은 맨 `/issues`, 내가 할 일은 `?t=mine`. 기술지원 탭은 없다(`/field`, #20243
    판 3). 수는 0 이면 안 그리고, 문제가 있으면 수 앞에 채운 경고와 올림 글 「문제 n — 탭을 누르면 빨간 행」. 스크립트가 갱신할 때 쓰는
    올림 글 틀은 nav 의 `data-badtip` 이다."""
    h = fv.tabs_html({"work": {"n": 3, "bad": 1}, "mine": {"n": 0, "bad": 0}, "done": {"n": 0, "bad": 0}, "field": {"n": 2, "bad": 0}}, "work")
    assert h.startswith('<nav class="wf-tabs" role="tablist" aria-label="이슈 탭" data-viewbar="issues"'
                        ' data-badtip="문제 {n} — 탭을 누르면 빨간 행" data-todayword="오늘 ">')
    assert h.endswith("</nav>")
    work, mine, done, made, sky = re.findall(r'<a role="tab".*?</a>', h)
    assert made == (f'<a role="tab" aria-selected="false" href="{ui.addr("/issues?view=made")}" data-view-tab data-keepq>만든 순</a>')
    assert done == f'<a role="tab" aria-selected="false" href="{ui.addr("/issues?t=done")}" data-wtab="done">끝남</a>'
    assert sky == f'<a role="tab" aria-selected="false" href="{ui.addr("/skyline")}" data-sky-tab>스카이라인</a>'
    assert mine == f'<a role="tab" aria-selected="false" href="{ui.addr("/issues?t=mine")}" data-wtab="mine">내가 할 일</a>'
    assert work == (f'<a role="tab" aria-selected="true" href="{ui.addr("/issues")}" data-wtab="work" data-view-tab>'
                    f'작업 <span class="wf-tn" data-tn title="문제 1 — 탭을 누르면 빨간 행">{ui.icon("warning", fill=True)}3</span></a>')
    assert "기술지원" not in h and "data-fieldids" not in h
    z = fv.tabs_html({"work": {"n": 0, "bad": 0}, "mine": {"n": 2, "bad": 0}}, "mine")
    assert 'data-wtab="work" data-view-tab>작업</a>' in z and z.count('class="wf-tn"') == 1 and "warning" not in z
    assert 'aria-selected="true" href="/issues?t=mine" data-wtab="mine"' in z


def _tabs(h):
    """탭 줄 → [(켜짐, 주소, 속성 꼬리, 이름)]."""
    return [(sel, href, attrs, name.split(" <")[0])
            for sel, href, attrs, name in re.findall(r'<a role="tab" aria-selected="(\w+)" href="([^"]*)"([^>]*)>(.*?)</a>', h)]


TAB_NAMES = ["작업", "내가 할 일", "끝남", "만든 순", "스카이라인"]


def test_tabs_html_sky_tab_is_fifth_and_selected_on_the_skyline():
    """끝 탭 「스카이라인」(이슈 #20328 판 2 눈 점검) — 다른 쪽으로 가는 링크라 `data-wtab` 이 없다(탭 맞춤 기억을 안 덮는다). 스카이라인
    쪽에서 그리면(`SKY`) 그 탭만 켜지고 목록 탭은 `t` 를 단 주소다(그 쪽에는 탭 맞춤이 없다). 단계 칸 면 줄에도 같은 차례로 선다."""
    tabs = _tabs(fv.tabs_html({}, fv.SKY))
    assert [name for *_x, name in tabs] == TAB_NAMES
    assert [sel for sel, *_x in tabs] == ["false"] * 4 + ["true"]
    assert [href for _s, href, _a, _n in tabs] == [ui.esc(ui.addr(u)) for u in
                                                  ("/issues?t=work", "/issues?t=mine", "/issues?t=done", "/issues?view=made", "/skyline")]
    assert "data-wtab" not in tabs[4][2] and "data-sky-tab" in tabs[4][2]
    assert [n for n, _p, _on in fv.stage_head("work")[2][:5]] == TAB_NAMES


@pytest.mark.parametrize("tab,lit", [("work", "작업"), ("mine", "내가 할 일"), ("done", "끝남"), ("made", "만든 순"), ("sky", "스카이라인"),
                                     ("list", None), ("chains", "사슬")])
def test_tab_row_is_the_same_everywhere(tab, lit):
    """탭 줄은 어느 이슈 화면에서나 같은 다섯 칸이다(이슈 #20619 §8). 상태별은 아무것도 안 켜고, 사슬 보기를 연 동안만 끝에 「사슬」이
    켜진 채 선다. 「만든 순」·「사슬」은 기억하는 탭이 아니라 `data-wtab` 이 없다. 단계 칸 면 줄도 같다."""
    tabs = _tabs(fv.tabs_html({}, tab))
    assert [name for *_x, name in tabs] == TAB_NAMES + (["사슬"] if tab == "chains" else [])
    assert [name for sel, _h, _a, name in tabs if sel == "true"] == ([lit] if lit else [])
    assert [name for _s, _h, attrs, name in tabs if "data-wtab" in attrs] == ["작업", "내가 할 일", "끝남"]
    assert [name for _s, _h, attrs, name in tabs if "data-view-tab" in attrs] == ["작업", "만든 순"]
    faces = fv.stage_head(tab)[2]
    want = TAB_NAMES + (["사슬"] if tab == "chains" else [])
    assert [n for n, _p, _on in faces[:len(want)]] == want
    assert [n for n, _p, on in faces if on] == ([] if lit is None or tab == "sky" else [lit])


def test_filter_text_travels_between_work_and_made_both_ways():
    """거르기 글 `q` 와 「내 요청」(판단 13) — 작업 화면에서는 만든 순 탭이, 만든 순에서는 작업 탭(`t=work`)과 만든 순 탭이 싣고 `data-keepq` 다.
    내가 할 일·끝남 탭은 글을 싣지 않는다. 단계 칸 면 줄도 같다."""
    at = lambda h, name: next(t for t in _tabs(h) if t[3] == name)
    work = fv.tabs_html({}, "work", q="결제", asked=True)
    assert at(work, "만든 순")[1] == ui.esc("/issues?view=made&asked=1&q=%EA%B2%B0%EC%A0%9C") and "data-keepq" in at(work, "만든 순")[2]
    assert at(work, "작업")[1] == ui.esc("/issues?asked=1") and "data-keepq" not in at(work, "작업")[2]
    made = fv.tabs_html({}, fv.MADE_TAB, q="결제", asked=True)
    assert at(made, "작업")[1] == ui.esc("/issues?t=work&asked=1&q=%EA%B2%B0%EC%A0%9C") and "data-keepq" in at(made, "작업")[2]
    for name in ("내가 할 일", "끝남"):
        assert "q=" not in at(made, name)[1] and "data-keepq" not in at(made, name)[2] and "asked=1" in at(made, name)[1]
    faces = {n: p for n, p, _on in fv.stage_head(fv.MADE_TAB, False, "a b")[2]}
    assert faces["작업"] == "/issues?t=work&q=a%20b" and faces["만든 순"] == "/issues?view=made&q=a%20b" and faces["끝남"] == "/issues?t=done"
    faces = {n: p for n, p, _on in fv.stage_head("work", False, "a b")[2]}
    assert faces["작업"] == "/issues?t=work" and faces["만든 순"] == "/issues?view=made&q=a%20b"


def test_cached_counts_come_from_the_menu_tally_and_are_scoped(monkeypatch):
    """만든 순 탭 줄의 수는 메뉴 숫자 셈이 든 값이다 — 보는 저장소 몫만. 셈이 없거나 터지면 수 없이 선다."""
    assert fv.cached_counts() == {}
    tally = menucount.Tally(5, by={"a": 3, "b": 2}, bad=1, bad_by={"a": 1}, done_by={"a": 4, "b": 2})
    monkeypatch.setattr(fv, "ISSUE_TALLY", lambda: tally)
    assert fv.cached_counts() == {"work": {"n": 5, "bad": 1}, "done": {"n": 6, "bad": 0}}
    monkeypatch.setattr(ui, "shown_scope", lambda: "b")
    assert fv.cached_counts() == {"work": {"n": 2, "bad": 0}, "done": {"n": 2, "bad": 0}}
    h = fv.tabs_html(fv.cached_counts(), fv.MADE_TAB)
    assert "작업 <span" in h and "끝남 <span" in h and 'data-wtab="mine">내가 할 일</a>' in h

    def boom():
        raise RuntimeError("x")
    monkeypatch.setattr(fv, "ISSUE_TALLY", boom)
    assert fv.cached_counts() == {}


def test_tabs_html_carries_mine_ids_for_sel():
    """탭 줄의 `data-mineids` — 「내가 할 일」 행의 이슈 번호(#20145 판 3 작업 5 의 `data-fieldids` 자리, #20152 판 1). 탭 맞춤 스크립트가
    `#sel=issue-N` 이 든 탭을 그 목록이 그려지기 전에 고른다(판단 29). 기술지원·작업 이슈와 이슈 없는 세션은 안 든다. 그 행이 0이어도 빈
    값으로 싣고(빼면 `#sel` 을 못 건넨다), 행을 못 센 쪽(mines 없음)만 속성이 없다."""
    import test_flow
    rows = _flow_rows([_me(12), _me(3), test_flow._issue(4), _me(7, tags="기술지원")])
    h = fv.tabs_html(fv.tab_counts(rows), "work", mines=fv.mine_ids(rows))
    assert h.startswith('<nav class="wf-tabs" role="tablist" aria-label="이슈 탭" data-viewbar="issues"'
                        ' data-badtip="문제 {n} — 탭을 누르면 빨간 행" data-todayword="오늘 " data-mineids="3 12">')
    assert "data-mineids" not in fv.tabs_html({}, "work")
    assert ' data-mineids=""' in fv.tabs_html(fv.tab_counts([]), "mine", mines=fv.mine_ids([]))


def _page_with(monkeypatch, rows, **kw):
    monkeypatch.setattr(fv, "_build", lambda now: (rows, [], "", {}, {}))
    monkeypatch.setattr(fv, "_halts", lambda: [])
    monkeypatch.setattr(fv, "_sink_band", lambda: "")
    return fv.render_page("T", **kw)


def test_tab_fit_script_runs_before_the_list_is_drawn(monkeypatch):
    """탭 맞춤 스크립트(작업 5, r2 8.3·16절 → #20152 판 1 탭 둘) — 본문 첫 조각이라 목록(`[data-pane=list]`)보다 먼저 돈다. 탭 링크
    (`a[data-wtab]`)는 머리 줄에 먼저 서므로 스크립트가 그 주소(`ui.addr` 를 탄 서버 값)를 읽는다. 기억 열쇠는 `wd.itab` + `WD_BASE`
    (menucnt.js 와 같은 꼴). 걷은 기술지원 탭의 옛 기억(`field`)은 따르지 않는다."""
    rows = _tab_rows() + _flow_rows([_me(9)])
    tf = fv.tab_fit()
    assert tf.startswith("<script>") and tf.endswith("</script>") and len(tf) < 2000     # 한 줄 — 작게(셋째 탭 `done` 으로 1700 → 1900, 이슈 #20361 · 폰 껍데기 줄을 더해 1900 → 2000, #20200 판 3)
    assert f"'{fv.TAB_KEY}'+(window.WD_BASE||'')" in tf and fv.TAB_KEY == "wd.itab"
    assert "'field'" not in tf and "fieldids" not in tf
    # 칸 되돌리기(셸의 location.replace)는 새로 연 쪽이 아니다 — 셸에 묻는다(판 3 리뷰, 실측은 tests/live/one-list.mjs 덧붙임 2b)
    assert "D.how(window)==='back')fresh=false" in tf and "D.how=function(w)" in ui.DESK_JS
    for t in ("work", "mine"):
        page = _page_with(monkeypatch, rows, t=t)
        body = page[page.index("<body"):]
        at = body.index(tf)
        assert body.index('data-wtab="mine"') < at < body.index('<div class="wf-bar">') < body.index('data-pane="list"')
        assert body.count(tf) == 1 and ' data-mineids="9"' in body
    # 행을 못 만들어 경고만 서도 탭과 스크립트는 남는다
    def boom(now):
        raise RuntimeError("x")
    monkeypatch.setattr(fv, "_build", boom)
    page = fv.render_page("T")
    assert page.index('data-wtab="mine"') < page.index(tf) < page.index("작업 목록을 만들 수 없다")


def test_tab_fit_reads_stage_how():
    """폰 단계 껍데기의 칸(이슈 #20200 판 3 정한 것 3) — 쉬던 칸 깨우기·다시 불러오기·뒤로로 다시 선 칸은 브라우저에는 새로 연 꼴이라,
    껍데기에 물어(`wdStage.how`) 'open'(새 칸·칸 안 이동)이 아니면 새로 연 쪽으로 치지 않는다 — 깨운 `/issues` 칸이 기억한 탭으로 튀지 않는다.
    데스크톱 셸 줄(`wdDesk.how`)은 그대로 남는다. 실측은 tests/live/stage.mjs 장면 `itab`."""
    tf = fv.tab_fit()
    assert "var G=parent!==window&&parent.wdStage;if(G&&G.how&&G.how(window)!=='open')fresh=false" in tf
    assert "var D=parent!==window&&parent.wdDesk;if(D&&D.how&&D.how(window)==='back')fresh=false" in tf
    assert "window.wdStage.how=S.how" in str(ui.STAGE_JS)


def test_filter_tail_layer():
    """거를 때 조수·기술지원 행은 끝 층 「조수·기술지원에서 n」(`data-xtab="hidden"`)에 선다(이슈 #20243 판단 3). 친 번호와 같은 이슈는
    어느 쪽 행이든 맨 앞 「번호가 같은 이슈」 층이고(판 3 규칙 그대로) 끝 층에 또 서지 않는다."""
    import test_flow
    rows = _flow_rows([test_flow._issue(2319, "doing", title="현장 지원", tags="기술지원"),
                       test_flow._issue(5, "doing", title="점검 (#2319 현장)")],
                      [test_flow._sess(2319, "wait", "ask", bg="aaaaaaaa11112222"),
                       test_flow._sess(5, "wait", "ask", bg="bbbbbbbb11112222")])
    h = fv.render_list(rows, token="T", now=NOW, q="2319")
    assert _keys(h) == ["issue-2319", "issue-5"]
    first = h.index('data-key="issue-2319"')
    assert h.index("data-guides") < h.index(fv.SAME_NAME) < first
    assert first < h.index('id="wf-g-me"') < h.index('data-key="issue-5"')     # 작업 이슈는 그 뒤 제 구획에
    assert "조수·기술지원에서" not in h and "data-xtab" not in h              # 같은 번호 행은 끝 층에 또 서지 않는다
    # 맞은 기술지원 행이 같은 번호가 아니면 끝 층에 선다 — 머리 「조수·기술지원에서 1」
    t = fv.render_list(rows, token="T", now=NOW, q="현장")
    assert fv.HIDDEN_HEAD == "조수·기술지원에서 {n}"
    assert _keys(t) == ["issue-5", "issue-2319"] and t.index("조수·기술지원에서 1") < t.index('data-key="issue-2319"')
    assert 'data-xtab="hidden"' in t


def test_filter_other_tab_tail():
    import test_flow
    rows = _flow_rows([test_flow._issue(1, "doing", title="작업 하나"), test_flow._issue(7, "doing", title="현장 창", tags="기술지원"),
                       test_flow._issue(8, "doing", title="[조수] 현장 조수", tags="조수,repo:edge"),
                       test_flow._issue(9, "doing", title="현장 임시", tags="임시조수")],
                      [test_flow._sess(1, "wait", "ask", bg="aaaaaaaa11112222"),
                       test_flow._sess(7, "wait", "ask", bg="bbbbbbbb11112222"),
                       test_flow._sess(8, "wait", "ask", bg="cccccccc11112222"),
                       test_flow._sess(9, "wait", "ask", bg="dddddddd11112222")])
    h = fv.render_list(rows, token="T", now=NOW, q="현장")
    assert sorted(_keys(h)) == ["issue-7", "issue-8", "issue-9"] and "번호가 같은 이슈" not in h
    assert h.index("조수·기술지원에서 3") < min(h.index(f'data-key="issue-{n}"') for n in (7, 8, 9)) and 'data-xtab="hidden"' in h
    # 지금 목록에 맞는 것이 없어도 끝 층에 있으면 0건 줄이 아니다 — 숨은 0건 자리만 선다
    assert "에 맞는 이슈가 없다" not in h and "data-wd-fzero" in h and 'data-wd-fzero data-subj="이슈가" hidden' in h
    # 행 누름 — 조수는 열쇠를 실어 조수 창으로, 임시 조수는 그 대화, 기술지원은 그 창 대화
    row = lambda n: re.search(rf'<div class="wf-row[^"]*"[^>]*data-key="issue-{n}"[^>]*>.*?<a class="wf-go" href="([^"]*)"', h)  # noqa: E731
    assert 'data-sec-open="8" data-sec-repo="edge"' in row(8).group(0) and row(8).group(1) == "/issues/8/talk"
    assert 'data-sec-open="9"' in row(9).group(0) and "data-sec-repo" not in row(9).group(0)
    assert "data-sec-open" not in row(7).group(0) and row(7).group(1) == "/issues/7/talk"
    assert all("data-direct" in row(i).group(0) for i in (7, 8, 9))   # 숨긴 창 행은 데스크톱 한 번 누름도 링크대로(판 3 리뷰 Minor 1)


def _job_rows():
    """일반 이슈 하나(번호 1, 「수리 점검 작업」), 자동 수리 이슈 하나(번호 2), 배치 세션 하나, 조수 이슈 하나(번호 4) — 넷 다 내 차례다."""
    import test_flow
    batch = dict(test_flow._sess(None, "wait", "ask", bg="eeeeeeee11112222", title="수리 배치 세션", wait_min=3), name="batch-edge-push")
    return _flow_rows([test_flow._issue(1, "doing", title="수리 점검 작업"),
                       test_flow._issue(2, "doing", title="수리 develop CI 실패", tags=f"CI,{tracker.REPAIR_TAG}"),
                       test_flow._issue(4, "doing", title="수리 조수", tags="조수")],
                      [test_flow._sess(1, "wait", "ask", bg="aaaaaaaa11112222"), test_flow._sess(2, "wait", "ask", bg="bbbbbbbb11112222"),
                       test_flow._sess(4, "wait", "ask", bg="dddddddd11112222"), batch])


def test_job_rows_leave_the_list_and_the_counts():
    """배치 세션과 자동 수리 이슈(`job`, 이슈 #20277)는 이슈 목록 차례·탭 수에 안 선다 — 일반 이슈 한 줄만 남는다."""
    rows = _job_rows()
    assert sorted(fv.tab_of(r) for r in rows) == ["job", "job", "sec", "work"]
    h = fv.render_list(rows, token="T", now=NOW)
    assert _keys(h) == ["issue-1"] and "data-xtab" not in h
    assert fv.tab_counts(rows)["work"] == {"n": 1, "bad": 0}
    assert all(fv.list_tab(r) == "job" for r in rows if r.get("job"))


def test_job_rows_stand_in_the_tail_layer_when_filtering():
    """거르면 끝 층에 선다 — 머리는 든 갈래로 짓고, 누름은 보통 행과 같다(조수·기술지원만 그 창 대화로 간다)."""
    rows = _job_rows()
    h = fv.render_list(rows, token="T", now=NOW, q="수리")
    assert "조수·기술지원·배치·수리에서 3" in h and 'data-xtab="hidden"' in h
    assert sorted(_keys(h)) == ["bg-eeeeeeee", "issue-1", "issue-2", "issue-4"]
    row = lambda k: re.search(rf'<div class="wf-row[^"]*"[^>]*data-key="{k}"[^>]*>.*?<a class="wf-go" href="([^"]*)"', h)  # noqa: E731
    assert "data-direct" not in row("issue-2").group(0) and "data-direct" not in row("bg-eeeeeeee").group(0)
    assert row("issue-2").group(1) == fv.row_href(next(r for r in rows if r["iid"] == 2))      # 보통 행 링크 그대로
    assert "data-direct" in row("issue-4").group(0) and row("issue-4").group(1) == "/issues/4/talk"
    # 번호로도 찾는다
    assert "data-key=\"issue-2\"" in fv.render_list(rows, token="T", now=NOW, q="2")


def test_tail_layer_head_names_only_the_lanes_it_holds():
    """든 갈래만 머리에 쓴다 — 조수·기술지원만이면 종전 글 그대로, 배치·수리만이면 「배치·수리에서 n」."""
    rows = _job_rows()
    sec = [r for r in rows if r.get("sec")]
    job = [r for r in rows if r.get("job")]
    work = [r for r in rows if fv.tab_of(r) == "work"]
    only_sec = fv.render_list(work + sec, token="T", now=NOW, q="수리")
    assert "조수·기술지원에서 1" in only_sec and "배치" not in only_sec.split("조수·기술지원에서 1")[0][-40:]
    only_job = fv.render_list(work + job, token="T", now=NOW, q="수리")
    assert "배치·수리에서 2" in only_job and "조수·기술지원에서" not in only_job
    assert fv.hidden_head(sec) == "조수·기술지원에서 1" and fv.hidden_head(job) == "배치·수리에서 2"
    assert fv.hidden_head(sec + job) == "조수·기술지원·배치·수리에서 3"


def test_same_number_row_of_a_job_is_a_normal_row():
    """번호가 같은 이슈 층의 자동 수리 이슈는 보통 행 링크다(`hide` 는 조수·기술지원만)."""
    rows = _job_rows()
    h = fv.render_list(rows, token="T", now=NOW, q="2")
    same = h[h.index(fv.SAME_NAME):]
    assert 'data-key="issue-2"' in same and "data-direct" not in same.split('data-key="issue-2"')[1].split("</div>")[0]


def test_done_cap_per_tab():
    import test_flow
    work = [test_flow._issue(i, "done", done_at=f"2026-10-1{i}T10:00:00") for i in range(1, 7)]
    field = [test_flow._issue(10 + i, "done", tags="기술지원", done_at=f"2026-10-0{i}T10:00:00") for i in range(1, 3)]
    rows = _flow_rows(work + field)
    assert flow.DONE_CAP == 5
    w = fv.render_list(rows, token="T", now=NOW, tab="done")
    assert len(_keys(w)) == 5 and sorted(r["key"] for r in rows if fv.tab_of(r) == "field") == ["issue-11", "issue-12"]
    assert "최근 처리에서 더 보기" in w                                    # 잘린 수도 작업·기술지원 따로
    assert all(not r.get("closed_more") for r in rows if fv.tab_of(r) == "field")


def test_collect_reads_closed_field_windows_apart(monkeypatch):
    """닫힌 작업 이슈가 늦게 닫힌 순 읽기(`tracker.recent_done`)를 다 차지해도 닫힌 기술지원 창은 따로 읽힌다(판단 36)."""
    import sessionlist as sl
    from helpers import new_issue
    monkeypatch.setattr(sl, "_assembled", lambda more, now, wait=True: (([], [], 0), ""))
    conn = tracker.connect()
    try:
        f, w = new_issue(conn, "닫힌 현장 창", tags="기술지원"), new_issue(conn, "닫힌 작업")
        conn.execute("UPDATE issue SET state='done', done_at='2026-01-01T10:00:00' WHERE id IN (?, ?)", (f, w))
        conn.commit()
        monkeypatch.setattr(tracker, "recent_done", lambda conn, limit: [])
        real = tracker.list_issues
        monkeypatch.setattr(tracker, "list_issues", lambda conn, **kw: [r for r in real(conn, **kw) if r["id"] not in (f, w)])
        got = {i["id"] for i in flow.collect(conn, now=NOW, done_facts=True, branches=False)["issues"]}
        assert [r["id"] for r in flow._recent_field_done(conn, 5)][:1] == [f]
    finally:
        conn.close()
    assert f in got and w not in got


# ── 이슈 목록에서 조수·기술지원 행 빼기(이슈 #20243 판 3 작업 12, 판단 1·3·6·7) ──────────────

def _hidden_rows():
    import test_flow
    return _flow_rows([test_flow._issue(1, "doing"), test_flow._issue(6, "doing", title="[기술지원] 현장"),
                       test_flow._issue(3, "doing", title="[조수] 관제소", tags="조수,repo:watchdog"),
                       test_flow._issue(4, "doing", title="임시 조수", tags="임시조수"),
                       test_flow._issue(5, "doing", title="현장 창", tags="기술지원")],
                      [test_flow._sess(n, "wait", "ask", bg=f"{n}aaaaaaa11112222") for n in (1, 6, 3, 4, 5)])


def test_secretary_and_field_rows_hidden():
    """거르지 않을 때 이슈 목록은 작업 행만 — 조수·임시 조수·기술지원(태그) 행은 안 선다. 제목만 「[기술지원]」인 태그 없는 이슈는 남는다
    (판단 7). 행 재료(`flow.rows`)는 그대로 다 든다 — 빼는 곳은 그리는 층이다."""
    rows = _hidden_rows()
    assert [fv.tab_of(r) for r in sorted(rows, key=lambda r: r["iid"])] == ["work", "sec", "sec", "field", "work"]
    assert {r["iid"]: (r["sec"], r["sec_key"]) for r in rows if r["sec"]} == {3: (True, "watchdog"), 4: (True, None)}
    h = fv.render_list(rows, token="T", now=NOW)
    assert sorted(_keys(h)) == ["issue-1", "issue-6"] and "data-xtab" not in h and "조수·기술지원에서" not in h
    assert fv.subtitle(rows).startswith("내 차례 2 · ")


def test_work_count_excludes_secretary():
    """조수 행은 「내 차례」 구획이어도 작업 수(메뉴의 이슈 수 — `tab_counts` 의 work)에 안 든다(판단 6). 기술지원 수는 따로다."""
    rows = _hidden_rows()
    assert {r["iid"]: r["bucket"] for r in rows}[3] == "me"
    assert fv.tab_counts(rows) == {"work": {"n": 2, "bad": 0}, "mine": {"n": 0, "bad": 0}, "done": {"n": 0, "bad": 0}, "field": {"n": 1, "bad": 0}}
    assert not any(r["sec"] for r in fv.counted_rows(rows))


def test_same_number_secretary_row_opens_its_window():
    """친 번호가 조수 이슈면 「번호가 같은 이슈」 층의 그 행도 끝 층과 같은 꼴이다 — 조수 창 표지(`data-sec-repo`)와 대화 링크(판 3 리뷰 M1).
    작업 이슈는 종전 그대로다."""
    import test_flow
    rows = _flow_rows([test_flow._issue(8, "doing", title="[조수] 관제소", tags="조수,repo:edge"),
                       test_flow._issue(7, "doing", title="현장 창", tags="기술지원"), test_flow._issue(5, "doing", title="작업")],
                      [test_flow._sess(n, "wait", "ask", bg=f"{n}aaaaaaa11112222") for n in (8, 7, 5)])
    row = lambda h, n: re.search(rf'<div class="wf-row[^"]*"[^>]*data-key="issue-{n}"[^>]*>.*?<a class="wf-go" href="([^"]*)"', h)  # noqa: E731
    h = fv.render_list(rows, token="T", now=NOW, q="8")
    assert h.index(fv.SAME_NAME) < h.index('data-key="issue-8"')
    assert 'data-sec-open="8" data-sec-repo="edge"' in row(h, 8).group(0) and row(h, 8).group(1) == "/issues/8/talk"
    assert 'data-same=""' in h                       # 이 탭의 행이 아니다 — 글을 고치는 동안 칸 안 수에 안 든다(이슈 #20659)
    h = fv.render_list(rows, token="T", now=NOW, q="7")
    assert row(h, 7).group(1) == "/issues/7/talk" and "data-sec-open" not in row(h, 7).group(0)
    h = fv.render_list(rows, token="T", now=NOW, q="5")
    assert "data-sec-open" not in row(h, 5).group(0)
    assert 'data-same="tab"' in h


# ── 보는 저장소로 거르기(이슈 #20179 판 4 작업 5 — r1 판단 15·16, r2 판단 56·59·65·85·89, r2 5절) ──────────────

@pytest.fixture
def no_scope():
    ui.clear_scope()
    yield
    ui.clear_scope()


def _repo_rows():
    """edge 내 차례 #1, r1 내 차례 #2, edge 고정 #3, 「안 정함」 #4, 이슈 없는 세션 둘 — edge 폴더 하나, 폴더 모름 하나."""
    import test_flow
    free = dict(test_flow._sess(None, "wait", "ask", bg="cccccccc11112222"), cwd="/w/edge")
    lost = dict(test_flow._sess(None, "wait", "ask", bg="eeeeeeee11112222"), cwd="")
    return _flow_rows([test_flow._issue(1, "doing"), test_flow._issue(2, "doing"), _pin(test_flow._issue(3, "doing"), 1),
                       test_flow._issue(4, "doing")],
                      [test_flow._sess(1, "wait", "ask", bg="aaaaaaaa11112222"), test_flow._sess(2, "wait", "ask", bg="bbbbbbbb11112222"),
                       test_flow._sess(4, "wait", "ask", bg="dddddddd11112222"), free, lost],
                      repo_of={1: "edge", 2: "r1", 3: "edge", 4: ""},
                      free_scope=lambda cwd: "edge" if cwd else "-")


def _page_with(monkeypatch, rows, **kw):
    monkeypatch.setattr(fv, "_build", lambda now: (rows, [], "", {}, {}))
    monkeypatch.setattr(fv, "_halts", lambda: [])
    monkeypatch.setattr(fv, "_sink_band", lambda: "")
    return fv.render_page("T", **kw)


def _list_of(page):
    return page[page.index('data-pane="list"'):]


def test_scoped_keeps_rows_of_the_shown_scope(no_scope):
    rows = _repo_rows()
    keys = lambda: [r["key"] for r in fv.scoped(rows)]       # noqa: E731
    every = [r["key"] for r in rows]
    assert keys() == every                                                    # 전체는 거르지 않는다
    ui.set_scope("edge", None)
    assert sorted(keys()) == ["bg-cccccccc", "issue-1", "issue-3"]          # 이슈 없는 줄은 폴더의 저장소에 선다(판단 55)
    ui.set_scope("edge", "r1")                                                # 잠시 보기가 이긴다
    assert keys() == ["issue-2"]
    ui.set_scope("edge", scope.PEEK_ALL)
    assert keys() == every
    ui.set_scope("", None)                                                    # 「안 정함」
    assert keys() == ["issue-4"]


def test_page_and_fragment_draw_only_the_scope(monkeypatch, no_scope):
    """머리 요약(부제)·구획 알약이 거른 행으로 센다. 고정 구획은 걸러진 행의 고정만 싣고 0건이면 서지 않으며, 다른 저장소 고정을
    알리는 줄도 없다(판단 89)."""
    rows = _repo_rows()
    ui.set_scope("r1", None)
    page = _page_with(monkeypatch, rows)
    assert _keys(_list_of(page)) == ["issue-2"]
    assert "data-pinsort data-token" not in page and "고정" not in page.split('<p class="sub">')[1].split("</p>")[0]
    assert "다른 저장소" not in page
    assert '<span class="subseg">내 차례 1 ·</span>' in page
    ui.set_scope("edge", None)
    page = _page_with(monkeypatch, rows)
    assert "data-pinsort data-token" in page
    assert _keys(page.split("data-pinsort data-token", 1)[1])[0] == "issue-3"
    assert '<span class="subseg">고정' not in page and '<span class="subseg">내 차례 2 ·</span>' in page     # 고정도 제 칸에 센다(이슈 #20619)
    frag = fv.render_list_fragment("T", now=NOW)                               # 30초 조각도 같은 거르기
    assert sorted(k for k in _keys(frag) if k != "fold-sf-next") == ["bg-cccccccc", "issue-1", "issue-3"] and 'data-sub="내 차례 2 · ' in frag


def test_halt_rows_follow_the_scope(monkeypatch, no_scope):
    import merge_queue
    monkeypatch.setattr(merge_queue, "halt_lanes", lambda conn: [("edge", "EdgeSquare", "2026-10-14T10:00:00 · 게이트"),
                                                                ("r1", "r1", "2026-10-14T11:00:00 · 게이트")])
    assert [h[0] for h in fv._halts()] == ["EdgeSquare", "r1"]
    ui.set_scope("r1", None)
    assert [h[0] for h in fv._halts()] == ["r1"]
    ui.set_scope("", None)
    assert fv._halts() == []


def test_made_and_wait_counts_are_in_scope(no_scope):
    conn = tracker.connect()
    try:
        tracker.create(conn, "범위 알파", size="S", tags="repo:edge")
        tracker.create(conn, "범위 베타", size="S", tags="repo:r1")
        tracker.create(conn, "범위 감마", size="S", tags="repo:r1")
    finally:
        conn.close()
    every_made, every_wait = fv._made_n("범위"), fv._wait_n()
    assert every_made == 3
    ui.set_scope("r1", None)
    assert fv._made_n("범위") == 2 and fv._wait_n() == every_wait - 1
    ui.set_scope("r1", "edge")
    assert fv._made_n("범위") == 1


def test_name_column_only_for_all(monkeypatch, no_scope):
    """「전체」면 단계 낱말 다음, 제목 앞에 저장소 이름 칸(판단 15·59). 「안 정함」은 경고색 굵게(판단 16 — `.un`), 이슈 없는 줄은
    「<저장소> 폴더」(판단 56), 폴더를 못 읽은 줄은 「폴더 모름」, 머지 큐 정지 행은 그 줄 이름. 범위를 고르면 칸이 없다."""
    rows = _repo_rows()
    h = fv.render_list(rows, token="T", now=NOW, names=True, halts=[("관제소", "2026-10-14T10:00:00 · 게이트")])

    def cell(key):
        part = h[h.index(f'data-key="{key}"'):]
        return re.search(r'</span>(<span class="wf-rp[^"]*">[^<]*</span>)<span class="wf-t"', part.split("</a>")[0]).group(1)
    assert cell("issue-1") == '<span class="wf-rp">EdgeSquare</span>'
    assert cell("issue-2") == '<span class="wf-rp">r1</span>'
    assert cell("issue-4") == '<span class="wf-rp un">안 정함</span>'
    assert cell("bg-cccccccc") == '<span class="wf-rp">EdgeSquare 폴더</span>'
    assert cell("bg-eeeeeeee") == '<span class="wf-rp">폴더 모름</span>'
    assert cell("halt-관제소") == '<span class="wf-rp">관제소</span>'
    assert cell("issue-3") == '<span class="wf-rp">EdgeSquare</span>'           # 고정 행도
    assert "wf-rp" not in fv.render_list(rows, token="T", now=NOW)
    assert "wf-rp" in _page_with(monkeypatch, rows)                            # 쪽은 「전체」에서 켠다
    ui.set_scope("edge", None)
    assert "wf-rp" not in _page_with(monkeypatch, rows)
    ui.set_scope("edge", scope.PEEK_ALL)                                       # 잠시 「전체」도 전체다
    assert "wf-rp" in _page_with(monkeypatch, rows)


def test_name_column_css():
    rp = css_rule(CSS, ".wf-rp")
    assert "grid-column:3;grid-row:2" in rp and "font-size:calc(12px * var(--uz, 1))" in rp and "color:var(--text)" in rp and "text-overflow:ellipsis" in rp
    un = css_rule(CSS, ".wf-rp.un")
    assert "color:var(--warn)" in un and "font-weight:600" in un
    two = media_block(CSS, "@container wflist (max-width:899px){")
    # 좁은 꼴(둘째 줄 꼴, 이슈 #20361)은 둘째 줄 [표지][단계 칸][저장소 이름 96px 까지][꼬리] — 데스크톱의 [단계][저장소][꼬리] 차례 그대로
    assert ".wf-row:not(.mb-row)>.wf-go:has(>.wf-rp){grid-template-columns:14px auto fit-content(96px) minmax(0,1fr)}" in two
    assert ".wf-row:not(.mb-row)>.wf-go>.wf-rp{grid-column:3;grid-row:2;padding-right:0}" in two
    assert ".wf-row:not(.mb-row)>.wf-go:has(>.wf-rp)>.wf-st{grid-column:4}" in two
    assert ".wf-go:has(>.wf-rp){grid-template-columns:20px 144px 112px minmax(0,1fr) auto 72px}" in CSS   # 데스크톱은 단계 열 다음 112px, 끝에 모델 열 72px


def test_unpicked_link_on_the_summary_line(monkeypatch, no_scope):
    """데스크톱 요약 줄 끝 「안 정함 n」(판단 65) — 누르면 보는 저장소를 「안 정함」으로(`POST /scope`). 범위를 고른 동안은 「전체 안 정함 n」
    (판단 85). 「안 정함」을 보는 동안과 0건은 서지 않는다. 폰 머리에서는 걷는다(`data-pc`). 사외 길도 같은 글이다 — 쪽은 접두 밖에서
    사내 길과 바이트가 같아야 하고(`test_base_path`), 사외 길의 `POST /scope` 는 409 라 스크립트가 링크 주소(잠시 보기)로 간다."""
    lab = fv.unpicked_link(None, 19, "T")
    assert lab.startswith(f'<a class="wf-unl" href="{ui.addr("/issues?repo=undecided")}" data-scope-to="undecided"'
                          f' data-scope-url="{ui.addr("/scope")}" data-scope-token="T" data-scope-label="안 정함" data-pc')
    assert lab.endswith(f'>{ui.icon("label")}<span data-unl-t>안 정함 19</span></a>') and fv.UNPICKED_TIP in lab
    assert fv.unpicked_link("edge", 19, "T").endswith(f'>{ui.icon("label")}<span data-unl-t>전체 안 정함 19</span></a>')
    assert fv.unpicked_link("", 19, "T") == fv.unpicked_link(None, None, "T") == ""
    monkeypatch.setattr(fv, "_unpicked_n", lambda: 19)
    page = _page_with(monkeypatch, _repo_rows())
    top = page[page.index('<div class="top"'):page.index('data-pane="list"')]
    assert top.index('<p class="sub">') < top.index('class="wf-unl"') and "안 정함 19</span></a>" in top
    assert "label" in (WD / "assets" / "msr-icons.txt").read_text(encoding="utf-8").split()
    # 누름은 셸의 보는 저장소 스크립트 하나가 받는다(이슈 #20179 판 4 작업 7 — 쪽마다 인라인으로 싣던 것을 모았다, tests/test_scope_js.py)
    assert ui.SCOPE_JS_URL in page and "a[data-scope-to]" in ui.SCOPE_JS and not hasattr(fv, "SCOPE_TO_JS")


def test_page_head_end_follows_the_subtitle():
    p = ui.page("이슈", "<p>본문</p>", subtitle="한 · 둘", head_end='<a id="tail">끝</a>')
    assert '<span class="subseg">둘</span></p><a id="tail">끝</a>' in p
    assert ui.page("이슈", "<p>본문</p>", subtitle="한") == ui.page("이슈", "<p>본문</p>", subtitle="한", head_end="")


def test_scope_empty_states(monkeypatch, no_scope):
    """범위의 열린 이슈가 0건이면 r2 5절 빈 상태 하나 — 저장소는 「<이름>에 열린 이슈 0건」 + 머지 큐로 잇는 길, 「저장소 없음」은 그 칸의 뜻과
    「안 정함 n건 보기」. 끝난 행만 있으면 빈 상태 뒤에 최근 끝남이 선다. 「전체」는 지금 빈 목록 그대로다."""
    import test_flow
    h = fv.render_list([], token="T", now=NOW, scope="edge", unpicked=19)
    assert f'{ui.icon("check_circle")}EdgeSquare에 열린 이슈 0건' in h and "이 저장소의 머지 줄은 머지 큐에서 본다." in h
    assert re.search(rf'<a class="ni-new" href="{ui.addr("/merge")}" data-keep-label="next">(<span[^>]*>[^<]*</span>)?머지 큐 보기</a>', h)
    assert fv.EMPTY not in h and "data-wd-new" not in h
    none = fv.render_list([], token="T", now=NOW, scope="none", unpicked=19)
    assert f'{ui.icon("source")}저장소 없음 — 코드와 무관한 일을 모으는 자리' in none
    assert "고객 문의·업무처럼 저장소가 없는 일을 「저장소 없음」으로 정하면 여기에 모인다. 지금 열린 이슈 0건." in none
    assert 'data-scope-to="undecided"' in none and "안 정함 19건 보기</a>" in none
    assert "안 정함에 열린 이슈 0건" in fv.render_list([], token="T", now=NOW, scope="", unpicked=19)
    done = _flow_rows([test_flow._issue(9, "done", done_at="2026-10-14T10:00:00")])
    d = fv.render_list(done, token="T", now=NOW, scope="edge")
    assert "EdgeSquare에 열린 이슈 0건" in d and 'id="wf-g-done"' not in d      # 끝난 행은 끝남 탭에 선다(이슈 #20361)
    assert 'id="wf-g-done"' in fv.render_list(done, token="T", now=NOW, scope="edge", tab="done")
    assert "열린 이슈 0건" not in fv.render_list(_repo_rows(), token="T", now=NOW, scope="edge")
    # 숨긴 기술지원 창에 그 범위의 열린 이슈가 있으면 「열린 이슈 0건」이라 하지 않는다 — 지금 빈 목록이다(#20179 작업 5 리뷰 Minor 1)
    field = _flow_rows([test_flow._issue(8, "open")])
    for r in field:
        r["field"] = True
    w = fv.render_list(field, token="T", now=NOW, scope="edge")
    assert "열린 이슈 0건" not in w and fv.EMPTY in w
    assert "열린 이슈 0건" not in fv.render_list([], token="T", now=NOW, scope="edge", q="없는말")   # 거르는 동안은 길잡이가 맡는다
    assert fv.EMPTY in fv.render_list([], token="T", now=NOW)
    # 최근 끝남 끝 줄(안 본 리포트 더·오늘 처리 전부)은 저장소를 가리지 않는 수라 범위를 고르면 서지 않는다 — 빈 범위에 「최근 끝남 0」 구획이 안 선다
    ends = {"unseen_more": 3, "today": {"close": 1, "merge": 0, "report": 0}}
    monkeypatch.setattr(fv, "_todos_on", lambda: True)
    assert "오늘 처리 전부" in fv.render_list(done, token="T", now=NOW, ends=ends, tab="done")
    scoped_done = fv.render_list(done, token="T", now=NOW, ends=ends, scope="edge", tab="done")
    assert "오늘 처리 전부" not in scoped_done and "할 일에서" not in scoped_done
    assert 'id="wf-g-done"' not in fv.render_list([], token="T", now=NOW, ends=ends, scope="edge")
    assert 'id="wf-g-unseen"' not in fv.render_list([], token="T", now=NOW, ends=ends, scope="edge")


# 「안 정함 n」 누름 스크립트 시험은 그 스크립트와 함께 tests/test_scope_js.py 로 옮겼다(이슈 #20179 판 4 작업 7)


# ── 꼬리 값 목록과 단계 열(이슈 #20284 S1·S2·S3·S5, 판단 23) ─────────────────────────

def _work(first, *, state="open", closed="", end=None, blocking=(), left=()):
    return {"first": first, "first_state": state, "first_closed": closed, "end": end, "blocking": list(blocking),
            "left": list(left), "size": 2 + len(blocking) + len(left), "start": ""}


def _tv(row):
    return [k for k, _h in fv.tail_values(row)]


def _plain(h):
    return re.sub(r"<[^>]+>", "", h)


def test_tail_values_order():
    row = {"iid": 20190, "lead": "wait", "bucket": "wait", "why": "머지 차례 · 큐 2630", "note": ["조용함 28분"],
           "work": _work(20181, blocking=[20190])}
    vals = fv.tail_values(row)
    assert _tv(row) == ["why", "note", "first"]
    got = dict(vals)
    assert _plain(got["why"]) == "머지 차례 · 큐 2630" and _plain(got["first"]) == "처음 이슈 #20181"
    assert _plain(got["note"]) == "조용함 28분"


def test_tail_wait_first_when_no_why():
    row = {"iid": 20181, "lead": "wait", "bucket": "wait", "why": "", "note": [], "work_wait": True, "closed": True,
           "closed_text": "닫힘 15시간 50분 전",
           "work": _work(20181, state="done", closed="2026-12-10T09:00:00", blocking=[20182, 20190, 20183], left=[20200, 20201])}
    assert _tv(row) == ["wait", "block", "left"]
    assert [_plain(h) for _k, h in fv.tail_values(row)] == ["일 아직", "막는 것 #20182 외 2건", "남겨 둠 2건"]
    h = fv.row_tail(row)
    assert "이슈 닫힘" not in h and "닫힘 15시간" not in h
    assert "이슈 닫힘" not in fv.st_title(row)
    # 막는 것이 빈 닫힌 처음 이슈는 「일 아직」만 선다(빈 「막는 것 」 값 없음)
    lone = dict(row, work=_work(20181, state="done", closed="2026-12-10T09:00:00", left=[20200]))
    assert [_plain(h) for _k, h in fv.tail_values(lone)] == ["일 아직", "남겨 둠 1건"]


def test_tail_closed_text_only_when_fully_done():
    ct = "닫힘 15시간 50분 전"
    going = {"iid": 2478, "lead": "wait", "bucket": "wait", "why": "관제소 배포 21:00 예정 · " + ct, "note": [],
             "closed": True, "closed_text": ct, "stage": _stage(closed=True, reqs=[{"id": 1, "state": "merged"}],
                                                                  code={"k": "wait", "none": False, "worst": {"k": "wait", "rid": 1}})}
    assert going["stage"]["c"] >= 0 and not fv.fully_done(going)
    assert ct not in _plain(fv.row_tail(going)) and _tv(going) == ["why"]
    assert _plain(dict(fv.tail_values(going))["why"]) == "관제소 배포 21:00 예정"
    done = dict(going, stage=_stage(closed=True, reqs=[{"id": 1, "state": "merged"}],
                                    code={"k": "ok", "none": False, "worst": {"k": "ok", "rid": 1}}))
    assert done["stage"]["c"] < 0 and fv.fully_done(done)
    assert _tv(done) == ["why", "closed"] and _plain(fv.row_tail(done)).count(ct) == 1
    assert fv.tail_values(done)[-1] == ("closed", ct)
    bare = dict(done, why=ct, note=[ct])                      # 까닭 자체가 닫힌 때인 닫힌 done 행도 두 번 서지 않는다
    assert _tv(bare) == ["closed"] and _plain(fv.row_tail(bare)).count(ct) == 1
    assert fv.fully_done(dict(done, stage=None)) and not fv.fully_done(dict(done, work_wait=True))
    assert not fv.fully_done(dict(done, closed=False))


def test_row_tail_value_spans():
    row = {"iid": 20190, "lead": "wait", "bucket": "wait", "why": "머지 차례 · 큐 2630", "note": ["조용함 28분", "안 닫힘"],
           "work": _work(20181, blocking=[20190], left=[20190]), "unseen": [20190]}
    h = fv.row_tail(row)
    n = len(fv.tail_values(row))
    assert n == 6 and h.count('<span class="wf-v') == n and "</span> · <span" not in h     # 값 사이 가운뎃점은 CSS(이슈 #20361 판단 8)
    assert _tv(row) == ["why", "unseen", "note", "note", "first", "left"]
    assert h.startswith(f'<span class="wf-mk2">{fv.lead_mark(row)}</span><span class="wf-v m1" data-v="why">')
    assert not fv.row_tail(dict(row, lead="")).startswith('<span class="wf-mk2">')        # 빈 표지면 둘째 자리도 없다
    assert fv.row_tail({"iid": 1, "lead": "", "bucket": "wait", "why": "", "note": []}) == ""


# ── 이슈 #20361 Task 6 — 행 html: A3 폰 표식·막힘 꼬리·모델 열·고정 행 옆 칸 차례 ──

def _vcls(h):
    """꼬리 값 span 의 [(class, data-v)…] — 차례 그대로."""
    return re.findall(r'<span class="(wf-v[^"]*)" data-v="([a-z]+)">', h)


def _cls_of(h):
    """data-v 열쇠 → class(같은 열쇠가 여럿이면 뒤 것)."""
    return {k: c for c, k in _vcls(h)}


def test_row_tail_no_dot_text():
    row = {"iid": 20190, "lead": "wait", "bucket": "wait", "why": "머지 차례 · 큐 2630", "note": ["조용함 28분", "안 닫힘"],
           "work": _work(20181, blocking=[20190], left=[20190]), "unseen": [20190]}
    h = fv.row_tail(row)
    assert "</span> · <span" not in h and "</span><span" in h                      # 가운뎃점은 CSS ::before
    cl = _vcls(h)
    assert len(cl) == len(fv.tail_values(row)) == 6
    assert [c for c, _k in cl if " m1" in c] == ["wf-v m1"] and " m1" in cl[0][0]    # 첫 보이는 값(까닭)에만
    # 정리 칸 글(repo)은 보이는 값이라 맨 앞에 서면 첫 보이는 값이다(꼬리 「세션이 연」 조각은 제목 앞 아이콘으로 옮겨 걷었다 — 이슈 #20413)
    h2 = fv.row_tail(dict(row, repo_note='<span class="wf-rn">제목은 X</span>'))
    assert _vcls(h2)[:2] == [("wf-v m1", "repo"), ("wf-v", "why")]
    assert 'data-v="auto"' not in fv.row_tail(dict(row, auto=True, from_id=9))
    assert fv.st_title(row).count(" · ") >= 5                                      # 올림 글은 그대로 「 · 」


def test_phone_drop_marks():
    ct = "닫힘 1일 3시간 전"
    shut = {"stage": _stage(closed=True, reqs=[{"id": 1, "state": "merged"}], code={"k": "ok", "none": False, "worst": {"k": "ok", "rid": 1}}),
            "closed": True, "closed_text": ct, "lead": "work", "bucket": "run"}
    member = dict(shut, iid=20190, why="일하는 중", note=["뜨면 먼저 #7", "안 닫힘", "머지 실패"], work=_work(20181))
    assert fv.fully_done(member)
    h = fv.row_tail(member)
    notes = re.findall(r'<span class="(wf-v[^"]*)" data-v="note">([^<]*)</span>', h)
    assert notes == [("wf-v xm", "뜨면 먼저 #7"), ("wf-v xm", "안 닫힘"), ("wf-v m1", "머지 실패")]
    got = _cls_of(h)
    assert got["why"] == "wf-v xm" and got["first"] == "wf-v xm"                  # 「일하는 중」은 표지가 말한다 · 처음 이슈
    assert ('<span class="wf-v m1" data-v="closed">' not in h and
            '<span class="wf-v" data-v="closed"><span class="vf">닫힘 1일 3시간 전</span><span class="vm">1일 전</span></span>' in h)
    assert got["note"] == "wf-v m1"                                                # 첫 보이는 값은 xm 이 아닌 첫 값(머지 실패 덧말)
    # 까닭이 일하는 중이 아니면 폰에서도 보인다 · 시간 하나뿐인 나이도 줄인다
    assert " xm" not in _cls_of(fv.row_tail(dict(member, why="물음 3분")))["why"]
    assert '<span class="vm">5분 전</span>' in fv.row_tail(dict(member, closed_text="닫힘 5분 전"))
    # 일 끝남은 처음 이슈 행의 값이다
    head = dict(member, iid=20181, work=_work(20181, state="done", closed="2026-12-10T09:00:00", end="2026-12-10T10:00:00"))
    assert _cls_of(fv.row_tail(head))["end"] == "wf-v xm"


def _blk(cause, **kw):
    """막힌 행 하나 — 「일 아직」 행(`work_wait`)에 `cause` 를 단다. 나머지는 `flow.rows` 가 짓는다."""
    import test_flow
    rows = test_flow._rows([test_flow._closed(1, title="막힌 일"), test_flow._issue(2)], works={1: test_flow._brief(1, [2, 3])})
    r = next(x for x in rows if x["iid"] == 1)
    assert r["blocked"] and r["work_wait"] and r["done_at"]
    return dict(r, cause=cause, **kw)


def test_block_row_tail_and_stage():
    row = _blk({"id": 2481, "word": "진행 중", "rank": 5, "n": 2, "title": "막는 <일>"})
    h = fv.row_tail(row)
    assert [k for _c, k in _vcls(h)] == ["cause", "closed"]                          # 「일 아직」·「막는 것 #N」은 첫 값이 이미 말한다(이슈 #20619)
    assert ('<span class="wf-v m1" data-v="cause">막는 이슈 <b class="n">#2481</b> <b class="k" data-rank="5">진행 중</b> 외 1'
            ' <span class="bt">막는 &lt;일&gt;</span></span>') in h
    assert _cls_of(h)["closed"] == "wf-v"
    assert re.search(r'<span class="wf-v" data-v="closed">닫힘 10-14</span>$', h)   # done_at 앞 10자의 월·일
    assert "<a " not in h and "href" not in h                                       # 번호는 글이다(행 본문이 링크 하나)
    sg = fv.stage_col(row)
    assert sg == '<span class="wf-sg"><span class="wf-sb no" aria-hidden="true"></span><b class="wf-sw blk">막힘</b></span>'
    # 막는 이슈가 하나면 「외」가 없다
    assert '<b class="n">#7</b> <b class="k" data-rank="0">문제</b></span>' in fv.row_tail(_blk({"id": 7, "word": "문제", "rank": 0, "n": 1}))
    # 형편을 못 정한 행(cause 없음)은 오늘 값이 폰에서도 보인다
    bare = fv.row_tail(_blk(None))
    assert [k for _c, k in _vcls(bare)] == ["wait", "block", "closed"]
    assert _cls_of(bare)["wait"] == "wf-v m1" and _cls_of(bare)["block"] == "wf-v"
    # 인계 막힘 — 받은 이슈 모름(폰은 「인계로 닫힘」을 뺀다)
    hand = _blk({"id": None, "word": "받은 이슈 모름", "rank": 3, "n": 1}, work_wait=False, handoff_block=True, work=None)
    ho = fv.row_tail(hand)
    assert ('<span class="wf-v m1" data-v="cause"><span class="vf"><b class="k">받은 이슈 모름</b> · 인계로 닫힘</span>'
            '<span class="vm"><b class="k">받은 이슈 모름</b></span></span>') in ho
    assert 'wf-sw blk">막힘</b>' in fv.stage_col(hand)
    assert fv.st_title(row).startswith("막는 이슈 #2481 진행 중 외 1 막는 <일> · 닫힘 10-14")


def test_stage_word_wraps_pan():
    stg = {"w": "구현 5/7판", "tip": "t", "d": 1, "c": 1, "p": [5, 7]}
    assert '<b class="wf-sw">구현 5/7<span class="pan">판</span></b>' in fv.stage_col({"stage": stg, "closed": False})
    big = dict(stg, w="구현 10/12판")                                                # 분모 두 자리는 지금처럼 판을 뗀다
    assert '<b class="wf-sw">구현 10/12</b>' in fv.stage_col({"stage": big, "closed": False})


def test_model_cells():
    base = {"iid": 1, "lead": "work", "bucket": "run", "why": "", "note": [], "free": False}
    dflt = dict(base, model={"m": "opus", "e": "high", "src": "last"}, model_dflt=True)
    other = dict(base, model={"m": "opus", "e": "max", "src": "preset"}, model_dflt=False)
    noe = dict(base, model={"m": "opus", "e": "", "src": "last"}, model_dflt=False)
    assert fv.model_cell(dflt) == '<span class="wf-md d" title="마지막 회차 Opus high">Opus high</span>'
    assert fv.model_cell(other) == '<span class="wf-md" title="이 이슈에 맞춘 값 — 띄우면 Opus max">Opus max</span>'
    assert fv.model_cell(dict(base, model=None, model_dflt=False)) == '<span class="wf-md"></span>'
    assert "Opus -" not in fv.model_cell(noe) and ">Opus</span>" in fv.model_cell(noe)
    note = dict(base, why="일하는 중", note=["머지 실패"])
    assert 'data-v="model"' not in fv.row_tail(dict(note, model=dflt["model"], model_dflt=True))     # 기본이면 폰 값 없음
    assert 'data-v="model"' not in fv.row_tail(dict(note, model=None, model_dflt=False))
    h = fv.row_tail(dict(note, model=other["model"], model_dflt=False))
    assert h.count('data-v="model"') == 1 and '<span class="wf-v xf" data-v="model"><b>Opus max</b></span>' in h
    # 까닭(xm)이 아닌 첫 보이는 값 바로 뒤에 선다 — 앞 둘 중 까닭은 폰에서 빠지니 덧말이 첫 값이다
    assert [k for _c, k in _vcls(h)] == ["why", "note", "model"] and _cls_of(h)["note"] == "wf-v m1"
    # 보이는 값이 없으면 모델이 맨 앞(첫 보이는 값)이다
    only = fv.row_tail(dict(base, why="일하는 중", model=other["model"], model_dflt=False))
    assert _vcls(only) == [("wf-v xf m1", "model"), ("wf-v xm", "why")]


def test_model_cell_in_row_html():
    import test_flow
    r = _flow_rows([test_flow._issue(1)], models={1: {"last": ("2026-10-14T09:00:00", 1, "opus", "max"), "preset": ("", "")}},
                   model_dflt=("opus", "high"))[0]
    assert r["model"] == {"m": "opus", "e": "max", "src": "last"} and not r["model_dflt"]
    html = fv.row_html(r, token="T", now=NOW)
    assert re.search(r'<span class="wf-md" title="마지막 회차 Opus max">Opus max</span></a>', html)
    assert html.index("wf-st") < html.index('class="wf-md"') < html.index("</a>")
    assert 'data-v="model"' in html
    r0 = _flow_rows([test_flow._issue(1)])[0]
    assert '<span class="wf-md"></span></a>' in fv.row_html(r0, token="T", now=NOW)


def test_pinned_row_side_order():
    import test_flow
    r = _flow_rows([test_flow._issue(1)])[0]
    pinned = fv.row_html(r, token="T", now=NOW, pin=True)
    assert pinned.index('class="wf-xs" aria-hidden="true"') < pinned.index("wf-go") < pinned.index("wf-pin-h")
    assert pinned.index("wf-pin-h") > pinned.index("</a>") and re.match(r'<div class="[^"]*\bpin\b', pinned)
    plain = fv.row_html(r, token="T", now=NOW)
    assert not re.match(r'<div class="[^"]*\bpin\b', plain) and "wf-xs" not in plain and "wf-pin-h" not in plain


def test_value_table_model_line():
    base = {"iid": 1, "lead": "work", "bucket": "run", "why": "", "note": [], "free": False}
    d = fv.value_table(dict(base, model={"m": "opus", "e": "high", "src": "last"}, model_dflt=True))
    assert '<div data-vt="model"><dt>모델</dt><dd>Opus high <span class="wf-vn">(기본)</span></dd></div>' in d
    p = fv.value_table(dict(base, model={"m": "opus", "e": "max", "src": "preset"}, model_dflt=False))
    assert '<div data-vt="model"><dt>모델</dt><dd>Opus max <span class="wf-vn">이 이슈에 맞춘 값</span></dd></div>' in p
    assert '<dd>Opus max</dd>' in fv.value_table(dict(base, model={"m": "opus", "e": "max", "src": "last"}, model_dflt=False))
    assert 'data-vt="model"' not in fv.value_table(dict(base, model=None, model_dflt=False))
    names = [k for k, _n in fv.VT_NAMES]
    assert names.index("closed") < names.index("model") < names.index("repo")


def test_legend_six_marks():
    assert fv.LEGEND == "앞자리: 빨간 경고 문제 · 사람 내 차례 · 도는 고리 진행 중(회색이면 조용함) · 시계 기다림 · 금지 막힘 · 체크 끝남"

def test_stage_col_work_wait_no_cells():
    h = fv.stage_col({"stage": _stage(folder="code"), "work_wait": True, "closed": True})
    assert '<span class="wf-sb no" aria-hidden="true"></span>' in h and "<i" not in h
    assert f'<b class="wf-sw">{fv.WAIT_STAGE}</b>' in h


def test_stage_col_drops_pan_unit_two_digit():
    def pans(n, N):
        return [pan_ledger.Pan(i, N, "p", state="끝남" if i <= n else "") for i in range(1, N + 1)]
    s = _stage(pans=pans(10, 12), reqs=[{"id": 1, "state": "merged", "pan": 10}])
    assert s["w"] == "구현 10/12판"
    h = fv.stage_col({"stage": s})
    assert '<b class="wf-sw">구현 10/12</b>' in h and f'title="{s["tip"]}"' in h
    s2 = _stage(pans=pans(2, 3), reqs=[{"id": 1, "state": "merged", "pan": 2}])
    assert '<b class="wf-sw">구현 2/3<span class="pan">판</span></b>' in fv.stage_col({"stage": s2})


def test_stage_col_dim_only_fully_done():
    going = _stage(closed=True, reqs=[{"id": 1, "state": "merged"}],
                   code={"k": "wait", "none": False, "worst": {"k": "wait", "rid": 1}})
    h = fv.stage_col({"stage": going, "closed": True})
    assert going["c"] >= 0 and '<b class="wf-sw">' in h and 'wf-sw m' not in h          # #2478 꼴 — 코드가 나가는 중이면 흐리지 않는다
    ended = _stage(closed=True, reqs=[{"id": 1, "state": "merged"}],
                   code={"k": "ok", "none": False, "worst": {"k": "ok", "rid": 1}})
    assert 'class="wf-sw m"' in fv.stage_col({"stage": ended, "closed": True})


# ── 탭 「내가 할 일」의 틀(이슈 #20152 판 1 작업 2 → main 합침: 탭 둘, 기술지원은 `/field`) ─────────

def _me(iid, state="open", *, owner="me", assignee="", due=None, **kw):
    """담당 「직접」 이슈(기본) — `owner`·`assignee`·`due` 를 실은 `test_flow._issue`. 그 밖의 칸(`archived_until` 등)은 그대로 얹는다."""
    import test_flow
    base = {k: kw.pop(k) for k in ("title", "tags", "done_at", "members", "rep") if k in kw}
    return dict(test_flow._issue(iid, state, **base), owner=owner, assignee=assignee, due=due, **kw)


def _rc_issue(iid, *, owner="me"):
    """다시 챙길 날이 돌아온 이슈(#20147) — `flow.attach_turns` 처럼 `_rc` 를 싣는다."""
    import recheck
    r = _me(iid, owner=owner, archived_until="2026-10-10", wait_since="2026-10-01", wait_note="회신")
    r["_rc"] = recheck.due(r, "2026-10-14")
    return r


def test_tab_of_mine():
    """「내가 할 일」은 직접 이슈이고 세션이 쉬는 행 — 산 세션이 있으면 작업, 태그 「기술지원」이면 기술지원, 남의 팀 담당이면 작업."""
    import test_flow
    (wait,) = _flow_rows([_me(9)])
    assert (wait["direct"], wait["owner"], wait["assignee"]) == (True, "me", "") and fv.tab_of(wait) == "mine"
    (live,) = _flow_rows([_me(9)], [test_flow._sess(9, "work", "working")])
    assert live["direct"] and fv.tab_of(live) == "work"
    (field,) = _flow_rows([_me(9, tags="기술지원")])
    assert fv.tab_of(field) == "field"
    (other,) = _flow_rows([_me(9, assignee="kim")], login="")
    assert not other["direct"] and fv.tab_of(other) == "work"
    (mine_team,) = _flow_rows([_me(9, assignee="Kim")], login="kim")
    assert mine_team["direct"] and fv.tab_of(mine_team) == "mine"
    (free,) = _flow_rows([], [test_flow._sess(None, "wait", "ask", bg="cccccccc11112222")])
    assert (free["direct"], free["owner"], free["assignee"]) == (False, "", "") and fv.tab_of(free) == "work"
    for r in (wait, live, field, other, mine_team, free):
        assert fv.tab_of(r) == flow.tab_key(r)                      # 분류는 한 곳(R13)


def test_one_row_one_tab():
    """한 행은 한 탭에만 선다(Review Focus 1) — 두 탭 목록의 열쇠가 겹치지 않고, 합은 기술지원 행(어느 탭에도 안 선다 — `/field`)을 뺀
    행 수다."""
    import test_flow
    rows = _flow_rows([_me(1), _me(2), _me(3), test_flow._issue(4, "doing", tags="기술지원")],
                      [test_flow._sess(3, "work", "working", bg="bbbbbbbb11112222")])
    got = {t: set(_keys(fv.render_list(rows, token="T", now=NOW, tab=t))) for t, _n in fv.TABS}
    assert got == {"work": {"issue-3"}, "mine": {"issue-1", "issue-2"}, "done": set()}
    assert sum(len(v) for v in got.values()) == len(rows) - 1 == len(set().union(*got.values()))


def test_tab_counts_mine_today():
    """「내가 할 일」 수는 오늘 할 것(기한 지남·오늘·챙길 날 옴, `mine.today_n`) — 작업 탭 수를 늘리지 않는다. 기준일이 없으면 0(R3)."""
    rows = _flow_rows([_me(1, due="2026-10-13"), _me(2, due="2026-10-14"), _me(3, due="2026-10-21")])
    assert [fv.tab_of(r) for r in rows] == ["mine"] * 3
    got = fv.tab_counts(rows, today=dt.date(2026, 10, 14))
    assert got == {"work": {"n": 0, "bad": 0}, "mine": {"n": 2, "bad": 0}, "done": {"n": 0, "bad": 0},
                   "field": {"n": 0, "bad": 0}}
    assert fv.tab_counts(rows)["mine"] == {"n": 0, "bad": 0}


def test_rc_direct_leaves_menu():
    """챙길 날이 돌아온 직접 이슈는 「내가 할 일」로 옮겨 가 작업 탭(메뉴 수)에서 빠진다. 담당이 비면(`owner=""`, 직접 아님) 작업
    탭 「내 차례」에 서고 1 이다(R15)."""
    (r,) = _flow_rows([_rc_issue(5)])
    assert (r["bucket"], r["rc_only"], r["direct"]) == ("me", True, True) and fv.tab_of(r) == "mine"
    got = fv.tab_counts([r], today=dt.date(2026, 10, 14))
    assert got["work"] == {"n": 0, "bad": 0} and got["mine"] == {"n": 1, "bad": 0}
    (w,) = _flow_rows([_rc_issue(5, owner="")])
    assert (w["bucket"], w["rc_only"], w["direct"]) == ("me", True, False) and fv.tab_of(w) == "work"
    assert fv.tab_counts([w])["work"] == {"n": 1, "bad": 0} and fv.counted_rows([w]) == [w]


def test_tabs_html_two():
    """제목 줄 탭 둘 — 작업 · 내가 할 일 차례(기술지원은 `/field`, #20243 판 3). 「내가 할 일」 수 칸은 「오늘 n」(폰은 CSS 가 「오늘 」을
    숨긴다), 탭 줄에 그 낱말과 「내가 할 일」 행 번호(`data-mineids`)를 싣는다."""
    h = fv.tabs_html({"work": {"n": 1, "bad": 0}, "mine": {"n": 2, "bad": 0}, "field": {"n": 4, "bad": 0}}, "mine", mines=[5])
    tabs = re.findall(r'<a role="tab" aria-selected="(\w+)" href="([^"]*)" data-wtab="(\w+)"[^>]*>(.*?)</a>', h)
    assert [(k, sel) for sel, _h, k, _b in tabs] == [("work", "false"), ("mine", "true"), ("done", "false")]
    assert tabs[1][1] == ui.esc(ui.addr("/issues?t=mine")) and fv.TAB_HREF["mine"] == "/issues?t=mine"
    assert tabs[1][3] == '내가 할 일 <span class="wf-tn" data-tn><span class="wf-tnw">오늘 </span>2</span>'
    assert ' data-todayword="오늘 "' in h and ' data-mineids="5"' in h and "fieldids" not in h and "기술지원" not in h
    assert "data-mineids" not in fv.tabs_html({}, "work")
    z = fv.tabs_html({"mine": {"n": 0, "bad": 0}}, "work")
    assert 'data-wtab="mine">내가 할 일</a>' in z and "wf-tnw" not in z
    assert fv.TABS == (("work", "작업"), ("mine", "내가 할 일"), ("done", "끝남"))
    assert fv.STAGE_TAB_HREF == {"work": "/issues?t=work", "mine": "/issues?t=mine", "done": "/issues?t=done"}
    assert fv.TAB_HREF["done"] == "/issues?t=done"
    assert [fv.tab_param(q) for q in ({"t": ["mine"]}, {"t": "mine"}, {"t": ["field"]}, {"t": ["x"]})] == \
        ["mine", "mine", "work", "work"]
    faces = fv.stage_head("mine")[2]
    assert [n for n, _p, on in faces[:2]] == ["작업", "내가 할 일"] and "기술지원" not in [n for n, _p, _o in faces[:2]]
    assert [on for _n, _p, on in faces[:2]] == [False, True]


def test_mine_ids():
    import test_flow
    rows = _flow_rows([_me(12), _me(3), test_flow._issue(4), _me(7, tags="기술지원")])
    assert fv.mine_ids(rows) == [3, 12]


def test_filter_other_tabs_layers():
    """거를 때 다른 탭에서 맞은 행은 그 탭 층(`data-xtab="<탭>"`), 기술지원 행은 끝 층(`data-xtab="hidden"`, #20243 판 3) — 한 행은 한
    층에만 선다."""
    import test_flow
    rows = _flow_rows([test_flow._issue(1, "doing", title="점검 작업"), _me(2, title="점검 직접"),
                       test_flow._issue(3, "doing", title="점검 현장", tags="기술지원")],
                      [test_flow._sess(1, "wait", "ask", bg="aaaaaaaa11112222")])
    h = fv.render_list(rows, token="T", now=NOW, q="점검", tab="work")
    assert _keys(h) == ["issue-1", "issue-2", "issue-3"]
    assert re.findall(r'data-xtab="(\w+)"', h) == ["mine", "hidden"]
    assert h.index('data-key="issue-1"') < h.index("내가 할 일 탭에서 1") < h.index('data-key="issue-2"') \
        < h.index("조수·기술지원에서 1") < h.index('data-key="issue-3"')
    assert h.count('data-key="issue-2"') == 1 and h.count('data-key="issue-3"') == 1
    assert len(set(re.findall(r'<section [^>]*id="([^"]+)"', h))) == len(re.findall(r'<section [^>]*id="', h))   # id 는 겹치지 않는다
    m = fv.render_list(rows, token="T", now=NOW, q="점검", tab="mine")
    assert _keys(m) == ["issue-2", "issue-1", "issue-3"] and re.findall(r'data-xtab="(\w+)"', m) == ["work", "hidden"]
    assert "작업 탭에서 1" in m and "조수·기술지원에서 1" in m and ' data-tab="mine" ' in m


def test_done_cap_per_kind():
    """최근 끝남 상한(`DONE_CAP`)은 갈래(`flow.tab_key`)마다 — 닫힌 작업 6 · 닫힌 직접 6 · 닫힌 기술지원 2 → 5 · 5 · 2. 탭은 작업·내가 할
    일·끝남 셋이다."""
    import test_flow
    work = [test_flow._issue(i, "done", done_at=f"2026-10-1{i}T10:00:00") for i in range(1, 7)]
    direct = [_me(20 + i, "done", done_at=f"2026-10-1{i}T11:00:00") for i in range(1, 7)]
    field = [test_flow._issue(10 + i, "done", tags="기술지원", done_at=f"2026-10-0{i}T10:00:00") for i in range(1, 3)]
    rows = _flow_rows(work + direct + field)
    by = {t: [r for r in rows if fv.tab_of(r) == t] for t in ("work", "mine", "field")}
    assert {t: len(v) for t, v in by.items()} == {"work": 5, "mine": 5, "field": 2}
    assert {r["closed_more"] for r in by["work"] + by["mine"]} == {1} and {r["closed_more"] for r in by["field"]} == {0}
    assert [r["iid"] for r in by["mine"]] == [26, 25, 24, 23, 22]
    got = {t: len(_keys(fv.render_list(rows, token="T", now=NOW, tab=t))) for t, _n in fv.TABS}
    assert got == {"work": 0, "mine": 5, "done": 5}      # 작업 갈래의 최근 끝남 5건은 끝남 탭에 선다(이슈 #20361)


def test_mine_tab_carries_today_count_on_root():
    """목록 뿌리 `data-tabcount` 의 「내가 할 일」 칸은 오늘 할 것 수 — 그리는 쪽이 `now` 로 기준일을 넘긴다(R3)."""
    rows = _flow_rows([_me(1, due="2026-10-13"), _me(2)])
    h = fv.render_list(rows, token="T", now=NOW, tab="mine")
    assert ' data-tab="mine" data-tabcount=\'{"work":[0,0],"mine":[1,0],"done":[0,0]}\'' in h


def test_tabs_fit_a_phone_line_css():
    """탭 둘이 머리 줄의 다른 칸과 폰 한 줄에 선다 — 폰은 「오늘 」 낱말을 숨기고(`.wf-tnw`), 390px 쪽은 제목 「이슈」 글자를 눈에서만 숨긴다(높이 0, clip — 읽기
    프로그램은 읽는다, 1회차 판단 41). 탭이 없는 쪽의 제목은 그대로다(`.top:has(>.wf-tabs)` 안에서만)."""
    at = CSS.index(".top:has(>.wf-tabs) h1{flex:0 1 auto}")
    phone = media_block(CSS[CSS.rindex("@media", 0, at):], "@media (max-width:767px),(max-width:1179px) and (pointer:coarse){")
    assert ".top:has(>.wf-tabs) h1{flex:0 1 auto}" in phone and ".wf-tnw{display:none}" in phone
    small = media_block(CSS, "@media (max-width:480px){")
    rule = small[small.index(".top:has(>.wf-tabs) h1{"):]
    rule = rule[:rule.index("}")]
    for decl in ("position:absolute", "width:1px", "height:1px", "overflow:hidden", "clip:rect(0 0 0 0)", "white-space:nowrap"):
        assert decl in rule, decl
    assert "display:none" not in rule and "visibility:hidden" not in rule


def test_tabs_line_scrolls_inside_and_fades_instead_of_running_under_the_icon_buttons():
    """좁은 폭에서 탭 줄(`nav.wf-tabs`)은 줄지 않는 칸이라 오른쪽 아이콘 단추(조수·화면 보내기·검색) 밑으로 들어가 「스카이라인」 끝이 가렸다
    (이슈 #20485 5-3, 마우스 390 실측 — 탭 줄 오른쪽 267 · 단추 왼쪽 248). 이제 줄어들고(`min-width:0`) 줄 안에서 옆으로 밀리며, 밀 수 있는 쪽 끝은 흐려진다
    (`data-ov` — 스크립트가 켠다). 폰·터치의 44px 탭은 줄 안에 든다(위아래 -3px 를 줄 여백으로)."""
    rule = css_rule(CSS, "nav.wf-tabs")
    for decl in ("flex:0 1 auto", "min-width:0", "overflow-x:auto", "scrollbar-width:none"):
        assert decl in rule, decl
    assert "flex:none" not in rule
    assert "nav.wf-tabs::-webkit-scrollbar{display:none}" in CSS
    assert all(f"nav.wf-tabs[data-ov={v}]" in CSS for v in ("r", "l", "lr")) and "mask-image" in CSS
    at = CSS.index(".top:has(>.wf-tabs) h1{flex:0 1 auto}")
    phone = media_block(CSS[CSS.rindex("@media", 0, at):], "@media (max-width:767px),(max-width:1179px) and (pointer:coarse){")
    assert "nav.wf-tabs{padding:3px 0;margin:-3px 0 -3px 4px}" in phone and "nav.wf-tabs>a{min-height:44px;margin:0}" in phone
    # 켜진 탭을 보이는 자리로 — 작업 탭(`flow.js`)과 그 밖의 이슈 화면(`tabrow.js`, 만든 순·상태별·사슬·스카이라인)이 같은 식으로 한다
    for js in (ui.FLOW_JS, (WD / "web" / "tabrow.js").read_text(encoding="utf-8")):
        fit = js[js.index("function tabsFit"):][:1200]
        assert "aria-selected=true" in fit.replace('"', "").replace("'", "") and "data-ov" in fit and "scrollLeft" in fit
        # 사람이 줄을 밀 때(`scroll`)는 끝 표시만 고친다 — 켜진 탭으로 되돌리면 켜진 탭이 안 보이는 자리까지 못 민다(실측: 폰 320 에서 첫 탭이 켜진 줄을 쓸어도 0 에 붙었다)
        assert "addEventListener('scroll',function(){tabsMark(n);}" in js
        assert "tabsMoved" in js and "if(s&&!tabsMoved&&" in js


def test_collect_reads_direct_issues_beyond_the_cap(monkeypatch):
    """차례별 재료(`done_facts`)는 목록 상한 밖의 안 닫힌 직접 이슈와 늦게 닫힌 직접 이슈를 따로 읽고, `team.login` 을 `login` 으로 싣는다
    (이슈 #20152 판 1). 담당이 비었으면 더하지 않는다. 목록 밖 이슈는 한 번에 읽는다(행마다 `tracker.get` 이 아니다)."""
    import sessionlist as sl
    from helpers import new_issue
    monkeypatch.setattr(sl, "_assembled", lambda more, now, wait=True: (([], [], 0), ""))
    conn = tracker.connect()
    try:
        a, d, w = new_issue(conn, "직접 대기", owner="me"), new_issue(conn, "닫힌 직접", owner="me"), new_issue(conn, "미정 대기")
        conn.execute("UPDATE issue SET state='done', done_at='2026-01-01T10:00:00' WHERE id=?", (d,))
        tracker.setting_set(conn, "team.login", "kim")
        conn.commit()
        monkeypatch.setattr(tracker, "recent_done", lambda conn, limit: [])
        real = tracker.list_issues
        monkeypatch.setattr(tracker, "list_issues", lambda conn, **kw: [r for r in real(conn, **kw) if r["id"] not in (a, d, w)])
        asked, batch = [], flow._issue_rows
        monkeypatch.setattr(flow, "_issue_rows", lambda conn, ids: asked.append(set(ids)) or batch(conn, ids))
        got = flow.collect(conn, now=NOW, done_facts=True, branches=False)
        assert any(a in ids for ids in asked)              # 목록 밖 직접 이슈는 한 번에 읽는다(행마다 `tracker.get` 이 아니다)
        lean = flow.collect(conn, now=NOW, branches=False)
    finally:
        conn.close()
    ids = {i["id"] for i in got["issues"]}
    assert a in ids and d in ids and w not in ids and got["login"] == "kim"
    assert a not in {i["id"] for i in lean["issues"]} and lean["login"] == "kim"     # 옛 「지금」 재료는 더하지 않는다


# ── 「안 정함」 정리 칸(이슈 #20179 판 5 작업 2 — r1 판단 18·19·22·37, r2 판단 10·65) ─────────────────────────────

def _view(facts=None, mis_rows=(), sug_none=()):
    return {"facts": facts or {}, "mis_rows": list(mis_rows), "sug_none": list(sug_none)}


def _sort_page(rows, view, **kw):
    ui.set_scope("", None)
    return fv.render_list(fv.scoped(rows), token="T", now=NOW, scope="", unpicked=2, repo_view=view, **kw)


def test_sort_list_head_text_and_suggestion_tails(no_scope):
    """「안 정함」 범위의 목록이 정리 칸이다 — 머리 글 「눌러서 저장소를 고른다」, 행 꼬리에 「제안 X · 까닭」(제안 없으면 그 꼬리 없음),
    행 안에 단추가 없고, 다음 작업의 고르는 판이 잡을 이슈 번호가 행에 달린다."""
    import test_flow
    rows = _flow_rows([test_flow._issue(4, "doing"), test_flow._issue(5, "doing")],
                      [test_flow._sess(4, "wait", "ask", bg="dddddddd11112222"), test_flow._sess(5, "wait", "ask", bg="eeeeeeee11112222")],
                      repo_of={4: "", 5: ""})
    view = _view({4: {"tag": "", "sug": ("edge", "꼬리표 bug"), "mis": ""}, 5: {"tag": "", "sug": None, "mis": ""}})
    h = _sort_page(rows, view)
    lead = h[h.index('data-repo-sort'):h.index('id="wf-g-me"')]
    assert f'{ui.icon("label_outline")}' in lead and "안 정함 2건" in lead and "눌러서 저장소를 고른다" in lead
    r4 = h[h.index('data-key="issue-4"'):h.index('data-key="issue-5"')]
    r5 = h[h.index('data-key="issue-5"'):]
    assert 'data-repo-iid="4"' in r4 and 'data-repo-iid="5"' in r5
    assert '제안 <b class="wf-sug">EdgeSquare</b> · 꼬리표 bug' in r4
    assert "wf-sug" not in r5 and "<button" not in r4.split("</a>")[0]
    # 제안이 「저장소 없음」이면 그 이름이 꼬리에 선다
    n = _sort_page(rows, _view({4: {"tag": "", "sug": ("none", "제목 낱말 「문의」"), "mis": ""}}))
    assert '제안 <b class="wf-sug">저장소 없음</b> · 제목 낱말 「문의」' in n
    # 정리 칸은 「안 정함」 범위에서만 선다 — 다른 범위에서는 머리 글도 꼬리도 없다
    ui.set_scope("edge", None)
    other = fv.render_list(rows, token="T", now=NOW, scope="edge", unpicked=2, repo_view=view)
    assert "data-repo-sort" not in other and "wf-sug" not in other and "data-repo-iid" not in other
    # 거르는 동안(q)은 머리 글이 서지 않는다
    q = fv.render_list(fv.scoped(rows), token="T", now=NOW, scope="", unpicked=2, repo_view=view, q="이슈")
    assert "data-repo-sort" not in q


def test_closed_issue_waiting_on_work_is_not_a_sort_row(no_scope):
    """「일 아직」 행(`work_wait`)은 닫힌 이슈를 기다림 묶음으로 옮긴 행이다 — 정리 칸의 행도, 머리 글 수도 아니다(열린 이슈 행만).
    사본 콘솔 실측: 대기 묶음의 닫힌 이슈 10건이 고르는 행이 되어 머리 글이 29건, 메뉴 「안 정함」은 19였다."""
    base = {"free": False, "bucket": "wait", "repo": ""}
    rows = [dict(base, iid=7), dict(base, iid=8, work_wait=True)]
    out = fv._repo_decorate(rows, _view({7: {"tag": "", "sug": None, "mis": ""}, 8: {"tag": "", "sug": None, "mis": ""}}), "")
    assert [r.get("repo_pick") for r in out] == ["sort", None]


def test_mismatch_tail_in_any_scope_and_section_in_undecided(no_scope):
    """어긋나 보이는 행은 어느 범위에서든 꼬리에 노란 「제목은 X」(`difference`)를 단다(판단 37). 「안 정함」 범위에는 그 아래에
    「저장소와 제목이 어긋나 보이는 것 n건」 절이 선다(0건이면 서지 않는다) — 행은 다른 저장소에 있는 이슈다."""
    rows = _repo_rows()                                  # 1 edge · 2 r1 · 3 edge 고정 · 4 안 정함
    view = _view({1: {"tag": "edge", "sug": None, "mis": "r1"}, 4: {"tag": "", "sug": None, "mis": ""}},
                 mis_rows=[r for r in rows if r.get("iid") == 1])
    h = fv.render_list([r for r in rows if r.get("repo") == "edge"], token="T", now=NOW, scope="edge", repo_view=view)
    t1 = h[h.index('data-key="issue-1"'):].split("</a>")[0]
    assert f'<span class="wf-mis">{ui.icon("difference")}제목은 r1</span>' in t1
    assert "data-repo-mis" not in h and "wf-sug" not in h                              # 절은 「안 정함」 범위에만
    un = _sort_page(rows, view)
    sec = un[un.index('id="wf-g-mis"'):]
    assert "data-repo-mis" in sec and "저장소와 제목이 어긋나 보이는 것 1건" in sec and ui.icon("difference") in sec
    row = sec[sec.index('data-key="issue-1"'):].split("</a>")[0]
    assert 'data-repo-iid="1"' in row and "지금 EdgeSquare · 제목은 r1" in row
    assert un.index('data-key="issue-4"') < un.index('id="wf-g-mis"')                  # 정리 칸 아래
    assert 'id="wf-g-mis"' not in _sort_page(rows, _view({4: {"tag": "", "sug": None, "mis": ""}}))
    # 안 정함이 하나도 없어도 어긋남 절은 선다
    ui.set_scope("", None)
    empty = fv.render_list([], token="T", now=NOW, scope="", unpicked=0, repo_view=view)
    assert "안 정함에 열린 이슈 0건" in empty and empty.index("열린 이슈 0건") < empty.index('id="wf-g-mis"')


def test_no_repo_empty_state_lists_suggested_none(no_scope):
    """「저장소 없음」이 0건이면 그 칸의 뜻 + 제안이 「저장소 없음」인 안 정함 이슈 + 「안 정함 n건 보기」(판단 22)."""
    h = fv.render_list([], token="T", now=NOW, scope="none", unpicked=19, repo_view=_view(sug_none=[2035, 2034]))
    assert "코드와 무관한 일을 모으는 자리" in h
    assert "제안이 「저장소 없음」인 안 정함 이슈 2건" in h
    assert re.search(r'<a [^>]*href="[^"]*/issues/2035"[^>]*>#2035</a>', h) and "#2034" in h
    assert "안 정함 19건 보기</a>" in h
    # 제안이 없으면 그 줄이 없다
    none = fv.render_list([], token="T", now=NOW, scope="none", unpicked=19, repo_view=_view())
    assert "제안이" not in none and "안 정함 19건 보기</a>" in none


def test_list_root_carries_both_head_counts(no_scope):
    """30초 조각이 머리 링크를 고치려면 목록 뿌리가 두 수를 싣는다 — 못 센 쪽은 속성이 없다(링크를 그대로 둔다)."""
    rows = _repo_rows()
    h = fv.render_list(rows, token="T", now=NOW, unpicked=19, repo_view=_view(mis_rows=rows[:2]))
    assert re.search(r'<div class="wf-list lite" data-pane="list"[^>]* data-unpicked="19" data-mis="2"', h)
    bare = fv.render_list(rows, token="T", now=NOW)
    assert "data-unpicked" not in bare and "data-mis" not in bare
    assert 'data-unpicked="19"' in fv.render_list(rows, token="T", now=NOW, unpicked=19) and "data-mis" not in fv.render_list(rows, token="T", now=NOW, unpicked=19)


def test_repo_view_reads_suggestions_and_mismatches_from_the_db(monkeypatch, tmp_path, no_scope):
    """DB 에서 한 번에 읽는다 — 꼬리표 없는 열린 이슈는 제안, 꼬리표 있는 열린 이슈는 어긋남(「맞다」로 닫은 것은 뺀다). 표는 사이트 설정이다."""
    import repo_suggest
    import sitecfg
    import test_flow
    p = tmp_path / "site.toml"
    p.write_text('[repo_suggest.edge]\ntags = ["bug"]\n[repo_suggest.none]\nwords = ["문의"]\n', encoding="utf-8")
    monkeypatch.setenv("WATCHDOG_SITE", str(p))
    sitecfg.reset_for_tests()
    import repos
    conn = tracker.connect()
    try:
        repos.add(conn, "edge", github="own/edge", base="main", label="EdgeSquare")
        repos.add(conn, "r1", github="own/r1", base="main", label="r1")
        a = tracker.create(conn, "그냥 제목", size="S", tags="bug")
        b = tracker.create(conn, "고객 문의", size="S")
        c = tracker.create(conn, "r1 점검", size="S", tags="repo:edge")          # 꼬리표 edge, 제목은 r1 → 어긋남
        d = tracker.create(conn, "r1 확인", size="S", tags="repo:edge")          # 「맞다」로 닫음
        e = tracker.create(conn, "r1 끝난 것", size="S", tags="repo:edge")      # 끝난 이슈는 세지 않는다
        tracker.add_log(conn, d, repo_suggest.confirm_text("edge"))
    finally:
        conn.close()
    rows = _flow_rows([test_flow._issue(a, "doing"), test_flow._issue(b, "doing"), test_flow._issue(c, "doing"),
                       test_flow._issue(d, "doing"), test_flow._issue(e, "done", done_at="2026-10-14T10:00:00")],
                      repo_of={a: "", b: "", c: "edge", d: "edge", e: "edge"})
    view = fv._repo_view(rows)
    assert view["facts"][a]["sug"] == ("edge", "꼬리표 bug") and view["facts"][b]["sug"] == ("none", "제목 낱말 「문의」")
    assert [r["iid"] for r in view["mis_rows"]] == [c] and view["facts"][c]["mis"] == "r1"
    assert view["sug_none"] == [b] and e not in view["facts"]
    assert view["names"] == {"edge": "EdgeSquare", "r1": "r1", "none": "저장소 없음"}
    monkeypatch.setattr(repo_suggest, "facts", lambda *a, **k: (_ for _ in ()).throw(RuntimeError("읽기 실패")))
    assert fv._repo_view(rows) is None                       # 못 읽으면 꼬리·절만 빠진다 — 목록은 선다


def test_unpicked_link_joins_the_mismatch_count(no_scope):
    """머리 링크는 「안 정함 n · 어긋남 m」(판단 10) — 어긋남이 0이면 앞 꼴 그대로. 둘 다 0이면 숨은 채 서서(`hidden`) 30초 조각이 수가
    생기는 때 켠다. 못 센 수(None)는 링크를 세우지 않는다. 앞 낱말 「전체」는 속성(`data-unl`)으로 스크립트에 넘긴다."""
    one = fv.unpicked_link(None, 19, "T", 4)
    assert one.endswith(f'>{ui.icon("label")}<span data-unl-t>안 정함 19 · 어긋남 4</span></a>') and 'data-unl=""' in one and " hidden" not in one.split(">")[0]
    assert fv.unpicked_link(None, 19, "T", 0).endswith("<span data-unl-t>안 정함 19</span></a>")
    assert fv.unpicked_link(None, 19, "T").endswith("<span data-unl-t>안 정함 19</span></a>")
    scoped = fv.unpicked_link("edge", 19, "T", 4)
    assert 'data-unl="전체 "' in scoped and scoped.endswith("<span data-unl-t>전체 안 정함 19 · 어긋남 4</span></a>")
    assert fv.unpicked_link(None, 0, "T", 3).endswith("<span data-unl-t>안 정함 0 · 어긋남 3</span></a>")      # 안 정함이 0이어도 어긋남은 센다
    zero = fv.unpicked_link(None, 0, "T", 0)
    assert " hidden" in zero.split(">")[0] and 'data-unl=""' in zero
    assert fv.unpicked_link(None, None, "T", 2) == "" and fv.unpicked_link("", 19, "T", 4) == ""


def test_page_and_fragment_carry_the_head_counts(monkeypatch, no_scope):
    rows = _repo_rows()
    monkeypatch.setattr(fv, "_unpicked_n", lambda: 7)
    monkeypatch.setattr(fv, "_repo_view", lambda r: _view(mis_rows=rows[:2]))
    page = _page_with(monkeypatch, rows)
    assert 'data-unpicked="7" data-mis="2"' in page and "안 정함 7 · 어긋남 2</span>" in page
    frag = fv.render_list_fragment("T", now=NOW)
    assert 'data-unpicked="7" data-mis="2"' in frag
    ui.set_scope("edge", None)
    assert 'data-unpicked="7" data-mis="2"' in fv.render_list_fragment("T", now=NOW)      # 범위를 골라도 두 수는 범위 밖 수다


def test_fragment_root_carries_the_change_number(monkeypatch, no_scope):
    """작업 탭 쓰기 뒤 다시 받은 조각을 web/flow.js 가 `wdFresh.adopt` 에 돌려준다(이슈 #20326) — 뿌리가 요청 들머리의 번호를 싣는다.
    전체 쪽 목록은 <body> 가 싣으니 뿌리에는 안 단다."""
    import changes
    rows = _repo_rows()
    monkeypatch.setattr(changes, "stamp", lambda: ("bt", 42))
    page = _page_with(monkeypatch, rows)
    frag = fv.render_list_fragment("T", now=NOW)
    root = frag.split(">", 1)[0]
    assert root.startswith('<div class="wf-list lite" data-pane="list"')
    assert 'data-fresh-seq="42" data-fresh-boot="bt"' in root
    assert 'data-pane="list"' in page and 'data-fresh-seq="42" data-fresh-boot="bt"' not in page.split('data-pane="list"', 1)[1].split(">", 1)[0]


def test_sort_list_css():
    """정리 칸의 꼴 — 숨은 머리 링크는 정말 숨고(`hidden` 이 `.wf-unl` 의 flex 에 안 진다), 머리 글은 구획 카드와 같은 틀(폰은 틀 없이 위아래 선만),
    어긋남은 경고색, 제안 이름은 진하게."""
    assert "display:none" in css_rule(CSS, ".wf-unl[hidden]")
    sort = css_rule(CSS, ".wf-sort")
    assert "border:1px solid var(--border)" in sort and "border-radius:8px" in sort and "background:var(--surface)" in sort
    assert "color:var(--warn)" in css_rule(CSS, ".wf-mis") and "font-weight:600" in css_rule(CSS, ".wf-sug")
    assert "display:block" in css_rule(CSS, ".mv-t2.mv-rn")           # 만든 순 표(데스크톱)도 글 있는 행은 둘째 줄이 선다
    assert "  .wf-sort{padding:10px 16px;border-width:1px 0;border-radius:0}" in CSS


# ── 작업 탭 구획 짜임(이슈 #20361 설계 7.2 · 7.3, 작업 4) ─────────────────────────────

def _tpl(iid, bucket, **kw):
    """행 한 줄 — 단일 흐름 행 하나를 본떠 구획·막힘·고정 값만 바꾼다(DB 없이 구획 짜임을 잰다)."""
    import test_flow
    (base,) = _flow_rows([test_flow._issue(1, "doing")])
    return dict(base, iid=iid, key=f"issue-{iid}", member_ids=[iid], bucket=bucket, **kw)


def _ids(h):
    return re.findall(r'\bid="(wf-[gp]-[a-z]+)"', h)


def _slot_ids(h):
    return re.findall(r'<section class="wf-b" id="wf-g-([a-z]+)"', h)


def _slot(h, sid):
    """칸 하나의 html — 없으면 빈 글."""
    m = re.search(rf'<section class="wf-b" id="wf-g-{sid}".*?</section>', h, re.S)
    return m.group(0) if m else ""


def _pill_n(h, sid):
    sec = _slot(h, sid)
    return int(re.search(r'<span class="pill [a-z]+">(\d+)</span>', sec[:sec.index("</h2>")]).group(1))


def _layout_rows():
    """칸 갈래마다 하나 이상 — 막는 이슈가 보이는 것(21→1, 22→5), 막힌 것(23→21), 대기에 있는 것(24→4), 목록에 없는 것(25), 접이 안(26→8), 인계(27)."""
    def blk(iid, by, n=1, **kw):
        return _tpl(iid, "done", **{"blocked": True, "work_wait": True, "lead": "block", "sess_n": 1,
                                    "cause": {"id": by, "word": "진행 중", "rank": 5, "n": n, "title": f"막는 {by}"}, **kw})
    return [_tpl(2, "me", asks=1), _tpl(8, "me", old_relaunch=True), _tpl(9, "me", other="dec"), _tpl(10, "me", lead="wait"),
            _tpl(1, "run"), _tpl(11, "run", lead="wait"), _tpl(12, "run", pin=True, pin_rank=2), _tpl(3, "lim"), _tpl(5, "resv"),
            _tpl(6, "done", unseen=[6]), _tpl(13, "done", pin=True, pin_rank=1), _tpl(4, "wait"), _tpl(14, "wait", pin=True, pin_rank=3),
            blk(21, 1), blk(22, 5, pin=True, pin_rank=4, unseen=[22]), blk(23, 21), blk(24, 4), blk(25, 99), blk(26, 8),
            _tpl(27, "done", blocked=True, handoff_block=True, lead="block", cause={"id": None, "word": "받은 이슈 모름", "rank": 3, "n": 1})]


def test_slot_of_table():
    """행이 서는 칸(이슈 #20619 설계 2절) — 막힘이 가장 먼저, 시계 표지는 진행 중·내 차례만 기다림으로 보낸다. 고정은 칸을 안 바꾼다."""
    for want, kw in (("block", dict(bucket="done", blocked=True)), ("block", dict(bucket="run", blocked=True, lead="wait")),
                     ("resv", dict(bucket="resv")), ("resv", dict(bucket="run", lead="wait")), ("resv", dict(bucket="me", lead="wait")),
                     ("lim", dict(bucket="lim", lead="wait")), ("wait", dict(bucket="wait", lead="wait")), ("done", dict(bucket="done", lead="wait")),
                     ("run", dict(bucket="run", lead="work")), ("me", dict(bucket="me", lead="ask", pin=True)), ("wait", dict(bucket="wait", pin=True))):
        assert fv.slot_of(_tpl(1, **kw)) == want, kw


def test_work_tab_section_order():
    """작업 탭 칸 차례(이슈 #20619 설계 2절) — 진행 중 · 내 차례 · 계정 한도 · 기다림 · 막힘 · 대기 · 최근 끝남. 기다림이 옛 예약 칸의 id 를 이어받고,
    `wf-g-pin` 은 짜임 `pins` 에만 맨 앞에 선다. 빈 칸은 안 선다. 뿌리 `data-layout` 이 지금 짜임이고 모르는 값은 공장값이다."""
    names = ["run", "me", "lim", "resv", "block", "wait", "unseen"]
    rows = _layout_rows()
    for lay, want in (("state", names), ("under", names), ("pins", ["pin"] + names)):
        h = fv.render_list(rows, token="T", now=NOW, layout=lay)
        assert _slot_ids(h) == want and f' data-layout="{lay}"' in h.split(">", 1)[0]
    assert ' data-layout="state"' in fv.render_list(rows, token="T", now=NOW, layout="x").split(">", 1)[0]
    assert _slot_ids(fv.render_list([_tpl(5, "resv")], token="T", now=NOW)) == ["resv"]
    assert "data-wseg" not in h and "tabpanel" not in h


def test_every_row_stands_exactly_once_in_every_layout():
    rows = _layout_rows()
    want = sorted(r["key"] for r in rows)
    for lay in fv.LAYOUTS:
        for kw in ({}, {"q": "이슈"}):
            h = fv.render_list(rows, token="T", now=NOW, layout=lay, **kw)
            assert sorted(k for k in _keys(h) if k.startswith("issue-")) == want, (lay, kw)


def test_pills_counts_and_subtitle_agree_in_every_layout():
    """칸 알약 = `bucket_counts` = 부제. 수는 그 칸에 보이는 행에서 다른 칸 몫 행과 막는 이슈 밑 줄만 뺀 것이다(화면 거르기 셈과 같다)."""
    rows = _layout_rows()
    names = {"pin": "고정", "run": "진행 중", "me": "내 차례", "lim": "계정 한도", "resv": "기다림", "block": "막힘", "wait": "대기", "done": "최근 끝남"}
    for lay in fv.LAYOUTS:
        h, n = fv.render_list(rows, token="T", now=NOW, layout=lay), fv.bucket_counts(rows, layout=lay)
        sub = fv.subtitle(rows, layout=lay)
        for key, name in names.items():
            sid = "unseen" if key == "done" else key
            if not _slot(h, sid):
                assert n[key] == 0 and f"{name} " not in sub
                continue
            divs = re.findall(r'<div class="wf-row[^>]*data-key="issue-[^>]*>', _slot(h, sid))
            seen = [d for d in divs if " data-other" not in d and " data-under" not in d]
            assert _pill_n(h, sid) == n[key] == len(seen) and f"{name} {n[key]}" in sub, (lay, key)
    assert fv.bucket_counts(rows) == {"pin": 0, "run": 2, "me": 2, "lim": 1, "resv": 3, "block": 7, "wait": 2, "done": 2}
    assert fv.bucket_counts(rows, layout="under")["block"] == 5 and fv.bucket_counts(rows, layout="pins")["pin"] == 4


def test_under_places_a_blocked_row_right_below_a_visible_blocker():
    """짜임 `under` — 막는 이슈가 진행 중·내 차례·계정 한도·기다림에 접이 밖으로 서 있을 때만 그 밑이다. 막혔거나(21), 대기에 있거나(4), 목록에
    없거나(99), 내 차례 접이 안이거나(8), 받은 이슈를 모르면 막힘 칸에 남는다. 고정한 막힌 행도 밑에 선다."""
    rows = _layout_rows()
    h = fv.render_list(rows, token="T", now=NOW, layout="under")
    keys = _keys(h)
    assert keys[keys.index("issue-1") + 1] == "issue-21" and keys[keys.index("issue-5") + 1] == "issue-22"
    assert set(_keys(_slot(h, "block"))) - {"fold-sf-block"} == {"issue-23", "issue-24", "issue-25", "issue-26", "issue-27"}
    head = _slot(h, "block").split("</h2>")[0]
    assert "막는 이슈 밑에 2건 더" in head and "밑에" not in _slot(fv.render_list(rows, token="T", now=NOW), "block")
    # 막는 이슈가 사슬 구성원이면 그 구성원을 든 행 밑이다
    chain = [dict(_tpl(1, "run"), member_ids=[1, 7]), dict(rows[13], cause={"id": 7, "word": "진행 중", "rank": 5, "n": 1})]
    assert _keys(fv.render_list(chain, token="T", now=NOW, layout="under")) == ["issue-1", "issue-21"]
    # 막는 이슈가 거르기에서 빠지면 막힘 칸으로 돌아간다
    got = [_tpl(1, "run", title="사과"), dict(rows[13], title="배")]
    q = fv.render_list([dict(r, title=t) for r, t in zip(got, ("사과", "배"))], token="T", now=NOW, layout="under", q="배")
    assert _slot_ids(q) == ["block"] and _pill_n(q, "block") == 1


def test_under_row_looks_like_a_kid_row_and_says_no_fact_twice():
    """밑 줄은 자식 행 꼴이고 관계 이름이 「기다림」이다. 열쇠는 제 것이라 펼친 자식 행(`kid-…`)과 안 겹치고 판·시트·거르기가 목록 행과 같다. 위 행이 막는
    이슈라 꼬리에 되풀이하지 않고, 막는 쪽 행도 「기다리는 이슈」·「처음 이슈」로 되풀이하지 않는다. 문제 행은 선 칸의 「문제 n」에 든다."""
    rows = _layout_rows()
    h = fv.render_list(rows, token="T", now=NOW, layout="under")
    row = h[h.index('data-key="issue-22"') - 80:]
    row = row[row.index("<div "):row.index("</a>")]
    assert re.match(r'<div class="wf-row kid wf-under[^"]*" data-nav-item data-key="issue-22" data-under data-ids="22"[^>]* data-title="[^"]+" data-lp', row)
    assert '<span class="wf-kr">기다림</span>' in row and '<span class="id">#22</span> <span class="wf-pi"' in row and "push_pin" in row and "data-nav-main" in row
    assert "wf-pin-h" not in row and "data-pin-iid" not in row and "안 본 리포트" in row
    assert "막는 이슈" not in row and "일 아직" not in row
    many = [_tpl(1, "run"), dict(rows[13], cause=dict(rows[13]["cause"], n=3))]
    assert '<span class="wf-v m1" data-v="cause">막는 이슈 외 2</span>' in fv.render_list(many, token="T", now=NOW, layout="under")
    top = lambda lay: _slot(fv.render_list(rows, token="T", now=NOW, layout=lay), "run").split('data-key="issue-1"')[1].split("</a>")[0]   # noqa: E731
    assert "기다리는 이슈 #21" in top("state") and "기다리는 이슈" not in top("under")
    bad = [_tpl(1, "run"), dict(rows[13], lead="bad")]
    assert "문제 1" in _slot(fv.render_list(bad, token="T", now=NOW, layout="under"), "run").split("</h2>")[0]


def test_blocker_tail_names_the_waiting_issues():
    """막는 쪽 행의 「기다리는 이슈 #N」 — 둘까지 적고 더 있으면 「외 n」. 가장 급한 막는 이슈가 아니어도 막는 쪽이면 단다. 처음 이슈가 그 이슈면
    「처음 이슈」 값은 없다. 거르기에서 막힌 행이 빠져도 값은 남는다."""
    def blk(iid, *by):
        w = {"first": iid, "blocking": list(by), "left": [], "ids": [iid, *by], "size": 1 + len(by), "first_state": "done", "start": None, "end": None,
             "first_closed": "2026-10-14T09:00:00", "first_title": "앞 일", "blocks": False}
        return _tpl(iid, "done", blocked=True, work_wait=True, lead="block", work=w, cause={"id": by[0], "word": "진행 중", "rank": 5, "n": len(by)})
    rows = [_tpl(1, "run"), _tpl(2, "run"), blk(31, 1, 2), blk(32, 1), blk(33, 1)]
    tail = lambda h, n: h.split(f'data-key="issue-{n}"')[1].split("</a>")[0]                 # noqa: E731
    h = fv.render_list(rows, token="T", now=NOW)
    assert 'data-v="holds">기다리는 이슈 #31 #32 외 1</span>' in tail(h, 1) and 'data-v="holds">기다리는 이슈 #31</span>' in tail(h, 2)
    q = fv.render_list([dict(rows[0], title="사과"), *rows[1:]], token="T", now=NOW, q="사과")
    assert "issue-31" not in _keys(q) and "기다리는 이슈 #31" in tail(q, 1)
    member = dict(rows[0], work=rows[2]["work"])
    assert "처음 이슈" in fv.row_tail(member) and "처음 이슈" not in fv.row_tail(dict(member, holds=[31]))
    assert "처음 이슈" not in fv.row_tail(dict(member, under=[rows[2]]))
    # 바로 밑에 선 이슈는 펼친 자리에 또 서지 않는다 — 시트의 관련 이슈 목록에는 남는다
    both = [member, _tpl(2, "run"), rows[2]]
    state, under = (fv.render_list(both, token="T", now=NOW, layout=k) for k in ("state", "under"))
    assert 'data-key="kid-1-31"' in state and 'data-key="kid-1-31"' not in under and _keys(under)[:2] == ["issue-1", "issue-31"]
    assert "관련 이슈 " in under.split('data-key="issue-1"')[1].split('data-key="issue-31"')[0]


def test_drawing_does_not_touch_the_given_rows():
    """공유 행은 고치지 않는다 — 같은 행을 메뉴 수와 대화 목록도 읽는다."""
    import copy
    rows = _layout_rows()
    was = copy.deepcopy(rows)
    for lay in fv.LAYOUTS:
        fv.render_list(rows, token="T", now=NOW, layout=lay)
        fv.bucket_counts(rows, layout=lay)
        fv.subtitle(rows, layout=lay)
    assert rows == was


def test_icons_follow_the_number():
    """고정과 「세션이 연」 표지는 번호 뒤다 — 번호가 모든 줄에서 한 자리에 선다. 목록 행과 막는 이슈 밑 줄이 같다."""
    rows = _layout_rows()
    au = dict(rows[13], pin=True, pin_rank=1, auto=True, from_id=1)
    for h in (fv.row_html(_tpl(3, "run", pin=True, pin_rank=1, auto=True, from_id=9), token="T", now=NOW),
              fv.under_html(au, token="T", now=NOW)):
        head = h[h.index("data-wd-name>") + 13:]
        assert re.match(r'<span class="id">#\d+</span> <span class="wf-pi".*?</span></span><span class="wf-au"', head), head[:300]


def test_under_row_uses_same_cells():
    """막는 이슈 밑 줄은 펼친 하위 줄과 칸과 차례가 같다(표지, 번호와 제목, 관계, 단계, 꼬리). 위 줄 번호만 되풀이하는 값도 똑같이 뺀다."""
    rows = _layout_rows()
    h = fv.render_list(rows, token="T", now=NOW, layout="under")
    row = h[h.index('data-key="issue-21"'):]
    row = row[:row.index("</a>")]
    at = [row.index(f'<span class="{c}') for c in ("wf-ic", "wf-t", "wf-kr", "wf-sg", "wf-st")]
    assert at == sorted(at) and row.count("wf-kr") == 1
    got = dict(rows[13], beneath=True, holds=[1])
    assert 'data-v="holds"' in fv.under_html(got, token="T", now=NOW) and 'data-v="holds"' not in fv.under_html(got, token="T", now=NOW, parent=1)


def test_pins_box_heads_each_section():
    """고정 행은 제 상태의 칸 맨 위 묶음에 서고 끌기 상자는 칸마다 하나다. 제목 앞 핀이 고정을 말하고, 짜임 `pins` 는 맨 위 「고정」 칸 하나라 핀이 없다."""
    rows = [_tpl(3, "run"), _tpl(1, "run", pin=True, pin_rank=1), _tpl(5, "wait"), _tpl(2, "wait", pin=True, pin_rank=2), _tpl(4, "me", pin=True, pin_rank=3, other="dec")]
    h = fv.render_list(rows, token="TOK", now=NOW)
    assert h.count('<div class="wf-pins" data-pinsort data-token="TOK">') == 3 and 'id="wf-g-pin"' not in h
    assert _keys(_slot(h, "run")) == ["issue-1", "issue-3"] and _keys(_slot(h, "wait")) == ["issue-2", "fold-sf-new", "issue-5"]
    assert _pill_n(h, "run") == 2 and _pill_n(h, "wait") == 2
    assert h.count('class="wf-pi"') == 3
    assert _pill_n(h, "me") == 0 and " data-other" in _slot(h, "me")          # 고정해도 결정 몫은 결정 칸이 센다
    pins = fv.render_list(rows, token="TOK", now=NOW, layout="pins")
    assert _keys(_slot(pins, "pin")) == ["issue-1", "issue-2", "issue-4"] and _pill_n(pins, "pin") == 3
    assert pins.count("data-pinsort") == 1 and 'class="wf-pi"' not in pins and " data-other" not in pins
    plain = fv.render_list([_tpl(1, "run")], token="T", now=NOW)
    assert "wf-pins" not in plain and "data-pinsort" not in plain and 'class="wf-pi"' not in plain
    # 문제 수는 고정 행과 그 밖의 행을 합친다
    bad = fv.render_list([_tpl(1, "run", pin=True, pin_rank=1, lead="bad"), _tpl(2, "run", lead="bad")], token="T", now=NOW)
    assert "문제 2" in _slot(bad, "run").split("</h2>")[0]


def test_section_head_says_what_stands_there():
    """칸 머리의 흐린 한 줄(`.wf-gx` — 폰은 숨긴다). 계정 한도 머리가 제 흐린 줄을 달면 겹쳐 세우지 않는다."""
    h = fv.render_list(_layout_rows(), token="T", now=NOW)
    for key, say in fv.SLOT_SAY.items():
        if key not in ("pin", "pc"):        # 끊긴 PC 의 칸은 test_pclost_view
            assert f'<span class="wf-gx">{say}</span></h2>' in _slot(h, "unseen" if key == "done" else key)
    lim = {"why": "limit", "owner": "console", "head": "00:00 깨움 · 모든 계정 한도"}
    one = _slot(fv.render_list([_tpl(3, "lim", lim=lim)], token="T", now=NOW), "lim").split("</h2>")[0]
    assert one.count("wf-gx") == 1 and "모든 계정 한도" in one


def test_blocked_rows_stand_in_their_own_section():
    """막힌 행은 어느 구획에서 왔든 막힘 칸에 선다 — 인계 막힘도, 고정한 것도(맨 위)."""
    cause = {"id": 9, "word": "일 아직", "rank": 2, "n": 1}
    rows = [_tpl(1, "me", blocked=True, work_wait=True, lead="block", cause=cause),
            _tpl(2, "done", blocked=True, handoff_block=True, lead="block", cause={"id": None, "word": "받은 이슈 모름", "rank": 3, "n": 1}),
            _tpl(3, "me", blocked=True, work_wait=True, pin=True, pin_rank=1, lead="block", cause=cause),
            _tpl(4, "wait")]
    h = fv.render_list(rows, token="T", now=NOW)
    assert _slot_ids(h) == ["block", "wait"]
    assert _keys(_slot(h, "block")) == ["issue-3", "issue-1", "issue-2"] and _pill_n(h, "block") == 3
    assert "issue-4" in _keys(_slot(h, "wait")) and _pill_n(h, "wait") == 1


def test_blocked_rows_order_by_cause_rank_then_done_at():
    c = lambda rank: {"id": 1, "word": "x", "rank": rank, "n": 1}       # noqa: E731
    rows = [_tpl(1, "wait", blocked=True, work_wait=True, lead="block", cause=c(2), done_at="2026-10-01T00:00:00"),
            _tpl(2, "wait", blocked=True, work_wait=True, lead="block", cause=c(1), done_at="2026-10-01T00:00:00"),
            _tpl(3, "wait", blocked=True, work_wait=True, lead="block", cause=c(2), done_at="2026-10-05T00:00:00")]
    assert _keys(fv.render_list(rows, token="T", now=NOW)) == ["issue-2", "issue-3", "issue-1"]


def test_unseen_section_and_end_lines_on_work_tab():
    """안 본 리포트가 남은 끝난 행이 작업 탭 `wf-g-unseen` 구획에 선다. 끝 줄 중 「안 본 리포트 더」만 거기 서고, 행이 0이어도 그 줄이 있으면 구획이 선다."""
    h = fv.render_list([_tpl(6, "done", unseen=[1])], token="T", now=NOW, ends={"unseen_more": 2, "today": {"close": 1, "merge": 0, "report": 0}})
    sec = h[h.index('id="wf-g-unseen"'):h.index("</section>", h.index('id="wf-g-unseen"'))]
    assert 'aria-label="최근 끝남"' in sec and '<i class="wf-dot done"' in sec and 'data-key="issue-6"' in sec
    assert _ends_of(h) == ["안 본 리포트 2건 더 — 할 일에서"]
    assert 'id="wf-g-done"' not in h
    assert "wf-g-unseen" not in fv.render_list([_tpl(1, "run")], token="T", now=NOW)


def test_count_slot_follows_the_section():
    assert fv.count_slot(_tpl(1, "done", blocked=True, handoff_block=True)) == "block"
    assert fv.count_slot(_tpl(1, "wait")) == "wait"
    assert fv.count_slot(_tpl(1, "me", pin=True)) == "me"                 # 고정도 제 칸이 센다
    assert fv.count_slot(_tpl(1, "me", other="dec")) is None
    assert fv.count_slot(_tpl(1, "me", other="dec", lead="wait")) == "resv"      # 다른 칸 몫은 내 차례 칸에 설 때만 뺀다


def test_handoff_block_row_says_missing_followup_once():
    """인계로 막힌 행은 꼬리가 「받은 이슈 모름 · 인계로 닫힘」을 말하니 후속 줄 「후속 못 찾음 · 인계로 닫힘」을 또 쓰지 않는다(이슈 #20361 머지 리뷰).
    인계로 막히지 않은 「못 찾음」 행은 종전대로 후속 줄에 쓴다."""
    r = _tpl(1, "done", fu_missing=True, verdict="ok", done_at="2026-10-14T10:00:00")
    assert fv.FU_MISSING in fv.fu_line(r)
    assert fv.FU_MISSING not in fv.fu_line(dict(r, blocked=True, handoff_block=True))


def test_row_html_other_mark_follows_the_section():
    assert " data-other" in fv.row_html(_tpl(1, "me", other="dec")) and " data-other" in fv.row_html(_tpl(1, "me", other="dec"), pin=True)
    assert " data-other" not in fv.row_html(_tpl(1, "me", other="dec", blocked=True, handoff_block=True))
    assert " data-other" not in fv.row_html(_tpl(1, "me", other="dec", slot="pin"), pin=True)


def test_auto_blocked_row_stays_in_the_block_section():
    """세션이 연 막힌 행도 다른 막힌 행처럼 막힘 칸에 선다(이슈 #20413 — 접힌 구획을 걷고 제 구획에 합쳤다)."""
    cause = {"id": 9, "word": "일 아직", "rank": 2, "n": 1}
    rows = [_tpl(1, "me", blocked=True, work_wait=True, lead="block", cause=cause, auto=True),
            _tpl(2, "wait", auto=True), _tpl(3, "wait"),
            _tpl(4, "done", blocked=True, handoff_block=True, lead="block", cause=cause)]
    h = fv.render_list(rows, token="T", now=NOW)
    assert 'id="wf-g-auto"' not in h and _keys(_slot(h, "block")) == ["issue-1", "issue-4"]
    assert h.index('data-key="issue-1"') < h.index('data-key="issue-4"') < h.index('data-key="issue-2"') < h.index('data-key="issue-3"')
    assert fv.bucket_counts(rows)["wait"] == 2 and "auto" not in fv.bucket_counts(rows)
    q = fv.render_list(rows, token="T", now=NOW, q="이슈")
    assert q.index('data-key="issue-1"') < q.index('data-key="issue-3"')


def test_blocked_over_cap_rows_do_not_count_against_the_twenty():
    """대기 20건 자르기는 막힌 행을 빼고 센다 — 막힌 행이 20건 몫을 먹지 않는다."""
    import issues
    n = issues.WAIT_FOLD_AFTER
    rows = [_tpl(100 + i, "wait", blocked=True, work_wait=True, lead="block", cause={"id": 1, "word": "x", "rank": 1, "n": 1}) for i in range(3)]
    rows += [_tpl(i, "wait") for i in range(1, n + 3)]
    h = fv.render_list(rows, token="T", now=NOW, wait_n=99)
    assert "<span>2건 더</span>" in h and "data-wmore" in h and "대기 99건 모두" in h
    assert re.findall(r'data-key="issue-(\d+)"', _fold_box(h, "new-more")) == [str(n + 1), str(n + 2)]
    assert h.index('data-key="issue-100"') < h.index('data-sf="new"')


def _cause(rank):
    return {"id": 9, "word": "x", "rank": rank, "n": 1}


def _s3_rows():
    """막힘 넷(형편 0·3·4·6) + 멈춤 둘(세션을 띄운 적 있다) + 시작 전 셋."""
    rows = [_tpl(10 + i, "wait", blocked=True, work_wait=True, lead="block", cause=_cause(rk), done_at=f"2026-10-0{i + 1}T00:00:00")
            for i, rk in enumerate((0, 3, 4, 6))]
    rows += [_tpl(20 + i, "wait", sess_n=2) for i in range(2)] + [_tpl(30 + i, "wait") for i in range(3)]
    return rows


def _fold_box(h, key):
    """접이 상자 하나의 html — 상자 시작부터 다음 접이 손잡이·「모두」 줄·구획 끝까지(행이 div 라 닫는 태그로는 못 자른다)."""
    at = h.index(f'id="wf-sf-{key}"')
    rest = h[at + 1:]
    ends = [rest.index(m) for m in ('<button type="button" class="wf-sf"', '<a class="wf-guide"', "</section>") if m in rest]
    return h[at:at + 1 + min(ends)]


def test_s3_folds():
    """막힘·대기 칸 접이(설계 7.3 S3) — 막힌 행 가운데 형편 4 이상은 「막힘 k건 더」, 막히지 않은 대기 행은 띄운 적 있으면 「멈춤 k」·아니면 「시작 전 k」.
    차례는 펼친 막힘 행 → 막힘 접이 → 멈춤 → 시작 전. 상자는 닫힌 채(`hidden`), 머리 알약은 칸마다 접이 안 행까지 센 수다."""
    h = fv.render_list(_s3_rows(), token="T", now=NOW)
    assert '<button type="button" class="wf-sf" data-nav-item data-key="fold-sf-block" data-sf="block" aria-expanded="false" aria-controls="wf-sf-block">' in h
    assert "<span>막힘 2건 더</span>" in h and "<span>멈춤 2</span>" in h and "<span>시작 전 3</span>" in h
    assert h.count("data-sfbox") == 3 and len(re.findall(r'<div id="wf-sf-(?:block|stall|new)" data-sfbox hidden>', h)) == 3
    assert 'data-sfq' not in h
    assert _keys(h) == [
        "issue-10", "issue-11", "fold-sf-block", "issue-12", "issue-13", "fold-sf-stall", "issue-20", "issue-21", "fold-sf-new", "issue-30", "issue-31", "issue-32"]
    assert re.findall(r'data-key="issue-(\d+)"', _fold_box(h, "block")) == ["12", "13"]
    assert re.findall(r'data-key="issue-(\d+)"', _fold_box(h, "stall")) == ["20", "21"]
    assert re.findall(r'data-key="issue-(\d+)"', _fold_box(h, "new")) == ["30", "31", "32"]
    assert _pill_n(h, "block") == 4 and _pill_n(h, "wait") == 5
    # 거를 때는 서버가 편 채 그린다 — 상자 hidden 없음, 기억이 닫지 않게 data-sfq
    q = fv.render_list(_s3_rows(), token="T", now=NOW, q="이슈")
    assert len(re.findall(r'class="wf-sf" data-nav-item data-key="fold-sf-[a-z]+" data-sf="[a-z]+" data-sfq aria-expanded="true"', q)) == 3
    assert len(re.findall(r'<div id="wf-sf-[a-z]+" data-sfbox>', q)) == 3 and "data-sfbox hidden" not in q


def test_s3_bad_blocked_row_stays_open_even_when_its_blocker_is_calm():
    """막힌 행이라도 제 표지가 문제(머지 실패 따위, `lead=="bad"`)면 막는 것의 형편이 「안 띄움」(6)이어도 접이 밖에 펼친 채 선다(이슈 #20361 머지 리뷰)."""
    rows = [_tpl(1, "wait", blocked=True, work_wait=True, lead="bad", cause=_cause(6)),
            _tpl(2, "wait", blocked=True, work_wait=True, lead="block", cause=_cause(6))]
    h = fv.render_list(rows, token="T", now=NOW)
    assert re.findall(r'data-key="issue-(\d+)"', _fold_box(h, "block")) == ["2"]
    assert _keys(h)[:2] == ["issue-1", "fold-sf-block"]


def test_s3_fold_edge_cases():
    """접이는 0이면 안 그린다. 형편 없는 「일 아직」 행은 펼친 채(차례 3 — 줄 세우기는 맨 뒤). 쓸 접이가 없으면 그 줄도 없다."""
    only = [_tpl(1, "wait", blocked=True, work_wait=True, lead="block", cause=None), _tpl(2, "wait", blocked=True, work_wait=True, lead="block", cause=_cause(3))]
    h = fv.render_list(only, token="T", now=NOW)
    assert "data-sfbox" not in h and "wf-sf" not in h and _keys(h) == ["issue-2", "issue-1"]
    plain = fv.render_list([_tpl(1, "wait")], token="T", now=NOW)
    assert 'data-sf="new"' in plain and 'data-sf="stall"' not in plain and 'data-sf="block"' not in plain


def test_s3_fold_over_cap_puts_the_rest_in_a_second_fold():
    """접이마다 20건 뒤는 상자 안 「n건 더」에 든다(이슈 #20681) — 머리의 수와 다 폈을 때 서는 줄 수가 같다. 전에는 두 접이를 이어 20건을 세고
    그 뒤를 말없이 숨겨 「시작 전 31」을 펴도 20줄만 섰다. 대기가 20건을 넘으면 「모두」 줄은 접이들 뒤에 선다."""
    import issues
    n = issues.WAIT_FOLD_AFTER
    rows = [_tpl(100 + i, "wait", sess_n=1) for i in range(n - 2)] + [_tpl(200 + i, "wait") for i in range(n + 4)]
    h = fv.render_list(rows, token="T", now=NOW, wait_n=99)
    assert 'data-sf="stall-more"' not in h and f"<span>시작 전 {n + 4}</span>" in h and "<span>4건 더</span>" in h
    first, rest = (re.findall(r'data-key="issue-(\d+)"', _fold_box(h, k)) for k in ("new", "new-more"))
    assert len(first) == n and rest == [str(200 + i) for i in range(n, n + 4)]
    assert '<div id="wf-sf-new-more" data-sfbox hidden>' in h
    assert h.index('id="wf-sf-new"') < h.index('id="wf-sf-new-more"') < h.index("data-wmore") and "대기 99건 모두" in h
    # 거르는 동안은 나누지 않는다 — 맞는 행이 다 선다
    assert "-more" not in "".join(re.findall(r'data-sf="[^"]*"', fv.render_list(rows, token="T", now=NOW, q="이슈")))


def test_fold_scripts_on_page(monkeypatch):
    """첫 그림 스크립트 — 목록 뒤에 하나(`wd.sfold` 를 읽는다), 기기마다 `WD_BASE` 접두. 대기|예약 나눔의 것은 걷었다(이슈 #20619)."""
    assert fv.SF_KEY == "wd.sfold" and "getItem('wd.sfold'+(window.WD_BASE||''))" in fv.FOLD_OPEN_JS
    assert fv.FOLD_OPEN_JS.startswith("<script>") and fv.FOLD_OPEN_JS.endswith("</script>")
    src = pathlib.Path(fv.__file__).read_text(encoding="utf-8")
    assert '+ FOLD_OPEN_JS + f"<script>{ui.FOLDALL_JS}</script>" + DETAIL_SLOT' in src and "AUTO_OPEN_JS" not in src and "wd.wseg" not in src + ui.FLOW_JS


def test_promoted_team_row_shows_reports_and_old_number():
    """팀으로 올린 팀 행(이슈 #20404) — 리포트 칸이 「—」가 아니라 수이고, 판 줄·덧줄에 옛 개인 번호가 서고, 옛 번호로 걸러도 걸린다.
    올리지 않은 팀 행은 그대로 「—」다(판단 34)."""
    r = _tpl(2484, "done", team=True, promoted_from=20287, rep_n=1, rep_last=7, rep_title="4회차", files_n=5,
             verdict="end", layer="closed", done_at="2026-10-14T10:00:00")
    assert "wf-rep team" not in fv.rep_cell(r) and "1" in fv.rep_cell(r)
    assert "wf-rep team" in fv.rep_cell(dict(r, promoted_from=None))
    keys = dict(fv.panel_lines(r, token="T"))
    assert "/issues/20287" in keys["promoted"] and "#20287" in keys["promoted"]
    assert "rep" in keys and "promoted" not in dict(fv.panel_lines(dict(r, promoted_from=None), token="T"))
    assert fv.promoted_line(r) in fv._head_info(r) and "첨부 파일 5개" in fv._head_info(r)
    assert 'data-ids="2484 20287"' in fv.filter_attrs(r)
    assert "20287" in fv.render_list([r], token="T", now=NOW, q="20287")


def test_fu_line_says_receiver_for_human_and_merge_handoff():
    # 받은 이슈 없이 받은 곳이 있는 인계(이슈 #20416) — 후속 줄이 그 갈래를 말한다
    r = _tpl(1, "done", verdict="end", done_at="2026-10-14T10:00:00")
    assert "사람 몫으로 넘김" in fv.fu_line(dict(r, handed_to="human"))
    assert "머지 큐로 넘김" in fv.fu_line(dict(r, handed_to="merge"))
    assert "넘김" not in fv.fu_line(r)


def test_wait_order_line_and_fold_order():
    """기준 한 줄(이슈 #20421 §3.1)은 대기 칸 맨 위, 「바꾸기」는 설정 그 항목. 값을 안 받으면(order=None) 줄이 없다."""
    rows = [_tpl(20, "wait", sess_n=1), _tpl(30, "wait")]
    assert "wf-order" not in fv.render_list(rows, token="T", now=NOW)
    h = fv.render_list(rows, token="T", now=NOW, order=flow.WAIT_DEFAULT)
    assert '<p class="wf-order">차례: 멈춘 것 → 급함 → 사람 몫 → 오래된 것 · <a href="/settings#set-issues_order_stall">바꾸기</a></p>' in h
    assert h.index('id="wf-g-wait"') < h.index("wf-order") < h.index('data-sf="stall"') < h.index('data-sf="new"')
    f = fv.render_list(rows, token="T", now=NOW, order=dict(flow.WAIT_DEFAULT, stall="fresh", urgent=False, human=False, age="new"))
    assert "차례: 새로 시작할 것 → 최근 것 · " in f and f.index('data-sf="new"') < f.index('data-sf="stall"')
    assert "wf-order" not in fv.render_list(rows, token="T", now=NOW, order=flow.WAIT_DEFAULT, q="이슈")


def test_fresh_first_puts_the_new_fold_before_the_stall_fold():
    import issues
    n = issues.WAIT_FOLD_AFTER
    rows = [_tpl(100 + i, "wait") for i in range(n - 2)] + [_tpl(200 + i, "wait", sess_n=1) for i in range(n + 4)]
    h = fv.render_list(rows, token="T", now=NOW, wait_n=99, order=dict(flow.WAIT_DEFAULT, stall="fresh"))
    assert re.findall(r'data-sf="((?:new|stall)[^"]*)"', h) == ["new", "stall", "stall-more"]
    assert len(re.findall(r'data-key="issue-', _fold_box(h, "stall-more"))) == 4


def test_wait_tail_has_age_and_human_word():
    tidy = fv.tail_values(_tpl(1, "wait", age=21, dg="tidy"))
    assert ("human", "사람 몫") in tidy and ("age", "21일째") in tidy
    assert ("age", "오늘 등록") in fv.tail_values(_tpl(2, "wait", age=0, dg="other"))
    keys = [k for k, _h in fv.tail_values(_tpl(3, "wait", age=None, dg="other"))]
    assert "age" not in keys and "human" not in keys
    assert "age" not in [k for k, _h in fv.tail_values(_tpl(4, "me", age=5, dg="tidy"))]          # 대기 행만
    assert "age" not in [k for k, _h in fv.tail_values(_tpl(5, "wait", age=5, blocked=True))]     # 막힌 행은 「닫힘 MM-DD」가 말한다


def _stuck(iid):
    """멈춰 다시 띄울 내 차례 행 — 「다음 처리」 카드 후보(대기 행 없이 카드를 세운다)."""
    r = _tpl(iid, "me", wait_min=4320, rerun=True)
    r["action"] = dict(r["action"], kind="relaunch", label="다시 띄우기", bg="abcdef0123456789")
    return r


def _card_ids(rows, order=flow.WAIT_DEFAULT, **kw):
    return _ids(fv.render_list(rows, token="T", now=NOW, order=order, **kw))


@pytest.mark.parametrize("layout", ["state", "under", "pins"])
def test_next_card_stands_right_before_the_wait_slot(layout):
    """공장값(`next_at == "wait"`)은 대기 칸 바로 앞(이슈 #20619 §4) — 열쇠가 없는 설정 값도 같다. 끝남 탭·거르는 동안·값을 안 받을 때는 없다."""
    rows = [_tpl(1, "run"), _stuck(2), _tpl(3, "run", pin=True), _tpl(20, "wait"), _tpl(30, "done", unseen=[30])]
    ids = _card_ids(rows, layout=layout)
    assert ids.count("wf-g-next") == 1 and ids[ids.index("wf-g-next") + 1] == "wf-g-wait" and ids[0] != "wf-g-next"
    missing = {k: v for k, v in flow.WAIT_DEFAULT.items() if k != "next_at"}
    assert _card_ids(rows, missing, layout=layout) == ids
    assert "wf-g-next" not in _ids(fv.render_list(rows, token="T", now=NOW, layout=layout))
    assert "wf-g-next" not in _card_ids(rows, q="이슈", layout=layout)
    assert "wf-g-next" not in _card_ids(rows, tab="done", layout=layout)


def test_next_card_without_a_wait_slot_stands_before_recent_done_or_last():
    ids = _card_ids([_stuck(2), _tpl(1, "run"), _tpl(30, "done", unseen=[30])])
    assert ids[ids.index("wf-g-next") + 1] == "wf-g-unseen"
    assert _card_ids([_stuck(2), _tpl(1, "run")])[-1] == "wf-g-next"


@pytest.mark.parametrize("layout", ["state", "under", "pins"])
def test_next_card_on_top_setting_stands_first(layout):
    rows = [_tpl(1, "run"), _tpl(3, "run", pin=True), _tpl(20, "wait")]
    ids = _card_ids(rows, dict(flow.WAIT_DEFAULT, next_at="top"), layout=layout)
    assert ids[0] == "wf-g-next" and ids.count("wf-g-next") == 1


def test_next_card_css_phone_folds_desktop_opens():
    """데스크톱은 상자 hidden 을 CSS 가 덮어 편 채, 폰(sheet.js 와 같은 질의)은 머리 대신 접힌 한 줄이 서고 hidden 이 먹는다."""
    css = (WD / "web" / "shell.css").read_text(encoding="utf-8")
    assert "display:none" in css_rule(css, ".wf-sf.wf-nx-sf")
    assert "display:block" in css_rule(css, "#wf-sf-next[hidden]")
    own = css[css.index("/* 다음 처리 카드"):]          # 카드 규칙 덩이 뒤의 첫 폰 블록이 카드의 것이다
    phone = media_block(own, "@media (max-width:1179px) and (pointer:coarse){")
    for rule in (".wf-nx-h{display:none}", ".wf-sf.wf-nx-sf{display:flex}", "#wf-sf-next[hidden]{display:none}"):
        assert rule in phone


def test_next_card_on_top_is_folded_on_desktop_too():
    """맨 위에 고르면 데스크톱도 폰처럼 접은 한 줄이다(이슈 #20619 §4) — 폰 블록 밖의 `.wf-nx-top` 규칙."""
    css = (WD / "web" / "shell.css").read_text(encoding="utf-8")
    assert "display:none" in css_rule(css, ".wf-nx-top .wf-nx-h")
    assert "display:flex" in css_rule(css, ".wf-nx-top .wf-sf.wf-nx-sf")
    assert "display:none" in css_rule(css, ".wf-nx-top #wf-sf-next[hidden]")
    assert "display:flex" in css_rule(css, ".wf-nx-top .wf-nx-ask")


@pytest.mark.parametrize("view", ["turn", "made", "list"])
def test_filter_line_starts_folded_unless_it_is_in_use(view):
    """폰은 필터 줄을 접고 목록 위에 단추를 두지 않는다(이슈 #20645). 글이 있거나 「내 요청」이 켜졌으면 서버가 편 채로 그린다."""
    def fold(**kw):
        h = fv.toolbar(view, **kw)
        assert "data-wf-find" not in h and h.count("data-wf-fclose aria-label") == 1 and 'data-pact="find"' in h
        return re.search(r'data-wd-fline data-wf-fold="(\w+)"', h).group(1)
    assert fold() == fold(q="  ") == "closed"
    assert fold(q="대화") == fold(asked=True) == "open"


def test_no_fold_without_a_filter_box():
    for h in (fv.toolbar("chains"), fv.toolbar("turn", find=False)):
        assert "data-wf-fold=" not in h


def test_phone_acts_open_the_filter_and_the_layout_menu():
    """걷은 두 단추의 길은 ＋ 「이 화면」이다(이슈 #20645) — 칸마다 대신 누를 요소가 도구 줄에 있고, 없는 쪽에는 칸도 없다."""
    acts = fv.view_acts("turn", "")
    assert ui.FIND_ACT in acts and fv.LAYOUT_ACT in acts
    h = fv.toolbar("turn", layout_btn=fv.layout_button("TOK", "state"))
    assert all(f'data-pact="{a[3]}"' in h for a in (ui.FIND_ACT, fv.LAYOUT_ACT))
    for got in (fv.view_acts("made", ""), fv.view_acts("turn", "", tab="mine"), fv.view_acts("turn", "", tab="done")):
        assert ui.FIND_ACT in got and fv.LAYOUT_ACT not in got
    assert not {ui.FIND_ACT, fv.LAYOUT_ACT} & set(fv.view_acts("turn", "", tools=False))


def test_filter_fold_css_is_phone_only_and_the_desktop_box_is_narrower():
    css = (WD / "web" / "shell.css").read_text(encoding="utf-8")
    own = css[css.index("/* 필터 접기"):]
    phone = media_block(own, "@media (max-width:1179px) and (pointer:coarse){")
    shell = "body:not(.nochrome,.slot) .wf-bar"       # 하단 「검색」도 「이 화면」도 없는 문서에서는 접지 않는다
    assert shell + ">.fbox-line[data-wf-fold=closed]{display:none}" in phone
    assert shell + ">.wf-lay>summary[data-pc]{display:none}" in phone
    assert shell + ":has(>.fbox-line[data-wf-fold=closed]){min-height:0;margin:0}" in phone
    desk = media_block(own, "@media (pointer:fine) and (min-width:1180px){")
    assert ".wf-bar>.fbox-line>.fbox{flex:0 1 320px}" in desk
    assert ".fbox-line>.fbox{flex:0 1 480px}" in css          # 다른 화면이 쓰는 공용 규칙은 그대로다
    # 스크립트가 없으면 줄이 늘 선다
    noscript = fv.toolbar("turn")[fv.toolbar("turn").index("<noscript>"):]
    assert shell + ">.fbox-line[data-wf-fold]{display:flex}" in noscript


def test_wait_human_and_age_stand_before_notes_and_chain_parts():
    """폰 390px 꼬리는 한 줄로 잘린다 — 「사람 몫 · N일째」가 덧말(「제목은 …」)·처음 이슈·남겨 둠 뒤에 서면 넘침에 가려졌다(이슈 #20421
    독립 확인 1회차 3번, #2008). 대기 칸 차례 자체라 꼬리 맨 앞에 선다."""
    row = {"iid": 2008, "lead": "wait", "bucket": "wait", "why": "제목은 EdgeSquare", "note": ["조용함 3분"], "dg": "tidy",
           "age": 21, "work": _work(2004, left=[2008])}
    assert _tv(row)[:3] == ["human", "age", "why"]


def test_wait_human_and_age_stand_before_repo_note():
    """정리 칸 글(「제목은 X」, `repo_note`)은 `_cells` 가 값 앞에 끼운다 — 대기 행은 「사람 몫 · N일째」 뒤에 서야 폰 한 줄 꼬리에서
    가려지지 않는다(이슈 #20421 독립 확인 1회차, #2008)."""
    row = {"iid": 2008, "lead": "wait", "bucket": "wait", "dg": "tidy", "age": 21, "repo_note": "제목은 EdgeSquare"}
    assert [c["k"] for c in fv._cells(row)][:3] == ["human", "age", "repo"]
    other = {"iid": 1, "lead": "run", "bucket": "run", "repo_note": "제목은 EdgeSquare", "why": "일하는 중"}
    assert [c["k"] for c in fv._cells(other)][0] == "repo"          # 대기 밖은 그대로 맨 앞


def test_cost_cell_shows_rounds_sum_cost_and_sum_time():
    """꼬리 끝 칸은 「3회차 · 합 $80.7 · 합 5시간」 꼴이다(이슈 #20485 5-1). 회차가 하나면 회차 수도 「합」도 없고, 풀이는 title 로 붙는다."""
    s = _sess("work", "working")
    s.update(cost="합 $80.7", run="합 5시간째", rounds=3, cost_tip="3회차 합 · 이번 회차 $1.8 · 시간을 모르는 회차 1개는 빠졌다")
    r = _row(sess=s)
    assert (r["rounds"], r["cost_tip"]) == (3, s["cost_tip"])
    assert fv._cost(r) == ('<span class="wf-cost" title="3회차 합 · 이번 회차 $1.8 · 시간을 모르는 회차 1개는 빠졌다">'
                           '3회차 · 합 $80.7 · 합 5시간째</span>')
    one = _sess("work", "working")
    one.update(cost="$1.8", run="1시간째")
    assert fv._cost(_row(sess=one)) == '<span class="wf-cost">$1.8 · 1시간째</span>'
    assert fv._cost(_row(sess=_sess("work", "working"))) == ""


def test_more_menu_name_is_the_dictionary_head_on_both_pages():
    """단추 규칙 #20278 어긋남 32 — 이슈·일정 도구줄 ⋯ 의 aria-label 과 툴팁 머리가 사전 이름 「더 보기 — 보기」다."""
    import plan
    assert plan.MORE_NAME == fv.MORE_NAME == "더 보기 — 보기"
    h = fv.toolbar("turn")
    assert f'aria-label="{fv.MORE_NAME}"' in h and f'data-tip="{fv.MORE_NAME} · ' in h
    g = plan.view_bar(plan.GANTT, (), scan=False, keep="", cap="")
    assert f'aria-label="{plan.MORE_NAME}"' in g and f'data-tip="{plan.MORE_NAME} · ' in g


def test_next_issue_buttons_use_skip_next_not_arrow_right_alt():
    """이슈 #20279 판 2 어긋남 34 — 「다음으로」는 `skip_next`(`arrow_right_alt` 는 「그리로 가기」 몫)."""
    import issues
    for mod in (fv, issues):
        src = open(mod.__file__, encoding="utf-8").read()
        hits = [ln for ln in src.splitlines() if "다음으로" in ln and "ui.icon(" in ln]
        assert hits and all("skip_next" in ln and "arrow_right_alt" not in ln for ln in hits), (mod.__name__, hits)
