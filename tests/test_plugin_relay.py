"""handoff-relay 그물 — 플러그인 사본(`claude-plugin/lib/relay.py`, 5단계 판 B 이슈 #1106).

옛 `tools/handoff-relay/tests/test_relay.py`(claude-home cdb84ae20)를 복사해 플러그인 사본에 돌린다. 순수 함수 +
전제 검사(임시 git 저장소) + main 의 fail-closed 경로. 사본은 관제소를 `watchdog` 명령 자리에서 찾으므로
(`lib/wdtree.py`) 실을 때 `WATCHDOG_TREE` 를 이 트리로 고정한다 — 머신의 PATH 에 기대지 않는다.
"""
import io
import json
import os
import pathlib
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

import importlib.util  # noqa: E402

HERE = os.path.dirname(os.path.abspath(__file__))
WD = os.path.dirname(HERE)
RELAY_PY = os.path.join(WD, "claude-plugin", "lib", "relay.py")


def _load_relay():
    saved = os.environ.get("WATCHDOG_TREE")
    os.environ["WATCHDOG_TREE"] = WD
    try:
        spec = importlib.util.spec_from_file_location("plugin_relay", RELAY_PY)
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        return mod
    finally:
        if saved is None:
            os.environ.pop("WATCHDOG_TREE", None)
        else:
            os.environ["WATCHDOG_TREE"] = saved


relay = _load_relay()

# 모듈 그물 — 목을 잊은 테스트가 라이브에 닿지 못하게 한다(이슈 #841 리뷰). relay 는 DB 를 열지 않고(이슈 #1159)
# 관제소 CLI(`relay-guard`)는 자식 프로세스라 env 를 물려받는다. 그래서 첫 테스트 전에 셋을 돌려 둔다 — DB 는
# 임시 파일(그 CLI 가 싣는 config 몫), 콘솔은 닫힌 포트, 토큰은 가짜(`~/.watchdog/token` 을 안 읽게). 그물이
# 걸리는지는 `LiveDataNet` 이 잰다.
_NET_ENV = ("WATCHDOG_TRACKER_DB", "WATCHDOG_OPS", "WATCHDOG_TOKEN")
_NET = {}


def setUpModule():
    _NET["dir"] = tempfile.mkdtemp(prefix="relay-test-")
    _NET["saved"] = {k: os.environ.get(k) for k in _NET_ENV}
    os.environ.update(WATCHDOG_TRACKER_DB=os.path.join(_NET["dir"], "tracker.db"),
                      WATCHDOG_OPS="http://127.0.0.1:9", WATCHDOG_TOKEN="relay-test-token")


def tearDownModule():
    for k, v in _NET["saved"].items():
        if v is None:
            os.environ.pop(k, None)
        else:
            os.environ[k] = v
    shutil.rmtree(_NET["dir"], ignore_errors=True)


class NameRule(unittest.TestCase):
    def test_trailing_number_increments(self):
        self.assertEqual(relay.next_name("관제소 통합검색 3"), "관제소 통합검색 4")

    def test_no_number_starts_at_2(self):
        self.assertEqual(relay.next_name("handoff session automation design"),
                         "handoff session automation design 2")

    def test_issue_name_bumps_front_count(self):
        # 이슈 #1208·#1225 — 이슈 세션 꼴은 앞쪽 K회 를 올리고 판 위치·제목은 그대로
        self.assertEqual(relay.next_name("#1148 1144-5/7 2회 중계 v1 P3 구현"), "#1148 1144-5/7 3회 중계 v1 P3 구현")
        self.assertEqual(relay.generation_of("#1224 1215-3/3 1회 ui-ux-expert 시범"), 1)
        # #1225 앞 꼴(떠 있는 세션)도 읽어 K회 만 올린다 — 새 꼴로 고쳐 쓰지 않는다
        self.assertEqual(relay.next_name("#1148 5/7판 2회 중계 v1 P3 구현"), "#1148 5/7판 3회 중계 v1 P3 구현")
        self.assertEqual(relay.next_name("#1202 9회 142서버 이전"), "#1202 10회 142서버 이전")
        self.assertEqual(relay.next_name("#7 1회"), "#7 2회")
        self.assertEqual(relay.generation_of("#1148 5/7판 2회 중계"), 2)

    def test_issue_name_stays_within_limit_when_count_grows(self):
        old = "#1159 9/15판 9회 팀 콘솔 P4 구현: 실행기 팀 모드 — 바탕"
        self.assertEqual(len(old), relay.NAME_LIMIT)
        out = relay.next_name(old)
        self.assertTrue(out.startswith("#1159 9/15판 10회 팀 콘솔"))
        self.assertLessEqual(len(out), relay.NAME_LIMIT)
        new = "#1159 1151-8/14 9회 팀 콘솔 P4 구현: 실행기 팀모드 바"
        self.assertEqual(len(new), relay.NAME_LIMIT)
        out = relay.next_name(new)
        self.assertTrue(out.startswith("#1159 1151-8/14 10회 팀 콘솔"))
        self.assertLessEqual(len(out), relay.NAME_LIMIT)

    def test_commit_tagged_name_moves_to_issue_form(self):
        # 이슈 #1212 — 커밋 훅이 `#N` 만 붙인 손 세션은 이어달리기에서 새 꼴로 옮긴다(끝 번호 +1 이 K)
        look = {1211: ("[KB] 매니저 간 연결 층 — 시험 반입 환경 실측", None),
                1159: ("[8/14] 팀 콘솔 P4 구현: 실행기 팀 모드", (9, 15), 1151),
                1148: ("중계 v1 P3 구현", (5, 7), 1144),
                1157: ("[6/14] 팀 콘솔 P3 구현: 팀 모드", (7, 15))}.get       # 출발 번호 없는 옛 관제소 답
        self.assertEqual(relay.next_name("#1211 관제소 이슈 상태", issue_lookup=look),
                         "#1211 2회 [KB] 매니저 간 연결 층 — 시험 반입 환경 실측")
        self.assertEqual(relay.next_name("#1211 관제소 이슈 상태 2", issue_lookup=look).split(" ")[:2], ["#1211", "3회"])
        # 제목의 손 표기 [k/n] 이 사슬 셈을 이긴다(관제소 _session_display 와 같은 우선순위)
        self.assertEqual(relay.next_name("#1159 i1159x1 [8/14] 팀 콘솔 P4 구현: 실행기 팀 2", issue_lookup=look),
                         "#1159 1151-8/14 3회 팀 콘솔 P4 구현: 실행기 팀 모드")
        self.assertTrue(relay.next_name("#1148 아무 제목", issue_lookup=look).startswith("#1148 1144-5/7 2회 "))
        # 출발 번호를 모르면 앞 꼴 `k/n판`
        self.assertEqual(relay.next_name("#1157 손 세션", issue_lookup=look), "#1157 6/14판 2회 팀 콘솔 P3 구현: 팀 모드")

    def test_commit_tagged_name_without_db_keeps_old_title(self):
        # 이슈를 못 읽으면(없음·예외) 옛 이름의 제목으로 같은 꼴 — 옛 발사 접두 iNxK 는 뗀다
        self.assertEqual(relay.next_name("#1202 142서버 타워 대체 디스크 이전 16"),
                         "#1202 17회 142서버 타워 대체 디스크 이전")
        self.assertEqual(relay.next_name("#1157 i1157x1 [6/14] 팀 콘솔 P3 구현: 팀 모드 4"),
                         "#1157 6/14판 5회 팀 콘솔 P3 구현: 팀 모드")
        def boom(_):
            raise RuntimeError("db")
        self.assertEqual(relay.next_name("#7 손 세션", issue_lookup=boom), "#7 2회 손 세션")
        self.assertEqual(relay.generation_of("#1211 관제소 이슈 상태 2"), 2)

    def test_issue_facts_asks_the_console_through_relay_guard(self):
        # relay 는 DB 를 열지 않는다(#1159) — 제목·사슬 위치는 `relay-guard facts <N>` 의 답이다(#1212)
        seen = []

        def run(answer, rc=0):
            def _run(argv, **kw):
                seen.append(argv[1:])
                return subprocess.CompletedProcess(argv, rc, answer, "")
            return _run
        def facts(title, pos=None, root=None, name="", pan=None):
            return dict(title=title, pos=pos, root=root, next_name=name, pan=pan)
        self.assertEqual(relay.issue_facts(7, run=run('{"title": "구현", "pos": [2, 2], "root": 6}\n')),
                         facts("구현", (2, 2), 6))
        self.assertEqual(seen[-1], ["facts", "7"])
        self.assertEqual(relay.issue_facts(7, run=run('{"title": "홀로", "pos": null, "root": 7}')),
                         facts("홀로", None, 7))
        # 출발 번호를 안 주는 옛 관제소·꼴 틀린 출발 번호는 None — 이름은 앞 꼴로 짓는다(#1225)
        self.assertEqual(relay.issue_facts(7, run=run('{"title": "구현", "pos": [2, 2]}')), facts("구현", (2, 2)))
        self.assertEqual(relay.issue_facts(7, run=run('{"title": "구현", "pos": [2, 2], "root": true}')),
                         facts("구현", (2, 2)))
        # 관제소가 지은 다음 이름과 이을 판(이슈 #1994) — 판은 (k, n, 판 제목)
        self.assertEqual(relay.issue_facts(7, run=run(
            '{"title": "구현", "pos": null, "root": 7, "next_name": "#7 판2/3 4회 바탕", "pan": [2, 3, "바탕"]}')),
            facts("구현", None, 7, "#7 판2/3 4회 바탕", (2, 3, "바탕")))
        # 꼴 틀린 다음 이름·판은 그 칸만 버린다 — 제목·사슬은 그대로 쓴다(옛 규칙으로 떨어진다)
        for bad in ('"next_name": 5, "pan": [0, 3, "x"]', '"next_name": null, "pan": [4, 3, "x"]',
                    '"pan": [2, 3]', '"pan": [true, 3, "x"]', '"pan": [2, 3, 5]', '"pan": "2/3"'):
            self.assertEqual(relay.issue_facts(7, run=run('{"title": "구현", "pos": null, "root": 7, ' + bad + '}')),
                             facts("구현", None, 7), bad)
        # 거절·못 물어봄·JSON 아님·꼴 틀림은 None — 부르는 쪽이 옛 이름의 제목을 쓴다
        self.assertIsNone(relay.issue_facts(7, run=run('{"error": "없는 이슈"}', rc=1)))
        self.assertIsNone(relay.issue_facts(7, run=run("", rc=2)))
        self.assertIsNone(relay.issue_facts(7, run=run("<html>")))
        self.assertIsNone(relay.issue_facts(7, run=run('{"title": "x", "pos": [3, 2]}')))
        self.assertIsNone(relay.issue_facts(7, run=run('{"title": 5, "pos": null}')))
        with mock.patch.object(relay, "GUARD_CLI", ""):
            self.assertIsNone(relay.issue_facts(7, run=run('{"title": "x", "pos": null}')))

    def test_pan_form_name_bumps_front_count(self):
        # 이슈 #1994 — 판 장부가 있는 이슈의 이름 `#N 판k/n K회 판 제목` 도 이슈 세션 꼴로 읽는다
        self.assertEqual(relay.next_name("#1989 판3/3 11회 외부 지원 사이트"), "#1989 판3/3 12회 외부 지원 사이트")
        self.assertEqual(relay.generation_of("#1989 판3/3 11회 외부 지원 사이트"), 11)
        self.assertEqual(relay.next_name("#1989 판12/14 9회"), "#1989 판12/14 10회")

    def test_console_next_name_wins_for_an_issue_name(self):
        # 이슈 #1994 — 이슈 번호를 아는 이름이면 관제소가 지은 다음 이름(relay-facts `next_name`)이 이긴다.
        # 관제소는 그 이슈의 세션 행 수로 회차를 센다 — 옛 이름의 K 를 올리면 다른 출처 세션과 겹친다(#1989).
        calls = []
        given = "#1989 판3/3 12회 외부 지원 사이트"

        def look(n):
            calls.append(n)
            return dict(title="사이트별 납품 한눈에 보기", pos=None, root=1989, next_name=given,
                        pan=(3, 3, "외부 지원 사이트"))
        for old in ("#1989 6회 사이트별 납품 한눈에 보기", "#1989 판2/3 6회 바탕", "#1989 납품이력-대시보드 2",
                    "#1989 1985-2/3 6회 x", "#1989 2/3판 6회 x"):
            self.assertEqual(relay.next_name(old, issue_lookup=look), given, old)
        self.assertEqual(calls, [1989] * 5)                  # 이름 하나에 한 번만 묻는다
        # 상한만 건다 — 손 지정과 같다
        long = dict(title="t", pos=None, root=7, next_name="  #7 " + "가" * 60, pan=None)
        self.assertEqual(relay.next_name("#7 3회 t", issue_lookup=lambda n: long), ("#7 " + "가" * 60)[:relay.NAME_LIMIT])
        # 손 지정(--name)은 관제소 이름도 이긴다 — 묻지도 않는다
        self.assertEqual(relay.next_name("#7 3회 t", override="손", issue_lookup=_never), "손")

    def test_console_next_name_missing_falls_back_to_the_old_rule(self):
        # 관제소 이름을 못 받으면(None·예외·옛 관제소 튜플·빈 이름) 지금 규칙 그대로다
        def boom(_):
            raise RuntimeError("관제소")
        no_name = dict(title="새 제목", pos=None, root=7, next_name="", pan=None)
        for look in (lambda n: None, boom, lambda n: ("새 제목", None, 7), lambda n: no_name):
            self.assertEqual(relay.next_name("#7 3회 옛 제목", issue_lookup=look), "#7 4회 옛 제목")
            self.assertEqual(relay.next_name("#1989 판3/3 11회 외부", issue_lookup=look), "#1989 판3/3 12회 외부")
        # 커밋 훅 꼴은 dict 답의 제목·사슬로 새 꼴에 옮긴다(튜플 답과 같다)
        self.assertEqual(relay.next_name("#7 손 세션 2", issue_lookup=lambda n: no_name), "#7 3회 새 제목")
        self.assertEqual(relay.next_name("#7 손 세션 2", issue_lookup=lambda n: ("새 제목", None, 7)), "#7 3회 새 제목")
        both = dict(title="구현", pos=(2, 3), root=5, next_name="", pan=None)
        self.assertEqual(relay.next_name("#7 손 세션", issue_lookup=lambda n: both), "#7 5-2/3 2회 구현")
        # 이슈 번호가 없는 손 이름은 묻지 않는다
        self.assertEqual(relay.next_name("납품이력-대시보드", issue_lookup=_never), "납품이력-대시보드 2")

    def test_console_prefix_kept(self):
        self.assertEqual(relay.next_name("i335x1 #332 후속 — 배치 push"),
                         "i335x1 #332 후속 — 배치 push 2")

    def test_number_survives_truncation(self):
        long = "가" * 60 + " 9"
        out = relay.next_name(long)
        self.assertTrue(out.endswith(" 10"))
        self.assertLessEqual(len(out), relay.NAME_LIMIT)

    def test_two_digit_to_three(self):
        self.assertEqual(relay.next_name("x 99"), "x 100")

    def test_year_is_not_a_generation(self):
        # 4자리는 세대가 아니다 — "테스트 2026" 을 2027 로 올리지 않는다
        self.assertEqual(relay.next_name("테스트 2026"), "테스트 2026 2")
        self.assertEqual(relay.generation_of("테스트 2026"), 1)

    def test_override_only_truncates(self):
        self.assertEqual(relay.next_name("무시됨 3", override="  손지정 이름 "), "손지정 이름")
        self.assertEqual(len(relay.next_name("a", override="b" * 80)), relay.NAME_LIMIT)

    def test_empty_name(self):
        self.assertEqual(relay.next_name(""), "relay 2")

    def test_generation(self):
        self.assertEqual(relay.generation_of("제목"), 1)
        self.assertEqual(relay.generation_of("제목 4"), 4)


