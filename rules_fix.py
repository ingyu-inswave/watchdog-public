"""규칙 화면의 맡기기 알맹이(이슈 #20293 판 2) — 맡기기 이슈의 글(표지·제목·본문·미리 채우는 글)과 자리(이슈 저장소)를 정한다.

화면은 파일을 바꾸지 않는다. 이 모듈도 규칙 파일을 쓰지 않고, 사람이 「맡기기」를 눌렀을 때 만들 이슈의 꼴만 짓는다
(만들기는 작업 5 의 `handle_post` 가 `issues.create_core` 로 한다).

- 주인은 판 1 재기 결과(`rules.cached`)의 줄 `owner` 에서만 읽는다 — 폼이 준 주인을 믿지 않는다(설계 빈 곳 15). 꾸민 폼이
  남의 저장소에 이슈를 만들지 못하고, git 을 다시 돌리지 않는다.
- 저장소 키 리터럴을 적지 않는다(설계 빈 곳 2, 새 핵심 파일 그물 `tests/test_layer_boundary.py`). 홈 설정 저장소는 공통 몫
  글로벌 겹의 글로벌 `CLAUDE.md` 줄 주인으로, 메모리 자리의 저장소는 그 메모리 폴더 목차 줄의 주인으로 찾는다.
- 표지 `<!-- rules:<kind> path=<경로> problem=<종류|-> -->` 의 경로는 재기 결과의 `fixpath`(파일 줄은 `src` 또는 `path`)다.
  화면의 「맡김」(작업 8)도 같은 `fixpath` 로 짝을 맞춘다 — 둘이 다른 경로를 쓰면 맡긴 이슈가 화면에 안 붙는다.
"""
import os
import re
import sqlite3
import urllib.parse

import rules
import scope

PATH = "/rules/fix"
TAG = "from:rules"
KINDS = ("fix", "add", "audit")
PLACES = ("auto", "repo", "sub", "memory", "global")
PLACES_OUTSIDE = ("auto", "global")            # 저장소 아닌 범위(전체·저장소 없음·안 정함)에서 고를 수 있는 자리(빈 곳 6)
PLACE_LABEL = {"auto": "세션이 정한다 — 재사용 범위 기준", "repo": "저장소 규칙", "sub": "하위 폴더 규칙",
               "memory": "프로젝트 메모리", "global": "글로벌 규칙"}
KIND_NAME = {"over": "상한 넘음", "near": "상한 가까움", "memidx": "메모리 목차 한도", "memnear": "메모리 목차 목표 넘음",
             "link": "끊긴 링크", "orphan": "목차 밖 메모리", "missing": "빠진 저장소 규칙", "unread": "읽지 못하는 파일",
             "drift": "팀 규칙 배포 어긋남"}
HISTORY_LINE = "규칙의 의도를 바꾸면 git log 와 메모리로 이력을 먼저 본다."
AUDIT_LAYERS = ("global", "team", "linked", "repo", "mem", "sub")     # 점검이 세는 겹 — 스킬·머지 게이트는 안 센다(빈 곳 14)
HEAD_LINE = {"fix": "규칙 화면에서 맡긴 고치기다.", "add": "규칙 화면에서 맡긴 새 규칙이다.",
             "audit": "규칙 화면에서 맡긴 점검이다. 리포트만 내고 규칙 파일을 고치지 않는다."}
_MARK = re.compile(r"\A\s*<!-- rules:(fix|add|audit) path=(\S*) problem=(\S*) -->")
_NOTHING = "아무것도 만들지 않았다"


class Refuse(Exception):
    """맡기기를 거절한다 — `code` 는 HTTP 상태(400 칸·404 재기에서 못 찾음·409 맡길 곳 없음), `text` 는 사람 말."""

    def __init__(self, code, text):
        super().__init__(text)
        self.code, self.text = code, text


# ── 표지 ──────────────────────────────────────────────────────────────

def fixpath(p):
    """문제의 맡기기 표지 경로 — 재기(`rules._problems`)가 정한다. near 묶음은 None(묶음 안 파일 줄이 맡긴다)."""
    return p.get("fixpath")


