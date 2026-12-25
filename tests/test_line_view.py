"""「무거운 시험 줄」 블록 그리기와 머지 큐에 싣기(이슈 #2669 작업 3).

장면은 `tests/fixtures/heavy_line_scenes.json` 의 여덟이다(시안의 장면에서 제목만 바꿨다 — 공개본에는 `specs/` 가 없다) — `linestate` 가 내는 `line` 꼴로 옮겨 쓴다. 요청 번호는 그때의
진짜 것이고, 여기서는 글을 새로 짓지 않고 `linewords` 가 내는 것이 블록에 그대로 서는지를 본다."""
import datetime as dt
import json
import os
import re
import time

import pytest

import line_view
import linestate
import linewords
import merge_band as mb
import merge_queue
import tracker
import ui

HERE = os.path.dirname(os.path.abspath(__file__))
with open(os.path.join(HERE, "fixtures", "heavy_line_scenes.json"),
          encoding="utf-8") as f:
    DATA = json.load(f)
SCENES = ["busy", "bundle_wait", "called", "join", "hot", "stuck", "one", "empty"]
NOW = time.mktime(time.strptime(DATA["now"], "%Y-%m-%dT%H:%M:%S"))
LABEL = {"edge": "EdgeSquare", "watchdog": "관제소", "claude": "claude-home"}
SPEED = {tuple(k.split("@")): v for k, v in DATA["speed_min"].items()}


@pytest.fixture
def conn():
    c = tracker.connect()
    yield c
    c.close()


@pytest.fixture(autouse=True)
def fresh_last_ok(monkeypatch):
    monkeypatch.setitem(linestate.LAST_OK, "at", 0.0)


def _cands(w, board):
    """자리의 선언(tower·remote) — 장면 자료에는 없어 시안(`core.js` `seat`)처럼 종류로 되짚는다."""
    if w["repo"] == "edge" and (w["caller"] == "merge" or w["label"] == "batch-gate"):
        tower, remote = False, True
    elif w["caller"] == "merge":
        tower, remote = True, False
    else:
        tower, remote = True, True
    return [p["name"] for p in board if (tower if p["ssh"] == "local" else remote)]


def _row(w, board, *, running, i=0):
    reqs = [{"id": q["id"], "issue_id": q["issue_id"], "title": q["title"]} for q in w.get("requests", [])]
    ids = [q["issue_id"] for q in reqs] or ([w["issue_id"]] if w["issue_id"] is not None else [])
    called = running and w.get("called_sec") is not None
    return {"id": w["id"], "key": f"ln-mq{reqs[0]['id']}" if reqs else f"ln-{w['id']}", "cls": w["caller"], "repo": w["repo"],
            "repo_label": LABEL[w["repo"]], "kind": w["kind"], "label": w["label"], "waiter": w["waiter"], "sha": "0123456789abcdef",
            "issue_ids": ids, "reqs": reqs, "title": w["issue_title"], "pc": w.get("pc") or "",
            "state": ("called" if called else "run") if running else "", "came": NOW - w["came_min"] * 60,
            "called": NOW - (w.get("called_sec") or 0), "started": NOW - (w.get("ran_min") or 0) * 60 if running and not called else 0.0,
            "riders": w.get("riders") or 0, "no": 0 if running else i + 1, "can": w.get("can", []), "same": "",
            "cands": _cands(w, board), "here_only": w["label"].endswith("타워 몫"), "refused": {}, "fallback": False, "alone": False, "late": False, "ride": 0}


def line_of(name, *, on=True):
    s = DATA["scenes"][name]
    board = [{**p, "last_ok_at": 0} for p in s["board"]]
    waiting = [_row(w, board, running=False, i=i) for i, w in enumerate(s["waiting"])]
    mates = [r for r in waiting if r["cls"] == "merge" and r["repo"] == "edge"]
    for k, r in enumerate(mates):
        if 0 < k < 4:
            r["ride"] = mates[0]["no"]
    if not on:
        for r in waiting:
            r.update(no=0, pc=(r["cands"] or [""])[0])
    return {"on": on, "now": NOW, "halted": 0, "pcs": board, "hot_wait": 1200, "bundle": 4, "skip_ahead": True,
            "after_merge": "came", "speed": dict(SPEED), "stuck": waiting[0]["id"] if name == "stuck" else None,
            "running": [_row(w, board, running=True) for w in s["running"]], "waiting": waiting}


