"""session-issue-context.py — 이 세션은 붙어 있다 (SessionStart 주입).

플러그인 원본(`claude-plugin/hooks/`)을 직접 싣는다 — `bin/claude-test` 의 `plugin-hooks` 레인이 이 파일을 스크립트로
돌려 종료코드로 센다(이슈 #2294 판 A 작업 4 — claude-home `hooks/` 에서 옮겼다). 스크립트로 돌 때 아래 시험 둘을 부른다.

수리 라운드 3(이슈 #703) — 재개·이어달리기 세션이 이 훅의 주입문 **하나만**
보고 닫기를 칠 수 있다(원래 발사 프롬프트의 session_prompt 를 못 봤을 수
있다). `TAIL` 이 `bin/issue-close` 를 --end 없이 가리키면 그 세션은 409 를
맞는다."""
import importlib.util
import os

_WD = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))     # 관제소 디렉터리
_HOOK = os.path.join(_WD, "claude-plugin", "hooks", "session-issue-context.py")

spec = importlib.util.spec_from_file_location("sic", _HOOK)
sic = importlib.util.module_from_spec(spec)
spec.loader.exec_module(sic)
sic.has_thoughts = lambda: False       # 이 기계에 녹음한 생각의 폴더가 있으면 주입문 끝에 한 줄이 더 붙는다


def test_tail_points_close_to_end_flag():
    assert "--end <완료|절단|인계>" in sic.TAIL


def test_build_context_carries_the_end_pointer():
    """실제 주입문(HEAD+본문+TAIL)에도 살아서 붙는지 — 상수만 옳고 조립에서
    빠지면 세션은 여전히 못 본다."""
    ctx = sic.build_context("★ #703 [open] 종료 유형 (attach)\n")
    assert "--end <완료|절단|인계>" in ctx


def test_all_closed_issues_get_the_closed_context():
    """붙은 이슈가 모두 닫혔으면(이슈 #20158) 닫힌 이슈의 지난 회차라는 주입문이다 — 평소 꼬리(issue-close 가리킴)가 없고,
    하지 말 일과 새 이슈 권함이 선다. `bin/issue-attach` 의 줄 꼴(`★ #N [상태] 제목 (출처)`) 그대로 먹인다."""
    ctx = sic.build_context("★ #703 [done] 종료 유형 (launch)\n  #704 [done] 딸린 일 (attach)\n")
    assert ctx.startswith(sic.CLOSED_HEAD) and ctx.endswith(sic.CLOSED_TAIL)
    assert "#703" in ctx and "#704" in ctx and sic.TAIL not in ctx
    for word in ("이미 닫힌", "처음 띄워진 자리", "메인 체크아웃", "커밋하지 않고", "issue-close", "issue-new"):
        assert word in ctx, word


def test_mixed_or_unknown_state_keeps_the_usual_context():
    """열린 이슈가 하나라도 섞였거나 상태 칸을 못 읽은 줄이 있으면 평소 주입문이다."""
    for out in ("★ #1 [done] a (launch)\n  #2 [open] b (attach)\n",
                "★ #1 [doing] a (launch)\n",
                "★ #1 [done] a (launch)\n  #2 b (attach)\n"):
        ctx = sic.build_context(out)
        assert ctx.startswith(sic.HEAD) and ctx.endswith(sic.TAIL), out
    assert sic.build_context("aaaaaaaa — 붙은 이슈가 없다\n") == ""


def test_chat_primary_line_gets_the_chat_context():
    """일반 대화(이슈 #20544)는 `bin/issue-attach` 가 줄 끝에 단 `[대화]` 로 알아본다 — 이슈가 아니라 대화라고 말하고, 리포트·닫기를
    시키지 않으며, 되돌리기 어려운 실행의 승인은 결정 카드라는 줄을 남긴다."""
    ctx = sic.build_context("★ #9 [open] 배포 얘기 (launch) [대화]\n")
    assert ctx.startswith(sic.CHAT_HEAD) and ctx.endswith(sic.CHAT_TAIL) and "#9" in ctx
    assert "이슈가 아니라 대화" in ctx and "issue-ask" in ctx and "결정 카드" in ctx
    assert sic.TAIL not in ctx and "--end <완료|절단|인계>" not in ctx
    assert "합격선, 리포트, 닫기가 없다" in ctx and "issue-report" not in ctx and "issue-close" not in ctx


def test_chat_context_needs_the_mark_on_the_primary_line_only():
    """표식이 없으면(옛 콘솔·보통 이슈) 지금과 같고, 주 줄이 이슈면 곁들어 붙은 대화가 있어도 이슈 주입문이다. 제목이 표식을 흉내 내도
    속지 않는다 — 표식은 줄 끝의 `(출처)` 바로 뒤다."""
    for out in ("★ #9 [open] 배포 얘기 (launch)\n",
                "★ #1 [doing] a (launch)\n  #9 [open] 대화 (attach) [대화]\n",
                "★ #1 [doing] 제목 [대화] (launch)\n"):
        ctx = sic.build_context(out)
        assert ctx.startswith(sic.HEAD) and ctx.endswith(sic.TAIL), out
    ctx = sic.build_context("  #1 [open] a (commit)\n★ #9 [open] 배포 얘기 (launch) [대화]\n")
    assert ctx.startswith(sic.CHAT_HEAD)


if __name__ == "__main__":
    test_tail_points_close_to_end_flag()
    test_build_context_carries_the_end_pointer()
    test_all_closed_issues_get_the_closed_context()
    test_mixed_or_unknown_state_keeps_the_usual_context()
    test_chat_primary_line_gets_the_chat_context()
    test_chat_context_needs_the_mark_on_the_primary_line_only()
    print("ok")
