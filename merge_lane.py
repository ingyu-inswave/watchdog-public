"""머지 큐 줄 판 단계의 재료와 그림(이슈 #2413 판 3).

무엇 — 줄(저장소)을 눌러 연 판·시트의 단계 목록(장비 · 머지 게이트 · 배치 게이트 · push/머지 뒤)과 실패 시트의
장비·「다시 돌리기 전에」 단계를 그린다. 장비 이름(`hosts_of`)도 여기서 고른다. 화면 결정은
`specs/2026-12-05-merge-queue-mockups/decisions.md`(판단 14·15·16), 꼴은 시안 `work/core.js` 의 `sheetLane` 이다.

왜 따로 — `merge_queue` 는 이미 3천 줄이고, 낱말 고르기(`merge_rows`)는 HTML 을 내지 않는다. 이 모듈은
`merge_queue`·`merge_rows` 를 import 하지 않는다(순환) — 그쪽 값(보통 글·빠르기 글)은 부르는 쪽이 인자로 넘긴다.

읽기 규칙 — 여기 함수는 4초 조각 길에서 부르지 않는다. `hosts_of` 는 원격 설정 파일을, `read_load` 는 상태 줄
캐시를 읽는다 — `merge_queue` 가 30초 화면 길에서만 부르고(`_lane_extras`·`_page_parts`) 조각은 남긴 값을 쓴다.
"""
import datetime as _dt
import os
import re

import codestage
import config
import gate_stages
import merge_band
import merge_worker
import linewords
import pcwait
import statusline_merge
import ui

_EMPTY_HOSTS = {"short": "", "long": "", "fallback": "", "laptop": ""}
_LAPTOP_LANE = "laptop-run"
# 단계 아이콘 — 갈래마다 글자로 쓴다(`icon_scan` 이 줍는 꼴). 빈 갈래는 아이콘 자리만.
_STEP_ICON = {"ok": ui.icon("check_circle"), "run": ui.icon("progress_activity"), "queue": ui.icon("schedule"),
              "fail": ui.icon("warning")}
_PACE_RE = re.compile(r"(\d+)% 느림")
NO_RUN_TEXT = "도는 게이트가 없어 재지 않는다"
NO_LOAD_TEXT = "부하 값 없음"


# ── 장비 이름 ────────────────────────────────────────────────────────────────

def _role_names():
    import dash_model   # 지연 import — 대시보드 모델은 화면 모듈을 끌고 온다
    names = {role: name for _, role, name in dash_model.MACHINES}
    try:
        names.update(config.dash_machine_names() or {})
    except Exception:   # noqa: BLE001 — 사이트 설정이 깨져도 기본 이름으로 그린다
        pass
    return names


def _long(short, role, names):
    """긴 이름 — 역할 이름에 짧은 이름이 이미 들어 있으면 그 이름(「lg타워」), 아니면 「짧은(역할 이름)」."""
    name = names.get(role) or ""
    if not short:
        return name
    if not name or short in name:
        return name or short
    return f"{short}({name})"


def hosts_of(key):
    """그 저장소 게이트 장비 이름 → short·long·fallback·laptop 사전(판단 16). 원격 게이트(등록 PC 보내기 `bin/pc-run`)가 있으면 그 첫
    장비, 아니면 이 머신. 같이 도는 노트북 레인이 있는 저장소는 laptop 에 노트북 긴 이름. 사이트 이름은
    `config.dash_machine_names()`(없으면 대시보드 기본 이름)에서 — 코드에 적지 않는다. 예외는 빈 이름들."""
    try:
        names = _role_names()
        spec = config.MERGE_REPOS.get(key) or {}
        local = statusline_merge.host_label(os.uname().nodename)
        if home := spec.get("home"):            # 집이 다른 PC 면 거기가 「이 머신」의 자리다(이슈 #20676)
            local, names = home, {**names, "local": ""}
        remote = statusline_merge.remote_host_names(key) if spec.get("remote") else []
        if remote:
            short = remote[0]
            out = {"short": short, "long": _long(short, "remote", names),
                   "fallback": f"원격이 안 되면 {local} 로컬 한 번"}
        else:
            out = {"short": local, "long": _long(local, "local", names), "fallback": ""}
        lanes = gate_stages.DEFAULT_LANES.get(gate_stages.profile_of(spec.get("gate")), ())
        out["laptop"] = _long(statusline_merge.LAPTOP_HOST, "laptop", names) if _LAPTOP_LANE in lanes else ""
        return out
    except Exception:   # noqa: BLE001 — 장비 이름 하나가 화면을 죽이면 안 된다
        return dict(_EMPTY_HOSTS)


