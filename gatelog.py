"""머지 게이트 출력 보존(spec 4-1) — `~/.watchdog/merge-gate/<req_id>.log`.

`merge_worker.run_gate` 는 게이트 stdout+stderr 를 `gate_verdict` 로 한 줄로 접고 원본을
버렸다 — 20분짜리 빌드가 red 여도 **왜** 인지를 화면에서 못 읽었다. 여기는 파일만 다룬다:
판정 로직(`gate_verdict`)은 건드리지 않고 쓰기만 더한다. 뷰어는 `/merge/<id>/log`.

보관: nightly 의 "무기한·정리 주체 없음"(정리 로직 0건 실측) 을 안 따른다 — 머지 요청은
18일간 243건(≈13.5건/일)이라 무기한이면 연 5천 장이 한 디렉터리에 쌓인다. **쓸 때** 최신
`KEEP` 장만 남긴다(id 큰 순 — 등록 순 단조 증가라 mtime 보다 흔들릴 자리가 없다). 장당
상한은 없다: 꼬리가 실패 이유다. 지우는 사람은 없다 — 쓰는 쪽이 정리 주체다.

집이 작업자인 저장소의 것은 그 PC 에 쓰이고 거울(`mirror/<PC>/merge-gate/`)로 온다(이슈 #20676). 앞에서부터 그대로라 바이트 자리가 같다.
쓰기는 늘 이 PC 의 자리이고, 읽기(`path`)는 가장 새것이다. 요청의 상태는 DB 문으로 바로 오고 로그는 feeder 를 거쳐 나중에 온다. 그래서 집은
행의 `gate_log` 에 제 이름과 끝 글의 지문(`mark`)을 적고, 읽는 쪽은 그 글이 다 오거나 못 올 까닭이 설 때 끝으로 친다(`standing`).
"""
import contextlib
import hashlib
import os
import stat
import time

import mirror
import wdhome

# 환경 `WATCHDOG_GATE_LOG_DIR` 이 앞선다 — 사본 콘솔이 프로세스 안에서 바꾼 자리를 짓기 프로세스가 이 환경으로 받는다
# (`console.prebuild_manager`, 이슈 #20120).
DIR = os.environ.get("WATCHDOG_GATE_LOG_DIR") or wdhome.path("merge-gate")
KEEP = 500
KIND = "merge-gate"             # 거울의 갈래
SEND = 100                      # 작업자가 올리는 가장 최근에 바뀐 것의 수(`feeder._look_gate`)
CANT = "!"                      # `gate_log` 의 지문 자리 — 집이 끝 글을 못 썼다
WAIT_SEC = 60                   # 끝난 요청의 로그를 「오는 중」으로 치는 시간
_lost = {}                      # PC → 마지막으로 안 닿는다고 본 때 — 막 돌아온 PC 의 로그는 산 목록보다 늦게 온다
ABSENT = "게이트 로그가 없다 — 이 기능 전의 요청이거나 정리로 지워졌다"


def _own(req_id):
    return os.path.join(DIR, f"{int(req_id)}.log")


def mark(pc, text=None, wrote=True):
    """행의 `gate_log` 에 적을 글 — 로그가 있는 작업자의 이름, 끝 글을 썼으면 그 지문까지, 못 썼으면 `CANT`. 길이로는 못 가른다: 도는 동안의
    글은 같은 줄을 온 차례로 섞은 것이다."""
    if text is None:
        return pc
    return f"{pc} {hashlib.sha256(text.encode('utf-8', 'replace')).hexdigest()[:16] if wrote else CANT}"


def _ga(pc):
    import repo_state           # 함수 안 — 화면만 쓴다
    return repo_state.josa(pc, "이", "가")


def blocked(mark):
    """작업자의 로그가 여기 올 수 없는 까닭, 없으면 빈 글 — 집이 끝 글을 못 썼거나 이 PC 에 받을 자리가 없다. `mark` 는 행의 `gate_log` 다."""
    pc, _, want = mark.partition(" ")
    if not pc:
        return ""
    return f"{_ga(pc)} 게이트 로그를 못 썼다" if want == CANT else mirror.gate_full()


