"""systemd 없는 자리의 주기 일(이슈 #20097) — 콘솔 안 스레드가 타이머 유닛을 대신 돌린다.

`bin/install --no-systemd` 자리(컨테이너, systemd 를 끈 WSL)에는 사용자 매니저가 없어 `systemd/*.timer.in`
(배치·머지 재시도·감시 점검·이슈 알림·대화 색인·상태 백업)과 켠 플러그인의 타이머가 하나도 안 돈다. 그 자리에서도
사람이 띄우는 상주 프로세스는 콘솔 하나라(결정 20097.1), 콘솔이 뜰 때 `claude_run.systemd_user_ok()` 가 거짓이면
이 모듈의 스레드 `timerless` 를 띄운다. 있는 자리에서는 아무것도 안 한다 — 두 길이 같은 일을 겹쳐 돌리지 않는다.

**일정과 명령의 정본은 유닛 템플릿 하나다.** 여기서 따로 목록을 들지 않고 `units.render()`(핵심과 켠 플러그인,
`bin/units` 와 같은 렌더)의 `.timer` 와 짝 `.service` 를 읽는다. 타이머를 더하면 이 자리도 저절로 따른다.

읽는 것(그 밖의 꼴은 그 잡만 건너뛰고 로그에 까닭을 한 줄 남긴다 — 조용히 엉뚱한 시각에 돌지 않게):
- `.timer`: `OnCalendar=`(요일 목록·범위, 날짜는 `*-*-*` 만, `시:분[:초]` 의 `*`·값·`a/b`·`a,b`·`a..b`,
  `minutely`·`hourly`·`daily`·`weekly`), `OnBootSec=`·`OnUnitActiveSec=`(초·`s`·`min`·`h`), `Unit=`.
  부팅 대신 콘솔 기동이 기준이다(`OnBootSec`). `Persistent=` 의 따라잡기는 하지 않는다 — 콘솔이 꺼진 동안 놓친
  회차는 버린다(결정 20097.1 의 밖).
- `.service`: `ExecStart=`(여럿이면 차례로, `-` 접두는 실패를 넘긴다), `WorkingDirectory=`(없으면 홈 — 사용자
  매니저와 같다), `Environment=`, `EnvironmentFile=`(`-` 접두는 없어도 된다). 지정자는 `%h`(홈)와 `%%`(글자 `%`)만 편다.
  `TimeoutStartSec=`·`RuntimeMaxSec=`·`Nice=` 같은 상한과 우선순위는 대신하지 않는다(결정 20097.1 의 밖).

**앞 회차가 아직 돌면 건너뛴다** — systemd 도 도는 oneshot 을 다시 띄우지 않는다. 자식은 `start_new_session` 으로
콘솔의 세션에서 떼어 띄우고(콘솔 종료 신호가 안 닿는다 — `merge_queue._spawn_detached` 와 같은 처방), 출력은
`LOG_PATH` 에 이어 쓴다(`LOG_MAX` 를 넘으면 `.1` 로 한 번 돌린다). 끄려면 `WATCHDOG_TIMERLESS=0`.

**판별이 `$XDG_RUNTIME_DIR` 하나에 달렸다**(`systemd_user_ok` 는 그 아래 매니저 소켓을 본다). systemd 가 있는 머신에서도
XDG 를 떼어 띄운 사본 콘솔은 「없는 자리」로 보인다 — 그런데 렌더한 명령은 사본이 아니라 진짜 배포 자리의
`batch.py`·`merge_worker.py` 다. 그래서 둘을 더 막는다: 트래커 DB 를 기본 자리 밖으로 돌린 프로세스(사본 콘솔·시험)는
띄우지 않고, 기계 전체 잠금 `LOCK_PATH` 를 쥔 콘솔 하나만 돌린다(콘솔을 둘 띄워도 두 벌로 돌지 않는다).

순수 층(`parse_*`·`next_calendar`·`jobs`)은 입력만 보고 답한다 — 시험이 여기를 잰다. 실행 층은 `Runner`."""
import datetime
import fcntl
import os
import re
import shlex
import subprocess
import sys
import threading
import time
import traceback
import wdhome

