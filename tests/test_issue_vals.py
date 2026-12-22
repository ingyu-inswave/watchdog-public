"""이슈 #20621 판 2 — 고르는 판의 속(`issue_vals`)과 「담당을 클로드로 바꾸면」 묻기(`tracker.launch_queue(as_claude=)`).

판의 줄은 서버가 그린다. 그래서 여기서 재는 것은 두 가지다 — 줄에 실은 칸(`data-body` + 가드)을 그대로 지금 주소에 넣으면 저장되고,
「뜬다」고 적은 이슈는 담당을 정하면 정말 대기열에 든다.
"""
import datetime as dt
import html.parser
import json
from urllib.parse import parse_qs, urlencode

import pytest

import acctroom
import config
import helpers
import issue_vals
import issues
import launchgate
import pace
import repo_pick
import repos
import sessguard
import team_fixture
import tracker

LIVE = [{"bg": "abcd1234", "sid": "s", "status": "busy", "busy": True, "cwd": "", "sock": "", "kind": ""}]
GO = "세션이 저절로 뜬다. 10분마다 빈 자리를 보고 띄운다"
NOW = "2026-12-05T10:00:00"


@pytest.fixture(autouse=True)
def _web():
    """화면의 요청처럼 — 담당 클로드는 사람 손(`web`)에서만 확정되고, 아니면 제안으로 남는다."""
    tracker.set_src("web", "POST /시험", session="")
    yield
    tracker.clear_src()


def _day(n):
    return (dt.date.fromisoformat(tracker.today_str()) + dt.timedelta(days=n)).isoformat()


def _issue(conn, tags="repo:aa", **kw):
    iid = tracker.create(conn, "담당 시험", size="S", tags=tags, **kw)
    assert iid
    return iid


def _row(conn, iid):
    return tracker.get(conn, iid)


def _note(conn, iid, live=()):
    return issue_vals.claude_note(conn, _row(conn, iid), live=list(live))


def _queued(conn, iid):
    return iid in [r["id"] for r in tracker.launch_queue(conn, limit=None)]


def _pick_claude(iid):
    code, body, _ = issues.handle_set(iid, parse_qs(urlencode({"fmt": "json", "set": "owner", "owner": "claude"})))
    assert code == 200 and json.loads(body)["ok"], body


# ── 담당 「클로드」 줄의 글 ────────────────────────────────────────────

def _open(conn):
    return _issue(conn)


def _doing(conn):
    iid = _issue(conn)
    tracker.update(conn, iid, state="doing")
    return iid


def _hold(conn):
    iid = _issue(conn)
    tracker.update(conn, iid, state="hold")
    return iid


def _done(conn):
    iid = _issue(conn)
    tracker.update(conn, iid, state="done")
    return iid


def _recheck(conn):
    iid = _issue(conn)
    tracker.recheck_set(conn, iid, _day(3), _day(0), "답")
    return iid


def _merge(conn):
    return _issue(conn, "repo:aa,wait:merge")


def _dep(conn):
    iid, other = _issue(conn), _issue(conn)
    assert tracker.add_dep(conn, iid, other) is None
    return iid


def _ask(conn):
    iid = _issue(conn)
    assert tracker.add_decision(conn, iid, title="무엇으로", body="본문")
    return iid


def _resv(conn):
    iid = _issue(conn)
    tracker.resv_set(conn, iid, _day(3), "")
    return iid


def _manual(conn):
    return _issue(conn, f"repo:aa,{tracker.NO_LAUNCH_TAG}")


def _norepo(conn):
    return _issue(conn, "")


def _cap0(conn):
    tracker.setting_set(conn, "launch.queue_cap", "0")
    return _issue(conn)


def _push(conn):                 # 표에 없는 까닭
    return _issue(conn, "repo:aa,wait:push")


def _acct_full(conn):
    tracker.setting_set(conn, "launch.acct_floor", "80")
    acctroom.publish([{"name": "a1", "weekly_pct": 85, "active": True}])
    return _issue(conn)


def _dep_no(conn):
    return _row(conn, _issue(conn))["id"]


