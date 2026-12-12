"""이슈 상세의 요건 카드(이슈 #1556) — 요건 카드, 달린 이슈 카드, 지정 제안 줄, 계보 카드 입구, 칩 줄 「요건」 칩.

재료는 `requirement.card_data` 가 만들고 여기서는 그리기만 한다. 모양의 계약은 승인된 시안 r2
(`specs/2026-11-08-requirement-card-mockups/decisions.md`)의 판단 표다 — 화면 이름(요건·요청자·받는 사람·받는 사람 물음·
비교본·경과 한눈에 보기·요건 해제·요건 변경·요건으로 지정·요건 내리기)은 사용자가 정한 그대로 쓴다.

조작 폼은 모두 `POST /issues/<id>/req`(`issues.handle_req`)로 가고 JS 없이 돈다(PRG — 처리 뒤 `?rq=<코드>#req` 로 돌아와
셸 한 줄 알림을 띄운다). `web/req_card.js` 가 있으면 `fmt=json` 으로 가로채 10초 되돌리기 알림을 단다. 알림 글은
`toast_text` 한 곳이 낸다(PRG 와 JSON 이 같은 글을 쓴다).

카드의 링크는 인자 없는 평범한 GET 이다 — 연 것을 검토로 적지 않는다(판단 U5)."""
import re

import requirement
import ui
import workspan

# 문턱(판단 10·11, 구현자 몫 「문턱 상수」) — 회차 펼쳐 둘 개수, 완료 접기 문턱, 결정으로 올라가는 기능 물음 수.
# `FEATURE_TO_DECISION` 은 옛 리포트 묶음에서 온 물음에만 쓴다 — 옛 절차는 정말 앞 다섯을 올렸고, 새 흐름의 갈림길은
# 세션이 고른다(#1975 판단 55).
ROUNDS_SHOWN = 3
DONE_FOLD = 3
FEATURE_TO_DECISION = 5
# 달린 이슈 나열 순서(판단 41) — 진행 → 보류 → 열림, 완료는 끝.
_ORDER = {"doing": 0, "hold": 1, "open": 2}
# 물음 종류 순서(판단 5) — 사람이 손댈 것이 위. `requirement.CHECK_KINDS` 셋을 다 담는다.
KIND_ORDER = ("기능", "납품물", "문서")

# PRG 알림 코드(`?rq=`) — 동작 이름과 숫자 하나. 숫자만 받는다: 임의 글이 알림으로 화면에 오르면 안 된다.
_CODE_RE = re.compile(r"(promote|demote|attach|move|same|detach|set)(?:\.([0-9]{1,9}))?")


def toast_text(iid, code):
    """조작 뒤 알림 한 줄 — 코드가 꼴에 안 맞으면 빈 글. 코드는 `issues.handle_req` 가 만든다:
    `promote.<함께 단 수>`, `demote.<뗀 수>`, `attach.<요건>`, `move.<새 요건>`, `same.<요건>`(이미 그 요건에 달려 있어
    아무것도 안 바뀜), `detach.<옛 요건>`, `set`."""
    m = _CODE_RE.fullmatch(code or "")
    if not m:
        return ""
    op, n = m.group(1), m.group(2)
    if op == "promote":
        return f"#{iid} 을 요건으로 지정했다 — {n or 0}건 함께 달림"
    if op == "demote":
        return (f"요건을 내렸다 — 달린 이슈 {n}건을 모두 해제했다" if n and n != "0"
                else "요건을 내렸다 — 달린 이슈는 없었다")
    if op == "set":
        return "요청자·받는 사람을 고쳤다"
    if op == "detach":
        return f"#{iid} 을 요건 #{n} 에서 해제했다" if n else f"#{iid} 은 어느 요건에도 달려 있지 않다"
    if not n:
        return ""
    if op == "move":
        return f"#{iid} 을 요건 #{n} 로 변경했다"
    if op == "same":
        return f"#{iid} 은 이미 요건 #{n} 에 달려 있다 — 바뀐 것이 없다"
    return f"#{iid} 을 요건 #{n} 에 달았다"


