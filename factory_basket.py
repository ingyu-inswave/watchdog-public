"""담은 공장값과 올린 벌 — 무엇을 담을 수 있는지도 여기서 정한다(이슈 #20509).

내 관제소에서 써 본 값(설정 칸 `spec`, 화면 이름 `name`, 묶음 이름 `group`)을 바구니에 담았다가 이슈 하나로 올려 모든
관제소의 공장값으로 만든다. `setting` 표의 두 행을 든다 — 칸이 아니라 `people.pref_get/pref_set` 으로 읽고 쓴다.

- `factory.basket`: 담은 항목 `{"kind","key","old","new","at"}` 의 배열. 같은 `kind`·`key` 는 하나다.
- `factory.filed`: 이슈마다 한 벌 `{"iid","at","items":[{"kind","key","old","new"}]}`, 새것이 앞이다.

`old`·`new` 는 고른 꼴(`canon`)의 글이다. 깨진 JSON, 모르는 `kind`, 글이 아닌 칸은 읽을 때 버린다.
이슈 본문은 공개될 수 있는 글이라 비밀값은 어떤 길로도 바구니에 들지 않는다.
"""
import json
import os
import threading
from collections import namedtuple
from datetime import datetime

import defaults
import people
import plugin_registry
import teamset_notes
import tracker

KINDS = ("spec", "name", "group")
BASKET_KEY = "factory.basket"
FILED_KEY = "factory.filed"

# 늘 못 담는 칸 — `(갈래, 글, 열쇠)`. 열쇠 합집합은 `teamset_notes.ASK` 와 같고 갈래끼리 안 겹친다(시험이 지킨다).
# 안전 막이라 설정이 아니라 코드 상수다.
WHY = (
    ("자동 실행", "담지 못한다 — 사람이 안 누른 일이 저절로 돈다", frozenset((
        "merge.auto", "steward.mode", "dispose.on", "launch.limit_wake", "launch.limit_wake_batch", "launch.team_auto",
        "ask.draft_mode", "secretary.swap_at", "secretary.swap_idle", "update.auto_install"))),
    ("권한", "담지 못한다 — 세션이 묻지 않고 명령을 돌린다", frozenset((
        "launch.perm_mode", "launch.skip_perms", "launch.perm_answer"))),
    ("방향", "담지 못한다 — 세션이 승인 없이 어디까지 하는지 정한다", frozenset((
        "launch.mode", "launch.auto_mode", "launch.spawn_mode",
        "settle.fork", "settle.outside", "settle.launch", "settle.screen", "settle.method", "settle.brake_pct"))),
    ("상한·여유", "담지 못한다 — 세션과 계정을 지키는 상한이다", frozenset((
        "launch.spawn_cap", "launch.queue_cap", "launch.queue_low", "launch.queue_high", "launch.spawn_low",
        "launch.spawn_high", "launch.high_open", "launch.acct_floor", "launch.pace", "launch.pace_room",
        "steward.daily_cap", "dispose.daily_cap", "dispose.issue_cap", "dispose.sample_k", "subagent.brake_cut",
        "subagent.brake_step", "subagent.brake_scope"))),
    ("지우기", "담지 못한다 — 남의 PC 에서 파일을 지운다", frozenset((
        "tmpsweep.pytest_hours", "tmpsweep.days", "tmpsweep.pressure_pct", "tmpsweep.pressure_days",
        "talk.voice_keep"))),
    ("바깥에 보냄", "담지 못한다 — 자료가 어디까지 나가는지 정한다", frozenset((
        "usage.team_share", "mark.to", "mark.shot", "driver.on", "driver.default", "driver.role.impl",
        "driver.role.review", "copy.pc", "app.files_scope"))),
    ("사람 고유 글", "담지 못한다 — 나만의 글이나 사람 이름이다", frozenset((
        "steward.focus", "issue.tags", "issue.channel", "ask.draft_from"))),
    ("셸 접근", "담지 못한다 — 셸을 여는 권한이라 관제소마다 스스로 켠다", frozenset((
        "term.on", "term.domain"))),
)
PLUGIN_LOCK = "담지 못한다 — 플러그인이 열지 않은 칸이다"
NAME_LOCK = "공개판에 없는 화면이다"
SAME = "지금 값이 공장값과 같다"
GONE = "이 칸은 없어졌다"
NEW_GROUP = "공장값이 없는 묶음이다"
RENAMED = "그새 다른 창에서 이름을 바꿨다. 화면을 새로 열고 담는다"

_LOCK = threading.RLock()       # 읽고 고쳐 쓰는 함수는 이 안에서 돈다 — 콘솔 프로세스가 하나뿐인 쓰는 쪽이다

