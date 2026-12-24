"""hotkeys — `g` 코드 화면 이동 글자의 공장값·검증·저장·읽기(이슈 #349).

설정 레지스트리(defaults.SPECS)에 안 올린다 — "23칸이 서로 겹치면 안 된다"는
교차 검증을 키 단위 스칼라 표가 표현할 수 없고, /settings/save 부분 POST 가
두 번째 쓰기 경로가 되어 중복 검사를 우회한다(스펙 D4). 저장은 setting 표
두 행(hk.map JSON · hk.enabled), 읽기는 ui 의 프로세스 캐시(스펙 D5) —
콘솔 기동과 /keys/save 직후 warm() 이 캐시를 갈아 끼운다.

`hk.map`·`hk.enabled` 는 `people.pref_*` 로 읽고 쓴다 — 사람 없음(`None`)은 `setting` 표 두 행 그대로다.

**익히기 알림 켬/끔도 같은 길이다**(이슈 #2345 판단 49) — `hk.promo`. 켬이 기본이라 행이 없으면 켬이고 "0" 만 끔이다.
`/keys` 의 스위치(전체 폼)와 알림 줄의 「그만 보기」(`hk_promo=0` 부분 POST)가 둘 다 `/keys/save` 하나로 쓴다.

저장은 엄격(validate 가 하나라도 걸리면 한 행도 안 쓴다), 적재는 관대
(깨진 JSON 은 공장값, 모르는 경로는 버리고, 허용 밖 글자·고정 글자(`ui.HOTKEY_FIXED`, 이슈 #20179 판 4)는 미배정 "",
새 화면은 공장값 — 이미 쓰인 글자면 미배정). 저장은 지금 칸 밖의 저장 글자(꺼진 플러그인 화면)를
지우지 않고 지금 칸 뒤에 그대로 싣는다 — 다시 켜면 그 글자를 되찾는다(이슈 #2171)."""
import json
import sqlite3

import people
import tracker
import ui

# 영문 소문자(g 제외)·숫자·, . ; 한 글자. `g` 는 코드의 첫 키라 뺀다. 정본은 `ui.HK_RE` 다 —
# ui 가 import 때 site.toml 바로가기 글자를 재는데(이슈 #1051), 그때 hotkeys 를 실으면 순환이다.
HK_RE = ui.HK_RE
KEY_MAP = "hk.map"
KEY_ON = "hk.enabled"
KEY_PROMO = "hk.promo"


def screens():
    """드로어와 같은 순서의 (path, label, group_label).

    서브탭 없는 그룹(오늘)은 그룹 자신이 한 줄, 있으면 서브탭 항목들(첫 항목이
    그룹 대표 경로다). /search 는 드로어 말미 단독이라 안 든다 — 그 키는 `/`.

    **모집단은 `ui.drawer_items()` 다 — SUBNAV 만 돌면 안 된다**(이슈 #412 M4).
    드로어 전용 화면(`ui.DRAWER_EXTRA`)이 레일에는 서는데 여기 없으면, `/keys`
    의 칸 목록에서 빠지고 `g` 배지가 그 한 줄만 빈다.

    묶음 이름과 차례는 늘 공장 꼴이다(이슈 #20514, 팀이 건 묶음 이름만 선다 #20622) — 내 메뉴가 빈 기본 모양이 읽는 표라서다. 접힌 메뉴는 `ui.fold_screens()` 를 읽는다."""
    out = []
    for gpath, glabel, _ic in ui.NAV:
        label_g = ui.nav_label(gpath, glabel)            # 팀이 건 묶음 이름(이슈 #20622) — 내 묶음 이름은 쉰다
        items = ui.drawer_items(gpath, glabel, _ic)
        if not items:
            out.append((gpath, ui.screen_name(gpath, label_g), label_g))   # 대표 칸 이름은 메뉴 이름(이슈 #20485)
            continue
        out.extend((p, label, label_g) for p, label, _i in items)
    return out


