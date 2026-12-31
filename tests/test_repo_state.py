"""저장소 판정(이슈 #20028 판 1) — `repo_state.collect`·`judge`·`judge_all` 과 그 재료(`repos.display_names`·
`repos.human_error`·`batch.push_owner_path`). 결정 번호와 8.n절은 `specs/2026-12-07-repos-screen-mockups/decisions.md`."""
import datetime as dt
import json
import os
import subprocess
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import batch  # noqa: E402
import config  # noqa: E402
import helpers  # noqa: E402
import issues  # noqa: E402
import merge_queue  # noqa: E402
import merge_rows  # noqa: E402
import merge_worker  # noqa: E402
import repo_state  # noqa: E402
import repos  # noqa: E402
import sessguard  # noqa: E402
import tracker  # noqa: E402

NOW = dt.datetime(2026, 12, 7, 11, 0, 0)
HALT_AT = "2026-12-07T10:34:00"
JOB = "fake-push"
BATCH = f'[push]\nhow = "batch"\njob = "{JOB}"\n'
DIRECT = '[push]\nhow = "direct"\nafter_merge = true\n'


def manifest(label="가나", *tail, base="develop"):
    return (f'schema = 1\n[repo]\nlabel = "{label}"\nbase = "{base}"\n[gate]\ncmd = ["bin/t", "--all"]\n'
            + "\n".join(tail))


class World:
    """임시 DB 에 저장소를 등록하고 판정한다. 폴더는 `tmp_path` 아래, 신뢰는 가짜 `.claude.json`."""

    def __init__(self, conn, tmp_path):
        self.conn, self.tmp = conn, tmp_path
        self.trusted, self.pid = {}, 10
        self.cj = tmp_path / "claude.json"

    def repo(self, key, text=None, *, github=None, folder=True, bind=True, trust=True):
        repos.add(self.conn, key, github=github if github is not None else f"own/{key}", base="develop")
        path = self.tmp / key
        if folder:
            path.mkdir()
        if bind:
            repos.bind(self.conn, key, "local", str(path))
            repos.store_probe(self.conn, "local", key,
                              {"sha": "abc1234", "text": manifest(f"이름-{key}") if text is None else text,
                               "error": "", "trusted": trust})
        self.trusted[str(path)] = {"hasTrustDialogAccepted": trust}
        self.cj.write_text(json.dumps({"projects": self.trusted}), encoding="utf-8")
        return path

    def req(self, key, state, issue=None, at="2026-12-07T10:00:00", branch=""):
        iid = issue or tracker.create(self.conn, "이슈", size="M")
        cur = self.conn.execute(
            "INSERT INTO merge_request(issue_id,repo,branch,base,green,state,detail,created,updated)"
            " VALUES(?,?,?,'develop','초록',?,'',?,?)", (iid, key, branch or f"i{iid}-{state}", state, at, at))
        self.conn.commit()
        return iid, cur.lastrowid

    def merged(self, key, n=1, at="2026-12-06T10:00:00"):
        for _ in range(n):
            self.req(key, "merged", at=at)

    def halt(self, key, *, reds=1, meta=True):
        iid, rid = self.req(key, "failed")
        tracker.setting_set(self.conn, merge_worker.halt_key(key), f"{HALT_AT} · 큐 {rid} #{iid} b 게이트 red — x")
        if meta:
            tracker.setting_set(self.conn, merge_worker.halt_meta_key(key),
                                json.dumps({"issue": iid, "row": rid, "branch": "b", "reds": reds}))
        return iid, rid

    def repair(self, iid, rid, status="busy"):
        """요청 `rid` 의 수리 세션 — `status` 가 None 이면 끝난 세션이다(등록부에 없다)."""
        bg, sid = self.session(status)
        tracker.add_session(self.conn, iid, f"merge-{rid}-b", "", bg, origin="repair")
        return bg

    def other(self, iid, status="busy", *, mine=True):
        """수리 세션이 아닌 그 이슈의 세션 — `mine` 이 거짓이면 사람이 터미널에서 띄워 붙인 것이다."""
        bg, sid = self.session(status)
        if mine:
            tracker.add_session(self.conn, iid, "t", "", bg)
        else:
            tracker.attach_session(self.conn, iid, bg, {"session_id": sid})

    def session(self, status):
        self.pid += 1
        sid = f"{self.pid:08d}-1111-4222-8333-444444444444"
        if status is not None:
            helpers.write_session(sessguard.root(), sid, pid=self.pid, status=status)
        return sid[:8], sid

    def held(self, iid, rid):
        tracker.add_log(self.conn, iid, f"[머지 수리 보류] b (큐 {rid} · {merge_worker._REPAIR_TITLE['gate_red']}) — 산 세션")

    def awaits(self, iid, rid):
        """`merge-request --wait` 가 남기는 것 — 이 이슈가 요청 `rid` 의 머지를 기다린다."""
        tracker.add_event(self.conn, issues.CONFLICT_WAIT_EV, issue_id=iid, detail=str(rid))
        tracker.add_issue_tag(self.conn, iid, batch.WAIT_MERGE_TAG)

    def uncertain(self, key, issue=None):
        iid, rid = self.req(key, "running", issue)
        self.conn.execute("INSERT INTO work(executor_id,kind,payload,state,priority,created,updated)"
                          " VALUES('local','merge_local',?,'uncertain',1,?,?)",
                          (json.dumps({"request": rid, "repo": key, "issue": iid}), HALT_AT, HALT_AT))
        self.conn.commit()
        return rid

    def facts(self, **kw):
        kw.setdefault("claude_json", str(self.cj))
        return repo_state.collect(self.conn, now=NOW, **kw)

    def judge(self, key, **kw):
        j = repo_state.judge(key, self.facts(**kw))
        if j["caps"]["merge"].get("cell") in ("고치는 중", "멈춤"):
            # 이 시험들의 정지마다 머지 큐의 그 줄도 같은 말을 한다(이슈 #20040)
            assert lane_wait(self, key) in (None, j["caps"]["merge"]["s"] == "wait"), (key, j["caps"]["merge"])
        return j

    def job(self, monkeypatch, *, path="", made=True, enabled=True, ats=("07:00", "12:00", "18:00"), known=True):
        if known:
            item = {"name": "가짜 push", "action": "session", "payload": "p"}
            if path:
                item["push_path"] = str(path)
            monkeypatch.setitem(batch.CATALOG, JOB, item)
        if made:
            jid = tracker.batch_job_create(self.conn, JOB, JOB, "가짜 push", enabled=enabled)
            for at in ats:
                tracker.batch_sched_add(self.conn, jid, "0,1,2,3,4", at)


@pytest.fixture
def w(tmp_path, monkeypatch):
    """세션 등록부는 빈 임시 폴더다 — 시험이 쓴 행만 산 세션이다."""
    os.makedirs(sessguard.root(), exist_ok=True)
    monkeypatch.setattr(sessguard, "proc_start", lambda pid: "100")
    conn = tracker.connect()
    yield World(conn, tmp_path)
    conn.close()


def kinds(j):
    return [f["kind"] for f in j["fixes"]]


# ── 상태 ─────────────────────────────────────────────────────────────────────

def test_정상이면_작업_가능(w):
    path = w.repo("aa", manifest("가나", DIRECT, '[deploy]\ncmd = ["bin/d"]\n'))
    w.merged("aa", 2)
    w.merged("aa", 1, at="2026-10-01T10:00:00")
    j = w.judge("aa")
    assert (j["state"], j["word"], j["more"], j["fixes"]) == ("ok", "작업 가능", 0, [])
    assert j["tail"] == "세션 · 머지 · push · 배포 · 코드"
    assert j["can_launch"] and j["enabled"] and j["trusted"] and not j["team"] and j["redirect"] == ""
    assert (j["key"], j["name"], j["github"], j["base"], j["path"]) == ("aa", "가나", "own/aa", "develop", str(path))
    assert j["probed_at"] and j["open_issues"] == 0
    assert j["caps"] == {
        "session": {"s": "ok", "cell": "됨", "text": f"{path} 에서 뜬다", "href": ""},
        "merge": {"s": "ok", "cell": "됨", "text": "최근 30일 2건", "href": "/merge#lane-aa"},
        "push": {"s": "ok", "cell": "바로", "text": "머지 뒤 바로", "href": ""},
        "deploy": {"s": "ok", "cell": "됨", "text": "머지 뒤 바로", "href": ""},
        "code": {"s": "ok", "cell": "됨", "text": "기본 브랜치 develop", "href": "/code/aa"},
    }


def test_계약_열쇠가_상태와_무관하게_같다(w):
    w.repo("aa")
    w.repo("bb", "x = = 1")
    w.repo("cc", bind=False)
    want = {"key", "name", "github", "base", "path", "team", "enabled", "trusted", "redirect", "state", "word", "more",
            "tail", "can_launch", "other", "caps", "fixes", "auto", "probed_at", "open_issues", "folder", "manifest_ok", "absent", "sha",
            "projects"}
    for j in repo_state.judge_all(w.conn, claude_json=str(w.cj)):
        assert set(j) == want
        assert list(j["caps"]) == ["session", "merge", "push", "deploy", "code"]
        for f in j["fixes"]:
            assert set(f) == {"kind", "title", "lines", "raw", "cmd", "code", "go", "pick", "todo"}


