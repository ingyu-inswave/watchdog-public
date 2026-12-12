"""이슈 스카이라인 모형(이슈 #20328 판 2) — 열린 이슈를 단계 칸마다 건물로, 높이는 그 단계에 머문 시간.

순수 함수다: tracker 연결(읽기만)·지금 시각·산 세션의 이슈 번호를 받아 화면 한 장의 dict 를 낸다. 판단(기준선·넘음·병목·
무리·문제 표지·되돌이 낱말·축 끝)은 모두 여기서 하고, 브라우저(`web/skyline.js`)는 받은 값을 그리기만 한다.

- 단계와 들어온 때는 단계 바뀜 기록(`stagelog.current`)이 정본이다. 기록이 없는 이슈는 「단계 밖」(단계 없음)이다.
- 머리 수(멈춤 · 진행 · 일하는 중 · 기다림 · 저장소별)는 esqdash `_doing_tile`(결정 20227.1)과 같은 셈이다 — 진행은
  `state='doing'`, 앞 갈래가 먼저 가져간다: 일하는 중 = 산 세션이 붙었다 · 기다림 = 관제소가 깨울 조건(`wait:`·`hold:` 태그, 예약,
  기다림 표식)이나 열린 결정이 있다 · 멈춤 = 둘 다 아니다. 저장소는 첫 `repo:` 태그, 없으면 「기타」.
- 기준선은 지난 `base_days` 일 닫힌 이슈가 그 단계에 머문 시간의 `base_pct` 백분위(가까운 순위)다. 「쓸 수 있음」은 날짜 확인을
  기다리는 단계라 병목 셈에서 뺀다(시안 R4.19 구현자 7·H-2).
- 되돌이 횟수는 `stagelog.loop_counts`(창 시작부터). 구현 칸만 「판 다녀옴 · 판 빨강」이고, 다른 칸의 착지는 「착지」다 — 머지 칸의
  merged→merged 는 다른 저장소 요청이 착지할 때도 생겨 「다음 판」이라 부르면 틀린다.

정본: `specs/2026-12-12-flow-dash-design.md` 3절, 시안 `specs/2026-12-12-flow-dash-mockups/decisions.md` 4회차."""
import datetime as dt

import issuestage
import stagelog

COLS = ("설계", "구현", "머지", "내보내기", issuestage.USABLE)
BN_COLS = COLS[:4]                  # 병목 셈 — 쓸 수 있음은 뺀다
OTHER_REPO = "기타"
AXIS_TOPS = (1440, 10080, 43200, 129600, 259200, 525600)   # 축 위 끝 후보(분) — 1일·7일·30일·90일·180일·1년
TICKS = ((5, "5분"), (60, "1시간"), (1440, "1일"), (10080, "7일"), (43200, "30일"), (129600, "90일"),
         (259200, "180일"), (525600, "1년"))
AXIS_LO = 5                         # 땅 = 5분(로그 축 바닥)
PROBS = ("red", "me", "limit", "conflict")      # 문제 표지 차례 — 한 이슈에 여럿이면 앞의 것 하나를 그린다
PROB_NAME = {"red": "머지 빨강", "me": "사람 답", "limit": "한도", "conflict": "충돌 기다림"}
GRP_NAME = {"session": "일하는 중", "wait": "기다림", "idle": "멈춤"}
NO_STAGE = "단계 없음"              # 기록이 없는 이슈의 단계 글(재생 모형 `skyline_replay` 도 같은 글을 쓴다)
_FMT = "%Y-%m-%dT%H:%M:%S"


def _t(s):
    return dt.datetime.strptime(str(s)[:19], _FMT)


def _iso(d):
    return d.strftime(_FMT)


def lane_of(stage):
    """단계 낱말 → 칸. 칸이 없으면 None(시작 전·단계 모름·기록 없음은 단계 밖이다). 끝남은 쓸 수 있음 칸에 둔다(시안 `lane_of`)."""
    if not stage:
        return None
    if stage.startswith("구현"):
        return "구현"
    if stage == issuestage.ENDED:
        return issuestage.USABLE
    return stage if stage in COLS else None


