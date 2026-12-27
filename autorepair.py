"""autorepair — 배치 세션과 자동 수리 이슈의 지금(이슈 #20277, 설계 `specs/2026-12-11-20253-pan1-judgements.md` 2절).

기계가 제 할 일을 하다 띄운 세션과 스스로 연 빨강 이슈는 이슈 목록이 아니라 그 잡이 사는 자리에 선다. 그 자리에 설 재료와 한 줄을
여기서 만든다. 배치 화면, 설정 화면 머지 큐 카드, 머지 큐 화면 「main 점검」, 5분 tick 의 막힘 알림이 같은 판정을 쓴다.

- 산 세션은 등록부(`sessguard.registry_rows`)에서 읽는다. 콘솔 안의 캐시를 안 써서 tick 에서도 같은 답이 나온다.
- 판정(`judge`)은 읽어 둔 재료만 보는 순수 함수다. 나머지는 읽기만 하고 DB 에 아무것도 쓰지 않는다.
- 등록부를 못 읽으면 세션이 없다고 하지 않는다. 그 이슈는 `unread` 이고 막힘이 아니다.
- `batch`·`merge_queue` 가 이 모듈을 import 하므로 `batch` 는 함수 안에서 싣는다."""
import datetime as _dt

import config
import movedrow
import repos
import scope
import sessguard
import sessionlist
import sessionref
import tracker
import transcript
import ui

BATCH_HEAD = "batch-"
# 안전 막이라 설정이 아니라 상수다(결정 20275.1)
STUCK_IDLE_MIN = 60     # 수리 세션이 답도 끝도 없이 이만큼 쉬면 막힘
LAUNCH_GRACE_MIN = 15   # 바로 띄우는 수리(main 점검)가 이만큼 세션이 없으면 막힘
ENDED = ("done", "stopped", "failed")
_RUN_SCAN = 50          # 수리 잡의 최근 실행 몇 줄에서 발사를 찾나 — 하루 세 번이면 두 주가 넘는다
# 같은 빨강이 다시 났다는 로그의 머리(`[재발]`·`[재발 — 닫힌 뒤]`) — `[재발` 로만 찾으면 `[재발사 차단]` 이 섞인다
_AGAIN_HEADS = ("[재발]", "[재발 ")
_REOPEN_HEAD = "[재발 — 닫힌 뒤]"     # 닫힌 이슈가 다시 열려 수리 세션이 새로 뜰 차례라는 로그
_RANK = {"perm": 0, "run": 1, "ask": 2, "idle": 3}      # 한 이슈에 산 세션이 여럿이면 앞의 것이 이긴다(상태 표의 차례)

# 이 조각을 싣는 화면이 `<style>{autorepair.CSS}</style>` 로 한 번 싣는다
CSS = ui.AUTOREPAIR_CSS


# ── 산 세션 ───────────────────────────────────────────────────────────

def session_job(name):
    """배치 세션 이름에서 잡 키 — `batch-edge-push` 는 `edge-push`, 배치 세션이 아니면 빈 글."""
    name = str(name or "")
    return name[len(BATCH_HEAD):] if name.startswith(BATCH_HEAD) else ""


def read_live():
    """등록부의 산 세션(예비 프로세스는 뺀다). 못 읽으면 None — 「없다」가 아니라 「모른다」다."""
    try:
        return [r for r in sessguard.registry_rows() if not sessionlist._is_spare(r)]
    except sessguard.RegistryError:
        return None


def _at(now):
    """지금 시각을 시간대 없는 지역 시각으로 — `tracker._now()` 꼴 글도 받는다."""
    if now is None:
        return _dt.datetime.now()
    return _dt.datetime.fromisoformat(now[:19]) if isinstance(now, str) else now


