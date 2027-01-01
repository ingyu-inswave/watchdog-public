#!/usr/bin/env python3
"""관제소 상태 저장소 야간 백업(이슈 #531) — 사라지면 되살릴 수 없는 것만 담는다.

**왜 있나**(2026-09-12 실측): `~/.watchdog` 는 12GB 인데 통째로 gitignore 다
(`tools/watchdog/.gitignore:5`). `systemctl --user list-timers` 의 타이머 15개 중
백업은 **0개**였고 crontab 도 비어 있었다. 존재하는 유일한 사본은
`~/.watchdog/tracker.db.bak-i146`(2026-08-21, 972KB — 지금 5.2MB 의 19%) 한 장뿐이라,
타워가 죽으면 이슈 472건·`issue_log` 3,533행·리포트 422건·머지 요청 348건·
프로젝트 판본 80건이 **그날로 사라진다**.

**왜 12GB 를 다 담지 않나**: 12GB 중 운영 데이터는 5.2MB + 첨부 44MB 뿐이고
나머지는 전부 **재생성되는 캐시**다 — `code-cache` 2.7G(`git archive` 로 1.3초에
다시 푼다, `config.py:28` 이 "백업 대상도 아니다" 라고 이미 못박아 뒀다)·
`spk-*` 7.5G(venv·오디오 인박스·화자 캐시).
캐시를 담으면 백업이 12GB 가 되고, 그 크기면 아무도 안 돌린다 — **쓸모없는
백업을 만드는 가장 빠른 길이 전부 담는 것이다.**

`nightly`·`docs-stale` 는 캐시가 아니다(이슈 #1096). 둘 다 야간 잡의 산출물이었는데
143 컷오버(#630) 뒤로는 **타워에서 재생성되지 않는 얼어붙은 이력**이다 — 마지막 회차가
2026-09-23 이다. 콘솔의 옛 열람 라우트는 #961 에서 걷혀 이 디렉터리가 타워의 유일한
사본이다. 결정 782.4 의 대조로는 143 에 없는 `docs-stale` 앞쪽 회차(09-16 까지)가 타워에만
산다. 그래서 담는다.

담는 것(`sources()` 가 SOT) — **DB 와, DB 가 가리키는 본문 전부**:
- `tracker.db` — 이슈·로그·결정·머지 요청·알림 원장. 유일한 원본.
- `usage.db` — 토큰 사용량 시간 칸 합계(이슈 #20436). 대화 기록(`~/.claude/projects`)은 한 달쯤 뒤 지워지므로 그보다 옛
  행은 이 DB 에만 남는다(파일이 사라져도 행을 안 지운다). **파일이 있을 때만** 담는다 — 안 모은 관제소의 백업은 실패하지 않는다.
- **본문 트리**: `files/`(이슈 첨부 43개 44M)·`reports/`(리포트 본문 424개
  91M)·`project-files/`(1개), 그리고 켠 플러그인이 `reg.backup` 으로 내는 트리 —
  meetings 플러그인의 `meetings/`(회의록 167개 7.4M)·`memos/`(6개)(판 E),
  폰에서 바로 녹음한 생각의 글과 소리 `quick/`(이슈 #20744. 하루 10분이면 한 해 약 0.9GB 이고 스냅샷마다 전부 베낀다), 찍은 사진과 그 글 `photos/`(이슈 #20792).
  이 저장소는 전부 **"메타는 DB, 본문은 파일"** 구조라(`issue_file.py`·
  `issue_report.py` 머리말) DB 만 담으면 행은 살아 돌아오는데 링크가 전부 죽는다
  — 리포트 422행이 열리지 않는 상태가 "백업이 있다" 보다 나쁘다.
- **얼어붙은 이력 트리**: `nightly/`(야간 리포트 29일치 13.6MB)·`docs-stale/`(문서 낡음
  리포트 27일치 1.44GB) — 위 문단. 2026-10-15 실측.

**목적지는 원본과 다른 물리 디스크다**(2026-09-13 전환, 사용자 결정).
초판은 `~/.watchdog/backup` 이었는데 그건 원본과 같은 NVMe 라 막는 것이
*실수로 지움·논리적 손상* 뿐이고 **디스크 고장은 못 막았다** — 백업의 첫
번째 용도가 빠져 있었다. 지금은 `/srv/watchdog-backup`(`/dev/sda2`)이고
원본은 `/dev/nvme0n1p1` 이다. 그 성질이 조용히 깨지지 않게 `backup()` 이
매번 `st_dev` 를 재서 `meta.json` 에 남기고 같으면 경고한다 — 경로만 보고는
같은 디스크인지 알 수 없기 때문이다(둘 다 `/` 밑일 수도 있다).

**여전히 같은 호스트다.** 타워 자체가 사라지는 시나리오는 이 모듈이 안 덮는다 —
스냅샷을 다른 호스트로 옮기는 단계가 따로 있어야 한다(이 모듈 밖).

**왜 `cp` 가 아니라 sqlite backup API 인가**: `tracker.db` 는 WAL 이라(`tracker.py`
머리말) 아직 체크포인트되지 않은 최신 쓰기가 `-wal` 사이드카에 있다. 메인 `.db`
만 복사하면 그 쓰기를 놓치고, 복사 도중 체크포인트가 돌면 찢어진 파일이 남는다.
`bin/backfill-decisions._dry_run_copy` 가 같은 이유로 같은 처방을 쓴다.
"""
import datetime as dt
import json
import os
import shutil
import sqlite3
import time

# 본문 트리의 경로는 **그 본문을 쓰는 모듈이 든 상수**를 그대로 읽는다(복제하지
# 않는다). 그래야 경로가 옮겨져도 백업이 따라가고, 테스트에서는 `conftest.py` 의
# autouse 격리(`_isolate_reports_dir`·`_isolate_files_dir`, 플러그인 트리는 그 플러그인의
# `tests/isolate.py`)가 **그물에도 그대로 걸린다** — 상수를 복제하면 그 격리를
# 안 타서 테스트가 라이브 `reports/` 91MB 를 통째로 복사한다.
#
# 대가는 `issue_report`·`project_file` 이 `ui` 를 끌고 온다는
# 것이다(렌더 계층 결합). 저장소가 표준 라이브러리만 쓰므로 비용은 파싱뿐이고,
# 그 모듈들이 import 에서 깨지면 콘솔 자체가 이미 못 뜨는 상태라 조용한 고장이
# 되지는 않는다.
import config
import issue_file
import issue_report
import plugin_registry
import project_file
import sitecfg
import tracker
import wdhome

# 스냅샷이 쌓이는 자리. 두 가지를 동시에 만족해야 하는 경로다.
#
# ① **원본과 다른 물리 디스크**(2026-09-13 전환) — 머리말 참조. 디렉토리는
#    운영자가 만들어 둔다(이 모듈은 `<날짜>` 하위만 만든다). 없으면 `/srv` 가
#    root 소유라 `os.makedirs` 가 권한 오류로 크게 죽는다 — 조용히 홈으로
#    떨어지는 폴백을 두지 않은 건 그 폴백이 곧 "같은 디스크로 되돌아감"이라서다.
# ② **콘솔이 서빙하지 않는 자리** — 백업은 DB 통째라 그 안에 토큰·자격증명
#    문자열이 섞인 로그 본문이 있다. `console.Handler.do_GET` 은 경로 허용목록
#    으로만 분기하고(`/issues/<N>/file/`·`/briefing/`·`/code` …)
#    어떤 라우트도 이 자리를 도큐먼트 루트로 삼지 않는다. 새 라우트를 만들 때
#    이 자리를 서빙 루트로 삼지 마라 — `tests/test_state_backup.py` 가
#    "서빙 루트 어느 것과도 서로 포함하지 않는다"를 **양방향으로** 잰다
#    (한 방향만 재면 목적지를 상위 디렉토리로 올리는 실수를 놓친다).
#
# 자리는 site.toml `[backup] dir` 이다(이슈 #1051, 결정 1049.8). **비면 백업이 꺼진다** — `backup` 은
# 거절하고 `latest`·`prune` 은 아무것도 안 하며, 핵심 자체 점검(`selfcheck`)의 백업 점검도 빠진다.


