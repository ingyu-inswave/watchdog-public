"""리포트 시안 묶음(이슈 #1216) — 잡이 지워져도 리포트 링크로 시안이 열린다.

리포트 「라이브 확인」의 시안 링크가 잡 임시 폴더의 `http.server` 였던 탓에 잡과 함께 죽었다.
이 그물은 세 자리를 지나가며 잰다: CLI(`bin/issue-report --assets`)가 묶음을 실어 보내고,
콘솔이 리포트 옆에 보관하고, 열람 때 `bundle:` 링크가 그 보관본 주소로 바뀌어 열린다.
원본 폴더를 지운 뒤에도 열리는지가 요점이다.
"""
import os
import runpy
import shutil
import sqlite3
import subprocess
import sys
import urllib.error
import urllib.parse
import urllib.request

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import pytest

import auth
import codeview
import console
import issue_report
import issue_report_view
import tracker
from helpers import LiveConsole

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
BIN = os.path.join(ROOT, "bin")
DIFF_REPORT = os.path.join(ROOT, "diff-report", "diff_report.py")
REPORT = (b'<!doctype html><html><head><meta name="generator" content="diff-report"></head>'
          b'<body><a href="bundle:proto.html">proto.html</a></body></html>')


@pytest.fixture
def conn():
    c = tracker.connect()
    yield c
    c.close()


def _fetch(url):
    """(status, headers, 본문 바이트). 4xx 도 예외 없이."""
    try:
        with urllib.request.urlopen(url, timeout=10) as r:
            return r.status, r.headers, r.read()
    except urllib.error.HTTPError as e:
        return e.code, e.headers, e.read()


def _bundle(tmp_path):
    d = tmp_path / "sian"
    (d / "img").mkdir(parents=True)
    (d / "proto.html").write_text('<html><link rel="stylesheet" href="s.css">시안</html>',
                                  encoding="utf-8")
    (d / "s.css").write_text("body{color:red}", encoding="utf-8")
    (d / "img" / "a b.svg").write_text("<svg xmlns='http://www.w3.org/2000/svg'/>",
                                       encoding="utf-8")
    return d


def _upload_cli(monkeypatch, live, iid, report_path, *extra):
    """bin/issue-report 를 그대로 돌린다 → (종료 사유, stdout 줄)."""
    monkeypatch.setenv("WATCHDOG_OPS", live.base)
    monkeypatch.setenv("WATCHDOG_TOKEN", "t0ken")
    monkeypatch.setattr(auth, "_shared_token", lambda: "t0ken")
    monkeypatch.setattr(sys, "argv", ["issue-report", str(iid), str(report_path), "1차", *extra])
    out = []
    monkeypatch.setattr("builtins.print", lambda *a, **k: out.append(" ".join(map(str, a))))
    try:
        runpy.run_path(os.path.join(BIN, "issue-report"), run_name="__main__")
    except SystemExit as e:
        return str(e.code), out
    return None, out


# ── 사용자 경로: 올리고, 원본을 지우고, 리포트 링크로 연다 ─────────────────────

def test_bundle_survives_source_deletion_and_opens_from_report_link(
        conn, tmp_path, monkeypatch):
    iid = tracker.create(conn, "시안 이슈", size="M")
    src = _bundle(tmp_path)
    rp = tmp_path / "report.html"
    rp.write_bytes(REPORT)
    with LiveConsole() as live:
        err, out = _upload_cli(monkeypatch, live, iid, rp, "--assets", str(src))
        assert err is None, err
        report_url = out[0]
        assert report_url.endswith(f"/issues/{iid}/report/1")
        shutil.rmtree(src)                       # 잡이 지워졌다
        st, _h, body = _fetch(live.base + urllib.parse.urlparse(report_url).path)
        assert st == 200
        href = f"/issues/{iid}/report/1/a/proto.html"
        assert f'href="{href}"'.encode() in body          # bundle: 가 보관본 주소로 바뀌었다
        st, h, body = _fetch(live.base + href)
        assert st == 200 and "시안".encode() in body
        assert h["Content-Type"].startswith("text/html")
        assert h["Content-Security-Policy"] == codeview.PREVIEW_CSP
        assert "allow-same-origin" not in h["Content-Security-Policy"]
        assert h["X-Content-Type-Options"] == "nosniff"
        # 문서가 부르는 상대 리소스도 같은 자리에서 열린다(percent-encode 된 이름 포함).
        assert _fetch(live.base + f"/issues/{iid}/report/1/a/s.css")[0] == 200
        assert _fetch(live.base + f"/issues/{iid}/report/1/a/img/a%20b.svg")[0] == 200


