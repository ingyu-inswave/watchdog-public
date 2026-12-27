"""옮기기 — 끊긴 작업자 PC 의 이슈를 다른 PC 로 옮긴다(이슈 #20676 판 7, 설계서 9.1절).

    carry(관제소) → `gather.push` 로 브랜치와 떠 둔 것 → 부탁 `wt_make`(= `lay`) → `gather.hand_over` → 부탁 `put` 으로 증거와 임시 자리

- **`carry` 는 관제소 PC 가 이미 가진 것만 쓴다.** 받아 둔 브랜치(`refs/pc/<PC>/heads/*`), 떠 둔 것(`refs/wip/<PC>/*`), 거울(`mirror/<PC>/`)이다. 옛 PC 에는
  아무것도 묻지 않는다.
- **`lay` 는 새 PC 에서 도는 몸통이다.** 관제소 PC 가 갈 곳이면 부탁을 안 거치고 바로 부른다. DB 를 안 연다. 받은 자리는 저장소 안의 상대 자리로만 읽는다.
- **몇 번을 불러도 같다.** 워크트리는 곁(`.carry-<지문>/`)에서 다 짓고 이름만 바꿔 끼운다. 그래서 제자리에 있는 것은 언제나 다 지어진 것이고, 도중에 죽은
  것은 다음 부름이 곁을 치우고 처음부터 다시 짓는다. 다 지은 것은 그 워크트리의 git 폴더에 든 표지(`MARK`)로 알아본다.
- **있는 것은 안 건드린다.** 앞서 같은 것으로 지은 자리면 그것이 답이고, 그 밖에는 우리가 지은 것이어도 `occupied` 다. 지은 워크트리를 지우거나 바꾸는 길은
  없다.
"""
import base64
import concurrent.futures
import contextlib
import datetime
import errno
import fcntl
import hashlib
import json
import math
import os
import re
import shlex
import shutil
import socket
import stat
import subprocess
import time

import farside
import gather
import quarantine
import repo_state

MARK = "wd-carry"               # 워크트리의 git 폴더에 두는 표지 — 무엇으로 지었나
PUSH_SEC = 300                  # 브랜치와 떠 둔 것을 보내기
BRING_SEC = 20                  # 띄우기 앞에 앞 회차의 것을 보내는 데 쓰는 시간. 다하면 못 보낸 채 띄운다
LOCK_SEC = 60                   # 같은 저장소에 짓는 다른 부름을 기다리는 시간
KEPT_SEC = 300                  # 증거와 임시 자리를 보내기. 다 못 보낸 것은 `skipped` 에 적는다
KEPT_AT_ONCE = 4                # 나란히 보내는 파일. 그 PC 가 함께 하는 부탁은 여덟이다
ASK_FIRST = 64 << 10            # 이보다 큰 파일은 이미 와 있나 먼저 묻는다
SKIPPED_MAX = 200               # 답에 싣는 「못 옮긴 것」의 수
SURE_SEC = 300                  # 회차가 뜬 뒤 그 PC 의 떠 두기가 이만큼 지나서도 소식을 보냈으면 그 워크트리를 떴다. 떠 두기는 90초마다이고, 회차를 보기 앞에 시작한 차례가 길 수 있다
FALLBACK = ".claude/worktrees"  # 저장소 밖에 있던 워크트리를 세우는 자리


CODES = ("occupied", "old", "unsure", "away", "gone", "unknown", "unheld", "busy", "refused", "failed")
_SAME = {"name": "old", "version": "old", "args": "refused"}


LOST = "있었으면 안 옮겨졌다"
CARRY_LOOK = 50                 # 옮겨 올 때의 변경이 담겼나 보는 커밋 수
HELD = "refs/wip/_carry/"           # 임자의 ref 가 없는 떠 둔 것 `<날>-<커밋>`. `_` 로 시작하는 PC 는 없다. `gather.GONE_DAYS` 뒤에 걷는다


class NotMoved(Exception):
    """못 옮겼다. `why` 는 화면에 그대로 설 까닭이다. 어느 것이든 새 PC 에 반만 된 워크트리는 없다.

    `code` 는 `CODES` 의 하나다. 부탁과 창구의 다른 이름은 여기로 모으고 모르는 이름은 `failed` 다.

    - `occupied` 그 자리에 다른 것이 있다. 앞서 다른 것으로 지은 워크트리도 같다. 이 PC 로는 사람이 치우기 전에 안 된다
    - `old` 새 PC 의 코드가 옛것이라 `wt_make` 를 모르거나 창구의 판이 다르다
    - `unsure` 했는지 모른다. 다시 부르면 잇는다
    - `away` 새 PC 가 안 닿는다
    - `gone` 새 PC 에 저장소가 없다
    - `unknown` 옛 PC 의 워크트리나 세션의 자리를 모르고, 다른 길로도 못 찾았다. 「없다」가 아니다
    - `unheld` 옮길 워크트리가 있었는데 관제소가 그 커밋을 받은 적이 없다. 옛 PC 가 돌아와야 한다
    - `busy` 같은 저장소에 다른 것을 짓거나 보내는 중이라 기다리다 말았다. 다시 부르면 된다
    - `refused` 받지 않는 값이나 등록 안 된 저장소다. 다시 불러도 같다
    - `failed` 하다가 졌다(디스크, git)"""

    def __init__(self, code, why):
        super().__init__(why)
        code = _SAME.get(code, code)
        self.code, self.why = code if code in CODES else "failed", why


# ── 새 PC 쪽: 워크트리 짓기 ─────────────────────────────────────────────────

def lay(repo, path, branch, head, wip):
    """등록 저장소 `repo` 안의 `path`(상대 자리)에 워크트리를 짓고 떠 둔 커밋 `wip` 을 커밋 안 한 채로 편다. `head` 는 브랜치의 끝이고 `wip` 은 빈 글일 수
    있다. 커밋은 이미 이 저장소에 있어야 한다.

    → `{"path", "on": 선 브랜치나 빈 글, "base": 선 커밋, "seated": 이 PC 의 그 브랜치가 `head` 인가, "note", "made": 이번에 지었나, "at": 지은 때}`. 떠 둔 것의 바탕이
    `head` 와 다르거나 그 브랜치를 못 세우면 브랜치 없이(detached) 바탕에 세우고 `note` 에 까닭을 적는다. 못 지었으면 `farside.Trouble` 이다."""
    import consolecopy_restore as cr
    top = os.path.normpath(farside.repo_path(repo))
    with gather._lock(f"{repo}.carry", LOCK_SEC, "{} 에 다른 워크트리를 짓는 중이다"):
        try:
            return _lay(cr, top, _spot(top, path), {"branch": branch, "head": head, "wip": wip}, gather._repo(repo).base)
        except cr.Refused as e:
            raise farside.Failed(str(e)) from None
        except OSError as e:
            raise farside.Failed(f"워크트리를 못 지었다({e.strerror or type(e).__name__})") from None


def _spot(top, rel):
    """받은 상대 자리 → 이 PC 의 경로. 저장소 밖으로 나가거나 가는 길에 링크가 있으면 안 받는다."""
    parts = rel.split("/")
    if any(p in ("", ".", "..") or "\0" in p for p in parts) or parts[0].lower() == ".git":
        raise farside.Failed("워크트리의 자리가 아니다", "refused")
    at = top
    for p in parts[:-1]:
        at = os.path.join(at, p)
        try:
            if not stat.S_ISDIR(os.lstat(at).st_mode):
                raise farside.Failed(f"{at} 가 폴더가 아니다", "occupied")
        except FileNotFoundError:
            break
    return os.path.join(top, rel)


def _lay(cr, top, path, want, trunk):
    for sha in (want["head"], want["wip"]):
        if sha and cr.tip(top, sha) != sha:
            raise farside.Failed(f"커밋 {sha[:10]} 를 아직 못 받았다")
    base = cr.git(top, "rev-parse", want["wip"] + "^1")[1].strip() if want["wip"] else want["head"]
    common = gather._common(top)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    path = os.path.join(os.path.realpath(os.path.dirname(path)), os.path.basename(path))         # git 이 적는 꼴
    hold = os.path.join(os.path.dirname(path), f".carry-{hashlib.sha256(os.fsencode(path)).hexdigest()[:12]}")
    try:
        cr.need_empty(path)
    except cr.Refused:
        own, mark = _ours(common, path)
        if not mark:
            raise farside.Failed(f"{path} 에 이미 다른 것이 있다", "occupied") from None
        _point(own, path)                               # 이름을 바꾼 바로 뒤에 죽었으면 여기서 맞는다
        _clean(common, hold)
        if diff := [f"{name} {(mark.get(k) or '없음')[:cut]} → {(want[k] or '없음')[:cut]}"
                    for k, name, cut in (("branch", "브랜치", 250), ("head", "커밋", 10), ("wip", "떠 둔 것", 10)) if (mark.get(k) or "") != want[k]]:
            raise farside.Failed(f"{path} 에 앞서 옮겨 온 워크트리가 있고 이번 것과 다르다({', '.join(diff)})", "occupied") from None
        return _told(path, mark, False)
    _clean(common, hold)
    on, note, seated = "", "", False
    if branch := want["branch"]:
        why = gather.seat(top, branch, want["head"], trunk)
        seated = not why
        if why:
            note = f"{why}. 브랜치 없이(detached) {base[:10]} 에 세웠다"
        elif base != want["head"]:
            note = f"떠 둔 변경은 {base[:10]} 위의 것이고 브랜치 {branch} 의 끝은 {want['head'][:10]} 다. 브랜치 없이(detached) {base[:10]} 에 세웠다"
        else:
            on = branch
    mark = {**want, "on": on, "base": base, "seated": seated, "note": note, "at": int(time.time())}
    new, placed = os.path.join(hold, os.path.basename(path)), False
    try:
        os.mkdir(hold)
        cr.git(top, "worktree", "add", "-q", "--no-checkout", "--detach", new, base)
        if on:
            cr.set_head(new, on, base)
        cr.spread(new, want["wip"] or base)
        own = _own(common, new)
        with open(os.path.join(own, MARK), "w", encoding="utf-8") as f:
            json.dump(mark, f, ensure_ascii=False)
        try:
            os.rename(new, path)
        except OSError as e:
            if e.errno not in (errno.ENOTEMPTY, errno.EEXIST, errno.ENOTDIR):
                raise
            raise farside.Failed(f"{path} 에 그사이 다른 것이 생겼다", "occupied") from None
        placed = True
        _point(own, path)
    finally:
        if placed:
            with contextlib.suppress(OSError):
                os.rmdir(hold)
        else:
            _clean(common, hold)
    return _told(path, mark, True)


def _told(path, mark, made):
    return {"path": path, **{k: mark.get(k) or "" for k in ("on", "base", "note")}, "seated": bool(mark.get("seated")), "made": made, "at": mark.get("at") or 0}


def _own(common, path):
    """`path` 의 `.git` 이 가리키는, 이 저장소의 워크트리 git 폴더. 아니면 빈 글."""
    at = os.path.join(path, ".git")
    try:
        text = gather._text(at) if stat.S_ISREG(os.lstat(at).st_mode) else ""
    except OSError:
        return ""
    own = os.path.realpath(os.path.join(path, text[8:].rstrip("\n"))) if text.startswith("gitdir: ") else ""
    return own if own and os.path.dirname(own) == os.path.realpath(os.path.join(common, "worktrees")) else ""


def _ours(common, path):
    """→ `(git 폴더, 표지)`. 우리가 지은 워크트리가 아니면 표지가 None."""
    if os.path.islink(path) or not (own := _own(common, path)):
        return "", None
    try:
        mark = json.loads(gather._text(own, MARK) or "null")
    except ValueError:
        mark = None
    return own, mark if isinstance(mark, dict) and isinstance(mark.get("head"), str) and mark.get("base") else None


def _point(own, path):
    """git 폴더가 그 자리를 가리키게 한다."""
    here = os.path.join(path, ".git")
    if os.path.normpath(os.path.join(own, gather._text(own, "gitdir").rstrip("\n"))) == here:
        return
    tmp = os.path.join(own, "gitdir.wd-carry")
    with open(tmp, "w", encoding="utf-8", errors="surrogateescape") as f:
        f.write(here + "\n")
    os.replace(tmp, os.path.join(own, "gitdir"))


def _clean(common, hold):
    """곁에서 짓다 만 것과 그것의 git 폴더를 치운다. git 폴더는 곁으로 옮긴 뒤 함께 지운다 — 지우다 죽으면 어디를 가리키던 것인지 모르는 폴더가 남는다."""
    try:
        own = [e.path for e in os.scandir(os.path.join(common, "worktrees"))
               if e.is_dir(follow_symlinks=False) and gather._text(e.path, "gitdir").startswith(hold + "/")]
    except FileNotFoundError:
        own = []
    for i, path in enumerate(own):
        os.makedirs(hold, exist_ok=True)
        try:
            os.rename(path, os.path.join(hold, f".git-{i}-{os.urandom(4).hex()}"))
        except OSError as e:
            if e.errno != errno.EXDEV:
                raise
            shutil.rmtree(path)
    if os.path.lexists(hold):
        shutil.rmtree(hold)


# ── 관제소 쪽: 나르기 ───────────────────────────────────────────────────────

def carry(conn, issue, from_pc, to_pc):
    """이슈의 워크트리, 커밋 안 한 변경, 증거와 임시 자리를 `to_pc`(빈 글이면 관제소 PC)에 만든다. 못 만들었으면 `NotMoved` 다. 길면 몇 분 걸리고, 두 번 부르면 앞의
    것을 이어 끝낸다. DB 는 읽기만 한다.

    → 사전. 「없었다」와 「못 찾았거나 못 받았다」를 가른다: 하던 워크트리를 못 찾거나 못 받았으면 `NotMoved` 이고, 옮겼지만 빠졌거나 빠졌을지 모르는 것은
    `notes` 와 `skipped` 에 있다.

    - `was` 옛 PC 에 있던 자리(옮길 워크트리가 없으면 없는 칸), `path` 새 워크트리의 자리. 빈 글이면 옮길 워크트리가 없던 이슈이고 `head` 도 빈 글이다
    - `head` 옮긴 브랜치의 끝(브랜치가 없었으면 떠 둔 것의 바탕), `branch` 선 브랜치(브랜치 없이 섰으면 빈 글), `base` 선 커밋
    - `wip` 떠 둔 커밋(없으면 빈 글), `wip_at` 그것을 뜬 epoch 초(없으면 0). 그 뒤로 바뀐 것이 없으면 다시 안 뜨므로 오래된 때일 수 있다
    - `notes` 발사문에 그대로 적을 말
    - `lack` 관제소가 못 받은 것의 한 줄(이슈 로그와 알림이 말한다), `laid_at` 워크트리를 지은 때(새 PC 의 시계, 모르면 0)
    - `others` 이 이슈의 나머지 워크트리. 위의 아홉 칸이 든 같은 꼴이다
    - `skipped` 못 옮긴 것 `[{"path", "size", "why"}]`. 증거와 나머지 워크트리는 못 옮겨도 여기 적고 간다
    - `kept_at` 이 이슈의 증거와 임시 파일을 관제소가 마지막으로 받은 epoch 초(받은 것이 없으면 0), `heard_at` 옛 PC 를 마지막으로 들은 epoch 초(모르면
      0). 거울은 도는 세션의 것만 10분(`feeder.ISSUE_SEC`)마다 받는다. `kept_at` 뒤에 쓴 것은 빠졌을 수 있고 그것은 `skipped` 에 안 선다

    **옛 PC 가 닿는 채로 옮기려면** 부르는 쪽이 먼저 그 세션을 멈추고, `mirror.live(from_pc).rows` 에서 사라진 것을 보고, 그 뒤에 뜬 것을 받아야 한다.
    `feeder` 는 세션이 끝나면 그 워크트리를 무시 파일까지 곧바로 한 번 더 뜬다. `mirror/<PC>/wip.json` 의 `at` 이 사라진 때보다 새로워지기를
    두 번 기다린 뒤(처음 것은 끝나기 앞에 뜨기 시작한 차례일 수 있다) 저장소마다 `gather.pull(키, from_pc)` 을 부르면 마지막 변경까지 온다. 안 기다리면 마지막
    2분까지의 변경이 빠진다. 증거와 임시 자리는 기다려도 더 안 온다."""
    if not from_pc or from_pc == to_pc:
        raise ValueError("다른 PC 의 이슈만 다른 곳으로 옮긴다")
    nums, skipped = _numbers(conn, issue), []
    laid, began = _laid(conn, nums, from_pc)
    found, notes = _trees(conn, nums, from_pc, laid)
    out = {"head": "", "wip": "", "wip_at": 0, "path": "", "branch": "", "base": "", "notes": notes, "others": []}
    for i, (key, top, row) in enumerate(found):
        try:
            got = _tree(key, top, row, from_pc, to_pc, skipped, laid.get(row["path"].rstrip("/")), began)
        except NotMoved as e:
            if not i:
                raise
            skipped.append({"path": row["path"], "size": 0, "why": e.why})
            continue
        if i:
            out["others"].append(got)
        else:
            out.update(got, notes=notes + got["notes"])
    before = conn.execute("SELECT pc FROM pc_move WHERE pc<>'' AND done_at<>'' AND issue_id IN (SELECT value FROM json_each(?)) ORDER BY done_at DESC, id DESC", (json.dumps(sorted(nums)),))
    out.update(_kept(nums, from_pc, to_pc, skipped, [r[0] for r in before]))
    if len(skipped) > SKIPPED_MAX:
        rest = skipped[SKIPPED_MAX:]
        skipped[SKIPPED_MAX:] = [{"path": "", "size": sum(s["size"] for s in rest), "why": f"그 밖 {len(rest)}개"}]
    return {**out, "skipped": skipped}


def _numbers(conn, issue):
    """이 이슈의 번호들. 팀으로 올린 이슈의 폴더, 세션 이름, 머지 요청, 증거는 옛 번호로 남는다."""
    import launchmode
    import teampromote
    new = teampromote.promoted_to(conn, issue) or issue
    return {issue, new, *(n for n in launchmode._numbers(conn, new) if teampromote.promoted_to(conn, n) == new)}


def _laid(conn, nums, pc):
    """`pc` 로 마지막에 옮겨 온 것 → `({거기 지은 자리: 그 워크트리의 칸들과 원본의 PC(`src`)}, 그 뒤 거기서 처음 회차가 뜬 때)`. 옮겨 온 적이 없으면 `({}, None)` 이다.
    때는 `pc` 의 시계이고 모르면 None 이다."""
    import mirror
    marks = json.dumps(sorted(nums))
    m = conn.execute("SELECT * FROM pc_move WHERE to_pc=? AND done_at<>'' AND issue_id IN (SELECT value FROM json_each(?)) ORDER BY done_at DESC, id DESC LIMIT 1", (pc, marks)).fetchone()
    if m is None:
        return {}, None
    more = _more(m)
    trees = {t["path"].rstrip("/"): {**t, "src": more.get("src", m["pc"])} for t in ({**more, "head": m["head"], "wip": m["wip"]}, *(more.get("others") or ())) if t.get("path")}
    bgs = {r[0] for r in conn.execute("SELECT bg_id FROM issue_session WHERE pc=? AND bg_id<>'' AND created>=? AND issue_id IN (SELECT value FROM json_each(?))", (pc, m["done_at"], marks))}
    at = {r["bg"]: r["started_at"] / 1000 for r in mirror.live(pc).rows or [] if r.get("bg") in bgs and r.get("started_at")}
    for bg in bgs - at.keys():
        with contextlib.suppress(OSError, ValueError, KeyError, TypeError, AttributeError):         # 때를 못 읽은 회차는 뺀다
            at[bg] = datetime.datetime.fromisoformat(mirror.read_json(os.path.join(mirror.root(), pc, "jobs", bg, "state.json"))["createdAt"]).timestamp()
    return trees, min(at.values(), default=None)


