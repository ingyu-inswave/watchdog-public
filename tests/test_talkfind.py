"""대화 면 「이 대화에서 찾기」(`talkfind`, 이슈 #20301 — 설계 `specs/2026-12-11-20253-pan3-relay-and-find.md` 4.1·7절 「나」).

낱말 모두 맞추기·대소문자 · 글과 도구 거르기와 도구 쪽 수 · 내 글과 전사 사람 줄이 한 번만 맞는다 · 줄 열쇠가 흐름의 `data-k` 와
같다 · 200곳 상한과 `total` · 시간 상한 · 못 읽은 회차. 시각은 지금 기준 상대값이다(`talk_data.loc`·`z`)."""
import json
import re

import pytest

import console
import sessionchat_data as sd
import talk_data as tk
import talkfind
import talkview
import tracker
import transcript_data as td
from helpers import LiveConsole


def _mark(iid, mid):
    """콘솔이 세션에 넘긴 내 글의 전사 머리(`transcript.MARK_RE`)."""
    return f"[관제소 이슈 #{iid} 대화 {mid} · 사용자가 보냄 · 12-11 10:00]\n"


def _said(text, sec, uuid, *more):
    """세션 답 행 — 글 블록 하나(`more` 가 있으면 글 블록을 더 단다), uuid 를 단다."""
    r = td.answer(text, ts=tk.z(sec))
    r["uuid"] = uuid
    r["message"]["content"] += [{"type": "text", "text": t} for t in more]
    return r


def _tool(name, tid, inp, out, sec):
    a = td.tool_use(name, tid, inp, ts=tk.z(sec))
    a["uuid"] = f"a-{tid}"
    b = td.tool_result(tid, out, ts=tk.z(sec + 1))
    b["uuid"] = f"r-{tid}"
    return [a, b]


def _drawn(conn, iid, sid):
    """흐름이 그리는 줄 열쇠 — 첫 회차부터 연 창(`frm=loc(0)`)의 `data-k` 전부."""
    _code, h = talkview.render_flow(conn, iid, sid=sid, frm=tk.loc(0), token="t", agents={}, registry=[])
    return set(re.findall(r'data-k="([^"]*)"', h))


def _find(conn, iid, q, scope="text", **kw):
    return talkfind.find(conn, iid, q, scope, agents={}, registry=[], **kw)


def test_all_words_in_one_block_and_case(tmp_path, monkeypatch):
    conn = tracker.connect()
    iid = tracker.create(conn, "낱말", size="S")
    s1, _ = tk.session(conn, iid, 0, n=1)
    tk.transcript(tmp_path, monkeypatch, s1, [
        td.turn_user("일", "p1", ts=tk.z(1)),
        _said("Merge Queue 에 올렸다 — 10초를 기다려야 한다", 10, "u-a"),
        _said("merge 만", 20, "u-b"),
        _said("큐 만", 30, "u-c")])
    assert [h["k"] for h in _find(conn, iid, "merge 10초")["hits"]] == ["u-a"]
    assert [h["k"] for h in _find(conn, iid, "MERGE")["hits"]] == ["u-b", "u-a"]          # 새 것부터
    got = _find(conn, iid, "merge 10초")
    assert got["hits"][0]["round_at"] == got["rounds"][0]["at"]                          # 회차 머리 시작 시각(판단 21)
    assert _find(conn, iid, "merge 큐")["hits"] == []                                     # 두 블록에 나뉘면 안 맞는다
    assert _find(conn, iid, "queue merge")["total"] == 1                                  # 낱말 차례는 상관없다
    got = _find(conn, iid, "  ")
    assert (got["hits"], got["total"], got["text_hits"], got["tool_hits"]) == ([], 0, 0, 0)


