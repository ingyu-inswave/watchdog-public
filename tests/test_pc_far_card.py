"""설정 「PC」 카드와 현황 PC 탭의 세션 PC 몫(이슈 #20676 판 7) — 준비 네 단, 도는 세션, 정리 다섯 걸음, 남은 것."""
import json
import os
import re
import time

import pytest

import errand
import gather
import pc_view
import pcleave
import pclink
import pcready
import pcs
import tracker
import wdhome

NOW = time.time()
ROW = {"name": "w1", "ssh": "me@w1.example", "slots": 1, "jobs": "session", "session_slots": 2, "on_mode": "always", "rank": 1,
       "only_on_power": 0, "only_on_net": "", "wd_dir": ""}
HUB = {**ROW, "name": "hub", "ssh": "local", "jobs": "run", "session_slots": 0, "rank": 9}
OK, GIT = pcs.item("git", "ok", "git"), pcs.item("git-name", "block", "git 이름이 없다", fix="그대로 옮긴다", cmd="git config --global user.name 'A B'", on="w1")
UP = {"name": "w1", "alive": True, "state": pclink.LINKED, "errand": {"up": True}}


@pytest.fixture(autouse=True)
def home(monkeypatch, tmp_path):
    """갖출 것의 기록과 다리의 상태는 `WATCHDOG_HOME` 밑이다 — 임시 폴더로 돌린다."""
    monkeypatch.setenv("WATCHDOG_HOME", str(tmp_path / "wd"))
    assert pcready._file("w1").startswith(str(tmp_path))


@pytest.fixture
def conn():
    c = tracker.connect()
    pcs.add(c, HUB, 0)
    pcs.add(c, ROW, 0)
    c.execute("INSERT INTO repo(key, label, base, enabled, created, updated) VALUES('app', '앱', 'main', 1, '', '')")
    c.commit()
    yield c
    c.close()


def ready(front=(OK,), back=(OK,), repos=None, at=None):
    items = [*front, *back]
    path = wdhome.own_in_test(pcready._file("w1"))
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        json.dump({"at": at or time.time(), "ssh": ROW["ssh"], "front": list(front), "back": list(back), "ok": pcs.items_ok(items), "repos": repos or {}}, f)


def there(monkeypatch, **kw):
    """`pcleave._sessions` 의 답 가운데 `kw` 만 바꾼다."""
    real = pcleave._sessions
    monkeypatch.setattr(pcleave, "_sessions", lambda c, n: {**real(c, n), "lost": "", "never": False, **kw})


def link(monkeypatch, **row):
    monkeypatch.setattr(pclink, "links", lambda: [{**UP, **row}] if row != {"gone": True} else [])


def board(**up):
    return [{**p, "session_up": up.get(p["name"], p["ssh"] == "local")} for p in pcs.board(pcs.rows_from_db(), {}, NOW)]


def card(b=None, **kw):
    b = b or board()
    return pc_view.settings_card("T", b, NOW, far=pc_view.far_of(b), **kw)


def top(html):
    """카드 맨 위 — 목록 앞에 선 칸들."""
    return html.split('<table class="pc-reg">')[0]


def panel(html, name="w1"):
    return re.split(r'<div class="pc-ed" id="', html.split(f'id="pc-edit-{name}"')[1])[0]


def test_without_a_session_pc_nothing_is_read_and_the_card_stands_alone(monkeypatch):
    c = tracker.connect()
    pcs.add(c, HUB, 0)
    pcs.add(c, {**ROW, "jobs": "run"}, 0)
    c.commit()
    c.close()
    b = board()
    monkeypatch.setattr(tracker, "connect", lambda *a, **k: pytest.fail("DB 를 열었다"))
    assert not errand.used() and pc_view.far_of(b) is None
    h = pc_view.settings_card("T", b, NOW, far=None)
    assert "pc-rungs" not in h and "pc-foot" not in h and "pc-stop" not in h and "pc-del" in panel(h)
    p = panel(h)
    assert re.search(r'value="session">', p) and "disabled" not in p and 'pc-f pc-ssf' in p
    assert "이 수로 막는 것은 아직 안 된다" in panel(h, "hub")


