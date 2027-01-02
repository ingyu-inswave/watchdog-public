"""공유 실행 코어. front-door(console 웹)가 *검증된* 명령만 넘긴다.
hard 게이트(confirm)는 front-door 책임 — dispatch는 resolve + 실행만 한다."""
import contextlib
import hashlib
import json
import os
import re
import sqlite3
import subprocess
import sys
import time
import uuid

import claude_run
import codeinbox
import config
import defaults
import driver
import errand
import hold
import ops
import owner
import peersock
import prompt_pieces
import transcript
import work


def resolve(name, params):
    """allowlist 조회 + 파라미터 검증. op dict 반환. KeyError(미등록)/ValueError(형식).

    동작 목록은 핵심 `ops` 하나다 — relay 셋과 플러그인이 등록한 것(⑧). 플러그인을 끈 프로세스에서는
    그 플러그인의 동작이 미등록이다(home 의 복구 다섯 등). 동작 함수 안에서 난 KeyError 는 `ops.get` 이
    다른 예외로 바꿔 올린다 — 「미등록」으로 접히지 않는다."""
    return ops.get(name, params)


def precheck(op):
    """op 의 실행 전 검사(spec `precheck`, 이슈 #20311) → 돌리면 안 되는 까닭(빈 글이면 돌려도 된다). 검사가 던지면
    「실행 전 검사 실패: …」 — 의심스러우면 돌리지 않는다."""
    fn = op.get("precheck")
    if not fn:
        return ""
    try:
        why = fn()
    except Exception as e:  # noqa: BLE001
        return f"실행 전 검사 실패: {e}"
    return str(why or "")


def run_op(op):
    """resolve된 op 실행. (요약, rc). call 은 함수(플러그인 동작, ⑧)면 부른다. 글자 call 은 옛 표
    (`CALLS`)의 꼴이라 이제 연결된 것이 없다 — 조용히 넘기지 않고 rc=1 「미연결 call」. argv=subprocess(shell=False)."""
    if "call" in op:
        call = op["call"]
        if callable(call):
            return call()
        return (f"미연결 call: {call}", 1)
    argv = op.get("argv")
    if not argv:
        return ("argv/call 없음", 1)
    p = subprocess.run(argv, capture_output=True, text=True, timeout=60)
    out = (p.stdout or p.stderr or f"(출력 없음, rc={p.returncode})")[:200]
    return (out, p.returncode)


def _merged_agents(claude, ended):
    """Claude 의 목록(`claude()`)에 다른 구동기의 행을 더한다(이슈 #20632). 다른 구동기가 실려 있고 설정 `driver.on` 에 claude 가
    없어도 등록부에 산 Claude 세션이 남아 있으면 `claude` 에 묻는다 — 도는 세션을 「없다」로 읽지 않는다. 그마저 없을 때만 부르지
    않는다. 구동기나 등록부에 못 물었으면 「없다」가 아니라 RuntimeError 다."""
    import sessguard        # 함수 안 — sessguard 가 이 모듈을 싣는다
    try:
        ask = not driver.others() or driver.CLAUDE in driver.enabled() or bool(sessguard._claude_rows())
        rows = claude() if ask else []
        return rows + [driver.agent_row(r) for r in driver.live_rows(ended=ended)]
    except (driver.DriverError, sessguard.RegistryError) as e:
        raise RuntimeError(f"agents 조회 실패: {e}") from e


def agents():
    """살아 있는 세션(대화형+백그라운드) 목록. claude_run.parse_agents 형태. 모든 구동기를 합친다(`_merged_agents`).
    다른 PC 의 세션(이슈 #20676)은 뒤에 서고 `pc`·`lost` 칸이 있다(`sessguard.far_agents`). 그 PC 가 닿지 않으면 빼지 않고 `lost` 다.

    **못 물어본 것을 '없다'로 접지 않는다** — rc≠0 이거나 출력이 JSON 배열이
    아니면 예외를 던진다. 여기서 조용히 빈 목록을 내면 살아 있는 세션이 전부
    '종료됨' 뱃지로 뒤집히고, 사람은 발사가 실패한 줄 안다(tmux 시절
    list_sessions 의 rc==255 계약과 같은 이유, 2R finding 2)."""
    import sessguard        # 함수 안 — sessguard 가 이 모듈을 싣는다
    rows = _merged_agents(_claude_agents, False)
    try:
        return rows + sessguard.far_agents(rows)
    except sessguard.RegistryError as e:
        raise RuntimeError(f"agents 조회 실패: {e}") from e


def _claude_agents():
    p = subprocess.run(claude_run.agents_argv(), capture_output=True, text=True,
                       timeout=15)
    out = p.stdout or ""
    if p.returncode != 0 or not out.lstrip().startswith("["):
        raise RuntimeError(
            f"agents 조회 실패(rc={p.returncode}): {(p.stderr or out).strip()[:200]}")
    return claude_run.parse_agents(out)


def agents_all():
    """`claude agents --json --all`(이슈 #746 P23) — 이어 띄우기가 bg id8 을
    sessionId 로 푸는 자리 하나뿐이다. **생존 판정에는 쓰지 않는다**(`agents()`
    문서 그대로 — 종료된 세션까지 수백 건 실린다). 못 물어본 것을 '없다'로
    접지 않는다(`agents()` 와 같은 계약). 여기서 이어 띄울 수 있는 세션을 찾는 자리라 다른 PC 의 것은 싣지 않는다."""
    return _merged_agents(_claude_agents_all, True)


def _claude_agents_all():
    p = subprocess.run(claude_run.agents_argv(include_ended=True),
                       capture_output=True, text=True, timeout=15)
    out = p.stdout or ""
    if p.returncode != 0 or not out.lstrip().startswith("["):
        raise RuntimeError(
            f"agents --all 조회 실패(rc={p.returncode}): {(p.stderr or out).strip()[:200]}")
    return claude_run.parse_agents(out)


def tmux_sessions():
    """전체 tmux 세션(`claude_run.parse_tmux_ls` 형태). **ssh 전송 자체가
    실패(rc==255)하면 예외를 던진다** — stdout 이 비어 파서가 그대로 빈 목록을
    내면, 살아 있는 세션이 "종료됨" 으로 뜨는 긍정 오류가 된다(agents 조회와
    같은 계약). rc==1 + 빈 stdout(tmux "no server running")은 예외로 올리지
    않는다 — 이건 진짜 빈 결과(세션이 실제로 없다)다.

    자동 정리(`batch.sweep_finished`)가 '사람이 붙어 있나' 를 재는 입력이기도
    하다 — 그래서 console 이 아니라 공유 실행 코어에 산다(console 은 batch 를
    import 하므로 반대 방향 import 는 순환이다)."""
    p = subprocess.run(claude_run.tmux_ls_argv(), capture_output=True,
                       text=True, timeout=10)
    if p.returncode == 255:
        raise RuntimeError(f"ssh 실패(rc=255): {(p.stderr or p.stdout).strip()}")
    return claude_run.parse_tmux_ls(p.stdout)


class Elsewhere(work.Refused):
    """닿지 않는 PC 의 세션이라 끄거나 잇거나 글을 넣지 않는다(이슈 #20676). 글은 `sessguard.away_why` 이고 `pc` 가 그 PC 다."""

    def __init__(self, pc, why):
        super().__init__(why)
        self.pc = pc


def _reach(pc):
    """`pc` 가 닿지 않으면 `Elsewhere` 를 던진다."""
    import sessguard            # 함수 안 — sessguard 가 이 모듈을 싣는다
    if why := sessguard.away_why(pc):
        raise Elsewhere(pc, why)


def _takes(pc, resume=""):
    """`pc` 가 그새 세션을 그만 받게 됐으면 `Elsewhere` 를 던진다. 프로세스를 새로 띄우는 일이 보내기 바로 앞에, **제 행이 선 뒤에** 부른다: 빼기의 끊기
    (`pcleave._cut`)는 DB 를 쥔 채 그런 행(`tracker.spawning_on`)을 세고 받는 일을 낮춘다. 행이 먼저면 빼기가 기다리고, 낮춘 것이 먼저면 여기서 보인다.
    그 이슈를 그새 옮긴 것(`pcmove.move_live`)도 같은 차례로 본다. `resume` 은 이어 띄울 세션의 번호다."""
    import sessguard            # 함수 안 — sessguard 가 이 모듈을 싣는다
    import tracker
    try:
        conn = tracker.connect()
        try:
            got = None if resume else conn.execute("SELECT issue_id FROM work WHERE id=?", (work.current_id(),)).fetchone()
            why = sessguard.no_more(conn, got and got[0], pc) or sessguard.moved_off(conn, pc, got and got[0], resume[:8])
        finally:
            conn.close()
    except (sessguard.RegistryError, sqlite3.Error, OSError) as e:
        raise errand.Refused("ledger", f"{pc} 가 세션을 받는지 못 읽었다") from e
    if why:
        raise Elsewhere(pc, why)


def _where(sid="", bg=""):
    """그 세션의 일을 어디서 하나 → 이 PC 면 빈 글, 닿는 PC 면 그 이름(`errand.call` 로 시킨다). 닿지 않는 PC 면 `Elsewhere`, 어느 PC 의 것인지
    못 읽었으면 까닭을 든 `work.Refused` 를 던진다. 처리기가 맨 앞에서 부른다."""
    import sessguard            # 함수 안 — sessguard 가 이 모듈을 싣는다
    try:
        pc = sessguard.elsewhere(sid, bg)
    except sessguard.RegistryError as e:
        raise work.Refused(f"어느 PC 의 세션인지 몰라 그대로 둔다 — {e}") from e
    _reach(pc)
    return pc


def _to(sid="", bg=""):
    """일의 값에 싣는 갈 곳과 부탁의 번호 `{"pc", "ask"}`, 이 PC 의 세션이면 `{}` — 했는지 모르는 행을 그 PC 에 물을 때 쓴다(`errand.ask_what`).
    갈 곳을 정하는 것은 처리기다(`_goes`). 못 읽었으면 빈 채로 두고 처리기가 거절한다."""
    import sessguard            # 함수 안 — sessguard 가 이 모듈을 싣는다
    try:
        pc = sessguard.elsewhere(sid, bg)
    except sessguard.RegistryError:
        return {}
    return _asked(pc)


def _asked(pc):
    return {"pc": pc, "ask": uuid.uuid4().hex} if pc else {}


def _goes(p, sid="", bg=""):
    """`_where` — 값에 적힌 PC 와 다르면 거절이다. 그 번호를 딴 PC 에 쓰면 나중에 적힌 PC 가 「안 했다」고 답한다."""
    pc = _where(sid, bg)
    if p.get("pc", pc) != pc:
        import repo_state       # 함수 안 — 조사 도우미만 쓴다
        raise work.Refused(f"세션이 그새 {p['pc']} 에서 {repo_state.josa(pc or '이 PC', '으로', '로')} 옮겨 갔다 — 하지 않았다")
    return pc


