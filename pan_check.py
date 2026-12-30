"""pan_check — 매일 판 장부 점검(이슈 #1779 D7). 아침 08:30 `remind` 의 둘째 절이 부른다.

판 사이 전환은 같은 이슈가 잇는다(머지 착지 깨우기·날짜 깨우기). 그래도 멈춘 것이 남으면 여기가 마지막 그물이다 —
항목 a~l 로 골라 폰 한 건(`pan_check` 종류, 통지 밖이라 울린다)으로 묶는다. 비면 보내지 않는다. 읽기만 한다 —
아무것도 띄우거나 고치지 않으므로 점검이 폭주를 만들 수 없다.

판정은 `candidates`(conn → 항목마다 이슈 목록)이고 글은 `digest`, 보내기는 `run` 이다. 로그 머리는 쓰는 쪽
(`issues`·`batch`·`pan_ledger`)의 글자 그대로다 — 무거운 `issues`·`batch` 를 싣지 않으려고 여기 사본을 두고 시험이
같은 값인지 잰다(`tests/test_pan_check.py::test_heads_match_the_writers`)."""
import datetime as _dt

import config
import gitlog
import issue_docs
import notify
import pan_ledger
import reserve
import sessguard
import tracker
from config import OPS_SVC_BASE

STALL_DAYS, OLD_WAIT_DAYS, NO_LAUNCH_DAYS, CLOSED_SCAN_DAYS = 1, 2, 2, 7
ITEMS = (("a", "멈춘 트랙"), ("b", "깨우지 못한 기다림"), ("c", "오래된 wait:merge"), ("d", "꺼진 push 재개"),
         ("e", "hold:no-launch 이틀 넘게"), ("f", "백스톱에 걸림"), ("g", "게이트 밖 길로 닫혔는데 판이 남음"),
         ("h", "결정 재개 대기 하루 넘게"), ("i", "문서엔 판 목록, 이슈엔 장부 없음"),
         ("j", "부모가 닫혔는데 세션이 한 번도 없는 자식"), ("k", "장부 이상"), ("l", "끊긴 꼬리"))

BACKSTOP_TAG = "[이어가기 백스톱]"            # issues.BACKSTOP_TAG — 회차 백스톱
CHAIN_BACKSTOP = "폭주 백스톱"                # 사슬 길이 백스톱 줄에 드는 말(issues 의 launch-skipped 글)
SELF_RESUME_TAG = "[머지 재개] 같은 이슈 —"   # batch.SELF_RESUME_TAG — 착지 때 같은 이슈 깨우기
WAKE_TAG = pan_ledger.WAKE_TAG                # 「[판 깨움]」 — 날짜 깨우기(batch.WAKE_TAG 와 같은 정의)
# 사슬 백스톱 말은 `issues._auto_launch` 의 응답 줄이라 자동 발사 길이 제 머리 뒤에 실어 남긴다. 그 머리에서만 센다 —
# 인계문 전문을 싣는 `[잔여 본문]` 같은 줄이 그 말을 인용해도 울리지 않게. 앞 묶음은 `next_view.AUTO_MISS_HEADS` 사본이다.
LAUNCH_MISS_HEADS = (
    "[프리플라이트 차단]", "[재발사 차단]", "[발사 자리 거절]", "[구동기 거절]", "[발사 실패]", "[발사 차단]", "[판 밖 발사 실패]", "[요청 발사 실패]",
    "[결정 재개 안 함]", "[결정 재개 보류]", "[결정 재개 실패]", "[결정 재개 대기]",
    "[push 재개 보류]", "[push 재개 실패]", "[push 재개 끔]", "[push 재개 대기]",
    "[머지 재개 보류]", "[머지 재개 실패]", "[머지 수리 보류]", "[머지 수리 미발사]", BACKSTOP_TAG,
    "[계정 여유 재개 실패]", "[API 자리 재개 실패]", SELF_RESUME_TAG, WAKE_TAG)
DELIVERY_FAIL = "전달 실패"
PUSH_OFF_TAG = "[push 재개 끔]"               # batch 의 push 재개 예약 끔
DECISION_WAIT_HEAD = "[결정 재개 대기] 남은 결정"   # batch.resume_on_decision 의 대기 줄
CANNOT_DONE = "끝남을 못 씀"                  # pan_ledger.mark_landed 의 「[판 장부] 판 k 끝남을 못 씀 — …」
WAIT_MERGE, WAIT_PUSH = "wait:merge", "wait:push"
WHY_MAX = 120


