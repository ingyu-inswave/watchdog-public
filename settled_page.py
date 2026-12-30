"""저녁 한 장(이슈 #20794, 설계 6) — `/decisions?f=revert` 「세션이 정한 것」의 목록과 판. 배치와 글은 시안의 `decisions.md` 가 정본이다.

하루치는 전날 저녁 알림 뒤부터 그날 저녁 알림까지고, 오늘 것은 지금까지다(`window`). 자정으로 자르면 저녁 알림 뒤에 정한 것이 다음 날의
알림에도 그날의 화면에도 안 선다. 묶음은 넷이다(`groups`).

- `settled` 묻지 않고 정한 것 — `settled` 줄에 종류가 있는 결정(판 밖 등록 말고).
- `outside` 판 밖 발견 — 종류가 판 밖 등록인 결정과 위임 처분(`issue-dispose`). 처분의 결정 행은 제목으로 안다(`_is_disposed`).
- `small` 작은 갈림길 — 세션이 스스로 남긴 결정(`issue-decided`)과 승인 카드에 접혔던 물음(`q>0`).
- `auto` 답이 없어 제안대로 된 것.

그리기는 아무것도 쓰지 않는다. 본 것은 행이 화면에 든 때 화면이 `POST /decisions/seen` 으로 알린다. 행의 판은 `<template>` 으로 함께
싣고, 뒤집기와 유예는 화면 스크립트 몫이다. `decisions` 는 함수 안에서만 import 한다 — 그쪽이 이 모듈을 부른다."""
import contextlib
import datetime
import re

import disposition
import launchgate
import projects
import repo_state
import settle
import settleflip
import textlinks
import tracker
import ui

JOB = "dispose-digest"          # 저녁 알림 작업의 카탈로그 키(`batch.CATALOG`) — 하루를 가르는 시각은 이 작업의 시각이다
EVENING = "18:30"               # 그 작업이 없을 때
RELEASE_JOB, MORNING = "dispose-release", "09:10"       # 띄우기로 정한 이슈를 풀어 띄우는 아침 작업과 그것이 없을 때의 시각
GROUPS = {"settled": "묻지 않고 정한 것", "outside": "판 밖 발견", "small": "작은 갈림길", "auto": "답이 없어 제안대로 된 것"}
KIND_NAMES = {"outside": "판 밖 발견", "small": "작은 갈림길", "auto": "답이 없어 제안대로"}     # 종류가 없는 행의 판 머리 이름
FOLDED = ("small", "auto")
SOON = ("오늘 아침 뜸", "내일 아침 뜸", "모레 아침 뜸")
_REG_RE = re.compile(r"^\s*" + re.escape(disposition.SELF_TITLE).replace(r"\ ", r"\s*") + r"\s*")
_APPROVED_RE = re.compile(re.escape(disposition.APPROVE_TITLE).replace(r"\{\}", r"안\d+"))      # 이슈 조정자의 자가 승인
_EFFECT_RE = re.compile(rf"(?:{'|'.join(disposition.KINDS)})(?: #\d+)? 「(.*)」")


# ---- 하루 ------------------------------------------------------------------------

def _job_ats(conn, key, default):
    """그 배치 작업의 켜진 시각들 `HH:MM`(이른 것부터). 없으면 `default` 하나."""
    import batch                                             # 함수 안 — `settings_page` 와 같다
    ats = [s["at"] for s in batch.catalog_rows(conn, key)[1]]
    return sorted(a for a in ats if re.fullmatch(r"([01]\d|2[0-3]):[0-5]\d", a or "")) or [default]


def evening(conn):
    """저녁 알림의 시각 `HH:MM` — 켜진 스케줄이 여럿이면 가장 늦은 것."""
    return _job_ats(conn, JOB, EVENING)[-1]


def _date(at):
    return datetime.date.fromisoformat(at[:10])


def pick_day(raw, today):
    """주소의 `day` → 날짜. 오늘과 그 앞 7일(`decisions.REVERT_DAYS`)만 받고 나머지는 오늘이다."""
    import decisions
    try:
        day = _date(raw) if re.fullmatch(r"\d{4}-\d\d-\d\d", raw or "") else today
    except ValueError:
        return today
    return day if today - datetime.timedelta(days=decisions.REVERT_DAYS) <= day <= today else today


def window(conn, day, now):
    """`day` 한 장의 `(부터, 까지)` — 부터는 안 들고 까지는 든다."""
    at = evening(conn)
    return f"{day - datetime.timedelta(days=1)}T{at}:00", now if day == _date(now) else f"{day}T{at}:00"


