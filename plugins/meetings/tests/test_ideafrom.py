"""이어 가는 통화(이슈 #20896 판 2) — 무엇을 싣고(`seed`), 끝나면 무엇과 합치나(`widen`). 잃는 것이 없어야 한다: 합치기를 못 시작했거나 졌으면 앞의 것은
그대로다."""
import json
import os
import time

import pytest

import ideacall
import ideacall_page
import ideafrom
import memos
import memounits
import thoughts
import thoughts_page
import thoughts_work
import tidy
import tracker
import went
from test_tidy import account, call, fail, issue, ledger, prompts, ran, thought, topics          # noqa: F401 — 뒤의 둘은 픽스처다

Door = ideacall.Door
SAID = "그거 말이야, 하루 세 번이 아니라 아침에 한 번만 오면 되겠어. 나머지는 모아서 저녁에 주면 좋겠고 밤에는 안 와도 돼."


@pytest.fixture(autouse=True)
def _reader():
    account("a1")


def talk(ref, said=SAID, key="k", at="270101_180500", **more):
    """`ref` 를 이어 간 통화 하나를 남기고 그 rid 를 준다."""
    return Door.keep({"key": key, "at": int(time.mktime(time.strptime(at, "%y%m%d_%H%M%S"))), "secs": 440, "device": "폰", "name": "아르고", "why": "user",
                      "seed": ref, "lines": [{"who": "me", "text": said}, {"who": "call", "text": "점심에도 줄까요?"}], **more})


def finish(mid, *heads, times="01-01 18:05"):
    """정리 세션이 글을 다 쓴 꼴. 제목마다 주제 하나."""
    with open(os.path.join(memos.MEMOS_DIR, mid, "notes.md"), "w", encoding="utf-8") as f:
        f.write("# 제목\n" + "".join(f"\n## {h}\n녹음: {times}\n\n{h}의 글\n" for h in heads))
    memos._write_meta(mid, {**memos.load_meta(mid), "status": "완료", "subject": "제목"})
    return [memounits.uid(mid, u.key) for u in went.of_memo(mid)]


def act(uid, name):
    """그 주제를 이슈로 만들었거나 일 아님으로 두었다."""
    iid = issue() if name == "issue" else None
    went.add([went.row(*went.find(uid), name, **({"issue": iid} if iid else {}))])
    return iid


def acts():
    return [(r["key"], r["act"]) for r in ledger()["rows"]]


def press(ids, once="p", **kw):
    return ideafrom.start(ids, tidy.reader()["key"], once, **kw)


# ── 무엇을 싣나 ─────────────────────────────────────────────────────────────


def test_seed_of_a_recording_and_a_call():
    rid, called = thought("  아침 알림이 너무 잦다 ", time.strftime("%y%m%d_131000")), call()
    assert Door.seed(rid) == {"ref": rid, "kind": "rec", "line": "오늘 13:10 녹음", "text": "아침 알림이 너무 잦다"}
    got = Door.seed(called)
    assert (got["kind"], got["line"]) == ("call", "12월 27일 (일) 18:02 통화") and got["text"].startswith("나: 아침 알림을 줄이고 싶어.")


def test_seed_of_a_topic():
    _mid, uids = topics()
    assert Door.seed(uids[0]) == {"ref": uids[0], "kind": "unit", "line": "정리한 글 · 제목이 잘린다", "text": "제목이 잘린다\n두 줄까지"}


def test_a_tidied_recording_is_read_as_its_topics(ran):
    """원래 말이 아니라 거기서 나온 주제를 싣고 합친다. 그래야 같은 생각이 두 벌로 남지 않는다."""
    rid = thought("원래 말", "270101_131000")
    a, b = finish(tidy.start([rid], "acct:a1", "o"), "하나", "둘", times="01-01 13:10")
    got = Door.seed(rid)
    assert got["line"].endswith("13:10 녹음") and got["kind"] == "rec" and got["text"] == "하나\n하나의 글\n\n둘\n둘의 글"
    assert ideafrom.merge_ids(rid) == [a, b]