def _site_backup_dir():
    """`[backup] dir` — 없거나 빈 값이면 "", 문자열이 아니거나 `~` 를 풀어도 절대 경로가 아니면 `SiteError`
    (`config._site_str` 와 같은 꼴). 상대 경로를 받으면 백업(타이머)과 점검(tick)이 각자의 작업 디렉터리
    아래를 보아 서로 다른 자리를 잰다 — 백업은 있는데 점검은 「한 장도 없다」, 또는 그 반대가 된다."""
    v = sitecfg.get("backup.dir")
    if v is None or v == "":
        return ""
    if not isinstance(v, str):
        raise sitecfg.SiteError(f"site.toml 의 backup.dir 는 문자열이어야 한다 — {sitecfg.site_path()}: {v!r}")
    path = os.path.expanduser(v)
    if not os.path.isabs(path):
        raise sitecfg.SiteError(f"site.toml 의 backup.dir 는 절대 경로(또는 ~ 로 시작)여야 한다 — "
                                f"{sitecfg.site_path()}: {v!r}")
    return path


BACKUP_DIR = _site_backup_dir()

# 보존 일수. 전례는 `worktree_archive.PRUNE_DAYS`(5)·`notify.KEEP_DAYS`(30)이고
# 둘 다 "되돌릴 창이 그만큼이면 된다" 로 정해졌다. 14 를 고른 이유는 **손상을
# 늦게 발견하는 경우**가 이 백업의 주 용도라서다 — 이슈 하나가 잘못 지워진 걸
# 일주일 뒤에 알아채는 일은 실제로 있고, 2주면 휴가 한 번을 덮는다. 비용은
# **하루치 144MiB**(2026-09-13 실측 `du -sb` 151,029,871B — DB 5.2MiB + 본문
# 트리 다섯 138.8MiB) × 14 ≈ 2.0GiB 인데 목적지 `/dev/sda2` 여유가 819G 라
# 제약이 아니다. **단위를 MiB 로 못박는다**: 같은 디렉토리가 `du -sh` 로는
# 147M 로 나오는데 그건 블록 점유(작은 파일 수천 개의 반올림)라 다른 잣대다 —
# 여기 적는 건 실제 바이트 쪽이다. 본문 트리가 커지면 다시 재라 —
# `reports/` 가 88.6MiB 로 가장 빨리 자란다.
# 2026-10-15 재측: 핵심·플러그인 트리 787MB(`reports/` 684MB) + 얼어붙은 이력 1.45GB
# ≈ 하루 2.24GB × 14 ≈ 31GB, 목적지 여유 808G. 스냅샷마다 통째 복사라 이력도 매일
# 다시 담긴다. 회차 시간은 10-15 04:00 회차가 11초였고, 이력을 더한 한 장을 NVMe 임시
# 목적지에 뜬 실측이 3초였다(목적지 `/dev/sda2` 도 SSD 다).
KEEP_DAYS = 14

# 얼어붙은 이력(머리말) — 쓰던 야간 잡이 143 으로 옮겨 가 타워에는 이 경로를 든 모듈이 없다.
# 그래서 여기 적는다. 테스트는 `conftest._isolate_state_backup` 이 임시 경로로 돌린다.
NIGHTLY_DIR = wdhome.path("nightly")
DOCS_STALE_DIR = wdhome.path("docs-stale")

# 행 수를 대조할 표 — **DB 마다 다르다**(`sources()` 의 넷째 칸). 전수가 아니라 "껍데기가 아님"을 재는
# 최소 집합이다: `integrity_check` 는 페이지 구조만 보므로 **빈 DB 도 ok 를 낸다.**
# tracker 는 이슈 본문·이력·리포트 메타·머지 이력·프로젝트 판본이 서로 다른 쓰기
# 경로를 타므로 다섯이면 "한 경로만 담겼다" 는 사고를 잡는다. DB 를 하나 더 담으면
# 그 DB 의 표를 따로 적어라 — **비워 두면 그 DB 는 행 수 대조를 아예 안 받아** 빈
# 사본이 그대로 통과한다.
VERIFY_TABLES = ("issue", "issue_log", "issue_report", "merge_request",
                 "project_rev")

# `usage.db`(토큰 사용량 모으기, 이슈 #20436)의 대조 표 — 파일 목록과 시간 칸 합계. 빈 DB 도 ok 를 내는 점은 같다.
USAGE_VERIFY_TABLES = ("file", "use")

# 만료분 지우기를 멈추는 때 — 회차가 시작한 뒤로 센다(이슈 #20872). 유닛 시한(`backup-state.service` 의
# `TimeoutStartSec`)보다 짧아야 한다. 넘으면 다 뜬 회차가 지우다 죽어, 스냅샷을 못 뜬 밤과 똑같이 실패로 선다.
PRUNE_STOP_SEC = 45 * 60
# 지우기로 정한 스냅샷의 이름 머리. 먼저 이름을 바꾸고 지운다 — 바꾸지 않고 지우다 끊기면 `meta.json` 이 먼저 사라진
# 반쪽이 남아, 폴더 시각이 방금이라 가장 새 스냅샷으로 세이고 보존 기간만큼 더 산다(2026-12-31 실측 5.1GB).
DELETING = ".deleting-"

# sqlite 가 다른 쓰기를 기다리는 상한. 백업은 읽기 트랜잭션만 열지만 WAL 에서도
# writer-writer 가 아닌 **스키마 잠금**은 남는다. 야간이라 넉넉히 준다.
BUSY_TIMEOUT_SEC = 30


def sources():
    """이번 스냅샷이 담을 것 — `(종류, 이름, 원본 경로, 대조할 표)` 목록.

    경로를 **호출 시점에** 읽는다(모듈 전역에 박지 않는다). `tracker.DB_PATH`·
    `issue_file.FILES_DIR` 은 테스트가 `conftest.py` 의 autouse 픽스처로 임시
    경로에 묶어 두는 값이라, import 시점에 박으면 그물이 **라이브 파일을 백업**
    한다(`config.SWEEP_KEEP_DIR` 를 두 곳에서 패치해야 했던 `_isolate_sweep_paths`
    의 사고가 정확히 이 모양이다). 겸사겸사 쓰는 쪽(`issue_file`)과 담는 쪽이
    같은 상수를 보게 되어 경로가 옮겨져도 백업이 따라간다.

    **여기 없는 것이 곧 제외다** — 이 목록은 담을 것만 적는 허용목록이라, 빼고
    싶은 것은 안 적으면 된다. `~/.watchdog/talk`(대화 발화 캐시, 이슈 #619)와
    `~/.watchdog/code-cache`(ref 스냅샷)가 그 자리다: 둘 다 원본에서 다시 만드는
    파생물이고, 하루 144MiB 백업을 63MB 파생물로 늘릴 이유가 없다. 지워지면
    `talk-index.timer` 가 다시 만든다."""
    return _core_sources() + _plugin_sources()