# ── 읽기·셈 ─────────────────────────────────────────────────────────────────

def _p(stamp):
    try:
        return _dt.datetime.fromisoformat(str(stamp)[:19]) if stamp else None
    except ValueError:
        return None


def overlaps(bar, runs, running_since, now):
    """막대(최근 머지 하나의 집음~끝)가 배치 게이트 회차 창과 겹치나(§9-7). 회차 끝이 빈 값이면 그 회차가 도는 회차
    (`running_since` 와 시작이 같다)일 때만 지금까지로 본다. 경계가 닿기만 하면 안 겹침. 못 읽는 시각은 안 겹침."""
    a0, a1 = _p((bar or {}).get("start")), _p((bar or {}).get("end"))
    if a0 is None or a1 is None:
        return False
    for r in runs or ():
        b0 = _p(r.get("start"))
        if r.get("finish"):
            b1 = _p(r["finish"])
        else:
            b1 = now if running_since and r.get("start") == running_since else None
        if b0 is not None and b1 is not None and a0 < b1 and b0 < a1:
            return True
    return False


def read_load():
    """상태 줄 캐시(부하) — `merge_queue._page_parts` 만 한 번 부른다(4초 조각 길 밖). 못 읽으면 None."""
    try:
        return statusline_merge.read_cache()
    except Exception:   # noqa: BLE001
        return None


def load_line(load, band, now):
    """그 띠(도는 요청)의 신선한 캐시 줄 또는 None — 캐시 `at` 이 `PREV_MAX_SEC` 안이고 같은 rid 일 때만(그릴 때 잰다)."""
    if not band or not isinstance(load, dict):
        return None
    try:
        if now.timestamp() - float(load.get("at") or 0) > statusline_merge.PREV_MAX_SEC:
            return None
        return next((ln for ln in load.get("running") or () if isinstance(ln, dict)
                     and str(ln.get("rid")) == str(band.get("rid"))), None)
    except (TypeError, ValueError):
        return None


def run_host(hosts, band, load, now):
    """도는 게이트 장비 짧은 이름 — 신선한 캐시 줄의 `host`, 아니면 그 줄 장비 짧은 이름."""
    line = load_line(load, band, now)
    return (line or {}).get("host") or (hosts or {}).get("short") or ""


# ── 그림 ────────────────────────────────────────────────────────────────────

def step(kind, title, value, detail_html):
    """단계 하나 — 아이콘 · 제목 · 값 · 아래 글. 아이콘 색 `k-*` 는 아이콘 칸에만 단다(글은 본문 색)."""
    ic = _STEP_ICON.get(kind, "")
    cls = f"mq-ic k-{kind}" if ic else "mq-ic"
    return (f'<li class="mq-step"><span class="{cls}">{ic}</span><div class="mq-step-b">'
            f'<p class="mq-step-h"><b>{ui.esc(title)}</b> <span class="num">{ui.esc(value)}</span></p>'
            f'{detail_html}</div></li>')


def _meta(text):
    return f'<p class="meta">{ui.esc(text)}</p>'


