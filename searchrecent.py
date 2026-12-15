"""통합검색 사람별 최근 기록·클릭·frecency·보존(이슈 #1409 T6 — 설계 4.4·4.7·9.3, 계획 결정 7·8).

표 셋은 `tracker.SCHEMA` 의 `search_open`(연 것)·`search_query`(결과를 연 질의)·`search_click`(순위용 클릭)이다.
쓰는 길은 `record_open` 하나(`POST /search/open`, 세 표를 한 거래로)이고, 지우는 길은 `sweep(now)` 하나다.

**사람.** `user_id` 는 `auth.acting_user()` 이고 개인 콘솔에서는 NULL 이다. 읽기는 늘 `user_id IS ?`
로 자기 행만 본다 — 남의 행을 걸러 내는 것이 아니라 처음부터 묻지 않는다(설계 4.7). 사람 없는 기록만 옛 `code_recent`·
`code_query_recent` 를 씨앗으로 합친다(두 표는 키에 사람이 없다).

**고른 항목(UX 판단 threshold-1409 결정 1~13).** 같은 질의 q(정규화 뒤 2자 이상)가 지난 고름의 말 q′ 의 앞머리이고,
최근 `PICK_DAYS` 안, 서로 다른 창(sid)이 `PICKED_MIN` 개 이상이며, 그 말들로 마지막에 연 항목이면 그 항목 하나가
「고른 항목」으로 등급을 건너뛴다. 세는 것은 연 동작(open·newtab)뿐이고 복사(copy)와 바로 가기 행(kind=jump)은
기록만 하고 세지 않는다. **읽는 때는 창이 열릴 때 한 번**이다 — `picks_snapshot` 을 0층 자료에 싣고 글쇠마다
`promoted(사본, q)` 를 적용한다. 그래서 셋째로 연 그 창 안에서는 순서가 바뀌지 않는다.

**mru.** 최근 연 순(반감기 `RECENCY_HALF_LIFE_DAYS`)과 frecency(Σ exp(-age/`FRECENCY_TAU_DAYS`), 연 동작 클릭)의 합,
질의가 있으면 그 질의 앞머리로 고른 몫(sid 마다 하나, 같은 감쇠)을 더한다. 같은 맞음 등급 안에서만 순서를 바꾼다.
흘려보내기는 질의를 시작할 때 `query_marks` 를 한 번 읽어 모든 조각의 행에 채운다(UX 결정 59).

읽기는 읽기 전용 연결이다 — 검색 경로(글쇠마다)가 스키마 보장 연결을 열지 않는다. 표가 아직 없거나 DB 가 잠겼으면
빈 값이다(기록이 없는 것과 같다 — 순위가 조금 덜 좋을 뿐 검색은 돈다).
"""
import datetime
import math
import re
import sqlite3
import time
import urllib.parse

import config
import searchq
import tracker

# 고른 항목 문턱(UX 판단 결정 1·5·4) — 시험은 이 상수를 읽는다.
PICKED_MIN = 3                  # 서로 다른 창 수
PICK_DAYS = 14                  # 건너뛰기 셈 기간 — 승인된 frecency 시간 상수를 다시 쓴다
PREFIX_MIN = 2                  # 정규화 뒤 앞머리 최소 글자 수
# 보존(사용자 결정 3, 설계 4.7)
OPEN_KEEP, OPEN_DAYS = 500, 90
QUERY_KEEP = 50
CLICK_DAYS = 180
# mru 식(설계 4.4) — w_r·w_f·w_p 는 1 로 시작한다
RECENCY_HALF_LIFE_DAYS = 30
FRECENCY_TAU_DAYS = 14
W_R = W_F = W_P = 1.0

OPEN_ACTS = ("open", "newtab", "place")      # place — 자리 목록에서 고른 자리를 연 것(이슈 #1722 D10, 연 것으로 센다)
ACTS = OPEN_ACTS + ("copy",)
UNCOUNTED_KINDS = ("jump",)     # 바로 가기 행·주소 열기 행 — 기록하되 고름으로 세지 않는다(결정 10)
KEY_MAX, TITLE_MAX, HREF_MAX, Q_MAX, SID_MAX, KIND_MAX = 512, 300, 2048, 200, 64, 32
DAY = 86400.0
_SPACES = re.compile(r"\s+")


def norm_q(q):
    """UX 판단 결정 4 의 정규화 — 호환 자모를 남긴 NFKC, 소문자, 앞뒤 공백 제거, 사이 공백 하나."""
    return _SPACES.sub(" ", searchq.nfkc_keep_jamo(q).lower()).strip()[:Q_MAX]


