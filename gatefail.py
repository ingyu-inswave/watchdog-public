"""게이트 로그에서 진 시험 이름을 읽고, 그 시험만 다시 돈다(이슈 #20121).

머지 워커는 빨강을 이 요청 탓, 기준 브랜치 탓, 흔들림으로 가르고(`sort_red`, 이슈 #20837), 이 요청 탓도 못 잰 것도 없으면 빨간 채로
머지한다. 그래서 **덜 읽거나 짐작한 것을 다 읽었다고 하지 않는다** — 못 읽은 이름 하나가 그 요청이 깬 시험이면 깨진 채로 들어간다. 못
읽었다고 하면 게이트를 한 번 더 돌고, 그래도 못 읽으면 실패로 내릴 뿐이다. 줄의 꼴은 `bin/claude-test` 가 찍는 것이다(`_print_pytest_lane`, `run_plugin_hooks`, `--rerun`).

`merge_halts` 의 정규식을 같이 쓰지 않는다. 그쪽은 화면에 보일 원인 이름이라 첫 ` - ` 에서 잘라도 된다.
"""
import re
import subprocess
from collections import Counter
from typing import NamedTuple

_HEAD = r"^\[[\w-]+\] "
_LANE = re.compile(_HEAD + r"(?P<lane>\S+) : (?P<state>실패|건너뜀) · (?P<rest>.*)$", re.M)
_TEST = re.compile(_HEAD + r"(?P<lane>\S+) 진 테스트 · (?P<what>.*)$", re.M)
_RED = re.compile(_HEAD + r"판정 : RED\s*$", re.M)
# nodeid 의 파라미터 앞까지 — 경로와 이름에는 빈칸이 없다
_NODE = re.compile(r"(?:FAILED|ERROR) (?P<node>[^\s\[\]]+?\.py(?:::[^\s\[\]:]+)*)(?P<rest>.*)")
_HOOK = re.compile(r"(?P<name>test_[^/\s()]*\.py)\((?:rc=-?\d+ · .*|타임아웃)\)")
# pytest 마지막 줄의 진 수 — 레인 요약에 이 꼴이 있을 때만 이름 수와 맞춘다(다른 글이 마지막 줄을 차지하기도 한다)
_COUNTS = re.compile(r"rc=1 · (?P<counts>(?:\d+ [a-z]+(?: passed)?(?:, )?)+) in [\d.]+s")
_AGAIN = re.compile(_HEAD + r"다시 · (?P<arg>.*) · (?P<verdict>짐|통과|없음|안 돎)$", re.M)
# 아래 넷은 머리 없이 찍는 저장소(EdgeSquare)의 줄이다(`failed`, #20837). gradle 시험 줄은 줄 처음부터다
_TASK = re.compile(r"> Task (?P<task>:\S+)(?: (?P<state>.+))?$")
_GRADLE = re.compile(r"(?P<name>[^\s>].* > .*) FAILED$")
# 빈칸 뒤 첫 글자가 `×` 인 줄만 — `✓` 줄의 시험 이름에도 `×` 가 든다. 재시도 표와 걸린 시간은 판마다 달라 이름에서 뺀다
_VITEST = re.compile(r"\s+× (?P<name>.+?)(?: \(retry x\d+\))?(?: \d+ms)?(?: \(retry x\d+\))?$")
_FLOOR = re.compile(r"\s+NG\s+(?P<name>\S+): ")
_COLOR = re.compile(r"\x1b\[[0-9;]*m")
UNREAD = ("게이트", "이름을 못 읽음")
WHOLE_LANE = "레인 전체"
_TASK_HEAD = "> Task "


def _nodeid(what):
    """`FAILED <nodeid> - <사유>` → nodeid, 하나로 안 정해지면 None. 파라미터에도 사유에도 ` - ` 와 `]` 가 들 수 있어 이름이
    끝날 수 있는 자리(`]` 뒤가 줄 끝이거나 ` - `)를 다 본다. 둘 이상이면 어느 쪽인지 모른다."""
    m = _NODE.fullmatch(what)
    if m is None:
        return None
    node, rest = m["node"], m["rest"]
    if not rest or rest.startswith(" - "):
        return node
    if not rest.startswith("[") or "::" not in node:
        return None
    ends = [i for i, c in enumerate(rest, 1) if c == "]" and (i == len(rest) or rest.startswith(" - ", i))]
    return node + rest[:ends[0]] if len(ends) == 1 else None