def _since(then, now):
    return max(0, int((now - then).total_seconds() // 60))


def _mins(ms, now):
    """epoch 밀리초 뒤 몇 분인가 — 등록부에 시각이 없으면(0) None."""
    return _since(_dt.datetime.fromtimestamp(ms / 1000), now) if ms else None


def _state(row, job):
    """산 세션의 (상태, 글로 물었나). 계정 한도로 선 세션은 물은 것이 아니라 쉬는 것이다."""
    import batch
    status = row["status"]
    if transcript.perm_wait(status, row.get("waiting_for")):
        return "perm", False
    if status == "busy" and job.get("state") == "working":
        return "run", False
    if batch._limit_stopped(row["sid"]):
        return "idle", False
    if status == "waiting":
        return "ask", False
    if status != "idle":
        return "run", False
    if job.get("tempo") == "blocked":       # 글로 물은 세션은 등록부에 `idle` 로만 남는다
        return "ask", True
    if "local_agent" in ((job.get("inFlight") or {}).get("kinds") or []):
        return "run", False                 # 하위 에이전트를 기다린다
    return "idle", False


def _sess(row, now):
    """등록부 행 → Sess, 끝난 세션이면 None. `mins` 는 일하면 시작부터, 아니면 그 상태가 된 때부터다(모르면 None)."""
    job = sessionlist.job_state(row["bg"])
    job = job if isinstance(job, dict) else {}
    if job.get("state") in ENDED:
        return None
    state, soft = _state(row, job)
    return {"bg": row["bg"], "sid": row["sid"], "state": state, "soft": soft,
            "mins": _mins(row.get("started_at") if state == "run" else row.get("status_at"), now),
            "href": sessionref.get().href(row["sid"]) or ""}


def job_sessions(live, now):
    """잡 키 → 그 잡이 띄운 산 세션(Sess). 한 잡에 여럿이면 가장 나중에 뜬 것이다. 등록부를 못 읽었으면(`live` 가 None) 비었다."""
    now, out = _at(now), {}
    for row in sorted(live or (), key=lambda r: r.get("started_at") or 0):
        key = session_job(row.get("name"))
        got = _sess(row, now) if key else None
        if got:
            out[key] = got
    return out


# ── 판정 ──────────────────────────────────────────────────────────────

def _tail(mins):
    return "" if mins is None else f" · {sessionlist.dur_text(mins)}"


def judge(*, issue_state, age, sess, known, asked, reqs, launched, auto):
    """자동 수리 이슈 하나의 (상태, 글, 막힌 까닭). 까닭이 비면 막힘이 아니다. 위에서부터 먼저 맞는 것이 이긴다.

    `age` 는 이슈를 만든(닫혔다 재발했으면 다시 연) 뒤 분, `sess` 는 수리 세션(Sess 또는 None), `known` 은 등록부를 읽었나, `asked` 는 열린 결정이 있나,
    `reqs` 는 그 이슈의 머지 요청 `(번호, 상태)` 등록 순(마지막 재발보다 먼저 머지된 것은 뺀다), `launched` 는 이번 회차에 수리 세션이 뜬 적 있나, `auto` 는 켜진 수리 잡이 있나다."""
    def stuck(state, why):
        return state, f"막힘 · {why}", why
    st, mins = (sess["state"], sess["mins"]) if sess else ("", None)
    waits = next((n for n, s in reversed(reqs) if s in tracker.MERGE_OPEN_STATES), None)
    if st == "perm":
        return stuck("perm", sessionlist.PERM_WORD)
    if st == "run":
        return "run", "수리 중" + _tail(mins), ""
    # 머지를 올리고 「기다린다」고 적은 세션도 글로 물은 것으로 잡힌다 — 큐가 들고 있는 동안은 머지를 기다리는 것이다(이슈 #20142)
    if asked or st == "ask" and not (sess.get("soft") and waits):
        return "ask", "답 기다림", ""
    if waits:
        return "merge", f"머지 기다림 · 큐 {waits}", ""
    if reqs and reqs[-1][1] == "merged":
        return "landed", "고침 들어감 · 다음 점검 기다림", ""
    if st == "idle":
        if mins is not None and mins > STUCK_IDLE_MIN:
            return stuck("idle_over", f"수리 세션이 {sessionlist.dur_text(mins)}째 멈춤")
        return "idle", "수리 세션 쉬는 중" + _tail(mins), ""
    if issue_state == "hold":
        return "hold", "보류", ""
    if not launched and (auto or age <= LAUNCH_GRACE_MIN):
        return "wait", "수리 기다림", ""
    if not known:
        return "unread", "수리 세션을 못 물어봄", ""
    if launched:
        return stuck("over", "수리 세션이 끝났는데 안 고쳐짐")
    return stuck("none", "수리 세션이 안 뜸")


# ── 읽기 ──────────────────────────────────────────────────────────────

def _job_place(homes, jid):
    """그 잡 줄로 가는 경로 — 설정 화면 머지 큐 카드 몫이면 그 카드, 아니면 배치 화면."""
    import batch
    home = homes.get(jid)
    return batch._back_loc(home, job=jid) if home else f"/batch?job={jid}#job-{jid}"


def _repair_jobs(conn):
    """카탈로그의 수리 잡(`repair_tag` 가 있는 항목) 가운데 잡 행이 있는 것. 지운 잡은 줄이 설 자리가 없어 빠진다."""
    import batch
    homes = batch.job_homes(conn)           # 플러그인 잡을 먼저 싣는다 — tick 에서는 그 전의 `CATALOG` 에 수리 잡이 없다
    states = batch.job_states(conn)["key"]
    out = []
    for key, item in batch.CATALOG.items():
        row = batch.job_by_key(conn, key) if item.get("repair_tag") else None
        if row is None or row["catalog_key"] != key:
            continue
        st = states.get(key) or {}
        owner = item.get("owner")
        out.append({"key": key, "id": row["id"], "tag": item["repair_tag"], "follows": item.get("follows") or "",
                    "repo": owner if isinstance(owner, str) else "", "on": bool(st.get("enabled") and st.get("when")),
                    "place": _job_place(homes, row["id"])})
    return out


def job_href(conn, job):
    """잡 키 → 그 잡 줄로 가는 관제소 경로. 자동 수리 이슈가 없는 배치 세션의 알림이 갈 곳이다. 모르는 잡이면 배치 화면."""
    import batch
    row = batch.job_by_key(conn, job)
    return _job_place(batch.job_homes(conn), row["id"]) if row else "/batch"


def _by_issue(conn, sql, iids, *args):
    out = {}
    for r in conn.execute(sql.format(ids=",".join("?" * len(iids))), [*iids, *args]):
        out.setdefault(r["issue_id"], []).append(r)
    return out


def _launches(conn, jid):
    """그 잡이 세션을 띄운 시각들."""
    return [str(r["at"])[:19] for r in tracker.batch_runs(conn, limit=_RUN_SCAN, job_id=jid) if tracker.launch_bg_id(r["detail"])]


def _lead_sess(live, lead, raised):
    """따르는 잡의 세션이 이 빨강을 고치는 중이면 그 Sess. 일하고 있고, 빨강이 선 때(`raised`)에 이미 떠 있던 세션만이다 — 그 뒤
    정해진 시각에 뜬 세션은 제 일을 하는 것이라, 치면 막힌 줄이 잠깐씩 풀렸다 다시 막힌다. 뜬 시각을 모르면 친다."""
    if not lead or lead["state"] != "run":
        return None
    ms = next((x.get("started_at") for x in live if x["bg"] == lead["bg"]), 0)
    return lead if not ms or _dt.datetime.fromtimestamp(ms // 1000) <= raised else None


def lines(conn, *, live, now):
    """열린 자동 수리 이슈마다 Line 하나, 만든 순. `live` 는 `read_live()` 의 값이다."""
    now = _at(now)
    issues = conn.execute("SELECT id, title, tags, state, created FROM issue_task WHERE state<>'done'"
                          " AND (','||tags||',') LIKE ? ORDER BY created, id", (f"%,{tracker.REPAIR_TAG},%",)).fetchall()
    if not issues:
        return []
    iids = [r["id"] for r in issues]
    origins = sessguard.BOUND_ORIGINS
    bound = _by_issue(conn, "SELECT issue_id, bg_id, claude_sid, created, origin, moved_at FROM issue_session WHERE issue_id IN ({ids}) AND bg_id<>''"
                      f" AND origin IN ({','.join('?' * len(origins))}) ORDER BY created DESC, id DESC", iids, *origins)
    reqs = _by_issue(conn, "SELECT issue_id, id, state, updated FROM merge_request WHERE issue_id IN ({ids}) ORDER BY id", iids)
    asks = tracker.open_decision_counts(conn)
    again = tracker.log_lines_like(conn, iids, _AGAIN_HEADS)
    jobs = _repair_jobs(conn)
    of_job = job_sessions(live, now)
    launches = {}
    out = []
    for r in issues:
        iid, tags = r["id"], set((r["tags"] or "").split(","))
        repo = repos.tag_repo(r["tags"]) or repos.repo_key_for(conn, iid)
        if repo in ("", repos.NO_REPO):
            repo = config.SELF_REPO[0]      # 저장소를 모르는 빨강도 자리가 있어야 한다 — 관제소의 「main 점검」
        job = next((j for j in jobs if j["tag"] in tags and j["repo"] in ("", repo)), None)
        born = str(r["created"])[:19]
        logs = [(str(at)[:19], text) for at, text in again.get(iid, ())]
        last = max((at for at, _text in logs), default="")
        # 두 때를 합치지 않는다 — 닫힌 뒤 재발만 수리 세션을 새로 띄운다. 열린 채 재발한 것까지 여기서 자르면 안 올 세션을 「수리 기다림」으로 기다린다
        since = max((at for at, text in logs if text.startswith(_REOPEN_HEAD)), default=born)
        mine = bound.get(iid, [])
        cands = [_sess(x, now) for s in mine for x in live or () if x["bg"] == s["bg_id"]
                 or s["claude_sid"] and x["sid"] == s["claude_sid"]]
        launched = any(str(s["created"])[:19] >= since for s in mine)
        if job:
            cands.append(of_job.get(job["key"]))
            if job["id"] not in launches:
                launches[job["id"]] = _launches(conn, job["id"])
            launched = launched or any(at >= since for at in launches[job["id"]])
        waits = movedrow.waits(mine)         # 다른 PC 로 옮겼고(이슈 #20676) 새 수리 세션을 관제소가 띄운다
        sess = min((s for s in cands if s), key=lambda s: _RANK[s["state"]], default=None)
        if sess is None and job:
            sess = _lead_sess(live, of_job.get(job["follows"]), _at(max(born, last)))
        # 재발보다 먼저 들어간 고침은 그 빨강을 못 고친 것이다
        fixes = [(q["id"], q["state"]) for q in reqs.get(iid, ()) if not (last and q["state"] == "merged" and str(q["updated"])[:19] <= last)]
        state, word, why = judge(
            issue_state=r["state"], age=_since(_at(since), now), sess=sess, known=live is not None,
            asked=bool(asks.get(iid)), reqs=fixes, launched=launched and not waits,
            auto=waits or bool(job and job["on"]))
        out.append({"iid": iid, "title": r["title"], "job": job["key"] if job else "", "repo": repo, "state": state, "word": word,
                    "stuck": bool(why), "why": why, "sess": sess, "place": job["place"] if job else ""})
    return out


def place_href(line):
    """그 줄이 선 자리로 가는 관제소 경로(접두 없음). 맞는 잡이 없으면 머지 큐 화면의 그 저장소 「main 점검」이다 —
    저장소를 실어 보낸다. 안 실으면 다른 저장소를 보던 폰에서는 그 자리가 없는 화면이 열린다."""
    return line["place"] or main_href(line["repo"])


def main_href(repo):
    """머지 큐 화면의 그 저장소 「main 점검」 자리."""
    return scope.list_url("/merge", repo) + f"#main-{repo}"


# ── 그리기 ────────────────────────────────────────────────────────────
# 폰 시트가 조각을 통째로 복제하므로 id 를 두지 않는다.

_STUCK_ICON = "report_problem"
_ICONS = {"run": "progress_activity", "ask": "contact_support", "merge": "merge", "landed": "check_circle", "idle": "pause_circle",
          "hold": "pause_circle", "wait": "schedule", "unread": "info"}
_SESS_WORDS = {"run": "세션 도는 중", "idle": "세션 쉬는 중", "ask": "세션이 답 기다림"}


def _mark(state, word, stuck):
    return (f'<span class="ar-st ar-{"stuck" if stuck else state}">{ui.icon(_STUCK_ICON if stuck else _ICONS[state])}'
            f'<span>{ui.esc(word)}</span></span>')


def _talk(sess):
    if not sess or not sess["href"]:
        return ""
    return f'<a class="ar-talk" href="{ui.addr(ui.esc(sess["href"]))}">{ui.icon("chat")}대화 열기</a>'


def session_html(sess):
    """산 세션 표지와 대화 링크. 세션이 없으면 빈 글, 세션 제공자가 없으면 표지만이다."""
    if not sess:
        return ""
    stuck = sess["state"] == "perm"
    word = f"막힘 · {sessionlist.PERM_WORD}" if stuck else _SESS_WORDS[sess["state"]] + _tail(sess["mins"])
    return f'<span class="ar-ses">{_mark(sess["state"], word, stuck)}{_talk(sess)}</span>'


def line_html(line):
    """자동 수리 이슈 한 줄 — 「#번호 제목 · 상태 · 수리 세션」."""
    iid = int(line["iid"])
    return (f'<div class="ar-line"><a class="ar-iss" href="{ui.base()}/issues/{iid}" title="{ui.esc(line["title"])}">#{iid} {ui.esc(line["title"])}</a>'
            f'{_mark(line["state"], line["word"], line["stuck"])}{_talk(line["sess"])}</div>')
