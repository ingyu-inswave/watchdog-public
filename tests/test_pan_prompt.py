"""발사문의 판 장부 표시(이슈 #1779 판 1, Task 6).

재는 것:
1. 장부가 없으면 꼬리가 글자 그대로 같다(`ledger=""` = 인자 없음).
2. 장부가 있으면 두 발사 길(자동 `_auto_launch`·사람 `_launch_core`)의 발사문에 장부와 지금 할 판이 실린다.
3. 장부 글은 꼬리 갈래(합격선 꼬리 등) 앞이다.
4. 판 제목은 사람 글이다 — 그 속 `{wd_…}` 는 채워지지 않고 글자 그대로 남는다(#1153).
"""
import hashlib

import pytest

import issues
import pan_ledger
import prompt_pieces
import tracker

LEDGER = """머리 글
<!-- 이정표:시작 -->
## 판 장부
크기: L
판수: 3

### 판 1/3 — 판 장부와 닫기 문지기
크기: M
상태: 끝남 52811040e8

### 판 2/3 — 같은 이슈 이어 가기
크기: M

### 판 3/3 — 매일 점검
크기: M
<!-- 이정표:끝 -->
"""

SCOPE_BODY = issues.apply_scope(LEDGER, "- 판 1 은 안\n- 판 밖 발견은 밖")


@pytest.mark.parametrize("kw", [{}, {"scope": "- 안: x"}, {"next_pan": 8}, {"fragment_of": 900},
                                {"perm_mode": "plan"}, {"mode": "probe"}])
def test_followup_block_without_ledger_is_unchanged(kw):
    assert issues.followup_block(7, 70, False, ledger="", **kw) == issues.followup_block(7, 70, False, **kw)