TABLE = [
    (_open, (), GO, True),
    (_doing, LIVE, "지금 도는 세션은 그대로다. 새로 띄우지 않는다", False),
    (_doing, (), "상태가 진행이라 저절로 뜨지 않는다", False),
    (_hold, (), "보류를 풀 때까지 뜨지 않는다", False),
    (_done, (), "닫힌 이슈라 세션이 뜨지 않는다", False),
    (_recheck, (), "다시 챙길 날까지는 뜨지 않는다", False),
    (_merge, (), "머지를 기다리는 동안은 뜨지 않는다", False),
    (_dep, (), "선행 #{dep} 이 끝날 때까지 뜨지 않는다", False),
    (_ask, (), "결정에 답할 때까지 뜨지 않는다", False),
    (_resv, (), "예약한 날에 뜬다", False),
    (_manual, (), "사람이 띄울 판이라 저절로 뜨지 않는다", False),
    (_norepo, (), "어느 저장소에서 띄울지 묻는 결정이 먼저 온다", False),
    (_cap0, (), "자동 발사가 꺼져 있어 저절로 뜨지 않는다", False),
    (_push, (), "지금은 저절로 뜨지 않는다", False),
    (_acct_full, (), "계정 여유가 돌아올 때까지 뜨지 않는다", False),
    (_open, LIVE, "도는 세션이 있어 저절로 뜨지 않는다. 사람이 띄울 판이 된다", False),
]


@pytest.mark.parametrize("make,live,text,go", TABLE, ids=[f"{c[0].__name__}-{i}" for i, c in enumerate(TABLE)])
def test_담당_클로드_줄의_글(conn, make, live, text, go):
    iid = make(conn)
    if "{dep}" in text:
        text = text.format(dep=tracker.open_blockers_map(conn, [iid])[iid][0])
    assert _note(conn, iid, live) == (text, go)


@pytest.mark.parametrize("make,live,text,go", TABLE, ids=[f"{c[0].__name__}-{i}" for i, c in enumerate(TABLE)])
def test_뜬다고_한_이슈는_담당을_클로드로_적으면_대기열에_든다(conn, make, live, text, go):
    """짝 시험 — 「뜬다」면 저장 뒤 대기열에 들고 문도 안 막는다. 「안 뜬다」면 대기열에 없거나 문이 막거나 저장소를 먼저 묻거나 상한이 0 이다."""
    iid = make(conn)
    before = _row(conn, iid)["owner"]
    said = _note(conn, iid, live)[1]
    assert _row(conn, iid)["owner"] == before          # 묻기만 한다
    _pick_claude(iid)
    will = (_queued(conn, iid) and launchgate.block(conn, _row(conn, iid), by="queue") is None
            and pace.cap(conn, "queue") > 0 and bool(repos.repo_key_for(conn, iid))
            and launchgate.acct_block(conn, "queue") is None and not sessguard.in_the_way(live, tracker.owned_bg_ids(conn)))
    assert said == go == will


@pytest.mark.parametrize("status,ours,go", [("busy", True, False), ("idle", True, True), ("idle", False, False), (None, True, True)])
def test_열린_이슈에_산_세션이_있으면_발사_가드와_같은_답을_한다(conn, status, ours, go):
    """발사 가드는 쉬는 관제소 세션을 멈추고 띄운다 — 그때까지 「안 뜬다」고 하면 거꾸로 틀린다."""
    iid, bg = _issue(conn), "abcd1234"
    if ours:
        tracker.add_session(conn, iid, "lbl", bg + "-0", bg, origin="launch")
    else:
        tracker.attach_session(conn, iid, bg, {"sid": bg + "-0"}, origin="attach")
    if _row(conn, iid)["state"] != "open":
        tracker.update(conn, iid, state="open")
    rows = [] if status is None else [{"bg": bg, "sid": bg + "-0", "status": status}]
    live, stopped = sessguard.live_bound(conn, iid, rows), []
    assert bool(live) == (status is not None) and (bg in tracker.owned_bg_ids(conn)) is ours
    assert _note(conn, iid, live)[1] is go
    assert sessguard.clear_for_launch(conn, iid, registry=lambda: [] if stopped else rows, sleep=lambda s: None,
                                      stop=lambda b: stopped.append(b) or (True, ""))[0] is go


