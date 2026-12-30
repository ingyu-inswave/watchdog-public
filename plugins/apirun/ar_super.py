"""감독(이슈 #20637, 계획 `plans/2026-12-23-apirun-20637-p2.md`) — 세션 하나에 하나 서는 상자 밖의 프로세스.

    ar_super.py <sid>       표준입력으로 {"prompt": 첫 글, "resume": 참/거짓} 을 받는다

중계(`ar_relay`), bwrap 자식(`ar_box`), 기록 옮기기(`ar_record`), 권한 묻기, 쉼 끄기를 함께 맡는다. 계약의 `pid` 가 이것이고
`<id8>.sock` 이 이것의 제어 소켓이다. 띄우는 쪽(`ar_driver`)은 표준출력의 한 줄(`{"ok", "out"}`)을 기다린다. 줄 없이 닫히면 못 뜬 것이다.

스레드 셋이 나눠 돈다. 주 스레드는 상자를 띄우고(상자는 띄운 스레드가 끝나면 함께 죽는다) 메시지를 옮기며, 제어 소켓의 부탁은 부탁마다
스레드 하나가, 브랜치 가져오기와 묵은 상자 치우기는 딴 스레드가 한다. `gate` 는 턴을 여닫는 일(글 넣기, 끊기, 끝내기)을 한 줄로 세우고
`mu` 는 권한 요청 표를 지킨다. 둘 다 쥘 때는 `gate` 가 먼저다.

세션에 실을 글(팀 규칙, 붙은 이슈, 낱말표)은 감독이 지어 `/run/wd` 에 적고 상자 안의 플러그인이 모델 요청마다 읽는다(`brief`). 이슈는
세션이 뜬 뒤에 붙으므로 턴이 끝날 때마다 다시 짓고, 글이 바뀌었을 때만 쓴다. 바뀌면 모델 서버의 앞부분 캐시가 깨진다.

턴이 끝났으면 행을 `idle` 로 적기 전에 마지막 글을 본다(`send_back`, 이슈 #20643). 이슈에 붙은 세션이 사람에게 묻는데 이번 턴에 올린 결정
카드가 없으면, 카드로 올리라는 글(닫힌 이슈면 새 이슈로 남기라는 글)을 넣고 `busy` 를 잇는다. Claude 의 멈춤 훅과 같은 판정이고 사람 글 하나에 한 번이다. 정하기 전에는
기록에 턴의 끝을 쓰지 않아 화면이 끝난 턴을 보지 않는다. DB 를 못 읽거나 글을 못 넣으면 그대로 끝낸다.

감독이 모델에게 하는 말(되돌리는 글, 맥락이 선을 넘었다는 한마디)은 `prompt` 가 아니라 OpenCode 의 `synthetic` 으로 넣는다. 실물 2.6.7 로
재었다: 모델은 사람 글의 자리로 읽고, 쉬는 세션이면 턴을 열고, 목록에는 `type` 이 `synthetic` 인 줄로 서서 사람 글(`user`)과 섞이지 않는다.
그래서 「마지막 사람 글」은 `user` 줄만 보면 된다. `resume: false` 로 넣으면 턴을 열지 않고 도는 턴의 다음 도구 뒤나 다음 턴의 첫머리에
읽힌다. 맥락의 한마디가 이 길이다 — 도는 턴에만 넣고, 그사이 턴이 끝나도 쉬는 세션을 깨우지 않는다.

모델에게 말해 풀리지 않는 둘은 사람에게 넘긴다(`ar_halt`, 이슈 #20731). 한 턴에서 같은 도구를 같은 인자로 `SAME_CALLS` 번 잇달아 부르면 턴을
끊고 묻는다(`look_loop`). 대화를 줄이는 요약이 `SHRINK_FAILS` 번 잇달아 지면 새 세션으로 넘기라고 세션마다 한 번 말한다(`look_shrink`).
요약은 글을 읽기 앞에 지므로 모델에게 한 말은 닿지 않는다. 하위 일꾼의 턴은 보지 않는다.

`side-run` 의 일꾼(세션 파일의 `work`, 이슈 #20731)도 이 감독이 돌린다. 한 턴을 돌고 끝나며 다른 점은 이렇다. 띄운 프로세스가 죽으면(`mind`) 턴이 도는
중이어도 끝난다. 사람에게 묻거나 알리지 않는다: 권한 요청은 스스로 승인하고(막는 것은 상자다), 헛돌아 끊은 까닭은 `verdict` 로 부른 쪽에 준다. 중계는 콘솔을
하나도 안 넘긴다. 끝나면 상자를 바로 치운다(`put_away`). 리뷰 일꾼의 것은 브랜치를 가져오지 않고 버린다.

세션이 상자 안에서 부른 `side-run` 은 이 프로세스가 맡는다(`ar_side`). 그래서 일꾼을 「부른 프로세스」는 이 감독이고, 세션이 어떻게 끝나든 일꾼이 따라
끝난다. 일꾼을 기다리는 동안은 쉬어 내려가지 않는다(`job_holds`).

상자가 멎으면(메모리 상한에 닿은 빌드) 이미 보낸 요청은 나중에 처리된다. 그래서 넣는 글은 남은 시간이 모자라면 시작하지 않고, 시작한 것이
시한을 넘기면 못 넣었다가 아니라 모른다고 답한다(답의 칸 `unsure`). 턴은 OpenCode 가 스스로 시작하기도 하므로(뒤로 보낸 명령이 끝났을 때)
도는 턴이 없다는 말은 서버에 물은 뒤에만 한다.

띄웠다는 답을 들을 쪽이 없으면(띄우던 콘솔이 죽었다) 처음 띄운 세션은 상자와 함께 사라진다. 원장에 없어 아무도 못 찾는 세션이다. 이어 띄운
세션은 원장에 이미 있어 그대로 돈다.

감독이 `kill -9` 로 죽으면 상자도 죽고, 세션 파일의 `pid` 가 남아 행이 끊김으로 읽힌다. 상자의 서버만 죽어도 도는 중이었으면 그렇게 끝낸다.
상자 안의 서버가 준 것은 믿지 않는다. 권한 요청의 글은 사람에게 보일 뿐이고, 상자가 제 요청에 스스로 답해도 상자의 벽은 그대로다.
"""
import contextlib
import fcntl
import json
import os
import secrets
import select
import signal
import socket
import subprocess
import sys
import threading
import time
import traceback

import ar_box
import ar_conf
import ar_day
import ar_halt
import ar_ledger
import ar_oc
import ar_proof
import ar_record
import ar_relay
import ar_rules
import ar_set
import ar_side
import ar_state
import driver

# 쉬는 감독은 설정 `api.idle_min` 이 지나면 스스로 내려간다. 글이 오면 `resume` 이 같은 저장 폴더로 다시 띄운다. 수를 넣으면 설정 대신 그 초다
IDLE_SEC = None
IDLE_READ_SEC = 60              # 쉬는 동안 그 설정을 다시 읽는 간격
# 뒤로 보낸 명령이 돌면 쉼을 다시 세되, 턴이 끝난 지 이만큼이면 그래도 내려간다. 개발 서버처럼 안 끝나는 명령이 상자(메모리 약 300MB)를
# 끝없이 붙들지 않게 한다. 값은 OpenCode 가 명령 하나에 주는 가장 긴 시한(7,200초)과 같다
JOB_MAX_SEC = 7200
JOB_GAP_SEC = 5                 # 명령이 끝난 뒤 OpenCode 가 그 결과로 턴을 열 틈
BOOT_SEC = 90                   # 상자를 띄우고 첫 답(`/api/info` 200)을 받을 때까지
BUSY_POLL_SEC, IDLE_POLL_SEC = 0.25, 2.0
HEART_SEC = 10                  # 권한 요청의 맥박. 60초 끊기면 닫힌 요청으로 읽힌다(`permask.SEEN_STALE_SEC`)
ORPHAN_SEC = 45                 # 표에 답이 적혔는데 이만큼 안 오면 전하던 콘솔이 죽은 것이다. 핵심의 시한(30초)보다 길다
POST_SEC, POST_MIN_SEC = 10, 2   # 글 하나를 넣는 시한과, 이보다 적게 남으면 시작하지 않는 시간
SAY_SEC = 0.5                   # 부탁의 시한 가운데 답을 돌려줄 몫
CUT_SEC = 20                    # 끊은 턴이 멎기를 기다리는 시간
BOX_STOP_SEC, FETCH_STOP_SEC = 6, 6     # 끝낼 때 상자와 마지막 브랜치 가져오기를 기다리는 시간. 합쳐 `stop` 의 시한(30초) 안이다
BOOK_SEC = 2                    # 끝낼 때 금액 장부에 다시 적는 시한. 핵심의 DB 시한(15초)을 다 기다리면 `stop` 이 먼저 죽인다
WORK_FETCH_SEC = 120            # 일꾼이 끝날 때 마지막 브랜치 가져오기를 기다리는 시간. 부른 쪽은 결과를 기다리고 있다
LEFT_SEC = 3                    # 일꾼을 부른 프로세스가 죽은 뒤 상자가 곱게 끝나기를 기다리는 시간. 넘으면 죽인다
SAME_CALLS = 5                  # 한 턴에서 같은 도구를 같은 인자로 잇달아 이만큼 부르면 헛도는 것으로 보고 턴을 끊는다
SHRINK_FAILS = 2                # 대화를 줄이는 요약이 잇달아 이만큼 지면 새 세션으로 넘기라고 한다
SIDE_LOST_SEC = 120             # 시킨 일꾼의 결과를 상자가 이만큼 안 물으면 부른 명령이 끊긴 것으로 보고 일꾼을 끝낸다
TROUBLE_N = 3                   # 모델 부름이 잇달아 이만큼 지면 기록에 까닭을 적는다
BRIEF_DB_SEC = 2                # 붙은 이슈와 결정을 읽으며 잠긴 DB 를 기다리는 초
SAY_IN_SEC = 5                  # 감독의 말을 넣는 시한. 그동안 주 스레드가 선다
MIN_SEC = 6 * 3600              # 끝난 상자의 합계가 상한을 넘어도, 끝난 지 이만큼 안 된 것은 둔다
ASK_TOOLS = ("shell", "edit")   # 사람이 앞에 앉은 대화에서 묻는 도구. 파일을 쓰는 도구는 모두 `edit` 으로 묻는다
DENY_WHY = "사람이 이 요청을 거절했다. 같은 것을 다시 부르지 말고, 다른 길을 찾거나 무엇이 문제인지 묻는다."
LATE_WHY = "답할 사람이 제때 답하지 않아 거절된 것으로 친다. 이 일 없이 할 수 있는 데까지 하고 무엇이 막혔는지 말한다."


