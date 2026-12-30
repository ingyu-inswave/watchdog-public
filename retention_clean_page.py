"""보관 현황에서 비우기 화면(이슈 #20485 6-2) — 목록 `/retention/clean/<키>/<목록 id>`, 기록 `/retention/cleaned/<번호>`,
확인 화면(`GET /confirm?name=retention-clean&…` 의 몸통 `confirm_page`).

**읽기만 한다.** 이 모듈은 `retention_clean` 이 쓴 목록 파일·기록 파일을 읽어 그릴 뿐 아무것도 띄우지 않는다. 재기·지우기는
폼이 `POST /op`(`retention-plan`·`retention-clean`)로 보낸다. 목록 GET 은 `systemctl` 을 부르지 않고(10분 지남·재기 멈춤은
`retention_clean.list_view` 가 읽을 때 센다), 기록 GET 은 끝 줄 없는 하루 안 기록만 유닛을 묻는다(`retention_clean._finish`).

흐름: 목록(지울 것은 접지 않고 모두 줄로, 줄마다 켠 칸) → 「지우기 확인으로」(목록 끝의 GET 폼, 화면의 유일한 채운 단추) →
확인 화면(요약만, 위험 단추 하나) → 기록 화면(지우는 중 → 결과). 이미 쓴 목록 주소는 그 기록으로 302 다.
칸을 끄고 켜면 `web/retention_clean.js` 가 요약·단추 수와 숨은 `skip` 을 고친다 — 스크립트가 없으면 모두 켠 채로 간다.

옮기는 자리(이슈 #20588, 설계 14절)는 같은 화면·같은 차례다. 목록 문서·기록 시작 줄이 「옮기기」면 글이 바뀌고(`rc.wording` — 코드에는
지우는 글을 적는다), 확인 화면에 「옮길 곳」과 되찾을 수 있는 날이, 기록 화면에 그 알림과 폴더마다 옮긴 곳이 선다. 확인 단추는
채운 강조색 `shortcut` 이고 「되돌릴 수 없다」가 없다.

다른 PC 의 자리(이슈 #20676)도 같은 화면이다. 키와 기록 번호 앞에 `<PC>:` 가 붙고, 목록·기록·디스크·때는 그 PC 에 창구로 물은 답이다(`_Far`). 못 읽으면
「모른다」이고 아무것도 못 누른다. 답이 끊긴 지우기는 `…/<목록 id>/sent` 가 「시작됐는지 모른다」로 받아 기록이 보이면 그리로 넘긴다.

사람이 고를 때만 지우는 자리(이슈 #20846, 목록·시작 줄의 `clean_hand` — 글의 정본은 `specs/2026-12-30-stale-copies-20846-mockups/
decisions.md`)는 같은 차례이고 처음 상태와 글이 다르다. 모든 칸이 꺼진 채 서고, 숨은 `skip` 에 모든 줄 번호를 넣어 단추를 잠근 채 낸다
(스크립트가 없으면 아무것도 안 골라진다). 정리 잡, 기다리면, 다음 정리를 말하지 않는다. 그 화면에만 `HAND_CSS` 를 더 싣는다.

디스크 글은 `retention.disk_text`·`disk_change_text`, 다음 정리 때는 `retention.when_text` 한 꼴이다. 확인 화면의
`report_problem` 은 「되돌릴 수 없다」 하나뿐이라 거절 띠는 `history`(10분 지남)·`block`(그 밖)이다.
"""
import datetime as _dt
import re
import time

import farside
import retention
import retention_clean as rc
import retention_far
import ui

LIST_PREFIX = "/retention/clean/"
RECORD_PREFIX = "/retention/cleaned/"
BACK = "/retention"
# 폰 떠 있는 메뉴 「이 화면」 칸 — 본문의 「다시 재기」(`data-pact="rc-replan"`)를 대신 누른다. 「지우기 확인으로」와 위험 단추는
# 목록을 다 보기 전에 누를 수 있게 되므로 여기 넣지 않는다(설계 판단 42, 결정 20485.14 의 두 예외)
ACTS = (("replan", "다시 재기", "refresh", "rc-replan"),)
_NO_RE = re.compile(r"[0-9]{1,9}")
FAR_POLL_SEC = 10            # 안 닿는 PC 에 다시 묻는 간격

class _Here:
    """목록, 기록, 디스크를 읽는 길 — 콘솔이 도는 PC 의 것."""
    pc = ""
    where = "관제소 PC"
    back = BACK

    def doc(self, list_id):
        return rc.read_list(list_id)

    def record(self, no):
        return rc.read_record(no)

    def last_no(self):
        return max((r["no"] for r in rc.recent_records(1)), default=0)

    def df(self, path):
        return retention.df_row(path)

    def mount(self, path):
        return retention._mount_of(path)

    def mark(self, key):
        """주소와 폼에 싣는 자리."""
        return key

    def named(self, label):
        return label

    def record_href(self, no):
        return rc.record_href(no)


class _Far(_Here):
    """다른 PC 의 것 — `got` 은 그 PC 에 한 번 물은 답이다(`retention_far.look`)."""

    def __init__(self, pc, got=None):
        self.pc, self.got, self.where, self.back = pc, got or {}, pc, f"{BACK}?pc={pc}"

    def doc(self, _list_id):
        return self.got.get("doc")

    def record(self, _no):
        return self.got.get("record")

    def last_no(self):
        return self.got.get("last_no") or 0

    def _disk(self, path):
        return (self.got.get("disk") or {}).get(path) or (None, "")

    def df(self, path):
        return self._disk(path)[0]

    def mount(self, path):
        return self._disk(path)[1]

    def mark(self, key):
        return f"{self.pc}:{key}"

    def named(self, label):
        return f"{label} · {self.pc}"

    def record_href(self, no):
        return retention_far.record_href(self.pc, no)


HERE = _Here()

assert LIST_PREFIX == rc.LIST_PATH and RECORD_PREFIX == rc.RECORD_PATH

