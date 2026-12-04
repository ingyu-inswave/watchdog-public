"""hangul — 두벌식 자판 변환·초성(이슈 #1409 T2, 설계 4.3 「한국어」, UX 결정 14·50·60)."""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import hangul  # noqa: E402
import searchq  # noqa: E402


def test_to_keys():
    assert hangul.to_keys("ㅇㄷㅍ") == "dev"
    assert hangul.to_keys("ㅡ58") == "m58"
    assert hangul.to_keys("핀") == "vls"
    assert hangul.to_keys("검색") == "rjator"
    assert hangul.to_keys("확인") == "ghkrdls"
    assert hangul.to_keys("닭") == "ekfr"           # 겹받침은 두 글쇠
    assert hangul.to_keys("빨래") == "Qkffo"         # 쌍자음은 Shift
    assert hangul.to_keys("ㅎwtopmanager") == "gwtopmanager"


def test_to_hangul():
    assert hangul.to_hangul("vls") == "핀"
    assert hangul.to_hangul("rjator") == "검색"
    assert hangul.to_hangul("ghkrdls") == "확인"
    assert hangul.to_hangul("dlfrdj") == "읽어"       # 겹받침 뒤 모음이면 뒷 자음이 다음 음절로
    assert hangul.to_hangul("dlfrj") == "일거"
    assert hangul.to_hangul("ekfr") == "닭"
    assert hangul.to_hangul("Qkffo") == "빨래"        # Shift 쌍자음
    assert hangul.to_hangul("Rhc") == "꽃"            # 끝 자음은 받침
    assert hangul.to_hangul("ehE") == "도ㄸ"          # 받침이 될 수 없는 쌍자음은 낱자
    assert hangul.to_hangul("dev") == "ㅇㄷㅍ"         # 모음이 없으면 낱자 그대로
    assert hangul.to_hangul("EMf") == "뜰"            # 쌍자음 없는 대문자는 소문자 자리
    assert hangul.to_hangul("ab-c") == "뮤-ㅊ"         # 자판 밖 글자는 그대로, 음절을 끊는다
    for w in ("검색", "확인", "읽어", "빨래", "닭", "앉아"):
        assert hangul.to_hangul(hangul.to_keys(w)) == w


def test_layout_alternates_rules():
    assert hangul.layout_alternates("ㅇㄷㅍ") == ["dev"]
    alts = hangul.layout_alternates("ㅎwtopmanager")
    assert "wtopmanager" in alts and "gwtopmanager" in alts
    assert hangul.layout_alternates("vls") == ["핀"]
    assert hangul.layout_alternates("rjator") == ["검색"]
    assert hangul.layout_alternates("abcdefghijkl")             # 12자는 바꾼다
    assert hangul.layout_alternates("abcdefghijklm") == []      # 13자 영문은 한글로 안 바꿈
    assert hangul.layout_alternates("Vls") == []                # 대문자 섞인 영문은 안 바꿈
    assert hangul.layout_alternates("v") == []                  # 1자는 안 바꿈
    assert hangul.layout_alternates("vls1") == []               # 영문 소문자만
    assert hangul.layout_alternates("검색") == []               # 낱자 없는 한글은 그대로
    assert hangul.layout_alternates("") == []


def test_chosung():
    assert hangul.chosung("합격선") == "ㅎㄱㅅ"
    assert hangul.chosung("이슈 #12 합격") == "ㅇㅅ #12 ㅎㄱ"
    assert hangul.chosung("abc") == "abc"


def test_is_chosung_query():
    assert hangul.is_chosung_query("ㅎㄱㅅ")
    assert hangul.is_chosung_query("ㅎㄱ")
    assert not hangul.is_chosung_query("ㅎ")            # 2개 이상
    assert not hangul.is_chosung_query("ㅎㅏ")          # 모음이 들면 아님
    assert not hangul.is_chosung_query("ㅎㄱa")
    assert not hangul.is_chosung_query("합격")
    assert not hangul.is_chosung_query("")


def test_compat_jamo_survive_normalization():
    for q in ("ㅇㄷㅍ", "ㅎㄱㅅ", "ㅡ58"):
        n = searchq.nfkc_keep_jamo(q)
        assert n == q
    assert hangul.to_keys(searchq.nfkc_keep_jamo("ㅇㄷㅍ")) == "dev"
    assert hangul.is_chosung_query(searchq.nfkc_keep_jamo("ㅎㄱㅅ"))
    # 이미 NFKC 를 다 지난(첫소리 자모로 바뀐) 입력도 같은 글쇠로 읽는다
    import unicodedata
    assert hangul.to_keys(unicodedata.normalize("NFKC", "ㅇㄷㅍ")) == "dev"
