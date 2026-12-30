"""이슈 상세 꼬리 줄에서 값 바꾸기 — 고르는 판의 속(이슈 #20621 판 2).

값마다 판 한 장을 서버가 그린다. 줄마다 보낼 칸(`data-body`)과 판마다 「그새 바뀌었나」 가드(`data-vp-guard`)를 데이터 속성에
실어, 스크립트(`web/idvals.js`)는 값의 뜻을 모른다. 보내는 곳은 지금 있는 `/issues/N/state`·`/set`·`/repo` 뿐이다.

마크업 계약:

- 감싸는 상자 `div.vp-in` — `data-vp-url`, `data-vp-guard`(JSON: 상태·저장소는 `was`, 나머지는 `seen`), `data-vp-key`, `data-vp-name`(값 이름)
- 줄 `button.vo[role=option]` — `data-body`(JSON), `data-word`(꼬리 줄에 설 새 글), `aria-selected`, 잠기면 `aria-disabled`
- 저장하지 않는 줄 — 인계 `data-vp-hand`, 지금이 닫힘인 줄(`data-body` 없음)
- 프로젝트 — `div[data-vp-one]`(줄 뒤 `button[data-vp-more]`)과 `div[data-vp-many]`(줄 `data-id`, 단추 `data-vp-save`)
- 태그·마감·약속일 — `form.vf[data-body]`, 칸 이름은 `/set` 의 것
- 고를 줄이 `FIND` 개 이상이면 `input[data-vp-find]` 와 `p[data-vp-none]`

값 글(`word`)은 이스케이프하지 않은 글이다.
"""
import json

import coord
import defaults
import launchgate
import next_view
import pace
import plainchat
import repo_pick
import repo_state
import repos
import reserve
import sessguard
import tracker
import ui

NAMES = {"state": "상태", "size": "크기", "prio": "우선순위", "owner": "담당", "assignee": "팀 담당", "repo": "저장소",
         "proj": "프로젝트", "kind": "부류", "tags": "태그", "dates": "마감·약속일"}
FIND = 9            # 고를 줄이 이만큼이면 찾기 칸이 선다(결정 25)

GO = "세션이 저절로 뜬다. 10분마다 빈 자리를 보고 띄운다"
_OFF = "자동 발사가 꺼져 있어 저절로 뜨지 않는다"
_OTHER = "지금은 저절로 뜨지 않는다"
_ACCT = "계정 여유가 돌아올 때까지 뜨지 않는다"
_SLOT = "API 자리가 날 때까지 뜨지 않는다"
_LIVE = "도는 세션이 있어 저절로 뜨지 않는다. 사람이 띄울 판이 된다"
_TEAM = "팀 이슈다. 팀원 화면에도 바뀐다"
# 팀 이슈의 판 맨 아래 한 줄 — 서버가 안 받는 칸(`server/api.py` `ISSUE_FIELDS`)은 내 관제소에만 남는다
_TEAM_BY_KEY = {"proj": "프로젝트는 내 관제소에만 남는다", "dates": "마감은 팀원 화면에도 바뀌고, 약속일은 내 관제소에만 남는다",
                "kind": "부류는 팀원 화면에도 바뀌고, 유지보수 표기는 내 관제소에만 남는다"}
_PRIO_DESC = {"high": "저절로 띄울 때 앞에 선다", "low": "저절로 띄울 때 뒤에 선다"}
_OWNER_DESC = {"": "아직 안 정했다", "me": "내가 한다"}


# ── 담당 「클로드」 줄의 글 ──────────────────────────────────────────────

