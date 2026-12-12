"""이슈 스카이라인 재생 모형(이슈 #20328 판 3) — 지난 `window_h` 시간을 「처음 상태 + 덮어쓰기 사건」 한 목록으로 낸다.

브라우저(`web/skyline.js`)는 규칙 없이 `init` 위에 `events` 의 `set` 을 차례로 덮기만 한다(`apply` 와 같은 일). 무리·문제를 세는
규칙은 모두 여기 서버 Python 에 있다(시안 R4.20 2·3, 구현자 6). 연결은 읽기만 한다.

- 단계 옮김과 되돌이는 단계 바뀜 기록(`stagelog.window`)에서, 표지(결정·한도·충돌·세션 뜸과 섬·예약·기다림 표식·진행 시작·닫힘)는
  원천 표(`stagelog._sources` → `stagereplay.events`)에서 읽는다. 단계 종류 사건은 원천에서 단계를 세우지 않는다(두 벌 금지 —
  R4.19 구현자 5) — 빨강 표지를 켜고 끄는 데(빨강·머지 등록·착지)와 닫힘·다시 엶·만듦에만 쓴다.
- 무리는 `skyline_model.build` 와 같은 갈래다: 닫혔거나 아직 없으면 None, 진행(`started_at` 뒤)이면 산 세션 → session, 기다릴 까닭
  (wait·hold 태그, 예약, 기다림 표식, 열린 결정) → wait, 아니면 idle. 진행 전 열린 이슈는 start(`skyline_model.is_start`). 문제는
  지도에 선 무리에만 `PROBS` 차례로 하나. 세션 소식 6시간 규칙(시안 `SESS_STALE`)은 쓰지 않는다 — 창 끝 맞춤이 갈음한다.
- 창 끝에 「지금 판정과 맞춤」(`k = "snap"`, `est = True`, `at = now`) 사건을 이슈마다 붙여 끝 상태를 지금 모형과 같게 만든다 —
  재생 끝 = 지금이 구조로 선다. 시험(`tests/test_skyline_replay.py`)이 이것을 이슈마다 잰다.
- `maxn`(칸마다 창 안 동시 최대 건수 — 칸 폭, R4-8)과 `band`(30분 칸 단계 옮김 수·빨강 시각 — 시간 띠, R4-15)도 여기서 센다.

정본: 계획 `specs/2026-12-12-flow-dash-pan3-plan.md` Task 2, 설계서 `specs/2026-12-12-flow-dash-design.md` 4절."""
import datetime as dt
import math

import issuestage
import skyline_model as sm
import stagelog
import stagereplay

BIN_MIN = 30                                # 시간 띠 칸 길이(분, R4-15 — 코드 상수)
LIVE = ("session", "wait", "idle")          # 지도에 서는 무리
FIELDS = ("lane", "stage", "since", "acc", "grp", "prob")   # 맞춤이 지금 모형과 견주는 칸 — acc 는 모형의 `approx`(점선 추정 윤곽)
SNAP_WHY = "지금 판정과 맞춤"
# 원천 사건 중 이 모형이 쓰는 종류 — 표지와, 표지·무리를 켜고 끄는 단계 종류. 나머지(이어달리기·인계·띄움·설계 등)는 바꾸는 칸이 없다
_USE = ("create", "close", "reopen", "red", "mr", "merged", "sess_on", "sess_attach", "sess_off", "resv_on", "dec_on", "dec_off",
        "limit_on", "limit_off", "conflict_on", "conflict_off")
_ROW_WHY = {"snap": "단계 셈이 바뀜"}
_DEC_GONE = {"carried": "넘김", "dropped": "거둠", "expired": "만료"}
_cache = {}                                 # 한 칸 캐시 — {(now, window_h, DB 경로): 반환}


def _iso(x):
    return stagelog._iso(x)


