"""team_page — 팀 동기화 상태 화면 `/team`(이슈 #2294 판 C 3.10).

서버 주소·나·세대·서버 순번과 내 커서·마지막 받기와 보내기·상태(맞음, 끊김, 연결 거절, 갱신 필요, 떠남)·보낼 것 수·
남은 팀 이슈 번호 수를 한 카드에 보이고, 상태마다 **무엇을 하라는지 한 줄**을 그 위에 둔다. 그 아래로 막힌 줄(보낼 칸
`held`)과 「다시 보내기」·「버리고 서버 것으로 맞추기」, 올라갈 차례(`team_pending`, 막힌 줄은 「다시 올리기」), 부딪힘
(`team_conflict`), 서버에 없는 팀 기록이 선다. 내용은 `teamsync.status` 한 벌이다(`watchdog team status` 와 같다).

- `render(conn, *, token, msg)` — 본문 HTML(`ui.page` 는 부르는 쪽, `console`). 읽기만 하고 망을 부르지 않는다.
- `handle_post(action, form)` — `POST /team/held` 의 단추 넷 → `(코드, Location)`. `retry`·`drop` 은 판 C 작업 4 의
  `teampush.retry`·`drop_and_refetch`, `raise` 는 올리기가 막힌 줄을 `wait` 로 되돌리기(줄을 새로 만들지 않는다),
  `sync` 는 「지금 맞추기」(`teamsync.request_sync`). 버리기만 서버를 부른다(`GET /issues/<id>` 한 번).

이 모듈은 `console` 만 싣는다 — 그 프로세스는 동기화 스레드 때문에 이미 `teamsync` 를 싣는다."""
import sqlite3
import urllib.parse

import teamrange
import teamsync
import tracker
import ui

TITLE = "팀 서버"
POST_PATH = "/team/held"

# `?m=` 쪽지 — 단추를 누른 뒤 302 로 돌아와 한 줄 알린다.
NOTES = {
    "retried": "다시 보낼 줄로 돌렸다 — 다음 바퀴에 간다",
    "dropped": "버리고 서버 것으로 맞췄다",
    "drop_fail": "서버 것을 받지 못했다 — 줄은 그대로 막혀 있다. 서버에 닿는지 본 뒤 다시 눌러라",
    "raised": "다시 올릴 차례로 돌렸다 — 서버에 닿으면 올라간다",
    "synced": "지금 맞추기를 부탁했다 — 곧 받는다",
    "gone": "그 줄은 이미 막힌 줄이 아니다 — 그새 바뀌었다",
}

_PILL = {"ok": "ok", "down": "warn", "refused": "bad", "upgrade": "bad", "left": "idle", "copy": "idle"}
_PENDING_STATE = {"wait": "기다림 — 서버에 닿으면 올라간다", "promoting": "올리는 중", "held": "막힘"}
_AGAIN = "그동안 로컬 쓰기와 세션은 그대로 돌고 쓴 것은 보낼 칸에 쌓인다 — 풀리면 곧바로 간다"