def test_tool_filter_and_counts_always(tmp_path, monkeypatch):
    conn = tracker.connect()
    iid = tracker.create(conn, "도구", size="S")
    s1, _ = tk.session(conn, iid, 0, n=1)
    tk.transcript(tmp_path, monkeypatch, s1, [
        td.turn_user("일", "p1", ts=tk.z(1)),
        *_tool("Bash", "t1", {"command": "grep -rn needle src"}, "src/a.py:3: needle here", 10),
        *_tool("Read", "t2", {"file_path": "/x"}, "only the result has needle", 20),
        _said("세션도 needle 을 말했다", 30, "u-s")])
    text = _find(conn, iid, "needle")
    assert [h["k"] for h in text["hits"]] == ["u-s"] and (text["text_hits"], text["tool_hits"], text["total"]) == (1, 2, 1)
    tool = _find(conn, iid, "needle", "tool")
    assert [h["k"] for h in tool["hits"]] == ["t:t2", "t:t1"] and tool["total"] == 2 and tool["text_hits"] == 1
    t2, t1 = tool["hits"]
    assert (t1["who"], t1["tool_name"], t1["tool_part"]) == ("tool", "Bash", "both")      # 호출과 결과가 한 줄 — 한 번
    assert (t2["tool_name"], t2["tool_part"]) == ("Read", "result")                       # 결과 이름은 앞 호출 행에서
    both = _find(conn, iid, "needle", "all")
    assert [h["k"] for h in both["hits"]] == ["u-s", "t:t2", "t:t1"] and both["total"] == 3
    assert [h["who"] for h in both["hits"]] == ["session", "tool", "tool"]
    assert _find(conn, iid, "needle", "nonsense")["scope"] == "text"                      # 모르는 범위는 글


def test_my_message_hits_once_not_again_as_transcript_line_or_log(tmp_path, monkeypatch):
    """흐름은 내 글을 전사의 사람 줄(표지 든 줄)과 겹쳐 말풍선 하나로 그리고 그 `[대화]` 로그를 뺀다 — 찾기도 한 번만 맞는다."""
    conn = tracker.connect()
    iid = tracker.create(conn, "내 글", size="S")
    s1, _ = tk.session(conn, iid, 0, n=1)
    tk.chat(conn, iid, 10, s1, "c0000000a", "벚꽃 사진을 찾아 줘")
    lid = tk.log(conn, iid, 10, "[대화] 세션 x ← 글 10자, 이미지 0장 (c0000000a, socket)", src="web")
    tk.transcript(tmp_path, monkeypatch, s1, [
        td.turn_user("일", "p1", ts=tk.z(1)),
        td.turn_user(_mark(iid, "c0000000a") + "벚꽃 사진을 찾아 줘", "p2", ts=tk.z(11), uuid="u-mine"),
        _said("벚꽃 사진은 없다", 20, "u-say")])
    got = _find(conn, iid, "벚꽃 사진")
    assert [(h["k"], h["who"]) for h in got["hits"]] == [("u-say", "session"), ("m:c0000000a", "me")]
    assert got["hits"][1]["label"] == "내 글" and got["hits"][1]["round"] == 1
    assert _find(conn, iid, "이미지")["hits"] == []                                        # 빠진 로그는 안 맞는다
    drawn = _drawn(conn, iid, s1)
    assert "m:c0000000a" in drawn and f"h:log:{lid}" not in drawn and "u-mine" not in drawn


def test_message_of_a_round_without_transcript_hits_as_its_log(tmp_path, monkeypatch):
    """기록이 없는(보관 지난) 회차의 글은 말풍선이 안 서고 `[대화]` 로그가 이력 줄로 남는다 — 그 로그가 맞는다."""
    conn = tracker.connect()
    iid = tracker.create(conn, "옛 회차", size="S")
    s1, _ = tk.session(conn, iid, 0, n=1)                                   # 기록 없음
    s2, _ = tk.session(conn, iid, 100, n=2)
    tk.transcript(tmp_path, monkeypatch, s2, [td.turn_user("일", "p2", ts=tk.z(101))])
    tk.chat(conn, iid, 10, s1, "c0000000a", "옛 글")
    lid = tk.log(conn, iid, 10, "[대화] 세션 x ← 글 2자, 이미지 0장 (c0000000a, socket)", src="web")
    got = _find(conn, iid, "이미지")
    assert [(h["k"], h["who"], h["round"]) for h in got["hits"]] == [(f"h:log:{lid}", "log", 1)]
    assert _find(conn, iid, "옛 글")["hits"] == []                                          # 말풍선이 없는 글은 안 맞는다
    assert f"h:log:{lid}" in _drawn(conn, iid, s2)