def test_the_steps_stop_at_the_first_thing_that_lacks(conn, monkeypatch):
    link(monkeypatch, gone=True)
    h = top(card())
    assert "w1 세션 준비" in h and "아직 안 봤다" in h and h.count("<li class=\"wait\">") == 3          # 못 본 것을 갖춘 것으로 그리지 않는다
    ready(front=[OK, pcs.item("reach", "block", "관제소 키를 안 받는다", cmd="ssh me@w1.example 'cat'", on=pcs.HUB)], back=[])
    h = top(card())
    assert "모자란 것 1" in h and "관제소 PC(hub)의 터미널에서" in h and ">ssh me@w1.example &#x27;cat&#x27;</code>" in h
    ready(back=[])
    h = top(card())
    assert "잇고 코드 놓기" in h and "이 PC 의 다리가 아직 안 떴다" in h and "data-busy" in h
    link(monkeypatch, state=pclink.REFUSED, why="키 줄이 막는다", errand={})
    h = top(card())
    assert "안 이어진다" in h and "키 줄이 막는다" in h and "check_circle" in h and 'class="no"' in h
    link(monkeypatch)
    ready(back=[GIT, pcs.item("gh", "notice", "GitHub 로그인이 없다")], repos={"app": {"path": "/srv/app", "trust": True, "items": []}})
    h = top(card())
    assert "이어진 뒤 확인" in h and "막지 않는 알림 1" in h and "세션을 받는 저장소 1 / 1" in h
    assert "ssh -t me@w1.example" in h and "세션은 아직 — 모자란 것 1" in card()
    assert "세션 0 / 2" not in card()                                                          # 못 받는 PC 의 자리는 안 센다


@pytest.mark.parametrize("code", ["cap_day", "cap_hour"])
def test_a_traffic_cap_stops_new_sessions_on_the_card(conn, monkeypatch, code):
    link(monkeypatch)
    ready(repos={"app": {"path": "/srv/app", "trust": True, "items": []}})
    monkeypatch.setattr(pcready, "takes", lambda n, k: (True, ""))
    there(monkeypatch, live=[], sent=0, terms=0)
    b = board(w1=True)
    for p in b:
        p["reasons"] = [{"code": code, "text": "트래픽 한도를 넘었다"}]
    p = panel(card(b))
    assert "지금은 안 받는다" in p and "트래픽 한도를 넘었다 — 다음 이슈는 다른 PC 로 가거나 줄에 선다" in p


def test_a_ready_pc_shows_its_sessions_and_the_way_back(conn, monkeypatch):
    link(monkeypatch)
    ready(repos={"app": {"path": "/srv/app", "trust": True, "items": []}})
    monkeypatch.setattr(pcready, "takes", lambda n, k: (True, ""))
    there(monkeypatch, live=[{"bg": "ab12", "sid": "s", "name": "목록 <고치기>", "started_at": (NOW - 700) * 1000}], sent=1, terms=1)
    conn.execute("UPDATE repo SET home='w1'")
    conn.commit()
    h = card(board(w1=True))
    assert "w1 세션" not in top(h)                                                              # 갖춘 PC 는 목록만 남는다
    p = panel(h)
    assert "도는 세션 <b>2</b> / 2" in p and "자리가 찼다" in p and "목록 &lt;고치기&gt;" in p and "11분째" in p and "사람 터미널 1" in p
    assert '<input type="hidden" name="jobs" value="session">' in p and 'type="radio" name="jobs"' not in p
    stop = p.split('class="pc-stop"')
    assert len(stop) == 3 and "도는 세션 2개는 끝나기를 기다린다" in stop[1] and "app 저장소의 집" in stop[1]
    assert 'name="del"' not in stop[1] and 'name="del" value="1"' in stop[2] and h.count('value="move"') == 0
    assert 'class="pc-del"' not in p and 'class="pc-del"' in panel(h, "hub")
    assert "키 줄과 pcagent 는" in stop[2] and "pcagent" not in stop[1]
    tab = pc_view.render_page(board(w1=True), bad=None, warn="", now=NOW, token="T", far=pc_view.far_of(board(w1=True)))
    assert "세션을 받는 저장소</dt><dd>앱" in tab


