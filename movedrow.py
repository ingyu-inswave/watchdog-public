"""다른 PC 로 옮겨 간 회차를 세션 행을 읽는 쪽이 가르는 잣대(이슈 #20676, 설계서 9.1절).

끊긴 PC 의 이슈를 옮기면(`pcmove.mark`) 옛 세션의 행은 옛 PC 를 단 채 남고 `moved_at`·`moved_to` 만 선다. 그 세션은 다시 일하지 않는다: 돌아온 PC 의
격리(`quarantine`)가 멈춘다. 그래서 그 행은 글을 받을 곳도, 깨울 것도, 끊긴 회차도 아니다. 이어 가는 것은 그 뒤에 선 새 회차다.

표식은 옮긴 이슈의 행에만 있고 커밋 제목으로 붙은 행에는 없다. 그래서 같은 이슈 안에서는 행이 아니라 세션의 번호로 가른다. 지난 회차를 보이거나 세는
자리는 이것을 안 묻는다 — 옮긴 회차도 그 이슈의 회차다."""
import contextlib
import json

CAME_WHY = "옮겨 온 대화에 사람이 글을 보냈다"      # 쉬다가 옮겨 간 대화에 맡긴 회차의 까닭(`sessionchat.raise_moved`) — 이 회차는 그 글을 기다린다


def _cell(row, name):
    try:
        return row[name] or ""
    except (KeyError, IndexError):
        return ""


def gone(rows):
    """이슈 하나의 세션 행들 가운데 옮겨 간 세션의 번호(`bg_id` 와 `claude_sid`)들."""
    return {x for r in rows if _cell(r, "moved_at") for x in (_cell(r, "bg_id"), _cell(r, "claude_sid")) if x}


def left(row, ids):
    """행 `row` 의 세션이 `gone` 의 답 `ids` 에 드나."""
    return bool(ids) and (_cell(row, "bg_id") in ids or _cell(row, "claude_sid") in ids)


def stay(rows):
    """이슈 하나의 세션 행들에서 옮겨 간 세션의 것을 뺀 것(차례 그대로)."""
    ids = gone(rows)
    return [r for r in rows if not left(r, ids)] if ids else rows


def last(rows):
    """이슈 하나의 세션 행들 가운데 가장 나중에 옮긴 것, 옮긴 적이 없으면 None. 이슈가 지금 어디로 갔는지는 이 행의 `moved_to` 만 말한다."""
    return max((r for r in rows if _cell(r, "moved_at")), key=lambda r: _cell(r, "moved_at"), default=None)


def heir(rows):
    """옮긴 이슈를 잇는 회차의 행 — `rows`(`tracker.sessions_for`, 새것부터)에서 마지막으로 옮긴 때보다 앞에 시작하지 않은 것 가운데 가장 새것, 아직 안
    떴으면 None. 옮기기 앞부터 붙어 있던 세션은 그 이슈를 안 잇는다(`sessguard._ran` 과 같다). 머지 수리도 아니다."""
    import sessguard            # 함수 안 — sessguard 를 부르는 모듈들이 이 모듈을 싣는다
    ids, went = gone(rows), last(rows)
    since = _cell(went, "moved_at") if went else ""
    return next((r for r in rows if _cell(r, "created") >= since and not left(r, ids) and _cell(r, "bg_id")
                 and _cell(r, "origin") in sessguard.BOUND_ORIGINS and _cell(r, "origin") != "repair"), None)


def home(row):
    """회차가 이어지는 다른 PC — 옮겨 갔으면 옮겨 간 PC, 아니면 그 행의 PC. 이 PC 면 빈 글."""
    return _cell(row, "moved_to") if _cell(row, "moved_at") else _cell(row, "pc")


def waits(rows):
    """이슈 하나를 다른 PC 로 옮겼는데 잇는 회차가 아직 안 떴나 — 끊긴 것도 끝난 것도 아니다."""
    return bool(gone(rows)) and heir(rows) is None


def place(rows):
    """옮긴 이슈가 지금 이어지는 PC 의 이름 — 새 회차가 떴으면 그 PC, 아니면 마지막으로 옮겨 간 PC."""
    import sessguard            # 함수 안 — `heir` 와 같다
    new = heir(rows)
    return sessguard.pc_label(_cell(last(rows), "moved_to") if new is None else _cell(new, "pc")) or "관제소 PC"


def homes(rows):
    """이슈 하나의 세션 행들에서 `(그 이슈가 돈 PC 들, 거기서 떠난 PC 들)` — 옮긴 이슈가 돈 곳은 옮겨 간 PC 이고, 떠난 PC 에 남은 워크트리의 것은 옛 것이다.
    떠났다가 다시 돌아간 PC 는 떠난 PC 가 아니다. 이 PC 는 빈 글로 든다."""
    ids = gone(rows)
    if not ids:
        return {_cell(r, "pc") for r in rows}, set()
    ran = {_cell(r, "pc") for r in rows if not left(r, ids)} | {_cell(last(rows), "moved_to")}
    return ran, {_cell(r, "pc") for r in rows} - ran


def _far():
    """옮겨 간 세션이 있을 수 있나. 거울을 못 훑으면 참이다 — 옮겼는지는 DB 가 말하니, 다른 PC 가 있던 적 없는 관제소가 그 고장에 걸리지 않는다."""
    import sessguard            # 함수 안 — `heir` 와 같다
    try:
        return sessguard.has_far()
    except sessguard.RegistryError:
        return True