class Argv(unittest.TestCase):
    def test_respawn_flags_inherited_and_effort_validated(self):
        flags = ["--agent", "claude", "--permission-mode", "bypassPermissions",
                 "--model", "claude-fable-5-1[1m]"]
        argv = relay.build_argv(flags, "이름 2", "P", effort="high", claude="claude")
        self.assertEqual(argv[:2], ["claude", "--bg"])
        self.assertEqual(argv[2:6], flags[:4])
        # 모델은 명시 인자로만 붙는다 — respawnFlags 의 --model 은 걷힌다(#593, 출처 판정은 effective_model_effort)
        self.assertNotIn("--model", argv)
        self.assertIn("--effort", argv)
        self.assertEqual(argv[-3:], ["--name", "이름 2", "P"])
        argv2 = relay.build_argv(flags, "n", "P", effort="bogus", claude="claude")
        self.assertNotIn("--effort", argv2)

    def test_no_bare_flag(self):
        # --bare 는 로그인 정보를 못 읽어 "Not logged in" 으로 죽는다(2026-09-05 실측)
        self.assertNotIn("--bare", relay.build_argv([], "n", "P", claude="c"))

    def test_parse_bg_id(self):
        self.assertEqual(relay.parse_bg_id("backgrounded · \x1b[36mc8639adb\x1b[39m\n  claude agents"), "c8639adb")
        self.assertEqual(relay.parse_bg_id("backgrounded · c8639adb\n"), "c8639adb")
        self.assertEqual(relay.parse_bg_id(""), "")

    def test_prompt_names_doc_and_goal(self):
        p = relay.build_prompt("/w/t", "abcd1234", "옛 이름", 2, "합격선 문장")
        self.assertIn("/w/t/HANDOFF.md", p)
        self.assertIn("Resume 모드", p)
        self.assertIn("합격선 문장", p)
        self.assertIn("2세대", p)
        self.assertIn("result:", p)
        self.assertIn("카드를 띄우지 말고", p)
        self.assertTrue(p.startswith("이 세션은 bg 세션 "))

    def test_prompt_interactive_and_override_wording(self):
        p = relay.build_prompt("/w", "abcd1234", "n", 2, "g", is_bg=False, name_overridden=True)
        self.assertTrue(p.startswith("이 세션은 세션 "))
        self.assertIn("손 지정", p)

    def test_stop_argv_guards_on_new_session(self):
        argv = relay.stop_argv("aaaa0000", "bbbb0000", 120, claude="/c", log_path="/l")
        self.assertEqual(argv[:3], ["setsid", "sh", "-c"])
        self.assertEqual(argv[5:], ["120", "/c", "aaaa0000", "bbbb0000", "/l"])   # argv[4] 는 $0
        script = argv[3]
        self.assertIn("agents --json", script)
        self.assertIn('stop "$3"', script)
        self.assertIn("STOP-SKIPPED", script)
        self.assertIn('$4', script)              # 새 id 생존 확인 뒤에만 정지

    def test_stop_script_runs_both_branches(self):
        # 가짜 claude 로 스크립트를 실제 sh 에서 돌린다: 새 id 가 있으면 stop, 없으면 STOP-SKIPPED
        with tempfile.TemporaryDirectory() as d:
            fake = os.path.join(d, "claude")
            calls = os.path.join(d, "calls")
            pathlib.Path(fake).write_text(
                '#!/bin/sh\necho "$@" >> "%s"\n'
                'if [ "$1" = agents ]; then echo \'[{"id": "bbbb0000", "kind": "background"}]\'; fi\n' % calls)
            os.chmod(fake, 0o755)
            log = os.path.join(d, "relay.log")
            argv = relay.stop_argv("aaaa0000", "bbbb0000", 0, claude=fake, log_path=log)
            subprocess.run(argv[1:], check=True, timeout=10)    # setsid 없이 sh 직접
            self.assertIn("stop aaaa0000", pathlib.Path(calls).read_text())
            self.assertFalse(os.path.exists(log))
            argv = relay.stop_argv("aaaa0000", "cccc0000", 0, claude=fake, log_path=log)
            subprocess.run(argv[1:], check=True, timeout=10)
            self.assertEqual(pathlib.Path(calls).read_text().count("stop aaaa0000"), 1)
            self.assertIn("STOP-SKIPPED old=aaaa0000 new=cccc0000", pathlib.Path(log).read_text())


class GoalRecursion(unittest.TestCase):
    def test_extract_goal_from_relay_prompt(self):
        # 2세대 state.intent(=우리 프롬프트)를 입력으로 3세대 합격선을 뽑으면 원래 지시만 남는다
        p2 = relay.build_prompt("/w", "a" * 8, "제목", 2, "원래 지시 문장")
        g3 = relay.extract_goal(p2)
        self.assertEqual(g3, "원래 지시 문장")
        p3 = relay.build_prompt("/w", "b" * 8, "제목 2", 3, g3)
        self.assertEqual(p3.count(relay.GOAL_HEAD), 1)
        self.assertEqual(p3.count("세대 세션이다"), 1)

    def test_extract_goal_keeps_multi_paragraph(self):
        goal = "1) 통합검색을 IntelliJ 급으로.\n\n2) 퍼지 매칭.\n\n3) 심볼 색인."
        p2 = relay.build_prompt("/w", "a" * 8, "제목", 2, goal)
        self.assertEqual(relay.extract_goal(p2), goal)
        p3 = relay.build_prompt("/w", "b" * 8, "제목 2", 3, relay.extract_goal(p2))
        self.assertEqual(relay.extract_goal(p3), goal)

    def test_extract_goal_plain_intent(self):
        self.assertEqual(relay.extract_goal("  그냥 지시  "), "그냥 지시")
        self.assertEqual(len(relay.extract_goal("x" * 1000)), 600)
        self.assertEqual(relay.extract_goal(None), "")


class OwnSession(unittest.TestCase):
    def test_own_bg_id_from_env(self):
        self.assertEqual(relay.own_bg_id({"CLAUDE_CODE_SESSION_ID": "91DC3A62-d251-4ff0"}), "91dc3a62")
        self.assertEqual(relay.own_bg_id({}), "")
        self.assertEqual(relay.own_bg_id({"CLAUDE_CODE_SESSION_ID": "zz"}), "")

    def test_own_kind(self):
        rows = [{"id": "aaaa0000", "kind": "background"}, {"id": "bbbb0000", "kind": "interactive"}]
        self.assertEqual(relay.own_kind(rows, "aaaa0000"), "background")
        self.assertEqual(relay.own_kind(rows, "bbbb0000"), "interactive")
        self.assertEqual(relay.own_kind(rows, "cccc0000"), "")
        self.assertEqual(relay.own_kind(None, "aaaa0000"), "")

    def test_load_job_state(self):
        with tempfile.TemporaryDirectory() as d:
            os.makedirs(os.path.join(d, "abcd1234"))
            with open(os.path.join(d, "abcd1234", "state.json"), "w") as f:
                json.dump({"name": "n", "respawnFlags": ["--model", "m"], "intent": "i"}, f)
            st = relay.load_job_state("abcd1234", jobs_dir=d)
            self.assertEqual(st["respawnFlags"], ["--model", "m"])
            self.assertIsNone(relay.load_job_state("ffff0000", jobs_dir=d))
            self.assertIsNone(relay.load_job_state("", jobs_dir=d))

    def test_handoff_title(self):
        with tempfile.TemporaryDirectory() as d:
            pathlib.Path(d, "HANDOFF.md").write_text(
                "# HANDOFF — 통합검색 승격 (.worktrees/search 에서 계속)\n\n본문\n")
            self.assertEqual(relay.handoff_title(d), "통합검색 승격")
            pathlib.Path(d, "HANDOFF.md").write_text("# 다른 제목\n")
            self.assertEqual(relay.handoff_title(d), "")
            self.assertEqual(relay.handoff_title(os.path.join(d, "none")), "")


def _repo(tmp, handoff=None):
    subprocess.run(["git", "init", "-q", tmp], check=True)
    subprocess.run(["git", "-C", tmp, "config", "user.email", "t@t"], check=True)
    subprocess.run(["git", "-C", tmp, "config", "user.name", "t"], check=True)
    subprocess.run(["git", "-C", tmp, "commit", "-q", "--allow-empty", "-m", "init"], check=True)
    if handoff is not None:
        pathlib.Path(tmp, "HANDOFF.md").write_text(handoff)
        subprocess.run(["git", "-C", tmp, "add", "-A"], check=True)
        subprocess.run(["git", "-C", tmp, "commit", "-q", "-m", "h"], check=True)


def _quiet():
    """`relay.main` 이 찍는 줄(stdout·stderr)을 잡아 둔다 — 테스트 출력이 깨끗해야 실패가 보인다."""
    return mock.patch.multiple(sys, stdout=io.StringIO(), stderr=io.StringIO())


HANDOFF = "# HANDOFF — 스모크 주제 (여기서 계속)\n\n본문\n"
LAUNCH_OK = (0, "backgrounded · beef0000\n", "beef0000")
BG_ROW = [{"id": "abcd1234", "kind": "background"}]
# 허가 답의 세 번째 칸(이슈 #1159 Task 12) — 묻지 않았다(관제소 없는 이어달리기: 로컬 정지) · 물었다(개인 모드, 관제소 기록).
NOT_ASKED = {"asked": False, "issues": [], "team": False}
ASKED = {"asked": True, "issues": [5], "team": False}


class HandoffGate(unittest.TestCase):
    def test_status_transitions(self):
        with tempfile.TemporaryDirectory() as d:
            _repo(d)
            self.assertEqual(relay.handoff_status(d), (False, False, False))
            p = os.path.join(d, "HANDOFF.md")
            pathlib.Path(p).write_text("# H\n")
            self.assertEqual(relay.handoff_status(d), (True, False, False))
            subprocess.run(["git", "-C", d, "add", "HANDOFF.md"], check=True)
            subprocess.run(["git", "-C", d, "commit", "-q", "-m", "h"], check=True)
            self.assertEqual(relay.handoff_status(d), (True, True, True))
            with open(p, "a") as f:
                f.write("dirty\n")
            self.assertEqual(relay.handoff_status(d), (True, True, False))

    def test_main_refuses_without_saved_handoff(self):
        with tempfile.TemporaryDirectory() as d:
            _repo(d)
            pathlib.Path(d, "HANDOFF.md").write_text(HANDOFF)        # 썼지만 판으로 저장 안 함
            err = io.StringIO()
            with mock.patch.multiple(sys, stdout=io.StringIO(), stderr=err), \
                 mock.patch.object(relay, "launch") as launch, \
                 mock.patch.object(relay, "schedule_stop") as stop:
                rc = relay.main(["--cwd", d])
            self.assertEqual(rc, 2)
            self.assertIn("handoff-relay save", err.getvalue())
            launch.assert_not_called()
            stop.assert_not_called()

    def test_main_no_stop_when_launch_fails(self):
        with tempfile.TemporaryDirectory() as d:
            _repo(d, HANDOFF)
            env = {"CLAUDE_CODE_SESSION_ID": "abcd1234-0000"}
            with _quiet(), \
                 mock.patch.dict(os.environ, env, clear=False), \
                 mock.patch.object(relay, "load_job_state", return_value={"name": "n"}), \
                 mock.patch.object(relay, "launch", return_value=(1, "boom", "")), \
                 mock.patch.object(relay, "agents_rows", return_value=BG_ROW), \
                 mock.patch.object(relay, "guard_permit", return_value=(True, "테스트", ASKED)), \
                 mock.patch.object(relay, "issue_facts", return_value=None), \
                 mock.patch.object(relay, "console_relay") as record, \
                 mock.patch.object(relay, "append_log"), \
                 mock.patch.object(relay, "schedule_stop") as stop:
                rc = relay.main(["--cwd", d])
            self.assertEqual(rc, 3)
            stop.assert_not_called()
            record.assert_not_called()          # 원장·승계·잠금·정지는 새 세대가 뜬 뒤에만

    def test_main_happy_path_bg(self):
        with tempfile.TemporaryDirectory() as d:
            _repo(d, HANDOFF)
            env = {"CLAUDE_CODE_SESSION_ID": "abcd1234-0000", "CLAUDE_EFFORT": "high"}
            state = {"name": "제목 2", "respawnFlags": ["--model", "m"], "intent": "원래 지시"}
            with _quiet(), \
                 mock.patch.dict(os.environ, env, clear=False), \
                 mock.patch.object(relay, "load_job_state", return_value=state), \
                 mock.patch.object(relay, "launch", return_value=LAUNCH_OK) as launch, \
                 mock.patch.object(relay, "agents_rows", return_value=BG_ROW), \
                 mock.patch.object(relay, "guard_permit", return_value=(True, "테스트", NOT_ASKED)), \
                 mock.patch.object(relay, "append_log"), \
                 mock.patch.object(relay, "schedule_stop", return_value="abcd1234") as stop:
                rc = relay.main(["--cwd", d])
            self.assertEqual(rc, 0)
            argv = launch.call_args[0][0]
            self.assertEqual(argv[argv.index("--name") + 1], "제목 3")
            self.assertIn("원래 지시", argv[-1])
            self.assertIn("3세대", argv[-1])
            self.assertEqual(argv[argv.index("--effort") + 1], "high")
            stop.assert_called_once_with("abcd1234", "beef0000", relay.STOP_DELAY_SEC)

    def test_main_interactive_names_from_handoff_and_does_not_stop(self):
        with tempfile.TemporaryDirectory() as d:
            _repo(d, HANDOFF)
            env = {"CLAUDE_CODE_SESSION_ID": "abcd1234-0000"}
            with _quiet(), \
                 mock.patch.dict(os.environ, env, clear=False), \
                 mock.patch.object(relay, "load_job_state", return_value=None), \
                 mock.patch.object(relay, "launch", return_value=LAUNCH_OK) as launch, \
                 mock.patch.object(relay, "agents_rows", return_value=[]), \
                 mock.patch.object(relay, "guard_permit", return_value=(True, "테스트", NOT_ASKED)), \
                 mock.patch.object(relay, "append_log"), \
                 mock.patch.object(relay, "schedule_stop") as stop:
                rc = relay.main(["--cwd", d])
            self.assertEqual(rc, 0)
            argv = launch.call_args[0][0]
            self.assertEqual(argv[argv.index("--name") + 1], "스모크 주제 2")
            self.assertTrue(argv[-1].startswith("이 세션은 세션 "))
            stop.assert_not_called()

    def test_main_refuses_when_no_name_source(self):
        with tempfile.TemporaryDirectory() as d:
            _repo(d, "# 제목 없는 문서\n")
            env = {"CLAUDE_CODE_SESSION_ID": "abcd1234-0000"}
            with _quiet(), \
                 mock.patch.dict(os.environ, env, clear=False), \
                 mock.patch.object(relay, "load_job_state", return_value=None), \
                 mock.patch.object(relay, "launch") as launch, \
                 mock.patch.object(relay, "agents_rows", return_value=[]), \
                 mock.patch.object(relay, "schedule_stop"):
                rc = relay.main(["--cwd", d])
                self.assertEqual(rc, 2)
                launch.assert_not_called()
                rc = relay.main(["--cwd", d, "--name", "손지정", "--dry-run"])    # --name 이면 통과
                self.assertEqual(rc, 0)

    def test_main_agents_failure_reports_unknown_not_false(self):
        with tempfile.TemporaryDirectory() as d:
            _repo(d, HANDOFF)
            env = {"CLAUDE_CODE_SESSION_ID": "abcd1234-0000"}
            buf = io.StringIO()
            with mock.patch.dict(os.environ, env, clear=False), \
                 mock.patch.object(relay, "load_job_state", return_value={"name": "n"}), \
                 mock.patch.object(relay, "agents_rows", return_value=None), \
                 mock.patch.object(relay, "launch") as launch, \
                 mock.patch.object(relay, "schedule_stop") as stop, \
                 mock.patch("sys.stdout", buf):
                rc = relay.main(["--cwd", d, "--dry-run"])
            self.assertEqual(rc, 0)
            out = buf.getvalue()
            self.assertIn("판정 불가", out)
            self.assertNotIn("bg 세션이 아니다", out)
            launch.assert_not_called()
            stop.assert_not_called()

    def test_launch_timeout_joins_fail_path(self):
        with mock.patch.object(relay.subprocess, "run",
                               side_effect=subprocess.TimeoutExpired(cmd="c", timeout=1, output="")):
            rc, out, new_id = relay.launch(["c"], "/")
        self.assertEqual(new_id, "")
        self.assertIn("타임아웃", out)

    def test_dry_run_launches_nothing(self):
        with tempfile.TemporaryDirectory() as d:
            _repo(d, HANDOFF)
            with _quiet(), \
                 mock.patch.object(relay, "launch") as launch, \
                 mock.patch.object(relay, "agents_rows", return_value=[]), \
                 mock.patch.object(relay, "schedule_stop") as stop:
                rc = relay.main(["--cwd", d, "--dry-run"])
            self.assertEqual(rc, 0)
            launch.assert_not_called()
            stop.assert_not_called()


