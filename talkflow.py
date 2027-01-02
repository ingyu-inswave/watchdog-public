"""이슈 대화 면(`/issues/<id>/talk`, 이슈 #2245)의 데이터 — 세션마다 한 가닥(실)과 회차·이음매 종류.

그리기는 하지 않는다. 읽기만 한다 — DB·기록·레지스트리에 아무것도 쓰지 않는다(흐름 조각 GET 이 부른다).
회차 번호는 정보 면 타임라인과 같은 수다(`tracker.sessions_for` 를 `created` 오름차순으로 센 1부터, 출처 무관)."""
import collections
import functools
import json
import os
import re
import threading
import time

import askcopy           # 팀원 이름(이슈 #20899)
import calllog           # 지난 통화의 오간 말(이슈 #20871)
import chain_state
import claude_run
import chatstt           # 음성 행의 소리가 있나(이슈 #20347)
import commits
import decisions
import plainchat       # 일반 대화의 첫 글(이슈 #20544)
import plainoutside    # 관제소 밖에서 연 대화의 표지(판 2)
import plaindiff       # 그 대화의 「바뀐 파일」 손잡이와 「코드를 고치기 시작했다」 줄
import said as said_mod     # 말풍선 아래의 「다르게 한 것」 줄(이슈 #20836) — `said` 는 여기서 턴 끝 값의 이름이다
import screensend
import secretary_ledger
import sessionchat
import sessionwake
import talkpair            # 내 글과 답의 이음(이슈 #20883)
import timeline
import tracker
import transcript

READ_CAP = 8 * 1024 * 1024          # 마지막 세션 밖의 실을 한 요청에 세션 하나당 읽는 상한(설계 6.4)
STEP = transcript.TAIL_BYTES        # 끝에서 거꾸로 넓히는 한 걸음(512KB)
BEFORE_MAX = 8                      # `before` 커서가 받는 세션 수

_FROM_RE = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}|s:[0-9a-f]{8}")
_BEFORE_RE = re.compile(r"([0-9a-f]{8}):([0-9]{1,12})")
_CACHE_MAX = 32
FIRST_KEY = "m:first"               # 일반 대화 첫 글 말풍선 열쇠(이슈 #20544)
DEC_MINE_KEY = "m:dec-{id}"         # 결정 카드에 쓴 내 글 말풍선 열쇠(이슈 #20260) — 주소 조각 `#m-dec-<id>` 와 짝
_CACHE_BYTES = 128 * 1024 * 1024    # 캐시에 든 읽기의 바이트 합 상한(푼 행은 파일 크기의 1.2~1.4배, #2245 검토 실측)
_cache = collections.OrderedDict()  # (path, full, start, since_ms, cap) → ((mtime_ns, size), (rows, cut), 읽은 바이트)
_cache_bytes = 0
_cache_lock = threading.Lock()


def only_here(conn, iid):
    """이 이슈에만 붙은 세션의 bg id 집합(설계 6.3). 저장하지 않는다 — 나중에 다른 이슈에 붙으면
    다음 그리기부터 그 세션은 대화 대신 한 줄(「세션 X 가 이 이슈에 커밋」)이 된다. 팀으로 올려 번호가 바뀐 것은 다른 이슈가 아니다 —
    옛 번호와 새 번호(`tracker.talk_ids`)를 하나로 센다."""
    same = set(tracker.talk_ids(conn, iid))
    rows = conn.execute(
        "SELECT bg_id, group_concat(DISTINCT issue_id) AS issues FROM issue_session"
        " WHERE bg_id IN (SELECT bg_id FROM issue_session WHERE issue_id=? AND bg_id<>'')"
        " GROUP BY bg_id", (int(iid),))
    return {r["bg_id"] for r in rows if {int(x) for x in str(r["issues"]).split(",")} <= same}


def _epoch_ms(at):
    """`tracker._now()` 꼴 지역 시각 글 → epoch 밀리초. 못 읽으면 0."""
    try:
        return int(time.mktime(time.strptime(str(at)[:19], "%Y-%m-%dT%H:%M:%S")) * 1000)
    except ValueError:
        return 0


def _seam(t, origin, lease, prev_n, n_of_bg, grace=False):
    """이음매 종류와 인계 출발 회차 → (seam, from_n). 차례대로 첫째가 이긴다(설계 6.3): 남과 나눈 세션 → 기록 없음
    → 인계 잠금 → origin. continue 로 뜬 새 세대는 origin 이 launch 라 잠금을 origin 보다 먼저 본다.
    `grace` — 갓 뜨거나(기록 파일은 세션이 뜨고 몇 초 뒤에 선다) 아직 도는 세션이다. 기록이 아직 없어도 보관 지났다고 하지 않는다."""
    if not t["only"]:
        return "shared", None
    if t["path"] is None and not grace:
        return "expired", None
    if lease is not None:
        return "handoff", n_of_bg.get(lease["old_bg"]) or prev_n
    if origin == "inherit":
        return "handoff", prev_n
    if origin in ("repair", "attach", "commit"):
        return origin, None
    return "launch", None


_PAST = set()          # 보관 기간이 지났다고 본 실 — 대화 화면이 0.2초마다 다시 물어, 회차 84개인 이슈에서 잡 파일을 읽는 데만 5ms 가 들었다


def _mark_past(conn, iid, ths):
    """기록 파일을 못 찾은 실에 `past`(기록의 보관 기간이 지났다)를 단다(이슈 #20914). 그 세션이 마지막으로 움직인 때 — 시작·이슈에 붙은 때, 보낸
    글이 바뀐 때, 잡 상태를 고친 때 가운데 가장 늦은 것 — 에서 보관 기간(`transcript.keep_days`)이 지났을 때만 참이다. 다른 PC 와 다른 구동기의
    세션은 그쪽의 기간을 모르니 늘 거짓이다. 어제 끝난 대화의 기록이 없는 것은 기간 탓이 아니다."""
    gone = [t for t in ths if t["path"] is None and not t["grace"]]
    if not gone or not (days := transcript.keep_days()):
        return
    cut, said = time.time() - days * 86400, None
    for t in gone:
        r = t["row"]
        if r.get("pc") or r.get("driver") or max(_at(r["created"]), _at(r.get("attached_at") or r["created"])) >= cut:
            continue
        key = (tracker.DB_PATH, days, t["bg"], t["sid"], r["created"])
        if key in _PAST:
            t["past"] = True
            continue
        if said is None:
            said = dict(conn.execute("SELECT sid, MAX(updated) FROM issue_session_chat WHERE issue_id=? GROUP BY sid", (iid,)))
        job = claude_run.job_path(t["bg"], "state.json") if t["bg"] else None
        ended = 0
        if job and os.path.exists(job):            # 없는 잡을 `job_state` 에 물으면 다른 구동기까지 묻는다
            ended = (sessionwake.job_state(t["bg"]) or {}).get("updatedAt") or time.time()
        t["past"] = max(ended, _at(said.get(t["sid"]) or r["created"])) < cut
        if t["past"]:
            _PAST.add(key)


def _at(stamp):
    """지역 시각 글 → epoch 초. 못 읽으면 지금이다 — 지났다고 말하지 않는 쪽."""
    return _epoch_ms(stamp) / 1000 or time.time()


def threads(conn, iid, *, agents=None, registry=None, path_for=transcript.path_for):
    """이 이슈의 실 — 세션 행마다 하나, `created` 오름차순(같으면 id).

    키: `row`(세션 행)·`n`(회차, 1부터)·`sid`(`sessionchat.issue_sids` 로 푼 값, 못 풀면 "")·`bg`·`sid8`(`bg` 또는
    `sid[:8]`)·`at`(`created` 지역 시각 글)·`ms`(epoch ms)·`path`(기록 자리 또는 None)·`only`(이 이슈에만)·`grace`(갓 떴거나 산 목록에 있다)·`seam`·
    `past`(기록이 없고 보관 기간이 지났다, `_mark_past`)·
    `from_n`(인계 출발 회차)·`lease`(그 회차를 띄운 인계 잠금 행 또는 None)·`batch`(커밋 세션을 배치 잡이 띄웠나).

    `expired` 는 기록 파일이 없는지로만 가른다(보관 기간 값에 기대지 않는다, 설계 8절 — 까닭을 말할 때만 `past` 를 본다) — 다만 갓 뜬 세션(`plainchat.RECENT_S` 안)과
    산 목록(`agents`)에 있는 세션은 기록이 아직 없어도 아니다(기록은 세션이 뜨고 몇 초 뒤에 선다). sid 를 못 푼 행도
    기록 자리가 없으니 `expired` 다. bg id 가 빈 행은 다른 이슈와 나눴다는 근거가 없어 「이 이슈에만」으로 본다."""
    rows = list(reversed(tracker.sessions_for(conn, iid)))
    here = only_here(conn, iid)
    lease_of = {ls["new_bg"]: ls for ls in tracker.leases_of(conn, iid) if ls["new_bg"]}
    n_of_bg = {}
    for n, r in enumerate(rows, 1):
        n_of_bg.setdefault(r.get("bg_id") or "", n)
    out = []
    for n, r in enumerate(rows, 1):
        bg = r.get("bg_id") or ""
        sid = next((s for s, _r in sessionchat.issue_sids([r], agents, registry)), "")
        origin = r.get("origin") or "launch"
        lease = lease_of.get(bg) if bg else None
        t = {"row": r, "n": n, "sid": sid, "bg": bg, "sid8": bg or sid[:8],
             "at": r["created"], "ms": _epoch_ms(r["created"]),
             "path": path_for(sid) if sid else None, "past": False, "only": not bg or bg in here,
             "lease": lease, "batch": origin == "commit" and tracker.batch_launched(conn, bg)}
        grace = plainchat._young(r) or bool(bg and agents and bg in agents)      # 갓 뜬 세션(10분 안)이거나 산 목록에 있다
        t["grace"] = grace
        t["seam"], t["from_n"] = _seam(t, origin, lease, n - 1 or None, n_of_bg, grace)
        out.append(t)
    _mark_past(conn, iid, out)
    return out


