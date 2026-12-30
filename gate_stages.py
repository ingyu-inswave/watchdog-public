"""머지 게이트 출력을 단계로 가른다(이슈 #1328 D2) — 순수 함수만. 시각·위치는 부르는 쪽이 준다.

단계 이름은 저장 자료의 키다(결정 6, 되돌리는 비용 높음) — `merge_stage.name` 에 그대로 들어가고 「보통 시간」이
이름으로 묶인다. 이름을 바꾸면 옛 기록과 새 기록이 다른 단계로 갈린다.

번호 단계는 저장소마다 `준비` · <게이트 명령의 단계들> · `올리기` 다. `준비`(워커가 집은 때 → 게이트 명령 시작)와
`올리기`(게이트 끝 → 머지됨·실패)는 이 모듈이 아니라 머지 워커가 D1 시각으로 적는다. 여기는 게이트 명령 출력 안의
단계만 가른다. 판정 줄(`[claude-test] 판정 : …`)과 edge 요약 블록(`BUILD …` 부터)은 단계가 아니고 위치만 남긴다.

**claude**(`bin/claude-test`): 레인 줄 `[claude-test] <레인> : 실행됨|실패|건너뜀 · …`(건너뜀은 그 사본에 잴 것이 없다는 뜻이라
실패가 아니다 — 개인 묶음이 없는 사본의 `plugin-personal`. 발행 게이트 `pubgate` 의 건너뜀만 실패로 친다: 고객사 대조를
못 해 큐 마크가 빠지고 머지가 빨강이다 — `_SKIP_IS_FAIL`) 은 그 레인이 **끝난 뒤** 한 번
찍힌다(레인 안에서는 아무것도 안 찍는다). 그래서 레인 줄을 받은 때가 그 단계의 끝이고, 다음 번호 단계의 시작이다.
첫 번호 단계(claude 는 `짧은점검`)는 게이트 명령 시작에 연다. `짧은점검` 이나 발행 게이트가 지면 claude-test 는 나란히 돌던 나머지
레인을 끊고 그 줄을 찍지 않는다 — 미리 연 다음 칸은 줄이 안 와서 「안 함」(`close`)으로 닫힌다. 같이 도는 레인만 졌으면 실패한 단계는
첫 번호 단계 `짧은점검` 이다(그 레인들이 짧은 점검의 몫이다 — 안 그러면 머지 화면이 「단계 모름」이다, 이슈 #20121).
레인 사이 순서는 기본 목록(결정 6)을 따른다 — 목록 밖 이름(프로젝트 플러그인이 늘어 `plugin-a-b` 가 된 경우)이 오면
미리 연 칸의 시작을 넘겨받는다. 같이 도는 레인(발행 게이트 `pubgate` 와 `개인점검`, 화자 식별 시험 `spk` — claude-home 갈래는 `laptop-run` 과 `pubgate`)은 게이트
시작에 열고, 줄은 겹쳐 돈 레인이 끝난 뒤(join) 찍히므로 끝은 받은 때가 아니라
「시작 + 그 줄의 `in N s`」(받은 때보다 늦으면 받은 때)다. 건너뛴 레인은 잰 시간이 없어 시작이 곧 끝이다. 정직한 근사다: 레인 줄 사이 시각은 claude-test 가
줄을 내보낸 때이고, 머지 워커가 `PYTHONUNBUFFERED=1` 로 띄워야 레인이 끝날 때마다 줄이 온다(`merge_worker._gate_env`).
짧은 점검까지 모든 레인이 함께 돌고 줄만 정해진 차례로 온다(이슈 #20770·#20816). 그래서 관제소 레인 `pytest` 의 칸은 짧은 점검이 끝난 뒤 남은 시간이고,
그 뒤 칸들은 관제소 레인보다 먼저 끝났으면 0초에 가깝다. 그 레인이 실제로 돈 시간은 줄의 `in N s` 다.

**claude-quick**(`bin/claude-test --only precheck`, 이슈 #20121 판 3): claude 와 같은 줄이고 번호 단계가 `짧은점검` 하나다.
claude 갈래로 읽으면 돌지도 않은 `pytest` 칸이 초록 게이트에서 「끝남」으로 남는다.

**claude-home**(claude-home 의 `scripts/claude-home-test`, 이슈 #2294 판 A 작업 5): claude 와 같은 규칙이다. 줄 머리는
제 레인이 `[claude-home-test]` 이고, 1단계(관제소 트리가 claude-home 안) 동안은 그 트리의 claude-test 줄(`[claude-test]`)을
그대로 옮겨 찍는다 — 두 머리를 다 읽는다. 단계 이름은 레인 이름이라 머리가 달라도 같은 이름이면 한 칸이다.

**edge**(`bin/esq-test`): 줄마다 시각이 없다 — 받은 때가 곧 시각이다. gradle 태스크 머리 `> Task :<프로젝트>:<태스크>`
로 가른다. 묶는 규칙:
  - 게이트 명령 시작 → `빌드`(설정·문서·컴파일·리소스 등 아래 셋 전의 모든 태스크)
  - `> Task …:warInitBuild` → `warInitBuild`
  - `> Task …:test`(태스크 이름이 정확히 test) → `test`
  - `> Task …:npmInstallForTests` 또는 `…:jsTest` → `jsTest`(npm 설치는 JS 테스트의 준비라 같은 단계)
  - `BUILD SUCCESSFUL|FAILED` 줄 또는 `esq-test 요약` 머리 → 판정 블록(단계 아님), 도는 단계를 닫는다.
단계는 앞으로만 간다(gradle 이 순서를 바꿔 앞 단계 태스크가 늦게 와도 되돌아가지 않는다). 사이 단계를 건너뛰고
뒤 단계 표지가 오면 건너뛴 단계는 시작=끝인 끝남으로 둔다(태스크가 돌았는지 출력으로는 모른다).
`> Task … FAILED` 는 그 태스크의 단계를, 다른 `FAILED` 태스크는 도는 단계를 실패로 표시한다. `BUILD FAILED` 인데
실패 표시가 하나도 없으면 도는 단계가 실패다.
`[esq-test] 옆줄에서 함께 돈다` 줄이 있는 로그(EdgeSquare #2684, 이슈 #20819)는 규칙이 다르다. gradle 둘이 함께 돌고, 옆줄(jsTest 와
4.2.1 컴파일)의 출력은 앞줄(Java 시험)이 끝난 뒤 한꺼번에 붙는다. 그 줄이 없는 로그는 위 규칙 그대로 읽는다.
  - `test` 는 `:webapp-manager:test` 만 연다(`--parallel` 이라 다른 모듈의 시험이 컴파일 도중에 나온다). 다른 모듈의 시험이
    지면 실패 단계는 `test` 다.
  - `BUILD …` 줄은 gradle 마다 나오니 보지 않는다. `앞줄 rc=<n>` 이 앞줄의 도는 단계를, `jsTest rc=<n>` 이 jsTest 를 닫는다.
    판정 블록의 머리는 `esq-test 요약` 줄이다.
  - jsTest 의 시각은 `[task-time]` 줄의 것이다(받은 때로는 0초다). 그래서 앞 단계들과 겹친다. 받은 때를 모르는 자리(원격
    게이트)에서는 다른 단계처럼 비워 둔다.

그 밖의 게이트 명령은 단계를 못 가른다(빈 갈래) — 화면은 「준비 · 게이트 · 올리기」 셋으로 접는다(결정 33).
"""
import os
import re

