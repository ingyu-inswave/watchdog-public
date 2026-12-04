"""팀 콘솔 `/infra/claude` — 공용 실행기 무인 계정 풀 화면(이슈 #1163, 하위 설계 2 의 11.4).

계정마다 카드 한 장에 5시간·7일 두 막대(문턱 눈금), 지금 그 계정으로 도는 일 수, 마지막 선택 시각, 상태를 보인다.
개인 콘솔의 Claude 계정 화면(`watchdog-personal/claude_accounts/claude_usage_page.py`)과 같은 모양이다 — 팀 모드에는
개인 플러그인이 켜지지 않아 이 경로가 비어 있고(상위 설계 9절), 개인 모드에서는 이 모듈이 라우트를 받지 않는다.

값은 콘솔 DB 에 받아 둔 맥박의 계정 줄(`executor_api.pool_get`)뿐이라 네트워크를 타지 않는다. 풀 소진 판정과 가장 이른
재설정은 실행기가 고를 때 쓰는 같은 함수(`pool.pick`·`pool.earliest_reset`)로 잰다 — 화면과 실행기가 따로 판정하면
「쓸 수 있음」 카드가 있는데 일이 기다리는 화면이 된다. 계정 넣기·빼기는 화면에 두지 않는다(자격증명이 콘솔을
지나가지 않게, 11.4) — 켜고 끄기만 관리자에게 보인다."""
import time

import auth
import executor_api
import people
import pool
import ui

PATH = "/infra/claude"
ADD_CMD = "watchdog executor account add <이름>"

# 상태의 사람 말 — (알약 종류, 글). `off` 는 콘솔이 끈 표시(`off` 칸)가 맥박보다 먼저 닿을 수 있어 그 칸도 본다.
STATES = {
    "ok": ("ok", "쓸 수 있음"),
    "near": ("warn", "문턱 넘음"),
    "login": ("bad", "다시 로그인 필요"),
    "stale": ("warn", "사용량 못 읽음"),
    "off": ("idle", "꺼 둠"),
}

CSS = """<style>
.pool .head{display:flex;justify-content:space-between;align-items:center;gap:8px;flex-wrap:wrap}
.pool .head .card-title{flex:1 0 auto;max-width:100%}
.pool .meta{margin:4px 0 0}
.pg{display:grid;grid-template-columns:4.5em 1fr 3.5em;align-items:center;gap:8px;margin:6px 0}
.pg .lab{font-size:12.5px}
.pg .track{position:relative;height:10px;border-radius:5px;background:var(--border)}
.pg .fill{height:100%;background:var(--ok);border-radius:5px}
.pg.over .fill{background:var(--warn)}
.pg .tick{position:absolute;top:-3px;bottom:-3px;width:2px;background:var(--text);opacity:.7}
.pg .pct{text-align:right;font-weight:700;font-variant-numeric:tabular-nums}
.pg.over .pct{color:var(--warn)}
.pg .reset{grid-column:2/4;color:var(--muted);font-size:11px;margin-top:-4px}
.pool.dim .pg .fill{background:var(--muted)}
.poolguide code{word-break:break-all}
</style>"""

TOGGLE_JS = """<script>
document.addEventListener('click',function(e){
  var b=e.target.closest&&e.target.closest('button[data-pool]');if(!b)return;
  var tok=(document.querySelector('[data-token]')||{dataset:{}}).dataset.token||'';
  b.disabled=true;
  fetch(b.dataset.pool,{method:'POST',headers:{'Content-Type':'application/json','X-Watchdog-Token':tok},
    body:JSON.stringify({on:b.dataset.on==='1'})})
    .then(function(r){return r.json().then(function(j){if(!r.ok)throw new Error(j.error||r.status)})})
    .then(function(){location.reload()},function(err){b.disabled=false;alert('바꾸지 못했다: '+err.message)});
});
</script>"""


def _state(a):
    return "off" if a.get("off") else a.get("state") or "stale"


def _gauge(label, pct, limit, reset):
    over = pct is not None and pct >= limit
    width = 0 if pct is None else max(0, min(100, int(pct)))
    when = f'<div class="reset">재설정 {ui.esc(ui.ago(reset))} · {ui.esc(ui.fmt_dt(reset))}</div>' if reset else ""
    return (f'<div class="pg{" over" if over else ""}"><span class="lab">{label}</span>'
            f'<div class="track"><div class="fill" style="width:{width}%"></div>'
            f'<span class="tick" style="left:{max(0, min(100, int(limit)))}%" title="문턱 {int(limit)}%"></span></div>'
            f'<span class="pct">{"—" if pct is None else str(int(pct)) + "%"}</span>{when}</div>')