# ── 작은 부품 ──────────────────────────────────────────────────────────────────────────

def _none():
    return '<span class="none">비어 있음</span>'


def who_name(raw):
    """요청자 표시(판단 42) — 「이름 <주소>」 꼴이면 이름만 보이고 주소는 `title` 에 둔다. 빈 값은 「비어 있음」."""
    m = re.fullmatch(r"\s*(.+?)\s*<([^<>]+)>\s*", raw or "")
    if m:
        return f'<span title="{ui.esc(m.group(2))}">{ui.esc(m.group(1))}</span>'
    return ui.esc(raw) if (raw or "").strip() else _none()


def md(text):
    """물음 글 — 먼저 HTML 이스케이프하고 백틱 짝만 `<code>` 로 그린다(구현자 몫). 짝이 없는 백틱은 글자 그대로다."""
    return re.sub(r"`([^`\n]+)`", r"<code>\1</code>", ui.esc(text or ""))


# 주소는 접두 없는 콘솔 경로로 짓고 주소 칸에서 `ui.url` 을 부른다 — 그물(`tests/test_base_path.py`)이 칸마다 그 부름을 찾는다.

def _report_path(issue, report):
    return f"/issues/{int(issue)}/report/{int(report)}"


def _file_path(issue, file):
    return f"/issues/{int(issue)}/file/{int(file)}"


def _compare_path(issue, report):
    """비교본 경로. `card_data` 의 `compare`(접두가 붙은 주소)는 있음 표식으로만 쓰고 경로는 같은 꼴로 여기서 짓는다."""
    import requirement
    return f"/issues/{int(issue)}/report/{int(report)}/a/{requirement.COMPARE_FILE}"


def _issue_path(iid, frag=""):
    return f"/issues/{int(iid)}{frag}"


def _form(token, iid, op, back, inner, cls="rq-form"):
    """`POST /issues/<id>/req` 폼 하나 — `data-rq` 가 `web/req_card.js` 의 가로채기 표식이다."""
    return (f'<form class="{cls}" data-rq action="{ui.base()}/issues/{int(iid)}/req" method="post">'
            + ui.hidden("token", token) + ui.hidden("back", back) + ui.hidden("op", op) + inner + '</form>')


def _btn(label, tip=""):
    return f'<button type="submit" class="btn sm ghost"{ui.tip(tip)}>{ui.esc(label)}</button>'


def _pill(k):
    import issues                               # issues 가 이 모듈을 import 한다 — 순환을 부를 때로 미룬다
    if k.get("word") == workspan.PILL_CLOSED_PENDING:        # 닫혔는데 일이 안 끝난 처음 이슈는 초록 「완료」가 아니다(이슈 #20134 판단 44·50)
        return ui.pill("idle", k["word"])
    return issues._pill_for({"state": k["status"]}, k.get("word"))  # 같은 열 계보 카드와 같은 알약(판단 25), 예약은 「예약 12-13」


def _datalist(list_id, reqs):
    opts = "".join(f'<option value="{int(r["id"])}">#{int(r["id"])} {ui.esc(r["title"])}</option>' for r in reqs)
    return f'<datalist id="{list_id}">{opts}</datalist>'


def _num_field(label, list_id):
    return (f'<label class="rq-fld"><span>{ui.esc(label)}</span>'
            f'<input type="text" name="req" inputmode="numeric" list="{list_id}" autocomplete="off" required></label>')


# ── 요건 카드 ──────────────────────────────────────────────────────────────────────────