PREP, UPLOAD = "준비", "올리기"
GENERIC_GATE = "게이트"
DEFAULT_STAGES = {
    # 관제소 작업 레포 게이트(이슈 #2294 판 A 작업 4, spec 3.4) — 훅·laptop-run 레인은 claude-home 게이트로 갔다
    # 짧은 점검이 맨 앞이고 지면 나머지는 끊긴다(이슈 #20121·#20816)
    "claude": (PREP, "짧은점검", "pytest", "plugin-edgesquare", "plugin-personal", "plugin-hooks", "diff-report",
               "off-plugins", "door", UPLOAD),
    "claude-quick": (PREP, "짧은점검", UPLOAD),
    # 1단계 꼴 — 옮겨 찍는 claude-test 레인(개인 플러그인은 `--skip`) 뒤에 제 레인이 온다
    "claude-home": (PREP, "pytest", "plugin-edgesquare", "plugin-hooks", "diff-report", "plugin-personal", "hooks",
                    "scrub-hooks", "facade", UPLOAD),
    "edge": (PREP, "빌드", "warInitBuild", "test", "jsTest", UPLOAD),
}
DEFAULT_LANES = {"claude": ("pubgate", "개인점검", "spk"), "claude-quick": ("pubgate", "개인점검", "spk"),
                 "claude-home": ("laptop-run", "pubgate"), "edge": ()}