LOG_PATH = wdhome.path("timerless.log")
LOG_MAX = 5 * 1024 * 1024    # 넘으면 `.1` 로 한 번 돌린다 — journald 자리의 크기 상한 대신
LOCK_PATH = wdhome.path("timerless.lock")
LIVE_DB = wdhome.path("tracker.db")
TICK_SEC = 20          # 깨어 재는 간격 — 분 단위 일정에 넉넉하다
_DAYS = ("mon", "tue", "wed", "thu", "fri", "sat", "sun")
_SHORT = {"minutely": "*-*-* *:*:00", "hourly": "*-*-* *:00:00", "daily": "*-*-* 00:00:00",
          "weekly": "Mon *-*-* 00:00:00"}


class Unsupported(ValueError):
    """이 모듈이 읽지 못하는 유닛 꼴 — 그 잡만 건너뛴다."""


def _field(text, lo, hi):
    """시·분·초 칸 하나 → 허용 값 frozenset. `*`, `n`, `a/b`(a 부터 b 간격), `a..b`, 쉼표 목록."""
    out = set()
    for part in text.split(","):
        if part == "*":
            out.update(range(lo, hi + 1))
        elif "/" in part:
            start, step = part.split("/", 1)
            start = lo if start == "*" else int(start)
            step = int(step)
            if step <= 0:
                raise Unsupported(f"간격이 0 이하다 — {text}")
            out.update(range(start, hi + 1, step))
        elif ".." in part:
            a, b = part.split("..", 1)
            out.update(range(int(a), int(b) + 1))
        else:
            out.add(int(part))
    if not out or min(out) < lo or max(out) > hi:
        raise Unsupported(f"범위 밖 값 — {text}")
    return frozenset(out)


def _weekdays(text):
    out = set()
    for part in text.lower().split(","):
        if ".." in part:
            a, b = (_DAYS.index(x[:3]) for x in part.split("..", 1))
            out.update(range(a, b + 1))
        else:
            out.add(_DAYS.index(part[:3]))
    if not out:
        raise Unsupported(f"요일 범위가 비었다 — {text}")
    return frozenset(out)


def parse_calendar(spec):
    """`OnCalendar=` 값 → (요일, 시, 분, 초) frozenset 넷. 못 읽으면 `Unsupported`."""
    s = _SHORT.get(spec.strip().lower(), spec.strip())
    words = s.split()
    days = frozenset(range(7))
    try:
        if words and words[0][:3].lower() in _DAYS:
            days = _weekdays(words.pop(0))
        if len(words) == 2:
            if words[0] != "*-*-*":
                raise Unsupported(f"날짜는 *-*-* 만 읽는다 — {spec}")
            words.pop(0)
        if len(words) != 1:
            raise Unsupported(f"꼴을 못 읽었다 — {spec}")
        hms = words[0].split(":")
        if len(hms) not in (2, 3):
            raise Unsupported(f"시각을 못 읽었다 — {spec}")
        hh = _field(hms[0], 0, 23)
        mm = _field(hms[1], 0, 59)
        ss = _field(hms[2], 0, 59) if len(hms) == 3 else frozenset({0})
    except (ValueError, IndexError) as e:
        if isinstance(e, Unsupported):
            raise
        raise Unsupported(f"꼴을 못 읽었다 — {spec}") from None
    if ss != frozenset({0}):
        raise Unsupported(f"초는 0 만 읽는다 — {spec}")
    return days, hh, mm, ss


def next_calendar(cal, after):
    """`after`(naive 지역 시각) 뒤 첫 발화 시각. 분 단위로 8일까지 훑는다(주 단위 일정이 상한)."""
    t = after.replace(second=0, microsecond=0) + datetime.timedelta(minutes=1)
    days, hh, mm, _ss = cal
    for _ in range(8 * 24 * 60):
        if t.weekday() in days and t.hour in hh and t.minute in mm:
            return t
        t += datetime.timedelta(minutes=1)
    raise Unsupported("8일 안에 발화 시각이 없다")


