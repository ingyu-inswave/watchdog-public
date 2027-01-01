"""알림함 화면 — 놓친 알림을 되찾고, 왜 안 왔는지를 보여 주고, 게이트를 고친다.

폰 푸시가 1차 전달이고 여기는 **되찾는 자리**다. 그래서 막힌 알림도 숨기지
않는다 — "왜 폰이 안 울렸나"의 답이 화면에 있어야 사람이 설정을 고친다.
"""
import re
import sqlite3
import urllib.parse

import auth
import flow
import next_action as na
import next_view
import notify
import notifshape
import people
import textlinks
import tracker
import ui
from config import OPS_SVC_BASE, upgrade_console_url

# 게이트 사유 → 사람 말. '' 는 통과라 꼬리 낱말을 안 낸다. 막힌 알림은 꼬리 끝에 회색(`--muted`) 낱말로 사유를 말한다 —
# 「왜 폰이 안 울렸나」의 답이다(이슈 #2308 판 3 판단 7, 옛 색 알약은 걷었다). `mute` 는 설정의 받는 방식 「끔」과 같은 낱말이다 —
# 사람이 끈 종류가 막힌 까닭이라 설정에서 고른 말 그대로 보여야 어디를 고칠지 찾는다(이슈 #20044, 옛 「음소거」). `lane` 은 갈래
# 받는 방식 「알림함만」으로 막힌 것이다(이슈 #20415 판 2) — 「끔」과 갈라야 갈래 설정을 고칠지 종류 덮어쓰기를 고칠지 안다.
GATE_LABEL = {"quiet": "조용시간", "mute": "끔",
              "minprio": "중요도 미달", "dedup": "중복",
              "superseded": "완주 알림 대체",
              "notice": "낮 묶음", "burst": "몰림 묶음",
              "backoff": "간격 늘림", "seen": "보는 중",
              "lane": "알림함만", "tool": "알림함만(바깥 도구)", "many": "하루 상한",
              "brief": "알림함만(과부하 설정)"}
# 게이트를 지났는데 못 보낸 알림의 꼬리 낱말(`--danger`) — 보낸 알림(옛 「발송」 알약)에는 아무것도 안 단다.
SEND_FAIL_WORD = "못 보냄"

KIND_LABEL = {"watch_fail": "감시", "watch_ok": "복구", "blocked": "막힘",
              "session_end": "세션 종료", "chain_done": "완주",
              "next_round": "다음 판", "launch_blocked": "발사 차단",
              "plan_ready": "판 짜기", "decision": "결정", "remind": "마감",
              "merge": "머지", "batch": "배치", "push_resume": "push", "merge_resume": "머지재개",
              "decision_resume": "결정재개",
              "cal_soon": "일정", "nightly": "야간", "docs_stale": "문서 낡음",
              "ci": "CI", "dep_unblocked": "선행 해제", "briefing": "브리핑",
              "mail_draft": "초안 체류", "license": "라이선스",
              "ddl_drift": "DDL 사본",
              "hz_advisory": "Hazelcast 권고",
              "spawn": "바로 띄움",
              "coord": "이슈 조정자",
              "pan_check": "판 장부 점검",
              "steward": "이슈 정리자",
              "dispose": "세션이 정한 것",
              "acct_switch": "계정 전환", "limit_wake": "한도 깨우기", "acct_switch_fail": "계정 전환 실패",
              "acct_limit": "계정 한도",
              "perm_ask": "권한 요청", "perm_auto": "권한 자동 승인",
              "team": "팀",
              "team_link": "팀 연결",
              "recheck": "챙길 차례",
              "work_done": "일 끝남",
              "sched_fail": "글 보내기 실패", "voice_fail": "음성 메시지 실패",
              "merge_fail": "머지 실패", "notice_digest": "통지 묶음",
              "said_off": "시킨 말과 다르게",
              "update_done": "업데이트", "update_fail": "업데이트 실패",
              "report_done": "완료 리포트", "report_ask": "확인 요청 리포트",
              "quiet_digest": "밤사이", "other": "기타"}


def _safe_loc(url):
    """302 Location 으로 내보낼 값만 통과시킨다.

    지금 `notification.url` 은 전부 내부 생성값이라 실해가 없지만, 값이
    **DB 를 거쳐** Location 으로 나가는 구조라 한 번이라도 외부 URL 이
    들어오면 그대로 열린 리다이렉트가 된다. `//host` 는 슬래시로 시작해도
    사이트 밖이라 따로 막는다. `/\\host` 도 같은 이유 — 브라우저가 `//host` 로
    정규화한다. 옛 http 관제소 URL 은 판정 전에 `config.upgrade_console_url` 로
    접는다(#732)."""
    url = upgrade_console_url(url)   # 전환 전 알림의 옛 http 관제소 URL(#732)
    if not url:
        return "/notifications"
    if url.startswith("//") or url.startswith("/\\"):
        return "/notifications"
    if url.startswith("/"):
        return url
    if url.startswith(OPS_SVC_BASE.rstrip("/") + "/") or url == OPS_SVC_BASE:
        return url
    return "/notifications"


def _label(kind):
    return KIND_LABEL.get(kind, kind)


# 갈래(이슈 #20415 판 2, 설계서 §5.2) — 알림함도 폰과 같은 관심사 갈래 넷(`notify.LANES`)으로 가른다. 행 머리 아이콘
# (`--muted`, 단추 꼴 없음)이 갈래이고, 꼬리 줄의 종류 이름이 같은 말을 글로 한다(상태 = 색 + 아이콘 + 글). 행의 갈래는
# `notify.recent` 가 `LANE_SQL` 로 낸 `lane` 열이다 — 호출부가 덮은 갈래(`refs` 의 `lane`, 머지 보류 `blocked` 등)까지 같은 답이라
# 「이상」 칩에서 보이는 행과 「이상」 아이콘이 선 행이 늘 같다. 이름은 `notify.LANE_HEAD` 와 같은 말이다(시험이 지킨다).
LANE_ICON = {"ask": ("답 필요", "contact_support"), "alert": ("이상", "warning"),
             "result": ("결과", "check_circle"), "log": ("기록", "history")}


def parse_lane(raw):
    """`?lane=` 값 → 아는 갈래(`notify.LANES`)면 그것, 아니면 빈 글(「모두」)."""
    raw = (raw or "").strip()
    return raw if raw in notify.LANES else ""


def more_kinds():
    """「종류 더」 체크 목록의 종류 — 모든 종류(`notify.KINDS` 순서). 칩이 이제 종류 묶음이 아니라 갈래라 빼는 종류가 없다."""
    return list(notify.KINDS)


def parse_kinds(raw):
    """`?kind=` 값들(반복·쉼표) → 아는 종류만, 순서는 `notify.KINDS`. 옛 즐겨찾기 `?kind=decision` 도 종류 고름 그대로다 —
    판 3 의 칩 묶음 접기는 칩이 갈래가 되며 걷었다(접을 칩 묶음이 없다)."""
    if isinstance(raw, str):
        raw = [raw]
    got = {k for v in (raw or ()) for k in str(v).split(",") if k}
    return tuple(k for k in notify.KINDS if k in got)


# 제목 머리 이모지(판단 8) — **화면에서만** 뗀다. 원장 글과 폰으로 나가는 글은 그대로다. 머리의 그림 글자 덩이와 뒤 공백을
# 걷는다: 이모지·그림 기호 판(U+1F000–1FAFF), 기타 기호·딩뱃(U+2600–27BF), 기타 기술 기호(⏸⏫, U+2300–23FF), 도형(■▶,
# U+25A0–25FF), 기타 기호·화살표(⬆⭐, U+2B00–2BFF)와 모양 고르기(U+FE0E·FE0F)·ZWJ(U+200D)·키캡(U+20E3)·태그(U+E0020–E007F).
# 2026-12 사본 실측 머리 글자: ■ 🧭 🔀 🏁 ⏸ 🔴 ✅ ▶ 🚀 ⛔ 🕒 🗺 🗂 ⏫ — 모두 이 범위다. 「 · # · [ 같은 글 머리는 남는다.
_EMOJI_HEAD = re.compile(
    "^(?:(?:[\u2300-\u23ff\u25a0-\u25ff\u2600-\u27bf\u2b00-\u2bff\ufe0e\ufe0f\u200d\u20e3"
    "\U0001f000-\U0001faff\U000e0020-\U000e007f]|[0-9#*]\ufe0f?\u20e3)+\\s*)+")


def strip_emoji(title):
    """제목 머리의 이모지 덩이와 뒤 공백을 뗀 글. 떼고 나면 빈 글이면 원문 그대로(그림만 있는 제목을 지우지 않는다)."""
    title = title or ""
    m = _EMOJI_HEAD.match(title)
    if not m or m.end() >= len(title):
        return title
    return title[m.end():]


# 한 화면에 그리는 행 수(이슈 #240 E3-18). 스윕 실측 — 200건을 한 번에 그려
# 폰 20,666px 이었다. `?n=` 으로 50씩 늘린다(오프셋이 아니라 **상한**이다 —
# 새 알림이 끼어들어도 "다음 50" 이 같은 행을 두 번 보이거나 건너뛰지 않는다).
PAGE = 50
MAX_N = 1000


def parse_n(raw):
    """`?n=` → 행 상한. 비정수·0 이하는 기본 PAGE, 위는 MAX_N 에서 자른다."""
    try:
        n = int(raw or "")
    except ValueError:
        return PAGE
    return PAGE if n <= 0 else min(n, MAX_N)