def _now_dt(now):
    return _dt.datetime.fromisoformat(now or tracker._now())


def _iso(d):
    return d.strftime("%Y-%m-%dT%H:%M:%S")


def _tags(row):
    return [t for t in (row["tags"] or "").split(",") if t]


def _clip(text, n=WHY_MAX):
    t = (text or "").replace("\n", " ")
    return t if len(t) <= n else t[:n] + "…"


def _pan_list(pans):
    return ", ".join(f"판 {p.k}" for p in pans)


def _children_own(conn, iid, pans):
    """상태 줄이 하나도 없고 쪼개기 자식이 있는 옛 펼친 구획 — 자식이 판을 맡았다(`pan_ledger.close_gate` 와 같은 잣대)."""
    return all(p.state == "" for p in pans) and conn.execute(
        "SELECT 1 FROM issue_task WHERE parent_id=? AND src_kind='child' AND src_detail=? LIMIT 1",
        (iid, f"#{iid} 쪼갬")).fetchone() is not None


def _last_log(conn, iid, prefix):
    r = conn.execute("SELECT MAX(at) FROM issue_log WHERE issue_id=? AND substr(text, 1, ?)=?",
                     (iid, len(prefix), prefix)).fetchone()
    return r[0] or ""


def session_after(conn, iid, at):
    """`at` 과 같은 초거나 그 뒤에 뜬 세션이 있나. 같은 초도 「뒤」로 친다 — 로그와 세션 시각은 초 단위라 실패 줄을 남긴 바로 그
    초에 뜬 세션을 못 본 척하면 거짓 경보다(spec 5.1 원칙). 아침 점검(d·h)과 사슬 판정(`chain_state` B1·B2)이 이 함수 하나를
    쓴다 — 둘이 `>`·`>=` 로 갈려 같은 초 세션을 다르게 봤다(#1955)."""
    return conn.execute("SELECT 1 FROM issue_session WHERE issue_id=? AND created>=? LIMIT 1",
                        (iid, at)).fetchone() is not None


def _last_move(conn, row):
    """마지막 세션 생성·마지막 로그 가운데 늦은 것. 둘 다 없으면 이슈 `updated`."""
    s = conn.execute("SELECT MAX(created) FROM issue_session WHERE issue_id=?", (row["id"],)).fetchone()[0]
    g = conn.execute("SELECT MAX(at) FROM issue_log WHERE issue_id=?", (row["id"],)).fetchone()[0]
    return max([t for t in (s, g) if t] or [row["updated"] or ""])


def _doc_texts(conn, iid):
    """이 이슈 커밋이 만진 설계서·계획서의 저장소 기준 브랜치 끝 글(`git show <base>:<path>`). 못 읽은 것은 건너뛴다.
    발견 스캔(`commits.discover`)은 부르지 않는다 — 등록된 커밋만 본다."""
    recorded = tracker.commits_for(conn, iid)
    if not recorded:
        return []
    try:
        rows, _note = issue_docs.collect(iid, recorded, [], "")
    except Exception:                                      # noqa: BLE001 — 문서 한 이슈가 점검을 막지 않게
        return []
    out = []
    for d in rows:
        if d.get("kind") not in (issue_docs.KIND_SPEC, issue_docs.KIND_PLAN):
            continue
        spec = config.MERGE_REPOS.get(d.get("repo") or "") or {}
        path, base = spec.get("path") or "", (spec.get("base") or "").strip()
        if not path or not base or (d.get("path") or "").startswith("-"):
            continue
        try:
            rc, text, _err = gitlog._run(path, "show", f"{base}:{d['path']}")
        except (gitlog.GitError, OSError):
            continue
        if rc == 0:
            out.append(text)
    return out


def _live_ids(conn, ids):
    """산 세션이 있는 이슈 번호 집합 — 레지스트리를 한 번 읽는다. 못 읽으면 RegistryError."""
    rows = sessguard.registry_rows()
    return {iid for iid in ids if sessguard.live_bound(conn, iid, rows)}


