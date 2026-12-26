"""작업자 PC 의 저장소(이슈 #20676 판 5) — 키 뒤에 `@<PC>` 가 붙은 저장소를 그 PC 의 창구(`farside`)에 묻고, 쓰기는 부탁(`errand`)으로 시킨다.

- **동작 하나가 물음 하나다.** `/gitbench/api/<키>/<동작>` 의 동작 이름과 값만 나르고 git 인자는 나르지 않는다. 그 PC 가 같은 읽기
  (`gbpage.read`)를 돌려 낸 코드와 본문을 그대로 낸다. 받는 쪽(`answer`)이 동작과 값을 스스로 다시 본다.
- **못 읽은 것은 갈래마다 다른 말이다**(`_fault`): 닿지 않는다, 거절했다, 바쁘다, 그 PC 에 없다, 읽다가 졌다. 어느 것도 빈 이력으로 내지 않는다.
- **목록은 PC 를 기다리지 않는다**(`rows`). 마지막으로 잰 목록을 내고 뒤에서 새로 잰다. 잰 적이 없으면 그 PC 가 올려 둔 워크트리 목록
  (`mirror/<PC>/trees.json`)의 저장소를 낸다.
- 즐겨찾기와 지운 기록은 관제소의 파일(`gbstore`)에 `<키>@<PC>` 로 둔다. 그 PC 의 파일은 안 읽는다.
- **쓰기 하나가 부탁 하나다**(`post` → 그 PC 의 `do`). 미리보기 때의 값과 견주기, 잠금, 실행이 모두 그 PC 의 `gbpage.write` 안에서 끝난다. 보내기 앞에
  무엇을 시키는지 적고(`gbstore.ask_begin`) 답을 들으면 뺀다. 답을 잃으면 남고, 남은 동안 그 저장소에는 새 쓰기를 안 보낸다. 저절로 다시 하지 않는다.
- **됐는지는 사람이 누를 때 가린다**(`look`). 그 PC 의 장부에 묻고, 장부가 모르면(하다가 멈췄다) 저장소를 본다. 지운 기록은 보내기 앞에 적고 안 한
  것으로 가려지면 뺀다.
- **머지가 도는 저장소에는 안 쓴다.** 쓰는 PC 의 머지 워커는 `gblock.writing` 이 막고, 집이 다른 PC 면 관제소가 보내기 앞에 그 집에 묻는다(`_merging`)."""
import json
import re
import time
import uuid

import farside
import gblock
import gbstore
import work
from gbgit import HEX_SHA, GitError

SEC = 30                        # 읽기 하나를 기다리는 시간. 큰 저장소의 이력 거르기는 몇 초가 걸린다 — 짧게 자르면 느린 것이 「닿지 않는다」가 된다
ROWS_SEC = 10                   # 저장소 목록을 다시 재는 사이
VALUE_MAX = 8192
ANSWER_MAX = 900 << 10          # 쓰기의 답 — `errand.ANSWER_MAX` 안에 남긴다
START_SEC = 30                  # 장부에 「시작했다」가 선 뒤 잠금을 쥘 때까지 기다려 주는 시간. 그 앞에 안 도는 것으로 읽으면 지운 기록을 잃는다

_KEY = re.compile(r"r:[A-Za-z0-9][A-Za-z0-9-]{0,31}|w:(?!\.{1,2}\Z)[A-Za-z0-9._-]{1,255}")
# 동작 → (주소의 꼬리가 있나, 받는 질의)
ACTS = {"repos": (False, ()), "refs": (False, ()), "log": (False, ("ref", "not", "n", "skip", "q", "author")), "commit": (True, ()),
        "diff": (True, ("path",)), "push-preview": (False, ("branch",)), "merge-preview": (False, ("from",)), "pull-preview": (False, ()),
        "update-preview": (False, ()), "delete-preview": (False, ("branch",)), "restore-preview": (False, ("name", "sha")), "writing": (False, ())}
