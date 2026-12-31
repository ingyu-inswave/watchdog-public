"""「이슈 스카이라인」 화면 `/skyline` — 열린 이슈를 이슈의 단계 칸마다 건물로, 높이는 그 단계에 머문 시간(이슈 #20328 판 2).

셸(`render_page`)은 뼈대와 지난 값만 그린다. 값은 `web/skyline.js` 가 `/skyline/data`(`reply`)에서 30초마다 받아 그린다 — 지도는
화면 폭·높이로 자리를 재는 그림이라 서버가 HTML 을 짓지 않고 모형(`skyline_model.build`) 그대로 JSON 으로 보낸다. 판단은 모형이
다 하고 스크립트는 그리기만 한다.

캐시는 「지난 값」 하나다(SWR): 성공한 모형을 `cache.save(CACHE_NAME, …)` 로 남기고, 셸은 그것을 쪽에 실어 처음부터 흐린 지난 값으로
그린 뒤 새 값을 받는다(시안 R4.19 「처음 열 때만 읽는 중」). tracker 를 못 읽으면 응답이 `ok: false` 와 지난 값이고, 화면은
「못 읽음」 띠와 흐린 지난 값이다(R4-21). 받기가 2분 넘게 멈추면 머리에 「갱신 멈춤 n분」(R2-18).

목록은 「행 → 판 공용 부품」이다(`rowpanel.row`, 시안 R4.17) — 단계·문제마다 행 하나를 화면 밖에 그려 두고, 칸이나 건물을 누르면
스크립트가 그 행을 연다(`esqRowPanel.show` — 데스크톱은 오른쪽 판, 폰은 아래 시트). 판의 줄이 그 단계의 이슈다.

다시 보기(판 3)는 지도 아래 시간 띠(`#sk-band`)에서 든다 — 띠 막대는 30초 갱신마다 오는 `band`, 사건 목록은 들어갈 때 한 번
`?replay=1` 로 받는다(`skyline_replay`). 화면은 처음 상태에 사건을 덮기만 한다."""
import datetime as dt
import json
import sqlite3
import sys

import cache
import dash_collect
import defaults
import flow_view
import issuestage
import rowpanel
import skyline_model as sm
import skyline_replay
import ui

PATH = "/skyline"
DATA_PATH = "/skyline/data"
TITLE = "이슈 스카이라인"
CACHE_NAME = "skyline-v1"            # 꼴 번호는 모형 반환 꼴이 바뀌면 올린다
LAST_GOOD_TTL_S = 7 * 86400
POLL_S = 30                          # 「지금」 갱신 간격(시안 R4.17 — 1회차 15.3 의 30초)
STALE_S = 120                        # 이만큼 받지 못하면 「갱신 멈춤」(낡은 수 문턱 — 코드 상수, R4.21)
SET_KEYS = ("stagemap.base_days", "stagemap.base_pct", "stagemap.window_h", "stagemap.replay_s", "stagemap.skip_lead",
            "stagemap.age_step_min", "stagemap.wall_cycle", "stagemap.wall_now_s", "stagemap.wall_replay_s",
            "stagemap.wall_night", "stagemap.wall_shift")
ACT_WALL = ("wall", "전광판", "bedtime_off", "sk-wall")
ACT_RECOUNT = ("recount", "다시 세기", "refresh", "sk-recount")
PROB_ICON = {"red": "p-red", "me": "p-me", "limit": "p-limit", "conflict": "p-conflict"}


def settings(conn):
    """설정 열하나(R4.21) — {키 끝: 값}. 못 읽으면 공장값."""
    out = {}
    for k in SET_KEYS:
        factory = defaults.coerce(k, str(defaults.spec(k).default))   # 공장값도 읽은 값과 같은 꼴(int·bool)로
        try:
            out[k.split(".", 1)[1]] = defaults.get(conn, k) if conn is not None else factory
        except Exception:  # noqa: BLE001 — 설정 표가 없는 옛 DB
            out[k.split(".", 1)[1]] = factory
    return out


def live_issues():
    """산 세션이 붙은 이슈 번호 집합 — 세션 목록 캐시(`sessionlist`)에서, 기다리지 않는다. 목록을 아직 못 모았거나 등록부를 못 읽었으면
    None(모형이 「일하는 중」을 모른다고 적는다). 끝난 회차(쉬는 세션 포함)는 뺀다 — esqdash 의 「awaiting·working」과 같은 셈."""
    import sessionlist as sl
    try:
        (rows, notes, _h), stale = sl._assembled(False, None, wait=False)
    except Exception as e:  # noqa: BLE001
        print(f"[skyline] 세션 목록 읽기 실패: {type(e).__name__}: {e}", file=sys.stderr)
        return None
    if sl.live_rows(rows, notes, sl.list_state(stale)) is None:
        return None
    return {r["iid"] for r in rows if r.get("live") and r.get("iid") is not None and r.get("group") != "ended"}


