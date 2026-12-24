"""「토큰 사용량」 화면 `/usage`(이슈 #20436 판 3) — 어느 이슈가 얼마를 왜 먹었고 다음에 무엇을 줄이나.

결정은 시안의 `specs/2026-12-15-usage-screen-20436-mockups/v2/decisions.md` 가 정한다. 셈은 `usagewin` 이 하고 여기는 그리기만 한다.
**읽기만 한다** — 화면을 열어도 세지 않고 쓰지 않는다. 쓰기는 둘이다: 확인 카드를 거친 `POST /usage/clear`(`handle_clear`, 팀 탭)와
처리량 단계 고르기 `POST /usage/pace`(`handle_pace`, 확인 카드 없음 — 되돌리기 쉽다, 설계 4절). 팀 탭(판 4)은 보내기가 켜졌을 때만
팀 서버에서 합계를 받는다(`usageshare.fetch`).

- **주소가 곧 상태다**: `tab`(없음 · `cut` · `split` · `team`, 팀 탭만 `clear=1` 확인 카드) · `by`(가르는 축) · `pick`(축의 값) · `days`(7 · 14 · 30, 이슈 상세만 `all`) ·
  `issue` · `n`(50). 아는 값만 받고 나머지는 없던 것으로 본다(`_read`). `days` 는 **그 사람의 설정 기본값(`usage.period`)과 같을 때만**
  주소에서 뺀다 — 7 일 때 빼면 기본이 14일인 사람이 7일을 못 고른다.
- **모르는 값은 0 이나 $0 으로 내지 않는다**: 칸의 금액은 `money` 하나로 짓는다(단가 모름 · 못 셌다 · 모름 · 「이상」).
- 파란 칠과 빗금(`two`)은 주 세션과 하위 에이전트만 뜻한다. 다른 막대(`bar`)는 회색이다.
- 켜지는 메뉴와 되돌아가는 곳은 `home()` 하나가 정한다.
- 머리의 처리량 띠는 `pace` 의 판정을 그린다(이슈 #20511 판 1, 판단 38) — 단계 고르기는 `POST /usage/pace`(판 2).
"""
import datetime as dt
import sqlite3
import time
from urllib.parse import urlencode, urlsplit

import auth
import defaults
import desk
import pace
import plainchat
import plugin_registry
import repos
import scope
import stages
import tracker
import ui
import usagecalc as uc
import usageshare
import usagewin as uw
import view

PATH = "/usage"
TITLE = "토큰 사용량"
DETAIL_TITLE = "이슈가 쓴 것"

DAYS = (7, 14, 30)
ALL = "all"
TABS = (("", "무엇이 먹었나"), ("cut", "줄일 곳"), ("split", "가르기"), ("team", "팀"))
CLEAR_PATH = "/usage/clear"         # 팀 탭 「올린 것 지우기」의 POST(판 4) — `console._do_post` 가 받는다
PACE_PATH = "/usage/pace"           # 처리량 단계 고르기의 POST(이슈 #20511 판 2, 판단 40) — `console._do_post` 가 받는다
PACE_UNDO = "undo"                  # 폼 칸 `why` 의 이 값만 뜻이 있다 — 「최근 바뀜」 되돌리기(판단 12)
WEEK = 7                         # 팀 탭 사람 줄의 견줌은 탭과 상관없이 최근 7일과 그 앞 7일(「지난주」)이다(설계서 6.4)
BANDS = uc._BANDS
BIG = 2                          # 맥락 길이 칸 번호 — 20만 넘게
TOP, MORE = 10, 50               # 목록의 첫 줄 수와 펼친 줄 수
DAY_MIN = 50                     # 최근 하루에 이만큼(달러)은 써야 그 하루의 몫을 견준다
MOVED = 5                        # 몫이 이 퍼센트포인트는 바뀌어야 「줄었다」·「늘었다」
BLUR = 5                         # 누가 띄웠는지 모르는 몫이 이 %를 넘으면 그 기간은 띄운 쪽으로 견주지 않는다
STALE_MIN = uw.QUIET_HOURS * 60
PICK_MAX = 80                    # 주소로 받는 축 값의 길이
WEEKDAY = "월화수목금토일"
NAME = {uc.MAIN_OF_ISSUE: "주 세션"}
BY = {key: name for name, key in uw.AXIS_KEY.items()}

esc = ui.esc


# ── 글자 ────────────────────────────────────────────────

def usd(v):
    """목록과 합계의 금액 — 달러까지. 빼기 값도 받는다(앞 기간과의 차이)."""
    size = abs(v)
    if 0 < size < .5:
        return "$1 밑"
    return ("−" if v < 0 else "") + f"${round(size):,}"


def usd2(v):
    """이슈 상세와 한 건 값 — 센트까지."""
    return ("−" if v < -.004 else "") + f"${abs(v):,.2f}"


def signed(v):
    return ("+" if v >= .5 else "") + usd(v)


def money(total, fmt=usd):
    """`uc.Sum` → 금액 글. 모르는 몫이 있으면 0 대신 그 까닭을, 아는 몫이 있으면 「이상」을 붙인다."""
    if total.usd is None:
        return "단가 모름" if total.unpriced_tok else "못 셌다"
    if total.at_least and total.usd < .005:
        return "모름"
    return fmt(total.usd) + (" 이상" if total.at_least else "")


def cash(cells, fmt=usd):
    return money(uc.add(cells), fmt)


def known(cells):
    """아는 몫의 합. 비율과 막대 길이에만 쓴다(글자로는 `cash`)."""
    return uc.add(cells).usd or 0


def pct(a, b):
    return 100 * a / b if b else 0.0


def p0(x):
    return "1% 밑" if 0 < x < .5 else f"{x:.0f}%"


def tokn(n):
    return f"{n / 1e8:,.1f}억" if n >= 1e8 else f"{n / 1e4:,.0f}만" if n >= 1e4 else f"{n:,}"


# 영어 값과 숫자는 읽는 소리로 받침을 본다 — 0 없음, 1 있음, 2 ㄹ(「으로」가 안 붙는다)
_ENGLISH = {"opus": 0, "sonnet": 1, "haiku": 0, "fable": 2, "effort": 0, "high": 0, "medium": 1, "low": 0, "max": 0, "xhigh": 0}
_DIGIT = {"0": 1, "1": 2, "3": 1, "6": 1, "7": 2, "8": 2}


def _final(word):
    if word in _ENGLISH:
        return _ENGLISH[word]
    last = word[-1:]
    if "가" <= last <= "힣":
        return {0: 0, 8: 2}.get((ord(last) - 0xAC00) % 28, 1)
    return _DIGIT.get(last, 0)


def josa(word, with_final, without):
    return with_final if _final(word) else without


def ro(word):
    return "으로" if _final(word) == 1 else "로"


def day(d):
    return f"{d:%m-%d}({WEEKDAY[d.weekday()]})"


def clock(when, now):
    gap = (when.date() - now.date()).days
    return {0: "오늘", 1: "내일"}.get(gap, day(when)) + f" {when.hour}시"


def about(when, now):
    """어림한 때(「~쯤」) — 30분을 더해 시로 반올림한다. 계정 카드와 처리량 띠가 같은 때를 같은 시로 말한다(이슈 #20511).
    어림이 아닌 때(초기화 시각)는 `clock`·`_hm` 이 그대로 쓴다."""
    return clock(when + dt.timedelta(minutes=30), now)


def ago(minutes):
    if minutes < 1:
        return "방금"
    if minutes < 60:
        return f"{minutes}분 전"
    return f"{minutes // 60}시간 전" if minutes < 2880 else f"{minutes // 1440}일 전"


def _long(mins):
    return f"{mins}분" if mins < 60 else f"{mins // 60}시간" if mins < 2880 else f"{mins // 1440}일"


def _hm(epoch, now):
    """epoch 초 → 같은 날이면 「HH:MM」, 아니면 「MM-DD(요일) HH:MM」."""
    when = uw._naive_kst(epoch)
    return f"{when:%H:%M}" if when.date() == now.date() else f"{day(when)} {when:%H:%M}"