def test_홈_아래_경로는_물결로(w, monkeypatch):
    monkeypatch.setenv("HOME", str(w.tmp))
    w.repo("aa")
    assert w.judge("aa")["path"] == "~/aa"


def test_판정은_등록_순이고_collect_를_한_번만_부른다(w, monkeypatch):
    for k in ("zz", "aa", "mm"):
        w.repo(k)
    n = []
    real = repo_state.collect
    monkeypatch.setattr(repo_state, "collect", lambda *a, **kw: n.append(1) or real(*a, **kw))
    assert [j["key"] for j in repo_state.judge_all(w.conn, claude_json=str(w.cj))] == ["zz", "aa", "mm"]
    assert len(n) == 1


def test_등록이_없으면_빈_목록(w):
    assert repo_state.judge_all(w.conn) == []


def test_정지와_도는_수리는_기다리면_된다(w):
    w.repo("aa")
    iid, _ = w.halt("aa")
    w.req("aa", "running", iid)
    w.req("aa", "approved")
    j = w.judge("aa")
    assert (j["state"], j["word"], j["tail"]) == ("wait", "머지 고치는 중", "기다리면 된다 · 세션은 뜬다")
    assert j["caps"]["merge"] == {"s": "wait", "cell": "고치는 중", "text": "고친 요청을 지금 시험하고 있다",
                                  "href": "/merge#lane-aa"}
    f, = j["fixes"]
    assert (f["kind"], f["title"], f["go"]) == ("wait", "기다리면 된다", ("시험이 어디까지 갔나 보기", "/merge#lane-aa"))
    assert f["lines"] == [
        "시험이 실패해 10:34 에 머지를 멈췄고, 고친 요청을 지금 시험하고 있다. 통과하면 저절로 다시 돈다.",
        "새 일은 평소처럼 맡겨도 된다. 다른 머지 1건이 이 시험을 기다린다."]
    assert j["can_launch"]


def test_정지와_차례_기다리는_수리는_기다리면_된다(w):
    w.repo("aa")
    iid, _ = w.halt("aa")
    w.req("aa", "approved", iid)
    j = w.judge("aa")
    assert (j["state"], j["caps"]["merge"]["text"]) == ("wait", "고친 요청이 차례를 기다린다")
    assert j["fixes"][0]["lines"][1] == "새 일은 평소처럼 맡겨도 된다."


HEAD = "시험이 실패해 10:34 에 머지를 멈췄고, "


def lane_wait(w, key):
    """머지 큐의 그 줄이 저절로 풀린다고 보나(`merge_rows.halt_fixing`) — 고친 요청이 있거나 정지 기록이 없으면 None."""
    rows = tracker.merge_reqs(w.conn)
    f = {"now": NOW, "rows": rows, "halts": {key: merge_queue._halts(w.conn, [key])[key]},
         "halt_meta": {key: merge_worker._halt_meta(w.conn, key)}, "repairs": merge_queue.repair_map(w.conn, rows, NOW),
         "uncertain": merge_queue.uncertain_map(w.conn, rows)}
    x = merge_rows.halt_fixing(f, key)
    text = merge_rows._halt_lane(f, key, merge_rows.repair_row(f, key))[0]
    if x is None:
        return None
    assert merge_queue.self_heals(x) == ("기다리면 된다" in text), text
    assert not merge_queue.self_heals(x) or "정지 해제" not in text, text
    return merge_queue.self_heals(x)


def merge_fix(j):
    """정지의 (상태, 머지 줄의 글, 손볼 것 첫 줄)."""
    return j["state"], j["caps"]["merge"]["text"], j["fixes"][0]["lines"][0]


def test_방금_띄운_수리_세션이_상태_파일에_없어도_기다리면_된다(w, monkeypatch):
    """핵심 tick 이 5분마다 쓰는 상태 파일에는 방금 뜬 세션이 없다 — 등록부가 안다."""
    state = w.tmp / "agents-state.json"
    state.write_text("{}", encoding="utf-8")
    monkeypatch.setattr(config, "AGENTS_STATE_PATH", str(state))
    w.repo("aa")
    w.repair(*w.halt("aa"))
    w.req("aa", "approved")
    j = w.judge("aa")
    assert (j["word"], j["tail"]) == ("머지 고치는 중", "기다리면 된다 · 세션은 뜬다")
    assert merge_fix(j) == ("wait", "세션이 고치고 있다", HEAD + "세션이 고치고 있다. 고친 요청이 통과하면 저절로 다시 돈다.")
    f, = j["fixes"]
    assert (f["title"], f["go"]) == ("기다리면 된다", ("실패 기록 보기", "/merge#lane-aa"))
    assert f["lines"][1] == "새 일은 평소처럼 맡겨도 된다. 다른 머지 1건이 기다린다."


def test_끝난_세션은_상태_파일에_일하는_중으로_남았어도_기다림이_아니다(w, monkeypatch):
    w.repo("aa")
    bg = w.repair(*w.halt("aa"), None)
    state = w.tmp / "agents-state.json"
    state.write_text(json.dumps({bg: "working"}), encoding="utf-8")
    monkeypatch.setattr(config, "AGENTS_STATE_PATH", str(state))
    why = "고치던 세션이 다시 올리지 않고 끝났다"
    assert merge_fix(w.judge("aa")) == ("fix", why, f"{HEAD}{why}.")


def test_수리_세션이_끝난_뒤_이어받은_세션도_고치는_중이다(w):
    w.repo("aa")
    iid, rid = w.halt("aa")
    w.repair(iid, rid, None)
    w.other(iid)
    assert merge_fix(w.judge("aa"))[:2] == ("wait", "세션이 고치고 있다")


@pytest.mark.parametrize("branch", ["", "other-branch"])
def test_다시_올린_요청도_실패하면_그_요청의_수리를_본다(w, branch):
    """정지 기록(`halt_meta`)의 요청은 처음 실패한 것 그대로다 — 둘째 수리 세션은 둘째 요청에 붙는다."""
    w.repo("aa")
    iid, rid = w.halt("aa", reds=2)
    w.repair(iid, rid, None)
    _, again = w.req("aa", "failed", iid, branch=branch)
    assert merge_fix(w.judge("aa"))[:2] == ("fix", "고친 요청이 아직 없다")
    w.repair(iid, again)
    assert merge_fix(w.judge("aa"))[:2] == ("wait", "세션이 고치고 있다")


@pytest.mark.parametrize("status", ["idle", None])
def test_수리_세션이_다른_머지를_기다리면_기다리면_된다(w, status):
    w.repo("aa")
    w.repo("bb")
    iid, rid = w.halt("aa")
    w.repair(iid, rid, status)
    w.awaits(iid, w.req("bb", "approved")[1])
    assert merge_fix(w.judge("aa")) == (
        "wait", "고치는 세션이 다른 머지를 기다린다",
        HEAD + "고치는 세션이 다른 머지를 기다린다. 그 머지가 끝나면 관제소가 세션을 깨워 이어 고친다.")


def test_기다리는_머지가_같은_줄에_막혔으면_기다림이_아니다(w):
    """정지한 줄은 정지를 건 이슈의 요청만 민다 — 남의 요청을 기다리면 서로 막힌다(이슈 #1860)."""
    w.repo("aa")
    iid, rid = w.halt("aa")
    w.repair(iid, rid, "idle")
    w.awaits(iid, w.req("aa", "approved")[1])
    assert merge_fix(w.judge("aa"))[:2] == ("fix", "고치는 세션이 기다리는 머지도 멈춰 있다")


@pytest.mark.parametrize("status,mine", [("busy", True), ("busy", False), ("idle", True), (None, True)])
def test_앞_세션에_막힌_수리는_기다리면_된다(w, status, mine):
    """관제소 세션이 쉬고 있으면 다음 스윕이 멈추고 수리를 띄운다(`sessguard.clear_for_launch`)."""
    w.repo("aa")
    iid, rid = w.halt("aa")
    w.held(iid, rid)
    w.other(iid, status, mine=mine)
    assert merge_fix(w.judge("aa")) == (
        "wait", "고칠 세션이 앞 세션이 끝나기를 기다린다",
        HEAD + "고칠 세션이 앞 세션이 끝나기를 기다린다. 앞 세션이 끝나면 관제소가 고칠 세션을 띄운다.")


@pytest.mark.parametrize("status,mine", [("waiting", True), ("waiting", False), ("idle", False)])
def test_수리를_막은_앞_세션이_사람을_기다리면_손볼_것(w, status, mine):
    """답을 기다리는 세션과 사람이 터미널에 열어 둔 쉬는 세션은 저절로 안 끝난다 — 수리도 안 뜬다."""
    w.repo("aa")
    iid, rid = w.halt("aa")
    w.held(iid, rid)
    w.other(iid, status, mine=mine)
    j = w.judge("aa")
    assert merge_fix(j)[:2] == ("fix", "앞 세션이 사람을 기다려 고칠 세션이 못 뜬다")
    assert j["fixes"][0]["lines"][1] == "앞 세션에 답하거나 그 세션을 끝낸다. 실패한 까닭이 풀렸으면 머지 큐에서 정지를 푼다."


UNSWEPT = "고칠 세션이 저절로 뜨지 않는다"