class _Roll:
    """이슈 하나를 굴리는 상태. `st()` 가 브라우저에 가는 칸(St)이다."""

    def __init__(self, row, first, since0):
        tags = sm._tags(row["tags"])
        self.title, self.repo = row["title"] or "", sm.repo_of(tags)
        self.tag_wait = any(t.startswith(("wait:", "hold:")) for t in tags)
        self.resv_now = bool(row["resv_at"])
        self.can_start = not issuestage.no_stage(tags)
        self.stage = first["to_stage"] if first else sm.NO_STAGE
        self.since = since0["at"] if since0 else None
        self.acc = since0["acc"] if since0 else "approx"
        self.exists = self.closed = self.started = self.sess = self.resv = self.wmark = False
        self.limit = self.conflict = self.red = False
        self.dec_open, self.dec_me = set(), set()

    def grp(self):
        if not self.exists or self.closed:
            return None
        if self.started:
            if self.sess:
                return "session"
            return "wait" if (self.tag_wait or self.resv or self.wmark or self.dec_open) else "idle"
        return "start" if self.can_start else None

    def st(self):
        g = self.grp()
        on = {"red": self.red, "me": bool(self.dec_me), "limit": self.limit, "conflict": self.conflict}
        prob = next((k for k in sm.PROBS if on[k]), None) if g in LIVE else None
        return {"lane": sm.lane_of(self.stage), "stage": self.stage, "since": self.since, "acc": self.acc, "grp": g, "prob": prob,
                "repo": self.repo, "title": self.title}

    def row(self, r):
        """단계 바뀜 기록 한 줄. 되돌이 줄(from = to)은 단계·들어온 때를 안 바꾼다."""
        k = r["kind"]
        if r["from_stage"] is None or r["from_stage"] != r["to_stage"]:
            self.stage, self.since, self.acc = r["to_stage"], r["at"], r["acc"]
        if k == "red":
            self.red = True
        elif k in ("mr", "merged"):
            self.red = False
        elif k == "close":
            self.closed = True
        elif k == "reopen":
            self.closed = False

    def mark(self, k, ref, deferred):
        """표지 사건 하나(원천에서 뽑은 종류 또는 이 모듈이 더한 doing·wait_mark)."""
        if k == "create":
            self.exists = True
        elif k == "close":
            self.closed = True
        elif k == "reopen":
            self.closed = False
        elif k == "red":
            self.red = True
        elif k in ("mr", "merged"):
            self.red = False
        elif k == "sess_on":
            self.sess, self.resv, self.conflict = True, False, False   # 띄움은 예약을 쓰고 충돌 기다림을 끝낸다(`problems` 의 마지막 사건)
        elif k == "sess_attach":
            self.sess = True
        elif k == "sess_off":
            self.sess = False
        elif k == "resv_on":
            self.resv = self.resv_now      # 지난 예약이 풀린 때는 기록에 없다 — 지금 남은 예약만 기다림으로 친다(시안 `applyEv`)
        elif k == "dec_on":
            self.dec_open.add(ref)
            self.dec_me.add(ref)
        elif k == "dec_off":
            self.dec_me.discard(ref)
            if ref not in deferred:        # 밀어 둔 결정은 사람 답에서만 빠지고 열린 결정(기다림)으로는 남는다(`build` 의 dec_open)
                self.dec_open.discard(ref)
        elif k in ("limit_on", "limit_off"):
            self.limit = k == "limit_on"
        elif k in ("conflict_on", "conflict_off"):
            self.conflict = k == "conflict_on"
        elif k == "doing":
            self.started = True
        elif k == "wait_mark":
            self.wmark = True


def _gone_decisions(conn, iids):
    """{ref: (시각, 글)} — 답·밀어 둠 시각 없이 닫힌 결정(넘김·거둠·만료)의 닫힌 때. `stagereplay.events` 가 이것들에 dec_off 를
    안 내 사람 답이 끝없이 켜져 있게 되는 것을 막는다. 넘김은 넘겨받은 결정의 물음 때, 아니면 같은 이슈의 다음 결정 물음 때, 아니면
    이슈 닫힌 때 — 셋 다 없으면 싣지 않는다(창 끝 맞춤이 갈음한다)."""
    want = set(iids)
    decs = [dict(r) for r in conn.execute("SELECT id, issue_id, seq, state, created, answered_at, deferred_at, carried_to "
                                          "FROM issue_decision ORDER BY created, id") if r["issue_id"] in want]
    made = {d["id"]: d["created"] for d in decs}
    done = {r["id"]: r["done_at"] for r in conn.execute("SELECT id, done_at FROM issue_task WHERE done_at IS NOT NULL")
            if r["id"] in want}
    out = {}
    for i, d in enumerate(decs):
        if d["state"] not in _DEC_GONE or d["answered_at"] or d["deferred_at"]:
            continue
        nxt = next((e["created"] for e in decs[i + 1:] if e["issue_id"] == d["issue_id"]), None)
        at = made.get(d["carried_to"]) or nxt or done.get(d["issue_id"])
        if at:
            out[f"issue_decision:{d['id']}"] = (stagereplay.ts(at), f"결정 {d['issue_id']}.{d['seq']} {_DEC_GONE[d['state']]}")
    return out