if __name__ == "__main__":
    unittest.main()


class Measure(unittest.TestCase):
    def _fixture(self, d):
        _repo(d, handoff="# HANDOFF — 측정\n\n## 현 상태\n")
        os.makedirs(os.path.join(d, ".superpowers", "sdd", "p1"))
        with open(os.path.join(d, ".superpowers", "sdd", "p1", "progress.md"), "w") as fh:
            fh.write("plan: docs/superpowers/plans/x.md\nTask 1: complete (abc)\n- **Task 2: complete**\nTask 2 fix round 1: complete\nTask 3: pending\n")
        os.makedirs(os.path.join(d, "docs", "superpowers", "plans"))
        with open(os.path.join(d, "docs", "superpowers", "plans", "x.md"), "w") as fh:
            fh.write("### Task 1: a\n### Task 2: b\n### Task 5: c\n")
        with open(os.path.join(d, "docs", "superpowers", "plans", "unrelated.md"), "w") as fh:
            fh.write("### Task 9: 원장이 안 가리키는 plan 은 세지 않는다\n")
        with open(os.path.join(d, "loose.txt"), "w") as fh:
            fh.write("x")
        subprocess.run(["git", "-C", d, "commit", "-q", "--allow-empty", "-m", "after"], check=True)

    def test_counts_every_signal_the_skill_writes(self):
        with tempfile.TemporaryDirectory() as d:
            self._fixture(d)
            out = "\n".join(relay.measure(d))
            self.assertIn("미커밋   3건", out)          # git 은 미추적 디렉터리를 한 줄로 접는다(.superpowers/ · docs/ · loose.txt)
            self.assertIn("stash    0건", out)
            self.assertIn("인계문   HANDOFF.md 커밋됨", out)
            self.assertIn("드리프트 인계문 이후 1커밋", out)
            self.assertIn("complete 줄 3 · 고유 태스크 2 · 최대 번호 2", out)
            self.assertIn("plan     docs/superpowers/plans/x.md: Task 최대 번호 5", out)
            self.assertNotIn("unrelated.md", out)
            self.assertIn("원격     origin/", out)
            self.assertIn("없음(로컬 전용)", out)

    def test_mutation_ledger_line_format_is_load_bearing(self):
        with tempfile.TemporaryDirectory() as d:
            self._fixture(d)
            with open(os.path.join(d, ".superpowers", "sdd", "p1", "progress.md"), "w") as fh:
                fh.write("Task 1 - complete\n")            # 콜론 없는 줄은 원장 줄이 아니다
            out = "\n".join(relay.measure(d))
            self.assertIn("complete 줄 0", out)

    def test_task_briefs_are_not_plans_and_detached_head_is_labelled(self):
        with tempfile.TemporaryDirectory() as d:
            self._fixture(d)
            with open(os.path.join(d, ".superpowers", "sdd", "p1", "task-3-brief.md"), "w") as fh:
                fh.write("### Task 1: 산출물\n")
            subprocess.run(["git", "-C", d, "checkout", "-q", "--detach"], check=True)
            out = "\n".join(relay.measure(d))
            self.assertNotIn("task-3-brief.md", out)
            self.assertIn("브랜치   detached ", out)
            self.assertIn("원격     detached", out)

    def test_dangling_origin_head_is_reported_not_blank(self):
        with tempfile.TemporaryDirectory() as d:
            self._fixture(d)
            subprocess.run(["git", "-C", d, "symbolic-ref", "refs/remotes/origin/HEAD", "refs/remotes/origin/nope"], check=True)
            out = "\n".join(relay.measure(d))
            self.assertIn("unpushed 기준 ref 없음", out)

    def test_not_a_repo(self):
        with tempfile.TemporaryDirectory() as d:
            self.assertTrue(relay.measure(d)[0].startswith("오류"))

    def test_main_measure_prints_and_skips_gate(self):
        with tempfile.TemporaryDirectory() as d:
            _repo(d)                                     # HANDOFF.md 없음 — relay 라면 rc=2
            buf = io.StringIO()
            with mock.patch("sys.stdout", buf):
                rc = relay.main(["measure", "--cwd", d])
            self.assertEqual(rc, 0)
            self.assertIn("인계문   없음", buf.getvalue())

    def test_prompt_tells_resume_session_the_fast_path(self):
        p = relay.build_prompt("/wt", "abcd1234", "x", 2, "goal")
        self.assertIn("EnterWorktree 를 부르지 마라", p)
        self.assertIn("재사용 조사 결과", p)
        self.assertIn("cat /wt/HANDOFF.md; handoff-relay check", p)
        self.assertIn("`어긋남 0` 이면 신선도 대조는 끝났다", p)
        self.assertIn("그 사실에 기대는 단계에 닿았을 때", p)
        self.assertIn("현 상태를 먼저 읽어라", p)
        self.assertIn("Resume 2~3단계의 전체 대조", p)
        self.assertNotIn("`handoff-relay measure` 한 번으로 찍고", p)
        self.assertEqual(relay.extract_goal(p), "goal")          # 합격선 표지가 그대로다


# ---------------------------------------------------------------- 인계문 판 refs/handoff/<branch>(이슈 #1136)

def _git(d, *args):
    return subprocess.run(["git", "-C", d, *args], check=True, capture_output=True, text=True).stdout.strip()


def _commit(d, msg):
    subprocess.run(["git", "-C", d, "commit", "-q", "--allow-empty", "-m", msg], check=True)


def _branch_repo(d, branch="i1136-handoff-ref"):
    """브랜치 이름이 정해진 임시 저장소 — 커밋 하나, HANDOFF.md 는 아직 없음."""
    _repo(d)
    subprocess.run(["git", "-C", d, "checkout", "-q", "-b", branch], check=True)


def _save(d, *extra):
    out, err = io.StringIO(), io.StringIO()
    with mock.patch.multiple(sys, stdout=out, stderr=err):
        rc = relay.main(["save", "--cwd", d, *extra])
    return rc, out.getvalue(), err.getvalue()


def _parents(d, sha):
    return _git(d, "show", "-s", "--format=%P", sha).split()


def _exclude_lines(path):
    with open(path, encoding="utf-8") as f:
        return [l.rstrip("\n") for l in f]


