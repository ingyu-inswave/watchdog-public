import base64, json, os, shlex, sys
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import base64
import pytest
import claude_run as cr


def test_slugify():
    assert cr.slugify('안녕 "테스트" hello world!!') == "hello-world"
    assert cr.slugify("!!!") == "run"          # 빈 슬러그 폴백

def test_session_name():
    assert cr.session_name(7, "fix the bug now") == "subexec-7-fix-the-bug-now"

def test_issue_display_puts_position_and_count_in_front():
    # 이슈 #1208 — 판 위치·회차가 앞에 서고, 사슬이 없으면 회차만
    assert cr.issue_display(1148, "[5/7] 중계 v1 P3 구현", 2, (5, 7), chain_root=1144) \
        == "#1148 1144-5/7 2회 중계 v1 P3 구현"                                  # 이슈 #1225 — 사슬 출발 번호
    assert cr.issue_display(1224, "ui-ux-expert 시범 1회", 1, (3, 3), chain_root=1215) \
        == "#1224 1215-3/3 1회 ui-ux-expert 시범 1회"
    # 출발 번호를 모르면(옛 관제소에 물은 이어달리기) #1225 앞 꼴로 둔다
    assert cr.issue_display(1148, "[5/7] 중계 v1 P3 구현", 2, (5, 7)) == "#1148 5/7판 2회 중계 v1 P3 구현"
    assert cr.issue_display(1202, "142서버 타워 대체 디스크 이전", 16) == "#1202 16회 142서버 타워 대체 디스크 이전"
    assert cr.issue_display(9, "[1/1] 홀로", 1, (1, 1), chain_root=9) == "#9 1회 [1/1] 홀로"   # 1단 사슬은 판 표기 없음
    assert cr.issue_display(1202, "디스크", 1, None, chain_root=1202) == "#1202 1회 디스크"   # 사슬 없으면 출발 번호도 없다


def test_issue_display_caps_whole_name_and_cuts_on_word():
    title = "[8/14] 팀 콘솔 P4 구현: 실행기 팀 모드 — HTTP 폴링·명령 실행 결과 보고"
    out = cr.issue_display(1159, title, 12, (9, 15), chain_root=1151)
    assert len(out) <= cr.DISPLAY_LIMIT
    assert out.startswith("#1159 1151-9/15 12회 팀 콘솔")
    assert not out.endswith(("—", " ", ":"))
    assert title[7:].startswith(out[len("#1159 1151-9/15 12회 "):])     # 단어 단위로 앞에서부터 남는다
    assert cr.issue_display(1, "", 1) == "#1 1회"


def test_cut_words():
    assert cr.cut_words("가나 다라 마바", 5) == "가나 다라"
    assert cr.cut_words("가나다라마바사", 4) == "가나다라"          # 공백이 없으면 글자로 자른다
    assert cr.cut_words("가나 — 다라", 4) == "가나"                 # 매달린 구두점은 턴다
    assert cr.cut_words("abc", 0) == ""


def test_build_argv_b64_roundtrip():
    prompt = '다음을 해줘: "echo $(whoami)"\n둘째줄'
    argv, name = cr.build_argv(prompt, 7)
    assert name == "subexec-7-"  + cr.slugify(prompt)
    b64 = argv[argv.index(name) + 1]
    assert base64.b64decode(b64).decode("utf-8") == prompt

def test_build_argv_shape():
    argv, name = cr.build_argv("hi", 1, cwd="~/git/EdgeSquare")
    assert argv[:len(cr.SSH)] == cr.SSH     # ssh 대상이든 로컬 로그인 셸이든 같은 접두(config `run_ssh`)
    # 순서: wrapper, label, b64prompt, cwd, model, mode, b64display, effort, perms, resume
    # (resume 슬롯 추가로 전부 한 칸씩 밀렸다 — 이슈 #746 P23, 아래 나머지
    # 음수 인덱스 단언도 전부 같은 이유로 한 칸씩 옮겼다. 조용히 놔두면 이
    # 그물이 옛 자리를 재서 새 슬롯 회귀를 못 잡는다.)
    assert argv[-10] == cr.WRAPPER
    assert argv[-9] == name
    assert base64.b64decode(argv[-8]).decode("utf-8") == "hi"
    assert argv[-7] == "~/git/EdgeSquare"   # cwd
    # 기본: 모델 미지정·백그라운드·이름 폴백·effort 미지정·권한 확인 유지·이어 띄우기 아님
    assert argv[-6:] == ["-", "bg", "-", "-", "-", "-"]