def _unlisted(pc, lists, laid):
    """`pc` 의 목록에 `laid` 의 워크트리를 더한 것 → `(목록, 적을 말)`. 목록이 그것을 짓기 앞의 것일 때만 더한다: 지은 뒤의 목록에 없으면 거기서 치운 것이다."""
    lack = {p: t for p, t in laid.items() if not any(r["path"].rstrip("/") == p for rows in lists.values() for r in rows)}
    if not lack:
        return lists, []
    at, said = _said_at(pc, "trees.json"), []
    for p, t in lack.items():
        key = next((k for k, rows in lists.items() for r in rows if r["main"] and p.startswith(r["path"].rstrip("/") + "/")), None)
        if key is None or not at or not t.get("laid_at"):
            said.append(f"{pc} 로 옮겨 와 있던 워크트리 {p} 가 관제소가 받은 목록에 없다. 거기서 치웠는지 모른다")
        elif at <= t["laid_at"]:
            lists = {**lists, key: [*lists[key], {"path": p, "branch": t.get("branch") or "", "head": t.get("head") or "", "main": False, "ts": 0}]}
    return lists, said


def _trees(conn, nums, pc, laid=None):
    """그 PC 에 있는 이 이슈의 워크트리 → `([(저장소 키, 그 PC 의 저장소 자리, 행)], 적을 말)`. 세션이 돌던 곳, 마지막 머지 요청의 브랜치, 가장 새 커밋
    순이다. 세션이 돌던 워크트리를 못 찾았으면 다른 것을 그것인 양 내지 않고 `NotMoved` 다. `laid`(`_laid`)는 거기 지었는데 목록이 아직 모를 수 있는 것이다."""
    import mirror
    import tracker
    import workledger
    import wtread
    try:
        lists = wtread._list_of(pc)
        lost = mirror.read_json(os.path.join(mirror.root(), pc, "trees.json")).get("lost") or {}
    except (OSError, ValueError) as e:
        raise NotMoved("unknown", wtread._why_no_list(pc, e)) from None
    lists, unlisted = _unlisted(pc, lists, laid or {})
    bgs = {r["bg_id"] for n in nums for r in conn.execute("SELECT bg_id FROM issue_session WHERE issue_id=? AND bg_id<>''", (n,))}
    live = mirror.live(pc).rows
    at = sorted({r["cwd"].rstrip("/") for r in live or [] if r.get("cwd") and (
        r.get("bg") in bgs or (m := mirror._ISSUE.match(r.get("name") or "")) and int(m[1]) in nums)})
    req = max((r for n in nums for r in tracker.merge_reqs_for(conn, n)), key=lambda r: r["id"], default={})
    out, seen = [], set()
    for key, rows in lists.items():
        top = next((r["path"] for r in rows if r["main"]), "")
        for r in rows:
            if r["main"]:
                continue
            here = {d for d in at if (d + "/").startswith(r["path"].rstrip("/") + "/")}
            seen |= here
            asked = bool(r["branch"]) and r["branch"] == req.get("branch") and req.get("repo") in ("", None, key)
            if here or asked or workledger.issue_of_folder(r["path"]) in nums:
                out.append(((not here, not asked, -r["ts"], r["path"]), (key, top, r)))
    vague = [f"{pc} 의 산 세션 목록을 못 읽어 세션이 돌던 자리를 모른다"] if live is None else []
    if lost:
        vague.append(f"{pc} 가 저장소 {', '.join(sorted(lost))} 의 워크트리 목록을 못 읽었다. 거기 있던 것은 모른다")
    if vague and not out:
        raise NotMoved("unknown", " · ".join(vague))
    away = [d for d in at if d not in seen]
    if not seen and (gone := next((d for d in away if f"/{FALLBACK}/" in d), "")):
        raise NotMoved("unheld", f"세션이 돌던 워크트리 {gone} 가 관제소가 받은 {pc} 의 목록에 없다")
    tops = {r["path"].rstrip("/"): key for key, rows in lists.items() for r in rows if r["main"]}
    said = unlisted
    for d in away:
        top = max((t for t in tops if d == t or d.startswith(t + "/") and f"/{FALLBACK}/" not in d), key=len, default="")
        said += _root_note(pc, tops[top], top, d) if top else [f"세션이 돌던 {d} 는 관제소가 아는 워크트리가 아니다. 거기 둔 커밋 안 한 것은 안 옮겼다"]
    return [x for _rank, x in sorted(out, key=lambda x: x[0])], [*vague, *said]


def _root_note(pc, key, top, at):
    """세션이 저장소 자체(메인 체크아웃)에서 돌았을 때 적을 말 — 관제소가 띄운 세션은 거기서 시작하므로, 떠 둔 것이 없고 못 뜬 것도 없으면(깨끗하다) 말이 없다."""
    import wipsnap
    try:
        snap = max((w for w in wipsnap._refs(gather._repo(key).path, pc).values() if str(w["meta"].get("path") or "").rstrip("/") == top),
                   key=lambda w: w["at"], default=None)
    except (farside.Trouble, wipsnap.WipError) as e:
        return [f"세션이 돌던 저장소 {at} 의 커밋 안 한 변경은 모른다(떠 둔 것을 못 읽었다: {e}). 있었으면 안 옮겨졌다"]
    if snap:
        return [f"세션이 돌던 저장소 {at} 의 커밋 안 한 변경은 안 옮겼다. 관제소 PC 의 저장소에 `{snap['ref']}` 로 떠 둔 것이 있다"]
    return [f"세션이 돌던 저장소 {at}: {x}" for x in _unsnapped(pc, top, top, None)]


def _missed(top, sha, sent):
    """목록에 적힌 끝 커밋 `sha` 가 보내는 것(`sent`)에 안 들었으면 그 말."""
    if not sha or sha in sent:
        return []
    try:
        gather._git(top, "cat-file", "-e", sha + "^{commit}")
    except farside.Trouble:
        return [f"이 워크트리의 마지막 커밋 {sha} 를 관제소가 못 받았다. 그 앞까지만 옮겼다"]
    try:
        if not gather._git(top, "rev-list", "-n1", sha, *("^" + x for x in sent)).strip():
            return []
    except farside.Trouble:
        pass
    return [f"이 워크트리의 끝이던 커밋 {sha} 가 옮긴 것에 없다. 고쳐 쓴 커밋일 수 있고 관제소에는 있다"]


def _unsnapped(pc, top, path, snap):
    """이 워크트리를 못 떴거나 다 못 떴으면 그 말. 떠 둔 것이 없는 것은 커밋 안 한 것이 없어서일 때만 말이 없다."""
    import mirror
    try:
        d = mirror.read_json(os.path.join(mirror.root(), pc, "wip.json"))
        mine = {path, top, os.path.join(top, ".git")}
        bad, part = ([str(e["why"]) for e in d.get(k) or [] if e["path"] in mine] for k in ("errors", "partial"))
        more = d.get("failed", 0) > len(d.get("errors") or [])
    except (OSError, ValueError, AttributeError, TypeError, KeyError):
        return [] if snap else [f"{pc} 가 커밋 안 한 변경을 떴는지 모른다. {LOST}"]
    was = "그 앞에 뜬 것을 옮겼다" if snap else LOST
    if bad:
        return [f"커밋 안 한 변경을 마지막에 못 떴다({bad[0]}). {was}"]
    if more:
        return [f"{pc} 에서 커밋 안 한 변경을 못 뜬 자리가 {d['failed']}곳인데 이 워크트리도 그런지 모른다. {was}"]
    return [f"무시하는 파일은 다 못 떴다({part[0]})"] if part else []


def _wip_of(repo, sha):
    """떠 둔 커밋 `sha` 의 `wipsnap._refs` 행, 관제소에 없으면 None. 다시 닿은 PC 가 새로 떠 ref 가 넘어갔으면 `refs/wip/_carry/` 에 세운다 — 보내려면 ref 가 있어야 한다."""
    import wipsnap
    refs = gather._git(repo, "for-each-ref", "--format=%(refname)", f"--points-at={sha}", "refs/wip/").split() if _knows(repo, sha) else None
    if refs is None:
        return None
    if not refs:
        now, day = time.time(), lambda t: time.strftime("%Y%m%d", time.localtime(t))
        old = {r: x for r, x in gather._refs(repo, HELD).items() if r[len(HELD):len(HELD) + 8] < day(now - gather.GONE_DAYS * 86400)}
        refs = [f"{HELD}{day(now)}-{sha[:12]}"]
        if not gather._move(repo, [(refs[0], sha, ""), *((r, "", x) for r, x in old.items())], "gather carry"):
            raise farside.Failed("떠 둔 것에 ref 를 못 세웠다")
    pc = refs[0].split("/")[2]
    return next((w for w in wipsnap._refs(repo, pc).values() if w["sha"] == sha), None)


def _moved(repo, a, b):
    """두 나무에서 다른 이름들."""
    import wipsnap
    return set(filter(None, wipsnap._git(repo, "diff-tree", "-r", "-z", "--no-renames", "--name-only", a, b)[1].split("\0")))


def _merged(repo, into, sha):
    """`into` 에 `sha` 의 변경을 합친 것 → `(나무, 부딪친 이름들)`."""
    import wipsnap
    tree, *clash = wipsnap._git(repo, "merge-tree", "--write-tree", "--no-messages", "--name-only", "-z", into, sha, ok=(0, 1))[1].split("\0")
    return tree, set(filter(None, clash))


def _as_in(repo, tree, head, names):
    """나무 `tree` 에서 `names` 만 `head` 의 것으로(거기 없으면 뺀다) → 새 나무. 인덱스는 임시 자리의 것이다."""
    import wipsnap
    there = {x.split("\t", 1)[1]: x for x in wipsnap._git(repo, "ls-tree", "-r", "-z", "--full-tree", head)[1].split("\0") if x}
    with wipsnap._temp() as tmp:
        env = wipsnap._env(GIT_INDEX_FILE=os.path.join(tmp, "index"))
        wipsnap._git(repo, "read-tree", tree, env=env)
        lines = [there.get(n) or f"0 {'0' * len(head)}\t{n}" for n in sorted(names, key=lambda n: (n in there, n))]     # 빼는 것이 먼저
        wipsnap._git(repo, "update-index", "-z", "--index-info", env=env, data=wipsnap._nul(lines))
        return wipsnap._git(repo, "write-tree", env=env)[1].strip()


def _onto(repo, head, w):
    """떠 둔 것 `w` 의 변경을 그 바탕 뒤의 커밋 `head` 위로 → `(새로 뜬 커밋이나 빈 글, 다시 안 편 이름들, 못 얹는 까닭이나 빈 글)`. 그 사이의 커밋에 담긴 적이 있는 파일은
    그 뒤에 되돌렸거나 고쳤어도 `head` 의 것으로 둔다 — 세션이 일부러 한 것이다. 몇 번 해도 같은 커밋이다."""
    import wipsnap
    try:
        if wipsnap._git(repo, "merge-base", "--is-ancestor", w["parent"], head, ok=(0, 1))[0]:
            return "", [], f"그 바탕 {w['parent'][:10]} 가 옮긴 커밋 {head[:10]} 에 없어"
        mine, done = _moved(repo, w["parent"], w["sha"]), set()
        for c in wipsnap._git(repo, "rev-list", "--reverse", "--first-parent", "--stdin", data=f"{w['parent']}..{head}\n--\n" + "".join(f"{n}\n" for n in mine))[1].split()[:CARRY_LOOK]:
            tree, clash = _merged(repo, c, w["sha"])
            done |= mine - _moved(repo, c, tree) - clash
        tree, clash = _merged(repo, head, w["sha"])
        if clash - done:
            return "", [], "그 뒤의 커밋과 같은 줄을 고쳐"
        if past := done & (clash | _moved(repo, head, tree)):
            tree = _as_in(repo, tree, head, past)
        if tree == _tree_id(repo, head):
            return "", sorted(past), ""
        when = f"@{w['at']} +0000"
        return wipsnap._git(repo, "commit-tree", "-p", head, "-F", "-", tree, env=wipsnap._env(GIT_AUTHOR_DATE=when, GIT_COMMITTER_DATE=when),
                            data=f"wip: carry\n\n{json.dumps({**w['meta'], 'head': head})}\n")[1].strip(), sorted(past), ""
    except (wipsnap.WipError, OSError) as e:
        return "", [], f"옮긴 커밋 위로 못 얹어({e})"


def _before(repo, t, head, from_pc):
    """`from_pc` 의 것을 못 받은 워크트리에 거기로 옮겨 올 때의 떠 둔 것을 쓴다 → `(펼 것의 행이나 None, 따로 보낼 것의 행이나 None, 적을 말들, 못 옮긴 것의 짧은 말이나
    빈 글)`."""
    if not (sha := t.get("wip")):
        return None, None, [], ""
    if (w := _wip_of(repo, sha)) is None:
        return None, None, [f"{from_pc} 로 옮겨 올 때의 커밋 안 한 변경({sha[:12]})이 이제 관제소에 없어 안 옮겼다"], "그 앞에 떠 둔 변경은 관제소에 없다"
    got, past, why = (sha, [], "") if head in ("", w["parent"]) else _onto(repo, head, w)
    if why:
        return None, w, [f"{from_pc} 로 옮겨 올 때의 커밋 안 한 변경은 {why} 펴지 않았다"], "그 앞에 떠 둔 변경은 펴지 못했다"
    said = []
    if past:
        names = ", ".join(n.encode("utf-8", "replace").decode() for n in past[:5]) + (f" 외 {len(past) - 5}개" if len(past) > 5 else "")
        said = [f"{from_pc} 로 옮겨 올 때의 커밋 안 한 변경 가운데 그 뒤 커밋에 담은 적이 있는 것은 지금 커밋대로 두고 다시 안 폈다({names})"]
    if not got:
        return None, None, said or [f"{from_pc} 로 옮겨 올 때의 커밋 안 한 변경은 옮긴 커밋에 다 들어 있다"], ""
    return _wip_of(repo, got), None, [f"편 것은 {from_pc} 로 옮겨 올 때의 커밋 안 한 변경이다", *said], ""


def _heard_since(pc, top, path, t, began, snap):
    """`pc` 로 옮겨 온 워크트리에서 그 뒤에 바뀐 것을 관제소가 받았나 → `(요약이 말하나, 떠 둔 것 `snap` 이 말하나)`. 요약은 회차가 뜬 뒤에 그 워크트리를 떴다고 적었고
    (`looked` — 떠 두기는 산 세션이 든 폴더와 번호가 같은 워크트리만 뜬다), ref 가 함께 왔다고 볼 만큼 새것이고, 못 뜬 것이 없을 때다 — 그때 떠 둔 것이 없으면 거기서
    커밋했거나 치운 것이다. 때는 모두 `pc` 의 시계다."""
    if began and (_snapped(pc) or 0) >= began + SURE_SEC and _looked(pc, path) >= began and not any(x.endswith(LOST) for x in _unsnapped(pc, top, path, None)):
        return True, True
    since = began or t.get("laid_at")
    return False, bool(snap and since and snap["at"] >= since)


def _tree(key, top, row, from_pc, to_pc, skipped, laid=None, began=None):
    """워크트리 하나를 옮긴다. 뜰 때 뺀 파일은 `skipped` 에 더한다. `laid` 와 `began` 은 `_laid` 의 것이다: `from_pc` 도 옮겨 온 곳이고 거기서 새로 받은 것이 없으면 옮겨
    올 때의 떠 둔 것을 다시 쓰고, 그 뒤의 것을 못 받았다고 말한다."""
    import wipsnap
    branch, path = row["branch"], row["path"].rstrip("/")
    mine = f"refs/pc/{from_pc}/heads/{branch}"
    try:
        repo = gather._repo(key).path
        head = gather._refs(repo, mine).get(mine, "") if branch else ""
        snap = max((w for w in wipsnap._refs(repo, from_pc).values() if w["meta"].get("path") == path), key=lambda w: w["at"], default=None)
    except farside.Trouble as e:
        raise NotMoved(e.code, e.why) from None
    except wipsnap.WipError as e:
        raise NotMoved("failed", f"떠 둔 것을 못 읽었다: {e}") from None
    apart, told, lack, tip = None, [], [], ""
    if laid is not None:
        sure, fresh = _heard_since(from_pc, top.rstrip("/"), path, laid, began, snap)
        if not fresh:
            lack.append(f"{from_pc} 로 옮겨 온 뒤 거기서 바꾼 커밋 안 한 것은 못 받았다")
            told = [f"{lack[0]}. {LOST}", *(f"{from_pc} 로 옮겨 올 때의 말: {x}" for x in laid.get("notes") or ())]
        if not sure and snap and snap["at"] < (laid.get("laid_at") or 0) and snap["sha"] != laid.get("wip"):       # 거기 다시 짓기 앞의 것이다
            snap = None
        try:
            if not head and branch and laid.get("head") and (ref := _held(laid["src"], from_pc, laid)[2]):
                mine, head = ref, laid["head"]
            if not snap and not sure:
                snap, apart, said, short = _before(repo, laid, head, from_pc)
                told[1:1] = said
                lack += [short] if short else []
            # 브랜치 없이 세운 것이라 목록에는 브랜치의 끝이 안 보인다
            if not branch and snap and (y := laid.get("head")) and _knows(repo, y) and wipsnap._git(repo, "merge-base", "--is-ancestor", y, snap["parent"], ok=(0, 1))[0]:
                refs = gather._git(repo, "for-each-ref", "--format=%(refname)", f"--points-at={y}", "refs/pc/", "refs/heads/").split()
                tip = next((x for x in refs if re.fullmatch(r"refs/pc/[^/]+/heads/.+", x)), "")
                where = f"관제소 PC{f' 와 {to_pc} 의 같은 저장소' if to_pc else ' 의 저장소'}에 `{tip}` 로 있다" if tip else "관제소 PC 의 저장소에만 있다"
                told.append(f"브랜치의 끝 {y[:10]} 는 이 워크트리에 없고 {where}")
        except farside.Trouble as e:
            raise NotMoved(e.code, e.why) from None
        except wipsnap.WipError as e:
            raise NotMoved("failed", f"떠 둔 것을 못 읽었다: {e}") from None
    if not head and not snap:
        raise NotMoved("unheld", f"관제소가 이 워크트리의 커밋을 받은 적이 없다({branch or '브랜치 없음'})")
    wip = snap["sha"] if snap else ""
    notes = told + _missed(repo, row["head"], [x for x in (head, wip) if x]) + _unsnapped(from_pc, top.rstrip("/"), path, snap)
    if snap and (was := snap["meta"].get("branch") or "") != branch:
        notes.append(f"떠 둔 변경은 {f'브랜치 {was} 에서' if was else '브랜치 없이'} 뜬 것인데 이 워크트리의 브랜치는 {branch or '없음'} 이다")
    if top and path.startswith(top.rstrip("/") + "/"):
        rel = path[len(top.rstrip("/")) + 1:]
    else:
        rel = f"{FALLBACK}/{os.path.basename(path)}"
        notes.append(f"저장소 밖({path})에 있던 워크트리라 저장소 안의 {rel} 에 세웠다")
    if to_pc:
        try:
            gather.push(key, to_pc, [*([mine] if head else []), *([snap["ref"]] if snap else []), *([apart["ref"]] if apart else []), *([tip] if tip else [])], sec=PUSH_SEC)
        except farside.Trouble as e:
            raise NotMoved(e.code, f"{to_pc} 에 커밋을 못 보냈다: {e.why}") from None
    if apart:
        there = _there(apart["ref"]) if to_pc else apart["ref"]
        notes.append(f"그 변경은 관제소 PC 의 저장소에 `{apart['ref']}` 로" + (f", {to_pc} 의 같은 저장소에 `{there}` 로" if to_pc else "") + f" 있다. `git diff {there}^ {there}` 로 보고 필요한 것만 합친다")
    head = head or snap["parent"]
    got = _make(to_pc, {"repo": key, "branch": branch, "path": rel, "head": head, "wip": wip})
    if got["note"]:
        notes.append(got["note"])
    if snap and snap["meta"].get("op"):
        notes.append(f"떠 둘 때 하던 git 작업({snap['meta']['op']})이 있었다. 그 상태는 안 옮겨졌다")
    if got["seated"]:
        try:
            why = gather.hand_over(key, branch, from_pc, to_pc)
        except farside.Trouble as e:
            why = e.why
        if why:
            notes.append(f"관제소의 브랜치 {branch} 를 새 PC 의 것으로 못 넘겼다: {why}")
    for s in (snap["meta"].get("skipped") or []) if snap else []:
        if isinstance(s, dict):
            skipped.append({"path": os.path.join(path, str(s.get("path") or "")), "size": s.get("size") or 0, "why": str(s.get("why") or "")})
    return {"head": head, "wip": wip, "wip_at": snap["at"] if snap else 0, "was": path, "path": got["path"], "branch": got["on"], "base": got["base"], "notes": notes,
            "laid_at": got.get("at") or 0, "lack": " · ".join(lack)}


