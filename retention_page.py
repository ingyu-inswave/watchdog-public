"""「보관 현황」 화면 `/retention`(이슈 #2325, 디스크 묶음 표와 비우기 칸은 #20485 6-2).

**GET 은 재지 않는다.** 렌더 중에 표를 쓰지 않고 아무것도 띄우지 않는다 — 화면을 여는 것만으로 무엇이 자라면 안 된다
(옛 `batch.home_summary` 머리말의 논거). 크기는 측정 기록(`retention.read_rounds`)에서 오고, 화면을 열 때 읽는 것은
셋뿐이다 — 디스크 남은 자리(`retention.df_row`, 묶음마다 한 번), 다음 정리 때(`retention.next_at`, 켜진 정리 잡마다),
정리 잡 상태(배치 잡 표 질의 한 번 + 유닛마다 `systemctl --user show`). 손으로 지운 기록은 `retention_clean` 의 기록 파일을
읽기만 한다.

머리: 디스크 알약(`a.rc-disk`, 사용률 높은 묶음부터, 누르면 그 묶음으로 간다), 「크기는 … 측정 · 남은 자리는 지금 값」,
안내 한 줄. 낡음 칩·측정 실패 띠·빈 기록·대장 항목 건너뜀 줄은 종전 그대로다.

표: 자리를 놓인 디스크마다 묶는다(`disk_groups` — 사용률 높은 디스크 먼저, 경로가 지금 없는 자리는 맨 끝 「경로 없는
자리」 묶음). 묶음 머리 줄(`tr#disk-<슬러그>`)은 디스크 글(`retention.disk_text`)과 오늘 손으로 지운 기록 링크다. 묶음
안은 크기 순이다. 칸은 자리·주인·처분(한 칸 두 줄)·현재 크기(둘째 줄 「상한 …」)·가장 오래된 것·주간 증가·정리 잡(잡 이름,
「다음 … · 지난 …」)·상태·비우기. 비우기 칸은 `clean` 이 있고 정리 잡이 켜진 자리만 「지울 것 보기」 POST 폼
(`retention-plan`, 재기만 한다)이고, 그 밖은 단추 없이 까닭 낱말이다. 지우지 않고 다른 디스크로 옮기는 자리(`clean_verb`,
이슈 #20588)는 「옮길 것 보기」이고 상세 줄 앞에 어디로 옮기고 언제 지우는지 선다.

자리마다 줄이 둘이다 — 본 줄에는 짧은 칸만 두고(칸이 제 낱말보다 좁아지지 않게), 긴 글(비우기 까닭·일부만 잰 풀이·판정
사유·측정 오류·나이 판정 밖·메모·실행기 상수·잡의 마지막 결과)은 그 밑 전폭 상세 줄에 둔다. 한 칸에 긴 글을 넣으면 실제
자료에서 칸이 한 글자 폭으로 눌려 줄이 수백 px 로 늘었다(복사본 콘솔 1280px 실측). 본 줄의 `id` 가 대장 키라 알림
링크(`/retention#<키>`)가 그 줄로 간다. 아래 절은 「손으로 지운 기록」(`id="cleaned"`, 옮기는 자리나 옮긴 기록이
있으면 「손으로 비운 기록」)과 대장에 없는 큰 자리
(`id="unlisted"`). 900px 아래에서는 표 줄이 카드로 접힌다(칸 이름이 값 앞에 선다).

**다른 PC**(이슈 #20676). 다른 PC 가 있으면 맨 위에 PC 고르개가 서고 `?pc=<이름>` 이 그 PC 의 자리를 보인다. 값은 그 PC 가 스스로 잰 기록이고
창구(`farside` 의 동사 `retention`)로 읽는다. 비우기 칸과 손으로 비운 기록은 이 PC 의 화면과 같고 일은 그 PC 가 한다(`retention_far`). 기록이 아직 없는 PC 는
「아직 안 쟀다」, 못 읽은 PC 는 「모름」과 까닭이다.

폰 위쪽의 누르는 것(PC 고르개, 디스크 알약, 카드 안 「지울 것 보기」)은 `ui.PHONE_TOP["/retention"]` 에 까닭이 있다 — 결정 20485.14 의
예외다(`docs/dev-standards.md` 2절).
"""
import datetime as _dt
import json
import os
import re
import sys
import time

import farside
import pcmark
import repo_state
import retention
import retention_clean
import retention_clean_page
import retention_far
import ui

PATH = "/retention"
RECORDS_SHOWN = 20
HERE = "관제소 PC"
FAR_WAIT_S = 8
ACT_ICON = "data_usage"         # 「이 화면」의 PC 칸 — 메뉴의 보관 현황과 같은 아이콘(`icon_scan._constant_icons` 가 읽는다)

