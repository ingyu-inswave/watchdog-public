"""chatsched_view — 보내기 전 글(예약 발송·임시저장, 이슈 #20289 판 2)의 화면 조각. 서버 몫은 `chatsched`(판 1)이고 여기는
그리기만 한다 — **아무것도 쓰지 않는다**.

세 자리가 같은 조각을 쓴다(정본: `specs/2026-12-11-20253-pan2-mockups/decisions.md` 판단 1~20·35~41, 빈칸 8·10·14·15·16·19).

- 「보내는 때」 메뉴(`menu_html`) — 대화 작성 줄(`kind="compose"`, 쉬는 세션·일하는 중 줄을 함께 그리고 JS 가 `data-in` 으로 가른다)과
  보내기 전 말풍선·이슈 목록 묶음에서 여는 메뉴(`kind="pre"`, 끝에 빨간 「지우기」). 예약 프리셋 시각은 그릴 때 한 번 재고(`presets`)
  메뉴를 열 때 JS(`web/talksched.js` 의 같은 이름 함수)가 다시 잰다(시안 7절 「고른 때 다시 잰다」).
- 흐름 끝 보내기 전 말풍선(`pre_lines`) — `talkflow.build()["pre"]` 를 지금 줄 바로 위에. 셋 이상이면 한 줄로 접힌다.
- 보낸 뒤 표지(`via_html`) — 예약대로 관제소가 보낸 글(`via == "sched"`)의 「09:00 예약 발송」.

이름과 글은 decisions 판단 2(「예약 발송」·「임시저장」·「보내기 전」, 메뉴 이름 「보내는 때」)를 따른다."""
import datetime

import chatsched
import chatstt_view
import sessionchat
import ui

HEAD = "보내는 때"
TIP = "보내는 때 — Ctrl+Shift+Enter"
EMPTY = "보낼 글을 먼저 쓴다"                    # 빈 글 칸에서 펼침 칸·Ctrl+Shift+Enter(판단 41)
G_STOP, G_BUSY, G_SCHED = "세션을 세우고", "세션이 일하는 중", "예약 발송"
NOW = "지금 보내기"
STOP, STOP_NOTE = "멈추고 보내기", "지금 도구가 끝나면 세우고 넘긴다"
INSERT, INSERT_NOTE = "지금 끼워 넣기", "도구 뒤에 읽힌다"
AFTER, AFTER_NOTE = "끝난 뒤 보내기", "이 턴이 끝나면 넘긴다"
PICK, PICK_NOTE = "시각 고르기", "5분 뒤 ~ 7일 안"
PICK_GO, PICK_LABEL = "이 시각에 보내기", "보낼 시각"
ROOM, ROOM_NOTE = "계정 여유가 생기면", "10분마다 다시 본다"
KEEP, KEEP_NOTE = "임시저장", "보낼 때는 나중에 — 폰·데스크톱 어디서나 이어서"
DELETE = "지우기"
CLOSE = "닫기"
LIMIT_BAND = "지금 계정 한도 — 고른 시각에 계정 여유가 없으면 여유가 생길 때 보낸다"     # 판단 37
PRESET_NAMES = (("tom9", "내일 09:00"), ("today18", "오늘 18:00"), ("hour", "1시간 뒤"))
TODAY18_BEFORE = 17                              # 「오늘 18:00」은 17시 전에만(판단 7)
PH_HOLD = "보내기 길게 눌러 예약"               # 폰 빈 글 칸 안내(판단 5)
PH_LIMIT = "계정 여유가 생기면 보낸다"              # 받는 세션이 계정 한도일 때 글 칸 안내(판단 27)
DRAWER = "보내는 때"                              # ＋ 서랍 끝 칸(판단 20)
# 새 세션으로 넘어가기(이슈 #20300 판단 2) — 묶음 머리(아래 「다른 대화로 보내기」와 함께 쓴다)·줄 이름·덧글. 덧글의 회차 번호는 메뉴를 열 때 JS 가 쓴다(`WDTalkRelay.sendDim`)
G_RELAY, RELAY, RELAY_NOTE = "다른 곳으로", "새 세션으로 넘어가기", "쓴 글은 {n}회차 첫 글로"
TO = "다른 대화로 보내기"     # 넘어가기 줄 아래(이슈 #20705)

