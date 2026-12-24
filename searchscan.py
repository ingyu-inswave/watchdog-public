"""색인 원문 훑기(이슈 #20646, 설계 `specs/2026-12-23-find-here-20646-design.md` 5절) — 대소문자·낱말 단위·정규식 단추가
켜지면 이슈·기록·문서·대화를 색인 질의(`textindex.search`) 대신 `search.db` 의 글을 처음부터 보며 찾는다. 색인은 그 셋을
가리지 못하고, 색인의 후보를 걸러 쓰면 상한 뒤의 맞는 행이 빠진다.

**훑는 일은 이 파일을 따로 띄운 파이썬이 한다.** 사람이 친 정규식은 되짚기가 폭주할 수 있는데, `re` 는 도는 동안 GIL 을
쥐므로 콘솔 안에서 돌리면 화면 전체가 멎는다. 따로 띄우면 그만둘 때 죽이면 된다. 부르는 쪽은 `scan` 하나다.

자식은 표준 입력으로 JSON 한 줄을 받아 표준 출력에 NDJSON 을 낸다 — 첫 줄 `{"asof": …}`, 찾는 대로 `{"row": […]}`, 끝 줄
`{"cut": …}` 또는 `{"error": …}`. 끝 줄이 없으면 도중에 죽은 것이다.

**등급.** 제목에 모두 들면 1, 본문에 모두 들면 2, 제목·본문·diff 에 흩어져 들면 3 이다(`textindex` 의 등급과 같은 뜻이고,
구 맞음 0 과 부분문자열 4 는 가르지 않는다). 제목을 전부 먼저 보고(짧다) 본문은 최근에 바뀐 것부터 본다."""
import collections
import ctypes
import json
import os
import queue
import re
import signal
import sqlite3
import subprocess
import sys
import threading
import time
import urllib.parse
import warnings

import codecache
import searchq
import textindex

BAD_REGEX = "이 종류에서는 이 정규식을 못 읽는다"
FLUSH_SEC = 0.2                  # `on_rows` 를 부르는 간격 — 첫 행은 바로 보낸다
PR_SET_PDEATHSIG = 1             # <linux/prctl.h>


# ── 콘솔 쪽 ────────────────────────────────────────────────────────────────────

def scan(kinds, text, opts, *, limit, grades=None, per_kind=None, injected=False, exact=False, cancel=None,
         on_rows=None):
    """`kinds` 의 글에서 `text` 를 찾는다 → `textindex.Result`. `opts` 는 `searchstream.parse_opts` 의 꼴이다. `limit` 행을
    채우면 멈추고 `cut` 이다. `grades` 는 (하한, 상한) 등급 — 상한(`limit`)보다 먼저 거른다. `per_kind` 를 주면 종류마다
    그만큼까지만 받아 많은 종류가 적은 종류를 밀어내지 않는다. `exact` 면 친 글 전체가 글자 그대로의 구 하나다. `cancel`(`threading.Event`)이 서면 자식을 죽이고 그때까지의 행을 `cut` 으로 낸다.
    `on_rows(hits)` 는 새로 찾은 행을 `FLUSH_SEC` 안에 이 스레드에서 부른다 — 끝날 때 남은 마지막 묶음은 부르지 않고 결과에만 든다."""
    kinds = tuple(dict.fromkeys(kinds or ()))
    asof = {k: None for k in kinds}
    if not os.path.isfile(textindex.db_path()):
        return textindex.Result([], asof, False, True, None)
    if cancel is not None and cancel.is_set():
        return textindex.Result([], asof, True, False, None)
    ask = {"db": textindex.db_path(), "kinds": kinds, "text": text, "regex": opts["regex"], "word": opts["word"],
           "case": opts["case"], "limit": limit, "grades": grades, "per_kind": per_kind, "injected": injected,
           "exact": exact, "parent": os.getpid()}
    hits, fresh, said, end = [], [], 0.0, None
    lines = queue.SimpleQueue()
    p = subprocess.Popen([sys.executable, os.path.abspath(__file__)], stdin=subprocess.PIPE, stdout=subprocess.PIPE)
    # 읽기는 따로 선다 — 여기서 다음 줄을 기다리면 자식이 식에 갇힌 동안 이미 받은 행을 내보내지 못한다
    reader = threading.Thread(target=_read, args=(p.stdout, lines), name="searchscan-read", daemon=True)
    reader.start()
    try:
        if cancel is not None:
            codecache._watch(p, cancel)
        try:
            with p.stdin:
                p.stdin.write(json.dumps(ask).encode() + b"\n")
        except BrokenPipeError:
            pass                       # 뜨자마자 죽었다 — 끝 줄이 없으니 아래에서 오류가 된다
        while True:
            wait = max(0.0, said + FLUSH_SEC - time.monotonic()) if fresh and on_rows is not None else None
            try:
                raw = lines.get(timeout=wait)
            except queue.Empty:
                on_rows(fresh)
                fresh, said = [], time.monotonic()
                continue
            if raw is None:
                break
            try:
                got = json.loads(raw)
            except ValueError:
                break                  # 쓰다가 죽은 반쪽 줄
            if "asof" in got:
                asof = got["asof"]
            elif "row" in got:
                hits.append(textindex.Hit(*got["row"]))
                fresh.append(hits[-1])
            else:
                end = got
    finally:
        p.kill()                       # 이미 끝났으면 아무 일도 없다
        p.wait()
        reader.join()                  # 자식이 죽었으니 출력이 끊겨 곧 끝난다 — 읽는 중에 닫지 않는다
        p.stdout.close()
    hits.sort(key=lambda h: h.grade)   # 같은 등급 안은 온 차례(최근에 바뀐 것부터)
    if end is None:
        stopped = cancel is not None and cancel.is_set()
        return textindex.Result(hits, asof, True, False, None if stopped else "찾다가 멈췄다")
    return textindex.Result(hits, asof, bool(end.get("cut")), False, end.get("error"))