# 알림 행 `.nrow` — **이 화면 전용 격자**(이슈 #715 리뷰 2차, 이슈 #2308 판 3).
#
# 왜 격자인가: 상세 줄의 `#N` 을 이슈로 이으려면 그 줄이 앵커 밖이어야 하는데
# (`a.row-main` 안에 넣으면 겹친 앵커가 된다), `.row` 는 `display:flex` 에
# `flex-wrap` 이 없어 형제로 내놓으면 제목과 본문 120자가 **가로로 나란히**
# 서고 제목이 짓눌린다. 다른 화면은 전부 `.row-detail` 을 앵커 **안**에 넣어
# 이 문제가 없다 — 이 모양은 이 화면에만 있으므로 CSS 도 여기만 건다.
#
# 격자는 1열이 갈래 아이콘(두 행에 걸쳐 가운데, `--muted` — 누르는 자리가 아니다), 2열이 내용(제목 행 + 상세 행)이다.
# 옛 오른쪽 상태 알약 열은 걷었다(판단 7) — 상태는 상세 줄의 꼬리 낱말이다. `minmax(0,1fr)` 이라야 긴 본문이 열을 밀어내지
# 않는다. 세로 간격은 0 이다 — `.row` 의 `gap:10px` 을 그대로 두면 제목과 상세 사이가 10px 벌어진다.
#
# **규칙 순서는 계약이다**: 전역 규칙이 먼저, `@media` 가 맨 뒤다. 그래야 이
# 문자열이 `}}</style>` 로 끝나고 `test_row_css_adds_no_layout_rule_outside_
# the_phone_query` 가 "폰 규칙이 전역으로 새지 않았나"를 계속 잴 수 있다
# (리뷰 1차 Important 2 가 정확히 그 누수였다).
#
# 칩 줄은 폭과 무관하게 **감싼다**(판단 17) — 칩이 여섯(모두·갈래 넷·종류 더)이라 폰 390 에서 두 줄이고 잘리는 칩이 없다. 옛 폰 가로 스크롤 한
# 줄(이슈 #240 E3-18, 칩 21~33개)은 칩이 줄어 걷었다. 「종류 더」의 체크 목록은 칩 줄 아래에 뜨는 판이다(칩 줄을 기준으로
# 펼쳐 목록을 밀지 않는다).
#
# 폰 블록(터치 가로 ≤1023px 포함, #760 G1-10)에는 `a.row-main` 아래 넘침 끊기와 체크 목록 줄 44px 만 남는다 — 끊을 대상인
# web/shell.css 의 `a.row-main{margin:-8px 0;padding:8px 0}` 가 `(pointer:coarse)` 블록이라 터치 가로에도 이미 걸려 있다.
_CSS = ('<style>'
        '.row.nrow{display:grid;grid-template-columns:auto minmax(0,1fr);'
        'align-items:start;gap:0 12px}'
        '.row.nrow>.nic{grid-area:1/1/3/2;align-self:center;display:inline-flex;color:var(--muted)}'
        '.row.nrow>.nic .msr{font-size:calc(20px * var(--uz, 1));line-height:1}'
        '.row.nrow>a.row-main{grid-area:1/2}'
        '.row.nrow>.row-detail{grid-area:2/2}'
        '.row-detail .nst{color:var(--muted)}'
        '.row-detail .nst.bad{color:var(--danger);font-weight:600}'
        '.nchips{position:relative;flex-wrap:wrap}'
        '.nchips .chip{display:inline-flex;align-items:center;gap:4px;white-space:nowrap;'
        'background:var(--surface);color:var(--text);border-color:var(--control-border)}'
        '.nchips .chip.on{background:var(--sel-bg);color:var(--text);border-color:var(--accent)}'
        '.nchips .chip .msr{font-size:calc(16px * var(--uz, 1));line-height:1}'
        '.nmore{display:contents}'
        '.nlane-clear{order:2;margin:0 0 0 auto;display:flex}'
        '.nundo{display:flex;align-items:center;justify-content:space-between;gap:12px;padding:8px 8px 8px 16px}'
        '.nundo .btn{flex:none;width:auto;margin:0}'
        '[data-wd-nmore][hidden]{display:none}'
        '.nmore>summary{list-style:none;cursor:pointer}'
        '.nmore>summary::-webkit-details-marker{display:none}'
        '.nmore-list{position:absolute;left:0;right:0;top:100%;z-index:30;margin-top:4px;padding:12px 16px;'
        'background:var(--surface);border:1px solid var(--border);border-radius:8px;'
        'box-shadow:var(--pop-shadow)}'
        '.nmore-list .nmore-g{display:grid;grid-template-columns:repeat(auto-fill,minmax(150px,1fr));gap:4px 12px;'
        'margin:0 0 12px;padding:0;border:0}'
        '.nmore-list label{display:flex;align-items:center;gap:8px;min-height:32px;font-size:calc(14px * var(--uz, 1));margin:0}'
        '.nmore-list input{margin:0;width:auto}'
        '.nmore-list .btns{justify-content:flex-end;gap:8px}'
        '.nmore-list .btn{flex:none;width:auto;padding:0 16px}'
        '@media (max-width:700px),(max-width:1023px) and (pointer:coarse){'
        # web/shell.css 의 a.row-main{...} 중 `margin:-8px 0;padding:8px 0` 은 앵커가
        # **내용 열 전체**일 때를 전제한다 — 여기서는 제목 한 줄뿐이라 아래쪽
        # 8px 이 그대로 상세 줄을 덮어, 행 링크가 `#N` 링크의 탭을 가로챈다.
        # 위쪽만 남겨 행의 윗 여백은 종전대로 누를 수 있게 하고 아래는 끊는다.
        # 행 44px 계약은 web/shell.css 의 `.row:has(>a.row-main)` 가 그대로 잰다(선택자로
        # 인용 — 줄 번호는 ui.py 가 바뀔 때마다 밀린다).
        '.nmore-list label{min-height:44px}'
        '.row.nrow>a.row-main{margin:-8px 0 0;padding:8px 0 0}}'
        '</style>')


def _href(kinds, q="", n=0, lane="", read=""):
    """알림함 주소 — 방금 한꺼번에 읽은 표식 `read`, 줄 상한 `n`, 갈래 `lane`(`lane=` 은 `kind=` 앞), 고른 종류(`kind=a&kind=b`), 거르기 글 `q`. 둘 다 비면
    「모두」. 글의 꼴은 거르기 모듈 `enc` 와 같다(`~` 까지 %XX — `ui.filter_zero`). 화면의 링크는 `data-keepq` 를 함께 달아
    치는 동안 모듈이 글을 고친다(이슈 #20007 판 4)."""
    ps = ([f"n={n}"] if n else []) + ([f"lane={lane}"] if lane else []) + [f"kind={k}" for k in kinds]
    if q:
        ps.append("q=" + urllib.parse.quote(q, safe="").replace("~", "%7E"))
    if read:
        ps.append(f"read={read}")
    return "/notifications" + ("?" + "&".join(ps) if ps else "")


def _chips(kinds, q="", lane="", clear=None):
    """「모두」 + 갈래 넷(`notify.LANES` 차례) + 「종류 더」(이슈 #20415 판 2). 처음 열면 「모두」다(결정 2308.1 답 3 — 모든
    갈래가 섞여 보인다). 켜진 칩은 `check` 아이콘 + `--sel-bg`. 칩에 수를 달지 않는다(판단 9·17). 갈래 칩과 종류 고름은 AND 라
    갈래 칩 주소는 고른 종류를, 「종류 더」 폼은 고른 갈래를 지니고, 둘이 함께 켜질 수 있다. 「모두」는 둘 다 푼다. 칩은 거르기
    글 `q` 와도 AND 라 주소가 그 글을 지닌다. `clear` 는 token 이다 — 갈래를 골랐고 그 갈래에 안 읽은 줄이 있으면 「이 갈래 읽음」이 선다(이슈 #20485 8-2).
    글에서는 「종류 더」 앞이고 CSS `order` 로 줄 끝에 앉는다 — 칩 줄을 `</details></div>` 로 끝나게 두려는 것이다."""
    out = [_chip("모두", _href((), q), not kinds and not lane)]
    for ln in notify.LANES:
        out.append(_chip(LANE_ICON[ln][0], _href(kinds, q, lane=ln), lane == ln))
    if clear:
        out.append(_lane_clear_form(clear, kinds, q, lane))
    out.append(_more_box(kinds, q, lane))
    return f'<div class="chips nchips">{"".join(out)}</div>'


def _lane_clear_form(token, kinds, q, lane):
    """「이 갈래 읽음」(이슈 #20485 8-2) — 고른 갈래의 안 읽은 알림만 「모두 읽음」과 같은 읽음 처리로 바꾼다(알림은 남고 다른 갈래는 그대로다).
    종류 고름과 거르기 글(`q`, 치는 동안 `data-keepq` 칸을 모듈이 고친다)도 함께 지닌다 — 그 고름에 맞는
    안 읽은 줄은 화면의 50줄 밖에 있어도 함께 읽음이 된다."""
    return (f'<form class="nlane-clear" method="post" action="{ui.base()}/notifications/read">'
            f'{ui.hidden("token", token)}{_keep_filter(kinds, q, lane)}'
            f'<button type="submit" class="btn ghost sm"'
            + ui.tip(f"{LANE_ICON[lane][0]} 갈래의 안 읽은 알림을 읽음으로 바꾼다 — 알림은 남고 다른 갈래는 그대로다")
            + f'>{ui.icon("check")} 이 갈래 읽음</button></form>')


def _chip(label, href, on):
    return ui.filter_chip(label, href, on, keepq=True)


def _more_box(kinds, q="", lane=""):
    """「종류 더」 단추 — 누르면 모든 종류의 체크 목록이 뜬다(GET 폼, `?kind=` 반복). 고른 종류는 미리 체크돼 있고, 접힌
    채로도 그 수를 「종류 더 · 3」으로 말한다. 아이콘은 없다 — `filter_list` 는 거르기 칸의 것이다(이슈 #20007 판단 37). 고른
    갈래와 거르기 글은 숨은 칸이 싣는다(갈래와 AND)."""
    sel = set(kinds)
    boxes = "".join(
        f'<label><input type="checkbox" name="kind" value="{ui.esc(k)}"{" checked" if k in sel else ""}>'
        f'{ui.esc(_label(k))}</label>' for k in more_kinds())
    head = f'{ui.icon("check") if kinds else ""}종류 더' + (f" · {len(kinds)}" if kinds else "")
    keep = f'<input type="hidden" name="lane" value="{lane}">' if lane else ""
    return (f'<details class="nmore"><summary class="chip{" on" if kinds else ""}" data-more-n>{head}</summary>'
            f'<form class="nmore-list" method="get" action="{ui.base()}/notifications">{keep}'
            f'<input type="hidden" name="q" value="{ui.esc(q)}" data-keepq>'
            f'<fieldset class="nmore-g" aria-label="더 볼 종류">{boxes}</fieldset>'
            f'<div class="btns"><a class="btn ghost" href="{ui.esc(ui.addr(_href((), q)))}" data-keepq>모두 보기</a>'
            '<button type="submit" class="btn ghost">고른 종류 보기</button></div></form></details>')