def _core_sources():
    """핵심 대상 — 플러그인 백업 이름 검사(`plugin_registry._backups_check`)도 이 이름들을 읽는다.

    `usage.db`(토큰 사용량, 이슈 #20436)는 **파일이 있을 때만** 담는다 — 안 모은 관제소의 백업이 실패하면 안 된다."""
    usage = ([("db", "usage.db", config.USAGE_DB_PATH, USAGE_VERIFY_TABLES)]
             if os.path.exists(config.USAGE_DB_PATH) else [])
    return [
        ("db", "tracker.db", tracker.DB_PATH, VERIFY_TABLES),
        *usage,
        # 본문 트리 — DB 의 메타가 가리키는 실물. 스냅샷 안 이름은 원본
        # 디렉토리 이름과 같게 둔다(RESTORE.md 의 `cp` 가 그대로 읽힌다).
        ("tree", "files", issue_file.FILES_DIR, ()),
        ("tree", "reports", issue_report.REPORTS_DIR, ()),
        ("tree", "project-files", project_file.FILES_DIR, ()),
        # 얼어붙은 이력 — 143 컷오버 뒤 타워에서는 재생성되지 않는다(머리말).
        ("tree", "nightly", NIGHTLY_DIR, ()),
        ("tree", "docs-stale", DOCS_STALE_DIR, ()),
    ]


# 팀 서버(이슈 #2294 판 B 3.12)가 담는 것 — DB 와 그 DB 가 가리키는 본문 두 트리뿐이다. `_core_sources` 의 나머지
# (`nightly`·`docs-stale` 는 `~/.watchdog` 아래로 박혀 있고, `project-files` 도 그 아래가 기본이다)와
# 플러그인 몫은 서버에 없는 자리라 담지 않는다. `bin/backup-state --server` 가 `backup(targets=server_sources())` 로 부른다.
# 대조 표에 `team_change`(서버 변경 일지)를 넣는다 — 서버의 쓰기는 모두 그 표에 한 행을 남기므로 빈 일지가 곧 껍데기다.
SERVER_VERIFY_TABLES = ("issue", "issue_log", "issue_report", "team_change")


def server_sources():
    """팀 서버가 담을 것 — `tracker.db`·`reports`·`files` 셋. 경로는 `sources()` 와 같이 부를 때 읽는다(서버 유닛이
    `WATCHDOG_TRACKER_DB`·`WATCHDOG_REPORTS_DIR`·`WATCHDOG_FILES_DIR` 을 서버 상태 디렉터리 아래로 심는다)."""
    return [
        ("db", "tracker.db", tracker.DB_PATH, SERVER_VERIFY_TABLES),
        ("tree", "reports", issue_report.REPORTS_DIR, ()),
        ("tree", "files", issue_file.FILES_DIR, ()),
    ]


# 복원 차례 글(`_restore_md`)에 적는 운영 글자 — 멈추고 다시 띄울 유닛, 되돌릴 DB 자리, 담지 않은 것. 기본은 관제소
# 콘솔 몫이고(옛 글자 그대로), 팀 서버는 `SERVER_RESTORE` 를 넘긴다(이슈 #2294 판 B 3.12). `db` 가 None 이면 그 스냅샷이
# 담은 DB 의 원본 경로(`meta`)를 쓴다.
CONSOLE_RESTORE = {
    "title": "관제소 상태 저장소",
    # 이름 있는 벌(이슈 #20204)은 유닛 이름에 벌 접미가 붙는다 — 기본 벌 글은 옛 글자 그대로.
    "stop": (config.unit_name("console.service"), config.unit_name("batch.timer")),
    "db": wdhome.shown("tracker.db"),
    "after_copy": (),
    "skipped": (
        "- **캐시 전부** — `code-cache`·`spk-*`·`cache`. 재생성된다.",
        "  `nightly`·`docs-stale` 는 캐시가 아니라 위에서 되살린다 — 143 컷오버 뒤",
        "  타워에서는 재생성되지 않는 이력이다.",
        "- `token`·`jira-cred`·`iptime_pw` 등 자격증명 — 일부러 뺐다.",
        "- `app-console-id` — 폰 앱 알림 표지. DB 만 되돌리면 이 파일이 없어 알림이 멈추고(설정 「폰 앱」 카드에 까닭이 뜬다) 폰에서 앱을",
        "  열면(로그인이 풀렸으면 로그인도 하면) 돌아온다. 일부러 뺐다 — DB 복사본이 산 폰을 울리지 못하게 하는 표지다.",
        "- `app-push-key.pem` — 폰에 바로 보내는 알림 키. 비밀이라 뺐다. 바로 보내기를 켠 관제소를 키 파일이 없는 자리에 되살리면 알림이 멈춘다.",
        "  설정 「폰 앱」 카드에서 「키 새로 만들기」를 누르고 폰에서 앱을 열면 돌아온다.",
    ),
}
SERVER_RESTORE = {
    "title": "팀 서버 DB",
    "stop": ("watchdog-server.service", "watchdog-server-backup.timer"),
    "db": None,
    # 되돌리면 순번이 뒤로 간다 — 세대를 바꿔야 콘솔이 그 뒤의 변경을 받는다(판 B 3.4).
    "after_copy": (
        "",
        "# 세대를 바꾼다 — 안 바꾸면 콘솔이 이미 지난 순번이라 되돌린 뒤의 변경을 못 받는다",
        "watchdog-server new-epoch",
        "",
        "# 팀원 요청 파일(ask-files)은 스냅숏에 없다 — 같은 머신에서 DB 만 되돌렸다면 files 와 같은 부모 폴더의",
        "# ask-files 를 비운다(폴더가 남으면 스냅숏 뒤에 끈 파일 링크가 다시 열린다. 행 없는 본문은 서버가 안 치운다)",
    ),
    "skipped": (
        "- 팀원 요청 파일 본문(`ask-files`, 첨부 트리 `files` 와 같은 부모 폴더) — 기한이 지난 본문이 14일 남는 사본에 살아",
        "  있지 않게 일부러 뺐다. 되돌린 뒤 요청의 파일 링크는 「파일이 없다」를 보인다(요청과 파일 줄은 DB 에 남는다).",
        "- 사이트 설정(`site.toml`)과 GitHub 앱 비밀값 파일 — 자격증명은 일부러 뺐다.",
        "- 로그인 세션은 DB 에 들어 있어 함께 되살아난다(만료 규칙은 그대로다).",
    ),
}


def _plugin_sources():
    """켠 플러그인의 백업 대상(판 E, `reg.backup`) — 콘솔 밖(`bin/backup-state`)이면 여기서 싣는다.
    경로 함수도 부를 때 읽는다(위 `sources()` 와 같은 이유)."""
    plugin_registry.load_headless(("backups",))
    return [(k, n, fn(), ()) for _p, k, n, fn in plugin_registry.BACKUPS]


def plugin_failures():
    """켰는데 백업 자리를 못 넣은 플러그인 {이름: 사유} — `sources()` 를 부른 뒤에 읽는다.

    등록부는 플러그인 실패를 stderr 한 줄로 삼키므로 그 트리는 `sources()` 에서 그냥 빠진다. 그대로
    두면 `_judge_degradation` 눈에는 은퇴한 원본과 같아 조용히 초록이 되고, 보존 기간이 지나면
    정리가 그 트리를 든 마지막 스냅샷까지 걷어 간다. 그래서 「켰는데 깨짐」만 따로 받아 퇴화로 낸다
    — 안 켠 플러그인(`WATCHDOG_PLUGINS` 에서 뺌)은 여기 없다."""
    return {n: why for (n, k), why in sorted(plugin_registry.HEADLESS_FAILED.items())
            if k == "backups"}


def _same_device(a, b):
    """두 경로가 같은 물리 장치에 있나 — 못 재면 `None`.

    **경로만 보고는 알 수 없다**: `/srv/watchdog-backup` 과 `~/.watchdog` 는
    글자로는 완전히 다른데 파일시스템 배치에 따라 같은 디스크일 수 있다(여기서는
    `/dev/sda2` vs `/dev/nvme0n1p1` 로 다르다 — 2026-09-13 실측 `st_dev` 2050 vs
    66305). 목적지를 다른 디스크로 옮긴 것이 이 판의 결정 자체라, 그 성질이
    조용히 깨지는 걸 막으려면 **매번 재서 기록**해야 한다.

    같다고 실패시키지는 않는다 — 같은 디스크 백업도 없는 것보다는 낫고, 여기서
    죽이면 그날 백업이 통째로 사라진다. 대신 `meta.json` 과 경고로 남긴다."""
    try:
        return os.stat(a).st_dev == os.stat(b).st_dev
    except OSError:
        return None


