"""timeline — 이슈 상세의 시간순 기록(이슈 #1081, 계획서 #1055 §3.5 A·§5.3).

판 4(#1080)가 깐 2단의 왼쪽 단에서 기록 절(회차 카드, 리포트·커밋 카드, 이전 회차, 회차 이전 기록,
댓글·결정 로그)을 **세로선 하나**로 접는다. 절이 종류별로 흩어져 있으면 "무엇이 어떤 차례로
일어났나"를 사람이 머릿속에서 다시 꿰어야 했다 — #1049 는 결정 물음, 답, 다음 회차 발사, 커밋, 머지가
네 카드에 갈라져 있었다.

두 층이다.

- `events(conn, iid, …)` — 조립기. **DB 만 읽는다**(`issue_summary.snapshot` 과 같은 계약). 사건을
  시각 오름차순으로 낸다(종류, 시각, 회차 번호, 원본 행). git 은 호출자가 이미 한 일(`commits.discover`
  의 발견분)을 인자로 받을 뿐 여기서 부르지 않는다.
- `render(…)` — 세로선 html. 상세(`section`)는 새것이 위이고 작업 흐름 패널은 시간 순이다(이슈 #2309). 회차 시작 상자는 `verdict.round_parts` 를 그대로 쓴다(범위 diff 검증,
  나란히 놓기, 증적, 판정 — 회차 카드와 한 벌). 로그 행은 호출자(`issues.py`)가 그린다: 고치기 폼,
  출처 배지, 태그 줄 접기가 거기 산다.

**접은 것은 지운 것이 아니다**(이슈 #802 의 계약을 잇는다) — 「이전 기록」 접이 안에도 사건은 전부 DOM 에
있고, `#log<id>` 딥링크는 브라우저가 닫힌 접이를 스스로 편다. `?editlog=` 가 접힌 행을 가리키면
서버가 접이를 연 채로 낸다."""
import datetime as _dt

import commits
import gatelog
import gitlog
import issue_report_view
import reserve
import sessionlist
import sessionref
import tracker
import ui
import verdict

# 같은 시각이면 이 차례다(계획서 §5.3) — 등록 → 회차 시작 → 로그 → 결정 → 커밋 → 리포트 → 머지 →
# 후속 → 회차 끝. 회차 시작이 로그보다 앞인 이유: 발사 로그(`[결정 재개]` 등)는 대개 발사와 같은 초에
# 남고, 그 줄이 "이 회차가 왜 떴나"를 말하므로 회차 머리 뒤에 서야 읽힌다.
RANK = {"create": 0, "round": 1, "log": 2, "dec_q": 3, "dec_a": 3, "commit": 4,
        "commits": 4, "report": 5, "merge": 6, "merged": 6, "child": 7, "round_end": 8}
# 머지 결과로 치는 끝 상태 — 이때만 `updated` 가 결과 시각이다(waiting·approved·running 의 updated 는
# 승인이나 워커가 집은 시각이라 결과가 아니다).
MERGE_END = ("merged", "failed", "canceled")
# 같은 회차의 연속 커밋이 이만큼이면 앞 COMMIT_SHOW 건만 펴고 나머지를 접는다 — 머지 큐가 브랜치를
# 통째로 박으면 한 회차에 커밋 20건이 줄줄이 서서 그 앞뒤 사건이 화면 밖으로 밀렸다.
COMMIT_RUN_MIN = 4
COMMIT_SHOW = 3
# 상세가 펴 두는 새 사건 수(이슈 #2309, 시안 B) — 그보다 이른 것은 접는다. 접힐 것이 한 건이면 접지 않는다: 요약 줄
# 하나로 바꿔 봐야 줄지 않는다(이슈 #802 의 로그 접기가 쓰던 판단과 같다).
TL_OPEN = 3

# 접이 요약에 세는 종류 이름(사람 말). 키가 없는 종류는 여기서 빠지지 않게 `_kind_label` 이
# 종류 키를 그대로 낸다.
KIND_LABEL = {"create": "등록", "round": "회차 시작", "round_end": "회차 끝", "log": "기록",
              "dec_q": "결정 물음", "dec_a": "결정 답", "commit": "커밋", "commits": "커밋",
              "report": "리포트", "merge": "머지 등록", "merged": "머지 결과", "child": "후속"}
_DEC_STATE = {"open": "답 대기", "expired": "만료", "dropped": "취소", "carried": "이월"}
_MERGE_RESULT = {"merged": ("okf", "check_circle", "머지됨"), "failed": ("warn", "warning", "머지 실패"),
                 "canceled": ("", "close", "머지 취소")}


def norm(at):
    """시각 원문 → 정렬과 비교에 쓰는 지역 시각 `YYYY-MM-DDTHH:MM:SS`. 못 읽으면 ''.

    tracker 는 지역 시각(오프셋 없음)인데 커밋 `at` 은 `+09:00` 이 붙고 mangru 는 `Z` 다 — 글자 그대로
    견주면 같은 순간이 다른 자리에 선다. 바꾸는 규칙은 화면 시각(`ui.ts`)과 한 벌이다."""
    d, _has_time = ui._parse_ts(at)
    return d.strftime("%Y-%m-%dT%H:%M:%S") if d else ""


