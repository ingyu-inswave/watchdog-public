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

import config
import driver
import repo_state
import repo_suggest
import repos
import teamrange
import tracker
import ui

FIELD_TAG = "기술지원"                              # `fieldstart.FIELD_TAG` 와 같은 값(그물 `tests/test_repo_pick.py`)
WHERE_ISSUE = "이슈 화면에서 골랐다"                  # `[저장소]` 로그의 꼬리 — 어디서 바꿨나
WHERE_FIELD = "기술지원 시작에서 골랐다"
WHERE_UNDO = "되돌렸다"
WHERE_LAUNCH = "띄우기에서 골랐다"                    # 「안 정함」 이슈를 띄우는 판에서 골랐다(이슈 #20179 판 5 작업 4)
# 정리 칸 고르는 판이 보내는 `where` 칸 값 → `[저장소]` 로그 꼬리(이슈 #20179 판 5 작업 3). 글은 서버가 정한다 — 화면이 보낸 글을 로그에 싣지 않는다.
WHERE_PANEL = {"sort": "안 정함 칸에서 골랐다", "mis": "어긋남 절에서 골랐다"}
# 작업 가능이 아닌 판정(`repo_state.judge` 의 `state`) → 아이콘, 색. 저장소 화면(`repos_page.STATE`)과 같은 뜻이다.
MARK = {"wait": ("schedule", "rk-c-off"), "fix": ("priority_high", "rk-c-warn"), "nolaunch": ("warning", "rk-c-bad"),
        "off": ("pause_circle", "rk-c-off")}
LIVE_UNREAD = "지금 세션 폴더를 못 읽었다"
CHANGED = "바꿨다. 새로 띄우는 세션부터다"
LIVE_CHANGED = "산 세션은 지금 폴더에서 계속 돈다 — 다음 회차부터 새 저장소"   # 산 세션이 있는데 바꿨다(이슈 #20179 판 2)
TEAM_LOCK = repos.TEAM_ONLY.split(" — ")[0]          # 팀 이슈의 고르기 목록이 팀 밖 줄을 잠근 까닭
UNDECIDED_LINE = "세션을 띄우기 전에 저장소를 고른다"       # 「안 정함」 줄의 둘째 글(이슈 #20179 판 2)
NEUTRAL_TAIL = "중립 작업 폴더"                          # 「저장소 없음」 줄의 둘째 글(이슈 #20179 판 5)
LAUNCH_LOCKED = "저장소를 고르면 띄운다"                    # 띄우기 판에서 아직 아무것도 안 골랐을 때 단추의 글(r1 판단 23)
LAUNCH_ASK = "어느 저장소에서 띄울까"                      # 띄우기 판의 라디오 머리 글
CHIP_SUGGEST = "제안"                                   # 줄 이름 옆 표지 — 제안은 보이기만 하고 고르지 않는다(r1 판단 23)
MERGE_LOCK = repos.MERGE_QUEUED.split(" — ")[0]      # 머지 요청이 줄에 선 이슈의 고르기 목록이 모든 줄을 잠그는 까닭(`merge_note` 가 그 줄을 말한다)
_SOURCE = {"project": "프로젝트 기본", "self": "화면 보내기 기본", "undecided": repos.UNDECIDED_NAME}
_PATH_RE = re.compile(r"/issues/([0-9]{1,9})/repo")


# ── 값 ───────────────────────────────────────────────────────────────

def resolve(conn, row, judged):
    """이 이슈가 지금 어느 저장소로 풀리나. `row` 는 이슈 행이고 `id`(아직 이슈가 아니면 None)와 `tags` 만 본다. 돌려주는 사전:

    - `iid`, `key` 풀린 키(저장소가 하나도 없으면 빈 글), `repo` 그 판정(등록되지 않은 키면 None)
    - `picked` 이슈에서 고른 키(안 골랐으면 빈 글), `source` 는 `issue`·`project`·`self`(화면 보내기로 온 관제소 요청)·`undecided`
      (「안 정함」 — 키는 빈 글)
    - `base` 안 고르면 풀리는 `{"key", "repo", "source"}`"""
    by = {j["key"]: j for j in judged}
    picked = repos.tag_repo(row["tags"])
    key, source = repos.unpicked_key(conn, row["id"])
    if repos.NO_REPO in (picked, key):                 # 「저장소 없음」은 등록 행이 없다 — 중립 작업 폴더의 판정을 지어 낀다
        by[repos.NO_REPO] = neutral(conn, row["id"])
    base = {"key": key, "repo": by.get(key), "source": source}
    return {"iid": row["id"], "picked": picked, "base": base,
            **({"key": picked, "repo": by.get(picked), "source": "issue"} if picked else base)}