def test_only_the_topics_that_recording_went_into(ran):
    one, two = thought("하나", "270101_131000"), thought("둘", "270101_140000")
    mid = tidy.start([one, two], "acct:a1", "o")
    with open(os.path.join(memos.MEMOS_DIR, mid, "notes.md"), "w", encoding="utf-8") as f:
        f.write("# 제목\n\n## 앞\n녹음: 01-01 13:10\n\n글\n\n## 뒤\n녹음: 01-01 14:00\n\n글\n\n## 액션 아이템\n- [ ] 해 본다\n")
    memos._write_meta(mid, {**memos.load_meta(mid), "status": "완료"})
    assert ideafrom.merge_ids(one) == [memounits.uid(mid, "앞")] and ideafrom.merge_ids(two) == [memounits.uid(mid, "뒤")]


def test_a_bundled_topic_is_followed_to_where_it_stands(ran):
    src, uids = topics()
    mid = tidy.start([uids[0], thought("새 말")], "acct:a1", "o")
    with pytest.raises(ideafrom.NotNow):
        ideafrom.merge_ids(uids[0])
    assert Door.seed(uids[0]) == {"why": ideafrom.TIDYING} and "text" in Door.seed(uids[1])      # 같은 메모의 다른 주제는 걸린다
    new, = finish(mid, "합친 글")
    assert ideafrom.merge_ids(uids[0]) == [new] and Door.seed(uids[0])["line"] == "정리한 글 · 합친 글"
    memos.handle_delete(src)                                        # 앞 메모를 지워도 간 곳은 안다
    assert ideafrom.merge_ids(uids[0]) == [new]


def test_a_filed_topic_is_read_but_not_merged(ran):
    _mid, uids = topics(notes="# 폰\n\n## 하나\n글\n\n## 둘\n둘의 글\n")
    rid = thought("원래 말", "270101_131000")
    a, b = finish(tidy.start([rid], "acct:a1", "o"), "하나", "둘", times="01-01 13:10")
    n = act(a, "issue")
    got = Door.seed(rid)
    assert got["text"] == f"둘\n둘의 글\n\n하나 — 이슈가 됨(#{n})\n하나의 글" and ideafrom.merge_ids(rid) == [b]
    act(b, "issue")
    assert Door.seed(rid) == {"why": ideafrom.FILED} and ideafrom.merge_ids(rid) == []
    assert Door.seed(a) == {"why": ideafrom.FILED}
    act(uids[0], "off")
    assert Door.seed(uids[0]) == {"why": ideafrom.ASIDE} and ideafrom.merge_ids(uids[0]) == []


def test_what_cannot_be_gone_on_from(ran, monkeypatch, tmp_path):
    rid = thought("말")
    mid = tidy.start([rid], "acct:a1", "o")
    assert Door.seed(rid) == {"why": ideafrom.TIDYING}
    fail(mid)
    assert Door.seed(rid)["text"] == "말"                           # 진 정리는 없던 것이다
    thoughts.delete(rid, str(tmp_path))
    for ref in (rid, "b" * 32, "../x", "", None, 3, "u-20270101-120000-0123456789"):
        assert Door.seed(ref) == {"why": ideafrom.GONE}, ref
    assert Door.seed(thought("  "))["why"] == ideafrom.GONE
    monkeypatch.setattr(thoughts_work, "book", lambda: None)
    assert Door.seed(thought("딴 말")) == {"why": ideafrom.BROKEN}


def test_a_memo_written_again_is_found_by_its_only_topic():
    """통화하는 사이에 그 메모를 다시 정리하면 제목이 바뀐다. 주제가 하나면 그것이 그 글이다."""
    mid, uids = topics()
    meta = memos.load_meta(mid)
    memos._write_meta(mid, {**meta, "status": "처리중", "run": {"label": "", "at": int(time.time()), "rc": 0}})
    with pytest.raises(ideafrom.NotNow):
        ideafrom.merge_ids(uids[0])
    fail(mid)
    assert ideafrom.merge_ids(uids[0]) == [] and Door.seed(uids[0]) == {"why": ideafrom.STUCK}
    new, = finish(mid, "새 제목")
    assert ideafrom.merge_ids(uids[0]) == [new]
    finish(mid, "새 제목", "또")
    assert ideafrom.merge_ids(uids[0]) == []                        # 어느 것인지 모른다


def test_the_text_carries_no_markdown_marks():
    """화면의 세 줄과 통화 담당의 말에 표시가 그대로 나갔다."""
    assert ideafrom._bare("**밤에 한 번** 돈다.\n\n- `큐` 를 본다\n### 아직\n2*3*4 는 그대로") == "밤에 한 번 돈다.\n\n큐 를 본다\n아직\n2*3*4 는 그대로"