_CLAUDE_PROFILES = ("claude", "claude-quick", "claude-home")    # 같은 줄 꼴(`[<도구>] <레인> : 실행됨|실패|건너뜀`)을 읽는 갈래
_LANES_IN_FIRST_STAGE = ("claude", "claude-quick")      # 같이 도는 레인이 첫 번호 단계(짧은 점검)의 몫인 갈래
GENERIC_STAGES = (PREP, GENERIC_GATE, UPLOAD)

# 게이트 명령(실행 파일 이름) → 갈래. 원격 게이트도 같은 도구를 원격에서 돌리므로 spec 의 `gate` 로 고른다.
_PROFILE_BY_TOOL = {"claude-test": "claude", "claude-home-test": "claude-home", "esq-test": "edge"}
_QUICK_ARGS = ["--only", "precheck"]            # `claude-test` 에 이 인자만 주면 짧은 점검만 돈다

_ANSI = re.compile(r"\x1b\[[0-9;?]*[A-Za-z]")
_CLAUDE_HEAD = r"^\[(?:claude-test|claude-home-test)\] "
_CLAUDE_LANE = re.compile(_CLAUDE_HEAD + r"(\S+) : (실행됨|실패|건너뜀)(?: · (.*))?$")
_CLAUDE_VERDICT = re.compile(_CLAUDE_HEAD + r"판정 : ")
_CLAUDE_NOT_STAGE = ("판정", "경고")
# 건너뜀이 곧 실패인 레인(머리말) — 그 밖 레인의 건너뜀은 끝남으로 친다(이슈 #2294 판 A 작업 4 리뷰 Important 1)
_SKIP_IS_FAIL = ("pubgate",)
_SECS = re.compile(r"\bin ([0-9]+(?:\.[0-9]+)?)s\b")
_TASK = re.compile(r"^> Task :((?:[\w.-]+:)*)([\w.-]+)(?:\s+(\S+))?\s*$")
_EDGE_TASK_STAGE = {"warInitBuild": "warInitBuild", "test": "test", "npmInstallForTests": "jsTest", "jsTest": "jsTest"}
_EDGE_VERDICT = re.compile(r"^(BUILD (?:SUCCESSFUL|FAILED)\b|─+ esq-test 요약)")
_SIDE_ON = re.compile(r"^\[esq-test\] 옆줄에서 함께 돈다")
_SIDE_VERDICT = re.compile(r"^─+ esq-test 요약")
_SIDE_RC = re.compile(r"^\[esq-test\] (앞줄|jsTest) rc=(\d+)")
_SIDE_TEST_PROJECT = "webapp-manager:"           # 이 프로젝트의 `test` 만 test 단계를 연다
_TASK_TIME = re.compile(r"^\[task-time\] :webapp-manager:(npmInstallForTests|jsTest) start=(\d+) end=(\d+)\b")


