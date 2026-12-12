"""mymenu — 개인 모드 「내 메뉴」 저장값의 적재·저장·데우기(이슈 #1647 설계 6.2·6.3).

키는 `KEY = "menu.mine"`, 값은 고른 화면 경로 문자열 배열 JSON 이다. `people.pref_get`/`pref_set` 으로 읽고 쓰고,
개인 모드에서는 `setting` 표 한 행이다. 읽기는 `ui` 의 프로세스 캐시(`ui._MINE`)다 — 콘솔 기동과 저장 직후 이
모듈이 `ui.set_mine` 으로 캐시를 갈아 끼운다.

적재는 관대하다(깨진 JSON·배열 아님은 빈 목록 — 행 없음은 아래 기본 메뉴, 문자열 아닌 칸은 버리고, 겹치면 앞 것만, 꺼진 플러그인
화면 같은 모르는 경로는 남긴다). 저장은 엄격하다 — 하나라도 걸리면 한 행도 안 쓴다. 받는 경로는 지금 모집단
(`hotkeys.screens()`), 지금 저장값, 직전 저장값(`_PREV`)에 든 경로다. `/search`·바로가기(`ext:*`·바깥 주소)·겹침·빈
글자는 거절한다. 빈 목록은 받는다(「모두 빼기」 뒤 저장 — 결과는 0칸, 곧 지금 메뉴다).

직전 저장값은 저장이 덮어쓴 값 하나를 프로세스 메모리에 둔다. 되돌리기가 방금 뺀 꺼진 플러그인 경로를 다시 쓸 수
있게 받는 경로에 넣고, 저장 뒤 토스트의 「되돌리기」가 보낼 목록이 된다. 콘솔을 다시 띄우면 사라진다.

첫 화면(이슈 #20010)은 `HOME_KEY = "menu.home"` 한 행(경로 글자, 빈 값은 고르지 않음 — 이슈 화면, #20145 판 2)이다. 내 메뉴 안의 화면만 고를
수 있고 차례와는 따로 논다. 저장은 내 메뉴와 같은 요청에서 같이 쓴다 — 첫 화면이 빠진 내 메뉴를 쓰면 첫 화면도 비운다.

기본 메뉴(이슈 #20203) — `menu.mine` **행이 없을 때만** 사이트 설정 `[menu] default`, 그것도 없으면 코드 기본값
(`DEFAULT_MENU`)이 내 메뉴가 된다. 행이 있으면 빈 목록(`"[]"`, 「모두 빼기」 뒤 저장)이어도 저장값이 이긴다 — 행 없음과 빈
값은 `people.pref_get` 의 기본값 자리에 `None` 을 넘겨 가른다. 첫 화면도 같은 순서(`[menu] home` → `DEFAULT_HOME`)이되 두 행이 다
없을 때만 기본값으로 간다 — 첫 화면 없이 내 메뉴를 저장한 사람(`menu.home` 이 빈 값)을 기본 첫 화면이 덮지 않는다. 사이트 값의
꼴이 틀리면(글자 배열·글자가 아님) 그 키만 버리고 다음 차례로 가며 stderr 에 한 줄 남긴다 — 콘솔은 선다. 환경변수 차례는
없다(목록을 환경변수에 담기 어렵다). 숨길 화면(`[menu] hide`)은 `apply_site_hide` 가 `ui.apply_hidden` 으로 모집단에서 걷는다.

「도구 모두」 차례와 숨김(이슈 #20252)은 `TOOLS_KEY = "menu.tools"` 한 행이다 — `{"order": [[묶음 경로, [화면 경로…]]…], "hide":
[화면 경로…]}` JSON. 적재는 관대하고(깨지면 빈 차례·빈 숨김 — 지금 묶음 그대로) 저장은 엄격하다(꼴·겹침·모르는 묶음과 화면·숨길 수
없는 화면(`ui.NEVER_HIDE`)은 거절, 내 메뉴와 같은 요청에서 둘 다 재고 나서 쓴다). `save` 의 `tools` 를 안 주면(`KEEP`) 행을 그대로
두고, None 이면 행을 지워 기본 차례로 돌아간다. 사이트 숨김은 모집단에서 화면을 걷으므로 사람 차례보다 먼저다(`ui.tools_groups`).

`hotkeys.py` 를 넓히지 않는 까닭: 그 모듈은 경로→글자 사상과 글자 겹침 검사를 들고 있어 순서 있는 경로 배열을
담지 못한다."""
import json
import sqlite3
import sys

