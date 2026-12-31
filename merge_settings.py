"""설정 화면 「머지 큐」 절 — 저장소마다 카드 하나(이슈 #20168).

카드는 세 블록이다. 「머지 게이트」·「내보내기」는 저장소 선언(`origin/<기준>` 커밋본, 실행기 행의 사본)을 **보이기만** 하고
줄마다 선언 파일의 그 행으로 가는 `/code` 링크를 둔다 — 선언 값은 화면에서 바꾸지 않는다(결정 20165.3). 「시점」은 그
저장소 몫 작업 행(시각·켜고 끄기·지금 실행·지난 실행)이고, 어느 행이 카드 몫인지와 행 HTML 은 잡 표를 아는 `batch` 가
정한다(`batch.merge_card_loaded`·`merge_job_html`). 이 모듈은 잡 표를 직접 읽지 않는다(`tests/test_batch_eff_net.py`).

쓰기는 종전 배치 처리기가 하고, 폼의 `back`(`/settings#merge-<키>`) 하나로 이 카드로 돌아온다. 저장소 켜고 끄기는 카드에
없다 — 상태 글과 저장소 화면 링크뿐이다.
"""
import os
import re
from typing import NamedTuple

import batch
import config
import repos
import tracker
import ui

GATE_TIMEOUT_DEFAULT = 1200       # `merge_worker.GATE_TIMEOUT_SEC` 와 같은 값 — 선언에 `gate.timeout` 이 없을 때 워커가 거는 시한


class Row(NamedTuple):
    """선언 블록의 한 줄. `v` 는 이스케이프한 HTML, `at` 은 `decl_lines` 키(비면 행 링크 없음)."""
    k: str
    v: str
    at: str


# ------------------------------------------------------------------ 선언 읽기

_TABLE_RE = re.compile(r"^\s*\[\s*([A-Za-z0-9_.-]+)\s*\]\s*(?:#.*)?$")
_ARRAY_RE = re.compile(r"^\s*\[\[\s*([A-Za-z0-9_.-]+)\s*\]\]\s*(?:#.*)?$")
_KEY_RE = re.compile(r"^\s*([A-Za-z0-9_-]+(?:\.[A-Za-z0-9_-]+)*)\s*=")
_TASK_KEY_RE = re.compile(r"""^\s*key\s*=\s*["']([^"']+)["']""")


def decl_lines(text):
    """선언 원문 → `{이름: 행 번호}`(1부터). 표 머리 `[a.b]` 는 `"a.b"`, 그 아래 키는 `"a.b.k"`, 표 앞 키는 `"k"`, 배열 표
    `[[jobs]]`·`[[on.merge]]` 는 그 블록의 `key = "x"` 로 `"jobs.x"`·`"on.merge.x"` → 블록 **머리 줄**이다. 주석·빈 줄과
    여러 줄 값의 이어진 줄은 건너뛴다. 같은 이름은 처음 것이다 — 줄 링크 자리라 TOML 해석기가 아니다."""
    out, table, array_at = {}, "", 0
    for n, line in enumerate((text or "").splitlines(), 1):
        s = line.strip()
        if not s or s.startswith("#"):
            continue
        m = _ARRAY_RE.match(line)
        if m:
            table, array_at = m.group(1), n
            continue
        m = _TABLE_RE.match(line)
        if m:
            table, array_at = m.group(1), 0
            out.setdefault(table, n)
            continue
        if array_at:
            m = _TASK_KEY_RE.match(line)
            if m:
                out.setdefault(f"{table}.{m.group(1)}", array_at)
            continue
        m = _KEY_RE.match(line)
        if m:
            out.setdefault(f"{table}.{m.group(1)}" if table else m.group(1), n)
    return out


def dur_text(sec):
    """초 → 「56분 30초」·「10분」·「90분」·「45초」. 시간 단위로 올리지 않는다(시한은 분으로 읽는다)."""
    sec = int(sec)
    mins, rest = divmod(sec, 60)
    if not mins:
        return f"{rest}초"
    return f"{mins}분 {rest}초" if rest else f"{mins}분"


def _code(argv):
    return f"<code>{ui.esc(' '.join(argv))}</code>"


def _mark_name(mark):
    """「test task : 실행됨」 → 「test task」 — 표지는 이름만 늘어놓는다."""
    return mark.rsplit(" : ", 1)[0].strip() or mark


