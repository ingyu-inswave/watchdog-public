"""「여기서 묻기」(이슈 #20628)의 저장 — 표 `here_ask`(정의는 `tracker.SCHEMA`), 하루 상한, 오래된 것 정리.

물음 하나가 한 행이고 `root` 는 그 묶음의 첫 물음 번호다. `src`(출처 주소 목록)와 `read`(읽은것 dict)는 JSON 글로 두고
읽을 때 되돌린다. `rid` 는 브라우저가 물음마다 붙인 표다 — 답의 첫 줄을 못 받은 화면이 제 물음을 이것으로 찾는다. 시각은 트래커의 다른 표와 같은 지역 시각 ISO 글이다."""
import datetime as dt
import json
import os
import re

import claudedirs
import defaults
import tracker
import transcript
import wdhome

STATES = ("run", "done", "cut", "stopped", "fail", "lost")
DAY_CALLS = 100
DAY_USD = 10.0

SWEPT_KEY = "here.swept"            # 마지막으로 훑은 날 — 설정 화면에 없는 기록 칸
_SID_RE = re.compile(r"[A-Za-z0-9-]+")
_JSON_COLS = {"src": list, "read": dict}
_COLS = frozenset("root kind face key url label quote qkey q m h x w none src state why model cost_usd est_usd sid src_hash"
                  " part read rid at ended".split())


def qkey(quote):
    """같은 말인지 견주는 꼴 — 공백을 하나로 누른 글."""
    return " ".join((quote or "").split())


def _stamp(when):
    return when.strftime("%Y-%m-%dT%H:%M:%S")


def _encode(col, value):
    if col in _JSON_COLS:
        return value if isinstance(value, str) else json.dumps(value, ensure_ascii=False)
    return int(value) if isinstance(value, bool) else value


def _row(r):
    d = dict(r)
    for col, kind in _JSON_COLS.items():
        d[col] = json.loads(d[col]) if d[col] else kind()
    return d


# ── 행 ────────────────────────────────────────────────────────────────

def add(conn, *, root, kind, face, key, url, label, quote, q, model, sid, src_hash, part, read, rid=""):
    """도는 중인 물음 한 행을 넣고 번호를 돌려준다. `root` 가 None 이면 새 묶음이라 자기 번호가 묶음 번호다."""
    cols = {"root": root or 0, "kind": kind, "face": face, "key": str(key), "url": url, "label": label, "quote": quote,
            "qkey": qkey(quote), "q": q, "model": model, "sid": sid, "src_hash": src_hash, "part": part, "read": read, "rid": rid,
            "state": "run", "at": tracker._now()}
    cur = conn.execute(f"INSERT INTO here_ask({','.join(cols)}) VALUES({','.join('?' * len(cols))})",
                       [_encode(c, v) for c, v in cols.items()])
    new = cur.lastrowid
    if root is None:
        conn.execute("UPDATE here_ask SET root=id WHERE id=?", (new,))
    conn.commit()
    return new


def update(conn, id, **cols):
    bad = sorted(set(cols) - _COLS)
    if bad:
        raise ValueError(f"here_ask 에 없는 칸: {bad}")
    if "state" in cols and cols["state"] not in STATES:
        raise ValueError(f"모르는 상태: {cols['state']!r}")
    if not cols:
        return
    conn.execute(f"UPDATE here_ask SET {','.join(c + '=?' for c in cols)} WHERE id=?",
                 [*(_encode(c, v) for c, v in cols.items()), id])
    conn.commit()


def get(conn, id):
    r = conn.execute("SELECT * FROM here_ask WHERE id=?", (id,)).fetchone()
    return _row(r) if r else None


def by_rid(conn, rid):
    """브라우저가 붙인 표로 찾은 행. 표가 비었거나 없으면 None."""
    r = conn.execute("SELECT * FROM here_ask WHERE rid=?", (rid,)).fetchone() if rid else None
    return _row(r) if r else None


def thread(conn, root):
    return [_row(r) for r in conn.execute("SELECT * FROM here_ask WHERE root=? ORDER BY id", (root,))]


# ── 찾기 ──────────────────────────────────────────────────────────────

def _same_text(face, keys):
    """(조건, 인자) — 이 면의 이 글인 행. 대화 면은 `keys` 가 여럿이다(`tracker.talk_ids`)."""
    keys = [str(k) for k in keys]
    return f"(face=? AND key IN ({','.join('?' * len(keys))}))", [face, *keys]


def find_same(conn, face, keys, quote, q=None):
    """같은 글에서 같은 말을 물어 끝까지 받은 가장 새 묶음 번호. `q` 를 주면 첫 물음도 같아야 한다. 고른 말이 없으면 같은 말도 없다(None)."""
    k = qkey(quote)
    if not k:
        return None
    where, args = _same_text(face, keys)
    if q is not None:
        where, args = where + " AND q=?", [*args, q]
    r = conn.execute(f"SELECT root FROM here_ask WHERE id=root AND state='done' AND qkey=? AND {where}"
                     " ORDER BY id DESC LIMIT 1", [k, *args]).fetchone()
    return r[0] if r else None


def _first_line(row):
    for col in ("m", "h", "x", "w"):
        for line in (row[col] or "").splitlines():
            if line.strip():
                return line.strip()
    return ""