import hotkeys
import people
import sitecfg
import tracker
import ui

KEY = "menu.mine"
HOME_KEY = "menu.home"
TOOLS_KEY = "menu.tools"
KEEP = object()         # `save(tools=KEEP)` — 「도구 모두」 행을 건드리지 않는다

# 코드 기본값(이슈 #20203) — 새로 깐 관제소가 처음 뜰 때의 내 메뉴와 첫 화면. 공개판에 그대로 실린다. 지금(`/`)은 일부러 뺐다
# (사용자 결정) — 그 화면은 이슈 화면으로 합쳤다(#20145 판 2, `RETIRED`).
DEFAULT_MENU = ("/issues", "/decisions", "/merge", "/infra", "/dashboard")
DEFAULT_HOME = "/issues"

_WARNED = set()         # 같은 사이트 값 경고를 한 번만 찍는다(적재는 기동·저장·화면마다 돈다)

# 직전 저장값 — 저장이 덮어쓴 값(판 3 토스트의 「되돌리기」가 읽는다). None 은 「이 프로세스에서 저장한 적 없음」.
_PREV = None
_PREV_HOME = ""         # 직전 저장의 첫 화면 — 되돌리기가 내 메뉴와 함께 돌려놓는다
# 직전 저장이 「도구 모두」를 바꿨으면 그 전 행 글(행이 없었으면 빈 글), 안 바꿨으면 `KEEP` — 되돌리기가 함께 보낸다
_PREV_TOOLS = KEEP


# 메뉴에서 빠진 화면 — 저장값에 남아 있어도 읽을 때 버린다. 「지금」(`/`)은 이슈 화면으로 합쳤다(#20145 판 2 판단 45).
# 「모르는 경로는 남긴다」(꺼진 플러그인 화면)와 다르다 — 다시 켜질 일이 없어 「플러그인 꺼짐」 행으로 세우면 안 된다.
RETIRED = ("/",)


def _clean(raw):
    """문자열 칸만, 걷힌 화면(`RETIRED`)은 빼고, 겹치면 앞 것을 남긴 목록."""
    return list(dict.fromkeys(p for p in raw if isinstance(p, str) and p not in RETIRED))


def _warn(msg):
    if msg not in _WARNED:
        _WARNED.add(msg)
        print(f"[menu] {msg}", file=sys.stderr)


def _site_paths(key):
    """사이트 설정 `[menu] <key>` 의 경로 목록 — 없으면 None, 글자 배열이 아니면 경고하고 None."""
    v = sitecfg.get(f"menu.{key}")
    if v is None:
        return None
    if not isinstance(v, list) or not all(isinstance(p, str) for p in v):
        _warn(f"site.toml 의 [menu] {key} 는 화면 경로 글자 배열이어야 한다 — 버리고 다음 차례로 간다: {v!r}")
        return None
    return v


def default_menu():
    """행이 없을 때의 내 메뉴 — 사이트 `[menu] default`, 없거나 꼴이 틀리면 `DEFAULT_MENU`. 모르는 경로는 저장값처럼 남긴다."""
    got = _site_paths("default")
    return _clean(got) if got is not None else list(DEFAULT_MENU)


