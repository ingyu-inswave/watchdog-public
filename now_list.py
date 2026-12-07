"""「지금」 손댈 것 절(이슈 #2349 Task 6, 설계 #2280 판단 5·6·8·21~23·27·30~35·40·43·47·49·50·55·56·60·69·72~74·76) —
조각 `/now/next` 의 재료(`gather`)와 그림(`render`).

절 하나에 갈래 여덟이 `next_action.LANES` 차례로 선다 — 경고 · 머지 실패 · 멈춤 · 답 기다림(결정·세션 물음) · 승인 대기 · 계정 ·
안 본 리포트, 끝에 밀어 둔 결정 접힌 한 줄. 행은 공용 행 → 판 부품(`rowpanel.row`)이라 행 안에 보이는 단추·폼은 0 이고, 동작은
숨은 `.rp-acts`(판의 줄 — 줄 앞에 흐린 아이콘 하나, 맨 아래 채운 주 단추 하나), 덧정보는 숨은 `.rp-info`(결정 판·사슬)에 둔다.
결정 행의 판은 `decision_panel` 이 짓고 `web/decpanel.js` 가 보낸다. 판정은 `next_action`(갈래 하나), 그림은 여기 — 아이콘 이름은
`ui.icon("이름")` 글자 그대로 쓴다(`icon_scan`). 바깥 영향 POST 는 모두 `back=now` 꼴(`flow.NOW_BACK` 등)을 싣는다 — 유예
엔진의 성공 판정이 「`/` 로 돌아온 리다이렉트」다."""
import chain_state
import decision_panel
import flow
import gatelog
import next_action as na
import next_view
import now_model
import now_view
import rowpanel
import sessionlist as sl
import todos_model
import tracker
import ui

PATH = "/now/next"
LIVE_GROUPS = ("wait", "work", "unknown")       # 흐름 행 세션이 산 갈래(`flow._sess` 의 group, `decision_panel.session_word`)
EMPTY = "지금 손댈 것이 없다 — 답할 물음, 실패한 머지, 멈춘 일, 막힌 계정, 안 본 리포트 모두 없다."


# ── 재료 ───────────────────────────────────────────────────────────────────

def _issue_dec(conn, iid, rows):
    issue = tracker.get(conn, iid)
    tags = [t for t in ((issue or {}).get("tags") or "").split(",") if t]
    return issue, {int(r["id"]): decision_panel.prior_lines(conn, r) for r in rows}, tracker.WAIT_DECISION_TAG in tags


def gather(conn, *, now=None, viewer=None, user=None, snap=None):
    """손댈 것 재료 — `{"card": next_action.card(now_facts(...)), "dec": {결정 이슈 id: {"rows", "issue", "prior", "live",
    "wait_tag", "parked"(판에 싣지 않은 밀어 둔 결정 수)}}, "deferred": [{"iid", "issue", "rows", "prior"}], "chains": {멈춤 이슈 id: next_pans}, "at"}`.
    `dec` 는 답 기다림 행 가운데 답하기(`answer`) 행의 결정 이슈마다, `deferred` 는 밀어 둔 결정 가운데 그 이슈가 답 기다림 행에
    서지 않은 것(이슈별, 처음 밀어 둔 차례). 경고 갈래 재료는 `now_model.problems`(push peek 없이)."""
    card = na.card(na.now_facts(conn, now=now, viewer=viewer, user=user, problems=now_model.problems(conn, snap)))
    dec, ask_iids = {}, set()
    for d in card["rows"].get("ask") or ():
        h = d["hit"]
        ask_iids.update(x for x in (h.get("iid"), h.get("dec_iid")) if x is not None)
        if d["action"]["kind"] != "answer":
            continue
        diid = h.get("dec_iid") or h.get("iid")
        if diid is None:
            continue
        rows = na.pending_decisions(conn, diid)
        if not rows:
            continue
        issue, prior, wait_tag = _issue_dec(conn, diid, rows)
        if issue is None:
            continue
        sess = (h.get("row") or {}).get("session") or {}
        dec[int(diid)] = {"rows": rows, "issue": issue, "prior": prior, "live": sess.get("group") in LIVE_GROUPS,
                          "wait_tag": wait_tag, "parked": sum(1 for r in tracker.unanswered_decisions(conn, diid) if r["deferred_at"])}
    deferred, seen = [], set()
    for x in todos_model.deferred_outside(todos_model.deferred_decisions(conn), ask_iids):
        iid = x["iid"]
        if iid in seen:
            continue
        seen.add(iid)
        rows = [r for r in tracker.decisions(conn, iid, state="open") if r["deferred_at"]]
        if not rows:
            continue
        issue, prior, _wt = _issue_dec(conn, iid, rows)
        if issue is not None:
            deferred.append({"iid": iid, "issue": issue, "rows": rows, "prior": prior})
    chains = {d["iid"]: now_model.next_pans(conn, d["iid"]) for d in card["rows"].get("stall") or ()
              if d.get("iid") is not None}
    return {"card": card, "dec": dec, "deferred": deferred, "chains": chains, "at": card["at"]}


