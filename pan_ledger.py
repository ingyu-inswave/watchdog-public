"""pan_ledger — 판 장부(이슈 본문 이정표 구획의 판 목록과 판마다 상태 줄 하나) 읽기·쓰기(이슈 #1779).

트랙 하나가 이슈 하나다. 이슈 본문의 이정표 구획(`BEGIN`~`END`)에 `### 판 k/N — 제목` 블록이 하나라도
있으면 그 구획이 판 장부이고, 블록마다 `상태:` 줄 하나가 그 판의 상태다. 위쪽은 순수 층(DB 연결 없음),
아래쪽은 conn 을 받는 층(끝남·안 함의 근거 대조와 상태 바꾸기 `apply`)이다. `issues` 를 import 하지 않는다
— `issues` 가 이 모듈을 import 한다(순환 금지).
표지 정규식과 판 머리 정규식은 `issues._marker_line`·`issues._PLAN_BLOCK_RE` 와 같은 글자를 쓴다."""
import os
import re
import sqlite3
from dataclasses import dataclass
from datetime import date as _date

import config
import gitlog
import resvtime
import tracker

BEGIN = "<!-- 이정표:시작 -->"      # issues.MILESTONE_BEGIN 과 같은 값(시험이 잰다)
END = "<!-- 이정표:끝 -->"          # issues.MILESTONE_END 와 같은 값
STATES = ("진행", "기다림", "끝남", "안 함")
LOG_TAG = "[판 장부]"
SKIP_TAG = "[판 안 함]"
SKIP_YES, SKIP_NO = "안 한다", "이어 간다"
# 판 하나를 다른 이슈로 나눠 머지하는 길(이슈 #20134) — 사람이 이 이슈의 「[판 나눔] 판 k」 결정에 「나눈다」로 답하고,
# 세션이 그 뒤 만든 이슈를 처리 줄 「[판 나눔 처리] <이슈>.<순번> → #<나눈 이슈>」로 남기면 그 이슈의 착지 sha 가 판 k 의 끝남 근거다.
SPLIT_TAG = "[판 나눔]"
SPLIT_YES, SPLIT_NO = "나눈다", "나누지 않는다"
SPLIT_DONE_TAG = "[판 나눔 처리]"

_DONE_STATES = ("끝남", "안 함")
# 기다림을 거는 안내의 꼬리(이슈 #20348) — 발사문·닫기 거절문·깨우기 글·예약 거절문이 같이 쓴다(`condwake.GUIDE`·`GUIDE_SHORT` 가 읽는다)
WAIT_GUIDE = ("기다리는 것이 다른 이슈의 닫힘·판 착지나 머지 요청이면 `--cond-issue <번호>[:<판>]`·`--cond-merge <요청번호>` 를 "
              "함께 단다 — 그게 끝나면 날짜 전에 깬다")
WAIT_GUIDE_SHORT = "이슈·머지 요청이 끝나길 기다리면 --cond-issue <번호>[:<판>]·--cond-merge <요청번호> 도"
# 표지는 0열 단독 줄만(issues._marker_line 과 같은 꼴). 들여쓴 줄은 코드 블록이라 표지가 아니다.
_BEGIN_RE = re.compile(rf"^{re.escape(BEGIN)}[ \t]*\r?$")
_END_RE = re.compile(rf"^{re.escape(END)}[ \t]*\r?$")
# 판 머리 — issues._PLAN_BLOCK_RE 와 같은 글자. line.strip() 에 건다.
_HEAD_RE = re.compile(r"^###\s*판\s*(\d+)\s*/\s*(\d+)\s*(?:[—–-]\s*(.*))?$")
_STATUS_RE = re.compile(r"^\s*상태\s*:\s*(.*?)\s*$")
_SIZE_RE = re.compile(r"^\s*크기\s*:\s*(.*?)\s*$")
# 펜스 — 0~3칸 들여쓴 ``` 또는 ~~~ 로 열고, 같은 글자로 열린 길이 이상이면 닫는다.
_FENCE_RE = re.compile(r"^ {0,3}(`{3,}|~{3,})(.*)$")

_WAIT_RE = re.compile(r"^기다림\s+([0-9]{4}-[0-9]{2}-[0-9]{2})(?:\s+([0-9]{2}:[0-9]{2}))?\s*[—–-]+\s*(.*)$")
_DONE_RE = re.compile(r"^끝남\s+([0-9a-f]{7,40})$")
_SKIP_RE = re.compile(r"^안\s*함\s+([0-9]+)\.([0-9]+)$")
# 탭 밖 제어 문자(줄 가운데 \r 하나·NUL 등) — `format_status` 가 못 쓰는 값을 읽지도 않게 「?」로 접는다.
_CTRL_RE = re.compile(r"[\x00-\x08\x0a-\x1f\x7f]")


@dataclass(frozen=True)
class Pan:
    k: int                 # 머리 「### 판 k/N」 의 k(다시 번호 매기지 않는다)
    n: int
    title: str
    size: str = ""         # 블록 안 첫 「크기:」 값
    state: str = ""        # "" 상태 줄 없음 | STATES 하나 | "?" 못 읽는 상태 줄
    date: str = ""         # 기다림의 YYYY-MM-DD
    cond: str = ""         # 기다림의 조건
    sha: str = ""          # 끝남의 sha
    addr: str = ""         # 안 함의 "<이슈>.<순번>"
    raw: str = ""          # 상태 줄 값 원문
    hm: str = ""           # 기다림의 시각 HH:MM — 빈 글은 시각 없는 줄(08:00, 이슈 #20485 3-2)

    @property
    def when(self) -> str:
        """깨운 줄(`[판 깨움] 판 k <when>`)과 다시 기다리기 거절의 열쇠 — 시각 없는 줄은 날짜만."""
        return resvtime.ledger_when(self.date, self.hm)


def _fenced(lines):
    """줄마다 펜스 안이면 True(여는 줄·닫는 줄 포함) — 펜스 안 줄은 표지·머리·상태 줄로 읽지 않는다."""
    out, fence = [], None
    for line in lines:
        s = line.rstrip("\r")
        if fence is None:
            m = _FENCE_RE.match(s)
            if m and not (m.group(1)[0] == "`" and "`" in m.group(2)):
                fence = m.group(1)
                out.append(True)
                continue
            out.append(False)
        else:
            m = _FENCE_RE.match(s)
            if m and m.group(1)[0] == fence[0] and len(m.group(1)) >= len(fence) and not m.group(2).strip():
                fence = None
            out.append(True)
    return out