def test_a_long_text_keeps_its_two_ends_and_splits_no_word():
    words = [f"낱말{i:05d}" for i in range(2000)]
    got = Door.seed(thought(" ".join(words)))["text"]
    assert len(got) <= ideafrom.TEXT_MAX and got.startswith(words[0]) and got.endswith(words[-1])
    assert set(got.replace(ideafrom._SKIPPED, " ").split()) <= set(words)


# ── 끝난 뒤 합치기 ──────────────────────────────────────────────────────────


def test_a_recording_and_the_call_from_it_are_tidied_together(ran):
    rid = thought("아침 알림이 잦다", "270101_131000")
    called = talk(rid, finds=[{"title": "#12  알림\n줄이기", "href": "/issues/12"}, {"title": "#12 알림 줄이기", "href": "/issues/12"}, {"title": ""}])
    assert thoughts.load_meta(called)["from"] == rid and thoughts.load_meta(called)["finds"] == [{"title": "#12 알림 줄이기", "href": "/issues/12"}]
    mid = Door.tidy(called)["mid"]
    meta = memos.load_meta(mid)
    assert (meta["recs"], meta["units"], meta["talk"], meta["thoughts"]) == ([rid, called], [], called, [rid, called])
    raw = memos.read_text(mid, "raw.txt")
    assert raw.index("아침 알림이 잦다") < raw.index(f"## 2027-01-01 18:05 통화 (440초) — {memos.GOES_ON}\n\n나: {SAID}")
    assert raw.endswith(f"상대: 점심에도 줄까요?\n\n{memos.FOUND_HEAD}\n- #12 알림 줄이기\n")
    assert thoughts.read_text(rid) == "아침 알림이 잦다" and [m["mid"] for m in thoughts.load_meta(rid)["memos"]] == [mid]
    assert thoughts.one_call(meta) == called and memos.page_of(mid, meta) == f"/thoughts/call/{called}"


def test_a_topic_becomes_bundled_only_when_the_new_text_is_done(ran):
    _mid, uids = topics()
    called = talk(uids[0])
    mid = Door.tidy(called)["mid"]
    assert memos.load_meta(mid)["units"] == [uids[0]] and memos.load_meta(mid)["recs"] == [called]
    assert went.settle() == 0 and acts() == []
    fail(mid)
    view = thoughts_work.book()
    assert acts() == [] and view.of(*(got := went.find(uids[0]))[::2]) is None and got[2].body == "두 줄까지"
    assert ideafrom.merge_ids(uids[0]) == [uids[0]] and thoughts.load_meta(called) is not None
    again = press([called])                                         # 진 뒤에 다시 눌러도 앞의 것과 함께다
    assert again != mid and memos.load_meta(again)["units"] == [uids[0]]
    finish(again, "합친 글")
    assert went.settle() == 1 and acts() == [("제목이 잘린다", "into")]
    assert ideafrom.merge_ids(called) == ideafrom.merge_ids(uids[0]) == [memounits.uid(again, "합친 글")]


def test_a_launch_that_fails_changes_nothing(monkeypatch):
    monkeypatch.setattr(memos, "launch", lambda mid: ("", 1, "자리가 없다"))
    _mid, uids = topics()
    called = talk(uids[0])
    before = thoughts.load_meta(called)
    assert Door.tidy(called)["why"] == "launch"
    after = thoughts.load_meta(called)
    assert "자리가 없다" in after.pop("untidied") and after == before
    assert ledger()["wait"] == {} and acts() == [] and ideafrom.merge_ids(uids[0]) == [uids[0]]
    assert len(os.listdir(memos.MEMOS_DIR)) == 1


def test_what_became_an_issue_during_the_call_is_left_out(ran):
    _mid, uids = topics()
    called, other = talk(uids[0]), talk(uids[1], key="k2")
    act(uids[0], "issue")
    alone = memos.load_meta(Door.tidy(called)["mid"])
    assert (alone["recs"], alone["units"]) == ([called], []) and "talk" not in alone and thoughts.one_call(alone) == called
    act(uids[1], "off")
    assert memos.load_meta(Door.tidy(other)["mid"])["units"] == []


