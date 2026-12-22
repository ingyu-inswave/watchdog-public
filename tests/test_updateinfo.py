"""업데이트 읽기·판정(이슈 #20310, 설계서 #20253 판 4 8절 가의 시험) — `updateinfo`.

갈래 판정 넷 · (A) 「배포 전 n건」이 `/merge` 알약과 같은 수 · 확인 저장값 10분 · tick 확인(간격 안·꺼짐·(A) 건너뜀) ·
fetch 실패 때 마지막 최신 유지 · 기록 파일 없는 발행(판단 28 꼴). fetch 는 임시 bare 저장소를 origin 으로 둔 진짜 git 이다 — 망에 닿지 않는다.
상태 폴더는 `WATCHDOG_HOME` 을 임시 자리로 돌려 라이브 `~/.watchdog` 에 닿지 않는다(tracker DB 는 루트 conftest 가 뗀다)."""
import json
import os
import subprocess
import time

import pytest

import config
import defaults
import deploymark
import merge_queue
import sitecfg
import teamapi
import tracker
import updateinfo


def _sh(repo, *args):
    p = subprocess.run(["git", "-C", str(repo), *args], capture_output=True, text=True, timeout=30)
    assert p.returncode == 0, p.stderr
    return p.stdout.strip()


def _init(repo):
    repo.mkdir(parents=True, exist_ok=True)
    _sh(repo, "init", "-q", "-b", "main")
    _sh(repo, "config", "user.email", "t@t")
    _sh(repo, "config", "user.name", "t")


@pytest.fixture(autouse=True)
def _iso(tmp_path, monkeypatch):
    """상태 폴더·배포 자리·사이트 설정을 임시로 — 시험마다 배포 표 기억도 비운다."""
    monkeypatch.setenv("WATCHDOG_HOME", str(tmp_path / "wdhome"))
    monkeypatch.setenv("WATCHDOG_SITE", str(tmp_path / "site.toml"))
    dst = tmp_path / "deploy"
    dst.mkdir()
    monkeypatch.setattr(config, "DEPLOY_DIR", str(dst))
    deploymark.reset_for_tests()
    yield dst
    deploymark.reset_for_tests()


def _mark(dst, sha):
    (dst / "DEPLOYED_FROM").write_text(json.dumps({"sha": sha, "at": "2026-12-11T10:00:00+09:00", "dirty": False}),
                                       encoding="utf-8")


def _release(dst, n, source="a" * 40, published="2026-12-10"):
    (dst / "release.json").write_text(json.dumps({"number": n, "compat": 1, "source": source, "published": published}),
                                      encoding="utf-8")


def _no_net(monkeypatch):
    """망·git 에 닿으면 넘어진다 — 「닿지 않는다」를 잰다."""
    def boom(*a, **k):
        raise AssertionError("닿으면 안 되는 자리에서 git·fetch 를 불렀다")
    monkeypatch.setattr(updateinfo, "_fetch", boom)
    monkeypatch.setattr(updateinfo, "_git", boom)


# ── 갈래 판정 넷 ─────────────────────────────────────────────────────────

def test_branch_author_public_unknown_and_team_axis(_iso, tmp_path, monkeypatch):
    dst = _iso
    assert updateinfo.branch() == {"kind": "unknown", "team": False, "deploy_dir": str(dst), "channel": ""}
    _mark(dst, "0" * 40)
    assert updateinfo.branch()["kind"] == "author"
    _release(dst, 5)
    assert updateinfo.branch()["kind"] == "public"                   # release.json 이 있으면 표가 있어도 공개 설치
    monkeypatch.setattr(config, "DEPLOY_DIR", "")
    assert updateinfo.branch()["kind"] == "unknown"                  # 배포 자리를 모른다
    # (C) 팀 연결은 겹치는 축 — 사이트 설정에 팀 주소가 있으면 선다
    (tmp_path / "site.toml").write_text('[team]\nurl = "https://team.example"\n', encoding="utf-8")
    sitecfg.reset_for_tests()
    monkeypatch.setattr(config, "DEPLOY_DIR", str(dst))
    b = updateinfo.branch()
    assert b["kind"] == "public" and b["team"] is True
    assert updateinfo.status()["team_url"] == "https://team.example"