def _filter_name(kinds, lane=""):
    """켜진 거르기를 사람 말로 — 갈래 이름과 고른 종류 이름들(「이상 · 막힘」)."""
    kn = "·".join(_label(k) for k in kinds)
    return " · ".join(x for x in (LANE_ICON[lane][0] if lane else "", kn) if x)


def _filter_line(kinds, q="", lane=""):
    """켜진 거르기와 해제 링크 한 줄(#760 G1-9·G1-12). 필터가 걸렸다는 말은 이 줄 하나가 한다(머리 부제는 이슈 #2308 에서
    걷었다) — 칩 줄 바로 앞이라 필터를 말하는 자리와 바꾸는 자리가 붙는다. 「모두」에선 안 그린다."""
    if not kinds and not lane:
        return ""
    return (f'<p class="meta">{ui.esc(_filter_name(kinds, lane))} 알림만 보는 중 · '
            f'<a href="{ui.esc(ui.addr(_href((), q)))}" data-keepq>해제</a></p>')


def _more_link(kinds, n, q="", lane=""):
    """거르는 동안은 거른 결과의 다음 쪽이다(이슈 #20007 판단 40). 친 글과 목록이 안 맞은 동안은 `web/listfind.js` 가 숨긴다."""
    return ('<div class="btns" data-wd-nmore><a class="btn ghost wide" '
            f'href="{ui.esc(ui.addr(_href(kinds, q, n + PAGE, lane)))}" data-keepq>더 보기(다음 {PAGE})</a></div>')


# 본문 미리보기 길이. **후보를 뽑는 자리와 화면에 내는 자리가 같은 글이라야
# 한다** — 전체 본문에서 번호를 뽑아 놓고 잘린 조각에 링크를 걸면, 잘린 자리의
# `#123` 이 `#12` 로 보이면서 엉뚱한 이슈로 간다.
BODY_CHARS = 120

# 자른 끝에 걸린 참조 — `#` 과 그 뒤 숫자를 통째로 걷는다. 컷이 번호 한가운데를
# 지났을 때만 쓴다(아래 `_body_text`).
_CUT_REF_RE = re.compile(r"#\d*$")


def _body_text(r):
    """화면에 낼 본문 조각 — **잘린 끝의 참조는 걷는다**(최종 리뷰 Important).

    컷이 `#1234` 한가운데를 지나면 남는 조각은 `#123` 이다. 그건 못 가는 링크가
    아니라 **다른 실존 이슈로 가는 링크**라, 실존 확인을 통과하고도 엉뚱한 곳을
    연다 — 이 그물이 막는 것 중 제일 나쁜 꼴이다.

    걷는 조건은 **컷이 삼킨 첫 글자가 숫자일 때**다. 그때만 번호가 잘린 것이고,
    온전한 번호 바로 뒤에서 끊긴 조각(`… #45|` 다음이 공백)은 그대로 산다 —
    조건 없이 걷으면 멀쩡한 링크를 매번 하나씩 잃는다.

    `[#90,#92]` 가 `[#90,#9` 로 잘린 꼴도 같은 규칙에 맞는다: 끝의 `#9` 만
    걷히고 앞의 `#90` 은 남아 종전대로 링크된다.

    잘랐으면 끝에 `…` 를 단다(#760 G1-11) — 참조를 걷은 **뒤**다. 안 달면 잘린
    것인지 원문이 그런 것인지 모르고, 잘린 URL 을 그대로 옮기면 틀린 주소다.
    `…` 는 숫자가 아니라 번호 판정(`ui.issue_refs`)에 안 섞인다."""
    body = r["body"] or ""
    if len(body) <= BODY_CHARS:
        return body
    cut = body[:BODY_CHARS]
    if body[BODY_CHARS].isdigit():
        cut = _CUT_REF_RE.sub("", cut)
    return cut.rstrip() + "…"


def _body_html(r):
    """`_body_text` 를 이스케이프하고 맨 URL·실재 경로를 새 창 링크로(이슈 #1638). **잘린 본문의 끝 낱말은 글자로 둔다** —
    컷이 주소 한가운데를 지나면 `…` 까지 주소로 읽혀(`…` 는 주소 글자다) 틀린 곳으로 가고, 잘린 경로는 엉뚱한 폴더가
    실재할 수 있다. 끝 낱말 앞까지만 링크한다."""
    return _linked(_body_text(r), len(r["body"] or "") > BODY_CHARS)


def _linked(text, cut):
    """이스케이프 + 맨 URL·실재 경로 링크. 잘린 글(`cut`)이면 끝 낱말은 글자로 둔다(`_body_html`)."""
    with textlinks.by(None):            # 알림 행에는 보낸 PC 가 없다
        if not cut:
            return textlinks.esc(text)
        i = max(text.rfind(" "), text.rfind("\n"))
        return textlinks.esc(text[:i]) + ui.esc(text[i:]) if i >= 0 else ui.esc(text)


# 폰 알림과 같은 꼴(이슈 #20425, 설계서 `specs/2026-12-14-push-redesign-20415-design.md` §5.2) — 원장 행의 제목·본문은 호출부가
# 준 그대로고, 화면에 그릴 때 발송 직전과 같은 손질(`notify.shape_note`)을 한 번 더 부른다. 원장에 없는 `about`·`gist` 칸은
# 다시 못 지으니, 그 칸을 따로 준 호출부의 행은 제목·본문에서 지은 꼴이다(꼴은 같고 말이 폰 글과 조금 다를 수 있다).
# 손질이 안 닿는 행(계정 종류 `notify.ACCT_KINDS`, 손질 실패)은 종전대로 머리 이모지만 뗀 제목과 본문 120자다.
_CUT_GIST_REF = re.compile(r"#\d*…$")


def _title_ref(title):
    """제목 첫 이슈 `#N` → N, 없으면 None — 발송 손질(`notify.shape_note`)과 같은 규칙(`notifshape.issue_ref`)."""
    m = notifshape.issue_ref(title or "")
    return int(m.group(1)) if m else None


def shaped(r, titles=None):
    """원장 행 → `(제목, 요지, 갈래 머리 말)` — 폰 알림의 제목 한 줄과 본문 첫 줄(`notifshape.shape`). 손질이 안 닿으면 None.
    `titles` 는 실존 이슈의 `{번호: 제목}` — 번호는 행의 `issue_id`(실존할 때만), 없으면 제목 첫 `#N`(`_title_ref`)이다."""
    titles = titles or {}
    ln = r.get("lane") or notify.lane_of(r["kind"], prio=int(r.get("prio") or 3), url=r.get("url") or "")
    # 행의 이슈가 지워졌으면(`titles` 에 없다) 번호 칸 없이 손질한다 — 제목 없는 `#N` 대신 원장 제목이 대상이 된다
    own = int(r["issue_id"]) if r.get("issue_id") and int(r["issue_id"]) in titles else None
    iid = own or _title_ref(r["title"])
    note = {"kind": r["kind"], "title": r["title"] or "", "body": r.get("body") or "", "url": r.get("url") or "",
            "lane": ln, "issue_id": own}
    out = notify.shape_note(note, issue_title=titles.get(iid) or "" if iid else "")
    if not out.get("shaped"):
        return None
    lines = out["body"].split("\n")
    if r["kind"] in notifshape.OWN_SHAPE:            # 첫 줄(종류와 이슈 번호)은 상세 줄이 이미 말한다. 갈래 머리도 없다
        return out["title"], " ".join(lines[1:]), ""
    gist = lines[0] if len(lines) > 1 else ""        # 마지막 줄은 늘 「→ 갈 곳」이다 — 행이 링크라 화면엔 안 싣는다
    return out["title"], gist, notify.LANE_HEAD.get(ln, "")


def shown_title(r, titles=None, *, grouped=False):
    """행 제목 줄 글 — 거르기 칸(`data-title`·`_find`)이 보는 글도 이것이다. 이슈 묶음 안(`grouped`)에서는 `#N 이슈 제목` 을
    묶음 머리에 맡기고 `<갈래 머리 말> · <요지>` 로 선다(요지가 없으면 폰 제목 그대로)."""
    sh = shaped(r, titles)
    if sh is None:
        return strip_emoji(r["title"])
    title, gist, head = sh
    return f"{head}{notifshape.HEAD_SEP}{gist}" if grouped and gist and head else title


def _gist_html(gist, known):
    """요지 한 줄 → 상세 줄 조각. 잘린 요지(`…` 끝)는 끝 낱말을 글자로 두고, 잘려 남은 `#12…` 은 걷는다 — 다른 실존 이슈로
    가는 링크가 된다(`_body_text` 와 같은 까닭)."""
    cut = gist.endswith("…")
    if cut:
        gist = _CUT_GIST_REF.sub("…", gist)
    return ui.link_refs(_linked(gist, cut), known)


def known_refs(conn, rows):
    return set(issue_meta(conn, rows))