CSS = """<style>
.ret{font-size:calc(14px * var(--uz, 1));line-height:1.5;word-break:keep-all;overflow-wrap:anywhere}
.ret-head{display:flex;flex-wrap:wrap;gap:8px 12px;align-items:center;margin:4px 0 8px}
a.rc-disk{text-decoration:none;display:inline-flex}
a.rc-disk .pill{font-size:calc(12px * var(--uz, 1))}
.ret-meta{color:var(--muted);font-size:calc(12px * var(--uz, 1))}
.ret-note{color:var(--muted);font-size:calc(12px * var(--uz, 1));margin:4px 0 12px}
.ret>[data-viewbar]{overflow:auto hidden}
.ret>[data-viewbar]>.chip{flex:1 0 auto;min-width:44px}
.ret-away{display:flex;flex-wrap:wrap;gap:4px 8px;align-items:center}
.ret-h{font-size:calc(15px * var(--uz, 1));font-weight:600;margin:24px 0 8px}
.ret-wrap{overflow-x:auto}
table.ret-t{width:100%;border-collapse:collapse;font-size:calc(14px * var(--uz, 1));background:var(--surface);border-radius:8px;
  box-shadow:inset 0 0 0 1px var(--border);word-break:keep-all}
.ret-t th{font-size:calc(12px * var(--uz, 1));font-weight:600;color:var(--muted);text-align:left;padding:8px;
  box-shadow:inset 0 -1px 0 var(--border);white-space:nowrap}
.ret-t td{padding:8px;vertical-align:top;white-space:nowrap}
.ret-t tr.ret-main td{box-shadow:inset 0 -1px 0 var(--border)}
.ret-t tr.ret-main.has-detail td{box-shadow:none;padding-bottom:2px}
.ret-t tr.ret-detail td{box-shadow:inset 0 -1px 0 var(--border);padding-top:0;white-space:normal}
.ret-t tr.ret-dh th{background:var(--surface-2);color:var(--text);font-size:calc(14px * var(--uz, 1));white-space:normal;
  padding:8px;box-shadow:inset 0 -1px 0 var(--border),inset 0 1px 0 var(--border)}
.ret-dh .ret-dn{font-weight:600;margin-right:8px}
.ret-dh .ret-today{font-weight:400;margin-left:12px;white-space:nowrap}
.ret-dh .ret-today .msr,.ret-t .job .sub .msr{vertical-align:-3px;font-size:calc(14px * var(--uz, 1))}
.ret-dh .ret-today .msr{color:var(--ok)}
.ret-t td.place{white-space:normal;min-width:12em}
.ret-t td.owner{white-space:normal;min-width:6em}
.ret-t td.job{white-space:normal;min-width:12em}
.ret-t td.st{white-space:normal;min-width:6em}
.ret-t td.st .pill{display:inline-block;margin:0 4px 4px 0}
.ret-t td.clean{white-space:normal;min-width:7em;max-width:9em}
.ret-t td.num{text-align:right;font-variant-numeric:tabular-nums}
.ret-t .sub{display:block;color:var(--muted);font-size:calc(12px * var(--uz, 1));white-space:normal;overflow-wrap:anywhere;
  text-align:left;flex:none;margin:0}
.ret-t td.place .sub{word-break:break-all}
.ret-t td.num .sub{text-align:right;white-space:nowrap}
.ret-t .muted{color:var(--muted)}
.ret-t .ret-id{overflow-wrap:normal}
.rc-plan{margin:0}
.rc-plan .btn.sm{font-size:calc(14px * var(--uz, 1));min-height:32px;font-weight:600;white-space:nowrap}
.ret-dl{display:flex;flex-wrap:wrap;gap:2px 16px;color:var(--muted);font-size:calc(12px * var(--uz, 1));overflow-wrap:anywhere}
.ret-dl>span{min-width:0}
.ret-dl b{color:var(--text);font-weight:600}
.ret-dl code{font-size:calc(12px * var(--uz, 1))}
.ret-t tr:target td,.ret-t tr:target+tr.ret-detail td{background:var(--surface-2)}
.ret-empty{display:flex;gap:8px;align-items:flex-start;padding:12px 16px;border-radius:8px;background:var(--surface);
  box-shadow:inset 0 0 0 1px var(--border);color:var(--muted)}
.ret-empty>.msr{flex:none}
.ret-rec .pill .msr{vertical-align:-3px;font-size:calc(14px * var(--uz, 1))}
@media (max-width:900px){
  table.ret-t,.ret-t tbody,.ret-t tr,.ret-t td,.ret-t th{display:block;width:auto;white-space:normal}
  .ret-t thead{display:none}
  .ret-t tr.ret-dh th{box-shadow:none;border-radius:8px}
  .ret-t tr.ret-main{padding:8px 4px 0}
  .ret-t tr.ret-detail{padding:0 4px 8px;box-shadow:inset 0 -1px 0 var(--border)}
  .ret-t tr.ret-main:not(.has-detail){padding-bottom:8px;box-shadow:inset 0 -1px 0 var(--border)}
  .ret-t td,.ret-t tr.ret-main td,.ret-t tr.ret-detail td{box-shadow:none;padding:2px 8px;min-width:0;max-width:none}
  .ret-t tr.ret-main td{display:flex;gap:8px}
  .ret-t td.num,.ret-t td.num .sub{text-align:left}
  .ret-t tr.ret-main td::before{content:attr(data-k);flex:0 0 6.5em;color:var(--muted);font-size:calc(12px * var(--uz, 1))}
  .ret-t td>div{min-width:0;flex:1}
  .rc-plan .btn.sm{width:100%;justify-content:center}
}
@media (max-width:900px),(pointer:coarse){
  .rc-plan .btn.sm{min-height:44px}
  a.rc-disk{min-height:44px;align-items:center}
}
</style>"""

FAR_COLS = ("자리", "현재 크기", "가장 오래된 것", "주간 증가", "상태", "비우기")
COLS = ("자리", "주인·처분", "현재 크기", "가장 오래된 것", "주간 증가", "정리 잡", "상태", "비우기")
_MORE_LINES = re.compile(r"외 (\d+)줄")


