"""chatstt_view — 음성 메시지(이슈 #20347)의 화면 조각. 서버 몫은 `chatstt`(#20346)이고 여기는 그리기만 한다 — **아무것도 쓰지 않고
파일도 안 본다**. 소리가 있는지는 `talkflow.build` 가 행의 `sound` 에 적어 준다.

- 재생 줄(`play_html`) — 받아쓰는 말풍선, 보낸 내 글(`sessionchat._mine_html`), 음성 임시저장(`chatsched_view`)이 함께 쓴다. 누르면
  트는 것은 `web/talkmedia.js`(`.tm-audio`)다.
- 흐름 끝 받아쓰는 말풍선(`lines`) — `talkflow.build()["stt"]` 의 받아쓰는 행, 못 받아쓴 행, 못 보낸 행. 누름과 늦어짐 글은
  `web/talkrec.js` 가 `data-*` 를 읽어 한다.

이름과 글의 정본은 `specs/2026-12-11-20253-pan5-mockups/decisions.md` 판단 9·10·13·22·44 다."""
import math

import chatsched
import chatstt
import sessionchat
import tracker
import ui

PLAY, GONE = "재생", "소리는 지웠다"
TAIL = "음성 · 받아쓴 글"
LISTENING = "받아쓰는 중 · 예상 {eta}"
THEN_SEND, THEN_EDIT = "앱을 닫아도 보낸다", "다 되면 글 칸에 넣는다"
WAITING = "받아썼다 · 보낼 차례를 기다린다"
SILENT = "들린 말이 없다 · 보내지 않았다"
FAILED = "받아쓰지 못했다 — {why} · 보내지 않았다"
UNSENT = "보내지 못했다 — {why}"
EDIT, DELETE, AGAIN, RESEND = "고치기", "지우기", "다시 받아쓰기", "다시 보내기"


def clock(sec):
    """녹음 길이 「0:37」."""
    m, s = divmod(max(0, int(sec or 0)), 60)
    return f"{m}:{s:02d}"


def eta_text(sec):
    """예상 시간 글(판단 10) — 1분 미만은 10초 단위로 올려 「40초쯤」, 그 위는 분으로 올려 「2분쯤」."""
    up = max(10, math.ceil(sec / 10) * 10)
    return f"{up}초쯤" if up < 60 else f"{math.ceil(sec / 60)}분쯤"


def play_html(iid, r):
    """재생 줄 — 소리가 있으면 `.tm-audio`(눌러야 받는다), 없으면 「소리는 지웠다」. 소리 주소는 행이 사는 번호(`issue_id`)의 것이다."""
    if not r.get("sound"):
        return f'<div class="tk-vgone">{GONE}</div>'
    dur = int(r.get("voice_dur") or 0)
    src = f'{ui.base()}/issues/{int(r.get("issue_id") or iid)}/sessionchat/voice/{int(r["id"])}'
    return (f'<div class="tm-audio tk-vplay" data-len="{dur}"><audio preload="none" src="{src}"></audio>'
            f'<button type="button" class="tm-play" aria-label="{PLAY}">{ui.icon("play_arrow")}</button>'
            f'<progress class="tm-prog" max="1" value="0"></progress><span class="sub">{clock(dur)}</span></div>')


def tail_html(r):
    """보낸 글 꼬리 「음성 · 받아쓴 글」(판단 22) — 고치지 않고 보낸 음성 행에만 선다(부르는 쪽이 가른다)."""
    return f'<div class="tk-vtail">{ui.icon("mic")}{TAIL}</div>'


def once_attr(r):
    """` data-once="…"` — 소리나 글이 관제소에 있을 때만. 기기는 이것을 보고 제 녹음을 지운다. 행만 서고 소리를 못 쓴 채 콘솔이
    내려간 행은 기기가 다시 올려야 산다."""
    once = r.get("once") or ""
    return f' data-once="{ui.esc(once)}"' if once and (r.get("sound") or r.get("text")) else ""


def _btn(act, ic_html, name, attrs=""):
    return f'<button type="button" class="btn ghost" data-vact="{act}"{attrs}>{ic_html}{name}</button>'


def _meta(r, etas):
    """말풍선 뜻 줄 → (아이콘 HTML, 글, 단추 HTML, 실패인가)."""
    text, why = r.get("text") or "", r.get("reason") or ""
    drop = _btn("delete", ui.icon("delete"), DELETE)
    if r.get("state") == "stt":
        acts = (_btn("edit", ui.icon("edit"), EDIT) if r.get("stt_then") == "send" else "") + drop
        if text:
            return ui.icon("progress_activity"), WAITING, acts, False
        then = THEN_EDIT if r.get("stt_then") == "edit" else THEN_SEND
        return (ui.icon("progress_activity"),
                f'{LISTENING.format(eta=eta_text(etas.get(r["id"], 0)))} · {then}', acts, False)
    if not text:
        said = SILENT if why == chatstt.SILENT else FAILED.format(why=why.removeprefix(f"{chatstt.STT_FAIL} — "))
        again = _btn("again", ui.icon("replay"), AGAIN) if r.get("sound") else ""
        return ui.icon("warning"), said, again + drop, True
    if tracker.stt_unsent(r):
        acts = _btn("again", ui.icon("send"), RESEND) + drop
    else:       # 세션을 고른 뒤의 실패는 기록을 보고 가르는 보통 「다시 보내기」가 맡는다
        acts = (_btn("resend", ui.icon("send"), RESEND,
                     f' data-sid="{ui.esc(r["sid"])}" data-mid="{ui.esc(r.get("mid") or "")}"') if r.get("sid") else "")
    return ui.icon("warning"), UNSENT.format(why=why), acts, True


def lines(iid, rows, *, keys, now, etas):
    """받아쓰는 말풍선 줄 HTML 목록(판단 9) — 지움 대기 행은 그리지 않는다. 열쇠와 `id` 는 보낸 뒤 서는 내 글 줄과 같은 `m:<mid>` 다.
    `etas` 는 `{행 id: 예상 초}`(글이 아직 없는 `stt` 행), `now` 는 epoch 초 — 도장을 못 읽은 행의 시작 때로만 쓴다."""
    out = []
    for r in rows or ():
        if r.get("reason") == tracker.STT_DROP and r.get("state") == "stt":
            continue
        mid = str(r.get("mid") or f'c{int(r["id"])}')
        ic, text, acts, bad = _meta(r, etas)
        inner = ("<div>" + (f'<div class="txt">{ui.esc(r["text"])}</div>' if r.get("text") else "") + play_html(iid, r)
                 + f'<div class="tk-prem"><span class="st">{ic}<span class="vt">{ui.esc(text)}</span></span>'
                 + f'<span class="acts">{acts}</span></div></div>')
        eta = (f' data-eta="{int(etas.get(r["id"], 0))}"' if r.get("state") == "stt" and not r.get("text") else "")
        attrs = (f' id="m-{ui.esc(mid)}" data-vm="{int(r["id"])}" data-st="{ui.esc(r.get("state") or "")}"'
                 f' data-then="{ui.esc(r.get("stt_then") or "")}"{once_attr(r)}'
                 f' data-at="{int((chatsched._epoch(r.get("updated")) or now) * 1000)}"{eta}')
        out.append(sessionchat._keyed(keys("m:" + mid), "div", "ln mine vm" + (" bad" if bad else ""), inner, attrs))
    return out
