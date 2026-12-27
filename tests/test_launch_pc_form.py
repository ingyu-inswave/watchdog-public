"""이슈 #20676 판 4 task 10 — 띄우기 자리가 PC 를 말한다: 폼의 「PC」 칸, 「w1 에 다시 띄우기」, 못 띄우는 까닭, 고친 발사문의 자리표시.

다리와 관제소는 `test_far_launch` 의 것이다."""
import datetime
import glob
import json
import os
import re
import sqlite3

import pytest

import dispatch
import issues
import mirror
import next_view
import pcs
import prompt_pieces
import sessguard
import tracker
import work
from test_far_acts import wd  # noqa: F401 — 픽스처
from test_far_launch import OUT, _paths, conn, cut, form, hand, local, logs, new, old, press, road, rows, settle, there, told  # noqa: F401 — 픽스처
from test_mirror_read import A, B, C, Pc, far_row, here, signed  # noqa: F401 — 픽스처

AWAY = "w1 에 지금 일을 시킬 수 없다"
UNSURE = "w1 에 띄웠는지 모른다"
SHUT = "w1 에 지금 못 띄운다"
BARE = "갖췄는지 모른다(갖출 것을 아직 안 봤다)"          # 이 시험의 w1 은 갖출 것을 본 기록이 없다 — 저절로는 안 고르고, 골라도 된다


def head(c, iid, **kw):
    """이슈 화면의 머리 줄과 「옵션 바꿔 띄우기」 접이."""
    line, fold, _out = next_view.render_head_for(c, iid, token="tk", now=datetime.datetime.now(), **kw)
    return line, fold


def field(fold):
    """「PC」 칸 → [(값, 이름, 잠겼나, 골라져 있나)], 칸이 없으면 None."""
    m = re.search(r'<select name="pc"[^>]*>(.*?)</select>', fold, re.S)
    return m and [(v, name, "disabled" in rest, "selected" in rest)
                  for v, rest, name in re.findall(r'<option value="([^"]*)"([^>]*)>([^<]*)</option>', m.group(1))]


AUTO = ("*", "저절로 고른다", False, True)          # 「PC」 칸의 첫 보기 — 처음 값이다
AUTO_SHUT = ("*", "저절로 고른다", True, False)


def goes(line):
    """머리 줄의 「뜰 PC」 → (PC, 까닭), 그 줄이 없으면 None."""
    m = re.search(r'<b class="pc-gn">([^<]*)</b> <span class="pc-gw">([^<]*)</span>', line)
    return m and m.groups()


def radios(line):
    """머리 줄의 「바꾸기」를 펴면 서는 것 → [(값, 잠겼나, 골라져 있나, 곁의 글)]."""
    return [(v, "disabled" in rest, "checked" in rest, sub) for v, rest, sub in
            re.findall(r'<input type="radio" name="pc" form="[^"]*" value="([^"]*)"([^>]*)><b>[^<]*</b><span class="w">([^<]*)</span>', line)]


def buttons(html):
    """누를 수 있는 단추와 잠긴 단추의 글."""
    got = [(attrs, re.sub(r"<span class=\"msr[^>]*>[^<]*</span>|<[^>]+>", "", body).strip())
           for attrs, body in re.findall(r"<button([^>]*)>(.*?)</button>", html, re.S)]
    return [t for a, t in got if "disabled" not in a], [t for a, t in got if "disabled" in a]


def unpicked(c):
    """작업자를 저절로는 안 고르게 한다 — 새 이슈는 관제소 PC 의 것이다. 고르기는 `test_pcpick` 이 본다."""
    c.execute("UPDATE pc SET session_slots=0 WHERE ssh<>'local'")
    c.commit()


def hidden(html, name):
    return re.findall(rf'<input type="hidden" name="{name}" value="([^"]*)">', html)


# ── PC 칸 ─────────────────────────────────────────────────────────────────

def test_다른_PC_가_없으면_폼이_그대로이고_SQL_이_없다(conn):  # noqa: F811
    iid = new(conn, B)
    sessguard.has_far()
    said = []
    conn.set_trace_callback(said.append)
    assert issues.launch_pcs(conn, iid) is None
    conn.set_trace_callback(None)
    assert said == []
    line, fold = head(conn, iid)
    assert field(fold) is None and "pc-why" not in line + fold and not hidden(line + fold, "pc") and not hidden(fold, "prompt_raw")
    assert "{wd_" not in fold


def test_세션을_받는_PC_가_없으면_칸이_안_선다(conn, road):  # noqa: F811
    there()
    base = {"ssh": "me@h", "slots": 1, "on_mode": "always", "rank": 1, "only_on_power": 0, "only_on_net": "", "wd_dir": ""}
    pcs.add(conn, {**base, "name": "w3", "jobs": "run", "session_slots": 0}, 1_800_000_000.0)
    assert field(head(conn, new(conn))[1]) is None


@pytest.mark.parametrize("ran", [False, True])
def test_처음_값은_저절로_고른다이고_뜰_PC_와_까닭이_선다(conn, road, ran):  # noqa: F811
    signed(conn, "w1")
    there()
    iid = new(conn)
    if ran:
        old(conn, iid)
    line, fold = head(conn, iid)
    assert field(fold) == [AUTO, ("-", "관제소 PC", False, False), ("w1", f"w1 — {BARE}", False, False)]
    assert buttons(line)[0] == (["w1 에 다시 띄우기"] if ran else ["띄우기"])
    assert not hidden(line, "pc") and [(v, on) for v, _off, on, _sub in radios(line)] == [("*", True), ("-", False), ("w1", False)]
    assert goes(line) == (("w1", sessguard.LAST_WHY) if ran else ("관제소 PC", "받는 PC 가 여기뿐이다"))
    assert (f"저절로 고르면 w1 — {sessguard.LAST_WHY}" if ran else "저절로 고르면 관제소 PC") in fold