# 보내기 전 말풍선(판단 9~13)
AT = "{md} 에 보낸다"
AT_LIM = " · 그때 계정 여유가 없으면 미룬다"
KEPT = "임시저장 · {at} 씀"
KEPT_VOICE = "임시저장 · 받아쓴 글 · {at}"
FAILED = "{at} 에 못 보냈다 — {why}"
RESEND, EDIT = "다시 보내기", "고치기"
FOLD = "보내기 전 {n}"
FOLD_SUB = "예약 {a} · 임시저장 {b}"
FOLD_FIRST = " — 가장 이른 것 {at}"
FOLD_MIN = 3                                     # 셋 이상이면 한 줄로 접는다(판단 10, 손맛 값 「보내기 전 접힘 문턱」)
VIA = "{at} 예약 발송"                            # 보낸 뒤 흐름 표지(판 1 갈림길 9)
VIA_TIP = "실제로 보낸 때 {at}"
ERR_GENERIC = "예약을 걸지 못했다"                 # 메뉴에서 건 것이 서버에 닿지 않았다(점검표 12) — 뒤에 까닭, [다시 걸기]
RETRY = "다시 걸기"
RECV_LINE = "그때 이슈의 산 세션, 없으면 마지막 회차를 이어 띄운다"    # 이슈 목록 묶음의 펴진 줄(빈칸 15, C3)


def _dt(iso):
    try:
        return datetime.datetime.strptime(str(iso)[:16], "%Y-%m-%dT%H:%M")
    except (TypeError, ValueError):
        return None


def presets(now):
    """예약 프리셋(판단 7) → `[(열쇠, 이름, 보낼 시각 "YYYY-MM-DDTHH:MM", 오른쪽 칸 "MM-DD HH:MM", 서나)]`. 「오늘 18:00」은 17시
    전에만 선다(줄은 늘 있고 숨는다 — 열 때 JS 가 다시 잰다). 「1시간 뒤」는 분까지 자른다. `now` 는 `datetime`."""
    now = now.replace(second=0, microsecond=0)
    at = {"tom9": (now + datetime.timedelta(days=1)).replace(hour=9, minute=0),
          "today18": now.replace(hour=18, minute=0),
          "hour": now + datetime.timedelta(hours=1)}
    return [(k, name, at[k].strftime("%Y-%m-%dT%H:%M"), at[k].strftime("%m-%d %H:%M"),
             k != "today18" or now.hour < TODAY18_BEFORE) for k, name in PRESET_NAMES]


def _hidden(inn, mode, lim):
    """`data-in` 낱말로 이 줄이 숨나 — `busy` 는 일하는 중만, `idle` 은 쉬는 중만, `lim` 은 받는 세션이 계정 한도일 때만."""
    toks = inn.split()
    if not toks:
        return False
    if "lim" in toks:
        return not lim
    return mode not in toks


def _row(when, ic, label, note="", right="", *, cls="", attrs="", inn="", mode="idle", lim=False, hide=False):
    hid = hide or _hidden(inn, mode, lim)
    return (f'<button type="button" class="tk-lpi tk-lpr{cls}" role="menuitem" data-when="{when}"{attrs}'
            + (f' data-in="{inn}"' if inn else "") + (" hidden" if hid else "") + ">"
            + ic + f'<span class="l"><b>{label}</b>' + (f"<span>{note}</span>" if note else "") + "</span>"
            + (f'<span class="r">{right}</span>' if right else "") + "</button>")


