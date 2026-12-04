# tests/test_talk_lines.py
import sessionchat
import sessionchat_data as sd
import tracker
import transcript_data as td


def _ctx(chats=(), lads=None, **kw):
    return sessionchat.LogCtx(iid=7, chats=list(chats), lads=lads or {}, files={}, alive=True,
                              keys=sessionchat._Keys(), **kw)


def test_session_lines_flatten_turns_with_times_and_no_fold():
    rows = []
    for i in range(25):                       # FOLD_TURNS(19) 를 넘는 턴 수 — 대화 면은 접지 않는다
        rows += [td.turn_user(f"q{i}", f"p{i}", ts=td.T(i)), td.answer(f"a{i}", ts=td.T(i)), td.turn_end(ts=td.T(i))]
    lines = sessionchat.session_lines(rows, _ctx())
    says = [ln for ln in lines if ln.kind == "say"]
    assert len(says) == 25 and all(isinstance(ln.ms, int) for ln in says)
    assert [ln.ms for ln in says] == sorted(ln.ms for ln in says)
    assert not any("sc-older" in ln.html for ln in lines)


def test_who_overrides_and_human_class():
    say = sessionchat._say_html({"text": "답", "ts": td.T(1), "uuid": "u1"}, "u1", who="세션 · 2회차")
    assert '<span class="who">세션 · 2회차</span>' in say
    other = sessionchat._other_html({"who": "human", "text": "터미널 글", "ts": td.T(2), "uuid": "u2"}, "u2",
                                    reg=[], names={}, is_console=lambda pid: False)
    assert 'class="ln other human"' in other


def test_mine_line_carries_its_row_sid_outside_the_fingerprint():
    c = {"mid": "c1a2b3c4d", "sid": td.SID, "text": "글", "fids": "", "created": "2026-09-30T11:20:00", "id": 1}
    lad = {"st": "sent", "base": "", "recv": None, "read": None, "ans": None, "first": None, "branch": ""}
    a = sessionchat._mine_html(7, c, lad, {}, key="m:c1a2b3c4d")
    b = sessionchat._mine_html(7, dict(c, sid="x"), lad, {}, key="m:c1a2b3c4d")
    assert f'data-sid="{td.SID}"' in a
    assert a.split('data-h="')[1][:10] == b.split('data-h="')[1][:10]


def test_tool_card_splits_input_and_result_and_caps_at_200():
    e = {"name": "Bash", "id": "t1", "input": {"command": "seq 300"}, "ts": td.T(1), "end_ts": td.T(2),
         "error": False, "result": "\n".join(str(i) for i in range(300))}
    h = sessionchat._tool_html(e, key="t:t1", now_kind="", now_tool_id=None, card=True)
    assert '<div class="blk in">' in h and "seq" in h and "300" in h
    assert "나머지 280줄" in h and "나머지 100줄" in h and "전체 기록에서" not in h
    assert h.count('class="dl ctx"') == 200
    assert 'data-act="tool-all"' not in h                     # sid 를 안 넘기면 [다 보기] 단추가 없다


def test_turn_lines_pass_the_session_id_into_the_full_view_button():
    rows = [td.turn_user("q", "p1", ts=td.T(0)), td.tool_use("Bash", inp={"command": "seq 300"}, ts=td.T(1)),
            td.tool_result(text="\n".join(str(i) for i in range(300)), ts=td.T(2)), td.turn_end(ts=td.T(3))]
    lines = sessionchat.session_lines(rows, _ctx(card=True, sid=td.SID))
    tool = [ln for ln in lines if ln.kind == "tool"]
    assert len(tool) == 1 and f'data-call="{td.SID}:toolu_1"' in tool[0].html


# ── session_view(설계 판정 C1·C2) ───────────────────────────────────────────
def _no_read(_path):
    raise AssertionError("기록을 읽었다")


def _view(conn, iid, **kw):
    return sessionchat.session_view(conn, iid, sd.SID, agents=sd.live(status="idle"), registry=[sd.reg(status="idle")],
                                    now=sd.NOW, **kw)


def test_session_view_same_stamp_returns_early_without_reading_the_transcript(conn, tmp_path, monkeypatch):
    iid = sd.issue_with_session(conn)
    sd.rows_file(tmp_path, monkeypatch, [td.answer("답")])
    st = _view(conn, iid)["st"]
    assert _view(conn, iid, stamp_in=st, tail=_no_read) == {"st": st, "same": True}
    assert _view(conn, iid, stamp_in="0:0:idle")["nl"]["kind"] == "idle"


def test_session_view_light_shape_skips_now_line_and_keeps_rows_given(conn, tmp_path, monkeypatch):
    iid = sd.issue_with_session(conn)
    sd.rows_file(tmp_path, monkeypatch, [td.answer("답")])
    tracker.add_session_chat(conn, iid, sd.SID, "c1a2b3c4d", "socket", "글", [])
    rows = [td.answer("주어진 행")]
    v = _view(conn, iid, rows=rows, full=False, tail=_no_read)
    assert v["rows"] is rows and v["team"] is False and v["files"] == {} and v["reg_rows"] == [sd.reg(status="idle")]
    assert [c["mid"] for c in v["chats"]] == ["c1a2b3c4d"] and "c1a2b3c4d" in v["lads"]
    assert not {"st", "nl", "prow", "term", "late"} & set(v)
    assert sessionchat.session_view(conn, iid + 1, sd.SID, agents=None, registry=[]) is None


def test_session_lines_put_unread_text_last_with_its_created_time_and_name():
    c = {"mid": "c1a2b3c4d", "sid": td.SID, "text": "글", "fids": "", "created": "2026-09-30T11:20:00", "id": 1}
    lad = {"st": "sent", "base": "", "recv": None, "read": None, "ans": None, "first": None, "branch": ""}
    rows = [td.turn_user("발사", "p0", ts=td.T(0)), td.answer("a", ts=td.T(1)), td.turn_end(ts=td.T(2))]
    lines = sessionchat.session_lines(rows, _ctx([c], {"c1a2b3c4d": lad}, prompt_head="발사 글 — ",
                                                 mine_who=lambda row: "폰에서 보낸 글"))
    assert [ln.kind for ln in lines] == ["prompt", "say", "end", "mine"]
    assert "발사 글 — 발사" in lines[0].html and "폰에서 보낸 글" in lines[-1].html
    assert lines[-1].ms == sessionchat._local_ms(c["created"]) and lines[-1].key == "m:c1a2b3c4d"


def test_say_paints_fences_only_on_the_talk_face():
    rows = [td.turn_user("q", "p1", ts=td.T(0)), td.answer('```json\n{"a": 1}\n```', ts=td.T(1)), td.turn_end(ts=td.T(2))]
    talk = [ln for ln in sessionchat.session_lines(rows, _ctx(card=True)) if ln.kind == "say"]
    old = [ln for ln in sessionchat.session_lines(rows, _ctx(card=False)) if ln.kind == "say"]
    assert len(talk) == 1 and 'class="cblk"' in talk[0].html and "<pre><code>" not in talk[0].html
    assert len(old) == 1 and 'class="cblk"' not in old[0].html and "<pre><code>" in old[0].html