def pct(xs, p):
    """가까운 순위 백분위 — 정렬한 값의 `round(p·(n−1))` 번째(시안 `extract.py` `pct` 와 같은 셈). 빈 목록은 None."""
    xs = sorted(xs)
    if not xs:
        return None
    return xs[min(len(xs) - 1, int(p * (len(xs) - 1) + 0.5))]


def dwell_spans(conn, since):
    """{단계: [분]} — `since` 뒤에 닫힌 이슈(`state='done'`)가 단계마다 머문 시간. 단계가 바뀐 줄 사이의 길이다. 닫힘은 단계를
    「끝남」으로 늘 바꾸지는 않아(`issuestage._done_stage` 는 닫힌 이슈에도 쓸 수 있음·내보내기를 낸다) 마지막 단계는 닫힌 때
    (`done_at`)에서 끝낸다 — 그래야 쓸 수 있음처럼 닫히며 머무는 단계가 기준선에서 빠지지 않는다. 닫힌 뒤에 든 단계는 닫힌 때보다
    늦어 음수라 뺀다. 기술지원·조수(단계 없는 이슈)는 뺀다."""
    done = {r[0]: r[2] for r in conn.execute("SELECT id, tags, done_at FROM issue_task WHERE state = 'done' AND done_at >= ?",
                                             (_iso(since),))
            if not issuestage.no_stage(_tags(r[1]))}
    out = {k: [] for k in COLS}
    if not done:
        return out
    rows = conn.execute("SELECT issue_id, at, to_stage FROM issue_stage_log WHERE from_stage IS NULL OR from_stage <> to_stage "
                        "ORDER BY issue_id, at, id").fetchall()

    def span(stage, start, end):
        lane = lane_of(stage)
        if lane and stage != issuestage.ENDED and end:
            m = (_t(end) - _t(start)).total_seconds() / 60
            if m >= 0:
                out[lane].append(int(m))

    prev = None
    for iid, at, to in rows + [(None, None, None)]:
        if prev and prev[0] != iid:
            span(prev[2], prev[1], done[prev[0]])  # 그 이슈의 마지막 단계 — 닫힌 때에서 끝난다
            prev = None
        if iid not in done:
            continue
        if prev:
            span(prev[2], prev[1], at)
        prev = (iid, at, to)
    return out


def _tags(s):
    return [t.strip() for t in str(s or "").split(",") if t.strip()]


def repo_of(tags):
    return next((t[5:] for t in tags if t.startswith("repo:") and t[5:]), "") or OTHER_REPO


def is_start(state, tags):
    """시작 전 칸에 드나 — 열림(띄우기 전)이고 단계 없는 이슈(기술지원·조수)가 아니다. 기록된 단계는 안 본다(다시 연 이슈의 쓸 수 있음·
    단계 모름도 든다). 재생 모형(`skyline_replay`)의 「start」 무리와 같은 정의다."""
    return state == "open" and not issuestage.no_stage(tags)


def _waits(tags, resv_at, wait_since, dec_open):
    """기다림 까닭 낱말 — 없으면 빈 글(esqdash `doing_list` 와 같은 조건 + 열린 결정)."""
    if any(t.startswith(("wait:", "hold:")) for t in tags):
        return "태그"
    if resv_at:
        return "예약"
    if wait_since:
        return "기다림 표식"
    if dec_open:
        return "열린 결정"
    return ""


def _latest_failed(conn, iids):
    """저장소마다 마지막 머지 요청이 failed 인 이슈 번호 집합(`issuestage._latest_per_repo` 와 같은 「저장소별 마지막」)."""
    last = {}
    for iid, repo, state in conn.execute("SELECT issue_id, repo, state FROM merge_request ORDER BY id"):
        if iid in iids:
            last[(iid, repo)] = state
    return {iid for (iid, _r), st in last.items() if st == "failed"}


def _last_of(rows):
    """[(iid, 값)] 시각 차례 → {iid: 마지막 값}."""
    out = {}
    for iid, v in rows:
        out[iid] = v
    return out


