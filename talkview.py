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
import json
import os
import re
import time

import claude_run   # 받는 세션 저장 옵션(`respawn_opts`, 이슈 #20061)
import codeview     # 칠하기 색 규칙(`hl_css`) — talkview 는 콘솔 안에서만 실린다
import commits
import decision_panel   # 대화 결정 카드(`talk_card`, 이슈 #2403)
import decisions        # 답 글 조각·답한 그림 줄(`answer_parts`·`answer_got_html`)
import defaults         # 발사 설정 `launch.model`·`launch.effort`(⋮ 메뉴 사실, 이슈 #20061)
import issue_file
import issue_report
import sessionchat
import sessionctl
import sessionwake
import slashcmds        # 「/」 목록의 받는 세션 스킬·명령(이슈 #20099)
import talkacts         # ⋮ 메뉴 이름·「모델 바꿈」 줄·띄우기 갈래(이슈 #20061)
import talkflow
import talkhl
import talklist
import talkdrawer      # ＋ 서랍 칸 차례(사람 설정 `talk.drawer`, 이슈 #20071)
import talkmine        # 조각 뿌리 내 글 수·판 표시(`data-mine`·`data-mine-v`, 이슈 #20071)
import talkmedia
import textlinks
import timeline
import tracker
import transcript
import ui

# 도구 보기 세 방식(판단 4·6) — (값, 이름, 아이콘). 기본은 묶음.
VIEWS = (("b", "묶음", "unfold_less"), ("l", "줄마다", "format_list_bulleted"), ("a", "전부 펼침", "unfold_more"))

# 명령 요지(판단 44) — 도구 줄은 `build` 가 이 함수를 `LogCtx.gist` 로 넘겨 `_tool_html` 이 그린다(판정 C5).
gist = talkflow.gist

HIST_CLIP = 110                     # 긴 이력 줄의 첫 줄 글자 수(판단 13)
MORE = "전문 펼치기"
FIRST_NOTE = "여기가 첫 기록이다 — {md}"
OLDER = "앞 회차 불러오기"
WEEKDAYS = "월화수목금토일"
FOLD_TEXT = "{span}회차 · 보관 기간이 지나 대화가 없다 · {n}개"
EXPIRED_TAIL = "이 회차 대화는 보관 기간이 지나 없다"
HANDOFF_VIEW = "HANDOFF 보기"
HANDOFF_GONE = "인계문은 그 워크트리에 있었다 — 지금 찾을 수 없다"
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
            "expired": ("종료됨", "보관 기간이 지나 이어 띄울 수 없다 — 새 회차로 시작한다")}
# 종료됨 입력칸 안내(#2291) — 종료됨에는 지금 줄이 서지 않고 이 글이 입력칸 안에서 말한다. 시각은 `HH:MM`. 폰·좁은 창은 짧은
# 글(`data-ph-n`)이다 — 390 폭에서 칩·📎·보내기 옆 글 칸 한 줄(16px 글자 11자 안팎)에 들어야 한다. 회차는 칩이 보인다
PH_GONE = "{n}회차는 {at}꺼졌다 — 보내면 이어 띄운다 · Ctrl+Enter 로 보낸다"
PH_EXPIRED = "{n}회차는 보관 기간이 지나 이어 띄울 수 없다"
PH_GONE_N = "보내면 이어 띄운다"
PH_EXPIRED_N = "보관 기간이 지났다"
# 대화 탭 점(#2291) — 산 상태의 색 갈래만 점을 단다. 쉬는 중·종료됨·상태 모름(`idle`)은 점이 없다
TAB_DOT_TONES = ("ok", "warn")
TAB_WORD_RE = re.compile(r'data-word="([^"]*)"')
_TONE = {"okf": "ok", "ok": "ok", "warn": "warn", "acc": "acc"}
# 머지 결과 아이콘 — 7절 표 안 이름(실패는 「오류」 뜻의 `report_problem`, 취소는 `close`)
_MERGED_ICON = {"merged": "check_circle", "failed": "report_problem", "canceled": "close"}
_ORIGIN = {"repair": "머지 고침 세션", "attach": "손으로 붙임", "commit": "커밋 세션"}

_TIME_RE = re.compile(r"<time>([0-9]{2}:[0-9]{2}):([0-9]{2})</time>")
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


def _times(html):
    """세션 줄 HTML 의 `<time>HH:MM:SS</time>` → `<time title="HH:MM:SS">HH:MM</time>`(판단 45)."""
    return _TIME_RE.sub(lambda m: f'<time title="{m[1]}:{m[2]}">{m[1]}</time>', html)


def _clip(text):
    """긴 이력 글(판단 13) — 110자를 넘거나 여러 줄이면 첫 줄 110자 + 「전문 펼치기」 접이(전문). 링크는 `textlinks`."""
    text = str(text or "")
    first = text.split("\n", 1)[0]
    if len(first) <= HIST_CLIP and "\n" not in text.strip():
        return textlinks.esc(text)
    return (textlinks.esc(first[:HIST_CLIP]) + ("…" if len(first) > HIST_CLIP else "")
            + f'<details class="more"><summary>{MORE}</summary><div class="full">{textlinks.esc(text)}</div></details>')


def _a(href, text, *, blank=False):
    tgt = ' target="_blank" rel="noopener"' if blank else ""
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


def _hist_parts(iid, ev):
    """사건 하나 → (아이콘, 색, 글 HTML) 또는 None. 링크는 정보 면 타임라인과 같은 자리다."""
    k, row, base = ev["kind"], ev.get("row") or {}, ui.base()
    if k == "create":
        return "note_add", "", "등록"
    if k == "log":
        t = talkacts.flow_text(row.get("text") or "")
        if t:                                   # `[모델]` 기록 줄은 「모델 바꿈 · …」(이슈 #20061)
            return "memory", "", _clip(t)
        return "label_outline", "", _clip(row.get("text"))
    if k == "dec_q":
        return _dec_q(iid, ev)
    if k == "dec_a":
        # 답 그림 꼬리는 경로 대신 「· 그림 n장」, 그 아래 48px 그림 줄 — 답마다 `[data-flow]` 로 묶여 대화 면 덮개가 그 답의
        # 그림만 넘긴다(이슈 #2403 판단 24)
        rows = ev.get("rows") or [row]
        return "check_circle", "ok", "".join(
            f'<div>결정 답함 · {ui.esc(d.get("title") or "")} → '
            f'{decisions.answer_parts(_answer(d), iid, esc=ui.esc, count=True)}'
            f'{decisions.answer_got_html(iid, _answer(d))}</div>' for d in rows)
    if k == "commit":
        p = commits.row_parts(row)
        return "call_split", "", f'커밋 <code>{p["cell"]}</code> {p["subject"]}'
    if k == "commits":
        rows = ev.get("rows") or [row]
        lines = "".join(f'<div><code>{commits.row_parts(r)["cell"]}</code> {commits.row_parts(r)["subject"]}</div>'
                        for r in rows)
        return "call_split", "", f'<details class="more"><summary>커밋 {len(rows)}건</summary><div class="full">{lines}</div></details>'
    if k == "report":
        rid = int(row["id"])
        head = _a(f"{base}/issues/{int(iid)}/report/{rid}",
                  f'결과 리포트 {rid} · {ui.esc(row.get("title") or "")}', blank=True)
        verdict = f'<div class="sub">{ui.esc(row["verdict"])}</div>' if row.get("verdict") else ""
        return "description", "ok", head + verdict + _report_shot(iid, rid)
    if k in ("merge", "merged"):
        icon, tone, head, tail = timeline.merge_parts(ev)
        if k == "merged":
            icon = _MERGED_ICON.get(row.get("state"), "account_tree")
        return icon, tone, head + tail
    if k == "child":
        cid = int(row["id"])
        return "label", "acc", (f'후속 등록 · {_a(f"{base}/issues/{cid}", f"#{cid}")} '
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


def _seam(iid, it, key, items):
    th = it["th"]
    n, sid8, base = th["n"], th["sid8"], ui.base()
    seam = th.get("seam")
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
                + _a(f"{base}/issues/{int(iid)}/talk?session={ui.esc(sid8)}", SHARED_BTN))
    elif seam == "expired":
        body = f'{n}회차 · {ui.esc(_origin_text(th))} · {EXPIRED_TAIL}'
    else:
        body = f'{n}회차 · {ui.esc(_origin_text(th))}'
    log = it.get("text_log")
    if log:
        extra = (f'<details class="ho" data-k="{ui.esc(key)}:ho"><summary>{ui.icon("article")}{HANDOFF_VIEW}</summary>'
                 f'<div class="full">{textlinks.esc(log.get("text") or "")}</div></details>')
    elif seam == "handoff" and it.get("last_handoff"):
        body += " · " + _a(f"{base}/issues/{int(iid)}/handoff", HANDOFF_VIEW)
    elif seam == "handoff":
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
    return time.strftime("%Y-%m-%d", time.localtime(int(ms) / 1000))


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
    inner = (f'<summary>{ui.icon("history")}<span class="tx">{FOLD_TEXT.format(span=span, n=len(ths))}</span>'
             f'{_hm(it.get("ms"))}{ui.icon("expand_more")}</summary><div class="fbody">{rows}</div>')
    return _keyed(key, "details", "ln fold", inner, _attrs(it))


# ── 흐름 ──────────────────────────────────────────────────────────────────