def strip_ansi(text):
    """ANSI 색 부호를 지운다(결정 24 — 로그 보기는 색 없이 글만)."""
    return _ANSI.sub("", text or "")


def profile_of(gate_argv):
    """게이트 명령 → 'claude' · 'claude-quick' · 'claude-home' · 'edge' · ''(단계를 못 가르는 명령)."""
    if not gate_argv:
        return ""
    profile = _PROFILE_BY_TOOL.get(os.path.basename(str(gate_argv[0])), "")
    return "claude-quick" if profile == "claude" and list(gate_argv[1:]) == _QUICK_ARGS else profile


def gate_plan(profile):
    """그 갈래의 게이트 명령 안 번호 단계(준비·올리기 빼고)."""
    return tuple(n for n in DEFAULT_STAGES.get(profile, ()) if n not in (PREP, UPLOAD))


class StageParser:
    """게이트 출력 줄을 받아 단계 상태를 쌓는다. `stages` 는 이름 → 칸 사전(`started`·`ended` 는 부르는 쪽이 준
    시각 그대로 — 실수 epoch 또는 None, `result` 는 run·done·fail, `offset` 은 그 단계가 로그에서 시작하는 바이트,
    `lane` 은 같이 도는 레인인가, `seq` 는 처음 본 순서). 시각 없이(None) 먹이면 위치·결과만 남는다 — 끝난 뒤 최종
    파일을 다시 잴 때 쓴다(`parse_text`)."""

    def __init__(self, profile):
        self.profile = profile
        self.stages = {}
        self.verdict_offset = None
        self._seq = 0
        self._cur = None                # 지금 도는 번호 단계 이름
        self._plan = gate_plan(profile)
        self._pos = 0                   # 기본 목록에서 다음에 열 자리
        self._fail_marked = False
        self._build_failed = False
        self._side = False              # edge — 옆줄이 함께 도는 로그인가

    # ── 칸 다루기 ────────────────────────────────────────────────────────────
    def _slot(self, name, lane=False):
        s = self.stages.get(name)
        if s is None:
            s = {"name": name, "started": None, "ended": None, "result": "run", "offset": None,
                 "lane": lane, "seq": self._seq}
            self._seq += 1
            self.stages[name] = s
        return s

    def _open(self, name, t, offset=None):
        s = self._slot(name)
        if s["started"] is None:
            s["started"] = t
        if s["offset"] is None and offset is not None:
            s["offset"] = offset
        self._cur = name
        return s

    def _close(self, name, t, result=None):
        s = self.stages.get(name)
        if s is None:
            return
        if s["ended"] is None:
            s["ended"] = t
        if result is not None and s["result"] != "fail":
            s["result"] = result
        elif s["result"] == "run":
            s["result"] = "done"
        if self._cur == name:
            self._cur = None

    def ordered(self):
        return sorted(self.stages.values(), key=lambda s: s["seq"])

    def failed_stage(self):
        name = next((s["name"] for s in self.ordered() if s["result"] == "fail" and not s["lane"]), None)
        return name or self._stage_of_failed_lanes()

    def _stage_of_failed_lanes(self):
        """번호 단계는 안 지고 같이 도는 레인만 졌을 때 그 레인들이 든 첫 번호 단계 이름, 아니면 None."""
        if self.profile not in _LANES_IN_FIRST_STAGE or self._plan[0] not in self.stages:
            return None
        failed = [s["lane"] for s in self.stages.values() if s["result"] == "fail"]
        return self._plan[0] if failed and all(failed) else None

    # ── 먹이기 ────────────────────────────────────────────────────────────────
    def begin(self, t, offset):
        """게이트 명령이 시작했다 — 첫 번호 단계와 같이 도는 레인을 연다. `offset` 은 게이트 출력이 로그에서
        시작하는 바이트(원격 사유 머리 줄 뒤)."""
        if self.profile in _CLAUDE_PROFILES:
            if self._plan:
                self._open(self._plan[0], t)
                self._pos = 1
            for lane in DEFAULT_LANES[self.profile]:
                s = self._slot(lane, lane=True)
                s["started"] = t
        elif self.profile == "edge":
            self._open(self._plan[0], t, offset)
            self._pos = 1

    def feed(self, line, offset, t):
        text = strip_ansi(line).rstrip("\r\n")
        if self.profile in _CLAUDE_PROFILES:
            self._feed_claude(text, offset, t)
        elif self.profile == "edge":
            self._feed_edge(text, offset, t)

    def _feed_claude(self, text, offset, t):
        if _CLAUDE_VERDICT.match(text):
            if self.verdict_offset is None:
                self.verdict_offset = offset
            return
        m = _CLAUDE_LANE.match(text)
        if not m or m.group(1) in _CLAUDE_NOT_STAGE:
            return
        name, word, rest = m.group(1), m.group(2), m.group(3) or ""
        result = "fail" if word == "실패" or (word == "건너뜀" and name in _SKIP_IS_FAIL) else "done"
        if name in DEFAULT_LANES[self.profile]:
            s = self._slot(name, lane=True)
            s["offset"] = offset if s["offset"] is None else s["offset"]
            end = t
            secs = _SECS.search(rest)
            if t is not None and s["started"] is not None and secs:
                end = min(t, s["started"] + float(secs.group(1)))
            elif word == "건너뜀" and result == "done":
                end = s["started"]
            s["ended"] = end
            s["result"] = result
            return
        if name not in self.stages:
            cur = self.stages.get(self._cur) if self._cur else None
            start = t
            if cur is not None and cur["ended"] is None and self._cur != name:
                # 미리 연 칸은 짐작이었다 — 그 시작을 실제 줄의 단계가 넘겨받고, 짐작 칸은 지운다
                start = cur["started"]
                if self._cur in self._plan:
                    self._pos = max(self._pos, self._plan.index(self._cur) + 1)
                del self.stages[self._cur]
                self._cur = None
            s = self._slot(name)
            s["started"] = start
        s = self.stages[name]
        if s["offset"] is None:
            s["offset"] = offset
        self._close(name, t, result)
        if name in self._plan:
            self._pos = max(self._pos, self._plan.index(name) + 1)
        while self._pos < len(self._plan) and self._plan[self._pos] in self.stages:
            self._pos += 1
        if self._pos < len(self._plan):
            self._open(self._plan[self._pos], t)
            self._pos += 1

    def _feed_side(self, text, offset, t):
        """옆줄이 함께 도는 edge 로그의 한 줄(머리말의 다른 규칙)."""
        if self.verdict_offset is not None:
            return
        if _SIDE_VERDICT.match(text):
            self.verdict_offset = offset
            return
        m = _SIDE_RC.match(text)
        if m:
            name = "jsTest" if m.group(1) == "jsTest" else self._cur
            unmarked = not any(s["result"] == "fail" for s in self.stages.values())
            if name is not None:
                self._close(name, t, "fail" if m.group(2) != "0" and unmarked else None)
            return
        m = _TASK_TIME.match(text)
        if m:
            js = self.stages.get("jsTest")
            if js is not None and t is not None:
                start, end = int(m.group(2)) / 1000, int(m.group(3)) / 1000
                js["started"] = min(js["started"], start)
                if m.group(1) == "jsTest":
                    js["ended"] = end
            return
        m = _TASK.match(text)
        if not m:
            return
        project, task, failed = m.group(1), m.group(2), m.group(3) == "FAILED"
        stage = _EDGE_TASK_STAGE.get(task)
        if stage == "test" and project != _SIDE_TEST_PROJECT:
            if failed:                              # 그 시험의 실패만 적는다 — 도는 단계는 그대로 간다
                s = self._slot("test")
                s["started"] = t if s["started"] is None else s["started"]
                s["offset"] = offset if s["offset"] is None else s["offset"]
                s["result"] = "fail"
            return
        if stage == "jsTest":                       # 앞줄이 어디까지 갔든 제 칸만 연다
            if stage not in self.stages:
                self._open(stage, t, offset)
        elif stage is not None:
            self._advance(stage, offset, t)
        if failed:
            target = stage if stage in self.stages else self._cur
            if target is not None:
                self.stages[target]["result"] = "fail"

    def _advance(self, stage, offset, t):
        """번호 단계 `stage` 의 표지가 왔다 — 뒤 단계면 도는 단계를 닫고 연다. 앞 단계면 그대로 둔다."""
        idx = self._plan.index(stage)
        cur_idx = self._plan.index(self._cur) if self._cur in self._plan else self._pos - 1
        if idx <= cur_idx:
            return
        if self._cur is not None:
            self._close(self._cur, t)
        for skipped in self._plan[max(cur_idx + 1, 0):idx]:
            if skipped not in self.stages:           # 표지 없이 지나간 단계 — 돌았는지는 모른다, 시작=끝
                self._open(skipped, t, offset)
                self._close(skipped, t, "done")
        self._open(stage, t, offset)
        self._pos = idx + 1

    def _feed_edge(self, text, offset, t):
        if self.verdict_offset is None and _SIDE_ON.match(text):
            self._side = True
        if self._side:
            self._feed_side(text, offset, t)
            return
        if _EDGE_VERDICT.match(text):
            if self.verdict_offset is None:
                self.verdict_offset = offset
            if text.startswith("BUILD FAILED"):
                self._build_failed = True
            if self._cur is not None:
                failed = self._build_failed and not self._fail_marked
                self._close(self._cur, t, "fail" if failed else None)
            return
        if self.verdict_offset is not None:
            return                                  # 요약 블록 안 — 단계 표지가 아니다
        m = _TASK.match(text)
        if not m:
            return
        task, status = m.group(2), (m.group(3) or "")
        stage = _EDGE_TASK_STAGE.get(task)
        if stage is not None:
            self._advance(stage, offset, t)
        if status == "FAILED":
            target = stage if stage in self.stages else self._cur
            if target is not None:
                self.stages[target]["result"] = "fail"
                self._fail_marked = True

    def finish(self, ok, t, timed_out=False):
        """게이트 명령이 끝났다 — 도는 단계를 닫는다. 초록이면 끝남, 아니면(시한 초과 포함) 실패 표시가 따로 없을 때만
        도는 단계를 실패로. 같이 도는 레인도 안 닫혔으면 같은 규칙으로 닫는다."""
        has_fail = any(s["result"] == "fail" for s in self.stages.values())
        for s in self.ordered():
            if s["result"] != "run":
                continue
            if ok:
                res = "done"
            elif timed_out or not has_fail:
                res = "fail"
                has_fail = True
            else:
                res = "close"
            if s["ended"] is None and s["started"] is not None:
                s["ended"] = t
            s["result"] = res
        self._cur = None
        # 화면은 적힌 단계 결과로 실패 단계를 고른다(`merge_progress._fail_info`) — `failed_stage` 와 같은 답을 남긴다
        first = None if ok else self._stage_of_failed_lanes()
        if first is not None:
            self.stages[first]["result"] = "fail"


