"""issue_docs — 이슈 상세의 「이 판의 문서」 칸(이슈 #1331).

세션이 판을 마치면 설계·계획·시안·리포트를 남기는데, 그것을 이슈 화면에서 여는 길이 결과 리포트 하나뿐이었다.
나머지는 알림 → 코드 뷰어로 사람이 경로를 찾아 들어갔고, 가지 이름으로 건 링크는 워크트리 가지가 지워지는
순간 404 가 됐다(30일 682줄, 설계 기록 `specs/2026-10-27-issue-docs-1331-mockups/decisions.md` 결정 5).
그래서 이 칸은 **그 이슈 커밋이 만진 문서**를 모으고, 링크를 **커밋 SHA 로 고정**한다 — 머지 전에도, 머지
뒤에도(머지 큐는 `--no-ff` 라 SHA 가 base 이력에 남는다), 가지를 지운 뒤에도 같은 판이 열린다.

수집은 저장소마다 git 한 번이다(`--no-walk` 로 이 이슈 커밋만 짚는다). 결과는 **sha 묶음을 키로** 디스크에
캐시한다 — 커밋은 바뀌지 않으니 같은 묶음이면 값도 같고, 새 커밋이 오면 키가 바뀐다. 그래서 무효화가
필요 없다. 머지 여부와 회차는 바뀌는 값이라 캐시에 넣지 않고 렌더 때 붙인다.

결과 리포트 카드(#1297)는 이 칸에 흡수됐다 — 최신 리포트 한 행만 펴고 나머지와 문서는 접힌 한 줄이다(#2309). 행은
`issue_report_view.render_row` 를 고치지 않고 쓴다. 회차 상자의 「이 회차가 만진 파일」 줄은 검증용이라 그대로 둔다(결정 18)."""
import datetime as _dt
import hashlib
import os
import posixpath
import re

import cache
import codeview
import commits
import config
import gitlog
import issue_report_view
import timeline   # 회차 경계·시각 정규화(`norm`·`_round_of`)를 타임라인과 한 벌로 — timeline 은 이 모듈을 안 부른다
import ui

# 인계 스냅샷 거르기(결정 25). 최근 60일 `[#N]` 커밋 5,071개의 파일 수는 중앙 3 · p99 55 이고 인계 아닌 커밋의
# 최대가 295 다. 「인계:」·「절단:」 스냅샷은 10,840~20,343 이다. 1,000 은 정상 최대의 3배, 스냅샷 최소의 10분의
# 1이라 둘을 넉넉히 가른다. 제목 글자로 거르지 않는 이유: 사람이 바꿀 수 있다. **「넘는」이다 — 1,000 은 남는다.**
SNAPSHOT_MIN_FILES = 1000
# 캐시 신선 판정. 값이 sha 묶음의 함수라 사실상 영원히 맞다 — 하루는 디스크 파일이 무한히 신선하게 남지 않게 하는
# 천장일 뿐이고, 만료 뒤에도 `cache.cached` 가 낡은 값을 즉시 내고 뒤에서 다시 센다. 쌓인 옛 키 파일은 콘솔 기동의
# `cache.sweep_old`(7일)가 치운다.
DOCS_TTL = 86400
# 행을 만드는 규칙의 판 번호 — 캐시 키에 들어간다(`_repo_docs`). `classify`·`_scan` 을 바꾸면 올린다.
RULES_VERSION = 1
# 접이를 폈을 때 바로 보일 문서 행 수(결정 10) — 문서가 있는 이슈 251건 중 240건이 6건 이하, p90 5.
SHOWN_DOCS = 5
# 상위 폴더를 붙이는 흔한 이름(결정 7·Q11) — 이 셋은 이름만으로 무엇인지 모른다.
COMMON_NAMES = ("index.html", "proto.html", "README.md")

KIND_SPEC, KIND_PLAN, KIND_MOCK, KIND_DOC, KIND_EVID = "설계", "계획", "시안", "문서", "증적"

