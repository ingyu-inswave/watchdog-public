"""이슈 #1215 — 태그 `ux` 인 이슈의 발사 프롬프트에 화면 이슈 조각(`ui-ux-expert` 조건부 발사 지시)을 싣는다.

설계 `specs/2026-10-20-ux-agent-1215-design.md` 4.3·5: 태그 판정은 쉼표로 쪼갠 원소가 정확히 `ux` 인지(부분
일치 아님), 처리·설계에만 싣고 조사만에는 안 싣는다, 태그가 없으면 종전 문구와 바이트가 같다.
"""
import issues
import prompt_pieces
import tracker

FRAG = issues.UX_AGENT_INSTR
MODES = ("do", "design", "probe")


def _row(tags="", body="본문"):
    conn = tracker.connect()
    iid = tracker.create(conn, "제목", body=body, size="M", tags=tags)
    row = tracker.get(conn, iid)
    conn.close()
    return row


def test_untagged_prompt_has_no_fragment():
    for tags in ("", "관제소,agent"):
        row = _row(tags)
        for mode in MODES:
            p = issues.session_prompt(row, mode)
            assert "ui-ux-expert" not in p, (tags, mode)
            assert "태그 ux" not in p, (tags, mode)


def test_ux_tag_only_adds_the_fragment():
    """태그만 다른 두 행의 프롬프트를 견주어, `ux` 가 바꾸는 바이트가 조각 한 덩이뿐임을 잰다.

    옛 함수를 테스트에 베끼지 않고 종전 바이트 동일을 재는 방법: 같은 행(같은 번호·본문·블록)을 복사해 태그만
    `a,ux` / `a,uxx` 로 갈라 둔다. 둘의 차이는 머리의 「태그:」 한 줄과 조각뿐이어야 하므로, 앞쪽에서 조각을
    빼고 태그 글자를 맞춘 결과가 뒤쪽과 바이트가 같으면 조각 밖은 하나도 안 바뀐 것이다. `a,uxx` 쪽은 조각이
    안 붙는 행이라(아래 부분 일치 테스트) 그 프롬프트가 곧 종전 문구다."""
    base = _row()
    tagged = dict(base, tags="a,ux")
    plain = dict(base, tags="a,uxx")
    for mode in MODES:
        p_tagged = issues.session_prompt(tagged, mode)
        p_plain = issues.session_prompt(plain, mode)
        assert "태그: a,ux /" in p_tagged and "태그: a,uxx /" in p_plain, mode
        assert (p_tagged.replace(FRAG, "").replace("태그: a,ux /", "태그: a,uxx /")
                == p_plain), mode


def test_ux_tag_adds_fragment_once_except_probe():
    for tags in ("관제소,ux,agent", " ux ", "a, ux ,b"):
        row = _row(tags)
        assert issues.session_prompt(row, "do").count(FRAG) == 1, tags
        assert issues.session_prompt(row, "design").count(FRAG) == 1, tags
        assert issues.session_prompt(row, "probe").count(FRAG) == 0, tags


def test_partial_match_does_not_trigger():
    for tags in ("uxd", "ux-old", "aux", "관제소ux", "ui"):
        row = _row(tags)
        for mode in MODES:
            assert "ui-ux-expert" not in issues.session_prompt(row, mode), (tags, mode)


def test_fragment_sits_after_opening_and_before_scope():
    """조각은 「## 지침」 머리 뒤, 합격선 기록 지시(issue-scope) 앞 — 착수 때 읽히는 자리다. 세션이 받는 꼴
    (`fill_machine`)로 잰다."""
    row = _row("ux")   # 본문에 합격선 구획이 없어 scope_instr 이 실린다
    opening_end = {
        "do": "방법은 watchdog:session-report 스킬 ⓪.\n",
        "design": "하나를 권고하라.\n",
    }
    for mode, end in opening_end.items():
        p = prompt_pieces.fill_machine(issues.session_prompt(row, mode))
        i_open, i_frag, i_scope = p.index("## 지침"), p.index(FRAG), p.index("issue-scope")
        assert i_open < i_frag < i_scope, mode
        assert p.index(end) + len(end) == i_frag, mode   # 머리 바로 뒤