def _toggle(eid, a):
    """관리자의 켜고 끄기 단추. 맥박 `state` 는 `off` 인데 콘솔 끔 `off` 칸이 거짓이면 둘 중 하나다 — 셸에서 끈
    계정(로컬 off 파일, 콘솔 단추가 듣지 않는다)이거나, 콘솔에서 방금 켰는데 아직 맥박(15초)과 화면 갱신(60초)이 그 답을 안 실어 온 계정.
    화면은 둘을 가르지 못하니 단추 대신 두 경우를 함께 말한다."""
    if a.get("state") == "off" and not a.get("off"):
        return (f'<p class="meta">셸에서 꺼 둠 — <code>executor account on {ui.esc(a.get("name"))}</code>'
                f' · 방금 화면에서 켰다면 1분 안에 풀린다</p>')
    on = _state(a) == "off"
    return (f'<button type="button" class="pill idle" data-pool="{ui.base()}{executor_api.POOL_PREFIX}'
            f'{ui.esc(eid)}/{ui.esc(a.get("name"))}" data-on="{1 if on else 0}">'
            f'{ui.icon("play_arrow" if on else "pause")} {"켜기" if on else "끄기"}</button>')


def _card(eid, a, limits, admin):
    st = _state(a)
    kind, text = STATES.get(st, STATES["stale"])
    resets = a.get("resets") or {}
    head = (f'<div class="head"><span class="card-title">{ui.esc(a.get("name"))}</span>{ui.pill(kind, text)}'
            f'{_toggle(eid, a) if admin else ""}</div>')
    gauges = (_gauge("5시간", a.get("five_hour"), limits[0], resets.get("five_hour"))
              + _gauge("7일", a.get("seven_day"), limits[1], resets.get("seven_day")))
    bits = [f"지금 도는 일 {int(a.get('running') or 0)}"]
    bits.append(f"마지막 선택 {ui.ago(a['last_pick_at'])}" if a.get("last_pick_at") else "고른 적 없음")
    if st == "stale" and a.get("read_at"):
        bits.append(f"마지막 읽기 {ui.ago(a['read_at'])}")
    meta = f'<p class="meta">{ui.esc(" · ".join(bits))}</p>'
    dim = " dim" if st in ("off", "login") else ""
    return f'<div class="card pool{dim}" data-key="pool-{ui.esc(eid)}-{ui.esc(a.get("name"))}">{head}{gauges}{meta}</div>'


def _exhausted(ex, limits, now):
    """켜진 공용 실행기 하나의 풀 소진 — 고를 계정이 없으면 가장 이른 재설정 글(없으면 빈 글), 고를 수 있으면 None."""
    rows = [dict(a, state=_state(a)) for a in ex.get("accounts") or []]
    if not rows or pool.pick(rows, five_max=limits[0], seven_max=limits[1], now=now):
        return None
    return pool.earliest_reset(rows, now=now, five_max=limits[0], seven_max=limits[1]) or ""


def _section(ex, limits, admin, many):
    accts = ex.get("accounts") or []
    head = ""
    if many or not ex.get("online"):
        on = ui.pill("ok", "켜짐") if ex.get("online") else ui.pill("bad", "꺼짐")
        head = f'<h3 class="sect">{ui.esc(ex.get("name"))} {on}</h3>'
    if not accts:
        return head + ui.empty("이 실행기가 보낸 계정 줄이 없다")
    return head + '<div class="tilegrid">' + "".join(_card(ex["id"], a, limits, admin) for a in accts) + "</div>"


def render(data, *, admin=False, now=None):
    """`pool_get` 의 사전 → 본문 HTML."""
    now = time.time() if now is None else now
    limits = (data.get("five_hour_max") or 80, data.get("seven_day_max") or 90)
    exs = data.get("executors") or []
    parts = []
    for ex in exs:
        if not ex.get("online"):
            continue
        at = _exhausted(ex, limits, now)
        if at is not None:
            when = executor_api._kst_when(at) if at else None
            parts.append(ui.alert("풀 소진" + (f", 가장 이른 재설정 {when}" if when else ""),
                                  "쓸 수 있는 계정이 없어 새 일은 재설정까지 기다린다.", ""))
    n = sum(len(ex.get("accounts") or []) for ex in exs)
    ok = sum(1 for ex in exs for a in ex.get("accounts") or [] if _state(a) == "ok")
    parts.append(f'<p class="meta">계정 {n}개 · 쓸 수 있음 {ok} · 문턱 5시간 {int(limits[0])}% · 7일 {int(limits[1])}%</p>')
    if exs:
        parts.extend(_section(ex, limits, admin, len(exs) > 1) for ex in exs)
    else:
        parts.append(ui.empty("계정 줄을 보낸 공용 실행기가 없다"))
    parts.append(f'<p class="meta poolguide">계정 넣기·빼기는 143 <code>watchdog</code> 셸에서 '
                 f'<code>{ui.esc(ADD_CMD)}</code></p>')
    return "".join(parts)


def page():
    """`GET /infra/claude`(팀 모드) — `(코드, HTML)`. 읽기는 멤버(view), 켜고 끄기 단추는 `pool.admin` 에게만 보인다."""
    auth.require("view")
    _code, data = executor_api.pool_get()
    admin = people.can(auth.current(), "pool.admin")
    return 200, ui.page("Claude 계정", CSS + render(data, admin=admin) + (TOGGLE_JS if admin else ""),
                        active=PATH, subtitle="공용 실행기 계정 풀", refresh=60)