def block(line, **kw):
    return line_view.block_html(line, now=NOW, **kw)


def text(h):
    return re.sub(r"\s+", " ", re.sub(r"<template.*?</template>|<[^>]+>", " ", h, flags=re.S)).strip()


def head_of(h):
    return re.search(r'<span class="n num">(.*?)</span>', h).group(1)


_WAIT_ROW = re.compile(r'<div class="(mq-item[^"]*)" id="([^"]+)"[^>]*? data-at="\d+"')


def rows_of(h):
    return {key: cls.split() for cls, key in _WAIT_ROW.findall(h)}


def more_of(h, cap):
    m = re.search(rf'<button type="button" class="ln-more m{cap}".*?</button>', h, re.S)
    return m.group(0) if m else ""


# ── 접기와 수(Review Focus 2) ───────────────────────────────────────────────────

@pytest.mark.parametrize("scene", SCENES)
@pytest.mark.parametrize("only", ["", "edge"])
@pytest.mark.parametrize("mine", [0, 2636, 2653])
def test_head_count_equals_rows_plus_more(scene, only, mine):
    L = line_of(scene)
    h = block(L, only=only, mine=mine)
    mine_scope = {r["key"] for r in L["waiting"] if not only or r["repo"] == only}
    counted = re.search(r"기다림 (\d+)", head_of(h))
    total = int(counted.group(1)) if counted else 0
    assert total == len(mine_scope)
    rows = rows_of(h)
    assert mine_scope <= set(rows), "접힌 행도 문서에는 있다"
    for cap in (3, 8):
        shown = sum(1 for k in mine_scope if f"top{cap}" in rows[k] or "is-mine" in rows[k])
        more = re.search(r"(\d+)건 더", more_of(h, cap))
        assert shown + (int(more.group(1)) if more else 0) == total, (cap, head_of(h))
        assert not more or int(more.group(1)) > 1, "하나만 남으면 접지 않는다"


def test_folded_line_names_numbers():
    more3 = more_of(block(line_of("busy")), 3)
    assert "4건 더" in more3 and "6</b> #2636" in more3
    assert 'data-mpkeep="ln-more3"' in more3 and 'aria-expanded="false"' in more3
    assert more_of(block(line_of("busy")), 8) == "", "일곱은 데스크톱에서 다 선다"


def test_one_hidden_row_is_not_folded():
    L = line_of("bundle_wait")                      # 기다림 넷 — 폰에서도 접지 않는다
    h = block(L)
    assert more_of(h, 3) == "" and all("top3" in c for c in rows_of(h).values())


@pytest.mark.parametrize("n,cap", [(5, 3), (10, 8)])
def test_one_row_left_beside_the_marked_one_is_not_folded(n, cap):
    L = line_of("busy")
    base = L["waiting"][-1]
    L["waiting"] += [{**base, "id": 900 + i, "key": f"ln-{900 + i}", "no": i + 1, "issue_ids": [], "reqs": []} for i in range(len(L["waiting"]), n)]
    del L["waiting"][n:]
    L["waiting"][-1]["issue_ids"] = [999]                   # 표시한 이슈가 마지막 자리 — 접힐 것은 하나뿐이다
    h = block(L, mine=999)
    assert more_of(h, cap) == ""
    assert all(f"top{cap}" in c or "is-mine" in c for c in rows_of(h).values())


def test_tied_calls_of_other_issues_show_every_number():
    L = line_of("busy")
    r = next(x for x in L["running"] if x["cls"] == "session")
    r.update(issue_ids=[41, 42], reqs=[], riders=1, title="첫 제목", titles={41: "첫 제목", 42: "둘째 제목"})
    h = block(L)
    one = re.search(rf'id="{r["key"]}".*?</template>', h, re.S)[0]
    row_html, sheet = one.split('<template class="mq-sheet">')
    assert re.search(r">#41</span>\s*<span[^>]*>#42</span> — 첫 제목", row_html)
    assert 'href="/issues/41"' in sheet and 'href="/issues/42"' in sheet and "둘째 제목" in sheet
    assert sheet.count("같은 시험 2번을 한 번에 돈다") == 1