# 머지 큐 입구 아이콘(decisions 6절) — 머지됨·실패·취소는 타임라인 머지 사건(`timeline._MERGE_RESULT`)과 같은
# 아이콘이다. 대기는 `hourglass_top` 이 이슈 상세에서 이미 「선행」 뜻이라 `schedule` 이다.
_STATE_ICON = {"waiting": "schedule", "approved": "schedule", "running": "progress_activity",
               "merged": "check_circle", "failed": "warning", "canceled": "close"}
# 종결 요청은 머지 큐 기본 목록에 최근 `CLOSED_SHOWN` 장만 실린다 — 그 밖이면 앵커가 허공을 가리킨다. 실패는
# 해소되기 전까지 활성 쪽이다(`merge_queue.is_closed`). 저장소마다 가장 최근 요청만 입구에 서므로 그 실패를
# 해소할 더 늦은 머지가 같은 이슈에 있을 수 없다.
_CLOSED_STATES = ("merged", "canceled")


_SHA_RE = re.compile(r"^[0-9a-f]{4,64}$")


class _ScanError(Exception):
    """git 이 저장소를 못 읽었다 — 사유 한 줄. 캐시에 남지 않게 fetch 밖으로 던진다(`_repo_docs`)."""


def classify(path):
    """경로 → (종류, 증적 폴더) 또는 None(문서 아님). decisions 10.2 Q2 그대로다.

    **조각으로 판정한다**(부분 문자열이 아니다) — `docs/specs.md` 의 `specs` 는 폴더가 아니라 파일 이름이다.
    소문자로 견주고, 처음 맞은 규칙이 이긴다: ① `CLAUDE.md` 는 문서가 아니다(설정이다) ② 폴더에 `evidence`
    가 있으면 증적 — 묶는 단위는 `evidence` 바로 아래 폴더까지, 바로 아래 파일이면 `evidence` 자체 ③ 폴더가
    `-mockup(s)` 로 끝나면 html 은 시안, `.md` 는 설계(시안 폴더의 `decisions.md` 같은 UX 결정 기록 — 사람이 읽는
    설계 문서다, #1331 실행 중 결정), 그림·데이터는 문서가 아니다 ④ 이제 `.md` 만: `spec(s)` 설계
    ⑤ `plan(s)` 계획 ⑥ `docs`·`notes` 문서. ④가 ⑥보다 먼저라 `docs/superpowers/specs/x.md` 는 설계다."""
    parts = [p for p in (path or "").split("/") if p]
    if not parts:
        return None
    name = parts[-1]
    folders = [p.lower() for p in parts[:-1]]
    low = name.lower()
    if low == "claude.md":
        return None
    if "evidence" in folders:
        i = folders.index("evidence")
        # 증적 폴더는 원래 글자 그대로 — 링크(`tree/<폴더>`)가 대소문자를 가린다.
        return KIND_EVID, "/".join(parts[:i + 2] if i + 1 < len(folders) else parts[:i + 1])
    if any(f.endswith(("-mockup", "-mockups")) for f in folders):
        if low.endswith((".html", ".htm")):
            return KIND_MOCK, None
        return (KIND_SPEC, None) if low.endswith(".md") else None
    if not low.endswith(".md"):
        return None
    for kind, names in ((KIND_SPEC, ("specs", "spec")), (KIND_PLAN, ("plans", "plan")),
                        (KIND_DOC, ("docs", "notes"))):
        if any(f in names for f in folders):
            return kind, None
    return None