def claude_note(conn, row, *, live, repo=None) -> tuple:
    """담당을 클로드로 고르면 이 이슈에 생기는 일 → `(글, 뜨나)`. `live` 는 `sessguard.live_bound`, `repo` 는 `repo_pick.state` 의 값.

    뜨는지는 대기열(`tracker.launch_queue(as_claude=)`)·발사 문(`launchgate.block(by="queue")`)·동시 상한(`pace.cap`)으로만 정하고,
    글은 그 뒤에 고른다. 저장소를 안 정한 이슈는 셋을 다 지나도 발사 자리가 저장소부터 물어 「뜬다」고 하지 않는다.
    저장소가 세션을 못 띄우는 곳이면(폴더 신뢰 없음 등) 대기열이 골라도 발사가 실패하니 그 까닭을 말한다. 「뜬다」고 하기 바로 앞에서만 둘을 더
    묻는다 — 계정 여유(`launchgate.acct_block`, `batch.fill_launch_queue` 가 접는 자리)와 산 세션(`sessguard.in_the_way`). 열린 이슈에
    도는 세션이 있으면 발사가 막히고 「사람이 띄울 판」 표식이 붙는다. 쉬는 관제소 세션은 멈추고 띄우므로 막지 않는다. 조정 이슈는 산
    조정자를 깨우는 길이라 산 세션을 안 본다."""
    iid, state = row["id"], row["state"]
    if state == "done":
        return "닫힌 이슈라 세션이 뜨지 않는다", False
    if state == "doing":
        return ("지금 도는 세션은 그대로다. 새로 띄우지 않는다" if live else "상태가 진행이라 저절로 뜨지 않는다"), False
    if state == "hold":
        return "보류를 풀 때까지 뜨지 않는다", False
    queued = bool(tracker.launch_queue(conn, limit=None, as_claude=iid))
    capped = pace.cap(conn, "queue") <= 0
    will = queued and not capped and launchgate.block(conn, row, by="queue") is None
    if will and repos.repo_key_for(conn, iid):
        stuck = repo_pick.blocked(repo) if repo else ""
        if stuck:
            return f"띄우려다 실패한다. {stuck}", False
        if held := launchgate.acct_block(conn, "queue", iid=iid):
            return _SLOT if launchgate.is_slot(held) else _ACCT, False
        if live and not coord.is_coord(row) and sessguard.in_the_way(live, tracker.owned_bg_ids(conn)):
            return _LIVE, False
        return GO, True
    return _why_not(conn, row, will=will, capped=capped), False


def _why_not(conn, row, *, will, capped) -> str:
    """안 뜨는 까닭의 글 — 설계서 「담당 클로드 줄의 글」 표의 차례다. 표에 없는 까닭은 `_OTHER`."""
    iid = row["id"]
    tags = set((row["tags"] or "").split(","))
    if row["wait_since"]:
        return "다시 챙길 날까지는 뜨지 않는다"
    if "wait:merge" in tags:
        return "머지를 기다리는 동안은 뜨지 않는다"
    deps = tracker.open_blockers_map(conn, [iid]).get(iid)
    if deps:
        return f"선행 #{deps[0]} 이 끝날 때까지 뜨지 않는다"
    if tracker.unanswered_decisions(conn, iid):
        return "결정에 답할 때까지 뜨지 않는다"
    booked = reserve.of(conn, row, tracker.today_str())
    if booked is not None and not booked.past:
        return "예약한 날에 뜬다"
    if tracker.NO_LAUNCH_TAG in tags:
        return "사람이 띄울 판이라 저절로 뜨지 않는다"
    if far := launchgate.far(conn, iid):
        return far
    if capped or (not tracker.team_auto_here(conn, iid) and not defaults.get(conn, "launch.team_auto")):
        return _OFF
    if will:            # 막는 것이 없는데 저장소만 비었다
        return "어느 저장소에서 띄울지 묻는 결정이 먼저 온다"
    return _OTHER


# ── 값 글 ────────────────────────────────────────────────────────────

def word(row, key, *, linked=(), team=None, repo=None) -> str:
    """값 하나의 화면 글(이스케이프 전) — 꼬리 줄과 설정 줄이 쓴다. `linked` 는 `tracker.projects_of_issue`, `team` 은
    `issues._team_side`, `repo` 는 `repo_pick.state` 의 값."""
    if key == "state":
        return "닫힘" if row["state"] == "done" else tracker.STATE_LABEL.get(row["state"], row["state"])
    if key == "size":
        return f'{row["size"]} {tracker.SIZE_LABEL.get(row["size"], "?")}' if row["size"] else "크기 미지정"
    if key == "prio":
        return tracker.PRIO_LABEL.get(row["prio"], row["prio"])
    if key == "owner":
        return tracker.owner_labels().get(row["owner"] or "", "미정")
    if key == "assignee":
        cur = row["assignee"] or ""
        off = cur and team and team["people"] is not None and cur not in team["people"]
        return f"{cur}(꺼짐)" if off else cur or "없음"
    if key == "repo":
        return _repo_word(repo["repo"], repo["key"]) if repo else repos.UNDECIDED_NAME
    if key == "proj":
        names = [p["name"] for p in linked]
        return "없음" if not names else names[0] if len(names) == 1 else f"{names[0]} 외 {len(names) - 1}개"
    if key == "kind":
        return _kind_word(row["kind"], row["maint"])
    if key == "tags":
        return " ".join(f"#{t.strip()}" for t in (row["tags"] or "").split(",") if t.strip()) or "없음"
    if key == "dates":
        return f'마감 {row["due"] or "없음"} · 약속일 {row["promised"] or "없음"}'
    raise KeyError(key)


