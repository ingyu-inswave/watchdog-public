"""대화 면 statusline 값 줄(이슈 #2301) — `statusline-command.sh` 가 남긴 입력 JSON 을 읽어(`statusline_of`) 모델 줄
자리(`.sc-subx`)에 한 줄로 그린다(`_statusline_html`). 파일 자리는 conftest 가 `WATCHDOG_STATUSLINE_DIR` 로 tmp 에 둔다."""
import json
import os
import time

import sessionchat
import talkview
import talk_data as tk
import tracker

SID = "0a1b2c3d-1111-4222-8333-944455556666"
FULL = {"model": {"display_name": "Opus 5.5"}, "effort": {"level": "high"},
        "context_window": {"used_percentage": 42.4},
        "rate_limits": {"five_hour": {"used_percentage": 55, "resets_at": 1_000_000 + 2 * 3600 + 15 * 60},
                        "seven_day": {"used_percentage": 93.6, "resets_at": 1_000_000 + 3 * 86400 + 4 * 3600}},
        "cost": {"total_lines_added": 120, "total_lines_removed": 8}}


def _put(obj, sid=SID, raw=None):
    d = os.environ["WATCHDOG_STATUSLINE_DIR"]
    os.makedirs(d, exist_ok=True)
    with open(os.path.join(d, sessionchat.STATUSLINE_NAME.format(sid=sid)), "w", encoding="utf-8") as f:
        f.write(raw if raw is not None else json.dumps(obj))


def test_reads_the_file_and_none_without_it():
    assert sessionchat.statusline_of(SID) is None
    _put(FULL)
    assert sessionchat.statusline_of(SID)["model"]["display_name"] == "Opus 5.5"
    _put(FULL, sid="not-a-session")                                      # 파일이 있어도 sid 꼴이 아니면 안 읽는다
    assert sessionchat.statusline_of("not-a-session") is None


def test_a_file_written_for_another_session_is_not_this_sessions():
    _put(dict(FULL, session_id="ffffffff-1111-4222-8333-944455556666"))   # env 로 물러난 남의 세션이 덮었다
    assert sessionchat.statusline_of(SID) is None
    _put(dict(FULL, session_id=SID))
    assert sessionchat.statusline_of(SID)["session_id"] == SID


def test_torn_write_keeps_the_last_good_value_and_a_removed_file_drops_it():
    _put(FULL)
    assert sessionchat.statusline_of(SID)
    _put(None, raw='{"model": {"display_na')                           # 스크립트가 덮어쓰는 도중
    assert sessionchat.statusline_of(SID) == FULL
    os.remove(os.path.join(os.environ["WATCHDOG_STATUSLINE_DIR"], sessionchat.STATUSLINE_NAME.format(sid=SID)))
    assert sessionchat.statusline_of(SID) is None
    _put(None, raw="{broken")
    assert sessionchat.statusline_of(SID) is None                       # 지난 값이 없으면 None


def test_line_has_model_effort_three_rates_with_terminal_tones_and_lines():
    h = sessionchat._statusline_html(FULL)
    at5 = time.strftime("%m-%d %H:%M", time.localtime(1_000_000 + 2 * 3600 + 15 * 60))
    at7 = time.strftime("%m-%d %H:%M", time.localtime(1_000_000 + 3 * 86400 + 4 * 3600))
    assert h == ('<div class="sc-sl"><span class="sl-m">Opus 5.5 high</span>'
                 '<span class="sl-u ok">컨텍스트 42%</span>'                    # 50 미만 초록, 리셋 없음 → 툴팁 없음
                 f'<span class="sl-u warn" title="5시간 한도 — {at5} 에 풀린다">5시간 55%</span>'
                 f'<span class="sl-u bad" title="7일 한도 — {at7} 에 풀린다">7일 94%</span>'
                 '<span class="sl-ln"><span class="sl-a">+120</span> <span class="sl-r">−8</span></span></div>')
    assert "남음" not in h                                                # 그린 뒤 굳어 낡는 글은 안 싣는다


def test_missing_fields_are_skipped_and_nothing_gives_empty():
    assert sessionchat._statusline_html(None) == "" and sessionchat._statusline_html({}) == ""
    assert sessionchat._statusline_html({"cost": {"total_lines_added": 0, "total_lines_removed": 0}}) == ""
    h = sessionchat._statusline_html({"effort": "low", "context_window": {"used_percentage": "x"}})
    assert h == '<div class="sc-sl"><span class="sl-m">low</span></div>'
    assert sessionchat._statusline_html({"model": {"display_name": "<b>&"}}) == \
        '<div class="sc-sl"><span class="sl-m">&lt;b&gt;&amp;</span></div>'


def test_odd_numbers_do_not_break_the_render():
    """NaN·무한대는 Python json 이 받아 준다 — 그 칸은 숫자가 아니고, 범위 밖 시각은 줄을 걷는다(조각 전체를 안 깬다)."""
    h = sessionchat._statusline_html({"context_window": {"used_percentage": float("nan")},
                                      "cost": {"total_lines_added": float("inf"), "total_lines_removed": 2}})
    assert h == '<div class="sc-sl"><span class="sl-ln"><span class="sl-a">+0</span> <span class="sl-r">−2</span></span></div>'
    assert sessionchat._statusline_html({"rate_limits": {"five_hour": {"used_percentage": 1, "resets_at": 1e20}}}) == ""


