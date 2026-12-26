"""등록한 PC 로 무엇이 갈 수 있나(이슈 #20730) — `pcgoes` 의 판정과 글, 그것을 싣는 API·화면·새 이슈 판."""
import pytest

import config
import newissue
import pc_view
import pccheck
import pcgoes
import pcs
import tracker

NOW = 1_765_335_600.0
SPEC = {"cmd": ["bin/x"], "mem_mb": 2048, "needs": [], "sync": [], "env": {}, "tower": True}
PROBE = {"python": "3.12.3", "git": "/usr/bin/git", "java": None, "live": {"node": {"path": "/n", "version": "22.4.0"}, "openssl": "/o"}}
SEEN = {"last": [], "needs": {}, "refused": {}, "called": {}, "live": []}
BUSY = {"load5_core": 3.4, "load15_core": 1.0}


def pc(name, ssh=None, takes=True, slots=2, runs=(), total=32 << 30, **kw):
    return {"name": name, "ssh": ssh or f"me@{name}.example", "takes": takes, "slots": slots, "free": slots if takes else 0, "runs": list(runs), "waits": [],
            "reasons": [], "jobs": "run", "sample": {"mem_total": total}, **kw}


def repo(key, why="", **kinds):
    return {"key": key, "name": key.upper(), "kinds": {k: {**SPEC, **v} for k, v in kinds.items()}, "why": why}


def at(s):
    return pcgoes._stamp(NOW + s)


def ck(ssh, probe=PROBE, seeds=None, lines=(), t=0):
    return {"ssh": ssh, "at": NOW + t, "lines": list(lines), "ok": True, "probe": probe, "seeds": seeds or {}, "busy": False}


def look(board, rows, seen=None, checks=None, site=None, tower=None, busy=30, line=False):
    return pcgoes.view(board, rows, {**SEEN, **(seen or {})}, checks or {}, NOW, site=lambda k, d=None: (site or {}).get(k, d), busy_load=busy, tower=tower, line=line)


def kind(v, i=0, j=0):
    return v["repos"][i]["kinds"][j]


def test_every_repo_has_its_own_line():
    """저장소 하나만 선언해도 PC 는 가끔 쓰인다 — 나머지가 안 가는 것을 저장소마다 말해야 안 놓친다."""
    v = look([pc("a")], [repo("one", unit={}), repo("two"), repo("three", why="선언을 못 읽었다")], checks={"a": ck("me@a.example")})
    assert kind(v)["to"] == ["a"] and v["pcs"]["a"]["go"] == [{"repo": "ONE", "kinds": ["unit"]}]
    text = "\n".join(pcgoes.repo_lines(v, "https://c.example/"))
    assert "one  unit → a" in text
    assert "two  이 저장소는 PC 로 보낼 일이 정해져 있지 않다 — 정하는 이슈: https://c.example/repos?new=two&for=pcrun#new" in text
    assert "three  선언을 못 읽어 모른다 — 선언을 못 읽었다" in text and text.count(pcgoes.UNDECLARED) == 1


@pytest.mark.parametrize("spec, over, checks, site, word", [
    ({}, {"slots": 0}, None, {}, "실행 자리가 0"),
    ({"mem_mb": 40 * 1024}, {}, None, {}, "메모리가 모자란다"),
    ({"needs": ["node>=24.0"]}, {}, ck("me@a.example"), {}, "그 PC 에 없는 것: node 24.0 이상"),
    ({"needs": ["python>=3.13"]}, {}, ck("me@a.example"), {}, "python 3.13 이상"),
    ({"env": {"JAVA_HOME": "site:jdk"}}, {}, ck("me@a.example"), {}, "jdk"),
    ({"sync": ["bundle"]}, {}, ck("me@a.example"), {}, "bundle"),
    ({}, {}, ck("me@a.example", seeds={"one": "none"}), {}, "bin/pc seed a"),
    ({}, {}, ck("me@a.example", seeds={"one": "foreign"}), {}, "bin/pc seed a"),
])
def test_why_a_kind_does_not_go(spec, over, checks, site, word):
    v = look([pc("a", **over)], [repo("one", unit=spec)], checks={"a": checks} if checks else {}, site=site)
    k = kind(v)
    assert k["to"] == [] and word in k["no"][0]["why"], k
    assert any(word in ln for ln in pcgoes.pc_lines("a", v, NOW)) and pcgoes.to_text(k) == "갈 PC 가 없다"