def _alloc_dir(day):
    """`<BACKUP_DIR>/<day>` — 이미 있으면 `-2`, `-3` … 형제를 낸다. **절대 안 덮는다.**

    `worktree_archive._alloc_archive_dir` 과 같은 규칙이고 같은 이유다: 하루에
    두 번 도는 일은 실재하고(사람이 손으로 한 번 + 타이머가 한 번), 덮어쓰기로
    만들면 **두 번째 실행이 첫 백업을 파괴**한다 — 안전망이 재시도에 자기 자신을
    부순다. 접두가 날짜라 목록은 여전히 시간순으로 읽힌다.

    이것이 "두 번 돌려도 안전하다" 의 뜻이다 — 두 번째 실행은 첫 스냅샷을 읽지도
    쓰지도 않는다. 늘어난 형제는 `prune` 이 보존 기간으로 걷어 간다."""
    base = os.path.join(BACKUP_DIR, day)
    if not os.path.exists(base):
        return base
    n = 2
    while os.path.exists(f"{base}-{n}"):
        n += 1
    return f"{base}-{n}"


def _sqlite_backup(src, dst):
    """`src.backup(dst)` 한 줄을 함수로 뗀 자리 — **그물이 여기를 흔들 수 있어야
    한다.**

    `sqlite3.Connection` 은 불변 타입이라 테스트가 `backup` 메서드를 갈아 끼울 수
    없다(실측 2026-09-13: `cannot set 'backup' attribute of immutable type`).
    이 seam 이 없으면 "사본이 원본보다 적다" 를 재현할 길이 아예 없고, 그러면
    아래 행 수 대조는 **지워도 스위트가 초록인 검사**가 된다 — 실제로 그 변이가
    한 번 살아남았고 그래서 이 함수가 생겼다. `calsync._run` 이 같은 이유로 떼어
    둔 자리와 같은 관용구다(옛 `nightly._run` 도 그랬다 — #742 에서 걷었다)."""
    src.backup(dst)


def _copy_db(src_path, dst_path, tables):
    """라이브 sqlite 를 읽기 전용으로 열어 스냅샷 1장을 뜬다. 검증 결과 dict 반환.

    세 가지가 한 함수에 묶여 있는 건 **셋이 같은 스냅샷을 봐야 하기 때문**이다.

    ① **읽기 트랜잭션 안에서 먼저 센다.** DB 는 살아 있다 — 이 세션 안에서만
       `issue` 가 472 → 473 으로 늘었다(2026-09-13 실측). 백업을 뜬 뒤 원본을
       다시 세면 그 사이 들어온 쓰기 때문에 숫자가 어긋나고, 그러면 대조가
       "가끔 틀리는 검사" 가 되어 아무도 안 믿게 된다. `BEGIN` 뒤 첫 읽기가
       스냅샷을 고정하고 `backup()` 이 그 스냅샷을 뜨므로 **같아야 정상**이다.
       어긋나면 그건 진짜 결함이다.
    ② `src.backup(dst)` — WAL 을 포함한 논리적 일관 사본(머리말 참조).
    ③ 사본을 `journal_mode=DELETE` 로 바꿔 **한 파일로 닫는다.** backup() 직후
       사본은 원본을 따라 WAL 모드라(실측), 그대로 두면 `-wal`·`-shm` 이 스냅샷
       디렉토리에 남는다. 그 둘을 손으로 지우면 **커밋된 페이지를 잃는다** —
       DELETE 전환이 체크포인트를 강제해 안전하게 한 파일로 만든다. 복원본을
       `tracker.connect()` 가 열면 다시 WAL 로 돌아간다(그 함수가 PRAGMA 를 건다).

    원본이 없으면 `None` — 없는 것을 담았다고 말하지 않는다."""
    if not os.path.exists(src_path):
        return None
    src = sqlite3.connect(f"file:{src_path}?mode=ro", uri=True,
                          timeout=BUSY_TIMEOUT_SEC)
    try:
        src.isolation_level = None          # 파이썬의 암묵 BEGIN 을 끈다
        src.execute("BEGIN")
        have = {r[0] for r in src.execute(
            "SELECT name FROM sqlite_master WHERE type='table'")}
        # **없는 표는 세어지지 않는다** — 기대 목록과 대조해 결손 자체를 결함으로
        # 센다. 이 줄이 없으면 표 이름이 바뀐 날(또는 오타를 낸 날) 행 수 대조가
        # 조용히 0건이 되고, 그 DB 는 `integrity_check` 만 받는 상태로 되돌아간다.
        missing = [t for t in tables if t not in have]
        before = {t: src.execute(f"SELECT COUNT(*) FROM \"{t}\"").fetchone()[0]
                  for t in tables if t in have}
        dst = sqlite3.connect(dst_path)
        try:
            _sqlite_backup(src, dst)
            dst.execute("PRAGMA journal_mode=DELETE")
        finally:
            dst.close()
        src.execute("COMMIT")
    finally:
        src.close()

    chk = sqlite3.connect(f"file:{dst_path}?mode=ro", uri=True)
    try:
        integrity = [r[0] for r in chk.execute("PRAGMA integrity_check")]
        after = {t: chk.execute(f"SELECT COUNT(*) FROM \"{t}\"").fetchone()[0]
                 for t in before}
    finally:
        chk.close()

    mismatch = {t: [before[t], after[t]] for t in before if before[t] != after[t]}
    return {"bytes": os.path.getsize(dst_path), "integrity": integrity,
            "rows": after, "row_mismatch": mismatch, "missing_tables": missing,
            "ok": integrity == ["ok"] and not mismatch and not missing}


# 트리마다 담지 않을 이름 — 그림의 줄인 사본과, 사진 묶음에서 아직 바뀌는 것(옮기는 세션이 쓰는 `read`, 세우거나 지우는 중인 폴더, 쓰다 만 파일).
# 복사하는 사이에 크기가 바뀌면 그날 백업이 통째로 버려진다.
SKIP = {"files": (issue_file.SMALL_DIR,), "photos": (issue_file.SMALL_DIR, "read", ".in-*", ".del-*", "*.tmp")}


