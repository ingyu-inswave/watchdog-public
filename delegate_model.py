"""맡길 거리(`/delegate`)의 모델(이슈 #1228, spec 1213 §3.1 판단 5·12, 시안 #1224 decisions 결정 1·2·11·12·19·40~49·63).

이 모듈이 정하는 것은 넷이다 — 모집단(다른 일에 묶이지 않은 대기 이슈), 세 묶음(바로 맡길 수 있음 / 사람이 먼저
정리할 것 / 그 밖), 머리 덩어리(제목 첫 「 — 」 앞이 같은 바로 행 셋 이상), 묶음 이슈(덩어리를 한 세션에 맡기는 새
이슈)의 내용과 걸기.

- 판정 ①: 분류 제안이 「내가」인 S 이슈는 「바로」가 아니라 「그 밖」이다(결정 63).
- 판정 ③: 상위 판이 끝난(done) 대기 이슈는 「묶이지 않음」이다(결정 11).
- 분류 제안(`owner_hint`)은 보이기만 하고, 가르기에는 `me` 하나만 본다 — 오제안이 묶음을 바꾸지 못하게.
"""
import collections
import datetime as dt
import re
import sqlite3

import driver
import flow
import now_model
import repo_pick
import repo_state
import repos
import sessionlist as sl
import steward
import tracker
import ui

HEAD_SEP = " — "            # 제목 머리 가름표(결정 2)
BUNDLE_MIN = 3              # 덩어리가 되는 최소 건수(결정 43)
PICK_MIN = 2                # 확인 줄에서 묶을 수 있는 최소 건수(결정 16)
TIDY_SHOW = 8               # 정리 묶음 처음 보이는 행 수(결정 20, 계획 D16)
BUNDLE_TAG = "묶음"         # 묶음 이슈 꼬리표(결정 45·46)
TAG_HUMAN = steward.TAG_HUMAN
HINT_NONE = "제안 없음"
BUNDLE_STEPS = ("고친 이슈는 `bin/issue-close` 로 하나씩 닫는다.",
                "할 일이 없는 이슈는 이유 한 줄과 함께 닫는다.",
                "다 끝나면 이 묶음 이슈를 닫는다.")
BUSY = ("stall", "run", "ask", "resv")  # 흐름 행 `now` 가 이 값이면 옛 「지금」 카드에 서던 행이다(계획 D6)

_PRIO_RANK = {"high": 0, "normal": 1}
_IDS_RE = re.compile(r"^- #(\d+)\b", re.M)


# ── 순수 함수(Task 1) ─────────────────────────────────────────────────────────

def tags_of(row):
    return [t for t in (row.get("tags") or "").split(",") if t]


def split_head(title):
    """`(머리, 나머지)` — 제목 첫 「 — 」 앞이 머리다. 머리나 나머지가 비면 머리 없음 `("", title)`."""
    title = title or ""
    head, sep, rest = title.partition(HEAD_SEP)
    if not sep or not head.strip() or not rest.strip():
        return "", title
    return head.strip(), rest.strip()


def age_days(created, today):
    """만든 날부터 오늘까지의 로컬 날짜 차(`tracker._now` 와 같은 시계). 읽지 못하면 None, 시계가 앞선 행은 0."""
    try:
        d = dt.date.fromisoformat((created or "")[:10])
    except ValueError:
        return None
    return max(0, (today - d).days)


def queue_key(row):
    """발사 큐 순서 — `tracker._QUEUE_ORDER`(우선순위 → 기한 있는 것·이른 기한 → 만든 시각 → id)와 같은 뜻.
    그쪽은 SQL 조각이라 파이썬 행 목록에 못 건다."""
    due = row.get("due")
    return (_PRIO_RANK.get(row.get("prio"), 2), due is None, due or "", row.get("created") or "", row.get("id") or 0)


