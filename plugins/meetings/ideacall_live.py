"""아이디어 통화의 쪽(`/thoughts/call`, 이슈 #20896) — 걸기 전, 거는 중, 통화 중, 끝낸 뒤 10초가 한 문서다. 화면 판단과 글은
`specs/2027-01-01-idea-call-20896-mockups/decisions.md` 의 판단 15·16·22 와 3.2·3.3·4.1·4.3·4.5·5.1·5.2·5.5절이다.

여기는 안 바뀌는 글(읽을 계정, 처음 한 번 안내, 이름)과 뼈대만 그린다. 통화를 쥔 것은 맨 위 문서의 `wdCall`(web/call.js)이고 상태를 그리는 것은
`web/ideacall.js` 다. 통화가 끝나 남긴 자리를 알면 그 스크립트가 주소를 `/thoughts/call/<rid>` 로 바꾸고 `ideacall_page` 의 조각을 받아 이 몸통을
간다 — 그래서 그 쪽의 꼴(`thoughts.css`·`ideacall.css`)을 함께 싣고, 스크립트(`thoughts.js`)는 조각이 선 뒤에 돌게 글로 실어 둔다.

남긴 글로 거는 통화(판 2)는 `?from=<번호>` 로 온다. 그 글은 제공자 `idea_call` 의 `seed` 에 물어 걸기 전에 먼저 보인다 — 통화가 이어진 뒤에는 관제소가 준 `seed` 가 그 자리를 잇는다."""
import re
import sqlite3

import auth
import calllog
import defaults
import ideacall_page
import meetings
import plugin_registry
import repo_state
import thoughts_page
import thoughts_work
import tidy
import tracker
import ui

PATH = "/thoughts/call"
CSS = meetings._web("ideacall_live.css")
JS = meetings._web("ideacall.js")
KEYS = (("Alt", "M", "음소거"), ("Alt", "Enter", "의견 묻기"), ("Esc", "대답 멈춤"), ("Alt", "Shift", "C", "끝내기"))
FROM_RE = re.compile(r"[\w.-]{1,160}", re.A)      # 녹음과 통화의 번호, 정리한 글의 uid — 무엇인지는 `seed` 가 가린다
HEAD = 200                                       # 그 글의 앞 — 화면에는 세 줄만 선다


def _from(ref):
    """남긴 글 하나로 거는가 → 쪽에 싣는 칸. 그 글로 걸 수 없으면 `from-why` 가 까닭이다. `seed` 가 없는 관제소에서는 번호만 싣는다 — 못 걸 것이면 걸 때 안다."""
    if not FROM_RE.fullmatch(ref):
        return {}
    got, ask = {}, plugin_registry.provider_method("idea_call", "seed")
    try:
        got = ask(ref) or {} if ask else {}
    except (OSError, sqlite3.Error, ValueError):       # 잠긴 기록 때문에 통화까지 못 걸게 하지 않는다
        pass
    if got.get("why"):
        return {"from": ref, "from-why": got["why"]}
    return {"from": ref, "from-kind": got.get("kind") or "", "from-line": got.get("line") or "", "from-text": " ".join(str(got.get("text") or "")[:2 * HEAD].split())[:HEAD]}


def _sets():
    """건 사람의 설정 — 통화 담당의 이름, 끼어들기, 못 들었을 때의 소리, 「똑」, 끝내면. 못 읽은 값은 공장값이다."""
    keys = ("call.name", "call.barge", "call.miss", "idea.cue", "idea.end")
    got = {k: defaults.spec(k).default for k in keys}
    try:
        conn = tracker.connect()
        try:
            got.update({k: defaults.get(conn, k, auth.acting_user()) for k in keys})
        finally:
            conn.close()
    except (sqlite3.Error, OSError):
        pass
    return {**got, "call.name": calllog.clean_name(got["call.name"])}