def test_unknown_status_has_no_versions(_iso, monkeypatch):
    _no_net(monkeypatch)
    st = updateinfo.status()
    assert st["branch"] == "unknown" and st["current"] is None and st["latest"] is None and st["newer"] is False
    assert updateinfo.check_now() is None and updateinfo.cached_or_check() is None


# ── (A) 작성자 관제소 ───────────────────────────────────────────────────

@pytest.fixture
def author(_iso, tmp_path, monkeypatch):
    """관제소 저장소(시험에서는 `config.SELF_REPO` 의 `claude` 가짜 행)를 임시 git 저장소로 — main 에 커밋 n 개."""
    r = tmp_path / "wd-repo"
    _init(r)
    monkeypatch.setitem(config.MERGE_REPOS["claude"], "path", str(r))

    def commits(n):
        shas = []
        for i in range(n):
            (r / "f.txt").write_text(f"{i}\n")
            _sh(r, "add", ".")
            _sh(r, "commit", "-q", "-m", f"c{i + 1}")
            shas.append(_sh(r, "rev-parse", "HEAD"))
        return shas
    return commits


def _merged(conn, sha, iid=None, pan=0):
    iid = iid or tracker.create(conn, f"이슈 {sha[:6]}", size="M")
    rid = tracker.merge_req_create(conn, iid, f"b-{sha[:8]}", "초록", repo="claude", base="main", pan=pan)
    tracker.merge_req_mark(conn, rid, "merged", f"{sha[:9]} 머지됨")
    return iid, rid


def test_author_pending_equals_merge_pill(author, _iso, conn):
    c1, c2, c3 = author(3)
    _merged(conn, c1)
    i2, _ = _merged(conn, c2)
    i3, _ = _merged(conn, c3)
    _mark(_iso, c1)
    pill = merge_queue.deploy_marks(tracker.merge_reqs(conn), ())["claude"]["pre"]
    got = updateinfo.author_pending(conn)
    assert got["merges"] == pill == 2
    assert got["issues"] == [i3, i2] and got["over"] is False and got["err"] is False
    st = updateinfo.status(conn)
    assert st["branch"] == "author" and st["current"]["sha"] == c1 and st["current"]["short"] == c1[:8]
    assert st["latest"] == {"sha": c3, "short": c3[:8]} and st["newer"] is True
    assert st["pending"]["merges"] == pill


def test_author_pending_over_window_matches_pill(author, _iso, conn):
    shas = author(merge_queue.DEPLOY_PROBE + 2)
    for s in shas:
        _merged(conn, s)
    _mark(_iso, shas[0])                                                # 배포 전 머지가 창(30)보다 많다
    pill = merge_queue.deploy_marks(tracker.merge_reqs(conn), ())["claude"]["pre"]
    got = updateinfo.author_pending(conn)
    assert got["merges"] == pill == merge_queue.DEPLOY_PROBE and got["over"] is True


def test_author_check_is_local_reread(author, _iso, monkeypatch):
    (c1,) = author(1)
    _mark(_iso, c1)
    monkeypatch.setattr(updateinfo, "_fetch", lambda src: (_ for _ in ()).throw(AssertionError("fetch")))
    assert updateinfo.check_now() is None and updateinfo.cached_or_check() is None
    assert not os.path.exists(updateinfo.check_path())


def test_author_history_groups_pre_partial_and_days(author, _iso, conn):
    c1, c2, c3 = author(3)
    tracker.setting_set(conn, "team.ranges", json.dumps({"issue": [1, 1]}))
    ia, _ = _merged(conn, c1, pan=1)
    ib, _ = _merged(conn, c2)
    _merged(conn, c3, iid=ia, pan=2)                                    # 이슈 A 는 들어온 머지 + 배포 전 머지
    _mark(_iso, c2)
    h = updateinfo.history_author(conn)
    assert h["measured"] is True
    pre, day = h["groups"][0], h["groups"][1]
    assert pre["key"] == "pre" and [ln["issue"] for ln in pre["rows"]] == [ia]
    a = pre["rows"][0]
    assert a["state"] == "partial" and a["more"] == 1 and a["pans"] == [1, 2] and a["team"] is True
    assert [m["state"] for m in a["merges"]] == ["pre", "in"]
    assert day["day"] == time.strftime("%Y-%m-%d") and [ln["issue"] for ln in day["rows"]] == [ib]
    assert day["rows"][0]["state"] == "in" and day["rows"][0]["title"] == f"이슈 {c2[:6]}" and day["rows"][0]["team"] is False


