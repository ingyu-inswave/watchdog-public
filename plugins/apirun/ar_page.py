"""API 모델 화면(이슈 #20686) — 계정 화면의 카드(`accounts_section`), 자세히 `/infra/api`, `/usage` 의 실제 금액 한 줄(`usage_real`),
설정 화면 「API 모델」 카드의 서버 줄과 곁글(`settings_card`, 이슈 #20731).

결정은 시안의 `specs/2026-12-24-api-cost-20686-mockups/decisions.md` 가 정한다. 금액은 장부(`ar_ledger`), 남은 한도는 `ar_limit`, 서버는
사이트 설정(`ar_conf`)에서 읽는다. 화면에서는 「곳」을 「API 서버」라 부른다.

- **그리는 길은 네트워크를 타지 않는다.** 마지막 한도(`ar_limit.last`)로 그리고, 카드가 제 조각(`/fragment/api-models`)으로 새 값을 받는다.
- 서버가 지금 답하는지(`ar_alive`)는 설정 카드만 잰다. 그것도 조각에서 잰다.
- **모르는 금액은 0달러가 아니다**: 금액 글은 `money`, 그 아래 덧글은 `source` 하나로 짓는다. 값이 없는 칸은 「모름」과 「안 불렀다」뿐이다.
- **짧은 부름은 세션이 아니다**(이슈 #20643): `sid` 가 `short:<무엇>` 인 줄은 이슈나 세션을 찾지 않고 「짧은 호출」로 모은다. 합계에는 한 번 든다.
- 장부를 못 읽으면 금액만 「모름」이고 서버와 한도는 남는다.
- 키, 키의 이름표, 키의 누계는 어디에도 싣지 않는다(뒤의 둘은 `ar_limit` 이 버린다).
"""
import contextlib
import math
import sqlite3
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone

import ar_alive
import ar_conf
import ar_day
import ar_ledger
import ar_limit
import ar_rest
import ar_set
import ar_state
import driver
import tracker
import ui
import usage_page as up
import usagecalc as uc

PATH, FRAG, ACCOUNTS = "/infra/api", "/fragment/api-models", "/infra/claude"
TITLE = "API 모델"
TOP = 5                                     # 「이슈마다」에 이름을 적는 수
ANCHOR = "api-models"
WHY = (("norate", "단가를 안 적었다"), ("cut", "중간에 끊겼다"), ("fail", "실패했다"), ("nousage", "사용량을 안 줬다"))
SHORTS = {"triage": "이슈 분류", "summary": "이슈 요약", "names": "전체 지도 이름"}      # 짧은 부름이 시킨 일. 여기 없는 것은 온 이름 그대로다
EXAMPLE = """[plugins.apirun.places.openrouter]
base_url = "https://openrouter.ai/api/v1"
models = ["모델 이름"]
key_file = "~/key-openrouter"
"""

esc = ui.esc


def _now():
    """화면의 지금(이 머신의 현지 시각, 시간대 없음)."""
    return datetime.now()


# ── 글 ──────────────────────────────────────────────────

