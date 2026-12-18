"""다시 챙길 날 창(이슈 #20147 작업 5) — 행 메뉴·판·시트·정보 면·대화 메뉴가 모두 같은 창을 연다(판단 14·15).

`GET /issues/<N>/recheck[?back=…]` 은 화면 한 장(새 탭이나 스크립트가 없을 때)이고 `&frag=1` 은 web/resv.js 가 `<dialog class="rsv">` 에
싣는 조각이다 — 창 여닫기와 `.rsv` 꼴은 예약 창(`resv_view`)과 같고 폼만 따로다. 폼은 `form[data-rc-do=set|clear]` 라 resv.js 의 보내기
(`data-rs-do`)와 안 엉키고, 고른 것에 단추 글을 맞추기·보내기·10초 되돌리기는 web/recheck.js 가 한다.

`POST /issues/<N>/recheck` 은 `act`(set·clear·undo)를 `recheckact` 에 넘긴다. 화면 글은 decisions.md 4.2 그대로다."""
import datetime as _dt
import json
import re
import sqlite3
import sys
import urllib.parse

import issues
import next_view
import recheck
import recheckact
import reserve
import sessguard
import sessionlist
import tracker
import ui

ACTION = "recheck"
TITLE = "다시 챙길 날"
NOTE_LABEL = "기다리는 것(비워도 된다)"
NOTE_HINT = "목록 행에 보인다. 「제품 담당 확인」, 「2주 동안 연락 없으면 끝」처럼 짧게."
WHY = "그날 「내 차례」에 선다. 세션은 뜨지 않는다. 그때까지는 보관함에 있어, 회신이 먼저 오면 보관함이나 검색에서 연다."
LIVE_WARN = "세션이 일하는 중이다. 목록에서는 그날까지 빠지고 세션은 그대로 돈다"
SINCE_TODAY = recheck.SINCE_TODAY


def href(iid, back=""):
    """창의 주소 — 스크립트가 없거나 새 탭이면 화면 한 장이다. `back` 은 끝나고 돌아갈 화면."""
    return f"/issues/{int(iid)}/{ACTION}" + ("?back=" + urllib.parse.quote(back, safe="/") if back else "")


def _add(day, n):
    return (_dt.date.fromisoformat(day) + _dt.timedelta(days=n)).isoformat()


def _gap(a, b):
    return (_dt.date.fromisoformat(b) - _dt.date.fromisoformat(a)).days


def _busy(conn, iid, today):
    """날짜 → 그날 다시 챙길 날이 걸린 다른 열린 이슈 수(앞날만)."""
    out = {}
    for r in conn.execute("SELECT archived_until FROM issue_task WHERE state<>'done' AND wait_since<>'' AND archived_until>?"
                          " AND id<>?", (today, iid)):
        out[r["archived_until"]] = out.get(r["archived_until"], 0) + 1
    return out


def _right(at, busy):
    """빠른 선택 오른쪽 글 — `12-16(수)`, 그날 것이 있으면 `그날 챙길 것 2건 · 12-16(수)`."""
    n = busy.get(at, 0)
    return (f"그날 챙길 것 {n}건 · " if n else "") + recheck.day(at)


def since_text(since, today):
    if not since or since >= today:
        return SINCE_TODAY
    return f"기다린 지 {_gap(since, today)}일 · {recheck.day(since)}부터"


def go_label(*, on, cur, at, note_moved):
    """넣는 단추의 글과 눌림 — (글, 눌리나). web/recheck.js 의 `go` 와 같은 규칙."""
    if not at:
        return recheckact.TOO_EARLY, False
    if not on or at != cur:
        return f"{recheck.day(at)}에 다시 챙긴다", True
    return ("적은 것만 바꾸기", True) if note_moved else (recheckact.SAME, False)