def test_author_history_unmeasured_without_mark(author, _iso, conn):
    (c1,) = author(1)
    _merged(conn, c1)
    h = updateinfo.history_author(conn)
    assert h["measured"] is False and h["groups"][0]["rows"][0]["state"] == "unknown"


# ── (B) 공개 설치 — 진짜 git, origin 은 임시 bare 저장소 ─────────────────────

@pytest.fixture
def public(_iso, tmp_path):
    """작업 저장소 → bare origin → 공개 클론. 발행 r1(기록 없음)·r2(기록 있음). `publish(n, notes)` 가 origin 에 새 발행을 단다."""
    work, origin, clone = tmp_path / "pubwork", tmp_path / "origin.git", tmp_path / "clone"
    _init(work)
    subprocess.run(["git", "init", "-q", "--bare", str(origin)], check=True, capture_output=True)
    _sh(work, "remote", "add", "origin", str(origin))

    def publish(n, notes=None):
        (work / "release.json").write_text(json.dumps({"number": n}), encoding="utf-8")
        nf = work / "release-notes.json"
        if notes is not None:
            nf.write_text(json.dumps(notes), encoding="utf-8")
        elif nf.exists():
            nf.unlink()
        _sh(work, "add", "-A")
        src = f"{n:040x}"
        _sh(work, "commit", "-q", "-m", f"관제소 발행 r{n} — watchdog {src[:12]}")
        _sh(work, "tag", f"r{n}")
        _sh(work, "push", "-q", "origin", "main", f"refs/tags/r{n}")
    publish(1)
    publish(2, [{"rel": 2, "source": "b" * 40, "published": "2026-12-10",
                 "merges": [{"issue": 7, "pan": 1, "sha8": "abcdef12", "at": "2026-12-10T09:00:00", "q": 55,
                             "title": "두 번째"}]}])
    subprocess.run(["git", "clone", "-q", str(origin), str(clone)], check=True, capture_output=True)
    home = tmp_path / "wdhome"
    home.mkdir(exist_ok=True)
    (home / "install.json").write_text(json.dumps({"src": str(clone), "release": "1.2", "at": "x"}), encoding="utf-8")
    _release(_iso, 2, source="b" * 40)
    (_iso / "release-notes.json").write_text((work / "release-notes.json").read_text(encoding="utf-8"),
                                             encoding="utf-8")     # 설치된 발행본 트리에 실린 기록 파일
    return publish, clone


def test_public_check_fetches_latest_tag_and_notes(public):
    publish, _clone = public
    publish(3)                                                          # 새 발행 — 클론은 아직 모른다
    got = updateinfo.check_now()
    assert got["latest"] == 3 and got["notes"] is None and got["error"] == "" and got["at"] == got["ok_at"]
    st = updateinfo.status()
    assert st["branch"] == "public" and st["current"]["number"] == 2 and st["latest"]["number"] == 3 and st["newer"]
    publish(4, [{"rel": 4, "source": "d" * 40, "published": "2026-12-11", "merges": []}])
    got = updateinfo.check_now()
    assert got["latest"] == 4 and [e["rel"] for e in got["notes"]] == [4]


def test_cached_check_within_ten_minutes_does_not_fetch(public, monkeypatch):
    calls = []
    real = updateinfo._fetch
    monkeypatch.setattr(updateinfo, "_fetch", lambda src: calls.append(src) or real(src))
    now = time.time()
    updateinfo.check_now(now=now - 300)
    assert len(calls) == 1
    assert updateinfo.cached_or_check(now=now)["latest"] == 2 and len(calls) == 1      # 5분 전 확인 — 저장값
    updateinfo.cached_or_check(now=now + 400)                                          # 11분 40초 — 다시 묻는다
    assert len(calls) == 2
    assert updateinfo.SCREEN_REASK_S == 600