def drawable(t, session=""):
    """그 실의 세션 기록 줄을 흐름에 그리나(설계 6.3) — sid 를 풀었고 기록 자리가 있고, 이 이슈에만 붙었거나 `?session=` 꼴이다.
    그리면 그 실의 글 행은 말풍선(열쇠 `m:<mid>`)이 되고, 못 그리면 글 행의 `[대화]` 로그가 이력 줄로 남는다(짝 1·5). `build` 와
    내 글 목록(`talkmine`, 이슈 #20071 — 항목 `key`)이 이 한 판정을 함께 쓴다."""
    return bool(t["sid"]) and (t["only"] or bool(session)) and bool(t["path"])


def unwritten(t, session=""):
    """기록이 아직 없는 실(갓 떴거나 아직 도는 세션 — 보관 지남이 아니다)인가. 그 세션에 보낸 글은 그때도 말풍선으로 선다(이슈 #20705).
    `build` 와 `talkmine` 이 함께 쓴다. `seam` 이 아니라 `grace` 를 본다 — 남과 나눈 실의 `seam` 은 오래돼도 `shared` 라, 기록이 지워진
    옛 글이 말풍선으로 되살아난다."""
    return bool(t["sid"]) and (t["only"] or bool(session)) and not t["path"] and t["grace"]


def field_issue(issue):
    """사람이 남긴 기록을 산 세션에 넘기는 이슈인가(`sessionchat.forwards` — 기술지원·조수) — 짝 5 는 그 이슈에서만 돈다.
    `build` 와 `talkmine` 이 함께 쓴다."""
    return sessionchat.forwards(issue)


def parse_from(s):
    """`from` 커서 — 지역 시각 글(`YYYY-MM-DDTHH:MM:SS`) 또는 `s:<sid8>` 면 그대로, 아니면 ""."""
    s = s if isinstance(s, str) else ""
    return s if _FROM_RE.fullmatch(s) else ""


def parse_before(s):
    """`before` 커서 — 쉼표 목록의 `<sid8>:<바이트 위치>` 만 → {sid8: 위치}. 세션은 앞 `BEFORE_MAX` 개까지,
    같은 sid8 이 거듭 오면 작은 값(더 앞까지 불러온 쪽)."""
    out = {}
    for part in (s if isinstance(s, str) else "").split(","):
        m = _BEFORE_RE.fullmatch(part)
        if not m or (m[1] not in out and len(out) >= BEFORE_MAX):
            continue
        out[m[1]] = min(int(m[2]), out.get(m[1], int(m[2])))
    return out


def _written_after(t, start):
    """그 실의 기록이 `start` 뒤에도 쓰였나 — 겹쳐 돈 앞 세션. 기록 자리가 없거나 `stat` 이 실패하면 아니다."""
    if not t.get("path"):
        return False
    try:
        return os.stat(t["path"]).st_mtime_ns // 1_000_000 > _epoch_ms(start)
    except OSError:
        return False


def window(threads, issue_created, *, frm="", session=""):
    """대화 면이 싣는 시각 창(설계 6.4) → `{"start", "next", "first", "in", "folded"}`.

    `start`: `session` 이면 그 실의 `at`(없으면 `KeyError` — 라우트가 404 로 바꾼다), `frm` 이 `s:<sid8>` 면 그
    실의 `at`(없는 sid8 이면 기본값), `frm` 이 시각이면 그것, 아니면 마지막 실의 `at`, 실이 없으면 `issue_created`.
    `in`: `at >= start` 인 실과 기록이 `start` 뒤에도 쓰인 앞 실(`session` 이면 그 실 하나), 실 차례 그대로.
    `next`: `start` 앞의 보관 지나지 않은 가장 늦은 실의 `at` — 그 사이 보관 지난 실은 `folded` 로 한 번에
    지나간다(판단 27). 그런 실이 없으면 `issue_created < start` 일 때 `issue_created`, 아니면 None 이고 그때
    `first` 는 `start <= issue_created`(「여기가 첫 기록이다」). 시각은 모두 `timeline.norm` 지역 시각 글이다."""
    created = timeline.norm(issue_created)

    def at(t):
        return timeline.norm(t["at"])

    def by_sid8(sid8):
        return next((t for t in threads if t["sid8"] == sid8), None)

    pick = None
    if session:
        pick = by_sid8(session)
        if pick is None:
            raise KeyError(session)
    elif frm.startswith("s:"):
        pick = by_sid8(frm[2:])
    if pick is not None:
        start = at(pick)
    elif frm and not frm.startswith("s:") and timeline.norm(frm):
        start = timeline.norm(frm)
    elif threads:
        start = at(threads[-1])
    else:
        start = created
    if session:
        inside = [pick]
    else:
        inside = [t for t in threads if at(t) >= start or _written_after(t, start)]
    before = [t for t in threads if at(t) < start]
    live = [at(t) for t in before if t["seam"] != "expired"]
    if live:
        nxt = max(live)
    else:
        nxt = created if created and created < start else None
    floor = nxt if live else ""
    folded = [t for t in before if t["seam"] == "expired" and at(t) > floor]
    return {"start": start, "next": nxt, "first": nxt is None and start <= created,
            "in": inside, "folded": folded}


def _lines(data, partial):
    """바이트 → 줄 목록. `partial` 이면 첫 조각(잘린 줄, 읽기가 줄 머리에서 시작했으면 빈 글)을 버린다."""
    lines = data.split(b"\n")
    return lines[1:] if partial else lines


def _row_ms(r):
    return transcript._ms(r.get("timestamp")) if isinstance(r, dict) else None


def _first_ms(data, partial):
    """그 조각에서 시각이 있는 첫 행의 epoch 밀리초, 없으면 None. `partial` 이면 첫 줄바꿈 앞은 잘린 줄이다."""
    pos = 0
    if partial:
        pos = data.find(b"\n") + 1
        if pos == 0:
            return None
    while pos < len(data):
        end = data.find(b"\n", pos)
        end = len(data) if end < 0 else end
        line = data[pos:end]
        if line.strip():
            try:
                ms = _row_ms(json.loads(line))
            except ValueError:
                ms = None
            if ms is not None:
                return ms
        pos = end + 1
    return None


def _begins(size, start, cap):
    """읽기 시작 바이트 후보 — 커서가 파일 안이면 그 앞 `cap` 한 번, 아니면 끝에서 `STEP` 씩 `cap` 까지."""
    if start is not None and 0 <= start < size:
        yield max(0, start - cap)
        return
    n = 0
    while True:
        n = min(n + STEP, cap)
        yield max(0, size - n)
        if n >= cap:
            return


def _read(path, size, *, since_ms, full, start, cap):
    """`read_rows` 의 실제 읽기 — 캐시 없음 → `(rows, cut, 읽은 바이트)`. 파일 크기는 `size` 까지만 본다(그 뒤에
    붙은 줄은 다음 도장 몫)."""
    with open(path, "rb") as f:
        if full:
            return transcript._rows(f.read(size).split(b"\n")), None, size
        data, hi, begin, fm = b"", size, size, None
        for begin in _begins(size, start, cap):
            lo = begin - 1 if begin > 0 else 0         # 한 바이트 앞부터 — 줄 머리에서 시작하면 첫 조각이 빈 글이다
            if lo < hi:
                f.seek(lo)
                data = f.read(hi - lo) + data
                hi = lo
            fm = _first_ms(data, begin > 0)
            if begin == 0 or (fm is not None and fm < since_ms):
                break
    rows, seen = [], False
    for r in transcript._rows(_lines(data, begin > 0)):
        ms = _row_ms(r)
        if ms is not None:
            seen = ms >= since_ms
        if seen:
            rows.append(r)
    if begin == 0 or (fm is not None and fm < since_ms):
        return rows, None, size - begin
    first = next((m for m in map(_row_ms, rows) if m is not None), None)
    return rows, {"offset": begin, "first_ms": first}, size - begin


