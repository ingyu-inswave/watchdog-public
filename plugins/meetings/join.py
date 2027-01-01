"""나뉜 녹음을 회의록 하나로 — 합치기, 더하기, 되돌리기, 다시 합치기, 지우기(이슈 #20811 설계 4절).

나뉜 회의록의 `raw.txt`·`notes.md`·`meta.json` 은 고치지 않는다. 그래서 되돌리기는 표시 하나를 바꾸는 일이다. 정본은 합친 회의록 폴더의
`join.json` 하나다(`joinfile`). 바꾸는 일은 모두 `locked()` 안에서 하고, 정리 세션은 잠금 밖에서 띄운다.

이어진 녹음을 알아보는 일(`heads`·`linked`·`offers`)과 글이 되기 전에 묶은 것을 끝내는 일(`settle`)도 여기다. 묶음은 `apprec` 의
`rec.json` 이 든다. 콘솔의 글 받기, 5분 일, 사람의 단추가 같은 묶음을 함께 끝내려 들어, 정리를 띄울 빚은 회의록 메타의 `wait` 하나로
센다 — `true` 는 미뤄 두고 아무도 안 띄운 것, 수는 띄우러 간 때다. 발사가 적히면(`meetings._record_run`) 없어진다. 잠금의 차례는
늘 `locked()`, `picks.locked`, `apprec` 의 잠금이다."""
import contextlib
import fcntl
import json
import math
import os
import re
import shutil
import sqlite3
import sys
import threading
import time
import traceback
import unicodedata

import apprec
import audiofind
import customer
import defaults
import joinfile
import meetings
import picks
import repo_state
import tracker
import wdhome

MAX_PARTS, MAX_SECS, FAR_S = 10, 6 * 3600, 3600
SOURCE = "join"
CACHE_DIR = wdhome.path("spk-cache")       # `spk/identify.py` 가 이은 소리를 두는 자리 — 차례가 바뀌면 지워야 새로 만든다
LOCK_NAME = ".join.lock"
TMP_PREFIX = ".join-"                      # 쓰다 만 폴더. `.` 으로 시작해야 보존 정리가 깨진 회의로 보고 멎지 않는다
NOTES_ASIDE = "notes.before-add.md"        # 더하면 시계가 바뀐다 — 다시 정리할 때까지 옛 정리본을 아무도 읽지 않게 비켜 둔다
PICKS_BACKUP = "picks.before-add.json"     # 더하기가 확정되기 전의 고른 할 일. 끊긴 뒤 다른 것을 더하면 여기서부터 다시 한다

_GUARD = threading.RLock()
_depth = 0


class Refused(Exception):
    """합치지 않는다. `soon` 은 기다리면 저절로 풀리는 까닭이라는 뜻이다."""

    def __init__(self, code, why, soon=False):
        super().__init__(why)
        self.code, self.why, self.soon = code, why, soon


@contextlib.contextmanager
def locked():
    """합친 기록을 바꾸는 일의 잠금 — 스레드와 프로세스를 함께 세운다. 같은 스레드는 다시 들어간다(`handle_delete` → `remove`)."""
    global _depth
    with _GUARD:
        if _depth:
            yield
            return
        os.makedirs(meetings.MEETINGS_DIR, exist_ok=True)
        with open(os.path.join(meetings.MEETINGS_DIR, LOCK_NAME), "a") as f:
            fcntl.flock(f, fcntl.LOCK_EX)
            _depth = 1
            try:
                yield
            finally:
                _depth = 0


# ── 읽기 ──────────────────────────────────────────────────────────────────

def _folder(mid):
    return os.path.join(meetings.MEETINGS_DIR, mid)


def load(mid):
    """이 회의록의 합친 기록. 없거나 못 읽으면 None — 화면은 보통 회의록으로 보인다. 바꾸는 일은 `_strict` 로 읽는다."""
    try:
        return joinfile.load(meetings.MEETINGS_DIR, mid)
    except joinfile.Broken:
        return None


def _strict(mid):
    try:
        return joinfile.load(meetings.MEETINGS_DIR, mid)
    except joinfile.Broken:
        raise Refused(409, "합친 기록(join.json)을 읽지 못한다") from None


def _need(mid):
    rec = _strict(mid)
    if rec is None:
        raise Refused(404, "없는 합친 회의록이다")
    return rec


def _up():
    return joinfile.index(meetings.MEETINGS_DIR)[0]


def parent(mid):
    """이 회의록이 든 합친 회의록, 없으면 `""`."""
    return _up().get(mid, "")


def closed(mid):
    """이 회의록에서 하는 일을 막는 까닭, 없으면 `""` — 합친 것에 든 회의록(다른 합친 것에 들어간 것도)과 되돌린 합친 회의록이다."""
    if parent(mid):
        return "합친 회의록에 들어 있다 — 합친 회의록에서 한다"
    if (load(mid) or {}).get("undone"):
        return "합치기를 되돌린 회의록이다"
    return ""


def hidden():
    """목록에 안 서는 mid — 합쳐진 것과 되돌린 합친 것. 못 읽으면 비었다 — 목록이 통째로 지는 것보다 다 보이는 것이 낫다."""
    try:
        recs = joinfile.records(meetings.MEETINGS_DIR)[0]
        return set(joinfile.parents(recs)) | {m for m, r in recs.items() if r["undone"]}
    except Exception:  # noqa: BLE001 — 화면에만 쓴다. 막는 판정(`closed`)은 삼키지 않는다
        traceback.print_exc()
        return set()


# ── 이름, 시작, 길이 ───────────────────────────────────────────────────────

_NAME_EXTS = audiofind.AUDIO_EXTS + (".txt", ".md")
_CLOCK = re.compile(r"(?<!\d)(?:\d{8}|\d{6})[_\- ]\d{6}(?!\d)")
_HEAD = re.compile(r"^(?:음성|통화 녹음|통화)(?=[\s_]|$)")
_TAIL_NO = re.compile(r"(?:[\s_\-.#·]*\(?\d+\)?)+$")
_EDGE = " _-.#·"


def _unclocked(name):
    """파일 이름이나 제목에서 확장자, 표식, 녹음 시각을 뗀 것."""
    s = unicodedata.normalize("NFC", name or "")
    root, ext = os.path.splitext(s)
    if ext.lower() in _NAME_EXTS:
        s = root
    if audiofind.PULL_MARK:
        s = s.replace(audiofind.PULL_MARK, "")
    s = audiofind._ORIG.sub("", s.strip())
    return _CLOCK.sub("", s).strip(_EDGE)


def _bare(name):
    """`_unclocked` 에서 끝의 번호까지 뗀 것 — 낱말 사이는 그대로 둔다."""
    return _TAIL_NO.sub("", _unclocked(name)).strip(_EDGE)


def name_root(name):
    """같은 회의를 나눠 녹음했는지 견주는 이름의 뿌리 — 머리의 「음성」·「통화」 표식, 숫자, 구분 글자까지 뗀다."""
    return re.sub(r"[\W\d_]+", "", _HEAD.sub("", _bare(name)))


def _title(metas):
    """뿌리가 같으면 번호를 뗀 이름, 아니면 맨 앞 회의록의 제목."""
    titles = [m.get("title") or "" for m in metas]
    roots = {name_root(t) for t in titles}
    if len(roots) == 1 and "" not in roots:
        return _bare(titles[0]) or titles[0]
    return titles[0]


def _clock(text, form):
    try:
        return time.mktime(time.strptime(str(text or ""), form))
    except (ValueError, OverflowError):
        return None


def start_of(mid, meta):
    """`(녹음을 시작한 때, 녹음 시각을 아나)` — 녹음 시각, 파일 이름 속 시각, 올린 시각의 차례다. 합친 회의록은 맨 앞 녹음의 것."""
    rec = load(mid)
    if rec:
        first = rec["parts"][0]
        head = meetings.load_meta(first["mid"]) if first["mid"] != mid else None
        return float(first["at"]), bool(head) and start_of(first["mid"], head)[1]
    meta = meta or {}
    for text in (meta.get("rec_at"), apprec.at_of(str(meta.get("rec_name") or meta.get("orig_name") or ""))):
        got = _clock(text, "%y%m%d_%H%M%S")
        if got is not None:
            return got, True
    for text, form in ((mid[:15], "%Y%m%d-%H%M%S"), (meta.get("created"), "%Y-%m-%d %H:%M")):
        got = _clock(text, form)
        if got is not None:
            return got, False
    return 0.0, False


