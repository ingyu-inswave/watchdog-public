"""google 플러그인의 테스트 격리 — 루트 conftest 의 `_plugin_isolation` 이 테스트마다 부른다.

루트 conftest 는 플러그인 모듈 이름을 모른다(경계 그물). 채팅(판 G 이사 커밋 1)은 막을 라이브 자원이
없다 — 표는 `tracker.DB_PATH` 격리를 따르고, 구글 왕복은 테스트가 `chat._run` 을 각자 갈아 끼운다.
달력(이사 커밋 2)은 둘을 막는다.

- `calsync._run` 으로 나가는 실 subprocess(진짜 `gcal.py`, 진짜 구글 API)를 항상 끊는다 — fail closed.
  옛 루트 conftest 의 `_isolate_calsync_run` 이다(아래 `_refuse` 주석).
- 콘솔이 실은 tick 표(`tick.TICKS`, 루트 conftest 가 테스트마다 사본으로 덮는다)에서 일정 임박 tick
  (`calendar`)을 뺀다. 그대로 두면 `tick.main()` 을 부르는 테스트(다른 플러그인 것 포함)가 진짜 일정
  조회를 돈다. 등록 자체는 `test_cal_plugin` 이 끈 콘솔(자식 프로세스)로 잰다.

오늘·비서·브리핑(이사 커밋 3)은 옛 루트 conftest 의 격리 셋을 가져왔다(docstring 째, 아래 함수 셋) —
회신 초안 체류 알림의 IMAP 막기, 브리핑 산출물 디렉터리, 브리핑이 읽는 메모리 색인."""
import pytest

import briefing
import briefing_paths
import calsync
import draftbox
import mail_drafts
import premeet
import tick

_GOOGLE_TICKS = ("calendar",)


def _refuse(argv):
    """`pull`·`push`·`pull_personal` 셋 다 `run = run or _run` 라 이 한 곳만 막으면 현재·미래의 모든
    경로가 같이 막힌다(Task 6 리뷰 확인 사고 — `sync()` 가 `pull_personal` 을 새로 부르게 됐는데
    `test_sync_runs_pull_then_push` 가 `pull`·`push` 만 스텁하고 `pull_personal` 을 안 막아, `run` 이
    `None` 으로 떨어져 실제로 개인 구글 캘린더를 읽었다 — 전체 스위트를 돌릴 때마다 매번).

    **조용히 빈 값을 돌려주는 스텁이 아니라 크게 실패시킨다** — 빈 리스트를 돌려주는 스텁은 주입을
    잊은 테스트를 "이벤트 0건으로 통과"처럼 보이게 해서, 그 테스트가 원래 재려던 것(이 함수는 이 argv
    로 이렇게 불린다)을 검증 없이 통과로 둔갑시킨다 — 그건 실패보다 나쁘다. 대신 요청한 argv 를 그대로
    담아 무엇을 안 막았는지 바로 보이는 에러를 던진다.

    **`RuntimeError` 가 아니라 `pytest.fail` 을 쓴다.** `calsync.py` 안의 `pull`·`push`·`pull_personal`
    은 각자 `except (RuntimeError, ValueError, OSError, subprocess.SubprocessError)` 로 자기 방어를 한다
    (리뷰 확인 — 처음엔 이 가드가 `RuntimeError` 를 던졌는데, 세 함수가 그걸 정상적인 "구글 API 실패"로
    흡수해 `{"upserted": 0, "error": "..."}` 를 돌려주고 조용히 넘어갔다 — 반환값을 안 보는 테스트는
    여전히 통과했다). `pytest.fail` 이 던지는 `_pytest.outcomes.Failed` 는 `Exception` 이 아니라
    `BaseException` 바로 아래라 저 `except` 어디에도 안 걸리고 곧장 테스트 실패로 뚫고 나간다 —
    **다음에 이걸 "단순화"한다고 도로 `RuntimeError` 로 바꾸면 안 되는 이유가 이거다.**

    자기 `run` 을 넘기는 테스트(대다수)는 `run = run or _run` 에서 `_run` 이 아예 안 불리므로 이 가드와
    안 부딪힌다. 진짜 subprocess 가 필요한 테스트는 자기 파일에서 `monkeypatch.setattr(calsync, "_run",
    ...)` 로 다시 덮으면 된다(이 격리보다 나중에 걸려 이긴다)."""
    pytest.fail(
        f"calsync._run 이 주입 없이 불렸다(argv={argv!r}) — 구글은 안 탄다. "
        "테스트에 run=lambda a: ... 을 넘겨라.")