def test_what_the_check_cannot_see_is_unsure_not_yes():
    rows = [repo("one", unit={"needs": ["docker", "node>=22.0"]})]
    v = look([pc("a")], rows, checks={"a": ck("me@a.example")})
    assert kind(v)["maybe"] == [{"pc": "a", "why": "확인 못 한 것: docker"}] and v["pcs"]["a"]["go"][0]["kinds"] == ["unit(확인 못 함)"]
    assert kind(look([pc("a")], rows))["maybe"][0]["why"] == "아직 점검하지 못했다"
    assert kind(look([pc("a")], rows, checks={"a": ck("me@old.example", probe={**PROBE, "live": None})}))["maybe"][0]["why"] == "아직 점검하지 못했다"      # 옛 주소의 답
    ran = {"pc": "a", "repo": "one", "kind": "unit", "issue_id": 7, "started": "2026-12-25T10:00:00", "ended": "", "state": "done"}
    assert kind(look([pc("a")], rows, seen={"last": [ran]}, checks={"a": ck("me@a.example")}))["maybe"] == []        # 돌아 본 적이 있다


def test_a_past_refusal_is_the_reason_until_it_runs_again():
    rows, no = [repo("one", unit={"needs": ["docker"]})], {("a", "one", "unit"): {"at": at(-600), "what": "docker"}}
    ran = {"pc": "a", "repo": "one", "kind": "unit", "issue_id": 7, "started": at(-60), "ended": "", "state": "done"}
    assert "없는 것: docker" in kind(look([pc("a")], rows, seen={"needs": no}))["no"][0]["why"]
    assert kind(look([pc("a")], rows, seen={"needs": no, "last": [ran]}))["to"] == ["a"]


def test_a_later_check_beats_an_old_refusal():
    """깔고 다시 점검했으면 옛 거절은 물러난다 — 점검이 못 보는 것이면 「확인 못 함」으로 내리고 지난 거절을 덧붙인다."""
    node, dock = [repo("one", unit={"needs": ["node>=22.0"]})], [repo("one", unit={"needs": ["docker"]})]
    no = lambda what: {"needs": {("a", "one", "unit"): {"at": at(-600), "what": what}}}
    k = kind(look([pc("a")], node, seen=no("node>=22.0"), checks={"a": ck("me@a.example", t=-900)}))
    assert k["to"] == [] and "없는 것: node 22.0 이상" in k["no"][0]["why"]                   # 거절이 나중이다
    k = kind(look([pc("a")], node, seen=no("node>=22.0"), checks={"a": ck("me@a.example", t=-60)}))
    assert k["to"] == ["a"] and k["maybe"] == []
    k = kind(look([pc("a")], dock, seen=no("docker"), checks={"a": ck("me@a.example", t=-60)}))
    assert k["to"] == ["a"] and k["maybe"][0]["why"].startswith("확인 못 한 것: docker(지난번에 PC 가 거절했다(")


def test_seed_and_missing_program_against_an_older_or_newer_run():
    ran = lambda s: {"last": [{"pc": "a", "repo": "one", "kind": "unit", "issue_id": 7, "started": at(s), "ended": "", "state": "done"}]}
    lost, old_node = ck("me@a.example", seeds={"one": "foreign"}), ck("me@a.example", probe={**PROBE, "live": {"node": {"path": "/n", "version": "18.0.0"}}})
    rows = [repo("one", unit={"needs": ["node>=22.0"]})]
    for check, word in ((lost, "bin/pc seed a"), (old_node, "node 22.0 이상")):
        assert word in kind(look([pc("a")], rows, seen=ran(-600), checks={"a": check}))["no"][0]["why"]          # 돈 뒤에 없어졌다
        assert kind(look([pc("a")], rows, seen=ran(600), checks={"a": check}))["to"] == ["a"]                    # 점검 뒤에 고치고 돌았다


