"""`migrate export`·`import` — 번호를 지켜 묶음으로 옮긴다(이슈 #1165 A9, 결정 D2, spec 4.1~4.3).

타워의 개인 DB 는 읽기만 하고 승인한 이슈만 묶음(bundle.db·files.tar·manifest.json)에 담는다. 143 의 팀 DB 는
그 묶음만 본다. 넣기는 한 트랜잭션이다 — 두 번 치면 아무 일도 없고, 도중에 깨지면 행도 파일도 남지 않는다.
시험의 두 DB 는 모두 tmp 다(개인 DB 는 `p.db`, 팀 DB 는 `t.db`)."""
import json
import os
import subprocess
import sys

import pytest

import issue_file
import issue_report
import migrate
import people
import project_file
import tracker
from helpers import LiveConsole

WD = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


@pytest.fixture
def world(tmp_path, monkeypatch):
    """개인 쪽 DB·파일 자리와 팀 쪽 DB·파일 자리 한 벌씩."""
    w = {
        "pdb": str(tmp_path / "p.db"), "tdb": str(tmp_path / "t.db"),
        "pdirs": migrate.Dirs(str(tmp_path / "p-reports"), str(tmp_path / "p-files"), str(tmp_path / "p-pfiles")),
        "tdirs": migrate.Dirs(str(tmp_path / "t-reports"), str(tmp_path / "t-files"), str(tmp_path / "t-pfiles")),
        "bundle": str(tmp_path / "bundle"), "plan": str(tmp_path / "plan.tsv"), "tmp": tmp_path,
    }
    # 개인 쪽 파일을 만드는 저장 함수가 개인 자리에 쓰게 한다(넣기는 Dirs 를 받는다)
    monkeypatch.setattr(issue_report, "REPORTS_DIR", w["pdirs"].reports)
    monkeypatch.setattr(issue_file, "FILES_DIR", w["pdirs"].files)
    monkeypatch.setattr(project_file, "FILES_DIR", w["pdirs"].project_files)
    p = tracker.connect(w["pdb"])
    t = tracker.connect(w["tdb"])
    w["me"] = people.add(t, "alice", role="admin")
    w["p"], w["t"] = p, t
    yield w
    p.close()
    t.close()


def _personal(w):
    """개인 DB: 옮길 a(로그·결정·리포트·첨부·프로젝트·닫힌 선행), 남길 b, 닫힌 c, 그 뒤 번호 하나 더."""
    p = w["p"]
    pid = tracker.project_create(p, "kb-thek", "KB 차세대")
    ms = tracker.milestone_add(p, pid, "1차", "2099-01-01")
    tracker.person_add(p, pid, "담당자", "PO")
    tracker.brief_set(p, pid, "브리프 본문", note="처음")
    project_file.save(p, pid, "spec.txt", b"project file")
    c = tracker.create(p, "닫힌 선행", size="M")
    a = tracker.create(p, "옮길 일", size="M", tags="edgesquare,wait:merge", owner="me",
                       requester="외부 김대리")
    b = tracker.create(p, "남길 일", size="M", tags="console")
    assert tracker.add_dep(p, a, c) is None
    tracker.update(p, c, state="done")
    assert tracker.set_issue_projects(p, a, [pid])
    assert tracker.set_issue_milestones(p, a, [ms])
    tracker.add_log(p, b, "남길 이슈의 로그")
    lid = tracker.add_log(p, a, "[결정 필요] 어느 길? 1) 가 2) 나 — 기본값: 1")
    tracker.add_log(p, a, "그 뒤 로그")
    did = tracker.add_decision(p, a, log_id=lid, title="어느 길", body="가 나", options=["가", "나"])
    tracker.answer_decision(p, did, answer="가", answer_opt=1, by="user")
    issue_report.save(p, b, "남길 리포트", b"<html>b</html>")
    rid = issue_report.save(p, a, "결과 리포트", b"<html>report a</html>")
    fid = issue_file.save(p, a, "log.txt", b"attached")
    tracker.add_session(p, a, "i1x1", bg_id="deadbeef")
    tracker.add_session(p, a, "i1x2", bg_id="cafebabe")
    last = tracker.create(p, "번호만 쓴 마지막 이슈", size="M")
    return {"a": a, "b": b, "c": c, "pid": pid, "lid": lid, "rid": rid, "fid": fid, "last": last}