def _items(iid, row, src, evs, rows, gone, now_s):
    """이슈 하나의 굴릴 거리 [(at, 갈래, 종류, ref, 글, 단계 줄)] — 단계 줄이 같은 시각의 표지보다 먼저."""
    out = []
    for e in evs:
        if e["kind"] in _USE:
            out.append((e["at"], 1, e["kind"], e["ref"], e["why"], None))
    for lg in (src[2] if src else ()):
        if (lg["text"] or "").startswith("[계정 여유 대기]"):        # `problems` 가 한도를 이 로그로 센다
            out.append((stagereplay.ts(lg["at"]), 1, "limit_on", f"issue_log:{lg['id']}", "계정 한도로 멈춤", None))
    for d in (src[4] if src else ()):
        ref = f"issue_decision:{d['id']}"
        if ref in gone:
            out.append((gone[ref][0], 1, "dec_off", ref, gone[ref][1], None))
    if row["started_at"]:
        out.append((stagereplay.ts(row["started_at"]), 1, "doing", f"issue:{iid}", "진행 시작", None))
    if row["wait_since"]:
        out.append((stagereplay.ts(row["wait_since"]), 1, "wait_mark", f"issue:{iid}", "기다림 표식", None))
    for r in rows:
        out.append((r["at"], 0, "row", r["ref"], "", r))
    out = [x for x in out if x[0] and x[0] <= now_s]
    out.sort(key=lambda x: (x[0], x[1]))
    return out


def _truth(model, rows, cur):
    """{iid: {lane, stage, since, acc, grp, prob}} — 지금 모형의 판정(지도·단계 밖 진행 + 시작 전 칸). 여기 없는 이슈의 정답은 grp None."""
    out = {}
    for b in model["issues"].values():
        out[b["id"]] = {k: b[k] for k in FIELDS if k != "acc"}
        out[b["id"]]["acc"] = "approx" if b["approx"] else "rec"
    for iid, r in rows.items():
        if iid not in out and sm.is_start(r["state"], sm._tags(r["tags"])):
            c = cur.get(iid)
            stage = c["stage"] if c else sm.NO_STAGE
            out[iid] = {"lane": sm.lane_of(stage), "stage": stage, "since": c["at"] if c else None,
                        "acc": "rec" if c and c.get("acc") == "rec" else "approx", "grp": "start", "prob": None}
    return out


def build(conn, now, model, *, window_h=24):   # 24 = 설정 `stagemap.window_h` 공장값
    """재생 한 벌 — {"t0", "t1", "first", "init", "events", "maxn", "band"}(꼴은 계획 Task 2 「반환 꼴」). `now` 는 datetime,
    `model` 은 같은 `now` 로 지은 `skyline_model.build` 반환(창 끝 맞춤의 정답)."""
    t0 = now - dt.timedelta(hours=window_h)
    t0_s, now_s = _iso(t0), _iso(now)
    first, after = stagelog.window(conn, t0)
    since0 = stagelog.current(conn, before=t0)
    rows = {r["id"]: dict(r) for r in conn.execute(
        "SELECT id, title, tags, state, created, started_at, done_at, resv_at, wait_since FROM issue_task "
        "WHERE state IN ('doing', 'open') OR done_at >= ?", (t0_s,))}
    by_iid = {}
    for r in after:
        if r["issue_id"] in rows and r["at"] <= now_s:
            by_iid.setdefault(r["issue_id"], []).append(r)
    srcs = stagelog._sources(conn, rows)
    gone = _gone_decisions(conn, rows)
    deferred = {f"issue_decision:{d['id']}" for s in srcs.values() for d in s[4] if not d["answered_at"] and d["deferred_at"]}
    on_map = {b["id"] for b in model["issues"].values()}
    truth = _truth(model, rows, stagelog.current(conn, [i for i in rows if i not in on_map]))

    init, events, snaps = {}, [], []
    for iid, row in rows.items():
        src = srcs.get(iid)
        evs = stagelog._events(src, now_s)[0] if src else []
        why = {(e["kind"], e["ref"]): e["why"] for e in evs}     # 한 ref 에 사건이 여럿(머지 요청의 등록·착지)이라 종류와 함께
        r = _Roll(row, first.get(iid), since0.get(iid))
        its = _items(iid, row, src, evs, by_iid.get(iid, ()), gone, now_s)
        i = 0
        while i < len(its) and its[i][0] < t0_s:            # 창 앞 표지 — 처음 상태를 정한다(단계는 창 앞 마지막 줄)
            r.mark(its[i][2], its[i][3], deferred)
            i += 1
        st0 = r.st()
        seen = st0["grp"] is not None
        mine = []
        while i < len(its):
            at = its[i][0]
            group = []
            while i < len(its) and its[i][0] == at:
                group.append(its[i])
                i += 1
            ev = _step(r, iid, at, group, deferred, why)
            seen = seen or r.grp() is not None
            if ev:
                mine.append(ev)
        end = r.st()
        want = truth.get(iid, {"grp": None})
        diff = {k: v for k, v in want.items() if end.get(k) != v}
        if not (seen or want["grp"] is not None):           # 창 내내 어느 칸에도 없었다 — 싣지 않는다
            continue
        if diff:
            snaps.append({"at": now_s, "id": iid, "k": "snap", "set": diff, "est": True, "loop": None, "why": SNAP_WHY})
        init[str(iid)] = st0
        events.extend(mine)
    events.sort(key=lambda e: (e["at"], e["id"]))
    events.extend(sorted(snaps, key=lambda e: e["id"]))
    real = [e for e in events if not e["est"]]
    return {"t0": t0_s, "t1": now_s, "first": real[0]["at"] if real else None, "init": init, "events": events,
            "maxn": _maxn(init, events), "band": _band(t0, window_h, real)}


