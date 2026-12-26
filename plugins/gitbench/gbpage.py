"""작업대 HTTP 계층 — 읽기 API(JSON)·미리보기·쓰기 POST·화면 머리.

`api_get`/`api_post` 는 `(코드, 본문 글자, ctype)` 를 돌려준다. git 의 실패(`GitError`)는 여기서 JSON 으로 번역한다 —
`{"error": 글, **extra}` 이고 `output` 은 앞 2000자만 싣는다(원본은 64MB 까지 간다). 키는 URL 조각 하나(`r:wd`)이고
`unquote` 한 뒤 `gbrepos.find` 로 목록에서 찾는다 — 입력에서 경로를 만들지 않는다.

미리보기(`push-preview`·`merge-preview`·`pull-preview`·`update-preview`)는 `gbwrite` 계획에 세션 수(`sessions`)와 등록 저장소 줄
(`registered`)을 더한다. 쓰기 POST 는 모두 `gblock.writing(repo, mq)` 안에서 돈다(`mq` 는 `_twin` — 아래 지우기 문단) — 입력만 보는 검사(머지 `from` 꼴,
선택 업데이트 목록)는 잠금을 잡기 전에 한다.

즐겨찾기(`GET favorites`·`POST favorite`)는 이 PC 의 로컬 파일(`gbstore`)에만 쓴다 — git 쓰기가 아니라 저장소 잠금을 안 잡고,
파일이 깨졌으면 `StoreError` 를 500 으로 옮긴다.

브랜치 지우기·되살리기(`GET delete-preview`·`restore-preview`·`deleted`, `POST delete-branch`·`restore-branch`)는 작업 폴더(`w:`)
에서만 — 등록 저장소(`r:`)면 미리보기·실행은 403 이고 `deleted` 는 빈 목록이다(읽기라서 거절하지 않는다). 작업 폴더라도
등록 저장소와 git 공통 폴더를 나누면(그 저장소의 linked worktree — 브랜치 ref 를 함께 쓴다, `_twin`) 등록 저장소로 친다:
지우기·되살리기는 같은 403, 목록 행에 `sharesWith`(그 등록 저장소 키)를 실어 화면도 입구를 그리지 않고, 판 2 쓰기는 그
등록 저장소의 머지 워커 락을 잡는다. 지운 기록은
`gbstore` 에 git 보다 먼저 적고(`gbwrite.delete_branch` 의 `record`), 되살린 뒤 뺀다. 되살리기는 그 기록에 있는
(이름, sha) 짝만 받는다(없으면 미리보기 `canRestore` 거짓·실행 409 `지운 기록에 없는 브랜치다`).

읽기의 몸통은 `read`, 쓰기의 몸통은 `write` 하나다. 이 PC 의 저장소는 `api_get`·`api_post` 가 바로 부르고, 키 뒤에 `@<PC>` 가 붙은 것은 `gbfar` 가
그 PC 에 물어(읽기는 창구, 쓰기는 부탁) 거기서 돈다(이슈 #20676).
"""
import json
import os
import urllib.parse

import gbfar
import gbgit
import gblock
import gbrepos
import gbstore
import gbwrite
import ui
from gbgit import GitError

JSON = "application/json; charset=utf-8"
_OUT_CAP = 2000                       # 오류·가져오기 출력을 응답에 싣는 길이
_WEB = os.path.join(os.path.dirname(os.path.abspath(__file__)), "web")


def _web(name):
    with open(os.path.join(_WEB, name), encoding="utf-8", newline="") as f:
        return f.read()


def _json(code, body):
    return code, json.dumps(body, ensure_ascii=False), JSON


def _cut(extra: dict) -> dict:
    out = dict(extra)
    if isinstance(out.get("output"), str):
        out["output"] = out["output"][:_OUT_CAP]
    return out


def _err(e: GitError):
    return _json(e.status, {"error": e.msg, **_cut(e.extra)})


def _store_err(e: gbstore.StoreError):
    return _json(500, {"error": str(e)})