def _dur(sec):
    mins = int(sec // 60)
    if mins < 60:
        return f"{mins}분"
    return f"{mins // 60}시간" + (f" {mins % 60}분" if mins % 60 else "")


def rate_text(x):
    """시간당 %p — 큰 값은 정수, 작은 값은 자리를 더한다."""
    return f"{x:.0f}" if x >= 10 else f"{x:.1f}" if x >= 0.1 else f"{x:.2f}"


def pace_icon(state):
    """띠 판정의 (아이콘 HTML, 결 `ok|warn|danger|mute`)."""
    if state == "room":
        return ui.icon("event_available"), "ok"
    if state in ("soon", "soon_session"):
        return ui.icon("priority_high"), "warn"
    if state == "full":
        return ui.icon("block"), "danger"
    if state == "measuring":
        return ui.icon("hourglass_top"), "mute"
    if state == "stale":
        return ui.icon("cloud_off"), "warn"
    return ui.icon("cloud_off"), "mute"


def pace_who(v):
    """판정의 주어 — 풀이 둘 이상이면 「자동 전환 계정 N개」, 하나면 그 계정 이름(조사까지). 시각이 풀 남은 양을 합친 셈이라 이 말이 없으면
    한도 화면에서 바로 아래 첫 행(이 PC 가 쓰는 계정)이 차는 때로 읽힌다(이슈 #20548). 시각을 말하는 곧 참만 「합치면」을 붙인다 —
    여유까지 붙이면 폰 한도 화면의 늘 서 있는 줄이 한 줄 더 높아진다. 다 참 제목은 풀리는 계정 이름을 이미 든다."""
    if len(v.pool) >= 2:
        return f"자동 전환 계정 {len(v.pool)}개{'를 합치면' if v.state == 'soon' else '는'} "
    return f"{esc(v.active)}{josa(v.active, '은', '는')} " if v.active else ""


def pace_title(v, now):
    """띠 제목 — 이스케이프한 글. `now` 는 화면의 지금(KST naive). 한도 화면 줄·`/usage` 띠·폰 판이 함께 쓴다."""
    def when(epoch):
        return clock(uw._naive_kst(epoch), now)

    def eta(epoch):
        return about(uw._naive_kst(epoch), now)
    if v.state == "room":
        return f"{pace_who(v)}다 차기 전에 풀린다"
    if v.state == "soon":
        return f"{pace_who(v)}풀리기 전에 다 찬다" + (f" — {eta(v.eta)}쯤" if v.eta else "")
    if v.state == "soon_session":
        return f"{esc(v.active)}의 5시간 창이 {eta(v.session.eta)}쯤 찬다 — {_hm(v.session.resets, now)}에 풀린다"
    if v.state == "full":
        if v.deadline is None:
            return "다 찼다"
        return f"다 찼다 — {when(v.deadline)}에 {esc(v.deadline_name)}{josa(v.deadline_name, '이', '가')} 풀린다"
    if v.state == "measuring":
        return f"속도를 재는 중 — {_hm(v.ready, now)}부터 보인다" if v.ready else "속도를 재는 중"
    if v.state == "stale":
        return f"계정 사용률을 {_long(v.stale_min)}째 못 받았다"
    return "계정 사용률을 받는 곳이 없다"


LINE_CSS = (
    ".pace-ln{display:flex;align-items:center;gap:8px;min-height:40px;padding:4px 12px;margin:8px 0 12px;text-decoration:none;color:var(--text)}"
    ".pace-ln:hover{background:var(--surface-2)}"
    ".pace-t{flex:1;min-width:0}"
    ".pace-f{font-size:calc(12px * var(--uz, 1));color:var(--muted)}"
    ".pace-i .msr{font-size:calc(20px * var(--uz, 1))}"
    ".pace-f .msr{font-size:calc(16px * var(--uz, 1));vertical-align:-3px;margin-right:2px}"
    ".pace-ln>.msr{color:var(--muted)}"
    ".pace-ok{color:var(--ok)}.pace-warn{color:var(--warn)}.pace-danger{color:var(--danger)}.pace-mute{color:var(--muted)}"
    "@media (max-width:1179px) and (pointer:coarse){.pace-ln{min-height:56px;padding:8px 12px}.pace-f{display:block}}"
)


def pace_line(v, now, tconn):
    """한도 화면 맨 위 한 줄(`pace.limit_line` 이 부른다) — 판정 · 처리량 단계 · 지금 시간당 n%(판단 23·32). 줄을 누르면 `/usage#pace`,
    폰에서 길게 누르거나 「이 화면」 칸 「처리량 단계」(숨은 `[data-pact=pace]`)를 누르면 같은 자리에서 판(판단 34·42, `web/pace.js`).
    `now` 는 화면의 지금(KST naive), `tconn` 은 읽기만."""
    now_s = now.replace(tzinfo=uw.KST).timestamp()
    cur = pace.current(tconn, now_s)
    icon, tone = pace_icon(v.state)
    if cur.setting == "auto":
        lv = f"처리량 자동 · {pace.NAMES[cur.level]}"
    else:
        lv = (f'<span class="pace-{"warn" if cur.setting == "stop" else "mute"}">{ui.icon("push_pin")}</span>'
              f"처리량 {pace.NAMES[cur.setting]}(손)")
    fast = (f" · 지금 시간당 {rate_text(v.rate)}%" if v.state in ("room", "soon", "soon_session") and v.rate is not None else "")
    parts = pace_parts(v, now, now_s, int(defaults.get(tconn, "launch.acct_floor")), None)
    return (f'<style>{LINE_CSS}{ui.PACE_CSS}</style><a class="card pace-ln" href="{esc(ui.addr("/usage"))}#pace">'
            f'<span class="pace-i pace-{tone}">{icon}</span>'
            f'<span class="pace-t"><b>{pace_title(v, now)}</b> <span class="pace-f">{lv}{fast}</span></span>{ui.icon("chevron_right")}</a>'
            '<button type="button" class="pace-pact" data-pact="pace" hidden>처리량 단계</button>'
            + pace_pick(pace_speed_html(v, now, parts), cur, now, auth.page_token(), "/infra/claude", hidden=True)
            + f"<script>{ui.PACE_JS}</script>")


# ── 조각 ────────────────────────────────────────────────

def go(href, text, icon="", label=""):
    """글줄 링크. `href` 는 이미 만든 주소, `text` 는 이미 이스케이프한 글이다."""
    name = f' aria-label="{esc(label)}"' if label else ""
    return f'<a class="us-go" href="{esc(href)}"{name}>{icon}{text}</a>'


def button(href, text, main=False):
    return f'<a class="btn sm{"" if main else " ghost"}" href="{esc(href)}">{text}</a>'


def note(text):
    return f'<p class="us-note">{ui.icon("info")}<span>{text}</span></p>'


def box(text, action=""):
    return f'<div class="us-box" role="status">{ui.icon("warning")}<div class="us-grow">{text}</div>{action}</div>'


def fold(summary, body, cls="us-why"):
    return f'<details class="{cls}"><summary>{summary}{ui.icon("expand_more")}</summary>{body}</details>'


def bar(value, top):
    return f'<span class="us-track" aria-hidden="true"><i style="width:{max(.6, pct(value, top)) if value else 0:.1f}%"></i></span>'


def two(main, sub, top):
    """주 세션(채움)과 하위 에이전트(빗금) — 이 무늬는 화면 어디서나 이 뜻뿐이다."""
    if main + sub <= 0:
        return ""
    tail = f'<i class="us-f1" style="flex:{sub:.2f} 0 0"></i>' if sub > .005 else ""
    head = f'<i class="us-f0" style="flex:{main:.2f} 0 0"></i>' if main > .005 else ""
    return f'<span class="us-hb" aria-hidden="true" style="width:{max(1, pct(main + sub, top)):.1f}%">{head}{tail}</span>'


LEGEND = ('<span class="us-legend"><span><i class="us-sw us-f0"></i>주 세션</span>'
          '<span><i class="us-sw us-f1"></i>하위 에이전트</span></span>')


def section(title, body, *, aside="", ident, cls=""):
    return (f'<section class="card us-card{cls}" aria-labelledby="{ident}"><div class="us-hd"><h2 id="{ident}">{title}</h2>{aside}</div>'
            f'{body}</section>')


def empty(title, text, action=""):
    return f'<section class="card us-card"><div class="us-empty"><h2>{title}</h2>{text}{action}</div></section>'


# ── 주소와 자리 ─────────────────────────────────────────

def home():
    """이 화면의 부모 `(경로, 이름)` — 메뉴에 등록된 Claude 계정 칸이 있으면 그 칸, 없으면 대시보드. 켜지는 메뉴·되돌아가는 곳·폰 뒤로
    단추가 같은 규칙(`stages.usage_parent`)을 쓴다. 플러그인 이름이 아니라 메뉴 등록으로 본다(공개판에는 계정 메뉴가 없다)."""
    return stages.usage_parent(desk.menu_rows())


def _href(href):
    """`href="…"` 칸 — 값은 `url`·`Page.to` 가 이미 `ui.addr` 로 접두를 붙인 주소다(그물 `tests/test_base_path.py`)."""
    return f'href="{esc(href)}"'


def app_url(**q):
    """`/usage` 앱 주소(접두 없음) — 빈 값은 뺀다."""
    q = {a: b for a, b in q.items() if b not in (None, "")}
    return PATH + ("?" + urlencode(q) if q else "")


def url(**q):
    """`/usage` 주소 — 빈 값은 빼고 경로 접두를 붙인다."""
    return ui.addr(app_url(**q))


def _first(q, key):
    value = (q or {}).get(key) or ""
    return value[0] if isinstance(value, (list, tuple)) else value


def _read(q, default):
    """주소의 질의 → 아는 값만 담은 dict. 모르는 값은 없던 것으로 본다."""
    tab, by, pick, days, issue, n = (str(_first(q, k)) for k in ("tab", "by", "pick", "days", "issue", "n"))
    issue = int(issue) if issue.isascii() and issue.isdigit() and 0 < len(issue) <= 9 else 0
    out = {"tab": tab if tab in dict(TABS) else "", "by": by if by in BY else "", "pick": pick[:PICK_MAX],
           "issue": issue or None, "n": MORE if n == str(MORE) else None}
    if out["by"] == "day" and out["pick"]:
        try:
            out["pick"] = dt.date.fromisoformat(out["pick"]).isoformat()
        except ValueError:
            out["pick"] = ""
    out["days"] = (int(days) if days in {str(d) for d in DAYS} else ALL if days == ALL and out["issue"] else default)
    out["clear"] = out["tab"] == "team" and str(_first(q, "clear")) == "1"      # 지우기 확인 카드 — 팀 탭에서만
    return out


def _label(days):
    return "전체" if days == ALL else f"최근 {days}일"


def real_line(since, until, iid, label):
    """API 모델로 실제로 나간 돈 한 줄(이슈 #20686) — 환산 금액과 더하지 않고 따로 적는다. 글은 플러그인의
    조각이고, 부른 기록이 없거나 플러그인이 없으면 빈 글이라 화면이 그대로다."""
    return plugin_registry.render_fragments("usage.real", since=since, until=until, iid=iid, label=label)


class Page:
    """요청 하나 — 주소 값 `q` 와 연 책 `book` 을 쥐고 조각을 그린다."""

    def __init__(self, book, q, token=""):
        self.book, self.now, self.token = book, book.now, token
        self.default = int(defaults.get(book.tracker, "usage.period", auth.acting_user()))
        self.q = _read(q, self.default)
        self.days = self.q["days"]
        self.iid = self.q["issue"]
        self.scan = book.scan_state()
        whole = self.days == ALL
        self.since, self.until, self.p_since, self.p_until = uw.window(self.now, None if whole else self.days)
        # 이슈 상세의 「전체」는 그 이슈의 세션만 읽는다 — 처음부터의 모든 세션은 무겁고 쓸 데도 없다
        self.win = book.win(self.since, self.until, self.iid if whole else None)
        self.label = _label(self.days)
        self.before = f"앞 {self.days}일"
        self._split = None
        self._prev = None

    # ── 주소 ──

    def _days(self, days):
        return None if days == self.default else days

    def to(self, **q):
        """지금 기간을 잇는 주소."""
        return url(**{"days": self._days(self.days), **q})

    def ident(self, iid):
        """이슈는 `#번호`, 일반 대화는 이름(이슈 #20544)."""
        return esc(self.book.chat(iid)) or f"#{iid}"

    def issue_url(self, iid):
        """이슈 상세 — 온 자리(`tab`·`by`·`pick`·`n`)를 실어 되돌아가기가 그 목록의 그 줄에 선다."""
        q = self.q
        return self.to(issue=iid, tab=q["tab"], by=q["by"], pick=q["pick"], n=q["n"])

    def parent(self):
        """되돌아갈 곳 `(앱 주소, 이름)` — 상세는 온 목록의 그 줄(`#i<번호>`), 목록은 이 화면의 부모. 본문 링크와 폰 뒤로 단추가 같이 쓴다."""
        if self.iid:
            q = self.q
            days = None if self.days == ALL else self._days(self.days)
            return app_url(tab=q["tab"], by=q["by"], pick=q["pick"], n=q["n"], days=days) + f"#i{self.iid}", TITLE
        return home()

    def back(self):
        """되돌아가기 하나 — 폰 뒤로 단추(`.stg-back`)가 서는 곳에서는 CSS 가 감춘다(`web/usage.css`)."""
        href, name = self.parent()
        cls = "us-back us-row" if self.iid else "us-back"
        return f'<a class="{cls}" href="{esc(ui.addr(href))}">{ui.icon("chevron_left")}{esc(name)}</a>'

    # ── 틀 ──

    def minutes(self):
        """센 지 몇 분. 센 때를 못 읽으면 None."""
        try:
            return max(0, int((self.now - dt.datetime.fromisoformat(self.scan["at"])).total_seconds() // 60))
        except (ValueError, TypeError):
            return None

    def here(self):
        """지금 보는 자리의 앱 주소 — 단계를 고른 뒤 돌아올 곳(판단 40)."""
        q = self.q
        return app_url(tab=q["tab"], by=q["by"], pick=q["pick"], n=q["n"], days=self._days(self.days))

    def pace_band(self):
        """머리의 처리량 띠 — 판정은 `pace.verdict` 가 하고 여기는 모듈 함수 `pace_band_html` 로 그리기만 한다."""
        return pace_band_html(self.book.tracker, self.now, self.token, self.here(), tok=self.book.token_speed)

    def head(self):
        q = self.q
        tabs = ""
        if not self.iid:
            links = "".join(f'<a {_href(self.to(tab=key))}{" aria-current=page" if key == q["tab"] else ""}>{name}</a>' for key, name in TABS)
            tabs = f'<div role="navigation" class="us-seg us-tabs" aria-label="볼 것">{links}</div>'
        keep = {"tab": q["tab"], "by": q["by"], "n": q["n"], "issue": self.iid,
                "pick": q["pick"] if self.iid or q["by"] != "day" else None}          # 고른 날짜는 기간이 바뀌면 밖일 수 있다
        spans = [(d, f"{d}일", f"최근 {d}일") for d in DAYS] + ([(ALL, "전체", "전체 기간")] if self.iid else [])
        per = "".join(f'<a {_href(url(**keep, days=self._days(d)))} aria-label="{full}"{" aria-current=true" if d == self.days else ""}>{short}</a>'
                      for d, short, full in spans)
        when = "처음부터 지금까지" if self.days == ALL else f"{day(dt.date.fromisoformat(self.since[:10]))}부터 지금까지"
        mins = self.minutes()
        fresh = "센 때 모름" if mins is None else f"{ago(mins)} 자료"
        if mins is not None and mins >= STALE_MIN:
            fresh = f'<span class="us-text">{fresh}</span>'
        if self.scan["running"]:
            fresh += " · 다시 세는 중"
        return f'{self.back()}{"" if self.iid else self.pace_band()}<div class="us-tools">{tabs}<div role="navigation" class="us-seg us-per" aria-label="기간">{per}</div><p class="us-when">{when} · {fresh}</p></div>'

    def alerts(self, total):
        """합을 읽기 전에 알아야 할 것 — 묵음·못 읽은 기록·덜 끝난 셈·단가 모름·보는 저장소. `total` 은 지금 보이는 합이다."""
        out, mins = "", self.minutes()
        batch = button(ui.addr("/batch"), "배치 화면에서 세기")
        if mins is not None and mins >= STALE_MIN:
            at = dt.datetime.fromisoformat(self.scan["at"])
            out += box(f'<b>{ago(mins)} 자료다.</b> {clock(at, self.now)} {at.minute}분 뒤에 쓴 것은 빠져 있다. '
                       '「토큰 사용량 모으기」가 꺼졌거나 멈췄는지 본다.', batch)
        if self.scan["errors"]:
            out += box(f'<b>대화 기록 {self.scan["errors"]:,}개를 못 읽었다.</b> 그 몫은 아래 합에 없다.', batch)
        if self.scan["partial"]:
            out += box('<b>지난번 셈이 시간 안에 못 끝났다.</b> 남은 기록은 다음 셈이 이어 읽는다.', batch)
        if total.unpriced_tok:
            out += box(f'<b>{esc(", ".join(total.unpriced_models))}의 단가를 모른다.</b> {tokn(total.unpriced_tok)} 토큰을 금액에 넣지 못해 '
                       '합계에 「이상」을 붙였다. site.toml의 [usage.prices]에 단가를 적으면 바로 셈한다.')
        key = None if self.iid else ui.shown_scope()
        if key is not None:
            name = esc(scope.name(key))
            value = repos.NO_REPO_NAME if key == repos.NO_REPO else key or uc.NO_REPO_TAG
            # 여기는 그 저장소 몫으로 가는 길만 둔다
            out += f'<p class="us-scope">{go(self.to(tab="split", by="repo", pick=value), name + " 몫만 보기", ui.icon("folder_open"))}</p>'
        return out

    # ── 견주기 ──

    def prev(self):
        """(앞 기간의 `Win`, 못 견주는 까닭) — 둘 가운데 하나만 찬다."""
        if self._prev is None:
            self._prev = self._find_prev()
        return self._prev

    def _find_prev(self):
        if self.p_since is None:
            return None, ""
        p = self.book.win(self.p_since, self.p_until)
        if not p.cells and not p.missing:
            return None, f"{self.before}에는 센 것이 없어 견주지 않는다."
        if p.lossy():
            return None, f"{self.before}은 {p.rounds + len(p.missing):,}회차 가운데 {len(p.missing):,}회차의 기록이 없어 견주지 않는다."
        if self.win.lossy():
            return None, f"{self.label}에 못 센 회차가 많아 {self.before}과 견주지 않는다."
        for win, name in ((p, self.before), (self.win, self.label)):
            if not win.usd:
                return None, (f"{name}에 쓴 모델의 단가를 몰라 견주지 않는다." if win.sum.unpriced_tok
                              else f"{name}에는 금액을 아는 것이 없어 견주지 않는다.")
        return p, ""

    PART = {"n": ("이슈 수", lambda v: f"{v:,.0f}개"), "r": ("이슈마다 도는 회차", lambda v: f"평균 {v:.1f}번"),
            "v": ("회차 하나의 값", lambda v: f"평균 {usd2(v)}"), "o": ("이슈 없이 쓴 것과 머지 수리", usd)}

    def compare(self):
        p, why = self.prev()
        if not p:
            return f"<p>{why}</p>" if why else ""
        gap = self.win.usd - p.usd
        up = gap > 0
        tail = " 단가를 모르는 몫은 두 기간에서 모두 뺐다." if self.win.sum.unpriced_tok or p.sum.unpriced_tok else ""
        was = usd(p.usd)
        if abs(gap) < uw.SIMILAR * p.usd:
            return f'<p>{self.before} {was}{josa(was, "과", "와")} 비슷하다.{tail}</p>'
        said = f'{self.before} {was}보다 <b>{usd(abs(gap))}({p0(abs(pct(gap, p.usd)))}) {"늘었다" if up else "줄었다"}</b>.'
        shares = uw.change(p, self.win)
        if not shares:
            return f"<p>{said}{tail}</p>"
        key, a, b, v = max(shares, key=lambda x: x[3] if up else -x[3])
        name, fmt = self.PART[key]
        rows = "".join(f'<tr><th scope="row">{self.PART[k][0]}<span class="us-sub">{self.PART[k][1](x)} → {self.PART[k][1](y)}</span></th>'
                       f'<td class="us-r">{signed(z)}</td></tr>' for k, x, y, z in shares)
        table = (f'<table><thead><tr><th>까닭</th><th class="us-r">몫</th></tr></thead><tbody>{rows}<tr class="us-sum"><th scope="row">{self.before}과의 차이</th>'
                 f'<td class="us-r">{signed(gap)}</td></tr></tbody></table><p class="us-fine">위에서부터 차례로 나눈 값이다. 차례를 바꾸면 몫이 조금 달라진다.</p>')
        return (f'<p>{said} 가장 큰 까닭은 {name}{josa(name, "이다", "다")}. {fmt(a)}에서 {fmt(b)}{ro(fmt(b))} {"늘었고" if b > a else "줄었고"} '
                f'그 몫이 {usd(abs(v))}다.{tail}</p>' + fold(f'{"늘어난" if up else "줄어든"} 까닭 나눠 보기', table))

    # ── 계정 ──

    def limit(self):
        """(데스크톱 카드, 폰 접힘) — 스냅숏이 없는 관제소에서는 둘 다 빈 글이다."""
        got = self.book.accounts()
        if not got or not (got.get("rows") or "stale" in got):
            return "", ""
        if "stale" in got:
            mins = got["stale"]
            long = _long(mins)
            text = f"계정 사용률을 {long}째 못 받았다. 마지막 값은 {clock(self.now - dt.timedelta(minutes=mins), self.now)} 것이라 보이지 않는다."
            return (f'<section class="card us-card us-wide"><h2>계정 주간 한도</h2><p class="us-m">{text}</p></section>',
                    f'<p class="card us-card us-narrow us-limno">{ui.icon("cloud_off")}<span>{text}</span></p>')
        rows = got["rows"]
        text = "%는 Anthropic이 주는 값이고, 금액은 이 PC에서 쓴 것만 센 것이다. 같은 계정을 다른 PC도 써서 둘을 나눠 읽지 않는다."
        since = next((a["known"] for a in rows if a["known"]), None)
        if any(a["blind"] for a in rows):
            text = (f"{since:%m-%d %H:%M} 앞은 어느 계정이었는지 적어 두지 않아 모른다. " if since
                    else "어느 계정이었는지 적어 둔 것이 없다. ") + text
        body = f'<ul class="us-lim">{"".join(self._account(a) for a in rows)}</ul>{note(text)}'
        now = next((a for a in rows if a["active"]), None)
        full = [a for a in rows if self._spent(a) and not a["active"]]
        line1 = "계정 주간 한도 · 지금 쓰는 계정을 모른다"
        if now:
            line1 = f'계정 주간 한도 · {esc(now["name"])} {self._rate(now)}'
        line2 = f"계정 {len(rows)}개의 주간 한도"
        if full:
            line2 = f"다른 계정 {len(rows) - 1 if now else len(rows)}개 가운데 {len(full)}개는 다 썼다."
            soon = min((a for a in full if a["reset"]), key=lambda a: a["reset"], default=None)
            if soon:
                line2 += f' 먼저 풀리는 것은 {esc(soon["name"])}, {day(soon["reset"])} {soon["reset"].hour}시다.'
        at = ago(max(0, int((self.now - got["at"]).total_seconds() // 60)))
        return (section("계정 주간 한도", body, aside=f'<span class="us-fine">{at} 값</span>', ident="us-lmh", cls=" us-wide"),
                f'<div class="card us-card us-narrow us-limfold">'
                + fold(f'<span class="us-grow"><b>{line1}</b><span class="us-sub">{line2}</span></span>',
                       '<h2 class="us-vh">계정 주간 한도</h2>' + body, "us-fold") + "</div>")   # 폰 접이엔 카드 제목이 없어 계정 이름 h3 이 h1 아래로 건너뛴다

    @staticmethod
    def _spent(a):
        return not a["passed"] and (a["pct"] or 0) >= 100

    @staticmethod
    def _rate(a):
        return "사용률 모름" if a["pct"] is None or a["passed"] else f'{a["pct"]}%'

    def _pace(self, a):
        if a["eta"]:
            return f'지금 속도면 <b>{about(a["eta"], self.now)}쯤</b> 다 찬다'
        return f'지금 속도면 풀릴 때 {a["proj"]:.0f}%다' if a["proj"] else ""

    def _account(self, a):
        state = ""
        if self._spent(a):
            state = f'<span class="us-st us-danger">{ui.icon("block")}다 썼다</span>'
        elif a["active"]:
            state = f'<span class="us-st us-ok">{ui.icon("check_circle")}지금 쓰는 계정</span>'
        if a["reset"] is None:
            when = "언제 풀리는지 모른다"
        elif a["passed"]:
            when = f'{day(a["reset"])} {a["reset"].hour}시에 풀렸다. 새 사용률은 아직 못 받았다'
        else:
            when = " · ".join(x for x in (f'{day(a["reset"])} {a["reset"].hour}시에 풀린다', self._pace(a)) if x)
        total = a.get("sum")
        if a["usd"] is None or (a["blind"] and not a["any"]):
            spent = "이 PC에서 쓴 것 모름"
        elif total is not None and total.usd is None:
            spent = "이 PC에서 쓴 것은 <b>단가 모름</b>"                       # 모르는 단가만 쓴 계정 — $0 이 아니다
        else:
            text = money(total) if total is not None else usd(a["usd"])
            spent = f'이 PC에서 쓴 것 환산 <b>{text}{" 이상" if a["blind"] and not text.endswith(" 이상") else ""}</b>'
        top = "".join(go(self.issue_url(i), f"{self.ident(i)} {usd(v)}", label=f"{self.book.chat(i) or f'이슈 {i}'}, {usd(v)}") for i, v in a["top"])
        return (f'<li><div class="us-l1"><h3>{esc(a["name"])}</h3>{state}<b class="us-rate">{self._rate(a)}</b></div>'
                + ("" if a["pct"] is None or a["passed"] else bar(a["pct"], 100))
                + f'<p class="us-fine">{when}</p><p class="us-s">{spent}</p>' + (f'<p class="us-is">{top}</p>' if top else "") + "</li>")

    # ── 첫 탭: 무엇이 먹었나 ──

    def tokens(self, cells):
        """「토큰으로 보기」 — 나뉨을 아는 칸만 센다."""
        sm = uc.add(c for c in cells if c.parts is not None)
        if not sm.parts or not sum(sm.tok):
            return ""
        all_tok, all_usd = sum(sm.tok), sum(sm.parts)
        rows = "".join(
            f'<tr><th scope="row">{name}<span class="us-sub">{what}</span></th><td class="us-r">{tokn(sm.tok[i])}<span class="us-sub">{p0(pct(sm.tok[i], all_tok))}</span></td>'
            f'<td class="us-r">{usd(sm.parts[i])}<span class="us-sub">{p0(pct(sm.parts[i], all_usd))}</span></td></tr>'
            for name, what, i in (("되읽기", "실은 맥락을 요청마다 다시 읽은 것", 1), ("새로 싣기", "맥락에 처음 올린 것", 0), ("쓰기", "모델이 낸 글과 생각", 2)))
        rest = ('<p class="us-fine">단가를 모르는 몫과 합계만 남은 옛 회차는 갈래를 몰라 이 표에 없다.</p>'
                if any(c.parts is None for c in cells) else "")
        return fold("토큰으로 보기", f'<table><thead><tr><th>갈래</th><th class="us-r">토큰</th><th class="us-r">환산 금액</th></tr></thead><tbody>{rows}'
                    f'<tr class="us-sum"><th scope="row">합계</th><td class="us-r">{tokn(all_tok)}</td><td class="us-r">{usd(all_usd)}</td></tr></tbody></table>{rest}')

    @staticmethod
    def lost(rows):
        if not rows:
            return ""
        gone = sum(1 for m in rows if m.why == uc.WHY_GONE)
        said = []
        if gone:
            said.append(f"{gone:,}회차는 이 PC에 대화 기록이 없다. 지워졌거나 다른 PC에서 돌았다.")
        if len(rows) > gone:
            said.append(f"{len(rows) - gone:,}회차는 아직 세기 전이다. 다음 셈(매시 50분)에 든다.")
        return (f'<p class="us-st us-warn us-wrap">{ui.icon("warning")}<span>못 센 회차 {len(rows):,}개가 있어 실제는 이보다 많다. '
                f'{" ".join(said)}</span></p>')

    def summary(self):
        w = self.win
        first = next((x for x in w.uses if x.total.usd), None)
        lead = ""
        if first:
            lead = (f'<p>가장 많이 쓴 이슈는 {go(self.issue_url(first.iid), self.ident(first.iid))}{ro(self.book.chat(first.iid) or str(first.iid))} {usd(first.total.usd)}, '
                    f'전체의 {p0(pct(first.total.usd, w.usd))}다.</p>')
        return (f'<section class="card us-card us-lead" aria-labelledby="us-sh"><h2 id="us-sh">{self.label}에 쓴 양</h2>'
                f'<p class="us-big">환산 {money(w.sum)}</p>{lead}{self.compare()}{self.lost(w.missing)}{self.tokens(w.cells)}'
                f'<p class="us-fine">구독이라 실제 청구액이 아니다. 토큰을 공식 API 단가로 바꾼 값이다.</p>{self.real()}</section>')

    def real(self):
        return real_line(self.since, self.until, self.iid, self.label)

    def cells_of(self, iid):
        if self._split is None:
            self._split = uc.by(self.win.cells, lambda c: self.win.own[c.sid].iid)
        return self._split.get(iid, [])

    def row(self, x, top, normal=None, hit=None):
        """이슈 한 줄. `hit` 이 있으면 그 칸들의 몫으로 그린다(가르기에서 값을 골랐을 때)."""
        cells = self.cells_of(x.iid) if hit is None else hit
        total = known(cells)
        main = known(c for c in cells if not c.agent)
        roles = {a: known(b) for a, b in uc.by(cells, lambda c: c.role).items()}
        role = max(roles, key=roles.get) if total else ""
        state = tracker.STATE_LABEL.get(self.book.state(x.iid), "상태 모름")
        times = ""
        if hit is not None:
            whole = x.total.usd or 0
            why = f"이 이슈의 {p0(pct(total, whole))}" if whole else "이 이슈의 금액을 모른다"
            amount = cash(cells)
        else:
            per = (x.rounds_sum.usd or 0) / x.rounds if x.rounds else 0
            why = (f"{x.rounds}회차 × {usd(per)}" if per else f"{x.rounds}회차" if x.rounds else "머지 수리만" if x.total.sessions else "센 회차 없음")
            if x.total.missing:
                why += f" + 못 센 {x.total.missing}"
            if role:
                why += f" · {esc(NAME.get(role, role))} {p0(pct(roles[role], total))}"
            if normal and normal["per"] and per:
                times = f'한 회차가 보통의 {per / normal["per"]:.1f}배'
            amount = money(x.total)
        share = f'<span class="us-vh">하위 에이전트 {p0(pct(total - main, total))}</span>' if total else ""
        return (f'<li id="i{x.iid}"><a class="us-row us-irow" data-nav-item {_href(self.issue_url(x.iid))}>'
                f'<span class="us-i1"><span class="us-ell">{esc(x.title) or "제목 모름"}</span><span class="us-sub us-ell">{plainchat.NAME if self.book.chat(x.iid) else f"#{x.iid} · {state}"}'
                f'<span class="us-hide"> · {esc(x.repo)}</span><span class="us-only"> · {why}</span></span></span>'
                f'<span class="us-i2 us-hide"><span>{why}</span><span class="us-sub">{times}</span></span><b class="us-i3 us-r">{amount}</b>'
                f'<span class="us-i4">{two(main, total - main, top)}{share}</span>{ui.icon("chevron_right")}</a></li>')

    @staticmethod
    def plain(a, b, c, strong=False):
        return (f'<li{" class=us-strong" if strong else ""}><div class="us-row us-irow us-flat"><span class="us-i1">{a}</span><span class="us-i2 us-fine">{b}</span>'
                f'<span class="us-i3 us-r">{c}</span></div></li>')

    def no_issue(self):
        w = self.win
        if not w.none:
            return ""
        def count(cells):
            return f"{len({c.sid for c in cells}):,}개"
        groups = sorted(uc.by(w.none, lambda c: w.own[c.sid].who).items(), key=lambda g: -known(g[1]))
        rows = "".join(f'<li class="us-kv"><span>{esc(a)} <span class="us-fine">세션 {count(b)}</span></span><span>{cash(b)}</span></li>' for a, b in groups)
        return (f'<li><details class="us-none"><summary class="us-row us-irow us-flat" data-nav-item><span class="us-i1">이슈 없이 쓴 것{ui.icon("expand_more")}</span>'
                f'<span class="us-i2 us-fine">이슈에 안 붙은 세션 {count(w.none)}</span><span class="us-i3 us-r">{cash(w.none)}</span></summary><ul class="us-in">{rows}</ul></details></li>')

    def issues(self):
        w, uses = self.win, self.win.uses
        n = self.q["n"] or TOP
        shown, rest = uses[:n], uses[n:]
        normal = w.normal()
        top = max((x.total.usd or 0 for x in shown), default=0) or 1
        fine = []
        if normal:
            fine.append(f'보통 이슈는 {normal["rounds"]:.0f}회차에 {usd(normal["usd"])}다.')
        if len(uses) > TOP and w.usd:
            fine.append(f"위 {TOP}개가 전체의 {p0(pct(sum(x.total.usd or 0 for x in uses[:TOP]), w.usd))}다.")
        more = ""
        if len(uses) > TOP:
            text = f"위 {TOP}개만 보기" if n == MORE else f"위 {min(MORE, len(uses))}개까지 보기"
            more = f'<p class="us-more">{button(self.to(n=None if n == MORE else MORE), text)}'
            if rest:
                more += go(self.to(tab="split", by="repo"), "나머지는 가르기에서 본다")
            more += "</p>"
        tail = ""
        if rest:
            tail = self._rest([c for x in rest for c in self.cells_of(x.iid)], len(rest), sum(x.total.missing for x in rest))
        rows = "".join(self.row(x, top, normal) for x in shown) + tail + self.no_issue() + self.plain("합계", "", money(w.sum), True)
        return section("많이 먹은 이슈", f'<p class="us-fine">{" ".join(fine)}</p><ol class="us-rows">{rows}</ol>{more}', aside=LEGEND, ident="us-lh")

    def _rest(self, cells, count, missing=0):
        total = uc.add(cells, missing)
        mean = f"하나 평균 {usd(total.usd / count)}" if total.usd else ""
        return self.plain(f"그 밖 이슈 {count:,}개", mean, money(total))

    # ── 둘째 탭: 줄일 곳 ──

    def setting(self, key):
        value, label = self.book.setting(key)
        return f'<span class="us-set"><span>지금 설정 <b>{esc(value)}</b></span>{_setting_link(key, label)}</span>'

    def lever(self, title, num, den, what, keys, *, blind=None, extra=""):
        """줄일 자리 하나 `(금액, HTML)` — 전체의 2%를 못 넘으면 None. 몫은 `den` 가운데 `num` 이고 앞 → 이번 → 최근 하루로 적는다."""
        w = self.win
        spent = [c for c in w.cells if den(c, w) and num(c, w)]
        if known(spent) < uw.WORTH * w.usd or not known(spent):
            return None

        def share(win):
            base = [c for c in win.cells if den(c, win)]
            whole = known(base)
            return pct(known(c for c in base if num(c, win)), whole) if whole else None
        got = [(name, share(win)) for name, win in self.spans() if win is not None and not (blind and blind(win))]
        got = [(name, x) for name, x in got if x is not None]
        end = ""
        if len(got) > 1:
            (_, a), (name, b) = got[-2:]
            name += josa(name, "은", "는")
            if b - a <= -MOVED:
                end = f'<span class="us-st">{ui.icon("trending_down")}{name} 줄었다</span>'
            elif b - a >= MOVED:
                end = f'<span class="us-st">{ui.icon("trending_up")}{name} 늘었다</span>'
            else:
                end = '<span class="us-st us-m">거의 그대로다</span>'
        line = f'<p>{what} {" → ".join(f"{name} <b>{p0(x)}</b>" for name, x in got)} {end}</p>' if got else ""
        return known(spent), (f'<li class="us-pad"><div class="us-lv"><h3>{title}</h3><b>{cash(spent)}</b></div>{line}{extra}'
                              f'<p class="us-acts">{"".join(self.setting(k) for k in keys)}</p></li>')

    def spans(self):
        """몫을 견줄 기간 셋 — 앞, 이번, 최근 하루(너무 적게 쓴 날이면 뺀다)."""
        last = self.book.win((self.now - dt.timedelta(hours=23)).strftime("%Y-%m-%dT%H"), self.until)
        return (self.before, self.prev()[0]), (self.label, self.win), ("최근 하루", last if last.usd >= DAY_MIN else None)

    def cut(self):
        w, p = self.win, self.prev()[0]

        def big(c, _win):
            return (c.band or 0) >= BIG

        def unknown_who(win):
            return pct(known(c for c in win.cells if win.own[c.sid].who == uc.UNKNOWN), win.usd) > BLUR

        def opened(c, win):
            return win.own[c.sid].who == uc.WHO_EVENT
        count = len({w.own[c.sid].iid for c in w.cells if opened(c, w)})
        hint = ""
        if unknown_who(w):
            hint = " 이 기간에는 누가 띄웠는지 안 적힌 회차가 있어 실제는 더 많다."
        elif p and unknown_who(p):
            hint = " 앞 기간은 누가 띄웠는지 적혀 있지 않아 뺐다."
        out = [
            self.lever("맥락 20만을 넘긴 주 세션", big, lambda c, _w: not c.agent, "주 세션 금액에서", ("launch.ctx_max",)),
            self.lever("맥락 20만을 넘긴 하위 에이전트", big, lambda c, _w: bool(c.agent), "하위 에이전트 금액에서", ("subagent.brake_cut",)),
            self.lever("opus가 맡은 구현과 작업 리뷰", lambda c, _w: c.family == "opus", lambda c, _w: c.role in ("구현", "작업 리뷰"),
                       "그 일의 금액에서", ("subagent.model_default",),
                       extra='<p class="us-fine">이 설정은 모델을 안 적고 띄운 것에만 든다. 계획이나 세션이 opus를 적어 띄우면 그대로 opus로 돈다.</p>'),
            self.lever("세션이 스스로 연 이슈", opened, lambda _c, _w: True, "전체 금액에서", ("launch.spawn_cap", "launch.spawn_high", "launch.pace"), blind=unknown_who,
                       extra=f'<p class="us-fine">이슈 {count:,}개다. 이 상한은 한꺼번에 도는 수를 묶을 뿐 이슈 수를 줄이지는 않는다.{hint}</p>'),
            self._hot()]
        out = sorted((x for x in out if x), key=lambda x: -x[0])
        body = ('<p class="us-fine">금액은 줄일 수 있는 양이 아니라 그 일에 쓴 양이다. 한 요청이 두 줄에 들기도 해 서로 더하지 않는다.</p>'
                + (f'<ul class="us-rows">{"".join(x[1] for x in out)}</ul>' if out else "<p>전체의 2%를 넘는 자리가 없다.</p>")
                + note("몫이 바뀐 까닭이 설정인지 그날 한 일인지는 이 수로 알 수 없다."))
        return section("줄일 곳", body, aside=f'<span class="us-fine">{self.label} · 환산</span>', ident="us-ch") + self.same()

    def _hot(self):
        hot = [x for x in self.win.uses if x.rounds >= uw.MANY and self.book.state(x.iid) not in ("done", "")]
        total = uc.add(c for x in hot for c in self.cells_of(x.iid))
        if not hot or (total.usd or 0) < uw.WORTH * self.win.usd:
            return None
        links = "".join(go(self.issue_url(x.iid), f"{self.ident(x.iid)} {x.rounds}회차 {money(x.total)}") for x in hot[:6])
        return total.usd or 0, (f'<li class="us-pad"><div class="us-lv"><h3>아직 열려 있고 {uw.MANY}회차 이상 돈 이슈 {len(hot)}개</h3><b>{money(total)}</b></div>'
                                f'<p>남은 일을 줄이거나 다른 이슈로 쪼갤 수 있다.</p><p class="us-acts">{links}</p></li>')

    def same(self):
        units = uc.same_work(self.win.cells, self.win.own)
        roles = list(dict.fromkeys(x.role for x in units))
        ok = [r for r in roles if sum(1 for x in units if x.role == r and not x.few) > 1]
        head = ('<thead><tr><th>모델과 effort</th><th class="us-r">건수</th><th class="us-r us-hide">요청</th><th class="us-r us-hide">가운데 절반</th>'
                '<th class="us-r">한 건</th></tr></thead>')

        def line(x):
            return (f'<tr><th scope="row">{esc(x.family)} {esc(x.effort)}</th><td class="us-r">{x.count:,}건{" <span class=us-fine>적다</span>" if x.few else ""}</td>'
                    f'<td class="us-r us-hide">{x.median_n:.0f}번</td><td class="us-r us-hide">{usd2(x.q1)}~{usd2(x.q3)}</td>'
                    f'<td class="us-r"><b>{usd2(x.median)}</b><span class="us-sub us-only">요청 {x.median_n:.0f}번</span></td></tr>')

        def table(few):
            parts = ""
            for r in ok:
                mine = sorted((x for x in units if x.role == r and x.few == few), key=lambda x: -x.median)
                if mine:
                    parts += f'<tbody><tr class="us-grp"><th scope="rowgroup" colspan="5">{esc(NAME.get(r, r))}</th></tr>{"".join(map(line, mine))}</tbody>'
            return f'<table class="us-cmp">{head}{parts}</table>'
        rare = sum(1 for x in units if x.few and x.role in ok)
        body = table(False) if ok else f"<p>같은 일을 두 가지 모델이나 effort로 {uc.FEW}건 넘게 돌린 것이 없어 견줄 수 없다.</p>"
        if rare:
            body += fold(f"건수가 {uc.FEW}건 밑인 조합 {rare}개", table(True))
        body += note("맡은 일의 크기가 서로 달랐을 수 있고 결과의 질은 재지 않았다. 요청 수가 크게 다르면 값 차이의 일부는 일의 크기다.")
        return section("같은 일끼리 견주기", body, aside=f'<span class="us-fine">{self.label} · 한 건의 중앙값</span>', ident="us-sw")

    # ── 셋째 탭: 가르기 ──

    def split(self):
        w, pick = self.win, self.q["pick"]
        by = BY.get(self.q["by"], uw.ORDER[0])
        ax = uw.AXIS_KEY[by]
        chips = "".join(f'<a class="chip" {_href(self.to(tab="split", by=uw.AXIS_KEY[a]))}{" aria-current=true" if a == by else ""}>{a}</a>' for a in uw.ORDER)
        nav = f'<div role="navigation" class="us-chips" aria-label="가르는 축">{chips}</div>'
        groups = uc.by(w.cells, w.axis(by))
        clear = self.to(tab="split", by=ax)
        name = ""
        if pick:
            name = day(dt.date.fromisoformat(pick)) if ax == "day" else esc(NAME.get(pick, pick))
            if pick not in groups:
                return nav + empty(f"{self.label}에는 「{name}」에 쓴 것이 없다", "", button(clear, f"{by} 전체 보기", True))
        hit = groups[pick] if pick else w.cells
        amount = cash(hit) if pick else money(w.sum)
        card = f'<p class="us-fine">{self.label}{" · " + by if pick else ""}</p><div class="us-hd"><p class="us-big">환산 {amount}</p>'
        if pick:
            card += f'<a class="chip on" {_href(clear)} aria-label="{name} 필터 풀기">{name}{ui.icon("close")}</a>'
        card += "</div>"
        if pick and w.usd:
            card += f"<p>{self.label} 전체의 {p0(pct(known(hit), w.usd))}다.</p>"
        card = f'<section class="card us-card">{card}{self._days_chart(hit, name)}</section>'
        return nav + card + (self.picked(hit, name) if pick else self.axis(by, groups))

    def _days_chart(self, hit, name):
        n = self.days
        first = dt.date.fromisoformat(self.since[:10])
        dates = [first + dt.timedelta(days=i) for i in range(n)]
        every, mine = (uc.by(cells, lambda c: c.hour[:10]) for cells in (self.win.cells, hit))
        lost = {m.created[:10] for m in self.win.missing}
        total = [known(every.get(d.isoformat(), [])) for d in dates]
        part = [known(mine.get(d.isoformat(), [])) for d in dates]
        top, best = max(total) or 1, max(range(n), key=lambda i: part[i])

        def value(d):
            """막대 위 글. 센 것이 없는 날은 비운다 — 안 쓴 날인지 기록이 지워진 날인지 모른다."""
            key = d.isoformat()
            return cash(mine[key]).removesuffix(" 이상") if key in mine else "모름" if key in lost else ""
        cols = ""
        for i, (d, t, v) in enumerate(zip(dates, total, part)):
            text = value(d) if n == 7 or i == best else ""
            date = f"{d.day}일 {WEEKDAY[d.weekday()]}" if n == 7 else str(d.day) if n == 14 or (n - 1 - i) % 5 == 0 else ""
            cols += (f'<span class="us-day"><span>{text}</span><span class="us-col" style="height:{pct(t, top):.1f}%"><i style="height:{pct(v, t):.1f}%"></i></span>'
                     f'<span class="us-m">{date}</span></span>')
        most = f"가장 많은 날은 {day(dates[best])} {value(dates[best])}." if part[best] else "금액을 아는 날이 없다."
        alt = f'날마다 쓴 양{f", {name} 몫" if name else ""}. {most} 날짜로 가르면 하루씩 값이 있다.'
        hint = f"칠한 것이 {name}, 빈 테두리가 그날 전부다. " if name else ""
        return (f'<div class="us-days{" us-dense" if n > 7 else ""}" role="img" aria-label="{alt}">{cols}</div>'
                f'<p class="us-fine">{hint}마지막 날은 지금까지다.</p>')

    def axis(self, by, groups):
        w, ax = self.win, uw.AXIS_KEY[by]
        p, why = self.prev()
        if ax == "day":
            p = None
        old = uc.by(p.cells, p.axis(by)) if p else {}
        blur = ax == "who" and p is not None and pct(known(old.get(uc.UNKNOWN, [])), p.usd) > BLUR
        compared = p is not None and not blur

        def rank(name):
            if name in uw.TAIL:
                return uw.TAIL.index(name) + 1
            return 1.5 if name.startswith("이슈 없이") else 0
        if ax == "day":
            names = sorted(groups, reverse=True)
        elif ax == "ctx":
            names = sorted(groups, key=lambda a: BANDS.index(a) if a in BANDS else len(BANDS))
        else:
            names = sorted(groups, key=lambda a: (rank(a), -known(groups[a])))
        top = max(known(c) for c in groups.values()) or 1

        def diff(name, total):
            if name not in old:
                return "새로 생김"
            was = uc.add(old[name])
            if total.usd is None or was.usd is None:
                return ""
            gap = total.usd - was.usd
            return "그대로" if abs(gap) < .5 else signed(gap)
        rows = ""
        for name in names:
            total = uc.add(groups[name])
            text = day(dt.date.fromisoformat(name)) if ax == "day" else esc(NAME.get(name, name))
            share = p0(pct(total.usd, w.usd)) if total.usd is not None and w.usd else ""
            rows += (f'<li><a class="us-row us-srow" data-nav-item {_href(self.to(tab="split", by=ax, pick=name))}><span class="us-s1">{text}</span>'
                     f'<span class="us-s2">{bar(total.usd or 0, top)}</span><b class="us-s3 us-r">{money(total)}</b><span class="us-s4 us-r us-m">{share}</span>'
                     f'<span class="us-s5 us-r us-m">{diff(name, total) if compared else ""}</span>{ui.icon("chevron_right")}</a></li>')
        head = (f'<div class="us-row us-srow us-shead" aria-hidden="true"><span class="us-s1">{by}</span><span class="us-s2"></span><span class="us-s3 us-r">환산 금액</span>'
                f'<span class="us-s4 us-r">몫</span><span class="us-s5 us-r">{self.before + "보다" if compared else ""}</span></div>')
        notes = []
        if ax == "who" and (blur or uc.UNKNOWN in groups):
            notes.append("누가 띄웠는지 적기 시작하기 앞의 회차는 「모름」으로 두었다." + (f" {self.before}은 거의 모름이라 견주지 않는다." if blur else ""))
        if why and ax != "day":
            notes.append(why)
        if ax in ("effort", "role", "ctx") and uc.UNKNOWN in groups:
            notes.append("「모름」은 대화 기록이 지워져 합계만 남은 옛 회차다.")
        if ax in ("model", "effort"):
            notes.append(f'몫은 어떤 일을 맡겼는지에 달렸다. 한 건의 값은 {go(self.to(tab="cut"), "같은 일끼리 견주기")}에서 본다.')
        return section(f"{by}{ro(by)} 가르기", f'{head}<ul class="us-rows">{rows}</ul>{"".join(map(note, notes))}', ident="us-ah")

    def picked(self, hit, name):
        """고른 값에 쓴 이슈."""
        uses = {x.iid: x for x in self.win.uses}
        groups = uc.by(hit, lambda c: self.win.own[c.sid].iid)
        none = groups.pop(None, [])
        order = sorted(groups, key=lambda i: (-known(groups[i]), i))
        shown, rest = order[:TOP], order[TOP:]
        top = max((known(groups[i]) for i in shown), default=0) or 1
        rows = "".join(self.row(uses[i], top, hit=groups[i]) for i in shown)
        if rest:
            rows += self._rest([c for i in rest for c in groups[i]], len(rest))
        if none:
            rows += self.plain("이슈 없이 쓴 것", "", cash(none))
        return section(f"{name}에 쓴 이슈", f'<ol class="us-rows">{rows}{self.plain("합계", "", cash(hit), True)}</ol>', aside=LEGEND, ident="us-ph")

    # ── 이슈 하나 ──

    def detail(self):
        iid, w = self.iid, self.win
        title, repo = uc.issue_name(self.book.tracker, iid)
        state = self.book.state(iid)
        x = next((x for x in w.uses if x.iid == iid), None)
        ever = self.book.win(uw.EVER, self.until, iid)
        full = next((y for y in ever.uses if y.iid == iid), None)
        if not state and not full:
            return empty(f"#{iid} 이슈가 없다", '<p class="us-m">번호를 다시 본다. 지운 이슈일 수도 있다.</p>')
        chat = bool(self.book.chat(iid))
        what = plainchat.NAME if chat else f'#{iid} · {tracker.STATE_LABEL.get(state, "상태 모름")}'
        head = (f'<header class="us-dh"><p class="us-fine">{what} · {esc(repo)}</p>'
                f'<h2>{esc(title) or "제목 모름"}</h2></header>')
        act = (go(ui.addr(f"{plainchat.PATH}/{iid}"), "대화 열기", ui.icon("open_in_new")) if chat else
               go(ui.addr(f"/issues/{iid}"), "이슈 열기", ui.icon("open_in_new")))
        tail = ""
        if self.days != ALL and full:
            if x and full.rounds == x.rounds and full.total.missing == x.total.missing and abs((full.total.usd or 0) - (x.total.usd or 0)) < .005:
                tail = "<p>이 이슈에 쓴 것은 모두 이 기간에 들어 있다.</p>"
            else:
                rounds = f"{full.rounds}회차에 " if full.rounds else ""
                tail = f'<p>처음부터 합치면 {rounds}<b>{money(full.total, usd2)}</b>{"다" if full.total.usd else ""}. {self._all_link()}</p>'
        if not x:
            real = self.real()                      # 실제 금액이 서면 「쓴 것이 없다」가 그 줄과 어긋난다 — Claude 의 몫이라고 말한다
            said = (f"{self.label}에는 이 이슈에{'서 Claude로' if real else ''} 쓴 것이 없다." if full else
                    "이 이슈에서 Claude로 돈 회차는 없다." if real else "이 이슈는 센 회차가 없다.")
            return f'<section class="card us-card">{head}<p>{said}</p>{tail}{real}<p class="us-acts">{act}</p></section>'
        lost = self.lost([m for m in w.missing if m.iid == iid])
        cells = self.cells_of(iid)
        if not cells:
            return (f'<section class="card us-card">{head}<p>이 기간에 돈 회차 {x.total.missing:,}개를 하나도 못 세어 얼마를 썼는지 모른다.</p>{lost}{tail}'
                    f'{self.real()}<p class="us-acts">{act}</p></section>')
        normal = (w if self.days != ALL else self.book.win(*uw.window(self.now, 30)[:2])).normal()
        done = state == "done"
        verdict, facts = self._why(x, cells, normal, done)
        why = f'<section class="card us-card">{head}{self._equation(x, normal)}{verdict}{lost}{tail}{facts}{self.real()}<p class="us-acts">{act}</p></section>'
        return f'<div class="us-dg"><div>{why}{self._spent_on(cells)}</div><div>{self._rounds()}</div></div>'

    def _all_link(self):
        q = self.q
        return go(url(issue=self.iid, tab=q["tab"], by=q["by"], pick=q["pick"], n=q["n"], days=ALL), "전체 기간으로 보기")

    def _equation(self, x, normal):
        """회차 × 한 회차 + 머지 수리 = 합."""
        def term(name, value, under=""):
            return f'<div><span class="us-fine">{name}</span><b>{value}</b>{f"<span class=us-fine>{under}</span>" if under else ""}</div>'

        def sign(mark, name):
            return f'<span class="us-op" aria-hidden="true">{mark}</span><span class="us-vh">{name}</span>'
        def usual(key, fmt):
            return f"보통 {fmt(normal[key])}" if normal else ""
        out = []
        if x.rounds:
            mean = x.rounds_sum
            if mean.usd is not None:
                mean = mean._replace(usd=mean.usd / x.rounds)
            out.append(term("회차", f"{x.rounds:,}", usual("rounds", lambda v: f"{v:.0f}")) + sign("×", "곱하기")
                       + term("한 회차", money(mean, usd2), usual("per", usd2)))
        if x.repair_sum.sessions:
            out.append(term("머지 수리", money(x.repair_sum, usd2), f"{x.repair_sum.sessions}번"))
        return (f'<div class="us-eq">{sign("+", "더하기").join(out)}{sign("=", "같다")}'
                f'{term(f"{self.label} 환산", money(x.total, usd2), usual("usd", usd2))}</div>')

    def _why(self, x, cells, normal, done):
        """(한 줄 판정, 눈에 띄는 것 목록)."""
        facts, verdict = [], ""
        whole = known(cells)
        per = (x.rounds_sum.usd or 0) / x.rounds if x.rounds else 0
        if normal and per and normal["per"] and normal["rounds"]:
            r, p = x.rounds / normal["rounds"], per / normal["per"]
            verdict = f'<p><b>{self.verdict(r, p)}.</b> 회차가 보통의 {f"{r:.0f}" if r >= 1 else f"{r:.1f}"}배, 한 회차 값이 {p:.1f}배다.</p>'
        if x.rounds >= uw.MANY and not done:
            facts.append((f"{x.rounds}회차를 돌았고 아직 열려 있다", "남은 일을 줄이거나 다른 이슈로 쪼갤 수 있다.", ()))
        subs = uc.by((c for c in cells if c.agent and c.role != uc.UNKNOWN), lambda c: c.role)
        if subs and whole:
            role = max(subs, key=lambda a: known(subs[a]))
            spent = known(subs[role])
            if spent / whole >= .2:
                opus = known(c for c in subs[role] if c.family == "opus")
                facts.append((f'{esc(role)}{josa(role, "이", "가")} {usd2(spent)}{ro(usd2(spent))} {p0(pct(spent, whole))}를 썼다',
                              f"그 가운데 {p0(pct(opus, spent))}가 opus 몫이다.", ("subagent.model_default",)))
        bands = uc.by(cells, lambda c: uc.UNKNOWN if c.band is None else BANDS[c.band])
        big = known(c for c in cells if (c.band or 0) >= BIG)
        if whole and big / whole >= .3:
            facts.append((f"맥락 20만을 넘긴 요청에 {p0(pct(big, whole))}를 썼다",
                          " · ".join(f"{b} {p0(pct(known(bands[b]), whole))}" for b in BANDS if b in bands), ("launch.ctx_max", "subagent.brake_cut")))
        if not facts:
            return verdict, ""
        rows = ""
        for title, text, keys in facts:
            sets = "" if done or not keys else f'<p class="us-acts">{"".join(map(self.setting, keys))}</p>'
            rows += f'<li class="us-pad"><h3>{title}</h3><p class="us-m">{text}</p>{sets}</li>'
        tail = '<p class="us-fine">완료한 이슈라 지금 줄일 것은 없다. 비슷한 일을 새로 나눌 때 본다.</p>' if done else ""
        return verdict, f'<ul class="us-rows us-facts">{rows}</ul>{tail}'

    @staticmethod
    def verdict(rounds, per):
        if rounds >= 2 and per >= 2:
            return "회차가 많다" if rounds >= 2 * per else "한 회차가 비싸다" if per >= 2 * rounds else "회차도 많고 한 회차도 비싸다"
        return "회차가 많다" if rounds >= 2 else "한 회차가 비싸다" if per >= 2 else "보통 크기다"

    def _spent_on(self, cells):
        whole = known(cells)

        def part(title, key, order=()):
            groups = uc.by(cells, key)
            names = sorted(groups, key=lambda a: (order.index(a) if a in order else len(order), -known(groups[a])))
            top = max(map(known, groups.values())) or 1
            rows = ""
            for a in names:
                total = uc.add(groups[a])
                share = f' <span class="us-fine">{p0(pct(total.usd, whole))}</span>' if total.usd and whole else ""
                rows += f'<div class="us-kv"><span>{esc(NAME.get(a, a))}</span><span>{money(total, usd2)}{share}</span>{bar(total.usd or 0, top)}</div>'
            return f"<div><h3>{title}</h3>{rows}</div>"
        dear, count = self.book.dear(self.iid, self.win)
        more = ""
        if dear:
            rows = "".join(f'<li><div class="us-row us-rrow"><span class="us-i1"><span>{esc(role)} · {esc(family)} {esc(effort)}</span>'
                           f'<span class="us-sub">요청 {n:,}번 · 맥락 최대 {tokn(ctx)}</span></span><b class="us-r">{usd2(v) if v else "단가 모름"}</b></div></li>'
                           for v, role, family, effort, n, ctx in dear)
            more = fold(f"비싼 하위 에이전트 {len(dear)}개(모두 {count:,}개)", f'<ul class="us-rows">{rows}</ul>')
        quad = (part("누구 몫", lambda c: c.role) + part("모델", lambda c: c.family) + part("effort", lambda c: c.effort)
                + part("맥락 길이", lambda c: uc.UNKNOWN if c.band is None else BANDS[c.band], BANDS))
        return section("무엇에 썼나", f'<div class="us-quad">{quad}</div>{more}{self.tokens(cells)}', ident="us-wh")

    def _rounds(self):
        rows = self.book.rounds(self.iid, self.win)
        top = max((r["usd"] for r in rows), default=0) or 1
        dear = sorted(rows, key=lambda r: -r["usd"])

        def name(r):
            return (f'{r["n"]}회차' if r["n"] else "번호 없는 회차") + (" · 머지 수리" if r["repair"] else "")

        def amount(r):
            if r["blind"]:
                return f'{usd2(r["usd"])} 이상' if r["usd"] else "단가 모름"
            return usd2(r["usd"])

        def line(r):
            at = dt.datetime.fromisoformat(r["at"] if len(r["at"]) > 13 else r["at"] + ":00")
            sub = r["usd"] - r["main"]
            said = [f"{at:%m-%d %H:%M} 시작"]
            if self.days != ALL and r["at"][:13] < self.since:
                said.append("기간 앞에 시작")
            said += [esc(r["who"]), esc(r["pan"])]
            spent = "" if r["blind"] and sub < .005 else usd2(sub) + (" 이상" if r["blind"] else "")      # 단가를 모르는 몫이 어느 쪽인지 모른다
            said.append(f'하위 {r["subs"]}개 {spent}'.strip() if r["subs"] else f"하위 에이전트 {spent}" if sub > .005 else "")
            said.append(f'맥락 최대 {tokn(r["ctx"])}' if r["ctx"] else "")
            title = f' · {esc(r["title"])}' if r["title"] and not r["repair"] else ""
            return (f'<li><div class="us-row us-rrow"><span class="us-i1"><span class="us-ell">{name(r)}{title}</span><span class="us-sub">{" · ".join(x for x in said if x)}</span></span>'
                    f'<b class="us-r">{amount(r)}</b></div></li>')
        chart = ""
        if len(rows) > 1:
            bars = "".join(f'<span title="{name(r)} {amount(r)}"><i class="us-f0" style="height:{pct(r["main"], top):.1f}%"></i>'
                           f'<i class="us-f1" style="height:{pct(r["usd"] - r["main"], top):.1f}%"></i></span>' for r in rows)
            chart = (f'<div class="us-rb" role="img" aria-label="회차 {len(rows)}개를 시간 차례로 세운 막대. 가장 비싼 것은 {name(dear[0])} {amount(dear[0])}. 값은 아래 목록에 있다.">{bars}</div>'
                     '<p class="us-fine">막대는 왼쪽이 첫 회차다. 목록은 비싼 차례다. 번호는 머지 수리도 한 차례로 센다.</p>')
        body = f'{chart}<ul class="us-rows">{"".join(map(line, dear[:6]))}</ul>'
        if len(dear) > 6:
            body += fold(f"나머지 {len(dear) - 6}개 보기", f'<ul class="us-rows">{"".join(map(line, dear[6:]))}</ul>')
        return section("회차마다", body, aside=LEGEND, ident="us-rh")

    # ── 넷째 탭: 팀(판 4) ──

    def team(self):
        """팀 탭 — 꺼져 있으면 서버를 부르지 않는다. 부를 수 없거나 답이 200 이 아니면 까닭 한 장이고, 받으면 무엇에 썼나 → 사람이다.
        받는 기간은 앞 기간의 시작부터 내일 앞까지 — 7일 탭의 앞 기간이 곧 사람 줄의 「지난주」라 어느 탭이든 최근 14일을 든다."""
        if self.q["clear"]:
            return self.clear_card()
        if not usageshare.is_on(self.book.tracker):
            return self.team_off()
        reason = usageshare.closed_reason()
        if reason:
            return empty("팀 서버를 부르지 않는다", f'<p class="us-m">{esc(reason)}</p>', self._team_acts())
        d7, _, d14, _ = (x[:10] for x in uw.window(self.now, WEEK))
        since, mid = min(self.p_since[:10], d14), self.since[:10]
        until = (self.now.date() + dt.timedelta(days=1)).isoformat()
        code, body = usageshare.fetch(since, mid, until)
        if code != 200 or not isinstance(body, dict):
            return self.team_closed(code, body)
        try:
            got = usageshare.summarize(body, (mid, until), (since, mid))
            week = {p.login: p for p in usageshare.summarize(body, (d7, until), (d14, d7)).people}
        except (KeyError, TypeError, ValueError, AttributeError):          # 200 이어도 꼴이 다른 답 — 화면이 500 으로 서지 않게
            return self.team_closed(code, body)
        return f'<div class="us-two"><div>{self.team_spent(got)}</div><div>{self.team_people(got, week)}</div></div>'

    def _team_acts(self):
        """내 것 끄기와 지우기 — 끄기는 설정 화면의 그 항목으로 간다."""
        return (f'<p class="us-acts">{_setting_link(usageshare.SETTING, "보내기 끄기")}'
                f'{go(self.to(tab="team", clear=1), "올린 것 지우기", ui.icon("delete"))}</p>')

    def team_off(self):
        sent = ("날짜, 모델, 주 세션인지 하위인지, 팀 저장소 이름, 팀 이슈 번호, 계정 구별값, 토큰과 환산 금액의 합, "
                "요청 수와 못 센 회차 수")
        kept = "제목, 대화 글, 발사문, 파일 경로, 개인 이슈 번호, 시각, 계정 메일. 개인 일은 「개인 저장소」 한 줄로 묶는다"
        body = ('<p>공장값은 보낸 사람끼리이고, 팀 서버 관리자가 팀 설정에서 「관리자만」이나 「합계만」으로 바꿀 수 있다. '
                '지금은 아무것도 보내지 않는다. 켜면 날짜마다 접은 합계만 하루에 몇 번 올라간다.</p>'
                f'<dl class="us-dl"><dt>올린다</dt><dd>{sent}</dd><dt>안 올린다</dt><dd>{kept}</dd></dl>'
                '<p class="us-m">끄면 그날부터 안 올라가고, 올린 것은 지울 수 있다.</p>'
                f'<p class="us-acts">{self.setting(usageshare.SETTING)}{go(self.to(tab="team", clear=1), "올린 것 지우기", ui.icon("delete"))}</p>')
        return section("팀 사용량은 팀 설정에 따라 본다", body, ident="us-th")

    def team_closed(self, code, body):
        """서버가 200 이 아닐 때 한 장. 403 `usage_hidden` 은 팀 설정(`visibility`)과 내가 보내는 중인지(`sent`)로 가른다.
        어느 갈래든 보내기는 켜져 있으니 끄기와 지우기를 함께 둔다."""
        acts = self._team_acts()
        body = body if isinstance(body, dict) else {}
        if code == 403 and body.get("error") == "usage_hidden":
            if body.get("visibility") == "admins":
                return empty("팀 사용량을 볼 수 없다", '<p class="us-m">팀 설정이 「관리자만」이라 관리자만 본다.</p>', acts)
            if not body.get("sent"):                    # 처음이든 주말을 넘겨 이틀(서버 FRESH_H)이 지났든 같은 글
                return empty("최근 이틀 안에 보낸 합계가 없다", '<p class="us-m">팀 사용량은 내 합계를 보내는 사람에게 열린다. '
                             '배치 화면에서 「토큰 사용량 팀에 보내기」를 지금 실행한다.</p>', button(ui.addr("/batch"), "배치 화면 열기", True) + acts)
        return empty("팀 사용량을 못 받았다", f'<p class="us-m">{esc(usageshare.why(code, body))}</p>', acts)

    def team_spent(self, got):
        """「팀이 무엇에 썼나」 — 저장소·팀 이슈·모델마다 금액 글자와 주 세션/하위 막대."""
        def group(title, items):
            top = max((a.main + a.sub for _, a in items), default=0) or 1
            rows = "".join(f'<div class="us-kv"><span class="us-ell">{name}</span><span>{money(a)}</span>{two(a.main, a.sub, top)}</div>'
                           for name, a in items)
            return f'<div><h3>{title}</h3>{rows or "<p class=us-fine>없다</p>"}</div>'

        def issue(n):
            row = tracker.get(self.book.tracker, n)
            title = f" {esc(row['title'])}" if row and row.get("title") else ""
            return f'<a class="us-tl" href="{esc(ui.addr(f"/issues/{n}"))}">#{n}{title}</a>'

        repos = [(esc(k) if k else usageshare.PERSONAL_NAME, a) for k, a in got.repos]
        aside = f'<span class="us-fine">{self.label} · {got.team}명 중 {got.counted}명 몫</span>'
        gap = '<p class="us-m">보내지 않은 사람 몫이 빠져 있어 팀 전체 값이 아니다.</p>' if got.counted < got.team else ""
        if got.partial:
            gap += (f'<p class="us-m">보낸 사람 가운데 {got.partial}명은 {self.label} 가운데 며칠만 보내서 그 몫이 일부다 — '
                    '팀 전체 값이 아니다.</p>')
        lost = (f'<p class="us-st us-wrap">{ui.icon("warning")}<span>못 센 회차 {got.lost:,}개가 있어 실제는 이보다 많다.</span></p>'
                if got.lost else "")
        grid = group("저장소", repos) + group("팀 이슈", [(issue(k), a) for k, a in got.issues]) + group("모델", [(esc(k), a) for k, a in got.models])
        return section("팀이 무엇에 썼나", f'<p class="us-big">환산 {money(got.total)}</p>{gap}{lost}<div class="us-tgrid">{grid}</div>'
                       f'<p class="us-more">{LEGEND}</p>', aside=aside, ident="us-th")

    def team_people(self, got, week):
        """「사람」 — 이름순. 금액순·등수·사람 사이 견줌은 없고, 견줌은 자기 지난주뿐이다(설계서 6.4)."""
        if got.visibility == "totals":
            return section("사람", f'<p>팀 설정이 「합계만」이라 사람별로 나누지 않는다.</p>{self._team_acts()}', ident="us-ph")
        rows = "".join(self._person(p, week.get(p.login)) for p in got.people)
        return section("사람", f'<ul class="us-rows">{rows}</ul>'
                       f'{note("많이 쓴 것과 일을 못한 것은 다르다. 금액순으로 세우거나 사람 사이 평균을 내지 않는다.")}{self._team_acts()}',
                       aside='<span class="us-fine">이름순</span>', ident="us-ph")

    def _person(self, p, week):
        """사람 한 줄 — 상태 알약(중립색), 이번 기간 금액과 지난주, 팀 이슈 위 셋. 안 보낸 사람은 0 이 아니라 「안 보냄」이다.
        `week` 는 최근 7일·그 앞 7일로 센 같은 사람(없으면 None). 기간을 다 보내지 않았으면 금액은 「이상」이고 보낸 날 수를 단다."""
        icon, word = {"sent": ("check_circle", "보냄"), "stopped": ("history", f"{p.last[5:10]}까지 보냄")}.get(p.state, ("cloud_off", "안 보냄"))
        now7, last7 = (week.now, week.before) if week else (None, None)
        days7, days_last7 = (week.covered, week.covered_before) if week else (None, None)
        prev = f"지난주 {money(last7)}{_days_only(days_last7)}" if last7 else "지난주는 안 보냄"
        if p.now is None:
            line = "안 보냄 — 0이라는 뜻이 아니다" + (f" · {prev}" if last7 else "")
        else:
            parts = [f"{self.label} <b>{money(p.now)}</b>"] + ([f"{p.covered}일치만 보냄"] if p.covered is not None else [])
            if self.days != WEEK:
                parts.append(f"최근 {WEEK}일 {money(now7)}{_days_only(days7)}" if now7 else f"최근 {WEEK}일은 안 보냄")
            line = " · ".join(f'<span class="us-nw">{x}</span>' for x in parts + [prev])     # 「지난주 $5」가 둘로 갈리지 않게
        tops = " · ".join(f'{go(ui.addr(f"/issues/{n}"), f"#{n}")} {money(a)}' for n, a in p.top)
        return (f'<li class="us-pad us-who"><div class="us-l1">{ui.icon("person")}<b class="us-name">{"나 · " if p.me else ""}{esc(p.name)}</b>'
                f'<span class="us-pill">{ui.icon(icon)}{word}</span></div><p>{line}</p>'
                + (f'<p class="us-fine">팀 이슈 위 셋 {tops}</p>' if tops else "") + "</li>")

    def clear_card(self):
        """「올린 것 지우기」 확인 — 지우기는 POST(`CLEAR_PATH`)만 한다. 이 카드는 서버를 부르지 않는다."""
        form = (f'<form method="post" action="{esc(ui.addr(CLEAR_PATH))}" class="us-acts">{ui.hidden("token", self.token)}'
                f'{ui.hidden("confirm", "1")}<button class="btn sm danger" type="submit">{ui.icon("delete")}지우기</button>'
                f'{go(self.to(tab="team"), "그만두기")}</form>')
        return section("올린 것 지우기", '<p>팀 서버에서 내가 올린 합계를 모두 지운다. 보내기가 켜져 있으면 다음 보내기 때 다시 올라간다.</p>'
                       + form, ident="us-ch")

    # ── 모으기 ──

    def render(self):
        w = self.win
        if self.iid:
            return self.head() + self.alerts(uc.add(self.cells_of(self.iid))) + self.detail()
        tab = self.q["tab"]
        if tab == "team":                                  # 내 이번 기간이 비어도 팀 칸은 선다 — 알림은 내 셈의 것이라 싣지 않는다
            return self.head() + self.team()
        out = self.head() + self.alerts(w.sum)
        wide, narrow = self.limit() if tab == "" else ("", "")
        if not w.cells:
            more = button(url(tab=tab, by=self.q["by"], days=self._days(30)), "30일로 보기", True) if self.days != 30 else ""
            above = self.real() if tab == "" else ""          # 합계 카드가 없으니 실제 금액 줄은 빈 화면 글 앞에 선다
            body = above + empty(f"{self.label}에는 {'센 것이' if w.missing else '쓴 것이'} 없다",
                                 self.lost(w.missing) or '<p class="us-m">이 PC에서 돈 Claude 세션이 없다.</p>', more)
        elif tab == "cut":
            return out + self.cut()
        elif tab == "split":
            return out + self.split()
        else:
            body = self.summary() + self.issues()
        return f'{out}<div class="us-two{"" if wide else " us-solo"}"><div>{narrow}{body}</div>{f"<div>{wide}</div>" if wide else ""}</div>'


def _setting_link(key, text):
    """설정 화면의 그 항목 카드로 가는 링크 — 줄일 곳의 「지금 설정」과 팀 탭의 「보내기 끄기」가 같이 쓴다."""
    group = defaults.spec(key).group
    name = f"설정 「{dict(defaults.GROUPS)[group]}」의 {defaults.spec(key).label} 열기"
    return go(ui.addr(f"/settings#sec-g-{group}"), esc(text), ui.icon("tune"), name)


def _days_only(n):
    """견줌 금액 뒤 — 그 7일을 다 보내지 않았으면 「(N일치)」."""
    return "" if n is None else f"({n}일치)"


# ── 처리량 띠(이슈 #20511 판 1·2) ───────────────────────

HIST_TOP = 5
LEVEL_TIPS = {"stop": "승인된 일은 단계가 오르면 뜬다", "low": "낮음에 정한 수(기준을 넘지 않는다)", "mid": "설정 기준값", "high": "높음에 정한 수(기준 밑으로 안 간다)"}


def pace_bar(v, now, now_s):
    """(막대 HTML, 축 글, aria 글) — 없으면 빈 글 셋. 막대 칠은 회색이다(파랑은 주 세션 뜻)."""
    if v.state not in ("measuring", "room", "soon", "soon_session") or v.active is None or v.active_pct is None:
        return "", "", ""
    now_pct = v.active_pct
    fills = f'<i class="us-pc-now" style="width:{now_pct}%"></i>'
    who, tail = f"{esc(v.active)} {now_pct}%", ""
    sp = v.active_speed
    if v.state != "measuring" and sp is not None and sp.rate > 0 and v.deadline is not None:
        proj = now_pct + sp.rate * (v.deadline - now_s) / pace.HOUR
        if proj >= 100:
            hit = about(uw._naive_kst(now_s + (100 - now_pct) / sp.rate * pace.HOUR), now)
            fills += f'<i class="us-pc-proj us-pc-over" style="left:{now_pct}%;width:{100 - now_pct}%"></i>'
            tail = f", {hit}쯤 100%"
        else:
            end = round(proj)
            fills += f'<i class="us-pc-proj" style="left:{now_pct}%;width:{max(0, end - now_pct)}%"></i>'
            tail = f", {clock(uw._naive_kst(v.deadline), now)}에 {end}%쯤"
    flat = who + tail
    said = f"<b>{who}</b>{tail}"
    bar_ = f'<div class="us-pc-bar" role="img" aria-label="{flat}">{fills}</div>'
    return bar_, said, flat

def pace_facts(v, now, tok):
    """(사실 줄 HTML, 접이 HTML) — 둘 다 없을 수 있다."""
    if v.state in ("none", "stale"):
        return "", ""
    ses = v.session
    if v.state == "soon_session":
        fact = ""          # 제목·첫 문장이 5시간 창의 %·속도·풀리는 때를 이미 말한다 — 띠에 같은 값을 두 번 두지 않는다
    elif ses is None:
        fact = f'<span>{ui.icon("cloud_off")}5시간 창 모름 — 계정 값에 5시간 사용이 아직 없다</span>'
    else:
        text = f"5시간 창 {ses.pct}%"
        if ses.rate is not None:
            text += f", 시간당 {rate_text(ses.rate)}%"
        if ses.resets is not None:
            text += f" — {_hm(ses.resets, now)}에 풀린다"
        fact = f"<span>{text}</span>"
    lines = []
    s = v.active_speed
    name = esc(v.active) if v.active else ""
    if v.state in ("room", "soon", "soon_session") and s is not None:
        now_s = now.replace(tzinfo=uw.KST).timestamp()
        if len(v.rates) >= 2:
            who = ", ".join(f"{esc(n)} {rate_text(r)}%" for n, r in v.rates)
            lines.append(f"시간당 {rate_text(v.rate)}%는 계정마다 최근 빠르기를 더한 값이다 — {who}.")
        else:
            after = "풀린 뒤 " if s.after_reset else ""
            lines.append(f"시간당 {rate_text(s.rate)}%는 {name}{josa(v.active, '이', '가')} {after}{_hm(s.since, now)}부터 "
                         f"{_dur(s.until - s.since)} 동안 {s.rise}% 오른 빠르기다.")
        who = "자동 전환 계정에" if v.switch else f"{name}에"
        lines.append(f"시간당 {rate_text(v.fair)}%는 {who} 남은 양 {v.left}%를 {_hm(v.deadline, now)}까지 남은 "
                     f"{_dur(v.deadline - now_s)}으로 나눈 값이다.")
        if v.switch and len(v.pool) >= 2 and s.rate > 0:
            eta1 = now_s + (100 - v.active_pct) / s.rate * pace.HOUR
            if v.active_reset is not None and eta1 > v.active_reset:
                proj1 = v.active_pct + s.rate * (v.active_reset - now_s) / pace.HOUR
                lines.append(f"{name} 하나만 보면 풀릴 때 {round(proj1)}%다.")
            else:
                lines.append(f"{name} 하나만 보면 지금 속도로 {about(uw._naive_kst(eta1), now)}쯤 다 찬다(계정 주간 한도 카드).")
    if tok is not None:
        price = ("환산은 단가 모름" if tok.usd is None else f'환산 {usd(tok.usd)}{" 이상" if tok.at_least else ""}')
        lines.append(f"이 PC 토큰은 시간당 {tokn(int(tok.tok))}, {price}이다 — {tok.first:%H}~{tok.until:%H:%M} 평균이고 다른 PC 몫은 없다.")
    how = fold("어떻게 셌나", "".join(f"<p>{x}</p>" for x in lines), "us-why us-pc-how") if lines else ""
    return fact, how

def pace_parts(v, now, now_s, floor, tok):
    """띠 왼쪽 칸의 글 여섯 조각 `(첫 문장, 둘째 문장, 막대, 축 글, 사실 줄, 접이)` — 판정마다 문장(판단 5·6·14). `floor` 는 계정 여유 기준(%),
    `tok` 은 토큰 속도(없으면 None)."""
    pool = len(v.pool)
    first, second = "", ""
    if v.state == "room":
        first = (f"지금 <b>시간당 {rate_text(v.rate)}%</b>씩 쓴다. {clock(uw._naive_kst(v.deadline), now)}에 {esc(v.deadline_name)}"
                 f"{josa(v.deadline_name, '이', '가')} 풀릴 때까지 <b>시간당 {rate_text(v.fair)}%</b>를 써도 안 찬다.")
    elif v.state == "soon":
        first = (f"지금 <b>시간당 {rate_text(v.rate)}%</b>씩 쓴다. {clock(uw._naive_kst(v.deadline), now)} 풀림까지 버티려면 "
                 f"<b>시간당 {rate_text(v.fair)}%</b> 밑이어야 한다.")
    elif v.state == "soon_session":
        ses = v.session
        first = f"5시간 창 <b>{ses.pct}%</b>, 시간당 {rate_text(ses.rate)}%다."
        if v.ratio is not None and v.ratio < 1:
            first += " 주간은 여유가 있어도 이 창이 먼저 막는다."
    elif v.state == "full":
        first = f"자동 전환 계정 {pool}개가 모두 100%다." if v.switch and pool >= 2 else f"{esc(v.active)}{josa(v.active, '이', '가')} 100%다."
        if floor > 0:
            first += f" 계정 여유 기준({floor}%)이 자동 발사를 막고 있다."
    elif v.state == "measuring":
        first = "표본은 15분마다 하나씩 쌓인다."
    elif v.state == "stale":
        first = f"마지막 값은 {_hm(v.at, now)} 것이라 속도를 보이지 않는다."
        if home()[0] == "/infra/claude":
            first += " " + go(ui.addr("/infra/claude"), "Claude 계정 화면에서 다시 받기", ui.icon("chevron_right"))
    else:
        first = "계정마다 쓴 %를 보내 주는 곳이 없어 속도를 잴 수 없다."
    if v.switch and v.spent and v.state in ("room", "soon", "soon_session"):
        left = [n for n in v.pool if n not in v.spent]
        rest = pool - len(v.spent)
        second = f"자동 전환 계정 {pool}개 가운데 {len(v.spent)}개는 다 썼고, " + (
            f"지금은 {esc(left[0])} 하나로 돈다." if rest == 1 and left else f"남은 {rest}개로 돈다.")
    bar_, axis, _flat = pace_bar(v, now, now_s)
    fact, how = pace_facts(v, now, tok)
    return first, second, bar_, axis, fact, how


def pace_speed_html(v, now, parts):
    """판 「속도」 칸(판단 35) — 띠 왼쪽과 같은 글. 막대는 없다(시안 ④)."""
    first, second, _bar, _axis, fact, how = parts
    icon, tone = pace_icon(v.state)
    return (f'<p><span class="us-pc-i us-pc-{tone}">{icon}</span> <b>{pace_title(v, now)}.</b> {first}</p>'
            + (f'<p class="us-pk-fine">{second}</p>' if second else "") + (f'<p class="us-pk-fine">{fact}</p>' if fact else "") + how)


def _caps(lv, cur):
    q, s = cur.caps(lv)
    return f"자동 발사 {pace.count(q)} · 바로 띄우기 {pace.count(s)}"


def pace_form(cur, token, back, *, rows=False):
    """단계 고르기 폼 — 띠는 다섯 칸 나눔 단추(판단 8·10), 판은 48px 단추 줄(판단 9). 누름·Enter·Space 가 고르고 방향키는 초점만
    옮긴다(`web/pace.js`). 스크립트가 없으면 폼 그대로 `POST /usage/pace`(판단 43)."""
    out = []
    off = " disabled" if cur.locked else ""      # 팀이 잠갔다(이슈 #20575) — 단계 단추가 꺼지고 줄 밑에 설정 링크가 선다
    for v in pace.SETTINGS:
        on = "true" if v == cur.setting else "false"
        if rows:
            ds = (("여유를 보고 오르내린다" + (f" · 지금 {pace.NAMES[cur.level]}" if cur.setting == "auto" else "")) if v == "auto"
                  else _caps(v, cur) + (" · 설정 기준값" if v == "mid" else ""))
            out.append(f'<button type="submit" name="level" value="{v}" aria-pressed="{on}"{off}><span class="us-pk-dot" aria-hidden="true"></span>'
                       f'<span class="us-pk-nm">{pace.NAMES[v]}</span><span class="us-pk-ds">{ds}</span></button>')
        else:
            label = f"자동 · {pace.NAMES[cur.level]}" if v == "auto" and cur.setting == "auto" else pace.NAMES[v]
            tip = (f"여유를 보고 스스로 오르내린다 — 지금은 {pace.NAMES[cur.level]}" if v == "auto" else f"{_caps(v, cur)} — {LEVEL_TIPS[v]}")
            out.append(f'<button type="submit" name="level" value="{v}" title="{esc(tip)}" aria-pressed="{on}"{off}>{label}</button>')
    return (f'<form method="post" action="{esc(ui.addr(PACE_PATH))}" data-pace>{ui.hidden("token", token)}{ui.hidden("back", back)}'
            f'<div class="{"us-pk-rows" if rows else "us-pc-seg"}" role="group" aria-label="처리량 단계">{"".join(out)}</div>'
            f'{view.lock_link("launch.pace") if cur.locked else ""}</form>')


def pace_reason(cur, now):
    """오른쪽 칸 까닭 글(판단 10·37)."""
    caps = f"자동 발사 동시 <b>{pace.count(cur.queue)}</b> · 바로 띄우기 <b>{pace.count(cur.spawn)}</b> (기준 {cur.queue_base}·{cur.spawn_base})"
    if cur.open_held and cur.level == "high":
        caps += ". 무제한을 골랐지만 지금은 이 PC 의 메모리가 모자라 정한 수로 돈다"
    if cur.setting == "auto":
        return f"자동이 <b>{pace.NAMES[cur.level]}</b>을 골랐다 — {esc(cur.why)}. {caps}"
    since = f"{_hm(cur.since, now)}부터, " if cur.since else ""
    if cur.setting == "stop":
        return (f'<span class="us-pc-pin us-pc-warn">{ui.icon("push_pin")}손으로 멈췄다</span> — {since}「자동」을 고를 때까지 그대로다. '
                "자동 발사·바로 띄우기 모두 <b>0</b>이라 승인된 일은 대기열에서 기다리고, 사람이 누른 띄우기는 그대로 뜬다.")
    return (f'<span class="us-pc-pin us-pc-mute">{ui.icon("push_pin")}손으로 {pace.NAMES[cur.setting]}을 골랐다</span> — '
            f"{since}「자동」을 고를 때까지 그대로다. {caps}")


def pace_tap(cur, now):
    """폰 카드 맨 아래 줄(판단 7·32·33) — 누르면 판(`web/pace.js`), 스크립트가 없으면 `#pace-pick` 으로(판단 43)."""
    if cur.setting == "auto":
        pin, what, tail = "", f"자동 · {pace.NAMES[cur.level]}", ""
    else:
        pin = f'<span class="us-pc-{"warn" if cur.setting == "stop" else "mute"}">{ui.icon("push_pin")}</span>'
        what = pace.NAMES[cur.setting]
        tail = f' <span class="us-fine">손으로 {_hm(cur.since, now)}부터</span>' if cur.since else ' <span class="us-fine">손으로</span>'
    return (f'<a class="us-pc-tap" href="#pace-pick" data-pact="pace">{pin}<span class="us-pc-tv">처리량 <b>{what}</b>{tail}</span>'
            '<span class="us-pc-chg">바꾸기</span></a>')


def _lv_label(s, lv):
    return f"자동({pace.NAMES[lv]})" if s == "auto" else pace.NAMES[s]


def pace_change_text(c):
    """최근 바뀜 한 줄 글(판단 21) — 자동 줄은 단계와 까닭, 손 줄은 설정이 자동이었는지까지(까닭은 「손으로 골랐다」가 아닐 때만)."""
    if c.by == "auto":
        return f"{pace.NAMES[c.frm]}에서 {pace.NAMES[c.to]}으로 — {esc(c.why)}"
    tail = f" — {esc(c.why)}" if c.why != pace.HAND_WHY else ""
    return f"{_lv_label(c.frm_set, c.frm)}에서 {_lv_label(c.to_set, c.to)}으로{tail}"


def _hist_row(c, i, now, token, back, locked=False):
    step = pace.LEVELS.index(c.to) - pace.LEVELS.index(c.frm)
    icon = ui.icon("trending_up") if step > 0 else ui.icon("trending_down") if step < 0 else ""
    undo = ""
    if i == 0 and c.by == "hand":            # 맨 위가 손 줄일 때만 — 그 줄의 「전」 설정으로(판단 12)
        undo = (f' <form method="post" action="{esc(ui.addr(PACE_PATH))}" data-pace class="us-pk-uf">{ui.hidden("token", token)}'
                f'{ui.hidden("back", back)}{ui.hidden("why", PACE_UNDO)}'
                f'<button type="submit" class="us-pk-undo"{" disabled" if locked else ""} name="level" value="{c.frm_set}">되돌리기</button></form>')
    return (f'<tr><td class="us-pk-when">{_hm(c.at, now)}</td><td>{icon}{pace_change_text(c)}</td>'
            f'<td class="us-pk-who">{"자동" if c.by == "auto" else "손"}{undo}</td></tr>')


def pace_hist(cur, now, token, back, *, fold=True):
    """최근 바뀜(판단 21) — 띠는 접이(기본 닫힘), 판은 펼친 목록. 다섯 줄 넘으면 끝에 「8일 치 n건 모두」 접이. 비었으면 머리 없이 한 줄."""
    if not cur.changes:
        return '<p class="us-pk-fine us-pk-none">단계가 처음 바뀌면 여기에 시각·까닭·자동인지 손인지가 남는다.</p>'
    rows = [_hist_row(c, i, now, token, back, cur.locked) for i, c in enumerate(cur.changes)]
    body = f'<table class="us-pk-t"><tbody>{"".join(rows[:HIST_TOP])}</tbody></table>'
    if len(rows) > HIST_TOP:
        body += (f'<details class="us-pk-more"><summary>{pace.KEEP_DAYS}일 치 {len(rows)}건 모두{ui.icon("expand_more")}</summary>'
                 f'<table class="us-pk-t"><tbody>{"".join(rows[HIST_TOP:])}</tbody></table></details>')
    if not fold:
        return body
    return f'<details class="us-pk-hist"><summary>최근 바뀜 {len(rows)}건{ui.icon("expand_more")}</summary>{body}</details>'


def pace_setlink():
    """단계마다의 동시 수를 정하는 칸으로 바로 간다(이슈 #20610) — 착지한 칸(높음일 때 자동 발사 수) 둘레에 기준값·낮음·자동 높임 문턱이 있다.
    카드 해시(`#sec-g-…`)를 함께 달지 않는다 — 브라우저의 해시 이동이 칸의 초점과 표시를 지우고, 가끔 카드 머리에 멈춘다(12번에 2번)."""
    return go(ui.addr("/settings?at=launch.queue_high"), "단계마다 동시 수 정하기 — 설정", ui.icon("tune"))


def pace_right(cur, now, token, back):
    """띠 오른쪽 칸(판단 6·8·10·11·21) — 데스크톱만(폰은 판)."""
    return (f'<div class="us-pc-r"><div class="us-pc-lab">처리량 단계<span class="us-pc-k"><kbd>t</kbd> 로 고르기</span></div>'
            f'{pace_form(cur, token, back)}<p class="us-pc-cap">{pace_reason(cur, now)}</p>{pace_hist(cur, now, token, back)}'
            f'{pace_setlink()}</div>')


def pace_pick(speed_html, cur, now, token, back, *, hidden=False):
    """폰 판 「속도와 처리량 단계」(판단 7·9·21·35·43) — 띠와 한도 화면 줄(`pace.limit_line`)이 같은 꼴로 싣는다. 스크립트가 있으면
    `web/pace.js` 가 셸 시트에 이 안쪽을 연다. 없으면 사용량 화면은 `:target` 으로 보이고, 한도 화면은 `hidden`(줄 누름이 대신 길이다).
    손 단계면 단계 줄 밑에 띠 오른쪽 칸과 같은 까닭 글(`pace_reason`, 시안 ⑤) — 자동이면 줄의 「지금 ○○」가 이미 말해 싣지 않는다.
    띠 안의 이 판은 폰 `:target` 에서만 보이고 그때 오른쪽 칸은 숨으니 같은 글이 한 화면에 두 번 서지 않는다."""
    return (f'<div class="us us-pk us-pc-pk" id="pace-pick" role="group" aria-label="속도와 처리량 단계"{" hidden" if hidden else ""}>'
            f'<div class="us-pk-h"><h2>속도와 처리량 단계</h2><a class="us-pk-x" href="#pace" data-pk-close aria-label="닫기" title="닫기">'
            f'{ui.icon("close")}</a></div>'
            f'<div class="us-pk-sec"><h3>속도</h3>{speed_html}</div>'
            f'<div class="us-pk-sec"><h3>처리량 단계</h3>{pace_form(cur, token, back, rows=True)}'
            + (f'<p class="us-pk-cap">{pace_reason(cur, now)}</p>' if cur.setting != "auto" else "")
            + '<p class="us-pk-fine">사람이 누른 띄우기·결정 답 재개는 단계를 타지 않고, 조수 부탁은 기준 밑으로 내려가지 않는다.</p>'
            f'{pace_setlink()}</div>'
            f'<div class="us-pk-sec"><h3>최근 바뀜</h3>{pace_hist(cur, now, token, back, fold=False)}</div></div>')


def pace_band_html(tconn, now, token, back, tok=None):
    """머리의 처리량 띠(판단 5·6·7·38) — 왼쪽 판정 칸, 오른쪽 단계 칸, 폰 판. `tconn` 은 읽기만(설정·여유 기준), `tok` 은 토큰 속도를
    돌려주는 부름(없으면 토큰 줄이 없다), `back` 은 고른 뒤 돌아올 앱 주소. 사용량 DB 를 안 읽는다 — 안 센 관제소에도 선다(D12)."""
    now_s = now.replace(tzinfo=uw.KST).timestamp()
    v = pace.verdict(now=now_s)
    cur = pace.current(tconn, now_s)
    icon, tone = pace_icon(v.state)
    t = tok() if tok is not None and v.state not in ("none", "stale") else None
    parts = pace_parts(v, now, now_s, int(defaults.get(tconn, "launch.acct_floor")), t)
    first, second, bar_, axis, fact, how = parts
    at = f'<span class="us-pc-at">계정 값 {_hm(v.at, now)}</span>' if v.at else ""
    facts = f'<div class="us-pc-facts">{fact}{how}</div>' if fact or how else ""
    left = (f'<div class="us-pc-l"><div class="us-pc-h"><span class="us-pc-i us-pc-{tone}">{icon}</span><h2 id="us-pch">{pace_title(v, now)}</h2>{at}</div>'
            f'<p class="us-pc-say">{first}</p>' + (f'<p class="us-pc-say2">{second}</p>' if second else "")
            + (f'{bar_}<div class="us-pc-ax"><span>{axis}</span><span>100%</span></div>' if bar_ else "")
            + f"{facts}{pace_tap(cur, now)}</div>")
    return (f'<section class="card us-card us-pc" id="pace" aria-labelledby="us-pch" data-state="{v.state}" data-level="{cur.level}" '
            f'data-set="{cur.setting}">{left}{pace_right(cur, now, token, back)}'
            f'{pace_pick(pace_speed_html(v, now, parts), cur, now, token, back)}</section>')


def _never_band(token):
    """한 번도 안 센 관제소에도 처리량 띠(D12) — 띠는 사용량 DB 를 안 읽는다. 이슈 DB 를 못 열면 빈 글."""
    try:
        conn = tracker.connect()
    except sqlite3.Error:
        return ""
    try:
        return pace_band_html(conn, uw._now(), token, PATH)
    except sqlite3.Error:
        return ""
    finally:
        conn.close()


# ── 못 그리는 때 ────────────────────────────────────────

def _never():
    """한 번도 세지 않은 관제소 — 세는 중이면 그렇게 적는다."""
    if uw.scan_running():
        return empty("지금 처음으로 세고 있다", '<p class="us-m">대화 기록 한 달 치를 읽는다. 보통 1분 안에 끝나고, 끝나면 이 자리에 이슈가 선다.</p>',
                     button(url(), "다시 보기", True))
    return empty("아직 한 번도 세지 않았다", '<p class="us-m">매시 50분에 이 PC의 대화 기록을 센다. 기다리지 않으려면 배치 화면에서 '
                 "「토큰 사용량 모으기」를 지금 실행한다.</p>", button(ui.addr("/batch"), "배치 화면 열기", True))


def _never_real(q):
    """셈 책이 없는 관제소에도 실제 금액 줄은 선다(API 만 쓰면 `_never` 만 보인다). 기간은 `Page` 와 같게 짓는다.
    이슈 DB 를 못 열면 빈 글."""
    if not plugin_registry.FRAGMENTS.get("usage.real"):
        return ""
    try:
        conn = tracker.connect()
        try:
            default = int(defaults.get(conn, "usage.period", auth.acting_user()))
        finally:
            conn.close()
    except sqlite3.Error:
        return ""
    q = _read(q, default)
    if q["tab"] and not q["issue"]:
        return ""
    since, until = uw.window(uw._now(), None if q["days"] == ALL else q["days"])[:2]
    return real_line(since, until, q["issue"], _label(q["days"]))


def _broken(error):
    return empty("모아 둔 자료를 못 열었다", f'<p class="us-m">사용량이나 이슈 자료를 읽다가 오류가 났다({esc(error)}). 다시 세도 같으면 조수에게 맡긴다.</p>',
                 button(ui.addr("/batch"), "배치 화면 열기", True))


def _body(q, token=""):
    """(제목, 본문, 폰 뒤로 단추의 갈 곳) — 갈 곳은 상세일 때만 `(앱 주소, 이름)` 이고 그 밖은 None(단계 지도의 부모)."""
    title, back = TITLE, None
    try:
        book = uw.open_book()
        if book is None:
            return title, _never_band(token) + _never_real(q) + _never(), back
        with book:
            page = Page(book, q, token)
            if page.iid:
                title, back = DETAIL_TITLE, page.parent()
            if not page.scan["at"]:
                real = page.real() if page.iid or not page.q["tab"] else ""
                return title, _never_band(token) + real + _never(), back
            return title, page.render(), back
    except sqlite3.Error as e:
        return title, _broken(e), back


def handle_clear():
    """`POST /usage/clear`(토큰·확인은 부르는 쪽이 본다) → (200, HTML). 성공이든 실패든 결과 한 장과 팀 탭으로 가는 길이다."""
    ok, line = usageshare.clear()
    body = empty("올린 것을 지웠다" if ok else "못 지웠다", f'<p class="us-m">{esc(line)}</p>', button(url(tab="team"), "팀 탭으로", True))
    return 200, ui.page(TITLE, f'<style>{ui.USAGE_CSS}{ui.PACE_CSS}</style><div class="us">{body}</div>', active=home()[0])


def pace_back(raw):
    """POST 뒤 돌아갈 앱 주소(판단 40, D10) — 경로가 정확히 `/usage`·`/infra/claude` 인 앱 주소만 받고(`tab=`·`days=` 는 남는다),
    아니면 `/usage`. 둘 다 끝에 `#pace`. 바깥 주소·`//`·역슬래시·제어 문자(줄바꿈 포함)는 접는다(`Location` 헤더로 나간다)."""
    raw = raw or ""
    try:
        p = urlsplit(raw)
    except ValueError:
        return PATH + "#pace"
    if p.scheme or p.netloc or p.path not in (PATH, "/infra/claude") or any(c == "\\" or ord(c) < 32 or ord(c) == 127 for c in raw):
        return PATH + "#pace"
    return p.path + (f"?{p.query}" if p.query else "") + "#pace"


def handle_pace(form, now=None):
    """`POST /usage/pace`(토큰·출처 머리는 부르는 쪽이 본다) → `(303, 갈 앱 주소)` 또는 `(400, 글)`.
    `level` 은 `pace.SETTINGS` 다섯, `why=undo` 면 까닭 「되돌림」. 같은 값이면 줄 없이 그대로 303. 팀이 잠근 칸이면 `409` 와 글 한 줄."""
    level = (form.get("level") or [""])[0]
    if level not in pace.SETTINGS:
        return 400, "처리량 단계 값이 틀렸다"
    why = pace.UNDO_WHY if (form.get("why") or [""])[0] == PACE_UNDO else pace.HAND_WHY
    conn = tracker.connect()
    try:
        pace.choose(conn, level, now=time.time() if now is None else now, why=why)
    except defaults.Locked:
        return 409, "팀이 잠갔다"
    finally:
        conn.close()
    return 303, pace_back((form.get("back") or [""])[0])


def pace_part(back, token):
    """고른 뒤 `web/pace.js` 가 갈아 끼울 조각만(이슈 #20541) — `back` 이 한도 화면이면 그 한 줄과 판, 아니면 처리량 띠. 화면 전체는 셈
    캐시(`usagewin._minute`)가 분마다 비어 그때마다 기간 일곱 벌을 다시 센다 — 띠는 그 셈을 안 쓰니 여기서는 세지 않는다."""
    back = back.removesuffix("#pace")
    if urlsplit(back).path != PATH:
        return pace.limit_line()
    book = uw.open_book()
    if book is None:
        return _never_band(token)
    with book:
        return pace_band_html(book.tracker, book.now, token, back, tok=book.token_speed)


def render_page(q, token=""):
    """`GET /usage` → (상태, HTML). 센 적이 없거나 자료를 못 열어도 200 이고 까닭이 화면에 선다."""
    title, body, back = _body(q, token)                                # 토큰은 팀 탭 지우기 확인 폼이 싣는다
    acts = pace.LIMIT_ACTS if 'data-pact="pace"' in body else ()     # 처리량 띠가 선 화면만 「이 화면」 칸과 스크립트(판단 42)
    js = f'<script>{ui.PACE_JS}</script>' if acts else ''
    return 200, ui.page(title, f'<style>{ui.USAGE_CSS}{ui.PACE_CSS}</style><div class="us">{body}</div>{js}', active=home()[0], back=back,
                        acts=acts)