def read_rows(path, *, since_ms, full, start=None, cap=READ_CAP):
    """세션 기록 행 → `(rows, cut)`(설계 6.4).

    `full` 이면 파일 전부를 거르지 않고(마지막 세션). 아니면 끝에서 `STEP` 씩 거꾸로 넓혀 그 조각의 첫 행 시각이
    `since_ms` 앞이거나 `cap` 에 닿을 때까지 읽고 `since_ms` 앞 행은 버린다. `start` 는 `before` 커서 — 앞 읽기가
    잘린 자리(`cut["offset"]`)다. 파일 안이면 그 앞 `cap` 바이트부터 끝까지 읽는다(상한은 새로 읽는 앞쪽 몫에만,
    판정 C6). 파일 크기 이상이면 커서를 버리고 기본 읽기. 0 바이트가 아닌 자리에서 읽으면 잘린 첫 줄을 버린다.
    상한에 걸려 `since_ms` 에 못 닿았으면 `cut = {"offset": 읽기 시작 바이트, "first_ms": 읽은 첫 행 시각}`,
    아니면 None. 읽을 수 없는 파일은 `([], None)`.

    결과는 메모리 LRU 에 둔다 — 자리 `_CACHE_MAX` 개, 읽은 바이트(`size - 읽기 시작`) 합 `_CACHE_BYTES` 까지. 넘으면 오래
    안 쓴 것부터 버리고, 혼자 예산을 넘는 읽기는 두지 않는다. 열쇠는 경로와 읽기 인자, 값은 `(mtime_ns, size)` 가 같을
    때만 쓴다(자라는 기록의 옛 판이 자리를 차지하지 않게 인자마다 한 판만 둔다). 파일에 쓰지 않는다.

    **돌려받은 행 dict 는 캐시와 나눠 쓴다 — 고치지 마라.** 목록은 새 목록이라 넣고 빼도 되지만 행을 고치면 다음
    부르는 쪽이 고친 행을 받는다. 수십 MB 행을 요청마다 깊이 복사하는 값이 다시 푸는 값보다 커서 복사하지 않는다."""
    try:
        st = os.stat(path)
    except OSError:
        return [], None
    key = (path, bool(full), None if full else start, None if full else since_ms, cap)
    ver = (st.st_mtime_ns, st.st_size)
    with _cache_lock:
        hit = _cache.get(key)
        if hit is not None and hit[0] == ver:
            _cache.move_to_end(key)
            return list(hit[1][0]), _copy(hit[1][1])
    try:
        rows, cut, nread = _read(path, st.st_size, since_ms=since_ms, full=full, start=start, cap=cap)
    except OSError:
        return [], None
    _keep(key, ver, rows, cut, nread)
    return list(rows), _copy(cut)


def _copy(cut):
    return None if cut is None else dict(cut)


def _keep(key, ver, rows, cut, nread):
    """캐시에 넣는다 — 같은 열쇠의 옛 판을 빼고, 자리 수와 바이트 합이 맞을 때까지 오래 안 쓴 것부터 버린다.
    혼자 `_CACHE_BYTES` 를 넘는 읽기는 두지 않는다."""
    global _cache_bytes
    with _cache_lock:
        old = _cache.pop(key, None)
        if old is not None:
            _cache_bytes -= old[2]
        if nread > _CACHE_BYTES:
            return
        _cache[key] = (ver, (rows, cut), nread)
        _cache_bytes += nread
        while len(_cache) > _CACHE_MAX or _cache_bytes > _CACHE_BYTES:
            _cache_bytes -= _cache.popitem(last=False)[1][2]


# ── 같은 사실 합치기(설계 6.2·판단 10·62) ─────────────────────────────────────
# 대화 면 그리기 안에서만 쓴다 — 정보 면 타임라인은 두 줄을 다 그린다. 짝은 서로의 결과를 모른다(판정 C7). 짝마다
# 1:1 이고 못 맞추면 두 줄 다 선다 — 잃는 것보다 두 번 보이는 것이 낫다. 글 행과 맞춘 로그(짝 1·5)는 `log_mid` 에 그 mid 를
# 적는다 — `build` 는 그 mid 의 말풍선을 실제로 그렸을 때만 로그를 뺀다(남과 나눈 실·보관 지난 실·잘린 앞부분의 글은
# 말풍선이 안 서니 로그가 남는다, 최종 리뷰 I2).

Pair = collections.namedtuple("Pair", "name match")

PAIR_WINDOW = 5                     # 결정 답·현장 전달 짝의 시각 허용(초)
# 그 mid 를 든 `[대화]` 로그(`sessionchat._log_line` 꼬리 — held·socket·resume, 옛 기록의 `queued #{wid}`, 끝난 뒤 보내기·
# 멈추고 보내기의 `sessionchat.WHEN_TAG` 글 — 이슈 #2395). 짝 1 과 짝 5 가 같은 열쇠를 본다.
_CHAT_LOG_TAILS = "|".join(("socket", "resume", "held", r"queued #\d+")
                           + tuple(re.escape(t) for t in sessionchat.WHEN_TAG.values()))
_CHAT_LOG_RE = re.compile(rf"^\[대화\] .*\((c[0-9a-f]{{8}}), ({_CHAT_LOG_TAILS})\)$")
_MERGE_WAIT_RE = re.compile(r"^\[머지 대기\] 큐 (\d+) ")
_REMAINDER_HEAD = "[잔여 본문]"
WHO_FORWARD = "이슈 기록에 남긴 글"
WHO_FORWARD_FILE = "첨부 카드에 올린 파일"
WHO_MARK = "화면 마킹"
WHO_SCREEN = "화면 보내기"
_HEADS = ((sessionchat.MARK_HEAD, WHO_MARK), (screensend.HEAD, WHO_SCREEN))      # 글머리 → 말풍선 머리


def _result():
    return {"drop_logs": set(), "drop_dec": set(), "who": {}, "seam_text": {}, "log_mid": {}}


# 조수 이슈 기록의 임시 조수 줄(이슈 #20111 판 3, 시안 결정 36·38) — `<머리> #<자식> <글>`. 결과 줄은 글이 결론이고, 접음·끊김은 화면
# 글이 정해져 있다. 머리 글자는 `tempsec` 의 상수와 같다(`tests/test_tempsec_send.py` 가 잰다 — tempsec 은 issues 를 실어 여기서 안 싣는다).
_TEMP = secretary_ledger.TEMP_NAME
TEMP_RESULT_HEAD = f"[{_TEMP} 결과]"
TEMP_FOLD_HEAD = f"[{_TEMP} 접음]"
TEMP_LOST_HEAD = f"[{_TEMP} 끊김]"
TEMP_FIRST = {TEMP_FOLD_HEAD: f"{_TEMP}에게 맡긴 부탁을 접었다", TEMP_LOST_HEAD: f"{_TEMP}가 결과 없이 끝났다"}
_TEMP_LINE_RE = re.compile(r"^(" + "|".join(re.escape(h) for h in (TEMP_RESULT_HEAD, TEMP_FOLD_HEAD, TEMP_LOST_HEAD))
                           + r") #(\d{1,9})(?: (.*))?$", re.S)
TEMP_TITLE_HEAD = f"[{_TEMP}] "


def temp_line(conn, text):
    """조수 이슈 기록 한 줄 → 임시 조수 결과 줄 재료 `{"head", "child", "first", "ask", "known"}` 또는 None. `first` 는 첫 줄(결과면
    결론, 접음·끊김은 정한 글), `ask` 는 맡긴 말(자식 제목에서 `[임시 조수] ` 를 뗀 요지, 자식이 없으면 ""), `known` 은 결론에 든
    `#번호` 가운데 있는 이슈(링크할 것)다."""
    m = _TEMP_LINE_RE.match(text or "")
    if m is None:
        return None
    head, child = m[1], int(m[2])
    first = TEMP_FIRST.get(head) or ((m[3] or "").strip() or "결론 없이 닫았다")
    row = tracker.get(conn, child)
    ask = ""
    if row is not None:
        title = row["title"] or ""
        ask = title[len(TEMP_TITLE_HEAD):] if title.startswith(TEMP_TITLE_HEAD) else title
    refs = {int(n) for n in re.findall(r"#(\d{1,9})", first)} if head == TEMP_RESULT_HEAD else set()
    known = set(tracker.issue_meta_map(conn, sorted(refs))) if refs else set()
    return {"head": head, "child": child, "first": first, "ask": ask, "known": known}


def _sec(at):
    """지역 시각 글 → epoch 초, 못 읽으면 None."""
    return transcript._local_epoch(str(at or "")[:19])


def _chat_log(ctx):
    """짝 1 — `[대화] … ({mid}, {mode})` 로그의 mid 가 글 행에 있으면 그 로그를 지운다. 실패 줄
    (`[대화] 전달 실패 —`·`[대화] 넘기지 않음 —`)은 mid 가 없어 남는다."""
    out = _result()
    mids = {c["mid"] for c in ctx.get("chats", ())}
    for lg in ctx.get("logs", ()):
        m = _CHAT_LOG_RE.match(lg.get("text") or "")
        if m and m[1] in mids:
            out["drop_logs"].add(lg["id"])
            out["log_mid"][lg["id"]] = m[1]
    return out


def _decision(ctx):
    """짝 2 — 답한 결정(`answered`, 채워 넣은 답 아님)마다 `[결정] {title} → `·`[기본값 적용] {title} → ` 로 시작하고
    `answered_at` ±5초인 로그 하나(오래된 것부터, 한 로그는 한 번)를 지운다. 답한 결정 id 는 `drop_dec` — 답 줄은
    dec_a 가 그리므로 dec_q 에서 뺀다. dec_a 가 안 그리는 결정(`answered_at` 없음)은 dec_q 에 남긴다."""
    out = _result()
    decs = [dict(d) for d in ctx.get("decisions", ())]
    decs = [d for d in decs if d.get("state") == "answered" and d.get("answered_by") != "backfill"
            and d.get("answered_at")]
    logs = [(lg, _sec(lg.get("at"))) for lg in ctx.get("logs", ())]
    for d in sorted(decs, key=lambda d: (_sec(d["answered_at"]) or 0, d.get("id") or 0)):
        out["drop_dec"].add(d["id"])
        when = _sec(d["answered_at"])
        heads = tuple(f"{tag} {d.get('title') or ''} → " for tag in ("[결정]", "[기본값 적용]"))
        for lg, at in logs:
            if (lg["id"] not in out["drop_logs"] and when is not None and at is not None
                    and abs(at - when) <= PAIR_WINDOW and (lg.get("text") or "").startswith(heads)):
                out["drop_logs"].add(lg["id"])
                break
    return out


