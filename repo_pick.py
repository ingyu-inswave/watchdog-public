"""repo_pick — 이슈의 세션이 어느 저장소 폴더에서 뜨나를 보이고 고르는 공용 부품(이슈 #20028 판 2).

이슈 상세, 기술지원 시작, 인박스, 맡길 거리가 같이 쓰고, 그 화면들을 import 하지 않는다. 무엇이 되는지는 `repo_state.judge_all` 이
내고(쪽마다 한 번 재어 `judged` 로 넘긴다) 저장은 `repos.pick` 이 한다. 여기서는 그 값을 이슈 하나에 맞춰 풀어 글로 옮긴다.

- 값: `resolve`(목록 화면의 행마다 쓰는 가벼운 것)와 `state`(이슈 하나 — 산 세션, 기술지원, 팀까지). `blocked`·`launch_line` 은 둘 다 받는다.
- 글과 그림: `blocked`(못 띄우는 까닭), `origin_text`(출처와 팀), `launch_line`(띄우기 줄), `options`(라디오 목록), `fold`(띄우기 줄과 그
  아래 펴지는 목록), `form`(이슈의 고르기 폼)
- 길: `POST /issues/<N>/repo` 의 몸통 `handle_post`. 다른 화면이 바꾸고 이슈로 보낸 길(`?repoed=<앞 키>&repoed_kind=open|launched`)의
  알림은 `moved_note` 가 낸다

스타일은 `ui.REPOPICK_CSS`, 스크립트는 `ui.REPOPICK_JS` 다. 결정 번호와 글은 `specs/2026-12-07-repos-screen-mockups/decisions.md` 와
그 아래 `pan2/decisions.md` 가 정본이다.
"""
import os
import re
import sqlite3

import repo_state
import repos
import teamrange
import tracker
import ui

FIELD_TAG = "기술지원"                              # `fieldstart.FIELD_TAG` 와 같은 값(그물 `tests/test_repo_pick.py`)
WHERE_ISSUE = "이슈 화면에서 골랐다"                  # `[저장소]` 로그의 꼬리 — 어디서 바꿨나
WHERE_FIELD = "기술지원 시작에서 골랐다"
WHERE_UNDO = "되돌렸다"
# 작업 가능이 아닌 판정(`repo_state.judge` 의 `state`) → 아이콘, 색. 저장소 화면(`repos_page.STATE`)과 같은 뜻이다.
MARK = {"wait": ("schedule", "rk-c-off"), "fix": ("priority_high", "rk-c-warn"), "nolaunch": ("warning", "rk-c-bad"),
        "off": ("pause_circle", "rk-c-off")}
LIVE_UNREAD = "지금 세션 폴더를 못 읽었다"
CHANGED = "바꿨다. 새로 띄우는 세션부터다"
_SOURCE = {"project": "프로젝트 기본", "self": "화면 보내기 기본", "default": "전체 기본"}
_PATH_RE = re.compile(r"/issues/([0-9]{1,9})/repo")


# ── 값 ───────────────────────────────────────────────────────────────

def resolve(conn, row, judged):
    """이 이슈가 지금 어느 저장소로 풀리나. `row` 는 이슈 행이고 `id`(아직 이슈가 아니면 None)와 `tags` 만 본다. 돌려주는 사전:

    - `iid`, `key` 풀린 키(저장소가 하나도 없으면 빈 글), `repo` 그 판정(등록되지 않은 키면 None)
    - `picked` 이슈에서 고른 키(안 골랐으면 빈 글), `source` 는 `issue`·`project`·`self`(화면 보내기로 온 관제소 요청)·`default`
    - `base` 안 고르면 풀리는 `{"key", "repo", "source"}`"""
    by = {j["key"]: j for j in judged}
    picked = repos.tag_repo(row["tags"])
    key, source = repos.unpicked_key(conn, row["id"])
    base = {"key": key, "repo": by.get(key), "source": source}
    return {"iid": row["id"], "picked": picked, "base": base,
            **({"key": picked, "repo": by.get(picked), "source": "issue"} if picked else base)}