def launch_day(conn, at, now):
    """`at` 에 띄우기로 정한 이슈가 뜰 날 — 그때나 그 뒤의 첫 저녁에 알리고, 알린 날이 지난 뒤의 아침 작업(`disposition.release`)이 띄운다.
    그 아침이 이미 지났는데 아직 안 떴으면 다음 아침이다."""
    day = _date(at) + datetime.timedelta(days=1 if at[11:] <= evening(conn) + ":00" else 2)
    today = _date(now)
    left = now[11:16] < _job_ats(conn, RELEASE_JOB, MORNING)[0]       # 오늘 아침 작업이 아직 남았나
    return max(day, today if left else today + datetime.timedelta(days=1))


# ---- 묶음 ------------------------------------------------------------------------

def _is_disposed(row):
    return row["answered_by"] == "session-decided" and bool(_REG_RE.match(row["title"]) or _APPROVED_RE.fullmatch(row["title"]))


def _group_of(row, line):
    if row["answered_by"] != "session-decided":
        return "auto"
    if line is not None and line["kind"] in settle.KINDS:
        return "outside" if line["kind"] == "outside" else "settled"
    return "outside" if _is_disposed(row) else "small"


def _moved_away(conn, row, memo):
    """팀으로 올라가 팀 이슈 쪽에 같은 결정이 있는 옛 행 — 두 번 서지 않게 옛 것을 뺀다."""
    import decisions
    iid = row["issue_id"]
    if iid not in memo:
        memo[iid] = decisions._moved_issue(conn, iid) is not None
    return memo[iid] and decisions._moved(conn, row["id"]) is not None


def _orphans(conn, lo, hi):
    """결정 행이 없는 위임 처분의 효과 줄. 처분은 늘 결정을 함께 남기므로 보통 없다 — 뒤집을 물음이 없어 보이기만 한다."""
    out = []
    for r in conn.execute("SELECT id, issue_id, text, at FROM issue_log WHERE at>? AND at<=? AND src_kind=? AND text LIKE ? ORDER BY id",
                          (lo, hi, disposition.SRC_KIND, disposition.HEAD + "%")):
        kind, m = disposition._effect_kind(r["text"]), _EFFECT_RE.match(r["text"][len(disposition.HEAD):].strip())
        if m and not conn.execute("SELECT 1 FROM issue_decision WHERE issue_id=? AND title=?",
                                  (r["issue_id"], f"{disposition.SELF_TITLE} {m[1]}")).fetchone():
            out.append({"key": f"log{r['id']}", "did": 0, "q": 0, "issue_id": r["issue_id"], "group": "outside", "kind": "", "row": None,
                        "ask": None, "made": None, "title": m[1], "pick": kind, "at": r["at"], "flipped": False})
    return out


def _row_of(conn, row, q, group, line):
    ask, made = settleflip.look(conn, row["id"], q)
    prev = ask.prev if ask else None
    pick = tracker._answer_label(row)
    if ask:
        opt = (prev["answer_opt"] or 0) if prev is not None else ask.now
        pick = (_split(ask.opts[opt - 1])[0] if 1 <= opt <= len(ask.opts)
                else f"글로 적음 — {prev['answer']}" if prev is not None else ask.said)
    title = ask.title if ask else row["title"]
    return {"key": f"{row['id']}.{q}" if q else str(row["id"]), "did": row["id"], "q": q, "issue_id": row["issue_id"], "group": group,
            "kind": line["kind"] if line is not None else "", "row": row, "ask": ask, "made": made,
            "title": _REG_RE.sub("", title) or title, "pick": pick, "at": row["answered_at"], "flipped": prev is not None}