CSS = """<style>
.rc{font-size:calc(14px * var(--uz, 1));line-height:1.5;word-break:keep-all;overflow-wrap:anywhere;max-width:1180px}
.rc p{margin:0}
.rc .rc-meta{color:var(--muted);font-size:calc(12px * var(--uz, 1))}
.rc .rc-id{white-space:nowrap;font-family:ui-monospace,monospace;font-size:calc(12px * var(--uz, 1))}
.rc .rc-big{font-size:calc(20px * var(--uz, 1));font-weight:600;font-variant-numeric:tabular-nums}
.rc .rc-h{font-size:calc(15px * var(--uz, 1));font-weight:600;margin:24px 0 8px}
.rc .btn.sm{font-size:calc(14px * var(--uz, 1));min-height:32px;font-weight:600}
.rc a .msr,.rc .btn .msr{vertical-align:-3px}
.rc-band{display:flex;gap:8px;align-items:flex-start;margin:0 0 16px;padding:12px 16px;border-radius:8px;background:var(--surface);
  box-shadow:inset 3px 0 0 var(--warn),inset 0 0 0 1px var(--border)}
.rc-band.rc-bad{box-shadow:inset 3px 0 0 var(--danger),inset 0 0 0 1px var(--border)}
.rc-band.rc-good{box-shadow:inset 3px 0 0 var(--ok),inset 0 0 0 1px var(--border)}
.rc-band>.msr{flex:none;color:var(--warn)}
.rc-band.rc-bad>.msr{color:var(--danger)}
.rc-band.rc-good>.msr{color:var(--ok)}
.rc-band>div{display:flex;flex-direction:column;gap:4px;min-width:0}
.rc-band form{margin:4px 0 0}
.rc-sum{display:grid;grid-template-columns:minmax(8em,auto) 1fr 1fr;gap:12px 24px;margin:0 0 16px;padding:16px;border-radius:8px;
  background:var(--surface);box-shadow:inset 0 0 0 1px var(--border)}
.rc-sum>div{display:flex;flex-direction:column;gap:4px;min-width:0}
.rc-sum .rc-foot{grid-column:1/-1;flex-direction:row;flex-wrap:wrap;align-items:center;gap:8px 12px}
.rc-sum .rc-k{color:var(--muted);font-size:calc(12px * var(--uz, 1))}
.rc-sum .msr{color:var(--muted)}
.rc-crit{margin:0 0 16px}
.rc-crit>summary{cursor:pointer;list-style:none;display:flex;gap:8px;align-items:flex-start}
.rc-crit>summary::-webkit-details-marker{display:none}
.rc-crit>summary>.msr{flex:none;color:var(--muted)}
.rc-crit[open]>summary>.msr:last-child{transform:rotate(180deg)}
.rc-crit>div{margin:4px 0 0 32px;color:var(--muted);font-size:calc(12px * var(--uz, 1))}
.rc-tw{overflow-x:auto}
table.rc-t{width:100%;border-collapse:collapse;background:var(--surface);border-radius:8px;box-shadow:inset 0 0 0 1px var(--border)}
.rc-t th{font-size:calc(12px * var(--uz, 1));font-weight:600;color:var(--muted);text-align:left;padding:8px;white-space:nowrap;
  box-shadow:inset 0 -1px 0 var(--border)}
.rc-t td{padding:4px 8px;height:48px;box-sizing:border-box;vertical-align:middle;box-shadow:inset 0 -1px 0 var(--border)}
.rc-t tbody tr:last-child td{box-shadow:none}
.rc-t .num,.rc-t th.num{text-align:right;font-variant-numeric:tabular-nums;white-space:nowrap}
.rc-t td.rc-chk{width:40px;padding:0}
.rc-chk label{display:flex;align-items:center;justify-content:center;min-width:32px;min-height:32px;cursor:pointer}
.rc-chk input{margin:0;width:18px;height:18px;accent-color:var(--accent)}
.rc-row[data-off] td:not(.rc-chk){opacity:.5;text-decoration:line-through}
.rc-res{white-space:nowrap}
.rc-res .msr{vertical-align:-3px}
.rc-res.ok .msr{color:var(--ok)}
.rc-res.bad{color:var(--danger)}
.rc-res.warn .msr{color:var(--warn)}
@media (hover:hover){.rc-t tbody tr:hover td{background:var(--surface-2)}}
.rc-over{margin:8px 0 0;color:var(--muted)}
.rc-goform{display:flex;flex-wrap:wrap;align-items:center;gap:8px 16px;margin:16px 0 0}
.rc-goform .btn.rc-go{flex:none;min-height:32px;padding:6px 16px;font-size:calc(14px * var(--uz, 1));font-weight:600;border-radius:8px}
.rc-fold{margin:8px 0}
.rc-fold>summary{cursor:pointer;list-style:none;display:flex;gap:8px;align-items:center;min-height:32px}
.rc-fold>summary::-webkit-details-marker{display:none}
.rc-fold>summary>.msr{color:var(--muted)}
.rc-fold[open]>summary>.msr:last-child{transform:rotate(180deg)}
.rc-zero{display:flex;gap:8px;align-items:flex-start;margin:0 0 16px}
.rc-zero>.msr{color:var(--ok);flex:none}
.rc-zero>div{display:flex;flex-direction:column;gap:4px}
.rc-back{margin:24px 0 0}
.rc-cf{max-width:640px}
.rc-cf h1{font-size:calc(20px * var(--uz, 1));font-weight:600;margin:0 0 16px;outline:none}
.rc-cf dl{display:grid;grid-template-columns:6em 1fr;gap:8px 16px;margin:0 0 16px}
.rc-cf dt{color:var(--muted)}
.rc-cf dd{margin:0;min-width:0}
.rc-irrev{display:flex;gap:8px;align-items:flex-start;margin:0 0 16px}
.rc-irrev>.msr{color:var(--danger);flex:none}
.rc-keep{display:flex;gap:8px;align-items:flex-start;margin:0 0 16px}
.rc-keep>.msr{color:var(--muted);flex:none}
.rc-keep>div{display:flex;flex-direction:column;gap:4px;min-width:0}
.rc-dest{display:block;white-space:normal;overflow-wrap:anywhere;font-family:ui-monospace,monospace;font-size:calc(12px * var(--uz, 1));color:var(--muted)}
.rc-cf-btns{display:flex;gap:8px;justify-content:flex-end;margin:0 0 8px}
.rc-cf-btns .btn{display:inline-flex;align-items:center;gap:4px}
@media (max-width:900px){
  .rc-sum{grid-template-columns:1fr}
  table.rc-t,.rc-t tbody,.rc-t tr{display:block}
  .rc-t thead{display:none}
  .rc-t tr{display:flex;flex-wrap:wrap;align-items:center;gap:0 8px;padding:8px 8px 8px 0;box-shadow:inset 0 -1px 0 var(--border)}
  .rc-t tbody tr:last-child{box-shadow:none}
  .rc-t td,.rc-t tbody tr:last-child td{display:block;height:auto;padding:0;box-shadow:none}
  .rc-t td.rc-chk{order:0;flex:0 0 44px;width:44px}
  .rc-t td.rc-name{order:1;flex:1 1 0;min-width:0}
  .rc-t td.rc-size{order:2}
  .rc-t tr::after{content:"";order:3;flex-basis:100%;height:0}
  .rc-t td.rc-sub{order:4;color:var(--muted);font-size:calc(12px * var(--uz, 1))}
  .rc-t td.rc-sub1{margin-left:52px}
  .rc-t tr:not(.rc-row){padding-left:12px}
  .rc-t tr:not(.rc-row) td.rc-sub1{margin-left:0}
  .rc-t td.rc-res{order:4}
  .rc-cf dl{grid-template-columns:1fr;gap:4px}
  .rc-cf dd{margin:0 0 8px}
  .rc-cf-btns{flex-direction:column}
  .rc-cf-btns .btn{width:100%;justify-content:center}
}
@media (max-width:900px),(pointer:coarse){
  .rc .btn.sm,.rc-goform .btn.rc-go,.rc-chk label,.rc-fold>summary{min-height:44px}
  .rc-chk label{min-width:44px}
}
/* 폰(떠 있는 메뉴가 서는 질의 — `web/shell.css` 「떠 있는 메뉴」 절)에서는 본문 「다시 재기」를 감추고 「이 화면」 칸이 누른다 */
@media (max-width:1179px) and (pointer:coarse){.rc .rc-replan{display:none}}
</style>"""

# 손 자리의 화면에만 더 싣는다(이슈 #20846) — 다른 자리의 글은 그대로다. 고른 줄은 `data-on`, 함께 골라야 하는데 남은 줄은 `data-need`
HAND_CSS = """<style>
.rc .rc-lb,.rc .rc-parts,.rc .rc-need{display:block}
.rc .rc-parts,.rc .rc-need{color:var(--muted);font-size:calc(12px * var(--uz, 1))}
.rc .rc-picks{list-style:none;margin:0;padding:0;display:flex;flex-direction:column;gap:8px}
.rc [data-rc-hand] tr[data-on] td{background:var(--surface-2)}
.rc [data-rc-hand] tr[data-on] td.rc-chk{box-shadow:inset 3px 0 0 var(--accent),inset 0 -1px 0 var(--border)}
.rc [data-rc-hand] tr[data-need] td.rc-chk{box-shadow:inset 3px 0 0 var(--warn),inset 0 -1px 0 var(--border)}
.rc [data-rc-hand] tr[data-need] .rc-lb{font-weight:600}
@media (max-width:900px){
  .rc [data-rc-hand] .rc-t tr.rc-row{display:grid;grid-template-columns:44px minmax(0,1fr) auto;align-items:center;gap:0 8px}
  .rc [data-rc-hand] .rc-t tr.rc-row::after{content:none}
  .rc [data-rc-hand] .rc-t tr.rc-row td{background:transparent}   /* 칸의 바탕이 줄의 왼쪽 띠를 덮지 않게 */
  .rc [data-rc-hand] .rc-t tr.rc-row td.rc-chk{grid-area:1/1}
  .rc [data-rc-hand] .rc-t tr.rc-row td.rc-name{display:contents}
  .rc [data-rc-hand] .rc-t tr.rc-row .rc-lb{grid-area:1/2;min-width:0}
  .rc [data-rc-hand] .rc-t tr.rc-row td.rc-size{grid-area:1/3}
  .rc [data-rc-hand] .rc-t tr.rc-row .rc-parts{grid-area:2/2/auto/-1}
  .rc [data-rc-hand] .rc-t tr.rc-row .rc-need{grid-area:3/2/auto/-1}
  .rc [data-rc-hand] .rc-t tr.rc-row td.rc-age{grid-area:4/2/auto/-1;text-align:left}
  .rc [data-rc-hand] .rc-t tr.rc-row td.rc-age::before{content:attr(data-k) " "}
  .rc [data-rc-hand] .rc-t tr.rc-row[data-on]{background:var(--surface-2);box-shadow:inset 3px 0 0 var(--accent),inset 0 -1px 0 var(--border)}
  .rc [data-rc-hand] .rc-t tr.rc-row[data-need]{box-shadow:inset 3px 0 0 var(--warn),inset 0 -1px 0 var(--border)}
  .rc [data-rc-hand] .rc-t tr.rc-row[data-on] td.rc-chk,.rc [data-rc-hand] .rc-t tr.rc-row[data-need] td.rc-chk{box-shadow:none}
}
</style>"""


# ── 작은 꼴 ───────────────────────────────────────────────────────────

def _size(n):
    return retention.fmt_bytes(int(n or 0))


def _n(n):
    return f"{int(n or 0):,}"


def _iso(epoch):
    return _dt.datetime.fromtimestamp(epoch).isoformat(timespec="seconds")


