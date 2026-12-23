"""대화 면 흐름 조립(`talkflow.build`, 이슈 #2245 설계 6.2~6.4·판단 6·7·11·27·58) — 이력·세션 줄을 시각 순으로, 이음매·겹침·
묶음·배치 접힘. 조립은 아무것도 쓰지 않고 `commits.discover` 를 부르지 않는다."""
import os

import chain_state
import commits
import config
import fieldstart
import issues
import secretary_ledger
import talkflow
import talk_data as tk
import timeline
import tracker
import transcript_data as td


def _kinds(f):
    return [(it["kind"], it.get("key", "")) for it in f["items"]]


def _hist_logs(f):
    return {it["ev"]["row"]["id"] for it in f["items"] if it["kind"] == "hist" and it["ev"]["kind"] == "log"}


def test_overlap_interleaves_by_time_and_names_rounds(tmp_path, monkeypatch):
    conn = tracker.connect()
    iid = tracker.create(conn, "겹침", size="S")
    s1, _ = tk.session(conn, iid, 0, n=1)
    s2, _ = tk.session(conn, iid, 100, n=2)
    tk.transcript(tmp_path, monkeypatch, s1, [td.answer("일 말", ts=tk.z(50)), td.answer("일 끝말", ts=tk.z(130))])
    tk.transcript(tmp_path, monkeypatch, s2, [td.answer("이 말", ts=tk.z(110))])
    f = talkflow.build(conn, iid, frm=tk.loc(0))
    says = [it["line"].html for it in f["items"] if it["kind"] == "line" and it["line"].kind == "say"]
    assert ["일 말" in says[0], "이 말" in says[1], "일 끝말" in says[2]] == [True, True, True]
    assert "세션 · 2회차" in says[1] and "세션 · 1회차" in says[2]
    seam2 = next(it for it in f["items"] if it["kind"] == "seam" and it["th"]["n"] == 2)
    assert seam2["sub"].startswith("1회차는 ") and "겹친 30초" in seam2["sub"]


def test_same_second_order_is_stable(tmp_path, monkeypatch):
    conn = tracker.connect()
    iid = tracker.create(conn, "같은 초", size="S")
    s1, _ = tk.session(conn, iid, 0, n=1)
    tk.log(conn, iid, 20, "기록 한 줄")
    tk.transcript(tmp_path, monkeypatch, s1, [td.answer("답", ts=tk.z(20))])
    a = _kinds(talkflow.build(conn, iid))
    assert a == _kinds(talkflow.build(conn, iid))
    assert [k for k, _ in a].index("hist") < [k for k, _ in a].index("line")


def _tail_kinds(f):
    """항목의 종류 — 등록 줄은 뺀다(이슈를 지금 만들어 늘 맨 끝이다)."""
    got = [it["ev"]["kind"] if it["kind"] == "hist" else it["line"].kind if it["kind"] == "line" else it["kind"] for it in f["items"]]
    return [k for k in got if k != "create"]


def test_round_end_stands_after_the_last_line_of_its_session(tmp_path, monkeypatch):
    """회차 끝 시각은 초까지라, 같은 초에 쓴 답과 턴 끝 줄보다 앞에 섰다(이슈 #20637). 뒤에 온 이력은 그대로 뒤다."""
    conn = tracker.connect()
    iid = tracker.create(conn, "회차 끝", size="S")
    s1, _ = tk.session(conn, iid, 0, n=1)
    tk.log(conn, iid, 30, "[진행] 끝난 뒤의 기록")
    at = tk.z(20).replace(".000Z", ".850Z")
    tk.transcript(tmp_path, monkeypatch, s1, [td.turn_user("일", "p1", ts=tk.z(19)), td.answer("답", ts=at), td.turn_end(ts=at)])
    f = talkflow.build(conn, iid, agents={})
    assert _tail_kinds(f)[-4:] == ["say", "end", "round_end", "log"]
    end = next(it for it in f["items"] if it["kind"] == "hist" and it["ev"]["kind"] == "round_end")
    assert end["ev"]["at"] == tk.loc(20) and end["ms"] == tk.ms(20) + 850


def test_round_end_follows_the_record_when_the_provider_is_stale(tmp_path, monkeypatch):
    """세션 제공자가 센 마지막 활동이 기록보다 이르면(집계가 늦다) 기록의 마지막 줄이 끝이다 — 화면의 시각도 그것이다. 끝난 세션에
    나중에 보낸 글은 끝을 미루지 않는다."""
    conn = tracker.connect()
    iid = tracker.create(conn, "늦은 집계", size="S")
    s1, _ = tk.session(conn, iid, 0, n=1)
    tk.chat(conn, iid, 90, s1, "late0001", "끝난 뒤 보낸 글")
    monkeypatch.setattr(timeline.sessionref, "get", lambda: type("P", (), {
        "by_id": staticmethod(lambda sids: {s1: {"last_activity_at": tk.z(10)}})}))
    tk.transcript(tmp_path, monkeypatch, s1, [td.turn_user("일", "p1", ts=tk.z(5)), td.answer("답", ts=tk.z(40)), td.turn_end(ts=tk.z(41))])
    f = talkflow.build(conn, iid, agents={})
    kinds = _tail_kinds(f)
    assert kinds.index("end") < kinds.index("round_end") < kinds.index("mine")
    assert next(it for it in f["items"] if it["kind"] == "hist" and it["ev"]["kind"] == "round_end")["ev"]["at"] == tk.loc(41)


