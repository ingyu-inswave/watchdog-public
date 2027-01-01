"""회의록에서 고른 할 일 — `<회의록 폴더>/picks.json` 을 읽고 쓰는 하나뿐인 자리(이슈 #20788,
`specs/2026-12-29-meeting-picks-20788-design.md` 3.1~3.3).

`meta.json` 에 섞지 않는 까닭은 그 파일이 정리 세션이 고쳐 쓰는 것이라 재정리 때 기록이 사라질 수 있어서다. 고른 것의 정본은
서버가 만드는 「판」(`board`) 하나이고 화면·목록·알림·현장 마무리가 모두 그것을 읽는다.

재정리는 항목의 차례와 글을 바꾼다. 기록과 항목의 짝은 글이 같거나, 원문 시각이 같고 그 시각의 항목이 양쪽에 하나씩일 때만
짓는다(`_pair`). 잘못 이으면 할 일이 조용히 사라지고, 그것이 한 번 더 묻는 것보다 나쁘다."""
import contextlib
import fcntl
import hashlib
import json
import os
import re
import sqlite3
import sys
import threading
import time

import config
import defaults
import meetings
import tracker

# 설정 `meetings.me` — 화면에 싣는 것(등록)은 플러그인의 몫이고 읽기는 `names` 하나다.
ME = defaults.Spec("meetings.me", "meetings", "내 이름",
                   "회의록의 담당 칸에서 내 몫을 가른다. 여럿이면 쉼표로 적는다. 비우면 사이트 설정의 이름을 쓴다.",
                   "text", (), "", re.compile(r"^[^\r\n]{0,200}$"))

ISSUE_ACTS = ("issue", "todo")
ACTS = ISSUE_ACTS + ("reply", "drop", "done", "")      # done 은 「끝났다」 — 줄의 done(회의록의 완료 표시)과 다른 칸이다. `field` 는 `field_mark` 만 적는다
# 고른 때 만든 이슈에 누가 손을 댔나(`undo`) — 만든 때는 하나도 없는 딸린 행. 만들 때 저절로 붙을 수 있는 것은 `_stamp` 가 견준다
_BOUND = (("issue_session", "issue_id=?"), ("issue_decision", "issue_id=?"), ("issue_file", "issue_id=?"),
          ("issue_report", "issue_id=?"), ("issue_commit", "issue_id=?"), ("issue_dep", "issue_id=? OR dep_id=?"),
          ("issue", "parent_id=? OR from_id=?"), ("issue_session_chat", "issue_id=?"), ("launch_sched", "issue_id=?"))
_UNDONE_LOG = "[절단] 안 함 — 회의록에서 고른 것을 되돌렸다"
_GONE = "그 줄을 찾지 못했다 — 회의록이 다시 정리됐을 수 있다"
_USED_STATES = ("run", "done", "kept")         # 담은 항목이 「초안에 들었다」로 치는 상태 — 진(`fail`) 초안의 것은 다시 안 쓴 것이다
_QUOTE_MAX = 400
_SOURCE_SUFFIXES = ("",) + tuple("bcdefghijklmnopqrstuvwxyz")

# 긴 것부터 본다 — 「본부장」이 「부장」으로 잘리지 않게
_TITLES = tuple(sorted("프로 PO 사원 주임 대리 과장 차장 부장 팀장 실장 본부장 이사 상무 전무 대표 책임 선임 수석 매니저 소장 님".split(),
                       key=len, reverse=True))
_UNSURE = re.compile(r"미정|미지정|미상|미언급|익명|\(\?\)")
_LIKE_NAME = re.compile(r"(?<![가-힣])[가-힣]미[정상]")       # 「김미정 과장」은 사람이다
_WORDS = re.compile(r"[\s·,/&()?]+")
_PEOPLE_SPLIT = re.compile(r"\s*[·,/&]\s*")

_LOCKS = {}
_LOCKS_GUARD = threading.Lock()
_HELD = set()       # 파일 잠금을 쥔 회의록 — 다시 들어온 것을 가른다
_CACHE = {}         # notes.md 자리 → (두 파일의 서명, `_read` 의 값)


class Broken(Exception):
    """`picks.json` 이 있는데 못 읽는다 — 빈 기록으로 치면 다음 쓰기가 고른 것을 덮어쓴다."""


# ── 파일 ───────────────────────────────────────────────────────────────

def _path(mid, name="picks.json"):
    return os.path.join(meetings.MEETINGS_DIR, mid, name)


def _blank():
    return {"v": 1, "since": "", "picks": [], "replies": []}


def load(mid, name="picks.json"):
    """기록. 파일이 없으면 빈 기록, 있는데 못 읽으면 `Broken`."""
    try:
        with open(_path(mid, name), encoding="utf-8") as f:
            rec = json.load(f)
    except FileNotFoundError:
        return _blank()
    except (OSError, ValueError) as e:
        raise Broken(f"picks.json 을 읽지 못했다: {e}") from e
    if not (isinstance(rec, dict)
            and all(isinstance(rec.get(k, []), list) and all(isinstance(x, dict) for x in rec.get(k, []))
                    for k in ("picks", "replies"))
            and all(isinstance(p.get("key"), str) and isinstance(p.get("text") or "", str) for p in rec.get("picks", []))
            and all(isinstance(x.get(k) or 0, int) for x in rec.get("picks", []) + rec.get("replies", [])
                    for k in ("issue", "reply", "field", "rev", "n"))):
        raise Broken("picks.json 의 꼴이 다르다")
    return {**_blank(), **rec}


def save(mid, rec):
    """임시 파일에 쓰고 바꿔 끼운다. 회의록 폴더가 없으면(그새 지웠다) 적을 자리가 없어 아무것도 안 한다."""
    path = _path(mid)
    if not os.path.isdir(os.path.dirname(path)):
        return
    tmp = f"{path}.{os.getpid()}.tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(rec, f, ensure_ascii=False, indent=1)
    os.replace(tmp, path)


