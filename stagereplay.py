"""stagereplay — 이슈의 원래 기록을 사건으로 뽑고 굴려 단계 옮김을 되살린다(이슈 #20328 덩어리 ①, 설계서 2.3·2.5). 순수 — DB 를 열지 않는다.

정본은 시안 판단표 1회차 15.1 과 시안 사본 `specs/2026-12-12-flow-dash-mockups/extract.py` 의 `events_for`·`St`·`_step` 이다.
시안은 사본 DB 를 전역으로 읽었고, 여기서는 부르는 쪽(`stagelog`)이 행 목록을 넘긴다.

- `events(issue_row, sev_rows, log_rows, req_rows, dec_rows, pans_n)` → 사건 목록(시각순). 단계를 바꾸는 사건과 표지 사건
  (결정·한도·충돌·세션 뜸과 섬·이어달리기·인계)이 함께 든다 — 표지 사건은 덩어리 ③(재생)이 쓴다.
- `roll(events, pans_n)` → 단계 옮김과 되돌이 `[(at, from, to, kind, ref, pans_left)]`. 첫 줄의 from 은 None.

단계 낱말은 `issuestage.judge` 의 `name` 이다(설계서 2.2). 시안의 「끝」은 머지가 한 번이라도 착지했으면 「쓸 수 있음」, 아니면
「끝남」이다(설계서 2.5 — 머지됐는데 안 내보낸 채 닫히면 굴리기가 이미 「내보내기」에 세운다)."""
import re

import issuestage

NOT_YET, USABLE, ENDED = issuestage.NOT_YET, issuestage.USABLE, issuestage.ENDED
_END = "끝"                 # 굴리는 동안의 「끝」 — 내보낼 때 `_word` 가 쓸 수 있음·끝남으로 가른다

# 단계를 바꿀 수 있는 사건과 그 정확도(설계서 2.3). 나머지 종류는 표지 사건이다
STAGE_KINDS = ("create", "launch", "design", "pan_start", "mr", "red", "canceled", "merged", "ship", "close", "reopen")
# 단계가 그대로여도 되돌이 줄을 쓰는 사건(설계서 2.2 끝 줄)
LOOP_KINDS = ("red", "merged", "reopen")
APPROX_KINDS = ("launch", "design", "reopen")

LOG_TAGS = ("[합격선]", "[시안", "[설계", "[판 장부]", "[머지 실패]", "[배포]", "[push]", "[인계 잠금] continue",
            "[계정 여유 대기]", "[계정 여유 재개]", "[인계]", "[절단")
_SESS_ON = ("launch", "auto_launch", "attach")
_SESS_OFF = ("report", "close", "round_cut", "cleanup", "acct_wait", "self_merge_wait", "conflict_merge_wait",
             "hold_off", "resv_on")
_PAN_RE = re.compile(r"\[판 장부\] 판 (\d+): .*→ (\S+)")


def ts(s):
    """기록 시각 → `YYYY-MM-DDTHH:MM:SS`(사이 칸 꼴도 받는다). 없으면 None."""
    return s.replace(" ", "T")[:19] if s else None


def _ev(at, kind, ref, why="", repo="", pan=0):
    return {"at": ts(at), "kind": kind, "ref": ref, "acc": "approx" if kind in APPROX_KINDS else "rec",
            "why": why, "repo": repo or "", "pan": pan}


def _pan_no(v):
    try:
        return max(int(v or 0), 0)
    except (TypeError, ValueError):
        return 0