def test_old_panel_fragment_carries_the_line_in_the_sub_slot(tmp_path, monkeypatch):
    """옛 패널 조각(`render_fragment`)도 같은 자리에 싣는다 — 종료됨이면 안 싣는다."""
    import sessionchat_data as sd
    import transcript_data as td
    d = tmp_path / "projects" / "-home-x"
    d.mkdir(parents=True)
    (d / f"{sd.SID}.jsonl").write_text(td.lines([td.answer("x")]))     # 기록이 있어야 산 행 없음이 종료됨이다
    monkeypatch.setenv("WATCHDOG_CLAUDE_PROJECTS", str(tmp_path / "projects"))
    conn = tracker.connect()
    iid = sd.issue_with_session(conn)
    _put(FULL, sid=sd.SID)

    def sub(reg):
        code, html = sessionchat.render_fragment(conn, iid, sd.SID, token="t", agents=sd.live(status="idle"),
                                                 registry=reg, now=sd.NOW)
        assert code == 200
        return html[html.index('class="sc-subx"'):]
    assert '<div class="sc-sl">' in sub([sd.reg(status="idle")])
    gone = sub([])                                                       # 등록부에 산 행 없음 → 종료됨
    assert '<div class="sc-sl">' not in gone and "세션이 끝났다 — 마지막 값" in gone     # 까닭 줄(이슈 #20252)


def test_both_stamps_move_with_shown_values_but_not_with_the_wall_clock(tmp_path, monkeypatch):
    """턴 끝 뒤 늦게 덮어쓴 값도 그려지게 도장이 보이는 값을 싣는다 — 벽시계로 느는 칸은 도장을 안 움직인다."""
    import sessionchat_data as sd
    monkeypatch.setenv("WATCHDOG_CLAUDE_PROJECTS", str(tmp_path / "projects"))
    conn = tracker.connect()
    iid = sd.issue_with_session(conn)
    memo, reg = {}, [sd.reg(status="idle")]

    def both():
        return (sessionchat.fragment_stamp(conn, iid, sd.SID, path=None, sids=[sd.SID], reg=reg),
                talkview.flow_stamp(conn, iid, sid=sd.SID, frm="", before="", session="", registry=reg,
                                    agents=sd.live(status="idle"), memo=memo))
    a = both()
    _put(dict(FULL, cost=dict(FULL["cost"], total_duration_ms=1000)), sid=sd.SID)
    b = both()
    assert b[0] != a[0] and b[1] != a[1]
    _put(dict(FULL, cost=dict(FULL["cost"], total_duration_ms=4000)), sid=sd.SID)
    assert both() == b
    _put(dict(FULL, context_window={"used_percentage": 45}), sid=sd.SID)
    c = both()
    assert c[0] != b[0] and c[1] != b[1]


def _view(kind="idle"):
    return {"nl": {"kind": kind, "tool": None}, "prow": None, "late": None, "rows": [],
            "chats": [], "path": None, "pairs": [], "reg_rows": [], "mine_reg": {}}


def _dock(view):
    conn = tracker.connect()
    iid = tracker.create(conn, "statusline", size="S")
    th = {"n": 1, "seam": "launch", "sid8": SID[:8], "sid": SID, "at": tk.loc(60), "ms": tk.ms(60),
          "row": {"tmux": "#9 1회", "model": "opus", "id": 1}, "from_n": 0, "batch": False, "only": True}
    h = talkview.render_dock_pieces(conn, view, iid=iid, threads=[th], recv=SID, lock="", relay=None, now=tk.T0,
                                    keys=sessionchat._Keys())
    return h[h.index('class="sc-subx"'):h.index('class="sc-sheetx"')]


def test_talk_dock_carries_the_line_in_the_sub_slot(monkeypatch):
    _put(FULL)
    sub = _dock(_view("busy"))
    assert '<div class="sc-sl">' in sub and "컨텍스트 42%" in sub


def test_talk_dock_says_why_for_a_gone_session_or_no_file():
    """값이 안 서는 까닭을 한 줄로 말한다(이슈 #20252) — 줄이 통째로 비면 끝난 세션·파일 없음·고장이 똑같이 보였다."""
    sub = _dock(_view("idle"))                                # 파일 없음(다른 머신 세션)
    assert '<div class="sc-sl off">' in sub and sessionchat.SL_NOFILE in sub and "sl-u" not in sub
    sub = _dock(_view("gone"))                                # 끝났고 파일도 없다
    assert "세션이 끝났다 — 남은 값이 없다" in sub
    _put(FULL)
    os.utime(os.path.join(os.environ["WATCHDOG_STATUSLINE_DIR"], sessionchat.STATUSLINE_NAME.format(sid=SID)),
             (1_000_000, 1_000_000))
    sub = _dock(_view("gone"))
    at = time.strftime("%m-%d %H:%M", time.localtime(1_000_000))
    assert f"세션이 끝났다 — 마지막 값 {at}" in sub
    # 지난 값은 흐린 글(`.sl-o`)로만 — 산 값 칸(`.sl-u`)과 「모델 바꾸기」 단추는 서지 않는다(폰 머리 「컨텍스트 N%」가 안 읽는다)
    assert '<span class="sl-o">컨텍스트 42%</span>' in sub and "sl-u" not in sub and 'data-act="model"' not in sub


def test_statusline_line_keeps_the_live_line_and_drops_broken_values():
    _put(FULL)
    assert sessionchat.statusline_line(SID, True) == sessionchat._statusline_html(FULL)
    _put({"cost": {"total_lines_added": 0}})                  # 파일은 있는데 보일 값이 없다 → 지금처럼 걷는다
    assert sessionchat.statusline_line(SID, True) == ""
    assert sessionchat.statusline_line("", False) == "" and sessionchat.statusline_line("", True) == ""