def render_items(iid, f, *, token, keys=None):
    """`talkflow.build` 결과 → 줄 HTML 목록(항목마다 `sessionchat._keyed` 한 줄). `keys` 는 그 조각의 `_Keys` —
    바닥 조각(`render_dock_pieces`)과 나눠 써서 조각 안 열쇠가 겹치지 않는다(판정 C4, 없으면 새로 짓는다).

    열쇠: 이력은 `_hist_key`(행 id 또는 사건 시각 — 갱신 사이에 그대로), 그 밖은 `build` 가 지은 열쇠(`a:<file id>`·
    `s:<sid8>`·`f:<첫 sid8>`·`older`·세션 줄 열쇠·`b:<첫 도구 id>`). 줄마다 `data-at`(정렬 시각, 판정 C15), 판단 58 접힘
    대상 줄에는 `data-fold`. `token` 은 페이지 계약 자리다 — 흐름에는 고치기·지우기 폼이 없다(판단 33)."""
    del token
    keys = keys if keys is not None else sessionchat._Keys()
    items = f.get("items") or []
    out = []
    prev_day = ""
    # 이어 쓴 세션 글(#2342) — 바로 앞 세션 글과 이름표가 같고 그 사이에 도구 줄·묶음만 있으면 `cont`(폰은 이름표 줄을 숨긴다).
    # 한 이슈에 회차가 엇갈려 쓰기도 하니(2회차 글 뒤 3회차 글) 이름표 글자로 가른다. 그 밖의 줄과 날짜 경계는 끊는다
    last_who = None
    for it in items:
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
        elif kind == "attach":
            r = it["row"]
            href = f"{ui.base()}/issues/{int(iid)}/file/{int(r['id'])}"
            tx = (f'첨부 · {_a(href, ui.esc(r.get("name") or ""))}'
                  f' · {ui.esc(issue_file._size_label(int(r.get("bytes") or 0)))}') + _attach_media(iid, r)
            out.append(_hist_line(keys(it["key"]), "attach", "attach_file", tx, r.get("created"), attrs=_attrs(it)))
        elif kind == "seam":
            out.append(_seam(iid, it, keys(it["key"]), items))
        elif kind == "line":
            keys(it["key"])
            out.append(_with_attrs(_times(it["line"].html), _attrs(it)))
        elif kind == "bundle":
            out.append(_bundle(it, keys(it["key"])))
        elif kind == "older":
            out.append(_older(it, keys(it["key"]), f))
        elif kind == "fold":
            out.append(_fold(it, keys(it["key"])))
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


def dock_ph(view, th, lock, relay, short=False, model=""):
    """입력칸 안내(#2291, 조각 뿌리 `data-ph`·`short` 면 폰·좁은 창 `data-ph-n`) — 종료됨(지금 줄이 서지 않는다)이면 「n회차는
    HH:MM 에 꺼졌다 — …」(짧은 글 「보내면 이어 띄운다」), 보관 지난 회차를 고른 잠금이면 「n회차는 보관 기간이 지나 이어 띄울 수
    없다」(「보관 기간이 지났다」), 그 밖은 빈 글(페이지 JS 가 지금 줄 종류의 안내를 쓴다). `model` 은 받는 세션 저장 옵션의
    모델 라벨에 조사를 붙인 글(「Sonnet high로」) — 있으면 「보내면 Sonnet high로 이어 띄운다」다(이슈 #20061 결정 13)."""
    if th is None or relay:
        return ""
    if lock == "expired":
        return PH_EXPIRED_N if short else PH_EXPIRED.format(n=int(th["n"]))
    if lock or view is None or view["nl"]["kind"] != "gone":
        return ""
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
        tail = f'<span class="stw">{ui.esc(word)}</span>'
        off = " off" if t.get("seam") == "expired" else ""
        on = t["sid"] == recv
        rows.append(f'<label class="r{off}"><input type="radio" name="tk-sid" value="{ui.esc(t["sid"])}"'
                    f'{" checked" if on else ""}><span class="nm">{nm}</span>{tail}</label>')
    full = (f'<span class="btn ghost" aria-disabled="true">{ui.icon("description")}전체 기록</span>'
            f'<span class="meta">{FULL_LOCKED}</span>')
    return (f'<h3>{SHEET_HEAD}</h3><div class="rs" role="radiogroup">{"".join(rows)}</div>'
            f'<h3>{SHEET_OPEN}</h3><div class="op">{full}</div>')


def render_dock_pieces(conn, view, *, iid, threads, recv, lock, relay, now, keys, subs=()):
    """받는 세션 쪽 바닥 조각(판정 C4) — 머리 칸(`.sc-headx`)·지금 줄 자리(`.sc-mid`)·서브에이전트 줄(`.sc-subx`)·받는 세션
    칩(`.sc-whox`, #2291)·시트 몸통(`.sc-sheetx`)·탭 상태(`.sc-tabx`). 패널 JS 가 각 자리로 옮긴다.

    `view` 는 받는 세션의 `sessionchat.session_view(full=True)` 값(없으면 None), `threads` 는 `build` 의 실, `recv` 는 받는
    세션 sid, `lock` 은 `""`·`"none"`(받을 세션 없음)·`"expired"`(보관 지난 회차를 고름 — 판단 26), `relay` 는 인계 중
    지금 줄 값(`{"n": …}`, Task 9) 또는 None, `keys` 는 `render_items` 와 나눠 쓰는 `_Keys`, `subs` 는 받는 세션의 안 끝난 하위
    작업(`transcript.subagents` — 뿌리의 신호 속성과 한 번 읽어 나눠 쓴다). 아무것도 쓰지 않는다."""
    th = next((t for t in reversed(threads or []) if recv and t.get("sid") == recv), None)
    if view is None or lock in LOCK_NOW:
        head = sessionchat.render_head("", "", keys)
        mid = _keyed(keys("mid"), "div", "sc-mid", _lock_now(lock if lock in LOCK_NOW else "none"))
        sub = sessionchat.render_sub([], keys)
        kind = "gone" if lock == "expired" else ""
    else:
        nl = dict(view["nl"])
        if relay:
            nl = dict(relay, kind="relay")
        owait = sessionchat._owait_html(conn, view.get("pairs") or [], recv, view.get("reg_rows"), now)
        head = sessionchat.render_head("", owait, keys)
        mid = sessionchat.render_mid(
            conn, nl, prow=view.get("prow"), now=now, keys=keys,
            killdata=sessionchat.kill_data(view.get("rows") or [], view.get("chats") or [], nl,
                                           sessionctl.has_gate(recv)),
            late=view.get("late"))
        on = nl["kind"] != "gone"
        sub = sessionchat.render_sub(subs, keys, sl=sessionchat.statusline_of(recv) if on else None, handle=True)
        kind = nl["kind"]
    who = _who_piece(th, keys)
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


def flow_stamp(conn, iid, *, sid, frm, before, session, registry, agents, memo, now=None):
    """흐름 조각 도장(설계 6.6) → `"{받는 세션 상태 머리}|{sha1 16}"`. 같은 도장이면 같은 조각이다 — 기다리는 요청이 0.2초마다
    다시 잰다. 머리는 받는 세션의 등록부 `status`(산 행 없음 `-`, 등록부를 못 읽음 `?`)라 `wait_fragment` 가 busy→idle 을 읽는다.

    재료: 요청 인자 넷 · 받는 세션과 잠금 · 이 이슈 실 sid 들의 등록부 `status`·`status_at` · 있는 기록의 `(mtime_ns, size)`
    (`memo["paths"]`) · 이슈 한 벌 SELECT(대화 행 집계와 상태 요약, `session_ctl` 의 `sid IN (…)`, `perm_ask` 한 번) · 산 실마다
    서브에이전트·멈춤 표식 · 깨우기 일 판 번호 · 받는 세션의 agents `state` · 이력 묶음(`data_version` 이 그대로면 `memo`).
    **아무것도 쓰지 않는다** — `memo` 는 요청 하나의 메모리다. `now` 는 epoch 초(기본 지금)."""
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
            lives.append((t["sid"], transcript.subagent_stamp(p) if p else (), sessionctl.stamp(t["sid"])))
    i = (int(iid),)
    chats = (_one(conn, "SELECT COUNT(*), MAX(updated), MAX(id) FROM issue_session_chat WHERE issue_id=?", i),
             [tuple(r) for r in conn.execute("SELECT state, COUNT(*), SUM(id) FROM issue_session_chat WHERE issue_id=?"
                                             " GROUP BY state ORDER BY state", i)])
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
    parts = ((sid, frm, before, session), (recv, lock), regs, files, chats, ctls, perms, lives, sessionwake.version(),
             str((sessionchat._agent_of(recv, agents) or {}).get("state") or ""), memo["hist"],
             sessionchat.statusline_key(recv) if recv else None)
    return f"{head}|{hashlib.sha1(repr(parts).encode()).hexdigest()[:16]}"


# ── 흐름 조각·탭 상태 ─────────────────────────────────────────────────────