def ask_of(work_id, p):
    """일 한 행(번호와 값)이 다른 PC 에 보낸 부탁의 번호 — 값에 적힌 것이고, 안 적힌 행(늦춘 정지, 적을 때 PC 를 못 읽은 것)은 일의 번호에서
    나온다. 정산이 행만 보고 같은 번호로 묻는다."""
    return p.get("ask") or hashlib.sha256(f"work {int(work_id)} {json.dumps(p, sort_keys=True)}".encode()).hexdigest()[:32]


def _send(pc, name, p, args):
    """일 하나를 `pc` 에 시킨다. 됐는지 모르게 되면 정산(`errand.settle`)이 그 행으로 묻는다 — 물을 행을 못 남겼으면 안 보낸다."""
    n = work.current_id()
    try:
        if n is None:
            raise OSError("일의 행이 없다")
        errand._mark_used()
    except OSError as e:
        raise errand.Refused("ledger", "일 기록을 못 적었다") from e
    return errand.call(pc, name, args, id=ask_of(n, p))


TERMINAL_KEEP = "터미널에서 연 세션이라 여기서 끄지 않는다"


def stop_session(bg_id):
    """세션 종료. (멈췄나, 출력요약). 일 종류 `stop` 으로 `work` 를 지난다(이슈 #1153) — 몸통은
    그 세션의 구동기 `stop`, Claude 면 `_stop_now`(`_h_stop`)이고 다른 PC 의 세션이면 거기에 시킨다. 처리기가 거절하면(닿지 않는 PC 등)
    `(False, 까닭)` 이다. 껐는지 모르면 `subprocess.TimeoutExpired`(`errand.Unsure`)가 오른다."""
    try:
        return work.run("stop", {"bg_id": bg_id, **_to(bg=bg_id)})
    except work.Refused as e:
        return False, str(e)


def _stop_now(bg_id, here=False):
    """`stop_session` 의 몸통. (멈췄나, 출력요약).

    `claude stop` 은 **없는 id 에도 rc=0** 이고 "No job matching …" 을 낸다
    (실측) — rc 만 보면 안 멈춘 것을 멈췄다고 말한다. 출력까지 봐야 판정이다.

    **사람 터미널에 켜져 있는 세션은 끄지 않는다**(이슈 #20544). 화면의 끄기, 자동 정리, 이어달리기가 모두 이 자리를 지나므로 마지막
    막이를 여기 둔다. 등록부를 못 읽으면 터미널인지 모르니 끄지 않는다 — 나중에 다시 끄는 쪽이 싸다.
    다른 PC 의 세션은 처리기(`_h_stop`)가 앞에서 거기로 보낸다. `here` 면 이 PC 의 Claude 등록부만 읽는다 — DB 와 플러그인을 안 연다(`errand`)."""
    import sessguard            # 함수 안 — sessguard 가 이 모듈을 싣는다
    try:
        if sessguard.terminal_bg(bg_id, **({"registry": sessguard._claude_rows} if here else {})):
            return False, TERMINAL_KEEP
    except sessguard.RegistryError as e:
        return False, f"세션 등록부를 못 읽어 끄지 않았다 — {e}"
    p = subprocess.run(claude_run.stop_argv(bg_id), capture_output=True,
                       text=True, timeout=15)
    out = ((p.stdout or "") + (p.stderr or "")).strip()[:200]
    return (p.returncode == 0 and claude_run.stopped_ok(out)), out


# 이슈 발사의 seq 꼴 `i<번호>x<n>`·재해석 `i<번호>re<n>`·이정표 `i<번호>ms<n>` — 그 번호를 `work.issue_id` 로 싣고
# 담당 문턱(`_launch_gate`)에 넘긴다. 이 꼴이 아닌 발사는 부르는 쪽이 `issue_id=` 를 넘긴다(이슈 #2294 판 C 3.9).
_ISSUE_SEQ_RE = re.compile(r"^i(\d+)(?:x|re|ms)\d+$")


def _issue_of(seq):
    m = _ISSUE_SEQ_RE.match(str(seq))
    return int(m.group(1)) if m else None


def _launch_gate(iid):
    """담당 문턱(이슈 #2294 판 C 3.9, `teamsync.launch_check`) → (거절 사유, 넘겨받기). 사유가 빈 값이면 통과다.
    넘겨받기는 사람 발사가 담당을 나로 바꿔야 할 때만 인자 없는 함수(`teamsync.take_over`)고 아니면 None — 부르는
    쪽이 발사가 성공한 뒤에만 부른다(이월 결함 7). 이슈가 없거나 팀 번호대가 아니면(합류 안 한 콘솔 포함) `teamsync`
    를 싣지 않고 `("", None)` 이다. DB 는 여기서만 연다(이 모듈은 DB 를 안 들고 import 된다)."""
    if iid is None:
        return "", None
    import teamrange
    import tracker
    c = tracker.connect()
    try:
        team = teamrange.is_team_id(c, "issue", int(iid))
    finally:
        c.close()
    if not team:
        return "", None
    import teamsync
    why, old = teamsync.launch_check(int(iid))
    take = (lambda: teamsync.take_over(int(iid), old)) if (not why and old is not None) else None
    return why, take


def _take_over(take):
    """발사가 성공한 뒤의 넘겨받기 — 실패해도 발사 결과는 그대로 돌려준다(저널에 한 줄)."""
    if take is None:
        return
    try:
        take()
    except Exception as e:
        print(f"[dispatch] 담당 넘겨받기 실패(발사는 됐다): {e!r}", file=sys.stderr, flush=True)


NOT_NOW = ("away", "late", "closing", "thread", "version")       # 잠깐 뒤면 될 거절(`errand`) — 배포 뒤 코드를 맞추는 몇 초가 흔하다


NOT_HERE = ("ledger", "rival")      # 보내기 전에 관제소가 스스로 물러난 것 — 역시 다음 차례에 다시 한다


class PutOff(tuple):
    """다른 PC 가 지금은 못 받아 안 띄운 `run_claude` 의 답 — 모양은 `(이름, 2, "refused: …")` 그대로다. 저절로 띄우는 자리는 다음 차례에 다시 한다.
    `why` 는 관제소가 스스로 물러난(`NOT_HERE`) 까닭이고, 빈 글이면 그 PC 가 못 받은 것이다. `code` 는 거절의 이름이다(닿지 않으면 `away`)."""
    why, code = "", "away"


def _loop():
    """이 PC 의 발사가 지날 자기 다리의 이름, 껐거나 지금 못 받으면 빈 글."""
    import mirror
    import pclink
    if not pclink.loopback_errand():
        return ""
    row = next((r for r in pclink.links() if r["name"] == mirror.LOOP), None)
    road = (row or {}).get("errand")
    return mirror.LOOP if row and row["alive"] and row["state"] == pclink.LINKED and isinstance(road, dict) and road.get("up") is True else ""


def _namesakes(pc, name):
    """띄우기 앞에 그 PC(자기 다리면 이 PC)의 산 목록에 이미 있는, 같은 이름의 세션 번호들. 못 읽으면 None. 떴는지 모르게 되면 정산이 이것 말고
    새로 보이는 것을 찾는다(`errand._seen`) — 두 PC 의 시계를 견주지 않는다."""
    import mirror
    import sessguard
    try:
        rows = sessguard.registry_rows() if name else ()
    except sessguard.RegistryError:
        return None
    return sorted({r["bg"] for r in rows if r["name"] == name and r.get("pc", "") == ("" if pc == mirror.LOOP else pc)})


def _held(name, why):
    """관제소가 멈춰 있어 안 띄운 답. 저절로 띄우는 자리는 풀린 뒤의 차례에 다시 한다."""
    res = PutOff((name, 2, f"refused: {why}"))
    res.why, res.code = why, "hold"
    return res


class Launched(tuple):
    """받은 모델이나 effort 를 구동기가 안 받아 바꿔 띄운 발사의 `run_claude` 결과. 모양은 `(이름, rc, 출력)` 그대로고, `used` 는
    바뀐 칸의 실제 값(`model`·`effort`, effort 없이 띄웠으면 ''), `note` 는 사람에게 보일 한 줄이다 — 아무도 안 고른 값
    (`driver.chosen`)만 바꿨으면 ''다. 읽는 곳은 `replaced`."""
    used, note = {}, ""


def replaced(res):
    """`run_claude` 결과 → `(실제로 쓴 값, 한 줄)`. 바꾼 것이 없으면 `({}, "")`. 적는 자리는 한 줄이 아니라 `used` 를 본다."""
    return getattr(res, "used", {}), getattr(res, "note", "")


def swapped(name, asked, fitted, issue_id=None, picked=None):
    """구동기 `name` 이 받은 값 `asked` 대신 `fitted`(둘 다 (model, effort))를 쓴다 → `(바뀐 칸의 실제 값, 한 줄)`. 빈 칸을
    구동기가 채운 것은 바꾼 것이 아니다. 한 줄은 사람이나 이슈가 고른 값을 바꿨을 때만 선다 — `picked` 가 None 이면 세션
    발사 기본과 견주고(`driver.chosen`), 값을 제 설정 칸에서 읽은 부름은 사람이 고른 칸 이름(`model`·`effort`)을 준다."""
    def chose(key, value):
        return key in picked if picked is not None else driver.chosen(key, value, issue_id)
    (model, effort), (got_model, got_effort) = asked, fitted
    used, notes = {}, []
    if model and got_model != model:
        used["model"] = got_model
        if chose("model", model):
            notes.append(f"{driver.LABELS[name]} 구동기에 없는 모델이라 {got_model} 모델로 띄웠다(고른 값 {model})")
    if effort and got_effort != effort:
        used["effort"] = got_effort or ""
        if chose("effort", effort):
            ro = "으로" if got_effort == "medium" else "로"
            did = f"{got_effort} {ro} 낮춰" if got_effort else "effort 지정 없이"
            notes.append(f"{got_model or '이'} 모델이 안 받는 effort 라 {did} 띄웠다(고른 값 {effort})")
    return used, " · ".join(notes)


def _launches(iid, after=None):
    """그 이슈의 가장 새 띄우기 일 번호. `after` 를 주면 그 뒤에 선 띄우기(거절·실패는 뺀다)가 있나. 못 읽으면 `errand.Refused("ledger")`."""
    import tracker
    of = "FROM work WHERE issue_id=? AND kind IN ('launch','session')"
    try:
        conn = tracker.connect()
        try:
            if after is None:
                return conn.execute(f"SELECT COALESCE(MAX(id),0) {of}", (iid,)).fetchone()[0]
            return conn.execute(f"SELECT 1 {of} AND id>? AND state NOT IN ('refused','failed') LIMIT 1", (iid, after)).fetchone() is not None
        finally:
            conn.close()
    except (sqlite3.Error, OSError) as e:
        raise errand.Refused("ledger", "일 기록을 못 읽었다") from e


LEAD_SEC = 20        # 띄우기 앞에서 기준 브랜치를 맞추는 데 쓰는 전체 시간. 배치 차례(3분)와 머지 큐의 잠금이 이 뒤에 선다


SHARE_SEC = 8        # 그 뒤 함께 쓰는 저장소(`~/.claude`)까지 맞추는 데 쓰는 시간. 다하면 못 맞춘 채 띄운다