def _parse(text):
    """`git log -z --name-status --format=%x1e%H%x1f%aI%x1f%cI` 출력 →
    [{sha, at, cat, n, changes:[(상태, 경로)]}]. `at` 은 작성 시각, `cat` 은 커밋 시각, `n` 은 git 이 낸 상태 항목
    수(아래에서 펴기 **전**) — 1,000개 상한(결정 25 「바꾼 파일, 모든 상태 합」)은 이 수로 잰다.

    `-z` 로 받는 이유: 기본 출력은 `core.quotepath` 때문에 한글 파일 이름을 `"\\355…"` 로 감싸 경로가 링크에서
    깨진다(`worktree_archive` 가 같은 함정을 겪었다). 커밋 머리는 `\\x1e` 로 갈린다 — 머리 뒤 NUL, 그 뒤 `상태
    \\0 경로 \\0`(이름 바꾸기·복사는 `R100 \\0 옛 \\0 새 \\0`).

    이름 바꾸기(R)는 새 경로의 고침(`R`)과 **옛 경로의 지움(`D`)** 둘로 편다 — 옛 경로가 칸에 남지 않게(Q4).
    그래서 `changes` 길이는 상태 항목 수와 다르다(이름 바꾸기 600건이면 1,200) — 상한을 거기에 걸면 정상 커밋이
    잘린다. 복사(C)는 옛 경로를 그대로 두고 새 경로를 더함(`A`)으로 센다 — 새 경로는 이 이슈가 처음 만든 자리다.
    타입 바꿈(T) 등 나머지 글자는 고침으로 접는다."""
    out = []
    for chunk in (text or "").split("\x1e"):
        head, _sep, rest = chunk.partition("\x00")
        sha, _s, times = head.partition("\x1f")
        at, _s, cat = times.partition("\x1f")
        sha = sha.strip().lower()
        if not sha:
            continue
        fields = rest.lstrip("\n").split("\x00")
        changes, n, i = [], 0, 0
        while i < len(fields):
            st = fields[i].strip()
            if not st:
                i += 1
                continue
            letter = st[0]
            n += 1
            if letter in "RC" and i + 2 < len(fields):
                old, new = fields[i + 1], fields[i + 2]
                if letter == "R":
                    changes.append(("D", old))
                    changes.append(("R", new))
                else:
                    changes.append(("A", new))
                i += 3
            elif i + 1 < len(fields):
                changes.append((letter if letter in "ADM" else "M", fields[i + 1]))
                i += 2
            else:
                break
        out.append({"sha": sha, "at": at.strip(), "cat": cat.strip(), "n": n, "changes": changes})
    return out


def _when(at):
    """정렬용 시각(UTC 초). git 시각(`%aI`·`%cI`)은 오프셋이 붙어 오고, 못 읽으면 맨 앞(가장 이른 것)으로 간다."""
    try:
        d = _dt.datetime.fromisoformat(at)
    except (TypeError, ValueError):
        return 0.0
    if d.tzinfo is None:
        d = d.astimezone()
    return d.timestamp()


