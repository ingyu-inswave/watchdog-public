"""세션 소속 판정(이슈 #20204 판 3, 설계서 2.3) — 이 bg 세션이 이 관제소 벌의 것인가.

한 계정에 관제소를 여러 벌 두면 `claude agents` 는 모든 벌의 세션을 함께 보인다. 하루 정리·세션 목록의 끄기
단추·「끝난 세션 정리」 단추가 남의 벌 세션을 건드리지 않게 **판정은 여기 한 곳이다**.

- 「내 것」 = 이 벌 원장(`tracker.owned_bg_ids`)에 있다, 또는 (어느 다른 벌 원장에도 없고 이 벌이 기본 벌이다).
  손으로 띄운 세션은 기본 벌 몫이다.
- **다른 벌 DB 는 읽기 전용**으로만 연다 — `tracker.connect` 는 스키마·이행·씨앗을 쓰므로 쓰지 않는다.
  `config._registry_ro` 와 같은 규칙(파일 없음 → 빈 집합, `-wal` 이 있으면 `mode=ro`, 없으면
  `mode=ro&immutable=1` — 곁 파일을 새로 만들지 않는다. 단 쓰던 쪽이 비정상 종료해 `-wal` 만 홀로 남았으면 `mode=ro` 가
  `-shm` 을 만든다 — `_registry_ro` 와 같고 해는 없다).
- **못 읽으면 안 건드린다(fail-closed)**: 벌 목록이 깨졌거나 다른 벌 DB 를 못 읽으면 `OwnerError`. 부르는 쪽은
  `foreign=None` 으로 `is_mine` 을 불러 이 벌 원장에 있는 세션만 제 것으로 친다.

벌 목록·기본 벌 자리 판정은 `instances.py`, 상태 뿌리는 `wdhome.py` 몫이다 — 둘 다 `config` 가 경로로 실은 것을
쓴다(`config.instances`·`config.wdhome`).
"""
import os
import sqlite3
import urllib.parse

import config
import tracker


class OwnerError(Exception):
    """벌 목록이나 다른 벌 원장을 못 읽었다 — 소속을 모르니 남의 것일 수 있는 세션은 건드리지 않는다."""


def peer_roots(home=None):
    """이 벌 밖의 벌 `[(이름, 뿌리)]` — 기본 벌 먼저, 목록의 벌은 이름 순. 목록이나 기본 site.toml 이 깨졌으면
    `OwnerError`."""
    inst = config.instances
    try:
        entries = inst.load(inst.list_path(home))
        default = inst.default_entry(home)
    except ValueError as e:
        raise OwnerError(str(e)) from e
    return inst.peers(entries, default, config.wdhome.root())


def _owned_ro(db_path, days):
    """다른 벌 DB 의 원장 bg id 집합 — 읽기 전용으로 연다. 파일이 없으면 `set()`, sqlite 오류는 `OwnerError`.

    「없다」는 `FileNotFoundError`·`NotADirectoryError` 만이다 — `os.path.isfile` 은 권한 거부·마운트 안 된 자리에서도 오류 없이
    False 를 내 「못 봄」이 빈 집합(남의 세션을 손 세션으로 읽어 끈다)이 된다(독립 리뷰 Minor). 그 밖의 `OSError` 는 `OwnerError`."""
    try:
        os.stat(db_path)
    except (FileNotFoundError, NotADirectoryError):
        return set()
    except OSError as e:
        raise OwnerError(f"{db_path}: {e}") from e
    flags = "mode=ro" if os.path.exists(db_path + "-wal") else "mode=ro&immutable=1"
    uri = "file:" + urllib.parse.quote(os.path.abspath(db_path)) + "?" + flags
    try:
        conn = sqlite3.connect(uri, uri=True, timeout=5)
        try:
            conn.row_factory = sqlite3.Row
            # 살려 둠 칸(`issue_session.keep`)은 창 없이 더한다 — 그 벌이 띄우고 살려 둔 세션은 7일이 지나 원장 창에서
            # 빠져도 그 벌 것이다. 기본 벌 하루 정리는 제 살려 둠만 읽으므로(`batch._sweep_kept_ids`) 여기서 빼지 않으면
            # 하루 조용한 뒤 끈다. 더 넓게 남의 것으로 치는 쪽이라 id 재사용의 해는 「끄지 않는다」뿐이다.
            kept = {r[0] for r in conn.execute("SELECT bg_id FROM issue_session WHERE keep=1 AND bg_id<>''")}
            return tracker.owned_bg_ids(conn, days) | kept
        finally:
            conn.close()
    except sqlite3.Error as e:
        raise OwnerError(f"{db_path}: {e}") from e


def foreign_owned(days=7, home=None):
    """다른 벌 원장들에 든 bg id 합집합. 못 읽으면 `OwnerError`."""
    out = set()
    for _name, root in peer_roots(home):
        out |= _owned_ro(os.path.join(root, "tracker.db"), days)
    return out


def is_mine(bg, own, foreign, *, default):
    """이 벌의 세션인가 — 이 벌 원장(`own`)에 있으면 내 것, 다른 벌 원장(`foreign`)에 있으면 남의 것, 어디에도
    없으면(손으로 띄운 세션) 기본 벌(`default`)일 때만 내 것. `foreign` 이 None(못 읽음)이면 `own` 만 내 것이다."""
    if bg in own:
        return True
    if foreign is None or bg in foreign:
        return False
    return bool(default)


def mine_filter(own, foreign):
    """`is_mine` 에 이 벌이 기본 벌인지(`config.INSTANCE == ""`)를 묶은 한 인자 판정."""
    default = config.INSTANCE == ""
    return lambda bg: is_mine(bg, own, foreign, default=default)
