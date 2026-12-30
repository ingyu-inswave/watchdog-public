"""결정 판(이슈 #2349 Task 4, 설계 #2280 판단 37·38·39·52·53·57·58·65·76·80·81·82, 문항 28·29, 빈칸 10) — 손댈 것 결정 행의
판 HTML 을 짓는 서버 함수 하나(`render`)와 판 줄(`lines`)·주 동작 단추(`go`)·앞 기록 두 줄(`prior_lines`)·첫 주소(`first_url`).

판은 복제본이다 — 원본은 행의 숨은 `.rp-info` 안에 있고 `web/rowpanel.js`·`web/swipe.js` 가 판·시트로 복제한다(복제 때 `id`
를 뗀다). 그래서 이 HTML 에는 `id`·`for` 를 쓰지 않고 라벨은 감싸는 `<label>` 로 단다. 서버는 처음 상태를 그린다 — 밀어 두지 않은
결정이 하나이고 기본값이 있으면 그것을 미리 고르고(`checked`), 둘 이상이면 비운 채 머리에 「제안대로 n건 고르기」를 둔다(이슈 #20056
판단 8·32). 고른 값을 POST 로 바꾸고 글을 다시 정하는 것은 `web/decpanel.js` 다(Task 5).

이슈 화면(#2344)이 같은 함수를 부른다 — 이름·인자를 바꾸지 마라. HTML 은 이스케이프한 글만 낸다."""
import re
import urllib.parse

import decisions
import issue_file
import recheck
import textlinks
import tracker
import ui

# 결정 앞 기록에서 건너뛰는 기계 줄 머리(판단 52 「바로 앞 두 줄」은 사람이 읽을 요약이다)
MACHINE_HEADS = ("[인계 잠금]", "[결정 재개", "[머지 훅", "[잔여", "[위임 처분]")
PRE_LINES = 3            # 배경이 이 줄 수를 넘으면 앞 줄만 보이고 전문은 접는다(판단 52 ①)
_SCAN = 60               # 앞 기록을 거슬러 읽는 줄 수 상한 — 건너뛰는 기계 줄 몫까지
# 날 글 속 http(s) 주소 — `todos._URL_IN_ESC_RE` 와 같은 끊기(따옴표·꺾쇠·괄호·낫표·。·한글), 끝 `.,;:` 는 뗀다
_URL_RE = re.compile(r"https?://[^\s<>\"'()「」。가-힣ㄱ-ㆎ]+")
_NAME_STRIP = " \t:—·-,.()「」[]"
SQ_NOTE = "위에서 고른 것 대신 이것만 보낸다"


def _g(row, k, default=None):
    """dict·sqlite3.Row 둘 다에서 칸 하나 — 없거나 None 이면 default."""
    try:
        v = row[k]
    except (KeyError, IndexError):
        return default
    return default if v is None else v


# ── 재료 ───────────────────────────────────────────────────────────────────

def prior_lines(conn, row, n=2):
    """결정 바로 앞 로그 `n` 줄 [(HH:MM, 글)] — 오래된 것 먼저. 기계 줄(`MACHINE_HEADS`)과 다른 결정 줄
    (`tracker.DECISION_PREFIX`)은 건너뛴다. 결정에 `log_id` 가 없으면 []. (`decisions.context_lines` 는 같은 세션 줄
    12줄까지라 판단 52 의 「바로 앞 두 줄」과 다르다.)"""
    lid, iid = _g(row, "log_id"), _g(row, "issue_id")
    if not lid or iid is None:
        return []
    out = []
    for at, text in conn.execute("SELECT at, text FROM issue_log WHERE issue_id=? AND id<? ORDER BY id DESC LIMIT ?",
                                 (int(iid), int(lid), _SCAN)):
        t = (text or "").strip()
        if not t or t.startswith(MACHINE_HEADS) or t.startswith(tracker.DECISION_PREFIX):
            continue
        out.append(((at or "")[11:16], t))
        if len(out) >= n:
            break
    return out[::-1]


def first_url(texts):
    """글들에서 첫 http(s) 주소 → (이름, 주소) 또는 None. 이름은 주소 바로 앞 낱말, 없으면 호스트."""
    for t in texts or ():
        t = str(t or "")
        for m in _URL_RE.finditer(t):
            url = m.group(0).rstrip(".,;:")
            if len(url) <= url.index("//") + 2:      # 스킴만 남았다
                continue
            before = t[:m.start()].split()
            name = before[-1].strip(_NAME_STRIP) if before else ""
            return (name or urllib.parse.urlsplit(url).hostname or url), url
    return None


def session_word(live, wait_tag, parked):
    """답한 뒤 세션이 어떻게 되나(판단 76). live: 흐름 행 세션이 산 갈래(`wait`·`work`·`unknown`), wait_tag: 이슈 꼬리표에
    `tracker.WAIT_DECISION_TAG` 가 있다, parked: 이것을 답해도 남는 밀어 둔 결정 수(`parked_left`) — 셋 다 부르는 쪽이 정한다.
    이어 발사는 밀어 둔 결정까지 닫혀야 뜬다(`tracker.unanswered_decisions`). `parked` 에 기본값을 두지 않는다 — 빠뜨린 화면이
    「답하면 이어 뜬다」고 틀리게 말한다(이슈 #20056 판단 35)."""
    if live:
        return "세션이 답을 기다린다"
    if not wait_tag:
        return "답은 다음 회차가 읽는다"
    return f"밀어 둔 {int(parked)}건도 답해야 이어 뜬다" if parked else "답하면 세션이 이어 뜬다"


def parked_left(rows, outside=0):
    """밀어 두지 않은 결정을 다 답해도 남는 밀어 둔 결정 수 — rows 안의 열린 것과 rows 에 싣지 않은 것(`outside`). 밀어 두지 않은
    결정이 하나도 없으면 0 이다: 밀어 둔 것을 답하러 온 자리라 그것이 마지막 열린 결정이다."""
    opn = [r for r in rows if _g(r, "state", "open") == "open"]
    n = sum(1 for r in opn if _g(r, "deferred_at"))
    return n + int(outside) if len(opn) > n else 0


def model(row, *, pre=False):
    """`decisions.decision_model(row)` 위에 물음 목록을 더한 dict.

    더한 칸: `qs` — 물음마다 `{"name", "field", "opts": [{"value", "head", "detail", "rec", "rec_note", "prop", "pre"}]}`(묶음은
    물음 이름·`b{i}`·0부터 번호, 한 물음은 빈 이름·`opt`·1부터의 원래 번호이고 현 상태 유지 보기는 뺀다) · `free`(보기 없는 자유 글
    결정) · `has_prop`(제안이 있다) · `sq_prop`(제안이 현 상태 유지 보기다) · `has_pre`·`sq_pre`(미리 골라 둔다 — 현 상태 유지면 그
    상자를 켠다, 리뷰 I1) · `sug`(화면이 읽는 제안 값 `data-sug` — 묶음은 물음 차례로 쉼표, 한 물음은 번호, 없으면 "") ·
    `sq_head`(현 상태 유지 보기 머리, 없으면 "").

    `prop` 은 「제안」 표이고(권장까지, `suggest`) `pre` 는 미리 고름이다(이슈 #20056 판단 8). `pre` 인자는 「미리 골라도 되는 자리」를
    뜻하고 그때도 기본값만 고른다 — 권장을 켜 두면 사람이 안 본 답이 사람 답으로 나간다. 판은 `models` 로 부른다.

    승인 카드에 접는 물음(`folded`, 이슈 #20794)은 `fold` 가 참이고 세션이 정한 보기를 늘 켜 둔다 — 접힌 줄이 그 답을 말하고, 승인은
    사람이 따로 고른다. 그 보기의 표는 「제안」 대신 「세션이 정함」(`set`)이다."""
    m = decisions.decision_model(row)
    prop = m["suggest"] or {}
    give = bool(pre) and prop.get("src") == "default"
    picks = prop.get("picks") if prop.get("kind") == "bundle" else None
    chosen = prop.get("opt") if prop.get("kind") == "opt" else None
    sq_prop = not m["bundle"] and chosen is not None and chosen == m["sq"]
    qs = []
    if m["bundle"]:
        own = decisions.fold_picks(m) if m["folded"] else ()
        for i, s in enumerate(m["bundle"]["subs"]):
            opts, fold = [], s["n"] in m["folded"]
            for oi, o in enumerate(s["opts"]):
                sp = decisions.split_label(o["text"])
                if m["folded"]:         # 승인 카드는 이름과 고르면 생기는 일을 두 줄로 가른다(이슈 #20794 시안)
                    sp = {**sp, "head": o["head"], "detail": o["detail"]}
                opts.append({"value": oi, "head": sp["head"], "detail": sp["detail"],
                             "rec": bool(o.get("rec") or sp["rec"]), "rec_note": sp["rec_note"] or o.get("note") or "",
                             "prop": picks is not None and picks[i] == oi,
                             "pre": own[i] == oi if fold else give and picks is not None and picks[i] == oi,
                             "set": fold and own[i] == oi})
            qs.append({"name": s["label"], "field": f"b{i}", "opts": opts, "n": s["n"], "see": m["see_q"].get(s["n"]), "fold": fold})
        has_prop = picks is not None
    else:
        opts = []
        for v, o in enumerate(m["opts"], 1):
            if o.startswith(tracker.STATUS_QUO_PREFIX):
                continue
            sp = decisions.split_label(o)
            opts.append({"value": v, "head": sp["head"], "detail": sp["detail"], "rec": sp["rec"],
                         "rec_note": sp["rec_note"], "prop": chosen == v, "pre": give and chosen == v})
        if opts:
            qs.append({"name": "", "field": "opt", "opts": opts})
        has_prop = sq_prop or (bool(opts) and chosen is not None)
    # 일괄에 안 드는 결정(팀으로 올리기, 이슈 #20302)은 화면 제안이 없는 것으로 친다 — 「제안대로 n건 고르기」가 세지도 채우지도 않고,
    # 하나짜리 카드가 제안 그대로여도 `accept-proposals` 가 아니라 답 칸으로 보낸다(사람이 고른 답이라야 올린다). 보기의 「제안」 표는 남는다.
    if not m["bulk"]:
        has_prop = sq_prop = False
    m["sq_prop"] = sq_prop
    m["qs"] = qs
    m["free"] = not qs and not m["paged"]
    m["has_prop"] = has_prop
    m["has_pre"], m["sq_pre"] = give and has_prop, give and sq_prop
    m["sug"] = "" if not has_prop else str(chosen) if picks is None else ",".join(map(str, picks))
    m["sq_head"] = decisions.split_label(m["opts"][m["sq"] - 1])["head"] if m["sq"] else ""
    return m