def row_fixpath(row):
    """파일 줄의 맡기기 표지 경로 — 팀 규칙 줄은 배포본이 아니라 원문 `src`, 그 밖은 줄 `path`(`rules._problems` 와 같은 규칙).
    화면의 「맡김」(작업 8)이 이 경로로 짝을 맞추므로, 폼이 어느 경로를 보냈든 표지는 이것으로 짓는다."""
    return row["src"] if row["kind"] == "team" else row["path"]


def kind_name(p):
    """문제 종류의 사람 이름 — 읽지 못하는 파일(`missing`, id `unread:`)은 빠진 저장소 규칙과 가른다."""
    if p["kind"] == "missing" and str(p.get("id", "")).startswith("unread:"):
        return KIND_NAME["unread"]
    return KIND_NAME.get(p["kind"], p["kind"])


def marker(kind, path, problem):
    """본문 첫 줄의 기계가 읽는 표지 — 경로는 `quote(safe="/~")`(빈 곳 3), 종류가 없으면 `-`."""
    return f"<!-- rules:{kind} path={urllib.parse.quote(path or '', safe='/~')} problem={problem or '-'} -->"


def parse_marker(body):
    """`(kind, 경로, 종류)` — 본문 첫 줄(앞 공백은 건너뜀)이 표지가 아니면 None. 종류 `-` 는 빈 글로."""
    m = _MARK.match(body or "")
    if not m:
        return None
    return m.group(1), urllib.parse.unquote(m.group(2)), "" if m.group(3) == "-" else m.group(3)


# ── 미리 채우는 글 ────────────────────────────────────────────────────

def prefill(p, row, part, lim):
    """맡기기 글 칸에 미리 채우는 글(설계 4.2 표 + 빈 곳 12). 살필 것(상한 가까움·메모리 목차 목표 넘음)과 파일 줄(`p` None)은
    비운다 — 무엇을 할지는 사람이 적는다."""
    if p is None:
        return ""
    f = p.get("path") or fixpath(p)
    kind = p["kind"]
    if kind == "over":
        return f"{f} 이 {row['chars']:,}/{row['limit']:,}자다. 의미 단위로 SOT 를 나눠 상한 밑으로 줄인다."
    if kind == "memidx":
        return (f"목차가 {row['chars']:,}자(UTF-16)라 끝 {len(row['lost'])}줄이 안 실린다. "
                f"닫힌 항목을 MEMORY-archive.md 로 옮겨 {lim['target']}% 밑으로 줄인다.")
    if kind == "link":
        return f"{f} {p['line']}행 링크 {p['target']} 이 없다. 옮긴 자리를 찾아 고치거나 링크를 걷는다."
    if kind == "orphan":
        names = p.get("orphans") or []
        return "\n".join([f"목차에 없는 메모리 {len(names)}개를 목차에 걸거나 지운다."] + [f"- {n}" for n in names])
    if kind == "missing":
        if str(p.get("id", "")).startswith("unread:"):
            return f"{f} 을 읽지 못해 세션에 안 실린다. 끊긴 심링크나 권한을 고친다."
        return f"{part['name']} 에 최상위 저장소 규칙이 없다. 들일 규칙을 정한다."
    if kind == "drift":
        return "팀 규칙 배포본이 저장소 원문과 다르다. 배포를 다시 한다."
    return ""


def audit_files(got):
    """점검이 읽을 규칙 파일 경로 — 그 몫(공통 + 저장소)의 `AUDIT_LAYERS` 겹 줄, 「글로벌과 같은 파일」 줄과 같은 경로는 한 번."""
    out = []
    for part in _parts(got):
        for L in part["layers"]:
            if L["id"] not in AUDIT_LAYERS:
                continue
            for r in L["rows"]:
                if not r.get("same") and r["path"] not in out:
                    out.append(r["path"])
    return out