def parse_span(text):
    """`3min`·`5min`·`30s`·`1h`·`90` → 초."""
    t = text.strip().replace(" ", "")
    for suf, mul in (("min", 60), ("h", 3600), ("s", 1)):
        if t.endswith(suf) and t[:-len(suf)].isdigit():
            return int(t[:-len(suf)]) * mul
    if t.isdigit():
        return int(t)
    raise Unsupported(f"시간 길이를 못 읽었다 — {text}")


def _entries(text):
    """유닛 글 → [(키, 값)] — 주석·절 머리·빈 줄은 뺀다."""
    out = []
    for line in text.splitlines():
        line = line.strip()
        if not line or line[0] in "#;[" or "=" not in line:
            continue
        k, v = line.split("=", 1)
        out.append((k.strip(), v.strip()))
    return out


def _spec(value, home):
    """지정자 펴기 — `%h` 는 홈, `%%` 는 `%` 글자(systemd 와 같다). 그 밖은 `Unsupported`."""
    def one(m):
        if m.group(1) == "h":
            return home
        if m.group(1) == "%":
            return "%"
        raise Unsupported(f"%h·%% 밖 지정자 — {value}")
    return re.sub(r"%(.?)", one, value)


def parse_timer(text):
    """`.timer` 글 → {"calendar": [원문…], "boot": 초|None, "every": 초|None, "unit": 이름|None}."""
    out = {"calendar": [], "boot": None, "every": None, "unit": None}
    for k, v in _entries(text):
        if k == "OnCalendar":
            out["calendar"].append(v)
        elif k == "OnBootSec":
            out["boot"] = parse_span(v)
        elif k == "OnUnitActiveSec":
            out["every"] = parse_span(v)
        elif k == "Unit":
            out["unit"] = v
        elif k.startswith("On"):
            raise Unsupported(f"읽지 않는 일정 키 — {k}")
    if not out["calendar"] and out["every"] is None:
        raise Unsupported("일정이 없다")
    return out