def render_flow(conn, iid, *, sid, frm="", before="", session="", token, agents, registry, reg_err="",
                stamp_in="", can_wait=True, now=None, memo=None):
    """GET /issues/<id>/talk/flow → (코드, HTML 조각). **아무것도 쓰지 않는다**(`commits.discover` 도 안 부른다).

    도장(`flow_stamp`)이 `stamp_in` 과 같으면 (304, ''). 아니면 `talkflow.build` → `.sc-frag` 하나 — 바닥 조각(`render_dock_pieces`)
    과 `.sc-log` 안 흐름 줄(`render_items`)이 열쇠를 나눠 쓴다. `sid` 가 비었거나 이 이슈 실이 아니면 `default_sid` 로 받는다.
    없는 이슈나 이 이슈 실이 아닌 `session` 은 404. 등록부를 못 읽었으면(`registry` None) 흐름 위에 「세션 상태를 못 물어봤다」
    한 줄 — 「상태 모름」이 「멈췄다」로 읽히지 않게(#746 I4). `memo` 는 기다리는 요청이 도장과 함께 쥐는 이슈 한 벌이다.
    인계 중(`relay_of`)이고 받는 세션이 잠금의 옛·새 세대면(`_relay_for`) 지금 줄은 「다음 회차 뜨는 중」, `data-block="relay"`."""
    now = time.time() if now is None else now
    memo = {} if memo is None else memo
    if tracker.get(conn, iid) is None:
        return 404, ""
    ths, recv, lock = _recv(conn, iid, memo, sid, agents, registry, now)
    if session and not any(t["sid8"] == session for t in ths):
        return 404, ""
    st = flow_stamp(conn, iid, sid=sid, frm=frm, before=before, session=session, registry=registry, agents=agents,
                    memo=memo, now=now)
    if stamp_in and stamp_in == st:
        return 304, ""
    relay = relay_of(conn, iid, ths, registry=registry)
    now_relay, lock = _relay_for(relay, ths, recv, lock)
    f = talkflow.build(conn, iid, frm=frm, before=before, session=session, recv=recv, agents=agents, registry=registry,
                       now=now, path_for=_path_fn(memo), relay=relay)
    keys = sessionchat._Keys()
    items = render_items(iid, f, token=token, keys=keys)
    view = f["views"].get(recv) if recv else None
    if registry is None:
        raw = f' title="원문: {ui.esc(reg_err)}"' if reg_err else ""
        items.insert(0, _keyed(keys("alert"), "div", "sc-alert info",
                               f'<div class="h">{ui.icon("priority_high")}{sessionchat.ASK_FAIL[0]}</div>'
                               f'<div class="meta"{raw}>{sessionchat.ASK_FAIL[1]}</div>', ' role="alert"'))
    lock = lock or ("" if view is not None else "none")
    block = {"none": "none", "expired": "gone"}.get(lock) or ("relay" if now_relay else view["nl"]["kind"])
    subs = transcript.subagents(view["path"]) if block not in ("none", "gone") and view.get("path") else []
    dock = render_dock_pieces(conn, view, iid=iid, threads=f["threads"], recv=recv, lock=lock, relay=now_relay, now=now,
                              keys=keys, subs=subs)
    # 잠긴 조각(받을 세션 없음·보관 지남)은 종류만 싣는다. 인계 중의 시작은 잠금을 건 때다
    if lock:
        nl, rows = {"kind": block}, []
    elif now_relay:
        started = transcript._local_epoch(now_relay["lease"]["started"])
        nl, rows = {"kind": block, "at": None if started is None else int(started * 1000)}, view["rows"]
    else:
        nl, rows = view["nl"], view["rows"]
    sig = sessionchat.sig_attrs(nl, rows, subs, now)
    th = next((t for t in reversed(f["threads"] or []) if recv and t.get("sid") == recv), None)
    # ⋮ 메뉴 사실(이슈 #20061) — 받는 세션 저장 옵션은 한 번 읽어 `data-opts` 와 꺼진 세션 안내의 모델에 함께 쓴다
    row = (th or {}).get("row") or {}
    bg = row.get("bg_id") or (recv[:8] if recv else "")
    opts = claude_run.respawn_opts(bg) if recv else None
    has_opts = "" if not recv else "1" if opts is not None else "0"
    mlabel = talkacts.ro(talkacts.label(opts["model"] or "", opts["effort"] or "")) if opts and opts["model"] else ""
    relaunch = (talkacts.relaunch_kind(conn, iid, tracker.get(conn, iid), registry=registry,
                                       now=datetime.datetime.fromtimestamp(now)) if block in ("gone", "none") else "")
    # 이 이슈 실 가운데 등록부에 산 세션이 있나 — 끝난 지난 회차를 받는 세션으로 골라도 메뉴가 「다시 띄우기」를 안 세운다(산 세션은
    # 하나 가드, 서버는 look=live 로 거절한다)
    ilive = int(registry is not None and any(sessionchat._reg_of(registry, t["sid"], t["bg"]) for t in ths))
    ph = dock_ph(view, th, lock, now_relay, model=mlabel)
    ph_n = dock_ph(view, th, lock, now_relay, short=True, model=mlabel)
    chats = (view or {}).get("chats") or []
    sent = max((t for t in (sessionchat._local_dt(c["created"]) for c in chats) if t), default=None)
    since = int(now - sent.timestamp()) if sent else 10 ** 6
    live = int(bool(view and view["live"]))
    asked = int(bool(view["asked"])) if view else int(registry is not None)
    wait = int(bool(can_wait))
    # 내 글 수와 판 표시(이슈 #20071 12절 5) — 서랍 두 칸이 서는지·오가기의 m, 목록을 다시 받을 때(`?v=`). 도장이 같은 표를 이미 센다
    mine = f'data-mine="{talkmine.count(conn, iid)}" data-mine-v="{ui.esc(talkmine.version(conn, iid))}" '
    return 200, (f'<div class="sc-frag" data-stamp="{ui.esc(st)}" data-block="{ui.esc(block)}" data-live="{live}" {mine}'
                 f'data-asked="{asked}" data-wait="{wait}" data-sent="{since}" data-lock="{ui.esc(lock)}" data-ph="{ui.esc(ph)}" data-ph-n="{ui.esc(ph_n)}" '
                 f'data-sid="{ui.esc(recv)}" data-from="{ui.esc((f.get("window") or {}).get("start") or "")}" '
                 f'data-opts="{has_opts}" data-relaunch="{ui.esc(relaunch)}" data-ilive="{ilive}" '
                 f'data-sm="{ui.esc(row.get("model") or "")}" '
                 f'data-se="{ui.esc(row.get("effort") or "")}"{sig}>'
                 f'{dock}<div class="sc-log" role="log" aria-live="off">{"".join(items)}</div></div>')


TOOL_ID_RE = re.compile(r"[A-Za-z0-9_-]{1,80}")    # 도구 호출 id(`toolu_…`) — 그 밖은 기록을 열기 전에 404


def _tool_record(conn, iid, *, sid, tid, agents, registry):
    """도구 호출 하나를 찾을 기록 파일 경로 — 있는 이슈, 꼴이 맞는 `tid`(`TOOL_ID_RE`), 이 이슈 실(`_threads`, 흐름 조각과
    같은 sid→기록 풀이)의 `sid` 이고 기록 자리가 있을 때만. 아니면 None. `talk/tool`·`talk/img` 가 이 한 경계를 쓴다
    (다른 이슈 세션의 기록을 이 이슈 주소로 못 연다). 읽기만 한다."""
    if tracker.get(conn, iid) is None or not isinstance(tid, str) or not TOOL_ID_RE.fullmatch(tid) or not sid:
        return None
    t = next((t for t in _threads(conn, iid, {}, agents, registry, time.time()) if t["sid"] == sid), None)
    return t["path"] if t is not None and t["path"] else None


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
INFO_GO_JS = ("""<script>(function(){var L=location,n=document.querySelector('nav.faces[data-live="1"][data-iid]');"""
              """if(!n||L.hash||/[?&](?!back=)[^=&]+=/.test(L.search))return;"""
              """try{var v=performance.getEntriesByType('navigation')[0];if(v&&v.type!=='navigate')return;}catch(e){}"""
              """try{var r=document.referrer&&new URL(document.referrer),p=L.pathname.replace(/\\/$/,'');"""
              """if(r&&r.origin===L.origin&&(r.pathname===p||r.pathname.indexOf(p+'/')===0))return;}catch(e){}"""
              """L.replace(L.pathname.replace(/\\/$/,'')+'/talk');})();</script>""")


def faces_nav(iid, rows, agents, *, current, tab="", state=False):
    """머리 줄 면 전환 `nav.faces` — 정보(`/issues/<id>`)·대화(`/issues/<id>/talk` + 탭 상태 칸 `.tk-tabslot`). `current` 는
    지금 면(`"info"`·`"talk"`)이고 그 링크에 `aria-current="page"`. `tab` 은 탭 상태 칸에 처음 싣는 조각(`tab_state`),
    `state` 면 정보 면이 30초마다 받는 탭 상태 주소를 `data-state` 로 단다(`web/facetab.js`). 두 글 탭이고 지금 면에 밑줄이다
    (#2291). 상태 낱말은 대화 링크의 `title`·`aria-label`(「대화 — 종료됨」)에만 있고, 보이는 것은 산 상태의 점 하나다 —
    탭 상태 칸이 바뀌면 두 면의 스크립트가 같은 이름으로 고친다."""
    iid = int(iid)
    cur = ' aria-current="page"'
    st = f' data-state="{ui.base()}/issues/{iid}/talk/state"' if state else ""
    name = ui.esc(_tab_label(tab))
    return (f'<nav class="faces" data-iid="{iid}" data-live="{face_live(rows, agents)}"{st} aria-label="이슈 면">'
            f'<a href="{ui.base()}/issues/{iid}{INFO_MARK}"{cur if current == "info" else ""}>정보</a>'
            f'<a href="{ui.base()}/issues/{iid}/talk"{cur if current == "talk" else ""} title="{name}" aria-label="{name}">대화'
            f'<span class="tk-tabslot">{tab}</span></a></nav>' + (INFO_GO_JS if current == "info" else ""))