# ── 행 조각 ────────────────────────────────────────────────────────────────

def _ic(st, icon_html):
    return f'<span class="nw-ic st-{st}">{icon_html}</span>'


def _k(st, word):
    return f'<span class="nw-k st-{st}">{ui.esc(word)}</span>'


def _a(href, icon_html, label, *, blank=False):
    """판 줄 링크 하나 — 콘솔 안 경로(`/…`)면 `ui.addr` 가 접두를 붙인다. 글은 이스케이프한다(`&` 가 든 날 경로 포함, R4)."""
    tgt = ' target="_blank" rel="noopener"' if blank else ""
    return f'<a class="mi" href="{ui.addr(ui.esc(href))}"{tgt}>{icon_html} {ui.esc(label)}</a>'


def _issue_line(iid):
    return _a(f"/issues/{int(iid)}", ui.icon("article"), "이슈 열기") if iid is not None else ""


def _title(iid, text):
    full = f"#{int(iid)} {text}" if iid is not None else text
    num = f'<span class="num rp-dim">#{int(iid)}</span> ' if iid is not None else ""
    return f'<span title="{ui.esc(full)}">{num}{ui.esc(text)}</span>'


def _row(k, key, iid, icon_html, title_html, tail_html, acts_html, info_html="", *, extra_attrs="", hidden=False):
    attrs = f' data-kind="{k}"'
    if iid is not None:
        attrs += f' data-iid="{int(iid)}"'
    attrs += extra_attrs + (" hidden" if hidden else "")
    return rowpanel.row(key=key, icon="", icon_html=icon_html, title_html=title_html, tail_html=tail_html,
                        acts_html=acts_html, info_html=info_html, attrs=attrs)


def _warn(d, hidden):
    h = d["hit"]
    lines = rowpanel.acts(_issue_line(h.get("iid")), _a(h.get("href") or "/", ui.icon("arrow_right_alt"), "그 화면 열기"))
    return _row("warn", f'nw-warn-{h.get("seq") or 0}', None, _ic("bad", ui.icon("warning")), ui.esc(h["text"]),
                f'{_k("bad", "경고")} · {ui.esc(h["text"])}', lines, hidden=hidden)


def _fail(d, token, hidden):
    h = d["hit"]
    tail = [_k("bad", "머지 실패")] + [ui.esc(x) for x in (next_view._hm(h.get("at")), h.get("repo_label"), h.get("detail"))
                                       if x]
    retry = next_view._post(f'/merge/{h["rid"]}/retry', token, "재시도", ui.icon("replay"),
                            "실패한 머지 요청을 큐에 다시 올린다", fields=(("back", flow.NOW_RETRY_BACK),),
                            confirm=next_view.retry_confirm(h))
    log = (_a(f'/merge/{h["rid"]}/log', ui.icon("manage_search"), "게이트 로그") if gatelog.exists(h["rid"]) else "")
    dismiss = next_view._post(f'/merge/{h["rid"]}/dismiss', token, "내리기", ui.icon("delete_outline"),
                              "이 실패를 머지 큐에서 내린다", fields=(("back", flow.NOW_DISMISS_BACK),),
                              form_attrs=" data-rp-danger")
    return _row("fail", f'nw-fail-{h["iid"]}', h["iid"], _ic("bad", ui.icon("warning")), _title(h["iid"], h["title"]),
                " · ".join(tail), rowpanel.acts(log + dismiss + _issue_line(h["iid"]), retry), hidden=hidden)