def test_folded_more_than_six_says_the_rest():
    L = line_of("busy")
    extra = [{**r, "id": r["id"] + 100, "key": f"ln-{r['id'] + 100}", "no": r["no"] + 7} for r in L["waiting"]]
    L["waiting"] += extra
    assert "외 5건" in text(more_of(block(L), 3))


def test_the_marked_issue_is_not_folded_and_not_named_in_more():
    h = block(line_of("busy"), mine=2636)
    row = re.search(r'<div class="(mq-item[^"]*)" id="ln-\d+"[^>]*?data-issues="2636"[^>]*?aria-current="true"', h)
    assert row and "is-mine" in row.group(1).split()
    assert "#2636" not in more_of(h, 3) and "3건 더" in more_of(h, 3)


# ── 저장소를 골랐을 때 ──────────────────────────────────────────────────────────

def test_scope_hides_other_waits_and_titles():
    L = line_of("busy")
    h = block(L, only="edge")
    other = {r["key"] for r in L["waiting"] if r["repo"] != "edge"}
    assert other and not other & set(rows_of(h))
    link = re.search(r'<a class="ln-rest"[^>]*href="/infra/pc#pc-tower"[^>]*>.*?</a>', h, re.S).group(0)
    assert "관제소 세션 시험" in text(link) and "#20653" not in link
    title = next(w["issue_title"] for w in DATA["scenes"]["busy"]["running"] if w["repo"] == "watchdog")
    assert title not in h, "다른 저장소의 제목은 안 선다"
    assert head_of(h) == linewords.head(L, "edge")


def test_asked_issue_outside_scope_is_shown():
    h = block(line_of("busy"), only="edge", mine=20651, asked=True)
    row = re.search(r'<div class="(mq-item[^"]*)"[^>]*?data-issues="20651"[^>]*?aria-current="true"', h)
    assert row and "is-mine" in row.group(1).split()
    assert "지금 줄에 없다" not in h
    run = block(line_of("busy"), only="edge", mine=20653, asked=True)     # 도는 것도 예외로 행이 선다
    assert re.search(r'<div class="mq-item is-mine"[^>]*?data-issues="20653"', run)


# ── 알림·꺼짐·못 읽음 ───────────────────────────────────────────────────────────

def test_gone_issue_line():
    L = line_of("empty")
    at = NOW - 12 * 3600 - 5 * 60
    h = block(L, mine=2636, asked=True, ended={"at": at, "word": "초록"})
    hm = time.strftime("%H:%M" if time.localtime(at)[:3] == time.localtime(NOW)[:3] else "%m-%d %H:%M", time.localtime(at))
    assert f"#2636 시험 {hm} 끝남" in text(h) and "· 초록 ·" in text(h) and 'href="/issues/2636">이슈 보기</a>' in h
    h = block(L, mine=20699, asked=True)
    assert "#20699 는 지금 줄에 없다" in text(h) and 'href="/issues/20699">이슈 보기</a>' in h
    assert "지금 줄에 없다" not in block(L, mine=20699), "저절로 한 표시는 말하지 않는다"


def test_unreadable_block(monkeypatch):
    h = line_view.block_html(None, now=NOW)
    assert "줄을 못 읽었다" in h and head_of(h) == "못 읽음" and "mq-item" not in h
    assert "마지막으로 읽은 때" not in h, "콘솔이 막 떠 모르면 그 말을 뺀다"
    monkeypatch.setitem(linestate.LAST_OK, "at", NOW - 120)
    assert f"마지막으로 읽은 때 {time.strftime('%H:%M', time.localtime(NOW - 120))}" in line_view.block_html(None, now=NOW)