def _who_block(token, d, back):
    """요청자·받는 사람 두 줄과 함께 고치는 접이 하나(판단 4·42). 폼의 `set` 이름 둘이 「두 칸 다 실었다」는 표식이라
    칸을 지우고 저장하면 비워진다(브라우저는 빈 칸을 안 보낸다 — `issues.handle_set` 과 같은 관례)."""
    rq, rc = d["requester"], d["recipient"]
    hint = ('<p class="rq-hint">비어 있으면 받는 사람 점검을 돌리기 전에 일한 세션이 채운다</p>' if not rc.strip() else "")
    form = _form(token, d["req_id"], "set", back,
                 ui.hidden("set", "requester") + ui.hidden("set", "recipient")
                 + f'<label class="rq-fld"><span>요청자</span>'
                   f'<input type="text" name="requester" value="{ui.esc(rq)}" autocomplete="off"></label>'
                 + f'<label class="rq-fld"><span>받는 사람</span>'
                   f'<input type="text" name="recipient" value="{ui.esc(rc)}" autocomplete="off"></label>'
                 + '<p class="rq-hint">받는 사람은 누구이고 어떤 일을 하는 사람인지 적는다. 받는 사람 점검이 이 사람 눈으로 읽는다</p>'
                 + '<div class="rq-btns"><button type="submit" class="btn sm">저장</button></div>')
    return ('<details class="rq-who"><summary>'
            f'<span class="k">요청자</span><span class="v">{who_name(rq)}</span>'
            f'<span class="gear" title="요청자·받는 사람 고치기">{ui.icon("edit")}</span>'
            f'<span class="k">받는 사람</span><span class="v">{ui.esc(rc) if rc.strip() else _none()}</span>'
            f'</summary>{form}</details>{hint}')


def _q_item(q, n):
    """물음 하나 — `details` 라 JS 없이 열린다. 접힌 글은 데스크톱 2줄·700px 이하 3줄(판단 28)."""
    return (f'<details class="rq-q"><summary><span class="no">{n}</span>'
            f'<span class="tx">{md(q.get("text"))}</span></summary>'
            f'<p class="rq-ev"><b>근거</b> {md(q.get("evidence"))}</p></details>')


# 점검 단계 → 기준 줄 이름표와 그 풀이(#1975 판단 48·49). 단계는 `requirement.card_data` 의 `questions_from["stage"]`.
STAGE_LABEL = {"합격선 전": "합격선 전 점검", "합격선 뒤": "합격선 뒤 점검", "리포트": "회차 끝 점검"}
STAGE_TIP = {"합격선 전": "합격선을 승인받기 전에 이 판의 계획을 받는 사람 눈으로 읽힌 점검",
             "합격선 뒤": "합격선이 이미 있던 이슈에서 일을 시작하기 전에 받은 점검",
             "리포트": "옛 절차 — 회차 결과물을 리포트 전에 읽힌 점검"}
# 종류 머리의 처리 길 줄(#1975 판단 54, 「붙여 넣을 글」 2) — 단계 × 종류.
_WHY = {("합격선 전", "기능"): "고칠 만한 것만 합격선 승인 결정에서 묻는다",
        ("합격선 전", "납품물"): "합격선의 할 일로 반영한다",
        ("합격선 전", "문서"): "합격선의 할 일로 반영한다",
        ("합격선 뒤", "기능"): "결정으로 올리지 않는다 — 요건 로그에 한 줄로 남는다",
        ("합격선 뒤", "납품물"): "이 판에서 반영한다",
        ("합격선 뒤", "문서"): "이 판에서 반영한다",
        ("리포트", "기능"): "점검 출신이 아닌 이슈의 첫 점검만 앞 다섯을 결정으로 올린다",
        ("리포트", "납품물"): "빠진 결과물 — 결정으로 안 올라간다",
        ("리포트", "문서"): "일한 세션이 그 회차에 고친다"}


def _basis(qf):
    st = qf["stage"]
    return (f'<p class="rq-basis"><span class="lab"{ui.tip(STAGE_TIP[st])}>{STAGE_LABEL[st]}</span> '
            f'<span class="t">{ui.esc(ui.fmt_dt(qf["at"]))}</span> '
            f'<a href="{ui.url(_issue_path(qf["issue"]))}">#{int(qf["issue"])}</a> {ui.esc(qf["title"])}</p>')


