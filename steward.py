"""이슈 관리인(이슈 #914) — 판정 대기 백로그를 정기 세션이 위임 정책 안에서 처리한다.

층이 셋이다(`issue_triage.py` 와 같은 나눔).
- 읽기 층: 후보(`candidates`)·전체 지도(`board`)·회차 머리에 읽는 `sheet`·실행권 상태.
- 판정 층: 정책 검사(`check`)·실행권 열기(`open_lease`)·게이트 판정(`has_work`).
- 적용 층: 행동 효과(`act`)·요약(`digest`·`finish`·`expire`).

**정책은 여기 서버 코드가 강제한다.** 역할 지시문(`prompts/steward.md`)은 정책을
설명할 뿐 근거가 아니다(spec 8절). 출처 `steward` 는 `act` 가 검사를 통과시킨 뒤에만
심는다 — 담당 게이트(`tracker.OWNER_GATE_OPEN`)가 그 출처만 예외로 연다(spec 5.4)."""
import hashlib
import json
import re
import time

import config
import defaults
import disposition  # 위임대기 표식(이슈 #1963) — disposition 은 steward 를 안 부른다
import issues
import notify
import tracker

TAG_HUMAN = "정리자:사람"        # 사람 몫 — 권고를 이슈 상세의 「Claude 제안」 카드에 세웠다
TAG_DEFER = "정리자:미룸"        # 우선순위 메모가 미뤄도 된다고 한 일
TAG_SUGGEST = "정리자:제안"      # 제안 모드의 판단 — 사람이 보고 판정한다
JOB_KEY = "issue-steward"        # 배치 카탈로그 키
ROUND_LIMIT = 10                 # 회차당 볼 이슈(spec D4)
BOARD_MAX = 200                  # 전체 지도 상한(spec 4.7)
BODY_HEAD = 600                  # sheet 에 싣는 본문 앞부분 글자 수
MODE_LABEL = {"suggest": "제안", "run": "실행"}
# 관리인이 로그에 남기는 줄머리(spec 5.3). 효과 로그를 쓰는 쪽과 세는 쪽(`actions_today`·
# 요약 `digest`)이 같은 이름을 쓴다 — 글자를 따로 적으면 어긋난 쪽이 조용히 0건을 센다.
HEAD_LAUNCH = "[정리자 승인]"
HEAD_CLOSE = "[정리자 닫음]"
HEAD_MERGE = "[정리자 병합]"
HEAD_DEP = "[정리자 선행]"
HEAD_DEFER = "[정리자 미룸]"
HEAD_HUMAN = "[정리자] 사람 몫"
HEAD_SIZE = "[정리자] 크기"
HEAD_SUGGEST = "[정리자 제안]"
REJECT_HEAD = "[정리자 거절]"    # 정책 거절 — 출처가 요청의 것(cli)이라 줄머리로만 센다(계획 P9)
# 하루 상한이 세는 줄머리(spec 5.2) — 앞의 넷뿐이다. 미룸·사람 몫·크기와 제안 기록은 안 센다.
COUNTED = (HEAD_LAUNCH, HEAD_CLOSE, HEAD_MERGE, HEAD_DEP)


def _old(s):
    """이름을 바꾸기 전(이슈 #939) 값 — `[정리자 승인]`→`[관리인 승인]`, `정리자:사람`→`관리인:사람`.

    옛 값도 함께 보는 자리는 셋이다. 하루 상한·회차 요약은 오늘 이미 쌓인 옛 줄머리를(로그 줄은 이력이라
    고쳐 쓰지 않는다), 후보 필터는 배포부터 첫 tick 이관(`batch.ensure_rename_939`)까지 남은 옛 태그를 본다
    — 안 보면 그 사이 사람 몫 이슈가 후보로 돌아오고, 걸친 회차의 사람 몫 알림이 사라진다."""
    return s.replace("정리자", "관리인", 1)


COUNTED_OLD = tuple(_old(h) for h in COUNTED)
# 요약이 세는 줄머리 → 라벨(spec 7절). 이 순서가 요약 본문 「행동」 줄의 순서다.
SUMMARY_HEADS = ((HEAD_LAUNCH, "승인"), (HEAD_CLOSE, "닫음"), (HEAD_MERGE, "병합"),
                 (HEAD_DEP, "선행"), (HEAD_DEFER, "미룸"), (HEAD_HUMAN, "사람 몫"),
                 (HEAD_SIZE, "크기"), (HEAD_SUGGEST, "제안"))
_FMT = "%Y-%m-%dT%H:%M:%S"


def _ts(now=None):
    """`tracker._now()` 꼴 시각. `batch._parse_now` 가 받는 공백 꼴
    (`2026-10-06 09:00:00`)도 받는다."""
    return (now or tracker._now()).replace(" ", "T")[:19]


# ── 읽기 층 ────────────────────────────────────────────────────────────────

def _candidate_rows(conn, *, for_action=False, iid=None):
    """후보 조건(spec 5.1) — 게이트·sheet·행동 검사가 이 함수 하나를 쓴다.

    열림·담당 빈칸·아이디어 아님(`issue_task`)·보관 아님·조정 이슈도 조각도 아님(계획 P3)·
    세션이 한 번도 안 붙음·열린 결정 없음·관리인/판 밖 발사/`wait:`/`위임대기`(이슈 #1963) 태그 없음·사람이 눌러야 하는
    화면 보내기 요청 아님(`tracker.by_hand_clause`).

    `for_action=True` 는 행동 시점의 재확인이다. 그때는 `정리자:제안` 을 거르지 않는다 —
    제안 모드에서 같은 이슈에 선행을 적고 이어서 승인을 제안할 수 있어야 한다(계획 P6)."""
    arch, arch_day = tracker.archive_visible()
    tree, tree_args = tracker.without_coord_clause(coords=True)
    sql = ("SELECT * FROM issue_task WHERE state='open' AND owner='' AND is_req=0" + arch + tree
           + " AND NOT EXISTS (SELECT 1 FROM issue_session s"
             " WHERE s.issue_id=issue_task.id)"
           + " AND NOT EXISTS (SELECT 1 FROM issue_decision d"
             " WHERE d.issue_id=issue_task.id AND d.state='open')"
           + " AND instr(',' || issue_task.tags, ',wait:') = 0"
           # 팀 이슈는 담당이 나인 것만(이슈 #2294 판 C 3.9) — 담당이 빈 팀 이슈는 어느 PC 의 정리자도 보지 않는다. 팀 이슈를
           # 자동으로 맡지 않는 PC 의 정리자도 보지 않는다(이슈 #20690)
           + " AND " + tracker.auto_clause(conn, "issue_task.id")
           # 담당자에게 보낸 화면 보내기 요청은 받은 쪽도 보낸 쪽도 사람이 누를 때만 시작한다(이슈 #20110 판단 47) — 정리 세션을 깨우지도 않는다
           + " AND NOT " + tracker.by_hand_clause(conn, "issue_task.id"))
    args = [arch_day, *tree_args]
    # 위임 처분 「등록만」 판(`위임대기`, 이슈 #1963 설계 6.3)은 위임 처분 요약 뒤에 풀릴 때까지 정리자 몫이 아니다.
    skip = [TAG_HUMAN, TAG_DEFER, _old(TAG_HUMAN), _old(TAG_DEFER), *tracker.SPAWN_TAGS, disposition.HOLD_TAG]
    if not for_action:
        skip += [TAG_SUGGEST, _old(TAG_SUGGEST)]
    for tag in skip:
        sql += " AND instr(',' || issue_task.tags || ',', ',' || ? || ',') = 0"
        args.append(tag)
    if iid is not None:
        sql += " AND issue_task.id=?"
        args.append(int(iid))
    return [dict(r) for r in conn.execute(sql + " ORDER BY issue_task.id", args)]


