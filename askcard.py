"""요청 카드(이슈 #20494 판 2 Task 6, 설계서 3·6.1·7.1) — 팀원 요청 이슈의 화면 첫머리 카드와 그 폼.

카드는 이슈 화면의 조각(`GET /issues/<번호>/ask-card`)이다. 팀 서버의 `GET /asks/<번호>` 를 짧게(`askweb.READ_TIMEOUT`) 읽어 답 초안까지
채우고, 못 닿으면 사본(`team_ask`·결정·로그)으로 그리되 「팀 서버에 닿지 않아 답을 보낼 수 없다」를 세우고 단추를 끈다(계획 결정 8).

폼(`POST /issues/<번호>/ask-turn`)은 사람이 화면에서 누른 것만 받는다 — 명령 출처 머리나 세션 머리가 실린 요청은 부르는 쪽과 여기서
403 이다. 서버에 못 닿으면 아무것도 쌓지 않고 503 으로 거절하고, 같은 폼(같은 `op_id`)을 다시 누르면 서버가 한 번만 받는다(설계서 9절).
보내기 전에 이 PC 의 비밀값 규칙으로 먼저 훑고(`askweb.local_hits`), 걸리면 서버를 부르지 않고 사람이 확인하게 한다. 서버에 싣는
`allow` 는 서버가 돌려준 것뿐이다(판정 P9).

포털의 같은 화면(`server/asks_portal.py`)의 글을 옮겨 적었다 — 콘솔은 `server` 를 싣지 않는다."""
import datetime
import hashlib
import json
import math
import sqlite3
import sys
import time
import urllib.parse

import askcopy
import askweb
import claude_run
import teamapi
import teamsync
import tracker
import ui

CARD_ID = "ask-card"
FRAG_ACTION = "ask-card"           # 조각 `GET /issues/<번호>/ask-card`
TURN_ACTION = "ask-turn"           # 폼 `POST /issues/<번호>/ask-turn`
DRAFT_ACTION = "ask-draft"         # 답 초안 세션 띄우기 `POST /issues/<번호>/ask-draft`(판 3 Task 6)
POLL_MS = 5000                     # 초안 세션이 돌거나 줄 서 있는 동안 카드가 제 조각을 다시 읽는 간격(issue_summary.POLL_MS 와 같다)
DRAFT_TITLE = "답 초안 세션"
DRAFT_START = "답 초안 세션 띄우기"
DRAFT_AGAIN = "다시 띄우기"
DRAFT_BUSY = "초안을 쓰는 중"
DRAFT_HELD = "줄 서 있다"
DRAFT_DROPPED = "먼저 답해 초안을 버렸다"
DRAFT_AUTO = "저절로"
DRAFT_REFUSED = "답 초안 세션은 사람이 관제소 화면에서 누른다 — 명령이나 세션은 띄우지 못한다."
DRAFT_NOT_TURN = "내가 답할 차례에만 띄운다 — 요청이 다른 사람 차례로 넘어갔다."
MAX_BACK = 3                       # 되묻기와 다시 묻기를 합친 횟수 — `server/asks.MAX_BACK` 과 같다(넘으면 서버가 409 `back_limit`)
MAX_ITEMS = 8                      # 한 번에 더하는 물음 수 — `server/asks.MAX_ITEMS`
ACTIONS = ("answer", "ask_back", "decline", "resend", "withdraw", "ask_more", "close")
TEXT_ACTIONS = ("ask_back", "decline", "resend", "withdraw")
STATE_WORDS = {"waiting": "답 기다림", "asked_back": "되물음", "answered": "답 옴", "declined": "답하지 못함", "closed": "끝"}
STATE_PILL = {"waiting": "warn", "asked_back": "warn", "answered": "acc", "declined": "bad", "closed": "idle"}
NOTE_HEADS = {"ask_back": "[되묻기]", "resend": "[보탬]", "decline": "[답하지 못함]", "withdraw": "[거둠]"}   # server/asks.NOTE_HEADS
ANSWER_HERE = "답은 팀 서버 화면에서 한다"                                                                   # server/asks.ANSWER_HERE
KINDS = {"fact": ("ok", "사실"), "person": ("acc", "사람")}
VISIBLE = {"all": "팀 전체", "pair": "둘만", "picked": "고른 사람"}
BACK_OUT = "되묻기와 다시 묻기는 합쳐 세 번까지다. 더 이야기할 것은 직접 만나거나 채팅으로 한다."
DOWN = "팀 서버에 닿지 않아 답을 보낼 수 없다"
NOT_SENT = "보내지 않았다. 친 글은 아래에 그대로 있다."
SESSION_REFUSED = "팀원 요청의 답과 공 넘기기는 사람이 관제소 화면에서 누른다 — 명령이나 세션은 보내지 못한다."
RULES = {"github-token": "GitHub 토큰", "anthropic-key": "Anthropic 열쇠", "openai-key": "OpenAI 열쇠", "aws-key": "AWS 열쇠",
         "atlassian-token": "Atlassian 토큰", "slack-token": "Slack 토큰", "discord-webhook": "Discord 웹훅 주소",
         "discord-token": "Discord 토큰", "wg-privkey": "WireGuard 비밀 열쇠", "cli-password": "비밀번호", "uri-password": "주소에 든 비밀번호",
         "bearer-token": "인증 토큰", "value": "이 PC 의 비밀값"}
