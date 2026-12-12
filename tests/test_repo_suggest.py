"""이슈 #20179 판 5 작업 1 — `repo_suggest.py` 제안·어긋남 규칙의 정본.

표는 사이트 설정 `[repo_suggest.<키>]` 에서 읽는다 — 시험은 중립 낱말(`alpha`·`beta` …)로 잰다."""
import os
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import repo_suggest  # noqa: E402
import sitecfg  # noqa: E402
import tracker  # noqa: E402

# 등록 저장소 이름 — 「Alpha」가 「Alpha-lite」 안에 든다(긴 이름 먼저 지워야 두 번 안 센다).
LABELS = {"alpha": "Alpha", "alpha-lite": "Alpha-lite", "gamma": "감마", "delta": "delta-home"}


def _site(monkeypatch, tmp_path, text):
    p = tmp_path / "site.toml"
    p.write_text(text, encoding="utf-8")
    monkeypatch.setenv("WATCHDOG_SITE", str(p))
    sitecfg.reset_for_tests()


@pytest.fixture
def conn():
    c = tracker.connect()
    yield c
    c.close()


# ------------------------------------------------------------------ named

def test_named_longest_label_first_no_double_count():
    assert repo_suggest.named("Alpha-lite 번들 고치기", LABELS) == ["alpha-lite"]


def test_named_collects_several_longest_first():
    assert repo_suggest.named("Alpha 와 Alpha-lite 와 감마", LABELS) == ["alpha-lite", "alpha", "gamma"]


def test_named_none_and_empty_label():
    assert repo_suggest.named("아무 이름도 없는 제목", LABELS) == []
    assert repo_suggest.named("", LABELS) == []
    assert repo_suggest.named("Alpha", {"alpha": ""}) == []   # 빈 이름은 모든 글에 들어 버린다


# ------------------------------------------------------------------ table (사이트 설정)

def test_table_empty_by_default():
    assert repo_suggest.table(LABELS) == {}


def test_table_reads_site_and_drops_unknown_keys(monkeypatch, tmp_path):
    _site(monkeypatch, tmp_path, """
[repo_suggest.alpha]
tags = ["bug", " ui "]
words = ["번들"]

[repo_suggest.none]
tags = ["문의"]

[repo_suggest.ghost]
tags = ["x"]
""")
    t = repo_suggest.table(LABELS)
    assert list(t) == ["alpha", "none"]          # 모르는 키(ghost)는 버리고 `none` 은 늘 안다
    assert t["alpha"] == {"tags": ["bug", "ui"], "words": ["번들"]}
    assert t["none"] == {"tags": ["문의"], "words": []}


def test_table_skips_malformed_entries(monkeypatch, tmp_path):
    _site(monkeypatch, tmp_path, """
[repo_suggest]
gamma = "문자열"

[repo_suggest.alpha]
tags = "bug"
words = ["", 3, "seed"]
""")
    assert repo_suggest.table(LABELS) == {"alpha": {"tags": [], "words": ["seed"]}}


def test_table_empty_rows_dropped(monkeypatch, tmp_path):
    _site(monkeypatch, tmp_path, "[repo_suggest.alpha]\ntags = []\nwords = []\n")
    assert repo_suggest.table(LABELS) == {}


# ------------------------------------------------------------------ suggest

TABLE = {
    "none": {"tags": ["문의"], "words": []},
    "gamma": {"tags": ["감마"], "words": ["라이선스"]},
    "alpha": {"tags": ["ui", "bug"], "words": ["번들", "seed"]},
}


def test_suggest_tag_before_word():
    # 제목에 낱말(번들)이 있어도 꼬리표(감마)가 먼저다
    assert repo_suggest.suggest("감마,x", "번들 고치기", TABLE) == ("gamma", "꼬리표 감마")


def test_suggest_word_when_no_tag():
    assert repo_suggest.suggest("x,y", "seed 데이터 정리", TABLE) == ("alpha", "제목 낱말 「seed」")


def test_suggest_tag_forms_and_order():
    assert repo_suggest.suggest(["bug"], "제목", TABLE) == ("alpha", "꼬리표 bug")
    assert repo_suggest.suggest(" 문의 , ui", "제목", TABLE) == ("none", "꼬리표 문의")   # 표 차례(none 이 먼저)


def test_suggest_word_follows_table_order():
    assert repo_suggest.suggest("", "라이선스 와 번들", TABLE) == ("gamma", "제목 낱말 「라이선스」")


def test_suggest_none_when_nothing_hits_or_empty_table():
    assert repo_suggest.suggest("x", "무관", TABLE) is None
    assert repo_suggest.suggest("문의", "번들", {}) is None
    assert repo_suggest.suggest(None, None, TABLE) is None


def test_suggest_ignores_repo_tags_and_blank_tag():
    assert repo_suggest.suggest("repo:alpha,,", "무관", TABLE) is None


# ------------------------------------------------------------------ mismatch (r1 판단 37)

def test_mismatch_title_names_other_repo():
    # 판단 37 의 #2428 꼴 — 꼬리표는 alpha, 제목은 alpha-lite
    assert repo_suggest.mismatch("alpha", "Alpha-lite 배포 점검", LABELS) == "alpha-lite"