def classify(row):
    """`"tidy" | "queue" | "ready" | "other"` — 결정 1·40·41·42·63. 확정 안 된 선행 제안(`proposed`, `split_population` 이 싣는다)이 있으면 어느
    묶음에 들 이슈든 「그 밖」이다(이슈 #20619) — 확정하면 그 선행이 끝날 때까지 기다릴 이슈라 바로 맡길 것으로 세우지 않는다."""
    if row.get("proposed"):
        return "other"
    if TAG_HUMAN in tags_of(row):
        return "tidy"
    if row.get("owner") == "claude":
        return "queue"
    if row.get("size") == "S" and row.get("owner") != "me" and row.get("owner_hint") != "me":
        return "ready"
    return "other"


def group_ready(rows):
    """바로 규칙 행 → `(chunks, singles)`. 머리가 같은 행이 `BUNDLE_MIN` 이상이면 덩어리. 덩어리는 큰 것 먼저(같으면
    첫 행의 큐 순서), 덩어리 안과 낱건은 큐 순서."""
    ordered = sorted(rows, key=queue_key)
    by_head = collections.OrderedDict()
    for r in ordered:
        head, _ = split_head(r.get("title"))
        if head:
            by_head.setdefault(head, []).append(r)
    chunks = [{"head": h, "rows": rs} for h, rs in by_head.items() if len(rs) >= BUNDLE_MIN]
    chunks.sort(key=lambda c: (-len(c["rows"]), queue_key(c["rows"][0])))
    taken = {r["id"] for c in chunks for r in c["rows"]}
    return chunks, [r for r in ordered if r["id"] not in taken]


def tidy_order(rows):
    """정리 묶음 순서(계획 D16) — 우선순위 높음 먼저, 그다음 만든 시각 늦은 순(같으면 id 큰 순)."""
    out = sorted(rows, key=lambda r: (r.get("created") or "", r.get("id") or 0), reverse=True)
    return sorted(out, key=lambda r: r.get("prio") != "high")


def hint_label(row):
    return tracker.hint_labels().get(row.get("owner_hint") or "", HINT_NONE)


def hint_summary(rows):
    """분류 제안 낱말별 수 — 많은 순(같으면 처음 나온 순), `"안 함 2 · 클로드 1"`."""
    counts = collections.Counter()
    first = {}
    for i, r in enumerate(rows):
        w = hint_label(r)
        counts[w] += 1
        first.setdefault(w, i)
    return " · ".join(f"{w} {n}" for w, n in sorted(counts.items(), key=lambda kv: (-kv[1], first[kv[0]])))


def repo_counts(rows):
    """저장소 이름별 건수 `[(이름, n)]` — 많은 순(같으면 처음 나온 순). 둘 이상이면 갈린 것이다(이슈 #20028 pan2 결정 79). 태그가 아니라
    풀린 저장소(`place` 가 단 값)로 센다 — 안 고른 것과 같은 저장소 태그가 섞여도 한 폴더다."""
    n, name = collections.Counter(), {}
    for r in rows:
        st = r["place"]
        n[st["key"]] += 1
        name[st["key"]] = place_name(st)
    return [(name[k], c) for k, c in n.most_common()]


def place_name(st):
    return st["repo"]["name"] if st["repo"] else st["key"] or repos.UNDECIDED


def bundle_fields(head, rows, repo=""):
    """묶음 이슈 내용 — `{"title", "body", "tags", "prio"}`(결정 45). 본문은 원래 이슈 줄 → 빈 줄 → 할 일 세 줄. 꼬리표는 모두에 붙은
    것만 남기되 `repo:` 는 `repo`(`bundle_repo`, 빈 글이면 「안 정함」)가 정한다."""
    lines = []
    for r in rows:
        h, rest = split_head(r.get("title"))
        lines.append(f"- #{r['id']} {rest if h == head else (r.get('title') or '')}")
    body = "\n".join(lines) + "\n\n" + "\n".join(BUNDLE_STEPS)
    common = None
    for r in rows:
        ts = set(tags_of(r))
        common = ts if common is None else common & ts
    first = tags_of(rows[0]) if rows else []
    keep = [t for t in first if t in (common or set()) and t != TAG_HUMAN and not t.startswith("wait:")
            and t != BUNDLE_TAG]
    prio = min((r.get("prio") or "normal" for r in rows),
               key=lambda p: {"high": 0, "normal": 1, "low": 2}.get(p, 1), default="normal")
    tags = repos.swap_tag(",".join(keep), repo)
    return {"title": f"{head} {len(rows)}건 묶음", "body": body, "tags": ",".join(([tags] if tags else []) + [BUNDLE_TAG]), "prio": prio}


