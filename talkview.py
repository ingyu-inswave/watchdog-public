"""이슈 대화 면(`/issues/<id>/talk`, 이슈 #2245)의 흐름 그리기 — `talkflow.build` 항목을 열쇠 단 줄 HTML 로.

세 줄 꼴(판단 9): 내 글은 오른쪽 말풍선, 세션 글은 왼쪽 맨글, 이력은 아이콘 + 흐린 한 줄 + 오른쪽 시각. 줄마다
`sessionchat._keyed` 한 줄이라 1초 갱신의 열쇠 맞추기(`web/sessionchat.js` merge)가 사람이 편 줄을 지킨다 — 열쇠는 갱신
사이에 바뀌지 않는 사실로만 짓는다. 흐름의 시각 칸은 모두 `HH:MM`, 초는 `title`(판단 45). 아무것도 쓰지 않는다.

아이콘은 시안 `decisions.md` 7절 표 안에서만 쓴다. 배치는 `web/talk.css`(줄 꼴·화면 배치)다.

페이지(`render_page`)·흐름 조각(`render_flow`)·이슈 한 벌 도장(`flow_stamp`)·탭 상태(`tab_state`)·기본 받는 세션
(`default_sid`)도 여기다(설계 6.1·6.6·6.8). 페이지 GET 만 `commits.discover` 를 부른다 — 흐름 조각·탭 상태는 아무것도
쓰지 않는다."""
import datetime
import functools
import hashlib
import html as _html
import json
import os
import re
import time

import bgtasks      # 도는 백그라운드 작업(이슈 #20124)
import calllog        # 통화 기록의 도장(이슈 #20871)
import chatsched      # 보내기 전 글 상한(`CAP`) — 음성 녹음을 막는 수(이슈 #20347)
import chatsched_view   # 보내기 전 글 — 「보내는 때」 메뉴·말풍선(이슈 #20289 판 2)
import chatstt        # 음성을 받을 수 있나(`ready`, 이슈 #20347)
import chatstt_view   # 받아쓰는 말풍선
import claude_run   # 받는 세션 저장 옵션(`respawn_opts`, 이슈 #20061)
import codeview     # 칠하기 색 규칙(`hl_css`) — talkview 는 콘솔 안에서만 실린다
import commits
import config
import askcard          # 팀원 요청이면 결정 카드 대신 「요청 카드에서 답하기」(이슈 #20494 판 2 Task 6)
import decision_panel   # 대화 결정 카드(`talk_card`, 이슈 #2403)
import decisions        # 답 글 조각·답한 그림 줄(`answer_parts`·`answer_got_html`)
import defaults         # 발사 설정 `launch.model`·`launch.effort`(⋮ 메뉴 사실, 이슈 #20061)
import driver
import forcerelay       # 새 세션으로 넘어가기 단계·받아 둔 글(이슈 #20300) — 읽기만(`stage_of`·`stamp`)
import issue_file
import issue_report
import secretary_ledger  # 조수·임시 조수 이슈 판정과 이름(이슈 #20111 판 3)
import said as said_mod  # 말풍선 아래 「다르게 한 것」 줄의 도장(이슈 #20836) — `said` 는 여기서 턴 끝 값의 이름이다
import sessguard
import sessionchat
import sessionctl
import sessionwake
import slashcmds        # 「/」 목록의 받는 세션 스킬·명령(이슈 #20099)
import plainchat       # 이슈 없는 대화(이슈 #20544) — 이름·주소·첫 글
import plainoutside    # 관제소 밖에서 연 대화의 표지(판 2)
import linestate        # 세션이 다른 PC 에 보낸 시험(이슈 #20908)
import linewords
import livewatch_view
import mirror
import pclost_view
import pcmark
import plaindiff       # 그 대화의 바뀐 파일과 고치기 시작한 줄
import recheck         # 다시 챙길 날 ⋮ 메뉴 글(이슈 #20147) — 표준 라이브러리만
import talkacts         # ⋮ 메뉴 이름·「모델 바꿈」 줄·띄우기 갈래(이슈 #20061)
import talkflow
import talkhl
import talklist
import talkdrawer      # ＋ 서랍 칸 차례(사람 설정 `talk.drawer`, 이슈 #20071)
import talkmine        # 조각 뿌리 내 글 수·판 표시(`data-mine`·`data-mine-v`, 이슈 #20071)
import talkmedia
import talkpair         # 마지막 내 글과 그 답(이슈 #20883)
import talkpair_view
import textlinks
from mdrender import md_html   # 본문 팝업 — 정보 면 본문과 같은 렌더(이슈 #20420 ④)
import repos           # 일반 대화 머리의 폴더 이름(이슈 #20544)
import timeline
import tracker
import transcript
import ui
import view          # 보기 설정 — 테마 표 정본(이슈 #20317)

# 도구 보기 세 방식(판단 4·6) — (값, 이름, 아이콘). 기본은 묶음.
VIEWS = (("b", "묶음", "unfold_less"), ("l", "줄마다", "density_small"), ("a", "전부 펼침", "unfold_more"))

# 명령 요지(판단 44) — 도구 줄은 `build` 가 이 함수를 `LogCtx.gist` 로 넘겨 `_tool_html` 이 그린다(판정 C5).
gist = talkflow.gist

HIST_CLIP = 110                     # 긴 이력 줄의 첫 줄 글자 수(판단 13)
MORE = "전문 펼치기"
FIRST_NOTE = "여기가 첫 기록이다 — {md}"
OLDER = "앞 회차 불러오기"
WEEKDAYS = "월화수목금토일"
FOLD_TEXT = "{span}회차 · 보관 기간이 지나 대화가 없다 · {n}개"
EXPIRED_TAIL = "이 회차 대화는 보관 기간이 지나 없다"
# 기록 파일이 없지만 보관 기간이 지났다고는 말할 수 없는 회차(실의 `past` 가 거짓, 이슈 #20914) — 위의 두 글과 짝이다
FOLD_LOST = "{span}회차 · 기록 파일을 찾지 못했다 · {n}개"
LOST_TAIL = "이 회차의 기록 파일을 찾지 못했다"
HANDOFF_VIEW = "HANDOFF 보기"
HANDOFF_GONE = "인계문은 그 워크트리에 있었다 — 지금 찾을 수 없다"
HANDOFF_UNKNOWN = "인계문이 있는지 모른다"       # 읽기 화면이 못 읽은 까닭을 말한다
# 조수는 HANDOFF.md 를 쓰지 않고 자기 이슈 본문의 원장으로 넘긴다(이슈 #20640)
LEDGER_VIEW = f"{secretary_ledger.NAME} 원장 보기"
LEDGER_TOLD = f"{secretary_ledger.NAME} 원장으로 넘겼다"
# 강제 이어달리기 이음매(이슈 #20300 판단 10) — 「n회차 · 강제 이어달리기 · HH:MM 시작」과 인계문 펼치기(전문은 펼 때 JS 가 받는다)
FORCE_ORIGIN = "강제 이어달리기 · {hm} 시작"
FORCE_BRIEF = "인계문 {n}자 보기"
FORCE_BRIEF_SEC = "인계문 보기"
CUT_TEXT = "이 회차 앞부분{span}은 길어 접었다"
CUT_BTN = "앞부분 불러오기"
SHARED_TEXT = "세션 {name} 가 이 이슈에 커밋"
SHARED_BTN = "그 대화 보기"
SFOLD_TEXT = "커밋 세션 {sid8} · {start} · 이 이슈에만 붙음 · 도구 {tools}번 · 세션 글 {says}{span}"
SHEET_HEAD = "받는 세션 — 보내는 글이 갈 곳"
SHEET_OPEN = "고른 세션 열기"
SHEET_EXPIRED = "보관 지남"
FULL_LOCKED = "지금 열리지 않는다(404)"
# 받는 세션이 없거나 보관 지난 회차를 고른 때(판단 26) — 지금 줄이 입력칸 잠금과 같은 말을 한다(보관 지남은 종료됨이라 지금 줄이
# 서지 않고 입력칸 안내 `PH_EXPIRED` 가 말한다, #2291)
LOCK_NOW = {"none": ("세션 없음", "보낼 세션이 없다 — 정보 면에서 세션을 띄운다"),
            "expired": ("종료됨", "대화 기록이 없어 이어 띄울 수 없다 — 새 회차로 시작한다")}
# 종료됨 입력칸 안내(#2291) — 종료됨에는 지금 줄이 서지 않고 이 글이 입력칸 안에서 말한다. 시각은 `HH:MM`. 폰·좁은 창은 짧은
# 글(`data-ph-n`)이다 — 390 폭에서 칩·📎·보내기 옆 글 칸 한 줄(16px 글자 11자 안팎)에 들어야 한다. 회차는 칩이 보인다
PH_GONE = "{n}회차는 {at}꺼졌다 — 보내면 이어 띄운다 · Ctrl+Enter 로 보낸다"
PH_EXPIRED = "{n}회차는 보관 기간이 지나 이어 띄울 수 없다"
PH_LOST = "{n}회차는 기록 파일을 찾지 못해 이어 띄울 수 없다"
PH_GONE_N = "보내면 이어 띄운다"
PH_EXPIRED_N = "보관 기간이 지났다"
PH_LOST_N = "기록을 찾지 못했다"
# 로그인 끊김으로 끝난 회차(이슈 #20290) — 보내면 곧장 이어 띄우지만 이 머신 로그인이 그대로면 다시 끊긴다. 계정 한도로 끝난 회차는
# 여유가 없으면 조각 `data-lim` 이 「계정 여유가 생기면 보낸다」로 이기고, 여유가 있으면 「보내면 이어 띄운다」가 참이다
PH_LOGIN = "로그인이 끊겨 꺼졌다 — 계정을 바꾼 뒤 보내면 이어 띄운다"
PH_LOGIN_N = "계정 바꾼 뒤 보낸다"
# 대화 탭 점(#2291) — 산 상태의 색 갈래만 점을 단다. 쉬는 중·종료됨·상태 모름(`idle`)은 점이 없다
TAB_DOT_TONES = ("ok", "warn")
TAB_WORD_RE = re.compile(r'data-word="([^"]*)"')
_TONE = {"okf": "ok", "ok": "ok", "warn": "warn", "acc": "acc"}
# 머지 결과 아이콘 — 7절 표 안 이름(실패는 「오류」 뜻의 `report_problem`, 취소는 `close`)
_MERGED_ICON = {"merged": "check_circle", "failed": "report_problem", "canceled": "close"}
_ORIGIN = {"repair": "머지 고침 세션", "attach": "손으로 붙임", "commit": "커밋 세션"}

_TIME_RE = re.compile(r'<time(?: data-ctx="([^"]*)"(?: data-cd="([^"]*)")?)?>([0-9]{2}:[0-9]{2}):([0-9]{2})</time>')
_DATA_H_RE = re.compile(r'( data-h="[0-9a-f]{10}")')
_WHO_RE = re.compile(r'<span class="who">(.*?)</span>')


def _cont(html):
    """이어 쓴 세션 글 표지(#2342) — `class="ln say"` 에 `cont` 를 더하고 지문을 다시 짓는다(옛 지문 + `cont` 의 sha1 앞 10자).
    지문이 같으면 페이지가 옛 줄을 그대로 두므로, 표지가 바뀐 줄은 지문도 바뀌어야 갈아 끼워진다."""
    html = html.replace('class="ln say"', 'class="ln say cont"', 1)
    return re.sub(r' data-h="([0-9a-f]{10})"',
                  lambda m: f' data-h="{hashlib.sha1((m[1] + "cont").encode()).hexdigest()[:10]}"', html, count=1)


# ── 작은 조각 ──────────────────────────────────────────────────────────────

def _hms(v):
    """지역 시각 글(`YYYY-MM-DDTHH:MM:SS`) 또는 epoch 밀리초 → `HH:MM:SS`, 모르면 ''."""
    if isinstance(v, (int, float)) and not isinstance(v, bool):
        return time.strftime("%H:%M:%S", time.localtime(v / 1000))
    s = str(v or "")[11:19]
    return s if re.fullmatch(r"[0-9]{2}:[0-9]{2}:[0-9]{2}", s) else ""


def _hm(v):
    """흐름의 시각 칸(판단 45) — `<time title="HH:MM:SS">HH:MM</time>`, 모르면 빈 칸."""
    s = _hms(v)
    return f'<time title="{s}">{s[:5]}</time>' if s else "<time></time>"


def _clock(v):
    """문장 안 `HH:MM`, 모르면 ''."""
    return _hms(v)[:5]


def _attrs(it, fold=True):
    """줄 밖 속성 — `data-at`(정렬 시각, 판정 C15)·`data-fold`(판단 58 접힘 대상). 늘 같은 값이라 지문 밖이다."""
    out = f' data-at="{int(it["ms"])}"' if it.get("ms") is not None else ""
    if fold and it.get("fold"):
        out += f' data-fold="{ui.esc(it["fold"])}"'
    return out


def _with_attrs(html, attrs):
    """`_keyed` 가 지은 줄의 첫 태그에 속성을 더한다(지문 `data-h` 바로 뒤)."""
    return _DATA_H_RE.sub(lambda m: m[1] + attrs, html, count=1) if attrs else html


def _time_cell(m):
    """`_TIME_RE` 한 건 → 시각 칸. 컨텍스트 사용량(`data-ctx`, 5-4)이 있으면 「13:27 · 127K」 꼴이고 툴팁에 앞 글 대비를 적는다."""
    ctx, cd, hm, ss = m.groups()
    if not ctx:
        return f'<time title="{hm}:{ss}">{hm}</time>'
    tip = f"{hm}:{ss} · 컨텍스트 {ctx}" + (f" · 앞 글보다 {cd}" if cd else "")
    return f'<time title="{tip}">{hm}<span class="ctxu"> · {ctx}</span></time>'


def _times(html):
    """세션 줄 HTML 의 `<time>HH:MM:SS</time>` → `<time title="HH:MM:SS">HH:MM</time>`(판단 45). 컨텍스트 사용량을 단 칸은
    `<time title="HH:MM:SS · 컨텍스트 127K · 앞 글보다 +12K">HH:MM<span class="ctxu"> · 127K</span></time>`."""
    return _TIME_RE.sub(_time_cell, html)


def _clip(text):
    """긴 이력 글(판단 13) — 110자를 넘거나 여러 줄이면 첫 줄 110자 + 「전문 펼치기」 접이(전문). 링크는 `textlinks`."""
    text = str(text or "")
    first = text.split("\n", 1)[0]
    if len(first) <= HIST_CLIP and "\n" not in text.strip():
        return textlinks.esc(text)
    return (textlinks.esc(first[:HIST_CLIP]) + ("…" if len(first) > HIST_CLIP else "")
            + f'<details class="more"><summary>{MORE}</summary><div class="full">{textlinks.esc(text)}</div></details>')


def _a(href, text, *, blank=False, download=False):
    """링크 하나 — `href` 는 앱 경로(`/issues/1`)로 받고 접두는 여기서 `ui.addr` 가 붙인다. 부르는 자리에서 `ui.base()` 를
    또 붙이면 사외 길(접두 `/watchdog/c/<이름>`)에서 접두가 두 번 붙어 「없는 주소다」로 떨어진다(이슈 #20522).
    파일을 내려 주는 주소면 `download` 를 단다 — 없으면 폰 셸(`web/stage.js`)이 화면 이동으로 보고 안 올 화면을 기다린다(이슈 #20604)."""
    tgt = (' target="_blank" rel="noopener"' if blank else "") + (" download" if download else "")
    return f'<a href="{ui.addr(href)}"{tgt}>{text}</a>'


def _hist_line(key, kind, icon, tx, at, *, tone="", attrs=""):
    """이력 한 줄(판단 9) — 아이콘 + 흐린 글 + 시각. `data-kind` 는 사건 종류다."""
    cls = "ln hist" + (f" {_TONE[tone]}" if tone in _TONE else "")
    # 안쪽 접이(「전문 펼치기」·「커밋 n건」 — 이 파일의 `<details class="more">` 하나)에 줄 열쇠를 딴 열쇠를 단다. 커밋이 묶음에
    # 붙어 줄 지문이 바뀌어도(노드가 갈려도) `web/sessionchat.js` 의 `carry` 가 안쪽 열쇠 짝으로 펼침을 옮긴다. 남의 글은
    # `textlinks.esc` 를 거쳐 들어와 날 `<details` 를 못 만드니 첫 자리가 늘 우리 접이다
    tx = tx.replace('<details class="more">', f'<details class="more" data-k="{ui.esc(key)}:more">', 1)
    return _keyed(key, "div", cls, f'{ui.icon(icon)}<div class="tx">{tx}</div>{_hm(at)}',
                  f' data-kind="{ui.esc(kind)}"{attrs}')


def _keyed(key, tag, cls, inner, attrs=""):
    return sessionchat._keyed(key, tag, cls, inner, attrs)


# ── 열쇠(1초 갱신 사이에 그대로여야 한다) ──────────────────────────────────

def _hist_key(ev):
    """이력 줄 열쇠 — 행 id(커밋은 sha 먼저 — 찾은 커밋이 등록돼도 같은 열쇠)가 있으면 그것, 없으면 사건 시각. 결정 물음
    상자는 늘 사건 시각이다 — 첫 물음이 답으로 빠지면 `build` 가 `row` 를 남은 첫 물음으로 바꾸지만 시각은 그대로다."""
    row, kind = ev.get("row") or {}, ev["kind"]
    if kind != "dec_q":
        rid = row.get("sha") or row.get("id") if kind in ("commit", "commits") else row.get("id")
        if rid:
            return f"h:{kind}:{rid}"
    return f"h:{kind}@{ev.get('at') or ''}"


# ── 이력 줄 ───────────────────────────────────────────────────────────────

DEC_Q_LINK = "결정 카드에서 답하기"


def _dec_q(iid, ev):
    """「결정 필요」 줄 — 열린 결정은 「결정 카드에서 답하기」(`#dec-<id>`, 그 결정에서 바닥 칸 결정 카드를 편다 — 이슈 #2403
    판단 10, 펴는 것은 대화 화면 스크립트)."""
    rows = ev.get("rows") or [ev.get("row") or {}]
    out, open_ = [], False
    for d in rows:
        title = ui.esc(d.get("title") or "")
        if d.get("state") == "open":
            open_ = True
            if ev.get("ask"):           # 팀원 요청 — 결정 카드 대신 요청 카드(이슈 #20494 판 3 정한 것 10)
                out.append(f'<div>결정 필요 · {title} · '
                           f'<a href="{ui.esc(ui.addr(askcard.card_loc(iid)))}">{askcard.GOTO_TEXT}</a></div>')
                continue
            out.append(f'<div>결정 필요 · {title} · '
                       f'<a href="#dec-{int(d["id"])}" data-dec="{int(d["id"])}">{DEC_Q_LINK}</a></div>')
        else:
            word = timeline._DEC_STATE.get(d.get("state"), "") or (d.get("answer") or "")
            out.append(f'<div>결정 필요 · {title}' + (f" → {ui.esc(word)}" if word else "") + "</div>")
    return "priority_high", ("warn" if open_ else ""), "".join(out)


def _answer(d):
    ans = str(d.get("answer") or "")
    if not ans and d.get("answer_opt") is not None:
        ans = f'{int(d["answer_opt"])}번'
    return ans


DEC_MINE_WHO = "결정 {iid}.{seq} 답"     # 결정 카드에 쓴 내 글 말풍선 머리(이슈 #20260) — 뒤에 결정 제목
DEC_MINE_PICK = "고른 보기 {label}"


def dec_mine_html(iid, d, text, *, key, told=None):
    """결정 카드에 사람이 쓴 글 한 줄(이슈 #20260) — 대화 글과 같은 내 말풍선(`ln mine`)이다. 머리는 「결정 <이슈>.<번호> 답 ·
    제목」(결정 기록 화면 링크), 보기도 골랐으면 그 아래 작은 줄 「고른 보기 1) 머리」, 글, 답에 붙은 그림·파일 줄(`answer_got_html`).
    전달 사다리는 없다 — 떠 있는 세션에는 글로도 가지만 그 전달은 뒤의 접힌 줄(`sessionchat.told_html`, 이슈 #20899)이 말한다."""
    did = int(d["id"])
    head = (DEC_MINE_WHO.format(iid=int(d.get("issue_id") or iid), seq=int(d.get("seq") or 0))
            + (f' · {d.get("title")}' if d.get("title") else ""))
    who = _a(f"/decisions?f=all&d={did}", ui.esc(head))
    pick = decisions.picked_label(d)
    sub = f'<div class="dec-pick">{ui.esc(DEC_MINE_PICK.format(label=pick))}</div>' if pick else ""
    fix = decisions.fix_form("", d, d["fix"]) if d.get("fix") else ""
    got = decisions.answer_got_html(int(d.get("issue_id") or iid), d.get("answer") or "")
    inner = (ui.icon("person") + f'<div><span class="who">{who}</span>{sub}'
             + f'<div class="txt">{ui.esc(text)}</div>' + (f'<div class="files">{got}</div>' if got else "") + fix + "</div>"
             + f'<time>{ui.esc(timeline.norm(d.get("answered_at") or "")[11:19])}</time>' + sessionchat.said_html(told))
    return _keyed(key, "div", "ln mine decmine", inner, f' data-decmine="{did}"')


def _temp_line(t):
    """조수 대화의 임시 조수 결과 줄(이슈 #20111 판 3, 시안 결정 38) — 첫 줄은 결론(결과면 그 안의 있는 `#번호` 는 이슈 링크), 둘째 줄은
    맡긴 말(그 임시 조수 대화로 가는 링크). 접음·끊김은 첫 줄이 정한 글이다(결정 36)."""
    first = ui.link_refs(textlinks.esc(t["first"]), known_ids=t.get("known") or set())
    child = int(t["child"])
    href = f'/secretary/{child}'
    ask = f'<div class="sub">{_a(href, ui.esc(t["ask"] or f"#{child}"))}</div>'
    tone = "ok" if t["head"] == talkflow.TEMP_RESULT_HEAD else ""
    return "support_agent", tone, f"<div>{first}</div>{ask}"


def _hist_parts(iid, ev):
    """사건 하나 → (아이콘, 색, 글 HTML) 또는 None. 링크는 정보 면 타임라인과 같은 자리다."""
    k, row = ev["kind"], ev.get("row") or {}
    if k == "create":
        return "note_add", "", "등록"
    if k == "log":
        with textlinks.by_row(row):
            if ev.get("temp"):
                return _temp_line(ev["temp"])
            t = talkacts.flow_text(row.get("text") or "")
            if t:                                   # `[모델]` 기록 줄은 「모델 바꿈 · …」(이슈 #20061)
                return "memory", "", _clip(t)
            return "label_outline", "", _clip(row.get("text"))
    if k == "dec_q":
        return _dec_q(iid, ev)
    if k == "dec_a":
        # 답 꼬리는 경로 대신 「· 그림 n장 · 파일 m개」, 그 아래 그림·파일 줄 — 그림은 답마다 `[data-flow]` 로 묶여 대화 면 덮개가 그 답의
        # 그림만 넘긴다(이슈 #2403 판단 24)
        rows = ev.get("rows") or [row]
        return "check_circle", "ok", "".join(
            f'<div>결정 답함 · {ui.esc(d.get("title") or "")} → '
            f'{decisions.answer_parts(_answer(d), esc=ui.esc)}'
            f'{decisions.answer_got_html(int(d.get("issue_id") or iid), _answer(d))}{decisions.fix_form("", d, d["fix"]) if d.get("fix") else ""}</div>' for d in rows)
    if k == "commit":
        p = commits.row_parts(row)
        return "commit", "", f'커밋 <code>{p["cell"]}</code> {p["subject"]}{plaindiff.files_html(iid, ev)}'
    if k == "commits" and ev.get("chat"):               # 대화로 시작한 이슈의 묶음 줄(#20544) — 일반 이슈 면은 아래 그대로
        return "commit", "", plaindiff.commits_html(iid, ev)
    if k == "commits":
        rows = ev.get("rows") or [row]
        lines = "".join(f'<div><code>{commits.row_parts(r)["cell"]}</code> {commits.row_parts(r)["subject"]}</div>'
                        for r in rows)
        return "commit", "", f'<details class="more"><summary>커밋 {len(rows)}건</summary><div class="full">{lines}</div></details>{plaindiff.files_html(iid, ev)}'
    if k == plaindiff.WORKTREE:
        return "folder_open", "", plaindiff.worktree_html(iid, row)
    if k == plaindiff.BECAME:
        return "add_task", "", plaindiff.became_html(row)
    if k == "report":
        rid = int(row["id"])
        head = _a(f"/issues/{int(iid)}/report/{rid}",
                  f'결과 리포트 {rid} · {ui.esc(row.get("title") or "")}', blank=True)
        verdict = f'<div class="sub">{ui.esc(row["verdict"])}</div>' if row.get("verdict") else ""
        return "description", "ok", head + verdict + _report_shot(iid, rid)
    if k in ("merge", "merged"):
        icon, tone, head, tail = timeline.merge_parts(ev)
        if k == "merged":
            icon = _MERGED_ICON.get(row.get("state"), "account_tree")
        # 꼬리(등록 줄의 「초록: …」)는 아랫줄이다 — 정보 면은 `.tli>.tx .tsub` 가 내리는데 대화 면 줄에는 그 규칙이 없어
        # 「→ main초록:」으로 붙었다(이슈 #20306). 리포트 줄의 판정과 같은 자리(`.sub`)다
        return icon, tone, head + (f'<div class="sub">{tail}</div>' if tail else "")
    if k == "child":
        cid = int(row["id"])
        return "subdirectory_arrow_right", "acc", (f'후속 등록 · {_a(f"/issues/{cid}", f"#{cid}")} '
                                f'{ui.esc(row.get("title") or "")}')
    if k == "round_end":
        took = timeline._dur(timeline.norm(row.get("created")), ev.get("at"))
        return "stop_circle", "", f'{ev.get("round") or ""}회차 끝남' + (f" · {took}" if took else "")
    return None


# ── 미디어(#2245 판 3, 설계 6.9) ──────────────────────────────────────────

NO_SHOT = "캡처 없음"     # 판단 17 — 대표 그림이 없는 리포트 줄


def _report_shot(iid, rid):
    """리포트 줄 아래 대표 한 장(판단 17) — 대표 그림이 있으면 `report/<r>/thumb` 그림 칸(높이 320 상한·위쪽 맞춤), 없으면
    「캡처 없음」. 유무는 그릴 때 정한다(갈림길 2): `talkmedia.report_shot` 메모라 1초 갱신은 `stat` 만 한다."""
    if talkmedia.report_shot(issue_report.path_for(iid, rid)) is None:
        return f'<div class="sub tm-none">{NO_SHOT}</div>'
    thumb = f"/issues/{int(iid)}/report/{int(rid)}/thumb"
    return f'<div class="tm-att">{sessionchat.shots_html([(thumb, f"리포트 {int(rid)} 대표 캡처")], img_cls="tm-rep")}</div>'


def _play():
    return f'<button type="button" class="tm-play" aria-label="재생">{ui.icon("play_arrow")}</button>'


def _attach_media(iid, r):
    """첨부 줄 아래 칸 — 저장 파일 앞 바이트로 가른다(`talkmedia.file_kind`, 콘솔 메모리 메모): 그림은 그림 칸, 영상은 16:9 칸 +
    재생 단추 + 길이, 음성은 재생 단추 + 진행 막대 + 「이름 · 길이 · 크기」, 그 밖은 파일 알약(내려받기). 본문 파일이 없으면 ''.
    길이는 늘 「길이 모름」으로 서고 `web/talkmedia.js` 가 브라우저가 얻은 값으로 바꾼다(`preload="metadata"`)."""
    iid, fid = int(iid), int(r["id"])
    kind = talkmedia.file_kind(issue_file.path_for(iid, fid))
    if kind is None:
        return ""
    name, size = r.get("name") or "", issue_file._size_label(int(r.get("bytes") or 0))
    if kind == "image":
        body = sessionchat._attach_html(iid, fid, (name, True), card=True)
    elif kind == "video":
        body = (f'<div class="tm-video"><video preload="metadata" playsinline src="{ui.base()}/issues/{iid}/file/{fid}/media">'
                f'</video>{_play()}'
                '<span class="tm-dur">길이 모름</span></div>')
    elif kind == "audio":
        body = (f'<div class="tm-audio"><audio preload="metadata" src="{ui.base()}/issues/{iid}/file/{fid}/media"></audio>'
                f'{_play()}'
                '<progress class="tm-prog" max="1" value="0"></progress>'
                f'<span class="sub">{ui.esc(name)} · <span class="tm-dur">길이 모름</span> · {ui.esc(size)}</span></div>')
    else:
        body = sessionchat._attach_html(iid, fid, (name, False), card=True, size=size)
    return f'<div class="tm-att">{body}</div>'


# ── 이음매 ────────────────────────────────────────────────────────────────

def _name(th):
    return str((th.get("row") or {}).get("tmux") or "") or th.get("sid8") or ""


def _origin_text(th):
    """이음매 글의 출처 몫(설계 6.3 표) — 회차 번호 뒤에 선다."""
    row = th.get("row") or {}
    origin = row.get("origin") or ("inherit" if th.get("seam") == "handoff" else "")
    if (th.get("lease") or {}).get("kind") == "force":         # 사람이 대화 면에서 강제로 넘긴 세대(이슈 #20300)
        return FORCE_ORIGIN.format(hm=_clock(th.get("at")))
    if th.get("seam") == "handoff" or origin == "inherit":
        return f'{th["from_n"]}회차에서 인계' if th.get("from_n") else "인계"
    if origin in _ORIGIN or th.get("seam") in _ORIGIN:
        return _ORIGIN.get(origin) or _ORIGIN[th["seam"]]
    model = row.get("model") or ""
    return f'{_clock(th.get("at"))} 새로 띄움' + (f" · {model}" if model else "")


def _fold_counts(items, sid8):
    """배치 세션 접힌 줄의 셈 — 그 실의 접히는 줄에서 도구 수·세션 글 수·처음~끝 시각."""
    tools = says = 0
    ms = []
    for it in items:
        if it.get("fold") != sid8 or it["kind"] not in ("line", "bundle"):
            continue
        lines = it["lines"] if it["kind"] == "bundle" else [it["line"]]
        for ln in lines:
            tools += ln.kind == "tool"
            says += ln.kind == "say"
            if ln.ms is not None:
                ms.append(ln.ms)
    return tools, says, (min(ms), max(ms)) if ms else None


OUTSIDE_TEXT = "관제소 밖에서 시작"


def _seam(iid, it, key, items):
    th = it["th"]
    n, sid8 = th["n"], th["sid8"]
    seam = th.get("seam")
    place = it.get("place") or ""
    attrs = "" if "~" in key else f' id="s-{ui.esc(sid8)}"'
    attrs += _attrs(it, fold=False)
    extra = ""
    if it.get("fold"):
        tools, says, span = _fold_counts(items, it["fold"])
        tmux = str((th.get("row") or {}).get("tmux") or "")
        text = SFOLD_TEXT.format(sid8=sid8, start=(_clock(th.get("at")) + (f" {tmux}" if tmux else "")),
                                 tools=tools, says=says,
                                 span=f" · {_clock(span[0])}~{_clock(span[1])}" if span else "")
        inner = (f'<div class="in"><span class="t">{ui.esc(text)}</span>{ui.icon("expand_more")}</div>')
        return _keyed(key, "div", "seam sfold", inner + _seam_tail(it, sid8),
                      attrs + ' role="button" tabindex="0" aria-expanded="false"')
    if seam == "shared":
        body = (f'{n}회차 · {ui.esc(SHARED_TEXT.format(name=_name(th)))} · '
                + _a(f"/issues/{int(iid)}/talk?session={ui.esc(sid8)}", SHARED_BTN))
    elif seam == "expired":
        body = f'{n}회차 · {ui.esc(_origin_text(th))} · {EXPIRED_TAIL if th.get("past") else LOST_TAIL}'
    elif place and (th.get("row") or {}).get("origin") == "attach":      # 관제소 밖에서 연 세션(이슈 #20544 판 2) — 회차도 띄운 값도 없다
        body = f"{OUTSIDE_TEXT} · {ui.esc(place)}"
    elif place and n == 1:          # 일반 대화의 시작(이슈 #20544) — 「12-17 12:39 시작 · 관제소 폴더 · Opus high」
        row, at = th.get("row") or {}, timeline.norm(th.get("at"))
        body = " · ".join(ui.esc(x) for x in (f"{at[5:10]} {at[11:16]} 시작", place,
                                              talkacts.label(row["model"], row.get("effort") or "") if row.get("model") else "") if x)
    else:
        body = f'{n}회차 · {ui.esc(_origin_text(th))}'
    log = it.get("text_log")
    force = it.get("force")
    if force is not None:
        n_ch = int(force.get("len") or 0)
        label = FORCE_BRIEF.format(n=f"{n_ch:,}") if n_ch and not force.get("sec") else FORCE_BRIEF_SEC
        extra = (f'<details class="ho tk-brief" data-k="{ui.esc(key)}:ho" '
                 f'data-brief="{ui.base()}/issues/{int(iid)}/relay-now/brief?sid8={ui.esc(sid8)}">'
                 f'<summary>{ui.icon("article")}{label}</summary><div class="full"></div></details>')
    elif log:
        with textlinks.by_row(log):
            extra = (f'<details class="ho" data-k="{ui.esc(key)}:ho"><summary>{ui.icon("article")}{HANDOFF_VIEW}</summary>'
                     f'<div class="full">{textlinks.esc(log.get("text") or "")}</div></details>')
    elif it.get("ho") == "ledger":
        body += " · " + _a(f"/issues/{int(iid)}#{secretary_ledger.ANCHOR}", LEDGER_VIEW)
    elif it.get("ho") == "told":
        body += f' · <span class="gone">{LEDGER_TOLD}</span>'
    elif it.get("ho") == "file":
        body += " · " + _a(f"/issues/{int(iid)}/handoff", HANDOFF_VIEW)
    elif it.get("ho") == "unknown":
        body += " · " + _a(f"/issues/{int(iid)}/handoff", HANDOFF_UNKNOWN)
    elif it.get("ho") == "gone":
        body += f' · <span class="gone">{HANDOFF_GONE}</span>'
    return _keyed(key, "div", "seam", f'<div class="in"><span class="t">{body}</span></div>{extra}'
                  + _seam_tail(it, sid8), attrs)


def _seam_tail(it, sid8):
    """이음매 아래 줄 — 겹침 글(판단 11)과 잘린 앞부분(설계 6.4)."""
    out = f'<div class="seamsub">{ui.esc(it["sub"])}</div>' if it.get("sub") else ""
    cut = it.get("cut")
    if cut:
        th = it["th"]
        a, b = _clock(th.get("at")), _clock(cut.get("first_ms"))
        span = f"({a}~{b})" if a and b else ""
        out += (f'<div class="seamsub cut">{CUT_TEXT.format(span=span)} · '
                f'<button class="btn ghost sm" type="button" data-act="before" '
                f'data-before="{ui.esc(sid8)}:{int(cut["offset"])}">{CUT_BTN}</button></div>')
    return out


# ── 묶음·앞 회차·보관 회차 ────────────────────────────────────────────────