TALK_GO = "대화 면에서 보내기"


def talk_go(iid, rows, agents):
    """정보 면 작성칸 위·흐름 상세 패널 기록 폼 위의 한 줄 — 「대화 면에서 보내기」(`/issues/<id>/talk`). 이 이슈에 세션 행이
    없으면 빈 글(판단 26 — 대화 면이 「보낼 세션이 없다」로 잠기는 조건과 같다). `data-iid`·`data-live`(`face_live`)는 마킹
    (`web/mark.js`)이 흐름 패널에서 「이 이슈 세션에 보내기」를 낼지 읽는 뿌리다."""
    if not rows:
        return ""
    iid = int(iid)
    return (f'<p class="tk-go" data-iid="{iid}" data-live="{face_live(rows, agents)}">'
            f'<a class="btn sm ghost" href="{ui.base()}/issues/{iid}/talk">{ui.icon("chat")} {TALK_GO}</a></p>')


# ── 페이지 ────────────────────────────────────────────────────────────────

SESSION_CHIP = "세션 {sid8} 만 보는 중"
ALL_FLOW = "전체 흐름"
VIEW_HEAD = "도구 보기"
# 작성 폼 글 칸 안내(옛 이슈 상세 붙박이 줄의 짧은 안내를 옮겼다 — 390 폭에서 긴 안내가 잘렸다, 이슈 #1181)
DOCK_PLACEHOLDER = "세션에 보낼 글"
# 잠긴 입력칸(판단 26) — 보내기 자리의 띄우기 링크 글과 안내
LOCK_FORM = {"none": ("세션 띄우기", "보낼 세션이 없다"), "expired": ("새 회차 띄우기", "새 회차로 시작한다")}


def _views_html():
    """도구 보기 손잡이(판단 4·57, #2291) — 넓은 창은 아이콘만 세 칸(이름은 `title`·`aria-label`, 지금 방식은 `aria-pressed`),
    폰·좁은 창은 지금 방식 아이콘 하나인 단추(「도구 보기: 묶음」, 누르면 다음). 둘 다 그리고 CSS 가 고른다. 고른 값과 기억은
    페이지 JS 몫이다(기본 묶음)."""
    seg = "".join(f'<button type="button" class="btn ghost" data-act="view-set" data-v="{v}" title="{name}" '
                  f'aria-label="{name}" aria-pressed="{"true" if v == VIEWS[0][0] else "false"}">{ui.icon(ic)}</button>'
                  for v, name, ic in VIEWS)
    one = f"{VIEW_HEAD}: {VIEWS[0][1]}"
    return (f'<div class="seg tk-views" role="group" aria-label="{VIEW_HEAD}">{seg}</div>'
            f'<button type="button" class="btn ghost tk-view1" data-act="view" title="{one}" aria-label="{one}">'
            f'{ui.icon(VIEWS[0][2])}</button>')


TL_LABEL = "대화 목록"


def _tl_html(iid):
    """머리 아이콘 줄의 「대화 목록」 단추(이슈 #2348 판 1, 판단 78) — `nav.faces` 뒤·도구 보기 앞. 탭 줄이 아니라 아이콘 줄이다.
    `data-iid` 는 펼침 판이 지금 이슈 행에 `aria-current="page"` 를 다는 기준이다. 열기·닫기·포커스는 `web/talklist.js` 몫."""
    return (f'<button type="button" class="btn ghost tk-tl" data-iid="{iid}" title="{TL_LABEL}" aria-label="{TL_LABEL}" '
            f'aria-haspopup="dialog" aria-expanded="false">{ui.icon("forum")}</button>')


def _tl_panel():
    """펼침 판 틀 — 대화 목록 부품(`talklist.panel`)을 그대로 담는다. 숨은 채로 서고 처음 조각은 열 때 받는다."""
    return (f'<div class="tk-tlp" role="dialog" aria-label="{TL_LABEL}" hidden>'
            f'{talklist.panel("", "", rid="tk-tl")}</div>')


def _zoom_html():
    """흐름 글자 크기 손잡이(설계 7절, 결정 9) — 넓은 창은 머리 줄 [−][100%][+], 1024 미만 창과 폰은 백분율 단추 하나가 그 세
    칸을 머리 줄 아래 뜬 칸으로 연다. 둘 다 그리고 CSS 가 고른다. 지금 크기·기억·잠금은 `web/talkzoom.js` 몫이다(처음 글은
    100%). 아이콘만 있는 두 단추의 이름은 「글자 작게」·「글자 크게」(판단 22)."""
    b = 'type="button" class="btn ghost'
    return (f'<div class="tk-fz" role="group" aria-label="흐름 글자 크기">'
            f'<button {b}" data-fz="down" title="글자 작게" aria-label="글자 작게">{ui.icon("remove")}</button>'
            f'<button {b} tk-fzv" data-fz="reset" title="기본 크기로(100% = 14px)" '
            f'aria-label="글자 크기 100%, 누르면 기본 크기로">100%</button>'
            f'<button {b}" data-fz="up" title="글자 크게" aria-label="글자 크게">{ui.icon("add")}</button></div>'
            f'<button {b} tk-fz1" data-fz="pop" aria-expanded="false" aria-label="흐름 글자 크기 100%, 조정 칸 열기">100%</button>')


# 대화 테마(이슈 2295) — (값, 이름). 첫 값이 기본이고 뿌리에 `data-theme` 을 달지 않는다. 기억 키와 값 목록은 `web/talkzoom.js` 와 같다
THEMES = (("default", "기본"), ("term-dark", "터미널 어두움"), ("term-light", "터미널 밝음"), ("term-teal", "바랜 청록 어두움"),
          ("term-paper", "바랜 미색 밝음"), ("term-phosphor", "녹색 인광"), ("term-amber", "호박색 단말"),
          ("term-hc", "고대비 어두움"), ("term-warm", "따뜻한 어두움"), ("term-cool", "차가운 회청"))
# 테마 → 칠한 칸 pygments 스타일. None 은 칠하지 않는다(한 색 단말 — 토큰이 모두 글자색을 따르고 `.cs` 만 흐린 글자다)
THEME_HL = {"term-dark": "native", "term-light": "default", "term-teal": "solarized-dark", "term-paper": "solarized-light",
            "term-phosphor": None, "term-amber": None, "term-hc": "github-dark", "term-warm": "monokai", "term-cool": "nord"}
THEME_HEAD = "대화 테마"
THEME_KEY = "talk:theme"


WIN_LABEL = "새 창으로 열기"
WIN_TIP = "이 대화만 새 창으로 연다 — 관제소 메뉴 없이, 읽기·보내기는 여기와 같다"


def win_href(iid, session=""):
    """새 창 주소(이슈 #2399) — 같은 대화 면을 셸 없이(접두 없는 콘솔 안 경로, `chrome=0`, 레일·하단 탭·빠른 액션 없음) 그린다. 셸 없는 화면은 `PANEL_JS` 가
    같은 오리진 링크·폼에 `chrome=0` 을 이어 새 창 안에서 움직여도 셸이 돌아오지 않는다. `session` 칩 보기면 그 세션을 잇는다."""
    q = "chrome=0" + (f"&session={session}" if session else "")     # session 은 이 이슈 실의 sid8 로 걸러진 값이다(render_page)
    return f"/issues/{int(iid)}/talk?{q}"                          # 접두는 그리는 자리가 `ui.url` 로 붙인다(주소 칸 그물)


def _win_html(iid, session=""):
    """머리 줄 「새 창으로 열기」 단추(넓은 창) — 링크라 스크립트 없이도 이름 붙은 창(`wd-talk-<id>`, 같은 이슈는 같은 창)으로 열린다.
    스크립트가 살아 있으면 `web/sessionchat.js` 가 크기를 준 따로 창(popup)으로 띄운다. 이미 새 창(셸 없는 화면)이면 그리지 않는다."""
    if not ui.chrome_on():
        return ""
    return (f'<a class="btn ghost tk-win" href="{ui.esc(ui.url(win_href(iid, session)))}" target="wd-talk-{int(iid)}" data-act="newwin" '
            f'title="{WIN_TIP}" aria-label="{WIN_LABEL}">{ui.icon("open_in_new")}</a>')


def _win_item(iid, session=""):
    """좁은 창·폰의 같은 동작 — 머리 줄 칸을 늘리지 않으려 테마 메뉴(글자 크기 뜬 칸과 함께 뜬다) 끝 항목으로 둔다. 넓은 창은
    CSS 가 숨긴다. 셸 없는 화면이면 빈 글."""
    if not ui.chrome_on():
        return ""
    return (f'<hr class="tk-winsep" role="separator">'
            f'<a class="btn ghost tk-win1" role="menuitem" href="{ui.esc(ui.url(win_href(iid, session)))}" target="wd-talk-{int(iid)}" '
            f'data-act="newwin">{ui.icon("open_in_new")}<span>{WIN_LABEL}</span></a>')