def test_a_source_deleted_during_the_call_is_left_out(ran, tmp_path):
    rid = thought("말")
    called = talk(rid)
    thoughts.delete(rid, str(tmp_path))
    assert memos.load_meta(Door.tidy(called)["mid"])["recs"] == [called]


def test_while_the_source_is_being_tidied_the_call_waits(ran):
    """모르는 채로 정리하면 같은 생각이 두 벌로 남는다. 끝난 뒤에 다시 누르면 합쳐진다."""
    rid = thought("말")
    called, mid = talk(rid), tidy.start([rid], "acct:a1", "o")
    assert Door.tidy(called) == {"why": "launch", "say": ideafrom.TIDYING}
    assert thoughts.load_meta(called)["untidied"] == ideafrom.TIDYING and thoughts.load_meta(called)["memos"] == []
    new, = finish(mid, "정리한 말")
    assert memos.load_meta(press([called]))["units"] == [new]


def test_a_source_taken_at_the_last_moment_does_not_say_the_call_is_gone(ran, monkeypatch):
    _mid, uids = topics()
    called, real = talk(uids[0]), tidy._taken
    monkeypatch.setattr(tidy, "_taken", lambda found, *redo: act(uids[0], "issue") and real(found, *redo))
    assert Door.tidy(called)["why"] == "launch" and thoughts.load_meta(called)["untidied"]


def test_a_call_from_a_call_carries_the_whole_line(ran):
    """정리 안 한 통화를 이어 갔으면 그 통화가 이어 온 것까지 한 생각이다."""
    rid = thought("처음 말", "270101_131000")
    first = talk(rid, "짧은 말", key="k1", at="270101_140000")
    second = talk(first, key="k2")
    assert Door.tidy(first)["why"] == "short"
    assert Door.seed(first)["text"].startswith("처음 말\n\n나: 짧은 말")
    mid = Door.tidy(second)["mid"]
    meta = memos.load_meta(mid)
    assert meta["recs"] == [rid, first, second] and meta["talk"] == second
    assert memos.read_text(mid, "raw.txt").count(memos.GOES_ON) == 1
    assert Door.tidy(first) == {"mid": mid}
    new, = finish(mid, "합친 글", times="01-01 13:10, 01-01 14:00, 01-01 18:05")
    third = talk(second, key="k3", at="270101_190000")
    assert memos.load_meta(Door.tidy(third)["mid"])["units"] == [new]


@pytest.mark.parametrize("name,value", [("PICK_MAX", 1), ("CHARS_MAX", 120)])
def test_too_much_to_merge_tidies_the_call_alone(ran, monkeypatch, name, value):
    """앞의 것까지 들 수 없다고 통화마저 영영 못 정리하면 안 된다."""
    rid = thought("가" * 100)
    monkeypatch.setattr(tidy, name, value)
    meta = memos.load_meta(Door.tidy(talk(rid))["mid"])
    assert len(meta["recs"]) == 1 and "talk" not in meta and thoughts.load_meta(rid)["memos"] == []


def test_pressing_the_call_in_the_list_does_the_same(ran):          # 이슈 글은 `test_ideacall_make` 가 본다
    rid = thought("말", "270101_131000")
    called = talk(rid)
    form = {"pick": [called], "who": ["acct:a1"], "once": ["n"]}
    post = thoughts_page.post_tidy
    code, body, _type = post("/x", form)
    mid = json.loads(body)["mid"]
    assert code == 200 and memos.load_meta(mid)["recs"] == [rid, called]
    assert json.loads(post("/x", form)[1]) == {"mid": mid}          # 답을 못 받고 다시 누른 것 — 제 정리가 도는 것을 보고 거절하지 않는다


def test_picked_by_hand_is_as_picked(ran):
    rid, other = thought("말", "270101_131000"), thought("딴 말", "270101_120000")
    called = talk(rid)
    assert "talk" not in memos.load_meta(press([called, other], "a"))
    assert memos.load_meta(press([called, rid], "b"))["talk"] == called


def test_a_plain_call_goes_the_old_way(monkeypatch):
    seen = []
    monkeypatch.setattr(tidy, "start", lambda *a, **k: seen.append((a, k)) or "m")
    plain = talk("")
    assert "from" not in thoughts.load_meta(plain) and "finds" not in thoughts.load_meta(plain)
    Door.tidy(plain)
    assert seen == [(([plain], "acct:a1", f"call-{plain}"), {})]