def _repo_word(judge, key):
    return judge["name"] if judge else key or repos.UNDECIDED_NAME


def _kind_word(kind, maint):
    name = plainchat.NAME if kind == tracker.CHAT_KIND else tracker.KIND_LABEL.get(kind, kind)
    return name + (" · 유지보수" if maint else "")


# ── 마크업 조각 ──────────────────────────────────────────────────────

def _js(value):
    return ui.esc(json.dumps(value, ensure_ascii=False, separators=(",", ":")))


def _row(name, *, body=None, word=None, on=False, off="", desc="", go=False, chip="", extra=""):
    """판의 줄 하나. `off` 는 잠근 까닭(잠긴 줄은 설명 대신 까닭을 말한다), `body` 가 없으면 저장하지 않는 줄이다."""
    mark = ui.icon("lock") if off else ui.icon("check") if on else "<span></span>"
    text = off or desc
    return ('<button type="button" role="option" class="vo"'
            + (f' data-body="{_js(body)}"' if body is not None else "")
            + (f' data-word="{ui.esc(word)}"' if word is not None else "")
            + f' aria-selected="{"true" if on else "false"}"' + (' aria-disabled="true"' if off else "")
            + f'{extra} tabindex="-1">{mark}<span><span class="n">{ui.esc(name)}</span>'
            + (f'<span class="chip">{ui.esc(chip)}</span>' if chip else "")
            + (f'<span class="d{" go" if go else ""}">{ui.esc(text)}</span>' if text else "")
            + "</span></button>")


def _group(name):
    return f'<p class="vg" role="presentation">{ui.esc(name)}</p>'


def _note(text, warn=False, attrs=""):
    return f'<p class="vn{" w" if warn else ""}"{attrs}>{ui.esc(text)}</p>'


def _list(key, rows, many=False):
    multi = ' aria-multiselectable="true"' if many else ""
    return f'<div role="listbox" aria-label="{NAMES[key]}"{multi}>{"".join(rows)}</div>'


def _find(key, count, inner):
    if count < FIND:
        return inner
    label = f"{NAMES[key]} 찾기"
    return (f'<div class="vf-find"><input type="text" data-vp-find data-fresh-ignore aria-label="{label}" placeholder="{label}"'
            f' autocomplete="off"></div>{inner}{_note("맞는 것이 없다", attrs=" data-vp-none hidden")}')


def _form(key, names, fields, note=""):
    return (f'<form class="vf" data-body="{_js({"set": ",".join(names)})}">{fields}{note}'
            '<button type="submit" class="btn sm"' + ui.tip(f"{NAMES[key]} 저장 — 다른 값은 그대로다") + '>저장</button></form>')


def _input(label, kind, name, value):
    return f'<label>{label}<input type="{kind}" name="{name}" value="{ui.esc(value or "")}"></label>'


# ── 값마다의 판 속 ───────────────────────────────────────────────────

def _state_panel(conn, row, live, asks):
    state = row["state"]

    def move(value, label, desc):
        after = tracker.released_state(conn, row["id"]) if (state, value) == ("hold", "open") else value
        return _row(label, body={"state": value, "undo_any": "1"}, word=tracker.STATE_LABEL[after], on=state == value, desc=desc)
    moves = [move("open", "보류 풀기" if state == "hold" else "열림",
                  "회차가 있었으면 진행, 없으면 열림으로 간다" if state == "hold" else "띄울 차례를 기다린다"),
             move("doing", "진행", "하는 중으로 둔다. 세션을 띄우지는 않는다"),
             move("hold", "보류", "풀 때까지 저절로 뜨지 않는다. 도는 세션은 그대로다")]
    if state == "done":
        end = row["end_kind"] or "완료"
        now = _row(f"닫힘 — {repo_state.josa(end, '으로', '로')} 닫음", word="닫힘", on=True, desc=ui.fmt_dt(row["done_at"] or ""))
        return _list("state", [now, _group("다시 열기"), *moves])
    notes = []
    if live:
        rounds = len(tracker.sessions_for(conn, row["id"]))
        notes.append(_note(f"{f'{rounds}회차 ' if rounds else ''}세션이 돌고 있다. 닫아도 세션은 멈추지 않는다", True,
                           ' role="presentation"'))
    if asks:
        notes.append(_note(f"답 안 한 결정 {asks}건은 결정 대기 화면에서 빠진다", True, ' role="presentation"'))
    closes = [_row(f"{repo_state.josa(end, '으로', '로')} 닫기", body={"state": "done", "end": end, "undo_any": "1"}, word="닫힘",
                   desc=next_view.END_WHY[end]) for end in ("완료", "절단")]
    closes.append(_row("인계로 닫기", desc=f"{next_view.END_WHY['인계']}. 후속 등록 칸이 열린다", extra=" data-vp-hand"))
    return _list("state", [*moves, _group("닫기"), *notes, *closes])


