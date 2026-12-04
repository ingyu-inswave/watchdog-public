"""recent — `/recent` 「최근 처리」(이슈 #477 4항).

오늘 화면 관제 카드의 「최근 끝남」은 `24시간·8건` 하드코딩이라 사용자 말
그대로 "목록이 너무 짧다" 였다(라이브 실측 2026-09-12: 24시간 창에 처리 18건이
있는데 화면엔 8건만 섰다). 이 화면은 그 절을 **기간 칩 + 상한 페이징**으로
펼친 전용 자리다 — 오늘 화면의 절은 요약으로 남고 여기가 전체다.

**무엇을 "처리" 로 세는가**(그 선택이 이 화면의 전부라 여기 적어 둔다). 기준은
하나다 — *일이 앞으로 가서 결과가 남은 사건*만 센다.

  · `close`  — 이슈가 닫혔다. 개인 트래커에서 "처리됐다" 의 정의 그 자체다.
  · `report` — 세션이 결과 리포트를 냈다. 이슈가 아직 열려 있어도 **산출물이
               하나 착지**했으므로 처리다(오늘 화면의 「최근 끝남」도 이 둘이다).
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

**칩을 본문 첫 요소로 두지 마라** — 폰(≤1023px·pointer:coarse)에서 걷히는
선택자가 `body > .top + .chips` 하나라, 서브탭 없는 화면의 본문이 `.chips` 로
시작하면 그 필터 띠가 서브탭으로 오인돼 통째로 사라진다(`ui.CSS` 주석,
`/decisions?chrome=0` 실측). 그래서 기간 칩은 **머리 카드 안**에 산다.
"""
import datetime as _dt

import config
import merge_queue
import merge_worker
import sessionlist
import tracker
import ui

# 기간 칩 — (쿼리값, 라벨, 일수). 24시간은 오늘 화면 절과 같은 창이고,
# 7일이 기본이다: 이 화면이 생긴 이유가 "24시간은 너무 짧다" 라서 기본까지
# 24시간이면 화면을 새로 만든 값이 없다.
PERIODS = (("1", "24시간", 1), ("7", "7일", 7), ("30", "30일", 30))
DEFAULT_PERIOD = "7"

# 한 번에 그리는 행 수. `/notifications` 가 세운 **상한 페이징** 관례를 그대로
# 쓴다(offset 이 아니라 상한이다 — 새 행이 위로 끼어들어도 "다음 50" 이 같은
# 행을 두 번 보이거나 건너뛰지 않는다). 30일 창이 라이브에서 1,118건이라
# 상한 없이 그리면 폰에서 화면이 수만 px 가 된다.
PAGE = 50
MAX_N = 500

# 종류 → (MSR ligature, 사람 말). 이름은 `assets/msr-icons.txt` 보유분만 —
# 없는 이름은 글자 그대로 노출된다(이슈 #34).
_KIND = {"close": ("check_circle", "닫힘"),
         "report": ("description", "리포트"),
         "merge": ("account_tree", "머지")}

# `session_event` 에서 긁는 종류. 머지는 다른 표라 여기 없다(머리말 참조).
EVENT_KINDS = ("close", "report")


def parse_period(raw):
    """`?p=` → 칩 값. 형식 밖은 기본으로 접는다(옛 링크가 에러가 되면 안 된다)."""
    v = (raw or "").strip()
    return v if v in {p for p, _l, _d in PERIODS} else DEFAULT_PERIOD


