"""코드 읽기 갈래의 저장소 조회(이슈 #1419) — `config.code_repo`.

팀 콘솔 갈래(실행기에 묶인 경로로 명세를 조립하던 길)는 팀 모드와 함께 걷었다(이슈 #2294). 그물의 축: ① `merge_repo`
와 같은 값이다 ② 검색·색인기의 저장소 조회는 `code_repo` 로 간다 — 코드 읽기 갈래가 따로 갈 자리를 한 곳에 둔다."""
import os
import re
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import config  # noqa: E402

HERE = os.path.join(os.path.dirname(__file__), "..")


def test_code_repo_is_merge_repo(monkeypatch):
    monkeypatch.setattr(config, "merge_repo", lambda key, fresh=False: {"path": f"/p/{key}", "base": "develop"})
    assert config.code_repo("edge") == {"path": "/p/edge", "base": "develop"}


def test_code_reading_modules_use_code_repo():
    """검색·색인기는 저장소를 `code_repo` 로 찾는다."""
    for name in ("search.py", "indexer.py"):
        with open(os.path.join(HERE, name), encoding="utf-8") as f:
            src = f.read()
        assert not re.search(r"config\.merge_repo\(|config\.MERGE_REPOS", src), name
        assert "config.code_repo(" in src, name