def candidates(conn, now=None, *, live=None, doc_texts=None) -> dict[str, list[dict]]:
    """키 a~l → [{"id", "title", "why"}]. 한 항목에 같은 이슈는 한 번이고 사유가 여럿이면 「 · 」로 잇는다.

    `live` 는 산 세션이 있는 이슈 번호 집합이다. None 이면 레지스트리를 읽고, 못 읽으면 a 와 l 을 건너뛰고 그 사유를 각 항목의
    `id` 가 None 인 행 하나로 적는다. `doc_texts` 는 iid → [문서 글]이다. None 이면 `_doc_texts`(이슈 커밋이 만진
    설계서·계획서를 저장소 기준 브랜치 끝에서 읽는다)."""
    at = _now_dt(now)
    day_ago = _iso(at - _dt.timedelta(days=1))
    today = at.date().isoformat()
    found = {k: [] for k, _ in ITEMS}
    # 보관 중인 이슈는 어느 항목에도 올리지 않는다(이슈 #712 — 보관한 것은 폰을 울리지 않는다, `remind.rows_for` 와 같은 절).
    # 오늘은 받은 `now` 로 묶는다(SQL 의 date('now') 를 쓰지 않는다 — 가짜 오늘로 미는 시험이 이 절도 민다).
    arch, arch_day = tracker.archive_visible(today)

    def add(key, row, why):
        for x in found[key]:
            if x["id"] == row["id"]:
                if why not in x["why"].split(" · "):
                    x["why"] += f" · {why}"
                return
        found[key].append({"id": row["id"], "title": row["title"], "why": why})

    rows = [dict(r) for r in conn.execute("SELECT * FROM issue_task WHERE state<>'done'" + arch + " ORDER BY id",
                                          (arch_day,))]
    closed_cut = _iso(at - _dt.timedelta(days=CLOSED_SCAN_DAYS))
    closed = [dict(r) for r in conn.execute(
        "SELECT * FROM issue_task WHERE state='done' AND done_at>=?" + arch + " ORDER BY id", (closed_cut, arch_day))]
    ledger = {r["id"]: pan_ledger.parse_ledger(r["body"] or "") for r in rows + closed}
    by_id = {r["id"]: r for r in rows + closed}

    # a. 멈춘 트랙
    stall_cut = _iso(at - _dt.timedelta(days=STALL_DAYS))
    stalled = []
    for r in rows:
        pans = ledger[r["id"]]
        if r["state"] not in ("open", "doing") or not pans:
            continue
        left = pan_ledger.unfinished(pans)
        if not left or _children_own(conn, r["id"], pans):
            continue
        if reserve.of_row(r, today) is not None:      # 예약 — 그날까지 안 움직이는 것이 맞다. 지난 날짜는 b 가 올린다
            continue
        if any(t.startswith("wait:") for t in _tags(r)):
            continue
        if conn.execute(f"SELECT 1 FROM merge_request WHERE issue_id=? AND state IN "
                        f"({','.join('?' * len(tracker.MERGE_OPEN_STATES))}) LIMIT 1",
                        (r["id"], *tracker.MERGE_OPEN_STATES)).fetchone():
            continue
        last = _last_move(conn, r)
        if last and last < stall_cut:
            stalled.append((r, left, last))
    if stalled:
        alive = live
        if alive is None:
            try:
                alive = _live_ids(conn, [r["id"] for r, _l, _t in stalled])
            except sessguard.RegistryError as e:
                found["a"].append({"id": None, "title": "", "why": f"레지스트리를 못 읽어 건너뛰었다: {_clip(str(e))}"})
                alive = None
        if alive is not None:
            for r, left, last in stalled:
                if r["id"] not in alive:
                    add("a", r, f"남은 판 {_pan_list(left)} · 마지막 움직임 {last[:16].replace('T', ' ')}")

    for r in rows:
        iid, tags = r["id"], _tags(r)
        # b. 깨우지 못한 기다림 — 날짜가 오늘보다 앞(날짜 깨우기는 그날 08:00 에 깨운다).
        for p in ledger[iid] or []:
            if p.state == "기다림" and p.date < today:
                woke = pan_ledger.pan_woken(conn, iid, p.k, p.when)
                if not woke and reserve.row_leads(r, ledger[iid]):      # 사람이 잡은 날짜까지 일부러 안 깨웠다 — 그 날짜는 아래가 본다
                    continue
                add("b", r, f"판 {p.k} {p.date} {'깨웠는데 날짜 그대로' if woke else '깨움 없음'}")
        resv = reserve.of_row(r, today)
        if resv is not None and not resv.pan and resv.at < today:      # 장부 없이 이슈 행에 적은 예약
            add("b", r, f"{resv.at} {'깨웠는데 안 떴다' if r['resv_woke'] else '깨움 없음'}")
        # c·e. 태그엔 시각이 없어 갱신 시각으로 잰다.
        upd = r["updated"] or ""
        if WAIT_MERGE in tags and upd < _iso(at - _dt.timedelta(days=OLD_WAIT_DAYS)):
            add("c", r, f"갱신 {upd[:10]}")
        if tracker.NO_LAUNCH_TAG in tags and upd < _iso(at - _dt.timedelta(days=NO_LAUNCH_DAYS)):
            add("e", r, f"갱신 {upd[:10]}")
        # d. 꺼진 push 재개 — 마지막 끔 뒤로 wait:push 도 세션도 없다.
        off = _last_log(conn, iid, PUSH_OFF_TAG)
        if off and WAIT_PUSH not in tags and not session_after(conn, iid, off):
            add("d", r, f"끈 때 {off[:16].replace('T', ' ')}")
        # h. 결정 재개 대기 하루 넘게 — 답 없는 결정이 남았고 대기 줄 뒤로 세션이 없다.
        hold = _last_log(conn, iid, DECISION_WAIT_HEAD)
        if hold and hold < day_ago and tracker.unanswered_decisions(conn, iid) \
                and not session_after(conn, iid, hold):
            add("h", r, f"대기 줄 {hold[:16].replace('T', ' ')}")

    # f. 백스톱 — 어제 이 시각 뒤의 줄. k 의 두 로그 이상도 같은 창이다.
    for lg in conn.execute(
            "SELECT l.issue_id, l.text FROM issue_log l JOIN issue_task i ON i.id=l.issue_id WHERE l.at>?" + arch
            + " ORDER BY l.id", (day_ago, arch_day)):
        iid, text = lg["issue_id"], lg["text"] or ""
        row = by_id.get(iid) or dict(conn.execute("SELECT * FROM issue_task WHERE id=?", (iid,)).fetchone())
        if text.startswith(BACKSTOP_TAG) or (text.startswith(LAUNCH_MISS_HEADS) and "launch-skipped" in text
                                             and CHAIN_BACKSTOP in text):
            add("f", row, _clip(text))
        if text.startswith(f"{pan_ledger.LOG_TAG} 판 ") and CANNOT_DONE in text:
            add("k", row, _clip(text))
        if text.startswith(SELF_RESUME_TAG) and DELIVERY_FAIL in text:
            add("k", row, _clip(text))

    # g. 게이트 밖 길로 닫혔는데 판이 남음 — 닫은 지 하루 안이라 한 번만 짚는다.
    for r in closed:
        pans = ledger[r["id"]]
        if (r["done_at"] or "") > day_ago and pans and pan_ledger.unfinished(pans) \
                and not _children_own(conn, r["id"], pans):
            add("g", r, f"남은 판 {_pan_list(pan_ledger.unfinished(pans))} · 닫힘 {r['done_at'][:16].replace('T', ' ')}")

    # i. 문서엔 판 목록, 이슈엔 장부 없음
    for r in rows + closed:
        if ledger[r["id"]] is not None:
            continue
        texts = doc_texts.get(r["id"], []) if doc_texts is not None else _doc_texts(conn, r["id"])
        if any(pan_ledger.parse_ledger(t) for t in texts):
            add("i", r, "설계서·계획서에 판 장부 표지가 있다")

    # j. 부모가 닫혔는데 세션이 한 번도 없는 열린 자식
    for r in conn.execute(
            "SELECT c.*, p.id AS pid FROM (SELECT * FROM issue_task WHERE state<>'done'" + arch + ") c"
            " JOIN issue_task p ON p.id=c.parent_id WHERE p.state='done'"
            " AND NOT EXISTS (SELECT 1 FROM issue_session s WHERE s.issue_id=c.id) ORDER BY c.id", (arch_day,)):
        add("j", r, f"부모 #{r['pid']} 닫힘")

    # k. 장부 이상(로그 둘은 위 f 와 같은 창에서 셌다)
    for r in rows:
        pans = ledger[r["id"]] or []
        prog = [p for p in pans if p.state == "진행"]
        if len(prog) >= 2:
            add("k", r, f"진행 판 둘 이상({_pan_list(prog)})")
        if prog:
            why = _pan_less_landing(conn, r["id"], prog, day_ago)
            if why:
                add("k", r, why)
    for r in rows + closed:
        if ledger[r["id"]] is None and _last_log(conn, r["id"], pan_ledger.LOG_TAG):
            add("k", r, f"{pan_ledger.LOG_TAG} 로그가 있는데 본문에 장부가 없다")

    # l. 끊긴 꼬리 — 판정은 `chain_state.kind_of` 하나(분기 순서를 그대로 따른다: wait:push 태그가 B2 보다 먼저). 지연 import —
    # chain_state 가 머리에서 이 모듈의 상수를 싣는다. 보관 중인 이슈는 `rows` 에 없고 산 세션이 있는 이슈는 kind 가 run 이다.
    if rows:
        import chain_state
        alive = live if live is not None else chain_state.live_ids(conn, [r["id"] for r in rows])
        if alive is None:
            found["l"].append({"id": None, "title": "", "why": "레지스트리를 못 읽어 건너뛰었다"})
        else:
            for r in rows:
                b = chain_state.kind_of(conn, r, live=alive, today=today)
                # 닫을 차례(이슈 #20018)도 머지 뒤 안 닫혔거나 끊긴 흔적이 있으면 종전대로 올린다
                if b["kind"] in ("broken", "close") and b["broken"]:
                    add("l", r, b["broken"]["why"])

    for key in found:
        found[key].sort(key=lambda x: (x["id"] is not None, x["id"] or 0))
    return found


