"""일반 대화(이슈 #20544)의 흐름에 더하는 것 둘과 그 판 — 커밋 줄의 「바뀐 파일 n개 보기」(판단 51), 「코드를 고치기 시작했다」 줄(판단 18·52),
「이슈로 바꾸기」·「지우기」 확인 판(판단 17, 이슈 #20618).

읽기만 한다. 이슈가 된 뒤에도 그 대화에서 시작한 이슈면 줄은 그대로 서고, 대화로 시작하지 않은 이슈에는 아무것도 더하지 않는다.

**바뀐 파일의 범위** — 머지 큐로 들어갔으면 그 머지 커밋 하나(첫 부모와의 차이)이고, 아직이면 기준 브랜치에서 갈라진 자리부터 그 커밋까지다.
작업 폴더나 브랜치가 지워져도 커밋이 저장소에 남아 있으면 그대로 읽힌다. 받는 sha 는 이 대화에 적힌 커밋뿐이다."""
import collections
import re
import sqlite3
import threading
import time
import urllib.parse

import commits
import config
import driver
import gitlog
import livediff
import plainchat
import timeline
import tracker
import transcript
import ui

FILES_MAX = 200                     # 판에 세우는 파일 수
RUNS_MAX = 12                       # 흐름 한 번에 범위를 재는 커밋 무리 수 — 새것부터(무리마다 git 을 몇 번 부른다)
GIT_SEC = 5
TOTAL_SEC = 8                       # 흐름 한 번이 git 에 쓰는 전체 시간(초) — 넘으면 남은 무리는 「읽지 못함」으로 두고 메모에 안 남긴다(다음 GET 이 이어 잰다)
TTL_OPEN, TTL_BAD = 300, 60         # 머지 전의 값과 못 읽은 값을 다시 재는 간격(초). 머지된 값은 안 바뀐다
_MEMO_MAX = 512
_memo, _memo_lock = collections.OrderedDict(), threading.Lock()
_flying, _flying_lock = {}, threading.Lock()     # 같은 범위를 재는 중인 키 → 자물쇠. 두 요청이 같은 git 을 되풀이하지 않게

Span = collections.namedtuple("Span", "repo base frm to merged files")      # files = [(경로, 더한 줄, 뺀 줄)] — 줄로 못 세면 "-"

WORKTREE = "worktree"               # 흐름 사건 이름
BECAME = "became"                   # 「이슈 #N 이 됐다」 줄 — 지을 때마다 `promoted_at` 에서 세운다(로그 행을 안 쓴다: 로그는 팀에 올라간다)
TEAM_LINE = "팀 저장소라 이슈로 올려 머지한다. 이 대화의 글과 붙인 파일은 팀에 안 올라간다"
OPEN_TEXT, GONE_TEXT = "작업 폴더에서 고친 것이다. 원래 코드는 아직 그대로다.", "이 커밋은 저장소에 남아 있지 않다. 작업 폴더와 브랜치를 지우면서 함께 사라졌다."
BAD_TEXT, NOT_MINE = "바뀐 파일을 읽지 못했다. 잠시 뒤 다시 연다.", "이 대화에 적힌 커밋이 아니다."

_PANEL_RE = re.compile(re.escape(plainchat.PATH) + r"/([0-9]{1,12})/(promote|delete|files)")


# ── 범위 재기 ───────────────────────────────────────────────────────────────

class _Late(Exception):
    """전체 마감(`TOTAL_SEC`)이 지났다 — 못 읽은 값으로 두되 메모에 안 남긴다."""


def _sec(dl):
    """git 한 번에 줄 시간 — 호출마다 `GIT_SEC`, 전체 마감 `dl`(monotonic)이 가까우면 남은 만큼."""
    if dl is None:
        return GIT_SEC
    left = dl - time.monotonic()
    if left <= 0.05:
        raise _Late()
    return min(GIT_SEC, left)


