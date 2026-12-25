"""이슈 #20676 판 4 — 작업자 PC 에서 도는 명령이 다리의 소켓으로 관제소에 닿고, 닿지 못하면 그렇게 말한다. 콘솔은 `test_console_sock` 의 것이다."""
import ast
import os
import pathlib
import secrets
import shutil
import subprocess
import sys

import pytest

import owner
import wdhome
from test_console_sock import BASE, ROOT, TOKEN, console_at, home, needs_openssl, pki, worker  # noqa: F401 — 픽스처


def run(home, *argv, **env):  # noqa: F811
    return subprocess.run(argv, cwd=ROOT, capture_output=True, text=True, timeout=60, env={
        **os.environ, "HOME": str(home), "WATCHDOG_NOTIFY_SINKS": "", "WATCHDOG_TRACKER_DB": str(home / "t.db"), "WATCHDOG_OPS": BASE,
        "WATCHDOG_TOKEN": TOKEN, wdhome.ENV: str(home), "http_proxy": "http://127.0.0.1:9", "https_proxy": "http://127.0.0.1:9", **env})


def notify(home, **env):  # noqa: F811
    return run(home, sys.executable, os.path.join(ROOT, "bin", "notify"), "제목", **env)


@needs_openssl
def test_알림은_소켓으로_간다(worker, pki):  # noqa: F811
    with console_at(worker, pki) as seen:
        r = notify(worker, SSL_CERT_FILE=pki["ca"])
    assert r.returncode == 0 and not r.stderr and seen[0][1] == "/api/notify" and not (worker / "t.db").exists()


@pytest.mark.parametrize("link,env,word", [(True, {}, "다리가 끊겼다"), (False, {"WATCHDOG_OPS": "https://127.0.0.1:9"}, "닿지 못했다"),
                                           (True, {"WATCHDOG_TOKEN": ""}, "토큰이 없다")])
def test_작업자가_못_닿으면_제_원장에_안_적고_진다(worker, link, env, word):  # noqa: F811
    if link:
        os.symlink("console.none.sock", worker / "run" / "console.sock")
    r = notify(worker, **env)
    assert r.returncode == 1 and "관제소에 닿지 못했다" in r.stderr and word in r.stderr and not (worker / "t.db").exists()


@pytest.mark.parametrize("moved", [True, False])
def test_관제소_PC_의_알림은_그대로다(home, moved):  # noqa: F811
    if moved:                                       # 다시 관제소 PC 가 된 곳 — 주인 파일이 있다
        owner.write(True, 1, "")
    r = notify(home, WATCHDOG_OPS="https://127.0.0.1:9")
    assert r.returncode == 0 and (home / "t.db").exists()


def ingest(home, token=TOKEN, **env):  # noqa: F811
    (home / "stt-inbox").mkdir(exist_ok=True)
    (home / "stt-inbox" / "음성 가.txt").write_text("글")
    (home / "token").write_text(token)
    r = run(home, "bash", os.path.join(ROOT, "plugins", "meetings", "bin", "stt-ingest"), **env)
    assert r.returncode == 0, r.stderr
    return (home / "stt-ingest.log").read_text()


@needs_openssl
@pytest.mark.skipif(not shutil.which("curl"), reason="curl 이 필요하다")
@pytest.mark.parametrize("cert,code", [("console", "HTTP 200"), ("cert", "HTTP 000")])
def test_받아쓴_글도_소켓으로_올리고_인증서를_확인한다(worker, pki, cert, code):  # noqa: F811
    """시험 콘솔은 302 대신 200 을 내므로 「실패 HTTP 200」 이 닿은 것이다. 이름이 다른 인증서면 못 닿는다."""
    with console_at(worker, pki, cert=cert) as seen:
        log = ingest(worker, CURL_CA_BUNDLE=pki["ca"])
    assert code in log and [s[1] for s in seen] == (["/meetings/upload"] if cert == "console" else [])


