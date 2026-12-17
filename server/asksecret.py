"""팀원 요청의 비밀값 검사(이슈 #20494, 설계서 5.3) — 나가기 직전의 글을 훑어 걸린 **자리**만 낸다.

규칙은 `pubgate.scrub_module()` 이 싣는 `secret-scrub/scrub.py` 의 `PATTERNS` 다. 규칙을 못 읽으면 빈 규칙으로 넘기지 않고 503
`scrub_missing` 으로 막는다. 이 PC 나 서버의 실제 비밀값과는 견주지 않는다(서버는 팀원 PC 의 값을 모른다).

**걸린 글자는 어디에도 싣지 않는다** — `hits` 의 칸은 `where`(칸 이름)·`line`(1부터)·`rule`(규칙 이름) 셋뿐이고, 로그도 예외 글도 값을
안 담는다. 「비밀값이 아니다」는 그 걸린 목록 전체의 sha256(`allow_of`)에만 듣는다(계획 결정 7). 그래서 한 줄에 둘이 걸리면 둘 다 적는다.
**그 목록 전체**란 자리뿐 아니라 걸린 **값**까지다 — 같은 자리에서 비밀값을 다른 것으로 바꾸면 다시 막힌다. 값은 sha256 으로만
`allow` 에 섞이고(`Found.key`) 응답·로그·예외·`op_seen` 어디에도 안 실린다.

**큰 글은 덩어리로 훑는다.** 파일 본문(20MB)을 정규식 하나로 통째 훑으면 GIL 을 1초 넘게 쥐어 서버 전체가 선다(실측). 그래서 글을
`CHUNK` 쯤씩 끊어 훑되, 끊는 자리는 줄 끝을 고르고(`SLACK` 안에 줄바꿈이 없으면 그냥 자른다 — 한 줄이 아무리 길어도 덩어리는
유한하다), 덩어리마다 `OVERLAP` 만큼 앞을 더 읽어 경계를 넘는 걸림을 놓치지 않고, 덩어리 **안에서 시작한** 걸림만 센다(두 번
세지 않는다). `finditer(text, pos, endpos)` 라 글을 자르지 않아 걸림 앞의 글자(lookbehind)도 통째 훑을 때와 같고, 앞 걸림의 끝
뒤에서 다시 시작하니 걸림끼리 겹치지 않는 것도 같다. 덩어리 사이마다 GIL 을 놓는다(`_pause`). 한 걸림이 `OVERLAP` 보다 길면
(규칙들의 한계는 줄 안 수백 자 — `[^\n]{0,120}` 꼴 — 이고 토큰류는 길어도 접두로 이미 걸린다) 끝을 잘라 한 번 센다."""
import hashlib
import json
import sys
import time

import pubgate

from server.app import ApiError

MAX_HITS = 1000            # 이만큼 걸리면 그만 훑고, 「비밀값이 아니다」도 안 받는다 — 다 적지 못한 목록을 허락할 수 없다
CHUNK = 256 * 1024         # 한 덩어리의 글자 수(코드 상수 — 풀면 서버가 선다)
OVERLAP = 16 * 1024        # 덩어리 끝 너머로 더 읽는 글자 수 — 경계를 넘는 걸림의 길이 한도
SLACK = 4 * 1024           # 줄 끝을 이만큼 안에서 찾고, 없으면 그냥 자른다


class Found(list):
    """걸린 자리 `[{"where", "line", "rule"}]`(JSON 으로 나가는 것은 이 셋뿐)에 `key` — 자리와 값을 함께 묶은 sha256 — 를 단 목록."""
    key = ""


def _rules():
    try:
        out = [(pubgate._secret_rule(repl), rx) for rx, repl in pubgate.scrub_module().PATTERNS]
    except Exception as e:  # noqa: BLE001 — 없든 깨졌든 못 읽으면 보내지 않는다
        print(f"[server] 비밀값 규칙을 못 읽었다: {type(e).__name__}", file=sys.stderr, flush=True)
        out = []
    if not out:
        raise ApiError(503, "scrub_missing", "비밀값 규칙을 읽지 못해 보내지 않았다 — 서버를 관리하는 사람에게 알려라")
    return out


def _pause():
    """덩어리 사이에서 GIL 을 놓아 다른 스레드(요청)가 돈다."""
    time.sleep(0.0005)


def _find(rx, text, *, chunk=None, overlap=None, slack=None):
    """`rx.finditer(text)` 와 같은 `(시작, 걸린 글)` 들을 덩어리로 낸다."""
    chunk, overlap, slack = chunk or CHUNK, OVERLAP if overlap is None else overlap, SLACK if slack is None else slack
    n, start, last_end = len(text), 0, 0
    while start < n:
        end = min(start + chunk, n)
        if end < n and slack:
            nl = text.find("\n", end, min(end + slack, n))
            if nl >= 0:
                end = nl + 1
        for m in rx.finditer(text, max(start, last_end), min(n, end + overlap)):
            if m.start() >= end:
                break
            last_end = m.end()
            yield m.start(), m.group(0)
        start = end
        if start < n:
            _pause()


def hits(parts):
    """`(칸 이름, 글)` 들 → 걸린 자리 `Found`. `parts` 는 반복자여도 된다 — 파일 본문을 하나씩만 쥐게 한다.
    `MAX_HITS` 를 하나 넘기면 거기서 멈춘다."""
    rules, out, vals = _rules(), Found(), []
    for where, text in parts:
        for rule, rx in rules:
            pos, line = 0, 1
            for start, value in _find(rx, text):
                line += text.count("\n", pos, start)
                pos = start
                out.append({"where": where, "line": line, "rule": rule})
                vals.append(hashlib.sha256(value.encode("utf-8", "surrogatepass")).hexdigest())
                if len(out) > MAX_HITS:
                    out.key = _key(out, vals)
                    return out
    out.key = _key(out, vals)
    return out


def _key(found, vals):
    rows = [[h["where"], h["line"], h["rule"], v] for h, v in zip(found, vals)]
    return hashlib.sha256(json.dumps(rows, ensure_ascii=False).encode("utf-8", "surrogatepass")).hexdigest()


def allow_of(found):
    """걸린 목록 → 「비밀값이 아니다」가 함께 내는 값(sha256). 자리와 값을 함께 묶는다 — 응답에서 되받은 평범한 목록으로는 못 짓는다."""
    return found.key
