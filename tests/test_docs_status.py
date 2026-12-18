"""bin/docs-status(이슈 #1621) — 문서 고친 날과 안내서 확인 후 변경 수. 작은 임시 git 저장소를 짓고 표·`--json` 꼴·수를 잰다."""
import importlib.machinery
import importlib.util
import json
import os
import subprocess
import sys

import pytest

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SCRIPT = os.path.join(HERE, "bin", "docs-status")

GUIDE = """<!doctype html><html><head><meta charset="utf-8"><title>가이드</title>
<meta name="guide-reviewed" content="{reviewed}">
<meta name="guide-watch" content="merge_queue.py web/merge*.js">
<meta name="guide-screens" content="/merge">
</head><body>본문</body></html>
"""

_ENV = {"GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@example.invalid", "GIT_COMMITTER_NAME": "t",
        "GIT_COMMITTER_EMAIL": "t@example.invalid"}


def git(repo, *a, date="2026-12-01T12:00:00"):
    env = dict(os.environ, **_ENV, GIT_AUTHOR_DATE=date, GIT_COMMITTER_DATE=date)
    r = subprocess.run(["git", "-C", str(repo), *a], capture_output=True, text=True, env=env)
    assert r.returncode == 0, r.stderr
    return r.stdout.strip()


def commit(repo, files, msg, date):
    for rel, text in files.items():
        p = repo / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text, encoding="utf-8")
        git(repo, "add", rel)
    git(repo, "commit", "-q", "-m", msg, date=date)
    return git(repo, "rev-parse", "HEAD")


@pytest.fixture
def repo(tmp_path):
    r = tmp_path / "wd"
    r.mkdir()
    git(r, "init", "-q", "-b", "main")
    base = commit(r, {"merge_queue.py": "a = 1\n", "docs/notes.md": "# 노트\n",
                      "docs/.hidden.md": "x\n", "docs/_draft.md": "x\n", "docs/data.txt": "x\n"},
                  "처음", "2026-11-01T10:00:00")
    commit(r, {"docs/guide.html": GUIDE.format(reviewed="2026-11-02 " + base)}, "안내서", "2026-11-02T10:00:00")
    return r


def run(repo, *a):
    return subprocess.run([sys.executable, SCRIPT, "--repo", str(repo), *a], capture_output=True, text=True)


def test_json_shape_and_counts(repo, tmp_path):
    # 확인 뒤: 무늬 파일 둘(셈 2) + 무늬 밖 파일(안 셈) + 무늬 파일을 건드린 병합 커밋 한 갈래(병합 자체는 안 셈)
    commit(repo, {"merge_queue.py": "a = 2\n"}, "코드1", "2026-12-02T10:00:00")
    commit(repo, {"web/merge_list.js": "1\n"}, "코드2", "2026-12-03T10:00:00")
    commit(repo, {"web/other.js": "1\n", "web/sub/merge_x.js": "1\n"}, "무늬 밖", "2026-12-04T10:00:00")
    git(repo, "checkout", "-q", "-b", "side")
    commit(repo, {"merge_queue.py": "a = 3\n"}, "곁가지", "2026-12-05T10:00:00")
    git(repo, "checkout", "-q", "main")
    git(repo, "merge", "--no-ff", "-q", "-m", "병합", "side", date="2026-12-06T10:00:00")
    r = run(repo, "--json")
    assert r.returncode == 0, r.stderr
    data = json.loads(r.stdout)
    assert set(data) == {"generated", "docs"}
    assert len(data["generated"]) == 16 and data["generated"][10] == " "
    assert list(data["docs"]) == ["guide.html", "notes.md"]            # 안내(html) 먼저, 숨김·초안·txt 제외
    assert data["docs"]["notes.md"] == {"modified": "2026-11-01"}
    g = data["docs"]["guide.html"]
    assert g["modified"] == "2026-11-02" and g["reviewed"] == "2026-11-02"
    assert g["changes"] == 3                                           # 코드1·코드2·곁가지 — 병합과 무늬 밖은 안 센다


def test_changes_zero_right_after_review(repo):
    d = json.loads(run(repo, "--json").stdout)["docs"]["guide.html"]
    assert d["changes"] == 0


def test_unknown_sha_is_null_and_table_says_so(repo):
    commit(repo, {"docs/guide.html": GUIDE.format(reviewed="2026-11-02 " + "0" * 40)}, "모를 sha", "2026-11-03T10:00:00")
    d = json.loads(run(repo, "--json").stdout)["docs"]["guide.html"]
    assert d["reviewed"] == "2026-11-02" and d["changes"] is None
    r = run(repo)
    assert r.returncode == 0 and "모름" in r.stdout and "guide.html" in r.stdout and "주의: guide.html" in r.stdout


def test_table_is_korean_and_lists_every_doc(repo):
    commit(repo, {"merge_queue.py": "a = 2\n"}, "코드", "2026-12-02T10:00:00")
    r = run(repo)
    assert r.returncode == 0
    lines = r.stdout.splitlines()
    assert lines[0].startswith("생성: ")
    assert "문서" in lines[1] and "그 뒤 변경" in lines[1]
    body = "\n".join(lines)
    assert "guide.html" in body and "2026-11-02" in body and "1건" in body
    notes = [ln for ln in lines if ln.startswith("notes.md")]
    assert notes and "2026-11-01" in notes[0]


def test_exit_zero_outside_git(tmp_path):
    (tmp_path / "docs").mkdir()
    (tmp_path / "docs" / "a.md").write_text("# a\n", encoding="utf-8")
    (tmp_path / "docs" / "g.html").write_text(GUIDE.format(reviewed="2026-11-02 abcdef12"), encoding="utf-8")
    r = run(tmp_path, "--json")
    assert r.returncode == 0
    d = json.loads(r.stdout)["docs"]
    assert d["a.md"] == {"modified": ""}
    assert d["g.html"]["changes"] is None and d["g.html"]["reviewed"] == "2026-11-02"
    assert run(tmp_path).returncode == 0


def test_exit_zero_without_docs_dir(tmp_path):
    r = run(tmp_path / "nope", "--json")
    assert r.returncode == 0 and json.loads(r.stdout)["docs"] == {}


def test_empty_watch_is_unknown_not_everything(repo):
    html = GUIDE.format(reviewed="2026-11-02 " + git(repo, "rev-parse", "HEAD~1")).replace("merge_queue.py web/merge*.js", "")
    commit(repo, {"docs/guide.html": html}, "무늬 비움", "2026-11-03T10:00:00")
    assert json.loads(run(repo, "--json").stdout)["docs"]["guide.html"]["changes"] is None


def test_default_repo_is_the_script_repo():
    """--repo 를 안 주면 스크립트가 든 저장소 — 자기 `docs/` 를 읽는다(종료 0, JSON 꼴)."""
    r = subprocess.run([sys.executable, SCRIPT, "--json"], capture_output=True, text=True)
    assert r.returncode == 0
    assert "docs" in json.loads(r.stdout)
