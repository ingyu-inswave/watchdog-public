"""말 차례 판정(이슈 #20871) — 언제 말이 시작됐고, 언제 미리 묻고, 언제 끝났나. 되울림과 취소 말도 여기서 가른다.

시계도 소리도 모른다. 부르는 쪽(엔진)이 때와 「지금 사람 소리인가」와 지금까지의 글을 준다. 콘솔도 읽으니 표준 라이브러리만 쓴다."""
import difflib
import re

ONSET = 0.25      # 이만큼 이어져야 사람 소리로 친다(끼어들기도 같은 값)
EARLY = 0.3       # 이만큼 조용하면 미리 묻는다
LONG = 1.5        # 이어질 꼴로 끝난 말을 기다리는 시간
GAP = 0.1         # 소리가 이만큼 안에 다시 나면 이어진 것이다. 음절 사이마다 판정이 깜박인다
RESUME = 0.1      # 미리 물은 뒤에는 이만큼 이어져야 다시 말하는 것이다. 숨소리 하나로 미리 지은 답을 버리면 대답이 2초 늦는다


class Turn:
    """말 하나의 시작부터 끝까지. `feed` 를 소리 창마다 부르고, 돌려준 사건을 차례로 내보낸다.

    끝날 때는 `("voice", False)` 가 `("end", 글)` 보다 먼저 온다 — 받는 쪽이 「듣는 중」으로 돌렸다가 「생각하는 중」으로 넘어간다.
    """

    def __init__(self, pause):
        self.pause = pause
        self._prev = 0.0         # 앞에 부른 때. 이번 창은 그때부터 지금까지의 소리다
        self._reset()

    def _reset(self):
        self.on = False          # 사람 소리로 쳤나(`voice True` 를 냈나)
        self.asked = False       # `early` 를 냈고 아직 이어 말하지 않았나
        self._start = None       # 지금 이어지는 소리가 시작된 때
        self._last = None        # 그 소리가 마지막으로 난 때
        self._spoke = None       # 말이 마지막으로 난 때. `asked` 뒤의 짧은 소리는 여기 안 든다
        self._part = ""

    def quiet(self, now, voiced):
        """말하다가 조용해진 지 몇 초인가. 말하는 중이 아니면 0 — 엔진이 글을 마저 뽑을 때를 안다."""
        return now - self._spoke if self.on and not voiced else 0.0

    def feed(self, now, voiced, text):
        out, prev, self._prev = [], self._prev, now
        if voiced:
            if self._start is None or prev - self._last > GAP:
                self._start = prev
            self._last = now
            if not self.on:
                if now - self._start < ONSET:
                    return out
                self.on = True
                out.append(("voice", True))
            elif self.asked:
                if now - self._start < RESUME:
                    return out
                self.asked = False
                out.append(("resume",))
            self._spoke = now
        if not self.on:
            return out
        if text and text != self._part:
            self._part = text
            out.append(("part", text))
        quiet = self.quiet(now, voiced)
        if text and quiet >= EARLY and not self.asked:
            self.asked = True
            out.append(("early", text))
        if quiet >= (max(LONG, self.pause) if unfinished(text) else self.pause):
            out.append(("voice", False))
            if text:
                out.append(("end", text))
            self._reset()
        return out

    def cut(self, text):
        """사람이 말이 끝났다고 했다. 조용해지기를 안 기다리고 끝낸다 → 사건들. 말하는 중이 아니었으면 없다."""
        if not self.on:
            return []
        out = [("part", text)] if text and text != self._part else []
        out += [("voice", False)] + ([("end", text)] if text else [])
        self._reset()
        return out


# 잘못 걸려도 0.6초 더 기다릴 뿐이고, 놓치면 생각하며 쉬는 사람을 자른다. 그래서 넉넉하게 건다.
_WORD = {"그리고", "그런데", "근데", "그래서", "그러니까", "그러면", "그럼", "그래도", "아니면", "또", "음", "어", "으음", "그", "저", "그게", "이제", "뭐지"}
_TAIL = re.compile(r"(?:는데|은데|인데|던데|한데|(?<!가)운데"
                   r"|(?:하|되|돼|주|놓|두|이|리|키|시|치|있|없|았|었|였|했|됐|겠|말|가|오|나)고"
                   r"|(?:해|돼|라|아|어|여|려|워|와|가|봐|줘|써|져|켜)서|니까|지만|면서|거나|려고|다가|으면|하면|되면|나면|이면|려면|오면|가면|시면)$")


def unfinished(text):
    """이어 말할 꼴로 끝났나 — 「그리고」 「~는데」 「~하고」 「~해서」 「음」. 물음표로 끝나면 물은 것이다."""
    words = re.sub(r"[^\w\s?]", " ", text).split()
    if not words or words[-1].endswith("?"):
        return False
    return words[-1] in _WORD or bool(_TAIL.search(words[-1]))


_ODD = re.compile(r"[^\x20-\x7e가-힣ㄱ-ㅎㅏ-ㅣ·…%℃]+")


