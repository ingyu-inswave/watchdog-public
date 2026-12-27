"""「다음 처리」 카드(이슈 #20421 §3.2) — 후보 고르기(`picks`)와 그리기(`render`, 이슈 #20421 Task 6).

차례는 `flow.wait_key` 를 쓴다 — 대기 칸 정렬과 같은 열쇠라 두 벌이 갈리지 않는다. `flow_view` 가 `_sections` 안에서 늦게 싣고,
이 모듈도 `flow_view`·`next_action`·`issues` 를 함수 안에서 늦게 싣는다(순환 import 를 피한다)."""
import delegate_model
import flow
import sessionlist as sl
import tracker
import ui

NAME = "다음 처리"
MEAN = "지금 손대면 일이 굴러가는 것 — 멈춰 다시 띄울 내 차례 행 다음에 대기 칸 차례(설정 화면에서 바꾼다)의 앞 몇 건. 답할 결정은 「내 차례」 구획이 맡는다"
ALL_HREF = "/delegate"
ALL_WORD = "맡길 거리 모두"
TIDY_LABEL = "판정하기"
READY_LABEL = "맡기기"

_KIND_WORD = {"stall": "띄운 적 있는 대기", "tidy": "정리자가 사람 몫으로 넘김", "ready": "바로 맡길 수 있다"}
_TIDY_TAIL = "판정하면 맡길 수 있다"


def _cands(rows, prefs):
    """후보 행 — ① 멈춰 다시 띄울 내 차례 행(목록 차례 그대로) ② 대기 행(`wait_key` 차례). 막힘·이슈 없는 행은 둘 다 뺀다. 대기 행은 손대도
    안 굴러가는 것(미완 선행 기다림·`wait:` 꼬리표 기다림)도 빼고, 띄워야 하는 행은 행의 띄우기와 같은 판정(`flow_view.can_launch`)을 지난다."""
    import flow_view
    first = [r for r in rows if r.get("bucket") == "me" and (r.get("action") or {}).get("kind") == "relaunch"
             and not r.get("blocked") and r.get("issue") and flow_view.can_launch(r)]
    wait = [r for r in rows if r.get("bucket") == "wait" and not r.get("blocked") and r.get("issue") and r.get("dg") != "queue"
            and not r.get("blockers") and not r.get("tag_word")
            and tracker.NO_LAUNCH_TAG not in (r["issue"].get("tags") or "").split(",")]
    return first, sorted(wait, key=lambda r: flow.wait_key(r, prefs))


def _kind(r):
    """후보 갈래 — stall(띄운 적 있는 대기)·tidy·ready(맡기기 규칙을 지난 바로 맡길 것)·other. 띄워야 하는데 못 띄우는 행은 None(후보 아님)."""
    import flow_view
    if int(r.get("sess_n") or 0) > 0:
        return "stall" if flow_view.can_launch(r) else None
    if r.get("dg") == "tidy":
        return "tidy"
    if r.get("dg") == "ready" and flow_view.can_launch(r) and delegate_model.delegable(
            r["issue"], blockers=r.get("blockers"), parent_open=bool(r.get("parent_open"))):
        return "ready"
    return "other"


def _why(r, kind):
    if kind == "relaunch":
        m = r.get("wait_min")
        return f"진행하다 멈춘 지 {sl.dur_text(m)}" if m is not None else "진행하다 멈춤"
    import flow_view
    iss = r["issue"]
    parts = []
    if iss.get("prio") == "high":
        parts.append("급함")
    if iss.get("due"):
        parts.append(f"마감 {iss['due'][5:10]}")
    if kind in _KIND_WORD:
        parts.append(_KIND_WORD[kind])
    if r.get("age") is not None:
        parts.append(flow_view.age_word(r["age"]))
    if kind == "tidy":
        parts.append(_TIDY_TAIL)
    return " · ".join(parts)


def _label(r, kind):
    if kind in ("relaunch", "stall"):
        import flow_view
        return flow_view.launch_word(r)
    return {"tidy": TIDY_LABEL, "ready": READY_LABEL}.get(kind) or flow.ACTION_LABEL["open"]


def picks(rows, prefs):
    """카드에 설 후보 — `[{"row", "kind", "why", "label"}]`, 길이 `min(prefs["next_n"], flow.NEXT_MAX)` 이하.
    kind ∈ relaunch·stall·tidy·ready·other."""
    n = min(int(prefs["next_n"]), flow.NEXT_MAX)
    first, wait = _cands(rows, prefs)
    out = []
    for r, kind in [(r, "relaunch") for r in first] + [(r, _kind(r)) for r in wait]:
        if len(out) >= n:
            break
        if kind is None:
            continue
        out.append({"row": r, "kind": kind, "why": _why(r, kind), "label": _label(r, kind)})
    return out


def asks(rows, layout="state"):
    """답할 결정이 걸린 내 차례 행 수 — 카드에 서지 않고 「내 차례」 구획이 맡는다는 안내 줄의 수. 구획 수와 같은 규칙(`flow_view.count_slot`)으로
    센다 — 결정 칸이 세는 몫(`other`, 밀어 둔 결정 묶)은 안 든다. 고정 행은 짜임(layout)을 따른다 — 「고정 칸 따로」(`pins`)면 「고정」 칸에
    서니 안 들고, 다른 두 짜임은 내 차례 칸에 서니 든다(이슈 #20619)."""
    import flow_view
    return sum(1 for r in rows
               if (r.get("action") or {}).get("kind") in ("answer", "reply") and flow_view.count_slot(r, layout=layout) == "me")