def _approve(w, ids):
    rows = migrate.plan(w["p"], identity=[], personal=[], customers=[])
    for r in rows:
        r["proposal"] = "move" if r["id"] in ids else "keep"
    migrate.write_plan(rows, w["plan"])


def _export(w):
    ro = migrate.connect_ro(w["pdb"])
    try:
        return migrate.export(ro, migrate.read_plan(w["plan"]), w["bundle"], dirs=w["pdirs"])
    finally:
        ro.close()


def _import(w):
    return migrate.import_bundle(w["t"], w["bundle"], "alice", dirs=w["tdirs"])


def _has_map(conn):
    return conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='migrate_map'").fetchone() is not None


def _site(w, monkeypatch, text):
    import sitecfg
    p = w["tmp"] / "site.toml"
    p.write_text(text, encoding="utf-8")
    monkeypatch.setenv("WATCHDOG_SITE", str(p))
    sitecfg.reset_for_tests()


def _moved(w):
    """전환일 순서 그대로 — 표식(hold:migrate) 뒤 묶기."""
    s = _personal(w)
    _approve(w, {s["a"]})
    assert tracker.add_issue_tag(w["p"], s["a"], migrate.HOLD_TAG)
    _export(w)
    return s


def test_export_only_approved(world):
    s = _personal(world)
    _approve(world, {s["a"]})
    man = _export(world)
    assert man["issues"] == [s["a"]]
    assert man["max_issue_id"] == s["last"]
    assert man["sessions"] == {str(s["a"]): 2}
    import sqlite3
    b = sqlite3.connect(os.path.join(world["bundle"], "bundle.db"))
    assert [r[0] for r in b.execute("SELECT id FROM issue")] == [s["a"]]
    assert {r[0] for r in b.execute("SELECT issue_id FROM issue_log")} == {s["a"]}
    assert [r[0] for r in b.execute("SELECT key FROM project")] == ["kb-thek"]
    b.close()
    import tarfile
    with tarfile.open(os.path.join(world["bundle"], "files.tar")) as tf:
        names = sorted(tf.getnames())
    assert names == sorted([f"reports/{s['a']}/{s['rid']}.html", f"files/{s['a']}/{s['fid']}",
                            f"project-files/{s['pid']}/1"])
    on_disk = json.load(open(os.path.join(world["bundle"], "manifest.json"), encoding="utf-8"))
    assert set(on_disk["files"]) == {"bundle.db", "files.tar"}
    # 물음이 남은 승인본, 사슬을 가르는 승인본은 거절한다
    rows = migrate.read_plan(world["plan"])
    rows[0]["proposal"] = "question"
    ro = migrate.connect_ro(world["pdb"])
    with pytest.raises(migrate.MigrateError, match="물음"):
        migrate.export(ro, rows, str(world["tmp"] / "b2"), dirs=world["pdirs"])
    kid = tracker.create(world["p"], "남는 자식", size="M", parent_id=s["a"])
    rows = [{"id": s["a"], "proposal": "move"}, {"id": s["b"], "proposal": "keep"},
            {"id": kid, "proposal": "keep"}]
    with pytest.raises(migrate.MigrateError, match=f"#{kid}"):
        migrate.export(ro, rows, str(world["tmp"] / "b3"), dirs=world["pdirs"])
    ro.close()