def _dl_link(qf):
    """첨부 출처의 점검 기록 내려받기(#1975 판단 51) — 첨부는 인라인으로 안 열리고 늘 내려받기다."""
    return (f'<a class="rq-lk" href="{ui.url(_file_path(qf["issue"], qf["file"]))}" download>'
            f'{ui.icon("download")} 점검 기록 내려받기</a>')


def _questions_block(d):
    """받는 사람 물음 절. `questions_from["report"] is None` 이 점검 기록(첨부) 출처의 표지다 — 그때는 비교본 줄·
    「리포트」 링크·여섯째 구분 줄을 타지 않고 리포트 번호와 견주지 않는다(#1975 판단 27·55·60). 「그 뒤 회차」 줄은
    두 출처 모두 그리지 않는다(판단 29) — 그 뒤 회차는 회차 절 줄마다의 표식이 말한다."""
    sub = f'<div class="rq-sub" id="req-q">{ui.icon("contact_support")} 받는 사람 물음'
    st, qf = d["questions_state"], d["questions_from"]
    head = '<section class="rq-sec" aria-label="받는 사람 물음">'
    from_file = qf is not None and qf["report"] is None
    if st == "broken" and from_file:
        return (f'{head}{sub}</div>{_basis(qf)}'
                f'<p class="rq-err" title="이슈 첨부의 점검 기록(recipient-check.json)을 읽지 못했다">'
                f'{ui.icon("warning")} <span>이 점검의 받는 사람 물음을 읽지 못했다</span></p>'
                '<p class="rq-note">점검 기록 파일이 깨졌다. 그 이슈의 세션이 받는 사람 점검을 다시 받아 '
                '<code>req-check record</code> 로 남기면 여기 다시 보인다.</p>'
                f'<div class="rq-btns"><a class="btn sm ghost" href="{ui.url(_issue_path(qf["issue"]))}">#{int(qf["issue"])} 열기</a>'
                f'{_dl_link(qf)}</div></section>')
    if st == "broken":
        return (f'{head}{sub}</div>{_basis(qf)}'
                f'<p class="rq-err" title="리포트 묶음의 점검 결과 파일(recipient-check.json)을 읽지 못했다">'
                f'{ui.icon("warning")} <span>이 회차의 받는 사람 물음을 읽지 못했다</span></p>'
                '<p class="rq-note">점검 결과 파일이 깨졌다. 그 이슈에서 받는 사람 점검을 다시 돌려 리포트를 올리면 여기 다시 보인다.</p>'
                f'<div class="rq-btns"><a class="btn sm ghost" href="{ui.url(_issue_path(qf["issue"]))}">#{int(qf["issue"])} 열기</a>'
                f'<a class="rq-lk" href="{ui.url(_report_path(qf["issue"], qf["report"]))}">{ui.icon("description")} 리포트</a>'
                '</div></section>')
    if st != "ok":
        return (f'{head}{sub}</div><p class="rq-empty">아직 점검이 없다. 받는 사람에게 보이는 것을 바꾸는 이슈는 '
                '합격선을 승인받기 전에 일한 세션이 점검을 받는다.</p></section>')
    qs = d["questions"]
    stage = qf["stage"]
    out = f'{sub} <span class="n">{len(qs)}</span></div>{_basis(qf)}'
    if not from_file:
        rep_link = f'<a class="rq-lk" href="{ui.url(_report_path(qf["issue"], qf["report"]))}">{ui.icon("description")} 리포트</a>'
        if any(r["compare"] for r in d["rounds"] if r["report"] == qf["report"]):
            # 비교본이 첫 동작이다(판단 27) — 「바뀐 부분만 읽는다」가 회차 끝의 첫 일
            out += (f'<div class="rq-btns rq-first"><a class="btn sm ghost" '
                    f'href="{ui.url(_compare_path(qf["issue"], qf["report"]))}">'
                    f'{ui.icon("difference")} 바뀐 부분 보기</a>{rep_link}</div>')
        else:
            out += (f'<div class="rq-btns rq-first"><span class="rq-off">비교본 없음 — 첫 회차이거나 바뀐 가이드가 없었다</span>'
                    f'{rep_link}</div>')
    if not qs:
        # 물음 0개 점검(#1975 판단 52) — 깨짐이 아니다. 답이 먼저, 원본은 그다음
        tail = f'<div class="rq-btns">{_dl_link(qf)}</div>' if from_file else ""
        return (f'{head}{out}<p class="rq-empty">새 물음이 없다 — 같은 요건에서 이미 답한 물음으로 모두 덮였다.</p>'
                f'{tail}</section>')
    out += ('<div class="rq-btns rq-allrow"><button type="button" class="btn sm ghost rq-all" hidden>'
            '물음 전문 펼치기</button>' + (_dl_link(qf) if from_file else "") + '</div>')
    by = {k: [q for q in qs if q.get("kind") == k] for k in KIND_ORDER}
    body = ""
    fn = by["기능"]
    if fn:
        dec_part = ""
        if stage != "합격선 뒤":                 # 합격선 뒤 점검은 결정을 만들지 않는다(판단 56)
            dec = d["decisions_open"]
            dec_txt = f"답 기다리는 결정 {dec}" if dec else "답 기다리는 결정 없음"
            dec_part = f' · <a href="{ui.url(_issue_path(qf["issue"], "#idec"))}">#{int(qf["issue"])}</a> {dec_txt}'
        body += (f'<div class="rq-kind">기능 <span class="n">{len(fn)}</span>'
                 f'<span class="why">{_WHY[(stage, "기능")]}{dec_part}</span></div>')
        for i, q in enumerate(fn, 1):
            if not from_file and i == FEATURE_TO_DECISION + 1:
                body += '<p class="rq-split">여섯째부터는 결정으로 안 올라간다 — 여기서만 읽는다</p>'
            body += _q_item(q, i)
    dl = by["납품물"]
    if dl:
        body += (f'<div class="rq-kind">납품물 <span class="n">{len(dl)}</span>'
                 f'<span class="why">{_WHY[(stage, "납품물")]}</span></div>'
                 + "".join(_q_item(q, i) for i, q in enumerate(dl, 1)))
    dc = by["문서"]
    if dc:
        body += (f'<details class="rq-fold"><summary>문서 <span class="n">{len(dc)}</span>'
                 f'<span class="why">{_WHY[(stage, "문서")]}</span></summary>'
                 + "".join(_q_item(q, i) for i, q in enumerate(dc, 1)) + '</details>')
    return f'{head}{out}{body}</section>'


