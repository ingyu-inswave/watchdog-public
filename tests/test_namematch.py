"""namematch — 이름 매처(이슈 #1409 T1, 설계 4.3, UX 결정 12·49·51·53·54).

등급 0~5 는 `match`, 6(한두 글자 다름)은 `fuzzy` 가 낸다.
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import namematch  # noqa: E402


def _m(q, name, path=""):
    return namematch.match(namematch.parse(q), name, path or name)


def _grade(q, name, path=""):
    r = _m(q, name, path)
    return None if r is None else r[0]


def test_grades_follow_decision_12():
    # 같은 질의 `Emit` 에 0~5 각 등급 이름 한 벌씩
    assert _grade("Emit", "emit") == 0
    assert _grade("Emit", "EmitterService") == 1
    assert _grade("Emit", "EdgeMonitorIdTask") == 2       # E·M·I·T 낱말 머리 잇기
    assert _grade("Emit", "ClusterEmitter") == 3          # 낱말 머리에서 포함
    assert _grade("Emit", "Remitter") == 4                # 낱말 속
    assert _grade("Emit", "Foo.java", "src/emit/Foo.java") == 5   # 경로만
    assert _grade("Emit", "Foo.java", "src/bar/Foo.java") is None


def test_match_returns_spans_in_name():
    grade, gap, spans = _m("SMSC", "StartManagerSpringConfig")
    assert [("StartManagerSpringConfig"[a:b]) for a, b in spans] == ["S", "M", "S", "C"]
    grade, gap, spans = _m("Emitter", "ClusterEmitterService")
    assert spans == ((7, 14),)


def test_inner_uppercase_matches_humps_only():
    assert _m("CSES", "ClusterSseEmitterService") is not None
    assert _m("CSES", "clearSession") is None
    # 질의가 소문자면 대소문자 무시 그대로
    assert _m("cses", "clearSession") is not None
    # 이름 쪽도 대문자면 머리가 아니어도 맞는다(약어 이름)
    assert _grade("SMSC", "SMSCHandler") == 1


def test_hump_abbreviations():
    assert _grade("SMSC", "StartManagerSpringConfig") == 2
    assert _grade("ELC", "EdgeLogController") == 2
    assert _grade("elc", "edge-log-controller.js") == 2
    a = _m("CSE", "ClusterSseEmitterService")
    b = _m("CSE", "CacheStoreMapEntry")            # Map 하나를 건너뛴다
    assert a[0] == b[0] == 2
    assert a[1] == 0 and b[1] == 1
    assert (a[0], a[1]) < (b[0], b[1])
    # 프로토타입 오순위의 원인 — 낱말 속 c 와 머리 아닌 e 로 맞던 이름
    assert _m("CSE", "ElasticsearchConnectionSettings") is None


def test_separators_kept_and_path_tail_exact():
    nq = namematch.parse("2026-10-06-180207/summary.json")
    assert nq.words == ("2026-10-06-180207/summary.json",)
    path = "evidence/2026-10-06-180207/summary.json"
    assert namematch.match(nq, "summary.json", path)[0] == 0
    nq2 = namematch.parse("2026-10-06-180207/summ")
    assert namematch.match(nq2, "summary.json", path)[0] == 1
    assert namematch.match(nq2, "summary.json", "x/2026-10-06-180207/other.json") is None
    assert namematch.parse("kit-roundtrip.mp4").words == ("kit-roundtrip.mp4",)
    assert _grade("kit-roundtrip.mp4", "kit-roundtrip.mp4") == 0


def test_glob_reads_star_in_names_only():
    nq = namematch.parse("arch*png")
    assert nq.glob is True
    assert namematch.match(nq, "tone-arch.png", "x/tone-arch.png") is not None
    assert namematch.match(nq, "ARCH-diagram.PNG", "x/ARCH-diagram.PNG") is not None
    assert namematch.match(nq, "arch.txt", "x/arch.txt") is None
    assert namematch.parse("arch png").glob is False
    # `*` 밖 글자는 글자 그대로 — `[`·`?` 가 문자 집합이 되지 않는다
    assert namematch.match(namematch.parse("a[1]*"), "a[1]b", "a[1]b") is not None
    assert namematch.match(namematch.parse("a?*"), "ab", "ab") is None


def test_line_suffix_forms():
    nq = namematch.parse("StartManagerSpringConfig.java:40")
    assert nq.words == ("StartManagerSpringConfig.java",) and nq.line == 40
    nq = namematch.parse("X#L40")
    assert nq.words == ("X",) and nq.line == 40
    nq = namematch.parse("a:b")
    assert nq.words == ("a:b",) and nq.line is None
    nq = namematch.parse("  Foo bar.py:7 ")
    assert nq.words == ("Foo", "bar.py") and nq.line == 7 and nq.raw == "  Foo bar.py:7 "
    assert _grade("StartManagerSpringConfig.java:40", "StartManagerSpringConfig.java") == 0


def test_multi_word_uses_worst_grade():
    assert _grade("cluster emit", "ClusterEmitterService") == 3
    assert _grade("cluster zzz", "ClusterEmitterService") is None
    assert _grade("emitter cluster", "ClusterEmitterService") == 3   # 낱말 순서 무관
    # 낱말들이 이름 전체와 같으면 0
    assert _grade("arch png", "arch.png") == 0
    assert _grade("", "anything") is None


def test_typo_only_with_thresholds():
    nq = namematch.parse("StartMangerSpringConfig")
    assert namematch.match(nq, "StartManagerSpringConfig", "x") is None   # 오타는 match 가 아니다
    assert namematch.fuzzy(nq, "StartManagerSpringConfig") == 1
    assert namematch.fuzzy(nq, "StartManagerSpringConfig.java") == 1      # 확장자 뗀 줄기
    assert namematch.fuzzy(namematch.parse("Strt"), "Start") is None      # 4자는 퍼지 없음
    assert namematch.fuzzy(namematch.parse("Clstr"), "Cluster") is None   # 5~9자는 거리 1까지
    assert namematch.fuzzy(namematch.parse("Clustr"), "Cluster") == 1
    assert namematch.fuzzy(namematch.parse("StrtMangerSpringConfig"), "StartManagerSpringConfig") == 2
    assert namematch.fuzzy(namematch.parse("Cluster"), "Cluster") is None  # 같으면 오타 아님
    # 이웃 글자 바꿈은 거리 1(Damerau)
    assert namematch.fuzzy(namematch.parse("Cluetsr"), "Cluster") is None
    assert namematch.fuzzy(namematch.parse("Clsuter"), "Cluster") == 1


def test_mask_is_letter_set_superset_check():
    m = namematch.mask
    assert m("abc") == m("CBA") == m("aabbcc")
    assert m("ab") & m("xaby") == m("ab")
    assert m("az") & m("ab") != m("az")
    assert m("검색") & m("검색기") == m("검색")
    assert m("") == 0