def _hr(inn="", mode="idle", lim=False):
    return "<hr" + (f' data-in="{inn}"' if inn else "") + (" hidden" if _hidden(inn, mode, lim) else "") + ">"


def _g(text, inn="", mode="idle", lim=False):
    return (f'<div class="tk-lpg" role="presentation"' + (f' data-in="{inn}"' if inn else "")
            + (" hidden" if _hidden(inn, mode, lim) else "") + f">{text}</div>")


def sched_rows(now, *, mode="idle", lim=False):
    """예약 발송 묶음(머리 · 시각 고르기와 날짜 칸 · 프리셋 셋 · 한도일 때 「계정 여유가 생기면」) — 대화·조수·말풍선 메뉴가 함께 쓴다."""
    out = _g(G_SCHED)
    out += _row("pick", ui.icon("calendar_month"), PICK, PICK_NOTE, attrs=' aria-expanded="false"')
    out += ('<div class="tk-lpdt" hidden><input type="datetime-local" step="60" '
            f'aria-label="{PICK_LABEL}" data-min="{chatsched.DUE_MIN_SEC}" data-max="{chatsched.DUE_MAX_SEC}">'
            f'<button type="button" class="btn sm pri" data-when="at">{ui.icon("schedule_send")}{PICK_GO}</button></div>')
    for k, name, due, right, on in presets(now):
        out += _row("sched", ui.icon("schedule_send"), name, right=right, attrs=f' data-due="{due}" data-pk="{k}"',
                    hide=not on)
    out += _row("sched", ui.icon("token"), ROOM, ROOM_NOTE, attrs=f' data-due="{chatsched.ROOM}"', inn="lim", mode=mode,
                lim=lim)
    return out


def keep_row(kbd=True):
    """임시저장 줄 — 작성 줄 메뉴는 오른쪽 칸에 Ctrl S(폰은 CSS 가 숨긴다), 말풍선 메뉴는 키가 없다."""
    return _row("kept", ui.icon("draft"), KEEP, KEEP_NOTE, right='<kbd>Ctrl</kbd> <kbd>S</kbd>' if kbd else "")


def relay_row(icon=True, n=None):
    """「새 세션으로 넘어가기」 줄(이슈 #20300) — 보내는 때가 아니라 길이라 `data-when` 이 아니라 `data-lp="relay"` 다(보내기 길이 이
    줄을 「보내는 때」로 읽지 않게). 덧글 `.tk-lprn` 은 받는 세션 회차 `n` 으로 처음 값을 그리고(모르면 빈 칸) 열 때 JS 가 지금 회차로
    고쳐 쓴다. `icon` 이 거짓이면 조수 메뉴 꼴(아이콘 없는 줄)."""
    note = RELAY_NOTE.format(n=int(n) + 1) if isinstance(n, int) and not isinstance(n, bool) else ""
    if not icon:
        return (f'<button type="button" class="tk-lpi" role="menuitem" data-lp="relay"><b>{RELAY}</b>'
                f'<span class="tk-lprn">{note}</span></button>')
    return (f'<button type="button" class="tk-lpi tk-lpr" role="menuitem" data-lp="relay">{ui.icon("forward")}'
            f'<span class="l"><b>{RELAY}</b><span class="tk-lprn">{note}</span></span></button>')


def to_row(icon=True):
    """「다른 대화로 보내기」 줄(이슈 #20705) — 넘어가기처럼 길이라 `data-lp="to"` 다. 누르면 옮길 대화를 고르는 창(`web/sentact.js`)이 선다."""
    if not icon:
        return f'<button type="button" class="tk-lpi" role="menuitem" data-lp="to"><b>{TO}</b></button>'
    return (f'<button type="button" class="tk-lpi tk-lpr" role="menuitem" data-lp="to">{ui.icon("move_item")}'
            f'<span class="l"><b>{TO}</b></span></button>')