WHY = {        # 서버 거절 코드 → 사람이 읽을 글(`server/asks_portal.WHY` 가운데 공 넘기기에 쓰이는 것)
    "rev_changed": "그사이 Claude 가 답 초안을 고쳤다. " + NOT_SENT + " 새 초안을 보고 다시 누른다.",
    "incomplete": "빈 칸이 있다. " + NOT_SENT + " 아래를 채우고 다시 누른다.",
    "secret_found": "비밀값으로 보이는 곳이 있다. " + NOT_SENT + " 그 자리를 지우고 다시 누른다. 비밀값이 아니면 「비밀값이 아니다」를 누르면 그대로 나간다.",
    "bad_state": "그사이 이 요청의 차례가 바뀌었다. 보내지 않았다. 아래는 지금 모습이다.",
    "back_limit": BACK_OUT + " 보내지 않은 글은 아래에 있다.",
    "op_conflict": "이 화면에서 이미 한 번 보냈다. 그 뒤에 고친 글은 나가지 않았다. 화면을 새로 연다.",
    "scrub_missing": "서버가 비밀값 규칙을 읽지 못해 " + NOT_SENT + " 서버를 관리하는 사람에게 알리고 나중에 다시 누른다.",
    "too_large": "글이 너무 길어 보내지 않았다. 친 글은 아래에 그대로 있다. 긴 로그나 표는 포털에서 파일로 올린다.",
    "closed_item": "이미 답한 물음이 섞여 있다. 보내지 않았다. 화면을 새로 열어 남은 물음에만 답한다.",
    "unknown_seq": "이 요청에 없는 물음이 섞여 있다. 보내지 않았다. 화면을 새로 연다.",
    "bad_answer": "고른 보기와 「확인 못 했다」가 맞지 않는 답이 있다. " + NOT_SENT + " 보기를 고르거나 「확인 못 했다」 가운데 하나만 남긴다.",
    "bad_option": "「현 상태 유지」로 시작하는 보기는 쓰지 못한다. " + NOT_SENT + " 다른 말로 고친다.",
    "too_many_items": f"물음은 한 번에 {MAX_ITEMS}개까지다. " + NOT_SENT,
    "not_yours": "이 일은 할 수 없다. 답은 받은 사람이, 나머지는 보낸 사람이 한다.",
    "not_recipient": "답은 요청을 받은 사람만 쓴다.",
    "unknown_person": "받는 사람이 팀 서버에서 꺼져 있어 공을 넘기지 못했다. " + NOT_SENT,
    "db_busy": "서버가 바쁘다. " + NOT_SENT + " 잠시 뒤 다시 누른다.",
    "io_error": "서버가 디스크에 쓰지 못했다. " + NOT_SENT + " 서버를 관리하는 사람에게 알린다.",
    "other_text": "지금 누른 단추로는 나가지 않는 글이 다른 칸에 있다. " + NOT_SENT + " 그 글을 지우거나, 그 칸의 단추를 누른다.",
    "local_secret": "이 PC 의 비밀값으로 보이는 곳이 있다. 팀 서버에 보내지 않았다. 그 자리를 지우고 다시 누른다. 비밀값이 아니면 「비밀값이 아니다」를 누른다.",
    "rules_missing": "이 PC 의 비밀값 규칙을 읽지 못해 " + NOT_SENT + " 관제소 배포(scrub 규칙)를 확인한 뒤 다시 누른다.",
    "unreachable": "팀 서버에 닿지 않아 보내지 않았다. 아무것도 쌓아 두지 않았다. 친 글은 아래에 그대로 있다. 서버가 돌아오면 같은 단추를 다시 누른다"
                   " — 이미 나갔더라도 한 번만 받는다.",
}
GENERIC = "서버가 이 폼을 읽지 못했다. 보내지 않았다. 친 글을 복사해 두고 화면을 새로 연다."


# ── 작은 꼴 ───────────────────────────────────────────────────────────────

def card_loc(iid, back=""):
    """공을 넘긴 뒤 돌아갈 자리 — 이슈 화면의 카드(`/issues/<번호>#ask-card`). 접두 없는 콘솔 경로다(쓰는 쪽이 `ui.addr`)."""
    q = f"?{urllib.parse.urlencode({'back': back})}" if back else ""
    return f"/issues/{int(iid)}{q}#{CARD_ID}"


def placeholder(iid, back=""):
    """이슈 화면 첫머리의 카드 자리 — 조각(`FRAG_ACTION`)이 서버를 읽어 바꿔 끼운다. 자리 이름(`id`)은 카드와 같다."""
    path = f"/issues/{int(iid)}/{FRAG_ACTION}?" + urllib.parse.urlencode({"back": back or ""})
    # 자리 자체가 `id` 를 든다 — 조각이 자리를 통째로 바꾸므로(web/frag.js) 겹친 `id` 가 생기지 않는다
    return ui.frag(path, "팀원 요청", "forum").replace('<div class="card frag-wait"', f'<div id="{CARD_ID}" class="card frag-wait"', 1)


GOTO_TEXT = "요청 카드에서 답하기"      # 결정 길을 대신하는 말 — 이 줄과 답하기 머리 카드(`next_view._main_action`)가 같이 쓴다


def link_line(iid):
    """일반 결정 답 자리(결정 대기·대화 면·이슈의 결정 카드)를 대신하는 한 줄 — 요청의 물음은 요청 카드에서 답한다."""
    return (f'<p class="meta ak-goto"><a class="tk-ask" href="{ui.esc(ui.addr(card_loc(iid)))}">{ui.icon("forum")} {GOTO_TEXT}</a>'
            " — 팀원 요청의 물음이다</p>")


CARD_OPEN = "요청 카드 열기"           # 내 차례가 아닐 때 머리 줄의 링크 글


def head(conn, iid):
    """요청 이슈의 머리 줄 글(이슈 #20494 판 3, 정한 것 10) — `{"first", "second", "mine"(내가 할 차례), "go"(링크 글)}`, 요청이 아니면 None.
    사본(`team_ask`)으로 잰다. 받은 사람이 `waiting` 이면 「내가 답할 차례 · 요청 카드에서 답하기」, 물은 사람이 기다리면 「<받은 사람> 님의
    답을 기다린다」. 그 밖의 상태는 카드 머리(`_headline`)와 같은 뜻을 짧게 말한다."""
    r = askcopy.row(conn, iid) if askcopy.has_table(conn) else None
    if r is None:
        return None
    names, state = _names(conn), r["state"]
    role = _role({"from": r["from_login"], "to": r["to_login"]}, askcopy.me(conn))
    frm, to = _name(names, r["from_login"]), _name(names, r["to_login"])
    due = askcopy._due_text(r["due_at"]) if state in ("waiting", "asked_back") and r.get("due_at") else ""
    if state == "closed":
        first, second, mine = "끝난 요청이다", "", False
    elif role == "to":
        first, second, mine = {"waiting": ("내가 답할 차례", f"{frm} 님이 물었다", True),
                               "asked_back": (f"{frm} 님의 설명을 기다린다", "내가 되물었다", False),
                               "answered": ("답을 보냈다", f"{frm} 님이 읽고 끝낸다", False),
                               "declined": ("지금은 답하지 못한다고 알렸다", f"{frm} 님이 끝낸다", False)}.get(state, ("", "", False))
    elif role == "from":
        first, second, mine = {"waiting": (f"{to} 님의 답을 기다린다", "", False),
                               "asked_back": (f"{to} 님이 되물었다", "설명을 보태 다시 보낸다", True),
                               "answered": (f"{to} 님이 답했다", "읽고 끝내거나 다시 묻는다", True),
                               "declined": (f"{to} 님이 지금은 답하지 못한다고 했다", "확인하고 끝낸다", True)}.get(state, ("", "", False))
    else:
        first, second, mine = "읽기만 하는 요청이다", f"{frm} → {to} · {STATE_WORDS.get(state, state)}", False
    first = first or STATE_WORDS.get(state, state) or "팀원 요청"
    if due:
        second = " · ".join(x for x in (second, due) if x)
    return {"first": first, "second": second, "mine": mine,
            "go": GOTO_TEXT if mine and (role, state) in (("to", "waiting"), ("from", "asked_back")) else CARD_OPEN}


def _safe_back(back):
    import issues           # 늦은 import — issues 가 이 모듈을 싣는다
    return issues.safe_back(back) if back else ""


def _at(value):
    v = str(value or "")
    return f"{v[5:10]} {v[11:16]}" if len(v) >= 16 else v


def _size(n):
    n = int(n or 0)
    return f"{n}B" if n < 1024 else f"{n / 1024:.0f}KB" if n < 1024 * 1024 else f"{n / 1024 / 1024:.1f}MB"


def _left(expires, now):
    sec = int(expires) - now
    if sec >= 86400:
        return f"{math.ceil(sec / 86400)}일 남음"
    return f"{sec // 3600}시간 남음" if sec >= 3600 else "1시간 안에 지난다"


def _name(names, login):
    return (names or {}).get(login or "") or login or "?"