def _timeout(tbl, default=None):
    """`(시한 글, 기본값이었나)` — 칸이 없고 기본값도 없으면 `("", False)`."""
    t = (tbl or {}).get("timeout")
    if t:
        return dur_text(t), False
    return (dur_text(default), True) if default else ("", False)


RED_KEYS = ("gate.red_again", "gate.red_halt", "gate.red_end")     # 진 게이트의 뒤를 정하는 설정(이슈 #20837)

_RED_END_WORDS = {"diagnose": "진단 세션을 띄우고, 그래도 지면 묻는다", "card": "바로 묻는다", "notify": "알리기만 한다"}


def red_settings(conn):
    """`RED_KEYS` 의 값 `{키: 값}` — 못 읽으면 공장값이다."""
    import defaults
    return {k: defaults.get_or_factory(k, conn) for k in RED_KEYS}


def _red_factory():
    import defaults
    return {k: defaults.factory()[k] for k in RED_KEYS}


def _red_link(key, text):
    return f'<a href="{ui.addr(f"/settings?at={key}")}">{text}</a>'


def _red_words(red):
    """짧은 점검이 없는 저장소의 「빨강이면」 — 설정값대로 말하고, 말마다 그 설정으로 잇는다."""
    again, halt = red["gate.red_again"] == "on", red["gate.red_halt"] == "always"
    first = _red_link("gate.red_again", "게이트를 한 번 더 돈다" if again else "다시 돌지 않는다")
    then = "또 지면 " if again else ""
    if halt:
        rest = f"{then}그 요청이 떨어지고 {_red_link('gate.red_halt', '줄이 선다')}"
    else:
        rest = f"{then}그 요청만 떨어지고, {_red_link('gate.red_halt', '기준 브랜치가 의심될 때만 줄이 선다')}"
    end = _red_link("gate.red_end", f"같은 이슈가 세 번 지면 {_RED_END_WORDS[red['gate.red_end']]}")
    return f"{first}. {rest}. {end}"


def gate_rows(m, after=False, red=None):
    """「머지 게이트」 블록의 줄(판단 7·11). 따라 받기 → 요청마다 → (짧은 점검이면) 전체 먼저 → 원격 → 표지 → 초록 기록 →
    생략 점검 → 빨강이면. 빨강이면 줄은 선언 값이 아니라 `[gate.quick]` 유무에서 센다. `after` 는 그 저장소의 전체 시험이 머지
    뒤로 간 것이다(`deployhold.wanted`, 이슈 #20816) — 「전체 먼저」 대신 「전체 나중」 줄이 선다. `red` 는 `red_settings` 의 값이고,
    없으면 공장값이다 — 짧은 점검이 없는 저장소의 「빨강이면」만 읽는다."""
    g, rows = m["gate"], []
    q = g.get("quick")
    sy = m.get("sync")
    if sy:
        t, _ = _timeout(sy, repos.SYNC_TIMEOUT_DEFAULT)
        rows.append(Row("따라 받기", f"머지 전에 {_code(sy['cmd'])} 로 {ui.esc(sy['ref'])} 을 받는다 · 시한 {t}", "sync"))
    gt, g_default = _timeout(g, GATE_TIMEOUT_DEFAULT)
    gt += "(기본값)" if g_default else ""
    if q:
        rows.append(Row("요청마다", f"짧은 점검 {_code(q['cmd'])} · 시한 {dur_text(q['timeout'])}", "gate.quick"))
        which = f"경로 {len(q['full_paths'])}곳이나 선언한 내용 패턴을 고친 요청"
        rows.append(Row("전체 나중", f"{which}도 짧은 점검만 받고 머지한다 — 전체 시험 {_code(g['cmd'])} 은 머지 뒤 main 에서 돌고, "
                                   "초록이거나 진 시험이 다른 머지 탓이면 배포한다", "gate.cmd") if after else
                    Row("전체 먼저", f"{which}은 전체 시험 {_code(g['cmd'])} 을 먼저 · 시한 {gt}", "gate.cmd"))
    else:
        rows.append(Row("요청마다", f"{_code(g['cmd'])} · 시한 {gt}", "gate.cmd"))
    r = g.get("remote")
    if r:
        # 다른 client 는 워커가 원격 없이 로컬로 돌린다(이슈 #20228 판 6)
        tail = "" if r.get("client") == config.PCRUN_CLIENT else " · 지원하지 않는 client 라 이 PC 에서 돈다"
        rows.append(Row("원격", _code([r["client"], *r["args"]]) + tail, "gate.remote"))
    marks = g.get("marks") or []
    if q:
        rows.append(Row("표지", f"짧은 점검 {len(q['marks'])} · 전체 시험 {len(marks)}", "gate.quick"))
    elif marks:
        rows.append(Row(f"표지 {len(marks)}", " · ".join(ui.esc(_mark_name(x)) for x in marks), "gate.marks"))
    if g.get("ledger"):
        rows.append(Row("초록 기록", "같은 트리가 이미 초록이면 다시 돌지 않는다", "gate.ledger"))
    sc = g.get("skip_check")
    if sc:
        rows.append(Row("생략 점검", _code(sc["cmd"]), "gate.skip_check"))
    if q:
        rows.append(Row("빨강이면", "진 시험을 머지 커밋과 기준 브랜치에서 다시 돈다 — 이 요청 탓이면 그 요청만 실패하고 줄은 서지 않는다. "
                                f'다시 도니 통과한 것만 남았으면 <a href="{ui.addr("/settings?at=gate.shaky")}">설정</a>대로 한다', "gate.quick"))
    else:
        rows.append(Row("빨강이면", _red_words(red or _red_factory()), "gate"))
    return rows