def _after(reader, keep):
    """`(머리의 둘째 줄, 걸기 전의 계정 줄)` — 끝나면 누가 정리하나(5.1·5.2절)."""
    swap = f' <a href="{ui.addr("/infra/claude")}">계정 바꾸기</a>'
    if keep:
        return "끝나면 정리하지 않고 남긴다", "<span>끝나면 정리하지 않고 남긴다</span>"
    if reader["kind"] == "none":
        said = "끝나면 남기기만 한다 · 읽을 계정을 모른다"
        return said, f"<span>{said}</span>{swap}"
    what, name = "모델" if reader["kind"] == "model" else "계정", reader["name"]
    return f"끝나면 {name} {what}이 정리한다", f"<span>끝나면 <b>{ui.esc(name)}</b> {what}이 읽고 정리한다</span>" + ("" if what == "모델" else swap)


def after():
    """끝나면 누가 정리하나 한 줄 — 목록의 거는 단추의 툴팁이 쓴다."""
    return _after(tidy.reader(), _sets()["idea.end"] == "keep")[0]


def _pre(line, cue, keep):
    """걸기 전 — 이 기기에서 처음이면 다섯 줄이 함께 선다. 어느 쪽인지는 기기가 안다(`localStorage` `idea:crule`)."""
    rules = ["떠오르는 대로 말하면 된다. 말이 끊겨도 기다린다"]
    if cue != "off":
        rules.append("조용할 때 나는 「똑」은 듣고 있다는 소리다")
    rules += ["대답이 듣고 싶으면 「네 생각은?」이라고 말하거나 「의견 묻기」를 누른다",
              "끝내면 오간 말을 「아이디어」에 남긴다. 소리는 남기지 않는다" if keep else "끝내면 글로 정리해 「아이디어」에 남긴다. 소리는 남기지 않는다"]
    items = "".join(f"<li>{r}</li>" for r in rules) + '<li class="ic-ph">화면이 켜져 있는 동안만 이어진다</li>'
    return ('<div class="ic-pre" data-cp-pre hidden><div class="ic-from" data-cp-from hidden></div><h2 data-cp-first>아이디어 통화 — 처음 한 번</h2>'
            f'<ul data-cp-first>{items}</ul><h2 data-cp-again>떠오른 생각을 말로 나눈다</h2>'
            f'<p class="ic-who">{ui.icon("person")}{line}</p>'
            f'<button type="button" class="btn ic-dial" data-cp="dial">{ui.icon("call")}<span>걸기</span></button></div>')


def _dock(name):
    keys = " · ".join(" ".join(f"<kbd>{k}</kbd>" for k in ks) + f" {what}" for *ks, what in KEYS)
    return (f'<div class="ic-dock" data-cp-dock role="group" aria-label="아이디어 통화{" · " + ui.esc(name) if name else ""}" tabindex="-1" hidden>'
            '<div class="ic-st" data-c=""><i class="ic-lv"></i><span class="ic-ic"></span><div class="ic-g"><b></b><span></span></div><time></time></div>'
            f'<button type="button" class="ic-rd" data-cp="mute" aria-label="음소거" aria-pressed="false">{ui.icon("mic")}</button>'
            '<button type="button" class="ic-mid" data-cp="mid">의견 묻기</button>'
            f'<button type="button" class="ic-end" data-cp="end">{ui.icon("call_end")}<span>끝내기</span></button><p class="ic-keys">{keys}</p></div>')


def _shelf():
    """찾은 것 한 줄(판단 15) — 펼 것이 있으면 단추이고, 찾는 중이거나 못 찾은 때는 글이다. 글은 스크립트가 적는다."""
    inner = f'{ui.icon("search")}<span class="ic-sg"><b></b><span></span></span>'
    return (f'<div class="ic-shelf" data-cp-note hidden>{inner}</div>'
            f'<button type="button" class="ic-shelf" data-cp="found" aria-expanded="false" aria-controls="ic-hits" hidden>{inner}{ui.icon("expand_less")}</button>')


