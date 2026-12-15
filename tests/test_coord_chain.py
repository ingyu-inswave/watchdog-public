"""조각은 서로의 「다음 판」이 아니다(이슈 #841 spec 8절)."""
import importlib.machinery
import importlib.util
import os
import re

import pytest

import config
import console
import issues
import prompt_pieces
import tracker
from helpers import LiveConsole


# ── 사슬 제외 ───────────────────────────────────────────────────────────────

def test_fragments_have_no_next_pan(conn):
    cid = tracker.create(conn, "큰 일", size="L", tags="조정")
    f1 = tracker.create(conn, "하위 이슈1", size="S", parent_id=cid)
    tracker.create(conn, "하위 이슈2", size="S", parent_id=cid)
    assert issues._next_open_pan(conn, f1) is None
    assert issues._next_open_pan(conn, cid) is None


def test_plain_split_chain_is_unchanged(conn):
    """회귀 — 조정 태그가 없는 분할 사슬은 종전대로 다음 판을 집는다(뿌리도, 중간 판도)."""
    p = tracker.create(conn, "판1", size="M")
    k1 = tracker.create(conn, "판2", size="M", parent_id=p)
    k2 = tracker.create(conn, "판3", size="M", parent_id=p)
    assert issues._next_open_pan(conn, p)["id"] == k1
    assert issues._next_open_pan(conn, k1)["id"] == k2


def _tree(conn, tags):
    """뿌리와 그 아래 다섯 이슈를 이 id 순서로 만든다 — 아래 테스트들이 「더 나중에 만든 r 의 자식」을 쓴다.

        r ── k1 ── g ── gg      (g 는 k1 의 자식, gg 는 g 의 자식)
         ├── k3                 (r 의 자식, g 뒤에 만들었다)
         └── k4                 (r 의 자식, gg 뒤에 만들었다)
    """
    r = tracker.create(conn, "뿌리", size="L", tags=tags)
    k1 = tracker.create(conn, "자식1", size="S", parent_id=r)
    g = tracker.create(conn, "자식1의 자식", size="S", parent_id=k1)
    k3 = tracker.create(conn, "자식3", size="S", parent_id=r)
    gg = tracker.create(conn, "손자의 자식", size="S", parent_id=g)
    k4 = tracker.create(conn, "자식4", size="S", parent_id=r)
    return r, k1, g, k3, gg, k4


def test_every_descendant_of_a_coord_issue_has_no_next_pan(conn):
    """조각의 후속(손자 이하)도 접는다 — 조정 이슈도 조각도 아니라서 직접 부모만 보면 빠지고,
    id 가 더 큰 형제 조각을 다음 판으로 집어 닫기가 `coord-launch` 의 의존 검사 없이 그 조각을 띄운다."""
    ids = _tree(conn, "조정")
    for iid in ids:
        assert issues._next_open_pan(conn, iid) is None, iid


def test_an_ordinary_tree_keeps_its_next_pans(conn):
    """반대 상태 — 조정 태그 없는 같은 모양의 트리는 손자도 종전대로 다음 판을 집는다(id 순서 그대로)."""
    r, k1, g, k3, gg, k4 = _tree(conn, "")
    assert [(a, issues._next_open_pan(conn, a)["id"]) for a in (r, k1, g, k3, gg)] == \
        [(r, k1), (k1, g), (g, k3), (k3, gg), (gg, k4)]
    assert issues._next_open_pan(conn, k4) is None


def test_a_nested_coord_issue_cuts_itself_and_below_not_above(conn):
    """조정 이슈 자체가 일반 이슈 밑에 있어도(spec 8절의 「자신이 조정」) 그 아래는 접는다 — 사슬 뿌리만 보면 이 모양이
    빠진다. 위쪽 조상은 접지 않는다: 조정 이슈 트리(조정 이슈 자신 포함)만 후보에서 빠지고 일반 형제는 집는다.

    트리 밖 후보 s 가 맨 뒤에 있고 아래로 네 단(c→f1→g→gg)까지 잰다 — 이슈 쪽 판정(「나는 조정 이슈 트리다」)이
    약하면 후보 거르기가 가려 주지 못하고 s 를 집는다. 트리 안 후보만 있는 모양은 둘이 겹쳐 서로를 가린다."""
    top = tracker.create(conn, "조정 이슈의 부모", size="M")
    c = tracker.create(conn, "중간 조정 이슈", size="L", tags="조정", parent_id=top)
    f1 = tracker.create(conn, "하위 이슈1", size="S", parent_id=c)
    g = tracker.create(conn, "하위 이슈1의 후속", size="S", parent_id=f1)
    gg = tracker.create(conn, "후속의 후속", size="S", parent_id=g)
    f3 = tracker.create(conn, "하위 이슈3", size="S", parent_id=c)
    s = tracker.create(conn, "일반 형제", size="S", parent_id=top)
    for iid in (c, f1, g, gg, f3):
        assert issues._next_open_pan(conn, iid) is None, iid
    assert issues._next_open_pan(conn, top)["id"] == s        # 조정 이슈 c 도 후보가 아니다(앞 판은 c 를 집었다)