def _shut(conn, key, iid=None):
    """저장소 `key` 에서 세션을 못 띄우는 까닭과 다른 모델이면 뜨는 구동기 → `(짧은 까닭, 이름)`, 띄울 수 있으면 `("", "")`. 이슈가 있으면 그 이슈의
    모델로, 없으면 설정의 모델로 띄울 때의 답이다. 폴더를 만들지 않는 읽기 길이다(이슈 #20332)."""
    ask = repos.launch_path if key == repos.NO_REPO else repos.launchable
    try:
        with driver.choosing(iid, None if iid is not None else lambda: driver.launch_settings(conn)["launch.model"]):
            ask(conn, key, make=False)
        return "", ""
    except repos.NoLaunchRepo as e:
        why = e.why
    name, model = driver.other_model(conn)
    if name:
        try:
            with driver.choosing(iid, model):
                ask(conn, key, make=False)
        except repos.NoLaunchRepo:
            name = ""
    return why, name


def pickable(j):
    """고르기 목록에서 고를 수 있나 — 지금 모델로는 못 띄워도 다른 구동기의 모델로 뜨면 고를 수 있다."""
    return bool(j["can_launch"] or j.get("other"))


def neutral(conn=None, iid=None):
    """「저장소 없음」(`repos.NO_REPO`)의 판정 — `repo_state.judge_all` 의 한 행 꼴(등록 행이 없어 판정이 안 내는 줄). 이름은
    「저장소 없음」, 자리는 중립 작업 폴더다. `conn` 을 주면 거기서 세션이 뜨는지(`repos.launch_path` — 폴더 신뢰) 재고, 안 주면
    뜬다고 본다(서버가 고른 뒤 다시 잰다)."""
    why, other = _shut(conn, repos.NO_REPO, iid) if conn is not None else ("", "")
    return {"key": repos.NO_REPO, "name": repos.NO_REPO_NAME, "path": repo_state._short(config.NEUTRAL_DIR, os.path.expanduser("~")),
            "team": False, "can_launch": not why, "other": other, "state": "nolaunch" if why else "ok", "word": repo_state.NO_LAUNCH if why else "",
            "tail": "", "more": 0, "caps": {"session": {"text": why}}, "fixes": []}


def state(conn, row, judged, live=None):
    """`resolve` 에 이슈 하나를 볼 때만 쓰는 것을 더한다. `row` 는 `tracker.get` 의 행, `live` 는 `sessguard.live_bound` 의 값이다.

    - `live` 산 세션 `{"bg", "repo", "path"}` — `repo` 는 세션이 도는 폴더의 저장소(어느 것도 아니면 None), `path` 는 보일 경로
      (못 읽었으면 빈 글). 산 세션이 없으면 None
    - `field` 기술지원 시작이 정한 값인가
    - `team_issue` 팀 번호 이슈인가(바꾼 값이 팀 서버로 간다), `loses_team` 개인 저장소로 바꾸면 「팀으로 올리기」가 사라지나
    - `tails` 고르기 목록의 팀 꼬리(`team_tails`), `locks` 고르기 목록이 잠글 줄과 그 까닭(`team_locks` — 머지 요청이 줄에 서
      있으면 `merge` 가 모든 줄을 잠근다)
    - `merge` 머지 요청이 선 줄의 이름(요청이 없으면 빈 글 — 줄 이름이 없어도 요청이 서 있으면 「줄」), `mismatch` 꼬리표와
      제목이 어긋나 보이면 제목 쪽 저장소 키(`repo_suggest.mismatch` — 「맞다」로 닫았으면 빈 글)"""
    iid, st, last = row["id"], resolve(conn, row, judged), repos.last_pick(conn, row["id"])
    merge = repos.merge_queued_repo(conn, iid)
    locks = team_locks(conn, judged, iid)
    if merge is not None:
        locks = {**{j["key"]: MERGE_LOCK for j in judged}, repos.NO_REPO: MERGE_LOCK, "": MERGE_LOCK}
    return {**st, "live": _live(live[0], judged) if live else None,
            "field": bool(st["picked"]) and FIELD_TAG in (row["tags"] or "").split(",")
            and (not last or last.endswith(f" — {WHERE_FIELD}")),
            "team_issue": teamrange.is_team_id(conn, "issue", iid), "loses_team": _loses_team(conn, row),
            "tails": team_tails(conn, judged, iid), "locks": locks,
            "merge": "" if merge is None else repos.names(conn).get(merge, merge) or "줄", "mismatch": _mismatch(conn, row, st["picked"])}


def there(st, pc, path, why):
    """`state` 의 값에서 저장소의 판정을 다른 PC `pc` 의 것으로 바꾼다(이슈 #20676) — `path` 는 거기서 뜰 폴더, `why` 는 거기서 못 띄우는 짧은 까닭
    (띄울 수 있으면 빈 글)이다. 이 PC 의 폴더와 신뢰는 그 이슈와 상관없다. 등록되지 않은 저장소는 어디서나 못 띄우니 그대로다."""
    j = st["repo"]
    if j is None:
        return st
    j = {**j, "other": ""}
    if why:
        j = {**j, "path": "", "can_launch": False, "state": "nolaunch", "word": repo_state.NO_LAUNCH, "caps": {**j["caps"], "session": {"text": why}}}
    else:
        j = {**j, "path": repo_state._short(path, os.path.expanduser("~")), "can_launch": True,
             **({} if j["can_launch"] else {"state": "ok", "word": "", "tail": "", "more": 0})}
    return {**st, "repo": j, "pc": pc}