# ── 판 재료(행 → 판) ─────────────────────────────────────────────────
def _line(b):
    """판 줄 하나 — 그 이슈로 가는 링크. 둘째 줄은 무리 · 문제 · 이 단계 머문 시간 · 다음 할 일(시안 `rowHTML`)."""
    bits = [b["grp_n"]] + ([b["prob_n"]] if b["prob"] else [])
    if b["lane"]:
        bits.append(f"이 단계 {issuestage.dur(b['dwell']) if b['dwell'] is not None else '모름'}{'(추정)' if b['approx'] else ''}"
                    + (" · 기준 안" if b["over"] is False else ""))
    else:
        bits.append(b["stage"])
    if b["red_n"]:
        bits.append(f"빨강 {b['red_n']}회")
    return (f'<a href="{ui.addr("/issues/" + str(b["id"]))}" data-iid="{b["id"]}">#{b["id"]} {ui.esc(b["title"])}'
            f' — {ui.esc(" · ".join(bits))} · <b>{ui.esc(b["next"])}</b></a>')


def _panel_row(key, title, tail, issues, empty):
    lines = "".join(_line(b) for b in issues)
    return rowpanel.row(key=key, icon="", icon_html="", title_html=ui.esc(title), tail_html=ui.esc(tail),
                        acts_html=rowpanel.acts(lines, "") if lines else "",
                        info_html="" if lines else ui.esc(empty))


def rows_html(m):
    """단계 다섯·문제 넷·단계 밖 — 판을 열 행들. 줄 차례는 오래된 것이 앞이다(R4-9)."""
    iss = m["issues"]
    out = []
    for s in m["stages"]:
        rs = [iss[str(i)] for i in s["ids"]]
        base = f"기준 {s['base_txt']} · " if s["base_txt"] else ""
        out.append(_panel_row(f"sky-{s['k']}", f"{s['k']} {s['n']}건 · {base}넘음 {s['over']}",
                              "오래된 차례" + (" · 병목" if s["bn"] else ""), rs, "이 단계에 진행 이슈 0건"))
    for k, ids in m["probs"].items():
        out.append(_panel_row(f"sky-p-{k}", f"{sm.PROB_NAME[k]} {len(ids)}건", "오래된 차례",
                              [iss[str(i)] for i in ids], f"{sm.PROB_NAME[k]} 0건"))
    off = [iss[str(i)] for i in m["off"]]
    out.append(_panel_row("sky-off", f"단계 밖 진행 {len(off)}건", "단계 없음 · 시작 전 · 단계 모름", off, "단계 밖 진행 0건"))
    return "".join(out)


def _open():
    """tracker 읽기 전용 연결 — 이름으로 읽는 행(`stagelog.current` 가 `r["issue_id"]` 로 읽는다)."""
    conn = dash_collect.open_ro()
    conn.row_factory = sqlite3.Row
    return conn


# ── 값 ──────────────────────────────────────────────────────────────
def _last():
    hit = cache.load(CACHE_NAME, ttl=LAST_GOOD_TTL_S)
    if not hit or not isinstance(hit[0], dict) or "model" not in hit[0]:
        return None
    return hit[0]


def reply(now=None, live=None, conn=None, replay=False):
    """`GET /skyline/data` — {"ok", "at", "model", "rows", "set", "band"} 또는 못 읽었을 때 {"ok": False, "err", "last"(지난 값 또는 None)}.
    `live`·`conn` 은 시험이 넣는다(없으면 세션 목록 캐시·tracker 읽기 전용).

    재생 모형(`skyline_replay`, 판 3)에서 시간 띠 `band` 와 칸 폭 재료 `stages[].maxn` 을 늘 싣고, `replay=True`(쿼리 `replay=1` —
    다시 보기에 들어갈 때 한 번)면 사건 목록 통째를 `replay` 에 싣는다. 재생 모형이 실패해도 지금 모형은 선다 — 둘을 빼고
    `replay_err` 한 줄(화면은 시간 띠를 「다시 보기를 못 읽음」으로)."""
    now = now or dt.datetime.now().replace(microsecond=0)
    own = conn is None
    try:
        if own:
            conn = _open()
        st = settings(conn)
        m = sm.build(conn, now, live_issues() if live is None else live,
                     base_days=int(st["base_days"]), base_pct=int(st["base_pct"]),
                     window_h=int(st["window_h"]))
        got = {"ok": True, "at": m["now"], "model": m, "rows": rows_html(m), "set": st}
        try:
            rp = skyline_replay.cached(conn, now, m, window_h=int(st["window_h"]))
            for s in m["stages"]:
                s["maxn"] = rp["maxn"][s["k"]]
            got["band"] = rp["band"]
            if replay:
                got["replay"] = rp
        except Exception as e:  # noqa: BLE001 — 다시 보기를 못 지어도 지금은 선다
            print(f"[skyline] 재생 모형 실패: {type(e).__name__}: {e}", file=sys.stderr)
            for s in m["stages"]:
                s.pop("maxn", None)
            got["replay_err"] = f"{type(e).__name__}: {e}"
    except Exception as e:  # noqa: BLE001 — 못 읽음은 화면이 「못 읽음」 띠로 말한다(R4-21)
        print(f"[skyline] tracker 읽기 실패: {type(e).__name__}: {e}", file=sys.stderr)
        return {"ok": False, "err": f"{type(e).__name__}: {e}", "last": _last()}
    finally:
        if own and conn is not None:
            conn.close()
    try:
        cache.save(CACHE_NAME, {k: v for k, v in got.items() if k != "replay"})   # 사건 목록은 지난 값에 안 남긴다
    except Exception as e:  # noqa: BLE001 — 지난 값을 못 남겨도 지금 값은 선다
        print(f"[skyline] 지난 값 저장 실패: {type(e).__name__}: {e}", file=sys.stderr)
    return got


