"""한도로 선 세션 깨우기(이슈 #20275 설계 5.6) — 활성 계정에 여유가 생기면 계정 한도 줄로 멈춘 세션을 깨운다.

배치 10분 tick 이 `resume_on_acct` 바로 앞에서 부른다. 이 모듈은 **판정과 흐름**만 든다 — 산 세션에 글을 넣고(`post_live`),
꺼진 세션을 이어 띄우고(`resume`), 이슈 로그·알림을 남기는 부수효과는 모두 인자라 시험이 가짜로 돈다(`batch` 를
import 하면 순환이다. 진짜 호출은 batch 가 넘긴다. `sessguard` 는 묶음 출처 표 `BOUND_ORIGINS` 만 쓴다).

- 언제: `launch.limit_wake` 가 `off` 가 아니고, 활성 계정의 주간·5시간이 둘 다 기준(자동 전환 기준 `switch_pct`, 꺼져 있으면
  `launch.acct_floor`) 밑일 때. 사용량을 모르면(스냅숏 없음·낡음) 아무것도 안 한다.
  5시간 사용을 모르면(5시간 칸이 없는 옛 꼴 스냅숏) 주간만 보고, 그때 5시간 한도로 선 세션은 깨우지 않는다(다시 설 수 있다).
- 누구를: 마지막 assistant 줄이 한도 글이나 로그인 끊김 글인 세션(`transcript.limit_case`). 사람 터미널 세션(`kind=interactive`)은 뺀다.
  이슈 세션은 그 이슈의 가장 새 묶음 세션(`sessguard.BOUND_ORIGINS`)일 때만이다 — 더 새 회차가 넘겨받은 옛 세션은 뺀다.
  배치가 띄운 세션은 `launch.limit_wake_batch` 가 켜져 있을 때만, 잡 행에 `limit_wake: False` 가 달린 잡(`skip_jobs_of`)의 것은 늘 뺀다.
- 되풀이 막이: 같은 세션은 같은 한도 줄(uuid)로 한 번만 깨운다(깨운 기록 `config.LIMIT_WAKE_PATH`, 8일 보관). 같은 세션은 하루
  3번(**실패한 시도 포함**)까지고 넘으면 그 이슈 로그에 한 줄을 남기고 사람에게 넘긴다. 한도 글이 7일보다 오래면 건너뛴다.
  실패한 시도는 「깨운 줄」이 아니라서 다음 tick 에 다시 하되, 하루 상한이 되풀이 로그를 막는다.
  떴는지 모르는 것은 실패가 아니라 깨운 것으로 적는다 — 저절로 다시 하면 둘이 뜰 수 있다.
- 다른 PC(이슈 #20676): 닿는 PC 의 세션은 부탁으로 깨운다. 길이 닫혔거나 그새 살아난 세션은 아무것도 안 적고 다음 tick 에 다시 본다.
  여유, 전환한 때, 깨우는 글의 계정은 세션이 있는 PC 의 것이다(`acctroom` 의 `pcs`). 그 PC 의 계정을 모르면 거기 것은 안 깨운다.
- 한 tick 의 몫: 산 세션 글은 모두, 이어 띄우기는 5건까지(`RESUME_PER_TICK` — 한 건이 20초까지 걸려 배치 tick 3분 안에 끝내려고).
- 로그인 끊김(이슈 #20290, 설계서 4.3): 마지막 assistant 줄이 `Please run /login` 오류인 세션(`transcript.login_hit`, 후보 `hit["why"]
  == "login"`)은 끊긴 뒤 이 머신 로그인이 바뀌었고(`switched_at` > 끊긴 시각) 지금 활성 계정에 오류·재로그인 표시가 없을 때만
  깨운다 — 깨우기 설정이 `any` 여도 `after_switch` 비교를 쓴다(같은 계정 그대로면 헛 깨우기다). 여유 문턱은 한도 갈래만 본다 —
  여유가 없으면 한도 글로 다시 서고 그때부터 한도 갈래가 맡는다. 하루 상한·깨운 기록은 한도 깨우기와 같다.
- 알림: `card` 가 주어지면 끝에 `notify("limit_wake", …)` 대신 `card(결과)` 를 부른다 — 한 판에 카드 하나(`limitcard.after_wake`)."""
import datetime
import json
import os
import time
from typing import NamedTuple

import acctroom
import defaults
import launchgate
import movedrow
import sessguard
import tracker
import transcript

