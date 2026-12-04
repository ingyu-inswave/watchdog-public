"""이슈 사슬 상태 판정(이슈 #1947, spec `specs/2026-11-19-chain-state-design.md` 5.1).

열린 이슈 하나가 어느 갈래(`KINDS`)에 있고 자동 재발사가 끊겼는지(B1·B2·B3)를 읽기만 해서 말한다. DB 에 쓰지 않고
git 을 돌리지 않는다. `issues`·`batch`·`flow`·`now_model` 은 이 모듈 머리에서 싣지 않는다 — `pan_check` 가 이 모듈을
싣기 때문이다(순환 방지).

`live` 는 산 세션이 있는 이슈 번호 집합이다. **None 은 「레지스트리를 못 읽었다」** — 그때 run·broken 은 판정하지 않고
(거짓 끊김 방지) why 끝에 「· 세션 확인 불가」를 붙인다. 빈 집합은 「읽었고 산 것이 없다」다."""
import datetime as _dt
import glob as _glob
import os
import re

import config
import pan_check
import pan_ledger
import sessguard
import sessionlist
import tracker
import workledger
from chain_words import KIND_RANK, ROLE_WORD, UNKNOWN_LINE, clock_text  # noqa: F401 — 화면·API 가 chain_state.<이름> 으로 읽는다

KINDS = ("ask", "run", "merge", "dep", "archived", "broken", "held", "wait", "idle")
KIND_WORD = {"ask": "결정 기다림", "run": "도는 중", "merge": "머지 큐", "dep": "선행 기다림", "archived": "보관",
             "broken": "끊김", "held": "보류", "wait": "기다림", "idle": "쉬는 중"}

# 화면(계보 카드)과 CLI(`chain_cli`)가 함께 쓰는 문구(ROLE_WORD·UNKNOWN_LINE·KIND_RANK·clock_text)는 `chain_words` 에 있다(#1955).

MISS_MAX = 120
NEXT_SHOWN = 3                     # 열린 구성원마다 「다음」에 싣는 판 수 — `now_model.next_pans` 에 cap 으로 넘긴다
CUT_DAYS = 14                      # B3 — 마지막 회차가 이 창 안이어야 끊김으로 친다
UNKNOWN_NOTE = "세션 확인 불가"
# B1 의 실패 말 — 맨 「실패」 부분 문자열은 쓰지 않는다(#1955). `[머지 수리 보류] … (큐 N · 머지 실패(x))` 처럼 다른 줄 제목이나
# `넘긴 세션 … 정지 예약 실패` 처럼 발사와 무관한 실패가 거짓 끊김을 냈다. 아래는 쓰는 쪽이 발사를 못 했을 때 남기는 말뿐이다 —
# 발사 응답(`launch-blocked:`·`launch-failed:`), push 재개 끔(`batch` 「연속 N회 발사 실패」), 같은 이슈 깨우기(`batch` 「산 세션 …
# 전달 실패」·「세션 확인 실패, 띄우지 않음」). 쓰는 쪽 글자가 바뀌면 `tests/test_chain_state.py` 가 짚는다.
B1_FAIL_WORDS = ("launch-blocked", "launch-failed", "발사 실패", pan_check.DELIVERY_FAIL, "세션 확인 실패")
# 팀 모드 원격 실행기의 발사 실패(`dispatch._log_launch_failure` 의 `[발사 실패] 일 #N · 실행기 X — <사유>`, #1957) — 사유는
# 실행기 거절 풀이(`dispatch.refusal_text`)나 예외 원문이라 위 실패 말이 거의 없다. 이 머리로 시작하는 줄은 말과 상관없이 센다.
B1_TEAM_LAUNCH_HEAD = "[발사 실패] 일 #"
# 머지 워커의 대기 후속 요약(`merge_worker._resume_waiters` 의 `[머지 재개 실패] 대기 후속 N건 발사 — #Y launch-blocked: …`, #1957)은
# 머지된 이슈 X 로그에 남지만 실패한 것은 남(#Y)이다 — 세면 X 가 거짓 끊김이 된다. 그 실패는 Y 로그에 `batch.resume_on_merge` 가
# 따로 남기고(`[머지 재개 실패] #X … — launch-blocked: …`), X 자신의 깨우기 결과도 `batch.SELF_RESUME_TAG` 줄로 따로 남는다.
B1_OTHERS_SUMMARY = re.compile(r"\[머지 재개 실패\] 대기 후속 \d+건 발사 — ")
WAIT_TAGS = {"wait:merge": "머지", "wait:push": "push", "wait:slot": "자리"}
MERGE_WORD = {"waiting": "대기", "approved": "승인", "running": "게이트 중"}
B2_STATES = ("open", "doing", "hold")
B1_WHY = "자동 발사가 막힌 뒤 아무도 안 띄움"
B3_WHY = "마지막 회차가 끊김으로 끝남"
_UNSET = object()                  # build·open_chains 의 live 기본값 — 생략하면 레지스트리를 직접 읽는다. 명시 None 은 「모름」
HANDOFF_READ = "HANDOFF.md 부터 읽기 → "
HANDOFF_DIRS = (".worktrees", os.path.join(".claude", "worktrees"))
LAUNCH_AGAIN = "다음 회차 띄우기 (issue-launch {n})"
RESTART_B1 = "막힌 원인부터 복구 → 관제소에서 띄우기 (issue-launch {n})"
RESTART_B2 = '결과 리포트 뒤 닫기 (issue-close {n} "<요약>" --end 완료) — 다음 판이 있으면 닫기가 이어 띄운다'