@contextlib.contextmanager
def _file_lock(mid):
    """프로세스 사이의 잠금 — 죽은 회신 세션을 거두는 5분 일(`reply.sweep`)은 콘솔 밖에서 돈다. 회의록 폴더가 없으면 적을 것도 없다."""
    try:
        f = open(_path(mid, ".picks.lock"), "a")
    except FileNotFoundError:
        f = None
    if f is None:
        yield
        return
    with f:
        fcntl.flock(f, fcntl.LOCK_EX)
        yield


@contextlib.contextmanager
def locked(mid):
    """회의록마다 잠금 하나(같은 스레드는 다시 들어간다). 「읽기 → 이슈 만들기 → 쓰기」를 이 안에서 하면 같은 요청이 두 번 닿아도
    이슈가 하나다."""
    with _LOCKS_GUARD:
        lock = _LOCKS.setdefault(mid, threading.RLock())
    with lock:
        if mid in _HELD:
            yield
            return
        with _file_lock(mid):
            _HELD.add(mid)
            try:
                yield
            finally:
                _HELD.discard(mid)


def opened(mid):
    """이 판의 발사가 정리하는 회의록이라는 표시(`opened`)를 적는다. 깨진 기록은 그대로 둔다. 파일의 유무로 가르지 않는 까닭은
    옛 회의록도 하나 고르면 파일이 생겨서다 — 옛 회의록의 목록 상태는 바뀌지 않아야 한다."""
    with locked(mid):
        with contextlib.suppress(Broken):
            rec = load(mid)
            if not rec.get("opened"):
                save(mid, {**rec, "opened": True})


def since(mid, rec, meta):
    """이 판 뒤에 정리가 끝난 때. `/tidied` 가 적은 값이 없으면, 이 판이 띄웠고(`opened`) 정리가 끝난 회의록은 `notes.md` 를
    고친 시각이다. 그 밖(옛 회의록)은 빈 글이다. 읽기만 한다."""
    if rec.get("since"):
        return rec["since"]
    if not rec.get("opened") or (meta or {}).get("status") != "완료":
        return ""
    try:
        at = os.path.getmtime(_path(mid, "notes.md"))
    except OSError:
        return ""
    return time.strftime("%Y-%m-%dT%H:%M:%S", time.localtime(at))


# ── 누구 몫인가 ─────────────────────────────────────────────────────────

def strip_title(owner):
    """끝의 직함 하나씩을 뗀다. 남는 것이 두 글자 밑이면 떼지 않는다(「배 과장」은 그대로)."""
    s = (owner or "").strip()
    while True:
        title = next((t for t in _TITLES if s.endswith(t)), None)
        if title is None or len(s[:-len(title)].strip()) < 2:
            return s
        s = s[:-len(title)].strip()


def names(conn):
    """내 이름들 — 설정 `meetings.me`(쉼표로 여럿), 비었으면 사이트 설정의 이름."""
    raw = defaults.resolve_spec(conn, ME).value or config.ME_NAME
    return [n for n in (strip_title(x) for x in raw.split(",")) if n]


def _unsure(owner):
    return bool(_UNSURE.search(_LIKE_NAME.sub("", owner)))


def whose(owner, mine):
    """담당 글의 갈래 — `me`(내 몫)·`un`(담당 미정)·`ot`(남의 몫). 한 글자 이름은 이름 토막이 통째로 같을 때만 내 몫이다."""
    owner = (owner or "").strip()
    words = _WORDS.split(owner)
    if any(n in (words if len(n) == 1 else owner) for n in mine):
        return "me"
    if not re.search(r"\w", owner) or _unsure(owner):
        return "un"
    return "ot"


def _people(items):
    """담당 칸에 나온 사람 이름 — 「나는 누구인가」의 보기. 익명과 미정은 빼고, 직함만 다른 같은 이름은 하나다."""
    out = {}
    for it in items:
        for name in _PEOPLE_SPLIT.split(it["owner"]):
            if re.search(r"\w", name) and not _unsure(name):
                out.setdefault(strip_title(name), name)
    return list(out.values())


# ── 짝짓기 ─────────────────────────────────────────────────────────────

def _items(mid):
    return meetings.parse_action_items(meetings.read_text(mid, "notes.md") or "")


def _norm(text):
    return " ".join((text or "").split())


def _hash(item):
    src = "" if item["src"] is None else item["src"]
    return hashlib.sha1(f'{item["text"]}\n{src}'.encode("utf-8")).hexdigest()[:8]


def _pair(items, records):
    """항목과 기록의 짝 → `([(열쇠, 기록 | None)], 짝 잃은 기록들)`. 열쇠는 기록이 있으면 기록의 것, 없으면 글과 원문
    시각의 해시이고 겹치면 `-2`, `-3` 을 붙인다."""
    hashes = [_hash(it) for it in items]
    nth = [hashes[:i].count(h) + 1 for i, h in enumerate(hashes)]      # 같은 해시 가운데 몇째
    plain = [h if n == 1 else f"{h}-{n}" for h, n in zip(hashes, nth)]
    hit, left = [None] * len(items), list(records)

    def match(same):
        for i, it in enumerate(items):
            if hit[i] is None:
                got = next((r for r in left if same(i, it, r)), None)
                if got is not None:
                    hit[i] = got
                    left.remove(got)

    # 글이 같은 것 — 열쇠까지 같으면 그것이고(같은 글이 둘이면 고른 그 줄), 다음은 시각이 같은 것, 그다음 담당이 같은 것
    # 시각도 본다 — 합친 회의록으로 옮긴 기록(`reshift`)은 열쇠가 옛 시각의 것이라, 앞 녹음의 같은 글을 제 것으로 읽는다
    match(lambda i, it, r: r["key"] == plain[i] and r.get("src") == it["src"] and _norm(r.get("text")) == _norm(it["text"]))
    match(lambda i, it, r: r.get("src") == it["src"] and _norm(r.get("text")) == _norm(it["text"]))
    # 시각까지 다르면 담당이 같아야 한다 — 「자료 공유」 같은 짧은 글은 다른 사람의 다른 일일 수 있다
    match(lambda i, it, r: _norm(r.get("text")) == _norm(it["text"]) and strip_title(r.get("owner")) == strip_title(it["owner"]))
    srcs = [it["src"] for it in items]
    for i, it in enumerate(items):
        if hit[i] is None and it["src"] is not None and srcs.count(it["src"]) == 1:
            got = [r for r in left if r.get("src") == it["src"] and r.get("solo")]
            if len(got) == 1:
                hit[i] = got[0]
                left.remove(got[0])

    used = {r["key"] for r in records}
    pairs = []
    for i, rec in enumerate(hit):
        key = rec["key"] if rec is not None else plain[i]
        if rec is None:
            n = 1
            while key in used:
                n += 1
                key = f"{hashes[i]}-{n}"
            used.add(key)
        pairs.append((key, rec))
    return pairs, left