def parse_n(raw):
    """`?n=` → 행 상한. 비정수·0 이하는 PAGE, 위는 MAX_N 에서 자른다
    (`notifications.parse_n` 과 같은 계약 — 상한이지 offset 이 아니다)."""
    try:
        n = int(raw or "")
    except ValueError:
        return PAGE
    return PAGE if n <= 0 else min(n, MAX_N)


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
    값은 "이슈가 어떻게 닫혔나"이지 "이 사건이 뭐였나"가 아니다) —
    `_row_html` 은 `r.get(...)` 이라 키가 없어도 무해하다."""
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
    오늘 화면 관제 카드와 같은 경로다.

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


def _row_html(r, titles):
    # 폴백 라벨은 **DB 값**이다(`_KIND` 에 없는 종류). 지금은 `EVENT_KINDS`
    # 화이트리스트가 막아 도달하지 않지만, 그 목록이 넓어지는 날 escape 없는
    # 자리가 남아 있으면 안 된다.
    ic, label = _KIND.get(r["kind"], ("check_circle", ui.esc(r["kind"])))
    detail = f' · {ui.esc(r["detail"])}' if r["detail"] else ""
    # 종료 유형 칩 + 판정 문장(이슈 #703 Task 7) — 리포트를 열지 않고
    # 훑는다. `r.get(...)` 을 쓴다: `_rows` 가 close 행에만 이 키들을
    # 붙이므로(위 그 함수 docstring), report·merge 행과 옛 호출자가
    # 넘기는 키 없는 행 모두 이 자리를 조용히 건너뛰어야 한다(`issue_rows`
    # 의 `owner_badge` 가 같은 이유로 `r.get` 을 쓴다).
    end = (f' · {ui.pill("ok" if r.get("end_kind") == "완료" else "warn", r["end_kind"])}'
           if r.get("end_kind") else "")
    verdict = (f'<div class="row-note">{ui.esc(r["verdict"])}</div>'
               if r.get("verdict") else "")
    return (f'<div class="row"><div class="row-main">'
            f'<div class="row-name">{ui.icon(ic)} {label} · '
            f'{_name(r["issue_id"], titles)}</div>'
            f'<div class="row-detail">{ui.ts(r["at"])}{detail}{end}</div>'
            f'{verdict}'
            f'</div></div>')


def fold_by_issue(rows):
    """[행] → [묶음] — **이슈 하나가 한 줄**. 순서는 그 이슈의 가장 최근 활동 순.

    `_rows` 는 사건 하나를 한 행으로 준다. `/recent` 는 그 단위가 맞다(그게 이
    화면의 전부다). 오늘 화면 카드는 다섯 줄뿐이라 같은 단위로는 한 이슈가
    카드를 통째로 먹는다 — 라이브 실측 2026-09-14: 다섯 줄을 이슈 **둘**이
    먹었다(#555 가 두 줄, #550 이 세 줄). 닫힘·머지·리포트가 각각 제 행이라서다.

    묶음은 `{issue_id, at, kinds, detail, seq}` 다. `at`·`detail`·`seq` 는 그
    이슈의 **가장 최근 행** 것이고(입력이 이미 최신순이라 처음 만난 행이 그것),
    `kinds` 는 있었던 갈래를 `_KIND` 선언 순(닫힘·리포트·머지)으로 중복 없이
    담는다 — 줄마다 같은 자리에 같은 낱말이 서야 다섯 줄이 눈으로 비교된다.

    **이슈 없는 행은 접지 않는다.** `issue_id` 가 None 인 행을 한 키로 묶으면
    서로 무관한 N 건이 조용히 한 줄이 된다 — 오늘 화면 「최근 끝남」이 빈
    `bg_id` 를 키로 써서 낸 적 있는 사고 그대로다(`today.
    render_sessions_fragment` 재리뷰 Imp 3). 그래서 None 은 행마다 제 묶음이다.

    **세는 단위를 바꾸는 것이지 무엇을 세는지를 바꾸는 게 아니다.** 무엇이
    '처리' 인가는 이 파일 머리말이 정했고 `_rows` 가 그대로 판다. 일별 막대
    (`tracker.closed_daily`)는 접기 **전** 행을 세므로 두 수가 다른 것이
    정상이다 — 화면이 그 단위를 글자로 밝혀야 5 와 53 이 같은 종류의 수로
    읽히지 않는다."""
    order = list(_KIND)
    groups = {}
    out = []
    for r in rows:
        iid = r["issue_id"]
        g = groups.get(iid) if iid is not None else None
        if g is None:
            g = {"issue_id": iid, "at": r["at"], "detail": r["detail"],
                 "seq": r["seq"], "kinds": []}
            if iid is not None:
                groups[iid] = g
            out.append(g)
        if r["kind"] not in g["kinds"]:
            g["kinds"].append(r["kind"])
    for g in out:
        g["kinds"].sort(key=lambda k: order.index(k) if k in order else len(order))
    return out


# 「지금」 오늘 끝남(#2349 Task 3, 문항 18~21) — 갈래 낱말 차례는 닫힘 · 머지 · 리포트다(`fold_by_issue` 의 `_KIND`
# 선언 순과 다르다 — 그 함수는 `/recent`·오늘 화면이 쓴다).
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
    것만 선다. 이슈 없는 행은 뺀다(가리킬 이슈가 없다). `fold_by_issue` 는 창 없이 다 합쳐 쓰지 않는다."""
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


def folded_row_html(g, titles):
    """묶음 한 줄 — 이슈 이름 + 그 이슈에 있었던 갈래들.

    `_row_html` 과 **같은 부품**을 쓴다(`_KIND`·`_name`·`ui.ts`). 갈래 이름이나
    삭제된 이슈 표기를 여기서 다시 적으면 같은 사실을 두 화면이 다르게 적는다.

    갈래를 지우면 접힌 줄은 "이 이슈에 뭔가 있었다" 까지만 말하게 된다 — 접기가
    가리는 정보를 되돌려 주는 게 이 자리의 일이다."""
    acts = " · ".join(
        f'{ui.icon(_KIND[k][0])} {_KIND[k][1]}' if k in _KIND else ui.esc(k)
        for k in g["kinds"])
    detail = f' · {ui.esc(g["detail"])}' if g["detail"] else ""
    return (f'<div class="row"><div class="row-main">'
            f'<div class="row-name">{_name(g["issue_id"], titles)}</div>'
            f'<div class="row-detail">{acts} · {ui.ts(g["at"])}{detail}'
            f'</div></div></div>')


def _chips(p):
    out = "".join(
        f'<a class="chip{" on" if p == v else ""}" '
        f'href="{ui.base()}/recent?p={v}">{ui.esc(label)}</a>'
        for v, label, _d in PERIODS)
    return f'<div class="chips" data-tabs>{out}</div>'   # 본문 ← → 로 기간 전환(#1179)


def _more_link(p, n):
    """더 볼 것이 있을 때의 꼬리. **상한에 닿으면 버튼이 아니라 말이다**
    (독립 리뷰 I2).

    `parse_n` 이 `MAX_N` 에서 자르므로 `n >= MAX_N` 이면 다음 링크도 같은
    500 행을 낸다 — 눌러도 화면이 한 줄도 안 바뀌고 아무 말도 없다. 이 화면이
    생긴 이유가 "목록이 너무 짧다" 인데 똑같은 조용한 절단이 상한 자리에
    재현되는 꼴이라, 여기서는 기간을 좁히라고 말한다."""
    if n >= MAX_N:
        return (f'<p class="meta">{ui.icon("more_horiz")} 상한 {MAX_N}건까지만 '
                '그린다 — 더 보려면 기간 칩을 좁혀라.</p>')
    return ('<div class="btns"><a class="btn ghost wide" '
            f'href="{ui.base()}/recent?p={p}&amp;n={min(n + PAGE, MAX_N)}">'
            f'{ui.icon("more_horiz")} 더 보기(다음 {PAGE})</a></div>')


def render_page(q, lead=""):
    """`/recent` 한 장. `q` 는 `urllib.parse.parse_qs` 결과.

    `lead` 는 목록 카드 **위에** 얹을 HTML 이다 — 라우트가 `now_card`
    (「지금 진행」, 이슈 #770)를 넘긴다. 같은 모듈인데도 여기서 직접 부르지 않고
    인자로 받는 이유는 세션 목록이 콘솔 프로세스 상태(`console._agents_or_none`
    의 조회 캐시)라서다 — 그 (행, 사유)를 아는 것은 라우트다."""
    p = parse_period((q.get("p") or [""])[0])
    n = parse_n((q.get("n") or [""])[0])
    conn = tracker.connect()
    try:
        # n+1 로 읽어 "더 있나" 를 안다 — COUNT 를 한 번 더 도는 것보다 싸다.
        rows = _rows(conn, since_iso(period_days(p)), n + 1)
        more = len(rows) > n
        rows = rows[:n]
        titles = _titles(conn, rows)
    finally:
        conn.close()
    inner = (f'<div class="rows">'
             + "".join(_row_html(r, titles) for r in rows) + "</div>"
             if rows else ui.empty(f"{period_label(p)} 안에 처리된 것이 없다"))
    # 상한에 걸렸으면 `50+` 다 — 그냥 `50` 이면 "그 창에 50건뿐" 이라는
    # 거짓말이 되고, 이 화면이 생긴 이유가 정확히 그 거짓말이었다.
    count = f"{len(rows)}+" if more else str(len(rows))
    body = lead + (f'<div class="card"><div class="card-head">'
            f'<span class="card-title">{ui.icon("check_circle")} 최근 처리'
            f'</span>{ui.pill("idle", count)}</div>'
            f'<p class="meta">닫힘 · 리포트 · 머지 완료 — 최근 '
            f'{ui.esc(period_label(p))}</p>'
            + _chips(p) + inner + "</div>")
    if more:
        body += _more_link(p, n)
    # 제목은 보이는 것을 말한다 — 진행 카드가 얹힌 화면만 「진행·최근 처리」다.
    # 머리 부제 「최근 N일」은 걷었다(이슈 #2308 판단 1·2) — 최근 처리 카드의 설명 줄과 기간 칩이 같은 기간을 이미 말한다.
    return ui.page("진행·최근 처리" if lead else "최근 처리", body, active="/recent")


# ── 「지금 진행」 카드(이슈 #770) ─────────────────────────────────────────────
# 판 G 에서 `today` 에서 올렸다 — 핵심 화면 `/recent` 가 쓰는데 `today` 는 google 플러그인으로
# 간다. `today` 는 같은 이름을 `recent.` 로 부른다(관제 카드·「나를 기다리는 것」·신호 띠).

def card(title, inner, empty_msg, count=None, frag="", tail=""):
    """카드 한 장. `frag` 를 주면 FRAG_JS 가 이 카드를 그 경로의 응답으로
    바꿔 낀다 — **빈 상자가 아니라 이미 값이 든 카드 위에** 얹는 쓰임이라
    `ui.frag` 와 다르다: 싼 값은 골격에서 바로 그리고, 비싼 값(세션 ssh
    0.5초)만 나중에 채워 넣는다. 응답이 비면 FRAG_JS 가 이 카드를 지운다.
    `tail` 은 머리 오른쪽 꼬리 글(`ui.head_tail`) — 머리 부제에서 옮겨 온 신선도 주석이 선다(이슈 #2308)."""
    pill = ui.pill("idle", str(count)) if count is not None else ""
    body = inner or f'<p class="meta">{ui.esc(empty_msg)}</p>'
    fr = f' data-frag="{ui.addr(ui.esc(frag))}"' if frag else ""
    return (f'<div class="card"{fr}><div class="card-head">'
            f'<span class="card-title">{title}</span>{ui.head_tail(tail)}{pill}</div>{body}</div>')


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


# 도는 세션인데 대화 기록을 못 읽어 「일하는 중」인지 모르는 행의 꼬리표(spec 7 — 세션 목록 상태 줄과 같은 말).
UNREAD_PILL = ui.pill("warn", "대화 기록 못 읽음")


def _live_partition(conn, agents):
    """agents 의 도는 세션(working·blocked — 지금 두 카드가 보이는 그 범위)을 새 판정으로 가른다
    (이슈 #1024 spec 5.3). → (나를 기다림 {bg: 행}, 나머지 {bg: 행}). agents `state` 는 「어느 세션을
    보일지」에만 쓰고 묶음에는 쓰지 않는다 — 질문 카드가 열려도 working 으로 남는다(spec 1.3).
    나머지 행 중 판정이 「상태 모름」(대화 기록 못 읽음)인 것은 그대로 두되 `unread` 로 표시한다 —
    「일하는 중」으로 단정하지 않는다(spec 7 두 상태). 이 판정 한 번을 두 카드 행이 나눠 쓴다(`part`)."""
    cand = {b: a for b, a in (agents or {}).items() if a.get("state") in ("working", "blocked")}
    if not cand:
        return {}, {}, set()
    v = sessionlist.bucket_bgs(conn, {b: a.get("sid") or "" for b, a in cand.items()})
    wait = {b: a for b, a in cand.items() if v[b].group == "wait"}
    unread = {b for b in cand if v[b].group == "unknown"}
    return wait, {b: a for b, a in cand.items() if b not in wait}, unread


def live_partition(conn, agents):
    """`blocked_session_rows`·`working_session_rows` 에 함께 넘길 판정 한 벌(`part`)."""
    return _live_partition(conn, agents) if agents else ({}, {}, set())


def blocked_session_rows(conn, agents, part=None):
    """[(bg id, 이슈 id 또는 None, 제목)] — 사람 입력을 기다리는 세션.

    종전엔 관제 카드 안 「⏸ 내 차례」 절이었다(render_sessions_fragment). 그
    절을 「나를 기다리는 것」으로 **옮긴다** — 옆에 하나 더 만들면 같은 사실을
    두 군데서 따로 세게 되고, 둘이 갈리는 날 어느 쪽이 참인지 알 방법이 없다.

    묶음은 `sessionlist.bucket_bgs`(이슈 #1024) — agents `state` 가 아니다."""
    if not agents:
        return []
    blocked = (part or _live_partition(conn, agents))[0]
    if not blocked:
        return []
    by_issue = tracker.issues_with_sessions(conn, list(blocked))
    issue_of = {b: iid for iid, bgs in by_issue.items() for b in bgs}
    out = []
    for bg, a in sorted(blocked.items()):
        iid = issue_of.get(bg)
        title = ""
        if iid is not None:
            row = tracker.get(conn, iid)
            title = row["title"] if row else ""
        out.append((bg, iid, title or (a.get("name") or bg)))
    return out


def _started_iso(a):
    """`claude agents --json` 의 `startedAt`(epoch 밀리초 문자열) → 로컬
    `%Y-%m-%dT%H:%M:%S`. 비었거나 숫자가 아니면 빈 문자열이다 — 모르는 시각을
    0(1970-01-01)으로 그리면 "56년 전 시작" 이라는 거짓이 선다."""
    try:
        ms = int(a.get("startedAt") or "")
        return _dt.datetime.fromtimestamp(ms / 1000).strftime("%Y-%m-%dT%H:%M:%S")
    except (TypeError, ValueError, OverflowError, OSError):
        return ""


def working_session_rows(conn, agents, part=None):
    """[{bg, iid, title, gen, name, started, unread}] — 지금 도는(working) 세션.
    `unread` 는 대화 기록을 못 읽어 묶지 못한 행이다 — 그리는 쪽이 「대화 기록 못 읽음」을 단다(spec 7).

    관제 카드의 「돌고 있음」 절과 `/recent` 「지금 진행」 카드(이슈 #770)가
    같이 쓴다. `blocked_session_rows` 를 따로 둔 것과 같은 이유다: 같은 사실을
    두 자리에서 따로 세면 갈리는 날 어느 쪽이 참인지 알 방법이 없다.

    `title` 은 이슈 제목이고, 이슈가 없거나 지워졌으면 빈 문자열이다(폴백은
    부르는 쪽 몫 — 관제 카드는 이슈 없는 세션을 `name` 으로 그린다). `gen` 은
    사슬 안에서 몇 대째인지(사슬이 한 칸이면 None), `started` 는 세션 시작
    시각(모르면 빈 문자열)이다.

    묶음은 `sessionlist.bucket_bgs`(이슈 #1024) — agents 가 working 이라 해도 질문
    카드가 열린 세션은 여기가 아니라 `blocked_session_rows` 에 선다."""
    if not agents:
        return []
    # **kind 로 거르지 않는다**(이슈 #62 1항 판정, 2026-08-17). 리뷰가
    # "대화형 세션이 '내 차례'에 상주할 수 있다"를 짚었지만, 여기 오는
    # 행에 대화형은 없다 — `claude agents --json` 은 대화형도 싣되 그
    # 행엔 `id`·`state` 가 없어 `claude_run.parse_agents` 의 `is_bg_id`
    # 게이트에서 버려진다(실측: 대화형 claude 를 띄워 두고 조회).
    # 그러니 kind 화이트리스트는 **중복이면서 fail-closed** 다: 걸리는
    # 소음은 0인데 CLI 가 값을 개명하는 날 발사한 세션이 통째로 사라진다
    # (보여주기 판이라 실종이 소음보다 나쁘다).
    # 소음이 실제로 보이면 축은 kind 가 아니라 **이슈 링크 없음**이다
    # (손으로 띄운 `claude --bg` 는 kind 로 우리 것과 구분되지 않는다) —
    # 아래 `issue_of` 가 그 술어이고, 그때 `iid is None` 을 거르면 된다.
    _, live, unread = part or _live_partition(conn, agents)
    if not live:
        return []
    by_issue = tracker.issues_with_sessions(conn, list(live))
    issue_of = {b: iid for iid, bgs in by_issue.items() for b in bgs}
    out = []
    for bg, a in sorted(live.items()):
        iid = issue_of.get(bg)
        title = ""
        gen = None
        if iid is not None:
            row = tracker.get(conn, iid)
            title = row["title"] if row else ""
            chain = tracker.chain_of(conn, iid)
            if len(chain) > 1:
                gen = [m["id"] for m in chain].index(iid) + 1
        out.append({"bg": bg, "iid": iid, "title": title, "gen": gen,
                    "name": a.get("name") or bg, "started": _started_iso(a), "unread": bg in unread})
    return out


# 「지금 진행」 머지 큐 절의 순서 — 큐가 실제로 미는 순서다(실행 중 → 자동 대기열
# → 승인 대기). 절 안은 등록 순(id 오름차순)이라 읽는 순서가 곧 FIFO 다.
_NOW_MERGE_ORDER = ("running", "approved", "waiting")
# 이슈 태그의 대기 표식 → 사람 말. 키 집합은 `issues.WAIT_TAGS` 와 같아야 한다
# (그물: tests/test_recent.py) — 표식이 하나 늘었는데 여기 없으면 조용히 안 보인다.
_WAIT_WORD = {"wait:push": "push 대기", "wait:merge": "머지 대기",
              tracker.WAIT_DECISION_TAG: "결정 대기",
              tracker.WAIT_SLOT_TAG: "발사 자리 대기"}


def _now_row(name, detail, note=""):
    """「지금 진행」 한 줄. `name`·`detail` 은 이미 이스케이프된 HTML 이고,
    `note` 는 글자다(머지 보류 사유처럼 DB 에서 온 문장)."""
    note_html = f'<div class="row-note">{ui.esc(note)}</div>' if note else ""
    return (f'<div class="row"><div class="row-main">'
            f'<div class="row-name">{name}</div>'
            f'<div class="row-detail">{detail}</div>{note_html}'
            f'</div></div>')


def now_card(agents, agents_error="", conn=None):
    """▶ 지금 진행 — `/recent` 머리 카드(이슈 #770).

    사용자 물음은 "지금 진행 중인 건 어떤 거고 최근에 끝난 건 어떤 건가"를
    **한 화면에서** 보는 것이었다. 끝난 쪽은 `/recent` 가 이미 갖고 있고, 진행
    쪽은 네 자리에 흩어져 있었다: 도는 세션(관제 카드), 입력을 기다리는
    세션(「나를 기다리는 것」), 진행 상태 이슈(`/issues` 「진행」 구획), 머지 큐
    미결(`/merge`). 여기서 새로 세는 것은 없다 — 넷 모두 그 자리들이 쓰는
    함수를 그대로 부른다.

    **진행 상태 이슈는 세션 절에 이미 선 이슈를 빼고 센다.** `/issues` 「진행」
    구획은 이슈 상태만 보므로 세션이 도는 `open` 이슈가 「대기」에 섞이고(라이브
    #768), 거꾸로 세션 없는 `doing` 이슈는 세션 목록에 없다(라이브 #720). 두
    목록을 합치되 한 이슈를 두 번 세우지 않는다.

    **머지 큐는 보류 사유와 등록 시각을 행에 싣는다.** 라이브 #724·#725 가 메인
    체크아웃의 미커밋 파일에 걸려 사흘간 `approved` 에 멈춰 있었는데, 그 사유는
    `/merge` 에만 있었다. 등록 시각이 "며칠째인가"를 말한다.

    `agents=None`(조회 실패)은 **못 물어봤다고 말하고** 나머지 절은 그대로
    그린다 — 세션 절만 빠진 카드가 "도는 세션 없음"으로 읽히면 안 된다(리뷰 I2
    계약, `render_sessions_fragment` 와 같은 문구)."""
    try:
        own = conn is None
        c = conn or tracker.connect()
        try:
            part = live_partition(c, agents)          # 묶음 판정은 한 번 — 두 행 목록이 나눠 쓴다
            working = working_session_rows(c, agents, part)
            blocked = blocked_session_rows(c, agents, part)
            shown = ({s["iid"] for s in working if s["iid"] is not None}
                     | {iid for _bg, iid, _t in blocked if iid is not None})
            doing = [r for r in tracker.list_issues(c, state="doing")
                     if r["id"] not in shown]
            merges = []
            for st in _NOW_MERGE_ORDER:
                merges += sorted(tracker.merge_reqs(c, st), key=lambda m: m["id"])
            _, halted = merge_signal(c)
            # 제목은 일괄 조회 한 번이다(`_titles` — 지워진 이슈는 안 담아
            # `_name` 이 앵커 없이 `#N(삭제됨)` 으로 그린다).
            titles = _titles(
                c, [{"issue_id": s["iid"]} for s in working]
                + [{"issue_id": iid} for _bg, iid, _t in blocked]
                + [{"issue_id": r["id"]} for r in doing] + merges)
        finally:
            if own:
                c.close()
    except Exception as e:  # noqa: BLE001 — 이 카드 하나만 접는다
        return ui.alert("지금 진행을 읽지 못했다", str(e) or e.__class__.__name__,
                        "아래 최근 처리는 이 실패와 무관하다.")
    secs = ""
    if agents is None:
        secs += ui.alert("세션 상태를 못 물어봤다", agents_error,
                         "표식이 없는 것이 '도는 세션 없음'이 아니다")
    if working:
        rows = ""
        for s in working:
            name = (_name(s["iid"], titles) if s["iid"] is not None
                    else ui.esc(s["name"]))
            detail = ui.esc(s["bg"])
            if s["gen"]:
                detail += f' · {s["gen"]}대째'
            if s["started"]:
                detail += f' · 시작 {ui.ts(s["started"])}'
            if s.get("unread"):
                detail += " · " + UNREAD_PILL
            rows += _now_row(name, detail)
        secs += (f'<p class="meta">{ui.icon("play_circle")} 도는 세션 '
                 f'{len(working)}건 · <a href="{ui.base()}/sessions?view=rounds">세션 전체 →</a></p>'
                 f'<div class="rows">{rows}</div>')
    if blocked:
        rows = "".join(
            _now_row(_name(iid, titles) if iid is not None
                     else ui.esc(title),
                     f"세션이 입력을 기다린다 · {ui.esc(bg)}")
            for bg, iid, title in blocked)
        secs += (f'<p class="meta">{ui.icon("stop_circle")} 입력 기다림 '
                 f'{len(blocked)}건</p><div class="rows">{rows}</div>')
    if doing:
        rows = ""
        for r in doing:
            bits = []
            if r.get("started_at"):
                bits.append(f'시작 {ui.ts(r["started_at"])}')
            bits.append(f'갱신 {ui.ts(r["updated"])}')
            tags = (r.get("tags") or "").split(",")
            bits += [ui.pill("warn", word) for tag, word in _WAIT_WORD.items()
                     if tag in tags]
            rows += _now_row(_name(r["id"], titles), " · ".join(bits))
        secs += (f'<p class="meta">{ui.icon("label")} 진행 상태 이슈 '
                 f'{len(doing)}건</p><div class="rows">{rows}</div>')
    if merges or halted:
        rows = ""
        for m in merges:
            kind, word = merge_queue._STATE_PILL.get(m["state"],
                                                     ("idle", m["state"]))
            detail = (f'{ui.esc(_repo_label(m["repo"]))} · '
                      f'{ui.esc(m["branch"])} · {ui.pill(kind, word)} · '
                      f'등록 {ui.ts(m["created"])}')
            rows += _now_row(_name(m["issue_id"], titles), detail,
                             m["detail"] or "")
        # 정지는 건수보다 중요하다(`merge_signal` docstring) — 행이 없어도 선다.
        stop = (f'<p class="meta"><a href="{ui.base()}/merge">머지 큐 정지 — '
                f'{ui.esc(" · ".join(halted))}</a></p>' if halted else "")
        secs += (f'<p class="meta">{ui.icon("account_tree")} 머지 큐 '
                 f'{len(merges)}건 · <a href="{ui.base()}/merge">전체 보기 →</a></p>'
                 + stop
                 + (f'<div class="rows">{rows}</div>' if rows else ""))
    n = len(working) + len(blocked) + len(doing) + len(merges)
    return card(f'{ui.icon("play_circle")} 지금 진행', secs,
                 "지금 진행 중인 것이 없다", n)
