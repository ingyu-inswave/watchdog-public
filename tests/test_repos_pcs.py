"""저장소 화면의 PC 쪽(`repos_pcs`, 이슈 #20676 판 7) — 어느 PC 에 있나, 놓는 걸음, 집 고르기와 옮기기. 다른 PC 의 사실은 읽는 함수의 답으로 심는다."""
import re
import time

import pytest

import mirror
import pcmark
import pcready
import pcs
import repohome
import repolay
import repos_page
import repos_pcs
import sessguard
from test_repo_add import w  # noqa: F401 — 픽스처
from test_repos_steps import c, plain, with_conn  # noqa: F401
from test_repos_steps import post as step

READY = {"known": True, "why": "", "ok": True, "at": 1, "ssh": "", "front": [], "back": [], "repos": {}}


class Far:
    """작업자 w1·w3 의 사실. `there`·`trust` 는 저장소 `old` 가 있나와 신뢰하나, `gone` 은 닿지 않는 PC, `items` 는 그 저장소의 갖출 것."""

    def __init__(self, path):
        self.path, self.there, self.trust, self.gone, self.items = path, {"w1"}, {"w1"}, {}, {}

    def places(self, pc):
        return ({self.path} if pc in self.there else set(), {self.path} if pc in self.trust else set())

    def state(self, pc):
        return {**READY, "repos": {"old": {"path": self.path, "trust": pc in self.trust, "run": False, "items": self.items.get(pc, [])}} if pc in self.there else {}}


@pytest.fixture
def far(c, w, monkeypatch):  # noqa: F811
    w.registered()
    path = next(j["path"] for j in repos_page.judged()[0] if j["key"] == "old")
    f = Far(path)

    def seed(conn):
        for name, ssh in (("tower", "local"), ("w1", "me@w1"), ("w3", "me@w3")):
            conn.execute("INSERT INTO pc(name, ssh, jobs, on_mode, created, updated) VALUES(?,?,'session','always',1,1)", (name, ssh))
        conn.commit()
    with_conn(seed)
    monkeypatch.setattr(sessguard, "has_far", lambda: True)
    monkeypatch.setattr(sessguard, "away_why", lambda pc: f.gone.get(pc, ""))
    monkeypatch.setattr(mirror, "places", f.places)
    monkeypatch.setattr(pcmark, "lost_text", lambda pc: f"{pc} 이 3분째 닿지 않는다 · 마지막 값" if pc in f.gone else "")
    monkeypatch.setattr(pcready, "state", f.state)
    monkeypatch.setattr(pcready, "takes", lambda pc, key: (pc in f.trust and not f.items.get(pc), "모자라다"))
    monkeypatch.setattr(repos_pcs, "_LOOKS", {})
    monkeypatch.setattr(repos_pcs, "_MOVES", {})
    return f


def judged(key="old"):
    return next(j for j in repos_page.judged()[0] if j["key"] == key)


def names(j):
    return {p["name"]: p["state"] for p in j["far"]["pcs"]}


def test_without_another_pc_nothing_is_said(c, w, monkeypatch):  # noqa: F811
    w.registered()
    html = repos_page.render_page("t")
    body = html[html.index('<div class="rs">'):html.index("<noscript>", html.index('<div class="rs">'))]
    assert "rh-" not in body and "data-repo-live" not in body and "far" not in judged()
    asked = []
    monkeypatch.setattr(pcs, "rows", lambda conn: asked.append(1) or [])
    repos_page.judged()
    assert not asked


def test_the_row_and_the_panel_say_where_it_is(far):
    j = judged()
    assert names(j) == {"tower": "ok", "w1": "ok", "w3": "none"} and j["far"]["home"] == "tower"
    html = repos_page.row_html(j, "t")
    assert "집 tower · w1" in html and "이 저장소가 있는 PC" in html and "아직 없다 · 눌러서 놓는다" in html and "tower 의 폴더" in html
    far.trust.clear()
    assert names(judged())["w1"] == "trust" and "w1 에서 할 일 하나" in repos_page.row_html(judged(), "t")
    far.gone["w1"] = "w1 이 끊겼다"
    assert names(judged())["w1"] == "away"