def _paged(row):
    return tracker.is_page_opts(tracker.decision_options(row))


def models(rows):
    """판·카드 하나의 모델들 — 밀어 두지 않은 열린 결정이 하나일 때만 그것의 기본값을 미리 고른다(이슈 #20056 판단 7·8). 둘 이상이면
    모두 빈 채 시작한다: 「골랐다」는 수가 사람이 고른 수와 같아야 안 본 답이 일부 보내기에 묻어 나가지 않는다. 열린 것이 밀어 둔
    결정 하나뿐이면 그것도 하나짜리라 미리 고른다. 대화 카드는 답이 나갈 때마다 `web/deccard.js` `solo` 가 같은 규칙으로 다시 잰다."""
    opn = [r for r in rows if _g(r, "state", "open") == "open"]
    live = [r for r in opn if not _g(r, "deferred_at")] or opn
    if any(_paged(r) for r in live):      # 제 화면이 있는 카드는 여기서 답하지 않는다. 그것만 살아 있으면 밀어 둔 결정을 미리 고르지도 않는다
        live = [r for r in live if not _paged(r)]
    return [model(r, pre=len(live) == 1 and r is live[0]) for r in rows]


def fill_n(rows, ms):
    """「제안대로 n건 고르기」의 처음 n(판단 15·32, 문항 12) — 밀어 두지 않았고 제안이 있는 결정 수. 밀어 두지 않은 결정이 둘 이상일
    때만 있다(그때는 모두 빈 채라 이 수가 그대로 채울 수다). 고를수록 줄이는 것은 `web/decpanel.js` `fills`."""
    live = [m for r, m in zip(rows, ms) if not _g(r, "deferred_at") and not m["paged"]]
    return sum(1 for m in live if m["has_prop"]) if len(live) > 1 else 0


def _say(row):
    """「보낼 답」 줄에서 이 카드를 뭐라 적나(`web/deccard.js`) — 비밀값 카드의 글은 스크립트가 든다."""
    return ' data-say="발사문 화면에서 정한다"' if tracker.is_proof_opts(tracker.decision_options(row)) else ""


def _kind(m):
    if m["paged"]:
        return "secret"
    return "bundle" if m["bundle"] else ("free" if m["free"] else "opt")


def _nq(m):
    """물음 수 — 자유 글 결정은 물음 하나다."""
    return len(m["qs"]) or 1


def _stand(m):
    """접히지 않고 서 있는 물음들 — 접힌 것은 세션이 이미 정해 고를 것으로 세지 않는다."""
    return [q for q in m["qs"] if not q.get("fold")]


def _folds(did, m, drawn):
    """물음마다 그린 HTML(`drawn`, 물음 차례) — 접을 것은 맨 아래 「세션이 정한 것 N」 안에 모은다(`decisions.fold_html`)."""
    shut = [h for q, h in zip(m["qs"], drawn) if q.get("fold")]
    return "".join(h for q, h in zip(m["qs"], drawn) if not q.get("fold")) + (decisions.fold_html(did, m, shut) if shut else "")


def go_label(ms):
    """주 단추 첫 글과 잠김 — `web/decpanel.js` 의 `label` 과 같은 규칙으로 서버가 미리 고른 상태(`pre`)를 센다.
    결정 하나: 미리 켠 것이 현 상태 유지면 「현 상태 유지로 답하기」, 자유 글이면 잠긴 「답 보내기」, 미리 고른 것이 없으면 잠긴 「물음 n개
    중 0개 골랐다」, 있으면 「제안대로 답하기」(물음이 둘 이상이면 「 (물음 n)」). 결정 여럿: 「답하기 (결정 n 중 m)」이고 m 이 0 이면
    잠긴다(판단 81·82, 빈칸 10). 여럿일 때 미리 고르는 것은 밀어 둔 결정과 함께 선 하나뿐이라 다 고른 글은 화면에서만 나온다."""
    if len(ms) == 1:
        m = ms[0]
        if m["sq_pre"]:
            return "현 상태 유지로 답하기", False
        if m["free"]:
            return "답 보내기", True
        if m["folded"]:
            name = decisions.fold_send(m, [next((o["value"] for o in q["opts"] if o["pre"]), -1) for q in m["qs"]])
            if name == decisions.FIX_SEND:          # 글도 파일도 없는 첫 그림이다
                name = decisions.FIX_WAIT
            return name, name in (decisions.APPROVE_WAIT, decisions.FIX_WAIT)
        if not m["has_pre"]:
            return f"물음 {_nq(m)}개 중 0개 골랐다", True
        return "제안대로 답하기" + (f" (물음 {_nq(m)})" if _nq(m) > 1 else ""), False
    done = sum(1 for m in ms if m["has_pre"])
    return f"답하기 (결정 {len(ms)} 중 {done})", done == 0


# ── 그림 ───────────────────────────────────────────────────────────────────

def _bg_list(pre, cls):
    """배경 → 줄 목록 HTML(이슈 #2416). 저장된 결정은 한 줄(` — ` 로 잇는다)이라 `splitlines` 로는 한 덩어리가 된다 — 이슈
    화면 카드와 같은 `decisions.bg_lines_nl`(진짜 줄바꿈 먼저, 그다음 `bg_lines`)로 나눈다. `PRE_LINES` 줄까지 보이고
    나머지는 「나머지 n줄 펼치기」 안이다."""
    lines = decisions.bg_lines_nl(pre)
    if not lines:
        return ""
    if len(lines) == 1:
        return f'<p class="{cls}">{textlinks.esc(lines[0])}</p>'

    def _ul(ls):
        return f'<ul class="{cls} dbl">' + "".join(f"<li>{textlinks.esc(x)}</li>" for x in ls) + "</ul>"
    if len(lines) <= PRE_LINES:
        return _ul(lines)
    rest = lines[PRE_LINES:]
    more = "dp-more" if cls == "dp-pre" else "dc-more"
    return (_ul(lines[:PRE_LINES]) + f'<details class="{more}"><summary>나머지 {len(rest)}줄 펼치기</summary>'
            + _ul(rest) + '</details>')


ASK_LINES = 5            # 흐름 꼴(이슈 #20145 판단 36)은 물음을 이 줄 수까지 보이고 나머지는 「물음 전부 보기」다
_ASK_COLS = 26           # 360px 판의 12px 글 한 줄에 드는 한글 수 — 라틴 글자는 반으로 센다
ASK_ALL = "물음 전부 보기"