def test_bundles_cut_at_say_error_and_running(tmp_path, monkeypatch):
    conn = tracker.connect()
    iid = tracker.create(conn, "묶음", size="S")
    s1, _ = tk.session(conn, iid, 0, n=1)
    rows = [td.turn_user("일", "p1", ts=tk.z(1))]
    for i, err in ((1, False), (2, False), (3, True), (4, False), (5, False)):
        rows += [td.tool_use("Bash", f"t{i}", ts=tk.z(10 + i)), td.tool_result(f"t{i}", ts=tk.z(10 + i), error=err)]
    rows += [td.answer("중간 말", ts=tk.z(30)), td.tool_use("Bash", "t6", ts=tk.z(31))]       # t6 은 도는 중
    tk.transcript(tmp_path, monkeypatch, s1, rows)
    f = talkflow.build(conn, iid)
    bundles = [it for it in f["items"] if it["kind"] == "bundle"]
    assert [len(b["lines"]) for b in bundles] == [2, 2] and bundles[0]["key"] == "b:t1"


def test_image_read_cuts_bundle(tmp_path, monkeypatch):
    """그림 든 Read 는 묶음에 들지 않고 혼자 선다 — 앞뒤 글 Read 묶음이 둘로 갈린다(판단 6 보탬, 설계 6.9)."""
    conn = tracker.connect()
    iid = tracker.create(conn, "그림 묶음", size="S")
    s1, _ = tk.session(conn, iid, 0, n=1)
    rows = [td.turn_user("일", "p1", ts=tk.z(1))]
    for i in range(1, 6):
        imgs = [("image/png", "iVBORw0KGgo=")] if i == 3 else ()
        rows += [td.tool_use("Read", f"t{i}", {"file_path": f"/srv/a{i}.png"}, ts=tk.z(10 + i)),
                 td.tool_result(f"t{i}", "" if imgs else "글", ts=tk.z(10 + i), images=imgs)]
    tk.transcript(tmp_path, monkeypatch, s1, rows)
    f = talkflow.build(conn, iid)
    bundles = [it for it in f["items"] if it["kind"] == "bundle"]
    assert [[ln.entry["id"] for ln in b["lines"]] for b in bundles] == [["t1", "t2"], ["t4", "t5"]]
    alone = [it for it in f["items"] if it["kind"] == "line" and it["line"].kind == "tool"]
    assert [it["line"].entry["id"] for it in alone] == ["t3"] and "/talk/img?" in alone[0]["line"].html


def test_read_of_a_photo_sent_to_another_session_is_one_line(tmp_path, monkeypatch):
    """1회차에 보낸 사진을 2회차가 Read 해도 그림을 다시 그리지 않는다 — 「읽은 그림」 짝은 이슈 전체의 보낸 글이다(Task 4 고침 1,
    판단 18). 대화로 안 보낸 이슈 첨부를 Read 하면 「(첨부)」 한 줄."""
    import issue_file
    conn = tracker.connect()
    iid = tracker.create(conn, "회차 넘은 사진", size="S")
    s1, _ = tk.session(conn, iid, 0, n=1)
    s2, _ = tk.session(conn, iid, 100, n=2, origin="inherit")
    photo = tracker.add_file(conn, iid, "현장.jpg", 10)
    att = tracker.add_file(conn, iid, "로그 화면.png", 10)
    tk.chat(conn, iid, 30, s1, "c0000000d", "사진 봐", fids=(photo,))
    tk.transcript(tmp_path, monkeypatch, s1, [td.answer("받았다", ts=tk.z(40))])
    img = [("image/png", "iVBORw0KGgo=")]
    tk.transcript(tmp_path, monkeypatch, s2, [
        td.turn_user("이어서", "p2", ts=tk.z(110)),
        td.tool_use("Read", "t1", {"file_path": issue_file.path_for(iid, photo)}, ts=tk.z(120)),
        td.tool_result("t1", "", ts=tk.z(121), images=img),
        td.tool_use("Read", "t2", {"file_path": issue_file.path_for(iid, att)}, ts=tk.z(122)),
        td.tool_result("t2", "", ts=tk.z(123), images=img)])
    f = talkflow.build(conn, iid, frm=tk.loc(0))
    tools = {it["line"].entry["id"]: it["line"].html for it in f["items"]
             if it["kind"] == "line" and it["line"].kind == "tool"}
    hms = tk.loc(30)[11:19]
    assert f"읽은 그림: 현장.jpg (<time>{hms}</time> 내 글)" in tools["t1"] and "/talk/img" not in tools["t1"]
    assert "읽은 그림: 로그 화면.png (첨부)" in tools["t2"] and "/talk/img" not in tools["t2"]