INNER = ("repos", "writing")    # 화면의 주소가 아닌 것
# 쓰기 → (이름, 받는 칸, 됐는지 모를 때 볼 것)
WRITES = {
    "fetch": ("가져오기", ("remote",), "원격 브랜치의 맨 위 커밋이 새것인지 본다"),
    "push": ("Push", ("branch", "expectSha"), "원격 브랜치가 그 커밋까지 왔는지 본다. 확실히 보려면 가져오기를 한다"),
    "merge": ("머지", ("from", "expectInto", "expectHead", "expectFrom"), "현재 브랜치의 맨 위 커밋과, 하다 만 머지가 남았는지를 본다"),
    "pull": ("Pull", ("expectInto", "expectHead", "expectFrom"), "현재 브랜치의 맨 위 커밋과, 하다 만 머지가 남았는지를 본다"),
    "update-selected": ("선택 업데이트", ("branches",), "고른 브랜치가 저마다 원격과 같아졌는지 본다"),
    "delete-branch": ("브랜치 지우기", ("branch", "expectSha"), "브랜치 목록에 그 이름이 남았는지 본다"),
    "restore-branch": ("브랜치 되살리기", ("name", "sha"), "브랜치 목록에 그 이름이 섰는지 본다")}
FLAGS = {"push-preview": "canPush", "merge-preview": "canMerge", "pull-preview": "canMerge", "update-preview": "canUpdate", "delete-preview": "canDelete",
         "restore-preview": "canRestore"}


# ── 작업자 쪽 ───────────────────────────────────────────────────────────────

_known = None                   # 마지막으로 본 등록 표


def _checked(a):
    """받은 값 → `(동작, 키, 꼬리, 질의, 지운 기록에 있나)`."""
    def need(ok, what):
        if not ok:
            raise farside.Refused(f"{what}의 꼴이 아니다")
    act, key, tail, q, recorded = a["act"], a.get("key"), a.get("tail"), a.get("q", {}), a.get("recorded")
    if not isinstance(act, str) or act not in ACTS:
        raise farside.Refused("Git 작업대가 모르는 읽기다")
    has_tail, names = ACTS[act]
    need(key is None if act == "repos" else isinstance(key, str) and _KEY.fullmatch(key), "저장소의 키")
    need(isinstance(tail, str) and 0 < len(tail) <= VALUE_MAX if has_tail else tail is None, "주소")
    need(isinstance(q, dict) and q.keys() <= {*names} and all(isinstance(v, str) and len(v) <= VALUE_MAX for v in q.values()), "값")
    need(type(recorded) is bool if act == "restore-preview" else recorded is None, "지운 기록")
    return act, key, tail, {k: [v] for k, v in q.items()}, recorded


def _adopt():
    """등록 표가 바뀌었으면 새로 읽게 한다 — 창구의 프로세스는 오래 산다."""
    global _known
    import config
    got = config._registry_rows()
    if not got:                                         # 빈 표도 아직 안 온 사본이다(`farside.repo_path`)
        raise farside.Failed("이 PC 의 작은 사본을 못 읽어 저장소의 자리를 모른다")
    if got != _known:
        config.repos_reload()
        _known = got
    gblock.shared = True


def _now(repo):
    """이 PC 에서 그 저장소에 도는 것 — 작업대의 쓰기와 머지 워커. 등록 저장소의 쓰기는 머지 워커의 락도 쥐므로 그동안은 머지가 아니다."""
    own = gblock.own_write_busy(repo)
    return {"writing": own, "merging": not own and bool(gblock.merge_queue_busy(repo))}