def bundle_head(lines):
    """묶음 머리 글(판단 6·7) — 「도구 {n}번 · Bash 4 · Edit 3 · {벽시계}」. 이름은 많은 차례(같으면 처음 나온 차례),
    벽시계는 첫 도구 시작~마지막 결과."""
    counts = {}
    for ln in lines:
        name = (ln.entry or {}).get("name") or "?"
        counts[name] = counts.get(name, 0) + 1
    names = " · ".join(f"{k} {v}" for k, v in sorted(counts.items(), key=lambda kv: -kv[1]))
    starts = [transcript._epoch(e["ts"]) for e in (ln.entry or {} for ln in lines) if e.get("ts")]
    ends = [transcript._epoch(e["end_ts"]) for e in (ln.entry or {} for ln in lines) if e.get("end_ts")]
    starts, ends = [x for x in starts if x is not None], [x for x in ends if x is not None]
    wall = sessionchat._sec(max(0.0, max(ends) - min(starts))) if starts and ends else ""
    return f"도구 {len(lines)}번 · {names}" + (f" · {wall}" if wall else "")


def _bundle(it, key):
    head = (f'<div class="tg" role="button" tabindex="0" aria-expanded="false">{ui.icon("build")}'
            f'<span class="one">{ui.esc(bundle_head(it["lines"]))}</span>{_hm(it.get("ms"))}{ui.icon("expand_more")}</div>')
    inner = "".join(_times(ln.html) for ln in it["lines"])
    return _keyed(key, "div", "tb", head + f'<div class="gin">{inner}</div>', _attrs(it))


def _older(it, key, f):
    if it.get("next"):
        return _keyed(key, "div", "older",
                      f'<button class="btn ghost" type="button" data-act="older" data-from="{ui.esc(it["next"])}">'
                      f'{ui.icon("expand_less")}{OLDER}</button>')
    md = str((f.get("window") or {}).get("start") or "")[5:10]
    return _keyed(key, "div", "older first", f'<span class="meta">{FIRST_NOTE.format(md=md)}</span>')


def _day_of(ms):
    """정렬 시각(epoch 밀리초) → 그 줄의 지역 날짜 `YYYY-MM-DD`, 모르면 ''."""
    if ms is None:
        return ""
    day = time.strftime("%Y-%m-%d", time.localtime(int(ms) / 1000))
    return day if len(day) == 10 else ""        # 네 자리가 아닌 해는 날짜로 되읽지 못한다


def _day_label(day):
    """날짜 경계 글(#2279) — 「12월 1일 (월)」, 올해가 아니면 「2025년 12월 1일 (월)」."""
    tm = time.strptime(day, "%Y-%m-%d")
    lab = f"{tm.tm_mon}월 {tm.tm_mday}일 ({WEEKDAYS[tm.tm_wday]})"
    return (f"{tm.tm_year}년 " + lab) if tm.tm_year != time.localtime().tm_year else lab


def _day(key, day):
    """날짜 경계 한 줄(#2279) — 앞 줄과 날이 다른 첫 줄 바로 앞. 열쇠 `d:<날짜>` 는 창마다 한 번이라 [앞 회차 불러오기]·1초 갱신이
    다시 그려도 같은 노드다. `data-at` 을 달지 않는다 — 정렬 시각 줄이 아니다."""
    return _keyed(key, "div", "ln day", f'<span class="in">{ui.esc(_day_label(day))}</span>', ' role="separator"')


def _fold(it, key):
    ths = it.get("threads") or []
    ns = [t["n"] for t in ths]
    span = f"{min(ns)}~{max(ns)}" if len(set(ns)) > 1 else (f"{ns[0]}" if ns else "")
    rows = "".join(f'<div>{t["n"]}회차 · {ui.esc(str(t.get("at") or "")[5:10])} · {ui.esc(_origin_text(t))}</div>'
                   for t in ths)
    text = (FOLD_TEXT if all(t.get("past") for t in ths) else FOLD_LOST).format(span=span, n=len(ths))
    inner = (f'<summary>{ui.icon("history")}<span class="tx">{text}</span>'
             f'{_hm(it.get("ms"))}{ui.icon("expand_more")}</summary><div class="fbody">{rows}</div>')
    return _keyed(key, "details", "ln fold", inner, _attrs(it))


# ── 흐름 ──────────────────────────────────────────────────────────────────

# 일반 대화에서 접는 기록 줄의 머리(판단 49) — 사람이 할 일이나 결과가 아닌 것만. 닫는 괄호까지 보니 「[요청 발사 실패]」 는 안 든다
_PAST_RE = re.compile(r"\[(?:발사 옵션|요청 발사|인계 잠금|워크트리 정리|커밋 기록)\]|\[정리자\] (?:크기|태그)|\[대화\] 세션 .* ← 글 \d+자", re.S)
PAST = "지난 기록 {n}"


def _folds(it):
    """일반 대화에서 「지난 기록 n」으로 접을 항목인가 — 등록, 회차 끝(세션이 떠 있는지는 말하지 않는다)과 관제소가 남긴 로그. 커밋·머지·결정·리포트·실패·멈춤은 그대로 선다."""
    if it["kind"] != "hist" or it["ev"].get("temp"):
        return False
    ev = it["ev"]
    text = str((ev.get("row") or {}).get("text") or "")
    return ev["kind"] in ("create", "round_end") or (ev["kind"] == "log" and bool(_PAST_RE.match(text)) and "실패" not in text.split("\n", 1)[0])


def _past_line(iid, items, keys):
    """「지난 기록 n」 한 줄 — 펴면 접힌 줄이 시각과 함께 선다."""
    rows = []
    for it in items:
        ev = it["ev"]
        _icon, _tone, tx = _hist_parts(iid, ev)
        rows.append(f"<div>{_hm(ev.get('at'))} {tx}</div>")
    tx = f'<details class="more"><summary>{PAST.format(n=len(items))}</summary><div class="full">{"".join(rows)}</div></details>'
    return _hist_line(keys("h:past"), "past", "label_outline", tx, items[-1]["ev"].get("at"), attrs=_attrs(items[0]))


def render_items(iid, f, *, token, keys=None):
    """`talkflow.build` 결과 → 줄 HTML 목록(항목마다 `sessionchat._keyed` 한 줄). `keys` 는 그 조각의 `_Keys` —
    바닥 조각(`render_dock_pieces`)과 나눠 써서 조각 안 열쇠가 겹치지 않는다(판정 C4, 없으면 새로 짓는다).

    열쇠: 이력은 `_hist_key`(행 id 또는 사건 시각 — 갱신 사이에 그대로), 그 밖은 `build` 가 지은 열쇠(`a:<file id>`·
    `s:<sid8>`·`f:<첫 sid8>`·`older`·세션 줄 열쇠·`b:<첫 도구 id>`). 줄마다 `data-at`(정렬 시각, 판정 C15), 판단 58 접힘
    대상 줄에는 `data-fold`. `token` 은 페이지 계약 자리다 — 흐름에는 고치기·지우기 폼이 없다(판단 33).
    `f["place"]`(일반 대화의 폴더 이름, `render_flow` 가 싣는다)가 있으면 첫 이음매가 「… 시작 · 폴더 · 모델」이고, 관제소가 남긴 이력 줄
    (`_folds`)은 처음 자리의 한 줄 「지난 기록 n」으로 접힌다(판단 49)."""
    del token
    keys = keys if keys is not None else sessionchat._Keys()
    items = f.get("items") or []
    place = f.get("place") or ""
    folded = [it for it in items if place and _folds(it)]
    out = []
    prev_day = ""
    # 이어 쓴 세션 글(#2342) — 바로 앞 세션 글과 이름표가 같고 그 사이에 도구 줄·묶음만 있으면 `cont`(폰은 이름표 줄을 숨긴다).
    # 한 이슈에 회차가 엇갈려 쓰기도 하니(2회차 글 뒤 3회차 글) 이름표 글자로 가른다. 그 밖의 줄과 날짜 경계는 끊는다
    last_who = None
    for it in items:
        if folded and _folds(it):
            if it is folded[0]:
                out.append(_past_line(iid, folded, keys))
            continue
        if place and it["kind"] == "older" and not it.get("next"):      # 첫 이음매가 시작한 때를 말한다
            continue
        if place and it["kind"] == "seam":
            it = dict(it, place=place)
        kind = it["kind"]
        at = len(out)
        ln = it.get("line") if kind == "line" else None
        if prev_day and _day_of(it.get("ms")) not in ("", prev_day):
            last_who = None
        if ln is not None and ln.kind == "say":
            m = _WHO_RE.search(ln.html)
            who = m[1] if m else None
            if who is not None and who == last_who:
                it = dict(it, line=ln._replace(html=_cont(ln.html)))
            last_who = who
        elif not (kind == "bundle" or (ln is not None and ln.kind == "tool")):
            last_who = None
        if kind == "hist":
            ev = it["ev"]
            got = _hist_parts(iid, ev)
            if got is None:
                continue
            icon, tone, tx = got
            out.append(_hist_line(keys(_hist_key(ev)), ev["kind"], icon, tx, ev.get("at"), tone=tone, attrs=_attrs(it)))
        elif kind == "decmine":
            out.append(_with_attrs(_times(dec_mine_html(iid, it["row"], it["text"], key=keys(it["key"]),
                                                        told=(f.get("said_lines") or {}).get(f"dec-{int(it['row']['id'])}"))), _attrs(it)))
        elif kind == "attach":
            r = it["row"]
            href = f"/issues/{int(iid)}/file/{int(r['id'])}"
            tx = (f'첨부 · {_a(href, ui.esc(r.get("name") or ""), download=True)}'
                  f' · {ui.esc(issue_file._size_label(int(r.get("bytes") or 0)))}') + _attach_media(iid, r)
            out.append(_hist_line(keys(it["key"]), "attach", "attach_file", tx, r.get("created"), attrs=_attrs(it)))
        elif kind == "seam":
            out.append(_seam(iid, it, keys(it["key"]), items))
        elif kind == "line":
            keys(it["key"])
            out.append(_with_attrs(_times(_call_own(it["line"].html, it["said"], it["lad"]) if it.get("said") else it["line"].html), _attrs(it)))
        elif kind == "bundle":
            out.append(_bundle(it, keys(it["key"])))
        elif kind == "older":
            out.append(_older(it, keys(it["key"]), f))
        elif kind == "fold":
            out.append(_fold(it, keys(it["key"])))
        elif kind == "call":
            out.append(_call_fold(it, keys(it["key"])))
        elif kind == "callline":
            out.append(_call_line(it, keys(it["key"])))
        # 날짜 경계(#2279) — 그려진 줄만 센다(안 그린 이력은 날을 넘기지 않는다)
        day = _day_of(it.get("ms")) if len(out) > at else ""
        if day and prev_day and day != prev_day:
            out.insert(at, _day(keys(f"d:{day}"), day))
        if day:
            prev_day = day
    return out


# ── 바닥 조각(받는 세션) ──────────────────────────────────────────────────

def tab_html(kind):
    """대화 탭 상태 한 칸(#2291) — `NOW_KIND` 의 색 갈래가 `ok`·`warn` 이면 「대화」 옆 작은 점 하나, 그 밖은 빈 칸. 상태 낱말은
    `data-word` 에 실어 면 전환이 대화 링크의 `title`·`aria-label`(「대화 — 종료됨」)로 옮긴다(`faces_nav`·`web/facetab.js`·
    `web/sessionchat.js`)."""
    tone, _ic, label = sessionchat.NOW_KIND.get(kind, sessionchat.NOW_KIND["unknown"])
    dot = '<i class="dot" aria-hidden="true"></i>' if tone in TAB_DOT_TONES else ""
    return f'<span class="st {tone}" data-kind="{ui.esc(kind)}" data-word="{ui.esc(label)}">{dot}</span>'


def _tab_label(tab):
    """탭 상태 조각(`tab_html`) → 대화 링크의 이름 「대화」 또는 「대화 — <상태>」."""
    m = TAB_WORD_RE.search(tab or "")
    return "대화" + (f" — {m.group(1)}" if m and m.group(1) else "")


def who_chip(th):
    """받는 세션 칩(판단 23 → #2291) — 작성 줄 맨 앞 「n회차」 + 펼침 아이콘(폰은 글만). 누르면 받는 세션 시트. 이름과 sid8 은
    `title`·`aria-label` 에 싣는다 — 칩은 작게 두고 「누구에게 보내나」는 회차로 읽힌다. 실이 없으면 빈 글."""
    if th is None:
        return ""
    name, sid8 = str((th.get("row") or {}).get("tmux") or ""), th.get("sid8") or ""
    n = f'{int(th["n"])}회차'
    who = " · ".join(x for x in (name, sid8) if x)
    tip = f"받는 세션 고르기 — 지금 {n}" + (f"({who})" if who else "")
    return (f'<button class="tk-who" type="button" data-act="sheet" aria-haspopup="dialog" title="{ui.esc(tip)}" '
            f'aria-label="{ui.esc(tip)}"><span class="n">{n}</span>{ui.icon("expand_more")}</button>')


def _who_piece(th, keys):
    """받는 세션 칩의 열쇠 줄 `.sc-whox` — 흐름 조각이 1초 갱신마다 작성 줄 자리(`.tk-whoslot`)로 옮긴다(받는 세션이 바뀌면
    칩 글도 바뀐다). 페이지가 처음 그리는 칩도 같은 열쇠·지문이라 첫 조각이 노드를 갈지 않는다."""
    return _keyed(keys("who"), "span", "sc-whox", who_chip(th))


def _lock_now(lock):
    label, text = LOCK_NOW[lock]
    ic = ui.icon("stop_circle") if lock == "expired" else ""
    kind = "gone" if lock == "expired" else "none"
    return (f'<div class="now" data-kind="{kind}"><span class="k idle">{ic}{label}</span>'
            f'<span class="d"><span class="txt">{ui.esc(text)}</span></span></div>')


def _idle_now(kind, label, text):
    return (f'<div class="now" data-kind="{kind}"><span class="k idle">{ui.icon("priority_high")}{label}</span>'
            f'<span class="d"><span class="txt">{ui.esc(text)}</span></span></div>')


def dock_ph(view, th, lock, relay, short=False, model=""):
    """입력칸 안내(#2291, 조각 뿌리 `data-ph`·`short` 면 폰·좁은 창 `data-ph-n`) — 종료됨(지금 줄이 서지 않는다)이면 「n회차는
    HH:MM 에 꺼졌다 — …」(짧은 글 「보내면 이어 띄운다」), 보관 지난 회차를 고른 잠금이면 「n회차는 보관 기간이 지나 이어 띄울 수
    없다」(「보관 기간이 지났다」), 그 밖은 빈 글(페이지 JS 가 지금 줄 종류의 안내를 쓴다). `model` 은 받는 세션 저장 옵션의
    모델 라벨에 조사를 붙인 글(「Sonnet high로」) — 있으면 「보내면 Sonnet high로 이어 띄운다」다(이슈 #20061 결정 13)."""
    if th is None or relay:
        return ""
    if lock == "expired":
        if not th.get("past"):
            return PH_LOST_N if short else PH_LOST.format(n=int(th["n"]))
        return PH_EXPIRED_N if short else PH_EXPIRED.format(n=int(th["n"]))
    if lock or view is None or view["nl"]["kind"] != "gone":
        return ""
    lc = view["nl"].get("case")
    if lc is not None and lc.why == "login" and not lc.soon:
        return PH_LOGIN_N if short else PH_LOGIN
    if short:
        out = PH_GONE_N
    else:
        at = view["nl"].get("at")
        out = PH_GONE.format(n=int(th["n"]), at=(time.strftime("%H:%M", time.localtime(at / 1000)) + " 에 ") if at else "")
    return out.replace(PH_GONE_N, f"보내면 {model} 이어 띄운다") if model else out


def _sheet(view, threads, recv):
    """받는 세션 시트 몸통(판단 23, 16절 19) — 흐름에 대화가 실리는 실(이 이슈에만 붙은 실)을 최근이 위로. 아래는 고른
    세션 열기 — 잠근 「전체 기록」(웹 터미널 단추는 이슈 #2395 에서 걷었다)."""
    reg = (view or {}).get("reg_rows")
    seen, rows = set(), []
    for t in reversed(threads or []):
        if not t.get("only") or not t.get("sid") or t["sid"] in seen:
            continue
        seen.add(t["sid"])
        if t.get("seam") == "expired":
            word = SHEET_EXPIRED
        else:
            word = sessionchat._status_word(sessionchat._reg_of(reg, t["sid"], t.get("bg") or ""))
        nm = f'{ui.esc(_name(t))} · {int(t["n"])}회차'
        up = sessionchat._reg_of(reg, t["sid"], t.get("bg") or "")
        at = "" if t.get("seam") == "expired" else (up or t.get("row") or {}).get("pc") or ""
        tail = pcmark.label(at if at and pcmark.far() else "") + f'<span class="stw">{ui.esc(pcmark.UNKNOWN if up and at and pcmark.lost_text(at) else word)}</span>'
        off = " off" if t.get("seam") == "expired" else ""
        on = t["sid"] == recv
        rows.append(f'<label class="r{off}"><input type="radio" name="tk-sid" value="{ui.esc(t["sid"])}"'
                    f'{" checked" if on else ""}><span class="nm">{nm}</span>{tail}</label>')
    full = (f'<span class="btn ghost" aria-disabled="true">{ui.icon("description")}전체 기록</span>'
            f'<span class="meta">{FULL_LOCKED}</span>')
    return (f'<h3>{SHEET_HEAD}</h3><div class="rs" role="radiogroup">{"".join(rows)}</div>'
            f'<h3>{SHEET_OPEN}</h3><div class="op">{full}</div>')


# ── 새 세션으로 넘어가기(이슈 #20300 판단 10·11·33·34) ───────────────────────────
# 지금 줄 글(공통 표 그대로) — 진행 셋은 (굵은 글, 덧글), 실패는 `fail` 갈래마다. `{o}` 는 옛 회차, `{m}` 은 새 회차 번호
FR_NOW = {"stopping": ("{o}회차를 끄는 중", "— 15초 안에 안 멈추면 관제소가 프로세스를 끝낸다"),
          "killing": ("{o}회차 프로세스를 끝내는 중", "— 멈춤 요청에 15초 동안 답이 없었다"),
          "launching": ("{m}회차 뜨는 중", "— 그사이 보낸 글은 {m}회차가 받는다")}
FR_FAIL = {"stop": ("{o}회차를 끄지 못했다",
                    "— 멈춤 요청도 프로세스 끝내기도 듣지 않았다. {m}회차는 안 띄웠고 쓴 글은 글 칸에 돌려놓았다"),
           "launch": ("{m}회차를 못 띄웠다", "— {why}. {o}회차는 껐다. 인계문과 쓴 글은 다음에 뜨는 세션이 받는다"),
           # 대화에서 보낸 글이 새 회차를 띄우다 실패했다(이슈 #20808) — 끈 세션도 인계문도 없다
           "round": ("{m}회차를 못 띄웠다", "— {why}. 쓴 글은 받아 뒀다 — 다시 띄우거나 글을 더 보내면 새 회차가 함께 읽는다"),
           # 끄기 전에 멈췄다(첨부 저장·일 띄우기, `forcerelay.FAIL_BEGIN`) — 아무것도 안 껐고 옛 세션은 그대로다
           "begin": ("새 세션으로 넘어가지 못했다", "— {why}. {o}회차는 끄지 않았다. 쓴 글은 글 칸에 돌려놓았다")}
FR_TO_SESSIONS = "세션 목록으로"
FR_RELAUNCH = "다시 띄우기"
FR_KEYS = ("st", "id", "n_old", "n_new", "fail", "why", "keep", "sec")     # 조각 뿌리 `data-fr` 에 싣는 칸


def _fr_replaces(fr):
    """넘기기 단계가 받는 세션 지금 줄을 갈아 끼우나 — 진행 중과 띄우기 실패(옛 세션이 꺼졌다). 끄기 실패·끄기 전 실패는 옛 세션이
    살아 있어 그 지금 줄(카드·멈춤 단추)을 그대로 두고 실패 줄을 그 아래에 붙인다."""
    return bool(fr) and (fr["st"] != "failed" or fr.get("fail") == "launch")


def _fr_block(fr):
    """조각 뿌리 `data-block` 의 넘기기 갈래 — 진행 중 `frelay`, 띄우기 실패 `frelay_fail`, 그 밖 ''(평소 종류)."""
    if not _fr_replaces(fr):
        return ""
    return "frelay_fail" if fr["st"] == "failed" else "frelay"


def _stage(conn, iid, threads, registry):
    """대화 면이 그릴 넘기기 단계(`forcerelay.stage_of`) — 띄우기 실패인데 이 이슈 실 가운데 등록부에 산 세션이 있으면 None. 60초 안에
    안 나타난 새 세션이 늦게 등록됐거나 사람이 세션을 붙였다 — 그 세션 행은 실패 앞에 적혀 「실패 뒤 세션 행」 조건으로는 못 걷는다
    (판단 34, 머리는 실제 상태를 말한다). 등록부를 못 읽었으면(None) 실패를 그대로 둔다."""
    fr = forcerelay.stage_of(conn, iid)
    if (fr and fr["st"] == "failed" and fr.get("fail") == "launch" and registry is not None
            and any(sessionchat._reg_of(registry, t["sid"], t["bg"]) for t in threads or ())):
        return None
    return fr


def _fr_n(v, add=0):
    return str(int(v) + add) if isinstance(v, int) and not isinstance(v, bool) else ""


def frelay_now_html(fr, to="", shut=""):
    """넘기기 단계의 지금 줄(`forcerelay.stage_of` 값 하나) — 진행 셋은 `.now[data-kind=frelay]` + 도는 `progress_activity` +
    `role="status"`, 실패는 `.now.bad[data-kind=frelay]` + `report_problem` + `role="alert"`. 끄기 실패는 「세션 목록으로」(그 옛 세션
    줄, `/sessions?s=<old_bg>`, 접두는 `ui.base()`), 띄우기 실패는 「다시 띄우기」(다른 PC 에 뜰 것이면 「<`to`> 에 다시 띄우기」, 거기에 지금 못 띄우면(`shut`) 단추 대신 그 까닭, `data-act="relaunch"` — ⋮ 「다시 띄우기」와 같은 숨은 폼
    `.tk-launchf` 를 보낸다). 굵은 글은 `.k`, 덧글은 `.d .txt` 다(제품 지금 줄 뼈대). 단추는 다른 지금 줄 단추(멈춤 등)와 같은
    `btn ghost` 다 — 큰 채운 단추를 늘리지 않는다(`tests/test_button_ratchet.py`)."""
    import issues       # 함수 안 — issues 가 이 모듈을 싣는다
    o = _fr_n(fr.get("n_old")) or _fr_n(fr.get("n_new"), -1)
    m = _fr_n(fr.get("n_new")) or _fr_n(fr.get("n_old"), 1)
    st = fr.get("st")
    if st != "failed":
        bold, rest = FR_NOW.get(st) or FR_NOW["stopping"]     # `asked`(인계문 짓기)는 끄기 바로 앞이다
        k, attrs, acts = f'<span class="k ink">{ui.icon("progress_activity")}', ' data-kind="frelay" role="status"', ""
        cls = "now"
    else:
        fail = fr.get("fail") if fr.get("fail") in FR_FAIL else "launch"
        bold, rest = FR_FAIL["round" if fail == "launch" and fr.get("round") else fail]
        k, attrs, cls = f'<span class="k bad">{ui.icon("report_problem")}', ' data-kind="frelay" role="alert"', "now bad"
        if fail == "stop":
            acts = (f'<span class="acts"><a class="btn ghost" href="{ui.base()}/sessions?s={ui.esc(fr.get("old_bg") or "")}">'
                    f'{ui.icon("arrow_right_alt")}{FR_TO_SESSIONS}</a></span>')
        elif fail == "launch" and not shut:
            acts = (f'<span class="acts"><button class="btn ghost" type="button" data-act="relaunch">{ui.icon("play_circle")}'
                    f'{ui.esc(issues.at_pc(FR_RELAUNCH, to))}</button></span>')
        else:
            acts = ""
    why = str(fr.get("why") or "").rstrip(". ") or "까닭을 모른다"
    text = rest.format(o=o, m=m, why=why)
    if not o:                         # 회차를 모른다(끄기 전 실패가 번호를 적기 전) — 번호 없는 글
        text = text.replace(". 회차는 끄지 않았다", ". 옛 세션은 끄지 않았다").replace(". 회차는 껐다", ". 옛 세션은 껐다")
    if st == "failed" and fail == "launch" and shut:
        text += f". {shut}"
    return (f'<div class="{cls}"{attrs}>{k}<b>{ui.esc(bold.format(o=o, m=m))}</b></span>'
            f'<span class="d"><span class="txt">{ui.esc(text)}</span></span>{acts}</div>')


def _swap_ok(conn, sid):
    """받는 세션의 모델을 뜬 채 바꿀 수 있나 — 받는 세션이 없으면(다음 회차 값) 참이고, 주인을 못 물으면 메뉴를 안 세운다."""
    return not sid or driver.shows(sid, "swap_model", False, conn)


def _model_data(conn, sid):
    """⋮ 「모델 바꾸기」가 읽는 모델 표(`driver.pick_data`, 이슈 #20644). 구동기를 API 로만 켜도 도는 Claude 세션은 그대로라, 받는
    세션이 Claude 인데 표에 Claude 줄이 없으면 앞에 더한다 — 없으면 그 세션의 모델을 고를 수 없다."""
    own = {r.name: r for r in driver.catalog("short")}
    # `short` 는 표에 없어도 첫 글자를 키워 보일 이름(`driver.label`)이다
    data = {**driver.pick_data(conn), "short": list(own)}
    if sid and not any(r[2] == driver.CLAUDE for r in data["rows"]) and driver.name_of(conn, sid) == driver.CLAUDE:
        names = driver.get(driver.CLAUDE).models().names        # 세션 모델만 그 차례로(haiku 는 뺀다)
        data["rows"] = [[n, own[n].label, own[n].driver, list(own[n].efforts)] for n in names] + data["rows"]
    return data


def _driver_attr(conn, sid):
    """조각 뿌리의 `data-driver` — 받는 세션의 구동기. 모델 시트가 그 구동기 밖 모델의 「지금 바꾸기」를 끈다. `_noswap_attr` 처럼
    다른 구동기를 안 실은 관제소는 아무것도 안 내고, 실은 관제소는 받는 세션이 없어도 빈 값을 낸다(`paint` 가 빠진 속성을 안 걷는다).
    Claude 를 안 켠 관제소는 모델 표(`data-models`)도 함께 낸다 — 표의 Claude 줄은 받는 세션에 달려 화면을 연 뒤에도 바뀐다."""
    try:
        if not driver.others():
            return ""
    except driver.DriverError:
        return ""
    models = "" if driver.CLAUDE in driver.enabled(conn) else _models_attr(_model_data(conn, sid)) + " "
    return f'data-driver="{ui.esc(driver.name_of(conn, sid) if sid else "")}" {models}'


def _models_attr(models):
    return f'data-models="{ui.esc(json.dumps(models, ensure_ascii=False, separators=(",", ":")))}"'


def _noswap_attr(swap_ok):
    """조각 뿌리의 `data-noswap`. 조각을 합치는 쪽(`web/sessionchat.js` `paint`)은 빠진 속성을 걷지 않으므로, 다른 구동기를 실은
    관제소는 바꿀 수 있는 세션에도 "0" 을 낸다. 안 실은 관제소는 아무것도 안 낸다(조각이 글자까지 같다)."""
    if not swap_ok:
        return 'data-noswap="1" '
    try:
        return 'data-noswap="0" ' if driver.others() else ""
    except driver.DriverError:
        return ""


def _driver_js():
    """다른 구동기의 대화를 다루는 조각 — 구동기 플러그인을 실은 관제소만 싣는다(안 실은 관제소의 페이지는 글자까지 같다)."""
    try:
        return f"<script>{ui.TALKDRIVER_JS}</script>" if driver.others() else ""
    except driver.DriverError:
        return ""


def frelay_attr(fr):
    """조각 뿌리 `data-fr` 값 — 단계가 있으면 `FR_KEYS` JSON, 없으면 빈 글(작업 7 JS 가 읽는다)."""
    if not fr:
        return ""
    return json.dumps({k: fr.get(k) for k in FR_KEYS}, ensure_ascii=False, separators=(",", ":"))


def parked_lines(iid, rows, fr, *, keys, files=None):
    """받아 둔 글 말풍선 줄 HTML 목록(`talkflow.build()["parked"]`) — 흐름 끝, 보내기 전 말풍선 앞에 선다. 열쇠는 보낸 뒤 서는 내 글
    줄과 같은 `m:<mid>`(올리는 중 말풍선이 그것을 보고 걷힌다)이고 꼴도 같은 말풍선이다(이슈 #20705). 상태 줄은 단계 동안 「{n}회차가
    뜨면 보냄」, 그 밖(띄우기 실패 뒤·단계 없음)은 「다음 회차가 뜨면 보냄」이고 그림은 취소다. 받아 둔 빼라는 글은 흐린 한 줄이다.
    `files` 는 `sessionchat.chat_files` 꼴."""
    m = _fr_n((fr or {}).get("n_new"))
    rows = [{**dict(r), "mid": str(r.get("mid") or f"c{int(r['id'])}")} for r in rows or ()]
    ctx = sessionchat.LogCtx(iid=iid, chats=rows, lads=transcript.ladders([], rows, alive=None, forwarding=True), files=files or {},
                             alive=None, keys=keys, card=True, relay_n=m if fr and fr["st"] != "failed" and m else None, root_tail=False)
    return [_with_attrs(_times(ln.html), f' id="m-{ui.esc(c["mid"])}" data-park="{int(c["id"])}"') for c in rows for ln in ctx.mine(c)]


def render_dock_pieces(conn, view, *, iid, threads, recv, lock, relay, now, keys, frelay=None, plain=False, card=None, away="", lost="", to="", shut="", pick="", nd=None, seat=("", "")):
    """받는 세션 쪽 바닥 조각(판정 C4) — 머리 칸(`.sc-headx`)·지금 줄 자리(`.sc-mid`)·statusline 값 줄(`.sc-subx`)·받는 세션
    칩(`.sc-whox`, #2291)·시트 몸통(`.sc-sheetx`)·탭 상태(`.sc-tabx`). 패널 JS 가 각 자리로 옮긴다.

    `view` 는 받는 세션의 `sessionchat.session_view(full=True)` 값(없으면 None), `threads` 는 `build` 의 실, `recv` 는 받는
    세션 sid, `lock` 은 `""`·`"none"`(받을 세션 없음)·`"expired"`(보관 지난 회차를 고름 — 판단 26), `relay` 는 인계 중
    지금 줄 값(`{"n": …}`, Task 9) 또는 None, `keys` 는 `render_items` 와 나눠 쓰는 `_Keys`. 아무것도 쓰지 않는다.
    `frelay`(`forcerelay.stage_of`, 이슈 #20300)가 있으면 지금 줄 자리에 `frelay_now_html` 이 선다 — 진행 중·띄우기 실패는 지금 줄을
    갈아 끼우고, 옛 세션이 살아 있는 실패(끄기·끄기 전)는 산 세션 지금 줄 아래에 붙는다(`_fr_replaces`).
    `plain`(일반 대화, 이슈 #20544)이면 쉬는 지금 줄이 `plain_rest` 의 글이고, 받는 세션 칩은 회차가 둘 이상일 때만 선다. `card`
    (`plain_card`)가 있으면 지금 줄은 그 안내다(`_card_now`). `away` 는 받는 세션의 PC 가 닿지 않는 까닭, `lost` 는 그 PC 의 산 목록이 안 올 때의
    글(`pcmark.lost_text`), `to` 는 다시 띄우면 뜰 다른 PC, `shut` 은 거기에 지금 못 띄우는 까닭, `pick` 은 지금 줄 밑에 설 끊긴 PC 의
    고르기다(`pclost_view.talk_box`). `nd`(`newround.Need`)가 있으면 잠금의 지금 줄을 비운다 — 글 칸 위 한 줄이 같은 말을 한다.
    `seat` 는 값 줄에 설 (세션이 도는 PC 의 이름, 다른 PC 에 보낸 시험의 글)이다(`_seat`, 이슈 #20908)."""
    th = next((t for t in reversed(threads or []) if recv and t.get("sid") == recv), None)
    fr_html = (frelay_now_html(frelay, to, shut) if frelay else "") + pick
    claude = driver.name_of(conn, recv) == driver.CLAUDE
    swap = _fr_replaces(frelay)
    if view is None or lock in LOCK_NOW:
        head = sessionchat.render_head("", "", keys)
        mid = _keyed(keys("mid"), "div", "sc-mid",
                     _card_now(card) if card else fr_html if swap else _idle_now("none", AWAY_NOW, lost or away) if away else fr_html if nd else _lock_now(lock if lock in LOCK_NOW else "none") + fr_html)
        sub = sessionchat.render_sub(keys)
        kind = _fr_block(frelay) if swap else "gone" if lock == "expired" else ""
    elif swap:
        nl = view["nl"]
        owait = sessionchat._owait_html(conn, view.get("pairs") or [], recv, view.get("reg_rows"), now)
        head = sessionchat.render_head("", owait, keys)
        mid = _keyed(keys("mid"), "div", "sc-mid", fr_html)
        sub = sessionchat.render_sub(keys, line=sessionchat.with_seat(
            sessionchat.statusline_line(recv, nl["kind"] != "gone", handle=_swap_ok(conn, recv), claude=claude), *seat))
        kind = _fr_block(frelay)
    else:
        nl = dict(view["nl"])
        if relay:
            nl = dict(relay, kind="relay")
        elif plain:
            nl["rest"] = plain_rest(view)
        owait = sessionchat._owait_html(conn, view.get("pairs") or [], recv, view.get("reg_rows"), now)
        head = sessionchat.render_head("", owait, keys)
        mid = sessionchat.render_mid(
            conn, nl, prow=view.get("prow"), now=now, keys=keys,
            killdata=sessionchat.kill_data(view.get("rows") or [], (view.get("chats") or []) + tracker.hold_chats(conn, iid, recv or ""), nl,
                                           sessionctl.stoppable(conn, recv)),
            late=view.get("late"), extra=fr_html)
        if lost and nl["kind"] == "unknown":
            mid = _keyed(keys("lost"), "div", "sc-mid", _idle_now("unknown", sessionchat.NOW_KIND["unknown"][2], lost) + fr_html)
        on = nl["kind"] != "gone"
        # 쉬는 일반 대화는 「세션이 끝났다」고 하지 않는다 — 꺼진 세션의 값 줄은 비운다(판단 12). 값 파일이 없다는 말도 안 한다.
        # 터미널에 켜져 있는 세션도 값 파일이 없다는 말을 안 한다 — 그 세션의 값 파일은 그 터미널 설정이 쓰는 것이라 없어도 이상이 아니다
        quiet = (nl.get("rest") and not on) or ((nl.get("rest") or (plain and nl.get("term"))) and sessionchat._statusline_mtime(recv) is None)
        sub = sessionchat.render_sub(keys, line=sessionchat.with_seat(
            "" if quiet else sessionchat.statusline_line(recv, on, handle=_swap_ok(conn, recv), claude=claude), *seat))
        kind = nl["kind"]
    who = _who_piece(None if plain and len(threads or []) < 2 else th, keys)
    sheet = _keyed(keys("sheet"), "div", "sc-sheetx", _sheet(view, threads, recv))
    tab = _keyed(keys("tab"), "div", "sc-tabx", tab_html(kind) if kind else "")
    return head + mid + sub + who + sheet + tab


# ── 이슈 한 벌 도장·기본 받는 세션(설계 6.6·6.8, 계획 실측 ①) ─────────────────
# 도장은 세션마다 부르던 `fragment_stamp` 를 이슈 한 벌로 다시 짰다 — #438(세션 84)에서 세션마다 `path_for`(없는 기록은 부를 때마다
# glob)와 SELECT 다섯을 하면 0.2초 간격의 44% 였다. 그래서 요청 하나가 쥐는 `memo` 에 기록 자리를 한 번 풀어 두고(없는 기록은 막 뜬
# 세션만 다시 찾는다), 세션 행·열린 잠금·이력 재료는 `PRAGMA data_version`(남의 연결이 커밋하면 바뀐다)이 그대로면 다시 읽지 않는다.