def _settle(rows, rec):
    """쓰기 앞 — 짝지은 기록의 글·시각을 지금 항목의 것으로 고친다. 짝 잃은 기록은 `solo` 를 끈다(다음 재정리에서 시각만으로
    엉뚱하게 이어지지 않게)."""
    srcs = [r["item"]["src"] for r in rows]
    matched = set()
    for row in rows:
        r, it = row["rec"], row["item"]
        if r is None:
            continue
        matched.add(id(r))
        r.update(text=it["text"], owner=it["owner"], src=it["src"], solo=it["src"] is not None and srcs.count(it["src"]) == 1)
    for r in rec["picks"]:
        if id(r) not in matched:
            r["solo"] = False


def resync(mid, rec):
    """정리가 끝난 뒤 — 새 항목과의 짝을 기록에 적는다(`rec` 를 고친다. 저장은 부른 쪽이 잠금 안에서 한다)."""
    items = _items(mid)
    pairs, _ = _pair(items, rec["picks"])
    _settle([{"item": it, "rec": r} for it, (_, r) in zip(items, pairs)], rec)


# ── 지금 값 ────────────────────────────────────────────────────────────

def _live(conn, iid):
    """기록의 이슈 번호 → 지금 번호(팀으로 올렸으면 새 번호), 지운 이슈면 0."""
    if not iid:
        return 0
    iid = tracker.forward_sealed(conn, iid)
    return iid if tracker.get(conn, iid) else 0


def _undone(conn, iid, after=0):
    """되돌리기가 이 이슈를 닫은 적이 있나 — `after` 는 그보다 뒤의 글만 본다."""
    return conn.execute("SELECT 1 FROM issue_log WHERE issue_id=? AND id>? AND text=? LIMIT 1",
                        (iid, after, _UNDONE_LOG)).fetchone() is not None


def _used(rec_row, replies):
    return any(r.get("n") == rec_row.get("reply") and r.get("state") in _USED_STATES for r in replies)


def _rows(mid, conn, items, pairs, rec, live=None, legacy=None):
    """항목마다 지금 값. 기록이 없는 항목은 이 판 전에 담은 이슈(출처 칸의 번호)로 잇는다 — 기록이 든 이슈는 빼고.
    `live` 는 `reply.live_once` — 말없이 끝난 초안의 항목은 다시 안 쓴 것이다. `legacy` 는 `taken` 의 이 회의록 몫."""
    import reply        # reply 가 이 모듈을 싣는다(순환)
    replies = reply.seen(mid, rec["replies"], live)
    held = set()
    for r in rec["picks"]:
        if r.get("issue"):
            held |= {r["issue"], tracker.forward_sealed(conn, r["issue"])}
    if legacy is None:
        legacy = meetings._taken_idx_map(conn, mid)
    rows = []
    for item, (key, r) in zip(items, pairs):
        row = {"item": item, "key": key, "rec": r, "done": item["done"],
               "act": "", "issue": 0, "field": 0, "used": False, "rev": 0}
        if r is not None:
            issue, act = _live(conn, r.get("issue")), r.get("act") or ""
            if act in ISSUE_ACTS and not issue:
                act = ""                        # 지운 이슈의 항목은 다시 고를 수 있다
            row.update(act=act, issue=issue, rev=r.get("rev") or 0,
                       field=(r.get("field") or 0) if act == "field" else 0,
                       used=act == "reply" and _used(r, replies))
        else:
            iid = _live(conn, legacy.get(str(item["idx"])))      # 팀으로 올려 봉한 옛 행에도 출처 칸이 남는다 — 새 번호로 본다
            if iid and iid not in held and not _undone(conn, iid):      # 되돌려 닫은 것은 같은 번호의 새 항목 것이 아니다
                row.update(issue=iid, act="todo" if tracker.get(conn, iid)["owner"] == "me" else "issue")
        rows.append(row)
    return rows


def _read(mid):
    """두 파일만으로 정해지는 것 — `(항목, 기록, 짝, 짝 잃은 기록)`."""
    rec = load(mid)
    items = _items(mid)
    pairs, orphans = _pair(items, rec["picks"])
    return items, rec, pairs, orphans


def _sig(path):
    try:
        st = os.stat(path)
    except OSError:
        return None
    return st.st_mtime_ns, st.st_size, st.st_ino


def _read_cached(mid):
    """`_read` 를 두 파일의 서명으로 기억한다 — 목록이 회의록마다 부른다. 돌려주는 것은 읽기 전용이다."""
    notes = _path(mid, "notes.md")
    sig = (_sig(notes), _sig(_path(mid)))
    hit = _CACHE.get(notes)
    if hit and hit[0] == sig:
        return hit[1]
    got = _read(mid)
    if sig[0] is not None:
        _CACHE[notes] = (sig, got)
    return got


def taken(conn):
    """`{회의록: {항목 번호: 이슈}}` — 목록이 회의록마다 이슈 표를 훑지 않게 한 번에 읽는다."""
    out = {}
    for src, iid in tracker.by_source_prefix(conn, "meeting:").items():
        mid, _, idx = src[len("meeting:"):].rpartition("#")
        for part in filter(None, idx.split(",")):
            out.setdefault(mid, {})[part] = iid
    return out