def _favorite(key, form):
    """`POST favorite` — 본문 `ref`(전체 이름만)·`on`(`1`|`0`). 켤 때만 있는지 본다(지워진 ref 도 끌 수는 있어야 한다)."""
    ref, on = _one(form, "ref"), _one(form, "on")
    if on not in ("1", "0"):
        raise GitError(400, "on 은 1 또는 0")
    if not isinstance(ref, str) or not ref.startswith("refs/"):
        raise GitError(400, "ref 는 전체 ref 이름(refs/heads·refs/remotes·refs/tags/…)만 받음")
    if pc := gbfar.pc_of(key):
        if on == "1" and not gbfar.has_ref(pc, key, ref):
            raise GitError(400, f"{ref} 를 찾을 수 없음")
        return _json(200, {"favorites": gbstore.set_favorite(key, ref, on == "1")})
    repo = _lookup(key)
    if repo is None:
        return _json(404, {"error": "저장소 없음"})
    if on == "1":
        ref = gbgit.resolve_ref(repo.path, ref)[0]
    else:
        gbgit.check_ref_format(repo.path, ref)
    return _json(200, {"favorites": gbstore.set_favorite(repo.key, ref, on == "1")})


REGISTERED_NO_DELETE = "등록 저장소에서는 브랜치를 지우지 않는다"


def _registered_commons(rows=None) -> dict:
    """등록 저장소의 git 공통 폴더 → 그 Repo. 공통 폴더를 못 읽는 등록 저장소는 뺀다. `rows` 를 안 주면 설정에서 읽는다."""
    if rows is None:
        merge, roots = gbrepos.configured()
        rows = gbrepos.scan(merge, roots)
    out = {}
    for r in rows:
        if r.kind == "r":
            c = gbgit.common_dir(r.path)
            if c is not None:
                out.setdefault(c, r)
    return out


def _twin(repo, commons: dict | None = None):
    """작업 폴더가 등록 저장소와 git 공통 폴더를 나누면 그 등록 저장소 Repo, 아니면 None(등록 저장소 자신도 None).

    root 아래 등록 저장소의 linked worktree 는 실제 폴더가 달라 `scan` 이 작업 폴더로 세운다. 그래도 브랜치 ref 는 등록
    저장소와 하나라, 거기서 `branch -d` 하면 등록 저장소의 브랜치가 지워지고 쓰기는 머지 큐와 겹친다."""
    if repo.kind != "w":
        return None
    mine = gbgit.common_dir(repo.path)
    if mine is None:
        return None
    return (_registered_commons() if commons is None else commons).get(mine)


def _work_only(repo) -> None:
    """지우기·되살리기는 작업 폴더에서만 — 등록 저장소는 머지 큐가 쓰는 저장소라 브랜치를 지우지 않는다.
    등록 저장소와 공통 폴더를 나누는 작업 폴더도 같다(`_twin`)."""
    if repo.kind != "w" or _twin(repo) is not None:
        raise GitError(403, REGISTERED_NO_DELETE)


def _recorded(repo, name, sha) -> bool:
    """되살리기는 이 저장소의 지운 기록에 있는 (이름, sha) 짝만 — 화면 밖에서 아무 이름·커밋으로 브랜치를 만들지 않게."""
    return any(d["name"] == name and d["sha"] == sha for d in gbstore.deleted(repo.key))


def _cut_update(res: dict) -> dict:
    """선택 업데이트 응답 — 결과 행마다, 그리고 가져오기 출력을 자른다."""
    out = dict(res)
    out["results"] = [_cut(r) for r in res.get("results", [])]
    if isinstance(out.get("fetchOutput"), str):
        out["fetchOutput"] = out["fetchOutput"][:_OUT_CAP]
    return out


def _full_from(v):
    """머지의 from 은 전체 ref 이름만 — 짧은 이름은 같은 이름 태그를 조용히 고를 수 있다(설계 5.1)."""
    if not isinstance(v, str) or not v.startswith("refs/"):
        raise GitError(400, "from 은 전체 ref 이름(refs/heads·refs/remotes·refs/tags/…)만 받음")
    return v