def _role(ask, me):
    m = (me or "").lower()
    if m and (ask.get("to") or "").lower() == m:
        return "to"
    if m and (ask.get("from") or "").lower() == m:
        return "from"
    return ""


def _acts(ask, role):
    """이 사람이 지금 누를 수 있는 동작들(설계서 3절 표). 볼 수만 있는 사람과 끝난 요청은 없다."""
    state, out_of_back = ask.get("state"), int(ask.get("back_count") or 0) >= MAX_BACK
    if role == "to" and state == "waiting":
        return ["answer"] + ([] if out_of_back else ["ask_back"]) + ["decline"]
    if role == "from":
        return {"waiting": ["withdraw"], "asked_back": ["resend", "withdraw"],
                "answered": ["close"] + ([] if out_of_back else ["ask_more"]), "declined": ["close"]}.get(state, [])
    return []


def _headline(ask, names, role):
    """지금 무슨 일이 있었고 누구 차례인가(포털 `_headline` 과 같은 글)."""
    frm, to, at, state = _name(names, ask.get("from")), _name(names, ask.get("to")), _at(ask.get("turned_at")), ask.get("state")
    if state == "closed":
        withdrawn = any(n.get("kind") == "withdraw" for n in ask.get("notes") or ())
        return f"거둔 요청이다({at})." if withdrawn else f"끝난 요청이다({at})."
    if role == "from":
        return {"waiting": f"보냈다({at}). {to} 님의 답을 기다린다.", "asked_back": f"{to} 님이 되물었다({at}). 설명을 보태 다시 보낸다.",
                "answered": f"{to} 님이 답했다({at}). 읽고 끝내거나 다시 묻는다.",
                "declined": f"{to} 님이 지금은 답하지 못한다고 했다({at})."}.get(state, "")
    if role == "to":
        return {"waiting": f"{frm} 님이 물었다({at}). 「답 보내기」를 눌러야 답이 나간다.", "asked_back": f"되물었다({at}). {frm} 님의 설명을 기다린다.",
                "answered": f"답을 보냈다({at}).", "declined": f"지금은 답하지 못한다고 알렸다({at})."}.get(state, "")
    return "읽기만 하는 요청이다. " + {"waiting": f"{to} 님의 답을 기다린다.", "asked_back": f"{to} 님이 되물어 {frm} 님의 설명을 기다린다.",
                                "answered": f"{to} 님이 답했다({at}).", "declined": f"{to} 님이 지금은 답하지 못한다고 했다({at})."}.get(state, "")


# ── 카드 그리기 ───────────────────────────────────────────────────────────

def _button(action, label, *, primary=False, off=False, ic=""):
    cls = "btn sm" if primary else "btn sm ghost"
    return (f'<button type="submit" class="{cls}" name="do" value="{action}"{" disabled" if off else ""}>'
            + (ui.icon(ic) + " " if ic else "") + f"{ui.esc(label)}</button>")


def _area(name, value, *, label, rows=2, required=False):
    return (f'<label class="ak-field"><span class="ak-lab">{ui.esc(label)}</span>'
            f'<textarea name="{ui.esc(name)}" rows="{rows}"{" required" if required else ""}>{ui.esc(value or "")}</textarea></label>')


def _kind(q):
    kind, label = KINDS.get(q.get("kind") or "", ("idle", "물음"))
    return ui.pill(kind, label)


def _q_head(q):
    body = q.get("body") or ""
    body = "" if body.startswith(ANSWER_HERE) else body
    return (f'<div class="ak-qh">{_kind(q)} <b class="pre">{int(q["seq"])}. {ui.esc(q.get("title") or "")}</b></div>'
            + (f'<div class="pre meta">{ui.esc(body)}</div>' if body.strip() else ""))


def _q_answer(q, row, ai):
    """열린 물음 하나의 답 칸 — `row` 는 친 글이나 답 초안의 줄, `ai` 는 그것이 사람이 안 고친 초안이면 달 표의 글(「Claude 초안」·「API 초안」), 아니면 빈 값."""
    s, opts = int(q["seq"]), [str(o) for o in q.get("options") or ()]
    mark = " " + ui.pill("acc", ai) if ai and any((row.get("answer"), row.get("basis"))) else ""
    out = [_q_head(q), ui.hidden("q", str(s))]
    if opts:
        picked = row.get("opt")
        cells = "".join(f'<label class="ak-opt"><input type="radio" name="o-{s}" value="{k}"{" checked" if picked == k else ""}>'
                        f"<span>{ui.esc(o)}</span></label>" for k, o in enumerate(opts, 1))
        cells += (f'<label class="ak-opt"><input type="radio" name="o-{s}" value=""{"" if picked else " checked"}>'
                  "<span>글로 답한다</span></label>")
        out.append(f'<fieldset class="ak-opts"><legend class="ak-lab">하나를 고른다{mark}</legend>{cells}</fieldset>')
        out.append(_area(f"a-{s}", row.get("answer"), label="덧붙일 말(없어도 된다)"))
    else:
        out.append(f'<label class="ak-field"><span class="ak-lab">답{mark}</span>'
                   f'<textarea name="a-{s}" rows="3">{ui.esc(row.get("answer") or "")}</textarea></label>')
    if q.get("kind") == "fact":
        out.append(f'<label class="ak-field"><span class="ak-lab">근거(파일과 줄, 커밋. 없어도 된다)</span>'
                   f'<input type="text" name="b-{s}" value="{ui.esc(row.get("basis") or "")}"></label>')
        out.append(f'<label class="ak-check"><input type="checkbox" name="u-{s}" value="1"{" checked" if row.get("unsure") else ""}>'
                   "<span>확인 못 했다(까닭을 답 칸에 적는다)</span></label>")
    return f'<div class="ak-q" id="ak-q{s}">{"".join(out)}</div>'


def _q_shown(q, names):
    if q.get("answer"):
        who = " · ".join(p for p in (_name(names, q.get("answered_login")) if q.get("answered_login") else "",
                                      _at(q.get("answered_at"))) if p)
        tail = (f'<div class="ak-said"><div class="pre">{ui.esc(q["answer"])}</div>'
                + (f'<p class="meta">{ui.esc(who)}</p>' if who else "") + "</div>")
    else:
        opts = [str(o) for o in q.get("options") or ()]
        tail = ((f'<p class="meta">보기: {ui.esc(" / ".join(opts))}</p>' if opts else "")
                + ('<p class="meta">아직 답이 없다</p>' if q.get("state") == "open" else '<p class="meta">답 없이 닫혔다</p>'))
    return f'<div class="ak-q" id="ak-q{int(q["seq"])}">{_q_head(q)}{tail}</div>'


def _note(n, names):
    head = NOTE_HEADS.get(n.get("kind"), "")
    who = " · ".join(p for p in (_name(names, n.get("by")) if n.get("by") else "", _at(n.get("at"))) if p)
    return (f'<div class="ak-note"><b>{ui.esc(head)}</b> <span class="meta">{ui.esc(who)}</span>'
            f'<div class="pre">{ui.esc(n.get("text") or "") or "(글 없음)"}</div></div>')