def _scan(text):
    """git 출력 → 문서 행 목록(캐시에 들어가는 순수 값). 행은 `{sha, at, path, kind, new}` 이고 증적은
    폴더 한 행에 `files`(서로 다른 파일 수)가 붙는다.

    - 파일을 `SNAPSHOT_MIN_FILES` 넘게 바꾼 커밋은 통째로 뺀다(인계 스냅샷). 세는 것은 git 이 낸 상태 항목 수
      (`n`)다 — 이름 바꾸기를 펴 둔 `changes` 길이가 아니다.
    - 경로마다 이 이슈 커밋을 작성 시각순으로 훑어 **마지막 상태가 D 면 숨긴다**(Q3) — 이 판이 썼다가 이 판이
      지운 문서다. 다른 이슈가 나중에 지운 것은 이 sha 묶음에 없으니 보인다(링크가 SHA 라 그 판은 열린다).
    - A 가 하나라도 있으면 「새로 씀」(Q5) — 첫 커밋·마지막 커밋 한쪽의 상태로 정하지 않는다.
    - sha·at 은 그 경로(증적은 그 폴더)를 마지막으로 만진 커밋이다. 작성 시각은 초 단위라 스크립트가 잇달아 만든
      커밋은 같은 초에 선다 — 그때는 커밋 시각(`%cI`)이 늦은 쪽이 늦다. 둘 다 같으면 마지막으로 git 출력 순서
      (뒤에 나온 것이 늦다)를 쓴다. 출력 순서는 넘긴 sha 순서(정렬한 16진)라 뜻은 없고, 결과를 흔들리지 않게
      고정할 뿐이다."""
    logs = [c for c in _parse(text) if c["n"] <= SNAPSHOT_MIN_FILES]
    order = sorted(range(len(logs)),
                   key=lambda i: (_when(logs[i]["at"]), _when(logs[i].get("cat")), i))
    state = {}                                  # 경로 → {letter, sha, at, k(훑은 순번), new, kind, folder}
    for k, i in enumerate(order):
        c = logs[i]
        for letter, path in c["changes"]:
            got = classify(path)
            if got is None:
                continue
            kind, folder = got
            s = state.setdefault(path, {"new": False, "kind": kind, "folder": folder})
            s.update(letter=letter, sha=c["sha"], at=c["at"], k=k)
            s["new"] = s["new"] or letter == "A"
    rows, evid = [], {}
    for path, s in state.items():
        if s["letter"] == "D":
            continue
        if s["kind"] != KIND_EVID:
            rows.append({"sha": s["sha"], "at": s["at"], "path": path, "kind": s["kind"],
                         "new": s["new"]})
            continue
        e = evid.setdefault(s["folder"], {"path": s["folder"], "kind": KIND_EVID, "new": False,
                                          "files": 0, "_k": -1})
        e["files"] += 1
        e["new"] = e["new"] or s["new"]
        if s["k"] > e["_k"]:
            e.update(sha=s["sha"], at=s["at"], _k=s["k"])
    for e in evid.values():
        e.pop("_k")
        rows.append(e)
    return rows


def _git_docs(path, shas):
    """저장소 하나에 git 한 번 → `_scan` 행. 실패는 `_ScanError` 로 던진다(캐시에 실패가 남지 않게).

    짧은 sha 는 git 이 풀고 출력의 `%H`(40자)가 링크에 간다. 풀리지 않는 sha(다른 저장소 것·rebase 로 사라진
    것)는 `--ignore-missing` 이 조용히 건너뛴다 — 저장소를 모르는 등록분을 모든 저장소에 넣어도 되는 까닭이다.
    머지 커밋은 `--name-status` 가 경로를 내지 않아 문서에 영향이 없다."""
    try:
        rc, out, err = gitlog._run(path, "log", "-z", "--no-color", "--no-walk=unsorted",
                                   "--ignore-missing", "-M", "--name-status",
                                   "--format=%x1e%H%x1f%aI%x1f%cI", *shas, "--",
                                   timeout=commits.SCAN_TIMEOUT_SEC)
    except gitlog.GitError as e:
        raise _ScanError(str(e)[:160]) from e
    except OSError as e:
        raise _ScanError(f"{e.__class__.__name__}: {e}"[:160]) from e
    if rc != 0:
        raise _ScanError(commits._err_line(rc, err))
    return _scan(out)