# 장부 없는 꼬리의 바이트 고정 — 장부가 없으면 꼬리가 main 과 글자 그대로 같아야 한다. 값은 `followup_block(7, 70,
# auto_next, **kw)` 의 sha256 앞 16자다. #1963 판 2 가 꼬리 글을 바꿨다 — 이 브랜치에서 잰 값(`plain`·`scope`·`next_pan`·
# `spawned`·`next_wait_merge`·`next_wait_push`·`scope_below`·`auto_next`). `fragment`·`plan`·`probe`·`design` 은 main
# 병합(6b6a3b11b) 때의 main 끝(6b6a3b11b^2 = ec35c8917) 트리에서 잰 값 그대로다. main 이 꼬리 글을 바꾼 뒤 다시 병합하면
# 그 병합의 main 쪽 부모(`git archive <병합>^2 tools/watchdog`)에서 다시 재서 바꾼다.
# #2005 가 판 밖 발사 줄(발사 세션이 뜨는 폴더)을 고쳐 `plain`·`scope`·`next_pan`·`next_wait_merge`·`next_wait_push`·
# `scope_below`·`auto_next` 를 다시 쟀다 — 옛 줄로 되돌리면 main 값과 같다.
# #2416 이 「사람에게 물을 때」 절(--goal·--see·이슈 안 이름 규칙)과 판 밖 등록 예시(--goal)를 고쳐 열두 값을 모두
# 다시 쟀다.
# #20018 이 장부 없는 이슈의 날짜 기다림 줄(`issues._wait_line`)을 더해 `plain`·`scope`·`spawned`·`scope_below`·`auto_next` 를
# 다시 쟀다 — 그 줄을 빼면 앞 값과 같다.
# #20089 가 「머지와 대기」 절 첫 줄(기준 브랜치에 바로 커밋하지 말라, `issues._merge_block`)을 더해 그 절이 실리는 아홉 값
# (`plan`·`probe`·`design` 밖 전부)을 다시 쟀다 — 그 줄을 빼면 앞 값과 같다.
# #20089 판 2 가 같은 절의 develop·edge-push 글을 저장소 기준 브랜치·push 일반 글로 바꿔 그 글이 실리는 다섯 값
# (`plain`·`scope`·`spawned`·`scope_below`·`auto_next`)을 다시 쟀다 — 옛 글로 되돌리면 앞 값과 같다.
# #20153 이 「사람에게 물을 때」 절 첫 줄(물음은 늘 카드로, `--short`)을 더해 열두 값을 모두 다시 쟀다 — 그 줄을 빼면 앞 값과 같다.
# #20168 이 「머지와 대기」 절 --wait-push 줄의 push 시각 자리(배치 화면 → 설정 화면 머지 큐 카드)를 고쳐 그 줄이 실리는
# 다섯 값(`plain`·`scope`·`spawned`·`scope_below`·`auto_next`)을 다시 쟀다 — 옛 글로 되돌리면 앞 값과 같다.
# #20259 가 본 갈래 꼬리 끝에 「사람 글 번호」 절(issues._SRC_MID_BLOCK)을 더해 그 절이 실리는 여덟 값(plan·probe·design·fragment 밖 전부)을 다시 쟀다 — 그 절을 빼면 앞 값과 같다.
# #20344 가 「사람에게 물을 때」·「판 밖 발견」 두 절의 긴 명령 꼴을 session-report ⑤ 로 미뤄 열두 값을 모두 다시 쟀다 — 옛 글로 되돌리면 앞 값과 같다.
# #20348 이 날짜 기다림 줄(`issues._wait_line`)에 깨울 대상 표지 안내(`--cond-issue`·`--cond-merge`)를 더해 그 줄이 실리는 다섯 값
# (`plain`·`scope`·`spawned`·`scope_below`·`auto_next`)을 다시 쟀다 — 그 문장을 빼면 앞 값과 같다.
# #1952 가 조정 하위 이슈 꼬리(`fragment`)의 「조각」을 「하위 이슈」로 바꿔 그 값만 다시 쟀다 — 옛 이름으로 되돌리면 앞 값과 같다.
# #20432 가 `--now` 로 뜬 세션의 금지 줄(`issues._SPAWN_FORBID`)에서 「판 밖 발사」를 걷어 `spawned` 를 다시 쟀다 — 옛 글로 되돌리면 앞 값과 같다.
# #20485 판 2 가 날짜 기다림 줄(`issues._wait_line`)에 시각(`<날짜[THH:MM]>`)·「그때」·`--wait-room` 안내를 더해 그 줄이 실리는 다섯 값
# (`plain`·`scope`·`spawned`·`scope_below`·`auto_next`)을 #20517 이 다시 쟀다 — 옛 글로 되돌리면 앞 값과 같다.
# #20794 가 「사람에게 물을 때」 절에 `--kind` 줄을 더하고 위임 처분 근거의 「위임 처분 요약」을 「세션이 정한 것」 알림으로 바꿔 열두 값을 모두 다시 쟀다 —
# 그 줄을 빼고 근거 말을 되돌리면 앞 값과 같다.
# #20836 이 「사람 글 번호」 절에 `issue-said` 줄을 더해 그 절이 실리는 여덟 값(`fragment`·`plan`·`probe`·`design` 밖 전부)을 다시 쟀다 —
# 그 줄을 빼면 앞 값과 같다.
# #20883 이 같은 절에 답을 끝 글 첫 문단에 적으라는 줄을 더해 그 여덟 값을 또 다시 쟀다 — 그 줄을 빼면 앞 값과 같다.
_NO_LEDGER_SHA = {
    "plain": ({}, "7c3fb84f5a04d745"),
    "scope": ({"scope": "- 안: x"}, "2c965013e900cec6"),
    "next_pan": ({"next_pan": 8}, "7698b4aa7c783788"),
    "fragment": ({"fragment_of": 900}, "c1fff20da6aa3af7"),
    "plan": ({"perm_mode": "plan"}, "1086bcd9c11a2d74"),
    "probe": ({"mode": "probe"}, "4652a32f17348570"),
    "design": ({"mode": "design"}, "573d948d4cbaf6dd"),
    "spawned": ({"spawned": True}, "23613baba357675d"),
    "next_wait_merge": ({"next_pan": 8, "next_wait": "merge"}, "6d8dfd7a911e9cb9"),
    "next_wait_push": ({"next_pan": 8, "next_wait": "push"}, "b4a195029223a879"),
    "scope_below": ({"scope": "- 안: x", "scope_above": False}, "379d9919b5a98c0b"),
    "auto_next": ({"auto_next": True}, "7c3fb84f5a04d745"),
}


@pytest.mark.parametrize("name", sorted(_NO_LEDGER_SHA))
def test_no_ledger_tail_bytes_match_main_at_merge(name):
    kw, want = _NO_LEDGER_SHA[name]
    kw = dict(kw)
    auto_next = kw.pop("auto_next", False)
    tail = issues.followup_block(7, 70, auto_next, **kw)
    assert hashlib.sha256(tail.encode()).hexdigest()[:16] == want, name


def test_ledger_sits_in_tail_with_single_blank_lines():
    ledger = pan_ledger.prompt_block(LEDGER, 7)
    tail = issues.followup_block(7, 70, False, ledger=ledger)
    assert tail.startswith("\n\n" + ledger + "\n## 이 판을 끝내는 법\n")
    assert "\n\n\n" not in tail