@pytest.mark.skipif(not shutil.which("curl"), reason="curl 이 필요하다")
def test_관제소_PC_의_올리기는_소켓을_안_본다(home):  # noqa: F811
    os.symlink("console.none.sock", home / "run" / "console.sock")
    owner.write(True, 1, "")
    seen = home / "bin"
    seen.mkdir()
    (seen / "curl").write_text(f'#!/bin/bash\necho "$@" > {home}/argv\ngrep -a -l -f {home}/token /proc/[0-9]*/cmdline > {home}/leak 2>/dev/null\n'
                               f'for a; do case "$a" in token@*) cat "${{a#token@}}" > {home}/sent;; esac; done\nprintf 302\n')
    (seen / "curl").chmod(0o755)
    token = secrets.token_hex(16)
    assert "업로드(utf-8): 가" in ingest(home, token=token, PATH=f"{seen}:{os.environ['PATH']}")
    # 그 PC 의 다른 사용자는 인자 목록을 읽는다 — 토큰은 어느 프로세스의 인자에도 없고 curl 에는 파일로 간다
    assert (home / "sent").read_text() == token and not (home / "leak").read_text() and token not in (home / "argv").read_text()
    assert (home / "argv").read_text().startswith("-s -o /dev/null") and "--unix-socket" not in (home / "argv").read_text()


# ── 작업자에서 빈 PC 의 뜻 ─────────────────────────────────────────────────

JUDGES = {"sessguard", "dispatch", "peersock", "sessionctl", "sessionchat", "sessionwake", "chatsched", "coord", "batch", "issues", "forcerelay",
          "secretary", "tempsec", "codesend", "limitwake", "plainchat"}


def test_세션의_명령은_세션이_어느_PC_것인지_스스로_안_정한다():
    """DB 의 빈 `pc` 는 관제소 PC 인데 `sessguard.elsewhere` 의 빈 글은 「이 PC」다. 작업자에서 이것으로 판정하면 관제소 PC 의 세션을 제 것으로
    읽는다. 그래서 세션이 부르는 명령과 훅은 콘솔에 묻고, 그 판정은 관제소 PC 에서만 돈다. 이 그물은 명령 파일이 바로 싣는 모듈만 본다 — 그 모듈이
    다시 실어 판정하는 것은 못 잡는다."""
    root = pathlib.Path(ROOT)
    files = [p for d in ("bin", "claude-plugin", "plugins") for p in (root / d).rglob("*")
             if p.is_file() and "tests" not in p.parts and (d != "plugins" or p.parent.name == "bin")
             and (p.suffix == ".py" or not p.suffix and p.read_bytes()[:40].startswith(b"#!/usr/bin/env python"))]
    got = {}
    for p in files:
        for n in ast.walk(ast.parse(p.read_text(encoding="utf-8"))):
            names = [a.name for a in n.names] if isinstance(n, ast.Import) else [n.module or ""] if isinstance(n, ast.ImportFrom) else []
            for m in JUDGES & {x.split(".")[0] for x in names}:
                got.setdefault(str(p.relative_to(root)), set()).add(m)
    assert len(files) > 60 and got == {"bin/session-tail": {"forcerelay"}}          # 그 PC 의 기록을 읽어 찍기만 한다


def test_작업자에서_못_찾은_기록을_없다고만_하지_않는다(worker, home):  # noqa: F811
    tail = [sys.executable, os.path.join(ROOT, "bin", "session-tail"), "aaaaaaaa-1111-4222-8333-944455556666"]
    r = run(worker, *tail, CLAUDE_CONFIG_DIR=str(worker))
    assert r.returncode == 1 and "이 PC 에서 찾았다" in r.stderr
    owner.write(True, 2, "")
    assert run(worker, *tail, CLAUDE_CONFIG_DIR=str(worker)).stderr == "전사가 없다 — aaaaaaaa-1111-4222-8333-944455556666\n"


MARK = "{wd_bin}"           # 사람이 적은 글 속의 자리표시 — 어디에 적어도 글자 그대로 나온다