def test_스윕이_더_집지_않는_보류는_손볼_것(w):
    """실패한 지 사흘이 넘었거나 다시 올렸다가 취소한 보류는 `sweep_held_repairs` 가 건너뛴다 — 기다려도 세션이 안 뜬다."""
    w.repo("aa")
    iid, rid = w.halt("aa")
    w.held(iid, rid)
    assert merge_fix(w.judge("aa"))[0] == "wait"
    _, again = w.req("aa", "cancelled", iid, branch=f"i{iid}-failed")
    j = w.judge("aa")
    assert merge_fix(j)[:2] == ("fix", UNSWEPT)
    assert j["fixes"][0]["lines"][1].startswith("이슈에서 세션을 띄워 고친다.")
    w.conn.execute("DELETE FROM merge_request WHERE id=?", (again,))
    w.conn.execute("UPDATE merge_request SET updated='2026-12-03T10:00:00' WHERE id=?", (rid,))
    w.conn.commit()
    assert merge_fix(w.judge("aa"))[:2] == ("fix", UNSWEPT)
    w.other(iid)                                     # 막은 세션이 일하는 동안은 그 세션이 고칠 수 있다
    assert merge_fix(w.judge("aa"))[0] == "wait"


@pytest.mark.parametrize("over", [False, True])
@pytest.mark.parametrize("status,kind", [("busy", "wait"), ("idle", "fix"), ("waiting", "fix"), (None, "fix")])
def test_이슈에서_띄운_세션이_일하면_고치는_중이다(w, over, status, kind):
    """수리 세션이 뜬 적 없거나 끝났어도 이 이슈의 다른 세션이 일하면 사람을 부르지 않는다. 쉬거나 끝나면 다시 부른다."""
    w.repo("aa")
    iid, rid = w.halt("aa")
    w.other(iid, status)
    if over:
        w.repair(iid, rid, None)
    assert merge_fix(w.judge("aa"))[:2] == (kind, "세션이 고치고 있다" if kind == "wait" else (
        "고치던 세션이 다시 올리지 않고 끝났다" if over else "고친 요청이 아직 없다"))


def test_남의_이슈_남의_저장소_앞_요청의_수리는_이_정지의_수리가_아니다(w):
    w.repo("aa")
    w.repo("bb")
    old = w.req("aa", "failed")
    iid, rid = w.halt("aa")
    w.repair(*w.req("aa", "failed"))                 # 같은 줄, 다른 이슈
    w.repair(*old)
    assert merge_fix(w.judge("aa"))[:2] == ("fix", "고친 요청이 아직 없다")
    w.repair(iid, w.req("bb", "failed", iid)[1], "idle")   # 같은 이슈, 다른 저장소
    assert merge_fix(w.judge("aa"))[:2] == ("fix", "고친 요청이 아직 없다")


def test_막히지_않은_수리를_먼저_고른다(w):
    """새 요청의 보류는 안 풀려도 앞 요청의 수리가 다른 머지를 기다리면 기다림이다."""
    w.repo("aa")
    w.repo("bb")
    iid, rid = w.halt("aa")
    w.repair(iid, rid, None)
    _, again = w.req("aa", "failed", iid, branch="other-branch", at="2026-12-03T10:00:00")
    w.held(iid, again)
    w.awaits(iid, w.req("bb", "approved")[1])
    assert merge_fix(w.judge("aa"))[:2] == ("wait", "고치는 세션이 다른 머지를 기다린다")


@pytest.mark.parametrize("state,halt,kind", [("approved", False, "wait"), ("waiting", False, "fix"),
                                             ("approved", True, "fix"), ("running", True, "wait")])
def test_기다리는_머지가_제_줄에서_막혔나(w, state, halt, kind):
    w.repo("aa")
    w.repo("bb")
    iid, rid = w.halt("aa")
    w.repair(iid, rid, "idle")
    if halt:
        w.halt("bb")
    w.awaits(iid, w.req("bb", state)[1])
    assert merge_fix(w.judge("aa"))[0] == kind


@pytest.mark.parametrize("status,why", [("idle", "고치던 세션이 멈춰 있다"), ("waiting", "고치던 세션이 답을 기다린다")])
def test_멈춘_수리_세션은_기다림이_아니다(w, status, why):
    w.repo("aa")
    w.repair(*w.halt("aa"), status)
    j = w.judge("aa")
    assert (j["word"], merge_fix(j)) == ("머지 멈춤", ("fix", why, f"{HEAD}{why}."))
    assert j["fixes"][0]["lines"][1] == "그 세션 대화에서 답하면 이어 고친다. 실패한 까닭이 풀렸으면 머지 큐에서 정지를 푼다."


@pytest.mark.parametrize("held", [False, True])
def test_등록부를_못_읽으면_모른다고_말한다(w, held):
    w.repo("aa")
    iid, rid = w.halt("aa")
    w.repair(iid, rid)
    if held:
        w.held(iid, rid)
    os.rename(sessguard.root(), w.tmp / "moved")
    # 폴더가 없으면 이제 「산 세션 없음」이다(이슈 #20089 작업 4) — 못 읽는 자리는 폴더 아닌 파일로 세운다
    with open(sessguard.root(), "w"):
        pass
    j = w.judge("aa")
    why = "세션이 고치고 있는지 알 수 없다"
    assert (j["word"], merge_fix(j)) == ("머지 멈춤", ("fix", why, f"{HEAD}{why}."))
    assert "고친 요청이 아직 없다" not in repr(j)


def test_수리_재료를_통째로_못_읽어도_모른다고_말한다(w, monkeypatch):
    def boom(*a, **kw):
        raise RuntimeError("database is locked")
    w.repo("aa")
    w.halt("aa")
    monkeypatch.setattr(merge_queue, "repair_inputs", boom)
    assert merge_fix(w.judge("aa"))[:2] == ("fix", "세션이 고치고 있는지 알 수 없다")


def test_실패한_브랜치가_이미_들어갔으면_사람이_푼다(w):
    w.repo("aa")
    iid, rid = w.halt("aa")
    w.repair(iid, rid)
    w.req("aa", "merged", iid, branch=f"i{iid}-failed")
    assert merge_fix(w.judge("aa"))[:2] == ("fix", "실패한 브랜치는 이미 머지됐다")


@pytest.mark.parametrize("state,own", [("waiting", True), ("approved", False)])
def test_다시_올렸어도_저절로_안_돌면_손볼_것(w, state, own):
    """같은 브랜치를 다시 올렸지만 승인 대기거나 남의 이슈 요청이다 — 정지한 줄은 그 요청을 스스로 밀지 않는다."""
    w.repo("aa")
    iid, rid = w.halt("aa")
    w.req("aa", state, iid if own else None, branch=f"i{iid}-failed")
    assert merge_fix(w.judge("aa"))[:2] == ("fix", "다시 올린 요청이 저절로 돌지 않는다")


def test_도는_고친_요청은_멈춘_세션보다_먼저다(w):
    w.repo("aa")
    iid, rid = w.halt("aa")
    w.repair(iid, rid, "waiting")
    w.req("aa", "running", iid, branch=f"i{iid}-failed")
    assert merge_fix(w.judge("aa"))[:2] == ("wait", "고친 요청을 지금 시험하고 있다")


def test_확인_불가가_있으면_세션이_고치고_있어도_기다림이_아니다(w):
    w.repo("aa")
    w.repair(*w.halt("aa"))
    w.uncertain("aa")
    j = w.judge("aa")
    assert (j["state"], kinds(j), j["caps"]["merge"]["s"]) == ("fix", ["fix", "fix"], "bad")
    assert j["fixes"][0]["lines"][0] == HEAD + "고친 요청이 와도 확인하기 전에는 돌지 않는다."


def test_저장소_화면과_머지_큐가_같은_행을_같게_본다(w):
    """같은 DB 와 등록부에서 머지 큐의 수리 판정(`repair_map`)과 이 화면의 기다림·손볼 것이 짝이 맞는다."""
    want = {"repairing": "wait", "repair_wait": "wait", "repair_held": "wait",
            "repair_idle": "fix", "repair_over": "fix", "failed": "fix"}
    w.repo("bb")
    target, rids = w.req("bb", "approved")[1], {}
    for key in want:
        repo = key.replace("_", "-")
        w.repo(repo)
        iid, rids[repo] = w.halt(repo)
        if key == "repair_held":
            w.held(iid, rids[repo])
        elif key != "failed":
            w.repair(iid, rids[repo], {"repairing": "busy", "repair_idle": "idle"}.get(key))
        if key == "repair_wait":
            w.awaits(iid, target)
    got = merge_queue.repair_map(w.conn, tracker.merge_reqs(w.conn), NOW)
    assert [got[rid]["key"] for rid in rids.values()] == list(want)
    facts = w.facts()
    assert [repo_state.judge(repo, facts)["state"] for repo in rids] == list(want.values())


def test_정지인데_수리도_산_세션도_없으면_손볼_것(w):
    w.repo("aa")
    w.halt("aa")
    j = w.judge("aa")
    assert (j["state"], j["word"], j["tail"]) == ("fix", "머지 멈춤", "사람이 봐야 한다 · 세션은 뜬다")
    assert (j["caps"]["merge"]["s"], j["caps"]["merge"]["cell"]) == ("bad", "멈춤")
    f, = j["fixes"]
    assert (f["kind"], f["title"], f["go"]) == (
        "fix", "사람이 봐야 다시 돈다", ("실패 기록 보고 정지 풀기", "/merge#lane-aa"))
    assert f["lines"][0] == "시험이 실패해 10:34 에 머지를 멈췄고, 고친 요청이 아직 없다."