def test_a_single_slot_is_for_the_merge_gate():
    """자리 하나는 머지 몫이다(`pcrun.free_for`) — 「간다」도 「전혀 못 간다」도 거짓이 되지 않게 게이트를 보내는 저장소만 가른다."""
    plain, gate = [repo("one", unit={})], [{**repo("one", unit={}), "gate": True}]
    checks = {"a": ck("me@a.example")}
    assert kind(look([pc("a", slots=1)], plain, checks=checks))["no"][0]["why"] == pcgoes.MERGE_ONLY
    k = kind(look([pc("a", slots=1)], gate, checks=checks))
    assert k["to"] == ["a"] and k["maybe"][0]["why"] == pcgoes.MERGE_ONLY
    assert kind(look([pc("a", slots=1)], plain, checks=checks, line=True))["maybe"] == []                     # 한 줄에서는 자리 수를 안 본다
    old = {"mem_total": 32 << 30, "version": pcs.LINE_AGENT_MIN - 1}
    assert "다시 복사한다" in kind(look([pc("a", sample=old)], plain, checks=checks, line=True))["no"][0]["why"]
    assert kind(look([pc("a", sample=old)], plain, checks=checks))["to"] == ["a"]
    one = [{**pc("a", slots=1), "free": 1}]
    assert pcgoes.prompt_hint(one) == "" and "(a)" in pcgoes.prompt_hint(one, line=True) and "(a)" in pcgoes.prompt_hint([pc("a")])


def test_idle_says_what_the_ledger_says():
    t, a, rows = pc("t", ssh="local"), pc("a"), [repo("one", unit={})]
    say = lambda **seen: look([t, a], rows, tower=BUSY, checks={"a": ck("me@a.example")}, seen=seen)["idle"][0]
    live = lambda pc_, state: [{"repo": "one", "kind": "unit", "pc": pc_, "state": state}]
    assert "이 관제소 PC 에서 이미 돌고 있어서다" in say(live=live("", "running")) and "이 lg 에서 이미" in say(live=live("lg", "running"))
    assert "보내는 중이거나 차례를 기다린다" in say(live=live("", "queued"))
    assert "부른 기록이 없다" in say(live=[{"repo": "two", "kind": "unit", "pc": "", "state": "running"}])
    assert "부른 기록이 없다" in say(called={("one", "unit"): at(-9000)})
    assert f"마지막으로 부른 때는 {at(-600)[11:16]} 이다" in say(called={("one", "unit"): at(-600)})


def test_the_console_pc_and_a_closed_pc():
    v = look([pc("t", ssh="local"), pc("a", takes=False)], [repo("one", unit={"tower": False}, e2e={})])
    assert kind(v)["to"] == ["a"] and kind(v)["no"] == [] and kind(v, 0, 1)["to"] == ["t", "a"]
    assert pcgoes.to_text(kind(v)) == "a(지금 안 받는다)"


def test_idle_reasons():
    t, a, b = pc("t", ssh="local"), pc("a"), pc("b")
    say = lambda rows, board=(t, a), tower=BUSY, **kw: look(list(board), rows, tower=tower, checks={"a": ck("me@a.example"), "b": ck("me@b.example")}, **kw)["idle"]
    assert say([repo("one")]) == ["관제소 PC 는 바쁜데(5분 부하 코어당 3.40) a 에서는 도는 일이 없다 — PC 로 보낼 일을 정한 저장소가 하나도 없어서다"]
    assert "선언을 못 읽었다" in say([repo("one", why="x")])[0] and say([]) and "등록한 저장소가 없다" in say([])[0]
    assert "못 가서다(ONE unit: 그 PC 에 없는 것: node 24.0 이상" in say([repo("one", unit={"needs": ["node>=24.0"]})])[0]
    got = say([repo("one", unit={}), repo("two")])
    assert "지난 1시간에 이 PC 로 갈 수 있는 일(ONE unit)을 부른 기록이 없다" in got[0] and got[1] == "TWO 쪽 일은 정해 둔 것이 없어 관제소 PC 에서만 돈다"
    assert "지난 1시간에 3번 보내려다 못 보냈다(쓸 수 있는 메모리가 모자랐다 2번)" in say(
        [repo("one", unit={})], seen={"refused": {"a": {"쓸 수 있는 메모리가 모자랐다": 2, "빈 자리가 없었다": 1}}})[0]
    many = say([repo("one")], board=(t, a, b))
    assert many[0].endswith("일을 받는 PC 2대에서는 도는 일이 없다") and [x.split(" — ")[0] for x in many[1:]] == ["a", "b"]
    # 말하지 않을 때 — 관제소 PC 가 한가하다, 못 쟀다, 그 PC 가 돌고 있다, 안 받는다(까닭은 그 PC 의 줄이 말한다)
    assert say([repo("one")], tower={"load5_core": 0.1}) == say([repo("one")], tower=None) == []
    assert say([repo("one")], board=(t, pc("a", runs=[{"id": 1}]))) == say([repo("one")], board=(t, pc("a", takes=False))) == []