def issue_meta(conn, rows):
    """행들이 가리키는 이슈 중 **실존하는 것만**(이슈 #715).

    후보는 두 갈래다. 1차는 `notification.issue_id` 컬럼 — 결정·머지·발사 차단
    알림이 이 칸을 채운다. 보조는 본문 자유 텍스트의 `#N` 이다. 제목에도 번호가
    자주 박히지만 제목은 행 링크 안이라 앵커를 겹쳐 넣을 수 없어, 그 번호는
    상세 줄의 이슈 링크(`_issue_link`)가 대신 연다.

    쿼리는 **화면 한 장에 한 번**이다(행마다 부르면 목록이 길수록 N+1). 조회가
    실패해도 화면은 살린다 — 못 물어봤으면 아무것도 링크하지 않는다.

    반환은 `{iid: {"title", "end_kind"}}`(`tracker.issue_meta_map`) — 실존 번호 집합(`known_refs`)과 이슈별 묶음
    머리의 제목(이슈 #1327 2라운드)이 같은 한 번의 조회를 나눠 쓴다."""
    ids = set()
    for r in rows:
        if r.get("issue_id"):
            ids.add(int(r["issue_id"]))
        ids |= ui.issue_refs(_body_text(r))
        ref = _title_ref(r["title"])      # 꼴 손질의 이슈 제목(`shaped`) — 행 제목 첫 `#N`
        if ref:
            ids.add(ref)
    if not ids:
        return {}
    try:
        return dict(tracker.issue_meta_map(conn, ids))
    except Exception:  # noqa: BLE001 — 링크 하나 때문에 알림함을 죽이지 않는다
        return {}


def _issue_link(iid, known):
    """상세 줄에 서는 이슈 링크(`· #12`). 실존하는 번호에만 선다.

    **`a.pill` 로 두지 마라.** `.row-detail` 안에서는 web/shell.css 의
    `.row-detail a{padding:4px 0}` 가 같은 특이도(0,1,1)에 뒤 순서라 알약
    패딩을 덮어, 테두리만 남은 납작한 알약이 된다. 맨 링크가 이 줄의 제
    모양이고, 폰 탭 영역은 web/shell.css 의
    `.row-detail a{display:inline-block;padding:6px 3px;margin:-4px -3px}` 이
    이미 키운다(선택자로 인용 — 줄 번호는 ui.py 가 바뀔 때마다 밀린다)."""
    if not iid or int(iid) not in known:
        return ""
    iid = int(iid)
    return f' · <a href="{ui.base()}/issues/{iid}?back=/notifications">#{iid}</a>'


def status_word(r):
    """꼬리 줄 상태 낱말(판단 7) — 폰이 안 울린 까닭만 말한다. 보낸 알림은 빈 글이다(옛 초록 「발송」 알약은 걷었다).

    - 게이트에 막힌 알림(`gate`): 그 사유를 회색(`--muted`) 낱말로 — 「알림함만」(받는 방식 알림함만)·「낮 묶음」(받는 방식 낮 묶음, 묶음 시각에 건수로
      한 번 알린다)·「중복」(같은 사건을 이미 알렸다)·「끔」(받는 방식을 끔으로 둔 종류)과 조용시간·중요도 미달·몰림 묶음·간격 늘림·완주 알림 대체.
    - 게이트를 지났는데 못 보낸 알림(`sent=0`): 「못 보냄」(`--danger`). 사유(`send_error`)는 화면 머리 경고 띠
      (`notify.sink_health`)가 말한다."""
    gate = r.get("gate") or ""
    if gate:
        return f'<span class="nst">{ui.esc(GATE_LABEL.get(gate, gate))}</span>'
    if r.get("sent"):
        return ""
    return f'<span class="nst bad">{SEND_FAIL_WORD}</span>'


def _row(r, known=frozenset(), *, grouped=False, titles=None):
    """갈래 아이콘 왼쪽(두 줄에 걸쳐), 제목 위, 상세 줄 아래(이슈 #2308 판 3 — 판단 7·8). 갈래는 `recent` 가 실은 `lane` 열이고
    (이슈 #20415 판 2), 그 열이 없는 행만 `notify.lane_of` 로 낸다.

    상세 줄이 `a.row-main` **밖**에 산다. 본문의 `#N` 과
    이슈 링크가 앵커인데 행 링크 안에 넣으면 겹친 앵커가 되어 브라우저가 바깥
    링크를 거기서 끊기 때문이다. 그러니 행 전체를 `<a>` 로 감싸던 모양으로
    되돌리지 마라.

    **그 형제 배치를 세우는 것이 `.nrow` 격자다**(`_CSS`). 이 저장소의
    다른 화면은 전부 `.row-detail` 을 앵커 안에 넣으므로(`codeview.py:902`)
    형제 모양을 받아 주는 공용 CSS 가 **없다** — 클래스를 빼면 `.row` 의
    `display:flex` 가 제목과 본문 120자를 가로로 나란히 세운다(리뷰 2차).

    제목·요지는 폰 알림과 같은 꼴이다(`shaped`, 이슈 #20425) — 제목 `<갈래 머리 말> · <무엇이·어디서>`, 상세 줄 끝이 요지다.
    손질이 안 닿는 행만 머리 이모지를 뗀 제목과 본문 120자다(`strip_emoji` — 화면에서만). 상세 줄의 내용은 한 줄이다:
    `시각 · 종류 · 상태 낱말 · #N · 요지`(요지가 종류 낱말로 시작하면 종류 낱말은 뺀다). 요지에 제 줄을 주지 마라
    (리뷰 1차 Important 2). 이슈별 묶음 안(`grouped`)에서는 `#N` 을 빼고 요지를 제목 줄로 올린다 — 묶음 머리가 이미 그 이슈다.

    거르기 칸이 보는 재료(`data-title`·`data-wd-name`, 이슈 #20007 판 4)는 묶음 밖 행에만 단다 — 묶음은 통째로 한 줄이다."""
    ln = r.get("lane") or notify.lane_of(r["kind"], prio=int(r.get("prio") or 3), url=r.get("url") or "")
    name, icon = LANE_ICON.get(ln, LANE_ICON["alert"])
    mark_of = f"갈래: {name}"
    if r["kind"] in notifshape.OWN_SHAPE:       # 답 필요 갈래의 설정으로 울리지만 답할 것은 아니다(이슈 #20836) — 종류 이름과 뒤집기 아이콘을 쓴다
        mark_of, icon = _label(r["kind"]), "undo"
    r = dict(r, lane=ln)
    sh = shaped(r, titles)
    title = ui.esc(shown_title(r, titles, grouped=grouped))
    find, mark = ("", "") if grouped else (f' data-title="{title}"', " data-wd-name")
    unread = "" if r.get("is_read") else " unread"
    if sh is None:
        body = ui.link_refs(_body_html(r), known)   # 링크 먼저 — URL 안 `#` 을 이슈 번호로 안 읽는다(#1638)
        label = _label(r["kind"])
    else:
        gist = sh[1]
        body = "" if grouped and sh[2] else _gist_html(gist, known)     # 묶음 안은 요지가 제목 줄에 섰다(제 꼴인 종류만 빼고)
        label = _label(r["kind"])
        if gist.startswith(label):                          # 요지 머리가 같은 말이면(「세션 종료 — …」) 종류 낱말을 겹쳐 세우지 않는다
            label = ""
    st = status_word(r)
    return (f'<div class="row nrow{unread}" id="n{r["id"]}" data-lane="{ln}"{find}>'
            f'<span class="nic" title="{ui.esc(mark_of)}">{ui.icon(icon)}</span>'
            f'<a class="row-main" href="{ui.base()}/notifications/read?id={r["id"]}">'
            f'<div class="row-name"{mark}>{title}{_fold_badge(r)}</div></a>'
            f'<div class="row-detail">{ui.ts(r["at"])}'
            f'{" · " + ui.esc(label) if label else ""}'
            f'{" · " + st if st else ""}'
            f'{"" if grouped else _issue_link(r.get("issue_id"), known)}'
            f'{" · " + body if body else ""}</div></div>')


def _fold_badge(r):
    """접힌 줄의 횟수 배지(이슈 #1321) — 같은 날 같은 제목이 몇 번 왔나. 한 번이면 안 단다. 시각은 가장 최근
    것이고, 누르면 접힌 행이 모두 읽힌다(`handle_read`)."""
    n = r.get("fold_n") or 1
    if n < 2:
        return ""
    return f' <span class="badge" title="오늘 같은 알림 {n}번">×{n}</span>'


# 이슈별 묶음(이슈 #1327 2라운드, 시안 `specs/2026-10-27-next-action-mockups/decisions.md` 「2라운드로 넘길 말」).
#
# 화면마다 가장 잦은 다음 행동이 「알림 누르기」였다 — 알림 하나하나가 아니라 **그 이슈에서 지금 할 일**을 찾으러 온다.
# 그래서 같은 이슈의 알림을 한 묶음으로 모으고, 묶음 머리에 할 일 화면(옛 「지금」) 다음 할 일 카드와 **같은 판정**(`next_action.decide`)
# 과 같은 행(`next_view.row_html`)을 세운다. 머리 동작은 알림 내용이 아니라 **지금 상태**로 정한다 — 알림이 말하던 일이
# 이미 끝났으면(사본: 오늘 세션 종료 알림 대부분이 닫힌 이슈) 그 묶음은 흐린 한 줄로 접힌다.
#
# 묶는 열쇠는 `notification.issue_id` 칸뿐이다. 본문의 `#N` 은 묶지 않는다 — 배치 머지 실패처럼 여러 이슈를 말하는 알림이
# 한 이슈에 끌려가면 안 된다. 칸이 빈 알림과 지워진 이슈의 알림은 종전 행 그대로 제자리에 선다. 묶음의 자리는 그 이슈의
# 가장 새 알림 자리다(목록의 새것 먼저 순서를 지킨다).
#
# 묶음 머리 행은 옛 「지금」 카드와 같던 `.nx` 꼴이라 단추·폰 꼴 CSS 를 그대로 받는다. `next.js` 는 싣지 않는다 — 「봤음」·
# 재시도는 보통 폼으로 가서 `back=notif`(`flow.NOTIF_BACK`)로 이 화면에 돌아오고, 그때 묶음이 새 상태로 다시 그려진다.

def next_by_issue(conn):
    """이슈 → 다음 할 일 — `{"next": {iid: decide 결과}, "sess"}`. 할 일 화면(옛 「지금」 카드)과 같은 재료(`next_action.collect`)를
    한 번 모은다. 모으다 실패하면 None — 알림함은 묶음 머리 없이도 산다."""
    try:
        facts = na.collect(conn, **next_view.flow_viewer())
    except Exception:  # noqa: BLE001 — 머리 동작 하나 때문에 알림함을 죽이지 않는다
        return None
    out = {}
    for iid, hs in facts["hits"].items():
        d = na.decide(hs)
        if d is not None:
            d["iid"] = iid
            out[int(iid)] = d
    return {"next": out, "sess": facts["sess"]}