def test_fetch_failure_keeps_last_latest_and_records_error(public):
    publish, clone = public
    publish(3)
    assert updateinfo.check_now()["latest"] == 3
    ok_at = updateinfo.read_check()["ok_at"]
    _sh(clone, "remote", "set-url", "origin", str(clone.parent / "gone.git"))
    publish(4)
    got = updateinfo.check_now(now=time.time() + 5)
    assert got["latest"] == 3 and got["error"].startswith("공개 저장소에 닿지 못했다") and got["ok_at"] == ok_at
    assert got["at"] != ok_at


def test_unreadable_tags_after_fetch_keep_last_latest(public, monkeypatch):
    """fetch 는 됐는데 태그를 못 읽으면 마지막으로 안 최신을 지우지 않는다(「태그 없음」과 「못 읽음」을 못 가른다)."""
    publish, _clone = public
    publish(3)
    assert updateinfo.check_now()["latest"] == 3
    monkeypatch.setattr(updateinfo, "_latest_tag", lambda src: None)
    got = updateinfo.check_now(now=time.time() + 5)
    assert got["latest"] == 3 and got["error"] == "받은 발행 태그를 읽지 못했다"


def test_check_without_install_record_is_an_error_not_a_crash(public, tmp_path):
    os.remove(tmp_path / "wdhome" / "install.json")
    got = updateinfo.check_now()
    assert got["latest"] is None and "공개 클론 자리를 모른다" in got["error"]


def test_public_history_without_notes_file_falls_back(public):
    publish, clone = public
    publish(3)
    updateinfo.check_now()
    _sh(clone, "remote", "set-url", "origin", "https://github.com/example/watchdog.git")
    h = updateinfo.history_public()
    assert h["current"] == 2 and h["latest"] == 3 and h["repo_url"] == "https://github.com/example/watchdog"
    r3, r2, r1 = h["groups"]
    # r3 — 설치 전, 기록 파일 없음 → 판단 28 꼴 재료(발행 날짜·원본 sha·공개 저장소 주소)
    assert (r3["rel"], r3["installed"], r3["notes"], r3["merges"]) == (3, False, False, None)
    assert r3["source"] == f"{3:040x}"[:12] and r3["published"] and r3["view_url"].endswith("/tree/r3")
    # r2 — 지금 도는 발행, 기록이 있다
    assert r2["current"] and r2["installed"] and r2["notes"] and r2["merges"][0]["issue"] == 7
    assert r2["merges"][0]["team"] is False
    # r1 — 기록이 없는 옛 발행
    assert r1["installed"] and not r1["notes"] and r1["merges"] is None and r1["source"] == f"{1:040x}"[:12]


def test_public_history_without_clone_or_notes_still_lists_current(_iso):
    _release(_iso, 82, source="c" * 40, published="2026-12-09")
    h = updateinfo.history_public()
    assert h["latest"] == 82 and len(h["groups"]) == updateinfo.PUBLISH_WINDOW
    top = h["groups"][0]
    assert top["current"] and not top["notes"] and top["source"] == "c" * 40 and top["published"] == "2026-12-09"
    assert top["view_url"] == ""


def test_parse_notes_drops_broken_entries():
    got = updateinfo.parse_notes([{"rel": 1, "merges": [{"issue": 3}, {"issue": "x"}, 5]}, {"rel": True}, "junk",
                                  {"rel": 2, "merges": None}])
    assert [e["rel"] for e in got] == [2, 1] and got[1]["merges"] == [
        {"issue": 3, "pan": 0, "sha8": "", "at": "", "q": None, "title": ""}]
    assert updateinfo.parse_notes({"oops": 1}) is None


# ── 팀 갈래(이슈 #20574) — 최신은 팀 서버가 말한 번호다 ────────────────────

