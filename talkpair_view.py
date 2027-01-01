"""talkpair_view — 흐름 끝에 세우는 마지막 내 글과 그 답(이슈 #20883, `specs/2027-01-01-answer-pair-20883-plan.md` 2절).

`box` 가 `talkpair.last` 의 값을 그릇 하나(`.tk-pairx`)로 그린다. 접힌 꼴과 편 꼴을 한 벌에 함께 싣고 `data-open` 이 가른다(`web/talk.css` 의 `.ap*`).
서버는 이미 본 짝도 그리고 그릇을 `hidden` 으로 낸다 — 세울지, 언제 걷을지는 화면(`web/talkpair.js`)이 정한다.

누르는 것은 모두 단추이고 `data-ap` 가 할 일이다: `toggle` 폈다 접기 · `open` 펴기 · `fold` 접기 · `place` 대화 속 자리로 · `close` 걷기 · `again` 다시 묻기
(글 칸에 담을 글은 `data-fill`) · `list` 내 글 목록. 흐름 줄의 `ask`·`ans` 는 `sessionchat` 이 그린다. 열린 결정 줄은 결정 띠와 같은 `a[data-dec]` 라
`web/deccard.js` 가 받는다.

**시계가 드는 글은 싣지 않는다** — 기다린 시간은 빈 칸(`.ap-ago`)이고 화면이 `data-asked` 에서 센다. 숫자를 실으면 지문과 창 모드 도장이 분마다 갈린다."""
import time

import sentact
import sessionchat
import ui

# 상태 → (아이콘, 색 클래스, 낱말)
WORDS = {"wait": ("hourglass_top", "", "답 기다리는 중"), "hold": ("hourglass_top", "", "일을 이어 가는 중"), "ans": ("check_circle", " ok", "답함"),
         "short": ("chat_bubble_outline", "", "짧은 답"), "maybe": ("fact_check", " warn", "답일 수 있는 글"),
         "none": ("warning_amber", " warn", "답 없이 멈춤")}
OPENS = ("ans", "maybe")                # 앞부분만 보이고 펴면 전문인 상태 — 나머지는 한 말이 짧거나 없어 처음부터 다 보인다
PENDING = ("wait", "hold")              # 답이 아직인 상태 — 열린 결정이 있으면 그리로 가는 줄이 선다
AGAIN = "아까 물은 것에 답을 못 받았다: "
DEC_LINE = "답할 결정이 {n}건 있다"
Q_SHOWN = 2                             # 잇달아 보낸 글 가운데 보이는 수(결정 12)
Q_MAX = 1000                            # 보이는 내 글의 글자 수 — 편 꼴도 여섯 줄이다


def when(at, now):
    """지역 시각 글 → 오늘이면 `HH:MM`, 아니면 `MM-DD HH:MM`. 모르면 ''."""
    if len(at or "") < 16:
        return ""
    return at[11:16] if at[:10] == time.strftime("%Y-%m-%d", time.localtime(now)) else f"{at[5:10]} {at[11:16]}"


def _asked_html(texts):
    """내 글 — 하나면 그 글, 여럿이면 마지막 둘과 「앞의 내 글 n개도 함께」."""
    rows = "".join(f"<span>{ui.esc(t[:Q_MAX])}</span>" for t in texts[-Q_SHOWN:])
    left = len(texts) - Q_SHOWN
    return (f'<span class="ap-q{" many" if len(texts) > 1 else ""}">{rows}'
            + (f'<span class="ap-qn">앞의 내 글 {left}개도 함께</span>' if left > 0 else "") + "</span>")


def _state_html(pair, now):
    """상태 줄의 글 — 아이콘과 낱말, 그 뒤에 때와 답 뒤에 쌓인 글 수."""
    icon, cls, word = WORDS[pair["st"]]
    at = when(pair["at"], now)
    tail = {"wait": '<span class="ap-ago"></span>', "hold": f" · {at} 에 한 말" if at else ""}.get(pair["st"], f" {at}" if at else "")
    if pair["st"] in OPENS and pair["after"]:
        tail += f" · 그 뒤 글 {int(pair['after'])}개"
    return f'<span class="ap-st"><span class="ap-w{cls}">{ui.icon(icon)}<b>{word}</b></span>{tail}</span>'