def _ev(kind, at, row, rnd=None, rows=None):
    return {"kind": kind, "at": norm(at), "round": rnd, "row": row, "rows": rows or []}


def round_ends(sess, agents=None):
    """회차(세션 행 id) → 끝난 시각(지역 시각 문자열). **끝 시각을 아는 회차만** 든다(계획서 §5.3).

    시각은 mangru `last_activity_at` 이 먼저고, 그 행이 없을 때만 대화 기록 꼬리를 연다
    (`sessionlist.ended_at` 과 같은 우선순위 — 그 함수의 「회차 끝 → 회차 시작」 대체값은 지어낸 시각이라
    여기서는 쓰지 않는다). 아직 도는 세션은 끝이 아니다: `agents`(bg id → 행)에 있고 상태가 done 이
    아니면 뺀다. `agents` 가 None(조회 실패)이거나 bg id 가 없는 행(커밋·붙이기로 들어온 대화형 세션)이면
    가장 최근 회차는 살았는지 모르니 뺀다 — 모르는 것을 "끝남"으로 그리면 사람은 세션이 멈췄다고 읽는다.

    같은 세션이 행 여럿으로 붙었으면(승계·붙이기) 끝은 그 세션의 마지막 행 한 번만 낸다."""
    asc = sorted(sess, key=lambda s: (s["created"], s["id"]))
    sids = [s["claude_sid"] for s in asc if s.get("claude_sid")]
    try:
        mrows = sessionref.get().by_id(sids) if sids else {}
    except Exception:                                       # noqa: BLE001
        mrows = {}      # 제공자 결함이 상세를 죽이면 안 된다(`sessionref._Guard` 와 같은 판단)
    last_of = {}
    for s in asc:
        last_of[s.get("bg_id") or f'#{s["id"]}'] = s["id"]
    latest = asc[-1]["id"] if asc else None
    out = {}
    for s in asc:
        bg = s.get("bg_id") or ""
        if last_of.get(bg or f'#{s["id"]}') != s["id"]:
            continue
        if s["id"] == latest and (agents is None or not bg):
            # 조회가 실패했거나, bg id 가 없어(커밋·붙이기로 들어온 대화형 세션) 살았는지 물을 길이 없다
            continue
        if agents is not None and bg and bg in agents and (agents[bg] or {}).get("state") != "done":
            continue
        sid = s.get("claude_sid") or ""
        if not sid:
            continue
        mrow = mrows.get(sid)
        z = (mrow or {}).get("last_activity_at") or ("" if mrow else sessionlist._transcript_last(sid))
        d = sessionlist.utc_to_kst(z) if z else None
        if d is None:
            continue
        end = d.strftime("%Y-%m-%dT%H:%M:%S")
        if end >= norm(s["created"]):
            out[s["id"]] = end
    return out


def _round_of(starts, at):
    """시각 → 회차 번호(1부터) — 그 시각 이전에 시작한 마지막 회차. 첫 회차보다 이르면 None.
    경계 규칙은 `tracker.commits_in_session`·`verdict._bucket` 과 같다(이 회차 시작 ~ 다음 회차 시작)."""
    n = None
    for i, st in enumerate(starts, 1):
        if at and at >= st:
            n = i
        else:
            break
    return n


def _group_commits(evs):
    """같은 회차의 **연속** 커밋이 COMMIT_RUN_MIN 건 이상이면 사건 하나(`commits`)로 묶는다. 사이에 다른
    사건이 끼면 연속이 아니다 — 묶으면 그 사건이 커밋 무리 뒤로 밀려 차례가 거짓말을 한다."""
    out, run = [], []

    def flush():
        if len(run) >= COMMIT_RUN_MIN:
            out.append({"kind": "commits", "at": run[0]["at"], "round": run[0]["round"],
                        "row": run[0]["row"], "rows": [e["row"] for e in run]})
        else:
            out.extend(run)
        run.clear()

    for e in evs:
        if e["kind"] == "commit" and (not run or run[-1]["round"] == e["round"]):
            run.append(e)
            continue
        flush()
        if e["kind"] == "commit":
            run.append(e)
        else:
            out.append(e)
    flush()
    return out