def live_ids(conn, ids):
    """산 세션이 있는 이슈 번호 집합 — 레지스트리를 한 번 읽는다. 못 읽으면 None."""
    try:
        rows = sessguard.registry_rows()
    except sessguard.RegistryError:
        return None
    return {i for i in ids if sessguard.live_bound(conn, i, rows)}


def _clip(text, n=MISS_MAX):
    t = (text or "").replace("\n", " ").strip()
    return t if len(t) <= n else t[:n] + "…"


def _tags(row):
    return [t for t in (row.get("tags") or "").split(",") if t]


def _sessions(conn, iid):
    return conn.execute("SELECT bg_id, created FROM issue_session WHERE issue_id=? ORDER BY created, id",
                        (iid,)).fetchall()


def _b1(conn, row):
    """발사 실패 뒤 재발사 없음 — 실패 줄 L 의 본문(`miss`)과 시각."""
    iid, last = row["id"], None
    for lg in conn.execute("SELECT at, text FROM issue_log WHERE issue_id=? ORDER BY at, id", (iid,)):
        text = lg["text"] or ""
        head = next((h for h in pan_check.LAUNCH_MISS_HEADS if text.startswith(h)), None)
        if head is None or B1_OTHERS_SUMMARY.match(text):
            continue
        body = text[len(head):]               # 머리 이름(「[발사 실패]」)의 「실패」는 세지 않는다
        if (text.startswith(B1_TEAM_LAUNCH_HEAD) or any(w in body for w in B1_FAIL_WORDS)
                or ("launch-skipped" in body and pan_check.CHAIN_BACKSTOP in body)):
            last = (lg["at"], text)
    if last is None or pan_check.session_after(conn, iid, last[0]):
        return None
    return {"code": "B1", "why": B1_WHY, "miss": _clip(last[1]), "at": last[0]}


def _b2(conn, row):
    """머지는 착지했는데 이슈가 열린 채 — 가장 최근 머지 요청이 merged 이고 그 뒤 세션도 열린 요청도 없다."""
    iid = row["id"]
    if row.get("state") not in B2_STATES:
        return None
    reqs = tracker.merge_reqs_for(conn, iid)
    if not reqs or reqs[-1]["state"] != "merged" or any(r["state"] in tracker.MERGE_OPEN_STATES for r in reqs):
        return None
    pans = pan_ledger.parse_ledger(row.get("body") or "")
    if pans and pan_ledger.unfinished(pans):     # 다음 판 대기는 pan_check a·b 몫
        return None
    req = reqs[-1]
    if pan_check.session_after(conn, iid, req["updated"]):
        return None
    return {"code": "B2", "why": f"머지 {req['id']} 착지 뒤 닫히지 않음",
            "miss": f"머지 요청 {req['id']} 착지 {req['updated'][:16].replace('T', ' ')} · 뒤 세션 없음",
            "at": req["updated"]}