def _clip(v, n):
    return str(v or "")[:n]


def _href_ok(href):
    if href.startswith("/") and not href.startswith(("//", "/\\")):
        return True
    return urllib.parse.urlsplit(href).scheme in ("http", "https")


# ── 쓰기 ────────────────────────────────────────────────────────────────────────

def record_open(user_id, row, q, rank=None, *, sid="", act="open", now=None):
    """결과 행 하나를 연(또는 경로를 복사한) 기록. 연 동작이면 `search_open`·`search_query`·`search_click` 셋을,
    복사면 `search_click` 하나를 **한 거래**로 쓴다. 잘못된 값은 `ValueError` — 쓰지 않는다."""
    act = act or "open"
    if act not in ACTS:
        raise ValueError(f"act: {act!r}")
    key = _clip(row.get("key"), KEY_MAX)
    href = _clip(row.get("href"), HREF_MAX)
    if not key:
        raise ValueError("key 가 비었다")
    if href and not _href_ok(href):
        raise ValueError(f"href: {href[:60]!r}")
    kind, title = _clip(row.get("kind"), KIND_MAX), _clip(row.get("title"), TITLE_MAX)
    typed = _SPACES.sub(" ", str(q or "")).strip()[:Q_MAX]
    at = float(time.time() if now is None else now)
    try:
        rank = int(rank) if rank not in (None, "") else None
    except (TypeError, ValueError):
        rank = None
    conn = tracker.connect()
    try:
        with conn:
            if act in OPEN_ACTS:
                conn.execute("INSERT INTO search_open(user_id, key, kind, title, href, q, at) VALUES(?,?,?,?,?,?,?)",
                             (user_id, key, kind, title, href, typed, at))
                if typed:
                    conn.execute("DELETE FROM search_query WHERE user_id IS ? AND q=?", (user_id, typed))
                    conn.execute("INSERT INTO search_query(user_id, q, at) VALUES(?,?,?)", (user_id, typed, at))
            conn.execute("INSERT INTO search_click(user_id, sid, q, key, kind, act, rank, at)"
                         " VALUES(?,?,?,?,?,?,?,?)",
                         (user_id, _clip(sid, SID_MAX), norm_q(q), key, kind, act, rank, at))
    finally:
        conn.close()


def sweep(now):
    """보존 기간을 넘는 행을 지운다 — 연 것은 사람마다 최근 `OPEN_KEEP` 건이면서 `OPEN_DAYS` 안, 찾은 말은 사람마다
    `QUERY_KEEP` 건, 클릭은 `CLICK_DAYS` 안. 색인기의 주기 작업이 부른다. 지운 행 수(표 → 수)를 낸다."""
    now = float(now)
    conn = tracker.connect()
    out = {}
    try:
        with conn:
            n = conn.execute("DELETE FROM search_open WHERE at < ?", (now - OPEN_DAYS * DAY,)).rowcount
            n += _keep_latest(conn, "search_open", OPEN_KEEP)
            out["search_open"] = n
            out["search_query"] = _keep_latest(conn, "search_query", QUERY_KEEP)
            out["search_click"] = conn.execute("DELETE FROM search_click WHERE at < ?",
                                               (now - CLICK_DAYS * DAY,)).rowcount
    finally:
        conn.close()
    return out


def _keep_latest(conn, table, keep):
    """사람마다 최근 `keep` 행만 남긴다(같은 시각은 나중에 넣은 행이 최근이다)."""
    n = 0
    users = [r[0] for r in conn.execute(f"SELECT DISTINCT user_id FROM {table}")]
    for u in users:
        n += conn.execute(
            f"DELETE FROM {table} WHERE user_id IS ? AND id NOT IN "
            f"(SELECT id FROM {table} WHERE user_id IS ? ORDER BY at DESC, id DESC LIMIT ?)",
            (u, u, keep)).rowcount
    return n


# ── 읽기 ────────────────────────────────────────────────────────────────────────

def _ro():
    return sqlite3.connect(f"file:{tracker.DB_PATH}?mode=ro", uri=True, timeout=tracker.BUSY_TIMEOUT_SEC)


def _select(sql, args=()):
    """읽기 전용 질의 — 표가 없거나 DB 가 없거나 잠겼으면 빈 목록."""
    try:
        conn = _ro()
    except sqlite3.Error:
        return []
    try:
        return conn.execute(sql, args).fetchall()
    except sqlite3.Error:
        return []
    finally:
        conn.close()