def length_of(mid, meta, probe=True):
    """녹음 길이(올림한 초), 모르면 0. 소리, 화자 구간의 끝, 마지막 시각 줄 가운데 가장 긴 것 — 이은 글의 다음 녹음이 앞 녹음의
    말과 겹치지 않게다. `probe=False` 면 소리를 재지 않는다."""
    rec = load(mid)
    if rec:
        last = rec["parts"][-1]
        return last["offset"] + last["length"]
    ends = [0]
    ends += [at for at, _text in meetings._raw_blocks(meetings.read_text(mid, "raw.txt") or "")]
    speakers = meetings.load_speakers(mid)
    for cluster in (speakers.get("clusters") or []) if isinstance(speakers, dict) else []:
        ends += [turn[1] for turn in cluster.get("turns") or []]
    if probe:
        src = audiofind.resolve_audio(*audiofind.match_names(meta or {}))
        if src:
            ends.append(audiofind.seconds(src))
    return math.ceil(max(ends))


# ── 글 잇기 ────────────────────────────────────────────────────────────────

def _stamp(sec):
    """`meetings._TS_RE` 가 읽는 시각 줄. 한 시간을 넘으면 `1:02:03`."""
    return f"{sec // 3600}:{sec % 3600 // 60:02d}:{sec % 60:02d}" if sec >= 3600 else meetings._fmt_ts(sec)


def shift_raw(texts, offsets):
    """원문들을 잇고 시각 줄을 그 녹음의 자리만큼 민다. 경계 글은 넣지 않는다(시각 줄 다음 글은 모두 말로 읽힌다). 시각 줄이 없는 글은
    시작 줄을 하나 넣어 앞 글의 마지막 말에 붙지 않게 한다. 어느 글에도 시각 줄이 없으면 그냥 잇는다."""
    split = [t.splitlines() for t in texts]
    if all(meetings._ts_secs(line.strip()) is None for lines in split for line in lines):
        return "\n".join(t.rstrip("\n") + "\n" for t in texts)
    out = []
    for i, (lines, offset) in enumerate(zip(split, offsets)):
        times = [meetings._ts_secs(line.strip()) for line in lines]
        first = next((k for k, line in enumerate(lines) if line.strip()), None)
        if first is None:
            continue
        if all(t is None for t in times) or (i and times[first] is None):
            out.append(_stamp(offset))
        out += [line if t is None else _stamp(offset + t) for line, t in zip(lines, times)]
    return "\n".join(out) + "\n"


# ── 차례 ──────────────────────────────────────────────────────────────────

def _gather(mids):
    """고른 회의록 → `(대상, {합친 mid: 기록}, [나뉜 mid])`. 합친 회의록에 든 것은 그 합친 회의록으로 바꿔 세고, 합친 회의록은
    나뉜 것으로 편다."""
    if any(meetings.load_meta(m) is None for m in mids):
        raise Refused(404, "없는 회의록이다")
    up = _up()
    targets = list(dict.fromkeys(up.get(m, m) for m in mids))
    joined, parts = {}, []
    for target in targets:
        rec = _strict(target)
        if rec is not None and not rec["undone"]:
            joined[target] = rec
            parts += [p["mid"] for p in rec["parts"]]
        else:
            parts.append(target)
    return targets, joined, list(dict.fromkeys(parts))


def _base(joined):
    """더할 때 남는 합친 회의록 — 녹음이 앞선 것."""
    return min(joined, key=lambda m: (min(p["at"] for p in joined[m]["parts"]), m))


def _written(joined):
    return {p["mid"]: p["length"] for rec in joined.values() for p in rec["parts"]}


def _keep_order(rows, kept):
    """사람이 바꿔 둔 차례(`kept`)는 두고, 새것은 저보다 늦게 시작한 첫 녹음 앞에 넣는다. 차례가 녹음한 차례였으면 그대로 녹음한 차례다."""
    by = {r["mid"]: r for r in rows}
    seq = [by[m] for m in kept]
    for row in rows:
        if row["mid"] not in kept:
            seq.insert(next((i for i, r in enumerate(seq) if r["at"] > row["at"]), len(seq)), row)
    return seq


def _lay(parts, joined, order, measured=()):
    """나뉜 것들을 차례대로 세우고 자리를 매긴다. 이미 합친 녹음의 길이는 적어 둔 값을 쓴다 — 소리가 지워진 뒤에 다시 재면 자리가
    움직여 화자 구간과 고른 할 일의 시각이 어긋난다."""
    lengths = {**dict(measured), **_written(joined)}
    rows = []
    for mid in parts:
        meta = meetings.load_meta(mid)
        if meta is None:
            raise Refused(404, "나뉜 회의록 하나가 없다")
        at, known = start_of(mid, meta)
        rows.append({"mid": mid, "no": meta.get("no"), "title": meta.get("title") or "", "file": meta.get("orig_name") or "",
                     "at": int(at), "known": known, "length": lengths[mid] if mid in lengths else length_of(mid, meta)})
    place = {m: i for i, m in enumerate(order or ())}
    rows.sort(key=lambda r: (place.get(r["mid"], len(place)), r["at"], r["mid"]))
    if joined and not order:
        rows = _keep_order(rows, [p["mid"] for p in joined[_base(joined)]["parts"]])
    offset, prev = 0, None
    for row in rows:
        gap = None                 # 시작을 모르거나 앞의 길이를 모르면 사이를 모른다. 음수는 겹친 것이다
        if prev and prev["known"] and row["known"] and prev["length"]:
            gap = row["at"] - prev["at"] - prev["length"]
        row.update(offset=offset, gap=gap, far=gap is not None and gap > FAR_S)
        offset += row["length"]
        prev = row
    return rows


def plan(mids, order=None):
    """합치면 어떻게 서는가 — `order`(나뉜 mid 의 차례)가 없으면 녹음한 차례다. 막는 까닭은 `make` 가 잰다."""
    _targets, joined, parts = _gather(mids)
    return _lay(parts, joined, order)


# ── 바꾸기 ────────────────────────────────────────────────────────────────

def _write(path, text):
    with open(path + ".tmp", "w", encoding="utf-8") as f:
        f.write(text)
    os.replace(path + ".tmp", path)
    joinfile.forget()


def _write_record(folder, rec):
    _write(os.path.join(folder, joinfile.NAME), json.dumps(rec, ensure_ascii=False, indent=1))


def _drop_sound(mid):
    """이은 소리를 버린다. 회의록 폴더와 캐시가 한 뿌리에 있을 때만이다 — 폴더만 돌린 사본 콘솔의 `CACHE_DIR` 은 운영의 것이다."""
    if os.path.dirname(os.path.abspath(meetings.MEETINGS_DIR)) != os.path.dirname(os.path.abspath(CACHE_DIR)):
        return
    with contextlib.suppress(FileNotFoundError):
        os.remove(os.path.join(CACHE_DIR, f"{mid}.wav"))


def _sweep():
    with contextlib.suppress(FileNotFoundError):
        for name in os.listdir(meetings.MEETINGS_DIR):
            if name.startswith(TMP_PREFIX) and os.path.isdir(_folder(name)):      # 같은 머리의 파일(따로 둔 짝)은 남긴다
                shutil.rmtree(_folder(name), ignore_errors=True)


def _no_reply(mids):
    import reply                        # reply 가 meetings 와 picks 를 싣는다
    if any(reply.running(m) for m in mids):
        raise Refused(409, "회신 초안을 쓰는 중이다 — 끝난 뒤에 한다", soon=True)