def _nested(conn):
    """일반 뿌리 top 밑에 조정 이슈 c 와 일반 형제 s2, c 밑에 조각 f — id 가 이 순서다."""
    top = tracker.create(conn, "일반 뿌리", size="M")
    c = tracker.create(conn, "중간 조정 이슈", size="L", tags="조정", parent_id=top)
    s2 = tracker.create(conn, "일반 형제", size="S", parent_id=top)
    f = tracker.create(conn, "하위 이슈", size="S", parent_id=c)
    return top, c, s2, f


def test_an_ordinary_issue_never_picks_a_member_of_a_coord_tree(conn):
    """일반 이슈의 다음 판 후보에서도 조정 이슈와 그 후손을 뺀다 — 조정 이슈가 일반 이슈 밑에 놓이면 같은 트리의
    일반 형제가 id 가 더 큰 조각을 다음 판으로 집어, 닫기가 `coord-launch` 의 의존 검사 없이 그 조각을 띄운다."""
    top, _c, s2, _f = _nested(conn)
    assert issues._next_open_pan(conn, s2) is None
    assert issues._next_open_pan(conn, top)["id"] == s2


def test_closing_an_ordinary_issue_launches_no_fragment_of_a_nested_coord_issue(
        conn, _isolate_dispatch_run_claude):
    _top, _c, s2, f = _nested(conn)
    tracker.add_session(conn, s2, "i3x1", bg_id="abcd1234", auto_next=1)
    code, out = issues.handle_close_api(s2, "끝", no_report="테스트", end="완료")
    assert code == 200, out
    assert "next:" not in out and "launched" not in out
    assert _isolate_dispatch_run_claude == []
    assert tracker.sessions_for(conn, f) == []


def test_closing_a_fragment_launches_no_sibling(conn, _isolate_dispatch_run_claude):
    """닫기의 「다음 판 이어발사」가 형제 조각을 안 띄운다 — 발사분 auto_next=1 인데도 `next:` 줄도 없다."""
    cid = tracker.create(conn, "큰 일", size="L", tags="조정")
    f1 = tracker.create(conn, "하위 이슈1", size="S", parent_id=cid)
    f2 = tracker.create(conn, "하위 이슈2", size="S", parent_id=cid)
    tracker.add_session(conn, f1, "i1x1", bg_id="abcd1234", auto_next=1)
    code, out = issues.handle_close_api(f1, "끝", no_report="테스트", end="완료")
    assert code == 200, out
    assert "next:" not in out and "launched" not in out
    assert _isolate_dispatch_run_claude == []
    assert tracker.sessions_for(conn, f2) == []


def test_closing_a_fragment_follow_up_launches_no_later_fragment(conn, _isolate_dispatch_run_claude):
    """조각의 후속을 닫아도 더 나중에 만든 조각이 안 뜬다 — 발사분 auto_next=1 인데도 `next:` 줄이 없다."""
    _cid, _f1, g, f3, _gg, _f4 = _tree(conn, "조정")
    tracker.add_session(conn, g, "i1x1", bg_id="abcd1234", auto_next=1)
    code, out = issues.handle_close_api(g, "끝", no_report="테스트", end="완료")
    assert code == 200, out
    assert "next:" not in out and "launched" not in out
    assert _isolate_dispatch_run_claude == []
    assert tracker.sessions_for(conn, f3) == []


# ── 발사문 꼬리 ─────────────────────────────────────────────────────────────