def test_halted_and_stuck_alarms():
    L = line_of("busy")
    L["halted"] = NOW - 600
    h = block(L)
    hm = time.strftime("%H:%M", time.localtime(NOW - 600))
    assert f"줄이 {hm} 부터 멈춰 있다" in h and 'href="/infra/check">관제소 점검 보기</a>' in h
    assert "줄이 멈춰 있음" in text(h), "기다리는 행의 까닭도 멈춤이다"

    h = block(line_of("stuck"))
    assert "1번째가 72분째 못 떠난다" in h
    assert 'href="/infra/pc#pc-lg">lg 다시 쓰기</a>' in h and 'href="/infra/pc#pc-x1">x1 다시 쓰기</a>' in h
    L = line_of("stuck")
    for p in L["pcs"]:
        p["reasons"] = [{"code": "down", "text": "닿지 않음"}] if p["reasons"] else []
    assert 'href="/infra/pc">PC 보기</a>' in block(L) and "다시 쓰기" not in block(L)


def test_off_block():
    h = block(line_of("busy", on=False))
    assert head_of(h).startswith("꺼짐")
    assert 'class="ln-k num' not in h and "tie" not in h
    assert "기다리는 시험" in h and "차례 없이 함께 돈다" in h
    assert 'href="/settings#set-line_on">설정에서 줄 켜기</a>' in h
    assert "schedule</span>" in h and "자리 기다림" in h
    more3 = more_of(h, 3)
    assert "4건 더" in more3 and "<b>4</b>" not in more3, "차례가 없어 번호도 없다"
    assert "차례 없이 함께 돈다" not in block(line_of("busy"))


def test_empty_line_rests():
    h = block(line_of("empty"))
    assert head_of(h) == "쉼" and "ln-head" not in h and "mq-item" not in h
    assert "<b>lg</b>·<b>tower</b> 비어 있음, <b>x1</b> 빼 둠" in h


def test_pcs_with_their_own_line():
    L = line_of("empty")
    L["pcs"][0]["reasons"] = [{"code": "down", "text": "닿지 않음 — 마지막 닿음 13:20"}]
    L["pcs"][0]["last_ok_at"] = NOW - 60
    L["pcs"][1]["reasons"] = [{"code": "busy", "text": "부하"}]
    h = block(L)
    assert "lg 닿지 않음 · 마지막 " in text(h)
    assert "tower 비어 있음 · 과부하라 머지 아닌 시험은 20분 기다린 뒤 받는다" in text(h)
    assert h.count("priority_high</span>") == 2


# ── 행의 꼴 ────────────────────────────────────────────────────────────────────

def test_row_shape_and_sheet():
    h = block(line_of("busy"))
    assert h.startswith('<section class="mq-sec mq-line" data-sec="line" id="line"')
    assert re.search(r'<div class="mq-item[^"]*" id="ln-mq3247" data-mpkeep="ln-mq3247" data-issues="2645 2647[^"]*" data-kind="run">', h)
    assert re.search(r'data-kind="wait" data-at="1"', h) and h.count('<template class="mq-sheet">') == 9
    assert 'href="#mq3247">큐 3247</a>' in h and 'href="/merge/3247/gate">게이트 로그 보기</a>' in h
    assert 'class="ln-pc go">tower</span>' in h and 'class="ln-pc">lg</span>' in h
    assert "왜 기다리나" in h and "PC 마다" in h and 'href="/infra/pc#pc-x1">x1</a>' in h
    assert "EdgeSquare 머지 3건 함께" in h


def test_row_title_of_a_bundle_and_of_a_test_without_issue():
    h = block(line_of("busy"))
    assert re.search(r'<span class="ln-t many"[^>]*><span class="ln-n">#2645</span> <span class="ln-n">#2647</span>', h)
    assert " — 빌드 도구 새 판으로 올리기" in h
    assert "배치 게이트" in h and "main 전체 시험" in h