def is_candidate(conn, iid, *, for_action=True):
    """지금 이 순간 후보인가 — 행동 검사의 재확인(기본 `for_action=True`)."""
    return bool(_candidate_rows(conn, for_action=for_action, iid=iid))


def candidates(conn, limit=ROUND_LIMIT):
    """이번 회차에 볼 이슈 — 오래된 것(id)부터 `limit` 건, 형제는 묶음째(spec 5.1).

    한 건이 뽑히면 같은 부모를 둔 다른 후보도 같은 회차에 끌어온다. 묶음이 상한을
    넘기면 그 묶음까지만 넘긴다 — 형제를 따로 보면 병합·순서를 판단할 수 없다."""
    rows = _candidate_rows(conn)
    by_parent = {}
    for r in rows:
        if r["parent_id"]:
            by_parent.setdefault(r["parent_id"], []).append(r)
    picked, seen = [], set()
    for r in rows:
        if len(picked) >= int(limit):
            break
        if r["id"] in seen:
            continue
        for g in (by_parent[r["parent_id"]] if r["parent_id"] else [r]):
            if g["id"] not in seen:
                seen.add(g["id"])
                picked.append(g)
    return picked


def _dep_marks(conn, ids):
    """{issue_id: ["#N(상태)", "#M(상태·제안)"]} — 지도·sheet 의 선행 칸."""
    if not ids:
        return {}
    ph = ",".join("?" * len(ids))
    out = {}
    for r in conn.execute(
            "SELECT d.issue_id, d.dep_id, d.proposed, i.state FROM issue_dep d"
            f" JOIN issue_task i ON i.id=d.dep_id WHERE d.issue_id IN ({ph})"
            " ORDER BY d.issue_id, d.dep_id", list(ids)):
        mark = f"#{r['dep_id']}({r['state']}{'·제안' if r['proposed'] else ''})"
        out.setdefault(r["issue_id"], []).append(mark)
    return out


def board(conn, agents=None):
    """전체 지도(spec 4.7) — (머리 한 줄, 줄 목록). 열린·진행·보류를 한 줄씩.

    판단 재료일 뿐이다 — 서버는 지도를 근거로 아무것도 자동으로 하지 않는다.
    `agents` 는 `issues._launch_agents()` 결과다. None 이면 살아 있는 세션을 모른다
    (`issues.live_sessions_of` 의 계약 — 모르는 것을 있다고 말하지 않는다)."""
    import links
    rows = [dict(r) for r in conn.execute(
        "SELECT * FROM issue_task WHERE state IN ('open','doing','hold') ORDER BY id")]
    head = f"열린·진행·보류 {len(rows)}건"
    if len(rows) > BOARD_MAX:
        arch, day = tracker.archive_visible()
        rows = [dict(r) for r in conn.execute(
            "SELECT * FROM issue_task WHERE state='open'" + arch + " ORDER BY id",
            (day,))]
        head += f" — {BOARD_MAX}건을 넘어 열린 것(보관 제외) {len(rows)}건만 싣는다"
    deps = _dep_marks(conn, [r["id"] for r in rows])
    probe = links.Probe()       # 워크트리 조회 한 벌 — 진행 행마다 git 을 다시 띄우지 않는다(이슈 #1119 폴더 근거)
    lines = []
    for r in rows:
        parts = [f"#{r['id']} {r['title']}", r["state"], r["size"] or "크기?",
                 f"담당 {r['owner'] or '-'}"]
        if r["parent_id"]:
            parts.append(f"부모 #{r['parent_id']}")
        if r["tags"]:
            parts.append(f"태그 {r['tags']}")
        if deps.get(r["id"]):
            parts.append("선행 " + " ".join(deps[r["id"]]))
        if issues.live_sessions_of(conn, r["id"], agents):
            parts.append("세션 살아 있음")
        if r["state"] == "doing":
            b = links.branch_of_issue(conn, r["id"], probe=probe)
            if b is not None:
                parts.append(f"브랜치 {b.branch}")
        lines.append(" · ".join(parts))
    return head, lines


def mode(conn):
    """설정의 모드(`suggest`=제안 · `run`=실행). 회차가 쓰는 모드는 `round_mode` 다."""
    return defaults.get(conn, "steward.mode")


def round_mode(conn):
    """이 회차의 모드 — 실행권을 열 때 찍은 값(계획 P5). 찍힌 적이 없으면 설정값."""
    seen = tracker.setting_get(conn, "steward.mode_seen")
    return seen if seen in MODE_LABEL else mode(conn)


def focus(conn):
    """우선순위 메모(spec 5.6). 비면 관리인은 오래된 것부터 본다."""
    return (defaults.get(conn, "steward.focus") or "").strip()