def _refusal(cid, fid):
    """조각의 `issue-followup` 거절 문구(이슈 #883) — 서버 409(`handle_handoff_api`)와 조각 발사문 꼬리가 **같은 말**이다.
    단어를 여기 못 박는다: 구현의 한 곳(`issues._frag_no_continue`)이 두 자리를 먹이지만, 그 한 곳이 바뀌어도 세션이
    읽는 말이 조용히 달라지지 않게 글자를 이 파일이 쥔다. `cid` 는 조정 이슈, `fid` 는 조각이다. 명령은 이 파일의 다른
    세션 안내처럼 `config.CLI_BIN` 전체 경로다 — 세션의 PATH 에 bin 이 없다."""
    bin_ = config.CLI_BIN
    return ("조정 하위 이슈는 이어가지 않는다 — 하위 이슈는 닫아라. 남은 일은 "
            f'`{bin_}/issue-log {cid} "[조각 #{fid} 발견] <요지>"` 로 남기면 이슈 조정자가 새 하위 이슈로 띄운다'
            f'(먼저 남기고 `{bin_}/issue-close {fid} "<요약>" --end 절단` — 합격선을 다 닫았으면 `완료`). '
            f"결정을 기다릴 거면 `{bin_}/issue-wait-decision {fid}` 를 달고 멈춰라.")


def test_fragment_tail_routes_findings_to_the_coord_issue():
    tail = issues.followup_block(902, 70, False, scope="- 밖: x", fragment_of=900)
    assert 'issue-log 900 "[조각 #902 발견]' in tail
    assert "이슈 조정자에게 따로 보고하지 마라" in tail
    # 일반 판 밖 발사 규칙·금지 줄은 빠지고 조각 줄이 실린다(PF-B1) — 금지 문구가 `--now` 를 이름으로 박는다.
    assert issues._SPAWN_RULE not in tail and "이 세션은 `issue-new --now` 로 떴다" not in tail
    assert "issue-new" not in tail
    assert issues._FRAG_SPAWN in tail
    assert tail.index("조정 이슈 #900") < tail.index("issue-log 900")
    # 조각 꼬리는 `issue-followup` 을 명령으로 싣지 않는다(이슈 #883) — 같은 이슈에 이어붙이라는 말도, 잔여를
    # 후속으로 등록하라는 말도 없다. 공통 꼬리의 안내가 조각에 안 맞는다는 말에만 이름이 나온다.
    assert "issue-followup 902" not in tail and "같은 이슈에 이어붙인다" not in tail
    assert "--size <S|M|L>" not in tail and "--body-file" not in tail


# 조각 갈래가 세션에 주는 지시 전부 — 한 줄씩. 글이 바뀌거나 빠지면 세션이 받는 지시가 조용히 달라진다. 같은 말은
# 한 번만 한다 — 발견 줄·닫기·결정 표식 안내는 서버 거절과 같은 말(`_refusal`)이 이 자리에서 맡는다(이슈 #883).
_FRAG_PIECES = (
    "## 이 판을 끝내는 법 (조정 이슈 #900 의 하위 이슈)\n- 이슈 조정자가 원장으로 하위 이슈를 굴린다",
    # 합격선은 발사문 위 이슈 본문에 실려 꼬리는 그 구획을 가리키기만 한다(이슈 #1674)
    " — 이 하위 이슈 합격선(이슈 조정자가 박음)은 위 이슈 본문의 「## 합격선」 구획",
    ".\n- 판 밖 발견(이 하위 이슈 합격선 밖의 결함·정리거리)과 머지 뒤 남은 일은 후속 이슈로 만들지 마라. "
    + _refusal(900, 902) + "\n",
    "- 머지할 브랜치가 있으면 merge-request 를 먼저 등록한 뒤 issue-close 로 닫아라(`--end <완료|절단|인계>` 필수). ",
    "이슈 조정자에게 따로 보고하지 마라 — 닫힘·머지·결정 필요는 관제소가 전한다.\n",
    # 후속 안내가 조각에 안 맞는 까닭 — 조각의 issue-followup 은 갈래를 가리지 않고 거절된다.
    "- `issue-followup`(`--wait-merge`·`--wait-push` 포함)은 조정 하위 이슈에 안 맞는다 — 관제소가 어느 갈래든 위 문구로 409 거절한다.\n",
)