def test_조정_이슈는_산_조정자가_있어도_뜬다고_한다(conn):
    """조정 이슈의 발사는 산 세션 가드를 안 탄다(`issues._auto_launch` 의 조정 갈래)."""
    iid = _issue(conn, f"repo:aa,{tracker.COORD_TAG}")
    assert _note(conn, iid, LIVE) == (GO, True)


def test_계정_여유가_있거나_기준을_껐으면_뜬다고_한다(conn):
    iid = _acct_full(conn)
    tracker.setting_set(conn, "launch.acct_floor", "95")
    assert _note(conn, iid) == (GO, True)
    tracker.setting_set(conn, "launch.acct_floor", "0")
    assert _note(conn, iid) == (GO, True)


def test_못_띄우는_저장소면_뜬다고_하지_않고_까닭을_말한다(conn):
    """대기열은 저장소가 세션을 띄울 수 있나를 안 본다 — 골라 놓고 발사에서 실패할 이슈에 「저절로 뜬다」고 하면 안 된다."""
    iid = _open(conn)
    bad = {"key": "aa", "repo": {"can_launch": False, "state": "nolaunch", "word": "세션 못 띄움", "caps": {"session": {"text": "폴더 신뢰가 없다"}}}}
    ok = {"key": "aa", "repo": {"can_launch": True}}
    assert issue_vals.claude_note(conn, _row(conn, iid), live=[], repo=bad) == ("띄우려다 실패한다. 세션 못 띄움 · 폴더 신뢰가 없다", False)
    assert issue_vals.claude_note(conn, _row(conn, iid), live=[], repo=ok) == (GO, True)


def test_as_claude_는_그_이슈_하나만_같은_조건으로_거른다(conn):
    a, b = _issue(conn), _issue(conn)
    assert [r["id"] for r in tracker.launch_queue(conn, limit=None, as_claude=b)] == [b]
    assert not _queued(conn, a) and not _queued(conn, b)
    tracker.update(conn, a, state="hold")
    assert tracker.launch_queue(conn, limit=None, as_claude=a) == []


def _team(conn, assignee, **cols):
    team_fixture.joined(conn)
    conn.execute("INSERT INTO team_person(login, disabled, updated) VALUES('alice', 0, ?)", (NOW,))
    conn.execute("INSERT INTO team_person(login, disabled, updated) VALUES('bob', 0, ?)", (NOW,))
    conn.commit()
    return team_fixture.team_issue(conn, 150, title="팀 일", size="S", tags="repo:none", assignee=assignee, **cols)


@pytest.mark.parametrize("assignee,text,go", [("", GO, True), ("alice", GO, True), ("bob", "지금은 저절로 뜨지 않는다", False)])
def test_팀_이슈는_담당을_정하면_채워질_팀_담당까지_친다(conn, assignee, text, go):
    iid = _team(conn, assignee)
    assert _note(conn, iid) == (text, go)
    _pick_claude(iid)
    assert _queued(conn, iid) is go


def test_이_PC_의_팀_이슈_자동_발사가_꺼지면_꺼졌다고_한다(conn):
    iid = _team(conn, "alice")
    tracker.setting_set(conn, "launch.team_auto", "0")
    assert _note(conn, iid) == ("자동 발사가 꺼져 있어 저절로 뜨지 않는다", False)


# ── 판의 속 ──────────────────────────────────────────────────────────

class Panel(html.parser.HTMLParser):
    """판 한 장 — 감싸는 상자의 속성, 줄(`button.vo`), 폼, 글."""

    def __init__(self, text):
        super().__init__(convert_charrefs=True)
        self.wrap, self.rows, self.forms, self.labels, self.tags, self.text = {}, [], [], [], [], ""
        self._row = None
        self.feed(text)

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        self.tags.append((tag, a))
        cls = (a.get("class") or "").split()
        if tag == "div" and "vp-in" in cls:
            self.wrap = a
        if tag == "button" and "vo" in cls:
            self._row = {**a, "n": "", "d": "", "d_class": ""}
            self.rows.append(self._row)
        if tag == "span" and self._row is not None and {"n", "d"} & set(cls):
            self._in = cls[0]
            if cls[0] == "d":
                self._row["d_class"] = a["class"]
        if tag == "form":
            self.forms.append({**a, "fields": {}})
        if tag == "input" and self.forms and a.get("name"):
            self.forms[-1]["fields"][a["name"]] = a.get("value", "")
        if a.get("role") == "listbox":
            self.labels.append(a.get("aria-label"))

    _in = ""

    def handle_endtag(self, tag):
        if tag == "button":
            self._row = None
        if tag == "span":
            self._in = ""

    def handle_data(self, data):
        self.text += data
        if self._row is not None and self._in:
            self._row[self._in] += data

    def row(self, name):
        return next(r for r in self.rows if r["n"] == name)

    def current(self):
        return [r["n"] for r in self.rows if r.get("aria-selected") == "true"]

    def open_rows(self):
        return [r for r in self.rows if r.get("aria-selected") != "true" and r.get("aria-disabled") != "true" and "data-body" in r]

    def guard(self):
        return json.loads(self.wrap["data-vp-guard"])


