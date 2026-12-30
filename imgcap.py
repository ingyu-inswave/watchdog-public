"""imgcap — 첨부 그림을 줄인 사본(이슈 #20568 판 3).

세션이 그림을 읽는 값은 파일 용량이 아니라 픽셀로 정해진다 — `(가로÷28 올림)×(세로÷28 올림)` 토큰이다. 그래서 첨부 그림을
세션에 건네는 자리(대화 글·결정 답·발사문의 첨부 절)가 한 장 상한(설정 `image.cap`, 공장값 1,500) 안으로 줄인 사본을 먼저 주고
원본 자리를 함께 알린다. 원본은 손대지 않는다.

사본은 `<첨부 폴더>/<이슈>/small/<첨부 번호>` 에 둔다(`issue_file.small_path`). 경로 끝이 첨부 번호라 번호를 경로에서 읽는
자리(`plainchat._FID_RE`·`talkmedia.sent_fid`)가 같이 읽는다. 백업은 이 폴더를 뺀다. 언제든 다시 만들 수 있다.

표준 라이브러리로는 그림을 못 줄여 `ffmpeg` 를 쓴다. 없는 기계, 못 읽는 그림, GIF·HEIC 는 사본 없이 원본을 준다 — 이 모듈은
어떤 실패도 올리지 않는다. 그림 형식은 앞 바이트로 정해 `ffmpeg` 에 못박는다(파일 이름이나 내용이 다른 해석기를 고르지 못한다)."""
import math
import os
import shutil
import struct
import subprocess
import sys
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor

import issue_file

PATCH = 28                  # 토큰 하나가 덮는 정사각형의 한 변(픽셀)
EDGE_MAX = 2576             # 모델이 받는 긴 변 — 넘는 그림은 어차피 여기까지 줄어 읽힌다
CONVERT_TIMEOUT_S = 20      # 한 장만 낼 때(`/file/<fid>/small`)
SWAP_BUDGET_S = 5           # 글 하나에 실은 그림 전부의 마감 — 못 마친 그림은 원본으로 간다. 마킹은 찍기 뒤에 이만큼 더 쓴다(중계 30초)
JPEG_HEAD_MAX = 8 << 20     # 이 안에 크기가 안 나오면 못 읽는 그림이다
MAX_PIXELS = 100_000_000    # 이보다 큰 그림은 풀지 않는다(메모리)
WORKERS = 4
_DEMUX = {"png": "png_pipe", "jpeg": "jpeg_pipe", "webp": "webp_pipe"}
# EXIF 방향 → 세우는 필터. 사본에는 EXIF 가 안 남으니 픽셀을 돌려 놓는다.
_UPRIGHT = {2: "hflip", 3: "hflip,vflip", 4: "vflip", 5: "transpose=0", 6: "transpose=1", 7: "transpose=3", 8: "transpose=2"}
IMAGE_EXTS = ("png", "jpg", "jpeg", "webp")


def tokens(w, h):
    """가로·세로 픽셀 → 읽는 토큰. 긴 변이 `EDGE_MAX` 를 넘으면 거기까지 줄인 크기로 센다."""
    k = min(1.0, EDGE_MAX / max(w, h))
    return math.ceil(round(w * k) / PATCH) * math.ceil(round(h * k) / PATCH)


def target(w, h, cap):
    """상한 안에서 가장 큰 `(가로, 세로)`. 이미 상한 안이거나 상한이 0 이면 None."""
    if cap <= 0 or w <= 0 or h <= 0 or tokens(w, h) <= cap:
        return None
    best = None
    for n in range(1, cap + 1):
        for tw, th in ((PATCH * n, round(h * PATCH * n / w)), (round(w * PATCH * n / h), PATCH * n)):
            if 0 < tw < w and 0 < th < h and max(tw, th) <= EDGE_MAX and tokens(tw, th) <= cap and (
                    best is None or tw * th > best[0] * best[1]):
                best = (tw, th)
    return best


def _exif_turn(seg):
    """APP1 조각 → EXIF 방향(1~8), 없으면 1."""
    if seg[:6] != b"Exif\0\0":
        return 1
    t = seg[6:]
    e = {b"II": "<", b"MM": ">"}.get(t[:2])
    if e is None:
        return 1
    off = struct.unpack_from(e + "I", t, 4)[0]
    for i in range(struct.unpack_from(e + "H", t, off)[0]):
        tag, _typ, _n, val = struct.unpack_from(e + "HHIH", t, off + 2 + 12 * i)
        if tag == 0x0112:
            return val if 1 <= val <= 8 else 1
    return 1


