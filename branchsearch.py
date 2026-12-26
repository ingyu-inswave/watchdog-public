"""브랜치·워크트리 변경분 검색 쪽(이슈 #1722, 설계 `specs/2026-11-13-branch-search-1722-design.md` D1·D7·D11).

검색 경로다 — 목록과 슬롯을 읽기만 한다. 짓는 쪽은 색인기 원천 `changes` 다(`tests/test_talk.py` 그물이 그 모듈의
import 를 막는다 — 독스트링에도 그 모듈 이름에 점을 붙여 적지 마라).

자리는 `config.SEARCH_DIR/changes/` 다. 목록 `manifest.json` 은 칸 다섯(`built`·`slots`·`over`·`pending`·`retired`)이고,
슬롯 디렉터리는 그 아래 `<b|w>-<이름 조각>-<서명 앞 12자>` 다. 목록은 색인기가 임시 파일에 쓰고 `os.replace` 로 바꿔
걸므로 읽는 쪽은 늘 온전한 한 판을 본다.
"""
import hashlib
import json
import os
import urllib.parse
from typing import NamedTuple

import codecache
import codeview
import config
import search
import textindex

CHANGES_DIR = "changes"
MANIFEST = "manifest.json"
SOURCE = "changes"
BRANCH_SUB = "edge-changes"        # 이름 항목 갈래·거르기 짝(D8) — 이름 원천 표의 갈래 이름과 같은 글자
MISSING = "브랜치 변경분 자리가 없다"


def changes_dir():
    """슬롯과 목록의 자리 — 부를 때 `config.SEARCH_DIR` 를 읽는다(시험이 바꿔 끼운다)."""
    return os.path.join(config.SEARCH_DIR, CHANGES_DIR)


def manifest_path():
    return os.path.join(changes_dir(), MANIFEST)


class Manifest(NamedTuple):
    built: float
    slots: tuple           # 슬롯 dict(D1)
    over: tuple            # 안 본 곳(`cap`·`no-base`·`link`)
    pending: tuple         # 아직 못 모은 곳 `{kind, label}`
    retired: tuple         # 목록에서 빠진 슬롯 `{slot, at}`
    files: dict            # {슬롯 이름: {경로: 파일 dict}}


_LOADED = [None]           # ((경로, st_ino, st_mtime_ns, st_size), Manifest) — 질의마다 다시 풀지 않는다


def load_manifest():
    """지금 걸린 목록 또는 None(파일이 없거나 JSON 이 깨졌다). 파일이 그대로면(같은 inode·mtime·크기) 지난 객체를
    그대로 낸다 — 호출자는 고치지 않는다."""
    path = manifest_path()
    try:
        st = os.stat(path)
    except OSError:
        return None
    key = (path, st.st_ino, st.st_mtime_ns, st.st_size)
    hit = _LOADED[0]
    if hit is not None and hit[0] == key:
        return hit[1]
    try:
        with open(path, encoding="utf-8") as f:
            raw = json.load(f)
        slots = tuple(raw.get("slots") or ())
        m = Manifest(float(raw.get("built") or 0), slots, tuple(raw.get("over") or ()),
                     tuple(raw.get("pending") or ()), tuple(raw.get("retired") or ()),
                     {s["slot"]: {f["path"]: f for f in s.get("files") or ()} for s in slots})
    except (OSError, ValueError, TypeError, KeyError, AttributeError):
        return None
    _LOADED[0] = (key, m)
    return m


# ── 찾기(D7) ─────────────────────────────────────────────────────────────────
#
# 검색 경로다 — 목록 읽기(`load_manifest`)·원천 상태 읽기(`textindex.status`)·rg(`codecache.grep_ranked`)만 한다. git 을
# 부르지 않으므로 브랜치 하나가 지워져도 질의가 실패하지 않는다.

def line_key(path, text):
    """줄 행 열쇠 `b:<저장소 경로>:<앞뒤 공백을 뗀 줄 글자의 sha1 앞 12자>`(시안 B28). 슬롯·커밋·줄 번호를 넣지 않아 브랜치가
    커밋을 더하거나 워크트리를 고쳐도 같은 줄의 연 것 기록이 이어진다. ⚠ 해시 함수·꼴을 바꾸면 지난 기록과 끊긴다."""
    return f"b:{path}:{hashlib.sha1(text.strip().encode('utf-8')).hexdigest()[:12]}"


