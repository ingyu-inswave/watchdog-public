"""recent — 처리 사건의 정본과 공용 도우미. 화면 `/recent` 는 #2348 판 2 로
걷혔고 옛 주소는 만든 순 「처리된 순」으로 302 한다(이슈 #477 4항 → #2348 판 2).

**무엇을 "처리" 로 세는가**(그 선택이 이 화면의 전부라 여기 적어 둔다). 기준은
하나다 — *일이 앞으로 가서 결과가 남은 사건*만 센다.

  · `close`  — 이슈가 닫혔다. 개인 트래커에서 "처리됐다" 의 정의 그 자체다.
  · `report` — 세션이 결과 리포트를 냈다. 이슈가 아직 열려 있어도 **산출물이
               하나 착지**했으므로 처리다(옛 오늘 화면의 「최근 끝남」도 이 둘이었다).
  · 머지 완료 — `merge_request.state='merged'`. 이 저장소에서 일이 **실제로
               착지하는 지점**이라 빼면 목록이 절반만 말한다(라이브 실측: 7일
               창 381건 중 110건이 머지다). 세 번째 갈래로 두는 이유는 얘가
               `session_event` 가 아니라 머지 큐 표에 살기 때문이다 — 두 출처를
               `_rows()` 가 같은 모양으로 펴서 시각으로 한 줄로 세운다.

**안 세는 것과 그 이유**(빼먹은 게 아니라 고른 것이다):

  · `launch`·`auto_launch`·`attach` — 세션 **시작**이다. 시작을 섞으면 이 화면은
    "처리된 목록" 이 아니라 `/sessions` 타임라인(`console.render_feed_card`)의
    사본이 된다. 그건 이미 있다.
  · `cleanup` — 끝난 **세션 프로세스**를 치운 기록이지 일이 끝난 기록이 아니다.
    `issue_id` 도 없어(detail 에 bg id 목록만) 행이 가리킬 대상 자체가 없다.
  · `decision_warn`·`decision_remind` — 미응답 결정 독촉이다. 처리의 **반대**
    신호라, 여기 실으면 "안 된 일" 이 "된 일" 목록에 선다.
  · `reopen`·`decision_reopen` — 닫은 것을 되연 것이다. 처리의 취소지 처리가
    아니다(되돌림을 보는 자리는 `/decisions?f=revert` 와 이슈 상세 로그다).
  · `state='failed'`·`'canceled'` 머지 — 착지하지 않았다. 실패한 머지는
    `/merge` 가 카드로 보여 주고 거기서 다시 돌린다.
  · `batch_run`(배치 실행 이력) — 사람이 처리한 일이 아니라 **기계가 주기로
    도는 것**이다. 라이브 221행 대부분이 성공 로그라 목록을 기계 소음으로
    덮고, 이력을 볼 자리는 `/batch` 가 이미 갖고 있다.

**삭제된 이슈는 링크를 안 건다** — 이벤트·머지 행은 감사 기록이라 이슈가
지워져도 남는다(`tracker.events` 계약). 감아 두면 눌러서 404 를 만난다(오늘
화면 `render_sessions_fragment`·`/sessions` 타임라인과 **같은 규칙**).
"""
import datetime as _dt

import config
import merge_worker
import tracker
import ui

# 기간 칩 — (쿼리값, 라벨, 일수). 24시간은 옛 오늘 화면 절과 같은 창이었고,
# 7일이 기본이다: 이 화면이 생긴 이유가 "24시간은 너무 짧다" 라서 기본까지
# 24시간이면 화면을 새로 만든 값이 없다.
PERIODS = (("1", "24시간", 1), ("7", "7일", 7), ("30", "30일", 30))
DEFAULT_PERIOD = "7"

# `_rows` 한 번에 읽는 행 상한. 30일 창이 라이브에서 1,118건이라 상한 없이
# 그리면 폰에서 화면이 수만 px 가 된다.
MAX_N = 500

# `session_event` 에서 긁는 종류. 머지는 다른 표라 여기 없다(머리말 참조).
EVENT_KINDS = ("close", "report")


def parse_period(raw):
    """`?p=` → 칩 값. 형식 밖은 기본으로 접는다(옛 링크가 에러가 되면 안 된다)."""
    v = (raw or "").strip()
    return v if v in {p for p, _l, _d in PERIODS} else DEFAULT_PERIOD


def period_days(p):
    return dict((v, d) for v, _l, d in PERIODS)[parse_period(p)]


def period_label(p):
    return dict((v, l) for v, l, _d in PERIODS)[parse_period(p)]


def since_iso(days, now=None):
    """창의 시작 시각. `session_event.at`·`merge_request.updated` 가 둘 다
    `%Y-%m-%dT%H:%M:%S`(tracker._now) 라 문자열 비교로 곧장 갈린다."""
    now = now or _dt.datetime.now()
    return (now - _dt.timedelta(days=days)).strftime("%Y-%m-%dT%H:%M:%S")