def _issue_row(k):
    return (f'<a class="rq-row" href="{ui.url(_issue_path(k["id"]))}"><span class="no">#{int(k["id"])}</span>'
            f'<span class="tx">{ui.esc(k["title"])}</span>{_pill(k)}</a>')


def _issues_block(d):
    kids = d["issues"]
    sub = f'<div class="rq-sub" id="req-i">달린 이슈 <span class="n">{len(kids)}</span>'
    if not kids:
        return (f'<section class="rq-sec" aria-label="달린 이슈">{sub}</div>'
                '<p class="rq-empty">아직 없다. 이 요건에서 일한 세션이 만드는 이슈와 후속이 저절로 달린다.</p></section>')
    live = sorted((k for k in kids if k["status"] != "done"), key=lambda k: (_ORDER.get(k["status"], 3), -k["id"]))
    done = sorted((k for k in kids if k["status"] == "done"), key=lambda k: -k["id"])
    out = (f'<section class="rq-sec" aria-label="달린 이슈">{sub} <span class="why">열린 {d["open_count"]}</span></div>'
           + "".join(_issue_row(k) for k in live))
    if len(done) > DONE_FOLD:
        out += (f'<details class="rq-fold"><summary>완료 <span class="n">{len(done)}</span></summary>'
                + "".join(_issue_row(k) for k in done) + '</details>')
    else:
        out += "".join(_issue_row(k) for k in done)
    return out + '</section>'