def grouped(rows, known):
    """행 → 화면 조각 순서 — `("one", 행)` 또는 `("grp", iid, [행…])`. 묶음은 그 이슈의 가장 새 알림 자리에 선다."""
    out, at = [], {}
    for r in rows:
        iid = int(r["issue_id"]) if r.get("issue_id") else None
        if iid is None or iid not in known:
            out.append(("one", r))
        elif iid in at:
            out[at[iid]][2].append(r)
        else:
            at[iid] = len(out)
            out.append(("grp", iid, [r]))
    return out


def _count_text(rows):
    unread = sum(1 for r in rows if not r.get("is_read"))
    return f"알림 {len(rows)}건" + (f" · 안 읽음 {unread}" if unread else "")


def _group(iid, rows, nx, titles, known, *, token, recv=None, itt=None):
    """이슈 하나의 묶음. 할 일이 있으면 머리 행(옛 「지금」 행과 같던 그림·동작) 아래 알림들, 없으면 흐린 한 줄로 접는다.
    받은 요청(`recv` — `flow.received`)은 접지 않고 「받은 요청 · <보낸 사람>」 머리를 세운다(이슈 #20110 판단 49). 세션 상태와 상관없다.
    세션 상태를 모르거나 판정을 못 읽었으면 「없다」고 단정하지 않는다 — 접지 않고 흐린 머리에 그 사정을 적는다.
    거르기 칸은 묶음 뿌리의 번호·이슈 제목을 보고 머리 이름을 칠한다(이슈 #20007 판 4)."""
    find = f' data-ids="{iid}" data-title="{ui.esc(titles.get(iid) or "")}"'
    title = f"#{iid} {titles.get(iid) or ''}".rstrip()
    href = f"/issues/{iid}?back=/notifications"
    items = "".join(_row(r, known, grouped=True, titles=itt) for r in rows)
    count = ui.esc(_count_text(rows))
    d = nx["next"].get(iid) if nx else None
    if d is not None:
        # j/k 한 걸음은 묶음 하나다(묶음 뿌리가 `[data-rows] > *`) — 머리 행이 제 걸음(`data-nav-item`)을 또 가지면
        # 같은 묶음에서 두 번 선다. 칠할 이름 표지도 여기서 단다 — 옛 「지금」 화면의 같은 행은 글자 그대로 뒀다.
        head = (next_view.row_html(d, token=token, back=flow.NOTIF_BACK)
                .replace(" data-nav-item", "", 1).replace('<a class="nx-t"', '<a class="nx-t" data-wd-name', 1))
        return (f'<div class="nx ngrp" data-iid="{iid}" data-kind="{d["kind"]}"{find}>{head}'
                f'<p class="ngrp-n meta">{count}</p>{items}</div>')
    if iid in (recv or {}):
        return (f'<div class="nx ngrp recv" data-iid="{iid}" data-kind="recv"{find}><div class="ngrp-s">'
                f'<a class="nx-t" data-wd-name href="{ui.addr(href)}">{ui.esc(title)}</a>'
                f'<span class="meta"><b>{flow.RECV_WORD}</b> · {ui.esc(recv[iid])} · {ui.ts(rows[0]["at"])} · {count}</span></div>{items}</div>')
    if nx is None:
        why = "지금 할 일을 읽지 못했다"
    elif nx["sess"] != "ok":
        why = "지금 할 일 확인 중 — 세션 상태를 모으는 중"
    else:
        why = None
    if why:
        return (f'<div class="nx ngrp none" data-iid="{iid}"{find}><div class="ngrp-s">'
                f'<a class="nx-t" data-wd-name href="{ui.addr(href)}">{ui.esc(title)}</a>'
                f'<span class="meta">{ui.esc(why)} · {count}</span></div>{items}</div>')
    # 접힌 묶음도 제목은 이슈로 가는 링크다 — j/k 가 접힌 묶음에서 숨은 알림 행 링크를 집지 않게 summary 안에 둔다.
    return (f'<details class="nx ngrp none" data-iid="{iid}"{find}><summary class="ngrp-s">'
            f'<a class="nx-t" data-wd-name href="{ui.addr(href)}">{ui.esc(title)}</a>'
            f'<span class="meta">지금 할 일 없음 · {count}</span></summary>{items}</details>')


def _list_html(rows, known, nx, titles, *, token, recv=None, itt=None):
    """`titles` 는 묶음 머리의 이슈 제목, `itt` 는 행 꼴 손질이 쓸 이슈 제목(`_issue_titles` — 행 제목 `#N` 까지)이다."""
    return "".join(_row(p[1], known, titles=itt) if p[0] == "one"
                   else _group(p[1], p[2], nx, titles, known, token=token, recv=recv, itt=itt)
                   for p in grouped(rows, known))


def _issue_titles(meta):
    """`issue_meta` 결과 → `{이슈 번호: 제목}` — 행 꼴 손질(`shaped`)이 쓴다."""
    return {int(i): (m or {}).get("title") or "" for i, m in meta.items()}


def _titles(rows, meta):
    """묶일 이슈(`issue_id` 칸이 실존 이슈인 행)의 제목 — 묶을 것이 없으면 빈 dict."""
    return {int(r["issue_id"]): (meta[int(r["issue_id"])] or {}).get("title") or ""
            for r in rows if r.get("issue_id") and int(r["issue_id"]) in meta}


EMPTY_ALL = "알림이 없다 — 30일이 지난 알림은 지워진다"
EMPTY_FILTER = "고른 갈래에 알림이 없다 — 「모두」를 누르면 모든 갈래를 본다"
LOAD_FAIL = "알림을 읽지 못했다"


def _load_fail(kinds, err, q="", lane=""):
    """적재 실패 한 줄(이슈 #2308 판 3, 구현자 몫 「알림 적재 실패」) — 칩 줄은 살리고(어디를 보던 중인지 남는다) 목록
    자리에 사유 한 줄과 다시 읽을 길을 둔다. 설정 폼은 설정도 못 읽었으니 안 그린다. 거르기 칸도 안 그린다(거를 목록이
    없다) — 글은 주소와 링크가 지닌다."""
    why = str(err) or err.__class__.__name__
    return ui.page("알림", "".join([
        _CSS, _filter_line(kinds, q, lane), _chips(kinds, q, lane),
        f'<p class="meta nfail" role="alert">{ui.icon("warning")} {LOAD_FAIL} — {ui.esc(why)} · '
        f'<a href="{ui.esc(ui.addr(_href(kinds, q, lane=lane)))}" data-keepq>다시 읽기</a></p>']), active="/notifications")


def _find(conn, rows, q):
    """거르기 글에 맞는 행과 그 묶음 수(이슈 #20007 판 4, 판단 45). 이슈 묶음에 드는 행은 이슈 번호·제목으로, 묶음 밖 행은 화면에
    보이는 첫 줄(폰과 같은 꼴의 제목, `shown_title`)로 맞춘다 — 본문은 검색 창 몫이다. 규칙은 `tracker.filter_match` 한 벌이라 화면 맞춤
    (web/filterbox.js `match`)과 같은 답이다."""
    meta = tracker.issue_meta_map(conn, {int(r["issue_id"]) for r in rows if r.get("issue_id")}
                                  | {i for i in (_title_ref(r["title"]) for r in rows) if i})
    itt = _issue_titles(meta)

    def hit(r):
        iid = int(r["issue_id"]) if r.get("issue_id") else None
        if iid in meta:
            return tracker.filter_match(q, meta[iid]["title"], (iid,))
        return tracker.filter_match(q, shown_title(r, itt))     # 화면 제목 줄과 같은 글(`_row` 의 `data-title`)

    rows = [r for r in rows if hit(r)]
    return rows, len(grouped(rows, meta))


def _list_inner(conn, token, kinds, n, q, me, lane="", hits=None):
    """목록 뿌리(`[data-wd-nlist]`)의 안쪽 — 거르기 칸이 통째로 갈아 끼우는 조각이다. 맨 앞 표지는 이 목록을 거른 글(`data-q`)과
    그 글로 센 묶음 수(글이 없으면 빈 글, `talklist._total` 과 같은 꼴)다. DB 예외는 그대로 올린다."""
    total = ""
    if q:
        rows, total = hits or _found(conn, kinds, q, me, lane)
    else:
        # n+1 로 읽어 "더 있나" 를 안다 — COUNT 를 한 번 더 도는 것보다 싸다.
        # 같은 날 같은 제목은 한 줄로 접는다(이슈 #1321) — 목록과 미확인 수가 같은 줄 단위다.
        rows = notify.recent(conn, kind=kinds, lanes=(lane,) if lane else (), limit=n + 1, user=me, fold=True)
    unread = _unread_of(rows) if q else 0
    more = len(rows) > n
    rows = rows[:n]
    out = [f'<i hidden data-wd-total="{total}" data-q="{ui.esc(q)}"></i>']
    if rows:
        # 이슈 참조 확인은 **conn 을 쥔 채 한 번**(이슈 #715) — 화면에 그릴 행만 본다.
        meta = issue_meta(conn, rows)
        # 묶음 머리(이슈 #1327 2라운드) — 묶을 이슈가 있을 때만 판정을 모은다(세션 목록·대화 기록을 읽는 일이다).
        titles = _titles(rows, meta)
        nx = next_by_issue(conn) if titles else None
        # 알림 행은 .rows 밖에 서서 j/k 모집단에 못 들었다 — 자식 하나하나가 행인
        # 목록 표식으로 감싼다(이슈 #780 3k). display:contents 라 배치는 그대로다.
        # 이슈별 묶음은 j/k 한 걸음이 묶음 하나다 — 묶음 뿌리가 `[data-rows] > *` 로 행이 된다.
        out.append('<div data-rows style="display:contents">'
                   + _list_html(rows, set(meta), nx, titles, token=token, recv=flow.received(conn) if titles else None,
                                itt=_issue_titles(meta))
                   + '</div>')
        if more:
            out.append(_more_link(kinds, n, q, lane))
    elif not q:
        # 빈 상태 한 줄 — 무엇을 보던 중이고 무엇을 하면 되는지(구현자 몫).
        out.append(ui.empty(EMPTY_FILTER if kinds or lane else EMPTY_ALL))
    out.append(ui.filter_zero("알림이", "" if rows else q))
    if q:
        out.append(f'<i hidden data-wd-unread="{unread}"></i>')       # 「모두 읽음」의 대상 수 — 상한에 잘린 줄까지 든다(이슈 #20680)
    return "".join(out)


