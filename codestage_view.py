"""끝남 뒤 단계 그림 조각(이슈 #2415) — 아이콘·꼬리·띠·시트 몸통·다음 걸음 줄 한 벌.

판정은 `codestage`(순수 셈)와 `codestage_facts`(재료)가 하고, 이 모듈은 그 dict(`Item`·`Stage`·`RepoStage`)를 HTML 로만
옮긴다 — DB·git·파일을 열지 않는다. 지금(`/`) 오늘 끝남·「전에 끝남 · 아직 못 씀」·「머지·내보내기」, 이슈 화면 최근 끝남,
이슈 상세의 코드 줄과 진단이 모두 이 조각을 부른다. 화면 결정의 정본은 `specs/2026-12-05-done-stages-mockups/decisions.md`(시안 r1).

- 상태 여섯(R12)의 아이콘은 **글자 그대로** 부른다(`state_icon`) — 사전 값을 변수로 넘기면 `icon_scan` 이 못 줍고 폰트
  재생성 때 빠진다(`docs/icons.md`). 색은 `.st-*`(`codestage.TONE`), 낱말 굵기는 `.nw-k`.
- 띠(`band_html`)는 폰만 보인다(판단 27 — 1180px 이상 CSS 가 숨긴다). 끝 단계 전이고 칸을 셀 수 있는 행에만 단다.
- 다음 걸음(판단 21)은 링크 줄뿐이다 — 실행 단추는 두지 않는다(머지 큐 줄이 동작의 자리다).
- 새 CSS 이름은 모두 `cd-`(`cs-` 는 사슬 보기가 쓴다). 행 높이는 공용 `rp-` 규칙 그대로다.
"""
import codestage as cs
import merge_progress
import ui

_KIND_WORD = {"close": "닫힘", "merge": "머지", "report": "리포트"}


# ── 아이콘·낱말·꼬리 ──

def state_icon(k):
    """상태 아이콘(R12) — `<span class="nw-ic st-…">` 안 아이콘 하나. 모르는 키는 「셀 단계 없음」으로 그린다."""
    if k == "ok":
        ic = ui.icon("check_circle")
    elif k == "run":
        ic = ui.icon("progress_activity")
    elif k == "wait":
        ic = ui.icon("schedule")
    elif k == "me":
        ic = ui.icon("priority_high")
    elif k == "fail":
        ic = ui.icon("warning")
    else:
        ic = ui.icon("remove")
        k = "none"
    return f'<span class="nw-ic st-{cs.TONE[k]}">{ic}</span>'


def word_html(k, word):
    """상태 낱말 — 상태 색 600."""
    return f'<span class="nw-k st-{cs.TONE.get(k, "mute")}">{ui.esc(word)}</span>'


def tail_html(stage):
    """행 꼬리 — 「단계 낱말(상태 색) · det」(시안 `stageTail`)."""
    det = stage.get("det") or ""
    return word_html(stage.get("k"), stage.get("word") or "") + (f" · {ui.esc(det)}" if det else "")


def band_html(item):
    """폰 띠 — 끝 단계 전 저장소 한 줄의 칸(R27). 지난 칸 `d`, 지금 칸 `r`(도는 중)·`f`(실패)·`m`(내 차례)·빈 클래스(기다림),
    나머지 빈 `<i>`. 쓸 수 있음·단계 모름·없음은 ""(단계 모름은 칸을 못 채워 빈 칸이 「기다림」처럼 읽힌다)."""
    if not item or item.get("k") in ("ok", "none"):
        return ""
    n, done = int(item.get("n") or 0), int(item.get("done") or 0)
    if n < 1 or done >= n:
        return ""
    now_cls = {"run": "r", "fail": "f", "me": "m"}.get(item["k"], "")
    cells = "".join('<i class="d"></i>' if i < done else f'<i class="{now_cls}"></i>' if i == done else "<i></i>"
                    for i in range(n))
    return f'<span class="cd-band" aria-hidden="true">{cells}</span>'