def _size_panel(row):
    rows = [_row(f"{s} {tracker.SIZE_LABEL[s]}", body={"set": "size", "size": s}, word=f"{s} {tracker.SIZE_LABEL[s]}",
                 on=row["size"] == s) for s in tracker.SIZES]
    return _list("size", rows) + ("" if row["size"] else _note("한 번 정하면 비울 수는 없다"))


def _prio_panel(row):
    return _list("prio", [_row(tracker.PRIO_LABEL[p], body={"set": "prio", "prio": p}, word=tracker.PRIO_LABEL[p],
                               on=row["prio"] == p, desc=_PRIO_DESC.get(p, "")) for p in tracker.PRIOS])


def _owner_panel(conn, row, live, repo):
    cur = row["owner"] or ""
    said, go = claude_note(conn, row, live=live, repo=repo)
    hint = "" if cur else row["owner_hint"]
    labels = tracker.owner_labels(conn)
    return _list("owner", [_row(labels[o], body={"set": "owner", "owner": o}, word=labels[o], on=cur == o,
                                desc=said if o == "claude" else _OWNER_DESC[o], go=go and o == "claude",
                                chip="제안" if o and o == hint else "") for o in tracker.OWNERS])


def _assignee_panel(row, team):
    cur, people = row["assignee"] or "", team["people"]

    def who(value, name, desc=""):
        return _row(name, body={"set": "assignee", "assignee": value}, word=name, on=cur == value, desc=desc)
    rows = [who("", "없음")]
    if cur and cur not in people:       # 꺼진 사람은 지금 값으로만 보인다 — 다시 고르는 목록에는 없다
        rows.append(_row(f"{cur}(꺼짐)", on=True, off="꺼진 사람이라 다시 고를 수 없다"))
    rows += [who(p, p, "이 사람의 PC 에서만 뜬다") for p in people]
    return _find("assignee", len(rows), _list("assignee", rows))


def _repo_panel(token, st, judged):
    picked, locks, tails, base = st["picked"], st["locks"], st["tails"] or {}, st["base"]

    def pick(key, name, desc, after=None, off=""):
        return _row(name, body=None if off else {"key": key}, word=name if after is None else after, on=key == picked, off=off,
                    desc=desc)
    rows = []
    for j in judged:
        key = j["key"]
        why = " · ".join(repo_pick._why(key, j))
        off = locks.get(key) or ("" if repo_pick.pickable(j) else why)
        desc = j["path"] if j["state"] == "ok" else why
        if j["can_launch"] and tails.get(key):
            desc += f" · {tails[key]}"
        rows.append(pick(key, j["name"], desc, off=off))
    rows.append(pick(repos.NO_REPO, repos.NO_REPO_NAME, repo_pick.NEUTRAL_TAIL, off=locks.get(repos.NO_REPO, "")))
    rows.append(pick("", repo_pick.none_name(base["key"]), repo_pick._none_text(base), after=_repo_word(base["repo"], base["key"]),
                     off=locks.get("", "")))
    live = _note(f"지금 세션은 옮겨 가지 않는다. {repo_pick.live_text(st['live'])}") if st["live"] else ""
    return (live + repo_pick.merge_note(st) + _note(repo_pick.origin_text(st))
            + _find("repo", len(rows), _list("repo", rows)) + repo_pick.mismatch_note(st, judged, token)
            + f'<a class="rk-btn" href="{ui.url("/repos")}">저장소 화면 열기</a>')


def _recent_first(conn, projs):
    """최근에 이슈를 넣은 프로젝트부터(결정 30) — 연결 행에 시각이 없어 넣은 순서(rowid)로 본다. 이슈가 없는 것은 받은 순서 그대로 뒤에."""
    last = dict(conn.execute("SELECT project_id, MAX(rowid) FROM issue_project GROUP BY project_id"))
    return sorted(projs, key=lambda p: -last.get(p["id"], 0))