def _iso(epoch):
    return _dt.datetime.fromtimestamp(epoch).isoformat(timespec="seconds")


def _td(label, inner, cls=""):
    c = f' class="{cls}"' if cls else ""
    return f'<td{c} data-k="{ui.esc(label)}"><div>{inner}</div></td>'


def _sub(text):
    return f'<span class="sub">{ui.esc(text)}</span>' if text else ""


def _disk_kind(row):
    pct = (row or {}).get("pct")
    if pct is None:
        return "idle"
    return "bad" if pct >= 90 else ("warn" if pct >= 80 else "idle")


def _slug(mount):
    if mount is None:
        return "none"
    return "root" if mount == "/" else retention._slug(mount)


# ── 디스크 묶음 ─────────────────────────────────────────────────────────

def _live_path(p):
    """자리가 놓인 디스크를 가릴 경로 — 지금 있는 것만, 없으면 빈 글. `members` 자리는 부모 폴더가 아니라 지금 있는 첫 항목이다
    (부모에는 이 자리가 아닌 것도 산다 — 항목이 없으면 이 자리는 비어 있는 것이지 부모가 있는 것이 아니다)."""
    if p.get("members"):
        try:
            found = retention.live_members(p)
        except Exception as e:  # noqa: BLE001 — 플러그인 함수가 던져도 화면은 산다
            print(f"[retention_page] members 를 못 읽었다({p.get('key')}): {e}", file=sys.stderr)
            return ""
        return found[0] if found else ""
    path = p.get("path") or ""
    return path if path and os.path.exists(path) else ""


def disk_groups(pl, now=None):
    """자리를 놓인 디스크마다 묶는다 → `[{"mount": 글 | None, "row": df 행 | None, "places": [...]}]`.

    사용률 높은 묶음부터, 경로가 지금 없는(`os.path.exists` 가 거짓) 자리는 맨 끝 `mount` None 묶음이다 — 모르는 디스크에
    넣지 않는다(설계 판단 52). 마운트는 `retention._mount_of`, 디스크 행은 묶음마다 `retention.df_row` 한 번이다(행의
    `path` 가 곧 그 마운트다 — 기록의 `mount` 와 같은 값). 묶음 안 차례는 받은 `pl` 차례 그대로다(화면이 크기 순으로 넘긴다).
    `now` 는 계약 꼴이다 — 묶음은 지금 값만 읽는다."""
    del now
    groups, missing = {}, []
    for p in pl:
        path = _live_path(p)
        if not path:
            missing.append(p)
            continue
        mount = retention._mount_of(path)
        g = groups.get(mount)
        if g is None:
            try:
                row = retention.df_row(mount)
            except Exception as e:  # noqa: BLE001 — 디스크를 못 읽으면 「디스크를 모른다」로 서고 화면은 산다
                print(f"[retention_page] 디스크를 못 읽었다({mount}): {e}", file=sys.stderr)
                row = None
            g = groups[mount] = {"mount": mount, "row": row, "places": []}
        g["places"].append(p)
    out = sorted(groups.values(), key=lambda g: (-(g["row"]["pct"] if g["row"] else -1), g["mount"]))
    if missing:
        out.append({"mount": None, "row": None, "places": missing})
    return out


def _today_link(rec):
    """묶음 머리의 「오늘 hh:mm 손으로 n개 · 크기 지움」 → 그 기록 화면."""
    at = str(rec["start"].get("at") or "")
    hhmm = at[11:16] if len(at) >= 16 else ""
    c = rec["counts"]
    text = (f"오늘 {hhmm} 손으로 {int(c.get('removed') or 0)}개 · {retention.fmt_bytes(int(c.get('removed_bytes') or 0))} "
            + retention_clean.wording(rec["start"])("지움"))
    href = f"{retention_clean_page.RECORD_PREFIX}{int(rec['no'])}"
    return f'<a class="ret-today" href="{ui.esc(ui.url(href))}">{ui.icon("check_circle_outline")} {ui.esc(text)}</a>'


def _group_head(g, today):
    if g["mount"] is None:
        inner = '<span class="ret-dn">경로 없는 자리</span><span class="muted">디스크를 모른다</span>'
    else:
        inner = (f'<span class="ret-dn">디스크 {ui.esc(g["mount"])}</span>'
                 + ui.pill(_disk_kind(g["row"]), retention.disk_text(g["row"])))
        rec = today.get(g["mount"])
        if rec:
            inner += _today_link(rec)
    return (f'<tr id="disk-{ui.esc(_slug(g["mount"]))}" class="ret-dh">'
            f'<th colspan="{len(COLS)}" scope="rowgroup">{inner}</th></tr>')


# ── 칸 ────────────────────────────────────────────────────────────────

def _limit_text(p):
    """현재 크기 칸 둘째 줄 「상한 …」(알림 문턱) — 실행기 상수는 상세 줄로 간다."""
    bits = []
    if p.get("max_gb") is not None:
        bits.append(f"{p['max_gb']:g}GB")
    if p.get("max_age_days") is not None:
        bits.append(f"{p['max_age_days']:g}일")
    return "상한 " + (" · ".join(bits) if bits else "없음")