def _ok(path, *args, dl=None):
    """예·아니오를 묻는 git — rc 0 이면 참, 1 이면 거짓, 그 밖은 `GitError`."""
    rc, _out, err = gitlog._run(path, *args, timeout=_sec(dl))
    if rc not in (0, 1):
        raise gitlog.GitError(err.strip()[-160:] or f"종료코드 {rc}")
    return rc == 0


def _out(path, *args, dl=None):
    rc, out, err = gitlog._run(path, *args, timeout=_sec(dl))
    if rc != 0:
        raise gitlog.GitError(err.strip()[-160:] or f"종료코드 {rc}")
    return out


def _anc(path, a, b, dl=None):
    return _ok(path, "merge-base", "--is-ancestor", a, b, dl=dl)


def _resolve(path, rev, dl):
    """`gitlog.resolve` 와 같은 판정(rc 1 만 부재)에 호출 상한을 단 것 — 그쪽은 60초가 기본이다."""
    rc, out, err = gitlog._run(path, "rev-parse", "--verify", "--quiet", f"{rev}^{{commit}}", "--", timeout=_sec(dl))
    if rc == 1:
        raise gitlog.NotFound(f"해석 안 됨: {rev[:60]}")
    if rc != 0:
        raise gitlog.GitError(err.strip()[-160:] or f"종료코드 {rc}")
    return out.strip()


def _measure(repo, spec, sha, merges, dl=None):
    path, base = spec["path"], spec["base"]
    sha = _resolve(path, sha, dl)                   # 없으면 `NotFound`
    frm = to = None
    for m in merges:
        try:
            m = _resolve(path, m, dl)
        except gitlog.NotFound:
            continue
        if _anc(path, sha, m, dl) and not _anc(path, sha, m + "^1", dl):
            frm, to = _out(path, "rev-parse", m + "^1", dl=dl).strip(), m
            break
    merged = to is not None
    if not merged:
        merged = _anc(path, sha, base, dl)          # 머지 큐 밖에서 들어간 커밋은 그 커밋 하나만 본다
        frm, to = _out(path, *(("rev-parse", sha + "^1") if merged else ("merge-base", base, sha)), dl=dl).strip(), sha
    num = livediff.parse_numstat_z(_out(path, "diff", "--numstat", "-z", frm, to, "--", dl=dl))
    return Span(repo, base, frm, to, merged, [(p, a, d) for p, (a, d) in num.items()])


def _memoed(key, now):
    with _memo_lock:
        got = _memo.get(key)
        if got and (got[0] is None or now < got[0]):
            _memo.move_to_end(key)
            return got
    return None


def span(repo, sha, merges=(), dl=None):
    """그 커밋이 든 범위와 바뀐 파일 → `Span`, 커밋이 저장소에 없으면 `"gone"`, 못 읽었으면 `"bad"`. `dl` 은 전체 마감(monotonic) —
    넘으면 `"bad"` 를 돌려주되 메모에 안 남긴다. 같은 키를 재는 중이면 그 값을 기다려 받는다(git 을 되풀이하지 않는다)."""
    spec = config.merge_repo(repo) or {}
    if not spec.get("path") or not spec.get("base"):
        return "bad"
    key = (spec["path"], spec["base"], sha, tuple(merges))
    got = _memoed(key, time.monotonic())
    if got:
        return got[1]
    with _flying_lock:
        gate = _flying.setdefault(key, [threading.Lock(), 0])
        gate[1] += 1
    try:
        with gate[0]:
            now = time.monotonic()
            got = _memoed(key, now)                 # 기다린 사이 앞 요청이 재 놨을 수 있다
            if got:
                return got[1]
            try:
                val = _measure(repo, spec, sha, merges, dl)
            except _Late:
                return "bad"
            except gitlog.NotFound:
                val = "gone"
            except (gitlog.GitError, OSError):
                val = "bad"
            ttl = TTL_BAD if isinstance(val, str) else None if val.merged else TTL_OPEN
            with _memo_lock:
                _memo[key] = (None if ttl is None else now + ttl, val)
                while len(_memo) > _MEMO_MAX:
                    _memo.popitem(last=False)
            return val
    finally:
        with _flying_lock:
            gate[1] -= 1
            if gate[1] == 0:
                _flying.pop(key, None)


