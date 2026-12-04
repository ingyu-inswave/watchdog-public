"""공유 실행 코어. front-door(subexec ntfy / console 웹)가 *검증된* 명령만 넘긴다.
hard 게이트(confirm/nonce)는 front-door 책임 — dispatch는 resolve + 실행만 한다."""
import json
import re
import subprocess
import sys
import time

import claude_run
import codeinbox
import ops
import peersock
import prompt_pieces
import work


def resolve(name, params):
    """allowlist 조회 + 파라미터 검증. op dict 반환. KeyError(미등록)/ValueError(형식).

    동작 목록은 핵심 `ops` 하나다 — relay 셋과 플러그인이 등록한 것(⑧). 플러그인을 끈 프로세스에서는
    그 플러그인의 동작이 미등록이다(home 의 복구 다섯 등). 동작 함수 안에서 난 KeyError 는 `ops.get` 이
    다른 예외로 바꿔 올린다 — 「미등록」으로 접히지 않는다."""
    return ops.get(name, params)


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


def agents():
    """살아 있는 세션(대화형+백그라운드) 목록. claude_run.parse_agents 형태.

    **못 물어본 것을 '없다'로 접지 않는다** — rc≠0 이거나 출력이 JSON 배열이
    아니면 예외를 던진다. 여기서 조용히 빈 목록을 내면 살아 있는 세션이 전부
    '종료됨' 뱃지로 뒤집히고, 사람은 발사가 실패한 줄 안다(tmux 시절
    list_sessions 의 rc==255 계약과 같은 이유, 2R finding 2)."""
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
    접지 않는다(`agents()` 와 같은 계약)."""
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


def stop_session(bg_id):
    """세션 종료. (멈췄나, 출력요약). 일 종류 `stop` 으로 `work` 를 지난다(이슈 #1153) — 몸통은
    `_stop_now`. 팀 모드는 그 세션을 띄운 실행기에 `stop` 일을 넣고 `(True, "queued #<id>")` 다(못 넣으면
    `(False, "refused: <사유>")`) — 멈춤은 실행기가 일을 받아 갈 때 일어난다(이슈 #1159)."""
    if _team():
        return _enqueue_session_work("stop", {"bg_id": bg_id}, id8=bg_id)
    return work.run("stop", {"bg_id": bg_id})


def _stop_now(bg_id):
    """`stop_session` 의 몸통. (멈췄나, 출력요약).

    `claude stop` 은 **없는 id 에도 rc=0** 이고 "No job matching …" 을 낸다
    (실측) — rc 만 보면 안 멈춘 것을 멈췄다고 말한다. 출력까지 봐야 판정이다."""
    p = subprocess.run(claude_run.stop_argv(bg_id), capture_output=True,
                       text=True, timeout=15)
    out = ((p.stdout or "") + (p.stderr or "")).strip()[:200]
    return (p.returncode == 0 and claude_run.stopped_ok(out)), out


# 이슈 발사의 seq 꼴 `i<번호>x<n>` — 그 번호를 `work.issue_id` 로 싣는다(아는 자리만).
_ISSUE_SEQ_RE = re.compile(r"^i(\d+)x\d+$")


def _issue_of(seq):
    m = _ISSUE_SEQ_RE.match(str(seq))
    return int(m.group(1)) if m else None


def run_claude(prompt, seq, cwd="~", model=None, once=False, display="",
               effort=None, skip_perms=False, perm_mode=None, kind=None, session_row=None, executor=""):
    """세션 발사. (이름, rc, 출력요약). `work` 를 지난다(이슈 #1153) — 몸통은 `_launch_now`.
    이름은 실제 `claude --name`(display, 비면 wrapper 라벨 `subexec-*` — `claude_run.build_argv`, 이슈 #1994)이고
    호출부가 세션 행(`tmux` 칸)에 적는다. 팀 모드 원장의 `via` 도 같은 값이다(`_h_launch`).
    `prompt` 의 기계 자리표시(`{wd_bin}` 따위)는 처리기가 실행 직전에 채운다. 처리기가 거절하면
    (`work.Refused`) `(label, 2, "refused: <사유>")` 다.

    `kind` 가 None 이면 `once` 일 때 `oneshot`, 아니면 `launch` 다. 배치 발사만 `session` 을 준다.
    페이로드는 몸통의 인자 사전 그대로다(프롬프트 전문 포함).

    팀 모드(이슈 #1159, 하위 설계 2 의 3.7)는 처리기를 부르지 않고 실행기에 일을 넣고 `(label, 0, "queued #<id>")`
    를 돌려준다. 1겹 중복 방지(`issues.launch_blocked`)에 걸리거나 갈 실행기가 없으면 `(label, 2, "refused: …")`.
    `session_row` 는 팀 모드에서만 쓴다 — 보고가 닿은 뒤 그 이슈의 세션 행을 지을 발사 옵션(`add_session` 인자)이고
    콘솔에만 남는다(실행기에 보내는 페이로드에서 빠진다, `executor_api.CONSOLE_ONLY`). 개인 모드는 지금처럼 부른
    쪽이 발사 출력의 id8 로 세션 행을 짓는다. `executor` 도 팀 모드에서만 쓴다 — 갈 실행기를 `work.route` 대신 고정한다
    (이어달리기: 옛 세션의 실행기, 발사 자리: `launch_place` 가 `cwd` 와 함께 고른 실행기). 고정해도 사람이 시킨 발사는
    그 사람이 쓸 수 있는 실행기여야 한다(`_pick_executor`)."""
    if kind is None:
        kind = "oneshot" if once else "launch"
    payload = {"prompt": prompt, "seq": seq, "cwd": cwd, "model": model, "once": once,
               "display": display, "effort": effort, "skip_perms": skip_perms,
               "perm_mode": perm_mode}
    if _team():
        return _enqueue_launch(kind, payload, session_row, executor)
    try:
        return work.run(kind, payload, issue_id=_issue_of(seq))
    except work.Refused as e:
        # 거절(채우지 않은 자리표시 따위)은 지금 있는 실패 꼴로 접는다 — 발사는 일어나지 않았다.
        # 이름은 발사가 됐다면 붙었을 `claude --name`(display, 비면 wrapper 라벨 — `build_argv` 와 같다, 이슈 #1994).
        return (display or claude_run.session_name(seq, prompt), 2, f"refused: {e}")


def _launch_now(prompt, seq, cwd="~", model=None, once=False, display="",
                effort=None, skip_perms=False, perm_mode=None, extra_env=None):
    """`run_claude` 의 몸통 — 세션 발사 디스패치(ssh 또는 로컬 셸 — claude_run.SSH). (이름, rc, 출력요약).
    이름은 `build_argv` 가 돌려준 실제 `claude --name`(display, 비면 wrapper 라벨, 이슈 #1994).

    출력요약은 그냥 로그가 아니다 — bg 모드에선 여기서 발사된 세션의 **id 가
    실려 온다**(`backgrounded · <id8> · …`). 호출자가 `claude_run.parse_bg_id`
    로 뽑아 DB 에 기록하고, 그 id 로 상태·종료를 다룬다. 그래서 절단 폭(200)을
    줄이면 안 된다 — id 는 첫 줄이지만 wrapper 가 앞에 무엇을 더 낼지는 이쪽
    계약이 아니다(그 줄만 정규식으로 찾는다). effort·skip_perms·perm_mode 는
    build_argv 로 그대로 넘긴다(이슈 #45·#197 — 검증은 그쪽 몫). `extra_env` 는 실행기 데몬만 준다 —
    세션 env(세션 토큰과 콘솔 주소, 이슈 #1159 열린 결정 2)를 래퍼의 열 번째 자리로 싣는다. 개인 모드
    `run_claude` 는 주지 않아 argv 가 지금과 같다."""
    argv, name = claude_run.build_argv(prompt, seq, cwd, model=model, once=once,
                                       display=display, effort=effort,
                                       skip_perms=skip_perms,
                                       perm_mode=perm_mode, extra_env=extra_env)
    p = subprocess.run(argv, capture_output=True, text=True, timeout=20)
    out = (p.stdout or p.stderr)[:200]
    # 회의록·메모 발사는 반환값을 안 본다(302 설계) — rc 실패가 여기 말고는
    # 어디에도 안 남아 wrapper rc=2 고착(2026-08-15)을 두 번이나 못 봤다.
    # 저널(stderr)에 한 줄은 남긴다.
    if p.returncode != 0:
        print(f"[dispatch] run_claude 실패 rc={p.returncode} {name}: {out}",
              file=sys.stderr, flush=True)
    return (name, p.returncode, out)


def resume_claude(session_id, prompt, cwd):
    """멈춘 세션 이어 띄우기. (ok, 출력요약). 일 종류 `resume` 으로 `work` 를 지난다(이슈 #1153) —
    몸통과 그 계약은 `_resume_now`. 처리기가 거절하면(채우지 않은 자리표시) `(False, "refused: <사유>")`.
    팀 모드는 그 세션의 실행기에 `resume` 일을 넣고 `(True, "queued #<id>")` 다(이슈 #1159). 사람이 시켰으면 그 실행기를
    그 사람이 쓸 수 있어야 하고(`work._usable_by`, Ruling I2), 같은 세션의 깨우기(`chat`·`resume` 일)가 아직 돌면 넣지
    않는다(`WakeBusy`) — 둘 다 `(False, "refused: <사유>")`."""
    if _team():
        return _enqueue_session_work("resume", {"session_id": session_id, "prompt": prompt, "cwd": cwd},
                                     sid=session_id)
    try:
        return work.run("resume", {"session_id": session_id, "prompt": prompt, "cwd": cwd})
    except work.Refused as e:
        return (False, f"refused: {e}")


def _resume_now(session_id, prompt, cwd):
    """`resume_claude` 의 몸통 — 멈춘 세션 이어 띄우기(이슈 #746 P23 — 스파이크 Task 3 (g) 실측). (ok, 출력요약).

    `run_claude` 과 같은 발사 경로(`build_argv` → ssh → subexec-claude-run)를
    타지만 인자는 `resume=session_id`·`cwd` 뿐이다 — model·effort·perm_mode·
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
    쥔 채 떠돈다. 그래서 **성공은 `parse_woke_id(stdout+stderr) == session_id
    [:8]` 하나뿐**이다(두 스트림을 합쳐서, 자르지 않고 찾는다 — CLI 가 그 줄을
    어느 쪽에 낼지는 계약이 아니다). 그 등식이 거짓이면 전부 실패고, 출력에
    `parse_bg_id` 가 잡는 `backgrounded · <id> · …` 줄(옛 사본이 띄운 그 고아
    세션)이 있으면 그 id 를 돌려줘 기록 몫이 `_record_bg_id(id, "resume-stray")` 로
    원장에 남겨 자동 정리가 거둬 가게 한다 — **여기서 그 세션을 멈추지는 않는다**(정리
    정책은 sweep 몫이다).

    `(ok, 출력요약, 깨운 id8, 고아 id8)` 을 돌려준다 — 뒤 둘은 성공일 때 `woke`, 고아가
    떴을 때 `stray` 이고 나머지는 빈 값이다. DB 를 열지 않는다(실행기 머신에서 돈다) — 원장
    기록은 기록 몫 `_rec_resume` 이 한다(이슈 #1159)."""
    argv, _name = claude_run.build_argv(prompt, int(time.time()), cwd=cwd, resume=session_id)
    # 보관 자리로 옮긴 잡이면 되돌린다(이슈 #2134) — `--resume` 은 `jobs/<id8>` 의 저장된 잡 상태를 읽는다. 없으면 새 id 의
    # 사본이 뜬다. 앞 조회(`coord`·`sessionchat`·`/code`)가 이미 되돌렸어도 한 번 더 — 이어 띄우기의 마지막 길목이다.
    claude_run.unarchive(session_id[:8])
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
    if stray:
        msg = (f"「woke session {want}」 확인 줄이 없다 — ~/bin/subexec-claude-run "
               f"이 옛 사본일 수 있다(대신 고아 세션 {stray} 이 떴다): {head}")
    else:
        msg = (f"「woke session {want}」 확인 줄이 없다 — ~/bin/subexec-claude-run "
               f"이 옛 사본일 수 있다: {head}")
    return (False, msg, "", stray)


def _record_bg_id(bg, via):
    """id8 을 원장(`tracker.bg_launch`)에 남긴다 — 기록 실패가 발사 자체를
    실패로 만들면 안 된다(세션은 이미 떴다). 기록 몫 `_rec_launch`(새로 뜬 bg)와
    `_rec_resume`(이어 띄운 세션, 판정 P41)이 공유한다 — **원장에 쓰는 자리는 여기
    하나다**.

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
            tracker.bg_launch_add(conn, bg, via=via)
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
    접는다 — 부르는 쪽은 지금 있는 소켓 실패 갈래를 그대로 탄다."""
    try:
        return work.run("chat", {"sock": sock, "text": text, "timeout": timeout})
    except work.Refused as e:
        raise peersock.PeerError(f"refused: {e}") from e


def post_code_mail(sid, full, short, meta):
    """세션 우편함에 코드 조각 우편 한 통(`codeinbox.post` 와 같은 반환 — msg id). 일 종류 `code_mail`
    로 `work` 를 지난다(이슈 #1153). 팀 모드는 그 세션의 실행기에 `code_mail` 일(페이로드는 이 인자 넷)을 넣고
    `"queued #<id>"` 를 돌려준다 — 우편 id 는 실행기가 그 머신에 쓸 때 정해진다(이슈 #1159, 하위 설계 2 의 6절).
    갈 실행기가 없으면 `LookupError`."""
    payload = {"sid": sid, "full": full, "short": short, "meta": meta}
    if _team():
        conn = _connect()
        try:
            eid, issue_id = _session_target(conn, sid=sid)
            return QUEUED + str(work.enqueue(conn, "code_mail", payload, executor_id=eid, issue_id=issue_id))
        finally:
            conn.close()
    return work.run("code_mail", payload)


# ── 팀 모드: 일로 넣기(이슈 #1159, 하위 설계 2 의 3.7·4.3·6절) ─────────────────────
# 팀 모드 콘솔은 처리기를 부르지 않는다 — 그 세션(이나 이슈)을 띄운 실행기에 일을 넣고 「queued #<일 번호>」를
# 돌려준다. 결과는 실행기의 보고가 콘솔에 닿을 때 기록 몫(`_rec_*`)이 적는다. DB·설정은 지연 import 다 — 이 모듈은
# 실행기 머신에서 DB 없이 import 된다(그 머신은 처리기만 부른다).

QUEUED = "queued #"
STOP_DELAY_SEC = 120        # 늦춘 멈춤 — `bin/issue-close` 가 마지막 보고를 마칠 시간(열린 결정 4)
IDLE_POLL_SEC = 15          # 턴 끝 기다림(`idle_by`)의 다시 보기 간격 — 콘솔 대기 일 고리(`console.LOCAL_QUEUE_SEC`)와 같다


def is_queued(out):
    """`run_claude` 의 출력이 팀 모드 「넣었다」 줄인가."""
    return isinstance(out, str) and out.startswith(QUEUED)


def _team():
    import config
    return config.is_team()


def _connect():
    import tracker
    return tracker.connect()


def _principal():
    import auth
    return auth.current()


def _bound_sids(conn, issue_id, caller=""):
    """그 이슈에 묶인 세션의 id(sessionId 가 있으면 그것과 bg id 둘 다) — 실행기가 발사 직전 제 등록부와 대조한다
    (3.4 의 2겹). `caller`(인계를 부른 세션 — 그 세션만 살아 있을 때 인계가 허용된다)는 뺀다."""
    out = []
    for r in conn.execute("SELECT claude_sid, bg_id FROM issue_session WHERE issue_id=? ORDER BY id",
                          (issue_id,)).fetchall():
        sid, bg = r[0] or "", r[1] or ""
        if caller and bg == caller:
            continue
        for v in (sid, bg):
            if v and v not in out:
                out.append(v)
    return out


def _pick_executor(conn, kind, issue_id, principal, executor=""):
    """발사 계열 일이 갈 실행기 — `executor` 를 주면 그 실행기(고정), 아니면 `work.route`. 못 고르면 `LookupError`·
    `PermissionError`.

    고정한 실행기도 사람이 시킨 발사면 그 사람이 쓸 수 있어야 한다(`work._usable_by`, Ruling I2). 건너뛰는 둘:
    세션 토큰이 제 세션을 잇는 이어달리기(`issues._relay_executor` 가 제 세대만 통과시킨다 — 그 세션은 이미 그 실행기에서
    돈다)와, 유지관리 종류(`work.MAINT_KINDS`)를 `route` ② 가 고를 바로 그 실행기에 고정한 경우다(발사 자리가
    `launch_place` 로 고른 실행기 — ② 는 원래 사람을 거르지 않으므로 넣기에서 다시 걸러 판정이 둘로 갈리지 않게).
    누가 고정했든 ② 의 실행기가 아니면 사람 검사를 한다(Task 14 M1 — 사람이 고른 남의 실행기를 `session` 으로 고정하는
    자리가 나중에 생겨도 열리지 않게)."""
    if not executor:
        return work.route(conn, kind, issue_id=issue_id, principal=principal)
    pinned = work._live_executor(conn, executor)
    if not pinned:
        raise LookupError(f"고른 실행기가 없거나 폐기됐다: {executor}")
    if getattr(principal, "via", "") == "session" or (kind in work.MAINT_KINDS
                                                       and pinned == _maint_pick(conn, kind, issue_id)):
        return pinned
    return work._usable_by(conn, principal, kind, pinned)


def _maint_pick(conn, kind, issue_id):
    """`route` ② 가 그 유지관리 종류에 고를 실행기, 못 고르면 빈 값."""
    try:
        return work.route(conn, kind, issue_id=issue_id)
    except LookupError:
        return ""


def launch_place(conn, issue_id=None, *, kind="launch"):
    """(cwd, 실행기 id) — 세션을 띄울 자리와 그 일이 갈 실행기(이슈 #1159 결함 D1).

    개인 모드는 지금 그대로 이 머신(`local`)의 묶음(`repos.launch_cwd`)이고 실행기는 빈 값이다(`run_claude` 가 안
    본다). 팀 모드는 갈 실행기를 먼저 고르고(`_pick_executor` — 넣기와 같은 판정) 그 실행기에 묶인 경로를 낸다.
    콘솔 머신의 `local` 묶음은 실행기 머신의 경로가 아니다. 부른 쪽은 받은 실행기를 `run_claude(executor=…)` 로
    넘겨 고르기가 한 번만 일어나게 한다. 못 고르거나 그 실행기에 저장소가 없으면 `repos.NoLaunchRepo`(글이 곧 사유) —
    아무것도 넣지 않은 거절이다."""
    import repos
    if not _team():
        return repos.launch_cwd(conn, issue_id), ""
    try:
        eid = _pick_executor(conn, kind, issue_id, _principal())
    except (LookupError, PermissionError) as e:
        raise repos.NoLaunchRepo(str(e) or e.__class__.__name__) from e
    return repos.launch_cwd(conn, issue_id, executor_id=eid), eid


def launch_place_open(issue_id=None, *, kind="launch"):
    """`launch_place` — 연결이 없는 호출 자리용(`repos.launch_cwd_open` 과 같은 꼴). 개인 모드는 그 함수 그대로다."""
    import repos
    import sqlite3
    if not _team():
        return repos.launch_cwd_open(issue_id), ""
    try:
        conn = _connect()
        try:
            return launch_place(conn, issue_id, kind=kind)
        finally:
            conn.close()
    except (sqlite3.Error, OSError) as e:
        raise repos.NoLaunchRepo(f"등록 표를 못 읽었다 — {e or e.__class__.__name__}") from e


def _enqueue_launch(kind, payload, session_row, executor=""):
    # 돌려줄 이름은 개인 모드와 같은 실제 `claude --name`(이슈 #1994) — 세션 행은 보고가 닿을 때 `via` 로 짓는다.
    label = payload.get("display") or claude_run.session_name(payload["seq"], payload["prompt"])
    issue_id = _issue_of(payload["seq"])
    caller = (session_row or {}).get("caller") or ""
    conn = _connect()
    try:
        if issue_id is not None and kind in ("launch", "session"):
            import issues
            why = issues.launch_blocked(conn, issue_id, caller=caller)
            if why:
                return (label, 2, f"refused: {why}")
            payload = dict(payload, bound_sids=_bound_sids(conn, issue_id, caller))
        principal = _principal()
        try:
            eid = _pick_executor(conn, kind, issue_id, principal, executor)
        except (LookupError, PermissionError) as e:
            return (label, 2, f"refused: {e}")
        if session_row:
            payload = dict(payload, session_row=session_row)
        who = work.requested_by_default() or work.owner_of(conn, kind, issue_id=issue_id, principal=principal)
        wid = work.enqueue(conn, kind, payload, executor_id=eid, issue_id=issue_id, requested_by=who)
        return (label, 0, QUEUED + str(wid))
    finally:
        conn.close()


def _session_target(conn, *, sid="", id8=""):
    """이미 떠 있는(떴던) 세션의 (실행기 id, 이슈 번호). 폐기된 실행기·`local`·모르는 세션은 `LookupError` — 남의 머신에
    넣지 않는다. 실행기는 그 세션의 귀속 자리(`sessowner` — id8 을 처음 보고한 실행기, full sid 면 앞 여덟 자) 하나만
    본다(머지 전 리뷰 2회차 R2-C1·R2-I1). 맥박 행·세션 행의 실행기 칸은 고르지 않는다 — 끝난 세션의 sid 를 다른 실행기가
    맥박에 실어도, 일 번호가 뒤집혀도(되살림) 갈 곳은 그대로다. 아직 보고 전인 세션(첫 맥박이 결과보다 앞선 한 맥박)은
    모르는 세션이다.

    이슈 번호는 그 귀속 실행기의 세션 행(`issue_session`, 먼저 적힌 행), 없으면 그 실행기의 맥박 행(확인된 칸)이다."""
    import sessowner
    id8 = id8 or sessowner.of_sid(sid)
    owner = sessowner.owner(conn, id8)
    eid = work._live_executor(conn, owner)
    if not eid or eid == work.LOCAL_EXECUTOR:
        raise LookupError(f"그 세션의 실행기를 모른다: {sid or id8}")
    r = conn.execute("SELECT issue_id FROM issue_session WHERE bg_id=? AND executor_id=? ORDER BY id LIMIT 1",
                     (id8, eid)).fetchone()
    if r is None:
        r = conn.execute("SELECT issue_id FROM session_status WHERE id8=? AND executor_id=? AND issue_id IS NOT NULL"
                         " ORDER BY received DESC LIMIT 1", (id8, eid)).fetchone()
    return eid, (r[0] if r is not None else None)


def _enqueue_session_work(kind, payload, *, sid="", id8="", not_before=None):
    """떠 있는 세션에 닿는 일(`resume`·`stop`)을 그 세션의 실행기에 넣는다. `(True, "queued #<id>")`, 실행기를 모르면
    `(False, "refused: <사유>")` — 부르는 쪽의 지금 실패 갈래를 그대로 탄다. `resume` 은 새 `claude` 프로세스를 띄우는
    일이라 사람이 시켰으면 그 실행기를 그 사람이 쓸 수 있어야 하고(`work._usable_by`, Ruling I2 — `work.route` 를 타지
    않으므로 여기서 본다), 같은 세션의 깨우기가 아직 돌면 넣지 않는다(`_enqueue_wake`). `stop` 은 그대로다."""
    conn = _connect()
    try:
        try:
            eid, issue_id = _session_target(conn, sid=sid, id8=id8)
            if kind == "resume":
                work._usable_by(conn, _principal(), kind, eid)
        except (LookupError, PermissionError) as e:
            return (False, f"refused: {e}")
        kw = {"executor_id": eid, "issue_id": issue_id, "not_before": not_before}
        if kind == "resume":
            try:
                wid = _enqueue_wake(conn, kind, payload, sid, **kw)
            except WakeBusy as e:
                return (False, f"refused: {e}")
        else:
            wid = work.enqueue(conn, kind, payload, **kw)
        return (True, QUEUED + str(wid))
    finally:
        conn.close()


# ── 팀 모드 깨우기 자리(#769 `sessionchat._claim_wake` 의 팀 모드 꼴) ──────────────────────
# 끝난 세션에 닿은 대화(`chat`)와 이어 띄우기(`resume`)는 실행기에서 `--resume` 이 된다. 같은 세션에 그런 일이 둘 돌면
# 실행기가 둘을 함께 되살려 아무도 기록하지 않는 사본이 뜬다(#746). 콘솔 프로세스의 메모리 자리는 실행기 쪽을 못
# 보므로 자리는 `work` 표 자체다 — 같은 sid 를 깨울 일이 아직 `queued`·`leased`·`started` 면 둘째는 넣지 않는다. 그
# 일이 끝나면(done·failed) 다음 일은 실행기가 제 등록부로 다시 가른다(살았으면 소켓). 확인과 넣기는 한 트랜잭션이다.

WAKING_BUSY = "이미 이어 띄우는 중이다 — 잠시 뒤 다시 보내라"
_WAKE_SID = {"chat": "sid", "resume": "session_id"}     # 깨울 수 있는 일 종류 → 페이로드의 sid 칸


class WakeBusy(Exception):
    """같은 세션을 깨울 일이 아직 돈다 — 둘째 깨우기를 넣지 않았다. `work` 는 도는 일 번호."""

    def __init__(self, work_id):
        super().__init__(WAKING_BUSY)
        self.work = work_id


def wake_pending(conn, sid):
    """그 세션을 깨울 수 있는 일(`chat`·`resume`) 가운데 아직 안 끝난(`queued`·`leased`·`started`) 것의 번호, 없으면 None."""
    for r in conn.execute("SELECT id, kind, payload FROM work WHERE kind IN ('chat','resume')"
                          " AND state IN ('queued','leased','started') ORDER BY id").fetchall():
        try:
            p = json.loads(r["payload"] or "{}")
        except ValueError:
            continue
        if isinstance(p, dict) and sid and p.get(_WAKE_SID[r["kind"]]) == sid:
            return r["id"]
    return None


def _enqueue_wake(conn, kind, payload, sid, **kw):
    """깨울 수 있는 일을 넣는다 — 같은 sid 의 깨우기가 아직 돌면 `WakeBusy`. 확인과 넣기가 한 `BEGIN IMMEDIATE` 라 두
    요청(다른 프로세스 포함)이 함께 확인하고 함께 넣지 못한다. `work.enqueue` 의 commit 이 트랜잭션을 닫는다."""
    conn.commit()
    conn.execute("BEGIN IMMEDIATE")
    try:
        busy = wake_pending(conn, sid)
        if busy is not None:
            raise WakeBusy(busy)
        return work.enqueue(conn, kind, payload, **kw)
    finally:
        if conn.in_transaction:
            conn.rollback()


def resume_refusal(conn, sid):
    """팀 모드 이어 띄우기를 넣기 전 검사 — 거절 사유, 넣어도 되면 ''. 우편을 먼저 넣는 /code 이어 띄우기가 우편
    **앞**에서 부른다(개인 모드가 우편 앞에서 `_claim_wake` 를 잡는 것과 같은 자리). 넣는 자리(`resume_claude`)도 같은
    판정을 원자적으로 다시 한다."""
    try:
        eid, _issue = _session_target(conn, sid=sid)
        work._usable_by(conn, _principal(), "resume", eid)
    except (LookupError, PermissionError) as e:
        return str(e)
    return WAKING_BUSY if wake_pending(conn, sid) is not None else ""


def may_revive(conn, eid):
    """대화가 끝난 세션을 되살려도 되나 — 되살림은 그 실행기에서 새 `claude` 프로세스를 띄우는 일이라 사람이 시킨
    `resume` 과 같은 판정이다(Ruling I2, `work._usable_by` — /code 이어 띄우기의 `resume_refusal` 과 같은 선).
    사람이 없는 보내기(자동 경로·서비스 토큰)는 Ruling I2 의 시스템 갈래라 참이다."""
    try:
        work._usable_by(conn, _principal(), "resume", eid)
    except PermissionError:
        return False
    return True


def chat_work(conn, sid, text, *, issue_id=None, resume_cwd="", wake=False):
    """팀 모드 대화(하위 설계 2 의 4.3) — 그 세션을 띄운 실행기에 `chat` 일을 넣고 일 번호를 돌려준다. 페이로드는
    `{"sid","text","resume_cwd","revive"}` — 실행기가 제 머신 등록부에서 소켓을 찾고, 세션이 없으면 `revive` 가 참일
    때만 `resume_cwd`(세션이 시작한 폴더)에서 `--resume` 으로 되살린다(`may_revive`, 머지 전 리뷰 I1 — 거짓이면 실행기가
    `refused`). 콘솔에서 막지 않는 까닭: 맥박이 「상태 모름」(`live: null`)으로 올린 산 세션에 대한 대화까지 막힌다.
    실행기를 모르면 `LookupError`. `wake` 는 콘솔이 그 세션이 산 것을 확인하지 못했다는 뜻이다(실행기가 되살릴 수
    있다) — 그때는 깨우기 자리를 본다(`WakeBusy`)."""
    eid, sess_issue = _session_target(conn, sid=sid)
    payload = {"sid": sid, "text": text, "resume_cwd": resume_cwd or "", "revive": may_revive(conn, eid)}
    kw = {"executor_id": eid, "issue_id": issue_id if issue_id is not None else sess_issue}
    if wake:
        return _enqueue_wake(conn, "chat", payload, sid, **kw)
    return work.enqueue(conn, "chat", payload, **kw)


def schedule_stop(conn, bg_id, *, issue_id=None, delay=STOP_DELAY_SEC, if_alive="", executor_id="", idle_by=""):
    """늦춘 멈춤(열린 결정 4, 하위 설계 2 의 6절) — `stop` 일을 `not_before = 지금 + delay` 로 넣고 일 번호를 돌려준다.
    팀 모드는 그 세션의 실행기(`executor_id` 를 주면 그 실행기), 개인 모드는 내장 실행기(`local`)다 — 개인 모드는
    콘솔의 대기 일 고리(`work.run_queued`)가 때가 되면 처리기를 부른다. 실행기를 모르면 `LookupError`.
    `if_alive`(이어달리기의 새 세대 id8, 이슈 #1159 Task 12)를 주면 처리기가 그 세션이 살아 있을 때만 멈춘다.
    `idle_by`(`work._now` 꼴 시각, 이슈 #2117)를 주면 그 시각 전에는 옛 세션이 턴을 끝냈을 때만 멈추고, 아직 일하면
    `IDLE_POLL_SEC` 뒤 다시 본다 — 그 시각이 지나면 조건 없이 멈춘다."""
    if _team():
        if executor_id:
            eid = executor_id
        else:
            eid, sess_issue = _session_target(conn, id8=bg_id)
            issue_id = issue_id if issue_id is not None else sess_issue
    else:
        eid = work.LOCAL_EXECUTOR
    payload = {"bg_id": bg_id, **({"if_alive": if_alive} if if_alive else {}),
               **({"idle_by": idle_by} if idle_by else {})}
    return work.enqueue(conn, "stop", payload, executor_id=eid, issue_id=issue_id,
                        not_before=work._now(delay))


# ------------------------------------------------------------------ work 처리기(이슈 #1153)
# 처리기(기계 몫)는 실행기 머신에서 돈다 — DB 를 열지 않고 잰 값만 결과에 싣는다. 원장·탐침 값·토큰
# 묶기는 결과가 콘솔 DB 에 닿을 때 도는 기록 몫(`_rec_*`, `work.register(record=)`)이 한다(이슈 #1159).
# 개인 모드 `work.run` 은 처리기 바로 뒤 같은 자리에서 기록 몫을 부르므로 남는 행이 전과 같다.
# 처리기는 몸통을 **부르는 시점에** 이름으로 찾는다 — 테스트가 `dispatch._launch_now` 따위를 갈아
# 끼운다. 발사·재개·대화 처리기는 내보내기 앞에서 기계 자리표시를 채운다(`_fill`) — 페이로드(콘솔이
# 보낸 글)는 채우지 않은 그대로 남는다.

# 기계 자리표시의 값 — 실행기 데몬이 시작할 때 제 설정 값으로 한 번 정한다(`use_machine_vals`). None 이면
# 개인 모드 그대로 `prompt_pieces.paths()`(콘솔과 실행기가 한 머신이다).
_MACHINE_VALS = None


def use_machine_vals(vals):
    """이 프로세스의 처리기가 채울 기계 자리표시 값(`{"wd_bin","wd_dir","wd_ctx"}`)을 정한다. None 이면 기본으로
    되돌린다. 채우기는 여전히 `_fill` 한 자리에서 한 번이다 — 두 번 채우면 사람 글의 `{{wd_x}}` 가 첫 번째에
    풀리고 두 번째에 채워진다."""
    global _MACHINE_VALS
    _MACHINE_VALS = None if vals is None else dict(vals)


def _fill(text, vals=None):
    """실행 직전 채우기 — 값은 `vals`, 없으면 `use_machine_vals` 로 정한 값, 그것도 없으면 `paths()`.
    남은 자리표시는 `work.Refused`(행 `refused`)."""
    try:
        return prompt_pieces.fill_machine(text, _MACHINE_VALS if vals is None else vals)
    except ValueError as e:
        raise work.Refused(str(e)) from e


def _h_launch(p):
    """발사 셋(`launch`·`session`·`oneshot`). 결과 `{"rc","out","id8","via"}` — `id8` 은 발사 출력의
    `backgrounded · <id8>` 줄(once 면 빈 값), `via` 는 세션 이름(원장의 `via` 칸)."""
    label, rc, out = _launch_now(**dict(p, prompt=_fill(p["prompt"])))
    return ((label, rc, out), "done" if rc == 0 else "failed",
            {"rc": rc, "out": out, "id8": claude_run.parse_bg_id(out), "via": label})


def _h_resume(p):
    """이어 띄우기. 결과 `{"ok","out","id8","stray"}` — `_resume_now` 의 깨운 id8 과 고아 id8."""
    ok, out, woke, stray = _resume_now(p["session_id"], _fill(p["prompt"]), p["cwd"])
    return (ok, out), ("done" if ok else "failed"), {"ok": ok, "out": out, "id8": woke, "stray": stray}


def _h_stop(p):
    """멈춤. `if_alive` 가 있으면(이어달리기의 늦춘 정지) 그 새 세대가 이 머신 `claude agents` 목록에 살아 있을 때만
    멈춘다 — 없으면 거절(`refused`, 옛 relay 의 STOP-SKIPPED)이고, 목록을 못 읽으면 예외(`failed`)다. 옛 세션을 끄고
    새 세션이 없는 상태가 이어달리기가 만들 수 있는 최악의 사고다.

    `idle_by`(이슈 #2117)가 아직 안 왔는데 옛 세션이 목록에서 일하는 중(`status` 가 idle 이 아님)이면 멈추지 않고
    `held` 로 `IDLE_POLL_SEC` 뒤 같은 일을 다시 낸다 — 이어달리기를 부른 옛 세대가 마지막 보고를 쓰는 중이다.
    턴 끝 판정은 `state` 가 아니라 `status` 다 — 쉬는 세션도 `state` 가 `working` 으로 남는다(sessguard `_bound` 와 같은 잣대)."""
    after = p.get("if_alive") or ""
    rows = None
    if after:
        rows = agents()
        if after not in {a.get("id") for a in rows}:
            raise work.Refused(f"새 세션 {after} 이 agents 목록에 없다 — 옛 세션 {p['bg_id']} 은 그대로 둔다"
                               "(STOP-SKIPPED)")
    idle_by = p.get("idle_by") or ""
    if idle_by and work._now() < idle_by:
        rows = agents() if rows is None else rows
        old = next((a for a in rows if a.get("id") == p["bg_id"]), None)
        if old is not None and old.get("status") != "idle":
            return ((False, "턴이 안 끝났다"), "held",
                    {"retry_sec": IDLE_POLL_SEC, "reason": f"옛 세션 {p['bg_id']} 이 아직 일한다 — {idle_by} 까지 턴 끝을 기다린다"})
    stopped, out = _stop_now(p["bg_id"])
    return (stopped, out), ("done" if stopped else "failed"), {"stopped": stopped, "out": out}


def _h_chat(p):
    """대화 한 줄. 페이로드 두 꼴 — 개인 모드 `{"sock","text","timeout"}`(콘솔이 소켓을 이미 찾았다)와 팀 모드
    `{"sid","text","resume_cwd"}`(F7: 실행기가 제 머신 등록부에서 소켓을 찾고, 세션이 없으면 `resume_cwd` 에서
    `--resume` 으로 되살려 결과에 그 id8 을 싣는다)."""
    # 대화 글도 채운다 — 조정자 호출·결정 답 안내가 `{wd_bin}` 으로 CLI 경로를 적는다.
    text = _fill(p["text"])
    if "sock" not in p:
        # `revive` 칸이 없는 페이로드(옛 콘솔)는 되살리지 않는다 — 닫히는 쪽으로 틀린다
        return _chat_by_sid(p["sid"], text, p.get("resume_cwd") or "", revive=p.get("revive") is True)
    # timeout 은 기본값이 아닐 때만 넘긴다 — `post(sock, text)` 두 인자만 받는 가짜가 테스트에 있다.
    kw = {} if p["timeout"] == peersock.TIMEOUT_S else {"timeout": p["timeout"]}
    return peersock.post(p["sock"], text, **kw), "done", {}


NO_LIVE_SESSION = "no-live-session"


def _chat_by_sid(sid, text, resume_cwd, *, revive=False):
    """팀 모드 대화의 기계 몫 — 산 세션이면 그 소켓에, 없으면 `revive` 일 때만 시작 폴더에서 이어 띄운다
    (`_resume_now`, 글은 이미 채웠다). 결과 `{"mode":"socket"}` 또는 `{"mode":"resume","ok","out","id8","stray"}`.
    등록부를 못 읽거나 소켓 쓰기가 실패하면 예외(`failed`). 세션이 없는데 되살림이 허용되지 않았으면 거절
    `NO_LIVE_SESSION`(콘솔이 시킨 사람이 그 실행기를 못 쓴다 — `may_revive`), 폴더를 모르면 거절."""
    row = peersock.lookup(sid)
    if row is not None:
        peersock.post(row["sock"], text)
        return None, "done", {"mode": "socket"}
    if not revive:
        raise work.Refused(NO_LIVE_SESSION)
    if not resume_cwd:
        raise work.Refused("세션이 없고 이어 띄울 폴더(resume_cwd)를 모른다")
    ok, out, woke, stray = _resume_now(sid, text, resume_cwd)
    return ok, ("done" if ok else "failed"), {"mode": "resume", "ok": ok, "out": out, "id8": woke,
                                               "stray": stray}


def _h_code_mail(p):
    # 채우지 않는다 — 본문은 사람 코멘트와 코드 조각뿐이고 콘솔이 짓는 기계 경로가 없다.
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
# 거절·실패·확인 불가 정산에도 불린다(`work._call_record`) — 상태는 여기서 스스로 본다. 개인 모드에서 `row`
# 는 원본 페이로드를 든 사전이고 `executor_id` 가 `local` 이다.

def _remote(row):
    """원격 실행기의 일인가 — 세션 토큰 묶기와 세션 행의 실행기 칸은 그 일만 만진다(개인 모드·팀 모드 내장
    실행기는 토큰을 발급하지 않고, 세션 행의 실행기 칸은 `tracker.add_session` 이 정한 값 그대로다)."""
    return (row.get("executor_id") or work.LOCAL_EXECUTOR) != work.LOCAL_EXECUTOR


def _bind_session(conn, row, id8):
    """원격 발사·재개·되살림이 띄운 세션을 콘솔 기록에 잇는다 — 먼저 그 id8 의 귀속을 본다(`sessowner`, 머지 전 리뷰
    2회차 R2-C1). 아직 아무에게도 귀속되지 않았으면 이 일의 실행기에 귀속하고, 이미 이 실행기의 것이면 그대로 간다.
    다른 실행기에 귀속된 id8 이면 아무것도 묶지 않고 stderr 한 줄을 남긴 뒤 거짓을 돌려준다 — 부르는 쪽(기록 몫)은
    그 결과로 원장·세션 행·이어달리기를 짓지 않는다. 남의 id8 을 제 일의 결과에 적어 보내도 제 토큰이 남의 세션
    토큰이 되지 않게(relay·keep-session 이 토큰의 id8 을 믿는다).

    묶기는 둘이다 — 그 일의 세션 토큰에 id8 을 묶고(맥박의 `live` 가 id8 으로 온다, F5), 그 일의 이슈에서 그 id8 인
    세션 행의 실행기 칸에 실제 실행기 id 를 적는다(앞 세션의 실행기 고르기, Ruling I1). id8 은 실행기가 보낸 값이라
    꼴을 보고, 세션 행은 같은 이슈의 아직 실행기가 안 적힌 것(빈 값·`local`)만 고친다. 세션 행이 아직 없으면 바뀌는
    행이 없다. 원격 일이 아니거나 id8 꼴이 아니면 할 일이 없어 참이다(개인 모드는 늘 여기다)."""
    if not (_remote(row) and claude_run.BG_ID_RE.match(id8 or "")):
        return True
    import sessowner
    import sesstoken
    owner = sessowner.claim(conn, id8, row["executor_id"], work_id=row["id"])
    if owner != row["executor_id"]:
        print(f"[dispatch] 세션 {id8} 은 실행기 {owner} 에 귀속돼 있다 — 실행기 {row['executor_id']} 의 일 "
              f"#{row['id']} 결과로 묶지 않는다(토큰·세션 행·원장 없음)", file=sys.stderr, flush=True)
        return False
    sesstoken.bind_id8(conn, row["id"], id8)
    if row.get("issue_id") is not None:
        conn.execute("UPDATE issue_session SET executor_id=? WHERE issue_id=? AND bg_id=?"
                     " AND executor_id IN ('', ?)",
                     (row["executor_id"], row["issue_id"], id8, work.LOCAL_EXECUTOR))
        conn.commit()
    return True


def _rec_launch(conn, row, state, result):
    """발사의 기록 몫 — 새로 뜬 bg 세션 id 를 원장에 남긴다.

    **여기가 새 발사 기록의 유일한 자리인 것이 계약이다.** 발사 경로는 다섯이고
    (배치·이슈·콘솔 `/claude-run`·ntfy `subexec`·머지 리페어) 앞으로 더 생길 수
    있는데, 경로마다 기록을 심으면 빠뜨린 경로의 세션이 자동 정리
    (`batch.sweep_finished`)에서 영구히 빠지고 **그 증상이 "아무것도 안 된다"
    가 아니라 "조용히 쌓인다" 라 눈에 안 띈다**(독립 리뷰 2차 Critical — 세
    경로가 실제로 그 상태였다).

    once(`claude -p`)는 bg 세션이 아니라 id 가 안 실려 오고, 그때는 아무것도
    안 남는다(파서가 빈 값을 낸다) — 정리 대상도 아니라 맞는 동작이다. `done`(rc 0)일 때만 남긴다.

    원격 실행기의 `launch` 가 `failed`·`refused` 로 끝났으면 그 이슈 로그에 `[발사 실패]` 한 줄을 남긴다(이슈 #1267
    T9) — 부른 쪽은 「queued」 만 받았으니 사람에게 보이는 자리는 이 줄과 이슈 화면 경고 카드다."""
    if state in ("failed", "refused"):
        _log_launch_failure(conn, row, result)
    if state != "done":
        return
    result = result or {}
    id8 = result.get("id8") or ""
    # 귀속이 먼저다 — 남의 id8 이면 원장·세션 행·이어달리기 어느 것도 짓지 않는다(R2-C1). 세션 행은 아래
    # `record_team_launch` 가 이 일의 실행기 id 로 지으므로 묶기가 그보다 앞서도 남는 행이 같다.
    if not _bind_session(conn, row, id8):
        return
    _record_bg_id(id8, result.get("via") or "")
    if _remote(row) and claude_run.BG_ID_RE.match(id8) and (row.get("payload") or {}).get("session_row"):
        # 팀 모드 발사 — 부른 쪽은 「queued」 만 받았으니 세션 행은 여기서 짓는다(그 일의 실행기 id 로).
        import issues
        issues.record_team_launch(conn, row, id8, result.get("via") or "")
        # 이어달리기(이슈 #1159 Task 12) — 다른 묶인 이슈 잇기·잠금, 새 세대가 떴으니 옛 세대의 늦춘 정지.
        issues.record_relay_launch(conn, row, id8, result.get("via") or "")


EXECUTOR_RESTART_CMD = "systemctl --user restart watchdog-executor.service"


def executor_allows_unattended(conn, executor):
    """그 실행기가 무인 발사(`skip_perms`)를 받나 — 마지막 `hello` 의 `allow_skip_perms`(`executor.toml` 설정). 못
    읽으면 꺼짐. 실행기의 거절(`executor.check` 의 `unattended-off`)과 같은 값을 콘솔이 먼저 읽는 자리다."""
    r = conn.execute("SELECT hello FROM executor WHERE id=?", (executor,)).fetchone()
    try:
        hello = json.loads((r[0] if r is not None else "") or "{}")
    except ValueError:
        hello = {}
    return isinstance(hello, dict) and hello.get("allow_skip_perms") is True


def refusal_text(reason):
    """실행기 거절 코드(`executor.check`) → 사람 말과 고칠 길(이슈 #1315). 모르는 사유는 None — 그대로 보인다."""
    head, _, arg = str(reason or "").partition(":")
    if head == "unattended-off":
        return ("이 실행기는 권한 확인 생략(무인) 발사를 받지 않는다 — 「권한 확인 생략」 체크를 풀고 다시 발사하거나, "
                "그 실행기 머신 ~/.watchdog/executor.toml 에 allow_skip_perms = true 를 넣고 실행기를 다시 띄운다"
                f"({EXECUTOR_RESTART_CMD})")
    if head == "cwd-not-registered":
        return ("발사 폴더가 이 실행기에 묶인 저장소나 그 워크트리가 아니다 — 실행기 머신에서 "
                f"watchdog executor repo <체크아웃> 으로 묶고 실행기를 다시 띄운다({EXECUTOR_RESTART_CMD})")
    if head == "live-session" and arg == "?":
        return ("실행기가 세션 등록부를 못 읽어 이 이슈의 세션이 도는지 모른다 — 실행기 머신에서 claude agents 로 "
                "확인한 뒤 다시 발사한다")
    if head == "live-session":
        return f"이 이슈에 묶인 세션 {arg} 이 실행기 머신에서 아직 돈다 — 그 세션이 끝나거나 멈춘 뒤 다시 발사한다"
    if head == "bad-option":
        return (f"실행기가 모르는 발사 옵션({arg})이다 — 실행기가 콘솔보다 옛 판이다. 실행기를 갱신하고 다시 띄운 뒤 "
                "다시 발사한다")
    if head == "kind-not-in-this-executor":
        return "이 실행기가 이 종류의 일을 처리하지 않는다 — 실행기가 콘솔보다 옛 판이다. 실행기를 갱신하고 다시 띄운다"
    return None


def launch_failure_reason(result):
    """실패한 발사 일 결과의 사유 한 줄 — 거절 `reason`, 예외 `error`, 발사 출력 `out` 순. 실행기 거절 코드는 사람 말과
    고칠 길로 풀고 원시 코드를 괄호로 남긴다(`refusal_text`, 이슈 #1315). 그 밖의 원문은 앞 200자."""
    result = result if isinstance(result, dict) else {}
    reason = result.get("reason")
    text = refusal_text(reason) if reason else None
    if text:
        return f"{text} ({reason})"
    why = reason or result.get("error") or result.get("out") or ""
    if not why and "rc" in result:
        why = f"종료 코드 {result['rc']}"
    return " ".join(str(why).split())[:200] or "사유 없음"


def _log_launch_failure(conn, row, result):
    """원격 `launch` 실패의 이슈 로그 한 줄 — 같은 일 번호는 한 번만(정산이 두 번 와도)."""
    if row.get("kind") != "launch" or not _remote(row) or row.get("issue_id") is None:
        return
    import tracker
    head = f"[발사 실패] 일 #{row['id']} · "
    if conn.execute("SELECT 1 FROM issue_log WHERE issue_id=? AND substr(text, 1, ?)=?",
                    (row["issue_id"], len(head), head)).fetchone():
        return
    tracker.add_log(conn, row["issue_id"],
                    f"{head}실행기 {row['executor_id']} — {launch_failure_reason(result)}")


def _rec_resume(conn, row, state, result):
    """이어 띄우기의 기록 몫 — 깨운 세션은 `resume`, 옛 래퍼 사본이 대신 띄운 고아 세션은 실패여도
    `resume-stray` 로 원장에 남겨 자동 정리가 거둬 가게 한다(판정 P43). 팀 모드 대화가 세션을 되살렸을 때도
    (`chat` 결과에 `id8`) 같은 기록을 남긴다 — `chat` 의 기록 몫(`_rec_chat`)이 이것을 부른다."""
    result = result or {}
    if state == "done" and result.get("id8"):
        if _bind_session(conn, row, result["id8"]):
            _record_bg_id(result["id8"], "resume")
    elif state == "failed" and result.get("stray"):
        _record_bg_id(result["stray"], "resume-stray")


def _rec_chat(conn, row, state, result):
    """대화의 기록 몫 — 되살렸으면 이어 띄우기와 같은 기록(`_rec_resume`). 실행기가 산 세션이 없어 되살림을 거절했으면
    (`NO_LIVE_SESSION`, 머지 전 리뷰 I1) 그 이슈 로그에 한 줄 — 화면의 글 행은 「queued」 로 남으므로 전달 못 함이
    사람에게 보이는 자리는 이 줄이다."""
    _rec_resume(conn, row, state, result)
    reason = (result or {}).get("reason")
    if state == "refused" and reason == NO_LIVE_SESSION and row.get("issue_id") is not None:
        import tracker
        sid = str((row.get("payload") or {}).get("sid") or "")
        tracker.add_log(conn, row["issue_id"], f"[대화] 세션 {sid[:8] or '?'} 에 글(일 #{row['id']})을 전하지 못했다"
                                               " — 산 세션이 없고, 보낸 사람은 그 실행기에서 세션을 되살릴 수 없다")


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
# 대화가 세션을 되살렸으면(팀 모드, `chat` 결과의 `id8`) 이어 띄우기와 같은 기록 — 원장 `resume`, 토큰·세션 행
# 잇기(`_bind_session`). 되살림을 거절했으면 이슈 로그 한 줄. 개인 모드 대화의 결과는 `{}` 라 기록 몫이 할 일이 없다.
work.register("chat", _h_chat, record=_rec_chat)
work.register("code_mail", _h_code_mail)
work.register("repo_probe", _h_repo_probe, record=_rec_repo_probe)
