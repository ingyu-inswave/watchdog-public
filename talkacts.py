"""talkacts — 대화 화면 ⋮ 메뉴의 서버 몸통(이슈 #20061).

라우트(`POST /issues/<id>/talk/<op>`)가 부르는 `act` 하나가 세 조작을 가른다 — 고정(`pin`), 다음 회차 모델(`model`),
되돌리기(`model-undo`). 응답은 모두 `(코드, dict)` 이고 오류는 `{"error": 글}` 이다.

- 고정 해제는 그 행의 구성원 any 로 보이는 고정을 전부 푼다(`issues.handle_pin` 의 `on=0` 과 같은 자, 결정 5). 푼 이슈의 `pin_rank`
  는 응답 `ranks` 에 담아 보낸다 — 해제가 `pin_rank` 를 지우니(`tracker.set_pinned`) 되돌리기(다시 고정)가 그 차례를 실어
  보낼 수 있어야 끌어 둔 차례가 남는다(결정 23).
- 「다음 회차 모델」은 이슈의 `launch_model`·`launch_effort` 두 칸만 쓴다(결정 10). 둘 다 빈 값이면 예약을 푼다(예약 전이 빈 값이던 되돌리기 몫 — 「다음 회차도 지금 모델」은 값을 실어 보낸다, 빈칸 11). 조정
  이슈는 이 칸을 안 쓰므로(`issues._coord_launch`) 409 로 거절한다.
- 바꾼 일은 이슈 로그에 `[모델] …` 한 줄로 남기고(`TAG`) 흐름 화면이 그 줄을 읽는다(`flow_text`).
- 되돌리기는 이슈 값을 전 값으로 쓰고, 지금 세션을 바꿨던 경우(`sid`)에는 세션의 respawn 옵션도 전 값(`fm`·`fe`)으로 돌린다.
  산 세션의 옵션은 건드리지 않는다(`live`) — 돌고 있는 일을 흔들지 않는다(빈칸 13). 빈 값은 「지운다」는 뜻이라 칸이 **있는지**로
  가른다(`'fm' in fields`).
"""
import sqlite3

import claude_run
import driver
import sessionchat
import tracker

TAG = "[모델]"
OPS = ("pin", "model", "model-undo")
COORD_NO = "조정 이슈는 모델을 고르지 않는다 — 이슈 조정자 호출은 이슈 값을 안 쓴다"
BAD_MODEL = "모델이나 effort 값이 아니다"
NO_ISSUE = "없는 이슈다"
NO_OP = "없는 조작이다"
NOT_MINE = "이 이슈의 세션이 아니다"


def label(model, effort):
    """`Sonnet high` — 이름 글자와 effort 를 빈 것 빼고 공백으로 잇는다. 둘 다 비면 「정하지 않음」."""
    parts = [p for p in (model and driver.label(model), effort) if p]
    return " ".join(parts) if parts else "정하지 않음"


def ro(text):
    """조사 「로/으로」 — `medium`·`Sonnet` 으로 끝나는 라벨만 `으로`, 그 밖(`high`·`Opus`·`max` 등)은 `로`."""
    return text + ("으로" if text.endswith(("medium", "Sonnet")) else "로")


def flow_text(log_text):
    """`[모델] …` 로그 줄 → 흐름 화면 글. 그 줄이 아니면 None."""
    if not (log_text or "").startswith(TAG + " "):
        return None
    rest = log_text[len(TAG) + 1:]
    return "모델 " + rest if rest.startswith("되돌림") else "모델 바꿈 · " + rest


def _one(fields, key):
    return (fields.get(key) or [""])[0]


def _valid(model, effort):
    """둘 다 목록 안이다."""
    return driver.model_ok(model) and driver.effort_ok(effort)


def _blank_or_listed(model, effort):
    return (model == "" or driver.model_ok(model)) and (effort == "" or driver.effort_ok(effort))



def pin(conn, iid, on, rank=""):
    """고정(`on=1`, `rank` 가 숫자 글이면 그 차례로)·해제(`on=0` — 그 이슈를 진 목록 행의 고정 구성원 전부)."""
    if tracker.get(conn, iid) is None:
        return 404, {"error": NO_ISSUE}
    if on == "1":
        tracker.set_pinned(conn, iid, 1)
        if rank.isascii() and rank.isdigit():
            tracker.set_pin_rank(conn, iid, int(rank))
        return 200, {"ok": True, "pinned": True, "ids": [iid], "ranks": {}}
    if on == "0":
        ranks = tracker.unpin_chain(conn, iid)
        return 200, {"ok": True, "pinned": False, "ids": list(ranks), "ranks": {str(k): v for k, v in ranks.items()}}
    return 400, {"error": "on 은 0 이나 1 이다"}


def _write(conn, iid, model, effort):
    """이슈 두 칸을 쓰고 전 값 `{"model","effort"}` 를 돌려준다."""
    row = tracker.get(conn, iid) or {}
    prev = {"model": row.get("launch_model") or "", "effort": row.get("launch_effort") or ""}
    tracker.set_launch_preset(conn, iid, model=model, effort=effort)
    return prev


def set_next(conn, iid, model, effort):
    """다음 회차 모델 — 둘 다 빈 값이면 예약을 푼다."""
    if (model or effort) and not _valid(model, effort):
        return 400, {"error": BAD_MODEL}
    row = tracker.get(conn, iid)
    if row is None:
        return 404, {"error": NO_ISSUE}
    if tracker.has_coord_tag(row["tags"]):
        return 409, {"error": COORD_NO}
    prev = _write(conn, iid, model, effort)
    now = label(model, effort)
    tracker.add_log(conn, iid, f"{TAG} 다음 회차 {now}")
    return 200, {"ok": True, "label": now, "prev": prev}