class _NoBase(errand.Refused):
    """띄울 PC 의 기준 브랜치를 못 맞춘 채 물러난 것. 까닭을 줄에 그대로 세운다 — PC 는 닿는데 창구만 막힌 때 「닿지 않는다」로 읽히지 않게.
    `cause` 는 맞추기가 진 거절의 이름이다."""
    cause = "away"


def _lead(pc, cwd):
    """띄우기 직전에 `cwd` 의 저장소의 기준 브랜치를 그 PC 에서 집의 것과 같게 한다(`gather.lead`) → 못 맞춘 까닭, 맞췄거나 저장소가 없는 자리면 빈 글.
    PC 나 창구가 지금 안 닿거나 `LEAD_SEC` 안에 못 맞추면 `errand.Refused("away")` 다. 그 밖의 까닭(손댄 것이 있다, 갈라졌다)으로는 안 막는다."""
    import farside
    import gather
    import repos
    import tracker
    try:
        conn = tracker.connect()
        try:
            at = conn.execute("SELECT repo_key, local_path FROM executor_repo JOIN repo ON repo.key=repo_key"
                              " WHERE enabled=1 AND executor_id IN ('local', ?)", (pc,)).fetchall()
        finally:
            conn.close()
    except (sqlite3.Error, OSError) as e:
        raise errand.Refused("ledger", "등록 저장소를 못 읽었다") from e
    key = repos.longest_match(cwd, [tuple(r) for r in at])
    if not key:
        return ""
    try:
        return gather.lead(key, pc, sec=LEAD_SEC)
    except OSError as e:                # 잠금 파일도 못 열었다(디스크가 찼다) — 아직 아무것도 안 보냈다
        raise _NoBase("away", f"{pc} 의 {key} 기준 브랜치를 지금 못 맞춘다: {e}") from None
    except farside.Trouble as e:
        if e.code == "busy" or e.code in NOT_NOW:
            no = _NoBase("away", f"{pc} 의 {key} 기준 브랜치를 지금 못 맞춘다: {e.why}")
            no.cause = e.code
            raise no from None
        return e.why


def _tell_behind(iid, pc, why):
    """기준 브랜치가 뒤진 채 띄웠다는 한 줄 — 저널, 이슈가 있으면 그 로그."""
    if not why:
        return
    text = f"[기준 브랜치] {pc} 의 기준 브랜치를 집의 것과 못 맞춘 채 띄웠다 — {why}"
    print(f"[dispatch] {text}", file=sys.stderr, flush=True)
    if iid is None:
        return
    import tracker
    with contextlib.suppress(sqlite3.Error, OSError):       # 세션은 이미 떴다
        conn = tracker.connect()
        try:
            tracker.add_log(conn, iid, text)
        finally:
            conn.close()


def _lease(name):
    """Claude 밖의 구동기는 띄우기 전에 저장소를 떠 온다. 기본 임대(60초)를 넘기면 도는 발사가 `uncertain` 으로 적힌다."""
    return {} if name == driver.CLAUDE else {"lease_sec": 900}


SHOW_SEC = 3                # 다른 PC 에 띄운 세션이 거울에 서기를 기다리는 상한. 보통 1초 안이다


def until_seen(pc, bg):
    """`pc` 에서 방금 뜬 세션이 산 목록에 설 때까지 잠깐 기다린다. 새로 띄운 쪽은 회차를 적은 **뒤에** 부른다 — 기다리다 죽어도 이슈의 세션으로 남는다. 부른 화면은 곧바로 목록을 새로 물어 8초를 기억한다(`console.live_agents`) — 서기 전에
    물으면 그동안 새 세션이 목록에 없고 거기 보낸 글이 「이 이슈의 세션이 아니다」로 거절된다. 안 서도 띄운 것은 띄운 것이다 → 선 세션의 번호 전체, 안 섰으면 빈 글."""
    import sessguard            # 함수 안 — sessguard 가 이 모듈을 싣는다
    until = time.monotonic() + SHOW_SEC
    with contextlib.suppress(sessguard.RegistryError):
        while bg:
            if hit := next((r for r, _more, _job in sessguard._mirrored([pc]) if r["bg"] == bg or r["sid"][:8] == bg), None):
                return hit["sid"]
            if time.monotonic() >= until:
                break
            time.sleep(0.05)
    return ""


def run_claude(prompt, seq, cwd="~", model=None, once=False, display="",
               effort=None, skip_perms=False, perm_mode=None, kind=None, issue_id=None, picked=None, ctx_max=None, pc="", tie=None,
               heir=None, placed=False, allow=None, agent=None, sid=None, shut=None):
    """세션 발사. (이름, rc, 출력요약). `work` 를 지난다(이슈 #1153) — 몸통은 고른 구동기(`driver.pick`)의 `start`, Claude 면
    `_launch_now`. 구동기를 둘 다 켰으면 `model` 이 구동기를 정한다. 구동기를 못 고르면 `(label, 2, "refused: <사유>")` 다. Claude 밖의 구동기면 페이로드에 `driver` 를 싣고
    모델과 노력을 그 구동기의 목록에 맞춘다(`driver.fit`). 고른 값을 바꿔 띄웠으면 결과가 `Launched` 다 — 세션의 모델·effort 를
    적는 자리는 `replaced` 로 실제 값을 받는다.
    이름은 실제 `claude --name`(display, 비면 wrapper 라벨 `subexec-*` — `claude_run.build_argv`, 이슈 #1994)이고
    호출부가 세션 행(`tmux` 칸)에 적는다. 원장의 `via` 도 같은 값이다(`_h_launch`).
    `prompt` 의 기계 자리표시(`{wd_bin}` 따위)는 처리기가 실행 직전에 채운다. 처리기가 거절하면
    (`work.Refused`) `(label, 2, "refused: <사유>")` 다.

    `kind` 가 None 이면 `once` 일 때 `oneshot`, 아니면 `launch` 다. 배치 발사만 `session` 을 준다.
    페이로드는 몸통의 인자 사전 그대로다(프롬프트 전문 포함). `picked` 는 싣지 않는다 — 바꿔 띄운 말을 할지 가르는
    데만 쓴다(`swapped`).

    `ctx_max`(컨텍스트 상한 %)를 주면 페이로드에 실려 그 세션의 끊을 선이 된다(이슈 #20692, `_launch_now`). 안 주면 세션이
    설정 기본값(`subbrake` 가 낸 파일)을 읽는다. Claude 훅이 읽는 값이라 다른 구동기에는 싣지 않는다.
    `heir`(이어받을 것, `driver` 의 `start`)는 거꾸로 Claude 가 아닐 때만 싣고, Claude 로 뜨게 되면 거절이다.

    `pc`(이슈 #20676, `launch_place` 의 둘째 값)를 주면 그 PC 에 시킨다. 값에 `pc` 와 부탁의 번호 `ask` 가 실리고, 떴는지 모르면
    `errand.Unsure` 가 오르며 행은 정산(`errand.settle`)이 푼다. `tie` 는 그때 세션을 이슈에 붙이는 데 쓸 칸(`issues.bind_settled`)이라 작업자에는 안
    보낸다. 띄우기 앞에 있던 같은 이름의 세션도 거기 적는다(`before`). 안 보낸 것을 알면 결과가 `PutOff` 다. Claude 세션만이다. `tie` 가 있는 이 PC 의 발사는 `[pc] loopback_errand` 가 켜져 있으면 자기 다리를 지난다 — 그 세션은 이 PC 의 것으로 적힌다.

    이슈의 한 번짜리(`once`)는 관제소 PC 가 세션을 안 받으면(`pcpick.hub_only`) `pc` 를 안 줘도 세션 PC 로 간다(`_once_places` — 자리와 PC 를 짝으로 다시 고르니
    그때는 `cwd` 를 안 쓴다). 안 했다는 것을 아는 PC 는 넘기고, 했는지 모르면 `errand.Unsure` 가 그대로 오른다. 부르는 쪽이 한 번짜리에 `pc` 를 주면 거절이다 — `placed` 는
    그 PC 를 여기서 고른 때만 선다.

    `allow`(이슈 #20743)는 `once` 세션에 열어 줄 허용 규칙의 목록이다(`claude_run.build_argv`). Claude 에만 싣는다 — 다른 구동기는 한
    번짜리의 도구 요청을 스스로 승인한다. 자리표시(`{wd_bin}`·`{wd_home}`)로 적은 규칙은 발사문처럼 띄우는 PC 가 제 경로로 채운다
    (`prompt_pieces.fill_rules`, 이슈 #20771). 이 PC 의 경로로 적은 규칙은 다른 PC 로 가는 발사에 주면 거절이다.

    `agent`·`sid`(이슈 #20731)는 `once` 세션의 에이전트 정의와 미리 정한 세션 번호다(`claude_run.build_argv`). Claude 의 정의라 다른 구동기로
    뜰 발사와 다른 PC 로 가는 발사에 주면 거절이다.

    `shut`(이슈 #20792)은 `once` 세션을 `allow` 의 규칙 안에 가두고 그 폴더들만 여는 목록이다(`claude_run.build_argv`). 남의 글을 읽는 세션이
    쓴다. Claude 의 플래그라 다른 구동기로 뜰 발사에 주면 거절이다 — 다른 구동기로도 뜨는 자리는 `shut_for` 로 준다. 다른 PC 로 가는 발사에는 어느
    PC 에서나 뜻이 같은 폴더(`prompt_pieces.far_dirs`)만 준다.

    **담당 문턱**(이슈 #2294 판 C 3.9) — 이슈는 `issue_id`, 없으면 seq 꼴(`_issue_of`)이다. 팀 이슈이고 담당이 내가
    아니면(사람 발사 표지 안이면 넘겨받는다) 발사 없이 `(label, 2, "refused: <사유>")` 다. 사람 발사가 넘겨받는
    담당은 발사가 성공한 뒤(rc 0)에 쓴다(이월 결함 7) — 실패·거절된 발사는 담당을 바꾸지 않는다."""
    if kind is None:
        kind = "oneshot" if once else "launch"
    if once and not pc and issue_id is not None and _far_maybe():
        res = None
        with driver.choosing(int(issue_id), model or "-"):
            places = _once_places(issue_id)
        for at, there in places:
            res = run_claude(prompt, seq, at, model, True, display, effort, skip_perms, perm_mode, kind, issue_id, picked, pc=there, placed=True,
                             allow=allow, agent=agent, sid=sid, shut=shut)
            if not isinstance(res, PutOff) or res.code == "hold":
                break
        if res is not None:
            return res
    pc = "" if pc == CONSOLE_PC else pc
    if work.current_id() is None and (said := hold.why()):          # 첨부를 놓기 앞이다. 확실한 확인은 `work.run` 이 행을 적은 뒤에 한다
        return _held(display or claude_run.session_name(seq, prompt), hold.refusal(said))
    iid = issue_id if issue_id is not None else _issue_of(seq)
    why, take = _launch_gate(iid)
    if why:
        return (display or claude_run.session_name(seq, prompt), 2, f"refused: {why}")
    payload = {"prompt": prompt, "seq": seq, "cwd": cwd, "model": model, "once": once,
               "display": display, "effort": effort, "skip_perms": skip_perms,
               "perm_mode": perm_mode}
    behind = ""
    try:
        name = driver.pick(model=model or "-")
        if no := driver.issue_refusal(name, None, iid):
            raise driver.Refused(no)
        if heir and name == driver.CLAUDE:
            raise driver.Refused("이어받을 브랜치가 있는 발사는 Claude 로 띄우지 않는다")
        payload["model"], payload["effort"] = driver.fit(name, model, effort)
        if name != driver.CLAUDE:
            if agent:
                raise driver.Refused(f"에이전트 {agent} 는 Claude 로만 띄운다")
            if shut is not None:
                raise driver.Refused("가둔 세션은 Claude 로만 띄운다")
            payload.update(driver=name, **({"heir": list(heir)} if heir else {}))
        else:
            payload.update({"ctx_max": int(ctx_max)} if ctx_max else {}, **({"allow": list(allow)} if allow else {}),
                           **({"agent": agent, "sid": sid} if agent else {}), **({"shut": list(shut)} if shut is not None else {}))
        own = allow and not prompt_pieces.far_rules(allow)
        if pc and (own or agent or shut is not None and not prompt_pieces.far_dirs(shut)):
            raise work.Refused(f"{pc} 에는 이 PC 의 {'허용 규칙을' if own else '에이전트를' if agent else '가둘 폴더를'} 보내지 않는다")
        if pc and (name != driver.CLAUDE or once and not placed):
            raise work.Refused(f"{pc} 에는 {'한 번짜리 실행을 보내지 않는다' if once else 'Claude 세션만 띄운다'}")
        if pc:                          # 첨부 절의 `curl` 줄은 놓인 자리가 된다 — 못 놓으면 안 띄운다
            import issue_file
            mark = _launches(iid) if iid and not once else 0
            payload["prompt"] = issue_file.far_prompt(pc, prompt)
        if pc and not once:             # 한 번짜리는 이슈 글만 읽는다 — 기준 브랜치도 겹친 띄우기도 안 본다
            import gather
            behind = ", ".join(filter(None, (_lead(pc, cwd), gather.share(pc, sec=SHARE_SEC))))
            # 놓는 동안에는 띄우는 중이라는 기록이 없어 다른 프로세스의 가드가 지나간다 — 그새 선 띄우기가 있으면 물러선다
            if iid and _launches(iid, after=mark):
                raise errand.Refused("rival", "첨부를 놓는 사이 같은 이슈를 띄운 일이 있다")
        to = pc or (_loop() if tie is not None and name == driver.CLAUDE and not once else "")
        before = _namesakes(to, display) if to else None
        if before is not None:
            payload |= {**_asked(to), "tie": {**(tie or {}), "before": before}}
        elif pc:
            raise errand.Refused("ledger", "산 목록을 못 읽었다")
        try:
            res = work.run(kind, payload, issue_id=iid, **_lease(name))
        except errand.Unsure:
            _tell_behind(iid, pc, behind)
            raise
    except (Elsewhere, errand.Refused) as e:
        off = once or isinstance(e, Elsewhere) or e.code in NOT_NOW + NOT_HERE
        res = (PutOff if off else tuple)((display or claude_run.session_name(seq, prompt), 2, f"refused: {e}"))
        if off and not isinstance(e, Elsewhere):
            res.code = getattr(e, "cause", e.code)
        if off and not isinstance(e, Elsewhere) and (e.code in NOT_HERE or isinstance(e, _NoBase)):
            import sessguard    # 함수 안 — sessguard 가 이 모듈을 싣는다
            res.why = f"{e.reason} —{sessguard.WAIT_TAIL}"
        return res
    except work.Held as e:
        return _held(display or claude_run.session_name(seq, prompt), str(e))
    except (driver.Refused, work.Refused) as e:
        # 거절(채우지 않은 자리표시 따위)은 지금 있는 실패 꼴로 접는다 — 발사는 일어나지 않았다.
        # 이름은 발사가 됐다면 붙었을 `claude --name`(display, 비면 wrapper 라벨 — `build_argv` 와 같다, 이슈 #1994).
        return (display or claude_run.session_name(seq, prompt), 2, f"refused: {e}")
    if res[1] == 0:
        _tell_behind(iid, pc, behind)
        _take_over(take)
        used, note = swapped(name, (model, effort), (payload["model"], payload["effort"]), iid, picked)
        if used:
            res = Launched(res)
            res.used, res.note = used, note
    return res