def _when(at, now):
    """다음 정리 때 글(「내일 04:10(약 20시간 뒤)」) 또는 빈 글 — `at`·`now` 는 epoch 초."""
    if not at:
        return ""
    return retention.when_text(_dt.datetime.fromtimestamp(at), _dt.datetime.fromtimestamp(now))


def _band(ic, title, detail="", *, tone="", extra=""):
    cls = f"rc-band {tone}".strip()
    more = f"<p>{ui.esc(detail)}</p>" if detail else ""
    return f'<div class="{cls}" role="status">{ui.icon(ic)}<div><b>{ui.esc(title)}</b>{more}{extra}</div></div>'


def _replan(key, token, *, pact=True):
    """「다시 재기」 폼(`POST /op?name=retention-plan&key=…`, 본문 token). `pact` 면 폰 떠 있는 메뉴가 대신 누르는 본문 단추다."""
    hook = ' data-pact="rc-replan"' if pact else ""
    cls = ' class="rc-replan"' if pact else ""
    return (f'<form{cls} method="post" action="{ui.url("/op")}?name=retention-plan&amp;key={ui.esc(key)}">'
            f'{ui.hidden("token", token)}<button type="submit" class="btn sm ghost"{hook}>'
            f'{ui.icon("refresh")} 다시 재기</button></form>')


def _back_link(href=BACK, text="보관 현황으로"):
    return f'<p class="rc-back"><a href="{ui.esc(ui.url(href))}">{ui.icon("arrow_back")} {ui.esc(text)}</a></p>'


def _go_button(label, attrs=""):
    """목록 끝의 채운 단추 — 목록 화면의 유일한 채운 단추이고, 손 자리의 목록도 같은 것을 쓴다."""
    return f'<button type="submit" class="btn rc-go" data-rc-go{attrs}>{label}</button>'


def _wrap(body, *, hand=False):
    css = CSS + HAND_CSS if hand else CSS
    return f'{css}<div class="rc">{body}</div><script src="{ui.addr(ui.RETENTION_CLEAN_JS_URL)}" defer></script>'


def _not_found(text, src=HERE):
    return 404, ui.page("보관 현황", _wrap(f'<p>{ui.esc(text)}</p>{_back_link(src.back)}'), active=BACK)


def _unread(src, title, why, detail):
    """그 PC 가 안 닿을 때의 화면 — 없다고도, 안 했다고도 말하지 않는다. 닿을 때까지 스스로 다시 묻는다."""
    return 200, ui.page(f"보관 현황 · {src.pc}", _wrap(_band("warning", title, f"{why}. {detail}", tone="rc-bad") + _back_link(src.back)),
                        active=BACK, refresh=FAR_POLL_SEC)


def _disk_head(row):
    return f"디스크 {row['path']}" if row else "디스크"


def _criteria(doc, plan, now):
    """기준 한 줄(정리 잡 이름·다음 때 앞머리 + 실행기의 요지)과 접힌 「정확한 기준」."""
    lines = " ".join(str(c) for c in plan.get("criteria") or ())
    if doc.get("clean_hand"):
        head = "여기 서는 것은"
    else:
        when = _when(doc.get("next_at"), now)
        job = doc.get("job_name") or ""
        head = " ".join(x for x in (when, f"정리 잡 「{job}」과" if job else "정리 잡과") if x) + " 같은 기준이다."
    exact = " · ".join(f'<span class="rc-id">{ui.esc(e[0])}</span> = {ui.esc(e[1])}'
                       for e in plan.get("exact") or () if isinstance(e, (list, tuple)) and len(e) == 2)
    inner = f'<div>정확한 기준 — {exact}</div>' if exact else ""
    return (f'<details class="rc-crit"><summary>{ui.icon("info")}<span>{ui.esc(head)} {ui.esc(lines)}</span>'
            f'{ui.icon("expand_more")}</summary>{inner}</details>')


# ── 손 자리의 조각(이슈 #20846) ───────────────────────────────────────

_NO_NEED_KEY = "함께 골라야 하는 줄이 목록에 없어 고를 수 없다"
_IDLE_WHY = "지울 줄의 칸을 켜면 눌린다. 안 고른 것은 그대로 남는다."
_PICKED_WHY = "다음 화면에서 한 번 더 확인한다. 안 고른 것은 그대로 남는다."
_IDLE_GO = "고른 것 지우기 확인으로"


def _name(t):
    return str(t.get("label") or t.get("key") or "")


def _parts(t):
    """항목에 든 것 — 꼴이 틀린 줄은 뺀다."""
    parts = t.get("parts")
    return [p for p in parts if isinstance(p, dict) and p.get("kind")] if isinstance(parts, list) else []


def _parts_line(t):
    """「가상 PC <이름> · 디스크 <이름> 27.2GB」 — 크기가 없는 것은 이름까지다. 든 것이 없으면 빈 글."""
    line = " · ".join(f"{p['kind']} {p.get('name') or ''}".rstrip()
                      + (f" {_size(p['bytes'])}" if isinstance(p.get("bytes"), (int, float)) else "")
                      for p in _parts(t))
    return f'<span class="rc-parts">{ui.esc(line)}</span>' if line else ""


def _named_cell(t, note=""):
    return (f'<span class="rc-lb">{ui.esc(_name(t))}</span>{_parts_line(t)}'
            + (f'<span class="rc-need">{ui.esc(note)}</span>' if note else ""))


def _hand_table(doc, todo, ok):
    """지울 줄 — 모두 꺼진 채 선다. `data-needs` 는 함께 골라야 할 줄 번호이고, 고를 수 없는 줄의 칸은 잠근다."""
    age_head = doc["clean_hand"].get("age") or "손댄 지"
    at = {t.get("key"): i for i, t in enumerate(todo)}
    rows = []
    for i, t in enumerate(todo):
        note = str(t.get("note") or "") or ("" if i in ok else _NO_NEED_KEY)
        needs = ",".join(str(at[k]) for k in rc.needs_of(t)) if i in ok else ""
        age = t.get("age_days")
        age_td = (f'<td class="rc-sub num rc-age" data-k="{ui.esc(age_head)}">{int(age)}일</td>' if isinstance(age, (int, float))
                  else '<td class="rc-sub num"></td>')
        rows.append(f'<tr class="rc-row" data-i="{i}" data-bytes="{int(t.get("bytes") or 0)}"'
                    + (f' data-needs="{needs}"' if needs else "") + ">"
                    f'<td class="rc-chk"><label><input type="checkbox" autocomplete="off" aria-label="지움 — {ui.esc(_name(t))}"'
                    f'{"" if i in ok else " disabled"}></label></td>'
                    f'<td class="num rc-size">{_size(t.get("bytes"))}</td><td class="rc-name">{_named_cell(t, note)}</td>{age_td}</tr>')
    head = (f'<th><span class="rc-meta">지움</span></th><th class="num">크기</th><th>이름</th>'
            f'<th class="num">{ui.esc(age_head)}</th>')
    return f'<div class="rc-tw"><table class="rc-t"><thead><tr>{head}</tr></thead><tbody>{"".join(rows)}</tbody></table></div>'


def _hand_summary(doc, todo, ok, row, replan):
    total = sum(int(todo[i].get("bytes") or 0) for i in ok)
    kinds = {}
    for i in sorted(ok):
        for p in _parts(todo[i]):
            kinds[str(p["kind"])] = kinds.get(str(p["kind"]), 0) + 1
    kind_line = ", ".join(f"{k} {_n(c)}개" for k, c in kinds.items())
    if row:
        none = f"{retention.disk_text(row)}. 모두 지우면 {retention.disk_text(retention.disk_after(row, total))}(예상)"
        disk = (f'<span data-rc-disk data-before="{ui.esc(retention.disk_text(row))}" data-used="{int(row["used"])}"'
                f' data-avail="{int(row["avail"])}" data-none="{ui.esc(none)}">{ui.esc(none)}</span>')
    else:
        disk = ui.esc(retention.disk_text(None))
    listed = _iso(doc["ready_at"]) if doc.get("ready_at") else ""
    return (f'<section class="rc-sum" aria-label="요약">'
            f'<div><span class="rc-k">지울 수 있는 것</span><b class="rc-big">{_n(len(ok))}개 · {_size(total)}</b>'
            + (f'<span class="rc-meta">{ui.esc(kind_line)}</span>' if kind_line else "") + "</div>"
            f'<div><span class="rc-k">{ui.esc(_disk_head(row))}</span><span>{disk}</span></div>'
            '<div><span class="rc-k">안 고르면</span><span>그대로 남는다. 관제소가 저절로 지우지 않는다.</span></div>'
            f'<div class="rc-foot"><span class="rc-meta">목록은 {ui.ts(listed)} 잰 것 · 10분 동안 쓴다</span>{replan}</div>'
            '</section>')