def _copy_tree(src_dir, dst_dir, skip=()):
    """디렉토리 통째 복사 + 크기 대조. 검증 결과 dict 반환(원본 없으면 None). `skip` 은 담지 않을 이름들이다.

    **사본 쪽을 걸으며 원본과 크기를 맞춰 본다.** 방향이 중요하다 — 복사 도중
    새로 들어온 첨부가 사본에 없는 건 정상(스냅샷은 한 시점이다)이지만, 사본에
    있는 파일의 크기가 원본과 다르면 그건 **찢어진 복사**라 진짜 결함이다.
    복사 뒤에 원본에서 사라진 파일은 대조에서 빼고 센다(지워진 게 정상이고,
    우리 사본이 오히려 그걸 들고 있는 쪽이다).

    **복사 도중 사라진 파일은 치명이 아니다.** `copytree` 는 통째로 성공하거나
    통째로 던진다 — 04:00 에 누가 리포트 한 장을 지우면 그 한 장 때문에
    `backup()` 의 `rmtree` 가 돌아 **이미 성하게 뜬 `tracker.db` 스냅샷까지
    버려진다.** 위 문단이 이미 "스냅샷은 한 시점이다" 라고 말한 바로 그 경우라,
    사라진 항목은 `vanished` 에 적어 두고 계속 간다. 가른 기준은 예외 타입이
    아니라 **"지금 원본에 그게 있나"** 다 — `copytree` 가 개별 오류를 문자열로
    납작하게 눌러 모아 던지므로 타입이 남지 않고, 애초에 재야 할 성질이 그것이다.
    권한 오류처럼 원본이 멀쩡한데 못 읽은 것은 종전대로 치명이다.

    **트리가 뿌리째 사라진 것은 그 관용 밖이다.** 봐주는 것은 *한 장*이 빠진
    스냅샷이지 **빈 스냅샷**이 아니다. `copytree` 는 `scandir` 을 먼저 하므로
    트리가 사라지는 순간이 둘인데, `isdir` 전이면 `None`(= 원본 없음)이고
    목록을 잡은 뒤면 여기로 온다 — 안 가르면 `04:00` 의 `rm -rf` 가 1~2초
    차이로 경보가 갈린다. 그때 나가는 보고는 `files 0 · ok True` 라 스냅샷
    안에 **빈 껍데기 디렉토리**가 서고, 그게 머리말이 말한 "목록엔 있는데 열면
    없는" 상태다 — 회차는 0 으로 나가고 정리까지 돌아 본문을 아직 든 마지막
    사본이 14일 뒤 걷힌다. 뿌리가 없으면 담은 게 아니다."""
    if not os.path.isdir(src_dir):
        return None
    vanished = []
    try:
        # `ignore_dangling_symlinks` 를 **켜지 않는다.** 켜면 끊어진 링크가
        # `continue` 로 조용히 빠져 아래 `vanished` 에 한 줄도 안 남는데, 그건
        # 이 함수가 약속한 "못 담은 것을 스냅샷이 스스로 말한다" 와 어긋난다.
        # 끄면 `copy2` 가 링크를 따라가다 실패해 오류 목록에 실리고, 그 항목은
        # `os.path.exists`(링크를 따라간다)가 False 라 치명이 아니라 `vanished`
        # 로 떨어진다 — 관용은 그대로 받되 기록이 남는다.
        shutil.copytree(src_dir, dst_dir, ignore=shutil.ignore_patterns(*skip) if skip else None)
    except FileNotFoundError:
        # 트리 **자체**가 isdir 확인과 복사 사이에 사라졌다(scandir 이 먼저라
        # 사본은 아직 아무것도 안 생겼다). 없는 것을 담았다고 말하지 않는다 —
        # `None` 이면 "원본 없음" 이고, 어제 담았던 트리라면 `degradations()`
        # 가 그걸 퇴화로 잡는다.
        shutil.rmtree(dst_dir, ignore_errors=True)
        return None
    except shutil.Error as e:
        # `e.args[0]` 은 `[(src, dst, why), …]` — 항목 단위로 갈라 본다.
        for src, _dst, _why in e.args[0]:
            if os.path.exists(src):
                raise                       # 원본은 멀쩡한데 못 담았다 — 치명
            vanished.append(os.path.relpath(src, src_dir))
        if not os.path.isdir(src_dir):
            # 뿌리째 사라졌다 — 위 문단. `isdir` 전에 사라진 경우와 **같은
            # 답**을 내야 경보가 초 단위 타이밍에 안 갈린다. 만들다 만 빈
            # 껍데기는 남기지 않는다(스냅샷 안의 빈 디렉토리가 곧 거짓말이다).
            shutil.rmtree(dst_dir, ignore_errors=True)
            return None
    files, total, mismatch = 0, 0, []
    for root, _dirs, names in os.walk(dst_dir):
        for name in names:
            dst = os.path.join(root, name)
            size = os.path.getsize(dst)
            files += 1
            total += size
            src = os.path.join(src_dir, os.path.relpath(dst, dst_dir))
            if os.path.exists(src) and os.path.getsize(src) != size:
                mismatch.append(os.path.relpath(dst, dst_dir))
    return {"files": files, "bytes": total, "size_mismatch": mismatch,
            # 못 담은 것을 스냅샷이 **스스로 말한다** — 복원하는 사람이 "이건
            # 원래 없었나 못 담았나" 를 meta 로 판정할 수 있어야 한다.
            "vanished": sorted(vanished),
            "ok": not mismatch}


def _restore_md(day, out, meta, restore=None):
    """복원 레시피 — `worktree_archive` 와 같은 계약: **담지 못한 것을 말한다.**

    백업 디렉토리를 여는 사람은 대개 사고 직후라 문서를 찾을 여유가 없다.
    되살리는 명령이 스냅샷 옆에 있어야 백업이 쓸모를 갖는다.

    **본문 트리 명령은 `meta` 에서 뽑아 쓴다 — 손으로 나열하지 않는다.**
    나열하면 `sources()` 에 트리를 하나 더 넣은 날 그 트리만 레시피에서 빠지고,
    복원한 사람은 그게 빠졌다는 사실조차 모른다(이번 판이 잡으려는 실패 모양이
    정확히 그것이다). 원본 경로도 `meta` 가 든 값을 쓴다.

    멈출 유닛·DB 자리·담지 않은 것은 `restore`(기본 `CONSOLE_RESTORE`)가 정한다 — 팀 서버는 `SERVER_RESTORE` 를
    넘긴다(이슈 #2294 판 B 3.12). 글자를 여기 박으면 서버 스냅숏 옆에 콘솔 유닛을 멈추라는 글이 선다."""
    restore = restore or CONSOLE_RESTORE
    src = meta["sources"]
    dbs = [(n, r) for n, r in src.items() if r and "rows" in r]
    trees = [(n, r) for n, r in src.items() if r and "files" in r]

    db_dst = restore["db"] or next((r["source"] for n, r in dbs if n == "tracker.db"), "tracker.db")
    stop_units, stop_timers = restore["stop"]
    lines = [
        f"# 복원 — {restore['title']} ({day})",
        "",
        f"뜬 시각: `{meta['backed_up_at']}` · 보존 {KEEP_DAYS}일 · "
        f"목적지 `{meta.get('dest_root', out)}`",
        "",
        "## 되살리기",
        "",
        "**먼저 관제소를 멈춘다** — 도는 채로 덮으면 상주 콘솔이 옛 연결을 쥔 채",
        "새 파일에 쓴다.",
        "",
        "```bash",
        f"systemctl --user stop {stop_units}",
        f"systemctl --user stop {stop_timers}",
        "",
        "# 지금 것을 먼저 옆으로 치운다(덮어쓰기 전 되돌릴 자리를 만든다)",
        f"mv {db_dst} {db_dst}.before-restore",
        f"rm -f {db_dst}-wal {db_dst}-shm",
        "",
    ]
    for name, r in dbs:
        if name != "tracker.db":      # tracker 말고 담은 DB(usage.db) — 남은 사이드카를 치우고 덮는다
            lines.append(f"rm -f {r['source']}-wal {r['source']}-shm")
        lines.append(f"cp {os.path.join(out, name)} {r['source']}")
    if trees:
        lines += [
            "",
            "# 본문 트리 — 지금 것과 **합친다**(`-n`: 사본에 없는 최신 파일을",
            "# 안 지운다). 통째로 되돌리려면 대상 디렉토리를 먼저 치워라.",
        ]
        for name, r in trees:
            lines.append(
                f"cp -rn {os.path.join(out, name)}/. {r['source']}/"
                f"    # {r['files']}개 {r['bytes']:,}B")
    lines += list(restore["after_copy"])
    lines += [
        "",
        f"systemctl --user start {stop_units}",
        f"systemctl --user start {stop_timers}",
        "```",
        "",
        "`tracker.db` 는 한 파일로 닫혀 있다(`journal_mode=DELETE`) — `-wal`·`-shm`",
        "을 같이 옮길 필요가 없고, 관제소가 열면 다시 WAL 로 돌아간다.",
        "",
        "## 담지 않은 것",
        "",
        *restore["skipped"],
    ]
    same = meta.get("same_device_as_source")
    if same is True:
        lines += [
            "- ⚠ **원본과 같은 물리 디스크에 있다** — 디스크가 죽으면 이 백업도",
            "  같이 죽는다. 목적지가 잘못 잡혔다는 뜻이니 확인해라.",
        ]
    elif same is False:
        lines += [
            "- **다른 호스트의 사본은 아니다** — 원본과 다른 디스크에는 있지만",
            "  같은 머신이다. 머신이 통째로 사라지는 시나리오는 안 덮는다.",
        ]
    else:
        lines += [
            "- **디스크 분리 여부를 재지 못했다** — 같은 디스크일 수 있다.",
        ]
    lines.append("")
    return "\n".join(lines)