DAILY_WAKE_CAP = 3                  # 세션당 하루 깨우기(실패 포함)
RESUME_PER_TICK = 5                 # tick 당 이어 띄우기
MAX_AGE_S = 7 * 86400               # 한도 글이 이보다 오래면 건너뛴다(주간 창이 7일이다)
KEEP_S = 8 * 86400                  # 깨운 기록 보관

WAKE_TEXT = ("[관제소] 계정 한도로 멈췄던 세션을 깨운다 — 지금 이 머신 로그인은 {acct}이다. "
             "멈춘 자리에서 이어라.")
LOGIN_WAKE_TEXT = WAKE_TEXT.replace("계정 한도로 멈췄던", "로그인이 끊겨 멈췄던")     # 로그인 끊김 갈래(설계서 4.3)


def threshold(room, floor):
    """깨우기 기준 % — 자동 전환 기준(`switch_pct`)이 서 있으면 그것, 아니면 계정 여유 기준(`launch.acct_floor`). 둘 다 0 이면 0."""
    pct = room.get("switch_pct") or 0
    return pct if pct > 0 else (floor or 0)


def has_room(room, thr):
    """주간·5시간 사용이 둘 다 `thr` 미만인가. `thr` 가 0 이면 늘 거짓(끔). 주간을 모르면 거짓, 5시간을 모르면 주간만 본다."""
    if thr <= 0 or room.get("weekly") is None or room["weekly"] >= thr:
        return False
    session = room.get("session")
    return session is None or session < thr


def skip_jobs_of(catalog):
    """깨우지 않을 잡 키 — 잡 행에 `limit_wake: False` 표지가 달린 것. 잡 이름은 코드가 아니라 표지가 정한다."""
    return {k for k, item in (catalog or {}).items() if isinstance(item, dict) and item.get("limit_wake") is False}


# ---- 상태 파일 -----------------------------------------------------------------

def load_state(path, now):
    """`{"woken": [{"sid","uuid","at", ...}]}` — 8일 지난 것과 꼴이 깨진 항목은 버린다. 없음·깨짐이면 빈 상태."""
    try:
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
    except (OSError, ValueError):
        return {"woken": []}
    rows = data.get("woken") if isinstance(data, dict) else None
    keep = []
    for w in rows if isinstance(rows, list) else []:
        if (isinstance(w, dict) and isinstance(w.get("sid"), str) and isinstance(w.get("uuid"), str)
                and isinstance(w.get("at"), (int, float)) and not isinstance(w.get("at"), bool)
                and now - w["at"] <= KEEP_S):
            keep.append(w)
    return {"woken": keep}


def save_state(path, state):
    """임시 파일 → `os.replace` 로 적는다(쓰다 만 파일을 남기지 않는다)."""
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    tmp = f"{path}.{os.getpid()}.tmp"
    try:
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(state, f, ensure_ascii=False)
        os.replace(tmp, path)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


# ---- 판정 ----------------------------------------------------------------------

def _hit_epoch(hit):
    """한도 줄의 시각(기록의 UTC 글) → epoch 초. 못 읽으면 None."""
    at = (hit or {}).get("at")
    if not isinstance(at, str) or not at:
        return None
    try:
        return datetime.datetime.fromisoformat(at.replace("Z", "+00:00")).timestamp()
    except ValueError:
        return None


def _line_key(hit):
    """한도 줄을 가르는 값 — uuid, 줄에 없으면 시각."""
    return str((hit or {}).get("uuid") or (hit or {}).get("at") or "")


def _day(epoch):
    return datetime.date.fromtimestamp(epoch)


def _login(c):
    """로그인 끊김 갈래 후보인가(`hit["why"] == "login"`)."""
    return (c.get("hit") or {}).get("why") == "login"