def tally(mid, conn, live=None, legacy=None):
    """목록과 알림의 수 — `me`·`un`·`ot` 는 안 고른 수, `left` 는 `me`+`un`, `need` 는 고른 것까지 센 내 몫과 담당 미정,
    `reply` 는 담고 안 쓴 수. 목록은 `live` 와 `legacy` 를 한 번 읽어 나눠 준다."""
    items, rec, pairs, _ = _read_cached(mid)
    mine = names(conn)
    out = {"me": 0, "un": 0, "ot": 0, "need": 0, "reply": 0, "named": bool(mine)}
    for row in _rows(mid, conn, items, pairs, rec, live, legacy):
        g = whose(row["item"]["owner"], mine) if mine else "me"
        out["need"] += g != "ot"
        out[g] += not row["done"] and not row["act"]
        out["reply"] += row["act"] == "reply" and not row["used"]
    return {**out, "left": out["me"] + out["un"]}


def _lost_picks(mid, conn, orphans, rec, live):
    """짝 잃은 기록 가운데 고른 것 — `[(기록, 이슈, act, 초안에 들었나)]`. 판과 `meetsheet` 가 함께 읽는다."""
    import reply
    replies = reply.seen(mid, rec["replies"], live)
    out = []
    for r in orphans:
        issue, act = _live(conn, r.get("issue")), r.get("act") or ""
        if act in ISSUE_ACTS and not issue:
            act = ""
        if act or issue:
            out.append((r, issue, act, act == "reply" and _used(r, replies)))
    return out


def board(mid, conn):
    """화면·라우트가 읽는 판 하나. 읽기만 한다. `pics` 는 회신 초안 카드에 적을 사진의 한 줄이다 — 메일 공유의 줄과 같다."""
    import photo_page                   # 둘 다 이 모듈을 싣는다(순환)
    import reply
    live = reply.live_once()
    meta = meetings.load_meta(mid) or {}
    items, rec, pairs, orphans = _read(mid)
    mine = names(conn)
    blocks, _ = meetings.attributed_blocks(mid)
    secs = sorted({t for t, _who, _text in blocks})
    said = {}
    for t, who, text in blocks:
        said.setdefault(t, (who, text[:_QUOTE_MAX]))
    out = []
    for row in _rows(mid, conn, items, pairs, rec, live):
        it = row["item"]
        anchor = meetings.snap_sec(secs, it["src"])
        who, quote = said.get(anchor, ("", ""))
        out.append({"k": row["key"], "g": whose(it["owner"], mine) if mine else "me", "owner": it["owner"],
                    "text": it["text"], "at": "" if it["src"] is None else meetings._fmt_ts(it["src"]), "sec": it["src"],
                    "anchor": anchor, "who": who, "quote": quote, "act": row["act"], "done": row["done"],
                    "issue": row["issue"], "keep": bool(row["issue"]) and row["act"] not in ISSUE_ACTS,
                    "used": row["used"], "field": row["field"], "rev": row["rev"]})
    old = [{"text": r.get("text") or "", "act": act, "issue": issue, "used": used}
           for r, issue, act, used in _lost_picks(mid, conn, orphans, rec, live)]
    return {"v": 1, "mid": mid, "named": bool(mine), "me": mine[0] if mine else "", "people": _people(items),
            "since": since(mid, rec, meta), "reviewed": bool(meta.get("reviewed")), "items": out, "old": old,
            "draft": reply.view(mid, rec, live), "pics": photo_page.mail_line(mid)}


# ── 고르기 ─────────────────────────────────────────────────────────────

def _open(mid, conn):
    """쓰는 길의 첫 걸음 — `(기록, 읽었을 때의 글, 지금 값의 줄들)`. 잠금 안에서 부른다."""
    rec = load(mid)
    before = json.dumps(rec, sort_keys=True)
    items = _items(mid)
    pairs, _ = _pair(items, rec["picks"])
    return rec, before, _rows(mid, conn, items, pairs, rec)


def _close(mid, rec, before, rows):
    # 정리본이 없으면(더한 뒤 옛 글을 비켜 둔 합친 회의록, 정리 중) 견준 항목이 없다 — 기록을 고치지 않는다
    if meetings.read_text(mid, "notes.md") is not None:
        _settle(rows, rec)
    if json.dumps(rec, sort_keys=True) != before:      # 바꾼 것이 없으면 파일을 만들지 않는다
        save(mid, rec)


def _record(rec, row):
    """줄의 기록 — 없으면 지금 값으로 만든다."""
    if row["rec"] is None:
        it = row["item"]
        row["rec"] = {"key": row["key"], "text": it["text"], "owner": it["owner"], "src": it["src"], "solo": False,
                      "rev": 0, "act": row["act"], "issue": row["issue"], "reply": 0, "field": 0, "at": ""}
        rec["picks"].append(row["rec"])
    return row["rec"]


def _bump(r, **changes):
    r.pop("before", None)       # 되돌아갈 값은 마지막으로 바꾼 것의 것이다
    r.update(changes, rev=(r.get("rev") or 0) + 1, at=tracker._now())


def _choose(rec, row, act):
    _bump(_record(rec, row), act=act, issue=row["issue"], reply=0, field=0)


def _set_owner(conn, iid, act):
    """「이슈로」와 「내 할 일로」 사이는 그 이슈의 담당만 바꾼다. 담당이 클로드면 「이슈로」가 건드리지 않는다."""
    owner = tracker.get(conn, iid)["owner"]
    want = "me" if act == "todo" else "" if owner == "me" else owner
    if want != owner and not tracker.update(conn, iid, owner=want):
        raise sqlite3.OperationalError(f"이슈 #{iid} 의 담당을 바꾸지 못했다")