def _fit_photos(mid=""):
    """찍은 사진을 다시 맞춰 본다(이슈 #20792). 잠금 밖, 정리를 띄우기 앞이다 — 정리가 사진의 글을 읽는다. 던지지 않는다."""
    import photofit                     # photofit 이 이 모듈을 싣는다(순환)
    photofit.arrived(mid)


def _launch(mid):
    try:
        meetings.launch(mid)
    except Exception:                   # 글은 이미 섰다 — 상세의 재정리로 되살린다
        traceback.print_exc()


# ── 고른 할 일 옮기기 ───────────────────────────────────────────────────────

def _layout(parts):
    return {p["mid"]: [p["offset"], p["length"]] for p in parts}


def _moves(old, new):
    """`picks.reshift` 의 자리 옮김 — `old`·`new` 는 `_layout` 의 값이다."""
    return [(off, off + length, new[m][0] - off) for m, (off, length) in old.items() if m in new]


def _laid(mid, rec, conn):
    """합친 회의록의 `picks.json` 시각이 선 자리. 옛 이슈를 먼저 기록으로 옮긴다(`handle_rerun` 과 같다). `laid` 가 `join.json` 과
    다르면 지난번에 옮기다 끊긴 것이라 기록이 이미 새 자리에 있다 — 옛 글의 시각으로 다시 맞추지 않는다."""
    want = _layout(rec["parts"])
    if picks.load(mid).get("laid", want) == want:
        picks.freeze(mid, conn)
    return picks.load(mid).get("laid", want)


def _restore_picks(base, rec, now):
    """지난 더하기가 끊겼는데 이번에는 다른 것을 더하면, 빠진 녹음의 고른 것이 남지 않게 그 앞의 기록으로 되돌린다. 그 사이에 사람이
    고른 것과 쓴 초안은 얹는다(`picks.regain`) — 안 그러면 같은 할 일이 이슈가 또 된다. 같은 것을 다시 누른 것이면 옮겨 둔 기록이
    맞으므로 둔다.

    되돌린 기록을 돌려주고(되돌릴 것이 없으면 `None`) 파일은 건드리지 않는다 — 쓰는 것은 `_add` 다. 뒤에서 거절돼도 정리본과 벌이
    그대로라 다시 누르면 된다."""
    present = picks.load(base)
    laid = present.get("laid")
    confirmed = _layout(rec["parts"])
    if laid in (None, confirmed, now) or not os.path.isfile(os.path.join(_folder(base), PICKS_BACKUP)):
        return None
    gone = set(laid) - set(confirmed)
    others = [m for m, r in joinfile.records(meetings.MEETINGS_DIR)[0].items()
              if m != base and gone & {p["mid"] for p in r["parts"]}]
    record = picks.load(base, PICKS_BACKUP)
    picks.regain(record, present, laid, confirmed, [picks.load(m) for m in [*gone, *others]])
    return {**record, "laid": confirmed}


def _carry(rows, base, joined):
    """고른 할 일과 회신 초안을 새 자리의 기록으로 → `(picks.json 의 값 | None, {새 파일 이름: 베낄 파일}, 벌로 뜰 글 | None)`. 더할
    때는 남는 합친 회의록(`base`)의 기록을 밀고 새것만 붙인다 — 든 녹음의 기록을 다시 읽으면 합친 뒤에 바꾼 고름이 옛 값으로
    돌아간다. 함께 더하는 합친 회의록은 그 기록 한 벌을 옮긴다. 더할 때는 고른 것이 없어도 기록에 자리(`laid`)를 적고 벌을 뜬다 —
    안 그러면 끊긴 뒤에 고른 것이 어느 자리의 것인지 몰라 한 번 더 민다."""
    now = _layout(rows)
    with contextlib.closing(tracker.connect()) as conn:
        old, onto, before = {}, None, None
        if base:
            confirmed = _layout(joined[base]["parts"])
            onto = _restore_picks(base, joined[base], now)
            # 되돌린 기록은 확정된 자리의 것이고 벌을 뜨기 전에 `freeze` 를 거쳤다
            old = confirmed if onto else _laid(base, joined[base], conn)
        others = {m: rec for m, rec in joined.items() if m != base}
        inside = {p["mid"] for rec in others.values() for p in rec["parts"]}
        fresh = [r for r in rows if r["mid"] not in old and r["mid"] not in inside]
        for row in fresh:
            picks.freeze(row["mid"], conn)
        placed = []             # 시각을 비워 뒀다가 다시 놓은 `(녹음, 줄)` — 녹음에 남은 그 옛 줄은 붙이지 않는다
        if base:
            onto = onto or picks.load(base)
            if onto.get("laid", confirmed) == confirmed:    # 확정된 자리의 기록이다(한 번 끊긴 뒤의 것은 뜨지 않는다)
                before = json.dumps({**onto, "laid": confirmed}, ensure_ascii=False, indent=1)
            picks.reshift(onto, _moves(old, now))
            for r in onto["picks"]:
                part, sec, solo = r.get("of") or ("", 0, False)
                if part in now:     # 그사이 글이 같은 남의 항목에 붙어 시각이 섰어도 제 자리에 놓는다
                    r.update(src=now[part][0] + sec, solo=solo)
                    del r["of"]
                    placed.append((part, r))
        got, files = picks.gathered([(r["mid"], r["offset"]) for r in fresh], onto, placed)
        for other, rec in others.items():
            if not all(p["mid"] in old for p in rec["parts"]):
                picks.pour(got, files, other, _moves(_laid(other, rec, conn), now))
    if base:
        got["laid"] = now           # 확정(`join.json`) 앞에서 끊겨도 두 번 밀지 않는다
    elif not (got["picks"] or got["replies"]):
        return None, {}, None
    return got, files, before


def _put_picks(folder, carried):
    record, files = carried
    for name, src in files.items():
        shutil.copyfile(src, os.path.join(folder, name))
    if record:
        _write(os.path.join(folder, "picks.json"), json.dumps(record, ensure_ascii=False, indent=1))


def _create(rows, parts, text, carried, hold=False):
    metas = [meetings.load_meta(r["mid"]) for r in rows]
    record = {"v": 1, "at": int(time.time()), "undone": False, "into": "", "parts": parts}
    def fill(folder):
        _put_picks(folder, carried[:2])
        _write_record(folder, record)

    return meetings.create_meeting(
        text, _title(metas), SOURCE, extra={"source_key": "", **({"wait": True} if hold else {})}, base=rows[0]["mid"][:15], created=metas[0].get("created") or "",
        fill=fill)


def _add(base, others, parts, text, carried, hold=False):
    """합친 회의록에 더한다 — id 와 번호, 걸린 링크는 그대로다. 같이 고른 다른 합친 회의록(`others`)은 지우지 않고 `into` 만 적는다.

    확정은 `join.json` 이다 — 그 앞에서 끊기면(디스크가 찼다, 콘솔이 죽었다) 같은 것을 다시 눌러 처음부터 한다. 그동안의 「처리중」은
    도는 세션이 없으므로 `joining` 표시로 갈라 둔다. 안 그러면 「정리하는 중」으로 읽혀 다시 누르기가 막힌다. 표시의 값은 쓰려던
    녹음들이다 — `join.json` 의 것과 같으면 확정까지 쓰고 끊긴 것이다."""
    _drop_sound(base)
    meta = meetings.load_meta(base)
    meta.update(status="처리중", joining=[p["mid"] for p in parts])
    meta.pop("run", None)               # `handle_rerun` 과 같다 — 앞 세션의 이름이 남으면 「죽었다」로 읽힌다
    meta.pop("reviewed", None)
    meta.pop("wait", None)
    if hold:
        meta["wait"] = True
    meetings._write_meta(base, meta)
    # 옛 시각이 든 정리본이 남으면 고르기와 재정리가 옮긴 시각을 옛 값으로 되돌린다 — 고른 기록을 쓰기 앞에 비켜 둔다
    with contextlib.suppress(FileNotFoundError):
        os.replace(os.path.join(_folder(base), "notes.md"), os.path.join(_folder(base), NOTES_ASIDE))
    _write(os.path.join(_folder(base), "raw.txt"), text)
    record, files, before = carried
    if before:
        _write(os.path.join(_folder(base), PICKS_BACKUP), before)
    _put_picks(_folder(base), (record, files))
    _write_record(_folder(base), {**_need(base), "at": int(time.time()), "parts": parts})
    with contextlib.suppress(FileNotFoundError):
        os.remove(os.path.join(_folder(base), PICKS_BACKUP))
    for other in others:
        _write_record(_folder(other), {**_need(other), "into": base})
        _drop_sound(other)
    meta.pop("joining")
    meetings._write_meta(base, meta)