def _held(report):
    """이 보고가 **실제로 담은 것**인가 — 자리가 있었나가 아니라 *속이 있나*.

    "보고가 있으면 담은 것" 으로 세면 **비어 있는데 성한 것**이 통과한다:
    `rm -rf ~/.watchdog/reports/*`(디렉토리는 남긴다)는 `files 0 · ok True`
    를 내고, 행이 다 지워진 DB 는 `integrity_check` 가 그대로 `ok` 를 낸다
    (`VERIFY_TABLES` 주석: **빈 DB 도 ok 를 낸다**). 둘 다 `meta.json` 에는
    백업으로 서 있는데 열면 아무것도 없다 — 이 모듈이 막으려는 그 상태다.

    그래서 트리는 `files > 0`, DB 는 센 행의 합이 0 보다 클 때만 담은 것으로
    센다. **더 엄하게(어제 수 이상) 가지 않는 이유**는 회귀 판정의 반대쪽
    비용이다 — 이슈 하나를 지우거나 리포트 한 장을 치우는 정상 운영이 매번
    빨개지면 그 경보는 곧 아무도 안 보는 배경음이 된다(`_judge_degradation`
    머리말의 양치기 소년). 여기서 재는 건 **있음/없음**이지 양이 아니다."""
    if not report:
        return False
    if "rows" in report:                    # DB — `_copy_db` 의 보고
        return sum(report["rows"].values()) > 0
    return report.get("files", 0) > 0       # 본문 트리 — `_copy_tree` 의 보고


def _snapshot_dirs(root):
    """`root` 안의 스냅샷 디렉토리 경로 — 이름순. 못 읽으면 `None`(디렉토리
    자체가 없다), 있는데 비었으면 `[]`.

    **열거는 한 벌이다.** `_baseline`(퇴화 기준선)과 `latest`(신선도)가 같은
    자리를 훑는데 두 벌로 두면 "무엇이 스냅샷인가" 가 갈린다 — 한쪽만 파일을
    걸러내거나 한쪽만 OSError 를 삼키는 식으로 어긋나고, 그 어긋남은 둘 중
    하나가 조용히 0장을 보는 모양으로 나온다. `prune` 은 제 열거를 따로 두는데
    그쪽은 **지우는** 함수라 보존 규칙이 섞이면 안 되기 때문이다.

    디렉토리만 센다 — 사람이 옆에 둔 메모 파일을 스냅샷으로 세면 안 된다. 지우는 중인 자리(`DELETING`)도 뺀다."""
    try:
        names = os.listdir(root)
    except OSError:
        return None
    return [os.path.join(root, n) for n in sorted(names)
            if not n.startswith(DELETING) and os.path.isdir(os.path.join(root, n))]


def _dir_at(path):
    """`meta.json` 이 없는 자리의 시각 — 폴더 시각이되, 이름이 날짜면 그날 끝을 넘지 않는다. 지우다 끊긴 옛 스냅샷은 폴더
    시각이 지운 때로 갱신돼 있어(이슈 #20872) 그대로 믿으면 가장 새것이 된다."""
    at = os.path.getmtime(path)
    try:
        day = dt.datetime.fromisoformat(os.path.basename(path)[:10])
    except ValueError:
        return at
    return min(at, (day + dt.timedelta(days=1)).timestamp())


def run_word(start_at, root=None):
    """실패한 회차가 스냅샷은 남겼나 — 배치 화면과 백업 점검이 실패 옆에 적는 한 마디(이슈 #20872). 꺼진 백업이나 시작한 때를 모르면 빈 글.

    `start_at` 은 그 회차가 시작한 때(epoch)다. `meta.json` 은 다 담고 검증한 뒤에야 쓰므로, 그 파일이 시작 뒤에 쓰였으면
    뜬 것이다. 새것부터 보고 온전한 첫 장에서 멈춘다 — 백업 디스크가 바쁜 때에 부르는 자리라 다 읽지 않는다."""
    root = root or BACKUP_DIR
    if not root or not start_at:
        return ""
    for path in reversed(_snapshot_dirs(root) or []):
        try:
            wrote, meta = os.path.getmtime(os.path.join(path, "meta.json")), meta_of(path)
            at = dt.datetime.fromisoformat(meta["backed_up_at"])
        except (OSError, ValueError, KeyError, TypeError):
            continue
        if wrote >= start_at:
            return "스냅샷은 떴는데 빠진 것이 있다" if meta.get("degraded") else "스냅샷은 떴다"
        return f"스냅샷을 못 떴다(마지막 온전한 것 {at:%m-%d %H:%M})"
    return "스냅샷을 못 떴다(온전한 것이 한 장도 없다)"


def latest(root=None):
    """가장 최근 스냅샷 → `{'dir': str, 'at': epoch_float}` 또는 `None`(0장).

    **읽기만 한다** — 만들지도 지우지도 건드리지도 않는다. 감시기가 5분마다
    부르는 자리라(`selfcheck.gather`) 부작용 하나가 하루 288번 쌓이고, 무엇보다
    `prune` 과 같은 디렉토리를 보는 함수가 쓰기를 하면 안 된다.

    **이름이 아니라 시각으로 고른다.** 이름은 `YYYY-MM-DD[-N]` 이라 사전순이
    시간순과 *우연히* 같을 뿐이고, 같은 날 두 번 돈 밤의 `-2` 형제(`_alloc_dir`)나
    손으로 옮겨 둔 자리가 섞이면 바로 갈린다 — 이름으로 고르면 가장 낡은
    스냅샷을 '최신'이라 보고하고, 그 순간 신선도 경보가 통째로 눈이 먼다.

    시각은 `meta.json` 의 `backed_up_at` 이 정본이다(`prune` 이 같은 값을 만료
    판정에 쓴다 — 디렉토리 mtime 은 안의 파일을 나중에 건드리면 갱신된다).
    메타가 없거나 못 읽는 자리는 **빼지 않고** mtime 으로 센다: `meta.json` 을
    못 남기고 죽은 회차(SIGKILL·정전)도 *뜬 것은 뜬 것*이라, 빼고 세면 백업이
    도는 밤에 "스냅샷이 없다" 가 발행된다."""
    root = root or BACKUP_DIR
    if not root:
        return None                         # 백업 꺼짐 — 빈 자리를 현재 디렉터리로 읽지 않는다
    dirs = _snapshot_dirs(root)
    if not dirs:
        return None
    best = None
    for path in dirs:
        try:
            at = dt.datetime.fromisoformat(
                meta_of(path)["backed_up_at"]).timestamp()
        except (OSError, ValueError, KeyError, TypeError):
            try:
                at = _dir_at(path)
            except OSError:
                continue                    # 방금 사라진 자리 — 셀 근거가 없다
        if best is None or at > best["at"]:
            best = {"dir": path, "at": at}
    return best