def groups(conn, day, inside, *, now=None):
    """`day`(`YYYY-MM-DD`)에 설 행을 `GROUPS` 의 차례로 묶는다. `inside` 는 이슈가 보는 저장소 안인가를 재는 함수(None 이면 모두).

    묶음 안은 열린 이슈가 먼저고 같은 이슈끼리 붙는다 — 도는 세션은 틀린 결정 위에 계속 쌓는다. 그 안은 늦게 정한 것이 위다. 사람이 뒤집은
    것은 그대로 서고, 다시 물은 것(열림)과 승인하며 사람이 바꾼 갈림길은 안 선다."""
    now = now or tracker._now()
    lo, hi = window(conn, _date(day), now)
    lines = {r["did"]: r for r in conn.execute(
        "SELECT s.* FROM settled s JOIN issue_decision d ON d.id=s.did WHERE s.q=0 AND d.answered_at>?", (lo,))}
    picked = [(r, 0, _group_of(r, lines.get(r["id"])), lines.get(r["id"])) for r in tracker.unpicked_answers(conn, lo)]
    for s in conn.execute("SELECT s.* FROM settled s JOIN issue_decision d ON d.id=s.did WHERE s.q>0 AND s.mode='settled' AND d.state='answered'"
                          " AND d.answered_at>? AND (s.flip_did IS NOT NULL OR s.pick IS NULL OR s.pick=s.rec)", (lo,)).fetchall():
        picked.append((tracker.get_decision(conn, s["did"]), s["q"], "small", s))
    memo = {}
    rows = [_row_of(conn, r, q, g, line) for r, q, g, line in picked
            if lo < r["answered_at"] <= hi and (inside is None or inside(r["issue_id"])) and not _moved_away(conn, r, memo)]
    rows += [r for r in _orphans(conn, lo, hi) if inside is None or inside(r["issue_id"])]
    ids = sorted({r["issue_id"] for r in rows})
    info = {r["id"]: r for r in conn.execute(
        f"SELECT id, title, state FROM issue_live WHERE id IN ({','.join('?' * len(ids))})", ids)}
    for r in rows:
        i = info.get(r["issue_id"])
        r["issue"], r["done"] = i["title"] if i else "", bool(i) and i["state"] == "done"
    out = {}
    for g in GROUPS:
        mine = sorted((r for r in rows if r["group"] == g), key=lambda r: (r["at"], r["did"], -r["q"]), reverse=True)
        last = {}
        for r in mine:
            last.setdefault(r["issue_id"], (r["at"], r["issue_id"]))
        mine.sort(key=lambda r: last[r["issue_id"]], reverse=True)
        mine.sort(key=lambda r: r["done"])
        out[g] = mine
    return out


# ---- 행이 말하는 것 ----------------------------------------------------------------

def _split(option):
    """보기 글 → (머리, 고르면 생기는 일, 권하는 이유)."""
    import decisions
    s = decisions.split_label(option)
    head, detail = s["head"], s["detail"]
    if not detail:
        head, _sep, detail = head.partition(" — ")
    return head.strip(), detail.strip(), s["rec_note"]


def _waits(conn, r, today):
    """띄우기로 정했고 아직 안 떴나. 막 정해 이슈가 아직 없으면 오늘 것만 그렇다 — 지난 날 것은 세션이 안 만든 것이다."""
    if r["flipped"] or not r["ask"] or r["kind"] not in ("launch", "outside"):
        return False
    if r["made"]:
        return disposition._will_launch(conn, r["made"]["id"])
    ask = r["ask"]
    return today and 1 <= ask.now <= len(ask.opts) and settle._want(ask.opts[ask.now - 1]) == "launch"


def _state(r):
    """뒤집은 행의 `(아이콘, 색, 글, 가서 볼 이슈)`. 아직 안 뒤집었으면 None."""
    if not r["flipped"]:
        return None
    prev, made, st = r["ask"].prev, r["made"], r["ask"].line["flip_state"]
    to = made["id"] if made and st in ("issue", "wait") else prev["issue_id"]
    num = f"#{to}"
    if st == "session":
        return "check_circle", "ok", "세션이 받음", to
    if st == "round":
        return "play_circle", "go", "다음 회차가 뜸", to
    if st == "followup":
        return "arrow_right_alt", "go", f"후속 이슈 {repo_state.josa(num, '이', '가')} 뜸", to
    if st == "issue":
        if not made:
            return "check_circle", "ok", f"{repo_state.josa(num, '이', '가')} 받음", to
        want = settle._want(r["ask"].opts[prev["answer_opt"] - 1]) if prev["answer_opt"] else ""
        if made["state"] == "done" and (want != "drop" or made["end_kind"] != "절단"):
            return "check_circle", "ok", f"{repo_state.josa(num, '은', '는')} 이미 끝남", to
        if made["state"] == "done":
            said = "기다리던 이슈를 닫음" if r["kind"] == "launch" else f"{repo_state.josa(num, '을', '를')} 닫음"
            return "check_circle", "ok", said, to
        if disposition.is_held(made):
            return "check_circle", "ok", "기다리는 이슈를 바꿈", to
        if want == "launch":
            return "play_circle", "go", f"{repo_state.josa(num, '이', '가')} 뜸", to
        if want == "register":
            return "check_circle", "ok", f"{repo_state.josa(num, '을', '를')} 남겨 둠", to
        return "check_circle", "ok", f"{repo_state.josa(num, '이', '가')} 받음" if prev["answer_opt"] else f"{num} 에 글을 더함", to
    if st == "wait":
        return "schedule", "wait", "기다리는 중", to
    if st == "failed":
        return "warning", "bad", "전하지 못함", to
    return "hourglass_top", "wait", "보내는 중", to


