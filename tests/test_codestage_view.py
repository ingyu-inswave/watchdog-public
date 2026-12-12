"""끝남 뒤 단계 그림 조각(이슈 #2415 작업 4) — `codestage_view` 의 아이콘·꼬리·띠·시트 몸통·다음 걸음 줄과 `cd-` CSS.

판정은 `codestage` 가 한다 — 여기서는 그 판정 dict 를 손으로(또는 `codestage.judge` 로) 만들어 HTML 꼴만 잰다."""
import os
import re
from datetime import datetime

import codestage as cs
import codestage_view as cv
import icon_scan

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
NOW = datetime(2026, 12, 5, 21, 18)          # 토요일

LABELS = {"watchdog": "관제소", "edge": "EdgeSquare", "claude": "claude-home"}
STEPS = {"watchdog": ("머지 게이트", "배포", "배포 확인"), "edge": ("머지 게이트", "배치 게이트", "push"),
         "claude": ("머지 게이트", "push")}
ICONS = {"ok": "check_circle", "run": "progress_activity", "wait": "schedule", "me": "priority_high",
         "fail": "warning", "none": "remove"}


def _rf(key, **over):
    rf = {"key": key, "label": LABELS[key], "base": "main", "steps": STEPS[key], "push_how": "",
          "err": "", "landed": {}, "pre": frozenset(),
          "deploy": {"running": False, "pending": False, "logs": {}} if key == "watchdog" else None,
          "gate": None, "push_next": "", "progress": {}}
    rf.update(over)
    return rf


def _req(id, iid, repo, state, sha="", updated="2026-12-05T21:08:00", detail=None):
    if detail is None:
        detail = f"{sha} 머지 완료" if state == "merged" and sha else ""
    return {"id": id, "issue_id": iid, "repo": repo, "branch": "b", "base": "main", "state": state,
            "detail": detail, "created": "2026-12-05T20:00:00", "updated": updated}


def _edge_wait(rid=2114, iid=2401, sha="eeeeee1"):
    gate = {"name": "배치 게이트", "cover": {}, "running_since": "", "last_start": "",
            "next": "2026-12-07T06:20:00", "repair_next": ""}
    rf = _rf("edge", pre=frozenset({sha}), gate=gate, push_next="2026-12-07T07:00:00")
    return cs.judge(_req(rid, iid, "edge", "merged", sha), rf, NOW)


def _edge_gate_fail(rid=2114, iid=2401, sha="eeeeee1"):
    gate = {"name": "배치 게이트", "running_since": "", "last_start": "", "next": "",
            "repair_next": "2026-12-07T08:20:00",
            "cover": {sha: {"start": "2026-12-04T17:20:02", "finish": "2026-12-04T18:00:36", "ok": False,
                            "failed_lanes": ["it-vendor"]}}}
    rf = _rf("edge", pre=frozenset({sha}), gate=gate)
    return cs.judge(_req(rid, iid, "edge", "merged", sha), rf, NOW)


def _icon_names(html):
    return re.findall(r'<span class="msr[^"]*" aria-hidden="true">([a-z_]+)</span>', html)


# ── 아이콘·낱말·꼬리 ──

def test_state_icons_are_literal_and_owned():
    owned = set(open(os.path.join(ROOT, "assets", "msr-icons.txt"), encoding="utf-8").read().split())
    scanned = icon_scan.scan_sources(ROOT, personal_root=None)
    for k, name in ICONS.items():
        html = cv.state_icon(k)
        assert html.startswith(f'<span class="nw-ic st-{cs.TONE[k]}">'), html
        assert _icon_names(html) == [name]
        assert name in owned
        assert "codestage_view.py" in scanned.get(name, set()), name     # 글자로 불러 재생성 입력에 든다


def test_word_html():
    assert cv.word_html("fail", "머지 실패") == '<span class="nw-k st-bad">머지 실패</span>'
    assert cv.word_html("ok", "<b>") == '<span class="nw-k st-ok">&lt;b&gt;</span>'


