"""대화 면 미디어 순수 함수(이슈 #2245 판 3, 설계 6.9) — 오디오·비디오 형식 판별, 글 속 그림 경로 뽑기, 경로 → `/f/` 주소.

화면·세션을 모른다. `sessionchat` 이 이 모듈을 싣게 되므로 이 모듈은 `sessionchat` 을 맨 위에서 싣지 않는다(순환 방지) —
그림 형식 판별(`raster_type`)만 함수 안에서 늦게 싣는다.
"""
import base64
import binascii
import bisect
import collections
import json
import os
import re
import threading

_MP4_BRANDS = (b"isom", b"mp41", b"mp42", b"avc1", b"iso2", b"M4V ")

IMAGE_MAX = 12     # 글 하나에서 뽑는 그림 경로 상한
SHOT_MEMO_MAX = 128   # 리포트 대표 그림 메모 칸 수
SHOT_MEMO_BYTES = 32 * 1024 * 1024   # 메모에 든 그림 바이트 합 상한 — 넘으면 가장 오래 안 쓴 것부터 버린다

_GAL_TH = re.compile(r'class="gal-th"[^>]*>\s*<img\s[^>]*?src="([^"]*)"')
_PV_SHOT = re.compile(r'class="pv-shot"[^>]*>\s*<img\s[^>]*?src="([^"]*)"')
_DATA_URI = re.compile(r"data:[^;,]+;base64,([A-Za-z0-9+/=\s]+)\Z")
_shot_memo = collections.OrderedDict()   # (path, mtime_ns, size) → (바이트, 형식) | None
_shot_lock = threading.Lock()

# 절대 경로 — 앞은 낱말·`/`·`.`·`~`·`:`·`-` 가 아닌 자리(상대 경로 `./a.png`·`x/a.png`·URL `http://h/a.png` 를 거른다),
# 뒤는 따옴표·괄호·쉼표·세미콜론 등에서 끊는다. 확장자 뒤에 낱말 글자·`/`·`.낱말` 이 이어지면(`a.pngx`·`a.png.bak`) 아니다.
_IMAGE_PATH = re.compile(r"""(?<![\w/.~:-])(/[^\s"'`()\[\]<>,;|&]+?\.(?:png|jpe?g|gif|webp))(?![\w/-]|\.\w)""",
                         re.IGNORECASE)
# `_IMAGE_PATH` 는 규칙의 정의다. 그대로 `finditer` 하면 빈칸 없는 긴 토큰(`x+/x+/…`)에서 시작점마다 끝까지 훑어 제곱 비용이 든다
# (80KB 9초, Task 4 리뷰 Minor 1). `image_paths` 는 같은 결과를 선형으로 낸다 — 경로가 못 넘는 글자로 토큰을 가르고, 토큰마다
# 시작 `/`(`_PATH_START`)와 확장자 끝(`_PATH_END`)을 한 번씩 찾아 시작마다 가장 가까운 끝을 짝짓는다(시험이 정의와 대조한다).
_PATH_RUN = re.compile(r"""[^\s"'`()\[\]<>,;|&]+""")
_PATH_START = re.compile(r"(?<![\w/.~:-])/")
_PATH_END = re.compile(r"\.(?:png|jpe?g|gif|webp)(?![\w/-]|\.\w)", re.IGNORECASE)


def media_type(head):
    """파일 앞부분(64바이트면 넉넉하다) → 오디오·비디오 MIME, 그 밖(그림·문서·모르는 것)은 None."""
    h = bytes(head or b"")[:64]
    if h[4:8] == b"ftyp":
        brand = h[8:12]
        if brand == b"qt  ":
            return "video/quicktime"
        if brand == b"M4A ":
            return "audio/mp4"
        if brand in _MP4_BRANDS:
            return "video/mp4"
        return None
    if h[:4] == b"\x1a\x45\xdf\xa3":
        return "video/webm"
    if h[:4] == b"OggS":
        return "audio/ogg"
    if h[:3] == b"ID3":
        return "audio/mpeg"
    if len(h) >= 2 and h[0] == 0xFF and (h[1] & 0xE0) == 0xE0 and (h[1] >> 3) & 3 != 1 and h[1] & 6:
        return "audio/mpeg"        # MPEG 프레임 머리 — 11비트 동기, 버전 예약값·층 00(ADTS) 은 뺀다
    if h[:4] == b"RIFF" and h[8:12] == b"WAVE":
        return "audio/wav"
    return None