def shut_for(model, *dirs):
    """`run_claude(shut=…)` 에 줄 값 — 그 모델이 Claude 로 뜰 때만 가둔다(이슈 #20882). 다른 구동기는 가둘 길이 없어 하던 대로 뜬다. 어느 구동기인지
    못 정하면 가두는 쪽이다 — 그 발사는 `run_claude` 가 같은 까닭으로 거절한다."""
    try:
        name = driver.pick(model=model or "-")
    except driver.Refused:
        name = driver.CLAUDE
    return list(dirs) if name == driver.CLAUDE else None


def instance_env():
    """이름 있는 벌의 세션 env(이슈 #20204 판 3, 설계서 2.3) — 기본 벌(`config.INSTANCE == ""`)이면 None.

    `WATCHDOG_HOME` 은 이 벌 뿌리, `WATCHDOG_TREE` 는 세션 발사문이 부르는 관제소 트리(`config.CLI_ROOT` 를 편 자리)다.
    트리를 `WD_DIR` 로 두지 않는 까닭 — 배포 사본에는 `bin/watchdog` 이 없어 `wdtree._is_tree` 가 그 자리를 거절한다.
    값은 부를 때마다 읽는다(뿌리는 `WATCHDOG_HOME` 을 그때 읽는다)."""
    if not config.INSTANCE:
        return None
    return {"WATCHDOG_HOME": config.wdhome.root(),
            "WATCHDOG_TREE": os.path.realpath(os.path.expanduser(config.CLI_ROOT))}


CTX_ENV = "ESQ_CTX_BUDGET"      # 세션이 끊을 선(토큰) — claude-home 훅 `context-budget-guard` 와 플러그인 `lib/ctx.py` 가 읽는다


def _launch_now(prompt, seq, cwd="~", model=None, once=False, display="",
                effort=None, skip_perms=False, perm_mode=None, extra_env=None, ctx_max=None, allow=None, agent=None, sid=None,
                shut=None):
    """`run_claude` 의 몸통 — 세션 발사 디스패치(ssh 또는 로컬 셸 — claude_run.SSH). (이름, rc, 출력요약).
    이름은 `build_argv` 가 돌려준 실제 `claude --name`(display, 비면 wrapper 라벨, 이슈 #1994).

    출력요약은 그냥 로그가 아니다 — bg 모드에선 여기서 발사된 세션의 **id 가
    실려 온다**(`backgrounded · <id8> · …`). 호출자가 `claude_run.parse_bg_id`
    로 뽑아 DB 에 기록하고, 그 id 로 상태·종료를 다룬다. 그래서 절단 폭(200)을
    줄이면 안 된다 — id 는 첫 줄이지만 wrapper 가 앞에 무엇을 더 낼지는 이쪽
    계약이 아니다(그 줄만 정규식으로 찾는다). effort·skip_perms·perm_mode 는
    build_argv 로 그대로 넘긴다(이슈 #45·#197 — 검증은 그쪽 몫). `extra_env` 는 세션 env 를 래퍼의 열 번째
    자리로 싣는다 — `run_claude` 는 주지 않는다. `ctx_max`(%)는 토큰으로 바꿔 그 env 의 `CTX_ENV` 로 싣는다(이슈 #20692). 저장된
    settings 에 남아 이어 띄우기와 `handoff-relay` 의 다음 세대도 같은 선을 쓴다. once 는 한 턴이라 싣지 않는다. `allow` 는 거꾸로
    once 에만 싣는 허용 규칙이고(이슈 #20743) `agent`·`sid`(이슈 #20731)와 `shut`(이슈 #20792)도 once 에만 간다.

    이름 있는 벌의 bg 발사는 `instance_env()` 를 `extra_env` 에 합친다(이슈 #20204 판 3 — 호출자가 준 값이 이긴다).
    페이로드가 아니라 여기서 합쳐 일 기록에 env 가 남지 않는다. once(콘솔 env 를 그대로 물려받는다)와 이어 띄우기
    (`_resume_now`, 저장된 settings 가 잇는다)는 받지 않는다. 기본 벌은 argv 가 지금과 같다."""
    inst = None if once else instance_env()
    if inst is not None:
        extra_env = {**inst, **(extra_env or {})}
    if ctx_max and not once:
        extra_env = {CTX_ENV: str(defaults.ctx_tokens(ctx_max)), **(extra_env or {})}
    argv, name = claude_run.build_argv(prompt, seq, cwd, model=model, once=once,
                                       display=display, effort=effort,
                                       skip_perms=skip_perms,
                                       perm_mode=perm_mode, extra_env=extra_env, allow=allow, agent=agent, sid=sid, shut=shut)
    p = subprocess.run(argv, capture_output=True, text=True, timeout=20)
    out = (p.stdout or p.stderr)[:200]
    # 회의록·메모 발사는 반환값을 안 본다(302 설계) — rc 실패가 여기 말고는
    # 어디에도 안 남아 wrapper rc=2 고착(2026-08-15)을 두 번이나 못 봤다.
    # 저널(stderr)에 한 줄은 남긴다.
    if p.returncode != 0:
        print(f"[dispatch] run_claude 실패 rc={p.returncode} {name}: {out}",
              file=sys.stderr, flush=True)
    return (name, p.returncode, out)


class NotSure(tuple):
    """글이 들어갔는지 모르는 이어 띄우기의 결과(`driver.Unsure`). 모양은 `resume_claude` 의 `(False, 까닭)` 그대로다 — 저절로 다시 하는 쪽만
    `isinstance` 로 가른다."""


class Awake(tuple):
    """이으려던 세션이 이미 돌고 있어 아무것도 안 한 `resume_claude` 의 답 — 모양은 `(False, 까닭)` 그대로다. 실은 글은 안 들어갔고 그 세션에 바로
    보내면 된다."""


class Shut(tuple):
    """이으려던 세션의 PC 가 지금은 못 받아(`NOT_NOW`·`NOT_HERE`) 안 띄운 `resume_claude` 의 답(이슈 #20676) — 모양은 `(False, 까닭)` 그대로다. 길이 열리면 다시 한다."""


class Turn(Shut):
    """같은 이슈의 다른 띄우기나 이어 띄우기에 차례를 내준 `resume_claude` 의 답(이슈 #20676) — 글은 안 들어갔다. 보통 몇 초 뒤에 풀린다."""