def test_fragment_tail_pins_every_instruction():
    tail = prompt_pieces.fill_machine(issues.followup_block(902, 70, False, scope="- 밖: x", fragment_of=900))   # 세션이 받는 꼴
    for piece in _FRAG_PIECES:
        assert piece in tail, piece
    assert "".join(_FRAG_PIECES) in tail                       # 한 덩어리 — 순서와 맞붙음
    # 합격선이 없으면 합격선 되비침 줄(둘째 조각)만 빠지고 나머지는 그대로다
    bare = prompt_pieces.fill_machine(issues.followup_block(902, 70, False, fragment_of=900))   # 세션이 받는 꼴
    echo = _FRAG_PIECES[1]
    assert "이 하위 이슈 합격선(이슈 조정자가 박음)" not in bare
    assert "".join(p for p in _FRAG_PIECES if p != echo) in bare


def test_the_fragment_tail_says_each_instruction_once():
    """같은 말을 두 번 하지 않는다 — 발견 줄·닫기·결정 표식 명령은 거절 문구(`_frag_no_continue`)가 한 번 적고 꼬리는
    되풀이하지 않는다. 두 곳에 적으면 한쪽만 고친 날 세션이 갈린 말을 읽고, 말이 더듬어 지시가 흐려진다."""
    for scope in ("- 밖: x", ""):
        tail = prompt_pieces.fill_machine(issues.followup_block(902, 70, False, scope=scope, fragment_of=900))   # 세션이 받는 꼴
        assert tail.count('issue-log 900 "[조각 #902 발견]') == 1, scope
        assert tail.count("issue-wait-decision 902") == 1, scope
        assert tail.count("issue-close 902") == 1, scope
        assert tail.count(_refusal(900, 902)) == 1, scope


# ── 발사문 본문(`session_prompt`) ────────────────────────────────────────────

_SCOPE_WHY_PLAIN = "이 이슈에 다음 회차로 이어붙는다"
_SCOPE_WHY_FRAGMENT = "합격선 안에서 닫을 일과 판 밖 발견(조정 이슈 로그로 넘길 일)이 갈린다"


def test_the_prompt_body_of_a_scopeless_fragment_does_not_promise_a_continuation(conn):
    """합격선이 없는 조각의 발사문 본문이 「합격선 안 잔여가 이 이슈에 다음 회차로 이어붙는다」고 말하면 거짓이다 — 조각은 어느
    갈래로도 이어가지 못하고 꼬리가 반대로 말한다(이슈 #883). 합격선을 기록하라는 지시는 그대로고 이유만 조각에 맞게 간다."""
    cid, fid = _frag(conn, scoped=False)
    p = prompt_pieces.fill_machine(issues.session_prompt(tracker.get(conn, fid)))
    assert f'bin/issue-scope {fid} "<합격선>" --out "<~는 밖>"' in p
    flat = " ".join(p.split())                                  # 문장은 줄바꿈으로 갈릴 수 있다
    assert _SCOPE_WHY_FRAGMENT in flat and _SCOPE_WHY_PLAIN not in flat
    assert "고객 실행 조건" not in flat         # 조각 합격선은 이슈 조정자 몫이다(이슈 #1477)


def test_the_prompt_body_of_a_non_fragment_keeps_the_continuation_reason(conn):
    """반대 상태 — 일반 이슈, 일반 이슈의 자식, 조각의 자식(조각이 아니다)은 종전 문구 그대로 이어붙는다고 말한다."""
    cid, fid = _frag(conn, scoped=False)
    plain = tracker.create(conn, "일반", size="M")
    for iid in (plain, tracker.create(conn, "일반의 후속", size="M", parent_id=plain),
                tracker.create(conn, "하위 이슈의 후속", size="S", parent_id=fid), cid):
        flat = " ".join(issues.session_prompt(tracker.get(conn, iid)).split())
        assert _SCOPE_WHY_PLAIN in flat and _SCOPE_WHY_FRAGMENT not in flat, iid
        assert "「고객 실행 조건」" in flat and "--avoid" in flat, iid     # 두 칸 지시(이슈 #1477)


def test_the_prompt_body_of_a_fragment_with_a_scope_has_no_scope_instruction(conn):
    """합격선이 이미 있는 조각(조정자가 박은 정상 모양)은 기록 지시도 이유도 싣지 않는다 — 종전과 같다."""
    cid, fid = _frag(conn, scoped=True)
    flat = " ".join(issues.session_prompt(tracker.get(conn, fid)).split())
    assert "issue-scope" not in flat and _SCOPE_WHY_FRAGMENT not in flat and _SCOPE_WHY_PLAIN not in flat