def _jpeg_info(f):
    f.seek(2)
    turn = 1
    while True:
        b = f.read(1)
        while b and b != b"\xff" and f.tell() < JPEG_HEAD_MAX:
            b = f.read(1)
        while b == b"\xff":
            b = f.read(1)
        if not b or b in (b"\xd9", b"\xda") or f.tell() >= JPEG_HEAD_MAX:
            return None
        m = b[0]
        if m == 0x01 or 0xD0 <= m <= 0xD8:
            continue
        n = struct.unpack(">H", f.read(2))[0] - 2
        if n < 0:
            return None
        if 0xC0 <= m <= 0xCF and m not in (0xC4, 0xC8, 0xCC):
            _p, h, w = struct.unpack(">BHH", f.read(5))
            return w, h, turn
        if m == 0xE1:
            try:
                turn = _exif_turn(f.read(n)) if turn == 1 else (f.seek(n, 1), turn)[1]
            except (struct.error, IndexError):
                pass
        else:
            f.seek(n, 1)


def _webp_info(head):
    k = head[12:16]
    if k == b"VP8X":
        if head[20] & 0x02:          # 움직이는 그림
            return None
        return (1 + int.from_bytes(head[24:27], "little"), 1 + int.from_bytes(head[27:30], "little"), 1)
    if k == b"VP8L":
        v = int.from_bytes(head[21:25], "little")
        return (v & 0x3FFF) + 1, ((v >> 14) & 0x3FFF) + 1, 1
    if k == b"VP8 ":
        w, h = struct.unpack_from("<HH", head, 26)
        return w & 0x3FFF, h & 0x3FFF, 1
    return None


def info(path):
    """그림 파일 → `(형식, 저장된 가로, 저장된 세로, EXIF 방향)`. PNG·JPEG·WebP 가 아니거나 못 읽으면 None."""
    from sessionchat import sniff       # 늦게 싣는다 — sessionchat 이 이 모듈을 부른다
    try:
        with open(path, "rb") as f:
            head = f.read(32)
            kind = sniff(head)
            if kind == "png" and head[12:16] == b"IHDR":
                got = (*struct.unpack(">II", head[16:24]), 1)
            elif kind == "jpeg":
                got = _jpeg_info(f)
            elif kind == "webp":
                got = _webp_info(head)
            else:
                return None
    except (OSError, ValueError, struct.error, IndexError):
        return None
    return (kind, *got) if got and got[0] > 0 and got[1] > 0 else None


def cap():
    """설정 「첨부 그림 한 장의 크기」 — 0 이면 줄이지 않는다. 설정을 못 읽으면 공장값."""
    import defaults, tracker
    try:
        conn = tracker.connect()
        try:
            return int(defaults.get(conn, "image.cap"))
        finally:
            conn.close()
    except Exception:  # noqa: BLE001 — 설정을 못 읽어도 글은 가야 한다
        return int(defaults.factory("image")["image.cap"])


def _convert(src, dst, kind, w, h, turn, timeout=CONVERT_TIMEOUT_S):
    """`ffmpeg` 로 `src` 를 `(w, h)` 로 줄여 `dst` 에 원자로 쓴다 → 됐나. JPEG 는 JPEG, 나머지는 PNG 다."""
    exe = shutil.which("ffmpeg")
    if not exe:
        return False
    os.makedirs(os.path.dirname(dst), mode=0o700, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=".", dir=os.path.dirname(dst))     # 600 으로 난다
    os.close(fd)
    vf = ",".join(x for x in (_UPRIGHT.get(turn), f"scale={w}:{h}:flags=lanczos") if x)
    out = ["-c:v", "mjpeg", "-q:v", "2"] if kind == "jpeg" else ["-c:v", "png"]
    try:
        subprocess.run([exe, "-nostdin", "-v", "error", "-protocol_whitelist", "file", "-noautorotate", "-f", _DEMUX[kind],
                        "-i", "file:" + src, "-frames:v", "1", "-vf", vf, *out, "-f", "image2pipe", "-y", "file:" + tmp],
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=timeout, check=True)
        got = info(tmp)
        if got is None or got[1:3] != (w, h):
            return False
        os.replace(tmp, dst)
        return True
    finally:
        if os.path.exists(tmp):
            os.remove(tmp)


