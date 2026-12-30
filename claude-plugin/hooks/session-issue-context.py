#!/usr/bin/env python3
"""SessionStart 훅 — 이 세션이 붙어 있는 관제소 이슈를 주입한다(이슈 #378).

재개 세션과 이어달리기 세션이 자기 출처를 잃지 않게 한다. 붙은 사실은 DB 에
남아 있는데 세션 **안**에서는 그걸 볼 길이 없어서, 이어받은 세션이 "무슨
이슈였더라"를 사람에게 되묻는 왕복이 났다. 조회는 `bin/issue-attach` 하나로
한다 — 기록점도 조회점도 한 곳이다(`tools/watchdog/docs/sessions.md`).

**안 붙은 세션에는 아무것도 주입하지 않는다.** 세션 대부분이 이슈 없는
잡일이고(실측: 손 발화 316건 중 재료가 있는 것 9%), 매번 "이슈 없음"을
주입하면 그 줄이 신호가 아니라 배경이 된다. 조회 실패도 같다 — 조용히
넘긴다. 이 훅이 내는 것은 **주입문 하나뿐**이고, 어느 갈래로 빠지든 출력은
없고 rc=0 이다(세션 시작마다 도는 자리라 잡음이 곧 전역 오염이다).

**관제소는 `watchdog` 명령의 자리에서 찾는다**(플러그인 사본, 5단계 판 B). 플러그인 자리(배포
사본)는 관제소 트리가 아닐 수 있어(발행 클론·다른 배포 자리) 자기 위치로는 관제소를 못 센다 —
`lib/wdtree.py` 가 PATH 의 `watchdog` 를
따라가 트리를 푼다. 못 찾으면(관제소 없는 머신) 조회를 안 하고 출력 없이 끝난다.

**주입 형태는 JSON 이다** — 평문 stdout 은 SessionStart 에서 버려진다.
CLI 2.1.263 바이너리 실측: 훅이 JSON 이 아닌 것을 내면
`(t==="UserPromptSubmit"||t==="UserPromptExpansion")&&N!==""` 인 경우에만 그
문자열을 `additionalContext` 로 싣고 나머지 이벤트는 `answer:{}` 로 버린다.
같은 바이너리가 `hookEventName:C("SessionStart"),additionalContext:s()
.optional()` 스키마를 갖고 `case"SessionStart"` 에서 그 값을 읽는다. 그래서
평문 `echo` 관용구는 여기서 못 쓴다. 형태가 어긋난 JSON 은 조용히 버려지는 것이 아니라
"hook JSON output failed validation" 경고로 사람 화면에 뜬다. 지금 공식 문서는 SessionStart 평문도
싣는다고 적는다(판 D 5절) — JSON 은 두 판 어디서나 실린다.

**기다림은 3초로 자른다**(`TIMEOUT_SEC`). `bin/issue-attach` 자신의 HTTP
타임아웃은 30초라(Task 4 에서 10→30), 여기서 안 자르면 **관제소가 안 뜨는
날 이 머신의 모든 세션 시작이 최대 30초씩 멈춘다**(실측 2026-09-07: 닿을 수
없는 주소로 12초까지 매달려 있었다). 반대로 관제소 프로세스가 죽어 연결이
거절되면 0.04초에 끝난다(실측) — 흔한 실패는 원래 빠르고, 자르는 것이 막는
것은 드물지만 비싼 쪽이다. 3초를 고른 근거: 이 조회는 LAN HTTP GET 한 번 +
SQLite 읽기 하나라 정상값이 수십 ms 다(30배 여유). 짧아서 잘리면 결과는
"주입 없음" — 이슈가 안 붙은 세션과 **같은 그림**이라 사람이 손해 볼 것이
없고, 길어서 매달리면 붙지도 않은 세션까지 전부 그 값을 낸다.

**붙은 이슈가 모두 닫혔으면 다른 주입문을 낸다**(이슈 #20158). 턴 도중 죽은 지난 회차는 `claude agents` 에 막힌 채
남고, 사람이 fleet 화면에서 그것을 열면 데몬이 **처음 띄운 cwd**(대개 메인 체크아웃 — 워크트리는 이미 지워졌다)에서
되살린다. 평소 주입문(「결과는 issue-report·issue-close 로」)을 보면 그 세션은 닫힌 이슈의 일을 메인 체크아웃에서
이어 한다. 그래서 닫힌 이슈의 지난 회차라는 것과 하지 말 일을 적는다. 열린 이슈가 하나라도 섞였으면 평소 주입문이다 —
그 세션은 아직 일하는 이슈의 몫이다. 상태를 못 읽은 줄이 있으면 닫혔다고 하지 않는다(모르는 것은 평소대로).

**아이디어를 읽는 명령 한 줄**(이슈 #20744)은 이슈 세션과 대화 세션의 주입문에 붙인다. 정적인 팀 규칙에 두면 바로 녹음을
안 쓰는 관제소에도 실려서, 아이디어의 폴더가 있을 때만 붙인다. 플러그인을 켰는지는 여기서 안 잰다(명령이 말한다) — 재려면
관제소 트리의 설정 모듈을 실어야 하고 이 훅은 시한이 짧다."""
import json
import os
import re
import subprocess
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.realpath(__file__))), "lib"))
import wdtree  # noqa: E402 — 플러그인 lib/ 의 관제소 찾기