def _speed(band, pace):
    """게이트 빠르기 글 — 단계 빠르기 · 단계 보통 안 · 늦음 · 보통 안 · 보통 기록 없음 차례."""
    if pace:
        return pace
    cur = band.get("current") or {}
    if cur.get("normal_sec") and cur.get("elapsed_sec") is not None:
        return (f"{cur.get('name') or '게이트'} 보통 안({merge_band.dur(cur['elapsed_sec'])} / "
                f"{merge_band.dur(cur['normal_sec'])})")
    if band.get("late_sec"):
        return f"보통보다 {merge_band.dur(band['late_sec'])} 늦음"
    sec = (band.get("normal") or {}).get("sec")
    if sec is not None:
        return f"보통 안({merge_band.dur(band.get('elapsed_sec'))} / {merge_band.dur(sec)})"
    return "보통 기록 없음"


def machine_html(key, hosts, band, load, now, *, pace="", lost=""):
    """「장비」 단계(판단 14·16) — 값은 장비 긴 이름, 글은 게이트 빠르기와 1분 부하·게이트 몫(또는 왜 없는지)."""
    del key
    hosts = hosts or _EMPTY_HOSTS
    line = load_line(load, band, now)
    if line and line.get("host"):
        value = hosts.get("long") if line["host"] == hosts.get("short") else str(line["host"])
    else:
        value = ((hosts.get("long") or "") + (f" + {hosts['laptop']}" if hosts.get("laptop") else "")
                 + (f" · {hosts['fallback']}" if hosts.get("fallback") else ""))
    if not band:
        text = lost or NO_RUN_TEXT
    else:
        sp = _speed(band, pace)
        if line and line.get("load_pct") is not None:
            share = f"게이트 몫 {line['gate_pct']}%" if line.get("gate_pct") is not None else "게이트 몫 재는 중"
            text = f"게이트 빠르기 {sp} · 1분 부하 {line['load_pct']}% · {share}"
        else:
            text = f"게이트 빠르기 {sp} · {NO_LOAD_TEXT}"
    return step("", "장비", value or "", _meta(text))


def _stage_row(name, num, slow=""):
    tail = f' <span class="mq-slow">{ui.esc(slow)}</span>' if slow else ""
    return f'<li><span>{ui.esc(name)}</span><span class="num">{ui.esc(num)}{tail}</span></li>'


def _stages_html(spec, normal, band, pace):
    normal = normal or {}
    if band:
        m = _PACE_RE.search(pace or "")
        cur = (band.get("current") or {}).get("name")   # 빠르기는 도는 단계 하나 몫 — 같이 도는 레인에 안 붙인다
        rows = []
        for s in list(band.get("stages") or ()) + list(band.get("lanes") or ()):
            name = s["name"] + ("(같이)" if s.get("lane") else "") + (" — 도는 중" if s.get("state") == "run" else "")
            parts = []
            if s.get("state") == "run":
                parts.append(f"{merge_band.dur(s.get('elapsed_sec'))}째")
            elif s.get("took_sec") is not None and s.get("state") in ("done", "fail", "close"):
                parts.append(merge_band.dur(s["took_sec"]))
            if s.get("normal_sec") is not None:
                parts.append(f"보통 {merge_band.dur(s['normal_sec'])}")
            slow = (f"{m.group(1)}% 느림" if m and s.get("state") == "run" and not s.get("lane")
                    and s.get("name") == cur else "")
            rows.append(_stage_row(name, " / ".join(parts), slow))
        out = ('<ul class="mq-stl">' + "".join(rows) + "</ul>") if rows else ""
        return out + ("" if normal.get("stages") else _meta("단계 보통 기록 없음"))
    stages = normal.get("stages")
    if not stages:
        return _meta("단계 보통 기록 없음")
    lanes = gate_stages.DEFAULT_LANES.get(gate_stages.profile_of((spec or {}).get("gate")), ())
    return ('<ul class="mq-stl">' + "".join(
        _stage_row(name + ("(같이)" if name in lanes else ""), f"보통 {merge_band.dur(sec)}")
        for name, sec in stages.items()) + "</ul>")