RESOLVE_FRESH_S = 600               # 기록이 없는 실을 회차마다 다시 찾는 나이(초) — 그보다 오래된 실은 요청 안에서 한 번만 찾는다
# 이 이슈 바뀜 일지(로그 고침·지움, 이슈 행 바뀜) — 전역 MAX(seq) 면 어느 이슈의 로그 한 줄이 열린 대화 면 모두를 깨운다(판정 C11)
_JOURNAL_SQL = ("SELECT MAX(seq) FROM search_journal WHERE (tbl='log' AND rid IN (SELECT id FROM issue_log WHERE issue_id=?1))"
                " OR (tbl IN ('issue','issue+logs') AND rid=?1)")


def _one(conn, sql, args):
    r = conn.execute(sql, args).fetchone()
    return tuple(r) if r is not None else ()


def _history(conn, iid, memo):
    """이력 재료(설계 6.6) — 이 이슈 한정 SQL 만. 결정은 상태별 요약까지(답하면 행 수·MAX(id) 가 그대로라서), 리포트는 판정 글
    길이까지, 후속 이슈(흐름의 「후속 등록」 줄)는 `parent_id` 로 센다. 세션 행은 `memo["rows"]` 의 지문이다. 읽기만 한다."""
    a = (int(iid),)
    return (
        [_one(conn, f"SELECT COUNT(*), MAX(id) FROM {t} WHERE issue_id=?", a)
         for t in ("issue_log", "issue_commit", "issue_file")],
        _one(conn, "SELECT COUNT(*), MAX(id), SUM(length(verdict)) FROM issue_report WHERE issue_id=?", a),
        [tuple(r) for r in conn.execute(
            "SELECT state, COUNT(*), MAX(id), SUM(id), MAX(answered_at) FROM issue_decision WHERE issue_id=?"
            " GROUP BY state ORDER BY state", a)],
        _one(conn, "SELECT COUNT(*), MAX(updated) FROM merge_request WHERE issue_id=?", a),
        _one(conn, _JOURNAL_SQL, a),
        [(ls["id"], ls["new_bg"]) for ls in memo["leases"]],
        _one(conn, "SELECT updated FROM issue WHERE id=?", a),
        _one(conn, "SELECT COUNT(*), MAX(id) FROM issue WHERE parent_id=?", a),
        hashlib.sha1(repr(memo["rows"]).encode()).hexdigest(),
    )


def _issue_rows(conn, iid, memo):
    """`data_version` 문턱 — 같은 연결에서 값이 그대로면 `memo` 의 세션 행·열린 잠금·이력 재료를 그대로 쓰고, 바뀌었으면 다시
    읽는다. `data_version` 은 연결 사이에 견줄 수 없어 연결 표(`id`)와 함께 둔다."""
    dv = (id(conn), conn.execute("PRAGMA data_version").fetchone()[0])
    if memo.get("dv") != dv:
        memo["dv"] = dv
        memo["rows"] = tracker.sessions_for(conn, iid)
        memo["leases"] = tracker.leases_open(conn, iid)
        memo["hist"] = _history(conn, iid, memo)
        memo["said"] = said_mod.stamp(conn)     # 말풍선 아래 「다르게 한 것」 줄(이슈 #20836)


def _path_fn(memo):
    """`memo["paths"]` 로 푸는 `path_for` — 모르는 sid 만 `transcript.path_for` 를 부른다."""
    paths = memo.setdefault("paths", {})
    return lambda s: paths[s] if s in paths else transcript.path_for(s)


def _resolve(memo, agents, registry, now):
    """세션 행마다 sid(`sessionchat.issue_sids` 와 같은 풀이, 못 풀면 "")와 기록 자리 — 처음 본 sid 는 `path_for` 로 한 번 풀고,
    기록이 없던 sid 는 행 `created` 가 `RESOLVE_FRESH_S` 안일 때만 다시 찾는다(막 뜬 세션의 기록은 30초쯤 뒤에 생긴다)."""
    paths = memo.setdefault("paths", {})
    sids = []
    for r in memo["rows"]:
        sid = next((s for s, _r in sessionchat.issue_sids([r], agents, registry)), "")
        sids.append(sid)
        if not sid:
            continue
        if sid not in paths or (paths[sid] is None and now - talkflow._epoch_ms(r["created"]) / 1000 < RESOLVE_FRESH_S):
            paths[sid] = transcript.path_for(sid)
    return tuple(sids)


def _threads(conn, iid, memo, agents, registry, now):
    """이 이슈의 실(`talkflow.threads`) — 세션 행·sid 풀이·기록 있음이 그대로면 `memo` 에 든 것을 그대로 쓴다."""
    _issue_rows(conn, iid, memo)
    sids = _resolve(memo, agents, registry, now)
    key = (memo["dv"], sids, tuple(bool(memo["paths"].get(s)) for s in sids))
    if memo.get("ths_key") != key:
        memo["ths"] = talkflow.threads(conn, iid, agents=agents, registry=registry, path_for=_path_fn(memo))
        memo["ths_key"] = key
    return memo["ths"]


def _away(ths, recv, registry):
    """→ `(받는 세션이 있는 다른 PC, 작성칸을 잠그는 까닭)`(이슈 #20676), 이 PC 의 것이거나 모르면 빈 글 둘. 등록부에 산 행이 있으면 그 행이 답이고, 끝난 세션은
    `sessguard.home_pc` 다(다른 PC 의 거울이 없으면 DB 를 안 연다). 닿는 PC 면 까닭이 빈 글이고, 화면은 이 PC 의 세션과 같다."""
    if not recv or registry is None:
        return "", ""
    bg = next((t["bg"] for t in reversed(ths or []) if t.get("sid") == recv), "")
    row = sessionchat._reg_of(registry, recv, bg)
    try:
        pc = row.get("pc") or "" if row else sessguard.home_pc(recv, bg)
    except sessguard.RegistryError:
        return "", ""
    return pc, pcmark.talk_why(pc)


def _seat_facts(conn, iid, memo, now):
    """세션이 도는 PC 를 말할 재료(이슈 #20908) → (`pcmark.Where`, 이 이슈의 세션이 보낸 도는 시험들). 도장과 그리기가 함께 읽고, DB 가 바뀐 때만 다시 묻는다.
    도는 실행이 하나도 없으면 시험 줄을 안 짓는다."""
    if memo.get("seat_dv") != memo["dv"]:
        where, runs = pcmark.where(conn), []
        if where.sent and conn.execute("SELECT 1 FROM pc_run WHERE state IN ('queued','running') AND caller='session' LIMIT 1").fetchone():
            line = linestate.safe(conn, now)
            runs = [r for i in memo["ids"] for r in linewords.sent_runs(i, line)] if line else []
        memo["seat"], memo["seat_dv"] = (where, runs), memo["dv"]
    return memo["seat"]


def _seat(facts, pc):
    """→ (대화에 설 PC 이름, 다른 PC 에 보낸 시험의 글). `pc` 는 받는 세션이 있는 다른 PC 이고 관제소 PC 면 빈 글이다."""
    where, runs = facts
    return where.talk_name(pc), linewords.sent_text(runs, pc or where.hub, "talk")


def _relaunch(conn, iid, registry, now):
    """→ (대화 ⋮ 의 띄우기 갈래(`talkacts.relaunch_kind`), 그 회차가 뜰 다른 PC, 거기에 지금 못 띄우는 까닭). 까닭이 있으면 갈래가 비어 메뉴에 줄이 없다."""
    kind = talkacts.relaunch_kind(conn, iid, tracker.get(conn, iid), registry=registry, now=datetime.datetime.fromtimestamp(now))
    try:
        pc = sessguard.launch_pc(conn, iid) if kind and pcmark.far() else ""
    except sessguard.RegistryError:
        pc = ""
    shut = pcmark.talk_why(pc)
    return "" if shut else kind, pc, shut


def _away_stamp(ths, recv, registry):
    """도장에 드는 몫 — 받는 세션의 PC 와 그 PC 가 끊긴 시간(1분 안은 10초, 그 뒤는 분)이나 길이 닫힌 까닭. 산 세션이 없으면
    지금 일을 못 시키는 PC 들도 든다. 다른 PC 가 없으면 빈 튜플이라 도장이 앞과 같다."""
    th = next((t for t in reversed(ths or []) if recv and t.get("sid") == recv), None)
    row = sessionchat._reg_of(registry, recv, th["bg"]) if th else None
    pc = (row.get("pc") if row else (th["row"] or {}).get("pc") if th else "") or ""
    seen = getattr(registry, "pcs", None)          # 등록부를 읽을 때 본 거울 폴더 — 다른 PC 가 없으면 또 안 본다
    off = () if row or seen is not None and all(p == mirror.LOOP for p in seen) else pcmark.shut()
    return ((("pc", pc, pcmark.tick(pc)),) if pc else ()) + ((("shut", *off),) if off else ())


def _alive(t, registry, agents):
    """그 실이 지금 사나 — 등록부 행이 정본이고, 등록부를 못 읽었으면(None) agents 의 pid 로 본다(`session_view` 와 같은 판단)."""
    row = sessionchat._reg_of(registry, t["sid"], t["bg"])
    return bool(row) if row is not None else sessionchat.is_live(t["sid"], agents)


def default_sid(conn, iid, threads, *, registry, agents, leases=None):
    """기본 받는 세션 → `(sid, lock)`(설계 6.7·6.8, 판단 26). 차례: 열린 잠금의 `new_bg` 실이 풀리면 그 sid(인계 중 받는 세션을
    새 세대로 못 박는다) · 등록부에 산 행이 있는 가장 새 실 · 흐름에 대화가 실리는(이 이슈에만 붙고 보관 지나지 않은) 가장 새 실
    · 가장 새 실. 실이 없으면 `("", "none")`, 고른 실이 보관 지났으면 `(sid, "expired")`(입력칸 잠금), 아니면 `(sid, "")`.
    `leases` 는 이미 읽은 열린 잠금(없으면 읽는다). 읽기만 한다."""
    ths = list(threads or [])
    if not ths:
        return "", "none"
    leases = tracker.leases_open(conn, iid) if leases is None else leases
    pick = None
    for ls in reversed(leases):
        pick = next((t for t in reversed(ths) if ls["new_bg"] and t["bg"] == ls["new_bg"] and t["sid"]), None)
        if pick is not None:
            break
    if pick is None:
        pick = next((t for t in reversed(ths) if t["sid"] and _alive(t, registry, agents)), None)
    if pick is None:
        pick = next((t for t in reversed(ths) if t["only"] and t["seam"] != "expired"), None)
    if pick is None:
        pick = ths[-1]
    return pick["sid"], ("expired" if pick["seam"] == "expired" else "")


# ── 인계 중(설계 6.7, 계획 Task 9) ────────────────────────────────────────────
# 새 세대 기록 머리에서 첫 턴을 찾는 조각 크기 — 작은 것부터 읽고, 못 찾았는데 파일이 더 크면 다음 크기로 넓힌다. 발사 글은 기록
# 첫 줄이라 대개 첫 조각에서 끝난다
RELAY_HEAD = (64 * 1024, transcript.TAIL_BYTES)


def _first_turn_read(path):
    """기록에 첫 턴을 연 user 행(`transcript.turns` 의 `"tail"` 이 아닌 턴)이 있나 — 깨우기 일(`sessionwake`)이 깨운 세션의 첫
    읽음을 기록 행으로 보는 꼴과 같다(시간으로 가르지 않는다). 파일 머리만 읽는다. 읽을 수 없으면 False."""
    try:
        with open(path, "rb") as f:
            for cap in RELAY_HEAD:
                f.seek(0)
                data = f.read(cap)
                if any(t["key"] != "tail" for t in transcript.turns(transcript._rows(data.split(b"\n")))):
                    return True
                if len(data) < cap:
                    return False
    except OSError:
        return False
    return False


def relay_of(conn, iid, threads, *, registry):
    """인계 중이면 `{"lease": 잠금 행, "new_sid": 새 세대 sid 또는 "", "n": 새 회차 번호}`, 아니면 None. 이 이슈 열린 잠금
    (`tracker.leases_open`, 종류 무관 — 결정 11) 가운데 마지막 것의 `new_bg` 실이 없거나 그 기록에 첫 턴을 연 user 행이 아직
    없으면 인계 중이다. 새 세대 sid 는 실의 sid, 실이 sid 를 못 풀었으면 등록부(`registry`, 행 목록 또는 None)의 bg 로 푼다.
    실이 아직 없으면 회차 번호는 마지막 실 다음이다. 읽기만 한다."""
    leases = tracker.leases_open(conn, iid)
    if not leases:
        return None
    ls = leases[-1]
    ths = list(threads or [])
    t = next((t for t in reversed(ths) if ls["new_bg"] and t["bg"] == ls["new_bg"]), None)
    if t is not None and t.get("path") and _first_turn_read(t["path"]):
        return None
    sid = (t or {}).get("sid") or next((str(r.get("sid") or "") for r in registry or ()
                                        if ls["new_bg"] and r.get("bg") == ls["new_bg"]), "")
    n = t["n"] if t is not None else (ths[-1]["n"] + 1 if ths else 1)
    return {"lease": ls, "new_sid": sid, "n": n}


def _relay_for(relay, threads, recv, lock):
    """받는 세션 쪽 인계 중 판정 → `(지금 줄 relay 값 또는 None, lock)`. 받는 세션이 잠금의 옛 세대나 새 세대일 때만 지금 줄을
    바꾼다. 새 세대의 기록이 아직 없어 실이 「보관 지남」으로 잠겼으면 그 잠금은 푼다 — 뜨는 중이지 지난 회차가 아니다.
    `render_flow`·`tab_state`·`render_page` 가 같은 판정을 쓴다."""
    if relay is None or not recv:
        return None, lock
    th = next((t for t in reversed(threads or []) if t["sid"] == recv), None)
    ls = relay["lease"]
    if th is None or not th["bg"] or th["bg"] not in (ls["old_bg"], ls["new_bg"]):
        return None, lock
    return relay, ("" if lock == "expired" and th["bg"] == ls["new_bg"] else lock)


def _recv(conn, iid, memo, sid, agents, registry, now):
    """받는 세션 → `(실, sid, lock)` — 요청의 `sid` 가 이 이슈 실이면 그것(보관 지났으면 잠금), 아니면 `default_sid`."""
    ths = _threads(conn, iid, memo, agents, registry, now)
    t = next((t for t in reversed(ths) if sid and t["sid"] == sid), None)
    if t is not None:
        return ths, sid, ("expired" if t["seam"] == "expired" else "")
    recv, lock = default_sid(conn, iid, ths, registry=registry, agents=agents, leases=memo["leases"])
    return ths, recv, lock


def flow_stamp(conn, iid, *, sid, frm, before, session, registry, agents, memo, now=None, compact=False):
    """흐름 조각 도장(설계 6.6) → `"{받는 세션 상태 머리}|{sha1 16}"`. 같은 도장이면 같은 조각이다 — 기다리는 요청이 0.2초마다
    다시 잰다. 머리는 받는 세션의 등록부 `status`(산 행 없음 `-`, 등록부를 못 읽음 `?`)라 `wait_fragment` 가 busy→idle 을 읽는다.

    재료: 요청 인자 넷 · 받는 세션과 잠금 · 이 이슈 실 sid 들의 등록부 `status`·`status_at` · 있는 기록의 `(mtime_ns, size)`
    (`memo["paths"]`) · 이슈 한 벌 SELECT(대화 행 집계와 상태 요약, `session_ctl` 의 `sid IN (…)`, `perm_ask` 한 번) · 산 실마다
    서브에이전트(자기 작업을 기다리는 것까지)·멈춤 표식 · 깨우기 일 판 번호 · 답을 본 것과 그 설정(`talkpair.stamp`) · 받는 세션의 agents `state` · 이력 묶음(`data_version` 이 그대로면 `memo`).
    **아무것도 쓰지 않는다** — `memo` 는 요청 하나의 메모리다. `now` 는 epoch 초(기본 지금).

    `compact`(조수 창 모드, 이슈 #20243 판단 55)면 도구가 움직이는 재료(기록 파일·산 실 표식·상태 줄)를 빼고 그 대신 창 조각의 흐름 줄
    글을 잰다 — 도구 줄만 늘면 도장이 그대로라 기다리는 창 GET 이 같은 조각을 다시 보내지 않는다. 흐름은 싼 재료가 바뀐 회차에만
    짓고(`memo["compact"]`), 그 흐름과 그린 줄은 같은 요청의 `render_flow` 가 다시 쓴다(두 번 그리지 않는다)."""
    import limitcase                        # 늦은 import — 판정 모듈이 limitwake·acctroom 을 싣는다
    now = time.time() if now is None else now
    ths, recv, lock = _recv(conn, iid, memo, sid, agents, registry, now)
    paths = memo["paths"]
    sids = list(dict.fromkeys(t["sid"] for t in ths if t["sid"]))
    files = []
    for s in sids:
        p = paths.get(s)
        if not p:
            continue
        try:
            st = os.stat(p)
            files.append((s, st.st_mtime_ns, st.st_size))
        except OSError:
            paths[s] = None                 # 옮겨졌거나 지워졌다 — 다음 회차는 막 뜬 실이면 다시 찾는다
            files.append((s, 0, 0))
    regs, lives = [], []
    for t in ths:
        if not t["sid"]:
            continue
        row = sessionchat._reg_of(registry, t["sid"], t["bg"])
        regs.append((t["sid"], str((row or {}).get("status") or ""), int((row or {}).get("status_at") or 0)))
        if _alive(t, registry, agents):
            p = paths.get(t["sid"])
            lives.append((t["sid"], transcript.subagent_stamp(p) if p else (), bgtasks.wait_stamp(p) if p else (),
                          sessionctl.stamp(t["sid"])))
    # 흐름은 팀으로 올리기 전후 번호(`tracker.talk_ids`)의 글을 함께 그린다 — 도장도 같이 본다. 번호는 DB 가 바뀐 때만 다시 묻는다
    if memo.get("ids_dv") != memo["dv"]:
        memo["ids"], memo["ids_dv"] = tracker.talk_ids(conn, iid), memo["dv"]
        memo["pair_stamp"] = talkpair.stamp(conn, iid, memo["ids"])      # 답을 본 것과 두 설정(이슈 #20883)
    ids = memo["ids"]
    own = f"issue_id IN ({','.join('?' * len(ids))})"
    chats = (_one(conn, f"SELECT COUNT(*), MAX(updated), MAX(id) FROM issue_session_chat WHERE {own}", ids),
             [tuple(r) for r in conn.execute(f"SELECT state, COUNT(*), SUM(id) FROM issue_session_chat WHERE {own}"
                                             " GROUP BY state ORDER BY state", ids)],
             # 보내기 전 글의 보낼 시각(이슈 #20289)과 글끼리의 관계(이슈 #20705) — 같은 초에 그것만 바뀌면 위 둘은 그대로다
             sessionchat.links_stamp(conn, iid, ids=ids))
    ctls = ()
    if sids:
        marks = ",".join("?" * len(sids))
        ctls = (_one(conn, f"SELECT MAX(id), MAX(updated) FROM session_ctl WHERE sid IN ({marks})", sids),
                [tuple(r) for r in conn.execute(f"SELECT state, COUNT(*), SUM(id) FROM session_ctl WHERE sid IN ({marks})"
                                                " GROUP BY state ORDER BY state", sids)])
    perms = sessionchat.perm_stamp(conn, sids, now)
    th = next((t for t in reversed(ths) if recv and t["sid"] == recv), None)
    mine = sessionchat._reg_of(registry, recv, th["bg"] if th else "") if recv else {}
    head = "?" if mine is None else (str(mine.get("status") or "") if mine else "-")
    closed = closed_temp(tracker.get(conn, iid))         # 닫힌 임시 조수의 잠금(이슈 #20111 결정 35) — 대화 행은 `chats` 가 이미 센다
    # 꺼진 세션의 폴더가 지워지면 글 칸의 말이 바뀐다(이슈 #20808) — 워크트리는 머지 몇 분 뒤에 지워진다
    if not mine and recv and paths.get(recv):
        import newround                # 늦은 import — `_round_need` 와 같다
        lock = (lock, newround.folder_gone(recv))
    parts = ((sid, frm, before, session), (recv, lock, closed), regs, files, chats, ctls, perms, lives, sessionwake.version(),
             sessionchat.state_stamp(conn, iid, sessionchat._agent_of(recv, agents), path=paths.get(recv), registry=registry), memo["hist"],
             sessionchat.statusline_key(recv) if recv else None,
             # 받는 세션의 계정 한도(이슈 #20289) — 사용량이 돌아오면 `data-lim` 과 메뉴·안내가 바로 바뀌게
             _limit_held(conn, recv, now, memo),
             # 넘기기 단계(이슈 #20300) — 이슈 단위 행(`sid=''`)이라 위 `ctls` 에 안 든다
             forcerelay.stamp(conn, iid),
             # 계정 스냅숏·깨우기 상태 파일(이슈 #20290) — 한도 지금 줄의 판정(`limitcase`)이 읽는다. 스냅숏만 바뀌어도 지금 줄을 다시
             # 그린다 — 한도·로그인 끊김으로 선 실이 있을 때만(리뷰 m3, 5분마다 다시 쓰는 스냅숏이 모든 대화를 다시 그리지 않게).
             # 맨 끝에 둔다 — 창 모드 `steady` 가 앞 칸을 번호로 집는다
             limitcase.files_key() if _limit_shown(files, paths) else None,
             # 찾아 둔 커밋 — 대화가 커밋하면 배경 훑기(`commits.rescan`, 이슈 #20544)가 턴 중에도 채운다. 커밋 줄이 그때 선다
             tuple(r["sha"] for r in commits.remembered(iid)),
             # 회차마다 세션 목록이 뭐라 하나 — 끈 직후에는 목록 캐시가 비어(모름) 「n회차 끝남」이 못 서고(`timeline.round_ends`), 채워지면
             # 선다. 모름과 없음을 가르지 않으면 도장이 그대로라 그 줄이 새로 열 때까지 안 선다
             None if agents is None else [str((agents.get(t["bg"]) or {}).get("state") or "") for t in ths if t["bg"]])
    parts += (memo.get("said"),)                   # 맨 끝 — 창 모드 `steady` 가 앞 칸을 번호로 집는다(이슈 #20836)
    if is_plain(tracker.get(conn, iid)):           # 이슈 없는 대화 — 못 띄움·여유 기다림·거둠(이슈 #20544)
        parts += (_card_stamp(conn, iid, memo),)
    parts += (calllog.stamp(conn, iid, ids=ids),)  # 통화 기록(이슈 #20871)
    parts += (memo["pair_stamp"],)
    away = _away_stamp(ths, recv, registry)
    if away and away[0][0] == "pc" and away[0][2]:
        away += (pclost_view.mark(conn, away[0][1], iid),)
    where, runs = _seat_facts(conn, iid, memo, now)
    if where.hub or runs:              # 세션이 도는 PC 의 이름과 보낸 시험(이슈 #20908) — 등록한 다른 PC 가 없으면 도장이 앞과 같다
        away += (("seat", where.hub, where.talk, [r["talk"] + r["pc"] for r in runs]),)
    parts += away
    if compact:
        cheap = repr(parts)
        hit = memo.get("compact")
        if hit is None or hit[0] != cheap:
            f = talkflow.build(conn, iid, frm=frm, before=before, session=session, recv=recv, agents=agents, registry=registry,
                               now=now, path_for=_path_fn(memo), relay=relay_of(conn, iid, ths, registry=registry), compact=True)
            keys = sessionchat._Keys()
            items = render_items(iid, f, token="", keys=keys)
            steady = (parts[0], parts[1], regs, chats, ctls, perms, parts[8], parts[9], memo["hist"], parts[12], parts[13], parts[14],
                      "".join(items), sessionchat.sa_tail(f["views"].get(recv)), *away)     # 끝줄은 줄이 아니라 뿌리에 있다
            if chatstt.ready() and not closed:      # 음성 대화의 `data-said-at`(이슈 #20349) — 턴 끝 줄은 창에 안 실려 줄만으로는 안 바뀐다
                steady += (f.get("said"),)
            # 흐름 끝의 짝(이슈 #20883) — 본 것과 설정은 짝에 안 드러나는 때가 있어(앞 글을 본 것) 도장 몫도 함께 둔다. 맨 끝에 둔다
            pair = talkpair.last(conn, iid, ths, registry=registry)
            steady += (memo["pair_stamp"], _pair_html(conn, iid, pair, now))
            # 그린 줄과 그때의 열쇠 수도 둔다 — 같은 요청의 `render_flow` 가 줄을 다시 그리지 않는다(첫 그리기가 같은 새 `_Keys` 로 돈다)
            hit = memo["compact"] = (cheap, hashlib.sha1(repr(steady).encode()).hexdigest()[:16], f, tuple(items), dict(keys.seen),
                                     pair)
        return f"{head}|{hit[1]}"
    return f"{head}|{hashlib.sha1(repr(parts).encode()).hexdigest()[:16]}"


LIM_TTL = 30                       # 한도 판정을 다시 재는 간격(초) — 기록이 그대로여도 계정 사용량은 바뀐다
_SHOWN_CACHE = {}                  # 기록 자리 → ((mtime_ns, 크기), 마지막 assistant 줄이 한도·로그인 끊김인가)


def _limit_shown(files, paths):
    """이 이슈 실 가운데 기록 끝이 한도·로그인 끊김(`transcript.limit_case`)인 실이 있나 — 흐름 도장이 계정 파일 도장을 섞을지
    가른다. `files` 는 도장의 `(sid, mtime_ns, 크기)`, 판정은 기록 자리와 그 둘로 캐시한다(기록이 그대로면 꼬리를 다시 안 읽는다)."""
    for s, mt, size in files:
        p = paths.get(s)
        if not p or not size:
            continue
        hit = _SHOWN_CACHE.get(p)
        if hit is None or hit[0] != (mt, size):
            try:
                val = transcript.limit_case(transcript.tail_rows(p)) is not None
            except Exception:       # noqa: BLE001 — 못 읽으면 한도로 치지 않는다(도장만 덜 움직인다)
                val = False
            if len(_SHOWN_CACHE) > 256:
                _SHOWN_CACHE.clear()
            hit = _SHOWN_CACHE[p] = ((mt, size), val)
        if hit[1]:
            return True
    return False
_LIM_CACHE = {}                    # 받는 세션 sid → ((sid, 기록 mtime·크기, 시간 칸), 판정)