def menu_html(kind="compose", *, now, mode="idle", lim=False, cls="", relay=False, relay_n=None):
    """「보내는 때」 메뉴(판단 3~7·18·35·37·41). `kind`:

    - `compose`(대화 작성 줄) — 위에서 아래로, 쉬는 세션: 지금 보내기 / 예약 발송 묶음 / 임시저장. 일하는 중: 「세션을 세우고」 멈추고
      보내기(빨강) / 「세션이 일하는 중」 지금 끼워 넣기·끝난 뒤 보내기 / 예약 발송 / 임시저장. 두 꼴의 줄을 함께 그리고 `mode`
      (`idle`·`busy`)로 처음 숨김만 정한다 — 열 때마다 JS 가 지금 상태로 다시 가른다.
    - `pre`(보내기 전 말풍선·이슈 목록 묶음) — 지금 보내기 / 예약 발송 / 임시저장 / 빨간 지우기.

    `relay`(대화 작성 줄, 조정 이슈 아님 — 이슈 #20300 판단 2)면 맨 위에 묶음 「다른 곳으로」와 「새 세션으로 넘어가기」 줄이 선다 — 산
    세션이 있을 때만 보이는 것은 열 때 JS 가 가른다. `pre` 에는 없다. `relay_n` 은 받는 세션 회차(덧글 처음 값, `relay_row`).

    `lim`(받는 세션이 계정 한도, `chatsched.limit_held`)이면 머리 아래 노랑 띠와 「계정 여유가 생기면」이 선다. 아이콘은 모두
    `aria-hidden`(판단 40). 뿌리 `data-kind` 가 JS 의 갈래다."""
    pre = kind == "pre"
    head = (f'<div class="tk-lph"><span>{HEAD}</span><button type="button" class="tk-lpx0" data-lp="close" '
            f'aria-label="{CLOSE}" title="{CLOSE}">{ui.icon("close")}</button></div>'
            f'<p class="tk-lpband" data-in="lim"{"" if lim else " hidden"}>{LIMIT_BAND}</p>')
    if pre:
        body = (_row("now", ui.icon("send"), NOW) + _hr() + sched_rows(now, mode="idle", lim=lim) + _hr() + keep_row(kbd=False)
                + _hr() + _row("delete", ui.icon("delete"), DELETE, cls=" risk"))
    else:
        kw = {"mode": mode, "lim": lim}
        body = (_g(G_RELAY) + relay_row(n=relay_n) if relay else "") + to_row() + _hr() + (_g(G_STOP, "busy", **kw)
                + _row("stop", ui.icon("stop"), STOP, STOP_NOTE, cls=" risk", inn="busy", **kw) + _hr("busy", **kw)
                + _g(G_BUSY, "busy", **kw)
                + _row("now", ui.icon("send"), INSERT, INSERT_NOTE, inn="busy", **kw)
                + _row("after", ui.icon("schedule"), AFTER, AFTER_NOTE, inn="busy", **kw)
                + _row("now", ui.icon("send"), NOW, inn="idle", **kw)
                + _hr() + sched_rows(now, **kw) + _hr() + keep_row())
    return (f'<div class="tk-lp tk-lpw{cls}" role="menu" aria-label="{HEAD}" data-kind="{kind}" data-mode="{mode}" hidden>'
            + head + body + "</div>")


def chevron_html():
    """데스크톱 보내기 옆 펼침 칸(판단 5·34·41) — 아이콘만(툴팁·`aria-label`). 빈 글 칸이면 JS 가 `aria-disabled` 를 단다(처음은 빈 칸)."""
    return (f'<button type="button" class="btn icon tk-lpchev" aria-label="{HEAD}" data-empty="{EMPTY}" aria-haspopup="menu" aria-expanded="false" '
            f'aria-disabled="true"{ui.tip(TIP)}>{ui.icon("expand_less")}</button>')