def test_cli_refuses_bundle_link_without_assets(conn, tmp_path, monkeypatch):
    """묶음 없이 `bundle:` 링크를 든 리포트를 올리면 처음부터 죽은 링크다 — 보내기 전에 거절."""
    iid = tracker.create(conn, "이슈", size="M")
    rp = tmp_path / "report.html"
    rp.write_bytes(REPORT)
    with LiveConsole() as live:
        err, _ = _upload_cli(monkeypatch, live, iid, rp)
    assert err and "--assets" in err
    assert tracker.reports_for(conn, iid) == []


def test_cli_refuses_link_missing_from_bundle(conn, tmp_path, monkeypatch):
    iid = tracker.create(conn, "이슈", size="M")
    src = _bundle(tmp_path)
    (src / "proto.html").unlink()
    rp = tmp_path / "report.html"
    rp.write_bytes(REPORT)
    with LiveConsole() as live:
        err, _ = _upload_cli(monkeypatch, live, iid, rp, "--assets", str(src))
    assert err and "proto.html" in err
    assert tracker.reports_for(conn, iid) == []


# ── 서버 쪽 가둠: CLI 를 건너뛴 본문도 같은 규칙에 걸린다 ──────────────────────

def test_server_refuses_bundle_link_without_bundle(conn):
    iid = tracker.create(conn, "이슈", size="M")
    code, text = issue_report_view.handle_upload(iid, "t", REPORT)
    assert code == 400 and "proto.html" in text
    assert tracker.reports_for(conn, iid) == []


def _tar_with(names):
    import io
    import tarfile
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w") as tf:
        for name, data, kind in names:
            ti = tarfile.TarInfo(name)
            if kind == "sym":
                ti.type, ti.linkname = tarfile.SYMTYPE, "/etc/passwd"
            else:
                ti.size = len(data)
            tf.addfile(ti, io.BytesIO(data) if kind != "sym" else None)
    return buf.getvalue()


@pytest.mark.parametrize("member", [
    ("a/../escape.html", b"x", "reg"),
    ("a//etc/passwd.html", b"x", "reg"),
    ("a/x.html", b"", "sym"),
    ("a/tool.sh", b"x", "reg"),          # 타입 표 밖
    ("other.html", b"x", "reg"),         # report.html·a/ 밖
])
def test_server_refuses_unsafe_tar_members(conn, member):
    iid = tracker.create(conn, "이슈", size="M")
    body = _tar_with([("report.html", b"<html></html>", "reg"), member])
    code, _text = issue_report_view.handle_upload(iid, "t", body, issue_report.TAR_CTYPE)
    assert code == 400
    assert tracker.reports_for(conn, iid) == []
    assert not os.path.exists(issue_report._dir(iid)) or os.listdir(issue_report._dir(iid)) == []


def test_bundle_size_cap(conn, monkeypatch):
    monkeypatch.setattr(issue_report, "MAX_BUNDLE_BYTES", 10)
    iid = tracker.create(conn, "이슈", size="M")
    body = issue_report.pack_upload(b"<html></html>", {"a.html": b"x" * 11})
    code, text = issue_report_view.handle_upload(iid, "t", body, issue_report.TAR_CTYPE)
    assert code == 400 and "상한" in text


def test_read_asset_is_scoped_to_issue_and_confined(conn, tmp_path):
    a = tracker.create(conn, "A", size="M")
    b = tracker.create(conn, "B", size="M")
    rid = issue_report.save_with_bundle(conn, a, "t", b"<html></html>", {"p.html": b"ok"})
    assert issue_report.read_asset(conn, a, rid, "p.html")[0] == b"ok"
    assert issue_report.read_asset(conn, b, rid, "p.html") is None     # 남의 이슈 번호로는 못 연다
    # 경계는 두 겹이다(행 조회 + 이슈별 디렉터리). 디렉터리 겹만으로 초록이 되지 않게 B 자리에도
    # 같은 rid 의 묶음을 심어 행 조회 겹을 따로 잰다(test_issue_report 의 같은 함정).
    os.makedirs(issue_report.bundle_dir(b, rid))
    with open(os.path.join(issue_report.bundle_dir(b, rid), "p.html"), "wb") as f:
        f.write(b"planted")
    assert issue_report.read_asset(conn, b, rid, "p.html") is None
    # 묶음 안에 심은 심링크가 밖을 가리키면 낸다고 끝나지 않는다(realpath 가둠).
    secret = tmp_path / "secret.html"
    secret.write_bytes(b"token")
    os.symlink(secret, os.path.join(issue_report.bundle_dir(a, rid), "leak.html"))
    assert issue_report.read_asset(conn, a, rid, "leak.html") is None
    assert issue_report.read_asset(conn, a, rid, "../1.html") is None