class SnapshotRef(unittest.TestCase):
    REF = "refs/handoff/i1136-handoff-ref"

    def test_first_save_has_one_parent_then_two(self):
        with tempfile.TemporaryDirectory() as d:
            _branch_repo(d)
            pathlib.Path(d, "HANDOFF.md").write_text(HANDOFF)
            head1 = _git(d, "rev-parse", "HEAD")
            rc, out, _ = _save(d)
            self.assertEqual(rc, 0)
            s1 = _git(d, "rev-parse", self.REF)
            self.assertEqual(_parents(d, s1), [head1])
            self.assertEqual(_git(d, "ls-tree", s1), f"100644 blob {_git(d, 'hash-object', 'HANDOFF.md')}\tHANDOFF.md")
            self.assertEqual(_git(d, "show", "-s", "--format=%s", s1), "[#1136] 인계: 스모크 주제")
            self.assertIn(f"ref      {self.REF}", out)
            self.assertIn(f"판       {s1[:9]} (새로 저장)", out)
            self.assertIn("판 수    1", out)
            self.assertIn(f"기준     {head1[:9]}", out)
            _commit(d, "작업 더")
            head2 = _git(d, "rev-parse", "HEAD")
            pathlib.Path(d, "HANDOFF.md").write_text(HANDOFF + "고침\n")
            rc, out, _ = _save(d)
            s2 = _git(d, "rev-parse", self.REF)
            self.assertEqual(_parents(d, s2), [s1, head2])       # 이전 판, 그때의 브랜치 HEAD
            self.assertIn("판 수    2", out)
            chain = relay.snapshot_chain(d)
            self.assertEqual([c[0] for c in chain], [s2, s1])    # 브랜치 이력(init·작업 더)으로 걸어 들어가지 않는다
            self.assertEqual([c[1] for c in chain], [head2, head1])
            self.assertEqual(relay.latest_snapshot(d)[:2], (s2, head2))

    def test_save_is_idempotent(self):
        with tempfile.TemporaryDirectory() as d:
            _branch_repo(d)
            pathlib.Path(d, "HANDOFF.md").write_text(HANDOFF)
            _save(d)
            s1 = _git(d, "rev-parse", self.REF)
            _commit(d, "판 뒤 커밋")
            rc, out, _ = _save(d)
            self.assertEqual(rc, 0)
            self.assertEqual(_git(d, "rev-parse", self.REF), s1)  # 같은 내용 — 새 판 없음, 기준도 그대로
            self.assertIn("이미 저장됨", out)
            self.assertIn("판 수    1", out)

    def test_subject_override_and_untagged_branch(self):
        with tempfile.TemporaryDirectory() as d:
            _branch_repo(d, "feature-x")
            pathlib.Path(d, "HANDOFF.md").write_text(HANDOFF)
            _save(d)
            self.assertEqual(_git(d, "show", "-s", "--format=%s", "refs/handoff/feature-x"), "인계: 스모크 주제")
            pathlib.Path(d, "HANDOFF.md").write_text(HANDOFF + "2\n")
            _save(d, "-m", "[#7] 절단: 손 제목")
            self.assertEqual(_git(d, "show", "-s", "--format=%s", "refs/handoff/feature-x"), "[#7] 절단: 손 제목")
        for branch, want in (("worktree-i42-x", "[#42] 인계: t"), ("i905x2", "[#905] 인계: t"),
                             ("i12", "[#12] 인계: t"), ("ix-1", "인계: t"), ("fix-i9", "인계: t")):
            with mock.patch.object(relay, "handoff_title", return_value="t"):
                self.assertEqual(relay.snapshot_subject("/x", branch), want, branch)

    def test_exclude_line_added_once_and_anchored(self):
        with tempfile.TemporaryDirectory() as d:
            _branch_repo(d)
            excl = os.path.join(d, ".git", "info", "exclude")
            os.remove(excl) if os.path.exists(excl) else None        # 파일이 없어도 만든다
            pathlib.Path(d, "HANDOFF.md").write_text(HANDOFF)
            _save(d)
            pathlib.Path(d, "HANDOFF.md").write_text(HANDOFF + "2\n")
            _save(d)
            relay.ensure_exclude(d)
            lines = _exclude_lines(excl)
            self.assertEqual(lines.count("/HANDOFF.md"), 1)
            self.assertNotIn("HANDOFF.md", lines)                    # 앵커 없는 줄은 docs/**/HANDOFF.md 까지 숨긴다
            self.assertEqual(_git(d, "status", "--porcelain"), "")   # 루트 인계문은 미추적 목록에서 빠진다
            os.makedirs(os.path.join(d, "docs"))
            pathlib.Path(d, "docs", "HANDOFF.md").write_text("x")
            self.assertEqual(_git(d, "status", "--porcelain"), "?? docs/")

    def test_exclude_appends_after_a_file_without_trailing_newline(self):
        with tempfile.TemporaryDirectory() as d:
            _branch_repo(d)
            excl = os.path.join(d, ".git", "info", "exclude")
            with open(excl, "w") as f:
                f.write("*.log")
            path, added = relay.ensure_exclude(d)
            self.assertEqual((path, added), (excl, True))
            self.assertEqual(_exclude_lines(excl), ["*.log", "/HANDOFF.md"])
            self.assertEqual(relay.ensure_exclude(d), (excl, False))

    def test_linked_worktree_excludes_in_the_common_git_dir(self):
        with tempfile.TemporaryDirectory() as d:
            main, wt = os.path.join(d, "main"), os.path.join(d, "wt")
            _branch_repo(main, "develop")
            subprocess.run(["git", "-C", main, "worktree", "add", "-q", "-b", "i77-wt", wt], check=True,
                           capture_output=True)
            pathlib.Path(wt, "HANDOFF.md").write_text(HANDOFF)
            rc, out, _ = _save(wt)
            self.assertEqual(rc, 0)
            common = os.path.join(main, ".git", "info", "exclude")
            self.assertIn("/HANDOFF.md", _exclude_lines(common))
            self.assertIn(f"→ {common} ", out)
            self.assertFalse(os.path.exists(os.path.join(main, ".git", "worktrees", "wt", "info", "exclude")))
            # 판은 공용 ref 라 메인 체크아웃에서도 보인다 — 워크트리를 지워도 남는다
            self.assertEqual(_git(main, "show", "refs/handoff/i77-wt:HANDOFF.md"), HANDOFF.strip())
            subprocess.run(["git", "-C", main, "worktree", "remove", "--force", wt], check=True)
            self.assertEqual(_git(main, "show", "refs/handoff/i77-wt:HANDOFF.md"), HANDOFF.strip())

    def test_save_refuses_detached_head_and_missing_file(self):
        with tempfile.TemporaryDirectory() as d:
            _branch_repo(d)
            rc, _, err = _save(d)
            self.assertEqual(rc, 2)
            self.assertIn("HANDOFF.md 가 없다", err)
            pathlib.Path(d, "HANDOFF.md").write_text(HANDOFF)
            subprocess.run(["git", "-C", d, "checkout", "-q", "--detach"], check=True)
            rc, _, err = _save(d)
            self.assertEqual(rc, 2)
            self.assertIn("detached HEAD", err)
            self.assertEqual(_git(d, "for-each-ref", "refs/handoff/"), "")

    def test_save_refuses_when_the_ref_moved_underneath(self):
        """compare-and-swap — 읽은 뒤 다른 세션이 판을 저장했으면 덮어쓰지 않는다."""
        with tempfile.TemporaryDirectory() as d:
            _branch_repo(d)
            pathlib.Path(d, "HANDOFF.md").write_text(HANDOFF)
            _save(d)
            s1 = _git(d, "rev-parse", self.REF)
            pathlib.Path(d, "HANDOFF.md").write_text(HANDOFF + "2\n")
            with mock.patch.object(relay, "latest_snapshot", return_value=None):   # 판이 없다고 잘못 읽은 꼴
                rc, _, err = _save(d)
            self.assertEqual(rc, 2)
            self.assertIn("갱신 실패", err)
            self.assertEqual(_git(d, "rev-parse", self.REF), s1)

    def test_gate_passes_on_saved_snapshot_and_fails_after_unsaved_edit(self):
        with tempfile.TemporaryDirectory() as d:
            _branch_repo(d)
            pathlib.Path(d, "HANDOFF.md").write_text(HANDOFF)
            self.assertEqual(relay.handoff_gate(d), (False, "판 없음(저장 안 됨)"))
            _save(d)
            ok, why = relay.handoff_gate(d)
            self.assertTrue(ok, why)
            self.assertIn("판 저장됨", why)
            with _quiet(), mock.patch.object(relay, "agents_rows", return_value=[]), \
                 mock.patch.object(relay, "launch") as launch:
                self.assertEqual(relay.main(["--cwd", d, "--dry-run"]), 0)
            launch.assert_not_called()
            # 브랜치에는 인계 커밋이 하나도 없다
            self.assertEqual(_git(d, "log", "--oneline", "--", "HANDOFF.md"), "")
            self.assertEqual(_git(d, "rev-list", "--count", "HEAD"), "1")
            with open(os.path.join(d, "HANDOFF.md"), "a") as f:
                f.write("저장 안 한 수정\n")
            self.assertEqual(relay.handoff_gate(d), (False, "마지막 판과 다름(저장 안 된 수정)"))
            err = io.StringIO()
            with mock.patch.multiple(sys, stdout=io.StringIO(), stderr=err), \
                 mock.patch.object(relay, "launch") as launch:
                self.assertEqual(relay.main(["--cwd", d]), 2)
            launch.assert_not_called()
            self.assertIn("handoff-relay save", err.getvalue())

    def test_gate_accepts_legacy_tracked_and_clean(self):
        with tempfile.TemporaryDirectory() as d:
            _repo(d, HANDOFF)                                        # 옛 방식 — 브랜치가 커밋해 추적
            self.assertEqual(relay.handoff_gate(d), (True, "브랜치에 커밋됨(옛 방식)"))
            relay.ensure_exclude(d)                                  # exclude 뒤에도 추적은 그대로
            self.assertEqual(relay.handoff_gate(d)[0], True)
            with open(os.path.join(d, "HANDOFF.md"), "a") as f:
                f.write("dirty\n")
            self.assertEqual(relay.handoff_gate(d)[0], False)
            _save(d)                                                 # 추적 브랜치도 판으로 저장하면 통과
            self.assertEqual(relay.handoff_gate(d)[0], True)

    def test_branch_name_ignores_a_same_named_tag(self):
        """같은 이름 태그가 있어도 ref 는 `refs/handoff/<b>` 다 — `--abbrev-ref` 는 `heads/<b>` 를 낸다(리뷰 Minor)."""
        with tempfile.TemporaryDirectory() as d:
            _branch_repo(d, "i77-x")
            _git(d, "tag", "i77-x")
            pathlib.Path(d, "HANDOFF.md").write_text(HANDOFF)
            self.assertEqual(relay.handoff_ref(d), "refs/handoff/i77-x")
            _save(d)
            self.assertTrue(_git(d, "rev-parse", "--verify", "refs/handoff/i77-x"))

    def test_save_explains_a_blocking_old_ref(self):
        """지운 브랜치 `x` 의 판 ref 가 새 브랜치 `x/y` 의 자리를 막으면 「다시 실행」이 아니라 원인을 말한다."""
        with tempfile.TemporaryDirectory() as d:
            _branch_repo(d, "i77-x")
            _git(d, "update-ref", "refs/handoff/i77-x", "HEAD")
            subprocess.run(["git", "-C", d, "checkout", "-q", "--detach"], check=True)
            _git(d, "branch", "-D", "i77-x")                 # 브랜치는 지웠지만 판 ref 는 영구 보존
            subprocess.run(["git", "-C", d, "checkout", "-q", "-b", "i77-x/y"], check=True)
            pathlib.Path(d, "HANDOFF.md").write_text(HANDOFF)
            with self.assertRaises(relay.SaveError) as cm:
                relay.save_snapshot(d)
            self.assertIn("자리를 막고", str(cm.exception))

    def test_save_warns_without_issue_tag_and_on_a_tracking_branch(self):
        with tempfile.TemporaryDirectory() as d:
            _repo(d, HANDOFF)                         # 옛 방식 — 브랜치가 HANDOFF.md 를 추적한다
            pathlib.Path(d, "HANDOFF.md").write_text(HANDOFF + "고침\n")
            rc, text, _err = _save(d)
            self.assertEqual(rc, 0)
            self.assertIn("`[#N]` 이 없다", text)
            self.assertIn("삭제 커밋이 필요하다", text)

    def test_relay_ensures_the_exclude_line(self):
        with tempfile.TemporaryDirectory() as d:
            _repo(d, HANDOFF)
            excl = os.path.join(d, ".git", "info", "exclude")
            self.assertNotIn("/HANDOFF.md", _exclude_lines(excl) if os.path.exists(excl) else [])
            with _quiet(), mock.patch.object(relay, "agents_rows", return_value=[]):
                self.assertEqual(relay.main(["--cwd", d, "--dry-run"]), 0)
            # dry-run 은 아무것도 안 바꾼다(리뷰 Minor) — 실제 이어달리기 경로에서만 둔다
            self.assertNotIn("/HANDOFF.md", _exclude_lines(excl) if os.path.exists(excl) else [])
            with _quiet(), mock.patch.object(relay, "agents_rows", return_value=[]), \
                    mock.patch.object(relay, "guard_permit", return_value=(False, "시험 거절", NOT_ASKED)), \
                    mock.patch.object(relay, "append_log"):
                self.assertEqual(relay.main(["--cwd", d]), 4)
            self.assertIn("/HANDOFF.md", _exclude_lines(excl))

    def test_measure_reports_snapshot_state_and_drift_after_its_anchor(self):
        with tempfile.TemporaryDirectory() as d:
            _branch_repo(d)
            self.assertIn("인계문   없음", "\n".join(relay.measure(d)))
            pathlib.Path(d, "HANDOFF.md").write_text(HANDOFF)
            out = "\n".join(relay.measure(d))
            self.assertIn("인계문   HANDOFF.md 판 없음(미추적", out)
            self.assertNotIn("드리프트", out)
            _save(d)
            anchor = _git(d, "rev-parse", "--short", "HEAD")
            out = "\n".join(relay.measure(d))
            self.assertIn(f"인계문   HANDOFF.md 판 저장됨 · {self.REF} 판 1 · 기준 {anchor}", out)
            self.assertIn("드리프트 인계문 이후 0커밋", out)
            _commit(d, "판 뒤 하나")
            _commit(d, "판 뒤 둘")
            out = "\n".join(relay.measure(d))
            self.assertIn("드리프트 인계문 이후 2커밋", out)
            self.assertIn("판 뒤 둘", out)
            with open(os.path.join(d, "HANDOFF.md"), "a") as f:
                f.write("x\n")
            self.assertIn("인계문   HANDOFF.md 판과 다름(저장 안 된 수정)", "\n".join(relay.measure(d)))

    def test_measure_legacy_drift_unchanged(self):
        with tempfile.TemporaryDirectory() as d:
            _repo(d, HANDOFF)
            hc = _git(d, "log", "-1", "--format=%h", "--", "HANDOFF.md")
            _commit(d, "뒤")
            out = "\n".join(relay.measure(d))
            self.assertIn(f"인계문   HANDOFF.md 커밋됨(옛 방식 · 판 없음) · 마지막 손댄 커밋 {hc}", out)
            self.assertIn("드리프트 인계문 이후 1커밋", out)


class Fingerprint(unittest.TestCase):
    REF = "refs/handoff/i1136-handoff-ref"

    def _dirty_repo(self, d):
        _branch_repo(d)
        pathlib.Path(d, "a.txt").write_text("a\n")
        _git(d, "add", "a.txt"); _commit(d, "a")
        pathlib.Path(d, "HANDOFF.md").write_text(HANDOFF)

    def test_same_state_same_fingerprint_and_handoff_excluded(self):
        with tempfile.TemporaryDirectory() as d:
            self._dirty_repo(d)
            fp1 = relay.state_fingerprint(d)
            pathlib.Path(d, "HANDOFF.md").write_text(HANDOFF + "더\n")   # 인계문만 바뀜
            self.assertEqual(relay.state_fingerprint(d), fp1)
            self.assertEqual(fp1[1], 0)

    def test_content_change_of_already_dirty_file_changes_fingerprint(self):
        with tempfile.TemporaryDirectory() as d:
            self._dirty_repo(d)
            pathlib.Path(d, "a.txt").write_text("a\nb\n")
            fp1 = relay.state_fingerprint(d)
            pathlib.Path(d, "a.txt").write_text("a\nb\nc\n")          # 줄 목록(` M a.txt`)은 그대로
            fp2 = relay.state_fingerprint(d)
            self.assertNotEqual(fp1[0], fp2[0])
            self.assertEqual(fp1[1], fp2[1])

    def test_new_file_inside_untracked_dir_changes_fingerprint(self):
        with tempfile.TemporaryDirectory() as d:
            self._dirty_repo(d)
            os.makedirs(os.path.join(d, "u"))
            pathlib.Path(d, "u", "1").write_text("x")
            fp1 = relay.state_fingerprint(d)
            pathlib.Path(d, "u", "2").write_text("y")                   # porcelain 은 `?? u/` 그대로
            self.assertNotEqual(relay.state_fingerprint(d)[0], fp1[0])

    def test_unicode_space_and_binary_untracked_paths(self):
        with tempfile.TemporaryDirectory() as d:
            self._dirty_repo(d)
            pathlib.Path(d, "한글 이름.txt").write_text("가")
            pathlib.Path(d, "bin.dat").write_bytes(bytes(range(256)) * 4)
            fp1 = relay.state_fingerprint(d)
            self.assertEqual(relay.state_fingerprint(d), fp1)
            pathlib.Path(d, "bin.dat").write_bytes(bytes(range(256)) * 4 + b"\xff")
            self.assertNotEqual(relay.state_fingerprint(d)[0], fp1[0])

    def test_content_edit_of_quote_named_untracked_file_changes_fingerprint(self):
        """`"q.txt"` 처럼 따옴표로 시작하는 이름은 hash-object 가 C-unquote 해 옆 `q.txt` 를 해시한다 — 내용으로 직접 잰다."""
        with tempfile.TemporaryDirectory() as d:
            self._dirty_repo(d)
            pathlib.Path(d, "q.txt").write_text("plain\n")
            pathlib.Path(d, '"q.txt"').write_text("one\n")
            fp1 = relay.state_fingerprint(d)
            pathlib.Path(d, '"q.txt"').write_text("two\n")
            self.assertNotEqual(relay.state_fingerprint(d)[0], fp1[0])
            fp2 = relay.state_fingerprint(d)
            pathlib.Path(d, "q.txt").write_text("plain edited\n")      # 옆 파일 수정은 따로 잡힌다
            self.assertNotEqual(relay.state_fingerprint(d)[0], fp2[0])

    def test_content_edit_of_newline_named_untracked_file_changes_fingerprint(self):
        with tempfile.TemporaryDirectory() as d:
            self._dirty_repo(d)
            try:
                pathlib.Path(d, "a\nb.txt").write_text("one\n")
            except OSError:
                self.skipTest("파일시스템이 개행 든 이름을 거부한다")
            fp1 = relay.state_fingerprint(d)
            self.assertEqual(relay.state_fingerprint(d), fp1)
            pathlib.Path(d, "a\nb.txt").write_text("two\n")
            self.assertNotEqual(relay.state_fingerprint(d)[0], fp1[0])

    def test_content_edit_of_cr_ending_named_untracked_file_changes_fingerprint(self):
        with tempfile.TemporaryDirectory() as d:
            self._dirty_repo(d)
            try:
                pathlib.Path(d, "cr\r").write_text("one\n")
            except OSError:
                self.skipTest("파일시스템이 CR 로 끝나는 이름을 거부한다")
            fp1 = relay.state_fingerprint(d)
            pathlib.Path(d, "cr\r").write_text("two\n")
            self.assertNotEqual(relay.state_fingerprint(d)[0], fp1[0])

    def test_legacy_tracked_handoff_edit_not_in_fingerprint(self):
        with tempfile.TemporaryDirectory() as d:
            _repo(d, HANDOFF)
            fp1 = relay.state_fingerprint(d)
            pathlib.Path(d, "HANDOFF.md").write_text(HANDOFF + "고침\n")
            self.assertEqual(relay.state_fingerprint(d), fp1)

    def test_not_a_repo(self):
        with tempfile.TemporaryDirectory() as d:
            self.assertIsNone(relay.state_fingerprint(d))

    def test_stash_count(self):
        with tempfile.TemporaryDirectory() as d:
            self._dirty_repo(d)
            self.assertEqual(relay.stash_count(d), 0)
            pathlib.Path(d, "a.txt").write_text("z\n")
            _git(d, "stash")
            self.assertEqual(relay.stash_count(d), 1)

    def test_stash_count_none_when_git_fails(self):
        with tempfile.TemporaryDirectory() as d:
            self._dirty_repo(d)
            with mock.patch.object(relay, "_git", return_value=(128, "")):
                self.assertIsNone(relay.stash_count(d))

    def test_save_omits_both_trailers_when_stash_count_unavailable(self):
        with tempfile.TemporaryDirectory() as d:
            self._dirty_repo(d)
            with mock.patch.object(relay, "stash_count", return_value=None):
                _save(d)
            s1 = _git(d, "rev-parse", self.REF)
            body = _git(d, "show", "-s", "--format=%b", s1)
            self.assertNotIn("Handoff-Status", body)
            self.assertNotIn("Handoff-Stash", body)
            self.assertIsNone(relay.snapshot_fingerprint(d, s1))

    def _commit_with_body(self, d, body):
        tree = _git(d, "rev-parse", "HEAD^{tree}")
        return _git(d, "commit-tree", tree, "-p", "HEAD", "-m", "제목", "-m", body)

    def test_snapshot_fingerprint_needs_both_trailers(self):
        sha40 = "a" * 40
        with tempfile.TemporaryDirectory() as d:
            _branch_repo(d)
            only_status = self._commit_with_body(d, f"Handoff-Status: {sha40} 3")
            only_stash = self._commit_with_body(d, "Handoff-Stash: 2")
            both = self._commit_with_body(d, f"Handoff-Status: {sha40} 3\nHandoff-Stash: 2")
            self.assertIsNone(relay.snapshot_fingerprint(d, only_status))
            self.assertIsNone(relay.snapshot_fingerprint(d, only_stash))
            self.assertEqual(relay.snapshot_fingerprint(d, both), (sha40, 3, 2))

    def test_save_writes_trailers_and_noop_keeps_them(self):
        with tempfile.TemporaryDirectory() as d:
            self._dirty_repo(d)
            pathlib.Path(d, "a.txt").write_text("a\nb\n")
            fp = relay.state_fingerprint(d)
            _save(d)
            s1 = _git(d, "rev-parse", self.REF)
            self.assertEqual(_git(d, "show", "-s", "--format=%s", s1), "[#1136] 인계: 스모크 주제")
            self.assertEqual(relay.snapshot_fingerprint(d, s1), (fp[0], fp[1], 0))
            pathlib.Path(d, "a.txt").write_text("a\nb\nc\n")               # 상태만 바뀌고 인계문은 그대로
            rc, out, _ = _save(d)
            self.assertIn("이미 저장됨", out)
            self.assertEqual(_git(d, "rev-parse", self.REF), s1)
            self.assertEqual(relay.snapshot_fingerprint(d, s1), (fp[0], fp[1], 0))

    def test_snapshot_without_trailers_is_none(self):
        with tempfile.TemporaryDirectory() as d:
            _branch_repo(d)
            self.assertIsNone(relay.snapshot_fingerprint(d, _git(d, "rev-parse", "HEAD")))