def _repo_docs(key, spec, shas):
    """(rows, err) — **예외를 안 던진다**(`commits._repo_rows` 와 같은 fail-open). sha 가 없으면 git 도 없다.

    캐시 키는 정렬·소문자 sha 묶음의 sha1 앞 16자다. 앞의 `v1` 은 행을 만드는 규칙(`classify`·`_scan`)의 판
    번호다 — 규칙을 바꾸면 올려라. 안 올리면 같은 sha 묶음의 옛 판 행이 하루 동안 신선한 값으로 나온다. 같은 이슈라도 커밋이 하나 늘면 새 키라 낡은 목록을 낼 일이
    없다. **실패는 캐시하지 않는다** — `commits` 의 120초 캐시와 달리 이 키는 하루짜리라, 실패를 값으로 박으면
    저장소가 돌아와도 하루 동안 「못 읽음」이 선다. fetch 가 던지면 `cache.cached` 가 저장하지 않는다."""
    # 16진 글자만 git 에 넘긴다 — 저장 게이트(`tracker._SHA_RE`)를 지난 값이지만 argv 자리라 `-` 로 시작하는 값이
    # 옵션으로 읽히는 길을 여기서 한 번 더 막는다.
    shas = sorted({s.strip().lower() for s in shas if s and _SHA_RE.match(s.strip().lower())})
    if not shas:
        return [], ""
    path = (spec or {}).get("path") or ""
    if not os.path.isdir(path):
        return [], "저장소 경로가 없다"
    digest = hashlib.sha1("\n".join(shas).encode()).hexdigest()[:16]
    try:
        rows, _age, _err, _ref = cache.cached(f"issue-docs-v{RULES_VERSION}-{key}-{digest}",
                                              lambda: _git_docs(path, shas), ttl=DOCS_TTL)
    except _ScanError as e:
        return [], str(e)
    except Exception as e:                                  # noqa: BLE001
        # 캐시 층(디스크·JSON)이 무너져도 상세는 떠야 한다 — 사유로 접어 경고 줄에 싣는다.
        return [], f"{e.__class__.__name__}: {e}"[:160]
    return [dict(r) for r in (rows or [])], ""


def collect(iid, recorded, found, found_note):
    """(rows, note) — 이 이슈 커밋이 만진 문서 행(늦은 것부터, 같으면 경로 순)과 못 읽은 저장소의 사유.

    커밋은 `commits.merge_rows(등록분, 발견분)` 그대로다(Q8). 저장소는 발견분이 `repo` 로, 등록분이
    `gh_repo` → `gitlog.GH_TO_KEY` 로 안다. 모르면 모든 저장소에 넣는다(`_git_docs` 의 `--ignore-missing`).

    행마다 `repo` 와 `merged` 를 붙인다. `merged` 는 발견분의 `unmerged` 깃발(그 저장소 base 의 조상인가)을
    그대로 쓴다 — 새 git 호출이 없다. 발견분에 없는 커밋(제목 접두가 없는 등록분)은 머지 여부를 모르니 None 이고
    머지 조각·「머지 전」 표지에서 빠진다(Q12).

    `found_note`(발견 스캔의 사유)는 **이 이슈에 커밋이 있을 때만** 싣는다 — `commits.issue_cards`·타임라인과
    같은 규칙이다. 그 사유는 이슈가 아니라 저장소의 사정이라, 커밋 0 인 이슈마다 같은 경고가 서면 소음이 된다.
    이 모듈이 직접 git 을 친 저장소의 실패는 그 이슈의 커밋을 읽다 난 것이라 늘 싣는다."""
    try:
        iid = int(iid)
    except (TypeError, ValueError):
        return [], ""
    repos = config.MERGE_REPOS
    want = {k: [] for k in repos}
    for r in commits.merge_rows(recorded or [], found or []):
        sha = str(r.get("sha") or "").strip().lower()
        if not sha:
            continue
        key = r.get("repo") or gitlog.GH_TO_KEY.get(r.get("gh_repo") or "")
        for k in ([key] if key in want else list(want)):
            want[k].append(sha)
    unmerged = {str(r.get("sha") or "").strip().lower(): bool(r.get("unmerged"))
                for r in (found or [])}
    rows, bad = [], []
    for key in sorted(want):
        got, err = _repo_docs(key, repos[key], want[key])
        if err:
            bad.append(f"{repos[key].get('label') or key}({err})")
            continue
        for d in got:
            d["repo"] = key
            d["merged"] = (not unmerged[d["sha"]]) if d["sha"] in unmerged else None
            rows.append(d)
    rows.sort(key=lambda d: d["path"])
    rows.sort(key=lambda d: _when(d["at"]), reverse=True)
    notes = []
    if bad:
        notes.append("문서 목록이 불완전하다 — 못 읽은 저장소: " + " · ".join(bad))
    if found_note and (recorded or found):
        notes.append(found_note)
    return rows, " · ".join(notes)