def _seeding(user_id):
    """옛 두 표를 씨앗으로 읽는가 — 사람 없는 기록만(설계 4.4)."""
    return user_id is None


def _seed_opens(limit):
    """옛 `code_recent` → 최근 행 꼴(키는 이름 색인과 같은 `f:<저장소>:<경로>`). 모르는 저장소 행은 건너뛴다.
    저장소 spec 은 저장소마다 한 번만 읽는다 — `merge_repo` 가 통째 deepcopy 라 행마다 부르면 500행에 CPU 40ms 다(이슈 #20443)."""
    out, specs = [], {}
    for repo, path, at in _select("SELECT repo, path, at FROM code_recent ORDER BY at DESC LIMIT ?", (limit,)):
        if repo not in specs:
            specs[repo] = config.merge_repo(repo)
        spec = specs[repo]
        if spec is None:
            continue
        try:
            ts = datetime.datetime.fromisoformat(at).timestamp()
        except (TypeError, ValueError):
            continue
        href = "/".join(("/code", urllib.parse.quote(repo, safe=""), urllib.parse.quote(spec["base"], safe=""),
                         "blob", urllib.parse.quote(path)))
        out.append({"key": f"f:{repo}:{path}", "kind": "file", "title": path.rsplit("/", 1)[-1], "href": href,
                    "q": "", "at": ts})
    return out


def recent(user_id, limit=50, *, now=None):
    """그 사람이 최근 연 것 — 키마다 한 행, 최근 순. 개인 모드는 옛 `code_recent` 를 뒤에 합친다."""
    rows = _select(
        "SELECT key, kind, title, href, q, MAX(at) FROM search_open WHERE user_id IS ?"
        " GROUP BY key ORDER BY MAX(at) DESC, key LIMIT ?", (user_id, limit))
    out = [{"key": k, "kind": kind, "title": t, "href": h, "q": q, "at": at} for k, kind, t, h, q, at in rows]
    if _seeding(user_id):
        have = {r["key"] for r in out}
        out += [r for r in _seed_opens(limit) if r["key"] not in have]
        out.sort(key=lambda r: (-r["at"], r["key"]))
    return out[:limit]


def recent_queries(user_id, limit=5, *, now=None):
    """그 사람이 결과를 연 질의 — 최근 순, 같은 말(정규화)은 한 번. 개인 모드는 옛 `code_query_recent` 를 합친다."""
    rows = [(q, at) for q, at in _select(
        "SELECT q, at FROM search_query WHERE user_id IS ? ORDER BY at DESC, id DESC LIMIT ?", (user_id, QUERY_KEEP))]
    if _seeding(user_id):
        rows += [(q, float(ts)) for q, ts in _select(
            "SELECT q, ts FROM code_query_recent ORDER BY ts DESC, rowid DESC LIMIT ?", (QUERY_KEEP,))]
        rows.sort(key=lambda r: -r[1])
    out, seen = [], set()
    for q, _at in rows:
        n = norm_q(q)
        if n and n not in seen:
            seen.add(n)
            out.append(q)
    return out[:limit]


def _clicks(user_id, since):
    return _select("SELECT id, sid, q, key, kind, act, at FROM search_click WHERE user_id IS ? AND at >= ?",
                   (user_id, since))


def _counted(kind, act):
    return act in OPEN_ACTS and kind not in UNCOUNTED_KINDS


def _mru(user_id, now, keys=None, q=""):
    """키 → mru(최근성 + frecency [+ 그 질의로 고른 몫]). 기록이 없는 키는 빠진다."""
    want = set(keys) if keys is not None else None
    rec = {}
    for key, at in _select("SELECT key, MAX(at) FROM search_open WHERE user_id IS ? GROUP BY key", (user_id,)):
        rec[key] = at
    if _seeding(user_id):
        for r in _seed_opens(OPEN_KEEP):
            rec[r["key"]] = max(rec.get(r["key"], 0.0), r["at"])
    score = {}
    for key, at in rec.items():
        if want is None or key in want:
            score[key] = W_R * 0.5 ** (max(0.0, now - at) / DAY / RECENCY_HALF_LIFE_DAYS)
    qn = norm_q(q)
    picked_at = {}
    for _id, sid, cq, key, kind, act, at in _clicks(user_id, now - CLICK_DAYS * DAY):
        if act not in OPEN_ACTS or (want is not None and key not in want):
            continue
        decay = math.exp(-max(0.0, now - at) / DAY / FRECENCY_TAU_DAYS)
        score[key] = score.get(key, 0.0) + W_F * decay
        if len(qn) >= PREFIX_MIN and kind not in UNCOUNTED_KINDS and (cq or "").startswith(qn):
            s = (key, sid or f"#{_id}")
            picked_at[s] = max(picked_at.get(s, 0.0), at)
    for (key, _sid), at in picked_at.items():
        score[key] += W_P * math.exp(-max(0.0, now - at) / DAY / FRECENCY_TAU_DAYS)
    return score