def _theme_html(extra=""):
    """테마 손잡이(이슈 2295) — 넓은 창은 머리 줄 `terminal` 단추가 테마 메뉴를 연다. 좁은 창·폰은 단추가 숨고 글자 크기 뜬 칸이 열릴
    때 같은 메뉴가 그 아래에 함께 뜬다(CSS 가 고른다). 체크 표시·고르기·기억은 `web/talkzoom.js` 몫이다(처음 글은 기본에 체크)."""
    items = "".join(f'<button type="button" class="btn ghost" role="menuitemradio" data-th="{v}" '
                    f'aria-checked="{"true" if v == THEMES[0][0] else "false"}">{ui.icon("check")}<span>{name}</span></button>'
                    for v, name in THEMES)
    return (f'<button type="button" class="btn ghost tk-th" data-th="pop" aria-haspopup="menu" aria-expanded="false" '
            f'title="{THEME_HEAD}" aria-label="{THEME_HEAD}: {THEMES[0][1]}">{ui.icon("terminal")}</button>'
            f'<div class="tk-thm" role="menu" aria-label="{THEME_HEAD}">{items}{extra}</div>')


def _theme_boot():
    """첫 그리기 전 테마 선적용 — 뿌리 여는 태그 바로 뒤에 서서 자식이 그려지기 전에 `data-theme` 을 단다(깜빡임 막기). 모르는 값·
    저장소를 못 쓰는 창은 기본 그대로다. 손잡이 상태(체크·이름)는 뒤에 실리는 `talkzoom.js` 가 맞춘다."""
    ok = ",".join(f"'{v}'" for v, _n in THEMES[1:])
    return ("<script>(function(){try{var t=localStorage.getItem('" + THEME_KEY + "');"
            "if([" + ok + "].indexOf(t)>=0)document.getElementById('sessionchat').setAttribute('data-theme',t)}"
            "catch(e){}})()</script>")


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
    """테마의 칸 바탕 다섯 — 셸 CSS 팔레트 덩이에서 읽어 `web/talk.css` 의 섞음(결과 칸·울타리 50%, 더한·뺀 줄 35%)을 푼다."""
    block = ui.CSS.split(f"[data-theme={theme}]{{", 1)[1].split("}", 1)[0]
    tok = {k: "#" + _hex6(v) for k, v in re.findall(r"--([\w-]+):\s*#([0-9a-fA-F]{6}|[0-9a-fA-F]{3})\b", block)}
    rgb = {k: tuple(int(v[i:i + 2], 16) for i in (1, 3, 5)) for k, v in tok.items()}

    def mix(a, b, p):
        return "#" + "".join(f"{round(x * p + y * (1 - p)):02x}" for x, y in zip(rgb[a], rgb[b]))
    return [tok["surface"], tok["surface-2"], mix("surface-2", "surface", .5), mix("add-bg", "surface", .35),
            mix("del-bg", "surface", .35)]