@pytest.fixture
def briefed(home, monkeypatch, tmp_path):  # noqa: F811
    """사람이 적는 칸마다 `{wd_bin}` 이 든 프로젝트에 이어진 이슈 → (행, 사람이 적은 글들)."""
    import config
    import issue_file
    import issue_file_view
    import issues
    import project_file
    import tracker
    monkeypatch.setattr(tracker, "DB_PATH", str(tmp_path / "t.db"))
    for m in (config, issues, issue_file_view, project_file):
        monkeypatch.setattr(m, "OPS_SVC_BASE", BASE)
    monkeypatch.setattr(config, "_site", lambda key, default=None: BASE if key == "console.url" else default)
    said, conn = [], tracker.connect()

    def say(what):
        said.append(f"{what}{MARK}")
        return said[-1]
    pid = tracker.project_create(conn, "pj", say("이름"))
    tracker.brief_set(conn, pid, say("브리프"))
    tracker.project_update(conn, pid, app_id=say("앱"), branch=say("갈래"))
    tracker.milestone_add(conn, pid, say("일정"), "2027-01-02")
    tracker.person_add(conn, pid, say("사람"), say("몫"))
    iid = tracker.create(conn, say("제목"), body=say("본문"), size="M")
    other = tracker.create(conn, say("형제"), size="M")
    for i in (iid, other):
        tracker.set_issue_projects(conn, i, [pid])
    tracker.add_log(conn, iid, say("기록"))
    assert issue_file.save(conn, iid, say("파일"), b"x", note=say("설명")) and project_file.save(conn, pid, say("자료"), b"x", note=say("자료설명"))
    row = tracker.get(conn, iid)
    conn.close()
    return row, said


@pytest.mark.parametrize("at", ["관제소", "작업자"])
def test_세션에게_주는_curl_은_그_세션이_도는_PC_의_길이다(home, briefed, at):  # noqa: F811
    """글은 관제소가 짓고 세션이 도는 PC 가 채운다. 사람 글 속의 자리표시는 안 채워진다."""
    import config
    import issues
    import prompt_pieces
    row, said = briefed
    built, sock = issues.session_prompt(row), home / "run" / "console.sock"
    if at == "작업자":
        owner.write(False, 2, "tower")
        os.symlink("console.none.sock", sock)
    curl = f"curl --noproxy '*' --unix-socket {sock} -s" if at == "작업자" else "curl -s"
    for text in (prompt_pieces.fill_machine(built), prompt_pieces.fill_machine(issues.reinterpret_prompt(row))):
        lines = [x.partition("curl")[1] + x.partition("curl")[2] for x in text.splitlines() if "curl" in x]
        assert lines and all(x.startswith(f"{curl} ") for x in lines)
        left = text
        for x in said:
            left = left.replace(x, "")
        assert "{wd_" not in left and "{{wd_" not in text and config.CLI_BIN in text
    text = prompt_pieces.fill_machine(built)
    assert [x for x in said if x not in text] == [] and text.count("curl ") == 3
    assert f"  {curl} {BASE}/projects/pj/brief\n" in text and f"{curl} -o '파일{MARK}' '{BASE}/issues/{row['id']}/file/" in text


@pytest.mark.parametrize("kind", ["대화", "임시 조수"])
def test_첨부를_싣는_다른_글도_같다(briefed, monkeypatch, kind):
    import issues
    import plainchat
    import prompt_pieces
    import tempsec
    import tracker
    row, _said = briefed
    conn = tracker.connect()
    monkeypatch.setattr(tempsec, "_rules", lambda: "")
    built = plainchat.wake_prompt(row) if kind == "대화" else tempsec.build_prompt(conn, row)
    conn.close()
    text = prompt_pieces.fill_machine(built)
    assert f"curl -s -o '파일{MARK}'" in text and f"설명{MARK} — 파일{MARK}" in text and "{{wd_" not in text and "{wd_curl}" not in text
    assert issues