def _rounds(ask, names, *, answering, rows, marks):
    """물음을 차수별로(이번 차수가 위), 메모 줄은 그 차수 아래. 메모의 차수는 앞 차수의 마지막 답 뒤에 쓰였나로 가른다 —
    다시 묻기는 앞 차수에 모두 답한 뒤에만 된다."""
    by = {}
    for q in ask.get("questions") or ():
        by.setdefault(int(q.get("round") or 1), []).append(q)
    starts = {r: max((q.get("answered_at") or "" for p, qs in by.items() if p < r for q in qs), default="") for r in by if r > 1}
    notes = {}
    for n in ask.get("notes") or ():
        r = 1
        for rnd in sorted(starts):
            if starts[rnd] and (n.get("at") or "") >= starts[rnd]:
                r = rnd
        notes.setdefault(r, []).append(n)
    out = []
    for r in sorted(set(by) | set(notes), reverse=True):
        title = "1차" if r == 1 else f"{r}차 — 다시 물음"
        cards = "".join(_q_answer(q, rows.get(int(q["seq"]), {}), marks.get(int(q["seq"]), False))
                        if answering and q.get("state") == "open" else _q_shown(q, names) for q in by.get(r, ()))
        out.append(f'<section class="ak-round"><h4 class="ak-rh">{title}</h4>{cards}'
                   + "".join(_note(n, names) for n in notes.get(r, ())) + "</section>")
    return "".join(out)


def _files(ask):
    rows, now, iid = [], int(time.time()), int(ask.get("issue_id") or 0)
    for f in ask.get("files") or ():
        exp = int(f.get("expires") or 0)
        gone = 0 < exp <= now
        name = ui.esc(f.get("name") or "")
        if not gone:
            try:
                link = teamapi.portal_url(f"/ask/{iid}/file/{int(f['id'])}")
                name = f'<a href="{ui.esc(ui.addr(link))}" target="_blank" rel="noopener">{name}</a>'
            except Exception:  # noqa: BLE001 — 팀 주소가 없으면 이름만
                pass
        left = "기한이 지났다" if gone else _left(exp, now) if exp else ""
        rows.append(f'<li class="ak-file"><span class="ak-fn">{ui.icon("attach_file")} {name}</span>'
                    f'<span class="meta">{_size(f.get("bytes"))}{" · " + left if left else ""}</span></li>')
    return f'<ul class="ak-files">{"".join(rows)}</ul>' if rows else ""


def _hit_line(h):
    """걸린 자리 한 줄 — 서버가 준 값이 꼴에 안 맞아도(정수 아닌 `line`, 사전 아닌 항목) 500 이 아니라 줄 번호 없이 그린다(판정 F-3)."""
    h = h if isinstance(h, dict) else {}
    rule = str(h.get("rule") or "").removeprefix("secret:")
    line = h.get("line")
    at = f" {line}번째 줄" if isinstance(line, int) and not isinstance(line, bool) and line > 0 else ""
    return f"<li>{ui.esc(h.get('where') or '어느 자리')}{at} · {ui.esc(RULES.get(rule, '비밀값'))} 꼴</li>"


def _refusal(err, action_off):
    """거절 한 장 — 글, 걸린 자리(값은 싣지 않는다), 「비밀값이 아니다」."""
    if not err:
        return ""
    hits = err.get("hits") or []
    lines = "".join(_hit_line(h) for h in hits[:20]) + (f"<li>그 밖에 {len(hits) - 20}곳</li>" if len(hits) > 20 else "")
    out = f'<div class="ak-err" role="alert"><p>{ui.esc(err.get("text") or GENERIC)}</p>' + (f"<ul>{lines}</ul>" if lines else "") + "</div>"
    do = err.get("do") or ""
    if err.get("local") and do and not action_off:
        out += (f'<p class="ak-allow"><button type="submit" class="btn sm ghost" name="local_ok" value="{ui.esc(do)}:{ui.esc(err["local"])}">'
                "비밀값이 아니다</button></p>")
    elif err.get("allow") and do and not action_off:
        out += (ui.hidden("allow", err["allow"])
                + f'<p class="ak-allow"><button type="submit" class="btn sm ghost" name="allow_do" value="{ui.esc(do)}">비밀값이 아니다</button></p>')
    return out


def _asked(ask):
    """이번에 물은 물음 수 — 마지막 차수의 것이다(포털 `_asked` 와 같다)."""
    rounds = [int(i.get("round", 1) or 1) for i in ask.get("items") or () if isinstance(i, dict)]
    return rounds.count(max(rounds, default=1))


def discord_line(ask, link):
    """보낸 사람이 디스코드에 붙일 한 줄(설계서 6.1) — `[팀원 요청 #N] 제목 · 물음 K개 · 17:00까지 <링크>`. 본문과 SQL 은 넣지 않는다."""
    bits = [f"[팀원 요청 #{int(ask.get('issue_id') or 0)}] {' '.join(str(ask.get('title') or '').split())}", f"물음 {_asked(ask)}개"]
    due = askcopy._due_text(ask.get("due_at") or "")
    return " · ".join(bits + ([due] if due else [])) + f" {link}"


_COPY_JS = ("var i=this.parentNode.querySelector('textarea'),b=this;i.select();"
            "(navigator.clipboard?navigator.clipboard.writeText(i.value):Promise.reject())"
            ".then(function(){b.textContent='복사했다'},function(){try{document.execCommand('copy');b.textContent='복사했다'}catch(e){}});return false")


def copy_line(text):
    """디스코드에 붙일 한 줄과 「복사」 — 저절로 올리지 않고 사람이 붙인다(설계서 6.1)."""
    return (f'<div class="ak-copy"><p class="ak-lab">디스코드에 붙일 한 줄</p><div class="ak-copyrow">'
            f'<textarea readonly rows="2" aria-label="디스코드에 붙일 한 줄">{ui.esc(text)}</textarea>'
            f'<button type="button" class="btn sm ghost" onclick="{ui.esc(_COPY_JS)}">{ui.icon("content_copy")} 복사</button></div></div>')


def _fold(title, inner, *, opened=False):
    return f'<details class="ak-fold"{" open" if opened else ""}><summary>{ui.esc(title)}</summary>{inner}</details>'


# ── 답 초안 세션 줄(이슈 #20494 판 3 Task 6) ────────────────────────────────────
# 받은 사람이고 `waiting` 이며 열린 사실 물음이 있으면 물음 위에 선다. 상태는 `askdraft.last` 의 마지막 행이고 이 차례의 것만 본다(앞 차례의
# 행은 다시 묻기 전 물음의 초안이다). 줄의 폼은 답 폼 밖의 형제다 — 폼 안 폼은 HTML 이 아니다. 보내기 단추와 글 칸은 손대지 않는다.

def _open_facts(ask):
    return [q for q in ask.get("questions") or () if isinstance(q, dict) and q.get("kind") == "fact"
            and (q.get("state") or "open") == "open" and not q.get("answer")]


def _nth_minute(started, now=None):
    """「N분째」의 N — 시작한 뒤 몇 번째 분인가(0~60초는 1분째)."""
    try:
        sec = ((now or datetime.datetime.now()) - datetime.datetime.fromisoformat(str(started))).total_seconds()
    except ValueError:
        return 1
    return max(1, math.ceil(sec / 60))