def _back_here(r):
    """생긴 이슈 대신 원래 이슈가 받게 되는 보기 `(머리, 원래 이슈)` 또는 None — `settleflip` 은 원래 이슈가 열려 있을 때 「이 판에서 고친다」 로
    바꾸면 원래 이슈에 전한다. 지금 그 보기면 바꿀 것이 없어 말하지 않는다."""
    ask = r["ask"]
    if r["done"] or not ask:
        return None
    prev = ask.prev
    now = (prev["answer_opt"] or 0) if prev is not None else ask.now
    return next(((settle.label(o), r["issue_id"]) for n, o in enumerate(ask.opts, 1) if n != now and settle._want(o) == "here"), None)


def _made_receiver(conn, made, back, live):
    """이미 생긴 이슈 `made` 가 받을 때의 `(이름, 하는 일)` — `settleflip._change` 가 이슈의 상태마다 하는 일이다. `back`(`_back_here`)의
    보기만은 그 이슈를 닫고 원래 이슈가 받아 세션이 뜨거나 도는 세션에 들어간다 — 그 보기를 따로 말한다."""
    iid = made["id"]
    if made["state"] == "done":
        kid = settleflip.open_follow(conn, iid)
        text = "글로 적으면 후속 이슈" + (f" {repo_state.josa(f'#{kid}', '이', '가')} 바꾼다." if kid else "가 떠서 바꾼다.")
        moved = f"「{back[0]}」 쪽으로 바꾸면 {repo_state.josa(f'#{back[1]}', '이', '가')} 받" if back else ""
        if made["end_kind"] == "절단":
            return f"닫아 둔 #{iid}", "띄우거나 남기면 다시 연다. " + (f"{moved}는다. " if back else "") + text
        return f"이미 끝난 #{iid}", (f"{moved}고, 다른 보기로는 바꿀 것이 없다. " if back else "바꿀 것이 없다. ") + text
    if settleflip._running(conn, iid):
        return f"지금 도는 #{iid}", ("이미 돌고 있어 띄우거나 닫지 않는다. 글로 적으면 그 세션이 받는다."
                                    + (f" 「{back[0]}」 쪽으로 바꾸려면 그 세션을 먼저 끈다." if back else ""))
    moved = ""
    if back:
        who, how = _open_receiver(conn, back[1], live)
        who = who if who.startswith("#") else f"#{back[1]} 의 {who}"
        moved = f" 「{back[0]}」 쪽으로 바꾸면 그 이슈를 닫고 {repo_state.josa(who, '이', '가')} 받는다 — {how}"
    if disposition._will_launch(conn, iid):
        if not back:
            return "아직 안 뜬 이슈", "만들어 둔 이슈를 고른 대로 바꾼다. 세션은 뜨지 않는다."
        return "아직 안 뜬 이슈", f"{moved.strip()} 다른 보기로는 만들어 둔 이슈만 바꾸고 세션은 뜨지 않는다."
    if disposition.is_held(made):
        return f"등록해 둔 #{iid}", "새 이슈를 만들지 않고 그 이슈를 닫거나, 보류가 풀리면 띄운다." + moved
    if why := launchgate.block(conn, made, by="answer"):
        return f"등록해 둔 #{iid}", f"{why}. 닫기만 되고 지금은 안 뜬다." + moved
    return f"등록해 둔 #{iid}", "새 이슈를 만들지 않고 그 이슈를 띄우거나 닫는다." + moved


def _open_receiver(conn, iid, live):
    """열린 이슈 `iid` 가 받을 때의 `(이름, 하는 일)` — `settleflip._send` 가 가는 길이다."""
    if not tracker.is_mine(conn, iid):
        return f"#{iid} 의 담당자", "담당자의 관제소가 이어서 바꾼다."
    if iid in live:
        return "지금 도는 세션", "하던 일에 이어서 바꾼다."
    if why := settleflip.waits(conn, iid):
        return f"#{iid} 의 다음 회차", f"{why}. 지금은 안 뜨고, 뒤집은 것은 다음 회차가 읽는다."
    return f"#{iid} 의 다음 회차", "새 회차가 떠서 바꾼다."