class BootError(Exception):
    """세션을 못 띄웠다. 글이 곧 까닭이다."""


def say(text):
    print(time.strftime("%m-%d %H:%M:%S"), text, file=sys.stderr, flush=True)


def idle_sec():
    """쉼 끄기까지의 초. 설정을 못 읽으면 앞에 읽은 값이다(`ar_set.value`)."""
    return IDLE_SEC if IDLE_SEC is not None else ar_set.value("api.idle_min") * 60


def ledger():
    """금액 장부(`ar_ledger`). 콘솔이 새 표를 아직 안 만들었을 수 있어 감독이 표를 싣는다(설계서 4절, 이슈 #20686).
    못 실어도 세션은 뜬다 — 그 줄은 `Ledger` 가 쥐고 있다가 끝내 못 적으면 로그에 남는다."""
    import tracker
    why = ""
    try:
        ar_ledger.load_table()
    except Exception as e:  # noqa: BLE001
        why = f" — {e!r}"
    if not any(plugin == "apirun" for plugin, _sql in tracker.PLUGIN_SCHEMA):
        say(f"금액 장부의 표를 못 실었다{why}")
    return ar_ledger.Ledger()


def command(box, fd, word, wall):
    """상자를 띄우는 (argv, env). 시험은 여기를 가짜 서버로 갈아 끼운다."""
    return ar_box.argv(box, listen_fd=fd, wall_fd=wall, env=dict([("OPENCODE_PASSWORD", word)])), None


def helper_for(model_name, effort, caller=""):
    """세션 모델 `model_name` 과 세션 effort 로 띄울 상자의 하위 일꾼 → `(<곳>/<모델>, 곳, effort, 못 쓰는 까닭)`. 세션의 모델로 돌면 앞의 셋이
    빈 글, None, 빈 글이다. effort 는 그 모델이 받는다고 적은 단계로만 싣는다. `caller` 는 일꾼을 부른 쪽이다. 관제소가 이슈의 일로 부른
    일꾼(답 초안)은 늘 제 모델로 돈다 — 팀원의 글이 사람이 고른 그 모델의 서버 밖으로 나가지 않는다."""
    if driver.issue_of(caller) is not None:
        return "", None, "", ""
    name, why = ar_set.helper()
    if not name or name == model_name:
        return "", None, "", why
    place, model = ar_conf.resolve(name)
    return name, place, driver.step_down(ar_set.value("api.helper_effort") or effort, place.efforts_of(model) or ()) or "", ""


def rules(s):
    """세션의 권한 규칙 — 사람이 앞에 앉은 대화만 묻는다. 그 밖은 상자와 중계가 막으므로 묻지 않는다."""
    if s["once"] or s["skip_perms"] or s["perm_mode"] == "bypassPermissions":
        return []
    skip = ("edit",) if s["perm_mode"] == "acceptEdits" else ()
    return [{"action": t, "resource": "*", "effect": "ask"} for t in ASK_TOOLS if t not in skip]