def answer(a):
    """창구의 동사 `bench` 의 몸통(`reg.far_read`)."""
    import gbpage               # 함수 안 — 그쪽이 이 모듈을 싣는다
    act, key, tail, q, recorded = _checked(a)
    _adopt()
    if act == "repos":
        code, text = 200, json.dumps(gbpage.local_rows(), ensure_ascii=False)
    else:
        if key.startswith("r:"):
            farside.repo_path(key[2:])                  # 등록 안 된 것과 이 PC 에 없는 것을 가른다
        if act == "writing":
            repo = gbpage._lookup(key)
            code, text = (200, json.dumps(_now(repo))) if repo else (404, json.dumps({"error": "저장소 없음"}))
        else:
            code, text, _ctype = gbpage.read(key, act, tail, q, recorded)
    data = text.encode("utf-8", "replace")
    if len(data) > farside.BODY_MAX:
        raise farside.Failed(f"답이 {farside.BODY_MAX >> 20}MB 를 넘어 못 나른다")
    return {"status": code}, data


def _told(a):
    """시킨 값 → `(동작, 키, 칸들, 지운 기록에 있나)`."""
    def need(ok, what):
        if not ok:
            raise work.Refused(f"{what}의 꼴이 아니다")
    act, key, form, recorded = a["act"], a["key"], a["form"], a.get("recorded")
    if act not in WRITES:
        raise work.Refused("Git 작업대가 모르는 쓰기다")
    need(_KEY.fullmatch(key), "저장소의 키")
    need(form.keys() <= {*WRITES[act][1]} and all(len(x) <= VALUE_MAX for v in form.values() for x in v), "값")
    need(type(recorded) is bool if act == "restore-branch" else recorded is None, "지운 기록")
    return act, key, form, recorded


def do(a):
    """부탁 `bench` 의 몸통(`reg.far_do`) → `{"status", "body", "kept"}`. `kept` 는 지운 기록이 남아야 하나다."""
    import gbpage
    act, key, form, recorded = _told(a)
    try:
        _adopt()
        if key.startswith("r:"):
            farside.repo_path(key[2:])
    except farside.Trouble as e:
        raise work.Refused(e.why) from None
    kept = set()
    code, text, _ctype = gbpage.write(key, act, form, recorded, (lambda *pair: kept.add(pair), lambda *pair: kept.discard(pair)))
    body = json.loads(text)
    if len(text.encode("utf-8", "replace")) > ANSWER_MAX:           # 많이 고른 업데이트 — 판정은 남기고 git 의 글만 뺀다
        for r in body.get("results", ()):
            r["output"] = ""
    return {"status": code, "body": body, "kept": bool(kept)}


# ── 관제소 쪽 ───────────────────────────────────────────────────────────────

_seen = {}                      # PC → 마지막으로 잰 목록


def _pcs():
    import mirror
    import wtread
    try:
        return wtread._pcs()
    except mirror.Unreadable as e:
        raise GitError(503, f"다른 PC 의 거울을 못 읽었다({e.strerror or e})") from None


def pc_of(key):
    """`<키>@<PC>` 의 PC, 이 PC 의 저장소이거나 모르는 PC 면 빈 글. 거울을 못 읽으면 `GitError`."""
    pc = key.rpartition("@")[2] if "@" in key else ""
    return pc if pc and pc in _pcs() else ""


def _ga(pc):
    import repo_state
    return repo_state.josa(pc, "이", "가")


def _fault(pc, e):
    """`farside.Trouble` → `GitError`. 화면이 그 글을 이력과 브랜치의 자리에 그대로 세운다."""
    kind, status, said = {
        "away": ("away", 503, f"{_ga(pc)} 닿지 않는다"), "gone": ("gone", 404, f"{pc} 에 없다"), "busy": ("busy", 503, f"{_ga(pc)} 바쁘다"),
        "refused": ("refused", 502, f"{_ga(pc)} 거절했다"), "version": ("refused", 502, f"{_ga(pc)} 거절했다")}.get(
            e.code, ("failed", 502, f"{pc} 에서 읽다가 졌다"))
    return GitError(status, e.why if e.why.startswith(said) else f"{said} — {e.why}", far=kind)


def _ask(pc, act, sec=SEC, **cells):
    """→ `(코드, 본문 글)`. 못 읽으면 `farside.Trouble`."""
    row, data = farside.ask(pc, "bench", {"act": act, **cells}, timeout=sec)
    code = row.get("status")
    if type(code) is not int or not 200 <= code <= 599:
        raise farside.Failed("모르는 꼴로 답했다")
    return code, data.decode("utf-8", "replace")


