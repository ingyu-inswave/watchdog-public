"""자유 글 위치 인자를 그대로 보내는 세션 CLI 가 `--help`·옵션 꼴을 본문으로 보내지 않는다(이슈 #1734).

#1728 세션이 `issue-log 1728 --help` 로 용법을 보려다 「--help」 를 결정 로그 한 줄로 올렸다. 같은 꼴의
`issue-close <N> --help` 는 「--help」 를 닫기 요약으로 보냈다. 두 명령을 닫힌 포트로 돌려, 관제소에
보내려 했는지(「닿지 못했다」)와 용법으로 끝났는지를 출력과 종료코드로 잰다 — 라이브 콘솔에는 닿지 않는다."""
import os
import subprocess
import sys

import pytest

WD = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, WD)
from config import cli_option_shaped, cli_wants_help  # noqa: E402

SENT = "닿지 못했다"   # 관제소로 보내려 했다는 표식(닫힌 포트라 실제로는 못 간다)


def _run(tmp_path, name, *args):
    env = dict(os.environ, WATCHDOG_OPS="http://127.0.0.1:9", WATCHDOG_TOKEN="dummy",
               HOME=str(tmp_path))
    return subprocess.run([sys.executable, os.path.join(WD, "bin", name), *args], cwd=WD, env=env,
                          capture_output=True, text=True, timeout=60)


@pytest.mark.parametrize("args", [("1728", "--help"), ("1728", "-h"), ("--help",), ("-h",),
                                  ("--help", "1728")])
def test_issue_log_help_prints_usage_and_sends_nothing(tmp_path, args):
    r = _run(tmp_path, "issue-log", *args)
    assert r.returncode == 0, r.stderr
    assert r.stdout.startswith("issue-log — "), r.stdout
    assert SENT not in r.stderr and "logged" not in r.stdout


@pytest.mark.parametrize("text", ["--x", "-x", "--body=a", "--keep-session"])
def test_issue_log_rejects_option_shaped_text(tmp_path, text):
    r = _run(tmp_path, "issue-log", "1728", text)
    assert r.returncode == 1
    assert f"옵션 꼴({text})" in r.stderr and SENT not in r.stderr


@pytest.mark.parametrize("text", ["- 목록 글", "-5도", "--help 를 고쳤다", "[결정 필요] a — b"])
def test_issue_log_still_sends_free_text(tmp_path, text):
    r = _run(tmp_path, "issue-log", "1728", text)
    assert r.returncode == 1 and SENT in r.stderr, r.stderr


@pytest.mark.parametrize("args", [("1728", "--help"), ("1728", "-h", "--end", "완료"), ("--help",)])
def test_issue_close_help_prints_usage_and_closes_nothing(tmp_path, args):
    r = _run(tmp_path, "issue-close", *args)
    assert r.returncode == 0, r.stderr
    assert r.stdout.startswith("issue-close — "), r.stdout
    assert SENT not in r.stderr and "closed" not in r.stdout


def test_issue_close_rejects_option_shaped_summary(tmp_path):
    r = _run(tmp_path, "issue-close", "1728", "--x", "--end", "완료")
    assert r.returncode == 1
    assert "모르는 옵션이다: --x" in r.stderr and SENT not in r.stderr


def test_issue_close_still_sends_free_summary(tmp_path):
    r = _run(tmp_path, "issue-close", "1728", "- 목록 요약", "--end", "완료")
    assert r.returncode == 1 and SENT in r.stderr, r.stderr


def test_option_shape_rule():
    assert cli_option_shaped("--x") and cli_option_shaped(" -h ") and cli_option_shaped("--a-b=1")
    assert not cli_option_shaped("- 목록") and not cli_option_shaped("-5")
    assert not cli_option_shaped("--x y") and not cli_option_shaped("글 --x")
    assert cli_wants_help(["1", "--help"]) and not cli_wants_help(["1", "--help 를 고쳤다"])


def test_issue_owner_hint_help_and_option_shaped_reason(tmp_path):
    r = _run(tmp_path, "issue-owner-hint", "1728", "--help")
    assert r.returncode == 0 and r.stdout.startswith("issue-owner-hint — "), r.stderr
    r = _run(tmp_path, "issue-owner-hint", "1728", "--x")
    assert r.returncode == 1 and "모르는 옵션이다: --x" in r.stderr and SENT not in r.stderr
    r = _run(tmp_path, "issue-owner-hint", "1728", "- 이유 글")
    assert r.returncode == 1 and SENT in r.stderr, r.stderr


# 독립 확인 2회차가 짚은 자리: 자유 글(제목·합격선·답·갈림길)을 위치 인자로 받는 나머지 명령도 같은 판정이다.
_FREE_TEXT = [
    ("issue-followup", ["1728"], ["--size", "S"]),
    ("issue-scope", ["1728"], []),
    ("issue-answer", ["1728.1"], []),
    ("issue-decided", ["1728"], ["--chose", "y"]),
    ("issue-new", [], ["--size", "S"]),
    ("issue-said", ["1728", "c0000abcd", "그대로"], []),
    ("issue-merge", ["1,2"], []),
]


@pytest.mark.parametrize("name,head,tail", _FREE_TEXT)
@pytest.mark.parametrize("flag", ["-h", "--help"])
def test_free_text_commands_help(tmp_path, name, head, tail, flag):
    r = _run(tmp_path, name, *head, flag, *tail)
    assert r.returncode == 0, r.stderr
    assert r.stdout.startswith(f"{name} — "), r.stdout
    assert SENT not in r.stderr


@pytest.mark.parametrize("name,head,tail", _FREE_TEXT)
@pytest.mark.parametrize("text", ["-x", "--x"])
def test_free_text_commands_reject_option_shaped(tmp_path, name, head, tail, text):
    r = _run(tmp_path, name, *head, text, *tail)
    assert r.returncode != 0
    assert SENT not in r.stderr and "못 닿았다" not in r.stderr, r.stderr