class Supervisor:
    def __init__(self, sid):
        self.sid = sid
        self.s = ar_state.read(sid)
        self.gate, self.mu, self.wake = threading.Lock(), threading.RLock(), threading.Event()
        self.over = threading.Event()           # 세션 파일까지 다 적고 끝났다
        self.quit = ""                          # 끝내는 까닭: idle·stop·term·dead·gone·unheard(띄웠다는 답을 들을 쪽이 없다)·left(일꾼을 부른 쪽이 죽었다)
        self.closing = False
        self.asks = {}                          # OpenCode 의 요청 id → {rid, oc, seen(표에 답이 선 때)}
        self.replied, self.done = set(), {}     # 답한 요청 id, rid → 답
        self.overdue = set()                    # 마감되어 거절을 전했고 표에는 아직 못 적은 rid
        self.opening = False                    # 요청을 여는 중. 알림이 먼저 나가 그 답이 표에 서기 전에 올 수 있다
        self.pending = set()                    # 넣었는데 아직 안 읽힌 글의 메시지 id
        self.posted = False                     # 글이 서버로 떠난 적이 있다
        self.busy, self.quiet_ticks, self.quiet_at = True, 0, time.monotonic()
        self.idle_sec, self.idle_read = 0 if self.s["once"] else idle_sec(), self.quiet_at
        self.rested_at, self.job_seen = self.quiet_at, False    # 마지막 턴이 끝난 때, 그 뒤 뒤로 보낸 명령을 봤나
        self.rest = threading.Condition(self.mu)
        self.turns = 0                          # 글을 넣을 때마다 는다. 그 뒤에 쉬었나를 가린다
        self.notes, self.noted = [tuple(n) for n in self.s.get("notes") or ()], False
        self.lines, self.messages = [], []      # 곧 기록에 끼울 (밀리초, 글), 마지막으로 읽은 메시지들
        self.top = ""                           # 쉬는 동안 새로 본 마지막 메시지의 id
        self.stuck = dict(self.s.get("stuck") or {})    # 못 가져온다고 기록에 말한 {브랜치: 갈래}. 풀리면 빠진다
        self.fetching, self.briefing = threading.Lock(), threading.Lock()
        self.linked = []                        # 마지막으로 읽은 붙은 이슈의 줄들
        self.cut_at, self.sized = 0, ""         # 끊을 선(토큰, 0 이면 모른다), 마지막으로 적은 `ctx.json`
        self.asides, self.cutter = [], None     # 주 스레드 밖에서 하는 일들, 그 가운데 헛도는 턴을 끊는 것
        self.child = self.relay = self.ledger = self.ctl = None
        self.boot_sec = BOOT_SEC
        self.role = (self.s.get("work") or {}).get("role", "")      # 일꾼의 역할. 세션이면 빈 글
        self.looped = ""                        # 헛돌아 끊은 일꾼이면 그 까닭
        self.side = ar_side.Side(self, SIDE_LOST_SEC)

    def save(self, **cells):
        with ar_state.edit(self.sid) as s:
            s.update(cells)

    # ------------------------------------------------ 띄우기

    def boot(self, prompt, resume):
        s = self.s
        # 끊긴 세션을 잇다 실패해도 끊긴 것으로 남는다
        end = "working" if s["pid"] else s["end"]
        self.save(pid=os.getpid(), proc_start=ar_state.proc_start(os.getpid()), end=end, status="busy", status_at=ar_state.now_ms())
        try:
            place, _model = ar_conf.resolve(s["model"])
            self.window = place.context
            self.cut_at = self.window * self.cut_pct() // 100 if self.window else 0
            self.box = ar_box.load(self.sid)
            self.dir = ar_box.workdir(self.box, s["cwd"])
            helper, spot, helper_effort, no_helper = helper_for(s["model"], s["effort"] or "",
                                                                (s.get("work") or {}).get("caller", ""))
            if no_helper:
                no_helper = f"하위 일꾼은 세션의 모델로 돈다. {no_helper}"
            ar_box.write_config(self.box, ar_box.opencode_config(self.box, s["model"], place, (helper, spot) if helper else None))
            ar_box.write_text(self.box, ar_box.NAME, s["name"])
            self.brief()
            self.close_asks(list((s["asks"] or {}).values()))
            self.ledger = ledger()
            self.relay = ar_relay.Relay(os.path.join(self.box.run, "relay.sock"), sid=self.sid, model_name=s["model"],
                                        effort=s["effort"] or "", helper=helper, helper_effort=helper_effort, ledger=self.ledger,
                                        worker=bool(self.role), side=self.side, proof=ar_proof.Proof(self)).start()
            self.start_box()
            self.recorder = ar_record.Recorder(ar_state.record_path(s), sid=self.sid, cwd=self.dir, model_name=s["model"])
            self.wait_ready()
            if resume:
                self.oc = s["oc"]
                self.read.session(self.oc)
            else:
                self.oc = self.act.create(s["name"], s["model"], rules(s), {"watchdog": self.sid}, self.dir)
            ar_box.write_text(self.box, ar_rules.MAIN_ID, self.oc)      # 첫 글보다 먼저. 없으면 플러그인은 모두를 주 세션으로 본다
            self.put(prompt)
            self.first_rows()
            if no_helper:
                self.tell(no_helper)
                if not resume:                  # 띄운 쪽에 답하는 글이다
                    self.save(note=". ".join(x for x in (ar_state.read(self.sid)["note"], no_helper) if x))
            self.ctl = ar_state.listen(ar_state.sock_path(self.sid))
        except (ar_conf.ConfError, ar_box.BoxError, ar_oc.OcError, OSError, BootError, Unsure) as e:
            # 이어 띄우다 지면 상자의 저장 폴더는 남는다. 이미 떠난 글은 거기 서 있을 수 있다
            more = ". 보낸 글이 세션에 남아 다음에 이어 띄울 때 함께 읽힐 수 있다" if resume and self.posted else ""
            raise BootError(f"{e}{more}") from e
        self.save(phase="up", oc=self.oc, asks={}, started_at=ar_state.now_ms(), status="busy", status_at=ar_state.now_ms())
        threading.Thread(target=self.serve, name="apirun-ctl", daemon=True).start()

    def start_box(self):
        d = os.path.dirname(self.box.run)
        self.oc_sock = os.path.join(d, "oc.sock")
        self.word = word = secrets.token_urlsafe(24)
        ls = ar_state.listen(self.oc_sock)
        try:
            with ar_box.wall() as wall, open(os.path.join(d, "out.log"), "wb") as log:
                argv, env = command(self.box, ls.fileno(), word, wall)
                self.child = subprocess.Popen(argv, stdin=subprocess.PIPE, stdout=log, stderr=log, env=env, cwd="/",
                                              pass_fds=(ls.fileno(), wall), start_new_session=True)
        finally:
            ls.close()
        self.act, self.read = self.client(10), self.client(ar_oc.TIMEOUT_S)

    def client(self, timeout, dialed=lambda: None):
        """서버를 부르는 손. `dialed` 는 서버에 이어진 순간에 부른다."""
        def dial():
            s = ar_state.dial(self.oc_sock, min(5, timeout))
            dialed()
            return s
        return ar_oc.Client(dial, self.word, timeout=timeout)

    def wait_ready(self):
        end = time.monotonic() + self.boot_sec
        while True:
            if self.child.poll() is not None:
                raise BootError(f"상자가 뜨다 끝났다(rc {self.child.returncode}) — {self.box_tail()}")
            try:
                self.read.info(timeout=3)
                return
            except ar_oc.OcError as e:
                if time.monotonic() > end:
                    raise BootError(f"OpenCode 가 {self.boot_sec:.0f}초 안에 준비되지 않았다 — {e}") from None
            time.sleep(0.05)

    def box_tail(self):
        try:
            with open(os.path.join(os.path.dirname(self.box.run), "out.log"), "rb") as f:
                f.seek(max(0, os.fstat(f.fileno()).st_size - 400))
                return " ".join(f.read().decode("utf-8", "replace").split()) or "아무 말도 없었다"
        except OSError:
            return "로그를 못 읽었다"

    def first_rows(self):
        """받은 글이 기록에 설 때까지 잠깐 기다린다. 띄웠다는 답을 받은 화면이 곧바로 기록을 연다."""
        end = time.monotonic() + 2
        while time.monotonic() < end:
            messages = self.messages = self.read.messages(self.oc)
            if any(m["id"] in self.pending for m in messages):
                self.recorder.sync(messages, active=True, waiting=True, notes=self.notes)
                return
            time.sleep(0.02)

    def put(self, text, sec=POST_SEC):
        """글을 넣는다. 도는 턴이 있으면 다음 도구 앞에서 읽힌다. 못 넣었으면 `OcError`, 들어갔는지 모르면 `Unsure` 다."""
        self.post(lambda c: c.prompt(self.oc, text), sec, mark=True)
        self.wake.set()

    def post(self, call, sec, mark=False):
        """턴을 여는 글을 `call` 로 넣고 도는 것으로 센다. `mark` 면 행에도 적는다."""
        left = []
        try:
            mid = call(self.client(sec, lambda: left.append(1)))
        except ar_oc.OcError as e:
            if not left or 400 <= e.status < 500:       # 안 떠났거나 서버가 거절했다
                raise
            self.posted = True
            # 곧 들어갈 수 있다. 그 앞에서 쉬어 내려가지 않게 쉼을 다시 센다
            self.quiet_at = time.monotonic()
            raise Unsure(f"OpenCode 가 {sec:.0f}초 안에 답하지 않았다" if e.status == 0 else str(e)) from None
        self.posted = True
        with self.mu:
            self.pending.add(mid)
            self.busy, self.quiet_ticks, self.turns = True, 0, self.turns + 1
            try:
                if mark:
                    self.save(status="busy", status_at=ar_state.now_ms())
            except Exception as e:  # noqa: BLE001 — 글은 들어갔다. 여기서 지면 부른 쪽이 못 넣은 줄 알고 또 보낸다
                say(f"행의 상태를 못 적었다 — {type(e).__name__}: {e}")

    # ------------------------------------------------ 돌기

    def mind(self):
        """일꾼을 부른 프로세스가 죽는 것을 지켜보다 끝낸다. 주 스레드가 멎은 상자의 답을 기다리는 중일 수 있어 `LEFT_SEC` 뒤에는 상자를 죽인다."""
        pid, start = self.s["by"]
        with contextlib.suppress(ProcessLookupError):
            fd = os.pidfd_open(pid)
            if ar_state.proc_start(pid) == start:       # 열기 앞에 죽어 번호가 남에게 갔으면 기다리지 않는다
                select.select([fd], [], [])
            os.close(fd)
        self.quit = self.quit or "left"
        self.wake.set()
        time.sleep(LEFT_SEC)
        while not self.over.wait(0.2):                  # 상자가 아직 안 떴을 수 있다
            if self.child is not None and self.child.poll() is None:
                self.child.kill()

    def run(self):
        """끝날 때까지 돈다. 상자를 띄운 그 스레드에서 부른다."""
        lost = 0
        while not self.quit:
            t0 = time.monotonic()
            self.wake.clear()
            try:
                self.tick()
                lost = 0
            except ar_oc.OcError as e:
                lost += 1
                if lost in (1, 20, 200):
                    say(f"서버에 못 물었다({lost}번째) — {e}")
            except Exception:  # noqa: BLE001 — 한 번의 실패(잠긴 DB, 못 쓴 디스크)로 세션을 잃지 않는다
                say("한 바퀴를 못 돌았다\n" + traceback.format_exc())
            if self.child.poll() is not None:
                self.quit = self.quit or "dead"
            elif not os.path.exists(ar_state.path(self.sid, ".json")):
                self.quit = "gone"
            elif not (self.busy or any(t.is_alive() for t in self.asides)) and self.rested() and not self.job_holds():
                self.rest_over()
            if not self.quit:
                # 긴 대화는 한 번 읽는 값이 크다. 읽는 데 든 만큼은 쉰다
                self.wake.wait(max(BUSY_POLL_SEC if self.busy else IDLE_POLL_SEC, min(5, time.monotonic() - t0)))
        self.finish()

    def rested(self):
        """정한 시간만큼 쉬었나. 그사이 바꾼 설정도 듣는다."""
        now = time.monotonic()
        if not self.s["once"] and now - self.idle_read >= IDLE_READ_SEC:
            self.idle_sec, self.idle_read = idle_sec(), now
        return now - self.quiet_at >= self.idle_sec

    def job_holds(self):
        """뒤로 보낸 명령이나 시킨 일꾼 때문에 더 떠 있을까. 그렇다면 쉼을 다시 센다. 일꾼은 제 시한이 있어 `JOB_MAX_SEC` 를 안 보고, 끝난 뒤
        그 결과로 턴이 열릴 틈을 새로 준다."""
        now = time.monotonic()
        if self.side.busy():
            self.quiet_at = self.rested_at = now
            self.job_seen = True
            return True
        if now - self.rested_at >= JOB_MAX_SEC:
            return False
        try:
            running = self.client(5).jobs()
        except ar_oc.OcError as e:              # 새 판에서 없어졌을 수 있다. 모르면 기다리지 않는다
            say(f"뒤로 보낸 명령이 도는지 못 물었다 — {e}")
            running = []
        if running:
            self.quiet_at, self.job_seen = now, True
        elif self.job_seen:
            self.quiet_at, self.job_seen = now - self.idle_sec + JOB_GAP_SEC, False
        else:
            return False
        return True

    def rest_over(self):
        if not self.gate.acquire(blocking=False):
            return                              # 글이 들어오는 중이다
        try:
            if not self.busy:
                self.closing, self.quit = True, "idle"
        finally:
            self.gate.release()

    def tick(self):
        with self.mu:
            turns, pending, was = self.turns, set(self.pending), self.busy
        active = self.read.active()             # 메시지보다 먼저 읽는다. 거꾸로면 끝난 턴을 도는 것으로 적는다
        if not (active or pending or was or self.overdue or self.lines):
            # 지난번 물은 뒤 열리고 벌써 끝난 턴이 있을 수 있다. 있으면 방금 끝난 턴으로 친다
            top = self.read.newest(self.oc)
            if not top or top in (self.top, self.messages[-1]["id"] if self.messages else ""):
                return
            self.top = top                      # 두 목록의 차례가 달라도 같은 것에 한 번만 움직인다
            with self.mu:
                self.quiet_ticks = 0
        if active or self.asks or self.overdue:
            self.sync_asks()
        messages = self.messages = self.read.messages(self.oc)
        self.trouble()
        self.settle()
        with self.mu:
            waiting = bool(self.asks) or self.busy      # 턴의 끝은 쉬는 것으로 적을 때 함께 쓴다. 되돌리면 같은 턴이 이어진다
        self.recorder.sync(messages, active=self.oc in active, waiting=waiting, notes=self.notes)
        self.measure(messages, self.oc in active)
        self.look_loop(messages)
        seen = {m["id"] for m in messages}
        with self.mu:
            self.pending -= seen
            quiet = not (active or self.pending or self.asks) and turns == self.turns
            self.quiet_ticks = self.quiet_ticks + 1 if quiet else 0
            # 글이 읽힌 직후에는 아직 `active` 에 없을 수 있다. 두 번 이어 조용해야 쉬는 것이다
            over = self.busy and self.quiet_ticks >= 2
        if over:
            if self.send_back(messages, turns):
                return
            self.recorder.sync(messages, notes=self.notes)
        with self.mu:
            now_busy = self.quiet_ticks < 2     # 그사이 글이 들어왔으면 `put` 이 0 으로 되돌렸다
            turned = self.busy and not now_busy
            if now_busy and not self.busy:      # OpenCode 가 스스로 시작한 턴이다. 넣은 글의 턴은 `put` 이 적는다
                self.save(status="busy", status_at=ar_state.now_ms())
            self.busy = now_busy
            if turned:
                self.quiet_at = self.rested_at = time.monotonic()
                self.job_seen = False
                self.save(status="idle", status_at=ar_state.now_ms())
                self.rest.notify_all()
        if turned:
            self.say_halted(self.relay.turn_over(), messages)
            threading.Thread(target=self.turn_over, name="apirun-fetch", daemon=True).start()
            self.look_shrink(messages)

    def send_back(self, messages, turns):
        """사람에게 대화 글로만 묻고 끝난 턴이면 결정 카드로 올리라고 되돌린다 → 되돌렸나. 무엇이 잘못돼도 거짓이고, 그러면 턴은 그대로 끝난다.

        끊긴 턴과 실패한 턴은 되돌리지 않는다. 누가 글을 넣거나 끊는 중이면(`gate`) 사람이 이미 앞에 있는 것이라 물러난다."""
        end = messages[-1] if messages else {}
        human = next((m for m in reversed(messages) if m["type"] == "user"), None)
        answer = next((m for m in reversed(messages) if m["type"] == "assistant"), None)
        if (self.s["once"] or not human or not answer or end.get("outcome") != "succeeded"      # `idle` 줄에만 있는 칸이다
                or human["id"] == self.s.get("asked_back")):
            return False
        try:
            start = time.strftime("%Y-%m-%dT%H:%M:%S", time.localtime(human["time"]["created"] / 1000))
            with _ro() as conn:
                text = ar_rules.unasked(conn, self.sid[:8], ar_record.answer_text(answer), start)
            if not text or not self.gate.acquire(blocking=False):
                return False
            try:
                if self.closing or self.quit or turns != self.turns:
                    return False
                self.s["asked_back"] = human["id"]
                self.save(asked_back=human["id"])       # 넣기 전에 적는다. 못 적으면 끝없이 되돌릴 수 있어 넣지 않는다
                self.post(lambda c: c.note(self.oc, text, {ar_record.NOTE_KEY: "ask"}, resume=True), SAY_IN_SEC)
            finally:
                self.gate.release()
        except Unsure as e:                             # 들어갔으면 곧 턴이 선다. 안 들어갔으면 두 바퀴 뒤 그대로 끝난다
            say(f"물음을 되돌리는 글이 들어갔는지 모른다 — {e}")
            with self.mu:
                self.quiet_ticks = 0
        except Exception as e:  # noqa: BLE001
            say(f"턴 끝의 물음을 못 살폈다 — {type(e).__name__}: {e}")
            return False
        return True

    def cut_pct(self):
        """설정 「컨텍스트 상한」(%). 처음 띄울 때 읽은 값을 세션이 끝까지 쓴다. 못 읽었으면 공장값이고 다음에 이어 띄울 때 다시 읽는다."""
        import defaults
        if self.s.get("ctx_pct"):
            return self.s["ctx_pct"]
        try:
            with _ro() as conn:
                pct = int(defaults.resolve(conn, "launch.ctx_max").value)
            self.save(ctx_pct=pct)
            return pct
        except Exception as e:  # noqa: BLE001
            say(f"컨텍스트 상한을 못 읽어 {defaults.CTX_DEFAULT}% 로 한다 — {type(e).__name__}: {e}")
            return defaults.CTX_DEFAULT

    def measure(self, messages, running):
        """맥락의 크기를 상자 안의 `ctx` 가 읽을 파일에 적고, 선을 넘었으면 세션에 한 번 말한다. 선을 모르면 말하지 않는다."""
        used, cut = ar_record.size(messages), self.cut_at or None
        text = json.dumps({"session": self.sid, "model": self.s["model"], "turns": sum(m["type"] == "user" for m in messages),
                           "used": used, "limit": self.window or None, "cut": cut}, ensure_ascii=False)
        told = bool(self.s.get("ctx_told"))
        try:
            if text != self.sized:
                self.sized = text
                ar_box.write_text(self.box, ar_box.CTX, text)
            if not cut or used is None or told == (used >= cut) or not (told or running):
                return
            self.s["ctx_told"] = not told
            self.save(ctx_told=not told)                # 넣기 전에 적는다. 넣다 져도 다시 말하지 않는다
            if told:                                    # 대화를 줄여 선 밑으로 내려갔다. 다음에 넘으면 또 말한다
                return
            text = ar_rules.over_line(used, cut, not self.born_over(messages, cut) and self.can_relay())
            self.client(SAY_IN_SEC).note(self.oc, text, {ar_record.NOTE_KEY: "ctx"}, resume=False)
        except Exception as e:  # noqa: BLE001
            say(f"맥락의 크기를 못 알렸다 — {type(e).__name__}: {e}")

    def born_over(self, messages, cut):
        """이어받은 세션이 첫 답부터 선을 넘어 있나. 앞 세션이 남긴 것만으로 넘은 것이라 다음 세션도 똑같고, 넘기라고 하면 이어달리기가
        끝없이 돈다. 한 번이라도 선 밑에 있었으면(대화를 줄였어도) 그 뒤의 일로 넘은 것이다."""
        return bool(self.s.get("heir_of")) and (ar_record.least(messages) or 0) >= cut

    def can_relay(self):
        """`handoff-relay` 를 권해도 되나 — 다음 세션이 설 이슈가 있고, 지금 이 세션의 모델로 띄우면 API 로 뜬다. 한 번 도는 발사와 일반 대화는 넘기지
        않는다. 권했는데 거절되면 선을 넘은 맥락으로 한 번 더 헤매므로, 모르면 권하지 않는다."""
        if self.s["once"]:
            return False
        try:
            with _ro() as conn:
                return driver.pick(conn, self.s.get("model") or "-") == driver.API and any(
                    i["kind"] != "chat" and i["state"] != "done" and i["origin"] != "commit" for i in ar_rules.issues(conn, self.sid[:8]))
        except (driver.DriverError, driver.Refused):
            return False
        except Exception as e:  # noqa: BLE001
            say(f"다음 세션을 띄울 수 있는지 못 읽었다 — {type(e).__name__}: {e}")
            return False

    def trouble(self):
        """모델 서버가 오류를 되풀이하는 동안 OpenCode 는 아무 메시지도 안 낸다. 까닭을 기록에 한 번 적는다. 풀리면 다음에 또 적는다."""
        n, why = self.relay.trouble()
        if not n:
            self.noted = False
        elif n >= TROUBLE_N and not self.noted:
            self.noted = True
            self.tell(f"모델을 부르지 못하고 있다: {why}. {n}번 이어 졌고 간격을 늘리며 다시 부르는 중이다. 기다리거나 턴을 멈춘다.")

    def say_halted(self, why, messages):
        """중계가 끝낸 턴이면 까닭을 기록에 말한다. 안 말하면 실패한 턴 뒤로 쉬는 행만 남아 일을 마친 것처럼 보인다."""
        if why and messages and messages[-1].get("outcome") == "failed":
            known = why in str((messages[-1].get("error") or {}).get("message") or "")       # 실패한 턴의 줄(`ar_record`)이 그 글을 그대로 적는다
            self.tell("턴이 멈췄다. 풀린 뒤에 글을 보내면 이어서 한다." if known else f"답을 못 받아 턴이 멈췄다. {why}. 그 뒤에 글을 보내면 이어서 한다.")
            self.wake.set()

    def aside(self, fn):
        """주 스레드를 세우지 않고 한다 → 그 스레드. 끝날 때까지 감독은 쉬어 내려가지 않는다."""
        t = threading.Thread(target=fn, name="apirun-aside", daemon=True)
        self.asides = [x for x in self.asides if x.is_alive()] + [t]
        t.start()
        return t

    def look_loop(self, messages):
        """턴이 헛돌면 끊는다. 끊김은 주 스레드가 돌아야 보이므로 끊는 일은 딴 스레드가 한다. 사람이 권한 요청을 보고 있으면 답을 기다린다."""
        if not self.asks and not (self.cutter and self.cutter.is_alive()) and ar_record.repeated(messages, SAME_CALLS):
            self.cutter = self.aside(self.halt_loop)

    def halt_loop(self):
        try:
            if not self.gate.acquire(timeout=CUT_SEC):
                return                          # 다음 바퀴가 다시 본다
            try:
                messages = self.messages        # 기다리는 사이 사람이 끊었거나 턴이 끝났을 수 있다
                call = None if self.closing or self.quit else ar_record.repeated(messages, SAME_CALLS)
                if not call:
                    return
                ok, said = self.cut(CUT_SEC)
                if not ok:
                    say(f"헛도는 턴을 못 끊었다 — {said}")
                    return
                if self.recorder.last_outcome != "interrupted":
                    return                      # 끊기 전에 스스로 끝났다
            finally:
                self.gate.release()
            if self.role:                       # 카드도 알림도 없다. 부른 쪽이 까닭을 받는다
                self.looped = f"「{ar_halt.shown(ar_record.tool_call(*call, self.dir)[0], {})}」 도구를 같은 인자로 {SAME_CALLS}번 잇달아 불러 턴을 끊었다"
                return
            self.tell(ar_halt.loop(self.sid, self.s, *ar_record.tool_call(*call, self.dir), SAME_CALLS, turn=messages[-1]["id"]))
            self.wake.set()
        except Exception as e:  # noqa: BLE001
            say(f"헛도는 턴을 못 끊었다 — {type(e).__name__}: {e}")

    def look_shrink(self, messages):
        """턴이 끝난 뒤, 요약이 거듭 졌으면 세션에 한 번만 말한다. 그 뒤의 글도 같은 자리에서 진다. 일꾼은 이 턴으로 끝나니 말하지 않는다."""
        if self.role or self.s.get("shrink_told") or ar_record.shrink_fails(messages) < SHRINK_FAILS:
            return
        self.s["shrink_told"] = True
        self.save(shrink_told=True)
        self.aside(self.say_shrink)

    def say_shrink(self):
        self.tell(ar_halt.shrink(self.sid, ar_state.read(self.sid) or self.s))
        self.wake.set()

    def tell(self, text):
        """기록에 끼울 글을 세운다. 어느 스레드에서나 부른다. 자리는 파일의 줄 수라 기록을 쓰는 주 스레드가 정한다(`settle`)."""
        with self.mu:
            ms = ar_state.now_ms()              # 줄의 이름을 시각으로 짓는다. 겹치지 않게 한다
            self.lines.append((max(ms, self.lines[-1][0] + 1) if self.lines else ms, text))

    def settle(self):
        """세워 둔 글의 자리를 정한다. 곧 이어 `sync` 를 부른다."""
        with self.mu:
            lines, self.lines = self.lines, []
            stuck = dict(self.stuck)
        if lines:
            self.notes += [(self.recorder.count + i, ms, text) for i, (ms, text) in enumerate(lines)]
            self.save(notes=self.notes, stuck=stuck)

    def turn_over(self):
        self.brief()
        self.fetch()

    def brief(self):
        """세션에 실을 글을 적는다. 못 적어도 세션은 돈다. 이슈를 못 읽었으면 지난번에 읽은 것으로 적는다.

        읽기만 하는 연결로 잠깐만 기다린다. 띄울 때는 첫 글이, 턴 끝에는 브랜치 가져오기가 이 뒤에 선다."""
        with self.briefing:
            try:
                with _ro() as conn:
                    self.linked = ar_rules.links(conn, self.sid[:8])
            except Exception as e:  # noqa: BLE001
                say(f"붙은 이슈를 못 읽었다 — {type(e).__name__}: {e}")
            try:
                for name, text in ar_rules.texts(self.linked, self.role).items():
                    ar_box.write_text(self.box, name, text)
            except Exception as e:  # noqa: BLE001
                say(f"세션에 실을 글을 못 적었다 — {type(e).__name__}: {e}")

    def fetch(self):
        """턴이 끝날 때마다 브랜치를 원래 저장소로 가져온다 → (까닭, 못 가져온 것 — `BoxError.stuck`). 끝낼 때 몰아 하면 `stop` 의 시한을
        넘길 수 있다. 리뷰 일꾼의 것은 가져오지 않는다."""
        if self.role == "review":
            return "", {}
        with self.fetching:
            why, got, stuck = "", [], {}
            try:
                got = ar_box.fetch_back(self.box)
            except ar_box.BoxError as e:
                why, got, stuck = str(e), e.updated, e.stuck
            except Exception as e:  # noqa: BLE001
                why, stuck = f"{type(e).__name__}: {e}", None
            if why:
                say(why)
            fresh = self.say_stuck(stuck) if stuck is not None else ()      # None 이면 클론을 못 읽어 풀렸는지 모른다
            with contextlib.suppress(KeyError):
                with ar_state.edit(self.sid) as s:
                    s["branches"] = sorted({*(s.get("branches") or ()), *got})
                    s["fetch_why"] = why
                    s["stuck"] = {n: k for n, k in self.stuck.items() if n not in fresh}    # 새것은 기록에 적으면서 남긴다(`settle`)
            self.wake.set()
            return why, stuck

    def say_stuck(self, stuck):
        """새로 못 가져오게 된 브랜치를 기록에 말한다 → 그 이름들. 까닭의 갈래가 그대로면 다시 말하지 않는다."""
        by = {}
        with self.mu:
            fresh = [n for n, (kind, _) in stuck.items() if self.stuck.get(n) != kind]
            self.stuck = {n: kind for n, (kind, _) in stuck.items()}
            for n in fresh:
                by.setdefault(stuck[n][1], []).append(n)
            for text, names in by.items():
                self.tell(f"브랜치를 못 가져왔다 — {_few(names, 5)}: {text}")
        return fresh

    # ------------------------------------------------ 권한

    def sync_asks(self):
        """OpenCode 의 요청 목록과 관제소의 요청 표를 맞춘다."""
        listed = {p["id"]: p for p in self.read.permissions()}
        with self.mu:
            fresh = [p for pid, p in listed.items() if pid not in self.asks and pid not in self.replied]
            gone = [self.asks.pop(pid) for pid in list(self.asks) if pid not in listed]
            self.replied &= set(listed)
        if self.role:                           # 물을 사람이 없다. 상자가 스스로 물은 것도 여기서 끝난다
            for p in fresh:
                self.act.reply(p["sessionID"], p["id"], "once", "")
                self.replied.add(p["id"])
            return
        if gone:                                # 턴이 끊겼거나 상자가 스스로 답했다
            self.close_asks(gone)
            self.save_asks()
        self.opening = bool(fresh)
        try:
            for p in fresh:
                self.open_ask(p)
        finally:
            self.opening = False
        self.beat()

    def what(self, p):
        """요청이 말하는 도구와 입력 — 화면의 기록과 같은 이름으로. 못 찾으면 요청의 낱말 그대로다."""
        src = p.get("source") if isinstance(p.get("source"), dict) else {}
        try:
            for m in reversed(self.read.messages(p["sessionID"])):
                if m["id"] == src.get("messageID"):
                    for b in m.get("content") or ():
                        if isinstance(b, dict) and b.get("type") == "tool" and b.get("id") == src.get("id"):
                            state = b.get("state") if isinstance(b.get("state"), dict) else {}
                            return ar_record.tool_call(str(b.get("name")), state.get("input"), self.dir)
        except ar_oc.OcError:
            pass
        things = [str(x) for x in p.get("resources") or ()] if isinstance(p.get("resources"), list) else []
        if p.get("action") == "shell":
            return "Bash", {"command": "\n".join(things)}
        return str(p.get("action") or "도구"), {"resources": things}

    def open_ask(self, p):
        import permask
        name, inp = self.what(p)
        with _db() as conn:
            rid = permask.open_request(conn, {
                "session_id": self.sid, "session_name": self.s["name"], "cwd": self.s["cwd"], "watch": True, "tool_name": name,
                "tool_input": inp, "agent_type": "" if p["sessionID"] == self.oc else "subagent"})[0]
            state = permask.get(conn, rid)["state"]
        ask = {"rid": rid, "oc": p["sessionID"], "beat": time.monotonic(), "since": 0.0}
        with self.mu:
            self.asks[p["id"]] = ask
            if state != "pending":              # 자동 승인이면 처음부터 `allow` 다. `answer` 는 오지 않는다
                self.reply(p["id"], ask, state, "")
            self.save_asks()

    def reply(self, per, ask, decision, reason):
        """OpenCode 에 답을 전한다(`mu` 안). 못 전했으면 `OcError` 다."""
        allow = decision == "allow"
        try:
            self.act.reply(ask["oc"], per, "once" if allow else "reject",
                           "" if allow else (reason or (LATE_WHY if decision == "expired" else DENY_WHY)))
        except ar_oc.OcError as e:
            # 답이 닿고 응답만 잃었을 수 있다. 목록에서 사라졌으면 닿은 것이다(404 는 먼저 끊긴 것이다)
            if e.status or per in {p["id"] for p in self.read.permissions()}:
                raise
        self.asks.pop(per, None)
        self.replied.add(per)
        self.done[ask["rid"]] = decision
        self.wake.set()

    def beat(self):
        """기다리는 요청의 맥박을 적고, 표가 스스로 닫혔으면 그 답을 전한다."""
        now = time.monotonic()
        with self.mu:
            due = [(per, a) for per, a in self.asks.items() if now - a["beat"] >= HEART_SEC or a["since"]]
        if not (due or self.overdue):
            return
        import permask
        with _db() as conn:
            for per, a in due:
                a["beat"] = now
                state = permask.api_state(conn, a["rid"])[1].get("state", "expired")
                if state == "pending":
                    a["since"] = 0.0
                    continue
                a["since"] = a["since"] or now
                # 사람의 답은 `answer` 가 가져온다. 여기서 앞질러 전하면 핵심이 「못 전했다」로 되돌린 행과 어긋난다
                if state != "expired" and now - a["since"] < ORPHAN_SEC:
                    continue
                with self.mu:
                    if per not in self.asks:
                        continue
                    if state == "expired":
                        # 마감 직전에 누른 답이 그사이 표에 섰으면 그 답이 이긴다. 곧 `answer` 가 가져온다
                        if (permask.get(conn, a["rid"]) or a).get("state", "expired") != "expired":
                            continue
                        self.reply(per, a, state, "")
                        self.overdue.add(a["rid"])
                    else:
                        self.reply(per, a, state, "")
                    self.save_asks()
            self.close_overdue(conn)

    def close_overdue(self, conn):
        """거절을 전한 뒤에 표를 닫는다. 사람에게 가는 마감 알림은 `permask.expire` 가 낸다(행을 닫은 부름에서 한 번). 그 사이에 선 답은
        `on_answer` 가 거절하고, 그러면 핵심이 그 행을 닫으며 같은 알림을 낸다."""
        import permask
        for rid in list(self.overdue):
            try:
                permask.expire(conn, rid)
                self.overdue.discard(rid)
            except Exception as e:  # noqa: BLE001 — 다음 바퀴가 다시 한다
                say(f"마감된 권한 요청 {rid} 을 못 닫았다 — {type(e).__name__}: {e}")

    def save_asks(self):
        with self.mu:
            self.save(asks={per: {"rid": a["rid"], "oc": a["oc"]} for per, a in self.asks.items()}, status_at=ar_state.now_ms())

    def close_asks(self, asks):
        if not asks:
            return
        import permask
        with _db() as conn:
            for a in asks:
                permask.close_terminal(conn, a["rid"], "gone")

    # ------------------------------------------------ 부탁

    def serve(self):
        while not self.over.is_set():
            try:
                c, _ = self.ctl.accept()
            except OSError:
                if self.closing:
                    return
                time.sleep(0.05)
                continue
            threading.Thread(target=self.one, args=(c,), daemon=True).start()

    def one(self, c):
        with c:
            try:
                c.settimeout(5)
                raw = b""
                while not raw.endswith(b"\n"):
                    got = c.recv(65536)
                    if not got:
                        return
                    raw += got
                q = json.loads(raw)
                op = {"send": self.on_send, "interrupt": self.on_interrupt, "stop": self.on_stop, "answer": self.on_answer,
                      "fetch": self.on_fetch}[q["op"]]
                more = {}
                try:
                    out = op(q)
                except Unsure as e:
                    out, more = (False, str(e)), {"unsure": True}
                except (ar_oc.OcError, Late) as e:
                    out = (False, str(e))
                except Exception as e:  # noqa: BLE001
                    say("부탁을 못 들어줬다\n" + traceback.format_exc())
                    out = (False, f"{type(e).__name__}: {e}")
                c.sendall(json.dumps({"ok": out[0], "out": out[1], **more}, ensure_ascii=False).encode() + b"\n")
            except (OSError, ValueError, KeyError):
                pass

    def turn(self, q):
        """`gate` 를 시한까지 기다려 쥔다."""
        if not self.gate.acquire(timeout=max(0, _left(q))):
            raise Late("앞의 일이 안 끝나 하지 않았다")
        if self.closing:
            self.gate.release()
            raise Late("세션이 끝나는 중이다")
        return contextlib.closing(_Release(self.gate))

    def on_send(self, q):
        with contextlib.suppress(ar_conf.ConfError):        # 못 쓰는 곳의 까닭은 중계가 턴에서 말한다
            if why := ar_day.shut(ar_conf.resolve(self.s["model"])[0]):
                return False, why
        with self.turn(q):
            sec = min(POST_SEC, _left(q) - SAY_SEC)
            if sec < POST_MIN_SEC:
                raise Late("남은 시간이 모자라 넣지 않았다")
            self.put(str(q["text"]), sec)
        return True, "넣었다"

    def on_fetch(self, q):
        """이어달리기의 앞 단계 — 브랜치를 지금 가져온다. 도는 턴이 이것을 시킨 셸이므로 `gate` 를 쥐지 않는다. 까닭은 부탁받은 브랜치의
        것만 말한다. 다른 브랜치가 걸린 것은 이을 일과 상관없다."""
        why, stuck = self.fetch()
        if stuck is None:
            return False, why
        held = stuck.get(f"api/{self.sid[:8]}/{q['branch']}")
        return (False, held[1]) if held else (True, "가져왔다")

    def on_answer(self, q):
        rid, decision = int(q["rid"]), str(q["decision"])
        while self.opening and _left(q) > 2 and rid not in [a["rid"] for a in list(self.asks.values())]:
            time.sleep(0.05)
        if not self.mu.acquire(timeout=max(0, _left(q))):
            raise Late("앞의 일이 안 끝나 전하지 않았다")
        try:
            told = self.done.get(rid)
            per = next((p for p, a in self.asks.items() if a["rid"] == rid), None)
            if told is None and per is None:
                return False, "세션이 이 요청을 더 기다리지 않는다"
            if told is None:
                if _left(q) < 1:
                    raise Late("시한이 지나 전하지 않았다")
                self.reply(per, self.asks[per], decision, str(q.get("reason") or ""))
                self.save_asks()
        finally:
            self.mu.release()
        if told is None:
            return True, "전했다"
        # 마감에 졌으면 표에 마감이 적힌 뒤에 답한다. 그 앞에서 지면 핵심이 그 행을 다시 열고 사람에게 또 누르라고 한다
        while rid in self.overdue and _left(q) > 1:
            time.sleep(0.02)
        return told == decision, "마감되어 거절로 전한 요청이다" if told == "expired" else f"이미 「{told}」 로 답한 요청이다"

    def on_interrupt(self, q):
        with self.turn(q):
            return self.cut(min(CUT_SEC, _left(q)))

    def cut(self, sec):
        """도는 턴을 모두 끊고, 기록에 끝 줄이 서고 행이 쉬는 꼴이 될 때까지 기다린다(`gate` 안)."""
        end, idle_since = time.monotonic() + sec, 0.0
        oc = self.client(max(1, sec))           # 멎은 상자에 물어도 시한을 넘기지 않는다
        with self.mu:
            busy = self.busy
        if not busy:
            if not oc.active():
                return True, "도는 턴이 없다"
            with self.mu:                       # 한 바퀴가 아직 못 본 턴이다
                self.busy, self.quiet_ticks = True, 0
                self.save(status="busy", status_at=ar_state.now_ms())
        while time.monotonic() < end:
            active = oc.active()
            for ses in active:                  # 하위 일꾼은 제 세션으로 돈다
                oc.interrupt(ses)
            # 끊긴 턴의 줄에 선 글은 다음 글이 올 때까지 안 읽힌다. 그것을 기다리며 도는 것으로 치지 않는다
            idle_since = 0.0 if active else idle_since or time.monotonic()
            if idle_since and time.monotonic() - idle_since > 0.5:
                with self.mu:
                    self.pending.clear()
            self.wake.set()
            with self.mu:
                if not self.busy or self.rest.wait_for(lambda: not self.busy, 0.2):
                    return True, "턴을 끊었다"
        return False, f"{sec:.0f}초 안에 턴이 멎지 않았다"

    def on_stop(self, q):
        with self.turn(q):
            self.closing = True
            with contextlib.suppress(ar_oc.OcError):
                self.cut(min(6, _left(q)))
            self.quit = "stop"
            self.wake.set()
        self.over.wait(max(0, _left(q)))
        return self.over.is_set(), "멈췄다" if self.over.is_set() else "멈추는 중이다"

    # ------------------------------------------------ 끝내기

    def finish(self):
        self.closing = True
        cut_off = self.busy and self.quit in ("term", "dead")
        say(f"끝낸다 — {self.quit}" + (f" · 상자가 스스로 끝났다(rc {self.child.returncode}): {self.box_tail()}" if self.quit == "dead" else ""))
        with contextlib.suppress(OSError):
            os.unlink(ar_state.sock_path(self.sid))
        self.say_ended()
        self.close_box()
        with self.mu:
            asks, self.asks = list(self.asks.values()), {}
        try:
            self.close_asks(asks)
        except Exception as e:  # noqa: BLE001 — 못 닫은 요청은 맥박이 끊겨 60초 뒤 닫힌 것으로 읽힌다
            say(f"권한 요청을 못 닫았다 — {e!r}")
        if self.overdue:
            with contextlib.suppress(Exception), _db() as conn:
                self.close_overdue(conn)
        if self.quit not in ("gone", "unheard"):
            t = threading.Thread(target=self.fetch, daemon=True)
            t.start()
            t.join(WORK_FETCH_SEC if self.role and self.quit != "left" else FETCH_STOP_SEC)
            if t.is_alive():
                say("마지막 브랜치 가져오기가 안 끝났다. 상자를 치울 때 다시 한다")
            if self.messages:                   # 서버가 없으니 마지막으로 읽은 것으로 적는다
                try:
                    self.settle()
                    self.recorder.sync(self.messages, notes=self.notes)
                except Exception as e:  # noqa: BLE001
                    say(f"마지막 알림을 기록에 못 적었다 — {e!r}")
            cells = {"asks": {}, "status": "idle", "status_at": ar_state.now_ms()}
            if not cut_off:                     # 끊긴 세션은 `pid` 를 남긴다. 그것이 끊김의 표식이다
                cells.update(pid=0, proc_start="", end="stopped" if self.quit == "stop" else "done")
            if self.role:
                cells.update(verdict=self.judge(), pid=0, proc_start="")
                try:                            # 남은 상자는 뒤의 감독이 다시 치운다(`sweep`)
                    if t.is_alive():
                        raise ar_box.BoxError("브랜치 가져오기가 안 끝났다")
                    put_away(self.sid)
                except Exception as e:  # noqa: BLE001
                    say(f"일꾼의 상자를 못 치웠다 — {type(e).__name__}: {e}")
                    cells["kept"] = f"치우지 못했다: {e}"
            with contextlib.suppress(KeyError):
                self.save(**cells)
        self.over.set()

    def judge(self):
        """일꾼의 마지막 턴이 어떻게 끝났나. 답의 글이 있는지는 부른 쪽이 기록에서 본다."""
        how, end = self.recorder.last_outcome, self.messages[-1] if self.messages else {}
        why, server = "", False
        if self.looped:
            why = self.looped
        elif how == "succeeded" and self.job_seen and self.quit != "idle":
            why = "뒤로 보낸 명령이 안 끝났는데 멈췄다"
        elif how == "failed":
            server = bool(self.relay.fault)
            why = self.relay.fault or "턴이 실패했다: " + (" ".join(str((end.get("error") or {}).get("message") or "까닭을 말하지 않았다").split())[:200])
        elif how != "succeeded":
            why = {"dead": "도는 중에 상자가 스스로 끝났다", "term": "도는 중에 감독이 멈춤 신호를 받았다"}.get(self.quit, "턴이 끊겼다")
        return {"ok": not why, "why": why, "server": server}

    def say_ended(self):
        """상자와 함께 끝날 명령을 기록에 말한다. 상자가 스스로 죽었으면 무엇이 돌았는지 알 길이 없다."""
        if self.quit in ("gone", "unheard") or self.child.poll() is not None:
            return
        seen = ar_box.commands(self.child.pid)
        if seen:                                # 방금 끊은 턴의 명령은 곧 사라진다
            time.sleep(0.5)
            seen = [text for p, text in ar_box.commands(self.child.pid).items() if p in seen]
        if seen:
            wait = f"뒤로 보낸 명령을 {JOB_MAX_SEC // 3600}시간 넘게 기다렸지만 끝나지 않았다. " if self.quit == "idle" and self.job_seen else ""
            self.tell(f"{wait}상자를 내리면서 돌고 있던 명령 {len(seen)}개를 끝냈다: {_few(seen, 3)}. 그 결과는 오지 않는다. 아직 필요하면 다시 시킨다.")

    def close_box(self):
        """표준입력을 닫아 곱게 끝낸다(bwrap 은 신호를 안으로 안 넘긴다). 안 끝나면 죽인다."""
        if self.child is not None:
            with contextlib.suppress(OSError):
                self.child.stdin.close()
            try:
                self.child.wait(BOX_STOP_SEC)
            except subprocess.TimeoutExpired:
                self.child.kill()
                self.child.wait()
            ar_box.drop_code(self.box)
        if self.relay is not None:
            self.relay.close()
        for r in (held := self.ledger.left() if self.ledger is not None else []):
            # 다시 적기 앞이다 — 적다가 죽어도 줄은 여기 남는다. 숫자와 곳, 모델만 적는다
            tokens = "/".join("-" if r[c] is None else str(r[c]) for c in ("tok_in", "tok_cached", "tok_out"))
            say(f"금액 장부에 아직 못 적은 줄 — {r['at']} {r['place']}/{r['model']} HTTP {r['code']} {r['sec']}초 "
                f"토큰(입력/캐시/출력) {tokens} 금액 {'모름' if r['usd'] is None else r['usd']}")
        if held:
            n = self.ledger.last(BOOK_SEC)
            say(f"금액 장부에 못 적었다 — 위의 {len(held)}줄 가운데 {n}줄" if n else "위의 줄을 금액 장부에 적었다")