def _name(what):
    m = _HOOK.fullmatch(what)
    return m["name"] if m else _nodeid(what)


def _lane_explained(rest, got):
    """진 레인 하나의 요약 `rest` 를 읽은 진 줄들 `got`(글 그대로)이 다 설명하나. pytest 는 rc=1 일 때만 다 돌고 진 것이다 — 2~4 는
    중단이라 나머지가 안 돌았다. 이름 수가 요약보다 적으면 빠진 것이 있다(unittest `subTest` 의 실패는 `FAILED` 줄이 없다)."""
    if not got:
        return False
    if all(_HOOK.fullmatch(w) for w in got):
        return True
    if not rest.startswith("rc=1 · "):
        return False
    m = _COUNTS.match(rest)
    return m is None or len(got) == sum(int(n) for n in re.findall(r"(\d+) (?:failed|errors?)\b", m["counts"]))


def parse(text):
    """게이트 로그 → `([(레인, 이름)…], 다 읽었나)`. 이름은 겹치지 않게 처음 본 차례다.

    다 읽은 것은 판정 줄까지 찍힌 빨강이고, 진 레인마다 진 시험의 이름이 빠짐없이 하나로 읽힌 것이다. 발행 게이트(`pubgate`)가
    졌거나 건너뛰었으면 시험으로 다시 잴 수 없어 다 읽은 것이 아니다."""
    text = text or ""
    names, got, whole = [], {}, bool(_RED.search(text))
    for m in _TEST.finditer(text):
        what = m["what"].rstrip()
        name = _name(what)
        got.setdefault(m["lane"], []).append(what)
        if name is None:
            whole = False
        else:
            names.append((m["lane"], name))
    failed = set()
    for m in _LANE.finditer(text):
        if m["lane"] == "pubgate":
            whole = False
        elif m["state"] == "실패":
            failed.add(m["lane"])
            whole = whole and _lane_explained(m["rest"], got.get(m["lane"]))
    return list(dict.fromkeys(names)), whole and bool(names) and failed == set(got)


def failed(text):
    """게이트 로그 → `[(레인, 이름)…]`, 처음 본 차례이고 겹치지 않는다. 하나도 못 읽으면 `[UNREAD]` 다. 두 판의 진 시험을 견주는
    이름이고(#20837), 다 읽었다는 뜻은 아니다 — 그것은 `parse` 가 답한다.

    이름 없이 진 레인(`레인 전체`)과 gradle 태스크(`> Task …`)도 한 건이다. 빠뜨리면 다른 곳의 시험 이름이 그 빨강을 가린다.
    vitest 끝 요약의 ` FAIL  ` 줄은 `×` 줄과 같은 실패라 읽지 않는다."""
    got, named, task = [], set(), None  # got: (레인, 이름, named 에 있으면 빼는 열쇠)
    for line in _COLOR.sub("", text or "").replace("\r", "\n").split("\n"):
        if m := _TEST.match(line):
            if name := _name(m["what"].rstrip()):
                got.append((m["lane"], name, None))
                named.add(("lane", m["lane"]))
        elif m := _LANE.match(line):
            if m["state"] == "실패":
                got.append((m["lane"], WHOLE_LANE, ("lane", m["lane"])))
        elif m := _TASK.match(line):
            task = m["task"]
            if m["state"] == "FAILED":
                got.append(("gradle", _TASK_HEAD + task, ("task", task)))
        elif m := _GRADLE.match(line):
            got.append(("gradle", m["name"], None))
            named.add(("task", task))
        elif m := _VITEST.match(line):
            got.append(("vitest", m["name"], None))
            named.add(("task", task))
        elif m := _FLOOR.match(line):
            got.append(("node 하한", m["name"], None))
    return list(dict.fromkeys((lane, name) for lane, name, unless in got if unless not in named)) or [UNREAD]