def test_수리_회차는_앞_회차로_안_친다(conn, road):  # noqa: F811
    signed(conn, "w1")
    there()
    iid = old(conn, new(conn))
    tracker.add_session(conn, iid, "수리", claude_sid=B, bg_id=B[:8], origin="repair", pc="")
    line, fold = head(conn, iid)
    assert goes(line) == ("w1", sessguard.LAST_WHY) and f"저절로 고르면 w1 — {sessguard.LAST_WHY}" in fold and buttons(line)[0] == ["w1 에 다시 띄우기"]


@pytest.mark.parametrize("break_, word", [("road", AWAY), ("folder", "w1 에 aa 저장소가 없다")])
def test_못_띄우는_PC_는_잠긴_채_까닭이_선다(conn, road, break_, word):  # noqa: F811
    signed(conn, "w1")
    there(folder=["/딴곳"] if break_ == "folder" else None)
    if break_ == "road":
        road.tell(up=False)
    fresh = head(conn, new(conn))
    assert field(fresh[1]) == [AUTO, ("-", "관제소 PC", False, False), ("w1", "w1", True, False)] and word in fresh[1]
    assert buttons(fresh[0])[0] == ["띄우기"]
    ran = head(conn, old(conn, new(conn)))
    assert field(ran[1]) == [("", issues.PC_ASK, True, True), AUTO_SHUT, ("-", "관제소 PC", False, False), ("w1", "w1", True, False)] and "required" in ran[1]
    assert buttons(ran[0]) == ([], ["w1 에 다시 띄우기"]) and f'<span class="dg-hint">{word}' in ran[0]
    assert buttons(ran[1])[0][0] == "이 옵션으로 띄우기"      # 관제소 PC 를 고르면 뜬다


def test_빼_둔_PC_는_새_일을_안_받고_하던_이슈는_이어_받는다(conn, road, local):  # noqa: F811
    signed(conn, "w1")
    there()
    pcs.set_off(conn, "w1", pcs.OFF_UNTIL_ON, "나", 1_800_000_000.0)
    fresh = new(conn)
    line, fold = head(conn, fresh)
    assert field(fold) == [AUTO, ("-", "관제소 PC", False, False), ("w1", "w1", True, False)] and "w1 은 지금 빼 둔 PC 다" in fold
    assert buttons(line)[0] == ["띄우기"]
    assert issues.handle_session_launch(fresh, form(pc="w1", quick="1"))[0] == 409 and road.did == local == []
    for pc, full in (("w1", ""), ("*", " · 자리가 다 찼다 1/1")):      # 골라도, 안 골라도 거기에 뜬다. 둘째는 첫 이슈의 세션이 자리를 채운 뒤다
        iid = old(conn, new(conn))
        line, fold = head(conn, iid)
        assert field(fold) == [AUTO, ("-", "관제소 PC", False, False), ("w1", f"w1 — {BARE}{full}", False, False)] and goes(line)[0] == "w1"
        assert "w1 은 빼 둔 PC 지만 이 이슈의 앞 회차가 거기서 돌아" in fold and "지금 빼 둔" not in fold and buttons(line)[0] == ["w1 에 다시 띄우기"]
        assert issues.handle_session_launch(iid, form(pc=pc, quick="1"))[2] and tracker.sessions_for(conn, iid)[0]["pc"] == "w1"
        conn.execute("UPDATE work SET updated='2026-01-01T00:00:00'")
        conn.commit()


def test_세션을_안_받게_바꾼_PC_도_하던_이슈는_이어_받는다(conn, road, local):  # noqa: F811
    signed(conn, "w1")
    there()
    conn.execute("UPDATE pc SET jobs='run' WHERE name='w1'")
    conn.commit()
    iid = old(conn, new(conn))
    assert buttons(head(conn, iid)[0])[0] == ["w1 에 다시 띄우기"]
    assert issues.handle_session_launch(iid, form(pc="w1", quick="1"))[2] and tracker.sessions_for(conn, iid)[0]["pc"] == "w1"
    fresh = new(conn)
    assert issues.handle_session_launch(fresh, form(pc="w1", quick="1"))[0] == 409 and "세션을 받는 PC 가 아니다" in logs(conn, fresh)[-1]


def _twenty(conn, road, how):  # noqa: F811
    """앞 회차가 w1 에서 끝난 이슈 스물과 회차 없는 이슈 하나."""
    signed(conn, "w1")
    there()
    iids = [old(conn, new(conn)) for _ in range(20)]
    if how == "repair":
        tracker.add_session(conn, iids[0], "수리", claude_sid=B, bg_id=B[:8], origin="repair", pc="")
    if how in ("unsure", "resume"):
        r = cut(conn, road, iids[0])
        if how == "resume":
            conn.execute("UPDATE work SET kind='resume', issue_id=NULL, payload=? WHERE id=?", (json.dumps({**json.loads(r["payload"]), "session_id": C}), r["id"]))
    if how == "off":
        pcs.set_off(conn, "w1", pcs.OFF_UNTIL_ON, "나", 1_800_000_000.0)
    if how in ("shut", "gone"):
        road.tell(up=False)
    if how == "gone":
        pcs.delete(conn, "w1")
    conn.commit()
    return [*iids, new(conn)]