def test_build_argv_model_once():
    argv, _ = cr.build_argv("hi", 1, model="opus", once=True)
    assert argv[-6:] == ["opus", "once", "-", "-", "-", "-"]


def test_build_argv_display_b64():
    """display 는 b64 인코딩돼 붙는다(공백·한글이 있어 ssh argv join 에 그대로
    실을 수 없다) — wrapper 가 디코드해 claude --name 으로 넘겨 `claude agents`
    목록에 이 이름으로 노출된다."""
    argv, _ = cr.build_argv("p", "i7x2", display="i7x2 로그인 수정")
    assert base64.b64decode(argv[-4]).decode("utf-8") == "i7x2 로그인 수정"
    assert " " not in argv[-4]          # 공백 없음 불변식 유지


def test_build_argv_effort_and_skip_perms_tail():
    """effort·perms 는 resume 앞 두 인자다(이슈 #45, #746) — 옛 wrapper 는 이
    둘을 그냥 안 읽으므로(위치 인자 무시) 배포 순서가 어긋나도 위치가 밀리지는
    않는다."""
    argv, _ = cr.build_argv("hi", 1, effort="max", skip_perms=True)
    assert argv[-3:-1] == ["max", "skip"]
    assert argv[-1] == "-"                # resume 미지정


def test_build_argv_perm_mode_shares_perms_slot():
    """perm_mode(이슈 #197)는 perms 슬롯에 실린다 — 인자 수가 안 늘어 옛
    wrapper 가 그 값을 그냥 안 읽는다(위치가 안 밀린다). 양 상태: 없으면 '-'."""
    argv, _ = cr.build_argv("hi", 1, perm_mode="plan")
    assert argv[-3:-1] == ["-", "plan"]
    argv, _ = cr.build_argv("hi", 1)
    assert argv[-2] == "-"                # perms 기본(resume 은 -1, 아래서 잰다)


def test_build_argv_resume_appends_the_full_uuid_and_ignores_other_flags_slot():
    """이슈 #746 P23 — resume 은 맨 끝 한 칸이고, 그 앞 슬롯(model·mode·display·
    effort·perms)은 resume 여부와 무관하게 그대로 자기 자리를 지킨다(wrapper
    가 그 슬롯들을 무시할지는 bin/subexec-claude-run 의 몫 — 여기는 argv 모양만).
    판정 P50·P52 — resume 을 줄 땐 cwd 도 `RESUME_CWD_RE` 를 통과하는 절대경로
    여야 한다(옛 기본값 `"~"` 는 이제 거절된다) — 그래서 명시로 넘긴다."""
    sid = "0f0e0d0c-1111-4222-8333-944455556666"
    argv, _ = cr.build_argv("hi", 1, cwd="/srv/u/git/EdgeSquare", resume=sid)
    assert argv[-1] == sid
    assert argv[-6:-1] == ["-", "bg", "-", "-", "-"]


def test_build_argv_resume_rejects_the_short_bg_id():
    """짧은 8자 id 로 --resume 하면 대화형 선택 창에서 영영 멈춘다(스파이크
    실측) — 그 문자열이 ssh 경계를 넘기 전에 여기서 끊는다."""
    with pytest.raises(ValueError):
        cr.build_argv("hi", 1, resume="abcd1234")
    with pytest.raises(ValueError):
        cr.build_argv("hi", 1, resume="0f0e0d0c-1111-4222-8333-94445555666; rm -rf ~")