def test_called_riders_and_when_lines():
    called = block(line_of("called"))
    assert 'data-kind="called"' in called and "시작하는 중" in called and "3분 안에 시작하지 못하면 줄로 돌아간다" in called
    assert "잰 커밋" not in called, "불린 배치에만 — 이 장면의 도는 것은 머지와 세션이다"
    joined = block(line_of("join"))
    assert "같은 시험 3번을 한 번에 돈다" in joined
    run = block(line_of("one"))
    hm = time.strftime("%H:%M", time.localtime(NOW - 6 * 60))
    assert f"{hm} 에 옴 · 보통 21분" in run


def test_batch_gate_sheet_links_the_batch_screen_and_the_commit():
    L = line_of("busy")
    r = next(x for x in L["waiting"] if x["label"] == "batch-gate")
    L["waiting"].remove(r)
    L["running"].append({**r, "state": "run", "pc": "lg", "started": NOW - 60, "no": 0})
    h = block(L)
    assert 'href="/batch">배치 화면 보기</a>' in h and "잰 커밋 <code>0123456789</code>" in h


def test_ties_join_only_neighbours():
    h = block(line_of("bundle_wait"))
    ks = re.findall(r'<span class="ln-k num([^"]*)">(\d+)</span>', h)
    assert ks == [(" tie tie-d", "1"), (" tie tie-u tie-d", "2"), (" tie tie-u tie-d", "3"), (" tie tie-u", "4")]


def test_desktop_only_words_are_separated():
    L = line_of("busy")
    h = block(L)
    assert re.search(r'같은 저장소 앞 요청을 기다림<span class="ln-vf"> \(큐 3247\)</span>', h)


def test_titles_are_escaped():
    L = line_of("busy")
    L["running"][0]["reqs"] = []
    L["running"][0]["issue_ids"] = [1]
    L["running"][0]["title"] = '<script>"x"</script>'
    L["waiting"][-1]["title"] = "<script>y</script>"
    h = block(L)
    assert "<script" not in h and "&lt;script&gt;" in h


def test_a_row_without_anything_still_draws():
    """이슈·이름표·저장소 이름을 모르는 행(Review Focus 5) — 블록이 비지 않는다."""
    L = line_of("empty")
    r = _row({"id": 9, "caller": "session", "repo": "edge", "kind": "", "label": "", "waiter": "", "came_min": 1,
              "issue_id": None, "issue_title": ""}, L["pcs"], running=True)
    r.update(pc="", repo_label="mystery", cls="session")
    L["running"] = [r]
    h = block(L)
    assert "이슈 없는 세션 시험" in h and "mystery 세션" in h and "mq-item" in h


def test_no_link_or_button_inside_the_row_button():
    for scene in SCENES:
        h = block(line_of(scene), mine=2636)
        for m in re.finditer(r'<button type="button" class="(?:mq-row ln-row|ln-more m\d)"(.*?)</button>', h, re.S):
            assert "<a " not in m.group(1) and "<button" not in m.group(1) and "<div" not in m.group(1)


# ── 자리와 조각 ────────────────────────────────────────────────────────────────

def test_slot_poll_seconds(conn, monkeypatch):
    for scene, poll in (("busy", "4"), ("empty", "30"), (None, "4")):
        monkeypatch.setattr(linestate, "safe", lambda *a, _s=scene: line_of(_s) if _s else None)
        h = mb.line_slot(conn)
        assert f'data-mpk="line" data-mppoll="{poll}"' in h, scene
        assert 'class="mq-live" data-mplive' in h and "갱신 끊김" in h and 'data-sec="line"' in h


def test_a_drawing_failure_is_the_unreadable_block(conn, monkeypatch, capsys):
    monkeypatch.setattr(linestate, "safe", lambda *a: {"on": True})
    h = mb.line_slot(conn)
    assert "줄을 못 읽었다" in h and 'data-mppoll="4"' in h and "Traceback" not in h
    assert "line_slot" in capsys.readouterr().err


def test_slot_scope_follows_the_screen(conn, monkeypatch):
    monkeypatch.setattr(linestate, "safe", lambda *a: line_of("busy"))
    monkeypatch.setattr(merge_queue, "lane_scope", lambda: "edge")
    assert "(전체 7)" in mb.line_slot(conn)