# ── 렌더 ──────────────────────────────────────────────────────────────


def _label(key):
    spec = config.MERGE_REPOS.get(key) or {}
    return spec.get("label") or key


def _entrance(merge_reqs):
    """칸 머리 오른쪽의 머지 큐 입구(결정 21) — 저장소마다 id 가 가장 큰 요청 하나를 상태 알약 링크로.

    읽은 뒤의 다음 걸음이 머지 큐라(문서 읽기 직후 `/merge` 100회) 칸 안에서 닿게 했다. 글·색은 머지 큐
    화면(`merge_queue._STATE_PILL`)과 같아야 두 화면이 같은 말을 한다. `a.pill` 로 내는 이유: 누르는 알약은
    테두리가 버튼임을 말하고 터치에서 44px 하한을 받는다(`web/shell.css`). 요청이 없으면 상태가 아니라
    사실이라 색도 아이콘도 없는 글자다."""
    import merge_queue          # 머지 큐 화면의 상태 글·저장소 기본값을 그대로 쓴다(타임라인과 같은 지역 import)
    last = {}
    for r in merge_reqs or []:
        key = merge_queue._repo_of(r)
        if key not in last or int(r["id"]) > int(last[key]["id"]):
            last[key] = r
    if not last:
        return '<span class="sub" style="flex:none">머지 큐에 없음</span>'
    out = []
    for key in sorted(last):
        r = last[key]
        rid = int(r["id"])
        kind, word = merge_queue._STATE_PILL.get(r["state"], ("idle", r["state"]))
        q = f"?all=1&at={rid}" if r["state"] in _CLOSED_STATES else ""     # 그 행이 든 쪽으로(이슈 #20252)
        ic = _STATE_ICON.get(r["state"], "account_tree")
        out.append(f'<a class="pill {kind}" href="{ui.base()}/merge{q}#mq{rid}">'
                   f'{ui.icon(ic)} {ui.esc(f"머지 큐 {rid} {word}")}</a>')
        if len(last) > 1:
            out.append(f'<span class="sub" style="flex:none">{ui.esc(_label(key))}</span>')
    return "".join(out)


def _merge_state(rows):
    """한 저장소 행들 → "반영" · "머지 전" · "일부 머지 전" · ""(판정할 행이 없다). 증적 폴더도 센다(Q14)."""
    known = [d["merged"] for d in rows if d.get("merged") is not None]
    if not known:
        return ""
    if all(known):
        return "반영"
    return "머지 전" if not any(known) else "일부 머지 전"


def _names(docs):
    """문서 행 → 보일 이름 목록. 파일 이름이 흔하거나(Q11) 칸 안에서 겹치면 상위 폴더를 붙인다."""
    base = [posixpath.basename(d["path"]) for d in docs]
    out = []
    for d, name in zip(docs, base):
        if name in COMMON_NAMES or base.count(name) > 1:
            parent = posixpath.basename(posixpath.dirname(d["path"]))
            name = f"{parent}/{name}" if parent else name
        out.append(name)
    return out