def test_tool_card_full_view_button_carries_its_session_id(tmp_path, monkeypatch):
    conn = tracker.connect()
    iid = tracker.create(conn, "전문", size="S")
    s1, _ = tk.session(conn, iid, 0, n=1)
    tk.transcript(tmp_path, monkeypatch, s1, [
        td.turn_user("일", "p1", ts=tk.z(1)), td.tool_use("Bash", "t1", inp={"command": "seq 300"}, ts=tk.z(10)),
        td.tool_result("t1", "\n".join(str(i) for i in range(300)), ts=tk.z(11))])
    f = talkflow.build(conn, iid)
    tools = [it["line"].html for it in f["items"] if it["kind"] == "line" and it["line"].kind == "tool"]
    assert len(tools) == 1 and f'data-call="{s1}:t1"' in tools[0]


def test_attachments_skip_chat_files_and_evidence_and_commit_memo_is_read_only(tmp_path, monkeypatch):
    conn = tracker.connect()
    iid = tracker.create(conn, "첨부", size="S")
    s1, _ = tk.session(conn, iid, 0, n=1)
    keep = tracker.add_file(conn, iid, "로그.txt", 10)
    sent = tracker.add_file(conn, iid, "보낸.png", 10)
    ev = tracker.add_file(conn, iid, "증적.png", 10)
    conn.execute("UPDATE issue_file SET evidence=1 WHERE id=?", (ev,))
    conn.execute("UPDATE issue_file SET created=?", (tk.loc(5),))
    conn.commit()
    tk.chat(conn, iid, 6, s1, "c0000000d", "", fids=(sent,))
    monkeypatch.setattr(commits, "discover", lambda iid: (_ for _ in ()).throw(AssertionError("discover")))
    f = talkflow.build(conn, iid, frm=tk.loc(0))
    assert [it["row"]["id"] for it in f["items"] if it["kind"] == "attach"] == [keep]


def test_merge_wait_and_remainder_pairs_disappear_from_items(tmp_path, monkeypatch):
    conn = tracker.connect()
    iid = tracker.create(conn, "짝", size="S")
    s1, b1 = tk.session(conn, iid, 0, n=1)
    s2, b2 = tk.session(conn, iid, 100, n=2, origin="inherit")
    tracker.lease_add(conn, iid, "relay", b1, b2)
    rid = conn.execute("INSERT INTO merge_request(issue_id, branch, state, created, updated) VALUES (?,?,?,?,?)",
                       (iid, "worktree-x", "waiting", tk.loc(30), tk.loc(30))).lastrowid
    conn.commit()
    wait = tk.log(conn, iid, 30, f"[머지 대기] 큐 {rid} 판 worktree-x — 앞 0건")
    plain = tk.log(conn, iid, 40, "보통 기록")
    rest = tk.log(conn, iid, 90, "[잔여 본문] 넘길 것", session=b1)
    tk.transcript(tmp_path, monkeypatch, s1, [td.answer("일", ts=tk.z(20))])
    tk.transcript(tmp_path, monkeypatch, s2, [td.answer("이", ts=tk.z(120))])
    f = talkflow.build(conn, iid, frm=tk.loc(0))
    assert _hist_logs(f) & {wait, plain, rest} == {plain}
    assert any(it["kind"] == "hist" and it["ev"]["kind"] == "merge" for it in f["items"])
    seam2 = next(it for it in f["items"] if it["kind"] == "seam" and it["th"]["n"] == 2)
    assert seam2["text_log"]["id"] == rest and seam2["ho"] == ""
    seam1 = next(it for it in f["items"] if it["kind"] == "seam" and it["th"]["n"] == 1)
    assert seam1["text_log"] is None and seam1["ho"] == ""


def _handoffs(tmp_path, monkeypatch, conn, iid):
    """인계로 이은 세 회차 → `build` 의 인계 이음매 `ho` 를 회차 차례로."""
    s = [tk.session(conn, iid, 100 * (n - 1), n=n, **({"origin": "inherit"} if n > 1 else {})) for n in (1, 2, 3)]
    for n, (sid, _bg) in enumerate(s):
        tk.transcript(tmp_path, monkeypatch, sid, [td.answer("일", ts=tk.z(100 * n + 10))])
    f = talkflow.build(conn, iid, frm=tk.loc(0))
    return [it["ho"] for it in f["items"] if it["kind"] == "seam" and it["th"]["seam"] == "handoff"]