def events(conn, iid, *, found=(), ends=None, keep_logs=()):
    """이슈 `iid` 의 사건 — 시각 오름차순 목록. 사건은 dict(kind, at, round, row, rows).

    - found: `commits.discover` 의 발견분(등록분과 겹치면 등록분이 이긴다 — `commits.merge_rows`)
    - ends: `round_ends` 의 결과 — 없으면 회차 끝 사건을 안 낸다
    - keep_logs: 결정 물음 상자로 접히는 로그(`issue_decision.log_id`)라도 따로 낼 로그 id —
      `?editlog=` 가 그 줄을 가리키면 고치기 폼이 설 자리가 있어야 한다

    묶기: 같은 분(分) 안의 결정 물음은 한 상자(`dec_q`, rows), 같은 분·같은 답한 이의 답은 한 줄
    (`dec_a`, rows), 같은 회차의 연속 커밋 넷 이상은 한 사건(`commits`, rows)."""
    issue = tracker.get(conn, iid)
    if issue is None:
        return []
    ends = ends or {}
    sess = list(reversed(tracker.sessions_for(conn, iid)))      # 오래된 순 — 회차 번호
    starts = [norm(s["created"]) for s in sess]
    evs = [_ev("create", issue["created"], issue)]
    for n, s in enumerate(sess, 1):
        evs.append(_ev("round", s["created"], s, n))
        if s["id"] in ends:
            evs.append({"kind": "round_end", "at": ends[s["id"]], "round": n, "row": s, "rows": []})
    decs = [dict(r) for r in tracker.decisions(conn, iid)]
    import decisions as dmod        # decisions 는 issues 를 함수 안에서 부른다 — 여기도 늦게 묶는다
    # 답 그림의 지워진 첨부(이슈 #2403 판단 25) — 물음 상자의 그림 줄이 점선 칸으로 그린다. 렌더에는 conn 이 없어 여기서 잰다.
    # 이슈의 모든 답 그림을 한 번에(`gone_map`, 판 3 — 그림마다 따로 묻지 않는다)
    gone = dmod.gone_map(conn, decs)
    for d in decs:
        if d["id"] in gone:
            d["_gone"] = gone[d["id"]]
    dec_logs = {d["log_id"] for d in decs if d.get("log_id")} - set(keep_logs or ())
    logs = list(reversed(tracker.logs(conn, iid)))
    log_at = {e["id"]: norm(e["at"]) for e in logs}
    for e in logs:
        if e["id"] not in dec_logs:
            evs.append(_ev("log", e["at"], e, _round_of(starts, norm(e["at"]))))

    def q_at(d):
        # 물음의 시각은 물음을 남긴 로그의 시각이 먼저다 — `decisions.backfill` 이 옛 로그에서 결정을 지어 낼 때
        # `created` 에 **채운 날**(2026-09-08)을 박았다. 그 값을 그대로 쓰면 옛 이슈의 물음 상자가 닫힘 뒤로 간다
        # (2026-10-14 라이브 백업 실측: 로그와 분이 다른 결정 174건, 전부 로그가 먼저다).
        cands = [x for x in (log_at.get(d.get("log_id")), norm(d["created"])) if x]
        return min(cands) if cands else ""

    qs = {}
    for d in sorted(decs, key=lambda d: (q_at(d), d["seq"])):
        qs.setdefault(q_at(d)[:16], []).append(d)
    ask = bool(qs) and tracker.is_ask(conn, iid)     # 팀원 요청의 물음은 요청 카드에서 답한다(이슈 #20494 판 3 정한 것 10)
    for rows in qs.values():
        at = q_at(rows[0])
        evs.append({"kind": "dec_q", "at": at, "round": _round_of(starts, at), "row": rows[0],
                    "rows": rows, "ask": ask})
    ans = {}
    # 채워 넣은 답(`answered_by='backfill'`)은 답 줄을 안 낸다 — `answered_at` 이 채운 날이라 그 날짜에 서면
    # 거짓 차례다. 답 글은 물음 상자의 답 칸에 그대로 있다.
    for d in sorted((d for d in decs if d.get("answered_at") and d.get("answered_by") != "backfill"),
                    key=lambda d: (d["answered_at"], d["seq"])):
        ans.setdefault((norm(d["answered_at"])[:16], d.get("answered_by") or ""), []).append(d)
    for rows in ans.values():
        at = norm(rows[0]["answered_at"])
        evs.append({"kind": "dec_a", "at": at, "round": _round_of(starts, at), "row": rows[0],
                    "rows": rows})
    for r in reversed(tracker.reports_for(conn, iid)):
        evs.append(_ev("report", r["created"], r, _round_of(starts, norm(r["created"]))))
    for c in reversed(commits.merge_rows(tracker.commits_for(conn, iid), list(found or ()))):
        at = c.get("at") or c.get("recorded") or ""
        evs.append(_ev("commit", at, c, _round_of(starts, norm(at))))
    for m in tracker.merge_reqs_for(conn, iid):
        evs.append(_ev("merge", m["created"], m, _round_of(starts, norm(m["created"]))))
        if m.get("state") in MERGE_END and m.get("updated"):
            evs.append(_ev("merged", m["updated"], m, _round_of(starts, norm(m["updated"]))))
    for c in tracker.chain_of(conn, iid):
        if c.get("parent_id") == iid:
            evs.append(_ev("child", c["created"], c, _round_of(starts, norm(c["created"]))))
    # 시각을 못 읽은 사건(`at` 빈 값)은 맨 끝이다 — 맨 앞에 서면 "등록보다 먼저 일어난 일"로 읽힌다.
    order = sorted(range(len(evs)), key=lambda i: (evs[i]["at"] or "~", RANK[evs[i]["kind"]], i))
    return _group_commits([evs[i] for i in order])


# ── 렌더 ──────────────────────────────────────────────────────────────────