def shrink(src, dst, edge, timeout=CONVERT_TIMEOUT_S):
    """긴 변이 `edge` 픽셀을 넘는 그림을 거기까지 줄여 `dst` 에 쓴다 → 썼나. 화면이 보일 사본이라(이슈 #20783) 설정 「첨부 그림 한 장의
    크기」와 상관없다. 못 줄이면 부른 쪽이 원본을 보인다."""
    try:
        got = info(src)
        if got is None or max(got[1:3]) <= edge or got[1] * got[2] > MAX_PIXELS:
            return False
        kind, w, h, turn = got
        if turn >= 5:
            w, h = h, w
        k = edge / max(w, h)
        return _convert(src, dst, kind, max(1, round(w * k)), max(1, round(h * k)), turn, timeout)
    except Exception as e:  # noqa: BLE001 — 사본이 없어도 원본이 있다
        print(f"[imgcap] 화면 사본을 못 만들었다: {type(e).__name__}", file=sys.stderr, flush=True)
        return False


def small(iid, fid, limit=None, until=None):
    """첨부의 줄인 사본 경로. 이미 상한 안이거나 그림이 아니거나 못 줄이면 None(부른 쪽이 원본을 준다). 만들어 둔 사본은 크기가 지금
    상한의 것이고 원본보다 새것일 때만 다시 쓴다. `until`(monotonic 초)이 지났으면 새로 만들지 않는다."""
    try:
        limit = cap() if limit is None else int(limit)
        src = issue_file.path_for(iid, fid)
        got = info(src) if limit > 0 else None
        if got is None or got[1] * got[2] > MAX_PIXELS:
            return None
        kind, w, h, turn = got
        if turn >= 5:
            w, h = h, w
        want = target(w, h, limit)
        if want is None:
            return None
        dst = issue_file.small_path(iid, fid)
        have = info(dst) if os.path.exists(dst) else None
        if have and have[1:3] == want and os.path.getmtime(dst) >= os.path.getmtime(src):
            return dst
        left = CONVERT_TIMEOUT_S if until is None else min(CONVERT_TIMEOUT_S, until - time.monotonic())
        return dst if left > 0 and _convert(src, dst, kind, *want, turn, left) else None
    except Exception as e:  # noqa: BLE001 — 사본을 못 만들어도 원본으로 간다
        print(f"[imgcap] 사본을 못 만들었다 {iid}/{fid}: {type(e).__name__}: {e}", file=sys.stderr, flush=True)
        return None


def _ids(path):
    """`<첨부 폴더>/<이슈>/<첨부>` → `(이슈, 첨부)`, 그 꼴이 아니면 None."""
    d, fid = os.path.split(str(path))
    base, iid = os.path.split(d)
    ok = base == issue_file.FILES_DIR.rstrip("/") and all(x.isascii() and x.isdigit() for x in (iid, fid))
    return (int(iid), int(fid)) if ok else None


def swap(paths):
    """세션에 줄 첨부 경로들 → `(경로들, 덧붙일 말)`. 줄인 사본이 있는 그림만 사본 경로로 바꾼다. 바꾼 것이 없으면 말은 ''. 새로 만드는
    일은 다 합쳐 `SWAP_BUDGET_S` 안이다 — 부른 쪽이 화면에 답할 요청이다."""
    ids = [_ids(p) for p in paths]
    if not any(ids):
        return list(paths), ""
    limit = cap()
    if limit <= 0:
        return list(paths), ""
    until = time.monotonic() + SWAP_BUDGET_S
    with ThreadPoolExecutor(WORKERS) as ex:
        got = list(ex.map(lambda i: small(*i, limit, until) if i else None, ids))
    if not any(got):
        return list(paths), ""
    where = " · ".join(dict.fromkeys(os.path.join(issue_file.FILES_DIR.rstrip("/"), str(i[0])) for i, g in zip(ids, got) if g))
    return [g or p for g, p in zip(got, paths)], (
        f"크기를 줄인 사본이다. 글자가 안 읽히면 원본에서 그 부분만 잘라 봐라 — 원본은 {where}/<같은 번호>")