class Check(unittest.TestCase):
    def _saved(self, d):
        _branch_repo(d)
        pathlib.Path(d, "HANDOFF.md").write_text(HANDOFF)
        _save(d)

    def test_fresh_save_is_zero(self):
        with tempfile.TemporaryDirectory() as d:
            self._saved(d)
            rc, lines = relay.check(d)
            self.assertEqual(rc, 0)
            self.assertTrue(lines[0].startswith("신선도   어긋남 0 — 판 "), lines)
            self.assertEqual(len(lines), 1)

    def test_each_mismatch_kind(self):
        cases = {
            "commit": lambda d: _commit(d, "판 뒤"),
            "untracked": lambda d: pathlib.Path(d, "new.txt").write_text("n"),
            "stash": lambda d: (pathlib.Path(d, "s.txt").write_text("s"), _git(d, "add", "s.txt"), _git(d, "stash")),
            "handoff": lambda d: pathlib.Path(d, "HANDOFF.md").write_text(HANDOFF + "고침\n"),
            "handoff_deleted": lambda d: os.remove(os.path.join(d, "HANDOFF.md")),
        }
        expected = {"commit": "판 이후 커밋", "untracked": "미커밋 내용이", "stash": "stash 가",
                    "handoff": "인계문이 판과 다르다", "handoff_deleted": "인계문이 없다"}
        for name, mutate in cases.items():
            with self.subTest(name), tempfile.TemporaryDirectory() as d:
                self._saved(d)
                mutate(d)
                rc, lines = relay.check(d)
                self.assertEqual(rc, 1)
                self.assertRegex(lines[0], r"^신선도   어긋남 [1-9]\d* — 전체 대조로 간다: handoff-relay measure$")
                self.assertGreater(len(lines), 1)
                self.assertIn(expected[name], "\n".join(lines[1:]))

    def test_commit_line_lists_oneline(self):
        with tempfile.TemporaryDirectory() as d:
            self._saved(d)
            _commit(d, "판 뒤 커밋")
            self.assertIn("판 뒤 커밋", "\n".join(relay.check(d)[1]))

    def test_rewound_head_is_a_mismatch(self):
        """`anchor..HEAD` 가 비어도 HEAD 가 기준과 다르면(reset 으로 되감김) 어긋남이다."""
        with tempfile.TemporaryDirectory() as d:
            _branch_repo(d)
            _commit(d, "둘째")
            pathlib.Path(d, "HANDOFF.md").write_text(HANDOFF)
            _save(d)
            self.assertEqual(relay.check(d)[0], 0)
            _git(d, "reset", "-q", "--hard", "HEAD~1")
            rc, lines = relay.check(d)
            self.assertEqual(rc, 1)
            self.assertIn("되감김", "\n".join(lines))

    def test_undecidable_cases(self):
        with tempfile.TemporaryDirectory() as d:                         # git 저장소 아님
            rc, lines = relay.check(d)
            self.assertEqual(rc, 1)
            self.assertTrue(lines[0].startswith("신선도   판정 불가 — "))
        with tempfile.TemporaryDirectory() as d:                         # 판 없음
            _branch_repo(d)
            pathlib.Path(d, "HANDOFF.md").write_text(HANDOFF)
            self.assertTrue(relay.check(d)[1][0].startswith("신선도   판정 불가 — "))
        with tempfile.TemporaryDirectory() as d:                         # 지문 없는 옛 판
            self._saved(d)
            with mock.patch.object(relay, "snapshot_fingerprint", return_value=None):
                rc, lines = relay.check(d)
            self.assertEqual(rc, 1)
            self.assertIn("판정 불가", lines[0])
        with tempfile.TemporaryDirectory() as d:                         # detached HEAD
            self._saved(d)
            subprocess.run(["git", "-C", d, "checkout", "-q", "--detach"], check=True)
            self.assertIn("판정 불가", relay.check(d)[1][0])

    def test_check_is_read_only(self):
        with tempfile.TemporaryDirectory() as d:
            _branch_repo(d)
            pathlib.Path(d, "HANDOFF.md").write_text(HANDOFF)
            excl = os.path.join(d, ".git", "info", "exclude")
            before = pathlib.Path(excl).read_text() if os.path.exists(excl) else None
            relay.check(d)
            self.assertEqual(pathlib.Path(excl).read_text() if os.path.exists(excl) else None, before)
            self.assertEqual(_git(d, "for-each-ref", "refs/handoff/"), "")

    def test_check_compare_path_is_read_only(self):
        """판이 있어 대조까지 가는 길도 exclude·ref·객체를 안 건드린다(깨끗한 상태와 미추적 파일이 있는 상태)."""
        def snap(d):
            excl = os.path.join(d, ".git", "info", "exclude")
            return (pathlib.Path(excl).read_text(), _git(d, "for-each-ref", "refs/handoff/"),
                    _git(d, "count-objects", "-v"))
        with tempfile.TemporaryDirectory() as d:
            self._saved(d)
            pathlib.Path(d, ".git", "info", "exclude").write_text("")   # 줄이 이미 있으면 ensure_exclude 가 no-op 이라 비워 둔다
            before = snap(d)
            self.assertEqual(relay.check(d)[0], 0)
            self.assertEqual(snap(d), before)
            pathlib.Path(d, "new.txt").write_text("n")
            before = snap(d)
            self.assertEqual(relay.check(d)[0], 1)
            self.assertEqual(snap(d), before)

    def test_undecidable_when_fingerprint_unavailable(self):
        with tempfile.TemporaryDirectory() as d:
            self._saved(d)
            with mock.patch.object(relay, "state_fingerprint", return_value=None):
                rc, lines = relay.check(d)
            self.assertEqual(rc, 1)
            self.assertTrue(lines[0].startswith("신선도   판정 불가 — "), lines)
            self.assertIn("작업트리 지문", lines[0])

    def test_undecidable_when_stash_count_unavailable(self):
        with tempfile.TemporaryDirectory() as d:
            self._saved(d)
            real = relay._git

            def fake(cwd, *args):
                return (128, "") if args[:1] == ("stash",) else real(cwd, *args)
            with mock.patch.object(relay, "_git", side_effect=fake):
                rc, lines = relay.check(d)
            self.assertEqual(rc, 1)
            self.assertTrue(lines[0].startswith("신선도   판정 불가 — "), lines)
            self.assertIn("stash", lines[0])

    def test_undecidable_when_snapshot_anchor_is_empty(self):
        with tempfile.TemporaryDirectory() as d:
            self._saved(d)
            blob = _git(d, "hash-object", "-w", "HANDOFF.md")
            tree = subprocess.run(["git", "-C", d, "mktree"], input=f"100644 blob {blob}\tHANDOFF.md\n",
                                  check=True, capture_output=True, text=True).stdout.strip()
            orphan = _git(d, "commit-tree", tree, "-m", "부모 없는 판", "-m",
                          f"Handoff-Status: {'a' * 40} 0\nHandoff-Stash: 0")
            _git(d, "update-ref", "refs/handoff/i1136-handoff-ref", orphan)
            rc, lines = relay.check(d)
            self.assertEqual(rc, 1)
            self.assertTrue(lines[0].startswith("신선도   판정 불가 — "), lines)
            self.assertIn("기준", lines[0])

    def test_main_check_prints_and_returns_rc(self):
        with tempfile.TemporaryDirectory() as d:
            self._saved(d)
            buf = io.StringIO()
            with mock.patch.multiple(sys, stdout=buf, stderr=io.StringIO()):
                rc = relay.main(["check", "--cwd", d])
            self.assertEqual(rc, 0)
            self.assertIn("어긋남 0", buf.getvalue())


# ---------------------------------------------------------------- 모델·effort 승계(#593)

def _transcript(path, rows):
    with open(path, "w", encoding="utf-8") as f:
        for r in rows:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")


class InheritModelEffort(unittest.TestCase):
    ROWS = [
        # 하네스 실제 꼴 — 모델 행은 attachment 안에 있다(2026-09-15 실측)
        {"type": "attachment", "isSidechain": False,
         "attachment": {"type": "model", "identity": {"modelId": "claude-opus-5[1m]"}}},
        {"type": "assistant", "effort": "xhigh", "isSidechain": False, "message": {"model": "claude-opus-5"}},
        {"type": "assistant", "effort": "max", "isSidechain": False, "message": {"model": "claude-opus-5"}},
        # 뒤에 오는 subagent 행(사이드체인)은 세션 effort 가 아니다
        {"type": "assistant", "effort": "low", "isSidechain": True},
        {"type": "attachment", "isSidechain": False},
    ]

    def test_reads_last_model_and_last_mainline_effort(self):
        with tempfile.TemporaryDirectory() as d:
            p = os.path.join(d, "s.jsonl")
            _transcript(p, self.ROWS)
            self.assertEqual(relay.read_transcript_model_effort(p), ("claude-opus-5[1m]", "max"))

    def test_model_switch_mid_session_takes_last(self):
        with tempfile.TemporaryDirectory() as d:
            p = os.path.join(d, "s.jsonl")
            _transcript(p, self.ROWS + [{"type": "attachment", "attachment": {
                "type": "model", "identity": {"modelId": "claude-fable-5-1[1m]"}}}])
            self.assertEqual(relay.read_transcript_model_effort(p)[0], "claude-fable-5-1[1m]")

    def test_message_model_when_no_model_row(self):
        # 플래그로 모델을 받은 bg 세션은 모델 행이 없다 — 응답의 message.model 로(접미 없음)
        rows = [r for r in self.ROWS if r["type"] != "attachment"]
        with tempfile.TemporaryDirectory() as d:
            p = os.path.join(d, "s.jsonl")
            _transcript(p, rows)
            self.assertEqual(relay.read_transcript_model_effort(p), ("claude-opus-5", "max"))

    def test_missing_or_garbage_transcript(self):
        self.assertEqual(relay.read_transcript_model_effort("/nonexistent/x.jsonl"), ("", ""))
        with tempfile.TemporaryDirectory() as d:
            p = os.path.join(d, "s.jsonl")
            with open(p, "w") as f:
                f.write('{"type":"model"\nnot json\n{"type":"assistant","effort":"bogus"}\n')
            self.assertEqual(relay.read_transcript_model_effort(p), ("", ""))

    def test_effort_from_transcript_model_from_flags(self):
        # effort 는 실제 응답(transcript)이 이기고, 모델은 하네스가 /model 변경을 반영하는 respawnFlags 가 이긴다
        with tempfile.TemporaryDirectory() as d:
            p = os.path.join(d, "s.jsonl")
            _transcript(p, self.ROWS)
            state = {"linkScanPath": p, "respawnFlags": ["--model", "opus", "--effort", "low"]}
            model, effort, why = relay.effective_model_effort(state, {"CLAUDE_EFFORT": "high"})
            self.assertEqual((model, effort), ("opus", "max"))
            self.assertIn("effort=max(transcript)", why)
            self.assertIn("model=opus(respawnFlags)", why)

    def test_model_from_transcript_when_flags_have_none(self):
        # 사용자 사고 재현: gen 4 의 respawnFlags 에 --model 이 없고 기본 모델이 바뀐 상황
        with tempfile.TemporaryDirectory() as d:
            p = os.path.join(d, "s.jsonl")
            _transcript(p, self.ROWS)
            state = {"linkScanPath": p, "respawnFlags": ["--effort", "max"]}
            model, effort, why = relay.effective_model_effort(state, {})
            self.assertEqual((model, effort), ("claude-opus-5[1m]", "max"))
            self.assertIn("model=claude-opus-5[1m](transcript)", why)

    def test_fallback_flags_then_env(self):
        state = {"linkScanPath": "/nonexistent/x.jsonl",
                 "respawnFlags": ["--model", "opus", "--permission-mode", "bypassPermissions"]}
        model, effort, why = relay.effective_model_effort(state, {"CLAUDE_EFFORT": "high"})
        self.assertEqual((model, effort), ("opus", "high"))
        self.assertIn("respawnFlags", why)
        self.assertIn("CLAUDE_EFFORT", why)
        # 아무 출처도 없으면 빈 값 — 플래그를 안 붙이고 새 세션 기본값으로 뜬다(출력에 그렇게 적힌다)
        model, effort, why = relay.effective_model_effort({}, {})
        self.assertEqual((model, effort), ("", ""))
        self.assertIn("기본값", why)

    def test_overrides_win(self):
        with tempfile.TemporaryDirectory() as d:
            p = os.path.join(d, "s.jsonl")
            _transcript(p, self.ROWS)
            state = {"linkScanPath": p}
            model, effort, why = relay.effective_model_effort(
                state, {}, model_override="sonnet", effort_override="medium")
            self.assertEqual((model, effort), ("sonnet", "medium"))
            self.assertIn("--model", why)

    def test_transcript_path_derived_from_cwd_and_session(self):
        state = {"cwd": "/srv/u/git/Repo/.worktrees/x", "sessionId": "abcd1234-1"}
        self.assertEqual(
            relay.transcript_path(state, projects_dir="/p"),
            "/p/-srv-u-git-Repo--worktrees-x/abcd1234-1.jsonl")
        self.assertEqual(relay.transcript_path({"linkScanPath": "/a.jsonl"}, projects_dir="/p"), "/a.jsonl")
        self.assertEqual(relay.transcript_path({}, projects_dir="/p"), "")