def test_import_keeps_issue_ids(world):
    s = _moved(world)
    res = _import(world)
    t = world["t"]
    assert res["moved"] == [s["a"]]
    row = tracker.get(t, s["a"])
    # 옮기는 중 표식은 팀 콘솔로 가지 않는다 — 가면 옮긴 이슈가 팀 콘솔에서도 발사를 거절한다
    assert row["title"] == "옮길 일" and row["tags"] == "edgesquare,wait:merge"
    assert tracker.get(t, s["b"]) is None
    logs = [r["text"] for r in t.execute("SELECT text FROM issue_log WHERE issue_id=? ORDER BY id", (s["a"],))]
    assert logs[0] == f"개인 콘솔 세션 2개 — 기록은 개인 콘솔 #{s['a']}"
    assert "그 뒤 로그" in logs
    reps = tracker.reports_for(t, s["a"])
    assert len(reps) == 1
    with open(os.path.join(world["tdirs"].reports, str(s["a"]), f"{reps[0]['id']}.html"), "rb") as f:
        assert f.read() == b"<html>report a</html>"
    fr = t.execute("SELECT id, name FROM issue_file WHERE issue_id=?", (s["a"],)).fetchone()
    with open(os.path.join(world["tdirs"].files, str(s["a"]), str(fr["id"])), "rb") as f:
        assert f.read() == b"attached"
    pj = t.execute("SELECT * FROM project WHERE key='kb-thek'").fetchone()
    assert [r["project_id"] for r in t.execute("SELECT project_id FROM issue_project WHERE issue_id=?",
                                               (s["a"],))] == [pj["id"]]
    assert t.execute("SELECT COUNT(*) FROM issue_milestone WHERE issue_id=?", (s["a"],)).fetchone()[0] == 1
    assert t.execute("SELECT COUNT(*) FROM project_person WHERE project_id=?", (pj["id"],)).fetchone()[0] == 1
    pf = t.execute("SELECT id FROM project_file WHERE project_id=?", (pj["id"],)).fetchone()
    with open(os.path.join(world["tdirs"].project_files, str(pj["id"]), str(pf["id"])), "rb") as f:
        assert f.read() == b"project file"
    # 세션 기록과 남길 이슈의 로그는 오지 않는다
    assert t.execute("SELECT COUNT(*) FROM issue_session").fetchone()[0] == 0
    assert t.execute("SELECT COUNT(*) FROM issue_log WHERE text='남길 이슈의 로그'").fetchone()[0] == 0


def test_import_remaps_log_ids_in_decisions(world):
    s = _moved(world)
    # 팀 DB 에 이미 로그가 있으면 옛 로그 id 가 다른 글을 가리킨다 — 새 id 로 고쳐야 한다
    tracker.create(world["t"], "팀에 먼저 있던 이슈", size="M")
    _import(world)
    t = world["t"]
    d = t.execute("SELECT * FROM issue_decision WHERE issue_id=?", (s["a"],)).fetchone()
    assert d["seq"] == 1                                  # 주소 <이슈>.<seq> 가 그대로 산다
    lg = t.execute("SELECT text FROM issue_log WHERE id=?", (d["log_id"],)).fetchone()
    assert lg["text"].startswith("[결정 필요] 어느 길?")
    m = t.execute("SELECT new_id FROM migrate_map WHERE kind='log' AND old_id=?", (s["lid"],)).fetchone()
    assert m["new_id"] == d["log_id"]


def test_import_maps_me_and_user(world):
    s = _moved(world)
    _import(world)
    t = world["t"]
    row = tracker.get(t, s["a"])
    assert row["owner"] == "me" and row["owner_user"] == world["me"]
    assert row["created_by"] == world["me"]
    assert row["requester"] == "외부 김대리"              # 원래 글은 외부 요청자 메모로 남는다
    d = t.execute("SELECT answered_by, answered_user FROM issue_decision WHERE issue_id=?", (s["a"],)).fetchone()
    assert d["answered_by"] == "user" and d["answered_user"] == world["me"]
    # 없는 사람으로는 넣지 않는다
    with pytest.raises(migrate.MigrateError, match="bob"):
        migrate.import_bundle(t, world["bundle"], "bob", dirs=world["tdirs"])


def test_import_closed_dep_removed_with_log(world):
    s = _moved(world)
    _import(world)
    t = world["t"]
    assert t.execute("SELECT COUNT(*) FROM issue_dep WHERE issue_id=?", (s["a"],)).fetchone()[0] == 0
    logs = [r[0] for r in t.execute("SELECT text FROM issue_log WHERE issue_id=?", (s["a"],))]
    assert any(f"선행 #{s['c']}" in x and "지웠다" in x for x in logs), logs


def test_import_twice_is_noop(world):
    s = _moved(world)
    _import(world)
    t = world["t"]
    before = {tb: t.execute(f"SELECT COUNT(*) FROM {tb}").fetchone()[0]
              for tb in ("issue", "issue_log", "issue_decision", "issue_report", "issue_file", "project",
                         "migrate_map")}
    res = _import(world)
    assert res["noop"] is True
    after = {tb: t.execute(f"SELECT COUNT(*) FROM {tb}").fetchone()[0] for tb in before}
    assert after == before
    assert len(os.listdir(os.path.join(world["tdirs"].reports, str(s["a"])))) == 1


