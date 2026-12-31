"""통화 엔진과 콘솔이 유닉스 소켓으로 주고받는 틀, 그리고 화면이 올리는 소리 조각의 꼴(이슈 #20871).

틀은 `[u32 큰끝 머리 길이][JSON 머리][머리의 "bin" 바이트]`, 조각 본문은 `[u16 큰끝 길이][Opus 패킷]` 의 되풀이다.
콘솔과 엔진(전용 venv)이 함께 읽으니 표준 라이브러리만 쓴다. 예외 글에 받은 내용을 싣지 않는다 — 사람이 한 말이 로그로 샌다."""
import json
import struct

HEAD_MAX = 1 << 20       # 머리는 문장 하나가 가장 크다
DATA_MAX = 16 << 20      # 소리는 문장 하나의 Ogg Opus 가 가장 크다


def pack(head, data=b""):
    """머리와 소리를 틀 하나로. `bin` 은 여기서만 적는다."""
    raw = json.dumps({**head, "bin": len(data)}, ensure_ascii=False, separators=(",", ":")).encode()
    return struct.pack(">I", len(raw)) + raw + data


def _exact(rfile, n):
    """딱 `n` 바이트. 그 전에 끊기면 None."""
    out = bytearray()
    while len(out) < n:
        got = rfile.read(n - len(out))
        if not got:
            return None
        out += got
    return bytes(out)


def read(rfile):
    """틀 하나 `(머리, 소리)`. 끊겼으면(가운데서 끊긴 것도) None, 틀이 깨졌으면 ValueError — 이어 읽을 자리를 모르니 접속을 닫아야 한다."""
    size = _exact(rfile, 4)
    if size is None:
        return None
    n = struct.unpack(">I", size)[0]
    if n > HEAD_MAX:
        raise ValueError("머리가 너무 크다")
    raw = _exact(rfile, n)
    if raw is None:
        return None
    try:
        head = json.loads(raw)
    except ValueError:
        raise ValueError("머리를 못 읽는다") from None
    n = head.get("bin", 0) if isinstance(head, dict) else None
    if type(n) is not int or not 0 <= n <= DATA_MAX:
        raise ValueError("머리의 꼴이 다르다")
    data = _exact(rfile, n)
    return None if data is None else (head, data)


def packets(blob):
    """조각 본문 → Opus 패킷들. 길이가 안 맞거나 빈 패킷이 있으면 ValueError."""
    out, at = [], 0
    while at < len(blob):
        n = int.from_bytes(blob[at:at + 2], "big")
        got = blob[at + 2:at + 2 + n]
        if at + 2 > len(blob) or not n or len(got) != n:
            raise ValueError("조각이 깨졌다")
        out.append(bytes(got))
        at += 2 + n
    return out