def _todo(st):
    """상태마다 무엇을 하라는지 — 알림 상자들(문제가 없으면 「할 일이 없다」 한 줄)."""
    out = []
    state = st["state"]
    if state == "down":
        when = st["down_until"][11:16] if len(st["down_until"]) >= 16 else st["down_until"]
        out.append(ui.alert("서버에 닿지 않는다",
                            f"{when} 에 다시 해 본다 — 오래가면 서버와 망을 확인하고 watchdog team check",
                            "로컬 쓰기와 세션은 그대로 돈다 — 쓴 것은 보낼 칸에 쌓였다가 닿으면 곧바로 간다"))
    elif state == "refused":
        out.append(ui.alert("서버가 이 콘솔의 연결 토큰을 받지 않는다",
                            "포털 「내 연결 토큰」에서 토큰을 다시 받아 토큰 파일에 두고 watchdog team check",
                            _AGAIN + "(10분마다 스스로도 다시 본다)"))
    elif state == "upgrade":
        out.append(ui.alert("서버가 이 콘솔의 버전을 받지 않는다",
                            "관제소를 새 버전으로 갱신한 뒤 watchdog team check", _AGAIN))
    elif state == "left":
        out.append(ui.alert("이 콘솔은 팀을 떠났다",
                            "팀 사본은 읽기 전용이다 — 다시 합류하려면 watchdog team join"))
    elif state == "copy":
        out.append(ui.alert("사본 DB 로 뜬 콘솔이라 팀 서버와 맞추지 않는다",
                            "할 일은 없다 — 여기서 고친 팀 이슈는 이 사본에만 남는다"))
    if st.get("pull_stuck"):
        out.append(ui.alert(f"받기가 멈췄다 — 커서 {st['pull_fail']} 다음 서버 변경을 넣지 못한다",
                            "「지금 맞추기」로 다시 받아 보고, 계속되면 콘솔 로그의 [teampull] 줄에서 넣기 실패 까닭을 본다"))
    if st["resync"]:
        out.append(ui.alert("서버 세대가 바뀌어 처음부터 다시 받는 중이다",
                            "보내기는 다 받을 때까지 쉰다 — 할 일은 없다",
                            "다 받으면 서버에 없는 팀 기록이 아래에 선다"))
    if st["held"]:
        out.append(ui.alert("서버가 받지 않은 줄이 있다 — 줄마다 다시 보내거나, 버리고 서버 것으로 맞춘다",
                            "막힌 줄 뒤의 같은 이슈 줄은 기다린다 — 다른 이슈의 줄은 그대로 간다",
                            "까닭을 고칠 수 있으면 다시 보내고, 서버 값이 맞으면 버린다(이 이슈의 막힌 줄을 모두 버린다)"))
    if any(p["state"] == "held" for p in st["pending"]):
        out.append(ui.alert("팀으로 올리기가 막힌 이슈가 있다",
                            "아래 올라갈 차례에서 까닭을 보고, 고친 뒤 다시 올린다"))
    if not out and state == "ok":
        out.append(f'<p class="meta">{ui.icon("check_circle")} 서버와 맞다 — 할 일이 없다.</p>')
    return "".join(out)


def _when(raw):
    return ui.ts(raw, both=True) if raw else '<span class="none">아직 없음</span>'


def _form(token, action, label, tip, **fields):
    hidden = "".join(ui.hidden(k, str(v)) for k, v in fields.items())
    return (f'<form action="{ui.base()}{POST_PATH}" method="post" style="display:inline">'
            f'{ui.hidden("token", token)}{ui.hidden("action", action)}{hidden}'
            f'<button type="submit" class="btn ghost sm"{ui.tip(tip)}>{label}</button></form>')


def _issue_link(iid):
    return f'<a href="{ui.addr(ui.esc(f"/issues/{int(iid)}"))}">#{int(iid)}</a>'


def _head_card(token, st):
    left = st["issue_left"]
    n_held = len(st["held"])
    url = st["url"] or "(사이트 설정에 [team] url 이 없다)"
    return ('<div class="card"><div class="card-head">'
            f'<span class="card-title">{ui.icon("sync")} {TITLE}</span>'
            f'{ui.pill(_PILL.get(st["state"], "idle"), st["state_label"])}</div>'
            + _todo(st)
            + f'<p class="meta">서버 {ui.esc(url)} · 나 {ui.esc(st["login"] or "?")} · 세대 '
              f'{ui.esc(st["epoch"] or "?")}</p>'
            + f'<p class="meta">서버 순번 {ui.esc(st["head"] or "?")} · 내 커서 {ui.esc(st["cursor"] or "0")}</p>'
            + f'<p class="meta">마지막 받기 {_when(st["last_pull"])} · 마지막 보내기 {_when(st["last_push"])}</p>'
            + f'<p class="meta">보낼 것 {int(st["outbox"])} · 막힌 줄 {n_held} · 남은 팀 이슈 번호 '
              + (f"{left:,}" if left is not None else "모름(아직 다 받지 않았다)") + '</p>'
            + '<div class="btns">'
            + _form(token, "sync", f'{ui.icon("refresh")} 지금 맞추기',
                    "보내기·받기를 기다리지 않고 곧바로 한 바퀴 돈다")
            + '</div></div>')