def parse_bundle_ids(body):
    """묶음 본문의 원래 이슈 번호 — 줄 머리가 정확히 `- #<숫자>` 인 것만."""
    return [int(m) for m in _IDS_RE.findall(body or "")]


# ── 모집단·세션 경계·화면 재료(Task 2) ─────────────────────────────────────────

def delegable(issue, *, blockers=(), parent_open=False):
    """이 이슈가 맡길 거리 모집단에 들 수 있나 — `population` 이 쓴다. 열림 · 요청 아님 ·
    `wait:` 꼬리표 없음 · 묶음 이슈 아님 · 자동 수리 이슈 아님(`auto:repair`, 이슈 #20277 — 기계가 연 수리 일이라 그 잡 줄이 보인다) ·
    상위가 없거나 끝났음(`parent_open` 거짓) · 안 닫힌 선행 없음(`blockers` 빔). 보관·`busy`(옛 「지금」 갈래)는 목록·세션 상태를 아는 쪽의 몫이라 여기 없다."""
    tags = tags_of(issue)
    return (issue.get("state") == "open" and not issue.get("is_req") and BUNDLE_TAG not in tags
            and tracker.REPAIR_TAG not in tags and not any(t.startswith("wait:") for t in tags) and not parent_open and not blockers)


def population(conn, *, busy=frozenset(), archived=False):
    """다른 일에 묶이지 않은 대기 이슈(결정 11·12·13·46, 판정 ③) — 열림 · 보관 아님 · `wait:` 꼬리표 없음 · 묶음
    이슈 아님 · 조정 이슈 트리 아님(이슈 #20619) · 상위가 없거나 끝났음 · 안 닫힌 확정 선행 없음 · 옛 「지금」 카드 갈래에 안 듦(`busy`). 행마다 `age` 를 단다.

    `archived=True` 는 보관 절만 뒤집는다 — 보관 중이고 기한이 지나 돌아오면 이 화면에 설 이슈(끝 줄 「보관 중 N건」, D17)."""
    arch, day = tracker.archive_visible()
    if archived:
        arch = " AND archived_until IS NOT NULL AND archived_until>?"
    tree, targs = tracker.without_coord_clause(coords=True)      # 조정 이슈와 그 하위 이슈는 조정자가 원장으로 띄운다 — 여기서 맡기면 관문(`coord.launch_gate`)을 건너뛴다
    rows = [dict(r) for r in conn.execute("SELECT * FROM issue_task WHERE state='open' AND is_req=0" + arch + tree, (day, *targs))]
    rows = [r for r in rows if r["id"] not in busy and delegable(r)]
    pids = sorted({r["parent_id"] for r in rows if r.get("parent_id")})
    pstate = {}
    if pids:
        marks = ",".join("?" * len(pids))
        pstate = {x[0]: x[1] for x in conn.execute(f"SELECT id, state FROM issue_task WHERE id IN ({marks})", pids)}
    blockers = tracker.open_blockers_map(conn, [r["id"] for r in rows])
    rows = [r for r in rows if delegable(r, blockers=blockers.get(r["id"]),
                                         parent_open=bool(r.get("parent_id")) and pstate.get(r["parent_id"], "done") != "done")]
    today = dt.date.fromisoformat(tracker.today_str())     # 보관 절과 같은 시계
    for r in rows:
        r["age"] = age_days(r.get("created"), today)
    return rows