def _hand_go(list_id, mark, count, expired):
    """목록 끝 단추. 숨은 `skip` 은 모든 줄 번호이고 단추는 잠겨 있다 — 켠 것은 스크립트만 옮겨 적는다."""
    if expired:
        return (f'<div class="rc-goform"><button type="button" class="btn sm ghost" disabled>{_IDLE_GO}</button>'
                '<p class="rc-meta">잰 지 10분이 지나 이 목록으로는 지울 수 없다 — 위에서 다시 잰다.</p></div>')
    every = ",".join(str(i) for i in range(count))
    go = _go_button(_IDLE_GO, f' data-idle="{_IDLE_GO}" data-picked="지우기 확인으로" disabled')
    return (f'<form class="rc-goform" data-rc-goform method="get" action="{ui.url("/confirm")}">'
            f'{ui.hidden("name", "retention-clean")}{ui.hidden("key", mark)}{ui.hidden("list", list_id)}{ui.hidden("skip", every)}'
            f'{go}'
            f'<p class="rc-meta" data-rc-why data-idle="{_IDLE_WHY}" data-picked="{_PICKED_WHY}" data-need="{rc.HAND_NEEDS}.">'
            f'{_IDLE_WHY}</p></form>')


def _hand_list(doc, todo, row, replan, list_id, mark, expired, over_line):
    ok = rc.pickable(todo)
    total = sum(int(todo[i].get("bytes") or 0) for i in ok)
    return (_hand_summary(doc, todo, ok, row, replan),
            f'<section data-rc-list data-rc-hand><h2 class="rc-h">지울 수 있는 것 {_n(len(ok))}개 · {_size(total)} '
            '<span class="rc-meta">큰 것부터 · 모두 보인다</span></h2>'
            + _hand_table(doc, todo, ok) + over_line + _hand_go(list_id, mark, len(todo), expired) + "</section>")


# ── 목록 화면 ─────────────────────────────────────────────────────────

def _wait_text(doc, plan, now):
    """「기다리면」 문장(계획이 정한 것 16) — 60분 안이면 기다려도 된다, 아니면 그때 지울 양, 때를 모르면 모른다."""
    at = doc.get("next_at")
    if not at:
        return "다음 정리 때를 모른다"
    when = _when(at, now)
    same = rc.wording(doc)("정리가 같은 기준으로 지운다")
    if at - now < 3600:
        return f"기다려도 된다 — {when} {same}"
    todo = plan.get("todo") or []
    over = plan.get("over") or {}
    bh = (plan.get("early") or {}).get("by_horizon") or {}
    n = len(todo) + int(over.get("n") or 0) + int(bh.get("n") or 0)
    b = sum(int(t.get("bytes") or 0) for t in todo) + int(over.get("bytes") or 0) + int(bh.get("bytes") or 0)
    return f"기다리면 {when} {same}. 그때까지 기준을 넘을 것까지 약 {_n(n)}개 · {_size(b)}"


def _summary(doc, plan, row, n, b, now, replan):
    if row:
        after = retention.disk_after(row, b)
        disk = (f'<span data-rc-disk data-before="{ui.esc(retention.disk_text(row))}" data-used="{int(row["used"])}"'
                f' data-avail="{int(row["avail"])}">{ui.esc(retention.disk_change_text(row, after, estimate=True))}</span>')
    else:
        disk = ui.esc(retention.disk_text(None))
    listed = _iso(doc["ready_at"]) if doc.get("ready_at") else ""
    return (f'<section class="rc-sum" aria-label="요약">'
            f'<div><span class="rc-k">{rc.wording(doc)("지울 것")}</span><b class="rc-big"><span data-rc-n>{_n(n)}</span>개 · '
            f'<span data-rc-size>{_size(b)}</span></b></div>'
            f'<div><span class="rc-k">{ui.esc(_disk_head(row))}</span><span>{disk}</span></div>'
            f'<div><span class="rc-k">{ui.icon("schedule")} 다음 정리</span><span>{ui.esc(_wait_text(doc, plan, now))}</span></div>'
            f'<div class="rc-foot"><span class="rc-meta">목록은 {ui.ts(listed)} 잰 것 · 10분 동안 쓴다</span>{replan}</div>'
            '</section>')


def _rows_table(doc, todo, *, checkable):
    w, id_head = rc.wording(doc), _id_head(doc)
    age_head = "닫힌 지" if rc.is_move(doc) else "손댄 지"        # 옮기는 자리는 이슈가 닫힌 때부터 센다(설계 판단 68)
    show_id = any(t.get("key") != t.get("label") for t in todo)
    show_kind = any(t.get("kind") for t in todo)
    head = (('<th><span class="rc-meta">' + w("지움") + '</span></th>' if checkable else "") + '<th class="num">크기</th><th>이름</th>'
            + (id_head if show_id else "") + ("<th>갈래</th>" if show_kind else "") + f'<th class="num">{age_head}</th>')
    rows = []
    for i, t in enumerate(todo):
        label = str(t.get("label") or t.get("key") or "")
        chk = (f'<td class="rc-chk"><label><input type="checkbox" checked aria-label="{w("지움")} — {ui.esc(label)}"></label></td>'
               if checkable else "")
        subs = []
        if show_id:
            subs.append(f'<span class="rc-id">{ui.esc(t.get("key"))}</span>')
        if show_kind:
            subs.append(ui.esc(t.get("kind") or ""))
        age = t.get("age_days")
        subs.append(f"{age}일" if isinstance(age, (int, float)) else "")
        tds = "".join(f'<td class="{"rc-sub rc-sub1" if j == 0 else "rc-sub"}{" num" if j == len(subs) - 1 else ""}">{s}</td>'
                      for j, s in enumerate(subs))
        rows.append(f'<tr class="rc-row" data-i="{i}" data-bytes="{int(t.get("bytes") or 0)}">{chk}'
                    f'<td class="num rc-size">{_size(t.get("bytes"))}</td><td class="rc-name">{ui.esc(label)}</td>{tds}</tr>')
    return (f'<div class="rc-tw"><table class="rc-t"><thead><tr>{head}</tr></thead>'
            f'<tbody>{"".join(rows)}</tbody></table></div>')


def _id_head(doc):
    return "<th>폴더</th>" if rc.is_move(doc) else "<th>id</th>"


def _kept(plan, doc, now):
    """「정리 잡도 남기는 것」 — 이름이 있는 남김은 까닭별 접힌 묶음, /tmp 는 까닭별 수만, 기준 나이 전은 한 줄."""
    w = rc.wording(doc)
    hand = bool(doc.get("clean_hand"))
    title = "지금은 고를 수 없는 것" if hand else "정리 잡도 남기는 것"
    kept = plan.get("kept") or []
    counts = plan.get("kept_counts") or {}
    early = plan.get("early") or {}
    parts = []
    if kept:
        groups = {}
        for k in kept:
            groups.setdefault((k.get("why_key") or "", k.get("why") or ""), []).append(k)
        total = sum(int(k.get("bytes") or 0) for k in kept)
        parts.append(f'<h2 class="rc-h">{title} {_n(len(kept))}개 · {_size(total)}</h2>')
        for (why_key, why), ks in groups.items():
            ic = ui.icon("block") + " " if why_key == "foreign" else ""
            rows = "".join(f'<tr><td class="num rc-size">{_size(k.get("bytes"))}</td>'
                           + (f'<td class="rc-name">{_named_cell(k)}</td></tr>' if hand else
                              f'<td class="rc-name">{ui.esc(k.get("label") or k.get("key"))}</td>'
                              f'<td class="rc-sub rc-sub1"><span class="rc-id">{ui.esc(k.get("key"))}</span></td></tr>') for k in ks)
            parts.append(f'<details class="rc-fold"><summary>{ic}<span>{_n(len(ks))}개 · '
                         f'{_size(sum(int(k.get("bytes") or 0) for k in ks))} — {ui.esc(why)}</span>{ui.icon("expand_more")}</summary>'
                         f'<div class="rc-tw"><table class="rc-t"><thead><tr><th class="num">크기</th><th>이름</th>{"" if hand else _id_head(doc)}</tr></thead>'
                         f'<tbody>{rows}</tbody></table></div></details>')
    if counts:
        if not kept:
            parts.append(f'<h2 class="rc-h">{title}</h2>')
        line = " · ".join(f"{ui.esc(w)} {_n(c)}개" for w, c in counts.items())
        parts.append(f'<p>{line} — {w("기준 안이거나 쓰는 중이라 지우지 않는다.")}</p>')
    if early.get("n"):
        # 못 잰 크기는 임시 폴더 실행기가 None, 세션 폴더 실행기가 0 으로 낸다 — 둘 다 크기 글을 빼 「0B」가 서지 않게 한다
        size = f" · {_size(early['bytes'])}" if early.get("bytes") else ""
        bh = early.get("by_horizon") or {}
        when = _when(doc.get("next_at"), now)
        later = (f" {when} 정리 때까지 {_n(bh.get('n'))}개가 기준 나이를 넘는다." if when and bh.get("n") else "")
        parts.append(f'<p class="rc-over"><b>{w("기준 나이 전 — 지우지 않는다")}</b> {_n(early["n"])}개{size}.{ui.esc(later)}</p>')
    return "".join(parts)