# 메뉴 밖이지만 검색 창(팔레트·Ctrl+K)에서 찾는 화면(이슈 #20436) — (경로, 이름). 경로 글자는 화면 모듈의 `PATH` 와 같다(시험이 잰다).
# 단축키 칸(`screens`·`slots`)에는 넣지 않는다 — 메뉴가 늘지 않는다
SEARCH_ONLY = (("/usage", "토큰 사용량"),)


def search_only():
    """검색 창에만 서는 화면의 (path, label, group_label) — 위 표와, 다른 화면에 자리를 내준 대신 화면(`ui.stood_down`, 이슈 #20686). 그룹은 그 화면이 켜는 묶음의 지금 이름
    (`ui.group_label_of`, 이슈 #20514 — 내 묶음 이름을 따르고, 그 묶음을 지웠으면 "")."""
    return [(p, label, ui.group_label_of(p)) for p, label in SEARCH_ONLY + ui.stood_down()]


def slots():
    """글자를 받는 칸 전부 = screens() + 드로어 바로가기(이슈 #1015). 바로가기 칸의 키는
    `ui.ext_key(id)`, 그룹 라벨은 「바로가기」.

    **screens() 를 넓히지 않고 따로 두는 이유**: 팔레트(`palette.items`)가 screens() 를
    돌아 같은 탭으로 연다 — 바로가기가 거기 섞이면 code-server·143 링크가 관제소 탭을
    갈아 치운다. 겹침 검사·저장·`/keys` 표는 이쪽을 돈다(한 글자가 화면과 바로가기에
    동시에 잡히면 chord 가 어느 쪽으로 갈지 DOM 순서가 정한다)."""
    return screens() + [(ui.ext_key(lid), label, "바로가기")
                        for lid, label, _url in ui.EXT_LINKS]


def factory():
    fac = {**ui.HOTKEY_DEFAULTS, **ui.EXT_HOTKEY_DEFAULTS}
    return {p: fac.get(p, "") for p, _l, _g in slots()}


def validate(mapping, keep_empty=()):
    """[(path, 이유)] — 비면 통과. mapping 은 path→글자(빈 문자열은 미배정).
    slots() 밖의 경로는 안 본다. 중복은 **양쪽** 경로가 오류에 실린다.
    `keep_empty` 의 경로는 빈 글자를 받는다 — 적재가 비워 둔 칸(load 의 「선점됐으면 미배정」)이다.
    그 칸까지 미배정으로 거절하면 화면이 늘어난 사람은 켬/끔조차 저장 못 한다(#1434).
    공장값이 없는 칸(글자 없이 등록한 바로가기 — `reg.link` 의 hotkey 생략)의 빈 글자도 받는다 — 거절하면 그 칸에
    글자를 줬던 사람의 「공장값으로」가 막힌다."""
    fac = factory()
    label = {p: l for p, l, _g in slots()}
    holders = {}
    for p, _l, _g in slots():
        ch = mapping.get(p, "")
        if ch:
            holders.setdefault(ch, []).append(p)
    errors = []
    for p, _l, _g in slots():
        ch = mapping.get(p, "")
        if ch == "":
            if p not in keep_empty and fac[p]:
                errors.append((p, "미배정"))
            continue
        if not HK_RE.match(ch):
            errors.append((p, f"허용 밖 글자 '{ch}' — 영문 소문자(g 제외)·숫자·, . ; 한 글자"))
            continue
        if ch in ui.HOTKEY_FIXED:
            errors.append((p, f"'{ch}' 는 {ui.HOTKEY_FIXED[ch]} 고정 키다 — 다른 글자를 고른다"))
            continue
        others = [q for q in holders.get(ch, []) if q != p]
        if others:
            errors.append((p, f"'{ch}' 가 {'·'.join(label[q] for q in others)} 와 겹친다"))
    return errors


def form_name(path):
    """폼 필드명 — `/`·`:`→`_` (`/`→`hk_`, `/infra/claude`→`hk_infra_claude`,
    바로가기 `ext:code`→`hkext_code`)."""
    return "hk" + path.replace("/", "_").replace(":", "_")