def events(issue_row, sev_rows, log_rows, req_rows, dec_rows, pans_n):
    """이슈 하나의 사건 목록 — dict(at, kind, ref, acc, why, repo, pan), 시각순(같은 시각은 만듦이 먼저, 나머지는 넣은 차례).

    issue_row: id·created·done_at. sev_rows: 그 이슈의 `session_event`(id·at·kind·detail), id 차례.
    log_rows: 그 이슈의 `issue_log`(id·at·text — 머리만 있으면 된다), id 차례. req_rows: 그 이슈의 `merge_request`(id·created·updated·
    state·repo·pan) 에 `merge_progress.finished_at` 을 붙인 것, id 차례. dec_rows: 그 이슈의 `issue_decision`(id·seq·created·
    answered_at·deferred_at). pans_n: 판 장부의 판 수(「안 함」 뺌, 없으면 0) — 착지 설명 글에만 쓴다."""
    iid = issue_row["id"]
    ev = [_ev(issue_row["created"], "create", f"issue:{iid}", "만듦")]
    for e in sev_rows:
        k, ref = e["kind"], f"session_event:{e['id']}"
        if k in ("launch", "auto_launch") and not (e.get("detail") or "").startswith("merge-"):
            ev.append(_ev(e["at"], "launch", ref, "세션 띄움"))
        elif k == "acct_wait":
            ev.append(_ev(e["at"], "limit_on", ref, "계정 한도로 멈춤"))
        elif k == "conflict_merge_wait":
            ev.append(_ev(e["at"], "conflict_on", ref, "머지 충돌 예측으로 기다림"))
        elif k == "self_merge_woken":
            ev.append(_ev(e["at"], "conflict_off", ref, "머지 기다림 풀림"))
        elif k == "reopen":
            ev.append(_ev(e["at"], "reopen", ref, "다시 엶"))
    for e in sev_rows:
        k, ref = e["kind"], f"session_event:{e['id']}"
        if k in _SESS_ON:
            ev.append(_ev(e["at"], "sess_attach" if k == "attach" else "sess_on", ref, "세션 뜸"))
        elif k in _SESS_OFF:
            ev.append(_ev(e["at"], "sess_off", ref, "세션 섬"))
        if k == "resv_on":
            ev.append(_ev(e["at"], "resv_on", ref, "예약"))
    for lg in log_rows:
        t, ref = (lg["text"] or "")[:200], f"issue_log:{lg['id']}"
        if not t.startswith(LOG_TAGS):
            continue
        if t.startswith(("[합격선]", "[시안", "[설계")):
            ev.append(_ev(lg["at"], "design", ref, t.split("]")[0] + "]"))
        elif t.startswith("[판 장부]"):
            m = _PAN_RE.match(t)
            if m and m.group(2) == "진행":
                ev.append(_ev(lg["at"], "pan_start", ref, f"판 {m.group(1)} 시작"))
        elif t.startswith("[머지 실패]"):
            mm = re.match(r"\[머지 실패\] (\S+)", t)
            ev.append(_ev(lg["at"], "red", ref, "머지 빨강" + (f" · {mm.group(1)}" if mm else "")))
        elif t.startswith(("[배포]", "[push]")):
            ev.append(_ev(lg["at"], "ship", ref, t.split("]")[0] + "]"))
        elif t.startswith("[인계 잠금] continue"):
            ev.append(_ev(lg["at"], "relay", ref, "이어달리기"))
        elif t.startswith("[계정 여유 재개]"):
            ev.append(_ev(lg["at"], "limit_off", ref, "한도 풀려 다시 띄움"))
        elif t.startswith(("[인계]", "[절단")):
            ev.append(_ev(lg["at"], "handoff", ref, t.split("]")[0] + "]"))
    for r in req_rows:
        ref, repo, pan = f"merge_request:{r['id']}", r.get("repo") or "", _pan_no(r.get("pan"))
        ev.append(_ev(r["created"], "mr", ref, f"머지 등록 · 큐 {r['id']}", repo, pan))
        if r["state"] == "canceled":
            ev.append(_ev(r["updated"], "canceled", ref, f"머지 요청 거둠 · 큐 {r['id']}", repo, pan))
        if r["state"] == "merged":
            note = f" · 판 {pan}/{pans_n} 착지" if pans_n and pan else ""
            ev.append(_ev(r.get("finished_at") or r["updated"], "merged", ref, f"머지 초록 · 큐 {r['id']}{note}", repo, pan))
    for d in dec_rows:
        ref = f"issue_decision:{d['id']}"
        ev.append(_ev(d["created"], "dec_on", ref, f"결정 {iid}.{d['seq']} 물음"))
        if d.get("answered_at"):
            ev.append(_ev(d["answered_at"], "dec_off", ref, f"결정 {iid}.{d['seq']} 답"))
        elif d.get("deferred_at"):
            ev.append(_ev(d["deferred_at"], "dec_off", ref, f"결정 {iid}.{d['seq']} 밀어 둠"))
    if issue_row.get("done_at"):
        ev.append(_ev(issue_row["done_at"], "close", f"issue:{iid}", "닫힘"))
    ev = [e for e in ev if e["at"]]
    ev.sort(key=lambda e: (e["at"], e["kind"] != "create"))
    return ev