def _receiver(conn, r, live):
    """누가 받나 — `(이름, 하는 일)`. `settleflip` 이 받는 쪽을 고르는 차례 그대로다."""
    iid, made = r["issue_id"], r["made"]
    if made and not tracker.is_mine(conn, made["id"]):
        return f"#{made['id']} 의 담당자", "담당이 다른 사람이라 뒤집은 것만 적는다. 담당자에게 직접 알려야 한다."
    if made:
        return _made_receiver(conn, made, _back_here(r), live)
    if r["done"]:
        ended = repo_state.josa(f"#{iid}", "은", "는")
        if kid := settleflip.open_follow(conn, iid):
            return f"방금 뜬 후속 이슈 #{kid}", f"{ended} 끝났고, 먼저 뜬 후속 이슈가 함께 바꾼다."
        return "새로 뜨는 후속 이슈", f"{ended} 끝났다. 후속 이슈가 떠서 바꾼다."
    return _open_receiver(conn, iid, live)


def _reasons(r):
    """결정 글 → (권한 까닭, 배경 줄들, 볼 것). 카드 글이 아닌 본문(위임 처분, `issue-decided`)은 그 자체가 까닭이다."""
    import decisions
    row, q = r["row"], r["q"]
    body = row["body"] or ""
    if not body.startswith(tracker.DECISION_PREFIX) and not row["default_opt"]:
        return decisions._body_text(row), [], []
    m = decisions.decision_model(row)
    why = m["memo"] or decisions._NOTE_NUM_RE.sub("", decisions._cut_default(decisions._strip_head(row))[1], count=1).strip()
    if q:
        why = next((o["note"] for s in m["bundle"]["subs"] if s["n"] == q for o in s["opts"] if o["rec"]), "")
    elif not why and r["ask"]:
        why = next(filter(None, (_split(o)[2] for o in r["ask"].opts)), "")
    bg = decisions.bg_lines_nl(projects._plain(m["pre"] or ""))
    if m["metrics"]:
        bg.append(decisions.metric_text(m["metrics"]))
    return why, bg, [*m["see_q"].get(q, ()), *m["see"]]


# ---- 그리기 ----------------------------------------------------------------------

def _stat(st):
    ic, color, said, _to = st
    return f'<span class="ev-stt ev-{color}">{ui.icon(ic)}{ui.esc(said)}</span>'


def _opt(n, option, r):
    ask = r["ask"]
    now = (ask.prev["answer_opt"] or 0) if r["flipped"] else ask.now
    head, detail, _why = _split(option)
    on = n == now
    word = ("세션이 정함" if n == ask.now else "뒤집음") if on else "되뒤집기" if n == ask.now else "뒤집기"
    mark = ui.icon("check") if on else f'<span class="ev-k num" aria-hidden="true">{n}</span>'
    return (f'<button type="button" class="ev-opt {"ev-on" if on else "ev-can"}" data-opt="{n}" aria-pressed="{"true" if on else "false"}">{mark}'
            f'<span><span class="ev-h">{ui.esc(head)}</span>' + (f'<span class="ev-d">{ui.esc(detail)}</span>' if detail else "")
            + f'</span><span class="ev-act">{word}</span></button>')