def _last_result(p, job):
    """「지난」 뒤의 결과 글 — 배치 잡은 마지막 결과 글의 앞 두 조각(` · ` 로 가름) 그대로, 유닛은 지운 수를 모른다(판단 53)."""
    ok = job.get("last_ok")
    word = "" if ok is None else ("성공" if ok else "실패")
    if p["runner"].startswith("unit:"):
        return " · ".join(x for x in (word, "지운 수 기록 밖") if x)
    head = " · ".join(str(job.get("detail") or "").split(" · ")[:2]).strip()
    if ok is False:
        return " · ".join(x for x in (word, head) if x)
    return head or word


def _next_at(p, job, now_dt):
    if not job or job.get("enabled") is False:
        return None
    try:
        return retention.next_at(p, now_dt)
    except Exception as e:  # noqa: BLE001 — 다음 때를 못 읽으면 그 조각만 빠진다
        print(f"[retention_page] 다음 정리 때를 못 읽었다({p['key']}): {e}", file=sys.stderr)
        return None


def _job_cell(p, job, now):
    """첫 줄 잡 이름, 둘째 줄 「다음 <when_text> · 지난 <ui.ts> <결과 글>」. 꺼짐은 상태 칸이 말한다."""
    if not p.get("runner"):
        # clean_off — 정리 잡이 꺼져 core_places 가 실행기를 비운 자리다. 「없음」이면 비우기 칸 「정리 잡 꺼짐」과 엇갈린다
        return f'<span class="muted">{"꺼짐" if p.get("clean_off") else "없음"}</span>'
    if job is None:
        return ui.pill("warn", "못 찾음")
    now_dt = _dt.datetime.fromtimestamp(now)
    bits = []
    when = retention.when_text(_next_at(p, job, now_dt), now_dt)
    if when:
        bits.append(ui.esc(f"다음 {when}"))
    if job.get("last_at"):
        res = _last_result(p, job)
        bits.append(f"지난 {ui.ts(_iso(job['last_at']))}" + (f" {ui.esc(res)}" if res else ""))
    else:
        bits.append("지난 모름" if job.get("last_unknown") else "아직 안 돎")
    name = ui.esc(job.get("name") or p["runner"])
    return f'<span class="jn">{name}</span><span class="sub">{ui.icon("schedule")} {" · ".join(bits)}</span>'


def _status_cell(v, m, job):
    kind, text = retention.STATUS[v["status"]]
    out = ui.pill(kind, text)
    if job is not None and job.get("enabled") is False and v["status"] != "job_off":
        out += ui.pill(*retention.STATUS["job_off"])
    if m and m.get("partial"):
        out += ui.pill("warn", "일부만 잼")
    return out


def _clean(p, job, here=True):
    """비우기 칸 → (칸 HTML, 상세 줄 앞 조각 또는 빈 글, 폼인가). `here` 가 거짓이면 다른 PC 의 자리라 경로를 이 PC 에서 안 찾는다."""
    batch_href = (job or {}).get("href") or "/batch"
    w = retention_clean.wording(p)
    if p.get("clean_hand"):                     # 사람이 고를 때만 지우는 자리(이슈 #20846) — 정리 잡이 없다
        if here:
            return None, "<b>고른 것만 지운다</b> 관제소가 저절로 지우지 않는다.", True
        return "—", "<b>비우기 없음</b> 다른 PC 에서는 손으로 비우는 길이 없다.", False
    if p.get("clean") or p.get("clean_off"):    # clean_off — 정리 잡이 꺼져 core_places 가 실행기를 비운 자리(판단 43)
        if p.get("clean") and (job or {}).get("enabled") is True:
            to = p["clean_to"]
            return None, (f"<b>{ui.esc(to['name'])} 로 옮긴다</b> 원래 자리에 링크가 남고, 옮긴 뒤 {to['days']}일이 지나면 지운다"
                          if to else ""), True
        lead = (f'<b>비우기 없음 · 정리 잡 꺼짐</b> 정리 잡이 꺼져 있어 다음 정리가 없다 — '
                f'<a href="{ui.esc(ui.url(batch_href))}">배치 화면</a>에서 켜면 「{w("지울 것 보기")}」가 선다')
        return "정리 잡 꺼짐", lead, False
    if here and not _live_path(p):
        short, long = "경로 없음", w("경로가 없다 — 지울 것이 없다")
    elif p.get("clean_why"):
        short, long = p["clean_why"]["short"], p["clean_why"].get("long") or ""
    elif not p.get("runner"):
        short, long = "정리 잡 없음", "정리 잡이 없어 화면이 쓸 지우는 기준이 없다 — 무엇을 지울지는 사람이 정한다"
    elif p.get("disposal") == "알림만":
        short, long = "지우지 않는 자리", "정리 잡이 이 자리를 지우지 않는다 — 지우는 기준이 없다"
    else:
        short, long = "정리 잡이 맡는다", "정리 잡이 제 기준으로 지운다 — 이 화면에는 그 기준을 재는 길이 없다"
    lead = f"<b>{ui.esc('비우기 없음 · ' + short)}</b>" + (f" {ui.esc(long)}" if long else "")
    return short, lead, False


def _plan_form(p, token, pc=""):
    return (f'<form class="rc-plan" method="post" action="{ui.url("/op")}?name=retention-plan&amp;key={ui.esc(f"{pc}:" if pc else "")}{ui.esc(p["key"])}">'
            f'{ui.hidden("token", token)}<button type="submit" class="btn sm ghost">'
            f'{"지울 것 고르기" if p.get("clean_hand") else retention_clean.wording(p)("지울 것 보기")}</button></form>'
            f'{_sub("재 보기만 한다")}')