def test_a_repo_is_laid_from_the_screen(c, far, monkeypatch):  # noqa: F811
    spawned = []
    monkeypatch.setattr(repolay, "_spawn", lambda pc, key: spawned.append((pc, key)) or "")
    code, d = step(c, repos_pcs.PC_PATH, {"key": "old", "pc": "w3"})
    assert code == 200 and "w3 에 놓기" in plain(d["step"]) and "data-repo-live" not in d["step"]
    for _again in range(2):
        code, d = step(c, repos_pcs.LAY_PATH, {"key": "old", "pc": "w3"})
        assert code == 200 and "그만 보내기" in d["step"] and "data-repo-live" in d["step"]
    assert spawned == [("w3", "old")] and "w3 에 놓는 중" in d["row_html"] and "data-repo-live" in repos_page.render_list([judged()], "t")
    repolay._write("w3", "old", {**repolay._read("w3", "old"), "step": "send", "state": "run", "phase": "write", "pct": 62, "sent": "1.6GB"})
    monkeypatch.setattr(repolay, "running", lambda pc, key: True)
    text = step(c, repos_pcs.PC_PATH, {"key": "old", "pc": "w3"})[1]["step"]
    assert 'aria-valuenow="62"' in text and "보낸 양 1.6GB" in text
    monkeypatch.setattr(repolay, "running", lambda pc, key: False)
    text = step(c, repos_pcs.PC_PATH, {"key": "old", "pc": "w3"})[1]["step"]
    assert "끝을 안 적고 사라졌다" in text and "다시 놓기" in text and "만든 폴더는 그대로" in text


def test_a_repo_just_laid_does_not_go_back_to_the_form(c, far, monkeypatch):  # noqa: F811
    """다 놓은 뒤 거울이 새 폴더를 알려 오기까지의 몇 초 — 판은 계속 다시 묻고, 오래 안 보이면 없는 것이다."""
    def ask():
        return step(c, repos_pcs.PC_PATH, {"key": "old", "pc": "w3"})[1]["step"]
    repolay._write("w3", "old", {"ssh": "me@w3", "at": time.time(), "state": "done", "step": "trust", "pct": 100, "trust": None})
    text = ask()
    assert "w3 에 놓기" not in plain(text) and "새 폴더를 알려 오기를 기다린다" in plain(text) and "data-repo-live" in text
    assert text.count('class="is-done"') == 2 and "data-repo-live" in repos_page.render_list([judged()], "t")
    monkeypatch.setattr(repos_pcs, "SETTLE_SEC", 0)
    assert "w3 에 놓기" in plain(ask()) and names(judged())["w3"] == "none"


def test_what_a_person_types_is_shown(c, far):  # noqa: F811
    far.trust.clear()
    text = step(c, repos_pcs.PC_PATH, {"key": "old", "pc": "w1"})[1]["step"]
    assert "ssh -t me@w1" in text and "폴더 신뢰" in text and "data-copy" in text
    far.trust.add("w1")
    far.items["w1"] = [{"key": "dev-check", "level": "block", "text": "old 의 개발 환경 확인이 졌다", "cmd": "cat /srv/log", "on": "w1"}]
    text = step(c, repos_pcs.PC_PATH, {"key": "old", "pc": "w1"})[1]["step"]
    assert "개발 환경 확인이 졌다" in text and "cat /srv/log" in text and "ssh -t me@w1" in text


def settle(c, path, form, want):  # noqa: F811
    until = time.monotonic() + 10
    while time.monotonic() < until:
        text = step(c, path, form)[1]["step"]
        if want in plain(text):
            return text
        time.sleep(0.05)
    raise AssertionError(plain(text))