def repo_at(cwd, judged):
    """`cwd` 나 그 조상에 묶인 저장소의 판정 — 여럿이면 경로가 가장 긴 것, 없으면 None(결정 66). 견주기는 `repos.longest_match` 하나다."""
    return repos.longest_match(cwd, ((j, j["path"]) for j in judged))


def _live(s, judged):
    j = repo_at(s["cwd"], judged)
    return {"bg": s["bg"], "repo": j, "path": j["path"] if j else repo_state._short(s["cwd"], os.path.expanduser("~"))}


def light_judged(conn, iid=None):
    """고르기 목록 몫의 가벼운 판정 — `repo_state.judge_all` 의 꼴(목록·띄우기 줄이 읽는 칸만)을 등록 표와 발사 문(`repos.launchable`)만으로
    짓는다. 머지 큐·배치·선언은 안 읽는다(이슈 #20179 판 2 — 이슈 목록이 늘 싣는 새 이슈 판의 접이). 세션을 못 띄우면 `nolaunch` 와 발사 문의
    짧은 까닭이고, 손볼 것은 없다고 본다(`fixes` 비었다). `iid` 는 `_shut` 과 같다."""
    home, named, out = os.path.expanduser("~"), repos.names(conn), []
    for row, er in repos.pairs(conn):
        key = row["key"]
        path = os.path.expanduser(((er or {}).get("local_path") or "").strip())
        why, other = _shut(conn, key, iid)
        out.append({"key": key, "name": named.get(key, key), "path": repo_state._short(path, home) if path else "",
                    "team": bool(row.get("team")), "can_launch": not why, "other": other, "state": "nolaunch" if why else "ok",
                    "word": repo_state.NO_LAUNCH if why else "", "tail": "", "more": 0, "caps": {"session": {"text": why}},
                    "fixes": []})
    return out


# ── 팀(결정 30·65, 8.9절) ─────────────────────────────────────────────

def team_tails(conn, judged, iid=None):
    """고르기 목록의 팀 꼬리 `{키: 글}` — 없는 키는 꼬리가 없다. `iid` 가 없으면 새로 만드는 자리(기술지원 시작, 인박스)다.
    합류하지 않은 콘솔은 빈 사전이다. 팀 이슈가 고를 수 없는 팀 밖 줄은 꼬리가 아니라 잠금이다(`team_locks`)."""
    ts = tracker._teamsync(conn)
    if ts is None:
        return {}
    if iid is None:
        return {j["key"]: "팀 이슈로 만든다" for j in judged if ts.judge(conn, repos.REPO_TAG_PREFIX + j["key"], (), None)}
    return {j["key"]: "팀 저장소" + (" · 머지하려면 팀으로 올린다" if ts.merge_refusal(conn, iid, j["key"]) else "")
            for j in judged if j["team"]}


def team_locks(conn, judged, iid):
    """팀 이슈의 고르기 목록이 잠글 줄 `{키: 까닭}` — 팀 저장소 밖(`repos.team_pick_keys`)과 「저장소 없음」, 「안 고름」(빈 키)이다
    (이슈 #20179 판 2, 서버는 `repos.pick` 이 막는다). 팀 이슈가 아니면 빈 사전이다."""
    allowed = repos.team_pick_keys(conn, iid)
    if allowed is None:
        return {}
    return {**{j["key"]: TEAM_LOCK for j in judged if j["key"] not in allowed}, repos.NO_REPO: TEAM_LOCK, "": TEAM_LOCK}


def _mismatch(conn, row, tag_key):
    """꼬리표 저장소와 제목이 어긋나 보이는 이슈의 제목 쪽 저장소 키(`repo_suggest.mismatch`, r1 판단 37) — 아니거나 지금 꼬리표 값으로
    「맞다」를 적었으면 빈 글. 「맞다」 줄은 어긋남이 보일 때만 읽는다(이슈 로그 한 번)."""
    hit = repo_suggest.mismatch(tag_key, row["title"], repos.names(conn))
    return hit if hit and not repo_suggest.has_confirm(conn, row["id"], tag_key) else ""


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
        return repo_state.NO_LAUNCH, repos.UNKNOWN if key else repos.UNDECIDED
    if j["state"] == "nolaunch":
        return j["word"], j["caps"]["session"]["text"] + (f" · {j['other']} 모델을 고르면 뜬다" if j.get("other") else "")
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
        out = f"고른 적이 없고 {head} 저장소({st['key']})는 등록되지 않았다." if st["key"] else f"고른 적이 없고 {repos.UNDECIDED}."
    elif j["can_launch"]:
        out = f"고른 적이 없어 {head} {_at(j['name'])} 뜬다."
    else:
        out = f"고른 적이 없어 {head} {repo_state.josa(j['name'], '으로', '로')} 정해져 있다."
    if st["team_issue"]:
        return out + " 팀 이슈라 바꾼 값이 팀 서버로도 간다. 팀 저장소 안에서만 바꾼다."
    if st["loses_team"]:
        return out + " 개인 저장소로 바꾸면 이 이슈의 「팀으로 올리기」가 사라진다. 팀 서버로 가는 것은 없다."
    return out