def _bars_html(normal, lane_ans, now):
    recent = (normal or {}).get("recent") or []
    if not recent:
        return _meta("최근 머지 기록이 없다")
    gate = (lane_ans or {}).get("gate") or {}
    runs, rs = gate.get("runs") or [], gate.get("running_since")
    mx = max(float(x.get("sec") or 0) for x in recent) * 1.1 or 1.0
    bars, hit = [], []
    for x in recent:
        ov = overlaps(x, runs, rs, now)
        if ov:
            hit.append(int(x["id"]))
        st = str(x.get("start") or "")
        when = f"{st[5:10]} {st[11:16]}" if len(st) >= 16 else ""
        title = f"큐 {int(x['id'])} · {when} · {merge_band.dur(x.get('sec'))}" + (" · 배치 게이트와 겹침" if ov else "")
        bars.append(f'<i class="{"ov" if ov else ""}" style="height:{float(x.get("sec") or 0) / mx * 100:.1f}%" '
                    f'title="{ui.esc(title)}"></i>')
    sec = (normal or {}).get("sec")
    line = (f'<span class="mq-bars-n" style="bottom:{min(100.0, float(sec) / mx * 100):.1f}%">'
            f'<b>보통 {merge_band.dur(sec)}</b></span>') if sec is not None else ""
    out = (_meta(f"최근 머지 {len(recent)}번의 집은 때부터 끝까지 걸린 시간(위 끝 {merge_band.dur(mx)})")
           + f'<div class="mq-bars" role="img" aria-label="최근 게이트 {len(recent)}번 시간 막대">'
           + "".join(bars) + line + "</div>")
    if hit:
        out += _meta("주황 막대는 배치 게이트와 겹친 게이트다: " + ", ".join(f"큐 {i}" for i in hit) + ".")
    return out


def gate_html(key, spec, normal, band, hosts, lane_ans, now, *, normal_text="", pace=""):
    """「머지 게이트」 단계(판단 14·15) — 도구·장비·저장소 시한, 단계와 보통, 최근 머지 막대와 배치 게이트 겹침.
    `normal_text`·`pace` 는 부르는 쪽이 `merge_rows` 로 고른 글이다(이 모듈은 `merge_rows` 를 import 하지 않는다)."""
    value = f"{merge_band.dur(band.get('elapsed_sec'))}째 / {normal_text}" if band else normal_text
    tool = str(((spec or {}).get("gate") or ["?"])[0])
    quick = (spec or {}).get("quick")
    limits = ([f"{merge_worker.QUICK_WHAT} 시한 {merge_band.dur(quick['timeout'])}",
               f"전체 시험 시한 {merge_band.dur(merge_worker.gate_timeout(spec))}"] if quick
              else [f"시한 {merge_band.dur(merge_worker.repo_gate_budget(key))}"])
    bits = [tool] + ([hosts["long"]] if (hosts or {}).get("long") else []) + limits
    return step("run" if band else "", "머지 게이트", value,
                _meta(" · ".join(bits)) + _stages_html(spec, normal, band, pace) + _bars_html(normal, lane_ans, now))


def _same_run(last, r):
    """`gate.last` 가 그 회차(`runs[-1]`)와 같은 회차인가 — 시작 시각 분까지."""
    return bool(last and r and str(last.get("start") or "")[:16] == str(r.get("start") or "")[:16])


def _holders_html(wait):
    """「지금 lg 를 쓰는 실행: #20621, …」 — 이슈 없는 실행은 저장소와 종류로 적는다. PC 이름이 없거나 도는 실행이 없으면 빈 글."""
    seen = []
    for r in wait.get("holders") or ():
        n = r.get("issue_id")
        one = (f'<a href="{ui.base()}/issues/{int(n)}">#{int(n)}</a>' if n
               else ui.esc(f'{r.get("repo") or ""} {r.get("kind") or ""}'.strip()))
        if one not in seen:
            seen.append(one)
    import repo_state       # 함수 안 — 조사 도우미만 쓴다
    return f'<p class="meta">지금 {ui.esc(repo_state.josa(wait["pc"], "을", "를"))} 쓰는 실행: {", ".join(seen)}</p>' if seen else ""


