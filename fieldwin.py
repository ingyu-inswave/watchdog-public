"""기술지원 창 — 「날짜 × 사이트」 창 하나로 이어받은 세대를 묶고, 상태 낱말과 「날짜가 지난」·미리 고르기·목록 차례를 정한다
(이슈 #20243 판 3, 시안 `specs/2026-12-11-windows-20243-mockups/decisions.md` 판단 32·33·34·36·37·50·51·53).

창은 부모 사슬을 따라 태그 「기술지원」(`fieldstart.FIELD_TAG`)이 이어지는 뿌리 하나다. 이어받은 세대(#2431 다음 #2479)는 제
날짜가 없어 창의 날짜(뿌리 제목 `[기술지원] <날짜> <사이트>` 의 날짜)를 쓴다. 지금 세대는 안 닫힌 가장 새 세대이고, 다 닫혔으면
가장 새 세대다.

`collect` 만 트래커를 읽는다(읽기 전용, SQL 셋 — 기술지원 이슈, 마지막 사람 글, `[현장]`·`[현장 마무리]` 로그). 나머지는 순수 함수다.
`render` 는 `/field` 의 정리 띠·골라 닫기 확인 줄·창 표를 그린다(작업 16·17) — 움직임은 `web/field.js` 몫이다.
콘솔 모듈을 import 하지 않는다. `fieldstart` 는 서로 부르는 사이라(그 화면이 이 모듈을 쓴다) 속성을 부를 때만 읽는다."""
import datetime as dt

import fieldstart
import repos
import tracker
import ui

# `bin/field-wrapup` 의 `START` 와 같은 글 — 실행 파일이라 import 하지 않는다(그물 `tests/test_fieldwin.py`)
WRAP_START = "<!-- 현장후속:시작 -->"
WRAP_LOG = "[현장 마무리]"            # 마무리 스킬이 남기는 로그 머리(claude-plugin/skills/field-wrapup)
NOTE_LOG = "[현장]"                   # 현장 기록 — `[현장 메모]` 는 다른 머리다(`bin/field-wrapup` `LOG_TAGS`)
CLOSED_MAX = 5                        # 닫힘 구획에 남기는 창 수(판단 34, #20145 r2 판단 36)
PICK_IDLE = dt.timedelta(hours=24)    # 미리 고르기 — 이만큼 사람 글이 없는 지난 창(판단 37, 근거: 없음 — 시안 반응으로 확인)

# 상태 낱말(판단 51) — (낱말, 색 구실, 아이콘). 색 구실은 `web/shell.css` 토큰 이름(`--ok`·`--warn`·`--danger`·`--muted`)이다.
# 「작업 중」은 아이콘 없이 초록 점이다.
UNKNOWN = ("상태 모름", "muted", "info")
CUT = ("끊김", "danger", "warning")
WAIT = ("답 기다림", "warn", "priority_high")
BUSY = ("작업 중", "ok", "")
IDLE = ("쉬는 중", "muted", "pause_circle")
CLOSED_WORD = "닫힘"
CLOSED_LOOK = ("muted", "check_circle")


def word(frow, closed_at, *, known):
    """지금 세대의 상태 낱말 `(낱말, 색 구실, 아이콘)` — 위부터 먼저 맞는 것(판단 51). `frow` 는 그 이슈의 흐름 행(`flow.rows`, 없으면
    None — 세션도 행도 없다), `closed_at` 은 닫힌 때(안 닫혔으면 None, 닫혔는데 때가 비었으면 "" — 날짜 없이 「닫힘」), `known` 거짓은 세션 목록을
    못 모았다(흐름 행 `pending`)."""
    if not known:
        return UNKNOWN
    r = frow or {}
    lead, closed = r.get("lead"), closed_at is not None
    if not closed and lead == "bad":
        return CUT
    if not closed and r.get("asks"):
        return WAIT
    if lead in ("work", "quiet") or (lead == "wait" and r.get("pc_wait")):      # 시험이 PC 자리를 기다린다 — 세션은 일하는 중
        return BUSY
    if not closed:
        return IDLE
    return (f"{CLOSED_WORD} {closed_at[5:10]}".rstrip(),) + CLOSED_LOOK