def _region(lines, fenced):
    """(BEGIN 줄 다음 줄 번호, END 줄 번호) — 펜스 밖 첫 BEGIN 과 그 뒤 펜스 밖 첫 END. 짝이 없으면 None."""
    b = next((i for i, ln in enumerate(lines) if not fenced[i] and _BEGIN_RE.match(ln)), None)
    if b is None:
        return None
    e = next((i for i in range(b + 1, len(lines)) if not fenced[i] and _END_RE.match(lines[i])), None)
    return None if e is None else (b + 1, e)


def _blocks(lines, fenced, lo, hi):
    """[lo, hi) 안 판 블록 목록. 블록마다 dict(k, n, title, head, size, size_i, status_i, raw)."""
    out = []
    for i in range(lo, hi):
        if fenced[i]:
            continue
        m = _HEAD_RE.match(lines[i].strip())
        if m:
            out.append({"k": int(m.group(1)), "n": int(m.group(2)), "title": (m.group(3) or "").strip(),
                        "head": i, "size": "", "size_i": None, "status_i": None, "raw": ""})
            continue
        if not out:
            continue
        cur = out[-1]
        if cur["status_i"] is None:
            sm = _STATUS_RE.match(lines[i])
            if sm:
                cur["status_i"], cur["raw"] = i, sm.group(1)
                continue
        if cur["size_i"] is None:
            zm = _SIZE_RE.match(lines[i])
            if zm:
                cur["size_i"], cur["size"] = i, zm.group(1)
    return out


def _locate(body):
    """(줄 목록, 블록 목록) — 장부가 없으면 None."""
    lines = (body or "").split("\n")
    fenced = _fenced(lines)
    span = _region(lines, fenced)
    if span is None:
        return None
    blocks = _blocks(lines, fenced, *span)
    return (lines, blocks) if blocks else None


def _pan(b):
    if b["status_i"] is None:
        return Pan(k=b["k"], n=b["n"], title=b["title"], size=b["size"])
    st = parse_status(b["raw"])
    return Pan(k=b["k"], n=b["n"], title=b["title"], size=b["size"], raw=b["raw"], **st)


def parse_ledger(body: str) -> list[Pan] | None:
    """본문의 판 장부. 구획 짝이 없거나 판 블록이 하나도 없으면 None(판 하나뿐이어도 장부다)."""
    loc = _locate(body)
    return None if loc is None else [_pan(b) for b in loc[1]]


def parse_status(value: str) -> dict:
    """상태 줄 값 → dict(state, date, hm, cond, sha, addr). 못 읽으면 state "?"."""
    v = (value or "").strip()
    out = {"state": "?", "date": "", "hm": "", "cond": "", "sha": "", "addr": ""}
    if _CTRL_RE.search(v):
        return out
    if v == "진행":
        out["state"] = "진행"
    elif m := _WAIT_RE.match(v):
        hm, cond = m.group(2) or "", m.group(3).strip()
        try:
            _date.fromisoformat(m.group(1))
        except ValueError:
            return out
        if hm and resvtime.parse_hm(hm) != hm:
            return out
        if cond:
            out.update(state="기다림", date=m.group(1), hm=hm, cond=cond)
    elif m := _DONE_RE.match(v):
        out.update(state="끝남", sha=m.group(1))
    elif m := _SKIP_RE.match(v):
        out.update(state="안 함", addr=f"{m.group(1)}.{m.group(2)}")
    return out


def format_status(state: str, *, date="", cond="", sha="", addr="", hm="") -> str:
    """상태 줄의 값 부분(예 "끝남 52811040e8"). 다시 읽어 같은 상태가 안 나오면 ValueError."""
    if state == "진행":
        v = "진행"
    elif state == "기다림":
        v = f"기다림 {resvtime.ledger_when(date, hm)} — {cond}"
    elif state == "끝남":
        v = f"끝남 {sha}"
    elif state == "안 함":
        v = f"안 함 {addr}"
    else:
        raise ValueError(f"모르는 판 상태: {state!r}")
    if "\n" in v or "\r" in v or parse_status(v)["state"] != state:
        raise ValueError(f"상태 줄로 못 읽는 값: {v!r}")
    return v


def _eol(line):
    return "\r" if line.endswith("\r") else ""


def _put(lines, b, value):
    """블록 b 의 상태 줄을 value 로 바꾸거나(None 이면 지우거나) 넣는다 — lines 를 제자리에서 고친다."""
    i = b["status_i"]
    if value is None:
        if i is not None:
            del lines[i]
        return
    if i is not None:
        lines[i] = f"상태: {value}{_eol(lines[i])}"
        return
    at = b["size_i"] if b["size_i"] is not None else b["head"]
    lines.insert(at + 1, f"상태: {value}{_eol(lines[at])}")


def set_status(body: str, k: int, value: str | None) -> str:
    """판 k 블록의 상태 줄 한 줄만 바꾼 본문. None 이면 상태 줄을 지운다.
    상태 줄이 없으면 `크기:` 줄 바로 뒤(없으면 머리 바로 뒤)에 넣는다. 그 밖의 글자는 바이트 그대로.
    장부가 없으면 ValueError, 판 k 가 없으면 KeyError."""
    if value is not None and ("\n" in value or "\r" in value):
        raise ValueError("상태 줄 값은 한 줄이다")
    loc = _locate(body)
    if loc is None:
        raise ValueError("판 장부가 없다")
    lines, blocks = loc
    b = next((x for x in blocks if x["k"] == k), None)
    if b is None:
        raise KeyError(k)
    _put(lines, b, value)
    return "\n".join(lines)


def carry_status(old_body: str, new_text: str) -> tuple[str, int]:
    """새 장부 글(구획 안쪽, 표지 없음)에서 상태 줄이 없는 판 k 에 옛 본문 장부의 같은 k 상태 줄을 옮긴
    (글, 옮긴 수). 새 글에 상태 줄이 있으면 새 글이 이긴다. 옛 장부에만 있는 판은 버린다."""
    old = {}
    for p in parse_ledger(old_body) or []:
        if p.state and p.k not in old:
            old[p.k] = p.raw
    lines = (new_text or "").split("\n")
    blocks = _blocks(lines, _fenced(lines), 0, len(lines))
    moved = 0
    for b in reversed(blocks):              # 아래부터 넣어야 위 블록의 줄 번호가 안 밀린다
        if b["status_i"] is None and b["k"] in old:
            _put(lines, b, old[b["k"]])
            moved += 1
    return "\n".join(lines), moved