def test_handoff_seam_links_only_while_the_file_is_there(tmp_path, monkeypatch):
    """링크는 읽기 화면이 열리는 동안만 선다(이슈 #20640) — 워크트리가 지워지면 「지금 찾을 수 없다」다."""
    conn = tracker.connect()
    iid = tracker.create(conn, "보통", size="S")
    repo = tmp_path / "repo"
    path = repo / ".claude" / "worktrees" / f"i{iid}-x" / "HANDOFF.md"
    path.parent.mkdir(parents=True)
    path.write_text("넘길 것")
    monkeypatch.setattr(config, "MERGE_REPOS", {"t": {"path": str(repo)}})
    assert _handoffs(tmp_path, monkeypatch, conn, iid) == ["gone", "file"]
    assert issues.render_handoff(iid)[0] == 200
    path.unlink()
    f = talkflow.build(conn, iid, frm=tk.loc(0))
    assert [it["ho"] for it in f["items"] if it["kind"] == "seam" and it["th"]["n"] == 3] == ["gone"]
    assert issues.render_handoff(iid)[0] == 404


def test_secretary_handoff_seams_name_the_ledger(tmp_path, monkeypatch):
    """조수는 원장으로 넘긴다(이슈 #20640) — HANDOFF.md 를 찾지도 않고, 원장 구획이 깨졌으면 링크 없이 말만 한다."""
    monkeypatch.setattr(chain_state, "find_handoff", lambda iid: (_ for _ in ()).throw(AssertionError("find_handoff")))
    conn = tracker.connect()
    body = "\n".join((secretary_ledger.BEGIN, secretary_ledger.HEAD, "", secretary_ledger.EMPTY, secretary_ledger.END))
    iid = tracker.create(conn, "[조수] 관제소", size="S", tags=secretary_ledger.TAG, body=body)
    assert _handoffs(tmp_path, monkeypatch, conn, iid) == ["told", "ledger"]
    tracker.update(conn, iid, body="원장 없음")
    f = talkflow.build(conn, iid, frm=tk.loc(0))
    assert {it["ho"] for it in f["items"] if it["kind"] == "seam" and it["th"]["seam"] == "handoff"} == {"told"}


def test_temp_secretary_without_a_file_has_no_link(tmp_path, monkeypatch):
    """임시 조수는 원장도 없다 — 파일이 없으면 링크도 없다."""
    monkeypatch.setattr(config, "MERGE_REPOS", {})
    conn = tracker.connect()
    iid = tracker.create(conn, "[임시 조수] 일", size="S", tags=secretary_ledger.TEMP_TAG)
    assert _handoffs(tmp_path, monkeypatch, conn, iid) == ["gone", "gone"]


def test_field_issue_merges_the_forwarded_log_into_the_bubble(tmp_path, monkeypatch):
    """짝 5 는 기록을 세션에 넘기는 이슈(기술지원·조수)에서만 돈다 — `build` 가 이슈 태그로 `field` 를 채운다."""
    conn = tracker.connect()
    for n, tags, merged in ((1, fieldstart.FIELD_TAG, True), (2, "", False), (3, "조수", True)):
        iid = tracker.create(conn, "현장", size="S", tags=tags)
        s1, _ = tk.session(conn, iid, 0, n=n)                 # 이슈마다 다른 세션 — 같은 bg 면 「남과 나눔」이다
        lid = tk.log(conn, iid, 20, "현장 메모", src="web")
        tk.chat(conn, iid, 21, s1, "c0000000a", "현장 메모")
        tk.transcript(tmp_path, monkeypatch, s1, [td.turn_user("일", "p1", ts=tk.z(1)), td.answer("답", ts=tk.z(10))])
        f = talkflow.build(conn, iid)
        mine = [it["line"].html for it in f["items"] if it["kind"] == "line" and it["line"].kind == "mine"]
        assert (lid not in _hist_logs(f)) is merged
        assert ("이슈 기록에 남긴 글" in mine[0]) is merged