def gave(bg):
    """세션 `bg`(앞 8자)가 맡았다가 다른 PC 로 옮겨 간 이슈의 번호들, 나중에 옮긴 것부터. 다른 PC 가 없으면 SQL 이 없다. DB 를 못 읽으면 그 예외다."""
    import tracker              # 함수 안 — `heir` 와 같다
    if not bg or not _far():
        return []
    with contextlib.closing(tracker.connect()) as conn:
        return list(dict.fromkeys(r[0] for r in conn.execute(
            "SELECT issue_id FROM issue_session WHERE bg_id=? AND moved_at<>'' ORDER BY moved_at DESC, id DESC", (bg,))))


def refusal(bg):
    """세션 `bg`(앞 8자)가 옮겨 간 세션이면 그 쓰기를 거절하는 글, 아니면 빈 글. 못 읽으면 `gave` 의 예외다 — 「안 옮겼다」가 아니다."""
    import tracker              # 함수 안 — `heir` 와 같다
    iids = gave(bg)
    if not iids:
        return ""
    with contextlib.closing(tracker.connect()) as conn:
        rows = tracker.sessions_for(conn, iids[0])
    return (f"이 세션의 이슈 #{iids[0]} 는 다른 PC({place(rows)})로 옮겨 가 거기서 이어 간다. 관제소는 이 세션의 쓰기를 받지 않는다 — "
            "더 하지 말고 지금 멈춰라")


def is_gone(bg):
    """세션 `bg` 가 옮겨 간 세션인가. 다른 PC 가 없으면 SQL 이 없고, 못 읽으면 `sessguard.RegistryError` 다."""
    import sessguard            # 함수 안 — `heir` 와 같다
    try:
        return bool(gave(bg))
    except Exception as e:  # noqa: BLE001 — 못 읽은 것은 「안 옮겼다」가 아니다
        raise sessguard.RegistryError(f"옮겨 간 세션인지 못 읽었다 — {e}") from e


# ── 이어받은 세대에 알리기 ───────────────────────────────────────────────────
# 끊긴 사이 이어달린 새 세대는 옛 세대가 하던 일을 모두 안다. 그 가운데 다른 PC 로 옮겨 간 이슈가 있어도 관제소는 안 옮긴 것만 붙이니, 말해 주지 않으면
# 두 PC 가 한 이슈를 고친다. 빚은 표 `setting` 의 한 칸에 두고 배치(`batch.tell_heirs`)가 갚는다 — 기록은 다리가 이어지기 앞에 오기도 한다.

TELL_KEY = "movedrow.tell"      # {새 세대: {"old": 일을 넘긴 옛 세대, "iid": 붙인 이슈, "at": 적은 때, "taken": 넣기 시작한 때}}
TELL_SEC = 540                  # 넣기 시작한 지 이만큼이면 넣다가 끊긴 것이다
GONE_SEC = 600                  # 닿는 PC 의 목록에 이만큼 안 보이면 꺼진 것이다
OWE_SEC = 3 * 86400             # `relaylate.KEEP_SEC` 와 같다
TOLD_HEAD = "[PC 옮김] 이어달린 세션"


def owed(conn):
    """아직 안 갚은 것들(`TELL_KEY`)."""
    import tracker              # 함수 안 — `heir` 와 같다
    try:
        got = json.loads(tracker.setting_get(conn, TELL_KEY) or "{}")
    except ValueError:
        return {}
    return got if isinstance(got, dict) else {}


@contextlib.contextmanager
def _owed(conn):
    """쓰기 잠금 하나 안에서 `owed` 를 고친다. 비면 칸을 지운다."""
    import farwait              # 함수 안 — `heir` 와 같다
    import tracker
    with farwait._locked(conn, True):
        was = owed(conn)
        now = {k: dict(v) for k, v in was.items()}
        yield now
        if now and now != was:
            conn.execute("INSERT INTO setting(key,value,updated) VALUES(?,?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value, updated=excluded.updated",
                         (TELL_KEY, json.dumps(now, ensure_ascii=False), tracker._now()))
        elif was and not now:
            conn.execute("DELETE FROM setting WHERE key=?", (TELL_KEY,))


def owe(conn, old, new, iid):
    """세션 `old` 를 이어받은 `new` 에 옮긴 이슈를 알릴 빚을 적는다 → 갚을 것이 있나. 같은 이어달리기의 기록이 또 와도 하나이고 이미 알린 세션이면 안 적는다. 알리기
    앞에 `old` 가 또 이어달렸으면 그 빚이 `new` 로 간다 — 알린 뒤의 세대에는 다시 안 적는다."""
    import tracker              # 함수 안 — `heir` 와 같다
    moved = gave(old)
    if not moved and old not in owed(conn):
        return False
    with _owed(conn) as got:
        if new in got:
            return True
        if conn.execute("SELECT 1 FROM issue_log WHERE issue_id=? AND text LIKE ? LIMIT 1", (int(iid), f"{TOLD_HEAD} {new} %")).fetchone():
            return False
        if old in got and not got[old].get("taken"):
            got[new] = {**got.pop(old), "iid": int(iid)}
        elif moved:
            got[new] = {"old": old, "iid": int(iid), "at": tracker._now()}
        return new in got


def tell_take(conn, new):
    """빚 하나를 집는다 → 내가 집었나."""
    import tracker              # 함수 안 — `heir` 와 같다
    with _owed(conn) as got:
        if new not in got or got[new].get("taken"):
            return False
        got[new]["taken"] = tracker._now()
        return True


def tell_back(conn, new):
    """집었는데 못 넣었다 — 다음 차례가 다시 본다."""
    with _owed(conn) as got:
        got.get(new, {}).pop("taken", None)


def tell_done(conn, new, line=""):
    """빚을 지운다. `line` 이 있으면 그 이슈의 기록에 함께 남긴다."""
    import tracker              # 함수 안 — `heir` 와 같다
    with _owed(conn) as got:
        d = got.pop(new, None)
        if d and line:
            tracker.add_log(conn, d["iid"], line, commit=False)