@pytest.mark.parametrize("how", ["ok", "repair", "unsure", "resume", "off", "shut", "gone"])
def test_목록이_한_번에_낸_판정이_이슈마다의_것과_같다(conn, road, told, how):  # noqa: F811
    iids, rows_ = _twenty(conn, road, how), sessguard.registry_rows()
    unpicked(conn)
    with tracker.hand_press(preview=True):
        want = {i: (sessguard.launch_pc(conn, i), sessguard._gate(conn, i, rows_)[:3]) for i in iids}
    said = []
    conn.set_trace_callback(said.append)
    got = sessguard.launch_spots(conn, iids)
    conn.set_trace_callback(None)
    assert {i: (pc, a[:3]) for i, (pc, a) in got.items()} == want
    assert len([q for q in said if not q.startswith("--")]) <= 10
    assert got[iids[-1]] == ("", sessguard._Away(left=[]))
    first = got[iids[0]]
    assert first[0] == ("" if how == "gone" else "w1") and bool(first[1].why) == (how in ("unsure", "resume", "shut"))


def test_저장소_폴더는_뜰_PC_의_것을_본다(conn, road, local, tmp_path):  # noqa: F811
    """관제소 PC 에 폴더가 없어도 w1 에서 돌던 이슈는 w1 에 뜬다."""
    signed(conn, "w1")
    there()
    (tmp_path / "aa").rmdir()
    iid = old(conn, new(conn))
    line, fold = head(conn, iid)
    assert buttons(line) == (["w1 에 다시 띄우기"], []) and "세션 못 띄움" not in line and "w1 의 <b>aa</b> 폴더에서 뜬다" in line
    assert field(fold) == [AUTO, ("-", "관제소 PC", True, False), ("w1", f"w1 — {BARE}", False, False)]
    assert "관제소 PC 에서 못 띄운다 — 폴더가 없다" in fold and "이 옵션으로 띄우기" in buttons(fold)[0]
    assert issues.handle_session_launch(iid, form(pc="w1", quick="1"))[2] and road.did and local == []


def test_관제소_PC_에_뜰_이슈는_폴더가_없으면_지금처럼_잠기고_다른_PC_는_고를_수_있다(conn, road, tmp_path):  # noqa: F811
    signed(conn, "w1")
    unpicked(conn)
    there()
    (tmp_path / "aa").rmdir()
    line, fold = head(conn, new(conn))
    assert "세션 못 띄움" in line and buttons(line)[0] == []
    assert field(fold) == [("", issues.PC_ASK, True, True), AUTO_SHUT, ("-", "관제소 PC", True, False), ("w1", "w1", False, False)] and "이 옵션으로 띄우기" in buttons(fold)[0]
    there(folder=["/딴곳"])
    assert "이 옵션으로 띄우기" in buttons(head(conn, new(conn))[1])[1]


def test_앞_회차의_PC_가_끊기면_어디에도_못_띄운다(conn, road):  # noqa: F811
    """그 세션이 아직 도는지 모른다 — 관제소 PC 를 골라도 서버가 거절한다."""
    signed(conn, "w1")
    there(age=60)
    iid = old(conn, new(conn))
    line, fold = head(conn, iid)
    assert "w1 이 닿지 않는다" in line and not [b for b in buttons(line)[0] if "띄우기" in b]
    assert "이 옵션으로 띄우기" in buttons(fold)[1] and fold.count("닿지 않는다") == 2          # 칸 아래와 잠긴 단추 옆
    code, _p, loc = issues.handle_session_launch(iid, form(pc="-", quick="1"))
    assert code == 409 and "look=far" in loc
    assert re.search(r'class="why look">w1 이 닿지 않는다', head(conn, iid, look="far")[0])


@pytest.mark.parametrize("two", [False, True])
def test_되돌려_보낸_까닭은_어느_PC_였는지_알_때만_댄다(conn, road, two):  # noqa: F811
    """거절한 PC 가 그새 닿으면 상관없는 PC 의 까닭을 대지 않는다."""
    signed(conn, "w1")
    there()
    if two:
        signed(conn, "w3")
        pcs.set_off(conn, "w3", pcs.OFF_UNTIL_ON, "나", 1_800_000_000.0)
    else:
        road.tell(up=False)
    look = re.search(r'class="why look">([^<]*)', head(conn, new(conn), look="far")[0])[1]
    assert ("w3" not in look and "「PC」 칸" in look) if two else look.startswith(AWAY)


def test_사람이_안_바꾼_칸은_골랐다고_안_적는다(conn, road, local):  # noqa: F811
    signed(conn, "w1")
    unpicked(conn)
    there()
    one, two, three = old(conn, new(conn)), new(conn), new(conn)
    assert issues.handle_session_launch(three, form(pc="*"))[2] and not any("띄운 PC" in x for x in logs(conn, three))
    assert issues.handle_session_launch(one, form(pc="w1"))[2]
    assert issues.handle_session_launch(two, form(pc="-"))[2]
    assert any("앞 회차가 돈 PC" in x for x in logs(conn, one)) and not any("띄운 PC" in x for x in logs(conn, two))