def _share(conn, rec, iid, act):
    """묶은 이슈는 하나라 같은 이슈를 든 줄이 함께 바뀐다(`act` 가 이슈로 가는 것일 때만)."""
    for r in rec["picks"]:
        if (act in ISSUE_ACTS and r.get("act") in ISSUE_ACTS and r["act"] != act and r.get("issue")
                and tracker.forward_sealed(conn, r["issue"]) == iid):
            _bump(r, act=act)


def _set(conn, rec, row, act):
    """줄 하나의 값을 바꾼다 — 이슈를 새로 만드는 것은 `_make`."""
    if act in ISSUE_ACTS:       # 담당이 먼저다 — 못 바꿨는데 기록만 바뀌면 다시 보내도 「이미 그 값」이 된다
        _set_owner(conn, row["issue"], act)
    _choose(rec, row, act)
    _share(conn, rec, row["issue"], act)


def _make(conn, mid, rec, members):
    """`members`(`[(줄, act)]`)를 이슈 하나로 만든다. 둘 이상이면 묶음이다.

    본문에 회의명·일시를 박제하는 이유: 회의록은 지워질 수 있어 출처 링크가 끊길 수 있다 — 이슈만 봐도 어느 회의 몫인지
    알아야 한다. 전문 복사는 안 한다(원문은 링크 너머가 SOT, 이슈는 할 일이지 사본이 아니다)."""
    members = sorted(members, key=lambda m: m[0]["item"]["idx"])
    meta = meetings.load_meta(mid)
    line = f'회의록: {meta.get("title", "")} · {meta.get("created", "")}' if meta else ""
    act = members[0][1]
    items = [row["item"] for row, _ in members]
    if len(items) == 1:
        it = items[0]
        title, size = it["text"], "S"
        body = (line + "\n" if line else "") + (f"담당: {it['owner']}\n" if it["owner"] else "")
    else:
        base = (meetings._subject_of(mid, meta) or meta.get("title", "") if meta else "").strip() or "회의"
        title, size = f"{base} — 액션 {len(items)}건", "M"
        lines = [line, ""] if line else []
        lines += [f'- {"(" + it["owner"] + ") " if it["owner"] else ""}{it["text"]}' for it in items]
        body = "\n".join(lines) + "\n"
    stem = f'meeting:{mid}#{",".join(str(it["idx"]) for it in items)}'
    # 재정리 뒤 같은 번호에 다른 항목이 오면 앞 이슈의 출처(유일 제약)와 부딪혀 `create` 가 None 이다 — 끝에 글자를 붙여 다시 만든다
    for suffix in _SOURCE_SUFFIXES:
        iid = tracker.create(conn, title, body=body, tags="회의", channel="회의", size=size,
                             owner="me" if act == "todo" else "", source=stem + suffix, source_url=f"/meetings/{mid}",
                             # 출처(이슈 #619 A2) — 회의록에서 딴 이슈다.
                             src=("ingest", f"회의록 #{mid}"))
        if iid is not None:
            break
    else:
        raise sqlite3.IntegrityError("이슈를 만들지 못했다")
    for row, _ in members:
        row["issue"] = iid
        _choose(rec, row, act)


def _wanted(changes):
    """요청의 꼴 검사 — `{열쇠: (act, rev, group)}`(같은 열쇠는 뒤의 것). 어긋나면 `ValueError`."""
    out = {}
    for c in changes:
        if not (isinstance(c, dict) and isinstance(c.get("key"), str) and c.get("act") in ACTS
                and isinstance(c.get("rev"), int) and isinstance(c.get("group") or "", str)):
            raise ValueError(f"고른 것의 꼴이 다르다: {c!r}")
        out[c["key"]] = (c["act"], c["rev"], c.get("group") or "")
    acts = {}
    for act, _rev, group in out.values():
        if group and acts.setdefault(group, act) != act:
            raise ValueError("묶음 하나는 같은 것으로만 고른다")
    return out


def apply(mid, conn, changes):
    """고른 것을 적는다 → `{"board", "raced": [열쇠]}`. 화면이 본 판 번호(`rev`)가 서버와 다르고 값도 다르면 그 항목만
    거절한다. 모르는 열쇠와 완료 표시된 항목도 `raced` 다."""
    wanted = _wanted(changes)
    with locked(mid):
        rec, before, rows = _open(mid, conn)
        by_key = {row["key"]: row for row in rows}
        raced, fresh = [], {}
        try:
            for key, (act, rev, group) in wanted.items():
                row = by_key.get(key)
                if row is None or row["done"]:
                    raced.append(key)
                elif row["act"] == act and (act not in ISSUE_ACTS or row["issue"]):
                    continue                    # 이미 그 값이다 — 같은 요청이 두 번 닿았다
                elif rev != row["rev"]:
                    raced.append(key)
                elif act in ISSUE_ACTS and not row["issue"]:
                    fresh.setdefault(group or (key,), []).append((row, act))
                else:
                    _set(conn, rec, row, act)
            for members in fresh.values():
                _make(conn, mid, rec, members)
        finally:
            _close(mid, rec, before, rows)      # 중간에 져도 만든 이슈는 기록에 남긴다
        return {"board": board(mid, conn), "raced": raced}


# ── 한 줄 고르기와 되돌리기 ─────────────────────────────────────────────

def _stamp(conn, iid):
    """`[이슈 행과 프로젝트·마일스톤 연결의 해시, 마지막 글 번호]` — 만든 직후의 값과 견준다. 고정·마감처럼 `updated` 를 안 건드리거나
    같은 초에 바뀌는 칸이 있어 행을 통째로 본다."""
    links = [[r[0] for r in conn.execute(f"SELECT {col} FROM {table} WHERE issue_id=? ORDER BY {col}", (iid,))]
             for table, col in (("issue_project", "project_id"), ("issue_milestone", "milestone_id"))]
    cells = json.dumps([tracker.get(conn, iid), links], ensure_ascii=False, sort_keys=True)
    last = conn.execute("SELECT COALESCE(MAX(id), 0) FROM issue_log WHERE issue_id=?", (iid,)).fetchone()[0]
    return [hashlib.sha1(cells.encode("utf-8")).hexdigest()[:16], last]