def test_남의_이슈_요청은_고친_요청이_아니다(w):
    w.repo("aa")
    w.halt("aa")
    w.req("aa", "running")
    assert w.judge("aa")["state"] == "fix"


def test_연속_실패_세_번이면_손볼_것(w):
    """상한은 수리 발사만 막는다 — 사람이 띄운 세션이 일하면 다시 기다림이다(이슈 #20040)."""
    w.repo("aa")
    iid, _ = w.halt("aa")
    for n in range(1, merge_worker.REPAIR_RED_LIMIT):       # 정지 기록이 아니라 그 요청 탓으로 진 요청을 센다(#20837)
        w.req("aa", "failed", issue=iid, branch=f"b{n}")
    w.conn.execute("UPDATE merge_request SET detail=?", (merge_worker.MINE_HEAD + "a",))
    w.conn.commit()
    j = w.judge("aa")
    assert j["state"] == "fix"
    assert j["fixes"][0]["lines"][0] == "시험이 실패해 10:34 에 머지를 멈췄고, 여러 번 실패해 더 고치지 않는다."
    w.other(iid)
    assert merge_fix(w.judge("aa"))[:2] == ("wait", "세션이 고치고 있다")


def test_정지_기록_없음(w):
    w.repo("aa")
    w.halt("aa", meta=False)
    j = w.judge("aa")
    assert (j["state"], j["word"], j["caps"]["merge"]["text"]) == ("fix", "머지 멈춤", "멈춘 까닭의 기록이 없다")


def test_어제_멈췄으면_날짜까지_적는다(w):
    w.repo("aa")
    _, rid = w.halt("aa")
    tracker.setting_set(w.conn, merge_worker.halt_key("aa"), f"2026-12-06T18:02:11 · 큐 {rid} 게이트 red")
    assert "12-06 18:02 에 머지를 멈췄고" in w.judge("aa")["fixes"][0]["lines"][0]


def test_확인_불가(w):
    w.repo("aa")
    w.uncertain("aa")
    j = w.judge("aa")
    assert (j["state"], j["word"], j["tail"]) == ("fix", "머지 확인 필요", "사람이 봐야 한다 · 세션은 뜬다")
    assert (j["caps"]["merge"]["cell"], j["caps"]["merge"]["text"]) == ("확인", "끝났는지 모른다")
    assert (j["fixes"][0]["title"], j["fixes"][0]["go"]) == (
        "머지가 끝났는지 모른다", ("확인하고 풀기", "/merge#lane-aa"))


@pytest.mark.parametrize("own", [True, False])
def test_정지와_확인_불가가_겹치면_기다리라고_하지_않는다(w, own):
    """정지를 풀 요청이 확인 불가거나(own) 남의 확인 불가가 줄을 막으면 저절로 안 풀린다 — 정지, 확인 불가 순으로 손볼 것 둘이다."""
    w.repo("aa")
    iid, _ = w.halt("aa")
    if own:
        w.uncertain("aa", iid)
    else:
        w.uncertain("aa")
        w.req("aa", "approved", iid)
    j = w.judge("aa")
    assert (j["state"], j["word"], j["more"], kinds(j)) == ("fix", "머지 멈춤", 1, ["fix", "fix"])
    assert j["fixes"][1]["title"] == "머지가 끝났는지 모른다"


def test_기본_저장소의_정지도_읽는다(w):
    """기본 저장소는 접미 없는 정지 키를 쓴다(`merge_worker.halt_key`)."""
    w.repo(config.MERGE_REPO_DEFAULT)
    w.halt(config.MERGE_REPO_DEFAULT)
    assert w.judge(config.MERGE_REPO_DEFAULT)["word"] == "머지 멈춤"


def test_선언_깨짐은_세션이_뜬다(w):
    w.repo("aa", manifest("가나", "foo = 1", DIRECT))
    j = w.judge("aa")
    assert (j["state"], j["word"], j["tail"]) == ("fix", "머지 막힘", "선언 파일 깨짐 · 세션은 뜬다")
    assert j["can_launch"] and j["caps"]["session"]["s"] == "ok"
    assert {k: j["caps"][k]["s"] for k in ("merge", "push", "code")} == dict.fromkeys(("merge", "push", "code"), "bad")
    assert j["caps"]["deploy"]["s"] == "none"                  # 선언에 없는 일은 깨져도 「없음」이다
    f, = j["fixes"]
    assert (f["kind"], f["title"], f["raw"]) == ("fix", "머지 · push · 코드 보기가 막혔다", "schema 밖 키: gate.foo")
    assert f["lines"][0].startswith("선언 파일에 모르는 항목 「gate.foo」이 있다.")
    assert j["auto"] == [] and j["name"] == "가나"


def test_선언이_없으면_게이트_없이_되고_쓰는_법을_보인다(w):
    """결정 20089.2 — 없음은 깨짐이 아니다. 세션·머지·코드는 되고, 「게이트 없음 · 선언 쓰는 법」이 손볼 것으로 서되 막지 않는다."""
    w.repo("aa")
    repos.store_probe(w.conn, "local", "aa", {"sha": "", "text": "", "trusted": True,
                                              "error": "선언 파일이 없다: origin/develop:.watchdog/repo.toml"})
    j = w.judge("aa")
    assert (j["state"], j["word"], j["tail"], j["can_launch"], j["absent"]) == ("fix", "게이트 없음", "선언 쓰는 법", True, True)
    assert (j["caps"]["session"]["s"], j["caps"]["code"]["s"], j["caps"]["merge"]["cell"]) == ("ok", "ok", "처음")
    assert j["caps"]["push"]["s"] == j["caps"]["deploy"]["s"] == "none"
    f, = j["fixes"]
    assert (f["kind"], f["title"]) == ("fix", "머지 전에 도는 시험이 없다")
    assert f["code"] == repos.min_manifest("develop") and f["todo"]["id"] == "manifest"
    assert [a["what"] for a in j["auto"]] == ["고치는 Claude 세션"]  # 게이트 줄이 없다
    w.repo("bb", manifest("가나", "foo = 1"))                    # 있는데 틀리면 지금처럼 깨짐
    assert w.judge("bb")["word"] == "머지 막힘" and w.judge("bb")["absent"] is False


def test_배치_push_는_선언이_깨져도_막혔다고_하지_않는다(w, monkeypatch):
    path = w.repo("aa", manifest("가나", "foo = 1", BATCH))
    w.job(monkeypatch, path=path)
    j = w.judge("aa")
    assert j["caps"]["push"] == {"s": "ok", "cell": "배치", "text": "평일 07 · 12 · 18시에 배치로 그대로 돈다", "href": ""}
    assert (j["word"], j["fixes"][0]["title"], len(j["fixes"])) == ("머지 막힘", "머지 · 코드 보기가 막혔다", 1)


def test_선언을_풀_수_없어도_배치_push_의_임자면_돈다고_한다(w, monkeypatch):
    """문법이 틀리면 선언에서 push 방식을 못 읽는다 — 그래도 이 폴더를 미는 잡은 선언을 안 보고 돈다."""
    path = w.repo("aa", "schema = = 1")
    w.job(monkeypatch, path=path)
    assert w.judge("aa")["caps"]["push"]["cell"] == "배치"
    w.repo("bb", "schema = = 1")
    j = w.judge("bb")
    assert {j["caps"][k]["cell"] for k in ("merge", "push", "deploy", "code")} == {"막힘"}


def test_묶고_점검한_적_없으면_깨졌다고_하지_않는다(w):
    repos.add(w.conn, "aa", github="own/aa", base="develop")
    (w.tmp / "aa").mkdir()
    repos.bind(w.conn, "aa", "local", str(w.tmp / "aa"))
    w.cj.write_text(json.dumps({"projects": {str(w.tmp / "aa"): {"hasTrustDialogAccepted": True}}}))
    j = w.judge("aa")
    assert (j["state"], j["probed_at"], j["tail"]) == ("fix", "", "아직 점검하지 않았다 · 세션은 뜬다")


def test_사이트_설정_덮기_오류는_선언_정상이어도_손볼_것(w, monkeypatch):
    w.repo("aa")
    monkeypatch.setattr(config, "_repo_overrides", lambda key: {"gate": {"cmd": ["x"]}})
    assert w.conn.execute("SELECT manifest_ok FROM executor_repo").fetchone()[0] == 1
    j = w.judge("aa")
    assert (j["state"], j["word"], j["tail"]) == ("fix", "머지 막힘", "사이트 설정 오류 · 세션은 뜬다")
    f, = j["fixes"]
    assert "사이트 설정(site.toml)" in f["lines"][0] and "선언 파일" not in "".join(f["lines"])
    assert f["raw"] == "덮기 칸 밖: gate.cmd"
    assert j["caps"]["code"]["s"] == "bad" and j["can_launch"]