def test_import_rolls_back_on_error(world, monkeypatch):
    s = _moved(world)
    real = migrate._write_file
    calls = []

    def boom(path, data):
        calls.append(path)
        if len(calls) == 2:
            raise OSError("디스크가 찼다")
        return real(path, data)
    monkeypatch.setattr(migrate, "_write_file", boom)
    with pytest.raises(OSError):
        _import(world)
    t = world["t"]
    assert tracker.get(t, s["a"]) is None
    for tb in ("issue_log", "issue_decision", "issue_report", "issue_file", "project", "issue_project"):
        assert t.execute(f"SELECT COUNT(*) FROM {tb}").fetchone()[0] == 0, tb
    assert not _has_map(t)                              # 대응표도 트랜잭션 안에서 만들어 함께 되감긴다
    assert tracker._next_issue_seq(t) == 1
    for d in world["tdirs"]:
        assert not any(files for _r, _d, files in os.walk(d)), d
    # 고친 뒤 다시 치면 들어간다
    monkeypatch.setattr(migrate, "_write_file", real)
    assert _import(world)["moved"] == [s["a"]]


def test_import_dry_run_changes_nothing(world):
    s = _moved(world)
    t = world["t"]
    res = migrate.import_bundle(t, world["bundle"], "alice", dirs=world["tdirs"], dry_run=True)
    assert res["dry_run"] is True and res["moved"] == [s["a"]]
    assert tracker.get(t, s["a"]) is None
    assert not _has_map(t)                              # 대응표도 만들지 않는다(리뷰 A9 M1)
    assert tracker._next_issue_seq(t) == 1
    assert not any(os.path.exists(d) for d in world["tdirs"])
    assert _import(world)["moved"] == [s["a"]]          # 해 본 뒤에도 진짜 넣기는 그대로 된다


def test_import_refuses_existing_id(world):
    s = _moved(world)
    t = world["t"]
    while tracker.create(t, "리허설 잔재", size="M") < s["a"]:
        pass
    before = t.execute("SELECT COUNT(*) FROM issue").fetchone()[0]
    with pytest.raises(migrate.MigrateError, match=f"#{s['a']}"):
        _import(world)
    assert tracker.get(t, s["a"])["title"] == "리허설 잔재"   # 덮어쓰지 않는다
    assert t.execute("SELECT COUNT(*) FROM issue").fetchone()[0] == before
    assert not _has_map(t)
    assert t.execute("SELECT COUNT(*) FROM issue_log WHERE text LIKE '개인 콘솔 세션%'").fetchone()[0] == 0


def test_import_refuses_tampered_bundle(world):
    _moved(world)
    with open(os.path.join(world["bundle"], "files.tar"), "ab") as f:
        f.write(b"x")
    with pytest.raises(migrate.MigrateError, match="sha256"):
        _import(world)


def test_old_report_id_redirects(world, monkeypatch):
    s = _moved(world)
    # 팀 콘솔은 기본 DB 자리(시험 tmp)의 DB 를 연다 — 그 DB 로 넣는다
    t = tracker.connect()
    people.add(t, "alice", role="admin")
    monkeypatch.setattr(issue_report, "REPORTS_DIR", world["tdirs"].reports)
    migrate.import_bundle(t, world["bundle"], "alice", dirs=world["tdirs"])
    new = tracker.reports_for(t, s["a"])[0]["id"]
    t.close()
    assert new != s["rid"]                                   # 남길 이슈의 리포트가 앞 번호를 썼다
    with LiveConsole() as c:
        code, loc, _body = c.get_raw(f"/issues/{s['a']}/report/{s['rid'] + 100}")
        assert code == 404                                   # 대응 없는 번호는 그대로 404
        code, loc, _body = c.get_raw(f"/issues/{s['a']}/report/{s['rid']}")
        assert code == 302 and loc.endswith(f"/issues/{s['a']}/report/{new}"), (code, loc)
        code, loc, _body = c.get_raw(f"/issues/{s['a']}/report/{s['rid']}?dl=1")
        assert code == 302 and loc.endswith(f"/issues/{s['a']}/report/{new}?dl=1"), (code, loc)
        code, body = c.get(f"/issues/{s['a']}/report/{new}")
        assert code == 200 and "report a" in body


def test_old_report_redirect_lookup(world):
    """대응표가 없는 DB(개인 콘솔)는 그대로 None, 남의 이슈로는 넘기지 않는다."""
    t = world["t"]
    assert migrate.mapped_report(t, 1, 5) is None
    s = _moved(world)
    _import(world)
    new = tracker.reports_for(t, s["a"])[0]["id"]
    t.execute("UPDATE migrate_map SET old_id=777 WHERE kind='report'")
    t.commit()
    assert migrate.mapped_report(t, s["a"], 777) == new
    assert migrate.mapped_report(t, s["a"] + 1, 777) is None


