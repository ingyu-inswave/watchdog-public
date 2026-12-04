"""팀 콘솔의 코드 읽기 갈래(이슈 #1419) — `config.code_repo`.

그물의 축: ① 개인 모드는 `merge_repo` 와 같은 값이다 ② 팀 모드는 `executor.toml` 토큰의 실행기에 묶인 경로로
명세를 조립하고, `MERGE_REPOS`·`merge_repo` 는 여전히 비어 있다(머지·push·워크트리 정리 실행 경로가 그 사전을
보고 켜진다) ③ 토큰이 없거나 틀리거나 폐기된 실행기면 None ④ 탐침·DB 쓰기가 없다 ⑤ 검색·색인기의
저장소 조회는 `code_repo` 로 간다(`codecache.snapshot` 은 `/code` 화면이 `merge_repo` 로 거른 뒤에만 부른다 — 그대로 둔다)."""
import os
import re
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import config  # noqa: E402
import people  # noqa: E402
import repos  # noqa: E402
import tracker  # noqa: E402
from registry_seed import manifest_text  # noqa: E402

HERE = os.path.join(os.path.dirname(__file__), "..")


def _seed(tmp_path, *, revoke=False):
    """등록 행 `edge` 를 실행기 `<주인>-shared` 에만 묶는다(팀 DB 꼴 — `local` 행이 없다). `(실행기 id, 토큰, 경로)`."""
    path = str(tmp_path / "EdgeSquare")
    os.makedirs(path)
    conn = tracker.connect()
    try:
        uid = people.add(conn, "owner", role="admin")
        eid, token = people.executor_new(conn, uid, "shared")
        repos.add(conn, "edge", github="o/edge", base="develop")
        repos.bind(conn, "edge", eid, path)
        conn.execute("UPDATE executor_repo SET manifest_ok=1, manifest_text=? WHERE executor_id=? AND repo_key='edge'",
                     (manifest_text("develop"), eid))
        conn.commit()
        if revoke:
            people.executor_revoke(conn, eid, by=uid)
    finally:
        conn.close()
    config.repos_reload()
    return eid, token, path


def _executor_conf(token):
    os.makedirs(os.path.dirname(config.EXECUTOR_CONF_PATH), exist_ok=True)
    with open(config.EXECUTOR_CONF_PATH, "w", encoding="utf-8") as f:
        f.write(f'console = "http://127.0.0.1:8097"\ntoken = "{token}"\n')


def _er_rows():
    conn = tracker.connect()
    try:
        return [tuple(r) for r in conn.execute("SELECT * FROM executor_repo ORDER BY rowid")]
    finally:
        conn.close()


def test_personal_mode_is_merge_repo(monkeypatch):
    monkeypatch.setattr(config, "CONSOLE_MODE", "personal")
    monkeypatch.setattr(config, "merge_repo", lambda key, fresh=False: {"path": f"/p/{key}", "base": "develop"})
    assert config.code_repo("edge") == {"path": "/p/edge", "base": "develop"}


def test_team_mode_reads_own_executor_row(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "CONSOLE_MODE", "team")
    _eid, token, path = _seed(tmp_path)
    _executor_conf(token)
    before = _er_rows()
    spec = config.code_repo("edge")
    assert spec is not None and spec["path"] == path and spec["base"] == "develop"
    # 머지·push·정리 실행 경로가 보는 사전은 그대로 비어 있다.
    assert config.merge_repo("edge") is None
    assert "edge" not in config.MERGE_REPOS
    # 탐침하지 않는다 — 실행기 행이 그대로다.
    assert _er_rows() == before


def test_team_mode_without_executor_conf_is_none(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "CONSOLE_MODE", "team")
    _seed(tmp_path)
    assert config.code_repo("edge") is None


def test_team_mode_wrong_token_is_none(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "CONSOLE_MODE", "team")
    _seed(tmp_path)
    _executor_conf(people.TOKEN_PREFIX + "not-a-real-token")
    assert config.code_repo("edge") is None


def test_team_mode_revoked_executor_is_none(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "CONSOLE_MODE", "team")
    _eid, token, _path = _seed(tmp_path, revoke=True)
    _executor_conf(token)
    assert config.code_repo("edge") is None


def test_team_mode_unknown_key_is_none(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "CONSOLE_MODE", "team")
    _eid, token, _path = _seed(tmp_path)
    _executor_conf(token)
    assert config.code_repo("nope") is None
    assert config.code_repo("") is None


def test_broken_executor_conf_is_none(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "CONSOLE_MODE", "team")
    _seed(tmp_path)
    os.makedirs(os.path.dirname(config.EXECUTOR_CONF_PATH), exist_ok=True)
    with open(config.EXECUTOR_CONF_PATH, "w", encoding="utf-8") as f:
        f.write("token = [broken\n")
    assert config.code_repo("edge") is None


def test_code_reading_modules_use_code_repo():
    """검색·색인기는 저장소를 `code_repo` 로 찾는다 — `merge_repo` 로 되돌리면 팀 콘솔 원천이 다시 꺼진다."""
    for name in ("search.py", "indexer.py"):
        with open(os.path.join(HERE, name), encoding="utf-8") as f:
            src = f.read()
        assert not re.search(r"config\.merge_repo\(|config\.MERGE_REPOS", src), name
        assert "config.code_repo(" in src, name
