"""이슈 #20571 — 물음별 볼 것(`볼 것 <N>:`)이 그 물음 머리에 서고, 파일을 말하면서 자료 링크가 없는 결정을 거절한다."""
import json
import re

import pytest

import config
import decision_panel
import decisions
import tracker
import ui

DOC = "https://console.example/code/edge/b/blob/docs/x-design.md"
MOCK = "https://console.example/files/mock.html"
QS = ("1) 승인: 이대로 승인 — 머지한다 (권장) / 고칠 곳을 적는다 — 다시 묻는다",
      "2) 숫자 로그 화면 모양: 시안대로 — 만든다 (권장) / 고칠 점을 적는다 — 다시 보인다",
      "3) 도구 이름: 짧게 — 화면에 짧은 이름이 선다 (권장) / 길게 — 원래 이름이 선다",
      "4) 권한 범위: 읽기만 — 쓰기 도구를 뺀다 (권장) / 쓰기도 — 쓰기 도구를 넣는다",
      "5) 기록 남기기: 남긴다 — 호출마다 줄이 선다 (권장) / 안 남긴다 — 기록이 없다")


def _bundle(*see, bg="도구 화면 설계서를 고쳐 다시 올린다", title="MCP 웹 화면 설계서 2회차 승인"):
    """#2580.6 꼴 — 물음 다섯짜리 승인 묶음."""
    return (f"[결정 필요] {title} — " + " — ".join([bg, *see]) + " — " + " · ".join(QS)
            + " · 기본값(답 없으면): 없음 — 기다린다")


def _plain(*see, title="머지 검사 순서", bg="같은 검사가 두 번 돌아 머지가 늦다", opt="앞으로 옮긴다 — 한 번만 돈다"):
    return (f"[결정 필요] {title} — " + " — ".join([bg, *see])
            + f" — 1) {opt} 2) 그대로 둔다 — 두 번 돈다 · 기본값(답 없으면): 1 · 시간이 준다")


ALL_Q = tuple(f"볼 것 {n}: {n}번 절 {DOC}#L{n}20" for n in (2, 3, 4, 5))


def _row(text):
    d = tracker.parse_decision(text)
    return {"id": 6, "issue_id": 2580, "seq": 6, "body": text, "title": d["title"],
            "options": json.dumps(d["options"], ensure_ascii=False), "default_opt": d["default_opt"],
            "default_note": d["default_note"], "deferred_at": None, "log_id": None, "state": "open",
            "created": "2026-12-21T10:00:00"}


# ── 읽기 ─────────────────────────────────────────────────────────────────

def test_ctx_fields_keeps_shape_and_q_variant_splits_by_number():
    text = f"목적: 화면을 고친다 — 볼 것 2: 로그 절 {DOC}#L20 — 까닭 한 줄 — 볼 것: 설계서 {DOC} — 볼 것 2 : 시안 {MOCK}"
    assert decisions.ctx_fields(text) == ("화면을 고친다", [("로그 절", DOC + "#L20"), ("설계서", DOC), ("시안", MOCK)],
                                          "까닭 한 줄")
    assert decisions.ctx_fields_q(text, {1, 2}) == ("화면을 고친다", [("설계서", DOC)],
                                            {2: [("로그 절", DOC + "#L20"), ("시안", MOCK)]}, "까닭 한 줄")
    assert decisions.ctx_fields_q("옛 배경 — 볼 것 123: 셋째 /a/b") == ("", [], {}, "옛 배경 — 볼 것 123: 셋째 /a/b")


def test_numbered_line_with_several_links_splits_too():
    see_q = decisions.ctx_fields_q(f"볼 것 3: 절 {DOC}#L3, 시안 {MOCK}", {3})[2]
    assert see_q == {3: [("절", DOC + "#L3"), ("시안", MOCK)]}


def test_parse_bundle_still_reads_five_questions():
    b = decisions.parse_bundle(_row(_bundle(f"볼 것: 설계서 {DOC}", *ALL_Q)))
    assert [s["n"] for s in b["subs"]] == [1, 2, 3, 4, 5]
    assert all(len(s["opts"]) == 2 for s in b["subs"])


def test_model_splits_bundle_links_and_keeps_plain_order():
    m = decisions.decision_model(_row(_bundle(ALL_Q[1], f"볼 것: 설계서 {DOC}", f"볼 것 9: 없는 물음 {MOCK}")))
    assert m["see_q"] == {3: [("3번 절", DOC + "#L320")]}
    assert m["see"] == [("설계서", DOC), ("없는 물음", MOCK)]        # 물음 없는 번호의 링크도 화면에서 사라지지 않는다
    assert m["pre"] == "도구 화면 설계서를 고쳐 다시 올린다"
    p = decisions.decision_model(_row(_plain(f"볼 것 2: 뒤 {MOCK}", f"볼 것: 앞 {DOC}#L1")))
    assert p["see"] == [("뒤", MOCK), ("앞", DOC + "#L1")] and p["see_q"] == {}