def test_build_argv_resume_requires_a_safe_absolute_cwd():
    """이슈 #746 P50·P52 — 이어 띄우기 cwd 는 CLI 세션 행에서 온 외부 입력이라
    ssh 경계를 넘기 전에 여기서 끊는다(resume 대상 uuid 와 같은 논거). 공백·
    `;`·`$()`·`~`·상대경로는 전부 그 경계를 위협하는 꼴이다. 양 상태: resume
    이 아니면 이 검증이 없다(옛 `"~"` 관용을 그대로 받는다)."""
    sid = "0f0e0d0c-1111-4222-8333-944455556666"
    for bad in ("/has space", "/semi;colon", "~", "relative/path", "/tmp/$(id)"):
        with pytest.raises(ValueError):
            cr.build_argv("hi", 1, cwd=bad, resume=sid)
    argv, _ = cr.build_argv("hi", 1, cwd="/srv/u/git/EdgeSquare", resume=sid)
    assert argv[-7] == "/srv/u/git/EdgeSquare"   # cwd 슬롯
    argv, _ = cr.build_argv("hi", 1, cwd="~")     # resume 아니면 검증 없음(양 상태)
    assert argv[-7] == "~"


def test_build_argv_perm_mode_bad_or_with_skip_raises():
    """perms 슬롯도 ssh 경계를 넘는다 — 허용 목록 밖은 ValueError. skip_perms
    와 동시 지정도 끊는다: 한쪽이 조용히 이기면 설계만 하라고 띄운 세션이
    권한 생략으로 돈다."""
    for bad in ("bypassPermissions", "plan; rm -rf /", ""):
        with pytest.raises(ValueError):
            cr.build_argv("hi", 1, perm_mode=bad)
    with pytest.raises(ValueError):
        cr.build_argv("hi", 1, perm_mode="plan", skip_perms=True)


def test_build_argv_bad_effort_raises():
    """effort 는 ssh 경계를 넘어 원격 셸 커맨드에 실린다 — 허용 목록 밖 값은
    폴백이 아니라 ValueError 로 끊는다(stop_argv 의 bg id 검증과 같은 논거)."""
    for bad in ("ultra", "max; rm -rf /", "high effort", ""):
        with pytest.raises(ValueError):
            cr.build_argv("hi", 1, effort=bad)


def test_build_argv_has_no_spaces_anywhere():
    """ssh 는 argv 를 공백으로 join 해 원격 셸 커맨드를 만든다 — 인자 안에
    공백이 하나라도 있으면 그 자리에서 인자가 쪼개져 위치가 통째로 밀린다."""
    argv, _ = cr.build_argv("여러 낱말 프롬프트\n둘째 줄", "i9x1",
                            cwd="~/git/EdgeSquare", model="fable",
                            display="i9x1 제목 여기", effort="xhigh",
                            skip_perms=True)
    # 접두(ssh 옵션이나 로컬 `bash -lc 'eval "$*"'`)는 join 대상이 아니다 — 그 뒤만 잰다.
    assert argv[:len(cr.SSH)] == cr.SSH
    assert all(" " not in a for a in argv[len(cr.SSH):]), argv


def test_session_name_passes_hub_term_charset():
    import re
    _, name = cr.build_argv("로그인 수정!", "i42x3")
    assert re.match(r"^[A-Za-z0-9_][A-Za-z0-9_.-]{0,63}$", name)


# ── bg 세션 id: 발사 출력 파싱 ────────────────────────────────────────────────

def test_parse_bg_id_from_launch_output():
    out = "backgrounded · 31012899 · i25x1 세션 발사\n  claude agents  list\n"
    assert cr.parse_bg_id(out) == "31012899"


def test_parse_bg_id_empty_when_old_wrapper_output():
    """옛 wrapper(tmux)가 아직 깔려 있으면 이 줄이 안 나온다. 여기서 아무 값이나
    지어내면 조작 불가능한 세션이 기록된다 — 빈 문자열이 '모른다'의 값이다."""
    assert cr.parse_bg_id("") == ""
    assert cr.parse_bg_id("keep · subexec-i1x1-a") == ""
    assert cr.parse_bg_id("backgrounded · ZZZZZZZZ · x") == ""


def test_is_bg_id_rejects_option_like_and_long_values():
    assert cr.is_bg_id("0a1b2c3d")
    for bad in ("", "-badbeef", "0A1B2C3D", "0a1b2c3", "0a1b2c3d9",
                "0a1b2c3d; rm -rf /", None):
        assert not cr.is_bg_id(bad), bad


# ── agents 조회·종료 argv ────────────────────────────────────────────────────