# ── 보내기 전 말풍선 ──────────────────────────────────────────────────────────────────────────────────

def _at(iso, now):
    """오늘이면 `HH:MM`, 아니면 `MM-DD HH:MM`."""
    d = _dt(iso)
    if d is None:
        return ""
    return d.strftime("%H:%M") if d.date() == now.date() else d.strftime("%m-%d %H:%M")


def _md(iso):
    d = _dt(iso)
    return d.strftime("%m-%d %H:%M") if d else ""


def meta(r, now, lim=False):
    """말풍선 뜻 줄 → (아이콘 HTML, 글, 실패인가). 예약 「12-12 09:00 에 보낸다」(한도 중이면 「· 그때 계정 여유가 없으면 미룬다」),
    한도로 미룸 `chatsched.LIMIT_HELD`, 임시저장 「임시저장 · 08:18 씀」(음성이면 「임시저장 · 받아쓴 글 · 08:18」), 실패
    「18:00 에 못 보냈다 — <까닭>」."""
    st = r.get("state")
    if st == "failed":
        why = r.get("reason") or ""
        at = _at(r.get("due") or r.get("updated"), now)
        return ui.icon("warning"), (FAILED.format(at=at, why=why) if at else why), True
    if st == "sched" and r.get("reason") == chatsched.LIMIT:
        return ui.icon("token"), chatsched.LIMIT_HELD, False
    if st == "sched":
        return ui.icon("schedule_send"), AT.format(md=_md(r.get("due"))) + (AT_LIM if lim else ""), False
    said = KEPT_VOICE if r.get("voice_dur") else KEPT
    return ui.icon("draft"), said.format(at=_at(r.get("created"), now)), False


def _mid(r):
    return str(r.get("mid") or f"c{int(r['id'])}")


def thumbs_html(iid, r, files):
    """말풍선 첨부 칸 속 HTML — 그림은 말풍선 폭 그림 칸 하나(`shots_html`), 그 밖은 파일 칩. 보내기 전 말풍선과 받아 둔 글 말풍선
    (`talkview.parked_lines`, 이슈 #20300)이 같이 쓴다. `files` 는 `sessionchat.chat_files` 꼴, 첨부가 없으면 빈 글."""
    fids = sessionchat._fid_list(r.get("fids") or "")
    got = {f: (files or {}).get(f) for f in fids}
    pics = [(f"/issues/{int(iid)}/file/{f}/img", got[f][0]) for f in fids if got[f] and got[f][1]]
    return sessionchat.shots_html(pics) + "".join(
        sessionchat._attach_html(int(iid), f, got[f], card=True) for f in fids if not (got[f] and got[f][1]))


def _bubble(iid, r, *, keys, now, lim, files, fold):
    mid = _mid(r)
    k = keys("m:" + mid)
    ic, text, bad = meta(r, now, lim)
    thumbs = thumbs_html(iid, r, files)
    if bad:
        acts = (f'<button type="button" class="btn ghost" data-pact="resend" data-sid="{ui.esc(r.get("sid") or "")}" '
                f'data-mid="{ui.esc(mid)}">{ui.icon("send")}{RESEND}</button>' if r.get("sid") else "")
    else:
        acts = (f'<button type="button" class="btn ghost" data-pact="when" aria-haspopup="menu" aria-expanded="false">{HEAD}'
                f'{ui.icon("expand_less")}</button>')
    acts += f'<button type="button" class="btn ghost" data-pact="edit">{ui.icon("edit")}{EDIT}</button>'
    voice = bool(r.get("voice_dur")) and r.get("state") == "kept"     # 음성 임시저장 — 보내기 전에 내 말을 다시 듣는다(#20347)
    inner = ("<div>" + (f'<div class="txt">{ui.esc(r.get("text") or "")}</div>' if r.get("text") else "")
             + (chatstt_view.play_html(iid, r) if voice else "")
             + (f'<div class="files">{thumbs}</div>' if thumbs else "")
             + f'<div class="tk-prem"><span class="st">{ic}<span>{ui.esc(text)}</span></span>'
             + f'<span class="acts">{acts}</span></div></div>')
    cls = "ln mine pre" + (" bad" if bad else "") + (" tk-pf" if fold else "")
    attrs = (f' id="m-{ui.esc(mid)}" data-pre="{int(r["id"])}" data-st="{ui.esc(r.get("state") or "")}"'
             f' data-due="{ui.esc(r.get("due") or "")}"')
    if voice:
        attrs += f' data-voice="{int(r["voice_dur"])}"{chatstt_view.once_attr(r)}'
    return sessionchat._keyed(k, "div", cls, inner, attrs)