def _merge_wait(ctx):
    """짝 3 — `[머지 대기] 큐 {rid} ` 의 rid 가 이 이슈 `merge` 사건의 행 id 면 그 로그를 지운다."""
    out = _result()
    rids = {e["row"]["id"] for e in ctx.get("events", ()) if e.get("kind") == "merge" and e.get("row")}
    for lg in ctx.get("logs", ()):
        m = _MERGE_WAIT_RE.match(lg.get("text") or "")
        if m and int(m[1]) in rids:
            out["drop_logs"].add(lg["id"])
    return out


def _remainder(ctx):
    """짝 4 — `[잔여 본문]` 로그를 받은 실의 이음매에 건다(`seam_text[bg] = 로그 id`). 넘긴 쪽 `src_session` 이 인계
    잠금의 `old_bg` 면 그 `new_bg` 실, 잠금이 없으면 그 로그 뒤 처음 선 실. 받을 실이 없거나 그 실이 이미 다른 로그를
    받았으면 짝을 짓지 않는다(다음 실로 넘기지 않는다 — 엉뚱한 이음매에 붙느니 두 줄 다 선다)."""
    out = _result()
    ths = list(ctx.get("threads", ()))
    bgs = {t["bg"] for t in ths if t.get("bg")}
    leases = list(ctx.get("leases", ()))
    for lg in ctx.get("logs", ()):
        if not (lg.get("text") or "").startswith(_REMAINDER_HEAD):
            continue
        src = lg.get("src_session") or ""
        mine = [ls["new_bg"] for ls in leases if src and ls.get("old_bg") == src and ls.get("new_bg")]
        if mine:
            cands = [bg for bg in mine if bg in bgs]
        else:
            at = _sec(lg.get("at"))
            cands = [t["bg"] for t in ths
                     if t.get("bg") and at is not None and t.get("ms") is not None and t["ms"] >= at * 1000]
        bg = cands[0] if cands else None          # 받을 실은 하나뿐이다 — 이미 받았으면 다음 실로 넘기지 않는다(1:1)
        if bg is not None and bg not in out["seam_text"]:
            out["seam_text"][bg] = lg["id"]
            out["drop_logs"].add(lg["id"])
    return out


def _field_forward(ctx):
    """짝 5(판단 62) — 기록을 세션에 넘기는 이슈(`ctx["field"]`)에서만. 전달 행은 socket 이고 실패하지 않았고 그 mid 를 든
    `[대화]` 로그(짝 1 과 같은 열쇠)가 없는 글 행이다(판정 C7·C8). 행마다 출처 `web`·글 같음(strip)·`0 <= 행 − 로그 <= 5초` 인 로그를
    오래된 것부터 1:1 로 맞춰 지운다. 전달 행은 맞든 못 맞든 머리를 단다. 세션의 `[현장]` 줄(출처 cli)은 다른 사실이다."""
    out = _result()
    if not ctx.get("field"):
        return out
    logged = {m[1] for m in (_CHAT_LOG_RE.match(lg.get("text") or "") for lg in ctx.get("logs", ())) if m}
    web = [(lg, _sec(lg.get("at")), (lg.get("text") or "").strip())
           for lg in ctx.get("logs", ()) if lg.get("src_kind") == "web"]
    for c in ctx.get("chats", ()):
        # 띄우기를 기다리는 임시 조수 글과 글 칸에서 바로 옮긴 글(이슈 #20705)도 로그가 없다 — 기록에서 온 글이 아니라 대화에 쓴 글이다
        if c.get("mode") != "socket" or c.get("state") in ("failed", "withdrawn", "temp") or c["mid"] in logged or sessionchat.is_drop(c):
            continue
        text = (c.get("text") or "").strip()
        if not text and not c.get("fids"):
            continue
        out["who"].setdefault(c["mid"], WHO_FORWARD if text else WHO_FORWARD_FILE)
        sent = _sec(c.get("created"))
        if not text or sent is None:
            continue
        for lg, at, ltext in web:
            if (lg["id"] not in out["drop_logs"] and at is not None and ltext == text
                    and 0 <= sent - at <= PAIR_WINDOW):
                out["drop_logs"].add(lg["id"])
                out["log_mid"][lg["id"]] = c["mid"]
                break
    return out


PAIRS = (
    Pair("chat_log", _chat_log),
    Pair("decision", _decision),
    Pair("merge_wait", _merge_wait),
    Pair("remainder", _remainder),
    Pair("field_forward", _field_forward),
)


def pair(ctx):
    """`PAIRS` 를 차례로 돌린 합 → `{"drop_logs", "drop_dec", "who", "seam_text", "log_mid"}`. 지울 것은 합집합,
    `who`·`seam_text`·`log_mid` 는 앞 짝이 이긴다. `log_mid`(로그 id → 글 mid)에 든 로그는 그 mid 의 말풍선이 그려졌을 때만
    지운다(`build`). 화면 마킹·화면 보내기 글(`_HEADS` 의 글머리로 시작)은 짝이 아니라 말풍선 머리만 그 이름이다(짝이 단 머리가 이긴다).

    `ctx` 열쇠(없으면 빈 값): `logs`(로그 행, 오래된 순)·`events`(`timeline.events` 사건)·`chats`(이 이슈 글 행, 오래된
    순)·`threads`(실)·`leases`(인계 잠금 행)·`decisions`(`tracker.decisions` 행)·`field`(기록을 세션에 넘기는
    이슈인가 — `field_issue`, 짝 5 는 그 이슈에서만 돈다)."""
    out = _result()
    for p in PAIRS:
        got = p.match(ctx)
        out["drop_logs"] |= got["drop_logs"]
        out["drop_dec"] |= got["drop_dec"]
        for k in ("who", "seam_text", "log_mid"):
            for key, val in got[k].items():
                out[k].setdefault(key, val)
    for c in ctx.get("chats", ()):
        for head, who in _HEADS:
            if (c.get("text") or "").startswith(head):
                out["who"].setdefault(c["mid"], who)
    return out


# ── 흐름 조립(설계 6.2~6.4·판단 6·7·11·27·58) ─────────────────────────────────

# 같은 시각이면 이 차례다 — 이력은 `timeline.RANK` 그대로, 이음매는 회차 시작(`round`), 첨부는 로그 자리, 세션 줄과 묶음은
# 로그·결정 물음 사이. 그다음 실 차례(이력·첨부는 앞), 그다음 실 안 차례(기록 파일 순서).
SEAM_RANK = timeline.RANK["round"]
ATTACH_RANK = timeline.RANK["log"]
LINE_RANK = 2.5
CALL_RANK = 2.4         # 통화 줄은 같은 초의 세션 줄 앞이다
OVERLAP_SUB = "{j}회차는 {hm} 까지 마무리했다 — 겹친 {sec}초는 두 회차 줄이 시각 순으로 섞이고, 세션 글마다 회차가 붙는다"
SAY_WHO = "세션 · {n}회차"
SAY_ONE = "세션"                   # 회차가 하나뿐인 일반 대화(이슈 #20544)는 회차를 말하지 않는다
PROMPT_HEAD = "발사 글 — "
# 명령 요지 앞의 `cd <경로> &&`·`<이름>=<값> &&`(판단 44) — 따옴표로 싼 경로·값도 하나로 본다.
_GIST_HEAD_RE = re.compile(r"""^(?:cd\s+(?:"[^"]*"|'[^']*'|\S+)|[A-Za-z_][A-Za-z0-9_]*=(?:"[^"]*"|'[^']*'|\S*))\s*&&\s*""")


def gist(name, inp):
    """도구 줄의 명령 요지(판단 44) — `transcript.tool_gist` 에서 Bash 의 앞 `cd …&&`·`X=… &&` 를 거듭 뗀다. 다 떼면 빈 글이
    되는 명령은 그대로 둔다. `talkview.gist` 가 같은 함수를 다시 내보낸다(판정 C5)."""
    s = transcript.tool_gist(name, inp)
    if name != "Bash":
        return s
    while True:
        t = _GIST_HEAD_RE.sub("", s, count=1)
        if t == s or not t.strip():
            return s
        s = t


def _local_ms(at):
    """지역 시각 글 → epoch 밀리초, 못 읽거나 비면 None."""
    e = _sec(at)
    return None if e is None else int(e * 1000)


def _order(ms, rank, th, inner):
    """흐름 차례 열쇠 — 시각, 순위, 실 차례, 실 안 차례. 시각을 모르면 맨 끝(`timeline.events` 와 같은 규칙)."""
    return (0, ms, rank, th, inner) if ms is not None else (1, 0, rank, th, inner)


def _hist_key(ev):
    row = ev.get("row") or {}
    return f"h:{ev['kind']}:{row.get('id') or row.get('sha') or ''}"


def _bundleable(it):
    """묶음에 들 수 있는 줄 — 끝난(결과 있는) 오류 아닌 도구 줄. 도는 도구·끊긴 도구·오류 도구는 혼자 선다(판단 6).
    결과에 그림 블록이 든 줄(`imgs`)도 혼자 선다 — 묶음 보기에서도 그림이 보이게(판단 6 보탬, 설계 6.9)."""
    if it["kind"] != "line" or it["line"].kind != "tool":
        return False
    e = it["line"].entry or {}
    return bool(e.get("end_ts")) and not e.get("error") and not e.get("imgs")