def test_the_home_is_picked_and_moved(c, far, monkeypatch):  # noqa: F811
    good = {"base": "a", "on": judged()["base"], "dirty": False, "doing": False, "login": ""}
    monkeypatch.setattr(repohome, "_at", lambda pc, key, push=False: good)
    monkeypatch.setattr(repohome, "show", lambda conn, key: {"stuck": []})
    did = []

    def change(conn, key, pc):
        did.append((key, pc))
        if len(did) == 1:
            raise repohome.Refused("w1 의 old 에 커밋 안 한 것이 있다")
        with_conn(lambda conn: (conn.execute("UPDATE repo SET home=? WHERE key=?", (pc, key)), conn.commit()))
        return "바꿨다"
    monkeypatch.setattr(repohome, "change", change)
    text = settle(c, repos_pcs.HOME_PATH, {"key": "old"}, "옮길 수 있다")
    text = settle(c, repos_pcs.HOME_PATH, {"key": "old"}, "w1 로 집 옮기기")
    assert re.search(r'value="w1"[^>]*checked', text) and "저장소가 없다. 먼저 놓는다" in plain(text) and 'form="rh-w3"' in text
    assert step(c, repos_pcs.MOVE_PATH, {"key": "old", "to": "nope"})[0] == 400 and not did
    step(c, repos_pcs.MOVE_PATH, {"key": "old", "to": "w1"})
    text = settle(c, repos_pcs.HOME_PATH, {"key": "old", "was": "w1"}, "안 옮겼다")
    assert "집은 그대로 tower" in plain(text) and "커밋 안 한 것이 있다" in text
    step(c, repos_pcs.MOVE_PATH, {"key": "old", "to": "w1"})
    settle(c, repos_pcs.HOME_PATH, {"key": "old", "was": "w1"}, "w1 로 옮겼다")
    assert did == [("old", "w1")] * 2 and judged()["far"]["home"] == "w1"
    # 옮긴 뒤 콘솔이 다시 떴다 — 기억이 없어도 DB 의 집으로 말한다
    assert "옮겼다" in plain(step(c, repos_pcs.HOME_PATH, {"key": "old", "was": "w1"})[1]["step"])
    far.gone["w1"] = "w1 이 끊겼다"
    html = repos_page.row_html(judged(), "t")
    assert "머지와 push 가 섰다" in html and re.search(r"disabled>집 옮기기", html) and "닿지 않는다" in html
    assert step(c, repos_pcs.MOVE_PATH, {"key": "old", "to": "tower"})[0] == 400


def test_a_pc_that_cannot_be_the_home_says_why(c, far, monkeypatch):  # noqa: F811
    base = judged()["base"]
    monkeypatch.setattr(repohome, "_at", lambda pc, key, push=False: {"base": "a", "on": base, "login": "denied"})
    monkeypatch.setattr(repohome, "show", lambda conn, key: {"stuck": ["old 의 push 세션이 살아 있다"]})
    text = settle(c, repos_pcs.HOME_PATH, {"key": "old"}, "고를 수 있는 PC 가 없다")
    assert "gh auth login" in text and "ssh -t me@w1" in text and "지금은 못 옮긴다" in text and "data-repo-live" not in text


def test_what_does_not_follow_the_home(monkeypatch, tmp_path):
    import config
    (tmp_path / ".claude").symlink_to(tmp_path)
    monkeypatch.setattr(config, "MERGE_REPOS", {"big": {"push": {"how": "batch"}, "path": str(tmp_path)}, "me": {"path": ""}, "x": {}})
    monkeypatch.setattr(config, "SELF_REPO", ("me",))
    heads = {k: " ".join(a for a, _b in repos_pcs.differs(k, "w1", "tower")) for k in ("big", "me", "x")}
    assert "주간 push 집계" in heads["big"] and "링크" in heads["big"] and "발행" in heads["me"] and heads["x"] == ""