def _coming(req_id, pc):
    """작업자 `pc` 의 로그가 여기 없지만 아직 올 수 있나. 뒤 번호가 올리는 수만큼 와 있으면 안 온다."""
    top = os.path.join(mirror.root(), pc, KIND)
    try:
        names = os.listdir(top)
    except OSError:
        return True
    return f"{int(req_id)}.log" not in names and sum(n[:-4].isdecimal() and int(n[:-4]) > int(req_id) for n in names) < SEND


def waiting(req_id, mark):
    """로그가 하나도 없는데 말할 것이 남았으면(아직 올 수 있거나 못 온 까닭이 있다) 그것이 있을 PC, 아니면 빈 글."""
    pc, _, want = mark.partition(" ")
    return pc if pc and not exists(req_id) and (want == CANT or _coming(req_id, pc)) else ""


def linked(row):
    """행에 로그 링크를 걸까 — 로그가 있거나, 게이트 화면이 올 것이나 못 온 까닭을 말한다."""
    return exists(row["id"]) or bool(waiting(row["id"], row.get("gate_log") or ""))


def absent(req_id, mark, age=None):
    """로그가 없을 때의 말 — 아직 안 온 것, 못 온 것, 지워진 것을 가른다. `age` 는 끝난 뒤의 초(안 끝났으면 None)다."""
    return standing(req_id, mark, age or 0)[1] if waiting(req_id, mark) else ABSENT


def _quiet_sec(pc, req_id):
    """거울의 그 로그에 마지막으로 손댄 뒤의 초 — 수정 시각은 원본의 것이라 ctime 으로 본다."""
    try:
        return time.time() - os.lstat(os.path.join(mirror.root(), pc, KIND, f"{int(req_id)}.log")).st_ctime
    except OSError:
        return float("inf")


def standing(req_id, mark, age):
    """끝난 요청의 로그 → `(더 안 기다리나, 덧붙일 말)`. 말이 없으면 다 왔거나 정리로 지워졌다. `age` 는 끝난 뒤의 초다. 다 왔다는 답 뒤에
    읽어야 그 글이다. 기다리는 것은 안 닿는 PC 와, 끝난 뒤(또는 다시 닿은 뒤, 그 로그를 마지막으로 받은 뒤) `WAIT_SEC` 안뿐이다 — 그 뒤에는 거울이
    그 PC 를 따라잡았다."""
    pc, _, want = mark.partition(" ")
    if not pc:
        return True, ""
    try:
        with open(os.path.join(mirror.root(), pc, KIND, f"{int(req_id)}.log"), "rb") as f:
            got = hashlib.sha256(f.read()).hexdigest()[:16]
    except OSError:
        got = None
    if got is not None and got == want:
        return True, ""
    what = "게이트 로그" if got is None else "로그의 끝부분"
    if want != CANT and got is None and not _coming(req_id, pc):
        return True, ""
    if why := blocked(mark):
        return True, f"{why} — {what}{'를' if got is None else '을'} 못 받았다"
    if mirror.live(pc).lost:
        _lost[pc] = time.monotonic()
        return False, f"{_ga(pc)} 닿지 않는다 — 다시 닿으면 {what}{'가' if got is None else '이'} 온다"
    if age is not None and (age <= WAIT_SEC or time.monotonic() - _lost.get(pc, -WAIT_SEC - 1) <= WAIT_SEC
                            or mirror.up_sec(pc) <= WAIT_SEC or _quiet_sec(pc, req_id) <= WAIT_SEC):
        return False, f"{what}{'가' if got is None else '이'} 아직 {pc} 에서 안 왔다"
    if want or got is None:
        return True, f"{what}{'가' if got is None else '이'} 안 왔다"
    return True, f"{pc} 의 워커가 로그의 끝을 못 적었다 — 뒤가 빠졌을 수 있다"


def _row_pc(req_id):
    """행의 `gate_log` 가 대는 PC(빈 글 = 이 PC 에서 돌았다). 행이 없거나 못 읽으면 None."""
    try:
        import tracker          # 함수 안 — 두 곳에 있을 때만 DB 를 연다
        with contextlib.closing(tracker.connect()) as conn:
            row = tracker.merge_req(conn, int(req_id))
    except Exception:  # noqa: BLE001 — 로그 고르기가 화면과 워커를 죽이지 않게
        return None
    return None if row is None else (row.get("gate_log") or "").partition(" ")[0]