def _bundle(items, keys):
    """정렬된 항목 → 같은 실의 묶을 도구 줄이 다른 항목 없이 둘 이상 이어지면 `bundle` 하나로(열쇠 `b:` + 첫 도구 id)."""
    out, run = [], []

    def flush():
        if len(run) >= 2:
            first = run[0]
            out.append({"key": keys("b:" + str(first["line"].entry.get("id") or "")), "ms": first["ms"], "kind": "bundle",
                        "lines": [x["line"] for x in run], "sid8": first["sid8"], "fold": first["fold"]})
        else:
            out.extend(run)
        run.clear()

    for it in items:
        if _bundleable(it) and (not run or run[-1]["sid8"] == it["sid8"]):
            run.append(it)
            continue
        flush()
        (run if _bundleable(it) else out).append(it)
    flush()
    return out


def _hm(ms):
    return time.strftime("%H:%M", time.localtime(ms / 1000))


def _handoff_place(iid, issue, last, saved=False):
    """`[잔여 본문]` 로그 없는 인계 이음매가 가리킬 것(이슈 #20640) — `last` 는 이 이슈의 마지막 인계인가(지금 있는 파일·원장이 그 인계의 것이다).
    조수는 `ledger`(원장 자리로 가는 링크) 또는 `told`(원장으로 넘겼다는 글), 그 밖은 `file`(HANDOFF.md 가 지금 있다), `unknown`(그 회차가 돈 PC 를
    못 읽어 있는지 모른다) 또는 `gone`. 파일은
    읽기 화면(`issues.render_handoff`)과 같은 `chain_state.find_handoff` 로 찾는다 — 링크가 섰는데 화면이 404 인 일이 없게.
    `saved` 는 앞 세션이 이 이슈에 붙은 API 세션이고 상자에서 저장한 인계문이 있다는 뜻이다(이슈 #20643). 그 글은 워크트리가 아니라
    ref 에 남아 있어 마지막 인계가 아니어도 `file` 이다."""
    if secretary_ledger.is_secretary(issue):
        return "ledger" if last and secretary_ledger.section(issue["body"]) else "told"
    if saved:
        return "file"
    if not last:
        return "gone"
    return "file" if chain_state.find_handoff(iid) else "unknown" if chain_state.far_handoff(iid)[2] else "gone"


def call_turns(lines):
    """통화 기록의 줄들 → 그릴 줄들. 이어 한 말은 한 말풍선이다: 뜻과 끝난 상태(`mean`, `way`)는 그 차례의 마지막 줄에만 있고, 그 앞의 빈 줄 가운데
    맡기기와 글이 같은 것(`hand`, `mid`)이 한 차례다. 사람 줄에는 `heard_text`(들린 말 전부)가 붙고, `way` 가 빈 줄은 옛 기록이라 하나씩 그대로 둔다."""
    out, wait = [], []
    for ln in lines:
        if ln["who"] != "me":
            out.append(ln)
            continue
        ln = dict(ln, way=ln.get("way") or "", heard_text=ln["text"])
        if not ln["way"]:
            wait.append(ln)
            out.append(ln)
            continue
        same = [w for w in wait if (w["hand"], w["mid"]) == (ln["hand"], ln["mid"])]
        if same:
            ids = {w["id"] for w in same}
            out = [x for x in out if x["id"] not in ids]
        ln["heard_text"] = calllog.spoken([*same, ln])
        out.append(ln)
        wait = []
    return out


