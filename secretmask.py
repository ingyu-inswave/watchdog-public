"""명령 출력에서 비밀값을 가린다(이슈 #20726, 설계서 4절).

원문과 흔히 바뀌어 찍히는 꼴(주소 인코딩·JSON·HTML·셸 따옴표·16진수·base64)을 `[가림: 이름]` 으로 바꾼다. 출력은 조각나 오므로
덜 온 꼴일 수 있는 꼬리만 붙들고 나머지는 바로 낸다. 작정하고 바꿔 찍는 것(뒤집기 등)은 막지 못하고,
줄을 바꾼 base64 는 값만 따로 찍은 것만 가린다(앞에 다른 글이 붙으면 줄 자리가 달라진다).

`bin/secret-run` 이 싣는다 — 표준 라이브러리만 쓰고 관제소 모듈을 import 하지 않는다.
"""
import base64
import json
import re
import urllib.parse

# 이보다 짧은 꼴은 보통 글자까지 가린다.
_MIN = 4
# 여러 줄 값에서 따로 가리는 줄은 이보다 길어야 한다.
_LINE = 8
# `base64` 명령이 줄을 바꾸는 자리.
_WRAP = 76
# 주소 인코딩이 그대로 두는 글자. `/` 를 둔 꼴도 센다.
_KEEP = (
    "", "!'()*", "$&+,;=!'()*", "$&'+,;=",         # 파이썬, `encodeURIComponent`, RFC 3986 userinfo, Go 의 userinfo
    # 주소를 통째로 읽어 고쳐 적는 것 — 브라우저·node 의 `URL` 은 자리(조각·쿼리·경로·userinfo)마다 다르고, 이미 있는 `%` 는 둔다
    "!#$%&'()*+,/:;=?@[\\]^{|}", "!$%&'()*+,/:;=?@[\\]^`{|}", "!$%&()*+,/:;=?@[\\]^`{|}",
    "!$%&'()*+,/:;=@[\\]^|", "!$%&'()*+,/:;=@[\\]|", "!$%&'()*+,",
    "!#$%&'()*+,/:;=?@[]", "!#$&'()*+,/:;=?@",     # 파이썬 requests, `encodeURI`
)
_ESCAPE = re.compile(rb"%[0-9A-F]{2}")


def _urls(text):
    for keep in _KEEP:
        for slash in ("", "/"):
            yield urllib.parse.quote(text, safe=keep + slash)
    yield urllib.parse.quote_plus(text)
    # 폼 전송(`URLSearchParams`·Java) — `*` 를 두고 `~` 를 바꾼다.
    yield urllib.parse.quote_plus(text, safe="*").replace("~", "%7E")


def _escaped(text):
    """JSON·HTML·셸이 바꿔 찍는 글."""
    for ascii_only in (True, False):
        plain = json.dumps(text, ensure_ascii=ascii_only)[1:-1]
        yield plain
        yield plain.replace("<", "\\u003c").replace(">", "\\u003e").replace("&", "\\u0026")    # Go 의 기본
        yield plain.replace("/", "\\/")                                                          # PHP 의 기본
    html = text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
    for quot in ('"', "&quot;", "&#34;"):              # 따옴표를 적는 법은 도구마다 다르게 짝짓는다
        for apos in ("'", "&#x27;", "&#39;", "&#039;"):
            yield html.replace('"', quot).replace("'", apos)
    yield text.replace("'", "'\\''")                   # `bash -x` 가 따옴표 안에 적는 꼴
    yield repr(text)[1:-1]                             # 파이썬 `repr`·역추적(따옴표 둘이 다 들면 `\'`), 아래는 `bytes`
    yield repr(text.encode("utf-8"))[2:-1]
    yield text.replace("\\", "\\\\").replace("\n", "\\n").replace("'", "\\'")     # node `inspect`