def mru_for(user_id, keys=None, *, now=None):
    """키 → mru(질의 없이 — 최근성 + frecency). `keys` 가 None 이면 기록이 있는 키 전부."""
    return _mru(user_id, float(time.time() if now is None else now), keys)


def picks_snapshot(user_id, *, now=None):
    """창이 열릴 때 한 번 읽는 고름 사본(UX 판단 결정 8) — 최근 `PICK_DAYS` 의 세는 고름을 (q′, 키)마다 모은 것.
    행: `q`(정규화한 말)·`key`·`kind`·`title`·`href`(그 사람이 그 키를 마지막에 연 행의 칸)·`sids`(서로 다른 창,
    정렬)·`last`(마지막 연 시각). 결정적 순서(q, key)."""
    now = float(time.time() if now is None else now)
    groups = {}
    for _id, sid, cq, key, kind, act, at in _clicks(user_id, now - PICK_DAYS * DAY):
        if not cq or not _counted(kind, act):
            continue
        g = groups.setdefault((cq, key), {"sids": set(), "last": 0.0, "kind": kind})
        g["sids"].add(sid or f"#{_id}")
        g["last"] = max(g["last"], at)
    if not groups:
        return []
    keys = sorted({k for _q, k in groups})
    fields = {}
    marks = ",".join("?" * len(keys))
    for key, kind, title, href, _at in _select(
            f"SELECT key, kind, title, href, MAX(at) FROM search_open WHERE user_id IS ? AND key IN ({marks})"
            " GROUP BY key", (user_id, *keys)):
        fields[key] = {"kind": kind, "title": title, "href": href}
    out = []
    for (cq, key), g in sorted(groups.items()):
        f = fields.get(key, {"kind": g["kind"], "title": key, "href": ""})
        out.append({"q": cq, "key": key, **f, "sids": sorted(g["sids"]), "last": g["last"]})
    return out


def _matching(snapshot, q):
    qn = norm_q(q)
    if len(qn) < PREFIX_MIN:
        return []
    return [r for r in snapshot if r["q"].startswith(qn)]


def picked_counts(snapshot, q):
    """사본에서 키 → 그 질의 앞머리로 연 서로 다른 창 수(0 은 빠진다)."""
    sids = {}
    for r in _matching(snapshot, q):
        sids.setdefault(r["key"], set()).update(r["sids"])
    return {k: len(v) for k, v in sids.items() if v}


def promoted(snapshot, q):
    """사본에서 등급을 건너뛰는 고른 항목의 키 또는 None — 많아야 하나(UX 판단 결정 6). 그 질의 앞머리로 마지막에
    연 항목이고 서로 다른 창이 `PICKED_MIN` 이상일 때만이다. 같은 시각 동점은 키로 가른다(결정성)."""
    rows = _matching(snapshot, q)
    if not rows:
        return None
    last = max(rows, key=lambda r: (r["last"], r["key"]))
    return last["key"] if picked_counts(snapshot, q).get(last["key"], 0) >= PICKED_MIN else None


def picked_for(user_id, q, keys=None, *, now=None):
    """키 → 그 질의 앞머리로 연 서로 다른 창 수(지금 DB 에서 — 사본을 한 번 읽고 같은 규칙). 0 은 빠진다."""
    got = picked_counts(picks_snapshot(user_id, now=now), q)
    return got if keys is None else {k: v for k, v in got.items() if k in set(keys)}


def query_marks(user_id, q, *, now=None):
    """흘려보내기가 질의를 시작할 때 한 번 부른다 — (키 → mru, 키 → picked). 실패는 빈 값이다."""
    now = float(time.time() if now is None else now)
    try:
        return _mru(user_id, now, None, q), picked_for(user_id, q, now=now)
    except Exception:                                            # noqa: BLE001 — 순위가 덜 좋을 뿐 검색은 돈다
        return {}, {}
