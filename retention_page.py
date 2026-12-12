"""「보관 현황」 화면 `/retention`(이슈 #2325) — 보관 정책 대장과 마지막 측정.

**읽기만 한다.** 렌더 중에 표를 쓰지 않는다 — 화면을 여는 것만으로 무엇이
자라면 안 된다(옛 `batch.home_summary` 머리말의 논거). 크기는 측정 기록(`retention.read_rounds`)에서 오고, 정리 잡 상태만 화면을 열 때 읽는다
(배치 잡 표 질의 한 번 + 유닛마다 `systemctl --user show`).

머리: 대장 경로·훑기 뿌리가 걸친 디스크마다 사용률, 마지막 측정 시각(이틀 넘으면 낡음 칩). 표(큰 순): 자리·주인·
처분·현재 크기·상한(알림 문턱)·가장 오래된 것·주간 증가·정리 잡·상태. 자리마다 줄이 둘이다 — 본 줄에는 짧은 칸만
두고(칸이 제 낱말보다 좁아지지 않게), 긴 글(메모·실행기 상수·나이 판정 밖·판정 사유·잡의 마지막 결과·일부만 잰
오류)은 그 밑 전폭 상세 줄에 둔다. 한 칸에 긴 글을 넣으면 실제 자료에서 칸이 한 글자 폭으로 눌려 줄이 수백 px 로
늘었다(복사본 콘솔 1280px 실측). 본 줄의 `id` 가 대장 키라 알림 링크(`/retention#<키>`)가 그 줄로 간다. 아래 절은
대장에 없는 큰 자리(`id="unlisted"`). 좁은 화면에서는 표 줄이 카드로 접힌다(칸 이름이 값 앞에 선다).
"""
import datetime as _dt
import time

import retention
import ui

PATH = "/retention"

CSS = """<style>
.ret-head{display:flex;flex-wrap:wrap;gap:6px 12px;align-items:center;margin:4px 0 8px}
.ret-note{color:var(--muted);font-size:calc(12px * var(--uz, 1));margin:4px 0 10px}
.ret-wrap{overflow-x:auto}
table.ret-t{width:100%;border-collapse:collapse;font-size:calc(13px * var(--uz, 1));background:var(--surface);border-radius:8px;
  box-shadow:inset 0 0 0 1px var(--border);word-break:keep-all}
.ret-t th{font-size:calc(12px * var(--uz, 1));font-weight:600;color:var(--muted);text-align:left;padding:6px 8px;
  box-shadow:inset 0 -1px 0 var(--border);white-space:nowrap}
.ret-t td{padding:6px 8px;vertical-align:top;white-space:nowrap}
.ret-t tr.ret-main td{box-shadow:inset 0 -1px 0 var(--border)}
.ret-t tr.ret-main.has-detail td{box-shadow:none;padding-bottom:2px}
.ret-t tr.ret-detail td{box-shadow:inset 0 -1px 0 var(--border);padding-top:0;white-space:normal}
.ret-t tbody tr:last-child td{box-shadow:none}
.ret-t td.place{white-space:normal;min-width:12em}
.ret-t td.owner{white-space:normal;min-width:6em}
.ret-t td.num{text-align:right;font-variant-numeric:tabular-nums}
.ret-t .sub{display:block;color:var(--muted);font-size:calc(11.5px * var(--uz, 1));white-space:normal;overflow-wrap:anywhere;
  text-align:left;flex:none;margin:0}
.ret-t td.place .sub{word-break:break-all}
.ret-t td.num .sub{text-align:right;white-space:nowrap}
.ret-t .pill+.pill{margin-left:4px}
.ret-t .muted{color:var(--muted)}
.ret-dl{display:flex;flex-wrap:wrap;gap:2px 16px;color:var(--muted);font-size:calc(12px * var(--uz, 1));overflow-wrap:anywhere}
.ret-dl>span{min-width:0}
.ret-dl code{font-size:calc(11.5px * var(--uz, 1))}
.ret-t tr:target td,.ret-t tr:target+tr.ret-detail td{background:var(--surface-2)}
@media (max-width:700px){
  table.ret-t,.ret-t tbody,.ret-t tr,.ret-t td{display:block;width:auto;white-space:normal}
  .ret-t thead{display:none}
  .ret-t tr.ret-main{padding:6px 4px 0}
  .ret-t tr.ret-detail{padding:0 4px 6px;box-shadow:inset 0 -1px 0 var(--border)}
  .ret-t tr.ret-main:not(.has-detail){padding-bottom:6px;box-shadow:inset 0 -1px 0 var(--border)}
  .ret-t td,.ret-t tr.ret-main td,.ret-t tr.ret-detail td{box-shadow:none;padding:2px 8px;min-width:0}
  .ret-t tr.ret-main td{display:flex;gap:8px}
  .ret-t td.num,.ret-t td.num .sub{text-align:left}
  .ret-t tr.ret-main td::before{content:attr(data-k);flex:0 0 6.5em;color:var(--muted);font-size:calc(12px * var(--uz, 1))}
  .ret-t td>div{min-width:0;flex:1}
}
</style>"""