def is_wrapped(body, log_texts):
    """마무리했나(판단 33 마무리 열) — 본문에 현장 후속 구획(`WRAP_START`)이 있거나 로그 하나가 `[현장 마무리]` 로 시작한다."""
    return WRAP_START in (body or "") or any((t or "").startswith(WRAP_LOG) for t in log_texts)


def _day(today):
    return today.isoformat() if isinstance(today, (dt.date, dt.datetime)) else str(today or "")[:10]


def stale(win, today):
    """날짜가 지난 열린 창인가(판단 53) — 창 날짜가 오늘(관제소 머신 날짜, 자정 경계)보다 앞이고 안 닫혔다. 날짜가 없으면 거짓."""
    return bool(win["date"]) and win["closed_at"] is None and win["date"] < _day(today)[:10]


def _at(text):
    try:
        return dt.datetime.fromisoformat(text)
    except (TypeError, ValueError):
        return None


def preselect(win, now):
    """「골라 닫기」에서 미리 골라 둘 창인가(판단 37) — 지난 창이고 마지막 사람 글이 `PICK_IDLE` 보다 오래됐다(글이 없으면 참)."""
    if not stale(win, now.date() if isinstance(now, dt.datetime) else now):
        return False
    last = _at(win["last"]) if win["last"] else None
    return last is None or now - last > PICK_IDLE


def _is_field(row):
    return fieldstart.FIELD_TAG in [t.strip() for t in (row["tags"] or "").split(",")]


def _root_of(iid, by_id):
    """부모 사슬을 기술지원 이슈로만 올라간 맨 위 — 고리가 있어도 멈춘다."""
    seen = {iid}
    while True:
        parent = by_id[iid]["parent_id"]
        if parent is None or parent not in by_id or parent in seen:
            return iid
        seen.add(parent)
        iid = parent


def _groups(issues):
    """뿌리 → 세대 행들(번호 차례). 태그 「기술지원」이 없는 행은 뺀다."""
    by_id = {int(r["id"]): r for r in issues if _is_field(r)}
    out = {}
    for iid in sorted(by_id):
        out.setdefault(_root_of(iid, by_id), []).append(by_id[iid])
    return out


def _closed(row):
    return row["state"] == "done"


def _date_site(title):
    """뿌리 제목 → (날짜, 사이트). 꼴(`fieldstart._TITLE_RE`)이 아니면 ("", 제목)."""
    title = title or ""
    m = fieldstart._TITLE_RE.fullmatch(title)
    if not m:
        return "", title
    return title[len(fieldstart.TITLE_HEAD) + 1:][:10], m.group(1)


_URGENT = (CUT, WAIT, BUSY, UNKNOWN, IDLE)      # 열린 세대가 여럿일 때 창이 말할 행을 고르는 차례


def _window(gens, frows, chats, wrapped, today, now):
    root = gens[0]
    open_gens = [g for g in gens if not _closed(g)]
    cur = (open_gens or gens)[-1]
    # 닫힘은 상태(`_closed`)로 가르고 날짜만 `done_at` 에서 읽는다 — 다 닫혔는데 `done_at` 이 비면 "" 다(열린 지난 창·미리 고르기가 되지 않게, 리뷰 Minor 2)
    closed_at = None if open_gens else max((g["done_at"] or "" for g in gens), default="")
    # 흐름 행은 열린 세대마다 하나이고, 다 닫힌 창은 시작점 행 하나다(`tracker.collapse_chains`). 창은 그 가운데 가장 급한 행의 말을 한다 — 지금 세대만
    # 보면 앞 세대가 묻는 동안 창이 「쉬는 중」이고 메뉴 수에서도 빠진다(이슈 #20653). 급하기가 같으면 늦은 세대의 행이다
    frow = min((frows[int(g["id"])] for g in reversed(open_gens or gens) if int(g["id"]) in frows),
               key=lambda r: _URGENT.index(word(r, None, known=not r.get("pending"))), default=None)
    w, tone, icon = word(frow, closed_at, known=not (frow or {}).get("pending"))
    lasts = [chats[int(g["id"])] for g in gens if chats.get(int(g["id"]))]
    ranks = [g["pin_rank"] for g in gens if g["pinned"]]
    date, site = _date_site(root["title"])
    win = {"root": int(root["id"]), "now": int(cur["id"]), "gen": len(gens), "site": site, "date": date,
           "repo": repos.tag_repo(root["tags"]), "word": w, "tone": tone, "icon": icon, "last": max(lasts) if lasts else None,
           "notes": sum(int(_get(g, "notes") or 0) for g in gens), "wrapped": any(int(g["id"]) in wrapped for g in gens),
           "pinned": bool(ranks), "pin_rank": min((r for r in ranks if r is not None), default=None),
           "closed_at": closed_at, "gens": [int(g["id"]) for g in gens],
           "open": [(int(g["id"]), g["state"]) for g in open_gens], "scope": (frow or {}).get("repo")}
    win["stale"] = stale(win, today)
    win["pick"] = preselect(win, now) if now is not None else False
    return win