def _radio(value, name, right, on, attr=""):
    return (f'<label><input type="radio" name="at" value="{value}"{" checked" if on else ""}><span><span class="n">{name}</span> '
            f'<span class="d"{attr}>{ui.esc(right)}</span></span></label>')


def _form(iid, token, act, was, back, inner, attrs=""):
    return (f'<form class="rsv-f" action="{ui.addr(f"/issues/{iid}/{ACTION}")}" method="post" data-rc-do="{act}"{attrs}>'
            + ui.hidden("token", token) + ui.hidden("act", act) + ui.hidden("was", was) + ui.hidden("back", back) + inner + "</form>")


def _set_form(conn, row, *, token, back, today, live):
    iid, cur, on = row["id"], row.get("archived_until") or "", recheck.on(row)
    keep = bool(cur) and (on or cur > today)
    future = bool(cur) and cur > today
    busy = _busy(conn, iid, today)
    rows = ""
    if keep:
        late = _gap(cur, today)
        rows += _radio("keep", "지금 날짜 그대로", recheck.day(cur) + (f" · {late}일 지남" if late > 0 else " · 오늘" if late == 0 else ""),
                       future)
    for name, n in recheck.QUICK:
        at = _add(today, n)
        rows += _radio(at, name, _right(at, busy), not future and n == 7)
    tomorrow = _add(today, 1)
    rows += _radio("pick", "날짜 고르기", "", False, " data-rc-day")
    rows += (f'<div class="rsv-day"><input type="date" name="day" aria-label="다시 챙길 날" value="{cur if future else tomorrow}"'
             f' min="{tomorrow}"></div>')
    since, note = row.get("wait_since") or today, row.get("wait_note") or ""
    body = (f'<fieldset class="dg-end"><legend>언제</legend><div class="opts">{rows}</div></fieldset>'
            f'<label class="rsv-ck"><span>{NOTE_LABEL}</span><input type="text" name="note" maxlength="{recheck.NOTE_MAX}"'
            f' value="{ui.esc(note)}" autocomplete="off"></label><p class="rsv-why">{NOTE_HINT}</p>'
            f'<div class="rc-sn"><span data-rc-sn-t>{ui.esc(since_text(since, today))}</span>'
            f' <button type="button" class="btn sm ghost" data-rc-sn>첫날 고치기</button></div>'
            f'<label class="rsv-ck" data-rc-sn-in hidden><span>기다린 첫날</span>'
            f'<input type="date" name="since" value="{since}" max="{today}"></label>'
            f'<p class="rsv-why">{WHY}</p>')
    warn = [LIVE_WARN] if live else []
    resv = reserve.of(conn, row, today)
    if resv is not None and not resv.past and resv.at:
        warn.append(f"{resv.at[5:]} 예약은 챙길 때까지 안 뜬다")
    body += "".join(next_view._warn_row(ui.esc(x)) for x in warn)
    at = cur if future else _add(today, 7)
    label, ok = go_label(on=on, cur=cur, at=at, note_moved=False)
    body += (f'<div class="rsv-foot"><button type="submit" class="btn sm" data-rc-go{"" if ok else " disabled"}>{ui.icon("flag")} '
             f'<span data-rc-lab>{ui.esc(label)}</span></button></div>')
    attrs = (f' data-today="{today}" data-min="{tomorrow}" data-busy="{ui.esc(json.dumps(busy))}"'
             f' data-was-at="{cur if keep else ""}" data-was-note="{ui.esc(note)}" data-was-since="{row.get("wait_since") or ""}"'
             + (' data-on="1"' if on else ""))
    return _form(iid, token, "set", recheckact.was_of(row), back, body, attrs)


def _clear_form(conn, row, *, token, back, now):
    note = recheckact.clear_note(conn, row, now)
    return _form(row["id"], token, "clear", recheckact.was_of(row), back,
                 f'<button type="submit" class="rsv-cx" data-rc-go>{ui.icon("event_busy")} '
                 f'<span>날짜 지우기<small>{ui.esc(note)}</small></span></button>')