class ArgvExplicit(unittest.TestCase):
    def test_explicit_model_effort_replace_inherited_flags(self):
        flags = ["--agent", "claude", "--permission-mode", "bypassPermissions",
                 "--effort", "max", "--name", "x 4", "--model", "claude-opus-5[1m]"]
        argv = relay.build_argv(flags, "x 5", "P", effort="max", model="claude-opus-5[1m]", claude="c")
        self.assertEqual(argv.count("--model"), 1)
        self.assertEqual(argv.count("--effort"), 1)
        self.assertEqual(argv.count("--name"), 1)
        self.assertEqual(argv[argv.index("--model") + 1], "claude-opus-5[1m]")
        self.assertEqual(argv[argv.index("--effort") + 1], "max")
        self.assertEqual(argv[argv.index("--name") + 1], "x 5")
        self.assertEqual(argv[2:6], ["--agent", "claude", "--permission-mode", "bypassPermissions"])
        self.assertEqual(argv[-1], "P")

    def test_no_model_no_flag(self):
        argv = relay.build_argv(["--model", "old"], "n", "P", model="", claude="c")
        self.assertNotIn("--model", argv)


class MainInherit(unittest.TestCase):
    def test_main_passes_previous_generation_model_and_effort(self):
        with tempfile.TemporaryDirectory() as d:
            _repo(d, HANDOFF)
            p = os.path.join(d, "s.jsonl")
            _transcript(p, InheritModelEffort.ROWS)
            env = {"CLAUDE_CODE_SESSION_ID": "abcd1234-0000", "CLAUDE_EFFORT": "high"}
            state = {"name": "제목 4", "respawnFlags": ["--effort", "max"],
                     "intent": "원래 지시", "linkScanPath": p}
            with _quiet(), \
                 mock.patch.dict(os.environ, env, clear=False), \
                 mock.patch.object(relay, "load_job_state", return_value=state), \
                 mock.patch.object(relay, "launch", return_value=LAUNCH_OK) as launch, \
                 mock.patch.object(relay, "agents_rows", return_value=BG_ROW), \
                 mock.patch.object(relay, "guard_permit", return_value=(True, "테스트", NOT_ASKED)), \
                 mock.patch.object(relay, "append_log") as log, \
                 mock.patch.object(relay, "schedule_stop", return_value="abcd1234"):
                rc = relay.main(["--cwd", d])
            self.assertEqual(rc, 0)
            argv = launch.call_args[0][0]
            self.assertEqual(argv[argv.index("--model") + 1], "claude-opus-5[1m]")
            self.assertEqual(argv[argv.index("--effort") + 1], "max")   # 환경변수 high 보다 transcript
            self.assertEqual(argv.count("--effort"), 1)
            self.assertIn("model=claude-opus-5[1m]", log.call_args[0][0])
            self.assertIn("effort=max", log.call_args[0][0])


# ---------------------------------------------------------------- 관제소 인계 허가·잠금(이슈 #841)

class _Done:
    """`subprocess.run` 결과 가짜."""

    def __init__(self, rc, out, err=""):
        self.returncode, self.stdout, self.stderr = rc, out, err


def _never(*a, **k):
    raise AssertionError("관제소에 묻지 않는다")


class ConsoleGuard(unittest.TestCase):
    """허가는 늘 관제소에 묻는다(이슈 #1159 Task 12 — relay 는 DB 를 열지 않아 묶였는지 모른다). 답은 `--json` 한 줄."""

    def test_guard_permit_does_not_ask_without_an_old_id_or_a_console(self):
        self.assertEqual(relay.guard_permit("", run=_never), (True, "이슈에 안 묶임", NOT_ASKED))
        with mock.patch.object(relay, "GUARD_CLI", ""):
            self.assertEqual(relay.guard_permit("aaaaaaaa", run=_never),
                             (True, "관제소 못 찾음 — 묻지 않음", NOT_ASKED))

    def test_guard_permit_reads_the_issues_and_the_mode(self):
        calls = []

        def run(argv, **kw):
            calls.append((argv, kw))
            return _Done(0, '{"ok": true, "msg": "ok: 묶인 이슈 없음", "issues": [], "team": false}\n')
        self.assertEqual(relay.guard_permit("aaaaaaaa", run=run),
                         (True, "ok: 묶인 이슈 없음", {"asked": True, "issues": [], "team": False}))
        ok, why, seen = relay.guard_permit(
            "aaaaaaaa", run=lambda *a, **k: _Done(0, '{"ok": true, "msg": "ok", "issues": [5, 6], "team": true}'))
        self.assertEqual((ok, seen), (True, {"asked": True, "issues": [5, 6], "team": True}))
        ok, why, _ = relay.guard_permit(
            "aaaaaaaa", run=lambda *a, **k: _Done(1, '{"ok": false, "msg": "refused: #5 산 세션"}'))
        self.assertFalse(ok)
        self.assertEqual(why, "refused: #5 산 세션")
        argv, kw = calls[0]
        self.assertEqual(argv, [relay.GUARD_CLI, "permit", "aaaaaaaa", "--json"])
        self.assertEqual(kw["timeout"], relay.GUARD_TIMEOUT_SEC)

    def test_guard_permit_refuses_an_answer_it_cannot_trust(self):
        for out in ("ok: 1건", '{"ok": true, "msg": "ok"}', '{"ok": true, "issues": ["5"], "team": false}',
                    '{"ok": true, "issues": [true], "team": false}', '{"ok": true, "issues": [5], "team": 1}'):
            ok, _why, seen = relay.guard_permit("aaaaaaaa", run=lambda *a, _o=out, **k: _Done(0, _o))
            self.assertFalse(ok, out)
            self.assertEqual(seen, NOT_ASKED)

    def test_guard_permit_folds_both_streams_into_one_short_line(self):
        said = _Done(2, "", "관제소에 닿지 못했다(https://x): refused\n" + "가" * 300)
        ok, why, _ = relay.guard_permit("aaaaaaaa", run=lambda *a, **k: said)
        self.assertFalse(ok)
        self.assertTrue(why.startswith("관제소에 닿지 못했다(https://x): refused 가"))
        self.assertEqual(len(why), 200)

    def test_guard_permit_refuses_when_the_console_cannot_be_asked(self):
        def boom(*a, **k):
            raise OSError("없음")

        def slow(*a, **k):
            raise subprocess.TimeoutExpired(cmd="relay-guard", timeout=relay.GUARD_TIMEOUT_SEC)
        ok, why, _ = relay.guard_permit("aaaaaaaa", run=boom)
        self.assertFalse(ok)
        self.assertIn("못 물어봤다", why)
        self.assertFalse(relay.guard_permit("aaaaaaaa", run=slow)[0])

    def test_guard_permit_with_a_ledger_needs_the_prompt_and_the_folder(self):
        """조수(이슈 #20111) — 발사문과 폴더는 관제소가 준다. `--ledger` 를 모르는 옛 관제소는 허가만 주므로 거절로 친다
        (빈 발사문으로 띄우지 않는다)."""
        base = {"ok": True, "msg": "ok", "issues": [7], "team": False}
        calls = []

        def ask(obj):
            def run(argv, **kw):
                calls.append(argv)
                return _Done(0, json.dumps(obj, ensure_ascii=False))
            return relay.guard_permit("aaaaaaaa", run=run, ledger=7)
        self.assertEqual(ask({**base, "prompt": "둘째\n줄", "cwd": "/w"}),
                         (True, "ok", {"asked": True, "issues": [7], "team": False, "prompt": "둘째\n줄", "cwd": "/w"}))
        self.assertEqual(calls[0], [relay.GUARD_CLI, "permit", "aaaaaaaa", "--ledger", "7", "--json"])
        self.assertEqual(ask({**base, "prompt": "글", "cwd": "/w", "ctx_budget": 250000})[2]["ctx_budget"], 250000)
        for extra in ({}, {"prompt": "글"}, {"cwd": "/w"}, {"prompt": "", "cwd": "/w"}, {"prompt": "글", "cwd": ""},
                      {"prompt": 1, "cwd": "/w"}):
            ok, why, seen = ask({**base, **extra})
            self.assertFalse(ok, extra)
            self.assertIn("발사문", why)
            self.assertEqual(seen, NOT_ASKED)

    def test_console_relay_sends_the_new_id_and_stop(self):
        seen = []

        def run(argv, **kw):
            seen.append(argv)
            return _Done(0, "발사    beef0000\n\n원장    y\n")
        ok, lines = relay.console_relay(7, "aaaaaaaa", run=run, old_sid="s1", new_id="beef0000", stop=True)
        self.assertEqual((ok, lines), (True, ["발사    beef0000", "원장    y"]))
        [argv] = seen
        self.assertEqual(argv[:6], [relay.GUARD_CLI, "relay", "7", "--old-id8", "aaaaaaaa", "--delay"])
        self.assertEqual(argv[argv.index("--new-id8") + 1], "beef0000")
        self.assertEqual(argv[argv.index("--old-sid") + 1], "s1")
        self.assertIn("--stop", argv)
        self.assertNotIn("--prompt-file", argv)              # 팀 모드 갈래(프롬프트를 실어 부르기)는 걷었다
        ok, why = relay.console_relay(0, "aaaaaaaa", run=lambda *a, **k: _Done(1, "refused: x\n"), new_id="beef0000")
        self.assertEqual((ok, why), (False, "refused: x"))