def _merged(reqs):
    """들어간 머지 요청 → `[(저장소, 머지 커밋)]`, 새것부터."""
    import merge_queue
    out = []
    for m in reversed(reqs):
        sha = (m.get("detail") or "").partition(" ")[0]
        if m.get("state") == "merged" and gitlog.SHA_RE.fullmatch(sha):
            out.append((merge_queue._repo_of(m), sha))
    return out


def _repo(row):
    return row.get("repo") or gitlog.GH_TO_KEY.get((row.get("gh_repo") or "").strip()) or ""


def _look(row, merged, dl=None):
    """커밋 행 하나 → `span` 의 값. 저장소를 모르는 행은 이 대화가 머지한 저장소에서 찾는다."""
    repos = [_repo(row)] if _repo(row) else list(dict.fromkeys(r for r, _m in merged))
    got = "bad"
    for r in repos:
        got = span(r, str(row["sha"]), tuple(m for k, m in merged if k == r), dl)
        if not isinstance(got, str):
            break
    return got


# ── 흐름 ────────────────────────────────────────────────────────────────────

def _fold(evs):
    """같은 회차에 잇달아 선 커밋이 둘 이상이면 사건 하나(`commits`)로 묶는다 — 시안의 「커밋 3개 · … 외 2개」 줄(판단 51). 일반 이슈 면은
    네 건부터 묶으므로(`timeline.COMMIT_RUN_MIN`) 같은 사건 꼴을 쓰고, 이 대화의 것임을 `chat` 으로 표시해 줄 글이 시안 꼴이 되게 한다.
    사이에 다른 사건이 끼면 연속이 아니다(차례가 거짓말을 하지 않게)."""
    out, run = [], []

    def flush():
        if len(run) >= 2:
            out.append({"kind": "commits", "at": run[0]["at"], "round": run[0]["round"], "row": run[0]["row"],
                        "rows": [e["row"] for e in run], "chat": True})
        else:
            out.extend(run)
        run.clear()

    for e in evs:
        if e["kind"] == "commit" and (not run or run[-1]["round"] == e["round"]):
            run.append(e)
            continue
        flush()
        out.append(dict(e, chat=True) if e["kind"] == "commits" else e)
    flush()
    return out


def mark_files(conn, iid, evs):
    """커밋 사건에 「바뀐 파일」 손잡이를 단다 → 새 사건 목록. 한 범위에 손잡이는 하나, 그 범위의 마지막 커밋 줄에 선다 — 커밋마다 세우면 같은
    판을 여는 줄이 되풀이된다. 사건 칸 `files` 는 `{"sha", "n"}` 이고 `n` 은 못 세면 None 이다."""
    evs = _fold(evs)
    runs, prev = [], None                           # 잇달아 선 커밋의 마지막 자리. 커밋 말고 머지만 무리를 끊는다
    for i, ev in enumerate(evs):
        if ev["kind"] in ("commit", "commits"):
            if prev is None:
                runs.append(i)
            else:
                runs[-1] = i
            prev = i
        elif ev["kind"] in ("merge", "merged"):
            prev = None
    if not runs:
        return evs
    merged, out, seen = _merged(tracker.merge_reqs_for(conn, iid)), list(evs), set()
    dl = time.monotonic() + TOTAL_SEC
    for i in reversed(runs[-RUNS_MAX:]):
        row = (evs[i].get("rows") or [evs[i]["row"]])[-1]
        if not row.get("sha"):
            continue
        got = _look(row, merged, dl)
        if isinstance(got, str):
            key, n = (got, row["sha"]), None
        else:
            key, n = (got.repo, got.to if got.merged else "open:" + str(row.get("branch") or "")), len(got.files)
        if key in seen:
            continue
        seen.add(key)
        out[i] = dict(evs[i], files={"sha": str(row["sha"]), "n": n})
    return out