def _picked(conn, mid, rec, row, act):
    """`row` 를 `act` 로 바꾸고, 고르기 전 값을 그 기록의 `before` 에 적는다. `made` 는 새 이슈의 `_stamp`, `owner` 는 바꾼 담당의
    `[앞, 뒤]`, `shared` 는 함께 바뀐 묶음 줄의 `[열쇠, 앞 act, 바뀐 rev]` 다."""
    r = row["rec"] or {}
    before = {"act": row["act"], "issue": row["issue"], "reply": r.get("reply") or 0, "field": r.get("field") or 0}
    if act in ISSUE_ACTS and not row["issue"]:
        _make(conn, mid, rec, [(row, act)])
        before["made"] = _stamp(conn, row["issue"])
    else:
        was = {x["key"]: (x.get("act") or "", x.get("rev") or 0) for x in rec["picks"]}
        owner = tracker.get(conn, row["issue"])["owner"] if act in ISSUE_ACTS else ""
        _set(conn, rec, row, act)
        if act in ISSUE_ACTS:
            now = tracker.get(conn, row["issue"])["owner"]
            if now != owner:
                before["owner"] = [owner, now]
        before["shared"] = [[x["key"], was[x["key"]][0], x["rev"]] for x in rec["picks"]
                            if x is not row["rec"] and x["key"] in was and was[x["key"]][1] != (x.get("rev") or 0)]
    row["rec"]["before"] = before


def _shut(mid):
    import join                 # 이 모듈을 싣는다(순환)
    return join.closed(mid)     # 화면을 그린 뒤에 합쳐졌을 수 있다 — 합치기는 이 잠금을 쥐고 쓴다


def choose(mid, key, act, conn):
    """고객 화면이 한 줄을 고른다 → `{"ok", "why", "issue", "rev"}`. 판 번호는 지금 것을 스스로 읽는다. 이미 그 값이면 아무것도 안
    쓰고 앞의 되돌아갈 값이 남는다."""
    def no(why):
        return {"ok": False, "why": why, "issue": 0, "rev": 0}
    if act not in ACTS:
        return no("모르는 고르기다")
    if meetings.load_meta(mid) is None:
        return no("없는 회의록이다")
    try:
        with locked(mid):
            if why := _shut(mid):
                return no(why)
            rec, before, rows = _open(mid, conn)
            row = next((x for x in rows if x["key"] == key), None)
            if row is None:
                return no(_GONE)
            if row["done"]:
                return no("회의록에 완료로 적힌 줄이다")
            if row["act"] != act or act in ISSUE_ACTS and not row["issue"]:
                try:
                    _picked(conn, mid, rec, row, act)
                finally:
                    _close(mid, rec, before, rows)      # 중간에 져도 만든 이슈는 기록에 남긴다
            return {"ok": True, "why": "", "issue": row["issue"], "rev": row["rec"]["rev"] if row["rec"] else 0}
    except (sqlite3.Error, OSError, Broken) as e:
        return no(str(e) or type(e).__name__)


def _drop_made(conn, iid, stamp):
    """`choose` 가 만든 이슈를 「안 함」으로 닫는다 → 0, 누가 손을 대 남겼으면 그 이슈의 지금 번호. 견주기와 닫기는 쓰기 잠금 하나
    안이라 그 사이에 세션이 붙지 못한다. 딸린 것이 없는 이슈의 상태만 바꾸는 것이라 세션도 알림도 생기지 않는다."""
    conn.execute("BEGIN IMMEDIATE")
    try:
        live = tracker.forward_sealed(conn, iid)
        kept, row = 0, tracker.get(conn, live)
        # 닫은 채면 앞 번에 닫고 기록만 못 남긴 것이다 — 손댔다고 말하지 않는다
        if row and not (live == iid and row["state"] == "done" and _undone(conn, live, stamp[1])):
            if live != iid or _stamp(conn, live) != stamp or any(
                    conn.execute(f"SELECT 1 FROM {table} WHERE {where} LIMIT 1", (live,) * where.count("?")).fetchone()
                    for table, where in _BOUND):
                kept = live
            elif not tracker.update(conn, live, state="done", end_kind="절단", commit=False):
                raise sqlite3.OperationalError(f"이슈 #{live} 을 닫지 못했다")
            else:
                tracker.add_log(conn, live, _UNDONE_LOG, commit=False)
        conn.commit()
    except BaseException:
        conn.rollback()
        raise
    return kept


def undo(mid, key, rev, conn):
    """`choose` 가 돌려준 `rev` 그대로일 때만 고르기 전으로 → `{"ok", "why"}`. 그때 만든 이슈는 「안 함」으로 닫는다. 그새 손을 댔으면
    닫지 않고 고른 것만 비운다 — 이슈는 그 줄에 남고 `why` 가 말한다."""
    def no(why):
        return {"ok": False, "why": why}
    if meetings.load_meta(mid) is None:
        return no("없는 회의록이다")
    try:
        with locked(mid):
            if why := _shut(mid):
                return no(why)
            rec, before, rows = _open(mid, conn)
            row = next((x for x in rows if x["key"] == key), None)
            if row is None:
                return no(_GONE)
            was = (row["rec"] or {}).get("before")
            if not was or row["rev"] != rev:
                return no("그새 다시 골랐거나 이미 되돌린 줄이다")
            why, back = "", {k: was[k] for k in ("act", "issue", "reply", "field")}
            if "made" in was:
                kept = _drop_made(conn, row["rec"]["issue"], was["made"])
                if kept:
                    why, back = f"이슈 #{kept} 은 그새 손을 대서 남겨 두었다", {"act": "", "issue": kept, "reply": 0, "field": 0}
            elif "owner" in was:
                prev, now = was["owner"]
                if row["issue"] and tracker.get(conn, row["issue"])["owner"] == now \
                        and not tracker.update(conn, row["issue"], owner=prev):
                    raise sqlite3.OperationalError(f"이슈 #{row['issue']} 의 담당을 바꾸지 못했다")
            _bump(row["rec"], **back)
            for other, act, seen in was.get("shared") or ():
                for x in rec["picks"]:
                    if x["key"] == other and x.get("rev") == seen:
                        _bump(x, act=act)
            _close(mid, rec, before, rows)
            return {"ok": True, "why": why}
    except (sqlite3.Error, OSError, Broken) as e:
        return no(str(e) or type(e).__name__)