def fold_text(rows, now):
    """접힌 한 줄의 (머리, 덧말) — 「보내기 전 n」, 「예약 a · 임시저장 b — 가장 이른 것 12-12 09:00」(실패 행은 수에만 든다).
    가장 이른 것은 보낼 시각이 있는 예약 가운데 이르고, 한도로 미룬 것뿐이면 「계정 여유가 생기면」."""
    a = sum(1 for r in rows if r.get("state") == "sched")
    b = sum(1 for r in rows if r.get("state") == "kept")
    timed = sorted(r.get("due") or "" for r in rows if r.get("state") == "sched" and r.get("reason") != chatsched.LIMIT)
    first = _md(timed[0]) if timed else (ROOM if a else "")
    return FOLD.format(n=len(rows)), FOLD_SUB.format(a=a, b=b) + (FOLD_FIRST.format(at=first) if first else "")


def pre_lines(iid, rows, *, keys, now, lim=False, files=None):
    """흐름 끝 보내기 전 말풍선 줄 HTML 목록(판단 9~13) — 0건이면 빈 목록(안 그린다). 셋 이상이면(`FOLD_MIN`) 맨 앞에 접힌 한 줄
    (`button.tk-prefold`, 열쇠 `pre:fold`)이 서고 말풍선은 `tk-pf` 라 CSS 가 숨긴다(펴기는 뿌리 `tk-preopen`, JS). 말풍선마다
    `id="m-<mid>"`(실패 알림 주소 `#m-<mid>`), 열쇠는 보낸 뒤 서는 내 글 줄과 같은 `m:<mid>` 다(올리는 중 말풍선이 그것을 보고 걷힌다).
    `now` 는 `datetime`, `files` 는 `sessionchat.chat_files` 꼴."""
    rows = list(rows or [])
    if not rows:
        return []
    fold = len(rows) >= FOLD_MIN
    out = []
    if fold:
        head, sub = fold_text(rows, now)
        k = keys("pre:fold")
        out.append(sessionchat._keyed(k, "button", "ln tk-prefold",
                                      f'{ui.icon("expand_more")}<b>{ui.esc(head)}</b><span>{ui.esc(sub)}</span>',
                                      ' type="button" aria-expanded="false"'))
    out.extend(_bubble(iid, r, keys=keys, now=now, lim=lim, files=files, fold=fold) for r in rows)
    return out


def via_html(c):
    """예약대로 관제소가 보낸 글의 표지(판 1 갈림길 9) — `via == "sched"` 일 때만 「09:00 예약 발송」(시각은 `due`, 다른 날이면
    「12-12 09:00」), 툴팁은 실제로 보낸 초(`created`). 그 밖은 빈 글."""
    if c.get("via") == "call":              # 통화에서 말로 맡긴 글(이슈 #20871)
        return f'<span class="tk-via">{ui.icon("outbox")}통화에서 맡김</span>'
    if (c.get("via") or "") != chatsched.VIA:
        return ""
    due, sent = _dt(c.get("due")), _dt(c.get("created"))
    if due is None:
        return ""
    at = due.strftime("%H:%M") if sent is None or due.date() == sent.date() else due.strftime("%m-%d %H:%M")
    real = str(c.get("created") or "").replace("T", " ")[:19]
    return (f'<span class="tk-via"{ui.tip(VIA_TIP.format(at=real))}>{ui.icon("schedule_send")}'
            f'{ui.esc(VIA.format(at=at))}</span>')