@pytest.mark.parametrize("kw", [dict(next_pan=9), dict(scope="- 밖: x"), dict()],
                         ids=["next_pan", "scope", "default"])
def test_fragment_branch_comes_before_next_pan_and_scope(kw):
    """조각 갈래가 다음 판·합격선 갈래보다 앞이다 — 어느 쪽이 같이 와도 조각 줄이 이긴다."""
    tail = issues.followup_block(902, 70, False, fragment_of=900, **kw)
    assert "(조정 이슈 #900 의 하위 이슈)" in tail
    assert "다음 판 #" not in tail and "같은 이슈에 다음 회차를 이어붙인다" not in tail
    assert 'issue-log 9 "[잔여]' not in tail


@pytest.mark.parametrize("kw", [dict(perm_mode="plan"), dict(mode="design"), dict(mode="probe")],
                         ids=["plan", "design", "probe"])
def test_fragment_keeps_the_design_and_probe_tails(kw):
    """조사·설계 꼬리는 조각 갈래보다 앞에서 돌려준다 — 구현 전제의 마무리(issue-close 안내)가 설계
    전용 꼬리의 「닫지 마라」와 한 프롬프트에서 부딪치지 않게."""
    assert (issues.followup_block(902, 70, False, fragment_of=900, **kw)
            == issues.followup_block(902, 70, False, **kw))


def test_plain_tail_is_unchanged():
    tail = issues.followup_block(5, 70, False)
    assert "--now" in tail
    assert issues._SPAWN_RULE in tail and issues._FRAG_SPAWN not in tail
    assert "조정 이슈" not in tail


def _launch_prompt(conn, calls, iid, how):
    """발사해서 `dispatch.run_claude` 가 받은 프롬프트를 돌려준다 — 자동 발사 길과 사람 발사 폼 길."""
    if how == "auto":
        line = issues._auto_launch(conn, iid, {}, auto_next=False)
        assert line.startswith("launched"), line
    else:
        code, page, _loc = issues.handle_session_launch(iid, {"pf_force": ["1"]})
        assert code == 200 and not page, page      # 성공은 상세로 302 — 본문이 비어 있다
    return calls[-1][0][0]


@pytest.mark.parametrize("how", ["auto", "manual"])
def test_launch_prompt_of_a_fragment_carries_the_branch(conn, _isolate_dispatch_run_claude, how):
    cid = tracker.create(conn, "큰 일", size="L", tags="조정")
    fid = tracker.create(conn, "하위 이슈", size="S", parent_id=cid)
    prompt = _launch_prompt(conn, _isolate_dispatch_run_claude, fid, how)
    assert f"[조각 #{fid} 발견]" in prompt and "다음 판 #" not in prompt
    assert issues._FRAG_SPAWN in prompt and issues._SPAWN_RULE not in prompt


@pytest.mark.parametrize("how", ["auto", "manual"])
def test_launch_prompt_of_an_ordinary_child_is_unchanged(conn, _isolate_dispatch_run_claude, how):
    """반대 상태 — 부모가 조정 이슈가 아니면 자식은 조각이 아니다."""
    pid = tracker.create(conn, "부모", size="M")
    kid = tracker.create(conn, "자식", size="S", parent_id=pid)
    prompt = _launch_prompt(conn, _isolate_dispatch_run_claude, kid, how)
    assert issues._SPAWN_RULE in prompt
    assert "[조각 #" not in prompt and issues._FRAG_SPAWN not in prompt


# ── 사슬 백스톱 ─────────────────────────────────────────────────────────────

def test_a_fragment_launches_past_the_chain_backstop(conn, _isolate_dispatch_run_claude):
    """PF-F8b — 백스톱은 트리 전체를 센다. 조각이 12개를 넘으면 조각 발사·결정 재개가 전부
    launch-skipped 가 되니, 조각은 백스톱을 건너뛴다(조각 수는 원장 상한이 묶는다)."""
    cid = tracker.create(conn, "큰 일", size="L", tags="조정")
    frags = [tracker.create(conn, f"하위 이슈 {k}", size="S", parent_id=cid)
             for k in range(issues.MAX_AUTO_CHAIN + 1)]
    assert len(tracker.chain_of(conn, frags[-1])) > issues.MAX_AUTO_CHAIN   # 전제: 백스톱이 걸릴 자리
    for fid in (frags[0], frags[-1]):
        line = issues._auto_launch(conn, fid, {}, auto_next=False)
        assert line.startswith("launched"), line
    assert len(_isolate_dispatch_run_claude) == 2


