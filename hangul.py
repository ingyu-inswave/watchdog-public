"""두벌식 자판 변환·초성(이슈 #1409 T2, 설계 4.3 「한국어」, UX 결정 14·50·60).

순수 함수만 둔다(입출력 없음). 질의는 `searchq.nfkc_keep_jamo` 를 지난 꼴로 오지만(호환 자모
U+3131~318E 그대로 — 결정 60), NFKC 를 다 지나 첫소리·가운뎃소리 자모(U+1100~)로 바뀐 글자도
같은 낱자로 읽는다.
"""
import unicodedata

_KEYS = "qwertyuiopasdfghjklzxcvbnm"
_JAMO = "ㅂㅈㄷㄱㅅㅛㅕㅑㅐㅔㅁㄴㅇㄹㅎㅗㅓㅏㅣㅋㅌㅊㅍㅠㅜㅡ"
KEY2JAMO = dict(zip(_KEYS, _JAMO))
KEY2JAMO.update({"Q": "ㅃ", "W": "ㅉ", "E": "ㄸ", "R": "ㄲ", "T": "ㅆ", "O": "ㅒ", "P": "ㅖ"})
JAMO2KEY = {v: k for k, v in KEY2JAMO.items()}

CHO = "ㄱㄲㄴㄷㄸㄹㅁㅂㅃㅅㅆㅇㅈㅉㅊㅋㅌㅍㅎ"
JUNG = "ㅏㅐㅑㅒㅓㅔㅕㅖㅗㅘㅙㅚㅛㅜㅝㅞㅟㅠㅡㅢㅣ"
JONG = ("", "ㄱ", "ㄲ", "ㄳ", "ㄴ", "ㄵ", "ㄶ", "ㄷ", "ㄹ", "ㄺ", "ㄻ", "ㄼ", "ㄽ", "ㄾ", "ㄿ", "ㅀ", "ㅁ",
        "ㅂ", "ㅄ", "ㅅ", "ㅆ", "ㅇ", "ㅈ", "ㅊ", "ㅋ", "ㅌ", "ㅍ", "ㅎ")
_JONG_IX = {j: i for i, j in enumerate(JONG) if j}
# 겹낱자 → 두 낱자(겹모음·겹받침). 쌍자음(ㄲ 등)은 Shift 글쇠 하나라 여기 없다.
SPLIT = {"ㅘ": "ㅗㅏ", "ㅙ": "ㅗㅐ", "ㅚ": "ㅗㅣ", "ㅝ": "ㅜㅓ", "ㅞ": "ㅜㅔ", "ㅟ": "ㅜㅣ", "ㅢ": "ㅡㅣ",
         "ㄳ": "ㄱㅅ", "ㄵ": "ㄴㅈ", "ㄶ": "ㄴㅎ", "ㄺ": "ㄹㄱ", "ㄻ": "ㄹㅁ", "ㄼ": "ㄹㅂ", "ㄽ": "ㄹㅅ",
         "ㄾ": "ㄹㅌ", "ㄿ": "ㄹㅍ", "ㅀ": "ㄹㅎ", "ㅄ": "ㅂㅅ"}
_JOIN_VOWEL = {SPLIT[v]: v for v in SPLIT if v in JUNG}
_JOIN_JONG = {SPLIT[j]: j for j in SPLIT if j in _JONG_IX}

_S0, _S1 = 0xAC00, 0xD7A3
# NFKC 를 다 지난 자모(U+1100~) → 호환 자모. NFKC 가 호환 자모를 그 자리로 보내는 짝을 거꾸로 쓴다.
_CONJ2COMPAT = {}
for _o in range(0x3131, 0x318F):
    _c = chr(_o)
    _n = unicodedata.normalize("NFKC", _c)
    if _n != _c and len(_n) == 1:
        _CONJ2COMPAT.setdefault(_n, _c)
del _o, _c, _n


def _is_syllable(ch):
    return _S0 <= ord(ch) <= _S1


def _is_compat_jamo(ch):
    return 0x3131 <= ord(ch) <= 0x318E


