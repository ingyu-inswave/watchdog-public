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

「도구 모두」 차례와 숨김(이슈 #20252)은 `TOOLS_KEY = "menu.tools"` 한 행이다 — `{"order": [[묶음 열쇠, [화면 경로…]]…], "hide":
[화면 경로…]}` JSON. 적재는 관대하고(깨지면 빈 차례·빈 숨김 — 지금 묶음 그대로) 저장은 엄격하다(꼴·겹침·모르는 묶음과 화면·숨길 수
없는 화면(`ui.NEVER_HIDE`)은 거절, 내 메뉴와 같은 요청에서 둘 다 재고 나서 쓴다). `save` 의 `tools` 를 안 주면(`KEEP`) 행을 그대로
두고, None 이면 행을 지워 기본 차례로 돌아간다. 사이트 숨김은 모집단에서 화면을 걷으므로 사람 차례보다 먼저다(`ui.tools_groups`).

묶음 고치기(이슈 #20514)는 같은 행을 넓힌다. `order` 의 차례가 묶음 차례이고, `names`(묶음 열쇠 → 내 이름)와 `gone`(지운 공장 묶음 열쇠)은
비지 않을 때만 싣는다 — 묶음을 안 고친 저장은 옛 꼴과 글자가 같다. 새 묶음 열쇠는 `+n`(`ui.NEW_GROUP_RE`)이고 화면이 저장값과 초안의
최댓값 + 1 로 짓는다(세는 수는 저장하지 않는다). 서는 묶음은 1개 이상 `GROUP_MAX` 이하다. 이름 하나의 꼴은 `norm_group`, 다른 묶음·화면
이름과의 겹침은 `group_clashes` 가 재고 화면 스크립트와 같은 판정이어야 한다(두 시험이 `tests/group_name_cases.json` 을 함께 읽는다). 겹침은
화면 이름 초안까지 읽은 뒤 `save` 가 재며 이번 저장이 새로 만든 겹침만 거절한다 — 업데이트가 같은 이름의 화면을 더했을 때 메뉴를 못 고치게
되면 안 된다. 직전 저장값에 있던 겹침도 새것이 아니다(되돌리기가 막히지 않게).

메뉴 이름(이슈 #20485 판 3 4-5)은 `NAMES_KEY = "menu.names"` 한 행이다 — JSON 객체이고 두 칸 `name`(경로 → 메뉴 이름)·`tab`(경로 → 하단 탭 짧은 이름)을 든다.
이름은 `NAME_MAX`(12)자, 짧은 이름은 `TAB_MAX`(4)자까지(코드포인트, 정규화 뒤 — `norm_name`, 화면 `web/mymenu.js` 의 `normName` 과 같다).
적재는 관대하고(깨지면 빈 이름 — 공장 이름 그대로) 저장은 엄격하다: 꼴·길이·겹침(`clashes`)·모르는 화면은 거절하고, 공장 이름과
같은 이름과 제 메뉴 이름과 같은 짧은 이름은 담지 않으며(공장 이름으로 돌아간다), 두 칸이 다 비면 행을 지운다. 짧은 이름은 모집단 안
어느 경로든 받는다 — 하단 탭 앞 넷에서 밀려나도 지우지 않고 남겨 두었다가 다시 들면 선다(결정 20485.23). 겹침은 앞 넷에 서는 짧은
이름끼리와 화면 이름만 견준다. 저장은 내 메뉴·첫 화면·「도구 모두」와 한 요청에서 다 잰 뒤에 쓰고, 덮어쓴 행 글은 `_PREV_NAMES` 에 남겨
토스트 「되돌리기」가 보낸다. 받는 경로는 모집단 + 지금·직전 저장값에 든 경로다(꺼진 플러그인 화면 이름이 남는다).

팀에 건 이름(이슈 #20622)은 팀 사본(`teamnames.rows`)과 저장값을 `_hear` 에서 합쳐 `ui` 캐시에 듣는 이름만 넣는다 — 메뉴를 그리는 쪽은 따로
모른다. 저장값 읽개(`load_names`·`load_tools`)는 늘 내 값만 낸다. 팀 행이 있는 칸의 내 이름은 `team_seats` 가 든다.

`hotkeys.py` 를 넓히지 않는 까닭: 그 모듈은 경로→글자 사상과 글자 겹침 검사를 들고 있어 순서 있는 경로 배열을
담지 못한다."""
import json
import sqlite3
import sys
import unicodedata

import driver
import hotkeys
import people
import sitecfg
import tracker
import ui

KEY = "menu.mine"
HOME_KEY = "menu.home"
TOOLS_KEY = "menu.tools"
NAMES_KEY = "menu.names"
KEEP = object()         # `save(tools=KEEP)` — 「도구 모두」 행을 건드리지 않는다. `names=KEEP` 도 같다(메뉴 이름 행)
NAME_MAX = 12           # 메뉴 이름 상한(코드포인트) — 안전 막이라 설정 항목이 아니다
GROUP_MAX = 8           # 서는 묶음 상한(이슈 #20514) — 안전 막이라 설정 항목이 아니다
TAB_MAX = 4             # 하단 탭 짧은 이름 상한 — 360 폭 칸에 한글 4자가 한 줄이다
FIXED_TAB_WORDS = ("검색", "메뉴")      # 하단 탭에 늘 서는 두 칸의 글 — 이름이 같으면 두 칸을 못 가른다

# 코드 기본값(이슈 #20203) — 새로 깐 관제소가 처음 뜰 때의 내 메뉴와 첫 화면. 공개판에 그대로 실린다. 지금(`/`)은 일부러 뺐다
# (사용자 결정) — 그 화면은 이슈 화면으로 합쳤다(#20145 판 2, `RETIRED`).
DEFAULT_MENU = ("/issues", "/decisions", "/merge", "/infra", "/dashboard")
DEFAULT_HOME = "/issues"

_WARNED = set()         # 같은 사이트 값 경고를 한 번만 찍는다(적재는 기동·저장·화면마다 돈다)

# 직전 저장값 — 저장이 덮어쓴 값(판 3 토스트의 「되돌리기」가 읽는다). None 은 「이 프로세스에서 저장한 적 없음」.
_PREV = None
_TEAM = {"name": {}, "group": {}}     # `team_seats` 캐시
_PREV_HOME = ""         # 직전 저장의 첫 화면 — 되돌리기가 내 메뉴와 함께 돌려놓는다
# 직전 저장이 「도구 모두」(묶음 고침 포함)를 바꿨으면 그 전 행 글(행이 없었으면 빈 글), 안 바꿨으면 `KEEP` — 되돌리기가 함께 보낸다
_PREV_TOOLS = KEEP
# 직전 저장이 메뉴 이름을 바꿨으면 그 전 행 글(행이 없었으면 빈 글), 안 바꿨으면 `KEEP`
_PREV_NAMES = KEEP


# 메뉴에서 빠진 화면 — 저장값에 남아 있어도 읽을 때 버린다. 「지금」(`/`)은 이슈 화면으로 합쳤다(#20145 판 2 판단 45).
# 내 요청(`/requests`)은 이슈 목록의 「내 요청」 칩으로 합쳤다(#20558).
# 「모르는 경로는 남긴다」(꺼진 플러그인 화면)와 다르다 — 다시 켜질 일이 없어 「플러그인 꺼짐」 행으로 세우면 안 된다.
RETIRED = ("/", "/requests")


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
    이슈(`/issues`)·설정(`/settings`)과 옛 지금(`/`)은 받지 않고 경고한다. 숨김을 다 건 뒤 「대신」 등록을 정리한다(`ui.settle_instead`,
    이슈 #20686) — 대신할 화면이 숨었는지를 알아야 어느 쪽이 설지 정한다."""
    hide = site_hide()
    if not driver.uses_claude():                     # Claude 계정 화면(개인 플러그인)은 Claude 를 쓸 때만 메뉴에 선다(이슈 #20632)
        hide = [*hide, "/infra/claude"]
    refused = ui.apply_hidden(hide)
    if refused:
        _warn(f"site.toml 의 [menu] hide 에서 숨길 수 없는 화면을 뺐다(돌아갈 길이 사라진다): {', '.join(map(str, refused))}")
    ui.settle_instead()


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
    """`menu.tools` 행 글 → `(차례, 숨김, 묶음 이름, 지운 묶음)` — 관대하다. 깨졌거나 꼴이 틀린 칸은 버린다. 이름 없는 새 묶음(`+n`)과 차례에
    자리가 없는 새 묶음의 이름, 차례와 겹친 지움, 지운 묶음의 이름도 버린다. 모르는 공장 열쇠는 남긴다(그릴 때 건너뛴다)."""
    try:
        val = json.loads(raw) if raw else {}
    except (TypeError, ValueError):
        val = {}
    if not isinstance(val, dict):
        val = {}

    def part(key, kind):
        return val[key] if isinstance(val.get(key), kind) else kind()
    names = {g: v for g, v in part("names", dict).items() if isinstance(v, str) and v}
    order, seen = [], set()
    for e in part("order", list):
        if (isinstance(e, list) and len(e) == 2 and isinstance(e[0], str) and isinstance(e[1], list) and e[0] not in seen
                and (not e[0].startswith("+") or (ui.NEW_GROUP_RE.fullmatch(e[0]) and e[0] in names))):
            seen.add(e[0])
            order.append((e[0], _clean(e[1])))
    gone = list(dict.fromkeys(g for g in part("gone", list) if isinstance(g, str) and not g.startswith("+") and g not in seen))
    names = {g: v for g, v in names.items() if (g in seen if g.startswith("+") else g not in gone)}
    return order, _clean(part("hide", list)), names, gone


def load_tools(conn):
    """「도구 모두」 사람 차례 `(차례 [(묶음 열쇠, [화면 경로…])], 숨김 [화면 경로], 묶음 이름 {열쇠: 이름}, 지운 묶음 [열쇠])` — `ui.set_tools` 의
    인자 차례 그대로다. 행이 없으면 다 비었다(지금 묶음 그대로)."""
    return _parse_tools(people.pref_get(conn, TOOLS_KEY, None, ""))


def _prev_tools(current):
    """직전 저장 앞의 「도구 모두」 값(`_parse_tools` 꼴) — 직전 저장이 안 바꿨으면 `current`."""
    return _parse_tools(_PREV_TOOLS) if isinstance(_PREV_TOOLS, str) else current


def norm_group(raw, own=""):
    """사람이 쓴 묶음 이름 하나의 꼴 검사 → 정규화한 이름(`norm_name`). `own` 은 그 묶음의 공장 이름, 새 묶음은 빈 글이다. 공장 묶음을 비우면
    빈 글(공장 이름으로 돌아간다)이고, 거절은 `ValueError(이유 한 줄)` 이다. 겹침은 보지 않는다(`group_clashes`)."""
    v = norm_name(raw)
    if len(v) > NAME_MAX:
        raise ValueError(f"{NAME_MAX}자까지 적는다")
    if not v and not own:
        raise ValueError("새 묶음은 이름이 있어야 한다 — 적거나 Esc 로 걷는다")
    if v.endswith("묶음"):                      # 메뉴의 묶음 머리가 「X 묶음」이다 — 받으면 「운영 묶음 묶음」으로 선다
        raise ValueError("끝의 「묶음」은 저절로 붙는다 — 빼고 적는다")
    return v


def group_clashes(groups, screens):
    """내가 지은 묶음 이름이 서는 다른 묶음이나 화면과 같은 글(대소문자 없이)인 자리 `[(겹친 글, 묶음 열쇠, "group"|"screen", 상대 열쇠)]` —
    묶음 차례로, 한 묶음 안에서는 묶음 겹침이 먼저다. `groups` 는 서는 묶음 `[(열쇠, 지금 이름, 공장 이름)]`, `screens` 는 모집단 화면의
    `{경로: 지금 이름}` 이고 캐시를 보지 않는다. 공장 이름 그대로인 묶음은 지은 것이 아니라 보지 않는다(공장 이름의 겹침은 제품 몫이고 `tests/test_menu_golden.py` 가 막는다)."""
    out = []
    for key, name, own in groups:
        low = name.casefold()
        if low == own.casefold():
            continue
        out += [(name, key, "group", k) for k, n, _own in groups if k != key and n.casefold() == low]
        out += [(name, key, "screen", p) for p, n in screens.items() if n.casefold() == low]
    return out


def group_clash_text(clash):
    """`group_clashes` 한 줄의 거절 글 — 고치는 쪽이 묶음 이름일 때다."""
    v, _key, kind, _other = clash
    if kind == "group":
        return f"「{v}」 묶음이 이미 있다 — 다른 이름을 적는다"
    return f"「{v}」{_iga(v, '은', '는')} 화면 이름이다 — 묶음 이름은 화면 이름과 다르게 적는다"


def _team_groups(names, team):
    """팀 이름이 서는 묶음 열쇠 — 잠겼거나 내 이름(`names`)이 없는 팀 행이다(이슈 #20622)."""
    return {g for g, row in team.get("group", {}).items() if row["mode"] == "lock" or not names.get(g)}


def _tools_clashes(tools, name, team):
    """`(차례, 숨김, 묶음 이름, 지운 묶음)` 과 화면 이름 `name`(경로 → 내 이름)이 함께 섰을 때의 `group_clashes`. `team` 은 팀 행
    (`teamnames.rows`)이고 겹침은 듣는 이름으로 잰다(이슈 #20622). 팀 이름이 서는 묶음은 셋째 칸에 제 이름을 넘겨 지은 것으로 안 세고,
    대신 내 화면 이름이 그 묶음 이름과 같은 자리를 `(화면 이름, 묶음 열쇠, "screen", 경로)` 로 덧붙인다. 팀 값이 있는 칸에서 고른 공장
    이름은 지은 것이지만 공장 이름이 서는 상대와는 재지 않는다(공장 이름끼리는 제품 몫)."""
    order, _hide, names, gone = tools
    factory, fac = {g: lb for g, lb, _ic in ui.NAV}, ui.factory_names()
    teamed = _team_groups(names, team)
    shown, chose = dict(names), set()
    for g, row in team.get("group", {}).items():
        shown[g] = heard(names.get(g, ""), row, factory.get(g))
        if g not in teamed and names[g] == factory.get(g):
            chose.add(g)
    groups = [(g, lb, lb if g in teamed else "" if g in chose else own)
              for g, lb, _ic, own in ui.standing_groups([g for g, _ps in order], shown, gone)]
    rows = team.get("name", {})
    screens = {p: heard(name.get(p, ""), rows.get(p), lb) for p, lb in fac.items()}
    plain_screens = {p for p in fac if p not in rows and not name.get(p)}
    plain_groups = {g for g, _lb, _own in groups if g not in team.get("group", {}) and not names.get(g)}
    out = [c for c in group_clashes(groups, screens)
           if not (c[1] in chose and c[3] in (plain_screens if c[2] == "screen" else plain_groups))]
    mine = [p for p, lb in fac.items() if name.get(p) and (rows[p]["mode"] != "lock" if p in rows else name[p].casefold() != lb.casefold())]
    out += [(screens[p], g, "screen", p) for g, lb, _own in groups if g in teamed
            for p in mine if screens[p].casefold() == lb.casefold()]
    return out


def _tools_team_side(clash, names, name, team):
    """`_tools_clashes` 한 줄에서 팀 이름이 선 쪽과 내가 지은 쪽 `((갈래, 열쇠), (갈래, 열쇠))` — 팀 이름이 안 든 겹침이면 None. `names` 는 내 묶음
    이름, `name` 은 내 화면 이름이다."""
    v, g, kind, other = clash
    teamed = _team_groups(names, team)
    if g in teamed:
        return ("group", g), ("name", other)
    if other in teamed if kind == "group" else _from_team((v, "", other), name, team.get("name", {})):
        return ("group" if kind == "group" else "name", other), ("group", g)
    return None


def _refuse_group_clash(conn, tools_raw, names_raw, team):
    """이번 저장(`tools_raw`·`names_raw` 는 쓸 행 글, 안 바꾸는 쪽은 `KEEP`, 지우는 쪽은 None)이 새로 만든 묶음 이름 겹침을 거절한다. 지금
    저장값과 직전 저장값에 이미 있던 겹침은 받는다(팀 이름이 뒤에 와서 생긴 겹침도 여기 든다). 묶음 이름은 그대로이거나 팀 이름인데 화면
    이름이 와서 부딪쳤으면 화면 이름을 고치는 말로 답한다. `team` 은 팀 행(`teamnames.rows`)이다."""
    cur, cur_name = load_tools(conn), load_names(conn)[0]
    tools = cur if tools_raw is KEEP else _parse_tools(tools_raw)
    name = cur_name if names_raw is KEEP else _parse_names(names_raw)[0]
    prev_name = _parse_names(_PREV_NAMES)[0] if isinstance(_PREV_NAMES, str) else cur_name

    def ident(c):
        return (c[0].casefold(), *c[1:])
    had = {ident(c) for c in _tools_clashes(cur, cur_name, team) + _tools_clashes(_prev_tools(cur), prev_name, team)}
    teamed = _team_groups(tools[2], team)
    for c in _tools_clashes(tools, name, team):
        if ident(c) in had:
            continue
        if c[2] == "screen" and (c[1] in teamed or cur[2].get(c[1]) == c[0]):
            _refuse_clash([(c[0], c[3], "")])
        raise ValueError(group_clash_text(c))


def _stand_count(order, gone):
    """서는 묶음 수 — 차례의 새 묶음과 지우지 않은 지금 공장 묶음. `order` 는 묶음 열쇠 차례다."""
    return sum(1 for g in order if ui.NEW_GROUP_RE.fullmatch(g)) + len({g for g, _l, _i in ui.NAV} - set(gone))


def _check_groups(tools, order, factory, stood, team, kept, skipped):
    """묶음 고치기 칸(`names`·`gone`)의 엄격한 검사 → `(담을 이름, 지운 묶음)`. `order` 는 꼴 검사를 지난 차례의 묶음 열쇠, `factory` 는 받는 공장
    묶음 열쇠(지금 `NAV` 와 저장값의 열쇠)다. 공장 이름과 같은 이름과 비운 이름은 담지 않는다 — 팀 행(`team`)이 있는 묶음은 공장 이름도
    담는다. 잠긴 묶음은 몸 대신 저장된 내 이름(`kept`)을 두고, 몸이 그것과 다르면 `skipped` 에 적는다(이슈 #20622). 겹침은 `save` 가 잰다.
    `stood` 는 저장값에서 이미 서는 묶음 수다 — 사이트가 숨겼던 묶음이 돌아와 상한을 넘었으면 더 늘리는 저장만 거절한다."""
    raw, gone = tools.get("names", {}), tools.get("gone", [])
    if (not isinstance(raw, dict) or not isinstance(gone, list)
            or not all(isinstance(x, str) for x in [*raw, *raw.values(), *gone])):
        raise ValueError("「도구 모두」 꼴이 아니다")
    if len(set(gone)) != len(gone):
        raise ValueError(f"겹친 묶음: {next(g for g in gone if gone.count(g) > 1)}")
    for g in gone:
        if ui.NEW_GROUP_RE.fullmatch(g):
            raise ValueError(f"지운 묶음에는 공장 묶음만 든다: {g}")
        if g not in factory:
            raise ValueError(f"모르는 묶음: {g}")
        if g in order or g in raw:
            raise ValueError(f"지운 묶음에 차례나 이름이 있다: {g}")
    own = {g: lb for g, lb, _ic in ui.NAV}
    new = [g for g in order if ui.NEW_GROUP_RE.fullmatch(g)]
    names = {}
    for g in [*raw, *(g for g in new if g not in raw)]:
        if g not in factory and g not in new:
            raise ValueError(f"모르는 묶음: {g}")
        # 사이트가 숨긴 묶음(저장값에만 남은 열쇠)은 공장 이름을 모른다 — 비운 이름이 새 묶음으로 읽히지 않게 열쇠를 넘긴다
        v = norm_group(raw.get(g, ""), "" if g in new else own.get(g, g))
        if v and (v != own.get(g) or g in team):
            names[g] = v
    for g, row in team.items():
        if row["mode"] != "lock" or g in gone:
            continue
        sent, stored = norm_name(raw.get(g, "")), kept.get(g, "")
        if sent != stored:
            skipped.append(("group", g, sent))
        names.pop(g, None)
        if stored:
            names[g] = stored
    stand = _stand_count(order, gone)
    if not stand:
        raise ValueError("묶음은 하나는 남아야 한다")
    if stand > max(GROUP_MAX, stood):
        raise ValueError(f"묶음은 {GROUP_MAX}개까지 둔다")
    return names, gone


def _check_tools(conn, tools, team, skipped):
    """엄격한 검사 → 저장할 JSON 글. 거절은 `ValueError(이유 한 줄)`. 받는 묶음은 지금 `NAV` 묶음, 지금·직전 저장값의 묶음, 새 묶음 열쇠(`+n`)이고,
    받는 화면은 지금 모집단과 지금·직전 저장값의 화면이다(꺼진 플러그인 화면을 되돌리기가 다시 쓸 수 있게 — `save` 와 같은 규칙).
    `names`·`gone` 이 없는 몸은 묶음 고침 없음이고, 비면 싣지 않는다. 이름 겹침은 여기서 안 본다(`_refuse_group_clash`). `team` 은 묶음의
    팀 행, `skipped` 는 잠겨서 안 쓴 이름을 담을 목록이다."""
    if not isinstance(tools, dict) or set(tools) - {"order", "hide", "names", "gone"}:
        raise ValueError("「도구 모두」 꼴이 아니다")
    order, hide = tools.get("order", []), tools.get("hide", [])
    if not isinstance(order, list) or not isinstance(hide, list):
        raise ValueError("「도구 모두」 꼴이 아니다")
    cur = load_tools(conn)
    have = [cur, _prev_tools(cur)]
    factory = {g for g, _l, _i in ui.NAV} | {g for o, _h, names, gone in have for g in [*(g for g, _ps in o), *names, *gone]
                                             if not g.startswith("+")}
    allowed = ({p for p, _l, _g in hotkeys.screens()} | {p for o, *_rest in have for _g, ps in o for p in ps}
               | {p for _o, h, *_rest in have for p in h})
    seen_g, seen = set(), set()
    for e in order:
        if not (isinstance(e, list) and len(e) == 2 and isinstance(e[0], str) and isinstance(e[1], list)):
            raise ValueError("「도구 모두」 묶음 꼴이 아니다")
        g, ps = e
        if g in seen_g:
            raise ValueError(f"겹친 묶음: {g}")
        if g not in factory and not ui.NEW_GROUP_RE.fullmatch(g):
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
    # 직전 저장값도 센다 — 하나 지운 저장의 「되돌리기」가 상한에 걸리지 않게(겹침 검사와 같은 규칙)
    names, gone = _check_groups(tools, [g for g, _ps in order], factory, max(_stand_count([g for g, _ps in t[0]], t[3]) for t in have),
                                team, cur[2], skipped)
    return json.dumps({"order": order, "hide": hide, **({"names": names} if names else {}), **({"gone": gone} if gone else {})},
                      ensure_ascii=False)


def _parse_names(raw):
    """`menu.names` 행 글 → `(이름, 짧은 이름)` — 관대하다. 깨졌거나 꼴이 틀린 칸·글 아닌 값·빈 값은 버린다."""
    try:
        val = json.loads(raw) if raw else {}
    except (TypeError, ValueError):
        return {}, {}
    if not isinstance(val, dict):
        return {}, {}

    def part(d):
        return {k: v for k, v in d.items() if isinstance(k, str) and isinstance(v, str) and v} if isinstance(d, dict) else {}
    return part(val.get("name")), part(val.get("tab"))


def load_names(conn):
    """메뉴 이름 저장값 `(이름 {경로: 이름}, 짧은 이름 {경로: 짧은 이름})`. 행이 없거나 깨졌으면 둘 다 빈 사전(공장 이름 그대로)."""
    return _parse_names(people.pref_get(conn, NAMES_KEY, None, ""))


def norm_name(raw):
    """사람이 쓴 이름의 정규화(판단 68) — 제어·줄 가름·짝 없는 대리 글자(`Cc·Cs·Zl·Zp`, `mylinks._odd` 와 같은 갈래)가 있으면
    `ValueError`, 아니면 NFC 로 맞추고 공백 덩어리를 한 칸으로 줄여 앞뒤를 자른다. 화면 `normName` 과 같은 결과여야 한다."""
    if any(unicodedata.category(c) in ("Cc", "Cs", "Zl", "Zp") for c in raw):
        raise ValueError("줄바꿈·제어 글자는 넣지 않는다")
    return " ".join(unicodedata.normalize("NFC", raw).split())


def _iga(v, closed="이", opened="가"):
    """글 끝 글자에 맞는 조사 — 한글이면 받침이 있으면 `closed`, 없으면 `opened`, 한글이 아니면 「이(가)」 꼴로 둘 다."""
    c = v[-1:]
    if "\uac00" <= c <= "\ud7a3":
        return closed if (ord(c) - 0xAC00) % 28 else opened
    return f"{closed}({opened})"


def tab_slots(paths):
    """`paths`(내 메뉴 초안) 가운데 모집단에 서고 첫 단계로 못 고르는 화면(`ui.NO_FIRST_TIER`)이 아닌 앞 넷 — 하단 탭 칸."""
    pop = ui.factory_names()
    return [p for p in dict.fromkeys(map(ui.seat_of, paths)) if p in pop and p not in ui.NO_FIRST_TIER][:TAB_MAX]


def clashes(name, tab, paths, team=None):
    """내가 지은 이름·짧은 이름이 다른 화면과 같은 글(대소문자 없이)로 서는 자리 `[(겹친 글, 내가 지은 쪽 경로, 다른 쪽 경로)]` —
    경로 차례(모집단 차례)로, 같은 쌍은 한 번만. 다른 쪽은 모집단 다른 화면의 메뉴 이름(내 이름, 없으면 공장 이름)과 앞 넷(`tab_slots`)에
    서는 하단 탭 이름이고, 하단 탭에 늘 서는 「검색」·「메뉴」(`FIXED_TAB_WORDS`)는 다른 쪽 경로가 빈 글이다. 내 이름이 그 화면의
    공장 이름과 같거나 내 짧은 이름이 제 메뉴 이름과 같으면 지은 것이 아니라 겹침을 보지 않는다. 짧은 이름은 앞 넷 화면 것만 선다.
    공장 이름끼리의 겹침은 제품 몫이라 보지 않는다. 저장 검사(`_check_names`)와 같은 함수다.

    `team` 은 화면의 팀 행 `{경로: 행}` 이고 겹침은 듣는 이름으로 잰다(이슈 #20622). 내가 지은 것은 서 있는 내 이름뿐이다 — 팀 이름과
    잠겨 쉬는 내 이름·짧은 이름은 아니다. 팀 값이 있는 칸에서 고른 공장 이름은 지은 것이지만 공장 이름만 서는 상대와는 재지 않는다."""
    fac = ui.factory_names()
    team = team or {}
    slots = tab_slots(paths)
    rested = {q for q, row in team.items() if row["mode"] == "lock"}
    short = {q: v for q, v in tab.items() if q not in rested}
    n_of = {q: heard(name.get(q, ""), team.get(q), fac[q]) for q in fac}

    def on_tab(q):
        # `ui.tab_name` 과 같은 차례 — 팀 행이 있는 칸은 `_hear` 처럼 듣는 이름이 공장 이름과 다를 때만 메뉴 이름이 선다
        menu = name.get(q) if q not in team else n_of[q] if n_of[q] != fac[q] else ""
        return short.get(q) or menu or ui.tab_label(q, "") or fac[q]
    t_of = {q: on_tab(q) for q in slots}
    fixed = {w.casefold() for w in FIXED_TAB_WORDS}
    out, seen = [], set()
    for p in fac:
        own = "" if p in rested else name.get(p, "")
        chose = own if p in team and own.casefold() == fac[p].casefold() else ""
        mine = []
        if own and (chose or own.casefold() != fac[p].casefold()):
            mine.append(own)
        if p in slots and short.get(p) and short[p].casefold() != n_of[p].casefold():
            mine.append(short[p])
        for v in mine:
            key = v.casefold()
            others = [q for q in fac if q != p and (n_of[q].casefold() == key or (q in t_of and t_of[q].casefold() == key))]
            if v == chose:
                others = [q for q in others if q in team or name.get(q) or short.get(q)]
            if key in fixed:
                others.insert(0, "")
            for q in others:
                if (key, p, q) not in seen:
                    seen.add((key, p, q))
                    out.append((v, p, q))
    return out


def _refuse_clash(found):
    for v, _p, _q in found[:1]:
        raise ValueError(f"「{v}」{_iga(v)} 이미 메뉴에 있다 — 다른 이름을 적는다")


def _from_team(clash, name, team):
    """`clashes` 한 줄의 상대 쪽 글이 팀 이름인가 — 상대 화면에 팀 이름이 서 있고 겹친 글이 그 이름이다."""
    v, _p, q = clash
    row = team.get(q)
    return bool(row) and row["value"].casefold() == v.casefold() and (row["mode"] == "lock" or not name.get(q))


def _check_names(conn, names, paths, team, skipped):
    """엄격한 검사 → 저장할 JSON 글(두 칸이 다 비면 None). 거절은 `ValueError(이유 한 줄)`. 받는 경로는 모집단과 지금·직전 저장값에
    든 경로다. 공장 이름과 같은 이름·제 메뉴 이름과 같은 짧은 이름은 담지 않는다. `paths` 는 내 메뉴 초안이다(앞 넷이 하단 탭 칸).

    `team` 은 화면의 팀 행이다(이슈 #20622). 팀 행이 있는 칸은 공장 이름과 같은 내 이름도 담는다 — 팀 기본값 대신 공장 이름을 고르는 길이다.
    팀 이름과 같은 글은 여기서 안 거른다(거르면 「되돌리기」가 전 이름을 못 돌려놓는다). 잠긴 칸은 몸 대신 저장값을 두고, 몸이 그것과 다르면
    `skipped` 에 적는다. 팀 이름과의 겹침은 저장값(지금·직전)에 이미 있던 것이면 받는다. `names` 가 None(행 지우기)이면 잠긴 칸의 저장값만
    남기고 `skipped` 에는 안 적는다."""
    drop = names is None
    names = {} if drop else names
    if not isinstance(names, dict) or set(names) - {"name", "tab"}:
        raise ValueError("이름 꼴이 아니다")
    fac = ui.factory_names()
    allowed = set(fac)
    for raw in (people.pref_get(conn, NAMES_KEY, None, ""), _PREV_NAMES if isinstance(_PREV_NAMES, str) else ""):
        allowed.update(p for part in _parse_names(raw) for p in part)

    def clean(kind, limit):
        src = names.get(kind, {})
        if not isinstance(src, dict):
            raise ValueError("이름 꼴이 아니다")
        out = {}
        for p, v in src.items():
            if not isinstance(p, str) or not isinstance(v, str):
                raise ValueError("이름 꼴이 아니다")
            v = norm_name(v)
            if len(v) > limit:
                raise ValueError(f"{limit}자까지 적는다")
            if p not in allowed:
                raise ValueError(f"모르는 화면: {p}")
            if v:
                out[p] = v
        return out
    name, tab = clean("name", NAME_MAX), clean("tab", TAB_MAX)
    kept_name, kept_tab = load_names(conn)
    locked = {p for p, row in team.items() if row["mode"] == "lock"}
    for p in (p for p in team if p in locked):
        sent, stored = (name.get(p, ""), tab.get(p, "")), (kept_name.get(p, ""), kept_tab.get(p, ""))
        if sent != stored and not drop:
            skipped.append(("name", p, sent[0] if sent[0] != stored[0] else sent[1]))
        for part, v in zip((name, tab), stored):
            part.pop(p, None)
            if v:
                part[p] = v
    name = {p: v for p, v in name.items() if p in team or v != fac.get(p)}
    # 팀 행이 있는 칸의 짧은 이름은 내 메뉴 이름과 같을 때만 버린다 — 공장 이름 글이어도 팀 이름 대신 서는 값이다
    tab = {p: v for p, v in tab.items() if p in locked or v != (name.get(p) if p in team else name.get(p) or fac.get(p))}
    if not drop:
        prev = _parse_names(_PREV_NAMES) if isinstance(_PREV_NAMES, str) else (kept_name, kept_tab)
        current = load(conn)
        had = {(v.casefold(), p, q) for old in ((kept_name, kept_tab), prev) for v, p, q in clashes(*old, current, team)}
        _refuse_clash([c for c in clashes(name, tab, paths, team)
                       if not (_from_team(c, name, team) and (c[0].casefold(), c[1], c[2]) in had)])
    return json.dumps({"name": name, "tab": tab}, ensure_ascii=False) if name or tab else None


def save(conn, paths, home=None, tools=KEEP, names=KEEP, skipped=None):
    """엄격한 저장 — 거절은 `ValueError(이유 한 줄)`, 성공은 쓴 목록. DB 오류(`sqlite3.Error`)는 삼키지 않는다.
    `home` 은 첫 화면이다 — 빈 값은 고르지 않음, 그 밖은 `paths` 안에 든 경로여야 한다. None(받지 않음)이면 지금 첫 화면을
    `paths` 에 남아 있을 때만 둔다. `tools` 는 「도구 모두」 차례·숨김·묶음 고침(`{"order", "hide", "names", "gone"}`, 이슈 #20252·#20514) — `KEEP` 이면 그대로,
    None 이면 행을 지운다(기본 차례). `names` 는 메뉴 이름(`{"name": {…}, "tab": {…}}`, 이슈 #20485) — `KEEP` 이면 그대로, None 이면
    행을 지운다(공장 이름). 셋 다 잰 뒤에 쓴다 — 하나라도 걸리면 한 행도 안 쓴다.

    팀이 잠근 이름은 몸이 뭐라 하든(행을 지워도) 저장된 내 이름을 그대로 둔다(이슈 #20622). 부른 쪽이 빈 목록 `skipped` 를 주면 그래서
    안 쓴 이름 `("name"|"group", 열쇠, 적은 글)` 을 채운다."""
    global _PREV, _PREV_HOME, _PREV_TOOLS, _PREV_NAMES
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
        # 자리를 이어받은 화면(`ui.seat_of`, 이슈 #20686)으로 저장이 오면 첫 화면도 그쪽으로 옮긴다
        home = next((p for p in (cur_home, ui.seat_of(cur_home)) if p in seen), "")
    elif not isinstance(home, str) or (home and home not in seen):
        raise ValueError(f"첫 화면이 내 메뉴에 없다: {home}")
    import teamnames
    team = teamnames.rows(conn)
    unsaved = []
    if tools is KEEP:
        tools_raw = None
    elif tools is None:                         # 행 지우기 — 잠긴 묶음의 내 이름만 남긴다
        held = {g: v for g, v in load_tools(conn)[2].items() if team["group"].get(g, {}).get("mode") == "lock"}
        tools_raw = json.dumps({"order": [], "hide": [], "names": held}, ensure_ascii=False) if held else None
    else:
        tools_raw = _check_tools(conn, tools, team["group"], unsaved)
    names_raw = None if names is KEEP else _check_names(conn, names, paths, team["name"], unsaved)
    if names is KEEP:                           # 이름은 그대로여도 앞 넷이 바뀌면 짧은 이름이 새로 겹칠 수 있다 — 새로 생긴 겹침만 거절한다
        kept = load_names(conn)
        had = clashes(*kept, current, team["name"])
        _refuse_clash([c for c in clashes(*kept, paths, team["name"]) if c not in had])
    # 묶음 이름의 겹침은 두 몸을 다 읽은 뒤에 잰다 — 묶음 이름만, 화면 이름만 바꾼 저장도 서로 부딪칠 수 있다(이슈 #20514)
    _refuse_group_clash(conn, KEEP if tools is KEEP else tools_raw, KEEP if names is KEEP else names_raw, team)
    paths = list(paths)
    old_tools = people.pref_get(conn, TOOLS_KEY, None, "")
    old_names = people.pref_get(conn, NAMES_KEY, None, "")
    people.pref_set(conn, KEY, None, json.dumps(paths, ensure_ascii=False))
    people.pref_set(conn, HOME_KEY, None, home)
    if tools is not KEEP:
        if tools_raw is None:
            people.pref_clear(conn, TOOLS_KEY, None)
        else:
            people.pref_set(conn, TOOLS_KEY, None, tools_raw)
    if names is not KEEP:
        if names_raw is None:
            people.pref_clear(conn, NAMES_KEY, None)
        else:
            people.pref_set(conn, NAMES_KEY, None, names_raw)
    _PREV, _PREV_HOME = current, cur_home
    _PREV_TOOLS = KEEP if tools is KEEP else old_tools
    _PREV_NAMES = KEEP if names is KEEP else old_names
    ui.set_mine(paths)
    ui.set_home(home)
    _hear(teamnames.rows(conn), load_tools(conn), load_names(conn))
    if skipped is not None:
        skipped.extend(sorted(unsaved, key=lambda x: x[0] != "name"))      # 화면 이름 먼저
    return paths


def heard(own, row, fac):
    """이름 하나의 듣는 값 — 차례는 여기 한 곳이다(이슈 #20622): 잠금, 내 이름, 팀 기본값, 공장 이름. `row` 는 팀 행(`teamnames.rows`)이나 None."""
    if row is not None and row["mode"] == "lock":
        return row["value"]
    if own:
        return own
    return row["value"] if row is not None else fac


def team_seats():
    """팀 행이 있는 칸 `{"name": {경로: {"value","mode","by","at","own","tab"}}, "group": {열쇠: {"value","mode","by","at","own"}}}` —
    `own`·`tab` 은 저장된 내 이름(없으면 빈 글)이다. `ui` 캐시에는 듣는 이름만 있어 내 이름이 필요한 쪽이 여기를 읽는다. 데우기와 저장이 통째로 갈아 끼운다."""
    return _TEAM


def _hear(team, tools, names):
    """저장값(`load_tools`·`load_names`)과 팀 사본(`teamnames.rows`)을 합쳐 `ui` 캐시 둘과 `team_seats` 를 갈아 끼운다. 팀 행이 없는 칸은
    저장값 그대로다. 팀 행이 있는 칸은 `heard` 를 넣되 공장 이름과 같으면 안 넣는다 — 넣으면 `ui.tab_name` 이 공장 짧은 이름보다 먼저 집는다.
    잠긴 화면의 하단 탭 짧은 이름은 쉰다. 지운 묶음의 이름은 안 넣는다(`ui.set_tools` 의 `team` 에는 팀 행 전부가 든다)."""
    global _TEAM
    order, hide, groups, gone = tools
    name, tab = names
    shown, short = dict(name), dict(tab)
    for p, row in team["name"].items():
        fac = ui.factory_name(p)
        v = heard(name.get(p, ""), row, fac)
        shown.pop(p, None)
        if v != fac:
            shown[p] = v
        if row["mode"] == "lock":
            short.pop(p, None)
    factory = {g: lb for g, lb, _ic in ui.NAV}
    shown_groups = dict(groups)
    for g, row in team["group"].items():
        v = heard(groups.get(g, ""), row, factory.get(g))
        shown_groups.pop(g, None)
        if v != factory.get(g) and g not in gone:
            shown_groups[g] = v
    _TEAM = {"name": {p: {**row, "own": name.get(p, ""), "tab": tab.get(p, "")} for p, row in team["name"].items()},
             "group": {g: {**row, "own": groups.get(g, "")} for g, row in team["group"].items()}}
    ui.set_tools(order, hide, shown_groups, gone, {g: row["value"] for g, row in team["group"].items()})
    ui.set_names(shown, short)


def _row_dict(conn, key):
    """행 글 → JSON 객체. 행이 없거나 깨졌거나 객체가 아니면 빈 사전."""
    try:
        val = json.loads(people.pref_get(conn, key, None, "") or "{}")
    except (TypeError, ValueError):
        return {}
    return val if isinstance(val, dict) else {}


def sweep_factory_names(conn):
    """공장 이름과 같은 메뉴 이름(`menu.names` 의 `name`)과 묶음 이름(`menu.tools` 의 `names`)을 뺀다(이슈 #20509) → 뺀 수.
    두 행의 다른 칸은 그대로 두고, `name` 과 `tab` 이 다 비면 `menu.names` 행을 지운다. 플러그인 공장 짧은 이름(`ui.TAB_LABELS`)이
    있고 내 짧은 이름이 없는 화면은 둔다 — 이름을 지우면 하단 탭 글이 짧은 이름으로 바뀐다(`ui.tab_name`). 공장 이름을 모르는
    경로(꺼진 플러그인 화면)도 둔다. 팀 이름이 걸린 칸(화면·묶음)은 둔다 — 공장 이름을 골라 둔 것이 팀 기본값을 이기는 길이다(이슈 #20622).
    뺄 것이 없는 행은 다시 쓰지 않는다."""
    import teamnames
    held = teamnames.rows(conn)
    count = 0
    val = _row_dict(conn, NAMES_KEY)
    name = val.get("name")
    if isinstance(name, dict):
        tabs = _parse_names(people.pref_get(conn, NAMES_KEY, None, ""))[1]
        drop = [p for p, v in name.items() if isinstance(v, str) and v == ui.factory_name(p)
                and p not in held["name"] and (p in tabs or not ui.TAB_LABELS.get(p))]
        if drop:
            for p in drop:
                del name[p]
            if name or val.get("tab"):
                people.pref_set(conn, NAMES_KEY, None, json.dumps(val, ensure_ascii=False))
            else:
                people.pref_clear(conn, NAMES_KEY, None)
            count += len(drop)
    val = _row_dict(conn, TOOLS_KEY)
    names = val.get("names")
    if isinstance(names, dict):
        fac = {g: lb for g, lb, _ic in ui.NAV}
        drop = [g for g, v in names.items() if g in fac and v == fac[g] and g not in held["group"]]
        if drop:
            for g in drop:
                del names[g]
            if not names:
                del val["names"]                # 저장(`_check_tools`)도 비면 싣지 않는다
            people.pref_set(conn, TOOLS_KEY, None, json.dumps(val, ensure_ascii=False))
            count += len(drop)
    return count


def warm(conn=None):
    """DB → ui 캐시(팀에 건 이름을 합친 듣는 이름, `_hear`). DB 실패는 삼키고 캐시를 종전대로 둔다(콘솔 기동이 설정 하나 때문에
    서지 않는다). 성공이면 True."""
    import teamnames
    own = conn is None
    try:
        if own:
            conn = tracker.connect()
        try:
            paths = load(conn)
            home = load_home(conn)
            tools = load_tools(conn)
            names = load_names(conn)
            team = teamnames.rows(conn)
        finally:
            if own:
                conn.close()
    except sqlite3.Error:
        return False
    ui.set_mine(paths)
    ui.set_home(home)
    _hear(team, tools, names)
    return True