def render_list_fragment(token, *, kind="", lane="", n=PAGE, q=""):
    """`/notifications?frag=list` — 거르기 칸이 치고 쉴 때 받는 목록 조각(web/listfind.js). 실패는 예외 그대로 올린다 — 라우트가
    500 을 내고 화면은 앞 목록을 지킨다."""
    conn = tracker.connect()
    try:
        return _list_inner(conn, token, parse_kinds(kind), n, (q or "").strip(), auth.acting_user(), parse_lane(lane))
    finally:
        conn.close()


def render_page(token, *, kind="", lane="", n=PAGE, q="", read=""):
    """`kind` 는 고른 종류(글자 하나·목록·튜플, `parse_kinds` 로 거른다), `lane` 은 고른 갈래(`parse_lane`) — 둘은 AND 다.
    둘 다 비면 「모두」 — 처음 열면 모든 갈래가 섞여 보인다(결정 2308.1 답 3). 머리 카드 수(「답 필요·이상 N건」)는 그 두
    갈래의 안 읽은 것만, 「모두 읽음」 수는 거른 것의 안 읽은 줄이고 안 거르면 네 갈래 합이다(이슈 #20680). `q` 는 거르기 칸의 글이다(이슈
    #20007 판 4) — 칩과 AND 이고 머리 카드 제목의 수에는 안 건다(판단 40). `read` 는 방금 한꺼번에 읽은 표식(`notify.bulk_stamp`) — 「되돌리기」 줄이 선다."""
    kinds = parse_kinds(kind)
    lane = parse_lane(lane)
    q = (q or "").strip()
    me = auth.acting_user()          # 개인 콘솔은 None — 개인 사람 하나
    try:
        conn = tracker.connect()
        try:
            hits = _found(conn, kinds, q, me, lane) if q else None       # 목록과 「모두 읽음」 수가 같은 맞춤을 한 번만 돈다
            listing = _list_inner(conn, token, kinds, n, q, me, lane, hits)
            pref = notify.load_pref(conn, me)
            total = notify.unread_count(conn, lanes=notify.LANES, user=me, fold=True)
            heed = notify.unread_count(conn, lanes=("ask", "alert"), user=me, fold=True) if total else 0
            # 답할 것도 이상도 아닌데 그 갈래로 울리는 종류(이슈 #20836) — 「답 필요·이상」 수에서 뺀다
            own = notify.unread_count(conn, lanes=("ask", "alert"), user=me, fold=True, kinds=notifshape.OWN_SHAPE) if heed else 0
            found = (_unread_of(hits[0]) if q else _found_unread(conn, kinds, me, lane) if kinds or lane else total)
            base = _found_unread(conn, kinds, me) if kinds else total      # 글을 지웠을 때의 대상 수
            undone = notify.bulk_count(conn, read, me) if read else 0
        finally:
            conn.close()
    except sqlite3.Error as e:
        return _load_fail(kinds, e, q, lane)
    # 「모두 읽음」은 **머리**에 있다(이슈 #240 E3-17) — 200건 아래 y=20,533
    # 에 있던 버튼은 있어도 없는 것이었다. 미확인이 없으면 버튼도 없다.
    body = [_CSS, _undo_line(token, undone, read, kinds, q, lane), _head(token, heed - own, total, q, kinds, lane, base, found, own),
            '<div class="fbox-bar">', ui.filter_box("이슈 번호·제목", "알림 묶음", q=q, lst="[data-wd-nlist]"), '</div>',
            _filter_line(kinds, q, lane), _chips(kinds, q, lane, clear=token if lane and found else None),
            f'<div data-wd-nlist>{listing}</div>',
            # 목록 밖 절(경고 줄·설정)은 거르는 동안 접는다
            f'<div data-wd-fhide>{_warn_if_restrictive(pref)}{_pref_form(token, pref)}</div>',
            f'<script>{ui.FILTERBOX_JS}</script><script>{ui.LISTFIND_JS}</script>',
            # 폰의 뒤로 한 번은 「종류 더」 판만 접는다(이슈 #20682) — 이 스크립트가 셸 번들보다 먼저 돌아 펼 때 `wdBack` 을 찾는다
            "<script>document.addEventListener('toggle',function(e){var d=e.target;"
            "if(window.wdBack&&d.matches&&d.matches('details.nmore'))window.wdBack.fold(d);},true);</script>"]
    # 머리에는 제목만 선다(이슈 #2308 판단 1·2). 켜진 종류는 칩 줄 앞 `_filter_line`(「결정 알림만 보는 중 · 해제」)이
    # 말한다 — 옛 부제 「결정만」은 같은 말을 머리에 한 번 더 세웠다(#760 G1-12 가 부제로 옮긴 뒤 G1-9 가 본문 줄을 더했다).
    # 수는 머리 카드 한 자리가 말한다.
    return ui.page("알림", "".join(body), active="/notifications")


def _warn_if_restrictive(pref):
    """설정이 알림을 크게 줄이고 있으면 화면이 그 사실을 말한다.

    안 말하면 사람이 "알림이 안 온다"를 장애로 오해한다 — 이 화면은 원래
    "왜 안 왔나"에 답하려고 있다."""
    why = []
    if int(pref["min_prio"]) >= 4:
        why.append(f'최소 중요도 {pref["min_prio"]}')
    # 끈 종류는 옛 음소거(`mute_kinds`)와 받는 방식 「끔」을 함께 센다 — 개인 모드에선 저장이 음소거를 「끔」으로 옮긴다.
    off = sum(1 for k in notify.KINDS if notify.deliver_of(k, pref) == "off")
    if off >= 3:
        why.append(f'끈 종류 {off}')
    if not why:
        return ""
    return ui.alert("거의 모든 알림이 막혀 있다", " · ".join(why),
                    "아래 설정에서 되돌릴 수 있다")


def _found_unread(conn, kinds, me, lane=""):
    """거른 것(갈래·종류)의 안 읽은 접은 줄 수 — 거르기 글이 있으면 `_found` 의 행을 `_unread_of` 로 센다."""
    return notify.unread_count(conn, lanes=(lane,) if lane else notify.LANES, user=me, fold=True, kinds=kinds)


def _found(conn, kinds, q, me, lane=""):
    """거르기 글까지 건 접은 줄 모두와 그 묶음 수(`_find`) — 목록·단추 수·「모두 읽음」(`read_found`)이 이 한 고름을 쓴다. 실린 줄 밖까지
    걸려야 해 상한 없이 읽는다(원장은 30일 보존). 2026-12 실측 접은 5,935행 0.04초."""
    return _find(conn, notify.recent(conn, kind=kinds, lanes=(lane,) if lane else (), limit=-1, user=me, fold=True), q)


def _unread_of(rows):
    return sum(1 for r in rows if not r.get("is_read"))


def _undo_line(token, n, stamp, kinds, q, lane):
    """한꺼번에 읽은 뒤의 「N건을 읽음으로 바꿨다 · 되돌리기」 줄(이슈 #20680). 표식이 주소에 있어 새로 고쳐도 남고, 되돌렸거나 그 알림이
    치워졌으면 서지 않는다. 보던 고름을 함께 실어 되돌린 뒤 같은 화면으로 온다."""
    if not n:
        return ""
    return (f'<form class="card nundo" method="post" action="{ui.base()}/notifications/read">'
            f'{ui.hidden("token", token)}{ui.hidden("undo", stamp)}{_keep_filter(kinds, q, lane)}'
            f'<span role="status">{n:,}건을 읽음으로 바꿨다</span>'
            f'<button type="submit" class="btn ghost">{ui.icon("undo")} 되돌리기</button></form>')


def _keep_filter(kinds, q, lane):
    """보던 고름을 싣는 숨은 칸 — 글은 치는 동안 모듈이 고친다(`data-keepq`)."""
    return ((ui.hidden("lane", lane) if lane else "") + "".join(ui.hidden("kind", k) for k in kinds)
            + f'<input type="hidden" name="q" value="{ui.esc(q)}" data-keepq>')


def _head(token, heed, total, q="", kinds=(), lane="", base=None, found=None, own=0):
    """머리 카드 — 「답 필요·이상 N건」 옆에 「모두 읽음」(44px). 302 계약은 종전 `/notifications/read` + `all=1` 그대로다
    (`handle_read`).

    수는 사람이 주목할 두 갈래(답 필요·이상)의 안 읽은 줄만 센다(이슈 #20415 판 2, 설계서 §5.2 — 폰과 같은 말). 옛 「미확인
    요구」(통지 아닌 종류, 이슈 #534)를 갈래가 대신한다. 「모두 읽음」이 미는 범위는 **지금 거른 것**이고(`found`,
    이슈 #20680 — 0건을 걸고 눌러 전부가 읽음이 되던 것), 안 걸렀으면 전부(네 갈래 합 `total`)다. 갈래를 골랐으면 칩 줄의 「이 갈래 읽음」이
    같은 일을 해 여기 단추는 안 선다. 카드는 안 읽은 것이 하나라도 있으면 선다(두 갈래가 0건이어도
    결과·기록을 한 번에 읽을 단추가 있어야 한다). `own` 은 `heed` 에서 뺀, 답할 것이 아닌데 답 필요 갈래인 줄 수(「시킨 말과 다르게」)다.

    제목 옆 알약은 뺐다(#760 G1-12) — 제목과 같은 수를 한 번 더 말할 뿐이었다."""
    if not total:
        return ""
    # 답 필요·이상이 0건인데 안 읽은 것이 있으면(결과·기록뿐) 「0건」만으로는 「모두 읽음」 단추가 왜 서 있는지 안 보인다 — 알약이 그 수를 말한다.
    only_rest = ui.pill("idle", f"{'그 밖' if own else '결과·기록'} {total}건 안 읽음") if not heed else ""
    return ('<div class="card"><div class="card-head">'
            f'<span class="card-title">답 필요·이상 {heed}건</span>{only_rest}</div>'
            + ("" if lane else _read_all_form(token, total if base is None else base, q, kinds, found)) + '</div>')