def _list_page(key, list_id, token, now, src=HERE):
    if not retention.KEY_RE.fullmatch(key):
        return _not_found("이 자리는 지금 대장에 없다 — 플러그인이 꺼졌을 수 있다", src)
    place = rc.place_of(key)
    if place is None:
        return _not_found("이 자리는 지금 대장에 없다 — 플러그인이 꺼졌을 수 있다", src)
    if not place.get("clean"):
        return _not_found("이 자리는 비우기가 없다", src)
    doc = src.doc(list_id)
    if doc is None:
        return _not_found("이 목록은 없다 — 목록은 하루가 지나면 지운다. 보관 현황에서 다시 잰다", src)
    if doc.get("key") != key:
        return _not_found("이 목록은 이 자리의 것이 아니다", src)
    if src.pc:                                                               # 그 PC 는 정리 잡의 이름을 모른다
        doc = {**doc, "job_name": rc._job_view(place).get("name") or ""}
    view = rc.list_view(doc, now)
    if view == "used" and doc.get("record_no"):
        return 302, src.record_href(doc["record_no"])                     # 이미 쓴 목록은 그 기록으로(판정 F3)
    label = src.named(doc.get("label") or place.get("label") or key)
    plan = doc.get("plan") or {}
    w = rc.wording(doc)
    hand = bool(doc.get("clean_hand"))
    head = f"{label} — 지울 것 고르기" if hand else f"{label} — {w('지울 것')}"

    def done(body, *, refresh=None, replan=True):
        return 200, ui.page(head, _wrap(body, hand=hand), active=BACK, refresh=refresh, acts=ACTS if replan else ())

    if view == "used":
        return done(_band("block", "이 목록은 이미 썼다", f"기록 번호를 읽지 못했다 — 보관 현황의 「손으로 {'비운' if rc.is_move(doc) else '지운'} 기록」에서 찾는다.")
                    + _back_link(src.back), replan=False)
    if not rc.job_on(place):
        return done(_band("block", w("정리 잡이 꺼져 있다 — 이 자리는 지금 지우지 않는다"),
                          "「다음 정리와 같은 목록」의 다음 정리가 없다. 배치 화면에서 켠 뒤 다시 잰다.",
                          extra=f'<p><a href="{ui.esc(ui.url("/batch"))}">배치 화면</a></p>')
                    + _back_link(src.back), replan=False)
    if view == "planning":
        prog = doc.get("progress") or {}
        seen, total = int(prog.get("seen") or 0), int(prog.get("total") or 0)
        what = (f"재는 중 — {_n(total)}개 가운데 {_n(seen)}개를 봤다" if total else "재는 중 — 볼 것을 세고 있다")
        body = (f'<div class="rc-band" role="status">{ui.icon("progress_activity")}<div><b>{ui.esc(what)}</b>'
                f'<p>{w("아직 아무것도 지우지 않았다.")} 화면을 닫아도 계속 재고, 이 자리에 다시 오면 이어서 보인다.</p></div></div>'
                + _back_link(src.back))
        return done(body, refresh=rc.CLEAN_POLL_SEC, replan=False)
    replan = _replan(src.mark(key), token)
    none = w("아무것도 지우지 않았다.")
    if view == "failed":
        if doc.get("status") == "planning":
            title, detail = "재기가 시간 안에 끝나지 않았다", f"재기 시간 상한({rc.PLAN_BUDGET_SEC // 60}분)을 넘겼다. {none}"
        else:
            title, detail = "재기가 끝나지 않고 멈췄다", (doc.get("err") or "") + f" — {none}"
        return done(_band("report_problem", title, detail.strip(" —"), tone="rc-bad", extra=replan) + _back_link(src.back))
    if plan.get("blocked"):
        cannot = "지워도 되는지 가릴 것을 못 읽어 멈췄다" if hand else "보호 목록을 못 떠 재지 못했다"
        return done(_band("report_problem", f"{cannot} — {plan['blocked']}", none,
                          tone="rc-bad", extra=replan) + _back_link(src.back))
    todo = plan.get("todo") or []
    row = src.df(doc.get("path") or place.get("path") or "")
    bands = []
    expired = view == "expired"
    if expired:
        listed = _iso(doc["ready_at"]) if doc.get("ready_at") else ""
        bands.append(_band("history", w("잰 지 10분이 지났다 — 이 목록으로는 지우지 않는다"),
                           extra=f"<p>목록은 {ui.ts(listed)} 잰 것이라 크기와 개수가 지금과 다를 수 있다. {w('다시 재서 본 뒤 지운다.')}</p>"
                           + replan))
        replan_in_sum = ""
    else:
        replan_in_sum = replan
    if plan.get("unseen"):
        bands.append(_band("warning", f"시간 상한({rc.PLAN_BUDGET_SEC // 60}분)으로 {_n(plan['unseen'])}개는 못 봤다 — {w('이번 목록 밖이고 지우지 않는다')}"))
    crit = _criteria(doc, plan, now)
    if not todo:
        total = int((doc.get("progress") or {}).get("total") or 0)
        whys = [f"{w} {_n(c)}개" for w, c in (plan.get("kept_counts") or {}).items()]
        groups = {}
        for k in plan.get("kept") or ():
            groups[k.get("why") or ""] = groups.get(k.get("why") or "", 0) + 1
        whys += [f"{w} {_n(c)}개" for w, c in groups.items()]
        if (plan.get("early") or {}).get("n"):
            whys.append(f"기준 나이 전 {_n(plan['early']['n'])}개")
        when = _when(doc.get("next_at"), now)
        nxt = f"{when} 정리가 다시 본다." if when else "다음 정리 때를 모른다."
        verdict = "모두 기준 안이다"
        if hand:
            nxt, verdict = "기준에 닿으면 여기에 줄로 선다. 그때도 관제소가 저절로 지우지 않는다.", "모두 남겨 둘 것이다"
        body = (" ".join(bands) + crit
                + f'<div class="rc-zero">{ui.icon("check_circle_outline")}<div><b>본 {_n(total)}개가 {verdict}</b>'
                f'<p>{ui.esc(" · ".join(whys))}{". " if whys else ""}{ui.esc(nxt)}</p>'
                f'<p class="rc-meta">{ui.esc(_disk_head(row))} {ui.esc(retention.disk_text(row))}</p>'
                f'<div class="rc-foot">{replan_in_sum}</div></div></div>' + _back_link(src.back))
        return done(body)
    n = len(todo)
    b = sum(int(t.get("bytes") or 0) for t in todo)
    over = plan.get("over") or {}
    over_line = (f'<p class="rc-over">이번 목록 밖 {_n(over.get("n"))}개 · {_size(over.get("bytes"))} — {w("지우지 않는다.")} '
                 f'큰 것부터 {rc.CLEAN_LIST_MAX}개만 이 목록에 든다.</p>' if over.get("n") else "")
    if hand:
        summary, listed_rows = _hand_list(doc, todo, row, replan_in_sum, list_id, src.mark(key), expired, over_line)
        return done("".join(bands) + summary + crit + listed_rows + _kept(plan, doc, now) + _back_link(src.back))
    label_n = f'<span data-rc-n>{_n(n)}</span>개 · <span data-rc-size>{_size(b)}</span>'
    if expired:
        go = (f'<div class="rc-goform"><button type="button" class="btn sm ghost" disabled>{label_n} {w("지우기")} 확인으로</button>'
              f'<p class="rc-meta">{w("잰 지 10분이 지나 이 목록으로는 지울 수 없다")} — 위에서 다시 잰다.</p></div>')
    else:
        button = _go_button(f'{label_n} {w("지우기")} 확인으로')
        go = (f'<form class="rc-goform" data-rc-goform method="get" action="{ui.url("/confirm")}">'
              f'{ui.hidden("name", "retention-clean")}{ui.hidden("key", src.mark(key))}{ui.hidden("list", list_id)}{ui.hidden("skip", "")}'
              f'{button}'
              f'<p class="rc-meta">다음 화면에서 한 번 더 확인한다. {w("칸을 끈 항목은 이번에 지우지 않는다.")}</p></form>')
    body = ("".join(bands) + _summary(doc, plan, row, n, b, now, replan_in_sum) + crit
            + f'<section data-rc-list><h2 class="rc-h">{w("지울 것")} {label_n} <span class="rc-meta">큰 것부터 · 모두 보인다</span></h2>'
            + _rows_table(doc, todo, checkable=True) + over_line + go + '</section>'
            + _kept(plan, doc, now) + _back_link(src.back))
    return done(body)


# ── 확인 화면 ─────────────────────────────────────────────────────────