def unfinished(pans: list[Pan]) -> list[Pan]:
    """state 가 끝남·안 함이 아닌 판(못 읽는 상태 줄도 안 끝난 판이다)."""
    return [p for p in pans if p.state not in _DONE_STATES]


def all_waiting(pans: list[Pan]) -> list[Pan]:
    """안 끝난 판이 모두 기다림이면 그 판들, 아니면 [] — 비지 않으면 장부가 예약이다(`reserve`)."""
    left = unfinished(pans)
    return left if all(p.state == "기다림" for p in left) else []


def current(pans: list[Pan]) -> Pan | None:
    """진행 판, 없으면 state 가 "" 인 첫 판."""
    return (next((p for p in pans if p.state == "진행"), None)
            or next((p for p in pans if p.state == ""), None))


def wait_due(pans: list[Pan], now: str) -> list[Pan]:
    """때가 된 기다림 판 — `now` 는 `tracker._now()` 꼴. 날짜만 받으면(옛 부름) 그날 안의 것 모두."""
    cut = now[:16] if len(now) >= 16 else f"{now[:10]}T23:59"
    return [p for p in pans if p.state == "기다림" and resvtime.stamp(p.date, p.hm) <= cut]


def describe(p: Pan) -> str:
    if p.state == "":
        return "손대지 않음"
    if p.state == "?":
        return f"못 읽는 상태 줄: {p.raw}"
    return format_status(p.state, date=p.date, cond=p.cond, sha=p.sha, addr=p.addr, hm=p.hm)


def prompt_block(body: str, iid: int) -> str:
    """발사문에 넣을 판 장부 절. 장부가 없으면 ""."""
    pans = parse_ledger(body)
    if not pans:
        return ""
    out = ["## 판 장부 — 이 이슈는 트랙 하나다"]
    for p in pans:
        name = f" 「{p.title}」" if p.title else ""
        out.append(f"- 판 {p.k}/{p.n}{name} — {describe(p)}")
    cur = current(pans)
    if cur is not None:
        out.append(f"지금 할 판: 판 {cur.k}.")
    elif not unfinished(pans):
        out.append("지금 할 판: 없음 — 결과 리포트를 쓰고 닫는다.")
    else:
        out.append("지금 할 판: 없음 — 남은 판은 기다림이거나 못 읽는 상태 줄이다.")
    out += [
        f"- 판을 시작하면 `{{wd_bin}}/issue-pan {iid} <판> 진행` 을 적는다.",
        f"- 판을 끝내는 머지는 `{{wd_bin}}/merge-request {iid} <브랜치> --green \"…\" --pan <판>` 으로 올린다. "
        "착지하면 관제소가 그 판에 끝남을 적는다. 설계서·계획서·중간 저장 머지엔 `--pan` 을 달지 않는다.",
        f"- 판 머지를 올렸으면 `{{wd_bin}}/issue-followup {iid} \"<다음 회차 제목>\" --body-file <인계문> --wait-merge` "
        "로 넘기고 멈춘다 — 같은 이슈에 이어지고 착지하면 관제소가 다음 회차를 띄운다.",
        f"- 세션이 기다릴 수 없는 조건이 남았으면 `{{wd_bin}}/issue-followup {iid} \"<제목>\" --wait-until <날짜[THH:MM]> "
        "--cond \"<조건>\" --pan <판>` 으로 넘긴다 — 그때 관제소가 같은 이슈를 다시 띄운다. 계정 여유가 돌아올 때까지면 `--wait-room` 이다. 날짜로 말할 수 없는 "
        "조건이면 다시 잴 날짜(기본 28일 뒤)를 단다. " + WAIT_GUIDE + ".",
        f"- 모든 판이 끝남·안 함이면 결과 리포트를 쓰고 `{{wd_bin}}/issue-close {iid} --end 완료 …` 로 닫는다.",
        "- 판을 새 이슈로 나누지 않는다. 일하다 찾은 다른 일은 아래 「판 밖 발견」대로 따로 등록·발사할 수 있다.",
        f"  이 이슈로 머지할 수 없는 저장소(팀 레포 등)라 판을 나눠야만 하면 먼저 `{SPLIT_TAG} 판 <판>` 결정을 묻고, "
        f"사람이 「{SPLIT_YES}」로 답한 뒤 만든 이슈를 `{{wd_bin}}/issue-log {iid} \"{SPLIT_DONE_TAG} {iid}.<순번> → "
        f"#<나눈 이슈>\"` 로 남긴다 — 그 이슈가 착지하면 `issue-pan {iid} <판> 끝남 <그 착지 sha>` 를 받는다.",
    ]
    return "\n".join(out) + "\n"


# ── conn 층 — 근거 대조와 상태 바꾸기(Task 2) ─────────────────────────────

HUMAN_BY = ("user", "user-via-session")      # 사람이 한 답의 `answered_by`(requirement.PERSON_ANSWERED_BY 와 같다)
GRAMMAR = ("진행 | 기다림 YYYY-MM-DD[ HH:MM] — 조건 | 끝남 <sha> | 안 함 <이슈>.<순번> | 없음"
           " — 끝남의 sha 는 이 이슈의 착지 머지 sha, 또는 그 머지에 실려 처음 들어간 설계서·계획서 판의 커밋 sha,"
           f" 또는 {SPLIT_TAG} 결정으로 나눈 이슈의 착지 머지 sha")
NONE_VALUE = "없음"
# 「[판 안 함] 판 2, 3 …」·「판 2·3」 — 태그 바로 뒤 판 번호 묶음만 읽는다(보기 글의 「판 3 이 남는다」는 안 센다).
# 번호는 뒤에 구분자·공백·끝이 올 때만 센다 — 「판 3, 12월 점검」의 12 는 낱말에 붙어 판 번호가 아니다.
_SEP = r"(?:[,·、/]|및|와|과)"
_PAN_NO = rf"\d+(?=\s|$|{_SEP})"
_SKIP_PANS_RE = re.compile(rf"\s*판\s*({_PAN_NO}(?:\s*{_SEP}\s*(?:판\s*)?{_PAN_NO})*)")


