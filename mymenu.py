"""mymenu — 개인 모드 「내 메뉴」 저장값의 적재·저장·데우기(이슈 #1647 설계 6.2·6.3).

키는 `KEY = "menu.mine"`, 값은 고른 화면 경로 문자열 배열 JSON 이다. `people.pref_get`/`pref_set` 으로 읽고 쓰고,
개인 모드에서는 `setting` 표 한 행이다. 읽기는 `ui` 의 프로세스 캐시(`ui._MINE`)다 — 콘솔 기동과 저장 직후 이
모듈이 `ui.set_mine` 으로 캐시를 갈아 끼운다.

적재는 관대하다(행 없음·깨진 JSON·배열 아님은 빈 목록, 문자열 아닌 칸은 버리고, 겹치면 앞 것만, 꺼진 플러그인
화면 같은 모르는 경로는 남긴다). 저장은 엄격하다 — 하나라도 걸리면 한 행도 안 쓴다. 받는 경로는 지금 모집단
(`hotkeys.screens()`), 지금 저장값, 직전 저장값(`_PREV`)에 든 경로다. `/search`·바로가기(`ext:*`·바깥 주소)·겹침·빈
글자는 거절한다. 빈 목록은 받는다(「모두 빼기」 뒤 저장 — 결과는 0칸, 곧 지금 메뉴다).

직전 저장값은 저장이 덮어쓴 값 하나를 프로세스 메모리에 둔다. 되돌리기가 방금 뺀 꺼진 플러그인 경로를 다시 쓸 수
있게 받는 경로에 넣고, 저장 뒤 토스트의 「되돌리기」가 보낼 목록이 된다. 콘솔을 다시 띄우면 사라진다.

첫 화면(이슈 #20010)은 `HOME_KEY = "menu.home"` 한 행(경로 글자, 빈 값은 고르지 않음 — 지금 화면)이다. 내 메뉴 안의 화면만 고를
수 있고 차례와는 따로 논다. 저장은 내 메뉴와 같은 요청에서 같이 쓴다 — 첫 화면이 빠진 내 메뉴를 쓰면 첫 화면도 비운다.

`hotkeys.py` 를 넓히지 않는 까닭: 그 모듈은 경로→글자 사상과 글자 겹침 검사를 들고 있어 순서 있는 경로 배열을
담지 못한다."""
import json
import sqlite3

import hotkeys
import people
import tracker
import ui

KEY = "menu.mine"
HOME_KEY = "menu.home"

# 직전 저장값 — 저장이 덮어쓴 값(판 3 토스트의 「되돌리기」가 읽는다). None 은 「이 프로세스에서 저장한 적 없음」.
_PREV = None
_PREV_HOME = ""         # 직전 저장의 첫 화면 — 되돌리기가 내 메뉴와 함께 돌려놓는다


def _clean(raw):
    """문자열 칸만, 겹치면 앞 것을 남긴 목록."""
    return list(dict.fromkeys(p for p in raw if isinstance(p, str)))


def load(conn):
    """저장값 → 경로 목록(관대). 모르는 경로는 남긴다."""
    raw = people.pref_get(conn, KEY, None, "")
    try:
        val = json.loads(raw) if raw else []
    except (TypeError, ValueError):
        return []
    if not isinstance(val, list):
        return []
    return _clean(val)


def load_home(conn):
    """첫 화면 저장값 — 경로 글자, 없거나 깨졌으면 빈 값(지금 화면)."""
    raw = people.pref_get(conn, HOME_KEY, None, "")
    return raw if isinstance(raw, str) and raw.startswith("/") else ""


def save(conn, paths, home=None):
    """엄격한 저장 — 거절은 `ValueError(이유 한 줄)`, 성공은 쓴 목록. DB 오류(`sqlite3.Error`)는 삼키지 않는다.
    `home` 은 첫 화면이다 — 빈 값은 고르지 않음, 그 밖은 `paths` 안에 든 경로여야 한다. None(받지 않음)이면 지금 첫 화면을
    `paths` 에 남아 있을 때만 둔다."""
    global _PREV, _PREV_HOME
    if not isinstance(paths, list):
        raise ValueError("경로 목록이 아니다")
    current = load(conn)
    allowed = {p for p, _l, _g in hotkeys.screens()} | set(current) | set(_PREV or ())
    seen = set()
    for p in paths:
        if not isinstance(p, str) or not p:
            raise ValueError("빈 칸이나 글자가 아닌 칸이 있다")
        if not p.startswith("/") or p.startswith("//"):
            raise ValueError(f"화면 경로가 아니다: {p}")
        if p == "/search":
            raise ValueError("찾기(/search)는 내 메뉴에 넣지 않는다")
        if p in seen:
            raise ValueError(f"겹친 경로: {p}")
        if p not in allowed:
            raise ValueError(f"모르는 화면: {p}")
        seen.add(p)
    cur_home = load_home(conn)
    if home is None:
        home = cur_home if cur_home in seen else ""
    elif not isinstance(home, str) or (home and home not in seen):
        raise ValueError(f"첫 화면이 내 메뉴에 없다: {home}")
    paths = list(paths)
    people.pref_set(conn, KEY, None, json.dumps(paths, ensure_ascii=False))
    people.pref_set(conn, HOME_KEY, None, home)
    _PREV, _PREV_HOME = current, cur_home
    ui.set_mine(paths)
    ui.set_home(home)
    return paths


def warm(conn=None):
    """DB → ui 캐시. DB 실패는 삼키고 캐시를 종전대로 둔다(콘솔 기동이 설정 하나 때문에 서지 않는다).
    성공이면 True."""
    own = conn is None
    try:
        if own:
            conn = tracker.connect()
        try:
            paths = load(conn)
            home = load_home(conn)
        finally:
            if own:
                conn.close()
    except sqlite3.Error:
        return False
    ui.set_mine(paths)
    ui.set_home(home)
    return True