def test_slot_marks_the_issue_the_viewer_just_opened(conn, monkeypatch):
    import people
    monkeypatch.setattr(people, "personal_user", lambda c: {"id": 1})
    monkeypatch.setattr(linestate, "safe", lambda *a: line_of("busy"))
    now = dt.datetime.fromtimestamp(NOW)
    conn.execute("INSERT INTO issue_seen(issue_id, user_id, seen_at) VALUES (2636, 1, ?)",
                 (now.isoformat(timespec="seconds"),))
    conn.commit()
    assert re.search(r'data-issues="2636"[^>]*aria-current="true"', mb.line_slot(conn, now=now))


def test_fragment_mine_is_clamped(monkeypatch):
    seen = []

    def fake(conn, *, asked=0, user_id=None, now=None):
        seen.append((asked, user_id))
        return "<x></x>"

    monkeypatch.setattr(mb, "line_slot", fake)
    for raw in ("abc", "1234567890", "-3", "", 0, "2636", 2636):
        mb.render_fragment(["line"], "T", mine=raw, user_id=7)
    assert [a for a, _ in seen] == [0, 0, 0, 0, 0, 2636, 2636] and {u for _, u in seen} == {7}
    assert mb.parse_keys(["line", "line", "queue"]) == [("line", None), ("queue", None)]


def test_fragment_and_page_draw_the_same_block(conn, monkeypatch):
    monkeypatch.setattr(linestate, "safe", lambda *a: line_of("busy"))
    now = dt.datetime.fromtimestamp(NOW)
    frag = mb.render_fragment(["line"], "T", now=now)
    assert mb.line_slot(conn, now=now) in frag
    assert mb.line_slot(conn, now=now) in merge_queue._line_top(now)


# ── 화면 ───────────────────────────────────────────────────────────────────────

_BLOCK = '<section class="mq-sec mq-line"'


def test_page_order(monkeypatch):
    monkeypatch.setattr(merge_queue, "main_checks_html", lambda *a, **k: ('<a class="mq-ck-top">막힘</a>', ""))
    html = merge_queue.render_page("T")
    assert html.index('<a class="mq-ck-top">') < html.index(_BLOCK) < html.index('<section class="mq-sec" data-sec="lanes"')
    assert ui.LINE_CSS in html and html.count(ui.MERGE_BAND_JS) == 1
    assert _BLOCK in merge_queue.render_page("T", show_all=True)


def test_the_block_stands_where_there_is_no_lane(monkeypatch):
    monkeypatch.setattr(merge_queue, "lane_scope", lambda: "nolane")
    html = merge_queue.render_page("T")
    assert html.index(_BLOCK) < html.index("에는 머지 줄이 없다")
    assert ui.LINE_CSS in html and ui.MERGE_BAND_JS in html


def test_page_stands_when_the_line_cannot_be_read(monkeypatch):
    monkeypatch.setattr(linestate, "safe", lambda *a: None)
    html = merge_queue.render_page("T")
    assert "줄을 못 읽었다" in html and '<section class="mq-sec" data-sec="lanes"' in html


# ── web/line.css ───────────────────────────────────────────────────────────────

def test_line_css_tokens_only():
    css = re.sub(r"/\*.*?\*/", "", ui.LINE_CSS, flags=re.S)
    assert not re.search(r"#[0-9a-fA-F]{3,8}\b", css)
    assert not re.search(r"font-size:\s*\d+px", css)
    for rule in re.findall(r"([^{}]+)\{", css):
        if rule.strip().startswith("@"):
            continue
        assert all(s.strip().startswith(".mq") for s in re.split(r",(?![^()]*\))", rule)), rule


def test_block_uses_no_shell_box_class():
    """`web/shell.css` 의 전역 `.q` 는 글 상자 꼴이다 — 블록이 그 이름을 쓰면 링크와 알림이 회색 상자가 된다."""
    blocks = [block(line_of(s)) for s in SCENES]
    blocks += [block(None), block(line_of("busy"), mine=20699, asked=True)]        # 조용한 알림 둘(못 읽음·끝남)
    for h in blocks:
        assert not [c for c in re.findall(r'class="([^"]*)"', h) if "q" in c.split()]