def is_test(name):
    """`failed` 가 준 이름이 시험 하나의 이름인가. 레인이나 태스크가 통째로 진 것과 못 읽은 것은 두 판에 함께 들어도 같은 시험이 두 번
    졌다는 증거가 아니고, 그것을 고치라는 이슈도 맡을 사람이 없다(#20837)."""
    return name not in (WHOLE_LANE, UNREAD[1]) and not name.startswith(_TASK_HEAD)


# 이름 없이 끝난 레인 가운데 잰 것이 없는 것 — 시한, 신호로 죽은 pytest(`rc=-9`), 게이트 자신의 예외(디스크가 찬 것 등)
# 시한 꼴 뒤에는 끊길 때 돌던 시험 기록이 ` · ` 로 붙을 수 있다(claude-test `timeline_note`, 이슈 #20218)
_DIED = re.compile(r"rc=-\d+ · |레인 예외: |.*타임아웃\(\d+초\)(?: · .*)?$")
_TIMED_OUT = re.compile(r"pytest 타임아웃\(\d+초\) · (?P<note>.+)")


def timed_out(text):
    """시한에 끊긴 레인마다 끊길 때의 시험 기록 → `[(레인, 기록)…]`(로그 차례). 기록은 claude-test 가 레인 요약 끝에 붙인
    `돌던 시험 …`·`오래 걸린 시험 …` 이다. 기록 없이 끊긴 레인(옛 게이트, 기록을 못 남긴 판)은 내지 않는다."""
    return [(m["lane"], t["note"].rstrip()) for m in _LANE.finditer(text or "")
            if m["state"] == "실패" and (t := _TIMED_OUT.fullmatch(m["rest"].rstrip()))]


def unnamed(text):
    """이름으로 다시 잴 수 없는 실패가 든 레인 → `{레인: 요약}`. 발행 게이트, 중단된 pytest, 하위 시험(`SUBFAILED`)처럼 이름 없이 되풀이되는
    빨강이다. 기계 사정으로 끝난 레인(`_DIED`)은 잰 것이 없어 빼고, 잘린 목록(`… 외 N건`)은 읽은 이름들이 그 레인을 대신한다."""
    got = {}
    for m in _TEST.finditer(text):
        got.setdefault(m["lane"], []).append(m["what"].rstrip())
    return {m["lane"]: m["rest"].rstrip() for m in _LANE.finditer(text) if m["state"] == "실패" and (
        any(_name(w) is None and not w.startswith("… 외 ") for w in got[m["lane"]]) if m["lane"] in got
        else not _DIED.match(m["rest"].rstrip()))}


def ran_all(text, marks):
    """선언한 마크의 레인이 다 돌았나 — 빠진 마크가 모두 진 레인(과 그 탓인 판정)의 것인가. 앞 시험이 져서 멈춘 게이트와 건너뛴
    레인은 거짓이다. 그 레인의 시험은 아무도 안 쟀다."""
    failed = {m["lane"] for m in _LANE.finditer(text) if m["state"] == "실패"} | {"판정"}
    return all(mark in text or mark.rpartition(" : ")[0] in failed for mark in marks)