@pytest.mark.parametrize("label, want", [
    ("다시 띄우기", "w1 에 다시 띄우기"), ("그래도 다시 띄우기", "그래도 w1 에 다시 띄우기"), ("멈추고 다시 띄우기", "멈추고 w1 에 다시 띄우기"),
    ("그래도 지금 3회차 띄우기", "그래도 지금 w1 에 3회차 띄우기"), ("구현 회차 띄우기", "w1 에 구현 회차 띄우기")])
def test_단추_이름에_PC_가_든다(label, want):
    assert issues.at_pc(label, "w1") == want and issues.at_pc(label, "") == issues.at_pc(label, "-") == label


def test_쉬는_세션을_멈추고_다시_띄우는_단추도_PC_를_말한다(conn, road):  # noqa: F811
    signed(conn, "w1")
    there(far_row(A, status="idle"))
    iid = new(conn, A, pc="w1")
    line, _fold = head(conn, iid)
    assert "멈추고 w1 에 다시 띄우기" in buttons(line)[0]
    code, page, _loc = issues.handle_session_launch(iid, form())
    assert code == 409 and "멈추고 w1 에 다시 띄우기" in page


# ── 띄웠는지 모른다 ─────────────────────────────────────────────────────────

def test_떴는지_모르는_동안은_그_말이_서고_다시_띄우기를_안_권한다(conn, road, told):  # noqa: F811
    signed(conn, "w1")
    there()
    iid = old(conn, new(conn))
    r = cut(conn, road, iid)
    line, fold = head(conn, iid)
    assert UNSURE in line and not [b for b in buttons(line)[0] if "띄우기" in b]
    assert "이 옵션으로 띄우기" in buttons(fold)[1]
    road.book[json.loads(r["payload"])["ask"]] = ("done", OUT)
    settle(conn)
    there(far_row(A))
    assert UNSURE not in head(conn, iid)[0]


def test_막_띄운_세션이_거울에_설_때까지도_안_권한다(conn, road):  # noqa: F811
    signed(conn, "w1")
    there()
    iid = old(conn, new(conn))
    assert issues.handle_session_launch(iid, form(pc="w1"))[2]
    line, _fold = head(conn, iid)
    assert "w1 에 방금 띄웠다" in line and not [b for b in buttons(line)[0] if "띄우기" in b]


# ── 고친 발사문 ────────────────────────────────────────────────────────────

def textarea(fold):
    import html
    return html.unescape(re.search(r"<textarea name=\"prompt\"[^>]*>(.*?)</textarea>", fold, re.S).group(1))


def sent(road):  # noqa: F811
    return road.did[-1][1]["prompt"]


HUMAN = "글자로 남을 {wd_bin} 과 {{wd_dir}} 과 {wd_모름}"


def test_다른_PC_가_있으면_채우지_않은_글을_보이고_뜨는_PC_가_채운다(conn, road, monkeypatch):  # noqa: F811
    signed(conn, "w1")
    there()
    iid = old(conn, new(conn))
    tracker.update(conn, iid, body=HUMAN)
    _line, fold = head(conn, iid)
    text = textarea(fold)
    assert "{wd_bin}/issue-close" in text and hidden(fold, "prompt_raw") == ["1"]
    edited = text + "\n덧붙임 {wd_bin} 은 이름이고 {{wd_ctx}} 와 {wd_foo} 도 그렇다\n{wd_bin}/issue-close 를 부르지 마라"
    f = form(pc="w1", prompt=edited, prompt_base=hidden(fold, "prompt_base")[0], prompt_raw="1")
    assert issues.handle_session_launch(iid, f)[2]
    got = prompt_pieces.fill_machine(sent(road), {**prompt_pieces.paths(), "wd_bin": "/W1"})
    assert "/W1/issue-close" in got and prompt_pieces.paths()["wd_bin"] not in got
    assert HUMAN in got and "덧붙임 {wd_bin} 은 이름이고 {{wd_ctx}} 와 {wd_foo} 도" in got and "\n/W1/issue-close 를 부르지 마라" in got


def test_안_고친_글은_어느_폼에서_와도_새_전문이다(conn, road):  # noqa: F811
    """PC 가 생기기 앞에 연 탭은 채운 글을 보낸다."""
    signed(conn, "w1")
    iid = new(conn)
    was = issues._launch_textarea(tracker.get(conn, iid))
    there()
    now = issues._launch_textarea(tracker.get(conn, iid))
    assert textarea(was) != textarea(now)
    for html in (was, now):
        two = new(conn)
        text = textarea(html).replace(f"#{iid}", f"#{two}")
        f = form(pc="w1", prompt=textarea(html), prompt_base=hidden(html, "prompt_base")[0], **{"prompt_raw": "1"} if html is now else {})
        assert issues.handle_session_launch(two, f)[2], text
        assert f"관제소 이슈 #{two}" in sent(road) and "{wd_bin}/issue-close" in sent(road)
        conn.execute("UPDATE work SET updated='2026-01-01T00:00:00'")
        conn.commit()


def test_옛_탭에서_고친_글은_본_글자_그대로_간다(conn, road):  # noqa: F811
    signed(conn, "w1")
    there()
    iid = new(conn)
    assert issues.handle_session_launch(iid, form(pc="w1", prompt="보라 {wd_bin}/issue-close 와 {{wd_dir}}"))[2]
    assert "보라 {wd_bin}/issue-close 와 {{wd_dir}}" in prompt_pieces.fill_machine(sent(road))