def get(pc, key, act, tail, q):
    """`gbpage.read` 의 다른 PC 몫 → `(코드, 본문 글)`, 모르는 주소면 None. `key` 는 `@<PC>` 까지다."""
    here = key.rpartition("@")[0]
    if tail is None and act == "favorites":
        return 200, json.dumps({"favorites": gbstore.favorites(key)}, ensure_ascii=False)
    if tail is None and act == "deleted":
        open_ = gbstore.asked(key) or {"name": ""}
        return _said({"deleted": [{**r, "unsure": True} if (r["name"], r["sha"]) == (open_["name"], open_.get("sha")) else r
                                  for r in gbstore.deleted(key)] if here.startswith("w:") else []})
    if tail is None and act == "unsure":
        row = gbstore.asked(key)
        return _said({"unsure": row and _shown(row)})
    if act not in ACTS or act in INNER or ACTS[act][0] != (tail is not None):
        return None
    cells = {"key": here, "q": {n: q[n][0] for n in ACTS[act][1] if (q or {}).get(n)}}
    if tail is not None:
        cells["tail"] = tail
    if act == "restore-preview":
        cells["recorded"] = any((d["name"], d["sha"]) == (cells["q"].get("name"), cells["q"].get("sha")) for d in gbstore.deleted(key))
    try:
        code, text = _ask(pc, act, **cells)
    except farside.Trouble as e:
        raise _fault(pc, e) from None
    return code, with_home(pc, here, act, code, text)


def has_ref(pc, key, ref):
    """그 PC 의 그 저장소에 전체 이름 `ref` 가 있나."""
    try:
        code, text = _ask(pc, "refs", key=key.rpartition("@")[0])
        got = json.loads(text)
        if code != 200:
            raise GitError(code, str(got.get("error") or f"응답 {code}"))
        return any(r["ref"] == ref for part in ("local", "remote", "tags") for r in got[part])
    except farside.Trouble as e:
        raise _fault(pc, e) from None


# ── 쓰기 ────────────────────────────────────────────────────────────────────

_flying = set()                 # 이 프로세스가 답을 기다리는 부탁의 번호
_begun = {}                     # 부탁의 번호 → 「시작했다」를 처음 들은 때


def _said(body):
    return 200, json.dumps(body, ensure_ascii=False)


def _shown(row):
    """됐는지 모르는 쓰기를 화면에 낼 꼴."""
    say, _cells, hint = WRITES.get(row["act"], (row["act"], (), ""))
    return {"id": row["id"], "act": row["act"], "say": say, "at": row["at"], "form": row["form"], "hint": hint, "running": row["id"] in _flying}


def _registered(pc, here):
    """`here` 가 등록 저장소이거나 그것과 공통 폴더를 나누면 그 등록 키, 아니면 빈 글."""
    if here.startswith("r:"):
        return here[2:]
    if pc:
        try:
            row = next((r for r in _seen.get(pc) or _measure(pc) if r["key"] == here), None)
        except farside.Trouble as e:
            raise _fault(pc, e) from None
        return (row and row["sharesWith"] or "")[2:]
    import gbpage
    repo = gbpage._lookup(here)
    twin = repo and gbpage._twin(repo)
    return twin.key[2:] if twin else ""