def open_proposed(conn, ids):
    """{이슈: [확정 안 된 선행 제안 가운데 안 끝난 것]} — 끝난 선행의 제안은 막을 것이 없어 뺀다."""
    got = tracker.proposed_deps_map(conn, ids)
    deps = sorted({d for ds in got.values() for d in ds})
    if not deps:
        return {}
    live = {x[0] for x in conn.execute(f"SELECT id FROM issue_task WHERE state<>'done' AND id IN ({','.join('?' * len(deps))})", deps)}
    return {i: keep for i, ds in got.items() if (keep := [d for d in ds if d in live])}


def split_population(conn, *, busy=frozenset()):
    """모집단을 네 갈래로 가른 것과 걷은 담당 직접 수 — `({"tidy", "queue", "ready", "other"}, direct_n)`. 화면(`build`)과 할 일 화면의
    「맡길 거리 n건」(`shown_ids`)이 같은 갈래를 센다. 행마다 확정 안 된 선행 제안을 `proposed` 로 단다."""
    import todos_model                  # 함수 안 — 끝 줄 글과 같은 잣대를 한 곳에 둔다
    rows = population(conn, busy=busy)
    asked = open_proposed(conn, [r["id"] for r in rows])
    parts, direct_n = {"tidy": [], "queue": [], "ready": [], "other": []}, 0
    for r in rows:
        r["proposed"] = asked.get(r["id"], [])
        kind = classify(r)
        if kind == "other" and todos_model.is_direct_row(r):
            direct_n += 1
            continue
        parts[kind].append(r)
    return parts, direct_n


def shown_ids(conn, *, now=None, viewer=None, now_of=None):
    """맡길 거리 화면에 지금 서는 이슈 번호 집합(이슈 #20619) — 할 일 화면의 수와 링크가 이 화면과 어긋나지 않게 세션 경계까지 같은
    길로 잰다. 세션 상태를 못 읽으면 그 경계 없이 센다(이 화면의 「모으는 중」과 같다). 흐름을 이미 모은 쪽은 그 경계(`now_model.now_of`)를
    `now_of` 로 건넨다 — 흐름 모으기는 부하가 높으면 1초 가까이 걸려 한 요청에 두 번 하지 않는다."""
    if now_of is None:
        try:
            now_of = session_state(conn, now=now, viewer=viewer)["now_of"]
        except Exception:  # noqa: BLE001 — 수 하나 때문에 부르는 화면의 묶음이 죽으면 안 된다
            now_of = {}
    parts, _n = split_population(conn, busy={i for i, k in now_of.items() if k in BUSY})
    return {r["id"] for rs in parts.values() for r in rs}


def place(conn, rows):
    """행마다 어느 저장소 폴더에서 뜨나(`repo_pick.resolve`)를 `place` 로 단다. 저장소 판정은 여기서 한 번 잰다 — 쪽마다 한 번 부른다.
    `place["to_team"]` 은 이 행이 든 묶음이 팀 이슈가 되나다 — 묶음은 `bundle_repo` 대로 판정 키를 그대로 다니 풀린 키가 팀 꼬리를 받는
    저장소인지만 본다(「안 정함」이면 묶음도 「안 정함」이라 팀 이슈가 아니다)."""
    judged = repo_state.judge_all(conn)
    split, by = driver.by_model(conn), {}           # 구동기가 모델로 갈리면 폴더 신뢰의 답이 이슈마다 다르다. 판정은 답마다 한 번만 잰다
    tails = repo_pick.team_tails(conn, judged)
    for r in rows:
        if split and (asks := driver.launches_claude(conn, r["id"])) not in by:
            by[asks] = repo_state.judge_all(conn, asks_trust=asks)
        st = repo_pick.resolve(conn, r, by[asks] if split else judged)
        r["place"] = {**st, "to_team": st["key"] in tails}