def _step(r, iid, at, group, deferred, why):
    """같은 시각의 굴릴 거리 한 묶음 → 사건 하나(바뀐 것이 없고 되돌이·빨강도 아니면 None). 종류·글은 단계 줄이 있으면 그 줄,
    빨강이 있으면 빨강, 아니면 무엇을 바꾼 첫 표지."""
    before = r.st()
    loop, staged, pick = None, False, []
    for _at, _g, kind, ref, text, row in group:
        was = r.st()
        if row is not None:
            r.row(row)
            kind, text = row["kind"], why.get((row["kind"], ref)) or _ROW_WHY.get(row["kind"], "단계 바뀜")
            if row["from_stage"] is not None and row["from_stage"] == row["to_stage"]:
                loop = kind if kind in stagereplay.LOOP_KINDS else loop
            else:
                staged = True
        else:
            r.mark(kind, ref, deferred)
        rank = 0 if row is not None else 1 if kind == "red" else 2 if r.st() != was else 3
        pick.append((rank, len(pick), kind, text))
    after = r.st()
    got = {f: after[f] for f in ("grp", "prob") if after[f] != before[f]}
    if staged:
        got.update({f: after[f] for f in ("lane", "stage", "since", "acc")})
    _rank, _n, k, text = min(pick)
    if not got and loop is None and k != "red":
        return None
    return {"at": at, "id": iid, "k": k, "set": got, "est": False, "loop": loop, "why": text}


def apply(init, events, until=None):
    """처음 상태에 사건의 `set` 을 차례로 덮는다 — 브라우저 재생 엔진과 같은 일(규칙 없음). `until`(iso)을 주면 그 시각까지."""
    out = {k: dict(v) for k, v in init.items()}
    for e in events:
        if until is not None and e["at"] > until:
            break
        out[str(e["id"])].update(e["set"])
    return out


def _counted(s):
    return s["lane"] if s["grp"] in LIVE and s["lane"] else None


def _maxn(init, events):
    """{칸: 창 안 동시 최대 건수} — 같은 시각의 사건은 다 덮은 뒤에 센다(한 시각에 떠나고 드는 것이 겹쳐 세이지 않게)."""
    cur = {k: dict(v) for k, v in init.items()}
    n = {k: 0 for k in sm.COLS}
    for s in cur.values():
        if _counted(s):
            n[_counted(s)] += 1
    top = dict(n)
    for i, e in enumerate(events):
        s = cur[str(e["id"])]
        was = _counted(s)
        s.update(e["set"])
        now = _counted(s)
        if was != now:
            if was:
                n[was] -= 1
            if now:
                n[now] += 1
        if i + 1 == len(events) or events[i + 1]["at"] != e["at"]:
            for k in n:
                top[k] = max(top[k], n[k])
    return top


def _band(t0, window_h, real):
    """{"min", "bins": [[기록, 추정]…], "reds": [시각]} — 맞춤을 뺀 단계 옮김 수(30분 칸, 마지막 칸은 짧아도 하나)와 빨강 사건 시각."""
    nb = max(1, math.ceil(window_h * 60 / BIN_MIN))
    bins = [[0, 0] for _ in range(nb)]
    for e in real:
        if "stage" in e["set"]:
            i = int((dt.datetime.fromisoformat(e["at"]) - t0).total_seconds() // (BIN_MIN * 60))
            bins[min(max(i, 0), nb - 1)][0 if e["set"].get("acc") == "rec" else 1] += 1
    return {"min": BIN_MIN, "bins": bins, "reds": [e["at"] for e in real if e["k"] == "red"]}


def cached(conn, now, model, *, window_h=24):
    """`build` 의 한 칸 캐시 — 같은 `now`(초)·`window_h`·DB 면 다시 짓지 않는다(30초 갱신과 다시 보기 들어감이 겹쳐도 한 번)."""
    try:
        db = conn.execute("PRAGMA database_list").fetchone()[2]
    except Exception:  # noqa: BLE001 — 경로를 못 읽으면 캐시 없이
        db = None
    key = (_iso(now), window_h, db)
    hit = _cache.get(key) if db is not None else None   # `in` 뒤에 읽으면 다른 스레드의 clear 와 겹쳐 KeyError
    if hit is not None:
        return hit
    got = build(conn, now, model, window_h=window_h)
    _cache.clear()
    if db is not None:
        _cache[key] = got
    return got
