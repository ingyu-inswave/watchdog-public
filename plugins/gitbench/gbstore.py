"""작업대의 로컬 저장 — 브랜치 즐겨찾기와 지운 브랜치 기록(이슈 #20182 판 3).

상태 뿌리(`wdhome`, 기본 `~/.watchdog`) 아래 `gitbench/` 에 JSON 두 파일을 둔다 — `favorites.json`(`{저장소 키: [전체 ref…]}`)과
`deleted.json`(`{저장소 키: [{name, sha, at}…]}`, 최근이 앞). 이 PC 에만 있는 값이라 tracker DB 를 열지 않고 팀 서버로도 안 간다
(`tests/test_gbsync.py`). 폴더 0700·파일 0600, 임시 파일에 쓴 뒤 `os.replace` 로 바꾼다. 읽기-고치기-쓰기는 프로세스 안 잠금 하나로 묶는다.

`asked.json`(`{저장소 키: {id, act, at, ts, form, name, sha, fresh}}`, 이슈 #20676)은 다른 PC 에 시켰고 됐는지 아직 모르는 쓰기다. 저장소마다 많아야
하나이고 보내기 앞에 적는다 — 답을 받기 전에 콘솔이 죽어도 남는다.

파일이 깨졌으면(JSON 아님·꼴이 다름) `StoreError` — 읽기도 쓰기도 거절하고 파일은 덮어쓰지 않는다. 덮어쓰면 다른 저장소의 값이 함께 사라진다.
"""
import json
import os
import tempfile
import threading
import time

import wdhome

_LOCK = threading.Lock()
_DELETED_KEEP = 50                  # 저장소마다 지운 기록을 이만큼만 둔다(최근 것)
_FAV = "favorites.json"
_DEL = "deleted.json"
_ASK = "asked.json"


class StoreError(Exception):
    """저장 파일이 깨짐 — 화면에는 500 으로 나간다(메시지가 곧 안내 글이다)."""


def store_dir() -> str:
    """저장 폴더. 시험은 이 함수 하나를 `tmp_path` 로 바꾼다."""
    return wdhome.path("gitbench")


def _path(name: str) -> str:
    return os.path.join(store_dir(), name)


def _broken(p: str) -> StoreError:
    return StoreError(f"{'답을 못 들은 쓰기를 적은' if os.path.basename(p) == _ASK else '즐겨찾기'} 파일이 깨짐 — {p} 를 고치거나 지운다")


def _ok_fav(v) -> bool:
    return isinstance(v, dict) and all(isinstance(k, str) and isinstance(x, list) and all(isinstance(r, str) for r in x)
                                       for k, x in v.items())


def _ok_del(v) -> bool:
    return isinstance(v, dict) and all(
        isinstance(k, str) and isinstance(x, list)
        and all(isinstance(r, dict) and all(isinstance(r.get(f), str) for f in ("name", "sha", "at")) for r in x)
        for k, x in v.items())


def _ok_ask(v) -> bool:
    return isinstance(v, dict) and all(
        isinstance(k, str) and isinstance(r, dict) and all(isinstance(r.get(f), str) for f in ("id", "act", "at", "name", "sha"))
        and isinstance(r.get("ts"), (int, float)) and isinstance(r.get("form"), dict) and isinstance(r.get("fresh"), bool) for k, r in v.items())


def _load(name: str, ok) -> dict:
    p = _path(name)
    try:
        with open(p, encoding="utf-8") as f:
            data = json.load(f)
    except FileNotFoundError:
        return {}
    except (OSError, ValueError):                      # JSON 이 아니거나(UnicodeDecodeError 도 ValueError) 못 읽음
        raise _broken(p) from None
    if not ok(data):
        raise _broken(p)
    return data


def _save(name: str, data: dict) -> None:
    d = store_dir()
    os.makedirs(d, mode=0o700, exist_ok=True)
    os.chmod(d, 0o700)
    fd, tmp = tempfile.mkstemp(dir=d, prefix="." + name + ".")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False)
        os.chmod(tmp, 0o600)
        os.replace(tmp, _path(name))
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def favorites(key: str) -> list[str]:
    with _LOCK:
        return list(_load(_FAV, _ok_fav).get(key, []))


def set_favorite(key: str, ref: str, on: bool) -> list[str]:
    """그 저장소의 새 즐겨찾기 목록. 켜면 끝에 더하고(이미 있으면 그대로), 끄면 뺀다. 바뀐 것이 없으면 쓰지 않는다."""
    with _LOCK:
        data = _load(_FAV, _ok_fav)
        cur = list(data.get(key, []))
        new = (cur if ref in cur else cur + [ref]) if on else [r for r in cur if r != ref]
        if new != cur:
            data[key] = new
            _save(_FAV, data)
        return new


def deleted(key: str) -> list[dict]:
    """지운 브랜치 기록(최근이 앞) — `{name, sha, at}`."""
    with _LOCK:
        return [dict(r) for r in _load(_DEL, _ok_del).get(key, [])]


def add_deleted(key: str, name: str, sha: str) -> None:
    """맨 앞에 더한다. 같은 이름·sha 짝이 이미 있으면 그것을 빼고 하나만 남긴다(맨 앞으로 옮김)."""
    with _LOCK:
        data = _load(_DEL, _ok_del)
        row = {"name": name, "sha": sha, "at": time.strftime("%Y-%m-%dT%H:%M:%S")}
        rest = [r for r in data.get(key, []) if not (r["name"] == name and r["sha"] == sha)]
        data[key] = ([row] + rest)[:_DELETED_KEEP]
        _save(_DEL, data)


def drop_deleted(key: str, name: str, sha: str) -> None:
    """이름과 sha 가 둘 다 맞는 기록만 뺀다(되살린 뒤)."""
    with _LOCK:
        data = _load(_DEL, _ok_del)
        cur = data.get(key, [])
        new = [r for r in cur if not (r["name"] == name and r["sha"] == sha)]
        if new != cur:
            data[key] = new
            _save(_DEL, data)


def asked(key: str) -> dict | None:
    """그 저장소에 시켰고 됐는지 모르는 쓰기, 없으면 None."""
    with _LOCK:
        return _load(_ASK, _ok_ask).get(key)


def ask_begin(key: str, row: dict) -> dict | None:
    """`row` 를 적는다. 이미 하나가 있으면 그것을 돌려주고 안 적는다. 그 지운 기록이 전부터 있으면 `fresh` 를 끈다 — 같은 잠금 안에서 봐, 앞의 지우기가
    남긴 기록을 새것으로 알고 거두지 않는다."""
    with _LOCK:
        data = _load(_ASK, _ok_ask)
        if key in data:
            return data[key]
        if row["fresh"] and any((d["name"], d["sha"]) == (row["name"], row["sha"]) for d in _load(_DEL, _ok_del).get(key, [])):
            row["fresh"] = False
        data[key] = row
        _save(_ASK, data)
        return None


def ask_end(key: str, id: str) -> None:
    """그 번호의 것만 뺀다."""
    with _LOCK:
        data = _load(_ASK, _ok_ask)
        if data.get(key, {}).get("id") == id:
            del data[key]
            _save(_ASK, data)