class St:
    """굴리는 상태 — 단계, 닫힘, 요청이 걸린 저장소, 머지됐는데 안 내보냄, 판 수와 착지한 판, 착지가 한 번이라도 있었나."""

    def __init__(self, n=0):
        self.stage, self.closed, self.pend, self.unship = None, False, set(), False
        self.N, self.landed, self.merged_any = n, set(), False

    def left(self):
        return self.N - len(self.landed)


def step(s, e):
    """사건 하나를 굴린다(시안 `_step` 의 단계 몫). 자리는 `issuestage.judge` 사다리를 따른다 — 판이 둘 이상 남은 채 걸린 요청은
    구현(판 머지 중), 닫힌 이슈는 걸린 요청이 있으면 머지, 머지됐는데 안 내보냈으면 내보내기."""
    kind, repo, pan = e["kind"], e.get("repo") or "", e.get("pan") or 0
    stage = s.stage
    if kind == "create":
        stage = NOT_YET
    elif kind in ("launch", "design"):
        stage = "설계" if stage in (None, NOT_YET) else stage
    elif kind == "pan_start":
        stage = "구현"
    elif kind == "reopen":
        s.closed = False
        stage = "구현" if stage == _END else stage
    elif kind in ("mr", "red"):
        if kind == "mr":
            s.pend.add(repo)
        stage = "구현" if (s.N and s.left() >= 2 and not s.closed) else "머지"
    elif kind == "canceled":
        s.pend.discard(repo)
        if stage == "머지":
            stage = "내보내기" if s.unship else (_END if s.closed else "구현")
    elif kind == "merged":
        s.pend.discard(repo)
        s.merged_any = True
        if pan:
            s.landed.add(pan)
        if s.N and s.left() > 0 and not s.closed:
            stage = "구현"
        else:
            s.unship = True
            stage = "머지" if s.pend else "내보내기"
    elif kind == "ship":
        if s.unship:
            s.unship = False
            if stage == "내보내기":
                stage = _END
    elif kind == "close":
        s.closed = True
        stage = "머지" if s.pend else ("내보내기" if s.unship else _END)
    s.stage = stage


def _word(s):
    """굴리는 상태의 단계 → 기록 낱말(설계서 2.2)."""
    if s.stage == _END:
        return USABLE if s.merged_any else ENDED
    return s.stage


def roll(evs, pans_n):
    """사건 목록 → `[(at, from, to, kind, ref, pans_left)]`. 단계가 바뀐 사건마다 한 줄, 단계가 그대로인 `red`·`merged`·`reopen`
    은 from = to 되돌이 줄이다. 첫 줄의 from 은 None 이고, 첫 단계가 서기 전의 되돌이는 없다. pans_left 는 판 장부가 있을 때 남은 판 수."""
    s = St(pans_n)
    out = []
    for e in evs:
        if e["kind"] not in STAGE_KINDS:
            continue
        frm = _word(s) if s.stage is not None else None
        step(s, e)
        to = _word(s) if s.stage is not None else None
        left = s.left() if s.N else None
        if to is None:
            continue
        if to != frm or (frm is not None and e["kind"] in LOOP_KINDS):
            out.append((e["at"], frm, to, e["kind"], e["ref"], left))
    return out