def image_paths(text):
    """글 안의 절대 경로 가운데 그림 확장자(png·jpg·jpeg·gif·webp, 대소문자 무관)인 것 — 나온 순서, 중복 없이, 최대 `IMAGE_MAX`."""
    out = []
    for run in _PATH_RUN.finditer(text if isinstance(text, str) else ""):
        r = run.group()
        ends = [(m.start(), m.end()) for m in _PATH_END.finditer(r)] if "/" in r else []
        dots = [d for d, _e in ends]
        pos = 0
        for m in _PATH_START.finditer(r) if ends else ():
            s = m.start()
            if s < pos:
                continue                  # 앞 경로 안의 `/` — `finditer` 처럼 앞 짝 끝부터 다시 찾는다
            i = bisect.bisect_left(dots, s + 2)       # `/` 뒤 한 글자 이상 다음의 점
            if i == len(dots):
                break                     # 뒤 시작들도 짝이 없다
            p, pos = r[s:ends[i][1]], ends[i][1]
            if p not in out:
                out.append(p)
                if len(out) >= IMAGE_MAX:
                    return out
    return out


def place_href(path):
    """절대 경로 → 허용 자리 아래 있는 파일이면 앱 경로 `/f/<자리>/…`(접두 없음), 아니면 None.
    `textlinks._absolute` 는 `/code/…` 주소도 줄 수 있어 그것은 버린다 — 여기서는 `/f/` 만이다."""
    if not isinstance(path, str) or not path.startswith("/") or "\0" in path:
        return None
    import textlinks           # 늦게 싣는다 — textlinks 쪽 import 사슬이 이 모듈에 닿지 않게
    try:
        hit = textlinks._absolute(os.path.normpath(path))
    except Exception:  # noqa: BLE001 — git·OSError 는 링크 없음이다(렌더가 서야 한다)
        return None
    url = hit[0] if isinstance(hit, tuple) else hit
    return url if isinstance(url, str) and url.startswith("/f/") else None


def _raster(data):
    """바이트 → 브라우저가 인라인으로 그릴 수 있는 그림의 Content-Type, 아니면 None(선언된 형식은 믿지 않는다)."""
    import sessionchat         # 늦게 싣는다 — sessionchat 이 이 모듈을 싣는다(순환 방지)
    return sessionchat.raster_type(data)


def _unb64(text):
    try:
        return base64.b64decode(text, validate=False)
    except (binascii.Error, ValueError):
        return None


def image_blocks(path, tid):
    """기록 파일(jsonl)을 처음부터 줄 단위로 훑어 `tool_use_id` 가 `tid` 인 도구 결과 안의 그림 블록을
    `(바이트, 형식)` 으로 차례로 낸다. 형식은 푼 바이트를 보고 정한다(`raster_type`) — 그림이 아닌 바이트·깨진 base64·
    깨진 줄은 건너뛴다. 못 찾으면 `[]`. 바늘이 없는 줄은 JSON 으로 풀지 않는다. 파일을 쓰지 않는다."""
    if not isinstance(path, str) or not isinstance(tid, str) or not tid:
        return []
    needle = re.compile(rb'"tool_use_id"\s*:\s*"' + re.escape(tid.encode()) + rb'"')
    out = []
    try:
        with open(path, "rb") as f:
            for line in f:
                if not needle.search(line):
                    continue
                try:
                    row = json.loads(line)
                except ValueError:
                    continue
                if not isinstance(row, dict) or row.get("type") != "user":
                    continue
                msg = row.get("message")
                content = msg.get("content") if isinstance(msg, dict) else None
                for b in content if isinstance(content, list) else ():
                    if not isinstance(b, dict) or b.get("type") != "tool_result" or b.get("tool_use_id") != tid:
                        continue
                    inner = b.get("content")
                    for ib in inner if isinstance(inner, list) else ():
                        src = ib.get("source") if isinstance(ib, dict) and ib.get("type") == "image" else None
                        if not isinstance(src, dict) or src.get("type") != "base64" or not isinstance(src.get("data"), str):
                            continue
                        data = _unb64(src["data"])
                        ctype = _raster(data) if data else None
                        if ctype:
                            out.append((data, ctype))
    except OSError:
        return []
    return out