def _get(row, key):
    try:
        return row[key]
    except (KeyError, IndexError):
        return None


def windows(issues, frows, chats, wrapped, *, today, now=None):
    """기술지원 이슈 행들 → 창 dict 목록(뿌리 번호 차례). `issues` 는 `id`·`title`·`tags`·`state`·`parent_id`·`done_at`·`pinned`·
    `pin_rank`·`notes`(그 이슈의 `[현장]` 로그 수, 없으면 0) 칸을 가진 행, `frows` 는 `{이슈 번호: 흐름 행}`, `chats` 는 `{이슈 번호: 마지막
    사람 글 created}`, `wrapped` 는 마무리한 이슈 번호 집합. 칸은 `root`·`now`·`gen`·`site`·`date`·`repo`·`word`·`tone`·`icon`·`last`·
    `notes`·`wrapped`·`pinned`·`pin_rank`·`closed_at`·`gens`(세대 번호들)·`open`(안 닫힌 세대의 `(번호, 상태)` — 골라 닫기가 보낸다)·
    `stale`·`pick` 이다. `pick`(미리 고르기)은 `now`(datetime)를
    줄 때만 잰다 — 안 주면 거짓."""
    return [_window(gens, frows or {}, chats or {}, wrapped or set(), today, now) for _root, gens in sorted(_groups(issues).items())]


def _recent(win):
    return win["last"] or ""


def hot(win):
    """목록 위 구획(답 기다림·끊김)에 서는 열린 창인가 — 메뉴의 기술지원 수(`menucount.issue_count`)가 이 창을 센다(창 하나에 하나, 리뷰 Minor 1)."""
    return win["closed_at"] is None and (win["word"], win["tone"], win["icon"]) in (WAIT, CUT)


def read_windows(conn, frows, *, today):
    """메뉴 수가 쓰는 가벼운 창 읽기(읽기 전용, SQL 하나) — `collect` 와 같은 이슈 행·같은 `windows` 규칙이고 사람 글·현장 기록·마무리는
    읽지 않는다(낱말과 닫힘만 쓴다)."""
    rows = [dict(r) for r in conn.execute(
        "SELECT id, title, tags, state, parent_id, done_at, pinned, pin_rank FROM issue_task WHERE tags LIKE ?",
        (f"%{fieldstart.FIELD_TAG}%",))]
    return windows(rows, frows, {}, set(), today=today)


def order(wins):
    """목록 차례(판단 34·36) — 답 기다림·끊김(마지막 글 최근 순) → 고정(`tracker.pin_key`) → 나머지(마지막 글 최근 순, 글 없는 창은
    끝), 닫힌 창은 끝에 늦게 닫힌 것부터 `CLOSED_MAX` 개까지."""
    opened = [w for w in wins if w["closed_at"] is None]
    top = [w for w in opened if hot(w)]
    pins = [w for w in opened if w not in top and w["pinned"]]
    rest = [w for w in opened if w not in top and not w["pinned"]]
    closed = sorted((w for w in wins if w["closed_at"] is not None), key=lambda w: w["closed_at"], reverse=True)
    return (sorted(top, key=_recent, reverse=True) + sorted(pins, key=lambda w: tracker.pin_key({"pin_rank": w["pin_rank"]}))
            + sorted(rest, key=_recent, reverse=True) + closed[:CLOSED_MAX])