class MainGuard(unittest.TestCase):
    """main 의 허가(발사 앞)·관제소 기록(발사 뒤) — 관제소·발사·정지는 모두 가짜다."""

    def _main(self, d, *extra, permit=(True, "ok: 묶인 이슈 1건 — 인계해도 된다", None),
              record=(True, ["원장    관제소 소유 아님", "승계    1/1건 승계", "잠금    lease: 1건",
                             "정지    옛 세션 abcd1234 을 120초 뒤 자동 정지"]), old_name="제목 2", facts=None):
        if permit[2] is None:
            permit = (permit[0], permit[1], {"asked": True, "issues": [5], "team": False})
        out, err = io.StringIO(), io.StringIO()
        env = {"CLAUDE_CODE_SESSION_ID": "abcd1234-0000"}
        with mock.patch.dict(os.environ, env, clear=False), \
             mock.patch.object(relay, "load_job_state", return_value={"name": old_name}), \
             mock.patch.object(relay, "issue_facts", return_value=facts) as fa, \
             mock.patch.object(relay, "agents_rows", return_value=BG_ROW), \
             mock.patch.object(relay, "guard_permit", return_value=permit) as gp, \
             mock.patch.object(relay, "launch", return_value=LAUNCH_OK) as la, \
             mock.patch.object(relay, "console_relay", return_value=record) as cr, \
             mock.patch.object(relay, "append_log") as log, \
             mock.patch.object(relay, "schedule_stop", return_value="abcd1234") as stop, \
             mock.patch("sys.stdout", out), mock.patch("sys.stderr", err):
            order = mock.Mock()
            for name, m in (("permit", gp), ("launch", la), ("record", cr)):
                order.attach_mock(m, name)
            rc = relay.main(["--cwd", d, *extra])
        return rc, out.getvalue(), err.getvalue(), dict(
            permit=gp, launch=la, record=cr, log=log, stop=stop, order=order, facts=fa)

    def test_main_refuses_when_the_console_refuses(self):
        why = "refused: #5 이 이슈에 산 세션이 있다 — bbbbbbbb(쉬는 중)"
        with tempfile.TemporaryDirectory() as d:
            _repo(d, HANDOFF)
            rc, out, err, m = self._main(d, permit=(False, why, NOT_ASKED))
        self.assertEqual(rc, 4)
        m["permit"].assert_called_once_with("abcd1234")
        m["launch"].assert_not_called()
        m["record"].assert_not_called()
        m["stop"].assert_not_called()
        self.assertIn(f"허가    {why}\n", out)
        self.assertIn(f"handoff-relay: 거부 — 관제소가 인계를 허가하지 않았다({why}). "
                      "옛 세션은 그대로 둔다.", err)
        self.assertEqual(m["log"].call_args[0][0], f"REFUSED old=abcd1234 cwd={d} {why}")

    def test_main_dry_run_does_not_ask_the_console(self):
        with tempfile.TemporaryDirectory() as d:
            _repo(d, HANDOFF)
            rc, out, err, m = self._main(d, "--dry-run")
        self.assertEqual(rc, 0)
        m["permit"].assert_not_called()
        m["launch"].assert_not_called()
        self.assertIn("허가    (dry-run — 묻지 않음)\n", out)

    def test_main_asks_before_the_launch_and_records_after_it(self):
        with tempfile.TemporaryDirectory() as d:
            _repo(d, HANDOFF)
            rc, out, err, m = self._main(d)
        self.assertEqual(rc, 0)
        self.assertEqual([c[0] for c in m["order"].mock_calls], ["permit", "launch", "record"])
        m["permit"].assert_called_once_with("abcd1234")
        args, kw = m["record"].call_args
        self.assertEqual(args, (5, "abcd1234"))
        self.assertEqual((kw["new_id"], kw["delay"], kw["stop"]), ("beef0000", relay.STOP_DELAY_SEC, True))
        m["stop"].assert_not_called()                   # 관제소가 있으면 정지는 관제소의 일이다
        self.assertIn("허가    ok: 묶인 이슈 1건 — 인계해도 된다\n", out)
        self.assertIn("잠금    lease: 1건\n", out)
        self.assertIn("정지    옛 세션 abcd1234 을 120초 뒤 자동 정지\n", out)
        self.assertIn(" lease=lease: 1건 ", m["log"].call_args[0][0])

    LEDGER_OK = (True, "ok: 묶인 이슈 1건", {"asked": True, "issues": [7], "team": False, "prompt": "조수 발사문", "cwd": "/w/repo"})

    def _ledger(self, *extra, **kw):
        """`--ledger 7` — 저장소도 HANDOFF.md 도 없는 폴더에서 부른다."""
        with tempfile.TemporaryDirectory() as d, \
             mock.patch.object(relay, "ensure_exclude") as excl, \
             mock.patch.object(relay, "handoff_gate", side_effect=AssertionError("HANDOFF.md 를 보지 않는다")):
            got = self._main(d, "--ledger", "7", *extra, **{"permit": self.LEDGER_OK, "old_name": "#7 1회 [조수] 관제소", **kw})
        excl.assert_not_called()
        return got

    def test_ledger_relay_launches_what_the_console_gave(self):
        record = (True, ["원장    등재", "승계    1/1건 승계", "잠금    lease: 1건", "살려 둠    켬",
                         "남은 글    2건 — 새 세대에 넘겨라", "정지    옛 세션 abcd1234 을 120초 뒤 자동 정지"])
        rc, out, err, m = self._ledger(record=record)
        self.assertEqual(rc, 0, err)
        self.assertEqual([c[0] for c in m["order"].mock_calls], ["permit", "launch", "record"])
        m["permit"].assert_called_once_with("abcd1234", ledger=7)
        argv, cwd = m["launch"].call_args[0]
        self.assertEqual((argv[-1], cwd), ("조수 발사문", "/w/repo"))
        self.assertEqual(argv[argv.index("--name") + 1], "#7 2회 [조수] 관제소")
        args, kw = m["record"].call_args
        self.assertEqual((args, kw["new_id"], kw["stop"]), ((7, "abcd1234"), "beef0000", True))
        self.assertIn("살려 둠    켬\n남은 글    2건 — 새 세대에 넘겨라\n정지    ", out)
        self.assertIn(" cwd=/w/repo ", m["log"].call_args[0][0])

    def test_with_ctx_budget_rewrites_only_the_settings_env(self):
        """조수의 끊을 선(이슈 #20692) — 옛 세대의 설정에 없거나 다른 값이어도 관제소가 준 값으로 띄운다."""
        base = '{"crossSessionInbound":"accept","env":{"WATCHDOG_HOME":"/h","ESQ_CTX_BUDGET":"900000"}}'
        flags = ["--effort", "high", "--settings", base, "--dangerously-skip-permissions"]
        got = relay.with_ctx_budget(flags, 250000)
        self.assertEqual(got[:3], ["--effort", "high", "--dangerously-skip-permissions"])
        self.assertEqual(json.loads(got[got.index("--settings") + 1]),
                         {"crossSessionInbound": "accept", "env": {"WATCHDOG_HOME": "/h", "ESQ_CTX_BUDGET": "250000"}})
        self.assertEqual(json.loads(relay.with_ctx_budget([], 250000)[1]), {"env": {"ESQ_CTX_BUDGET": "250000"}})
        for none in (None, 0, "250000", True):                   # 옛 관제소는 선을 안 준다 — 물려받은 그대로
            self.assertEqual(relay.with_ctx_budget(flags, none), flags)
        path = ["--settings", "/x/settings.json"]
        self.assertEqual(relay.with_ctx_budget(path, 250000), path)

    def test_ledger_relay_carries_the_ctx_budget(self):
        ok, msg, seen = self.LEDGER_OK
        rc, out, err, m = self._ledger(permit=(ok, msg, {**seen, "ctx_budget": 250000}))
        self.assertEqual(rc, 0, err)
        argv, _cwd = m["launch"].call_args[0]
        self.assertEqual(argv.count("--settings"), 1)
        self.assertEqual(json.loads(argv[argv.index("--settings") + 1])["env"], {"ESQ_CTX_BUDGET": "250000"})

    def test_ledger_relay_renames_without_losing_the_prompt(self):
        """잡 기록이 없거나 손 이름이면 허가 뒤에 관제소 이름으로 다시 짓는다 — 발사문과 폴더는 그대로다."""
        facts = dict(title="t", pos=None, root=7, next_name="#7 4회 조수", pan=None)
        for old_name in ("", "손 이름"):
            rc, out, err, m = self._ledger(old_name=old_name, facts=facts)
            self.assertEqual(rc, 0, err)
            argv, cwd = m["launch"].call_args[0]
            self.assertEqual((argv[argv.index("--name") + 1], argv[-1], cwd), ("#7 4회 조수", "조수 발사문", "/w/repo"))

    def test_ledger_relay_launches_nothing_when_refused(self):
        rc, out, err, m = self._ledger(permit=(False, "refused: #7 원장부터 갱신하라", NOT_ASKED))
        self.assertEqual(rc, 4)
        m["launch"].assert_not_called()
        m["record"].assert_not_called()
        self.assertIn("원장부터 갱신하라", err)

    def test_ledger_relay_refuses_an_old_console(self):
        """허가만 주고 발사문을 안 주는 옛 관제소 — 진짜 `guard_permit` 을 지나 rc 4 이고 발사 0번이다."""
        real, plain = relay.guard_permit, '{"ok": true, "msg": "ok: 묶인 이슈 1건", "issues": [7], "team": false}'
        ans = real("abcd1234", run=lambda *a, **k: _Done(0, plain), ledger=7)
        rc, out, err, m = self._ledger(permit=ans)
        self.assertEqual(rc, 4)
        m["launch"].assert_not_called()

    def test_ledger_relay_needs_a_console_and_a_session(self):
        for kind in ("console", "session"):
            patch = (mock.patch.object(relay, "GUARD_CLI", "") if kind == "console"
                     else mock.patch.object(relay, "own_bg_id", return_value=""))
            for extra in ((), ("--dry-run",)):
                with patch:
                    rc, out, err, m = self._ledger(*extra)
                self.assertEqual(rc, 2, kind)
                self.assertIn("handoff-relay: 거부 — --ledger", err)
                m["permit"].assert_not_called()
                m["launch"].assert_not_called()

    def test_ledger_flag_belongs_to_the_relay_only(self):
        for cmd in ("measure", "save", "check", "restore"):
            with _quiet(), mock.patch.object(relay, "save_snapshot") as save, mock.patch.object(relay, "restore") as rest:
                self.assertEqual(relay.main([cmd, "--ledger", "7"]), 2, cmd)
            save.assert_not_called()
            rest.assert_not_called()
        for bad in ("0", "-3"):                         # 0 을 「안 줬다」로 읽으면 보통 이어달리기로 넘어간다
            with _quiet(), mock.patch.object(relay, "handoff_gate", side_effect=AssertionError("보통 길로 갔다")):
                self.assertEqual(relay.main(["--ledger", bad]), 2, bad)

    def test_ledger_dry_run_does_not_ask(self):
        rc, out, err, m = self._ledger("--dry-run")
        self.assertEqual(rc, 0, err)
        m["permit"].assert_not_called()
        m["launch"].assert_not_called()
        self.assertIn("발사문  (관제소 허가 답에서 온다)\n", out)
        self.assertIn("허가    (dry-run — 묻지 않음)\n", out)

    def test_main_renames_a_hand_named_session_after_its_issue(self):
        """이슈 #1994 — 이름에 `#N` 이 없는 손 세션도 허가 답의 주 이슈가 있으면 관제소가 지은 이름(relay-facts
        `next_name`)으로 이어달린다. 허가 뒤에 묻는다 — 주 이슈는 허가 답에서만 안다."""
        given = "#1989 7회 사이트별 납품 한눈에 보기"
        facts = dict(title="사이트별 납품 한눈에 보기", pos=None, root=1989, next_name=given, pan=None)
        permit = (True, "ok", {"asked": True, "issues": [1989, 5], "team": False})
        with tempfile.TemporaryDirectory() as d:
            _repo(d, HANDOFF)
            rc, out, err, m = self._main(d, permit=permit, old_name="납품이력-대시보드", facts=facts)
        self.assertEqual(rc, 0, err)
        m["facts"].assert_called_once_with(1989)
        argv = m["launch"].call_args[0][0]
        self.assertEqual(argv[argv.index("--name") + 1], given)
        self.assertEqual(argv.count("--name"), 1)
        self.assertIn("2세대", argv[-1])                           # 세대는 옛 이름 기준 그대로
        self.assertIn(f"이름    「{given}」 — 관제소가 #1989 이름으로 지었다\n", out)
        self.assertIn(f"name={given!r}", m["log"].call_args[0][0])

    def test_main_keeps_the_hand_name_when_it_cannot_rename(self):
        """관제소 이름을 못 받으면(답 없음·빈 이름), 손 지정(--name)이면, 묶인 이슈가 없으면, 이미 `#N` 이름이면
        허가 뒤에 다시 짓지 않는다 — 지금 규칙 그대로다."""
        empty = dict(title="t", pos=None, root=5, next_name="", pan=None)
        given = dict(title="t", pos=None, root=5, next_name="#5 9회 t", pan=None)
        cases = (
            (dict(facts=None), "제목 3", [mock.call(5)]),
            (dict(facts=empty), "제목 3", [mock.call(5)]),
            (dict(facts=given, permit=(True, "ok", {"asked": True, "issues": [], "team": False})), "제목 3", []),
            (dict(facts=given, old_name="#5 2회 t"), "#5 9회 t", [mock.call(5)]),     # next_name 안에서 한 번뿐
        )
        for kw, want, calls in cases:
            with tempfile.TemporaryDirectory() as d:
                _repo(d, HANDOFF)
                rc, out, err, m = self._main(d, **kw)
            self.assertEqual(rc, 0, err)
            argv = m["launch"].call_args[0][0]
            self.assertEqual(argv[argv.index("--name") + 1], want, kw)
            self.assertEqual(m["facts"].call_args_list, calls, kw)
            self.assertNotIn("이름    ", out)
        with tempfile.TemporaryDirectory() as d:
            _repo(d, HANDOFF)
            rc, out, err, m = self._main(d, "--name", "손 이름", facts=given)
        argv = m["launch"].call_args[0][0]
        self.assertEqual(argv[argv.index("--name") + 1], "손 이름")
        m["facts"].assert_not_called()

    def test_main_dry_run_keeps_the_hand_name(self):
        """dry-run 은 허가를 묻지 않으니 주 이슈를 모른다 — 지금 이름 그대로다."""
        facts = dict(title="t", pos=None, root=5, next_name="#5 9회 t", pan=None)
        with tempfile.TemporaryDirectory() as d:
            _repo(d, HANDOFF)
            rc, out, err, m = self._main(d, "--dry-run", facts=facts)
        self.assertEqual(rc, 0)
        self.assertIn("새 세션  「제목 3」", out)
        m["facts"].assert_not_called()

    def test_main_says_the_record_is_kept(self):
        """못 닿아 기록을 남겨 뒀으면(이슈 #20676) 실패라고도, 정지를 예약했다고도, 옛 세션을 손으로 닫으라고도 하지 않는다."""
        with tempfile.TemporaryDirectory() as d:
            _repo(d, HANDOFF)
            rc, out, err, m = self._main(d, record=(None, "못 닿았다"))
        self.assertEqual(rc, 0)
        self.assertIn("잠금    아직 못 적음 — 못 닿았다\n", out)
        self.assertIn("정지    기록이 관제소에 닿으면 그때 예약한다 — 이 세션은 일을 더 하지 말고 턴을 끝내라\n", out)
        self.assertNotIn("손으로 닫아라", out)

    def test_main_keeps_going_when_the_record_fails(self):
        """새 세대는 이미 떴다 — 관제소 기록이 실패해도 이어달리기는 계속하고(rc 0) 사유를 보인다. 정지를 예약했다고
        말하지 않는다 — 옛 세션은 손으로 닫는다."""
        with tempfile.TemporaryDirectory() as d:
            _repo(d, HANDOFF)
            rc, out, err, m = self._main(d, record=(False, "관제소에 못 물어봤다(timed out)"))
        self.assertEqual(rc, 0)
        self.assertIn("잠금    관제소 기록 실패: 관제소에 못 물어봤다(timed out)\n", out)
        self.assertIn("정지    예약 못 함 — 관제소 기록 실패(관제소에 못 물어봤다(timed out)). 옛 세션은 손으로 닫아라\n",
                      out)
        m["stop"].assert_not_called()


# ---------------------------------------------------------------- restore — 인계문 판으로 새 워크트리(이슈 #1779 판 2)

RBR = "i1779-old"


def _landed(d, save=True, branch=RBR):
    """기준 브랜치(이름을 돌려준다) + 옛 브랜치 `branch`(커밋 하나, 판 하나). 메인 체크아웃은 기준 브랜치로 돌아오고
    작업트리의 HANDOFF.md 는 지운다 — 착지 뒤 새 회차가 메인 체크아웃에서 시작하는 꼴."""
    _repo(d)
    base = _git(d, "symbolic-ref", "--short", "HEAD")
    subprocess.run(["git", "-C", d, "checkout", "-q", "-b", branch], check=True)
    _commit(d, "옛 브랜치 작업")
    if save:
        pathlib.Path(d, "HANDOFF.md").write_text(HANDOFF)
        rc, _, err = _save(d)
        assert rc == 0, err
    subprocess.run(["git", "-C", d, "checkout", "-q", base], check=True)
    pathlib.Path(d, "HANDOFF.md").unlink(missing_ok=True)
    return base


def _wt_root(d):
    return os.path.join(os.path.realpath(d), ".claude", "worktrees")