def _move_target(move, size, row, path, src=HERE):
    """확인 화면 「옮길 곳」 줄 — 경로와 그 디스크의 전후(예상). 받는 디스크가 안 붙어 있으면 `root` 의 마운트가 이 자리와 같게 읽히니
    그때는 전후 글을 뺀다(남의 디스크 글을 HDD 의 것으로 보이지 않게)."""
    mount = src.mount(move["root"])
    line = ""
    if mount != (row["path"] if row else src.mount(path)):
        to = src.df(mount if src is HERE else move["root"])
        if to:
            line = f"<br>{ui.esc(_disk_head(to))} {ui.esc(retention.disk_change_text(to, retention.disk_after(to, -size), estimate=True))}"
    return f'<dt>옮길 곳</dt><dd>{ui.esc(move["root"])}{line}</dd>'


def _keep_note(title, *lines):
    """되찾기 알림 — 굵은 첫 줄과 흐린 아이콘, 이어지는 줄들."""
    return (f'<div class="rc-keep">{ui.icon("info")}<div><b>{ui.esc(title)}</b>'
            + "".join(f"<p>{ui.esc(x)}</p>" for x in lines if x) + "</div></div>")


def _expire_text(move):
    """「그날이 지나면 …」 — `least` 까지는 둔다는 약속."""
    n = move["name"]
    return f"그날이 지나면 정리가 {n} 사본과 링크를 지운다. {n} 가 모자라면 그 전에 지울 수 있지만 {move['least']} 까지는 둔다."


def _confirm_note(doc, move):
    """확인 화면의 알림 — 지우는 자리는 「되돌릴 수 없다」, 옮기는 자리는 되찾을 수 있는 날(받는 곳 칸이 깨졌으면 날짜 글만 뺀다)."""
    if not rc.is_move(doc):
        return (f'<p class="rc-irrev">{ui.icon("report_problem")}<span>되돌릴 수 없다. 휴지통을 거치지 않고 바로 지운다 — '
                '휴지통은 같은 디스크라 자리가 나지 않는다.</span></p>')
    until = f" — {move['due']} 까지 되찾을 수 있다" if move else ""
    return _keep_note(f"지우지 않고 옮긴다{until}",
                      ("원래 자리에는 링크가 남아 옛 경로로 그대로 열린다. " + _expire_text(move)) if move
                      else "HDD 사본은 정해진 날이 지나면 정리가 지운다.",
                      "안에 든 git 워크트리는 옮기지 않고 걷는다. 브랜치는 저장소에 남는다.")


def confirm_page(token, params, refused=""):
    """확인 화면 HTML(`ui.page` 완성본) — 요약 넷과 「되돌릴 수 없다」, 「목록으로」 뒤 위험 단추 하나(옮기는 자리는 `_confirm_note`). `refused` 가 있거나 지금 실행
    전 검사에 걸리면(판정 F17) 맨 위 띠와 잠긴 위험 단추다. 이미 쓴 목록이면 띠가 그 기록으로 잇는다. 목록은 다시 펴지 않는다."""
    params = params or {}
    key, list_id = str(params.get("key") or ""), str(params.get("list") or "")
    now, src = time.time(), HERE
    pc, key = retention_far.split(key)
    unread = ""
    if pc:
        try:
            src = _Far(pc, retention_far.look(pc, key=key, list=list_id) if rc.LIST_ID_RE.fullmatch(list_id) else {})
        except farside.Trouble as e:
            src, unread = _Far(pc), e.why
        now = src.got.get("now") or now
    try:
        skip = rc.parse_skip(params.get("skip") or "")
    except ValueError:
        skip = ()
        refused = refused or "뺀 줄 번호가 목록 밖이다"
    if not refused:
        try:
            refused = unread or (retention_far.confirm_why(pc, src.got, key, skip) if pc else rc.precheck_apply(key, list_id, skip))
        except Exception as e:  # noqa: BLE001 — 의심스러우면 잠근다(`dispatch.precheck` 와 같은 쪽)
            refused = f"실행 전 검사 실패: {e}"
    doc = src.doc(list_id) if rc.LIST_ID_RE.fullmatch(list_id) else None
    if doc is not None and doc.get("key") != key:
        doc = None
    safe_key = key if retention.KEY_RE.fullmatch(key) else ""
    line = doc if doc is not None else rc.place_of(safe_key)          # 목록이 없으면 지금 대장의 자리가 말을 정한다
    w, moving = rc.wording(line), rc.is_move(line)
    hand = bool((line or {}).get("clean_hand"))
    cls, ic_do = ("btn sm", "shortcut") if moving else ("btn sm danger", "delete")
    band = ""
    if refused:
        extra = ""
        if doc is not None and doc.get("status") == "used" and doc.get("record_no"):
            extra = f'<p><a href="{ui.esc(ui.url(src.record_href(doc["record_no"])))}">그 기록 보기 — {w("손으로 지운 기록")} {int(doc["record_no"])}번</a></p>'
        elif safe_key and doc is not None and not refused.startswith(("이 자리는", "정리 잡이 꺼져", "기록을 남길")):
            extra = _replan(src.mark(safe_key), token, pact=False)
        ic = "history" if refused.startswith("목록을 잰 지") else "block"
        nothing = "" if refused == rc.HAND_BUSY else w("이번 누름으로는 아무것도 지우지 않았다." if pc else "아무것도 지우지 않았다.")
        band = _band(ic, refused, nothing, tone="rc-bad", extra=extra)
    lock = " disabled" if refused else ""
    if doc is None:
        body = (f'<div class="rc-cf">{band}<h1 tabindex="-1" data-rc-first>{f"{ui.esc(pc)} 의 목록을 못 읽었다" if unread else w("지울 목록이 없다")}</h1>'
                f'<div class="rc-cf-btns"><a class="btn sm ghost" href="{ui.esc(ui.url(src.back))}">{ui.icon("arrow_back")} 보관 현황으로</a>'
                f'<button type="button" class="{cls}" disabled>{ui.icon(ic_do)} {w("지우기")}</button></div></div>')
        return ui.page("확인 필요", _wrap(body, hand=hand), active=BACK)
    try:
        items, skipped = rc.selected(doc, skip)
    except ValueError:
        items, skipped = rc.selected(doc, ())
    n, b = len(items), sum(int(t.get("bytes") or 0) for t in items)
    todo = ((doc.get("plan") or {}).get("todo")) or []
    # 손 자리는 빈 값이 「모두 뺌」이라, 뺀 줄은 받은 글이 아니라 실제로 고른 결과에서 적고 뺀 것이 없으면 낱말로 적는다
    off = [i for i, t in enumerate(todo) if t in skipped] if hand else skip
    skip_field = ",".join(str(i) for i in off) or (rc.SKIP_NONE if hand else "")
    if hand and not items:
        lock = " disabled"
    row = src.df(doc.get("path") or "")
    disk = (retention.disk_change_text(row, retention.disk_after(row, b), estimate=True) if row
            else retention.disk_text(None))
    if skipped:
        names = " · ".join(str(t.get("label") or t.get("key")) for t in skipped)
        skip_text = f"{_n(len(skipped))}개 — {names}{w('(다음 정리가 지운다)')}"
    else:
        skip_text = w("없음 — 목록에서 칸을 끈 항목은 이번에 지우지 않는다")
    crit = " ".join(str(c) for c in (doc.get("plan") or {}).get("criteria") or ())
    listed = _iso(doc["ready_at"]) if doc.get("ready_at") else ""
    left = int((doc.get("ready_at") or 0) + rc.CLEAN_LIST_TTL_SEC - now) // 60 if doc.get("ready_at") else -1
    left_text = f" · 약 {left}분 남았다" if left >= 1 and rc.list_view(doc, now) == "ready" else ""
    size = _size(b)
    if hand:
        picks = "".join(f"<li>{_named_cell(t)}</li>" for t in items)
        chosen = (f'<dt>고른 것</dt><dd>{f"<ul class=rc-picks>{picks}</ul>" if picks else "없음"}</dd>'
                  f'<dt>안 고른 것</dt><dd>{f"{_n(len(skipped))}개 — 그대로 남는다" if skipped else "없음"}</dd>')
        note = (f'<p class="rc-irrev">{ui.icon("report_problem")}<span><b>되돌릴 수 없다. 휴지통을 거치지 않고 바로 지운다.</b><br>'
                f'{ui.esc(doc["clean_hand"].get("lost") or "")}</span></p>')
    else:
        chosen = f'<dt>뺀 것</dt><dd>{ui.esc(skip_text)}</dd>'
    move = rc.move_of(doc, now)
    to_name = f"{move['name']} 로 " if move else ""
    body = (f'<div class="rc-cf">{band}<h1 tabindex="-1" data-rc-first>{_n(n)}개 · {size} 를 {ui.esc(to_name)}{w("지운다")}</h1>'
            '<dl>'
            f'{f"<dt>PC</dt><dd><b>{ui.esc(pc)}</b></dd>" if pc else ""}'
            f'<dt>자리</dt><dd>{ui.esc(doc.get("label") or key)}'
            f'{f" — {ui.esc(crit)}" if crit else ""}</dd>'
            f'<dt>디스크</dt><dd>{ui.esc(_disk_head(row))} {ui.esc(disk)}</dd>'
            f'{_move_target(move, b, row, doc.get("path") or "", src) if move else ""}'
            f'{chosen}'
            f'<dt>목록</dt><dd>{ui.ts(listed)} 잰 것 · 잰 뒤 10분 동안 쓴다{left_text}</dd>'
            '</dl>'
            f'{note if hand else _confirm_note(doc, move)}'
            f'<form method="post" action="{ui.url("/op")}?name=retention-clean&amp;key={ui.esc(src.mark(key))}&amp;list={ui.esc(list_id)}">'
            f'{ui.hidden("token", token)}{ui.hidden("confirm", "1")}{ui.hidden("skip", skip_field)}'
            f'<div class="rc-cf-btns"><a class="btn sm ghost" href="{ui.esc(ui.url(rc.list_href(src.mark(doc["key"]), doc["id"])))}">'
            f'{ui.icon("arrow_back")} 목록으로</a>'
            f'<button type="submit" class="{cls}"{lock}>{ui.icon(ic_do)} {_n(n)}개 · {size} {w("지우기")}</button></div></form>'
            f'<p class="rc-meta">{w("지우기")} 직전에 항목마다 같은 기준으로 다시 잰다. 그 사이 기준에서 빠진 것은 남기고, 결과 화면에 이름과 까닭을 적는다.</p>'
            '</div>')
    return ui.page("확인 필요", _wrap(body, hand=hand), active=BACK)