def test_batch_commit_thread_folds_its_seam_lines_and_bundles(tmp_path, monkeypatch):
    """판단 58 — 배치가 띄운 커밋 세션은 이음매·줄·묶음에 `fold = sid8`, 다른 실은 빈 값."""
    conn = tracker.connect()
    iid = tracker.create(conn, "배치", size="S")
    s1, b1 = tk.session(conn, iid, 0, n=1, origin="commit")
    conn.execute("INSERT OR IGNORE INTO batch_job(key, name, created, updated) VALUES ('edge-push', 'edge-push', '', '')")
    jid = conn.execute("SELECT id FROM batch_job WHERE key='edge-push'").fetchone()[0]
    conn.execute("INSERT INTO batch_run(job_id, at, detail) VALUES (?, ?, ?)", (jid, tk.loc(0), f"세션 {b1} 발사"))
    conn.commit()
    s2, _ = tk.session(conn, iid, 100, n=2)
    rows = [td.turn_user("일", "p1", ts=tk.z(1))]
    for i in (1, 2):
        rows += [td.tool_use("Bash", f"t{i}", ts=tk.z(10 + i)), td.tool_result(f"t{i}", ts=tk.z(10 + i))]
    tk.transcript(tmp_path, monkeypatch, s1, rows + [td.answer("배치 말", ts=tk.z(20))])
    tk.transcript(tmp_path, monkeypatch, s2, [td.answer("이 말", ts=tk.z(110))])
    f = talkflow.build(conn, iid, frm=tk.loc(0))
    by = {}
    for it in f["items"]:
        if it["kind"] in ("seam", "line", "bundle"):
            by.setdefault(it["sid8"] if it["kind"] != "seam" else it["th"]["sid8"], set()).add(it["fold"])
    assert by == {b1: {b1}, "00000002": {""}}
    assert any(it["kind"] == "bundle" and it["fold"] == b1 for it in f["items"])


def test_receiving_session_outside_the_window_still_gets_a_full_view(tmp_path, monkeypatch):
    """판정 C3 — `?session=` 꼴로 창에 1회차만 있어도 받는 세션(2회차)의 전체 값이 `views` 에 있다."""
    conn = tracker.connect()
    iid = tracker.create(conn, "받는", size="S")
    s1, b1 = tk.session(conn, iid, 0, n=1)
    s2, _ = tk.session(conn, iid, 100, n=2)
    tk.transcript(tmp_path, monkeypatch, s1, [td.answer("일", ts=tk.z(20))])
    tk.transcript(tmp_path, monkeypatch, s2, [td.answer("이", ts=tk.z(120))])
    f = talkflow.build(conn, iid, session=b1, recv=s2)
    assert [t["n"] for t in f["window"]["in"]] == [1]
    assert "nl" in f["views"][s2] and "nl" not in f["views"][s1]
    assert not any(it["kind"] == "line" and it["sid8"] == "00000002" for it in f["items"])


def test_older_comes_first_and_expired_run_folds(tmp_path, monkeypatch):
    """판단 27·29 — 맨 앞 `older`, 그 뒤 창 앞의 보관 지난 실들이 한 줄(`fold`)."""
    conn = tracker.connect()
    iid = tracker.create(conn, "앞", size="S")
    s1, _ = tk.session(conn, iid, 0, n=1)
    tk.session(conn, iid, 100, n=2)                       # 기록 없음 — 보관 지남
    tk.session(conn, iid, 200, n=3)
    s4, _ = tk.session(conn, iid, 300, n=4)
    p1 = tk.transcript(tmp_path, monkeypatch, s1, [td.answer("일", ts=tk.z(20))])
    os.utime(p1, (tk.T0 + 20, tk.T0 + 20))                # 1회차 기록은 창 시작 앞에 끝났다 — 겹친 실이 아니다
    tk.transcript(tmp_path, monkeypatch, s4, [td.answer("사", ts=tk.z(320))])
    f = talkflow.build(conn, iid)
    assert [it["kind"] for it in f["items"][:3]] == ["older", "fold", "seam"]
    assert f["items"][0]["next"] == tk.loc(0) and f["items"][0]["first"] is False
    assert [t["n"] for t in f["items"][1]["threads"]] == [2, 3] and f["items"][1]["key"] == "f:00000002"


def test_shared_sid_draws_its_conversation_once(tmp_path, monkeypatch):
    """같은 sid 가 두 행(두 회차)에 붙어도 대화는 한 번만 — 이음매는 회차마다."""
    conn = tracker.connect()
    iid = tracker.create(conn, "두 행", size="S")
    s1, b1 = tk.session(conn, iid, 0, n=1)
    rid = tracker.add_session(conn, iid, "", claude_sid=s1, bg_id="")
    conn.execute("UPDATE issue_session SET created=? WHERE id=?", (tk.loc(50), rid))
    conn.commit()
    tk.transcript(tmp_path, monkeypatch, s1, [td.answer("한 번", ts=tk.z(20))])
    f = talkflow.build(conn, iid, frm=tk.loc(0))
    assert sum(1 for it in f["items"] if it["kind"] == "line" and "한 번" in it["line"].html) == 1
    assert [it["th"]["n"] for it in f["items"] if it["kind"] == "seam"] == [1, 2]


def test_gist_drops_cd_and_env_prefixes():
    assert talkflow.gist("Bash", {"command": "cd /a/b && X=1 && git status\nmore"}) == "git status"
    assert talkflow.gist("Bash", {"command": 'cd "a b" && ls'}) == "ls"
    assert talkflow.gist("Bash", {"command": "cd /a"}) == "cd /a"
    assert talkflow.gist("Read", {"file_path": "/x/y.py"}) == "/x/y.py"