def _stall_tail(r):
    t = r.get("turn")
    if t:       # 까닭과 누구 차례인지만 — 시각은 안 쓴다(이슈 #20018 판단 17). 지난 예약은 날짜가 곧 낱말이다
        if t["kind"] == "past":
            return f'{_k("bad", t["word"])} · {ui.esc(t["short"])}'
        return f'{_k("bad", "멈춤")} · {now_view._stall_meta(r)}'
    if r.get("ran"):        # 회차가 보통으로 끝났다 — 멈춘 것이 아니라 띄울 차례다(결정 20018.5)
        word, rest = chain_state.round_end(r["ran"])
        return f'{_k("warn", word)} · {ui.esc(rest)}'
    if r.get("manual"):     # 예약을 취소했거나 띄우지 말라고 넘겼다 — 멈춘 것이 아니라 내가 띄우면 된다(이슈 #20018)
        return _k("warn", chain_state.MANUAL_WORD)
    m = r.get("stall_min")
    if r.get("stall_src") == "issue":
        head = "세션 기록 없음"
    else:
        at = sl.kst(r.get("stall_at"))
        head = f"마지막 세션 {at.strftime('%m-%d %H:%M')}" if at is not None else "마지막 세션 시각 모름"
    age = ui.esc(now_view._stall_age(m).removesuffix(" 멈춤"))
    if m is not None and m >= now_model.STALL_RED_DAYS * 1440:
        age = f"<b>{age}</b>"
    return f'{_k("bad", "멈춤")} · {ui.esc(head)} · <span class="num">{age}</span>'


def _stall(d, token, m, hidden):
    """멈춤 행 — 누르면 판과 시트가 이 이슈의 진단(`/issues/N/diag?on=now`)을 그때 받아 세운다(이슈 #20018 판 3). 결론과 바닥 단추(띄우기·
    닫기)는 그 조각의 것이라 행은 보관·보류로·이슈 열기만 든다. 여기서 행마다 진단하지 않는다 — 밀기는 흐름이 이미 아는 갈래로 정한다:
    왼쪽은 늘 보관, 오른쪽은 다음 회차를 한 번에 띄울 수 있을 때만이고 닫을 차례에는 없다."""
    h = d["hit"]
    r, iid = h["row"], int(h["iid"])
    label, ic, href, fields, _tip = now_view.stall_archive(iid)
    lines = now_view._form(href, token, fields, label, ic, cls="mi", sw="archive")
    state = (r.get("issue") or {}).get("state") or ""
    if state != "hold":
        # `was` — 목록을 받은 뒤 다른 곳에서 닫힌 이슈를 보류로 되살리지 않는다(`issues.handle_state` 가 409 로 말한다)
        lines += now_view._form(f"/issues/{iid}/state", token, (("state", "hold"), *((("was", state),) if state else ()), ("back", "/")),
                                "보류로", ui.icon("snooze"), cls="mi")
    swipe, resume = ' data-swipe-l="archive"', ""
    if next_view._stall_resumes(r):
        # 오른쪽 밀기가 보낼 폼 — 판의 줄이 아니라서 `.rp-acts` 밖이다
        swipe += ' data-swipe-r="resume"'
        resume = f'<div hidden>{next_view._stall_main(r, token, sw=True)}</div>'
    chain = now_view.chain_html((m.get("chains") or {}).get(iid) or ())
    chain = chain.split('<div class="nw-next">')[0]       # 판에는 긴 꼴(`.nw-chain`)만(판단 77)
    info = rowpanel.late(f"/issues/{iid}/{next_view.DIAG_ACTION}?on=now", "진단을 읽는 중", iid) + chain
    k = (r.get("turn") or {}).get("kind")
    icon = (_ic("warn", ui.icon("play_arrow")) if r.get("ran") or r.get("manual") else
            _ic("bad", ui.icon("event") if k == "past" else ui.icon("pause_circle")))
    return _row("stall", f"nw-stall-{iid}", iid, icon, _title(iid, h["title"]), _stall_tail(r),
                rowpanel.acts(lines + _issue_line(iid), "") + resume, info, extra_attrs=swipe + rowpanel.FULL, hidden=hidden)


def _decision(d, token, dm, hidden, *, deferred=False):
    """결정 행 — 판 덧줄이 결정 판(`decision_panel.render`), 판 줄·주 동작이 `decision_panel.acts`. 폰 시트는 92%·판 보존."""
    issue, rows = dm["issue"], dm["rows"]
    iid = int(issue["id"])
    live, wait_tag, parked = dm.get("live", False), dm.get("wait_tag", False), dm.get("parked", 0)
    age = "" if deferred else na.age_text((d or {}).get("hit", {}).get("wait_min"))
    info = decision_panel.render(token, issue, rows, prior=dm.get("prior") or {}, live=live, wait_tag=wait_tag,
                                 deferred=deferred, parked=parked)
    ic = _ic("mute", ui.icon("snooze")) if deferred else _ic("warn", ui.icon("contact_support"))
    return _row("deferred" if deferred else "ask", f'nw-{"dfr" if deferred else "ask"}-{iid}', iid, ic,
                _title(iid, issue.get("title") or ""),
                decision_panel.tail(rows, live=live, wait_tag=wait_tag, age=age, parked=parked),
                decision_panel.acts(token, iid, rows, deferred=deferred), info,
                extra_attrs=rowpanel.FULL + rowpanel.KEEP + f' data-ask-iid="{iid}"', hidden=hidden)