def path(req_id):
    """읽을 자리. 이 PC 의 것과 작업자가 올린 것이 함께 있으면(집을 옮긴 저장소의 옛 번호가 다시 돌았다) 행의 PC 의 것, 없으면 이 PC 의 것,
    둘 다 없거나 행을 모르면 가장 새것이다. 하나도 없으면 이 PC 의 자리다."""
    own = _own(req_id)
    hits = []
    for pc in mirror._quiet(loop=False):
        p = os.path.join(mirror.root(), pc, KIND, os.path.basename(own))
        try:
            st = os.lstat(p)
        except OSError:
            continue
        if stat.S_ISREG(st.st_mode):
            hits.append((st.st_mtime_ns, p))
    if not hits:
        return own
    with contextlib.suppress(OSError):
        hits.append((os.stat(own).st_mtime_ns, own))
    if len(hits) > 1 and (pc := _row_pc(req_id)) is not None:
        found = [p for _, p in hits]
        for p in (os.path.join(mirror.root(), pc, KIND, os.path.basename(own)) if pc else own, own):
            if p in found:
                return p
    return max(hits)[1]


def write(req_id, text):
    """게이트 출력을 통째로 쓴다. 디렉터리는 없으면 만든다. 실패는 False — 로그를 못 쓴
    것이 머지 판정을 바꾸면 안 된다(호출부는 `ok` 를 그대로 쓴다)."""
    try:
        os.makedirs(DIR, exist_ok=True)
        with open(_own(req_id), "w", encoding="utf-8", errors="replace") as f:
            f.write(text)
        prune(protect=int(req_id))
        return True
    except OSError:
        return False


def read(req_id):
    """본문 또는 None(없음). 문자열 밖 바이트는 치환해 평문 그대로 낸다."""
    try:
        with open(path(req_id), encoding="utf-8", errors="replace") as f:
            return f.read()
    except OSError:
        return None


def exists(req_id):
    return os.path.isfile(path(req_id))


def prune(keep=None, protect=None, top=None):
    """`<정수>.log` 만 센다 — id 큰 순으로 `keep` 장을 남기고 지운다. 지운 수를 준다.
    사람이 둔 다른 파일은 안 건드린다. `protect` 는 KEEP 밖이어도 지우지 않는다 —
    옛 req_id 로 게이트가 재실행돼 방금 쓴 로그가 상위 KEEP 밖일 때 쓴다. `top` 은 다른 자리(작업자가 올린 것)다."""
    keep = KEEP if keep is None else keep
    top = top or DIR
    try:
        names = os.listdir(top)
    except OSError:
        return 0
    ids = sorted((int(n[:-4]) for n in names
                  if n.endswith(".log") and n[:-4].isdecimal()), reverse=True)
    gone = 0
    for rid in ids[keep:]:
        if rid == protect:
            continue
        try:
            os.remove(os.path.join(top, f"{rid}.log"))
            gone += 1
        except OSError:
            pass
    return gone


def open_live(req_id, head=""):
    """도는 게이트의 받은 줄을 덧붙일 파일을 연다(이슈 #1328 D5) → 바이너리 쓰기 손잡이 또는 None(못 열었다).

    `head`(원격 사유 머리 줄)를 먼저 쓰고 옛 내용은 지운다 — 같은 요청이 보류 뒤 다시 게이트를 돌면 지난 실행의
    로그가 섞이지 않는다. 끝나면 `write` 가 판정과 같은 글(stdout+stderr 이음)로 통째로 덮는다 — 그것이 정본이다.
    도는 동안 `/merge/<id>/log` 는 여기까지 받은 부분을 낸다."""
    try:
        os.makedirs(DIR, exist_ok=True)
        f = open(_own(req_id), "wb")
        if head:
            f.write(head.encode("utf-8", "replace"))
            f.flush()
        return f
    except OSError:
        return None