def _env_file(path):
    env = {}
    with open(path, encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line or line[0] in "#;" or "=" not in line:
                continue
            k, v = line.split("=", 1)
            v = v.strip()
            if len(v) >= 2 and v[0] == v[-1] and v[0] in "'\"":
                v = v[1:-1]
            env[k.strip()] = v
    return env


def parse_service(text, home):
    """`.service` 글 → {"cmds": [(argv, 실패 넘김)], "cwd": 경로, "env": {..}, "env_files": [(경로, 없어도 됨)]}."""
    out = {"cmds": [], "cwd": home, "env": {}, "env_files": []}
    for k, v in _entries(text):
        if k == "ExecStart":
            ignore = v.startswith("-")
            v = v.lstrip("-")
            if v[:1] in "@+!:":
                raise Unsupported(f"읽지 않는 ExecStart 접두 — {v[:1]}")
            if "$" in v:
                raise Unsupported(f"ExecStart 안 변수 펴기는 읽지 않는다 — {v}")
            out["cmds"].append(([_spec(a, home) for a in shlex.split(v)], ignore))
        elif k == "WorkingDirectory":
            out["cwd"] = _spec(v.lstrip("-"), home)
        elif k == "Environment":
            for pair in shlex.split(v):
                if "=" in pair:
                    a, b = pair.split("=", 1)
                    out["env"][a] = _spec(b, home)
        elif k == "EnvironmentFile":
            out["env_files"].append((_spec(v.lstrip("-"), home), v.startswith("-")))
        elif k.startswith(("ExecStartPre", "ExecStartPost", "ExecCondition", "ExecStop", "Condition", "Assert")) \
                or k in ("User", "Group"):
            raise Unsupported(f"읽지 않는 서비스 키 — {k}")
    if not out["cmds"]:
        raise Unsupported("ExecStart 가 없다")
    return out


def jobs(rendered, home=None):
    """`units.render()` 결과 → (잡 목록, 건너뛴 [(타이머 이름, 까닭)]). 잡은 {"name", "owner", "timer", "service"}."""
    home = home or os.path.expanduser("~")
    found, skipped = [], []
    for name, (owner, text) in sorted(rendered.items()):
        if not name.endswith(".timer"):
            continue
        try:
            timer = parse_timer(text)
            svc_name = timer["unit"] or name[:-len(".timer")] + ".service"
            if svc_name not in rendered:
                raise Unsupported(f"짝 유닛이 없다 — {svc_name}")
            service = parse_service(rendered[svc_name][1], home)
            cals = [parse_calendar(c) for c in timer["calendar"]]
        except (Unsupported, ValueError) as e:
            skipped.append((name, str(e)))
            continue
        found.append({"name": name, "owner": owner, "timer": timer, "cals": cals, "service": service})
    return found, skipped


def child_env(service, base=None):
    """자식 환경 — 콘솔 환경 위에 Environment, 그 위에 EnvironmentFile(systemd.exec(5): 파일 값이 Environment= 를 덮는다)."""
    env = dict(os.environ if base is None else base)
    env.update(service["env"])
    for path, optional in service["env_files"]:
        try:
            env.update(_env_file(path))
        except OSError:
            if not optional:
                raise
    return env


def _log(line):
    try:
        os.makedirs(os.path.dirname(LOG_PATH), exist_ok=True)
        if os.path.exists(LOG_PATH) and os.path.getsize(LOG_PATH) > LOG_MAX:
            os.replace(LOG_PATH, LOG_PATH + ".1")
        with open(LOG_PATH, "a", encoding="utf-8") as f:
            f.write(f"{datetime.datetime.now().isoformat(timespec='seconds')} {line}\n")
    except OSError:
        pass


def run_service(name, service, popen=subprocess.Popen):
    """서비스 한 회차 — ExecStart 를 차례로 돌리고 기다린다. `-` 없는 줄이 실패하면 거기서 멈춘다. 마지막 rc."""
    rc = 0
    try:
        env = child_env(service)
    except OSError as e:
        _log(f"{name}: 환경 파일을 못 읽었다 — {e}")
        return 1
    for argv, ignore in service["cmds"]:
        try:
            with open(LOG_PATH, "ab") as log:
                p = popen(argv, cwd=service["cwd"], env=env, stdin=subprocess.DEVNULL, stdout=log,
                          stderr=subprocess.STDOUT, start_new_session=True)
                rc = p.wait()
        except OSError as e:
            _log(f"{name}: 띄우기 실패 — {argv[0]}: {e}")
            rc = 127
        if rc != 0 and not ignore:
            break
    return rc


class Runner:
    """잡마다 다음 발화 시각을 들고 `TICK_SEC` 마다 잰다. 도는 회차는 잡 이름 → 스레드."""

    def __init__(self, found, now=None, mono=None, start=None):
        self.now = now or datetime.datetime.now
        self.mono = mono or time.monotonic
        self.start = start or self._start
        self.running = {}
        self.due = {}
        self.skipped = []
        self.found = []
        t0, m0 = self.now(), self.mono()
        for job in found:
            try:
                self.due[job["name"]] = self._first(job, t0, m0)
            except Unsupported as e:        # 발화 시각이 없는 일정 — 그 잡만 건너뛴다
                self.skipped.append((job["name"], str(e)))
                continue
            self.found.append(job)

    @staticmethod
    def _first(job, t0, m0):
        tm = job["timer"]
        cal = min(next_calendar(c, t0) for c in job["cals"]) if job["cals"] else None
        first = tm["boot"] if tm["boot"] is not None else tm["every"]
        return {"cal": cal, "mono": None if first is None else m0 + first}

    def _start(self, job):
        def body():
            _log(f"{job['name']}: 시작")
            rc = run_service(job["name"], job["service"])
            _log(f"{job['name']}: 끝 rc={rc}")
        th = threading.Thread(target=body, name=f"timerless-{job['name']}", daemon=True)
        th.start()
        return th

    def tick(self):
        """한 번 잰다 — 때가 된 잡을 띄우거나(앞 회차가 돌면 건너뛰고) 다음 시각을 민다. 띄운 잡 이름 목록."""
        t, m = self.now(), self.mono()
        fired = []
        for job in self.found:
            d = self.due[job["name"]]
            hit = (d["cal"] is not None and t >= d["cal"]) or (d["mono"] is not None and m >= d["mono"])
            if not hit:
                continue
            if d["cal"] is not None and t >= d["cal"]:
                d["cal"] = min(next_calendar(c, t) for c in job["cals"])
            if d["mono"] is not None and m >= d["mono"]:
                every = job["timer"]["every"]
                d["mono"] = m + every if every is not None else None
            th = self.running.get(job["name"])
            if th is not None and th.is_alive():
                _log(f"{job['name']}: 앞 회차가 아직 돈다 — 이번은 건너뛴다")
                continue
            self.running[job["name"]] = self.start(job)
            fired.append(job["name"])
        return fired


def enabled(systemd_ok=None, env=None):
    """이 자리에서 스레드를 띄우나 — 사용자 매니저가 없고, `WATCHDOG_TIMERLESS` 가 0 이 아니고, 트래커 DB 가 기본
    자리(`LIVE_DB`)일 때만. 마지막 조건이 사본 콘솔과 시험을 거른다 — 그들은 DB 를 제 자리로 돌린다(머리말)."""
    env = os.environ if env is None else env
    if env.get("WATCHDOG_TIMERLESS", "") == "0":
        return False
    db = env.get("WATCHDOG_TRACKER_DB")
    if db and os.path.abspath(os.path.expanduser(db)) != LIVE_DB:
        return False
    if systemd_ok is None:
        import claude_run
        systemd_ok = claude_run.systemd_user_ok()
    return not systemd_ok


def start_thread():
    """콘솔 기동 때 부른다(`console._timerless`). 띄우지 않으면 None."""
    try:
        return _start_thread()
    except Exception:                                   # noqa: BLE001 — 선택 기능의 실패로 콘솔이 못 뜨지 않게
        _log("주기 일을 띄우지 못했다\n" + traceback.format_exc())
        return None


_HELD = []      # 쥔 잠금 파일 — 콘솔이 사는 동안 연 채로 둔다


def _start_thread():
    if not enabled():
        return None
    os.makedirs(os.path.dirname(LOCK_PATH), exist_ok=True)
    held = open(LOCK_PATH, "a")
    try:
        fcntl.flock(held, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        held.close()
        _log(f"다른 콘솔이 주기 일을 돌린다(잠금 {LOCK_PATH}) — 이 콘솔은 돌리지 않는다")
        return None
    _HELD.append(held)
    import units
    found, skipped = jobs(units.render())
    runner = Runner(found)
    for name, why in skipped + runner.skipped:
        _log(f"{name}: 건너뜀 — {why}")
    _log(f"systemd 사용자 인스턴스가 없다 — 주기 일 {len(runner.found)}개를 콘솔이 돌린다: "
         + ", ".join(j["name"] for j in runner.found))

    def loop():
        while True:
            try:
                runner.tick()
            except Exception:                           # noqa: BLE001
                _log("tick 실패\n" + traceback.format_exc())
            time.sleep(TICK_SEC)

    th = threading.Thread(target=loop, name="timerless", daemon=True)
    th.start()
    return th


if __name__ == "__main__":
    # `python3 timerless.py plan` — 이 자리에서 무엇을 언제 돌릴지 찍는다(읽기만).
    import units
    found, skipped = jobs(units.render())
    print("systemd 사용자 인스턴스 없음 — 콘솔이 돌린다" if enabled() else
          "콘솔은 돌리지 않는다 — systemd 사용자 인스턴스가 있거나, WATCHDOG_TIMERLESS=0 이거나, 트래커 DB 가 기본 자리 밖(사본)이다")
    r = Runner(found)
    skipped += r.skipped
    for job in r.found:
        d = r.due[job["name"]]
        when = d["cal"].strftime("%m-%d %H:%M") if d["cal"] else f"기동 {int(d['mono'] - r.mono())}초 뒤"
        cmds = " ; ".join(" ".join(a) for a, _ in job["service"]["cmds"])
        print(f"{job['name']}\t다음 {when}\t{cmds}")
    for name, why in skipped:
        print(f"{name}\t건너뜀 — {why}")
    sys.exit(0)