def file_key(path):
    """파일 이름 행 열쇠 `bf:<저장소 경로>`(D8)."""
    return f"bf:{path}"


def short_ref(ref):
    """`refs/heads/x` → `x`, `refs/remotes/origin/x` → `origin/x`. None 은 None."""
    if ref is None:
        return None
    for head in ("refs/heads/", "refs/remotes/"):
        if ref.startswith(head):
            return ref[len(head):]
    return ref


def place_href(slot, path, line=None, q="", extra=None):
    """자리가 여는 곳(D10 표). 브랜치는 커밋으로 박은 코드 화면(브랜치가 움직여도 산다), 브랜치를 잡은 워크트리는 그 브랜치
    이름의 코드 화면(작업 트리 모드), detached 워크트리는 워크트리 화면의 그 파일(줄·질의 없이). `line` 이 None 이면
    `#L` 을 붙이지 않는다(파일 이름 행)."""
    if slot["kind"] == "worktree" and not slot.get("ref"):
        return "/live/" + urllib.parse.quote(slot["dir"], safe="") + "/f/" + urllib.parse.quote(path)
    ref = short_ref(slot["ref"]) if slot["kind"] == "worktree" else slot["sha"]
    u = codeview.url("edge", ref, "blob", path, q=q, **(extra or {}))
    return u + (f"#L{line}" if line is not None else "")


def _when(slot, path, man):
    """대표 자리를 가르는 시각 — 브랜치는 슬롯(끝 커밋) 시각, 워크트리는 그 파일의 수정 시각."""
    if slot["kind"] == "worktree":
        f = (man.files.get(slot["slot"]) or {}).get(path) or {}
        if f.get("mtime") is not None:
            return f["mtime"]
    return slot.get("when")


def place(slot, path, man, line=None, q="", extra=None):
    """행의 자리 하나(시안 B21·B42) — 그 자리의 줄 번호와 링크."""
    return {"label": slot["label"], "kind": slot["kind"], "aliases": list(slot.get("aliases") or ()),
            "sha": slot.get("sha"), "ref": slot.get("ref"), "dir": slot.get("dir"), "line": line,
            "when": _when(slot, path, man), "href": place_href(slot, path, line, q, extra)}


def place_order(p):
    """대표 자리 차례 — 미커밋 > 로컬(`refs/heads/`) > 원격, 같으면 최근 것."""
    if p["kind"] == "worktree":
        rank = 0
    elif (p.get("ref") or "").startswith("refs/heads/"):
        rank = 1
    else:
        rank = 2
    return rank, -(p.get("when") or 0)


class State(NamedTuple):
    state: str                     # building(목록 없음) · ready · stale(목록은 있고 원천의 마지막 회차가 실패했다)
    manifest: object               # Manifest 또는 None


def state():
    man = load_manifest()
    if man is None:
        return State("building", None)
    src = (textindex.status().get("sources") or {}).get(SOURCE) or {}
    return State("stale" if src.get("error") else "ready", man)


def note(st, retry=None):
    """브랜치 조각의 `note`(D7) — 화면이 「처음 모으는 중」·「맞는 줄 없음」·「마지막 모으기 실패」 를 가르는 재료.
    `retry` 는 0줄 대안(끝 문장부호 떼기·낱말 줄)을 썼을 때의 안내(`search.code_grep` 의 note)다."""
    man = st.manifest
    searched = {"branch": 0, "worktree": 0}
    for s in (man.slots if man else ()):
        if s.get("kind") in searched:
            searched[s["kind"]] += 1
    return {"kind": "branch", "state": st.state, "built": man.built if man else None, "searched": searched,
            "over": list(man.over) if man else [], "pending": list(man.pending) if man else [], "retry": retry}