def _read_all_form(token, n, q="", kinds=(), found=None):
    """거르는 동안은 대상 수를 단추 글에 박는다(「543건 모두 읽음」, 이슈 #20007 판단 41) — 거른 것 가운데 안 읽은 줄만 바꾸고(이슈 #20680)
    그 수 `found` 가 0 이면 못 누른다. `n` 은 글을 지웠을 때의 대상 수, 단위는 머리 카드·목록과 같은 접은 줄이다. 치고 지우는 동안의
    글과 누를 수 있나는 `web/listfind.js` 가 목록 조각 끝의 수(`data-wd-unread`)로 바꾼다."""
    hit = n if found is None else found
    on = bool(q or kinds)
    return (f'<form method="post" action="{ui.base()}/notifications/read" '
            'style="margin:0">'
            f'{ui.hidden("token", token)}{ui.hidden("all", "1")}{_keep_filter(kinds, q, "")}'
            # 높이는 공용 `.btn` 이 정한다 — 터치 44px 하한은 shell.css 의 coarse 블록이, 마우스 32px 은
            # #1077 크기 토큰이 준다(인라인 44px 은 데스크톱에서 혼자 큰 버튼이 됐다)
            f'<button type="submit" class="btn ghost wide" data-keep-label="risk"{"" if hit else " disabled"}>'
            f'{ui.icon("done_all")} <span data-wd-readall data-n="{n}"{" data-kinds" if kinds else ""}>'
            f'{f"{hit:,}건 " if on else ""}모두 읽음</span></button>'
            "</form>")


# 받는 방식 말 — 갈래 칸·종류별 표의 「기본」 칸·알림함이 같은 말을 쓴다(이슈 #20415 판 2). 저장 값은 영어다.
MODE_WORD = {"sound": "소리", "quiet": "조용히", "digest": "낮 묶음", "inbox": "알림함만", "banner": "배너", "off": "끔"}

# 종류별 받는 방식(이슈 #1236) — 값 → 사람 말. 빈 값은 「갈래대로」(덮어쓰기 없음)다. 저장은 `notify.DELIVER_MODES`
# 만 받는다(`handle_pref`) — `inbox` 는 갈래 방식이라 종류 덮어쓰기에는 없다.
DELIVER_CHOICES = (("", "갈래대로"), ("banner", "배너"), ("sound", "소리"), ("quiet", "조용히"), ("digest", "낮 묶음"),
                   ("off", "끔"))

# 호출부가 늘 같은 중요도로 내는 종류(2026-10-21 emit 호출부 전수 — `notify.emit("<종류>", …, prio=)`). 표의
# 「기본」 칸이 「중요도대로」 대신 실제로 어떻게 울리는지를 말하게 한다. 호출부마다 중요도가 갈리는 종류
# (`blocked`·`batch`·`spawn`·`watch_fail`·`license`·`other` 등)와 지금 내는 곳이 없는 종류는 넣지 않는다 —
# 틀린 한 단어보다 「중요도대로」가 낫다. 호출부의 중요도를 바꾸면 이 표도 같이 고친다.
KNOWN_PRIO = {
    "decision": 4, "launch_blocked": 4, "coord": 4, "ci": 4, "merge_fail": 4,
    "next_round": 3, "plan_ready": 3, "dep_unblocked": 3, "remind": 3, "cal_soon": 3,
    "mail_draft": 3, "ddl_drift": 3, "hz_advisory": 3, "steward": 3, "briefing": 3, "pan_check": 3,
    "dispose": 3, "recheck": 3, "said_off": 4, "update_done": 3, "update_fail": 4,
    "acct_switch_fail": 4, "acct_limit": 4,
    "perm_ask": 4, "perm_auto": 2,
    "team_link": 4,
    "report_done": 3, "report_ask": 3, "work_done": 3,
    "merge": 3, "session_end": 3, "chain_done": 3,
    "push_resume": 3, "merge_resume": 3, "decision_resume": 3,
}


def _default_word(kind, pref):
    """「갈래대로」를 고르면 이 종류가 어떻게 오나. 옛 음소거·덮어쓰기는 빼고 잰다 — 이 폼을 저장하면 음소거가 「끔」으로
    옮겨 가므로(`handle_pref`), 그 뒤의 「갈래대로」에는 음소거가 없다. 계정 종류(`notify.ACCT_KINDS`)는 갈래 밖이라
    `deliver_of` 가 빈 값을 주면 호출부 중요도(`KNOWN_PRIO`)로 말한다."""
    mode = notify.deliver_of(kind, dict(pref, deliver={}, mute_kinds=()))
    if mode:
        return MODE_WORD[mode]
    prio = KNOWN_PRIO.get(kind)
    if prio is None:
        return "중요도대로"
    return "배너" if prio >= 4 else "소리" if prio == 3 else "무음"


# 뜻이 둘이라 호출부가 갈래를 바꿀 수 있는 종류(`notify.lane_of` 와 `INTEREST` 주석) — 표의 갈래는 기본 갈래다
_LANE_BY_CALLER = ("blocked", "team", "batch", "other")


def _deliver_row(kind, pref):
    """종류 한 줄 — 종류 · 기본 · 받는 방식. 미리 고른 값은 명시한 설정이고, 없으면 옛 음소거를 「끔」으로
    보인다 — 그래야 처음 저장할 때 옛 음소거가 「갈래대로」로 풀리지 않는다. 덮어쓰기가 갈래 방식과 다르면 이름 칸에
    「갈래와 다름」을 단다(계정 종류는 갈래 방식이 없어 안 단다)."""
    cur = pref["deliver"].get(kind) or ("off" if kind in pref["mute_kinds"] else "")
    opts = "".join(f'<option value="{v}"{" selected" if v == cur else ""}>{ui.esc(t)}</option>'
                   for v, t in DELIVER_CHOICES)
    label = _label(kind)
    name = ui.esc(label)
    if kind in _LANE_BY_CALLER:
        name += ' <span class="meta">(호출부가 갈래를 바꿈)</span>'
    if cur and kind not in notify.ACCT_KINDS and cur != notify.deliver_of(kind, dict(pref, deliver={}, mute_kinds=())):
        name += ' <span class="meta nst">갈래와 다름</span>'
    return (f'<tr><td>{name}</td><td class="meta">{ui.esc(_default_word(kind, pref))}</td>'
            f'<td><select name="dl_{ui.esc(kind)}" aria-label="{ui.esc(label)} 받는 방식">{opts}</select></td></tr>')


# 받는 방식 표 — 폰 390px 에서도 가로로 안 넘치게 고정 폭 세 열이다(`table-layout:fixed` 라 긴 종류 이름은 줄을
# 바꾼다). select 의 폭 100% 는 web/shell.css 공통 규칙이 이미 준다 — 여기서는 셀 안 여백만 정한다.
_DLV_CSS = ('<style>'
            '.dlv-t{width:100%;table-layout:fixed;border-collapse:collapse;margin-top:6px}'
            '.dlv-t col.c-kind{width:42%}.dlv-t col.c-def{width:24%}'
            '.dlv-t th,.dlv-t td{padding:4px 6px 4px 0;text-align:left;vertical-align:middle;'
            'overflow-wrap:anywhere;word-break:keep-all}'
            '.dlv-t thead th{font-size:calc(12px * var(--uz, 1));font-weight:600;color:var(--muted)}'
            '.dlv-t tr.dlv-g th{padding-top:12px;font-size:calc(12px * var(--uz, 1));font-weight:600;color:var(--muted);'
            'box-shadow:inset 0 -1px 0 var(--border)}'
            '.dlv-t select{margin-top:0}'
            '</style>')


def _deliver_table(pref):
    """종류별 받는 방식 표(개인 모드만) — 종류를 관심사 갈래(`notify.lane_of`) 넷과 끝의 「계정 한도(갈래 밖)」 묶음으로 가른다.
    묶음 알림 자신(`notify.DIGEST_SELF`)은 줄이 없다. `other`(세션이 보내는 그 밖 알림)도 고를 수 있다."""
    kinds = [k for k in notify.KINDS if k not in notify.DIGEST_SELF]
    groups = [(notify.LANE_HEAD[ln], [k for k in kinds if k not in notify.ACCT_KINDS and notify.lane_of(k) == ln])
              for ln in notify.LANES]
    groups.append(("계정 한도(갈래 밖)", [k for k in kinds if k in notify.ACCT_KINDS]))
    body = []
    for head, ks in groups:
        if ks:
            body.append(f'<tr class="dlv-g"><th colspan="3" scope="colgroup">{head}</th></tr>'
                        + "".join(_deliver_row(k, pref) for k in ks))
    return (_DLV_CSS + '<fieldset class="dlv"><legend>종류별 받는 방식</legend>'
            '<p class="meta">갈래 방식을 이 종류만 바꾸고 싶을 때 고른다. 배너는 화면 위에 뜨고 소리는 울리기만 한다.'
            ' 조용히는 알림판에만 서고, 낮 묶음은 폰에 안 보내고 묶음 시각에 건수로 한 번 알린다.'
            ' 끔은 알림함에만 남는다.</p>'
            + ui.hidden("deliver_form", "1")
            + '<table class="dlv-t"><colgroup><col class="c-kind"><col class="c-def"><col></colgroup>'
            '<thead><tr><th scope="col">종류</th><th scope="col">갈래대로</th><th scope="col">받는 방식</th></tr></thead>'
            f'<tbody>{"".join(body)}</tbody></table></fieldset>')