def test_runs_seen_reads_the_ledger():
    c = tracker.connect()
    base = {"slots": 1, "jobs": "run", "session_slots": 0, "on_mode": "always", "only_on_power": 0, "only_on_net": "", "wd_dir": ""}
    try:
        for i, n in enumerate(("x1", "lg")):
            pcs.add(c, {**base, "name": n, "ssh": f"me@{n}.example", "rank": i + 1}, NOW)
        for name, k, state, note, q in (("lg", "unit", "done", "x1 memory", -600), ("lg", "unit", "running", "", -60), ("", "e2e", "failed", "x1 needs(없다: docker, java>=21) · lg needs", -300),
                                        ("", "unit", "failed", "lg 닿지 않음 · 여기서 돈다 — lg busy", -120), ("", "unit", "failed", "x1 busy", -9000),
                                        ("", "unit", "failed", "x1 씨앗이 이 머신에 없는 커밋이다 · lg 요상한 일", -90)):
            c.execute("INSERT INTO pc_run(pc, repo, kind, issue_id, caller, state, note, queued, started, ended, beat) VALUES(?, 'one', ?, 3, 'session', ?, ?, ?, ?, '', 1)",
                      (name, k, state, note, at(q), at(q) if name else ""))
        c.commit()
        got = pcgoes.runs_seen(c, NOW)
    finally:
        c.close()
    assert [(r["pc"], r["state"]) for r in got["last"]] == [("lg", "running")]
    assert got["needs"][("x1", "one", "e2e")]["what"] == "docker, java>=21" and got["needs"][("lg", "one", "e2e")]["what"] == ""
    assert got["refused"]["x1"] == {"쓸 수 있는 메모리가 모자랐다": 1, "필요한 프로그램이 없었다": 1, "저장소 씨앗이 없거나 못 봤다": 1}
    assert got["refused"]["lg"] == {"필요한 프로그램이 없었다": 1, "닿지 않았다": 1, "그 밖의 까닭": 1}
    assert got["called"][("one", "unit")] == at(-60) and got["called"][("one", "e2e")] == at(-300) and got["live"] == []
    assert pcgoes.last_text({**got["last"][0], "repo": "ONE"}, NOW).startswith("ONE unit · #3 · ") and "부터 도는 중" in pcgoes.last_text(got["last"][0], NOW)


def test_list_api_carries_goes_only_when_asked(monkeypatch):
    c = tracker.connect()
    try:
        pcs.add(c, {"name": "a", "ssh": "me@a.example", "slots": 1, "jobs": "run", "session_slots": 0, "on_mode": "always", "rank": 1, "only_on_power": 0,
                    "only_on_net": "", "wd_dir": ""}, NOW)
    finally:
        c.close()
    assert "goes" not in pcs.handle_api("list", {}, "", now=NOW)[1]
    got = pcs.handle_api("list", {"goes": "1"}, "", now=NOW)[1]["goes"]
    assert set(got) == {"repos", "pcs", "idle"} and got["pcs"]["a"]["last"] is None

    def boom(*_a):
        raise RuntimeError("x")
    monkeypatch.setattr(pcgoes, "look", boom)
    code, out = pcs.handle_api("list", {"goes": "1"}, "", now=NOW)
    assert code == 200 and "goes" not in out and [p["name"] for p in out["pcs"]] == ["a"]


def test_session_up_follows_the_mirror(monkeypatch):
    rows = [{"name": "a", "ssh": "me@a.example"}, {"name": "b", "ssh": "me@b.example"}, {"name": "t", "ssh": "local"}]
    monkeypatch.setattr(pcs.mirror, "pcs", lambda: ["a", pcs.mirror.LOOP])
    assert pcs.session_pcs(rows) == {"a", "t"}

    def broken():
        raise pcs.mirror.Unreadable(5, "x", "/m")
    monkeypatch.setattr(pcs.mirror, "pcs", broken)
    assert pcs.session_pcs(rows) == {"t"}