# ── 지시문 ──────────────────────────────────────────────────────────────────


@pytest.mark.parametrize("one", [False, True])
def test_the_notes_go_in_only_when_their_material_does(prompts, one):
    def told(ids, once):
        press(ids, once, one=one)
        return " ".join(prompts[-1].split())

    goes, found = " ".join(memos.FROM_NOTE.split()), " ".join(memos.FOUND_NOTE.split())
    plain = told([talk("", key="a")], "a")
    assert "phone call" in plain and goes not in plain and found not in plain
    both = told([talk(thought("말"), key="b", finds=[{"title": "#1 가", "href": "/issues/1"}])], "b")
    assert goes in both and found in both and both.index("phone call") < both.index(goes) < both.index(found)
    assert found in told([talk("", key="c", finds=[{"title": "#1 가", "href": ""}])], "c")


def test_a_plain_call_reads_byte_for_byte_the_old_prompt(prompts):
    """이어 온 것도 찾은 것도 없으면 판 1 의 지시문과 재료 그대로다."""
    mid = press([talk("")])
    note = memos.CALL_NOTE.format(partner="아르고")
    d = os.path.join(memos.MEMOS_DIR, mid)
    assert prompts[0].startswith(memos.PROMPT_MANY.split("{call_note}")[0].format(d=d, title="아이디어 1건") + note + "\n")
    assert prompts[0].split(note, 1)[1].startswith("\n" + memos.meetings.SHUT_NOTE.format(d=d))
    assert memos.read_text(mid, "raw.txt") == f"## 2027-01-01 18:05 통화 (440초)\n\n나: {SAID}\n상대: 점심에도 줄까요?\n"


def test_a_new_memo_for_the_same_material_keeps_the_notes(prompts):
    mid = press([talk(thought("말"), finds=[{"title": "#1 가", "href": ""}])])
    fail(mid)
    new = memos._rerun_anew(mid, memos.load_meta(mid), [])[2].rsplit("/", 1)[1]
    assert {k: memos.load_meta(new)[k] for k in ("talk", "finds")} == {k: memos.load_meta(mid)[k] for k in ("talk", "finds")}
    assert " ".join(memos.FROM_NOTE.split()) in " ".join(prompts[-1].split())


# ── 쪽 ──────────────────────────────────────────────────────────────────────


def draw(rid):
    code, body, _ctype = ideacall_page.page("/thoughts/call/" + rid, {"frag": ["1"]}, "tok")
    assert code == 200
    return body


def test_the_new_calls_page_shows_everything_that_was_merged(ran):
    """통화에서 안 건드린 앞 주제도 이 통화의 결과다."""
    rid = thought("원래 말", "270101_131000")
    finish(tidy.start([rid], "acct:a1", "o"), "하나", "둘", times="01-01 13:10")
    called = talk(rid)
    assert f'이어 온 글 · <a href="/thoughts#{rid}">' in draw(called)
    mid = Door.tidy(called)["mid"]
    assert "정리하는 중" in draw(called)
    with open(os.path.join(memos.MEMOS_DIR, mid, "notes.md"), "w", encoding="utf-8") as f:
        f.write("# 제목\n\n## 하나\n녹음: 01-01 13:10, 01-01 18:05\n\n바뀐 글\n\n## 둘\n녹음: 01-01 13:10\n\n그대로\n")
    memos._write_meta(mid, {**memos.load_meta(mid), "status": "완료", "subject": "제목"})
    html = draw(called)
    assert "바뀐 글" in html and "그대로" in html and html.count('data-do="issue"') == 2 and "녹음 1/1 13:10 · 통화 1/1 18:05" in html


def test_topics_left_in_the_old_memo_stay_on_the_old_calls_page(ran):
    """앞 통화의 주제 둘 가운데 하나만 이어 갔다. 남은 하나가 앞 통화의 쪽에서 사라지면 안 된다."""
    old = talk("", key="old", at="270101_140000")
    a, b = finish(Door.tidy(old)["mid"], "하나", "둘", times="01-01 14:00")
    called = talk(a)
    new, = finish(Door.tidy(called)["mid"], "이어 간 하나", times="01-01 14:00, 01-01 18:05")
    html = draw(old)
    assert f'id="{new}"' in html and f'id="{b}"' in html and f'id="{a}"' not in html
    html = draw(called)
    assert f'id="{new}"' in html and f'id="{b}"' not in html and f'href="/thoughts/call/{old}#{a}"' in html