def _held_card(token, st):
    if not st["held"]:
        return ('<div class="card"><div class="card-head"><span class="card-title">'
                f'{ui.icon("warning")} 막힌 줄</span>{ui.pill("ok", "없음")}</div></div>')
    rows = "".join(
        '<div class="row"><div class="row-main">'
        f'<div class="row-name">{_issue_link(h["issue_id"])} <code>{ui.esc(h["entity"])}</code> '
        f'{ui.esc(h["error"] or "까닭 없음")}</div>'
        f'<div class="row-detail">{_when(h["at"])} · 줄 {int(h["id"])}</div>'
        '<div class="btns">'
        + _form(token, "retry", f'{ui.icon("replay")} 다시 보내기',
                "이 줄을 다시 보낼 줄로 돌린다 — 까닭을 고쳤을 때", oid=h["id"])
        + _form(token, "drop", f'{ui.icon("sync")} 버리고 서버 것으로 맞추기',
                "이 이슈를 서버에서 다시 받아 덮고 이 이슈의 막힌 줄을 모두 버린다", oid=h["id"])
        + '</div></div></div>'
        for h in st["held"])
    return ('<div class="card"><div class="card-head">'
            f'<span class="card-title">{ui.icon("warning")} 막힌 줄</span>'
            f'{ui.pill("bad", str(len(st["held"])))}</div><div class="rows">{rows}</div></div>')


def _pending_card(token, st):
    if not st["pending"]:
        return ""
    rows = []
    for p in st["pending"]:
        new = f' → 팀 {_issue_link(p["new_id"])}' if p["new_id"] else ""
        again = (_form(token, "raise", f'{ui.icon("upload")} 다시 올리기',
                       "막힌 올리기를 기다리는 차례로 되돌린다 — 서버에 닿으면 다시 올린다", iid=p["issue_id"])
                 if p["state"] == "held" else "")
        rows.append('<div class="row"><div class="row-main">'
                    f'<div class="row-name">{_issue_link(p["issue_id"])}{new} '
                    f'{ui.esc(_PENDING_STATE.get(p["state"], p["state"]))}</div>'
                    f'<div class="row-detail">{_when(p["at"])}'
                    + (f' · {ui.esc(p["error"])}' if p["error"] else "") + '</div>'
                    + (f'<div class="btns">{again}</div>' if again else "") + '</div></div>')
    return ('<div class="card"><div class="card-head">'
            f'<span class="card-title">{ui.icon("upload")} 올라갈 차례</span>'
            f'{ui.pill("idle", str(len(st["pending"])))}</div>'
            '<p class="meta">서버에 못 닿을 때 개인 번호로 만든 팀 이슈와 팀 조건이 된 인박스 조각이다 — 서버에 닿으면 '
            '사람 확인 없이 올라간다.</p>'
            f'<div class="rows">{"".join(rows)}</div></div>')


def _conflict_card(st):
    if not st["conflicts"]:
        return ""
    kinds = {"repo": "레포", "project": "프로젝트"}
    items = "".join(f'<li>{ui.esc(kinds.get(c["kind"], c["kind"]))} <code>{ui.esc(c["key"])}</code> — '
                    f'{ui.esc(c["rule"])} {ui.esc(c["detail"])}</li>' for c in st["conflicts"])
    return ('<div class="card"><div class="card-head">'
            f'<span class="card-title">{ui.icon("warning")} 부딪힘</span>'
            f'{ui.pill("warn", str(len(st["conflicts"])))}</div>'
            '<p class="meta">팀 서버의 레포·프로젝트가 이 콘솔의 것과 키가 겹친다 — watchdog team check 가 고칠 길을 말한다.</p>'
            f'<ul>{items}</ul></div>')