Note = namedtuple("Note", "text up act")     # up: 그래도 올리나 · act: 화면이 달 동작("put" 또는 "")


class Refused(Exception):
    """담을 수 없다. `why` 가 사람에게 보일 까닭이다."""

    def __init__(self, why):
        super().__init__(why)
        self.why = why


# ---- 발행 자리 ----

def publisher():
    """발행하는 관제소인가 — site `[publish] repo_dir` 이 있다."""
    import updateinfo
    return bool(updateinfo.publish_dir())


def repo_missing():
    """발행하는 관제소인데 그 디렉터리가 없나."""
    import updateinfo
    d = updateinfo.publish_dir()
    return bool(d) and not os.path.isdir(d)


# ---- 칸과 값 ----

def _spec(key):
    try:
        return defaults.spec(key)
    except KeyError:
        return None


def canon(s, raw):
    """저장 글을 고른 꼴로 — 켬·끔은 「1」·「0」, 수는 수 글자, 나머지는 저장 글. 꼴 밖은 공장값으로 접힌다."""
    v = defaults.coerce_spec(s, None if raw is None else str(raw))
    if s.kind == "bool":
        return "1" if v else "0"
    return str(v)


def factory_of(kind, key):
    """지금 공장값. 칸이나 화면이 없으면 None. 사람이 더한 묶음은 공장값이 없다."""
    if kind == "spec":
        s = _spec(key)
        return None if s is None else canon(s, s.default)
    import ui
    if kind == "name":
        return ui.factory_name(key)
    if kind == "group" and not ui.NEW_GROUP_RE.fullmatch(key):
        return next((label for g, label, _ic in ui.NAV if g == key), None)
    return None


def current_of(conn, kind, key):
    """지금 쓰는 값. 칸이나 화면이 없으면 None."""
    if kind == "spec":
        s = _spec(key)
        return None if s is None else canon(s, defaults.resolve_spec(conn, s).raw)
    import ui
    fac = factory_of(kind, key)
    if kind in ("name", "group") and fac is not None:
        import mymenu
        seat = mymenu.team_seats()[kind].get(key)      # 팀 이름이 걸린 칸의 ui 캐시는 팀 이름일 수 있다 — 담는 것은 내 이름이다(#20622)
        if seat is not None:
            return seat["own"] or fac
    if kind == "name":
        return None if fac is None else ui.screen_name(key, fac)
    if kind != "group":
        return None
    names = ui.tools_shell().get("names", {})
    if ui.NEW_GROUP_RE.fullmatch(key):
        return names.get(key)
    return None if fac is None else names.get(key, fac)


def shown(kind, key, raw):
    """사람이 읽는 값."""
    s = _spec(key) if kind == "spec" else None
    return str(raw) if s is None else teamset_notes.shown(s, raw)


def cell_name(kind, key):
    """`세션 발사 기본값 · effort`, `메뉴 이름 · 코드`, `묶음 이름 · 챙기기`."""
    if kind == "spec":
        s = _spec(key)
        return key if s is None else f"{dict(defaults.GROUPS).get(s.group, s.group)} · {s.label}"
    head = "메뉴 이름" if kind == "name" else "묶음 이름"
    return f"{head} · {factory_of(kind, key) or key}"


# ---- 못 담는 까닭 ----

def _publishable(name, folder):
    """공개판에 실리는 플러그인인가 — 폴더가 `PLUGINS_DIR` 바로 밑이고 이름이 프로젝트 플러그인이 아니다."""
    import pubgate
    return (os.path.dirname(os.path.realpath(folder)) == os.path.realpath(plugin_registry.PLUGINS_DIR)
            and name not in pubgate.PROJECT_PLUGINS)


def locked_why(kind, key):
    """늘 못 담는 까닭. 없으면 빈 글."""
    if kind == "spec":
        for _name, text, keys_ in WHY:
            if key in keys_:
                return text
        s = _spec(key)
        if s is None:
            return ""
        if s.kind == "secret":
            return PLUGIN_LOCK
        if key in teamset_notes.PLAIN:
            return ""
        # 핵심 표 밖 — 플러그인 칸. 주인을 모르면 공개판에 실리는지 알 수 없어 안 연다.
        owner = plugin_registry.SETTING_OWNER.get(key)
        if owner is None or teamset_notes.asks(s) or not _publishable(*owner):
            return PLUGIN_LOCK
    elif kind == "name":
        owner = plugin_registry.MENU_OWNER.get(key)
        if owner is not None and not _publishable(*owner):
            return NAME_LOCK
    return ""