def _ask_word(n):
    return f"답할 결정 {n}건은 내 차례에"


def _button(p, token, cls):
    """행 단추 하나 — 띄우기는 행과 같은 길(`flow_view.launch_target`), 맡기기는 `/delegate/give/<id>` 로 바로 POST(`/issues` 에는 `delegate.js` 가
    없어 10초 취소 유예가 없다 — 누르면 곧 떠서 `/delegate?gave=` 로 간다. 막이는 `delegate_view.handle_give` 가 진다), 판정하기는 상세 편집 칸."""
    r, kind, word = p["row"], p["kind"], ui.esc(p["label"])
    iid = int(r["iid"])
    if kind in ("relaunch", "stall"):
        import flow_view
        path, fields = flow_view.launch_target(r)
        if r.get("launch_shut"):                # 못 띄우는 행(이슈 #20676) — 단추가 아니라 까닭이 있는 상세로 가는 글
            return f'<a class="wf-nx-shut" href="{ui.esc(ui.addr(path))}">{ui.icon("lock")}{word}</a>'
        if not fields:
            return f'<a class="{cls}" href="{ui.esc(ui.addr(path))}">{ui.icon("play_circle")}{word}</a>'
        return (f'<form method="post" action="{ui.esc(ui.addr(path))}">' + ui.hidden("token", token) + ui.hidden("back", flow.BACK)
                + "".join(ui.hidden(k, v) for k, v in fields) + f'<button type="submit" class="{cls}">{ui.icon("play_circle")}{word}</button></form>')
    if kind == "tidy":
        import issues
        return f'<a class="{cls}" href="{ui.esc(ui.addr(issues.detail_loc(iid, "/issues", edit=True)))}">{ui.icon("edit_note")}{word}</a>'
    if kind == "ready":
        return (f'<form method="post" action="{ui.esc(ui.addr(f"/delegate/give/{iid}"))}">' + ui.hidden("token", token)
                + f'<button type="submit" class="{cls}">{ui.icon("outbox")}{word}</button></form>')
    return f'<a class="{cls}" href="{ui.esc(ui.addr(f"/issues/{iid}"))}">{ui.icon("open_in_new")}{word}</a>'


def render(rows, prefs, *, token, layout="state"):
    """「다음 처리」 카드 html(이슈 #20421 §3.2) — 후보가 없거나 `next_n == 0` 이면 `""`. 카드 자리는 `flow_view._sections` 가 정하고, 맨 위
    (`next_at == "top"`)면 데스크톱도 접은 한 줄이 서는 표지(`wf-nx-top`)를 단다(이슈 #20619). 머리(`h2.wf-nx-h`)는 데스크톱, 접힌 한 줄
    (`.wf-nx-sf`)은 폰이 쓴다 — 접이는 대기 칸 `_sfold` 의 단추·상자·기억(`wd.sfold`)을 키 `next` 로 그대로 쓴다. 데스크톱은 상자의
    `hidden` 을 CSS 가 덮어 편 채로 선다(`web/shell.css` 「다음 처리 카드」). 첫 행 단추만 `btn sm`, 나머지는 `btn sm ghost`."""
    got = picks(rows, prefs)
    if not got:
        return ""
    n, k = len(got), asks(rows, layout)
    top = " wf-nx-top" if prefs.get("next_at") == "top" else ""
    first = got[0]
    fold = f'{NAME} {n} · #{int(first["row"]["iid"])} {first["label"]}' + (f" 외 {n - 1}" if n > 1 else "")
    gx = f'<span class="wf-gx">{ui.esc(_ask_word(k))}</span>' if k else ""
    body = "".join(
        f'<div class="wf-nx-r{" far" if p["row"].get("launch_pc") or p["row"].get("launch_shut") else ""}"><a class="wf-nx-t" href="{ui.esc(ui.addr("/issues/" + str(int(p["row"]["iid"]))))}">'
        f'<span class="wf-nx-ti">#{int(p["row"]["iid"])} {ui.esc(p["row"].get("title") or "")}</span>'
        f'<span class="wf-nx-why">{ui.esc(" · ".join(x for x in (p["why"], p["row"].get("launch_to")) if x))}</span></a>'
        f'{_button(p, token, "btn sm" if i == 0 else "btn sm ghost")}</div>' for i, p in enumerate(got))
    ask = f'<p class="wf-nx-ask">{ui.esc(_ask_word(k))}</p>' if k else ""      # 폰 몫 — 폰은 머리를 숨기니 같은 안내를 상자 안에 둔다
    return (f'<section class="wf-b wf-next{top}" id="wf-g-next" aria-label="{NAME}"><div class="wf-bl">'
            f'<h2 class="wf-g wf-nx-h" title="{ui.esc(MEAN)}"><span class="wf-gw">{NAME}</span> <span class="pill">{n}</span>{gx}</h2>'
            f'<button type="button" class="wf-sf wf-nx-sf" data-nav-item data-key="fold-sf-next" data-sf="next" aria-expanded="false"'
            f' aria-controls="wf-sf-next">{ui.icon("expand_more")}<span>{ui.esc(fold)}</span></button>'
            f'<div id="wf-sf-next" data-sfbox hidden>{body}{ask}'
            f'<a class="wf-nx-all" href="{ui.esc(ui.addr(ALL_HREF))}">{ALL_WORD}</a></div></div></section>')