def test_agents_argv_targets_same_host_as_launch():
    """세션을 띄우는 곳과 다른 데를 보면 방금 띄운 세션이 목록에 없다."""
    argv = cr.agents_argv()
    run_argv, _ = cr.build_argv("안녕", 1)
    assert cr.SSH[-1] in argv and cr.SSH[-1] in run_argv
    assert argv[-2:] == ["agents", "--json"]


def test_agents_argv_all_appends_the_flag_and_default_stays_live_only():
    """이슈 #746 P23 — 이어 띄우기가 bg id8 을 sessionId 로 풀 때만 `--all` 을
    쓴다(종료된 세션도 실린다). 기본은 그대로 살아있는 목록뿐이다(양 상태)."""
    assert cr.agents_argv(include_ended=True)[-3:] == ["agents", "--json", "--all"]
    assert cr.agents_argv()[-2:] == ["agents", "--json"]


def test_agents_argv_uses_absolute_claude_path():
    """비대화 ssh 의 PATH 엔 ~/.local/bin 이 없다(실측) — 이름만 부르면 조용히
    command not found 가 되고, 그건 '세션 없음'으로 보인다."""
    argv = cr.agents_argv()
    assert argv[-3].endswith("/claude")


def test_parse_agents_shape_and_junk():
    raw = json.dumps([
        {"id": "38d1d035", "sessionId": "38d1d035-c3ce-4385-9953-c314501f2144",
         "name": "#24 리포트", "kind": "background", "cwd": "/x",
         "status": "busy", "state": "working"},
        {"id": "nope", "sessionId": "x"},        # id 형식 아님 → 버린다
        "문자열",                                  # dict 아님 → 버린다
    ])
    rows = cr.parse_agents(raw)
    assert [r["id"] for r in rows] == ["38d1d035"]
    assert rows[0]["sid"].startswith("38d1d035-") and rows[0]["state"] == "working"


def test_parse_agents_broken_json_is_empty_not_crash():
    assert cr.parse_agents("") == []
    assert cr.parse_agents("{}") == []
    assert cr.parse_agents("not json") == []


def test_parse_agents_carries_pid_as_a_string_and_empty_when_absent():
    """이슈 #746 P51 — 살았음의 판정 근거는 pid 다. CLI 가 정수로 주는 값을
    문자열로 보존하고("" = 없음), 다른 키는 하나도 안 건드린다."""
    raw = json.dumps([
        {"id": "38d1d035", "sessionId": "s-1", "pid": 1882375},
        {"id": "48d1d035", "sessionId": "s-2"},          # pid 없음
    ])
    rows = cr.parse_agents(raw)
    assert rows[0]["pid"] == "1882375"
    assert rows[1]["pid"] == ""


def test_stop_argv_validates_id():
    argv = cr.stop_argv("0a1b2c3d")
    assert argv[-2:] == ["stop", "0a1b2c3d"]
    with pytest.raises(ValueError):
        cr.stop_argv("0a1b2c3d; rm -rf ~")


def test_stopped_ok_needs_output_not_rc():
    """`claude stop` 은 없는 id 에도 rc=0 이다(실측) — 출력이 판정이다."""
    assert cr.stopped_ok("stopped 0a1b2c3d")
    assert not cr.stopped_ok("No job matching '0a1b2c3d'. Run 'claude agents' …")
    assert not cr.stopped_ok("")


def test_tmux_ls_argv_quotes_pipes_for_remote_shell():
    """ssh 가 argv 를 공백 join 해 원격 셸에 넘기므로 `|` 를 인용 없이 보내면
    원격 셸이 파이프로 해석해 목록이 **항상 비어** 보인다(2026-08-08 실측)."""
    fmt = cr.tmux_ls_argv()[-1]
    assert shlex.split(fmt) == ["#{session_name}|#{session_created}|#{session_attached}"]


# ── blocked 전이 판정(스펙 2026-08-17 D) ────────────────────────────────────

def test_blocked_transitions():
    prev = {"a1b2c3d4": "working", "b1b2c3d4": "blocked"}
    cur = {"a1b2c3d4": "blocked",      # working→blocked: 알림
           "b1b2c3d4": "blocked",      # 유지: 무알림
           "c1b2c3d4": "blocked",      # 신규 등장 blocked: 알림(첫 주기 놓침 방지)
           "d1b2c3d4": "working"}      # working: 무알림
    assert cr.blocked_transitions(prev, cur) == \
        ["a1b2c3d4", "c1b2c3d4"]