def _numbers(conn, iid: int) -> tuple[int, int | None]:
    """(지금 번호, 팀으로 올리기 전 개인 번호 또는 None) — `iid` 는 어느 쪽 번호여도 된다(이슈 #20733).

    올리기는 머지 요청 행과 처음 만든 때를 옛 번호에 남기므로, 판의 근거를 찾는 자리는 두 번호를 한 이슈로 본다."""
    import teamrange          # 함수 안 — merge_queue._stale_prefix_refusal 과 같다
    if not teamrange.joined(conn):          # 합류 안 한 콘솔은 팀 모듈을 싣지 않는다
        return iid, None
    import teampromote
    now = teampromote.promoted_to(conn, iid) or iid
    return now, teampromote.promoted_from(conn, now)


def _landed_rows(conn, iid: int) -> list[tuple[str, str]]:
    """이 이슈의 merged 머지 요청마다 (머지 커밋 sha, 저장소 키), 최근 것부터. sha 는 `detail` 첫 토큰이다
    (`links.merge_sha_of` 와 같은 규약). sha 꼴이 아닌 첫 토큰(옛 행의 사유 글)은 뺀다.
    팀으로 올린 이슈면 옛 번호의 행도 이 이슈의 것이다(`_numbers`)."""
    out = []
    rows = [r for n in _numbers(conn, iid) if n is not None for r in tracker.merge_reqs_for(conn, n)]
    for r in sorted(rows, key=lambda r: r["id"], reverse=True):
        if r.get("state") != "merged":
            continue
        first = (r.get("detail") or "").partition(" ")[0]
        if gitlog.SHA_RE.fullmatch(first):
            out.append((first, r.get("repo") or ""))
    return out


def landed_shas(conn, iid: int) -> list[str]:
    """이 이슈의 착지 머지 sha, 최근 것부터(`_landed_rows` 의 sha 만)."""
    return [sha for sha, _repo in _landed_rows(conn, iid)]


CARRY_GIT_TIMEOUT_SEC = 10     # 닫기 길목에서 도는 git 한 번의 상한 — 조상 판정은 0.1초 안팎이다


def carried_by(conn, iid: int, sha: str) -> str:
    """`sha` 커밋이 이 이슈의 착지 머지 M 에 실려 develop 에 처음 들어갔으면 M, 아니면 "" (이슈 #1846, 결정 1520.10).

    판 규칙이 설계서·계획서 머지에 `--pan` 을 달지 않게 해서, 설계 판의 커밋은 다음 판 머지에 실려 처음 착지한다.
    「실려 처음 들어갔다」는 M 의 조상이고 M 의 첫 부모(머지 직전 기준 브랜치)의 조상이 아니라는 뜻이다 — 이미
    기준 브랜치에 있던 남의 커밋은 M 의 조상이어도 받지 않는다. 저장소를 못 찾거나 git 이 실패하면 ""(닫힌 쪽)."""
    sha = (sha or "").strip()
    if len(sha) < 7 or not gitlog.SHA_RE.fullmatch(sha):
        return ""
    for m, repo in _landed_rows(conn, iid):
        spec = config.merge_repo(repo)
        path = (spec or {}).get("path") or ""
        if not path or not os.path.isdir(path):
            continue
        try:
            rc, full, _e = gitlog._run(path, "rev-parse", "--verify", "--quiet", f"{sha}^{{commit}}",
                                       timeout=CARRY_GIT_TIMEOUT_SEC)
            if rc != 0:
                continue
            rc_in, _o, _e = gitlog._run(path, "merge-base", "--is-ancestor", full.strip(), m,
                                        timeout=CARRY_GIT_TIMEOUT_SEC)
            if rc_in != 0:
                continue
            rc_base, _o, _e = gitlog._run(path, "merge-base", "--is-ancestor", full.strip(), f"{m}^1",
                                          timeout=CARRY_GIT_TIMEOUT_SEC)
        except gitlog.GitError:
            continue
        if rc_base == 1:          # 첫 부모의 조상이 아니다(0 은 이미 있던 커밋, 그 밖은 못 쟀다)
            return m
    return ""


def sha_matches(a: str, b: str) -> bool:
    """둘 다 7자 이상이고 짧은 쪽이 긴 쪽의 앞자리다."""
    a, b = (a or "").strip(), (b or "").strip()
    if len(a) < 7 or len(b) < 7:
        return False
    short, long_ = (a, b) if len(a) <= len(b) else (b, a)
    return long_.startswith(short)


def check_done(conn, iid: int, pans: list[Pan], k: int, sha: str) -> str:
    """끝남 <sha> 의 근거 — 셋 가운데 하나가 서고, 다른 판의 끝남이 같은 sha 가 아니어야 한다.

    1. 이 이슈의 착지 sha 가운데 맞는 것이 있다.
    2. 그 착지 머지에 실려 처음 들어간 커밋이다(`carried_by` — 설계서·계획서 판). 착지 머지 sha 를 두 번 쓰는 길이
       아니다 — 판 끝남에 적히는 것은 그 판 자신의 커밋이다.
    3. 사람이 허락해 판 k 를 나눈 이슈의 착지 sha 다(`split_carrier` — 이슈 #20134)."""
    if (not any(sha_matches(sha, s) for s in landed_shas(conn, iid)) and not carried_by(conn, iid, sha)
            and not split_carrier(conn, iid, k, sha)):
        return (f"이 이슈(#{iid})의 착지한 머지 가운데 {sha} 가 없고 그 머지에 실려 들어간 커밋도 아니다 — "
                "끝남은 그 판의 머지가 착지한 뒤에 적는다")
    for p in pans:
        if p.k != k and p.state == "끝남" and sha_matches(p.sha, sha):
            return f"{sha} 는 판 {p.k} 의 끝남에 이미 있다 — 머지 하나가 두 판을 끝내지 않는다"
    return ""


def _tag_pans(text: str, tag: str) -> set[int]:
    """`tag` 바로 뒤 「판 2, 3」·「판 2·3」 의 판 번호들. 태그가 없으면 빈 집합."""
    at = (text or "").find(tag)
    if at < 0:
        return set()
    m = _SKIP_PANS_RE.match(text, at + len(tag))
    return {int(x) for x in re.findall(r"\d+", m.group(1))} if m else set()