def test_a_failed_merge_whose_source_went_elsewhere_can_still_be_tidied(ran):
    """그 메모는 다시 못 돌린다. 단추가 없으면 이 통화를 정리할 길이 쪽에 없다."""
    _mid, uids = topics()
    called = talk(uids[0])
    fail(Door.tidy(called)["mid"])
    assert 'data-do="rerun"' in draw(called) and 'data-do="tidy"' not in draw(called)
    act(uids[0], "issue")
    assert 'data-do="rerun"' not in draw(called) and 'data-do="tidy"' in draw(called)
    assert memos.load_meta(press([called]))["recs"] == [called]


def test_the_running_merge_in_the_list_leads_to_the_calls_page(ran):
    _mid, uids = topics()
    called = talk(uids[0])
    Door.tidy(called)
    html = thoughts_page.page("/thoughts", {"view": ["done"]}, "T")[1]
    assert f'<a class="th-hit" href="/thoughts/call/{called}">' in html


@pytest.mark.parametrize("call_", [False, True])
def test_a_deleted_source_has_no_link(tmp_path, call_):
    src = call() if call_ else thought("말")
    called = talk(src)
    thoughts.delete(src, str(tmp_path))
    assert f"이어 온 글 · 지운 {'통화' if call_ else '녹음'}</p>" in draw(called)


# ── 찾기 ────────────────────────────────────────────────────────────────────


def test_search_finds_untidied_words(ran):
    told = call("나: 그게 말이야. 회의록 찾기가 느려.\n상대: 색인을 바꾸면 어때요?", "261227_180200")
    rec, done = thought("회의록 색인을 새로 짓자", "261226_143200"), thought("회의록 색인은 됐다", "261225_100000")
    finish(tidy.start([done], "acct:a1", "o"), "됐다")
    assert Door.search("회의록 색인") == [
        {"title": "그게 말이야. · 12/27 18:02 통화", "text": "그게 말이야. 회의록 찾기가 느려. 색인을 바꾸면 어때요?", "href": f"/thoughts/call/{told}"},
        {"title": "회의록 색인을 새로 짓자 · 12/26 14:32 녹음", "text": "회의록 색인을 새로 짓자", "href": f"/thoughts#{rec}"}]
    assert Door.search("회의록 없는말") == Door.search("  ") == []


def test_search_gives_three_and_cuts_around_the_hit():
    for i in range(5):
        thought("앞말 " * 100 + f"찾을것 {i} " + "뒷말 " * 100, f"26122{i}_100000")
    got = Door.search("찾을것")
    assert len(got) == ideacall.FOUND_MAX and "찾을것 4" in got[0]["text"]
    assert all(g["text"].startswith("…앞말 ") and g["text"].endswith(" 뒷말…") and len(g["text"]) < ideacall.NEAR + 20 for g in got)


def test_search_takes_the_word_as_it_was_said():
    """찾는 쪽은 「회의 줄이」로 적는데 말은 「회의를 줄인다」였다. 글자 그대로만 보면 물어도 없다고 답한다."""
    rec = thought("회의를 절반으로 줄인다. 아침 회의는 글로 바꾼다.", "261226_143200")
    assert [g["href"] for g in Door.search("회의 줄이 / 미팅 시간")] == [f"/thoughts#{rec}"]
    assert Door.search("회의 줄여") == [] and Door.search("회의 / 줄이")[0]["href"] == f"/thoughts#{rec}"


def test_search_ranks_the_whole_phrase_then_the_most_words_then_the_newest():
    """글귀마다 낱말 하나씩만 든 녹음도 낸다. 낱말 하나나 한 글자만 스친 것은 안 낸다."""
    whole = thought("단말 대여를 적는다", "261220_100000")
    three = thought("테스트 기기를 누가 빌렸는지 모른다", "261221_100000")
    _old, new = thought("테스트 기기를 새로 산다", "261222_100000"), thought("기기를 테스트한다", "261223_100000")
    for text in ("테스트가 느리다", "폰을 바꾼다"):
        thought(text, "261224_100000")
    got = Door.search("단말 대여 / 테스트 폰 빌려 / 기기 반납")
    assert [g["href"] for g in got] == [f"/thoughts#{r}" for r in (whole, three, new)]