def test_확인_화면을_거쳐도_채우지_않은_글이라는_표지가_남는다():
    assert hidden(issues._resubmit(form(prompt_raw="1", pc="w1")), "prompt_raw") == ["1"]
    assert "prompt_raw" not in issues._resubmit(form()) and 'name="pc"' not in issues._resubmit(form())


# ── 목록과 다른 자리 ────────────────────────────────────────────────────────

def listed(iid, **more):
    """이슈 목록의 끝난 회차 행."""
    return {"iid": iid, "free": False, "state": "open", "sess_n": 1, "bucket": "me", "issue": {"id": iid, "state": "open"}, "title": "일",
            "action": {"kind": "relaunch", "bg": A[:8]}, "session": {"live": False}, "turn": {}, "row": None, **more}


def launch_line(row):
    import flow_view
    return dict(flow_view._session_lines(row, "tk", "", datetime.datetime.now())).get("launch")


SCENES = {                      # 장면 → (목록이 권하는 PC, 못 띄우는 말, 단추가 보낸 대로 누르면 뜨는 PC)
    "ok": ("w1", "", "w1"), "repair": ("w1", "", "w1"), "run": ("w1", "", "w1"), "off": ("w1", "", "w1"),
    "gone": ("", "", ""),
    "unsure": ("w1", UNSURE, None), "resume": ("w1", "w1 에 이어 띄웠는지 모른다", None), "going": ("w1", "w1 에 띄우는 중이라 기다린다", None),
    "just": ("w1", "w1 에 방금 띄웠다", None),
    "shut": ("w1", SHUT, None), "lost": ("w1", SHUT, None), "folder": ("w1", SHUT, None), "old-lost": ("", "지금 못 띄운다", None),
    "console-folder": ("", "지금 못 띄운다", None)}           # 앞 회차가 관제소 PC 이고 거기에 저장소 폴더가 없다


def staged(c, road, how):  # noqa: F811
    """앞 회차가 w1 에서 끊긴 진행 이슈 하나를 `how` 장면에 둔다."""
    signed(c, "w1")
    there(folder=["/딴곳"] if how == "folder" else None)
    iid = old(c, new(c))
    tracker.update(c, iid, state="doing")
    if how == "repair":
        tracker.add_session(c, iid, "수리", claude_sid=B, bg_id=B[:8], origin="repair", pc="")
    elif how == "run":
        c.execute("UPDATE pc SET jobs='run' WHERE name='w1'")
    elif how == "off":
        pcs.set_off(c, "w1", pcs.OFF_UNTIL_ON, "나", 1_800_000_000.0)
    elif how in ("unsure", "resume", "going"):
        r = cut(c, road, iid)
        if how == "resume":
            c.execute("UPDATE work SET kind='resume', issue_id=NULL, payload=? WHERE id=?", (json.dumps({**json.loads(r["payload"]), "session_id": C}), r["id"]))
        if how == "going":
            c.execute("UPDATE work SET state='started', lease_until='2099-01-01T00:00:00' WHERE id=?", (r["id"],))
    elif how == "just":
        assert press(c, iid).kind == "ok"
        c.execute("DELETE FROM issue_session WHERE bg_id=?", (A[:8],))       # 목록의 행은 앞 회차의 것 그대로다
    elif how in ("shut", "gone"):
        road.tell(up=False)
    elif how == "lost":
        there(age=60)
    elif how == "old-lost":
        there(age=60)
        c.execute("INSERT INTO issue_session(issue_id,tmux,claude_sid,created,bg_id,origin,pc) VALUES(?,'t',?,'2026-12-24T12:00:00',?,'launch','')",
                  (iid, B, B[:8]))
    elif how == "console-folder":
        c.execute("UPDATE issue_session SET pc='' WHERE issue_id=?", (iid,))
        for r in _paths():
            os.rmdir(dict(r)["local_path"]) if os.path.isdir(dict(r)["local_path"]) else None
    if how == "gone":
        pcs.delete(c, "w1")
    c.commit()
    return iid


def places(c, iid):
    """목록 세 자리의 띄우기 — 이슈 목록, 할 일, 세션 화면. 화면이 부르는 조립을 그대로 지난다."""
    import flow
    import now_model
    import sessionlist
    now = datetime.datetime.now()
    row = next(r for r in flow.build(c, now=now)[0] if r["iid"] == iid)
    stall = next(r for r in now_model.build(c, now=now)["stall"] if r["iid"] == iid)
    last = tracker.sessions_for(c, iid)[0]["bg_id"]
    return {"issues": launch_line(row), "one": launch_line(flow.one(c, iid, now=now)), "todos": next_view._stall_main(stall, "tk"),
            "sessions": sessionlist.render_steps_fragment({"s": [last]}, token="tk", now=now)}


