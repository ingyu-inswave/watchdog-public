"""머지 게이트 출력 보존(spec 4-1) — `~/.watchdog/merge-gate/<req_id>.log`.

`merge_worker.run_gate` 는 게이트 stdout+stderr 를 `gate_verdict` 로 한 줄로 접고 원본을
버렸다 — 20분짜리 빌드가 red 여도 **왜** 인지를 화면에서 못 읽었다. 여기는 파일만 다룬다:
판정 로직(`gate_verdict`)은 건드리지 않고 쓰기만 더한다. 뷰어는 `/merge/<id>/log`.

보관: nightly 의 "무기한·정리 주체 없음"(정리 로직 0건 실측) 을 안 따른다 — 머지 요청은
18일간 243건(≈13.5건/일)이라 무기한이면 연 5천 장이 한 디렉터리에 쌓인다. **쓸 때** 최신
`KEEP` 장만 남긴다(id 큰 순 — 등록 순 단조 증가라 mtime 보다 흔들릴 자리가 없다). 장당
상한은 없다: 꼬리가 실패 이유다. 지우는 사람은 없다 — 쓰는 쪽이 정리 주체다.
"""
import os

# 환경 `WATCHDOG_GATE_LOG_DIR` 이 앞선다 — 사본 콘솔이 프로세스 안에서 바꾼 자리를 짓기 프로세스가 이 환경으로 받는다
# (`console.prebuild_manager`, 이슈 #20120).
DIR = os.environ.get("WATCHDOG_GATE_LOG_DIR") or os.path.expanduser("~/.watchdog/merge-gate")
KEEP = 500


def path(req_id):
    return os.path.join(DIR, f"{int(req_id)}.log")


def write(req_id, text):
    """게이트 출력을 통째로 쓴다. 디렉터리는 없으면 만든다. 실패는 False — 로그를 못 쓴
    것이 머지 판정을 바꾸면 안 된다(호출부는 `ok` 를 그대로 쓴다)."""
    try:
        os.makedirs(DIR, exist_ok=True)
        with open(path(req_id), "w", encoding="utf-8", errors="replace") as f:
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


def prune(keep=None, protect=None):
    """`<정수>.log` 만 센다 — id 큰 순으로 `keep` 장을 남기고 지운다. 지운 수를 준다.
    사람이 둔 다른 파일은 안 건드린다. `protect` 는 KEEP 밖이어도 지우지 않는다 —
    옛 req_id 로 게이트가 재실행돼 방금 쓴 로그가 상위 KEEP 밖일 때 쓴다."""
    keep = KEEP if keep is None else keep
    try:
        names = os.listdir(DIR)
    except OSError:
        return 0
    ids = sorted((int(n[:-4]) for n in names
                  if n.endswith(".log") and n[:-4].isdecimal()), reverse=True)
    gone = 0
    for rid in ids[keep:]:
        if rid == protect:
            continue
        try:
            os.remove(path(rid))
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
        f = open(path(req_id), "wb")
        if head:
            f.write(head.encode("utf-8", "replace"))
            f.flush()
        return f
    except OSError:
        return None