def _round_row(d, r):
    qf = d["questions_from"]
    bits = ""
    # 첨부 점검은 어느 리포트에도 들지 않는다 — 리포트 번호가 있을 때만 견준다(#1975 판단 60)
    if qf is not None and qf["report"] is not None and r["report"] == qf["report"]:
        bits += (f'<span class="rq-tag">물음 {len(d["questions"])}</span>' if d["questions_state"] == "ok"
                 else '<span class="rq-tag">점검</span>')
    elif r["no_change"]:
        tag = "점검 상한" if requirement.cap_skipped(r["no_change"]) else "변화 없음"
        bits += f'<span class="rq-tag off" title="{ui.esc(r["no_change"])}">{tag}</span>'
    if r["compare"]:
        bits += (f'<a class="rq-lk" href="{ui.url(_compare_path(r["issue"], r["report"]))}">'
                 f'{ui.icon("difference")} 비교본</a>')
    return (f'<div class="rq-rd"><span class="t">{ui.esc(ui.fmt_dt(r["at"]))}</span>'
            f'<a class="tx" href="{ui.url(_report_path(r["issue"], r["report"]))}">{ui.esc(r["title"])}</a>'
            f'<span class="by">{bits}#{int(r["issue"])}</span></div>')


def _rounds_block(d):
    rs = d["rounds"]
    if not rs:
        return ""
    out = (f'<section class="rq-sec" aria-label="회차"><div class="rq-sub" id="req-r">회차 <span class="n">{len(rs)}</span></div>'
           + "".join(_round_row(d, r) for r in rs[:ROUNDS_SHOWN]))
    rest = rs[ROUNDS_SHOWN:]
    if rest:
        out += (f'<details class="rq-fold"><summary>앞 회차 <span class="n">{len(rest)}</span></summary>'
                + "".join(_round_row(d, r) for r in rest) + '</details>')
    return out + '</section>'


def _head_counts(d):
    bits = []
    if d["questions_state"] == "ok":
        bits.append(f'<a href="#req-q">물음 {len(d["questions"])}</a>')
    bits.append(f'<a href="#req-i">이슈 {len(d["issues"])}</a>')
    if d["rounds"]:
        bits.append(f'<a href="#req-r">회차 {len(d["rounds"])}</a>')
    return '<span class="rq-cnt">' + " · ".join(bits) + '</span>'


def requirement_card(token, d, back):
    """요건 카드(판단 2~12·27~33·36·41·42) — 사람 두 줄, 받는 사람 물음, 달린 이슈, 회차, 경과 한눈에 보기, 요건 내리기.

    경과 한눈에 보기는 링크가 아니라 CLI 이름이다 — `GET /api/issues/<id>/req-digest` 는 헤더 토큰만 받아 브라우저 쿠키로는
    403 이다(구현자 몫 「묶어 읽기 링크」, `tests/test_req_card.py` 가 잰다)."""
    rid = d["req_id"]
    n = len(d["issues"])
    demote = _form(token, rid, "demote", back,
                   f'<p class="rq-hint">이 이슈를 일반 이슈로 되돌리고 달린 이슈 {n}건을 모두 해제한다. 이슈와 기록, 리포트는 '
                   '그대로다. 다시 지정하면 후속과 세션이 만든 이슈가 다시 달린다.</p>'
                   '<div class="rq-btns">' + _btn("요건 내리기") + '</div>')
    return ('<div class="card rq" id="req">'
            f'<div class="card-head"><span class="card-title">{ui.icon("assignment")} 요건</span>{_head_counts(d)}</div>'
            + _who_block(token, d, back) + _questions_block(d) + _issues_block(d) + _rounds_block(d)
            + '<div class="rq-foot">'
              f'<p class="rq-cli"{ui.tip("관제소 CLI 로 연다 — 달린 이슈를 만든 순서대로 평문 한 장")}>'
              f'{ui.icon("history")} 경과 한눈에 보기 <code>req-digest {int(rid)}</code></p>'
              f'<details class="rq-fold"><summary>요건 내리기</summary>{demote}</details>'
              '</div></div>')