def state(conn, row, judged, live=None):
    """`resolve` 에 이슈 하나를 볼 때만 쓰는 것을 더한다. `row` 는 `tracker.get` 의 행, `live` 는 `sessguard.live_bound` 의 값이다.

    - `live` 산 세션 `{"bg", "repo", "path"}` — `repo` 는 세션이 도는 폴더의 저장소(어느 것도 아니면 None), `path` 는 보일 경로
      (못 읽었으면 빈 글). 산 세션이 없으면 None
    - `field` 기술지원 시작이 정한 값인가
    - `team_issue` 팀 번호 이슈인가(바꾼 값이 팀 서버로 간다), `loses_team` 개인 저장소로 바꾸면 「팀으로 올리기」가 사라지나
    - `tails` 고르기 목록의 팀 꼬리(`team_tails`)"""
    iid, st, last = row["id"], resolve(conn, row, judged), repos.last_pick(conn, row["id"])
    return {**st, "live": _live(live[0], judged) if live else None,
            "field": bool(st["picked"]) and FIELD_TAG in (row["tags"] or "").split(",")
            and (not last or last.endswith(f" — {WHERE_FIELD}")),
            "team_issue": teamrange.is_team_id(conn, "issue", iid), "loses_team": _loses_team(conn, row),
            "tails": team_tails(conn, judged, iid)}


def repo_at(cwd, judged):
    """`cwd` 나 그 조상에 묶인 저장소의 판정 — 여럿이면 경로가 가장 긴 것, 없으면 None(결정 66)."""
    at, size, best = os.path.realpath(cwd) if cwd else "", 0, None
    for j in judged:
        root = os.path.realpath(os.path.expanduser(j["path"])) if j["path"] else ""
        if root and len(root) > size and (at + "/").startswith(root.rstrip("/") + "/"):
            size, best = len(root), j
    return best


def _live(s, judged):
    j = repo_at(s["cwd"], judged)
    return {"bg": s["bg"], "repo": j, "path": j["path"] if j else repo_state._short(s["cwd"], os.path.expanduser("~"))}


# ── 팀(결정 30·65, 8.9절) ─────────────────────────────────────────────

def team_tails(conn, judged, iid=None):
    """고르기 목록의 팀 꼬리 `{키: 글}` — 없는 키는 꼬리가 없다. `iid` 가 없으면 새로 만드는 자리(기술지원 시작, 인박스)다.
    합류하지 않은 콘솔은 빈 사전이다."""
    ts = tracker._teamsync(conn)
    if ts is None:
        return {}
    if iid is None:
        return {j["key"]: "팀 이슈로 만든다" for j in judged if ts.judge(conn, repos.REPO_TAG_PREFIX + j["key"], (), None)}
    out = {j["key"]: "팀 저장소" + (" · 머지하려면 팀으로 올린다" if ts.merge_refusal(conn, iid, j["key"]) else "")
           for j in judged if j["team"]}
    if teamrange.is_team_id(conn, "issue", iid):
        out.update({j["key"]: "다른 팀원 콘솔에는 없다" for j in judged if not j["team"]})
    return out


def _loses_team(conn, row):
    """「팀으로 올리기」가 서 있고 팀 조건이 저장소 태그뿐인가 — 팀 프로젝트나 팀 번호 부모가 있으면 바꿔도 안 사라진다."""
    ts = tracker._teamsync(conn)
    if ts is None:
        return False
    import teampromote  # 합류했을 때만
    pids = [r[0] for r in conn.execute("SELECT project_id FROM issue_project WHERE issue_id=?", (row["id"],))]
    return teampromote.offer(conn, row["id"]) and not ts.judge(conn, "", pids, row["parent_id"], kind=row["kind"])


# ── 글 ───────────────────────────────────────────────────────────────

def _at(name):
    return repo_state.josa(name, "에서", "에서")


def _why(key, j):
    """`(낱말, 꼬리)` — 세션을 못 띄우면 까닭, 뜨면 판정이 앞세운 손볼 것."""
    if j is None:
        return repo_state.NO_LAUNCH, repos.UNKNOWN if key else repos.NO_DEFAULT
    if j["state"] == "nolaunch":
        return j["word"], j["caps"]["session"]["text"]
    return j["word"], j["tail"] + (f" 외 {j['more']}" if j["more"] else "")


def blocked(st):
    """이 이슈의 세션을 못 띄우는 까닭 한 줄(「세션 못 띄움 · 폴더 신뢰가 없다」) — 띄울 수 있으면 빈 글."""
    return "" if st["repo"] and st["repo"]["can_launch"] else " · ".join(_why(st["key"], st["repo"]))