def _b3(conn, row, live, now):
    """마지막 회차가 작업 중에 사라졌다 — 산 세션이 없고 잡 상태가 끊김 꼴이며 14일 안. 잡 폴더가 없거나 state.json 이 깨졌으면 끊김이 아니다."""
    iid = row["id"]
    if iid in live:
        return None
    sess = _sessions(conn, iid)
    if not sess:
        return None
    bg, at = sess[-1]["bg_id"], sess[-1]["created"]
    if not bg or at < (now - _dt.timedelta(days=CUT_DAYS)).strftime("%Y-%m-%dT%H:%M:%S"):
        return None
    job = sessionlist.job_state(bg)
    if job is None or job == sessionlist.JOB_BROKEN:     # 폴더 없음·깨진 state.json 은 거짓 경보가 더 비싸다
        return None
    if sessionlist.ended_shape(job) != sessionlist.ENDED_CUT:
        return None
    return {"code": "B3", "why": B3_WHY, "miss": f"잡 {bg[:8]} 작업 중에 사라짐", "at": at}


def broken_reason(conn, row, *, live):
    """B1·B2·B3 중 먼저 맞는 것 — {"code","why","miss","at"}, 없으면 None. `live` 가 None 이면 판정하지 않는다."""
    if live is None or row.get("state") == "done":
        return None
    return _b1(conn, row) or _b2(conn, row) or _b3(conn, row, live, _dt.datetime.now())


def _days_since(stamp, now):
    try:
        return max((now - _dt.datetime.fromisoformat(stamp)).days, 0)
    except (TypeError, ValueError):
        return 0


def kind_of(conn, row, *, live, today=None):
    """갈래 판정 — spec 5.1 표의 순서 1~11, 먼저 맞는 줄이 이긴다.
    {"kind","why","miss","broken"}. `broken` 은 kind 가 broken·archived(끊김 흔적을 `miss` 로 함께 싣는다)일 때만 찬다.
    dep 이면 미완 선행 번호 목록 `deps` 가 더 든다 — `build` 가 선행을 다시 묻지 않게(#1955)."""
    iid = row["id"]
    today = today or tracker.today_str()
    note = f" · {UNKNOWN_NOTE}" if live is None else ""
    is_live = live is not None and iid in live

    def out(kind, why, miss="", broken=None):
        return {"kind": kind, "why": why + note, "miss": miss, "broken": broken}

    # 1 ask
    decs = tracker.unanswered_decisions(conn, iid)
    if decs:
        why = f"결정 {iid}.{decs[0]['seq']} 답 기다림" + (f" 외 {len(decs) - 1}건" if len(decs) > 1 else "")
        return out("ask", why + (" · 세션 살아 있음" if is_live else ""))
    # 2 run
    if is_live:
        bgs = [s["bg_id"] for s in _sessions(conn, iid) if s["bg_id"]]
        return out("run", f"세션 {bgs[-1][:8]} 도는 중" if bgs else "세션 도는 중")
    # 3 merge
    opened = [r for r in tracker.merge_reqs_for(conn, iid) if r["state"] in tracker.MERGE_OPEN_STATES]
    if opened:
        return out("merge", f"머지 큐 {opened[-1]['id']} {MERGE_WORD.get(opened[-1]['state'], opened[-1]['state'])}")
    # 4 dep
    deps = tracker.open_blockers_map(conn, [iid]).get(iid) or []
    if deps:
        return dict(out("dep", "선행 " + ", ".join(f"#{d}" for d in deps) + " 기다림"), deps=deps)
    # 5 archived
    until = row.get("archived_until") or ""
    if until > today:
        br = broken_reason(conn, row, live=live)
        return out("archived", f"{until[5:]} 까지 보관", br["miss"] if br else "", br)
    # 6 broken B1
    state_note = " · 보류 중" if row.get("state") == "hold" else ""
    if live is not None:
        b1 = _b1(conn, row) if row.get("state") != "done" else None
        if b1:
            return out("broken", b1["why"] + state_note, b1["miss"], b1)
    tags = _tags(row)
    # 7 held (태그)
    if tracker.NO_LAUNCH_TAG in tags:
        return out("held", "띄우지 말라고 넘긴 판")
    # 8 wait
    waits = [WAIT_TAGS[t] for t in tags if t in WAIT_TAGS]
    if waits:
        days = _days_since(row.get("updated"), _dt.datetime.now())
        return out("wait", f"{'·'.join(waits)} 기다림 · 태그 뒤 갱신 {days}일")
    # 9 broken B2·B3
    if live is not None and row.get("state") != "done":
        b = _b2(conn, row) or _b3(conn, row, live, _dt.datetime.now())
        if b:
            return out("broken", b["why"] + state_note, b["miss"], b)
    # 10 held (state)
    if row.get("state") == "hold":
        return out("held", "보류")
    # 11 idle
    return out("idle", "세션 끝남 · 다음 회차 없음" if _sessions(conn, iid) else "아직 안 띄움")


