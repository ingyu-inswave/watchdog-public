"""폰에서 옮긴 파일 지우기의 저장과 규칙(이슈 #20704 판 1) — 폰이 알린 폴더와 파일 목록, 내 도구가 넣은 지우기 부탁, 폰이 알린 결과.

흐름은 이렇다. 폰은 점검마다 `beat` 로 켠 번호(`epoch`)와 고른 폴더를 알리고, 목록이 바뀐 폴더(`want`)만 `put_part` 로 나눠 보낸다. 도구는
`listing` 으로 목록을 읽고 옮긴 사본의 크기와 해시로 `ask` 를 넣는다. 다음 `beat` 의 답이 그 부탁을 폰에 주고, 폰은 해시를 다시 재서 지운 뒤 `done` 으로 알린다.

여기서 틀리면 사람의 파일이 없어진다. 그래서 지키는 것이 넷이다.
- **닫힌 부탁은 다시 나가지 않는다.** 폰을 끄거나 켠 번호가 바뀌거나 폴더가 빠지면 기다리던 부탁을 닫고, 같은 폴더를 다시 더해도 되살리지 않는다.
- **끈 도구의 부탁은 나가지 않는다.** 토큰이 켜져 있고 폰 파일 권한이 `delete` 인 도구의 것만 폰에 준다. 닫지는 않아, 같은 이름으로 토큰을 갈면 이어진다.
- **폰의 말이 이긴다.** 관제소가 닫은 부탁이라도 폰이 이미 지웠으면 그 결과로 바꾼다(`by_phone`). 폰의 결과는 한 번 적히면 안 바뀐다.
- **반쯤 온 목록은 안 보인다.** 새 목록은 제 지문(`fp`) 아래 모이고, 다 왔을 때만 `have_fp` 를 갈아 끼운다.

쓰는 함수는 읽기 앞에서 쓰기 자리를 잡는다(`_tx`) — 끄기와 부탁이 겹칠 때 끈 폰에 부탁이 남지 않게. 파일·폴더 이름, 사본 자리, 해시는 로그와 예외 글에
싣지 않는다(`Bad` 는 칸 이름만 말한다). 이름은 글자 그대로 두고 견준다. 때는 DB 에 지역 시각 ISO 초로 두고 밖에는 오프셋을 붙여 낸다.
`now` 는 지역 시각 `datetime`(시험이 준다)이다. 이 모듈은 `console` 을 싣지 않는다."""
import contextlib
import datetime
import itertools
import re
import secrets

import applink
import tooltoken

TEST_FOLDER = "watchdog-test"      # 「시험 폴더만」이 받는 폴더의 마지막 마디
FOLDERS_MAX = 10
FILES_MAX = 20000                  # 폴더 하나
PART_ROWS = 500                    # 목록 조각 하나
ASKS_PER_BEAT = 50
DONE_MAX = 100                     # `done` 한 번의 결과와 되살림을 합친 수
ASK_DAYS = 30                      # 폰이 이만큼 안 가져간 부탁은 닫는다
KEEP_DAYS = 90                     # 끝난 부탁을 두는 날수
KEEP_AHEAD_DAYS = 30               # 폰이 말한 보관 끝을 믿는 앞날의 끝
PLACE_MAX = 500
PATH_MAX = 1000
NAME_BYTES = 255
INT_END = 2 ** 53                  # JSON 을 배정밀도로 읽는 쪽에서도 온전한 정수의 끝
LAST_ROWS = 20                     # 화면에 보이는 최근 결과
STATES = ("ok", "noaccess", "missing", "unreadable")          # 폴더 상태
RESULTS = ("deleted", "gone", "differs", "failed")            # 끝나기 전은 "wait"
WHYS = {"io", "big", "restored", "off", "folder", "ext", "expired", "unlinked"}      # `failed` 의 까닭
# 사람에게 보이는 말 — 명령(`bin/tool`)과 설정 화면의 카드가 같은 표를 읽는다.
RESULT_TEXT = {"deleted": "지움", "gone": "이미 없음", "differs": "달라서 남김", "failed": "못 지움", "wait": "기다림"}
WHY_TEXT = {"io": "폰이 지우기를 받아 주지 않았다", "big": "파일이 커서 다 재지 못했다", "restored": "되살린 파일이라 지우지 않았다",
            "off": "폰에서 껐다", "folder": "지켜보는 폴더가 아니다", "ext": "고른 종류가 아니다", "expired": "부탁한 지 30일이 지났다",
            "unlinked": "폰을 끊었거나 다시 이었다"}

