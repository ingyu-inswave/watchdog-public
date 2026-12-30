"""멈춘 세션을 사람에게 넘기기(이슈 #20731, 설계서 5.5) — 헛도는 턴을 끊었을 때(`loop`)와 대화를 더 못 줄일 때(`shrink`)다.

부르는 쪽은 감독(`ar_super`)이고, 돌려주는 글은 감독이 세션 기록에 적는다. 헛돈 세션은 이슈에 결정 카드를 올린다. 답은 다른 결정의 답처럼
그 세션으로 돌아가고, 세션이 이미 없으면 `wait:decision` 표식이 새 세션을 띄운다. 카드를 받을 이슈가 없으면 알림만 간다. 어느 쪽이든 알림은
하나다. DB 나 알림이 안 돼도 던지지 않는다 — 턴은 이미 멈췄고 기록의 글은 남아야 한다.

세션이 부른 도구의 이름과 인자는 상자가 쓴 글이다. 한 줄로 줄여 「」 안에 옮기기만 하고, 제목과 알림에는 싣지 않는다. 비밀값 꼴이 있거나
있는지 못 살폈으면 인자를 통째로 뺀다.
"""
import contextlib
import json
import re
import sys

SHOWN_MAX = 160                 # 카드에 싣는 호출의 글자 수
_SCAN_MAX = 4000                # 비밀값을 살피는 앞부분. 보이는 글에 걸친 값이 다 들 만큼이면 된다
TITLE = "세션이 같은 도구 호출을 되풀이해 멈췄다. 어떻게 이을까"
OPTIONS = ("되풀이를 그만두고 다른 방법으로 이어 간다", "기다리던 일이다. 하던 대로 이어 간다")
LOG_HEAD = "[되풀이 멈춤]"


def _say(what, e):
    print(f"[apirun] {what} — {type(e).__name__}: {e}", file=sys.stderr, flush=True)


def shown(name, inp):
    """도구 호출을 사람에게 보일 한 줄. `name` 과 `inp` 는 화면이 아는 이름과 칸이다(`ar_record.tool_call`)."""
    name = name if re.fullmatch(r"[\w.:-]{1,40}", name) else "도구"
    raw = " · ".join(f"{k}: {v if isinstance(v, str) else json.dumps(v, ensure_ascii=False)}" for k, v in inp.items())[:_SCAN_MAX]
    if not raw:
        return name
    try:
        import teampromote
        secret = any(rx.search(raw) for _rule, rx in teampromote._secret_rules())
    except Exception as e:  # noqa: BLE001
        _say("인자에 비밀값이 있는지 못 살폈다", e)
        return f"{name} (인자를 살피지 못해 싣지 않는다)"
    if secret:
        return f"{name} (인자에 비밀값 꼴이 있어 싣지 않는다)"
    text = " ".join("".join(c if c.isprintable() else " " for c in f"{name} · {raw}").split())
    return text if len(text) <= SHOWN_MAX else text[:SHOWN_MAX] + "…"


def _db():
    import tracker
    return contextlib.closing(tracker.connect())


def _issue(conn, sid):
    """→ (알림이 가리킬 열린 이슈나 대화의 번호 또는 None, 카드를 올려도 되나)."""
    import ar_rules
    import tracker
    rows = ar_rules.issues(conn, sid[:8])
    found = ar_rules._hook("asktext", "lib").target(rows)
    main = found[1] if found else rows[0] if rows else None
    if main is None or main["state"] == "done":
        return None, False
    return main["id"], found is not None and not tracker.is_ask(conn, main["id"])


def _card(conn, iid, body):
    """결정 카드를 올린다 → (결정 번호, 주소). 같은 이슈에서 답을 기다리던 같은 카드는 내린다. 둘이 서면 하나에 답해도 세션이 안 깬다."""
    import tracker
    old = [d for d in tracker.unanswered_decisions(conn, iid) if d["title"] == TITLE]
    did = tracker.add_decision(conn, iid, title=TITLE, body=body, options=OPTIONS)
    addr = f"{iid}.{tracker.get_decision(conn, did)['seq']}"
    try:
        tracker.add_issue_tag(conn, iid, tracker.WAIT_DECISION_TAG)
        for d in old:
            tracker.set_decision_state(conn, d["id"], "dropped", expect_state="open")
        tracker.add_log(conn, iid, f"{LOG_HEAD} 결정 {addr} 로 물었다", src=("direct", "ar_halt"))
    except Exception as e:  # noqa: BLE001 — 카드는 섰다
        _say("카드에 딸린 것을 못 적었다", e)
    return did, addr