def test_tail_html_word_colored():
    st = cs.issue_stage({"state": "done", "end_kind": "완료", "done_at": ""}, [_req(2114, 2401, "edge", "merged", "eeeeee1")],
                        {"edge": _rf("edge", pre=frozenset({"eeeeee1"}),
                                     gate={"name": "배치 게이트", "cover": {}, "running_since": "", "last_start": "",
                                           "next": "2026-12-07T06:20:00", "repair_next": ""},
                                     push_next="2026-12-07T07:00:00")}, NOW)
    assert cv.tail_html(st) == ('<span class="nw-k st-mute">배치 게이트 대기</span> · '
                                'EdgeSquare 월 07:00 push 예정(시험 06:20) · 주말 쉼')
    assert cv.tail_html({"k": "ok", "word": "코드 변경 없음", "det": ""}) == \
        '<span class="nw-k st-ok">코드 변경 없음</span>'


# ── 띠(폰만) ──

def test_band_cells():
    it = _edge_wait()
    assert it["done"] == 1 and it["n"] == 3
    assert cv.band_html(it) == ('<span class="cd-band" aria-hidden="true">'
                                '<i class="d"></i><i class=""></i><i></i></span>')
    assert '<i class="d"></i><i class="f"></i><i></i>' in cv.band_html(_edge_gate_fail())
    ok = cs.judge(_req(1, 1, "claude", "merged", "ccccccc1"), _rf("claude", landed={"ccccccc1": "2026-12-05T18:44:02"}), NOW)
    assert ok["k"] == "ok" and cv.band_html(ok) == ""
    assert cv.band_html(None) == ""
    running = cs.judge(_req(7, 1, "watchdog", "running"), _rf("watchdog"), NOW)
    assert '<i class="r"></i><i></i><i></i>' in cv.band_html(running)
    waiting = cs.judge(_req(8, 1, "watchdog", "waiting"), _rf("watchdog"), NOW)
    assert '<i class="m"></i><i></i><i></i>' in cv.band_html(waiting)


def test_band_absent_for_unknown():
    """단계 모름은 칸을 못 채운다 — 빈 칸 셋이 「기다림」처럼 읽히지 않게 띠를 안 그린다."""
    it = cs.judge(_req(9, 1, "watchdog", "merged", detail="타임아웃 …"), _rf("watchdog"), NOW)
    assert it["k"] == "none" and cv.band_html(it) == ""


# ── 단계 목록 ──

def test_pipe_html_head_steps_and_times():
    it = _edge_wait()
    h = cv.pipe_html(it, NOW)
    assert h.startswith('<div class="cd-pipe"><div class="cd-pipe-h">')
    assert 'EdgeSquare · <span class="nw-k st-mute">배치 게이트 대기</span>' in h
    assert '<span class="cd-end">끝 단계 push</span>' in h
    assert h.count('<div class="cd-step">') == 3
    assert '<span class="nm">머지 게이트</span>' in h and '<span class="nm">push</span>' in h
    assert '<span class="num">21:08</span>' in h              # 머지 시각(오늘)
    ok = cs.judge(_req(1, 1, "claude", "merged", "ccccccc1", updated="2026-12-04T18:40:00"),
                  _rf("claude", landed={"ccccccc1": "2026-12-04T18:44:02"}), NOW)
    h2 = cv.pipe_html(ok, NOW, head="마지막 착지 · 큐 1(#1)")
    assert '<span class="cd-end">push 까지 끝남</span>' in h2
    assert "마지막 착지 · 큐 1(#1)" in h2
    assert '<span class="num">12-04(금) 18:44</span>' in h2   # 시트 시각 칸은 긴 꼴


def test_pipe_html_escapes():
    it = cs.judge(_req(5, 1, "watchdog", "failed", detail="<script>"), _rf("watchdog"), NOW)
    h = cv.pipe_html(it, NOW)
    assert "<script>" not in h and "&lt;script&gt;" in h


# ── 다음 걸음 줄 ──