def _took(ms):
    s = round(int(ms) / 1000)
    return f"{s // 60}분 {s % 60}초" if s >= 60 else f"{s}초"


def _run_state(ask, row):
    """그릴 상태 — 행이 없거나 앞 차례의 것이면 `none`."""
    if not row or (row.get("turned_at") or "") != (ask.get("turned_at") or ""):
        return "none"
    return row.get("state") or "none"


def _draft_line(st, row, n, model, held=""):
    import launchgate       # 늦은 import — `_draft_row` 와 같은 까닭
    if st == "none":
        return f"사실 물음 {n}개를 저장소에서 찾아 초안을 쓴다 · {model}"
    if st == "running":
        return f"{DRAFT_BUSY} · {_nth_minute(row.get('started'))}분째"
    if st == "queued" and held:
        return f"{DRAFT_HELD} — {held} · {launchgate.when(held)} 띄운다"
    if st == "queued":
        return f"{DRAFT_BUSY} · 곧 시작한다"
    if st == "done":
        used = row.get("model") or model
        bits = ["Claude 초안" if used in claude_run.SHORT_MODELS else "API 초안", used]
        if isinstance(row.get("duration_ms"), int):
            bits.append(_took(row["duration_ms"]))
        if isinstance(row.get("cost_usd"), (int, float)):
            bits.append(f"{row['cost_usd']:.2f}달러")
        return " · ".join(bits)
    if st == "dropped":
        return DRAFT_DROPPED
    return row.get("error") or "까닭이 남지 않았다"           # error · abandoned


def _draft_row(ask, run, *, token, back, down):
    """답 초안 세션 줄 — (HTML, 다시 읽어야 하나). 행이 돌거나 줄 서 있으면 카드가 5초마다 제 조각을 다시 읽는다. 단 줄 선 행이
    계정 여유 브레이크에 막혀 있으면(며칠일 수 있다) 그 까닭을 줄에 세우고 다시 읽지 않는다 — 5초마다 팀 서버를 한 번씩 읽을 까닭이 없다."""
    import launchgate       # 늦은 import — `draft_run` 의 askdraft 와 같은 까닭
    iid, row = int(ask.get("issue_id") or 0), run.get("row")
    st, n, model = _run_state(ask, row), len(_open_facts(ask)), run.get("model") or "sonnet"
    held = next((w for w in (run.get("held"), run.get("why")) if st == "queued" and launchgate.is_acct(w)), "")
    tag = " " + ui.pill("idle", DRAFT_AUTO) if st != "none" and (row or {}).get("how") == "auto" else ""
    head = f'<p class="ak-dh"><span class="ak-dt">{ui.icon("edit_note")} {DRAFT_TITLE}</span>{tag}</p>'
    line = f'<p class="ak-dl{" bad" if st in ("error", "abandoned") else ""}">{ui.esc(_draft_line(st, row, n, model, held))}</p>'
    form = ""
    # API 를 기다리는 줄에서는 모델을 바꿔 고르고 다시 눌러야 나온다 — 줄 선 행은 제 모델을 지킨다
    if st in ("none", "done", "error", "abandoned") or launchgate.is_slot(held) and row.get("model") != model:
        why = DOWN if down else (run.get("why") or "")
        label, ic = (DRAFT_START, "play_arrow") if st == "none" else (DRAFT_AGAIN if not held else f"{DRAFT_AGAIN} · {model}", "refresh")
        tip = ("사실 물음의 답 초안을 읽기 전용 세션이 저장소에서 찾아 칸에 넣는다 — 보내기는 내가 누른다" if st == "none"
               else "이 차례의 초안을 새로 쓴다 — 내가 고친 초안은 덮지 않는다")
        form = (f'<form class="ak-dform{" has-why" if why else ""}" method="post" action="{ui.base()}/issues/{iid}/{DRAFT_ACTION}">'
                + ui.hidden("token", token) + ui.hidden("back", back)
                + f'<button type="submit" class="btn sm ghost"{" disabled" if why else ""}{ui.tip(tip)}>{ui.icon(ic)} {label}</button>'
                + (f'<span class="meta ak-dwhy">{ui.esc(why)}</span>' if why else "") + "</form>")
    return (f'<div class="ak-draft" data-run="{ui.esc(st)}">{head}<div class="ak-db">{line}{form}</div></div>',
            st == "running" or (st == "queued" and not held))