def _orphan_card(st):
    orphans = st["orphans"]
    if not orphans:
        return ""
    bits = []
    ids = orphans.get("issue") or []
    if ids:
        bits.append("이슈 " + " ".join(_issue_link(i) for i in ids if isinstance(i, int)))
    bits += [f"{ui.esc(t)} {int(n)}" for t, n in orphans.items() if t != "issue" and isinstance(n, int)]
    return ('<div class="card"><div class="card-head">'
            f'<span class="card-title">{ui.icon("warning")} 서버에 없는 팀 기록</span></div>'
            '<p class="meta">서버 세대가 바뀐 뒤(서버를 되돌렸다) 서버에 없는 팀 번호대 기록이다 — 지우지 않았다. '
            '이 기록을 가리키는 보낼 줄은 막힌다. 다시 올릴지는 사람이 정한다.</p>'
            f'<p class="meta">{" · ".join(bits)}</p></div>')


def render(conn, *, token="", msg=""):
    """`/team` 본문 HTML. 합류하지 않았으면 안내 한 장. 상태를 못 읽으면 실패 상자(화면은 선다)."""
    note = ui.toast(NOTES[msg]) if msg in NOTES else ""
    if not teamrange.joined(conn):
        return ('<div class="card">'
                + ui.alert("팀에 합류하지 않았다", "이 콘솔은 팀 서버와 동기화하지 않는다 — 합류는 watchdog team join")
                + '</div>' + note)
    try:
        st = teamsync.status(conn)
    except (sqlite3.Error, ValueError) as e:
        return '<div class="card">' + ui.alert("팀 동기화 상태를 읽지 못했다", str(e) or type(e).__name__) + '</div>'
    return (_head_card(token, st) + _held_card(token, st) + _pending_card(token, st)
            + _conflict_card(st) + _orphan_card(st) + note)


def _int(form, key):
    raw = (form.get(key) or [""])[0]
    return int(raw) if raw.isdecimal() and len(raw) <= 18 else None


def _loc(m):
    return "/team?" + urllib.parse.urlencode({"m": m})


def handle_post(action, form):
    """`POST /team/held` → `(코드, Location)`. 성공·쪽지는 302 `/team?m=…`, 모르는 동작·틀린 번호·합류 안 함은
    `(400, "")`(아무것도 바꾸지 않았다). 토큰은 부르는 쪽(`console`)이 쟀다."""
    import teampush  # 함수 안 — 화면을 그릴 때는 보내기 모듈이 필요 없다
    conn = tracker.connect()
    try:
        if not teamrange.joined(conn):
            return 400, ""
        if action == "sync":
            teamsync.request_sync()
            return 302, _loc("synced")
        if action in ("retry", "drop"):
            oid = _int(form, "oid")
            if oid is None:
                return 400, ""
            if action == "retry":
                return 302, _loc("retried" if teampush.retry(conn, oid) else "gone")
            held = conn.execute("SELECT 1 FROM sync_outbox WHERE id=? AND state='held'", (oid,)).fetchone()
            if held is None:
                return 302, _loc("gone")
            return 302, _loc("dropped" if teampush.drop_and_refetch(conn, oid) else "drop_fail")
        if action == "raise":
            iid = _int(form, "iid")
            if iid is None:
                return 400, ""
            with conn:
                cur = conn.execute("UPDATE team_pending SET state='wait', error='' WHERE issue_id=? AND state='held'",
                                   (iid,))
            return 302, _loc("raised" if cur.rowcount else "gone")
        return 400, ""
    finally:
        conn.close()