# ── 기록 화면 ─────────────────────────────────────────────────────────

_RESULT = {  # 결과 → (글, 아이콘, 꼴 클래스, 표 위로 올리나)
    "removed": ("지움", "check_circle_outline", "ok", False),
    "gone": ("이미 없음", "", "", False),
    "kept": ("남김", "block", "", True),
    "failed": ("못 지움", "report_problem", "bad", True),
    "unknown": ("결과 모름", "warning", "warn", True),
}


def _count_line(rec):
    """셈 줄(계획이 정한 것 10) — 「본 목록 N개 = 지움 a + 이미 없음 g + 남김 k + 못 지움 f + 결과 모름 u + 뺌 s」, 0 인 항은 뺀다."""
    c, say = rec["counts"], rc.wording(rec["start"])
    listed = len(rec["start"].get("items") or ()) + int(c.get("skipped") or 0)
    left = "안 고름" if rec["start"].get("clean_hand") else "뺌"
    terms = [(w, int(c.get(k) or 0)) for w, k in (("지움", "removed"), ("이미 없음", "gone"), ("남김", "kept"),
                                                  ("못 지움", "failed"), ("결과 모름", "unknown"), (left, "skipped"))]
    rhs = " + ".join(f"{say(w)} {v}" for w, v in terms if v)
    return f"본 목록 {listed}개" + (f" = {rhs}" if rhs else "")


def _record_rows(rec):
    items, w, moving = rec["items"], rc.wording(rec["start"]), rc.is_move(rec["start"])
    hand = bool(rec["start"].get("clean_hand"))
    rows = []
    for it in rec["start"].get("items") or ():
        ln = items.get(it.get("key"))
        res = (ln or {}).get("result") or ("unknown" if rec["state"] == "cut" else "")
        if not res:
            continue
        nbytes = (ln or {}).get("bytes") if res == "removed" else it.get("bytes")
        rows.append((res, it, (ln or {}).get("why") or "", nbytes))
    rows.sort(key=lambda r: (0 if _RESULT.get(r[0], ("", "", "", False))[3] else 1))
    show_id = not hand and any(it.get("key") != it.get("label") for _r, it, _w, _b in rows)
    out = []
    for res, it, why, nbytes in rows:
        word, ic, tone, _top = _RESULT.get(res, (res, "", "", False))
        mark = f"{ui.icon(ic)} " if ic else ""
        why_html = f' <span class="rc-meta">— {ui.esc(why)}</span>' if why and (not hand or res in ("kept", "failed")) else ""
        if moving and res == "removed":                          # 옮긴 항목의 까닭 칸은 받는 디스크의 폴더 경로다(설계 14.2)
            why_html = f'<span class="rc-dest">{ui.esc(why)}</span>' if why else ""
        idtd = f'<td class="rc-sub rc-sub1"><span class="rc-id">{ui.esc(it.get("key"))}</span></td>' if show_id else ""
        name = _named_cell(it) if hand else ui.esc(it.get("label") or it.get("key"))
        out.append(f'<tr><td class="num rc-size">{_size(nbytes)}</td><td class="rc-name">{name}</td>'
                   f'{idtd}<td class="rc-res {tone}">{mark}{ui.esc(w(word))}{why_html}</td></tr>')
    if not out:
        return ""
    head = '<th class="num">크기</th><th>이름</th>' + (_id_head(rec["start"]) if show_id else "") + f"<th>결과{' · 옮긴 곳' if moving else ''}</th>"
    return f'<div class="rc-tw"><table class="rc-t"><thead><tr>{head}</tr></thead><tbody>{"".join(out)}</tbody></table></div>'


def _record_note(rec, now):
    """기록 화면의 되찾기 알림 — 옮긴 것이 1개 이상일 때만. 두는 날이 지났으면 그 사실 한 줄이고, 모자라도 지키는 날이 지났으면 이미
    지웠을 수 있다고 말한다."""
    move = rc.record_move(rec["start"])
    if not move or not int(rec["counts"].get("removed") or 0):
        return ""
    n, today = move["name"], _dt.datetime.fromtimestamp(now).date()
    if today > move["due"]:
        return _keep_note(f"{n} 에 두는 날이 {move['due']} 로 끝났다 — 경로가 안 열리면 정리가 사본과 링크를 지운 것이다")
    expire = _expire_text(move) if today <= move["least"] else (
        f"그날이 지나면 정리가 {n} 사본과 링크를 지운다. {n} 가 모자라 이미 지웠을 수도 있다 — 경로가 안 열리면 지운 것이다.")
    return _keep_note(f"{n} 에 {move['due']} 까지 있다 — 그때까지 원래 경로로 그대로 열린다", expire,
                      "더 둘 것은 표의 「옮긴 곳」 폴더를 이 자리 밖으로 복사한다. 원래 경로는 링크라서, 그쪽을 복사하면 링크만 복사될 수 있다.")