def skip_pans(text: str) -> set[int]:
    """`SKIP_TAG` 바로 뒤 「판 2, 3」·「판 2·3」 의 판 번호들. 태그가 없으면 빈 집합."""
    return _tag_pans(text, SKIP_TAG)


def split_pans(text: str) -> set[int]:
    """`SPLIT_TAG` 바로 뒤 판 번호들(`skip_pans` 와 같은 읽기)."""
    return _tag_pans(text, SPLIT_TAG)


def _chosen(row) -> str:
    """고른 보기 글 — `answer_opt` 가 보기 범위 안이면 그 보기, 아니면 `answer` 글."""
    opts = tracker.decision_options(row)
    opt = row["answer_opt"]
    if opt and 1 <= opt <= len(opts):
        return opts[opt - 1]
    return row["answer"] or ""


def _pan_decision(conn, iid: int, k: int, addr: str, tag: str, yes: str, what: str):
    """(결정 행, 사유) — 이 이슈의 `tag` 결정이 판 k 를 담고 사람이 `yes` 로 답했으면 사유 "".
    `what` 은 거절문의 「판 안 함은 …」 자리 말이다."""
    m = re.fullmatch(r"([0-9]+)\.([0-9]+)", (addr or "").strip())
    if m is None:
        return None, f"결정 주소를 못 읽었다: {addr!r} — <이슈>.<순번> 꼴이다"
    if int(m.group(1)) != iid:
        return None, f"결정 {addr} 은 이 이슈(#{iid})의 결정이 아니다 — {what}은 이 이슈에서 묻는다"
    row = tracker.decision_by_addr(conn, iid, int(m.group(2)))
    if row is None:
        return None, f"결정 {addr} 이 없다"
    text = f"{row['title'] or ''} {row['body'] or ''}"
    if tag not in text:
        return row, f"결정 {addr} 은 「{tag}」 결정이 아니다 — 제목 머리에 {tag} 를 단 결정으로 묻는다"
    if k not in _tag_pans(text, tag):
        return row, f"결정 {addr} 은 판 {k} 을 묻지 않았다"
    if row["state"] != "answered":
        return row, f"결정 {addr} 에 아직 답이 없다 — 사람이 「{yes}」로 답한 뒤에 적는다"
    if row["answered_by"] not in HUMAN_BY:
        return row, f"결정 {addr} 은 사람이 답하지 않았다({row['answered_by']}) — {what}은 사람이 정한다"
    head = re.split(r" — |\(", _chosen(row), maxsplit=1)[0].strip()
    if head != yes:
        return row, f"결정 {addr} 의 답이 「{yes}」가 아니다({head})"
    return row, ""


def check_skip(conn, iid: int, k: int, addr: str) -> str:
    """안 함 <이슈>.<순번> 의 근거 — 이 이슈의 「판 안 함」 결정이 판 k 를 담고, 사람이 「안 한다」로 답했어야 한다."""
    return _pan_decision(conn, iid, k, addr, SKIP_TAG, SKIP_YES, "판 안 함")[1]


# 「[판 나눔 처리] 20059.6 → #2456」 — 줄 머리의 처리 줄만 읽는다(인용한 글 속 같은 글자는 안 센다).
_SPLIT_DONE_RE = re.compile(rf"^\s*{re.escape(SPLIT_DONE_TAG)}\s*([0-9]+\.[0-9]+)\s*(?:→|->)\s*#?([0-9]+)\b")


def split_links(conn, iid: int) -> list[tuple[str, int]]:
    """이 이슈 로그의 처리 줄마다 (결정 주소, 나눈 이슈 번호), 오래된 것부터. 근거 대조는 하지 않는다."""
    out = []
    for r in reversed(tracker.logs(conn, iid)):
        m = _SPLIT_DONE_RE.match(r.get("text") or "")
        if m:
            out.append((m.group(1), int(m.group(2))))
    return out


def split_carrier(conn, iid: int, k: int, sha: str) -> int:
    """`sha` 가 판 k 를 나눠 받은 이슈의 착지 머지 sha 면 그 이슈 번호, 아니면 0 (이슈 #20134).

    근거는 둘이 함께 서야 한다 — ① 이 이슈의 「[판 나눔] 판 k」 결정에 사람이 「나눈다」로 답했다(`check_skip` 과 같은
    잣대) ② 이 이슈 로그에 그 결정 주소에서 나눈 이슈로 가는 처리 줄이 있고, 그 이슈는 이 이슈가 아니며 결정보다 뒤에
    만들어졌다(먼저 있던 아무 이슈를 끌어오지 못한다). 받는 sha 는 그 이슈 자신의 착지 머지 sha 뿐이다.
    팀으로 올린 이슈는 두 번호가 한 이슈다(`_numbers`) — 결정 주소도 어느 번호든 되고, 만든 때는 옛 번호의 것으로 잰다
    (새 행의 만든 때는 올린 때라, 그것으로 재면 먼저 있던 이슈가 올리기로 새것이 된다)."""
    if len((sha or "").strip()) < 7:
        return 0
    now, old = _numbers(conn, iid)
    for addr, other in split_links(conn, iid):
        other_now, other_old = _numbers(conn, other)
        if other_now == now:
            continue
        asked = old if old is not None and addr.startswith(f"{old}.") else iid
        row, why = _pan_decision(conn, asked, k, addr, SPLIT_TAG, SPLIT_YES, "판 나눔")
        if why:
            continue
        orow = tracker.get(conn, other_now if other_old is None else other_old)
        if orow is None or (orow["created"] or "")[:19] < (row["created"] or "")[:19]:
            continue
        if any(sha_matches(sha, s) for s in landed_shas(conn, other)):
            return other
    return 0


def _line(p: Pan) -> str:
    name = f" 「{p.title}」" if p.title else ""
    return f"- 판 {p.k}/{p.n}{name} — {describe(p)}"


def _end_row_resv(conn, iid: int, before: list[Pan], after: list[Pan], *, commit: bool = True) -> None:
    """장부가 바뀌어 뜻을 잃은 이슈 행 예약을 비운다(이슈 #20018). 장부가 예약이면 장부가 이기고, 남으면 장부 예약이 끝난 뒤 옛 날짜가
    되살아난다. 마지막 판이 끝났으면 닫을 차례라 그날 뜰 일이 없다. 이미 다 끝난 장부 위의 예약은 사람이 그 뒤에 잡은 것이라 둔다."""
    if all_waiting(after):
        tracker.resv_clear(conn, iid, commit=commit)
    elif unfinished(before) and not unfinished(after):
        gone = tracker.resv_clear(conn, iid, commit=commit)
        if gone:
            tracker.add_log(conn, iid, f"{LOG_TAG} 판이 모두 끝나 {gone[0][5:]} 예약을 걷었다", commit=commit)