def audit_prefill(got):
    """점검 맡기기 글 칸에 미리 채우는 글(시안 판단 35) — 빈 칸이면 늘 꺼진 단추가 되니 채워 둔다."""
    n = len(audit_files(got))
    tail = f"규칙 파일 {n}개를 읽고 겹친 것, 서로 어긋난 것, 낡은 사실을 리포트로 낸다. 고치지는 않는다."
    if got.get("repo"):
        return f"{got['repo']['name']} 에서 뜬 세션에 실리는 {tail}"
    return f"어느 저장소에서 뜬 세션에나 실리는 공통 {tail}"


# ── 범위·주인 ─────────────────────────────────────────────────────────

def scope_of(word):
    """폼의 범위 낱말 → `(알아들었나, 범위 키)`. 등록 키는 `rules.registry()` 로 푼다 — 판 1 재기와 같은 표(빈 곳 16)."""
    import repos
    if word == scope.ALL:
        return True, None
    if word == scope.NONE:
        return True, repos.NO_REPO
    if word == scope.UNDECIDED:
        return True, ""
    if word and word in rules.registry():
        return True, word
    return False, None


def repo_name(key):
    """저장소 키 → 사람이 읽는 이름(머지 큐·범위 고르개와 같은 이름)."""
    return scope.name(key)


def _parts(got):
    return [x for x in (got.get("common"), got.get("repo")) if x]


def _layer(part, lid):
    return next((L for L in part["layers"] if L["id"] == lid), None) if part else None


def _row_by(part, path, *, src=False):
    """몫의 겹 줄 가운데 `path`(`src` 면 팀 규칙 원문 경로도) 가 맞는 첫 줄."""
    for L in part["layers"]:
        for r in L["rows"]:
            if r["path"] == path or (src and r.get("src") == path):
                return r
    return None


def global_owner(got):
    """홈 설정 저장소 키 — 공통 몫 글로벌 겹의 글로벌 `CLAUDE.md` 줄 주인. 줄이 없거나 등록 밖이면 None(빈 곳 2)."""
    g = _layer(got.get("common"), "global")
    row = next((r for r in g["rows"] if r["kind"] == "global"), None) if g else None
    return row["owner"] if row else None


def _global_path(got):
    g = _layer(got.get("common"), "global")
    row = next((r for r in g["rows"] if r["kind"] == "global"), None) if g else None
    return row["path"] if row else ""


def find(got, path, problem):
    """`(몫, 문제 | None, 줄 | None)` — 재기 결과에서 맡기기 대상을 찾는다. 못 찾으면 None.

    `problem` 이 있으면 표지 경로와 종류가 맞는 문제(줄은 문제 `path` 의 줄). near 묶음은 표지 경로가 없어 묶음 안 파일 줄
    경로로 찾는다(빈 곳 18). `problem` 이 비면 `path` 나 팀 규칙 원문 경로 `src` 가 맞는 파일 줄."""
    if not path:
        return None
    for part in _parts(got):
        if problem == "near":
            row = _row_by(part, path, src=True)
            for p in part["problems"]:
                if p["kind"] == "near" and row and row["path"] in (p.get("paths") or ()):
                    return part, p, row
        elif problem:
            for p in part["problems"]:
                if fixpath(p) == path and p["kind"] == problem:
                    return part, p, (_row_by(part, p["path"]) if p.get("path") else None)
        else:
            row = _row_by(part, path, src=True)
            if row:
                return part, None, row
    return None


def owner_for(got, part, p, row):
    """맡길 이슈 저장소 — 줄 주인이 먼저. 빠진 저장소 규칙은 그 저장소, 목차 밖 메모리는 그 메모리 목차 줄 주인(목차가 없으면
    홈 설정 저장소). 그 밖은 None(등록 밖 — 보기만 한다)."""
    if row and row.get("owner"):
        return row["owner"]
    if p is None:
        return None
    if p["kind"] == "missing" and p.get("id") == "missing":
        return part["key"] or None
    if p["kind"] == "orphan":
        for q in _parts(got):
            for L in q["layers"]:
                if (L.get("mem") or {}).get("dir") == p.get("dir"):
                    r = next((r for r in L["rows"] if r["unit"] == "u16"), None)
                    if r:
                        return r["owner"]
        return global_owner(got)
    return None