@textlinks.one_text()
def _panel(conn, token, r, *, live, reask, gone, st):
    """행 하나의 판 — 받는 곳, 보기, 글로 적기, 까닭, 배경, 볼 것(시안 A9). 뒤집을 보기가 첫 화면에 들게 배경이 뒤다."""
    import decisions
    iid, ask = r["issue_id"], r["ask"]
    addr = f"#{iid}.{r['row']['seq']}" if r["row"] else f"#{iid}"
    name = settle.KINDS.get(r["kind"]) or KIND_NAMES.get(r["group"], "")
    by = f'<span>{decisions.ANSWERED_BY_LABEL[r["row"]["answered_by"]]}</span>' if r["group"] == "auto" else ""
    with textlinks.by_decision(r["row"]) if r["row"] else contextlib.nullcontext():
        title = textlinks.esc(r["title"])
    out = (f'<div class="ev-pm"><span class="num">{addr}</span><span>{name}</span><span class="num">{ui.esc(r["at"][11:16])}</span>{by}</div>'
           f'<h2 tabindex="-1">{title}</h2>'
           f'<a class="ev-el" href="{ui.base()}/issues/{iid}?back=/decisions">{ui.esc(r["issue"] or f"#{iid}")}</a>')
    if ask:
        who, what = _receiver(conn, r, live)
        out += (f'<div><p class="ev-lab">다른 보기를 누르면 받는 곳</p><p><b>{ui.esc(who)}</b> — {ui.esc(what)}</p></div>'
                '<div class="ev-opts" role="group" aria-label="보기">' + "".join(_opt(n, o, r) for n, o in enumerate(ask.opts, 1)) + '</div>')
        wrote = ask.prev["answer"] if r["flipped"] and not ask.prev["answer_opt"] else ""
        more = (f'<details class="ev-note"{" open" if wrote else ""}><summary>{ui.icon("edit_note")}글로 적어 뒤집기{ui.icon("expand_more")}</summary>'
                f'<textarea aria-label="어떻게 바꿀지" placeholder="어떻게 바꿀지 적는다">{ui.esc(wrote)}</textarea>'
                '<button type="button" class="btn sm ghost" data-textflip>이 글로 뒤집기</button></details>')
        if reask:
            more += (f'<form class="rev" action="{ui.base()}/decisions/{r["did"]}/reopen" method="post">' + ui.hidden("token", token)
                     + f'<button type="submit" class="ev-lnk">{ui.icon("call_split")}다시 묻게 하기</button></form>')
        out += f'<div class="ev-more">{more}</div>'
    else:
        out += f'<p>{ui.esc(r["pick"])}</p>'
    if r["row"]:
        why, bg, see = _reasons(r)
        with textlinks.by_decision(r["row"]):
            if why:
                out += f'<div><p class="ev-lab">세션이 권한 까닭</p><p>{textlinks.esc(why)}</p></div>'
            if bg:
                out += '<div class="ev-bg"><p class="ev-lab">배경</p>' + "".join(f"<p>{textlinks.esc(b)}</p>" for b in bg) + '</div>'
        out += decisions.see_html(see) + decisions.answer_strip(r["row"], gone)
    foot = _stat(st) + f'<a class="ev-lnk" href="{ui.base()}/issues/{st[3]}">열기</a>' if st else ""
    return f'<div class="ev-pan"><div class="ev-pb">{out}</div><div class="ev-pf" role="status">{foot}</div></div>'


def _row(conn, token, r, *, today, live, reask, gone, now):
    st, ask, prev = _state(r), r["ask"], r["ask"].prev if r["ask"] else None
    big = r["group"] == "settled"
    soon = SOON[(launch_day(conn, r["at"], now) - _date(now)).days] if _waits(conn, r, today) else ""
    attrs = {"data-row": r["key"], "data-did": r["did"], "data-q": r["q"], "data-reask": int(reask)}
    if ask:
        attrs |= {"data-addr": ask.addr, "data-flip": f"{ui.base()}/decisions/{r['did']}/flip", "data-first": ask.now,
                  "data-pick": (prev["answer_opt"] or 0) if prev is not None else ask.now,
                  "data-text": prev["answer"] if prev is not None and not prev["answer_opt"] else "",
                  "data-state": ask.line["flip_state"] if st else ""}
    find = ui.find_attrs(f"{ask.addr if ask else r['issue_id']} {r['title']} {r['issue']}", (r["issue_id"],), r["key"])
    end = _stat(st) if st else f'<span class="ev-dk">{soon}</span>' if soon else ""
    return (f'<li class="ev-row{" ev-big" if big else ""}"' + "".join(f' {k}="{ui.esc(str(v))}"' for k, v in attrs.items()) + find + '>'
            f'<button type="button" class="ev-rm" data-nav-item><span class="ev-q ev-el"><span class="ev-no num">#{r["issue_id"]}</span>{ui.esc(r["title"])}</span>'
            f'<span class="ev-pick">{ui.icon("check") if big else ""}<span class="ev-el">{ui.esc(r["pick"])}</span>'
            + (f'<span class="ev-ph ev-mut">{soon}</span>' if soon else "") + '</span></button>'
            + (f'<div class="ev-rs">{end}</div>' if end else "")
            + f'<template>{_panel(conn, token, r, live=live, reask=reask, gone=gone, st=st)}</template></li>')