def test_delete_removes_bundle(conn):
    iid = tracker.create(conn, "이슈", size="M")
    rid = issue_report.save_with_bundle(conn, iid, "t", b"<html></html>", {"p.html": b"ok"})
    assert os.path.isdir(issue_report.bundle_dir(iid, rid))
    assert issue_report.delete(conn, iid, rid)
    assert not os.path.exists(issue_report.bundle_dir(iid, rid))


def test_bundle_write_failure_rolls_back_report(conn, monkeypatch):
    """묶음 쓰기가 깨지면 리포트도 남기지 않는다 — 죽은 링크를 든 리포트가 성공으로 남지 않게."""
    iid = tracker.create(conn, "이슈", size="M")

    def boom(*a, **k):
        raise OSError("disk full")

    monkeypatch.setattr(issue_report, "_write_bundle", boom)
    with pytest.raises(OSError):
        issue_report.save_with_bundle(conn, iid, "t", b"<html></html>", {"p.html": b"ok"})
    assert tracker.reports_for(conn, iid) == []


def test_plain_upload_keeps_report_limit(conn):
    """라우트 문턱은 묶음 몫까지 넉넉하지만 평문 리포트 상한은 그대로다(리뷰 Critical)."""
    iid = tracker.create(conn, "이슈", size="M")
    code, _ = issue_report_view.handle_upload(iid, "t", b"x" * (issue_report.MAX_REPORT_BYTES + 1))
    assert code == 413
    assert tracker.reports_for(conn, iid) == []


def test_file_dir_name_clash_is_400(conn):
    iid = tracker.create(conn, "이슈", size="M")
    body = _tar_with([("report.html", b"<html></html>", "reg"), ("a/x.html", b"1", "reg"),
                      ("a/x.html/y.css", b"2", "reg")])
    code, _ = issue_report_view.handle_upload(iid, "t", body, issue_report.TAR_CTYPE)
    assert code == 400


def test_asset_route_sits_before_file_route_live(conn):
    """묶음 안 경로에 `file/` 가 끼어도 첨부 갈래가 먼저 집지 않는다 — 라우트를 지나가며 잰다."""
    iid = tracker.create(conn, "이슈", size="M")
    rid = issue_report.save_with_bundle(conn, iid, "t", b"<html></html>",
                                        {"file/x.html": b"in-bundle"})
    with LiveConsole() as live:
        st, _h, body = _fetch(live.base + f"/issues/{iid}/report/{rid}/a/file/x.html")
    assert st == 200 and body.endswith(b"in-bundle")      # 앞에 저장소 대역이 붙는다(이슈 #20827)


def test_rewrite_keeps_console_prefix(monkeypatch):
    """팀 콘솔처럼 접두(`/watchdog`)가 있으면 묶음 주소에도 붙는다."""
    import ui
    monkeypatch.setattr(ui, "base", lambda: "/watchdog")
    out = issue_report_view.with_bundle_links(3, 5, b'<a href="bundle:a b/&amp;x.html">')
    assert out == b'<a href="/watchdog/issues/3/report/5/a/a%20b/%26x.html">'


def test_asset_route_sits_before_file_route():
    """묶음 안 경로에 `file/` 가 끼어도 첨부 갈래가 먼저 집지 않는다."""
    assert console.parse_report_asset_path("/issues/3/report/7/a/file/x.png") == (3, 7, "file/x.png")
    assert console.parse_report_asset_path("/issues/3/report/7") == (None, None, "")
    assert console.parse_report_path("/issues/3/report/7/a/x.html") == (None, None, "")


def test_backup_covers_bundles():
    """묶음은 `reports/` 트리 안에 있어 백업이 따로 등록할 것이 없다(이슈 #1216 1항)."""
    import state_backup
    trees = {n: p for k, n, p, _t in state_backup._core_sources() if k == "tree"}
    assert os.path.commonpath([trees["reports"], issue_report.bundle_dir(1, 1)]) == trees["reports"]


# ── diff-report: 묶음 표기와 보관본 문구 ─────────────────────────────────────