# ── 달린 이슈 카드 ───────────────────────────────────────────────────────────────────────

def attached_card(token, iid, d, back, open_reqs):
    """달린 이슈 상세의 작은 카드(판단 13·15·38·39·41) — 요건 번호·제목 링크, 사람 한 줄, 물음 줄, 「요건 해제 · 요건 변경」."""
    rid = d["req_id"]
    st, qf = d["questions_state"], d["questions_from"]
    if st == "ok":
        # 물음이 다른 이슈의 점검이면 그 번호를 끝에 단다 — 없으면 제 점검으로 읽힌다(#1975 판단 58)
        other = (f' · <a href="{ui.url(_issue_path(qf["issue"]))}">#{int(qf["issue"])}</a>'
                 if int(qf["issue"]) != int(iid) else "")
        lead = (f'받는 사람 물음 <a href="{ui.url(_issue_path(rid, "#req"))}">{len(d["questions"])}개</a>'
                if d["questions"] else f'<a href="{ui.url(_issue_path(rid, "#req"))}">새 받는 사람 물음 없음</a>')
        qline = (f'<p class="rq-note">{lead} · {STAGE_LABEL[qf["stage"]]} '
                 f'{ui.esc(ui.fmt_dt(qf["at"]))}{other}</p>')
    elif st == "broken":
        qline = (f'<p class="rq-note rq-warn">{ui.icon("warning")} 받는 사람 물음을 읽지 못했다 — '
                 f'<a href="{ui.url(_issue_path(rid, "#req"))}">요건 카드</a></p>')
    else:
        qline = '<p class="rq-note">받는 사람 점검 아직 없음</p>'
    list_id = f"rq-open-{int(iid)}"
    others = [r for r in open_reqs if r["id"] != rid][:_open_limit()]
    move = _form(token, iid, "attach", back,
                 _num_field("바꿀 요건 번호", list_id) + _datalist(list_id, others)
                 + '<p class="rq-hint">이 이슈만 옮긴다. 이미 달린 후속은 지금 요건에 남는다.</p>'
                 + '<div class="rq-btns">' + _btn("요건 변경") + '</div>')
    detach = _form(token, iid, "detach", back,
                   '<p class="rq-hint">해제하면 이 이슈만 빠진다. 이미 달린 후속은 그대로이고, 해제한 뒤 새로 생기는 후속은 '
                   '요건에 안 달린다.</p><div class="rq-btns">' + _btn("요건 해제") + '</div>')
    return ('<div class="card rq" id="req">'
            f'<div class="card-head"><span class="card-title">{ui.icon("assignment")} 요건</span>'
            f'<span class="rq-cnt">이슈 {len(d["issues"])} · 열린 {d["open_count"]}</span></div>'
            f'<a class="rq-reqlink" href="{ui.url(_issue_path(rid, "#req"))}"><span class="no">#{int(rid)}</span>'
            f'<span class="tx">{ui.esc(d["req_title"])}</span></a>'
            f'<p class="rq-note">요청자 {who_name(d["requester"])} · 받는 사람 '
            f'{ui.esc(d["recipient"]) if d["recipient"].strip() else _none()}</p>'
            + qline
            + f'<details class="rq-fold rq-move"><summary>요건 해제 · 요건 변경</summary>{move}{detach}</details>'
            '</div>')


def _open_limit():
    import requirement
    return requirement.OPEN_LIMIT


# ── 지정 제안 줄과 계보 카드 입구 ────────────────────────────────────────────────────────