def _repo_label(key):
    """저장소 키 → 사람이 읽을 이름. 등록 밖 키는 **키를 그대로** 낸다 —
    `config.merge_repo` 는 모르는 키에 None 을 주는데(fail-closed), 여기서
    그걸 빈 칸으로 접으면 옛 행이 어느 저장소인지 모르는 채 선다."""
    spec = config.merge_repo(key)
    return (spec or {}).get("label") or key or "?"


def _rows(conn, since, limit):
    """두 출처를 한 모양으로 펴서 **최신이 위**로 `limit` 개. 각 행은
    `{at, kind, issue_id, detail, seq}` — `seq` 는 같은 초에 찍힌 행들의
    tiebreak(출처 안에서 원래 순서를 지킨다).

    비용: 이벤트는 SQL 이 창·종류·상한을 다 거르고(라이브 0.9ms), 머지는
    `merge_reqs` 가 표를 통째로 준다(라이브 314행 1.7ms) — 파이썬에서 창을
    거른다. 머지 행 수가 자릿수로 커지면 그때 tracker 에 창 인자를 더해라.

    **이벤트 상한은 `at` 이 아니라 `id` 로 걸린다** — `tracker.events` 가
    `ORDER BY id DESC LIMIT ?` 다. `session_event` 는 append-only 라(`_event`
    가 `_now()` 만 찍는다) 라이브에선 id 순서가 곧 시각 순서이고, 그래서 창
    안에서 id 가 가장 큰 n+1 개 = 가장 최근 n+1 개다. 뒤늦게 옛 시각을 백필하는
    쓰기 경로가 생기면 이 전제가 깨진다 — 그때는 `tracker` 쪽에 `at` 정렬을
    더해라(그물: `tests/test_recent.py` 의 `_event` 주석이 같은 계약을 적는다).

    **머지 쪽을 중간에 끊지 마라.** `merge_reqs` 는 `id DESC`(등록 순)인데
    이 화면이 세우는 축은 `updated`(머지된 시각)다 — 큐에 몇 주 앉아 있다
    오늘 머지된 행은 id 가 낮아 iteration 끝에 나온다. 앞에서 상한을 걸어
    끊으면 **가장 최근 머지가 통째로 빠진다**.

    **`close` 행은 `end_kind`·`verdict` 두 키를 더 갖는다**(이슈 #703
    Task 7 — 끝난 것이 목록에서 읽힌다, spec §9.1). 이슈가 어떻게
    끝났고 세션이 뭐라고 판정했는지가 리포트를 열지 않고도 훑여야
    이 판이 노린 "클로드가 어디까지 했는지 받아들이는 시간"이 준다.
    브리프 원안은 이 자리를 LEFT JOIN 으로 적었지만 `_rows` 는 SQL
    질의가 아니라 두 파이썬 출처(`tracker.events`·`tracker.merge_reqs`)를
    합치는 자리라 JOIN 할 질의 자체가 없다(컨트롤러 R5). 대신 최종
    `limit` 개로 자른 **뒤** `close` 행의 issue_id 만 모아 일괄 조회
    둘(`tracker.issue_meta_map`·`tracker.latest_verdicts_map`)로 채운다 —
    행 수와 무관하게 쿼리가 늘 2개 추가다. `report`·`merge` 행과, 같은
    이슈를 가리키더라도 `close` 가 아닌 행에는 이 두 키를 안 붙인다(그
    값은 "이슈가 어떻게 닫혔나"이지 "이 사건이 뭐였나"가 아니다) — 읽는 쪽은
    `r.get(...)` 으로 읽어라."""
    out = []
    for i, e in enumerate(tracker.events(conn, limit=limit,
                                         kinds=EVENT_KINDS, since=since)):
        out.append({"at": e["at"], "kind": e["kind"], "issue_id": e["issue_id"],
                    "detail": e["detail"] or "", "seq": -i})
    for i, m in enumerate(tracker.merge_reqs(conn, state="merged")):
        if (m["updated"] or "") < since:
            continue
        out.append({"at": m["updated"], "kind": "merge",
                    "issue_id": m["issue_id"],
                    "detail": f'{_repo_label(m["repo"])} · {m["branch"]}',
                    "seq": -i})
    out.sort(key=lambda r: (r["at"], r["seq"]), reverse=True)
    out = out[:limit]
    close_ids = {r["issue_id"] for r in out
                if r["kind"] == "close" and r["issue_id"] is not None}
    meta = tracker.issue_meta_map(conn, close_ids)
    verdicts = tracker.latest_verdicts_map(conn, close_ids)
    for r in out:
        if r["kind"] == "close" and r["issue_id"] in meta:
            r["end_kind"] = meta[r["issue_id"]]["end_kind"]
            r["verdict"] = verdicts.get(r["issue_id"], "")
    return out