COLS = ("자리", "주인", "처분", "현재 크기", "상한", "가장 오래된 것", "주간 증가", "정리 잡", "상태")


def _iso(epoch):
    return _dt.datetime.fromtimestamp(epoch).isoformat(timespec="seconds")


def _td(label, inner, cls=""):
    c = f' class="{cls}"' if cls else ""
    return f'<td{c} data-k="{ui.esc(label)}"><div>{inner}</div></td>'


def _sub(text):
    return f'<span class="sub">{ui.esc(text)}</span>' if text else ""


def _limit_cell(p):
    """상한(알림 문턱)만 — 실행기 상수는 상세 줄로 간다."""
    bits = []
    if p.get("max_gb") is not None:
        bits.append(f"{p['max_gb']:g}GB")
    if p.get("max_age_days") is not None:
        bits.append(f"{p['max_age_days']:g}일")
    return ui.esc(" · ".join(bits)) if bits else '<span class="muted">없음</span>'


def _job_cell(p, job):
    """켜짐/꺼짐 칩과 마지막 실행 시각만 — 잡 이름·결과 줄·링크는 상세 줄로 간다."""
    if not p.get("runner"):
        return '<span class="muted">없음</span>'
    if job is None:
        return ui.pill("warn", "못 찾음")
    on = ui.pill("ok", "켜짐") if job.get("enabled") is not False else ui.pill("warn", "꺼짐")
    when = (ui.ts(_iso(job["last_at"])) if job.get("last_at")
            else ("모름" if job.get("last_unknown") else "안 돎"))
    return f"{on} {when}"


def _status_cell(v, m):
    kind, text = retention.STATUS[v["status"]]
    out = ui.pill(kind, text)
    if m and m.get("partial"):
        out += ui.pill("warn", "일부만 잼")
    return out


def _detail_items(p, m, v, job):
    """상세 줄의 조각들(이미 이스케이프한 HTML) — 긴 글은 전부 여기다. 상수는 하나씩 따로 서서 줄바꿈된다."""
    items = []
    why = " · ".join(x for x in (v.get("size_why"), v.get("job_why")) if x)
    if why:
        items.append(ui.esc(why))
    if m.get("err"):
        items.append("측정 오류 " + ui.esc(m["err"]))
    if m.get("age_skipped"):
        items.append(ui.esc(f"나이 판정 밖 {m['age_skipped']}개 — {p.get('age_filter_why') or '거름'}"))
    if p.get("note"):
        items.append(ui.esc(p["note"]))
    consts = p.get("consts") or []
    if consts:
        items.append("실행기 상수 " + " ".join(f"<code>{ui.esc(n)} = {ui.esc(v_)}</code>" for n, v_ in consts))
    if p.get("site_ignored"):
        items.append(ui.esc("사이트 설정에서 무시한 칸: " + ", ".join(p["site_ignored"])))
    if p.get("runner"):
        if job is None:
            items.append(ui.esc(f"정리 잡 {p['runner']}"))
        else:
            res = "" if job.get("last_ok") is None else ("성공" if job["last_ok"] else "실패")
            line = " · ".join(x for x in (job.get("name") or "", res, job.get("detail") or "") if x)
            href = job.get("href") or "/batch"
            items.append(f'정리 잡 {ui.esc(line)} <a href="{ui.esc(ui.url(href))}">'
                         f'{"배치 화면" if href == "/batch" else "현황 화면"}</a>')
    return items


def _place_row(p, m, job, rounds, now):
    v = retention.judge(p, m, job, now)
    m = m or {}
    size = retention.fmt_bytes(m.get("bytes"))
    if m and not m.get("exists", True):
        size = "없음"
    entries = _sub(f"항목 {m['entries']}개") if m.get("entries") is not None else ""
    grow = retention.weekly_growth(rounds, p["key"])
    grow_html = (ui.esc(("+" if grow > 0 else "") + retention.fmt_bytes(grow)) if grow is not None
                 else '<span class="muted">기록 7일 미만</span>')
    oldest = (ui.esc(retention._days(m["oldest_days"])) if m.get("oldest_days") is not None else "—")
    items = _detail_items(p, m, v, job)
    main = (f'<tr id="{ui.esc(p["key"])}" class="ret-main{" has-detail" if items else ""}">'
            + _td("자리", f'<b>{ui.esc(p["label"])}</b>{_sub(p["path"])}', "place")
            + _td("주인", ui.esc(p["owner"] or "주인 없음"), "owner")
            + _td("처분", ui.esc(p["disposal"]))
            + _td("현재 크기", ui.esc(size) + entries, "num")
            + _td("상한", _limit_cell(p))
            + _td("가장 오래된 것", oldest, "num")
            + _td("주간 증가", grow_html, "num")
            + _td("정리 잡", _job_cell(p, job))
            + _td("상태", _status_cell(v, m))
            + "</tr>")
    if not items:
        return main
    detail = ('<tr class="ret-detail"><td colspan="9"><div class="ret-dl">'
              + "".join(f"<span>{x}</span>" for x in items) + "</div></td></tr>")
    return main + detail