def default_home():
    """두 행이 다 없을 때의 첫 화면 — 사이트 `[menu] home`(빈 값은 고르지 않음 — 이슈 화면), 없거나 꼴이 틀리면 `DEFAULT_HOME`."""
    v = sitecfg.get("menu.home")
    if v is None:
        return DEFAULT_HOME
    if not isinstance(v, str) or (v and not v.startswith("/")):
        _warn(f"site.toml 의 [menu] home 은 화면 경로 글자(빈 값은 이슈 화면)여야 한다 — 버리고 코드 기본값으로 간다: {v!r}")
        return DEFAULT_HOME
    return v


def site_hide():
    """사이트 `[menu] hide` — 없거나 꼴이 틀리면 빈 목록."""
    return _clean(_site_paths("hide") or [])


def apply_site_hide():
    """사이트가 숨긴 화면을 모집단에서 걷는다(이슈 #20203). 플러그인 메뉴를 실은 뒤, 단축키·내 메뉴 데우기 전에 한 번 부른다.
    이슈(`/issues`)·설정(`/settings`)과 옛 지금(`/`)은 받지 않고 경고한다."""
    refused = ui.apply_hidden(site_hide())
    if refused:
        _warn(f"site.toml 의 [menu] hide 에서 숨길 수 없는 화면을 뺐다(돌아갈 길이 사라진다): {', '.join(map(str, refused))}")


def load(conn):
    """저장값 → 경로 목록(관대). 모르는 경로는 남긴다. 행이 없으면 기본 메뉴(`default_menu`), 행이 있으면 빈 목록이어도 그 값이다."""
    raw = people.pref_get(conn, KEY, None, None)
    if raw is None:
        return default_menu()
    try:
        val = json.loads(raw) if raw else []
    except (TypeError, ValueError):
        return []
    if not isinstance(val, list):
        return []
    return _clean(val)


def load_home(conn):
    """첫 화면 저장값 — 경로 글자, 없거나 깨졌거나 걷힌 화면(`RETIRED` — 옛 「지금」)이면 빈 값(이슈 화면). `menu.home`·`menu.mine`
    두 행이 다 없으면 기본 첫 화면(`default_home`) — 내 메뉴만 저장돼 있으면 첫 화면을 고르지 않은 것이다."""
    raw = people.pref_get(conn, HOME_KEY, None, None)
    if raw is None:
        raw = default_home() if people.pref_get(conn, KEY, None, None) is None else ""
    return raw if isinstance(raw, str) and raw.startswith("/") and raw not in RETIRED else ""


def _parse_tools(raw):
    """`menu.tools` 행 글 → `(차례, 숨김)` — 관대하다. 깨졌거나 꼴이 틀린 칸은 버린다."""
    try:
        val = json.loads(raw) if raw else {}
    except (TypeError, ValueError):
        return [], []
    if not isinstance(val, dict):
        return [], []
    order, seen = [], set()
    for e in val.get("order") if isinstance(val.get("order"), list) else []:
        if (isinstance(e, list) and len(e) == 2 and isinstance(e[0], str) and isinstance(e[1], list)
                and e[0] not in seen):
            seen.add(e[0])
            order.append((e[0], _clean(e[1])))
    hide = val.get("hide")
    return order, _clean(hide if isinstance(hide, list) else [])


def load_tools(conn):
    """「도구 모두」 사람 차례 `(차례 [(묶음 경로, [화면 경로…])], 숨김 [화면 경로])`. 행이 없으면 둘 다 빈 목록(지금 묶음 그대로)."""
    return _parse_tools(people.pref_get(conn, TOOLS_KEY, None, ""))


