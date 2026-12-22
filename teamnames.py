"""메뉴 이름을 팀에 거는 길의 키, 사본 읽기, 겹침 검사(이슈 #20622, 설계서 `specs/2026-12-22-team-menu-names-20622-design.md` 2절).

이름 하나가 팀 서버 키 하나다 — 화면 이름은 `menu.name.<경로>`, 묶음 이름은 `menu.group.<공장 묶음 열쇠>` 이고 값은 이름 글 그대로다.
팀 서버는 키의 뜻을 모른다. 콘솔은 걸린 칸 사본(`teamset` 의 `team.srv.cs.<키>` 행)에서 이 두 머리의 행만 여기서 읽는다(`teamset.rows` 는 설정 칸만 낸다).
값의 차례(잠금 → 내 이름 → 팀 기본값 → 공장 이름)는 `mymenu.heard` 한 곳이다. `mymenu` 와 서로 싣기 때문에 `mymenu` 는 함수 안에서 싣는다."""
import json
import re

import teamset

HEADS = {"name": "menu.name.", "group": "menu.group."}
KEY_MAX = 64                                  # 서버의 키 꼴 `^[a-z][a-z0-9_.]{1,63}$` 의 길이
_BODY = re.compile(r"(?:[a-z0-9]|\.|_[0-9a-f]+_)+")
_TOKEN = re.compile(r"_([0-9a-f]+)_|(\.)|([a-z0-9])")


def key_of(kind, ident):
    """화면 경로·공장 묶음 열쇠 → 서버 키. 맨 앞 `/` 를 떼고 남은 `/` 는 `.` 로, 소문자·숫자 아닌 글자는 `_<16진 코드>_` 로 적는다.
    「/」로 안 시작하거나(내가 더한 묶음 `+n` 도 여기서 빠진다) 뒤가 비었거나 키가 `KEY_MAX` 자를 넘으면 None."""
    if not ident.startswith("/") or len(ident) < 2:
        return None
    body = "".join("." if c == "/" else c if "a" <= c <= "z" or "0" <= c <= "9" else f"_{ord(c):x}_" for c in ident[1:])
    key = HEADS[kind] + body
    return key if len(key) <= KEY_MAX else None


def parse(key):
    """`key_of` 의 되돌리기 → (kind, 경로·묶음 열쇠). 머리가 다르거나 `key_of` 가 내는 꼴이 아니면 None."""
    for kind, head in HEADS.items():
        if not key.startswith(head):
            continue
        body = key[len(head):]
        if not _BODY.fullmatch(body):
            return None
        try:
            ident = "/" + "".join(chr(int(h, 16)) if h else "/" if dot else c for h, dot, c in _TOKEN.findall(body))
        except (ValueError, OverflowError):
            return None
        return (kind, ident) if key_of(kind, ident) == key else None
    return None


def _ok(kind, value):
    """받은 값이 이름 꼴인가 — 저장 검사(`mymenu.norm_name`)를 지난 것과 같은 글, 1~`NAME_MAX` 자, 묶음은 끝에 「묶음」 없음."""
    import mymenu
    if not isinstance(value, str) or not value or len(value) > mymenu.NAME_MAX:
        return False
    try:
        if mymenu.norm_name(value) != value:
            return False
    except ValueError:
        return False
    return not (kind == "group" and value.endswith("묶음"))


def rows(conn):
    """지금 듣는 팀 이름 `{"name": {경로: 행}, "group": {묶음 열쇠: 행}}` — 행은 `{"value","mode","by","at"}`. 꼴이 맞는 것만 낸다
    (풀린 자리 표지·깨진 JSON·모르는 `mode` 는 뺀다). 모집단에 없는 경로도 낸다(꺼진 플러그인 화면)."""
    out = {kind: {} for kind in HEADS}
    head = teamset.PREFIX + "menu."
    for key, text in conn.execute("SELECT key, value FROM setting WHERE key >= ? AND key < ? ORDER BY key",
                                  (head, head[:-1] + chr(ord(head[-1]) + 1))).fetchall():
        got = parse(key[len(teamset.PREFIX):])
        if got is None:
            continue
        try:
            d = json.loads(text)
        except (TypeError, ValueError):
            continue
        if not isinstance(d, dict) or d.get("mode") not in teamset.MODES or not _ok(got[0], d.get("value")):
            continue
        out[got[0]][got[1]] = {"value": d["value"], "mode": d["mode"], "by": d.get("by") or "", "at": d.get("at") or ""}
    return out


# ── 걸고 풀 때의 겹침(설계서 5절) ─────────────────────────────────────
# 팀원 눈으로 잰다 — 다른 화면과 묶음마다 팀 이름, 없으면 공장 이름이 선다. 관리자 자신이 지은 이름은 팀원에게 없어 세지 않는다.