def _table(rows, cols):
    head = "".join(f"<th>{ui.esc(c)}</th>" for c in cols)
    return f'<div class="ret-wrap"><table class="ret-t"><thead><tr>{head}</tr></thead><tbody>{"".join(rows)}</tbody></table></div>'


def _unlisted(last):
    items = (last or {}).get("unlisted") or []
    scans = (last or {}).get("scan") or []
    scan_s = retention.scan_settings()
    out = [f'<h2 id="unlisted" class="sect">대장에 없는 큰 자리</h2>',
           f'<p class="ret-note">훑기 뿌리 {ui.esc(", ".join(scan_s["roots"]))} 를 깊이 {scan_s["depth"]} 까지 훑어, '
           f'대장 자리를 뺀 잔여가 {ui.esc(retention.fmt_bytes(scan_s["min_bytes"]))} 이상인 경로다(같은 바이트는 한 번만 센다). '
           f'대장에 올리려면 사이트 설정 <code>[retention.places.&lt;키&gt;]</code> 에 적는다.</p>']
    for s in scans:
        if s.get("partial"):
            out.append(f'<p class="meta">{ui.pill("warn", "일부만 잼")} {ui.esc(s["root"])} — '
                       f'{ui.esc(s.get("err") or "")}</p>')
    if not items:
        out.append(ui.empty("문턱을 넘는 자리가 없다" if last else "측정 기록이 아직 없다"))
        return "".join(out)
    rows = [f'<tr id="{ui.esc(retention.anchor_for_path(u["path"]))}" class="ret-main">'
            + _td("경로", ui.esc(u["path"]), "place") + _td("잔여 크기", ui.esc(retention.fmt_bytes(u["bytes"])), "num")
            + "</tr>" for u in items]
    out.append(_table(rows, ("경로", "잔여 크기")))
    return "".join(out)


def render(now=None):
    """본문 HTML."""
    now = time.time() if now is None else now
    errors = []
    pl = retention.places(errors)
    rounds = retention.read_rounds()
    good = [r for r in rounds if "places" in r]
    last = good[-1] if good else None
    jobs = retention.job_views(pl)
    parts = [CSS]
    head = []
    for d in (last or {}).get("df") or ():
        kind = "bad" if d["pct"] >= 90 else ("warn" if d["pct"] >= 80 else "idle")
        head.append(ui.pill(kind, f'디스크 {d["path"]} {d["pct"]}%'))
    if last:
        head.append(f'<span class="meta">마지막 측정 {ui.ts(last.get("at") or _iso(last["ts"]))}'
                    f' · {last.get("took_sec", "?")}초</span>')
    parts.append(f'<div class="ret-head">{"".join(head)}</div>')
    if last and now - last["ts"] > retention.MEASURE_STALE_SEC:
        parts.append(ui.stale_chip(f"측정이 {retention._days((now - last['ts']) / 86400)} 전 값이다",
                                   "보관 자리 크기 재기 배치 잡이 매일 03:50 에 잰다 — 배치 화면에서 켜짐과 마지막 결과를 봐라"))
    if rounds and "places" not in rounds[-1]:
        parts.append(ui.alert("마지막 측정이 실패했다", rounds[-1].get("err") or "",
                              "기록에는 실패 줄만 남았다 — 아래 크기는 그 전 측정 값이다"))
    if not last:
        parts.append(ui.empty("측정 기록이 아직 없다 — 배치 잡 「보관 자리 크기 재기」가 매일 03:50 에 잰다"))
    for e in errors + list((last or {}).get("ledger_errors") or ()):
        parts.append(f'<p class="meta">{ui.pill("warn", "대장 항목 건너뜀")} {ui.esc(e)}</p>')
    parts.append('<p class="ret-note">상한은 알림 문턱이다 — 사이트 설정 <code>[retention]</code> 의 상한을 고쳐도 정리 '
                 '실행기가 지우는 것은 바뀌지 않는다. 실행기가 실제로 쓰는 값은 자리 밑 상세 줄의 「실행기 상수」다. '
                 '정리 잡이 기준 일수(자리마다, 기본 3일) 넘게 안 돌면 「오래 안 돎」이다.</p>')
    measured = (last or {}).get("places") or {}
    order = sorted(pl, key=lambda p: (-((measured.get(p["key"]) or {}).get("bytes") or -1), p["key"]))
    rows = [_place_row(p, measured.get(p["key"]), jobs.get(p["key"]), good, now) for p in order]
    parts.append(_table(rows, COLS))
    parts.append(_unlisted(last))
    return "".join(parts)


def render_page(token=""):
    """`GET /retention` — 화면 한 장."""
    del token
    return ui.page("보관 현황", render(), active=PATH, subtitle="보관 정책 대장과 마지막 측정")