def card(ask, *, me, token, back, names=None, draft=None, down=False, err=None, typed=None, op_id="", local_sum="", run=None):
    """요청 카드 한 장(뿌리 하나 — `web/frag.js` 가 첫 요소만 끼운다). `ask` 는 서버 `asks.view` 꼴(사본으로 그릴 때도 같은 꼴),
    `draft` 는 받은 사람의 답 초안, `down` 이면 서버에 못 닿아 단추를 끈다, `err` 는 거절(`text`·`hits`·`allow`·`local`·`do`),
    `typed` 는 다시 그릴 때 친 글(`answers`·`texts`·`items`·`kind`), `local_sum` 은 사람이 이미 「비밀값이 아니다」로 넘긴 글의 지문,
    `run` 은 답 초안 세션 줄의 재료(`draft_run` — `row`·`why`·`model`, None 이면 줄이 없다)."""
    iid, state = int(ask.get("issue_id") or 0), ask.get("state") or ""
    redrawn = " data-draft-redrawn" if typed else ""      # 친 글을 처음 값으로 다시 그린 화면 — 초안을 지우지 않게 알린다(web/keep.js)
    names, typed = names or {}, typed or {}
    role = _role(ask, me)
    acts = _acts(ask, role)
    answering = "answer" in acts
    rows, marks = {}, {}
    wrote = (run or {}).get("wrote")            # 마지막으로 초안을 낸 것이 API 의 모델이면 그 이름
    if wrote and err and err.get("text") == WHY["rev_changed"]:
        err = {**err, "text": err["text"].replace("Claude 가", "API 모델이")}
    if answering:
        have = {a.get("seq"): a for a in ((draft or {}).get("body") or {}).get("answers", []) if isinstance(a, dict)}
        for q in ask.get("questions") or ():
            s = int(q["seq"])
            if "answers" in typed:
                rows[s], marks[s] = typed["answers"].get(s, {}), False
            else:
                rows[s], marks[s] = have.get(s, {}), ("API 초안" if wrote else "Claude 초안") if have.get(s, {}).get("ai") else ""
    due = ""
    if state in ("waiting", "asked_back") and ask.get("due_at"):
        due = f"기한 지남({askcopy._due_text(ask['due_at'])})" if ask.get("overdue") else askcopy._due_text(ask["due_at"])
    top = " · ".join(p for p in (f"{_name(names, ask.get('from'))} → {_name(names, ask.get('to'))}", STATE_WORDS.get(state, state), due) if p)
    seeing = VISIBLE.get(ask.get("visible"), VISIBLE["pair"])
    if ask.get("visible") == "picked":
        seeing += f"({', '.join(_name(names, v) for v in ask.get('viewers') or ()) or '없음'})"
    try:
        portal = teamapi.portal_url(f"/ask/{iid}")
    except Exception:  # noqa: BLE001 — 팀 주소가 없으면 링크 없이
        portal = ""
    head = (f'<div class="card-head"><span class="card-title">{ui.icon("forum")} 팀원 요청 #{iid}</span>'
            f'{ui.pill(STATE_PILL.get(state, "idle"), STATE_WORDS.get(state, state))}</div>'
            f'<p class="ak-top">{ui.esc(top)}</p><h3 class="ak-title pre">{ui.esc(ask.get("title") or "")}</h3>'
            f'<p class="meta">{ui.esc(_headline(ask, names, role))} 볼 수 있는 사람: {ui.esc(seeing)}.</p>')
    if role == "from" and state == "waiting" and portal:
        head += copy_line(discord_line(ask, portal))
    if down:
        head += ui.alert(DOWN, "아래는 이 관제소가 받아 둔 사본이다 — 초안과 남의 새 답은 안 보일 수 있다.",
                         "서버가 돌아오면 이 화면을 새로 연다. 포털이 열리면 폰으로도 답할 수 있다.")
    rounds = _rounds(ask, names, answering=answering, rows=rows, marks=marks)
    body = ask.get("body") or ""
    ground = (_fold("근거", f'<div class="pre ak-body">{ui.esc(body)}</div>', opened=len(body) < 400) if body.strip() else "")
    files = _files(ask)
    side = (f'<div class="ak-side">{ground}' + (f'<div class="ak-filebox"><h4 class="ak-rh">파일</h4>{files}</div>' if files else "")
            + (f'<p class="meta ak-goto"><a href="{ui.esc(ui.addr(portal))}" target="_blank" rel="noopener">포털에서 열기</a></p>' if portal else "") + "</div>")
    if not acts:
        return (f'<div class="card askcard" id="{CARD_ID}" data-state="{ui.esc(state)}">{head}{_refusal(err, True)}'
                f'<div class="ak-grid"><div class="ak-main">{rounds}</div>{side}</div></div>')
    texts = typed.get("texts") or {}
    do = (err or {}).get("do") or ""
    folds, bar = [], []
    if answering:
        folds.append(_fold("되묻기", '<p class="meta">답하기 전에 설명을 부탁한다. 위에 쓴 답은 나가지 않는다.</p>'
                           + _area("text_ask_back", texts.get("ask_back"), label="무엇을 더 알아야 하나")
                           + _button("ask_back", "되묻기", off=down), opened=do == "ask_back" or bool(texts.get("ask_back")))
                     if "ask_back" in acts else f'<p class="meta">{BACK_OUT}</p>')
        folds.append(_fold("지금은 답하지 못한다", '<p class="meta">까닭을 알리고 넘긴다. 위에 쓴 답은 나가지 않는다.</p>'
                           + _area("text_decline", texts.get("decline"), label="까닭")
                           + _button("decline", "지금은 답하지 못한다", off=down), opened=do == "decline" or bool(texts.get("decline"))))
        bar.append(_button("answer", "답 보내기", primary=True, off=down, ic="send"))
        rev = (draft or {}).get("rev") if typed.get("rev") is None else typed.get("rev")
        if rev is not None:
            folds.insert(0, ui.hidden("rev", str(rev)))
    if "resend" in acts:
        folds.append(_area("text_resend", texts.get("resend"), label="보탤 설명(되물은 말에 답한다)", rows=3))
        bar.append(_button("resend", "다시 보내기", primary=True, off=down, ic="send"))
    if "close" in acts:
        bar.append(_button("close", "확인하고 끝내기", primary=True, off=down))
        if state == "declined":
            folds.append('<p class="meta">다른 사람에게 물으려면 끝낸 뒤 새 요청을 쓴다.</p>')
    if "ask_more" in acts:
        kind = typed.get("kind") or "fact"
        radios = "".join(f'<label class="ak-opt"><input type="radio" name="kind" value="{k}"{" checked" if kind == k else ""}>'
                         f"<span>{label}</span></label>" for k, (_p, label) in KINDS.items())
        folds.append(_fold("다시 묻기", '<p class="meta">새 물음을 더해 다시 보낸다. 이미 받은 답은 그대로 남는다. 한 줄에 물음 하나, '
                           f'{MAX_ITEMS}개까지. 보기를 다는 물음은 포털에서 쓴다.</p>'
                           + f'<fieldset class="ak-opts"><legend class="ak-lab">갈래</legend>{radios}</fieldset>'
                           + _area("items", typed.get("items"), label="새 물음", rows=3)
                           + _button("ask_more", "다시 묻기", off=down), opened=do == "ask_more" or bool(typed.get("items"))))
    if "withdraw" in acts:
        folds.append(_fold("거두기", '<p class="meta">요청을 끝낸다. 받은 사람은 더 답하지 못한다.</p>'
                           + _area("text_withdraw", texts.get("withdraw"), label="까닭(없어도 된다)")
                           + _button("withdraw", "거두기", off=down), opened=do == "withdraw" or bool(texts.get("withdraw"))))
    drow, poll = ("", False)
    if run is not None and role == "to" and state == "waiting" and _open_facts(ask):
        drow, poll = _draft_row(ask, run, token=token, back=back, down=down)
    form = (drow + f'<form class="ak-form" method="post" action="{ui.base()}/issues/{iid}/{TURN_ACTION}" data-draft="ask:{iid}"{redrawn}>'
            + ui.hidden("token", token) + ui.hidden("back", back) + ui.hidden("op", op_id)
            + (ui.hidden("local_sum", local_sum) if local_sum else "") + _refusal(err, down)
            + f'<div class="ak-grid"><div class="ak-main">{rounds}{"".join(folds)}</div>{side}</div>'
            + (f'<div class="ak-bar">{"".join(bar)}</div>' if bar else "") + "</form>")
    again = ""
    if poll:        # 돌거나 줄 선 동안 5초마다 제 조각을 다시 읽는다 — 쓰던 글이 있으면 그 번은 건너뛴다(`web/frag.js`)
        path = f"/issues/{iid}/{FRAG_ACTION}?" + urllib.parse.urlencode({"back": back or ""})
        again = f' data-refetch="{ui.esc(ui.addr(path))}" data-refetch-every="{POLL_MS}"'
    return f'<div class="card askcard" id="{CARD_ID}" data-state="{ui.esc(state)}"{again}>{head}{form}</div>'


# ── 사본으로 그리기(서버에 못 닿을 때) ─────────────────────────────────────────