def test_every_hit_key_is_a_data_k_the_flow_draws(tmp_path, monkeypatch):
    """줄 열쇠가 흐름의 `data-k` 와 같다 — 세션 글(한 행 두 블록이면 `~2`)·발사 글·터미널 사람 줄·다른 세션 글·도구·내 글·기록·결정·
    결정 카드 글·첨부, 두 회차에 걸쳐."""
    conn = tracker.connect()
    iid = tracker.create(conn, "열쇠", size="S")
    s1, _ = tk.session(conn, iid, 0, n=1)
    s2, _ = tk.session(conn, iid, 200, n=2)
    tk.chat(conn, iid, 30, s1, "c0000000a", "꽃 보낸 글")
    tk.chat(conn, iid, 210, s2, "c0000000b", "꽃 둘째 글")
    lid = tk.log(conn, iid, 40, "[판 밖 발사] 꽃 기록 줄")
    did = tracker.add_decision(conn, iid, title="꽃 결정", body="", options=["가", "나"], at=tk.loc(50))
    did2 = tracker.add_decision(conn, iid, title="고를 것", body="", options=["가", "나"], at=tk.loc(60))
    tracker.answer_decision(conn, did2, answer="꽃 쓴 답", answer_opt=None, by="user", at=tk.loc(70))
    fid = tracker.add_file(conn, iid, "꽃.txt", 10)
    conn.execute("UPDATE issue_file SET created=? WHERE id=?", (tk.loc(80), fid))
    conn.commit()
    tk.transcript(tmp_path, monkeypatch, s1, [
        td.turn_user("꽃 발사 글", "p1", ts=tk.z(1), uuid="u-prompt"),
        _said("꽃 첫 블록", 10, "u-two", "꽃 둘째 블록"),
        td.turn_user("꽃 터미널에서", "p1", ti=2, ts=tk.z(20), uuid="u-term"),
        td.turn_user(_mark(iid, "c0000000a") + "꽃 보낸 글", "p3", ts=tk.z(31), uuid="u-mark"),
        *_tool("Bash", "t1", {"command": "echo 꽃"}, "꽃", 35),
        *_tool("Bash", "t1b", {"command": "echo 꽃꽃"}, "꽃", 37),                          # 앞 줄과 묶음 하나가 된다
        dict(td.queued("꽃 다른 세션", ts=tk.z(90)), uuid="u-peer")])
    tk.transcript(tmp_path, monkeypatch, s2, [
        td.turn_user("일", "p9", ts=tk.z(201), uuid="u-p9"),
        td.turn_user(_mark(iid, "c0000000b") + "꽃 둘째 글", "p10", ts=tk.z(211), uuid="u-mark2"),
        _said("꽃 둘째 회차", 220, "u-r2")])
    got = _find(conn, iid, "꽃", "all")
    keys = {h["k"] for h in got["hits"]}
    want = {"u-prompt", "u-two", "u-two~2", "u-term", "m:c0000000a", "t:t1", "t:t1b", "u-peer", "m:c0000000b", "u-r2",
            f"h:log:{lid}", f"m:dec-{did2}", f"a:{fid}"}
    assert want <= keys, want - keys
    assert any(k.startswith("h:dec_q") for k in keys)
    assert len(keys) == len(got["hits"])                                                    # 한 줄은 한 번
    drawn = _drawn(conn, iid, s2)
    assert keys <= drawn, keys - drawn
    assert "b:t1" in drawn                                                                  # 묶음 안 도구 줄도 제 열쇠를 단다
    who = {h["k"]: h["who"] for h in got["hits"]}
    assert (who["u-prompt"], who["u-term"], who["u-peer"], who[f"h:log:{lid}"], who[f"m:dec-{did2}"]) == (
        "session", "me", "session", "log", "me")
    rounds = {h["k"]: h["round"] for h in got["hits"]}
    assert (rounds["u-two"], rounds["u-r2"], rounds[f"a:{fid}"]) == (1, 2, 1)
    assert [r["n"] for r in got["rounds"]] == [1, 2] and all(r["drawable"] for r in got["rounds"])
    assert did                                                                              # 답 없는 결정은 물음 줄로 맞는다