def _btn(act, text, *, cls="", attrs=""):
    head = f' class="{cls}"' if cls else ""
    return f'<button type="button"{head} data-ap="{act}"{attrs}>{text}</button>'


def _foot_html(pair, texts, opens):
    """아래 줄 — [접기][대화 속 자리로] 는 폈을 때만(`.ap-on`), 「다시 묻기」와 「앞의 안 본 답」은 접혀도 선다."""
    keep = ""
    if pair["st"] in ("maybe", "none"):
        fill = ui.esc(AGAIN + "\n".join(texts))
        keep += _btn("again", "다시 묻기", attrs=f' title="글 칸에 담는다 — 보내지는 않는다" data-fill="{fill}"')
    if pair["older"]:
        keep += _btn("list", f"앞의 안 본 답 {int(pair['older'])}개", attrs=' title="내 글 목록을 연다"')
    on = _btn("fold", "접기", cls="ap-on") + _btn("place", "대화 속 자리로", cls="ap-on") if opens else ""
    return f'<div class="ap-f{"" if keep else " ap-on"}">{on}{keep}</div>' if on or keep else ""


def _card(pair, *, ndec, now):
    """짝 한 장 — 지문(`data-h`)은 속의 글이 바뀔 때만 갈린다. 봤나(`data-seen`)는 그릇에 있어 지문을 안 건드린다."""
    opens = pair["st"] in OPENS
    texts = [sentact.split_swap(t)[1].strip() or t for t in pair["texts"]]
    head = (_btn("toggle", _asked_html(texts), cls="ap-go", attrs=' aria-expanded="false" title="답 모두 보기" data-keyname="답 펴고 접기"') if opens else
            _btn("place", _asked_html(texts), cls="ap-go", attrs=' title="대화 속 자리로" data-keyname="대화 속 자리로"'))
    more = _btn("open", f'답 모두 보기{ui.icon("expand_more")}', cls="ap-more") if opens else ""
    held = pair["held"]
    body = "".join((
        f'<div class="ap-s">{_state_html(pair, now)}{more}</div>',
        f'<a class="ap-dec" href="#dec" data-dec="">{DEC_LINE.format(n=int(ndec))}</a>' if ndec and pair["st"] in PENDING else "",
        f'<p class="ap-held">{" ".join(filter(None, (when(held["at"], now), "에 한 말:")))} {ui.esc(held["text"])}</p>' if held else "",
        f'<div class="ap-a">{ui.esc(pair["lead"])}{" …" if pair["more"] else ""}</div>' if opens else "",
        f'<div class="ap-full{"" if opens else " all"}">{pair["html"]}</div>' if pair["html"] else ""))
    inner = (f'<div class="ap-h">{head}'
             + _btn("close", ui.icon("close"), cls="ap-x", attrs=' aria-label="내 글과 답 걷기" title="걷기 — 내 글 목록에는 남는다"')
             + f'</div><div class="ap-b">{body}</div>{_foot_html(pair, texts, opens)}')
    return sessionchat._keyed("ap:" + pair["mids"][-1], "section", "ap", inner, ' data-open="false" aria-label="내 글과 답"')


def box(pair, *, ndec, now):
    """흐름 상자 바로 뒤의 그릇 — `pair` 는 `talkpair.last` 의 값(없으면 빈 그릇), `ndec` 는 열린 결정 수, `now` 는 epoch 초.

    그릇의 속성: `data-st` 상태 · `data-key` 본 것을 적을 때 돌려줄 값 · `data-mids` 내 글 번호(빈칸으로 가른다) · `data-seen` 1 이면 봤다 ·
    `data-asked` 마지막 내 글을 보낸 때 · `data-at` 답의 때(없으면 빈 글). 때는 둘 다 epoch 밀리초다."""
    if not pair:
        return '<div class="tk-pairx" hidden></div>'
    ms = [sessionchat._local_ms(pair[k]) if pair[k] else None for k in ("asked", "at")]
    asked, at = ("" if v is None else v for v in ms)
    return (f'<div class="tk-pairx" hidden data-st="{pair["st"]}" data-key="{ui.esc(pair["key"])}" data-mids="{ui.esc(" ".join(pair["mids"]))}" '
            f'data-seen="{int(pair["seen"])}" data-asked="{asked}" data-at="{at}">{_card(pair, ndec=ndec, now=now)}</div>')