def _diff_report(tmp_path, *live):
    repo = tmp_path / "repo"
    repo.mkdir()
    git = ["git", "-C", str(repo), "-c", "user.name=t", "-c", "user.email=t@t"]
    subprocess.run(git[:3] + ["init", "-q"], check=True)
    for i in range(2):
        (repo / "f.txt").write_text(str(i))
        subprocess.run(git + ["add", "f.txt"], check=True)
        subprocess.run(git + ["commit", "-qm", f"c{i}"], check=True)
    out = tmp_path / "r.html"
    p = subprocess.run([sys.executable, DIFF_REPORT, "--repo", str(repo), "--range", "HEAD~1..HEAD",
                        "--out", str(out), "--title", "t", "--no-session",
                        *[a for v in live for a in ("--live", v)]],
                       capture_output=True, text=True)
    return p, (out.read_text(encoding="utf-8") if out.exists() else "")


def test_diff_report_bundle_row_says_kept_copy(tmp_path):
    p, html = _diff_report(tmp_path, "시안=bundle:proto.html")
    assert p.returncode == 0, p.stderr
    assert 'href="bundle:proto.html"' in html
    assert "보관본" in html
    assert "열람 시점" not in html
    assert issue_report.bundle_links(html.encode()) == ["proto.html"]


def test_diff_report_mixed_live_keeps_warning(tmp_path):
    p, html = _diff_report(tmp_path, "시안=bundle:proto.html", "슬롯=http://h:8182/esq/")
    assert p.returncode == 0, p.stderr
    assert "열람 시점" in html and "보관본" in html


@pytest.mark.parametrize("bad", ["bundle:", "bundle:../x.html", "bundle:/etc/x.html",
                                 "bundle:a//b.html"])
def test_diff_report_refuses_bad_bundle_path(tmp_path, bad):
    p, _ = _diff_report(tmp_path, f"시안={bad}")
    assert p.returncode != 0 and "묶음 경로" in p.stderr


# ── 요건 리포트 관문(요건 줄 9단계, 이슈 #1556) ────────────────────────────────────
# 요건에 속한 이슈의 리포트는 받는 사람 점검 결과(`requirement.CHECK_FILE`)와 커밋을 함께 싣거나, 보이는 변화가
# 없다는 이유를 적어야 올라간다. 요건에 안 속한 이슈는 지금과 똑같이 통과한다.
import json  # noqa: E402

import issue_file  # noqa: E402
import requirement  # noqa: E402

PLAIN = b"<html><body>r</body></html>"
GOOD_CHECK = json.dumps({"questions": [{"text": "화면이 바뀌었나", "kind": "기능", "evidence": "1:02"}]},
                        ensure_ascii=False).encode("utf-8")


def _req_pair(conn):
    r = tracker.create(conn, "요건", size="M", is_req=1)
    c = tracker.create(conn, "달린 이슈", size="M", req_id=r)
    return r, c


def _with_check(check=GOOD_CHECK):
    return issue_report.pack_upload(PLAIN, {requirement.CHECK_FILE: check})


def test_unattached_issue_passes_as_before(conn):
    iid = tracker.create(conn, "이슈", size="M")
    code, text = issue_report_view.handle_upload(iid, "t", PLAIN)
    assert code == 200, text
    [rep] = tracker.reports_for(conn, iid)
    assert rep["commit_sha"] == "" and rep["no_change_reason"] == ""


def test_gate_rejects_attached_without_result(conn):
    _r, c = _req_pair(conn)
    code, text = issue_report_view.handle_upload(c, "t", PLAIN)
    assert code == 400
    assert "--no-visible-change" in text and "--commit" in text and "req-check record" in text
    assert tracker.reports_for(conn, c) == []


@pytest.mark.parametrize("check", [b"{broken", b'{"questions": []}'])
def test_gate_rejects_broken_result(conn, check):
    _r, c = _req_pair(conn)
    code, text = issue_report_view.handle_upload(c, "t", _with_check(check), issue_report.TAR_CTYPE,
                                            commit="abc1234")
    assert code == 400 and requirement.CHECK_FILE in text
    assert tracker.reports_for(conn, c) == []


def test_gate_rejects_blank_reason(conn):
    _r, c = _req_pair(conn)
    code, _text = issue_report_view.handle_upload(c, "t", PLAIN, no_change="   ")
    assert code == 400
    assert tracker.reports_for(conn, c) == []