def gate_summary(m, red=None):
    """접힌 「머지 게이트」 머리의 한 줄(이스케이프한 HTML) — 「esq-test 원격 · 시한 56분 30초 · 빨강이어도 줄은 의심될 때만 선다」.
    `red` 는 `gate_rows` 의 것이다."""
    g = m["gate"]
    q = g.get("quick")
    head = "따라 받기 뒤 " if m.get("sync") else ""
    if q:
        return f"{head}짧은 점검 {dur_text(q['timeout'])} · 빨강이어도 줄은 안 선다"
    name = ui.esc(os.path.basename(g["cmd"][0])) + (" 원격" if g.get("remote") else "")
    t, _ = _timeout(g, GATE_TIMEOUT_DEFAULT)
    red = red or _red_factory()
    if red["gate.red_halt"] != "always":
        end = "빨강이어도 줄은 의심될 때만 선다"
    else:
        end = "두 번 지면 줄이 선다" if red["gate.red_again"] == "on" else "빨강이면 줄이 선다"
    return f"{head}{name} · 시한 {t} · {end}"


def _push_text(m, push_name):
    p = m.get("push")
    if not p:
        return ""
    if p["how"] == "batch":
        return (f"배치 — 아래 「{ui.esc(push_name or p.get('job', ''))}」 시각에 민다"
                + (" · 근무 창을 지킨다" if p.get("window") else ""))
    if p["how"] == "direct":
        if not p.get("after_merge"):
            return "직접 — 머지 뒤에 저절로 밀지 않는다"
        return "머지 뒤 바로" + (" — 포크 origin 으로" if m.get("sync") else "")
    return "push 하지 않는다"


def missing(m):
    """판단 6 — 「원격 게이트·짧은 점검·보류 경로·머지 뒤 작업」 가운데 선언에 없는 것."""
    g = m["gate"]
    have = (("원격 게이트", g.get("remote")), ("짧은 점검", g.get("quick")),
            ("보류 경로", (m.get("merge") or {}).get("hold_paths")), ("머지 뒤 작업", (m.get("on") or {}).get("merge")))
    return [name for name, v in have if not v]


def export_rows(m, push_name):
    """「내보내기」 블록의 줄 — push · 배포 · 보류 경로 · 머지 뒤 작업 · 선언에 없음."""
    rows = []
    push = _push_text(m, push_name)
    if push:
        rows.append(Row("push", push, "push"))
    d = m.get("deploy")
    if d:
        t, _ = _timeout(d)
        rows.append(Row("배포", _code(d["cmd"]) + (f" · 시한 {t}" if t else ""), "deploy"))
    else:
        rows.append(Row("배포", "없음", ""))
    hp = (m.get("merge") or {}).get("hold_paths")
    if hp:
        rows.append(Row("보류 경로", " · ".join(_code([x]) for x in hp), "merge.hold_paths"))
    hooks = (m.get("on") or {}).get("merge") or []
    if hooks:
        rows.append(Row("머지 뒤 작업", " · ".join(ui.esc(t.get("name") or t["key"]) for t in hooks),
                        f"on.merge.{hooks[0]['key']}"))
    lack = missing(m)
    if lack:
        rows.append(Row("선언에 없음", " · ".join(lack), ""))
    return rows