def _merging(pc, here):
    """머지가 다른 PC(집)에서 도는 저장소면 거기서 지금 도는지 본다 → `(못 쓰는 까닭, 도나)`. 써도 되면 까닭이 빈 글이고, 모르면 「도나」가 None 이다.
    `pc`(이 PC 면 빈 글)가 그 집이면 묻지 않는다 — 쓰는 자리의 잠금이 본다."""
    import config
    import gather
    if not pc and not any(spec.get("home") for spec in config.MERGE_REPOS.values()):
        return "", False
    home = ""
    try:
        reg = _registered(pc, here)
        home = gather.home(reg) if reg else pc
        if home == pc:
            return "", False
        if home:
            code, text = _ask(home, "writing", key=f"r:{reg}")
            got = json.loads(text)
            if code != 200:
                raise farside.Failed(str(got.get("error") or f"응답 {code}"))
        else:
            import gbpage
            repo = gbpage._lookup(f"r:{reg}")
            got = _now(repo) if repo else {"merging": False}
    except farside.Trouble as e:
        where = _fault(home, e).msg if home else e.why
        return f"이 저장소에서 지금 머지가 도는지 모른다 — {where}", None
    return (gblock.MERGE_QUEUE_BUSY, True) if got["merging"] else ("", False)


def refuse_while_merging(pc, here, act):
    if act in WRITES and (why := _merging(pc, here)[0]):
        raise GitError(409, why)


def with_home(pc, here, act, code, text):
    """미리보기의 답에 집의 머지를 얹는다. 달라질 것이 없으면 받은 글 그대로다."""
    if act not in FLAGS or code != 200:
        return text
    plan = json.loads(text)
    if not plan["registered"]:
        return text
    why, busy = _merging(pc, here)
    if not why:
        return text
    plan["registered"]["mergeQueueBusy"] = busy
    if plan.get(FLAGS[act]) or not plan.get("reason"):              # 이미 막힌 계획의 까닭은 지킨다(`gbpage._preview`)
        plan[FLAGS[act]], plan["reason"] = False, why
    return json.dumps(plan, ensure_ascii=False)


def post(pc, key, act, form):
    """`gbpage.api_post` 의 다른 PC 몫 → `(코드, 본문 글)`, 모르는 주소면 None. 됐는지 모르면 504 의 `GitError` 이고 `far` 가 `unsure` 다."""
    import errand
    if act == "look":
        return look(pc, key, (form.get("id") or [""])[0])
    if act not in WRITES:
        return None
    here = key.rpartition("@")[0]
    say, names, _hint = WRITES[act]
    cells = {n: list(form[n]) for n in names if form.get(n)}
    first = {n: v[0] for n, v in cells.items()}
    refuse_while_merging(pc, here, act)
    name = sha = ""
    more = {}
    if act == "delete-branch" and here.startswith("w:"):
        full, tip = first.get("branch", ""), first.get("expectSha", "")
        if full.startswith("refs/heads/") and HEX_SHA.match(tip):
            name, sha = full[len("refs/heads/"):], tip
    elif act == "restore-branch":
        name, sha = first.get("name", ""), first.get("sha", "")
    if act == "restore-branch":
        more["recorded"] = any((d["name"], d["sha"]) == (name, sha) for d in gbstore.deleted(key))
    row = {"id": uuid.uuid4().hex, "act": act, "at": time.strftime("%Y-%m-%dT%H:%M:%S"), "ts": time.time(), "form": cells, "name": name, "sha": sha,
           "fresh": act == "delete-branch" and bool(name)}
    _flying.add(row["id"])
    try:
        if old := gbstore.ask_begin(key, row):
            if old["id"] in _flying:
                raise GitError(409, gblock.WRITE_BUSY)
            raise GitError(409, f"앞의 {WRITES[old['act']][0]}({old['at'][5:16].replace('T', ' ')})가 됐는지 모른다. 그것부터 가린다", far="unsure",
                           unsure=_shown(old))
        try:
            if row["fresh"]:
                gbstore.add_deleted(key, name, sha)             # 지운 뒤에 적다가 지면 되살릴 sha 를 잃는다
            got = errand.call(pc, "bench", {"act": act, "key": here, "form": cells, **more}, id=row["id"])
        except (errand.Refused, gbstore.StoreError) as e:
            _undone(key, row)
            if isinstance(e, gbstore.StoreError):
                raise
            code = {"away": "away", **dict.fromkeys(("late", "closing", "thread", "book"), "busy")}.get(e.code, "refused")
            raise _fault(pc, farside.Failed(e.reason.removeprefix(f"{pc}: "), code)) from None
    except errand.Unsure as e:
        _flying.discard(row["id"])
        raise GitError(504, f"{say}: {_unknown(e.reason)}", far="unsure", unsure=_shown(row)) from None
    finally:
        _flying.discard(row["id"])
    return _answered(key, row, got)