# ── 셸 ──────────────────────────────────────────────────────────────
def _cfg(st):
    return {"src": ui.addr(DATA_PATH), "poll": POLL_S, "stale": STALE_S, "set": st}


def render_page(token="", q=None, conn=None):
    """`GET /skyline` — 뼈대 + 지난 값(있으면) + 스크립트. 값은 스크립트가 곧바로 받는다."""
    del token, q
    own = conn is None
    try:
        if own:
            conn = _open()
        st = settings(conn)
    except Exception:  # noqa: BLE001 — 설정을 못 읽어도 공장값으로 선다
        st = settings(None)
    finally:
        if own and conn is not None:
            conn.close()
    last = _last()
    if last:   # 지난 값의 판 줄은 처음 만든 요청의 링크 접두를 든다 — 이 요청에서 다시 짓는다
        try:
            last = {**last, "rows": rows_html(last["model"])}        # 캐시에서 읽은 값은 다음 화면과 나눠 쓴다 — 베낀다(이슈 #20673)
        except Exception:  # noqa: BLE001 — 모형 꼴이 안 맞으면 그대로 둔다
            pass
    # `<` 를 모두 \u003c 로 — `</script>` 닫기와 `<!--<script>` 이중 이스케이프 상태 둘 다 막는다(저장소 관례 `fieldstart.py`)
    blob = json.dumps(last, ensure_ascii=False).replace("<", "\\u003c") if last else "null"
    names = " · ".join(["시작 전"] + list(sm.COLS))
    body = (f'<style>{ui.SKYLINE_CSS}</style>'
            f'<div class="skyr" id="sky-root" data-sky data-cfg="{ui.esc(json.dumps(_cfg(st), ensure_ascii=False))}" '
            f'role="region" aria-label="{TITLE}">'
            f'<header class="sk-top" id="sk-top"><div class="sk-meta"><b>읽는 중</b></div></header>'
            f'<div class="sk-stage" id="sk-stage"><div class="sk-msg">{ui.icon("progress_activity")}'
            f'<p>트래커에서 진행 이슈를 읽는 중</p><p class="sub">{names}</p></div></div>'
            f'<section class="sk-band" id="sk-band" aria-label="다시 보기" hidden></section>'
            f'<section class="sk-foot" id="sk-foot" aria-label="문제와 읽는 법"></section>'
            f'<nav class="sk-bar" id="sk-bar" aria-label="전광판"><button type="button" class="sk-btn" data-sk-wall '
            f'data-pact="{ACT_WALL[3]}" title="전광판 끄기 (Esc)">{ui.icon("bedtime_off")}<span>전광판 끄기</span></button>'
            f'<button type="button" hidden data-sk-retry data-pact="{ACT_RECOUNT[3]}">다시 세기</button></nav></div>'
            f'<div class="sk-rows" id="sk-rows" aria-hidden="true"></div>'
            f'<script type="application/json" id="sk-last">{blob}</script>'
            f"<script>{ui.TABROW_JS}</script><script>{ui.SWIPE_JS}</script><script>{ui.ROWPANEL_JS}</script><script>{ui.SKYLINE_JS}</script>")
    # 이슈 화면의 셋째 탭이다(#20328 판 2 눈 점검 — 사용자 답 「이슈 화면 안에 탭으로」). 제목은 「이슈」, 제목 줄 탭은 이슈 목록과 같은
    # 「작업 · 내가 할 일 · 끝남 · 만든 순 · 스카이라인」에 이 탭이 켜진다. 메뉴 칸은 없고 레일·서브탭은 이슈 자리가 켜진다(`active="/issues"`)
    # 폰의 머리는 껍데기가 그리고 탭 줄이 없어, 거기서는 이 화면의 이름이 선다(최근 2주, 전체 지도와 같다)
    return ui.page("이슈", body, active="/issues", acts=(ACT_WALL, ACT_RECOUNT), stage_name=flow_view.SKY_NAME, head=(flow_view.SKY_NAME, None, None),
                   head_tabs=flow_view.tabs_html({}, flow_view.SKY))