def test_commit_memo_is_an_lru_without_expiry():
    assert commits.remembered(1) == []
    commits.remember(1, [{"sha": "a"}])
    for i in range(2, commits.REMEMBER_MAX + 1):
        commits.remember(i, [])
    commits.remembered(1)                                    # 1 을 최근으로 — 다음에 2 가 밀린다
    commits.remember(commits.REMEMBER_MAX + 1, [])
    assert commits.remembered(1) == [{"sha": "a"}] and commits.remembered(2) == []
    assert len(commits._remembered) == commits.REMEMBER_MAX


def test_timeline_section_remembers_what_discover_found(monkeypatch):
    conn = tracker.connect()
    iid = tracker.create(conn, "정보 면", size="S")
    got = []
    monkeypatch.setattr(commits, "discover", lambda i: ([], ""))
    monkeypatch.setattr(commits, "remember", lambda i, rows: got.append((i, rows)))
    timeline.section("t", iid, log_item=lambda *a, **k: "", dec_log=lambda *a, **k: "")
    assert got == [(iid, [])]


def test_flow_reads_commits_from_the_page_memo_only(monkeypatch):
    """조각은 `discover` 대신 페이지 GET 이 남긴 메모를 읽는다 — git 스캔으로만 찾은 커밋도 이력 줄로 선다."""
    conn = tracker.connect()
    iid = tracker.create(conn, "커밋", size="S")
    tk.session(conn, iid, 0, n=1)
    monkeypatch.setattr(commits, "discover", lambda iid: (_ for _ in ()).throw(AssertionError("discover")))
    commits.remember(iid, [{"sha": "a" * 40, "at": tk.loc(30), "subject": f"[#{iid}] 찾은 것", "issues": [iid]}])
    f = talkflow.build(conn, iid, frm=tk.loc(0))
    assert [it["key"] for it in f["items"] if it["kind"] == "hist" and it["ev"]["kind"] == "commit"] == ["h:commit:" + "a" * 40]


_SAID = "[대화] 세션 x ← 글 1자, 이미지 0장 ({mid}, socket)"


def test_chat_log_leaves_only_when_its_bubble_is_drawn(tmp_path, monkeypatch):
    """최종 리뷰 I2 — 짝 1 은 그 mid 의 말풍선을 실제로 그렸을 때만 `[대화]` 로그를 뺀다. 남과 나눈 실(대화를 안 그린다)과
    보관 지난 실(기록 없음)의 글은 로그가 흐름에 남는다(「짝을 못 찾으면 두 줄 다」). 나눈 실도 `?session=` 으로 대화를 그리면
    뺀다. 보통 실은 여전히 한 줄로 합친다(고친 뒤 양 상태)."""
    conn = tracker.connect()
    other = tracker.create(conn, "남", size="S")
    got = {}
    for n, kind in ((1, "plain"), (2, "shared"), (3, "expired")):
        iid = tracker.create(conn, kind, size="S")
        sid, bg = tk.session(conn, iid, 0, n=n)
        if kind == "shared":
            tracker.add_session(conn, other, "", claude_sid=sid, bg_id=bg)
        if kind != "expired":
            tk.transcript(tmp_path, monkeypatch, sid, [td.turn_user("일", "p1", ts=tk.z(1)), td.answer("답", ts=tk.z(5))])
        mid = f"c{n:08x}"
        tk.chat(conn, iid, 10, sid, mid, "글")
        lid = tk.log(conn, iid, 10, _SAID.format(mid=mid))
        f = talkflow.build(conn, iid, frm=tk.loc(0))
        mine = [it for it in f["items"] if it["kind"] == "line" and it["line"].key == f"m:{mid}"]
        got[kind] = (lid in _hist_logs(f), len(mine))
        if kind == "shared":
            f = talkflow.build(conn, iid, frm=tk.loc(0), session=bg)
            got["shared_session"] = (lid in _hist_logs(f),
                                     sum(1 for it in f["items"] if it["kind"] == "line" and it["line"].key == f"m:{mid}"))
    assert got == {"plain": (False, 1), "shared": (True, 0), "expired": (True, 0), "shared_session": (False, 1)}


def test_chat_log_stays_when_the_message_is_in_the_cut_front_part(tmp_path, monkeypatch):
    """최종 리뷰 I2 — 읽기 상한(8MB)으로 접힌 앞부분 안의 글은 [앞부분 불러오기] 전까지 말풍선이 안 서니 로그가 남는다."""
    conn = tracker.connect()
    iid = tracker.create(conn, "잘림", size="S")
    s1, _ = tk.session(conn, iid, 0, n=1)
    s2, _ = tk.session(conn, iid, 1000, n=2)
    tk.transcript(tmp_path, monkeypatch, s1, [td.turn_user("일", "p1", ts=tk.z(1))]
                  + [td.answer("말" * 300, ts=tk.z(20 + i)) for i in range(60)])
    tk.transcript(tmp_path, monkeypatch, s2, [td.answer("이", ts=tk.z(1010))])
    tk.chat(conn, iid, 10, s1, "c0000000b", "앞 글")
    lid = tk.log(conn, iid, 10, _SAID.format(mid="c0000000b"))
    read = talkflow.read_rows
    monkeypatch.setattr(talkflow, "read_rows", lambda path, **kw: read(path, **dict(kw, cap=4096)))
    f = talkflow.build(conn, iid, frm=tk.loc(0))
    assert f["cuts"].get("00000001") is not None
    assert not any(it["kind"] == "line" and it["line"].key == "m:c0000000b" for it in f["items"])
    assert lid in _hist_logs(f)