# ── 단계 목록 ──

def pipe_html(item, now, head=""):
    """단계 목록 한 장(시안 `pipeHtml`) — 머리(아이콘 · 「이름 · 낱말」 또는 `head` 글 · 오른쪽 끝 단계), 단계마다 줄
    (아이콘 · 이름 · 설명 · 오른쪽 시각 칸). `head` 는 날글이다(여기서 이스케이프한다)."""
    k, end = item.get("k"), item.get("end") or ""
    end_txt = (f"{end} 까지 끝남" if k == "ok" else f"끝 단계 {end}") if end else ""
    title = ui.esc(head) if head else f'{ui.esc(item.get("label") or "")} · {word_html(k, item.get("word") or "")}'
    out = [f'<div class="cd-pipe"><div class="cd-pipe-h">{state_icon(k)}<span>{title}</span>'
           f'<span class="cd-end">{ui.esc(end_txt)}</span></div>']
    for sk, name, desc, at in item.get("steps") or ():
        out.append(f'<div class="cd-step">{state_icon(sk)}<span><span class="nm">{ui.esc(name)}</span>'
                   f'<span class="dt">{ui.esc(desc)}</span></span>'
                   f'<span class="num">{ui.esc(cs.when_long(at, now)) if at else ""}</span></div>')
    out.append("</div>")
    return "".join(out)


# ── 다음 걸음 줄 ──

def _line(href, icon_html, label):
    """판 줄 링크 하나(`<a class="mi">`)."""
    return f'<a class="mi" href="{ui.addr(href)}">{icon_html} {ui.esc(label)}</a>'


def _fixes(items, now):
    """다음 걸음 — [(주소, 아이콘, 글, 짧은 이름 또는 "")]. 실패·내 차례·도는 머지 게이트·push 기다림일 때 그 일을 볼 자리다. 같은 줄은 한 번만."""
    out, seen = [], set()

    def add(href, icon_html, label, short=""):
        if (href, label) not in seen:
            seen.add((href, label))
            out.append((href, icon_html, label, short))

    for it in items or ():
        key, name, rid = it.get("repo") or "", it.get("label") or "", int(it.get("rid") or 0)
        lane = f"/merge#lane-{key}"
        fix = it.get("fix") or ""
        if fix == "merge":
            add(merge_progress.gate_path(rid), ui.icon("history"), f"게이트 로그 — 큐 {rid}", "게이트 로그 열기")
            add(lane, ui.icon("account_tree"), f"머지 큐 {name} 줄 — 다시 올리기는 거기서", "머지 큐에서 다시 올리기")
        elif fix == "gate":
            at = cs.when_long(it.get("fix_at") or "", now)
            # 자동 수리는 push 를 따라가는 저장소 작업이라 지난 실행은 머지 큐 카드에 있다(이슈 #20168)
            add(f"/settings#merge-{key}", ui.icon("history"),
                f"머지 큐 설정 지난 실행 — 자동 수리 {at}" if at else "머지 큐 설정 지난 실행")
            add(lane, ui.icon("account_tree"), f"머지 큐 {name} 줄 — 지금 push 는 거기서")
        elif fix in ("deploy", "back"):
            add(f"/issues/{int(it.get('iid') or 0)}", ui.icon("history"), "배포 기록 — 마지막 줄")
            if fix == "deploy":                       # 되돌린 배포는 손으로 다시 쳐도 또 되돌아간다
                add(lane, ui.icon("account_tree"), f"머지 큐 {name} 줄 — 손 배포 명령과 다시 배포")
        elif it.get("k") == "me" and it.get("word") == "승인 대기":
            add(lane, ui.icon("account_tree"), f"머지 큐 {name} 줄 — 승인은 거기서")
        elif it.get("k") == "run" and it.get("word") == cs.GATE:
            add(merge_progress.gate_path(rid), ui.icon("history"), f"게이트 로그 — 큐 {rid}")
        elif (it.get("k") == "wait" and int(it.get("done") or 0) >= 1
              and any(s[1] == cs.PUSH for s in it.get("steps") or ())):
            add(lane, ui.icon("account_tree"), f"머지 큐 {name} 줄 — 지금 push 는 거기서")
    return out