def _read(out, lines):
    """자식의 출력을 줄마다 넘기고, 끝나면 None 을 넘긴다."""
    try:
        for raw in out:
            lines.put(raw)
    finally:
        lines.put(None)


# ── 자식 쪽 ────────────────────────────────────────────────────────────────────

def _die_with(parent):
    """부모가 죽으면 커널이 이 프로세스를 죽인다. 식 하나에 갇혀 있으면 끊긴 출력을 알 수도, 신호 처리기를 돌릴 수도
    없어서 SIGKILL 이어야 한다. 걸기 전에 이미 죽었으면 신호가 안 오므로 부모를 한 번 본다.
    커널은 「띄운 스레드」 가 끝나도 신호를 보낸다 — `scan` 은 그 스레드에서 자식을 끝까지 기다리므로 겹치지 않는다."""
    ctypes.CDLL(None, use_errno=True).prctl(PR_SET_PDEATHSIG, signal.SIGKILL)
    if os.getppid() != parent:
        sys.exit(1)


def _say(**line):
    sys.stdout.write(json.dumps(line) + "\n")
    sys.stdout.flush()


def _patterns(text, regex, word, case, exact=False):
    """친 글 → 모두 맞아야 하는 식 목록. 정규식이면 글 전체가 식 하나, `exact` 면 글 전체가 글자 그대로 하나, 아니면
    낱말마다 하나다."""
    regex = regex and not exact
    # 자동은 코드 탭(rg `-S`)처럼 — 대문자를 쳤으면 가린다. 정규식의 `\S`·`\W` 는 대문자를 친 것이 아니다
    plain = re.sub(r"\\.", "", text) if regex else text
    fold = case == "i" or (case != "s" and codecache._case_insensitive(plain))
    if regex:
        srcs = [text] if text.strip() else []
    elif exact:
        srcs = [re.escape(searchq.nfkc_keep_jamo(text).strip())] if text.strip() else []
    else:
        srcs = [re.escape(c) for c in textindex.parse_chunks(text, fold=False)]
    if word:
        # 앞머리의 `(?i)` 꼴은 식의 맨 앞에만 설 수 있다 — 감싸는 글 밖으로 뺀다
        cut = [re.match(r"(?:\(\?[aiLmsux]+\))*", s).end() for s in srcs]
        srcs = [rf"{s[:n]}(?<!\w)(?:{s[n:]})(?!\w)" for s, n in zip(srcs, cut)]
    return [re.compile(s, re.I if fold else 0) for s in srcs]


def _candidates(text, regex):
    """본문 후보를 줄이는 `fts_tri` 식 — 세 글자 이상 이어진 가장 긴 낱말의 trigram. 없으면 None(전부 훑는다). 색인은
    대소문자를 접으므로 후보는 맞는 행을 모두 담는다."""
    probe = "" if regex else max(textindex.parse_chunks(text), key=len, default="")
    if len(probe) < textindex.TRI_MIN:
        return None
    return " AND ".join('"' + g.replace('"', '""') + '"' for g in textindex._grams(probe))


def _grade(pats, title, body, diff):
    """제목 전부가 맞는 행은 앞에서 걸렀다 → 2, 3 또는 None."""
    grade = 2
    for p in pats:
        if p.search(body):
            continue
        if not (p.search(title) or p.search(diff)):
            return None
        grade = 3
    return grade


def _snip(pats, text):
    """맞은 자리 둘레의 창 — 색인 질의의 발췌와 같은 크기다. 맞은 자리가 없으면 글 머리."""
    m = next(filter(None, (p.search(text) for p in pats)), None)
    at = m.start() if m else 0
    lo = max(0, at - textindex.SNIP_BEFORE)
    spans = ((at - lo, m.end() - lo),) if m else ()
    return codecache.snippet(text[lo:lo + textindex.SNIP_SPAN], spans)[0]