def _marks(n):
    return ",".join("?" * n)


def collect(conn, frows, *, now):
    """트래커에서 창 재료를 읽어 `windows` 를 부른다(읽기 전용) — 열린 창 전부와 늦게 닫힌 `CLOSED_MAX` 창(세대까지). `frows` 는
    `{이슈 번호: 흐름 행}`(없으면 빈 사전 — 낱말은 흐름 행 없이 정한다), `now` 는 관제소 머신의 지금(datetime) — 오늘은 그 날짜다.
    차례는 `order` 가 정한다. 창마다 `repo_name`(`repos.names` 의 화면 이름, 모르는 키면 키)을 더 싣는다."""
    rows = [dict(r) for r in conn.execute(
        "SELECT id, title, tags, state, parent_id, done_at, pinned, pin_rank, body FROM issue_task WHERE tags LIKE ?",
        (f"%{fieldstart.FIELD_TAG}%",))]
    groups = _groups(rows)
    closed = sorted((g for g in groups.values() if all(_closed(r) for r in g)),
                    key=lambda g: max(r["done_at"] or "" for r in g), reverse=True)
    keep = [g for g in groups.values() if not all(_closed(r) for r in g)] + closed[:CLOSED_MAX]
    rows = [r for g in keep for r in g]
    ids = [int(r["id"]) for r in rows]
    if not ids:
        return []
    chats = {int(r[0]): r[1] for r in conn.execute(
        f"SELECT issue_id, MAX(created) FROM issue_session_chat WHERE issue_id IN ({_marks(len(ids))})"
        f" AND {tracker.CHAT_NOT_PRE} GROUP BY issue_id", ids)}
    logs = {}
    for r in conn.execute(f"SELECT issue_id, text FROM issue_log WHERE issue_id IN ({_marks(len(ids))})"
                          " AND (text LIKE ? OR text LIKE ?)", (*ids, NOTE_LOG + "%", WRAP_LOG + "%")):
        logs.setdefault(int(r[0]), []).append(r[1])
    wrapped = set()
    for r in rows:
        texts = logs.get(int(r["id"]), [])
        r["notes"] = sum(1 for t in texts if t.startswith(NOTE_LOG))
        if is_wrapped(r.pop("body"), texts):
            wrapped.add(int(r["id"]))
    wins = windows(rows, frows, chats, wrapped, today=now.date(), now=now)
    named = repos.names(conn)
    for w in wins:
        w["repo_name"] = named.get(w["repo"], w["repo"] or "")
    return wins


# ── `/field` 창 목록(작업 16·17, 판단 31·33~40·52) ─────────────────────────
# 화면 글 — 정리 띠·확인 줄·닫힘 구획·다시 열기. 확인 줄과 토스트의 수 글은 `web/field.js` 가 같은 꼴로 다시 짓는다.
BAND = "날짜가 지난 열린 창"
PICK = "골라 닫기"
STOP = "그만두기"
CLOSED_HEAD = "닫힘"
REOPEN = "다시 열기"
WRAP_YES, WRAP_NO = "함", "안 함"
NEW_HINT = "누르면 사이트·날짜·저장소 칸이 여기 펴진다"
DONE = "완료"
PIN_BACK = "field"      # `flow.FIELD_BACK` 과 같은 글 — 고정 뒤 `/field` 로 돌아온다(`flow.back_loc`, 리뷰 M5). flow 는 순환이라 import 하지 않는다
COLS = 9      # 고르기·고정 · 사이트 · 날짜 · 저장소 · 상태 · 마지막 글 · 현장 기록 · 마무리 · 동작


def _md(day):
    return day[5:10] if len(day or "") >= 10 else (day or "")


def when(text, today):
    """마지막 글 시각 — 오늘이면 `HH:MM`, 아니면 `MM-DD HH:MM`, 없으면 「—」."""
    at = _at(text) if text else None
    if at is None:
        return "—"
    return at.strftime("%H:%M") if at.date().isoformat() == _day(today) else at.strftime("%m-%d %H:%M")