# ── 화면 ─────────────────────────────────────────────────────────────────────

FIELDS = {"rank": 1, "session_slots": 3, "on_mode": "always", "only_on_power": 0, "only_on_net": "", "wd_dir": "", "off_until": 0, "kind": "ok", "err": "",
          "reach": True, "at": NOW}


def screen(rows, **kw):
    board = [{**pc("a", jobs="session", **kw), **FIELDS}]
    lines = ["✔ git", pcs.CHECK_SESSION_NOTE, "✘ 토큰 파일이 없다(~/x)", "  → 사람이 <만든다>", "✘ 매니저가 없다", "  $ sudo loginctl enable-linger me"]
    checks = {"a": ck("me@a.example", lines=lines)}
    return board, look(board, rows, checks=checks, tower=BUSY), checks


def test_both_screens_say_it_per_repo_and_per_pc():
    board, v, checks = screen([repo("one", unit={}), repo("two")])
    tab = pc_view.render_page(board, bad=None, warn="", now=NOW, token="T", goes=v)
    card = pc_view.settings_card("T", board, NOW, goes=v, checks=checks, pcck="a")
    for h in (tab, card):
        assert "저장소마다 PC 로 갈 일" in h and "<b>unit</b> → a" in h and pcgoes.UNDECLARED in h and 'href="/repos?new=two&amp;for=pcrun#new"' in h
        assert "data-idle" in h and "아직 안 된다" in h and "세션 자리 3" not in h and "세션 3" not in h
    assert "갈 수 있는 일" in tab and "마지막으로 받은 일" in tab and "/settings?pcck=a#sec-pc" in tab
    assert "점검에서 모자란 것 2" in card
    assert "저장소마다" not in pc_view.render_page(board, bad=None, warn="", now=NOW, token="T")       # 못 읽었으면 그 칸만 빠진다


def test_many_undeclared_repos_fold():
    board, v, _ = screen([repo(f"r{i}") for i in range(9)])
    h = pc_view.render_page(board, bad=None, warn="", now=NOW, token="T", goes=v)
    assert "정해져 있지 않은 저장소 5곳 더" in h and h.count("정하는 이슈</a>") == 9


def test_check_box_shows_what_is_missing_with_the_fix_first():
    board, _v, checks = screen([])
    h = pc_view.check_body("T", board[0], checks["a"], NOW)
    assert "모자란 것 2" in h and "사람이 &lt;만든다&gt;" in h and '<code class="cmd">sudo loginctl enable-linger me</code>' in h
    assert h.index("토큰 파일이 없다") < h.index("<details") < h.index("git</p>") and "data-busy" not in h
    busy = pc_view.check_body("T", board[0], {**checks["a"], "busy": True}, NOW)
    assert "data-busy" in busy and "토큰 파일" not in busy
    assert "아직 안 봤다" in pc_view.check_body("T", board[0], {**checks["a"], "ssh": "me@old.example"}, NOW)
    assert "data-pcck" in pc_view.settings_card("T", board, NOW, checks=checks, pcck="a").split('class="pc-reg"')[0]
    assert "data-pcck" not in pc_view.settings_card("T", board, NOW, checks=checks, pcck="zz").split('class="pc-reg"')[0]


def test_a_missing_program_is_not_all_green():
    """점검은 PC 만 본다 — 종류가 요구하는 프로그램이 없어 못 가는 일이 있으면 「모자란 것이 없다」고 하지 않는다."""
    board = [{**pc("a"), **FIELDS}]
    checks = {"a": ck("me@a.example", lines=["✔ git"])}
    v = look(board, [repo("one", unit={"needs": ["node>=24.0"]})], checks=checks)
    h = pc_view.check_body("T", board[0], checks["a"], NOW, v)
    assert "모자란 것 1" in h and "ONE unit — 이 PC 로 못 간다" in h and "node 24.0 이상" in h and v["pcs"]["a"]["bad"] == 1
    assert "모자란 것이 없다" in pc_view.check_body("T", board[0], checks["a"], NOW, look(board, [repo("one", unit={})], checks=checks))


