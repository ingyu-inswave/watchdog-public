"""없앤 상태별 목록의 옛 주소 표(이슈 #20619 작업 7, `absorb-decisions.md` 6절) — 순수 함수와 두 부르는 곳."""
import urllib.parse

import pytest

import flow_view
import issues
import oldissues
import tracker

Q = urllib.parse.quote
TABLE = [
    ("archived=1", "/issues?view=made&archived=1"),
    ("archived=1&state=hold&tag=x", "/issues?view=made&archived=1"),
    ("owner=none", "/delegate"),
    ("owner=none&state=open", "/delegate"),
    ("owner=me", "/issues?t=mine"),
    ("owner=claude", "/issues?t=work"),
    ("owner=claude&state=hold", "/issues?t=work"),
    ("tag=" + Q("위임대기"), "/delegate"),
    ("tag=" + Q("위임대기") + "&q=12", "/delegate?q=12"),
    ("tag=" + Q("정리자:사람"), "/delegate"),
    ("tag=" + Q("정리자:제안"), "/delegate"),
    ("tag=repo:edge", "/issues?t=work&repo=edge"),
    ("view=list&tag=repo%3Aedge", "/issues?t=work&repo=edge"),
    ("tag=repo:edge&repo=watchdog", "/issues?t=work&repo=edge"),
    ("tag=repo:edge&state=hold", "/issues?view=made&state=hold&repo=edge"),
    *((f"state={s}", f"/issues?view=made&state={s}") for s in ("open", "doing", "resv", "hold", "pend", "done")),
    ("state=hold&kind=dated", "/issues?view=made&state=hold"),
    ("tag=ux", "/issues?t=work&nx=gone-tag"),
    ("kind=dated", "/issues?t=work&nx=gone-kind"),
    ("project=3", "/issues?t=work&nx=gone-project"),
    ("team=mine", "/issues?t=work&nx=gone-team"),
    ("req=1", "/issues?t=work&nx=gone-req"),
    ("merge=1", "/issues?t=work&nx=gone-merge"),
    ("expand=1", "/issues?t=work"),
    ("view=list", "/issues?t=work"),
    ("view=board", "/issues?t=work"),
    ("state=nope", "/issues?t=work"),
    ("zzz=1", "/issues?t=work"),
    ("view=list&t=mine", "/issues?t=work"),
    ("state=open&frag=rows", "/issues?view=made&state=open"),
    ("view=list&frag=rows", "/issues?t=work"),
    # 이어 싣는 것
    ("view=list&q=%EA%B0%80%20b&asked=1&repo=edge&chrome=0&added=7", "/issues?t=work&q=%EA%B0%80%20b&asked=1&repo=edge&added=7&chrome=0"),
    ("archived=1&desk=0", "/issues?view=made&archived=1&desk=0"),
    ("view=list&wdslot=1", "/issues?t=work&wdslot=1"),
    ("view=list&stage=1", "/issues?t=work&stage=1"),
]
NEW = ["", "q=a", "asked=1", "repo=edge", "chrome=0", "chrome=0&secwin=1", "added=3", "t=mine", "t=work&q=a", "nx=refused",
       "nx=gone-tag&t=work", "wdslot=1", "desk=0", "stage=1&stagehist=1", "fwd=3-2000003", "view=made&state=open", "view=made&archived=1",
       "view=chains", "view=chains&state=open", "state=&tag=&q=", "view="]


@pytest.mark.parametrize("old,new", TABLE)
def test_old_address_table(old, new):
    assert oldissues.new_loc(old) == new


@pytest.mark.parametrize("qs", NEW)
def test_living_addresses_are_not_old(qs):
    assert oldissues.new_loc(qs) is None


@pytest.mark.parametrize("old,_new", TABLE)
def test_one_hop_only(old, _new):
    """간 곳이 다시 옛 주소가 아니다 — 302 가 한 번이다. 응답이 덧붙이는 표지(칸·조수 창·범위·넘김)가 실려도 같다."""
    path, _, qs = oldissues.new_loc(old).partition("?")
    if path == "/issues":
        assert oldissues.new_loc(qs) is None
        assert oldissues.new_loc(qs + "&wdslot=1&wdstage=1&wdiw=1&chrome=0&secwin=1&repo=edge&fwd=1-2") is None


def test_states_are_the_made_chips():
    assert set(oldissues.STATES) == set(tracker.MADE_STATES) - {"arch"}


def test_gone_words_have_a_fixed_toast_and_never_echo_the_query():
    for _key, word, text in oldissues.GONE:
        assert flow_view.NX_TOAST[word] == text
        assert text.endswith("없앴다 — 거르지 않은 목록이다")
    assert "%3Cscript" not in oldissues.new_loc("tag=%3Cscript%3E")


@pytest.mark.parametrize("old,new", TABLE)
def test_safe_back_uses_the_same_table(old, new):
    raw = "/issues?" + old
    want = new if ":" not in old else "/issues"        # `:` 은 돌아올 주소의 문자 집합 밖이라 종전대로 접힌다
    assert issues.safe_back(raw) == want


@pytest.mark.parametrize("qs", [q for q in NEW if q])
def test_safe_back_leaves_living_addresses(qs):
    assert issues.safe_back("/issues?" + qs) == "/issues?" + qs