def test_mismatch_tag_repo_in_title_is_fine():
    # 제목에 꼬리표 저장소 이름도 들었으면 어긋남이 아니다(「Alpha 의 감마 연동」)
    assert repo_suggest.mismatch("alpha", "Alpha 의 감마 연동", LABELS) is None
    assert repo_suggest.mismatch("alpha", "아무 이름 없음", LABELS) is None


def test_mismatch_needs_tag_repo():
    assert repo_suggest.mismatch("", "감마 고치기", LABELS) is None
    assert repo_suggest.mismatch(None, "감마 고치기", LABELS) is None


def test_mismatch_does_not_double_count_contained_name():
    # 「Alpha-lite」 안의 「Alpha」 때문에 꼬리표 alpha 가 제목에 든 것으로 읽히면 안 된다
    assert repo_suggest.mismatch("alpha", "Alpha-lite 만", LABELS) == "alpha-lite"
    assert repo_suggest.mismatch("alpha-lite", "Alpha-lite 만", LABELS) is None


def test_mismatch_first_other_is_longest_label():
    assert repo_suggest.mismatch("delta", "Alpha 와 Alpha-lite", LABELS) == "alpha-lite"


def test_mismatch_confirmed_is_excluded():
    # 판단 37 의 #2008·#2007 꼴 — 「맞다」로 닫은 것은 뺀다
    assert repo_suggest.mismatch("alpha", "감마 점검", LABELS) == "gamma"
    assert repo_suggest.mismatch("alpha", "감마 점검", LABELS, confirmed=True) is None


# ------------------------------------------------------------------ 「맞다」 로그 줄 (갈림길 2)

def test_confirm_line_shape():
    assert repo_suggest.CONFIRM_PREFIX == "[저장소 확인]"
    assert repo_suggest.confirm_text("관제소") == "[저장소 확인] 관제소 맞다"


def test_confirmed_ids_reads_issue_log(conn):
    a = tracker.create(conn, "a", size="S")
    b = tracker.create(conn, "b", size="S")
    c = tracker.create(conn, "c", size="S")
    tracker.add_log(conn, a, repo_suggest.confirm_text("alpha"))
    tracker.add_log(conn, b, "[저장소 확인] 이건 맞다 아님")             # 꼴이 다른 줄은 센 줄이 아니다
    tracker.add_log(conn, c, "[저장소] 알파 → 감마 — 정리 칸")           # 고른 로그와 다르다
    assert repo_suggest.confirmed_ids(conn, [a, b, c]) == {a: {"alpha"}}
    assert repo_suggest.confirmed_ids(conn, []) == {}


def test_has_confirm_by_value(conn):
    a = tracker.create(conn, "a", size="S")
    tracker.add_log(conn, a, repo_suggest.confirm_text("alpha"))
    assert repo_suggest.has_confirm(conn, a) is True
    assert repo_suggest.has_confirm(conn, a, "alpha") is True
    # 꼬리표가 다른 저장소로 바뀐 뒤엔 옛 「맞다」가 새 어긋남을 가리지 않는다
    assert repo_suggest.has_confirm(conn, a, "gamma") is False
    assert repo_suggest.has_confirm(conn, a + 99) is False


# ------------------------------------------------------------------ 목록용 한 번에 읽기

def test_facts_suggest_for_untagged_and_mismatch_for_tagged(monkeypatch, tmp_path, conn):
    _site(monkeypatch, tmp_path, '[repo_suggest.alpha]\ntags = ["bug"]\n[repo_suggest.none]\nwords = ["문의"]\n')
    a = tracker.create(conn, "아무 제목", size="S", tags="bug")                 # 꼬리표 낱말 → 제안
    b = tracker.create(conn, "고객 문의 정리", size="S")                         # 제목 낱말 → 제안 「저장소 없음」
    c = tracker.create(conn, "감마 점검", size="S", tags="repo:alpha")          # 꼬리표 alpha, 제목은 감마 → 어긋남
    d = tracker.create(conn, "감마 확인", size="S", tags="repo:alpha")          # 같은 꼴이지만 「맞다」로 닫음
    e = tracker.create(conn, "Alpha 감마", size="S", tags="repo:alpha")         # 제목에 꼬리표 저장소도 있다 → 어긋남 아님
    tracker.add_log(conn, d, repo_suggest.confirm_text("alpha"))
    got = repo_suggest.facts(conn, [a, b, c, d, e, e + 99], labels=LABELS)
    assert got[a] == {"tag": "", "sug": ("alpha", "꼬리표 bug"), "mis": ""}
    assert got[b]["sug"] == ("none", "제목 낱말 「문의」")
    assert got[c] == {"tag": "alpha", "sug": None, "mis": "gamma"}
    assert got[d]["mis"] == "" and got[e]["mis"] == ""
    assert e + 99 not in got and repo_suggest.facts(conn, [], labels=LABELS) == {}


def test_facts_old_confirm_does_not_hide_a_new_mismatch(conn):
    a = tracker.create(conn, "감마 점검", size="S", tags="repo:delta")
    tracker.add_log(conn, a, repo_suggest.confirm_text("alpha"))                # 꼬리표가 바뀌기 전의 「맞다」
    assert repo_suggest.facts(conn, [a], labels=LABELS)[a]["mis"] == "gamma"
