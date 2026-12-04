"""발사문의 관제소 경로(이슈 #1052, 3단계 판 C, 결정 1049.6).

세션 발사문과 안내문은 관제소 CLI 경로를 글자로 적지 않는다. 발사문은 f-string 이든 정적 글이든
`{wd_bin}`·`{wd_dir}`·`{wd_ctx}` 를 적고 실행기가 실행 직전 `prompt_pieces.fill_machine` 으로 채운다(이슈 #1153).
화면·CLI 출력으로만 나가는 안내문은 `config.CLI_BIN` 을 바로 잇는다. 사용자 관제소의 발사문이 판 전과 글자 단위로 같은지는 pytest 가 아니라
`tests/live/prompt-golden.py` 와 `diff -r` 이 잰다(사용자 경로 글자를 tests 에 적으면 리터럴 그물에 걸린다).

경로 값은 `tmp_path` 나 조각을 이은 글자로 짓는다 — 위치 글자를 그대로 적으면 리터럴 그물이 센다.
"""
import json
import os
import subprocess
import sys

import config
import ledger
import tracker
from test_personal_literals import RULES, skip_dir

WD = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
LOC_RULES = ("self_loc", "deploy_loc")

# 위치 글자가 남아도 되는 원문 — 판 C 의 Task 2~5 가 걷어 비었다. 다시 채우지 마라(목록은 줄기만 한다).
ALLOWED = set()


def _source_files():
    """관제소 트리의 발사문·안내문 원문 — `.py`, `prompts/*.md`, `bin/*`. 문서·systemd·tests 는 뺀다
    (리터럴 그물이 따로 센다)."""
    for dp, dns, fns in os.walk(WD):
        dns[:] = sorted(d for d in dns
                        if not skip_dir(dp, d) and d not in ("tests", "docs", "systemd"))
        for fn in sorted(fns):
            path = os.path.join(dp, fn)
            rel = os.path.relpath(path, WD)
            parent = os.path.basename(dp)
            if fn.startswith("test_"):
                continue
            if fn.endswith(".py") or parent == "bin" or (parent == "prompts" and fn.endswith(".md")):
                yield rel, path


def _loc_hits():
    out = {}
    for rel, path in _source_files():
        try:
            text = open(path, encoding="utf-8").read()
        except (OSError, UnicodeDecodeError):
            continue
        n = sum(len(RULES[r].findall(text)) for r in LOC_RULES)
        if n:
            out[rel] = n
    return out


def test_prompt_has_no_install_path_literal():
    hits = _loc_hits()
    new = sorted(set(hits) - ALLOWED)
    assert not new, ("발사문·안내문 원문에 관제소 위치 글자가 있다 — f-string 은 config.CLI_BIN, "
                     "정적 글은 {wd_bin}·{wd_dir}:\n" + "\n".join(f"{r} ({hits[r]})" for r in new))
    stale = sorted(ALLOWED - set(hits))
    assert not stale, "위치 글자가 사라진 파일을 ALLOWED 에서 지워라: " + ", ".join(stale)


_ISSUE_CODE = (
    "import json, os, tracker, issues, prompt_pieces\n"
    "conn = tracker.connect()\n"
    "iid = tracker.create(conn, '경로 이슈', body='본문', size='M')\n"
    "conn.commit()\n"
    "row = dict(tracker.get(conn, iid))\n"
    "built = {'session': issues.session_prompt(row),\n"
    "         'followup': issues.followup_block(iid, 70, False),\n"
    "         'spawn': issues._SPAWN_RULE}\n"
    "print(json.dumps({'built': built,\n"
    "                  'filled': {k: prompt_pieces.fill_machine(v) for k, v in built.items()}}))\n")


def test_issue_prompts_use_cli_bin(tmp_path):
    site = tmp_path / "site.toml"
    site.write_text(f'[paths]\ncli_bin = "{tmp_path}/b"\n', encoding="utf-8")
    env = {k: v for k, v in os.environ.items()
           if not k.startswith(("WATCHDOG_", "OPS_SVC_", "ESQ_CS_", "PYTEST_"))}
    env.update(HOME=str(tmp_path), WATCHDOG_SITE=str(site),
               WATCHDOG_TRACKER_DB=str(tmp_path / "tracker.db"))
    p = subprocess.run([sys.executable, "-c", _ISSUE_CODE], cwd=WD, env=env,
                       capture_output=True, text=True, timeout=120)
    assert p.returncode == 0, p.stderr[-3000:]
    got = json.loads(p.stdout.strip().splitlines()[-1])
    for name, text in got["built"].items():
        assert "{wd_bin}/issue-" in text, name                  # 콘솔이 짓는 글은 자리표시를 남긴다
        assert f"{tmp_path}/b/" not in text, name
    for name, text in got["filled"].items():
        assert f"{tmp_path}/b/issue-" in text, name             # 실행기가 채운 글
        assert not RULES["self_loc"].search(text), name
        assert os.path.join(WD, "bin") not in text, name


def test_coord_prompt_fills_role_only(conn):
    """조정자 발사문 — 역할 지시문의 `{wd_bin}` 은 실행기가 채우고(`fill_machine`), 원장(이슈 본문)의
    사람 글 `{wd_bin}` 은 `protect` 로 감싸 채운 뒤에도 글자 그대로다."""
    import coord
    body = ("본문.\n\n" + ledger.BEGIN + "\n" + ledger.HEAD + "\n"
            "| 조각 | 일 |\n|---|---|\n| #1 | `{wd_bin}/issue-log` 를 부른다 |\n" + ledger.END + "\n")
    tracker.create(conn, "조정 경로", body=body, size="L", tags=tracker.COORD_TAG)
    conn.commit()
    import prompt_pieces
    built = coord.build_prompt(conn, 1)
    assert "{wd_bin}/issue-" in built.partition("## 지금 상황")[0]   # 콘솔은 남긴다
    prompt = prompt_pieces.fill_machine(built)
    role, _sep, situation = prompt.partition("## 지금 상황")
    assert "{wd_bin}" not in role and "{wd_dir}" not in role
    assert f"{config.CLI_BIN}/issue-" in role
    assert "`{wd_bin}/issue-log` 를 부른다" in situation