def none_name(base_key):
    """빈 키(고르지 않음)를 부르는 이름 — 풀리는 곳(프로젝트·화면 보내기 기본 `base_key`)이 있으면 「안 고름」, 없으면 「안 정함」.
    `repos._pick_label` 의 로그 이름과 같은 가름이다."""
    return "안 고름" if base_key else repos.UNDECIDED_NAME


def _none_text(base):
    """「안 고름」의 둘째 줄 — 고르지 않으면 어디서 뜨나. 풀리는 곳이 없으면(「안 정함」) 줄 이름이 「안 정함」이고 이 글이 `UNDECIDED_LINE` 이다."""
    if not base["key"]:
        return UNDECIDED_LINE
    j, head = base["repo"], _SOURCE[base["source"]]
    if j and j["can_launch"]:
        return f"{head} {_at(j['name'])} 뜬다"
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
    """칩과 설정 칸의 값 — 「관제소」, 안 골랐으면 「안 고름 · <이름>」, 풀리는 곳도 없으면 「안 정함」, 못 띄우면 뒤에 「못 띄움」(결정 24·64)."""
    name = st["repo"]["name"] if st["repo"] else st["key"]
    return (("" if st["picked"] else "안 고름 · " if name else none_name("")) + (f"<b>{ui.esc(name)}</b>" if name else "")
            + (' <b class="danger" style="white-space:nowrap">못 띄움</b>' if blocked(st) else ""))


def state_note(st):
    """작업 가능이 아닐 때의 상태 한 줄 — 작업 가능이면 빈 글."""
    j = st["repo"]
    if j and j["state"] == "ok":
        return ""
    icon, cls = MARK[j["state"] if j else "nolaunch"]
    return f'<span class="rk-tail rk-st"><span class="{cls}">{ui.icon(icon)}</span><span>{_state_html(st["key"], j)}</span></span>'


def live_lines(st, *, rest):
    """산 세션이 있는 이슈의 띄우기 줄(결정 27·66) — 「지금 세션」의 폴더, 다음에 띄울 저장소가 다르거나 못 띄우면 「다음 세션」.
    `rest` 는 그 세션이 쉬어 지금 새로 띄울 수 있나. 저장소를 바꾸는 단추는 없다 — 이 줄이 서는 이슈 상세는 꼬리 줄의 「저장소」가 그 자리다."""
    live, j, stop = st["live"], st["repo"], blocked(st)

    def row(label, name, path):
        return (f"<dt>{label}</dt><dd>" + (f"<b>{ui.esc(name)}</b> " if name else "")
                + (f'<span class="rk-tail">{ui.esc(path)}</span>' if path else "") + "</dd>")
    moved = bool(live["path"]) and (live["repo"] or {}).get("key") != st["key"]
    rows = row("지금 세션", live["repo"]["name"] if live["repo"] else "", live["path"]) if live["path"] else ""
    if moved or stop or not live["path"]:
        rows += row("다음 세션", j["name"] if j else st["key"] or repos.UNDECIDED_NAME, j["path"] if j else "")
    out = ("" if live["path"] else f'<p class="rk-tail">{LIVE_UNREAD}</p>') + f"<dl>{rows}</dl>"
    if moved or stop:
        out += state_note(st)
    if moved:
        out += ('<p class="rk-tail">지금 세션에 글을 보내면 옛 폴더에서 이어 간다.' + ("" if stop else
                " 새 폴더에서 일하게 하려면 " + ("" if rest else "이 세션이 쉴 때 ") + "「옵션 바꿔 띄우기」로 새로 띄운다.") + "</p>")
    return f'<div class="rk-live">{out}</div>'


def launch_line(st, change=""):
    """띄우기 줄(결정 25, pan2 3.3절) — 「B 폴더에서 뜬다 · 경로」이고 작업 가능이 아니면 상태 한 줄이 더 선다. 못 띄우면 「B 로 정해져
    있다」와 까닭이다. 풀리는 저장소가 없으면 「안 정함 · 세션을 띄우기 전에 저장소를 고른다」다. `change` 는 부르는 화면이 그린
    「바꾸기」(클래스 `rk-btn`)이고 없으면 안 선다."""
    j, key = st["repo"], st["key"]
    if j is None:
        said = (f"등록되지 않은 저장소(<b>{ui.esc(key)}</b>)로 정해져 있다" if key
                else f"<b>{ui.esc(repos.UNDECIDED_NAME)}</b> · {ui.esc(UNDECIDED_LINE)}")
    else:
        said = f"<b>{ui.esc(j['name'])}</b>" + (" 폴더에서 뜬다" if j["can_launch"] else
                                                repo_state.josa(j["name"], "으로", "로")[len(j["name"]):] + " 정해져 있다")
    if st.get("pc") and j and j["can_launch"]:
        said = f"{ui.esc(st['pc'])} 의 {said}"
    line = ("" if st["picked"] or not key else "안 고름 · ") + said + (f" · {ui.esc(j['path'])}" if j and j["path"] else "")
    return f'<div class="rk-line"><span class="rk-tail">{line}</span>{change}{state_note(st)}</div>'