def session_state(conn, *, now=None, viewer=None):
    """세션 경계(결정 39, 계획 D6·D18) — `{"sess", "note", "now_of"}`. `now_of` 는 흐름 행의 `iid → now`(빈 값 빼고).
    세션 상태를 모르면(`sess != "ok"`) `now_of` 는 비어 아무것도 빼지 않는다. `now_model.build` 앞머리와 같은 꼴."""
    got = flow.collect(conn, now=now, viewer=viewer, include_doing=True, branches=False)
    notes, stale = got.pop("notes"), got.pop("stale")
    sess = sl.list_state(stale)
    note = ("" if sess == "pending" else (stale or "")) + "".join(ui.alert(*x) for x in notes or ())
    return {"sess": sess, "note": note, "now_of": now_model.now_of(flow.rows(**got)) if sess == "ok" else {}}


def running_bundles(conn, now_of, sess):
    """도는 묶음 이슈 줄(결정 47, 계획 D15) — `[{"id", "title", "kind", "left", "at"}]`. `kind` 는 세션 상태를 모르면
    `pending`, 흐름 행이 `run`·`stall` 이면 그대로, 그 밖은 `wait`(묶음 대기). id 오름차순."""
    arch, day = tracker.archive_visible()
    out = []
    for r in conn.execute("SELECT id, title, tags FROM issue_task WHERE state<>'done'" + arch + " ORDER BY id", (day,)):
        if BUNDLE_TAG not in tags_of(dict(r)):
            continue
        bid = r["id"]
        left = sum(1 for d in tracker.dependents_of(conn, bid) if d["state"] != "done")
        k = now_of.get(bid)
        kind = "pending" if sess != "ok" else (k if k in ("run", "stall") else "wait")
        out.append({"id": bid, "title": r["title"] or "", "kind": kind, "left": left,
                    "at": now_model.last_sessions(conn, [bid]).get(bid, "")})
    return out


def build(conn, *, now=None, viewer=None):
    """화면 재료 — `queue`·`chunks`·`singles`·`tidy`·`other`·`bundles`·`counts`·`queue_n`·`active_n`·
    `archived_n`·`sess`·`note`·`at`.

    「그 밖」에서 담당 직접(`todos_model.is_direct_row` — `owner == "me"` 이고 기술지원·조수 아님) 행은 이슈 목록 몫이라 걷고
    `counts["direct"]` 로 센다(#20152 판 1). `counts["total"]` 은 걷은 뒤 세 묶음의 합이다(`direct` 는 안 든다)."""
    st = session_state(conn, now=now, viewer=viewer)
    busy = {i for i, k in st["now_of"].items() if k in BUSY}
    parts, direct_n = split_population(conn, busy=busy)
    chunks, singles = group_ready(parts["ready"])
    queue = sorted(parts["queue"], key=queue_key)
    ready_n = len(queue) + len(parts["ready"])
    counts = {"ready": ready_n, "tidy": len(parts["tidy"]), "other": len(parts["other"])}
    counts["total"] = sum(counts.values())
    counts["direct"] = direct_n
    archived_n = len(population(conn, busy=busy, archived=True))
    return {"queue": queue, "chunks": chunks, "singles": singles, "tidy": tidy_order(parts["tidy"]),
            "other": sorted(parts["other"], key=queue_key),
            "bundles": running_bundles(conn, st["now_of"], st["sess"]), "counts": counts,
            "queue_n": len(tracker.claude_queue(conn)), "active_n": tracker.claude_active_count(conn),
            "archived_n": archived_n,
            "sess": st["sess"], "note": st["note"], "at": now or dt.datetime.now()}


# ── 묶음 쓰기(Task 3) ─────────────────────────────────────────────────────────