def suggest_line(token, iid, d, back):
    """지정 제안 한 줄(판단 16·34·35) — 닫기 없음, 확인 창 없음, 아무것도 막지 않는다."""
    free = [c for c in d["suggest"] if not c["elsewhere"]]
    rows = "".join(f'<li><a href="{ui.url(_issue_path(c["id"]))}">#{int(c["id"])}</a>'
                   f'<span class="tx" title="{ui.esc(c["title"])}">{ui.esc(c["title"])}</span></li>' for c in free)
    more = d["suggest_count"] - len(free)
    if more > 0:
        rows += f'<li class="rq-more">그 밖 {more}건</li>'
    skip = (f'<p class="rq-hint">다른 요건에 달린 {d["suggest_skip"]}건은 그대로 둔다</p>' if d["suggest_skip"] else "")
    return _form(token, iid, "promote", back,
                 f'{ui.icon("assignment")}<span class="tx">이 이슈에서 이어진 이슈들을 요건 하나로 묶을 수 있다. 계보는 그대로다.</span>'
                 + _btn("요건으로 지정")
                 + f'<details class="rq-fold rq-cands"><summary>함께 달릴 이슈 <span class="n">{d["suggest_count"]}</span>'
                   f'</summary><ul>{rows}</ul>{skip}</details>',
                 cls="rq-line")


def lineage_entry(token, iid, back, open_reqs, promote=True):
    """계보 카드 안 접이(판단 17) — 카드가 없는 이슈(요건도 달린 이슈도 아니고 제안도 안 뜨는 이슈)의 지정·달기 입구.

    제안 줄이 선 이슈는 `promote=False` 로 부른다 — 달기만 싣는다. 「요건으로 지정」은 제안 줄에 이미 있어 두 벌이
    되면 안 되고, 달기 입구는 알림 밖 복구 길(판단 14)이라 빠지면 안 된다(해제한 뿌리가 곧 제안 줄로 바뀐다)."""
    list_id = f"rq-open-l{int(iid)}"
    promote_form = _form(token, iid, "promote", back,
                         '<p class="rq-hint">이 이슈를 요건으로 지정한다. 후속과 이 이슈에서 일한 세션이 만든 이슈가 함께 달린다'
                         '(판 밖 발사는 빼고).</p><div class="rq-btns">' + _btn("요건으로 지정") + '</div>')
    attach = _form(token, iid, "attach", back,
                   _num_field("달 요건 번호", list_id) + _datalist(list_id, open_reqs[:_open_limit()])
                   + '<div class="rq-btns">' + _btn("달기") + '</div>')
    if not promote:
        return (f'<details class="fold-inline rq-entry"><summary>{ui.icon("assignment")} 요건에 달기</summary>'
                f'{attach}</details>')
    return (f'<details class="fold-inline rq-entry"><summary>{ui.icon("assignment")} 요건으로 지정 · 요건에 달기</summary>'
            f'{promote_form}{attach}</details>')


def side_top(token, iid, d, back, open_reqs):
    """사이드 열 맨 위(판단 1) — 요건 카드, 달린 이슈 카드, 제안 줄 가운데 하나. 해당 없으면 빈 글."""
    if d is None:
        return ""
    if d["kind"] == "requirement":
        return requirement_card(token, d, back)
    if d["kind"] == "attached":
        return attached_card(token, iid, d, back, open_reqs)
    return suggest_line(token, iid, d, back)


def chip(d):
    """머리 표지 줄(`.id-marks`, 이슈 #2309)의 「요건」 칩(판단 2·40) — 카드(`#req`)로 간다. 카드가 옆에 서는 1000px 이상에서는 숨는다."""
    if d is None or d["kind"] not in ("requirement", "attached"):
        return ""
    if d["kind"] == "attached":
        text = f'#{int(d["req_id"])}'
    elif d["questions_state"] == "ok":
        text = f'물음 {len(d["questions"])}'
    elif d["questions_state"] == "broken":
        text = "물음 못 읽음"
    else:
        text = f'이슈 {len(d["issues"])}'
    return f'<a class="ichip rq-chip" href="#req">{ui.icon("assignment")}<span class="k">요건</span> {ui.esc(text)}</a>'