def test_an_ordinary_chain_at_the_limit_is_still_skipped(conn, _isolate_dispatch_run_claude):
    """반대 상태 — 조각만 백스톱을 건너뛴다. 조정 이슈 밖 사슬은 종전대로 접는다."""
    prev = tracker.create(conn, "0단", size="M")
    for k in range(1, issues.MAX_AUTO_CHAIN):
        prev = tracker.create(conn, f"{k}단", size="M", parent_id=prev)
    assert len(tracker.chain_of(conn, prev)) == issues.MAX_AUTO_CHAIN
    line = issues._auto_launch(conn, prev, {}, auto_next=False)
    assert line.startswith("launch-skipped"), line
    assert _isolate_dispatch_run_claude == []


def test_a_fragment_follow_up_is_still_subject_to_the_chain_backstop(conn, _isolate_dispatch_run_claude):
    """백스톱 면제가 직접 조각뿐인 것은 일부러다 — 합격선 없는 후손은 `issue-followup` 으로 자식을 스스로
    늘릴 수 있어 트리 백스톱이 그 유일한 그물이다. 조각의 후속은 같은 트리여도 종전대로 접힌다."""
    cid = tracker.create(conn, "큰 일", size="L", tags="조정")
    f1 = tracker.create(conn, "하위 이슈1", size="S", parent_id=cid)
    g = tracker.create(conn, "하위 이슈1의 후속", size="S", parent_id=f1)
    for k in range(issues.MAX_AUTO_CHAIN):
        tracker.create(conn, f"하위 이슈 {k + 2}", size="S", parent_id=cid)
    assert len(tracker.chain_of(conn, g)) > issues.MAX_AUTO_CHAIN
    line = issues._auto_launch(conn, g, {}, auto_next=False)
    assert line.startswith("launch-skipped"), line
    assert _isolate_dispatch_run_claude == []


# ── 조각은 `issue-followup` 을 어느 갈래로도 못 쓴다(이슈 #883) ────────────────────────

_SCOPE = "- 안: 원장 헬퍼\n- 밖: 발사 가드"


def _frag(conn, scoped=True):
    """조정 이슈와 그 밑 조각 하나 — (조정 이슈 번호, 조각 번호). 합격선 구획은 조정자가 `issue-scope` 로 박는 꼴이다."""
    cid = tracker.create(conn, "큰 일", size="L", tags="조정")
    fid = tracker.create(conn, "하위 이슈", body=issues.apply_scope("", _SCOPE) if scoped else "",
                         size="S", parent_id=cid)
    return cid, fid


def _issue_count(conn):
    return conn.execute("SELECT COUNT(*) FROM issue").fetchone()[0]


# 갈래 전부 — 같은 이슈에 잇는 길(맨 호출·`--wait-push`·`--no-launch`, 둘 다 주면 push 가 이긴다)과 새 번호를 따는 길
# (`--wait-merge`·`--outside`·합격선 구획 없음)을 가리지 않는다. 어느 쪽이든 거절이고 문구도 같다.
@pytest.mark.parametrize("scoped, kw", [
    (True, dict()),
    (True, dict(wait_push="1")),
    (True, dict(launch="0")),
    (True, dict(wait_push="1", wait_merge="1")),
    (True, dict(wait_merge="1")),
    (True, dict(outside="합격선 밖이다")),
    (True, dict(wait_merge="1", outside="합격선 밖이다")),
    (False, dict()),
    (False, dict(wait_push="1")),
    (False, dict(launch="0")),
    (False, dict(wait_merge="1")),
], ids=["plain", "wait-push", "no-launch", "push-beats-merge", "wait-merge", "outside", "both",
        "no-scope", "no-scope+wait-push", "no-scope+no-launch", "no-scope+wait-merge"])