def _word_html(w):
    icon = ui.icon(w["icon"]) if w["icon"] else '<span class="fw-dot" aria-hidden="true"></span>'
    return f'<span class="fw-w fw-{w["tone"]}">{icon}{ui.esc(w["word"])}</span>'


def _menu(w, token):
    """동작 판(판단 35) — 대화·이슈 정보(기록)·고정·완료. 데스크톱은 행 끝 ⋯, 폰은 길게 누르기가 연다. 고정은 `/field` 로 돌아온다.
    「완료」는 그 창 하나를 「n개 닫기」와 같은 길(10초 되돌리기 뒤 보내기, `web/field.js`)로 닫는다 — 사람의 누름이라 확인 줄은 없다.
    닫힌 창의 판은 숨고 「다시 열기」가 선다."""
    now = int(w["now"])
    pin = (f'<form method="post" action="{ui.base()}/issues/{now}/pin">{ui.hidden("token", token)}{ui.hidden("back", PIN_BACK)}'
           f'{ui.hidden("on", "0" if w["pinned"] else "1")}<button type="submit" class="fw-mi">{ui.icon("push_pin")}'
           f'<span>{"고정 풀기" if w["pinned"] else "고정"}</span></button></form>')
    return (f'<details class="fw-menu" data-fw-menu><summary class="fw-more"{ui.tip(f"#{now} 동작 — 대화·이슈 정보·고정·완료")}>'
            f'{ui.icon("more_horiz")}<span class="fw-sr">동작</span></summary><div class="fw-pop" role="menu">'
            f'<p class="fw-ph">#{now} {ui.esc(w["site"])}</p>'
            f'<a class="fw-mi" href="{ui.url(f"/issues/{now}/talk")}">{ui.icon("support_agent")}<span>대화</span></a>'
            f'<a class="fw-mi" href="{ui.url(f"/issues/{now}")}">{ui.icon("info")}<span>이슈 정보·기록</span></a>'
            f'{pin}<button type="button" class="fw-mi" data-fw-done>{ui.icon("check_circle")}<span>{DONE}</span></button>'
            '</div></details>')


def row_html(w, token, today):
    """창 한 줄 — 데스크톱은 표 행(40px), 폰은 같은 행을 두 줄(64px)로 그린다(`web/field.css`). 행 누름은 지금 세대 대화(`web/field.js`),
    사이트 칸의 링크가 스크립트 없는 길이다. 지난 열린 창만 고르기 칸이 있고 미리 고를 창(`pick`)은 그 칸이 처음부터 골라져 있다."""
    now, closed = int(w["now"]), w["closed_at"] is not None
    attrs = (f' data-fw-row="{int(w["root"])}" data-fw-now="{now}"'
             f' data-fw-close="{" ".join(f"{i}:{ui.esc(s)}" for i, s in w.get("open") or ())}"'
             + (" data-fw-stale" if w["stale"] else "") + (" data-fw-wrapped" if w["wrapped"] else ""))
    cb = (f'<input type="checkbox" class="fw-cb" data-fw-cb aria-label="#{now} {ui.esc(w["site"])} 고르기"'
          f'{" checked" if w["pick"] else ""}>' if w["stale"] and not closed else "")
    pin = f'<span class="fw-pin"{ui.tip("고정")}>{ui.icon("push_pin")}</span>' if w["pinned"] else ""
    gen = f'<span class="fw-gen"> · {int(w["gen"])}세대</span>' if int(w["gen"]) > 1 else ""
    date = _md(w["date"])
    site = (f'<a class="fw-go" href="{ui.url(f"/issues/{now}/talk")}" data-fw-go>{ui.esc(w["site"] or f"#{now}")}</a>'
            f'<span class="fw-no"> #{now}</span>' + (f'<span class="fw-pd"> · {ui.esc(date)}</span>' if date else "") + gen)
    wrap = (f'<span class="fw-ok">{ui.icon("check_circle")}{WRAP_YES}</span>' if w["wrapped"] else WRAP_NO)
    reopen = (f'<button type="button" class="fw-btn fw-reopen" data-fw-reopen>{REOPEN}</button>')
    return (f'<tr class="fw-r"{attrs}><td class="fw-c0">{cb}{pin}</td><td class="fw-site">{site}</td>'
            f'<td class="fw-date">{ui.esc(date) or "—"}</td><td class="fw-repo">{ui.esc(w.get("repo_name") or w["repo"] or "—")}</td>'
            f'<td class="fw-st">{_word_html(w)}</td><td class="fw-last fw-num">{ui.esc(when(w["last"], today))}</td>'
            f'<td class="fw-notes fw-num">{int(w["notes"])}</td><td class="fw-wu">{wrap}</td>'
            f'<td class="fw-act">{_menu(w, token)}{reopen}</td></tr>')