def test_field_forward_log_stays_when_the_thread_is_shared(tmp_path, monkeypatch):
    """최종 리뷰 I2 — 짝 5 도 같다: 전달 행이 남과 나눈 실의 글이라 말풍선이 안 서면 web 로그가 남는다."""
    conn = tracker.connect()
    other = tracker.create(conn, "남", size="S")
    iid = tracker.create(conn, "현장", size="S", tags=fieldstart.FIELD_TAG)
    s1, b1 = tk.session(conn, iid, 0, n=1)
    tracker.add_session(conn, other, "", claude_sid=s1, bg_id=b1)
    lid = tk.log(conn, iid, 20, "현장 메모", src="web")
    tk.chat(conn, iid, 21, s1, "c0000000a", "현장 메모")
    tk.transcript(tmp_path, monkeypatch, s1, [td.turn_user("일", "p1", ts=tk.z(1)), td.answer("답", ts=tk.z(10))])
    assert lid in talkflow.pair({"logs": list(reversed(tracker.logs(conn, iid))), "field": True,
                                 "chats": [dict(r) for r in conn.execute(
                                     "SELECT * FROM issue_session_chat WHERE issue_id=?", (iid,))]})["drop_logs"]
    assert lid in _hist_logs(talkflow.build(conn, iid))


def test_field_issue_after_send_draws_one_own_bubble_and_no_log(tmp_path, monkeypatch):
    """이슈 #2395 리뷰 I1 — 기술지원 이슈에서 끝난 뒤 보내기로 보낸 글은 내 말풍선 하나다(「이슈 기록에 남긴 글」 머리 없음)
    · 그 `[대화] … (mid, 끝난 뒤 보내기)` 로그는 기록 줄로 다시 서지 않는다."""
    conn = tracker.connect()
    iid = tracker.create(conn, "현장", size="S", tags=fieldstart.FIELD_TAG)
    s1, _ = tk.session(conn, iid, 0, n=1)
    cid = tk.chat(conn, iid, 21, s1, "c0000000a", "끝나면 이것도")
    conn.execute("UPDATE issue_session_chat SET state='after' WHERE id=?", (cid,))
    conn.commit()
    lid = tk.log(conn, iid, 21, "[대화] 세션 x ← 글 7자, 이미지 0장 (c0000000a, 끝난 뒤 보내기)", src="web")
    tk.transcript(tmp_path, monkeypatch, s1, [td.turn_user("일", "p1", ts=tk.z(1)), td.answer("답", ts=tk.z(10))])
    f = talkflow.build(conn, iid)
    mine = [it["line"].html for it in f["items"] if it["kind"] == "line" and it["line"].kind == "mine"]
    assert len(mine) == 1 and "끝나면 이것도" in mine[0] and "이슈 기록에 남긴 글" not in mine[0]
    assert lid not in _hist_logs(f)


def test_temp_secretary_child_is_not_a_followup_line():
    """조수 이슈의 임시 조수 자식(이슈 #20111 판 3)은 「후속 등록」 줄이 아니다 — 준 글과 결과 줄이 대신한다. 보통 자식은 그대로다."""
    import secretary
    import secretary_ledger
    conn = tracker.connect()
    sec = tracker.create(conn, secretary.title_for(conn, secretary.REPO), tags=secretary_ledger.TAG, size="S")
    temp = tracker.create(conn, "[임시 조수] 디스크", tags=secretary_ledger.TEMP_TAG, parent_id=sec, size="S")
    plain = tracker.create(conn, "보통 후속", parent_id=sec, size="S")
    tracker.add_log(conn, sec, f"[임시 조수 결과] #{temp} 정리했다")
    f = talkflow.build(conn, sec)
    hist = [it["ev"] for it in f["items"] if it["kind"] == "hist"]
    assert [ev["row"]["id"] for ev in hist if ev["kind"] == "child"] == [plain]
    (res,) = [ev for ev in hist if ev.get("temp")]
    assert (res["temp"]["child"], res["temp"]["first"], res["temp"]["ask"]) == (temp, "정리했다", "디스크")


def _tag(it):
    if it["kind"] == "line":
        return "line:" + it["line"].kind
    if it["kind"] == "hist":
        return "hist:" + it["ev"]["kind"] + (":temp" if it["ev"].get("temp") else "")
    return it["kind"]