def options(judged, current, *, tails=None, locks=None, none=None, none_name="안 고름", name="key", box=False, no_repo=True, chips=None, form=None):
    """저장소 라디오 목록 — 등록 순이고 세션을 못 띄우는 저장소는 까닭과 함께 잠근다(결정 28·37). `current` 는 고른 키(빈 글은
    「안 고름」, None 은 아직 아무것도 안 고른 것), `tails` 는 팀 꼬리(`team_tails`), `locks` 는 그 밖에 잠글 줄 `{키: 까닭}`
    (`team_locks` — 둘째 줄이 그 까닭이 된다), `none` 은 「안 고름」의 둘째 줄(None 이면 그 줄이 없다 — 새로 만드는 자리)이고
    `none_name` 은 그 줄의 이름, `name` 은 폼 칸 이름, `box` 는 테두리를 두른 꼴이다. 등록 저장소 뒤, 「안 고름」 앞에 「저장소 없음 —
    중립 작업 폴더」 줄(`repos.NO_REPO`)이 선다(`no_repo=False` 면 없다 — 프로젝트 기본처럼 그 값을 못 받는 자리). 잠금(`locks`)은 이 줄도
    받는다. `chips` 는 줄 이름 옆에 붙는 작은 표지 `{키: 글}`(정리 칸 고르는 판의 「제안」·「지금」)이고, `form` 은 라디오가 딸린 폼의 `id` 다 —
    폼 밖에 선 라디오를 그 폼에 잇는다(띄우기 판이 머리 줄 아래 칸에서 머리 줄 폼으로 보낸다)."""
    owner = f' form="{ui.esc(form)}"' if form else ""

    def row(key, title, tail_html, locked=False):
        chip = (chips or {}).get(key)
        return (f'<li><label class="rk-pick{" rk-no" if locked else ""}"><input type="radio" name="{ui.esc(name)}"'
                f' value="{ui.esc(key)}"{" checked" if key == current else ""}{" disabled" if locked else ""}{owner}>'
                f'<span><span class="rk-nm"><b>{ui.esc(title)}</b>' + (f'<span class="rk-key">{ui.esc(key)}</span>' if key else "")
                + (f'<span class="rk-chip">{ui.esc(chip)}</span>' if chip else "")
                + f'</span><span class="rk-tail">{tail_html}</span></span></label></li>')
    out, locks = "", locks or {}
    for j in judged:
        if j["key"] in locks:
            out += row(j["key"], j["name"], ui.esc(locks[j["key"]]), True)
            continue
        team = (tails or {}).get(j["key"]) if j["can_launch"] else ""
        out += row(j["key"], j["name"], (ui.esc(j["path"]) if j["state"] == "ok" else _state_html(j["key"], j))
                   + (f" · {ui.esc(team)}" if team else ""), not pickable(j))
    if no_repo:
        out += row(repos.NO_REPO, repos.NO_REPO_NAME, ui.esc(locks.get(repos.NO_REPO, NEUTRAL_TAIL)), repos.NO_REPO in locks)
    if none is not None:
        out += row("", none_name, ui.esc(locks.get("", none)), "" in locks)
    return f'<ul class="rk-picks{" rk-box" if box else ""}" role="radiogroup" aria-label="저장소">{out}</ul>'