_ADD_RE = re.compile(r"\bgit\b[^\n;&|]*\bworktree\s+add\b")


def worktree_at(rows):
    """세션이 작업 폴더를 처음 만든 때 → `(도구 id, 시각 글)` 또는 None. 실패한 부름은 세지 않는다."""
    bad, done = set(), {}
    for r in rows:
        for b in transcript._blocks(r, "tool_result") if transcript._wanted(r) else ():
            done[b.get("tool_use_id")] = str(r.get("timestamp") or "")
            if b.get("is_error"):
                bad.add(b.get("tool_use_id"))
    for u in transcript._tool_uses(rows, False)[0]:
        made = u["name"] == "EnterWorktree" or (u["name"] == "Bash" and isinstance(u["input"], dict)
                                                 and _ADD_RE.search(str(u["input"].get("command") or "")))
        if made and u["id"] in done and u["id"] not in bad:
            return u["id"], done[u["id"]] or u["ts"]
    return None


def worktree_event(conn, iid, rows, *, chat):
    """「코드를 고치기 시작했다」 사건 또는 None. 아직 대화이고 설정 `chat.promote_hint` 가 켜졌을 때만 「이슈로 바꾸기」 링크를 단다."""
    got = worktree_at(rows or ())
    if got is None:
        return None
    return {"kind": WORKTREE, "at": timeline.norm(got[1]), "round": None, "rows": [],
            "row": {"id": got[0], "team": chat and plainchat._team_repo(conn, iid), "ask": chat and plainchat.promote_hint(conn)}}


def became_event(conn, iid, born):
    """「이슈 #N 이 됐다」 사건 또는 None — 이슈가 된 대화에만(`born` 은 `plainchat.get` 값). 되돌리면 `promoted_at` 이 비어 줄도 없다.
    행이 아니라 이 값으로 세우므로 흐름 말고는 어디에도 남지 않는다 — 팀 서버에 올라가는 기록(로그·첨부·결정)에 끼지 않는다."""
    at = timeline.norm(born.get("promoted_at")) if born and born.get("kind") != tracker.CHAT_KIND else ""
    if not at:
        return None
    return {"kind": BECAME, "at": at, "round": None, "rows": [], "row": {"id": int(iid), "team": plainchat._team_repo(conn, iid)}}


def became_html(row):
    """그 줄의 글 — 팀 저장소면 올리는 길과 대화 글·붙인 파일이 안 올라간다는 말을 함께 적는다(판단 52, 시안 code-390)."""
    n = int(row["id"])
    josa = "이" if str(n)[-1] in "013678" else "가"            # 번호 끝 숫자를 읽는 소리의 받침 — `web/plainops.js` `became` 과 같은 규칙
    return f'<b class="po-b">이슈 #{n} {josa} 됐다</b>' + (f" · {TEAM_LINE}" if row.get("team") else "")


def worktree_html(iid, row):
    """그 줄의 글 — 팀 저장소면 머지할 때 팀 이슈가 된다는 말을 함께 적는다(판단 52)."""
    team = ". 머지할 때는 팀 이슈가 된다" if row.get("team") else ""
    ask = (f' · <button type="button" class="po-lnk" data-pc-op="promote" data-pc-url="{ui.base()}{plainchat.PATH}/{int(iid)}/promote">이슈로 바꾸기</button>'
           if row.get("ask") else "")
    return f'<b class="po-b">코드를 고치기 시작했다</b> · 작업 폴더를 따로 만들어 원래 코드는 그대로다{team}{ask}'


def commits_html(iid, ev):
    """묶인 커밋 줄 — 「커밋 n개 · 첫 제목 외 n-1개」를 눌러 열면 커밋마다 한 줄, 그 아래 「바뀐 파일 n개 보기」(판단 51, 시안 code-390).
    열쇠 달기(`talkview` 의 `<details class="more">` 바꿔치기)가 이 모양을 그대로 찾는다."""
    rows = ev.get("rows") or [ev["row"]]
    n, first = len(rows), commits.row_parts(rows[0])["subject"]
    lines = "".join(f'<div><code>{commits.row_parts(r)["cell"]}</code> {commits.row_parts(r)["subject"]}</div>' for r in rows)
    return (f'<div class="po-cm"><details class="more"><summary>커밋 {n}개 · {first} 외 {n - 1}개{ui.icon("expand_more")}</summary>'
            f'<div class="full">{lines}</div></details></div>{files_html(iid, ev, sep=False)}')