WORDS = {"name": "화면", "group": "묶음"}


def factory_of(kind, ident):
    """한 칸의 공장 이름. 모르는 화면·묶음(내가 더한 묶음 `+n` 도)이면 None."""
    import ui
    if kind == "name":
        return ui.factory_name(ident)
    return {g: lb for g, lb, _ic in ui.NAV}.get(ident)


def _seats(held):
    """`(kind, 열쇠, 서는 이름, 팀 이름인가, 공장 이름)` — 화면 모집단과 공장 묶음, 그리고 팀 이름이 걸린 사이트 숨김 화면.
    `held` 는 팀 행(`rows`·`mymenu.team_seats`)이다."""
    import ui
    factory = {"name": ui.factory_names(), "group": {g: lb for g, lb, _ic in ui.NAV}}
    for p in held["name"]:
        factory["name"].setdefault(p, ui.factory_name(p))
    for kind in HEADS:
        for ident, fac in factory[kind].items():
            if fac is None:
                continue
            row = held[kind].get(ident)
            yield kind, ident, row["value"] if row else fac, row is not None, fac


def _clash(conn, kind, ident, value):
    """`value` 를 그 칸에 세우면 겹치는 까닭(맺음말 없이), 없으면 None. 제 공장 이름을 세울 때는 다른 칸의 팀 이름하고만 견준다
    (공장 이름끼리의 겹침은 제품 몫)."""
    import mymenu
    low = value.casefold()
    own = low == factory_of(kind, ident).casefold()
    who = f"「{value}」{mymenu._iga(value, '은', '는')}"
    if not own and low in {w.casefold() for w in mymenu.FIXED_TAB_WORDS}:
        return f"{who} 하단 탭에 늘 서는 이름이다"
    for k, i, name, held, fac in _seats(rows(conn)):
        if (k, i) == (kind, ident) or name.casefold() != low or (own and not held):
            continue
        if held:
            return f"{who} 팀이 「{fac}」 {WORDS[k]}에 건 이름이다"
        return f"{who} 이미 {WORDS[k]} 이름이다"
    return None


def team_clashes(held):
    """이미 걸린 팀 이름끼리, 또는 팀 이름과 공장 이름이 같은 글로 서는 자리 `[(글, (갈래, 열쇠), (갈래, 열쇠), 다른 쪽도 팀 이름인가)]` — 앞이 팀 쪽이고
    같은 쌍은 한 번이다. 거절(`_clash`)과 같은 눈(팀원)과 같은 예외(제 공장 이름을 건 칸은 팀 이름하고만)로 잰다. 업데이트가 새 화면을 더해
    뒤늦게 생긴 겹침이 여기 든다."""
    same, out = {}, []
    for seat in _seats(held):
        same.setdefault(seat[2].casefold(), []).append(seat)
    for group in same.values():
        for n, (kind, ident, name, team, fac) in enumerate(group):
            if not team:
                continue
            for m, (k, i, _name, other, _fac) in enumerate(group):
                if m == n or (other and m < n) or (not other and name.casefold() == fac.casefold()):
                    continue
                out.append((name, (kind, ident), (k, i), other))
    return out


def refuse_shape(conn, kind, ident, value):
    """걸 값의 꼴 거절 글(None 이면 된다). `value` 는 `mymenu.norm_name` 을 지난 글이다."""
    import mymenu
    if not value:
        return "이름을 적는다" + (" — 없애려면 「팀에서 풀기」를 쓴다" if ident in rows(conn)[kind] else "")
    if kind == "group":
        try:
            mymenu.norm_group(value, value)
        except ValueError as e:
            return str(e)
    elif len(value) > mymenu.NAME_MAX:
        return f"{mymenu.NAME_MAX}자까지 적는다"
    return None


def refuse(conn, kind, ident, value):
    """걸 값의 거절 글(None 이면 된다) — 꼴과 겹침. `value` 는 정규화 뒤의 글이다."""
    why = refuse_shape(conn, kind, ident, value)
    if why:
        return why
    why = _clash(conn, kind, ident, value)
    return why and f"{why} — 다른 이름을 적는다"


def refuse_back(conn, kind, ident, value):
    """풀거나 되돌려 설 이름의 겹침 글(None 이면 된다), 머리 「풀지 못했다 — 」 없이. `value` 는 되돌려 설 전 팀 이름이고, None 이면
    풀려서 서는 공장 이름이다."""
    head = "공장 이름" if value is None else "전 팀 이름"
    why = _clash(conn, kind, ident, factory_of(kind, ident) if value is None else value)
    return why and f"{head} {why}"