def _ask(d, token, m, hidden):
    h = d["hit"]
    if d["action"]["kind"] == "answer":
        dm = (m.get("dec") or {}).get(h.get("dec_iid") or h.get("iid"))
        if dm:
            return _decision(d, token, dm, hidden)
    iid = h.get("iid")
    tail = [_k("warn", h.get("word") or "세션 물음")]
    age = na.age_text(h.get("wait_min"))
    if age:
        tail.append(f'<span class="num">{ui.esc(age)}</span>')
    talk = (now_view._talk_href({"iid": iid, "bg8": h.get("bg8") or ""}) if iid is not None
            else f'/sessions?s={h.get("bg8") or ""}')
    # 주 동작은 대화 보기다 — 웹 터미널 「터미널에서 답하기」는 걷었다(이슈 #2395). 권한 요청은 승인 화면이 주 동작이고 꼬리에
    # 명령 한 줄과 함께 걸린 일(열린 결정)을 덧붙인다(이슈 #20020)
    main, lines = _a(talk, ui.icon("forum"), "대화 보기"), ""
    if d["action"]["kind"] == "perm":
        main, lines = _a(h["href"], ui.icon(sl.PERM_ICON), sl.PERM_LABEL), main
        if h.get("dec_iid") is not None:
            lines += _a(f'/issues/{int(h["dec_iid"])}#idec', ui.icon("call_split"), "결정에 답하기")
    if (h.get("row") or {}).get("kind") == "perm":
        tail += [ui.esc(x) for x in h.get("also") or ()]
        if h.get("q"):
            tail.append(f'<code>{ui.esc(h["q"])}</code>')
    key = f"nw-ask-{iid}" if iid is not None else f'nw-ask-{h.get("bg8") or ""}'
    title = _title(iid, h.get("title") or "") if iid is not None else ui.esc(h.get("title") or h.get("bg8") or "")
    return _row("ask", key, iid, _ic("warn", ui.icon("contact_support")), title, " · ".join(tail),
                rowpanel.acts(lines + _issue_line(iid), main), hidden=hidden)


def _appr(d, token, hidden):
    h = d["hit"]
    hm = next_view._hm(h.get("at"))
    tail = [_k("warn", "승인 대기")] + [ui.esc(x) for x in (h.get("repo_label"), f"{hm} 등록" if hm else "") if x]
    main = next_view._post(f'/merge/{h["rid"]}/approve', token, "머지 승인", ui.icon("account_tree"),
                           "이 머지 요청을 승인한다 — 머지 큐가 차례에 머지한다", fields=(("back", flow.NOW_BACK),))
    lines = _a("/merge", ui.icon("format_list_bulleted"), "머지 큐 열기") + _issue_line(h["iid"])
    return _row("appr", f'nw-appr-{h["rid"]}', h["iid"], _ic("warn", ui.icon("account_tree")), _title(h["iid"], h["title"]),
                " · ".join(tail), rowpanel.acts(lines, main), hidden=hidden)


def _acct(d, hidden):
    h = d["hit"]
    tail = [_k("warn", "한도 문턱") if h.get("why") == "limit" else _k("bad", "재로그인 필요")]
    tail += [f"{w} {p}%" for w, p in (("5시간", h.get("p5")), ("7일", h.get("p7"))) if p is not None]
    main = _a(h.get("href") or "/infra/claude", ui.icon("data_usage"), "계정 화면 열기")
    sw = h.get("switch_href") or ""
    lines = (_a(sw, ui.icon("arrow_right_alt"), "이 계정으로 전환")
             if sw.startswith("/") and not sw.startswith("//") else "")
    return _row("acct", f'nw-acct-{h["name"]}', None, _ic("bad" if h.get("why") != "limit" else "warn", ui.icon("data_usage")),
                ui.esc(h["name"]), " · ".join(tail), rowpanel.acts(lines, main), hidden=hidden)


def _rep(d, token, hidden):
    h = d["hit"]
    iid = h["iid"]
    tail = [f'<b class="nw-k st-acc">안 본 리포트</b>'] + [ui.esc(x) for x in (next_view._hm(h.get("at")), h.get("rtitle")) if x]
    main = _a(f'/issues/{iid}/report/{h["rid"]}', ui.icon("description"), "리포트 열기")
    seen = next_view._post(f"/issues/{iid}/{next_view.SEEN_ACTION}", token, "봤음 — 왼쪽으로 밀어도 된다",
                           ui.icon("visibility"), "열지 않고 봤음으로 둔다 — 손댈 것에서 빠진다",
                           fields=(("back", flow.NOW_BACK),), form_attrs=f' data-seen="{int(iid)}" data-sw="seen"')
    return _row("rep", f"nw-rep-{iid}", iid, _ic("acc", ui.icon("description")), _title(iid, h.get("title") or ""),
                " · ".join(tail), rowpanel.acts(seen + _issue_line(iid), main), extra_attrs=' data-swipe-l="seen"',
                hidden=hidden)