def _root(key):
    """등록 저장소 뿌리의 `~` 꼴."""
    spec = rules.registry().get(key)
    if spec is None:                # 캐시 결과가 그새 등록에서 빠진 저장소를 가리킨다 — 500 이 아니라 다시 읽기를 권한다
        raise Refuse(404, "지금 잰 값의 저장소가 등록에서 빠졌다 — 다시 읽기를 하고 맡겨라")
    return rules.tilde(spec["path"], rules.paths()["home"])


def _check_place(got, place):
    if place not in PLACES:
        raise Refuse(400, f"모르는 자리다 — {_NOTHING}")
    if not got.get("repo") and place not in PLACES_OUTSIDE:
        raise Refuse(400, f"이 범위에서는 고를 수 없는 자리다 — {_NOTHING}")


def add_owner(got, place):
    """「규칙 추가」 자리의 이슈 저장소(설계 4.2 「이슈 저장소」) — 주인을 모르면 None(고르개가 그 자리를 끈다, 빈 곳 17)."""
    _check_place(got, place)
    repo = got.get("repo")
    if not repo or place == "global":
        return global_owner(got)
    if place == "repo":
        top = _layer(repo, "repo")
        return top["rows"][0]["owner"] if top and top["rows"] else repo["key"]
    if place == "memory":
        mem = _layer(repo, "mem")
        r = next((r for r in mem["rows"] if r["unit"] == "u16"), None) if mem else None
        return r["owner"] if r else global_owner(got)
    return repo["key"]                      # sub·auto — 보는 저장소


def add_path(got, place, folder):
    """「규칙 추가」 표지 경로 — 저장소 규칙 파일, 하위 폴더 규칙 자리, 메모리 폴더, 글로벌 규칙 파일, 보는 저장소 뿌리."""
    _check_place(got, place)
    repo = got.get("repo")
    if place == "global":
        return _global_path(got)
    if not repo:
        return ""                           # 밖 범위의 auto
    root = _root(repo["key"])
    if place == "repo":
        top = _layer(repo, "repo")
        return top["rows"][0]["path"] if top and top["rows"] else f"{root}/CLAUDE.md"
    if place == "sub":
        bits = [b for b in (folder or "").split("/") if b]
        if ".." in bits:
            raise Refuse(400, f"폴더에 .. 을 쓸 수 없다 — {_NOTHING}")
        if not bits:
            raise Refuse(400, f"하위 폴더가 비었다 — {_NOTHING}")
        return f"{root}/{'/'.join(bits)}/CLAUDE.md"
    if place == "memory":
        mem = _layer(repo, "mem")
        return (mem.get("mem") or {}).get("dir", "") if mem else ""
    return root                             # auto


# ── 이슈 꼴 ──────────────────────────────────────────────────────────

def _short(row, path):
    """제목의 짧은 경로 — 줄의 주인 저장소 안 상대 경로, 없으면 표지 경로의 마지막 두 마디(빈 곳 13)."""
    if row and row.get("rel"):
        return row["rel"]
    return "/".join([b for b in path.split("/") if b][-2:])


def _seen_name(got):
    return got["repo"]["name"] if got.get("repo") else scope.name(got.get("scope"))


def same_problems(part, p):
    """`p` 와 표지 짝 `(fixpath, 종류)` 가 같은 그 몫의 문제 모두(재기 차례). 표지가 그 짝이라 이슈 하나가 그 파일의 같은 종류
    문제를 다 맡는다(화면 「맡김」도 모두에 선다) — 본문 사실 줄도 모두 적는다. 표지 경로가 없는 near 묶음은 `p` 하나."""
    if p is None:
        return []
    fp = fixpath(p)
    if fp is None:
        return [p]
    return [q for q in part["problems"] if fixpath(q) == fp and q["kind"] == p["kind"]]


def fix_title(p, row, path):
    """고치기 이슈 제목 — 짧은 경로 + 문제 종류 이름(파일 줄이면 종류 없음). 화면의 「이슈가 생긴다」 귀띔(작업 8)과 서버가
    이 하나를 쓴다."""
    return f"규칙 고치기: {_short(row, path)}" + (f" {kind_name(p)}" if p else "")