@pytest.mark.parametrize("how", SCENES)
def test_목록과_머리_줄과_누른_답이_같은_말을_한다(conn, road, local, told, monkeypatch, how):  # noqa: F811
    import sessionlist
    pc, word, lands = SCENES[how]
    iid = staged(conn, road, how)
    line, _fold = head(conn, iid)
    offers = [b for b in buttons(line)[0] if "띄우기" in b]
    assert bool(offers) == (lands is not None) and (lands is None or not hidden(line, "pc"))
    assert lands is None or goes(line) == (None if how == "gone" else ("w1", goes(line)[1]))
    for where, html in places(conn, iid).items():
        if lands is None:
            assert word in html and "/sessions/launch" not in html and f'href="/issues/{iid}#launch"' in html, where
        else:
            assert ("w1 에 다시 띄우기" if pc else "다시 띄우기") in html and hidden(html, "pc") == ([pc] if pc else []), where
            assert (offers[0] in html) and "못 띄운다" not in html, where
    road.did.clear()
    local.clear()
    road.say = lambda name, args: ("done", OUT)
    with hand():
        code, _msg, loc = sessionlist.handle_launch({"iid": [str(iid)], "s": [C[:8]], **({"pc": [pc]} if pc else {})})
    if lands is None:
        assert code == 409 and f"/issues/{iid}" in loc and road.did == local == []
    else:
        assert code == 200, (loc, logs(conn, iid)[-1:])
        assert tracker.sessions_for(conn, iid)[0]["pc"] == lands and (len(road.did), len(local)) == ((1, 0) if lands else (0, 1))


def test_목록의_PC_는_세션이_있는_자리가_아니라_뜰_자리다(conn, road):  # noqa: F811
    """`pc` 는 표지에만 쓴다 — 등록에서 지운 PC 의 회차나 수리 회차면 둘이 갈린다."""
    plain = launch_line(listed(7, pc="w1"))
    assert "다시 띄우기" in plain and "w1" not in plain and not hidden(plain, "pc")
    far = launch_line(listed(7, launch_pc="w1", launch_shut=""))
    assert "w1 에 다시 띄우기" in far and hidden(far, "pc") == ["w1"]
    shut = launch_line(listed(7, launch_pc="w1", launch_shut=SHUT))
    assert SHUT in shut and "<form" not in shut and 'href="/issues/7#launch"' in shut


@pytest.mark.parametrize("n", [3, 40])
def test_목록의_판정은_이슈가_몇이든_한_번에_읽는다(conn, road, monkeypatch, n):  # noqa: F811
    import flow
    import flow_view
    signed(conn, "w1")
    there()
    iids = [old(conn, new(conn)) for _ in range(n)]
    cut(conn, road, iids[0])
    page = [listed(i, pc="w1", repo="aa") for i in iids]
    said, asked, read = [], [], []
    monkeypatch.setattr(sessguard, "_away_why", lambda pc, _r=sessguard._away_why: asked.append(pc) or _r(pc))
    monkeypatch.setattr(sessguard, "registry_rows", lambda *a, _r=sessguard.registry_rows, **k: read.append(1) or _r(*a, **k))
    conn.set_trace_callback(said.append)
    flow.attach_launch(conn, page)
    lines = [launch_line(r) for r in page]
    conn.set_trace_callback(None)
    assert len(said) <= 14 and (len(asked), len(read)) == (1, 1)
    assert UNSURE in lines[0] and "<form" not in lines[0] and all("w1 에 다시 띄우기" in x for x in lines[1:])
    assert flow_view._pc_value(page[0]) == [("pc", UNSURE, UNSURE)] and flow_view._pc_value(page[1])[0][2] == "w1"


def test_어디에서_도는지_못_읽으면_목록도_다시_띄우라고_안_한다(conn, road, monkeypatch):  # noqa: F811
    import flow
    there()
    monkeypatch.setattr(sessguard, "registry_rows", lambda *a, **k: (_ for _ in ()).throw(sessguard.RegistryError("못 읽었다")))
    html = launch_line(flow.attach_launch(conn, [listed(old(conn, new(conn)), pc="w1")])[0])
    assert "지금 못 띄운다" in html and "<form" not in html


def test_다른_PC_가_없으면_목록은_아무것도_안_달고_SQL_을_안_더한다(conn):  # noqa: F811
    import flow
    sessguard.has_far()
    said, row = [], listed(7)
    conn.set_trace_callback(said.append)
    assert flow.attach_launch(conn, [row]) == [listed(7)] and said == []


@pytest.mark.parametrize("pc, want", [("", "w1"), ("w1", "w1"), ("-", "")])
def test_세션_목록의_다시_띄우기가_PC_를_받는다(conn, road, local, monkeypatch, pc, want):  # noqa: F811
    import sessionlist
    import talkacts
    signed(conn, "w1")
    there()
    monkeypatch.setattr(talkacts, "relaunch_kind", lambda *a, **k: "next")
    iid = old(conn, new(conn))
    code, _msg, loc = sessionlist.handle_launch({"iid": [str(iid)], "s": [C[:8]], **({"pc": [pc]} if pc else {})})
    assert code == 200 and loc
    assert tracker.sessions_for(conn, iid)[0]["pc"] == want


def test_세션_목록에서_모르는_PC_를_보내면_이슈에서_까닭을_본다(conn, road, local, monkeypatch):  # noqa: F811
    import sessionlist
    import talkacts
    there()
    monkeypatch.setattr(talkacts, "relaunch_kind", lambda *a, **k: "next")
    iid = old(conn, new(conn))
    code, _msg, loc = sessionlist.handle_launch({"iid": [str(iid)], "pc": ["w9"]})
    assert code == 409 and loc.endswith("#launch") and "w9 는 등록된 PC 가 아니다" in logs(conn, iid)[-1] and road.did == local == []