HITS = ('<section class="ic-hits" id="ic-hits" data-cp-hits aria-label="찾은 것" hidden><header data-cp-grab><i class="ic-gb"></i><h2></h2>'
        '<button type="button" class="ic-x" data-cp="nofound">닫기</button></header><div class="ic-hl"></div></section>')


def _none():
    """통화 도구를 안 깐 관제소 — 주소로 왔을 때만 본다."""
    return (f'<div class="ic-low"><div class="ic-pan" role="status"><div class="ic-pg">{ui.icon("info")}<div><b>이 관제소에는 통화 도구가 없다</b>'
            '<span>떠오른 것은 음성메모로 남길 수 있다</span></div></div>'
            f'<div class="ic-bt"><a class="btn" href="{ui.addr(thoughts_page.PATH)}">아이디어로</a></div></div></div>')


def page(path, q, token=""):
    """GET /thoughts/call. `?go=1` 이면 서자마자 걸고 `?from=` 은 그 글로 건다 — 스크립트가 둘 다 주소에서 바로 뗀다."""
    sets, reader, on = _sets(), tidy.reader(), ui.call_on()
    keep, name = sets["idea.end"] == "keep", sets["call.name"]
    sub, line = _after(reader, keep)
    keep = keep or reader["kind"] == "none"         # 읽을 계정을 모르면 남기기만 한다
    reads = thoughts_work.reads(reader["name"], reader["kind"]) if reader["kind"] != "none" else ""
    data = {"token": token, "soon": f"{repo_state.josa(name, '이', '가')} 곧 대답한다" if name else "곧 대답한다", "name": name or "통화 답",
            "barge": sets["call.barge"], "miss": sets["call.miss"], "cue": sets["idea.cue"], "end": "keep" if keep else sets["idea.end"], "sub": sub,
            "reads": f"{reads}이 읽는다 · " if reads else "", **_from((q.get("from") or [""])[0])}
    attrs = "".join(f' data-{k}="{ui.esc(v)}"' for k, v in data.items())
    head = (f'<header class="ic-hd"><a class="ic-bk" href="{ui.addr(thoughts_page.PATH)}" data-cp="back" aria-label="뒤로" title="뒤로">{ui.icon("chevron_left")}</a>'
            f'<div><h2>{ideacall_page.TITLE}</h2><p data-cp-sub hidden></p></div></header>')
    body = (_pre(line, sets["idea.cue"], keep) + '<div class="ic-cols" data-cp-cols hidden><div class="ic-flow" data-cp-flow tabindex="0" role="log" aria-live="off" aria-label="오간 말" hidden></div>'
            f'{HITS}<div class="ic-low">{_shelf()}{_dock(name)}<div class="ic-pan" data-cp-pan hidden></div><span class="ic-vh" role="status"></span>'
            '<span class="ic-vh" data-cp-heard role="status"></span></div></div>') if on else _none()
    style, late = thoughts_page.assets()
    up = f'<a class="ca-back" href="{ui.addr(thoughts_page.PATH)}" aria-label="뒤로 — {thoughts_page.TITLE}" hidden>{ui.icon("chevron_left")}{thoughts_page.TITLE}</a>'
    # 끝난 쪽의 스크립트는 `#th` 가 선 뒤에 돌아야 한다 — 틀 안의 것은 안 돌고, `ideacall.js` 가 옮겨 심을 때 돈다
    later = f"<template data-cp-late>{late}</template><script>{JS}</script>" if on else ""
    return 200, ui.page(ideacall_page.TITLE, f'{style}<style>{ideacall_page.CSS}{CSS}</style>{up}<div class="ic" id="ic"{attrs}>{head}{body}</div>{later}',
                        active=thoughts_page.PATH, back=(thoughts_page.PATH, thoughts_page.TITLE)), None