def _keep_customer(mid):
    """나뉜 회의록에서 사람이 고친 고객 연결(「이 고객 회의 아님」, 손으로 이은 고객)을 합친 회의록이 잇는다 — 안 그러면 제목이 다시 정해 뺀
    고객에게 돌아간다. 못 적어도 합치기는 됐다. 그때는 다음에 더하거나 다시 합칠 때 적힌다."""
    try:
        inner = {p["mid"]: m for m, r in joinfile.records(meetings.MEETINGS_DIR)[0].items() if r["into"] == mid and not r["undone"]
                 for p in r["parts"]}
        with contextlib.closing(tracker.connect()) as conn:
            customer.inherit(conn, "meeting", mid, [(inner.get(p["mid"], ""), p["mid"]) for p in _need(mid)["parts"]])
    except (Refused, sqlite3.Error, OSError) as e:
        print(f"[join] 고객 연결을 잇지 못했다: {e}", file=sys.stderr)


@contextlib.contextmanager
def _holding(mids):
    """고른 기록의 잠금을 모두 쥔다 — 확인과 쓰기 사이에 회신 초안이 시작하지 못한다. 차례는 늘 `.join.lock` 다음이 이것이다."""
    with contextlib.ExitStack() as held:
        for one in dict.fromkeys(mids):
            held.enter_context(picks.locked(one))
        yield


def _measure(mids):
    """`(나뉜 것들, {mid: 길이})` — 소리를 재는 일(`ffprobe`)은 잠금 밖에서 한다. 멎은 하나가 모든 회의록의 지우기를 세우지 않게다."""
    _targets, joined, parts = _gather(mids)
    written = _written(joined)
    some = parts if len(parts) <= MAX_PARTS else ()
    return set(parts), {m: length_of(m, meetings.load_meta(m)) for m in some if m not in written}


def make(mids, order=None, launch=True):
    """합치거나, 합친 회의록이 섞였으면 거기 더하고, 합친 mid 를 준다. 이미 합친 것을 다시 누르면 그 mid 다."""
    if len(set(mids)) < 2:
        raise Refused(409, "둘부터 합칠 수 있다")
    before, measured = _measure(mids)
    with locked():
        _no_waiting(mids)
        mid, tidy = _make(mids, order, before, measured)
        tidy = launch and tidy and _claim(mid)          # 발사를 잃은 빚은 여기서 내 몫이라 적는다 — 겹친 5분 일(`pay`)이 또 띄우지 않는다
    _fit_photos(mid)
    if tidy:
        _launch(mid)
    return mid


def _undone_same(parts, joined):
    """고른 녹음이 되돌린 합친 회의록의 것과 꼭 같으면 그 mid, 아니면 `""` — 새로 만들면 거기서 만든 이슈가 떨어져 나간다. 같이
    잡힌 산 합친 회의록은 되돌리며 돌려놓은 것(`took`)이어야 한다."""
    found = [(rec["at"], mid) for mid, rec in joinfile.records(meetings.MEETINGS_DIR)[0].items()
             if rec["undone"] and {p["mid"] for p in rec["parts"]} == set(parts) and set(joined) <= set(rec.get("took") or [])]
    return max(found)[1] if found else ""


def _busy(mid):
    """정리 세션이 도는 중인가. 합치다 끊긴 표시(`joining`)가 있으면 도는 세션이 없다."""
    import recdoor                      # recdoor 가 meetings 를 싣는다
    meta = meetings.load_meta(mid)
    return not meta.get("joining") and recdoor._working(meetings, mid, meta)


def _no_waiting(mids):
    """하나로 받기로 한 녹음을 기다리는 회의록은 여기서 합치지 않는다 — 다 오면 `settle` 이 합친다. 그 길은 `_make` 를 바로 부른다."""
    held = {r["doc"] for r in apprec.all_recs() if apprec.open_group(r)}
    for m in dict.fromkeys([*mids, *_gather(mids)[2]]) if held else ():
        if f"meetings/{m}" in held:
            title = (meetings.load_meta(m) or {}).get("title") or "회의록"
            raise Refused(409, f"「{title}」{repo_state.josa(title, '은', '는')[len(title):].strip()} 하나로 받기로 한 녹음을 기다린다. 다 되면 저절로 합쳐진다", soon=True)


def _make(mids, order, before, measured, hold=False):
    """`make` 의 잠금 안 — `(합친 mid, 정리를 띄울까)`. `hold` 면 합친 회의록에 정리를 띄울 빚(`wait`)을 함께 적는다 — 합친 뒤에
    끊겨도 `settle` 이 다시 와서 한 번만 띄운다."""
    _sweep()
    targets, joined, parts = _gather(mids)
    if len(targets) == 1 and targets[0] in joined:
        mid = targets[0]
        meta = meetings.load_meta(mid)
        if meta.get("joining") != [p["mid"] for p in joined[mid]["parts"]]:
            return mid, False           # 확정 앞에서 끊긴 것은 같은 것을 다시 눌러 처음부터 한다
        inside = {p["mid"] for p in joined[mid]["parts"]}
        for other, rec in joinfile.records(meetings.MEETINGS_DIR)[0].items():   # 함께 든 합친 회의록의 `into` 를 쓰다 끊겼을 수 있다
            if other != mid and not rec["undone"] and not rec["into"] and {p["mid"] for p in rec["parts"]} <= inside:
                _write_record(_folder(other), {**rec, "into": mid})
                _drop_sound(other)
        meta.pop("joining")             # 확정(`join.json`)까지 쓰고 끊겼다 — 마저 쓰고 정리를 띄운다
        meetings._write_meta(mid, meta)
        _keep_customer(mid)
        return mid, True
    if any((_strict(t) or {}).get("undone") for t in targets):
        raise Refused(409, "합치기를 되돌린 회의록이다 — 나뉜 회의록을 골라 합친다")
    if len(parts) < 2:
        raise Refused(409, "둘부터 합칠 수 있다")
    if len(parts) > MAX_PARTS:
        raise Refused(409, f"녹음이 {len(parts)}개다. {MAX_PARTS}개까지 합친다")
    if set(parts) != before:
        raise Refused(409, "그 사이 회의록이 바뀌었다 — 다시 누른다", soon=True)
    texts = {m: meetings.read_text(m, "raw.txt") or "" for m in parts}
    if not all(t.strip() for t in texts.values()):
        raise Refused(409, "원문이 없는 회의록은 합칠 수 없다")
    back = _undone_same(parts, joined)
    if back:
        rec = _need(back)
        moved = bool(order) and ([r["mid"] for r in _lay(parts, {back: rec}, order, measured)]
                                 != [p["mid"] for p in rec["parts"]])
        if moved and _busy(back):
            raise Refused(409, "합친 회의록을 정리하는 중이다 — 끝난 뒤에 합친다", soon=True)
        redo(back)
        if not moved:
            return back, _never_tidied(back)
        joined = {back: _need(back)}    # 차례를 바꿨다 — 더하기의 길로 글을 다시 잇는다
    with _holding([*parts, *joined]):
        if any(_busy(m) for m in joined):
            raise Refused(409, "합친 회의록을 정리하는 중이다 — 끝난 뒤에 합친다", soon=True)     # 도는 세션이 옛 글의 요약을 덮어쓴다
        _no_reply([*parts, *joined])
        rows = _lay(parts, joined, order, measured)
        total = sum(r["length"] for r in rows)
        if total > MAX_SECS:
            raise Refused(409, f"이으면 {total // 3600}시간 {total % 3600 // 60}분이다. {MAX_SECS // 3600}시간까지 합친다")
        text = shift_raw([texts[r["mid"]] for r in rows], [r["offset"] for r in rows])
        written = [{k: r[k] for k in ("mid", "at", "offset", "length")} for r in rows]
        base = _base(joined) if joined else ""
        try:
            carried = _carry(rows, base, joined)
        except picks.Broken:
            raise Refused(409, "고른 할 일의 기록(picks.json)을 읽지 못해 합치지 않았다") from None
        except (sqlite3.Error, OSError) as e:
            raise Refused(503, f"고른 할 일을 옮기지 못해 합치지 않았다: {e}", soon=True) from None
        if base:
            mid = base
            _add(mid, [m for m in joined if m != mid], written, text, carried, hold)
        else:
            mid = _create(rows, written, text, carried, hold)
    _keep_customer(mid)
    return mid, True