def _doc_row(d, name, rounds, multi_repo, mixed):
    """문서 행 하나 — 행 전체가 같은 탭 링크(결정 9: 동작이 「열기」 하나뿐이다). 전체 경로는 `title`."""
    if d["kind"] == KIND_EVID:
        action = "tree"
        parts = [ui.esc(KIND_EVID), ui.esc(f"파일 {int(d.get('files') or 0)}")]
    else:
        low = d["path"].lower()
        action = "preview" if low.endswith((".html", ".htm")) else "blob"
        parts = [ui.esc(d["kind"]), "새로 씀" if d.get("new") else "고침"]
    # 회차 경계·시각 정규화는 타임라인과 한 벌이다 — 회차 시각은 오프셋 없는 로컬, 커밋 시각은 `+09:00`·`Z` 가
    # 붙어 온다. 글자 그대로 견주면 `Z` 시각이 아홉 시간 어긋난 회차에 든다.
    n = timeline._round_of(rounds, timeline.norm(d["at"])) if len(rounds) > 1 else None
    if n:
        parts.append(f"{n}회차")
    parts.append(ui.ts(d["at"]))
    if multi_repo:
        parts.append(ui.esc(_label(d["repo"])))
    if d["repo"] in mixed and d.get("merged") is False:
        parts.append("<b>머지 전</b>")
    href = codeview.url(d["repo"], d["sha"], action, d["path"])
    return (f'<a class="row" href="{ui.base()}{ui.esc(href)}" title="{ui.esc(d["path"])}">'
            f'<div class="row-main"><div class="row-name">{ui.esc(name)}</div>'
            f'<div class="row-detail">{" · ".join(parts)}</div></div></a>')


def _fold_label(older, plain, evid, seen):
    """접힌 한 줄의 글 — 「이전 리포트 N · 커밋된 문서 M · 안 본 것 K」에서 0 인 것은 뺀다. 문서가 없고 증적 폴더만 있으면 「증적 폴더 N」이다.
    안 본 것은 `tracker.unseen_reports` 와 같은 규칙이다 — 연 적 없으면(`seen` None) 모두 안 봤다."""
    new = sum(1 for r in older if seen is None or r["created"] > seen)
    doc = f"커밋된 문서 {len(plain)}" if plain else f"증적 폴더 {len(evid)}" if evid else ""
    return " · ".join(x for x in (f"이전 리포트 {len(older)}" if older else "", doc, f"안 본 것 {new}" if new else "") if x)