def why_not(conn, kind, key):
    """지금 못 담는 까닭. 없으면 빈 글."""
    why = locked_why(kind, key)
    if why:
        return why
    fac = factory_of(kind, key)
    if fac is None:
        import ui
        return NEW_GROUP if kind == "group" and ui.NEW_GROUP_RE.fullmatch(key) else GONE
    cur = current_of(conn, kind, key)
    if cur == fac:
        return SAME
    for batch in load_filed(conn):
        if any(i["kind"] == kind and i["key"] == key and i["new"] == cur for i in batch["items"]) \
                and not closed(conn, batch["iid"]):
            return f"이슈로 올렸다 #{tracker.forward_sealed(conn, batch['iid'])}"
    return ""


# ---- 저장 행 ----

def _json_list(conn, key):
    try:
        v = json.loads(people.pref_get(conn, key, None, "") or "[]")
    except ValueError:
        return []
    return v if isinstance(v, list) else []


def _entry(d, fields):
    """항목 하나를 정한 칸만 남겨 — 모르는 `kind` 나 글이 아닌 칸이면 None."""
    if not isinstance(d, dict) or d.get("kind") not in KINDS:
        return None
    if not all(isinstance(d.get(f), str) for f in fields):
        return None
    return {f: d[f] for f in fields}


def _entries(seq, fields):
    return [e for e in (_entry(d, fields) for d in seq) if e is not None]


def _batches(conn):
    out = []
    for b in _json_list(conn, FILED_KEY):
        if not isinstance(b, dict):
            continue
        iid, at, items = b.get("iid"), b.get("at"), b.get("items")
        if type(iid) is not int or not isinstance(at, str) or not isinstance(items, list):
            continue
        items = _entries(items, ("kind", "key", "old", "new"))
        if items:
            out.append({"iid": iid, "at": at, "items": items})
    return out


def _save(conn, key, value):
    people.pref_set(conn, key, None, json.dumps(value, ensure_ascii=False))


def _now():
    return datetime.now().isoformat(timespec="seconds")


def load(conn):
    """바구니."""
    return _entries(_json_list(conn, BASKET_KEY), ("kind", "key", "old", "new", "at"))


def _unmet(batches):
    """공장값이 이미 그 값이 된 항목을 뺀 벌 — 빈 벌은 버린다."""
    out = []
    for b in batches:
        items = [i for i in b["items"] if factory_of(i["kind"], i["key"]) != i["new"]]
        if items:
            out.append(dict(b, items=items))
    return out


def load_filed(conn):
    """올린 벌. 공장값이 이미 그 값이 된 항목은 빼고 준다."""
    return _unmet(_batches(conn))


# ---- 담기 ----

def put(conn, kind, key, seen=None):
    """저장된 지금 값을 담는다. 다시 담으면 자리를 지키며 바꿔 넣는다. 못 담으면 `Refused`. `seen` 은 내 메뉴 고치기 화면이 보여 준 저장된
    이름이다 — 그새 달라졌으면 사람이 본 적 없는 이름이라 담지 않는다."""
    with _LOCK:
        if seen is not None and current_of(conn, kind, key) not in (None, seen):
            raise Refused(RENAMED)
        why = why_not(conn, kind, key)
        if why:
            raise Refused(why)
        item = {"kind": kind, "key": key, "old": factory_of(kind, key), "new": current_of(conn, kind, key), "at": _now()}
        basket = load(conn)
        at = next((n for n, i in enumerate(basket) if (i["kind"], i["key"]) == (kind, key)), None)
        if at is None:
            basket.append(item)
        else:
            basket[at] = item
        _save(conn, BASKET_KEY, basket)
        return item


def drop(conn, kind, key):
    """담기 취소."""
    with _LOCK:
        basket = load(conn)
        left = [i for i in basket if (i["kind"], i["key"]) != (kind, key)]
        if len(left) == len(basket):
            return False
        _save(conn, BASKET_KEY, left)
        return True