class Late(Exception):
    """시한이나 차례를 놓쳐 하지 않았다."""


class Unsure(Exception):
    """글이 서버로 떠났는데 답을 못 들었다. 들어갔을 수도 있다."""


class _Release:
    def __init__(self, lock):
        self.close = lock.release


def _few(names, most):
    return ", ".join(names[:most]) + (f" 외 {len(names) - most}개" if len(names) > most else "")


def _left(q):
    return float(q["until"]) - time.monotonic()


def _ro():
    """잠깐만 기다리는 읽기 연결."""
    import tracker
    return contextlib.closing(tracker.connect_ro(busy=BRIEF_DB_SEC))


@contextlib.contextmanager
def _db():
    import tracker
    conn = tracker.connect()
    try:
        yield conn
    finally:
        conn.close()


# ---------------------------------------------------------------- 묵은 상자 치우기

def put_away(sid):
    """끝난 상자 하나를 치운다. 가져오지 못한 브랜치나 커밋하지 않은 것이 있으면 두고 까닭을 `kept` 와 로그에 적는다. 리뷰 일꾼의 것은 보지 않고
    버린다. 감독 자리(`ar_state.life`)를 쥔 쪽이 상자가 내려간 뒤에 부른다."""
    box, got, why = ar_box.load(sid), [], ""
    if (ar_state.read(sid).get("work") or {}).get("role") != "review":
        try:
            got = ar_box.fetch_back(box)
        except ar_box.BoxError as e:
            got = e.updated
        why = ar_box.leftover(box)
    if not why:
        ar_box.discard(sid)
    with ar_state.edit(sid) as s:
        s["kept"] = why
        s["branches"] = sorted({*(s.get("branches") or ()), *got})
    say(f"끝난 상자 {sid[:8]} 을 " + (f"두었다 — {why}. 자리는 {os.path.dirname(box.work)}" if why else "치웠다"))