def _baseline(root, skip=None):
    """**이 설치가 이미 담아 본 것** — 남아 있는 형제 스냅샷 전부의 합집합.

    `None` 이면 기준선 자체가 없다(갓 깐 머신·목적지를 막 옮긴 첫 밤).

    **왜 최신 한 장이 아니라 합집합인가.** 최신 한 장을 기준선으로 삼으면
    경보가 바로 다음 밤에 저절로 꺼진다 — 내일의 기준선이 오늘의 *이미 퇴화한*
    스냅샷이기 때문이다. 그러고 나면 14일 prune 이 본문 트리를 아직 들고 있는
    마지막 스냅샷을 조용히 걷어 가고, 그게 바로 이 판정이 막으려는 소실이다.
    합집합이면 퇴화가 이어지는 동안 불평도 이어지고, 불평하는 회차는 정리를
    건너뛰므로(`bin/backup-state`) 성한 사본이 발밑에서 사라지지 않는다.

    "담았다" 의 뜻은 `_held` 가 든다 — **보고가 있는 것이 아니라 속이 있는 것**
    이다. 자리만 있고 빈 사본을 기준선에 세면 그 다음 밤부터 빈 사본이 "어제도
    이만큼 담았다" 의 근거가 되어 판정이 제 꼬리를 문다."""
    dirs = _snapshot_dirs(root)
    if dirs is None:
        return None
    skip = os.path.normpath(os.path.abspath(skip)) if skip else None
    held, separate_disk, seen = set(), False, 0
    for path in dirs:
        if skip and os.path.normpath(os.path.abspath(path)) == skip:
            continue
        try:
            meta = meta_of(path)
        except (OSError, ValueError, KeyError):
            continue                        # 판정 근거 없음 — 기준선에 안 센다
        seen += 1
        held |= {n for n, r in (meta.get("sources") or {}).items() if _held(r)}
        if meta.get("same_device_as_source") is False:
            separate_disk = True
    if not seen:
        return None
    return {"held": held, "separate_disk": separate_disk}


def _judge_degradation(meta, base):
    """스냅샷 meta 를 기준선과 견준다 — 퇴화 사유 리스트(없으면 `[]`).

    **절대 기대치가 아니라 회귀로 잰다.** "`sources()` 에 있는데 디스크에 없으면
    실패" 로 만들면 갓 깐 관제소(`memos/` 도 `reports/` 도 아직 없다)가 매일
    밤 빨개지고, 그러면 아무도 그 경보를 안 본다 — 양치기 소년이 된 경보는 없는
    것보다 나쁘다. 그래서 **이 설치가 이미 담아 본 적 있는 것**보다 못 담았을
    때만 운다.

    은퇴한 원본은 퇴화가 아니다 — `sources()` 에서 빠지면 이 스냅샷의
    `meta["sources"]` 키에도 없으므로 자연히 조용해진다. 경보가 제 손으로 꺼지는
    길이 이것 하나뿐이어야 사람이 경보를 끄려고 백업을 끄지 않는다.

    **"있는데 비었다" 도 못 담은 것이다**(`_held`). 원본이 그 자리에 빈 채로
    있는 동안은 계속 운다 — 다시 채워지거나 `sources()` 에서 빠질 때까지다.
    트리가 통째로 사라진 경우와 같은 규칙이고, 같은 이유다: 경보가 스스로
    꺼지는 길을 하나 더 내면 그 길로 진짜 소실이 같이 빠져나간다."""
    # 켰는데 못 실은 플러그인은 기준선과 상관없이 퇴화다 — 은퇴(안 켬)와 달리 고장이고, 그 트리는
    # `sources` 키에도 없어 아래 회귀 판정이 못 본다(`plugin_failures`).
    reasons = [f"플러그인 {n} — 켰는데 못 실어 그 백업 대상이 이번 스냅샷에서 빠졌다({why})"
               for n, why in sorted((meta.get("plugin_failed") or {}).items())]
    if not base:
        return reasons                      # 기준선 없음 — 갓 깐 머신은 (고장 말고는) 조용하다
    for name, r in (meta.get("sources") or {}).items():
        if name in base["held"] and not _held(r):
            # 못 담은 것과 **빈 채로 담은 것**을 갈라 말한다 — 전자는 원본이
            # 사라졌다는 뜻이고 후자는 원본이 그 자리에 빈 채로 있다는 뜻이라,
            # journal 한 줄만 보고 사람이 어디를 볼지가 갈린다.
            reasons.append(f"{name} — 이전 스냅샷은 담았는데 이번엔 못 담았다"
                           if not r else
                           f"{name} — 이전 스냅샷은 담았는데 이번엔 빈 채로 담았다")
    if base["separate_disk"] and meta.get("same_device_as_source") is not False:
        reasons.append(
            "디스크 분리 — 이전 스냅샷은 원본과 다른 디스크에 있었는데 이번엔 "
            f"아니다(same_device_as_source={meta.get('same_device_as_source')})")
    return reasons


def degradations(out, root=None):
    """이 스냅샷이 *이미 담아 본 적 있는 것*보다 퇴화했는지. 퇴화 사유 리스트(없으면 []).

    기준선은 `root`(기본 `BACKUP_DIR`) 안에 **남아 있는 다른 스냅샷 전부**의
    합집합이다(`_baseline`). 판정 규칙은 `_judge_degradation` 이 든다 —
    `backup()` 이 `meta["degraded"]` 에 적어 두는 값과 **같은 함수**가 낸다.

    이 창구가 따로 있는 이유: `bin/backup-state` 가 뜬 직후에 이 값을 다시 물어
    종료코드를 정한다. 퇴화한 밤은 **0 이 아닌 코드로 죽고 정리를 건너뛴다** —
    "담았는데 사실은 반쪽" 을 초록으로 내보내면 리포트 422행이 안 열리는 상태가
    '백업이 있다' 로 몇 달 지나간다(머리말)."""
    return _judge_degradation(meta_of(out), _baseline(root or BACKUP_DIR, out))