def batch_html(lane_ans, now, wait=None, said=""):
    """「<배치 게이트> — push 전 시험」 단계(판단 14, §9-6) — 마지막 회차 판정·레인·겹침 메모·최근 8회·다음 시각.
    `merge.lane` 답에 `gate` 가 없는 저장소는 빈 글. `wait` 는 그 게이트가 기다리는 PC 자리(`pcwait.batch_of`, 이슈 #20631) — 있으면
    `running_since` 가 비어도(push 회차가 띄운 게이트) 도는 중이다. `said` 는 시험 줄의 글(`linewords.gate_cell`, 줄 표 배치 칸과 같다)."""
    gate = (lane_ans or {}).get("gate")
    if not gate:
        return ""
    runs = gate.get("runs") or []
    last = gate.get("last") or None
    r = runs[-1] if runs else None
    if said:
        kind, value = "" if said == linewords.UNREAD else "run", said
    elif wait:
        kind, value = "run", pcwait.doing(wait)
    elif gate.get("running_since"):
        kind, value = "run", f"{codestage.when_long(gate['running_since'], now)}부터 도는 중"
    elif r is None:
        kind, value = "", "회차 없음"
    else:
        at = codestage.when_long(r.get("start"), now)
        if r.get("ok") is True:
            kind, value = "ok", f"{at} 통과"
            if _same_run(last, r) and last.get("sec") is not None:
                value += f" · {merge_band.dur(last['sec'])}"
        elif r.get("ok") is False:
            failed = ", ".join(r.get("failed_lanes") or ())
            kind, value = "fail", f"{at} 실패" + (f" — {failed}" if failed else "")
        else:
            kind, value = "", f"{at} 판정 못 함"
    nxt = codestage.when_long(gate.get("next"), now)
    body = _holders_html(wait) if wait else ""
    body += _meta(f"다음 {nxt}" if nxt else "다음 회차 없음 — 잡이나 스케줄이 꺼졌다")
    # 레인 목록·겹침 메모는 `gate.last` 가 마지막 회차(`runs[-1]`)와 같은 회차일 때만 — 다른 회차(건너뜀 등)의 레인을 붙이지 않는다
    lanes = sorted((last or {}).get("lanes") or (), key=lambda x: -(x.get("sec") or -1)) if _same_run(last, r) else []
    if lanes:
        body += '<ul class="mq-stl">' + "".join(_stage_row(
            ln["key"] + ("(참고)" if ln.get("ref") else "")
            + (" — 머지 게이트와 겹쳐 머지 락을 못 잡음" if ln.get("lock") else "")
            + (" — 머지 워커와 같은 때 돎" if ln.get("neighbor") else ""),
            merge_band.dur(ln["sec"]) if ln.get("sec") is not None else "") for ln in lanes) + "</ul>"
    strip = []
    for x in runs[-8:]:
        if x.get("ok") is True:
            cls, ic, word = "k-ok", ui.icon("check_circle"), "통과"
        elif x.get("ok") is False:
            cls, ic, word = "k-fail", ui.icon("warning"), "실패"
        else:
            cls, ic, word = "k-queue", ui.icon("remove"), "판정 못 함"
        st = str(x.get("start") or "")
        strip.append(f'<span class="mq-run"><span class="{cls}">{ic}</span>'
                     f'<span class="num">{ui.esc(f"{st[5:10]} {st[11:16]}")}</span> {word}</span>')
    if strip:
        body += '<div class="mq-runs">' + "".join(strip) + "</div>"
    return step(kind, f"{gate.get('name') or '배치 게이트'} — push 전 시험", value, body)