@pytest.mark.parametrize("state", ["failed", "stopped", "run"])      # `run` 은 도는 프로세스가 없어 `lost` 다
def test_a_laying_that_failed_after_the_folder_appeared_stays_failed(far, monkeypatch, state):
    far.there.add("w3")
    repolay._write("w3", "old", {"ssh": "me@w3", "at": time.time(), "state": state, "step": "send"})
    monkeypatch.setattr(repolay, "running", lambda pc, key: False)

    def seen(items=None, at=1):
        monkeypatch.setattr(pcready, "state", lambda pc: {**far.state(pc), "at": at} if items is None else
                            {**READY, "at": at, "repos": {"old": {"path": far.path, "trust": False, "run": False, "items": items}}})
    monkeypatch.setattr(pcready, "state", lambda pc: {**READY, "repos": {}})
    assert names(judged())["w3"] == "fail"              # 진 뒤에 본 것이 아직 없다
    seen([])
    assert names(judged())["w3"] == "fail"              # 놓기 앞에 본 것
    seen([{"key": "base", "level": "block", "text": "기준 브랜치가 안 왔다"}], at=time.time() + 60)
    assert names(judged())["w3"] == "fail"
    seen([], at=time.time() + 60)
    assert names(judged())["w3"] == "trust"             # 뒤에 본 것에 막힘이 없으면 다음 할 일로 간다


def test_the_list_keeps_asking_while_something_runs_after_the_panel_is_shut(c, far, monkeypatch):  # noqa: F811
    monkeypatch.setattr(repolay, "_spawn", lambda pc, key: "")
    assert "live" not in step(c, repos_pcs.PC_PATH, {"key": "old", "pc": "w3"})[1]
    d = step(c, repos_pcs.LAY_PATH, {"key": "old", "pc": "w3"})[1]              # 화면에서 시작하면 답이 목록 폼을 싣는다
    assert "data-repo-live" in d["live"] and repos_pcs.LIST_PATH in d["live"]
    repolay._write("w3", "old", {**repolay._read("w3", "old"), "state": "done", "step": "trust"})
    far.there.add("w3")                                 # 새 폴더가 거울에 닿았다
    assert "live" not in step(c, repos_pcs.PC_PATH, {"key": "old", "pc": "w3"})[1]
    repos_pcs._MOVES["old"] = {"to": "w1", "at": time.time(), "done": False, "ok": False, "text": ""}
    assert "data-repo-live" in repos_page.render_list([judged()], "t")          # 집을 옮기는 동안에도
    assert "data-repo-live" in step(c, repos_pcs.PC_PATH, {"key": "old", "pc": "w1"})[1]["live"]
    repos_pcs._MOVES["old"]["done"] = True
    assert "data-repo-live" not in repos_page.render_list([judged()], "t")


def test_a_move_that_lost_with_the_panel_shut_is_told_on_the_next_open(c, far, monkeypatch):  # noqa: F811
    monkeypatch.setattr(repohome, "_at", lambda pc, key, push=False: {"base": "a", "on": judged()["base"], "login": ""})
    monkeypatch.setattr(repohome, "show", lambda conn, key: {"stuck": []})
    repos_pcs._MOVES["old"] = {"to": "w1", "at": time.time(), "done": True, "ok": False, "text": "w1 의 old 에 커밋 안 한 것이 있다"}
    assert "커밋 안 한 것이 있다" in step(c, repos_pcs.HOME_PATH, {"key": "old"})[1]["step"]
    assert "커밋 안 한 것이 있다" not in step(c, repos_pcs.HOME_PATH, {"key": "old"})[1]["step"]          # 한 번 봤으면 지난 일이다


def test_a_hub_without_the_folder_is_not_offered_a_laying(c, far, monkeypatch):  # noqa: F811
    monkeypatch.setattr(repohome, "_at", lambda pc, key, push=False: {"base": "a", "on": judged()["base"], "login": ""})
    monkeypatch.setattr(repohome, "show", lambda conn, key: {"stuck": []})
    j = judged()
    j["far"]["pcs"][1:] = [{"name": "tower", "hub": True, "ssh": "local", "path": far.path, "state": "none", "why": ""}]
    text = repos_pcs.home_step(j, "t")
    assert "tower 에 놓기" not in text and "tower 보기" in text and "먼저 놓는다" not in text