def test_fix_lines_per_kind():
    merge = cs.judge(_req(2191, 1, "watchdog", "failed", detail="게이트 종료코드 1"), _rf("watchdog"), NOW)
    h = cv.fix_lines([merge], NOW)
    assert 'href="/merge/2191/gate"' in h and "게이트 로그 — 큐 2191" in h
    assert 'href="/merge#lane-watchdog"' in h and "머지 큐 관제소 줄 — 다시 올리기는 거기서" in h
    gate = _edge_gate_fail()
    hg = cv.fix_lines([gate], NOW)
    assert 'href="/settings#merge-edge"' in hg and "머지 큐 설정 지난 실행 — 자동 수리 12-07(월) 08:20" in hg
    assert "머지 큐 EdgeSquare 줄 — 지금 push 는 거기서" in hg
    dep = cs.judge(_req(3, 2403, "watchdog", "merged", "aaaaaa1"),
                   _rf("watchdog", pre=frozenset({"aaaaaa1"}), deploy={"running": False, "pending": True, "logs": {}}), NOW)
    hd = cv.fix_lines([dep], NOW)
    assert 'href="/issues/2403"' in hd and "배포 기록 — 마지막 줄" in hd
    assert "머지 큐 관제소 줄 — 손 배포 명령과 다시 배포" in hd
    for h_ in (h, hg, hd):
        assert "<button" not in h_ and "<form" not in h_
        assert h_.count('<a class="mi" ') == 2


def test_rolled_back_stage_does_not_offer_a_hand_deploy():
    """같은 코드를 손으로 배포하면 또 되돌아간다."""
    logs = {2403: [("2026-12-05T21:08:30", "[배포 되돌림] watchdog — rc=5 · 되돌림: / — 직전 배포로 돌려놓았다")]}
    it = cs.judge(_req(3, 2403, "watchdog", "merged", "aaaaaa1"), _rf("watchdog", pre=frozenset({"aaaaaa1"}), deploy={
        "running": False, "pending": True, "bad": True, "logs": logs}), NOW)
    h = cv.fix_lines([it], NOW)
    assert 'href="/issues/2403"' in h and "배포 기록 — 마지막 줄" in h and h.count('<a class="mi" ') == 1


def test_fix_lines_waiting_running_and_push_wait():
    w = cs.judge(_req(4, 1, "claude", "waiting"), _rf("claude"), NOW)
    assert "머지 큐 claude-home 줄 — 승인은 거기서" in cv.fix_lines([w], NOW)
    r = cs.judge(_req(7, 1, "watchdog", "running"), _rf("watchdog"), NOW)
    hr = cv.fix_lines([r], NOW)
    assert "게이트 로그 — 큐 7" in hr and 'href="/merge/7/gate"' in hr
    hp = cv.fix_lines([_edge_wait()], NOW)
    assert "머지 큐 EdgeSquare 줄 — 지금 push 는 거기서" in hp
    ok = cs.judge(_req(1, 1, "claude", "merged", "ccccccc1"), _rf("claude", landed={"ccccccc1": "2026-12-05T18:44:02"}), NOW)
    assert cv.fix_lines([ok], NOW) == ""
    # 같은 줄은 한 번만
    assert cv.fix_lines([_edge_wait(1, 1, "eeeeee1"), _edge_wait(2, 2, "eeeeee2")], NOW).count("지금 push 는 거기서") == 1


# ── 시트 덧줄 몸통 ──

def test_issue_info_order():
    st = cs.issue_stage({"state": "done", "end_kind": "완료", "done_at": "2026-12-05T18:19:00"},
                        [_req(2114, 2401, "edge", "merged", "eeeeee1")],
                        {"edge": _rf("edge", pre=frozenset({"eeeeee1"}),
                                     gate={"name": "배치 게이트", "cover": {}, "running_since": "", "last_start": "",
                                           "next": "2026-12-07T06:20:00", "repair_next": ""},
                                     push_next="2026-12-07T07:00:00")}, NOW)
    meta = {"state": "done", "end_kind": "완료", "done_at": "2026-12-05T18:19:00"}
    h = cv.issue_info(st, meta, NOW, events=[("2026-12-05T18:30:00", "merge"), ("2026-12-05T18:18:00", "report"),
                                             ("2026-12-05T18:19:00", "close")])
    assert h.startswith('<p class="cd-sub">코드: 배치 게이트 대기 · 이슈: 18:19 닫힘(완료)</p>')
    assert h.index('class="cd-pipe"') < h.index('class="cd-evs"')
    assert '<p class="cd-evs">오늘 리포트 18:18 · 닫힘 18:19 · 머지 18:30</p>' in h
    assert "cd-note" not in h