@pytest.mark.parametrize("text, icon, tone", [
    ("[띄운 PC] w1 — 앞 회차가 돈 PC", "play_arrow", ""), ("[늦게 확인] 떴는지 모르던 세션 a 이 w1 에 떴다", "play_arrow", ""),
    ("[다른 PC 대기] w1 이 닿지 않아 기다린다", "schedule", ""), ("[띄웠는지 모름] w1 에 시킨 일을 했는지 모른다", "warning", "warn")])
def test_기록_머리가_제_아이콘으로_선다(text, icon, tone):
    import timeline
    assert timeline.log_mark(text) == (icon, tone)


# ── 목록이 훑는 폴더 ──────────────────────────────────────────────────────

def record(tmp_path, sid, proj="-home-here"):
    d = tmp_path / "projects" / proj
    d.mkdir(parents=True, exist_ok=True)
    (d / f"{sid}.jsonl").write_text("{}\n")


def console_rounds(c, n):
    """앞 회차의 `pc` 칸이 빈 글인 이슈 `n` 개 — 관제소 PC 의 회차가 모두 이 꼴이다."""
    out = []
    for i in range(n):
        sid = f"{i:08d}-1111-4222-8333-444444444444"
        out.append(new(c, sid, origin="launch"))
    c.commit()
    return out


def counted(monkeypatch):
    """폴더를 훑은 횟수 — `glob` 은 이름이 정해진 것도 프로젝트 폴더 전부를 본다."""
    seen = []
    for mod, name in ((glob, "glob"), (os, "scandir"), (os, "listdir")):
        real = getattr(mod, name)
        monkeypatch.setattr(mod, name, lambda *a, _r=real, _n=name, **k: seen.append((_n, str(a[0]) if a else "")) or _r(*a, **k))
    return seen


def test_목록이_훑는_폴더는_이슈가_몇이든_같다(conn, road, tmp_path, monkeypatch):  # noqa: F811
    signed(conn, "w1")
    there()
    record(tmp_path, B)
    iids = console_rounds(conn, 40)
    key_of = dict.fromkeys(iids, "aa").get
    issues.launch_marks(conn, iids, key_of)                    # 한 번만 읽는 것들을 덥힌다
    seen = counted(monkeypatch)
    issues.launch_marks(conn, iids[:3], key_of)
    few = len(seen)
    seen.clear()
    got = issues.launch_marks(conn, iids, key_of)
    assert len(seen) == few, seen[:20]
    assert all(v == {"launch_pc": "", "launch_shut": "", "launch_unsure": False, "launch_to": ""} for v in got.values())


def test_거울이_아는_세션이_여럿이어도_이_PC_의_기록_폴더는_한_번만_훑는다(conn, road, tmp_path, monkeypatch):  # noqa: F811
    signed(conn, "w1")
    there()
    iids = console_rounds(conn, 6)
    sids = [tracker.sessions_for(conn, i)[0]["claude_sid"] for i in iids]
    for sid in sids:
        d = os.path.join(mirror.root(), "w1", "projects", "-home-w1")
        os.makedirs(d, exist_ok=True)
        with open(os.path.join(d, f"{sid}.jsonl"), "w") as f:
            f.write("{}\n")
    record(tmp_path, sids[0])                                  # 첫 것은 이 PC 에도 있다
    for i in range(30):
        record(tmp_path, f"other{i}", proj=f"-p{i}")
    seen = counted(monkeypatch)
    got = issues.launch_marks(conn, iids, dict.fromkeys(iids, "aa").get)
    assert [got[i]["launch_pc"] for i in iids] == [""] + ["w1"] * 5
    root = str(tmp_path / "projects")
    assert not [s for s in seen if s[0] == "glob"] and len([s for s in seen if s == ("scandir", root)]) == 1


@pytest.mark.parametrize("has", [True, False])
def test_거울을_못_읽어도_이_PC_의_기록이_답하고_없으면_모른다(conn, road, tmp_path, monkeypatch, has):  # noqa: F811
    there()
    if has:
        record(tmp_path, A)
    monkeypatch.setattr(mirror, "pc_of", lambda *a, **k: (_ for _ in ()).throw(mirror.Unreadable(13, "no", "x")))
    if has:
        assert sessguard._record_pc(A, A[:8]) == ""
    else:
        with pytest.raises(mirror.Unreadable):
            sessguard._record_pc(A, A[:8])


def test_이_PC_의_기록_폴더를_못_훑으면_없다고_치지_않고_모른다(conn, road, tmp_path, monkeypatch):  # noqa: F811
    signed(conn, "w1")
    there()
    d = os.path.join(mirror.root(), "w1", "projects", "-home-w1")
    os.makedirs(d)
    iids = console_rounds(conn, 1)
    sid = tracker.sessions_for(conn, iids[0])[0]["claude_sid"]
    open(os.path.join(d, f"{sid}.jsonl"), "w").close()
    record(tmp_path, sid)
    root = str(tmp_path / "projects")
    real = os.scandir

    def broken(p, *a, **k):
        if str(p) == root:
            raise PermissionError(13, "no", root)
        return real(p, *a, **k)
    monkeypatch.setattr(os, "scandir", broken)
    got = issues.launch_marks(conn, iids, lambda i: "aa")[iids[0]]
    assert got["launch_shut"] == "지금 못 띄운다" and not got["launch_pc"]
    with pytest.raises(PermissionError):
        sessguard._record_pc(sid, sid[:8])