def pick(cands, *, state, mode, switched_at, batch_on, skip_jobs, now, session_known=True, active_error=False, of=None):
    """`(깨울 후보, [(건너뛴 후보, 까닭)])` — 순수. 까닭: `batch_off`·`marked`(잡 표지)·`old`·`before_switch`(`after_switch` 밖)·
    `session_unknown`(5시간 사용을 모르는데 5시간 한도로 섰다)·`login_error`(로그인 끊김인데 활성 계정에도 재로그인 표시)·
    `done`(같은 한도 줄로 이미 깨움)·`cap`(하루 상한)·`later`(이어 띄우기 몫 밖 — 다음 tick)·`dup`(같은 세션이 둘).

    `of(후보)` 를 주면 그 후보의 PC 의 `(switched_at, session_known, active_error)` 다.
    로그인 끊김 후보(`hit["why"] == "login"`)는 `mode` 와 상관없이 `after_switch` 비교를 받는다(설계서 4.3).

    깨울 후보는 산 세션이 먼저고, 꺼진 세션은 앞 `RESUME_PER_TICK` 건만이다. cwd 를 모르는 꺼진 세션은 몫에 세지 않는다 —
    어차피 실패로 끝나는 건이 자리를 차지해 뒤의 멀쩡한 세션이 굶으면 안 된다."""
    woken = state.get("woken") or []
    done = {(w["sid"], w["uuid"]) for w in woken if w.get("ok", True)}
    today = _day(now)
    tries = {}
    for w in woken:
        if _day(w["at"]) == today:
            tries[w["sid"]] = tries.get(w["sid"], 0) + 1
    live, dead, skipped, seen = [], [], [], set()
    for c in cands:
        why = None
        hit_at = _hit_epoch(c["hit"])
        if of:
            switched_at, session_known, active_error = of(c)
        if c["sid"] in seen:
            why = "dup"
        elif c["kind"] == "batch" and not batch_on:
            why = "batch_off"
        elif c["kind"] == "batch" and c["job_key"] in skip_jobs:
            why = "marked"
        elif hit_at is not None and now - hit_at > MAX_AGE_S:
            why = "old"
        elif ((mode == "after_switch" or _login(c))
              and (not switched_at or hit_at is None or hit_at >= switched_at)):
            why = "before_switch"
        elif _login(c) and active_error:
            why = "login_error"
        elif not session_known and (c["hit"] or {}).get("window") == "session":
            why = "session_unknown"
        elif (c["sid"], _line_key(c["hit"])) in done:
            why = "done"
        elif tries.get(c["sid"], 0) >= DAILY_WAKE_CAP:
            why = "cap"
        if why:
            skipped.append((c, why))
            continue
        seen.add(c["sid"])
        (live if c["live"] else dead).append(c)
    quota = RESUME_PER_TICK
    picked = list(live)
    for c in dead:
        if c["cwd"]:
            if quota <= 0:
                skipped.append((c, "later"))
                continue
            quota -= 1
        picked.append(c)
    return picked, skipped


# ---- 실행 ----------------------------------------------------------------------

def _one_line(why, n=120):
    return " ".join(str(why).split())[:n]


class _Later(Exception):
    """지금은 못 깨운다 — 실패로 안 세고 다음 tick 에 다시 본다."""


def _wake_dead(c, text, resume):
    """꺼진 세션을 이어 띄운다 → `(셈의 이름, 기록 글)`. 못 띄웠으면 던진다."""
    import sessionchat           # 함수 안 — sessionchat 쪽이 이 모듈을 부르는 batch 를 싣는다
    got = ok, out = sessionchat._call_resume(lambda *a: resume(*a, issue_id=c["issue_id"]), c["sid"], text, c["cwd"], here=not c.get("pc"))
    if isinstance(got, sessionchat.dispatch.Shut):          # 보내는 순간에 길이 닫혔다 — 하루 몫을 안 쓴다
        raise _Later(out)
    if ok is None:
        at = f"{c['pc']} 에서 " if c.get("pc") else ""
        return "unsure", f"{at}떴는지 모름({_one_line(out)}) — 저절로 다시 깨우지 않는다"
    if ok == sessionchat.RUNS:
        raise _Later(out)
    if not ok:
        raise RuntimeError(out)
    return "resume", "이어 띄움"


def _shut(c, e):
    """이 실패가 그 PC 의 길이 닫힌 때문인가."""
    import sessionchat           # 함수 안 — `_wake_dead` 와 같다
    return sessionchat.put_off(e) or bool(sessionchat.shut_why(c["sid"], c["bg"]))


def _active_error(now, pc=""):
    """스냅숏의 활성 행에 오류·재로그인 표시가 있나(`acctroom.rows`). 못 읽으면 거짓 — `active` 가 이미 읽은 뒤라 드물다."""
    snap = acctroom.rows(now=now, pc=pc)
    return any(r.get("active") and r.get("error") for r in (snap or {}).get("rows") or [])