def test_폴더_없음_묶음_없음_신뢰_없음은_못_띄움(w):
    gone = w.repo("gone", folder=False)
    w.repo("loose", bind=False)
    dark = w.repo("dark", trust=False)
    got = {k: w.judge(k) for k in ("gone", "loose", "dark")}
    assert {(j["state"], j["word"], j["can_launch"]) for j in got.values()} == {("nolaunch", "세션 못 띄움", False)}
    assert [got[k]["tail"] for k in got] == ["폴더 없음", "묶은 폴더 없음", "폴더 신뢰 없음"]
    assert [got[k]["fixes"][0]["title"] for k in got] == ["폴더가 없다", "이 PC 에 묶은 폴더가 없다", "세션을 못 띄운다"]
    assert [got[k]["fixes"][0]["pick"] for k in got] == [True, True, False]                     # 폴더를 골라 푸는 것
    assert {f["kind"] for j in got.values() for f in j["fixes"]} == {"bad"}
    assert got["dark"]["fixes"][0]["cmd"] == f"cd {dark} && claude"
    assert got["gone"]["fixes"][0]["lines"][0].startswith(f"{gone} 가 지금 이 PC 에 없다.")
    assert got["loose"]["caps"]["code"] == {"s": "bad", "cell": "안 됨", "text": "폴더를 묶어야 안다", "href": ""}
    assert (got["loose"]["path"], got["loose"]["trusted"]) == ("", False)
    # 신뢰가 없어도 머지와 코드 보기는 된다(9절)
    assert got["dark"]["caps"]["code"]["s"] == "ok" and not got["dark"]["trusted"]


def test_신뢰는_기록이_아니라_지금_파일로_잰다(w):
    path = w.repo("aa", trust=False)
    w.cj.write_text(json.dumps({"projects": {str(path): {"hasTrustDialogAccepted": True}}}))
    assert w.judge("aa")["state"] == "ok"


def test_꺼짐(w, monkeypatch):
    path = w.repo("aa", manifest("가나", BATCH, '[deploy]\ncmd = ["bin/d"]\n'))
    w.repo("bb", manifest("다라", DIRECT))
    w.job(monkeypatch, path=path)
    w.halt("aa")
    for k in ("aa", "bb"):
        repos.set_enabled(w.conn, k, False)
    a, b = w.judge("aa"), w.judge("bb")
    assert (a["state"], a["word"], a["tail"], a["fixes"], a["auto"]) == (
        "off", "꺼짐", "새 세션과 머지를 받지 않는다", [], [])
    assert not a["can_launch"] and not a["enabled"] and a["name"] == "가나"
    assert a["caps"]["merge"] == {"s": "none", "cell": "꺼짐", "text": "꺼져 있다", "href": ""}
    assert a["caps"]["push"]["text"].endswith("그대로 돈다")          # 배치 잡은 저장소를 꺼도 돈다(8.4절)
    assert b["caps"]["push"]["cell"] == "꺼짐" and b["caps"]["deploy"]["cell"] == "없음"
    # 사이트 기본 저장소를 꺼도 배치 push 는 그대로 돈다 — 안 고른 이슈가 따라 서던 「전체 기본」이 없다(이슈 #20179 판 2)
    monkeypatch.setattr(config, "MERGE_REPO_DEFAULT", "aa")
    monkeypatch.setattr(repos, "repo_key_for", lambda conn, issue_id=None: "aa")
    assert w.judge("aa")["caps"]["push"]["text"].endswith("그대로 돈다")


def test_여러_까닭이면_무거운_것과_외_n(w, monkeypatch):
    w.repo("aa", manifest("가나", BATCH), trust=False)
    w.job(monkeypatch, enabled=False)
    w.halt("aa")
    j = w.judge("aa")
    assert (j["state"], j["word"], j["more"]) == ("nolaunch", "세션 못 띄움", 2)
    assert [f["title"] for f in j["fixes"]] == ["세션을 못 띄운다", "사람이 봐야 다시 돈다", "push 가 저절로 돌지 않는다"]


def test_기다릴_것보다_손볼_것이_먼저다(w, monkeypatch):
    w.repo("aa", manifest("가나", BATCH))
    w.job(monkeypatch, enabled=False)
    iid, _ = w.halt("aa")
    w.req("aa", "running", iid)
    j = w.judge("aa")
    assert (j["state"], j["word"], j["more"], kinds(j)) == ("fix", "push 안 됨", 0, ["fix", "wait"])
    assert j["tail"] == "세션은 뜬다"                             # 머지도 서 있으니 「머지까지만 된다」가 아니다


def test_배포_없음은_고장이_아니다(w):
    w.repo("aa")
    j = w.judge("aa")
    assert j["state"] == "ok" and j["tail"] == "세션 · 머지 · 코드"
    assert j["caps"]["deploy"] == {"s": "none", "cell": "없음", "text": "이 저장소는 쓰지 않는다", "href": ""}


# ── push ────────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("push, job, want", [
    ("", None, ("none", "없음", "이 저장소는 쓰지 않는다", "ok")),
    ('[push]\nhow = "none"\n', None, ("none", "없음", "이 저장소는 쓰지 않는다", "ok")),
    (DIRECT, None, ("ok", "바로", "머지 뒤 바로", "ok")),
    ('[push]\nhow = "direct"\n', None, ("ok", "손으로", "머지 큐에서 손으로 민다", "ok")),
    (BATCH, {}, ("ok", "배치", "평일 07 · 12 · 18시에 배치로", "ok")),
    (BATCH, {"ats": ("07:30", "12:00")}, ("ok", "배치", "평일 07:30 · 12:00 에 배치로", "ok")),
    (BATCH, {"enabled": False}, ("bad", "안 돎", "배치 작업이 꺼져 있다", "fix")),
    (BATCH, {"ats": ()}, ("bad", "안 돎", "배치 작업이 꺼져 있다", "fix")),
    (BATCH, {"made": False}, ("bad", "안 돎", "배치 작업이 없다", "fix")),
    (BATCH, {"made": False, "known": False}, ("bad", "안 돎", "배치 작업이 없다", "fix")),
    (BATCH, {"path": "/nonexistent/other"}, ("bad", "안 됨", "이 저장소를 밀지 않는다", "fix")),
])
def test_push_표(w, monkeypatch, push, job, want):
    w.repo("aa", manifest("가나", push))
    if job is not None:
        w.job(monkeypatch, **job)
    j = w.judge("aa")
    p = j["caps"]["push"]
    assert (p["s"], p["cell"], p["text"], j["state"]) == want
    if want[3] == "fix":
        assert (j["word"], j["tail"]) == ("push 안 됨", "머지까지만 된다")
        # 꺼짐·켜진 시각 없음은 머지 큐 카드에서 켜고, 잡 행이 없으면 새 잡 폼이 있는 배치 화면이다(#20168 C11)
        go = (("배치 화면 열기", "/batch") if want[2] == "배치 작업이 없다"
              else ("머지 큐 설정 열기", "/settings#merge-aa"))
        assert (j["fixes"][0]["go"] == go) == (want[1] == "안 돎")


def test_배치_시각은_배치_화면의_글과_같은_값이다(w, monkeypatch):
    w.repo("aa", manifest("가나", BATCH))
    w.job(monkeypatch)
    assert batch.job_states(w.conn)["catalog"][JOB]["when"] == batch.catalog_sched_text(JOB)


def test_배치_잡의_임자가_다른_폴더(w, monkeypatch):
    """포크를 원본보다 먼저 등록해도 임자는 잡이 미는 폴더로 정해진다 — 심링크로 적었어도 같다."""
    w.repo("fork", manifest("제품", BATCH), github="me/product-x")
    orig = w.repo("orig", manifest("제품", BATCH), github="org/product")
    link = w.tmp / "link"
    link.symlink_to(orig)
    w.job(monkeypatch, path=link)
    assert batch.push_owner_path(JOB) == str(link) and batch.push_owner_path("no-such") == ""
    o, f = w.judge("orig"), w.judge("fork")
    assert (o["state"], o["caps"]["push"]["cell"]) == ("ok", "배치")
    assert (f["state"], f["word"], f["caps"]["push"]["text"]) == ("fix", "push 안 됨", "이 저장소를 밀지 않는다")
    fix, = f["fixes"]
    assert fix["title"] == "머지한 코드가 GitHub 에 올라가지 않는다" and fix["go"] is None
    assert fix["lines"] == ["선언에 적힌 push 작업은 product 원본을 미는 작업이다. 이 저장소의 커밋은 PC 에만 쌓인다. "
                            "원본이 두 번 밀리지는 않는다.", "선언의 push 를 「머지 뒤 바로」로 바꾼다."]
    assert "이 저장소가 아니라 product 를 민다" in f["auto"][-1]["when"]


def test_배치_잡의_폴더를_가진_저장소가_없으면_선언을_바꾸라고_하지_않는다(w, monkeypatch):
    """잡의 폴더 설정이 어긋난 것이다 — 선언을 「머지 뒤 바로」로 바꾸면 배치 게이트를 건너뛴다."""
    monkeypatch.setenv("HOME", str(w.tmp))
    w.repo("aa", manifest("가나", BATCH))
    w.job(monkeypatch, path=w.tmp / "old-place")
    fix, = w.judge("aa")["fixes"]
    assert fix["lines"] == [
        "선언에 적힌 push 작업은 다른 폴더(~/old-place)를 미는 작업이다. 이 저장소의 커밋은 PC 에만 쌓인다.",
        f"PC 에서 배치 작업 {JOB} 의 폴더 설정을 이 저장소의 폴더(~/aa)에 맞춘다. 선언은 그대로 둔다."]