def _preview(repo, plan: dict, flag: str):
    """미리보기 공통 꼬리 — 세션 수와 등록 저장소 줄. 머지 큐가 쥐고 있으면 실행 표지(`flag`)를 미리 끈다.

    계획이 이미 막혀 있고 까닭(`reason`)이 있으면 그 까닭을 지킨다 — 설정·상태가 정하는 영구 까닭은 기다려도
    풀리지 않아서 「잠시 뒤 다시」로 덮으면 사람이 헛되이 기다린다. 머지 큐 줄은 그 옆에 따로 채운다.
    실행할 수 있던 계획만 아래 일시 사유로 끈다.

    작업대의 다른 쓰기가 이 저장소를 쥔 동안에는 그 쓰기가 머지 워커 락도 쥐고 있어 머지 큐 검사가 늘 「쥠」으로
    나온다 — 그래서 그것을 먼저 보고 작업대 자신의 사유를 싣는다. 머지 큐 줄은 그동안 잴 수 없어 None(모름)이다."""
    plan["sessions"] = gblock.session_count(repo.path)
    runnable = bool(plan.get(flag)) or not plan.get("reason")       # 이미 까닭 있는 거절이면 그것을 지킨다
    reg = repo if repo.kind == "r" else _twin(repo)                 # 공통 폴더를 나누는 작업 폴더는 그 등록 저장소 줄
    if gblock.own_write_busy(repo) or (reg is not None and reg is not repo and gblock.own_write_busy(reg)):
        if runnable:
            plan[flag] = False
            plan["reason"] = gblock.WRITE_BUSY
        plan["registered"] = {"base": reg.base, "mergeQueueBusy": None} if reg is not None else None
        return _json(200, plan)
    if reg is not None:
        busy = gblock.merge_queue_busy(reg)
        plan["registered"] = {"base": reg.base, "mergeQueueBusy": busy}
        if busy is True and runnable:
            plan[flag] = False
            plan["reason"] = gblock.MERGE_QUEUE_BUSY
    else:
        plan["registered"] = None
    return _json(200, plan)


def _one(q, name):
    """쿼리 값 하나(없으면 None). parse_qs 꼴 `{이름: [값…]}` 이다."""
    v = (q or {}).get(name)
    return v[0] if v else None


def _tilde(p: str) -> str:
    home = os.path.expanduser("~")
    if home and home != "/" and (p == home or p.startswith(home + os.sep)):
        return "~" + p[len(home):]
    return p


def _repo_row(r, commons: dict):
    cur = dirty = None
    try:                               # 저장소 하나가 깨져도 목록은 남는다
        cur = gbgit.current(r.path)
        dirty = len(gbgit.dirty_files(r.path))
    except GitError:
        cur = dirty = None
    twin = _twin(r, commons)
    return {"key": r.key, "name": r.name, "kind": r.kind, "current": cur, "dirty": dirty,
            "path": _tilde(str(r.path)), "sharesWith": twin.key if twin is not None else None}


def _split(path: str):
    """`/gitbench/api/<키>/<동작>[/<꼬리>]` → (키, 동작, 꼬리). 모양이 아니면 None."""
    rest = path[len("/gitbench/api/"):] if path.startswith("/gitbench/api/") else None
    if not rest:
        return None
    parts = rest.split("/")
    if len(parts) < 2 or len(parts) > 3 or not all(parts):
        return None
    return urllib.parse.unquote(parts[0]), parts[1], (parts[2] if len(parts) == 3 else None)


def _lookup(key):
    merge, roots = gbrepos.configured()
    return gbrepos.find(key, merge, roots)


def local_rows():
    """이 PC 의 저장소 목록."""
    merge, roots = gbrepos.configured()
    rows = gbrepos.scan(merge, roots)
    commons = _registered_commons(rows)
    return [_repo_row(r, commons) for r in rows]


def api_get(path, q, token=""):
    try:
        if path == "/gitbench/api/repos":
            return _json(200, local_rows() + gbfar.rows())
        sp = _split(path)
        if sp is None:
            return _json(404, {"error": "없는 주소"})
        key, act, tail = sp
        if pc := gbfar.pc_of(key):
            got = gbfar.get(pc, key, act, tail, q)
            return (*got, JSON) if got else _json(404, {"error": "없는 주소"})
        code, text, ctype = read(key, act, tail, q)
        return code, gbfar.with_home("", key, act, code, text), ctype
    except GitError as e:
        return _err(e)
    except gbstore.StoreError as e:
        return _store_err(e)


