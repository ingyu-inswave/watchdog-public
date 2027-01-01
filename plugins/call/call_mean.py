"""알아들은 뜻(이슈 #20871 설계 4.1, 4.2) — 앞 담당이 적은 `[뜻]` 줄을 읽고, 더 정확한 글이 온 뒤 그 뜻이 아직 맞나를 판정자에게 묻는다.

뜻과 들린 말의 글은 로그와 예외 글에 싣지 않는다."""
import re
from typing import NamedTuple

from call_again import WORDS

LIMIT = 400             # 뜻의 합이 이보다 길면 못 적은 것으로 본다(시안 처리 규칙 15)
KINDS = {"위험": "card", "결정": "pick"}        # `[뜻 위험]`·`[뜻 결정]`. 모르는 표지는 보통 맡기기로 보인다

PEND = "\n아직 안 맡긴 뜻: "      # 상태 한 장의 줄 머리(`call_brief.sheet`). 이 줄이 있으면 합친 뜻을 쓰라고 물음 끝에도 적는다 — 시트에만 두면 열에 넷까지 앞 부탁을 빠뜨렸다
ONLY = "(콘솔의 말이다. 방금 네 답에 [뜻] 줄이 없어서 아직 아무 일도 시작하지 않았다. 아래 사람 말의 [뜻] 줄만 적는다.)\n{q}"       # 뜻 줄이 빠진 답 뒤에 뜻만 다시 묻는 글
_ALT = "다르게 들린 글: "

LINE = re.compile(r"\[\s*뜻")                  # 뜻 줄의 시작. 여기부터 줄 끝까지는 소리로 안 나간다
_ROW = re.compile(r"\[\s*뜻\s*([^\]\n]*)\]((?:(?!\[\s*(?:뜻|넘김|끊음))[^\n])*)")
BYE = re.compile(r"\[\s*끊음\s*\][\s.]*(?:\n|$)")      # 통화를 끊어 달라고 했다. 줄 끝의 것만
_LOST = re.compile(r"모름(?!\w)")
_NONE = re.compile(r"\W*없(?:음|다)\W*")         # 인사에 드물게 적는 「[뜻] 없음」
_HANGUL = re.compile(r"[가-힣]")


class Mean(NamedTuple):
    """`rows` 는 `[{"t": 뜻, "k": "" | "card" | "pick"}]`, `lost` 는 「모름」. 뜻 줄이 없으면 둘 다 빈 것이다. `bye` 는 통화를 끊어 달라는 말이었나."""
    rows: list
    lost: bool
    bye: bool = False


def _bare(text):
    """견줄 때의 글 — 공백과 문장부호를 뺀다."""
    return re.sub(r"[\W_]+", "", text or "")


def _tidy(text):
    text = " ".join(re.sub(r"[*`#\ufffd]+", "", text).split())
    text = re.sub(r"^(?:[:：\-•]|\d+[.)](?=\s))\s*", "", re.sub(r"^[:：]\s*", "", text))
    return text.rstrip(" .")


def parse(raw, hand=False):
    """답 글 → `Mean`. 넷을 넘어도 자르지 않는다. 한글이 없는 줄은 새어 나온 혼잣말이라 버린다.
    넘기는 차례(`hand`)의 줄은 세션에 가는 것이다 — 부탁과 섞여 온 결정 답은 뺀다(시안 처리 규칙 1. 지시문으로만 막으면 거의 매번 적는다)."""
    rows, lost, bye = [], False, bool(BYE.search(raw or ""))
    for m in _ROW.finditer(raw or ""):
        kind, text = m[1].strip(), _tidy(m[2])
        if _LOST.match(text) or (kind == "모름" and not text):
            lost = True
        elif _HANGUL.search(text) and not _NONE.fullmatch(text) and all(_bare(r["t"]) != _bare(text) for r in rows):
            rows.append({"t": text, "k": KINDS.get(kind, "")})
    if hand and any(r["k"] != "pick" for r in rows):
        rows = [r for r in rows if r["k"] != "pick"]
    if sum(len(r["t"]) for r in rows) > LIMIT:
        return Mean([], False, bye)
    return Mean(rows, lost and not rows, bye)


def question(text, alt=""):
    """앞 담당에게 물을 글. 두 귀는 틀리는 자리가 달라서, 다르면 둘 다 준다."""
    return text if not _bare(alt) or _bare(alt) == _bare(text) else f"{text}\n{_ALT}{alt}"