def _pan_less_landing(conn, iid, prog, day_ago):
    """진행 판 k 가 진행이 된 뒤로 판 번호 없는 머지가 하루 넘게 전에 착지했는데, 그 뒤로 판 k 를 단 착지가 없다 —
    판 번호를 빠뜨린 머지일 수 있다(D2-1). 진행이 된 때는 마지막 `[판 장부] 판 k: … → 진행` 줄(없으면 처음부터)."""
    merged = [r for r in tracker.merge_reqs_for(conn, iid) if r.get("state") == "merged"]
    out = []
    for p in prog:
        since = conn.execute(
            "SELECT MAX(at) FROM issue_log WHERE issue_id=? AND substr(text, 1, ?)=? AND text LIKE ?",
            (iid, len(f"{pan_ledger.LOG_TAG} 판 {p.k}: "), f"{pan_ledger.LOG_TAG} 판 {p.k}: ", "%→ 진행")).fetchone()[0] or ""
        for m in merged:
            landed = m.get("updated") or ""
            if pan_ledger.row_pan(m) or not (since < landed <= day_ago):
                continue
            if any(pan_ledger.row_pan(x) == p.k and (x.get("updated") or "") >= landed for x in merged):
                continue
            out.append(f"판 {p.k} 진행인데 판 번호 없는 머지가 {landed[:10]} 착지")
            break
    return " · ".join(out)