def read(key, act, tail, q, recorded=None):
    """이 PC 의 저장소 `key` 의 읽기 하나 → `(코드, 본문 글, ctype)`. `recorded` 는 되살릴 짝이 지운 기록에 있나다 — 기록을 든 관제소가 물을 때 준다."""
    try:
        repo = _lookup(key)
        if repo is None:
            return _json(404, {"error": "저장소 없음"})
        p = repo.path
        if act == "refs" and tail is None:
            return _json(200, gbgit.refs(p))
        if act == "favorites" and tail is None:
            return _json(200, {"favorites": gbstore.favorites(repo.key)})
        if act == "log" and tail is None:
            kw = {"ref": _one(q, "ref"), "not_": _one(q, "not")}
            for name in ("n", "skip", "q", "author"):
                v = _one(q, name)
                if v is not None:
                    kw[name] = v
            return _json(200, gbgit.log(p, **kw))
        if act == "commit" and tail:
            return _json(200, gbgit.commit(p, tail))
        if act == "diff" and tail:
            return _json(200, gbgit.diff(p, tail, _one(q, "path") or ""))
        if act == "push-preview" and tail is None:
            return _preview(repo, gbwrite.push_plan(p, _one(q, "branch")), "canPush")
        if act == "merge-preview" and tail is None:
            return _preview(repo, gbwrite.merge_preview(p, _full_from(_one(q, "from"))), "canMerge")
        if act == "pull-preview" and tail is None:
            return _preview(repo, gbwrite.pull_preview(p), "canMerge")
        if act == "deleted" and tail is None:
            own = repo.kind == "w" and _twin(repo) is None
            return _json(200, {"deleted": gbstore.deleted(repo.key) if own else []})
        if act == "delete-preview" and tail is None:
            _work_only(repo)
            return _preview(repo, gbwrite.delete_plan(p, _one(q, "branch")), "canDelete")
        if act == "restore-preview" and tail is None:
            _work_only(repo)
            name, sha = _one(q, "name"), _one(q, "sha")
            return _preview(repo, gbwrite.restore_plan(p, name, sha, recorded=_recorded(repo, name, sha) if recorded is None else recorded),
                            "canRestore")
        if act == "update-preview" and tail is None:
            # 선택 업데이트 확인 상자의 머리 줄(규칙 12·판단 17) — 판정은 가져온 뒤라 미리 할 것이 없고, 진행 중 표지·세션 수·
            # 등록 저장소 줄만 다른 미리보기와 같은 꼴로 돌려준다. 읽기만 한다
            busy = gbgit.busy_reason(p)
            plan = {"canUpdate": not busy, "reason": f"쓰기 거부: {busy}" if busy else None, "busy": busy}
            return _preview(repo, plan, "canUpdate")
        return _json(404, {"error": "없는 주소"})
    except GitError as e:
        return _err(e)
    except gbstore.StoreError as e:
        return _store_err(e)


def api_post(path, form, token=""):
    try:
        sp = _split(path)
        if sp is None:
            return _json(404, {"error": "없는 주소"})
        key, act, tail = sp
        if act == "favorite" and tail is None:
            return _favorite(key, form)
        if pc := gbfar.pc_of(key):
            got = gbfar.post(pc, key, act, form) if tail is None else None
            return (*got, JSON) if got else _json(404, {"error": "없는 주소"})
        act = act if tail is None else ""
        gbfar.refuse_while_merging("", key, act)
    except GitError as e:
        return _err(e)
    except gbstore.StoreError as e:
        return _store_err(e)
    return write(key, act, form)