def export_summary(m, push_name):
    """접힌 「내보내기」 머리의 한 줄 — 「push 배치 · 배포 없음」."""
    p = m.get("push") or {}
    word = {"batch": "배치", "direct": "머지 뒤 바로" if p.get("after_merge") else "직접", "none": "안 함"}.get(p.get("how"))
    d = m.get("deploy")
    bits = [f"push {word}"] if word else []
    bits.append(f"배포 {ui.esc(os.path.basename(d['cmd'][0]))}" if d else "배포 없음")
    return " · ".join(bits)


# ------------------------------------------------------------------ 카드

def _decl_href(repo, er):
    """선언 파일의 `/code` 경로(조각·접두 없음 — 칸에 넣을 때 `ui.addr`) — 실행기 행에 경로가 없으면 빈 글(링크 없이 글만)."""
    if not er or not (er.get("local_path") or "").strip():
        return ""
    import codeview                                        # 함수 안 — 설정 화면이 코드 화면 모듈을 늘 싣지 않게
    ref = (er.get("manifest_sha") or "").strip() or f"origin/{repo['base']}"
    return codeview.url(repo["key"], ref, "blob", repo.get("manifest_path") or repos.DEFAULT_MANIFEST)


def _kv(row, href, lines, path, none=False):
    n = lines.get(row.at) if row.at else None
    if href and n:
        lab = ui.esc(f"선언에서 바꾼다 — {path} {n}행")
        ln = f'<a class="ln" href="{ui.esc(ui.addr(href))}#L{n}" aria-label="{lab}" title="{lab}">{n}행</a>'
    else:
        ln = '<span class="ln"></span>'
    return (f'<div class="kv{" kv-none" if none else ""}"><span class="k">{ui.esc(row.k)}</span>'
            f'<span class="v">{row.v}</span>{ln}</div>')


def _block(title, summary, rows, href, lines, path):
    body = "".join(_kv(r, href, lines, path, none=r.k == "선언에 없음") for r in rows)
    return (f'<details class="blk" open><summary class="bh"><h4>{title}</h4><span class="bsum">{summary}</span>'
            f'<span class="b-exp">{ui.icon("expand_more")}</span></summary>{body}</details>')


def _manifest(repo, er):
    """`(검증본 또는 None, 사유)` — 꺼진 저장소도 저장된 사본을 지금 규칙으로 검증한다."""
    if not er:
        return None, repos.NO_PATH
    if not er.get("manifest_ok"):
        return None, er.get("manifest_error") or ""
    return repos.validate_manifest(er.get("manifest_text") or "", base=repo["base"])