def new_reply(mid, conn, at):
    """담고 안 쓴 항목으로 새 초안 한 줄(`run`)을 세운다 → `(번호, [항목])`, 담은 것이 없으면 `(0, [])`. 말없이 끝난 앞 초안은
    여기서 `fail` 로 적는다. 잠금 안에서 부른다."""
    import reply
    rec, before, rows = _open(mid, conn)
    take = [row for row in rows if row["act"] == "reply" and not row["used"]]
    if not take:
        return 0, []
    rec["replies"] = reply.seen(mid, rec["replies"])
    n = max((r.get("n") or 0 for r in rec["replies"]), default=0) + 1
    for row in take:
        row["rec"].pop("before", None)      # 초안에 든 뒤로는 고르기 전으로 되돌리지 않는다
        row["rec"]["reply"] = n
    rec["replies"].append({"n": n, "state": "run", "count": len(take), "at": at, "label": ""})
    _close(mid, rec, before, rows)
    return n, [row["item"] for row in take]


def field_mark(mid, conn, keys, issue):
    """현장 마무리가 물은 항목을 「#`issue` 에서 정한다」로 세운다 → `(적은 열쇠, 건너뛴 열쇠)`. 이미 고른 것은 안 건드린다."""
    marked, skipped = [], []
    with locked(mid):
        rec, before, rows = _open(mid, conn)
        by_key = {row["key"]: row for row in rows}
        for key in dict.fromkeys(keys):
            row = by_key.get(key)
            if row is not None and row["act"] == "field" and row["field"] == int(issue):
                marked.append(key)
            elif row is None or row["done"] or row["act"]:
                skipped.append(key)
            else:
                _choose(rec, row, "field")
                row["rec"]["field"] = int(issue)
                marked.append(key)
        _close(mid, rec, before, rows)
    return marked, skipped


# ── 합친 회의록으로 옮기기(이슈 #20811 설계 4.5) ───────────────────────────

def reshift(rec, moves):
    """원문 시각을 민다 — `moves` 는 `(옛 시작, 옛 끝, 더할 초)`. 앞 녹음의 끝과 뒤 녹음의 시작이 같은 초면 뒤 녹음 것이다."""
    for r in rec["picks"]:
        src = r.get("src")
        hit = [m for m in moves if src is not None and m[0] <= src <= m[1]]
        if hit:
            r["src"] = src + max(hit)[2]


def _free_key(key, used):
    stem, n, got = key.split("-")[0], 1, key
    while got in used:
        n += 1
        got = f"{stem}-{n}"
    return got


def _without(rows, placed):
    """다시 놓은 줄 하나에 옛 줄 하나씩만 뺀다 — 글·시각이 같은 줄이 둘이면 남은 쪽의 이슈 기록이 살아야 한다. 같은 열쇠가 먼저고
    (열쇠가 바뀌었으면 해시가 같은 것), 다시 놓은 줄에 없는 이슈를 든 줄은 맨 뒤다."""
    rows = list(rows)
    for new in placed:
        stem = new["key"].split("-")[0]
        same = [i for i, r in enumerate(rows) if r["key"].split("-")[0] == stem]
        if same:
            del rows[min(same, key=lambda i: (rows[i].get("issue", 0) not in (0, new.get("issue")),
                                              rows[i]["key"] != new["key"]))]
    return rows


def pour(into, files, mid, moves, skip=()):
    """`mid` 의 고른 것과 회신 초안을 `into` 에 붙인다. 시각은 `moves` 만큼 밀고, 초안 번호는 이어서 새로 매기며(베낄 파일은
    `files` 에 `{새 이름: 파일}`), 겹치는 열쇠에는 끝 번호를 붙인다. `skip` 의 `(녹음, 다시 놓은 줄)` 이 가리키는 옛 줄은 `into` 에
    더 새 것이 있어 붙이지 않는다(`_without`). 못 읽는 기록은 `Broken`."""
    rec = load(mid)
    rec["picks"] = _without(rec["picks"], [r for part, r in skip if part == mid])
    reshift(rec, moves)
    _append(into, files, mid, rec)


def _moved_draft(reply_row):
    """다른 기록으로 옮기는 초안 한 줄."""
    row = {k: v for k, v in reply_row.items() if k != "claim"}
    if row.get("state") == "run":       # 도는 초안이 있으면 합치지 않으니 말없이 끝난 것이다 — 옮긴 곳에서 다시 알리지 않는다
        row.update(state="fail", why="회신 세션이 글을 남기지 않고 끝났다")
    return row


def _append(into, files, mid, rec):
    """시각을 민 기록 `rec` 를 붙이고 `{옛 초안 번호: 새 번호}` 를 준다."""
    top = max([r.get("n") or 0 for r in into["replies"]] + [r.get("reply") or 0 for r in into["picks"]], default=0)
    numbers = {}
    for reply_row in rec["replies"]:
        old = reply_row.get("n") or 0
        top += 1
        numbers[old] = top
        into["replies"].append({**_moved_draft(reply_row), "n": top})
        if os.path.isfile(_path(mid, f"reply-{old}.md")):
            files[f"reply-{top}.md"] = _path(mid, f"reply-{old}.md")
    used = {r["key"] for r in into["picks"]}
    for r in rec["picks"]:
        key = _free_key(r["key"], used)
        used.add(key)
        row = {**r, "key": key, "reply": numbers.get(r.get("reply"), 0)}
        row.pop("before", None)         # 되돌아갈 값의 초안 번호와 묶음 열쇠는 나뉜 쪽의 것이다 — 옮긴 곳에서는 되돌리지 않는다
        into["picks"].append(row)
    return numbers