def out_html(key, push_how, pending, push_next, hooks, now, pending_err=""):
    """「push」(배치 push 저장소 — 다음 push 시각) 또는 「머지 뒤」(직접 push 저장소 — 머지 뒤 훅 마지막 실행) 단계.
    push 대기를 못 셌으면 줄 칸과 같이 오류면 「확인 못 함」, 아니면 「세는 중」."""
    del key
    if push_how == "batch":
        if pending is not None:
            line = f"push 대기 {pending}"
        else:
            line = "push 대기 확인 못 함" if pending_err else "push 대기 세는 중"
        return step("queue" if push_next else "", "push",
                    f"다음 {codestage.when_long(push_next, now)}" if push_next else "스케줄 없음", _meta(line))
    if not hooks:
        return ""
    rows = []
    for h in hooks:
        if not h.get("at"):
            num = "아직 안 돎"
        else:
            word = {True: "통과", False: "실패"}.get(h.get("ok"), "돎")
            num = f"{codestage.when_long(h['at'], now)} {word}"
        rows.append(_stage_row(h.get("name") or "", num))
    return step("", "머지 뒤", "push 머지마다 자동" if push_how == "direct" else "머지마다 자동",
                '<ul class="mq-stl">' + "".join(rows) + "</ul>")


def steps_html(key, spec, *, normal, band, hosts, lane_ans, pending, push_next, hooks, load, now, pace="",
               normal_text="", push_how="", pending_err="", batch_wait=None,
               batch_said="", lost=""):
    """줄 판 단계 목록 — 장비 · 머지 게이트 · 배치 게이트 · push/머지 뒤. `lost` 는 그 장비가 안 닿는 까닭이다(이슈 #20676)."""
    return ('<ol class="mq-steps">' + machine_html(key, hosts, band, load, now, pace=pace, lost=lost)
            + gate_html(key, spec, normal, band, hosts, lane_ans, now, normal_text=normal_text, pace=pace)
            + batch_html(lane_ans, now, batch_wait, batch_said) + out_html(key, push_how, pending, push_next, hooks, now, pending_err) + "</ol>")


def before_html(label, *, halted, band, host, pace, merged_id, base="", in_base=None, tail=False):
    """실패 시트 「다시 돌리기 전에」 단계(시안 `sheetFail`) — 줄 정지 · 그 줄 도는 게이트 빠르기 · 다시 돌리면 빈 머지 커밋이 생기나.

    끝 토막은 같은 브랜치의 머지 기록과 `merge_queue.branch_in_base` 가 잰 값(`in_base`)을 함께 본다(이슈 #20754). 「걱정 없음」은
    안 들었다고 잰 때만 말한다. `tail` 은 등록한 커밋은 들었고 그 뒤에 붙은 커밋만 남은 때다."""
    parts = []
    if halted:
        hm = band.get("expect_end_hm") if band and not band.get("late_sec") else ""
        parts.append(f"{label} 줄은 지금 정지 — 재시도해도 정지가 풀린 뒤{f'({hm}쯤)' if hm else ''} 차례에 든다")
    if band:
        speed = pace or (f"보통보다 {merge_band.dur(band['late_sec'])} 늦음" if band.get("late_sec") else "보통 빠르기")
        parts.append(f"{host or '이 줄 장비'} 에서 큐 {int(band['rid'])} 가 도는 중 — {speed}")
    base = base or "기준 브랜치"
    if merged_id:
        parts.append(f"같은 브랜치의 머지 기록 있음(큐 {merged_id}) — 빈 머지 커밋 걱정")
    elif tail:
        parts.append(f"등록한 커밋은 이미 {base} 에 있다 — 재시도하면 그 뒤에 붙은 커밋만 들어간다")
    elif in_base:
        parts.append(f"브랜치의 내용이 이미 {base} 에 있다 — 빈 머지 커밋 걱정")
    elif in_base is None:
        parts.append(f"{base} 에 이미 들었는지 못 쟀다 — 들었다면 빈 머지 커밋이 생긴다")
    else:
        parts.append("같은 브랜치의 머지 기록 없음 — 빈 머지 커밋 걱정 없음")
    return step("", "다시 돌리기 전에", "", _meta(" · ".join(parts)))