def test_잡에_미는_폴더가_없으면_임자를_따지지_않는다(w, monkeypatch):
    w.repo("one", manifest("가", BATCH))
    w.repo("two", manifest("나", BATCH))
    w.job(monkeypatch)
    assert {w.judge(k)["caps"]["push"]["cell"] for k in ("one", "two")} == {"배치"}


# ── 머지 ────────────────────────────────────────────────────────────────────

def test_머지를_딴_곳에서_받음(w):
    w.repo("aa")
    repos.set_merge_redirect(w.conn, "aa", "https://example.com/q")
    j = w.judge("aa")
    assert (j["state"], j["word"], j["tail"]) == ("ok", "작업 가능", "세션 · 코드 · 머지는 딴 곳에서 받는다")
    assert j["redirect"] == "https://example.com/q"
    assert j["caps"]["merge"] == {"s": "none", "cell": "딴 곳", "text": "여기서 안 받는다 — https://example.com/q",
                                  "href": ""}


def test_머지한_적_없음(w):
    w.repo("aa")
    j = w.judge("aa")
    assert (j["state"], j["word"]) == ("ok", "작업 가능")
    assert j["caps"]["merge"] == {"s": "wait", "cell": "처음", "text": "아직 해 본 적 없다", "href": "/merge#lane-aa"}


def test_자동_처리가_꺼졌으면_사람이_승인한다고_말한다(w):
    w.repo("aa")
    w.merged("aa")
    tracker.setting_set(w.conn, merge_worker.auto_key(), "0")
    j = w.judge("aa")
    assert (j["state"], j["caps"]["merge"]["s"], j["caps"]["merge"]["text"]) == ("ok", "ok", "사람이 승인하면 머지한다")


# ── 사람 없이 도는 일 ─────────────────────────────────────────────────────────

def test_사람_없이_도는_일_목록(w, monkeypatch):
    path = w.repo("aa", manifest(
        "가나", "[gate.remote]", 'client = "bin/pc-run"', 'args = ["t", "--wait"]',
        "[gate.skip_check]", 'cmd = ["bin/short"]', 'marks = ["ok"]',
        "[submit]", 'gate = ["bin/submit"]', 'marks = ["ok"]', BATCH,
        "[deploy]", 'cmd = ["bin/d", "-x"]',
        "[[jobs]]", 'key = "warm"', 'name = "미리 돌리기 — 긴 설명"', 'action = "command"', 'run = ["bin/w", "1"]',
        'when = [{dow = "mon-fri", at = "06:00"}, {dow = "mon-fri", at = "11:00"}]',
        "[[on.merge]]", 'key = "note"', 'name = "요약"', 'action = "session"', 'prompt = "첫 줄\\n둘째 줄"',
        "[[on.push]]", 'key = "ci"', 'action = "plugin"', 'run = "proj.ci-check"', "after = 900"))
    w.job(monkeypatch, path=path)
    tracker.batch_job_create(w.conn, "repo.aa.warm", "", "미리 돌리기", enabled=True, repo_key="aa")
    tracker.batch_job_create(w.conn, "repo.aa.note", "", "요약", enabled=False, repo_key="aa", trigger="merge")
    assert w.judge("aa")["auto"] == [
        {"when": repo_state.GATE_WHEN + " · 원격 장비가 먼저, 안 되면 이 PC", "what": "머지 게이트",
         "cmd": "bin/pc-run t --wait\nbin/t --all"},
        {"when": "시험을 건너뛴 머지에서", "what": "짧은 점검", "cmd": "bin/short"},
        {"when": "시험이 실패하거나 충돌하면 · 그 브랜치 폴더에서 권한 확인 없이 뜬다", "what": "고치는 Claude 세션",
         "cmd": ""},
        {"when": "머지 뒤", "what": "배포", "cmd": "bin/d -x"},
        {"when": "평일 07:00 · 12:00 · 18:00", "what": "push", "cmd": f"배치 세션 {JOB}"},
        {"when": "평일 06:00 · 11:00 · 켜짐", "what": "미리 돌리기", "cmd": "bin/w 1"},
        {"when": "머지 뒤 · 꺼짐", "what": "요약", "cmd": "세션을 띄운다: 첫 줄"},
        {"when": "push 뒤 · 꺼짐", "what": "ci", "cmd": "관제소 플러그인 작업 proj.ci-check"},
    ]


def test_짧은_점검으로_머지하는_저장소는_건너뛴다고_말하지_않는다(w):
    """`[gate.quick]`(이슈 #20121)은 브랜치가 기준 브랜치를 담아도 짧은 점검이 돈다. 사람 없이 도는 명령 넷이 다 목록에 든다."""
    w.repo("aa", manifest(
        "가나", 'all = ["bin/t", "--no-stop"]', 'rerun = ["bin/t", "--rerun"]', "[gate.quick]", 'cmd = ["bin/t", "--short"]',
        'marks = ["ok"]', "timeout = 60", 'full_paths = ["core.py", "deploy/**"]', 'full_grep = "CREATE +TABLE"'))
    auto = w.judge("aa")["auto"]
    assert auto[:4] == [
        {"when": "머지마다", "what": "짧은 점검", "cmd": "bin/t --short"},
        {"when": "먼저 전체 시험을 받는 것 · core.py, deploy/** 를 바꾼 요청과 DB 스키마를 고친 요청", "what": "전체 시험",
         "cmd": "bin/t --all"},
        {"when": "시험이 지면 기준 브랜치에서", "what": "진 시험만 다시 돌기", "cmd": "bin/t --rerun"},
        {"when": "전체 시험이 기준 브랜치에서도 지는 짧은 점검에 걸려 멈췄으면", "what": "끝까지 도는 전체 시험",
         "cmd": "bin/t --no-stop"}]
    assert auto[4]["what"] == "고치는 Claude 세션" and "시험이 실패하거나" in auto[4]["when"]
    assert not any("건너뛴다" in a["when"] for a in auto)


def test_원_저장소를_따라_받는_명령도_사람_없이_돈다(w):
    """`[sync]`(이슈 #2420)는 머지 워커가 게이트 전에 돌린다 — 목록에 없으면 확인하지 않은 명령이 돈다."""
    w.repo("aa", manifest("가나", "[sync]", 'cmd = ["bin/up", "--no-push"]', 'ref = "upstream/develop"'))
    assert w.judge("aa")["auto"][0] == {"when": "머지할 때마다 시험 앞에서", "what": "원 저장소 따라 받기", "cmd": "bin/up --no-push"}


def test_앞으로의_모습을_재면_아직_없는_작업은_꺼진_채_생긴다(w):
    w.repo("aa", manifest("가나", "[[jobs]]", 'key = "warm"', 'action = "command"', 'run = ["x"]',
                          "[[on.merge]]", 'key = "note"', 'action = "command"', 'run = ["y"]'))
    tracker.batch_job_create(w.conn, "repo.aa.note", "", "note", enabled=False, repo_key="aa", trigger="merge")
    assert [a["when"] for a in w.judge("aa")["auto"][-2:]] == ["시각 없음 · 꺼짐", "머지 뒤 · 꺼짐"]
    assert [a["when"] for a in w.judge("aa", pairs=repos.pairs(w.conn))["auto"][-2:]] == [
        "시각 없음 · 꺼진 채 생긴다", "머지 뒤 · 꺼짐"]


def test_등록_짝을_밖에서_주면_그_모습으로_판정한다(w):
    w.repo("aa")
    (row, er), = repos.pairs(w.conn)
    facts = w.facts(pairs=[(dict(row, enabled=0), er), (dict(row, key="bb", github="own/bb"), er)])
    assert [repo_state.judge(k, facts)["state"] for k in ("aa", "bb")] == ["off", "ok"]
    assert repo_state.judge("bb", facts)["name"] == "bb" and w.judge("aa")["state"] == "ok"


def test_손으로_미는_push_는_사람_없이_도는_일이_아니다(w):
    w.repo("aa", manifest("가나", '[push]\nhow = "direct"\n'))
    w.repo("bb", manifest("다라", DIRECT))
    assert [a["what"] for a in w.judge("aa")["auto"]] == ["머지 게이트", "고치는 Claude 세션"]
    assert w.judge("bb")["auto"][-1] == {"when": "머지 뒤 바로", "what": "push", "cmd": "git push origin develop"}


def test_주기_작업의_시각은_화면에서_고친_스케줄을_따른다(w):
    w.repo("aa", manifest("가나", "[[jobs]]", 'key = "warm"', 'action = "command"', 'run = ["x"]',
                          'when = [{dow = "mon-fri", at = "06:00"}]'))
    jid = tracker.batch_job_create(w.conn, "repo.aa.warm", "", "warm", enabled=True, repo_key="aa")
    tracker.batch_sched_add(w.conn, jid, "*", "09:30")
    assert w.judge("aa")["auto"][-1]["when"] == "매일 09:30 · 켜짐"


# ── 이름과 글 ────────────────────────────────────────────────────────────────

def _row(key, github="", label=""):
    return {"key": key, "github": github, "label": label}