def render(wins, *, token, today):
    """`/field` 의 창 목록(판단 31·33·34·37·39) — 정리 띠(지난 열린 창이 있을 때만), 골라 닫기 확인 줄(스크립트가 연다), 표(열린 구획 + 「닫힘 n」 구획).
    `wins` 는 `order` 를 지난 창들이다. 열린 창도 닫힌 창도 없으면 표 머리 없이 「열린 기술지원 창이 없다」 한 줄이다. 채운 단추는 두지 않는다 —
    화면의 채운 주 단추는 시작 폼의 「기술지원 시작」 하나다(판단 39). 주소는 서버가 그린다(`data-fw-url`)."""
    head = (f'<section class="fw" data-fw data-fw-url="{ui.esc(ui.url("/issues/"))}" aria-label="기술지원 창">'
            + ui.hidden("token", token))
    if not wins:
        return (head + f'<div class="fw-empty"><p>{ui.esc(fieldstart.FIELD_EMPTY)}.</p>'
                '<p class="fw-note">현장에 나가는 날 위 칸에 고객사 이름을 넣고 시작한다.</p></div></section>')
    opened = [w for w in wins if w["closed_at"] is None]
    closed = [w for w in wins if w["closed_at"] is not None]
    n = sum(1 for w in opened if w["stale"])
    band = (f'<div class="fw-band" data-fw-band{"" if n else " hidden"}>{ui.icon("history")}'
            f'<span>{BAND} <b data-fw-stale-n>{n}</b></span><span class="fw-bnote">· 오늘({ui.esc(_md(_day(today)))}) 앞 날짜</span>'
            f'<span class="fw-sp"></span><button type="button" class="fw-btn" data-fw-pick>{PICK}</button></div>')
    confirm = ('<div class="fw-confirm" data-fw-confirm role="group" aria-label="골라 닫기 확인" hidden>'
               '<span class="fw-say" data-fw-say></span><span class="fw-bnote">닫아도 현장 기록은 이슈에 남고 「닫힘」에서 다시 연다. '
               '닫은 뒤 10초 동안 되돌릴 수 있다</span>'
               f'<button type="button" class="fw-btn" data-fw-cancel>{STOP}</button>'
               '<button type="button" class="fw-btn fw-strong" data-fw-do></button></div>')
    thead = ('<thead><tr><th class="fw-c0"><span class="fw-sr">고르기·고정</span></th><th class="fw-site">사이트</th>'
             '<th class="fw-date">날짜</th><th class="fw-repo">저장소</th><th class="fw-st">상태</th><th class="fw-last fw-num">마지막 글</th>'
             '<th class="fw-notes fw-num">현장 기록</th><th class="fw-wu">마무리</th><th class="fw-act"><span class="fw-sr">동작</span></th></tr></thead>')
    none = f'<tr class="fw-none" data-fw-none{"" if not opened else " hidden"}><td colspan="{COLS}">{ui.esc(fieldstart.FIELD_EMPTY)}</td></tr>'
    body_open = f'<tbody data-fw-open>{none}' + "".join(row_html(w, token, today) for w in opened) + "</tbody>"
    body_closed = (f'<tbody data-fw-closed{"" if closed else " hidden"}><tr class="fw-sec"><th colspan="{COLS}" scope="rowgroup">'
                   f'{CLOSED_HEAD} <span data-fw-closed-n>{len(closed)}</span></th></tr>'
                   + "".join(row_html(w, token, today) for w in closed) + "</tbody>")
    return (head + band + confirm + f'<table class="fw-t">{thead}{body_open}{body_closed}</table>'
            '<div class="fw-msg" data-fw-msg role="status" aria-live="polite"></div></section>')