def _alert(sid, s, iid, body, gist, dedup):
    """카드 없이 알림만."""
    import config
    import notify
    try:
        path = f"/issues/{iid}/talk#s-{sid[:8]}" if iid is not None else f"/sessions?s={sid[:8]}"
        notify.emit("blocked", f"⛔ {gist}", body=body, url=config.console_url(config.OPS_SVC_BASE, path), prio=4, tags=["no_entry"],
                    issue_id=iid, dedup=dedup, burst=False, about="" if iid is not None else f"세션 {s['name']}", gist=gist)
    except Exception as e:  # noqa: BLE001
        _say("알림을 못 보냈다", e)


def loop(sid, s, name, inp, n, turn=""):
    """같은 호출 `n` 번에 턴을 끊은 뒤 부른다 → 기록에 적을 글. `s` 는 세션 파일의 표, `turn` 은 그 턴을 가리키는 이름이다."""
    why = f"같은 도구를 같은 인자로 {n}번 잇달아 불러 관제소가 턴을 끊었다"
    did, iid, may, addr = None, None, False, ""
    try:
        with _db() as conn:
            iid, may = _issue(conn, sid)
            if may:
                did, addr = _card(conn, iid, f"세션이 한 턴에서 {why}. 답할 때까지 세션은 쉰다.\n\n부른 것(세션이 쓴 글): 「{shown(name, inp)}」")
    except Exception as e:  # noqa: BLE001
        _say("결정 카드를 못 올렸다", e)
    if did is None:
        _alert(sid, s, iid, f"세션이 한 턴에서 {why}. 글을 보내면 이어서 한다.", "세션이 같은 호출을 되풀이해 멈췄다", f"api_loop:{sid[:8]}:{turn}")
        return f"{why}. {'결정 카드는 못 올렸다. ' if may else ''}글을 보내면 이어서 한다."
    try:
        import config
        import notify
        import tracker
        with _db() as conn:
            row = tracker.get_decision(conn, did)
            if notify.emit("decision", f"🧭 결정 필요: #{iid}", body=f"세션이 한 턴에서 {why}.", prio=4, issue_id=iid, tags=["compass"],
                           url=config.console_url(config.OPS_SVC_BASE, tracker.decision_path(row)), dedup=f"api_loop:{did}", burst=False,
                           refs={"decisions": [did]}, about="", gist=TITLE):
                tracker.mark_decision_notified(conn, did)
    except Exception as e:  # noqa: BLE001 — 안 간 알림은 콘솔이 다시 민다(`batch.wake_quiet_decisions`)
        _say("결정 알림을 못 보냈다", e)
    return f"{why}. 어떻게 이을지 결정 {addr} 로 물었고, 답하면 이어서 한다."


def shrink(sid, s):
    """대화를 줄이는 요약이 거듭 졌을 때 부른다 → 기록에 적을 글. 모델은 이런 세션의 새 글을 읽지 못하므로 사람에게 말한다."""
    iid = None
    try:
        with _db() as conn:
            iid = _issue(conn, sid)[0]
    except Exception as e:  # noqa: BLE001
        _say("붙은 이슈를 못 읽었다", e)
    left = ", ".join((s.get("branches") or [])[:3])
    how = (f"이슈 #{iid} 에서 새 세션을 띄워" if iid is not None else "새 세션을 열어") + " 이어 간다" + (
        f". 커밋한 것은 브랜치 {left} 에 있다" if left else "")
    why = "긴 대화를 줄이는 요약이 거듭 실패해 이 세션은 새 글을 읽지 못한다"
    _alert(sid, s, iid, f"{why}. {how}.", "세션이 대화를 줄이지 못한다. 새 세션으로 넘긴다", f"api_shrink:{sid[:8]}")
    return f"{why}. {how}."