def recent(conn, face, keys, limit=30):
    """물은 것 목록 `(같은 글, 다른 글)`, 새것부터. 한 묶음이 한 줄이고(첫 물음) 실패한 물음은 뺀다."""
    where, args = _same_text(face, keys)
    out = []
    for cond in (where, "NOT " + where):
        rows = conn.execute(f"SELECT * FROM here_ask WHERE id=root AND state<>'fail' AND {cond}"
                            " ORDER BY id DESC LIMIT ?", [*args, limit])
        out.append([{"root": r["root"], "quote": r["quote"], "q": r["q"], "at": r["at"], "s": _first_line(r),
                     "label": r["label"], "none": bool(r["none"])} for r in rows])
    return out[0], out[1]


# ── 상한·값 ───────────────────────────────────────────────────────────

def today(conn, now):
    """`now` 의 지역 날짜에 부른 (횟수, 달러). 실패·웹 찾기·이어 묻기도 세고, 값을 못 받은 부름은 어림값(`est_usd`)으로 센다."""
    r = conn.execute("SELECT COUNT(*), COALESCE(SUM(cost_usd + est_usd), 0) FROM here_ask WHERE substr(at, 1, 10)=?",
                     (now.strftime("%Y-%m-%d"),)).fetchone()
    return r[0], float(r[1])


def over_cap(conn, now):
    calls, usd = today(conn, now)
    return calls >= DAY_CALLS or usd >= DAY_USD


def spent(conn, root, sid):
    """이 묶음에서 그 세션으로 앞서 쓴 값의 합. 이어 부른 호출이 알려 주는 값은 누적이라 여기만큼 뺀다.
    CLI 가 알린 값만 더한다 — 어림값(`est_usd`)은 그 누적에 들었는지 알 수 없다."""
    r = conn.execute("SELECT COALESCE(SUM(cost_usd), 0) FROM here_ask WHERE root=? AND sid=?", (root, sid)).fetchone()
    return float(r[0])


def more_count(conn, root):
    """이어 물은 수. 끝까지 받은 것과 도는 것만 센다 — 끊긴 것까지 세면 「다시 묻기」가 상한에 막힌다."""
    return conn.execute("SELECT COUNT(*) FROM here_ask WHERE root=? AND id<>root AND kind='ask'"
                        " AND state IN ('done', 'run')", (root,)).fetchone()[0]


def close_lost(conn, alive_ids):
    """도는 중인 행 가운데 실제로 도는 것(`alive_ids`)이 아닌 것을 「끊김」으로 닫고 그 수를 돌려준다. 읽을 때마다 불리므로 닫을 것이
    없으면 쓰기 잠금을 잡지 않는다."""
    alive = set(alive_ids)
    lost = [r[0] for r in conn.execute("SELECT id FROM here_ask WHERE state='run'") if r[0] not in alive]
    if not lost:
        return 0
    cur = conn.execute(f"UPDATE here_ask SET state='lost', ended=? WHERE state='run' AND id IN ({','.join('?' * len(lost))})",
                       [tracker._now(), *lost])
    conn.commit()
    return cur.rowcount


# ── 정리 ──────────────────────────────────────────────────────────────

def transcript_dir():
    """`herask` 빈 폴더에서 부른 `claude` 의 기록 파일이 쌓이는 자리."""
    return os.path.join(transcript.projects_root(),
                        claudedirs.project_slug(os.path.realpath(wdhome.path("herask"))))


def _drop_file(sid):
    """그 세션의 기록 파일 하나를 지운다. 남았으면 False. 세션 번호 꼴이 아니면 파일을 건드리지 않는다."""
    if not _SID_RE.fullmatch(sid):
        return True
    try:
        os.remove(os.path.join(transcript_dir(), sid + ".jsonl"))
    except FileNotFoundError:
        pass
    except OSError as e:
        print(f"[herask] 기록 파일을 못 지웠다({sid}): {e}")
        return False
    return True


def sweep(conn, now):
    """하루 한 번, 마지막 물음이 두는 날(`here.keep`)을 지난 묶음을 기록 파일과 함께 지우고 지운 묶음 수를 돌려준다.

    파일을 못 지운 묶음은 행을 남긴다 — 행이 없으면 그 파일을 다시 찾을 길이 없다."""
    day = now.strftime("%Y-%m-%d")
    if tracker.setting_get(conn, SWEPT_KEY) == day:
        return 0
    tracker.setting_set(conn, SWEPT_KEY, day)
    cutoff = _stamp(now - dt.timedelta(days=int(defaults.get(conn, "here.keep"))))
    roots = [r[0] for r in conn.execute("SELECT root FROM here_ask GROUP BY root HAVING MAX(at) < ?", (cutoff,))]
    gone = 0
    for root in roots:
        sids = [r[0] for r in conn.execute("SELECT DISTINCT sid FROM here_ask WHERE root=? AND sid<>''"
                                           " AND sid NOT IN (SELECT sid FROM here_ask WHERE root<>? AND sid<>'')",
                                           (root, root))]
        if all([_drop_file(s) for s in sids]):
            conn.execute("DELETE FROM here_ask WHERE root=?", (root,))
            conn.commit()
            gone += 1
    return gone