def _there(ref):
    """관제소의 `refs/wip/…` 를 `gather.push` 로 보낸 이름."""
    return re.sub(r"^refs/wip/([^/]+)/", r"refs/pc/\1/wip/", ref)


def _make(to_pc, args):
    import errand
    if to_pc:
        try:
            return errand.call(to_pc, "wt_make", args)
        except errand.Unsure as e:
            raise NotMoved("unsure", e.reason) from None
        except errand.Refused as e:
            raise NotMoved(*("old", f"{to_pc} 의 관제소 코드가 옛것이라 워크트리를 못 만든다") if e.code == "name" else (e.code, e.reason)) from None
    try:
        return lay(**errand.TABLE["wt_make"].check(args))
    except errand.Refused as e:
        raise NotMoved(e.code, e.reason) from None
    except farside.Trouble as e:
        raise NotMoved(e.code, e.why) from None


# ── 증거와 임시 자리 ────────────────────────────────────────────────────────

class _Stop(Exception):
    """새 PC 가 더 못 받는다 — 남은 파일도 안 보낸다."""


def _kept(nums, from_pc, to_pc, skipped, before=()):
    """거울이 든 증거와 임시 자리를 보낸다 → 답의 `kept_at`·`heard_at`. 못 보낸 것은 `skipped` 에 적고 던지지 않는다. `from_pc` 의 거울에 없는 이름은 앞서 있던 PC
    (`before`, 가까운 것부터)의 거울에서 채운다 — 옮겨 온 것을 `from_pc` 가 아직 안 올렸을 수 있다. `from_pc` 에서 지운 파일이 다시 설 수 있다."""
    import consolecopy
    import feeder
    import mirror
    have, got = {}, 0                               # 이름 → (거울의 파일, 크기, 몇 번째 앞의 PC)
    for turn, pc in enumerate(dict.fromkeys((from_pc, *before))):
        base = os.path.join(mirror.root(), pc)
        try:
            for kind, pat in mirror._ISSUE_DIRS.items():
                names = os.listdir(os.path.join(base, kind)) if os.path.lexists(os.path.join(base, kind)) else []
                for name in sorted(n for n in names if (m := pat.fullmatch(n)) and int(m[1]) in nums):
                    for parts, path, st in mirror._files(os.path.join(base, kind, name)):
                        rel = "/".join((kind, name, *parts))
                        if stat.S_ISREG(st.st_mode) and not parts[-1].startswith(mirror._TMP) and rel not in have:
                            have[rel] = (path, st.st_size, turn)
                            got = max(got, int(st.st_ctime))        # 받은 때 — 고친 때는 원본의 것이다
        except OSError as e:
            skipped.append({"path": "proof, scratch", "size": 0, "why": f"{pc} 의 거울의 증거와 임시 자리를 다 못 읽었다({e.strerror})"})
    files = [(rel, path, size) for rel, (path, size, _turn) in have.items()]
    lists = {f"scratch/i{n}/{feeder.SKIPPED}" for n in nums}
    for rel, path, _n in files:
        if rel in lists:
            try:
                skipped += [{"path": str(s.get("path") or ""), "size": s.get("size") or 0, "why": str(s.get("why") or "")}
                            for s in mirror.read_json(path)["skipped"]]
            except (OSError, ValueError, AttributeError, TypeError, KeyError):
                skipped.append({"path": rel, "size": 0, "why": "옛 PC 가 안 올린 파일의 목록을 못 읽었다"})
    files = sorted((f for f in files if f[0] not in lists), key=lambda f: (have[f[0]][2], not f[0].startswith("proof/"), f[0].count("/"), f[0]))
    end, room, why = time.monotonic() + KEPT_SEC, consolecopy.ISSUE_MAX, []

    def one(f):
        if why:
            return why[0]
        if time.monotonic() >= end:
            return f"{KEPT_SEC // 60}분 안에 다 못 보냈다"
        try:
            return _send(to_pc, f[0], f[1])
        except _Stop as e:
            why.append(str(e))
            return str(e)
    take = []
    for i, f in enumerate(files):
        room -= f[2]
        if i >= consolecopy.ISSUE_FILES or room < 0:
            skipped += [{"path": rel, "size": n, "why": "이슈 하나의 한도를 넘었다"} for rel, _p, n in files[i:]]
            break
        take.append(f)
    if take:
        with concurrent.futures.ThreadPoolExecutor(KEPT_AT_ONCE) as pool:
            skipped += [{"path": f[0], "size": f[2], "why": no} for f, no in zip(take, pool.map(one, take)) if no]
    return {"kept_at": got, "heard_at": int(mirror._heard(from_pc)[1] or 0)}