JUDGE = """너는 통화로 맡긴 일의 [뜻] 줄들을 더 정확한 받아쓰기와 견준다. 답은 정해진 꼴의 줄만 적는다. 설명, 이유, 영어는 적지 않는다.

[뜻]은 「빠른 글」을 읽고 적은 것이다. 「정확한 글」은 같은 말을 더 좋은 귀로 다시 들은 것이라, 둘이 다르면 정확한 글을 따른다.
다만 정확한 글도 낱말 하나를 소리가 비슷한 딴 낱말로 적을 때가 있다(「커밋」을 「커피」로). 그 낱말이 이 자리에서 말이 안 되고 [뜻]의 낱말은 소리가 비슷하면서 말이 되면, [뜻]이 맞다: 그대로다.
이 콘솔에서 늘 쓰는 말: @WORDS@
정확한 글의 낱말이 그대로도 말이 되면 [뜻]이나 빠른 글이 더 그럴듯해 보여도 정확한 글을 따른다.

줄마다 묻는다. 일하는 사람이 그 줄만 읽고 일하면, 정확한 글대로 했을 때와 다른 일을 하게 되나?
[뜻]의 번호마다 한 줄씩 적는다:
- 다르지 않으면: 1 그대로
- 틀렸으면: 1 고침 고친 뜻(「~한다」로 끝나는 짧은 한 줄)
- 말한 적 없는 일이면: 1 뺌
[뜻]에 통째로 빠진 부탁이 있을 때만 끝에 한 줄 더: 더함 빠진 부탁
정확한 글로도 뜻을 알 수 없으면 한 줄만: 모름

그대로로 볼 것: 말투나 낱말만 다르다, 사정 설명이나 배경이 빠졌다, 더 짧거나 자세하다, 「한 번만」과 「한 번 더」.
[뜻]을 읽고 일하는 사람이 곧 「세션」이다. 그래서 「세션한테 ~하라고 해 줘」, 「~해 달라고 전해 줘」는 ~를 하라는 말이고, 세션에게 전한다는 말이 [뜻]에 없어도 그대로다.
고침으로 볼 것: 할 일, 대상, 숫자, 순서, 조건, 하지 말라는 말이 틀렸거나 빠졌다. 묻는 말을 시키는 말로 적었다.
고친 뜻에는 정확한 글에 있는 것만 적는다. 받아쓰기나 앞 뜻이 틀렸다는 말은 적지 않는다.""".replace("@WORDS@", WORDS)

_TAIL = "(위의 꼴로만 적는다)"
_ANSWER = re.compile(r"(?:\[\s*뜻[^\]]*\]\s*)?(?:(\d+)\s*[.:)]?\s*(그대로|고침|뺌)|(더함))(?!\w)\s*[:：]?\s*(.*)")


def fold(rows, answer):
    """판정자의 답 → `(kind, rows)`. 「그대로」인 줄은 모델의 글이 아니라 앞 줄을 쓴다(앞 부탁이 사라지지 않게). 번호를 하나라도 빠뜨리면 못 읽은 것이다."""
    lines = [ln.strip() for ln in (answer or "").splitlines() if ln.strip()]
    if any(_LOST.match(re.sub(r"^\[\s*뜻[^\]]*\]\s*", "", ln)) for ln in lines):
        return "lost", []
    out, more = {}, []
    for ln in lines:
        m = _ANSWER.fullmatch(ln)
        if not m:
            return "none", []
        text = _tidy(m[4])
        text = text[1:-1] if text[:1] == "「" and text.find("」") == len(text) - 1 else text
        if m[3]:
            if text:
                more.append({"t": text, "was": "", "k": ""})
            continue
        i = int(m[1]) - 1
        if not 0 <= i < len(rows) or (m[2] == "고침" and not text):
            return "none", []
        old = rows[i]
        if i in out:                    # 한 줄을 둘로 갈랐다
            if m[2] == "고침":
                more.append({"t": text, "was": "", "k": old["k"]})
        elif m[2] == "뺌":
            out[i] = {"t": "", "was": old["t"], "k": old["k"]}
        elif m[2] == "그대로" or _bare(text) == _bare(old["t"]):
            out[i] = {"t": old["t"], "k": old["k"]}
        else:
            out[i] = {"t": text, "was": old["t"], "k": old["k"]}
    if len(out) != len(rows):
        return "none", []
    got = [out[i] for i in range(len(rows))] + more
    if not any(r["t"] for r in got):
        return "lost", []
    if sum(len(r["t"]) for r in got) > LIMIT:
        return "none", []
    return ("diff" if any("was" in r for r in got) else "same"), got


class Judge:
    """뜻이 정확한 글과 다른가를 줄마다 묻는다. 앞 담당과 따로 뜬 sonnet 이다 — haiku 는 열한 가지를 세 번씩 물어 33 가운데 22만 맞혔다.
    `compare` 는 곧바로 돌아오고 `on_done(kind, rows)` 는 다른 스레드에서 온다. 짓는 중에 또 부르면 앞 물음의 `on_done` 은 안 온다."""

    def __init__(self, spawn=None):
        import call_brain               # 저쪽도 `parse` 를 쓰려고 이 모듈을 읽는다
        self.brain = call_brain.Brain("sonnet", system=JUDGE, tail=_TAIL, plain=True, spawn=spawn)

    def warm(self):
        self.brain.warm()

    def compare(self, rows, exact, on_done, fast="", before=()):
        """`fast` 는 뜻을 적을 때 읽은 글, `before` 는 그 앞에 오간 말 몇 줄. 정확한 글의 낱말이 틀렸는지는 이 둘이 있어야 안다."""
        asked = "\n".join([*(["앞에 오간 말:", *before] if before else []), *(f"[뜻] {i} {r['t']}" for i, r in enumerate(rows, 1)),
                           *([f"빠른 글: {fast}"] if fast else []), f"정확한 글: {exact}"])
        self.brain.ask("", asked, None, lambda _n, text, err, _m: on_done(*(("none", []) if err else fold(rows, text))))

    def close(self):
        self.brain.close()