def render_card(token, iid, reports, docs, note, sessions, merge_reqs, *, lock=None, seen=None):
    """결과 리포트와 이 판의 문서 칸. 리포트 0 · 문서 0 · 사유 없음이면 ""(결정 11 — 누를 것 없는 상자를 맨 위에 두지 않는다).

    머리는 「결과 리포트 N」이고 리포트가 없으면 「이 판의 문서」다. 펴진 것은 최신 리포트 한 행뿐이고 나머지는 접힌 한 줄
    (`_fold_label`)이다(이슈 #2309 판단 4 — 문서 다섯 행이 리포트와 같은 무게로 펴져 본문과 기록을 밀어냈다). 접을 것이 없으면
    접이도 없다. 리포트 행은 `issue_report_view.render_row` 그대로다(열기 단추는 새 탭, 내려받기는 `?dl=1`, 지우기는 확인 창).

    접이 안은 이전 리포트 행들, 「커밋된 문서 N」 소제목(N 은 증적을 뺀 문서 행 수, 결정 23)과 저장소마다 머지 조각
    (「EdgeSquare develop 머지 전」, 결정 13), 문서 `SHOWN_DOCS` 행과 「문서 N건 더」, 「증적 폴더 N개」다. 문서가 없으면 증적 행이 소제목
    아래 바로 선다(접이 안의 접이 하나뿐인 꼴을 피한다). 못 읽은 저장소의 경고(`note`)는 접이 밖에 남는다.

    행 아랫줄의 「N회차」는 회차가 둘 이상일 때만 적는다 — 하나면 모든 행이 1회차라 말이 없다(결정 22).
    「머지 전」 행 표지는 그 저장소가 섞였을 때만 붙는다 — 표본 7건 모두 섞임 0 이라 행마다 쓰면 같은 말이
    반복된다. 저장소 이름은 행들이 저장소 둘 이상에 걸칠 때만 붙인다.

    `sessions` 는 `tracker.sessions_for`(새것부터), `merge_reqs` 는 `tracker.merge_reqs_for`. `lock` 은 리포트 행의
    지우기 단추를 가리는 `tracker.team_lock_check` 술어다(`issue_report_view.render_row`, 이슈 #2294 판 C 3.3). `seen` 은 이 쪽을
    열기 **전** 열람 시각(`tracker.seen_get`)이고 None 이면 연 적 없음이다."""
    reports, docs = list(reports or []), list(docs or [])
    if not reports and not docs and not note:
        return ""
    iid = int(iid)
    parts = []
    if reports:
        parts.append('<div class="rows">' + issue_report_view.render_row(token, iid, reports[0], lock=lock) + '</div>')
    older = reports[1:]
    plain = [d for d in docs if d["kind"] != KIND_EVID]
    evid = [d for d in docs if d["kind"] == KIND_EVID]
    # 이전 리포트와 문서는 한 `.rows` 안에 잇는다 — 셸의 `.rows` 는 카드 끝 목록을 전제로 아래여백이 -11px 라, 목록을
    # 둘 세우면 둘째 소제목이 앞 행에 5px 로 붙는다(1280 캡처). 한 목록 안의 둘째 `.sect` 는 셸이 위 여백 10px 를
    # 준다. 안쪽 접이가 끼면 거기서 목록을 끊는다(접이 뒤 목록은 셸 `.rows+details` 관례대로 선다).
    rows, folds = [issue_report_view.render_row(token, iid, r, lock=lock) for r in older], ""
    if docs:
        by_repo = {}
        for d in docs:
            by_repo.setdefault(d["repo"], []).append(d)
        states = {k: _merge_state(v) for k, v in by_repo.items()}
        mixed = {k for k, s in states.items() if s == "일부 머지 전"}
        frags = [" ".join(x for x in (_label(k), (config.MERGE_REPOS.get(k) or {}).get("base"), s) if x)
                 for k, s in sorted(states.items()) if s]
        rounds = sorted(timeline.norm(s["created"]) for s in (sessions or []) if s.get("created"))
        multi = len(by_repo) > 1
        doc_rows = [_doc_row(d, n, rounds, multi, mixed) for d, n in zip(plain, _names(plain))]
        ev_rows = [_doc_row(d, posixpath.basename(d["path"]), rounds, multi, mixed) for d in evid]
        sect = " · ".join([f"커밋된 문서 {len(plain)}" if plain else f"증적 폴더 {len(evid)}"] + frags)
        rows.append(f'<div class="sect">{ui.esc(sect)}</div>')
        rows += doc_rows[:SHOWN_DOCS] if plain else ev_rows
        if len(doc_rows) > SHOWN_DOCS:
            folds += ('<details class="fold-inline"><summary>'
                      f'문서 {len(doc_rows) - SHOWN_DOCS}건 더</summary><div class="rows">'
                      + "".join(doc_rows[SHOWN_DOCS:]) + '</div></details>')
        if plain and evid:
            folds += ('<details class="fold-inline"><summary>'
                      f'증적 폴더 {len(evid)}개</summary><div class="rows">'
                      + "".join(ev_rows) + '</div></details>')
    if rows:
        # `data-fresh-ok` — 안에 지우기 폼이 있지만 펼침을 기억하므로(`data-keep-tab`) 다시 받아도 잃을 것이 없다. 없으면 펴 둔 화면이 스스로 안 바뀐다.
        parts.append('<details class="fold-inline" data-keep-tab="docs" data-fresh-ok>'
                     f'<summary>{ui.esc(_fold_label(older, plain, evid, seen))}</summary>'
                     f'<div class="rows">{"".join(rows)}</div>{folds}</details>')
    if note:
        parts.append(f'<p class="meta" style="color:var(--warn)">{ui.icon("warning")} '
                     f'{ui.esc(note)}</p>')
    title = f"결과 리포트 {len(reports)}" if reports else "이 판의 문서"
    return ('<div class="card issue-docs" id="docs"><div class="card-head">'
            f'<span class="card-title">{ui.icon("folder_open")} {title}</span>'
            f'{_entrance(merge_reqs)}</div>' + "".join(parts) + '</div>')