def resume_claude(session_id, prompt, cwd, *, issue_id=None, raw=False):
    """멈춘 세션 이어 띄우기. (ok, 출력요약). 일 종류 `resume` 으로 `work` 를 지난다(이슈 #1153) —
    몸통과 그 계약은 `_resume_now`. 처리기가 거절하면(채우지 않은 자리표시) `(False, "refused: <사유>")`.
    `issue_id` 를 주면 발사와 같은 담당 문턱을 지난다(이슈 #2294 판 C 3.9) — 거절은 `(False, "refused: <사유>")`.
    사람 발사가 넘겨받는 담당은 발사가 성공한 뒤에 쓴다(이월 결함 7) — 실패·거절된 발사는 담당을 바꾸지 않는다.
    그 세션의 구동기(`driver.for_resume`)가 Claude 가 아니면 페이로드에 `driver` 를 싣는다. 구동기를 못 정하면 거절이다.
    다른 PC 의 세션이면 거기서 잇고, 닿지 않는 PC 면 `(False, sessguard.away_why 의 글)` 이고 `Shut` 이다. 이어 띄웠는지 모르면
    `subprocess.TimeoutExpired`(`errand.Unsure`)가 오른다. 그 PC 에서 이미 돌고 있으면 `Awake` 다. 다른 구동기의 세션에서 글이 들어갔는지
    모르면 `NotSure` 다. 다른 PC 가 있으면 그 세션의 이슈마다 띄우기 잠금을 쥔 채 가드를 다시 묻고(`sessguard.wake_alone`), 기다리면 풀리는
    까닭에 물러섰으면 `Turn` 이다. `raw` 면 글의 자리표시를 채우지 않는다 — 사람이 고른 코드가 든 글이다."""
    if work.current_id() is None and (said := hold.why()):
        return Shut((False, f"refused: {hold.refusal(said)}"))
    why, take = _launch_gate(issue_id)
    if why:
        return (False, f"refused: {why}")
    payload = {"session_id": session_id, "prompt": prompt, "cwd": cwd, **({"raw": True} if raw else {}), **_to(sid=session_id)}
    try:
        name = driver.for_resume(session_id)
        if name != driver.CLAUDE:
            payload["driver"] = name
        if payload.get("pc"):
            import issue_file
            payload["prompt"] = issue_file.place(payload["pc"], prompt)
        import sessguard            # 함수 안 — sessguard 가 이 모듈을 싣는다
        held, res = sessguard.wake_alone(session_id, lambda: work.run("resume", payload, **_lease(name)), once=name == driver.CLAUDE and not payload.get("pc"))
    except Elsewhere as e:
        return Shut((False, str(e)))
    except work.Held as e:
        return Shut((False, f"refused: {e}"))
    except driver.Unsure as e:
        return NotSure((False, str(e)))
    except (driver.Refused, driver.DriverError, work.Refused) as e:
        if isinstance(e, errand.Refused) and e.code == "busy":
            return Awake((False, str(e)))
        if isinstance(e, errand.Refused) and e.code in NOT_NOW + NOT_HERE:
            return Shut((False, f"refused: {e}"))
        return (False, f"refused: {e}")
    if held:
        if payload.get("pc") and (why := sessguard.away_why(payload["pc"])):       # 차례가 아니라 그 세션의 PC 가 막혔다 — 처리기가 거절할 때와 같은 답이다
            return Shut((False, why))
        kind = Awake if held == sessguard.RUNS_WHY else Turn if sessguard.waits(held) else tuple
        return kind((False, held if kind is not tuple else f"refused: {held}"))
    if res[0]:
        _take_over(take)
        if payload.get("pc"):
            until_seen(payload["pc"], session_id[:8])
    return res


def _job_dir_exists(id8):
    """그 id8 의 잡 폴더가 `jobs/` 나 보관 자리에 있나 — 있으면 CLI 가 저장한 옵션이 있는 세션이다."""
    path = claude_run.job_here(id8, "state.json")
    return bool(path) and os.path.isdir(os.path.dirname(path))


def _resume_now(session_id, prompt, cwd, here=False):
    """`resume_claude` 의 몸통 — 멈춘 세션 이어 띄우기(이슈 #746 P23 — 스파이크 Task 3 (g) 실측). (ok, 출력요약).

    `run_claude` 과 같은 발사 경로(`build_argv` → ssh → subexec-claude-run)를
    타지만 인자는 `resume=session_id`·`cwd` 뿐이다(예외 하나 — 기록은 있고 잡 폴더가 없는 세션의 첫 이어 띄우기는
    `extra_env` 도 준다, 아래 본문) — model·effort·perm_mode·
    skip_perms 는 **일부러 안 준다**: 스파이크가 3번 재서 확인했다 — 짧은 8자
    id 는 대화형 "Resume session" 선택 창에서 영영 멈추고, 거기에 아무 플래그든
    하나만 더 있어도(`--dangerously-skip-permissions` 단독조차) 저장된 옵션
    대신 그 값이 이겨 **새 id 의 사본**이 뜬다(옛 세션 앞 우편은 그 사본에
    안 닿는다). 그래서 세션 자신의 저장된 권한 모드를 그대로 믿는다.

    `cwd` 는 **필수**다(판정 P50, 기본값 없음) — 예전엔 `build_argv` 의 기본
    `cwd="~"` 로 떨어졌는데, CLI 2.1.281 은 `~`(홈 디렉토리)를 세션마다 한
    번만 믿는 미신뢰 폴더로 쳐서 `--bg` 자체를 rc=1 「Workspace not
    trusted…」로 거절한다(실측). 이어 띄우는 세션은 반드시 **제가 시작한
    폴더**에서 이어져야 한다 — 호출부(`codesend.send`)가 이미 `claude agents
    --json --all` 행에서 그 폴더를 골라 넘긴다. `build_argv` 가 `RESUME_CWD_RE`
    로 형식을 한 번 더 잠근다(판정 P52 — 이 값도 ssh 경계를 넘는 외부 입력이다).

    `session_id` 는 호출부(`codesend.send`)가 이미 전체 UUID 로 풀어 온
    값이어야 한다 — `build_argv(resume=)` 가 8자 id 를 ValueError 로 거절한다.

    **원장 기록은 발사의 `parse_bg_id` 길을 안 거친다**(판정 P41 —
    재리뷰 M8 이 잡았다: resume 출력엔 `backgrounded · <id> · …` 줄이 없어(새
    bg id 를 발급받는 게 아니다) `parse_bg_id` 가 늘 빈 문자열을 내 그 경로로는
    영원히 no-op 이었다). 대신 `parse_woke_id`(스파이크 실측 문구 「woke
    session <id8> with its saved options (…)」)로 깨운 세션의 id8 을 직접 뽑는다.

    **판정 P43(T8 리뷰 W4)이 P41 의 `or session_id[:8]` 폴백을 걷어낸다.**
    `~/bin/subexec-claude-run` 은 배포 스크립트가 아니라 대상 머신에 미리 깔아
    둔 **사본**이다 — 옛 사본은 resume 슬롯을 통째로 무시하고 `$HOME` 에 이
    프롬프트를 든 **새** 세션을 rc=0 으로 띄운다(woke 줄이 안 나온다). 그
    rc=0 을 성공으로 접으면(옛 폴백이 그랬다) 원장엔 엉뚱한 id 가 남고 우편은
    옛 세션 밑에 멈춰 있고, 그 새 세션은 받지도 못할 우편을 가리키는 프롬프트를
    쥔 채 떠돈다. 그래서 **성공은 둘뿐이다**(두 스트림을 합쳐서, 자르지 않고 찾는다 — CLI 가 그 줄을 어느 쪽에 낼지는
    계약이 아니다): `parse_woke_id(stdout+stderr) == session_id[:8]` 이거나, 그 줄이 없고 `parse_bg_id` 가 같은 id8 인
    것(끝난 터미널 세션은 「woke session」 없이 `backgrounded · <같은 id8>` 만 낸다, 이슈 #20544 실측 F6). 번호가
    다르면 전부 실패고, 출력에 `parse_bg_id` 가 잡는 `backgrounded · <id> · …` 줄(옛 사본이 띄운 그 고아
    세션)이 있으면 그 id 를 돌려줘 기록 몫이 `_record_bg_id(id, "resume-stray")` 로
    원장에 남겨 자동 정리가 거둬 가게 한다 — **여기서 그 세션을 멈추지는 않는다**(정리
    정책은 sweep 몫이다).

    `(ok, 출력요약, 깨운 id8, 고아 id8)` 을 돌려준다 — 뒤 둘은 성공일 때 `woke`, 고아가
    떴을 때 `stray` 이고 나머지는 빈 값이다. DB 를 열지 않는다 — 원장 기록은 기록 몫 `_rec_resume` 이
    한다(이슈 #1159). `here` 는 `claude_run.unarchive` 의 것이다."""
    # 보관 자리로 옮긴 잡이면 되돌린다(이슈 #2134) — `--resume` 은 `jobs/<id8>` 의 저장된 잡 상태를 읽는다. 없으면 새 id 의
    # 사본이 뜬다. 앞 조회(`coord`·`sessionchat`·`/code`)가 이미 되돌렸어도 한 번 더 — 이어 띄우기의 마지막 길목이다.
    claude_run.unarchive(session_id[:8], **({"here": True} if here else {}))
    # 설정은 저장된 옵션이 없는 세션의 첫 이어 띄우기에만 싣는다(이슈 #20544 — 관제소 밖 터미널 세션). 있는 세션에
    # 플래그를 주면 사본이 뜬다. 그래서 되돌린 **뒤에** 잡 폴더(`jobs/`·보관 자리)를 본다 — 보관에서 막 나온 세션은 있는 쪽이다.
    first = bool(transcript.path_here(session_id)) and not _job_dir_exists(session_id[:8])
    argv, _name = claude_run.build_argv(prompt, int(time.time()), cwd=cwd, resume=session_id,
                                        extra_env=(instance_env() or {}) if first else None)
    p = subprocess.run(argv, capture_output=True, text=True, timeout=20)
    out = ((p.stdout or "") + (p.stderr or "")).strip()
    if p.returncode != 0:
        head = out[:200]
        print(f"[dispatch] resume_claude 실패 rc={p.returncode} {session_id}: {head}",
              file=sys.stderr, flush=True)
        return (False, head, "", "")
    want = session_id[:8]
    woke = claude_run.parse_woke_id(out)
    if woke == want:
        return (True, out[:200], woke, "")
    head = out[:200]
    stray = claude_run.parse_bg_id(out)
    if not woke and stray == want:        # 끝난 터미널 세션: 「woke session」 줄 없이 같은 번호의 `backgrounded` 만 난다
        return (True, head, want, "")
    if stray:
        msg = (f"「woke session {want}」 확인 줄이 없다 — ~/bin/subexec-claude-run "
               f"이 옛 사본일 수 있다(대신 고아 세션 {stray} 이 떴다): {head}")
    else:
        msg = (f"「woke session {want}」 확인 줄이 없다 — ~/bin/subexec-claude-run "
               f"이 옛 사본일 수 있다: {head}")
    return (False, msg, "", stray)