def _copy_view(conn, iid):
    """사본(`team_ask`·`issue_decision`·`issue_log`)으로 서버 `asks.view` 와 같은 꼴을 만든다."""
    r = askcopy.row(conn, iid)
    issue = conn.execute("SELECT title, body FROM issue WHERE id=?", (int(iid),)).fetchone()
    meta = {i.get("seq"): i for i in r["items"] if isinstance(i, dict)}
    qs = []
    for d in conn.execute("SELECT * FROM issue_decision WHERE issue_id=? ORDER BY seq", (int(iid),)).fetchall():
        d = dict(zip(d.keys(), tuple(d))) if hasattr(d, "keys") else d
        item = meta.get(d["seq"], {})
        qs.append({"seq": d["seq"], "kind": item.get("kind", ""), "round": item.get("round", 1), "title": d["title"], "body": d["body"] or "",
                   "options": [o for o in tracker.decision_options(d) if not o.startswith(tracker.STATUS_QUO_PREFIX)],
                   "state": d["state"], "answer": d["answer"] or "", "answer_opt": d["answer_opt"], "answered_login": "",
                   "answered_at": d["answered_at"]})
    notes = []
    for at, text in conn.execute("SELECT at, text FROM issue_log WHERE issue_id=? ORDER BY id", (int(iid),)).fetchall():
        for kind, head in NOTE_HEADS.items():
            if (text or "").startswith(head):
                notes.append({"at": at, "by": "", "kind": kind, "text": text[len(head):].strip()})
    now = datetime.datetime.now().strftime("%Y-%m-%dT%H:%M:%S")
    return {"issue_id": int(iid), "from": r["from_login"], "to": r["to_login"], "state": r["state"], "due_at": r["due_at"],
            "back_count": r["back_count"], "items": r["items"], "visible": r["visible"], "viewers": r["viewers"], "sent_at": r["sent_at"],
            "turned_at": r["turned_at"], "files": r["files"], "title": issue["title"] if issue else "", "body": issue["body"] if issue else "",
            "overdue": bool(r["due_at"]) and r["state"] in ("waiting", "asked_back") and r["due_at"] < now,
            "questions": qs, "notes": notes}


def _names(conn):
    try:
        return {r[0]: r[1] for r in conn.execute("SELECT login, name FROM team_person") if r[1]}
    except sqlite3.Error:
        return {}


def _load(conn, iid):
    """(요청 모습, 답 초안, 못 닿음) — 서버를 짧게 읽고, 못 닿으면 사본."""
    try:
        got = askweb.read(conn, iid)
        return got["ask"], got.get("answer_draft"), False
    except askweb.Unreachable:
        return _copy_view(conn, iid), None, True


def render(token, iid, *, back):
    """`GET /issues/<번호>/ask-card` → (코드, 카드 HTML). 요청이 아니면 200 + 빈 글(`web/frag.js` 가 자리를 걷는다), 없는 이슈는 404.
    읽기만 한다 — 공 넘기기는 카드 폼의 POST 가 한다."""
    back = _safe_back(back)
    try:
        conn = tracker.connect()
        try:
            if tracker.get(conn, iid) is None:
                return 404, "없는 이슈다"
            if not tracker.is_ask(conn, iid):
                return 200, ""
            ask, draft, down = _load(conn, iid)
            me, names, op_id = askcopy.me(conn), _names(conn), teamsync.new_op_id(conn)
            run = draft_run(conn, iid)
        finally:
            conn.close()
    except sqlite3.Error as e:
        print(f"[askcard] 요청 카드 조각 실패(#{iid}): {e}", file=sys.stderr, flush=True)
        return 500, ui.esc(f"요청 카드를 못 읽었다 — {e}")
    return 200, card(ask, me=me, token=token, back=back, names=names, draft=draft, down=down, op_id=op_id, run=run)


def draft_run(conn, iid, why=None):
    """답 초안 세션 줄의 재료 — `{"row": askdraft.last, "why": 못 띄우는 까닭, "model"}`. API 를 기다리는 줄이면 그 까닭이 `held` 다. 기록 표가 없는 콘솔(합류 전)은 None(줄이 없다).
    마지막으로 끝난 실행이 API 의 모델이면 `wrote` 에 그 이름을 싣는다(칸의 표가 누가 썼는지 말한다).
    `why` 를 주면(누름이 거절된 까닭) 판정 대신 그것을 단다. 읽기만 한다 — 묵은 running 도 닫지 않는다(`askdraft.blocked_why`)."""
    import askdraft         # 늦은 import — askdraft 가 싣는 계정·저장소 모듈이 이 모듈을 싣는 issues 를 거꾸로 실을 수 있다
    if not askdraft.has_table(conn):
        return None
    row, model = askdraft.last(conn, iid), askdraft.model_of(conn)
    held = askdraft.held_why(conn, row) if row and row["state"] == "queued" else ""
    done = conn.execute("SELECT model FROM ask_draft_run WHERE ask_id=? AND state='done' ORDER BY id DESC LIMIT 1", (int(iid),)).fetchone()
    wrote = done[0] if done and done[0] and done[0] not in claude_run.SHORT_MODELS else ""
    return {**({"wrote": wrote} if wrote else {}), "row": row, "why": why or askdraft.blocked_why(conn, iid) or "", "model": "API 모델" if model == "-" else model,
            **({"held": held} if held else {})}


# ── 폼(공 넘기기) ──────────────────────────────────────────────────────────

def _f(form, key):
    v = form.get(key) or [""]
    return (v[0] if isinstance(v, list) else v) or ""


def _typed(form):
    """폼 → 다시 그릴 때 쓸 친 글과 서버에 보낼 답 줄."""
    seqs = [int(s) for s in (form.get("q") or []) if str(s).isdecimal() and len(str(s)) <= 9]
    answers = {}
    for s in dict.fromkeys(seqs):
        opt = _f(form, f"o-{s}")
        answers[s] = {"seq": s, "answer": _f(form, f"a-{s}"), "opt": int(opt) if opt.isdecimal() and len(opt) <= 3 else None,
                      "unsure": _f(form, f"u-{s}") == "1", "basis": _f(form, f"b-{s}")}
    rev = _f(form, "rev")
    return {"answers": answers, "texts": {a: _f(form, f"text_{a}") for a in TEXT_ACTIONS if _f(form, f"text_{a}")},
            "items": _f(form, "items"), "kind": _f(form, "kind") if _f(form, "kind") in KINDS else "fact",
            "rev": int(rev) if rev.isdecimal() and len(rev) <= 12 else None}


def _given(action, typed):
    """동작 → 서버 본문의 그 동작 칸(`server/asks_api._TURN_KEYS`). 쓰지 않는 칸은 싣지 않는다 — 서버가 400 으로 막는다."""
    if action == "answer":
        return {"answers": list(typed["answers"].values()), "rev": typed["rev"]}
    if action == "ask_more":
        lines = [x.strip() for x in typed["items"].splitlines() if x.strip()]
        return {"items": [{"kind": typed["kind"], "title": t, "options": []} for t in lines]}
    return {"text": typed["texts"].get(action, "")}


def _parts(given):
    """비밀값을 훑을 자리 — 서버(`_turn_parts`)와 같은 이름이라 거절 글의 자리가 같다."""
    out = []
    if given.get("text"):
        out.append(("글", given["text"]))
    for n, it in enumerate(given.get("items") or (), 1):
        out.append((f"물음 {n}", it["title"]))
    for a in given.get("answers") or ():
        out += [(f"답 {a['seq']}", a["answer"]), (f"근거 {a['seq']}", a["basis"])]
    return out


def _sum(parts):
    return hashlib.sha256(json.dumps(parts, ensure_ascii=False).encode("utf-8", "surrogatepass")).hexdigest()[:16]


def _page(iid, html, back=""):
    return ui.page(f"팀원 요청 #{int(iid)}", f"<style>{ui.ASKCARD_CSS}</style>"
                   f'<p class="meta"><a href="{ui.esc(ui.addr(card_loc(iid, back)))}">이슈 #{int(iid)} 화면으로</a></p>' + html, active="/issues")