def card_html(token, repo, er, name, items, now, refs, *, saved=None, raced=None, gated=None, job=None, live=None, after=False, red=None):
    """저장소 카드 하나 — `<article class="card rc" id="merge-<키>" tabindex="-1">`(`/settings#merge-<키>` 로 오면 초점이 선다).
    `job` 이 이 카드의 잡이면 그 행이 착지 행이다(이슈 #20223 판 1 — `batch.merge_job_html(landed=True)`). 아니면 조용히 무시한다.
    `live` 는 잡마다의 띠(`batch.live_strips`)다. `after`·`red` 는 `gate_rows` 의 것이다."""
    key = repo["key"]
    ek = ui.esc(key)
    on = bool(repo["enabled"])
    # 등록이 켜져 있다는 표시 — 스위치 모양 회색이다. 이 카드의 초록 체크는 지난 실행 「성공」 한 뜻이다(이슈 #20223 r3 판단 79)
    state = (f'<span class="rstate st-on">{ui.icon("toggle_on")}켜짐</span>' if on
             else f'<span class="rstate st-off">{ui.icon("pause_circle")}꺼짐</span>')
    path = repo.get("manifest_path") or repos.DEFAULT_MANIFEST
    href = _decl_href(repo, er)
    sha = ((er or {}).get("manifest_sha") or "").strip()[:7]
    change = (f'<a href="{ui.esc(ui.addr(href))}" title="{ui.esc(path)}">선언에서 바꾼다</a>' if href else "선언에서 바꾼다")
    # 토막마다 한 덩이(`.mi`) — 폰에서 줄이 토막 사이에서만 꺾인다(가운뎃점은 CSS 가 토막 끝에 붙인다)
    meta = "".join(f'<span class="mi">{b}</span>' for b in [f"기준 {ui.esc(repo['base'])}"] + ([f"선언 커밋 {ui.esc(sha)}"] if sha else [])
                   + [f"게이트와 내보내기는 {change}", f'켜고 끄기는 <a href="{ui.base()}/repos#repo-{ek}">저장소 화면</a>'])
    m, err = _manifest(repo, er)
    push_name = next((x[0]["name"] for x in items if x[4] == "push"), "")
    if m is None:
        decl = (f'<p class="alert">{ui.icon("report_problem")}<span><b>선언을 못 읽었다</b> — '
                f'{ui.esc(repos.human_error(repos.raw_error(err)))}. <a href="{ui.base()}/repos#repo-{ek}">저장소 화면에서 다시 점검</a></span></p>')
    else:
        lines = decl_lines((er or {}).get("manifest_text") or "")
        decl = (_block("머지 게이트", gate_summary(m, red), gate_rows(m, after, red), href, lines, path)
                + _block("내보내기", export_summary(m, push_name), export_rows(m, push_name), href, lines, path))
    back = f"/settings#merge-{key}"
    back = back if batch.MERGE_BACK_RE.fullmatch(back) else ""
    if items:
        hint = batch.merge_push_hint(items)
        rows = "".join(batch.merge_job_html(token, it, now, refs, back=back, hint=hint if it[4] == "push" else "",
                                            landed=job is not None and it[0]["id"] == job,
                                            live=(live or {}).get(it[0]["key"], ""))
                       for it in items)
        when = (batch.merge_banners(items, now, saved=saved, raced=raced, gated=gated)
                + f'<ul class="jobs" data-mq-jobs>{rows}</ul>')
    else:
        direct = bool(m) and (m.get("push") or {}).get("how") == "direct" and (m.get("push") or {}).get("after_merge")
        add = f'<a href="{ui.esc(ui.addr(href))}">선언에 작업 더하기</a>' if href else ""
        when = (f'<div class="empty"><p>정해진 시각에 도는 작업이 없다'
                f'{" — push 는 머지 뒤 바로 나간다" if direct else ""}.</p>{add}</div>')
    return (f'<article class="card rc" id="merge-{ek}" tabindex="-1"><div class="rc-head">'
            f'<h3 class="rc-t">{ui.esc(name)}<span class="rc-key">{ek}</span></h3>{state}</div>'
            f'<p class="rc-meta">{meta}</p>{decl}'
            f'<section class="blk blk-when"><div class="bh"><h4>시점</h4></div>{when}</section></article>')


def section_html(token, *, auto_on, auto_href, now=None, saved=None, raced=None, gated=None, job=None, head_tail=""):
    """설정 화면 「머지 큐」 절 전체 — 머리 글, 자동 실행 한 줄, 등록 순 저장소 카드. 읽기만 한다. `head_tail` 은 머리 제목 뒤에 붙는 조각
    (설정 화면의 「바로 걸림」 꼬리표, 이미 이스케이프한 것 — 이슈 #20485)."""
    import deployhold
    import settings_page                                     # 함수 안 — 설정 화면이 이 모듈을 부른다
    now = now or tracker._now()
    conn = tracker.connect()
    try:
        pairs = repos.pairs(conn)
        cards, refs = batch.merge_card_loaded(conn, now) if pairs else ({}, {})
        live = batch.live_strips(conn, now) if pairs else {}
        red = red_settings(conn) if pairs else None             # 저장소마다 다시 읽지 않는다
        after = {r["key"] for r, _ in pairs
                 if r["key"] in config.MERGE_REPOS and deployhold.wanted(conn, r["key"], config.MERGE_REPOS[r["key"]])}
    finally:
        conn.close()
    names = repos.display_names([(r, repos.declared_label(er)) for r, er in pairs])
    if pairs:
        body = "".join(card_html(token, r, er, names[r["key"]], cards.get(r["key"], []), now, refs,
                                 saved=saved, raced=raced, gated=gated, job=job, live=live, after=r["key"] in after, red=red)
                       for r, er in pairs)
    else:
        body = f'<p class="meta">등록된 저장소가 없다 — <a href="{ui.base()}/repos">저장소 화면</a>에서 더한다</p>'
    return (f'<section class="mset" id="sec-merge"><div class="mset-head"><h2>머지 큐</h2>{head_tail}</div>'
            f'<p class="mset-lead">{settings_page.card_lead("sec-merge")}</p>'
            f'<p class="mset-lead mset-last">머지 큐 자동 실행 <b>{"켬" if auto_on else "끔"}</b> · '
            f'<a href="{ui.esc(auto_href)}">화면·동작 절에서 바꾼다</a></p>{body}</section>')