def _numbers(conn, lo, hi, today):
    """그날의 거절, 되돌림, 풀림, 표본 대조, 아직 안 알린 보류 이슈 — `disposition.digest` 가 센 값. 그 함수는 「그 뒤로 지금까지」만 세므로
    지난 날은 그날 끝부터 센 것을 뺀다."""
    d = disposition.digest(conn, lo, hi)
    if today:
        return d
    after = disposition.digest(conn, hi, disposition._shift(hi, disposition.SAMPLE_DAYS))
    left = {k: n - after["rejected"].get(k, 0) for k, n in d["rejected"].items()}
    return {"rejected": {k: n for k, n in left.items() if n > 0}, "reversed": d["reversed"] - after["reversed"],
            "released": d["released"] - after["released"], "held_unreported": [],
            "sample": tuple(a - b for a, b in zip(d["sample"], after["sample"]))}


def _numbers_html(d, made, inside, shown):
    """판 밖 발견 묶음 아래 한 줄 — 셀 것이 하나도 없으면 "". 까닭별 거절 수는 누르면 펴진다. 수는 저장소로 안 갈리므로 거른 화면에서는 밝힌다.
    `made` 는 이미 행이 말한 이슈, `shown` 은 묶음에 행이 있나다."""
    n_rej, (n, person, match) = sum(d["rejected"].values()), d["sample"]
    held = [i for i in d["held_unreported"] if i not in made and (inside is None or inside(i))]
    if not (n_rej or d["reversed"] or d["released"] or n or held or shown):
        return ""
    rej = f"<span>거절 {n_rej}</span>"
    if n_rej:
        why = " · ".join(f"{k} {v}" for k, v in d["rejected"].items())
        rej = f'<details class="ev-rej"><summary>거절 {n_rej}{ui.icon("expand_more")}</summary><span>{ui.esc(why)}</span></details>'
    bits = [rej, f"<span>풀림 {d['released']}</span>"]
    if d["reversed"]:
        bits.append(f"<span>되돌림 {d['reversed']}</span>")
    if n:
        bits.append(f"<span>표본 대조 {person}건 가운데 {match}건 일치</span>" if person else f"<span>표본 대조 {n}건 답을 기다림</span>")
    out = (f'<div class="ev-gf num">{"<span>저장소 전체</span>" if inside is not None else ""}{"".join(bits)}'
           f'<a class="ev-lnk" href="{ui.base()}/delegate">맡길 거리</a></div>')
    if held:
        out += ('<p class="ev-gf num"><span>저녁에 알린 뒤 풀릴 이슈</span>'
                + "".join(f'<a class="ev-lnk" href="{ui.base()}/issues/{i}?back=/decisions">#{i}</a>' for i in held) + '</p>')
    return out


def _bands(conn, today, lo, hi):
    """그날 브레이크로 꺼져 아직 꺼진 종류의 띠."""
    out = ""
    for kind, got in settle.off_whys(conn).items():
        name = settle.KINDS[kind]
        if not lo < got["at"] <= hi:
            continue
        at = _date(got["at"])
        since = "오늘" if at == today else f"{at.month}월 {at.day}일"
        n = settle.off_counts(got["text"])
        why = f"본 것 {n[0]}건 가운데 {n[1]}건을 뒤집어 다시 묻는 비율 {n[2]}퍼센트를 넘었다." if n else got["text"]
        topic = repo_state.josa(name, "은", "는")[len(name):]
        out += (f'<div class="ev-band" role="status">{ui.icon("pause_circle")}<div><b>「{name}」{topic} {since}부터 다시 묻는다.</b> {ui.esc(why)}<br>'
                f'<a class="ev-lnk" href="{ui.base()}/settings#sec-g-settle">설정에서 다시 켜기</a></div></div>')
    return out