def pour_new(into, files, mid, moves, since, conn):
    """합치기를 되돌려 둔 동안(`since` 부터, epoch 초) `mid` 에서 고른 것과 쓴 회신 초안만 `into` 에 가져온다 — 앞서 옮긴 것은 다시
    붙이지 않는다. 같은 것은 이슈 번호나 (글, 민 시각)으로 가른다. 같은 줄에 이슈가 없는데 저쪽에 생겼거나 그동안 다시 골랐으면 그
    고름을 얹는다 — 안 그러면 다시 합친 회의록에서 같은 일이 이슈가 또 된다."""
    rec = load(mid)
    reshift(rec, moves)
    start = time.strftime("%Y-%m-%dT%H:%M:%S", time.localtime(since))

    def issue(r):
        return _live(conn, r.get("issue"))      # 지운 이슈는 없는 것이다 — 그 자리에 새로 만든 이슈가 와야 한다

    def stamp(r):
        return r.get("at") or "", r.get("rev") or 0

    issues = {issue(r) for r in into["picks"]} - {0}
    there = {(_norm(r.get("text")), r.get("src")): r for r in into["picks"]}
    fresh, twins = [], []
    for r in rec["picks"]:
        twin, iid = there.get((_norm(r.get("text")), r.get("src"))), issue(r)
        later = (r.get("at") or "") >= start
        if twin is not None:
            twins.append((twin, r, iid not in issues and not issue(twin)
                          and bool(iid or (later and stamp(r) > stamp(twin)))))
        elif iid not in issues if iid else later:
            fresh.append(r)
    had = {(x.get("at"), x.get("label"), x.get("count")) for x in into["replies"]}
    drafts = [x for x in rec["replies"] if (x.get("at"), x.get("label"), x.get("count")) not in had]
    numbers = _append(into, files, mid, {"picks": fresh, "replies": drafts})
    for twin, r, take in twins:
        if take:
            twin.pop("before", None)
            twin.update({k: r.get(k) for k in ("act", "issue", "field", "at")}, reply=numbers.get(r.get("reply"), 0),
                        rev=max(twin.get("rev") or 0, r.get("rev") or 0) + 1)
        elif twin.get("act") == "reply" and r.get("reply") in numbers:     # 그동안 쓴 초안에 든 항목이다
            twin["reply"] = numbers[r["reply"]]


def regain(into, rec, spans, places, own):
    """끊긴 더하기를 걷고 벌(`into`, 확정된 자리)로 되돌릴 때, 지금 기록 `rec` 에만 있는 것 — 그 뒤에 사람이 고른 것과 쓴 회신 초안
    — 을 `into` 에 얹는다. `spans` 는 `rec` 의 자리, `places` 는 확정된 자리(둘 다 `{녹음: [시작, 길이]}`), `own` 은 빠지는 녹음의 제
    기록들이다(거기서 그대로 베껴 온 것은 그쪽에 남아 있어 가져오지 않는다). `rec` 는 벌에서 나왔으므로 같은 열쇠는 같은 줄이다.
    초안은 번호를 그대로 둔다(벌의 것보다 뒤의 번호라 파일을 옮길 일이 없다). 확정된 자리가 없는 녹음의 줄은 시각을 비우고
    `of` 에 `[녹음, 그 안의 시각, solo]` 를 적는다 — 그 녹음이 들 때 다시 놓는다."""
    def sig(r):
        return tuple(r.get(k) or 0 for k in ("act", "issue", "field", "rev", "at"))

    def draft(r):
        return r.get("at"), r.get("label"), r.get("count")

    had = {draft(x) for o in (into, *own) for x in o["replies"]}
    drafts = [x for x in rec["replies"] if draft(x) not in had]
    written = {x.get("n") for x in drafts}
    into["replies"] += [_moved_draft(x) for x in drafts]
    kept = {x.get("n") for x in into["replies"]}
    copied = {sig(r) for o in own for r in o["picks"]}
    rows = {r["key"]: r for r in into["picks"]}
    for r in rec["picks"]:
        twin, src = rows.get(r["key"]), r.get("src")
        hit = [(off, m) for m, (off, length) in spans.items() if src is not None and off <= src <= off + length]
        off, part = max(hit) if hit else (0, "")
        reply = r.get("reply") if r.get("reply") in kept else 0
        if twin is None:
            if not (r.get("act") or r.get("issue")) or (sig(r) in copied and r.get("reply") not in written):
                continue
            if part:
                src = src - off + places[part][0] if part in places else None
            twin = {**r, "src": src, "reply": reply}
            into["picks"].append(twin)
        elif sig(r) != sig(twin) or r.get("reply") in written:
            twin.pop("before", None)    # 벌의 되돌아갈 값은 그 뒤에 고른 것의 것이 아니다
            twin.update({k: r.get(k) for k in ("act", "issue", "field", "rev", "at")}, reply=reply)
        if part and part not in places and twin.get("src") is None:
            twin["of"] = [part, r["src"] - off, bool(r.get("solo"))]


def gathered(parts, onto=None, skip=()):
    """`[(나뉜 회의록, 합친 글에서의 자리)]` 의 기록을 하나로 → `(picks.json 의 값, {새 파일 이름: 베낄 파일})`. 정리 때(`since`),
    알림(`told`), 발사 표시(`opened`)는 옮기지 않는다. `onto` 가 있으면 거기 이어 붙인다. `skip` 은 `pour` 의 것이다."""
    out, files = onto if onto is not None else _blank(), {}
    for mid, offset in parts:
        pour(out, files, mid, [(0, sys.maxsize, offset)], skip)
    return out, files


def freeze(mid, conn):
    """재정리 앞 — 이 판 전에 담은 이슈를 지금 항목의 기록으로 만들어, 번호가 밀려도 이어지게 한다."""
    with locked(mid):
        rec, before, rows = _open(mid, conn)
        for row in rows:
            if row["issue"]:
                _record(rec, row)
        _close(mid, rec, before, rows)