def test_next_team_issue_after_max(world):
    s = _moved(world)
    _import(world)
    assert tracker.create(world["t"], "팀 콘솔 첫 새 이슈", size="M") == s["last"] + 1


def test_export_max_stays_below_personal_space(world):
    """seal → undo → 다시 묶기(spec 4.6): 개인 DB 다음 번호는 20001 에 머물고 개인 콘솔 새 이슈가 그 위에 생긴다.
    그래도 그날 최댓값은 개인 콘솔 번호대 아래에서 잰다(리뷰 I2) — 팀 콘솔 다음 번호가 상한을 넘지 않는다."""
    s = _personal(world)
    p = world["p"]
    idea = tracker.create(p, "조각도 번호를 먹는다", kind="idea")   # 개인 DB 의 마지막 번호는 조각이다
    assert idea == s["last"] + 1
    tracker.bump_next_issue_id(p, migrate.PERSONAL_FIRST_ID)
    assert tracker.create(p, "되돌린 뒤 개인 콘솔 새 이슈", size="M", tags="console") == migrate.PERSONAL_FIRST_ID
    _approve(world, {s["a"]})
    man = _export(world)
    assert man["max_issue_id"] == idea
    _import(world)
    assert tracker.create(world["t"], "팀 콘솔 첫 새 이슈", size="M") == idea + 1


def test_export_after_bump_without_new_issue_is_accepted(world):
    """seal → undo 뒤 개인 콘솔에 새 이슈 없이 다시 묶기(spec 4.6 첫 착지 전 되돌리기·리허설 두 번): bump 가 둔
    `sqlite_sequence` 20000 은 「다음 번호 = 개인 번호대 시작」이라 그날 최댓값에 세지 않는다 — import 가 받고,
    팀 콘솔 첫 새 이슈는 옮기지 않은 마지막 번호 + 1 이다."""
    s = _personal(world)
    p = world["p"]
    tracker.bump_next_issue_id(p, migrate.PERSONAL_FIRST_ID)
    assert tracker._next_issue_seq(p) == migrate.PERSONAL_FIRST_ID
    _approve(world, {s["a"]})
    man = _export(world)
    assert man["max_issue_id"] == s["last"]
    _import(world)
    assert tracker.create(world["t"], "팀 콘솔 첫 새 이슈", size="M") == s["last"] + 1


def test_import_refuses_past_ceiling(world, monkeypatch):
    """넣은 뒤 팀 콘솔 다음 번호가 상한(`[issue] id_ceiling`, 없으면 20000)을 넘으면 아무것도 쓰기 전에 거절한다 —
    넣으면 팀 콘솔이 새 이슈를 하나도 못 만들고 번호는 내려가지 않는다."""
    s = _personal(world)
    p, t = world["p"], world["t"]
    tracker.bump_next_issue_id(p, migrate.PERSONAL_FIRST_ID)
    late = tracker.create(p, "되돌린 뒤 생긴 업무 이슈", size="M", tags="edgesquare")
    assert late == migrate.PERSONAL_FIRST_ID
    _approve(world, {s["a"], late})
    man = _export(world)
    assert man["max_issue_id"] == late                  # 옮길 번호가 상한 위면 최댓값에 그대로 실린다
    with pytest.raises(migrate.MigrateError, match="상한 20000"):
        _import(world)
    assert tracker.get(t, s["a"]) is None and not _has_map(t)
    assert tracker._next_issue_seq(t) == 1
    assert not any(os.path.exists(d) for d in world["tdirs"])
    # 상한은 팀 사이트 설정에서 읽는다 — 최댓값 다음 번호가 상한 위면 거절, 같으면 받는다
    import shutil
    shutil.rmtree(world["bundle"])
    _approve(world, {s["a"]})
    _site(world, monkeypatch, f"[issue]\nid_ceiling = {s['last']}\n")
    assert _export(world)["max_issue_id"] == s["last"]
    with pytest.raises(migrate.MigrateError, match=f"#{s['last'] + 1}"):
        _import(world)
    assert not _has_map(t)
    _site(world, monkeypatch, f"[issue]\nid_ceiling = {s['last'] + 1}\n")
    assert _import(world)["moved"] == [s["a"]]