@pytest.mark.parametrize("commit", ["", "abc12", "ABC1234", "abc1234 ", "g" * 7, "a" * 41])
def test_gate_rejects_result_without_commit(conn, commit):
    _r, c = _req_pair(conn)
    code, text = issue_report_view.handle_upload(c, "t", _with_check(), issue_report.TAR_CTYPE, commit=commit)
    assert code == 400 and "--commit" in text
    assert tracker.reports_for(conn, c) == []


def test_gate_accepts_result_with_commit(conn):
    _r, c = _req_pair(conn)
    code, text = issue_report_view.handle_upload(c, "t", _with_check(), issue_report.TAR_CTYPE,
                                            commit="0123456789abcdef0123456789abcdef01234567")
    assert code == 200, text
    [rep] = tracker.reports_for(conn, c)
    assert rep["commit_sha"] == "0123456789abcdef0123456789abcdef01234567"
    assert rep["no_change_reason"] == ""
    # 점검 결과는 묶음 뿌리에 그대로 남는다 — 나중에 사람이 연다.
    got = issue_report.read_asset(conn, c, rep["id"], requirement.CHECK_FILE)
    assert got is not None and got[0] == GOOD_CHECK


def test_gate_accepts_reason_and_logs(conn):
    _r, c = _req_pair(conn)
    code, text = issue_report_view.handle_upload(c, "t", PLAIN, no_change="  설정 문서만 고쳤다 ")
    assert code == 200, text
    [rep] = tracker.reports_for(conn, c)
    assert rep["no_change_reason"] == "설정 문서만 고쳤다" and rep["commit_sha"] == ""
    logs = [r["text"] for r in conn.execute("SELECT text FROM issue_log WHERE issue_id=?", (c,))]
    assert "[점검 생략] 설정 문서만 고쳤다" in logs


def test_gate_reason_log_failure_keeps_200_and_one_report(conn, monkeypatch, capsys):
    """리포트가 저장된 뒤 `[점검 생략]` 로그가 실패해도 200 이다 — 500 이면 재시도가 리포트를 둘로 만든다(최종 리뷰 I-4)."""
    _r, c = _req_pair(conn)

    def boom(*_a, **_k):
        raise sqlite3.OperationalError("database is locked")
    monkeypatch.setattr(tracker, "add_log", boom)
    code, text = issue_report_view.handle_upload(c, "t", PLAIN, no_change="문서만")
    assert code == 200 and f"/issues/{c}/report/" in text, text
    assert len(tracker.reports_for(conn, c)) == 1
    assert "[점검 생략] 로그 실패" in capsys.readouterr().err


def test_requirement_itself_is_gated(conn):
    r, _c = _req_pair(conn)
    code, _text = issue_report_view.handle_upload(r, "t", PLAIN)
    assert code == 400
    assert tracker.reports_for(conn, r) == []
    code, _text = issue_report_view.handle_upload(r, "t", _with_check(), issue_report.TAR_CTYPE, commit="abc1234")
    assert code == 200


def test_last_commit_across_attached_issues(conn):
    r, c = _req_pair(conn)
    c2 = tracker.create(conn, "둘째 달린 이슈", size="M", req_id=r)
    other_r = tracker.create(conn, "다른 요건", size="M", is_req=1)
    assert requirement.last_commit(conn, r) == ""
    assert issue_report_view.handle_upload(c, "t", _with_check(), issue_report.TAR_CTYPE, commit="aaaaaaa")[0] == 200
    assert issue_report_view.handle_upload(r, "t", _with_check(), issue_report.TAR_CTYPE, commit="bbbbbbb")[0] == 200
    assert issue_report_view.handle_upload(c2, "t", PLAIN, no_change="문서만")[0] == 200      # 커밋 빈 리포트는 안 센다
    assert issue_report_view.handle_upload(other_r, "t", _with_check(), issue_report.TAR_CTYPE,
                                      commit="ccccccc")[0] == 200                     # 남의 요건
    assert requirement.last_commit(conn, r) == "bbbbbbb"
    assert issue_report_view.handle_upload(c2, "t", _with_check(), issue_report.TAR_CTYPE, commit="ddddddd")[0] == 200
    assert requirement.last_commit(conn, r) == "ddddddd"
    assert requirement.context(conn, c)["last_commit"] == "ddddddd"
    assert requirement.last_commit(conn, other_r) == "ccccccc"