def fold(st, judged, tails, *, extra="", undecided=""):
    """남의 폼 안에 서는 띄우기 줄과 「바꾸기」 목록(pan2 결정 80) — 인박스의 띄우기와 새 이슈 판이 같이 쓴다. 폼 칸은 `repo` 이고 안
    골랐으면 칸이 없다. 펴고 접는 것은 `details` 라 스크립트가 없어도 된다. 못 띄우면 편 채 선다. 줄마다의 `template` 은 고르면
    스크립트가 머리에 갈아 끼울 것이다. `st` 는 `resolve` 의 값, `extra` 는 목록 뒤에 둘 HTML.

    `undecided` 는 아직 아무것도 안 고른 새 이슈 판의 머리 글이다(이슈 #20179 판 2 갈림길 5) — 주면 머리가 「안 정함 · <그 글>」이고 접힌
    채 서며, 목록 끝의 「안 정함」 줄(값이 빈 글 — 서버가 안 고른 것으로 읽는다)이 처음 골라져 있다. 그 줄로 돌아오면 머리도 돌아온다.
    `undecided` 를 주고도 `st["picked"]` 가 차 있으면 그 줄이 미리 골라진 것이다(새 이슈 판이 보는 저장소로 미리 채운다 — 이슈 #20179 판 5 작업 5).
    머리는 그 저장소의 띄우기 줄이고 「안 정함」 줄의 머리는 `template` 으로 남는다. `st["repo"]` 는 그 줄의 판정(「저장소 없음」은 `neutral()`)이다."""
    change = '<span class="rk-btn"><span class="rk-open">바꾸기</span><span class="rk-shut">접기</span></span>'
    none = {"none": undecided, "none_name": repos.UNDECIDED_NAME} if undecided else {}
    picks = (options(judged, st["picked"], tails=tails, name="repo", box=True, **none) if judged else
             f'<p class="rk-tail">등록된 저장소가 없다. <a href="{ui.url("/repos")}">저장소 화면 열기</a></p>')
    blank = (f'<div class="rk-line"><span class="rk-tail"><b>{ui.esc(repos.UNDECIDED_NAME)}</b> · {ui.esc(undecided)}</span>{change}</div>'
             if undecided else "")
    head = launch_line(st, change) if st["picked"] or not undecided else blank
    lines = "".join(f'<template data-ib-line="{ui.esc(j["key"])}">'
                    + launch_line({**st, "key": j["key"], "repo": j, "picked": j["key"]}, change) + "</template>"
                    for j in judged if pickable(j)) + (f'<template data-ib-line="">{blank}</template>' if undecided else "")
    nr = neutral()
    lines += (f'<template data-ib-line="{repos.NO_REPO}">'
              + launch_line({**st, "key": repos.NO_REPO, "repo": nr, "picked": repos.NO_REPO}, change) + "</template>")
    return (f'<details class="rk-fold"{" open" if blocked(st) and not undecided else ""}><summary class="rk-card">{head}</summary>'
            f'{picks}{extra}{lines}</details>')


def form(st, judged, token):
    """이슈의 고르기 폼 — 시트와 설정 칸이 같이 쓴다. 스크립트가 있으면 누르는 즉시 저장하고 단추를 숨긴다(결정 26). `st` 는 `state` 의 값."""
    return (f'<form class="rk-form" method="post" action="{ui.url("/issues/%s/repo" % st["iid"])}" data-repo-pick>'
            + ui.hidden("token", token) + merge_note(st)
            + options(judged, st["picked"], tails=st["tails"], locks=st["locks"], none=_none_text(st["base"]),
                      none_name=none_name(st["base"]["key"]))
            + f'<button type="submit" class="rk-btn rk-save"{" disabled" if st["merge"] else ""}>이 저장소로 바꾸기</button></form>'
            + mismatch_note(st, judged, token))


def merge_note(st):
    """머지 요청이 줄에 서 있는 이슈의 고르기 목록 머리 글(r1 판단 42) — 고르기 전에 모든 줄이 잠겨 있다. 아니면 빈 글."""
    if not st["merge"]:
        return ""
    at = "" if st["merge"] == "줄" else f"{ui.esc(st['merge'])} "
    return f'<p class="rk-tail rk-merge">머지 요청이 {at}줄에 있다 — 끝나거나 빼고 바꾼다</p>'


def mismatch_note(st, judged, token):
    """꼬리표와 제목이 어긋나 보이는 이슈의 한 줄(r1 판단 37) — 「제목은 X — 꼬리표가 정본이다」와 「맞다」 단추. 「맞다」는 이슈 로그에
    `[저장소 확인] <꼬리표 키> 맞다` 를 남기고(`handle_post`) 더 안 보인다. 단추는 고르기 폼과 따로인 작은 폼이다(폼 안에 폼을 못 둔다).
    머지 요청이 선 이슈처럼 저장소를 못 고를 때도 선다 — 「맞다」는 로그 한 줄만 쓴다."""
    if not st["mismatch"]:
        return ""
    name = next((j["name"] for j in judged if j["key"] == st["mismatch"]), st["mismatch"])
    return ('<div class="rk-mismatch">'
            f'<span class="rk-tail">제목은 <b>{ui.esc(name)}</b> — 꼬리표가 정본이다</span>'
            f'<form method="post" action="{ui.url("/issues/%s/repo" % st["iid"])}" data-repo-pick data-repo-confirm>'
            + ui.hidden("token", token) + ui.hidden("confirm", "1") + '<button type="submit" class="rk-btn">맞다</button></form></div>')


# ── 띄우기 판(이슈 #20179 판 5 작업 4, r1 판단 23) ─────────────────────────