def window(conn, row, *, token, back="", now, live=False):
    """창 하나의 HTML — 뿌리 `.rsv-in[data-rs=N]`. `back` 은 거른 화면 주소이고 비면 그 이슈로 돌아간다. `live` 는 일하는 세션이 있나."""
    iid, today = row["id"], now.strftime("%Y-%m-%d")
    ro = recheckact.read_only(conn, iid)
    if row["state"] == "done":
        body = f'<p class="rsv-no">{recheckact.CLOSED}</p>'
    elif ro:
        body = f'<p class="rsv-no">{ui.esc(ro)}</p>'
    else:
        body = _set_form(conn, row, token=token, back=back, today=today, live=live)
        if recheck.on(row):
            body += _clear_form(conn, row, token=token, back=back, now=now)
    return (f'<div class="rsv-in" data-rs="{iid}"><div class="rsv-h"><div><p class="rsv-k">{TITLE}</p>'
            f'<h2 id="rsv-t" tabindex="-1"><span class="num">#{iid}</span> {ui.esc(row["title"])}</h2></div>'
            f'<a class="rsv-x" data-rs-x href="{ui.esc(ui.addr(back or f"/issues/{iid}"))}">닫기</a></div>{body}</div>')


_ISSUE_BACK = re.compile(r"/issues/[0-9]{1,9}(/talk)?")


def _back(raw):
    """돌아갈 화면 — 목록 쪽은 `issues.safe_back`, 그 이슈의 정보 면과 대화 면(`/issues/N`·`/issues/N/talk`)은 그대로다."""
    if raw and _ISSUE_BACK.fullmatch(raw):
        return raw
    return issues.safe_back(raw) if raw else ""


def _live(conn, iid):
    rows, _err = issues._registry_once()
    return bool(rows) and any(x["busy"] for x in sessguard.live_bound(conn, iid, rows))


def render(token, iid, back, *, frag=False):
    """`GET /issues/<N>/recheck` — (코드, HTML). 없는 이슈는 404, 실패는 500 이고 조각이면 한 줄 글이다."""
    def out(code, html):
        if frag:
            return code, html
        return code, ui.page(TITLE, f'<div class="card rsv-pg">{html}</div><script>{ui.RESV_JS}</script><script>{ui.RECHECK_JS}</script>',
                             active="/issues")
    try:
        conn = tracker.connect()
        try:
            row = tracker.get(conn, iid)
            if row is None or row["kind"] in tracker.HIDDEN_KINDS:
                return out(404, '<p class="dgn-fail">없는 이슈다</p>')
            html = window(conn, row, token=token, back=_back(back), now=_dt.datetime.now(), live=_live(conn, iid))
        finally:
            conn.close()
    except Exception as e:                                  # noqa: BLE001
        print(f"[recheck_view] 다시 챙길 날 창 실패(#{iid}): {type(e).__name__}: {e}", file=sys.stderr, flush=True)
        return out(500, f'<p class="dgn-fail">{ui.esc(f"다시 챙길 날 창을 읽지 못했다 — {type(e).__name__}")}</p>')
    return out(200, html)