def write(key, act, form, recorded=None, keep=None):
    """이 PC 의 저장소 `key` 에 쓰기 하나 → `(코드, 본문 글, ctype)`. 지운 기록을 다른 PC(관제소)가 들면 `recorded`(되살릴 짝이 기록에 있나)와
    `keep`(`gbwrite.delete_branch` 의 `(record, unrecord)`)을 주고, 그때 이 PC 의 기록 파일은 안 건드린다."""
    try:
        repo = _lookup(key)
        if repo is None:
            return _json(404, {"error": "저장소 없음"})
        p = repo.path
        mq = _twin(repo)                    # 등록 저장소와 공통 폴더를 나누는 작업 폴더 — 쓰기는 그 머지 워커 락도 잡는다
        if act == "fetch":
            remote = _one(form, "remote") or None
            with gblock.writing(repo, mq):
                res = gbwrite.fetch(p, remote)
            return _json(200, _cut(res))
        if act == "push":
            with gblock.writing(repo, mq):
                res = gbwrite.push(p, _one(form, "branch"), _one(form, "expectSha"))
            return _json(200, _cut(res))
        if act == "merge":
            frm = _full_from(_one(form, "from"))
            with gblock.writing(repo, mq):
                res = gbwrite.merge(p, frm, _one(form, "expectInto"), _one(form, "expectHead"),
                                    _one(form, "expectFrom"))
            return _json(200, _cut(res))
        if act == "pull":
            with gblock.writing(repo, mq):
                res = gbwrite.pull(p, _one(form, "expectInto"), _one(form, "expectHead"), _one(form, "expectFrom"))
            return _json(200, _cut(res))
        if act == "update-selected":
            branches = list((form or {}).get("branches") or [])     # parse_qs 목록 그대로(빈 값은 이미 빠졌다)
            gbwrite.update_input(p, branches)                        # 잘못된 본문은 잠금 전에 400
            with gblock.writing(repo, mq):
                res = gbwrite.update_selected(p, branches)
            return _json(200, _cut_update(res))
        if act == "delete-branch":
            _work_only(repo)
            key = repo.key
            record, unrecord = keep or (lambda n, s: gbstore.add_deleted(key, n, s), lambda n, s: gbstore.drop_deleted(key, n, s))
            with gblock.writing(repo, mq):
                res = gbwrite.delete_branch(p, _one(form, "branch"), _one(form, "expectSha"), record, unrecord)
            return _json(200, _cut(res))
        if act == "restore-branch":
            _work_only(repo)
            name, sha = _one(form, "name"), _one(form, "sha")
            with gblock.writing(repo, mq):
                res = gbwrite.restore_branch(p, name, sha, recorded=_recorded(repo, name, sha) if recorded is None else recorded)
                if res["ok"] and recorded is None:
                    gbstore.drop_deleted(repo.key, res["name"], res["sha"])
            return _json(200, _cut(res))
        return _json(404, {"error": "없는 주소"})
    except GitError as e:
        return _err(e)
    except gbstore.StoreError as e:
        return _store_err(e)


def _scope_repo() -> str:
    """보는 저장소(기기 쿠키, 사외 길은 탭 주소 — `ui.scope()`)가 등록 저장소면 작업대 키 `r:<키>`, 「전체」·「저장소 없음」·「안 정함」이면
    빈 글(이슈 #20182 판 4, 설계 5.5). 화면이 첫 저장소를 `?repo=` → 이 값 → 마지막으로 연 저장소 → 목록 첫 줄 순으로 고른다 — 지금 목록에
    없는 키(등록이 빠졌다)는 화면이 건너뛴다. 잠시 보기(`ui.peek()`)는 따르지 않는다: 이 화면의 `?repo=` 는 첫 저장소라 잠시 보기가 없다."""
    import scope as _scope
    key = ui.scope()
    word = _scope.word_of(key)
    if word in (None, _scope.ALL, _scope.UNDECIDED, _scope.NONE):
        return ""
    return "r:" + key


# 폰 떠 있는 메뉴의 「이 화면」 칸(`ui.page(acts=…)`) — 브랜치 쪽의 「보기 설정」은 거르기 줄 옆에서 아이콘만이 되었다(이슈 #20278 규칙 1-7).
# 대상 `viewsheet` 는 화면 스크립트의 그 단추 `[data-pact="viewsheet"]` 다(브랜치 쪽에서만 서고, 다른 쪽에서는 눌러도 아무 일 없다).
# 아이콘 `tune` 은 화면 스크립트의 `icon('tune')` 리터럴이 폰트 이름 수집(`icon_scan`)에 잡힌다
ACTS = (("viewsheet", "보기 설정", "tune", "viewsheet"),)


def render_page(q, token):
    import config
    import settings_page
    first = _one(q, "repo")
    attr = f' data-first-repo="{ui.esc(first)}"' if first else ""
    seen = _scope_repo()
    if seen:
        attr += f' data-scope-repo="{ui.esc(seen)}"'
    if config.request_is_relay():                    # 사외 길 — 막지 않고 안내 한 줄(화면이 그린다)
        attr += f' data-relay="{ui.esc(settings_page.RELAY_RISK)}"'
    body = (f'<meta name="gb-token" content="{ui.esc(token)}">'
            f'<style>{_web("gitbench.css")}</style>'
            f'<div id="gb-root" class="gb-app"{attr}></div>'
            f'<script>{_web("gitbench.js")}</script>')
    # `p`·`m` 은 이 화면에서 Push·머지다(키 표 hides, 이슈 #20292) — 화면 보내기·마킹 단추 툴팁에 그 글자를 달지 않는다
    return ui.page("Git", body, active="/gitbench", sendkey=False, markkey=False, acts=ACTS)