def to_keys(s):
    """한글(음절·낱자) → 두벌식 영문 글쇠. `ㅇㄷㅍ`→`dev`, `핀`→`vls`, `ㅡ58`→`m58`.
    쌍자음은 Shift(대문자), 겹모음·겹받침은 두 글쇠. 그 밖의 글자는 그대로."""
    out = []
    for ch in s:
        ch = _CONJ2COMPAT.get(ch, ch)
        if _is_syllable(ch):
            o = ord(ch) - _S0
            parts = (CHO[o // 588], JUNG[(o % 588) // 28], JONG[o % 28])
        else:
            parts = (ch,)
        for p in parts:
            for j in SPLIT.get(p, p):
                out.append(JAMO2KEY.get(j, j))
    return "".join(out)


def _jamo_of(c):
    j = KEY2JAMO.get(c)
    if j is None and "A" <= c <= "Z":
        j = KEY2JAMO.get(c.lower())      # 쌍자음 없는 글쇠의 Shift 는 같은 낱자
    return j or c


def to_hangul(s):
    """영문 글쇠 → 두벌식 한글 조립. `vls`→`핀`, `rjator`→`검색`, `dlfrdj`→`읽어`.

    자음+모음에서 음절을 열고, 이어지는 모음은 겹모음으로 합친다. 받침은 다음 글자가 모음이면
    다음 음절의 첫소리로 넘기고, 두 자음이 겹받침을 이루면(뒤 자음 다음이 모음이 아닐 때) 합친다.
    모음 없이 남은 자음·자판 밖 글자는 그대로 둔다."""
    jam = [_jamo_of(c) for c in s]
    n = len(jam)

    def vowel(k):
        return k < n and jam[k] in JUNG

    out = []
    i = 0
    while i < n:
        c = jam[i]
        if c in CHO and vowel(i + 1):
            v = jam[i + 1]
            i += 2
            if i < n and (v + jam[i]) in _JOIN_VOWEL:
                v = _JOIN_VOWEL[v + jam[i]]
                i += 1
            t = ""
            if i < n and jam[i] in _JONG_IX and not vowel(i + 1):
                t = jam[i]
                i += 1
                if i < n and (t + jam[i]) in _JOIN_JONG and not vowel(i + 1):
                    t = _JOIN_JONG[t + jam[i]]
                    i += 1
            out.append(chr(_S0 + CHO.index(c) * 588 + JUNG.index(v) * 28 + (_JONG_IX[t] if t else 0)))
        elif c in JUNG:
            if i + 1 < n and (c + jam[i + 1]) in _JOIN_VOWEL:
                out.append(_JOIN_VOWEL[c + jam[i + 1]])
                i += 2
            else:
                out.append(c)
                i += 1
        else:
            out.append(c)
            i += 1
    return "".join(out)


def _has_hangul(s):
    return any(_is_syllable(c) or _is_compat_jamo(c) for c in s)


def layout_alternates(q):
    """잘못 친 자판의 바꾼 말 목록(결정 14). 원 질의는 넣지 않는다, 중복 없음.

    ① 한글 낱자가 든 입력 → 영문 자판으로
    ② 앞 낱자 하나 + 영문(`ㅎwtopmanager`) → 그 낱자를 뺀 말
    ③ 2~12자 영문 소문자 → 한글 자판으로(바꾼 말에 한글이 생길 때만)"""
    q = (q or "").strip()
    if not q:
        return []
    out = []
    qn = "".join(_CONJ2COMPAT.get(c, c) for c in q)
    if any(_is_compat_jamo(c) for c in qn):
        out.append(to_keys(qn))
        rest = qn[1:]
        if (_is_compat_jamo(qn[0]) and rest and rest.isascii()
                and any(c.isalpha() for c in rest) and not _has_hangul(rest)):
            out.append(rest)
    elif 2 <= len(q) <= 12 and q.isascii() and q.isalpha() and q.islower():
        h = to_hangul(q)
        if _has_hangul(h):
            out.append(h)
    seen = {q}
    res = []
    for a in out:
        if a and a not in seen:
            seen.add(a)
            res.append(a)
    return res


def chosung(s):
    """음절 → 초성 낱자. 다른 글자는 그대로(`합격선`→`ㅎㄱㅅ`)."""
    out = []
    for ch in s:
        if _is_syllable(ch):
            out.append(CHO[(ord(ch) - _S0) // 588])
        else:
            out.append(ch)
    return "".join(out)


def is_chosung_query(q):
    """자음 낱자(U+3131~314E) 2개 이상으로만 된 질의인가(결정 50, X1)."""
    q = "".join(_CONJ2COMPAT.get(c, c) for c in (q or "").strip())
    return len(q) >= 2 and all(0x3131 <= ord(c) <= 0x314E for c in q)