HELD = object()                  # `_clear` — 감독 자리를 누가 쥐고 있어 손대지 않았다


def box_size(sid):
    """상자 폴더가 디스크에서 쥔 바이트. 링크는 따라가지 않고 하드링크는 한 번만 센다. 못 읽는 것은 빼고 센다."""
    top = ar_conf.root("box", sid)
    total, seen, todo = 0, set(), [top]
    while todo:
        try:
            with os.scandir(todo.pop()) as it:
                for e in it:
                    try:
                        st = e.stat(follow_symlinks=False)
                        is_dir = e.is_dir(follow_symlinks=False)
                    except OSError:             # 하나를 못 읽어도 나머지를 센다
                        continue
                    if is_dir:
                        todo.append(e.path)
                    if st.st_ino not in seen:
                        seen.add(st.st_ino)
                        total += st.st_blocks * 512
        except OSError:
            pass
    return total


def _due(s, edge):
    """끝났고, 그 시각이 `edge`(ms) 앞인가. 살아 있거나 이어 띄우는 중(`ar_state.holds`)이면 끝난 것이 아니다. 만들다 만 것은 시각을 보지 않는다."""
    return s is not None and (s["status_at"] <= edge or ar_state.abandoned(s)) and not ar_state.holds(s)


def _clear(sid, edge):
    """`edge` 앞에 끝난 상자 하나를 자리를 쥐고 다시 본 뒤 치운다. 날 패스와 상한 패스가 함께 쓴다.
    → 치운 상자의 바이트. 상자가 남았으면 `False`, 감독 자리를 누가 쥐고 있으면 `HELD`, 그 밖에 손대지 않았거나 치울 상자가 없었으면 None."""
    s = ar_state.read(sid)
    if not _due(s, edge) or (s["phase"] == "up" and not ar_box.remains(sid)):
        return None
    with ar_state.life(sid) as mine:
        if not mine:
            return HELD
        s = ar_state.read(sid)          # 그사이 이어 띄웠다 끝났을 수 있다
        if not _due(s, edge):
            return None
        had = ar_box.remains(sid)
        size = box_size(sid) if had else 0
        if s["phase"] == "boot":        # 띄우다 죽은 것이다. 모델이 한 일이 없다
            ar_box.discard(sid)
            ar_state.drop(sid)
        elif not ar_box.exists(sid):    # 지우다 만 것이다
            ar_box.discard(sid)
        else:
            put_away(sid)
        if ar_box.remains(sid):
            return False
        return size if had else None