# ------------------------------------------------------------ 사슬 결과

def restart_text(kind, iid, *, had_session, handoff):
    """다시 시작할 지점 한 줄(spec 5.1 「재개 지점」). `kind` 는 `kind_of` 결과(dep 은 `deps` 번호 목록이 더 든다).
    사람이 할 일이 없는 갈래(wait·merge·run·held)는 빈 글이고, 그때는 HANDOFF 안내도 붙이지 않는다."""
    k = kind.get("kind")
    code = (kind.get("broken") or {}).get("code")
    if k == "broken":
        text = {"B1": RESTART_B1, "B2": RESTART_B2}.get(code, LAUNCH_AGAIN).format(n=iid)
    elif k == "idle":
        text = LAUNCH_AGAIN.format(n=iid) if had_session else f"첫 회차 띄우기 (issue-launch {iid})"
    elif k == "ask":
        text = "결정에 답하기"
    elif k == "dep":
        deps = kind.get("deps") or []
        text = f"선행 #{deps[0]} 끝내기" if deps else "선행 끝내기"
    elif k == "archived":
        text = "보관 해제 뒤 다시 고르기"
    else:
        text = ""
    return HANDOFF_READ + text if handoff and text else text


def find_handoff(iid):
    """이슈 `iid` 의 HANDOFF.md 절대경로, 없으면 ''. 등록된 저장소마다 워크트리 자리 아래 `i<N>*` 폴더를 파일 glob 으로만
    찾는다(git 을 돌리지 않는다 — `links.branch_of_issue` 는 쓰지 않는다). 폴더 이름 규칙은 `workledger.issue_of_folder`."""
    found = []
    for key in sorted(config.MERGE_REPOS):
        repo = (config.MERGE_REPOS[key].get("path") or "")
        if not repo:
            continue
        for sub in HANDOFF_DIRS:
            for d in _glob.glob(os.path.join(_glob.escape(repo), sub, f"i{int(iid)}*")):
                path = os.path.join(d, "HANDOFF.md")
                if workledger.issue_of_folder(d) == int(iid) and os.path.isfile(path):
                    found.append(path)
    return sorted(found)[0] if found else ""


def _role(row, open_ids, children, is_root):
    """꼬리(열린데 열린 자식이 없다) → tail, 그 밖의 열린 구성원 → mid, 닫힌 시작점 → root, 나머지 ''."""
    if row["id"] in open_ids:
        return "mid" if any(c in open_ids for c in children.get(row["id"], ())) else "tail"
    return "root" if is_root else ""


def members(conn, iid):
    """사슬 구성원 행(`chain_of` 순서, 조각 제외, `_depth` 는 시작점이 0). 시작점은 `iid` 에서 부모를 따라 올라가다 조각·끊긴
    참조 앞에서 멈춘 행이고(`tracker.chain_index` 와 같은 잣대), 구성원은 그 시작점의 후손뿐이다 — `chain_of` 는 조각까지 올라가
    조각의 자식을 전부 걸어 조각 아래 형제를 한 사슬로 묶기 때문이다. `iid` 가 조각이면 종전대로 그 아래를 모두 싣는다.
    이슈 상세 계보 카드의 행과 `build` 의 구성원이 이 함수 하나를 쓴다 — 카드가 `chain_of` 를 따로 걸어 조각 아래 형제 사슬에서
    CLI 와 다른 행을 냈다(#1955)."""
    me = tracker.get(conn, iid)
    if me is None:
        return []
    if me.get("kind") == "idea":
        rows = [r for r in tracker.chain_of(conn, iid) if r.get("kind") != "idea"]
    else:
        seen, root = {iid}, me
        while root.get("parent_id") is not None and root["parent_id"] not in seen:
            par = tracker.get(conn, root["parent_id"])
            if par is None or par.get("kind") == "idea":
                break
            seen.add(par["id"])
            root = par
        rows, ids = [], {root["id"]}
        for r in tracker.chain_of(conn, root["id"]):
            if r["id"] == root["id"] or r.get("parent_id") in ids:
                ids.add(r["id"])
                rows.append(r)
    base = rows[0].get("_depth", 0) if rows else 0
    for r in rows:
        r["_depth"] = r.get("_depth", 0) - base
    return rows