def test_issue_info_no_requests_and_open_issue():
    st = cs.issue_stage({"state": "done", "end_kind": "인계", "done_at": "2026-12-04T10:00:00"}, [], {}, NOW,
                        handoff="#2403")
    h = cv.issue_info(st, {"state": "done", "end_kind": "인계", "done_at": "2026-12-04T10:00:00"}, NOW)
    assert h.startswith('<p class="cd-sub">코드: #2403 으로 넘김 · 이슈: 금 10:00 닫힘(인계)</p>')
    assert '<p class="cd-note">#2403 으로 넘김 — 코드는 그 이슈에서 착지. 이 이슈에는 머지 요청이 없다.</p>' in h
    assert "cd-pipe" not in h and "cd-evs" not in h
    op = cs.issue_stage({"state": "open", "end_kind": "", "done_at": ""}, [], {}, NOW)
    assert "이슈: 진행 중" in cv.issue_info(op, {"state": "open"}, NOW)


# ── 저장소 시트 몸통 ──

def test_repo_info_lists_notyet():
    gate = {"name": "배치 게이트", "cover": {}, "running_since": "", "last_start": "",
            "next": "2026-12-07T06:20:00", "repair_next": ""}
    rf = _rf("edge", pre=frozenset({"eeeeee1", "eeeeee2"}), gate=gate, push_next="2026-12-07T07:00:00")
    reqs = [_req(2110, 2390, "edge", "merged", "eeeeee1", updated="2026-12-04T09:00:00"),
            _req(2114, 2401, "edge", "merged", "eeeeee2")]
    rs = cs.repo_stage(rf, reqs, NOW, lambda r: False)
    h = cv.repo_info(rs, NOW, titles={2401: "끝남 뒤 단계", 2390: "<옛 일>"})
    assert h.startswith('<p class="cd-note">쓸 수 있다 = 머지 게이트, 배치 게이트, push 를 모두 지남(끝 단계 push)</p>')
    assert "다음 단계" in h
    assert "끝 단계 전 머지 2건" in h and '<span class="cd-end">7일 안</span>' in h
    assert h.index("큐 2114") < h.index("큐 2110")
    assert "#2401 끝남 뒤 단계" in h and "#2390 &lt;옛 일&gt;" in h
    assert "큐 2110 · 금 09:00 머지 · 배치 게이트 대기" in h
    # 다음 단계 pipe 는 머지 게이트 줄을 뺀다
    nxt = h.split("다음 단계", 1)[1].split('<div class="cd-pipe">', 1)[0]
    assert '<span class="nm">머지 게이트</span>' not in nxt and '<span class="nm">배치 게이트</span>' in nxt


def test_repo_info_last_landing_and_running():
    rf = _rf("claude", landed={"ccccccc1": "2026-12-05T18:44:02"}, progress={9: {"stage": "test", "idx": 2, "total": 5,
                                                                           "start_hm": "21:00", "remote": False}})
    reqs = [_req(2192, 2403, "claude", "merged", "ccccccc1"), _req(9, 2405, "claude", "running")]
    rs = cs.repo_stage(rf, reqs, NOW, lambda r: False)
    h = cv.repo_info(rs, NOW)
    assert "끝 단계 전 머지" not in h
    assert "마지막 착지 · 큐 2192(#2403)" in h
    assert "머지 게이트 · #2405" in h


# ── CSS ──

def test_css_tokens_only():
    css = open(os.path.join(ROOT, "web", "shell.css"), encoding="utf-8").read()
    lines = [ln for ln in css.splitlines() if ".cd-" in ln]
    assert lines, "cd- 규칙이 없다"
    for ln in lines:
        assert not re.search(r"#[0-9a-fA-F]{3,8}\b", ln), ln
    assert re.search(r"@media \(min-width:1180px\)\{\.cd-band\{display:none\}\}", css)
    for cls in (".cd-band", ".cd-sub", ".cd-note", ".cd-evs", ".cd-pipe", ".cd-pipe-h", ".cd-step", ".cd-end"):
        assert cls in css, cls