def write_now(conn, iid, model, effort, was):
    """「지금 세션」을 바꾼 뒤 이슈 값도 같이 쓰고 기록 줄을 남긴다 — 검증은 부르는 쪽이 한다. 전 값을 돌려준다."""
    prev = _write(conn, iid, model, effort)
    now = label(model, effort)
    tracker.add_log(conn, iid, f"{TAG} {was} → {now} (지금 세션)" if was else f"{TAG} {now} (지금 세션)")
    return prev


def undo(conn, iid, fields, *, registry):
    """되돌리기 — 이슈 값을 전 값(`model`·`effort`)으로, 세션을 바꿨다면(`sid`) 세션 옵션도 전 값(`fm`·`fe`)으로.
    `session` 은 `none`(세션 안 건드림)·`restored`·`live`(산 세션이라 안 건드림)·`unknown`(등록부를 못 읽음)·`failed`·
    `unsure`(다른 PC 에 시키고 답을 못 들어 고쳤는지 모른다)."""
    model, effort = _one(fields, "model"), _one(fields, "effort")
    fm, fe = _one(fields, "fm"), _one(fields, "fe")
    sid = _one(fields, "sid")
    if not _blank_or_listed(model, effort):
        return 400, {"error": BAD_MODEL}
    row = tracker.get(conn, iid)
    if row is None:
        return 404, {"error": NO_ISSUE}
    if tracker.has_coord_tag(row["tags"]):
        return 409, {"error": COORD_NO}
    session = "none"
    if sid:
        mine = next((s for s in tracker.sessions_for(conn, iid) if s.get("claude_sid") == sid), None)
        if mine is None:
            return 400, {"error": NOT_MINE}
        bg = mine.get("bg_id") or sid[:8]
        if registry is None:
            session = "unknown"
        elif sessionchat._reg_of(registry, sid, bg):
            session = "live"
        elif "fm" in fields or "fe" in fields:
            # 저장 옵션의 전 값이 목록 밖(CLI 가 쓴 `opus[1m]` 등)이면 세션 옵션만 못 되돌린다 — 이슈 값까지 400 으로 막지 않는다
            ok = (_blank_or_listed(fm, fe) and driver.fit(driver.CLAUDE, fm, fe) == (fm, fe)       # Claude 의 저장 옵션이다
                  and claude_run.set_respawn_opts(bg, fm or None, fe or None))
            session = "restored" if ok else "unsure" if ok is None else "failed"
    _write(conn, iid, model, effort)
    tracker.add_log(conn, iid, f"{TAG} 되돌림 · {label(model, effort)}")
    return 200, {"ok": True, "session": session}


def act(conn, iid, op, fields, *, registry):
    """라우트 몸통 — 조작 이름으로 가른다."""
    if op not in OPS:
        return 404, {"error": NO_OP}
    try:
        return _act(conn, iid, op, fields, registry=registry)
    except sqlite3.Error as e:          # DB 잠금 등 — 「관제소에 닿지 않았다」가 아니라 원인을 적는다(`handle_pin` 의 `_db_fail`)
        return 500, {"error": "관제소 DB 오류 — " + (str(e) or e.__class__.__name__)}


def _act(conn, iid, op, fields, *, registry):
    if op == "pin":
        return pin(conn, iid, _one(fields, "on"), _one(fields, "rank"))
    if op == "model":
        return set_next(conn, iid, _one(fields, "model"), _one(fields, "effort"))
    return undo(conn, iid, fields, registry=registry)


def relaunch_kind(conn, iid, issue, *, registry, now):
    """대화 ⋮ 에 「다시 띄우기」(`next`)나 「띄우기」(`launch`)가 서는가(이슈 #20061) — 회차가 없으면 열린 이슈만 `launch`,
    회차가 있으면 다음 회차 후보(`sessionlist.next_round_ok`)일 때 `next`, 그 밖은 빈 글. 조각은 회차가 없어도 빈 글이다. 등록부를 못 읽었으면(`registry`
    가 None) 산 세션을 모르니 빈 글이다. `POST /sessions/launch` 의 서버 게이트도 이 판정을 쓴다 — 갈래 규칙이 하나다."""
    import sessionlist     # 함수 안 — sessionlist 가 이 모듈을 함수 안에서 싣는다(대칭)
    if registry is None:
        return ""
    import forcerelay      # 함수 안 — forcerelay 가 issues 를 거쳐 이 모듈을 싣는다
    fr = forcerelay.stage_of(conn, iid)
    if fr and fr.get("round") and fr["st"] == "failed" and not any(r["bg"] in {s.get("bg_id") for s in tracker.sessions_for(conn, iid)} for r in registry):
        return "next"      # 대화에서 보낸 글의 새 회차가 안 떴다(이슈 #20808) — 닫힌 이슈라도 받아 둔 글이 기다린다
    rounds = sessionlist.rounds_of(conn, iid)
    if not rounds:
        # 조각(`kind='idea'`)은 이슈가 아니다 — 승격 없이 세션만 붙으면 어느 화면에서도 못 닿는다(`handle_session_launch`
        # 가 거절하는 자리, #354). 인박스에서 승격해 띄운다
        if issue["state"] == "done" or issue.get("kind") == "idea":
            return ""
        return "launch"
    return "next" if sessionlist.next_round_ok(conn, iid, issue, rounds, registry=registry, now=now) else ""