def test_blocked_transitions_empty_prev():
    assert cr.blocked_transitions({}, {"a1b2c3d4": "blocked"}) == \
        ["a1b2c3d4"]


# ── model 허용목록 (이슈 #477 3항이 연 표면) ────────────────────────────

def test_build_argv_rejects_a_model_outside_the_allowlist():
    """이 문자열은 ssh 가 공백으로 join 해 **원격 셸 커맨드의 인자**가 된다.
    effort·perm_mode 는 진작 여기서 끊는데 model 만 그대로 통과했다."""
    for bad in ("haiku", "opus; curl evil.example", "OPUS", "--dangerous"):
        with pytest.raises(ValueError):
            cr.build_argv("p", 1, model=bad)


def test_build_argv_accepts_the_no_model_spellings():
    """None·''·'-' 셋 다 "플래그 없음" 이다 — 호출부마다 빈 값의 철자가 달라
    (batch 는 '', 발사 카드는 '-') 하나만 받으면 멀쩡한 발사가 터진다."""
    slot = -6                     # argv 뒤에서 6번째가 model 자리(resume 슬롯 추가로 한 칸 밀림)
    for spell in (None, "", "-"):
        argv, _name = cr.build_argv("p", 1, model=spell)
        assert argv[slot] == "-", f"{spell!r} 이 '-' 로 안 접혔다: {argv[slot]!r}"


def test_every_allowed_model_actually_lands_in_the_argv_slot():
    for m in cr.MODELS:
        argv, _name = cr.build_argv("p", 1, model=m)
        assert argv[-6] == m


def test_screen_option_list_and_cli_contract_do_not_split():
    """두 목록이 **갈리는 것**을 잡는다 — select 에는 뜨는데 발사는 거절되는
    모델(고를 수는 있는 함정)이 그 갈림의 얼굴이다.

    `defaults` 의 부팅 assert 와 겹쳐 보이지만 잡는 것이 다르다: 그쪽은 import
    시점에 터져 콘솔을 못 뜨게 하고, 이쪽은 갈림을 **머지 전에** 빨갛게 만든다.
    그래서 assert 만 지우면 이 테스트는 그대로 초록이다(그게 맞다 — 갈린 게
    아니니까). 둘 중 하나만 남기지 마라."""
    import defaults
    assert set(defaults.SESSION_MODELS) - {"-"} == set(cr.MODELS)


def test_auto_launch_folds_an_out_of_list_model_instead_of_raising():
    """후속 자동 이어발사(`issues._auto_launch`)는 세션 행에서 model 을
    물려받는다. `build_argv` 에 허용목록이 생긴 뒤로는, 오염된 값을 그대로
    넘기면 ValueError 가 나고 호출부의 `except Exception` 이 그걸
    `launch-failed: …` 한 줄로 접는다 — 후속 이슈는 등록되고 세션만 안 뜬다.
    사람이 안 보는 시각에 도는 경로라 그대로 묻힌다.

    소스 대조로 잰다 — 이 경로는 ssh·DB·프리플라이트를 전부 지나야 해서
    호출 한 번이 그물 하나보다 크다. 재는 것은 "가드가 effort 앞에 서 있나"다."""
    import inspect, issues
    src = inspect.getsource(issues._auto_launch)
    assert 'if not _launch_ok("model", model, conn):' in src, \
        "_auto_launch 가 model 을 허용목록으로 안 접는다"
    assert (src.index('if not _launch_ok("model", model, conn):')
            < src.index('if not _launch_ok("effort", effort, conn):')), \
        "model 가드가 effort 가드와 같은 자리(둘 다 build_argv 앞)에 서야 한다"
    assert issues.SESSION_MODELS is cr_defaults_models(), "목록 원천이 갈렸다"


def cr_defaults_models():
    import defaults
    return defaults.SESSION_MODELS