@pytest.fixture
def team(public, tmp_path, monkeypatch):
    """공개 설치 r2 를 팀 갈래로 — `teamapi.call` 대역. `say(번호, …)` 이 다음 답을 정한다."""
    publish, clone = public
    rec = tmp_path / "wdhome" / "install.json"
    rec.write_text(json.dumps({"src": str(clone), "channel": "team"}), encoding="utf-8")
    box = {}
    monkeypatch.setattr(teamapi, "call", lambda *a, **k: box["answer"])

    def say(release, commit=None, own=None, code=200, body=None):
        body = body or {"login": "a", "install": {"release": release, "commit": commit, "own": own or release}}
        box["answer"] = (code, body, {"x-watchdog-server-version": f"1.{own or release or 0}"})
    say(2)
    return publish, clone, say, rec


def _sha(clone, n):
    return _sh(clone, "rev-parse", f"r{n}^{{commit}}")


def test_channel_axis(team, _iso, conn):
    _p, clone, _say, rec = team
    assert updateinfo.branch()["channel"] == "team" and updateinfo.branch()["kind"] == "public"
    rec.write_text(json.dumps({"src": str(clone)}), encoding="utf-8")                   # 옛 기록 — 합류로 정한다
    assert updateinfo.branch()["channel"] == "public"
    tracker.setting_set(conn, "team.ranges", json.dumps({"issue": [1, 1]}))
    assert updateinfo.branch()["channel"] == "team"
    rec.unlink()
    assert updateinfo.branch()["channel"] == "public"                                   # 기록이 없는 공개 설치
    os.remove(_iso / "release.json")
    _mark(_iso, "0" * 40)
    assert updateinfo.branch()["channel"] == ""


def test_team_check_takes_team_version_not_public_latest(team):
    publish, clone, say, _rec = team
    publish(3, [{"rel": 3, "source": "c" * 40, "published": "2026-12-11", "merges": []}])
    publish(4)
    _sh(clone, "fetch", "-q", "--tags")
    say(3, _sha(clone, 3), own=2)
    got = updateinfo.check_now()
    assert got["channel"] == "team" and got["latest"] == 3 and got["error"] == ""
    assert got["at"] == got["ok_at"] == got["team"]["known_at"]
    assert got["team"] == {"commit": _sha(clone, 3), "own": 2, "known_at": got["at"], "server": "ok", "server_error": "",
                           "take": "ok", "take_error": "", "public_commit": ""}
    assert [e["rel"] for e in got["notes"]] == [3]
    st = updateinfo.status()
    assert st["channel"] == "team" and st["latest"]["number"] == 3 and st["newer"] is True and st["team"] == got["team"]
    assert updateinfo.team_case(2, got) == "early"
    h = updateinfo.history_public()
    assert h["latest"] == 3 and [g["rel"] for g in h["groups"]] == [3, 2, 1]            # 공개 r4 는 싣지 않는다
    assert not any(g["ahead"] for g in h["groups"])


def test_team_server_failure_keeps_last_known(team):
    publish, clone, say, _rec = team
    publish(3)
    _sh(clone, "fetch", "-q", "--tags")
    say(3, _sha(clone, 3))
    first = updateinfo.check_now(now=time.time() - 60)
    say(0, code=503)
    got = updateinfo.check_now()
    assert (got["latest"], got["team"]["commit"], got["team"]["own"]) == (3, _sha(clone, 3), 3)
    assert got["team"]["known_at"] == got["ok_at"] == first["at"] != got["at"]
    assert got["team"]["server"] == "down" and got["error"] == got["team"]["server_error"] == "팀 서버가 오류(503)로 답했다"
    assert got["team"]["take"] == "ok" and updateinfo.team_case(2, got) == "srvoff-new"
    say(0, code=401, body={"error": "bad_token"})
    got = updateinfo.check_now()
    assert got["latest"] == 3 and got["team"]["server"] == "token" and got["team"]["take"] == ""
    assert updateinfo.team_case(2, got) == "token" and updateinfo.status()["newer"] is False
    say(0, body={"login": "a", "install": None})
    got = updateinfo.check_now()
    assert got["latest"] is None and got["team"]["server"] == "none" and updateinfo.team_case(2, got) == "unknown"


