"""임시 등록 표 세우기 — 머신의 등록 표에 기대지 않는 머지 저장소 행(P2 #1155).

머지 저장소 행(`config.MERGE_REPOS`)은 등록 표(`repo`·`executor_repo`)에서만 온다(Task 11 — 플러그인
`merge_repos.py` 퇴역). 행이 필요한 테스트가 아무것도 세우지 않으면 그 머신의 `~/.watchdog/tracker.db` 를
읽는다. 타워에서는 초록이고 등록 표가 없는 노트북(머지 게이트 위임처)에서는 빨강이다 — 같은 결함이 머신에
따라 숨는다. 그래서 임시 DB 에 등록·묶기·선언 사본(`manifest_ok=1`)을 세운다.

부르는 쪽 계약:
- 관제소 디렉터리가 `sys.path` 에 있어야 한다(`tracker`·`repos` 를 싣는다).
- 행을 읽을 코드(`config` 를 싣는 훅, 경로로 실린 config 등)가 그 DB 를 보게 하려면 **`config` 가 처음
  실리기 전에** `WATCHDOG_TRACKER_DB` 를 그 DB 로 둔다. 자식 프로세스는 그 env 를 물려받는다. 이미 실린
  `tracker` 가 있으면 `config` 는 `tracker.DB_PATH` 를 따르므로 부르는 쪽이 그 값도 맞춘다(pytest 면
  `monkeypatch.setattr(tracker, "DB_PATH", db)` — 끝나면 되돌아간다).
- 이 모듈은 가볍다 — `helpers.py` 는 import 때 `dispatch`·`merge_worker` 등을 싣고 루트 conftest 를 전제해,
  관제소 밖에서 단독 실행되는 훅 그물(`hooks/test_*.py`)이 싣기에 무겁다.
"""
import sys


def manifest_text(base, *, slots=False, extra=""):
    """`repos.validate_manifest` 를 통과하는 가장 작은 선언. `extra` 는 끝에 붙일 TOML 절이다."""
    return (f'schema = 1\n[repo]\nbase = "{base}"\n[gate]\ncmd = ["bin/t"]\n'
            f'slots = {"true" if slots else "false"}\n' + extra)


def seed_registry(db, rows):
    """`db` 에 등록 행을 세운다. `rows` 는 사전 목록 — `key`, `base`, `path`(이 실행기 `local` 에 묶을 경로),
    선택 `manifest`(없으면 `manifest_text(base)`)·`github`(없으면 `example-org/<key>`). 등록 순서는 목록 순서다.

    세운 뒤 실린 `config` 가 있으면 조립한 사전을 버린다(`config.repos_reload`) — 다음 접근이 다시 조립한다."""
    import repos
    import tracker
    conn = tracker.connect(db)
    try:
        for r in rows:
            key, base = r["key"], r["base"]
            repos.add(conn, key, github=r.get("github") or f"example-org/{key}", base=base)
            repos.bind(conn, key, "local", r["path"])
            conn.execute("UPDATE executor_repo SET manifest_ok=1, manifest_text=? "
                         "WHERE executor_id='local' AND repo_key=?",
                         (r.get("manifest") or manifest_text(base), key))
        conn.commit()
    finally:
        conn.close()
    cfg = sys.modules.get("config")
    if cfg is not None:
        cfg.repos_reload()