def _panels(conn, iid, *, team=None, live=(), rows=(), asks=0):
    row = _row(conn, iid)
    repo, judged = issues.repo_facts(conn, row, list(rows))
    got = issue_vals.panels(conn, row, token="tok", team=team, projs=tracker.project_list(conn),
                            linked=tracker.projects_of_issue(conn, iid), repo=repo, judged=judged, live=list(live), asks=asks)
    return {k: Panel(v) for k, v in got.items()}


def _send(iid, panel, body, **extra):
    """판의 줄을 누른 것처럼 — `data-body` + 가드 + `fmt=json` 을 지금 주소에 넣는다."""
    form = parse_qs(urlencode({**json.loads(body), **panel.guard(), "fmt": "json", "back": "/issues", **extra}))
    url = panel.wrap["data-vp-url"]
    if url.endswith("/state"):
        code, out, _ = issues.handle_state(iid, form)
        return code, json.loads(out)
    if url.endswith("/repo"):
        return repo_pick.handle_post(iid, {**form, "key": form.get("key", [""])})
    code, out, _ = issues.handle_set(iid, form)
    return code, json.loads(out)


@pytest.fixture
def w(conn, tmp_path, monkeypatch):
    """저장소 셋 — `aa`, `bb`, `nt`(폴더 신뢰 없음)."""
    monkeypatch.setattr(config, "MERGE_REPO_DEFAULT", "aa")
    monkeypatch.setattr(repos, "launch_cwd", helpers._REAL_LAUNCH_CWD)
    monkeypatch.setenv("HOME", str(tmp_path))
    for key, name in (("aa", "Alpha"), ("bb", "관제소"), ("nt", "새것")):
        (tmp_path / key).mkdir()
        repos.add(conn, key, github=f"own/{key}", base="main")
        repos.bind(conn, key, "local", str(tmp_path / key))
        repos.store_probe(conn, "local", key, {"sha": "abc1234", "error": "", "trusted": True, "text":
                          f'schema = 1\n[repo]\nlabel = "{name}"\nbase = "main"\n[gate]\ncmd = ["bin/t"]\n'})
    (tmp_path / ".claude.json").write_text(json.dumps({"projects": {
        str(tmp_path / k): {"hasTrustDialogAccepted": True} for k in ("aa", "bb")}}), encoding="utf-8")
    return conn


def _full(conn):
    p1 = tracker.project_create(conn, "p-ga", "가 프로젝트")
    tracker.project_create(conn, "p-na", "나 프로젝트")
    iid = _issue(conn, "repo:aa,x")
    tracker.update(conn, iid, prio="high", owner="me", due="2026-11-01")
    tracker.set_issue_projects(conn, iid, [str(p1)])
    return iid


def test_판의_열쇠와_감싸는_상자(w):
    iid = _full(w)
    got = _panels(w, iid)
    assert list(got) == ["state", "size", "prio", "owner", "repo", "proj", "kind", "tags", "dates"]
    for key, p in got.items():
        assert p.wrap["data-vp-key"] == key
        url = p.wrap["data-vp-url"]
        assert url == f"/issues/{iid}/" + {"state": "state", "repo": "repo"}.get(key, "set")
    assert got["state"].guard() == {"was": "open"} and got["repo"].guard() == {"was": "aa"}
    assert json.loads(got["prio"].guard()["seen"]) == {"prio": "high"}
    assert json.loads(got["kind"].guard()["seen"]) == {"kind": "normal", "maint": "0"}
    assert json.loads(got["dates"].guard()["seen"]) == {"due": "2026-11-01", "promised": ""}
    assert set(json.loads(got["proj"].guard()["seen"])) == {"projects"}
    assert got["prio"].labels == ["우선순위"]