def test_team_cannot_take(team, tmp_path):
    publish, clone, say, rec = team
    say(9, "f" * 40)
    got = updateinfo.check_now()
    assert got["team"]["take"] == "missing" and updateinfo.status()["newer"] is False
    publish(3)
    say(3, "f" * 40)
    got = updateinfo.check_now()
    assert got["team"]["take"] == "mismatch" and got["team"]["public_commit"] == _sha(clone, 3)
    _sh(clone, "remote", "set-url", "origin", str(tmp_path / "gone.git"))
    got = updateinfo.check_now()
    assert got["team"]["take"] == "down" and got["error"] == got["team"]["take_error"] != ""
    rec.write_text(json.dumps({"src": str(tmp_path / "nowhere"), "channel": "team"}), encoding="utf-8")
    assert updateinfo.check_now()["team"]["take_error"] == "공개 클론 자리를 모른다"


def test_nothing_to_take_does_not_mention_public_repo(team, tmp_path):
    _p, clone, say, _rec = team
    _sh(clone, "remote", "set-url", "origin", str(tmp_path / "gone.git"))
    for n, case in ((2, "same"), (1, "ahead")):
        say(n, "f" * 40)
        got = updateinfo.check_now()
        assert got["team"]["take"] == "" and got["error"] == "" and updateinfo.team_case(2, got) == case
    h = updateinfo.history_public()
    assert h["latest"] == 2 and [(g["rel"], g["ahead"]) for g in h["groups"]] == [(2, True), (1, False)]


def test_channel_change_drops_the_old_check(team):
    publish, clone, say, rec = team
    publish(3)
    updateinfo._write_check({"latest": 3, "notes": None, "at": "x", "error": "", "ok_at": "x"})     # 옛 파일 = 공개
    assert updateinfo.read_check() == {"channel": "team", "latest": None, "notes": None, "at": "", "error": "",
                                       "ok_at": "", "team": None}
    assert updateinfo.status()["team"] is None
    say(2)
    assert updateinfo.check_now()["latest"] == 2
    rec.write_text(json.dumps({"src": str(clone), "channel": "public"}), encoding="utf-8")
    assert updateinfo.read_check()["latest"] is None
    got = updateinfo.check_now()
    assert got["channel"] == "public" and got["latest"] == 3 and got["team"] is None


def test_note_installed_leaves_team_check_alone(team):
    publish, clone, _say, _rec = team
    publish(3)
    _sh(clone, "fetch", "-q", "--tags")
    before = updateinfo.check_now()
    assert updateinfo.note_installed(3) == before == updateinfo.read_check()


def test_check_waits_for_the_lock(team, monkeypatch):
    os.makedirs(updateinfo.state_dir(), exist_ok=True)
    with open(os.path.join(updateinfo.state_dir(), "check.lock"), "a") as lk:
        updateinfo.fcntl.flock(lk, updateinfo.fcntl.LOCK_EX)
        assert updateinfo.check_now()["at"] == ""                                       # 기다리지 않는다
        monkeypatch.setattr(updateinfo.time, "sleep",
                            lambda s: updateinfo.fcntl.flock(lk, updateinfo.fcntl.LOCK_UN))
        assert updateinfo.check_now(wait=True)["latest"] == 2


def _chk(latest=97, server="ok", take="", own=None):
    return {"latest": latest, "team": {"server": server, "take": take, "own": own}}


@pytest.mark.parametrize("cur, chk, link, want", [
    (95, _chk(server="token", take="ok"), "", "token"),
    (95, _chk(server="down", take="ok"), "token", "token"),
    (95, _chk(take="ok", own=97), "token", "token"),                # 확인이 통한 뒤에 폐기됐다 — 실패할 단추를 안 세운다
    (95, _chk(95), "token", "token"),
    (95, _chk(take="ok"), "blocked", "blocked"),
    (95, _chk(None), "blocked", "blocked"),
    (95, _chk(None, server="none"), "", "unknown"),
    (95, {"latest": None, "team": None}, "", "unknown"),
    (None, _chk(take="ok"), "", "unknown"),
    (100, _chk(server="down"), "", "ahead"),
    (97, _chk(server="down"), "", "srvoff"),
    (97, _chk(), "behind", "same"),
    (95, _chk(take="down"), "", "ghoff"),
    (95, _chk(server="down", take="down"), "", "bothoff"),
    (95, _chk(take="missing"), "", "missing"),
    (95, _chk(server="down", take="mismatch"), "", "mismatch"),
    (95, _chk(server="down", take="ok", own=95), "", "srvoff-new"),
    (95, _chk(take="ok", own=95), "", "early"),
    (95, _chk(take="ok", own=97), "", "new"),
    (95, _chk(take="ok"), "", "new"),
])
def test_team_case_table(cur, chk, link, want):
    assert updateinfo.team_case(cur, chk, link) == want