def fix_lines(items, now):
    """다음 걸음 링크 줄(판단 21) — `_fixes` 를 판의 줄로 그린다."""
    return "".join(_line(href, icon_html, label) for href, icon_html, label, _short in _fixes(items, now))


# ── 시트 덧줄 몸통 ──

def issue_info(stage, meta, now, events=()):
    """이슈 시트 덧줄 몸통 — 첫 줄 「코드: 낱말 · 이슈: HH:MM 닫힘(끝 갈래) | 진행 중」, 저장소마다 단계 목록, 요청 없음 안내,
    오늘 사건 줄(`events` = `[(시각, 갈래)]`, 갈래 `close`·`merge`·`report`, 시각 오름)."""
    meta = meta or {}
    done_at = meta.get("done_at") or ""
    if meta.get("state") == "done" and done_at:
        kind = meta.get("end_kind") or ""
        issue = f"{cs.when(done_at, now)} 닫힘" + (f"({kind})" if kind else "")
    else:
        issue = "진행 중"
    out = [f'<p class="cd-sub">코드: {ui.esc(stage.get("word") or "")} · 이슈: {ui.esc(issue)}</p>']
    out += [pipe_html(it, now) for it in stage.get("items") or ()]
    if stage.get("none"):
        det = stage.get("det") or ""
        out.append(f'<p class="cd-note">{ui.esc(stage.get("word") or "")}{" — " + ui.esc(det) if det else ""}.'
                   ' 이 이슈에는 머지 요청이 없다.</p>')
    evs = sorted((e for e in events or () if e and e[0]), key=lambda e: e[0])
    if evs:
        words = " · ".join(f"{_KIND_WORD.get(kind, kind)} {cs.hm(at)}" for at, kind in evs)
        out.append(f'<p class="cd-evs">오늘 {ui.esc(words)}</p>')
    return "".join(out)


# ── 이슈 상세의 코드(이슈 #20621 결정 13) ──
# 값은 `issue_face.code_state` 가 낸다 — `line` 은 「지금 할 일」 줄 아래, `facts` 는 진단의 근거다.

def _face_link(href, icon_html, label):
    return f'<a class="nx-cg" href="{ui.addr(ui.esc(href))}">{icon_html} {ui.esc(label)}</a>'


def _queue_link(row):
    return _face_link(row["queue"], ui.icon("account_tree"), f"머지 큐 {int(row['rid'])} 열기")


def _line_links(row, now):
    """코드 줄의 링크 — 다음 걸음(`_fixes`)이고, 없으면 머지 큐의 그 요청이다. 배포 기록은 이 쪽의 그 줄로 간다."""
    out = ""
    for href, icon_html, label, short in _fixes([row], now):
        here = row.get("log") and href == f"/issues/{int(row['iid'])}"
        out += (f'<a class="nx-cg" href="#log{int(row["log"])}">{icon_html} {ui.esc(label)}</a>' if here
                else _face_link(href, icon_html, short or label))
    return out or _queue_link(row)


def now_line(state):
    """안 끝났거나 실패한 코드 — 저장소마다 「코드 · 단계 이름, 까닭 · 시각」 한 줄과 갈 곳. 없으면 빈 글."""
    if not state or not state["line"]:
        return ""
    rows = ""
    for r in state["line"]:
        when = f' · <span class="num">{ui.esc(r["when"])}</span>' if r["when"] else ""
        rows += (f'<div class="nx-cl{" bad" if r["k"] == "fail" else ""}">{state_icon(r["k"])}<span class="t"><b>코드 · {ui.esc(r["word"])}</b>, '
                 f'{ui.esc(r["det"])}{when}</span><span class="nx-cgs">{_line_links(r, state["now"])}</span></div>')
    return f'<div class="nx-code" id="code">{rows}</div>'