def build(conn, iid, *, live=_UNSET, now=None):
    """`iid` 가 속한 사슬의 상태(spec 5.1). 없는 이슈면 None. `live` 를 생략하면 레지스트리를 한 번 읽고, 명시한 None 은
    「레지스트리를 못 읽었다」(`live_unknown`)다. `now` 는 날짜로 시작하는 문자열(보관 판정의 오늘)."""
    rows = members(conn, iid)
    if not rows:
        return None
    if live is _UNSET:
        live = live_ids(conn, [r["id"] for r in rows])
    today = now[:10] if now else None
    open_ids = {r["id"] for r in rows if r["state"] != "done"}
    ids = {r["id"] for r in rows}
    children = {}
    for r in rows:
        if r.get("parent_id") in ids:
            children.setdefault(r["parent_id"], []).append(r["id"])
    mem, open_rows = [], []
    for n, r in enumerate(rows):
        role = _role(r, open_ids, children, n == 0)
        mem.append({"id": r["id"], "title": r["title"], "state": r["state"], "depth": r.get("_depth", 0),
                        "role": role, "cur": r["id"] == iid, "outside": tracker.is_outside(r),
                        "end": r.get("end_kind") or ""})
        if r["id"] not in open_ids:
            continue
        k = kind_of(conn, r, live=live, today=today)
        handoff = find_handoff(r["id"])
        open_rows.append({"id": r["id"], "title": r["title"], "state": r["state"], "role": role, "kind": k["kind"],
                          "word": KIND_WORD[k["kind"]], "why": k["why"], "miss": k["miss"],
                          "restart": restart_text(k, r["id"], had_session=bool(_sessions(conn, r["id"])), handoff=handoff),
                          "handoff": handoff, "at": (k["broken"] or {}).get("at") or ""})
    if open_rows:
        import now_model                      # 지연 import — now_model 은 batch·flow 를 싣는다(순환 방지)
        for o in open_rows:
            o["next"] = now_model.next_pans(conn, o["id"], cap=NEXT_SHOWN)
    open_rows.sort(key=lambda o: (o["role"] != "tail", o["id"]))
    root = rows[0]
    return {"root": {"id": root["id"], "title": root["title"], "state": root["state"]}, "members": mem,
            "open": open_rows, "done": not open_rows, "live_unknown": live is None}


def open_chains(conn, *, live=_UNSET):
    """열린 구성원이 있는 사슬(단독 이슈 포함, 보관분 포함)마다 {root, tails, broken_mid}. 레지스트리는 한 번만 읽는다.
    정렬 — 꼬리와 끊긴 중간 전부 가운데 가장 앞서는 갈래가 broken, ask, idle, 나머지 순이고, 같은 갈래는 꼬리 id 내림차순(가장 큰 꼬리 기준)."""
    return open_chains_live(conn, live=live)[1]


def open_chains_live(conn, *, live=_UNSET):
    """`open_chains` 와 같은 계산 — 판정에 쓴 산 세션 집합도 함께 (live, chains) 로 돌려준다(None 은 「레지스트리를 못 읽었다」).
    이슈 화면 「사슬」 보기(`chain_view`, 이슈 #1956)가 목록 위 `UNKNOWN_LINE` 을 이 live 로 정한다 — 집합을 따로 다시 세지 않는다."""
    index = tracker.chain_index(conn)
    open_ids = sorted(i for i, (_root, state, _d) in index.items() if state != "done")
    if live is _UNSET:
        live = live_ids(conn, open_ids)
    out = []
    for root in sorted({index[i][0] for i in open_ids}):
        b = build(conn, root, live=live)
        if b is None or not b["open"]:
            continue
        out.append({"root": b["root"], "tails": [o for o in b["open"] if o["role"] == "tail"],
                    "broken_mid": [o for o in b["open"] if o["role"] == "mid" and o["kind"] == "broken"]})
    out.sort(key=lambda c: (min([KIND_RANK.get(o["kind"], 3) for o in c["tails"] + c["broken_mid"]] or [3]),
                            -max([o["id"] for o in c["tails"]] or [0])))
    return live, out