def grep_slots(man, q, limit, head=None, partial=False, err=None, **kw):
    """목록에 걸린 슬롯들을 한 번의 rg 로 → 히트 `(슬롯/저장소 경로, 줄, 글, spans)`. 꼴은 `search._grep_latest` 를
    따른다(`search.code_grep` 의 `runner`). 등급·경로 칸·상한은 저장소 경로로(`codecache.grep_ranked` 의 `targets`),
    무시 규칙은 읽지 않는다 — 슬롯에 든 것은 색인기가 고른 것이고 브랜치가 바꾼 `.ignore` 도 사본으로 들어 있다.
    develop 갈래가 늘 빼는 것(`search._text_excludes`)은 걸지 않는다(D7 — 브랜치 쪽 agent-win 은 모은다).

    대상은 디스크에 있는 슬롯만이다 — 목록을 읽은 뒤 회차가 그 슬롯을 `retired` 로 빼도 디렉터리는 10분 남지만, 사라진
    디렉터리를 rg 에 주면 「No such file」 로 rc 2 가 된다. 빈 줄 히트(정규식 `^`·`.*` 가 슬롯의 채움 줄에 맞은 것)는
    버린다. `head` 는 쓰지 않는다(서명을 맞춘 자리)."""
    scope = codecache.path_scope(kw.pop("globs", None))
    if scope is not None and scope.error:
        if err is not None:
            err.append(scope.error)
        return []
    root = changes_dir()
    targets = [s["slot"] for s in man.slots if os.path.isdir(os.path.join(root, s["slot"]))]
    res = codecache.grep_ranked(root, q, limit=limit, targets=targets, scope=scope, no_ignore=True,
                                cancel=search._cancel_event(), partial=partial, missing=MISSING, **kw)
    if err is not None and res.error:
        err.append(res.error)
    if res.cancelled and not partial:
        raise search.Cancelled()
    return [h for h in res.hits if h[2].strip()]


class Line(NamedTuple):
    path: str                      # 저장소 경로
    text: str                      # 대표 자리의 줄 글자
    spans: tuple                   # 대표 자리의 매치 자리
    places: list                   # 자리 목록 — 대표가 맨 앞


def fold(hits, man, q="", extra=None):
    """받은 줄을 (저장소 경로, 앞뒤 공백을 뗀 줄 글자)로 묶어 한 행으로 접는다(시안 B6). 묶음 차례는 히트 차례(등급)
    그대로이고, 자리는 `place_order` 로 세운다. 목록에 없는 슬롯의 히트·빈 줄은 버린다."""
    by_slot = {s["slot"]: s for s in man.slots}
    groups, order = {}, []
    for sp, n, text, spans in hits:
        slot_name, _, path = sp.partition("/")
        slot = by_slot.get(slot_name)
        if slot is None or not path or not text.strip():
            continue
        k = (path, text.strip())
        if k not in groups:
            groups[k] = []
            order.append(k)
        groups[k].append((place(slot, path, man, n, q, extra), text, spans))
    out = []
    for k in order:
        got = sorted(groups[k], key=lambda x: place_order(x[0]))
        out.append(Line(k[0], got[0][1], got[0][2], [p for p, _t, _s in got]))
    return out


def link_extra(opts):
    """코드 화면으로 넘기는 손잡이(`g`·`c`·`w`·`mode`) — develop 코드 갈래(`searchstream._code`)의 `extra` 와 같은 꼴."""
    o = opts or {}
    scope = codecache.path_scope(o.get("globs"))
    return {"mode": "re" if o.get("regex") else "", "g": ",".join(scope.globs) if scope else "",
            "c": o.get("case") if o.get("case") in ("s", "i") else "", "w": "1" if o.get("word") else ""}


def find(text, *, limit, opts=None, exact=False, anno=False):
    """질의 하나 → `(State, [Line], 찾은 말, retry, error)`. 질의 꼴은 develop 코드 갈래와 같다 — 애너테이션 `@` 되붙이기,
    0줄이면 끝 문장부호 떼기와 낱말 줄(`search.code_grep`, 찾은 말이 None 이면 낱말 줄), 손잡이. 목록이 없으면(building)
    찾지 않는다. 기여자와 측정 도구가 같이 부른다."""
    st = state()
    if st.manifest is None:
        return st, [], text, None, None
    q = "@" + text if anno else text
    errs = []
    hits, hq, retry = search.code_grep(st.manifest, q, limit, None, partial=True, err=errs, exact=exact,
                                       runner=grep_slots, **(opts or {}))
    lines = fold(hits, st.manifest, hq or "", link_extra(opts))
    return st, lines, hq, retry, (errs[0] if errs else None)