def test_a_cut_link_is_never_drawn_as_fine(conn, monkeypatch):
    ready()
    link(monkeypatch, alive=False, state=pclink.LINKED)
    h = card(board(w1=True))
    assert "세션이 도는지 모른다" in h and "닿지 않음" in panel(h) and "도는 세션 <b>" not in panel(h)


def page_of(b):
    return pc_view.render_page(b, bad=None, warn="", now=NOW, token="T", far=pc_view.far_of(b))


@pytest.mark.parametrize("cut", ["link", "list"])
def test_an_unknown_pc_never_shows_a_count_of_sessions(conn, monkeypatch, cut):
    """다리가 끊겼거나, 다리는 이어졌는데 산 목록만 안 온다 — 고르기(`sessguard.away_why`)가 모르는 PC 로 보는 것과 같다."""
    ready(repos={"app": {"path": "/srv/app", "trust": True, "items": []}})
    monkeypatch.setattr(pcready, "takes", lambda n, k: (True, ""))
    link(monkeypatch, **({"alive": False} if cut == "link" else {"mirror": {"why": "산 목록이 200초째 안 온다"}}))
    seen = [{"bg": "ab12", "sid": "s", "name": "목록 고치기", "started_at": (NOW - 700) * 1000}]
    b = [{**p, "sample": {"mem_avail": 1 << 30}} for p in board(w1=True)]
    there(monkeypatch, live=seen, lost="w1 이 닿지 않는다(3분 전 값) — 그 PC 의 세션이 도는지 모른다")
    h, tab = card(b), page_of(b)
    p, row = panel(h), h.split('<tr data-pc-name="w1">')[1].split("</tr>")[0]
    assert "세션 모름 / 2" in row and "세션 1 / 2" not in h and "세션이 도는지 모른다 — " in row
    assert "도는 세션 <b>" not in p and "check_circle</span>받는다" not in p and "마지막으로 본 세션" in p and "지금 닿지 않아 도는 세션을 모른다" in p
    if cut == "list":
        assert "산 목록이 200초째 안 온다" in row and ">모름</span>" in p.replace("priority_high</span>", ">")
    w1 = tab.split('id="pc-w1"')[1].split("</section>")[0]
    assert "<dt>빈 세션 자리</dt><dd><b>모름</b> / 2" in w1 and "세션을 받는 저장소</dt><dd>모름" in w1
    there(monkeypatch, live=seen)                   # 돌아오면 다시 센다
    link(monkeypatch)
    h, tab = card(b), page_of(b)
    assert "세션 1 / 2" in h and "모름" not in h.split('<tr data-pc-name="w1">')[1].split("</tr>")[0] and "<dt>빈 세션 자리</dt><dd><b>1</b> / 2" in tab and "마지막으로 본 세션" not in h


def test_a_failed_link_start_stands_at_the_top(conn, monkeypatch):
    link(monkeypatch)
    ready()
    monkeypatch.setattr(pclink, "_last_failed", lambda: {"at": "2026-12-26T15:00:00", "why": "systemd-run <거절>"})
    assert "다리를 못 맞췄다" in top(card()) and "systemd-run &lt;거절&gt;" in top(card())
    b = board()
    assert "다리를 못 맞췄다" in pc_view.render_page(b, bad=None, warn="", now=NOW, token="T", far=pc_view.far_of(b))


def said(monkeypatch, why):
    """다리를 못 맞춘 띠의 줄들(머리와 끝줄은 뺀다)."""
    band = pc_view._failed_band({"failed": {"at": "", "why": why}, "pcs": {"w1": {}, "w2": {}}})
    return [re.sub(r"<[^>]+>", "", p) for p in re.findall(r"<p>(.*?)</p>", band, re.S)]