class _View(NamedTuple):
    """한 PC 의 지금 계정."""
    room: dict          # `acctroom.active`
    roomy: bool         # 깨울 만한 여유가 있나
    error: bool         # 다시 로그인해야 하는 계정인가

    @property
    def text(self):
        weekly = self.room["weekly"]
        return self.room["name"] + (f"(주간 {weekly}%)" if weekly is not None else "")


def _views(conn, now):
    """깨울 것이 있을 수 있는 PC → `_View`. 관제소 PC 가 빈 글이다. 여유가 없으면 로그인 끊김 갈래만 남는데, 그것도 전환이 없었거나 활성 계정이 재로그인
    표시면 깨울 것이 없어 뺀다."""
    out, floor = {}, defaults.get(conn, "launch.acct_floor")
    for pc in ("", *acctroom.pcs(now=now)):
        room = acctroom.active(now=now, pc=pc)
        if room is None:
            continue
        roomy = has_room(room, threshold(room, floor))
        error = _active_error(now, pc) if roomy or room["switched_at"] else False
        if roomy or room["switched_at"] and not error:
            out[pc] = _View(room, roomy, error)
    return out


def run(conn, *, now, collect, post_live, resume, check_wake, log_issue, notify, state_path, skip_jobs=frozenset(),
        card=None):
    """한 tick. `(깨운 세션 수, 요약 글)` — 깨운 것이 없으면 `(0, "")`.

    `collect(conn)` → 후보 목록(`collect_live`), `post_live(live, text)` → 승인 창에 걸렸으면 True·들어갔는지 모르면 `"unsure"`(둘 다 다시 깨우지 않는다), `resume(sid, text, cwd, issue_id=)`
    → `(ok, 출력)`, `check_wake(conn, bg)` → 거절 사유(빈 글이면 통과), `log_issue(conn, iid, line)`, `notify(kind, title, body)`.
    `collect` 가 던지면 그대로 올라간다 — 레지스트리를 못 읽은 채 사람 터미널 세션을 가려내지 못하고 깨우면 안 된다.
    `skip_jobs` 는 `skip_jobs_of(batch.CATALOG)` 를 호출부가 넘긴다(이 모듈은 잡 이름을 모른다).

    `card(결과)` 가 주어지면 `notify` 대신 그것을 부른다 — 깨우려 한 것이 있거나 상한이 새로 걸린 tick 마다 한 번. 결과는
    `{"woken", "live", "resume", "held", "unsure"(다른 PC 에서 떴는지 모른다 — `woken` 에 안 든다), "failed", "later", "cap": [sid…], "failed_sids": [sid…], "marked_live", "acct",
    "stuck": [{"sid", "issue_id", "bg", "why": "failed"|"cap"|"unsure"}]}` — `stuck` 은 카드 본문 첫머리(멈춘 것의 이름과 갈 곳)의 재료다."""
    mode = defaults.get(conn, "launch.limit_wake")
    if mode == "off":
        return 0, ""
    views = _views(conn, now)
    if not views:
        return 0, ""

    def view(c):
        return views.get(c.get("pc") or "")
    cands = [c for c in collect(conn) or () if (v := view(c)) and (v.roomy or _login(c))]
    if not cands:
        return 0, ""
    state = load_state(state_path, now)
    picked, skipped = pick(cands, state=state, mode=mode, switched_at=0,
                           batch_on=defaults.get(conn, "launch.limit_wake_batch") == "1",
                           skip_jobs=skip_jobs, now=now,
                           of=lambda c: ((v := view(c)).room["switched_at"], v.room.get("session") is not None, v.error))
    count = {"live": 0, "resume": 0, "held": 0, "unsure": 0, "failed": 0}
    waits = 0
    failed_sids, cap_sids, stuck = [], [], []
    stamp = int(now)
    added = state["woken"]

    def note(c, line):
        if c["issue_id"] is not None:
            log_issue(conn, c["issue_id"], f"[한도 깨우기] {line} — 세션 {c['bg']}, {c.get('pc') or '이 머신'} 로그인 {view(c).room['name']}")

    for c in picked:
        key = _line_key(c["hit"])
        text = (LOGIN_WAKE_TEXT if _login(c) else WAKE_TEXT).format(acct=view(c).text)
        try:
            if c["live"]:
                held = post_live(c["live"], text)
                how = ("unsure" if held == "unsure" and c.get("pc") else "held") if held else "live"
                line = {"unsure": "들어갔는지 모름"}.get(held, "승인 창에 걸림") if held else "산 세션에 글"
            else:
                why = "" if c["cwd"] else "cwd 를 모른다"
                if not why and c["issue_id"] is not None:
                    why = check_wake(conn, c["bg"])
                    if sessguard.waits(why):
                        raise _Later(why)
                if why:
                    raise RuntimeError(why)
                how, line = _wake_dead(c, text, resume)
        except Exception as e:                      # 한 세션의 실패가 나머지를 막지 않는다
            if isinstance(e, _Later) or _shut(c, e):
                waits += 1
                continue
            count["failed"] += 1
            failed_sids.append(c["sid"])
            stuck.append({"sid": c["sid"], "issue_id": c["issue_id"], "bg": c["bg"], "why": "failed"})
            note(c, f"실패: {_one_line(e)}")
            added.append({"sid": c["sid"], "uuid": key, "at": stamp, "ok": False})
            continue
        count[how] += 1
        if how == "unsure":                         # 다른 PC 의 것 — 깨운 것으로 안 세고 알림에 이름과 PC 를 싣는다
            stuck.append({"sid": c["sid"], "issue_id": c["issue_id"], "bg": c["bg"], "why": "unsure", "pc": c.get("pc", "")})
        note(c, line)
        added.append({"sid": c["sid"], "uuid": key, "at": stamp})
    for c, why in skipped:
        if why == "cap":                            # 상한 줄은 한 번만 — 그 한도 줄을 「처리됨」으로 적어 다음 tick 에 안 되풀이한다
            if c["issue_id"] is not None:
                log_issue(conn, c["issue_id"], f"[한도 깨우기 상한] 오늘 {DAILY_WAKE_CAP}번 깨웠다 — 사람이 본다")
            added.append({"sid": c["sid"], "uuid": _line_key(c["hit"]), "at": stamp, "cap": True})
            cap_sids.append(c["sid"])
            stuck.append({"sid": c["sid"], "issue_id": c["issue_id"], "bg": c["bg"], "why": "cap"})
    if picked or cap_sids:
        save_state(state_path, state)
    n = count["live"] + count["resume"] + count["held"]
    later = waits + sum(1 for _, w in skipped if w == "later")
    push = sum(1 for c, w in skipped if w == "marked" and c["live"])
    if card is not None and (any(count.values()) or cap_sids):
        card({"woken": n, **count, "later": later, "cap": cap_sids, "failed_sids": failed_sids, "marked_live": push,
              "acct": ", ".join(dict.fromkeys(view(c).room["name"] for c in picked)) or next(iter(views.values())).room["name"], "stuck": stuck})
    unsure = count["unsure"]
    if not n + unsure:
        return 0, ""
    parts = (f"산 세션 {count['live']} · 이어 띄움 {count['resume']} · 승인 창에 걸림 {count['held']}"
             + (f" · 떴는지 모름 {unsure}" if unsure else "") + f" · 실패 {count['failed']} · 다음으로 미룸 {later}")
    title = f"한도로 선 세션 {n}개를 깨웠다" if n else f"한도로 선 세션 {unsure}개는 깨웠는지 모른다"
    if card is None:
        body = f"({parts})" + (f"\n깨우지 않은 push 세션 {push}" if push else "")
        notify("limit_wake", title, body)
    return n + unsure, f"{title}({parts})"