# ── 「내 요청」 칩을 켠 이슈 목록 맨 위 「보내기 전」 묶음(판단 16, #20525 판 2) ─────────────────────────────────────────────

GROUP = "보내기 전"
TO_ISSUE = "#{n} 에 보낼 글"
EDIT_IN_TALK = "대화에서 고치기"


def when_text(r):
    """묶음 줄의 보낼 때 — 「12-12 09:00 예약 발송」 / 「임시저장 · 08:18 씀」 / 「계정 여유가 생기면」."""
    if r.get("state") == "sched" and r.get("reason") == chatsched.LIMIT:
        return ROOM
    if r.get("state") == "sched":
        return f"{_md(r.get('due'))} {G_SCHED}"
    return KEPT.format(at=_md(r.get("created")))


def unsent_html(rows, now):
    """「보내기 전 n」 묶음 — 0건이면 빈 글(안 그린다). 줄은 `button.rq-pre`(#N 제목 · 글 첫 줄 · 보낼 때)이고 펴서 볼 내용(`.rq-predet`,
    숨음)을 줄 바로 뒤에 둔다 — 폰도 데스크톱도 줄을 누르면 그 자리에서 펴진다(`web/talksched.js`).
    펴진 줄의 손잡이: [보내는 때 ^](같은 메뉴, 지우기 포함) [대화에서 고치기](그 이슈 대화 `?edit=<id>` — 그 말풍선의 「고치기」와 같다)."""
    rows = list(rows or [])
    if not rows:
        return ""
    out = ""
    for r in rows:
        iid, cid = int(r["issue_id"]), int(r["id"])
        first = (str(r.get("text") or "").strip().splitlines() or [""])[0]
        when = when_text(r)
        ic = ui.icon("draft") if r.get("state") == "kept" else ui.icon("token") if r.get("reason") == chatsched.LIMIT \
            else ui.icon("schedule_send")
        attrs = f'data-iid="{iid}" data-pre="{cid}" data-st="{ui.esc(r.get("state") or "")}" data-due="{ui.esc(r.get("due") or "")}"'
        out += (f'<button type="button" class="rq-pre" {attrs}>'
                f'<span class="rq-ic s">{ic}</span>'
                f'<span class="rq-pt"><span class="rq-no">#{iid}</span> {ui.esc(r.get("title") or "")}</span>'
                f'<span class="rq-pl">{ui.esc(first)}</span><span class="rq-pw">{ui.esc(when)}</span></button>'
                f'<div class="rq-predet" hidden {attrs}>'
                f'<h3>{ui.esc(TO_ISSUE.format(n=iid))}</h3>'
                f'<div class="rq-ptext">{ui.esc(r.get("text") or "")}</div>'
                f'<p class="rq-pmeta">{ic}<span>{ui.esc(when)}</span></p>'
                f'<p class="rq-pmeta">{ui.icon("person")}<span>{RECV_LINE}</span></p>'
                f'<div class="rq-pacts"><button type="button" class="rq-btn" data-pact="when" aria-haspopup="menu" '
                f'aria-expanded="false">{HEAD}{ui.icon("expand_less")}</button>'
                f'<a class="rq-btn" href="{ui.base()}/issues/{iid}/talk?edit={cid}">{ui.icon("edit")}{EDIT_IN_TALK}</a></div></div>')
    return (f'<section class="rq-pres" aria-label="{GROUP}"><div class="rq-dh">{GROUP} {len(rows)}</div>{out}'
            + menu_html("pre", now=now, cls=" tk-lpb") + "</section>")