def origin_text(st):
    """고르기 목록 위의 글 — 지금 값이 어디서 왔고, 바꾸면 팀 쪽에 무엇이 가나(결정 64·65). `st` 는 `state` 의 값."""
    j, head = st["repo"], _SOURCE.get(st["source"], "")
    if st["picked"]:
        out = (f"등록되지 않은 저장소({st['key']})로 정해져 있다." if j is None
               else "기술지원을 시작할 때 정해졌다." if st["field"] else "이 이슈에서 고른 값이다.")
    elif j is None:
        out = f"고른 적이 없고 {head} 저장소({st['key']})는 등록되지 않았다." if st["key"] else f"고른 적이 없고 {repos.NO_DEFAULT}."
    elif j["can_launch"]:
        out = f"고른 적이 없어 {head} {_at(j['name'])} 뜬다."
    else:
        out = f"고른 적이 없어 {head} {repo_state.josa(j['name'], '으로', '로')} 정해져 있다."
    if st["team_issue"]:
        return out + " 팀 이슈라 바꾼 값이 팀 서버로도 간다. 개인 저장소를 골라도 팀 이슈로 남는다."
    if st["loses_team"]:
        return out + " 개인 저장소로 바꾸면 이 이슈의 「팀으로 올리기」가 사라진다. 팀 서버로 가는 것은 없다."
    return out


def _none_text(base):
    """「안 고름」의 둘째 줄 — 고르지 않으면 어디서 뜨나."""
    j, head = base["repo"], _SOURCE[base["source"]]
    if j and j["can_launch"]:
        return f"{head} {_at(j['name'])} 뜬다"
    if not base["key"]:
        return repos.NO_DEFAULT
    return " · ".join((f"{head} {j['name'] if j else base['key']}", *_why(base["key"], j)))


def live_text(live):
    """산 세션이 있을 때 시트 맨 위의 글(결정 27) — `live` 는 `state` 의 그 값."""
    return ((f"{live['path']} 에서 계속 돈다." if live["path"] else LIVE_UNREAD + ".")
            + " 바꾸면 새로 띄우는 세션부터 새 폴더에서 돈다. 앞 세션이 만든 파일은 옛 폴더에 남는다.")


# ── 그림 ─────────────────────────────────────────────────────────────

def _state_html(key, j):
    word, tail = _why(key, j)
    return f'<b class="{MARK[j["state"] if j else "nolaunch"][1]}">{ui.esc(word)}</b> · {ui.esc(tail)}'


def value(st):
    """칩과 설정 칸의 값 — 「관제소」, 안 골랐으면 「안 고름 · <이름>」, 못 띄우면 뒤에 「못 띄움」(결정 24·64)."""
    name = st["repo"]["name"] if st["repo"] else st["key"]
    return (("" if st["picked"] else "안 고름 · " if name else "안 고름") + (f"<b>{ui.esc(name)}</b>" if name else "")
            + (' <b class="danger" style="white-space:nowrap">못 띄움</b>' if blocked(st) else ""))


def state_note(st):
    """작업 가능이 아닐 때의 상태 한 줄 — 작업 가능이면 빈 글."""
    j = st["repo"]
    if j and j["state"] == "ok":
        return ""
    icon, cls = MARK[j["state"] if j else "nolaunch"]
    return f'<span class="rk-tail rk-st"><span class="{cls}">{ui.icon(icon)}</span><span>{_state_html(st["key"], j)}</span></span>'


def live_lines(st, *, rest, change=""):
    """산 세션이 있는 이슈의 띄우기 줄(결정 27·66) — 「지금 세션」의 폴더, 다음에 띄울 저장소가 다르거나 못 띄우면 「다음 세션」.
    `rest` 는 그 세션이 쉬어 지금 새로 띄울 수 있나, `change` 는 못 띄울 때만 서는 「바꾸기」."""
    live, j, stop = st["live"], st["repo"], blocked(st)

    def row(label, name, path):
        return (f"<dt>{label}</dt><dd>" + (f"<b>{ui.esc(name)}</b> " if name else "")
                + (f'<span class="rk-tail">{ui.esc(path)}</span>' if path else "") + "</dd>")
    moved = bool(live["path"]) and (live["repo"] or {}).get("key") != st["key"]
    rows = row("지금 세션", live["repo"]["name"] if live["repo"] else "", live["path"]) if live["path"] else ""
    if moved or stop or not live["path"]:
        rows += row("다음 세션", j["name"] if j else st["key"] or "뜰 저장소가 없다", j["path"] if j else "")
    out = ("" if live["path"] else f'<p class="rk-tail">{LIVE_UNREAD}</p>') + f"<dl>{rows}</dl>"
    if moved or stop:
        out += state_note(st)
    if moved:
        out += ('<p class="rk-tail">지금 세션에 글을 보내면 옛 폴더에서 이어 간다.' + ("" if stop else
                " 새 폴더에서 일하게 하려면 " + ("" if rest else "이 세션이 쉴 때 ") + "「옵션 바꿔 띄우기」로 새로 띄운다.") + "</p>")
    return f'<div class="rk-live">{out}{change if stop else ""}</div>'