def test_a_failed_link_start_says_one_line_per_pc_without_unit_names(monkeypatch):
    bad = lambda unit, why="거절": f"유닛 {unit} 을 못 띄웠다: {why}"      # noqa: E731
    assert said(monkeypatch, "; ".join([bad("watchdog-dbdoor-c2698695"), bad("watchdog-link-w1-c2698695", "Unit watchdog-link-w1-c2698695.service failed; 다시 본다")])) == [
        "관제소 PC — DB 문을 못 띄웠다: 거절", "w1 — 다리를 못 띄웠다: Unit 그 유닛 failed; 다시 본다"]
    got = said(monkeypatch, "; ".join(bad(f"watchdog-link-{n}") for n in ("w1", "w2", "farm-7", "lg", "x1")))
    assert [g.split(" — ")[0] for g in got] == ["w1", "w2", "farm-7", "그 밖에 2대"]
    assert said(monkeypatch, "OSError: 못 돌렸다") == ["OSError: 못 돌렸다"]


def test_a_failed_link_start_that_was_cut_short_does_not_invent_a_pc(monkeypatch):
    full = "; ".join(f"유닛 watchdog-link-{n} 을 못 띄웠다: {'가' * 100}" for n in ("w1", "w2", "farm-7"))
    got = said(monkeypatch, full[:300])
    assert [g.split(" — ")[0] for g in got] == ["w1", "w2", "더 있을 수 있다"]


def test_the_hub_has_one_name_once_another_pc_runs_sessions(conn, monkeypatch):
    """띄울 PC 고르기와 같은 이름이고 등록한 이름은 곁에 선다. 다른 PC 가 없으면 앞 그대로다."""
    link(monkeypatch)
    ready()
    b = board()
    alone = card(b)
    assert "<b>hub</b>" in alone and "이 머신 · local" in alone
    monkeypatch.setattr(pc_view.mirror, "pcs", lambda: ["w1"])
    h, page = card(b), pc_view.render_page(b, bad=None, warn="", now=NOW, token="T", far=pc_view.far_of(b))
    assert "<b>관제소 PC</b>" in h and "<b>hub</b>" not in h and "hub · local" in h and "관제소 PC 고치기" in h and 'name="name" value="hub"' in h
    assert ">관제소 PC</a>" in page and ">hub</a>" not in page and "hub" in page


def test_what_cannot_be_read_is_said_and_the_card_still_stands(conn, monkeypatch):
    link(monkeypatch)
    ready()
    monkeypatch.setattr(pcleave, "_homes", lambda c, n: 1 / 0)
    h = card()
    assert "못 읽었다" in top(h) and "세션은 모른다" in h and "hub" in h


def test_leaving_shows_the_steps_and_only_the_buttons_that_work(conn, monkeypatch):
    link(monkeypatch)
    ready()
    monkeypatch.setattr(pcleave, "kick", lambda: None)
    pcleave.start(conn, "w1", now=NOW)
    seen = {"live": [{"bg": "ab12", "sid": "s", "name": "일", "started_at": (NOW - 60) * 1000}]}
    real = pcleave._sessions
    monkeypatch.setattr(pcleave, "_sessions", lambda c, n: {**real(c, n), "lost": "", "never": False, **seen})
    h = top(card())
    assert "w1 세션 정리" in h and "2 / 5" in h and "정리 취소" in h and "1개가 끝나기를 기다린다" in h
    assert "claude auth logout" not in h and "pc-copy" not in h and "세션이 끝난 뒤" in h       # 도는 세션이 로그인을 잃는다
    assert "그래도 뺀다" not in h and "세션 정리 2 / 5" in card()
    p = panel(card())
    assert "pc-stop" not in p and 'class="pc-del"' not in p and "세션을 정리하는 중" in p
    seen.update(live=[], lost="w1 이 닿지 않는다")
    h = top(card())
    assert "w1 에 닿지 않는다" in h and "그래도 뺀다" in h and "work-permit" in h and "저절로 마저 거둔다" in h
    assert "<code>claude auth logout</code>" in h and "ssh -t" not in h and "w1 앞에서 친다" in h              # 관제소에서는 안 닿는다
    h = top(card([{**p, "reach": True} for p in board()]))                                       # 다리만 끊겼고 ssh 는 닿는다
    assert "ssh -t me@w1.example" in h and "앞에서 친다" not in h