def apply(conn, iid: int, k: int, value: str, *, commit: bool = True) -> tuple[int, str]:
    """판 k 의 상태 줄을 `value` 로 바꾼다(`없음` 이면 지운다). 근거가 없으면 409, 문법 밖이면 400 평문.
    바꾸면 이슈 로그에 `LOG_TAG` 한 줄. 같은 값이면 쓰지도 로그를 남기지도 않는다.
    장부가 예약이 됐거나 마지막 판이 끝났으면 이슈 행에 적은 예약은 비운다(`_end_row_resv`).
    `commit=False` 면 커밋하지 않는다 — 부르는 쪽(`resvact`)이 쓰기 잠금을 쥐고 다른 쓰기와 묶는다."""
    row = tracker.get(conn, iid)
    if row is None:
        return 404, f"없는 이슈다: #{iid}"
    body = row["body"] or ""
    pans = parse_ledger(body)
    if pans is None:
        # 명령은 둘째 줄이다 — 첫 줄에 설치 경로가 오면 응답 첫 줄(경로 골든의 표식)이 체크아웃마다 갈린다.
        return 409, (f"판 장부가 없다 — 아래 명령으로 먼저 등록하라\n"
                     f"{config.CLI_BIN}/issue-milestone {iid} --file <장부.md>")
    target = next((p for p in pans if p.k == k), None)
    if target is None:
        return 409, f"판 {k} 이 장부에 없다 — 있는 판: {', '.join(str(p.k) for p in pans)}"
    v = (value or "").strip()
    if v == NONE_VALUE:
        new = None
    else:
        st = parse_status(v)
        if st["state"] == "?":
            return 400, f"못 읽는 상태 값이다: {v!r}\n문법: {GRAMMAR}"
        if st["state"] == "진행":
            other = next((p for p in pans if p.k != k and p.state == "진행"), None)
            if other is not None:
                return 409, f"판 {other.k} 가 진행이다 — 그 판의 상태를 먼저 바꿔라"
        elif st["state"] == "기다림":
            now = tracker._now()
            if st["date"] < now[:10]:
                return 409, f"기다림 날짜 {st['date']} 가 오늘({now[:10]})보다 앞이다"
            new_at = resvtime.stamp(st["date"], st["hm"])
            old_at = resvtime.stamp(target.date, target.hm) if target.state == "기다림" else ""
            if new_at <= now[:16] and new_at != old_at:       # 그대로 두고 조건만 고치는 것은 지난 때여도 받는다
                return 409, (f"기다림 때 {resvtime.ledger_when(st['date'], st['hm'])} 이 지났다(지금 {now[11:16]}) — "
                             f"시각을 붙여 더 늦은 때로 건다(예 기다림 {st['date']} 23:00 — 조건)")
            when = resvtime.ledger_when(st["date"], st["hm"])
            if v != target.raw and pan_woken(conn, iid, k, when):     # 글자까지 같은 값은 바꾸는 것이 없어 지나간다
                return 400, woken_refusal(k, when)
        elif st["state"] == "끝남":
            why = check_done(conn, iid, pans, k, st["sha"])
            if why:
                return 409, why
        else:
            why = check_skip(conn, iid, k, st["addr"])
            if why:
                return 409, why
        new = format_status(st["state"], date=st["date"], cond=st["cond"], sha=st["sha"], addr=st["addr"], hm=st["hm"])
    new_body = set_status(body, k, new)
    after = parse_ledger(new_body)
    now = next(p for p in after if p.k == k)
    if new_body != body:
        if not tracker.update(conn, iid, body=new_body, commit=commit):
            return 500, f"본문을 바꾸지 못했다: #{iid}"
        tracker.add_log(conn, iid, f"{LOG_TAG} 판 {k}: {describe(target)} → {describe(now)}", commit=commit)
    _end_row_resv(conn, iid, pans, after, commit=commit)
    return 200, "\n".join([f"pan #{iid} 판 {k}: {describe(now)}"] + [_line(p) for p in after])


def handle_api(iid: int, k: str, value: str) -> tuple[int, str]:
    """POST /issues/<id>/pan?k=<판> — raw 본문이 상태 값(`bin/issue-pan`). conn 을 열고 `apply`."""
    k = (k or "").strip()
    if not k.isdecimal():
        return 400, f"판 번호가 없다 — ?k=<판> 을 준다(받은 값 {k!r})"
    try:
        conn = tracker.connect()
        try:
            return apply(conn, iid, int(k), value)
        finally:
            conn.close()
    except sqlite3.Error as e:
        return 500, f"저장하지 못했다: {e}"


# ── 예약 사건과 옛 기다림 보류 ─────────────────────────────────────────

# 예약이 섰다 — 남은 판이 모두 기다림이 됐거나(`issues._handoff_wait_until`) 사람이 잡았다(`resvact`). detail 은 `<판>:<날짜>`, 장부 없는
# 예약은 `0:<날짜>` 다. 이슈 상태는 쓰지 않는다(이슈 #20018).
# 아래 옛 이름을 다시 쓰지 마라 — 사람 보류 위에 세션이 예약을 걸면 그 보류가 우리 것으로 읽혀 그날 풀린다.
RESV_ON_EV = "resv_on"
# 판 기다림 때문에 이슈를 보류로 내렸다·풀었다(이슈 #1779 D3). 내림은 더 쓰지 않는다 — 옛 기록으로 남은 보류를 가르는 데만 읽는다.
# 풀림은 `batch.wake_waiting_pans` 가 그 옛 보류를 풀며 남긴다.
WAIT_BLOCK_EV, WAIT_UNBLOCK_EV = "pan_wait_block", "pan_wait_unblock"
# 보류의 주인을 가르는 사건 — 옛 기다림 보류, 결정 차단(`batch.hold_undecided_issues`), 상태가 보류로 들어가고 나온 것(`tracker.update`).
_HOLD_EVS = (WAIT_BLOCK_EV, WAIT_UNBLOCK_EV, "decision_block", "decision_unblock", tracker.HOLD_ON_EV, tracker.HOLD_OFF_EV)