def parse_text(profile, text, head_len=0):
    """끝난 로그 본문을 시각 없이 다시 잰다 → StageParser(위치·결과만). `head_len` 은 게이트 출력 앞 머리 줄의
    바이트 수 — 최종 파일 = 머리 + 출력이라 위치가 파일 기준이 되게 한다(본문 `text` 는 머리를 뺀 출력)."""
    p = StageParser(profile)
    off = head_len
    p.begin(None, off)
    for line in (text or "").splitlines(keepends=True):
        p.feed(line, off, None)
        off += len(line.encode("utf-8", "replace"))
    return p


def merge(live, final, ok, t, timed_out=False):
    """도는 동안 받은 시각(`live`) + 끝난 뒤 최종 파일에서 다시 잰 위치·결과(`final`)를 합친 StageParser 를 낸다.

    위치는 최종 파일이 정본이다 — 도는 동안 파일은 stdout·stderr 를 받은 차례대로 섞어 쓰지만 최종 파일은
    stdout+stderr 를 잇는다(`merge_worker._local_gate`). 시각은 받은 때가 정본이라 `live` 에서 가져온다.
    `live` 에만 있는 단계(최종 파일에서 표지를 못 찾음)는 위치 없이 남는다. 끝으로 `finish(ok, t)` 를 건다."""
    out = StageParser(final.profile)
    names = [s["name"] for s in final.ordered()]
    names += [s["name"] for s in live.ordered() if s["name"] not in final.stages]
    for name in names:
        f, lv = final.stages.get(name), live.stages.get(name)
        s = out._slot(name, lane=(f or lv)["lane"])
        s["offset"] = f["offset"] if f is not None else None
        s["started"] = lv["started"] if lv is not None else None
        s["ended"] = lv["ended"] if lv is not None else None
        if f is not None and f["result"] != "run":
            # 최종 파일에서 닫힌 단계 — 결과는 그쪽이 정본. 도는 동안 끝을 못 받았으면(마지막 줄을 받기 전에
            # 게이트가 끝남) 끝은 게이트 끝이다.
            s["result"] = f["result"]
            if s["ended"] is None and s["started"] is not None:
                s["ended"] = t
        else:
            s["result"] = lv["result"] if lv is not None else "run"
    out.verdict_offset = final.verdict_offset
    out.finish(ok, t, timed_out)
    return out