def audit_target(got):
    """점검 맡기기의 `(이슈 저장소, 제목)` — 보는 저장소, 저장소 밖 범위면 홈 설정 저장소와 「공통」. 화면과 서버가 같이 쓴다."""
    repo = got.get("repo")
    return (repo["key"] if repo else global_owner(got)), f"규칙 점검: {repo['name'] if repo else '공통'}"


def _body(kind, path, problem, facts, text):
    lines = [marker(kind, path, problem), HEAD_LINE[kind], ""] + facts + ["", "## 사람 글", text.strip(), "", HISTORY_LINE]
    return "\n".join(lines) + "\n"


def plan(kind, got, *, path, problem, place, folder, text):
    """맡기기 이슈 꼴 `{"repo", "title", "body", "path", "problem"}` — 거절은 `Refuse`. 글이 비었는지는 부르는 쪽이 본다."""
    if kind not in KINDS:
        raise Refuse(400, f"모르는 맡기기다 — {_NOTHING}")
    facts = []
    if kind == "fix":
        hit = find(got, path, problem)
        if hit is None:
            raise Refuse(404, "지금 잰 값에서 그 파일을 찾지 못했다 — 다시 읽기를 하고 맡겨라")
        part, p, row = hit
        if row is not None and (p is None or p["kind"] == "near"):
            path = row_fixpath(row)         # 파일 줄 — 폼 경로(배포본·원문 어느 쪽이든)가 아니라 잰 줄에서 표지를 짓는다
        owner = owner_for(got, part, p, row)
        if owner is None:
            raise Refuse(409, "등록 밖 저장소의 파일이라 맡길 곳이 없다 — 보기만 한다")
        title = fix_title(p, row, path)
        facts.append(f"- 파일: {path}(주인 {repo_name(owner)})")
        if row and row["kind"] == "team" and row["path"] != path:
            facts.append(f"- 배포본 {row['path']}")
        facts += [f"- 문제: {kind_name(q)} — {q['title']} · {q['sub']}" + (f" · 대상 {q['target']}" if q.get("target") else "")
                  for q in same_problems(part, p)]
        problem = problem or ""
    elif kind == "add":
        owner = add_owner(got, place)
        path = add_path(got, place, folder)
        if owner is None:
            raise Refuse(409, f"주인 저장소를 모른다 — {_NOTHING}")
        title = "규칙 추가: " + " ".join(text.split())[:30]
        facts.append(f"- 둘 자리: {PLACE_LABEL[place]}" + (f" · {path}" if path else ""))
        if place == "auto":
            facts.append("- 자리는 재사용 범위 기준으로 정하고, 다른 저장소 몫이면 그 저장소 이슈로 넘긴다")
        problem = ""
    else:
        repo = got.get("repo")
        owner, title = audit_target(got)
        path = _root(repo["key"]) if repo else os.path.dirname(_global_path(got))
        if owner is None:
            raise Refuse(409, f"주인 저장소를 모른다 — {_NOTHING}")
        problem = ""
    facts.append(f"- 보는 저장소: {_seen_name(got)}")
    if kind == "audit":
        files = audit_files(got)
        facts.append(f"- 점검할 규칙 파일 {len(files)}개:")
        facts += [f"  - {f}" for f in files]
    return {"repo": owner, "title": title, "body": _body(kind, path, problem, facts, text), "path": path,
            "problem": problem}


# ── 「맡김」 읽기 ─────────────────────────────────────────────────────

def marks(conn):
    """`from:rules` 태그 이슈의 고치기 표지 → `{"open": {(경로, 종류): 이슈}, "done": {(경로, 종류): [이슈…]}}`.

    열린 것(open·doing·hold)은 나중 번호가 이긴다. 닫힌 것은 「같은 문제를 고친 이슈」 줄 몫이라 모두 모은다(제목은 안 본다)."""
    out = {"open": {}, "done": {}}
    rows = conn.execute("SELECT id, body, state FROM issue_task WHERE (','||tags||',') LIKE ? ORDER BY id",
                        (f"%,{TAG},%",)).fetchall()
    for iid, body, state in rows:
        got = parse_marker(body)
        if not got or got[0] != "fix":
            continue
        key = (got[1], got[2])
        if state == "done":
            out["done"].setdefault(key, []).append(iid)
        else:
            out["open"][key] = iid
    return out