def _shot_of(html_text):
    for rx in (_GAL_TH, _PV_SHOT):
        m = rx.search(html_text)
        if not m:
            continue
        d = _DATA_URI.match(m.group(1))
        data = _unb64(d.group(1)) if d else None
        ctype = _raster(data) if data else None
        return (data, ctype) if ctype else None
    return None


def report_shot(path):
    """리포트 HTML 의 대표 그림 `(바이트, 형식)` — 첫 `gal-th` 안 `<img src="data:…">`, 없으면 첫 `pv-shot` 안 것.
    없거나 그림 형식이 아니면 None. 메모 열쇠 `(path, mtime_ns, size)` — 고쳐 쓰면 다시 읽고, 없다는 답도 메모한다."""
    try:
        st = os.stat(path)
    except (OSError, TypeError, ValueError):
        return None
    key = (path, st.st_mtime_ns, st.st_size)
    with _shot_lock:
        if key in _shot_memo:
            _shot_memo.move_to_end(key)
            return _shot_memo[key]
    try:
        with open(path, "r", encoding="utf-8", errors="replace") as f:
            got = _shot_of(f.read())
    except OSError:
        return None
    if got is not None and len(got[0]) > SHOT_MEMO_BYTES:
        return got             # 상한보다 큰 한 장은 돌려주되 메모하지 않는다
    with _shot_lock:
        _shot_memo[key] = got
        _shot_memo.move_to_end(key)
        total = sum(len(v[0]) for v in _shot_memo.values() if v)
        while len(_shot_memo) > SHOT_MEMO_MAX or total > SHOT_MEMO_BYTES:
            _, old = _shot_memo.popitem(last=False)
            total -= len(old[0]) if old else 0
    return got


KIND_MEMO_MAX = 512   # 첨부 꼴 메모 칸 수(값이 낱말 하나라 칸 수만 잰다)
_kind_memo = collections.OrderedDict()   # (path, mtime_ns, size) → 'image'|'video'|'audio'|'file'
_kind_lock = threading.Lock()


def file_kind(path):
    """저장된 파일의 흐름 꼴 — 앞 64바이트가 그림(`raster_type`)이면 'image', 음성·영상(`media_type`)이면 'audio'·'video',
    그 밖은 'file'. 파일이 없거나 못 읽으면 None. 메모 열쇠 `(path, mtime_ns, size)` — 1초 갱신은 `stat` 만 하고 파일을
    다시 열지 않는다(콘솔 메모리, 쓰지 않는다)."""
    try:
        st = os.stat(path)
    except (OSError, TypeError, ValueError):
        return None
    key = (path, st.st_mtime_ns, st.st_size)
    with _kind_lock:
        if key in _kind_memo:
            _kind_memo.move_to_end(key)
            return _kind_memo[key]
    try:
        with open(path, "rb") as f:
            head = f.read(64)
    except OSError:
        return None
    mt = media_type(head) or ""
    kind = "image" if _raster(head) else "video" if mt.startswith("video/") else "audio" if mt.startswith("audio/") else "file"
    with _kind_lock:
        _kind_memo[key] = kind
        _kind_memo.move_to_end(key)
        while len(_kind_memo) > KIND_MEMO_MAX:
            _kind_memo.popitem(last=False)
    return kind


def sent_fid(read_path, iid):
    """`realpath(read_path)` 가 `realpath(FILES_DIR)/<iid>/<fid>` 이나 줄인 사본(`issue_file.small_path`) 꼴이면 `fid`(정수), 아니면
    None."""
    import issue_file          # 늦게 싣는다 — 이 모듈은 가볍게 남긴다
    try:
        real = os.path.realpath(read_path)
        folders = [os.path.dirname(os.path.realpath(f(iid, 0))) for f in (issue_file.path_for, issue_file.small_path)]
    except (TypeError, ValueError):
        return None
    d, name = os.path.split(real)
    return int(name) if d in folders and name.isascii() and name.isdigit() else None   # 「²」 는 isdigit 인데 int() 가 못 푼다