def _titles(conn, rows):
    """{issue_id: 제목} — **없는 id 는 안 담는다**(= 삭제됨). `tracker.
    issue_meta_map` 을 한 번만 불러 얻는다 — 조각 `kind='idea'` 도 잡는다는
    점에서 `issue_task` 뷰보다 `issue` 표를 직접 보는 이 함수가 맞다(조각이
    닫혔다고 해서 "삭제됨" 으로 적으면 거짓말이다, 그 함수 docstring 참고).
    옛 오늘 화면 관제 카드가 쓰던 경로와 같다.

    **예전엔 id 마다 `tracker.get` 을 불러 N+1 이었다** — `_rows` 에
    `end_kind` 를 채우다(이슈 #703 Task 7, 컨트롤러 R5) 같은 모양의 배치
    쿼리를 이미 만드는 김이라, 이 함수의 옛 결함도 공짜로 같이 고쳤다."""
    ids = {r["issue_id"] for r in rows if r["issue_id"] is not None}
    return {iid: meta["title"]
            for iid, meta in tracker.issue_meta_map(conn, ids).items()}


def _name(iid, titles):
    """이슈 이름 한 조각. 제목이 없으면(삭제됨) **앵커를 만들지 않는다**."""
    if iid is None:
        return "(이슈 없음)"
    if iid in titles:
        return (f'<a href="{ui.base()}/issues/{iid}">#{iid} '
                f'{ui.esc(titles[iid])}</a>')
    return f"#{iid}(삭제됨)"


# 「지금」 오늘 끝남(#2349 Task 3, 문항 18~21) — 갈래 낱말 차례는 닫힘 · 머지 · 리포트다.
TODAY_KINDS = ("close", "merge", "report")


def today_since(now=None):
    """관제소 머신 시각 오늘 00:00 — `_rows` 창 시작(`%Y-%m-%dT%H:%M:%S`)."""
    now = now or _dt.datetime.now()
    return now.strftime("%Y-%m-%dT00:00:00")


def _at(s):
    try:
        return _dt.datetime.strptime((s or "")[:19], "%Y-%m-%dT%H:%M:%S")
    except ValueError:
        return None


def today_done(rows, *, window_s=60, limit=12):
    """[`_rows` 행(최신이 위)] → [이슈마다 한 묶음 `{"issue_id", "at", "kinds", "last"}`] 최신이 위로 `limit` 개.

    `at`·`last` 는 그 이슈의 가장 늦은 사건의 시각·갈래다. `kinds` 는 그 사건과 `window_s` 초 안에 겹친 같은 이슈 사건의
    갈래를 `TODAY_KINDS` 차례로 담는다 — 닫고 곧 머지된 일은 한 줄 「닫힘 · 머지」, 아침 리포트와 저녁 닫힘은 저녁
    것만 선다. 이슈 없는 행은 뺀다(가리킬 이슈가 없다)."""
    groups, out = {}, []
    for r in rows:
        iid = r.get("issue_id")
        if iid is None:
            continue
        g = groups.get(iid)
        if g is None:
            if len(out) >= limit:
                continue
            g = {"issue_id": iid, "at": r["at"], "kinds": [], "last": r["kind"], "_t": _at(r["at"])}
            groups[iid] = g
            out.append(g)
        if r["at"] == g["at"]:
            near = True
        else:
            t = _at(r["at"])
            near = g["_t"] is not None and t is not None and (g["_t"] - t).total_seconds() <= window_s
        if near and r["kind"] not in g["kinds"]:
            g["kinds"].append(r["kind"])
    for g in out:
        g.pop("_t", None)
        g["kinds"].sort(key=lambda k: TODAY_KINDS.index(k) if k in TODAY_KINDS else len(TODAY_KINDS))
    return out


def today_counts(rows):
    """오늘 끝남 머리 수 — 접기 **전** 사건 수 `{"close", "merge", "report"}`(문항 21). 이슈 없는 행도 센다."""
    out = {k: 0 for k in TODAY_KINDS}
    for r in rows:
        if r.get("kind") in out:
            out[r["kind"]] += 1
    return out


# ── 공용 도우미 ─────────────────────────────────────────────────────────────
# `now_model`·`todos` 가 `recent.` 로 부른다(신호 띠·머지 큐 정지).

def merge_signal(conn):
    """(대기 건수, 정지된 저장소 이름들) — 머지 큐 신호.

    정지(halt)는 건수보다 중요하다. 큐가 서 있으면 등록은 성공하는데 아무것도
    안 밀려서, 세션은 인계했다고 믿고 사람은 머지됐다고 믿는다(그 침묵이
    `_halt_card` 가 /merge 위에 배너를 세우는 이유다). 여기선 한 칸뿐이라
    **정지가 건수를 이긴다**.

    큐 밖 레지스트리까지 훑는 것은 `merge_queue.render_page` 와 같은 이유다 —
    행이 하나도 없는 저장소가 정지해 있을 수 있고, 그 정지는 다음 등록을
    조용히 세운다."""
    waiting = (len(tracker.merge_reqs(conn, "approved"))
               + len(tracker.merge_reqs(conn, "running")))
    halted = []
    for key in config.MERGE_REPOS:
        if tracker.setting_get(conn, merge_worker.halt_key(key), ""):
            spec = config.merge_repo(key)
            halted.append(spec["label"] if spec else key)
    return waiting, halted