TIMEOUT_SEC = 3
# CLI 목록 줄의 표식(`★ #378 [open] 제목 (attach)`). 이슈 번호가 없는 줄은
# 안 싣는다 — "붙은 이슈가 없다"·앞으로 늘어날 안내문이 전부 여기서 걸린다.
# 형식을 통째로 앵커하지 않는 이유는 반대 방향의 사고를 막기 위해서다:
# 띄어쓰기 하나로 기능이 죽는 것보다, 못 알아본 줄을 안 싣는 편이 낫다.
ISSUE_RE = re.compile(r"#\d+")
HEAD = "이 세션은 관제소 이슈에 붙어 있다(★ 가 주 이슈):"
TAIL = ("결과는 `bin/issue-report`·`bin/issue-close --end <완료|절단|인계>` 로 그 이슈에 남긴다."
        " 사람에게 물을 것은 대화 글에만 적지 말고 `bin/issue-ask <번호> --short \"<물음>\"`(결과를 달 결정은 `--title …`)로 올린다.")
# 줄의 상태 칸(`#378 [open]`) — `bin/issue-attach` 가 이슈 상태를 그대로 싣는다(open·doing·hold·done)
STATE_RE = re.compile(r"#\d+\s+\[([a-z]+)\]")
CLOSED_STATE = "done"
# 머리는 사실만 말한다 — 이 훅은 resume 말고 compact·clear 에도 돌아, 이슈를 닫은 뒤 이어 돌던 세션이 압축될 때도 이 글을
# 받는다(독립 리뷰 Minor). 「사람이 열어 살아났다」고 단정하지 않는다
CLOSED_HEAD = "이 세션은 이미 닫힌 관제소 이슈에 붙어 있다 — 사람이 지난 회차를 열어 다시 살아났을 수 있다:"
CLOSED_TAIL = ("되살아난 세션이면 지금 디렉터리는 이 세션이 처음 띄워진 자리다 — 메인 체크아웃일 수 있고, 그때의 워크트리는 이미 없을 수 있다."
               " 그 이슈의 일을 이어 하지 마라 — 파일을 고치지 않고, 커밋하지 않고, 머지 요청(`bin/merge-request`)도"
               " `bin/issue-close` 도 하지 않는다."
               " 사람이 말을 걸면 그 이슈는 이미 닫혔다고 알리고 물은 것에만 답한다."
               " 일이 더 필요하면 새 이슈(`bin/issue-new`)를 만들자고 권한다.")


# 일반 대화(「대화」, 이슈 #20544) — `bin/issue-attach` 가 대화 행 끝에 `[대화]` 를 단다(없는 옛 콘솔이면 달리지 않아 지금과 같다).
# 이 세션은 이슈가 아니라 대화다: 리포트·닫기·합격선이 없고, 물음은 대화에서 바로 한다. 발사문 꼬리(`plainchat.tail`)와 같은 말이다.
CHAT_MARK_RE = re.compile(r"\)\s*\[대화\]\s*$")
CHAT_HEAD = "이 세션은 관제소 이슈가 아니라 대화에 붙어 있다(★ 가 주 대화):"
CHAT_TAIL = ("이슈가 아니라 대화다. 합격선, 리포트, 닫기가 없다."
             " 사람에게 물을 것은 대화에서 바로 묻는다. 다만 되돌리기 어려운 실행(배포, 지우기, 밖으로 보내기)의 승인은"
             " `bin/issue-ask <번호> --title … --wait` 로 결정 카드를 올린다."
             " 코드를 고칠 때는 워크트리에서 하고 검증 뒤 머지 큐에 올린다.")


THOUGHTS_LINE = ("사람이 폰에서 바로 녹음한 것(「아이디어」 화면, 옛 이름 「녹음한 생각」)은 `watchdog thoughts --since <날짜>` 로 읽는다"
                 "(「이번 주 아이디어를 정리해 줘」)."
                 " 이슈로 옮긴 뒤 지우려면 `watchdog issue-ask <번호> --approve thoughts --ids <id,id>` 로 승인을 청하고,"
                 " 사람이 승인하면 `watchdog thoughts --delete <이슈>.<순번>` 으로 지운다.")


def has_thoughts():
    """아이디어의 폴더가 있나 — 자리는 `plugins/meetings/thoughts.py` 의 `QUICK_DIR` 와 같게 잡는다."""
    return os.path.isdir(os.environ.get("WATCHDOG_QUICK_DIR") or os.path.join(wdtree.wd_home(), "quick"))