_ID_RE = re.compile(r"[0-9a-f]{16}")          # 켠 번호와 폴더 번호
_FP_RE = re.compile(r"[0-9a-f]{64}")
_EXT_RE = re.compile(r"[a-z0-9]{1,10}")
_HASH_RE = {"sha1": re.compile(r"[0-9a-f]{40}"), "sha256": re.compile(r"[0-9a-f]{64}")}
_NO_CUT = datetime.datetime.max - datetime.timedelta(days=1)      # `applink._seen_at` 이 앞날을 자르지 않게 하는 「지금」


class Bad(ValueError):
    """꼴이 틀렸다 — 글은 칸을 말하는 한 줄이고 받은 값은 싣지 않는다."""


class Stale(Exception):
    """목록 조각이 지금 것이 아니다 — 앱 문은 409 `stale` 로 답하고 폰은 다음 점검에 처음부터 다시 보낸다."""


# ── 꼴 재기 ──────────────────────────────────────────────────────────────────────────────────

def _need(ok, text):
    if not ok:
        raise Bad(text)


def _match(rx, v):
    return isinstance(v, str) and rx.fullmatch(v) is not None


def _whole(v, lo, end=INT_END):
    """`lo` 이상 `end` 미만의 정수인가 — 참거짓과 실수는 아니다."""
    return type(v) is int and lo <= v < end


def _writable(s):
    """DB 에 글자 그대로 적히는 글인가 — 홀로 선 서로게이트와 NUL 이 없다. (예외를 거치지 않는다 — 그 예외가 이름을 들고 있다)"""
    return isinstance(s, str) and "\0" not in s and not any("\ud800" <= c <= "\udfff" for c in s)


def _name_ok(v):
    return (_writable(v) and v != "" and "/" not in v and not v.startswith(".")
            and len(v.encode("utf-8")) <= NAME_BYTES)


def _path_ok(v):
    return _writable(v) and 1 <= len(v) <= PATH_MAX and all(p not in ("", ".", "..") for p in v.split("/"))


def _taken(path, only_test):
    """이 관제소가 받는 폴더인가 — `only_test`(설정 「시험 폴더만」)면 마지막 마디가 `TEST_FOLDER` 인 것만이다. 받기, 부탁, 읽기가 모두 이 함수로 가른다."""
    return not only_test or path.rpartition("/")[2] == TEST_FOLDER


def _folders(v):
    """`beat` 의 폴더들을 잰다 → 표에 적을 꼴의 목록. 상태가 `ok` 가 아니면 `n`·`fp` 는 쓰지 않는다."""
    _need(isinstance(v, list), "folders 는 목록이다")
    _need(len(v) <= FOLDERS_MAX, f"folders 는 {FOLDERS_MAX}개까지다")
    out = []
    for f in v:
        _need(isinstance(f, dict), "folders 의 항목은 객체다")
        _need(_match(_ID_RE, f.get("id")), "folders 의 id 는 16진 16자다")
        _need(_path_ok(f.get("path")), "folders 의 path 꼴이 아니다")
        types = f.get("types")
        _need(isinstance(types, list) and types and all(_match(_EXT_RE, t) for t in types), "folders 의 types 는 소문자 확장자 하나 이상이다")
        _need(isinstance(f.get("keep"), bool), "folders 의 keep 은 참거짓이다")
        _need(f.get("state") in STATES, "folders 의 state 를 모른다")
        _need(_whole(f.get("n"), 0, FILES_MAX + 1), f"folders 의 n 은 0~{FILES_MAX} 이다")
        _need(_match(_FP_RE, f.get("fp")) or (f.get("fp") == "" and f["state"] != "ok"), "folders 의 fp 는 16진 64자다")
        out.append({"fid": f["id"], "path": f["path"], "exts": ",".join(dict.fromkeys(types)), "keep": int(f["keep"]),
                    "state": f["state"], "n": f["n"], "fp": f["fp"]})
    _need(len({f["fid"] for f in out}) == len(out), "folders 의 id 가 겹친다")
    _need(len({f["path"] for f in out}) == len(out), "folders 의 path 가 겹친다")
    return out


# ── 때와 트랜잭션 ─────────────────────────────────────────────────────────────────────────────

def _iso(at):
    return at.isoformat(timespec="seconds")


def _out(raw):
    """DB 의 지역 시각 → 오프셋이 붙은 ISO 초. 빈 값은 None. 시계가 틀린 폰이 적은 달력 끝의 때(0001년)도 None — 그 행 하나로 목록 전체가 지지 않게."""
    try:
        return _iso(datetime.datetime.fromisoformat(raw).astimezone()) if raw else None
    except (ValueError, OverflowError, OSError):
        return None