def _partial_item(m):
    """「일부만 잼」 풀이 — 측정 오류 줄의 「외 n줄」로 못 읽은 폴더 수를 센다(판단 38)."""
    err = str(m.get("err") or "").split(" · ")[0]
    if "시간 초과" in err:
        return "<b>일부만 잼</b> " + ui.esc("시간 안에 다 못 재 크기가 덜 셌다 — 실제는 이보다 크다")
    n = (1 + int(_MORE_LINES.search(err).group(1))) if _MORE_LINES.search(err) else (1 if err else 0)
    text = (f"권한이 없어 못 읽은 폴더 {n}곳은 크기에서 빠졌다 — 실제는 이보다 크다" if n
            else "권한이 없어 못 읽은 폴더가 크기에서 빠졌다 — 실제는 이보다 크다")
    return "<b>일부만 잼</b> " + ui.esc(text)


def _detail_items(p, m, v, job, lead):
    """상세 줄의 조각들(이미 이스케이프한 HTML) — 긴 글은 전부 여기다. 비우기 까닭과 일부만 잰 풀이가 앞에 선다."""
    items = [lead] if lead else []
    if m.get("partial"):
        items.append(_partial_item(m))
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


def _place_row(p, m, job, rounds, now, token):
    v = retention.judge(p, m, job, now)
    m = m or {}
    size = retention.fmt_bytes(m.get("bytes"))
    if m and not m.get("exists", True):
        size = "없음"
    entries = _sub(f"항목 {m['entries']:,}개") if m.get("entries") is not None else ""
    grow = retention.weekly_growth(rounds, p["key"])
    grow_html = (ui.esc(("+" if grow > 0 else "") + retention.fmt_bytes(grow)) if grow is not None
                 else '<span class="muted">기록 7일 미만</span>')
    oldest = (ui.esc(retention._days(m["oldest_days"])) if m.get("oldest_days") is not None else "—")
    word, lead, form = _clean(p, job)
    clean_html = _plan_form(p, token) if form else f'<span class="muted">{ui.esc(word)}</span>'
    items = _detail_items(p, m, v, job, lead)
    owner = (f'<span class="ret-id">{ui.esc(p["owner"] or "주인 없음")}</span>{_sub(p["disposal"])}')
    main = (f'<tr id="{ui.esc(p["key"])}" class="ret-main{" has-detail" if items else ""}">'
            + _td("자리", f'<b>{ui.esc(p["label"])}</b>{_sub(retention.place_where(p, m))}', "place")
            + _td("주인·처분", owner, "owner")
            + _td("현재 크기", ui.esc(size) + entries + _sub(_limit_text(p)), "num")
            + _td("가장 오래된 것", oldest, "num")
            + _td("주간 증가", grow_html, "num")
            + _td("정리 잡", _job_cell(p, job, now), "job")
            + _td("상태", _status_cell(v, m, job), "st")
            + _td("비우기", clean_html, "clean")
            + "</tr>")
    if not items:
        return main
    detail = (f'<tr class="ret-detail"><td colspan="{len(COLS)}"><div class="ret-dl">'
              + "".join(f"<span>{x}</span>" for x in items) + "</div></td></tr>")
    return main + detail


def _table(bodies, cols, cls=""):
    """`bodies` 는 tbody 마다의 줄 HTML 목록이다."""
    head = "".join(f"<th>{ui.esc(c)}</th>" for c in cols)
    tb = "".join(f"<tbody>{''.join(rows)}</tbody>" for rows in bodies)
    return f'<div class="ret-wrap"><table class="ret-t{(" " + cls) if cls else ""}"><thead><tr>{head}</tr></thead>{tb}</table></div>'


# ── 손으로 지운 기록 ───────────────────────────────────────────────────

def _rec_state(rec):
    """기록 상태 → 알약 HTML."""
    state, c = rec["state"], rec["counts"]
    end, w = rec.get("end") or {}, retention_clean.wording(rec["start"])
    if state == "running":
        return ui.pill("idle", w("지우는 중"), "hourglass_top")
    if state == "cut":
        return ui.pill("warn", "중간에 멈춤", "warning")
    if state == "busy" and rec["start"].get("clean_hand"):       # 손 자리에는 정리 잡이 없다(이슈 #20846)
        return ui.pill("idle", "지우지 않음") + _sub(retention_clean.HAND_BUSY)
    if state == "busy":
        return ui.pill("idle", w("지우지 않음 — 정리 잡이 도는 중"))
    if state == "blocked":
        return ui.pill("bad", w("지우다 멈춤" if c.get("removed") else "지우지 않음"), "report_problem") + (
            _sub(str(end.get("blocked") or "")))
    if c.get("failed"):
        return ui.pill("bad", w("일부 못 지움"), "report_problem")
    if not c.get("removed"):
        return ui.pill("idle", w("지운 것 없음"))                  # 남기거나 이미 없었던 것뿐 — 초록 「지움」이 아니다
    return ui.pill("ok", w("지움"), "check_circle_outline")