# ── 잠긴 줄의 모양 ────────────────────────────────────────────────────────

def test_못_띄우는_줄은_누르는_단추처럼_안_보인다():
    """재생 그림도 채운 단추도 아니다 — 까닭이 있는 상세로 가는 글이다."""
    import nextcard
    import sessionsteps
    from types import SimpleNamespace
    row = listed(7, launch_pc="w1", launch_shut=SHUT, stall="stopped")
    spot = {"launch_pc": "w1", "launch_shut": SHUT}
    steps = sessionsteps.render_steps({}, SimpleNamespace(bg=A, iid=7, n=1, start="", end="", live=False, state="", sid=A, cwd="", note=""), token="tk", rounds=[], relaunch=True, spot=spot)
    htmls = {"card": nextcard._button({"row": row, "kind": "relaunch", "label": SHUT}, "tk", "btn sm"),
             "row": launch_line(row), "stall": next_view._stall_main(row, "tk", filled=True), "sessions": steps}
    for where, html in htmls.items():
        assert SHUT in html and 'href="/issues/7#launch"' in html, where
        assert ">lock<" in html and "play_" not in html and "btn" not in html and "sl-go" not in html and "<button" not in html, where


@pytest.mark.parametrize("more, far", [({}, False), ({"launch_pc": "", "launch_shut": ""}, False), ({"launch_pc": "w1", "launch_shut": ""}, True),
                                       ({"launch_pc": "", "launch_shut": "지금 못 띄운다"}, True)])
def test_다음_처리_카드는_PC_가_걸린_행만_단추를_아랫줄로_내릴_수_있다(monkeypatch, more, far):
    import nextcard
    monkeypatch.setattr(nextcard, "picks", lambda rows, prefs: [{"row": listed(7, **more), "kind": "relaunch", "why": "", "label": "다시 띄우기"}])
    html = nextcard.render([], {}, token="tk")
    assert ('<div class="wf-nx-r far">' in html) == far and ('<div class="wf-nx-r">' in html) != far


def test_부탁_잠금_파일이_없어도_목록이_모르는_띄우기를_안다(conn, road, monkeypatch):  # noqa: F811
    iid = staged(conn, road, "unsure")
    monkeypatch.setattr(dispatch.errand, "used", lambda: False)
    assert issues.launch_marks(conn, [iid], lambda i: "aa")[iid]["launch_shut"] == UNSURE


def test_이슈의_세션을_DB_에서_못_읽으면_목록이_잠근다(conn, road, monkeypatch):  # noqa: F811
    there()
    iid = old(conn, new(conn))
    monkeypatch.setattr(tracker, "sessions_by_issue", lambda *a, **k: (_ for _ in ()).throw(sqlite3.OperationalError("database is locked")))
    assert issues.launch_marks(conn, [iid], lambda i: "aa")[iid]["launch_shut"] == "지금 못 띄운다"


def test_저장소를_못_읽고_고를_PC_도_없어도_접이가_선다(conn, road, monkeypatch):  # noqa: F811
    import repo_pick
    there()
    monkeypatch.setattr(repo_pick, "state", lambda *a, **k: None)
    monkeypatch.setattr(issues, "launch_pcs", lambda *a, **k: issues.LaunchPcs("", "못 띄운다", "", (("-", "관제소 PC", "못 띄운다"),), ""))
    assert "rk-lock" in head(conn, new(conn))[1]


def test_다른_PC_가_없으면_대화의_도장이_거울_폴더를_더_안_본다(monkeypatch):
    import talkview
    asked = []
    monkeypatch.setattr(mirror, "pcs", lambda: asked.append(1) or [])
    rows = sessguard._Rows()
    rows.pcs = []
    assert talkview._away_stamp([], "", rows) == () and asked == []


def test_다른_PC_를_기다리는_동안_그_PC_가_끊기면_지금_띄우기도_잠긴다(conn, road):  # noqa: F811
    """머리의 「지금 띄우기」와 목록 행의 그 줄은 다른 띄우기 단추처럼 까닭과 함께 잠긴다 — 예약 취소는 남는다."""
    import farwait
    signed(conn, "w1")
    there(age=60)
    iid = old(conn, new(conn))
    tracker.update(conn, iid, state="doing")
    farwait.put(conn, iid, pc="w1", why="w1 이 닿지 않는다", at=tracker._now(), round={"reason": "답"})
    line, _fold = head(conn, iid)
    assert "다른 PC 대기" in line and "예약 취소" in line and "?do=now" not in line
    assert re.search(r'<button[^>]*data-dg-dead="now"[^>]*disabled>.*?지금 띄우기</button><span class="dg-hint">w1 이 닿지 않는다', line, re.S)
    row = listed(iid, turn={"kind": "wait"}, launch_shut=SHUT)
    import flow_view
    got = [(k, h) for k, h in flow_view._session_lines(row, "tk", "", datetime.datetime.now()) if k in ("resv", "launch")]
    assert "?do=cancel" in got[0][1] and "?do=now" not in got[0][1]
    assert got[1][0] == "launch" and 'class="wf-shut"' in got[1][1] and SHUT in got[1][1]
    there()                                             # 다시 닿으면 풀린다
    line, _fold = head(conn, iid)
    assert "?do=now" in line and 'data-dg-dead="now"' not in line