def problems(conn, iids):
    """{iid: [문제 키]} — 머지 빨강(저장소별 마지막 요청 실패) · 사람 답(밀어 두지 않은 열린 결정) · 한도(마지막 계정 여유 로그가
    대기) · 충돌 기다림(마지막 발사·깨움 사건이 충돌 머지 대기). 시안 `extract.py` `problem_now` 와 같은 셈."""
    iids = set(iids)
    if not iids:
        return {}
    red = _latest_failed(conn, iids)
    me = {r[0] for r in conn.execute("SELECT issue_id FROM issue_decision WHERE state = 'open' AND deferred_at IS NULL")}
    lim = _last_of(conn.execute("SELECT issue_id, substr(text, 1, 12) FROM issue_log WHERE text LIKE '[계정 여유 대기]%' "
                                "OR text LIKE '[계정 여유 재개]%' ORDER BY at, id"))
    con = _last_of(conn.execute("SELECT issue_id, kind FROM session_event WHERE kind IN "
                                "('conflict_merge_wait', 'self_merge_woken', 'auto_launch', 'launch') ORDER BY at, id"))
    out = {}
    for iid in iids:
        ks = [k for k, on in (("red", iid in red), ("me", iid in me),
                              ("limit", str(lim.get(iid, "")).startswith("[계정 여유 대기]")),
                              ("conflict", con.get(iid) == "conflict_merge_wait")) if on]
        if ks:
            out[iid] = ks
    return out


def next_word(grp, prob, wait):
    """시트 줄 끝 다음 할 일(시안 `nextOf`)."""
    if prob == "me":
        return "답하기"
    if prob in ("red", "conflict"):
        return "머지 큐 보기"
    if prob == "limit":
        return "계정 보기"
    if grp == "idle":
        return "다시 띄우거나 닫기"
    if grp == "wait":
        return f"기다림 까닭: {wait}" if wait else "깨울 때 기다림"
    return "세션 보기"


def loop_words(stage, c):
    """[(꼴, 글)] — 그 칸의 되돌이 글. 꼴 `p` 흐림 · `r` 빨강. 0회는 안 싣는다(고리도 안 그린다, R4-10)."""
    c = c or {}
    pan = stage == "구현"
    out = []
    if c.get("merged"):
        out.append(("p", f"{'판 다녀옴' if pan else '착지'} {c['merged']}회"))
    if c.get("red"):
        out.append(("r", f"{'판 ' if pan else ''}빨강 {c['red']}회"))
    if c.get("reopen"):
        out.append(("p", f"다시 엶 {c['reopen']}회"))
    return out


def dur_round(m):
    """기준 글 — 「47분」·「21시간」·「3일」(시안 `durR`)."""
    m = max(0, m or 0)
    return f"{round(m)}분" if m < 60 else f"{round(m / 60)}시간" if m < 1440 else f"{round(m / 1440)}일"


def axis_top(max_min):
    return next((v for v in AXIS_TOPS if v >= max_min), AXIS_TOPS[-1])