def clean(text):
    """받아쓴 글에서 한글과 로마자가 아닌 글자를 걷는다. 모르는 말을 태국 글자 같은 다른 말로 적거나 같은 글자를 열 번 되풀이할 때가 있다."""
    return " ".join(_ODD.sub(" ", text).split())


def _flat(text):
    return re.sub(r"[\W_]", "", text).lower()


def once(text):
    """두 번 이어 들은 글에서 한 번만 — 「취소해 취소해」 → 「취소해」, 「네네」 → 「네」. 두 쪽이 다르게 들렸으면 뒤쪽을 쓴다(앞을 들은 뒤라 더 맞다)."""
    words = text.split()
    if len(words) > 1:
        return " ".join(words[len(words) // 2:])
    flat = _flat(text)
    mid = len(flat) // 2
    return flat[:mid] if mid and flat[:mid] == flat[mid:] else text


_NUM = re.compile(r"\d\s*[십백천공]|[십백천공]\s*\d")


def better(first, second):
    """같은 말을 두 귀로 들은 글 → 쓸 글. 둘째 귀가 글자를 덜 틀려 그것을 쓰되, 셋은 앞의 것이다.
    앞이 비었는데 둘째가 두 글자 이하면 빈 글로 본다(소음에서도 「네.」 「그 안.」 을 적는다). 둘째가 앞의 절반도 안 되면 뒷말을 잃은 것이고,
    「20십칠 년」 처럼 숫자가 반만 바뀐 글은 뜻이 달라진다."""
    a, b = _flat(first), _flat(second)
    if not a:
        return second if len(b) > 2 else ""
    return first if len(b) * 2 < len(a) or _NUM.search(second) else _spaced(_steady(second, a), first)


def other(first, second):
    """두 귀의 글 가운데 `better` 가 안 고른 것. 글자가 같거나(띄어쓰기와 부호만 다르다), 한 귀만 들었거나, 헛글로 보고 버린 것이면 빈 글이다."""
    a, b = _flat(first), _flat(_steady(second, _flat(first)))
    return "" if not a or not b or a == b else second if _flat(better(first, second)) == a else first


_TWICE = re.compile(r"([가-힣])\1|(?<=[가-힣])(?:는은|은는|를을|을를)")


def _steady(text, like):
    """둘째 귀가 두 번 적은 음절을 한 번으로 — 「좋겠겠어」 「시스템템을」 「일부는은」. 앞의 귀도 그렇게 들었으면(`like` 에 있으면) 사람이 한 말이다."""
    return _TWICE.sub(lambda m: m[0] if m[0] in like else m[0][0], text)


def _spaced(text, like):
    """`text` 의 글자에 `like` 의 띄어쓰기를 입힌다. 둘째 귀는 「통 화가 어떻게 되 는지」 처럼 띄고 앞의 귀는 바르게 띈다. 두 글이 다른 자리는 `text` 그대로다."""
    def cut(s):
        s = " ".join(s.split())
        return [(c, i > 0 and s[i - 1] == " ") for i, c in enumerate(s) if c != " "]
    a, b = cut(text), cut(like)
    gap = [g for _c, g in a]
    for m in difflib.SequenceMatcher(None, [c for c, _g in a], [c for c, _g in b], autojunk=False).get_matching_blocks():
        for k in range(m.size):
            gap[m.a + k] = b[m.b + k][1]
    return "".join(" " * (g and i > 0) + c for i, ((c, _g), g) in enumerate(zip(a, gap)))


def is_echo(heard, spoken):
    """들은 말이 방금 읽어 준 글의 되울림인가 — 두 글자 묶음의 7할이 그 글에 있다. 한 글자면 그 글자가 있나만 본다."""
    h, s = _flat(heard), _flat(spoken)
    if len(h) < 2:
        return bool(h) and h in s
    pairs = [h[i:i + 2] for i in range(len(h) - 1)]
    return sum(p in s for p in pairs) >= 0.7 * len(pairs)


# 말 전체가 취소라는 뜻일 때만 — 가운데 든 「취소」는 일의 이름일 수 있다(「취소 단추 고쳐 줘」). 끝의 「했 액 애 에」는 「취소해」가 그렇게 받아써진 꼴이다.
_CANCEL = re.compile(r"(?:아니야|아니|아|어|음|야|잠깐만|잠깐|잠시만)*"
                     r"(?:(?:방금|지금|아까|맡긴|시킨|말한|한|그|이|저)*(?:거|것|말|일|건)?(?:은|는|를|을|좀|그냥|다시)*)"
                     r"(?:취소(?:해줘요|해주세요|해줘|해요|해|할게요|할게|할래|하자|하세요|합니다|요|했|액|애|에)?)+")


def is_cancel(text):
    """맡긴 말을 거두라는 말인가."""
    return bool(_CANCEL.fullmatch(_flat(text)))


_BACK = re.compile(r"^(?:아|어|음|야)*(?:아니|아냐|잠깐|잠시만|그만)|취소|하지마|하지말|말고")


def takes_back(text):
    """앞에 맡긴 말을 거두거나 고치는 말일 수 있나. 끝까지 못 들은 말에만 쓴다 — 넓게 잡는다."""
    return bool(_BACK.search(_flat(text)))