def test_same_track_line_only_in_ledger_tail():
    """「같은 설계서·계획서의 판이면 판 밖이 아니다」 줄(이슈 #1779 D8)은 장부 이슈의 「판 밖 발견」 절 맨 앞에만 싣는다.
    장부 없는 꼬리에 안 실리는 것은 위 바이트 고정(`test_no_ledger_tail_bytes_match_main_at_merge`)이 잰다. 조각 꼬리
    (`fragment_of`, 판 밖 절이 `_FRAG_SPAWN`)도 같다."""
    ledger = pan_ledger.prompt_block(LEDGER, 7)
    for kw in ({}, {"spawned": True}, {"scope": "- 안: x"}, {"fragment_of": 5}, {"fragment_of": 5, "scope": "- 밖: x"}):
        tail = issues.followup_block(7, 70, False, ledger=ledger, **kw)
        assert "\n## 판 밖 발견\n" + issues._SPAWN_LEDGER_LINE in tail, kw
        assert tail.count(issues._SPAWN_LEDGER_LINE) == 1, kw
        assert issues._SPAWN_LEDGER_LINE not in issues.followup_block(7, 70, False, **kw), kw


@pytest.mark.parametrize("how", ["auto", "manual"])
def test_launch_prompt_carries_same_track_line_only_with_ledger(conn, _isolate_dispatch_run_claude, how):
    with_ledger = tracker.create(conn, "한 트랙", size="L", body=LEDGER)
    plain = tracker.create(conn, "보통 이슈", size="M", body="그냥 본문")
    assert issues._SPAWN_LEDGER_LINE in _launch_prompt(conn, _isolate_dispatch_run_claude, with_ledger, how)
    assert issues._SPAWN_LEDGER_LINE not in _launch_prompt(conn, _isolate_dispatch_run_claude, plain, how)


def _launch_prompt(conn, calls, iid, how):
    """발사해서 `dispatch.run_claude` 대역이 받은 프롬프트 — 자동 발사 길과 사람 발사 폼 길(`_launch_core`)."""
    if how == "auto":
        line = issues._auto_launch(conn, iid, {}, auto_next=False)
        assert line.startswith("launched"), line
    else:
        code, page, _loc = issues.handle_session_launch(iid, {"pf_force": ["1"]})
        assert code == 200 and not page, page
    return calls[-1][0][0]


@pytest.mark.parametrize("how", ["auto", "manual"])
def test_launch_prompt_shows_ledger_and_current_pan(conn, _isolate_dispatch_run_claude, how):
    iid = tracker.create(conn, "한 트랙", size="L", body=LEDGER)
    prompt = _launch_prompt(conn, _isolate_dispatch_run_claude, iid, how)
    assert "## 판 장부 — 이 이슈는 트랙 하나다\n" in prompt
    assert "지금 할 판: 판 2." in prompt
    assert f"`{{wd_bin}}/issue-pan {iid} <판> 진행`" in prompt


@pytest.mark.parametrize("how", ["auto", "manual"])
def test_launch_prompt_without_ledger_has_no_ledger(conn, _isolate_dispatch_run_claude, how):
    iid = tracker.create(conn, "보통 이슈", size="M", body="그냥 본문")
    prompt = _launch_prompt(conn, _isolate_dispatch_run_claude, iid, how)
    assert "판 장부 — 이 이슈는 트랙 하나다" not in prompt and "지금 할 판" not in prompt


@pytest.mark.parametrize("how", ["auto", "manual"])
def test_ledger_comes_before_scope_tail(conn, _isolate_dispatch_run_claude, how):
    iid = tracker.create(conn, "합격선 트랙", size="L", body=SCOPE_BODY)
    prompt = _launch_prompt(conn, _isolate_dispatch_run_claude, iid, how)
    at_ledger = prompt.index("## 판 장부 — 이 이슈는 트랙 하나다")
    at_tail = prompt.index("## 이 판을 끝내는 법 (합격선은")
    assert at_ledger < at_tail
    assert prompt.count("## 판 장부 — 이 이슈는 트랙 하나다") == 1


@pytest.mark.parametrize("how", ["auto", "manual"])
def test_pan_title_placeholder_is_not_filled(conn, _isolate_dispatch_run_claude, how):
    body = LEDGER.replace("판 2/3 — 같은 이슈 이어 가기", "판 2/3 — {wd_dir} 옮기기")
    iid = tracker.create(conn, "자리표시자 제목", size="L", body=body)
    prompt = _launch_prompt(conn, _isolate_dispatch_run_claude, iid, how)
    filled = prompt_pieces.fill_machine(prompt, {"wd_bin": "/B", "wd_dir": "/D", "wd_ctx": "C"})
    assert "- 판 2/3 「{wd_dir} 옮기기」 — 손대지 않음\n" in filled
    assert f"`/B/issue-pan {iid} <판> 진행`" in filled