def when(at):
    """줄 끝 시각 `HH:MM` — 날짜는 세로선의 날짜 띠(`_day`)가 말한다. 초까지의 전체 시각은 title 에
    남는다. 시각을 모르면 그렇다고 적는다(빈 칸이면 시각이 없는 사건과 구분이 안 된다)."""
    d, has_time = ui._parse_ts(at)
    if d is None or not has_time:
        return f'<span class="w">{ui.esc(at) if at else "시각 모름"}</span>'
    return (f'<span class="w" title="{d.strftime("%Y-%m-%d %H:%M:%S")}">'
            f'{d.strftime("%H:%M")}</span>')


_WD = "월화수목금토일"


def _day(at):
    """날짜 띠 — 사건의 날짜가 바뀌는 자리에 한 줄. 올해면 `10-13 (월)`, 아니면 연도를 붙인다."""
    d, _h = ui._parse_ts(at)
    if d is None:
        return ""
    fmt = "%m-%d" if d.year == _dt.date.today().year else "%Y-%m-%d"
    return f'<div class="tlday">{d.strftime(fmt)} ({_WD[d.weekday()]})</div>'


def item(kind, at, icon, tx, *, tone="", cls="", attrs="", tail=""):
    """세로선 항목 하나(`.tli`). `tx` 는 호출자가 이스케이프를 끝낸 html 이다. `tail` 은 글 오른쪽에
    붙는 손잡이(로그 고치기 연필 등) 자리다. `data-at` 은 라이브 하네스(`layout.mjs` [17])가 차례를
    재는 값이다."""
    return (f'<div class="tli{" " + cls if cls else ""}" data-kind="{kind}"'
            f' data-at="{ui.esc(at)}"{attrs}><div class="ic"><span class="{tone}">{ui.icon(icon)}</span></div>'
            f'<div class="tx">{tx}</div>{tail}</div>')


def _rnd(e):
    return f'{e["round"]}회차' if e.get("round") else ""