# 진 시험이 이 수까지면, 하나씩 다시 돌아 모두 통과한 판을 초록으로 본다(이슈 #20723, 결정 20723.2). 게이트 자신의 상한은 3건
# (`bin/claude-test` `RERUN_MAX`)인데, 시험이 4.6만 건이 되자 느린 PC 에서는 판마다 다른 시험이 5~9건씩 흔들려 발행이 계속 밀렸다. 발행 도구가
# 내보내기 전에 전체 시험을 따로 한 번 더 돌고 그 상한은 3건 그대로다. 더 많이 졌으면 한꺼번에 돌 때만 나는 고장일 수 있어 「못 쟀다」다.
# main 전체 시험(`maincheck`)과 머지 요청의 게이트가 같은 값을 쓴다(이슈 #20837)
SHAKY_MAX = 10
# 이 요청 탓인지 머지 커밋에서 한 번 더 재는 후보 수. 하나만 두 번 져도 요청의 판정은 선다(이슈 #20837)
CONFIRM_MAX = 10
WHY_MAX = 300
# `bin/claude-test --rerun` 이 읽는 표지. `ERROR tests/test_x.py`(import 에서 진 파일)의 이름을 다시 재는 것이라 그 파일이 모이나만
# 묻는다. 이 표지가 없으면 파일 이름은 안의 시험을 모두 도는 부름이고, 거기서 늘 지던 시험 하나가 import 를 base 탓으로 만든다(이슈 #20728)
COLLECT_ENV = "WATCHDOG_RERUN_COLLECT"
# 그 표지를 건 `--rerun` 이 안 졌지만 돌지도 않은 것(모이기만 한 파일, 건너뛴 시험)에 하는 말. 진 자리에서는 통과한 증거가 아니다 — `tests/` 와
# 이름이 같은 플러그인 시험 파일은 함께 모을 때만 져서, 이것을 통과로 읽으면 안의 시험이 한 번도 안 돈 채 머지된다(이슈 #20837)
IDLE = "안 돎"

# `--rerun` 이 「못 잼」 줄에 적는 까닭 하나 — 남이 쥔 자리(가상 PC 한 벌)의 차례가 안 와 시험이 아예 안 돌았다. `tests/vpc` 의 같은 이름과 같은 글이다.
# 시한을 넘긴 것(`시한 300초를 넘겼다`)과 가른다: 그쪽은 멎은 시험일 수 있다(이슈 #20735)
NOT_RUN = "시한 안에 차례가 안 와 못 쟀다"


def _last_line(text):
    """마지막 비지 않은 줄 — 길면 앞을 자른다. `--rerun` 의 stderr 줄은 이름 뒤에 까닭이 온다."""
    text = text.decode("utf-8", "replace") if isinstance(text, bytes) else text or ""
    line = next((" ".join(ln.split()) for ln in reversed(text.splitlines()) if ln.strip()), "")
    return line if len(line) <= WHY_MAX else "…" + line[1 - WHY_MAX:]


def _why(what, err=""):
    return " · ".join(x for x in (what, _last_line(err)) if x)


def _call(argv, cwd, names, *, env, timeout, run):
    """`argv` 뒤에 `<레인>=<이름>` 들을 붙여 한 번 부른다 → `({부른 글: (레인, 이름)}, 끝난 프로세스 | None, 못 부른 까닭)`."""
    want = {f"{lane}={name}": (lane, name) for lane, name in names}
    if not want:
        return want, None, "다시 돌 이름이 없다"
    try:
        return want, run([*argv, *want], cwd=cwd, env={**env, COLLECT_ENV: "1"}, timeout=timeout), ""
    except subprocess.TimeoutExpired as e:
        return want, None, _why(f"시한 {timeout}초를 넘겼다", e.stderr)
    except OSError as e:
        return want, None, _why(f"명령을 못 돌렸다({e.__class__.__name__})", str(e))


def _said(p):
    return [(m["arg"], m["verdict"]) for m in _AGAIN.finditer(p.stdout or "")]


_MISMATCH = "판정 줄이 부른 이름과 안 맞는다"