def row_html(d, m, *, token, hidden=False):
    k = d["kind"]
    if k == "warn":
        return _warn(d, hidden)
    if k == "fail":
        return _fail(d, token, hidden)
    if k == "stall":
        return _stall(d, token, m, hidden)
    if k == "ask":
        return _ask(d, token, m, hidden)
    if k == "appr":
        return _appr(d, token, hidden)
    if k == "acct":
        return _acct(d, hidden)
    return _rep(d, token, hidden)


def _fold(m, token):
    """밀어 둔 결정 접힌 한 줄(판단 6) — 머리 수에 안 든다. 안에 결정 행과 같은 두 줄 행(판 줄 「되올리기」)."""
    dfr = m.get("deferred") or []
    n = sum(len(x["rows"]) for x in dfr)
    if not n:
        return ""
    first = dfr[0]
    t = first["rows"][0]["title"] or first["issue"].get("title") or ""
    more = f" 외 {n - 1}" if n > 1 else ""
    rows = "".join(_decision(None, token, x, False, deferred=True) for x in dfr)
    return (f'<details class="nw-fold"><summary class="rp-1-like">{ui.icon("snooze")} '
            f'<span>밀어 둔 결정 {n} — #{int(first["iid"])} {ui.esc(t)}{more}</span>{ui.icon("expand_more")}</summary>'
            f"{rows}</details>")


# ── 절 ─────────────────────────────────────────────────────────────────────

def render(m, *, token, stale_err=None):
    """손댈 것 절 — 뿌리 `div.nw-todo`(`data-src` 는 이 조각 주소 `PATH`). 세션을 모으는 중이거나 읽기 실패 띠가 서면
    `data-refetch`(4·8·16·32초, `web/frag.js`)."""
    c = m["card"]
    sess = c.get("sess") or "ok"
    pending = sess == "pending"
    refetch = f' data-refetch="{ui.addr(PATH)}"' if (pending or stale_err is not None) else ""
    rows_html, count = "", 0
    for k in na.LANES:
        lst = c["rows"].get(k) or []
        count += len(lst)
        rows_html += "".join(row_html(d, m, token=token, hidden=i >= na.PER_KIND)
                             for i, d in enumerate(lst))
        if len(lst) > na.PER_KIND:
            rows_html += (f'<button type="button" class="nw-more" data-more="{k}" aria-expanded="false">'
                          f'{ui.esc(na.NAMES[k])} {len(lst) - na.PER_KIND}건 더 보기</button>')
    at = c.get("at")
    stamp = at.strftime("%H:%M") + " 기준" if at is not None else "새로고침"
    head = (f'<div class="nw-head"><h2 id="nw-todo-h">손댈 것 <span class="nw-cnt">{count}</span></h2>'
            f'<a class="nw-rf" href="{ui.addr("/")}" data-nw-refresh title="새로 읽기">{ui.icon("refresh")} '
            f'<span class="num">{ui.esc(stamp)}</span></a></div>')
    body = next_view._stale_band(at, stale_err, again="다시 받기") if stale_err is not None else ""
    if pending:
        body += ('<p class="nw-wait meta" data-giveup="세션 상태를 못 읽었다 — 답 기다림·멈춤은 지금 모른다">'
                 '세션 상태를 모으는 중 — 답 기다림·멈춤은 몇 초 뒤 이 자리에 선다</p>')
    elif sess == "failed":
        body += (f'<p class="nw-wait meta">세션 상태를 못 읽었다 — 답 기다림·멈춤은 지금 모른다 · '
                 f'<a href="{ui.addr("/")}">새로고침</a></p>')
    if not count and sess == "ok" and stale_err is None:
        body += (f'<p class="nw-empty">{EMPTY}</p>'
                 f'<a class="nw-link" href="{ui.addr("/delegate")}">{ui.icon("outbox")} 맡길 거리 고르기</a>')
    body += rows_html + _fold(m, token)
    return (f'<div class="nw-todo" data-src="{ui.addr(PATH)}"{refetch}>'
            f'<section class="nw-sect" aria-labelledby="nw-todo-h">{head}{body}</section></div>')