def build(conn, iid, *, frm="", before="", session="", recv="", agents=None, registry=(), now=None,
          path_for=transcript.path_for, relay=None, compact=False):
    """대화 면 흐름 데이터(설계 6.2~6.4) → `{"items", "threads", "window", "cuts", "relay", "views", "pre", "stt", "parked", "said"}`. **아무것도 쓰지 않는다**
    — `commits.discover` 도 부르지 않고 페이지 GET 이 남긴 메모(`commits.remembered`)만 읽는다.

    `registry` 는 받은 그대로 실 풀기와 `session_view` 에 넘긴다(기본 `()` 는 빈 등록부, None 은 못 읽음) — 등록부를 스스로
    읽지 않는다. `recv` 는 받는 세션 sid — 그 실의 값만 `session_view(full=True)` 이고, 창 밖이어도 `views[recv]` 를 짓는다
    (판정 C3, 줄은 창 안 실만 낸다). `frm`·`before` 는 받은 글 그대로 받아 여기서 거른다. `session` 이 이 이슈 실이 아니면
    `KeyError`(`window`).

    항목(`items`)은 `{"key", "ms", "kind", …}` — `older`(맨 앞, `next`·`first`) · `fold`(창 앞 보관 지난 실들, `threads`) ·
    `hist`(`ev`) · `attach`(`row`) · `seam`(`th`·`sub`·`text_log`·`cut`·`ho`·`fold`) · `line`(`line`·`sid8`·`fold`) ·
    `bundle`(`lines`·`sid8`·`fold`) · `call`(`call` — 끝난 통화의 접는 머리)·`callline`(`said`·`call_id`, 이슈 #20871). 차례는 `_order`. 같은 sid 가 여러 회차 행에 붙었으면 대화는 처음 실 한 번만 그리고
    이음매는 회차마다 선다. 남과 나눈 실은 `?session=` 꼴일 때만 대화를 싣는다(6.3).
    `relay` 는 인계 중 값(`talkview.relay_of`, 없으면 None) — 결과 `relay` 칸에 그대로 싣고, 새 세대 실의 줄은 받은 글 뜻 줄이
    「받아 둠 — n회차가 읽기 시작하면 넘긴다」다(`LogCtx` 의 `now_kind="relay"`, 판정 C26).
    `compact`(조수 창 모드, 이슈 #20243 판단 55)면 항목을 사람 몫 줄로 좁힌다(`people_only`) — 나머지 칸은 그대로다.
    `pre`(이슈 #20289)는 보내기 전 글과, 예약대로 못 보냈는데 어느 실도 그리지 않는 행이다 — 예약 → 임시저장 → 고아 실패 차례.
    `stt`(이슈 #20346)는 받아쓰는 음성 행, 실패한 받아쓰기(어느 실이든), 어느 실도 그리지 않는 못 보낸 음성 행이다 — id 순.
    `said`(이슈 #20349)는 받는 세션에서 마지막으로 끝난 턴의 `(마지막 세션 글 열쇠, 끝난 때 ms)` — 없으면 None(`LogCtx.said`).
    `parked`(이슈 #20300)는 새 세션으로 넘어가기가 받아 둔 글(`sid=''`)이다 — `chats`·짝 재료에 안 들고 id 순이다. 강제 이어달리기로
    뜬 실의 이음매에는 `force`(`{"len": 인계문 글자 수, "sec": 조수인가}`)가 붙는다.
    일반 대화(이슈 #20544)로 연 이슈는 첫 글이 내 말풍선(열쇠 `m:first`)이다. 세션 기록이 아직 없으면 이슈 본문에서 세운다."""
    issue = tracker.get(conn, iid) or {}
    ths = threads(conn, iid, agents=agents, registry=registry, path_for=path_for)
    win = window(ths, issue.get("created") or "", frm=parse_from(frm), session=session)
    start = win["start"]
    since = _local_ms(start) or 0
    cursors = parse_before(before)
    keys = sessionchat._Keys()
    last = ths[-1] if ths else None

    # 이력 — 회차 끝은 창 안 실과 이 이슈 마지막 행만 잰다(판정 C30: 「가장 최근 회차」 뜻을 지킨다)
    end_rows = {t["row"]["id"]: t["row"] for t in win["in"]}
    if last is not None:
        end_rows[last["row"]["id"]] = last["row"]
    evs = timeline.events(conn, iid, found=commits.remembered(iid), ends=timeline.round_ends(list(end_rows.values()), agents))
    born = plainchat.get(conn, iid)         # 대화로 시작한 번호(이슈 #20544) — 아니면 None 이고 아래 갈래가 모두 쉰다
    others = tracker.talk_ids(conn, iid)[1:]                  # 팀으로 올리기 전이나 올린 뒤의 번호 — 대화는 하나다
    first_id = int(iid) if born else next((n for n in others if plainchat.get(conn, n)), None)      # 첫 글과 그 첨부가 사는 번호
    chat = tracker.is_chat(issue)
    outside = bool(chat and born and born["nonce"].startswith(plainoutside.KEY_HEAD))     # 관제소 밖에서 연 대화(판 2)
    if born:
        evs = plaindiff.mark_files(conn, iid, evs)
    if outside:                             # 번호를 준 때와 관제소가 센 회차는 이 대화에서 있었던 일이 아니다
        evs = [ev for ev in evs if ev["kind"] not in ("create", "round_end")]
    logs = list(reversed(tracker.logs(conn, iid)))
    # 보내기 전 글(임시저장·예약, 이슈 #20289. 받아쓰는 중인 음성, 이슈 #20346. 들고 있는 글은 아래 `holds`)은 「보낸 글」이 아니다 — 짝·읽은 그림은 보낸 글로만
    # 짓고, 그 행들은 `pre`·`stt` 로 따로 싣는다(말풍선은 판 2 가 지금 줄 위에 그린다). 첨부 거르기(`sent`)는 둘 다 본다 — 보내기 전 첨부가 「첨부」 줄로 서지 않게
    allc = [dict(r) for r in conn.execute("SELECT * FROM issue_session_chat WHERE issue_id=? ORDER BY id", (int(iid),))]
    # 받아 둔 글(새 세션으로 넘어가기, 이슈 #20300 — `sid=''`·`via='relay'`)은 어느 실의 글도 아니다 — 짝 재료에서 빼고 `parked` 로
    # 싣는다(말풍선은 `talkview.parked_lines` 가 흐름 끝에 그린다). 넘기는 중에 다시 보낸 사본(받아 둔 채든 넘긴 뒤든 `via='relay'`)이
    # 가리키는 옛 글은 「아래에 다시 보냈다」다 — 사본은 다른 sid 라 그 실의 사다리가 모른다
    parked = [c for c in allc if c["state"] == "held" and c.get("via") == "relay" and not c.get("sid")]
    held_of = {c["resend_of"] for c in allc if c.get("via") == "relay" and c.get("resend_of") is not None
               and c["state"] not in ("failed", "withdrawn")}
    pids = {c["id"] for c in parked}
    chats = [c for c in allc if c["state"] not in tracker.CHAT_PRE_STATES and not tracker.stt_failed(c) and c["id"] not in pids]
    if others:                              # 다른 번호로 보낸 글도 같은 실에 선다. 받아 둔 글과 보내기 전 글은 제 번호의 것만 싣는다
        chats = [c for c in tracker.talk_chats(conn, iid) if c["id"] not in pids]
    def heard(rows):
        """음성 행마다 `sound`(틀 소리가 있나, 이슈 #20347) — 다시 보낸 행은 `chatstt.sound` 가 옛 행의 소리까지 본다. 음성 행이 없는
        대화는 파일을 하나도 안 본다."""
        for c in rows:
            if c.get("voice_dur"):
                c["sound"] = chatstt.sound(conn, iid, c["id"]) is not None
        return rows

    heard(chats)
    # 말풍선 아래의 「다르게 한 것」 줄(이슈 #20836) — 화면 하나에 한 번만 묻고 사람 말이 없으면 묻지 않는다
    mids = [c["mid"] for c in chats if c.get("mid")] + [f"dec-{d['id']}" for ev in evs if ev["kind"] == "dec_a" for d in ev["rows"]]
    told = said_mod.lines(conn, mids) if mids else {}
    paired = pair({"logs": logs, "events": evs, "chats": chats, "threads": ths, "leases": tracker.leases_of(conn, iid),
                   "decisions": tracker.decisions(conn, iid),
                   "field": field_issue(issue)})
    round_ends = []                # (차례, 항목) — 실의 줄을 읽은 뒤에 자리를 정한다
    entries, by_mid = [], []           # by_mid — 말풍선이 그려졌을 때만 빠지는 로그 (mid, 항목), 실을 다 돈 뒤 가른다
    me = None                      # 이 콘솔의 사람 — 사람이 쓴 결정 답이 처음 나올 때 한 번 읽는다(이슈 #20260)
    for i, ev in enumerate(evs):
        if ev["kind"] == "round" or (ev["at"] and ev["at"] < start):
            continue
        if ev["kind"] == "child" and secretary_ledger.is_temp(ev["row"]):
            continue                    # 임시 조수 자식은 「후속 등록」 줄이 아니다 — 준 글·결과 줄이 대신한다(이슈 #20111 판 3)
        if ev["kind"] == "log":
            tl = temp_line(conn, ev["row"].get("text") or "")
            if tl is not None:
                ev = dict(ev, temp=tl)
        if ev["kind"] == "log" and ev["row"]["id"] in paired["drop_logs"] and ev["row"]["id"] not in paired["log_mid"]:
            continue
        if ev["kind"] == "dec_q":
            left = [r for r in ev["rows"] if r["id"] not in paired["drop_dec"]]
            if not left:
                continue
            ev = dict(ev, row=left[0], rows=left)
        if ev["kind"] == "dec_a":
            # 사람이 결정 카드에 쓴 글(이슈 #20260)은 결정 줄에서 빼 내 말풍선(`decmine`, 열쇠 `m:dec-<id>`)으로 세운다. 남은 답은
            # 결정 줄 그대로 — 줄 열쇠는 묶음 첫 결정(`row`) 그대로 두어 `#da-<첫 id>` 도착이 안 깨진다
            me = me if me is not None else decisions.mine_login(conn)
            mine = [(d, decisions.typed_text(d, me)) for d in ev["rows"]]
            for j, (d, typed) in enumerate(mine):
                if typed:
                    dms = _local_ms(timeline.norm(d.get("answered_at"))) or _local_ms(ev["at"])
                    entries.append((_order(dms, timeline.RANK["dec_a"], -1, i + j / 100),
                                    {"key": keys(DEC_MINE_KEY.format(id=int(d["id"]))), "ms": dms, "kind": "decmine",
                                     "row": d, "text": typed}))
            left = [d for d, typed in mine if not typed]
            if not left:
                continue
            ev = dict(ev, rows=left)
        ms = _local_ms(ev["at"])
        ent = (_order(ms, timeline.RANK[ev["kind"]], -1, i), {"key": keys(_hist_key(ev)), "ms": ms, "kind": "hist", "ev": ev})
        if ev["kind"] == "log" and ev["row"]["id"] in paired["drop_logs"]:
            by_mid.append((paired["log_mid"][ev["row"]["id"]], ent))
        elif ev["kind"] == "round_end":
            round_ends.append((i, ent[1]))
        else:
            entries.append(ent)
    sent = {int(f) for c in allc for f in (c.get("fids") or "").split(",") if f.isdecimal()}
    frows = tracker.files_for(conn, iid)
    # 「읽은 그림」 한 줄 재료(판단 18) — 이슈 전체의 보낸 글과 첨부를 흐름 한 벌에 한 번 짓고 모든 실이 나눠 쓴다(Task 4 고침 1)
    reads = sessionchat.sent_map(chats, {int(r["id"]): r.get("name") or "" for r in frows})
    for j, r in enumerate(reversed(frows)):
        at = timeline.norm(r.get("created"))
        if r.get("evidence") or r["id"] in sent or (at and at < start):
            continue
        ms = _local_ms(at)
        entries.append((_order(ms, ATTACH_RANK, -1, len(evs) + j),
                        {"key": keys(f"a:{r['id']}"), "ms": ms, "kind": "attach", "row": r}))

    # 실 — 창 안 실마다 이음매와 세션 줄
    logs_by_id = {lg["id"]: lg for lg in logs}
    last_handoff = next((t for t in reversed(ths) if t["seam"] == "handoff"), None)
    boxed = tracker.box_bgs(conn, iid)      # 상자에 인계문을 남겼을 수 있는 세션(이슈 #20643)
    saved = None                            # 그 가운데 남긴 세션 — 필요할 때 한 번 묻는다(이음매마다 git 을 부르지 않는다)
    views, cuts, drawn, seams, last_line, shown = {}, {}, set(), [], {}, set()
    bare = {}                       # sid → 기록이 아직 없는 실(`unwritten`)
    said = None                    # 받는 세션의 마지막으로 끝난 턴(`LogCtx.said`) — 음성 대화가 들려줄 글(이슈 #20349)
    last_ms = {}                   # sid → 그 기록에서 그린 마지막 줄의 때(epoch ms). 보낸 글은 뺀다 — 끝난 세션에도 보낼 수 있다
    forced = None                  # 강제 이어달리기로 뜬 실의 끝난 relay 행(new_bg → detail) — 그런 실이 있을 때 한 번 읽는다

    def mine_who(c):
        return paired["who"].get(c["mid"], "내 글")

    def view(sid, rows, full):
        return sessionchat.session_view(conn, iid, sid, agents=agents, registry=registry, path_for=path_for, rows=rows,
                                        full=full, now=now)

    joiner = talkpair.Joiner(conn, iid)
    holds = [c for c in allc if c["state"] == "hold"]       # 관제소가 5초 들고 있는 글(이슈 #20705) — 보낸 뒤와 같은 자리에 같은 열쇠로 선다

    # 일반 대화(이슈 #20544) — 첫 글은 발사문에 실려 갔다. 접힌 「발사 글」 대신 보통 내 말풍선으로 세우고 관제소 꼬리는 뺀다
    started = False                 # 「코드를 고치기 시작했다」 줄을 세웠나 — 작업 폴더를 처음 만든 실 하나만
    first_fids = None               # 첫 글이 실은 첨부 번호 — 말풍선을 그렸을 때만 목록이다

    def first_line(text, fids, ms, at, sid):
        nonlocal first_fids
        first_fids = fids
        c = {"mid": "", "text": text, "created": at, "sid": sid, "fids": ",".join(map(str, fids)), "issue_id": first_id}
        k = keys(FIRST_KEY)
        return sessionchat.Line(ms, k, sessionchat._mine_html(iid, c, None, sessionchat.chat_files(conn, iid, [c]), key=k, card=True),
                                "mine", None)

    def first_of(sid):
        def read(e):
            got = plainchat.read_prompt(e["text"])
            if got is None and outside:     # 발사문이 아니라 사람이 터미널에서 친 첫 글이다 — 접지 않는다
                k = keys(FIRST_KEY + ":" + sid[:8])
                return sessionchat.Line(sessionchat._ms(e["ts"]), k, sessionchat.typed_html(e, k), "other", None)
            if got is None:
                return None
            text, fids, mine = got
            ms = sessionchat._ms(e["ts"])
            if mine:
                return first_line(text, fids, ms, "" if ms is None else time.strftime("%Y-%m-%dT%H:%M:%S", time.localtime(ms / 1000)), sid)
            k = keys(FIRST_KEY + ":" + sid[:8])
            return sessionchat.Line(ms, k, sessionchat._folded_text(k, PROMPT_HEAD + " ".join(text.split())[:60] + "…", text, e["ts"]),
                                    "prompt", None)
        return read

    lad_of = {}                     # 보낸 글 → 사다리. 통화에서 맡긴 말풍선(`it["said"]`)이 지금 상태를 여기서 읽는다
    for t in win["in"]:
        fold = t["sid8"] if t["seam"] == "commit" and t["batch"] else ""
        cut, lines, sid = None, [], t["sid"]
        if unwritten(t, session):
            bare.setdefault(sid, t)
        if sid not in drawn and drawable(t, session):
            drawn.add(sid)
            rows, cut = read_rows(t["path"], since_ms=since, full=t is last, start=cursors.get(t["sid8"]))
            v = view(sid, rows, sid == recv)
            if v is not None:
                views[sid] = v
                _mark_relay(v, t["n"], held_of)
                if rows is not None:
                    nl = v.get("nl") or {}
                    drawn_chats, lads, files = sessionchat.with_holds(conn, iid, v, [c for c in holds if c["sid"] == sid])
                    heard(drawn_chats)           # 내 글 줄이 그리는 행은 `session_view` 가 따로 읽은 것이다
                    relaying = relay is not None and bool(t["bg"]) and t["bg"] == relay["lease"]["new_bg"]
                    ctx = sessionchat.LogCtx(
                        iid=iid, chats=drawn_chats, lads=lads, files=files, alive=v["alive"], keys=keys, acts=v["acts"], now=now,
                        root_tail=sid == recv,
                        now_kind="relay" if relaying else nl.get("kind") or "", relay_n=relay["n"] if relaying else None,
                        now_tool_id=(nl.get("tool") or {}).get("id"), reg=v["reg_rows"],
                        names=v["names"], is_console=v["is_console"], ctls=v["ctls"],
                        say_who=SAY_ONE if chat and len(ths) < 2 else SAY_WHO.format(n=t["n"]), prompt_head=PROMPT_HEAD, mine_who=mine_who, card=True, gist=gist,
                        sid=sid, sent=reads, first=first_of(sid) if first_id else None, chat=chat, told=told,
                        person=lambda login: _person(conn, login),
                        joiner=functools.partial(joiner.join, sid=sid, path=t["path"], reg=sessionchat._reg_of(registry, sid, t["bg"])),
                        ask_term=bool(nl.get("ask_term")))
                    lines = sessionchat.session_lines(v["rows"], ctx)
                    shown |= ctx.drawn
                    lad_of.update(ctx.lads)
                    if sid == recv:
                        said = ctx.said
                    last_ms[sid] = max((ln.ms for ln in lines if ln.ms is not None and ln.kind != "mine"), default=None)
                    wt = plaindiff.worktree_event(conn, iid, v["rows"], chat=chat) if born and not started else None
                    if wt is not None:
                        started = True
                        wms = _local_ms(wt["at"])
                        entries.append((_order(wms, LINE_RANK, t["n"], len(lines)),
                                        {"key": keys(_hist_key(wt)), "ms": wms, "kind": "hist", "ev": wt}))
        if cut is not None:
            cuts[t["sid8"]] = cut
        seam = {"key": keys("s:" + t["sid8"]), "ms": t["ms"] or None, "kind": "seam", "th": t, "sub": "",
                "text_log": logs_by_id.get(paired["seam_text"].get(t["bg"])) if t["bg"] else None, "cut": cut,
                "ho": "", "fold": fold}
        if (t.get("lease") or {}).get("kind") == "force":       # 강제 이어달리기(이슈 #20300) — 이음매가 인계문 길이를 읽는다
            if forced is None:
                forced = {r["d"].get("new_bg"): r["d"] for r in tracker.relay_done_rows(conn, iid) if r["d"].get("new_bg")}
            d = forced.get(t["bg"]) or {}
            seam["force"] = {"len": int(d.get("brief_len") or len(d.get("brief") or "")), "sec": bool(d.get("sec"))}
        elif t["seam"] == "handoff" and seam["text_log"] is None:
            old = (t["lease"] or {}).get("old_bg") or (ths[t["from_n"] - 1]["bg"] if t["from_n"] else "")
            if old in boxed and saved is None:
                saved = chain_state.box_saved(boxed)
            seam["ho"] = _handoff_place(iid, issue, t is last_handoff, old in (saved or ()))
        seams.append(seam)
        entries.append((_order(seam["ms"], SEAM_RANK, t["n"], -1), seam))
        for k, ln in enumerate(lines):
            entries.append((_order(ln.ms, LINE_RANK, t["n"], k),
                            {"key": ln.key, "ms": ln.ms, "kind": "line", "line": ln, "sid8": t["sid8"], "fold": fold}))
        got = [ln.ms for ln in lines if ln.ms is not None]
        if got:
            last_line[t["n"]] = max(got)

    # 회차 끝은 그 세션의 마지막 줄 뒤다 — `timeline.round_ends` 의 때는 초까지라 같은 초의 답보다 앞서고, 세션 제공자의 집계는 기록보다 늦을 수 있다
    for i, it in round_ends:
        ms = last_ms.get(it["ev"]["row"].get("claude_sid"))
        if ms is not None and (it["ms"] is None or ms > it["ms"]):
            it.update(ms=ms, ev=dict(it["ev"], at=time.strftime("%Y-%m-%dT%H:%M:%S", time.localtime(ms / 1000))))
        entries.append((_order(it["ms"], timeline.RANK["round_end"], -1, i), it))

    # 기록이 아직 없는 대화(띄우는 중이거나 못 띄웠다) — 글은 행의 본문에서 세운다(계획 D3)
    # 관제소 밖에서 연 대화는 첫 글이 세션 기록에 「터미널에서 친 글」로 이미 있다
    if born and chat and first_fids is None and not outside and (issue.get("created") or "") >= start:
        head = next((s for s in seams if s["th"]["n"] == 1), None)
        if head is not None or not ths:
            at = timeline.norm(issue.get("created"))
            ms = head["ms"] if head is not None else _local_ms(at)
            ln = first_line(born["body"] or "", [int(r["id"]) for r in frows if not r.get("evidence") and r["id"] not in sent],
                            ms, at, "")
            entries.append((_order(ms, LINE_RANK, 1, -1),
                            {"key": ln.key, "ms": ms, "kind": "line", "line": ln, "sid8": head["th"]["sid8"] if head else "", "fold": ""}))
    if first_fids:
        entries = [x for x in entries if not (x[1]["kind"] == "attach" and x[1]["row"]["id"] in first_fids)]

    # 이슈가 된 때 한 줄(판단 52) — 바꾼 시각 자리에 선다. 되돌리면 값이 비어 사라진다
    bc = plaindiff.became_event(conn, iid, born) if born else None
    if bc is not None and bc["at"] >= start:
        bms = _local_ms(bc["at"])
        entries.append((_order(bms, LINE_RANK, 99, 0), {"key": keys(_hist_key(bc)), "ms": bms, "kind": "hist", "ev": bc}))

    def stand(ctx, n):
        """실 없이 서는 말풍선들 — 그 실이 그렸을 끝 몫(`LogCtx.tail`)이다. 세운 글의 `[대화]` 로그는 아래에서 빠진다."""
        got = [ln for c in ctx.tail() for ln in ctx.mine(c)]
        entries.extend((_order(ln.ms, LINE_RANK, n, k), {"key": ln.key, "ms": ln.ms, "kind": "line", "line": ln, "sid8": "", "fold": ""})
                       for k, ln in enumerate(got))
        shown.update(ctx.drawn)
        lad_of.update(ctx.lads)

    # 기록이 아직 없는 세션에 보낸 글(이슈 #20705) — 5초 뒤 넘어가도, 깨우는 중에도 같은 열쇠의 말풍선이 그대로 선다
    for sid, t in bare.items():
        v = view(sid, [], False)
        if v is None:
            continue
        _mark_relay(v, t["n"], held_of)
        sent, lads, files = sessionchat.with_holds(conn, iid, v, [c for c in holds if c["sid"] == sid])
        relaying = relay is not None and bool(t["bg"]) and t["bg"] == relay["lease"]["new_bg"]
        stand(sessionchat.LogCtx(iid=iid, chats=sent, lads=lads, files=files, alive=v["alive"], keys=keys, acts=v["acts"], now=now,
                                 root_tail=sid == recv, now_kind="relay" if relaying else "", relay_n=relay["n"] if relaying else None,
                                 card=True, mine_who=mine_who, sid=sid, sent=reads, chat=chat, told=told), t["n"])
    # 그 밖의 안 그려진 실(접힌 지난 실 등)도 들고 있는 글은 선다 — 취소할 길이 이 말풍선뿐이다
    loose = [c for c in holds if c["mid"] not in shown]
    if loose:
        stand(sessionchat.LogCtx(iid=iid, chats=loose, lads=transcript.ladders([], loose, alive=None), alive=None, keys=keys, card=True,
                                 files=sessionchat.chat_files(conn, iid, loose), mine_who=mine_who, told=told,
                                 root_tail=all(c["sid"] == recv for c in loose)), 99)
    # 취소한 글은 말풍선도 로그 줄도 안 선다(이슈 #20705)
    shown |= {c["mid"] for c in chats if sessionchat.cancelled(c)}

    # 짝 1·5 — 말풍선이 그려진 글의 로그만 뺀다. 못 그린 글은 로그가 흐름에 남는다(짝을 못 찾으면 두 줄 다)
    entries.extend(ent for mid, ent in by_mid if mid not in shown)

    entries += _told_answers(conn, iid, entries, keys)

    # 지난 통화(이슈 #20871) — 접는 머리 줄 하나와 오간 말. 머리는 건 때, 말은 말한 때에 서서 편 채로 읽으면 맡긴 글과 세션 답 사이에 제 차례로
    # 끼인다. 세션에 맡긴 말은 이미 내 말풍선이라 빼고, 그 말풍선을 말한 때로 옮긴다(맡기는 것은 몇 초 뒤라 「맡길게요」 가 먼저 선다).
    # 도는 통화는 싣지 않는다 — 그 화면이 제 상태로 그린다(`web/talkcall.js`)
    handed = {}
    for c in calllog.calls(conn, iid):
        if (timeline.norm(c["started"]) or "") < start:
            continue
        talk = call_turns(c["lines"])
        own = {t["mid"]: t for t in talk if t["mid"] in shown and (t["hand"] == "sent" or t["hand"] == "failed" and t.get("own"))}
        handed.update(own)
        if not c["ended"]:
            continue
        cms = _local_ms(c["started"])
        entries.append((_order(cms, CALL_RANK, -1, -1), {"key": keys(f"call:{c['id']}"), "ms": cms, "kind": "call", "call": dict(c, said=talk)}))
        # 끝난 뒤에도 마저 세고 있는 말은 접힌 줄 밖에 선다(`stand`) — 맡겨지거나 거둬지면 다음 조각이 제자리로 옮긴다
        entries.extend((_order(_local_ms(t["at"]), CALL_RANK, -1, t["id"]),
                        {"key": keys(f"cl:{t['id']}"), "ms": _local_ms(t["at"]), "kind": "callline", "said": t, "call_id": c["id"], "stand": t["hand"] == "hold"})
                       for t in talk if not (t["mid"] in own and t["hand"] in ("sent", "failed")))
    if handed:
        def seat(o, it):
            t = handed.get(it["key"][2:]) if it["kind"] == "line" and it["key"][:2] == "m:" else None
            if t is None:
                return o, it
            return _order(_local_ms(t["at"]), CALL_RANK, 0, 0), dict(it, said=t, lad=lad_of.get(t["mid"])) if t["way"] else it
        entries = [seat(o, it) for o, it in entries]

    # 겹침 줄(판단 11) — 이 실이 뜬 뒤에도 앞 실이 줄을 냈으면 가장 가까운 앞 실을 이음매 아래에 적는다
    for seam in seams:
        k, at = seam["th"]["n"], seam["ms"]
        j = next((n for n in sorted(last_line, reverse=True) if n < k and at is not None and last_line[n] > at), None)
        if j is not None:
            seam["sub"] = OVERLAP_SUB.format(j=j, hm=_hm(last_line[j]), sec=round((last_line[j] - at) / 1000))

    if recv and recv not in views and any(t["sid"] == recv for t in ths):
        v = view(recv, None, True)
        if v is not None:
            views[recv] = v

    head = []
    if win["next"] or win["first"]:
        head.append({"key": keys("older"), "ms": None, "kind": "older", "next": win["next"], "first": win["first"]})
    if win["folded"]:
        head.append({"key": keys("f:" + win["folded"][0]["sid8"]), "ms": win["folded"][0]["ms"] or None, "kind": "fold",
                     "threads": win["folded"]})
    body = _bundle([it for _o, it in sorted(entries, key=lambda e: e[0])], keys)
    items = head + body
    if compact:
        items = [it for it in items if people_only(it)]
    thread_sids = {t["sid"] for t in ths if t["sid"]}
    rank = {"sched": 0, "kept": 1}
    pre = sorted((c for c in allc if c["state"] in tracker.CHAT_DRAFT_STATES
                  or (c["state"] == "failed" and c.get("via") == "sched" and c["sid"] not in thread_sids)),
                 key=lambda c: (rank.get(c["state"], 2), c.get("due") or "", c["id"]))
    # 음성(이슈 #20346) — 받아쓰는 행, 실패한 받아쓰기, 어느 실도 안 그리는 못 보낸 음성 행. 예약대로 못 간 것은 위의 `pre` 가 싣는다
    stt = [c for c in allc if c["state"] == "stt" or tracker.stt_failed(c)
           or (c["state"] == "failed" and c["voice_dur"] and c.get("via") != "sched" and c["sid"] not in thread_sids)]
    return {"items": items, "threads": ths, "window": win, "cuts": cuts, "relay": relay, "views": views, "pre": heard(pre),
            "stt": heard(stt), "parked": parked, "said": said, "said_lines": told}