def test_팀_담당과_프로젝트와_저장소는_있을_때만(conn):
    iid = _issue(conn)
    got = issue_vals.panels(conn, _row(conn, iid), token="tok", team=None, projs=[], linked=[], repo=None, judged=[], live=[], asks=0)
    assert not {"assignee", "proj", "repo"} & set(got)


def test_지금_값_표시와_줄의_꼴(w):
    iid = _full(w)
    got = _panels(w, iid)
    assert got["state"].current() == ["열림"] and got["size"].current() == ["S 반나절"]
    assert got["prio"].current() == ["높음"] and got["owner"].current() == ["직접"]
    assert got["repo"].current() == ["Alpha"] and got["proj"].current() == ["가 프로젝트"] * 2
    assert got["kind"].current() == ["일반", "표기 없음"]
    cur = got["prio"].row("높음")
    assert cur["type"] == "button" and cur["role"] == "option" and cur["tabindex"] == "-1"
    assert got["prio"].row("낮음")["data-word"] == "낮음"
    assert got["prio"].row("높음")["d"] == "저절로 띄울 때 앞에 선다" and got["prio"].row("보통")["d"] == ""


def test_판의_줄을_그대로_넣으면_저장된다(w):
    iid = _full(w)
    for key in ("size", "prio", "owner", "kind", "state", "repo", "proj"):
        panel = _panels(w, iid)[key]
        row = next(r for r in panel.open_rows() if r["n"] != "완료로 닫기" and r["n"] != "절단으로 닫기")
        code, out = _send(iid, panel, row["data-body"])
        assert code == 200 and out["ok"], (key, row["n"], out)
        after = _panels(w, iid)[key]
        assert row["n"] in after.current(), (key, after.current())


def test_닫기_줄과_폼을_그대로_넣으면_저장된다(w):
    iid = _full(w)
    state = _panels(w, iid)["state"]
    body = state.row("절단으로 닫기")["data-body"]
    assert json.loads(body) == {"state": "done", "end": "절단", "undo_any": "1"}
    code, out = _send(iid, state, body)
    assert code == 200 and out["ok"], out
    assert _row(w, iid)["end_kind"] == "절단"
    for key, fields in (("tags", {"tags": "p,q"}), ("dates", {"due": "2026-11-09", "promised": "2026-11-10"})):
        panel = _panels(w, iid)[key]
        form = panel.forms[0]
        assert form["class"] == "vf" and set(form["fields"]) == set(fields)
        code, out = _send(iid, panel, form["data-body"], **fields)
        assert code == 200 and out["ok"], (key, out)
    row = _row(w, iid)
    assert (row["tags"], row["due"], row["promised"]) == ("p,q", "2026-11-09", "2026-11-10")


def test_닫힌_이슈의_상태_판은_다시_열기_묶음이다(w):
    iid = _issue(w)
    tracker.update(w, iid, state="done", end_kind="절단")
    p = _panels(w, iid)["state"]
    assert p.current() == ["닫힘 — 절단으로 닫음"] and "다시 열기" in p.text and "닫기 —" not in p.text
    assert [r["n"] for r in p.rows] == ["닫힘 — 절단으로 닫음", "열림", "진행", "보류"]
    code, out = _send(iid, p, p.row("열림")["data-body"])
    assert code == 200 and out["ok"] and _row(w, iid)["state"] == "open"


def test_도는_세션과_답_안_한_결정은_닫기_묶음에_두_사실(w):
    iid = _issue(w)
    p = _panels(w, iid, live=LIVE, asks=2)["state"]
    assert "세션이 돌고 있다. 닫아도 세션은 멈추지 않는다" in p.text
    assert "답 안 한 결정 2건은 결정 대기 화면에서 빠진다" in p.text
    quiet = _panels(w, iid)["state"]
    assert "돌고 있다" not in quiet.text and "답 안 한 결정" not in quiet.text
    assert [r["n"] for r in quiet.rows] == ["열림", "진행", "보류", "완료로 닫기", "절단으로 닫기", "인계로 닫기"]
    hand = quiet.row("인계로 닫기")
    assert "data-vp-hand" in hand and "data-body" not in hand