def _never_tidied(mid):
    """정리된 적이 없고 지금 도는 정리 세션도 없는가 — 「하나로 받기」로 온 회의록은 그대로 두면 「정리 중」에 멈춘다."""
    meta = meetings.load_meta(mid)
    if meta is None or meetings.read_text(mid, "notes.md") is not None:
        return False
    run = meta.get("run")
    if isinstance(run, dict) and run.get("label"):
        return meetings.run_failed(meta, meetings._live_run_labels())
    return True


def undo(mid):
    """합치기를 되돌린다 — 나뉜 회의록이 목록에 돌아오고 합친 것은 숨는다(주소는 계속 열린다). 여기 들어온 다른 합친 회의록은
    `into` 를 지워 돌려놓고, 다시 합칠 때 되찾게 `took` 에 적는다. 되돌린 사람은 방금 아니라고 말했으니 그 녹음들을 다시 권하지 않는다."""
    with locked():
        rec = _need(mid)
        if rec["undone"]:
            return
        if parent(mid):
            raise Refused(409, "다른 합친 회의록에 들어 있다 — 거기서 되돌린다")
        recs = joinfile.records(meetings.MEETINGS_DIR)[0]
        took = [m for m, r in recs.items() if r["into"] == mid and not r["undone"]]
        with _holding([mid, *took]):
            _no_reply([mid, *took])          # 쓰던 초안이 갈 곳이 없어지지 않게
            _write_record(_folder(mid), {**rec, "undone": True, "undone_at": int(time.time()), "took": took})
            for other in took:
                _write_record(_folder(other), {**recs[other], "into": ""})
        _drop_sound(mid)
        keep_apart([_key(p["at"]) for p in rec["parts"]])
        behind = {p["mid"] for m in took for p in recs[m]["parts"]}
        back = [p["mid"] for p in rec["parts"] if p["mid"] not in behind] + took
        waiting = [m for m in back if not parent(m) and _never_tidied(m) and _claim(m)]
    for one in waiting:
        _launch(one)


def _bring_back(mid, rec, took):
    """되돌려 둔 동안 나뉜 회의록(과 돌려놓았던 합친 회의록)에서 고른 것을 다시 합치기 앞에 가져온다."""
    now = _layout(rec["parts"])
    inside = {p["mid"] for r in took.values() for p in r["parts"]}
    since = rec.get("undone_at") or 0
    with contextlib.closing(tracker.connect()) as conn:
        _laid(mid, rec, conn)
        record, files = picks.load(mid), {}
        before = json.dumps(record, sort_keys=True)
        for part in (m for m in now if m not in inside):
            picks.freeze(part, conn)
            picks.pour_new(record, files, part, [(0, sys.maxsize, now[part][0])], since, conn)
        for other, held in took.items():
            picks.pour_new(record, files, other, _moves(_laid(other, held, conn), now), since, conn)
    if json.dumps(record, sort_keys=True) != before:
        _put_picks(_folder(mid), ({**record, "laid": now}, files))


def _voices(rec, recs, took):
    """`(회의록, 화자 묶음, 이 회의록의 자리로 옮긴 말한 구간)` 들 — 나뉜 회의록의 것 다음에 `took`(과 그 안에 든 합친 회의록)에서
    처음 단 것이다. 거기서 이어받은 묶음(`from`)은 나뉜 것이 이미 답한다."""
    def ok(mid):
        sp = meetings.load_speakers(mid)
        return sp.get("clusters") or [] if isinstance(sp, dict) and sp.get("status") == "ok" else []

    for part in rec["parts"]:
        for c in ok(part["mid"]):
            yield part["mid"], c, [[s + part["offset"], e + part["offset"]] for s, e in c.get("turns") or []]
    up = joinfile.parents(recs)
    for other in [*took, *(m for m in recs if up.get(m) in took)]:
        for c in ok(other):
            if not c.get("from"):
                yield other, c, joinfile.moved(c.get("turns") or [], recs[other]["parts"], rec["parts"])


def _follow_names(mid, rec, recs, took):
    """되돌려 둔 동안 나뉜 회의록에서 고친 화자 이름을 합친 회의록에 데려온다(설계 4.4). 소리가 없으면 다시 정리해도 옛 결과를 두어
    (`identify.run`) 여기 말고는 고쳐질 때가 없다. 누구의 목소리인지는 `inherit_names` 처럼 말한 시간의 절반 이상이 겹치는 것으로
    본다 — 다시 식별해 번호가 바뀌었어도 맞는다.

    한 화자에 다른 이름이 둘이면 길게 말한 쪽이다. 이어받은 이름을 주인이 다 떼었으면 익명이 된다. 주인을 못 찾으면 옛 이름을 둔다.
    이 회의록이 처음 단 이름은 바꾸지 않는다. 다만 나뉜 데서도 같은 이름을 달았으면 갤러리의 몫이 둘이라 여기 것을 빼고 그쪽을 가리킨다."""
    sp = meetings.load_speakers(mid)
    order = [p["mid"] for p in rec["parts"]]
    if not isinstance(sp, dict) or sp.get("status") != "ok" or order[:len(sp.get("parts") or order)] != (sp.get("parts") or order):
        return                          # 사이에 더하고 아직 다시 식별하지 않았으면 구간이 옛 자리다 — 식별할 때 이어받는다
    before = json.dumps(sp, sort_keys=True)
    targets = [c for c in sp.get("clusters") or [] if not c.get("suspect_merge")]
    heard = [[] for _t in targets]      # 화자마다 [(겹친 초, 회의록, 묶음)]
    for source, c, turns in _voices(rec, recs, took):
        talk = sum(e - s for s, e in turns)
        over = [joinfile.overlap(turns, t.get("turns") or []) for t in targets]
        linked = [i for i, t in enumerate(targets) if [source, c.get("cid")] in (t.get("from") or [])
                  and (over[i] >= talk / 2 or not t.get("turns"))]       # 구간이 없으면 번호를 믿는다
        near = [i for i in sorted(range(len(targets)), key=lambda i: -over[i]) if talk and over[i] >= talk / 2]
        for at in (linked or near)[:1]:
            heard[at].append((over[at], source, c))
    twice = []
    for t, voices in zip(targets, heard):
        said = {}                       # {이름: [겹친 초, [[회의록, 번호]]]}
        for sec, source, c in voices:
            if c.get("name") and c.get("registered"):
                row = said.setdefault(c["name"], [0, []])
                row[0] += sec
                row[1].append([source, c["cid"]])
        if t.get("registered"):
            name = t.get("name")
            if name not in said:
                continue
            twice.append((name, t.get("gallery_emb") or t["emb"]))
            t["registered"] = False
            t.pop("gallery_emb", None)
        elif said:
            name = max(said, key=lambda n: said[n][0])
        elif t.get("from") and {m for m, _cid in t["from"]} <= {source for _sec, source, _c in voices}:
            name = max(voices, key=lambda v: v[0])[2].get("name") or None       # 떼고 다시 정리해 저절로 맞은 이름일 수 있다
        else:
            continue
        t.pop("from", None)
        if name in said:
            t["from"] = said[name][1]
        if name != (t.get("name") or None):
            meetings._show_name(sp, t, name)
        if name:
            meetings._drop_cluster_clips(mid, t)
    if json.dumps(sp, sort_keys=True) != before:
        meetings._write_speakers_file(mid, sp)
    for name, emb in twice:             # 적은 뒤에 뺀다 — 사이에 끊겨도 같은 몫을 두 번 빼지는 않는다
        meetings._gallery_remove(name, emb)