def _unknown(why):
    return why if "됐는지 모른다" in why else f"{why}. 됐는지 모른다"


def _undone(key, row):
    """안 한 것을 안다 — 앞서 적은 것을 거둔다. 기록을 먼저 고쳐, 사이에 죽어도 다시 가릴 수 있다."""
    if row["fresh"]:
        gbstore.drop_deleted(key, row["name"], row["sha"])
    gbstore.ask_end(key, row["id"])


def _answered(key, row, got):
    """그 PC 가 낸 답 → `(코드, 본문 글)`. 지운 기록을 답에 맞춘다."""
    code, body = got.get("status"), got.get("body")
    if type(code) is not int or not 200 <= code <= 599 or not isinstance(body, dict):
        raise GitError(504, f"{WRITES[row['act']][0]}: 모르는 꼴로 답했다. 됐는지 모른다", far="unsure", unsure=_shown(row))
    if row["act"] == "delete-branch" and row["name"]:
        if got.get("kept"):
            gbstore.add_deleted(key, row["name"], row["sha"])
        elif row["fresh"]:
            gbstore.drop_deleted(key, row["name"], row["sha"])
    if row["act"] == "restore-branch" and code == 200 and body.get("ok"):
        gbstore.drop_deleted(key, row["name"], row["sha"])
    gbstore.ask_end(key, row["id"])
    return code, json.dumps(body, ensure_ascii=False)


def look(pc, key, id):
    """됐는지 모르는 쓰기 `id` 를 가린다 → 본문의 `state` 가 `answered`(그 PC 가 낸 답을 `status`·`body` 로 준다. `seen` 이 참이면 저장소를 보고 안 것이다)·
    `undone`(안 했다)·`running`(아직 돈다)·`lost`(더 알 길이 없다)·`gone`(이미 가려졌다). 그 PC 에 못 물으면 `GitError` 이고 모르는 채로 남는다."""
    import errand
    row = gbstore.asked(key)
    if row is None or row["id"] != id:
        return _said({"state": "gone"})
    if id in _flying:
        return _said({"state": "running"})
    here, age = key.rpartition("@")[0], time.time() - row["ts"]

    def undone(why):
        _undone(key, row)
        return _said({"state": "undone", "why": why})

    def answered(got, **more):
        code, text = _answered(key, row, got)
        return _said({"state": "answered", "status": code, "body": json.loads(text), **more})
    try:
        state, got = errand.ask_what(pc, id)
        code, why = got.get("code"), str(got.get("reason") or "")
        if state == "done" or state == "failed" and not code:
            return answered(got)
        if state == "refused" or state == "failed" and code == "error":
            return undone(why)
        if state == "none" and age < errand.KEEP_SEC:               # 그 뒤로는 장부가 치워졌을 수 있다
            return undone("그 PC 가 받지 않았다. 하지 않았고 앞으로도 하지 않는다")
        if state == "started" and _fresh(id, age, errand.TABLE["bench"].timeout) or _there(pc, "writing", here)["writing"]:
            return _said({"state": "running"})
        did = _seen_done(pc, here, row)
    except errand.Unsure as e:
        raise _fault(pc, farside.Away(e.reason.removeprefix(f"{pc}: "))) from None
    except farside.Trouble as e:
        raise _fault(pc, e) from None
    if did:
        return answered({"status": 200, "body": {"ok": True, "name": row["name"], "sha": row["sha"], "output": ""}, "kept": True}, seen=True)
    if did is False:
        return undone("하다가 멈췄고, 그 PC 의 브랜치는 시키기 앞과 같다")
    gbstore.ask_end(key, id)
    return _said({"state": "lost", "why": why or "하다가 멈춰 어디까지 했는지 그 PC 에도 적힌 것이 없다", "hint": WRITES[row["act"]][2]})