def launch_pick(conn, row, st):
    """「안 정함」 이슈를 띄우는 판의 재료 — 이슈에 저장소가 정해져 있으면(`st` 가 없거나 꼬리표·풀리는 저장소가 있다) None.
    사전: `judged` 라디오 줄이 될 저장소 판정(가벼운 판정 `light_judged`), `pre` 미리 고른 키(빈 글 = 비어 있다), `sug`·`why` 제안한 키와
    까닭(보이기만 한다 — 고르지 않는다).

    미리 고르기는 지금 화면이 보는 저장소(`ui.shown_scope`, 잠시 보기가 이긴다)를 따른다 — 저장소나 「저장소 없음」이면 그 줄이고, 「전체」·
    「안 정함」이거나 거기서 세션을 못 띄우거나 잠긴 줄(팀·머지 요청)이면 비워 둔다(단추가 `LAUNCH_LOCKED` 로 잠긴다)."""
    if st is None or st["key"] or st["picked"]:
        return None
    judged = light_judged(conn, row["id"])
    keys = {j["key"] for j in judged}
    hit = repo_suggest.suggest(row["tags"], row["title"], repo_suggest.table(keys))
    sug, why = (hit[0], hit[1]) if hit and (hit[0] in keys or hit[0] == repos.NO_REPO) else ("", "")
    ok = {j["key"] for j in judged if pickable(j)} | {repos.NO_REPO}
    shown = ui.shown_scope()
    return {"judged": judged, "pre": shown if shown and shown in ok and shown not in st["locks"] else "", "sug": sug, "why": why}


def launch_radios(st, pk, *, form_id=None):
    """띄우기 판의 저장소 라디오(「안 정함」 이슈) — 등록 저장소 뒤에 「저장소 없음」, 칸 이름은 `repo` 다. `form_id` 가 있으면 라디오가 그 폼에
    딸린다(머리 줄 아래 칸), 없으면 선 자리의 폼에 든다(접이). 제안은 줄 표지와 한 줄 글로만 말한다. `data-launch-pick` 안의 라디오를 고르면
    스크립트(`web/repopick.js`)가 같은 폼의 잠긴 띄우기 단추를 푼다."""
    names = {j["key"]: j["name"] for j in pk["judged"]}
    names[repos.NO_REPO] = repos.NO_REPO_NAME
    pre = pk["pre"]
    first = (f"보는 저장소({names[pre]})를 미리 골라 두었다." if pre else "미리 고른 저장소가 없다.")
    say = f"제안 {names[pk['sug']]} — {pk['why']}" if pk["sug"] else ""
    return ('<div class="rk-lpick" data-launch-pick>'
            f'<p class="rk-tail"><b>{ui.esc(LAUNCH_ASK)}</b></p>' + merge_note(st)
            + options(pk["judged"], pre, tails=st["tails"], locks=st["locks"], none=None, name="repo", box=True,
                      chips={pk["sug"]: CHIP_SUGGEST} if pk["sug"] else None, form=form_id)
            + (f'<p class="rk-tail rk-suggest">{ui.esc(say)}</p>' if say else "")
            + f'<p class="rk-tail">{ui.esc(first)} 띄우면 이 이슈의 저장소도 그것으로 정해져 「{ui.esc(repos.UNDECIDED_NAME)}」에서 빠진다.</p></div>')


# ── 길 ───────────────────────────────────────────────────────────────

def path_iid(path):
    """`/issues/<N>/repo` → 이슈 번호, 아니면 None."""
    m = _PATH_RE.fullmatch(path or "")
    return int(m.group(1)) if m else None


def is_pick_path(path):
    """POST /issues/<N>/repo — 이슈의 저장소 고르기. 토큰은 본문 필드다."""
    return path_iid(path) is not None


def refusal_text(e, after):
    """`repos.PickRefused` 를 사람 글로 — `after` 는 무엇을 안 했나(「아무것도 바꾸지 않았다」). 이슈 규칙의 거절(`e.rule`)은 까닭
    글 그대로다."""
    if e.rule:
        return f"{e.why}. {after}"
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
        say, undo = CHANGED, (f' data-undo="{ui.esc(prev)}" data-was="{ui.esc(key)}" data-token="{ui.esc(token)}"'
                              f' data-action="{ui.url(f"/issues/{iid}/repo")}"')
    else:
        last = next(iter(tracker.sessions_for(conn, iid)), None)
        if last is None or last["created"] < at:
            return ""
        say, undo = "바꾸고 세션을 띄웠다", ""
    return f'<div hidden data-rk-moved="{ui.esc(_to(iid, named[key]))} {say}"{undo}></div>'