def _limit_held(conn, recv, now, memo):
    """받는 세션이 계정 한도로 서 있고 여유가 없나(`chatsched.limit_held`, 이슈 #20289 빈칸 8) — 조각 뿌리 `data-lim` 과 흐름 도장이
    함께 읽는다. 받는 세션이 없거나 판정이 깨지면 거짓(막아 둘 근거가 없다 — `chatsched.limit_held` 와 같은 쪽). 기다리는 요청이 도장을
    0.2초마다 다시 재므로 (기록 mtime·크기, `LIM_TTL` 초 칸)이 같으면 앞 판정을 쓴다. 기록 자리는 이 요청 메모로 푼다."""
    if not recv:
        return False
    if "lim" in memo and memo["lim"][0] == (recv, now):
        return memo["lim"][1]
    path = _path_fn(memo)(recv)
    try:
        st = os.stat(path) if path else None
        fk = (st.st_mtime_ns, st.st_size) if st else None
    except OSError:
        fk = None
    key = (recv, fk, int(now // LIM_TTL))
    hit = _LIM_CACHE.get(recv)
    if hit is not None and hit[0] == key:
        val = hit[1]
    else:
        import chatsched        # 함수 안 — chatsched 가 talkview 를 함수 안에서 싣는다
        try:
            val = bool(chatsched.limit_held(conn, recv, now, path_for=_path_fn(memo)))
        except Exception:       # noqa: BLE001 — 사용량 스냅숏·기록을 못 읽으면 한도로 치지 않는다
            val = False
        if len(_LIM_CACHE) > 256:
            _LIM_CACHE.clear()
        _LIM_CACHE[recv] = (key, val)
    memo["lim"] = ((recv, now), val)
    return val


def open_decs_attr(conn, iid):
    """조각 뿌리의 `data-decs="<열린 결정 id>,…"`(밀어 둔 것 포함, id 오름차순) — 펴 둔 결정 카드가 다른 기기·탭에서 답한(또는 다시
    연) 결정을 알아채는 재료다(이슈 #20252, `web/deccard.js` `driftOf`). 흐름 줄의 `a[data-dec]` 는 불러온 창 안의 물음만 있어 못 쓴다.
    결정이 답해지면 도장(`_history` 의 결정 상태별 요약)이 바뀌어 새 조각이 오니 따로 묻는 고리가 없다. 늘 싣는다(빈 값도).
    팀으로 올라간 옛 번호면 카드 조각과 같은 행(`_moved_rows`)에서 센다 — 둘이 어긋나면 카드가 조각마다 다시 받는다."""
    ids = [str(r["id"]) for r in _open_decs(conn, iid)]
    return f'data-decs="{",".join(ids)}" '


def _open_decs(conn, iid):
    """열린 결정 행(`id`·`title`·`options`, id 오름차순). 팀으로 올라간 옛 번호면 카드와 같은 행(`_moved_rows`)이다."""
    moved = _moved_rows(conn, iid)
    if moved:
        return sorted((r for r in moved[1] if r["state"] == "open"), key=lambda r: r["id"])
    return [dict(r) for r in conn.execute(
        "SELECT id, title, options FROM issue_decision WHERE issue_id=? AND state='open' ORDER BY id", (int(iid),))]


def _pair_html(conn, iid, pair, now):
    """흐름 끝의 짝의 그릇(`talkpair_view.box`) — 열린 결정은 답이 아직인 짝에서만 센다."""
    ndec = len(_open_decs(conn, iid)) if pair and pair["st"] in talkpair_view.PENDING else 0
    return talkpair_view.box(pair, ndec=ndec, now=now)


def decsay_attr(conn, iid):
    """음성 대화가 들려줄 결정(이슈 #20349, 판단 32) — `data-decsay='{"n":수,"q":"<가장 최근 물음>","r":"<권장 보기 머리>"}'`.
    열린 결정이 없으면 빈 글. `r` 은 「(권장」 이 붙은 보기의 「 — 」 앞 머리이고 그런 보기가 없으면 빈 글이다."""
    rows = _open_decs(conn, iid)
    if not rows:
        return 'data-decsay="" '
    opts = tracker.decision_options(rows[-1])
    rec = "" if tracker.is_page_opts(opts) else next((o for o in opts if decisions._REC_RE.search(o)), "")
    head = decisions._REC_RE.sub("", rec, count=1).split(" — ")[0].strip()
    say = json.dumps({"n": len(rows), "q": rows[-1]["title"], "r": head}, ensure_ascii=False)
    return f'data-decsay="{ui.esc(say)}" '


GIVEN_MAX = 20                     # 조각에 싣는 「임시 조수에게 줌」 행 수(최근 것부터) — 보낸 기기가 기다리는 것은 방금 준 글이다


def _given_attr(conn, iid):
    """조수 대화 조각의 `data-given="<mid>:<자식> …"` — 임시 조수에게 준 행(최근 `GIVEN_MAX`). 없으면 빈 글(속성 없음)."""
    rows = conn.execute("SELECT mid, child_id FROM issue_session_chat WHERE issue_id=? AND state='given' AND child_id IS NOT NULL"
                        " ORDER BY id DESC LIMIT ?", (int(iid), GIVEN_MAX)).fetchall()
    pairs = " ".join(f"{r['mid']}:{int(r['child_id'])}" for r in rows if r["mid"])
    return f'data-given="{ui.esc(pairs)}" ' if pairs else ""


# ── 흐름 조각·탭 상태 ─────────────────────────────────────────────────────

def render_flow(conn, iid, *, sid, frm="", before="", session="", token, agents, registry, reg_err="",
                stamp_in="", can_wait=True, now=None, memo=None):
    """GET /issues/<id>/talk/flow → (코드, HTML 조각). **아무것도 쓰지 않는다**(`commits.discover` 도 안 부른다).

    도장(`flow_stamp`)이 `stamp_in` 과 같으면 (304, ''). 아니면 `talkflow.build` → `.sc-frag` 하나 — 바닥 조각(`render_dock_pieces`)
    과 `.sc-log` 안 흐름 줄(`render_items`)이 열쇠를 나눠 쓴다. 흐름 상자 바로 뒤에 마지막 내 글과 답의 그릇(`talkpair_view.box`)이 선다. `sid` 가 비었거나 이 이슈 실이 아니면 `default_sid` 로 받는다.
    없는 이슈나 이 이슈 실이 아닌 `session` 은 404. 등록부를 못 읽었으면(`registry` None) 흐름 위에 「세션 상태를 못 물어봤다」
    한 줄 — 「상태 모름」이 「멈췄다」로 읽히지 않게(#746 I4). `memo` 는 기다리는 요청이 도장과 함께 쥐는 이슈 한 벌이다.
    인계 중(`relay_of`)이고 받는 세션이 잠금의 옛·새 세대면(`_relay_for`) 지금 줄은 「다음 회차 뜨는 중」, `data-block="relay"`.
    새 세션으로 넘어가기 단계(`forcerelay.stage_of`, 이슈 #20300)는 뿌리 `data-fr`(JSON, 없으면 빈 글)·`data-block`
    (`frelay`·`frelay_fail`)·지금 줄(`frelay_now_html`)로, 받아 둔 글은 흐름 끝 말풍선(`parked_lines`)으로 그린다."""
    now = time.time() if now is None else now
    memo = {} if memo is None else memo
    issue = tracker.get(conn, iid)
    if issue is None:
        return 404, ""
    ths, recv, lock = _recv(conn, iid, memo, sid, agents, registry, now)
    if session and not any(t["sid8"] == session for t in ths):
        return 404, ""
    st = flow_stamp(conn, iid, sid=sid, frm=frm, before=before, session=session, registry=registry, agents=agents,
                    memo=memo, now=now, compact=ui.secwin_on())
    if stamp_in and stamp_in == st:
        return 304, ""
    relay = relay_of(conn, iid, ths, registry=registry)
    now_relay, lock = _relay_for(relay, ths, recv, lock)
    # 새 세션으로 넘어가기 단계(이슈 #20300) — 진행 중·띄우기 실패면 뿌리 `data-block` 이 `frelay`·`frelay_fail` 이고 지금 줄이 단계를
    # 말한다. 넘기는 동안 뜬 새 세션 행은 아직 기록이 없어도 「보관 지남」 잠금이 아니다
    fr = _stage(conn, iid, ths, registry)
    fr_block = _fr_block(fr)
    if fr_block and lock == "expired":
        lock = ""
    # 조수 창 모드(이슈 #20243 판단 55)는 사람 몫 줄만 싣는다 — 흐름 GET 이 `chrome=0&secwin=1` 을 실어 온다(`web/sessionchat.js`)
    hit = memo.get("compact") if ui.secwin_on() else None      # 창 모드 도장이 방금 지은 흐름(`flow_stamp`) — 같은 회차라 다시 안 짓는다
    f = hit[2] if hit else talkflow.build(conn, iid, frm=frm, before=before, session=session, recv=recv, agents=agents,
                                          registry=registry, now=now, path_for=_path_fn(memo), relay=relay, compact=ui.secwin_on())
    plain = is_plain(issue)
    card = plain_card(conn, iid, ths, now) if plain else None
    if plain:
        f["place"] = plain_place(conn, issue)
    keys = sessionchat._Keys()
    if hit:                                  # 창 모드 도장이 같은 흐름을 이미 그렸다 — 줄과 열쇠 수를 이어 받는다
        items = list(hit[3])
        keys.seen = dict(hit[4])
    else:
        items = render_items(iid, f, token=token, keys=keys)
    view = f["views"].get(recv) if recv else None
    # 보내기 전 말풍선(이슈 #20289 판 2, 판단 9~13) — 흐름 끝(지금 줄 바로 위). 받는 세션이 계정 한도인지(`data-lim`)가 메뉴의
    # 「계정 여유가 생기면」·노랑 띠와 예약 말풍선 덧말·글 칸 안내를 가른다(빈칸 8)
    lim = _limit_held(conn, recv, now, memo)
    parked = f.get("parked") or []
    if parked:          # 받아 둔 글(이슈 #20300) — 흐름 끝, 보내기 전 말풍선 앞
        items.extend(parked_lines(iid, parked, fr, keys=keys, files=sessionchat.chat_files(conn, iid, parked)))
    # 받아쓰는 음성(이슈 #20347) — 받아 둔 글 뒤, 보내기 전 말풍선 앞
    if f.get("stt"):
        items.extend(_voice_lines(conn, iid, f["stt"], keys, now))
    pre = f.get("pre") or []
    if pre:
        items.extend(chatsched_view.pre_lines(iid, pre, keys=keys, now=datetime.datetime.fromtimestamp(now), lim=lim,
                                              files=sessionchat.chat_files(conn, iid, pre)))
    if registry is None:
        raw = f' title="원문: {ui.esc(reg_err)}"' if reg_err else ""
        items.insert(0, _keyed(keys("alert"), "div", "sc-alert info",
                               f'<div class="h">{ui.icon("priority_high")}{sessionchat.ASK_FAIL[0]}</div>'
                               f'<div class="meta"{raw}>{sessionchat.ASK_FAIL[1]}</div>', ' role="alert"'))
    lock = lock or ("" if view is not None else "none")
    # 이어 띄울 수 없는 대화(이슈 #20808) — 글 칸은 열려 있고 보내면 새 회차가 뜬다. 새 회차도 못 띄우면 그 까닭으로 잠근다
    nd = None if plain else _round_need(conn, iid, issue, f["threads"], recv, registry)
    rounding = bool(fr_block and fr.get("round"))
    # 다른 PC 의 세션(이슈 #20676) — 닿으면 이 PC 의 것과 같다. 닿지 않는 PC 에서 돌던 것이면 마지막 값으로 「작업 중」이라 하지 않는다(답할 수 있는
    # 카드는 둔다). 끊기기 앞에 끝난 세션은 끝난 것이다
    pc, away_why = ("", "") if card else _away(f["threads"], recv, registry)
    lost = pcmark.lost_text(pc) if pc else ""
    seat = _seat(_seat_facts(conn, iid, memo, now), pc) if view is not None and not card else ("", "")
    if lost and view is not None and view["mine_reg"] and view["nl"]["kind"] not in ("card", "perm"):
        view = dict(view, nl={"kind": "unknown"})
    if pc and view is not None:
        view = dict(view, nl=dict(view["nl"], pc=pc))
    if card:                                # 세션이 없는 대화 — 흐름 대신 쓴 글과 안내 칸이 선다
        keys = sessionchat._Keys()
        items = _card_html(conn, iid, card, keys)
    elif plain and plainchat.restarted(conn, iid):
        items.insert(0, _keyed(keys("pc:restarted"), "div", "ln pc-restarted", f"<span>{PLAIN_RESTARTED}</span>"))
    block = fr_block or {"none": "none", "expired": "gone"}.get(lock) or ("relay" if now_relay else view["nl"]["kind"])
    path = view["path"] if view is not None and block not in ("none", "gone") else None
    bg = sessionchat.bg_of(path, view["mine_reg"]) if path else None
    subs = bg["subs"] if bg is not None else transcript.subagents(path) if path else []
    relaunch, relaunch_pc, relaunch_shut = _relaunch(conn, iid, registry, now) if block in ("gone", "none", "frelay_fail") else ("", "", "")
    dock = render_dock_pieces(conn, view, iid=iid, threads=f["threads"], recv=recv, lock=lock, relay=now_relay, now=now,
                              keys=keys, frelay=fr, plain=plain, card=card, away=away_why, lost=lost, to=relaunch_pc, shut=relaunch_shut, nd=nd, seat=seat,
                              pick=pclost_view.talk_box(conn, token, iid, now) if lost else "")
    # 잠긴 조각(받을 세션 없음·보관 지남)은 종류만 싣는다. 인계 중의 시작은 잠금을 건 때다
    if lock:
        nl, rows = {"kind": block}, []
    elif fr_block:      # 받는 세션 종류 대신 단계 — `web/busy.js` 가 kind 로 부제를 고른다(판단 34)
        nl, rows = {"kind": block}, view["rows"]
    elif now_relay:
        started = transcript._local_epoch(now_relay["lease"]["started"])
        nl, rows = {"kind": block, "at": None if started is None else int(started * 1000)}, view["rows"]
    else:
        nl, rows = view["nl"], view["rows"]
    sig = sessionchat.sig_attrs(nl, rows, subs, now, bg, sessionchat.held_why(conn, iid))
    th = next((t for t in reversed(f["threads"] or []) if recv and t.get("sid") == recv), None)
    # ⋮ 메뉴 사실(이슈 #20061) — 받는 세션 저장 옵션은 한 번 읽어 `data-opts` 와 꺼진 세션 안내의 모델에 함께 쓴다
    row = (th or {}).get("row") or {}
    bg_id = row.get("bg_id") or (recv[:8] if recv else "")
    opts = claude_run.respawn_opts(bg_id) if recv else None
    # 사람 터미널에 켜져 있는 세션(이슈 #20544) — 메뉴에 끄는 줄이 없다. 저장 옵션이 있어도 모델을 바꾸려면 꺼야 하니 없는 것으로 친다
    term = sessguard.in_terminal((view or {}).get("mine_reg"))
    # 뜬 채 모델을 못 바꾸는 구동기의 세션(이슈 #20632) — 모델 칸은 값만이고 `data-noswap` 을 `web/talkdriver.js` 가 읽는다
    swap_ok = _swap_ok(conn, recv)
    has_opts = "" if not recv or not swap_ok else "1" if opts is not None and not term else "0"
    mlabel = talkacts.ro(talkacts.label(opts["model"] or "", opts["effort"] or "")) if opts and opts["model"] else ""
    # 이 이슈 실 가운데 등록부에 산 세션이 있나 — 끝난 지난 회차를 받는 세션으로 골라도 메뉴가 「다시 띄우기」를 안 세운다(산 세션은
    # 하나 가드, 서버는 look=live 로 거절한다)
    ilive = int(registry is not None and any(sessionchat._reg_of(registry, t["sid"], t["bg"]) for t in ths))
    ph = dock_ph(view, th, lock, now_relay, model=mlabel)
    ph_n = dock_ph(view, th, lock, now_relay, short=True, model=mlabel)
    if plain:       # 일반 대화에는 회차가 없다 — 회차로 시작하는 긴 안내 대신 짧은 안내다
        ph = ph_n
    rest = plain_rest(view) if plain and not lock and not now_relay and not fr_block else ""
    if rest:        # 쉬는 일반 대화 — 꺼진 세션도 꺼졌다고 말하지 않는다. 첫 낱말은 폰 부제가 읽는다(`web/busy.js`)
        ph = ph_n = DOCK_PLACEHOLDER
    sends = _card_send(conn, iid, view, card, rest) if plain else ""
    if card:        # 글 칸이 서는 꼴(여유를 기다림·기록이 지워짐)도 세션에 보내는 것이 아니라 잠그지 않는다
        lock, ph = "", CARD_PH.get(card["kind"], "")
        ph_n = ph
    away = ""
    if pc:
        away = f'data-at-pc="{ui.esc(pc)}" '
    elif seat[0]:                       # 관제소 PC 의 이름은 열쇠가 따로다 — `data-at-pc` 는 「다른 PC」라 제목 앞 표지가 함께 선다
        away = f'data-hub-pc="{ui.esc(seat[0])}" '
    if away_why:
        lock, ph, ph_n = "away", AWAY_PH, AWAY_PH
        away += f'data-lock-why="{ui.esc(away_why)}" '
    elif nd and nd.shut:
        lock, ph, ph_n = "shut", AWAY_PH, AWAY_PH
        away += f'data-lock-why="{ui.esc(nd.note())}" ' + ('data-sec-start="1" ' if nd.start else "")
    elif nd:
        lock, ph = "", newround_ph(nd)
        ph_n = ph
        away += f'data-round="{ui.esc(nd.note())}" '
    elif rounding:                      # 뜨는 중에 보낸 글은 받아 둔다 — 회차가 없던 이슈도 잠그지 않는다
        lock = ""
    # 보내기로만 보내는 대화(이슈 #20808) — 예약·임시저장·음성은 새 회차를 띄우지 않고, 닫힌 이슈의 꺼진 세션에는 나갈 때 진다
    if nd or rounding or chatsched.closed(issue) and not (view and view["live"]):
        away += 'data-nowhen="1" '
    word = sessionchat.PLAIN_REST[rest][1] if rest else CARD_STATE.get(card["kind"], "") if card else ""
    word = f'data-word="{word}" ' if word else ""
    to = f'data-relaunch-pc="{ui.esc(relaunch_pc)}" ' if relaunch and relaunch_pc else ""
    chats = (view or {}).get("chats") or []
    sent = max((t for t in (sessionchat._local_dt(c["created"]) for c in chats) if t), default=None)
    since = int(now - sent.timestamp()) if sent else 10 ** 6
    live = int(bool(view and view["live"]))
    asked = int(bool(view["asked"])) if view else int(registry is not None)
    wait = int(bool(can_wait))
    # 내 글 수와 판 표시(이슈 #20071 12절 5) — 서랍 두 칸이 서는지·오가기의 m, 목록을 다시 받을 때(`?v=`). 도장이 같은 표를 이미 센다
    # 판 표시에는 마지막 내 글의 짝(이슈 #20883)이 든다 — 목록 GET(`talkmine.render`)과 같은 `last` 여야 304 가 산다
    pair = hit[5] if hit else talkpair.last(conn, iid, ths, registry=registry)
    mine = f'data-mine="{talkmine.count(conn, iid)}" data-mine-v="{ui.esc(talkmine.version(conn, iid, pair=pair))}" '
    # 조수 대화(이슈 #20111 판 3) — 닫힌 임시 조수는 잠금 `closed`(글 칸 자리에 끝난 대화 한 줄, 결정 35), 조수 대화는 임시 조수에게
    # 준 글의 「mid:자식」(`data-given`, 결정 31 — 보낸 기기가 그 대화로 넘어간다). 다른 이슈 대화에는 없다
    if closed_temp(issue):
        lock = "closed"
    # 보내기 전 글이 꽉 차면 녹음을 시작할 때 막는다(판단 53) — 녹음한 말을 올리다 잃지 않게
    loop = voice_on(issue)
    vfull = 'data-vfull="1" ' if loop and tracker.pre_count(conn, iid) >= chatsched.CAP else ""
    said = _said_attrs(None if card else f.get("said"), items) + decsay_attr(conn, iid) if loop else ""
    given = _given_attr(conn, iid) if secretary_ledger.is_secretary(issue) else ""
    decs = open_decs_attr(conn, iid)
    # 세션이 없는 대화(`card`)는 흐름 대신 쓴 글과 안내 칸이 서니 짝도 안 세운다
    pairx = _pair_html(conn, iid, None if card else pair, now)
    term_attr = ('data-term="1" ' if term else "") + _noswap_attr(swap_ok) + _driver_attr(conn, recv)
    return 200, (f'<div class="sc-frag" data-stamp="{ui.esc(st)}" data-block="{ui.esc(block)}" data-live="{live}" {mine}{given}{decs}'
                 f'data-lim="{int(lim)}" data-pre="{len(pre)}" {vfull}{said}'
                 f'data-asked="{asked}" data-wait="{wait}" data-sent="{since}" data-lock="{ui.esc(lock)}" {away}data-ph="{ui.esc(ph)}" data-ph-n="{ui.esc(ph_n)}" '
                 f'data-sid="{ui.esc(recv)}" data-sa-tail="{sessionchat.sa_tail(view)}" data-from="{ui.esc((f.get("window") or {}).get("start") or "")}" '
                 f'{word}{sends}data-opts="{has_opts}" {term_attr}data-relaunch="{ui.esc(relaunch)}" {to}data-ilive="{ilive}" data-fr="{ui.esc(frelay_attr(fr))}" '
                 f'data-sm="{ui.esc(row.get("model") or "")}" '
                 f'data-se="{ui.esc(row.get("effort") or "")}"{sig}>'
                 f'{dock}<div class="sc-log" role="log" aria-live="off">{"".join(items)}</div>{pairx}</div>')


TOOL_ID_RE = re.compile(r"[A-Za-z0-9_-]{1,80}")    # 도구 호출 id(`toolu_…`) — 그 밖은 기록을 열기 전에 404


def _tool_thread(conn, iid, *, sid, tid, agents, registry):
    """도구 호출이나 작업 하나를 찾을 실 — 있는 이슈, 꼴이 맞는 `tid`(`TOOL_ID_RE`), 이 이슈 실(`_threads`, 흐름 조각과
    같은 sid→기록 풀이)의 `sid` 이고 기록 자리가 있을 때만. 아니면 None. `talk/tool`·`talk/img`·`talk/task` 가 이 한 경계를 쓴다
    (다른 이슈 세션의 기록을 이 이슈 주소로 못 연다). 읽기만 한다."""
    if tracker.get(conn, iid) is None or not isinstance(tid, str) or not TOOL_ID_RE.fullmatch(tid) or not sid:
        return None
    t = next((t for t in _threads(conn, iid, {}, agents, registry, time.time()) if t["sid"] == sid), None)
    return t if t is not None and t["path"] else None


def _tool_record(conn, iid, **kw):
    """`_tool_thread` 가 준 실의 기록 파일 경로 또는 None."""
    t = _tool_thread(conn, iid, **kw)
    return t["path"] if t is not None else None


def render_tool(conn, iid, *, sid, tid, agents, registry):
    """GET /issues/<id>/talk/tool → (코드, HTML) — 도구 호출 하나의 결과 전문(`talkhl.result_all`, 설계 6.5 [다 보기]).
    `_tool_record` 가 기록을 못 주거나 그 기록에 그 `id` 의 도구 항목이 없으면 (404, ''). 기록은 통째로 읽는다
    (`read_rows(full=True)`, 콘솔 메모리 캐시). **아무것도 쓰지 않고**, 받은 행(캐시와 나눠 쓴다)을 고치지 않는다."""
    path = _tool_record(conn, iid, sid=sid, tid=tid, agents=agents, registry=registry)
    if path is None:
        return 404, ""
    rows, _cut = talkflow.read_rows(path, since_ms=0, full=True)
    for tn in transcript.turns(rows):
        for e in tn["entries"]:
            if e["t"] == "tool" and e["id"] == tid:
                return 200, talkhl.result_all(e["name"], e["input"], (e["result"] or "").rstrip("\n"))
    return 404, ""


def render_task(conn, iid, *, sid, tid, v, agents, registry):
    """GET /issues/<id>/talk/task → (코드, JSON 글) — 백그라운드 작업 하나의 상세(`bgtasks.detail`, 이슈 #20124). 경계는 `render_tool` 과
    같고, 그 세션이 이 프로세스에서 띄운 작업일 때만 연다 — 아니거나 세션이 꺼졌으면(등록부 행이 없다) (404, ''). 받은 판 표시(`v`)가
    지금 것과 같으면 (304, ''). 파일 경로는 요청에서 받지 않는다. 아무것도 쓰지 않는다."""
    t = _tool_thread(conn, iid, sid=sid, tid=tid, agents=agents, registry=registry)
    reg = sessionchat._reg_of(registry, sid, t["bg"]) if t is not None else None
    task = bgtasks.find(t["path"], reg.get("started_at"), tid) if reg else None
    if task is None:
        return 404, ""
    d = bgtasks.detail(task)
    if v and v == d["v"]:
        return 304, ""
    # 명령과 출력은 화면이 `<pre>` 로 그리는 맨글이다(`web/talkbg.js`) — 도메인으로 연 화면에서도 쓴 대로 나간다(이슈 #20149)
    cells = {k: config.json_as_written(json.dumps(x)) if k in ("cmd", "out") else json.dumps(x) for k, x in d.items()}
    return 200, "{" + ", ".join(f"{json.dumps(k)}: {x}" for k, x in cells.items()) + "}"


def img_for(conn, iid, *, sid, tid, n, agents, registry):
    """GET /issues/<id>/talk/img → `(코드, 바이트, 형식)` — 도구 호출 `tid` 의 결과에 든 `n` 번째(0부터) 그림(설계 6.9).
    세션·호출 경계는 `render_tool` 과 같은 `_tool_record`. 기록은 처음부터 줄 단위로 훑는다(`talkmedia.image_blocks` —
    꼬리 밖 그림도 찾는다). 형식은 푼 바이트로 정한 것(`raster_type`)이고, 어긋나면 `(404, b'', '')`. 아무것도 쓰지 않는다."""
    path = _tool_record(conn, iid, sid=sid, tid=tid, agents=agents, registry=registry)
    if path is None or isinstance(n, bool) or not isinstance(n, int) or n < 0:
        return 404, b"", ""
    blocks = talkmedia.image_blocks(path, tid)
    if n >= len(blocks):
        return 404, b"", ""
    data, ctype = blocks[n]
    return 200, data, ctype


def tab_state(conn, iid, *, registry, agents):
    """대화 탭 상태 한 칸(설계 6.6) — 기본 받는 세션의 지금 줄 종류로 `tab_html`. 정보 면이 30초마다 받는다(기다리지 않는다).
    받을 세션이 없으면 빈 글, 보관 지난 회차면 「종료됨」, 인계 중(`_relay_for`)이면 「다음 회차 뜨는 중」. 기록은 그 세션
    꼬리(512KB)만 한 번 읽는다. 아무것도 쓰지 않는다."""
    memo = {}
    ths, recv, lock = _recv(conn, iid, memo, "", agents, registry, time.time())
    relay, lock = _relay_for(relay_of(conn, iid, ths, registry=registry), ths, recv, lock)
    if relay is not None and lock not in LOCK_NOW:
        return tab_html("relay")
    if lock == "expired":
        return tab_html("gone")
    if lock == "none" or not recv:
        return ""
    v = sessionchat.session_view(conn, iid, recv, agents=agents, registry=registry, path_for=_path_fn(memo), full=True)
    return tab_html(v["nl"]["kind"]) if v else ""


# ── 면 전환(두 면이 같이 쓴다) ──────────────────────────────────────────────

def face_live(rows, agents):
    """면 전환의 산 표시(`data-live`, 계획 고른 것 8) — 이 이슈 세션 행에 산 세션(`sessionchat.live_sid`)이 있으면 1.
    정보 면과 대화 면이 이 한 판단을 쓴다 — 마킹(`web/mark.js`)과 띄우기 도착(`web/launch.js`)이 이 값을 읽는다."""
    return int(bool(sessionchat.live_sid(rows, agents)))


# 정보 면으로 「들어가지 않고」 정보를 고른 링크의 표지(이슈 #20090) — 정보 탭·폰 머리 제목·⋮ 「정보」·흐름 밀기·시트 「이슈 열기」·
# 대화 목록 정보·판 「전체 화면」. 조각(#)이라 서버 주소와 미리 짓기 캐시는 그대로이고, 정보 면의 `INFO_GO_JS` 가 조각이 있으면 대화로
# 넘기지 않는다
INFO_MARK = "#info"

# 이슈에 들어가면 산 세션이 있을 때 대화 면이 첫 화면이다(이슈 #20090 결정 2 — 사람 말 「이슈 진입했을 때 살아있는 세션이 있으면 첫 화면이
# 대화, 끝난 이슈는 정보」, 이슈 주소를 직접 열 때도). 서버는 조각(#idec 같은 절 바로 가기, `#info` 표지)을 못 보고 정보 면은 미리
# 지어 두므로(#20060) 판정은 정보 면이 그려진 자리에서 한다 — 면 전환의 산 표시(`data-live`, `face_live`)가 1 이고 아래가 다
# 아니면 같은 이슈의 대화 면으로 바꿔 넘긴다(뒤로 가기에 정보 면이 안 남는다).
#  - 조각이 있다(절 바로 가기·`#info`) · 질의가 있다(`back` 만은 들어가기다) — 처리 뒤 돌아온 정보 면(`?look=`·`?rq=` 등)도 질의다
#  - 다시 읽기·뒤로·앞으로(navigation type 이 navigate 가 아니다)
#  - 같은 이슈의 정보·대화 면이나 그 아래 화면(파일·리포트·처리 경고 `/issues/<id>/…`)에서 왔다(referrer) — 정보 면 폼을 보낸 뒤
#    302 로 돌아온 길, 대화 면에서 정보 탭을 고른 길, 「이 이슈로 돌아가기」
#  - 폰 단계 껍데기의 칸 문서인데 껍데기가 「새로 열지 않았다」고 답한다(`parent.wdStage.how(window)` 가 'open' 이 아님, 이슈 #20200 판 3) —
#    쉬던 칸 깨우기·다시 불러오기·뒤로로 다시 선 칸은 브라우저에는 새로 연 꼴(navigate)이지만 사람이 고른 정보 면을 다시 세운 것이다
# 칸 문서는 주소에 칸 표지 `wdstage=1` 이 붙어 있어 질의로 치지 않는다. 칸 iframe 의 referrer 는 껍데기 주소(`stage=1`)다 — 껍데기로 바로
# 들어온 이슈는 그 주소가 이 면 자신이라, `stage=1` 이 붙은 referrer 는 같은 면으로 치지 않는다(그 아래 화면·대화 면 주소면 여전히 같은
# 이슈다 — 면 줄 대화→정보, 껍데기 위 「이 이슈로 돌아가기」). 판 2 가 이 두 고침을 되돌렸던 까닭(다시 세운 정보 칸이 대화로 튐)은 위
# 껍데기 판정이 막는다.
# 넘기기 직전 이 면의 들어온 곳(같은 출처 앞 화면의 앱 주소 — 기록이 한 칸이면 '' — 와 조각)을 sessionStorage `wd.stage.swap` 에 넘긴다
# (`web/stageback.js` `swap` 과 같은 꼴 — 이 스크립트는 셸 번들보다 먼저 돌아 그 함수를 못 부른다). 대화 면의 뒤로 단추가 이 면의 앞 화면
# 이름을 단다(이슈 #20200 판 2).
INFO_GO_JS = ("""<script>(function(){var L=location,n=document.querySelector('nav.faces[data-live="1"][data-iid]');"""
              """if(!n||L.hash||/[?&](?!back=|wdstage=)[^=&]+=/.test(L.search))return;"""
              """try{var v=performance.getEntriesByType('navigation')[0];if(v&&v.type!=='navigate')return;}catch(e){}"""
              """try{var W=window.parent;if(W&&W!==window&&W.wdStage&&W.wdStage.how&&W.wdStage.how(window)!=='open')return;}catch(e){}"""
              """try{var r=document.referrer&&new URL(document.referrer),p=L.pathname.replace(/\\/$/,'');"""
              """if(r&&r.origin===L.origin&&((r.pathname===p&&!/[?&]stage=1(&|$)/.test(r.search))||r.pathname.indexOf(p+'/')===0))return;}catch(e){}"""
              """try{var B=window.WD_BASE||'',cut=function(x){if(B&&x.indexOf(B)===0&&(x.length===B.length||'/?'.indexOf(x.charAt(B.length))>=0))"""
              """x=x.slice(B.length);return !x||x.charAt(0)==='?'?'/'+x:x;};"""
              """sessionStorage.setItem('wd.stage.swap',JSON.stringify({to:cut(L.pathname.replace(/\\/$/,''))+'/talk',"""
              """ref:r&&r.origin===L.origin&&history.length>1?cut(r.pathname+r.search):'',hash:L.hash}));}catch(e){}"""
              """L.replace(L.pathname.replace(/\\/$/,'')+'/talk');})();</script>""")


def faces_items(iid, current):
    """이슈 두 면의 면 줄(이슈 #20200 판 2 — 단계 칸 문서 `data-faces`) — `(이름, 앱 주소, 켬)` 둘. `current` 는 `"info"`·`"talk"`."""
    iid = int(iid)
    return (("정보", f"/issues/{iid}", current == "info"), ("대화", f"/issues/{iid}/talk", current == "talk"))


def faces_nav(iid, rows, agents, *, current, tab="", state=False):
    """머리 줄 면 전환 `nav.faces` — 정보(`/issues/<id>`)·대화(`/issues/<id>/talk` + 탭 상태 칸 `.tk-tabslot`). `current` 는
    지금 면(`"info"`·`"talk"`)이고 그 링크에 `aria-current="page"`. `tab` 은 탭 상태 칸에 처음 싣는 조각(`tab_state`),
    `state` 면 정보 면이 30초마다 받는 탭 상태 주소를 `data-state` 로 단다(`web/facetab.js`). 두 글 탭이고 지금 면에 밑줄이다
    (#2291). 상태 낱말은 대화 링크의 `title`·`aria-label`(「대화 — 종료됨」)에만 있고, 보이는 것은 산 상태의 점 하나다 —
    탭 상태 칸이 바뀌면 두 면의 스크립트가 같은 이름으로 고친다.

    폰에서 두 링크와 밀기는 면을 `location.replace` 로 옮긴다(`web/swipe.js` 「이슈 면 넘기기」, 이슈 #20111 판 4 결정 49) — 엔진은 이
    nav 의 링크 차례와 `aria-current` 를 이웃으로 읽는다. 정보 면의 대화 링크는 `data-pact="id-talk"` 라 떠 있는 메뉴 「이 화면」의
    「대화」 칸이 이것을 대신 누른다(`issues.detail_acts`)."""
    iid = int(iid)
    cur = ' aria-current="page"'
    st = f' data-state="{ui.base()}/issues/{iid}/talk/state"' if state else ""
    name = ui.esc(_tab_label(tab))
    pact = ' data-pact="id-talk"'          # 「이 화면」 「대화」 칸이 대신 누르는 탭(정보 면에만)
    return (f'<nav class="faces" data-iid="{iid}" data-live="{face_live(rows, agents)}"{st} aria-label="이슈 면">'
            f'<a href="{ui.base()}/issues/{iid}{INFO_MARK}"{cur if current == "info" else ""}>정보</a>'
            f'<a href="{ui.base()}/issues/{iid}/talk"{cur if current == "talk" else pact} title="{name}" aria-label="{name}">대화'
            f'<span class="tk-tabslot">{tab}</span></a></nav>' + (INFO_GO_JS if current == "info" else ""))


TALK_GO = "대화 열기"


def talk_go(iid, rows, agents):
    """정보 면 작성칸의 글 칸 아래 한 줄 — 「세션에 말하려면 대화 열기」(`/issues/<id>/talk`, 이슈 #20621 답 12). 이 이슈에 세션 행이
    없으면 빈 글(판단 26 — 대화 면이 「보낼 세션이 없다」로 잠기는 조건과 같다)."""
    if not rows:
        return ""
    iid = int(iid)
    return (f'<p class="tk-go" data-iid="{iid}" data-live="{face_live(rows, agents)}">'
            f'<a class="btn sm ghost" href="{ui.base()}/issues/{iid}/talk">{ui.icon("chat")} 세션에 말하려면 {TALK_GO}</a></p>')


def live_mark(iid, rows, agents):
    """흐름 동작 판의 보이지 않는 산 표지(이슈 #20145) — `talk_go` 와 같은 `.tk-go[data-iid][data-live]` 이고 마킹이 판에서 이것을 읽는다. 판의
    「대화 열기」가 같은 자리라 줄은 없다. 세션 행이 없으면 빈 글."""
    return f'<span class="tk-go" data-iid="{int(iid)}" data-live="{face_live(rows, agents)}" hidden></span>' if rows else ""


# ── 페이지 ────────────────────────────────────────────────────────────────

SESSION_CHIP = "세션 {sid8} 만 보는 중"
ALL_FLOW = "전체 흐름"
VIEW_HEAD = "도구 보기"
# 작성 폼 글 칸 안내(옛 이슈 상세 붙박이 줄의 짧은 안내를 옮겼다 — 390 폭에서 긴 안내가 잘렸다, 이슈 #1181)
DOCK_PLACEHOLDER = "세션에 보낼 글"
# 잠긴 입력칸(판단 26) — 보내기 자리의 띄우기 링크 글과 안내
LOCK_FORM = {"none": ("세션 띄우기", "보낼 세션이 없다"), "expired": ("새 회차 띄우기", "새 회차로 시작한다"),
             "away": ("", ""),         # 닿지 않는 PC 의 세션(이슈 #20676) — 띄우기 링크 없이 까닭만 선다(`pcmark.talk_why`)
             "shut": ("", "")}         # 이어 띄울 수도 새 회차를 띄울 수도 없다(이슈 #20808) — 까닭과 다음에 누를 것이 선다(`newround.Need.shut`)
WHY_LOCKS = ("away", "shut")
AWAY_PH = "지금은 보낼 수 없다"
AWAY_NOW = "다른 PC"


def _views_html():
    """도구 보기 손잡이(판단 4·57, #2291) — 넓은 창은 아이콘만 세 칸(이름은 `title`·`aria-label`, 지금 방식은 `aria-pressed`),
    폰·좁은 창은 지금 방식 아이콘 하나인 단추(「도구 보기: 묶음」, 누르면 다음). 둘 다 그리고 CSS 가 고른다. 고른 값과 기억은
    페이지 JS 몫이다(기본 묶음)."""
    seg = "".join(f'<button type="button" class="btn ghost" data-act="view-set" data-v="{v}" title="{name}" '
                  f'aria-label="{name}" aria-pressed="{"true" if v == VIEWS[0][0] else "false"}">{ui.icon(ic)}</button>'
                  for v, name, ic in VIEWS)
    one = f"{VIEW_HEAD}: {VIEWS[0][1]} — 누르면 {VIEWS[1][1]}"
    return (f'<div class="seg tk-views" role="group" aria-label="{VIEW_HEAD}">{seg}</div>'
            f'<button type="button" class="btn ghost tk-view1" data-act="view" title="{one}" aria-label="{one}">'
            f'{ui.icon(VIEWS[0][2])}</button>')


TL_LABEL = "대화 목록"


def _tl_html(iid):
    """머리 아이콘 줄의 「대화 목록」 단추(이슈 #2348 판 1, 판단 78) — `nav.faces` 뒤·도구 보기 앞. 탭 줄이 아니라 아이콘 줄이다.
    `data-iid` 는 펼침 판이 지금 이슈 행에 `aria-current="page"` 를 다는 기준이다. 열기·닫기·포커스는 `web/talklist.js` 몫."""
    return (f'<button type="button" class="btn ghost tk-tl" data-iid="{iid}" title="{TL_LABEL}" aria-label="{TL_LABEL}" '
            f'aria-haspopup="dialog" aria-expanded="false">{ui.icon("forum")}</button>')


FIND_NAV = "찾은 곳 오가기"


def _find_html():
    """머리 줄 「이 대화에서 찾기」 단추(이슈 #20301 판단 14) — 「정보·대화」 탭 뒤 첫 동작 단추, `find_in_page` 아이콘만. 툴팁은 이름과
    글쇠 상자 `f`(키 표 `keytable.ACTS`). 머리 줄이 넘쳐도 접지 않는다(폰은 ＋ 서랍 칸이 같은 일을 하고 CSS 가 숨긴다). 여닫기는
    `web/talkfind.js` 몫이다."""
    return (f'<button type="button" class="btn ghost tk-find" data-act="find" data-tip="{MENU_FIND}" aria-label="{MENU_FIND}" '
            f'aria-haspopup="dialog" aria-expanded="false">{ui.icon("find_in_page")}</button>')


def _tl_panel():
    """펼침 판 틀 — 대화 목록 부품(`talklist.panel`)을 그대로 담는다. 숨은 채로 서고 처음 조각은 열 때 받는다."""
    return (f'<div class="tk-tlp" role="dialog" aria-label="{TL_LABEL}" hidden>'
            f'{talklist.panel("", "", rid="tk-tl")}</div>')


# 대화 면 손잡이가 바꾸는 값은 관제소 전체 보기 값이다(이슈 #20317 판단 7·8) — 이름과 툴팁 꼬리
VIEW_TAIL = " (관제소 전체)"


# 좁은 꼴 「100%」 단추의 이름(단추 규칙 판단 62) — 지금 값은 `web/talkzoom.js` `label` 이 고친다(같은 글)
FZ_POP_NAME = "글자 크기 {pct} — 누르면 작게·크게 칸이 뜬다"


def _zoom_html():
    """글자 크기 손잡이(설계 7절, 결정 9) — 넓은 창은 머리 줄 [−][100%][+], 1024 미만 창과 폰은 백분율 단추 하나가 그 세
    칸을 머리 줄 아래 뜬 칸으로 연다. 둘 다 그리고 CSS 가 고른다. 값은 관제소 전체 보기 값이고(이슈 #20317 판단 7·8) 지금 크기와
    잠금은 `web/talkzoom.js` 몫이다(처음 글은 100%). 아이콘만 있는 두 단추의 이름은 「글자 작게」·「글자 크게」(판단 22)."""
    b = 'type="button" class="btn ghost'
    return (f'<div class="tk-fz" role="group" aria-label="글자 크기{VIEW_TAIL}">'
            f'<button {b}" data-fz="down" title="글자 작게{VIEW_TAIL}" aria-label="글자 작게">{ui.icon("remove")}</button>'
            f'<button {b} tk-fzv" data-fz="reset" title="기본 크기로(100% = 14px){VIEW_TAIL}" '
            f'aria-label="글자 크기 100%, 누르면 기본 크기로">100%</button>'
            f'<button {b}" data-fz="up" title="글자 크게{VIEW_TAIL}" aria-label="글자 크게">{ui.icon("add")}</button></div>'
            f'<button {b} tk-fz1" data-fz="pop" aria-expanded="false" title="{FZ_POP_NAME.format(pct="100%")}" '
            f'aria-label="{FZ_POP_NAME.format(pct="100%")}">100%</button>')


# 대화 테마(이슈 2295) — (값, 이름). 첫 값이 기본이다. 정본은 보기 설정 `view.THEMES`(이슈 #20317) — 같은 표를 가리키고,
# `web/talkzoom.js` 의 이름 표(`talkTheme.THEMES`)도 같다
THEMES = view.THEMES
# 테마 → 칠한 칸 pygments 스타일. None 은 칠하지 않는다(한 색 단말 — 토큰이 모두 글자색을 따르고 `.cs` 만 흐린 글자다)
THEME_HL = {"term-dark": "native", "term-light": "default", "term-teal": "solarized-dark", "term-paper": "solarized-light",
            "term-phosphor": None, "term-amber": None, "term-hc": "github-dark", "term-warm": "monokai", "term-cool": "nord"}
VSET_HEAD = "보기 설정"


WIN_LABEL = "새 창으로 열기"
WIN_TIP = f"{WIN_LABEL} — 이 대화만 관제소 메뉴 없이 연다. 읽기·보내기는 여기와 같다"
DOCK_LABEL = "다시 붙이기"


def win_href(iid, session=""):
    """새 창 주소(이슈 #2399) — 같은 대화 면을 셸 없이(접두 없는 콘솔 안 경로, `chrome=0`, 레일·하단 탭·빠른 액션 없음) 그린다. 셸 없는 화면은 `PANEL_JS` 가
    같은 오리진 링크·폼에 `chrome=0` 을 이어 새 창 안에서 움직여도 셸이 돌아오지 않는다. `session` 칩 보기면 그 세션을 잇는다."""
    q = "chrome=0" + (f"&session={session}" if session else "")     # session 은 이 이슈 실의 sid8 로 걸러진 값이다(render_page)
    return f"/issues/{int(iid)}/talk?{q}"                          # 접두는 그리는 자리가 `ui.url` 로 붙인다(주소 칸 그물)


def _win_html(iid, session=""):
    """머리 줄 「새 창으로 열기」 단추(넓은 창) — 링크라 스크립트 없이도 이름 붙은 창(`wd-talk-<id>`, 같은 이슈는 같은 창)으로 열린다.
    스크립트가 살아 있으면 `web/sessionchat.js` 가 크기를 준 따로 창(popup)으로 띄운다. 이미 새 창(셸 없는 화면)이면 그리지 않는다 —
    이슈 창·따로 창 안 이슈 문서(`wdiw=1`, 이슈 #20445)는 셸 없는 화면이어도 그린다(판·창에서 대화만 새 창으로 뗀다)."""
    if not ui.chrome_on() and not ui.iwin_on():
        return ""
    return (f'<a class="btn ghost tk-win" href="{ui.esc(ui.url(win_href(iid, session)))}" target="wd-talk-{int(iid)}" data-act="newwin" '
            f'title="{WIN_TIP}" aria-label="{WIN_LABEL}">{ui.icon("open_in_new")}</a>')


# 집중 보기(이슈 #20741) — 이름과 단추 글. 누름(`data-fo`)은 모두 `web/talkfocus.js` 가 받는다
FOCUS_LABEL = "집중 보기"
FOCUS_TIP = f"{FOCUS_LABEL} — 본문만 본다"
FOCUS_OUT = f"{FOCUS_LABEL} 나가기"
FOCUS_WRITE = f"글 쓰기 — {FOCUS_LABEL}를 나가 글 칸으로"


def _focus_btn(cls):
    """들어가기 단추 — 넓은 창과 껍데기 없는 폰은 머리 줄(`tk-fon`), 껍데기 안 폰은 모델 줄 오른쪽 끝(`tk-fin`)이고 CSS 가 하나만 세운다.
    흐름을 받기 전이라 흐리게(`aria-disabled`) 그리고, 읽을 글이 있으면 켜고 없으면 숨기는 것은 `web/talkfocus.js` 몫이다. 조수 창에는 없다
    (작은 창이고, 크게 보면 거기서 된다)."""
    if ui.secwin_on():
        return ""
    return (f'<button type="button" class="{cls}" data-fo="in" aria-disabled="true" title="{FOCUS_TIP}" aria-label="{FOCUS_TIP}">'
            f'{ui.icon("fullscreen")}</button>')


def _focus_bar():
    """집중 보기의 아래 한 줄 — 상태와 부름(줄 전체가 단추), 글 쓰기, 나가기. 글은 `web/talkfocus.js` 가 판정(`WDBusy.judge`)에서 옮긴다.
    화면 읽기 알림 칸(`.tk-fsay`)은 글이 바뀌기 전부터 문서에 있어야 읽힌다."""
    if ui.secwin_on():
        return ""
    key = '<span class="tk-fk"><kbd>z</kbd> 나가기</span>' if ui.hotkeys_on() else ""
    return (f'<div class="tk-fbar" role="group" aria-label="{FOCUS_LABEL}" hidden><div class="tk-fln">'
            '<button type="button" class="tk-fst" data-fo="line"><i class="mk open" aria-hidden="true"></i>'
            f'<span class="ic" data-sym="dec" hidden>{ui.icon("call_split")}</span><span class="ic" data-sym="ask" hidden>{ui.icon("contact_support")}</span>'
            '<span class="w"><span class="s"></span><span class="d"></span></span>'
            f'<span class="up" hidden>{ui.icon("expand_less")}</span><span class="tm" aria-hidden="true"></span><span class="go" hidden></span></button>'
            f'{key}<button type="button" class="tk-fb tk-fwr" data-fo="write" title="{FOCUS_WRITE}" aria-label="{FOCUS_WRITE}">{ui.icon("edit_note")}'
            '<i class="dot" hidden></i></button>'
            f'<button type="button" class="tk-fb" data-fo="out" title="{FOCUS_OUT}" aria-label="{FOCUS_OUT}">{ui.icon("fullscreen_exit")}</button></div>'
            '<span class="tk-fsay" role="status"></span></div>')


def _dock_html():
    """따로 창(셸 없는 대화 면)의 머리 줄 「다시 붙이기」(이슈 #20297 설계 3.3) — 대화 면은 `.top` 을 감춰 `ui.page` 의 머리 단추가 안
    보이므로 자기 머리 줄에 둔다. `hidden` 으로 그리고 `web/popout.js` 가 데스크톱 따로 창(최상위·폰 터치 폭 아님)에서만 보이고 누름을 받는다 —
    폰의 「새 창으로 열기」 탭과 알림 판 iframe 에서는 숨은 채다. 크롬 화면·조수 창·이슈 창 안 문서(이슈 #20445)는 빈 글."""
    if ui.chrome_on() or ui.secwin_on() or ui.iwin_on():
        return ""
    return (f'<button type="button" class="btn ghost tk-dock" data-dock hidden aria-label="{DOCK_LABEL}"'
            f' title="{DOCK_LABEL} — 이 화면을 본 창으로 돌려보내고 이 창을 닫는다">{ui.icon("open_in_browser")}</button>')


def _fold_items(iid, session=""):
    """마우스 창 머리 줄에서 빠진 단추 대신 ⋮ 메뉴 「옮겨 가기·보기」 묶음 끝에 서는 세 줄(이슈 #20278 단추 규칙 2.5절, 이슈 #20502) —
    접는 차례대로 「새 창으로 열기」·「대화 목록」·「보기 설정」이다. `hidden` 으로 그리고 `web/talkmenu.js` 「머리 줄 접기」가 그 머리
    단추가 안 보이는 동안만 켠다(넘쳐 접혔든 1024 밑 좁은 꼴이든, 폰은 늘 숨는다). 새 창 줄의 `tk-win1` 은 이슈 창 안에서 누르면 판을 닫는 표다(`web/panel.js`)."""
    win = (f'<a class="tk-mi tk-win1" role="menuitem" data-fold="1" data-act="newwin" hidden target="wd-talk-{int(iid)}" '
           f'href="{ui.esc(ui.url(win_href(iid, session)))}">{ui.icon("open_in_new")}<span class="l">{WIN_LABEL}</span></a>'
           ) if ui.chrome_on() or ui.iwin_on() else ""
    return (win + f'<button type="button" class="tk-mi" role="menuitem" data-fold="2" data-act="tl-open" hidden>{ui.icon("forum")}'
            f'<span class="l">{TL_LABEL}</span></button>'
            f'<button type="button" class="tk-mi" role="menuitem" data-fold="4" data-th="menu" aria-haspopup="dialog" hidden>{ui.icon("tune")}'
            f'<span class="l">{MENU_VIEWSET}</span></button>')


def _win_item(iid, session=""):
    """좁은 창·폰의 같은 동작 — 머리 줄 칸을 늘리지 않으려 대화 면이 연 보기 설정 판 끝에 싣는다(이슈 #20317 6절 대응표). 넓은 창은
    CSS 가 숨긴다. 셸 없는 화면이면 빈 글."""
    if not ui.chrome_on():
        return ""
    return (f'<hr class="tk-winsep">'
            f'<a class="btn ghost tk-win1" href="{ui.esc(ui.url(win_href(iid, session)))}" target="wd-talk-{int(iid)}" '
            f'data-act="newwin">{ui.icon("open_in_new")}<span>{WIN_LABEL}</span></a>')


def _theme_html(extra=""):
    """보기 설정 단추(이슈 2295 → 이슈 #20317 판단 9) — 넓은 창은 머리 줄 `tune` 단추, 좁은 창·폰은 단추가 숨고 글자 크기 뜬 칸이 열릴
    때 그 아래 「보기 설정」 줄(`.tk-thm`)이 함께 뜬다(CSS 가 고른다). 둘 다 관제소 보기 설정 판(`wdView.openPanel`, 크기와 테마 열
    벌)을 연다. `extra`(「새 창으로 열기」)는 틀(`template.tk-thx`)에 두고 판 끝에 싣는다. 이름의 지금 값·여닫기는 `web/talkzoom.js`
    몫이다(처음 글은 이 요청의 보기 값 — 데스크톱 크기)."""
    lab = ui.esc(f"{VSET_HEAD} — {ui.view_sum()}{VIEW_TAIL}")
    return (f'<button type="button" class="btn ghost tk-th" data-th="pop" aria-haspopup="dialog" aria-expanded="false" '
            f'title="{lab}" aria-label="{lab}">{ui.icon("tune")}</button>'
            f'<div class="tk-thm"><button type="button" class="btn ghost tk-thv" data-th="row" aria-haspopup="dialog">'
            f'{ui.icon("tune")}<span>{VSET_HEAD}</span></button></div>'
            f'<template class="tk-thx">{extra}</template>')


def _lum(c):
    def f(v):
        v = int(c[v:v + 2], 16) / 255
        return v / 12.92 if v <= .04045 else ((v + .055) / 1.055) ** 2.4
    return .2126 * f(1) + .7152 * f(3) + .0722 * f(5)


def _hex6(h):
    """pygments 가 내는 `FFF`·`3D7B7B` 꼴 → 소문자 여섯 자리."""
    return (h if len(h) == 6 else "".join(ch * 2 for ch in h)).lower()


def _contrast(a, b):
    la, lb = sorted((_lum(a), _lum(b)), reverse=True)
    return (la + .05) / (lb + .05)


def _fit(fg, bgs, dark, need=4.5):
    """`fg` 가 모든 바탕 위에서 `need` 를 넘을 때까지 밝기만 민다(색상·채도는 둔다) — 셸 팔레트를 만든 맞춤과 같은 셈이다."""
    import colorsys
    if all(_contrast(fg, b) >= need for b in bgs):
        return fg
    h, l, s = colorsys.rgb_to_hls(*(int(fg[i:i + 2], 16) / 255 for i in (1, 3, 5)))
    for _ in range(100):
        l = min(1, l + .01) if dark else max(0, l - .01)
        fg = "#" + "".join(f"{round(max(0, min(1, v)) * 255):02x}" for v in colorsys.hls_to_rgb(h, l, s))
        if all(_contrast(fg, b) >= need for b in bgs):
            break
    return fg


def _theme_backgrounds(theme):
    """테마의 칸 바탕 다섯 — 셸 CSS 팔레트 덩이에서 읽어 `web/talk.css` 의 섞음(결과 칸·울타리 50%, 더한·뺀 줄 35%)을 푼다.
    같은 덩이 안 토큰을 가리키는 값(`--del-bg:var(--danger-bg)`, 이슈 #20317)은 그 토큰 값으로 푼다."""
    block = ui.CSS.split(f":root[data-theme={theme}]{{", 1)[1].split("}", 1)[0]
    tok = {k: "#" + _hex6(v) for k, v in re.findall(r"--([\w-]+):\s*#([0-9a-fA-F]{6}|[0-9a-fA-F]{3})\b", block)}
    for k, ref in re.findall(r"--([\w-]+):\s*var\(--([\w-]+)\)", block):
        if ref in tok:
            tok[k] = tok[ref]
    rgb = {k: tuple(int(v[i:i + 2], 16) for i in (1, 3, 5)) for k, v in tok.items()}

    def mix(a, b, p):
        return "#" + "".join(f"{round(x * p + y * (1 - p)):02x}" for x, y in zip(rgb[a], rgb[b]))
    return [tok["surface"], tok["surface-2"], mix("surface-2", "surface", .5), mix("add-bg", "surface", .35),
            mix("del-bg", "surface", .35)]


@functools.lru_cache(maxsize=1)
def _theme_hl_css():
    """테마별 칠한 칸 토큰 색(이슈 2295) — 셸 `hl_css` 는 뿌리 `data-scheme` 으로 pygments default·native 를 고르고 터미널 뿌리에선
    native 를 걸지 않는다. 터미널 테마는 바탕이 정해지므로 `THEME_HL` 의 스타일을 문서 뿌리 `data-theme` 아래 다시 건다(이슈 #20317 —
    대화 면과 코드 뷰어 `codeview._code_block` 이 `hl_css` 뒤에 싣는다). 토큰 글자색은 그 테마 칸 바탕 다섯 위 4.5 가
    되게 밝기만 민다(`_fit`). 고르개는 `:where(…)` 로 감싸 특이도를 셸 규칙과 같은 (0,2,0) 으로 두고 문서 순서(셸 뒤)로 이긴다 —
    대화 면 CSS 의 `.cs`·`.err`·줄 그릇 덮개(특이도 1 이상)는 그대로 이긴다. 스타일마다 있는 토큰이 다르므로 모든 터미널 테마에서
    토큰 꾸밈을 먼저 풀고(칠하지 않는 테마는 여기서 끝) 그 스타일 선언을 얹는다."""
    try:
        from pygments.formatters import HtmlFormatter
    except ImportError:
        return ""

    def rules(style):
        got = {}
        try:
            defs = HtmlFormatter(style=style).get_style_defs(".hl")
        except Exception:  # 옛 pygments 에 없는 스타일(nord·github-dark 등) — 그 테마만 칠하지 않는다, 대화 면은 산다
            return None
        for line in defs.splitlines():
            if line.startswith(".hl .") and "{" in line:
                sel, body = line.split("{", 1)
                got[sel.strip()] = body.split("}", 1)[0].strip().rstrip(";")
        return got
    styles = {sty: got for sty in set(THEME_HL.values()) if sty and (got := rules(sty)) is not None}
    # 셸 `hl_css` 의 native 덮개(#760 G4-11)를 native 테마에도 똑같이 건다
    if "native" in styles:
        styles["native"][".hl .cp"] = "color:#d0d0d0;font-weight:normal"
    # 풀기 규칙은 셸 `hl_css` 가 칠하는 이름도 모두 덮어야 한다 — 칠하지 않는 테마에 OS 셸 색이 새지 않게(그물이 부분집합을 잰다)
    shell = set(re.findall(r"\.hl \.([\w-]+)\s*\{", codeview.hl_css()))
    names = sorted(shell | {sel[len(".hl "):] for got in styles.values() for sel in got if " " not in sel[len(".hl "):]})
    out = [":where(:root[data-theme^=term]) .hl :is(" + ",".join(names) + ")"
           "{color:inherit;background:none;font-weight:inherit;font-style:inherit;text-decoration:none;border:0}"]
    for theme, sty in THEME_HL.items():
        if sty not in styles:
            continue
        bgs = _theme_backgrounds(theme)
        dark = _lum(bgs[0]) < .2
        for sel, body in sorted(styles[sty].items()):
            # 토큰 바탕 칠하기는 버린다 — 칸 바탕이 테마 것이어야 대비 셈이 맞는다. 밑줄도 버린다(셸 덮개와 같은 뜻)
            decl = [d.strip() for d in body.split(";") if d.strip() and not d.strip().startswith(("background", "border"))
                    and "underline" not in d]
            decl = [re.sub(r"(?<![-\w])color:\s*#([0-9a-fA-F]{6}|[0-9a-fA-F]{3})\b",
                           lambda m: "color:" + _fit("#" + _hex6(m.group(1)), bgs, dark), d) for d in decl]
            if decl:
                out.append(f":where(:root[data-theme={theme}]) {sel}{{{';'.join(decl)}}}")
    return "<style>" + "\n".join(out) + "</style>"


# ── 폰 메신저 꼴(이슈 #2395) — 머리줄 [‹] 제목·부제 [⋮], 작성 줄 [＋] 글 칸 [보내기⇄멈춤] ──────────────────────────────
# 새 조각은 모든 폭에 그리고 CSS(`web/talk.css` 「폰 메신저 꼴」)가 폰에서만 보인다 — 넓은 창은 옛 머리 줄·작성 줄 그대로다.
# 부제·메뉴 글의 갱신은 `web/sessionchat.js` `barSync` 몫이고, 여기서는 처음 글만 쓴다.
BACK_LABEL = "뒤로"
MORE_LABEL = "더 보기"
# 본문 팝업(이슈 #20420 ④, 결정 20420.1) — 머리 제목을 누르면 이 이슈 본문을 보인다. 정보 면 탭은 그대로 둔다
BODYPOP_HEAD, BODYPOP_INFO, BODYPOP_EMPTY, BODYPOP_CLOSE = "이 대화를 시작한 이유", "정보 면 전체 보기", "본문이 없다", "닫기"
PLUS_LABEL = "첨부와 도구"     # ＋ 서랍 — ⋮(`MORE_LABEL`)와 이름이 같으면 화면 낭독기가 둘을 못 가른다
MENU_INFO = "이슈 정보"
MENU_FZ = "글자 크기"
MENU_SID = "받는 세션 바꾸기"
# ⋮ 메뉴 이름(이슈 #20061 결정 21) — 「켜기」는 쓰지 않는다
MENU_PIN, MENU_UNPIN = "이슈 고정", "고정 해제"
MENU_MODEL = "모델 바꾸기"
MENU_RELAUNCH = "다시 띄우기"
MENU_RELAY = "새 세션으로 넘어가기"      # 이슈 #20300 판단 1·2
MENU_RELAY_DIM = "{n}회차를 끄고 {m}회차로"   # 덧글 — 처음 값은 받는 세션 회차, 열 때 JS 가 지금 회차로 고친다


def _relay_dim(th):
    """⋮ 「새 세션으로 넘어가기」 덧글 처음 값 — 받는 세션 실이 없으면 빈 글."""
    return MENU_RELAY_DIM.format(n=int(th["n"]), m=int(th["n"]) + 1) if th and th.get("n") else ""
MENU_FIND = "이 대화에서 찾기"
MENU_DECS, MENU_DECNEXT = "결정 목록", "다음 결정"     # 대화 결정 카드의 다 답함 줄이 걷힌 뒤에도 남는 길(이슈 #20435)
MENU_VIEWSET = "보기 설정"
MENU_SCREEN = "화면 보내기"     # 서랍 칸도 같은 이름이다(이슈 #20110)
MENU_KILL = "세션 끄기"
MENU_STOP, MENU_STOP_NOTE = "모두 멈춤", "도는 도구가 끝나면 세운다"     # 조수 대화의 ⋮ 메뉴 멈춤(이슈 #20111 결정 30)
# 작성 줄 ＋ 서랍 칸 — (이름, 아이콘). 파일 셋은 `input type=file`, 나머지는 단추·링크다
DRAWER_PIC, DRAWER_CAM, DRAWER_FILE, DRAWER_SID = "사진", "카메라", "파일", "받는 세션"
# 보내기 길게 누르기 메뉴(이슈 #2395 C) — (보내는 때 `when`, 이름, 설명). 서버 계약은 `sessionchat` POST 의 `when`
SEND_WHEN = (("now", "지금 끼워 넣기", "도구 뒤에 읽힌다"), ("after", "끝난 뒤 보내기", "이 턴이 끝나면 넘긴다"),
             ("stop", "멈추고 보내기", "지금 도구가 끝나면 세우고 넘긴다"))
QUICK_LABEL = "빠른 명령과 스킬"
# 글 칸 안내 줄의 덧말(이슈 #20289 판단 18) — 「Ctrl Enter 보내기 · 」 뒤에 붙는다
COMPOSE_HINT_MORE = '<kbd>Ctrl</kbd><kbd>Shift</kbd><kbd>Enter</kbd> 보내는 때 · <kbd>Ctrl</kbd><kbd>S</kbd> 임시저장 · '


# ── 음성 메시지(이슈 #20347) ────────────────────────────────────────────────────────────────────────────
# 받아쓰기를 할 수 있을 때만(`voice_on`) 입구·그릇·스크립트가 선다. 안의 글과 상태는 `web/talkrec.js` 가 짓는다. 이름과 글의 정본은
# `specs/2026-12-11-20253-pan5-mockups/decisions.md` 판단 11·13·14·58·60
VOICE_NAME = "음성 메시지"
VOICE_TIP = f"{VOICE_NAME} — Alt+V"
VOICE_REC_LABEL = f"{VOICE_NAME} 녹음"
VOICE_HINT = f'<kbd>Alt</kbd><kbd>V</kbd> {VOICE_NAME} · '
VOICE_RULE = ("둥근 보내기는 받아쓰면 바로 보낸다 · 고치기는 받아쓴 글을 글 칸에 넣는다"
              '<span class="tk-vtouch"> · 마이크를 누른 채 말하면 뗄 때 보낸다 · 화면을 끄거나 다른 앱으로 가면 녹음이 선다</span>')      # 데스크톱은 다른 창을 봐도 녹음한다


# 음성 대화(이슈 #20349) — 입구(서랍 칸·⋮ 메뉴 줄)와 처음 한 번 규칙, 모드 줄 그릇. 모드 줄 안은 `web/talkvoice.js` 가 짓는다.
# 이름과 글의 정본은 같은 결정서 판단 34·58·61
LOOP_NAME = "음성 대화"
LOOP_KEY = "Alt+Shift+V"
LOOP_INTRO_HEAD = f"{LOOP_NAME} — 처음 한 번"
LOOP_INTRO = (f'<b>{LOOP_INTRO_HEAD}</b><ul>'
              '<li>차례로 주고받는다. 답이 오면 들려주고 내 차례가 된다</li>'
              '<li>말이 멎으면 「곧 보낸다」를 2초 센다 — 그 사이 말하면 이어 듣는다</li>'
              # 화면 켜 두기와 꺼지면 서기는 손가락 폰의 일이다(판단 38·39)
              '<li class="tk-vtouch">화면을 켜 둔다. 끄거나 다른 앱으로 가면 듣기와 들려주기가 선다</li></ul>'
              '<div class="acts"><button type="button" class="btn ghost" data-vl="close">닫기</button>'
              '<button type="button" class="btn pri" data-vl="go">시작</button></div>')
# 모드 줄의 아이콘 가운데 JS 만 그리는 것 — 글자 그대로 적어야 폰트 재생성 스캔(`icon_scan`)이 본다
LOOP_ICONS = ("volume_up", "volume_off")


# ── 통화(이슈 #20871) ─────────────────────────────────────────────────────────────────────────────
# 걸 수 있는 관제소에서만(`call_on`) 단추와 그릇이 선다. 안의 글과 상태는 `web/talkcall.js` 가 짓고, 통화를 쥔 것은 맨 위 문서의 `wdCall`(`web/call.js`)이다.
# 이름과 글의 정본은 `specs/2026-12-31-voice-call-20871-mockups/decisions.md`
CALL_NAME = "통화"
CALL_TIP = f"{CALL_NAME} — Alt+Shift+C"
CALL_HINT = f"<kbd>Alt</kbd><kbd>Shift</kbd><kbd>C</kbd> {CALL_NAME} · "
CALL_HINT_ON = ('<span class="cmphint tk-chint" aria-hidden="true"><span><kbd>Alt</kbd><kbd>Enter</kbd> 지금 보내기 · <kbd>Alt</kbd><kbd>X</kbd> 취소 · '
                '<kbd>Alt</kbd><kbd>U</kbd> 고치기 · <kbd>Alt</kbd><kbd>M</kbd> 음소거 · '
                '<kbd>Esc</kbd> 대답 멈춤 · '
                '<kbd>Alt</kbd><kbd>Shift</kbd><kbd>C</kbd> 끝내기</span></span>')
CALL_RULE_HEAD = f"{CALL_NAME} — 처음 한 번"
CALL_RULE = (f'<div class="g"><b>{CALL_RULE_HEAD}</b><ul><li>말하면 대답이 멎는다</li><li>결정과 되돌리기 어려운 일은 화면에서 누른다</li>'
             '<li>잘못 알아들었으면 다시 말하면 된다. 시작하기 전이면 고쳐진다</li><li>끝내도 맡긴 일은 계속된다</li><li class="tk-vtouch">화면이 켜져 있는 동안만 이어진다</li>'
             # 앱이 쥔 통화의 다섯째와 여섯째 — `web/talkcall.js` 가 `.app` 을 달면 위의 것과 바뀐다
             '<li class="tk-vapp">화면을 꺼도 이어진다. 이어폰을 두 번 터치하면 음소거다</li><li class="tk-vapp">음소거를 길게 누르면 소리와 마이크를 바꾼다</li></ul></div>'
             '<button type="button" class="btn ghost" data-cl="rule">알겠다</button>')
# 통화 줄의 아이콘 가운데 JS 만 그리는 것 — 글자 그대로 적어야 폰트 재생성 스캔(`icon_scan`)이 본다
CALL_ICONS = ("call", "call_end", "stop_circle", "mic", "mic_off", "edit_note", "volume_up", "progress_activity", "sync", "pause_circle", "outbox", "cloud_off",
              "warning", "computer", "send", "hourglass_top", "check_circle", "rule", "undo", "more_horiz", "edit", "expand_more", "expand_less", "headphones", "smartphone")
CALL_WHY = {"bye": "말로 끝냈다", "idle": "말이 없어 끝났다", "long": "한 통화의 상한이 차 끝났다", "net": "연결이 끊겨 끝났다", "closed": "이슈가 닫혀 끝났다",
            "engine": "통화 엔진이 멈춰 끝났다", "restart": "관제소가 다시 켜져 끝났다"}
CALL_HANDS = {"sent": "맡았다", "hold": "곧 시작한다", "failed": "시작하지 못했다", "dropped": "취소함"}      # `way` 가 없는 옛 기록의 꼬리
# 내 말풍선의 다음 줄(상태 표 — specs/2026-12-31-voice-call-20871-mockups/understood/decisions.md). 상태 → (그림, 첫 줄, 둘째 줄), 「@」 는 그 때다.
# 도는 통화의 것은 `web/talkcall.js` 의 `NEXT` 이고 같은 글이다(시험이 견준다). 여기 있는 것은 서버가 그리는 것뿐이다
# `done` 은 일하던 차례가 끝나 답이 섰다는 것까지다. 「끝냈다」라고 적으면 확인 카드만 올린 배포 부탁에도 된 것처럼 선다
CALL_NEXT = {"answer": ("call", "답했다 · @", ""), "hold": ("outbox", "곧 시작한다", ""), "ask": ("rule", "곧 카드로 묻는다", "누르기 전에는 안 한다"),
             "redo": ("outbox", "곧 바꿔 시작한다", "앞서 한 말 대신 한다"), "fixing": ("outbox", "시작을 멈췄다", "고치는 동안 시작 안 한다"),
             "talkover": ("outbox", "시작을 멈췄다", ""), "held": ("warning", "시작 안 했다", "통화가 끝났다"),
             "sent": ("outbox", "맡았다 · @", ""), "work": ("hourglass_top", "하는 중", ""), "done": ("check_circle", "답했다 · @", ""),
             "swapsent": ("outbox", "아래 말로 바꿔 맡았다", ""), "fail": ("warning", "시작하지 못했다", ""), "card": ("rule", "말로는 답이 안 된다", "카드에서 누르면 된다"),
             "unclear": ("warning", "못 알아들었다", "다시 말하면 된다"), "noans": ("warning", "대답을 못 했다", "다시 말하면 된다"),
             "drop": ("undo", "취소했다 · @", ""), "keep": ("undo", "안 바꿨다 · @", "앞서 한 말 그대로다"), "swap": ("undo", "시작 안 했다", "아래 말로 이어졌다"),
             "over": ("undo", "시작 안 했다", "통화가 끝났다"), "cancel": ("undo", "위 말을 취소했다 · @", "")}
CALL_RAW_SENT = "들린 말 그대로 갔다"
CALL_ONE = {"stop": "멈춤", "undo": "취소", "resend": "다시 보내기"}      # 맡긴 말풍선의 글자 단추 — 이름은 `sessionchat.SA_ONE` 것이다


def call_on(issue):
    """이 대화에 통화 입구를 세우나 — 걸 수 있는 관제소이고 닫힌 임시 조수가 아닐 때."""
    return ui.call_on() and not closed_temp(issue)


def call_slots():
    """바닥 칸 그릇 넷(오류 줄·처음 한 번 규칙·고치는 판·통화 줄) — 처음엔 숨고 JS 가 편다."""
    return (f'<div class="tk-cerr" role="alert" hidden></div><div class="tk-crule" role="note" hidden>{CALL_RULE}</div>'
            f'<div class="tk-cfix" role="group" hidden></div>'
            f'<div class="tk-call" role="group" aria-label="{CALL_NAME}" tabindex="-1" hidden></div>')


def _span(a, b):
    """두 때 사이 「2:31」."""
    n = max(0, int((datetime.datetime.fromisoformat(b) - datetime.datetime.fromisoformat(a)).total_seconds()))
    return f"{n // 60}:{n % 60:02d}"


def _call_fold(it, key):
    """끝난 통화의 접는 한 줄 — 「통화 2:31 오간 말 5 · 맡긴 일 1」. 여닫는 것은 `web/talkcall.js` 다(편 것은 그 화면의 기억)."""
    c = it["call"]
    n = len({ln["mid"] or ln["id"] for ln in c["lines"] if ln["hand"] == "sent"})      # 이어 한 말 여럿이 글 하나로 간다
    bits = [f'오간 말 {len(c.get("said") or c["lines"])}'] + ([f"맡긴 일 {n}"] if n else []) + ([CALL_WHY[c["why"]]] if c["why"] in CALL_WHY else [])
    return _keyed(key, "div", "ln cfold",
                  f'<button type="button" data-cf="{int(c["id"])}" aria-expanded="false">{ui.icon("call")}<span class="g"><b>{CALL_NAME} {_span(c["started"], c["ended"])}</b> '
                  f'<span class="m">{" · ".join(bits)}</span></span>{_hm(c["ended"])}{ui.icon("expand_more")}</button>', _attrs(it))


def _call_rows(ln):
    """그릴 뜻 줄 `[{"t", "was"?, "k"}]` — `mean` 은 `calllog.calls` 가 목록으로 푼 것이다. 빈 목록이면 들린 말만 선다."""
    return [r for r in ln.get("mean") or [] if isinstance(r, dict) and (r.get("t") or r.get("was"))]


def _call_say(ln, s, pen=False):
    """내 말풍선의 윗부분 — 들린 말과 알아들은 뜻. `web/talkcall.js` 의 `sayHtml` 과 같은 꼴이라 도는 말풍선을 이어받아도 뛰지 않는다.
    `pen` 이면 누르면 고치고, 아니면 들린 말이 펴진다. 말 「취소」는 안 눌린다."""
    rows, text = _call_rows(ln), ui.esc(ln["heard_text"])
    solo = all(r.get("k") == "card" for r in rows)
    label = "고쳐 적음" if ln.get("typed") else "다시 들은 말" if ln.get("exact") else "들린 말"
    off = s == "cancel"
    body = "".join(
        f'<span class="mrow{" chg" if "was" in r else ""}">'
        + (f'<span class="old"><span class="sr">고치기 전 </span><s>{ui.esc(r["was"])}</s></span>' if r.get("was") else "")
        + (f'<span>{ui.esc(r["t"])}</span>' if r.get("t") else "")
        + (f'<span class="tag">{ui.icon("rule")}카드로 묻는다</span>' if r.get("k") == "card" and r.get("t") and not solo else "") + "</span>" for r in rows)
    how = " disabled" if off else ' data-ct="fix" title="고치기 — Alt+U"' if pen else ' data-ct="roll" aria-expanded="false" title="들린 말 모두 보기"'
    return (f'<button type="button" class="say"{how}><span class="raw"><span class="rt"><b>{label}</b>{" " + text if rows else ""}</span>'
            + ("" if off else ui.icon("edit" if pen else "expand_more")) + "</span>"
            + (f'<span class="mean txt">{body}</span>' if rows else f'<span class="hd2 txt">{text}</span>') + "</button>")


def _call_next(icon, line, sub="", tone="", btn="", cls="nx"):
    """말풍선의 아랫줄 — 첫 줄은 시스템이 할 일, 둘째 줄은 까닭, 오른쪽은 글자 단추 하나."""
    return (f'<div class="next{" " + tone if tone else ""}">{ui.icon(icon)}<span class="nxt"><span class="{cls}">{line}</span>'
            + (f'<span class="ns">{ui.esc(sub)}</span>' if sub else "") + f"</span>{btn}</div>")


def _call_own_state(line, lad):
    """맡긴 글의 지금 상태 줄(`sentact.look` 의 글)과 사다리 → (상태 이름, 둘째 줄). 표에 없는 것(멈춤 뒤의 글, 옮긴 글, 기다리는 글)은 이름이 빈다 —
    그 글을 그대로 쓴다(처리 규칙 11)."""
    head, _, why = line.partition(" · ")
    if head in ("받음", "깨우는 중"):
        return "sent", ""
    if head == "읽음":
        return "work", why
    if head == "전달 안 됨":
        return "fail", why
    if line == "아래 글로 바꿨다":
        return "swapsent", ""
    if not line or head.startswith("답함") and not why:
        return "done", ""
    return "", ""


_SA_LINE_RE = re.compile(r'<div class="sa-line([^"]*)">(.*?)</div></div>\Z', re.S)
_SA_ROW_RE = re.compile(r'\A<div class="ln mine"([^>]*)>')


def _call_own(html, ln, lad):
    """통화에서 맡긴 글의 말풍선 — `sessionchat._mine_html` 이 지은 줄을 통화의 말풍선 꼴로 바꾼다. 상태 줄(`.sa-line`), 그림 자리(`.sa-one`), 점 셋 메뉴는
    그대로 쓰므로 누름과 멈춤은 `web/sentact.js` 가 한다. 그림 단추만 글자가 되고, 넘긴 글 대신 뜻이 선다."""
    pre, side, rest = html.partition('<div class="sa-side">')
    got, row = _SA_LINE_RE.search(pre), _SA_ROW_RE.match(html)
    if not (side and got and row):
        return html
    side, menu, rest = rest.partition('<div class="sa-menu"')
    sent = re.search(r"<time>.*?</time>", side)
    icon = re.search(r'data-sa="(\w+)"', side)[1]
    name = re.search(r' aria-label="([^"]*)"', side)[1]
    raw = _html.unescape(re.sub(r"<[^>]+>", "", got[2]))
    s, why = _call_own_state(raw, lad)
    if s == "done":
        end = transcript._epoch(lad["ans"]) if lad and lad.get("ans") else None
        at = f"<time>{_hms(end * 1000)}</time>" if end else ""
    else:
        at = sent[0] if sent else ""
    if s:
        ic, line, sub = CALL_NEXT[s]
        line = line.replace("@", at) if at else line.replace(" · @", "")
        sub = why or sub or (CALL_RAW_SENT if s == "sent" and not _call_rows(ln) else "")
    else:
        ic, line, sub = "outbox", got[2], ""
    if s == "fail" and 'data-sa="resend"' in rest:
        icon, name = "resend", CALL_ONE["resend"]
    pen = s in ("sent", "work", "fail")
    more = ' aria-haspopup="menu" aria-expanded="false"' if icon == "more" else ""
    btn = (f'<button type="button" class="sa-one nb" data-sa="{icon}" aria-label="{name}" title="{name}"{more}>'
           + (ui.icon("more_horiz") if icon == "more" else f"<span>{CALL_ONE[icon]}</span>") + "</button>")
    tone = {"done": "ok", "fail": "bad"}.get(s, "bad" if "bad" in got[1] else "")
    inner = (f'<div class="sa-tb s-{s or "pulled"}">{_call_say(ln, s, pen)}'
             + _call_next(ic, line, sub, tone, btn, "sa-line" + (got[1] if s != "work" else "")) + "</div>" + menu + rest)
    new = f'<div class="ln mine turn"{row[1]}>{inner}'
    return _DATA_H_RE.sub(lambda m: re.sub(r'data-h="[^"]*"', f'data-h="{hashlib.sha1(new.encode()).hexdigest()[:10]}"', m[0]), new, count=1)


def _call_line(it, key):
    """통화의 오간 말 한 줄 — `web/talkcall.js` 가 도는 통화에 그리는 것과 같은 꼴이다. 접힌 동안 숨는 것은 CSS 다(`data-cof`). 끝난 뒤에도 마저 세는 말
    (`stand`)은 접히지 않고 `data-cw` 를 단다 — 그 통화를 하던 화면은 제 말풍선을 두고 이 줄을 숨긴다. `way` 가 없는 옛 기록은 옛 꼴이다."""
    ln = it["said"]
    text, attrs = ln["text"], _attrs(it) + (' data-cw="1"' if it.get("stand") else f' data-cof="{int(it["call_id"])}"')
    if ln["who"] == "me" and ln.get("way"):
        s = ln["way"] if ln["way"] in CALL_NEXT else "over"
        ic, line, sub = CALL_NEXT[s]
        at = _hm(ln["at"] if s == "answer" else (ln.get("updated") or "")[:19] or ln["at"])
        return _keyed(key, "div", "ln cln me turn", f'<div class="sa-tb s-{s}">{_call_say(ln, s)}{_call_next(ic, line.replace("@", at), sub)}</div>', attrs)
    if ln["who"] == "me":
        hand = CALL_HANDS.get(ln["hand"], "")
        return _keyed(key, "div", "ln cln me", f'<div class="b"><span class="tx">{ui.esc(text)}</span><div class="tail">'
                      + (f'{ui.icon("outbox")}{hand} · ' if hand else "") + f'{_hm(ln["at"])}</div></div>', attrs)
    at = ln["heard"]
    said, rest = (text, "") if at is None else (text[:at], text[at:])
    cut = "" if at is None or not rest else "여기까지 말하고 멎었다" if said else "말하기 전에 멎었다"
    return _keyed(key, "div", "ln cln", f'{ui.icon("call")}<div class="tx"><span class="sr">통화 답 </span>{ui.esc(said)}'
                  + (f'<span class="rest">{ui.esc(rest)}</span>' if rest else "") + (f'<span class="cut">{cut}</span>' if cut else "") + "</div>", attrs)


def voice_on(issue):
    """이 대화에 음성 메시지 입구를 세우나 — 받아쓰기를 할 수 있고 닫힌 임시 조수가 아닐 때."""
    return chatstt.ready() and not closed_temp(issue)


def voice_slots():
    """바닥 칸 그릇 다섯(첫 녹음 규칙 줄·오류 줄·녹음 줄·음성 대화의 처음 한 번 규칙과 모드 줄) — 처음엔 모두 숨고 JS 가 편다."""
    return (f'<div class="tk-vrule" role="note" hidden>{VOICE_RULE}</div><div class="tk-verr" role="alert" hidden></div>'
            f'<div class="tk-vrec" role="group" aria-label="{VOICE_REC_LABEL}" hidden></div>'
            f'<div class="tk-vintro" role="dialog" aria-label="{LOOP_INTRO_HEAD}" hidden>{LOOP_INTRO}</div>'
            f'<div class="tk-vloop" role="group" aria-label="{LOOP_NAME}" tabindex="-1" hidden></div>')


def _said_attrs(said, items):
    """조각 뿌리의 `data-said`(받는 세션에서 마지막으로 끝난 턴의 마지막 세션 글 열쇠)와 `data-said-at`(그 턴이 끝난 때, ms).
    `said` 는 `talkflow.build` 의 값이다. 그 줄이 조각에 실리지 않았으면 열쇠는 비운다 — 때는 남는다."""
    key, at = said or ("", None)
    if key and not any(f' data-k="{ui.esc(key)}"' in x for x in items):
        key = ""
    return f'data-said="{ui.esc(key)}" data-said-at="{"" if at is None else at}" '


def _voice_lines(conn, iid, rows, keys, now):
    """흐름 끝 받아쓰는 말풍선 — 예상 시간은 글이 아직 없는 행만 잰다."""
    etas = {r["id"]: chatstt.eta(conn, r["voice_dur"]) for r in rows if r["state"] == "stt" and not r["text"]}
    return chatstt_view.lines(iid, rows, keys=keys, now=now, etas=etas)


# ── 일반 대화(이슈 #20544 판 1 Task 8) ─────────────────────────────────────────────────────────────────────
# 이슈 없는 대화도 이 면을 쓴다. 갈리는 자리는 머리, ⋮ 메뉴, 서랍, 이력 접기, 지금 줄뿐이고 모두 `is_plain` 으로 가른다 — 이슈로 바꾸면
# (`kind` 가 바뀌면) 다음 그림부터 보통 이슈 꼴이다(판단 41). 글은 시안 `decisions.md` 판단 7·12·19·49 다.
PLAIN_BACK = f"뒤로 — {plainchat.NAME}"
PLAIN_PROMOTE, PLAIN_RENAME, PLAIN_ARCHIVE, PLAIN_UNARCHIVE = "이슈로 바꾸기", "이름 바꾸기", "보관", "목록으로 되돌리기"
PLAIN_DELETE = "지우기"      # 보관한 대화에만 선다(이슈 #20618)
PLAIN_PIN, PLAIN_UNPIN, PLAIN_PLACE = "고정", "고정 풀기", "다른 폴더에서 새로 시작"
PLAIN_NUM = "번호 #{iid} — 커밋과 머지 큐에 남는 번호"
PLAIN_NOREPO = repos.NO_REPO_NAME


def is_plain(issue):
    """일반 대화의 면인가 — 이슈가 된 대화는 보통 이슈다."""
    return tracker.is_chat(issue)


def is_outside(pc):
    """관제소 밖(터미널이나 `claude agents`)에서 시작한 대화인가 — `pc` 는 `plainchat.get` 의 행이다."""
    return str((pc or {}).get("nonce") or "").startswith(plainoutside.KEY_HEAD)


def plain_place(conn, issue):
    """머리 첫 자리 글 — 「<저장소> 폴더」, 저장소 없이 연 대화는 「저장소 없음」(판단 7)."""
    key = repos.tag_repo(issue.get("tags")) or repos.scope_of(conn, issue["id"])
    if not key or key == repos.NO_REPO:
        return PLAIN_NOREPO
    return f"{repos.names(conn).get(key, key)} 폴더"


def _pc_attrs(iid, op):
    """이 대화에 하는 일 하나의 손잡이 속성 — 누르면 `POST /talk/<번호>/<op>`(계획 D2)다."""
    return f'data-pc-op="{op}" data-pc-url="{ui.base()}{plainchat.PATH}/{int(iid)}/{op}"'


def _pc_item(iid, op, ic, name, *, role="menuitem", attrs="", tail="", cls=""):
    return (f'<button type="button" class="tk-mi{cls}" role="{role}" {attrs}{_pc_attrs(iid, op)}>{ic}'
            f'<span class="l">{name}</span>{tail}</button>')


def _plain_menu(iid, facts):
    """⋮ 메뉴에서 일반 대화만의 줄 → (맨 위 줄들, 세션 줄 뒤, 끝 줄). 보관은 맨 위 묶음에 둔다 — 끝에 두면 폰에서 메뉴를 굴려야
    보인다(이슈 #20618). 「지우기」는 보관한 동안만 보인다(`web/plainops.js` `archRow` 가 켜고 끈다). 번호는 화면 어디에도 없고 여기 끝 한 줄뿐이다(판단 19)."""
    on = bool(facts["pinned"])
    top = (_pc_item(iid, "unpin" if on else "pin", ui.icon("push_pin", fill=on), PLAIN_UNPIN if on else PLAIN_PIN,
                    role="menuitemcheckbox", attrs=f'aria-checked="{"true" if on else "false"}" ',
                    tail="<kbd>t</kbd>" if ui.hotkeys_on() else "")
           + _pc_item(iid, "rename", ui.icon("edit"), PLAIN_RENAME)
           + _pc_item(iid, "promote", ui.icon("add_task"), PLAIN_PROMOTE))
    arch = (_pc_item(iid, "unarchive", ui.icon("undo"), PLAIN_UNARCHIVE) if facts.get("archived") else
            _pc_item(iid, "archive", ui.icon("inventory_2"), PLAIN_ARCHIVE))
    arch += _pc_item(iid, "delete", ui.icon("delete"), PLAIN_DELETE, cls=" risk", attrs="" if facts.get("archived") else "hidden ")
    # 관제소 밖에서 시작한 대화는 늘 시작한 대화라 폴더를 못 바꾼다(`plainchat.place`) — 눌러 봐야 거절이라 줄을 세우지 않는다
    place = "" if facts.get("outside") else _pc_item(iid, "place", ui.icon("source"), PLAIN_PLACE)
    return (top + arch, place, f'<div class="tk-mnum" role="none">{PLAIN_NUM.format(iid=int(iid))}</div>')


def _plain_hint():
    """글 칸 아래 안내 줄 — 일반 대화는 한 줄로 늘 선다(시안 `talk-1280`). 글자 키 `r` 과 ← 는 단축키를 켰을 때만 먹어 그때만 적는다.
    꼴과 폰에서 감추기는 `ui.compose_hint` 의 class 를 쓴다."""
    on = ui.hotkeys_on()
    return ('<span class="cmphint" aria-hidden="true"><span>' + ("<kbd>r</kbd> 글 쓰기 " if on else "")
            + "<kbd>Ctrl</kbd><kbd>Enter</kbd> 보내기 <kbd>Esc</kbd> 글 칸 밖으로"
            + (" <kbd>←</kbd> 목록으로" if on else "") + "</span></span>")


def plain_rest(view):
    """일반 대화가 쉬는 꼴 → `"done"`(답을 마침)·`"stop"`(멈춤)·`"term"`·`"termask"`·`""`(쉬는 중이 아니거나 한도처럼 따로 말할 것이 있다). 세션이 떠 있는지는
    화면이 말하지 않는다 — 보내면 어느 쪽이든 이어진다(판단 12). 사람이 멈춘 턴과 답 없이 끊긴 턴이 「멈춤」이다(목록의 판정
    `plainlist._judge` 와 같은 자). 사람 터미널에 켜져 있는 세션은 쉬는 동안 그 사실을 말한다 — `"term"`, 소켓 글을 바로 받는 설정이 없는
    PC 면 `"termask"`(설계서 4.4)."""
    nl = (view or {}).get("nl") or {}
    if nl.get("kind") not in ("idle", "gone") or nl.get("pending") or nl.get("case") is not None or nl.get("limit"):
        return ""
    if nl.get("term"):
        return "term" if sessionchat.inbound_ok() else "termask"
    if nl.get("sub") == "stopped":
        return "stop"
    rows = (view or {}).get("rows") or []
    tn = (transcript.turns(rows) or [None])[-1]
    if tn is None:
        return "done" if nl["kind"] == "idle" else "stop"
    end, stop = tn["end"], tn["hook_stop"]
    if end:
        return "stop" if end.get("why") == "interrupt" or (stop and stop["msg"].startswith(sessionctl.STOP_HEAD)) else "done"
    return "done" if transcript._ends_with_say(rows) else "stop"


# 세션이 없는 대화의 안내 칸(Task 11, 판단 21·23·37·46) — 사실은 `plainchat.start_card` 가 주고 여기서는 그리기만 한다. 흐름 자리에 쓴 글과 안내가
# 서고, 바닥은 한 줄 안내(`foot`)거나 글 칸이다. 단추는 `data-pc-do`, 글 칸의 갈래는 조각의 `data-card`·`data-send`·`data-later` 로
# `web/plainops.js` `cards` 가 읽는다
CARD_HOLD, CARD_BOOT = "계정 여유 기다림", "띄우는 중"
CARD_WORD = {"hold": "아직 안 보냈다", "boot": "받아 둠", "recalled": "거둔 글"}
CARD_STATE = {"trust": "못 띄움", "glitch": "못 띄움", "hold": CARD_HOLD, "boot": CARD_BOOT, "recalled": CARD_WORD["recalled"]}      # 폰 부제의 첫 낱말
CARD_PH = {"hold": "덧붙일 글 — 시작할 때 함께 간다", "gone": "새로 시작할 첫 글"}
CARD_GONE = ("새로 시작", "같은 폴더에서 새로 시작한다. 앞 대화는 지워져 세션이 모른다")
PLAIN_RESTARTED = "앞 대화는 지워져 세션이 모른다"


def plain_card(conn, iid, ths=(), now=None):
    """`plainchat.start_card` 에 화면만의 꼴 하나를 더한 것 — 첫 세션을 띄우는 중이면 `kind="boot"` 다. 세션 행은 발사가 돌아온 뒤에 서고 기록은
    CLI 가 1초쯤 뒤에 짓는다 — 행만 선 그 사이(`ths` 에 기록 있는 실이 없다)도 띄우는 중이다. 보관이 지난 대화로 읽으면 이슈의 「새 회차 띄우기」가
    선다. 띄우는 중은 턴이 일 중(`work`)이고, 제 세션(남과 안 나눈 실)이 아직 없거나 있어도 기록이 없고, 발사가 끝나기 전(`plainlist.STUCK_S` 초 —
    그 뒤는 목록이 못 띄운 것으로 읽는다)일 때만이다. `now` 는 epoch 초."""
    card = plainchat.start_card(conn, iid)
    if card is not None:
        return card
    row = plainchat.get(conn, iid)
    if row is None or row["kind"] != tracker.CHAT_KIND or row["turn"] != "work":
        return None
    own = [t for t in ths if t["only"]]
    if any(t["path"] for t in own) or (ths and not own):
        return None
    import plainlist
    at = plainchat._parse(row["turn_at"]) or plainchat._parse(row["created"])
    if at is not None and ((datetime.datetime.fromtimestamp(now) if now else datetime.datetime.now()) - at).total_seconds() >= plainlist.STUCK_S:
        return None
    return {"kind": "boot", "text": row["body"] or "", "files": plainchat._files(conn, iid, row["created"]), "at": row["created"], "title": "",
            "body": "", "help": "", "why": "", "actions": [], "foot": "세션을 띄우는 중이다. 뜨면 여기서 이어 쓴다"}


def _card_stamp(conn, iid, memo):
    """안내 칸과 여유 줄이 바뀌면 도장도 바뀌게 — 여유는 요청 하나에 한 번만 잰다."""
    key = ("plain_room", int(iid)) if driver.by_model(conn) else "plain_room"        # 구동기를 둘 다 켰으면 대화의 모델마다 다르다
    if key not in memo:
        # 멈춘 세션을 깨우는 것과 새로 시작하는 것이 갈리는 것도 구동기를 둘 다 켰을 때뿐이다(`_card_send`)
        memo[key] = tuple(r[k] for w in ((False, True) if isinstance(key, tuple) else (False,)) for r in (plainchat.room(conn, of=iid, wakes=w),)
                          for k in ("state", "at", "used", "wake_off"))
    return (_one(conn, "SELECT p.hold_at, p.fail_kind, p.fail_text, p.recalled_at, p.turn, p.created, i.body, i.tags FROM plain_chat p"
                       " JOIN issue_live i ON i.id=p.issue_id WHERE p.issue_id=?", (int(iid),)), memo[key])


def _card_places(conn):
    """「폴더 바꾸기」 판의 줄 — 새 대화 칸의 폴더 판과 같은 폴더, 같은 차례다."""
    import plainpage
    return "".join(f'<button type="button" class="po-f" data-repo="{ui.esc(k)}"{"" if ok else " disabled"}>{ui.icon("source")}'
                   f'<span class="l">{ui.esc(n)} <span class="n">{ui.esc(s)}</span></span></button>' for k, n, s, ok in plainpage._places(conn)[0])


def _card_html(conn, iid, card, keys):
    """흐름 자리의 줄들 — 쓴 글 말풍선과 안내 칸. 기록이 지워진 대화는 안내 한 줄뿐이다(판단 21)."""
    kind, out = card["kind"], []
    bad = kind in ("trust", "glitch")
    if kind != "gone":
        files = "".join(f'<a class="pill tm-file" href="{ui.base()}/issues/{int(iid)}/file/{f["id"]}" download>{ui.icon("attach_file")}{ui.esc(f["name"])}</a>'
                        for f in card["files"])
        out.append(_keyed(keys("pc:me"), "div", "ln mine pc-me" + (" bad" if bad else ""),
                          "<div>" + (f'<div class="txt" data-pc-mine>{ui.esc(card["text"])}</div>' if card["text"] else "")
                          + (f'<div class="files">{files}</div>' if files else "")
                          + f'<div class="pc-when">{"못 보냈다" if bad else CARD_WORD[kind]} <span class="num">{ui.esc(card["at"][11:16])}</span></div></div>'))
    if kind == "boot":
        return out
    acts = "".join(f'<button type="button" class="btn sm {"pri" if a["pri"] else "ghost"}" data-pc-do="{a["op"]}"'
                   f'{" aria-haspopup=dialog" if a["op"] in ("place", "edit") else ""}>{ui.icon(a["icon"])}{ui.esc(a["label"])}</button>'
                   for a in card["actions"] if a["op"] != "restart")          # 새로 시작하기는 글 칸의 보내기 단추가 맡는다
    tone, ic = ("dan", "warning") if bad else ("warn", "token") if kind == "hold" else ("", "undo" if kind == "recalled" else "inventory_2")
    inner = (f'{ui.icon(ic)}<div><b>{ui.esc(card["title"])}</b>' + (f'<p>{ui.esc(card["body"])}</p>' if card["body"] else "")
             + (f'<div class="pc-acts">{acts}</div>' if acts else "") + (f'<p class="dim">{ui.esc(card["help"])}</p>' if card["help"] else "")
             + (f'<details class="pc-why"><summary>못 띄운 까닭{ui.icon("expand_more")}</summary><pre>{ui.esc(card["why"])}</pre></details>' if card["why"] else "")
             + (f'<template class="po-places">{_card_places(conn)}</template>' if "place" in (a["op"] for a in card["actions"]) else "") + "</div>")
    return out + [_keyed(keys("pc:card"), "div", f"pc-card {tone}".rstrip(), inner, ' role="alert"' if bad else ' role="note"')]


def _card_now(card):
    """안내 칸이 선 동안의 지금 줄. 글 칸이 없으면 `foot` 한 줄이 글 칸 자리를 대신한다. `data-rest` 는 폰에서도 남기라는 표지다."""
    if card["foot"]:
        return f'<div class="now" data-kind="none" data-rest="foot"><span class="d"><span class="txt">{ui.esc(card["foot"])}</span></span></div>'
    head, text, tone = (CARD_HOLD, card["title"], "warn") if card["kind"] == "hold" else (*CARD_GONE, "idle")
    return (f'<div class="now" data-kind="none" data-rest="{card["kind"]}"><span class="k {tone}">{ui.icon("token") if tone == "warn" else ""}{ui.esc(head)}</span><span class="d"><span class="txt">{ui.esc(text)}</span></span></div>')


def _card_send(conn, iid, view, card, rest):
    """글 칸이 보내는 길 → 조각 속성. `data-send` 보내기 단추 이름(빈 글이면 「보내기」), `data-later` 는 여유가 돌아오면 보내는 갈래, 여유 줄은
    `data-room`(판단 38 — 뜬 세션에는 바로 들어가니 멈춘 대화에만 선다)."""
    kind = card["kind"] if card else ""
    if kind == "hold":          # 덧붙이는 글도 기다리는 글과 함께 간다 — 여유 줄은 안내 칸과 지금 줄이 이미 말한다
        r = plainchat.room(conn, of=iid)
        return f'data-card="hold" data-send="{ui.esc("" if r["ok"] else r["label"])}" data-later="{int(not r["ok"])}" '
    if (kind and kind != "gone") or (not kind and (not rest or (view or {}).get("live"))):
        return f'data-card="{kind}" '
    r = plainchat.room(conn, of=iid, wakes=not kind)
    name = r["label"] if not r["ok"] else "같은 폴더에서 새로 시작" if kind else ""
    line = "" if r["ok"] else f'{r["head"]}\n{r["new" if kind else "send"]}'
    return f'data-card="{kind}" data-send="{ui.esc(name)}" data-later="{int(not r["ok"])}" data-room="{ui.esc(line)}" '


def _round_label(th):
    """받는 세션의 「n회차」 — 실이 없으면 빈 글. 칩(`who_chip`)과 같은 글이다."""
    return f'{int(th["n"])}회차' if th else ""


def _bar_html(iid, title, *, tags="", place=""):
    """폰 머리줄 — [‹ 뒤로](이슈 목록, JS 가 같은 출처에서 왔으면 뒤로 가기) · 제목 덩이(누르면 본문 팝업 `data-bp-open` — 이슈 #20420
    ④, `web/talkbody.js` 가 링크 기본을 막는다. JS 가 없으면 링크대로 정보 면이고 `data-face-go` 는 그때의 폰 `location.replace` 다 —
    `web/swipe.js` 「이슈 면 넘기기」 — 둘째 줄은 「상태 · #번호 · 컨텍스트 N%」 부제) · ⋮(`_hmore_html`, 이슈 #20420 ③ — ＋ 서랍
    「메뉴」 칸(이슈 #20071 결정 18)과 같은 메뉴 `.tk-menu` 를 연다. 서랍 칸도 남는다). 넓은 창은 CSS 가 숨긴다.
    ‹ 링크의 갈 곳은 목록을 안 거친 진입(알림·최근 칩·검색)의 몫이라 그 이슈가 서는 목록이다(이슈 #20145 r2 8.3 → #20243 판 3) — tags 에
    「기술지원」이 있으면 기술지원 창 목록(`fieldstart.PATH`), 없으면 이슈 목록. 목록에서 들어왔으면 JS 의 뒤로 가기가 떠난 목록·거르기 글
    그대로 돌린다.
    `place`(일반 대화, 이슈 #20544)를 주면 돌아갈 곳이 대화 목록이고, 제목은 정보 면으로 가지 않으며 둘째 줄에 번호 대신 폴더가 선다."""
    import fieldstart   # 함수 안 — fieldstart 는 issues 를 싣는다(대화 면 모듈 순환을 피한다)
    iid = int(iid)
    back_to = plainchat.PATH if place else fieldstart.PATH if fieldstart.FIELD_TAG in (tags or "").split(",") else "/issues"
    # 조수 창 모드(이슈 #20243)는 ‹ 를 안 그린다 — iframe 이 제 기록 칸이 없어 그 뒤로 가기가 바깥 쪽을 떠나게 한다(머리 줄도 CSS 가 감춘다).
    # 이슈 창·따로 창 안 문서(이슈 #20445)도 같다 — 닫기는 판·창 머리 줄의 몫이다
    back = "" if ui.secwin_on() or ui.iwin_on() else (
        f'<a class="tk-back tipdown" href="{ui.esc(ui.addr(back_to))}" data-stage-back{ui.tip(PLAIN_BACK if place else BACK_LABEL)} aria-label="{PLAIN_BACK if place else BACK_LABEL}">'
        f'{ui.icon("chevron_left")}</a>')
    if place:
        return (back + f'<span class="tk-tt"><span class="tk-tt1">{ui.esc(title)}</span>'
                '<span class="tk-subt"><i class="tk-dot mk open" aria-hidden="true"></i>'
                f'<span class="tk-subw"><span class="s1"><b>불러오는 중</b> · {ui.esc(place)}</span></span></span></span>' + _hmore_html())
    return (back +
            f'<a class="tk-tt" href="{ui.base()}/issues/{iid}{INFO_MARK}" title="{BODYPOP_HEAD}" data-face-go data-bp-open '
            'aria-haspopup="dialog">'
            f'<span class="tk-tt1">{ui.esc(title)}</span>'
            # 점과 부제는 처음 값(불러오는 중 — 흐린 빈 고리)이고 그 뒤는 페이지 JS 의 판정이 쓴다(이슈 #20026)
            f'<span class="tk-subt"><i class="tk-dot mk open" aria-hidden="true"></i>'
            f'<span class="tk-subw"><span class="s1"><b>불러오는 중</b> · #{iid}</span></span></span></a>'
            + _hmore_html())


def _hmore_html():
    """폰 머리 줄 오른쪽 끝 ⋮(이슈 #20420 ③, 결정 20420.1) — ＋ 서랍 「메뉴」 칸과 같은 메뉴 `#tk-menu` 를 연다(`web/sessionchat.js`
    `opener`). 열면 메뉴가 머리 줄 아래 오른쪽에 선다(`data-at="top"`). 넓은 창은 CSS 가 숨긴다(그 자리는 `.tk-dmore`). 폰 단계
    껍데기는 칸 문서 머리 줄을 감추고 제 머리 `#sg-more` 가 칸 창 `wdTalkMore.toggle()` 로 이 단추를 대신 누른다."""
    return (f'<button type="button" class="tk-hmore tipdown"{ui.tip(MORE_LABEL)} aria-label="{MORE_LABEL}" '
            f'aria-haspopup="menu" aria-expanded="false" aria-controls="tk-menu">{ui.icon("more_horiz")}</button>')


def _bodypop_html(iid, title, issue):
    """본문 팝업(이슈 #20420 ④, 결정 20420.1) — 머리 제목(폰 `.tk-tt`·넓은 창 `.tk-title`, 단계 껍데기는 `h1.sg-t`)을 누르면 선다.
    「이 대화를 시작한 이유」 머리 · `#번호 제목` · 이슈 본문(정보 면 본문과 같은 `md_html`) · 「정보 면 전체 보기」 링크 · 닫기.
    본문이 비면 흐린 한 줄. 데스크톱은 이 `<dialog>` 를 가운데 모달로(`showModal`), 폰은 안 마크업(`.tk-bpin`)을 셸 시트
    (`esqSheet` — 끌어 닫기·스크림·Esc·뒤로 가기)에 옮겨 연다. 여닫기는 `web/talkbody.js`. 뿌리 자식이고 머리 줄 밖이다."""
    iid = int(iid)
    text = str(issue.get("body") or "").strip()
    with textlinks.by_row(issue):
        inner = md_html(text) if text else f'<p class="muted tk-bpe">{BODYPOP_EMPTY}</p>'
    return (f'<dialog class="tk-bodypop" aria-labelledby="tk-bp-t">'
            f'<div class="tk-bpin"><div class="tk-bph"><h2 class="tk-bpt" id="tk-bp-t">{BODYPOP_HEAD}</h2>'
            f'<button type="button" class="btn ghost tk-bpx" data-bp-close title="{BODYPOP_CLOSE}" aria-label="{BODYPOP_CLOSE}">'
            f'{ui.icon("close")}</button></div>'
            f'<p class="tk-bpi"><span class="tk-bpn">#{iid}</span> {ui.esc(title)}</p>'
            f'<div class="tk-bpb">{inner}</div>'
            f'<a class="tk-bpl" href="{ui.base()}/issues/{iid}{INFO_MARK}" data-face-go>{ui.icon("info")}{BODYPOP_INFO}</a>'
            '</div></dialog>')


def _menu_html(iid, th, *, token, facts, role="", session="", plain=False, models=None, voice=False):
    """⋮ 메뉴(이슈 #20061 결정 3·4) — 세 묶음이고 줄마다 아이콘이다.

    1. 이슈와 세션에 하는 일: 이슈 고정(고정이면 「고정 해제」, `menuitemcheckbox`) · 모델 바꾸기(조정 이슈는 없다 — 조정자 호출은
       이슈 값을 안 쓴다) · 다시 띄우기(숨음 — 흐름 조각 `data-relaunch` 를 읽어 JS 가 켠다. 누르면 숨은 폼
       `POST /sessions/launch` 를 `back=talk` 로 보낸다) · 새 세션으로 넘어가기(숨음 — 산 세션이 있고 넘기는 중이 아닐 때 JS 가
       켠다, 이슈 #20300. 조정 이슈는 줄이 없다).
    2. 옮겨 가기와 보기(`.tk-mg2`): 다음 결정(`facts` 의 `next` — 열린 결정이 있는 다음 이슈, 없으면 숨음)과 결정 목록(이 둘은 넓은 창에도 선다, 이슈
       #20435) · 이슈 정보 · 대화 목록 · 이 대화에서 찾기 · 받는 세션 바꾸기(회차가 둘 이상일 때만 — 처음 값은
       `rounds`, 그 뒤는 JS 가 지금 회차로 고친다) · 보기 설정(도구 줄 보기·글자 크기·테마·새 창을 시트 한 장에).
       넓은 창은 이 묶음을 숨기고(머리 줄에서 빠진 단추는 묶음 끝 `_fold_items` 줄로 온다) 끝의 「화면 보내기」(`.tk-mgd`, 이슈 #20110 판단 5)만 세운다 — 폰은 거꾸로 ＋ 서랍 칸이 그 입구라
       이 줄을 숨긴다. 창을 안 싣는 새 창(`chrome=0`)에는 없다.
    3. 끊는 일(`.tk-mg3`, 숨음): 세션 끄기 — 산 세션일 때 JS 가 켠다. 조수·임시 조수 대화(`role`)는 그 위에 멈춤(`.tk-mgp`, 숨음)이 선다 —
       폰 보내기가 멈춤으로 바뀌지 않는 대신이다(이슈 #20111 결정 30). 일하는 중일 때 폰에서만 `web/talkmenu.js` 가 켠다.

    뿌리 속성은 JS 가 읽는 사실이다 — 모델 표(`models`, `_model_data` — `data-models`)와 `facts` 의 고정(`pinned`)·조정(`coord`)·이슈 다음 회차 값(`pm`·`pe`)·발사 설정(`dm`·`de`)·
    회차 수(`rounds`). `data-act` 는 `web/sessionchat.js`·`web/talkmenu.js` 가 받는다. 머리 줄(`<header>`) 밖 뿌리 자식이다(머리
    줄 그물이 손잡이 수를 센다).

    `plain`(일반 대화, 이슈 #20544)이면 이슈에 하는 줄(이슈 고정·다시 챙길 날·이슈 정보) 대신 `_plain_menu` 의 줄이 선다."""
    import sessionlist      # 함수 안 — sessionlist 는 대화 면 모듈을 함수 안에서 싣는다(순환을 피한다)
    iid = int(iid)
    pinned, rounds, nx = bool(facts["pinned"]), int(facts["rounds"]), facts.get("next")
    mi = 'type="button" class="tk-mi" role="menuitem"'
    m2 = 'type="button" class="tk-mi tk-mg2" role="menuitem"'
    attrs = (f'data-iid="{iid}" data-pinned="{int(pinned)}" data-coord="{int(bool(facts["coord"]))}" '
             + " ".join(f'data-{k}="{ui.esc(facts[k] or "")}"' for k in ("pm", "pe", "dm", "de"))
             + f' data-rounds="{rounds}"'
             + (f" {_models_attr(models)}" if models else ""))
    model = ("" if facts["coord"] else
             f'<button {mi} data-act="model">{ui.icon("memory")}<span class="l">{MENU_MODEL}</span>'
             '<span class="dim tk-mv2"><span class="tk-mcur"></span><span class="tk-mnext"></span></span></button>')
    launchf = (f'<form class="tk-launchf" action="{ui.base()}/sessions/launch" method="post" hidden>'
               f'<input type="hidden" name="token" value="{ui.esc(token)}">'
               f'<input type="hidden" name="iid" value="{iid}">'
               f'<input type="hidden" name="back" value="{sessionlist.TALK_BACK}"></form>')
    screen = ('<hr class="tk-mgd" role="separator">'
              f'<button type="button" class="tk-mi tk-mgd" role="menuitem" data-ss-open=".tk-dmore">{ui.icon("screenshot_monitor")}'
              f'<span class="l">{MENU_SCREEN}</span>{"<kbd>p</kbd>" if ui.hotkeys_on() else ""}</button>') if ui.chrome_on() else ""
    # 여기서 묻기(이슈 #20628) — 폰은 ＋ 서랍 칸이 그 입구라 이 줄을 숨긴다. 누름은 `web/herask.js` 가 문서에서 받는다
    here = "" if ui.secwin_on() else (
        f'<button type="button" class="tk-mi tk-mgd" role="menuitem" data-pact="ask" aria-haspopup="dialog">{ui.icon("dictionary")}'
        f'<span class="l">{HERE_ASK}</span>{"<kbd>q</kbd>" if ui.hotkeys_on() else ""}</button>')
    pc_top, pc_place, pc_num = _plain_menu(iid, facts) if plain else ("", "", "")
    # 음성 대화의 입구(이슈 #20349) — 통화가 대신하는 일이라 서랍 칸은 걷고 폰도 이 줄로 연다(이슈 #20871 판단 27)
    talk = (f'<button type="button" class="tk-mi" role="menuitem" data-act="vtalk">{ui.icon("record_voice_over")}'
            f'<span class="l">{LOOP_NAME}</span><kbd>{LOOP_KEY}</kbd></button>') if voice else ""
    top = pc_top if plain else (
            f'<button type="button" class="tk-mi" role="menuitemcheckbox" aria-checked="{"true" if pinned else "false"}" '
            f'data-act="pin">{ui.icon("push_pin", fill=pinned)}<span class="l">{MENU_UNPIN if pinned else MENU_PIN}</span>'
            # 키 t(이슈 #20252 판 4) — 「화면 보내기」 p 처럼 단축키를 켰을 때만 글쇠를 그린다(폰은 CSS 가 감춘다)
            f'{"<kbd>t</kbd>" if ui.hotkeys_on() else ""}</button>'
            + _watch_item(iid, facts.get("watch"))
            + _recheck_item(iid, facts.get("rc") or ""))
    return (f'<div class="tk-menu" id="tk-menu" role="menu" aria-label="{MORE_LABEL}" tabindex="-1" {attrs} hidden>'
            + top
            + model
            + f'<button {mi} data-act="relaunch" hidden>{ui.icon("play_circle")}<span class="l">{MENU_RELAUNCH}</span>'
              '<span class="dim tk-mround"></span></button>'
            + ("" if facts["coord"] else
               f'<button {mi} data-act="relay-now" hidden>{ui.icon("forward")}<span class="l">{MENU_RELAY}</span>'
               f'<span class="dim tk-mrel">{_relay_dim(th)}</span></button>')
            + launchf
            + pc_place
            + '<hr role="separator">'
            # 다음 결정은 그릴 때 잰 것이고(없으면 숨는다), 여기서 다 답하면 `web/deccard.js` `menuNext` 가 마지막 값으로 고친다. 넓은 창도
            # 두 줄을 보인다(새 창·나란히 보기에는 왼쪽 메뉴가 없다)
            + (f'<a class="tk-mi" role="menuitem" data-dec-next href="{ui.base()}/issues/{int(nx)}/talk#dec">' if nx else
               f'<a class="tk-mi" role="menuitem" data-dec-next href="{ui.base()}/decisions" hidden>')
            + f'{ui.icon("chevron_right")}<span class="l">{MENU_DECNEXT}{f" #{int(nx)}" if nx else ""}</span></a>'
            + f'<a class="tk-mi" role="menuitem" href="{ui.base()}/decisions">{ui.icon("call_split")}<span class="l">{MENU_DECS}</span></a>'
            + ("" if plain else
               f'<a class="tk-mi tk-mg2" role="menuitem" data-face-go href="{ui.base()}/issues/{iid}{INFO_MARK}">{ui.icon("info")}'
               f'<span class="l">{MENU_INFO}</span></a>')
            + f'<button {m2} data-act="tl-open">{ui.icon("forum")}<span class="l">{TL_LABEL}</span></button>'
            + f'<button {m2} data-act="find">{ui.icon("find_in_page")}<span class="l">{MENU_FIND}</span></button>'
            + f'<button {m2} data-act="sheet"{"" if rounds >= 2 else " hidden"}>{ui.icon("swap_horiz")}'
              f'<span class="l">{MENU_SID}</span><span class="dim tk-mn">{_round_label(th)}</span></button>'
            + f'<button {m2} data-act="viewset">{ui.icon("tune")}<span class="l">{MENU_VIEWSET}</span>'
              f'<span class="dim tk-mvs">{VIEWS[0][1]} · 100%</span></button>'
            # 집중 보기(이슈 #20741) — 모든 폭에 선다. 읽을 글이 없으면 `web/talkfocus.js` 가 숨긴다
            + ("" if ui.secwin_on() else
               f'<button {mi} data-fo="in">{ui.icon("fullscreen")}<span class="l">{FOCUS_LABEL}</span>{"<kbd>z</kbd>" if ui.hotkeys_on() else ""}</button>')
            + talk
            + here
            + _fold_items(iid, session)
            + screen
            + '<hr class="tk-mg3" role="separator" hidden>'
            + (f'<button type="button" class="tk-mi risk tk-mg3 tk-mgp" role="menuitem" data-act="stop" hidden>{ui.icon("stop")}'
               f'<span class="l">{MENU_STOP}</span><span class="dim">{MENU_STOP_NOTE}</span></button>' if role else "")
            + f'<button type="button" class="tk-mi risk tk-mg3" role="menuitem" data-act="kill" hidden>{ui.icon("stop_circle")}'
              f'<span class="l">{MENU_KILL}</span></button>'
            + pc_num
            + '<div class="tk-mfoot" role="none" hidden></div></div>')


def _dmore_html():
    """데스크톱 머리 줄 ⋮(이슈 #20061) — 폰 ＋ 서랍 「메뉴」 칸(#20071)과 같은 메뉴 `#tk-menu` 를 연다. 글자 크기 손잡이 뒤, 폰
    머리줄 앞."""
    return (f'<button type="button" class="btn ghost tk-dmore" title="{MORE_LABEL}" aria-label="{MORE_LABEL}" '
            f'aria-haspopup="menu" aria-expanded="false" aria-controls="tk-menu">{ui.icon("more_horiz")}</button>')


DRAWER_MENU, DRAWER_LIST, DRAWER_LAST, DRAWER_EDIT = "메뉴", "내 글 목록", "마지막 내 글", "순서 바꾸기"
DRAWER_TO = "다른 대화로"            # 옮길 대화를 고르는 창(이슈 #20705)
DRAWER_FIND = "대화에서 찾기"          # 서랍 칸만 폭 때문에 줄인 이름(#20301 판단 16 — ⋮ 줄·머리 단추는 `MENU_FIND`)
DRAWER_WAKE = "화면 켜 두기"
HERE_ASK = "여기서 묻기"             # 읽던 글 묻기(이슈 #20628) — ⋮ 메뉴 줄과 ＋ 서랍 칸
DRAWER_BAR = "서랍 순서 바꾸기"


def _drawer_tiles(iid, th, off, mine=1, plain=False):
    """＋ 서랍 칸 열쇠 표(이슈 #20071 12절 23) — 열쇠 → 칸 마크업. 칸마다 `data-d="<열쇠>"` 이고 JS 는 이 표를 다시 적지 않는다
    (`data-d` 로 읽는다). 붙박이 「순서 바꾸기」(`talkdrawer.EDIT`)도 여기서 짓되 그리는 쪽이 늘 끝에 붙인다. 내 글이 없으면
    (`mine == 0`) 「내 글 목록」·「마지막 내 글」은 `hidden` 이다(결정 38). `plain`(일반 대화)이면 `info` 칸이 「이슈로 바꾸기」다 —
    저장된 차례의 열쇠는 그대로라 자리가 안 바뀐다(이슈 #20544)."""
    dis = ' aria-disabled="true"' if off else ""
    gone = "" if mine else " hidden"
    iid = int(iid)

    def pick(key, name, ic, attrs):
        return (f'<label class="tk-dt" data-d="{key}"{dis}>{ui.icon(ic)}<span>{name}</span>'
                f'<input type="file" {attrs} hidden{off}></label>')

    def btn(key, ic_html, name, attrs=""):
        # 아이콘은 `ui.icon("이름")` 꼴로 받는다 — 이름을 변수로 넘기면 아이콘 폰트 재생성 스캔(icon_scan)이
        # 못 봐서 폰트에서 빠진다(format_size 가 그렇게 빠질 뻔했다, 이슈 #20071)
        return f'<button type="button" class="tk-dt" data-d="{key}"{attrs}>{ic_html}<span>{name}</span></button>'
    return {
        "pic": pick("pic", DRAWER_PIC, "image", 'accept="image/*" multiple'),
        "cam": pick("cam", DRAWER_CAM, "photo_camera", 'accept="image/*" capture="environment"'),
        "file": pick("file", DRAWER_FILE, "attach_file", "multiple"),
        "sid": (f'<button type="button" class="tk-dt" data-d="sid" data-act="sheet">{ui.icon("swap_horiz")}<span>{DRAWER_SID}</span>'
                f'<span class="tk-dn">{_round_label(th)}</span></button>'),
        "fz": btn("fz", ui.icon("format_size"), MENU_FZ, " data-fzopen"),
        "info": btn("info", ui.icon("add_task"), PLAIN_PROMOTE, f' {_pc_attrs(iid, "promote")}') if plain else
                f'<a class="tk-dt" data-d="info" data-face-go href="{ui.base()}/issues/{iid}{INFO_MARK}">{ui.icon("info")}<span>{MENU_INFO}</span></a>',
        # ⋮ 메뉴의 폰 손잡이(결정 18) — 넓은 창 머리 ⋮(`.tk-dmore`)와 같은 메뉴를 연다
        "menu": btn("menu", ui.icon("more_horiz"), DRAWER_MENU, ' aria-haspopup="menu" aria-expanded="false" aria-controls="tk-menu"'),
        # 이 대화에서 찾기(이슈 #20301 판단 16) — 「메뉴」 바로 뒤. 누르면 서랍을 닫고 찾기 판(셸 시트 92%)을 연다(`web/talkfind.js`)
        "find": btn("find", ui.icon("find_in_page"), DRAWER_FIND, ' data-act="find" aria-haspopup="dialog"'),
        "list": btn("list", ui.icon("person_search"), DRAWER_LIST, ' data-act="mine-list"' + gone),
        "last": btn("last", ui.icon("person"), DRAWER_LAST, ' data-act="mine-last"' + gone),
        # 보는 동안 폰 화면이 안 꺼지게(이슈 #20125) — 손가락 폰에서만 `web/talkwake.js` 가 세우고, 지금 실제로 잡혔는지를 덧글과
        # `aria-checked` 에 적는다. `data-dkeep` 은 눌러도 서랍을 닫지 않는 표다(바뀐 것을 그 자리에서 본다)
        "wake": ('<button type="button" class="tk-dt" data-d="wake" data-dkeep role="switch" aria-checked="false" hidden>'
                 f'{ui.icon("bedtime_off")}<span>{DRAWER_WAKE}</span><span class="tk-dn"></span></button>'),
        # 화면 보내기(이슈 #20110 판단 5) — 서랍을 닫고 찍는다. 찍는 동안 ＋ 가 돈다
        "screen": btn("screen", ui.icon("screenshot_monitor"), MENU_SCREEN, ' data-ss-open=".tk-plus"'),
        # 보내는 때(이슈 #20289 판단 5·20) — 서랍 끝 칸. 누르면 서랍을 닫고 「보내는 때」 메뉴를 연다(빈 글 칸이면 안내 줄, 판단 41)
        "when": btn("when", ui.icon("schedule_send"), chatsched_view.DRAWER, ' data-lpo aria-haspopup="menu"'),
        # 여기서 묻기(이슈 #20628) — 저장해 둔 차례를 안 흔들게 끝에 선다. 조수 창에는 없다
        "ask": btn("ask", ui.icon("dictionary"), HERE_ASK, ' data-pact="ask" aria-haspopup="dialog"'),
        # 다른 대화로(이슈 #20705) — 글 칸의 글과 첨부를 옮길 대화를 고른다. 칸이 비면 흐리고(`web/sessionchat.js` `chevSync`), 그때 누르면 안내 줄
        "to": btn("to", ui.icon("move_item"), DRAWER_TO, ' data-pkopen aria-haspopup="dialog" aria-disabled="true"'),
        talkdrawer.EDIT: btn(talkdrawer.EDIT, ui.icon("drag_indicator"), DRAWER_EDIT, ' data-act="drawer-edit"'),
    }


def _drawer_html(iid, th, off, *, saved=(), mine=0, role=None, plain=False, rounds=0):
    """＋ 서랍(작성 줄 바로 아래, 4열 칸) — 칸 열쇠 표(`_drawer_tiles`)에서 사람이 정한 차례(`talk.drawer`, 결정 36·37)로 짓고
    끝에 붙박이 「순서 바꾸기」. 사진·카메라·파일은 `input type=file`(고른 파일은 `input[name=img]` 와 같은 길로 미리보기·크기
    검사·올리기를 탄다), 받는 세션(시트), 글자 크기(뜬 칸), 이슈 정보, 메뉴(⋮ 메뉴), 내 글 목록·마지막 내 글, 화면 켜 두기, 화면 보내기(창을 안
    싣는 새 창 `chrome=0` 에는 없다 — 저장해 둔 자리는 남는다). 잠금이면 파일 셋을 막는다.

    내 글이 없으면(`mine == 0`) 두 내 글 칸은 저장값 자리에 `hidden` 으로 선다(결정 38 — 안 보이고 빈자리 없이 당겨진다). 빼지 않는
    까닭: 첫 글은 새로 읽지 않고 보내니 `web/talkmine.js` 가 조각 뿌리 `data-mine` 을 보고 그 자리에서 다시 세워야 한다.

    `saved` 는 저장값 원본(`talkdrawer.load` — 모르는 열쇠 포함)이고 그릇 `data-order` 에 그대로 싣는다(순서 바꾸기 JS 가 저장할 때
    보존한다). 말로 하는 것은 서랍에 없다 — 음성 메시지와 통화는 글 칸 안(이슈 #20870·#20871), 음성 대화는 ⋮ 메뉴 줄이다. `data-save` 는 저장 주소(사외 길 접두 포함), `data-dflt` 는 기본 차례다. `role` 을 주면(대화 면) 붙박이 칸 뒤에 조수
    줄(`_srow_html`, 이슈 #20111)이 선다. 일반 대화(`plain`)의 「받는 세션」 칸은 회차가 둘 이상(`rounds`)일 때만 선다."""
    tiles = _drawer_tiles(iid, th, off, mine, plain)
    if plain and rounds < 2:
        tiles["sid"] = tiles["sid"].replace('data-d="sid"', 'data-d="sid" hidden', 1)
    keys = talkdrawer.order(list(saved), (k for k in talkdrawer.TILES
                                              if (k != "screen" or ui.chrome_on()) and (k != "ask" or not ui.secwin_on())))
    raw = ui.esc(json.dumps(list(saved), ensure_ascii=False))
    dflt = ",".join(talkdrawer.TILES)
    return (f'<div class="tk-drawer" id="tk-drawer-{int(iid)}" role="group" aria-label="{PLUS_LABEL}" '
            f'data-order="{raw}" data-save="{ui.base()}/talk/drawer" data-dflt="{dflt}" hidden>'
            + "".join(tiles[k] for k in keys) + tiles[talkdrawer.EDIT] + (_srow_html(role) if role is not None else "") + '</div>')


# ── 조수 대화(이슈 #20111 판 3) ────────────────────────────────────────────────────────────────────────────
# 조수·임시 조수 이슈의 대화만 바뀐다(이슈의 태그로 가른다, 시안 결정 12). 글은 시안 10절 「화면 글(확정)」 그대로이고 이름은
# `secretary_ledger.NAME`·`TEMP_NAME` 에서 짓는다(조사는 글마다 손으로 — 둘 다 받침이 없다).
SEC_NAME, TEMP_NAME = secretary_ledger.NAME, secretary_ledger.TEMP_NAME
SEC_MENU_HEAD = "작업 중이다. 어떻게 보낼까"
SEC_MENU_CLOSE = "안 보내고 닫기"
SEC_MENU_OTHER = "다른 방법"
# 조수 대화의 보내는 때(결정 26) — (when, 이름, 설명). 위에서 아래 차례이고 앞 둘은 「다른 방법」을 펴야 선다
SEC_WHEN = (("stop", "멈추고 보내기", f"{SEC_NAME}가 하던 일을 세우고 읽는다"),
            ("now", "지금 끼워 넣기", f"{SEC_NAME}가 하던 일 중간에 읽는다"),
            ("temp", f"{TEMP_NAME}에게 보내기", f"{TEMP_NAME}가 지금 시작한다"),
            ("after", "보내고 기다리기", f"{SEC_NAME}가 하던 일을 끝내고 읽는다"))
SEC_BACK = "돌아가기 · "
SEC_BACK_HOME = "이슈"              # 들어온 화면을 모르면(알림, 앱 바로가기) 이슈 목록이다(결정 59)
SEC_LEAVE_KEEP = "쓰던 글은 남는다"
SEC_PICK = "대화 고르기"
TEMP_FIRST = f"{SEC_NAME}가 작업 중일 때 받은 부탁 하나 — 끝나면 닫힌다"
# 일하는 중이 아닌 임시 조수의 끝줄(결정 36) — 판정 갈래(web/sessionchat.js `foldWord`) → 글. 상태 모름은 글 없이 단추만이다
TEMP_STATE = (("idle", "쉬고 있다. 더 시킬 것이 없으면 접는다"), ("wait", "답을 기다린다. 안 시킬 일이면 접는다"),
              ("gone", "결과 없이 끝났다. 글을 보내면 이어서 한다"))
TEMP_FOLD = "부탁 접기"
TEMP_CLOSED = f"끝난 대화다. 이어서 시킬 말은 {SEC_NAME}에게 보낸다."
TEMP_CLOSED_GO = f"{SEC_NAME} 대화로"
TEMP_KEEP = f"사진 {{n}}장은 {TEMP_NAME} 대화에 있다"     # 조수 글 칸에 다 못 옮긴 사진(결정 35) — `{n}` 은 JS 가 채운다


def sec_role(issue):
    """대화의 조수 갈래 → `(role, 조수 번호)` — 조수 이슈 `("sec", 그 번호)`, 임시 조수 이슈 `("temp", 부모 번호)`, 그 밖 `("", 0)`."""
    if secretary_ledger.is_secretary(issue):
        return "sec", int(issue["id"])
    if secretary_ledger.is_temp(issue):
        return "temp", int(issue["parent_id"] or 0)
    return "", 0


def closed_temp(issue):
    """닫힌 임시 조수 이슈인가 — 그 대화는 글 칸 자리에 끝난 대화 한 줄이 선다(결정 35)."""
    return bool(issue) and secretary_ledger.is_temp(issue) and issue["state"] == "done"


def _sec_when_html(now=None, relay_n=None):
    """조수 대화의 「보내는 때」 메뉴(결정 25~27, #20289 빈칸 14) — 머리 글과 닫기, 바닥 두 줄(아래 「보내고 기다리기」, 위 「임시 조수에게
    보내기」), 그 위 예약 발송 묶음·임시저장, 그 위 「다른 방법」. 「다른 방법」을 누르면 위로 「지금 끼워 넣기」와 맨 위 빨간 「멈추고
    보내기」가 펴지고(`.tk-lpx`), 바닥에 붙어 위로 크니 아래 줄은 안 움직인다. 셋이 찼으면 JS 가 「임시 조수에게 보내기」를 숨기고 결정
    23 의 글(`.tk-lpwhy`)을 세운다. 조수가 쉬는 중이면(`data-in="idle"`) 머리는 「보내는 때」이고 지금 보내기 · 예약 발송 · 임시저장
    셋만이다 — 일하는 중 줄은 `data-in="busy"`, 열 때 JS 가 가른다. 고른 `when` 은 다른 이슈 대화의 메뉴와 같은 길(같은 폼에 싣는다)이다.
    맨 위(「다른 방법」 위)는 두 꼴 모두 「새 세션으로 넘어가기」 줄이다(이슈 #20300, `data-in` 없음 — 보이는지는 열 때 JS 가 가른다).
    닫기·펴기는 `data-act` 가 아닌 `data-lp` 다 — 뿌리의 조작 위임이 받지 않게."""
    import tempsec      # 함수 안 — 결정 23 글의 정본은 tempsec 이다(콘솔 모듈 순환을 피한다)

    def it(w, name, note, cls, inn="busy"):
        return (f'<button type="button" class="tk-lpi{cls}" role="menuitem" data-when="{w}" data-in="{inn}"'
                f'{" hidden" if inn == "idle" else ""}><b>{name}</b>' + (f'<span>{note}</span>' if note else "") + '</button>')
    rows = {w: (name, note) for w, name, note in SEC_WHEN}
    now = now or datetime.datetime.now()
    return ('<div class="tk-lp tk-lpsec" role="menu" aria-label="보내는 때" data-kind="sec" data-mode="busy" hidden>'
            f'<div class="tk-lph"><span data-in="busy">{SEC_MENU_HEAD}</span><span data-in="idle" hidden>{chatsched_view.HEAD}</span>'
            f'<button type="button" class="tk-lpx0" data-lp="close" '
            f'aria-label="{SEC_MENU_CLOSE}" title="{SEC_MENU_CLOSE}">{ui.icon("close")}</button></div>'
            f'<p class="tk-lpband" data-in="lim" hidden>{chatsched_view.LIMIT_BAND}</p>'
            + chatsched_view.relay_row(icon=False, n=relay_n) + chatsched_view.to_row(icon=False) + '<hr>'
            + '<div class="tk-lpx" hidden>' + it("stop", *rows["stop"], " risk") + '<hr>' + it("now", *rows["now"], "") + '</div>'
            f'<button type="button" class="tk-lpo" role="menuitem" data-lp="other" data-in="busy" aria-expanded="false"><b>{SEC_MENU_OTHER}</b>'
            f'{ui.icon("expand_less")}</button><hr data-in="busy">'
            + it("now", chatsched_view.NOW, "", "", "idle")
            + chatsched_view.sched_rows(now, mode="busy") + chatsched_view.keep_row() + '<hr data-in="busy">'
            + it("temp", *rows["temp"], " big")
            + f'<p class="tk-lpwhy" data-in="busy" hidden>{ui.esc(tempsec.FULL_TEXT)}</p>'
            + it("after", *rows["after"], " big") + '</div>')


def _srow_html(role):
    """＋ 서랍의 맨 아래 줄(결정 4·5·59) — 칸 열쇠(`data-d`) 없이 줄 하나라 사람이 정한 칸 차례에 들지 않고(순서 바꾸기는 붙박이 칸
    앞에만 칸을 세운다) 늘 그 자리다. 다른 이슈 대화는 「조수」 줄(종·이름·상태 낱말이나 「볼 것 n」 — 오른쪽 글은 JS 가 쓴다, 누르면
    조수 누름 규칙), 조수·임시 조수 대화는 왼쪽 「← <갈 곳>, 쓰던 글은 남는다」(갈 곳 이름은 JS 가 고친다)와 안 끝난 임시 조수가
    있을 때만 오른쪽 「대화 고르기」."""
    if not role:
        return (f'<button type="button" class="tk-srow hi" data-act="sec" aria-label="{ui.esc(SEC_NAME)}">'
                f'{ui.icon("room_service")}<b>{ui.esc(SEC_NAME)}</b><span class="r"></span></button>')
    leave = f"{SEC_BACK}{SEC_BACK_HOME}, {SEC_LEAVE_KEEP}"
    return ('<div class="tk-srow2">'
            f'<button type="button" class="tk-srow" data-act="sec-leave" aria-label="{leave}">{ui.icon("arrow_back")}'
            f'<b class="tk-bkn">{SEC_BACK_HOME}</b><span class="r">{SEC_LEAVE_KEEP}</span></button>'
            f'<button type="button" class="tk-srow pk1" data-act="sec-pick" aria-haspopup="dialog" hidden>{ui.icon("room_service")}'
            f'<b>{SEC_PICK}</b></button></div>')


SEC_BACK_HEAD = f"{BACK_LABEL} — "        # 머리 뒤로 단추의 이름 앞글(단추 규칙 3-3) — 서랍 줄·닫힌 대화 줄은 `SEC_BACK` 그대로다


def _sec_hotkey():
    return ui.hotkeys().get(ui.SECRETARY_PATH, "") if ui.hotkeys_on() else ""


def _sec_back_html():
    """데스크톱 조수·임시 조수 대화 머리 맨 앞(제목 앞)의 뒤로 단추(이슈 #20278, 단추 규칙 3-3) — `chevron_left` 아이콘만, 이름과 툴팁은
    「뒤로 — <갈 곳>」이다(갈 곳은 `web/secretary.js` 가 고친다). 하는 일은 머리 조수 단추(값 없는 `data-sec`)와 같아서 조수 창이 열려
    있으면 먼저 창을 닫는다 — 그동안은 JS 가 조수 그림과 이름으로 칠하고, 그 툴팁이 `data-sec-tip` 이다. 폰 꼴은 CSS 가 숨긴다(폰은
    `a.tk-back` 이 선다). 셸 칸 문서와 창을 안 싣는 새 창에는 없다."""
    if not ui.chrome_on() or ui.slot_on():
        return ""
    tip, name = ui.sec_tip(_sec_hotkey()), f"{SEC_BACK_HEAD}{SEC_BACK_HOME}"
    return (f'<a class="btn ghost tk-sec tk-secbk" href="{ui.base()}{ui.SECRETARY_PATH}" role="button" data-sec aria-label="{ui.esc(name)}"'
            f' aria-pressed="false" data-sec-tip="{ui.esc(tip)}"{ui.tip(name + tip[len(ui.sec_tip("")):])}>'
            f'<span class="bi">{ui.icon("chevron_left")}</span><i class="dot" aria-hidden="true" hidden></i>'
            '<b class="cnt" aria-hidden="true" hidden></b></a>')


def _sec_head_html(role):
    """데스크톱 대화 머리 오른쪽 묶음 맨 앞의 조수 단추(결정 2) — 값 없는 `data-sec` 라 `web/secretary.js` 가 칠하고 누름을 받는다. 늘
    아이콘과 「조수」 글자다(이슈 #20278 — `room_service` 가 레일 「알림」의 종과 닮아 글자를 남긴다, `data-keep-label="clash"`). 단축키는
    단추 안에 그리지 않고 툴팁(`ui.sec_tip`, 판단 56)과 `?` 목록이 싣는다. 조수 대화에는 이 단추 대신 제목 앞 뒤로 단추
    (`_sec_back_html`)가 서고, 여기에는 안 끝난 임시 조수가 있을 때 「대화 고르기」 글 단추만 선다(JS 가 켠다). 폰 꼴은 CSS 가 숨기고
    서랍 줄이 대신한다. 셸 칸 문서(칸 줄 끝 단추가 있다, 결정 1)와 창을 안 싣는 새 창에는 없다. 조수 창을 여닫는 단추라
    `role="button"`·`aria-pressed`(판 2 전체 리뷰 Minor 2)."""
    if not ui.chrome_on() or ui.slot_on():
        return ""
    if role:
        return (f'<button type="button" class="btn ghost tk-secpick" data-act="sec-pick" aria-haspopup="dialog" hidden>{SEC_PICK}'
                f'{ui.icon("expand_more")}</button>')
    return (f'<a class="btn ghost tk-sec" href="{ui.base()}{ui.SECRETARY_PATH}" role="button" data-sec data-keep-label="clash"'
            f' aria-label="{ui.esc(SEC_NAME)}" aria-pressed="false"{ui.tip(ui.sec_tip(_sec_hotkey()))}>'
            f'<span class="bi">{ui.icon("room_service")}<span class="sx" hidden>{ui.icon("expand_less")}</span></span>'
            f'<span class="tslbl">{ui.esc(SEC_NAME)}</span>'
            '<i class="dot" aria-hidden="true" hidden></i><b class="cnt" aria-hidden="true" hidden></b></a>')


def _temp_html(sec, closed):
    """임시 조수 대화의 붙박이(결정 35·36) — 흐름 위 첫 줄, 일하는 중이 아닐 때의 끝줄(상태 글 셋 가운데 하나와 「부탁 접기」 —
    JS 가 판정으로 고른다), 닫혔을 때 글 칸 자리의 한 줄과 「조수 대화로」(폰은 돌아가기가 나란히, 못 옮긴 사진 수 줄)."""
    words = "".join(f'<span class="tk-tft" data-w="{w}" hidden>{t}</span>' for w, t in TEMP_STATE)
    return {
        "first": f'<p class="tk-tfirst">{TEMP_FIRST}</p>',
        "fold": (f'<div class="tk-tfold" hidden>{words}'
                 f'<button type="button" class="btn ghost" data-act="fold">{TEMP_FOLD}</button></div>'),
        "closed": (f'<div class="tk-closed"{"" if closed else " hidden"}><p>{TEMP_CLOSED}</p>'
                   f'<p class="tk-ckeep" data-t="{ui.esc(TEMP_KEEP)}" hidden></p>'
                   f'<button type="button" class="btn ghost tk-cback" data-act="sec-leave" aria-label="{SEC_BACK}{SEC_BACK_HOME}">'
                   f'{ui.icon("arrow_back")}<span class="tk-bkn">{SEC_BACK_HOME}</span></button>'
                   f'<a class="btn pri" href="{ui.base()}/secretary/{int(sec)}">{ui.icon("room_service")}{TEMP_CLOSED_GO}</a></div>'),
    }


MINE_NAV = "내 글"


def _mined_html(mine):
    """넓은 창 모델 줄 오른쪽 「내 글 목록」·「마지막 내 글」(이슈 #20071 결정 8) — 서랍 칸과 같은 `data-act` 라 `web/talkmine.js`
    의 뿌리 위임 하나가 받는다. 내 글이 없으면(`mine == 0`) 묶음째 `hidden` 이고 JS 가 조각 뿌리 `data-mine` 을 따라 다시 세운다."""
    hid = "" if mine else " hidden"
    return (f'<div class="tk-mined"{hid}>'
            f'<button type="button" class="btn ghost" data-act="mine-list">{ui.icon("person_search")}<span>{DRAWER_LIST}</span></button>'
            f'<button type="button" class="btn ghost" data-act="mine-last">{ui.icon("person")}<span>{DRAWER_LAST}</span></button></div>')


def _send_when_html(now=None, *, mode="idle", lim=False, relay=True, relay_n=None):
    """「보내는 때」 메뉴(모든 폭, 이슈 #2395 C → #20289 판 2) — 보낼 글·파일이 있으면 늘 연다(보내기 길게 누르기·데스크톱 펼침 칸·
    Ctrl+Shift+Enter·＋ 서랍 「보내는 때」 칸). 쉬는 세션 줄과 일하는 중 줄(`SEND_WHEN` 셋)을 함께 그리고 JS 가 열 때 가른다 —
    마크업은 `chatsched_view.menu_html` 하나다. `now` 는 `datetime`(예약 프리셋 시각, 없으면 지금). `relay` 면 맨 위에 「새 세션으로
    넘어가기」 줄이 선다(이슈 #20300 — 조정 이슈는 거짓)."""
    return chatsched_view.menu_html("compose", now=now or datetime.datetime.now(), mode=mode, lim=lim, relay=relay,
                                    relay_n=relay_n)


def _quick_of(issue):
    """「/」 빠른 명령 목록 `[{"cmd","desc","text"}]` — 기술지원 이슈만 `fieldstart.quick_commands` 가 채운다(그 밖은 빈 목록)."""
    import fieldstart   # 함수 안 — fieldstart 는 issues 를 싣는다(대화 면 모듈 순환을 피한다)
    return fieldstart.quick_commands(issue)


def render_slash(conn, iid, *, sid, registry):
    """GET /issues/<id>/talk/slash?sid= → (코드, JSON 글)(이슈 #20099). 없는 이슈 404 `""`, 아니면 `{"items"}` — 기술지원 빠른 명령
    (`_quick_of`, 앞)에 받는 세션이 부를 수 있는 스킬·명령(`slashcmds.listing`)을 잇는다. 받는 세션 폴더는 등록부의 그 `sid` 행
    `cwd`, 없으면 이슈의 띄울 폴더(`repos.launch_cwd`), 그것도 못 풀면 None(사용자·플러그인 것만). **아무것도 쓰지 않는다.**"""
    issue = tracker.get(conn, iid)
    if issue is None:
        return 404, ""
    sid = str(sid or "")
    cwd = next((r.get("cwd") for r in (registry or []) if sid and r.get("cwd")
                and (r.get("sid") == sid or (len(sid) >= 8 and str(r.get("sid") or "").startswith(sid)))), None)
    if not cwd:
        import repos    # 함수 안 — 저장소 표는 이 길에서만 읽는다
        try:
            cwd = repos.launch_cwd(conn, iid)
        except Exception:   # noqa: BLE001 — 못 풀면 사용자·플러그인 것만 보인다
            cwd = None
    # 브라우저엔 cmd·desc·text 만 — 출처·파일 경로(`src`·`path`)는 서버 몫이다(R8)
    found = [{k: x[k] for k in ("cmd", "desc", "text")} for x in slashcmds.listing(cwd)]
    return 200, json.dumps({"items": _quick_of(issue) + found}, ensure_ascii=False)


def newround_ph(nd):
    import newround                    # 늦은 import — `_round_need` 와 같다
    return newround.PH.format(n=nd.n)


def _round_need(conn, iid, issue, ths, recv, registry):
    """보낸 글을 새 회차가 받을 대화면 `newround.Need`, 아니면 None(이슈 #20808). 페이지와 조각이 이 한 판정을 쓴다."""
    import newround                    # 늦은 import — newround 가 forcerelay·issues 를 싣는다
    th = next((t for t in reversed(ths or []) if recv and t.get("sid") == recv), None)
    if th is None and ths:
        th = ths[-1] if not recv else None
        if th is None:
            return None
    return newround.need(conn, iid, issue, th, threads=ths, registry=registry)


def _start_btn(on):
    """잠긴 보내기 자리의 「조수 시작」(이슈 #20914) — 세션만 꺼졌고 이어 띄울 수 없는 열린 조수의 대화다(`newround.Need.start`). 누르면 이 이슈에 새
    세션을 띄우고 이 대화를 다시 싣는다(`web/sessionchat.js` `secStart`). 늘 그려 두고 조각의 `data-sec-start` 가 여닫는다."""
    import secretary                   # 늦은 import — secretary 가 issues 를 싣는다
    return (f'<button type="button" class="btn pri tk-start" data-act="sec-start" data-url="{ui.base()}{secretary.PAGE_PATH}"{"" if on else " hidden"}>{ui.icon("play_circle")} '
            f'<span class="sc-lab">{secretary.START_TITLE}</span></button>')


def _form_html(token, iid, recv, lock, who="", th=None, *, saved=(), mine=0, role="", coord=False, plain=False, rounds=0, away="",
               voice=False, call=False, rnote="", start=False):
    """바닥 칸 작성 폼 — 옛 정보 면 패널(`sessionchat.render_panel`, 이슈 #2245 에서 걷음)의 붙박이 폼을 옮겼다(보내기
    POST 는 그대로). 받는 세션은 숨은 칸 `sid`
    (시트가 바꾼다). 글 칸 앞 `.tk-whoslot` 이 받는 세션 칩 자리다(`who` 는 처음 그린 열쇠 줄 `_who_piece`, #2291). 잠금이면
    글 칸·클립을 막고 보내기 자리에 정보 면 띄우기 링크와 안내를 둔다(판단 26). 폰 꼴 조각(#2395) — 칩 뒤 ＋ 단추, 끝에 ＋ 서랍
    (`th` 는 받는 세션 실 — 서랍의 「n회차」, `saved`·`mine` 은 서랍 칸 차례 저장값과 내 글 수 — `_drawer_html`), 보내기 길게
    누르기 메뉴, 「/」 목록 자리(이슈 #20099 부터 모든 이슈 — 받는 세션 스킬을 `talk/slash` 로 받는다). `role`(`sec_role`)이
    조수면 보내는 때 메뉴가 조수 꼴(`_sec_when_html`)이고, 다른 이슈 대화만 ＋ 에 볼 것 수 자리가 있다(이슈 #20111). 조정 이슈(`coord`)는
    보내는 때 메뉴에 「새 세션으로 넘어가기」 줄이 없다(이슈 #20300). `voice`(음성 메시지, 이슈 #20347)면 「파일」과 보내기 사이에
    마이크 단추(폰 꼴은 CSS 가 글 칸 안 오른쪽에 세운다, 이슈 #20870)와 안내 줄의 Alt V 가 선다. `call`(통화, 이슈 #20871)이면 마이크 왼쪽에
    통화 단추가 서고, 통화 중의 안내 줄이 따로 있다."""
    off = " disabled" if lock in LOCK_FORM else ""
    dis = ' aria-disabled="true"' if off else ""
    rn = int(th["n"]) if th and th.get("n") else None      # 보내는 때 「새 세션으로 넘어가기」 덧글의 처음 회차(이슈 #20300)
    if lock in LOCK_FORM:
        label, note = LOCK_FORM[lock]
        send = (f'<a class="btn pri" href="{ui.base()}/issues/{int(iid)}#launch">{ui.icon("play_arrow")} '
                f'<span class="sc-lab">{label}</span></a><span class="meta tk-lock">{note}</span>')
    if lock in WHY_LOCKS or lock not in LOCK_FORM:         # 닿지 않는 PC 의 잠금은 열어 둔 채 풀린다 — 그때 보일 단추를 숨겨 둔다
        send = ('<button type="submit" class="btn pri"' + (" hidden" if off else "")
                + ui.tip("이 세션에 글과 파일(사진·로그·압축)을 보낸다 — 살아 있으면 소켓으로 바로, 멈췄으면 이어 띄운다")
                + f'>{ui.icon("send")} <span class="sc-lab">보내기</span></button>'
                + (f'<span class="meta tk-lock">{ui.esc(away)}</span>' if off else ""))
    return (f'<form id="sc-form-{int(iid)}" class="sc-form" action="{ui.base()}/issues/{int(iid)}/sessionchat" '
            'method="post" enctype="multipart/form-data">'
            + ui.hidden("token", token) + ui.hidden("sid", recv)
            + f'<span class="tk-whoslot">{who}</span>'
            + f'<button type="button" class="tk-plus" title="{PLUS_LABEL}" aria-label="{PLUS_LABEL}" aria-expanded="false" '
              f'aria-controls="tk-drawer-{int(iid)}">{ui.icon("add")}'
              # 볼 것 수(이슈 #20111 결정 4) — 다른 이슈 대화의 ＋ 에만 붙는다. 수는 `web/sessionchat.js` 가 조수 판에서 쓴다
              + ('' if role else '<span class="tk-pcnt" aria-hidden="true" hidden></span>') + '</button>'
            + f'<textarea name="text" rows="1" maxlength="8000" aria-label="세션에 보낼 글" '
              f'placeholder="{ui.esc(DOCK_PLACEHOLDER)}"{off} autocomplete="off" data-wd-compose></textarea>'
              '<div class="sc-prev"></div><div class="btns end">'
              f'<label class="btn ghost"{dis}>{ui.icon("attach_file")} '
              f'<span class="sc-lab">파일</span><input type="file" name="img" multiple class="sc-pick"{off}></label>'
            + (f'<button type="button" class="btn icon tk-callb" data-act="call" aria-label="{CALL_TIP}"{ui.tip(CALL_TIP)} hidden>'
               f'{ui.icon("call")}</button>' if call else "")
            + (f'<button type="button" class="btn icon tk-mic" data-act="voice" aria-label="{VOICE_TIP}"{ui.tip(VOICE_TIP)}>'
               f'{ui.icon("mic")}</button>' if voice else "")
            # 보내면 새 회차가 뜨는 대화의 한 줄(이슈 #20808) — 까닭과 이슈 상태가 바뀐다는 말. 빈 글이면 숨는다(`web/sessionchat.js` `roundSync`)
            + f'<span class="meta tk-round"{"" if rnote else " hidden"}>{ui.esc(rnote)}</span>'
            + (_start_btn(start) if role == "sec" else "")
            + send + ("" if lock in LOCK_FORM and lock not in WHY_LOCKS else chatsched_view.chevron_html())
            + '</div><div class="sc-err meta" role="status"></div>'
            # `r` 이 가는 칸 셋 가운데 하나(#2345 판단 24·25). 잠긴 칸(disabled)이면 CSS 가 안내 줄을 숨긴다.
            # Ctrl Enter 는 sessionchat.js 가 받아 단축키를 꺼도 먹는다(own_send)
            + (_plain_hint() if plain else ui.compose_hint("보내기", own_send=True,
                                                          extra=COMPOSE_HINT_MORE + (VOICE_HINT if voice else "") + (CALL_HINT if call else "")))
            + (CALL_HINT_ON if call else "")
            + (_sec_when_html(relay_n=rn) if role == "sec" else _send_when_html(relay=not coord, relay_n=rn))
            + f'<div class="tk-quick" role="listbox" aria-label="{QUICK_LABEL}" hidden></div>'
            # 서랍 위 안내 줄 그릇(결정 34 — 순서 바꾸기 동안의 안내·저장 실패 경고·알림, 안은 `web/talkdrawer.js` 가 짓는다)
            + '<div class="tk-dhint" role="status"></div>'
            + _drawer_html(iid, th, off, saved=saved, mine=mine, role=role, plain=plain, rounds=rounds) + '</form>')


DEC_GO = "남은 결정 {n}건"
DEC_GO_DONE = " · {m}건 중 {k}건 답함"
DEC_GO_LINK = "결정 카드 펴기"


def _dec_html(iid, n, total=0, done=0):
    """바닥 칸 작성 줄 바로 위의 열린 결정 띠(이슈 #2389 → #2403 판단 28 → #20252) — 「남은 결정 n건 · m건 중 k건 답함 · 결정 카드
    펴기」. 누르면 바닥 칸 결정 카드를 펴고(`#dec` — 대화 화면 스크립트가 가로챈다), 펴진 동안은 숨는다. 접기는 카드
    안 입력 줄 바로 위의 접기 줄이 맡고 두 줄의 세로 자리를 맞춰(이슈 #20562) 펴기·접기가 엄지(폰)·작성 줄 곁(넓은 창)의 한 자리에 선다. 머리 줄 아래에 두던 것은 손이 안 닿았다(#20252). 열린
    결정이 없으면 빈 글이다. 「m건 중 k건 답함」은 이번 묶음에 답한 것이 있을 때만(카드 머리 「2 / 5 · 답함 1」과 같은 수). 수는
    페이지 GET 때 한 번 세고, 그 뒤는 카드를 다시 받을 때 스크립트가 고친다."""
    if not n:
        return ""
    tail = DEC_GO_DONE.format(m=int(total), k=int(done)) if done else ""
    return (f'<a class="tk-dec" href="#dec" data-dec="" aria-expanded="false" aria-controls="deccard">'
            f'{ui.icon("priority_high")}<span class="tk-decn">{ui.esc(DEC_GO.format(n=int(n)))}'
            f'<span class="tk-decd num">{ui.esc(tail)}</span></span>'
            f'<span class="tk-decgo"><span class="tk-decl">{DEC_GO_LINK}</span>{ui.icon("expand_less")}</span></a>')


def _deccard_html(token, issue, drows, *, live, next_iid=None):
    """바닥 칸 결정 카드(`decision_panel.talk_card`) — 세션 낱말은 이 이슈 세션 행에 산 세션이 있나(`face_live`)와 이어 발사
    꼬리표로 정한다. next_iid 는 다 답함 줄의 「다음 결정」(`decisions.next_open_issue`). 열린 결정이 없으면 ''."""
    wait_tag = tracker.WAIT_DECISION_TAG in str(issue.get("tags") or "").split(",")
    return decision_panel.talk_card(token, issue, drows, live=bool(live), wait_tag=wait_tag, next_iid=next_iid)


def _moved_rows(conn, iid):
    """팀으로 올라간 옛 번호면 `(새 번호, 결정 행들)`, 아니면 None(이슈 #20431). 행은 팀 이슈 쪽 것이고 `id` 만 옛 결정 id 다 —
    올리기 전에 열어 둔 카드는 옛 id 로 고른 답과 쓰던 글을 들고 있어, 새 id 를 주면 그것을 잃고 「답함」이라고 잘못 알린다. 옛
    id 로 온 답은 `decisions.handle_answer`·`handle_answers` 가 팀 쪽 결정에 잇는다. 올린 뒤 팀 이슈에 새로 생긴 물음은 싣지
    않는다(옛 화면이 들던 것만)."""
    import teampromote      # 함수 안 — 합류한 콘솔에서만 쓰는 길이다
    new = teampromote.promoted_to(conn, int(iid))
    if new is None:
        return None
    olds = {}
    for r in tracker.decisions(conn, int(iid)):
        to = teampromote.moved_decision(conn, r["id"])
        if to is not None:
            olds[to["id"]] = r["id"]
    return new, [dict(r, id=olds[r["id"]]) for r in decision_panel.batch_rows(conn, new) if r["id"] in olds]


def _next_iid(conn, iid, drows):
    """열린 결정이 있을 때만 「다음 결정」을 잰다 — 카드가 없으면 쓸 자리가 없다."""
    return decisions.next_open_issue(conn, iid) if any(r["state"] == "open" for r in drows) else None


def render_deccard(token, iid, *, agents):
    """GET /issues/<id>/talk/deccard → (코드, HTML) — 페이지 GET 이 바닥 칸에 그린 결정 카드와 같은 마크업(이슈 #2403 판단 42).
    카드를 펼 때 다시 받아 다른 곳에서 답한 결정을 걸러 낸다. 열린 결정이 없으면 200 빈 글, 없는 이슈는 404. 아무것도 쓰지
    않는다. 팀으로 올라간 옛 번호면 팀 이슈 쪽 결정을 낸다(`_moved_rows`)."""
    conn = tracker.connect()
    try:
        issue = tracker.get(conn, int(iid))
        if issue is None:
            return 404, ""
        if tracker.is_ask(conn, int(iid)):      # 팀원 요청의 물음은 요청 카드에서 답한다(이슈 #20494 판 2 Task 6)
            return 200, ""
        live = face_live(tracker.sessions_for(conn, int(iid)), agents)
        at, drows = _moved_rows(conn, iid) or (int(iid), decision_panel.batch_rows(conn, int(iid)))
        nxt = _next_iid(conn, at, drows)
    finally:
        conn.close()
    return 200, _deccard_html(token, issue, drows, live=live, next_iid=nxt)


def _watch_item(iid, on):
    """⋮ 메뉴의 고정 바로 아래 한 줄 — 이 일 지켜보기(이슈 #20791). `on` 은 켜졌나이고, 지켜볼 수 없는 이슈는 None 이라 줄이 없다."""
    if on is None:
        return ""
    return (f'<button type="button" class="tk-mi" role="menuitemcheckbox" aria-checked="{"true" if on else "false"}" data-act="watch"'
            f' data-url="{ui.base()}/issues/{int(iid)}/watch">{ui.icon(livewatch_view.ICON, fill=on)}'
            f'<span class="l">{livewatch_view.NAME_ON if on else livewatch_view.NAME}</span></button>')


def _recheck_item(iid, word):
    """⋮ 메뉴 「이슈와 세션에 하는 일」 묶음의 고정 아래 한 줄(이슈 #20147 규칙 차) — 행 메뉴·정보 면과 같은 「다시 챙길 날」 창을 연다
    (web/resv.js 가 `data-resv` 를 받는다). 끝나면 이 대화 면으로 돌아온다. 글이 비면(닫힌 이슈) 없다."""
    if not word:
        return ""
    import recheck_view     # 함수 안 — recheck_view 가 issues 를 싣는다
    back = f"/issues/{int(iid)}/talk"
    return (f'<a class="tk-mi" role="menuitem" data-resv href="{ui.esc(ui.addr(recheck_view.href(iid, back)))}">{ui.icon("flag")}'
            f'<span class="l">{ui.esc(word)}</span></a>')


def _menu_facts(conn, iid, issue):
    """⋮ 메뉴 뿌리 사실(이슈 #20061) — 고정(그 이슈를 진 행의 구성원 any, 이슈 목록이 보이는 고정과 같은 자), 조정 이슈, 이슈의 다음 회차
    모델·effort, 발사 설정의 모델·effort(목록 밖 값 — effort 「-」(지정 안 함) 등 — 은 빈 값), 회차 수."""
    import sessionlist      # 함수 안 — 순환을 피한다(`_menu_html` 과 같다)
    d = driver.launch_settings(conn)
    dm, de = driver.launch_values(d.get("launch.model") or "", d.get("launch.effort") or "")     # 새 대화 칸과 같은 값
    return {"pinned": any(m.get("pinned") for m in tracker.row_members(conn, iid)), "coord": tracker.has_coord_tag(issue.get("tags")),
            # 다시 챙길 날 줄의 글(이슈 #20147 규칙 차) — 닫힌 이슈는 빈 글이라 줄이 없다
            "rc": recheck.menu_word(issue, tracker.today_str()),
            "watch": (livewatch_view.parts(conn, int(iid)) or (None,))[0],
            "pm": issue.get("launch_model") or "", "pe": issue.get("launch_effort") or "",
            "dm": dm if dm in driver.model_names(conn) else "", "de": de if de in driver.effort_names(conn) else "",
            "rounds": len(sessionlist.rounds_of(conn, iid))}


def read_prefs(conn):
    """보는 사람의 대화 글 줄 길이(설정 `talk.width`, 이슈 #20662)와 집중 보기 아래 줄(`talk.focus_line`, 이슈 #20741), 쓰던 글을 기기
    사이에 잇기(`talk.sync`·`talk.sync_mb`, 이슈 #20783), 안 본 답을 세우는 법(`talk.pair`, 이슈 #20883) → 대화 면 뿌리에 싣는 속성 글. 못 읽으면 공장값이다. 줄 간격과 글꼴은 보기 값이라 문서 뿌리에 있다(`view.root_attrs`)."""
    import auth
    s = defaults.spec("talk.sync_mb")
    try:
        mb = int(defaults.get(conn, s.key, auth.acting_user()))
    except Exception:  # noqa: BLE001 — 설정을 못 읽어도 대화는 선다
        mb = s.default
    return _pref_attrs(conn, (("talk.width", "data-width"), ("talk.focus_line", "data-focus-line"), ("talk.sync", "data-sync"),
                              ("talk.pair", "data-pair"))) + f'data-sync-mb="{mb}" '


def read_voice(conn):
    """보는 사람의 음성 대화 설정 셋(이슈 #20349) → 대화 면 뿌리에 싣는 속성 글. `web/talkvoice.js` 가 읽는다."""
    return _pref_attrs(conn, (("talk.voice_read", "data-vread"), ("talk.voice_rate", "data-vrate"),
                              ("talk.voice_listen", "data-vlisten")))


def read_call(conn):
    """통화의 화면 쪽 설정(이슈 #20871) → 대화 면 뿌리의 속성 글. `web/talkcall.js` 가 읽는다."""
    import auth
    try:
        name = calllog.clean_name(defaults.get(conn, "call.name", auth.acting_user()))
    except Exception:  # noqa: BLE001 — 설정을 못 읽어도 대화는 선다
        name = defaults.spec("call.name").default
    return _pref_attrs(conn, (("call.barge", "data-cbarge"), ("call.miss", "data-cmiss"))) + f'data-cname="{ui.esc(name)}" '


def _pref_attrs(conn, pairs):
    """(설정 키, 속성 이름) 쌍 → 고르는 설정의 값을 싣는 속성 글. 못 읽거나 보기 밖이면 공장값이다."""
    import auth
    out = ""
    for key, attr in pairs:
        s = defaults.spec(key)
        try:
            v = defaults.get(conn, key, auth.acting_user())
        except Exception:  # noqa: BLE001 — 설정을 못 읽어도 대화는 선다
            v = s.default
        out += f'{attr}="{v if v in dict(s.options) else s.default}" '
    return out


def render_page(token, iid, *, session="", agents, registry):
    """GET /issues/<id>/talk → (코드, 페이지). 머리 줄(번호·제목·면 전환·도구 보기 손잡이·흐름 글자 크기) · `?session=` 칩 · 빈 흐름 틀(처음
    조각은 페이지 JS 가 `data-flow` 로 받는다 — `data-frag` 는 전 화면 `ui.FRAG_JS` 가 처음에 받아 갈아 끼우는 이름이다)
    · 올리는 중 말풍선 자리(`.tk-pend`) · 바닥 칸(옛 정보 면 패널의 붙박이를
    옮김) · 받는 세션 시트 자리. 없는 이슈나 이 이슈 실이 아닌 `session` 은 404.

    정보 면 GET 과 같은 자격으로 커밋을 한 번 찾아(`commits.discover`) 흐름 조각이 읽을 메모를 채운다 — 흐름 조각 GET 은
    찾지 않는다."""
    import flow_view   # 함수 안 — flow_view 가 talkview 를 함수 안에서 싣는다. 이슈 창 자산 태그(이슈 #20445)
    iid = int(iid)
    conn = tracker.connect()
    try:
        issue = tracker.get(conn, iid)
        if issue is None:
            return 404, ui.page("없는 이슈", ui.empty("없는 이슈다"), active="/issues")
        memo = {}
        ths, recv, lock = _recv(conn, iid, memo, "", agents, registry, time.time())
        if session:
            pick = next((t for t in reversed(ths) if t["sid8"] == session), None)
            if pick is None:
                return 404, ui.page("없는 세션", ui.empty("이 이슈에 붙은 세션이 아니다"), active="/issues")
            if pick["sid"]:
                recv, lock = pick["sid"], ("expired" if pick["seam"] == "expired" else "")
        _rel, lock = _relay_for(relay_of(conn, iid, ths, registry=registry), ths, recv, lock)
        at_pc, away = _away(ths, recv, registry)
        nd = None if away or is_plain(issue) else _round_need(conn, iid, issue, ths, recv, registry)
        if nd:
            away, lock = (nd.note(), "shut") if nd.shut else ("", "")
        lock = "away" if away and not nd else lock
        rows = memo["rows"]
        live = face_live(rows, agents)
        drows = decision_panel.batch_rows(conn, iid)
        nxt = _next_iid(conn, iid, drows)
        facts = dict(_menu_facts(conn, iid, issue), next=nxt or decisions.next_open_issue(conn, iid))
        dsaved, nmine = talkdrawer.load(conn), talkmine.count(conn, iid)   # ＋ 서랍 칸 차례·내 글 수(이슈 #20071)
        voice = voice_on(issue)            # 음성 메시지 입구(이슈 #20347)
        voice_attrs = read_voice(conn) if voice else ""
        call = call_on(issue)              # 통화 입구(이슈 #20871)
        call_attrs = read_call(conn) if call else ""
        called = call or calllog.stamp(conn, iid)[0] > 0       # 플러그인을 꺼도 지난 통화는 펴 읽는다
        foreign = "" if is_plain(issue) else ui.foreign_head_of(conn, iid)          # 범위 밖 머리(이슈 #20179 판 4 작업 8, 판단 49) — 정보 면과 같은 줄
        read_attrs = read_prefs(conn)
        ask_issue = tracker.is_ask(conn, iid)
        models = None if facts["coord"] else _model_data(conn, recv)
        plain = is_plain(issue)            # 일반 대화(이슈 #20544) — 번호 자리에 폴더, 이슈 면 전환과 본문 팝업이 없다
        place = plain_place(conn, issue) if plain else ""
        pc = plainchat.get(conn, iid)      # 이슈가 된 대화에도 있다 — 커밋 줄의 「바뀐 파일」 판을 그 화면에서도 연다
        if plain:
            pc = pc or {}
            facts.update(pinned=bool(pc.get("pinned_at")), archived=bool(pc.get("archived_at")), outside=is_outside(pc))
            card = plain_card(conn, iid, ths)
            if card:
                lock = away = at_pc = ""
        at_pc = pcmark.where(conn).talk_name(at_pc) if recv and lock != "expired" and not (plain and card) else at_pc
    finally:
        conn.close()
    sub = " · ".join(x for x in (place if plain else f"#{iid}", at_pc) if x)          # 폰 껍데기 머리의 둘째 줄 — 세션이 도는 PC 의 이름까지(이슈 #20676·#20908)
    ndec = sum(1 for r in drows if r["state"] == "open")
    # 팀원 요청(이슈 #20494 판 2 Task 6) — 물음은 요청 카드에서 답한다. 결정 카드와 띠 대신 「요청 카드에서 답하기」 한 줄(`a.tk-ask`)이
    # 띠 자리에 서고, 답 줄임키 `a`·흐름의 「결정 카드에서 답하기」도 그 링크로 간다(`web/deccard.js`). `tk-dec` 를 주지 않는다 — 띠로 읽혀 숨는다
    deccard = "" if ask_issue else _deccard_html(token, issue, drows, live=live, next_iid=nxt)
    first = next((t for t in reversed(ths) if recv and t.get("sid") == recv), None)
    found, _note = commits.discover(iid)
    commits.remember(iid, found)
    title = str(issue.get("title") or "")
    faces = "" if plain else faces_nav(iid, rows, agents, current="talk")
    # 조수·임시 조수 대화(이슈 #20111 판 3) — 다른 이슈 대화는 뿌리 속성·메뉴·글 칸이 그대로다. 들어오는 자리(머리 단추·서랍 줄)만 모두에 선다
    role, sec = sec_role(issue)
    closed = closed_temp(issue)
    tparts = _temp_html(sec, closed) if role == "temp" else None
    # 폰 머리줄(#2395 — ‹ · 제목 덩이 · ⋮, ⋮ 는 #20071 에 ＋ 서랍 칸으로 갔다가 #20420 ③ 에 머리 줄에도 돌아왔다)은 같은 머리 줄 끝에 서고 CSS 가 폭에 따라 옛 손잡이와 갈라 보인다. ⋮ 메뉴는 머리 줄 밖
    # 넓은 창 제목을 누르면 본문 팝업(이슈 #20420 ④) — 폰 제목 덩이(`.tk-tt`)와 같은 `data-bp-open`. 팝업은 메뉴 뒤 뿌리 자식
    ident = (f'<span class="tk-id tk-plc">{ui.icon("terminal" if is_outside(pc) else "chat_bubble")}{ui.esc(place)}</span><span class="tk-title" title="{ui.esc(title)}">' if plain else
             f'<span class="tk-id">#{iid}</span><span class="tk-title" title="{ui.esc(title)}" '
             'role="button" tabindex="0" aria-haspopup="dialog" data-bp-open>')
    # 대화 목록 단추 — 일반 대화를 목록 옆 칸에 실었으면 그 목록이 왼쪽에 서 있다(새 창에서는 그대로 선다)
    tl_btn = "" if plain and ui.iwin_on() else _tl_html(iid)
    head = (f'<header class="hd">{_sec_back_html() if role else ""}{ident}{ui.esc(title)}</span>{_sec_head_html(role)}{faces}{_find_html()}{tl_btn}{_win_html(iid, session)}{_focus_btn("btn ghost tk-fon")}{_dock_html()}{_views_html()}'
            f'{_theme_html(_win_item(iid, session))}{_zoom_html()}{_dmore_html()}'
            f'{_bar_html(iid, title, tags=issue.get("tags") or "", place=place)}</header>{_menu_html(iid, first, token=token, facts=facts, role=role, session=session, plain=plain, models=models, voice=voice)}'
            f'{"" if plain else _bodypop_html(iid, title, issue)}')
    quick = _quick_of(issue)
    # 대화 목록 펼침 판. 뿌리(`#sessionchat.talk`)가 자리 기준이다
    tl_panel = _tl_panel()
    tl_js = f"<script>{ui.FILTERBOX_JS}</script><script>{ui.TALKLIST_JS}</script>"
    chip = (f'<div class="tk-chip">{ui.esc(SESSION_CHIP.format(sid8=session))} · '
            f'<a href="{ui.base()}/issues/{iid}/talk">{ALL_FLOW}</a></div>' if session else "")
    # 여기서 묻기(이슈 #20628) — 읽는 칸 표지는 흐름 상자와 결정 카드 칸에만. 조수 창(폰 조수 시트도 같은 문서다)에는 스크립트째 없다
    read = "" if ui.secwin_on() else ' data-ask="talk"'
    dock = ('<div class="sc-dockwrap"><button type="button" class="sc-newc" hidden></button>'
            # 알림 줄(이슈 #20061 — 고정·모델 바꿈과 [되돌리기])은 옛 알림 칸 바로 위다. 둘 다 설 수 있다
            '<div class="tk-noteslot" role="status"></div><div class="sc-noteslot"></div><div class="sc-confirmslot"></div>'
            # 머리 칸 자리(판정 C17) — 조각의 `.sc-headx`(다른 세션 줄)가 여기로 온다. 대화 면에는 패널 머리가 없다
            '<div class="sc-headslot"></div>'
            f'<div class="sc-midslot">{sessionchat._now_html({"kind": "loading"})}</div>'
            # 넓은 창의 백그라운드 작업 줄 자리(이슈 #20124) — 안은 `web/talkbg.js` 가 그린다
            '<div class="tk-bgslot"></div>'
            # 모델 줄(`.sc-subslot`)과 넓은 창 「내 글 목록」·「마지막 내 글」은 한 줄(이슈 #20071 — 폰은 ＋ 서랍 칸이 같은 일을 한다)
            + f'<div class="tk-subrow"><div class="sc-subslot"></div>{_mined_html(nmine)}{_focus_btn("tk-fin")}</div>'
            + '<button type="button" class="sc-unfold" data-act="unfold" hidden></button>'
            # 결정 카드 자기 칸(이슈 #2403 판단 42) — 질문 카드 칸(`.sc-midslot`)은 조각마다 갈아 끼우니 따로 둔다
            + f'<div class="sc-decslot"{read}>{deccard}</div>'
            # 열린 결정 띠 — 카드 바로 아래·작성 줄 바로 위(이슈 #20252, 펴기·접기 한 자리. 카드가 펴진 동안은 숨고 카드의 접기 줄이 그 자리에 선다, #20562)
            + (askcard.link_line(iid) if ask_issue else _dec_html(iid, ndec, len(drows), len(drows) - ndec))
            # 내 글 오가기(이슈 #20071 결정 7·8) — 경고 줄과 오가기 줄 그릇. 오가는 동안 폰은 작성 줄 자리를, 넓은 창은 모델 줄 자리를
            # 빌린다. 줄 안은 `web/talkmine.js` 가 짓는다. 그 앞은 ＋ 서랍 순서 바꾸기 손잡이 줄 그릇(결정 34 — 모드 동안 폰 작성 줄 자리를
            # 빌린다, 안은 `web/talkdrawer.js` 가 짓는다)
            + f'<div class="tk-dbar" role="group" aria-label="{DRAWER_BAR}" hidden></div>'
            + f'<div class="tk-mwarn" role="status" hidden></div><div class="tk-mnav" role="group" aria-label="{MINE_NAV}" hidden></div>'
            # 찾은 곳 오가기 줄(이슈 #20301 판단 24) — 내 글 오가기 줄과 같은 자리를 한 번에 하나만 빌린다. 안은 `web/talkfind.js` 가 짓는다
            + f'<div class="tk-fnav" role="toolbar" aria-label="{FIND_NAV}" hidden></div>'
            # 음성 메시지(이슈 #20347) — 녹음 줄은 작성 줄 자리를 빌린다(`tk-rec`). 안은 `web/talkrec.js` 가 짓는다
            + (voice_slots() if voice else "")
            + (call_slots() if call else "")
            + (tparts["fold"] + tparts["closed"] if tparts else "")
            + _form_html(token, iid, recv, lock, _who_piece(None if plain and len(ths) < 2 else first, sessionchat._Keys()), th=first, rnote=nd.note() if nd and not nd.shut else "",
                         saved=dsaved, mine=nmine, role=role, coord=bool(facts["coord"]), plain=plain, rounds=facts["rounds"], away=away,
                         voice=voice, call=call, start=bool(nd and nd.start))
            + '</div>')
    # 칠한 칸의 토큰 색은 `/code` 와 같은 `hl_css` 그대로(판단 56) — 대화 면 CSS 가 뒤에 와서 바탕·`.cs`·줄 그릇을 덮는다
    # 테마 칠하기는 셸 `hl_css` 뒤(같은 특이도라 순서로 이긴다), 대화 면 CSS 앞. 대화 면 CSS 는 인라인이라 셸 CSS 처럼 글꼴 주소에
    # 경로 접두를 붙인다(`ui.css_with_base` 와 같은 치환). 테마는 문서 뿌리 값이다(`view.boot_script` 가 그리기 전에 단다, 이슈 #20317)
    talk_css = ui.TALK_CSS.replace("url(/assets/", f"url({ui.base()}/assets/") if ui.base() else ui.TALK_CSS
    body = (f'{codeview.hl_css()}{_theme_hl_css()}<style>{talk_css}</style><style>{ui.TALKSCHED_CSS}</style>'
            + (f"<style>{ui.ASKCARD_CSS}</style>" if ask_issue else "")
            + (f"<style>{ui.CALL_CSS}</style>" if called else "")
            + f'<div id="sessionchat" class="sc talk{" tk-closedon" if closed else ""}" data-iid="{iid}" data-live="{live}" '
            + read_attrs
            # 조수 갈래와 조수 번호(이슈 #20111) — 임시 조수 이름은 폰 부제(「임시 조수 2」)가 쓴다. 다른 이슈 대화에는 없다
            + (f'data-role="{role}" data-sec="{sec}" data-tname="{ui.esc(TEMP_NAME)}" ' if role else '')
            # 일반 대화(이슈 #20544) — 폰 부제가 번호 대신 이 글을 쓴다(`web/busy.js` `subtitle`)
            + (f'data-place="{ui.esc(place)}" data-card="{card["kind"] if card else ""}" ' if plain else '')
            # 조수 창 모드(이슈 #20243 작업 6) — JS 가 흐름 받기 주소에 창 질의를 잇고 본문 쪽(`parent.wdSecWin`)과 손을 잡는다.
            # `data-flow` 는 질의 없이 둔다(JS 가 그 뒤에 `?sid=` 를 잇고 `/seen` 주소를 짓는다)
            + ('data-secwin="1" ' if ui.secwin_on() else '')
            + ('data-voice="1" ' + voice_attrs if voice else '')
            # 통화의 제목 — 앱의 알림에 선다(이슈 #20871). 조수와 일반 대화는 번호 없이
            + (f'data-call="1" data-ctitle="{ui.esc(title if role or plain else f"#{iid} {title}")}" ' + call_attrs if call else '')
            + f'data-flow="{ui.base()}/issues/{iid}/talk/flow" data-session="{ui.esc(session)}" data-lock="{ui.esc(lock)}" '
            # 「/」 빠른 명령(#2395 C2) — 기술지원 이슈만 실린다(빈 목록이면 안 싣는다). 목록 앞에 선다
            + (f'data-quick="{ui.esc(json.dumps(quick, ensure_ascii=False))}" ' if quick else '')
            # 받는 세션 스킬·명령(이슈 #20099) — 모든 이슈. 첫 「/」 에 sid 마다 한 번 받는다
            + f'data-slash="{ui.base()}/issues/{iid}/talk/slash" '
            # 글 칸 안내(이슈 #20289 판단 5·27) — 폰 빈 칸 「보내기 길게 눌러 예약」, 받는 세션이 계정 한도면 「계정 여유가 생기면 보낸다」
            + f'data-ph-hold="{ui.esc(chatsched_view.PH_HOLD)}" data-ph-lim="{ui.esc(chatsched_view.PH_LIMIT)}" '
            # 문서는 굴리지 않는다(흐름 상자가 굴린다) — 셸의 당기기 새로고침이 흐름 위로 굴리기를 가로채지 않게 끈다
            + 'data-no-ptr>'
            f'{head}{foreign}{tl_panel}{chip}{tparts["first"] if tparts else ""}<div class="sc-body"{read}></div><div class="tk-pend"></div>'
            # 아직 관제소에 못 올린 녹음의 말풍선 자리 — 올리는 중 말풍선 바로 뒤
            + ('<div class="tk-vpend"></div>' if voice else "") +
            f'{dock}{_focus_bar()}'
            '<div class="tk-sheetslot"><dialog class="tk-sheet" aria-label="받는 세션"></dialog></div>'
            # 보내기 전 말풍선의 「보내는 때」 메뉴(이슈 #20289 판단 6·11) — 누른 손잡이 곁에 뜬다(`web/talksched.js`)
            + chatsched_view.menu_html("pre", now=datetime.datetime.now(), cls=" tk-lpb") +
            # 모델·보기 설정 시트 그릇(이슈 #20061) — 셸 시트(`esqSheet`)가 없을 때와 데스크톱에서 `web/talkmenu.js` 가 채운다
            '<div class="tk-msheet" role="dialog" aria-modal="false" aria-labelledby="tk-msh-t" hidden></div>'
            # 백그라운드 작업 판(이슈 #20124) — 셸 시트가 안 서는 창에서 `web/talkbg.js` 가 채운다
            '<div class="tk-bgp" role="dialog" aria-modal="false" aria-label="백그라운드 작업" hidden></div>'
            # 상태의 첫 낱말이 바뀐 것을 읽어 주는 칸(이슈 #20026) — 알림 영역은 글이 바뀌기 전부터 문서에 있어야 읽힌다
            '<div class="sc-live" role="status"></div>'
            f'<script>{ui.BUSY_JS}</script><script>{ui.TALKBG_JS}</script><script>{ui.DRAFTSYNC_JS}</script><script>{ui.SENTACT_JS}</script><script>{ui.SESSIONCHAT_JS}</script><script>{ui.DECSEND_JS}</script><script>{ui.TALKZOOM_JS}</script><script>{ui.TALKMEDIA_JS}</script><script>{ui.DECCARD_JS}</script>'
            # ⋮ 메뉴(이슈 #20061) — 묶을 때 `root.scApi`(SESSIONCHAT_JS)·`talkZoom`(TALKZOOM_JS)을 읽으니 둘 뒤다. 모델 시트의
            # 짝 맞추기(`MODELPICK_JS`, 이슈 #20644)가 그 앞이고, 표는 메뉴의 `data-models` 다
            f'<script>{ui.MODELPICK_JS}</script><script>{ui.LIVEWATCH_JS}</script><script>{ui.TALKMENU_JS}</script>'
            + _driver_js() +
            # 본문 팝업·머리 ⋮ 칸 창 API(이슈 #20420 ③④) — ⋮ 는 sessionchat.js 가 묶은 머리 단추를 누르니 그 뒤다
            f'<script>{ui.TALKBODY_JS}</script>'
            # 일반 대화(이슈 #20544) — 이름·보관·고정·읽음. `root.scApi` 와 `root.tkMenu` 를 읽으니 ⋮ 메뉴 뒤다
            + (f'<style>{ui.PLAINOPS_CSS}</style><template data-pc-roomt>{ui.icon("token")}<span><b></b> <span data-t></span></span></template><script>{ui.PLAINOPS_JS}</script>' if pc is not None else '') +
            # 새 세션으로 넘어가기(이슈 #20300) — `root.scApi`·⋮ 메뉴 판단(`WDTalkMenu`)·알림 줄을 쓰니 ⋮ 메뉴 뒤다
            f'<script>{ui.TALKRELAY_JS}</script>'
            # 다시 챙길 날 창(이슈 #20147) — ⋮ 메뉴 줄이 연다. 여닫기는 RESV_JS, 폼은 RECHECK_JS
            f'<script>{ui.RESV_JS}</script><script>{ui.RECHECK_JS}</script>'
            # 내 글 오가기(이슈 #20071) — `root.scApi` 와 서랍 칸을 읽으니 ⋮ 메뉴 뒤다
            f'<script>{ui.TALKMINE_JS}</script>'
            # 흐름 끝의 내 글과 답(이슈 #20883) — `root.scApi` 와 내 글 오가기(`root.tkMine`)를 쓴다
            f'<script>{ui.TALKPAIR_JS}</script>'
            # 이 대화에서 찾기(이슈 #20301) — 내 글 오가기의 줄로 가기(`WDTalkMine.seeker`)를 쓰니 그 뒤다
            f'<script>{ui.TALKFIND_JS}</script>'
            # ＋ 서랍 순서 바꾸기(이슈 #20071 Task 6) — `root.scApi.composeHold`(오가기와 같은 작성 줄 빌리기)를 쓰니 오가기 뒤다
            f'<script>{ui.TALKDRAWER_JS}</script>'
            # 화면 켜 두기(이슈 #20125)
            f'<script>{ui.TALKWAKE_JS}</script>{tl_js}'
            # 집중 보기(이슈 #20741) — `root.scApi` 와 결정 카드(`root.dcApi`)를 읽는다. 조수 창에는 없다
            + ("" if ui.secwin_on() else f'<script>{ui.TALKFOCUS_JS}</script>') +
            # 보내기 전 글(이슈 #20289 판 2) — 말풍선 손잡이·접힘·지우기 되돌리기·고치기·`#m-<mid>` 도착. `root.scApi` 와 ⋮ 메뉴 알림 줄을 쓴다
            f'<script>{ui.TALKSCHED_JS}</script>'
            # 통화(이슈 #20871) — 통화 중의 Alt+V·Alt+Shift+V 를 먼저 받으려 음성 메시지 앞에 선다
            + (f'<script>{ui.TALKCALL_JS}</script>' if called else "") +
            # 음성 메시지(이슈 #20347) — `root.scApi`·`root.tkWake`·⋮ 메뉴 알림 줄을 쓰니 그 뒤다. 음성 대화(이슈 #20349)는 녹음의
            # `root.tkRec` 을 쓰니 다시 그 뒤다
            (f'<script>{ui.TALKREC_JS}</script><script>{ui.TALKVOICE_JS}</script>' if voice else "") +
            # 밀기 엔진(이슈 #20111 판 4 결정 49) — 정보 면으로 넘기기와 면 링크(`nav.faces`·`data-face-go`)의 폰 `location.replace`.
            # 대화 면 스크립트는 엔진을 읽지 않는다(다시 챙길 날 창은 보낼 때 알림 막대로 `esqSwipe.toast` 를 쓴다)
            f'<script>{ui.SWIPE_JS}</script></div>'
            + (pclost_view.assets() if pcmark.far() else "")
            + (ui.herask_tags("talk", token) if read else "")
            # 이슈 창·따로 창(이슈 #20445 판 1) — 표지 문서이거나 설정이 `page` 가 아닐 때만(따로 자산)
            + flow_view.issuewin_doc_tags())
    # 앱 창은 제목줄에 `document.title` 을 늘 보인다 — 제목 전문은 머리 줄 한 곳에 두고 탭 이름은 번호로 가른다(#2291)
    # 폰 단계 껍데기 머리 표지(이슈 #20420 ③④) — 껍데기가 머리 오른쪽 ⋮(`#sg-more`)를 세우고 제목 누름을 본문 팝업으로 넘긴다
    if plain:       # 본문 팝업이 없어 `body` 표지도 없다. 왼쪽 메뉴는 「대화」가 켜진다
        out = ui.page(title, body, active=plainchat.PATH, head=(title, sub, (), ("more",)))
        return 200, ui.col_doc(out) if ui.iwin_on() else out        # 대화 목록 옆 칸 — 폰 문턱이 칸 폭에 맞는다
    return 200, ui.page(f"#{iid} 대화", body, active="/issues",
                        head=(title, sub, faces_items(iid, "talk"), ("more", "body")))