def _record_bg_id(bg, via, driver="", pc=""):
    """id8 을 원장(`tracker.bg_launch`)에 남긴다 — 기록 실패가 발사 자체를
    실패로 만들면 안 된다(세션은 이미 떴다). 기록 몫 `_rec_launch`(새로 뜬 bg)와
    `_rec_resume`(이어 띄운 세션, 판정 P41)이 공유한다 — **원장에 쓰는 자리는 여기
    하나다**. `driver` 는 띄운 구동기 이름이고 빈 값이 Claude 다. `pc` 는 뜬 PC 이고 빈 값이 관제소 PC 다.

    `tracker.bg_launch_add` 는 멱등이다(`INSERT OR IGNORE`) — 이미 있는 id 를
    다시 적어도 안전하다(이어 띄우기가 원래 발사 때 이미 기록된 id 를 다시
    낼 수 있다).

    제 접속을 연다 — 장부 쓰기가 죽어도 원장 한 줄은 남아야 한다(`work._record_own_conn`
    과 같은 판단). tracker 는 **지연 import** 다: 이 모듈은 실행 코어라 DB 를 안 들고
    import 된다."""
    if not bg:
        return
    try:
        import tracker
        conn = tracker.connect()
        try:
            tracker.bg_launch_add(conn, bg, via=via, driver=driver, pc=pc)
        finally:
            conn.close()
    except Exception as e:                                  # noqa: BLE001
        # 조용히 잃지는 않는다 — 이 한 줄이 없으면 "왜 그 세션은 안 닫혔나" 를
        # 나중에 되짚을 근거가 아무 데도 없다(systemd 유닛이라 stderr=journal).
        print(f"[dispatch] 발사 원장 기록 실패({bg}): {e}",
              file=sys.stderr, flush=True)


def post_chat(sock, text, *, timeout=peersock.TIMEOUT_S):
    """산 세션 소켓에 글 한 줄(`peersock.post` 와 같은 반환·같은 예외). 일 종류 `chat` 으로 `work` 를
    지난다(이슈 #1153). 처리기가 거절하면(`work.Refused`) `peersock.PeerError("refused: <사유>")` 로
    접는다 — 부르는 쪽은 지금 있는 소켓 실패 갈래를 그대로 탄다. 들어갔는지 모르면 `peersock.Unsure` 다. 소켓 주인이 다른 구동기면 그 `send` 로 간다(`_h_chat`).
    다른 PC 의 소켓 글(`peersock.far`)이면 거기에 시킨다."""
    try:
        pc = peersock.split(sock)[0]
        if pc:                          # 글이 가리키는 첨부를 먼저 놓는다 — 못 놓으면 안 넣는다(`refused:`)
            import issue_file
            text = issue_file.place(pc, text)
        return work.run("chat", {"sock": sock, "text": text, "timeout": timeout, **_asked(pc)})
    except work.Refused as e:
        raise peersock.PeerError(f"refused: {e}") from e
    except errand.Unsure as e:
        raise peersock.Unsure(str(e)) from e


def post_code_mail(sid, full, short, meta):
    """세션 우편함에 코드 조각 우편 한 통(`codeinbox.post` 와 같은 반환 — msg id). 일 종류 `code_mail`
    로 `work` 를 지난다(이슈 #1153). 다른 PC 의 세션이면 그 PC 의 우편함이고, 넣었는지 모르면 `subprocess.TimeoutExpired`(`errand.Unsure`)다.
    우편은 Claude 의 훅이 배달하므로, 다른 구동기의 세션이면 우편함 대신 `full` 을 그 세션에 바로 넣고 빈 글을 돌려준다(이슈 #20643). 못 넣으면
    `peersock.PeerError`, 들어갔는지 모르면 `peersock.Unsure` 다."""
    payload = {"sid": sid, "full": full, "short": short, "meta": meta, **_to(sid=sid)}
    return work.run("code_mail", payload)


STOP_DELAY_SEC = 120        # 늦춘 멈춤 — `bin/issue-close` 가 마지막 보고를 마칠 시간(열린 결정 4)
IDLE_POLL_SEC = 15          # 턴 끝 기다림(`idle_by`)의 다시 보기 간격 — 콘솔 대기 일 고리(`console.LOCAL_QUEUE_SEC`)와 같다
WAKING_BUSY = "이미 이어 띄우는 중이다 — 잠시 뒤 다시 보내라"


CONSOLE_PC = "-"            # 폼의 `pc` 칸에서 「관제소 PC 를 골랐다」 — PC 이름일 수 없는 글자다. 빈 칸은 안 고른 것이다
AUTO_PC = "*"               # 같은 칸에서 「저절로 고른다」 — 빈 칸과 뜻이 같고, 누른 때의 자리로 간다


def pick_pc(conn, text, iid):
    """폼이 보낸 `pc` 글 → 사람이 고른 PC(None 은 안 골랐다, 빈 글은 관제소 PC). 모르는 이름이거나 세션을 안 받는 PC 면 `repos.NoLaunchRepo` 다.
    이슈 `iid` 가 안 골라도 거기에 뜰 PC 면 고른 것이 아니라 그대로다(`_place_pc`) — 빼 두거나 세션을 안 받게 바꾼 PC 는 새 일을 안 받지만, 앞 회차가
    거기서 돌았으면 하던 일이다."""
    import pcs
    import repos
    from repo_state import josa
    if text in ("", AUTO_PC):
        return None
    if text == CONSOLE_PC:
        return ""
    if _home_of(conn, iid) == text:
        return text
    row = pcs.get(conn, text) if re.fullmatch(r"[a-z0-9][a-z0-9-]{0,23}", text) else None
    if row is None:
        raise repos.NoLaunchRepo(f"{josa(text[:24], '은', '는')} 등록된 PC 가 아니다")
    if row["ssh"] == "local":           # 등록 표에도 있는 관제소 PC
        return ""
    if row["jobs"] != "session":
        raise repos.NoLaunchRepo(f"{josa(text, '은', '는')} 세션을 받는 PC 가 아니다")
    if pcs.is_off(row, time.time()):
        raise repos.NoLaunchRepo(f"{josa(text, '은', '는')} 지금 빼 둔 PC 다")
    return text


def _home_of(conn, iid):
    """안 고르면 이슈 `iid` 가 뜰 PC(`sessguard.launch_pc`). 못 읽으면 None."""
    import sessguard            # 함수 안 — `_place_pc` 와 같다
    try:
        return sessguard.launch_pc(conn, iid)
    except sessguard.RegistryError:
        return None


def _unread(e):
    """어느 PC 에 띄울지 못 읽은 것의 거절. DB 가 잠깐 잠긴 것이면 저절로 띄우는 길이 다음 차례를 기다린다."""
    import repos
    import sessguard            # 함수 안 — `_place_pc` 와 같다
    text = f"어느 PC 에 띄울지 못 읽었다 — {e}"
    return repos.FarUnready(text, "어느 PC 에 띄울지 지금 못 읽어" + sessguard.WAIT_TAIL) if sessguard.busy(e) else repos.PcUnread(text)


def _place_pc(conn, issue_id, kind, pick):
    """세션을 띄울 다른 PC, 관제소 PC 면 빈 글(`sessguard.launch_spot`). 한 번짜리 도우미는 늘 관제소 PC 이고, 이슈 조정자는 관제소 PC 가 세션을 안 받을 때만(`pcpick.hub_only`) 다른 PC 로 간다. 닿지 않거나 저절로
    띄우는데 자리가 없으면 `repos.FarUnready` — 관제소 PC 로 떨어지지 않는다."""
    import repos
    import tracker
    import sessguard            # 함수 안 — sessguard 가 이 모듈을 싣는다
    if kind == "oneshot" or pick == CONSOLE_PC or issue_id is None and not pick:
        return ""                                   # 이슈의 한 번짜리가 세션 PC 로 가는 길은 `_once_places` 다
    try:
        spot = sessguard.launch_spot(conn, issue_id, pick)
    except (sessguard.RegistryError, sqlite3.Error) as e:
        if isinstance(e, sqlite3.Error) and not sessguard.busy(e):
            raise
        raise _unread(e) from e
    if spot.held:
        raise repos.FarUnready(spot.held)
    pc = spot.pc
    if pc and issue_id is not None:
        import coord
        import pcpick
        if coord.is_coord(tracker.get(conn, issue_id)) and not pcpick.hub_only(conn):
            return ""
    if why := sessguard.away_why(pc):
        try:
            gone = sessguard.unlisted(conn, pc) and sessguard.unlisted_why(pc)
        except sessguard.RegistryError as e:
            raise _unread(e) from e
        raise repos.FarUnready(gone or why, gone or sessguard.wait_why(pc))
    try:
        hold = sessguard.leaving_hold(conn, issue_id, pc)
    except sessguard.RegistryError as e:
        raise _unread(e) from e
    if hold:
        raise repos.FarUnready(hold)
    return pc


@driver.asks_issue
def launch_place(conn, issue_id=None, *, repo=None, kind="launch", pc=None):
    """(cwd, PC) — 세션을 띄울 자리(이슈 #1159 결함 D1). 둘째 값은 다른 PC 의 이름이고 관제소 PC 면 빈 글이다 — `run_claude(pc=)` 에 그대로 준다
    (이슈 #20676). 차례는 사람이 고른 `pc`(`pick_pc`), 앞 회차가 돈 PC, 자리가 남은 PC(`pcpick`)이고 `_place_pc` 가 고른다. cwd 는 그 PC 의 묶음(`repos.launch_cwd`)이다.
    그 PC 가 닿지 않거나, 폴더를 아직 모르거나, 자리가 없으면 `repos.FarUnready`. 묶음이 없으면 `repos.NoLaunchRepo`(글이 곧 사유). 이슈 없는 발사는
    `repo` 로 저장소를 밝히고, 안 밝히면 중립 작업 폴더다.

    이슈를 주면 먼저 답이 온 저장소 카드를 받는다(`repos.apply_repo_answer` — 재개를 거치지 않고 다시 띄우는 길). 그래도 「안 정함」
    (`repos.UndecidedRepo`)이면 `kind` 가 가른다(이슈 #20179 판 2 작업 2):

    - `auto` — 사람 없는 발사. 저장소를 묻는 카드를 올리고(열린 카드가 있으면 그것) `asked` 가 선 `UndecidedRepo` 를 낸다. 새로 올렸으면
      그 카드의 폰 알림 한 통을 보낸다 — 부르는 쪽은 실패 글·알림을 따로 내지 않는다. 사람이 그 카드에 저장소를 고르지 않고 답한
      이슈는 다시 묻지 않는다 — 「사람이 띄울 판」 표식을 세우고 그 카드 번호를 `asked` 로 낸다(`repos.keep_stop`, 이슈 #20596). 고를 보기가 없으면 카드 없이 보통의
      `NoLaunchRepo`(`repos.NO_ASK_OPTS`)다 — 발사 자리 거절 갈래가 받는다.
    - `neutral` — 사람이 누른 조수 시작(이슈 #20914). 저장소를 안 정한 옛 조수는 중립 작업 폴더에서 뜬다 — 꼬리표는 그대로다.
    - `oneshot` — 1회성 도우미(재해석·판 짜기)는 이슈 글만 읽고 관제소 CLI 를 부르니 중립 작업 폴더에서 뜬다(갈림길 1). 관제소 PC 가 세션을 안 받으면
      앞 회차의 PC 와 상관없이 지금 받는 세션 PC 다.
    - 그 밖(`launch` — 사람이 누른 띄우기)은 카드 없이 「저장소를 먼저 고른다」(`repos.PICK_FIRST`, 갈림길 2)."""
    import repos
    if issue_id is not None:
        try:
            repos.apply_repo_answer(conn, issue_id)
        except repos.NoLaunchRepo:
            if kind != "oneshot":          # 1회성 도우미는 꼬리표를 못 달아도 아래에서 그 자리(안 정함이면 중립 폴더)로 뜬다
                raise
        if kind == "oneshot" and pc != CONSOLE_PC and (places := _once_in(conn, issue_id)):
            return places[0]
    at = _place_pc(conn, issue_id, kind, pc)
    try:
        return repos.launch_cwd(conn, issue_id, repo=repo, executor_id=at or "local"), at
    except repos.UndecidedRepo:
        if kind == "oneshot":
            return repos.launch_path(conn, repos.NO_REPO), ""
        if kind == "neutral":
            return repos.launch_path(conn, repos.NO_REPO, executor_id=at or "local"), at
        if kind != "auto":
            raise repos.UndecidedRepo(repos.PICK_FIRST) from None
    kept = repos.keep_stop(conn, issue_id)
    if kept is not None:
        raise repos.UndecidedRepo(repos.kept_text(issue_id, kept["seq"]), asked=kept["id"])
    did, seq, new = repos.ask_repo(conn, issue_id)
    if new:
        _notify_ask(conn, issue_id, did)
    raise repos.UndecidedRepo(repos.asked_text(issue_id, seq), asked=did)