def _record_page(no, token, now, src=HERE):
    rec = src.record(no)
    if rec is None:
        known = src.last_no()
        if no <= known:
            return _not_found("이 기록은 오래돼 밀려났다 — 손으로 지운 기록은 최근 두 벌만 둔다", src)
        return _not_found("이 번호의 기록은 없다", src)
    start, end, state, c = rec["start"], rec["end"] or {}, rec["state"], rec["counts"]
    w, moving = rc.wording(start), rc.is_move(start)
    hand = bool(start.get("clean_hand"))
    key = str(start.get("key") or "")
    label = src.named(start.get("label") or key)
    total = len(start.get("items") or ())
    removed, rbytes = int(c.get("removed") or 0), int(c.get("removed_bytes") or 0)
    before = start.get("before")
    cur = src.df(start.get("path") or "") if start.get("path") else None
    disk_head = f"디스크 {start.get('mount')}" if start.get("mount") else "디스크"
    replan = _replan(src.mark(key), token) if retention.KEY_RE.fullmatch(key) else ""
    sub = f'<p class="rc-meta">{f"{ui.esc(src.pc)} 에서 " if src.pc else ""}{w("손으로 지운 기록")} {int(no)}번 · 시작 {ui.ts(start.get("at"))}</p>'
    meta_bits = [f"끝 {ui.ts(end.get('at'))}" if end.get("at") else "", f"{end.get('sec')}초" if end.get("sec") else "",
                 f"목록은 {ui.ts(start.get('listed_at'))} 잰 것" if start.get("listed_at") else ""]
    meta = " · ".join(x for x in meta_bits if x)
    skipped = start.get("skipped") or []
    skip_word, skip_fate = ("안 고른 것", "(그대로 있다)") if hand else ("뺀 것", w("(다음 정리가 지운다)"))
    skip_line = (f'<p class="rc-meta">{skip_word} {_n(len(skipped))}개 — '
                 f'{ui.esc(" · ".join(str(s.get("label") or s.get("key")) for s in skipped))}{skip_fate}</p>'
                 if skipped else "")
    page_kw = {"active": BACK}
    if state == "running":
        done_n = len(rec["items"])
        how = ("큰 것부터 복사해 견준 뒤 원래 자리를 비운다. 지우기보다 오래 걸린다." if moving
               else "하나씩 지운다." if hand else "큰 것부터 지운다.")
        body = (sub + f'<div class="rc-band" role="status">{ui.icon("hourglass_top")}<div>'
                f'<b class="rc-big">{w("지우는 중")} {_n(done_n)} / {_n(total)}</b>'
                f'<p>{how} 화면을 닫아도 계속되고, 끝나면 이 화면이 결과가 된다.</p></div></div>' + _back_link(src.back))
        return 200, ui.page(f"{label} — {w('지우는 중')}", _wrap(body, hand=hand), refresh=rc.CLEAN_POLL_SEC, **page_kw)
    if state in ("busy", "blocked"):
        why = str(end.get("blocked") or "")
        if state == "busy":
            title = rc.HAND_BUSY if hand else w("정리 잡이 도는 중이라 아무것도 지우지 않았다")
            detail = w("둘이 한 자리를 함께 지우지 않게 물러섰다. 끝난 뒤 다시 재서 남은 것을 본다.")
        elif removed:
            title = w(f"지우다 멈췄다 — {_n(removed)}개 · {_size(rbytes)} 는 지웠다")
            detail = why
        else:
            title = w("아무것도 지우지 않았다")
            detail = why
        body = (sub + _band("report_problem", title, detail, tone="rc-bad", extra=replan)
                + f'<p>{ui.esc(_count_line(rec))}{" · " + meta if meta else ""}</p>' + skip_line
                + _record_note(rec, now) + _record_rows(rec) + _back_link(src.back))
        return 200, ui.page(f"{label} — {w('지우지 않음')}", _wrap(body, hand=hand), acts=ACTS if replan else (), **page_kw)
    failed, fbytes, kept = int(c.get("failed") or 0), int(c.get("failed_bytes") or 0), int(c.get("kept") or 0)
    if state == "cut":
        unknown = int(c.get("unknown") or 0)
        rest = ("원본이나 온전한 사본 가운데 하나는 남아 있고, 다음 정리가 이어서 옮긴다." if moving
                else "다시 재면 아직 남은 것이 목록에 선다.")
        band = _band("report_problem", w(f"중간에 멈췄다 — {_n(removed)}개 · {_size(rbytes)} 까지 지운 것이 확실하다"),
                     w(f"지우던 일이 끝 기록 없이 멈췄다({src.where} 가 다시 켜지는 등). 나머지 {_n(unknown)}개는 손대지 않았거나 지우다 "
                       f"멈췄다 — 결과 모름. {rest}"), tone="rc-bad", extra=replan)
        after, after_note = cur, "이 화면을 연 때 잰 값"
        title = f"{label} — 중간에 멈춤"
    else:
        where = "까닭과 함께 있다. 원본이나 온전한 사본 가운데 하나는 남아 있다." if moving else "있다."
        top = ("못 지운 것은 표 맨 위에 까닭과 함께 있다. 다시 재면 아직 남은 것이 목록에 선다." if hand
               else w(f"못 지운 것은 표 맨 위에 {where} 관제소는 관리자 권한(sudo)으로 지우지 않는다."))
        band = (_band("report_problem",
                      w(f"{_n(failed)}개 · {_size(fbytes)} 를 못 지웠다 — 나머지 {_n(removed)}개 · {_size(rbytes)} 는 지웠다"),
                      top, tone="rc-bad", extra=replan)
                if failed else "")
        after, after_note = end.get("after"), w("지운 뒤 잰 값")
        title = f"{label} — {w('일부 못 지움' if failed else '지운 결과')}"
    tail = f" · {_n(kept)}개 남김" if kept else ""
    head = (f'<div class="rc-zero">{ui.icon("check_circle_outline")}<div>'
            f'<b class="rc-big">{"끝남 " if state == "done" else ""}{_n(removed)}개 · {_size(rbytes)} {w("지움")}{tail}</b>'
            f'<p>{ui.esc(disk_head)} {ui.esc(retention.disk_change_text(before, after) if before and after else retention.disk_text(after or before))}'
            f' <span class="rc-meta">{after_note}</span></p>'
            f'<p>{ui.esc(_count_line(rec))}{" · " + meta if meta else ""}</p>{skip_line}</div></div>')
    use_acts = bool(replan) and bool(band)
    body = sub + band + head + _record_note(rec, now) + _record_rows(rec) + _back_link(src.back)
    return 200, ui.page(title, _wrap(body, hand=hand), acts=ACTS if use_acts else (), **page_kw)


# ── 들머리 ────────────────────────────────────────────────────────────

def handle_get(path, token, now=None):
    """`/retention/clean/<키>/<목록 id>`·`/retention/cleaned/<번호>` → (코드, html). 302 면 둘째 값이 콘솔 안 경로다(접두 없이 —
    `Location` 머리가 붙인다). 그 밖 `/retention/…` 는 404."""
    now = time.time() if now is None else now
    if path.startswith(LIST_PREFIX):
        rest = path[len(LIST_PREFIX):].split("/")
        pc, key = retention_far.split(rest[0])
        if pc:
            if len(rest) == 2 or len(rest) == 3 and rest[2] == "sent":
                return _far_list(pc, key, rest[1], token, len(rest) == 3)
        elif len(rest) == 2 and all(rest):
            return _list_page(rest[0], rest[1], token, now)
    elif path.startswith(RECORD_PREFIX):
        rest = path[len(RECORD_PREFIX):]
        pc, _sep, no = rest.rpartition(":")
        if _NO_RE.fullmatch(no) and pc in retention_far.names():
            return _far_record(pc, int(no), token)
        if _NO_RE.fullmatch(rest):
            return _record_page(int(rest), token, now)
    return _not_found("이 주소는 보관 현황에 없다")


# ── 다른 PC ───────────────────────────────────────────────────────────

def _far_list(pc, key, list_id, token, sent):
    """목록 화면. `sent` 는 지우기를 보냈는데 답을 못 들은 뒤다."""
    if pc not in retention_far.names() or not rc.LIST_ID_RE.fullmatch(list_id):
        return _not_found("이 목록은 없다. 보관 현황에서 다시 잰다")
    try:
        src = _Far(pc, retention_far.look(pc, key=key, list=list_id))
    except farside.Trouble as e:
        if sent:
            return _unread(_Far(pc), f"{pc} 에서 지우기가 시작됐는지 모른다", e.why, _SENT_NOTE)
        return _unread(_Far(pc), f"{pc} 의 목록을 못 읽었다", e.why, "다시 닿으면 여기에 보인다.")
    if sent and not (src.doc(list_id) or {}).get("record_no"):
        return _sent_page(src, key, list_id)
    return _list_page(key, list_id, token, src.got["now"], src)


_SENT_NOTE = "시작됐으면 그 PC 에서 끝까지 돌고, 이 화면이 그 기록으로 바뀐다. 알게 될 때까지 이 목록으로는 다시 지우지 않는다."
_SENT_GRACE_SEC = 60            # 목록의 10분이 지난 뒤에도 그 PC 가 앞서 받은 부탁을 마저 볼 수 있는 시간


def _sent_page(src, key, list_id):
    """보냈는데 답을 못 들었고 목록은 아직 안 쓰인 때. 안 돈 것을 안 뒤에만 다시 고르는 길을 낸다."""
    doc, now = src.doc(list_id), src.got["now"]
    w = rc.wording(doc)
    state, got = retention_far.settle(src.pc, list_id)
    if state == "yes":
        return 302, src.record_href(got)
    never, refresh = w(f"{src.pc} 에서 지우기는 시작되지 않았다"), None
    link = f'<p><a href="{ui.esc(ui.url(rc.list_href(src.mark(key), list_id)))}">목록으로</a></p>'
    if doc is None:
        band = _band("block", never, "그 PC 에 그 목록이 없다. 보관 현황에서 다시 잰다.", tone="rc-bad")
    elif state == "no":
        band = _band("block", never, w(f"{got}. 아무것도 지우지 않았다." if got else "보낸 것이 늦게 닿아도 이제 돌지 않는다. 아무것도 지우지 않았다."), tone="rc-bad", extra=link)
    elif rc.list_view(doc, now) != "ready" and now - (doc.get("ready_at") or 0) > rc.CLEAN_LIST_TTL_SEC + _SENT_GRACE_SEC:
        band = _band("block", never, w("목록을 잰 지 10분이 지났고 그 목록은 안 쓰였다. 이제 시작될 수 없다."), tone="rc-bad", extra=link)
    else:
        band, refresh = _band("warning", w(f"{src.pc} 에서 지우기가 시작됐는지 모른다"), f"답을 듣기 전에 끊겼다. {w(_SENT_NOTE)}", tone="rc-bad"), FAR_POLL_SEC
    return 200, ui.page(f"보관 현황 · {src.pc}", _wrap(band + _back_link(src.back)), active=BACK, refresh=refresh)


def _far_record(pc, no, token):
    try:
        src = _Far(pc, retention_far.look(pc, no=no))
    except farside.Trouble as e:
        return _unread(_Far(pc), f"{pc} 에서 어디까지 됐는지 지금은 모른다", e.why,
                       "보낸 일은 그 PC 에서 따로 돌아 다리가 끊겨도 이어진다. 다시 닿으면 여기에 결과가 보인다.")
    return _record_page(no, token, src.got["now"], src)