def _out_ms(ms):
    """파일의 고친 때(밀리초) → 오프셋이 붙은 ISO 초. 0(폰이 모른다)이거나 날짜로 못 읽을 만큼 크면 None."""
    try:
        return _iso(datetime.datetime.fromtimestamp(ms // 1000).astimezone()) if ms else None
    except (ValueError, OverflowError, OSError):
        return None


@contextlib.contextmanager
def _tx(conn):
    """`applink.tx` 에 더해 읽기 앞에서 쓰기 자리를 잡는다 — 읽고 정한 것이 적는 사이에 바뀌지 않는다."""
    with applink.tx(conn):
        if not conn.in_transaction:
            conn.execute("BEGIN IMMEDIATE")
        yield


# ── 닫기와 지우기(커밋은 부르는 쪽) ────────────────────────────────────────────────────────────

def _close(conn, why, now, where, args):
    """조건에 맞는 기다리는 부탁을 관제소가 닫는다 — 폰의 말이 아니라 `by_phone` 은 0 으로 남아, 늦게 온 폰의 결과가 이긴다."""
    conn.execute(f"UPDATE phone_ask SET state='failed', why=?, done_at=? WHERE state='wait' AND {where}", (why, _iso(now), *args))


def _drop(conn, phone_id, fid, now):
    """폴더 하나를 뺀다 — 부탁을 닫고 폴더와 파일 행을 지운다."""
    _close(conn, "folder", now, "phone_id=? AND fid=?", (phone_id, fid))
    conn.execute("DELETE FROM phone_file WHERE phone_id=? AND fid=?", (phone_id, fid))
    conn.execute("DELETE FROM phone_folder WHERE phone_id=? AND fid=?", (phone_id, fid))


def _clear(conn, phone_id, why, now):
    """폰 하나의 부탁을 모두 닫고 폴더와 파일 행을 모두 지운다."""
    _close(conn, why, now, "phone_id=?", (phone_id,))
    conn.execute("DELETE FROM phone_file WHERE phone_id=?", (phone_id,))
    conn.execute("DELETE FROM phone_folder WHERE phone_id=?", (phone_id,))


def forget(conn, phone_id, now=None):
    """폰을 끊었다 — 부탁을 닫고 목록과 폴더, 켠 표시를 지운다. 커밋은 부르는 쪽(`applink.off`)이 한다."""
    _clear(conn, phone_id, "unlinked", now or datetime.datetime.now())
    conn.execute("DELETE FROM phone_watch WHERE phone_id=?", (phone_id,))


_EXPIRED = "state='wait' AND asked_at<=?"
# 시계가 옛날인 폰의 결과가 도구가 읽기 전에 지워지지 않게 부탁한 때도 본다. 같은 파일이 폰의 목록에 서 있는 동안은 지우지 않는다 — 사람이 되돌려
# 놓은 파일의 기록이 없어지면 날마다 도는 도구의 다음 부탁이 새것으로 받아들여져 또 지워진다(`bin/tool` 의 `--again` 막이가 이 행을 본다)
_PURGE = ("state<>'wait' AND done_at<=? AND asked_at<=? AND NOT EXISTS("
          "SELECT 1 FROM phone_folder d JOIN phone_file f ON f.phone_id=d.phone_id AND f.fid=d.fid AND f.fp=d.have_fp "
          "WHERE d.path=phone_ask.folder AND f.name=phone_ask.name AND f.size=phone_ask.size)")


def _cuts(now):
    ask, keep = (_iso(now - datetime.timedelta(days=d)) for d in (ASK_DAYS, KEEP_DAYS))
    return (ask,), (keep, keep)


def _sweep(conn, now):
    ask, keep = _cuts(now)
    _close(conn, "expired", now, "asked_at<=?", ask)
    conn.execute(f"DELETE FROM phone_ask WHERE {_PURGE}", keep)


def sweep(conn, now=None):
    """30일 지난 기다리는 부탁을 닫고, 끝난 지 90일 지난 행을 지운다(같은 파일이 폰 목록에 서 있으면 둔다). 할 것이 없으면 쓰기 자리를 잡지 않는다(읽는 주소도 부른다)."""
    now = now or datetime.datetime.now()
    ask, keep = _cuts(now)
    if conn.execute(f"SELECT EXISTS(SELECT 1 FROM phone_ask WHERE ({_EXPIRED}) OR ({_PURGE}))", ask + keep).fetchone()[0]:
        with _tx(conn):
            _sweep(conn, now)


# ── 폰이 부르는 것 ────────────────────────────────────────────────────────────────────────────

def _rows_n(conn, phone_id, fid, fp):
    return conn.execute("SELECT COUNT(*) FROM phone_file WHERE phone_id=? AND fid=? AND fp=?", (phone_id, fid, fp)).fetchone()[0]


def _wanted(conn, phone_id, fid):
    """이 폴더의 목록을 다시 받아야 하나 — 보이는 폴더이고, 지문이 받은 것과 다르거나 받은 행 수가 폰이 말한 수와 다르다. 뒤의 것은 결과를 받고 뺀
    이름(`done`)의 자리에 같은 이름의 새 파일이 있을 때다 — 지문이 그대로라 안 물으면 그 파일이 영영 안 보인다."""
    f = conn.execute("SELECT * FROM phone_folder WHERE phone_id=? AND fid=?", (phone_id, fid)).fetchone()
    return f["state"] == "ok" and (f["fp"] != f["have_fp"] or _rows_n(conn, phone_id, fid, f["fp"]) != f["n"])


# 폰에 줄 부탁 — 보이는 폴더의 것이고, 넣은 도구가 지금 켜져 있고 `delete` 인 것. `beat` 와 화면의 「기다림」 수가 같은 조건을 쓴다.
_GIVEN = ("FROM phone_ask a JOIN phone_folder f ON f.phone_id=a.phone_id AND f.fid=a.fid "
          "JOIN tool_token t ON t.name=a.tool AND t.off_at='' AND t.phone='delete' "
          "WHERE a.phone_id=? AND a.epoch=? AND a.state='wait' AND f.state='ok'")


def _waiting(conn, phone_id, epoch):
    """이 폰에 줄 부탁을 넣은 차례로 → `(부탁들, 더 있나)`. 폴더 번호로 가리킨다 — 폰은 뺐다 더한 폴더에 새 번호를 준다."""
    rows = conn.execute(f"SELECT a.* {_GIVEN} ORDER BY a.rowid LIMIT ?", (phone_id, epoch, ASKS_PER_BEAT + 1)).fetchall()
    return [{"id": r["rid"], "folder": r["fid"], "name": r["name"], "size": r["size"], "sha1": r["sha1"], "sha256": r["sha256"],
             "place": r["place"], "tool": r["tool"], "at": _out(r["asked_at"])} for r in rows[:ASKS_PER_BEAT]], len(rows) > ASKS_PER_BEAT


def beat(conn, phone_id, data, only_test=False, now=None):
    """폰의 점검 한 번 → `{"want": 목록을 보낼 폴더 번호, "refused": 안 받는 폴더 번호, "asks": 기다리는 부탁, "more": 더 있나}`.

    `epoch` 가 비면 끔이고 `folders` 는 보지 않는다(폴더 꼴이 틀려도 꺼진다). 앞과 다른 켠 번호면 앞 번호의 부탁을, 빠진 폴더면
    그 폴더의 부탁을 닫는다. 번호가 같아도 경로가 바뀐 폴더는 다른 폴더로 본다. `only_test` 면 마지막 마디가 `TEST_FOLDER` 가 아닌 폴더는 어디에도 안 적고 `refused` 로 답한다. 준 부탁은 결과가 올 때까지 또 준다.
    그새 끊긴 폰이면 아무것도 안 적는다(토큰을 잰 뒤 끊겼다 — 지운 이름이 되살아나지 않게)."""
    now = now or datetime.datetime.now()
    _need(isinstance(data, dict), "본문은 객체다")
    epoch = data.get("epoch")
    _need(epoch == "" or _match(_ID_RE, epoch), "epoch 는 16진 16자이거나 빈 글이다")
    folders = _folders(data.get("folders")) if epoch else []
    out = {"want": [], "refused": [], "asks": [], "more": False}
    with _tx(conn):
        if conn.execute("SELECT 1 FROM app_phone WHERE id=? AND off_at=''", (phone_id,)).fetchone() is None:
            return out
        _sweep(conn, now)
        if not epoch:
            _clear(conn, phone_id, "off", now)
            conn.execute("UPDATE phone_watch SET beat_at=?, off_at=CASE WHEN epoch='' THEN off_at ELSE ? END, epoch='' WHERE phone_id=?",
                         (_iso(now), _iso(now), phone_id))
            return out
        _close(conn, "off", now, "phone_id=? AND epoch<>?", (phone_id, epoch))
        conn.execute("INSERT INTO phone_watch(phone_id,epoch,beat_at) VALUES(?,?,?) ON CONFLICT(phone_id) "
                     "DO UPDATE SET epoch=excluded.epoch, beat_at=excluded.beat_at, off_at=''", (phone_id, epoch, _iso(now)))
        if only_test:
            out["refused"] = [f["fid"] for f in folders if not _taken(f["path"], only_test)]
            folders = [f for f in folders if f["fid"] not in out["refused"]]
        told = {f["fid"]: f["path"] for f in folders}
        for r in conn.execute("SELECT fid, path FROM phone_folder WHERE phone_id=?", (phone_id,)).fetchall():
            if told.get(r["fid"]) != r["path"]:
                _drop(conn, phone_id, r["fid"], now)
        for f in folders:
            if f["state"] != "ok":
                f = {**f, "n": 0, "fp": ""}             # 새 행에만 쓰인다 — 있던 행은 앞 값을 둔다
            conn.execute("INSERT INTO phone_folder(phone_id,fid,path,exts,keep,state,n,fp) VALUES(:phone,:fid,:path,:exts,:keep,:state,:n,:fp) "
                         "ON CONFLICT(phone_id,fid) DO UPDATE SET exts=excluded.exts, keep=excluded.keep, state=excluded.state, "
                         "n=CASE WHEN excluded.state='ok' THEN excluded.n ELSE n END, fp=CASE WHEN excluded.state='ok' THEN excluded.fp ELSE fp END",
                         {**f, "phone": phone_id})
        out["want"] = [f["fid"] for f in folders if _wanted(conn, phone_id, f["fid"])]
        out["asks"], out["more"] = _waiting(conn, phone_id, epoch)
    return out


def put_part(conn, phone_id, data, only_test=False, now=None):
    """목록 조각 하나를 받는다. 새 목록은 제 지문 아래 모이고, 마지막 조각까지 말한 수만큼 왔을 때 옛 목록과 한 번에 바뀐다. 지금 것이 아니거나 수가
    안 맞으면 모인 것을 지우고 `Stale` 이다.

    어느 때든 도구는 마지막으로 다 받은 목록을 통째로 본다 — 받는 도중에도, 끊겨도, 수가 틀려도. 서 있는 목록을 처음부터 다시 받을 때(같은
    지문)도 그렇다: 서 있던 행을 빈 지문으로 옮겨 계속 보이게 두고 새 사본은 빈자리에서 모은다. `have_fp` 가 비므로 다 올 때까지 `beat` 가 그
    폴더를 다시 달라고 하고, 다 오면 받은 때(`listed_at`)도 새로 적는다. 이미 다 받은 목록의 뒤 조각이 또 오면(답이 끊겼다) 아무것도 안 바꾼다.

    `only_test` 면 마지막 마디가 `TEST_FOLDER` 가 아닌 폴더의 조각은 `Stale` 이고 아무것도 안 적는다 — 설정을 바꾼 뒤 다음 `beat` 가 그 폴더를
    빼기 전에 온 조각이 이름을 남기지 않게."""
    now = now or datetime.datetime.now()
    _need(isinstance(data, dict), "본문은 객체다")
    epoch, fid, fp, no, last, files = (data.get(k) for k in ("epoch", "folder", "fp", "part", "last", "files"))
    _need(_match(_ID_RE, epoch), "epoch 는 16진 16자다")
    _need(_match(_ID_RE, fid), "folder 는 16진 16자다")
    _need(_match(_FP_RE, fp), "fp 는 16진 64자다")
    _need(_whole(no, 0), "part 는 0 이상의 정수다")
    _need(isinstance(last, bool), "last 는 참거짓이다")
    _need(isinstance(files, list) and len(files) <= PART_ROWS, f"files 는 {PART_ROWS}개까지의 목록이다")
    for f in files:
        _need(isinstance(f, list) and len(f) == 3, "files 의 항목은 이름, 크기, 고친 때 셋이다")
        _need(_name_ok(f[0]), "files 의 이름 꼴이 아니다")
        _need(_whole(f[1], 0) and _whole(f[2], 0), "files 의 크기와 때는 0 이상의 정수다")
    here = (phone_id, fid)
    with _tx(conn):
        d = conn.execute("SELECT f.* FROM phone_folder f JOIN phone_watch w ON w.phone_id=f.phone_id "
                         "WHERE f.phone_id=? AND f.fid=? AND f.fp=? AND w.epoch=?", (*here, fp, epoch)).fetchone()
        if d is None:
            raise Stale("지금 목록이 아니다")
        if not _taken(d["path"], only_test):
            raise Stale("받는 폴더가 아니다")
        have = d["have_fp"]
        if fp == have:
            if no:
                return
            conn.execute("UPDATE phone_file SET fp='' WHERE phone_id=? AND fid=? AND fp=?", (*here, fp))
            conn.execute("UPDATE phone_folder SET have_fp='' WHERE phone_id=? AND fid=?", here)
            have = ""
        if no == 0:
            conn.execute("DELETE FROM phone_file WHERE phone_id=? AND fid=? AND fp<>?", (*here, have))
        conn.executemany("INSERT OR REPLACE INTO phone_file(phone_id,fid,fp,name,size,mtime) VALUES(?,?,?,?,?,?)",
                         [(*here, fp, *f) for f in files])
        got = _rows_n(conn, *here, fp)
        wrong = got > d["n"] or (last and got != d["n"])
        if wrong:
            conn.execute("DELETE FROM phone_file WHERE phone_id=? AND fid=? AND fp=?", (*here, fp))
        elif last:
            conn.execute("DELETE FROM phone_file WHERE phone_id=? AND fid=? AND fp<>?", (*here, fp))
            conn.execute("UPDATE phone_folder SET have_fp=?, listed_at=? WHERE phone_id=? AND fid=?", (fp, _iso(now), *here))
    if wrong:                       # 지운 것을 커밋한 뒤에 올린다 — 안에서 올리면 되돌아간다
        raise Stale("목록의 수가 안 맞는다")


def _told(v, name):
    """`done` 의 목록 하나를 잰다 — 항목마다 `id` 는 글, `at` 은 읽을 수 있는 때."""
    _need(isinstance(v, list), f"{name} 는 목록이다")
    for it in v:
        _need(isinstance(it, dict), f"{name} 의 항목은 객체다")
        _need(_writable(it.get("id")), f"{name} 의 id 는 글이다")
        _need(applink._seen_at(it.get("at"), _NO_CUT) is not None, f"{name} 의 at 을 읽을 수 없다")
    return v


def _keep_until(raw, now):
    """보관 끝 — 앞날이 맞으니 지금으로 자르지 않는다. 30일 뒤를 넘으면(폰 시계가 틀렸다) 결과는 받고 이 칸만 비운다."""
    at = applink._seen_at(raw, _NO_CUT) if raw else ""
    return at if at and at <= _iso(now + datetime.timedelta(days=KEEP_AHEAD_DAYS)) else ""


def done(conn, phone_id, data, now=None):
    """폰이 알린 결과와 되살림을 적고 새로 적은 수를 준다. 부탁 번호로만 찾는다 — 끊었다 다시 이은 폰이 옛 부탁의 결과를 알릴 수 있다. 관제소가
    닫은 부탁도 폰의 결과로 바꾸고, 폰의 결과가 이미 있으면 그대로 둔다(되풀이 전송). 모르는 번호는 넘어간다."""
    now = now or datetime.datetime.now()
    _need(isinstance(data, dict), "본문은 객체다")
    items, back = _told(data.get("items", []), "items"), _told(data.get("restored", []), "restored")
    _need(len(items) + len(back) <= DONE_MAX, f"items 와 restored 는 합쳐 {DONE_MAX}개까지다")
    for it in items:
        _need(it.get("result") in RESULTS, "items 의 result 를 모른다")
        _need(not it.get("keep_until") or applink._seen_at(it["keep_until"], _NO_CUT) is not None, "items 의 keep_until 을 읽을 수 없다")
    n = 0
    with _tx(conn):
        for it in items:
            word, why = it["result"], ""
            if word == "failed":
                why = it.get("why")
                why = why if isinstance(why, str) and why in WHYS else "io"
            keep = _keep_until(it.get("keep_until"), now) if word == "deleted" else ""
            cur = conn.execute("UPDATE phone_ask SET state=?, why=?, by_phone=1, done_at=?, keep_until=? WHERE rid=? AND by_phone=0",
                               (word, why, applink._seen_at(it["at"], now), keep, it["id"]))
            n += cur.rowcount
            if cur.rowcount and word in ("deleted", "gone"):
                # 다음 목록 전에 도구가 또 부탁하지 않게 — 다시 이었거나 폴더를 다시 더한 폰은 번호가 바뀌어 알린 폰의 같은 경로로 찾는다
                conn.execute("DELETE FROM phone_file WHERE phone_id=:p AND (fid, name) IN (SELECT f.fid, a.name FROM phone_ask a "
                             "JOIN phone_folder f ON f.phone_id=:p AND f.path=a.folder WHERE a.rid=:rid)", {"p": phone_id, "rid": it["id"]})
        for it in back:
            n += conn.execute("UPDATE phone_ask SET restored_at=? WHERE rid=? AND state='deleted' AND restored_at=''",
                              (applink._seen_at(it["at"], now), it["id"])).rowcount
    return n


# ── 도구가 부르는 것 ──────────────────────────────────────────────────────────────────────────

def _ask_dict(r):
    return {"rid": r["rid"], "tool": r["tool"], "key": r["key"], "folder": r["folder"], "name": r["name"], "size": r["size"],
            "sha256": r["sha256"], "phone": r["phone_id"],
            "place": r["place"], "state": r["state"], "why": r["why"] if r["state"] == "failed" else None, "asked_at": _out(r["asked_at"]),
            "done_at": _out(r["done_at"]), "keep_until": _out(r["keep_until"]), "restored_at": _out(r["restored_at"])}


def _ask_row(conn, tool, key):
    return conn.execute("SELECT * FROM phone_ask WHERE tool=? AND key=?", (tool, key)).fetchone()


def ask(conn, tool, data, only_test=False, now=None):
    """지우기 부탁 하나를 넣는다 → `(부탁, 새로 만들었나)`. 같은 열쇠가 있으면 같은 파일이고 `phone` 이 그 폰이거나 없을 때만 그 부탁을 준다 — 폴더를 이미 뺐어도 준다(결과를 묻는
    도구가 까닭을 읽는다). 목록에 없는 이름도 받는다(폰이 「이미 없음」으로 답한다). 이어진 폰에만 넣는다. `only_test` 면 받는 폴더가 아닌 곳의 새
    부탁은 `Bad` 이고, 있던 부탁은 그대로 준다."""
    now = now or datetime.datetime.now()
    _need(isinstance(data, dict), "본문은 객체다")
    key, folder, name, size, place, phone = (data.get(k) for k in ("key", "folder", "name", "size", "place", "phone"))
    _need(_match(tooltoken.KEY_RE, key), "key 꼴이 아니다(영문·숫자·._~:/@#+- 1~120자)")
    _need(_path_ok(folder), "folder 꼴이 아니다")
    _need(_name_ok(name), "name 꼴이 아니다")
    _need(_whole(size, 1), "size 는 1 이상의 정수다")
    sha = {}
    for k, rx in _HASH_RE.items():
        v = data.get(k)
        v = v.lower() if isinstance(v, str) else v
        _need(v is None or _match(rx, v), f"{k} 꼴이 아니다")
        sha[k] = v or ""
    _need(any(sha.values()), "sha1 이나 sha256 이 있어야 한다")
    _need(place is None or (_writable(place) and len(place) <= PLACE_MAX), f"place 는 {PLACE_MAX}자까지의 글이다")
    _need(phone is None or _whole(phone, 1), "phone 은 폰 번호다")
    with _tx(conn):
        old = _ask_row(conn, tool, key)
        if old is not None:
            _need((old["folder"], old["name"], old["size"], old["sha1"], old["sha256"]) == (folder, name, size, sha["sha1"], sha["sha256"]),
                  "같은 열쇠의 부탁이 다른 파일이다")
            _need(phone is None or phone == old["phone_id"], "같은 열쇠의 부탁이 다른 폰의 것이다")
            return _ask_dict(old), False
        _need(_taken(folder, only_test), "folder 는 이 관제소가 받는 폴더가 아니다(시험 폴더만 받는다)")
        on = conn.execute("SELECT f.phone_id, f.fid, f.exts, w.epoch FROM phone_folder f JOIN phone_watch w ON w.phone_id=f.phone_id AND w.epoch<>'' "
                          "JOIN app_phone p ON p.id=f.phone_id AND p.off_at='' WHERE f.path=? AND (? IS NULL OR f.phone_id=?)", (folder, phone, phone)).fetchall()
        _need(on, "folder 는 폰이 지켜보는 폴더가 아니다")
        _need(len(on) == 1, "folder 를 지켜보는 폰이 둘 이상이다 — phone 이 있어야 한다")
        d = on[0]
        _need("." in name and name.rpartition(".")[2].lower() in d["exts"].split(","), "name 은 폰에서 고른 종류가 아니다")
        conn.execute("INSERT INTO phone_ask(rid,tool,key,phone_id,fid,epoch,folder,name,size,sha1,sha256,place,asked_at) "
                     "VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)", (secrets.token_hex(8), tool, key, d["phone_id"], d["fid"], d["epoch"], folder, name, size,
                                                          sha["sha1"], sha["sha256"], place or "", _iso(now)))
        return _ask_dict(_ask_row(conn, tool, key)), True


def find(conn, tool, key):
    """이 도구의 그 열쇠의 부탁, 없으면 None."""
    r = _ask_row(conn, tool, key)
    return None if r is None else _ask_dict(r)


def asks(conn, tool, key=None, state=None, limit=500):
    """이 도구가 넣은 부탁들, 새것부터."""
    sweep(conn)
    return [_ask_dict(r) for r in conn.execute("SELECT * FROM phone_ask WHERE tool=? AND (? IS NULL OR key=?) AND (? IS NULL OR state=?) "
                                               "ORDER BY rowid DESC LIMIT ?", (tool, key, key, state, state, limit))]


def _folder_rows(conn, phone_id, only_test):
    return [d for d in conn.execute("SELECT * FROM phone_folder WHERE phone_id=? ORDER BY path", (phone_id,)).fetchall()
            if _taken(d["path"], only_test)]


def listing(conn, folder=None, phone=None, only_test=False):
    """폰마다 지켜보는 폴더와 파일. 끈 폰은 `on` 이 거짓이고 폴더가 없으며, 한 번도 안 켠 폰과 끊은 폰은 안 나온다. `count` 는 폰이 말한 수라
    새 목록을 받는 도중에는 `files` 와 다를 수 있다. `complete` 는 `files` 가 폰이 마지막으로 알린 목록 그대로일 때만 참이다 — 폴더가 보이고,
    지문이 받은 것과 같고, 행 수가 말한 수와 같다. `only_test` 면 시험 폴더의 것만 나온다."""
    out = []
    for p in conn.execute("SELECT p.id, p.label, w.epoch, w.beat_at FROM phone_watch w JOIN app_phone p ON p.id=w.phone_id AND p.off_at='' "
                          "WHERE ? IS NULL OR p.id=? ORDER BY p.id", (phone, phone)).fetchall():
        folders = []
        for d in _folder_rows(conn, p["id"], only_test):
            if folder is not None and d["path"] != folder:
                continue
            files = [{"name": f["name"], "size": f["size"], "modified": _out_ms(f["mtime"])} for f in conn.execute(
                "SELECT name, size, mtime FROM phone_file WHERE phone_id=? AND fid=? AND fp=? ORDER BY name", (p["id"], d["fid"], d["have_fp"]))]
            complete = d["state"] == "ok" and d["fp"] == d["have_fp"] and len(files) == d["n"]
            folders.append({"folder": d["path"], "types": d["exts"].split(","), "keep": bool(d["keep"]), "state": d["state"], "count": d["n"],
                            "complete": complete, "at": _out(d["listed_at"]), "files": files})
        out.append({"id": p["id"], "label": p["label"], "on": bool(p["epoch"]), "at": _out(p["beat_at"]), "folders": folders})
    return out


def summary(conn, phone_id, only_test=False, now=None):
    """설정 화면의 폰 한 줄에 쓰는 값. 한 번도 안 켠 폰이면 None. `n_files` 는 보이는(`ok`) 폴더의 파일 수만 더한다 — 펼쳐 보이는 수와 같게. `wait` 는
    지금 폰에 줄 부탁만 세고(`_GIVEN`), `last` 는 끝난 부탁을 결과가 난 때의 새것부터 20건이다. `only_test` 면 폴더, 수, 결과 모두 시험 폴더의 것만이다."""
    sweep(conn, now)
    w = conn.execute("SELECT * FROM phone_watch WHERE phone_id=?", (phone_id,)).fetchone()
    if w is None:
        return None
    folders = [{"path": d["path"], "types": d["exts"].split(","), "keep": bool(d["keep"]), "state": d["state"], "n": d["n"]}
               for d in _folder_rows(conn, phone_id, only_test)]
    ended = conn.execute("SELECT * FROM phone_ask WHERE phone_id=? AND state<>'wait' ORDER BY done_at DESC, rowid DESC LIMIT ?",
                         (phone_id, -1 if only_test else LAST_ROWS))
    last = itertools.islice((r for r in ended if _taken(r["folder"], only_test)), LAST_ROWS)
    return {"on": bool(w["epoch"]), "off_at": _out(w["off_at"]), "beat_at": _out(w["beat_at"]), "noaccess": any(d["state"] == "noaccess" for d in folders),
            "n_folders": len(folders), "n_files": sum(d["n"] for d in folders if d["state"] == "ok"),
            "wait": sum(_taken(r["folder"], only_test) for r in conn.execute(f"SELECT a.folder {_GIVEN}", (phone_id, w["epoch"]))),
            "folders": folders, "last": [_ask_dict(r) for r in last]}