def notes(conn, item):
    """담은 뒤 달라진 것. 안 올릴 사정(`up` 거짓)이 있으면 그 하나만 준다."""
    kind, key, new = item["kind"], item["key"], item["new"]
    fac = factory_of(kind, key)
    s = _spec(key) if kind == "spec" else None
    if fac is None:
        return [Note(GONE, False, "")]
    if s is not None and not defaults.accepts_spec(s, new):
        return [Note("이제 고를 수 없는 값이다", False, "")]
    why = locked_why(kind, key)
    if why:
        return [Note(why, False, "")]
    if fac == new:
        return [Note("이미 공장값이다", False, "")]
    out = []
    if fac != item["old"]:
        out.append(Note(f"담은 뒤 공장값이 바뀌었다 — 전 「{shown(kind, key, item['old'])}」", True, ""))
    cur = current_of(conn, kind, key)
    if cur != new:
        out.append(Note(f"지금 값은 「{shown(kind, key, cur)}」", True, "put" if cur is not None and cur != fac else ""))    # 공장값과 같으면 못 담는다
    if s is not None:
        team = defaults.resolve_spec(conn, s).team
        if team is not None and canon(s, team["value"]) != new:
            v = shown(kind, key, team["value"])
            josa = teamset_notes._josa(v, "을", "를")
            out.append(Note(f"팀원은 팀 기본값 「{v}」{josa} 쓴다", True, ""))
    return out


def ready(conn):
    """올릴 항목."""
    return [i for i in load(conn) if all(n.up for n in notes(conn, i))]


# ---- 올린 벌 ----

def file(conn, iid, items):
    """`[[kind, key, new], …]` 를 이슈 `iid` 의 벌에 적고, 바구니에서 `new` 까지 같은 항목만 뺀다(창을 연 뒤 다시 담은 것은
    남는다). 같은 이슈에 두 번 불려도 결과가 같다. 그 벌의 항목 수를 돌려준다."""
    with _LOCK:
        basket, batches = load(conn), _batches(conn)
        mine = next((b for b in batches if b["iid"] == iid), None)
        rows = {(i["kind"], i["key"]): i for i in (mine["items"] if mine else ())}
        held = {(i["kind"], i["key"]): i for i in basket}
        taken, seen = set(), False
        for e in items:
            if not (isinstance(e, (list, tuple)) and len(e) == 3 and all(isinstance(v, str) for v in e)):
                continue
            kind, key, new = e
            if kind not in KINDS or locked_why(kind, key) or factory_of(kind, key) is None:
                continue                                 # 폼에서 온 항목이라 못 담는 칸·없는 칸·새 묶음은 적지 않는다
            at = (kind, key)
            before = next((r for r in (rows.get(at), held.get(at)) if r is not None and r["new"] == new), None)
            old = (before or held.get(at) or {}).get("old")
            if old is None:
                old = factory_of(kind, key)
            rows[at] = {"kind": kind, "key": key, "old": old, "new": new}
            seen = True
            if at in held and held[at]["new"] == new:
                taken.add(at)
        if not seen:
            return 0
        if mine:
            mine["items"] = list(rows.values())
        else:
            batches.insert(0, {"iid": iid, "at": _now(), "items": list(rows.values())})
        _save(conn, FILED_KEY, batches)      # 벌을 먼저 적는다 — 사이에 끊겨도 항목이 사라지지 않는다
        if taken:
            _save(conn, BASKET_KEY, [i for i in basket if (i["kind"], i["key"]) not in taken])
        return len(rows)


def closed(conn, iid):
    """올린 이슈가 닫혔거나 없나. 팀으로 올려 번호가 바뀐 이슈는 새 번호를 본다."""
    row = tracker.get(conn, tracker.forward_sealed(conn, iid))
    return row is None or row["state"] == "done"


def filed_open(conn, items):
    """`[[kind, key, new], …]` 이 **모두** 열린 이슈의 벌에 같은 값으로 들어 있으면 그 이슈 번호들(보일 번호, 새 벌 먼저). 하나라도 아니면 빈
    목록이다 — 일부만 올린 것이면 나머지를 올릴 길을 막지 않는다. 겹친 항목은 두 벌에 다 적히고, 공장값이 되면 두 벌에서 함께 빠진다."""
    left, nos = {tuple(i) for i in items}, []
    for b in load_filed(conn):
        hit = left & {(i["kind"], i["key"], i["new"]) for i in b["items"]}
        if hit and not closed(conn, b["iid"]):
            left -= hit
            nos.append(tracker.forward_sealed(conn, b["iid"]))
    return [] if left else nos


def forget(conn, iid):
    """올린 벌 하나를 지운다."""
    with _LOCK:
        batches = _batches(conn)
        left = [b for b in batches if b["iid"] != iid]
        if len(left) == len(batches):
            return False
        _save(conn, FILED_KEY, left)
        return True


def prune(conn):
    """공장값이 된 항목을 `factory.filed` 행에서 지운다(기동 때). 지운 항목 수."""
    with _LOCK:
        batches = _batches(conn)
        left = _unmet(batches)
        gone = sum(len(b["items"]) for b in batches) - sum(len(b["items"]) for b in left)
        if gone:
            _save(conn, FILED_KEY, left)
        return gone