def _kept_until(rec, now):
    """옮긴 기록의 「HDD 에 <날짜> 까지」 — 지난 뒤에는 끝났다고 말한다. 옮긴 것이 없거나 지운 기록이면 빈 글."""
    move = retention_clean.record_move(rec["start"])
    if not move or not rec["counts"].get("removed"):
        return ""
    if _dt.datetime.fromtimestamp(now).date() > move["due"]:
        return f"{move['name']} 에 둔 날 끝남({move['due']})"
    return f"{move['name']} 에 {move['due']} 까지"


def _rec_row(rec, now, count_col, pc=""):
    start, c = rec["start"], rec["counts"]
    w = retention_clean.wording(start)
    end = rec.get("end") or {}
    href = retention_far.record_href(pc, rec["no"]) if pc else f"{retention_clean_page.RECORD_PREFIX}{int(rec['no'])}"
    label = start.get("label") or start.get("key") or ""
    notes = [x for x in (_kept_until(rec, now),) if x]
    if c.get("kept"):
        names = " · ".join(str(x) for x in (c.get("kept_names") or ()) if x)
        notes.append(f"남김 {int(c['kept'])}" + (f" — {names}" if names else ""))
    if c.get("failed"):
        notes.append(f"{w('못 지움')} {int(c['failed'])}")
    if c.get("unknown"):
        notes.append(f"결과 모름 {int(c['unknown'])}")
    if c.get("skipped"):
        notes.append(f"{'안 고름' if start.get('clean_hand') else '뺌'} {int(c['skipped'])}")
    before, after = start.get("before"), end.get("after")
    if before and after:
        disk = retention.disk_change_text(before, after)
    elif before:
        disk = f"{w('지우기 전')} {retention.disk_text(before)}"
    else:
        disk = "—"
    where = (f'<a href="{ui.esc(ui.url(href))}">{ui.esc(label)}</a>'
             f'<span class="sub">{_rec_state(rec)} {ui.esc(" · ".join(notes))}</span>')
    return ('<tr class="ret-main">'
            + _td("때", ui.ts(start.get("at")))
            + _td("자리 · 결과", where, "place")
            + _td(count_col, ui.esc(f"{int(c.get('removed') or 0):,}개"), "num")
            + _td("크기", ui.esc(retention.fmt_bytes(int(c.get("removed_bytes") or 0))), "num")
            + _td("디스크 남은 자리", ui.esc(disk), "owner")
            + "</tr>")


def _records_section(recs, pl, now, pc=""):
    """기록 절. 옮기는 자리가 대장에 있거나 보이는 기록에 옮긴 것이 있으면 두 갈래를 함께 부르는 「비운」이다(설계 판단 70)."""
    both = any(retention_clean.is_move(x) for x in [*pl, *(r["start"] for r in recs)])
    did, do_, look = ("비운", "비우면", "「지울 것 보기」·「옮길 것 보기」") if both else ("지운", "지우면", "「지울 것 보기」")
    count_col = f"{did} 수"
    out = [f'<h2 id="cleaned" class="sect ret-h">손으로 {did} 기록</h2>']
    if not recs:
        out.append(f'<div class="ret-empty">{ui.icon("receipt_long")}<span>{look}에서 {do_} 여기에 '
                   f'때·자리·개수·크기와 {did} 목록이 남는다. 정리 잡이 {did} 양은 자리마다 「정리 잡」 칸과 '
                   f'<a href="{ui.esc(ui.url("/batch"))}">배치 화면</a>에 있다.</span></div>')
        return "".join(out)
    out.append(_table([[_rec_row(r, now, count_col, pc) for r in recs]], ("때", "자리 · 결과", count_col, "크기", "디스크 남은 자리"), "ret-rec"))
    return "".join(out)


def _read_records(now):
    """(최근 기록들, {마운트: 오늘 기록}) — 기록 파일을 못 읽어도 화면은 산다."""
    try:
        recs = retention_clean.recent_records(RECORDS_SHOWN)
    except Exception as e:  # noqa: BLE001
        print(f"[retention_page] 손으로 지운 기록을 못 읽었다: {e}", file=sys.stderr)
        recs = []
    try:
        today = retention_clean.today_by_mount(now)
    except Exception as e:  # noqa: BLE001
        print(f"[retention_page] 오늘 지운 기록을 못 읽었다: {e}", file=sys.stderr)
        today = {}
    return recs, today


# ── 대장에 없는 큰 자리 ─────────────────────────────────────────────────