def test_session_choice_is_shut_until_the_pc_is_linked():
    board, _v, _c = screen([])
    run, linked = [{**board[0], "jobs": "run"}], [{**board[0], "session_up": True}]
    panel = lambda b: pc_view.settings_card("T", b, NOW).split('id="pc-edit-a"')[1].split('id="pc-new"')[0]
    assert 'value="session" disabled' in panel(run) and "아직 안 된다" in panel(run)
    saved = panel(board)                                             # 이미 저장한 값은 그대로 두고 같은 말을 한다
    assert 'value="session" checked' in saved and "disabled" not in saved and "그렇게 저장해 두었지만" in saved
    assert '<input type="hidden" name="session_slots" value="3">' in saved and "저장해 둔 3 이 남는다" in saved
    up = panel(linked)
    assert "disabled" not in up and 'type="number"' in up.split('name="session_slots"')[0].rsplit("<input", 1)[1] and "<b>아직 안 된다.</b>" not in up


def test_the_button_opens_an_issue_that_asks_to_declare():
    j = {"key": "two", "name": "둘째", "can_launch": True, "fixes": []}
    got = newissue.preset([j], "two", pcgoes.TODO_ID)
    assert got["text"].startswith("둘째 의 무거운 일을") and "[pcrun.kinds.<종류>]" in got["text"] and got["pc"] is False
    assert newissue.preset([{**j, "can_launch": False}], "two", pcgoes.TODO_ID)["pc"] is True
    assert newissue.preset([j], "zz", pcgoes.TODO_ID) is None


def test_repo_rows_tell_unread_from_undeclared(monkeypatch):
    c = tracker.connect()
    try:
        for k in ("one", "two", "off"):
            c.execute("INSERT INTO repo(key, label, base, enabled, created, updated) VALUES(?, ?, 'main', ?, '', '')", (k, k.upper(), int(k != "off")))
        c.commit()
    finally:
        c.close()
    monkeypatch.setattr(config, "merge_repo", lambda k: {"label": "하나", "pcrun": {"kinds": {"u": SPEC}}} if k == "one" else None)
    monkeypatch.setattr(config, "repo_problem", lambda k: "선언 오류: ")
    rows = {r["key"]: r for r in pcgoes.repo_rows()}
    assert set(rows) >= {"one", "two"} and "off" not in rows and rows["one"]["name"] == "하나" and rows["one"]["why"] == ""
    assert rows["two"]["why"] == "아직 읽지 않았다" and rows["two"]["kinds"] == {}
    monkeypatch.setattr(config, "merge_repo", lambda k: {"home": "w1", "remote": {"client": config.PCRUN_CLIENT, "args": ["u", "-x"]},
                                                         "pcrun": {"kinds": {"u": SPEC}}})
    one = next(r for r in pcgoes.repo_rows() if r["key"] == "one")
    assert (one["home"], one["gate_kind"]) == ("w1", "u")


def test_the_merge_gate_of_a_repository_that_lives_on_a_worker():
    """집이 작업자인 저장소의 머지는 거기서 게이트를 고른다(`pcs._seen_from`) — 「관제소로 간다, 집은 씨앗이 없다」만 말하면 거짓이다."""
    board = [pc("t", ssh="local"), pc("a")]
    repos_ = [{**repo("one", unit={}, lint={}), "home": "a", "gate": True, "gate_kind": "unit"}]
    v = look(board, repos_, checks={"a": ck("me@a.example", seeds={"one": "none"})})
    unit, lint = kind(v), kind(v, 0, 1)
    assert "머지 게이트는 a 에서 고른다 — 관제소 PC 로는 안 간다" in pcgoes.to_text(unit) and "머지 게이트" not in pcgoes.to_text(lint)
    why = {n["why"].endswith("(머지 게이트는 이 PC 에서 바로 돈다)") for n in unit["no"] if n["pc"] == "a"}
    assert why == {True} and not lint["no"][0]["why"].endswith(")"), (unit, lint)


def test_goes_of_is_none_without_another_pc_or_on_failure(monkeypatch):
    assert pc_view.goes_of([pc("t", ssh="local")], NOW) is None and pc_view.goes_of([], NOW) is None and pc_view.goes_of(None, NOW) is None
    monkeypatch.setattr(pccheck.KEEPER, "view", lambda: 1 / 0)
    assert pc_view.goes_of([pc("a")], NOW) is None