def files_html(iid, ev, sep=True):
    """커밋 줄 끝의 손잡이 — 없으면 빈 글. `sep` 이 거짓이면 앞의 가운뎃점을 뺀다(묶음 줄은 손잡이가 아랫줄에 서서 점이 줄머리에 매달린다)."""
    f = ev.get("files")
    if not f:
        return ""
    what = "바뀐 파일 보기" if f["n"] is None else f'바뀐 파일 {f["n"]}개 보기'
    sha = urllib.parse.quote(f["sha"], safe="")
    return ((' <span class="po-sep">·</span>' if sep else "") + f' <button type="button" class="po-lnk" aria-haspopup="dialog" '
            f'data-pc-panel="{ui.base()}{plainchat.PATH}/{int(iid)}/files?sha={sha}">{what}</button>')


# ── 판 ──────────────────────────────────────────────────────────────────────

def _panel(title, lead, body, *, extra=""):
    return (f'<div class="po-pn"><h3 class="po-h" tabindex="-1">{title}{extra}</h3>'
            f'<p class="po-lead">{lead}</p>{body}</div>')


def _count(a, d):
    return "바이너리" if a == "-" else f"+{a} −{d}"


def files_panel(conn, iid, sha):
    """「바뀐 파일」 판 → (코드, html). 이 대화에 적힌 커밋이 아니면 404."""
    sha = (sha or "").strip().lower()
    found = commits.remembered(iid) or commits.discover(iid)[0]
    row = next((r for r in commits.merge_rows(tracker.commits_for(conn, iid), found) if str(r.get("sha") or "").lower() == sha), None)
    if not sha or row is None:
        return 404, _panel("바뀐 파일", NOT_MINE, "")
    got = _look(row, _merged(tracker.merge_reqs_for(conn, iid)))
    if isinstance(got, str):
        return 200, _panel("바뀐 파일", GONE_TEXT if got == "gone" else BAD_TEXT, "")
    nums = [(int(a), int(d)) for _p, a, d in got.files if a != "-"]
    view = f"/git/{urllib.parse.quote(got.repo, safe='')}/{got.frm}..{got.to}"
    rows = "".join(
        f'<a class="po-f" href="{ui.base()}{view}{f"#f-{gitlog.dr.slug(p)}" if gitlog.dr else ""}" target="_blank" rel="noopener"'
        f' title="{ui.esc(p)}"><span class="l"><bdi>{ui.esc(p)}</bdi></span><span class="n">{_count(a, d)}</span></a>' for p, a, d in got.files[:FILES_MAX])
    n = len(got.files)
    more = f'<p class="po-lead">앞 {FILES_MAX}개만 보인다. 나머지 {n - FILES_MAX}개는 코드 화면에서 본다.</p>' if n > FILES_MAX else ""
    return 200, _panel(f"바뀐 파일 {n}개", f"{ui.esc(got.base)} 에 들어간 것이다." if got.merged else OPEN_TEXT,
                       f'<div class="po-fs">{rows}</div>{more}<a class="po-f all" href="{ui.base()}{view}" target="_blank" '
                       f'rel="noopener">{ui.icon("difference")}<span class="l">코드 화면에서 {n}개 모두 보기</span></a>' if n else "",
                       extra=f' <span class="po-sum">+{sum(a for a, _d in nums)} −{sum(d for _a, d in nums)}</span>' if n else "")