def wait_hold_is_ours(conn, iid: int) -> bool:
    """이 이슈의 보류가 옛 코드가 판 기다림 때문에 세운 것인가 — 위 사건 가운데 가장 최근 것이 `pan_wait_block` 이다. 순서는 행
    번호로 잰다(시각은 초 단위라 같은 초를 못 가른다). 옛 보류는 그 뒤에 `hold_on` 이 없다 — 사람이 열었다 다시 세웠으면 있어
    사람 것이다. 사건이 없는 보류도 사람이 세운 것이라 False — 날짜 깨우기가 그 보류를 풀지 않는다."""
    last = conn.execute(
        f"SELECT kind FROM session_event WHERE issue_id=? AND kind IN ({','.join('?' * len(_HOLD_EVS))})"
        " ORDER BY id DESC LIMIT 1", (iid, *_HOLD_EVS)).fetchone()
    return last is not None and last[0] == WAIT_BLOCK_EV


# 날짜 깨우기(`batch.wake_waiting_pans`)의 로그 머리 — 판 3 의 매일 점검이 센다. 깨운 줄은 `[판 깨움] 판 k 날짜 — <outcome>`,
# 깨우다 예외가 난 줄은 `[판 깨움 실패] 판 k 날짜 — error: …` 다. 실패 머리는 깨운 머리로 시작하지 않는다 — 그래야
# 실패한 (판, 날짜)를 다음 실행이 다시 깨운다.
WAKE_TAG = "[판 깨움]"
WAKE_FAIL_TAG = "[판 깨움 실패]"


def wake_note(conn, iid: int, k: int, when: str) -> str | None:
    """이 이슈 로그의 마지막 `[판 깨움] 판 k <when>` 줄에서 그 머리 뒤 글(`launched`·`blocked: …` 따위). 깨운 적이 없으면 None.
    `when` 은 `Pan.when`(날짜만 또는 「날짜 HH:MM」) — 날짜만 열쇠는 시각 붙은 줄을 잡지 않는다(이슈 #20485 3-2)."""
    prefix = f"{WAKE_TAG} 판 {k} {when}"
    for (text,) in conn.execute("SELECT text FROM issue_log WHERE issue_id=? AND substr(text, 1, ?)=? ORDER BY id DESC",
                                (iid, len(prefix), prefix)):
        rest = text[len(prefix):]
        if rest[:1] == " " and rest[1:2].isdigit():      # 「판 k 날짜 HH:MM」 줄 — 날짜만 열쇠(08:00)의 줄이 아니다
            continue
        return rest.lstrip(" —")
    return None


def pan_woken(conn, iid: int, k: int, when: str) -> bool:
    """이 이슈 로그에 `[판 깨움] 판 k 날짜` 로 시작하는 줄이 있나 — 같은 (이슈, 판, 날짜)는 한 번만 깨운다. 날짜 깨우기가
    건너뛰는 잣대이자, 그 날짜로 다시 기다리기(`apply`·`issues._handoff_wait_until`)를 거절하는 잣대다 — 둘이 갈리면 깨운 날짜로
    다시 건 기다림이 영영 안 깬다."""
    return wake_note(conn, iid, k, when) is not None


def woken_refusal(k: int, when: str) -> str:
    return f"그 날짜는 이미 깨웠다(판 {k} {when}) — 더 늦은 날짜로 다시 기다려라"


# ── 착지 때 끝남 쓰기(Task 5) ─────────────────────────────────────────

def row_pan(row) -> int:
    """머지 요청 행의 판 번호(`merge_request.pan`). 칸이 없거나 비거나 못 읽으면 0.
    `sqlite3.Row` 는 `.get` 이 없고 없는 칸에 IndexError 를 낸다 — dict 행(KeyError)과 같이 받는다."""
    try:
        v = row["pan"]
    except (KeyError, IndexError, TypeError):
        return 0
    try:
        return max(int(v or 0), 0)
    except (TypeError, ValueError):
        return 0


def mark_landed(conn, mr_row, sha: str) -> str:
    """판 번호를 단 머지가 착지했다 — 그 판의 상태 줄을 `끝남 <sha>` 로 바꾸고 남긴 로그 줄을 돌려준다.
    판 번호가 없으면 "". 근거 대조는 하지 않는다(착지한 sha 그 자체가 근거다). 이미 다른 sha 로 끝남이면 새 sha 로
    바꾼다(고침 머지). 장부나 판이 없으면 쓰지 않고 「끝남을 못 씀」 줄을 남긴다. 같은 값이면 쓰지도 남기지도 않는다."""
    k = row_pan(mr_row)
    if k == 0:
        return ""
    iid = mr_row["issue_id"]
    sha = (sha or "").strip()

    def _cannot(why):
        line = f"{LOG_TAG} 판 {k} 끝남을 못 씀 — {why} (머지 {sha})"
        tracker.add_log(conn, iid, line)
        return line

    row = tracker.get(conn, iid)
    if row is None:
        return ""
    body = row["body"] or ""
    pans = parse_ledger(body)
    if pans is None:
        return _cannot("판 장부가 없다")
    target = next((p for p in pans if p.k == k), None)
    if target is None:
        return _cannot(f"판 {k} 이 장부에 없다")
    try:
        value = format_status("끝남", sha=sha)
    except ValueError:
        return _cannot(f"착지 sha 를 상태 줄로 못 쓴다: {sha!r}")
    new_body = set_status(body, k, value)
    if new_body == body:
        return ""
    if not tracker.update(conn, iid, body=new_body):
        return _cannot("본문을 바꾸지 못했다")
    after = parse_ledger(new_body)
    now = next(p for p in after if p.k == k)
    line = f"{LOG_TAG} 판 {k}: {describe(target)} → {describe(now)} (큐 {mr_row['id']} 착지)"
    tracker.add_log(conn, iid, line)
    _end_row_resv(conn, iid, pans, after)
    return line


# ── 닫기 문지기(Task 4) ───────────────────────────────────────────────