def launch_line(st, change=""):
    """띄우기 줄(결정 25, pan2 3.3절) — 「B 폴더에서 뜬다 · 경로」이고 작업 가능이 아니면 상태 한 줄이 더 선다. 못 띄우면 「B 로 정해져
    있다」와 까닭이다. `change` 는 부르는 화면이 그린 「바꾸기」(클래스 `rk-btn`)이고 없으면 안 선다."""
    j, key = st["repo"], st["key"]
    if j is None:
        said = f"등록되지 않은 저장소(<b>{ui.esc(key)}</b>)로 정해져 있다" if key else "뜰 저장소가 없다"
    else:
        said = f"<b>{ui.esc(j['name'])}</b>" + (" 폴더에서 뜬다" if j["can_launch"] else
                                                repo_state.josa(j["name"], "으로", "로")[len(j["name"]):] + " 정해져 있다")
    line = ("" if st["picked"] or not key else "안 고름 · ") + said + (f" · {ui.esc(j['path'])}" if j and j["path"] else "")
    return f'<div class="rk-line"><span class="rk-tail">{line}</span>{change}{state_note(st)}</div>'


def options(judged, current, *, tails=None, none=None, none_name="안 고름", name="key", box=False):
    """저장소 라디오 목록 — 등록 순이고 세션을 못 띄우는 저장소는 까닭과 함께 잠근다(결정 28·37). `current` 는 고른 키(빈 글은
    「안 고름」, None 은 아직 아무것도 안 고른 것), `tails` 는 팀 꼬리(`team_tails`), `none` 은 「안 고름」의 둘째 줄(None 이면 그 줄이
    없다 — 새로 만드는 자리)이고 `none_name` 은 그 줄의 이름, `name` 은 폼 칸 이름, `box` 는 테두리를 두른 꼴이다."""
    def row(key, title, tail_html, locked=False):
        return (f'<li><label class="rk-pick{" rk-no" if locked else ""}"><input type="radio" name="{ui.esc(name)}"'
                f' value="{ui.esc(key)}"{" checked" if key == current else ""}{" disabled" if locked else ""}>'
                f'<span><span class="rk-nm"><b>{ui.esc(title)}</b>' + (f'<span class="rk-key">{ui.esc(key)}</span>' if key else "")
                + f'</span><span class="rk-tail">{tail_html}</span></span></label></li>')
    out = ""
    for j in judged:
        team = (tails or {}).get(j["key"]) if j["can_launch"] else ""
        out += row(j["key"], j["name"], (ui.esc(j["path"]) if j["state"] == "ok" else _state_html(j["key"], j))
                   + (f" · {ui.esc(team)}" if team else ""), not j["can_launch"])
    if none is not None:
        out += row("", none_name, ui.esc(none))
    return f'<ul class="rk-picks{" rk-box" if box else ""}" role="radiogroup" aria-label="저장소">{out}</ul>'


def fold(st, judged, tails, *, extra=""):
    """남의 폼 안에 서는 띄우기 줄과 「바꾸기」 목록(pan2 결정 80) — 인박스의 띄우기와 새 이슈 판이 같이 쓴다. 폼 칸은 `repo` 이고 안
    골랐으면 칸이 없다. 펴고 접는 것은 `details` 라 스크립트가 없어도 된다. 못 띄우면 편 채 선다. 줄마다의 `template` 은 고르면
    스크립트가 머리에 갈아 끼울 것이다. `st` 는 `resolve` 의 값, `extra` 는 목록 뒤에 둘 HTML."""
    change = '<span class="rk-btn"><span class="rk-open">바꾸기</span><span class="rk-shut">접기</span></span>'
    picks = (options(judged, st["picked"], tails=tails, name="repo", box=True) if judged else
             f'<p class="rk-tail">등록된 저장소가 없다. <a href="{ui.url("/repos")}">저장소 화면 열기</a></p>')
    lines = "".join(f'<template data-ib-line="{ui.esc(j["key"])}">'
                    + launch_line({**st, "key": j["key"], "repo": j, "picked": j["key"]}, change) + "</template>"
                    for j in judged if j["can_launch"])
    return (f'<details class="rk-fold"{" open" if blocked(st) else ""}><summary class="rk-card">{launch_line(st, change)}</summary>'
            f'{picks}{extra}{lines}</details>')