def marks_safe():
    """`marks` 를 새 연결로 — DB 를 못 열거나 읽지 못하면 빈 두 사전(화면이 「맡김」만 빼고 그린다)."""
    import tracker
    try:
        conn = tracker.connect()
    except sqlite3.Error:
        return {"open": {}, "done": {}}
    try:
        return marks(conn)
    except sqlite3.Error:
        return {"open": {}, "done": {}}
    finally:
        conn.close()


# ── 맡기기 POST ───────────────────────────────────────────────────────

def handle_post(form):
    """`POST /rules/fix` 본문(토큰은 라우트가 잰다) → `(코드, 답 사전)`.

    차례: 칸 → 범위 → 재기 결과(`rules.cached`) → `plan` → 저장소 확인(`newissue._repo_tags`, 못 띄우는 저장소면 만들기 전에
    거절) → `issues.create_core` → 설정 `rules.fix_launch` 가 「띄운다」면 `launch_new`(점검은 조사 모드). 같은 표지의 열린 이슈가
    있어도 거절하지 않는다(설계 빈 곳 9) — 화면이 「맡김」으로 막고, 서버는 꾸민 폼을 막지 않아도 이슈 하나가 느는 데 그친다."""
    import defaults
    import issues
    import newissue
    import repo_pick
    import repos
    import tracker

    def f(k):
        return ((form.get(k) or [""])[0] or "").strip()
    kind, text = f("kind"), f("text")
    if kind not in KINDS:
        return 400, {"ok": False, "error": f"모르는 맡기기다 — {_NOTHING}"}
    if not text:
        return 400, {"ok": False, "error": f"글이 비었다 — {_NOTHING}"}
    ok, key = scope_of(f("repo"))
    if not ok:
        return 400, {"ok": False, "error": f"모르는 저장소다 — {_NOTHING}"}
    try:
        got = rules.cached(key)[0]
        out = plan(kind, got, path=f("path"), problem=f("problem"), place=f("place"), folder=f("folder"), text=text)
        if not out["repo"]:
            raise Refuse(409, f"이슈를 둘 저장소를 모른다 — {_NOTHING}")
    except Refuse as e:
        return e.code, {"ok": False, "error": e.text}
    try:
        conn = tracker.connect()
        try:
            launch = defaults.load(conn, "rules")["rules.fix_launch"] == "launch"
            try:
                tags = newissue._repo_tags(conn, out["repo"], launches=launch)
            except repos.PickRefused as e:
                return e.code, {"ok": False, "error": repo_pick.refusal_text(e, _NOTHING)}
            form2 = {"title": [out["title"]], "body": [out["body"]], "tags": [tracker.norm_tags(f"{tags},{TAG}")]}
            iid, why, _hint = issues.create_core(conn, form2, src_detail="규칙 화면", repo=out["repo"])
            if why:
                return 400, {"ok": False, "error": why}
            if not iid:
                return 500, {"ok": False, "error": "이슈를 만들지 못했다 — 등록 기본값(크기)을 확인해라"}
            res = {"ok": True, "issue": iid, "repo": out["repo"], "repo_name": repo_name(out["repo"]), "title": out["title"],
                   "launched": False, "queued": not launch, "why": "", "loc": issues.detail_loc(iid, "/rules")}
            if launch:
                got_l = issues.launch_new(conn, iid, back="/rules", mode="probe" if kind == "audit" else None)
                res.update(launched=got_l.launched, why="" if got_l.launched else got_l.why, **({"waiting": True} if got_l.waiting else {}))
            return 200, res
        finally:
            conn.close()
    except sqlite3.Error as e:
        return 500, {"ok": False, "error": f"DB 오류 — {e}"}