def _find(conn, ask, pats):
    """맞는 행을 `(rowid, 종류, 등급)` 으로 하나씩 — 제목 전부, 그다음 본문. 등급 범위 밖은 내지 않는다."""
    kinds = ask["kinds"]
    spans = [textindex.id_range(k) for k in kinds]
    lo, hi = min(s[0] for s in spans), max(s[1] for s in spans)
    where = f"kind IN ({','.join('?' * len(kinds))})" + ("" if ask["injected"] else " AND injected = 0")
    low, high = ask.get("grades") or (0, 4)
    seen = set()
    if set(kinds) - set(textindex.TITLELESS_KINDS):
        # `NOT INDEXED`: 종류 색인으로 읽으면 차례를 세우려고 글을 모두 모은 뒤에야 첫 행을 낸다. rowid 차례로 읽는다
        for i, kind, title in conn.execute(f"SELECT id, kind, title FROM doc NOT INDEXED WHERE id >= {lo} AND id < {hi}"
                                     f" AND title != '' AND {where} ORDER BY id DESC", kinds):
            if all(p.search(title) for p in pats):
                seen.add(i)
                if low <= 1 <= high:
                    yield i, kind, 1
    if high < 2:
        return
    tri = _candidates(ask["text"], ask["regex"] and not ask.get("exact"))
    if tri is None:
        rows = conn.execute(f"SELECT id, kind, title, body, diff FROM doc NOT INDEXED WHERE id >= {lo} AND id < {hi}"
                            f" AND {where} ORDER BY id DESC", kinds)
    else:
        rows = conn.execute("SELECT doc.id, doc.kind, doc.title, doc.body, doc.diff FROM fts_tri CROSS JOIN doc"
                            f" ON doc.id = fts_tri.rowid WHERE fts_tri MATCH ? AND fts_tri.rowid >= {lo}"
                            f" AND fts_tri.rowid < {hi} AND {where} ORDER BY fts_tri.rowid DESC", (tri, *kinds))
    for i, kind, title, body, diff in rows:
        if i not in seen and (grade := _grade(pats, title, body, diff)) and low <= grade <= high:
            yield i, kind, grade


def _row(conn, pats, i, grade):
    """`textindex.Hit` 의 칸 차례 그대로."""
    # 제목이 맞은 큰 리포트의 글을 발췌 때문에 다 훑지 않는다 — 앞부분만 본다(색인 질의의 발췌와 같다)
    body, diff = (f"substr({c}, 1, {textindex.SNIP_SCAN})" if grade == 1 else c for c in ("body", "diff"))
    kind, key, title, href, at, copies, meta, *texts = conn.execute(
        "SELECT kind, key, COALESCE(NULLIF(label, ''), NULLIF(title, ''), key), href, at, copies, meta,"
        f" {body}, {diff} FROM doc WHERE id = ?", (i,)).fetchone()
    text = next((t for t in texts if any(p.search(t) for p in pats)), texts[0] or texts[1])
    try:
        md = json.loads(meta) if meta else {}
    except ValueError:
        md = {}
    return (kind, key, title, href or "", _snip(pats, text), at or "", grade, 0.0, copies or 1,
            md if isinstance(md, dict) else {})


def _run(ask):
    conn = sqlite3.connect(f"file:{urllib.parse.quote(ask['db'])}?mode=ro", uri=True)
    conn.execute("PRAGMA query_only=1")
    _say(asof=textindex._asof(conn, ask["kinds"]))
    try:
        pats = _patterns(ask["text"], ask["regex"], ask["word"], ask["case"], ask.get("exact"))
    except (re.error, ValueError, OverflowError, RecursionError):
        return {"error": BAD_REGEX}
    if not pats or not ask["kinds"]:
        return {"cut": False}
    # 행마다 바로 쓴다 — 모아 두면 다음 글에서 식이 폭주해 죽을 때 찾은 행을 잃는다
    took, full = collections.Counter(), False
    for i, kind, grade in _find(conn, ask, pats):
        if ask.get("per_kind") and took[kind] >= ask["per_kind"]:
            full = True                # 그 종류는 더 있다 — 다른 종류를 마저 본다
            continue
        took[kind] += 1
        _say(row=_row(conn, pats, i, grade))
        if sum(took.values()) >= ask["limit"]:
            return {"cut": True}
    return {"cut": full}


def main():
    ask = json.loads(sys.stdin.buffer.readline())
    _die_with(ask["parent"])
    warnings.simplefilter("ignore")    # 식의 모호한 꼴 경고가 콘솔 기록에 쌓인다
    try:
        end = _run(ask)
    except sqlite3.Error as e:
        end = {"error": f"{type(e).__name__}: {e}"}
    _say(**end)


if __name__ == "__main__":
    import dbdoor
    dbdoor.beside("searchscan")           # 콘솔의 자식 — DB 파일 곁에서 돈다 — DB 문을 안 지난다(이슈 #20676)
    main()