def test_이름_겹침_세_단계():
    dn = repos.display_names
    # 안 겹치면 선언 이름, 없으면 등록 이름, 그것도 없으면 키
    assert dn([(_row("a", "o/x"), "가"), (_row("b", "o/y", "나"), ""), (_row("c"), "")]) == {"a": "가", "b": "나", "c": "c"}
    # 겹치면 GitHub 이름, 적힌 글자 그대로
    assert dn([(_row("a", "Org/Product"), "제품"), (_row("b", "me/Product-X"), "제품"), (_row("c", "o/z"), "다")]) == {
        "a": "Product", "b": "Product-X", "c": "다"}
    # 원본 선언 이름과 GitHub 이름이 같은 흔한 꼴 — 원본이 「소유자/이름」으로 밀리지 않는다
    assert dn([(_row("a", "org/Product"), "Product"), (_row("b", "me/Product-X"), "Product")]) == {
        "a": "Product", "b": "Product-X"}
    # GitHub 이름도 겹치면(대소문자만 달라도) 소유자까지
    assert dn([(_row("a", "Org/Product"), "제품"), (_row("b", "me/product"), "제품")]) == {
        "a": "Org/Product", "b": "me/product"}
    # GitHub 이름이 겹치지 않은 저장소가 쓰는 이름과 같아도 소유자까지
    assert dn([(_row("a", "o/home"), "x"), (_row("b", "o/else"), "x"), (_row("c", "o/c"), "home")]) == {
        "a": "o/home", "b": "else", "c": "home"}
    # GitHub 주소가 없으면 키로 가른다
    assert dn([(_row("a"), "x"), (_row("b", "o/n"), "x")]) == {"a": "a", "b": "n"}


def test_겹친_이름은_명세와_판정이_같이_푼다(w):
    """꺼진 저장소도 겹침에 든다. 안 겹치면 명세의 `label` 은 그대로다(이름이 없으면 키 — 이슈 #20089, 판정 화면 이름과 같다)."""
    w.repo("aa", manifest("제품"), github="org/product")
    w.repo("bb", manifest("제품"), github="me/product-x")
    w.repo("cc", manifest("따로"))
    w.repo("dd", 'schema = 1\n[repo]\nbase = "develop"\n[gate]\ncmd = ["t"]\n')
    repos.set_enabled(w.conn, "bb", False)
    config.repos_reload()
    assert {k: s["label"] for k, s in config.repos().items()} == {"aa": "product", "cc": "따로", "dd": "dd"}
    assert {j["key"]: j["name"] for j in repo_state.judge_all(w.conn, claude_json=str(w.cj))} == {
        "aa": "product", "bb": "product-x", "cc": "따로", "dd": "dd"}


def test_fresh_명세도_푼_이름을_쓰고_사전을_헛되이_버리지_않는다(w, monkeypatch):
    for k, gh in (("aa", "org/product"), ("bb", "me/product-x")):
        w.repo(k, manifest("제품"), github=gh)
    config.repos_reload()
    assert config.MERGE_REPOS["aa"]["label"] == "product"
    monkeypatch.setattr(repos, "probe", lambda conn, key, executor_id="local", **kw: repos._er(conn, key, executor_id))
    n = []
    monkeypatch.setattr(config, "repos_reload", lambda: n.append(1))
    assert config.merge_repo("aa", fresh=True)["label"] == "product" and n == []


@pytest.mark.parametrize("err, want", [
    ("schema 밖 키: gate.foo", "선언 파일에 모르는 항목 「gate.foo」이 있다"),
    ("필수 키 없음: [submit] gate 에는 marks 가 있어야 한다", "선언 파일의 submit 에 marks 가 없다"),
    ("필수 키 없음: push.job(how=batch)", "선언 파일에 배치 push 작업 이름(push.job)이 없다"),
    ("필수 키 없음: gate.cmd", "선언 파일에 꼭 있어야 할 「gate.cmd」이 없다"),
    ("덮기 칸 밖: gate.cmd", "이 PC 의 사이트 설정(site.toml)이 바꿀 수 없는 값을 바꾸려 한다. "
                         "고칠 곳은 선언이 아니라 사이트 설정이다"),
    ("형식 오류: gate.cmd 는 비지 않은 문자열 목록이어야 한다", "선언 파일의 「gate.cmd」 값이 틀렸다"),
    ("형식 오류: jobs[0].when[1].dow — 요일 꼴이 아니다: 'x'", "선언 파일의 「jobs[0].when[1].dow」 값이 틀렸다"),
    ("키 중복: jobs 의 a", "선언 파일에 같은 이름의 작업이 둘 있다"),
    ("base 불일치: 선언 main ≠ 등록 develop", "선언은 기본 브랜치가 main 인데 등록은 develop 다"),
    ("TOML 오류: Invalid value (at line 1, column 10)", "선언 파일의 문법이 틀렸다"),
    ("선언 파일이 없다: origin/main:.watchdog/repo.toml (fatal)", "선언 파일이 없다"),
    ("origin/main 를 못 읽었다", "기본 브랜치를 못 읽었다"),
    ("git 이 15초 안에 끝나지 않았다", "선언 파일을 못 읽었다"),
    ("", "선언 파일을 못 읽었다"),
])
def test_검사_글_옮기기(err, want):
    assert repos.human_error(err) == want
    assert repos.human_error("선언 오류: " + err) == want            # `spec_of` 가 붙이는 머리는 벗긴다
    assert repos.is_override_error(err) == err.startswith("덮기 칸 밖")


def test_진짜_검증기의_글이_표에_걸린다():
    """검증기 글이 바뀌면 표가 조용히 「못 읽었다」로 떨어진다 — 실제 검증기가 낸 글로 잰다."""
    base = manifest("가")
    cases = [(base + "\n[zz]", "모르는 항목 「zz」"), (base.replace('cmd = ["bin/t", "--all"]', ""), "「gate.cmd」이 없다"),
             (base.replace("develop", "main"), "main 인데"), ("a = = 1", "문법이 틀렸다"),
             (base + '\n[push]\nhow = "batch"', "push.job"), (base + "\nslots = 3", "「gate.slots」 값이"),
             (base + '\n[submit]\ngate = ["x"]', "submit 에 marks"),
             (base + '\n[[jobs]]\nkey="aa"\naction="command"\nrun=["x"]' * 2, "같은 이름의 작업")]
    for text, part in cases:
        _m, err = repos.validate_manifest(text, base="develop")
        assert part in repos.human_error(err), err


# ── 열린 이슈 수와 읽기만 하기 ──────────────────────────────────────────────────

def test_열린_이슈_수가_목록과_같다(w):
    w.repo("edge-x")
    w.repo("edge")
    for i in range(205):
        tracker.create(w.conn, f"i{i}", size="S", tags="repo:edge-x,ui" if i % 2 else "ui,repo:edge-x")
    for st in ("doing", "hold", "done"):
        tracker.create(w.conn, st, size="S", tags="repo:edge-x", state=st)
    tracker.create(w.conn, "남의 것", size="S", tags="repo:edge")
    kept = tracker.create(w.conn, "보관", size="S", tags="repo:edge-x")
    w.conn.execute("UPDATE issue SET archived_until='2999-01-01' WHERE id=?", (kept,))
    w.conn.commit()
    want = [r for r in tracker.list_issues(w.conn, tag="repo:edge-x", limit=10000) if r["state"] != "done"]
    assert len(want) == 207
    assert (w.judge("edge-x")["open_issues"], w.judge("edge")["open_issues"]) == (207, 1)


def test_안_고른_이슈는_안_정함이다(w, monkeypatch):
    """`repos.unpicked_open` 은 `repo_key_for` 가 「안 정함」(빈 키)을 내는 열린 이슈 수다 — 한 건씩 물은 것과 같다. 전체 기본(aa)으로
    오지 않는다(이슈 #20179 판 2)."""
    monkeypatch.setattr(config, "MERGE_REPO_DEFAULT", "aa")
    w.repo("aa")
    w.repo("bb")
    own, other = tracker.project_create(w.conn, "p1", "정한 프로젝트"), tracker.project_create(w.conn, "p2", "안 정한 프로젝트")
    repos.set_default(w.conn, "p1", "bb")
    ids = [tracker.create(w.conn, f"이슈{n}", size="S") for n in range(6)]
    tracker.update(w.conn, ids[0], tags="repo:bb")                      # 고른 이슈
    w.conn.execute("UPDATE issue SET tags='repo: ,화면' WHERE id=?", (ids[1],))   # 빈 값은 안 고른 것이다
    for iid, pid in ((ids[2], own), (ids[3], other)):
        w.conn.execute("INSERT INTO issue_project(issue_id, project_id) VALUES(?,?)", (iid, pid))
    w.conn.execute("UPDATE issue SET state='done' WHERE id=?", (ids[4],))
    w.conn.commit()
    live = [i for i in ids if i != ids[4]]
    want = [i for i in live if repos.repo_key_for(w.conn, i) == ""]
    assert want == [ids[1], ids[3], ids[5]] and repos.unpicked_open(w.conn) == 3
    aa, bb = w.judge("aa"), w.judge("bb")
    assert (aa["projects"], bb["projects"]) == ([], ["정한 프로젝트"]) and "default" not in aa and "unpicked" not in bb
    facts = repo_state.collect(w.conn)
    assert "default" not in facts and facts["unpicked"] == 3                      # 「전체 기본」 키가 없다 — 수는 「안 정함」 절이 읽는다