def digest(found: dict, base_url: str) -> tuple[str, str] | None:
    """(제목, 본문) — 항목마다 한 줄 `a. 멈춘 트랙 3건 — #12 제목, … 외 m건`, 맨 끝 줄은 이슈 화면 주소. 비면 None.
    `id` 가 None 인 행(건너뛴 항목의 사유)은 세지 않고 `a. 멈춘 트랙 — <사유>` 한 줄로 싣는다. 제목의 건수는 서로 다른
    이슈 수다 — 두 항목에 걸린 이슈를 두 번 세지 않는다."""
    import remind          # 지연 import — remind 가 이 모듈을 부른다(순환을 피한다)
    lines, ids = [], set()
    for key, label in ITEMS:
        got = found.get(key) or []
        hits = [x for x in got if x.get("id") is not None]
        for x in got:
            if x.get("id") is None:
                lines.append(f"{key}. {label} — {x['why']}")
        if not hits:
            continue
        shown = hits[:remind.MAX_TITLES]
        more = len(hits) - len(shown)
        tail = f" 외 {more}건" if more > 0 else ""
        lines.append(f"{key}. {label} {len(hits)}건 — "
                     + ", ".join(f"#{x['id']} {x['title']}" for x in shown) + tail)
        ids.update(x["id"] for x in hits)
    if not lines:
        return None
    lines.append(f"{base_url}/issues")
    return f"판 장부 점검 — 멈춘 것 {len(ids)}건", "\n".join(lines)


def run(conn, now=None, *, live=None, doc_texts=None) -> bool:
    """점검하고 올릴 것이 있으면 알림 한 건. 보냈으면 True. 같은 날 두 번째는 dedup(`pan_check:<오늘>`)이 막는다."""
    got = digest(candidates(conn, now, live=live, doc_texts=doc_texts), OPS_SVC_BASE)
    if got is None:
        return False
    title, body = got
    today = _now_dt(now).date().isoformat()
    sent, _gate = notify.emit_detail("pan_check", title, body=body, url=f"{OPS_SVC_BASE}/issues",
                                     conn=conn, dedup=f"pan_check:{today}")
    return bool(sent)