def test_compact_keeps_people_lines(tmp_path, monkeypatch):
    """창 모드(이슈 #20243 판단 55) — `compact` 면 사람 글·조수 답·결정 카드·임시 조수 결과(와 앞 쪽 넘김)만 남는다. 조수 원장·조수
    시작 로그, 이음매, 도구 줄과 묶음, 첫 지시 줄은 빠진다. `compact=False` 는 그대로다."""
    import secretary
    import secretary_ledger
    conn = tracker.connect()
    sec = tracker.create(conn, secretary.title_for(conn, secretary.REPO), tags=secretary_ledger.TAG, size="S")
    temp = tracker.create(conn, "[임시 조수] 디스크", tags=secretary_ledger.TEMP_TAG, parent_id=sec, size="S")
    s1, _ = tk.session(conn, sec, 0, n=1)
    ledger = tk.log(conn, sec, 5, f"{secretary_ledger.LOG_HEAD} 오늘 할 일 둘")
    start = tk.log(conn, sec, 6, f"{secretary.LOG_HEAD} 세션 00000001")
    did = tracker.add_decision(conn, sec, title="무엇을", body="본문", at=tk.loc(40))
    tracker.answer_decision(conn, did, answer="A", by="test", at=tk.loc(45))     # 답한 결정은 답 줄(dec_a) 하나로 선다
    tracker.add_decision(conn, sec, title="다음은", body="본문", at=tk.loc(48))   # 열린 결정은 물음 줄(dec_q)
    typed = tracker.add_decision(conn, sec, title="어디로", body="본문", at=tk.loc(30))
    tracker.answer_decision(conn, typed, answer="둘 다 보고 정하자", by="user", at=tk.loc(35))   # 사람이 카드에 쓴 글(decmine)
    res = tk.log(conn, sec, 50, f"{secretary.RESULT_HEAD} #{temp} 정리했다")
    tk.chat(conn, sec, 60, s1, "c0000000c", "디스크 봐 줘")
    tk.log(conn, sec, 60, "[대화] 세션 x ← 글 6자, 이미지 0장 (c0000000c, socket)")
    rows = [td.turn_user("일", "p1", ts=tk.z(1))]
    for i in (1, 2, 3):
        rows += [td.tool_use("Bash", f"t{i}", ts=tk.z(10 + i)), td.tool_result(f"t{i}", ts=tk.z(10 + i))]
    rows += [td.tool_use("Bash", "t9", ts=tk.z(70)), td.answer("보겠다", ts=tk.z(75))]     # t9 는 혼자 선 도구 줄(도는 중)
    tk.transcript(tmp_path, monkeypatch, s1, rows)
    full = talkflow.build(conn, sec, frm=tk.loc(0))
    tags = [_tag(it) for it in full["items"]]
    assert {"seam", "bundle", "line:tool", "line:mine", "line:say"} <= set(tags) and {ledger, start} <= _hist_logs(full)
    got = talkflow.build(conn, sec, frm=tk.loc(0), compact=True)
    older = ["older"] if "older" in tags else []                                  # 앞 쪽 넘김은 창에도 선다
    assert sorted(_tag(it) for it in got["items"]) == sorted(
        ["hist:dec_q", "hist:dec_a", "decmine", "hist:log:temp", "line:mine", "line:say"] + older)
    assert _hist_logs(got) == {res}
    assert [it["key"] for it in got["items"]] == [it["key"] for it in full["items"] if it in got["items"]]   # 차례는 그대로
    assert talkflow.build(conn, sec, frm=tk.loc(0), compact=False)["items"] == full["items"]


def test_parked_rows_are_apart(tmp_path, monkeypatch):
    """받아 둔 글(이슈 #20300, `sid=''`·`via='relay'`)은 `parked` 로 따로 싣는다 — 실의 말풍선이 아니고 짝 맞추기 재료가 아니다."""
    conn = tracker.connect()
    iid = tracker.create(conn, "받아 둠", size="S")
    s1, _ = tk.session(conn, iid, 0, n=1)
    tk.transcript(tmp_path, monkeypatch, s1, [td.answer("일 말", ts=tk.z(5))])
    cid = tracker.park_chat(conn, iid, "p4rk0000a", "넘길 글", [], kind="first")
    seen = []
    real = talkflow.pair
    monkeypatch.setattr(talkflow, "pair", lambda ctx: (seen.append([c["mid"] for c in ctx["chats"]]), real(ctx))[1])
    f = talkflow.build(conn, iid, frm=tk.loc(0))
    assert [r["id"] for r in f["parked"]] == [cid]
    assert not any("p4rk0000a" in (it["line"].html if it["kind"] == "line" else "") for it in f["items"])
    assert seen and "p4rk0000a" not in seen[0]