def test_a_login_left_behind_stays_after_the_row_is_gone(conn, monkeypatch):
    monkeypatch.setattr(errand, "used", lambda: True)
    pcs.delete(conn, "w1")
    conn.execute("INSERT INTO setting(key, value, updated) VALUES(?, ?, '')", (pcleave.LOGIN + "w1", json.dumps({"at": NOW - 60, "ssh": ROW["ssh"]})))
    conn.commit()
    h = card()
    assert "w1 에 남은 로그인" in h and 'action="' in h and "/settings/pc/login-gone" in h and "ssh -t me@w1.example" in h
    left = h.split("w1 에 남은 로그인")[1].split("</ul>")[0]
    assert "work-permit" not in h and left.count("<li>") == 2 and left.index("claude auth logout") < left.index("owner.json")
    conn.execute("UPDATE setting SET value=? WHERE key=?", (json.dumps({"at": NOW - 60, "ssh": ROW["ssh"], "permit": True}), pcleave.LOGIN + "w1"))
    conn.commit()
    left = card().split("w1 에 남은 로그인")[1].split("</ul>")[0]
    assert left.count("<li>") == 4 and left.index("claude auth logout") < left.index("work-permit") < left.index("owner.json")


def test_the_batches_tied_to_a_pc_tell_a_wrong_name(conn, monkeypatch):
    import batch
    import sitecfg
    link(monkeypatch)
    monkeypatch.setattr(batch, "CATALOG", {"lic": {"name": "키 감시", "where": "res:license"}, "bk": {"name": "백업", "where": "res:backup", "res_note": "아직 못 옮긴다"}, "x": {"name": "엑스"}})
    monkeypatch.setattr(sitecfg, "get", lambda k, d=None: "")
    foot = card().split("pc-foot")[1]
    assert "도는 배치 2 — 지금은 모두 관제소 PC" in foot and "license = &quot;w1&quot;" in foot and "아직 못 옮긴다" in foot and "backup = " not in foot
    monkeypatch.setattr(sitecfg, "get", lambda k, d=None: "zz" if k.endswith("license") else "")
    foot = card().split("pc-foot")[1]
    assert "등록 안 된 PC 에 적힌 것 1" in foot and 'class="pmore" open' in foot and "zz 는 등록된 PC 가 아니라" in foot
    assert "license = " not in foot                      # 줄이 이미 있다 — 더하면 키가 겹쳐 사이트 설정이 깨진다
    monkeypatch.setattr(sitecfg, "get", lambda k, d=None: "")
    monkeypatch.setattr(pcleave, "kick", lambda: None)
    pcleave.start(conn, "w1", now=NOW)
    assert "license = " not in card().split("pc-foot")[1]                  # 빼는 중인 PC 로 옮기라고 안 한다


def merged_memory(*rows):
    """`claude-merge.jsonl` 에 `(며칠 전, PC, 겹친 수, 부딪힌 파일들)` 을 심는다."""
    os.makedirs(os.path.dirname(wdhome.path(gather.MERGES)), exist_ok=True)
    with open(wdhome.path(gather.MERGES), "w", encoding="utf-8") as f:
        for i, (ago, pc, both, names) in enumerate(rows):
            f.write(json.dumps({"at": gather._stamp(time.time() - ago * 86400), "pc": pc, "of": f"a{i} b{i}", "both": both,
                                "clash": sum("memory/" in n for n in names), "names": {n: pc for n in names}}) + "\n")


def memory_line(monkeypatch):
    import batch
    link(monkeypatch)
    monkeypatch.setattr(batch, "CATALOG", {})
    return card()


def test_the_memory_overlap_stands_as_one_closed_line_with_the_last_clash_inside(conn, monkeypatch):
    merged_memory((9, "w1", 50, ["memory/old.md"]), (2, "w1", 100, ["projects/-srv-a/memory/reference_a.md"]),
                  (1, "w1", 35, ["CLAUDE.md"]))
    foot = memory_line(monkeypatch).split("pc-foot")[1]
    assert "다른 PC 의 세션이 같은 기억 파일을 고친 것 7일 135번 · " in foot and '<span class="hot">부딪힌 것 1번</span>' in foot
    assert 'class="pmore">' in foot and "w1, reference_a.md" in foot and "old.md" not in foot and "CLAUDE.md" not in foot