def test_보류는_보류_풀기(w):
    iid = _issue(w)
    tracker.update(w, iid, state="hold")
    p = _panels(w, iid)["state"]
    assert p.row("보류 풀기")["data-word"] == "열림"


def test_담당_판의_클로드_줄(w):
    iid = _issue(w)
    tracker.set_owner_hint(w, iid, "claude")
    row = _panels(w, iid)["owner"].row("클로드")
    assert row["d"] == GO and row["d_class"] == "d go"
    assert [a for t, a in _panels(w, iid)["owner"].tags if a.get("class") == "chip"]
    tracker.update(w, iid, state="hold")
    row = _panels(w, iid)["owner"].row("클로드")
    assert row["d_class"] == "d" and row["d"] == "보류를 풀 때까지 뜨지 않는다"


def test_크기를_안_정했으면_비울_수_없다고_적는다(w):
    iid = _issue(w)
    w.execute("UPDATE issue SET size=NULL WHERE id=?", (iid,))
    w.commit()
    assert "한 번 정하면 비울 수는 없다" in _panels(w, iid)["size"].text
    assert "한 번 정하면" not in _panels(w, _issue(w))["size"].text


def test_저장소_판(w):
    iid = _issue(w, "")
    p = _panels(w, iid)["repo"]
    assert [r["n"] for r in p.rows] == ["Alpha", "관제소", "새것", "저장소 없음", "안 정함"]
    assert p.current() == ["안 정함"] and p.guard() == {"was": ""}
    locked = p.row("새것")
    assert locked["aria-disabled"] == "true" and "data-body" not in locked and locked["d"]
    assert any(t == "a" and a["href"] == "/repos" for t, a in p.tags)
    code, out = _send(iid, p, p.row("관제소")["data-body"])
    assert code == 200 and out["ok"] and _row(w, iid)["tags"] == "repo:bb", out


def test_프로젝트_판은_하나_상자와_여럿_상자(w):
    ids = [tracker.project_create(w, f"p{n}-x", f"과제 {n}") for n in range(9)]
    iid, other = _issue(w), _issue(w)
    tracker.set_issue_projects(w, other, [str(ids[4])])
    p = _panels(w, iid)["proj"]
    one = [r for r in p.rows if "data-body" in r]
    assert [r["n"] for r in one][:2] == ["없음", "과제 4"]          # 최근에 이슈를 넣은 순
    assert any("data-vp-find" in a for _t, a in p.tags)
    boxes = {k: a for _t, a in p.tags for k in ("data-vp-one", "data-vp-many") if k in a}
    assert "hidden" not in boxes["data-vp-one"] and "hidden" in boxes["data-vp-many"]
    many = [r for r in p.rows if "data-id" in r]
    assert len(many) == 9 and many[0]["data-id"] == str(ids[4])
    save = next(a for _t, a in p.tags if "data-vp-save" in a)
    code, out = _send(iid, p, save["data-body"], project_ids=f"{ids[1]},{ids[2]}")
    assert code == 200 and out["ok"], out
    p = _panels(w, iid)["proj"]
    boxes = {k: a for _t, a in p.tags for k in ("data-vp-one", "data-vp-many") if k in a}
    assert "hidden" in boxes["data-vp-one"] and "hidden" not in boxes["data-vp-many"]
    assert json.loads(p.guard()["seen"]) == {"projects": f"{ids[1]},{ids[2]}"}


def test_프로젝트_이름과_태그를_이스케이프한다(w):
    pid = tracker.project_create(w, "pq-x", '<b>"x')
    iid = _issue(w, 'repo:aa,<i>"')
    tracker.set_issue_projects(w, iid, [str(pid)])
    row = _row(w, iid)
    got = issue_vals.panels(w, row, token="tok", team=None, projs=tracker.project_list(w),
                            linked=tracker.projects_of_issue(w, iid), repo=None, judged=[], live=[], asks=0)
    assert "<b>" not in got["proj"] and "<i>" not in got["tags"]
    assert Panel(got["proj"]).row('<b>"x')["data-word"] == '<b>"x'
    assert Panel(got["tags"]).forms[0]["fields"]["tags"] == row["tags"]