def handle_post(iid, form):
    """`POST /issues/<N>/recheck` — `act`(set·clear·undo). set 은 `at`(keep·날짜·pick)·`day`·`note`·`since`·`was`, clear 는 `was`, undo 는
    넣기·지우기 답의 `undo` 칸 그대로. `fmt=json` 이면 `{"ok", "said", "head", "undo"}`(거절은 `{"ok": false, "said"}`), 아니면 성공은
    돌아갈 화면으로 302 이고 거절은 까닭 화면이다."""
    def f(name):
        return (form.get(name) or [""])[0]
    as_json, act, now = f("fmt") == "json", f("act"), _dt.datetime.now()
    extra = {}
    try:
        conn = tracker.connect()
        try:
            if act == "set":
                code, said, extra = recheckact.put(conn, iid, at=f("at"), day=f("day"), note=f("note"), since=f("since"),
                                                   was=f("was"), now=now)
            elif act == "clear":
                code, said, extra = recheckact.clear(conn, iid, was=f("was"), now=now)
            elif act == "undo":
                code, said = recheckact.undo(conn, iid, form, now=now)
            else:
                code, said = 400, f"모르는 동작이다. {recheckact.SAME}"
        finally:
            conn.close()
    except sqlite3.Error as e:
        return issues._state_db_fail(e, as_json)
    if code == 200:
        sessionlist.drop_list_cache()
    if as_json:
        if code != 200:
            return issues._state_json(code, False, said)
        return issues._state_json(200, True, said, head=extra.get("head", ""), undo=extra.get("undo"))
    back = _back(f("back"))
    if code == 200:
        return 200, "", back or f"/issues/{int(iid)}"
    return code, ui.page(TITLE, ui.alert("다시 챙길 날을 바꾸지 않았다", said) + ("" if code == 404 else issues._back_card(iid)),
                         active="/issues"), ""


# ── 입구(작업 6) — 행 메뉴·판·시트·정보 면이 같은 창을 연다(판단 13·14) ────────────────────────────────────────────────

MENU_WHY = "그날 「내 차례」에 선다"
ARCHIVE_WHY = "그날 알림 없이 「대기」로"
DONE_LABEL, AGAIN_LABEL = "완료로", "날짜 다시 잡기"


def _today():
    return tracker.today_str()


def menu_items(r, *, back, cls="mi"):
    """`.` 행 메뉴와 폰 시트의 한 줄(보관 바로 위) — 날짜 없음 `다시 챙길 날`, 앞날 그냥 보관 `다시 챙길 날로 바꾸기`, 다시 챙길 날이
    걸림 `날짜 다시 잡기`(오른쪽 `12-16(수)`). 둘째 줄은 늘 `그날 「내 차례」에 선다`. 닫힌 이슈는 빈 글. `r` 은 이슈 행(dict)."""
    if r.get("state") == "done":
        return ""
    at, today = r.get("archived_until") or "", _today()
    if recheck.on(r):
        name, right = AGAIN_LABEL, f'<span class="rc-r">{ui.esc(recheck.day(at))}</span>' if at else ""
    else:
        name, right = ("다시 챙길 날로 바꾸기" if at and at > today else TITLE), ui.icon("chevron_right")
    return (f'<a class="{cls} rc-mi" data-resv href="{ui.esc(ui.addr(href(r["id"], back)))}">{ui.icon("flag")}'
            f'<span class="rc-g">{name}<small>{MENU_WHY}</small></span>{right}</a>')


def two_buttons(iid, state, *, token, back, cls, title=""):
    """「완료로」 폼과 「날짜 다시 잡기」 링크 — 무게가 같은 두 단추(판단 13). 완료는 지금 닫기 폼(`/state`, end=완료, 계획 1절 차)이라
    web/recheck.js 가 `fmt=json` 으로 보내고, 닫기 취소가 다시 챙길 날 세 칸을 되살린다. 닫힌 이슈는 빈 글."""
    if state == "done":
        return ""
    head = f"#{int(iid)} {title}" if title else f"#{int(iid)}"
    return (f'<form class="rc-done" action="{ui.addr(f"/issues/{int(iid)}/state")}" method="post" data-rc-do="done" data-rc-iid="{int(iid)}"'
            f' data-rc-head="{ui.esc(head)}">' + ui.hidden("token", token) + ui.hidden("state", "done") + ui.hidden("end", "완료")
            + ui.hidden("was", state) + ui.hidden("back", back)
            + f'<button type="submit" class="{cls}" data-rc-go>{ui.icon("check")} {DONE_LABEL}</button></form>'
            f'<a class="{cls}" data-resv href="{ui.esc(ui.addr(href(iid, back)))}">{ui.icon("flag")} {AGAIN_LABEL}</a>')