def _encodings(text):
    b = text.encode("utf-8")
    yield b
    for url in _urls(text):
        url = url.encode()
        yield url
        yield _ESCAPE.sub(lambda m: m.group().lower(), url)     # 원문의 `%` 는 `%25` 라 남은 `%` 는 모두 인코딩이다
    for s in _escaped(text):
        yield s.encode("utf-8")
    yield b.hex().encode()
    yield b.hex().upper().encode()
    # base64 는 앞 글 길이를 3 으로 나눈 나머지에 따라 세 꼴이다. 값만으로 정해지는 가운데 글자를 쓴다.
    for pre, skip in enumerate((0, 2, 3)):
        core = base64.b64encode(b"\0" * pre + b)[skip:(pre + len(b)) * 8 // 6]
        yield core
        yield core.replace(b"+", b"-").replace(b"/", b"_")
        if not pre:
            yield b"\n".join(core[i:i + _WRAP] for i in range(0, len(core), _WRAP))


def forms(value):
    """가릴 꼴들 — 긴 것부터."""
    found = list(_encodings(value))
    if "\n" in value:
        # `$(cat 파일)` 은 끝 줄바꿈을 뗀다.
        found += _encodings(value.rstrip("\n"))
        for line in value.split("\n"):
            line = line.strip()
            if len(line.encode("utf-8")) > _LINE and not line.startswith("-----"):
                found.append(line.encode("utf-8"))
    return sorted((f for f in dict.fromkeys(found) if len(f) >= _MIN), key=len, reverse=True)


class Masker:
    """`feed` 로 흘려 넣고 `close` 로 남은 것을 받는다."""

    def __init__(self, items):
        names = {}
        for name, value in items.items():
            for f in forms(value):
                names.setdefault(f, name)
        # 길이가 같으면 먼저 온 이름이 앞이다(정렬이 순서를 지킨다).
        self._pats = sorted(names.items(), key=lambda p: -len(p[0]))
        self._buf = b""
        self._covered = 0          # `_buf` 앞쪽 가운데 가림 글을 이미 낸 길이

    def feed(self, data):
        self._buf += data
        return self._emit(self._pending())

    def close(self):
        return self._emit(len(self._buf))

    def _pending(self):
        """뒤가 더 오면 꼴이 될 수 있는 첫 자리(없으면 끝). 꼬리는 가장 긴 꼴보다 짧다."""
        buf, cut = self._buf, len(self._buf)
        view = memoryview(buf)
        for f, _ in self._pats:
            lo = max(0, len(buf) - len(f) + 1)
            # 남은 것이 `_MIN` 이상인 자리는 앞부분을 통째로 찾는다 — 첫 글자만 찾으면 긴 값에서 자리마다 견주게 된다.
            head = f[:_MIN]
            i = buf.find(head, lo)
            while 0 <= i < cut:
                if f.startswith(view[i:]):
                    cut = i
                    break
                i = buf.find(head, i + 1)
            for i in range(max(lo, len(buf) - _MIN + 1), cut):
                if f.startswith(view[i:]):
                    cut = i
                    break
        return cut

    def _spans(self):
        """가릴 구간 `[시작, 끝, 이름, 꼴 길이]` — 겹치면 하나로 합치고 이름은 가장 긴 꼴의 것."""
        hits = []
        for rank, (f, name) in enumerate(self._pats):
            i = self._buf.find(f)
            while i >= 0:
                hits.append((i, rank, i + len(f), name))
                i = self._buf.find(f, i + 1)
        spans = [[0, self._covered, None, 0]] if self._covered else []
        for start, _, end, name in sorted(hits):
            if spans and start < spans[-1][1]:
                last = spans[-1]
                last[1] = max(last[1], end)
                if last[2] is not None and end - start > last[3]:
                    last[2], last[3] = name, end - start
            else:
                spans.append([start, end, name, end - start])
        return spans

    def _emit(self, cut):
        """`cut` 앞을 낸다. 구간이 `cut` 에 걸치면 가림 글을 지금 내고 남는 길이를 적어 둔다 — 통째로 붙들면
        제 꼬리와 겹치는 값이 되풀이될 때 끝없이 쌓인다."""
        if cut == 0:
            return b""
        out, pos = [], 0
        for start, end, name, _ in self._spans():
            if start >= cut:
                break
            if name is not None:
                out += [self._buf[pos:start], f"[가림: {name}]".encode("utf-8")]
            pos = end
        self._covered = max(0, pos - cut)
        out.append(self._buf[min(pos, cut):cut])
        self._buf = self._buf[cut:]
        return b"".join(out)