def diag_rows(state):
    """진단 근거의 「코드」 줄(`<dt>`·`<dd>`) — 한 줄, 단계마다 한 줄, 「머지 큐 N 열기」. 주소 `#code` 는 코드 줄이 없을 때 첫 줄이 든다."""
    out = ""
    for i, r in enumerate(state["facts"] if state else ()):
        here = "" if i or state["line"] else ' id="code"'
        steps = "".join(
            f'<li>{state_icon(k)}<span>{ui.esc(name)}{" — " + ui.esc(desc) if desc else ""}</span>'
            f'<span class="num">{ui.esc(cs.when_long(at, state["now"])) if at else ""}</span></li>' for k, name, desc, at in r["steps"])
        out += (f'<dt>코드</dt><dd{here}><span>{ui.esc(r["text"])}</span>'
                + (f'<ul class="nx-cs">{steps}</ul>' if steps else "") + _queue_link(r) + "</dd>")
    return out


def _merged_at(item):
    """머지된 Item 의 머지 시각 — 첫 단계(머지 게이트) 줄의 시각."""
    steps = item.get("steps") or ()
    return steps[0][3] if steps and steps[0][1] == cs.GATE else ""


def repo_info(rs, now, titles=None):
    """저장소 시트 몸통(시안 `repoSheet`) — 「쓸 수 있다 = …」 한 줄, 끝 단계 전이 있으면 「다음 단계」(가장 급한 것, 머지
    게이트 줄 뺌)와 「끝 단계 전 머지 n건 · 7일 안」 목록(id 내림), 없으면 「마지막 착지」, 도는 머지 게이트마다 단계 목록.
    `titles` = `{이슈 id: 제목}`(없으면 번호만)."""
    titles = titles or {}
    steps = tuple(rs.get("steps") or (cs.GATE,))
    out = [f'<p class="cd-note">쓸 수 있다 = {ui.esc(", ".join(steps))} 를 모두 지남(끝 단계 {ui.esc(steps[-1])})</p>']
    notyet = list(rs.get("notyet") or ())
    if notyet:
        it0 = min(notyet, key=lambda x: (cs.RANK[x["k"]], x["done"]))
        nxt = dict(it0, steps=[s for s in it0.get("steps") or () if s[1] != cs.GATE])
        out.append(pipe_html(nxt, now, head="다음 단계"))
        out.append(f'<div class="cd-pipe"><div class="cd-pipe-h">{state_icon(rs.get("k"))}'
                   f'<span>끝 단계 전 머지 {len(notyet)}건</span><span class="cd-end">{cs.EARLIER_DAYS}일 안</span></div>')
        for x in sorted(notyet, key=lambda x: -int(x["rid"])):
            iid = int(x["iid"])
            title = f"#{iid} {titles[iid]}" if titles.get(iid) else f"#{iid}"
            at = cs.when(_merged_at(x), now)
            desc = f"큐 {x['rid']} · " + (f"{at} 머지 · " if at else "") + (x.get("word") or "")
            out.append(f'<div class="cd-step">{state_icon(x["k"])}<span><span class="nm one">{ui.esc(title)}</span>'
                       f'<span class="dt">{ui.esc(desc)}</span></span><span class="num"></span></div>')
        out.append("</div>")
    elif rs.get("top"):
        top = rs["top"]
        out.append(pipe_html(top, now, head=f"마지막 착지 · 큐 {top['rid']}(#{top['iid']})"))
    for x in rs.get("run") or ():
        out.append(pipe_html(x, now, head=f"{cs.GATE} · #{x['iid']}"))
    return "".join(out)