def _ask_rows(html):
    """물음 HTML 이 좁은 판에서 차지할 줄 수 어림 — 문단마다 올림한다."""
    n = 0
    for part in re.split(r"</(?:p|li)>", re.sub(r'<span class="msr[^>]*>[a-z0-9_]+</span>', "", html)):
        text = re.sub(r"<[^>]+>", "", part).strip()
        if text:
            n += -(-sum(1 if ord(c) > 0x2E80 else 0.55 for c in text) // _ASK_COLS)
    return n


def _what_flow(row, m, iid, prior):
    """흐름 꼴의 물음 — `_what` 과 같은 글을 접이 없이 잇고 다섯 줄에서 자른다. 자르면 「물음 전부 보기」가 펴며 결정 앞 기록으로 가는 줄은
    그 안에 든다. 짧은 물음은 자르지 않고 그 줄도 보인다. 볼 것 링크는 답하기 전에 열 것이라 자르는 글 밖에 선다. 자르고 펴는 것은 CSS
    하나다(`.dp-clip:has(+.dp-ask…)`) — 시트는 복제본이다."""
    pre = (m["pre"] or "").strip()
    text, see = decisions.ctx_html({**m, "see": ()}), decisions.ctx_html({**m, "goal": ""})
    if m.get("metrics"):
        text += f'<p class="dp-pre">{ui.esc(decisions.metric_text(m["metrics"]))}</p>'
    bg = decisions.bg_lines_nl(pre)
    text += (f'<p class="dp-pre">{textlinks.esc(bg[0])}</p>' if len(bg) == 1 else
             '<ul class="dp-pre dbl">' + "".join(f"<li>{textlinks.esc(x)}</li>" for x in bg) + "</ul>" if bg else "")
    text += "".join(f'<p class="dp-l"><span class="num">{ui.esc(hm)}</span> {ui.esc(t)}</p>' for hm, t in prior)
    acts = _what_links(row, m, iid, prior)
    if _ask_rows(text) <= ASK_LINES:
        return f'<div class="dp-what">{text}{see}{acts}</div>'
    return (f'<div class="dp-what dp-clip">{text}</div><details class="dp-ask" data-wf-fold="ask-{int(_g(row, "id"))}">'
            f'<summary><span class="on">{ASK_ALL}</span><span class="off">접기</span></summary>{acts}</details>{see}')


def _what(row, m, iid, prior):
    pre = (m["pre"] or "").strip()
    # 머리 아래 차례(이슈 #2416): 이 이슈가 하려는 것 → 볼 것 링크 → 수치 → 배경 줄 목록
    out = decisions.ctx_html(m)
    if m.get("metrics"):
        # 판 밖 등록 수치 칸 — `decision_model` 이 배경에서 떼어 냈으니 여기서 다시 그린다(#2373 리뷰)
        out += f'<p class="dp-pre">{ui.esc(decisions.metric_text(m["metrics"]))}</p>'
    if pre:
        out += _bg_list(pre, "dp-pre")
    for hm, t in prior:
        out += f'<p class="dp-l"><span class="num">{ui.esc(hm)}</span> {ui.esc(t)}</p>'
    return f'<div class="dp-what">{out}{_what_links(row, m, iid, prior)}</div>'


def _what_links(row, m, iid, prior):
    """물음 아래 링크 줄 — 물음 글의 첫 주소와 결정 앞 기록."""
    pre, out = (m["pre"] or "").strip(), ""
    # 볼 것 칸이 있으면 그 링크가 위에 섰다 — 배경 속 첫 주소 링크를 또 내면 겹친다
    got = None if m.get("see") or m.get("see_q") else first_url([pre] + [t for _hm, t in prior] + [_g(row, "body", "")])
    if got:
        name, url = got
        out += (f'<a class="dp-act" href="{ui.addr(ui.esc(url))}" target="_blank" rel="noopener">{ui.icon("open_in_new")} '
                f'{ui.esc(name)} 열기 — 새 탭</a>')
    lid = _g(row, "log_id")
    anchor = f"#log{int(lid)}" if lid else ""
    out += (f'<a class="dp-act" href="{ui.base()}/issues/{iid}{anchor}">{ui.icon("history")} '
            f'결정 앞 기록 전부 보기 — 이슈 기록</a>')
    return out


SUG = '<span class="dp-sug">제안</span>'


def _opt_html(name, o):
    """보기 한 줄 — 이 결정의 제안이면 「제안」 표. 「세션 권장」은 제안이 되지 못한 권장에만 남는다(이슈 #20056 판단 4, 문항 3)."""
    sug = f'<span class="dp-sug">{decisions.FOLD_TAG}</span>' if o.get("set") else SUG if o["prop"] else ""
    tail = [o["detail"]] if o["detail"] else []
    if o["rec_note"]:
        tail.append(f'권하는 이유: {o["rec_note"]}')
    elif o["rec"] and not o["prop"] and not o.get("set"):
        tail.append("세션 권장")
    ot = f'<span class="dp-ot">{textlinks.esc(" · ".join(tail))}</span>' if tail else ""
    return (f'<label class="dp-opt"><input type="radio" name="{name}" value="{o["value"]}" data-head="{ui.esc(o["head"])}"'
            f'{" checked" if o["pre"] else ""}><span><span class="dp-oh">{textlinks.esc(o["head"])}{sug}</span>{ot}</span></label>')


def parked_line(title, n=1):
    """접힌 밀어 둔 결정의 손잡이(이슈 #20145 판단 36) — 「밀어 둔 결정 — 제목」과 펴기·접기. 흐름 판과 시트, 흐름 꼴 판 안 블록이 같이 쓴다."""
    return (f'{ui.icon("snooze")} <span class="g">밀어 둔 결정{f" {n}건" if n > 1 else ""} — {ui.esc(title)}</span>'
            '<small><span class="on">펴기</span><span class="off">접기</span></small>')


def _q_see(q):
    """묶음 물음 이름 바로 아래 그 물음의 볼 것 링크(이슈 #20571). legend 밖에 선다 — `deccard.js` 가 legend 글을 나갈 답 줄에 쓴다."""
    return decisions.see_html(q.get("see"), aria=f'물음 {q["n"]} 볼 것') if q.get("see") else ""


def _fix_mark(m):
    """승인 카드(이슈 #20611)의 표식 — 둘째 보기 「고칠 곳을 적는다」는 글·파일이 있어야 나간다(`web/decpanel.js`·`web/deccard.js`).
    다른 결정의 마크업은 그대로다."""
    return ' data-fix="2"' if tracker.is_approve_opts(m["opts"]) else ""


@textlinks.drawn_by(textlinks.by_decision, 0)
def _block(row, m, iid, prior, many, flow=False, titled=False, link=True):
    did = int(_g(row, "id"))
    if m["paged"]:
        # 답 블록(`fieldset.dp-d`)이 아니다 — `web/decpanel.js` 가 「보낼 답」·잠금·보내기에서 세지 않는다(이슈 #20726)
        return (f'<div class="dp-sec" data-secret="{did}"><p class="dp-dt">{"결정 — " if flow else ""}{ui.esc(_g(row, "title", ""))}</p>'
                f'{(_what_flow if flow else _what)(row, m, iid, prior)}'
                f'{decisions.page_go(row, "btn") if link else ""}<p class="dp-secn">{decisions.page_note(row)}</p></div>')
    title = ui.esc(_g(row, "title", ""))
    head = f'<legend class="dp-dt">{"결정 — " if flow else ""}{title}</legend>' if many or flow or titled else ""
    qs = ""
    off = " off" if m["sq_pre"] else ""     # 현 상태 유지를 켠 결정의 다른 물음은 흐린다(decpanel.js `touched` 와 같은 꼴)
    drawn = []
    for q in m["qs"]:
        # 흐름 꼴은 물음이 바로 위에 서 있어 이름 없는 물음의 「답」 머리를 뺀다 — 묶음 이름은 남긴다
        lg = ' aria-label="답">' if flow and not q["name"] else f'><legend>{ui.esc(q["name"] or "답")}</legend>'
        drawn.append(f'<fieldset class="dp-q{off}"{lg}{_q_see(q)}'
                     + "".join(_opt_html(f"d{did}_{q['field']}", o) for o in q["opts"]) + "</fieldset>")
    qs += _folds(did, m, drawn)
    if m["free"]:
        qs += f'<fieldset class="dp-q{off}"><legend>답</legend><textarea name="d{did}_text" aria-label="답"></textarea></fieldset>'
    if m["sq"]:
        qs += (f'<fieldset class="dp-q dp-or"><legend>또는</legend><label class="dp-opt"><input type="checkbox" '
               f'name="d{did}_sq" value="{int(m["sq"])}" data-head="{ui.esc(m["sq_head"])}"{" checked" if m["sq_pre"] else ""}><span><span class="dp-oh">'
               f'{ui.esc(m["sq_head"])}{SUG if m["sq_prop"] else ""}</span><span class="dp-ot">{SQ_NOTE}</span></span></label></fieldset>')
    parked = ' data-parked="1"' if _g(row, "deferred_at") else ""
    return (f'<fieldset class="dp-d" data-did="{did}"{_fix_mark(m)}{decisions.fold_asks(m)} data-kind="{_kind(m)}" data-sug="{m["sug"]}" '
            f'data-sq="{int(m["sq"]) if m["sq"] else ""}" data-seq="{int(_g(row, "seq", 0))}" data-nq="{_nq(m)}"{parked}>'
            f'{head}{(_what_flow if flow else _what)(row, m, iid, prior)}{qs}{_pics(many or flow)}'
            f'{_note(f"d{did}_note") if many and not m["free"] else ""}</fieldset>')


def _note(name):
    """접힌 「글 덧붙이기」. 글이 어느 결정에 붙나를 자리로 답한다(이슈 #20683) — 결정이 여럿이면 블록마다 하나(`d<결정>_note`), 하나면 판에
    하나(`note`)다. 여럿인 판의 자유 글 결정은 답 칸이 곧 글 칸이라 두지 않는다."""
    return (f'<details class="dp-note"><summary>{ui.icon("edit_note")} 글 덧붙이기</summary>'
            f'<textarea name="{name}" aria-label="덧붙일 글"></textarea></details>')


PANEL_PICS = "파일"
PANEL_PICS_FOLD = "파일 붙이기"


def pick_tiles(cls, data):
    """사진·카메라·파일 고르기 칸 셋(이슈 #2403, 파일은 #20600 — 거르지 않아 아무 파일이나) — 대화 결정 카드의 [+] 서랍(`_card_ans`, `dc`·`data-dc-pick`)과 공유 판 파일 줄
    (`_pics`, `dp`·`data-dp-pick`)이 같이 쓴다. 칸은 감싸는 `<label>` 이라 `id`·`for` 가 없다(판은 복제본이다)."""
    return (f'<label class="{cls}-tile">{ui.icon("image")}<span>{CARD_PIC}</span>'
            f'<input type="file" class="{cls}-in" {data} accept="{CARD_PIC_ACCEPT}" multiple></label>'
            f'<label class="{cls}-tile">{ui.icon("photo_camera")}<span>{CARD_CAM}</span>'
            f'<input type="file" class="{cls}-in" {data} accept="image/*" capture="environment"></label>'
            f'<label class="{cls}-tile">{ui.icon("attach_file")}<span>{CARD_FILE}</span>'
            f'<input type="file" class="{cls}-in" {data} multiple></label>')


def limit_attrs():
    """파일 상한 속성(이슈 #2403 판 3, 판단 23 = 2회차 판단 12) — 한 번에 올리는 개수·총량(`issue_file.MAX_UPLOAD_*`). 대화 카드
    (`section.dc`)와 공유 판 파일 줄(`.dp-tray`)이 싣고 `esqDecSend.limitsOf` 가 읽는다 — 스크립트에 수를 따로 적지 않는다."""
    return f' data-max-n="{issue_file.MAX_UPLOAD_FILES}" data-max-bytes="{issue_file.MAX_UPLOAD_BYTES}"'


def _pics(many):
    """블록 끝 파일 줄(이슈 #2403 판 2, 판단 27 덧붙임) — 파일이 어느 결정에 붙나를 자리로 답한다: 결정이 하나면 판에 줄 하나,
    여럿이면 블록마다 접힌 「파일 붙이기」(그 블록 안에서 펴진다). 상한 막는 줄·HEIC 알림 줄(판 3, 상한 값은 `limit_attrs`)·
    고른 것의 칸·「n / 20개 · x MB · 모두 빼기」·갈래 한 줄(보기 대신 /
    덧붙임 — 단추 없이 규칙으로)·막대·알림 줄은 자리만 두고 `web/decpanel.js` 가 채운다. 글은 그 아래 「글 덧붙이기」(`_note`)다."""
    body = (f'<div class="dp-pick">{pick_tiles("dp", "data-dp-pick")}</div>'
            f'<div class="dp-tray" data-dp-tray hidden{limit_attrs()}>'
            f'<p class="dp-alert bad dp-lim" data-dp-lim role="alert" tabindex="-1" hidden>{ui.icon("warning")}<span></span></p>'
            f'<p class="dp-alert info" data-dp-heic hidden>{ui.icon("info")}<span></span></p>'
            '<p class="dp-cap" data-dp-cap></p>'
            '<div class="dp-tiles" data-dp-tiles></div></div>'
            '<p class="dp-mode" data-dp-mode hidden></p>'
            '<div class="dp-prog" data-dp-prog role="status" hidden></div>'
            '<div class="dp-msg" data-dp-msg role="status" aria-live="polite"></div>')
    if many:
        return (f'<details class="dp-phd dp-pics" data-dp-pics><summary>{ui.icon("attach_file")} {PANEL_PICS_FOLD}</summary>'
                f'{body}</details>')
    return f'<fieldset class="dp-q dp-pics" data-dp-pics><legend>{PANEL_PICS}</legend>{body}</fieldset>'


# 판 머리 일괄 단추와 「보낼 답」 글(이슈 #20056 판단 14·17·32) — 스크립트가 다시 쓰는 같은 글이 `web/decpanel.js` 에 있다
FILL = "제안대로 {n}건 고르기"
FILL_TIP = "빈 결정 {n}건을 세션 제안으로 고르고 보낼 답을 보인다 — 아직 보내지 않는다"
UNFILL = "채운 {n}건 비우기"
UNFILL_TIP = "제안으로 채운 것만 비운다 — 직접 고르고 쓴 답은 그대로다"


def _send(rows, ms):
    """「보낼 답」 줄 — 물음마다 고른 보기 머리를 굵게(판단 53). 결정이 여럿이면 「보낼 답 n건」 아래 나갈 결정마다 한 줄이고, 끝에 안
    나가는 결정의 제목을 적는다(판단 82, 이슈 #20056 판단 32)."""
    got = [" · ".join([f'<b>{ui.esc(m["sq_head"])}</b>'] if m["sq_pre"]
                      else [f'<b>{ui.esc(o["head"])}</b>' for q in _stand(m) for o in q["opts"] if o["pre"]]) for m in ms]
    got = [f'{g} · {decisions.FOLD_KEEP}' if g and m["folded"] else g for g, m in zip(got, ms)]
    if len(rows) == 1:
        return f'<p class="dp-send" data-send>보낼 답 — {got[0] or "고른 보기 없음"}</p>'
    titles = [ui.esc(_g(r, "title", "")) for r in rows]
    out = [f"{t}: {g}" for t, g in zip(titles, got) if g]
    rest = [t for t, g in zip(titles, got) if not g]
    body = [f"<b>보낼 답 {len(out)}건</b>", *out, "안 보내는 결정 — " + ", ".join(rest) if rest else "안 보내는 결정 없음"]
    return f'<p class="dp-send" data-send>{"<br>".join(body)}</p>'


@textlinks.one_text()
def render(token, issue, rows, *, prior, live=False, wait_tag=False, deferred=False, back="flow", flow=False, own=False):
    """판 덧줄(`.rp-info` 안) — 한 이슈의 열린 결정들을 폼 하나로. issue: 이슈 행(`id`·`title`), rows: 그 이슈의 결정 행들
    (`seq` 순), prior: {결정 id: `prior_lines` 결과}, back: 보낸 뒤 돌아올 화면(`flow.BACK` 값 — 이슈 화면). 폼은
    `POST /decisions` 꼴이지만 실제 보내기는 `web/decpanel.js` 가 값을 읽어 POST 목록으로 바꾼다(덧붙인 글은 묶음이면 `note`, 한 물음이면 `text`
    로 — 판단 80). `data-word` 는 토스트가 읽는 세션 낱말이다.

    flow: 이슈 화면의 동작 판과 시트 꼴(이슈 #20145 판단 36) — 결정이 하나여도 제목이 서고, 물음은 다섯 줄에서 잘리며, 열린 결정 곁의 밀어 둔
    결정은 한 줄로 접힌다. 모두 밀어 둔 판(deferred)은 부르는 쪽이 통째로 접는다. own: 판의 이슈와 같은 이슈라 번호 줄이 되풀이다 — 「보내는
    중」 표지가 설 빈 자리만 남긴다."""
    iid = int(_g(issue, "id"))
    rows = list(rows)
    # 제 화면이 있는 카드(비밀값, 확인자)는 답 칸이 없는 블록이라 맨 앞에 세우고(그 아래가 답할 결정과 「보낼 답」이다) 수에 넣지 않는다. 하나뿐이면 주 단추가
    # 그 링크라 블록 안에는 링크를 되풀이하지 않는다
    rows.sort(key=lambda r: not _paged(r) or bool(_g(r, "deferred_at")))
    ms = models(rows)
    ask = [(r, m) for r, m in zip(rows, ms) if not m["paged"]]
    lone = not ask and len(rows) == 1
    snz = ('<p class="dp-snz">밀어 둔 결정 — 답하지 않으면 결정 화면 맨 아래 「밀어 둔 결정」에 남는다</p>' if deferred else "")
    blocks = ""
    for r, m in zip(rows, ms):
        b = _block(r, m, iid, (prior or {}).get(int(_g(r, "id")), ()), len(ask) > 1, flow, len(rows) > len(ask), not lone)
        if flow and not deferred and _g(r, "deferred_at"):
            b = (f'<details class="dp-dfr" data-wf-fold="dp-{int(_g(r, "id"))}"><summary>{parked_line(_g(r, "title", ""))}</summary>{b}</details>')
        blocks += b
    note = _note("note") if len(ask) == 1 else ""
    head = f'<p class="dp-it" data-fr-head>{"" if own else "#%d %s" % (iid, ui.esc(_g(issue, "title", "")))}</p>'
    n = fill_n(rows, ms)
    if n:
        head = (f'<div class="dp-top">{head}<button type="button" class="dp-all" data-dp-all title="{ui.esc(FILL_TIP.format(n=n))}">'
                f'{ui.esc(FILL.format(n=n))}</button></div>')
    word = session_word(live, wait_tag, parked_left(rows))
    # 다시 챙길 날이 걸린 이슈(이슈 #20147 규칙 다) — 답해도 세션이 안 뜬다고 보내기 위에서 말한다
    rc = recheck.answer_note(issue, live)
    rc = f'<p class="dp-snz">{ui.esc(rc)}</p>' if rc else ""
    if not ask:
        # 보낼 답이 없으니 폼이 아니다 — 폼이면 `web/decpanel.js` 가 주 단추 `[data-dp-go]` 가 없는 것을 「이미 답했다」로 읽는다
        return f'<div class="dp"{" data-flow" if flow else ""}>{snz}{head}{blocks}{rc}</div>'
    return (f'<form class="dp" data-dkey="dec-{iid}" data-iid="{iid}" data-word="{ui.esc(word)}" '
            f'action="{ui.base()}/decisions" method="post"{" data-flow" if flow else ""}>' + ui.hidden("token", token) + ui.hidden("back", back)
            + snz + head + blocks + note + rc + _send([r for r, _m in ask], [m for _r, m in ask]) + "</form>")


TALK_ANSWER = decisions.TALK_ANSWER   # 「글·파일로 답하기 — 대화에서」(이슈 #2403 판단 26·27)


def lines(token, issue_id, rows, *, deferred=False, back="flow", issue_link=True):
    """판 줄 HTML — 밀어 두기(밀어 둔 결정이면 되올리기 — 결정이 여럿이면 첫 결정 것, 그 밖은 결정 화면에서) · 글·파일로 답하기
    — 대화에서(#2403) · 결정 화면에서 보기 · 이슈 열기(`issue_link`). 자식 하나가 줄 하나다. 이슈 화면 패널(#2344)은
    「전체 화면」이 이미 있어 이슈 열기를 뺀다."""
    rows = list(rows)
    did = int(_g(rows[0], "id"))
    on, word = ("0", "되올리기") if deferred else ("1", "밀어 두기")
    ic = ui.icon("undo") if deferred else ui.icon("snooze")
    out = (f'<form method="post" action="{ui.base()}/decisions/{did}/defer">' + ui.hidden("token", token)
           + ui.hidden("back", back) + ui.hidden("on", on) + f'<button type="submit">{ic} {word}</button></form>'
           # 글·파일 답은 대화 결정 카드에서(이슈 #2403 판단 27) — `#dec` 는 그 이슈의 첫 열린 결정에서 카드를 편다. 제 화면이 있는 카드는
           # 글로 답하지 않으니 그것뿐이면 이 줄이 없다
           + ("" if all(_paged(r) for r in rows) else
              f'<a href="{ui.base()}/issues/{int(issue_id)}/talk#dec">{ui.icon("image")} {TALK_ANSWER}</a>')
           + f'<a href="{ui.base()}/decisions?d={did}">{ui.icon("call_split")} 결정 화면에서 보기</a>')
    if issue_link:
        out += f'<a href="{ui.base()}/issues/{int(issue_id)}">{ui.icon("article")} 이슈 열기</a>'
    return out


def go(issue_id, rows):
    """주 동작 단추 `[data-dp-go]`(글은 `go_label`) — 누르면 `web/decpanel.js` 가 판 폼의 값으로 보낸다. 제 화면이 있는 카드는 세지
    않고, 그것만 남았으면 그 화면으로 가는 링크다(이슈 #20726)."""
    rows = list(rows)
    ms = [m for m in models(rows) if not m["paged"]]
    if not ms:
        first = next((r for r in rows if not _g(r, "deferred_at")), rows[0])
        return decisions.page_go(first, "dp-go", " data-wf-pri")
    label, locked = go_label(ms)
    return (f'<button type="button" class="dp-go" data-dp-go data-dkey="dec-{int(issue_id)}"'
            f'{" disabled" if locked else ""}>{ui.esc(label)}</button>')


# ── 대화 화면 결정 카드(이슈 #2403 판단 8·11·12·29·30·31·42) ──────────────────────────────────────────────
# 대화 화면 바닥 칸(`.sc-dockwrap`)의 자기 칸(`.sc-decslot`)에 서는 카드 — 질문 카드 칸(`.sc-midslot`)은 `web/sessionchat.js` 가
# 조각마다 갈아 끼우니 넣지 않는다. 페이지 GET 이 그리고, 같은 마크업을 GET 조각 `/issues/<id>/talk/deccard` 가 낸다. 서버는
# 처음 상태(하나면 기본값 미리 고름·보내기 이름, 여럿이면 넘기는 머리·고른 수 줄·「다음」 — 이슈 #20056)만 그리고,
# 펴기·넘기기·갈래·그림·「보낼 답」 쪽·보내기는 대화 화면 스크립트 몫이다.
# 보기 칸 이름은 공유 판 `web/decpanel.js` `posts` 꼴(`d{did}_opt`·`d{did}_b{i}`·`d{did}_sq`·`d{did}_text`)이고, 장(`.dc-d`)의
# `data-did`·`data-kind`·`data-sug`·`data-sq`·`data-nq` 도 공유 판 블록(`fieldset.dp-d`)과 같은 뜻이다. JS 가 없으면 카드는 숨은
# 채다(판단 35 — JS 없이 답하는 길은 정보 면 결정 카드).

CARD_FOLD = "결정 카드 접기"
CARD_FOLD_TIP = "접기(Esc) — 쓰던 답은 남는다"
CARD_PARKED = "밀어 둠"
CARD_DONE_NOTE = "이 결정은 답했다 — 바꾸려면 정보 면 기록에서 「답 고치기」"
CARD_QNOTE = "세션이 질문 카드로 기다린다 — 이 답을 보내거나 카드를 접으면 보인다"
# 하나짜리 글 칸의 안 글(이슈 #20562 판단 11) — 무엇을 하면 되는지를 여기서 말하고 칸 아래 안내 줄은 두지 않는다
CARD_HINT = "보기를 고르거나 글로 답한다"
CARD_HINT_BUNDLE = "다 고르거나 글로 답한다"
CARD_HINT_FREE = "글이나 파일로 답한다"
CARD_HINT_MORE = "덧붙일 글"
CARD_FREE = "보기 대신 이 글·파일로"
CARD_PLUS = "사진·카메라·파일"
CARD_PLUS_TIP = "사진·카메라·파일 — 데스크톱은 붙여넣기(Ctrl+V)나 끌어다 놓기로도"
CARD_PIC, CARD_CAM, CARD_FILE = "사진", "카메라", "파일"
CARD_PIC_ACCEPT = "image/*,.heic,.heif"
CARD_SQ_NOTE = "위 보기 대신 이것만 보낸다"
# 여럿을 골라 한 번에 보내기(이슈 #20056) — 머리 일괄 단추 글은 공유 판과 같은 `FILL`·`UNFILL` 이고 아래는 카드에만 있는 글이다.
# 하나뿐인 묶음 결정의 일괄 단추는 건수를 말하지 않는다(판단 22)
CARD_LABEL = "결정 카드 — 남은 {n}건"
CARD_REST = "남은 {n}건 · {word}"     # 접기 줄(아직 안 골랐다)과, 고른 뒤 장 맨 아래 줄
CARD_OUT = "보낼 답"                 # 접기 줄(고르거나 썼다)의 앞말
FILL_ONE = "제안대로 고르기"
FILL_ONE_TIP = "빈 물음을 세션 제안으로 고르고 보낼 답을 보인다 — 아직 보내지 않는다"
UNFILL_ONE = "채운 것 비우기"
CARD_REVIEW = "보낼 답"
CARD_SUM = "{n}건 중 {k}건 골랐다"
CARD_SUM_GO = "보낼 답 보기"
CARD_STEP = "다음"
CARD_STEP_TIP = "아직 보내지 않는다 — 다음 결정이나 보낼 답으로"
CARD_WIPE = "고른 것 비우기"
CARD_NEXT = "다음 결정 #{n}"    # 다 답함 줄(판단 17 꼬리·34) — 글은 스크립트가 짓는다, 여기는 시험이 견줄 정본


def batch_rows(conn, iid):
    """이 이슈의 이번 묶음 결정 — 열린 결정(밀어 둔 것 포함)과, 가장 먼저 물은 열린 결정 뒤에 답한 결정(「답함 1」로 세고
    넘겨 볼 수 있다, 판단 12). `seq` 오름차순(물은 차례, 판단 30). 열린 결정이 없으면 []."""
    rows = tracker.decisions(conn, int(iid))
    opn = [r for r in rows if r["state"] == "open"]
    if not opn:
        return []
    since = min((r["created"] or "") for r in opn)
    return [r for r in rows
            if r["state"] == "open" or (r["state"] == "answered" and (r["answered_at"] or "") >= since)]


def _card_opt(name, o):
    """보기 한 줄(전체 폭 라디오) — 머리, 「제안」·「세션 권장」 표(`_opt_html` 과 같은 규칙), 아래 흐린 설명. `data-det` 는 「보낼 답」이
    그대로 옮겨 적는 결과 전문이다(이슈 #20056 판단 18)."""
    tags = (f'<span class="dc-tag">{decisions.FOLD_TAG}</span>' if o.get("set") else '<span class="dc-tag">제안</span>' if o["prop"]
            else '<span class="dc-tag rec">세션 권장</span>' if o["rec"] else "")
    tail = [o["detail"]] if o["detail"] else []
    if o["rec"] and o["rec_note"]:
        tail.append(f'권하는 이유: {o["rec_note"]}')
    d = f'<span class="d">{textlinks.esc(" · ".join(tail))}</span>' if tail else ""
    det = f' data-det="{ui.esc(o["detail"])}"' if o["detail"] else ""
    return (f'<label class="dc-opt"><input type="radio" name="{name}" value="{o["value"]}" data-head="{ui.esc(o["head"])}"'
            f'{" checked" if o["pre"] else ""}{det}><span><b>{textlinks.esc(o["head"])}</b>{tags}{d}</span></label>')


def _card_pre(m):
    """목적·볼 것·수치·배경·제안 메모 — 배경은 줄 목록으로 `PRE_LINES` 줄까지 보이고 나머지는 접는다(공유 판 `_what` 과
    같은 차례와 문턱, 이슈 #2416). 목적 글과 볼 것은 `.dc-ctx` 한 칸에 묶는다: 링크가 하나면(`.in`) 목적 글 끝에 이어 붙고, 여럿이거나
    목적이 없으면 다음 줄이다(이슈 #20562 판단 6·7). 사이의 빈칸이 없으면 목적의 마지막 글자가 링크와 함께 넘어간다."""
    goal, see = decisions.ctx_html({**m, "see": ()}), decisions.ctx_html({**m, "goal": ""})
    out = f'<div class="dc-ctx{" in" if goal and see.count("<li>") == 1 else ""}">{goal} {see}</div>' if goal or see else ""
    if m.get("metrics"):
        out += f'<p class="dc-pre">{ui.esc(decisions.metric_text(m["metrics"]))}</p>'
    pre = (m["pre"] or "").strip()
    if pre:
        out += _bg_list(pre, "dc-pre")
    if m["memo"]:
        out += f'<p class="dc-pre">제안 메모: {textlinks.esc(m["memo"])}</p>'
    return out


def card_go(m):
    """처음 보내기 이름과 잠김(판단 14) — 공유 판 `go_label` 규칙에서 자유 글 결정만 「글·파일로 답하기」(글을 쓰면 열린다)."""
    if m["free"] and not m["sq_pre"]:
        return "글·파일로 답하기", True
    return go_label([m])


def card_send(m):
    """접기 줄 「보낼 답」 뒤 글(판단 29) — 현 상태 유지면 그 머리, 묶음은 다 고르기 전 「물음 n개 중 k개 골랐다」·다 고르면 고른
    머리를 「·」로, 한 물음은 고른 머리(제안이면 「 (제안)」), 안 골랐으면 ''."""
    if m["sq_pre"]:
        return m["sq_head"]
    picked = [o for q in _stand(m) for o in q["opts"] if o["pre"]]
    if not picked:
        return ""
    if m["folded"]:         # 미리 고르는 것은 기본값뿐이고 그때는 다 골라 둔 채다
        return " · ".join([*(o["head"] for o in picked), decisions.FOLD_KEEP])
    if m["bundle"]:
        if len(picked) < len(m["qs"]):
            return f'물음 {len(m["qs"])}개 중 {len(picked)}개 골랐다'
        return " · ".join(o["head"] for o in picked)
    return f'{picked[0]["head"]} (제안)'


def card_hint(m):
    """하나짜리 글 칸의 처음 안 글(이슈 #20562 판단 11)."""
    if card_send(m) and not card_go(m)[1]:
        return CARD_HINT_MORE
    return CARD_HINT_FREE if m["free"] else CARD_HINT_BUNDLE if m["bundle"] and len(_stand(m)) > 1 else CARD_HINT


def _card_line(left):
    """접기 줄(이슈 #20562 판단 1·2) — 카드가 펴진 동안 입력 줄 바로 위에서 접힌 띠(`.tk-dec`)를 대신한다: 왼쪽은 지금 필요한 말 하나,
    오른쪽 끝이 「접기」. 접기는 이 단추에만 있다 — 줄 전체가 접기면 답을 확인하려던 손이 카드를 닫는다."""
    return (f'<div class="dc-ln">{left}<button type="button" class="dc-fold" data-dc-fold aria-label="{CARD_FOLD}" title="{CARD_FOLD_TIP}">'
            f'접기{ui.icon("expand_more")}</button></div>')


def card_fill(opn, oms, cur_m):
    """머리 일괄 단추의 처음 글과 툴팁(판단 15·22) — 여럿이면 「제안대로 n건 고르기」, 하나뿐인 묶음 결정이고 미리 고른 것이 없으면
    「제안대로 고르기」, 채울 것이 없으면 None. opn·oms: 열린 결정과 그 모델들, cur_m: 처음 보이는 장의 모델."""
    n = fill_n(opn, oms)
    if n:
        return FILL.format(n=n), FILL_TIP.format(n=n)
    solo = sum(1 for r, m in zip(opn, oms) if not _g(r, "deferred_at") and not m["paged"]) == 1
    if solo and cur_m["bundle"] and cur_m["has_prop"] and not cur_m["has_pre"]:
        return FILL_ONE, FILL_ONE_TIP
    return None


@textlinks.drawn_by(textlinks.by_decision, 2)
@textlinks.one_text()
def _card_article(token, iid, row, m, *, cur, rest, wait_tag=False, same_goal=False):
    """카드 한 장(`article.dc-d`) — 열린 결정은 머리·배경·보기·아래 줄, 답한 결정은 「답함 — 답」과 그림 줄만(판단 12).
    `data-dflt` 는 제안이 숫자 기본값이라는 표다 — 하나만 남으면 스크립트가 그것을 미리 고른다. same_goal: 목적 줄이 앞 장과 같다 —
    여럿이면 되풀이하지 않는다(이슈 #20056 판단 34). rest: 장 맨 아래 줄의 「남은 n건 · 세션 낱말」."""
    did, seq = int(_g(row, "id")), int(_g(row, "seq", 0))
    addr = f"{iid}.{seq}"
    state = _g(row, "state", "open")
    parked = bool(_g(row, "deferred_at"))
    opened = state == "open"
    # 장 속성은 대화 화면 스크립트가 읽는 것만 — 보기 칸 이름은 `d{did}_…` 꼴로 스크립트가 안다(보내기 이름·「보낼 답」은 답 칸이
    # 처음 글을 싣고 스크립트가 다시 센다)
    attrs = (f'class="dc-d" data-did="{did}"{_fix_mark(m)}{decisions.fold_asks(m) if opened else ""} data-seq="{seq}" data-addr="{addr}" data-state="{ui.esc(state)}"'
             f' data-kind="{_kind(m)}"{_say(row)} data-sug="{m["sug"]}" data-sq="{int(m["sq"]) if m["sq"] else ""}" data-nq="{_nq(m)}"'
             + (' data-dflt="1"' if opened and m["has_prop"] and m["suggest"]["src"] == "default" else "")
             + (' data-samegoal="1"' if same_goal else "")
             + (' data-parked="1"' if parked and opened else "") + ("" if cur else " hidden"))
    title = (f'<p class="dc-t"><span class="seq num">{addr}</span>{ui.esc(_g(row, "title", ""))}'
             + (f' <span class="dc-tag mute">{CARD_PARKED}</span>' if parked and opened else "") + '</p>')
    if not opened:
        ans = str(_g(row, "answer", "") or "")
        if not ans and _g(row, "answer_opt") is not None:
            ans = f'{int(_g(row, "answer_opt"))}번'
        fix = "" if m["paged"] else f'<p class="dc-send">{CARD_DONE_NOTE}</p>'      # 제 화면이 있는 카드의 답에는 「답 고치기」가 없다
        return (f'<article {attrs}><div class="dc-body">{title}'
                f'<p class="dc-done">{ui.icon("check_circle")}<span>답함 — '
                f'{decisions.answer_parts(ans, esc=ui.esc)}</span></p>'
                f'{decisions.answer_got_html(iid, ans)}{fix}</div></article>')
    qs = ""
    if m["paged"]:
        qs = f'<div class="dc-put">{decisions.page_go(row, "btn")}<p class="dc-send">{decisions.page_note(row)}</p></div>'
    if m["bundle"]:
        drawn = []
        for i, q in enumerate(m["qs"], 1):
            drawn.append(f'<fieldset class="dc-q"><legend>{i}) {ui.esc(q["name"])}</legend>{_q_see(q)}'
                         f'<div class="dc-opts" role="radiogroup" aria-label="{ui.esc(q["name"])}">'
                         + "".join(_card_opt(f"d{did}_{q['field']}", o) for o in q["opts"]) + '</div></fieldset>')
        qs += _folds(did, m, drawn)
    else:
        for q in m["qs"]:
            qs += ('<div class="dc-opts" role="radiogroup" aria-label="보기">'
                   + "".join(_card_opt(f"d{did}_{q['field']}", o) for o in q["opts"]) + '</div>')
    if m["sq"]:
        sug = '<span class="dc-tag">제안</span>' if m["sq_prop"] else ""
        qs += (f'<div class="dc-opts dc-or" role="radiogroup" aria-label="또는"><label class="dc-opt">'
               f'<input type="radio" name="d{did}_sq" value="{int(m["sq"])}" data-head="{ui.esc(m["sq_head"])}"'
               f'{" checked" if m["sq_pre"] else ""}><span><b>{ui.esc(m["sq_head"])}</b>{sug}'
               f'<span class="d">{CARD_SQ_NOTE}</span></span></label></div>')
    on, word, ic = ("0", "되올리기", "undo") if parked else ("1", "밀어 두기", "snooze")
    # 세션 낱말은 접기 줄이 나갈 답을 말하는 동안 여기 선다(이슈 #20562 판단 3) — 글은 스크립트가 맞춘다
    foot = (f'<div class="dc-foot"><span class="dc-w num">{ui.esc(rest)}</span>'
            f'<form method="post" action="{ui.base()}/decisions/{did}/defer">'
            + ui.hidden("token", token) + ui.hidden("on", on)
            + f'<button type="submit">{ui.icon(ic)}{word}</button></form>'
            # 보기·글·파일을 비운다(이슈 #20056 판단 12) — 여럿일 때만 스크립트가 보인다
            + ("" if m["paged"] else f'<button type="button" data-dc-wipe hidden>{ui.icon("clear_all")}{CARD_WIPE}</button>')
            # 이어 발사 스위치(판단 18) — 결정 화면·정보 면과 같은 폼(`_wait_toggle`)이고, 누르면 대화 화면 스크립트가 화면을 떠나지
            # 않고 fetch 로 보낸다(302 는 따라가지 않으니 `back` 은 JS 가 없을 때의 자리 — 이슈 상세)
            + decisions._wait_toggle(token, int(iid), wait_tag, "detail")
            + f'<a href="{ui.base()}/issues/{int(iid)}">{ui.icon("article")}이슈 정보</a></div>')
    return f'<article {attrs}><div class="dc-body">{title}{_card_pre(m)}{qs}{foot}</div></article>'


def _card_ans(iid, cur_row, m, rest, many=0):
    """답 줄 칸(판단 14·15·16·20·21·33) — 카드에 하나, 지금 보이는 장의 결정에 붙는다(처음 글은 첫 열린 결정 것). 자리만 두고
    동작은 대화 화면 스크립트가 단다: 질문 카드 알림·실패/경고 줄·고른 그림 칸·이미 답한 장의 한 줄·두 갈래·접기 줄·[+] 서랍.
    rest: 「남은 n건 · 세션 낱말」. many: 밀어 두지 않은 열린 결정 수(하나면 0) — 여럿이면 접기 줄 왼쪽이 고른 수이고, 둥근 보내기
    자리에 「다음」이 선다(이슈 #20056 판단 6·11). m 이 None 이면 글로 답할 결정이 없다. 둘 다 그려 두고 하나를 숨긴다: 답하다 하나만 남으면 스크립트가 그 자리에서 바꾼다."""
    one, more = (" hidden", "") if many else ("", " hidden")
    if m is None:       # 남은 것이 비밀값 카드뿐이다(이슈 #20726) — 글·파일 칸 없이 알림 자리와 접기 줄만
        return ('<div class="dc-ans"><p class="dc-qn" data-dc-qnote hidden>'
                f'{ui.icon("contact_support")}<span>{CARD_QNOTE}</span></p>'
                '<div class="dc-msg" data-dc-msg role="status" aria-live="polite"></div>'
                + _card_line(f'<div class="dc-now" data-dc-say role="status">{ui.icon("priority_high")}<span class="num">{ui.esc(rest)}</span></div>')
                + '</div>')
    addr = f'{iid}.{int(_g(cur_row, "seq", 0))}'
    label, locked = card_go(m)
    out = card_send(m)
    lead = "" if m["bundle"] and locked else f'<span class="dc-l">{CARD_OUT}</span>'      # 덜 고른 묶음은 아직 나갈 답이 아니다
    now = (f'{lead}<span class="dc-a">{ui.esc(out)}</span>' if out
           else f'{ui.icon("priority_high")}<span class="num">{ui.esc(rest)}</span>')
    place = f"{addr} 에 답할 글" if many else card_hint(m)
    line = _card_line(f'<button type="button" class="dc-sum" data-dc-sum{more}>'
                      f'<span class="t num">{CARD_SUM.format(n=many, k=0)}</span>'
                      f'<span class="go">{CARD_SUM_GO}{ui.icon("chevron_right")}</span></button>'
                      f'<div class="dc-now" data-dc-say role="status"{one}>{now}</div>')
    return ('<div class="dc-ans">'
            f'<p class="dc-qn" data-dc-qnote hidden>{ui.icon("contact_support")}<span>{CARD_QNOTE}</span></p>'
            '<div class="dc-msg" data-dc-msg role="status" aria-live="polite"></div>'
            '<div class="dc-tray" data-dc-tray hidden>'
            f'<p class="dc-note bad dc-lim" data-dc-lim role="alert" tabindex="-1" hidden>{ui.icon("warning")}<span></span></p>'
            f'<p class="dc-note info" data-dc-heic hidden>{ui.icon("info")}<span></span></p>'
            '<p class="dc-cap" data-dc-cap></p>'
            '<div class="dc-tiles" data-dc-tiles></div></div>'
            '<div class="dc-grace" data-dc-grace role="status" hidden></div>'
            f'<div class="dc-seg" data-dc-seg role="radiogroup" aria-label="이 글·파일을 어떻게 보내나" hidden>'
            f'<button type="button" role="radio" data-mode="free" aria-checked="false"><span>{CARD_FREE}</span></button>'
            '<button type="button" role="radio" data-mode="attach" aria-checked="false"><span></span></button></div>'
            + line + '<div class="dc-row">'
            f'<button type="button" class="dc-plus" data-dc-plus aria-expanded="false" aria-controls="dc-drawer-{int(iid)}"'
            f' aria-label="{CARD_PLUS}" title="{ui.esc(CARD_PLUS_TIP)}">{ui.icon("add")}</button>'
            f'<div class="dc-field"><textarea class="dc-text" data-dc-text rows="1" aria-label="결정 {addr} 에 답할 글"'
            f' placeholder="{ui.esc(place)}"></textarea></div>'
            f'<button type="button" class="dc-go" data-dc-go aria-label="{ui.esc(label)}" title="{ui.esc(label)}"'
            f'{" disabled" if locked else ""}{one}>{ui.icon("send")}</button>'
            f'<button type="button" class="dc-step" data-dc-step title="{CARD_STEP_TIP}"{more}>{CARD_STEP}</button></div>'
            f'<div class="dc-drawer" id="dc-drawer-{int(iid)}" role="group" aria-label="{CARD_PLUS}" hidden>'
            f'{pick_tiles("dc", "data-dc-pick")}</div>'
            '</div>')


def _card_review():
    """「보낼 답」 쪽(이슈 #20056 판단 18~20) — 여럿을 고른 뒤 서는 카드의 마지막 쪽. 굴리는 몸과 붙박이 아래 줄을 빈 채로 두고
    스크립트가 채운다. 장(`.dc-cards`)과 답 칸(`.dc-ans`) 밖에 있어 카드 조각을 다시 받아도 갈리지 않는다."""
    return (f'<div class="dc-rev" data-dc-rev role="group" aria-label="{CARD_REVIEW}" tabindex="-1" hidden><div class="dc-body">'
            '<p class="dc-rh" data-dc-rh role="status"></p><div class="dc-rv" data-dc-rv></div>'
            '<p class="dc-rh" data-dc-sh></p><div class="dc-rv stay" data-dc-sv></div></div></div>'
            '<div class="dc-rans" data-dc-rans hidden>'
            f'<p class="dc-qn" data-dc-qnote hidden>{ui.icon("contact_support")}<span>{CARD_QNOTE}</span></p>'
            '<button type="button" class="dc-below" data-dc-below hidden></button>'
            + _card_line('<p class="dc-send" data-dc-what></p>') +
            '<button type="button" class="dc-sendall" data-dc-sendall disabled></button></div>')


def talk_card(token, issue, rows, *, live=False, wait_tag=False, next_iid=None):
    """대화 화면 결정 카드 HTML(`section.dc#deccard`) — rows: `batch_rows` 결과(`seq` 순). 열린 결정이 없으면 ''. 처음 보이는 장은
    밀어 두지 않은 첫 열린 결정이고(없으면 첫 열린 결정 — 판단 30 — `#dec-<id>` 로 온 경우 다른 장을 고르는 것은 스크립트), 카드는 숨은 채 그려진다(`hidden` — 펴는
    것은 스크립트, JS 가 없으면 카드는 뜨지 않는다, 판단 35). `data-src` 는 같은 마크업을 다시 받는 조각 주소다(판단 42).
    next_iid: 다 답함 줄의 「다음 결정 #번호」(`decisions.next_open_issue`, 판단 34) — `data-next` 에 싣고 조각을 받을 때마다 새로 잰다.
    `data-live`·`data-wait` 는 스위치를 누른 뒤 스크립트가 세션 낱말(`session_word`)을 다시 짓는 재료다."""
    iid = int(_g(issue, "id"))
    rows = list(rows)
    opn = [r for r in rows if _g(r, "state") == "open"]
    if not opn:
        return ""
    ms = models(rows)
    oms = [m for r, m in zip(rows, ms) if _g(r, "state") == "open"]
    main = [r for r in opn if not _g(r, "deferred_at") and not _paged(r)]     # 제 화면이 있는 카드는 고르는 수에 들지 않는다
    many = len(main) if len(main) > 1 else 0
    first = (main if many else [r for r in opn if not _g(r, "deferred_at")] or opn)[0]
    cur = next(i for i, r in enumerate(rows) if r is first)
    word = session_word(live, wait_tag, parked_left(rows))
    rest = CARD_REST.format(n=len(opn), word=word)
    n, done = len(rows), len(rows) - len(opn)
    # 제안이 하나라도 있으면 단추를 둔다(지금 채울 것이 없으면 숨긴 채) — 답하다 채울 것이 생기는 자리는 스크립트가 안다
    fill = card_fill(opn, oms, ms[cur])
    bulk = (f'<button type="button" class="dc-all" data-dc-all title="{ui.esc(fill[1])}">{ui.esc(fill[0])}</button>' if fill
            else '<button type="button" class="dc-all" data-dc-all hidden></button>' if any(m["has_prop"] for m in oms) else "")
    # 머리는 쓸 때만 한 줄이다(이슈 #20562 판단 5) — 넘길 장이 있거나 일괄 단추가 있을 때. 이름·세션 낱말·접기는 접기 줄이 든다
    nav = "" if n > 1 else " hidden"
    head = (f'<div class="dc-head"{"" if n > 1 or fill else " hidden"}><div class="dc-pg">'
            f'<button type="button" class="dc-pv" data-dc-pg="-1" aria-label="앞 결정" title="앞 결정"'
            f'{" disabled" if cur == 0 else ""}{nav}>{ui.icon("chevron_left")}</button>'
            f'<span class="pos num" aria-live="polite"{nav}><b class="dc-i">{cur + 1}</b> / <span class="dc-n">{n}</span></span>'
            f'<span class="pos dc-rpos" hidden>{CARD_REVIEW}</span>'
            f'<button type="button" class="dc-nx" data-dc-pg="1" aria-label="다음 결정" title="다음 결정"'
            f'{" disabled" if cur >= n - 1 and not many else ""}{nav}>{ui.icon("chevron_right")}</button>'
            f'<span class="done"{"" if done and not many else " hidden"}>{ui.icon("check_circle")}'
            f'<span class="num">답함 <span class="dc-done">{done}</span></span></span>{bulk}</div></div>')

    def again(i):     # 답한 장에는 목적 줄이 없다 — 바로 앞 장이 열려 있을 때만 되풀이다
        return bool(i and ms[i]["goal"] and ms[i]["goal"] == ms[i - 1]["goal"] and _g(rows[i - 1], "state") == "open")
    arts = "".join(_card_article(token, iid, r, mm, cur=(i == cur), rest=rest, wait_tag=wait_tag, same_goal=again(i))
                   for i, (r, mm) in enumerate(zip(rows, ms)))
    return (f'<section class="dc" id="deccard" data-iid="{iid}" data-src="{ui.base()}/issues/{iid}/talk/deccard"'
            f' data-word="{ui.esc(word)}" data-live="{1 if live else 0}" data-wait="{1 if wait_tag else 0}"'
            f' data-next="{int(next_iid) if next_iid else ""}" data-grace="{decisions.BULK_GRACE_SECONDS}"{limit_attrs()}'
            f' aria-label="{CARD_LABEL.format(n=len(opn))}" hidden>' + ui.hidden("token", token)
            + head + f'<div class="dc-cards">{arts}</div>' + _card_rc(issue, live) + _card_ans(iid, rows[cur], None if all(m["paged"] for m in oms) else ms[cur], rest, many)
            + _card_review() + '</section>')


def _card_rc(issue, live):
    """다시 챙길 날이 걸린 이슈의 안내 줄(이슈 #20147 규칙 다) — 답 줄 칸 바로 위. 산 세션이 있거나 날짜가 없으면 ''."""
    rc = recheck.answer_note(issue, live)
    return f'<p class="dc-note info" data-dc-rc>{ui.icon("event_busy")}<span>{ui.esc(rc)}</span></p>' if rc else ""