def _proj_panel(conn, projs, linked):
    ids = {p["id"] for p in linked}
    many = len(ids) > 1
    ordered = _recent_first(conn, projs)

    def one(value, name, on):
        return _row(name, body={"set": "projects", "project_ids": value}, word=name, on=on)
    singles = [one("", "없음", not ids)] + [one(str(p["id"]), p["name"], p["id"] in ids) for p in ordered]
    multis = [_row(p["name"], word=p["name"], on=p["id"] in ids, extra=f' data-id="{p["id"]}"') for p in ordered]
    inner = (f'<div data-vp-one{" hidden" if many else ""}>{_list("proj", singles)}{_group("")}'
             '<button type="button" class="vo" data-vp-more tabindex="-1"><span></span>'
             '<span><span class="n">여러 프로젝트에 넣기</span></span></button></div>'
             f'<div data-vp-many{"" if many else " hidden"}>{_list("proj", multis, many=True)}'
             f'<button type="button" class="btn sm" data-vp-save data-body="{_js({"set": "projects"})}"'
             + ui.tip("고른 대로 저장 — 프로젝트 연결을 이 묶음으로 바꾼다") + '>고른 대로 저장</button></div>')
    return _find("proj", len(singles), inner)


def _kind_panel(row):
    kinds = [tracker.CHAT_KIND] if tracker.is_chat(row) else tracker.TASK_KINDS
    maint = 1 if row["maint"] else 0
    rows = [_row(_kind_word(k, 0), body={"set": "kind", "kind": k}, word=_kind_word(k, maint), on=row["kind"] == k) for k in kinds]
    rows.append(_group("유지보수 표기"))
    rows += [_row(name, body={"set": "maint", "maint": str(m)}, word=_kind_word(row["kind"], m), on=maint == m)
             for m, name in ((0, "표기 없음"), (1, "유지보수"))]
    return _list("kind", rows)


def panels(conn, row, *, token, team, projs, linked, repo, judged, live, asks) -> dict:
    """값마다의 판 속 `{열쇠: HTML}` — `assignee` 는 팀 이슈만, `proj` 는 프로젝트가 있는 설치만, `repo` 는 저장소를 쟀을 때만 있다.
    `row` 는 `tracker.get` 의 행, `team` 은 `issues._team_side`, `repo`·`judged` 는 `issues.repo_facts`, `live` 는
    `sessguard.live_bound`, `asks` 는 답 안 한 결정 수."""
    import issues     # 함수 안 — issues 가 이 모듈을 싣는다. 가드의 값 꼴은 서버가 견주는 함수 그대로다
    iid = row["id"]
    on_team = bool(team) and team["people"] is not None

    def seen(*names):
        return {"seen": json.dumps(issues._side_vals(conn, row, names), ensure_ascii=False)}
    parts = [("state", "state", {"was": row["state"]}, _state_panel(conn, row, live, asks)),
             ("size", "set", seen("size"), _size_panel(row)),
             ("prio", "set", seen("prio"), _prio_panel(row)),
             ("owner", "set", seen("owner"), _owner_panel(conn, row, live, repo))]
    if on_team:
        parts.append(("assignee", "set", seen("assignee"), _assignee_panel(row, team)))
    if repo is not None:
        parts.append(("repo", "repo", {"was": repo["picked"]}, _repo_panel(token, repo, judged)))
    if projs:
        parts.append(("proj", "set", seen("projects"), _proj_panel(conn, projs, linked)))
    tag_note = _note("저장소 태그(repo:)도 여기 든다. 저장소는 저장소 값에서 고른다")
    parts += [("kind", "set", seen("kind", "maint"), _kind_panel(row)),
              ("tags", "set", seen("tags"), _form("tags", ("tags",), _input("태그 — 쉼표로 나눈다", "text", "tags", row["tags"]), tag_note)),
              ("dates", "set", seen("due", "promised"),
               _form("dates", ("due", "promised"),
                     _input("마감", "date", "due", row["due"]) + _input("약속일", "date", "promised", row["promised"])))]
    out = {}
    for key, path, guard, inner in parts:
        foot = _note(_TEAM_BY_KEY.get(key, _TEAM)) if on_team else ""
        out[key] = (f'<div class="vp-in" data-vp-url="{ui.url(f"/issues/{iid}/{path}")}" data-vp-guard="{_js(guard)}"'
                    f' data-vp-key="{key}" data-vp-name="{NAMES[key]}">{inner}{foot}</div>')
    return out