def _once_in(conn, iid):
    """이슈 `iid` 의 한 번짜리가 뜰 세션 PC 의 `[(cwd, PC)]` — 고르는 차례다. 관제소 PC 가 세션을 받으면 빈 목록이고, 받을 곳이 하나도 없으면 `repos.FarUnready` 다."""
    import pcpick
    import repos
    import sessguard            # 함수 안 — `_place_pc` 와 같다
    try:
        key = repos.repo_key_for(conn, iid) or repos.NO_REPO
        got = pcpick.short_pcs(conn, key)
    except sessguard.RegistryError as e:
        raise _unread(e) from e
    if got is None:
        return []
    if not got[0]:
        raise repos.FarUnready(got[1])
    return [(repos.launch_path(conn, key, executor_id=pc), pc) for pc in got[0]]


def _once_places(iid):
    """`_once_in` — 연결이 없는 `run_claude` 용."""
    import repos
    import tracker
    try:
        conn = tracker.connect()
        try:
            return _once_in(conn, iid)
        finally:
            conn.close()
    except (sqlite3.Error, OSError) as e:
        raise repos.NoLaunchRepo(f"등록 표를 못 읽었다 — {e or e.__class__.__name__}") from e


def _notify_ask(conn, iid, did):
    """새 저장소 카드의 폰 알림 한 통 — 세션이 올린 결정과 같은 길(`batch.push_new_decision`). 실패는 삼킨다(재알림은 batch tick)."""
    import repos
    import tracker
    try:
        import batch     # 지연 import — batch 가 dispatch 를 싣는다
        row = tracker.get(conn, iid)
        batch.push_new_decision(iid, did, f"🧭 결정 필요: #{iid} {row['title'] if row else ''}".strip(), repos.ASK_BG)
    except Exception:  # noqa: BLE001 — 알림은 카드의 부가 기능
        pass


def _far_maybe():
    import pcpick               # 함수 안 — sessguard 를 싣는다
    return pcpick.others()


def _free_pc(conn, repo):
    """이슈 없는 세션이 뜰 다른 PC, 관제소 PC 면 빈 글(`pcpick.session_pc`). 세션을 안 받는 관제소 PC 인데 받을 곳이 없으면 `repos.FarUnready`."""
    import pcpick
    import repos
    import sessguard            # 함수 안 — `_place_pc` 와 같다
    try:
        spot = pcpick.session_pc(conn, repo or repos.NO_REPO)
    except sessguard.RegistryError as e:
        raise _unread(e) from e
    if spot.hold:
        raise repos.FarUnready(spot.hold)
    return spot.pc


def launch_place_open(issue_id=None, *, repo=None, kind="launch", pc=None):
    """`launch_place` — 연결이 없는 호출 자리용(`repos.launch_cwd_open` 과 같은 꼴). DB 를 못 열거나 읽지 못하면 `NoLaunchRepo` 다.
    `pc` 는 이슈 없는 발사가 뜰 다른 PC(배치의 `where=home`)이고 빈 글이면 관제소 PC 다. 안 주면 관제소 PC 이되, 관제소 PC 가 세션을 안 받으면 세션 PC
    가운데서 고른다(`_free_pc`)."""
    import sqlite3

    import repos
    import tracker
    if issue_id is None and not pc and (pc is not None or kind == "oneshot" or not _far_maybe()):
        return repos.launch_cwd_open(None, repo=repo), ""
    try:
        conn = tracker.connect()
        try:
            if issue_id is None and pc is None:
                pc = _free_pc(conn, repo)
            return launch_place(conn, issue_id, repo=repo, kind=kind, pc=pc or None)
        finally:
            conn.close()
    except (sqlite3.Error, OSError) as e:
        raise repos.NoLaunchRepo(f"등록 표를 못 읽었다 — {e or e.__class__.__name__}") from e


def schedule_stop(conn, bg_id, *, issue_id=None, delay=STOP_DELAY_SEC, if_alive="", idle_by=""):
    """늦춘 멈춤(열린 결정 4, 하위 설계 2 의 6절) — `stop` 일을 `not_before = 지금 + delay` 로 넣고 일 번호를 돌려준다.
    내장 실행기(`local`)의 일이다 — 콘솔의 대기 일 고리(`work.run_queued`)가 때가 되면 처리기를 부른다.
    `if_alive`(이어달리기의 새 세대 id8, 이슈 #1159 Task 12)를 주면 처리기가 그 세션이 살아 있을 때만 멈춘다.
    `idle_by`(`work._now` 꼴 시각, 이슈 #2117)를 주면 그 시각 전에는 옛 세션이 턴을 끝냈을 때만 멈추고, 아직 일하면
    `IDLE_POLL_SEC` 뒤 다시 본다 — 그 시각이 지나면 조건 없이 멈춘다."""
    payload = {"bg_id": bg_id, **({"if_alive": if_alive} if if_alive else {}),
               **({"idle_by": idle_by} if idle_by else {})}
    return work.enqueue(conn, "stop", payload, executor_id=work.LOCAL_EXECUTOR, issue_id=issue_id,
                        not_before=work._now(delay))


# ------------------------------------------------------------------ work 처리기(이슈 #1153)
# 처리기(기계 몫)는 DB 를 열지 않고 잰 값만 결과에 싣는다. 원장·탐침 값 쓰기는 기록 몫(`_rec_*`,
# `work.register(record=)`)이 한다(이슈 #1159) — `work.run` 은 처리기 바로 뒤 같은 자리에서 기록 몫을 부른다.
# 처리기는 몸통을 **부르는 시점에** 이름으로 찾는다 — 테스트가 `dispatch._launch_now` 따위를 갈아
# 끼운다. 발사·재개·대화 처리기는 내보내기 앞에서 기계 자리표시를 채운다(`_fill`) — 페이로드(콘솔이
# 보낸 글)는 채우지 않은 그대로 남는다. 다른 PC 의 세션이면(이슈 #20676) 채우지 않은 글을 그 PC 에 시키고(`errand.call`) 거기서 채운다.

def _fill(text, vals=None):
    """실행 직전 채우기 — 값은 `vals`, 없으면 `paths()`. 남은 자리표시는 `work.Refused`(행 `refused`)."""
    try:
        return prompt_pieces.fill_machine(text, vals)
    except ValueError as e:
        raise work.Refused(str(e)) from e


def _fill_rules(rules):
    try:
        return prompt_pieces.fill_rules(rules)
    except ValueError as e:
        raise work.Refused(str(e)) from e


def _driver_of(p):
    """페이로드의 `driver` 칸(Claude 가 아닐 때만 있다) → 구동기 객체. 여기서 없으면 일을 거절한다."""
    try:
        return driver.get(p.get("driver") or driver.CLAUDE)
    except driver.Refused as e:
        raise work.Refused(str(e)) from e


def _driver_tag(p):
    """결과에 싣는 구동기 칸 — Claude 면 없다. 기록 몫이 원장에 옮겨 적는다."""
    return {"driver": p["driver"]} if p.get("driver") else {}


def _pc_tag(pc=""):
    """결과에 싣는 뜬 PC 칸 — DB 의 `pc` 칸과 같은 뜻이라 관제소 PC 면 없고, 작업자 PC 에서 띄운 것이면 그 PC 의 이름이다."""
    pc = pc or owner.pc_name()
    return {"pc": pc} if pc else {}


def _born(result):
    """원장에 옮겨 적을 결과의 두 칸(`_driver_tag`·`_pc_tag`)."""
    return {k: result[k] for k in ("driver", "pc") if result.get(k)}


def _h_launch(p):
    """발사 셋(`launch`·`session`·`oneshot`). 결과 `{"rc","out","id8","via"}` — `id8` 은 발사 출력의
    `backgrounded · <id8>` 줄(once 면 빈 값), `via` 는 세션 이름(원장의 `via` 칸). Claude 가 아닌 구동기의 `out` 앞에는 같은
    꼴의 줄을 붙인다 — 부르는 쪽이 모두 `parse_bg_id(out)` 로 id 를 뽑는다. 결과에 `driver` 와 `pc`(`_pc_tag`)도 싣는다. 값에 `pc` 가 있으면 채우지
    않은 발사문을 거기에 시킨다. 자기 다리(`mirror.LOOP`)가 거절하면 안 한 것이라 여기서 띄운다. 그때는 행에서 다리의 칸을 **먼저** 지운다 — 남은 채
    띄우다 모르게 되면 정산이 다리에 묻고 「하지 않았다」로 읽는다. 지운 뒤 띄우기 전에 죽은 행은 다리 없이 띄우다 죽은 행과 같다."""
    if p.get("pc"):
        import mirror
        loop, mine = p["pc"] == mirror.LOOP, ("pc", "ask", "tie")
        if not p.get("once") and work.current_id() is not None and work.rival() is not False:      # 가드를 함께 지난 다른 프로세스가 먼저 섰다
            raise errand.Refused("rival", "같은 이슈를 먼저 띄우는 일이 있다")
        try:
            if not loop:
                _reach(p["pc"])
                _takes(p["pc"])
            got = _send(p["pc"], "launch", p, {k: v for k, v in p.items() if k not in mine})
        except errand.Refused as e:
            if not loop:
                raise
            print(f"[dispatch] 자기 다리가 발사를 거절해 바로 띄운다({e.code})", file=sys.stderr, flush=True)
            if not work.strip(mine):
                raise errand.Refused("ledger", "일 기록을 못 고쳤다") from e
            p = {k: v for k, v in p.items() if k not in mine}
        else:
            return ((got["via"], got["rc"], got["out"]), "done" if got["rc"] == 0 else "failed", {**got, **_pc_tag("" if loop else p["pc"])})
    d = _driver_of(p)
    kw = dict(p, prompt=_fill(p["prompt"]))
    if p.get("allow"):
        kw["allow"] = _fill_rules(p["allow"])
    if p.get("shut"):
        kw["shut"] = [_fill(d) for d in p["shut"]]
    kw.pop("driver", None)
    label, rc, out, id8 = d.start(**kw)
    if d.NAME != driver.CLAUDE:
        if rc == 0 and id8:
            out = f"backgrounded · {id8} · {label}\n{out}"
        out = out[:200]
    return ((label, rc, out), "done" if rc == 0 else "failed",
            {"rc": rc, "out": out, "id8": id8, "via": label, **_driver_tag(p), **_pc_tag()})