def test_not_drawn_rows_are_not_found(tmp_path, monkeypatch):
    """하위 세션 줄·thinking·`<system-reminder>`·스킬 본문·`isMeta` 줄·Esc 끊김 줄은 흐름이 안 그리니 찾지 않는다."""
    conn = tracker.connect()
    iid = tracker.create(conn, "경계", size="S")
    s1, _ = tk.session(conn, iid, 0, n=1)
    side = _said("zebra 하위 세션", 10, "u-side")
    side["isSidechain"] = True
    think = _said("말", 20, "u-think")
    think["message"]["content"][0]["thinking"] = "zebra 생각"
    tk.transcript(tmp_path, monkeypatch, s1, [
        td.turn_user("일 <system-reminder>zebra 알림</system-reminder>", "p1", ts=tk.z(1), uuid="u-p"),
        side, think,
        td.turn_user("Base directory for this skill: zebra", "p2", ts=tk.z(30), uuid="u-skill"),
        td.turn_user("zebra 메타", "p3", ts=tk.z(40), uuid="u-meta", meta=True, kind=""),
        dict(td.user("[Request interrupted by user] zebra", ts=tk.z(50)), uuid="u-esc")])
    got = _find(conn, iid, "zebra", "all")
    assert got["hits"] == [] and got["text_hits"] == 0


def test_cap_200_and_total(tmp_path, monkeypatch):
    conn = tracker.connect()
    iid = tracker.create(conn, "상한", size="S")
    s1, _ = tk.session(conn, iid, 0, n=1)
    tk.transcript(tmp_path, monkeypatch, s1, [td.turn_user("일", "p1", ts=tk.z(1))]
                  + [_said(f"같은 말 {i}", 10 + i, f"u-{i}") for i in range(250)])
    got = _find(conn, iid, "같은 말")
    assert (len(got["hits"]), got["total"], got["capped"], got["text_hits"]) == (talkfind.CAP, 250, True, 250)
    assert got["hits"][0]["k"] == "u-249" and got["hits"][-1]["k"] == "u-50"              # 새 것부터
    assert _find(conn, iid, "같은 말 7")["capped"] is False


def test_time_cap_returns_what_it_found_newest_round_first(tmp_path, monkeypatch):
    conn = tracker.connect()
    iid = tracker.create(conn, "시간", size="S")
    s1, _ = tk.session(conn, iid, 0, n=1)
    s2, _ = tk.session(conn, iid, 100, n=2)
    tk.transcript(tmp_path, monkeypatch, s1, [_said("고래 하나", 10, "u-1")])
    tk.transcript(tmp_path, monkeypatch, s2, [_said("고래 둘", 110, "u-2")])
    ticks = iter(range(100))
    got = _find(conn, iid, "고래", clock=lambda: next(ticks), budget=1)
    assert got["partial"] is True and [h["k"] for h in got["hits"]] == ["u-2"]
    assert _find(conn, iid, "고래")["partial"] is False and _find(conn, iid, "고래")["total"] == 2


def test_unreadable_round_is_skipped_and_reported(tmp_path, monkeypatch):
    conn = tracker.connect()
    iid = tracker.create(conn, "못 읽음", size="S")
    s1, _ = tk.session(conn, iid, 0, n=1)
    s2, _ = tk.session(conn, iid, 100, n=2)
    p1 = tk.transcript(tmp_path, monkeypatch, s1, [_said("고래 하나", 10, "u-1")])
    tk.transcript(tmp_path, monkeypatch, s2, [_said("고래 둘", 110, "u-2")])
    gone = tmp_path / "dir-not-file"
    gone.mkdir()
    real = {s1: str(gone), s2: str(p1).replace(s1, s2)}
    got = _find(conn, iid, "고래", path_for=lambda sid: real.get(sid))
    assert got["unread_rounds"] == [1] and [h["k"] for h in got["hits"]] == ["u-2"] and got["partial"] is False


def test_excerpt_keeps_head_tag_and_sixteen_before():
    text = "[판 밖 발사] " + "가" * 60 + " 고래 " + "나" * 300
    ex = talkfind.excerpt(text, ["고래"])
    assert ex.startswith("[판 밖 발사] …" + "가" * 15 + " 고래") and ex.endswith("…")
    assert len(ex) <= len("[판 밖 발사] …") + talkfind.EXCERPT + 1
    assert talkfind.excerpt("짧은 고래 글", ["고래"]) == "짧은 고래 글"
    long = "앞" * 3000 + "고래" + "뒤" * 3000
    b = talkfind.body(long, ["고래"])
    assert "고래" in b and b.startswith("…") and len(b) <= talkfind.BODY + 2