def test_a_fragment_is_refused_every_follow_up(conn, _isolate_dispatch_run_claude, scoped, kw):
    """#863 — 발사가 꺼진 조각이 머지 뒤 이어가면 이슈는 doing 으로 남고 세션만 멈춰 조정자에게 닫힘·발견이 안 갔다.
    그래서 갈래를 가리지 않고 거절한다. 발사가 켜진 조각(세션 `auto_next=1`)으로 재서, 옛 이어가기 갈래라면 여기서
    세션이 떴을 자리에서도 아무것도 안 만들고 남기지 않고 띄우지 않는다."""
    cid, fid = _frag(conn, scoped=scoped)
    tracker.add_session(conn, fid, "i1x1", bg_id="abcd1234", auto_next=1)
    before = (_issue_count(conn), len(tracker.logs(conn, fid)), tracker.get(conn, fid)["tags"])
    code, text = issues.handle_handoff_api(fid, "잔여", "상세", bg="abcd1234", **kw)
    assert code == 409, text
    assert text == _refusal(cid, fid), text
    assert (_issue_count(conn), len(tracker.logs(conn, fid)), tracker.get(conn, fid)["tags"]) == before
    assert _isolate_dispatch_run_claude == []


def test_the_refusal_fits_the_cli_cut_at_the_widest_numbers(monkeypatch):
    """`bin/issue-followup` 이 409 본문을 잘라 낸다(`등록하지 못했다 409: {detail[:N]}`) — 잘리면 끝의
    `issue-wait-decision` 안내가 사라진다. 번호가 가장 넓을 때(6자리, `coord.FINDING_RE` 의 상한)도, `CLI_BIN` 이
    120자인 사이트(사이트 설정이 없는 설치는 절대경로다 — 이슈 #1052)에서도 자르는 길이 안에 든다."""
    with open(os.path.join(os.path.dirname(issues.__file__), "bin", "issue-followup"), encoding="utf-8") as f:
        cut = int(re.search(r"등록하지 못했다 \{e\.code\}: \{detail\[:(\d+)\]\}", f.read()).group(1))
    monkeypatch.setattr(config, "CLI_BIN", "/" + "x" * 119)
    text = issues._frag_no_continue(999999, 999999)
    assert len(text) <= cut, (len(text), cut)
    assert text == _refusal(999999, 999999)


def test_the_tail_and_the_refusal_say_the_same_words(conn, monkeypatch):
    """이슈 #883 합격선 — 도구의 거절과 조각 발사문 꼬리가 같은 말을 한다. 한쪽만 고치면 세션이 꼬리에서 읽은 말과
    거절에서 읽은 말이 갈린다. 글자가 같은 것만으로는 모자란다(손으로 베낀 두 벌도 오늘은 같다) — 두 자리가 한
    함수(`_frag_no_continue`)를 읽는지는 그 함수를 표지로 바꿔 본다."""
    cid, fid = _frag(conn)
    _code, refusal = issues.handle_handoff_api(fid, "잔여", "상세")
    assert refusal in prompt_pieces.fill_machine(
        issues.followup_block(fid, 70, False, scope=_SCOPE, fragment_of=cid))
    monkeypatch.setattr(issues, "_frag_no_continue", lambda i, c, **kw: f"표지 {i}/{c}")
    assert issues.handle_handoff_api(fid, "잔여", "상세") == (409, f"표지 {fid}/{cid}")
    assert f"표지 {fid}/{cid}" in issues.followup_block(fid, 70, False, fragment_of=cid)


def test_the_coordinator_slot_refusal_comes_before_the_fragment_refusal(conn):
    """순서는 조정자 칸 409 → 404 → 조각 409 → 나머지다 — 현재 조정자의 호출이 조각 이슈를 가리켜도 「coord-handover
    로 넘긴다」가 먼저다(`tests/test_coord_handover.py` 의 거절과 짝). 다른 세션의 같은 호출은 조각 거절이다."""
    cid, fid = _frag(conn)
    tracker.coord_slot_set(conn, "", "cccccccc", 1)
    code, text = issues.handle_handoff_api(fid, "잔여", "상세", bg="cccccccc")
    assert code == 409 and text.startswith("이슈 조정자는 coord-handover 로 넘긴다"), text
    code, text = issues.handle_handoff_api(fid, "잔여", "상세", bg="bbbbbbbb")
    assert (code, text) == (409, _refusal(cid, fid))


@pytest.mark.parametrize("has_parent", [False, True], ids=["root", "child-of-plain-parent"])
@pytest.mark.parametrize("kw", [dict(), dict(wait_push="1"), dict(launch="0")],
                         ids=["plain", "wait-push", "no-launch"])