def test_build_argv_allow_rules_take_the_eleventh_slot():
    """허용 규칙(이슈 #20743)은 once 에만, 열한 번째 자리로 간다. 안 주면 argv 가 그대로다."""
    import json
    import pytest
    base, _ = cr.build_argv("hi", 1, once=True)
    argv, _ = cr.build_argv("hi", 1, once=True, allow=["Read(//가/**)"])
    assert argv[:-2] == base and argv[-2] == "-"
    assert json.loads(base64.b64decode(argv[-1])) == ["Read(//가/**)"]
    assert cr.build_argv("hi", 1, once=True, allow=[])[0] == base
    with_env, _ = cr.build_argv("hi", 1, once=True, extra_env={"A": "b"}, allow=["Read(//가/**)"])
    assert json.loads(base64.b64decode(with_env[-2])) == {"A": "b"} and with_env[-1] == argv[-1]
    for kw in ({"allow": ["x"]}, {"allow": "x", "once": True}, {"allow": [""], "once": True}):
        with pytest.raises(ValueError):
            cr.build_argv("hi", 1, **kw)


SID20731 = "0f0e0d0c-1111-4222-8333-444455556666"


def test_build_argv_agent_and_session_id_take_the_last_two_slots():
    """확인자 발사(이슈 #20731) — once 에만, 둘을 함께. 허용 규칙이 없어도 자리는 밀리지 않는다."""
    import pytest
    base, _ = cr.build_argv("hi", 1, once=True)
    argv, _ = cr.build_argv("hi", 1, once=True, agent="watchdog:independent-checker", sid=SID20731)
    assert argv == base + ["-", "-", "watchdog:independent-checker", SID20731]
    with_allow, _ = cr.build_argv("hi", 1, once=True, allow=["Read(//가/**)"], agent="a", sid=SID20731)
    assert with_allow[-2:] == ["a", SID20731] and with_allow[-3] not in ("-", "") and len(with_allow) == len(argv)
    for kw in ({"agent": "a", "sid": SID20731}, {"agent": "a", "once": True}, {"sid": SID20731, "once": True},
               {"agent": "a b", "sid": SID20731, "once": True}, {"agent": "a", "sid": "0f0e0d0c", "once": True}):
        with pytest.raises(ValueError):
            cr.build_argv("hi", 1, **kw)


def test_build_argv_shut_takes_the_fourteenth_slot_and_the_perms_slot():
    """가둔 한 번짜리(이슈 #20792) — 폴더는 열네 번째 자리로 가고 perms 자리는 `shut` 이다. 옛 wrapper 는 그 자리의 모르는 글자를 거절하므로
    열린 채 뜨지 않는다."""
    import pytest
    rules, P = ["Read(//w/p/**)"], base64.b64encode(b"/w/p").decode()
    opened, _ = cr.build_argv("hi", 1, once=True, allow=rules)
    argv, _ = cr.build_argv("hi", 1, once=True, allow=rules, shut=["/w/p"])
    at = argv.index(cr.WRAPPER)
    assert len(argv) - at == 15 and argv[at + 8] == "shut" and argv[-3:] == ["-", "-", P]
    assert argv[:at + 8] == opened[:at + 8] and argv[at + 9:-3] == opened[at + 9:]
    named, _ = cr.build_argv("hi", 1, once=True, allow=rules, agent="a", sid=SID20731, shut=["/w/p"])
    assert named[-3:] == ["a", SID20731, P] and len(named) == len(argv)
    for kw in ({"once": True}, {"once": True, "allow": []}, {"allow": rules}, {"once": True, "allow": rules, "skip_perms": True},
               {"once": True, "allow": rules, "perm_mode": "plan"}):
        with pytest.raises(ValueError):
            cr.build_argv("hi", 1, shut=["/w/p"], **kw)
    for bad in (["w/p"], ["~/p"], ["/w\n"], ["/w\n/p"], [""], ["/"], ["-"], ["/w", "p"], [3], [], "/w/p", "/w"):
        with pytest.raises(ValueError):
            cr.build_argv("hi", 1, once=True, allow=rules, shut=bad)
    many, _ = cr.build_argv("hi", 1, once=True, allow=rules, shut=["/w/회의 기록", "/w"])      # 한글이나 공백이 든 홈에서도 뜬다
    assert base64.b64decode(many[-1]).decode() == "/w/회의 기록\n/w"