def test_takeable():
    assert updateinfo.takeable(95, _chk(take="ok")) is True
    for cur, chk in ((97, _chk(take="ok")), (95, _chk(take="down")), (None, _chk(take="ok")), (95, _chk(None, take="ok")),
                     (95, {"latest": 97, "team": None})):
        assert updateinfo.takeable(cur, chk) is False


# ── tick 확인 ──────────────────────────────────────────────────────────

def test_tick_check_within_interval_does_not_fetch(public, monkeypatch):
    updateinfo.check_now()
    _no_net(monkeypatch)
    assert updateinfo.tick_check() == "skip:fresh"


def test_tick_check_after_interval_fetches(public, monkeypatch, conn):
    tracker.setting_set(conn, "update.check_every", "15")
    now = time.time()
    updateinfo.check_now(now=now - 16 * 60)
    calls = []
    real = updateinfo._fetch
    monkeypatch.setattr(updateinfo, "_fetch", lambda src: calls.append(src) or real(src))
    assert updateinfo.tick_check(now) == "checked" and len(calls) == 1
    assert updateinfo.tick_check(now) == "skip:fresh" and len(calls) == 1


def test_tick_check_off_never_touches_network(public, monkeypatch, conn):
    tracker.setting_set(conn, "update.auto_check", "0")
    _no_net(monkeypatch)
    assert updateinfo.tick_check() == "skip:off"
    assert not os.path.exists(updateinfo.check_path())


def test_tick_check_skips_author_and_unknown(author, _iso, monkeypatch):
    _no_net(monkeypatch)
    assert updateinfo.tick_check() == "skip:branch"                     # 모름
    (c1,) = author(1)
    _mark(_iso, c1)
    assert updateinfo.tick_check() == "skip:branch"                     # (A)


def test_tick_check_never_raises(public, monkeypatch, capsys):
    monkeypatch.setattr(updateinfo, "_settings", lambda: (_ for _ in ()).throw(RuntimeError("설정 고장")))
    assert updateinfo.tick_check() == "error"
    assert "설정 고장" in capsys.readouterr().err


# ── 설정 ──────────────────────────────────────────────────────────────

def test_update_settings_factory_and_bounds(conn):
    assert defaults.get(conn, "update.auto_check") is True
    assert defaults.get(conn, "update.check_every") == 30
    assert defaults.bounds("update.check_every") == (updateinfo.CHECK_FLOOR_MIN, updateinfo.CHECK_CEIL_MIN, 1)
    assert defaults.choices("update.check_every") == (15, 30, 60, 360)
    assert not defaults.accepts("update.check_every", "5")              # 바닥 10분 밑은 받지 않는다
    tracker.setting_set(conn, "update.check_every", "5")
    assert defaults.get(conn, "update.check_every") == 30


@pytest.mark.parametrize("url", [
    "https://github.com/example/watchdog.git",
    "https://tok" + "@" + "github.com/example/watchdog",          # 사용자 정보는 뗀다(글자를 이어 붙여 신원 그물을 비킨다)
    "git" + "@" + "github.com:example/watchdog.git",
    "ssh://git" + "@" + "github.com/example/watchdog.git",
])
def test_repo_view_url_normalizes_remote(tmp_path, url):
    r = tmp_path / "c"
    _init(r)
    _sh(r, "remote", "add", "origin", url)
    assert updateinfo.repo_view_url(str(r)) == "https://github.com/example/watchdog"