def _z(when):
    """현지 시각 → 장부의 UTC 글."""
    return when.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _first(now, back=0):
    """`back` 달 앞 달의 1일 0시(음수면 뒤 달)."""
    n = now.year * 12 + now.month - 1 - back
    return datetime(n // 12, n % 12 + 1, 1)


def month(now, back=0):
    """`back` 달 앞 달의 (시작, 끝) — 장부가 쓰는 UTC 글. 경계는 이 머신의 현지 1일 0시다."""
    return _z(_first(now, back)), _z(_first(now, back - 1))


def money(b):
    """`Bucket` 의 금액 글. 모르는 부름이 섞이면 「이상」이고, 그때는 센트 밑을 버린다 — 아는 것보다 많이 적으면 「이상」이 거짓이다."""
    if b.usd is None:
        return "모름"
    if b.calls > b.known:
        return f"${math.floor(round(b.usd * 100, 6)) / 100:,.2f} 이상"       # 이진 소수의 11.09999… 는 11.10 이다
    return "1센트 밑" if 0 < b.usd < .01 else f"${b.usd:,.2f}"


def source(b):
    """금액이 어디서 왔나. 아는 것이 없으면 모르는 까닭이다."""
    if not b.known:
        why = [(getattr(b, k), word) for k, word in WHY if getattr(b, k)]
        return f"{b.calls:,}번 · {why[0][1]}" if len(why) == 1 else " · ".join(f"{n:,}번은 {word}" for n, word in why)
    src = "실제 청구액과 단가로 계산한 값" if b.bill and b.rate else "실제 청구액" if b.bill else "단가로 계산한 값"
    return src + (f" · {b.calls - b.known:,}번은 모름" if b.calls > b.known else "")


def _paid(b, tail="냈다"):
    """금액 글을 문장의 끝으로 — 「$1.74를 냈다」, 「1센트 밑으로 냈다」."""
    m = money(b)
    return f"{m}으로 {tail}" if m == "1센트 밑" else f"{m}{up.josa(m, '을', '를')} {tail}"


def _cap(v):
    """한도 — 딱 떨어지면 센트를 뗀다."""
    return f"${v:,.2f}".removesuffix(".00")


def _shorts(rows):
    """짧은 부름들을 시킨 일마다 — `[(일, Bucket)]`, 많이 쓴 차례."""
    by = {}
    for b in rows:
        if what := ar_ledger.short_what(b.sid):
            by.setdefault(SHORTS.get(what, what), []).append(b)
    return sorted(((k, ar_ledger.total(v)) for k, v in by.items()), key=lambda kv: (_rank(kv[1]), kv[0]))


# ── 읽기 ────────────────────────────────────────────────

class Facts:
    """한 번 그리는 데 쓰는 것. `rows`(고른 달)와 `today` 는 `Bucket` 목록이고 장부를 못 읽었으면 None 이다. `ask` 면 한도를 새로 받는다. `alive` 면
    서버가 답하는지도 본다(`seen` 에 물을 서버마다, 모르면 None. 새로 묻는 것은 `ask` 일 때뿐이다)."""

    def __init__(self, back=0, ask=False, force=False, alive=False):
        self.now, self.back, self.asked = _now(), back, ask
        self.word = "지난달" if back else "이번 달"
        self.places = ar_conf.places()
        asks = [p for p in self.places if ar_limit.asks(p)]
        up = [p for p in self.places if alive and not p.why_off and not ar_rest.resting(p.name)]
        if ask and asks + up:
            with ThreadPoolExecutor(len(asks + up)) as pool:    # 하나가 시한(10초)을 다 써도 나머지가 줄을 서지 않게
                seen = pool.map(ar_alive.fresh, up)
                got, seen = list(pool.map(lambda p: ar_limit.fresh(p, force=force), asks)), list(seen)
        else:
            got, seen = [ar_limit.last(p) for p in asks], [ar_alive.last(p) for p in up]
        self.day = ar_day.read()[1]
        self.limits = {p.name: x for p, x in zip(asks, got)}    # 묻는 서버만. 물어본 적이 없으면 None
        self.alive, self.seen = alive, {p.name: x for p, x in zip(up, seen)}
        self.on, self.rows, self.today, self.earlier, self.told = True, None, None, False, {}
        self.issues, self.gone, self.loose, self.shorts = [], (0, None), None, []
        with contextlib.suppress(sqlite3.Error), contextlib.closing(tracker.connect()) as conn:
            self.on = "api" in driver.enabled(conn)
            since, until = month(self.now, back)
            rows = ar_ledger.read(conn, since, until)
            self.today = [] if back else ar_ledger.read(conn, _z(self.now.replace(hour=0, minute=0, second=0, microsecond=0)), until)
            self.earlier = not rows and not back and bool(ar_ledger.read(conn, *month(self.now, 1)))
            self.rows = rows

    def details(self):
        """자세히에만 쓰는 것 — 토큰을 준 부름 수, 이슈마다의 합, 짧은 부름(`shorts`). 이슈를 지워도 세션 행은 남으므로 지운 이슈의 몫을 이슈에 안
        붙은 것과 가른다(`gone` 은 (이슈 수, 합), `loose` 는 합. 없으면 합이 None). 못 읽으면 장부를 못 읽은 것으로 친다."""
        if not self.rows:
            return
        try:
            with contextlib.closing(tracker.connect()) as conn:
                self.told = {tuple(r[:2]): tuple(r[2:]) for r in conn.execute(
                    "SELECT place, model, COUNT(tok_in), COUNT(tok_cached), COUNT(tok_out) FROM llm_call WHERE at >= ? AND at < ? "
                    "GROUP BY place, model", month(self.now, self.back))}
                shared, by, gone, loose = uc.Shared(), {}, [], []
                dead = {}
                self.shorts = _shorts(self.rows)
                for b in self.rows:
                    if ar_ledger.short_what(b.sid):
                        continue
                    who = ar_state.payer(b.sid)             # 일꾼이 쓴 돈은 부른 세션의 이슈에 붙는다
                    if (iid := _issue_of(conn, shared, who)) is not None:
                        by.setdefault(iid, []).append(b)
                        continue
                    if who not in dead:
                        dead[who] = driver.issue_of(who) or _dead_issue(conn, who[:8])
                    (loose if dead[who] is None else gone).append(b)
                self.issues = [(iid, shared.name(conn, iid)[0], ar_ledger.total(bs)) for iid, bs in by.items()]
                self.gone = len({dead[ar_state.payer(b.sid)] for b in gone}), ar_ledger.total(gone) if gone else None
                self.loose = ar_ledger.total(loose) if loose else None
        except sqlite3.Error:
            self.rows = self.today = None

    def of(self, name):
        """그 서버의 (고른 달, 오늘) 합. 장부를 못 읽었으면 둘 다 None."""
        if self.rows is None:
            return None, None
        return tuple(ar_ledger.total(b for b in bs if b.place == name) for bs in (self.rows, self.today))


def _issue_of(conn, shared, who):
    """`who`(`ar_state.payer`)가 쓴 돈이 붙을 산 이슈의 번호, 없으면 None."""
    if iid := driver.issue_of(who):
        return iid if conn.execute("SELECT 1 FROM issue WHERE id=?", (iid,)).fetchone() else None
    r = shared.primary(conn, who[:8])
    return r["issue_id"] if r else None


def _dead_issue(conn, bg):
    """세션이 붙었던 지운 이슈의 번호. 붙은 적이 없거나 하나라도 살아 있으면 None. 부르는 것은 주 이슈가 없는 세션 몇뿐이라 하나씩 묻는다."""
    ids = [r[0] for r in conn.execute("SELECT DISTINCT issue_id FROM issue_session WHERE bg_id = ? ORDER BY issue_id", (bg,))]
    alive = any(conn.execute("SELECT 1 FROM issue WHERE id=?", (i,)).fetchone() for i in ids)
    return None if alive or not ids else ids[0]


def _rank(b):
    """금액 큰 순. 모르는 것은 뒤이고, 같으면 많이 부른 순."""
    return b.usd is None, -(b.usd or 0), -b.calls


# ── 서버 한 행 ──────────────────────────────────────────

def _st(icon, word, tone="", tip=""):
    return f'<span class="am-st{" am-" + tone if tone else ""}"{ui.tip(tip)}>{ui.icon(icon)}{word}</span>'


def _clock(at):
    return f"{datetime.fromtimestamp(at):%H:%M}"


def _state(p, x, on, asked=False, seen=None, spent=""):
    """지금 이 서버에 맡길 수 있나를 한 낱말로 — 겹치면 키(설정), 꺼 둠, 한도, 하루 금액, 쉼, 응답, 맥락의 차례로 하나만(판단 12). `asked` 는 응답을 재는
    화면인가이고 `seen` 은 잰 것(`ar_alive.Seen`, 아직이면 None), `spent` 는 오늘 쓸 돈을 다 써 안 부르는 까닭(`ar_day.why`)이다."""
    if p.off_kind == "key":
        return _st("warning", "키 없음", "warn")
    if p.why_off:
        return _st("warning", "설정 고칠 것", "warn")
    if not on:
        return _st("pause_circle", "꺼 둠")
    if x and x.left is not None and x.left <= 0:
        return _st("block", "한도 다 씀", "danger")
    if spent:
        return _st("block", "하루 금액 다 씀" if spent.startswith("오늘") else "하루 금액 0달러", "danger", tip=spent)
    if ar_rest.resting(p.name):
        return _st("hourglass_top", "쉬는 중", "warn")
    if seen and not seen.ok:
        return _st("cloud_off", "키 거절됨" if seen.code == 401 else "응답 없음", "danger")
    if ar_conf.short_only(p):
        return _st("warning", "맥락이 작음", "warn")
    if asked:
        return (_st("check_circle_outline", "응답함", tip="1분 안에 서버의 모델 목록을 불러 답을 받았다") if seen
                else '<span class="am-st" data-am-wait="응답을 못 쟀다">확인하는 중…</span>')
    return _st("check_circle_outline", "쓸 수 있음", tip="API 모델이 켜져 있고 키를 읽었고 아는 한도가 남았다. 서버가 지금 응답하는지는 재지 않는다")


def _models(names):
    return ", ".join(names[:2]) + (f" 외 {len(names) - 2}개" if len(names) > 2 else "")


def _meta(p, seen=None):
    if p.off_kind == "key":
        return f"{p.key_file}에 키를 넣고 권한을 600으로 둔다"
    if p.why_off:
        return p.why_off
    end = ar_rest.resting(p.name)
    more = (f"{_clock(end)}까지 쉰다" if end else "", seen.why if seen else "",
            f"맥락이 {p.context:,}토큰이라 짧은 호출만 맡는다. 세션은 {ar_conf.SESSION_MIN:,}토큰부터다" if ar_conf.short_only(p) else "")
    return " · ".join(filter(None, ("키 있음" if p.key_file else "키 필요 없음", _models(p.models), *more)))


def _refill(x, now):
    if not x.reset:
        return "다시 안 찬다"
    at = ar_limit.refill_at(x, now.timestamp())
    return f"{at.month}월 {at.day}일 {at:%H:%M}에 다시 찬다" if at else ""      # 모르는 주기는 말하지 않는다


def _limit(p, x, now):
    """「키에 남은 한도」 칸. 값이 없으면 까닭을 글로 말한다."""
    fine = lambda t: f'<span class="am-fine">{t}</span>'
    if not ar_limit.asks(p):
        if not p.key_file:
            return fine("키를 안 쓴다")
        if p.why_off and ar_limit.asks(p._replace(key="-")):       # 고치면 물을 서버다
            return fine("키를 넣으면 보인다" if p.off_kind == "key" else "설정을 고치면 보인다")
        return fine("한도를 안 알려 준다")
    if x is None:
        return '<span class="am-fine" data-am-wait>읽는 중…</span>'
    why = {"TimeoutError": "시한 초과"}.get(x.why, x.why)
    if not x.at:
        return fine("한도를 못 읽었다") + f"<small>{esc(why)}</small>"
    pct, old = ar_limit.used_pct(x), ""
    if x.why:
        when = datetime.fromtimestamp(x.at)
        old = (f'<small class="am-old"{ui.tip(f"{why} — {when:%m-%d %H:%M}에 읽은 값")}>{ui.icon("history")}'
               f"<span>{_age(x, now)} 값 · 새로 못 읽었다</span></small>")
    tail = lambda t: " · ".join(filter(None, (t, _refill(x, now))))
    if x.total is None:
        return fine("한도가 없다") + old
    cap = _cap(x.total)
    if x.left is None:
        return fine(f"한도 {cap} · 남은 값은 모른다") + old
    if x.left <= 0:
        spent = tail(f"모두 합쳐 {cap}{up.josa(cap, '을', '를')} 다 썼다")
        return f'<b class="am-danger">$0</b><small class="am-danger">{spent}</small>{old}'
    left = "1센트 밑" if x.left < .01 else f"${x.left:,.2f}"
    used = tail(f"모두 합쳐 {cap}의 {pct}%를 썼다")
    used = (f'<small class="am-old am-warn">{ui.icon("warning")}<span>{used}</span></small>' if pct >= ar_limit.WARN_PCT
            else f"<small>{used}</small>")
    return f'<b{" class=am-mute" if x.why else ""}>{left}</b>{used}{old}'


def _age(x, now):
    return up.ago(max(0, int(now.timestamp() - x.at) // 60))


def _amount(b):
    """금액 칸 — 못 읽었으면(None) 「모름」, 안 불렀으면 「안 불렀다」."""
    if b is None:
        return '<span class="am-mute">모름</span>'
    return money(b) if b.calls else '<span class="am-mute">안 불렀다</span>'


def _row(f, name, state, meta, limit, off=False):
    b, today = f.of(name)
    called = b is not None and b.calls
    amount = f"<b>{money(b)}</b><small>{source(b)}</small>" if called else _amount(b)
    now = f'<small class="am-only">오늘 {_amount(today)}</small>' if called and not f.back else ""
    day = "" if f.back else f'<div class="am-r am-td">{_amount(today)}</div>'
    return (f'<div class="am-row am-gr{" am-off" if off and b is not None and not called else ""}" data-place="{esc(name)}">'
            f'<div class="am-id"><div class="am-nm"><b>{esc(name)}</b>{state}</div><small>{esc(meta)}</small></div>'
            f'<div class="am-r"><small class="am-lab">{f.word} 내가 쓴 돈</small>{amount}{now}</div>{day}'
            f'<div class="am-r"><small class="am-lab">키에 남은 한도</small>{limit}</div></div>')


def _rows(f):
    # 설정 카드는 꺼 두었어도 서버의 상태를 보인다. 꺼 둔 것은 줄 위의 글이 말한다
    out = [_row(f, p.name, _state(p, f.limits.get(p.name), f.on or f.alive, f.alive, f.seen.get(p.name), ar_day.why(p, f.day)), _meta(p, f.seen.get(p.name)),
                _limit(p, f.limits.get(p.name), f.now), p.off_kind == "key") for p in f.places]
    here = {p.name for p in f.places}
    for name in sorted({b.place for b in f.rows or ()} - here):         # 설정에서 지워도 나간 돈은 합계에 남는다
        models = sorted({b.model for b in f.rows if b.place == name})
        out.append(_row(f, name, _st("info", "설정에 없음"), _models(models), '<span class="am-fine">설정에 없어 못 읽는다</span>'))
    return "".join(out)


# ── 카드 ────────────────────────────────────────────────

def _reread():
    return f'<a class="btn sm ghost" href="" data-keep-label="next">{ui.icon("refresh")} 다시 읽기</a>'


def _error():
    return (f'<div class="am-err">{ui.icon("report_problem")}<p>쓴 돈의 기록을 못 열어 금액을 모른다. 키와 남은 한도는 지금 값이다.</p>'
            f'{_reread()}</div>')


def _paused():
    return (f'<div class="am-next">{ui.icon("pause_circle")}<p><b>API 모델이 꺼져 있다.</b> 새 세션은 모두 Claude로 뜬다. '
            "설정의 「쓸 구동기」를 「둘 다」로 바꾸면 켜진다.</p>"
            f'<a class="btn sm ghost am-wide" href="{ui.addr("/settings?at=driver.on")}">설정에서 켜기</a></div>')


def _no_place():
    return ('<div class="am-next"><p>적어 둔 API 서버가 없다. 사이트 설정에 서버를 하나씩 적으면 여기에 선다.</p>'
            f'<button type="button" class="btn sm ghost am-wide" data-am-copy="{esc(EXAMPLE)}">{ui.icon("content_copy")} 설정 예시 복사</button></div>')


def _when(f):
    """한도를 읽은 때 — 여럿이면 가장 묵은 것. 한도를 묻는 서버가 없으면 빈 글."""
    if not f.limits:
        return ""
    got = [x for x in f.limits.values() if x and x.at]
    if got:
        return f"한도 {_age(min(got, key=lambda x: x.at), f.now)}"
    return "한도 못 읽음" if any(f.limits.values()) else "한도 읽는 중…"


def _refills(f):
    """다 쓴 뒤에 어떻게 되나 — 한도를 아는 서버마다 한 줄(자세히에만)."""
    out = ""
    for name, x in f.limits.items():
        if not x or x.total is None:
            continue
        at = _refill(x, f.now)
        out += (f"<p>{esc(name)}의 한도는 달마다 다시 차지 않는 총액이다. 다 쓰면 나도 멎고, 키를 관리하는 사람이 한도를 올려야 다시 쓴다.</p>"
                if not x.reset else f"<p>{esc(name)}의 한도를 다 쓰면 나도 멎는다.{f' {at}.' if at else ''}</p>")
    return out


def _columns(f):
    return (f'<div class="am-ch am-gr" aria-hidden="true"><span>API 서버</span><span class="am-r">{f.word} 내가 쓴 돈</span>'
            + ("" if f.back else '<span class="am-r">오늘</span>') + '<span class="am-r">키에 남은 한도</span></div>')


def _section(f, view):
    """서버 카드 한 장. `view` 는 `card`(계정 화면) 나 `detail`(자세히) — 골격과 조각이 같은 함수를 쓴다. 뿌리는 하나다(`JS` 가 첫 요소만 갈아 끼운다)."""
    card = view == "card"
    url = f"{FRAG}?view={view}" + ("&m=prev" if f.back else "")
    n = len(f.places)
    sums = ar_ledger.total(f.rows or ())
    bits = " · ".join(filter(None, (f"서버 {n}개" if card and n else "", _when(f))))
    again = (f'<button type="button" class="am-ib" data-nav-item data-key="am-refresh" data-pact="am-refresh" aria-label="남은 한도 다시 읽기"'
             f'{ui.tip("남은 한도 다시 읽기")} data-am-get="{esc(ui.addr(url + "&fresh=1"))}">{ui.icon("refresh")}</button>') if f.limits else ""
    head = ""
    if card and f.rows:
        lost = sums.calls - sums.known
        head = (f'<span class="am-sum">{f.word} 내가 쓴 돈 <b>{money(sums)}</b>'
                + (f' <span class="am-fine">{lost:,}번은 금액 모름</span>' if lost else "") + "</span>")
    elif card and f.rows is None:
        head = f'<span class="am-sum">{f.word} 내가 쓴 돈 <b>모름</b></span>'
    rows = _rows(f)
    table = (f'{_columns(f)}{rows}'
             '<div class="am-ft am-fine"><p>쓴 돈은 이 관제소를 거친 호출만 센 내 몫이다. 같은 키를 다른 사람이 쓴 몫과 관제소 밖에서 쓴 몫은 들어 있지 않다. '
             f'남은 한도는 그 키를 쓰는 모두의 것이다.</p>{"" if card else _refills(f)}</div>') if rows else ""
    link = (f'<a class="am-go" data-nav-item data-key="am-go" href="{ui.addr(PATH)}">모델과 이슈마다 보기{ui.icon("chevron_right")}</a>'
            if card and (f.rows or f.earlier) else "")
    # `data-frag` 를 쓰지 않는다 — 그 길은 못 받으면 이미 그린 금액까지 오류 글로 갈아 끼운다(web/frag.js)
    wait = f' data-am-first="{esc(ui.addr(url))}"' if f.limits and not f.asked else ""
    name = TITLE if card else f"API 서버 {n}개" if n else "API 서버"
    return (f'<section class="card am-card{" am-prev" if f.back else ""}" id="{ANCHOR}" tabindex="-1" aria-labelledby="am-h"{wait}>'
            f'<div class="am-lh"><h2 id="am-h">{name}</h2><span class="am-fine" data-am-when>{bits}</span>{again}<span class="am-sp"></span>{head}</div>'
            + (_no_place() if not n else "" if f.on else _paused()) + (_error() if card and f.rows is None else "") + table + link + "</section>")


# ── 설정 화면의 카드 ────────────────────────────────────

def _set_section(f, place, model):
    """설정 카드의 서버 줄. 모델을 안 고른 세션이 안 뜰 때는 그 까닭이 맨 위다. `_section` 처럼 골격과 조각이 함께 쓴다."""
    why = ar_set.choose(f.places, place, model)[1] if f.places else ""
    warn = f'<div class="am-err">{ui.icon("report_problem")}<p>모델을 안 고른 API 세션이 안 뜬다. {esc(why)}</p></div>' if why else ""
    rows = _rows(f)
    ask = f' data-am-first="{esc(ui.addr(FRAG + "?view=set"))}"' if (f.limits or f.seen) and not f.asked else ""
    return (f'<div class="am-card am-set"{ask}>{warn}{"" if f.places else _no_place()}{"" if f.on else _paused()}'
            f'{_columns(f) + rows if rows else ""}</div>')


def _daily_note(f):
    """「하루 금액」 칸 밑 — 이 금액으로 못 막는 것."""
    if f.today is None:
        return '<div class="meta">쓴 돈의 기록을 못 열어 오늘 쓴 돈을 모른다</div>'
    out, t = "", ar_ledger.total(f.today)
    if n := t.calls - t.known:
        out += f'<div class="meta">오늘 금액을 모르는 호출 {n:,}번은 여기에 안 들어간다</div>'
    # `openrouter.ai` 는 청구액을 준다. 다른 서버는 불러 봐야 안다
    lost = [p.name for p in f.places if not (p.why_off or {"in", "out"} <= set(p.price) or ar_limit.asks(p) or f.of(p.name)[0].bill)]
    if lost:
        out += (f'<div class="meta">{esc(", ".join(lost))}: 단가를 안 적었고 청구액을 받은 적도 없어 이 금액으로 못 막는다. '
                "사이트 설정에 price를 적으면 센다</div>")
    return out


def settings_card(group, key, vals):
    """조각 자리 `settings.card` — 설정 카드 「API 모델」의 서버 줄(카드 머리)과 「하루 금액」 칸의 곁글."""
    if group != ar_set.GROUP or key not in ("", "api.daily_usd"):
        return ""
    if key:
        return _daily_note(Facts())
    return f'{CSS}<div class="am" data-am-host>{_set_section(Facts(alive=True), vals["api.place"], vals["api.model"])}</div>{JS}'


# ── 자세히 ──────────────────────────────────────────────

def _why(rows):
    """빼고 센 부름의 까닭 한 문장."""
    b = ar_ledger.total(rows)
    lost = b.calls - b.known
    if not lost:
        return ""
    parts = []
    if b.norate:
        names = ", ".join(sorted({r.place for r in rows if r.norate}))
        parts.append(f"{b.norate:,}번은 {esc(names)}에 단가를 안 적어서")
    rest = [w for k, *w in (("cut", "끊기거나", "끊겨서"), ("fail", "실패하거나", "실패해서"), ("nousage", "사용량을 안 주거나", "사용량을 안 줘서"))
            if getattr(b, k)]
    if rest:
        parts.append(f"{lost - b.norate:,}번은 " + " ".join([w[0] for w in rest[:-1]] + [rest[-1][1]]))
    free = " 돈이 안 드는 서버는 단가를 0으로 적으면 $0으로 센다." if b.norate else ""
    return f'<p class="am-fine">금액을 모르는 호출 {lost:,}번은 빼고 셌다. {", ".join(parts)}다.{free}</p>'


def _lead(f):
    today = ""
    if not f.back:
        t = ar_ledger.total(f.today)
        today = "<p>" + ("오늘은 안 불렀다." if not t.calls else "오늘 쓴 돈은 모른다." if t.usd is None else f"오늘은 {_paid(t, '썼다')}.") + "</p>"
    return (f'<section class="card am-card am-lead"><h2 class="am-fine">{f.word} 내가 쓴 돈</h2><p class="am-big">{money(ar_ledger.total(f.rows))}</p>'
            f"{today}{_why(f.rows)}</section>")


def _table(title, head, body, foot=""):
    ths = "".join(f'<th scope="col"{" class=am-r" if i else ""}>{h}</th>' for i, h in enumerate(head))
    return (f'<section class="card am-card"><div class="am-lh"><h2>{title}</h2></div><table><thead class="am-hr"><tr>{ths}</tr></thead>'
            f"<tbody>{body}</tbody></table>{foot}</section>")


def _by_model(f):
    groups = {}
    for b in f.rows:
        groups.setdefault((b.place, b.model), []).append(b)
    body = ""
    for (place, model), b in sorted(((k, ar_ledger.total(v)) for k, v in groups.items()), key=lambda kv: (_rank(kv[1]), kv[0])):
        told = f.told.get((place, model), (0, 0, 0))
        tin, cached, out = (up.tokn(v) if n else "모름" for v, n in zip((b.tok_in, b.tok_cached, b.tok_out), told))
        cells = "".join(f'<td class="am-r am-w">{v}</td>' for v in (f"{b.calls:,}", tin, cached, out))
        body += (f'<tr><th scope="row"><b>{esc(model)}</b><small>{esc(place)}</small>'
                 f'<small class="am-only">{b.calls:,}번 · 입력 {tin} · 캐시 {cached} · 출력 {out}</small></th>{cells}'
                 f'<td class="am-r am-m"><b>{money(b)}</b><small>{source(b)}</small></td></tr>')
    return _table("모델마다", ("모델", "부른 수", "입력", "캐시", "출력", "금액"), body,
                  '<div class="am-ft am-fine"><p><b>실제 청구액</b>은 서버가 응답에 실어 준 금액이다. <b>단가로 계산한 값</b>은 서버가 금액을 안 알려 줘서 '
                  "토큰에 사이트 설정의 단가를 곱한 것이고, 실제 청구와 다를 수 있다.</p></div>")


def _by_issue(f):
    def line(name, small, b, only=""):
        return (f'<tr><th scope="row">{name}<small>{small}<span class="am-only">{only}{b.calls:,}번</span></small></th>'
                f'<td class="am-r am-w">{b.calls:,}</td><td class="am-r am-m"><b>{money(b)}</b></td></tr>')
    mine = sorted(f.issues, key=lambda x: (_rank(x[2]), x[0]))
    body = "".join(line(f'<a data-nav-item data-key="am-i{iid}" href="{ui.base()}/issues/{iid}">{esc(title) or f"이슈 #{iid}"}</a>', f"#{iid}", b, " · ")
                   for iid, title, b in mine[:TOP])
    if mine[TOP:]:
        body += line(f"그 밖 이슈 {len(mine) - TOP}건", "", ar_ledger.total(b for _i, _t, b in mine[TOP:]))
    n, gone = f.gone
    if gone:
        body += line("지운 이슈에서 부른 것", f"이슈 {n}건", gone, " · ")
    if f.shorts:
        what = " · ".join(f"{esc(name)} {b.calls:,}번 {money(b)}" for name, b in f.shorts)
        body += line("짧은 호출", what, ar_ledger.total(b for _n, b in f.shorts), " · 모두 ")
    if f.loose:
        body += line("이슈 없이 부른 것", "이슈에 안 붙은 세션", f.loose, " · ")
    return _table("이슈마다", ("이슈", "부른 수", "금액"), body)


def _detail(f, stands):
    f.details()
    first = _first(f.now, f.back)
    last = _first(f.now, f.back - 1) - timedelta(days=1)
    when = f"{up.day(first)}부터 " + (f"{up.day(last)}까지" if f.back else "지금까지")
    tabs = "".join(f'<a href="{ui.addr(PATH + q)}"{" aria-current=true" if on else ""}>{name}</a>'
                   for q, name, on in (("", "이번 달", not f.back), ("?m=prev", "지난달", f.back)))
    out = "" if stands else f'<a class="am-back" href="{ui.addr(ACCOUNTS)}">{ui.icon("chevron_left")}{esc(ui.screen_name(ACCOUNTS, "Claude 계정"))}</a>'
    out += (f'<div class="am-tools"><div role="navigation" class="am-seg" aria-label="기간">{tabs}</div><p class="am-fine">{when}</p></div>')
    none = f'<section class="card am-card am-one"><p>{f.word}에는 API 모델을 부르지 않았다.</p></section>'
    if f.rows == [] and f.back:
        return out + none
    servers = f"<div data-am-host>{_section(f, 'detail')}</div>"
    if f.rows is None:
        return out + f'<section class="card am-card">{_error()}</section>' + servers
    if not f.rows:
        return out + none + servers
    parts = [_lead(f), _by_model(f), _by_issue(f)]
    parts.insert(1 if stands else 3, servers)           # 메뉴에 서는 화면이면 여기가 서버를 처음 보는 자리다(판단 4)
    return out + "".join(parts)


# ── 자리 ────────────────────────────────────────────────

def _back(q):
    return int((q.get("m") or [""])[0] == "prev")


def page(path, q, token=None):
    """`/infra/api` — 자세히. 계정 화면이 메뉴에 서면 그 아래 화면이고, 아니면 이 화면이 그 자리에 선다(`ui.settle_instead`)."""
    stands = PATH not in ui.STANDS
    body = _detail(Facts(_back(q)), stands)
    acts = (("refresh", "한도 다시 읽기", "refresh", "am-refresh"),) if 'data-pact="am-refresh"' in body else ()
    return 200, ui.page(TITLE, f'{CSS}<div class="am">{body}</div>{JS}', active=PATH if stands else ACCOUNTS, acts=acts), None


def fragment(path, q, token=None):
    """`/fragment/api-models?view=card|detail|set` — 한도를 새로 받은 서버 카드. `fresh=1` 은 3분 안이어도 받는다. `set` 은 설정 카드의 서버
    줄이고 서버가 답하는지도 잰다."""
    if (q.get("view") or [""])[0] == "set":
        now = ar_set.values() or ar_set.factory()
        return 200, _set_section(Facts(ask=True, alive=True), now["api.place"], now["api.model"]), None
    view = "detail" if (q.get("view") or [""])[0] == "detail" else "card"
    f = Facts(_back(q) if view == "detail" else 0, ask=True, force=(q.get("fresh") or [""])[0] == "1")
    return 200, _section(f, view), None


def accounts_section(token):
    """조각 자리 `accounts.section` — 계정 화면의 카드, 폰에서만 보이는 부제 뒤 글, 「이 화면」 칸."""
    f = Facts()
    sub = f'<span class="am-ph"> · 아래 API 모델은 이번 달 {money(ar_ledger.total(f.rows))}</span>' if f.rows else ""
    seat = f'<button type="button" data-pact="{ANCHOR}" hidden>{TITLE}</button>'       # 「이 화면」 칸이 대신 누른다 — 카드로 내려간다
    return {"html": f'{CSS}<div class="am" data-am-host>{seat}{_section(f, "card")}</div>{JS}', "sub": sub,
            "acts": ((ANCHOR, TITLE, "memory", ANCHOR),)}


def usage_real(since, until, iid, label):
    """조각 자리 `usage.real` — 그 기간(이나 그 이슈)에 실제로 나간 돈 한 줄. 부른 기록이 없으면 빈 글.
    환산 금액이 없는 화면에도 서므로 「위 금액」이라고 하지 않는다."""
    apart = "환산 금액에는 넣지 않았다."
    try:
        with contextlib.closing(tracker.connect()) as conn:
            rows = ar_ledger.read(conn, *(_z(datetime.fromisoformat(t)) for t in (since, until)))
            if iid is not None:
                shared = uc.Shared()
                bgs = {bg for bg, rs in shared.rows(conn).items() if any(r["issue_id"] == iid for r in rs)}
                rows = [b for b in rows if (who := ar_state.payer(b.sid)) == driver.for_issue(iid)
                        or who[:8] in bgs and _issue_of(conn, shared, who) == iid]
    except sqlite3.Error:
        return '<p class="us-fine">API 모델로 쓴 돈의 기록을 못 열었다. 이 화면의 금액에는 그 돈이 없다.</p>'
    b = ar_ledger.total(rows)
    if not b.calls:
        return ""
    m = money(b)
    if iid is not None:
        said = (f"API 모델을 {b.calls:,}번 불렀는데 실제로 낸 돈은 모른다." if b.usd is None
                else f"API 모델로 실제로 낸 돈은 <b>{m}</b>{up.josa(m, '이다', '다')}({b.calls:,}번).")
        return f"<p>{said} {apart}</p>"
    said = f"API 모델을 {b.calls:,}번 불렀는데 실제로 낸 돈은 모른다." if b.usd is None else f"API 모델로는 실제로 {_paid(b)}."
    if shorts := _shorts(rows):
        few = ar_ledger.total(x for _n, x in shorts)
        m = money(few)
        cost = "금액은 모른다" if few.usd is None else f"{m}{up.josa(m, '이다', '다')}"
        said += f" 그 가운데 짧은 호출({esc(', '.join(n for n, _b in shorts))})이 {few.calls:,}번, {cost}."
    return f'<p class="us-fine">{esc(label)}에 {said} {apart} <a href="{ui.addr(PATH)}">API 모델 보기</a></p>'


def usage_told(conn, bgs):
    """조각 자리 `usage.told` — `bgs`(세션 앞 8자) 가운데 장부에 줄이 있는 것. 그 몫은 `usage_real` 이 말한다. 표가 없으면 빈 집합."""
    try:
        return set(bgs) & {r[0] for r in conn.execute("SELECT DISTINCT substr(sid, 1, 8) FROM llm_call")}
    except sqlite3.OperationalError as e:
        if "no such table" in str(e):
            return set()
        raise


# ── 꼴과 손 ─────────────────────────────────────────────
# 이름은 모두 `am-` 다 — 계정 화면(`ca-`)과 셸의 이름에 부딪치지 않게. 색은 셸 토큰만 쓴다. 카드가 880px 보다 좁으면 두 칸으로 접는다.
CSS = """<style>
.am-ph{display:none}
.am{--am-tap:32px;font-size:calc(14px * var(--uz, 1));line-height:1.5;word-break:keep-all;overflow-wrap:anywhere;font-variant-numeric:tabular-nums}
.am p,.am h2{margin:0}
.am h2{font-size:calc(14px * var(--uz, 1));font-weight:600}
.am b{font-weight:600}
.am .msr{flex:none;font-size:calc(16px * var(--uz, 1));vertical-align:-3px}
.am .am-card{container-type:inline-size;padding:0;margin-bottom:12px;border-radius:12px;scroll-margin:64px 0 88px}
.am .am-card:focus{outline:none}
.am .am-fine{font-size:calc(12px * var(--uz, 1));font-weight:400;color:var(--muted)}
.am-mute{color:var(--muted)}
.am .am-warn{color:var(--warn)}
.am .am-danger{color:var(--danger)}
.am-r{text-align:right}
.am-lh{display:flex;flex-wrap:wrap;align-items:center;gap:0 8px;min-height:48px;padding:8px 16px}
.am-sp{flex:1}
.am-ib{display:inline-flex;align-items:center;justify-content:center;width:var(--am-tap);height:var(--am-tap);padding:0;border:0;border-radius:8px;
  background:none;color:var(--muted);cursor:pointer}
.am-ib:hover{background:var(--surface-2);color:var(--text)}
.am .btn.sm{min-height:var(--am-tap);background:var(--surface);border-color:var(--control-border);display:inline-flex;align-items:center;
  justify-content:center;gap:4px;white-space:nowrap}
.am .btn.sm:hover{background:var(--surface-2)}
.am-gr{display:grid;grid-template-columns:minmax(0,1fr) 184px 80px 272px;gap:0 24px;align-items:start}
.am-prev .am-gr{grid-template-columns:minmax(0,1fr) 184px 272px}
.am-ch{align-items:center;min-height:32px;padding:0 16px;border-top:1px solid var(--border);font-size:calc(12px * var(--uz, 1));color:var(--muted)}
.am-row{min-height:56px;padding:8px 16px;border-top:1px solid var(--border)}
.am small{display:block;font-size:calc(12px * var(--uz, 1));color:var(--muted)}
.am .am-lab,.am .am-only{display:none}
.am-nm{display:flex;flex-wrap:wrap;align-items:center;gap:0 8px}
.am-st{display:inline-flex;align-items:center;gap:4px;font-size:calc(12px * var(--uz, 1));color:var(--muted)}
.am small.am-old{display:flex;gap:4px;align-items:flex-start;justify-content:flex-end}
.am-old .msr{margin-top:2px}
.am-ft{padding:8px 16px;border-top:1px solid var(--border)}
.am-go{display:flex;align-items:center;gap:8px;min-height:48px;padding:0 16px;border-top:1px solid var(--border);color:var(--accent);
  text-decoration:none;border-radius:0 0 12px 12px}
.am-go:hover{background:var(--surface-2)}
.am-go .msr{margin-left:auto;color:var(--muted)}
.am-go:focus-visible,.am-seg a:focus-visible,.am tbody a:focus-visible{outline:2px solid var(--accent);outline-offset:-2px}
.am-next,.am-err{display:flex;flex-wrap:wrap;align-items:center;gap:8px 16px;padding:12px 16px;border-top:1px solid var(--border)}
.am-next p,.am-err p{flex:1 1 240px}
.am-next>.msr{color:var(--muted)}
.am-err{gap:8px;padding:8px 16px;background:var(--danger-bg)}
.am-err>.msr{color:var(--danger)}
.am-card>.am-err:first-child{border-top:0;border-radius:12px}
.am .am-lead{padding:16px}
.am .am-one{padding:12px 16px}
.am-big{font-size:calc(20px * var(--uz, 1));font-weight:600}
.am-back{display:inline-flex;align-items:center;gap:4px;min-height:var(--am-tap);font-size:calc(12px * var(--uz, 1));text-decoration:none}
.am-tools{display:flex;flex-wrap:wrap;align-items:center;gap:8px 12px;margin-bottom:12px}
.am-tools>.am-fine{margin-left:auto}
.am-seg{display:inline-flex;border:1px solid var(--control-border);border-radius:8px;background:var(--surface);overflow:hidden}
.am-seg a{display:flex;align-items:center;justify-content:center;min-height:var(--am-tap);padding:0 12px;color:var(--text);text-decoration:none;
  border-right:1px solid var(--border)}
.am-seg a:last-child{border-right:0}
.am-seg a[aria-current]{background:var(--sel-bg);font-weight:600;box-shadow:inset 0 -2px 0 var(--accent)}
.am table{width:100%;border-collapse:collapse;font-size:inherit}
.am th,.am td{padding:4px 12px;height:48px;border:0;border-top:1px solid var(--border);text-align:left;font-weight:400;vertical-align:middle}
.am thead th{height:32px;font-size:calc(12px * var(--uz, 1));color:var(--muted)}
.am th:first-child,.am td:first-child{padding-left:16px}
.am th:last-child,.am td:last-child{padding-right:16px}
.am th.am-r,.am td.am-r{text-align:right}
.am td.am-w,.am td.am-m>b{white-space:nowrap}
.am tbody tr{position:relative}
.am tbody a{color:inherit;text-decoration:none}
.am tbody a::after{content:'';position:absolute;inset:0}
.am tbody a:hover{text-decoration:underline}
@container (max-width:879px){
  .am-ch{display:none}
  .am-row,.am-prev .am-row{grid-template-columns:minmax(0,1fr) minmax(0,1fr);gap:4px 16px;padding:12px 16px}
  .am-row>.am-id{grid-column:1/3}
  .am-row>.am-r{text-align:left}
  .am small.am-old{justify-content:flex-start}
  .am-row>.am-td,.am-off>.am-r,.am .am-hr,.am .am-w{display:none}
  .am .am-lab,.am small.am-only{display:block}
  .am span.am-only{display:inline}
  .am-sum{flex-basis:100%}
}
@media (pointer:coarse){.am{--am-tap:44px}}
@media (max-width:1179px) and (pointer:coarse){
  .am-ph{display:inline}
  .am .am-wide{width:100%}
  body:has(.top>.stg-back) .am-back{display:none}
}
body.stage .am-back{display:none}
.set-main[data-team] .am,.set-main[data-filtering] .am{display:none}
.am .am-set,.am .am-set>.am-err{margin:0;border-radius:0}
</style>"""

# 다시 읽기는 카드만 갈아 끼운다(`_focusKeep` 이 단추의 초점을 되돌린다). 골격의 첫 읽기도 같은 길이라, 못 받아도(콘솔이 다시 뜨는 중,
# 폰이 끊김) 그린 카드가 남는다.
JS = """<script>(function(){
  /* 자세히에서 브라우저의 뒤로로 돌아오면 나갔던 그 줄에 초점을 준다(판단 19) — 뒤로가 아니게 들어온 화면에서는 옮기지 않는다 */
  var GO='wd:am-go',nav=performance.getEntriesByType('navigation')[0];
  function here(){return location.pathname+location.search;}
  try{
    if(document.querySelector('.am-go')&&sessionStorage.getItem(GO)===here()){
      if(nav&&nav.type!=='navigate')document.querySelector('.am-go').focus({preventScroll:true});
      setTimeout(function(){sessionStorage.removeItem(GO);},3000);      /* 뒤로 온 화면이 캐시본이면 `web/fresh.js` 가 곧 한 번 더 싣는다 */
    }
  }catch(x){}
  function get(el,url){
    var host=el.closest('[data-am-host]');
    if(!host||host.hasAttribute('data-am-busy'))return;
    host.setAttribute('data-am-busy','');
    function say(t){var w=host.querySelector('[data-am-when]');if(w)w.textContent=t;}
    say('한도 읽는 중…');
    fetch(url).then(function(r){if(!r.ok)throw new Error(r.status);return r.text();}).then(function(h){
      var t=document.createElement('template');t.innerHTML=h;
      var n=t.content.firstElementChild,old=host.querySelector('.am-card'),K=window._focusKeep,k=K&&K.key(old);
      if(!n||!n.matches('.am-card'))throw new Error('card');
      old.replaceWith(n);
      if(k)K.restore(n,k);
    }).catch(function(){
      say('한도를 새로 못 읽었다');
      host.querySelectorAll('[data-am-wait]').forEach(function(e){e.textContent=e.getAttribute('data-am-wait')||'한도를 못 읽었다';});
    }).then(function(){host.removeAttribute('data-am-busy');});
  }
  function copy(b){
    var old=b.innerHTML,t=b.getAttribute('data-am-copy');
    (navigator.clipboard?navigator.clipboard.writeText(t):Promise.reject()).then(function(){
      b.textContent='복사됨';setTimeout(function(){b.innerHTML=old;},1500);
    },function(){window.prompt('복사해서 사이트 설정에 붙여 넣는다',t);});
  }
  document.addEventListener('click',function(e){
    var b=e.target.closest&&e.target.closest('[data-am-get],[data-am-copy],.am-back,.am-go,.am>[data-pact]');
    if(!b)return;
    if(b.matches('.am-go')){try{sessionStorage.setItem(GO,here());}catch(x){}return;}
    if(b.matches('.am-back')){if(window._focusKeep)_focusKeep.saveFor(b.pathname+b.search,'am-go');return;}      /* 돌아간 계정 화면에서 그 줄에 초점 */
    if(b.hasAttribute('data-am-get'))get(b,b.getAttribute('data-am-get'));
    else if(b.hasAttribute('data-am-copy'))copy(b);
    else{var c=b.parentNode.querySelector('.am-card');c.scrollIntoView({block:'start'});c.focus({preventScroll:true});}
  });
  document.querySelectorAll('[data-am-first]').forEach(function(el){get(el,el.getAttribute('data-am-first'));});
})();</script>"""