def bundle_repo(conn, rows):
    """묶음 이슈에 달 `repo:` 키 — 원래 이슈들이 풀리는 저장소의 판정 키 그대로다(갈리지 않은 묶음만 온다). 「안 정함」(빈 키)이면 빈
    글(묶음도 「안 정함」)이다. 묶음 이슈는 프로젝트에 안 묶여 프로젝트 기본을 물려받지 못하므로 그때도 단다."""
    return repos.repo_key_for(conn, rows[0]["id"])


def create_bundle_idea(conn, head, rows):
    """묶음 조각 하나를 만든다(인박스 묶음 발사와 같은 순서의 첫 단계, 결정 44·45). 담당 `claude` 는 여기서 준다 —
    조각은 `issue_task` 뷰 밖이라 발사 큐에 안 들고, 크기는 승격이 M 으로 채운다(계획 D3). 실패면 None."""
    f = bundle_fields(head, rows, bundle_repo(conn, rows))
    # 출처(이슈 #619 A2) — 사람이 맡길 거리에서 누른 묶음이다. 담당 `claude` 게이트는 요청 출처(`src_kind_now`)가 연다
    return tracker.create(conn, f["title"], body=f["body"], kind="idea", tags=f["tags"], prio=f["prio"],
                          owner="claude", src=("web", "맡길 거리 묶음"))


def promote_first(conn, bid):
    """팀 조건 묶음 조각이면 **띄우기 전에** 승격하고 팀으로 올린다(이슈 #2294 판 C 3.6) → 띄울 번호(새 팀 번호, 서버에
    못 닿으면 옛 번호 — `team_pending` 줄이 남아 세션이 끝난 뒤 스레드가 올린다 — 사람이 화면에서 확인하면 그 전에도 올라간다, 이슈 #20080). 팀 조건이 아니거나 합류하지 않았으면
    None 이고 아무것도 안 바꾼다(지금 순서 — 띄운 뒤 `attach_bundle` 이 승격한다).

    띄운 뒤에 승격하면 `tracker.promote` 가 깨운 스레드의 자동 올리기가 등록부에 아직 없는 묶음 세션 밑에서 옛 번호를
    봉하고, 원래 이슈가 기다리는 옛 번호가 닫힌 것으로 읽힌다. 그래서 팀 조건이면 순서를 뒤집는다 — 승격은 되돌릴 수
    없으므로(서버에 이미 있다) 발사가 실패해도 묶음은 이슈로 남고, 부르는 쪽이 그 번호에 묶음을 건다(`promoted=True`)."""
    ts = tracker._teamsync(conn)
    row = tracker.get(conn, bid)
    if ts is None or row is None or row.get("kind") != "idea":
        return None
    pids = [r[0] for r in conn.execute("SELECT project_id FROM issue_project WHERE issue_id=?", (bid,))]
    if not ts.judge(conn, row.get("tags") or "", pids, row.get("parent_id"), kind="normal"):
        return None
    if not tracker.promote(conn, bid):
        return None
    import teampromote  # 합류한 길에서만
    return teampromote.promote_now(conn, bid) or bid


def attach_bundle(conn, bid, ids, *, promoted=False):
    """발사가 뜬 뒤(`loc`) 묶음을 건다 — 승격 → 원래 이슈가 묶음을 선행으로 기다림(한 트랜잭션) → 원래 이슈 로그.
    성공 None, 거절은 사유 글. `sqlite3.Error` 는 승격·선행에서 그대로 올라간다(부르는 쪽이 정직한 문구로 접는다).
    `promoted` 면 띄우기 전에 이미 승격했다(`promote_first`, `bid` 는 띄운 번호) — 승격을 건너뛴다."""
    if not promoted and not tracker.promote(conn, bid):
        return "묶음 조각이 아니다"
    reason = tracker.add_deps(conn, ids, bid)
    if reason is not None:
        return reason
    for i in ids:
        try:
            tracker.add_log(conn, i, f"[맡길 거리] 묶음 #{bid} 에 묶였다 — 그 세션이 고치고 닫는다")
        except sqlite3.Error:
            pass                         # 로그는 흔적이다 — 선행이 이미 걸렸다
    return None