def _pass(me):
    """`sweep` 의 몸. → (치운 상자 수, 비운 바이트, 못 살핀 상자 수, 상한을 못 맞췄나)."""
    now = ar_state.now_ms()
    gone, kept, failed = [], set(), set()

    def clear(sid, edge):
        try:
            got = _clear(sid, edge)
        except Exception as e:  # noqa: BLE001 — 하나가 걸려도 나머지를 본다
            failed.add(sid)
            say(f"상자 {sid[:8]} 을 못 살폈다 — {type(e).__name__}: {e}")
            return
        if got is False:
            kept.add(sid)
        elif got is not None and got is not HELD:
            gone.append(got)
        return got

    edge = now - ar_set.value("api.box_days") * 86400 * 1000
    for sid in ar_state.sids():
        if sid != me:
            clear(sid, edge)
    ended = []                          # (끝난 시각, sid, 바이트). 산 것, 잇는 중, 만드는 중, 감독 자리가 잡힌 것은 셈에 안 넣는다
    for sid in ar_state.sids():
        try:
            s = ar_state.read(sid)
            if s is None or s["phase"] == "boot" or ar_state.holds(s) or not ar_box.remains(sid):
                continue
            with ar_state.life(sid) as free:
                pass
            if free:
                ended.append((s["status_at"], sid, box_size(sid)))
        except Exception as e:  # noqa: BLE001
            failed.add(sid)
            say(f"상자 {sid[:8]} 의 크기를 못 쟀다 — {type(e).__name__}: {e}")
    over = sum(size for _, _, size in ended) - ar_set.value("api.box_gb") * 10 ** 9
    for _, sid, size in sorted(ended):
        if over <= 0:
            break
        if sid == me or sid in kept or sid in failed:     # 날 패스가 방금 본 것은 다시 보지 않는다
            continue
        got = clear(sid, now - MIN_SEC * 1000)
        if got is HELD or not ar_box.remains(sid):     # 잰 뒤에 누가 잡았으면 산 것이다. 덜 지우는 쪽으로 센다
            over -= size
    return len(gone), sum(gone), len(failed), over > 0