def handle_post(iid, form):
    """`POST /issues/<N>/repo` 의 몸통 → `(HTTP 코드, {ok, toast, said, prev, key, changed, undo})`. `said` 는 `toast` 와 같은 글이다(상태,
    설정 저장의 답과 같은 이름). `undo` 는 바뀌었고 되돌리기가 아닐 때만 있고 그대로 되보낼 폼 칸이다(방금 쓴 키를 `was` 로
    싣는다 — 그새 남이 바꾼 저장소를 되돌리기가 덮지 않는다). `was` 칸(화면이 아는 앞 키, 안
    정함은 빈 글)이 지금 키와 다르면 409 `{ok: False, toast, said, now: {vals: {key}, word, same}}` 이고 안 쓴다(이슈 #20621). 폼 칸은 `key`(빈 글이면 「안 고름」이고 칸이
    없으면 400 — 빈 값을 살려 읽은 폼이어야 한다)와 `undo`(되돌리기면 1), `where`(정리 칸 고르는 판이 싣는 `sort`·`mis` — 로그 꼬리를
    `WHERE_PANEL` 의 글로 바꾼다. 모르는 값은 이슈 화면에서 골랐다)다. 거절은 4xx 와 `{ok: False, toast}`. 사외 길에서도 받는다."""
    code, got = _post(iid, form)
    return code, {**got, "said": got["toast"]}


def _called(conn, iid, key):
    """저장소 키의 화면 이름."""
    if not key:
        return none_name(repos.unpicked_key(conn, iid)[0])
    return repos.NO_REPO_NAME if key == repos.NO_REPO else repos.names(conn).get(key, key)


def _post(iid, form):
    """`handle_post` 의 몸통 — `said` 만 뺀 답."""
    import sessionlist  # 함수 안 — 세션 목록은 이슈 화면을 싣는다
    if (form.get("confirm") or [""])[0] == "1":
        return _confirm(iid)
    if "key" not in form:
        return 400, {"ok": False, "toast": "어느 저장소 일인지 고른다"}
    key, undo = form["key"][0].strip(), (form.get("undo") or [""])[0] == "1"
    was = form["was"][0].strip() if "was" in form else None
    conn = tracker.connect()
    try:
        where = WHERE_PANEL.get((form.get("where") or [""])[0], WHERE_ISSUE)
        got = repos.pick(conn, iid, key, where=WHERE_UNDO if undo else where, undo=undo, was=was)
        name = _called(conn, iid, key)
        live = got["changed"] and _has_live(conn, iid)
    except repos.PickStale as e:
        word = _called(conn, iid, e.prev)
        return 409, {"ok": False, "toast": f"그새 바뀌었다 — 지금은 저장소 「{word}」이다. 아무것도 바꾸지 않았다.",
                     "now": {"vals": {"key": e.prev}, "word": word, "same": e.prev == key}}
    except repos.PickRefused as e:
        return e.code, {"ok": False, "toast": refusal_text(e, "아무것도 바꾸지 않았다")}
    except sqlite3.Error as e:                      # 팀을 떠난 콘솔의 팀 이슈는 트리거가 막는다 — 까닭은 그 글이다
        return 409, {"ok": False, "toast": f"저장하지 못했다 — {e}. 아무것도 바꾸지 않았다"}
    finally:
        conn.close()
    sessionlist.drop_list_cache()
    to = _to(iid, name)
    if not got["changed"]:
        toast = ""
    elif undo or not key:
        toast = f"{to} 되돌렸다" + (f". {LIVE_CHANGED}" if live else "")
    else:
        toast = f"{to} 바꿨다. {LIVE_CHANGED}" if live else f"{to} {CHANGED}"
    back = {"undo": {"key": got["prev"], "undo": "1", "was": got["key"]}} if got["changed"] and not undo else {}
    return 200, {"ok": True, "toast": toast, **got, **back}


def _confirm(iid):
    """「맞다」 — 꼬리표와 제목이 어긋나 보여도 꼬리표가 맞다고 이슈 로그에 적는다(`repo_suggest.confirm_text`). 값은 서버가 지금 꼬리표에서
    읽는다(옛 화면이 보낸 값을 믿지 않는다). 꼬리표 저장소가 없으면 400, 같은 값으로 이미 적었으면 쓰지 않고 알림도 없다."""
    conn = tracker.connect()
    try:
        row = tracker.get(conn, iid)
        if row is None:
            return 404, {"ok": False, "toast": "없는 이슈다"}
        key = repos.tag_repo(row["tags"])
        if not key:
            return 400, {"ok": False, "toast": "꼬리표에 저장소가 없어 맞다고 적을 것이 없다"}
        fresh = not repo_suggest.has_confirm(conn, iid, key)
        if fresh:
            tracker.add_log(conn, iid, repo_suggest.confirm_text(key))
        name = repos.names(conn).get(key, key) if key != repos.NO_REPO else repos.NO_REPO_NAME
    finally:
        conn.close()
    return 200, {"ok": True, "toast": f"제목은 다르지만 꼬리표 {repo_state.josa(name, '이', '가')} 맞다고 적었다" if fresh else "", "confirmed": True,
                 "changed": False, "prev": key, "key": key}


def _has_live(conn, iid):
    """이 이슈에 묶인 산 세션이 있나 — 등록부를 못 읽으면 없는 것으로 친다(바꾸기는 이미 됐다, 알림 글만 다르다)."""
    import sessguard  # 함수 안 — 바꿨을 때만 등록부를 읽는다
    try:
        return bool(sessguard.live_bound(conn, iid, sessguard.registry_rows()))
    except sessguard.RegistryError:
        return False