def facts_html(row, today):
    """판·시트의 사실 셋 — 틀 없는 `dl.rc-facts`. 다시 챙길 날이 안 걸렸으면 빈 글."""
    got = recheck.facts(row, today)
    if not got:
        return ""
    return '<dl class="rc-facts">' + "".join(f"<dt>{ui.esc(k)}</dt><dd>{ui.esc(v)}</dd>" for k, v in got) + "</dl>"


def head_line(row, *, token, today, back=""):
    """정보 면 머리 줄 바로 뒤 형제 줄(`div.rc-line`, 계획 1절 다) — 걸렸으면 줄 둘(첫 낱말은 돌아옴 `st-warn`, 미룸 `st-acc`)과 단추 둘.
    안 걸린 이슈는 빈 글이다 — 그 입구는 설정 칸 줄(`settings_row`, 이슈 #20485 5-2)이 맡는다. 닫힌 이슈도 빈 글."""
    if row.get("state") == "done":
        return ""
    iid = int(row["id"])
    back = back or f"/issues/{iid}"
    lines = recheck.face_lines(row, today)
    if lines is None:
        return ""
    word, _sep, note = lines[0].partition(" — ")
    tone = "st-warn" if recheck.due(row, today) else "st-acc"
    first = f'<span class="{tone}">{ui.esc(word)}</span>' + (f" — {ui.esc(note)}" if note else "")
    return (f'<div class="rc-line"><div class="rc-t"><p>{first}</p><p class="rc-s">{ui.esc(lines[1])}</p></div>'
            f'<div class="rc-bs">{two_buttons(iid, row["state"], token=token, back=back, cls="btn sm ghost", title=row["title"])}</div></div>')


def settings_row(row, *, today, back=""):
    """설정 칸의 「마감·약속일」 줄 바로 뒤 입구 줄(이슈 #20485 5-2) — 다시 챙길 날이 안 걸린 안 끝난 이슈만. 머리 카드에 단추가 홀로 서면
    머리 줄 밑에서 엉뚱한 자리라(마크 #20294) 날짜를 다루는 설정 칸으로 옮겼다. 걸린 이슈는 머리 카드(`head_line`)가 그대로 맡는다."""
    if row.get("state") == "done" or recheck.face_lines(row, today) is not None:
        return ""
    iid = int(row["id"])
    return (f'<div class="kvr rc-krow"><span class="k">{TITLE}</span><span class="v"><span class="none">없음</span></span>'
            f'<a class="btn sm ghost" data-resv href="{ui.esc(ui.addr(href(iid, back or f"/issues/{iid}")))}">'
            f'{ui.icon("flag")} 날짜 잡기</a></div>')


def status_pill(r, today):
    """상태별 보기의 보관 알약 자리 — 돌아온 다시 챙길 날 호박 `챙길 차례 8일 지남`, 앞날 다시 챙길 날 강조 `12-14(월) 내 차례로` 뒤에
    ` · 글 · 14일째`, 앞날 그냥 보관 `12-15(화) 대기로` 뒤에 ` · 보관`. 돌아온 그냥 보관과 날짜 없음은 None(부르는 쪽 그대로)."""
    at = r.get("archived_until") or ""
    if not at:
        return None
    rc = recheck.due(r, today)
    if rc:
        return ui.pill("warn", f"챙길 차례 {recheck.late_word(rc)}", ic="flag")
    if at <= today:
        return None
    tail = recheck.park_text(r, today)
    lead, _sep, rest = tail.partition(" · ")
    pill = ui.pill("acc", lead, ic="flag") if recheck.on(r) else ui.pill("idle", lead, ic="inventory_2")
    return pill + (f" · {ui.esc(rest)}" if rest else "")