def _person(conn, login):
    """팀원 로그인 → 이름. 팀에 들어 있지 않은 관제소에는 사람 표가 없다 — 로그인 그대로다."""
    return askcopy.person_name(conn, login) if tracker._has_table(conn, "team_person") else login


def _told_answers(conn, iid, entries, keys):
    """세션에 전한 결정 답 가운데 이 흐름에 결정 줄도 내 말풍선도 없는 것(이슈 #20899) — 전한 줄 바로 앞에 세울 항목들. 창 앞에서 답했거나,
    다른 이슈의 결정이거나, 그 뒤 다시 열었거나 지운 결정이다. 결정 행의 답이 전한 글과 같으면 그 행으로, 아니면 전한 글로 세운다."""
    told = [(o, it) for o, it in entries if it["kind"] == "line" and it["line"].kind == "told"]
    if not told:
        return []
    shown = {it["row"]["id"] for _o, it in entries if it["kind"] == "decmine"}
    shown |= {d["id"] for _o, it in entries if it["kind"] == "hist" and it["ev"]["kind"] == "dec_a" for d in it["ev"]["rows"]}
    me, out = decisions.mine_login(conn), []
    for o, it in sorted(told, key=lambda x: x[0]):
        ln = it["line"]
        for j, a in enumerate(ln.entry.answers):
            row = tracker.decision_by_addr(conn, a.iid, a.seq)
            row = dict(row) if row is not None else None
            same = (row is not None and row["state"] == "answered"
                    and decisions.split_answer_tail(row["answer"])[0][:len(a.text)].strip() == a.text)
            if same and row["id"] in shown:
                continue
            at = (*o[:-1], o[-1] - 0.5 + j / 100)
            if same:
                shown.add(row["id"])
                row["fix"] = decisions.fixables(conn, [row]).get(row["id"])
                typed = decisions.typed_text(row, me)
                new = ({"key": keys(DEC_MINE_KEY.format(id=int(row["id"]))), "kind": "decmine", "row": row, "text": typed} if typed else
                       {"key": keys(f"h:dec_a:{row['id']}"), "kind": "hist", "ev": {"kind": "dec_a", "at": timeline.norm(row["answered_at"]), "row": row, "rows": [row]}})
            else:
                k = keys(f"{it['key']}:{a.seq}")
                new = {"key": k, "kind": "line", "sid8": it["sid8"], "fold": it["fold"], "line": sessionchat.Line(
                    it["ms"], k, sessionchat.told_answer_html(a, k, _utc(it["ms"])), "other", None)}
            out.append((at, dict(new, ms=it["ms"])))
    return out