def _h_resume(p):
    """이어 띄우기. 결과 `{"ok","out","id8","stray"}` — `_resume_now` 의 깨운 id8 과 고아 id8(다른 구동기면 `driver`, 관제소 PC 밖에서 떴으면 `pc` 도).
    다른 PC 의 세션이면 거기서 잇는다 — 여기서 띄우면 같은 세션이 둘이 되거나 기록 없이 뜬다."""
    pc = _goes(p, sid=p["session_id"])
    if pc and p.get("driver"):
        raise work.Refused(f"{pc} 에서는 Claude 세션만 이어 띄운다")
    if pc:
        if "pc" not in p:           # 적을 때 PC 를 못 읽었다 — 어디로 가는지가 행에 있어야 빼기가 센다
            cells = {"pc": pc, "ask": ask_of(work.current_id() or 0, p)}
            if not work.put(cells):
                raise errand.Refused("ledger", "일 기록을 못 고쳤다")
            p = {**p, **cells}
        _takes(pc, resume=p["session_id"])
        got = _send(pc, "resume", p, {k: p[k] for k in ("session_id", "prompt", "cwd")})
        ok, out, woke, stray = got["ok"], got["out"], got["id8"], got["stray"]
    else:
        ok, out, woke, stray = _driver_of(p).resume(p["session_id"], p["prompt"] if p.get("raw") else _fill(p["prompt"]), p["cwd"])
    return ((ok, out), ("done" if ok else "failed"),
            {"ok": ok, "out": out, "id8": woke, "stray": stray, **_driver_tag(p), **_pc_tag(pc)})


def _h_stop(p):
    """멈춤. `if_alive` 가 있으면(이어달리기의 늦춘 정지) 그 새 세대가 이 머신 `claude agents` 목록에 살아 있을 때만
    멈춘다 — 없으면 거절(`refused`, 옛 relay 의 STOP-SKIPPED)이고, 목록을 못 읽으면 예외(`failed`)다. 옛 세션을 끄고
    새 세션이 없는 상태가 이어달리기가 만들 수 있는 최악의 사고다.

    멈추는 손은 그 세션의 구동기(`driver.owner`)이고 아무도 제 것이라 하지 않으면 `_stop_now` 다. 주인을 못 물으면
    멈추지 않은 것으로 끝낸다.

    `idle_by`(이슈 #2117)가 아직 안 왔는데 옛 세션이 목록에서 일하는 중(`status` 가 idle 이 아님)이면 멈추지 않고
    `held` 로 `IDLE_POLL_SEC` 뒤 같은 일을 다시 낸다 — 이어달리기를 부른 옛 세대가 마지막 보고를 쓰는 중이다.
    턴 끝 판정은 `state` 가 아니라 `status` 다 — 쉬는 세션도 `state` 가 `working` 으로 남는다(sessguard `_bound` 와 같은 잣대).

    다른 PC 의 세션이면 거기에 시킨다(이슈 #20676) — 여기서 일하다 옮겨 간 세션을 여기서 끄면 이 PC 에 남은 잡 기록만 멈추고
    「멈췄다」가 나온다. 닿지 않으면 맨 먼저 `Elsewhere` 다."""
    pc = _goes(p, bg=p["bg_id"])
    after = p.get("if_alive") or ""
    rows = None
    if after:
        rows = agents()
        new = next((a for a in rows if a.get("id") == after), None)
        if new is None or new.get("lost"):
            import repo_state       # 함수 안 — 조사 도우미만 쓴다
            why = "agents 목록에 없다" if new is None else f"도는지 모른다({repo_state.josa(new['pc'], '이', '가')} 닿지 않는다)"
            raise work.Refused(f"새 세션 {after} 이 {why} — 옛 세션 {p['bg_id']} 은 그대로 둔다"
                               "(STOP-SKIPPED)")
    idle_by = p.get("idle_by") or ""
    if idle_by and work._now() < idle_by:
        rows = agents() if rows is None else rows
        old = next((a for a in rows if a.get("id") == p["bg_id"]), None)
        if old is not None and old.get("status") != "idle":
            return ((False, "턴이 안 끝났다"), "held",
                    {"retry_sec": IDLE_POLL_SEC, "reason": f"옛 세션 {p['bg_id']} 이 아직 일한다 — {idle_by} 까지 턴 끝을 기다린다"})
    if pc:
        got = _send(pc, "stop", p, {"bg_id": p["bg_id"]})
        return (got["stopped"], got["out"]), ("done" if got["stopped"] else "failed"), got
    try:
        d = driver.owner(p["bg_id"])
        stopped, out = _stop_now(p["bg_id"]) if d is None else d.stop(p["bg_id"])
    except driver.DriverError as e:
        stopped, out = False, str(e)
    return (stopped, out), ("done" if stopped else "failed"), {"stopped": stopped, "out": out}


def _h_chat(p):
    """대화 한 줄. 페이로드 `{"sock","text","timeout"}` — 콘솔이 소켓을 이미 찾았다. 어느 PC 인가도 그 소켓 글이 말한다(`peersock.split`)."""
    pc, at = peersock.split(p["sock"])
    if pc:
        _reach(pc)
        _send(pc, "chat", p, {"sock": at, "text": p["text"], "timeout": p["timeout"]})
        return None, "done", {}
    # 대화 글도 채운다 — 조정자 호출·결정 답 안내가 `{wd_bin}` 으로 CLI 경로를 적는다.
    text = _fill(p["text"])
    # timeout 은 기본값이 아닐 때만 넘긴다 — `post(sock, text)` 두 인자만 받는 가짜가 테스트에 있다.
    kw = {} if p["timeout"] == peersock.TIMEOUT_S else {"timeout": p["timeout"]}
    try:
        d = driver.owner(p["sock"])
        if d is not None:
            return d.send(p["sock"], text, **kw), "done", {}
    except driver.Unsure as e:
        raise peersock.Unsure(str(e)) from e
    except driver.DriverError as e:
        raise peersock.PeerError(str(e)) from e
    return peersock.post(p["sock"], text, **kw), "done", {}


def _h_code_mail(p):
    # 채우지 않는다 — 본문은 사람 코멘트와 코드 조각뿐이고 콘솔이 짓는 기계 경로가 없다.
    pc = _goes(p, sid=p["sid"])     # 다른 PC 의 세션이면 우편함도 그 PC 의 것이다
    if pc:
        got = _send(pc, "code_mail", p, {k: p[k] for k in ("sid", "full", "short", "meta")})
        return got["mid"], "done", got
    try:
        d = driver.owner(p["sid"])
        row = d.session_row(p["sid"][:8]) if d is not None else None
    except driver.DriverError as e:
        raise work.Refused(str(e)) from e
    if d is not None:
        if not (row and row.get("pid") and row.get("sock")):
            raise work.Refused("그 세션은 멈췄다 — 이어 띄우기를 고르라")
        try:
            d.send(row["sock"], p["full"])
        except driver.Unsure as e:
            raise peersock.Unsure(str(e)) from e
        except driver.DriverError as e:
            raise peersock.PeerError(str(e)) from e
        return "", "done", {}
    mid = codeinbox.post(p["sid"], p["full"], p["short"], p["meta"])
    return mid, "done", {"mid": mid}


def _h_repo_probe(p):
    """저장소 탐침의 재기 몫 — 페이로드(`repos.probe_payload`)의 경로에서 신뢰와 `origin/<base>` 선언을 잰
    값(`repos.measure` 의 사전)을 돌려주고 결과에도 그대로 싣는다. 경로가 비었으면(그 실행기에 묶이지
    않았다) 재지 않고 그 사유만 싣는다. `repos` 는 지연 import — 이 모듈은 DB 없이 import 된다."""
    import repos
    if not p.get("local_path"):
        m = {"sha": "", "text": "", "error": repos.NO_PATH, "trusted": False}
    else:
        m = repos.measure(p["local_path"], p["base"], p["manifest_path"])
    return m, "done", m


# ── 기록 몫(콘솔 쪽, `work.register(record=)`) ─────────────────────────────────
# 거절·실패·확인 불가 정산에도 불린다(`work._call_record`) — 상태는 여기서 스스로 본다. `row` 는 원본 페이로드를
# 든 사전이고 `executor_id` 가 `local` 이다.

def _rec_launch(conn, row, state, result):
    """발사의 기록 몫 — 새로 뜬 bg 세션 id 를 원장에 남긴다.

    **여기가 새 발사 기록의 유일한 자리인 것이 계약이다.** 발사 경로는 넷이고
    (배치·이슈·콘솔 `/claude-run`·머지 리페어) 앞으로 더 생길 수
    있는데, 경로마다 기록을 심으면 빠뜨린 경로의 세션이 자동 정리
    (`batch.sweep_finished`)에서 영구히 빠지고 **그 증상이 "아무것도 안 된다"
    가 아니라 "조용히 쌓인다" 라 눈에 안 띈다**(독립 리뷰 2차 Critical — 세
    경로가 실제로 그 상태였다).

    once(`claude -p`)는 bg 세션이 아니라 id 가 안 실려 오고, 그때는 아무것도
    안 남는다(파서가 빈 값을 낸다) — 정리 대상도 아니라 맞는 동작이다. `done`(rc 0)일 때만 남긴다."""
    del conn, row
    if state != "done":
        return
    result = result or {}
    _record_bg_id(result.get("id8") or "", result.get("via") or "", **_born(result))


def _rec_resume(conn, row, state, result):
    """이어 띄우기의 기록 몫 — 깨운 세션은 `resume`, 옛 래퍼 사본이 대신 띄운 고아 세션은 실패여도
    `resume-stray` 로 원장에 남겨 자동 정리가 거둬 가게 한다(판정 P43)."""
    del conn, row
    result = result or {}
    if state == "done" and result.get("id8"):
        _record_bg_id(result["id8"], "resume", **_born(result))
    elif state == "failed" and result.get("stray"):
        _record_bg_id(result["stray"], "resume-stray", **_born(result))


def _rec_repo_probe(conn, row, state, result):
    """저장소 탐침의 쓰기 몫 — 잰 값을 그 일의 실행기 `executor_repo` 행에 적고(판정은 콘솔 규칙,
    `repos.store_probe`) 채운 사전을 버린다. 경로 없는 탐침은 적을 것이 없다(행을 만들지 않는다)."""
    if state != "done":
        return
    import config
    import repos
    p = row.get("payload") or {}
    if p.get("local_path"):
        repos.store_probe(conn, row["executor_id"], p["repo_key"], result)
    config.repos_reload()


for _kind in ("launch", "session", "oneshot"):
    work.register(_kind, _h_launch, record=_rec_launch)
work.register("resume", _h_resume, record=_rec_resume)
work.register("stop", _h_stop)
work.register("chat", _h_chat)
work.register("code_mail", _h_code_mail)
work.register("repo_probe", _h_repo_probe, record=_rec_repo_probe)
