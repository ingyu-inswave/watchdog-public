"""저장소·프로젝트 키 검사는 끝 줄바꿈 키를 받지 않는다(이슈 #20265).

`tracker.PROJECT_KEY_RE` 는 `^…$` 이고 파이썬 `$` 는 끝 줄바꿈 앞에서도 맞는다. 그래서 `.match` 로 재면
`"aa\\n"` 이 지나간다 — 키를 재는 자리는 `fullmatch` 를 쓴다. 팀 서버 폼(`server/portal.py`)과
`tracker.project_create` 는 앞에서 `strip()` 해 끝 줄바꿈이 닿지 않지만 같은 꼴로 맞춰 두었다."""
import pathlib
import re

import pytest

import console
import projects
import remoteview
import repo_add
import repos
import tracker
from helpers import tree_py

GOOD = ("edge", "edge-vapid", "watchdog")
BAD = ("aa\n", "edge\n")
ROOT = pathlib.Path(__file__).resolve().parent.parent


def test_regex_itself_needs_fullmatch():
    assert tracker.PROJECT_KEY_RE.match("aa\n"), "정규식 $ 함정 — 거짓이면 이 그물의 전제가 바뀌었다"
    for k in BAD:
        assert not tracker.PROJECT_KEY_RE.fullmatch(k)
    for k in GOOD:
        assert tracker.PROJECT_KEY_RE.fullmatch(k)


def test_repo_add_key_refusal():
    for k in BAD:
        assert repo_add._key_refusal(k, []) == repo_add.KEY_TEXT
    for k in GOOD:
        assert repo_add._key_refusal(k, []) == ""


def test_manifest_task_key():
    for k in BAD:
        with pytest.raises(repos._Bad):
            repos._tasks([{"key": k, "action": "x"}], "jobs")


def test_remoteview_repo():
    for k in BAD:
        assert remoteview._repo(k) is None


def test_console_project_file_path():
    for k in BAD:
        assert console.parse_project_file_path(f"/projects/{k}/file/3") == (None, None, "")
    assert console.parse_project_file_path("/projects/edge/file/3")[0] == "edge"


def test_projects_parse_path():
    assert projects.parse_project_path("/projects/aa%0A/x") == (None, "")
    assert projects.parse_project_path("/projects/edge-vapid/x") == ("edge-vapid", "x")


def test_no_key_re_match_left():
    """키 정규식을 `.match` 로 재는 자리가 다시 생기지 않게 — 원본 파이썬 파일을 훑는다."""
    pat = re.compile(r"(?<![_A-Z])(?:PROJECT_)?KEY_RE\.match\(")
    hits = []
    for p in tree_py(ROOT):
        rel = p.relative_to(ROOT).as_posix()
        if rel.startswith(("tests/", "specs/")) or any(s.startswith(".") for s in rel.split("/")):
            continue
        for n, line in enumerate(p.read_text(encoding="utf-8", errors="replace").splitlines(), 1):
            if pat.search(line):
                hits.append(f"{rel}:{n}")
    assert not hits, f"KEY_RE 는 fullmatch 로 재라(이슈 #20265): {hits}"