def test_a_memory_overlap_without_a_clash_has_nothing_to_open(conn, monkeypatch):
    merged_memory((1, "w1", 3, []))
    foot = memory_line(monkeypatch).split("pc-foot")[1]
    assert '<div class="ln">' in foot and "7일 3번" in foot and "부딪힌" not in foot and "<details" not in foot.split("</div>")[0]


def test_no_overlap_on_record_draws_nothing(conn, monkeypatch):
    for rows in ((), ((9, "w1", 4, []),)):
        merged_memory(*rows)
        h = memory_line(monkeypatch)
        assert "같은 기억" not in h and "pc-foot" not in h


def test_the_overlap_is_not_read_without_a_session_pc(monkeypatch):
    c = tracker.connect()
    pcs.add(c, HUB, 0)
    pcs.add(c, {**ROW, "jobs": "run"}, 0)
    c.commit()
    c.close()
    monkeypatch.setattr(errand, "used", lambda: True)
    for name in ("overlaps", "last_clash"):
        monkeypatch.setattr(gather, name, lambda *a, **kw: pytest.fail("겹친 수를 읽었다"))
    assert "같은 기억" not in card() and pc_view.far_of(board())["mem"] is None


def test_each_copy_button_says_what_it_copies(conn, monkeypatch):
    import batch
    import sitecfg
    link(monkeypatch)
    ready(back=[GIT])
    monkeypatch.setattr(batch, "CATALOG", {"lic": {"name": "키 감시", "where": "res:license"}})
    monkeypatch.setattr(sitecfg, "get", lambda k, d=None: "")
    h = card()
    assert 'aria-label="명령 복사 — git 이름이 없다"' in top(h) and 'title="줄 복사 (c)" aria-label="줄 복사 — 키 감시"' in h


def test_a_db_that_cannot_be_read_does_not_hide_the_pc_values(conn, monkeypatch):
    b = board()
    with monkeypatch.context() as m:
        m.setattr(tracker, "connect", lambda *a, **k: (_ for _ in ()).throw(OSError("잠겼다")))
        far = pc_view.far_of(b)
    for h in (pc_view.settings_card("T", b, NOW, far=far), pc_view.render_page(b, bad=None, warn="", now=NOW, token="T", far=far)):
        assert "세션을 맡긴 PC 의 값을 못 읽었다" in h and "OSError" in h and "me@w1.example" in h and "못 띄" not in h


def test_seats_are_guessed_from_memory_only_when_nothing_was_saved(conn):
    assert [pc_view._seats_guess({"mem_total": g << 30}) for g in (2, 15, 64)] == [1, 3, 8] and pc_view._seats_guess(None) == 2
    b = [{**p, "jobs": "run", "session_slots": 0, "sample": {"mem_total": 15 << 30}} if p["name"] == "w1" else p for p in board()]
    p = panel(pc_view.settings_card("T", b, NOW))
    assert re.search(r'name="session_slots"[^>]*value="3"', p) and "15.0 GiB 를 보고 3 를 채워" in p


@pytest.mark.parametrize("cmd", ["claude auth login", "cd ~/app && claude", "git config --global user.name 'A B' && git config user.email 'a@b'", "echo '$HOME' \"x\"", "claude -p 'a \"b\" $c'"])
def test_the_command_reaches_the_other_shell_unchanged(cmd, tmp_path):
    """찍은 한 줄을 진짜 셸로 쳐서, ssh 가 건넨 글을 다시 셸이 풀었을 때 처음 명령인지 본다."""
    import subprocess
    (tmp_path / "ssh").write_text('#!/bin/sh\nprintf %s "$3"\n')
    (tmp_path / "bash").write_text('#!/bin/sh\nprintf %s "$2"\n')
    for f in ("ssh", "bash"):
        (tmp_path / f).chmod(0o755)
    env = {**os.environ, "PATH": f"{tmp_path}:{os.environ['PATH']}"}
    got = subprocess.run(["/bin/sh", "-c", pc_view._ssh("me@w1", cmd)], env=env, capture_output=True, text=True).stdout
    if "claude" in cmd:
        got = subprocess.run(["/bin/sh", "-c", got], env=env, capture_output=True, text=True).stdout
    assert got == cmd