def _stored(conn, user):
    """저장 행(hk.map)의 path→글자, 저장된 순서 그대로. 깨진 JSON·문자열 아닌 칸은 버린다."""
    raw = people.pref_get(conn, KEY_MAP, user, "")
    if not raw:
        return {}
    try:
        got = json.loads(raw)
    except ValueError:
        return {}
    if not isinstance(got, dict):
        return {}
    return {k: v for k, v in got.items() if isinstance(k, str) and isinstance(v, str)}


def load(conn, user=None):
    """(mapping, enabled). 행이 없으면 공장값·켬. 적재는 관대하다(머리말). `user` 는 사람 설정의 사람(없으면 None).

    저장된 글자는 **저장 행의 순서대로** 자리를 잡고, 앞 칸이 이미 쓴 글자는 미배정이다. 저장이 그때의
    칸을 앞에, 꺼진 플러그인 화면을 뒤에 실으므로(save), 다시 켜진 화면의 글자를 그 사이 다른 칸이
    가져갔으면 다시 켜진 쪽이 미배정이 된다 — 새 칸의 「선점됐으면 미배정」과 같은 규칙(이슈 #2171)."""
    stored = _stored(conn, user)
    order = [p for p, _l, _g in slots()]
    known = set(order)
    fac = factory()
    got, used = {}, set()
    for p, v in stored.items():                 # 저장된 글자가 먼저 자리를 잡는다
        if p not in known:
            continue
        ch = v if HK_RE.match(v) and v not in used and v not in ui.HOTKEY_FIXED else ""     # 고정 글자(`ui.HOTKEY_FIXED`)는 미배정
        got[p] = ch
        if ch:
            used.add(ch)
    for p in order:                             # 새 칸은 공장값 — 선점됐으면 미배정
        if p not in got:
            ch = fac[p] if fac[p] not in used else ""
            got[p] = ch
            if ch:
                used.add(ch)
    mapping = {p: got[p] for p in order}
    enabled = people.pref_get(conn, KEY_ON, user, "") != "0"
    return mapping, enabled


def load_promo(conn, user=None):
    """익히기 알림 켬(판단 16·49) — 행이 없으면 켬, "0" 만 끔."""
    return people.pref_get(conn, KEY_PROMO, user, "") != "0"


def save(conn, mapping, enabled, user=None, keep_empty=(), promo=None):
    """validate 실패면 ValueError(errors) 이고 **한 행도 안 쓴다**(스펙 D6).
    성공이면 두 행을 쓰고 캐시를 갈아 끼운다.
    `keep_empty` 는 validate 로 넘긴다 — 저장 직전 적재 표에서 이미 비어 있던 칸.
    `promo` 가 None 이 아니면 익히기 알림 행(`hk.promo`)도 "1"/"0" 으로 쓴다 — None 이면 그 행을 건드리지 않는다.

    저장 행은 slots() 칸이 그 순서로 앞에, 지금 칸 밖의 저장 글자(꺼진 플러그인 화면)가 저장돼 있던
    순서로 뒤에 선다 — 칸 밖 글자는 검증하지 않고 그대로 싣는다(이슈 #2171). 순서가 load 의 자리 잡기
    우선순위다."""
    errors = validate(mapping, keep_empty)
    if errors:
        raise ValueError(errors)
    order = [p for p, _l, _g in slots()]
    known = set(order)
    ordered = {p: mapping[p] for p in order}
    ordered.update((p, ch) for p, ch in _stored(conn, user).items() if p not in known)
    people.pref_set(conn, KEY_MAP, user, json.dumps(ordered, ensure_ascii=False))
    people.pref_set(conn, KEY_ON, user, "1" if enabled else "0")
    if promo is not None:
        people.pref_set(conn, KEY_PROMO, user, "1" if promo else "0")
    warm(conn)


def warm(conn=None):
    """DB → ui 캐시. DB 실패는 삼키고 캐시를 종전대로 둔다(콘솔 기동이 설정
    하나 때문에 서지 않는다). 성공이면 True."""
    own = conn is None
    try:
        if own:
            conn = tracker.connect()
        try:
            mapping, enabled = load(conn)
            promo = load_promo(conn)
        finally:
            if own:
                conn.close()
    except sqlite3.Error:
        return False
    ui.set_hotkeys(mapping, enabled, promo)
    return True