def _refuse_draft(argv, **kw):
    pytest.fail("draftbox._run 이 주입 없이 불렸다 — 진짜 임시보관함은 안 탄다.")


def _refuse_mail_search(query):
    pytest.fail("premeet._gmail 이 주입 없이 불렸다 — 진짜 메일함은 안 탄다.")


def _no_real_reminder_side_effects(monkeypatch):
    """알림 트리거(이슈 #363)의 외부 왕복을 fail-closed 로 막는다(옛 루트 conftest 의 같은 이름).

    옛 `_no_real_nightly_side_effects`(야간 러너의 143 기동을 막던 자리 — #742 에서
    야간 트랙과 함께 걷었다)와 같은 사고를 막는 자리다 — `batch.run_due` 를
    실제로 부르는 테스트가 하나만 스텁을 잊으면 **IMAP 로그인·Confluence 조회가
    진짜로 돌고** `~/.watchdog/studio-license.json` 에 라이브 쓰기가 난다(구현 중
    실제로 그 파일이 쓰였고, 그 값이 「새 키 발급」 판정을 소진할 수 있었다 —
    판정을 레벨로 바꾼 뒤엔 값이 판정을 안 모르지만 오염은 그대로다).

    막는 자리는 `RUNNERS` 매핑이 아니라 각 모듈의 I/O 함수다 — 매핑을 바꿔치면
    "RUNNERS 가 진짜 함수를 가리킨다" 는 계약을 그물이 못 재게 된다. Studio 라이선스·DDL
    드리프트(같은 #363 꼴)의 막기는 edgesquare 플러그인의 `tests/isolate.py` 가 갖는다(판 D)."""
    def _refuse_imap(limit=None):
        pytest.fail("mail_drafts.fetch 가 주입 없이 불렸다 — IMAP 은 안 탄다. "
                    "발사를 재려면 batch.RUNNERS 에 스텁을 넣어라.")

    monkeypatch.setattr(mail_drafts, "fetch", _refuse_imap)


def _isolate_briefing_dir(monkeypatch, tmp_path):
    """tracker.DB_PATH 와 같은 이유(이슈 #559 Task 3) —
    브리핑 산출물 디렉터리를 라이브에서 뗀다. 개별 테스트가 잊어도 라이브
    `~/.watchdog/briefing/` 를 읽거나 쓰지 않는다."""
    monkeypatch.setattr(briefing_paths, "BRIEFING_DIR",
                        str(tmp_path / "briefing-test"))


def _isolate_briefing_memory_indexes(monkeypatch, tmp_path):
    """`_isolate_briefing_dir` 와 같은 이유(이슈 #602) — 브리핑이 읽는 프로젝트
    메모리 색인을 라이브에서 뗀다. 안 떼면 그물이 이 머신의 실제 `⏸` 줄 수에
    매인다. 없는 경로라 기본은 빈 목록이다."""
    monkeypatch.setattr(briefing, "MEMORY_INDEXES",
                        (str(tmp_path / "no-such-MEMORY.md"),))


def isolate(monkeypatch, tmp_path):
    monkeypatch.setattr(calsync, "_run", _refuse)
    monkeypatch.setattr(draftbox, "_run", _refuse_draft)      # 옛 자리의 메일 설정은 `WATCHDOG_HOME` 격리에 안 걸린다
    monkeypatch.setattr(premeet, "_gmail", _refuse_mail_search)
    monkeypatch.setattr(tick, "TICKS", [(n, f) for n, f in tick.TICKS if n not in _GOOGLE_TICKS])
    _no_real_reminder_side_effects(monkeypatch)
    _isolate_briefing_dir(monkeypatch, tmp_path)
    _isolate_briefing_memory_indexes(monkeypatch, tmp_path)