def _redraw(conn, iid, code, *, token, back, err, typed, op_id, local_sum="", ask=None):
    """거절 → (코드, 카드를 다시 그린 화면, None). 친 글은 칸에 그대로 둔다. 못 닿아 거절한 화면도 단추는 켠다 — 서버가 돌아오면
    같은 폼(같은 `op_id`)을 다시 누른다."""
    fresh, draft, _down = _load(conn, iid)
    html = card(ask or fresh, me=askcopy.me(conn), token=token, back=back, names=_names(conn), draft=draft, err=err, typed=typed,
                op_id=op_id, local_sum=local_sum, run=draft_run(conn, iid))
    return code, _page(iid, html, back), None


def handle_draft(iid, form, src):
    """`POST /issues/<번호>/ask-draft` → (코드, 본문, 돌아갈 곳). 답 초안 세션 하나를 띄운다(`askdraft.start(how="manual")`).

    - 명령·세션이 보낸 요청은 403 — 행을 쓰지 않는다. 요청이 아니면 404.
    - 받은 사람이 나이고 `waiting` 이 아니면 409(사본으로 잰다).
    - 못 띄우는 까닭(자리·계정 브레이크·이미 돔, `askdraft.blocked_why`)이 있거나 띄우는 순간 다른 세션이 돌면(`RuntimeError`) 409 와
      까닭을 단 카드 — 띄우지 않고 행도 쓰지 않는다(정한 것 9).
    - 띄웠으면 303 으로 카드(`card_loc`) — 카드가 「초안을 쓰는 중」으로 서고 5초마다 다시 읽는다."""
    import askdraft         # 늦은 import — `draft_run` 과 같은 까닭
    if askweb.from_session(src):
        return 403, ui.page("팀원 요청", ui.alert("띄우지 않았다", DRAFT_REFUSED), active="/issues"), None
    token, back = _f(form, "token"), _safe_back(_f(form, "back"))
    conn = tracker.connect()
    try:
        if not tracker.is_ask(conn, iid):
            return 404, ui.page("팀원 요청", ui.empty("팀원 요청이 아니다"), active="/issues"), None
        row, me = askcopy.row(conn, iid), askcopy.me(conn)
        why = ""
        if not (me and row["to_login"].lower() == me.lower() and row["state"] == "waiting"):
            why = DRAFT_NOT_TURN
        why = why or askdraft.blocked_why(conn, iid) or ""
        if not why:
            try:
                askdraft.start(conn, iid, how="manual")
            except RuntimeError as e:
                why = str(e) or askdraft.BUSY
        if not why:
            return 303, "", card_loc(iid, back)
        fresh, draft, down = _load(conn, iid)
        html = card(fresh, me=me, token=token, back=back, names=_names(conn), draft=draft, down=down, op_id=teamsync.new_op_id(conn),
                    run=draft_run(conn, iid, why=why))
        return 409, _page(iid, ui.alert("답 초안 세션을 띄우지 않았다", why) + html, back), None
    finally:
        conn.close()


def handle_post(iid, form, src):
    """`POST /issues/<번호>/ask-turn` → (코드, 본문, 돌아갈 곳). 토큰은 부르는 쪽(콘솔)이 쟀다. `src` 는 `console.Handler._req_src()`.

    - 명령·세션이 보낸 요청은 403(서버를 부르지 않는다). 요청이 아니면 404.
    - 보낼 글을 이 PC 의 비밀값 규칙으로 먼저 훑는다 — 걸리면 422(서버 부름 0번), 사람이 「비밀값이 아니다」를 누르면 그 글에 한해 넘긴다.
      규칙을 못 읽으면 500 으로 막는다.
    - 서버에 못 닿으면 503 — 아무것도 쌓지 않고 같은 `op_id` 로 다시 누를 화면을 낸다.
    - 서버가 받으면 303 으로 카드(`card_loc`), 거절하면 그 코드와 까닭(친 글은 그대로, 새 `op_id`)."""
    if askweb.from_session(src):
        return 403, ui.page("팀원 요청", ui.alert("보내지 않았다", SESSION_REFUSED), active="/issues"), None
    token, back = _f(form, "token"), _safe_back(_f(form, "back"))
    action = _f(form, "do")
    local_ok, allow_do = _f(form, "local_ok"), _f(form, "allow_do")
    confirmed = _f(form, "local_sum")
    if local_ok:
        action, _, confirmed = local_ok.partition(":")
    elif allow_do:
        action = allow_do
    if action not in ACTIONS:
        return 400, ui.page("팀원 요청", ui.alert("보내지 않았다", "모르는 동작이다 — 화면을 새로 연다."), active="/issues"), None
    typed = _typed(form)
    conn = tracker.connect()
    try:
        if not tracker.is_ask(conn, iid):
            return 404, ui.page("팀원 요청", ui.empty("팀원 요청이 아니다"), active="/issues"), None
        op_id = _f(form, "op")
        if not (op_id and len(op_id) <= 64 and all(c.isalnum() or c in "-_" for c in op_id)):
            op_id = teamsync.new_op_id(conn)
        redraw = {"token": token, "back": back, "typed": typed}
        if action == "answer" and typed["texts"]:
            return _redraw(conn, iid, 400, err={"text": WHY["other_text"], "do": action}, op_id=op_id, **redraw)
        given = _given(action, typed) if action != "close" else {}
        parts = _parts(given)
        if parts and confirmed != _sum(parts):
            try:
                hits = askweb.local_hits(parts)
            except RuntimeError:
                return _redraw(conn, iid, 500, err={"text": WHY["rules_missing"], "do": action}, op_id=op_id, **redraw)
            if hits:
                return _redraw(conn, iid, 422, err={"text": WHY["local_secret"], "hits": hits, "local": _sum(parts), "do": action},
                               op_id=op_id, **redraw)
        local_sum = confirmed if parts and confirmed == _sum(parts) else ""
        if allow_do and _f(form, "allow"):
            given["allow"] = _f(form, "allow")        # 서버가 돌려준 것만(P9) — 폼의 숨은 칸은 서버 거절 화면이 실은 값이다
        try:
            if action == "close":
                code, resp = askweb.close(conn, iid, op_id=op_id)
            else:
                code, resp = askweb.turn(conn, iid, action, given, op_id=op_id)
        except askweb.Unreachable:
            return _redraw(conn, iid, 503, err={"text": WHY["unreachable"], "do": action}, op_id=op_id, local_sum=local_sum, **redraw)
        if 200 <= code < 300:
            return 303, "", card_loc(iid, back)
        error = resp.get("error") or ""
        err = {"text": WHY.get(error, GENERIC), "do": action, "hits": resp.get("hits") if error == "secret_found" else None,
               "allow": resp.get("allow") if error == "secret_found" else None}
        ask = resp.get("ask") if isinstance(resp.get("ask"), dict) else None
        if error == "rev_changed":
            typed = {**typed, "rev": None}
        return _redraw(conn, iid, code if 400 <= code < 600 else 502, err=err, op_id=teamsync.new_op_id(conn), local_sum=local_sum,
                       ask=ask, **{**redraw, "typed": typed})
    finally:
        conn.close()