def _lock():
    """치우기 전용 자물쇠를 건 파일(닫으면 풀린다). 누가 치우는 중이면 None, 못 열거나 못 걸면 `OSError`."""
    ar_state.make_folder()
    f = open(ar_conf.root("sweep.lock"), "a")
    try:
        fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        f.close()
        return None
    except OSError:
        f.close()
        raise
    return f


def sweep(me=""):
    """끝난 상자를 치운다 → (치운 상자 수, 비운 바이트). 먼저 끝난 지 설정 `api.box_days` 가 지난 것을 치우고, 남은 끝난 상자를 모두 더한 크기가
    설정 `api.box_gb` 를 넘으면 오래전에 끝난 것부터 더 치운다. 끝난 지 `MIN_SEC` 이 안 된 것, 산 것, `me` 는 두 패스 모두 두고, 가져오지 못한
    브랜치나 커밋하지 않은 것이 있으면 두고 세션 파일의 `kept` 와 로그에 말한다. 기록과 세션 파일은 남긴다. 상자를 치운 세션은 이어 띄울 수 없다.
    만들다 만 것(`ar_state.abandoned`)은 기다리지 않고 치운다.

    치우기는 한 번에 하나다. 겹치면 합계를 저마다 세어 필요보다 더 치우므로, 누가 치우는 중이면 기다리지 않고 `(0, 0)` 으로 돌아온다. 자물쇠를
    못 열어도 치우지 않는다."""
    try:
        lock = _lock()
    except OSError as e:
        say(f"치우기 자물쇠를 못 열어 치우지 않았다 — {e}")
        return 0, 0
    if lock is None:
        return 0, 0
    with lock:
        return _pass(me)[:2]