def promote_panel(conn, iid):
    """「이슈로 바꾸기」 확인 판 → (코드, html). 보내는 길은 `POST /talk/<번호>/promote` 하나고 토큰은 화면이 몸에 싣는다."""
    if (plainchat.get(conn, iid) or {}).get("kind") != tracker.CHAT_KIND:
        return 409, _panel("이슈로 바꾸기", "이미 이슈가 된 대화다.", "")
    f = plainchat.promote_facts(conn, iid)
    points = "".join(f"<li>{ui.esc(p)}</li>" for p in f["points"])
    return 200, _panel(
        "이슈로 바꾸기", "대화와 세션은 그대로 이어지고, 다음 글부터 세션이 합격선과 리포트를 챙긴다.",
        f'<form class="po-pf" novalidate data-draft="plain-promote:{int(iid)}"><label class="po-fl"><span>이슈 제목</span><input type="text" name="title" autocomplete="off" '
        f'enterkeyhint="done" value="{ui.esc(f["title"])}"></label><ul class="po-pts">{points}</ul><p class="po-err" role="alert" hidden></p>'
        '<div class="po-acts"><button type="button" class="btn ghost" data-po-close>그대로 대화</button>'
        '<button type="submit" class="btn pri">이슈로 바꾸기</button></div></form>')


def delete_panel(conn, iid):
    """「지우기」 확인 판(이슈 #20618) → (코드, html). 지울 수 없으면 까닭만 말한다."""
    row = plainchat.get(conn, iid)
    why = plainchat.delete_refusal(conn, row)
    if why:
        return 409, _panel("대화 지우기", f"{ui.esc(why)}.", "")
    points = ["주고받은 글과 붙인 파일이 관제소에서 사라진다"]
    points.append("관제소가 이어 띄운 세션은 꺼진다. 터미널에 켜 둔 세션은 그대로 두고, 이 목록에는 다시 나오지 않는다" if row["nonce"].startswith("out:")
                  else "떠 있는 세션은 꺼진다")
    if tracker.commits_for(conn, iid) or tracker.merge_reqs_for(conn, iid):
        points.append(f"고친 코드와 머지는 그대로다. 거기 적힌 번호 #{int(iid)} 로는 이 대화를 다시 못 연다")
    ids = [r["bg_id"] for r in tracker.sessions_for(conn, iid) if r["bg_id"]]
    who = "세션이" if ids and all(driver.name_of(conn, b) != driver.CLAUDE for b in ids) else "Claude 가"
    points.append(f"{who} 따로 남긴 세션 기록 파일은 지우지 않아 검색에는 나올 수 있다")
    return 200, _panel(
        "대화 지우기", f"「{ui.esc(row['title'])}」 — 지우면 되돌릴 수 없다.",
        f'<form class="po-df" novalidate><ul class="po-pts">{"".join(f"<li>{p}</li>" for p in points)}</ul><p class="po-err" role="alert" hidden></p>'
        '<div class="po-acts"><button type="button" class="btn ghost" data-po-close>그만두기</button>'
        '<button type="submit" class="btn danger">지우기</button></div></form>')


def is_panel_path(path):
    return _PANEL_RE.fullmatch(path or "") is not None


def handle_panel(path, q):
    """`GET /talk/<번호>/promote`·`delete`·`/talk/<번호>/files?sha=` → (코드, 판 html 조각). 대화로 시작하지 않은 번호는 404."""
    m = _PANEL_RE.fullmatch(path)
    iid = int(m[1])
    try:
        conn = tracker.connect()
        try:
            if plainchat.get(conn, iid) is None:
                return 404, _panel("대화", "대화로 시작한 번호가 아니다.", "")
            if m[2] == "delete":
                return delete_panel(conn, iid)
            return promote_panel(conn, iid) if m[2] == "promote" else files_panel(conn, iid, (q.get("sha") or [""])[0])
        finally:
            conn.close()
    except (sqlite3.Error, OSError):
        return 500, _panel({"promote": "이슈로 바꾸기", "delete": "대화 지우기"}.get(m[2], "바뀐 파일"), "관제소가 기록을 읽지 못했다. 잠시 뒤 다시 연다.", "")