def test_first_log_links_personal_console(world, monkeypatch):
    """개인 사이트 설정에 콘솔 주소(`[console] url`)가 있으면 export 가 묶음에 적고, import 가 첫 로그 줄에 그 이슈의
    개인 콘솔 주소를 붙인다(spec 4.1 「한 줄과 링크」). 팀 층은 개인 주소를 따로 들고 있지 않다 — 묶음에서만 온다."""
    _site(world, monkeypatch, '[console]\nurl = "https://192.0.2.8:8097/"\n')
    s = _moved(world)
    man = json.load(open(os.path.join(world["bundle"], "manifest.json"), encoding="utf-8"))
    assert man["console_url"] == "https://192.0.2.8:8097"
    _site(world, monkeypatch, "")                       # 팀 쪽 설정에는 개인 주소가 없다
    _import(world)
    first = world["t"].execute("SELECT text FROM issue_log WHERE issue_id=? ORDER BY id LIMIT 1",
                               (s["a"],)).fetchone()[0]
    assert first == (f"개인 콘솔 세션 2개 — 기록은 개인 콘솔 #{s['a']}: "
                     f"https://192.0.2.8:8097/issues/{s['a']}")


def test_first_log_plain_without_console_url(world):
    """개인 사이트에 콘솔 주소가 없으면 묶음에 칸이 없고 첫 로그는 링크 없는 한 줄이다."""
    s = _moved(world)
    man = json.load(open(os.path.join(world["bundle"], "manifest.json"), encoding="utf-8"))
    assert "console_url" not in man
    _import(world)
    first = world["t"].execute("SELECT text FROM issue_log WHERE issue_id=? ORDER BY id LIMIT 1",
                               (s["a"],)).fetchone()[0]
    assert first == f"개인 콘솔 세션 2개 — 기록은 개인 콘솔 #{s['a']}"


def test_import_refuses_bad_console_url(world):
    """묶음의 주소 칸이 http(s) 주소 꼴이 아니면 넣지 않는다 — 로그 글에 무엇이든 실리는 길을 막는다."""
    s = _moved(world)
    mpath = os.path.join(world["bundle"], "manifest.json")
    man = json.load(open(mpath, encoding="utf-8"))
    man["console_url"] = "javascript:alert(1)"
    with open(mpath, "w", encoding="utf-8") as f:
        json.dump(man, f)
    with pytest.raises(migrate.MigrateError, match="console_url"):
        _import(world)
    assert tracker.get(world["t"], s["a"]) is None


def test_cli_export_import(world):
    s = _personal(world)
    _approve(world, {s["a"]})
    env = dict(os.environ, WATCHDOG_TRACKER_DB=world["pdb"], WATCHDOG_REPORTS_DIR=world["pdirs"].reports,
               WATCHDOG_FILES_DIR=world["pdirs"].files, WATCHDOG_PROJECT_FILES_DIR=world["pdirs"].project_files)
    run = [sys.executable, os.path.join(WD, "bin", "migrate")]
    p = subprocess.run(run + ["export", "--plan", world["plan"], "--out", world["bundle"]],
                       capture_output=True, text=True, env=env, timeout=60)
    assert p.returncode == 0, p.stderr
    assert "1건" in p.stdout
    env.update(WATCHDOG_TRACKER_DB=world["tdb"], WATCHDOG_REPORTS_DIR=world["tdirs"].reports,
               WATCHDOG_FILES_DIR=world["tdirs"].files, WATCHDOG_PROJECT_FILES_DIR=world["tdirs"].project_files)
    p = subprocess.run(run + ["import", world["bundle"], "--me", "alice", "--dry-run"],
                       capture_output=True, text=True, env=env, timeout=60)
    assert p.returncode == 0 and "--dry-run" in p.stdout, (p.stdout, p.stderr)
    assert tracker.get(world["t"], s["a"]) is None
    p = subprocess.run(run + ["import", world["bundle"], "--me", "alice"],
                       capture_output=True, text=True, env=env, timeout=60)
    assert p.returncode == 0, p.stderr
    assert tracker.get(world["t"], s["a"])["title"] == "옮길 일"
    p = subprocess.run(run + ["import", world["bundle"], "--me", "alice"],
                       capture_output=True, text=True, env=env, timeout=60)
    assert p.returncode == 0 and "이미 넣었다" in p.stdout, (p.stdout, p.stderr)