def test_판정은_git_을_안_부르고_쓰지_않는다(w, monkeypatch):
    path = w.repo("aa", manifest("가나", BATCH))
    w.repo("bb", "x = = 1")
    w.repo("cc", folder=False)
    w.job(monkeypatch, path=path)
    w.repair(*w.halt("aa"))
    w.uncertain("bb")

    def boom(*a, **kw):
        raise AssertionError(f"부르면 안 되는 것을 불렀다: {a}")
    with monkeypatch.context() as m:
        m.setattr(subprocess, "Popen", boom)
        m.setattr(tracker, "connect", boom)                         # 받은 연결만 쓴다
        w.conn.execute("PRAGMA query_only=1")
        facts = w.facts()
        # judge 는 순수 함수다 — DB 도 파일도 안 열고 재료를 안 바꾼다
        snap = repr(facts)
        w.conn.close()
        repo_state.judge("aa", facts)                               # 늦은 import 는 여기서 끝낸다
        for name in ("isdir", "realpath", "exists"):
            m.setattr(os.path, name, boom)
        m.setattr("builtins.open", boom)
        got = [repo_state.judge(k, facts) for k in ("aa", "bb", "cc")]
    assert [j["state"] for j in got] == ["wait", "fix", "nolaunch"]
    assert repr(facts) == snap


def test_낡은_머지_사전을_믿지_않는다(w):
    """등록부는 정상인데 이 프로세스의 지연 사전(`MERGE_REPOS`)에 아직 없는 저장소 — 정지를 놓쳐 「작업 가능」이라 하지 않는다."""
    w.repo("aa")
    w.halt("aa")
    assert set(config.MERGE_REPOS) == set(helpers.FAKE_MERGE_REPOS)
    js = repo_state.judge_all(w.conn, claude_json=str(w.cj))
    assert [(j["key"], j["state"]) for j in js] == [("aa", "fix")]


# ── 손볼 것을 이슈로(판 4, 결정 38) ───────────────────────────────────

def todo_of(j, at=0):
    return j["fixes"][at]["todo"]


def test_신뢰는_PC_에서_할_일이다(w):
    path = w.repo("aa", trust=False)
    assert todo_of(w.judge("aa")) == {"id": "trust", "title": "이름-aa 폴더 신뢰하기", "pc": True,
                                      "body": f"PC 에서 한 번 실행하고 신뢰를 고른다.\n\ncd {path} && claude"}


def test_깨진_선언은_세션에_맡기고_못_띄우면_PC_일이다(w):
    w.repo("aa", manifest("가나", "이상한 줄"))
    w.repo("bb", "x = = 1", trust=False)
    w.conn.execute("UPDATE repo SET manifest_path='ops/wd.toml' WHERE key='aa'")
    a, b = w.judge("aa"), w.judge("bb")
    t = todo_of(a)
    assert (t["id"], t["title"], t["pc"]) == ("decl", "aa 선언 파일 고치기", False)
    assert t["body"] == (f"ops/wd.toml 검사가 실패한다: {a['fixes'][0]['raw']}\n"
                         "develop 에 머지할 브랜치를 만든다. 머지 큐가 막혀 있으니 머지와 push 는 사람에게 넘긴다.")
    assert [(f["todo"]["id"], f["todo"]["pc"]) for f in b["fixes"]] == [("trust", True), ("decl", True)]
    assert todo_of(b, 1)["body"].startswith(repos.DEFAULT_MANIFEST + " 검사가 실패한다: ")


def test_사이트_설정은_PC_에서_고친다(w, monkeypatch):
    w.repo("aa")
    monkeypatch.setattr(config, "_repo_overrides", lambda key: {"gate": {"cmd": ["x"]}})
    assert todo_of(w.judge("aa")) == {"id": "site", "title": "이름-aa 사이트 설정 고치기", "pc": True,
                                      "body": "덮기 칸 밖: gate.cmd\nPC 에서 사이트 설정의 [repos.aa] 절을 고친다."}


@pytest.mark.parametrize("trust", [True, False])
def test_남의_push_작업은_임자가_있으면_선언을_고친다(w, monkeypatch, trust):
    w.repo("fork", manifest("포크", BATCH), trust=trust)
    w.job(monkeypatch, path=w.repo("orig", manifest("제품", BATCH)))
    assert todo_of(w.judge("fork"), -1) == {
        "id": "push", "title": "포크 선언의 push 고치기", "pc": not trust,
        "body": '.watchdog/repo.toml 의 [push] 를 how = "direct", after_merge = true 로 바꾼다.\n'
                f"지금은 배치 작업 {JOB} 로 적혀 있고, 그 작업은 제품 원본을 민다."}


def test_남의_push_작업에_임자가_없으면_PC_에서_폴더를_맞춘다(w, monkeypatch):
    w.repo("aa", manifest("가나", BATCH))
    w.job(monkeypatch, path=w.tmp / "old-place")
    j = w.judge("aa")
    assert todo_of(j) == {"id": "job", "title": "가나 배치 작업 폴더 맞추기", "pc": True, "body": j["fixes"][0]["lines"][1]}


def test_다른_데서_푸는_손볼_것에는_할_일이_없다(w, monkeypatch):
    """기다리면 됨, 머지 멈춤, 확인 불가, 배치 꺼짐, 폴더 고르기, 아직 점검 안 함."""
    w.repo("gone", folder=False)
    w.repo("loose", bind=False)
    w.repo("halt", manifest("가", BATCH))
    w.job(monkeypatch, enabled=False)
    w.halt("halt")
    w.uncertain("halt")
    w.repo("wait")
    iid, rid = w.halt("wait")
    w.req("wait", "running", iid)
    w.repo("new")
    w.conn.execute("UPDATE executor_repo SET reported_at='', manifest_ok=0, manifest_text='' WHERE repo_key='new'")
    got = {k: w.judge(k)["fixes"] for k in ("gone", "loose", "halt", "wait", "new")}
    assert [len(x) for x in got.values()] == [1, 1, 3, 1, 1]
    assert {f["todo"] and f["todo"]["id"] for x in got.values() for f in x} == {None}


def test_더하기_전의_모습에서도_할_일을_짓는다(w):
    """미리 보기가 주는 등록 짝에는 선언 자리 칸이 없다."""
    path = w.repo("aa", trust=False)
    row, er = repos.pairs(w.conn)[0]
    facts = w.facts(pairs=[({k: v for k, v in row.items() if k != "manifest_path"}, dict(er, manifest_text="x = = 1"))])
    assert [f["todo"]["id"] for f in repo_state.judge("aa", facts)["fixes"]] == ["trust", "decl"] and path.exists()


@pytest.mark.parametrize("status,needs", [("busy", False), ("idle", False), ("waiting", True), (None, False)])
def test_보류된_실패는_저절로_풀릴_때만_손댈_것에서_빠진다(w, status, needs):
    """정지와 무관하게 머지 큐 목록과 메뉴 숫자(`needs_rows`)도 같은 판정을 쓴다(이슈 #20040)."""
    w.repo("aa")
    iid, rid = w.req("aa", "failed")
    w.held(iid, rid)
    w.other(iid, status)
    rows = tracker.merge_reqs(w.conn)
    got = merge_queue.repair_map(w.conn, rows, NOW)
    assert got[rid]["key"] == "repair_held"
    assert [r["id"] for r in merge_rows.needs_rows(rows, got, {})] == ([rid] if needs else [])


def test_이슈의_다른_세션이_일하면_그_세션을_가리킨다(w):
    w.repo("aa")
    iid, rid = w.req("aa", "failed")
    w.other(iid)
    x = merge_queue.repair_map(w.conn, tracker.merge_reqs(w.conn), NOW)[rid]
    assert (x["key"], x["other"], x["issue"]) == ("repairing", True, iid) and x["bg"]
    assert merge_queue.repair_text(x).startswith("이 이슈의 세션 ")


@pytest.mark.parametrize("fixed_by,needs", [("session", False), ("queued", False), ("wait", False), ("", True),
                                            ("deadlock", True), ("unc", True)])
def test_기다리는_머지가_정지_뒤면_그_정지가_풀리나를_본다(w, fixed_by, needs):
    """정지가 저절로 풀리면 그 뒤 차례를 기다리는 수리도 저절로 이어진다 — 사람에게 정지를 풀라고 하지 않는다(이슈 #20040)."""
    w.repo("aa")
    w.repo("bb")
    w.repo("cc")
    iid, rid = w.halt("aa")
    target = w.req("aa", "approved")[1]
    if fixed_by in ("session", "unc"):
        w.repair(iid, rid)
    elif fixed_by == "queued":
        w.req("aa", "approved", iid, branch="fixed-branch")
    elif fixed_by in ("wait", "deadlock"):
        w.repair(iid, rid, "idle")
        w.awaits(iid, w.req("cc", "approved")[1] if fixed_by == "wait" else target)
    if fixed_by == "unc":
        w.uncertain("aa")
    mine, row = w.req("bb", "failed")
    w.repair(mine, row, "idle")
    w.awaits(mine, target)
    rows = tracker.merge_reqs(w.conn)
    got = merge_queue.repair_map(w.conn, rows, NOW)
    assert (got[row]["key"], got[row].get("stuck")) == ("repair_wait", "lane" if needs else None)
    assert (row in {r["id"] for r in merge_rows.needs_rows(rows, got, {})}) is needs