def _fresh(id, age, limit):
    """「시작했다」고 적힌 지 얼마 안 됐을 수 있나. 장부는 언제 시작했는지 안 말하고 그 PC 에서 차례를 `limit` 초까지 기다리므로, 처음 들은 때부터 센다."""
    now = time.time()
    return age < limit + START_SEC and now - _begun.setdefault(id, now) < START_SEC


def _there(pc, act, here):
    code, text = _ask(pc, act, key=here)
    got = json.loads(text)
    if code != 200:
        raise farside.Failed(str(got.get("error") or f"응답 {code}"))
    return got


def _seen_done(pc, here, row):
    """장부가 모르는 쓰기를 그 저장소의 브랜치로 가린다 → 했나, 이것으로 모르면 None. 그 이름이 다른 커밋으로 서 있으면 그 뒤에 누가 만든 것이라 모른다."""
    if row["act"] not in ("delete-branch", "restore-branch") or not row["name"]:
        return None
    now = {r["ref"]: r["sha"] for r in _there(pc, "refs", here)["local"]}.get(f"refs/heads/{row['name']}")
    if now not in (None, row["sha"]):
        return None
    return (now is None) == (row["act"] == "delete-branch")


# ── 목록 ────────────────────────────────────────────────────────────────────

def _measure(pc):
    """그 PC 의 저장소 목록을 잰다 → 행들. 옆 스레드에서 돈다."""
    import wtread
    _code, text = _ask(pc, "repos", sec=wtread.BEHIND_SEC)
    names = ("key", "name", "kind", "current", "dirty", "path", "sharesWith")
    try:
        got = [{n: r[n] for n in names} for r in json.loads(text) if _KEY.fullmatch(r["key"])]
    except (ValueError, KeyError, TypeError):
        raise farside.Failed("저장소 목록의 꼴이 아니다") from None
    _seen[pc] = got
    return got


def _listed(pc):
    """그 PC 가 올려 둔 워크트리 목록에서 아는 등록 저장소, 목록을 모르면 None."""
    import wtread
    try:
        repos = wtread._list_of(pc)
    except (OSError, ValueError):
        return None
    mains = {key: next((t for t in trees if t["main"]), None) for key, trees in repos.items()}
    return [{"key": f"r:{key}", "name": key, "kind": "r", "current": t and t["branch"] or None, "dirty": None, "path": t["path"] if t else "",
             "sharesWith": None} for key, t in sorted(mains.items()) if _KEY.fullmatch(f"r:{key}")]


def _rows_of(pc):
    import pcmark
    import wtread
    got = wtread._later(("bench", pc), ROWS_SEC, lambda: _measure(pc), 0)
    lost = pcmark.lost_text(pc)
    if not lost and isinstance(got, Exception):
        lost = _fault(pc, got).msg if isinstance(got, farside.Trouble) else f"{pc} 의 저장소 목록을 못 읽었다({type(got).__name__})"
    known = got if isinstance(got, list) else _seen.get(pc)
    known = _listed(pc) if known is None else known
    mark = {"pc": pc, "lost": lost, "wait": got is None}
    if known is None:
        why = lost or "저장소 목록을 " + ("읽는 중이다" if got is None else "모른다")
        return [{"key": f"@{pc}", "name": pc, "kind": "far", "unknown": why, **mark}]
    return [{**r, "key": f"{r['key']}@{pc}", "sharesWith": r["sharesWith"] and f"{r['sharesWith']}@{pc}", "readonly": lost, **mark} for r in known]


def rows():
    """저장소 목록에 더할 다른 PC 들의 행. 다른 PC 가 없으면 빈 목록이다."""
    try:
        pcs = _pcs()
    except GitError as e:
        return [{"key": "@", "name": "다른 PC", "kind": "far", "unknown": e.msg, "pc": "", "lost": e.msg, "wait": False}]
    return [r for pc in pcs for r in _rows_of(pc)]