def sweep_job():
    """배치 잡 `api-box-sweep` → `(ok, 한 줄)`. 못 살핀 상자가 있으면 ok 가 아니다."""
    import retention
    try:
        lock = _lock()
    except OSError as e:
        return False, f"치우기 자물쇠를 못 열어 치우지 않았다 — {e}"
    if lock is None:
        return True, "다른 회차가 치우는 중이라 건너뛴다"
    with lock:
        n, freed, failed, over = _pass("")
    said = f"끝난 API 상자 {n}개를 치워 {retention.fmt_bytes(freed)} 를 비웠다"
    said += f". {failed}개를 못 살폈다(로그)" if failed else ""
    return not failed, said + (". 남긴 상자 때문에 상한을 못 맞췄다" if over else "")


# ---------------------------------------------------------------- 띄우기

def _detach(log):
    """부른 쪽에서 떨어져 나온다. 표준출력(띄우는 쪽이 기다리는 줄)은 돌려주고, 나머지는 로그로 간다."""
    if os.fork():
        os._exit(0)                             # 부모가 콘솔이면 끝난 감독이 좀비로 남는다. 한 겹 더 떼어 놓는다
    os.setsid()
    os.chdir("/")
    out = os.dup(1)
    null = os.open(os.devnull, os.O_RDWR)
    err = os.open(log, os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600)
    for fd, to in ((null, 0), (err, 1), (err, 2)):
        os.dup2(fd, to)
    for fd in (null, err):
        os.close(fd)
    return out


def main(argv=None):
    sid = (argv or sys.argv[1:])[0]
    q = json.loads(sys.stdin.buffer.read())
    out = _detach(ar_state.path(sid, ".log"))

    def tell(ok, text):
        """띄운 쪽에 답한다 → 들을 쪽이 있었나."""
        try:
            os.write(out, json.dumps({"ok": ok, "out": text}, ensure_ascii=False).encode() + b"\n")
            return True
        except OSError:
            return False
        finally:
            os.close(out)
    with ar_state.life(sid, wait=15) as mine:
        if not mine:
            tell(False, ar_state.TAKEN)
            return 1
        sup = Supervisor(sid)
        sup.boot_sec = min(BOOT_SEC, q.get("boot_sec") or BOOT_SEC)
        if sup.role:
            threading.Thread(target=sup.mind, name="apirun-mind", daemon=True).start()
        try:
            sup.boot(q["prompt"], q["resume"])
        except Exception as e:  # noqa: BLE001
            if not isinstance(e, BootError):
                say(traceback.format_exc())
            sup.close_box()
            with contextlib.suppress(KeyError):
                sup.save(pid=0, proc_start="", status="idle", status_at=ar_state.now_ms())
            if not tell(False, str(e) or type(e).__name__) and not q["resume"]:     # 치울 쪽(`ar_driver._forget`)이 없다
                ar_box.discard(sid)
                ar_state.drop(sid)
            return 1
        heard = tell(True, "")
        if not heard and sup.role:              # 모델을 이미 불렀을 수 있다. 세션 파일을 남겨야 그 돈이 부른 세션에 붙는다
            sup.quit = "left"
        elif not heard and not q["resume"]:
            sup.quit = "unheard"
            sup.run()
            ar_box.discard(sid)
            ar_state.drop(sid)
            return 1

        def term(*_):
            sup.quit = sup.quit or "term"       # `wake.set()` 은 부르지 않는다. 이 스레드가 그 잠금을 쥔 순간이면 멎는다
        signal.signal(signal.SIGTERM, term)
        threading.Thread(target=sweep, args=(sid,), name="apirun-sweep", daemon=True).start()
        sup.run()
    time.sleep(0.05)                            # 멈추라고 한 쪽에 답이 나갈 틈
    return 0


if __name__ == "__main__":
    code = main()
    sys.stderr.flush()
    os._exit(code)                              # 데몬 스레드(가져오기, 받는 중인 부탁)를 기다리지 않는다