@functools.lru_cache(maxsize=1)
def _theme_hl_css():
    """테마별 칠한 칸 토큰 색(이슈 2295) — 셸 `hl_css` 는 OS 라이트·다크로 pygments default·native 를 고른다. 터미널 테마는 OS 와
    무관하게 바탕이 정해지므로 `THEME_HL` 의 스타일을 그 테마 뿌리 아래 다시 건다. 토큰 글자색은 그 테마 칸 바탕 다섯 위 4.5 가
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
    out = [":where(.sc.talk[data-theme^=term]) .hl :is(" + ",".join(names) + ")"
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
                out.append(f":where(.sc.talk[data-theme={theme}]) {sel}{{{';'.join(decl)}}}")
    return "<style>" + "\n".join(out) + "</style>"


# ── 폰 메신저 꼴(이슈 #2395) — 머리줄 [‹] 제목·부제 [⋮], 작성 줄 [＋] 글 칸 [보내기⇄멈춤] ──────────────────────────────
# 새 조각은 모든 폭에 그리고 CSS(`web/talk.css` 「폰 메신저 꼴」)가 폰에서만 보인다 — 넓은 창은 옛 머리 줄·작성 줄 그대로다.
# 부제·메뉴 글의 갱신은 `web/sessionchat.js` `barSync` 몫이고, 여기서는 처음 글만 쓴다.
BACK_LABEL = "뒤로"
MORE_LABEL = "더 보기"
PLUS_LABEL = "첨부와 도구"     # ＋ 서랍 — ⋮(`MORE_LABEL`)와 이름이 같으면 화면 낭독기가 둘을 못 가른다
MENU_INFO = "이슈 정보"
MENU_FZ = "글자 크기"
MENU_SID = "받는 세션 바꾸기"
# ⋮ 메뉴 이름(이슈 #20061 결정 21) — 「켜기」는 쓰지 않는다
MENU_PIN, MENU_UNPIN = "이슈 고정", "고정 해제"
MENU_MODEL = "모델 바꾸기"
MENU_RELAUNCH = "다시 띄우기"
MENU_FIND = "이 대화에서 찾기"
MENU_VIEWSET = "보기 설정"
MENU_SCREEN = "화면 보내기"     # 서랍 칸도 같은 이름이다(이슈 #20110)
MENU_KILL = "세션 끄기"
# 작성 줄 ＋ 서랍 칸 — (이름, 아이콘). 파일 셋은 `input type=file`, 나머지는 단추·링크다
DRAWER_PIC, DRAWER_CAM, DRAWER_FILE, DRAWER_SID = "사진", "카메라", "파일", "받는 세션"
# 보내기 길게 누르기 메뉴(이슈 #2395 C) — (보내는 때 `when`, 이름, 설명). 서버 계약은 `sessionchat` POST 의 `when`
SEND_WHEN = (("now", "지금 끼워 넣기", "도구 뒤에 읽힌다"), ("after", "끝난 뒤 보내기", "이 턴이 끝나면 넘긴다"),
             ("stop", "멈추고 보내기", "지금 도구가 끝나면 세우고 넘긴다"))
QUICK_LABEL = "빠른 명령과 스킬"


def _round_label(th):
    """받는 세션의 「n회차」 — 실이 없으면 빈 글. 칩(`who_chip`)과 같은 글이다."""
    return f'{int(th["n"])}회차' if th else ""


def _bar_html(iid, title):
    """폰 머리줄 — [‹ 뒤로](이슈 목록, JS 가 같은 출처에서 왔으면 뒤로 가기) · 제목 덩이(누르면 정보 면 — 둘째 줄은
    「상태 · #번호 · 컨텍스트 N%」 부제). 메뉴 `.tk-menu` 를 여는 폰 손잡이는 ＋ 서랍 「메뉴」 칸이다(이슈 #20071 결정 18 — 엄지가
    닿는 자리). 넓은 창은 CSS 가 숨긴다."""
    iid = int(iid)
    return (f'<a class="tk-back" href="{ui.base()}/issues" title="{BACK_LABEL}" aria-label="{BACK_LABEL}">'
            f'{ui.icon("chevron_left")}</a>'
            f'<a class="tk-tt" href="{ui.base()}/issues/{iid}{INFO_MARK}" title="{MENU_INFO}">'
            f'<span class="tk-tt1">{ui.esc(title)}</span>'
            # 점과 부제는 처음 값(불러오는 중 — 흐린 빈 고리)이고 그 뒤는 페이지 JS 의 판정이 쓴다(이슈 #20026)
            f'<span class="tk-subt"><i class="tk-dot mk open" aria-hidden="true"></i>'
            f'<span class="tk-subw"><span class="s1"><b>불러오는 중</b> · #{iid}</span></span></span></a>')


def _menu_html(iid, th, *, token, facts):
    """⋮ 메뉴(이슈 #20061 결정 3·4) — 세 묶음이고 줄마다 아이콘이다.

    1. 이슈와 세션에 하는 일: 이슈 고정(고정이면 「고정 해제」, `menuitemcheckbox`) · 모델 바꾸기(조정 이슈는 없다 — 조정자 호출은
       이슈 값을 안 쓴다) · 다시 띄우기(숨음 — 흐름 조각 `data-relaunch` 를 읽어 JS 가 켠다. 누르면 바로 뒤 숨은 폼
       `POST /sessions/launch` 를 `back=talk` 로 보낸다).
    2. 옮겨 가기와 보기(`.tk-mg2`): 이슈 정보 · 대화 목록 · 이 대화에서 찾기 · 받는 세션 바꾸기(회차가 둘 이상일 때만 — 처음 값은
       `rounds`, 그 뒤는 JS 가 지금 회차로 고친다) · 보기 설정(도구 줄 보기·글자 크기·테마·새 창을 시트 한 장에).
       넓은 창은 이 묶음을 숨기고 끝의 「화면 보내기」(`.tk-mgd`, 이슈 #20110 판단 5)만 세운다 — 폰은 거꾸로 ＋ 서랍 칸이 그 입구라
       이 줄을 숨긴다. 창을 안 싣는 새 창(`chrome=0`)에는 없다.
    3. 끊는 일(`.tk-mg3`, 숨음): 세션 끄기 — 산 세션일 때 JS 가 켠다.

    뿌리 속성은 JS 가 읽는 사실이다 — `facts` 의 고정(`pinned`)·조정(`coord`)·이슈 다음 회차 값(`pm`·`pe`)·발사 설정(`dm`·`de`)·
    회차 수(`rounds`). `data-act` 는 `web/sessionchat.js`·`web/talkmenu.js` 가 받는다. 머리 줄(`<header>`) 밖 뿌리 자식이다(머리
    줄 그물이 손잡이 수를 센다)."""
    import sessionlist      # 함수 안 — sessionlist 는 대화 면 모듈을 함수 안에서 싣는다(순환을 피한다)
    iid = int(iid)
    pinned, rounds = bool(facts["pinned"]), int(facts["rounds"])
    mi = 'type="button" class="tk-mi" role="menuitem"'
    m2 = 'type="button" class="tk-mi tk-mg2" role="menuitem"'
    attrs = (f'data-iid="{iid}" data-pinned="{int(pinned)}" data-coord="{int(bool(facts["coord"]))}" '
             + " ".join(f'data-{k}="{ui.esc(facts[k] or "")}"' for k in ("pm", "pe", "dm", "de"))
             + f' data-rounds="{rounds}"')
    model = ("" if facts["coord"] else
             f'<button {mi} data-act="model">{ui.icon("memory")}<span class="l">{MENU_MODEL}</span>'
             '<span class="dim tk-mv2"><span class="tk-mcur"></span><span class="tk-mnext"></span></span></button>')
    launchf = (f'<form class="tk-launchf" action="{ui.base()}/sessions/launch" method="post" hidden>'
               f'<input type="hidden" name="token" value="{ui.esc(token)}">'
               f'<input type="hidden" name="iid" value="{iid}">'
               f'<input type="hidden" name="back" value="{sessionlist.TALK_BACK}"></form>')
    screen = ('<hr class="tk-mgd" role="separator">'
              f'<button type="button" class="tk-mi tk-mgd" role="menuitem" data-ss-open=".tk-dmore">{ui.icon("photo_camera")}'
              f'<span class="l">{MENU_SCREEN}</span>{"<kbd>p</kbd>" if ui.hotkeys_on() else ""}</button>') if ui.chrome_on() else ""
    return (f'<div class="tk-menu" id="tk-menu" role="menu" aria-label="{MORE_LABEL}" tabindex="-1" {attrs} hidden>'
            f'<button type="button" class="tk-mi" role="menuitemcheckbox" aria-checked="{"true" if pinned else "false"}" '
            f'data-act="pin">{ui.icon("push_pin", fill=pinned)}<span class="l">{MENU_UNPIN if pinned else MENU_PIN}</span></button>'
            + model
            + f'<button {mi} data-act="relaunch" hidden>{ui.icon("play_circle")}<span class="l">{MENU_RELAUNCH}</span>'
              '<span class="dim tk-mround"></span></button>' + launchf
            + '<hr class="tk-mg2" role="separator">'
            + f'<a class="tk-mi tk-mg2" role="menuitem" href="{ui.base()}/issues/{iid}{INFO_MARK}">{ui.icon("info")}'
              f'<span class="l">{MENU_INFO}</span></a>'
            + f'<button {m2} data-act="tl-open">{ui.icon("forum")}<span class="l">{TL_LABEL}</span></button>'
            + f'<button {m2} data-act="find">{ui.icon("find_in_page")}<span class="l">{MENU_FIND}</span></button>'
            + f'<button {m2} data-act="sheet"{"" if rounds >= 2 else " hidden"}>{ui.icon("swap_horiz")}'
              f'<span class="l">{MENU_SID}</span><span class="dim tk-mn">{_round_label(th)}</span></button>'
            + f'<button {m2} data-act="viewset">{ui.icon("tune")}<span class="l">{MENU_VIEWSET}</span>'
              f'<span class="dim tk-mvs">{VIEWS[0][1]} · 100%</span></button>'
            + screen
            + '<hr class="tk-mg3" role="separator" hidden>'
            + f'<button type="button" class="tk-mi risk tk-mg3" role="menuitem" data-act="kill" hidden>{ui.icon("stop_circle")}'
              f'<span class="l">{MENU_KILL}</span></button>'
            + '<div class="tk-mfoot" role="none" hidden></div></div>')


def _dmore_html():
    """데스크톱 머리 줄 ⋮(이슈 #20061) — 폰 ＋ 서랍 「메뉴」 칸(#20071)과 같은 메뉴 `#tk-menu` 를 연다. 글자 크기 손잡이 뒤, 폰
    머리줄 앞."""
    return (f'<button type="button" class="btn ghost tk-dmore" title="{MORE_LABEL}" aria-label="{MORE_LABEL}" '
            f'aria-haspopup="menu" aria-expanded="false" aria-controls="tk-menu">{ui.icon("more_vert")}</button>')


DRAWER_MENU, DRAWER_LIST, DRAWER_LAST, DRAWER_EDIT = "메뉴", "내 글 목록", "마지막 내 글", "순서 바꾸기"
DRAWER_WAKE = "화면 켜 두기"
DRAWER_BAR = "서랍 순서 바꾸기"


def _drawer_tiles(iid, th, off, mine=1):
    """＋ 서랍 칸 열쇠 표(이슈 #20071 12절 23) — 열쇠 → 칸 마크업. 칸마다 `data-d="<열쇠>"` 이고 JS 는 이 표를 다시 적지 않는다
    (`data-d` 로 읽는다). 붙박이 「순서 바꾸기」(`talkdrawer.EDIT`)도 여기서 짓되 그리는 쪽이 늘 끝에 붙인다. 내 글이 없으면
    (`mine == 0`) 「내 글 목록」·「마지막 내 글」은 `hidden` 이다(결정 38)."""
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
        "info": f'<a class="tk-dt" data-d="info" href="{ui.base()}/issues/{iid}{INFO_MARK}">{ui.icon("info")}<span>{MENU_INFO}</span></a>',
        # ⋮ 메뉴의 폰 손잡이(결정 18) — 넓은 창 머리 ⋮(`.tk-dmore`)와 같은 메뉴를 연다
        "menu": btn("menu", ui.icon("more_vert"), DRAWER_MENU, ' aria-haspopup="menu" aria-expanded="false" aria-controls="tk-menu"'),
        "list": btn("list", ui.icon("person_search"), DRAWER_LIST, ' data-act="mine-list"' + gone),
        "last": btn("last", ui.icon("person"), DRAWER_LAST, ' data-act="mine-last"' + gone),
        # 보는 동안 폰 화면이 안 꺼지게(이슈 #20125) — 손가락 폰에서만 `web/talkwake.js` 가 세우고, 지금 실제로 잡혔는지를 덧글과
        # `aria-checked` 에 적는다. `data-dkeep` 은 눌러도 서랍을 닫지 않는 표다(바뀐 것을 그 자리에서 본다)
        "wake": ('<button type="button" class="tk-dt" data-d="wake" data-dkeep role="switch" aria-checked="false" hidden>'
                 f'{ui.icon("bedtime_off")}<span>{DRAWER_WAKE}</span><span class="tk-dn"></span></button>'),
        # 화면 보내기(이슈 #20110 판단 5) — 서랍을 닫고 찍는다. 찍는 동안 ＋ 가 돈다
        "screen": btn("screen", ui.icon("photo_camera"), MENU_SCREEN, ' data-ss-open=".tk-plus"'),
        talkdrawer.EDIT: btn(talkdrawer.EDIT, ui.icon("drag_indicator"), DRAWER_EDIT, ' data-act="drawer-edit"'),
    }


def _drawer_html(iid, th, off, *, saved=(), mine=0):
    """＋ 서랍(작성 줄 바로 아래, 4열 칸) — 칸 열쇠 표(`_drawer_tiles`)에서 사람이 정한 차례(`talk.drawer`, 결정 36·37)로 짓고
    끝에 붙박이 「순서 바꾸기」. 사진·카메라·파일은 `input type=file`(고른 파일은 `input[name=img]` 와 같은 길로 미리보기·크기
    검사·올리기를 탄다), 받는 세션(시트), 글자 크기(뜬 칸), 이슈 정보, 메뉴(⋮ 메뉴), 내 글 목록·마지막 내 글, 화면 켜 두기, 화면 보내기(창을 안
    싣는 새 창 `chrome=0` 에는 없다 — 저장해 둔 자리는 남는다). 잠금이면 파일 셋을 막는다.

    내 글이 없으면(`mine == 0`) 두 내 글 칸은 저장값 자리에 `hidden` 으로 선다(결정 38 — 안 보이고 빈자리 없이 당겨진다). 빼지 않는
    까닭: 첫 글은 새로 읽지 않고 보내니 `web/talkmine.js` 가 조각 뿌리 `data-mine` 을 보고 그 자리에서 다시 세워야 한다.

    `saved` 는 저장값 원본(`talkdrawer.load` — 모르는 열쇠 포함)이고 그릇 `data-order` 에 그대로 싣는다(순서 바꾸기 JS 가 저장할 때
    보존한다). `data-save` 는 저장 주소(사외 길 접두 포함), `data-dflt` 는 기본 차례다."""
    tiles = _drawer_tiles(iid, th, off, mine)
    keys = talkdrawer.order(list(saved), (k for k in talkdrawer.TILES if k != "screen" or ui.chrome_on()))
    raw = ui.esc(json.dumps(list(saved), ensure_ascii=False))
    dflt = ",".join(talkdrawer.TILES)
    return (f'<div class="tk-drawer" id="tk-drawer-{int(iid)}" role="group" aria-label="{PLUS_LABEL}" '
            f'data-order="{raw}" data-save="{ui.base()}/talk/drawer" data-dflt="{dflt}" hidden>'
            + "".join(tiles[k] for k in keys) + tiles[talkdrawer.EDIT] + '</div>')


MINE_NAV = "내 글"


def _mined_html(mine):
    """넓은 창 모델 줄 오른쪽 「내 글 목록」·「마지막 내 글」(이슈 #20071 결정 8) — 서랍 칸과 같은 `data-act` 라 `web/talkmine.js`
    의 뿌리 위임 하나가 받는다. 내 글이 없으면(`mine == 0`) 묶음째 `hidden` 이고 JS 가 조각 뿌리 `data-mine` 을 따라 다시 세운다."""
    hid = "" if mine else " hidden"
    return (f'<div class="tk-mined"{hid}>'
            f'<button type="button" class="btn ghost" data-act="mine-list">{ui.icon("person_search")}<span>{DRAWER_LIST}</span></button>'
            f'<button type="button" class="btn ghost" data-act="mine-last">{ui.icon("person")}<span>{DRAWER_LAST}</span></button></div>')


def _send_when_html():
    """보내기 길게 누르기 메뉴(모든 폭) — 세션이 일하는 중이고 보낼 글·파일이 있을 때만 JS 가 연다. 고른 `when` 을 같은 폼에 싣는다."""
    items = "".join(f'<button type="button" class="tk-lpi" role="menuitem" data-when="{w}"><b>{name}</b>'
                    f'<span>{note}</span></button>' for w, name, note in SEND_WHEN)
    return f'<div class="tk-lp" role="menu" aria-label="보내는 때" hidden>{items}</div>'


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
    return 200, json.dumps({"items": _quick_of(issue) + slashcmds.listing(cwd)}, ensure_ascii=False)


def _form_html(token, iid, recv, lock, who="", th=None, *, saved=(), mine=0):
    """바닥 칸 작성 폼 — 옛 정보 면 패널(`sessionchat.render_panel`, 이슈 #2245 에서 걷음)의 붙박이 폼을 옮겼다(보내기
    POST 는 그대로). 받는 세션은 숨은 칸 `sid`
    (시트가 바꾼다). 글 칸 앞 `.tk-whoslot` 이 받는 세션 칩 자리다(`who` 는 처음 그린 열쇠 줄 `_who_piece`, #2291). 잠금이면
    글 칸·클립을 막고 보내기 자리에 정보 면 띄우기 링크와 안내를 둔다(판단 26). 폰 꼴 조각(#2395) — 칩 뒤 ＋ 단추, 끝에 ＋ 서랍
    (`th` 는 받는 세션 실 — 서랍의 「n회차」, `saved`·`mine` 은 서랍 칸 차례 저장값과 내 글 수 — `_drawer_html`), 보내기 길게
    누르기 메뉴, 「/」 목록 자리(이슈 #20099 부터 모든 이슈 — 받는 세션 스킬을 `talk/slash` 로 받는다)."""
    off = " disabled" if lock in LOCK_FORM else ""
    dis = ' aria-disabled="true"' if off else ""
    if lock in LOCK_FORM:
        label, note = LOCK_FORM[lock]
        send = (f'<a class="btn pri" href="{ui.base()}/issues/{int(iid)}#launch">{ui.icon("play_arrow")} '
                f'<span class="sc-lab">{label}</span></a><span class="meta tk-lock">{note}</span>')
    else:
        send = ('<button type="submit" class="btn pri"'
                + ui.tip("이 세션에 글과 파일(사진·로그·압축)을 보낸다 — 살아 있으면 소켓으로 바로, 멈췄으면 이어 띄운다")
                + f'>{ui.icon("send")} <span class="sc-lab">보내기</span></button>')
    return (f'<form id="sc-form-{int(iid)}" class="sc-form" action="{ui.base()}/issues/{int(iid)}/sessionchat" '
            'method="post" enctype="multipart/form-data">'
            + ui.hidden("token", token) + ui.hidden("sid", recv)
            + f'<span class="tk-whoslot">{who}</span>'
            + f'<button type="button" class="tk-plus" title="{PLUS_LABEL}" aria-label="{PLUS_LABEL}" aria-expanded="false" '
              f'aria-controls="tk-drawer-{int(iid)}">{ui.icon("add")}</button>'
            + f'<textarea name="text" rows="1" maxlength="8000" aria-label="세션에 보낼 글" '
              f'placeholder="{ui.esc(DOCK_PLACEHOLDER)}"{off} data-wd-compose></textarea>'
              '<div class="sc-prev"></div><div class="btns end">'
              f'<label class="btn ghost"{dis}>{ui.icon("attach_file")} '
              f'<span class="sc-lab">파일</span><input type="file" name="img" multiple hidden{off}></label>'
            + send + '</div><div class="sc-err meta" role="status"></div>'
            # `r` 이 가는 칸 셋 가운데 하나(#2345 판단 24·25). 잠긴 칸(disabled)이면 CSS 가 안내 줄을 숨긴다.
            # Ctrl Enter 는 sessionchat.js 가 받아 단축키를 꺼도 먹는다(own_send)
            + ui.compose_hint("보내기", own_send=True)
            + _send_when_html()
            + f'<div class="tk-quick" role="listbox" aria-label="{QUICK_LABEL}" hidden></div>'
            # 서랍 위 안내 줄 그릇(결정 34 — 순서 바꾸기 동안의 안내·저장 실패 경고·알림, 안은 `web/talkdrawer.js` 가 짓는다)
            + '<div class="tk-dhint" role="status"></div>'
            + _drawer_html(iid, th, off, saved=saved, mine=mine) + '</form>')


DEC_GO = "남은 결정 {n}건"
DEC_GO_DONE = " · {m}건 중 {k}건 답함"
DEC_GO_LINK = "결정 카드 펴기"


def _dec_html(iid, n, total=0, done=0):
    """머리 줄 바로 아래의 열린 결정 띠(이슈 #2389 → #2403 판단 28) — 「남은 결정 n건 · m건 중 k건 답함 · 결정 카드 펴기」.
    누르면 바닥 칸 결정 카드를 편다(`#dec` — 대화 화면 스크립트가 가로챈다). 머리 줄에 단추로 끼우면 폰 390 폭에서 제목이 한
    글자로 줄어 띠로 뺐다. 열린 결정이 없으면 빈 글이다. 「m건 중 k건 답함」은 이번 묶음에 답한 것이 있을 때만(카드 머리
    「2 / 5 · 답함 1」과 같은 수). 수는 페이지 GET 때 한 번 센다(흐름 1초 갱신은 이 띠를 다시 그리지 않는다)."""
    if not n:
        return ""
    tail = DEC_GO_DONE.format(m=int(total), k=int(done)) if done else ""
    return (f'<a class="tk-dec" href="#dec" data-dec="" aria-expanded="false" aria-controls="deccard">'
            f'{ui.icon("priority_high")}<span class="tk-decn">{ui.esc(DEC_GO.format(n=int(n)))}'
            f'<span class="tk-decd num">{ui.esc(tail)}</span></span>'
            f'<span class="tk-decgo">{DEC_GO_LINK}{ui.icon("expand_less")}</span></a>')


def _deccard_html(token, issue, drows, *, live, next_iid=None):
    """바닥 칸 결정 카드(`decision_panel.talk_card`) — 세션 낱말은 이 이슈 세션 행에 산 세션이 있나(`face_live`)와 이어 발사
    꼬리표로 정한다. next_iid 는 다 답함 줄의 「다음 결정」(`decisions.next_open_issue`). 열린 결정이 없으면 ''."""
    wait_tag = tracker.WAIT_DECISION_TAG in str(issue.get("tags") or "").split(",")
    return decision_panel.talk_card(token, issue, drows, live=bool(live), wait_tag=wait_tag, next_iid=next_iid)


def _next_iid(conn, iid, drows):
    """열린 결정이 있을 때만 「다음 결정」을 잰다 — 카드가 없으면 쓸 자리가 없다."""
    return decisions.next_open_issue(conn, iid) if any(r["state"] == "open" for r in drows) else None


def render_deccard(token, iid, *, agents):
    """GET /issues/<id>/talk/deccard → (코드, HTML) — 페이지 GET 이 바닥 칸에 그린 결정 카드와 같은 마크업(이슈 #2403 판단 42).
    카드를 펼 때 다시 받아 다른 곳에서 답한 결정을 걸러 낸다. 열린 결정이 없으면 200 빈 글, 없는 이슈는 404. 아무것도 쓰지
    않는다."""
    conn = tracker.connect()
    try:
        issue = tracker.get(conn, int(iid))
        if issue is None:
            return 404, ""
        live = face_live(tracker.sessions_for(conn, int(iid)), agents)
        drows = decision_panel.batch_rows(conn, int(iid))
        nxt = _next_iid(conn, int(iid), drows)
    finally:
        conn.close()
    return 200, _deccard_html(token, issue, drows, live=live, next_iid=nxt)


def _menu_facts(conn, iid, issue):
    """⋮ 메뉴 뿌리 사실(이슈 #20061) — 고정(사슬 구성원 any, 이슈 목록이 보이는 고정과 같은 자), 조정 이슈, 이슈의 다음 회차
    모델·effort, 발사 설정의 모델·effort(목록 밖 값 — effort 「-」(지정 안 함) 등 — 은 빈 값), 회차 수."""
    import sessionlist      # 함수 안 — 순환을 피한다(`_menu_html` 과 같다)
    chain = tracker.chain_of(conn, tracker.chain_root_id(conn, iid))
    d = defaults.load(conn, "launch")
    dm, de = d.get("launch.model") or "", d.get("launch.effort") or ""
    return {"pinned": any(m.get("pinned") for m in chain), "coord": tracker.has_coord_tag(issue.get("tags")),
            "pm": issue.get("launch_model") or "", "pe": issue.get("launch_effort") or "",
            "dm": dm if dm in claude_run.MODELS else "", "de": de if de in claude_run.EFFORT_LEVELS else "",
            "rounds": len(sessionlist.rounds_of(conn, iid))}


def render_page(token, iid, *, session="", agents, registry):
    """GET /issues/<id>/talk → (코드, 페이지). 머리 줄(번호·제목·면 전환·도구 보기 손잡이·흐름 글자 크기) · `?session=` 칩 · 빈 흐름 틀(처음
    조각은 페이지 JS 가 `data-flow` 로 받는다 — `data-frag` 는 전 화면 `ui.FRAG_JS` 가 처음에 받아 갈아 끼우는 이름이다)
    · 올리는 중 말풍선 자리(`.tk-pend`) · 바닥 칸(옛 정보 면 패널의 붙박이를
    옮김) · 받는 세션 시트 자리. 없는 이슈나 이 이슈 실이 아닌 `session` 은 404.

    정보 면 GET 과 같은 자격으로 커밋을 한 번 찾아(`commits.discover`) 흐름 조각이 읽을 메모를 채운다 — 흐름 조각 GET 은
    찾지 않는다."""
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
        rows = memo["rows"]
        live = face_live(rows, agents)
        drows = decision_panel.batch_rows(conn, iid)
        nxt = _next_iid(conn, iid, drows)
        facts = _menu_facts(conn, iid, issue)
        dsaved, nmine = talkdrawer.load(conn), talkmine.count(conn, iid)   # ＋ 서랍 칸 차례·내 글 수(이슈 #20071)
    finally:
        conn.close()
    ndec = sum(1 for r in drows if r["state"] == "open")
    deccard = _deccard_html(token, issue, drows, live=live, next_iid=nxt)
    first = next((t for t in reversed(ths) if recv and t.get("sid") == recv), None)
    found, _note = commits.discover(iid)
    commits.remember(iid, found)
    title = str(issue.get("title") or "")
    faces = faces_nav(iid, rows, agents, current="talk")
    # 폰 머리줄(#2395 — ‹ · 제목 덩이, ⋮ 는 #20071 에 ＋ 서랍 칸으로 갔다)은 같은 머리 줄 끝에 서고 CSS 가 폭에 따라 옛 손잡이와 갈라 보인다. ⋮ 메뉴는 머리 줄 밖
    head = (f'<header class="hd"><span class="tk-id">#{iid}</span><span class="tk-title" title="{ui.esc(title)}">'
            f'{ui.esc(title)}</span>{faces}{_tl_html(iid)}{_win_html(iid, session)}{_views_html()}'
            f'{_theme_html(_win_item(iid, session))}{_zoom_html()}{_dmore_html()}'
            f'{_bar_html(iid, title)}</header>{_menu_html(iid, first, token=token, facts=facts)}')
    quick = _quick_of(issue)
    # 대화 목록 펼침 판. 뿌리(`#sessionchat.talk`)가 자리 기준이다
    tl_panel = _tl_panel()
    tl_js = f"<script>{ui.FILTERBOX_JS}</script><script>{ui.TALKLIST_JS}</script>"
    chip = (f'<div class="tk-chip">{ui.esc(SESSION_CHIP.format(sid8=session))} · '
            f'<a href="{ui.base()}/issues/{iid}/talk">{ALL_FLOW}</a></div>' if session else "")
    dock = ('<div class="sc-dockwrap"><button type="button" class="sc-newc" hidden></button>'
            # 알림 줄(이슈 #20061 — 고정·모델 바꿈과 [되돌리기])은 옛 알림 칸 바로 위다. 둘 다 설 수 있다
            '<div class="tk-noteslot" role="status"></div><div class="sc-noteslot"></div><div class="sc-confirmslot"></div>'
            # 머리 칸 자리(판정 C17) — 조각의 `.sc-headx`(다른 세션 줄)가 여기로 온다. 대화 면에는 패널 머리가 없다
            '<div class="sc-headslot"></div>'
            f'<div class="sc-midslot">{sessionchat._now_html({"kind": "loading"})}</div>'
            # 모델 줄(`.sc-subslot`)과 넓은 창 「내 글 목록」·「마지막 내 글」은 한 줄(이슈 #20071 — 폰은 ＋ 서랍 칸이 같은 일을 한다)
            + f'<div class="tk-subrow"><div class="sc-subslot"></div>{_mined_html(nmine)}</div>'
            + '<button type="button" class="sc-unfold" data-act="unfold" hidden></button>'
            # 결정 카드 자기 칸(이슈 #2403 판단 42) — 질문 카드 칸(`.sc-midslot`)은 조각마다 갈아 끼우니 따로 둔다
            + f'<div class="sc-decslot">{deccard}</div>'
            # 내 글 오가기(이슈 #20071 결정 7·8) — 경고 줄과 오가기 줄 그릇. 오가는 동안 폰은 작성 줄 자리를, 넓은 창은 모델 줄 자리를
            # 빌린다. 줄 안은 `web/talkmine.js` 가 짓는다. 그 앞은 ＋ 서랍 순서 바꾸기 손잡이 줄 그릇(결정 34 — 모드 동안 폰 작성 줄 자리를
            # 빌린다, 안은 `web/talkdrawer.js` 가 짓는다)
            + f'<div class="tk-dbar" role="group" aria-label="{DRAWER_BAR}" hidden></div>'
            + f'<div class="tk-mwarn" role="status" hidden></div><div class="tk-mnav" role="group" aria-label="{MINE_NAV}" hidden></div>'
            + _form_html(token, iid, recv, lock, _who_piece(first, sessionchat._Keys()), th=first,
                         saved=dsaved, mine=nmine)
            + '</div>')
    # 칠한 칸의 토큰 색은 `/code` 와 같은 `hl_css` 그대로(판단 56) — 대화 면 CSS 가 뒤에 와서 바탕·`.cs`·줄 그릇을 덮는다
    # 테마 칠하기는 셸 `hl_css` 뒤(같은 특이도라 순서로 이긴다), 대화 면 CSS 앞. 대화 면 CSS 는 인라인이라 셸 CSS 처럼 글꼴 주소에
    # 경로 접두를 붙인다(`ui.css_with_base` 와 같은 치환). 테마 선적용 한 줄은 뿌리 여는 태그 바로 뒤 — 자식보다 먼저 돈다
    talk_css = ui.TALK_CSS.replace("url(/assets/", f"url({ui.base()}/assets/") if ui.base() else ui.TALK_CSS
    body = (f'{codeview.hl_css()}{_theme_hl_css()}<style>{talk_css}</style>'
            f'<div id="sessionchat" class="sc talk" data-iid="{iid}" data-live="{live}" '
            f'data-flow="{ui.base()}/issues/{iid}/talk/flow" data-session="{ui.esc(session)}" data-lock="{ui.esc(lock)}" '
            # 「/」 빠른 명령(#2395 C2) — 기술지원 이슈만 실린다(빈 목록이면 안 싣는다). 목록 앞에 선다
            + (f'data-quick="{ui.esc(json.dumps(quick, ensure_ascii=False))}" ' if quick else '')
            # 받는 세션 스킬·명령(이슈 #20099) — 모든 이슈. 첫 「/」 에 sid 마다 한 번 받는다
            + f'data-slash="{ui.base()}/issues/{iid}/talk/slash" '
            # 문서는 굴리지 않는다(흐름 상자가 굴린다) — 셸의 당기기 새로고침이 흐름 위로 굴리기를 가로채지 않게 끈다
            + 'data-no-ptr>'
            f'{_theme_boot()}{head}{_dec_html(iid, ndec, len(drows), len(drows) - ndec)}{tl_panel}{chip}<div class="sc-body"></div><div class="tk-pend"></div>{dock}'
            '<div class="tk-sheetslot"><dialog class="tk-sheet" aria-label="받는 세션"></dialog></div>'
            # 모델·보기 설정 시트 그릇(이슈 #20061) — 셸 시트(`esqSheet`)가 없을 때와 데스크톱에서 `web/talkmenu.js` 가 채운다
            '<div class="tk-msheet" role="dialog" aria-modal="false" aria-labelledby="tk-msh-t" hidden></div>'
            # 상태의 첫 낱말이 바뀐 것을 읽어 주는 칸(이슈 #20026) — 알림 영역은 글이 바뀌기 전부터 문서에 있어야 읽힌다
            '<div class="sc-live" role="status"></div>'
            f'<script>{ui.BUSY_JS}</script><script>{ui.SESSIONCHAT_JS}</script><script>{ui.DECSEND_JS}</script><script>{ui.TALKZOOM_JS}</script><script>{ui.TALKMEDIA_JS}</script><script>{ui.DECCARD_JS}</script>'
            # ⋮ 메뉴(이슈 #20061) — 묶을 때 `root.scApi`(SESSIONCHAT_JS)·`talkZoom`(TALKZOOM_JS)을 읽으니 둘 뒤다
            f'<script>{ui.TALKMENU_JS}</script>'
            # 내 글 오가기(이슈 #20071) — `root.scApi` 와 서랍 칸을 읽으니 ⋮ 메뉴 뒤다
            f'<script>{ui.TALKMINE_JS}</script>'
            # ＋ 서랍 순서 바꾸기(이슈 #20071 Task 6) — `root.scApi.composeHold`(오가기와 같은 작성 줄 빌리기)를 쓰니 오가기 뒤다
            f'<script>{ui.TALKDRAWER_JS}</script>'
            # 화면 켜 두기(이슈 #20125)
            f'<script>{ui.TALKWAKE_JS}</script>{tl_js}</div>')
    # 앱 창은 제목줄에 `document.title` 을 늘 보인다 — 제목 전문은 머리 줄 한 곳에 두고 탭 이름은 번호로 가른다(#2291)
    return 200, ui.page(f"#{iid} 대화", body, active="/issues")