def render(conn, token, *, day, inside, now):
    """`day`(주소의 글 그대로, 비면 오늘)의 한 장. 칩 줄과 필터 칸은 `decisions.render_page` 가 그린다."""
    import decisions
    today = _date(now)
    d = pick_day(day, today)
    is_today, (lo, hi) = d == today, window(conn, d, now)
    gs = groups(conn, d.isoformat(), inside, now=now)
    rows = [r for g in gs.values() for r in g]
    live = decisions._live_issues(conn, sorted({r["issue_id"] for r in rows}))
    gone = decisions.gone_map(conn, [r["row"] for r in rows if r["row"]])

    def href(to):
        return "/decisions?f=revert" + ("" if to == today else f"&amp;day={to}")
    prev, nxt = d - datetime.timedelta(days=1), d + datetime.timedelta(days=1)
    has_prev = prev >= today - datetime.timedelta(days=decisions.REVERT_DAYS)
    back = "어제" if is_today else f"{prev:%m-%d}"

    def step(to, name, ic):
        return f'<a class="ev-ib" href="{ui.base()}{href(to)}" aria-label="{name}" title="{name}" data-keepq>{ui.icon(ic)}</a>'
    flipped = sum(1 for r in rows if r["flipped"])
    count = f"{len(rows)}건" + (f" 가운데 {flipped}건 뒤집음" if flipped else " — 틀린 것만 뒤집는다")
    head = (f'<div class="ev-day ev-dk"><h2>{d.month}월 {d.day}일 저녁</h2>' + (step(prev, "앞 날", "chevron_left") if has_prev else "")
            + ("" if is_today else step(nxt, "다음 날", "chevron_right"))
            + (f'<span class="ev-mut num" data-count>{count}</span>' if rows else "") + '</div>')
    body = _bands(conn, today, lo, hi)
    if not rows:
        when = "오늘" if is_today else f"{d.month}월 {d.day}일"
        body += (f'<div class="ev-void"><p>{ui.icon("check_circle")}{repo_state.josa(when, "은", "는")} 그대로 두면 된다.</p>'
                 '<p class="ev-mut">세션이 묻지 않고 정한 것이 생기면 저녁에 여기로 모인다.</p>'
                 + (f'<a class="btn sm ghost" href="{ui.base()}{href(prev)}" data-keepq>{back} 저녁 것 보기</a>' if has_prev else "") + '</div>')
    mark = f'<span class="ev-end ev-ph ev-mut num">{d:%m-%d} 저녁</span>'          # 폰은 날짜 줄이 없어 첫 묶음 머리가 날을 말한다
    made = {r["made"]["id"] for r in rows if r["made"]}
    for g, items in gs.items():
        tail = _numbers_html(_numbers(conn, lo, hi, is_today), made, inside, bool(items)) if g == "outside" else ""
        if not items and not tail:
            continue
        ch = sum(1 for r in items if r["flipped"])
        title = (f'<b>{GROUPS[g]}</b><span class="num">{len(items)}</span>'
                 + (f'<span class="ev-mut" data-flipped>뒤집음 <span class="num">{ch}</span></span>' if ch else "") + mark)
        mark = ""
        ul = "<ul>" + "".join(_row(conn, token, r, now=now, today=is_today, live=live, gone=gone.get(r["did"], ()),
                                   reask=bool(r["ask"]) and not r["q"] and not _locked(conn, r["row"])) for r in items) + "</ul>" if items else ""
        if g in FOLDED:
            body += (f'<details class="ev-g" data-group="{g}" data-wd-fgroup data-keep-tab="ev-{g}"><summary class="ev-gh" data-nav-item>{title}'
                     f'{ui.icon("expand_more")}</summary>{ul}</details>')
        else:
            body += f'<section class="ev-g" data-group="{g}" data-wd-fgroup><h3 class="ev-gh">{title}</h3>{ul}{tail}</section>'
    links = f'<a class="ev-lnk" href="{ui.base()}{href(prev)}" data-keepq>{back} 저녁 것 보기</a>' if rows and has_prev else ""     # 빈 날은 위 단추가 간다
    if not is_today:
        links += f'<a class="ev-lnk" href="{ui.base()}{href(today)}" data-keepq>오늘 저녁 것 보기</a>'
    body += f'<p class="ev-tail ev-ph">{links}</p>' if links else ""
    return (f'<div class="ev" data-ev data-day="{d}" data-grace="{decisions.BULK_GRACE_SECONDS}" data-token="{ui.esc(token)}"'
            f' data-seen="{ui.base()}/decisions/seen">{head}<div class="ev-two"><div class="ev-col" data-ev-list>{body}</div>'
            '<aside class="ev-col" data-ev-pane aria-label="정한 것 하나"></aside></div></div>')


def _locked(conn, row):
    """다시 열 수 없는 팀 결정(이슈 #2294 판 C 3.3) — 「다시 묻게 하기」만 안 선다. 뒤집기는 새 결정이라 된다."""
    import decisions
    return tracker.team_locked(conn, "issue_decision", row["issue_id"], row["id"]) or decisions._moved_issue(conn, row["issue_id"]) is not None