def _lane_fieldset(pref):
    """갈래별 받는 방식(이슈 #20415 판 2) — 갈래마다 select 한 줄(`label` 꼴이라 폰에서 세로로 쌓인다). 선택지는 갈래가
    받을 수 있는 방식(`notify.LANE_CHOICES`)뿐이고, 고른 값은 저장값 아니면 공장값(`notify.LANE_DEFAULT`)이다. 낮 묶음 시각은
    설정 `digest_at` 을 그대로 말하고(시각 뒤 「에」는 붙여 쓴다), 묶음을 껐으면(빈 값) 묶음이 안 돈다고 말한다."""
    at = f'{"·".join(pref["digest_at"])}에 한 장' if pref.get("digest_at") else "묶음 시각을 비워 꺼 둔 동안 안 돌고"
    rows = []
    for ln in notify.LANES:
        cur = (pref.get("lanes") or {}).get(ln) or notify.LANE_DEFAULT[ln]
        opts = "".join(f'<option value="{v}"{" selected" if v == cur else ""}>{ui.esc(MODE_WORD[v])}</option>'
                       for v in notify.LANE_CHOICES[ln])
        rows.append(f'<label>{ui.esc(notify.LANE_HEAD[ln])} <select name="lane_{ln}">{opts}</select></label>')
    return ('<fieldset class="dlv"><legend>갈래별 받는 방식</legend>' + "".join(rows)
            + f'<p class="meta">소리는 울리고, 조용히는 알림판에만 서고, 낮 묶음은 {ui.esc(at)},'
            ' 알림함만은 폰에 안 간다.</p></fieldset>')


def _pref_form(token, pref):
    # 개인 모드는 종류별 받는 방식 표(이슈 #1236)가 음소거와 통지 폰 발송 칸을 대신한다 — 끄기는 「끔」, 폰 보류는
    # 「낮 묶음」이 그 뜻을 맡는다. 칸이 없으면 저장도 안 바뀐다(「안 실린 칸은 안 바꾼다」).
    kind_fields = (
        '<label>낮 묶음 시각 <input type="text" name="digest_at"'
        f' value="{ui.esc(",".join(pref["digest_at"]))}" placeholder="12:00,18:00"'
        ' autocomplete="off"> <span class="meta">쉼표로 여러 칸, 비우면 묶음 끔</span></label>'
        + _deliver_table(pref))
    return (
        "<details><summary>알림 설정</summary>"
        f'<form method="post" action="{ui.base()}/notifications/pref" data-draft="notify-pref">'
        f'{ui.hidden("token", token)}'
        f'{_lane_fieldset(pref)}'
        '<label>조용시간 <input type="time" name="quiet_from"'
        f' value="{ui.esc(pref["quiet_from"])}"> ~ '
        '<input type="time" name="quiet_to"'
        f' value="{ui.esc(pref["quiet_to"])}"></label>'
        '<label>최소 중요도 <input type="number" name="min_prio" min="1"'
        f' max="5" value="{int(pref["min_prio"])}"></label>'
        f"{kind_fields}"
        f'<button type="submit">{ui.icon("save")} 저장</button>'
        "</form></details>")


def read_found(conn, lane="", kinds=(), q="", me=None, at=None):
    """거른 것의 안 읽은 알림만 읽음으로(이슈 #20485 8-2·#20680) — 갈래(빈 글이면 안 가린다)·종류 고름과 AND, 거르기 글 `q` 가 있으면 그 글에 맞는 줄만(`_find` 와 같은 맞춤).
    읽은 행 수를 돌려준다. 목록이 접어 보이는 줄 단위라 접힌 줄의 안 읽은 행은 함께 읽음이 된다."""
    if not q:
        return notify.mark_lane_read(conn, lane, kinds, me, at=at)
    rows, _n = _found(conn, kinds, q, me, lane)
    return notify.mark_lane_read(conn, lane, kinds, me, at=at, groups=[(r["at"][:10], r["kind"], r["title"]) for r in rows])


def handle_read(form):
    conn = tracker.connect()
    me = auth.acting_user()
    try:
        lane = parse_lane((form.get("lane") or [""])[0])
        kinds, q = parse_kinds(form.get("kind") or []), ((form.get("q") or [""])[0]).strip()
        undo = (form.get("undo") or [""])[0]
        if undo:
            notify.undo_read(conn, undo, me)
            return 200, "", _href(kinds, q, lane=lane)
        if (form.get("all") or [""])[0] == "1" or lane:
            # 「모두 읽음」·「이 갈래 읽음」 — 거른 것만 바꾸고 보던 갈래·종류·글 그대로 돌아가 「되돌리기」 줄을 세운다(이슈 #20680)
            at = notify.bulk_stamp()
            got = (read_found(conn, lane, kinds, q, me, at) if lane or kinds or q else notify.mark_all_read(conn, me, at))
            return 200, "", _href(kinds, q, lane=lane, read=at if got else "")
        raw = (form.get("id") or [""])[0]
        if not raw.isdecimal():
            return 200, "", "/notifications"
        nid = int(raw)
        row = conn.execute("SELECT url FROM notification WHERE id=?",
                           (nid,)).fetchone()
        notify.mark_read(conn, nid, me, fold=True)   # 접힌 줄이라 같은 날 같은 제목을 함께(이슈 #1321)
        # 링크 없는 알림(digest 등)은 목록으로 돌린다 — 빈 Location 은 302 를 깬다.
        return 200, "", _safe_loc(row["url"] if row else "")
    finally:
        conn.close()


def handle_pref(form):
    def _f(key):
        return (form.get(key) or [""])[0].strip()

    bad = []
    conn = tracker.connect()
    me = auth.acting_user()          # 알림 거르기는 사람 설정이다 — 개인 모드는 같은 `setting` 표(`people.pref_set`)
    try:
        for key in ("quiet_from", "quiet_to"):
            v = _f(key)
            # **나쁜 값만 버리고 나머지는 저장한다.** 전부-또는-전무로 거절하면
            # 사람이 한 칸 잘못 쳤을 때 옳게 친 칸까지 사라진다(이슈 트래커
            # 1R 리뷰가 잡았던 '제목 비우면 소실'과 같은 갈래).
            if v and notify._hm(v, -1) >= 0:
                people.pref_set(conn, f"notify.{key}", me, v)
        raw = _f("min_prio")
        if raw.isdecimal() and 1 <= int(raw) <= 5:
            people.pref_set(conn, "notify.min_prio", me, raw)
        # 낮 묶음(이슈 #1231)은 **폼에 칸이 있을 때만** 쓴다 — 조용시간만 보내는 옛 탭·
        # `bin/console post` 가 저장값을 기본으로 되돌리면 안 된다. 묶음 시각은 `load_pref` 와 같은
        # 파서로 걸러 정규화해 두고, 빈 값은 「묶음 끔」으로 그대로 저장한다(없음=기본 두 칸과 다르다).
        # 못 읽은 조각이 하나라도 있으면(`bad`) 안 쓰고 그 조각을 짚는다 — 나머지만 저장하면 친 시각이 말없이 사라진다(이슈 #20683).
        # 갈래별 받는 방식(이슈 #20415 판 2) — 칸이 실렸고 그 갈래가 받을 수 있는 방식일 때만 쓴다(나쁜 값은 버린다).
        # 통지 폰 발송(`phone_notice`) 칸은 갈래 칸이 대신해 걷었다 — 옛 탭이 실어 보내도 저장하지 않는다.
        for ln in notify.LANES:
            if f"lane_{ln}" in form and _f(f"lane_{ln}") in notify.LANE_CHOICES[ln]:
                people.pref_set(conn, notify.LANE_KEYS[ln], me, _f(f"lane_{ln}"))
        if "digest_at" in form:
            bad = [p for p in (x.strip() for x in _f("digest_at").split(",")) if p and not notify.parse_digest_at(p)]
            if not bad:
                people.pref_set(conn, "notify.digest_at", me, ",".join(notify.parse_digest_at(_f("digest_at"))))
        if "deliver_form" in form:
            # 종류별 받는 방식 표(이슈 #1236, 개인 모드) — 「기본」이 아닌 줄만 적는다. 값은 줄마다 거른다(이어 붙인
            # 뒤 파싱하면 `off,merge=banner` 같은 값이 남의 줄을 만든다). 옛 음소거는 비운다 — 표가 음소거 종류를
            # 「끔」으로 미리 골라 보냈으므로 그 뜻은 이제 `notify.deliver` 에 있다.
            picks = [(k, _f(f"dl_{k}")) for k in notify.KINDS if k not in notify.DIGEST_SELF]
            people.pref_set(conn, "notify.deliver", me,
                            ",".join(f"{k}={m}" for k, m in picks if m in notify.DELIVER_MODES))
            # 묶음 알림 자신(`DIGEST_SELF`)은 표에 줄이 없어 그 음소거만은 옛 키에 남긴다 — 비우면 옛 폼에서 끈
            # 「밤사이 N건」이 저장 한 번에 다시 울리고, 화면에서 다시 끌 길도 없다.
            kept = [k for k in notify.load_pref(conn)["mute_kinds"]
                    if k in notify.DIGEST_SELF]
            people.pref_set(conn, "notify.mute_kinds", me, ",".join(kept))
        else:
            # 음소거는 **항상 쓴다** — 체크를 전부 풀면 폼이 키 자체를 안 보내므로,
            # "안 보내면 안 바꾼다"로 두면 마지막 하나를 영영 못 푼다.
            muted = [k for k in (form.get("mute") or []) if k in notify.KINDS]
            people.pref_set(conn, "notify.mute_kinds", me, ",".join(muted))
    finally:
        conn.close()
    if bad:      # 돌려보내면 저장된 것으로 보인다 — 친 글은 기기에 남아 설정을 다시 펴면 선다(web/keep.js)
        return 400, ui.page("알림", ui.alert("낮 묶음 시각만 저장하지 않았다", ", ".join(f"「{p}」" for p in bad) + " 을 시각으로 못 읽었다. 다른 칸은 저장했다.",
                                           "12:00,18:00 처럼 적는다.")
                            + f'<p class="meta"><a href="{ui.addr("/notifications")}">← 알림으로 돌아가기</a></p>', active="/notifications"), ""
    return 200, "", "/notifications"