# ── 화면 ─────────────────────────────────────────────────────────────────

LINK3 = f'<a href="{DOC}#L320" target="_blank" rel="noopener">'


def _between(h, a, b):
    i = h.index(a)
    return h[i:h.index(b, i)]


def test_decision_screen_puts_link_in_its_question_head(monkeypatch):
    monkeypatch.setattr("settle.foldable", lambda *_a: [])      # 갈림길을 접지 않는 카드 — 접는 카드는 test_settle_bundle.py
    h = decisions.decision_area("tok", 2580, [_row(_bundle(f"볼 것: 설계서 {DOC}", *ALL_Q))], on=False)
    head = _between(h, '<div class="sub-l">3) 도구 이름', 'role="radiogroup"')
    assert LINK3 in head and "open_in_new" in head and "<span>3번 절</span>" in head
    # 물음 안에 하나, 물음을 접어 둔 카드 머리에 「3) 라벨」 하나 — 「세션이 남긴 원문」 접이의 주소는 아이콘이 없다
    assert h.count(LINK3 + ui.icon("open_in_new")) == 2 and h.index("<span>3) 3번 절</span>") < h.index('class="more"')
    assert 'class="dsee' not in _between(h, '<div class="sub-l">1) 승인', 'role="radiogroup"')


def test_talk_card_and_sheet_put_link_under_its_question_name():
    row = _row(_bundle(f"볼 것: 설계서 {DOC}", *ALL_Q))
    sheet = decision_panel._block(row, decision_panel.model(row), 2580, [], False)
    q3 = _between(sheet, "<legend>도구 이름</legend>", "</fieldset>")
    assert LINK3 in q3 and q3.index(LINK3) < q3.index("<input")
    assert sheet.count(LINK3) == 1


def test_talk_card_legend_text_stays_the_question_name():
    """`deccard.js` 가 legend 글을 나갈 답 줄에 쓴다 — 링크는 legend 뒤에 선다."""
    row = _row(_bundle(*ALL_Q))
    h = _card(row)
    q3 = _between(h, "<legend>3) 도구 이름</legend>", "</fieldset>")
    assert LINK3 in q3 and q3.index(LINK3) < q3.index('class="dc-opts"')


def _card(row):
    return decision_panel.talk_card("T", {"id": 2580, "title": "도구 화면"}, [row])


def test_question_links_take_the_base_path(monkeypatch):
    monkeypatch.setattr(config, "BASE_PATH", "/wd")
    row = _row(_bundle("볼 것 3: 절 /code/edge/b/blob/docs/x-design.md#L3"))
    want = '<a href="/wd/code/edge/b/blob/docs/x-design.md#L3"'
    assert want in decisions.decision_area("tok", 2580, [row], on=False) and want in _card(row)


def test_sheet_first_url_line_is_not_repeated_when_only_question_links():
    row = _row(_bundle(*ALL_Q))
    assert "열기 — 새 탭" not in decision_panel._what(row, decision_panel.model(row), 2580, [])


# ── 거절 ─────────────────────────────────────────────────────────────────

def test_bundle_with_design_link_needs_a_link_per_question():
    problems = decisions.lint_decision(_bundle(f"볼 것: 설계서 {DOC}"))
    assert len(problems) == 4, problems
    for n, p in zip((2, 3, 4, 5), problems):
        assert f"볼 것 {n}: <라벨> <주소>#L<줄>" in p and "esq-view <파일 경로>:<줄>" in p


def test_bundle_with_every_question_linked_passes():
    assert decisions.lint_decision(_bundle(f"볼 것: 설계서 {DOC}", *ALL_Q)) == []


def test_bundle_with_only_a_mockup_link_passes_as_before():
    assert decisions.lint_decision(_bundle(f"볼 것: 시안 {MOCK}")) == []


@pytest.mark.parametrize("url", [DOC, DOC + "#", "/code/edge/b/blob/web/a.js", "https://github.com/o/r/blob/m/x.md?plain=1"])
def test_question_file_link_needs_a_place(url):
    see = (f"볼 것 2: 로그 절 {url}",) + ALL_Q[1:]
    problems = decisions.lint_decision(_bundle(*see))
    assert len(problems) == 1 and "#L<줄>" in problems[0] and "로그 절" in problems[0], problems


def test_unknown_question_number_is_rejected():
    problems = decisions.lint_decision(_bundle(*ALL_Q, f"볼 것 7: 없는 절 {DOC}#L7"))
    assert len(problems) == 1 and "볼 것 7:" in problems[0], problems