def is_chat_primary(lines):
    """주 줄(★, 없으면 첫 줄)이 대화인가. 대화 하나에 이슈가 곁들어 붙은 세션도 주 줄이 대화면 대화다."""
    main = next((ln for ln in lines if ln.lstrip().startswith("★")), lines[0])
    return bool(CHAT_MARK_RE.search(main))


def all_closed(lines):
    """붙은 이슈 줄이 모두 닫혔나. 상태 칸을 못 읽은 줄이 하나라도 있으면 False — 모르는 것을 닫혔다고 하지 않는다."""
    states = [STATE_RE.search(ln) for ln in lines]
    return bool(states) and all(m is not None and m.group(1) == CLOSED_STATE for m in states)


def build_context(stdout):
    """CLI 무인자 출력 → 주입문. 실을 줄이 없으면 **빈 문자열**. 붙은 이슈가 모두 닫혔으면 닫힌 이슈의 주입문이다."""
    lines = [ln.rstrip() for ln in (stdout or "").splitlines()
             if ISSUE_RE.search(ln)]
    if not lines:
        return ""
    extra = [THOUGHTS_LINE] if has_thoughts() else []
    if is_chat_primary(lines):
        return "\n".join([CHAT_HEAD] + lines + [CHAT_TAIL] + extra)
    if all_closed(lines):
        return "\n".join([CLOSED_HEAD] + lines + [CLOSED_TAIL])
    return "\n".join([HEAD] + lines + [TAIL] + extra)


def linked_output():
    """`bin/issue-attach` 무인자 stdout. 못 물어봤으면 빈 문자열.

    세션 id 부터 본다 — 없으면 CLI 가 어차피 rc=1 로 떨어지고, 그 갈래는
    프로세스 하나를 통째로 헛되이 띄우는 것이다. CLI 는 관제소 트리의 `bin/` 에서
    찾고(`wdtree.cli`), 트리가 없거나 실행 파일이 아니면 훅 전체가 no-op 이다
    (옛 relay 승계와 같은 게이트·같은 이유)."""
    if not (os.environ.get("CLAUDE_CODE_SESSION_ID") or "").strip():
        return ""
    attach = wdtree.cli("issue-attach")
    if not attach:
        return ""
    try:
        p = subprocess.run([attach], stdin=subprocess.DEVNULL,
                           capture_output=True, text=True,
                           timeout=TIMEOUT_SEC)
    except (OSError, subprocess.SubprocessError):
        return ""
    if p.returncode != 0:
        return ""                       # 오류는 stderr 로 갔다 — 주입 안 한다
    return p.stdout or ""


GATE_VERSION = "1"                # 인자가 없을 때 — 배포 앞에 뜬 세션은 제 옛 `hooks.json` 대로 인자 없이 부른다


def write_cap(argv=()):
    """멈춤 문 판 번호를 `<session-ctl>/<sid>/cap` 에 쓴다(이슈 #2112 판 2, 설계 5.7·결정 42).

    관제소는 이 파일이 있으면 이 세션에 멈춤 문(`session-stop-gate.sh`)이 있다고 본다. 관제소 없는 머신
    (`wdtree.tree()` 빈 값)엔 디렉터리를 만들지 않는다. 실패는 삼킨다 — 출력도 없다.

    번호는 `hooks.json` 의 명령이 인자로 준다: 1 멈춤, 2 멈춤과 작업 허가(이슈 #20676). 2 는 문의 시한이 사흘이라 기다릴 수 있다는
    말이라 시한과 같은 파일에서 와야 한다 — 여기 적으면 시한 5초로 뜬 세션도 압축 뒤에 2 를 적는다."""
    sid = (os.environ.get("CLAUDE_CODE_SESSION_ID") or "").strip()
    if not sid or not wdtree.tree():
        return
    root = os.environ.get("WATCHDOG_SESSION_CTL") or os.path.join(wdtree.wd_home(), "session-ctl")
    try:
        d = os.path.join(root, sid)
        os.makedirs(d, exist_ok=True)
        with open(os.path.join(d, "cap"), "w", encoding="utf-8") as f:
            f.write((argv[0] if argv and re.fullmatch(r"[0-9]{1,4}", argv[0]) else GATE_VERSION) + "\n")
    except OSError:
        pass


def main():
    ctx = build_context(linked_output())
    if not ctx:
        return
    json.dump({"hookSpecificOutput": {"hookEventName": "SessionStart",
                                      "additionalContext": ctx}},
              sys.stdout, ensure_ascii=False)


if __name__ == "__main__":
    try:
        write_cap(sys.argv[1:])
    except Exception:                                       # noqa: BLE001
        pass
    try:
        main()
    except Exception:                                       # noqa: BLE001
        pass
    sys.exit(0)