# ---- 수집 ----------------------------------------------------------------------

def _pc_of(bg):
    """그 잡이 있는 다른 PC, 이 PC 의 것이거나 못 읽었으면 빈 글."""
    try:
        return sessguard.elsewhere(bg=bg)
    except sessguard.RegistryError:
        return ""


def _rooms():
    """새 회차가 자리나 빼 두기를 기다릴 수 있나 — 다른 PC 가 없으면 아니고 SQL 도 없다. 못 읽으면 참이다: 기다릴 까닭은 뒤의 판정이 말한다."""
    try:
        return sessguard.may_block()
    except sessguard.RegistryError:
        return True


def collect_live(conn, *, registry, agents_all, batch_runs=None, catalog, live_of, now=None):
    """실제 후보 수집 — 한도 줄로 끝난 세션 목록(`run` 의 `collect` 로 호출부가 감싸 넘긴다).

    - `registry()` → 산 세션 행(`sessguard.registry_rows`). `kind == "interactive"` 인 사람 터미널 세션은 뺀다. 못 읽어 던지면 그대로 올린다.
    - `agents_all()` → `claude agents --json --all` 행(`id`·`sid`·`cwd`·`kind`). 꺼진 세션의 cwd 와 배치 세션의 bg id → sid 를 푼다.
      못 읽으면(던지면) 산 세션만 깨우고 cwd 를 모르는 꺼진 세션·bg id 만 아는 배치 세션은 이번엔 건너뛴다 — 실패로 세지 않는다.
    - `batch_runs(conn, 잡 키)` → 그 잡이 띄운 bg id 들(기본: `tracker.catalog_launch_ids` 최근 20건).
    - `catalog` → 잡 키 → 잡 행. `action == "session"` 인 잡만 본다.
    - `live_of(conn, iid, only)` → 이슈에 묶인 산 세션 `{bg, sid, sock, status}` 또는 None(`batch._decision_live_session`).

    이슈 세션은 이슈가 없거나 닫혔거나(`done`) 자동 발사 문(`launchgate.block(by="own")`)이 막는 이슈(사람 보류·보관·「사람이 띄울 판」
    표식·기한 넘긴 결정·판 기다림 보류)면 뺀다 — `check_wake`·`resume_claude` 는 그것을 안 보므로 여기서 거른다. 배치 세션은 이슈가 없어 해당 없다.

    배치가 띄운 세션이 이슈에도 붙어 있으면 **배치 몫**이다 — 잡 표지(`limit_wake: False`)를 이슈 쪽으로 돌아 피해 가면 안 된다.
    산 세션이 일하는 중(`busy`)이면 뺀다. 산 것으로 보이는데 소켓이 없으면 깨울 길이 없으니 뺀다(이어 띄우면 둘이 된다).
    닿지 않는 PC 의 세션(이슈 #20676)은 뺀다 — 이어지면 다음 tick 이 잡는다. 닿는 PC 에서 꺼진 세션의 폴더는 거울의 잡 상태에서 오고, 행의 `pc` 가
    그 PC 다."""
    import sessionchat           # 함수 안 — `_wake_dead` 와 같다
    now = time.time() if now is None else now
    if batch_runs is None:
        def batch_runs(c, key):
            return tracker.catalog_launch_ids(c, key, limit=20)
    reg = list(registry())
    interactive = {r["sid"] for r in reg if r.get("kind") == "interactive" and r.get("sid")}
    alive = {x for r in reg for x in (r.get("sid"), r.get("bg")) if x}
    reg_by_sid = {r["sid"]: r for r in reg if r.get("sid")}
    memo = {}

    def agents():
        if "v" not in memo:
            try:
                memo["v"] = list(agents_all())
            except Exception:
                memo["v"] = None
        return memo["v"]

    def agent_of(sid="", bg=""):
        for a in agents() or ():
            if (sid and a.get("sid") == sid) or (bg and a.get("id") == bg):
                return a
        return None

    def hit_of(sid):
        path = transcript.path_sure(sid)
        try:
            if not path or now - os.path.getmtime(path) > MAX_AGE_S:
                return None
        except OSError:
            return None
        return transcript.limit_case(transcript.tail_rows(path))

    def human(sid):
        """사람 터미널 세션인가 — 등록부(이미 읽었다)가 답하면 그것으로 끝이고(`interactive` 는 앞에서 뺐다), 등록부에 없는
        꺼진 세션만 agents 행(서브프로세스, 비싸다)을 본다."""
        if sid in reg_by_sid:
            return False
        a = agent_of(sid=sid)
        return bool(a and a.get("kind") == "interactive")

    def sid_of(bg):
        """배치가 띄운 꺼진 세션의 sid — 이 PC 의 목록에 없으면 거울의 잡 상태에서."""
        return (agent_of(bg=bg) or {}).get("sid") or next((sessionchat.far_job(p, bg=bg)["sid"] for p in [_pc_of(bg)] if p), "")

    def cwd_of(sid, bg, pc):
        return (sessionchat.far_job(pc, sid, bg) if pc else agent_of(sid=sid, bg=bg) or {}).get("cwd") or ""

    out, taken = [], set()
    for key, item in (catalog or {}).items():
        if not isinstance(item, dict) or item.get("action") != "session":
            continue
        for bg in batch_runs(conn, key):
            sid = next((r["sid"] for r in reg if r.get("bg") == bg and r.get("sid")), "") or sid_of(bg)
            if not sid or sid in taken or sid in interactive:
                continue
            hit = hit_of(sid)
            if hit is None or human(sid):
                continue
            taken.update((sid, bg))
            r = reg_by_sid.get(sid)
            if r is not None and r.get("status") == "busy":
                continue
            if r is not None and not r.get("sock"):
                continue
            pc, shut = sessguard.where(sid, bg)
            if shut:
                continue
            live = ({"bg": r.get("bg") or bg, "sid": sid, "sock": r["sock"], "status": r.get("status", "")}
                    if r is not None else None)
            if live is None and not pc and agents() is None:
                continue
            cwd = "" if live else cwd_of(sid, bg, pc)
            if pc and not live and not cwd:
                continue                            # 잡이 없다 — 사람 터미널 세션이다
            out.append({"sid": sid, "bg": bg, "kind": "batch", "issue_id": None, "job_key": key, "live": live, "cwd": cwd,
                        "hit": hit, **({"pc": pc} if pc else {})})
    since = time.strftime("%Y-%m-%dT%H:%M:%S", time.localtime(now - KEEP_S))
    when = "COALESCE(NULLIF(attached_at,''), created)"
    rows = conn.execute(
        f"SELECT issue_id, claude_sid, bg_id, origin, moved_at FROM issue_session WHERE (claude_sid<>'' OR bg_id<>'')"
        f" AND ({when}>=? OR created>=?) ORDER BY {when} DESC, id DESC", (since, since)).fetchall()
    moved = movedrow.gone(rows)                     # 다른 PC 로 옮겨 간 세션(이슈 #20676) — 새 회차가 잇는다
    newest, state = {}, {}                          # 이슈 → 가장 새 묶음 세션의 id 들 · 이슈 → 깨워도 되는가
    for row in rows:
        iid, bg = row["issue_id"], row["bg_id"] or ""
        ids = {x for x in (row["claude_sid"], bg) if x}
        superseded = iid in newest and not (ids & newest[iid])
        if row["origin"] in sessguard.BOUND_ORIGINS:
            newest.setdefault(iid, ids)
        if ids & taken:
            continue
        taken.update(ids)                           # 세션마다 가장 새 이슈 행 하나만 본다(옮겨 간 세션은 새 이슈의 것)
        if superseded or ids & moved:
            continue                                # 이슈를 더 새 세션이 넘겨받았다 — 옛 세션을 깨우면 지난 일을 되풀이한다
        if iid not in state:
            issue = tracker.get(conn, iid)
            state[iid] = not (issue is None or issue["state"] == "done" or launchgate.block(conn, issue, by="own", skip=("room",)))
        if not state[iid]:
            continue                                # 사람이 닫았거나 보류·보관·결정 차단한 이슈는 깨우지 않는다(로그도 안 남긴다 — 매 tick 쌓인다)
        # 여기까지는 행과 이슈 표만 봤다 — 기록 꼬리(512KB)와 agents 행은 거르고 남은 행만 읽는다(최종 리뷰 I3).
        sid = row["claude_sid"] or (agent_of(bg=bg) or {}).get("sid") or ""
        if not sid or sid in interactive or (sid not in ids and sid in taken):
            continue
        taken.add(sid)
        hit = hit_of(sid)
        if hit is None or human(sid):
            continue
        live = live_of(conn, row["issue_id"], {x for x in (sid, bg) if x})
        if live is None and (sid in alive or (bg and bg in alive)):
            continue
        if live is not None and live.get("status") == "busy":
            continue
        if live is None and _rooms() and launchgate.block(conn, tracker.get(conn, iid), by="own"):
            continue                                # 꺼진 세션을 이어 띄우는 것은 새 회차처럼 자리와 빼 두기를 기다린다
        pc, shut = sessguard.where(sid, bg)
        if shut or live is None and not pc and agents() is None:
            continue
        cwd = "" if live else cwd_of(sid, bg, pc)
        if pc and not live and not cwd:
            continue                                # 잡이 없다 — 사람 터미널 세션이다
        out.append({"sid": sid, "bg": (live or {}).get("bg") or bg or (agent_of(sid=sid) or {}).get("id") or sid[:8],
                    "kind": "issue", "issue_id": row["issue_id"], "job_key": "", "live": live,
                    "cwd": cwd, "hit": hit, **({"pc": pc} if pc else {})})
    return out