def test_an_ordinary_issue_still_continues_in_the_same_issue(conn, kw, has_parent):
    """반대 상태 — 조각이 아닌 이슈(부모가 조정 이슈가 아닌 자식 포함)는 합격선이 있으면 종전대로 같은 이슈에 잇는다.
    `--wait-push`·`--no-launch` 도 그대로다."""
    parent = tracker.create(conn, "일반 부모", size="M") if has_parent else None
    iid = tracker.create(conn, "일반 이슈", body=issues.apply_scope("", _SCOPE), size="M", parent_id=parent)
    before = _issue_count(conn)
    code, text = issues.handle_handoff_api(iid, "잔여", "상세", **kw)
    assert code == 200, text
    assert text.splitlines()[0].startswith(f"continue #{iid}")
    assert _issue_count(conn) == before
    assert any(r["text"].startswith("[잔여]") for r in tracker.logs(conn, iid))


@pytest.mark.parametrize("has_parent", [False, True], ids=["root", "child-of-plain-parent"])
@pytest.mark.parametrize("scoped, kw", [
    (False, dict(wait_merge="1")),       # 합격선 이슈의 --wait-merge 는 같은 이슈에서 기다린다(이슈 #1779 D2-3)
    (True, dict(outside="합격선 밖이다")),
    (False, dict()),
], ids=["wait-merge", "outside", "no-scope"])
def test_an_ordinary_issue_still_gets_a_child_follow_up(conn, scoped, kw, has_parent):
    """반대 상태 — 조각이 아닌 이슈(부모가 조정 이슈가 아닌 자식 포함)는 종전대로 새 번호를 딴다."""
    parent = tracker.create(conn, "일반 부모", size="M") if has_parent else None
    iid = tracker.create(conn, "일반 이슈", body=issues.apply_scope("", _SCOPE) if scoped else "",
                         size="M", parent_id=parent)
    before = _issue_count(conn)
    code, text = issues.handle_handoff_api(iid, "잔여", "상세", **kw)
    assert code == 200, text
    assert text.splitlines()[0].startswith("followup #")
    assert _issue_count(conn) == before + 1


@pytest.mark.parametrize("scoped, first, made", [(True, "continue #", 0), (False, "followup #", 1)],
                         ids=["scope-continues", "no-scope-makes-a-child"])
def test_a_fragments_own_child_is_not_a_fragment(conn, scoped, first, made):
    """조각 판정은 직접 부모(`coord.parent_coord`)뿐이다 — 조각의 자식(조정 이슈의 손자)은 조각이 아니라서 종전대로
    잇거나 새 번호를 딴다. 거절이 조각 트리 전체로 번지면 후속을 못 만드는 조각의 손자가 막힌다."""
    _cid, fid = _frag(conn)
    gid = tracker.create(conn, "하위 이슈의 후속", body=issues.apply_scope("", _SCOPE) if scoped else "",
                         size="S", parent_id=fid)
    before = _issue_count(conn)
    code, text = issues.handle_handoff_api(gid, "잔여", "상세")
    assert code == 200, text
    assert text.startswith(first), text
    assert _issue_count(conn) == before + made


def _load_cli():
    path = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "bin", "issue-followup")
    loader = importlib.machinery.SourceFileLoader("issue_followup_cli", path)
    mod = importlib.util.module_from_spec(importlib.util.spec_from_loader(loader.name, loader))
    loader.exec_module(mod)
    return mod


@pytest.mark.parametrize("flags", [["--size", "S"], ["--wait-merge"]], ids=["plain", "wait-merge"])
def test_the_cli_shows_the_refusal_to_the_session(conn, tmp_path, monkeypatch, flags):
    """라우트와 `bin/issue-followup` 을 지나서도 세션이 거절 사유와 조정 이슈 번호를 읽는다 — CLI 는 409 본문을
    300자까지 `등록하지 못했다 409: …` 로 낸다. 맨 호출(#863 이 부른 꼴 — 플래그는 `--size` 뿐)도 거절이다."""
    monkeypatch.setattr(console, "_read_token", lambda: "tok")
    monkeypatch.setattr(console, "OPS_LOG", str(tmp_path / "ops.log"))
    monkeypatch.setenv("WATCHDOG_TOKEN", "tok")
    cid, fid = _frag(conn)
    before = _issue_count(conn)
    cli = _load_cli()
    with LiveConsole() as c:
        monkeypatch.setenv("WATCHDOG_OPS", c.base)
        with pytest.raises(SystemExit) as exc:
            cli.main(["issue-followup", str(fid), "머지 뒤 확인", *flags])
    assert str(exc.value) == "등록하지 못했다 409: " + _refusal(cid, fid)
    assert _issue_count(conn) == before