def lease_state(conn, now=None):
    """실행권(spec 4.1) — 만료 시각이 있고 아직 안 지났으면 열림. 만료됐는데 안 치운
    것은 `expired` 다(`expire` 가 치운다)."""
    now = _ts(now)
    until = tracker.setting_get(conn, "steward.lease_until")
    opened = tracker.setting_get(conn, "steward.lease_opened")
    return {"open": bool(until) and now < until, "opened": opened,
            "until": until, "expired": bool(until) and now >= until}


def actions_today(conn, day=None):
    """그날 관리인 출처의 승인·닫기·병합·선행 수(spec 5.2 하루 상한).

    출처가 `steward` 인 줄만 센다 — 다른 세션이 같은 줄머리를 흉내 내도 출처가 `cli`
    다(계획 P9). 제안 모드 기록(`[정리자 제안]`)은 줄머리가 달라 안 센다."""
    day = day or tracker.today_str()
    heads = COUNTED + COUNTED_OLD
    like = " OR ".join("text LIKE ?" for _ in heads)
    return conn.execute(
        "SELECT COUNT(*) FROM issue_log WHERE src_kind='steward'"
        f" AND substr(at,1,10)=? AND ({like})",
        (day, *[head + "%" for head in heads])).fetchone()[0]


def _age_days(created):
    try:
        t = time.mktime(time.strptime((created or "")[:19], _FMT))
    except ValueError:
        return None
    return int((time.time() - t) // 86400)


def _facts(conn, row, deps):
    """후보 한 건의 사실 — 관리인이 행동을 고를 재료(spec 4.2 sheet)."""
    sibs = []
    if row["parent_id"]:
        sibs = [f"#{s['id']}({s['state']}) {s['title']}" for s in conn.execute(
            "SELECT id, state, title FROM issue_task WHERE parent_id=? AND id<>?"
            " ORDER BY id", (row["parent_id"], row["id"]))]
    return {"id": row["id"], "title": row["title"], "size": row["size"] or "",
            "hint": row["owner_hint"] or "", "prio": row["prio"],
            "parent": row["parent_id"], "siblings": sibs,
            "age_days": _age_days(row["created"]), "tags": row["tags"] or "",
            "deps": deps.get(row["id"], []), "body": (row["body"] or "")[:BODY_HEAD]}


def sheet(conn, *, now=None, agents=None):
    """회차 머리에 관리인이 읽는 한 장(spec 4.2) — 읽기만 한다(실행권 불필요)."""
    rows = candidates(conn)
    deps = _dep_marks(conn, [r["id"] for r in rows])
    head, lines = board(conn, agents)
    return {"mode": round_mode(conn), "setting_mode": mode(conn),
            "focus": focus(conn), "lease": lease_state(conn, now),
            "cap": {"limit": defaults.get(conn, "steward.daily_cap"),
                    "used": actions_today(conn)},
            "board_head": head, "board": lines,
            "issues": [_facts(conn, r, deps) for r in rows]}


def sheet_text(sh):
    """sheet 를 사람이 읽는 판으로 — `bin/steward sheet` 가 그대로 찍는다."""
    lease = sh["lease"]
    out = [f"# 이슈 정리자 sheet — 모드 {MODE_LABEL.get(sh['mode'], sh['mode'])}",
           ("실행권 " + (f"열림 ~{lease['until'][11:16]}" if lease["open"] else "없음")
            + f" · 하루 상한 {sh['cap']['used']}/{sh['cap']['limit']}"),
           "", "## 우선순위 메모",
           sh["focus"] or "(비어 있음 — 오래된 것부터 본다)",
           "", f"## 전체 지도 — {sh['board_head']}", *sh["board"],
           "", f"## 이번에 볼 이슈 {len(sh['issues'])}건"]
    for f in sh["issues"]:
        out += ["", f"### #{f['id']} {f['title']}",
                (f"크기 {f['size'] or '빈칸'} · 분류 제안 {f['hint'] or '없음'}"
                 f" · 우선순위 {f['prio']} · {f['age_days']}일째"
                 f" · 태그 {f['tags'] or '없음'}"),
                f"부모 #{f['parent']}" if f["parent"] else "부모 없음",
                "형제: " + (", ".join(f["siblings"]) or "없음"),
                "선행: " + (" ".join(f["deps"]) or "없음"),
                f["body"] or "(본문 없음)"]
    return "\n".join(out)


# ── 판정 층 ────────────────────────────────────────────────────────────────

ACTIONS = ("launch", "close", "merge", "dep", "defer", "human", "size", "done")
ACTION_LABEL = {"launch": "승인", "close": "닫기", "merge": "병합", "dep": "선행",
                "defer": "미룸", "human": "사람 몫", "size": "크기", "done": "마무리"}
NEEDS_WHY = ("launch", "close", "merge", "dep", "defer", "human")
CAPPED = ("launch", "close", "merge", "dep")    # 하루 상한이 걸리는 넷(spec 5.2)
CLOSE_KINDS = ("dup", "done", "void")
VOID_WHY_MIN = 20                                # 전제 소멸 근거 최소 글자 수
MERGE_MAX = 5
LEASE_SECONDS = 2 * 3600                         # 실행권 2시간(spec 4.1)
_SMALL = ("S", "M")                              # 관리인이 승인·병합하는 크기(spec 5.2)
_SHA = re.compile(r"[0-9a-fA-F]{7,40}")


def _int(v):
    """'#12'·'12' → 12. 숫자가 아니거나 9자리를 넘으면 None — `int()` 가 긴 숫자에서
    ValueError 로 500 을 내는 함정을 피한다(`_post_api_coord` 와 같은 상한)."""
    v = (v or "").strip().lstrip("#")
    return int(v) if v.isdecimal() and len(v) <= 9 else None


def _merge_ids(args):
    """병합 원본 목록 — 숫자 아닌 조각은 버리고 순서를 지켜 중복을 없앤다."""
    out = []
    for s in (args.get("ids") or "").split(","):
        n = _int(s)
        if n is not None and n not in out:
            out.append(n)
    return out


def job_enabled(conn):
    """배치 화면에서 `issue-steward` 잡을 끄면 API 도 거절한다(spec 5.2·8 안전장치).
    잡 행에서 읽는 것은 `enabled` 칸 하나다."""
    job = tracker.batch_job_by_key(conn, JOB_KEY)
    return bool(job and job.get("enabled"))


def _commit_exists(sha):
    """등록된 저장소 어딘가에 그 커밋이 있나(계획 P2 — 키는 등록 표(`config.MERGE_REPOS`)에서 읽는다, 이슈 #2294 판 A).
    git 이 실패하면 없는 것으로 친다 — 닫기의 근거는 확인된 것만 쓴다(fail-closed)."""
    import gitlog
    for key in list(config.MERGE_REPOS):
        spec = config.merge_repo(key)
        if spec is None:
            continue
        try:
            gitlog.resolve(spec["path"], sha)
            return True
        except (gitlog.NotFound, gitlog.GitError, OSError):
            continue                 # 못 찾음·git 실패·git 실행 불가 — 전부 「없음」
    return False


_NOT_NOW = "그새 사람이 처리했거나 조건이 바뀌었다"                 # 검사 시점의 후보 아님
_RACED = "검사 뒤 담당·상태가 바뀌었다(사람 판정 등), 아무것도 바꾸지 않았다"   # 효과 시점의 후보 아님


def _not_candidate(iid, why=_NOT_NOW):
    """「#N 는 지금 후보가 아니다 — <까닭>」 — 이 문구를 만드는 곳은 여기 하나다. 역할 지시문이 이 머리를
    보고 「그 이슈는 그대로 두고 넘어간다(`human` 을 부르지 않는다)」로 가른다(`prompts/steward.md` 종료
    코드 1). 검사(`check`·`_check_merge`)와 효과 단계의 조건부 쓰기(`_do_launch`·`_do_close`)가 쓴다."""
    return f"#{iid} 는 지금 후보가 아니다 — {why}"


def check(conn, action, args, *, now=None):
    """정책 검사(spec 5.2) — 통과면 None, 거절이면 사유 한 줄. 아무것도 안 바꾼다.

    공통: 잡이 켜져 있고, 실행권이 열려 있고, 대상이 지금 이 순간 후보다 — sheet 와
    행동 사이에 사람이 먼저 판정했을 수 있다(`issue_triage.apply` 와 같은 재확인).
    하루 상한은 모드와 상관없이 승인·닫기·병합·선행에 걸린다. 세는 것은 실행 모드의
    효과 줄뿐이라(`actions_today`) 제안 기록은 상한에 안 든다."""
    if action not in ACTIONS:
        return f"모르는 행동이다: {action}"
    if not job_enabled(conn):
        return "이슈 정리 잡이 꺼져 있다 — 배치 화면에서 켜야 행동을 받는다"
    if not lease_state(conn, now)["open"]:
        return "실행권이 없다 — 정리 회차 밖이다"
    if action == "done":
        return None
    if action in NEEDS_WHY and not (args.get("why") or "").strip():
        return "근거(--why)가 비었다"
    if action in CAPPED:
        cap = defaults.get(conn, "steward.daily_cap")
        if actions_today(conn) >= cap:
            return f"하루 상한 {cap}건에 닿았다 — 승인·닫기·병합·선행은 내일 받는다"
    if action == "merge":
        return _check_merge(conn, args)
    iid = _int(args.get("iid"))
    if iid is None:
        return "이슈 번호가 아니다"
    row = tracker.get(conn, iid)
    if row is None:
        return f"없는 이슈다: #{iid}"
    if not is_candidate(conn, iid):
        return _not_candidate(iid)
    return _CHECKS[action](conn, row, args)


def _check_launch(conn, row, args):
    if row["size"] not in _SMALL:
        return f"크기 {row['size'] or '빈칸'} 은 이슈 정리자가 승인하지 않는다 — S·M 만"
    deps = (args.get("deps") or "").strip()
    if deps and deps not in ("keep", "drop"):
        return "--deps 는 keep·drop 중 하나다"
    if tracker.proposed_deps_map(conn, [row["id"]]).get(row["id"]) and not deps:
        return "제안된 선행이 있다 — --deps keep(확정) 또는 drop(제거)을 골라라"
    if (args.get("prio") or "") not in ("", "high"):
        return "--prio 는 high 만 받는다"
    return None


def _check_close(conn, row, args):
    kind = (args.get("kind") or "").strip()
    ref = (args.get("ref") or "").strip()
    if kind not in CLOSE_KINDS:
        return "--kind 는 dup·done·void 중 하나다"
    if kind == "dup":
        n = _int(ref)
        if n is None:
            return "중복은 --ref #N 이 있어야 한다"
        if n == row["id"]:
            return "자기 자신의 중복일 수 없다"
        if tracker.get(conn, n) is None:
            return f"없는 이슈다: #{n}"
        return None
    if kind == "done":
        if ref.startswith("#"):
            n = _int(ref)
            other = tracker.get(conn, n) if n is not None else None
            if other is None:
                return f"없는 이슈다: {ref[:20]}"
            if other["state"] != "done":
                return f"#{n} 는 아직 안 닫혔다 — 이미 해결의 근거가 못 된다"
            return None
        if not _SHA.fullmatch(ref):
            return "이미 해결은 --ref 에 닫힌 이슈 #N 이나 커밋 sha 가 있어야 한다"
        if not _commit_exists(ref):
            return f"커밋 {ref[:12]} 를 등록된 저장소 어디서도 못 찾았다"
        return None
    if len((args.get("why") or "").strip()) < VOID_WHY_MIN:
        return f"전제 소멸은 근거가 {VOID_WHY_MIN}자 이상이어야 한다"
    return None


def _check_merge(conn, args):
    raw = [s for s in (args.get("ids") or "").split(",") if s.strip()]
    bad = [s for s in raw if _int(s) is None]
    if bad:
        return f"이슈 번호가 아니다: {bad[0].strip()[:20]}"
    ids = _merge_ids(args)
    if not 2 <= len(ids) <= MERGE_MAX:
        return f"병합은 서로 다른 이슈 2~{MERGE_MAX}건이다"
    if not (args.get("title") or "").strip():
        return "병합 이슈 제목이 비었다"
    for n in ids:
        row = tracker.get(conn, n)
        if row is None:
            return f"없는 이슈다: #{n}"
        if not is_candidate(conn, n):
            return _not_candidate(n)
        if row["size"] not in _SMALL:
            return f"#{n} 크기 {row['size'] or '빈칸'} — 병합은 S·M 만"
        if tracker.is_merge_source(conn, n):
            return f"#{n} 는 이미 다른 병합의 원본이다"
    return None


def _check_dep(conn, row, args):
    on = _int(args.get("on"))
    if on is None:
        return "--on 이 이슈 번호가 아니다"
    return tracker.dep_reject_reason(conn, row["id"], on)


def _check_defer(conn, row, args):
    if not focus(conn):
        return "우선순위 메모가 비어 있다 — 미룸은 메모가 미뤄도 된다고 한 일에만 쓴다"
    return None


def _check_human(conn, row, args):
    if (args.get("hint") or "") not in tracker.HINTS:
        return "--hint 는 claude·me·drop 중 하나다"
    return None


def _check_size(conn, row, args):
    if row["size"]:
        return f"크기가 이미 {row['size']} 다 — 이슈 정리자는 빈칸만 채운다"
    if (args.get("size") or "") not in tracker.SIZES:
        return "크기는 S·M·L 중 하나다"
    return None


_CHECKS = {"launch": _check_launch, "close": _check_close, "dep": _check_dep,
           "defer": _check_defer, "human": _check_human, "size": _check_size}


def _plus(ts, seconds):
    t = time.mktime(time.strptime(ts, _FMT)) + seconds
    return time.strftime(_FMT, time.localtime(t))


def _strip_tag_everywhere(conn, tag):
    """태그 하나를 모든 이슈에서 뗀다 — 뗀 수. 한 줄씩 `claim_issue_tag`(조건부 UPDATE).

    목록은 `issue_task` 뷰에서 읽는다 — 관리인 태그가 붙는 이슈는 후보라 늘 이 뷰 안에
    있고, `issue` 표를 직접 보는 목록형 조회는 `tests/test_inbox_leak.py` 가 막는다."""
    ids = [r["id"] for r in conn.execute(
        "SELECT id FROM issue_task WHERE instr(',' || tags || ',', ',' || ? || ',') > 0",
        (tag,))]
    return sum(1 for i in ids if tracker.claim_issue_tag(conn, i, tag))


def _focus_hash(text):
    return hashlib.sha256((text or "").encode("utf-8")).hexdigest()[:16]


def open_lease(conn, now=None):
    """회차 시작(배치 발사 후 훅) — 실행권을 2시간 연다. (True, 한 줄).

    **맨 먼저** 만료됐는데 안 치운 옛 실행권을 치운다(`expire` — 요약·알림을 보낸다, 계획
    P8). 수동 「지금 실행」이 만료 tick 보다 먼저 와도 앞 회차 요약이 사라지지 않는다. 새
    모드를 찍기(`mode_seen`) 전이어야 옛 회차가 옛 모드로 요약된다.

    여는 김에 둘을 맞춘다(spec 5.6·5.7). 모드가 지난 회차와 다르면 `정리자:제안` 을
    전부 떼고, 우선순위 메모가 바뀌었으면 `정리자:미룸` 을 전부 뗀다 — 새 모드·새
    메모 아래서 다시 판단받게 하려는 것이다. 이 회차의 모드는 여기서 찍은
    `steward.mode_seen` 이다(계획 P5)."""
    now = _ts(now)
    flushed = expire(conn, now)
    notes = [f"앞 회차 정리 — {flushed}"] if flushed else []
    cur = mode(conn)
    if tracker.setting_get(conn, "steward.mode_seen") != cur:
        n = _strip_tag_everywhere(conn, TAG_SUGGEST)
        if n:
            notes.append(f"모드가 바뀌어 제안 {n}건을 다시 본다")
        tracker.setting_set(conn, "steward.mode_seen", cur)
    h = _focus_hash(focus(conn))
    if tracker.setting_get(conn, "steward.focus_hash") != h:
        n = _strip_tag_everywhere(conn, TAG_DEFER)
        if n:
            notes.append(f"메모가 바뀌어 미룬 {n}건을 다시 본다")
        tracker.setting_set(conn, "steward.focus_hash", h)
    until = _plus(now, LEASE_SECONDS)
    tracker.setting_set(conn, "steward.lease_opened", now)
    tracker.setting_set(conn, "steward.lease_until", until)
    head = f"실행권 {now[11:16]}~{until[11:16]} · 모드 {MODE_LABEL[cur]}"
    return True, " · ".join([head, *notes])


def close_lease(conn):
    """실행권을 닫는다 — 여는 시각(`lease_opened`)은 요약 중복 방지 키로 남긴다."""
    tracker.setting_set(conn, "steward.lease_until", "")


def has_work(conn, now=None):
    """배치 게이트 판정(spec 4.1) — (띄울까, 사유). 앞 회차 실행권이 열려 있거나 볼
    이슈가 0건이면 접는다. 수동 「지금 실행」도 같은 판정을 받는다."""
    if lease_state(conn, now)["open"]:
        return False, "앞 회차 실행권이 아직 열려 있다"
    n = len(candidates(conn))
    if n == 0:
        return False, "볼 이슈 0건"
    return True, f"볼 이슈 {n}건"


# ── 요약 층 ────────────────────────────────────────────────────────────────

def digest(conn, opened, *, expired=False):
    """회차 요약(spec 7절) — 실행권이 열린 뒤의 관리인 로그를 **센 값**이다. 세션이 쓴
    문장을 근거로 쓰지 않는다(공리 1). 행동으로 세는 줄은 출처가 `steward` 인 것뿐이다 —
    다른 세션이 줄머리를 흉내 내도 출처가 `cli` 라 안 센다. 거절(`REJECT_HEAD`)은 요청의
    출처로 남으므로 줄머리로만 센다(계획 P9).

    보낼지(`send`): 제안 모드는 늘, 실행 모드는 사람 몫이 있을 때만, 마무리 없이 끝난
    회차(`expired`)는 늘. 모드는 회차를 열 때 찍은 값이다(`round_mode`, 계획 P5).
    조회는 `issue_task` 뷰다 — 관리인 로그는 이슈(조각 아님)에만 붙는다. 그새 지워진 이슈의
    줄은 제목을 못 읽어 빠진다(`tracker.delete` 는 로그 행을 남긴다)."""
    m = round_mode(conn)
    heads = [head for head, _label in SUMMARY_HEADS] + [REJECT_HEAD]
    heads += [_old(h) for h in heads]
    like = " OR ".join("l.text LIKE ?" for _ in heads)
    rows = [dict(r) for r in conn.execute(
        "SELECT l.issue_id, l.text, l.src_kind, i.title FROM issue_log l"
        " JOIN issue_task i ON i.id=l.issue_id"
        f" WHERE l.at>=? AND ({like}) ORDER BY l.id",
        (opened, *[head + "%" for head in heads]))]
    by_head, items, rejected = {}, [], 0
    for r in rows:
        text = r["text"]
        if text.startswith(_old("[정리자")):
            text = "[정리자" + text[len(_old("[정리자")):]
        if text.startswith(REJECT_HEAD):
            rejected += 1
        elif r["src_kind"] == "steward":
            for head, _label in SUMMARY_HEADS:
                if text.startswith(head):
                    by_head[head] = by_head.get(head, 0) + 1
                    if head == HEAD_HUMAN or (m == "suggest" and head == HEAD_SUGGEST):
                        rest = text[len(head):].strip(" —")
                        items.append(f"#{r['issue_id']} {r['title']} — {rest}")
                    break
    counts = {label: by_head[head] for head, label in SUMMARY_HEADS if head in by_head}
    human, suggested = by_head.get(HEAD_HUMAN, 0), by_head.get(HEAD_SUGGEST, 0)
    if m == "run":
        title = f"🗂 이슈 정리자 — 사람 몫 {human}건"
    else:
        title = f"🗂 이슈 정리자 제안 — {suggested}건"
    lines = [f"모드: {MODE_LABEL[m]}",
             "행동: " + (" · ".join(f"{k} {v}" for k, v in counts.items()) or "없음"),
             *items]
    if rejected:
        lines.append(f"정책 거절 {rejected}건")
    if expired:
        lines.append("정리 회차가 마무리 없이 끝났다(done 없이 실행권 만료)")
    return {"title": title, "body": "\n".join(lines),
            "url": f"{config.OPS_SVC_BASE}/delegate",      # 정리할 이슈가 모이는 자리(이슈 #20619)
            "send": expired or m == "suggest" or human > 0,
            "counts": counts, "rejected": rejected}


def _publish(conn, d, opened):
    """요약을 알리고(보낼 것이면) `steward.last_digest` 에 남긴다 — (나갔나, 막힌 사유).

    폰 발송이 막히면(음소거·조용시간·중복 — `emit_detail` 이 `(False, 사유)` 를 준다) 나갔다고
    적지 않는다. 막힌 알림도 원장에는 남아 알림함에 보인다. 중복 키는 회차를 연 시각이라 같은
    회차의 요약은 두 번 안 간다. 안 보낼 요약(실행 모드에서 사람 몫 0건)도 여기에는 남는다."""
    sent, gate = False, ""
    if d["send"]:
        sent, gate = notify.emit_detail("steward", d["title"], body=d["body"], url=d["url"],
                                        prio=3, dedup=f"steward-{opened}")
    tracker.setting_set(conn, "steward.last_digest", json.dumps(
        {"opened": opened, "title": d["title"], "body": d["body"], "sent": bool(sent)},
        ensure_ascii=False))
    return bool(sent), gate


def finish(conn):
    """`done` — 요약을 만들어 알리고 실행권을 닫는다. 요약 한 줄을 돌려준다(알림이 나갔는지
    포함). 실행권 검사는 `check` 가 이미 했다 — 닫힌 뒤의 두 번째 `done` 은 거기서 거절된다."""
    opened = tracker.setting_get(conn, "steward.lease_opened")
    d = digest(conn, opened)
    sent, gate = _publish(conn, d, opened)
    close_lease(conn)
    if sent:
        tail = "알림 보냄"
    elif not d["send"]:
        tail = "알림 없음(사람 몫 0건)"
    else:
        tail = f"알림 안 나감({'게이트:' + gate if gate else '발송 실패'})"
    return f"{d['title']} — {tail}"


def expire(conn, now=None):
    """`done` 없이 만료된 회차를 치운다(spec 4.4) — 치웠으면 요약 제목, 아니면 "".
    마무리 없이 끝난 회차는 늘 알린다. 아직 열려 있는 실행권은 안 건드린다."""
    s = lease_state(conn, now)
    if not s["expired"]:
        return ""
    d = digest(conn, s["opened"], expired=True)
    _publish(conn, d, s["opened"])
    close_lease(conn)
    return d["title"]


# ── 적용 층 ────────────────────────────────────────────────────────────────

ROUTE_ACTIONS = ("sheet",) + ACTIONS     # 라우트가 받는 행동 이름 — sheet 는 읽기라 검사를 안 탄다
CLOSE_LABEL = {"dup": "중복", "done": "이미 해결", "void": "전제 소멸"}


def _request_src():
    """이 스레드에 심긴 요청의 출처 `(kind, detail, session)` — 안 심겼으면 None.

    `act` 가 `steward` 를 덮어쓰기 전에 챙겨 둔다. 심긴 값만 읽는다 — `tracker._src_now` 는 안 심겼을
    때 환경으로 유도한 값을 내는데, 그 값을 심긴 출처처럼 되돌리면 안 되기 때문이다."""
    return tracker._src_now() if tracker.src_kind_now() else None


def _restore_src(prev):
    """`act` 가 심은 `steward` 를 걷는다 — 요청의 출처로 되돌리고, 없었으면 지운다.

    돌아간 뒤 이 스레드의 출처가 `steward` 인 길은 없다. `act` 밖에서 새어 든 `steward` 도 되살리지
    않는다 — 담당 게이트(`tracker.OWNER_GATE_OPEN`)가 이 출처 하나만 예외로 열기 때문이다(spec 5.4)."""
    if prev is None or prev[0] == "steward":
        tracker.clear_src()
    else:
        tracker.set_src(*prev)


def _refusal_targets(conn, action, args):
    """거절 줄을 남길 이슈 — 있는 것만, 최대 `MERGE_MAX` 건(spec 8절).

    요청이 이슈 번호를 몇 개든 실을 수 있다. 안 거르면 없는 번호에 유령 줄이 쌓이고 한 요청이 로그를
    부풀린다. 상한은 병합 원본 상한(2~5건)과 같다."""
    ids = _merge_ids(args) if action == "merge" else [_int(args.get("iid"))]
    out = []
    for n in ids:
        if n is not None and tracker.get(conn, n) is not None:
            out.append(n)
            if len(out) == MERGE_MAX:
                break
    return out


def act(conn, action, args, *, now=None, agents=None):
    """관리인 요청 하나(spec 4.2·5.3) — (HTTP 코드, 응답 dict).

    순서가 계약이다: 검사(`check`) → 출처 `steward` 심기 → 효과 → 요청의 출처로 되돌림. 담당 게이트가
    이 출처 하나만 예외로 열기 때문에(spec 5.4) 검사를 통과하기 전에는 심지 않고, 효과가 끝나면 —
    예외로 끝나도 — 걷는다. 거절은 대상 이슈에 `[정리자 거절]` 로 남긴다(spec 8절). 그 줄의 출처는
    요청의 것(`cli`)이다. `sheet` 는 읽기라 검사를 안 탄다(실행권 불필요, `agents` 는 그 전용이다).

    인자는 값마다 앞뒤 공백을 한 번 걷은 사본을 만들어 검사와 효과 둘에 같이 넘긴다 — `check` 가 다듬어
    검사한 값을 효과가 날값으로 읽으면 정책을 지난 뒤에 KeyError(500)가 난다. 문자열이 아닌 값은
    버린다(라우트는 폼이라 문자열뿐이다)."""
    args = {k: v.strip() for k, v in (args or {}).items() if isinstance(v, str)}
    if action == "sheet":
        sh = sheet(conn, now=now, agents=agents)
        return 200, {"ok": True, "sheet": sh, "text": sheet_text(sh)}
    reason = check(conn, action, args, now=now)
    if reason is not None:
        label = ACTION_LABEL.get(action, action)
        for t in _refusal_targets(conn, action, args):
            tracker.add_log(conn, t, f"{REJECT_HEAD} {label} — {reason}")
        return 409, {"ok": False, "msg": f"거절 — {reason}"}
    prev = _request_src()
    try:
        tracker.set_src("steward", action)
        if action == "done":
            return 200, {"ok": True, "msg": finish(conn)}
        return _EFFECTS[action](conn, args, round_mode(conn) == "run")
    finally:
        _restore_src(prev)


def _ok(msg, **extra):
    return 200, {"ok": True, "msg": msg, **extra}


def _do_launch(conn, args, run):
    """승인(spec 5.3). 제안 모드는 이슈 상세의 「Claude 제안」 카드에 「클로드에게 위임」을 세우고 기록만 남긴다.

    실행 모드의 쓰기는 파이썬 sqlite3 암묵 트랜잭션 하나다(최종 리뷰 I-2). 첫 쓰기가 담당의 조건부
    쓰기다 — 「담당 빈칸·열림」일 때만 담당 클로드(`--prio high` 면 우선순위도 같은 문장에서)를 쓴다.
    `check` 와 이 쓰기 사이에 사람이 담당을 「내가」로 정할 수 있고, 출처 `steward` 는 담당
    게이트(`tracker.OWNER_GATE_OPEN`)를 지나므로 조건 없이 쓰면 그 판정을 덮고 띄운다. 조건이
    어긋나면 `update` 가 되돌리고 409 「#N 는 지금 후보가 아니다」다. 선행 확정·제거와 승인 줄이 같은
    트랜잭션에 실리고 승인 줄(`add_log`)의 커밋이 묶음을 커밋한다. 그래서 409 나 예외면 선행·우선순위도
    그대로다(역할 지시문 종료 코드 1 「행동은 하나도 적용되지 않았다」). 담당만 먼저 커밋하면
    `--deps keep` 확정 전에 tick 이 띄울 수도 있다(칩은 `proposed=1` 선행을 안 본다).

    승인 줄은 발사 **전에** 쓴다 — 발사 시도가 어떻게 끝나든 승인과 그 셈(하루 상한)이 함께 선다.
    그래서 그 줄에는 발사 결과가 없다. 결과는 응답 한 줄에 싣고, 이슈 로그에는 실패(`[발사 실패]`)와
    예외(`[발사 시도 예외]`)만 저마다의 줄로 남는다."""
    iid, why = _int(args["iid"]), args["why"]
    deps, prio = args.get("deps", ""), args.get("prio", "")
    extra = (f" · 선행 {deps}" if deps else "") + (" · 우선순위 높음" if prio == "high" else "")
    if not run:
        tracker.set_owner_hint(conn, iid, "claude")
        tracker.add_issue_tag(conn, iid, TAG_SUGGEST)
        tracker.add_log(conn, iid, f"{HEAD_SUGGEST} 승인{extra} — {why}")
        return _ok(f"제안 — #{iid} 승인(이슈 상세의 「Claude 제안」 카드에 세웠다)")
    fields = {"owner": "claude"}
    if prio == "high":
        fields["prio"] = "high"
    try:
        # 출처가 steward 라 담당 게이트를 지난다. 담당이 써져야 대기열에 든다.
        if not tracker.update(conn, iid, expect={"owner": "", "state": "open"}, commit=False,
                              **fields):
            return 409, {"ok": False, "msg": f"거절 — {_not_candidate(iid, _RACED)}"}
        if deps == "keep":
            conn.execute("UPDATE issue_dep SET proposed=0 WHERE issue_id=? AND proposed=1",
                         (iid,))
        elif deps == "drop":
            for d in tracker.proposed_deps_map(conn, [iid]).get(iid, []):
                tracker.remove_dep(conn, iid, d, commit=False)
        tracker.add_log(conn, iid, f"{HEAD_LAUNCH} {why}{extra}")     # 묶음을 커밋한다
    except Exception:
        conn.rollback()
        raise
    try:
        line = issues.launch_ready_now(conn, iid, f"정리자 승인 — {why}")
    except Exception as e:                                  # noqa: BLE001 — 승인은 이미 섰다
        line = issues.launch_exception_line(conn, iid, e)
    return _ok(f"승인 #{iid} — {line}")


def _close_label(kind, ref):
    """닫음 줄·응답에 적는 근거 라벨 — `중복 #N`·`이미 해결 <ref>`·`전제 소멸`(spec 5.3)."""
    label = CLOSE_LABEL[kind]
    if kind == "dup":
        return f"{label} #{_int(ref)}"
    if kind == "done":
        return f"{label} {ref}"
    return label


def _do_close(conn, args, run):
    """닫기(spec 5.3). 제안 모드는 이슈 상세의 「Claude 제안」 카드에 「안 함」을 세우고 기록만 남긴다.

    실행 모드는 착수 전 절단으로 닫고 열린 결정을 치운다 — 쓰기는 `_do_launch` 와 같은 꼴의 암묵
    트랜잭션 하나다(최종 리뷰 I-2). 첫 쓰기가 「담당 빈칸·열림」일 때만 닫는 조건부 쓰기라, `check` 뒤에
    사람이 「내가」로 가져간 이슈는 닫지 않고 409 「#N 는 지금 후보가 아니다」다. 결정 치우기(사람이 그새
    답한 결정은 `expect_state` 로 안 덮는다)와 닫음 줄이 같은 트랜잭션에 실리고, 닫음 줄의 커밋이
    묶음을 커밋한다. 결정을 먼저 치울 수도 있지만 여기서는
    닫기가 먼저다 — 한 트랜잭션이라 순서가 보이지 않고, 닫기(`update`)는 결정을 읽지 않는다."""
    iid, why = _int(args["iid"]), args["why"]
    label = _close_label(args["kind"], args.get("ref", ""))
    if not run:
        tracker.set_owner_hint(conn, iid, "drop")
        tracker.add_issue_tag(conn, iid, TAG_SUGGEST)
        tracker.add_log(conn, iid, f"{HEAD_SUGGEST} 닫기({label}) — {why}")
        return _ok(f"제안 — #{iid} 닫기({label}, 이슈 상세의 「Claude 제안」 카드에 「안 함」으로 세웠다)")
    try:
        if not tracker.update(conn, iid, state="done", end_kind="절단",
                              expect={"owner": "", "state": "open"}, commit=False):
            return 409, {"ok": False, "msg": f"거절 — {_not_candidate(iid, _RACED)}"}
        for e in tracker.unanswered_decisions(conn, iid):
            tracker.set_decision_state(conn, e["id"], "dropped", expect_state="open",
                                       commit=False)
        tracker.add_log(conn, iid, f"{HEAD_CLOSE} {label} — {why}")   # 묶음을 커밋한다
    except Exception:
        conn.rollback()
        raise
    return _ok(f"닫음 #{iid} — {label}")


def _do_merge(conn, args, run):
    """병합(spec 5.3). 실행 모드는 기존 병합 레일로 합쳐 담당 빈칸의 새 이슈를 만들고, 제안 모드는
    원본마다 기록과 태그만 남긴다. 새 이슈의 출처도 `steward` 다 — 생성 경로 그물
    (`tests/test_issue_src_paths.py`)이 이 자리를 센다."""
    ids, why = _merge_ids(args), args["why"]
    refs = ",".join(f"#{i}" for i in ids)
    if not run:
        for i in ids:
            tracker.add_issue_tag(conn, i, TAG_SUGGEST)
            tracker.add_log(conn, i, f"{HEAD_SUGGEST} 병합 {refs} — {why}")
        return _ok(f"제안 — {refs} 병합")
    new_id, reason = tracker.merge_register(conn, [str(i) for i in ids],
                                            args["title"], args.get("body", ""))
    if reason:
        return 409, {"ok": False, "msg": f"거절 — {reason}"}
    tracker.add_log(conn, new_id, f"{HEAD_MERGE} {refs} — {why}")
    return _ok(f"병합 {refs} → #{new_id}(담당 빈칸 — 이어서 승인할 수 있다)", new=new_id)


def _do_dep(conn, args, run):
    """선행(spec 5.3). 실행 모드는 확정으로 기록하고, 제안 모드는 기록과 태그만 남긴다."""
    iid, on, why = _int(args["iid"]), _int(args["on"]), args["why"]
    if not run:
        tracker.add_issue_tag(conn, iid, TAG_SUGGEST)
        tracker.add_log(conn, iid, f"{HEAD_SUGGEST} 선행 #{on} 뒤 — {why}")
        return _ok(f"제안 — #{iid} 는 #{on} 뒤")
    reason = tracker.add_dep(conn, iid, on)
    if reason:
        return 409, {"ok": False, "msg": f"거절 — {reason}"}
    # add_dep 은 INSERT OR IGNORE 라 이미 있는 제안 행을 확정하지 못한다(계획 P4).
    conn.execute("UPDATE issue_dep SET proposed=0 WHERE issue_id=? AND dep_id=?", (iid, on))
    conn.commit()
    tracker.add_log(conn, iid, f"{HEAD_DEP} #{on} 뒤 — {why}")
    return _ok(f"선행 #{iid} ← #{on}")


def _do_defer(conn, args, run):
    """미룸(spec 5.3) — 두 모드가 같다. 메모가 미뤄도 된다고 한 일을 이번엔 안 본다."""
    iid, why = _int(args["iid"]), args["why"]
    tracker.add_issue_tag(conn, iid, TAG_DEFER)
    tracker.add_log(conn, iid, f"{HEAD_DEFER} {why}")
    return _ok(f"미룸 #{iid}")


def _do_human(conn, args, run):
    """사람 몫(spec 5.3) — 두 모드가 같다. 권고를 이슈 상세의 「Claude 제안」 카드에 세우고 사람에게 넘긴다."""
    iid, why, hint = _int(args["iid"]), args["why"], args["hint"]
    tracker.set_owner_hint(conn, iid, hint)
    tracker.add_issue_tag(conn, iid, TAG_HUMAN)
    tracker.add_log(conn, iid,
                    f"{HEAD_HUMAN} — {why} (권고: {tracker.HINT_LABEL[hint]})")
    return _ok(f"사람 몫 #{iid} — 권고 {tracker.HINT_LABEL[hint]}")


def _do_size(conn, args, run):
    """크기 채움(spec 5.3) — 두 모드가 같다."""
    iid, size = _int(args["iid"]), args["size"]
    # 빈칸일 때만 쓴다 — 조건부 UPDATE 라 그새 사람이 채웠으면 0행이다. `update()` 를 안
    # 쓰는 것은 분류기(`issue_triage.apply`)와 같은 이유다(`updated` 를 안 민다).
    cur = conn.execute("UPDATE issue SET size=? WHERE id=? AND (size IS NULL OR size='')",
                       (size, iid))
    conn.commit()
    if not cur.rowcount:
        return 409, {"ok": False, "msg": "거절 — 그새 크기가 채워졌다"}
    tracker.add_log(conn, iid, f"{HEAD_SIZE} {size}")
    return _ok(f"크기 #{iid} = {size}")


_EFFECTS = {"launch": _do_launch, "close": _do_close, "merge": _do_merge,
            "dep": _do_dep, "defer": _do_defer, "human": _do_human, "size": _do_size}