def test_팀_이슈는_판_맨_아래_한_줄(conn):
    iid = _team(conn, "bob")
    conn.execute("INSERT INTO team_person(login, disabled, updated) VALUES('carol', 1, ?)", (NOW,))
    conn.commit()
    team = issues._team_side(conn, _row(conn, iid))
    tracker.project_create(conn, "p-gwa", "과제")
    got = _panels(conn, iid, team=team)
    both = "팀 이슈다. 팀원 화면에도 바뀐다"
    for key in ("state", "size", "prio", "owner", "assignee", "tags"):
        assert got[key].text.endswith(both), key
    assert got["proj"].text.endswith("프로젝트는 내 관제소에만 남는다")
    assert got["dates"].text.endswith("마감은 팀원 화면에도 바뀌고, 약속일은 내 관제소에만 남는다")
    assert got["kind"].text.endswith("부류는 팀원 화면에도 바뀌고, 유지보수 표기는 내 관제소에만 남는다")
    who = got["assignee"]
    assert [r["n"] for r in who.rows] == ["없음", "alice", "bob"] and who.current() == ["bob"]
    assert who.row("alice")["d"] == "이 사람의 PC 에서만 뜬다"
    code, out = _send(iid, who, who.row("alice")["data-body"])
    assert code == 200 and out["ok"] and _row(conn, iid)["assignee"] == "alice", out


def test_꺼진_담당은_잠긴_지금_값이다(conn):
    iid = _team(conn, "carol")
    conn.execute("INSERT INTO team_person(login, disabled, updated) VALUES('carol', 1, ?)", (NOW,))
    conn.commit()
    who = _panels(conn, iid, team=issues._team_side(conn, _row(conn, iid)))["assignee"]
    row = who.row("carol(꺼짐)")
    assert row["aria-selected"] == "true" and row["aria-disabled"] == "true" and "data-body" not in row


# ── 꼬리 줄의 값 글 ───────────────────────────────────────────────────

def test_안_정한_값의_글(conn):
    iid = _issue(conn, "")
    conn.execute("UPDATE issue SET size=NULL WHERE id=?", (iid,))
    row = _row(conn, iid)
    assert [issue_vals.word(row, k) for k in ("size", "owner", "repo", "proj", "assignee", "tags")] == [
        "크기 미지정", "미정", "안 정함", "없음", "없음", "없음"]


def test_값_글(conn):
    iid = _issue(conn, "a,b")
    tracker.update(conn, iid, prio="low", maint=1, due="2026-11-01")
    row = _row(conn, iid)
    linked = [{"id": 1, "name": "가"}, {"id": 2, "name": "나"}, {"id": 3, "name": "다"}]
    assert issue_vals.word(row, "proj", linked=linked) == "가 외 2개"
    assert issue_vals.word(row, "size") == "S 반나절" and issue_vals.word(row, "prio") == "낮음"
    assert issue_vals.word(row, "kind") == "일반 · 유지보수" and issue_vals.word(row, "tags") == "#a #b"
    assert issue_vals.word(row, "dates") == "마감 2026-11-01 · 약속일 없음"
    tracker.update(conn, iid, state="done")
    assert issue_vals.word(_row(conn, iid), "state") == "닫힘"


def test_판을_그린_뒤_남이_바꾼_값은_가드가_막는다(w):
    iid = _full(w)
    got = _panels(w, iid)
    tracker.update(w, iid, prio="low", state="doing")
    tracker.update(w, iid, tags="repo:bb,x")
    for key, name in (("prio", "보통"), ("state", "보류"), ("repo", "Alpha")):
        code, out = _send(iid, got[key], got[key].row(name)["data-body"] if key != "repo" else '{"key": "none"}')
        assert code == 409 and not out["ok"], (key, out)
    assert (_row(w, iid)["prio"], _row(w, iid)["state"], _row(w, iid)["tags"]) == ("low", "doing", "repo:bb,x")