def form(st, judged, token):
    """이슈의 고르기 폼 — 시트와 설정 칸이 같이 쓴다. 스크립트가 있으면 누르는 즉시 저장하고 단추를 숨긴다(결정 26). `st` 는 `state` 의 값."""
    return (f'<form class="rk-form" method="post" action="{ui.url("/issues/%s/repo" % st["iid"])}" data-repo-pick>'
            + ui.hidden("token", token) + options(judged, st["picked"], tails=st["tails"], none=_none_text(st["base"]))
            + '<button type="submit" class="rk-btn rk-save">이 저장소로 바꾸기</button></form>')


# ── 길 ───────────────────────────────────────────────────────────────

def path_iid(path):
    """`/issues/<N>/repo` → 이슈 번호, 아니면 None."""
    m = _PATH_RE.fullmatch(path or "")
    return int(m.group(1)) if m else None


def is_pick_path(path):
    """POST /issues/<N>/repo — 이슈의 저장소 고르기. 토큰은 본문 필드다."""
    return path_iid(path) is not None


def refusal_text(e, after):
    """`repos.PickRefused` 를 사람 글로 — `after` 는 무엇을 안 했나(「아무것도 바꾸지 않았다」)."""
    if e.code == 409:
        return f"{_at(e.name)} 세션을 못 띄운다 — {e.why}. {after}"
    return f"모르는 저장소다: {e.key} — {after}" if e.code == 400 else e.why


def _to(iid, name):
    return f"#{iid} 저장소를 {repo_state.josa(name, '으로', '로')}"


def moved_note(conn, iid, prev, kind, token):
    """기술지원 시작이 저장소를 바꾸고 이슈로 보냈을 때의 알림(pan2 3.2절) — 숨은 칸 하나이고 `web/repopick.js` 가 알림으로 낸다.
    `kind` 는 `open`(바꾸고 열었다 — 되돌리기 10초)과 `launched`(바꾸고 띄웠다)다. 주소에서 온 값이라 마지막 `[저장소]` 로그가 앞 키
    `prev` 를 지금 값으로 바꾼 것이고, `launched` 면 그 뒤에 뜬 세션이 있을 때만 말한다. 등록되지 않은 키였어도 말한다. 로그는 화면
    이름으로 적혀 있어, 키 자리에 이름이 온 주소는 따로 거른다."""
    named, key = repos.names(conn), repos.issue_tag_repo(conn, iid)
    at = repos.picked_from(conn, iid, prev) if kind in ("open", "launched") and key in named and (prev in named or prev not in named.values()) else ""
    if not at:
        return ""
    if kind == "open":
        say, undo = CHANGED, (f' data-undo="{ui.esc(prev)}" data-token="{ui.esc(token)}"'
                              f' data-action="{ui.url(f"/issues/{iid}/repo")}"')
    else:
        last = next(iter(tracker.sessions_for(conn, iid)), None)
        if last is None or last["created"] < at:
            return ""
        say, undo = "바꾸고 세션을 띄웠다", ""
    return f'<div hidden data-rk-moved="{ui.esc(_to(iid, named[key]))} {say}"{undo}></div>'


def handle_post(iid, form):
    """`POST /issues/<N>/repo` 의 몸통 → `(HTTP 코드, {ok, toast, prev, key, changed})`. 폼 칸은 `key`(빈 글이면 「안 고름」이고 칸이
    없으면 400 — 빈 값을 살려 읽은 폼이어야 한다)와 `undo`(되돌리기면 1)다. 거절은 4xx 와 `{ok: False, toast}`. 사외 길에서도 받는다."""
    import sessionlist  # 함수 안 — 세션 목록은 이슈 화면을 싣는다
    if "key" not in form:
        return 400, {"ok": False, "toast": "어느 저장소 일인지 고른다"}
    key, undo = form["key"][0].strip(), (form.get("undo") or [""])[0] == "1"
    conn = tracker.connect()
    try:
        got = repos.pick(conn, iid, key, where=WHERE_UNDO if undo else WHERE_ISSUE, undo=undo)
        name = repos.names(conn).get(key, key) if key else "안 고름"
    except repos.PickRefused as e:
        return e.code, {"ok": False, "toast": refusal_text(e, "아무것도 바꾸지 않았다")}
    except sqlite3.Error as e:                      # 팀을 떠난 콘솔의 팀 이슈는 트리거가 막는다 — 까닭은 그 글이다
        return 409, {"ok": False, "toast": f"저장하지 못했다 — {e}. 아무것도 바꾸지 않았다"}
    finally:
        conn.close()
    sessionlist.drop_list_cache()
    to = _to(iid, name)
    toast = "" if not got["changed"] else f"{to} 되돌렸다" if undo or not key else f"{to} {CHANGED}"
    return 200, {"ok": True, "toast": toast, **got}