def _utc(ms):
    """epoch 밀리초 → 기록 꼴 시각 글, 모르면 ''."""
    return "" if ms is None else time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(ms / 1000))


def _mark_relay(v, n, held_of):
    """새 세션으로 넘어가기(이슈 #20300)가 그 실의 사다리에 다는 표지 — 넘긴 받아 둔 글(`via='relay'`)은 `handed`(그 실 회차 번호,
    뜻 줄 「n회차에 넘김」), 넘기는 중에 다시 보낸 사본이 가리키는 옛 글은 `resent`(「아래에 다시 보냈다」)."""
    lads = v.get("lads") or {}
    for c in v.get("chats") or ():
        lad = lads.get(c.get("mid"))
        if lad is None:
            continue
        if c.get("via") == "relay":
            lad["handed"] = n
        if c.get("id") in held_of:
            lad["resent"] = True


# 창 모드(이슈 #20243 판단 55)에 남는 세션 줄 — 사람 글(`mine`)과 조수 답(`say`). 도구·첫 지시·내부 줄은 뺀다
COMPACT_LINES = ("mine", "say")


def people_only(it):
    """조수 창에 싣는 항목인가 — 사람 글·조수 답, 통화, 결정 카드(물음·답과 사람이 카드에 쓴 글 `decmine`), 임시 조수 결과 로그, 앞 쪽
    넘김(`older`). 묶음·이음매·접힌 실·첨부·다른 이력(만듦·다른 로그·커밋·리포트)은 뺀다."""
    kind = it["kind"]
    if kind in ("older", "decmine", "call", "callline"):
        return True
    if kind == "line":
        return it["line"].kind in COMPACT_LINES
    if kind == "hist":
        ev = it["ev"]
        return ev["kind"] in ("dec_q", "dec_a") or (ev["kind"] == "log" and bool(ev.get("temp")))
    return False