def _dur(start, end):
    a, b = sessionlist.kst(start), sessionlist.kst(end)
    if not a or not b or b < a:
        return ""
    m = int((b - a).total_seconds() // 60)
    if m < 1:
        return "1분 안"
    if m < 60:
        return f"{m}분"
    h, m = divmod(m, 60)
    if h < 24:
        return f"{h}시간 {m}분" if m else f"{h}시간"
    d, h = divmod(h, 24)
    return f"{d}일 {h}시간" if h else f"{d}일"


def _answer_html(d):
    if d.get("state") == "answered":
        opt = (f'<span class="opt">{int(d["answer_opt"])}</span>'
               if d.get("answer_opt") is not None else "")
        ans = d.get("answer") or ""
        if d.get("answer_opt") is not None:
            # 답 글이 같은 번호로 시작하면(`1) …`·`1. …`) 동그라미와 겹친다 — 글 쪽 번호를 걷는다.
            for pre in (f'{int(d["answer_opt"])})', f'{int(d["answer_opt"])}.'):
                if ans.startswith(pre):
                    ans = ans[len(pre):].lstrip()
                    break
        import decisions as dmod    # 답 꼬리는 「· 그림 n장 · 파일 m개」 글로 — 붙은 것은 곁의 줄(`_answer_strip`, 이슈 #2403 판단 25)
        return f'{opt}{dmod.answer_parts(ans, d["issue_id"], esc=ui.esc, count=True)}'
    return f'<span class="muted">{ui.esc(_DEC_STATE.get(d.get("state"), d.get("state") or ""))}</span>'


def _answer_strip(d):
    """답한 결정의 그림·파일 줄(이슈 #2403 판단 25, `decisions.answer_got_html`) — 물음 상자 접이(`details.tdq`) **밖**에 둔다:
    요약 줄 안이면 칸을 누를 때 접이가 열리고 닫힌다. 누르면 같은 화면 덮개(`web/talkmedia.js`)로 연다."""
    if d.get("state") != "answered" or not d.get("answer"):
        return ""
    import decisions as dmod
    return dmod.answer_got_html(d["issue_id"], d["answer"], d.get("_gone", ()))


def _dec_open(iid, d, text, anchor, ask=False):
    """답을 기다리는 결정 한 줄(이슈 #1326 결정 13·30) — 주소 · 물음 · 상태(「답 대기 · 제안 …」 또는 「직접 답할
    결정」)와 「결정 대기에서 답하기」 링크(`#d<id>`) 하나. 답 조작은 두지 않는다 — 한 결정에 답하는 곳은 결정 대기
    카드 한 곳이다(같은 결정을 두 곳·두 꼴로 답하던 r1 점검 H1). 타임라인은 오래된 항목을 접고 작업 흐름 패널은 꼬리만
    그려 유일한 답 자리가 못 된다. 링크는 카드의 그 결정으로 옮기며 선택지 접이를 연다(`web/decide.js`, JS 가 없으면
    이동만). 로그 원문(고치기 연필)과 알림 딥링크 자리(`id="log<id>"`)는 이 줄에 남는다. 팀원 요청(`ask`)의 물음은 결정 대기가 아니라
    요청 카드에서 답하므로 링크가 「요청 카드에서 답하기」(`#ask-card`)다(이슈 #20494 판 3 정한 것 10)."""
    import decisions as dmod        # decisions 는 issues 를 함수 안에서 부른다 — 여기도 늦게 묶는다
    p = dmod.decision_model(d)["suggest"]
    state = f'답 대기 · 제안 {ui.esc(p["short"])}' if p else "답 대기 · 직접 답할 결정"
    src = (f'<details class="tdq-src"><summary>세션이 남긴 원문</summary><div class="tdq-b">{text}</div></details>'
           if text else "")
    return (f'<div class="tq"{anchor}><span class="a">{int(iid)}.{int(d["seq"])}</span>'
            f'<div class="tq-m"><div class="tq-q">{ui.esc(d["title"])}</div><div class="tq-st">{state}</div>{src}</div>'
            + (_ask_jump(iid) if ask else
               f'<a class="jump" href="#d{int(d["id"])}" data-jump="{int(d["id"])}">결정 대기에서 답하기</a>') + '</div>')


def _ask_jump(iid):
    import askcard                  # 늦은 import — askcard 가 issues 를 함수 안에서 싣는다
    return f'<a class="jump" href="{ui.esc(ui.addr(askcard.card_loc(iid)))}">{askcard.GOTO_TEXT}</a>'


def _reopen_form(token, d, keep, *, lock=None):
    """답한 결정의 「다시 열기」(이슈 #1326 결정 25) — 종전 `POST /decisions/<id>/reopen` 에 진입점만 더한다. 상세로
    돌아오는 칸(keep)을 싣는다. 사람이 그 자리에서 되돌릴 만한 최근 답(되돌림 구역과 같은 `REVERT_DAYS`)에만 선다 —
    오래된 결정을 다시 여는 길은 `/decisions?f=all` 이 그대로 지킨다. 팀 이슈의 서버에 간 결정(`lock`,
    `tracker.team_lock_check` 술어)은 되돌리기가 거절되므로(이슈 #2294 판 C 3.3) 그리지 않는다."""
    import decisions as dmod
    if d.get("state") != "answered" or (d.get("answered_at") or "") < dmod._cutoff_iso(dmod.REVERT_DAYS):
        return ""
    if lock and lock("issue_decision", d["id"]):
        return ""
    kept = "".join(ui.hidden(k, v) for k, v in keep)
    return (f'<form class="reo" action="{ui.base()}/decisions/{int(d["id"])}/reopen" method="post">'
            + ui.hidden("token", token) + kept
            + '<button type="submit" class="btn ghost sm"' + ui.tip("다시 열어 사람이 답하게 한다")
            + '>다시 열기</button></form>')


def _dec_q(token, iid, e, dec_log, keep=(), lock=None):
    """결정 물음 상자 — 같은 분에 물은 결정을 한 상자에(번호, 물음, 답). 물음마다 접이 하나다: 펴면 물음을
    남긴 로그 원문(선택지까지)과 고치기 연필이 나온다. 그 로그 행을 따로 안 내는 대신(중복) 원문과
    딥링크 자리(`id="log<id>"`)를 여기서 지킨다 — 알림이 그 주소로 들어온다. `dec_log(log id)` 는 그
    원문 html 이고, 로그가 이미 따로 서는 경우(고치기 폼을 편 줄)는 빈 문자열이라 자리를 겹쳐 내지 않는다.
    열린 결정은 상태 한 줄 + 「결정 대기에서 답하기」(`_dec_open`, 이슈 #1326). `keep` 은 「다시 열기」 폼의 복귀 갈래다."""
    rows = e["rows"]
    open_n = sum(1 for d in rows if d.get("state") == "open")
    items = []
    for d in rows:
        lid = d.get("log_id")
        text = dec_log(lid) if lid else ""
        anchor = f' id="log{int(lid)}"' if text else ""
        if d.get("state") == "open":
            items.append(_dec_open(iid, d, text, anchor, ask=e.get("ask", False)))
            continue
        if not text and d.get("body"):
            text = ui.esc(d["body"]).replace("\n", "<br>")
        body = f'<div class="tdq-b">{text}</div>' if text else ""
        items.append(
            '<div class="tdq-w">'
            f'<details class="tdq"{anchor}><summary>'
            f'<span class="a">{int(iid)}.{int(d["seq"])}</span>'
            f'<span class="dq">{ui.esc(d["title"])}</span>'
            f'<span class="ans">{_answer_html(d)}</span></summary>{body}</details>'
            + _answer_strip(d) + _reopen_form(token, d, keep, lock=lock) + '</div>')
    head = (f'<b>결정 필요 {len(rows)}건</b>'
            + (f' {ui.pill("warn", f"답 대기 {open_n}")}' if open_n else "")
            + (f' <span>· {_rnd(e)}</span>' if e.get("round") else "") + when(e["at"]))
    return item("dec_q", e["at"], "priority_high",
                f'<div class="tcard"><div class="tcard-h">{head}</div>'
                f'<div class="tcard-b">{"".join(items)}</div></div>',
                tone="warn", cls="boxed")


def _dec_a(iid, e):
    import decisions as dmod        # decisions 는 issues 를 함수 안에서 부른다 — 여기도 늦게 묶는다
    rows = e["rows"]
    by = dmod.ANSWERED_BY_LABEL.get(rows[0].get("answered_by") or "", "자동")
    addrs = " · ".join(f'{int(iid)}.{int(d["seq"])}' for d in rows)
    return item("dec_a", e["at"], "check_circle",
                f'<span class="who">결정 {len(rows)}건 답함</span> · {ui.esc(by)}{when(e["at"])}'
                f'<span class="tsub">{ui.esc(addrs)}</span>', tone="ok")


def _round_box(e, parts):
    s = e["row"]
    bits = verdict.session_bits(s)
    if s.get("model"):
        bits.insert(0, ui.esc(s["model"]) + (f' · effort {ui.esc(s["effort"])}' if s.get("effort") else ""))
    p = parts or {}
    body = (p.get("diff") or (NO_COMMITS if p.get("no_commits") else "")) \
        + p.get("compare", "") + p.get("evidence", "") + p.get("verdict", "")
    head = (f'<b>{e["round"]}회차 시작</b>'
            + (f' <span>· {" · ".join(bits)}</span>' if bits else "") + when(e["at"]))
    if not body:
        return item("round", e["at"], "play_circle", head, tone="acc", attrs=f' id="round{int(s["id"])}"')
    return item("round", e["at"], "play_circle",
                f'<div class="tcard"><div class="tcard-h">{head}</div>'
                f'<div class="tcard-b">{body}</div></div>',
                tone="acc", cls="boxed", attrs=f' id="round{int(s["id"])}"')


def _commit_line(r, at):
    """커밋 한 줄 — 미머지 알약, sha 링크, 제목, 시각, 아래 줄에 브랜치·출처. 조각은 커밋 카드와 한 벌
    (`commits.row_parts`)."""
    p = commits.row_parts(r)
    flag = ui.pill("warn", "미머지") + " " if p["unmerged"] else ""
    sub = " · ".join(x for x in (p["branch"], p["src"]) if x)
    return (f'{flag}<code>{p["cell"]}</code>{p["gh"]} {p["subject"]}{when(at)}'
            + (f'<span class="tsub">{sub}</span>' if sub else ""))


def _commits_group(e):
    rows = e["rows"]
    lines = "".join(f'<div class="tcl">{_commit_line(r, norm(r.get("at") or r.get("recorded")))}</div>'
                    for r in rows[:COMMIT_SHOW])
    more = rows[COMMIT_SHOW:]
    fold = (f'<details class="fold-inline tclmore"><summary>나머지 {len(more)}건</summary>'
            + "".join(f'<div class="tcl">{_commit_line(r, norm(r.get("at") or r.get("recorded")))}</div>'
                      for r in more)
            + '</details>') if more else ""
    head = (f'<span class="who">커밋 {len(rows)}건</span>'
            + (f' · {_rnd(e)}' if e.get("round") else "") + when(e["at"]))
    return item("commits", e["at"], "commit", head + lines + fold)


def merge_parts(e):
    """머지 등록·결과 줄의 조각 → `(icon, tone, head, tail)`(html). 줄 끝 시각은 부르는 쪽이 `head` 와 `tail` 사이에 끼운다.
    정보 면 세로선(`_merge_line`)과 대화 면 이력 줄(`talkview`, #2245)이 같은 링크 셋(큐·커밋·게이트 로그)을 쓴다."""
    import merge_queue          # 머지 큐 화면의 링크 규칙(게이트 로그 유무)을 그대로 쓴다
    m = e["row"]
    repo = merge_queue._repo_of(m)
    label = merge_queue._repo_label(repo)
    if e["kind"] == "merge":
        green = (f'<span class="tsub">초록: {ui.esc(m["green"])}</span>' if m.get("green") else "")
        return ("account_tree", "acc",
                f'<span class="who">머지 큐 <a href="{ui.base()}/merge#mq{int(m["id"])}">{int(m["id"])}</a></span> 등록'
                f' — {ui.esc(label)} <code>{ui.esc(m["branch"])}</code> → {ui.esc(m["base"])}', green)
    ic, icon, word = _MERGE_RESULT.get(m["state"], ("", "account_tree", m["state"]))
    text = m.get("detail") or ""
    sha, _sep, rest = text.partition(" ")
    if m["state"] == "merged" and gitlog.SHA_RE.fullmatch(sha):
        what = (f' <a href="{ui.base()}/git/{ui.esc(repo)}/{ui.esc(sha)}"><code>{ui.esc(sha[:8])}</code></a>'
                f' {ui.esc(rest)}')
    else:
        what = f' {ui.esc(text)}' if text else ""
    log = (f' · <a href="{ui.base()}/merge/{int(m["id"])}/gate">게이트 로그</a>'
           if gatelog.exists(m["id"]) else "")
    return icon, ic, f'<span class="who">{ui.esc(word)}</span>{what} · 큐 {int(m["id"])}{log}', ""


def _merge_line(e):
    icon, tone, head, tail = merge_parts(e)
    return item(e["kind"], e["at"], icon, f'{head}{when(e["at"])}{tail}', tone=tone)


_CHILD_DOT = {"done": "ok", "doing": "warn"}
# 회차 상자의 「커밋 없음」 — 등록분(`issue_commit`)만 센다. 저장소에서 찾은 커밋(git 스캔)은 같은 회차라도 제 줄로
# 따로 서므로, 「기록된 커밋이 없다」고 말하면 바로 아래 커밋 줄과 엇갈린다(리뷰 Minor).
NO_COMMITS = '<p class="meta">이 회차에 등록된 커밋이 없다(저장소에서 찾은 커밋은 제 시각에 따로 선다).</p>'


def _child_line(e):
    c = e["row"]
    return item("child", e["at"], "subdirectory_arrow_right",
                f'<span class="who">후속 등록</span> <a href="{ui.base()}/issues/{int(c["id"])}">#{int(c["id"])}</a>'
                f' {ui.esc(c["title"])} '
                + ui.pill(_CHILD_DOT.get(c["state"], "idle"),
                          reserve.state_word(c))
                + when(e["at"]), tone="acc")


def _one(token, iid, e, *, log_item, dec_log, round_parts, src_frag, keep=(), lock=None):
    k = e["kind"]
    if k == "create":
        return item(k, e["at"], "note_add", f'<span class="who">등록</span>{src_frag}{when(e["at"])}')
    if k == "log":
        return log_item(e["row"])
    if k == "round":
        return _round_box(e, round_parts.get(e["row"]["id"]))
    if k == "round_end":
        s = e["row"]
        took = _dur(norm(s["created"]), e["at"])
        return item(k, e["at"], "stop_circle",
                    f'<span class="who">{e["round"]}회차 끝남</span>'
                    + (f' · {took}' if took else "") + when(e["at"]), cls="sys")
    if k == "dec_q":
        return _dec_q(token, iid, e, dec_log, keep, lock)
    if k == "dec_a":
        return _dec_a(iid, e)
    if k == "commit":
        return item(k, e["at"], "commit", f'커밋 {_commit_line(e["row"], e["at"])}')
    if k == "commits":
        return _commits_group(e)
    if k == "report":
        r = e["row"]
        return item(k, e["at"], "description",
                    f'<div class="tcard"><div class="tcard-h"><b>결과 리포트 {int(r["id"])}</b>'
                    + (f' <span>· {_rnd(e)}</span>' if e.get("round") else "") + when(e["at"])
                    + f'</div><div class="tcard-b"><div class="rows">'
                    f'{issue_report_view.render_row(token, iid, r, lock=lock)}</div></div></div>',
                    tone="ok", cls="boxed")
    if k in ("merge", "merged"):
        return _merge_line(e)
    if k == "child":
        return _child_line(e)
    return ""


def _span(evs):
    ats = [e["at"] for e in evs if e["at"]]
    if not ats:
        return ""
    a, b = ats[0], ats[-1]
    fa = f"{a[5:10]} {a[11:16]}"
    fb = b[11:16] if b[:10] == a[:10] else f"{b[5:10]} {b[11:16]}"
    return fa if fa.endswith(fb) and a[:16] == b[:16] else f"{fa}~{fb}"


def _counts(evs):
    n = {}
    for e in evs:
        lb = KIND_LABEL.get(e["kind"], e["kind"])
        n[lb] = n.get(lb, 0) + (len(e["rows"]) if e["kind"] in ("commits", "dec_q", "dec_a") else 1)
    return " · ".join(f"{k} {v}" for k, v in sorted(n.items(), key=lambda kv: -kv[1]))


def _has_log(e, lid):
    if e["kind"] == "log":
        return e["row"]["id"] == lid
    if e["kind"] == "dec_q":
        return any(d.get("log_id") == lid for d in e["rows"])
    return False


def render(token, iid, evs, *, log_item, dec_log=lambda lid: "", round_parts=None, src_frag="",
           editlog=0, note="", keep=(), lock=None, newest=False):
    """사건 목록(시각 오름차순) → 세로선 html(`.tl`). 기본은 시간 순이고 접지 않는다(작업 흐름 패널).

    - newest: 새것을 위로 그리고 앞 `TL_OPEN` 건만 편다. 나머지는 「이전 기록 N건」 접이다(상세)
    - log_item(row) → 로그 행 하나의 `.tli` html(호출자 몫 — 고치기 폼·출처 배지·태그 줄)
    - dec_log(log id) → 결정 물음 상자가 펼 그 로그의 원문 html(고치기 연필 포함), 없으면 ''
    - round_parts: {세션 행 id: `verdict.round_parts` 결과} — 회차 시작 상자의 곁가지
    - editlog: 고치기 폼을 편 로그 id — 그 줄이 접이 안이면 접이를 연 채로 낸다
    - note: 커밋 자동 수집이 불완전할 때의 사유 한 줄(`commits.discover`) — 조용히 적게 내지 않는다
    - keep: 결정 상자의 답 폼마다 실을 숨은 칸 `(이름, 값)` — 답한 뒤 돌아올 화면(`decisions._back`)
    - lock: `tracker.team_lock_check` 술어 — 팀 이슈의 서버에 간 리포트·결정의 지우기·「다시 열기」 단추를 가린다
      (이슈 #2294 판 C 3.3). None 이면 늘 그린다"""
    round_parts = round_parts or {}

    seen = {"day": ""}

    def one(e):
        # 날짜가 바뀌면 띠 한 줄을 앞에 세운다 — 줄마다 날짜를 적으면 50줄이 같은 글자를 되풀이한다.
        day = (e["at"] or "")[:10]
        band = _day(e["at"]) if day and day != seen["day"] else ""
        if day:
            seen["day"] = day
        return band + _one(token, iid, e, log_item=log_item, dec_log=dec_log, round_parts=round_parts,
                           src_frag=src_frag, keep=keep, lock=lock)

    if newest and len(evs) > TL_OPEN + 1:
        old, top = evs[:-TL_OPEN], evs[-TL_OPEN:]
        opened = " open" if editlog and any(_has_log(e, editlog) for e in old) else ""
        why = " · ".join(x for x in (_counts(old), _span(old)) if x)
        # `data-keep` 도 남긴다 — 딥링크나 `editlog` 로 펴진 접이는 누른 적이 없어 탭 기억(`data-keep-tab`)에 없는데, 그 안에서 폼을 내면
        # 편 화면 기준 자리로 돌아가야 한다. `data-fresh-ok` 는 「다시 열기」 폼이 든 접이를 펴 두어도 화면이 스스로 바뀌게 한다.
        body = ("".join(one(e) for e in reversed(top))
                + f'<details class="tlmore" data-keep="tlmore" data-keep-tab="tlmore" data-fresh-ok{opened}><summary>'
                f'<span class="tlbtn">{ui.icon("more_horiz")} 이전 기록 {len(old)}건'
                f'<span class="why">{ui.esc(why)}</span></span></summary>'
                + "".join(one(e) for e in reversed(old)) + '</details><!--/tlmore-->')
    else:
        body = "".join(one(e) for e in (reversed(evs) if newest else evs))
    warn = f'<p class="meta tlnote">{ui.icon("warning")} {ui.esc(note)}</p>' if note else ""
    # 목록 역할(list)을 주지 않는다 — 접이(details)와 날짜 띠가 세로선의 직계 자식이라 listitem 소유가
    # 깨진다(리뷰 Minor). 이름 붙은 묶음(group)으로 둔다.
    return f'<div class="tl" role="group" aria-label="시간순 기록">{body}</div>{warn}'


def section(token, iid, *, log_item, dec_log, src_frag="", editlog=0, agents=None, keep=(), found=None):
    """상세가 부르는 입구 — 조립(DB), 회차 부품(git 범위 검증), 렌더를 한 번에. 연결은 제 것을 연다
    (`verdict.render_session_cards` 와 같은 관용 — 상세의 연결은 렌더 전에 닫힌다).

    돌려주는 것은 (html, 사건 수)다 — 수는 머리 꼬리 줄의 「기록 N」이 쓴다(이슈 #2309). html 은 「기록 N · 새것이 위」 머리와 새것이
    위인 세로선이다.

    log_item·dec_log·keep: `render` 의 같은 이름 인자. found: 부르는 쪽이 이미 물은 `commits.discover` 의 답 `(행, 사유)` —
    한 화면이 저장소별 커밋 캐시(JSON)를 두 번 풀지 않게(이슈 #20027)."""
    found, note = found if found is not None else commits.discover(iid)
    commits.remember(iid, found)       # 대화 면 흐름 조각이 읽는다(그 GET 은 discover 를 안 부른다)
    conn = tracker.connect()
    try:
        sess = tracker.sessions_for(conn, iid)
        ends = round_ends(sess, agents)
        evs = events(conn, iid, found=found, ends=ends, keep_logs=(editlog,) if editlog else ())
        reports = tracker.reports_for(conn, iid)
        files = tracker.files_for(conn, iid)
        lock = tracker.team_lock_check(conn, iid)   # 렌더는 연결이 닫힌 뒤다 — 번호대를 여기서 읽어 둔다
        rep_b = verdict._bucket(sess, reports)
        file_b = verdict._bucket(sess, files)
        parts = {}
        for s in sess:
            commit_rows = tracker.commits_in_session(conn, iid, s["id"])
            evid = [r for r in file_b.get(s["id"], []) if r.get("evidence")]
            p = verdict.round_parts(conn, iid, s, commit_rows, rep_b.get(s["id"], []), evid)
            p["no_commits"] = not commit_rows
            parts[s["id"]] = p
    finally:
        conn.close()
    recorded = any(e["kind"] in ("commit", "commits") for e in evs)
    return (f'<div class="tlhead">기록 {len(evs)} · 새것이 위</div>'
            + render(token, iid, evs, log_item=log_item, dec_log=dec_log, round_parts=parts, src_frag=src_frag,
                     editlog=editlog, note=note if recorded else "", keep=keep, lock=lock, newest=True), len(evs))