def _unlisted(last, note=None):
    """`note` 는 머리 밑의 한 줄(다른 PC 의 것) — 없으면 이 PC 의 훑기 설정을 말한다."""
    items = (last or {}).get("unlisted") or []
    scans = (last or {}).get("scan") or []
    scan_s = retention.scan_settings()
    out = ['<h2 id="unlisted" class="sect ret-h">대장에 없는 큰 자리</h2>',
           f'<p class="ret-note">{ui.esc(note)}</p>' if note is not None else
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
    out.append(_table([rows], ("경로", "잔여 크기")))
    return "".join(out)


# ── 다른 PC ───────────────────────────────────────────────────────────

def _far_names():
    """고를 수 있는 다른 PC 들. 거울을 못 훑으면 빈 목록이다(등록부 알림이 말한다)."""
    return retention_far.names()


def _picker(names, pc):
    """PC 고르개 — 다른 PC 가 없으면 빈 글."""
    if not names:
        return ""
    return ui.view_bar([(PATH + (f"?pc={n}" if n else ""), n or HERE, n == pc, f'data-pact="pc-{ui.esc(n)}"') for n in ("", *names)], label="PC")


def acts(names):
    """폰 떠 있는 메뉴 「이 화면」의 PC 마다 한 칸."""
    if not names:
        return ()

    def say(n):
        return n if len(n) <= ui.ACT_NAME_MAX else f"{n[:4]}…{n[-3:]}"
    return tuple((f"pc:{n or HERE}", say(n or HERE), ACT_ICON, f"pc-{n}") for n in ("", *names)[:ui.ACTS_MAX])


def _far_clean(pc, p, m, job, token):
    """다른 PC 의 비우기 칸 → (칸 HTML, 상세 줄 조각 또는 빈 글). `job` 은 관제소가 든 그 자리 정리 잡이다."""
    if not m.get("exists", True):
        return "경로 없음", ""
    short, lead, form = _clean(p, job, here=False)
    if form and retention_far.able(p):
        return _plan_form(p, token, pc), lead
    if form:
        short, lead = "정리 잡이 맡는다", "<b>비우기 없음</b> 다른 PC 에서는 손으로 비우는 길이 없다. 그 PC 의 정리 잡이 비운다"
    return ui.esc(short), lead


def _far_place(pc, key, m, known, jobs, rounds, now, token):
    p = known.get(key) or {"key": key, "label": m.get("label") or key, "path": m.get("path") or ""}
    v = retention.judge({**p, "runner": ""}, m, None, now)          # 정리 잡의 판정은 관제소가 하고 배치 이력이 말한다
    size = retention.fmt_bytes(m.get("bytes")) if m.get("exists", True) else "없음"
    entries = _sub(f"항목 {m['entries']:,}개") if m.get("entries") is not None else ""
    grow = retention.weekly_growth(rounds, key)
    cell, lead = _far_clean(pc, p, m, jobs.get(key), token) if key in known else ("—", "")
    items = [x for x in (lead, ui.esc(v["size_why"]), ui.esc(str(m.get("err") or ""))) if x]
    where = retention.members_where(m.get("path") or "", m["members"]) if m.get("members") is not None else m.get("path") or ""
    row = (f'<tr id="{ui.esc(key)}" class="ret-main{" has-detail" if items else ""}">'
           + _td("자리", f'<b>{ui.esc(p["label"])}</b>{_sub(where)}', "place")
           + _td("현재 크기", ui.esc(size) + entries + (_sub(_limit_text(p)) if key in known else ""), "num")
           + _td("가장 오래된 것", ui.esc(retention._days(m["oldest_days"])) if m.get("oldest_days") is not None else "—", "num")
           + _td("주간 증가", ui.esc(("+" if grow > 0 else "") + retention.fmt_bytes(grow)) if grow is not None
                 else '<span class="muted">기록 7일 미만</span>', "num")
           + _td("상태", ui.pill("idle", "못 잼") if v["size_ok"] is None else _status_cell(v, m, None), "st")
           + _td("비우기", cell, "clean") + "</tr>")
    if items:
        row += (f'<tr class="ret-detail"><td colspan="{len(FAR_COLS)}"><div class="ret-dl">'
                + "".join(f"<span>{x}</span>" for x in items) + "</div></td></tr>")
    return row


def _far_records(pc, pl, now):
    """그 PC 에서 손으로 비운 기록. 못 읽은 것과 없는 것을 가른다."""
    try:
        return _records_section(retention_far.look(pc, recent=True)["recent"], pl, now, pc)
    except farside.Trouble as e:
        why = e.why
    except (KeyError, TypeError, ValueError, AttributeError) as e:
        print(f"retention: {pc} 의 비운 기록을 못 그렸다 — {e!r}", file=sys.stderr)
        why = "기록의 꼴을 못 읽었다"
    return '<h2 id="cleaned" class="sect ret-h">손으로 비운 기록</h2>' + _far_unknown(why)


def _far_unknown(why):
    return f'<div class="ret-empty ret-away">{ui.pill("idle", pcmark.UNKNOWN)}<span>{ui.esc(why)}</span></div>'


def _render_far(pc, now, token):
    """다른 PC 의 화면. 그 PC 가 보낸 기록의 꼴이 어긋나도 고르개와 화면은 선다."""
    try:
        return _far_rounds(pc, json.loads(farside.ask(pc, "retention", {}, timeout=FAR_WAIT_S)[1])["rounds"], now, token)
    except farside.Away as e:
        return _far_unknown(f"{e.why}. 이 PC 의 보관 자리는 창구가 다시 닿으면 보인다.")
    except farside.Trouble as e:
        return _far_unknown(e.why)
    except (ValueError, KeyError, TypeError, AttributeError, IndexError, ArithmeticError) as e:
        print(f"retention: {pc} 의 기록을 못 그렸다 — {e!r}", file=sys.stderr)
        return _far_unknown(f"{pc} 의 기록의 꼴을 못 읽었다. 두 PC 의 코드가 다르면 갱신한 뒤에 보인다.")


def _far_rounds(pc, rounds, now, token):
    good = [r for r in rounds if "places" in r]
    last = good[-1] if good else None
    failed = rounds and "places" not in rounds[-1]
    bad = ui.alert("마지막 측정이 실패했다", rounds[-1].get("err") or "", "아래 크기는 그 전 측정 값이다" if last else "") if failed else ""
    if not last:
        return bad or ui.empty(f'{repo_state.josa(pc, "은", "는")} 아직 안 쟀다 — 배치 잡 「보관 자리 크기 재기」가 그 PC 에서 돌면 보인다')
    pl = retention.places([])
    known, jobs = {p["key"]: p for p in pl}, retention.job_views(pl)
    disks = {d["path"]: d for d in last.get("df") or ()}
    parts = ['<div class="ret-head">'
             + "".join(ui.pill(_disk_kind(d), f'디스크 {d["path"]} {retention.disk_text(d)}') for d in sorted(disks.values(), key=lambda d: -d["pct"]))
             + f'<span class="ret-meta">크기와 남은 자리는 {ui.ts(last.get("at") or _iso(last["ts"]))} 측정</span></div>']
    if now - last["ts"] > retention.MEASURE_STALE_SEC:
        parts.append(ui.stale_chip(f"측정이 {retention._days((now - last['ts']) / 86400)} 전 값이다", f"{pc} 에서 보관 자리 크기 재기가 돌지 않았다 — 배치 화면의 이력을 봐라"))
    parts.append(bad)
    parts += [f'<p class="meta">{ui.pill("warn", "대장 항목 건너뜀")} {ui.esc(e)}</p>' for e in last.get("ledger_errors") or ()]
    parts.append(f'<p class="ret-note">「지울 것 보기」는 {ui.esc(pc)} 에서 지금 지울 수 있는 것을 재 본다. 지우는 것은 목록과 확인을 거친 뒤이고, 그 PC 에서 돈다.</p>')
    order = sorted(last["places"].items(), key=lambda x: (-(x[1].get("bytes") or -1), x[0]))
    parts.append(_table([[_far_place(pc, k, m, known, jobs, good, now, token) for k, m in order]], FAR_COLS))
    parts.append(_far_records(pc, pl, now))
    parts.append(_unlisted(last, "그 PC 가 훑은 " + ", ".join(last.get("roots") or ()) + " 아래에서 대장 자리를 뺀 잔여가 큰 경로다."))
    return "".join(parts)


# ── 화면 ──────────────────────────────────────────────────────────────

def render(now=None, token="", pc=""):
    """본문 HTML. `token` 은 「지울 것 보기」 폼(`POST /op`)에 들어간다. `pc` 는 고른 다른 PC 이고, 없거나 모르는 이름이면 이 PC 다."""
    now = time.time() if now is None else now
    names = _far_names()
    pick = _picker(names, pc if pc in names else "")
    if pc in names:
        return f'{CSS}<div class="ret">{pick}{_render_far(pc, now, token)}</div>'
    errors = []
    pl = retention.places(errors)
    rounds = retention.read_rounds()
    good = [r for r in rounds if "places" in r]
    last = good[-1] if good else None
    jobs = retention.job_views(pl)
    measured = (last or {}).get("places") or {}
    order = sorted(pl, key=lambda p: (-((measured.get(p["key"]) or {}).get("bytes") or -1), p["key"]))
    groups = disk_groups(order, now)
    recs, today = _read_records(now)
    parts = [CSS, '<div class="ret">', pick]
    head = [f'<a class="rc-disk" href="#disk-{ui.esc(_slug(g["mount"]))}">'
            + ui.pill(_disk_kind(g["row"]), f'디스크 {g["mount"]} {retention.disk_text(g["row"])}') + "</a>"
            for g in groups if g["mount"] is not None]
    when = f'크기는 {ui.ts(last.get("at") or _iso(last["ts"]))} 측정 · ' if last else ""
    head.append(f'<span class="ret-meta">{when}남은 자리는 지금 값</span>')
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
    # 옮기는 자리는 상한까지 앞당겨 비우기도 한다(결정 20588.2) — 그런 자리가 있는 대장에서 「알림 문턱」은 틀린 글이다
    tail = ("상한을 넘으면 알린다. 상한까지 앞당겨 비우는 자리는 그 자리 글에 적혀 있다. 「옮길 것 보기」가 있는 자리는 지우지 않고 "
            "다른 디스크로 옮긴다." if any(retention_clean.is_move(p) for p in pl) else "상한은 알림 문턱이다.")
    parts.append('<p class="ret-note">자리는 놓인 디스크마다 묶었다. 「지울 것 보기」는 그 자리 정리 잡과 같은 기준으로 지금 '
                 '지울 수 있는 것을 재 본다 — 지우는 것은 목록과 확인을 거친 뒤다. ' + tail + "</p>")
    if any(p.get("clean_hand") for p in pl):
        parts.append('<p class="ret-note">「지울 것 고르기」가 있는 자리는 정리 잡이 없다. 고르고 확인한 것만 지운다.</p>')
    bodies = [[_group_head(g, today)]
              + [_place_row(p, measured.get(p["key"]), jobs.get(p["key"]), good, now, token) for p in g["places"]]
              for g in groups]
    parts.append(_table(bodies, COLS))
    parts.append(_records_section(recs, pl, now))
    parts.append(_unlisted(last))
    parts.append("</div>")
    return "".join(parts)


def render_page(token="", pc=""):
    """`GET /retention` — 화면 한 장. `token` 은 「지울 것 보기」 폼에 들어간다."""
    return ui.page("보관 현황", render(token=token, pc=pc), active=PATH, subtitle="보관 정책 대장과 마지막 측정", acts=acts(_far_names()))