def backup(now=None, *, targets=None, restore=None):
    """스냅샷 1장. 만든 디렉토리 경로 반환. 검증에 실패하면 예외.

    `os.makedirs(out)` 이후를 통째로 감싸는 것은 `worktree_archive.archive` 와
    같은 규칙이다 — 이 디렉토리를 만든 게 이 함수이니 담다가 죽어도 이 함수가
    치운다. **반쯤 담긴 스냅샷을 남기는 것이 최악**이다: 목록에는 백업이 있는
    것처럼 보이는데 정작 열면 없다. 지운 뒤 원래 예외를 그대로 다시 던진다.

    `targets` 는 담을 목록(`sources()` 꼴)이고 기본은 `sources()` 다. 팀 서버는 `targets=server_sources()` 와 복원 글
    재료 `restore=SERVER_RESTORE` 를 넘긴다(이슈 #2294 판 B 3.12). 목록을 넘기면 플러그인 몫을 싣지 않으므로
    `plugin_failed` 도 비어 있다."""
    explicit = targets is not None
    if not BACKUP_DIR:
        # 빈 자리로 `_alloc_dir` 를 지으면 상대 경로라 현재 디렉터리에 스냅샷이 떨어진다.
        raise RuntimeError("백업 꺼짐 — site.toml [backup] dir 가 비었다")
    stamp = now or dt.datetime.now()
    out = _alloc_dir(stamp.date().isoformat())
    os.makedirs(out)
    try:
        report = {}
        for kind, name, path, tables in (targets if explicit else sources()):
            dst = os.path.join(out, name)
            if kind == "db":
                report[name] = _copy_db(path, dst, tables)
            else:
                report[name] = _copy_tree(path, dst, SKIP.get(name, ()))
            if report[name] is not None:
                report[name]["source"] = path

        # 반드시 있어야 하는 것 — 없으면 스냅샷 자체가 무의미하다.
        if not report.get("tracker.db"):
            raise RuntimeError(f"tracker.db 를 못 담았다(원본 없음): {tracker.DB_PATH}")
        bad = [n for n, r in report.items() if r and not r["ok"]]
        if bad:
            raise RuntimeError(f"검증 실패: {', '.join(bad)} — {report}")

        meta = {"backed_up_at": stamp.isoformat(timespec="seconds"),
                "keep_days": KEEP_DAYS, "dest_root": BACKUP_DIR,
                # 디스크 분리는 **이 백업이 무엇을 막는가**를 정하는 성질이다.
                # 참이면 하드웨어 손실을 못 막는 상태로 되돌아간 것이다.
                "same_device_as_source": _same_device(out, tracker.DB_PATH),
                "sources": report,
                # 켰는데 못 실은 플러그인 — 그 트리는 위 `sources` 에 아예 없다(`plugin_failures`).
                "plugin_failed": {} if explicit else plugin_failures()}
        # 퇴화 판정은 **검증(`ok`/`bad`) 밖**이다: 퇴화는 방금 뜬 스냅샷을 버릴
        # 이유가 아니라(담은 것은 담은 것이다) 떠들고 정리를 멈출 이유다. 판정을
        # 여기서 meta 에 박아 두는 건 그래야 스냅샷 자신이 자기 상태를 말하기
        # 때문이다 — journal 은 며칠이면 돌아 나가지만 `meta.json` 은 남는다.
        # 기준선은 **형제들**이므로 아직 meta.json 이 없는 이 디렉토리를 세지
        # 않는다(`_baseline` 의 `skip`).
        meta["degraded"] = _judge_degradation(meta, _baseline(BACKUP_DIR, out))
        with open(os.path.join(out, "meta.json"), "w", encoding="utf-8") as f:
            json.dump(meta, f, ensure_ascii=False, indent=2)
        with open(os.path.join(out, "RESTORE.md"), "w", encoding="utf-8") as f:
            f.write(_restore_md(stamp.date().isoformat(), out, meta, restore))
    except BaseException:
        shutil.rmtree(out, ignore_errors=True)
        raise
    return out


def _rm_until(path, stop):
    """`path` 를 지운다. `stop`(`time.monotonic` 값)이 되면 멈춘다. 다 지웠으면 True.

    `shutil.rmtree` 는 중간에 멈출 길이 없다. 못 지운 항목은 종전(`ignore_errors`)처럼 넘어가고 남은 폴더로 드러난다."""
    for root, dirs, names in os.walk(path, topdown=False):
        for name in names + dirs:
            if stop is not None and time.monotonic() >= stop:
                return False
            p = os.path.join(root, name)
            try:
                if os.path.isdir(p) and not os.path.islink(p):
                    os.rmdir(p)
                else:
                    os.unlink(p)
            except OSError:
                pass
    try:
        os.rmdir(path)
    except OSError:
        pass
    return not os.path.exists(path)


def leftovers(root=None):
    """지우다 남은 스냅샷 수 — 다음 회차의 `prune` 이 이어 지운다."""
    try:
        return sum(n.startswith(DELETING) for n in os.listdir(root or BACKUP_DIR))
    except OSError:
        return 0


def prune(days=None, now=None, stop=None):
    """보존 기간(기본 `KEEP_DAYS`) 지난 스냅샷을 지운다. 다 지운 건수 반환.

    먼저 만료분의 이름을 `DELETING` 머리로 바꾸고 나서 지운다. `stop`(`time.monotonic` 값)이 되면 멈추고, 남은 것은
    다음 회차가 이어 지운다(`leftovers`). 이름을 바꾼 자리는 만료 판정이 끝난 것이라 나이를 다시 묻지 않는다.

    만료 판정은 디렉토리 mtime 이 아니라 `meta.json` 의 `backed_up_at` 이다 —
    mtime 은 안의 파일을 나중에 건드리면(RESTORE.md 옆에 메모 한 줄만 남겨도)
    같이 갱신돼 보존 기간이 조용히 늘어난다(`worktree_archive.prune` 이 같은
    이유로 같은 선택을 했다).

    **판정 근거가 없으면 지우지 않는다** — 삭제는 되돌릴 수 없고 이 함수가 하는
    일이 오직 삭제라서 애매한 쪽은 보존이다. 다만 그 기본값이 **한 자리에서만
    너무 넓었다**: SIGKILL·정전으로 죽은 회차는 `meta.json` 을 못 남기고, 그런
    디렉토리는 영영 안 지워져 147MiB 짜리가 한 장씩 쌓인다(실측 2026-09-13: 세
    개를 심고 `prune(days=0)` 이 0건을 지웠다).

    그래서 **`meta.json` 이 아예 없는 자리만** 나이로 본다: 보존 창보다 오래된
    것은 버려진 회차로 보고 지우고, **창 안이면 남긴다 — 지금 도는 회차일 수
    있다.** 위험한 쪽이 이쪽이다: `backup()` 은 다 담은 뒤에야 `meta.json` 을
    쓰므로, 창 안을 지우기 시작하면 **동시에 도는 백업을 먹는다.** 보존 창이 곧
    그 보호막이라 `days=0`(= 아무것도 보존하지 않겠다는 선언)에는 보호막도 없다.

    `meta.json` 이 **있는데 못 읽는** 자리는 종전대로 영영 보존한다 — 사람이 둔
    것일 수도, 메타를 반쯤 쓰다 죽은 것일 수도 있어 나이로 가를 근거가 없다."""
    if days is None:
        days = KEEP_DAYS
    if not BACKUP_DIR or not os.path.isdir(BACKUP_DIR):
        return 0
    cutoff = (now.timestamp() if now else time.time()) - days * 86400
    gone = []
    for name in sorted(os.listdir(BACKUP_DIR)):
        path = os.path.join(BACKUP_DIR, name)
        if not os.path.isdir(path):
            continue
        if name.startswith(DELETING):
            gone.append(path)
            continue
        try:
            with open(os.path.join(path, "meta.json"), encoding="utf-8") as f:
                meta = json.load(f)
            at = dt.datetime.fromisoformat(meta["backed_up_at"]).timestamp()
        except FileNotFoundError:
            # 판정 근거가 **없다** — 나이로 본다(위 머리말).
            try:
                at = _dir_at(path)
            except OSError:
                continue
        except (OSError, ValueError, KeyError):
            continue                        # 읽었는데 판정 불가 — 보존
        if at < cutoff:
            to = os.path.join(BACKUP_DIR, DELETING + name)
            try:
                os.rename(path, to)
            except OSError:
                to = path                   # 같은 이름이 남아 있다 — 종전처럼 그 자리에서 지운다
            gone.append(to)
    return sum(_rm_until(path, stop) for path in gone)


def meta_of(out):
    """스냅샷의 `meta.json`. 뜬 뒤에 무엇을 담았는지 묻는 유일한 창구다."""
    with open(os.path.join(out, "meta.json"), encoding="utf-8") as f:
        return json.load(f)


def summary(out):
    """사람이 journal 에서 한 줄로 읽을 요약(systemd oneshot 의 유일한 창구)."""
    meta = meta_of(out)
    parts = []
    for name, r in meta["sources"].items():
        if not r:
            parts.append(f"{name}=없음")
        elif "rows" in r:
            rows = " ".join(f"{t} {c}" for t, c in r["rows"].items()) or "표 없음"
            parts.append(f"{name}({r['bytes']:,}B · {rows})")
        else:
            # 복사 도중 원본에서 사라진 것도 말한다 — `meta.json` 에만 적어 두면
            # oneshot 유닛의 유일한 창구(journal)에는 안 나타난다.
            gone = r.get("vanished") or []
            parts.append(f"{name}({r['files']}개 {r['bytes']:,}B"
                         + (f" · 사라짐 {len(gone)}개" if gone else "") + ")")
    return " · ".join(parts)