def test_refusal_within_300_chars(conn):
    _r, c = _req_pair(conn)
    long_kind = json.dumps({"questions": [{"text": "q", "kind": "가" * 500, "evidence": "e"}]},
                           ensure_ascii=False).encode("utf-8")
    cases = [((PLAIN,), {}),
             ((_with_check(long_kind), issue_report.TAR_CTYPE), {"commit": "abc1234"}),
             ((_with_check(), issue_report.TAR_CTYPE), {"commit": "z" * 5000}),
             ((PLAIN,), {"no_change": " \t "})]
    for args, kw in cases:
        code, text = issue_report_view.handle_upload(c, "t", *args, **kw)
        assert code == 400 and len(text) <= 300 and "\n" not in text, (len(text), text)
        assert "--no-visible-change" in text and "--commit" in text



# 점검 기록(이슈 #1975)이 있으면 묶음 점검 없이 커밋만으로 지난다. 기록을 지우면 다시 거절한다.
def _record(conn, iid):
    return issue_file.save(conn, iid, requirement.CHECK_FILE, GOOD_CHECK, note=requirement.CHECK_NOTE_BEFORE)


def test_gate_passes_commit_after_recorded_check(conn):
    _r, c = _req_pair(conn)
    _record(conn, c)
    code, text = issue_report_view.handle_upload(c, "t", PLAIN, commit="abc1234")
    assert code == 200, text
    [rep] = tracker.reports_for(conn, c)
    assert rep["commit_sha"] == "abc1234" and rep["no_change_reason"] == ""
    code, text = issue_report_view.handle_upload(c, "t", PLAIN)
    assert code == 400 and "--commit" in text and "req-check record" not in text


def test_gate_refuses_again_after_record_deleted(conn):
    _r, c = _req_pair(conn)
    issue_file.delete(conn, c, _record(conn, c))
    code, text = issue_report_view.handle_upload(c, "t", PLAIN, commit="abc1234")
    assert code == 400 and "req-check record" in text
    assert tracker.reports_for(conn, c) == []


def test_gate_refusal_names_record_before_skip(conn):
    _r, c = _req_pair(conn)
    _code, text = issue_report_view.handle_upload(c, "t", PLAIN)
    assert text.index("req-check record") < text.index("--no-visible-change")

def test_cli_passes_commit_and_reason(conn, tmp_path, monkeypatch):
    _r, c = _req_pair(conn)
    tool = (b'<!doctype html><html><head><meta name="generator" content="diff-report"></head>'
            b'<body>r</body></html>')
    rp = tmp_path / "report.html"
    rp.write_bytes(tool)
    d = tmp_path / "check"
    d.mkdir()
    (d / requirement.CHECK_FILE).write_bytes(GOOD_CHECK)
    # --commit 은 저장소에 있어야 하고 짧게 줘도 40자로 저장된다(이슈 #1822) — 다음 회차 비교 기준이 그 값이다
    repo = tmp_path / "repo"
    genv = dict(os.environ, GIT_AUTHOR_NAME="t", GIT_AUTHOR_EMAIL="t@t", GIT_COMMITTER_NAME="t",
                GIT_COMMITTER_EMAIL="t@t")
    subprocess.run(["git", "init", "-q", str(repo)], check=True)
    subprocess.run(["git", "-C", str(repo), "commit", "-q", "--allow-empty", "-m", "a"], check=True, env=genv)
    sha = subprocess.run(["git", "-C", str(repo), "rev-parse", "HEAD"], check=True, capture_output=True,
                         text=True).stdout.strip()
    with LiveConsole() as live:
        err, out = _upload_cli(monkeypatch, live, c, rp)
        assert err and "업로드 실패 400" in err and "--no-visible-change" in err
        err, out = _upload_cli(monkeypatch, live, c, rp, "--assets", str(d), "--commit", "1" * 11,
                               "--repo", str(repo))
        assert err and "저장소에 없다" in err, err
        err, out = _upload_cli(monkeypatch, live, c, rp, "--assets", str(d), "--commit", sha[:11],
                               "--repo", str(repo))
        assert err is None, err
        err, out = _upload_cli(monkeypatch, live, c, rp, "--no-visible-change", "화면은 그대로다 — 로그 문구만")
        assert err is None, err
    reps = sorted(tracker.reports_for(conn, c), key=lambda r: r["id"])
    assert [(r["commit_sha"], r["no_change_reason"]) for r in reps] == [
        (sha, ""), ("", "화면은 그대로다 — 로그 문구만")]
    logs = [r["text"] for r in conn.execute("SELECT text FROM issue_log WHERE issue_id=?", (c,))]
    assert "[점검 생략] 화면은 그대로다 — 로그 문구만" in logs