def taken_back(mid, rec, recs):
    """되돌릴 때 돌려놓은 합친 회의록 가운데 다시 합치면 도로 들어올 것. 그사이 녹음을 더한 것은 아니다."""
    mine = {p["mid"] for p in rec["parts"]}
    return [m for m in rec.get("took") or []
            if m in recs and not recs[m]["undone"] and recs[m]["into"] in ("", mid)       # 되돌리다 끊긴 것은 아직 `mid` 다
            and {p["mid"] for p in recs[m]["parts"]} <= mine]


def redo(mid):
    """되돌린 합치기를 다시 한다. 나뉜 회의록이 지워졌거나 그사이 다른 합친 회의록에 들어갔으면 거절한다."""
    with locked():
        rec = _need(mid)
        if not rec["undone"]:
            return
        recs = joinfile.records(meetings.MEETINGS_DIR)[0]
        up = joinfile.parents(recs)
        mine = [p["mid"] for p in rec["parts"]]
        took = taken_back(mid, rec, recs)
        if any(meetings.load_meta(p) is None or up.get(p, p) not in (p, *took) for p in mine):
            raise Refused(409, "나뉜 회의록이 지워졌거나 다른 합친 회의록에 들어갔다")
        with _holding([*mine, mid, *took]):
            _no_reply([*mine, mid, *took])
            try:
                _bring_back(mid, rec, {m: recs[m] for m in took})
            except picks.Broken:
                raise Refused(409, "고른 할 일의 기록(picks.json)을 읽지 못해 다시 합치지 않았다") from None
            except (sqlite3.Error, OSError) as e:
                raise Refused(503, f"고른 할 일을 옮기지 못해 다시 합치지 않았다: {e}") from None
            try:
                _follow_names(mid, rec, recs, took)
            except Exception:  # noqa: BLE001 — 이름을 못 데려와도 다시 합치기는 한다. 옛 이름이 남는다
                traceback.print_exc()
            for other in took:
                _write_record(_folder(other), {**recs[other], "into": mid})
                _drop_sound(other)
            done = {**rec, "undone": False, "at": int(time.time())}
            done.pop("took", None)
            done.pop("undone_at", None)
            _write_record(_folder(mid), done)
            _drop_sound(mid)
        keep_apart([_key(p["at"]) for p in rec["parts"]], off=True)
        _keep_customer(mid)


def remove(mid):
    """합친 회의록을 지운다. 나뉜 것과 여기 들어온 합친 것도 함께 지운다. 되돌린 것은 저만 지운다. 나뉜 것부터 지우고 합친 것이
    마지막이다 — 도중에 죽어도 다시 누를 수 있다."""
    with locked():
        rec = _need(mid)
        up = _up()
        if mid in up:
            raise Refused(409, "다른 합친 회의록에 들어 있다 — 거기서 되돌린 뒤 지운다")
        doomed = [mid]
        if not rec["undone"]:
            parts = [p["mid"] for p in rec["parts"]]
            doomed = [*parts, *(m for m, head in up.items() if head == mid and m not in parts), mid]
        with _holding(doomed):
            _no_reply(doomed)              # 폴더가 사라지면 세션이 글을 쓸 자리가 없다
            for one in doomed:
                if os.path.isdir(_folder(one)):
                    shutil.rmtree(_folder(one))
                _drop_sound(one)


# ── 이어진 녹음 알아보기 ────────────────────────────────────────────────────

GAP = defaults.Spec("meetings.join_gap", "meetings", "이어진 녹음 권하기",
                    "이름이 이어지는 녹음 사이가 이 시간 안이면 회의록 하나로 합칠지 권한다. 「권하지 않는다」면 목록, 회의록, 받은 녹음 "
                    "카드, 알림이 모두 쉬고 골라서 합치기는 그대로 된다.",
                    "select", (("10", "10분"), ("30", "30분"), ("60", "60분"), ("off", "권하지 않는다")), "30", None)
NOTIFY = defaults.Spec("meetings.join_notify", "meetings", "이어진 녹음 알림",
                       "이어진 녹음이 닿았는데 아직 글이 안 됐을 때 폰에 한 번 조용히 알린다.",
                       "bool", (), "1", lambda raw: raw == "1")
SETTINGS = (GAP, NOTIFY)
APART_NAME = ".join-no.json"               # 다시 권하지 않는 짝 — 회의록이 아니라 녹음 시각으로 적어 글이 되어도 남는다
_KEY_FORM = "%y%m%d_%H%M%S"
_lengths = {}                              # 회의록 폴더 → (글과 화자 파일의 서명, 길이)


def gap_s():
    """권하는 사이(초), 권하지 않으면 0. 설정을 못 읽으면 공장값이다."""
    try:
        with contextlib.closing(tracker.connect()) as conn:
            got = defaults.resolve_spec(conn, GAP).value
    except (sqlite3.Error, OSError):
        got = GAP.default
    return 0 if got == "off" else int(got) * 60


def _key(at):
    return time.strftime(_KEY_FORM, time.localtime(at))


def kept():
    """따로 두기로 한 짝들 — `{frozenset((열쇠, 열쇠))}`. 없거나 못 읽으면 비었다."""
    try:
        with open(os.path.join(meetings.MEETINGS_DIR, APART_NAME), encoding="utf-8") as f:
            pairs = json.load(f)["pairs"]
        return {frozenset(p) for p in pairs if len(p) == 2}
    except (OSError, ValueError, TypeError, KeyError):
        return set()


def keep_apart(keys, off=False):
    """이 녹음들을 서로 다시 권하지 않는다. `off` 면 다시 권한다. 이웃한 짝만 적으면 짧은 가운데 것을 건너뛰어 앞뒤가 다시 이어진다."""
    keys = sorted(set(keys))
    pairs = {frozenset((a, b)) for i, a in enumerate(keys) for b in keys[i + 1:]}
    with locked():
        old = kept()
        new = old - pairs if off else old | pairs
        if new != old:
            _write(os.path.join(meetings.MEETINGS_DIR, APART_NAME),
                   json.dumps({"v": 1, "pairs": sorted(sorted(p) for p in new)}, ensure_ascii=False))


def _read_length(mid, meta):
    """`length_of(probe=False)` 를 글이 바뀔 때만 다시 잰다 — 목록을 그릴 때마다 모든 원문을 읽지 않게다."""
    sig = []
    for name in ("raw.txt", "speakers.json"):
        try:
            st = os.stat(os.path.join(_folder(mid), name))
            sig.append((st.st_mtime_ns, st.st_size))
        except OSError:
            sig.append(None)
    hit = _lengths.get(_folder(mid))
    if hit is None or hit[0] != sig:
        hit = _lengths[_folder(mid)] = (sig, length_of(mid, meta, probe=False))
    return hit[1]


def _call_or_voice(meta):
    src = meta.get("src")
    return "call" if src == "call" or src != "voice" and meetings._kind(meta) == "통화" else "voice"


def _said_name(meta):
    """사람이 녹음에 붙인 이름 — 화면과 알림에 서고, 이어짐도 이것으로 견준다. 앱 녹음은 앱에서 적은 제목이다."""
    raw = (meta.get("title") if meta.get("source") in (apprec.DOC_SOURCE, SOURCE) else "") or meta.get("orig_name") or meta.get("title") or ""
    name = _unclocked(raw)
    return name.removeprefix("음성 ").strip() or raw


def _rec_meta(rec):
    """글이 안 된 녹음을 회의록 메타의 꼴로 — 글이 된 뒤에도 같은 열쇠와 이름이 나오게 같은 함수로 읽는다."""
    return {**apprec.doc_marks(rec), "source": apprec.DOC_SOURCE, "orig_name": rec["name"], "title": rec["title"]}