# 거절문이 `bin/issue-close` 의 출력 상한(MAX_ERR_CHARS)을 넘으면 맨 아래 명령부터 잘린다 —
# 목록은 앞 몇 판만, 제목·사유·sha 는 앞자락만 싣는다(#1609 `DECISION_HEADS_MAX` 와 같은 이유).
_GATE_LIST_MAX = 6
_GATE_TITLE_MAX = 20       # 닫기 거절문이 issue-close 상한(2000자) 안에 들게 40→28(이슈 #20348)→20(#20517: #20485 가 3번 줄에 시각·--wait-room 을 더해 최악 2024자)
_GATE_STATE_MAX = 90       # 남은 판의 상태(describe) 한 마디
_GATE_CLAIM_MAX = 30       # 근거가 안 선 끝남·안 함의 상태 줄 값
_GATE_WHY_MAX = 90         # 그 사유 — 가운데를 잘라 끝의 다음 할 일(「… 뒤에 적는다」)을 남긴다
_GATE_SHAS = 5


def _clip(text: str, n: int, *, keep_tail: bool = False) -> str:
    """n 자로 자른다. keep_tail 이면 가운데를 잘라 앞자락과 끝자락을 둘 다 남긴다."""
    t = (text or "").replace("\n", " ").replace("\r", " ")
    if len(t) <= n:
        return t
    if not keep_tail:
        return t[:n] + "…"
    head = n // 3
    return t[:head] + "…" + t[-(n - head):]


def close_gate(conn, iid: int, bin_: str) -> str:
    """세션 닫기 길(`issue-close`)의 판 장부 문지기 — 통과면 "", 아니면 409 거절문(이슈 #1779).

    판마다 끝남이면 `check_done`, 안 함이면 `check_skip` 이 근거를 대고, 그 밖(없음·진행·기다림·「?」)은
    남은 판이다 — 상태 줄 글자만으로는 통과하지 못한다. 장부가 없으면 "". 상태 줄이 하나도 없고 쪼개기 자식
    (출처 `child`·`#<iid> 쪼갬`)이 있는 옛 펼친 구획(#1016 사슬)은 자식이 판을 맡으니 "". 요청 이슈(`tracker.is_ask`)는 본문이 팀원 글이라 "". 종료 유형(완료·절단·인계)을 가리지 않고 탈출구
    플래그도 없다(#1609 꼴). 3번 줄은 회차를 넘기는 두 길(같은 이슈 `--wait-merge`, 날짜 기다림 `--wait-until … --cond … --pan …`)이다."""
    row = tracker.get(conn, iid)
    if row is None:
        return ""
    pans = parse_ledger(row["body"] or "")
    if not pans:
        return ""
    # 요청 이슈(사본 행 `team_ask` 가 있는 이슈)의 본문은 팀원 글이다 — 그 속의 이정표 구획은 우리 판 장부가 아니다(F-1·F-9·R2-1).
    if tracker.is_ask(conn, iid):
        return ""
    # 쪼개기(`issues._spawn_child`)가 찍는 출처만 본다 — 인계 후속(`issue-followup`)·`issue-new --parent`
    # 자식은 판을 맡지 않았으니 건드리지 않은 장부를 풀어 주지 않는다.
    if all(p.state == "" for p in pans) and conn.execute(
            "SELECT 1 FROM issue_task WHERE parent_id=? AND src_kind='child' AND src_detail=? LIMIT 1",
            (iid, f"#{iid} 쪼갬")).fetchone():
        return ""
    problems = []
    for p in pans:
        if p.state == "끝남":
            why = check_done(conn, iid, pans, p.k, p.sha)
        elif p.state == "안 함":
            why = check_skip(conn, iid, p.k, p.addr)
        else:
            why = describe(p)
        if why:
            if p.state in _DONE_STATES:          # 적힌 값과 근거가 안 선 까닭을 따로 자른다
                detail = f"{_clip(describe(p), _GATE_CLAIM_MAX)} — {_clip(why, _GATE_WHY_MAX, keep_tail=True)}"
            else:
                detail = _clip(why, _GATE_STATE_MAX)
            problems.append((p, detail))
    if not problems:
        return ""
    heads = []
    for p, detail in problems[:_GATE_LIST_MAX]:
        name = f" 「{_clip(p.title, _GATE_TITLE_MAX)}」" if p.title else ""
        heads.append(f"  - 판 {p.k}/{p.n}{name} — {detail}")
    if len(problems) > _GATE_LIST_MAX:
        heads.append(f"  - (외 {len(problems) - _GATE_LIST_MAX}개 — 이슈 본문의 판 장부 참조)")
    landed = ", ".join(s[:10] for s in landed_shas(conn, iid)[:_GATE_SHAS]) or "없음"   # 10자면 끝남에 적기 넉넉하다
    return "\n".join([
        f"판 장부에 닫히지 않은 판이 {len(problems)}개 있다 — #{iid} 를 닫지 않았다.",
        *heads,
        "판마다 하나를 골라라.",
        f"  1. 판을 끝냈는데 상태 줄이 비었으면 착지한 머지 sha 를 적는다: {bin_}/issue-pan {iid} <판> 끝남 <sha>"
        f"   (이 이슈의 착지 머지: {landed})",
        # 둘째 길(#1846)과 셋째 길(#20134)을 한 줄에 싣는다 — 줄을 늘리면 최악 거절문이 issue-close 상한을 넘는다.
        f"     설계서·계획서 판은 다음 판 머지에 실린 그 판의 커밋, 나눈 판은 {SPLIT_TAG} 결정으로 나눈 이슈의 착지 sha 도 받는다.",
        f"  2. 사용자가 안 하기로 했으면 그 결정 주소를 적는다: {bin_}/issue-pan {iid} <판> 안 함 {iid}.<순번>",
        f"     결정이 아직 없으면 먼저 묻는다: {bin_}/issue-log {iid} '[결정 필요] {SKIP_TAG} 판 <번호> <제목> — "
        f"<왜 안 하려 하나> — 1) {SKIP_YES} — 판을 장부에서 닫는다 2) {SKIP_NO} — 판이 남고 다음 회차가 잇는다 · "
        "기본값(답 없으면): 없음 — 기다린다'   (권하는 보기 끝에 (권장, <이유>) 를 단다)",
        f"  3. 아직 남았으면 닫지 마라 — 판 머지를 올렸으면 {bin_}/issue-followup {iid} \"<제목>\" --wait-merge, "
        "조건이 남았으면 --wait-until <날짜[THH:MM]> --cond \"<조건>\" --pan <판>(" + WAIT_GUIDE_SHORT + ", 계정 여유가 돌아올 때까지면 --wait-room).",
        "그리고 같은 명령으로 다시 닫아라.",
    ])