def rerun(argv, cwd, names, *, env, timeout, run, why=None):
    """`argv` 뒤에 `<레인>=<이름>` 들을 붙여 한 번 부르고 `{(레인, 이름): "짐"|"통과"|"없음"|"안 돎"}` 을 준다. 이름 하나라도 못 쟀으면
    None 이다: 종료코드가 0 이 아님, 시한, 명령 없음, 줄이 빠지거나 겹치거나 안 부른 이름의 줄. `run` 은
    `merge_worker._run_gate_cmd` 와 같은 꼴이다. `why` 에 목록을 주면 못 쟀을 때 까닭 한 줄(있으면 stderr 마지막 줄까지)을 넣는다.
    파일 이름은 그 파일이 모이나로만 잰다(`COLLECT_ENV`)."""
    def blind(line):
        if why is not None:
            why.append(line)

    want, p, failed = _call(argv, cwd, names, env=env, timeout=timeout, run=run)
    if p is None:
        return blind(failed)
    if p.returncode != 0:
        return blind(_why(f"종료코드 {p.returncode}", p.stderr))
    said = _said(p)
    if Counter(arg for arg, _v in said) != Counter(list(want)):
        return blind(_why(_MISMATCH, p.stderr))
    return {want[arg]: v for arg, v in said}


def measure(argv, cwd, names, *, env, timeout, run):
    """`rerun` 과 같은 명령을 부르고 잰 것만 준다 → `({(레인, 이름): "짐"|"통과"|"없음"|"안 돎"}, 못 잰 까닭 한 줄)`. 다 쟀으면 까닭은 빈 글이다.
    못 재는 시험 하나가 잰 나머지를 가리지 않게 종료코드 2(`--rerun` 의 「하나라도 못 쟀다」)의 줄도 읽는다(이슈 #20837). 안 부른 이름이나
    겹친 줄이 섞인 판, 종료코드 0 인데 줄이 빠진 판은 통째로 안 믿는다."""
    want, p, failed = _call(argv, cwd, names, env=env, timeout=timeout, run=run)
    if p is None:
        return {}, failed
    if p.returncode not in (0, 2):
        return {}, _why(f"종료코드 {p.returncode}", p.stderr)
    said = _said(p)
    args = Counter(arg for arg, _v in said)
    if args - Counter(list(want)) or (p.returncode == 0 and len(args) != len(want)):
        return {}, _MISMATCH
    return {want[arg]: v for arg, v in said}, "" if p.returncode == 0 else _last_line(p.stderr) or "종료코드 2"


class Sorted(NamedTuple):
    """진 시험을 판정 표(이슈 #20837)대로 가른 것."""
    mine: dict      # {(레인, 이름): "통과"|"없음"|"안 돎"}  이 요청 탓 — 값은 기준에서 어땠나
    theirs: list    # [(레인, 이름)]  기준 탓
    shaky: list     # [(레인, 이름)]  흔들림
    blind: list     # [(레인, 이름)]  못 잼
    why: str        # 못 잰 까닭(여럿이면 처음 것), 없으면 ""


def sort_red(names, at_merge, at_base):
    """진 시험을 판정 표대로 가른다 → `Sorted`. `at_merge(names)`·`at_base(names)` 는 `measure` 의 꼴을 주는 함수다. 빈 목록으로는 부르지
    않는다. 이 요청 탓은 머지 커밋에서 두 번 지고 기준에서는 안 진 시험이다 — 한 번 진 것만으로는 흔들림과 못 가른다(이슈 #20837).
    「안 돎」은 기준에서는 안 졌다는 증거지만 머지 커밋에서는 통과한 증거가 아니라 못 잰 것이다."""
    whys = []

    def ask(at, who):
        if not who:
            return {}
        got, why = at(who)
        if why:
            whys.append(why)
        return got

    first = ask(at_merge, list(names))
    red = [n for n in names if first.get(n) == "짐"]
    base = ask(at_base, red)
    second = ask(at_merge, [n for n in red if base.get(n) in ("통과", "없음", IDLE)][:CONFIRM_MAX])
    mine, theirs, shaky, blind = {}, [], [], []
    for n in names:
        if first.get(n) == "통과" or second.get(n) == "통과":
            shaky.append(n)
        elif base.get(n) == "짐":
            theirs.append(n)
        elif second.get(n) == "짐":
            mine[n] = base[n]
        else:
            blind.append(n)
    if not whys and any(IDLE in (first.get(n), second.get(n)) for n in blind):
        whys.append("다시 불러도 모이기만 하거나 건너뛰어 시험이 안 돌았다")
    return Sorted(mine, theirs, shaky, blind, whys[0] if whys else "")