def _head(meta, at, length, keys, **more):
    return {"key": keys[0], "mid": "", "rid": "", "name": _said_name(meta), "kind": _call_or_voice(meta), "at": int(at), "length": length,
            "end": int(at) + length, "keys": keys, "gid": "", **more}


def heads(days=None):
    """회의록과 글이 안 된 녹음을 한 꼴로 — `{key, mid, rid, name, kind, at, length}`. 녹음 시각을 모르는 것은 이을 수 없어 뺀다. 소리는
    재지 않는다. `days` 면 올린 지 그만큼 안 된 것만 준다.

    더한 칸은 `end`(끝난 때), `keys`(든 녹음들의 열쇠), `gid`(안 끝난 묶음)다. 합친 회의록은 맨 앞 녹음의 시작과 맨 끝 녹음의 끝으로 서고,
    합쳐진 나뉜 것과 못 옮긴 녹음은 없다. `rid` 는 글이 된 앱 녹음에도 있다 — 그것으로 묶는다."""
    return joinfile.shared(("heads", meetings.MEETINGS_DIR, days), lambda: _heads(days))


def _heads(days):
    since = time.time() - days * 86400 if days else 0
    recs = [r for r in apprec.all_recs() if r["kind"] == "meeting"]
    made = {r["doc"]: r for r in recs if r["state"] == "done"}
    records = joinfile.records(meetings.MEETINGS_DIR)[0]
    up, out = joinfile.parents(records), []
    for m in meetings.list_meetings():
        mid, record = m["id"], records.get(m["id"])
        if mid in up or record and record["undone"]:
            continue
        parts = [p["mid"] for p in record["parts"]] if record else [mid]
        if since and max(_clock(p[:15], "%Y%m%d-%H%M%S") or 0 for p in parts) < since:
            continue
        at, known = start_of(mid, m)
        if not known:
            continue
        mine = [made[d] for d in (f"meetings/{p}" for p in parts) if d in made]
        more = {"mid": mid, "rid": mine[-1]["id"] if mine else "", "gid": next(filter(None, map(apprec.open_group, mine)), "")}
        if record:
            last = record["parts"][-1]
            out.append(_head(m, at, last["offset"] + last["length"], [_key(p["at"]) for p in record["parts"]], **more,
                             end=last["at"] + last["length"]))
        else:
            length = max(_read_length(mid, m), math.ceil(mine[-1].get("secs") or 0) if mine else 0)
            out.append(_head(m, at, length, [_key(at)], **more))
    for rec in recs:
        meta = _rec_meta(rec)
        at, known = start_of("", meta)
        if rec["state"] in ("receiving", "queued", "text") and known and rec["created"] >= since:
            out.append(_head(meta, at, math.ceil(rec.get("secs") or 0), [_key(at)], rid=rec["id"], gid=apprec.open_group(rec)))
    return out


def _alike(a, b):
    """이름의 뿌리가 같거나 한쪽이 다른 쪽의 앞머리인가. 두 글자 밑은 이름을 안 붙인 녹음과 같이 본다."""
    return min(len(a), len(b)) >= 2 and (a.startswith(b) or b.startswith(a))


def linked(rows, gap_s, no):
    """이어진 녹음의 묶음들(`heads` 의 줄, 녹음한 차례). 종류와 이름이 맞고, 앞이 끝나고 `gap_s` 초 안에 뒤가 시작한 것이다. 겹친 것과 길이를
    모르는 앞 녹음은 잇지 않는다. 사이에 다른 녹음이 끼어도 잇는다. `no` 는 따로 두기로 한 짝(`kept`)이다. 겹침과 따로 둔 짝은 바로 앞의
    것만이 아니라 그 줄의 모두와 견준다 — 짧은 앞 녹음을 건너뛰어 더 앞의 것에 붙으면 겹친 둘이 한 줄에 든다."""
    if not gap_s:
        return []
    rows = sorted(rows, key=lambda r: (r["at"], r["key"]))
    roots = [name_root(r["name"]) for r in rows]

    def gap(a, b):
        return b["at"] - a.get("end", a["at"] + a["length"])

    def follows(i, j):
        a, b = rows[i], rows[j]
        return 0 <= gap(a, b) <= gap_s and bool(a["length"]) and a["kind"] == b["kind"] and _alike(roots[i], roots[j])

    def fits(line, b):
        return all(gap(a, b) >= 0 and not any(frozenset((x, y)) in no for x in a.get("keys", [a["key"]]) for y in b.get("keys", [b["key"]]))
                   for a in line)

    lines, of = [], []
    for j, row in enumerate(rows):
        i = next((i for i in range(j - 1, -1, -1) if follows(i, j) and fits(of[i], row)), None)
        if i is None:
            of.append([])
            lines.append(of[j])
        else:
            of.append(of[i])
        of[j].append(row)
    return [line for line in lines if len(line) > 1]


def offers(days=None):
    """지금 권할 묶음들 — 설정과 따로 둔 짝을 본 `linked` 에서 이미 한 묶음으로 받기로 한 것을 뺀다. 끝난 묶음에서 빠진 녹음(글이 안 됐다)은
    회의록 머리가 묻는 것이라(`leftover`) 잇기 전에 뺀다 — 알림과 카드가 같은 것을 또 권하지 않고, 그것을 건너 먼 둘이 이어지지 않는다."""
    def make():
        gap = gap_s()
        if not gap:
            return []
        left = {r["id"] for r in apprec.all_recs() if r.get("joined") and r["state"] != "done"}
        rows = [r for r in heads(days) if r["mid"] or r["rid"] not in left]
        return [line for line in linked(rows, gap, kept())
                if not (line[0]["gid"] and all(r["gid"] == line[0]["gid"] for r in line))]
    return joinfile.shared(("offers", meetings.MEETINGS_DIR, days), make)


# ── 하나로 받기 ────────────────────────────────────────────────────────────

LAUNCH_LOST_S = 900        # 띄우러 간 지 이만큼 지나도 발사가 안 적혔으면 그 콘솔이 죽은 것으로 본다


def _owed(mid):
    """정리를 띄울 빚이 남았나 — 미뤄 둔 것이거나, 띄우러 갔다가 끊긴 것이다."""
    wait = (meetings.load_meta(mid) or {}).get("wait")
    return wait is True or type(wait) is int and time.time() - wait > LAUNCH_LOST_S


def launching(mid):
    """정리를 막 띄우러 간 회의록인가 — 발사가 아직 안 적혔다. 여기서 또 띄우면 세션이 둘 돈다."""
    return type((meetings.load_meta(mid) or {}).get("wait")) is int and not _owed(mid)


def _claim(mid):
    """이 회의록의 정리를 내가 띄우나. 잠금 안에서 부르고 발사는 잠금 밖에서 한다. 빚이 없는 회의록은 부른 쪽의 판단대로다."""
    meta = meetings.load_meta(mid)
    if meta is None:
        return False
    if "wait" in meta:
        if not _owed(mid):
            return False
        meta["wait"] = int(time.time())
        meetings._write_meta(mid, meta)
    return True


def _texts(recs):
    """이 녹음들이 된 회의록들. 글이 된 뒤 지운 것은 없는 것으로 친다."""
    mids = (r["doc"].partition("/")[2] for r in recs if r["state"] == "done" and r["doc"].startswith("meetings/"))
    return [m for m in dict.fromkeys(mids) if meetings.load_meta(m) is not None]


def _inside(mid):
    """이 회의록에 든 것들의 `doc` — 저와, 합친 회의록이면 나뉜 것."""
    rec = load(mid)
    return {f"meetings/{m}" for m in [mid, *(p["mid"] for p in rec["parts"] if not rec["undone"])]} if rec else {f"meetings/{mid}"}