def test_plain_decision_file_link_needs_a_place_unless_approval():
    assert decisions.lint_decision(_plain(f"볼 것: 설계서 {DOC}#절-둘")) == []
    problems = decisions.lint_decision(_plain(f"볼 것: 설계서 {DOC}"))
    assert len(problems) == 1 and "#L<줄>" in problems[0], problems
    assert decisions.lint_decision(_plain(f"볼 것: 설계서 {DOC}", title="설계서 승인")) == []
    assert decisions.lint_decision(_plain(f"볼 것: 시안 {MOCK}")) == []


CODE = "/code/watchdog/main/blob/merge_queue.py#L120"


@pytest.mark.parametrize("kw", [
    dict(title="merge_queue.py 검사 순서"),
    dict(bg="`merge_queue.py`의 검사가 두 번 돈다"),
    dict(bg="tools/merge_queue.py 가 검사를 두 번 돌린다"),
    dict(opt="merge_queue.py 앞으로 옮긴다 — 한 번만 돈다"),
])
def test_file_mention_needs_a_link_to_that_file(kw):
    problems = decisions.lint_decision(_plain(**kw))
    assert len(problems) == 1 and "「merge_queue.py」" in problems[0], problems
    assert decisions.lint_decision(_plain(f"볼 것: 검사 자리 {CODE}", **kw)) == []
    other = decisions.lint_decision(_plain(f"볼 것: 설계서 {DOC}#L1", **kw))
    assert len(other) == 1 and "「merge_queue.py」" in other[0], other


def test_file_name_inside_an_address_is_not_a_mention():
    assert decisions.lint_decision(_plain(bg=f"설계 글은 {DOC}#L1 에 있고 검사가 두 번 돈다")) == []
    assert decisions.lint_decision(_plain(bg="설계 글은 /code/edge/b/blob/a.md 에 있고 두 번 돈다")) == []


def test_mentions_are_named_once_and_numbers_are_not_files():
    problems = decisions.lint_decision(_plain(bg="a.py 와 web/b.js, a.py 를 고친다. 판 1.5 는 3.md5 가 아니다"))
    assert len(problems) == 1 and re.findall(r"「([\w.]+)」", problems[0])[:2] == ["a.py", "b.js"], problems


def test_short_question_checks_only_mentions():
    short = "[결정 필요] merge_queue.py 를 고칠까요{see} · 기본값(답 없으면): 없음 — 짧은 물음"
    assert any("「merge_queue.py」" in p for p in decisions.lint_decision(short.format(see="")))
    assert decisions.lint_decision(short.format(see=" — 볼 것: 검사 " + CODE.split("#")[0])) == []


def test_issue_ask_reports_before_posting():
    kw = dict(title="머지 검사 순서", bg=["merge_queue.py 가 검사를 두 번 돌린다"],
              opts=["앞으로 옮긴다 => 한 번만 돈다", "그대로 둔다 => 두 번 돈다"], pick=1, why="시간이 준다")
    text, hints = decisions.compose_decision(**kw)
    assert text == "" and len(hints) == 1 and "「merge_queue.py」" in hints[0] and "--see" in hints[0], hints
    text, hints = decisions.compose_decision(**kw, see=[f"검사 자리 => {CODE}"])
    assert hints == [] and text


def test_view_files_and_shown_md_need_no_place():
    """시안 화면·그림은 전체를 보는 것이라 파일 링크가 아니고, `/show/` md 는 닻이 없어 자리를 묻지 않는다."""
    base = "https://console.example"
    for u in (f"{base}/code/r/b/blob/x/proto.html", f"{base}/code/r/b/blob/x/a.png"):
        assert not decisions._is_file_link(u) and not decisions._takes_place(u)
    shown = f"{base}/show/abc/proposal.md"
    assert decisions._is_file_link(shown) and not decisions._takes_place(shown)
    assert decisions._takes_place(f"{base}/code/r/b/blob/batch.py")
    assert not decisions._takes_place("http://host.example:8899/notes.md")
    assert decisions._takes_place("/docs/deploy.md")


def _said(bg):
    return [p for p in decisions._lint_links(f"[결정 필요] 무엇을 고칠까 — {bg} — 1) 가 — 나 2) 다 — 라 · 기본값(답 없으면): 1 · 까닭")
            if p.startswith("자료 링크")]


def test_file_mentions_disk_paths_and_product_names():
    assert "batch.py" in _said("고칠 곳은 /srv/x/batch.py 다")[0]
    assert "batch.py" in _said("이름을 수정/batch.py 로 적었다")[0]
    assert not _said("화면은 /docs/deploy.md 에 있다") and not _said("Node.js 판을 올린다")
    assert not _said("보기 파일은 site.toml.example 이다")


def test_folded_card_head_carries_question_links():
    m = {"see": [("설계서", "/a")], "see_q": {3: [("셋", "/c")], 2: [("둘", "/b")]}}
    assert decisions._folded_see(m)["see"] == [("설계서", "/a"), ("2) 둘", "/b"), ("3) 셋", "/c")]
    assert decisions._folded_see({**m, "see_q": {}})["see"] == [("설계서", "/a")]