def test_token_prefilter_is_a_necessary_condition():
    """바이트 거름은 맞을 줄을 버리지 않는다 — ASCII 대소문자·한글·ASCII 밖 대소문자 글자·이스케이프 글자."""
    for word, line in (("merge", "MeRgE"), ("꽃", "꽃"), ("café", "CAFÉ"), ('a"b', 'a"b'), ("c:\\x", "C:\\X")):
        raw = json.dumps({"t": f"앞 {line} 뒤"}, ensure_ascii=False).encode()
        tok = talkfind._token(word.lower())
        assert tok in raw.lower(), (word, tok)


def test_prefilter_keeps_quoted_words_in_nested_tool_input(tmp_path, monkeypatch):
    """중첩 도구 입력(TodoWrite 꼴)은 찾을 글에 `json.dumps` 로 들고 전사 줄에는 이스케이프 없는 JSON 그대로다 — 따옴표·역슬래시가
    든 낱말이 바이트 거름에서 버려지지 않는다(거름 없이 맞는 수와 같다)."""
    conn = tracker.connect()
    iid = tracker.create(conn, "할 일", size="S")
    s1, _ = tk.session(conn, iid, 0, n=1)
    todos = {"todos": [{"content": "고래 세기", "status": "done"}, {"content": "c:\\x 지우기", "status": "pending"}]}
    tk.transcript(tmp_path, monkeypatch, s1, [_said("시작", 5, "u-0"), *_tool("TodoWrite", "t1", todos, "ok", 10)])
    for q in ('"done"', '{"content":', '"status":', "고래"):
        got = _find(conn, iid, q, "tool")
        assert [h["k"] for h in got["hits"]] == ["t:t1"] and got["tool_hits"] == 1, q
    for word in ('"done"', '{"content":', 'a\\b"c'):
        assert talkfind._token(word) in json.dumps(todos, ensure_ascii=False).encode() or word == 'a\\b"c', word
    assert talkfind._token('a\\b"cd') == b"cd"


@pytest.fixture
def env(monkeypatch):
    monkeypatch.setattr(console, "_read_token", lambda: "tok")
    monkeypatch.setattr(console, "_agents_or_none", lambda: (sd.live(), ""))
    monkeypatch.setattr(console, "peek_agents", lambda max_age=None: (sd.live(), 0))
    monkeypatch.setattr(console, "_registry_or_none", lambda: ([], ""))
    monkeypatch.setattr(console, "_agents_refresh_bg", lambda min_gap=0.0: None)


def test_route_get_find_writes_nothing(env, tmp_path, monkeypatch):
    conn = tracker.connect()
    iid = tracker.create(conn, "길", size="S")
    s1, _ = tk.session(conn, iid, 0, n=1)
    tk.transcript(tmp_path, monkeypatch, s1, [_said("고래 노래", 10, "u-1"), *_tool("Bash", "t1", {"command": "고래"}, "", 20)])
    assert console.parse_issue_path(f"/issues/{iid}/talk/find") == (iid, "talk/find")
    snap = lambda: tuple(conn.execute(f"SELECT COUNT(*), MAX(id) FROM {t}").fetchone()
                         for t in ("issue_session_chat", "issue_log"))
    before = snap()
    with LiveConsole() as c:
        code, hdrs, body = c.request("GET", f"/issues/{iid}/talk/find?q=%EA%B3%A0%EB%9E%98&scope=all")
        code2, _h2, body2 = c.request("GET", f"/issues/{iid}/talk/find?q=&scope=tool")
        code3, _h3, _b3 = c.request("GET", "/issues/987654/talk/find?q=x")
    assert code == 200 and hdrs["content-type"] == "application/json; charset=utf-8"
    got = json.loads(body)
    assert [h["k"] for h in got["hits"]] == ["t:t1", "u-1"] and (got["text_hits"], got["tool_hits"]) == (1, 1)
    assert set(got) >= {"hits", "total", "text_hits", "tool_hits", "capped", "partial", "unread_rounds"}
    assert set(got["hits"][0]) >= {"round", "sid8", "k", "at", "who", "tool_name", "excerpt", "body"}
    assert code2 == 200 and json.loads(body2)["hits"] == [] and json.loads(body2)["scope"] == "tool"
    assert code3 == 404
    assert snap() == before