def group_of(mid, recs=None):
    """이 회의록이 든 안 끝난 묶음 → `(열쇠, 녹음들)`, 없으면 `("", [])`. 먼저 회의록이 된 뒤에 묶은 것도 찾는다."""
    inside, recs = _inside(mid), apprec.all_recs() if recs is None else recs
    gid = next((apprec.open_group(r) for r in recs if r["doc"] in inside and apprec.open_group(r)), "")
    return gid, [r for r in recs if gid and r.get("join") == gid]


def waiting(mid):
    """정리를 미루고 나머지 녹음을 기다리는 회의록인가. 묶기 전에 이미 정리했거나 정리 중이던 것은 아니다."""
    return (meetings.load_meta(mid) or {}).get("wait") is True and bool(group_of(mid)[0])


def leftover(mid, recs=None):
    """끝난 묶음에서 이 회의록에 못 든 녹음 — `{rid, name, at, state, why, mid}`. `state` 는 못 옮긴 `failed`(까닭은 `why`), 늦게 글이 된
    `late`(그 회의록은 `mid`), 아직 글이 아닌 `wait` 이다. 지운 녹음, 다른 데 합쳐진 것, 따로 두기로 한 짝은 없다. 목록은 `recs` 를 한 번 읽어 나눠 쓴다."""
    recs = apprec.all_recs() if recs is None else recs
    inside = _inside(mid)
    gids = {r["join"] for r in recs if r.get("joined") and r["doc"] in inside}
    if not gids:
        return []

    def key(meta, of=""):
        return _key(start_of(of, meta)[0])

    no, up, out = kept(), _up(), []
    mine = [key(meetings.load_meta(m) or {}, m) for m in (d.partition("/")[2] for d in inside)]
    for r in recs:
        if not r.get("joined") or r["join"] not in gids or r["doc"] in inside:
            continue
        meta, late = _rec_meta(r), next(iter(_texts([r])), "")
        if r["state"] == "done" and (not late or late in up) or any(frozenset((key(meta), k)) in no for k in mine):
            continue
        out.append({"rid": r["id"], "name": _said_name(meta), "at": r["at"], "why": r["why"], "mid": late,
                    "state": {"failed": "failed", "done": "late"}.get(r["state"], "wait")})
    return sorted(out, key=lambda row: row["at"])


def receive(rids):
    """녹음들을 하나로 받기로 한다 → 묶음 열쇠. 이미 다 글이 됐으면 바로 합친다. `make` 가 묶음을 재고 쓰는 사이에 끼지 않게 같은 잠금 안에서 묶는다."""
    with locked():
        gid = apprec.group(rids)
    settle(gid)
    return gid


def release(gid):
    """하나로 받기를 무른다 — 나머지를 기다리던 회의록은 저마다 정리한다."""
    with locked():
        todo = [m for m in _texts(apprec.ungroup(gid)) if not parent(m) and _owed(m) and _claim(m)]
    if todo:
        _fit_photos()                   # 하나로 받기를 기다리던 사진이다
    for mid in todo:
        _launch(mid)


def settle(gid, force=False):
    """묶음이 끝났거나(모두 글이 됐거나 못 옮겼다) 여섯 시간 동안 나아간 것이 없으면 온 것을 합치고 정리를 한 번 띄운 뒤 그 mid 를 준다. 아직이면
    `""` 다. `force` 는 사람이 누른 「지금 있는 것만으로 정리」다.

    누가 몇 번을 불러도 된다. 이미 끝난 묶음이면 그 회의록을 주고, 끝내다 끊겨 못 띄운 정리만 마저 띄운다. 회신 초안처럼 기다리면 풀리는
    까닭으로 못 합치면 `force` 는 `Refused` 를 올리고 나머지는 다음 5분 일에 맡긴다. 그 밖의 거절(한도)이면 합치지 않고 저마다 정리한다."""
    got = None
    while got is None:
        recs = apprec.grouped(gid)
        mids, before, measured = _texts(recs), set(), None
        if len(mids) > 1 and _ripe(recs, force):
            measured = {}
            with contextlib.suppress(Refused):         # 안에서 같은 까닭으로 거절된다
                before, measured = _measure(mids)
        with locked():
            got = _settle(gid, force, mids, before, measured)
    mid, todo = got
    if mid:
        _fit_photos(mid)
    for one in todo:
        _launch(one)
    return mid


def _ripe(recs, force=False, now=None):
    """묶음을 끝낼 때인가. 글이 된 것이 하나도 없으면 아니다 — 못 옮긴 것을 다시 하면 그대로 하나가 된다."""
    left = [r for r in recs if apprec.open_group(r)]
    now = time.time() if now is None else now
    return bool(left and _texts(recs)) and (force or all(r["state"] in ("done", "failed") for r in left)
                                            or now >= apprec.waiting_until(left))


def _settle(gid, force, seen, before, measured):
    """`settle` 의 잠금 안 → `(mid, [정리를 띄울 mid])`. 재는 사이에 글이 더 왔거나 그제야 끝났으면 None 이고 처음부터 다시 한다."""
    recs = apprec.grouped(gid)
    mids = _texts(recs)
    if mids != seen:
        return None
    joined = tidy = None
    left = [r for r in recs if apprec.open_group(r)]
    if left:
        if not _ripe(recs, force):
            return "", []
        if len(mids) > 1:
            if measured is None:
                return None
            try:
                joined, tidy = _make(mids, None, before, measured, hold=True)
            except Refused as e:
                if e.soon and force:
                    raise
                if e.soon and time.time() < apprec.waiting_until(left):
                    return "", []           # 여섯 시간이 지나도 안 풀리면 아래처럼 따로 정리한다
                print(f"[join] 묶은 녹음을 합치지 않고 따로 정리한다: {e.why}", file=sys.stderr)
            except Exception:
                if force or time.time() < apprec.waiting_until(left):
                    raise                   # 다음 5분 일이 다시 한다
                traceback.print_exc()       # 여섯 시간이 지나도 이러면 정리라도 따로 한다
        apprec.close_group([r["id"] for r in recs])
    up = _up()
    tops = list(dict.fromkeys(up.get(m, m) for m in mids))
    todo = [m for m in tops if _owed(m) and _claim(m)]
    if tidy and joined not in todo and _claim(joined):
        todo.append(joined)
    return next(iter(tops), ""), todo


def _stray(mid, recs):
    """정리를 띄울 빚이 남았는데 그것을 갚을 묶음이 없는 회의록인가 — 묶음을 끝내거나 풀다가 콘솔이 죽었다. 합쳐진 나뉜 것은 `wait` 를 단
    채 숨으니 아니다. 글을 올리는 중인 녹음의 회의록도 아니다 — 회의록이 서고 `done` 이 적히기까지는 묶음에서 안 보이고, 그 요청이 정한다."""
    if not _owed(mid) or closed(mid) or group_of(mid, recs)[0]:
        return False
    busy = {apprec.inbox_name(r) for r in recs if r["state"] in ("queued", "text") or apprec.open_group(r)}
    return meetings.load_meta(mid).get("orig_name") not in busy


def owing():
    """`pay` 가 할 일이 있는 회의록들. 판정만 한다 — 묶음 열쇠가 이미 없는 것도 찾아야 해 녹음이 아니라 회의록에서 찾는다."""
    owed = [m["id"] for m in meetings.list_meetings() if _owed(m["id"])]
    recs = apprec.all_recs() if owed else []
    return [m for m in owed if _stray(m, recs)]


def pay(mid):
    """못 띄운 정리를 마저 띄운다. 누가 몇 번을 불러도 한 번이다."""
    with locked():
        mine = _stray(mid, apprec.all_recs()) and _claim(mid)
    if mine:
        _fit_photos(mid)
        _launch(mid)


def due(now):
    """`settle` 이 끝낼 묶음의 열쇠들 — 끝났거나 때가 지난 것. 판정만 한다. 끝냈는데 정리를 못 띄운 것은 `owing` 이 찾는다."""
    groups = {}
    for rec in apprec.all_recs():
        if rec.get("join"):
            groups.setdefault(rec["join"], []).append(rec)
    return [gid for gid, recs in groups.items() if _ripe(recs, now=now)]