def _send(to_pc, rel, path):
    """파일 하나를 `put` 으로 놓는다 → 못 놓은 까닭이나 빈 글. 놓기는 두 번 해도 한 번이라 모르면 한 번 더 한다."""
    import errand
    import issue_file

    def ask(value):
        if not to_pc:
            state, got = errand._outcome(errand.TABLE["put"], errand.TABLE["put"].check(value))
            if state != "done":
                raise errand.Refused(got.get("code") or "failed", got.get("reason") or "")
            return got
        try:
            return errand.call(to_pc, "put", value)
        except errand.Unsure:
            return errand.call(to_pc, "put", value)
    try:
        with os.fdopen(os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC), "rb") as f:
            size = os.fstat(f.fileno()).st_size
            head = {"path": rel, "size": size, "sha256": hashlib.file_digest(f, "sha256").hexdigest()}
            got = ask({**head, "off": 0, "data": ""}) if size > ASK_FIRST else {"at": 0}
            for _ in range(2 * (size // issue_file.PIECE) + 8):
                if got.get("done"):
                    return ""
                f.seek(got["at"])
                got = ask({**head, "off": got["at"], "data": base64.b64encode(f.read(issue_file.PIECE)).decode()})
            return "" if got.get("done") else "다 놓지 못했다"
    except errand.Unsure as e:
        raise _Stop(e.reason) from None
    except errand.Refused as e:
        if e.code == "away":
            raise _Stop(e.reason) from None
        return e.reason
    except OSError as e:
        return f"거울의 파일을 못 읽었다({e.strerror})"


# ── 표시 ──────────────────────────────────────────────────────────────────

MOVE_SEC = 20 * 60              # 마지막 허가 뒤 이만큼 지나야 옮긴다: 허가 9분, 그때 돌던 도구 10분, 여유 1분. 풀면 한 이슈를 둘이 한다


class CameBack(Exception):
    """옮기는 사이에 그 PC 가 돌아왔거나, 돌아왔는지 모르거나, 사람이 「기다린다」를 눌렀다. 아무것도 안 옮겼다."""


def _link(pc):
    import pclink               # 함수 안 — 새 PC 에서 도는 몸통(`lay`)은 안 쓴다
    return next((r for r in pclink.links() if r["name"] == pc), None)


def _stale(m, link):
    """`pc_move` 의 행 `m` 이 앞의 끊김에서 적은 것인가. 적을 때 본 표지(`lost_at` = `<met> <back>`, `pclink.Link`)가 지금의 것과 **같은지로만** 가른다 — 벽시계는 뒤로
    고쳐지고, 허가의 때는 허가를 안 주는 PC 에 없다. 「옮긴다」는 꺼진 것을 봤다는 말이라 그 PC 가 한 번 답하면(거절도 답이다) 옛말이고, 「기다린다」와 옮긴 것은 격리가 끝나
    보통으로 이어져야 옛것이다. 보통으로 이어진 표지가 없는 상태는 이어진 적이 없거나 파일이 깨졌던 것이라 이어졌다는 말이 아니다. 상태를 못 읽었으면 아니라고 한다: 읽지 못한 동안은 어차피 안 옮긴다."""
    if link and link.get("unread"):
        return False
    met, _, back = m["lost_at"].partition(" ")
    if m["choice"] in ("move", SEEN_OFF) and not m["done_at"]:
        return met != str((link or {}).get("met") or "")
    return bool(link and link.get("back")) and back != link["back"]


def _answers(link):
    """이어지지는 않았어도 그 PC 가 다리에 답하고 있나 — 켜져 있다."""
    import pclink
    return bool(link and link["alive"] and (link["state"] == pclink.REFUSED or link.get("on")))


def _tie(link):
    """지금 끊김의 표지 — `pc_move.lost_at` 에 적는다."""
    return f"{(link or {}).get('met') or ''} {(link or {}).get('back') or ''}"


def met_of(link):
    """그 PC 가 마지막으로 답한 때의 표지. 고르기의 폼이 싣고 `choose` 가 견준다."""
    return str((link or {}).get("met") or "")


def _drop_stale(conn, pc, link, now):
    """앞의 끊김의 행을 닫는다. 안 닫으면 이번 것이 그 행을 덮는다. 커밋은 부르는 쪽이 한다."""
    import tracker
    conn.executemany("UPDATE pc_move SET back_at=? WHERE id=? AND back_at=''", [(now, m["id"]) for m in tracker.pc_moves(conn, pc) if _stale(m, link)])


def _said(conn, iid, pc, link):
    """이번 끊김에서 사람이 고른 것(`_word`)."""
    import tracker
    got = {m["issue_id"]: m["choice"] for m in tracker.pc_moves(conn, pc) if not _stale(m, link)}
    return _word(got.get(iid) or "", got.get(0) or "")


def _word(choice, pc_choice):
    """이슈에서 고른 것과 PC 전체에 고른 것 → 듣는 쪽. 이슈의 것이 이긴다. 꺼진 것을 봤다는 말은 그 PC 의 것이라, PC 전체에 했으면 이슈의 「옮긴다」에도 든다."""
    return SEEN_OFF if choice == "move" and pc_choice == SEEN_OFF else choice or pc_choice


def _quiet(pc, link, said, sure):
    """`pc` 의 옛 세션을 두고 옮겨도 된다고 볼 수 없는 까닭, 볼 수 있으면 빈 글. `link` 는 격리 파일을 적은 **뒤에** 읽은 다리의 상태이고 `said` 는 사람이 고른 것이다."""
    import pclink
    if said == "wait":
        return "사람이 「기다린다」를 골랐다"
    if link is not None and link.get("unread"):
        return "다리의 상태를 못 읽었다"
    if link is not None and not pclink.sees_moved(link):
        return "도는 다리가 옛 코드라 옮긴 것을 모른다 — 다리를 다시 띄워야 한다"
    if link is not None and link["alive"] and link["state"] in (pclink.LINKED, pclink.HELD):
        return "다시 이어졌다"
    if sure:
        return ("켜져 있다 — 이어지지는 않지만 다리에 답한다" if _answers(link) else "" if said == SEEN_OFF else "이번에 끊긴 뒤로 꺼진 것을 본 사람이 없다")
    if link is None:
        return "마지막 허가의 때를 모른다"
    try:
        age = pclink.permit_age(link)
    except pclink.PermitUnread as e:
        return str(e)
    return "허가를 준 적이 없다" if age is None else "" if age >= MOVE_SEC else "마지막 허가 뒤 20분이 안 됐다"


def mark(conn, iid, pc, to_pc, now, *, head="", wip="", gen=0, target="", sure=False, more="", then=None):
    """이슈 `iid` 의 `pc` 에 있던 회차를 `to_pc`(빈 글이면 관제소 PC)로 옮겨 갔다고 적는다. `carry` 가 된 뒤, 새 회차를 띄우기 앞에 부른다. 몇 번 불러도, 둘이 함께 불러도 같다.

    격리 파일을 먼저 적고, 그 뒤에 다리의 상태(이어졌나, 허가의 때, 이음의 표지)를 읽고, 그 뒤에 DB 에 적는다. 다리는 거꾸로 상태를 적은 뒤에 파일을 본다
    (`pclink.Link._look_moved`). 그래서 옮기는 순간 돌아온 PC 는 파일을 보거나 여기에 들킨다. 들키면 방금 적은 줄을 거두고 `CameBack` 이다. 파일을 못 적으면 `OSError` 이고
    아무것도 안 옮겼다. `then(옮긴 세션 번호들)` 은 DB 의 표시와 한 커밋에 드는 나머지 쓰기다. 물러설 것이 처음부터 보이면 줄도 안 세운다: 그 줄을 격리의 `clear` 가 읽으면 안 옮긴 세션을 멈춘다.

    옮긴 세션이 새 세션과 함께 돌지 않는 까닭은 PC 마다 다르다.

    - **허가를 주는 PC**: 「마지막 허가 뒤 20분이 지났으면 거기의 배경 세션은 도구를 안 부른다」. 작업자의 훅이 9분 묵은 허가에서 세우고, 다리가 허가의 때를 적은 뒤에 파일을 보므로
      옮긴 뒤로는 새 허가가 안 나간다.
    - **허가를 안 주는 PC**(「사람이 고른다」, 부탁을 모르는 옛 짝, 준 적이 없는 PC. `sure`): 거기의 세션은 스스로 안 멈춘다. 지키는 것은 「**사람이 꺼진 것을 봤고 그 뒤로 이 관제소에
      한 번도 답하지 않았다**」뿐이다. 앞은 이번 끊김에서 한 그 말(`SEEN_OFF`)이 있어야 하고(`_said`), 뒤는 답할 때마다 바뀌는 표지가 그때와 같은 것으로 본다. 그 말이 틀렸으면 옛 세션은
      끊긴 채 계속 일한다. 그래도 이어지는 순간 파일을 봐(이으려 소켓을 열기 앞, 「이어짐」을 적은 바로 뒤, 맥박마다) 문과 콘솔을 닫고 멈춘다. 소켓이 열리고 파일을 보기까지는
      틈이 있다."""
    import sessguard            # 함수 안 — `_link` 와 같다
    import tracker
    if not pc:
        raise ValueError("관제소 PC 에서는 옮기지 않는다")
    with quarantine._alone(pc, "move"):
        link = _link(pc)
        if why := _quiet(pc, link, _said(conn, iid, pc, link), sure):
            raise CameBack(f"{pc}: {why}")
        rows = [r for r in tracker.sessions_for(conn, iid) if r["bg_id"] and r["origin"] in sessguard.BOUND_ORIGINS and not r["moved_at"]
                and (r["pc"] or sessguard._record_pc(r["claude_sid"] or "", r["bg_id"])) == pc]
        # 번호 없는 줄은 떴는지 모르는 띄우기의 것이다 — 이름의 이슈 번호로 찾는다
        sids = [{"sid": "", "bg": "", "issue": iid}, *({"sid": r["claude_sid"] or "", "bg": r["bg_id"], "issue": iid} for r in rows)]
        had = [quarantine._key(s) for s in (quarantine.read(pc) or {}).get("sids", ())]
        quarantine.add(pc, sids, gen=gen, target=target)
        link = _link(pc)
        if why := _quiet(pc, link, _said(conn, iid, pc, link), sure):
            moved = {r["bg_id"] for r in tracker.sessions_for(conn, iid) if r["moved_at"]}         # 이 잠금 밖에서도 적는다(`tracker.moved_late`)
            quarantine.remove(pc, [s for s in sids if quarantine._key(s) not in had and s["bg"] not in moved])
            raise CameBack(f"{pc}: {why}")
        with conn:
            _drop_stale(conn, pc, link, now)
        tracker.session_moved(conn, iid, pc, [r["id"] for r in rows], to_pc, now, head=head, wip=wip, lost_at=_tie(link), more=more,
                              then=then and (lambda: then([r["claude_sid"] for r in rows if r["claude_sid"]])))


def rejoin(conn, pc, target):
    """작업자 `pc` 를 (다시) 세션 PC 로 저장하기 바로 앞에 부른다 — 거기서 멈춘 것을 못 보고 뺀 뒤 다른 PC 에서 이어 간 이슈의 옛 세션을 격리 파일에 적는다. 다리는 저장한
    뒤에 뜨니 파일을 먼저 본다. 끝난 것을 보고 뺀 PC 의 회차(`tracker.pcs_left`)는 뺀다. 못 적으면 `OSError` 이고 저장도 하면 안 된다."""
    import sessguard            # 함수 안 — `_link` 와 같다
    import tracker
    marks = ",".join("?" * len(sessguard.BOUND_ORIGINS))
    rows = conn.execute(f"SELECT DISTINCT issue_id, bg_id, claude_sid FROM issue_session s WHERE pc=? AND bg_id<>'' AND created>=? AND (moved_at<>'' OR EXISTS("
                        f"SELECT 1 FROM issue_session n WHERE n.issue_id=s.issue_id AND n.pc<>s.pc AND n.created>s.created AND n.origin IN ({marks})))",
                        (pc, tracker.pcs_left(conn).get(pc, ""), *sessguard.BOUND_ORIGINS)).fetchall()
    if rows:
        with quarantine._alone(pc, "move"):             # `mark` 가 거두는 줄이 여기서 적은 것일 수 있다
            quarantine.add(pc, [{"sid": r["claude_sid"] or "", "bg": r["bg_id"], "issue": r["issue_id"]} for r in rows], target=target)


# ── 판정 ──────────────────────────────────────────────────────────────────

CHECK_SEC = 300                 # 옮기는 일은 5분 점검이 한다
MOVING, WAITING, ASKING, NOTHING = "moving", "waiting", "asking", "nothing"
SEEN_OFF = "seen"                   # 「꺼졌다, 옮긴다」 — 꺼진 것을 봤다는 말이 든 「옮긴다」. 이것만 스스로 안 멈추는 세션을 옮긴다
CHOICES = ("wait", "move", SEEN_OFF, "")


def verdict(f):
    """끊긴 PC 의 이슈 하나를 어떻게 하나 → `(moving|waiting|asking|nothing, 까닭의 이름)`. 읽지도 고치지도 않는다.

    `f` 의 칸: `lost`(끊겼나) · `age`(마지막 허가 뒤의 초, 준 적이 없으면 None, 못 읽었으면 `"unknown"`) · `hub`(관제소의 망이 끊겼나) · `on`(`pc.on_mode`) ·
    `hand`(설정 `link.move` 가 「사람이 고른다」) · `terminal`·`old`(사람 터미널의 세션, 허가를 보기 전의 훅. 모르면 None) · `to`(갈 PC 가 있나. 모르면 None) ·
    `pc_choice`·`choice`(PC 전체와 이 이슈에 사람이 고른 것. 이슈의 것이 이긴다. 못 읽었으면 None) · `lent`(없어도 된다. `age` 는 None 이지만 걷으려다 진 허가가 거기 남아
    있을 수 있나).

    **모르는 칸이 있으면 `moving` 이 아니다.** 스스로 멈춘다는 보장이 없는 것(`never`·`hand`·`terminal`·`old`)은 사람이 꺼진 것을 봤다고 한 「옮긴다」(`SEEN_OFF`)로만 옮기고,
    그때는 20분을 안 기다린다. 그 말이 없는 「옮긴다」면 다시 묻는다: 고를 때는 스스로 멈출 것뿐이었어도 그 뒤에 달라진다. 까닭 `asked` 는 그 말로 옮긴다는 뜻이다."""
    if f["lost"] is not True:
        return NOTHING, "" if f["lost"] is False else "unknown"
    if f["hub"] is not False:
        return WAITING, "hub" if f["hub"] else "unknown"
    if f["choice"] not in CHOICES or f["pc_choice"] not in CHOICES or f["age"] == "unknown":
        return WAITING, "unknown"
    choice = _word(f["choice"], f["pc_choice"])
    if choice == "wait":
        return WAITING, "chosen"
    if f["to"] is not True:
        return WAITING, "nowhere" if f["to"] is False else "unknown"
    if unsafe := _unsafe(f):
        return (MOVING, "asked") if choice == SEEN_OFF else (ASKING, unsafe)
    if f["on"] != "always" and not choice:
        return ASKING, "sometimes"
    if f["age"] < MOVE_SEC:
        return NOTHING, "early"
    return MOVING, "asked" if choice == SEEN_OFF else ""


def _unsafe(f):
    """옛 세션이 스스로 멈춘다는 보장이 없는 까닭의 이름, 있으면 빈 글."""
    return "hand" if f["hand"] else ("old" if f.get("lent") else "never") if f["age"] is None else "terminal" if f["terminal"] is not False else "old" if f["old"] is not False else ""


def due(age, now, last_check):
    """옮길 시각(epoch) — 마지막 허가 뒤 20분이 지나고 처음 도는 5분 점검의 때다. `last_check` 는 마지막 점검의 때. 이미 지났으면 다음 점검이다."""
    ripe = max(now, now + MOVE_SEC - age)
    return last_check + max(1, math.ceil((ripe - last_check) / CHECK_SEC)) * CHECK_SEC


def due_text(at, now):
    """「15:52 에」, 점검이 늦어 그 때를 넘겼으면 「곧」."""
    return time.strftime("%H:%M 에", time.localtime(at)) if at > now else "곧"


def why_text(why, pc, *, issue=0, repo="", at="", stuck=""):
    """기다리거나 묻는 까닭의 글 — 화면 셋과 알림이 함께 쓴다. `at` 은 `due_text` 의 값이고 `stuck` 은 못 옮긴 까닭의 글(`shown`)이다."""
    j = repo_state.josa
    return {
        "chosen": f"옮기지 않는다 — {j(pc, '이', '가')} 켜지면 이어 간다",
        "asked": "꺼진 것을 봤다고 골라 다음 점검에 옮긴다",
        "hub": "관제소 PC 의 망이 끊긴 것으로 본다. 아무것도 옮기지 않는다",
        "sometimes": "가끔 켜는 PC 라 저절로 옮기지 않는다" + (f". 「옮긴다」를 누르면 {at} 옮긴다" if at else ""),
        "terminal": (f"#{j(str(issue), '은', '는')} " if issue else "") + "사람 터미널에 켜져 있어 저절로 옮기지 않는다",
        "old": "스스로 멈추는지 모르는 옛 세션이라 저절로 옮기지 않는다",
        "hand": "사람이 고르게 설정해 저절로 옮기지 않는다",
        "nowhere": f"{j(repo, '을', '를') + ' ' if repo else ''}받는 다른 PC 가 없다 — {j(pc, '을', '를')} 기다린다",
        "never": "이 관제소가 아직 이은 적이 없는 PC 라 저절로 옮기지 않는다",
        "stuck": f"못 옮겼다 — {stuck}. 다음 점검에 다시 해 본다" if stuck else "못 옮겼다. 다음 점검에 다시 해 본다",
        "unstarted": f"{pc} 에서 옮겼는데 다음 회차를 못 띄웠다 — {stuck}. 고친 뒤 사람이 띄운다",
        "unknown": f"{pc} 의 형편을 못 읽어 옮기지 않는다 — 다음 점검에 다시 본다",
    }.get(why, "")


def choose(conn, pc, iid, choice, *, by, now, met=None):
    """사람이 「기다린다」(`wait`)·「옮긴다」(`move`)·「꺼졌다, 옮긴다」(`SEEN_OFF`)를 고른다. `iid` 0 은 그 PC 전체, `choice` 빈 글은 고른 것을 거둔다. → 거절의 까닭, 됐으면 빈 글. 옮기는 일은 다음
    점검이 한다. 이미 옮긴 이슈의 것은 안 받는다. 「옮긴다」는 **지금 끊겼고 다리에 답도 없는 PC 에만** 받는다: 꺼진 것을 봤다는 말이라 미리 받아 두면 다음 끊김에 쓰인다. `met` 은 사람이 본 화면을 그릴 때의
    이음의 표지(`met_of`)다: 지금의 것과 다르면 그사이 그 PC 가 답한 것이라 안 받는다. 커밋한다."""
    import pclink
    import pcs
    import tracker
    if choice not in CHOICES or type(iid) is not int or iid < 0:
        return "고를 수 없는 값이다"
    if (row := pcs.get(conn, pc)) is None or row["ssh"] == "local":
        return f"{pc} 는 등록된 작업자가 아니다"
    if iid and tracker.get(conn, iid) is None:
        return f"#{iid} 가 없다"
    link = _link(pc)
    if link and link.get("unread"):
        return f"{pc} 의 다리 상태를 못 읽었다 — 잠시 뒤에 다시 고른다"
    if any(m["issue_id"] == iid and m["done_at"] and not _stale(m, link) for m in tracker.pc_moves(conn, pc)):
        return f"#{iid} 는 이미 옮겼다"
    if choice in ("move", SEEN_OFF):
        if link and not pclink.sees_moved(link):
            return f"{pc} 의 다리가 옛 코드라 옮긴 것을 모른다 — 다리를 다시 띄운 뒤에 고른다"
        if _is_lost(pc, link, _codes(time.time()).get(pc, ())) is not True:
            return f"{repo_state.josa(pc, '은', '는')} 이어져 있다 — 끊긴 뒤에만 옮긴다"
        if _answers(link):
            return f"{repo_state.josa(pc, '은', '는')} 켜져 있다 — 이어지지는 않지만 다리에 답한다({link['why']}). 꺼진 뒤에만 옮긴다"
    if met is not None and met != met_of(link):
        return f"그사이 {pc} 의 형편이 바뀌었다 — 지금 값을 보고 다시 고른다"
    with conn:
        _drop_stale(conn, pc, link, now)
        tracker.pc_move_set(conn, pc, iid, choice=choice, by=by, at=now, lost_at=_tie(link))
    return ""


# ── 사실 모으기 ─────────────────────────────────────────────────────────────

GOES = True                     # `go` 에 몸이 있나. 거짓이면 알림은 옮긴다고 말하지 않는다
LOOK = "move-check.json"        # `run/` 아래. 끊긴 PC 가 있을 때만 5분 점검이 적는다: {"at": 점검한 epoch, "hub": 관제소의 망이 끊겼나}
GITHUB = ("github.com", 443)
GITHUB_SEC = 4
KEEP_DAYS = 90                  # 끝난 `pc_move` 행을 두는 날


def _look():
    """마지막 점검이 적은 것, 없거나 두 번을 건너뛰었거나 못 읽으면 빈 사전."""
    import pclink               # 함수 안 — `_link` 와 같다
    try:
        with open(pclink.run_path(LOOK), encoding="utf-8") as f:
            got = json.load(f)
        return got if 0 <= time.time() - got["at"] <= 2 * CHECK_SEC + 60 else {}
    except (OSError, ValueError, TypeError, KeyError):
        return {}


def last_check(now):
    """마지막 5분 점검의 때(`due` 에 넘긴다). 모르면 지금이다."""
    return _look().get("at") or now


def _github():
    try:
        socket.create_connection(GITHUB, GITHUB_SEC).close()
        return True
    except OSError:
        return False


def _codes(now):
    """마지막 PC 점검의 `{PC: 까닭의 이름들}`. 낡았으면 빈 사전."""
    import pcs
    state = pcs.read_state() or {}
    return {p.get("name"): {x.get("code") for x in p.get("reasons") or ()} for p in state.get("pcs") or ()} if now - (state.get("ts") or 0) <= pcs.STATE_FRESH_S else {}


def _is_lost(pc, link, codes):
    """그 PC 가 끊겼나. 다른 작업자를 거쳐 이어졌거나 격리로 이어졌으면 아니다. 다리의 상태를 못 읽었으면 None."""
    import pclink
    import sessguard
    if link and link.get("unread"):
        return None
    if link and link["alive"] and link["state"] in (pclink.LINKED, pclink.HELD):
        return False
    return "down" in codes or bool(sessguard.lost_why(pc))


def _runs(pc):
    """마지막 산 목록에 있던 세션의 행들(예비와, 옮겨서 멈추는 중인 것은 뺀다). 받은 적이 없거나 못 읽으면 None."""
    import mirror
    import sessguard
    rows = mirror.live(pc).rows
    if rows is None:
        return None
    try:
        held = set(quarantine.still(rows, sessguard._held_back(pc)))
    except OSError:
        held = set()
    return [r for r in rows if not r.get("spare") and (r.get("bg") or (r.get("sid") or "")[:8]) not in held]


def facts(conn, now, hub=None, only=None):
    """세션을 받는 작업자마다의 형편 → `{PC: 칸}`. 고치지 않고 망에도 안 묻는다. 그런 PC 가 없으면 SQL 도 없이 빈 사전이다.

    칸: `lost`·`age`·`hub`·`on`·`hand`·`pc_choice`(`verdict` 의 것) · `link`(다리의 상태, 없으면 None) · `seen`(한 번이라도 이어졌나) · `heard`(마지막 산 목록 뒤의
    초나 None) · `running`(도는 배경 세션의 수. 모르면 None) · `moved`(이번 끊김에서 옮긴 이슈들) · `issues`(`{이슈: verdict 의 칸 + repo·live}`. 끊긴 PC 만 채우고,
    못 읽었으면 None. 빼 둔 PC 의 것도 여느 PC 와 같다. `only` 를 주면 그 이슈만) · `unstarted`(거기서 옮겼는데 다음 회차를 못 띄운 이슈들, 같은 꼴에 간 PC `at`. 끊긴
    PC 가 돌아온 뒤에도 뜰 때까지 있다. `shown` 이 까닭을 낸다). `hub` 는 모두 끊겼을 때 관제소의 망을 묻는 함수이고 안 주면 마지막 점검이 적은 것을 쓴다."""
    import defaults
    import mirror
    import pclink
    import pcs
    import tracker
    if not pclink.wants_any():
        return {}
    table = [r for r in pcs.rows(conn) if r["jobs"] == "session" and r["ssh"] != "local" and pclink._is_worker(r["name"])]
    if not table:
        return {}
    links, codes = {r["name"]: r for r in pclink.links()}, _codes(now)
    hand, out = defaults.get(conn, "link.move") == "hand", {}
    for r in table:
        pc, link = r["name"], links.get(r["name"])
        try:
            age = pclink.permit_age(link) if link else None
        except pclink.PermitUnread:
            age = "unknown"
        live, rows = mirror.live(pc), _runs(pc)
        out[pc] = {"lost": _is_lost(pc, link, codes.get(pc, ())), "age": age, "on": r["on_mode"], "hand": hand or bool(link and link.get("hand")), "link": link,
                   "lent": bool(link and link.get("lent")),
                   "seen": live.age is not None or bool(link and (link.get("permit") or link.get("met"))), "heard": live.age,
                   "running": None if rows is None else sum(1 for x in rows if x.get("kind") != "interactive"), "issues": {}}
    gone = [pc for pc, f in out.items() if f["lost"] is True]
    # 이어진 것이 하나라도 **보여야** 관제소의 망이 산 것이다. 못 읽은 PC 는 이어진 것이 아니다
    cut = bool(gone) and not any(f["lost"] is False for f in out.values()) and (hub() if hub else _look().get("hub"))
    for pc, f in out.items():
        moves = [m for m in tracker.pc_moves(conn, pc) if not _stale(m, f["link"])] if f["lost"] is not False else []
        f.update(hub=cut, pc_choice=next((m["choice"] for m in moves if m["issue_id"] == 0), ""), moved=[m["issue_id"] for m in moves if m["done_at"]])
        if f["lost"] is True:
            f["issues"] = _issues(conn, pc, f, gone, {m["issue_id"]: m for m in moves}, only)
        f["unstarted"] = {}
    for m, why, _said in _unstarted(conn):
        if m["pc"] in out and only in (None, m["issue_id"]):
            f = out[m["pc"]]
            f["unstarted"][m["issue_id"]] = {**{k: f[k] for k in ("lost", "age", "hub", "on", "hand", "pc_choice", "lent")}, "choice": "", "to": True, "unsure": False, "busy": False, "terminal": False,
                                             "old": False, "repo": "", "live": 0, "stuck": {"stuck": "unstarted", "why": why}, "at": m["to_pc"]}
    return out


def _issues(conn, pc, f, gone, rows_of, only=None):
    """`pc` 에서 하던 열린 이슈마다의 칸 — 거기로 옮겨 왔지만 아직 회차가 안 뜬 것과, 거기 띄웠는데 떴는지 모르는 것(`unsure`)도 든다. 못 읽으면 None."""
    import mirror
    import pclink
    import pcpick
    import repos
    import sessguard
    import sessionctl
    import tracker
    marks = ",".join("?" * len(sessguard.BOUND_ORIGINS))
    ids = [r[0] for r in conn.execute(f"SELECT DISTINCT s.issue_id FROM issue_session s JOIN issue i ON i.id=s.issue_id WHERE i.state<>'done' AND s.origin IN ({marks}) "
                                      "AND (s.pc=? AND s.bg_id<>'' AND s.moved_at='' OR s.moved_at<>'' AND s.moved_to=?) ORDER BY 1", (*sessguard.BOUND_ORIGINS, pc, pc))]
    sent = [r for r in tracker.errands_open(conn, None, tracker._now()) if r["issue_id"] and r["kind"] != "resume" and r["state"] != "done" and r["payload"].get("pc") == pc]
    done = tracker.moves_by_issue(conn, [r["issue_id"] for r in sent]) if sent else {}
    unsure = {r["issue_id"] for r in sent if (r["created"] or "") > done.get(r["issue_id"], {}).get(pc, "") and (tracker.get(conn, r["issue_id"]) or {}).get("state", "done") != "done"}
    ids = [i for i in sorted({*ids, *unsure}) if only in (None, i)]
    if not ids:
        return {}
    try:
        rows = sessguard.registry_rows()
        with sessguard._paged(sessguard._Page(conn, ids)):
            ids = [i for i in ids if i in unsure or sessguard.far_home(conn, i, rows) == pc]
    except sessguard.RegistryError:
        return None
    blind = f["link"] is not None and not pclink.sees_moved(f["link"])          # 도는 다리가 옛 코드라 `mark` 가 거절한다
    keys, runs, spots, out = repos.keys_of(conn, tracker.tags_by_issue(conn, ids)), mirror.live(pc).rows, pcpick.Facts(conn, rows=rows), {}
    steps = _steps()
    for i in ids:
        # 격리 파일에 있어도 센다 — 파일만 적고 죽은 옮기기는 아직 안 옮긴 것이다
        had = tracker.sessions_for(conn, i)
        bgs, went = {s["bg_id"] for s in had if not s["moved_at"]}, {s["bg_id"] for s in had if s["moved_at"]}
        mine = None if runs is None else [r for r in runs if not r.get("spare") and r.get("bg") not in went and (r.get("bg") in bgs or (m := mirror._ISSUE.match(r.get("name") or "")) and int(m[1]) == i)]
        heeds = [sessionctl.heeds_permit(r.get("sid") or "", pc) for r in mine or () if r.get("kind") != "interactive"]
        try:
            to = keys.get(i, "") in ("", *(() if spots.alone else (repos.NO_REPO,))) or any(spots.takes(p, keys.get(i, "")) == "" for p in ("", *spots.far) if p not in gone)
        except Exception:  # noqa: BLE001 — 못 물은 것은 「없다」가 아니다
            to = None
        m, step = rows_of.get(i) or {"choice": "", "more": "", "done_at": ""}, steps.get(f"{pc}/{i}") or {}
        step = step if _stopped(conn, i, step) else {}
        stuck = _more(m) if not m["done_at"] else {}
        out[i] = {**{k: f[k] for k in ("lost", "age", "hub", "on", "hand", "pc_choice", "lent")}, **({"age": "unknown"} if blind else {}), "choice": m["choice"], "to": to, "unsure": i in unsure, "stuck": stuck if stuck.get("stuck") else None,
                  "busy": bool(step.get("busy")) or any((r.get("status") or "") != "idle" for r in mine or ()), **({"stopped": True} if step else {}),
                  "turn": bool(step.get("turn")) or any(r.get("status") not in (None, "", "idle") for r in mine or ()),
                  "terminal": None if mine is None else any(r.get("kind") == "interactive" for r in mine),
                  "old": None if mine is None or None in heeds else False in heeds, "repo": keys.get(i, ""), "live": None if mine is None else len(mine)}
    return out


def shown(x):
    """화면과 알림이 말할 판정 — 옮기려다 못 옮긴 이슈는 `(waiting, "stuck")` 이고 그 까닭의 글은 `x["stuck"]["why"]` 다. 옮기는 쪽은 `verdict` 를 보고 점검마다 다시 해 본다."""
    if (x.get("stuck") or {}).get("stuck") == "unstarted":
        return WAITING, "unstarted"
    got = verdict(x)
    return (WAITING, "stuck") if got[0] == MOVING and x.get("stuck") else got


def found(got):
    """`facts` 의 값 → `{끊긴 PC: {이슈: (판정, 까닭)}}`(`shown`). 이슈를 못 읽은 PC 는 None 이다."""
    return {pc: None if f["issues"] is None else {i: shown(x) for i, x in f["issues"].items()} for pc, f in got.items() if f["lost"] is True}


def look(conn, now):
    """5분 점검의 `facts`. 모두 끊겼으면 GitHub 에 닿나 물어 관제소의 망을 가르고, 끊긴 PC 가 있으면 점검한 때와 함께 적는다."""
    import pclink
    got = facts(conn, now, lambda: not _github())
    if any(f["lost"] is True for f in got.values()):
        pclink._write_json(pclink.run_path(LOOK), {"at": now, "hub": next(iter(got.values()))["hub"]})
    return got


def close_back(conn, got, now):
    """돌아온 PC 의 행에 `back_at` 을 적어, 고른 것과 옮긴 것이 다음 끊김에 안 남게 한다(`_stale`). 등록에서 빠진 PC 의 것도 닫는다. 닫은 지 `KEEP_DAYS` 가 지난 행은 지운다.
    돌아오지 않는 PC 의 격리 파일은 때가 지나도 안 지운다: 잠들었던 PC 는 언제든 옛 세션과 함께 깨어난다."""
    import pclink
    import tracker
    ids = [(m["id"],) for m in tracker.pc_moves(conn) if (f := got.get(m["pc"])) is None or _stale(m, f["link"])
           or f["lost"] is False and f["link"] and f["link"]["state"] == pclink.LINKED]
    if ids:
        with conn:
            conn.executemany(f"UPDATE pc_move SET back_at='{_stamp(now)}' WHERE id=? AND back_at=''", ids)
            conn.execute("DELETE FROM pc_move WHERE back_at<>'' AND back_at<?", (_stamp(now - KEEP_DAYS * 86400),))


def _stamp(now):
    return time.strftime("%Y-%m-%dT%H:%M:%S", time.localtime(now))


def go(conn, found, now):
    """판정(`found`, 이름은 `facts` 가 낸 것)이 옮기라는 이슈를 발사 대기열의 차례로 하나씩 옮긴다. 이슈마다 하기 앞에 다시 묻고, 하나의 예외가 나머지를 안 세운다. 하나가 몇 분
    걸리니 5분 점검은 새 프로세스(`kick`)에서 부른다. 어디서 죽어도 다음 부름이 잇는다: `carry` 는 다시 불러도 같고, 옮긴 표시와 자리 바꾸기와 다음 회차를 맡기는 것이 한 커밋이다."""
    import tracker
    for pc, said in found.items():
        ids = [i for i, (what, _why) in (said or {}).items() if what == MOVING]
        did, stuck = [], []
        for iid in _in_turn(conn, ids):
            try:
                code, why, *at = _move(conn, iid, pc)
            except CameBack as e:
                code, why, at = "back", str(e), []
            except Exception as e:  # noqa: BLE001 — 뒤의 이슈까지 세우지 않는다
                if conn.in_transaction:
                    conn.rollback()
                code, why, at = "failed", f"옮기다 졌다({type(e).__name__}: {str(e)[:200]})", []
            if code == "moved":
                did.append(iid)
                _start_round(conn, iid)
            elif code and _stick(conn, iid, pc, code, why, tracker._now(), *at):
                stuck.append((iid, why))
        if did or stuck or _uncarded(conn, pc):
            for m, why, _said in _unstarted(conn):
                if m["pc"] == pc:
                    _failed(conn, m, why)
            _tell(conn, pc, did, stuck)
            with conn:
                conn.execute("UPDATE pc_move SET more=json_set(more, '$.card', 1) WHERE pc=? AND back_at='' AND done_at<>'' AND issue_id>0 AND json_valid(more)", (pc,))


def _uncarded(conn, pc=None):
    """옮겼는데 옮긴 알림(`_tell`)이 아직 안 나간 것이 있나 — 커밋과 알림 사이에 죽었다."""
    return conn.execute("SELECT 1 FROM pc_move WHERE (?1 IS NULL OR pc=?1) AND back_at='' AND done_at<>'' AND issue_id>0 AND json_valid(more) AND json_extract(more, '$.card') IS NULL"
                        " AND json_extract(more, '$.src') IS NOT NULL LIMIT 1", (pc,)).fetchone() is not None


FAILED = "맡겨 둔 회차를 못 띄웠다 — "        # `batch._pc_round` 가 로그에 적는 꼴


def _unstarted(conn):
    """옮긴 뒤 다음 회차가 떠야 하는데 뜬 것도 맡긴 것도 기다리는 표식도 없는 이슈 → `[(pc_move 행, 까닭, 사람에게 이미 말했나)]`."""
    import farwait
    import tracker
    out = []
    for m in conn.execute("SELECT m.* FROM pc_move m JOIN issue i ON i.id=m.issue_id WHERE m.done_at<>'' AND i.state IN ('open','doing') AND instr(','||i.tags, ',wait:')=0"
                          " AND json_valid(m.more) AND json_extract(m.more, '$.launch') AND m.id=(SELECT MAX(id) FROM pc_move WHERE issue_id=m.issue_id AND done_at<>'')").fetchall():
        m, iid, row = dict(m), m["issue_id"], tracker.get(conn, m["issue_id"])
        if tracker.has_coord_tag(row["tags"]) or not tracker.is_mine(conn, iid):        # 조정 이슈를 잇는 것은 칸의 조정자다
            continue
        if any(s["bg_id"] and not s["moved_at"] and s["created"] >= m["done_at"] for s in tracker.sessions_for(conn, iid)) or ((held := farwait.read(conn, iid)) and held.round):
            continue
        log = next((r["text"] for r in tracker.logs(conn, iid)[::-1] if r["at"] >= m["done_at"] and r["text"].startswith(farwait.HEAD) and not r["text"].endswith(farwait.TAILS)), "")
        why = log.partition(FAILED)[2] or log.removeprefix(farwait.HEAD).strip() or "까닭이 로그에 없다"
        out.append((m, why, bool(log) and FAILED not in log or bool(_more(m).get("failed"))))
    return out


def _failed(conn, m, why):
    if _more(m).get("failed") != why:
        with conn:
            conn.execute("UPDATE pc_move SET more=? WHERE id=?", (json.dumps({**_more(m), "failed": why}, ensure_ascii=False), m["id"]))


def tell_unstarted(conn):
    """자리를 기다리다 나중에 진 옮긴 회차를 사람에게 한 번 말한다 — 이 이슈를 이을 것이 더 없다. 배치가 이미 알린 것은 적기만 한다."""
    got = [(m, why, said) for m, why, said in _unstarted(conn) if not _more(m).get("failed")]
    new = [(m["issue_id"], why) for m, why, said in got if not said]
    if new:
        import config
        import notify
        ids = " · ".join(f"#{i}" for i, _w in new)
        notify.emit("launch_blocked", f"⛔ 옮긴 이슈를 못 띄웠다: {ids}"[:200], body=f"{new[0][1]}. 고친 뒤 사람이 띄운다",
                    url=f"{config.OPS_SVC_BASE}/issues" + (f"/{new[0][0]}" if len(new) == 1 else ""), prio=4, tags=["no_entry"], lane="alert", about="",
                    dedup="pc-unstarted:" + ",".join(str(m["id"]) for m, _w, said in got if not said), gist=f"옮긴 이슈 {len(new)}건을 못 띄웠다", **({"issue_id": new[0][0]} if len(new) == 1 else {}))
    for m, why, _said in got:
        _failed(conn, m, why)


def _in_turn(conn, ids):
    """발사 대기열의 차례. 조각도 든다 — 띄운 뒤 승격을 못 적은 조각에도 세션이 돈다."""
    import tracker
    return [r[0] for r in conn.execute("SELECT id FROM issue WHERE id IN (SELECT value FROM json_each(?))" + tracker._QUEUE_ORDER, (json.dumps(ids),))]


NEXT = ("occupied", "old", "gone", "refused", "failed")     # 다른 PC 로 해 본다
LATER = ("unsure", "busy", "away", "back", "unread")                  # 다음 점검이 잇는다. 나머지(`unheld`·`unknown`)는 사람에게 말한다


def _asks_move(conn, iid, pc):
    """지금 다시 물은 이 이슈의 칸, 옮길 때가 아니면 None."""
    f = facts(conn, time.time(), only=iid).get(pc)
    x = f and f["lost"] is True and (f["issues"] or {}).get(iid)
    return x if x and verdict(x)[0] == MOVING else None


def _move(conn, iid, pc):
    """이슈 하나를 `pc` 에서 옮긴다 → `("moved", 갈 PC)`, 못 옮겼으면 `(까닭의 이름, 글)`, 옮길 때가 아니면 둘 다 빈 글."""
    import sessguard
    import tracker
    if not (x := _asks_move(conn, iid, pc)):
        return "", ""
    link, asked = _link(pc), (MOVING, "asked")       # 사람이 꺼진 것을 보고 고른 것이면 20분이 지났어도 그 말로 옮긴다: 다리에 답하는 PC 는 `mark` 가 물러선다
    if why := _quiet(pc, link, _said(conn, iid, pc, link), verdict(x) == asked):       # `carry` 는 몇 분이 걸린다. 끝에서 물러설 것이면 안 시작한다
        return "back", f"{pc}: {why}"
    src, before = _source(conn, iid, pc)
    ran = sessguard._ran(conn, iid)
    if x["unsure"] and ran is not None and ran != pc:       # 하던 일은 다른 PC 에 있고 여기에는 떴는지 모르는 것뿐이다
        src, to, got = ran, ran, {"notes": [f"{ran or '관제소 PC'} 에서 하던 워크트리가 그대로 있다", _unsure_note(pc)]}
    elif x["unsure"] and ran is None:                       # 처음 띄우다 끊겼다. 관제소가 받은 것이 없다
        to, got = "", {"notes": [_unsure_note(pc)], "first": True}
    else:
        to, got, bad = _carried(conn, iid, pc, src, before, x)
        if bad:
            return bad
    try:
        if not (x := _asks_move(conn, iid, pc)):
            stop = "", ""
        elif to and (why := sessguard.away_why(to)):
            stop = "away", f"옮겨 갈 {to}: {why}"
        else:
            _mark(conn, iid, pc, to, src, before, got, x, verdict(x) == asked)
            return "moved", to
    except CameBack:
        _give_back(conn, iid, src, to)
        raise
    _give_back(conn, iid, src, to)
    return stop


def _unsure_note(pc):
    return f"{pc} 에서 회차가 떴는지 모른다. 떴다면 거기서 한 것은 여기 없다"


def _give_back(conn, iid, src, to):
    """`carry` 가 `to` 의 것으로 넘긴 관제소의 브랜치를 `src` 의 것으로 되돌린다 — 안 되돌리면 `src` 의 다음 커밋이 `refs/heads` 에 안 닿는다. 그새 누가 옮긴 브랜치는
    그대로 둔다. 못 해도 머지는 `refs/pc/<PC>/heads` 를 써서 안전하다."""
    if not src or src == to:
        return
    try:
        for key, _top, r in _trees(conn, _numbers(conn, iid), src)[0]:
            if not (b := r["branch"]):
                continue
            top, ref, there, shown, other = gather._repo(key).path, f"refs/heads/{b}", f"refs/pc/{src}/heads/{b}", f"refs/pc/{src}/shown/{b}", f"refs/pc/{to}/shown/{b}"
            refs = gather._refs(top, ref, there, shown, *([other] if to else []))
            if refs.get(ref) and refs.get(ref) == refs.get(there) and shown not in refs:
                gather._move(top, [(shown, refs[ref], ""), *([(other, "", refs[other])] if other in refs else [])], "gather give back")
    except (NotMoved, farside.Trouble) as e:
        print(f"[옮기기] #{iid} 의 브랜치를 {src} 의 것으로 못 되돌렸다: {e.why}", flush=True)


def _source(conn, iid, pc):
    """`pc` 로 옮겨 온 뒤 거기서 회차가 뜬 적이 없으면 워크트리의 원본은 그 앞의 PC 에 있다 → `(그 PC, 옮긴 행)`, 아니면 `(pc, None)`. 옮겨 온 PC 의 거울은 아직 그 워크트리를
    모를 수 있어, 거기서 옮기면 커밋 안 한 변경이 말없이 빠진다."""
    import sessguard
    m = conn.execute("SELECT * FROM pc_move WHERE issue_id=? AND done_at<>'' ORDER BY done_at DESC, id DESC LIMIT 1", (iid,)).fetchone()
    if m is None or m["to_pc"] != pc or any(s["pc"] == pc and (s.get("created") or "") >= m["done_at"] for s in sessguard._bound(conn, iid)):
        return pc, None
    return _more(m).get("src", m["pc"]), dict(m)


def _more(m):
    try:
        got = json.loads(m["more"] or "{}")
        return got if isinstance(got, dict) else {}
    except ValueError:
        return {}


def _carried(conn, iid, pc, src, before, x):
    """갈 PC 를 골라 워크트리를 만든다 → `(갈 PC, carry 의 답, None)`, 못 했으면 `(None, None, (이름, 글))`."""
    tried, last = {pc}, None
    skip = set((x.get("stuck") or {}).get("skip") or ())       # 거듭 답이 없던 PC — 다른 곳부터 해 본다
    if src != pc:
        _give_back(conn, iid, src, pc)
    while True:
        to = _target(conn, iid, x["repo"], tried | skip)
        if to is None and skip:
            skip = set()
            continue
        if to is None:
            return None, None, last or ("nowhere", why_text("nowhere", pc, repo=x["repo"]))
        try:
            if to == src:
                old = _more(before)
                return to, {**old, "path": old.get("was") or "", "laid_at": 0, "lack": "",
                            "others": [{**t, "path": t.get("was") or "", "laid_at": 0, "lack": ""} for t in old.get("others") or ()],
                            "notes": [f"{to} 에서 하던 워크트리가 그대로 있다"], "head": before["head"], "wip": before["wip"]}, None
            got = carry(conn, iid, src, to)
            if x["unsure"] and src != pc:
                got["notes"].append(_unsure_note(pc))
            return to, got, None
        except NotMoved as e:
            last = (e.code, f"{to or '관제소 PC'} 로: {e.why}" if e.code in NEXT else e.why)
            if e.code not in NEXT:
                return None, None, (*last, to)
            tried.add(to)


def _target(conn, iid, key, skip):
    """이 이슈가 갈 PC, 없으면 None. 자리가 찼으면 덜 바쁜 곳이고 거기서 줄을 선다. 자리와 부하는 부를 때마다 새로 세고, 옮겨 놓고 아직 안 뜬 이슈를 산 세션으로 친다."""
    import pcpick
    import repos
    if key == "" or key == repos.NO_REPO and not pcpick.hub_only(conn):
        return "" if "" not in skip else None       # 저장소 없는 일은 관제소 PC 가 세션을 받으면 늘 거기다(`pcpick._pinned`)
    f = pcpick.Facts(conn)
    for p in skip:
        f.far.pop(p, None)
    f.hub_runs = f.hub_runs or "" in skip
    if not f.far:
        return "" if f.takes("", key) == "" else None
    for p, n in conn.execute("SELECT m.to_pc, COUNT(*) FROM pc_move m JOIN issue i ON i.id=m.issue_id WHERE m.done_at<>'' AND i.state<>'done' AND instr(','||i.tags||',', ',wait:pc,')"
                             " AND json_valid(m.more) AND json_extract(m.more, '$.launch') AND m.id=(SELECT MAX(id) FROM pc_move WHERE issue_id=m.issue_id AND done_at<>'') GROUP BY m.to_pc"):
        if p == "" or p in f.far:
            live, fresh = f.live(p)
            f._live[p] = (live + n, fresh + n)
    spot = pcpick.pick(conn, iid, key, facts=f)
    return spot.pc if f.takes(spot.pc, key) == "" else None


def _launches(row, x):
    """옮긴 뒤 다음 회차를 바로 띄울 이슈인가 — 일하던 세션이 있었거나 떴는지 모른다. 답이나 때를 기다리며 쉬던 것은 그것이 풀릴 때 뜬다.
    일반 대화는 턴이 돌던 것이 보였을 때만이다. 쉬던 대화는 자리만 옮기고 사람이 다음 글을 보낼 때 뜬다."""
    import tracker
    if tracker.is_chat(row):
        return row["state"] in ("open", "doing") and bool(x["turn"] if "turn" in x else x["busy"])
    waits = any(t.startswith("wait:") and t != "wait:pc" for t in (row["tags"] or "").split(","))
    return row["state"] in ("open", "doing") and bool(x["busy"] or x["unsure"] or (x["live"] != 0 or x.get("stopped")) and not waits)


def _round_of(conn, iid, why):
    """맡길 다음 회차(`issues._auto_launch` 의 인자)."""
    import issues
    import tracker
    last = next((s for s in tracker.sessions_for(conn, iid) if s["origin"] == "launch" and s["bg_id"]), None)
    return {"by": "event", "why": why, "last": issues._park_last(last), "auto_next": bool(last and last["auto_next"]), "caller": "", "lease_kind": "", "kind": issues.ROUND_RESUME}


def _mark(conn, iid, pc, to, src, before, got, x, sure, by=mark):
    """옮긴 표시와 이슈에 딸린 것의 자리와 다음 회차를 한 커밋에 적는다."""
    import farwait
    import pcs
    import tracker
    now, here, got = tracker._now(), to or "관제소 PC", got or {}
    launch, nums, held = _launches(tracker.get(conn, iid), x), _numbers(conn, iid), farwait.read(conn, iid)
    if before and _more(before).get("launch") or held and held.round:
        launch = True
    trees, old = [got, *(got.get("others") or ())], _more(before) if before else {}
    stood = {t["was"]: t["path"] for t in (old, *(old.get("others") or ())) if t.get("was") and t.get("path")}       # `pc` 에 지금 있는 자리 — 옮겨 온 것이면 원본의 자리가 아니다
    more = {k: got.get(k) for k in ("was", "path", "branch", "base", "wip_at", "notes", "skipped", "others", "kept_at", "heard_at", "first", "laid_at", "lack") if got.get(k)}
    more.update(src=src, launch=launch, **({} if by is mark else {"card": 1}), branches=[t["branch"] for t in trees if t.get("branch")])
    spots = [(stood.get(t["was"], t["was"]).rstrip("/"), t["path"].rstrip("/")) for t in trees if t.get("was") and t.get("path")]
    plan = _round_of(conn, iid, f"{pc} 에서 옮겨 온 이슈의 다음 회차") if launch else None

    def rest(sids):
        marks = json.dumps(sids)
        conn.execute("UPDATE perm_ask SET state='expired', reason=?, answered_at=? WHERE state='pending' AND session_id IN (SELECT value FROM json_each(?))",
                     (f"{pc} 가 끊겨 이슈를 옮겼다", now, marks))
        conn.execute("UPDATE launch_sched SET pc=? WHERE issue_id=? AND pc=? AND fired_at IS NULL AND canceled_at IS NULL", (to, iid, pc))
        conn.execute("UPDATE merge_request SET pc=? WHERE pc=? AND state='approved' AND issue_id IN (SELECT value FROM json_each(?)) AND branch IN (SELECT value FROM json_each(?))",
                     (to, pc, json.dumps(sorted(nums)), json.dumps(more["branches"])))
        for a, b in spots:
            conn.execute("UPDATE OR IGNORE show SET pc=?1, pid=0, target=?3||substr(target, length(?2)+1),"
                         " workdir=CASE WHEN workdir=?2 OR substr(workdir, 1, length(?2)+1)=?2||'/' THEN ?3||substr(workdir, length(?2)+1) ELSE workdir END"
                         " WHERE pc=?4 AND (target=?2 OR substr(target, 1, length(?2)+1)=?2||'/')", (to, a, b, pc))
        first = bool(got.get("first"))
        farwait.moved(conn, iid, pc, to, f"{pc} 에서 옮겨 와 " + ("뜨기를 기다린다" if first else f"{here} 에 뜨기를 기다린다"), now, plan)
        tracker.add_log(conn, iid, (f"[PC 옮김] {pc} 에 처음 띄우던 것을 거두고 자리를 다시 고른다" if first else f"[PC 옮김] {pc} → {here}") + (f" · {got['path']}" if got.get("path") else "") + (" · 다음 회차를 띄운다" if launch else " · 기다리던 것이 풀리면 거기서 뜬다")
                        + "".join(f" · {x}" for x in dict.fromkeys(t["lack"] for t in trees if t.get("lack"))), commit=False)
    reg = pcs.get(conn, pc) or {}
    by(conn, iid, pc, to, now, head=got.get("head") or "", wip=got.get("wip") or "", target=reg.get("ssh") or "", sure=sure, more=json.dumps(more, ensure_ascii=False), then=rest)


def _start_round(conn, iid):
    """맡긴 회차를 지금 띄워 본다 — 못 가면 배치의 차례(`batch.resume_on_pc`)가 새 이슈보다 먼저 다시 본다. 두 곳이 겹쳐도 집는 쪽은 하나다(`farwait.take`)."""
    import batch
    import farwait
    import sessguard
    import tracker
    try:
        held = farwait.read(conn, iid)
        if held and held.round:
            if sessguard.waits(why := batch._pc_still(conn, iid, held)[1]):
                farwait.still(conn, iid, why)
            elif not why:
                batch.resume_on_pc(conn, [dict(tracker.get(conn, iid))])
    except Exception as e:  # noqa: BLE001 — 옮긴 것은 이미 적혔다
        if conn.in_transaction:
            conn.rollback()
        print(f"[옮기기] #{iid} 의 다음 회차를 지금 못 띄웠다: {type(e).__name__}: {e}", flush=True)


LATER_MAX = 3                   # `LATER` 가 이만큼 이어지면 사람에게 한 번 말하고, 답이 없던 PC 는 뒤로 미룬다


def _stick(conn, iid, pc, code, why, now, at=None):
    """못 옮긴 까닭을 장부에 적는다. 끊긴 한 번에 이슈마다 로그는 하나다 → 사람에게 처음 말하는 것인가. 다음 점검이 스스로 잇는 것(`LATER`)은 적기만 하다가
    `LATER_MAX` 번째에 말한다. `at` 은 답이 없던 PC 다."""
    import tracker
    link = _link(pc)
    m = next((m for m in tracker.pc_moves(conn, pc) if m["issue_id"] == iid and not _stale(m, link)), None)
    if m and m["done_at"]:
        return False
    was = _more(m) if m else {}
    n = min(LATER_MAX, was.get("n", 0) + 1) if code in LATER else 0
    first = (code not in LATER or n >= LATER_MAX) and not was.get("told")
    more = {"stuck": code, "why": why, "told": bool(was.get("told") or first), "n": n, "skip": sorted({*(was.get("skip") or ()), *([at] if at and n >= LATER_MAX else [])})}
    if more == was:
        return False
    with conn:
        _drop_stale(conn, pc, link, now)
        tracker.pc_move_set(conn, pc, iid, lost_at=m["lost_at"] if m else _tie(link), more=json.dumps(more, ensure_ascii=False))
        if first:
            tracker.add_log(conn, iid, f"[PC 옮기기] {pc} 에서 못 옮겼다 — {why}", commit=False)
    return first


def _tell(conn, pc, did, stuck):
    """끊긴 한 번의 옮긴 알림 — 5분 알림을 갈아 끼운다. 뒤의 점검이 나머지를 옮기면 그때까지의 합으로 다시 갈아 끼운다."""
    import config
    import selfcheck
    import tracker
    f = facts(conn, time.time()).get(pc)
    moved = [m["issue_id"] for m in tracker.pc_moves(conn, pc) if m["done_at"] and m["issue_id"] and not _stale(m, _link(pc))]        # 그새 돌아왔으면 `facts` 는 옮긴 것을 안 댄다
    title, body = moved_text(conn, pc, {"issues": (f or {}).get("issues") or {}, "moved": moved or did}, stuck)
    selfcheck._publish("to_fail", {"name": f"pc_moved:{pc}", "ok": False, "severity": "high", "detail": body, "say": {"fail": title}},
                       url=f"{config.OPS_SVC_BASE}/issues?pc={pc}", slot=f"wd.pc.{pc}")


def _last_move(conn, iid, pc):
    return conn.execute("SELECT to_pc, done_at, more FROM pc_move WHERE issue_id=? AND pc=? AND done_at<>'' ORDER BY id DESC LIMIT 1", (iid, pc)).fetchone()


def moved_text(conn, pc, f, stuck=()):
    """옮긴 알림 → (제목, 본문)."""
    import farwait
    import tracker
    on, seat, acct, rest, bad = {}, 0, 0, 0, []
    for i in f["moved"]:
        m = _last_move(conn, i, pc)
        held = farwait.read(conn, i)
        up = m and next((s for s in tracker.sessions_for(conn, i) if s["origin"] == "launch" and s["bg_id"] and not s["moved_at"] and s["created"] >= m["done_at"]), None)
        if up:
            on[up["pc"] or ""] = on.get(up["pc"] or "", 0) + 1
        elif held and held.round:
            seat += 1
        elif m and _more(m).get("launch") and tracker.WAIT_ACCT_TAG in ((tracker.get(conn, i) or {}).get("tags") or "").split(","):
            acct += 1
        elif m and _more(m).get("failed"):
            bad.append(_more(m)["failed"])
        else:
            rest += 1
    here = [x["stuck"]["why"] for x in (f["issues"] or {}).values() if x.get("stuck")] or [w for _i, w in stuck]
    stay = len(f["issues"] or stuck)
    j = repo_state.josa
    was = [_more(m) for m in (_last_move(conn, i, pc) for i in f["moved"]) if m]
    lack = sum(any(t.get("lack") for t in (x, *(x.get("others") or ()))) for x in was)
    parts = [f"{n}개는 {p or '관제소 PC'} 에서 이어 간다" for p, n in on.items()] + ([f"{seat}개는 자리를 기다린다"] if seat else []) + (
        [f"{acct}개는 계정의 여유를 기다린다"] if acct else []) + ([f"{len(bad)}개는 못 띄웠다({bad[0]})"] if bad else []) + ([f"{rest}개는 답과 예약을 기다린다"] if rest else [])
    tail = f"{stay}개는 {j(pc, '을', '를')} 기다린다" + (f"({here[0]})" if here else "") if stay else ""
    return (f"{pc} 의 이슈 {len(f['moved'])}개를 옮겼다" if f["moved"] else f"{pc} 의 이슈 {stay}개를 못 옮겼다"), ". ".join(x for x in (" · ".join(parts), f"{lack}개는 커밋 안 한 변경이 빠졌을 수 있다" if lack else "", tail) if x)


# ── 조정자 ─────────────────────────────────────────────────────────────────

def _lost_slot(conn, got):
    """칸의 조정자가 끊긴 PC 에 있고 이제 새 세대를 띄워도 되면 `(그 PC, 칸, 사람이 고른 것인가)`, 아니면 None. 열린 조정 이슈에 묶인 조정자는 그 이슈를 옮길 때 함께 놓인다."""
    import coord
    import pclink
    import sessguard
    import sessionctl
    import tracker
    if not any(f["lost"] is True for f in got.values()) or (slot := tracker.coord_slot(conn)) is None:
        return None
    try:
        pc = coord.slot_pc(conn)
    except sessguard.RegistryError:
        return None
    f, bg, sid = got.get(pc), slot["bg_id"], slot.get("sid") or ""
    if not f or f["lost"] is not True or conn.execute(
            "SELECT 1 FROM issue_session s JOIN issue i ON i.id=s.issue_id WHERE s.bg_id=? AND s.moved_at='' AND s.origin IN ('launch','attach') AND i.state<>'done' LIMIT 1", (bg,)).fetchone():
        return None
    blind = f["link"] is not None and not pclink.sees_moved(f["link"])
    what, why = verdict({**{k: f[k] for k in ("lost", "age", "hub", "on", "hand", "pc_choice", "lent")}, **({"age": "unknown"} if blind else {}),
                         "choice": "", "to": True, "terminal": False, "old": {True: False, False: True}.get(sessionctl.heeds_permit(sid, pc))})
    return (pc, slot, why == "asked") if what == MOVING else None


def let_slot_go(conn, got, now):
    """끊긴 PC 의 조정자를 놓는다 — 격리 파일에 적으면 칸이 「사라짐」으로 읽혀(`coord._slot_row`) 다음 부름이 새 세대를 띄우고, 돌아온 옛 조정자는 격리가 멈춘다. 차례와 물러서는
    까닭은 `mark` 와 같다."""
    if not (found := _lost_slot(conn, got)):
        return
    import pcs
    pc, slot, sure = found
    sids = [{"sid": slot.get("sid") or "", "bg": slot["bg_id"], "issue": 0}]
    with quarantine._alone(pc, "move"):
        if _quiet(pc, link := _link(pc), _said(conn, 0, pc, link), sure):
            return
        quarantine.add(pc, sids, target=(pcs.get(conn, pc) or {}).get("ssh") or "")
        if why := _quiet(pc, link := _link(pc), _said(conn, 0, pc, link), sure):
            quarantine.remove(pc, sids)
            print(f"[옮기기] {pc} 의 이슈 조정자를 그대로 둔다: {why}", flush=True)
            return
    print(f"[옮기기] {pc} 의 이슈 조정자 {slot['bg_id']} 를 놓는다 — 다음 부름이 새 세대를 띄운다", flush=True)


# ── 긴 걸음의 프로세스 ──────────────────────────────────────────────────────

def unit():
    """긴 걸음의 임시 유닛의 이름 — 같은 사람의 벌마다 다르다. 같으면 한쪽이 옮기는 동안 다른 쪽이 「이미 돈다」로 읽고 지나간다."""
    import pclink
    return f"watchdog-pc-move{pclink._tail()}"


def kick():
    """긴 걸음을 임시 유닛에 맡긴다 — 5분 점검의 유닛이 끝나도 안 죽는다. 이미 돌면 그것이 한다(이름이 하나다). 못 띄우면 다음 점검이 다시 한다."""
    import sys

    import pclink
    import wdhome
    if wdhome.in_pytest():
        return
    code = os.path.dirname(os.path.abspath(__file__))
    rc, _out, why = pclink._call(["systemd-run", "--user", "--quiet", "--collect", f"--unit={unit()}", "--description=끊긴 PC 의 이슈 옮기기", f"--working-directory={code}",
                                  "--setenv=PYTHONUNBUFFERED=1", *(f"--setenv={k}={os.environ[k]}" for k in pclink.UNIT_ENV if os.environ.get(k) is not None),
                                  "--", sys.executable, os.path.join(code, "pcmove.py"), "go"])
    if rc and "already" not in why:
        print(f"[옮기기] 못 띄웠다: {why}", file=sys.stderr, flush=True)


@contextlib.contextmanager
def _alone():
    """→ 옮기는 프로세스가 나뿐인가."""
    import pclink
    import wdhome
    fd = os.open(wdhome.own_in_test(pclink.run_path("pc-move.lock")), os.O_RDWR | os.O_CREAT | os.O_CLOEXEC, 0o600)
    try:
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            yield False
        else:
            yield True
    finally:
        os.close(fd)


def run(conn_fn):
    """유닛의 몸 — 옮기고, 돌아온 PC 의 것을 견준다."""
    with _alone() as mine, contextlib.closing(conn_fn()) as conn:
        if mine:
            import repohome
            now = time.time()
            got = facts(conn, now)
            repohome.tend(conn, got, now)           # 이슈보다 먼저다 — 몇 초면 되고, 그동안 그 저장소의 머지가 다 선다
            let_slot_go(conn, got, now)
            go(conn, {pc: {i: verdict(x) for i, x in (f["issues"] or {}).items()} for pc, f in got.items() if f["lost"] is True}, now)
            settle_back(conn, now)


def tend(conn_fn, now):
    """5분 점검의 맨 끝에서 부른다. 세션을 받는 다른 PC 가 없으면, 마지막 작업자를 빼며 옮긴 이슈가 못 뜬 것만 말한다. 다른 PC 를 쓴 적이 없으면 DB 도 안 연다."""
    import pclink
    if not pclink.wants_any():
        import errand
        if errand.used():
            with contextlib.closing(conn_fn()) as conn:
                unleft(conn)                # 멈춰 놓고 못 옮긴 채 「그래도 뺐다」면 다음 회차를 이을 것이 여기뿐이다
                tell_unstarted(conn)
        return
    import repohome
    with contextlib.closing(conn_fn()) as conn:
        got = look(conn, now)
        close_back(conn, got, now)
        again(conn, got, now)
        unleft(conn)
        tell_unstarted(conn)
        _tell_unknown(conn, got)
        if _uncarded(conn) or _lost_slot(conn, got) or any(verdict(x)[0] == MOVING for f in got.values() for x in (f["issues"] or {}).values()) or _to_settle(conn, got) or repohome.busy_with(conn, got):
            kick()


def _tell_unknown(conn, got):
    """형편을 못 읽어 못 옮기는 이슈 — 때가 됐는데도 세 번 이어 그러면 한 번 말한다."""
    import tracker
    for pc, f in got.items():
        if f["lost"] is not True or f["hub"] is not False or isinstance(f["age"], int) and f["age"] < MOVE_SEC:
            continue
        why = f"{pc} 의 형편을 못 읽는다"
        told = [(i, why) for i, x in (f["issues"] or {}).items() if verdict(x) == (WAITING, "unknown") and _stick(conn, i, pc, "unread", why, tracker._now())]
        if told:
            _tell(conn, pc, [], told)


# ── 돌아온 PC ───────────────────────────────────────────────────────────────

SEEN = "pc-rounds.json"         # `run/` 아래. 점검마다 이어진 PC 의 산 회차: {PC: {"boot", "heard", "live": {이슈: {"bg": [..], "busy"}}}}
HOOK_SEC = 3 * 86400 - 900      # 이만큼 넘게 끊겼으면 허가를 기다리던 훅이 턴을 끝냈다(훅의 시한 사흘에서 점검 사이의 틈을 뺀 값)
WAKE = "[관제소] {pc} 가 오래 끊겨 있어 도구가 막히고 턴이 끝났다. 이제 다시 이어졌다. 하던 일을 이어서 한다."
SETTLE_SEC = 86400              # 견줄 것을 이만큼 못 읽으면 그만 보고 그렇게 적는다


def _live_rounds(conn, pc, rows):
    """산 목록 `rows` 에 있는 배경 세션을 이슈마다 → `{이슈 번호의 글: {"bg", "busy"}}`."""
    bgs = {(r.get("bg") or (r.get("sid") or "")[:8]): (r.get("status") or "") != "idle" for r in rows or () if not r.get("spare") and r.get("kind") != "interactive"}
    out = {}
    for iid, bg in conn.execute("SELECT DISTINCT s.issue_id, s.bg_id FROM issue_session s JOIN issue i ON i.id=s.issue_id WHERE s.pc=? AND s.moved_at='' AND i.state<>'done'"
                                " AND s.origin IN ('launch','attach') AND s.bg_id IN (SELECT value FROM json_each(?))", (pc, json.dumps(list(bgs)))):
        x = out.setdefault(str(iid), {"bg": [], "busy": False})
        x["bg"].append(bg)
        x["busy"] = x["busy"] or bgs[bg]
    return out


def again(conn, got, now):
    """옮기기 앞에 돌아온 PC — 다시 켜져 세션이 없어진 이슈에는 그 PC 에 다음 회차를 맡기고, 사흘 넘게 끊겨 턴이 끝난 세션에는 이어 하라는 글을 한 번 넣는다. 부팅 번호가 바뀐 것이
    보일 때만이다: 그냥 끝난 세션을 다시 띄우지 않는다. 산 목록이 지금 것이 아니면 아무것도 안 정하고 다음 점검이 앞의 기록과 견준다."""
    import mirror
    import pclink
    import wdhome
    path = wdhome.own_in_test(pclink.run_path(SEEN))
    try:
        with open(path, encoding="utf-8") as f:
            was = json.load(f)
        assert isinstance(was, dict)
    except FileNotFoundError:
        was = {}
    except (OSError, ValueError, AssertionError) as e:
        print(f"[옮기기] 앞 점검의 산 회차를 못 읽었다: {e}", flush=True)
        was = {}
    new, wake = {}, []
    for pc, f in got.items():
        live, old = mirror.live(pc), was.get(pc) or {}
        if live.rows is None or not live.boot:
            new[pc] = old
        elif f["lost"] is not False or live.lost or not f["link"] or f["link"]["state"] != pclink.LINKED:
            new[pc] = {**old, "live": _live_rounds(conn, pc, live.rows)} if old.get("boot") == live.boot else old          # 끊기기 바로 앞의 목록이 앞 점검의 것보다 새것이다
        else:
            cur = _live_rounds(conn, pc, live.rows)
            new[pc] = {"boot": live.boot, "heard": now, "live": cur}
            for i, x in (old.get("live") or {}).items():
                if old["boot"] != live.boot and i not in cur:
                    _again_round(conn, int(i), pc, x, f"{repo_state.josa(pc, '이', '가')} 다시 켜져 세션이 없어졌다", f"{repo_state.josa(pc, '이', '가')} 다시 켜져 없어진 회차를 잇는다")
                elif old["boot"] == live.boot and now - old["heard"] >= HOOK_SEC and x["busy"] and i in cur and not cur[i]["busy"]:
                    wake.append((int(i), pc))
    if new != was:
        pclink._write_json(path, new)
    for iid, pc in wake:            # 적은 뒤에 넣는다 — 두 번 넣느니 한 번 빠지는 쪽이다
        _wake(conn, iid, pc)


def _again_round(conn, iid, pc, x, why, by):
    """`pc` 에서 없어진 회차(`x` 의 `bg`)의 다음 것을 같은 PC 에 맡긴다. 그새 다른 회차가 섰거나 이미 맡겼으면 안 한다."""
    import farwait
    import sessguard
    import tracker
    row, bound = tracker.get(conn, iid), sessguard._bound(conn, iid)
    if row is None or not bound or bound[0]["bg_id"] not in x["bg"] or not _launches(row, {"busy": x["busy"], "unsure": False, "live": 1, **({"turn": x["turn"]} if "turn" in x else {})}):
        return
    if _handed(conn, iid):
        return
    farwait.put(conn, iid, pc=pc, why=why, at=tracker._now(), round=_round_of(conn, iid, by))
    _start_round(conn, iid)


def _handed(conn, iid):
    """맡겨 둔 회차가 아직 기다리나."""
    import farwait
    import tracker
    row = tracker.get(conn, iid)
    return bool(row and tracker.WAIT_PC_TAG in (row["tags"] or "").split(",") and (held := farwait.read(conn, iid)) and held.round)


def _wake(conn, iid, pc):
    import batch
    import tracker
    try:
        batch._inject_live(conn, iid, WAKE.format(pc=pc), lambda t: (tracker.add_log(conn, iid, t), t)[1], tail="오래 끊긴 사이 훅이 턴을 끝냈다", head="[PC 다시 이어짐]", park=False)
    except Exception as e:  # noqa: BLE001 — 뒤의 이슈까지 세우지 않는다
        print(f"[옮기기] #{iid} 를 못 깨웠다: {type(e).__name__}: {e}", flush=True)


def _unsettled(conn):
    return [dict(r) for r in conn.execute("SELECT * FROM pc_move WHERE done_at<>'' AND back_at<>'' AND result IN ('', 'telling') AND issue_id>0 ORDER BY id")]


def _epoch(at):
    return time.mktime(time.strptime(at[:19], "%Y-%m-%dT%H:%M:%S"))


def _snapped(pc):
    """그 PC 의 워크트리를 마지막으로 뜬 epoch 초, 모르면 None."""
    return _said_at(pc, "wip.json")


def _looked(pc, path):
    """그 PC 가 워크트리 `path` 를 마지막으로 뜬 epoch 초, 뜬 적이 없거나 모르면(옛 요약) 0."""
    import mirror
    try:
        return float(mirror.read_json(os.path.join(mirror.root(), pc, "wip.json"))["looked"].get(path) or 0)
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        return 0


def _said_at(pc, name):
    """거울의 글 `name` 에 그 PC 가 적은 때, 모르면 None."""
    import mirror
    try:
        return datetime.datetime.fromisoformat(mirror.read_json(os.path.join(mirror.root(), pc, name))["at"]).timestamp()
    except (OSError, ValueError, KeyError, TypeError):
        return None


def _fresh(pc, m, link):
    """돌아온 `pc` 의 격리가 끝났고 그 뒤에 워크트리를 다시 떴나."""
    import pclink
    if not (link and link.get("alive") and link["state"] == pclink.LINKED):
        return False
    try:
        return quarantine.read(pc) is None and (_snapped(pc) or 0) > _epoch(m["back_at"]) + 1
    except OSError:                     # 격리 파일을 못 읽었다(`Unread`)
        return False


def _to_settle(conn, got):
    return any(m["pc"] in got and _fresh(m["pc"], m, got[m["pc"]]["link"]) for m in _unsettled(conn))


def settle_back(conn, now):
    """돌아온 PC 의 옛 자리를 옮길 때 쓴 것과 견준다. 같으면 말이 없고, 더 한 것이 있으면 산 세션에 한 번, 없으면 이슈 로그와 알림으로 그것이 있는 ref 를 말한다. 아무것도 합치지 않는다."""
    for m in _unsettled(conn):
        if not _fresh(m["pc"], m, _link(m["pc"])):
            continue
        try:
            more = _beyond(conn, m)
        except (NotMoved, farside.Trouble) as e:
            if now - _epoch(m["back_at"]) > SETTLE_SEC:
                _settled(conn, m, "unknown", f"[PC 돌아옴] {m['pc']} 에서 더 한 것이 있는지 못 견줬다 — {e.why}. 그 PC 의 워크트리는 그대로 있다")
            continue
        except Exception as e:  # noqa: BLE001 — 뒤의 이슈까지 세우지 않는다
            print(f"[옮기기] #{m['issue_id']} 를 못 견줬다: {type(e).__name__}: {e}", flush=True)
            continue
        if more:
            _tell_beyond(conn, m, more)
        else:
            _settled(conn, m, "same")


def _settled(conn, m, result, log=""):
    import tracker
    with conn:
        conn.execute("UPDATE pc_move SET result=? WHERE id=?", (result, m["id"]))
        if log:
            tracker.add_log(conn, m["issue_id"], log, commit=False)


def _beyond(conn, m):
    """옮긴 뒤 옛 자리에서 더 한 것 → `[(저장소 키, ref, 말)]`."""
    import wipsnap
    pc, more, out = m["pc"], _more(m), []
    was = {t["was"].rstrip("/"): t for t in ({**more, "head": m["head"], "wip": m["wip"]}, *(more.get("others") or ())) if t.get("was")}
    if conn.execute("SELECT to_pc FROM pc_move WHERE issue_id=? AND done_at<>'' ORDER BY id DESC LIMIT 1", (m["issue_id"],)).fetchone()[0] == pc:
        return []                   # 그 뒤에 이 PC 로 돌아왔다 — 지금 하는 일의 자리다
    trees, notes = _trees(conn, _numbers(conn, m["issue_id"]), pc)
    for key in {k for k, _top, _r in trees}:
        gather.pull(key, pc)
    for key, _top, r in trees:
        path, repo = r["path"].rstrip("/"), gather._repo(key).path
        t, ref = was.get(path) or {}, f"refs/pc/{pc}/heads/{r['branch']}"
        head = gather._refs(repo, ref).get(ref, "") if r["branch"] else ""
        if head and head != t.get("head") and not (t.get("head") and _holds(repo, t["head"], head)):
            out.append((key, ref, f"커밋 {head[:12]}"))
        snap = max((w for w in wipsnap._refs(repo, pc).values() if w["meta"].get("path") == path), key=lambda w: w["at"], default=None)
        if snap and snap["sha"] != t.get("wip") and not (t.get("wip") and _tree_id(repo, t["wip"]) == _tree_id(repo, snap["sha"])):
            out.append((key, snap["ref"], f"커밋 안 한 변경 {snap['sha'][:12]}"))
        if not r["branch"] and r.get("head") and r["head"] != t.get("head") and not (t.get("head") and _knows(repo, r["head"]) and _holds(repo, t["head"], r["head"])):
            out.append((key, snap["ref"] if snap else "", f"브랜치 없이 한 커밋 {r['head'][:12]}({path})"))
    if notes and not out:
        raise NotMoved("unsure", " · ".join(notes))
    return out


def _knows(repo, sha):
    """그 커밋이 관제소에 있나. 브랜치 없이 한 커밋은 떠 둔 것에 딸려 올 때만 온다."""
    try:
        return gather._git(repo, "cat-file", "-t", sha).strip() == "commit"
    except farside.Trouble:
        return False


def _holds(repo, sha, old):
    """`old` 가 `sha` 의 조상인가 — 옮길 때 이미 가진 것이다."""
    return bool(sha) and gather._git(repo, "merge-base", sha, old).strip() == old


def _tree_id(repo, sha):
    return gather._git(repo, "rev-parse", sha + "^{tree}").strip()


def _tell_beyond(conn, m, more):
    """더 한 것을 한 번 알린다. 산 세션에 넣기 앞에 `telling` 을 적는다: 거기서 죽으면 다시 넣지 않고 로그와 알림으로 말한다."""
    import batch
    import tracker
    pc, iid = m["pc"], m["issue_id"]
    at = conn.execute("SELECT to_pc FROM pc_move WHERE issue_id=? AND done_at<>'' ORDER BY id DESC LIMIT 1", (iid,)).fetchone()[0]
    there = {}          # 거기 놓인 이름 — 떠 둔 것은 작업자에서 이름이 다르다
    if at:
        for key in {k for k, r, _t in more if r}:
            refs = [r for k, r, _t in more if k == key and r]
            try:
                gather.push(key, at, refs, sec=PUSH_SEC)
                there.update({(key, r): _there(r) for r in refs})
            except farside.Trouble as e:
                print(f"[옮기기] {at} 에 견줄 커밋을 못 보냈다: {e.why}", flush=True)
    what = " · ".join((f"{t} — {there.get((k, ref), ref)}" + (f"(관제소에만 있다. {at} 에 못 보냈다)" if at and (k, ref) not in there else "")) if ref
                      else f"{t} — 관제소에 안 왔다. 그 PC 에서 본다" for k, ref, t in more)
    text = (f"[관제소] 이슈 #{iid} 를 옮긴 뒤 옛 PC {pc} 가 돌아왔다. 거기에 옮길 때는 없던 것이 있다: {what}. 옮긴 때의 끝은 {m['head'][:12] or '없음'}"
            f"{', 떠 둔 것은 ' + m['wip'][:12] if m['wip'] else ''} 이다. 지금 워크트리와 견줘 필요한 것만 합쳐라. 관제소는 아무것도 합치지 않았고 그 PC 의 워크트리와 커밋도 그대로 있다.")
    line = f"[PC 돌아옴] {pc} 에 옮긴 뒤 더 한 것이 있다 — {what}"
    st = "undelivered"
    if m["result"] == "":
        _settled(conn, m, "telling", line)
        try:
            st, _said = batch._inject_live(conn, iid, text, lambda t: (tracker.add_log(conn, iid, t), t)[1], tail="견주는 일은 그 세션이 한다", head="[PC 돌아옴]", park=False)
        except Exception as e:  # noqa: BLE001 — 아래의 알림이 대신한다
            print(f"[옮기기] #{iid} 에 못 알렸다: {type(e).__name__}: {e}", flush=True)
    if st not in ("delivered", "held"):
        import config
        import notify
        notify.emit("watch_fail", f"{pc} 다시 닿음 — #{iid} 에 더 한 것이 있다", body=what, url=f"{config.OPS_SVC_BASE}/issues/{iid}", prio=4, issue_id=iid, dedup=f"pc-beyond:{m['id']}",
                    about="", gist="다시 닿은 PC 에서 더 한 것이 있다")
    _settled(conn, m, "told")


# ── 이어진 채 옮기기(빼기의 「지금 옮긴다」) ──────────────────────────────────

LEAVE = "pc-leave-move.json"    # `run/` 아래. {"<PC>/<이슈>": {"at": 빼기를 시작한 때, "bg": [멈추라 한 세션들], "busy": 일하던 것이었나(모르면 참), "turn": 턴이 도는 것이 보였나, "handed": 빼기가 그쳐 같은 PC 에 회차를 맡겼나, "gone": 산 목록에서 사라진 것을 본 때, "base": 그때까지 온 마지막 떠 둔 때, "snaps": [그 뒤의 것]}}. 떠 둔 때는 그 PC 의 시계라 저희끼리만 견준다
STEP_SEC = 3600                 # 이보다 오래된 걸음은 처음부터 다시 기다린다
CLEAR_SEC = 60                  # 하나를 옮긴 뒤 다리가 격리를 비우고 다시 잇기를 기다리는 시간. 넘으면 나머지는 다음 회차가 한다


def _steps():
    import pclink
    try:
        with open(pclink.run_path(LEAVE), encoding="utf-8") as f:
            got = json.load(f)
        return got if isinstance(got, dict) else {}
    except (OSError, ValueError):
        return {}


def _keep(name, x):
    """걸음 하나를 적는다(None 이면 지운다). 부르는 쪽이 빼기의 차례(`pcleave._turn`)를 쥐고 있다."""
    import pclink
    import wdhome
    got = {k: v for k, v in _steps().items() if k != name}
    pclink._write_json(wdhome.own_in_test(pclink.run_path(LEAVE)), {**got, name: x} if x else got)


def _stopped(conn, iid, x):
    """「지금 옮긴다」가 멈춘 세션(`x` 는 `_steps` 의 값)이 아직 이 이슈의 마지막 회차인가 — 그러면 그것을 이을 것은 여기뿐이다."""
    import sessguard
    bound = sessguard._bound(conn, iid) if x else ()
    return bool(bound) and bound[0]["bg_id"] in (x.get("bg") or ())


def _leaving(conn, pc):
    """`pc` 를 빼는 중이면 `(시작한 때, 지금 옮기나)`, 아니면(취소했다) None. 못 물리게 된 뒤에도 None 이다."""
    import pcleave
    import pcs
    got = pcleave.read(pcs.get(conn, pc))
    return (str(got.get("at") or "-"), got.get("how") == "move") if got and not got.get("cut") else None


def _going(conn, pc, iid):
    """빼는 `pc` 의 이슈 `iid` 를 옮기는 중이면 빼기를 시작한 때, 아니면 None. 「지금 옮긴다」가 세션을 이미 멈췄으면 「기다린다」로 바꿔도 끝까지 옮긴다: 빼는 PC 에는 다시 못
    뜨고, 그냥 두면 커밋 안 한 변경과 워크트리를 모르는 회차가 다른 PC 에 뜬다."""
    got = _leaving(conn, pc)
    return got[0] if got and (got[1] or _stopped(conn, iid, _steps().get(f"{pc}/{iid}"))) else None


def owes(conn, pc):
    """「지금 옮긴다」가 `pc` 에서 멈춰 놓고 아직 안 옮긴 이슈가 있나. 멈춘 것이 없으면 SQL 이 없다."""
    return any(_stopped(conn, int(iid), x) for name, x in _steps().items() for at, _, iid in [name.rpartition("/")] if at == pc)


def leave_all(conn, pc):
    """이어진 `pc` 에서 하던 열린 이슈를 모두 다른 PC 로 옮긴다. 갈 수 있는 데까지 가고 남은 까닭을 답한다(없으면 빈 글). 빼기의 걸음이 5분마다 다시 부른다.
    그새 빼기를 취소하면 거기서 그치고 멈춘 세션을 같은 PC 에서 잇는다. 「기다린다」로 바꿨으면 이미 멈춘 것만 옮긴다.

    하나를 옮길 때마다 다리가 돌아오기를 기다린다. 안 돌아왔으면 더 안 기다린다: 나머지는 저마다 곧바로 까닭을 말하고 다음 점검이 잇는다."""
    import sessguard
    marks = ",".join("?" * len(sessguard.BOUND_ORIGINS))
    ids = [r[0] for r in conn.execute(f"SELECT DISTINCT s.issue_id FROM issue_session s JOIN issue i ON i.id=s.issue_id WHERE i.state<>'done' AND s.origin IN ({marks}) "
                                      "AND (s.pc=? AND s.moved_at='' AND s.bg_id<>'' OR s.moved_at<>'' AND s.moved_to=?)", (*sessguard.BOUND_ORIGINS, pc, pc))]
    left, moved = [], False
    for iid in _in_turn(conn, ids):
        if moved:
            _wait_clear(pc)
        moved = False
        if _leaving(conn, pc) is None:
            break
        if _going(conn, pc, iid) is None:
            if f"{pc}/{iid}" in _steps():
                _keep(f"{pc}/{iid}", None)
            continue
        try:
            if sessguard.far_home(conn, iid) != pc:
                continue
            why = move_live(conn, iid, pc)
        except Exception as e:  # noqa: BLE001 — 뒤의 이슈까지 세우지 않는다
            if conn.in_transaction:
                conn.rollback()
            why = getattr(e, "why", "") or str(e) or type(e).__name__
        moved = not why
        if why:
            left.append(f"#{iid} {why}")
    if _leaving(conn, pc) is None:
        _hand_back(conn)
        return "정리를 취소했다"
    return " · ".join(left[:3]) + (f" 외 {len(left) - 3}개" if len(left) > 3 else "")


def _wait_clear(pc):
    """앞의 이슈를 옮기며 적은 격리 파일을 다리가 비우고 보통으로 다시 이을 때까지. 멈춘 것을 본 세션이라 보통 몇 초다."""
    import sessguard
    until = time.monotonic() + CLEAR_SEC
    while (quarantine.holding(pc) or sessguard.away_why(pc)) and time.monotonic() < until:
        time.sleep(0.5)


def _hand_back(conn):
    """「지금 옮긴다」가 세션을 멈춘 뒤 그 빼기가 그쳤으면 같은 PC 에 다음 회차를 한 번 맡긴다. 사람이 그새 다시 띄웠거나 새 회차가 섰으면 걸음만 지운다. 맡긴 회차가 자리를
    기다리는 동안에는 걸음을 둔다: 그새 다시 빼면 그것으로 멈춘 이슈를 옮긴다(`_going`)."""
    import sessguard
    for name, x in _steps().items():
        pc, _, iid = name.rpartition("/")
        if _leaving(conn, pc) is not None:
            continue
        waits = _stopped(conn, int(iid), x) and not sessguard.live_bound(conn, int(iid), sessguard.registry_rows())
        if waits and not x.get("handed"):
            _again_round(conn, int(iid), pc, x, "정리를 취소해 멈춘 세션을 다시 잇는다", f"{pc} 의 정리를 취소해 멈춘 회차를 잇는다")
            waits = _stopped(conn, int(iid), x)
        now = {**x, "handed": True} if waits and _handed(conn, int(iid)) else None
        if now != x:
            _keep(name, now)


def unleft(conn):
    """취소한 빼기가 멈춰 둔 회차를 5분 점검이 잇는다(`_hand_back`). 빼기가 도는 중이면 그쪽이 한다. 멈춘 것이 없으면 SQL 이 없다."""
    if _steps():
        import pcleave
        with pcleave._turn(False) as mine:
            if mine:
                _hand_back(conn)


def move_live(conn, iid, pc):
    """이어진 `pc` 의 이슈 하나를 한 걸음 민다 → 아직인 까닭, 옮겼으면 빈 글. 세션을 멈추고, 산 목록에서 사라진 것을 보고, 그 뒤에 두 번 뜬 것을 받아 옮긴다.
    그 PC 를 「지금 옮긴다」로 빼는 중이거나 그것이 이미 멈춘 이슈일 때만 된다(`_going`). 운반하는 몇 분 사이에 취소했거나 누가 그 세션을 다시 깨웠으면 `CameBack` 이고 아무것도 안 옮겼다."""
    import dispatch
    import mirror
    import sessguard
    import tracker
    name = f"{pc}/{iid}"
    if (at := _going(conn, pc, iid)) is None:
        raise CameBack(f"{pc} 의 정리를 취소했다")

    def ours(rows):
        nums, bgs = _numbers(conn, iid), {s["bg_id"] for s in tracker.sessions_for(conn, iid) if s["bg_id"]}
        return [r for r in rows or () if r.get("bg") in bgs or (m := mirror._ISSUE.match(r.get("name") or "")) and int(m[1]) in nums]

    def running():
        live = mirror.live(pc)
        if live.rows is None or live.lost or sessguard.away_why(pc):
            raise CameBack(f"{pc} 의 산 목록을 못 읽어 세션이 멈췄는지 모른다")
        return live, ours(live.rows)
    live, mine = running()
    x = _steps().get(name) or {}
    if mine and not (_leaving(conn, pc) or ("", False))[1]:      # 「기다린다」로 바뀌었다
        if x.get("gone") or x.get("at") != at:                  # 멈춘 뒤에 누가 다시 띄웠다
            _keep(name, None)
        return "세션이 끝나기를 기다린다"
    if x and (x.get("at") != at or x.get("gone") and time.time() - x["gone"] > STEP_SEC):       # 앞의 빼기의 걸음은 그 뒤에 한 일을 모른다
        x = {"at": at, **({k: x[k] for k in ("bg", "busy", "turn") if k in x} if _stopped(conn, iid, x) else {})}
    if mine:
        if any(r.get("kind") == "interactive" for r in mine):
            return "사람 터미널에 켜져 있다 — 거기서 끝낸다"
        bgs = [r.get("bg") or (r.get("sid") or "")[:8] for r in mine]
        _keep(name, {"at": at, "bg": sorted({*(x.get("bg") or ()), *bgs}), "busy": bool(x.get("busy") or any((r.get("status") or "") != "idle" for r in mine)),
                     "turn": bool(x.get("turn") or any(r.get("status") not in (None, "", "idle") for r in mine))})
        whys = []
        for bg in bgs:
            try:
                done, out = dispatch.stop_session(bg)
            except subprocess.TimeoutExpired:           # `errand.Unsure` 도 이것이다
                done, out = False, "멈췄는지 모른다"
            if not done:
                whys.append(f"{bg}: {' '.join(str(out).split())[:120]}")
        return "세션을 멈추는 중이다" + (f" — 안 멈춘다({' · '.join(whys)})" if whys else "")
    if sessguard._sent(conn, iid, live.rows, None, (), False).why:
        return "떴는지 모르는 띄우기가 있다"
    src, before = _source(conn, iid, pc)
    if src == pc:                       # 옮겨 온 뒤 아직 안 뜬 이슈면 뜰 것이 여기 없다
        if not x.get("gone"):
            _keep(name, {**x, "at": at, "gone": time.time(), "base": _snapped(pc) or 0, "snaps": []})
            return "멈춘 세션의 마지막 변경을 뜨기를 기다린다"
        if (snap := _snapped(pc)) is None:
            return "멈춘 세션의 마지막 변경을 떴는지 모른다"
        snaps = sorted({*x["snaps"], *([snap] if snap > x["base"] else [])})
        if len(snaps) < 2:
            _keep(name, {**x, "snaps": snaps})
            return "멈춘 세션의 마지막 변경을 뜨기를 기다린다"
        for key in {k for k, _t, _r in _trees(conn, _numbers(conn, iid), pc)[0]}:
            gather.pull(key, pc)
    import repos
    cell = {"repo": repos.keys_of(conn, tracker.tags_by_issue(conn, [iid])).get(iid, ""), "unsure": False, "busy": bool(x.get("busy")), "turn": bool(x.get("turn")), "live": int(bool(x.get("bg")))}
    to, got, bad = _carried(conn, iid, pc, src, before, cell)
    if bad:
        return bad[1]
    if to and (why := sessguard.away_why(to)):
        _give_back(conn, iid, src, to)
        return why

    def by(conn, iid, pc, to, now, *, head, wip, target, sure, more, then):
        """격리 파일을 먼저 적는다: 멈춘 세션이 나중에 이어 떠도 다리가 멈춘다. 그동안 그 PC 는 격리로 이어지지만 멈춘 것을 이미 본 세션이라 몇 초면 비운다. 그 뒤에 **쓰기 잠금을 쥔
        채** 취소했나, 그 세션을 깨우는 부탁이 가는 중인가를 다시 묻고 같은 커밋에 옮긴 표시를 적는다. 깨우는 쪽은 제 행을 적은 뒤에 이 표시를 다시 본다(`dispatch._takes`). 그래서
        어느 차례로 겹쳐도 하나는 물러선다."""
        with quarantine._alone(pc, "move"):
            if running()[1]:
                raise CameBack(f"{pc}: 멈춘 세션이 다시 떴다")
            rows = [r for r in tracker.sessions_for(conn, iid) if r["bg_id"] and r["origin"] in sessguard.BOUND_ORIGINS and not r["moved_at"] and r["pc"] == pc]
            sids = [{"sid": "", "bg": "", "issue": iid}, *({"sid": r["claude_sid"] or "", "bg": r["bg_id"], "issue": iid} for r in rows)]
            had = [quarantine._key(s) for s in (quarantine.read(pc) or {}).get("sids", ())]
            quarantine.add(pc, sids, target=target)
            try:
                if conn.in_transaction:
                    conn.commit()
                conn.execute("BEGIN IMMEDIATE")
                now_rows = mirror.live(pc).rows
                why = ("정리를 취소했다" if _going(conn, pc, iid) != at else "멈춘 세션이 다시 떴다" if ours(now_rows) else sessguard._sent(conn, iid, now_rows, rows, (), False).why)
                if why:
                    raise CameBack(f"{pc}: {why}")
                # 때는 잠금을 쥔 지금이다 — 앞의 `now` 면 잠금을 기다리는 사이에 시킨 띄우기가 옮긴 뒤의 것으로 읽힌다(`sessguard.moved_off`)
                tracker.session_moved(conn, iid, pc, [r["id"] for r in rows], to, tracker._now(), head=head, wip=wip, lost_at=_tie(_link(pc)), more=more,
                                      then=lambda: then([r["claude_sid"] for r in rows if r["claude_sid"]]))
            except BaseException:
                if conn.in_transaction:
                    conn.rollback()
                quarantine.remove(pc, [s for s in sids if quarantine._key(s) not in had])
                raise
    try:
        _mark(conn, iid, pc, to, src, before, got, cell, False, by=by)
    except Exception:
        if conn.in_transaction:
            conn.rollback()
        _give_back(conn, iid, src, to)
        raise
    _keep(name, None)
    _start_round(conn, iid)
    return ""


# ── 알림의 글 ───────────────────────────────────────────────────────────────

def _sessions(f):
    return "도는 세션이 몇인지 모른다" if f["running"] is None else f"도는 세션 {f['running']}개"


def lost_text(pc, f, now):
    """끊긴 PC 의 알림 → (제목, 본문). 옮기는 몸이 없는 동안(`GOES`)은 세션 수까지만 말한다."""
    n, plain = _sessions(f), (f"{pc} 닿지 않음", _sessions(f))
    if not GOES or not f["issues"]:
        return plain
    said = [shown(x) for x in f["issues"].values()]
    move = sum(v[0] == MOVING or v == (NOTHING, "early") for v in said)
    ask = next((why for what, why in said if what == ASKING), "")
    stay = sum(v == (WAITING, "nowhere") for v in said)
    if move:
        at = due_text(due(f["age"] if isinstance(f["age"], int) else MOVE_SEC, now, now), now)
        return f"{pc} 닿지 않음 — {at} 이슈 {move}개를 옮긴다", f"{n} · 그 앞에 이어지면 하던 그대로 간다" + (
            f". {stay}개는 갈 PC 가 없어 {repo_state.josa(pc, '을', '를')} 기다린다" if stay else "")
    if ask:
        return f"{pc} 닿지 않음 — 옮길지 골라야 한다", f"{n} · {why_text(ask, pc)}"
    if stay == len(said):
        return f"{pc} 닿지 않음 — 켜질 때까지 기다린다", f"{n} · 이슈 {stay}개 모두 갈 PC 가 없다"
    return plain


def back_text(pc, f, since=None):
    """돌아온 PC 의 알림 → (제목, 본문). `since`(끊김을 알린 때)를 주면 그 끊김에서 옮긴 것의 수를 붙인다 — 그 뒤에도 열려 있거나 그 뒤에 닫힌 행이다. 격리(`HELD`)는
    짧아 점검이 거의 못 본다."""
    import pclink
    import tracker
    held = f["link"] and f["link"]["state"] == pclink.HELD
    title = f"{pc} 다시 닿음"
    if held:
        return title, "옮긴 세션을 멈춘 뒤에 다시 일을 시킨다"
    body, moved = f"{_sessions(f)}가 하던 그대로 이어 간다" if f["running"] else _sessions(f), 0
    if since is not None:
        with contextlib.closing(tracker.connect()) as conn:
            moved = conn.execute("SELECT count(*) FROM pc_move WHERE pc=? AND issue_id>0 AND done_at<>'' AND (back_at='' OR back_at>=?)", (pc, _stamp(since))).fetchone()[0]
    return title, body + (f" · 옮긴 {moved}개는 멈췄다" if moved else "")


# ── 발사문 ──────────────────────────────────────────────────────────────────

def _left_behind(conn, iid):
    """마지막 회차가 돈 PC 가 그 뒤에 세션을 안 받게 됐고(뺐다) 옮긴 것이 없으면, 그 이슈의 워크트리에서 떠 둔 커밋 안 한 변경 `[(PC, 저장소 키, 저장소 자리, ref, 워크트리, 뜬 때)]`.
    거울은 빼면서 지워져 떠 둔 것의 글(`wip:` 의 워크트리와 브랜치)로 가린다. 바뀐 것이 없는 떠 둔 것(브랜치 없는 깨끗한 워크트리)은 안 센다."""
    import pcs
    import tracker
    import wipsnap
    import workledger
    nums = _numbers(conn, iid)
    last = max((s for n in nums for s in tracker.sessions_for(conn, n) if s["bg_id"]), key=lambda s: (s["created"], s["id"]), default=None)
    if last is None or not (pc := last["pc"]) or last["moved_at"] or (pcs.get(conn, pc) or {}).get("jobs") == "session":
        return []
    asked = {(r["repo"], r["branch"]) for n in nums for r in tracker.merge_reqs_for(conn, n)}
    out = []
    for key, repo in gather.rows().items():
        if not (repo.enabled and os.path.isdir(repo.path)):
            continue
        for w in wipsnap._refs(repo.path, pc).values():
            path, branch = str(w["meta"].get("path") or ""), w["meta"].get("branch") or ""
            if workledger.issue_of_folder(path) not in nums and (key, branch) not in asked:
                continue
            if gather._git(repo.path, "rev-parse", w["sha"] + "^1^{tree}").strip() != w["tree"]:
                out.append((pc, key, repo.path, w["ref"], path, w["at"]))
    return sorted(out, key=lambda x: -x[5])


def _left_note(conn, iid, at=None):
    """`_left_behind` 를 발사문의 절로, 없으면 빈 글. `at` 은 `moved_note` 의 것이다. 못 읽어도 발사와 화면은 안 세운다."""
    try:
        left = _left_behind(conn, iid)
    except Exception as e:  # noqa: BLE001
        print(f"[옮기기] 뺀 PC 가 남긴 변경을 못 읽었다: {e}", flush=True)
        return ""
    got, why = _bring(at or "", [(key, ref) for _pc, key, _top, ref, _path, _t in left], time.monotonic() + BRING_SEC)
    lines = []
    for pc, key, top, ref, path, t in left:
        what = f"거기 {path} 의 커밋 안 한 변경({time.strftime('%m-%d %H:%M', time.localtime(t))} 에 뜬 내용)"
        lines.append(f"앞 회차는 {pc} 에서 돌았고 그 PC 는 이제 세션을 안 받는다. " + (
            _lies(at, top, ref, got.get((key, ref), ""), why, what) if at is not None else
            f"{what}은 관제소 PC 의 저장소에 `{ref}` 로 있다. `git -C {shlex.quote(top)} diff {ref}^ {ref}` 로 보고, 관제소 PC 가 아닌 곳에서 돌면 거기에는 없을 수 있다."))
    return "\n\n## 앞 회차가 남긴 변경\n\n" + "\n".join(f"- {x}" for x in lines) + "\n" if lines else ""


def note_at(row, prompt, pc):
    """띄울 자리가 정해진 뒤의 발사문 — 실린 절(`moved_note`)을 `pc`(빈 글이면 관제소 PC)에서 읽을 것으로 바꾸고, 거기 없는 커밋과 변경을 보낸다. 못 보내면 절이 그렇게 말하고 발사는
    그대로 간다. 사람이 절을 고쳤거나 뺐으면 아무것도 안 한다."""
    try:
        old = moved_note(row)
        return prompt.replace(old, moved_note(row, pc)) if old and old in prompt else prompt
    except Exception as e:  # noqa: BLE001 — 발사를 안 세운다. 자리를 안 가린 절도 참이다
        print(f"[옮기기] #{row.get('id')} 의 절을 {pc or '관제소 PC'} 의 것으로 못 바꿨다: {type(e).__name__}: {e}", flush=True)
        return prompt


def _bring(pc, items, until):
    """관제소의 ref `[(저장소 키, ref)]` 를 `pc` 로 보낸다 → `({(키, ref): 거기서의 이름}, 못 보낸 까닭)`. 관제소 PC 면 그대로다. 저장소마다 따로 보내고, `until`(`time.monotonic`)이 지났으면 안 보낸다."""
    if not pc:
        return {x: x[1] for x in items}, ""
    out, whys = {}, []
    for key in dict.fromkeys(k for k, _r in items):
        refs = [r for k, r in items if k == key]
        if (left := until - time.monotonic()) <= 0:
            whys.append(f"{BRING_SEC}초 안에 다 못 보냈다")
            continue
        try:
            sent = {sha: there for there, sha in gather.push(key, pc, refs, sec=max(1, left)).items()}
            here = gather._refs(gather._repo(key).path, *refs)
            out.update({(key, r): sent[here[r]] for r in refs if here.get(r) in sent})
        except (farside.Trouble, OSError) as e:
            whys.append(" ".join((getattr(e, "why", "") or str(e)).split())[:120])
    return out, " · ".join(dict.fromkeys(whys))


def _held(src, to, t):
    """옮긴 워크트리 `t` 의 커밋과 떠 둔 것이 있는 관제소의 ref → `(저장소 키, 자리, 브랜치의 ref, 떠 둔 것의 ref)`. 없는 것은 빈 글이다. 옮긴 때의 커밋과 같은 것만 본다."""
    b = t.get("branch") or ""
    names = [f"refs/pc/{pc}/heads/{b}" for pc in (to, src) if pc] + [f"refs/heads/{b}"] if b else []
    for key, repo in gather.rows().items():
        if not (repo.enabled and os.path.isdir(repo.path)):
            continue
        refs = gather._refs(repo.path, *names) if names else {}
        head = next((n for n in names if t.get("head") and refs.get(n) == t["head"]), "")
        wip = (gather._git(repo.path, "for-each-ref", "--format=%(refname)", f"--points-at={t['wip']}", "refs/wip/").split() or [""])[0] if t.get("wip") and _knows(repo.path, t["wip"]) else ""
        if head or wip:
            return key, repo.path, head, wip
    return "", "", "", ""


def _lies(at, top, ref, there, why, what):
    """관제소의 `ref` 에 있는 `what` 을 `at` 에 뜬 회차가 어디서 보나 — `there` 는 거기로 보낸 이름, 못 보냈으면 빈 글이고 `why` 가 까닭이다."""
    if not at:
        return f"{what}은 이 PC 의 저장소에 `{ref}` 로 있다. `git -C {shlex.quote(top)} diff {ref}^ {ref}` 로 본다."
    if there:
        return f"{what}은 {at} 의 같은 저장소에 `{there}` 로 보내 두었다. 저장소 안에서 `git diff {there}^ {there}` 로 본다."
    return f"{what}은 관제소 PC 의 저장소에 `{ref}` 로 있는데 {at} 로 못 보냈다({why or '까닭을 모른다'}). 여기서는 안 보인다."


def _elsewhere(at, src, to, t, when, until):
    """옮긴 워크트리 `t` 가 있는 PC 가 아닌 `at` 에 뜨는 회차의 줄들."""
    out = [f"워크트리는 {to or '관제소 PC'} 의 {t['path']} 에 있고 이 회차가 도는 {at or '관제소 PC'} 에는 없다. 새로 세워 잇는다."]
    key, top, head, wip = _held(src, to, t)
    got, why = _bring(at, [(key, r) for r in (head, wip) if r], until)
    for sha, ref, what in ((t.get("head"), head, f"앞 회차의 커밋({(t.get('head') or '')[:12]}{', 브랜치 ' + t['branch'] if t.get('branch') else ''})"),
                           (t.get("wip"), wip, f"커밋 안 한 변경({when(t.get('wip_at'))} 에 뜬 내용)")):
        if ref:
            out.append(_lies(at, top, ref, got.get((key, ref), ""), why, what))
        elif sha:
            out.append(f"{what}은 관제소에서 못 찾았다. {to or '관제소 PC'} 의 그 워크트리에서 본다.")
    return out


def moved_note(row, at=None):
    """옮긴 뒤 첫 회차의 발사문에 붙는 절, 뺀 PC 에 남긴 변경이 있으면 그 절(`_left_note`), 아니면 빈 글이다. 다른 PC 가 없으면 SQL 이 없다. `at` 은 뜰 PC(빈 글이면 관제소
    PC)이고 None 이면 아직 모른다 — 화면의 발사문이다. 주면 거기 없는 것을 보내기도 한다(`_bring`)."""
    import sessguard
    import tracker
    iid = row.get("id")
    try:
        if not iid or not sessguard.has_far():
            return ""
    except sessguard.RegistryError as e:        # 다른 PC 가 있나를 못 읽었다. 작업자가 없던 관제소의 발사와 화면까지 세우지 않는다 — 옮겼는지는 아래에서 DB 가 말한다
        print(f"[옮기기] 다른 PC 가 있는지 못 읽었다: {e}", flush=True)
    with contextlib.closing(tracker.connect()) as conn:
        m = conn.execute("SELECT * FROM pc_move WHERE issue_id=? AND done_at<>'' ORDER BY done_at DESC, id DESC LIMIT 1", (iid,)).fetchone()
        if m is None or any(s["bg_id"] and not s["moved_at"] and s["origin"] == "launch" and s["created"] >= m["done_at"] for s in tracker.sessions_for(conn, iid)):
            return _left_note(conn, iid, at)
    got, until = {**_more(m), "head": m["head"], "wip": m["wip"]}, time.monotonic() + BRING_SEC       # 워크트리가 몇이든 시한은 하나다
    name = lambda pc: pc or "관제소 PC"  # noqa: E731
    src, to, when = got.get("src", m["pc"]), m["to_pc"], lambda t: time.strftime("%m-%d %H:%M", time.localtime(t)) if t else "모른다"

    def tree(t, wip):
        if at is not None and at != to:
            return _elsewhere(at, src, to, t, when, until) + list(t.get("notes") or ())
        out = [f"워크트리는 {name(to)} 의 {t['path']} 에 있다" + (f"(브랜치 {t['branch']})" if t.get("branch") else "(브랜치 없이 섰다)") + (". 이 회차가 거기서 돌면 새로 만들지 말고 거기서 잇는다." if at is None else ". 새로 만들지 말고 거기서 잇는다.")]
        if wip:
            out.append(f"커밋 안 한 변경은 커밋 안 한 채로 펴 두었다({when(t.get('wip_at'))} 에 뜬 내용). `git status` 로 먼저 본다.")
        return out + list(t.get("notes") or ())
    stay = got.get("first") or src == to        # 일하던 자리는 그대로이고 띄울 곳만 바뀌었다
    lines = [f"처음 띄우던 {m['pc']} 가 끊겨 자리를 다시 골랐다." if got.get("first") else
             f"앞 회차는 {name(src)} 에서 돌았다. 다음 회차를 {m['pc']} 에 띄우려다 그 PC 가 끊겨 다시 {name(to)} 에서 잇는다." if stay else
             f"앞 회차는 {name(src)} 에서 돌았고 그 PC 가 끊겨(또는 정리하느라) {name(to)} 로 옮겼다. 마지막으로 들은 때는 {when(got.get('heard_at'))} 이다. 거기서 돌던 프로세스와 `/tmp` 는 없다."]
    if got.get("path"):
        lines += tree(got, m["wip"])
    else:
        lines += [*([] if stay else ["옮길 워크트리는 없었다."]), *(got.get("notes") or ())]
    for t in got.get("others") or ():
        lines += [f"또 하나: {x}" if not i else x for i, x in enumerate(tree(t, t.get("wip")))]
    if not stay:
        lines.append(f"증거와 임시 파일은 {when(got['kept_at'])} 에 받은 것이 마지막이다. 그 뒤에 쓴 것은 빠졌을 수 있다."
                     + (f" 그것도 {name(to)} 에 있다." if at not in (None, to) else "") if got.get("kept_at") else "증거와 임시 파일은 받은 것이 없다.")
    skip = got.get("skipped") or []
    if skip:
        lines.append(f"못 옮긴 것 {len(skip)}개: " + ", ".join(f"{s['path'] or '그 밖'}({s['why']})" for s in skip[:10]) + (" …" if len(skip) > 10 else ""))
    lines.append("앞 회차가 마지막에 하던 것이 push 나 배포처럼 바깥을 바꾸는 일이었으면, 됐는지부터 본다.")
    return "\n\n## 옮겨 온 회차\n\n" + "\n".join(f"- {x}" for x in lines) + "\n"


if __name__ == "__main__":
    import owner
    import tracker
    owner.require("끊긴 PC 의 이슈 옮기기")
    run(tracker.connect)