class Restore(unittest.TestCase):
    REF = f"refs/handoff/{RBR}"

    def test_restore_writes_snapshot_handoff_into_new_worktree(self):
        with tempfile.TemporaryDirectory() as d:
            base = _landed(d)
            snap = _git(d, "rev-parse", self.REF)
            r = relay.restore(d, RBR, base)
            want = os.path.join(_wt_root(d), f"{RBR}-2")
            self.assertEqual(r, dict(path=want, branch=f"{RBR}-2", base_sha=_git(d, "rev-parse", base),
                                     handoff="restored", snapshot=snap))
            self.assertEqual(pathlib.Path(want, "HANDOFF.md").read_text(), HANDOFF)
            self.assertEqual(_git(want, "symbolic-ref", "--short", "HEAD"), f"{RBR}-2")
            self.assertEqual(_git(want, "rev-parse", "HEAD"), _git(d, "rev-parse", base))
            excl = _git(want, "rev-parse", "--path-format=absolute", "--git-path", "info/exclude")
            self.assertIn("/HANDOFF.md", _exclude_lines(excl))
            self.assertEqual(_git(want, "status", "--porcelain"), "")        # 인계문은 미추적·제외 — 더럽히지 않는다

    def test_restore_does_not_move_the_ref(self):
        with tempfile.TemporaryDirectory() as d:
            base = _landed(d)
            before = _git(d, "for-each-ref", "--format=%(refname) %(objectname)", "refs/handoff/")
            relay.restore(d, RBR, base)
            self.assertEqual(_git(d, "for-each-ref", "--format=%(refname) %(objectname)", "refs/handoff/"), before)
            self.assertEqual(len(relay.snapshot_chain(d, self.REF)), 1)     # 새 판 없음, 새 브랜치 판도 없음

    def test_restore_picks_next_free_name(self):
        with tempfile.TemporaryDirectory() as d:
            base = _landed(d)
            _git(d, "branch", f"{RBR}-2")                                     # 브랜치로 막힘
            os.makedirs(os.path.join(_wt_root(d), f"{RBR}-3"))                # 경로로 막힘
            r = relay.restore(d, RBR, base)
            self.assertEqual(r["branch"], f"{RBR}-4")
            self.assertEqual(r["path"], os.path.join(_wt_root(d), f"{RBR}-4"))
            r = relay.restore(d, RBR, base, name="i1779-hand")              # 손 지정 이름
            self.assertEqual((r["branch"], r["path"]), ("i1779-hand", os.path.join(_wt_root(d), "i1779-hand")))
            with self.assertRaises(relay.RestoreError):
                relay.restore(d, RBR, base, name=f"{RBR}-2")                # 손 지정 이름이 이미 있으면 거부
            with self.assertRaises(relay.RestoreError):
                relay.restore(d, RBR, base, name=f"{RBR}-3")

    def test_restore_skips_names_with_a_leftover_snapshot_ref(self):
        """판 ref 는 지우지 않는다 — 브랜치가 지워진 `-2` 의 낡은 판이 남아 있으면 그 이름은 쓰지 않는다."""
        with tempfile.TemporaryDirectory() as d:
            base = _landed(d)
            snap = _git(d, "rev-parse", self.REF)
            _git(d, "update-ref", f"refs/handoff/{RBR}-2", snap)              # 낡은 판, 브랜치·경로 없음
            r = relay.restore(d, RBR, base)
            self.assertEqual(r["branch"], f"{RBR}-3")
            with self.assertRaises(relay.RestoreError):
                relay.restore(d, RBR, base, name=f"{RBR}-2")                # 손 지정도 거부
            self.assertEqual(_git(d, "branch", "--list", f"{RBR}-2"), "")

    def test_restore_rolls_back_when_writing_the_handoff_fails(self):
        with tempfile.TemporaryDirectory() as d:
            base = _landed(d)
            want = os.path.join(_wt_root(d), f"{RBR}-2")
            real_open = open

            def failing_open(path, *a, **k):
                if str(path) == os.path.join(want, "HANDOFF.md"):
                    raise OSError(28, "No space left on device")
                return real_open(path, *a, **k)

            for patch in (mock.patch.object(relay, "ensure_exclude", side_effect=PermissionError(13, "denied")),
                          mock.patch("builtins.open", failing_open)):
                with patch, self.assertRaises(relay.RestoreError) as cm:
                    relay.restore(d, RBR, base)
                self.assertIn("되감았다", str(cm.exception))
                self.assertFalse(os.path.exists(want))
                self.assertEqual(_git(d, "branch", "--list", f"{RBR}-2"), "")
                self.assertEqual(len([l for l in _git(d, "worktree", "list", "--porcelain").splitlines()
                                      if l.startswith("worktree ")]), 1)
            self.assertEqual(relay.restore(d, RBR, base)["branch"], f"{RBR}-2")   # 되감았으니 같은 이름을 다시 쓴다

    def test_restore_unreadable_snapshot_fails_before_worktree(self):
        with tempfile.TemporaryDirectory() as d:
            base = _landed(d)
            with mock.patch.object(relay, "_git_bytes", return_value=(1, b"")), \
                    self.assertRaises(relay.RestoreError):
                relay.restore(d, RBR, base)
            self.assertFalse(os.path.exists(_wt_root(d)))
            self.assertEqual(_git(d, "branch", "--list", f"{RBR}-2"), "")

    def test_restore_without_snapshot_makes_worktree_only(self):
        with tempfile.TemporaryDirectory() as d:
            base = _landed(d, save=False)
            r = relay.restore(d, RBR, base)
            self.assertEqual((r["handoff"], r["snapshot"]), ("none", ""))
            self.assertTrue(os.path.isdir(r["path"]))
            self.assertFalse(os.path.exists(os.path.join(r["path"], "HANDOFF.md")))
            self.assertEqual(_git(d, "for-each-ref", "refs/handoff/"), "")

    def test_restore_missing_base_fails_without_worktree(self):
        with tempfile.TemporaryDirectory() as d:
            _landed(d)
            with self.assertRaises(relay.RestoreError) as cm:
                relay.restore(d, RBR, "no-such-base")
            self.assertIn("no-such-base", str(cm.exception))
            self.assertFalse(os.path.exists(_wt_root(d)))
            self.assertEqual(len([l for l in _git(d, "worktree", "list", "--porcelain").splitlines()
                                  if l.startswith("worktree ")]), 1)
            self.assertEqual(_git(d, "branch", "--list", f"{RBR}-2"), "")
            with self.assertRaises(relay.RestoreError):
                relay.restore(d, "", "no-such-base")

    def test_restore_from_snapshot_alone_after_branch_and_worktree_are_gone(self):
        """실사용 꼴 — 옛 브랜치는 연결 워크트리에서 판을 남기고, 머지 워커가 워크트리를 지우고 브랜치도 지웠다.
        새 회차는 메인 체크아웃이 아닌 다른 연결 워크트리 안의 하위 디렉터리에서 불러도 메인 뿌리 아래에 짓는다."""
        with tempfile.TemporaryDirectory() as d:
            _repo(d)
            base = _git(d, "symbolic-ref", "--short", "HEAD")
            old = os.path.join(d, "old-wt")
            _git(d, "worktree", "add", "-q", "-b", RBR, old, base)
            _commit(old, "옛 브랜치 작업")
            pathlib.Path(old, "HANDOFF.md").write_text(HANDOFF)
            self.assertEqual(_save(old)[0], 0)
            snap = _git(d, "rev-parse", self.REF)
            _git(d, "worktree", "remove", "--force", old)
            _git(d, "branch", "-D", RBR)
            other = os.path.join(d, "other-wt")
            _git(d, "worktree", "add", "-q", "-b", "elsewhere", other, base)
            sub = os.path.join(other, "sub")
            os.makedirs(sub)
            r = relay.restore(sub, RBR, base)
            self.assertEqual(r["path"], os.path.join(_wt_root(d), f"{RBR}-2"))
            self.assertEqual((r["handoff"], r["snapshot"]), ("restored", snap))
            self.assertEqual(pathlib.Path(r["path"], "HANDOFF.md").read_text(), HANDOFF)

    def _restore_chain(self, d, base, first, look, times):
        """`first` 를 되살리고 그 결과를 다시 되살리기를 `times` 번 — 새 브랜치 이름 목록. 되살린 브랜치도 판을 남긴다
        (실사용 꼴 — 그 회차가 인계문을 저장하고 착지한다)."""
        names, cur = [], first
        for _ in range(times):
            r = relay.restore(d, cur, base, issue_lookup=look)
            pathlib.Path(r["path"], "HANDOFF.md").write_text(HANDOFF)
            self.assertEqual(_save(r["path"])[0], 0)
            names.append(r["branch"])
            cur = r["branch"]
        return names

    def test_restore_names_after_the_pan_to_continue(self):
        """이슈 #1994 — `i<N>-…` 브랜치이고 관제소가 이을 판(relay-facts `pan`)을 알려 주면 새 브랜치는 `i<N>-p<k>`,
        이미 있으면 `-2`, `-3` … — 되살림을 거듭해도 `-2-2` 가 생기지 않는다."""
        br = "i1989-site-portal-design-2"
        calls = []

        def look(n):
            calls.append(n)
            return dict(title="t", pos=None, root=n, next_name="", pan=(3, 3, "외부 지원 사이트"))
        with tempfile.TemporaryDirectory() as d:
            base = _landed(d, branch=br)
            names = self._restore_chain(d, base, br, look, 3)
            self.assertEqual(names, ["i1989-p3", "i1989-p3-2", "i1989-p3-3"])
            self.assertEqual(calls, [1989] * 3)
            r = relay.restore(d, br, base, name="i1989-hand", issue_lookup=_never)   # 손 지정은 묻지 않는다
            self.assertEqual(r["branch"], "i1989-hand")

    def test_restore_without_a_pan_strips_the_number_suffix_before_counting(self):
        """판을 모르면(판 장부 없음·관제소 답 없음·옛 관제소 튜플·예외) 끝의 `-숫자` 접미를 뗀 바탕에 `-2` 부터 —
        `i1989-site-portal-design-2` 를 되살리면 바탕의 `-2` 가 자기 자신이라 `-3` 이다(`-2-2` 가 아니다)."""
        br = "i1989-site-portal-design-2"

        def boom(_):
            raise RuntimeError("관제소")
        for look in (None, lambda n: None, boom, lambda n: ("t", None, n),
                     lambda n: dict(title="t", pos=None, root=n, next_name="", pan=None)):
            with tempfile.TemporaryDirectory() as d:
                base = _landed(d, branch=br)
                names = self._restore_chain(d, base, br, look, 3)
                self.assertEqual(names, ["i1989-site-portal-design-3", "i1989-site-portal-design-4",
                                         "i1989-site-portal-design-5"], look)
        with tempfile.TemporaryDirectory() as d:                          # 접미 없는 브랜치부터 이어 되살린다
            base = _landed(d, branch="i1989-site-portal-design")
            names = self._restore_chain(d, base, "i1989-site-portal-design", None, 2)
            self.assertEqual(names, ["i1989-site-portal-design-2", "i1989-site-portal-design-3"])
        with tempfile.TemporaryDirectory() as d:                          # 판 꼴 브랜치를 판 없이 되살려도 같다
            base = _landed(d, branch="i1989-p3-2")
            self.assertEqual(self._restore_chain(d, base, "i1989-p3-2", None, 2), ["i1989-p3-3", "i1989-p3-4"])

    def test_restore_asks_the_console_only_for_an_issue_branch(self):
        """이슈 번호를 이름에 품은 브랜치(`i<N>-…`·`worktree-i<N>-…`)만 묻는다 — 다른 브랜치는 접미 규칙이다. 접미를
        떼면 비는 이름은 떼지 않는다. `_never` 는 `_lookup` 이 삼키므로 물었는지는 부른 기록으로 잰다."""
        for br, want in (("feature-12-3", "feature-2"), ("i12x-3", "i12x-2"), ("worktree-x12-3", "worktree-x12-2")):
            calls = []
            with tempfile.TemporaryDirectory() as d:
                base = _landed(d, branch=br)
                self.assertEqual(relay.restore(d, br, base, issue_lookup=calls.append)["branch"], want)
            self.assertEqual(calls, [], br)

    def test_restore_reads_a_worktree_prefixed_issue_branch(self):
        """이슈 #1994 — 이 저장소의 워크트리 브랜치는 `worktree-i<N>-…` 꼴이다. 그 접두도 이슈 브랜치로 읽고 이름에
        남긴다 — 판이 있으면 `worktree-i<N>-p<k>`, 없으면 접미를 뗀 바탕에 `-2` 부터."""
        br = "worktree-i1994-session-naming"
        calls = []

        def look(n):
            calls.append(n)
            return dict(title="t", pos=None, root=n, next_name="", pan=(2, 3, "외부 지원 사이트"))
        with tempfile.TemporaryDirectory() as d:
            base = _landed(d, branch=br)
            self.assertEqual(self._restore_chain(d, base, br, look, 2), ["worktree-i1994-p2", "worktree-i1994-p2-2"])
        self.assertEqual(calls, [1994, 1994])
        with tempfile.TemporaryDirectory() as d:
            base = _landed(d, branch=br)
            self.assertEqual(self._restore_chain(d, base, br, lambda n: None, 2),
                             ["worktree-i1994-session-naming-2", "worktree-i1994-session-naming-3"])

    def test_restore_name_worktree_prefix_unit(self):
        """`restore_name` 만 — git 없이 `taken` 집합으로."""
        pan = lambda n: dict(title="t", pan=(2, 3, "판"))           # noqa: E731
        self.assertEqual(relay.restore_name("worktree-i1994-session-naming", set().__contains__, pan),
                         "worktree-i1994-p2")
        self.assertEqual(relay.restore_name("worktree-i1994-p2", {"worktree-i1994-p2"}.__contains__, pan),
                         "worktree-i1994-p2-2")
        self.assertEqual(relay.restore_name("worktree-i1994-p2-2", {"worktree-i1994-p2", "worktree-i1994-p2-2"}
                                            .__contains__, lambda n: None), "worktree-i1994-p2-3")
        # 접두가 `worktree-` 가 아니면 이슈 브랜치가 아니다
        self.assertEqual(relay.restore_name("tree-i1994-x", set().__contains__, pan), "tree-i1994-x-2")

    def test_cli_prints_path_and_next_step(self):
        with tempfile.TemporaryDirectory() as d:
            base = _landed(d)
            snap = _git(d, "rev-parse", self.REF)
            sha = _git(d, "rev-parse", base)
            path = os.path.join(_wt_root(d), f"{RBR}-2")
            out, err = io.StringIO(), io.StringIO()
            with mock.patch.multiple(sys, stdout=out, stderr=err), \
                    mock.patch.object(relay, "issue_facts", return_value=None) as fa:
                rc = relay.main(["restore", RBR, "--base", base, "--cwd", d])
            self.assertEqual(rc, 0, err.getvalue())
            fa.assert_called_once_with(1779)                     # 되살린 브랜치 이름은 관제소의 이을 판을 묻는다
            self.assertEqual(out.getvalue().splitlines(), [
                f"복원 {path}",
                f"브랜치 {RBR}-2 (기준 {base} {sha[:7]})",
                f"인계문 HANDOFF.md — 판 {snap[:7]}",
                f"다음: EnterWorktree(path={path}) → handoff 스킬 Resume 2~3단계(전체 대조). check 빠른 길은 "
                "쓰지 않는다 — 되살린 인계문의 현 상태는 옛 브랜치 값이다",
            ])
            out = io.StringIO()
            pan = dict(title="t", pos=None, root=1779, next_name="", pan=(2, 4, "판 제목"))
            with mock.patch.multiple(sys, stdout=out, stderr=io.StringIO()), \
                    mock.patch.object(relay, "issue_facts", return_value=pan):
                self.assertEqual(relay.main(["restore", RBR, "--base", base, "--cwd", d]), 0)
            self.assertIn(f"브랜치 i1779-p2 (기준 {base} {sha[:7]})", out.getvalue().splitlines())
            out = io.StringIO()
            with mock.patch.multiple(sys, stdout=out, stderr=io.StringIO()):
                rc = relay.main(["restore", "no-snap-branch", "--base", base, "--cwd", d])
            self.assertEqual(rc, 0)
            self.assertIn("인계문 판 없음 — 판 장부와 [잔여 본문] 으로 잇는다", out.getvalue().splitlines())
            for argv in (["restore", RBR, "--base", "no-such-base", "--cwd", d],   # 기준 없음
                         ["restore", "--base", base, "--cwd", d],                  # 브랜치 없음
                         ["restore", RBR, "--cwd", d]):                            # --base 없음
                err = io.StringIO()
                with mock.patch.multiple(sys, stdout=io.StringIO(), stderr=err):
                    self.assertEqual(relay.main(argv), 1, argv)
                self.assertIn("handoff-relay restore: 거부 — ", err.getvalue())
            err = io.StringIO()
            with mock.patch.multiple(sys, stdout=io.StringIO(), stderr=err):
                self.assertEqual(relay.main(["save", "stray", "--cwd", d]), 2)  # 다른 명령은 둘째 인자를 받지 않는다


# ---------------------------------------------------------------- 라이브 무접촉 그물(이슈 #841 리뷰)

class LiveDataNet(unittest.TestCase):
    def test_a_forgotten_mock_cannot_reach_the_live_console(self):
        """relay 는 DB 를 열지 않고(이슈 #1159) 관제소에는 `bin/relay-guard`(자식 프로세스 — env 를 물려받는다)로만
        닿는다. 모듈 그물이 `WATCHDOG_OPS` 를 닫힌 포트로, 토큰을 가짜로 돌려 두므로 목 없이 허가·기록을 불러도 라이브
        관제소에 닿지 않고 fail-closed 로 거절된다."""
        if not relay.GUARD_CLI or not os.access(relay.GUARD_CLI, os.X_OK):
            self.skipTest("관제소 트리가 없는 머신")
        self.assertEqual(os.environ.get("WATCHDOG_OPS"), "http://127.0.0.1:9")
        ok, why, seen = relay.guard_permit("abcd1234")
        self.assertFalse(ok)
        self.assertIn("닿지 못했다(http://127.0.0.1:9)", why)
        self.assertEqual(seen, dict(NOT_ASKED, unreached=True))       # 못 물어봄 — 거절과 가른다(리뷰 M3)
        ok, why = relay.console_relay(0, "abcd1234", new_id="beef0000")
        self.assertFalse(ok)
        self.assertIn("닿지 못했다(http://127.0.0.1:9)", why)