# ── 첫 실패 줄(D8) ─────────────────────────────────────────────────────────────
# 갈래마다 먼저 볼 줄 꼴 — 가장 구체적인 원문 실패 줄(pytest `FAILED`/`ERROR <경로>`, gradle 진 테스트 줄)이 먼저,
# 요약 줄(`[claude-test] <레인> : 실패 · …`, `BUILD FAILED`)은 그 줄이 없을 때만. 꼴 순서가 줄 순서보다 앞선다(요약 줄이
# 로그 첫 줄이어도 FAILED 줄을 낸다). 첫 맞는 줄 한 줄을 ANSI 를 지워 원문 그대로 낸다.
_PYTEST_FAIL = re.compile(r"^((?:FAILED|ERROR) [\w./-]+\.py\b.*)$")
_FAIL_PATTERNS = {
    "claude": (re.compile(_CLAUDE_HEAD + r"\S+ 진 테스트 · (.+)$"),
               _PYTEST_FAIL,
               re.compile(r"^(" + _CLAUDE_HEAD[1:] + r"(?:\S+ : 실패|(?:" + "|".join(_SKIP_IS_FAIL)
                          + r") : 건너뜀) · .+)$")),
    "edge": (re.compile(r"^(?!> Task )(?!BUILD )(.*\S.*\sFAILED)\s*$"),
             re.compile(r"^(> Task \S+ FAILED)\s*$"),
             re.compile(r"^(FAILURE: .+)$"),
             re.compile(r"^(BUILD FAILED.*)$")),
}
_FAIL_PATTERNS["claude-home"] = _FAIL_PATTERNS["claude-quick"] = _FAIL_PATTERNS["claude"]
_FAIL_PATTERNS[""] = _FAIL_PATTERNS["edge"] + _FAIL_PATTERNS["claude"]
FAIL_LINE_MAX = 300


def first_fail_line(profile, text):
    """게이트 로그에서 실패를 말하는 첫 줄(한 줄, ANSI 지움) — 없으면 빈 글."""
    lines = [strip_ansi(ln).rstrip() for ln in (text or "").splitlines()]
    for pat in _FAIL_PATTERNS.get(profile, _FAIL_PATTERNS[""]):
        for ln in lines:
            m = pat.match(ln)
            if m:
                return m.group(1).strip()[:FAIL_LINE_MAX]
    return ""