def _check_tools(conn, tools):
    """엄격한 검사 → 저장할 JSON 글. 거절은 `ValueError(이유 한 줄)`. 받는 묶음은 지금 `NAV` 묶음과 지금·직전 저장값의 묶음,
    받는 화면은 지금 모집단과 지금·직전 저장값의 화면이다(꺼진 플러그인 화면을 되돌리기가 다시 쓸 수 있게 — `save` 와 같은 규칙)."""
    if not isinstance(tools, dict) or set(tools) - {"order", "hide"}:
        raise ValueError("「도구 모두」 꼴이 아니다")
    order, hide = tools.get("order", []), tools.get("hide", [])
    if not isinstance(order, list) or not isinstance(hide, list):
        raise ValueError("「도구 모두」 꼴이 아니다")
    have = [load_tools(conn)]
    if isinstance(_PREV_TOOLS, str):
        have.append(_parse_tools(_PREV_TOOLS))
    groups = {g for g, _l, _i in ui.NAV} | {g for o, _h in have for g, _ps in o}
    allowed = ({p for p, _l, _g in hotkeys.screens()} | {p for o, _h in have for _g, ps in o for p in ps}
               | {p for _o, h in have for p in h})
    seen_g, seen = set(), set()
    for e in order:
        if not (isinstance(e, list) and len(e) == 2 and isinstance(e[0], str) and isinstance(e[1], list)):
            raise ValueError("「도구 모두」 묶음 꼴이 아니다")
        g, ps = e
        if g in seen_g:
            raise ValueError(f"겹친 묶음: {g}")
        if g not in groups:
            raise ValueError(f"모르는 묶음: {g}")
        seen_g.add(g)
        for p in ps:
            if not isinstance(p, str) or not p:
                raise ValueError("빈 칸이나 글자가 아닌 칸이 있다")
            if p in seen:
                raise ValueError(f"겹친 경로: {p}")
            if p not in allowed:
                raise ValueError(f"모르는 화면: {p}")
            seen.add(p)
    hseen = set()
    for p in hide:
        if not isinstance(p, str) or not p or p in hseen:
            raise ValueError("숨김 목록이 깨졌다")
        if p in ui.NEVER_HIDE:
            raise ValueError(f"숨길 수 없는 화면: {p}")
        if p not in allowed:
            raise ValueError(f"모르는 화면: {p}")
        hseen.add(p)
    return json.dumps({"order": order, "hide": hide}, ensure_ascii=False)


def save(conn, paths, home=None, tools=KEEP):
    """엄격한 저장 — 거절은 `ValueError(이유 한 줄)`, 성공은 쓴 목록. DB 오류(`sqlite3.Error`)는 삼키지 않는다.
    `home` 은 첫 화면이다 — 빈 값은 고르지 않음, 그 밖은 `paths` 안에 든 경로여야 한다. None(받지 않음)이면 지금 첫 화면을
    `paths` 에 남아 있을 때만 둔다. `tools` 는 「도구 모두」 차례와 숨김(`{"order", "hide"}`, 이슈 #20252) — `KEEP` 이면 그대로,
    None 이면 행을 지운다(기본 차례). 둘 다 잰 뒤에 쓴다 — 하나라도 걸리면 한 행도 안 쓴다."""
    global _PREV, _PREV_HOME, _PREV_TOOLS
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
    tools_raw = None if tools is KEEP or tools is None else _check_tools(conn, tools)
    paths = list(paths)
    old_tools = people.pref_get(conn, TOOLS_KEY, None, "")
    people.pref_set(conn, KEY, None, json.dumps(paths, ensure_ascii=False))
    people.pref_set(conn, HOME_KEY, None, home)
    if tools is None:
        people.pref_clear(conn, TOOLS_KEY, None)
    elif tools is not KEEP:
        people.pref_set(conn, TOOLS_KEY, None, tools_raw)
    _PREV, _PREV_HOME = current, cur_home
    _PREV_TOOLS = KEEP if tools is KEEP else old_tools
    ui.set_mine(paths)
    ui.set_home(home)
    if tools is not KEEP:
        ui.set_tools(*_parse_tools(tools_raw or ""))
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
            tools = load_tools(conn)
        finally:
            if own:
                conn.close()
    except sqlite3.Error:
        return False
    ui.set_mine(paths)
    ui.set_home(home)
    ui.set_tools(*tools)
    return True