def build(conn, now, live_iids, *, base_days=14, base_pct=85, window_h=24):   # 24 = 설정 `stagemap.window_h` 공장값
    """화면 한 장. `now` 는 datetime, `live_iids` 는 산 세션이 붙은 이슈 번호 집합(None 이면 세션 목록을 못 읽었다 — 아무도 일하는 중이
    아닌 것으로 세고 `head.sess_known` 을 거짓으로 둔다)."""
    t0 = now - dt.timedelta(hours=window_h)
    cur = stagelog.current(conn)
    base = {k: pct(v, base_pct / 100) for k, v in dwell_spans(conn, now - dt.timedelta(days=base_days)).items()}
    issues = conn.execute("SELECT id, title, tags, state, created, resv_at, wait_since FROM issue_task "
                          "WHERE state IN ('doing', 'open')").fetchall()
    dec_open = {r[0] for r in conn.execute("SELECT DISTINCT issue_id FROM issue_decision WHERE state = 'open'")}
    doing = [r for r in issues if r[3] == "doing"]
    probs = problems(conn, [r[0] for r in doing])
    reds = {}
    for iid, n in conn.execute("SELECT issue_id, COUNT(*) FROM issue_stage_log WHERE kind = 'red' AND at >= ? GROUP BY issue_id",
                               (_iso(t0),)):
        reds[iid] = n
    live = set(live_iids or ())
    rows, off = [], []
    head = {"total": 0, "session": 0, "wait": 0, "idle": 0, "sess_known": live_iids is not None}
    repos = {}
    for iid, title, tags_s, _st, _cr, resv_at, wait_since in doing:
        tags = _tags(tags_s)
        wait = _waits(tags, resv_at, wait_since, iid in dec_open)
        grp = "session" if iid in live else "wait" if wait else "idle"
        head["total"] += 1
        head[grp] += 1
        repo = repo_of(tags)
        repos[repo] = repos.get(repo, 0) + 1
        c = cur.get(iid)
        stage = c["stage"] if c else ""
        since = c.get("at") if c else None
        lane = lane_of(stage)
        prob = next((k for k in PROBS if k in probs.get(iid, ())), None)
        dwell = None
        if since:
            dwell = max(0, int((now - _t(since)).total_seconds() // 60))
        b = {"id": iid, "title": title or "", "repo": repo, "stage": stage or NO_STAGE, "lane": lane, "grp": grp,
             "grp_n": GRP_NAME[grp], "prob": prob, "prob_n": PROB_NAME.get(prob, ""), "red_n": reds.get(iid, 0),
             "dwell": dwell, "since": since, "approx": not c or c.get("acc") != "rec", "wait": wait,
             "next": next_word(grp, prob, wait)}
        # 기준선이 없거나(그 칸 닫힌 표본 0) 머문 시간을 모르면 None — 판 줄이 「기준 안」을 붙이지 않는다
        b["over"] = dwell > base[lane] if lane and base.get(lane) is not None and dwell is not None else None
        (rows if lane else off).append(b)
    loops = stagelog.loop_counts(conn, t0)
    stages = []
    for k in COLS:
        rs = sorted((r for r in rows if r["lane"] == k), key=lambda r: (-(r["dwell"] or 0), r["id"]))
        stages.append({"k": k, "n": len(rs), "base": base.get(k), "base_txt": dur_round(base[k]) if base.get(k) is not None else "",
                       "over": sum(1 for r in rs if r["over"]), "loops": loop_words(k, loops.get(k)), "ids": [r["id"] for r in rs]})
    bn = None
    for s in stages:
        if s["k"] not in BN_COLS or not s["over"]:
            continue
        if bn is None or (s["over"], s["n"]) > (bn["over"], bn["n"]):
            bn = s
    for s in stages:
        s["bn"] = bn is not None and s["k"] == bn["k"]
    # 시작 전 칸은 상태로 센다 — 열림(띄우기 전)이면 기록된 단계가 무엇이든(다시 연 이슈의 쓸 수 있음·단계 모름 등) 여기 든다.
    # 단계로 거르면 그런 이슈가 어느 칸에도 서지 않는다(머지 전 리뷰 — 라이브 7건)
    not_yet = [r for r in issues if is_start(r[3], _tags(r[2]))]
    new = sum(1 for r in conn.execute("SELECT tags FROM issue_task WHERE created >= ?", (_iso(t0),))
              if not issuestage.no_stage(_tags(r[0])))
    top = axis_top(max([60] + [r["dwell"] for r in rows if r["dwell"] is not None]))
    plist = {k: [r["id"] for r in sorted(rows + off, key=lambda r: -(r["dwell"] or 0)) if r["prob"] == k] for k in PROBS}
    return {"now": _iso(now), "win_start": _iso(t0), "win_h": window_h, "base_days": base_days, "base_pct": base_pct,
            "head": dict(head, repos=sorted(repos.items(), key=lambda kv: (-kv[1], kv[0] == OTHER_REPO, kv[0]))),
            "start": {"n": len(not_yet), "new": new},
            "stages": stages, "bottleneck": bn["k"] if bn else None,
            "issues": {str(r["id"]): r for r in rows + off}, "off": [r["id"] for r in off], "probs": plist,
            "axis": {"lo": AXIS_LO, "hi": top, "ticks": [[v, w] for v, w in TICKS if v <= top]}}
