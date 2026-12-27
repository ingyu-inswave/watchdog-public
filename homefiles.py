"""`~/.watchdog` 의 이름마다 쓰는 쪽(이슈 #20676 판 6, 설계서 7절).

이름은 상태 뿌리 아래 첫 칸이다. 코드에 새 이름을 쓰면 핵심은 `SIDES` 에, 플러그인만 쓰는 이름은 그 폴더의 `homefiles.toml` 의
`[sides]` 에 `"이름" = "쪽"` 한 줄을 적는다. 안 적으면 `tests/test_homefiles.py` 가 진다.

- `console` — 관제소 PC 에서만 적고 읽는다
- `pc` — PC 마다 제 것을 적는다. 다른 PC 의 것은 파일로 안 건넌다
- `pc>mirror` — PC 마다 적고 거울이 관제소로 올린다
- `home>mirror` — 저장소의 집이 적고 거울이 올린다
- `console>copy` — 관제소의 것이 정본이고 다리(`pclink`)가 작업자에 사본을 놓는다
- `secret` — 비밀값

`>mirror` 의 이름은 `mirror.KINDS` 에 있어야 한다.

**그물이 보는 꼴**(이름이 새로 생기면 지는 것): `wdhome.path(<이름>)`, 상태 뿌리에 `os.path.join` 한 것(`wdhome.root()`·
`default_root()`·`path()`·`wd_home()`·`WATCHDOG_HOME` 폴백과 그것을 담은 이름, 다른 모듈의 상수), 셸의 `$WD_HOME/`·
`${WATCHDOG_HOME…}/` 와 뿌리만 담은 셸 변수.
**그물을 빠지는 꼴** — 이렇게 짓는 새 이름은 손으로 적는다(그물의 `INDIRECT`): 다른 상태 파일 곁(`dirname(DB_PATH)`,
`DB_PATH + ".lock"`, `dirname(TOKEN_PATH)`), 뿌리를 인자로 받는 함수 안의 `join`, 뿌리에 `+` 나 f 문자열로 잇기, `Path / "이름"`,
`from wdhome import path`, 파이썬 안에 글로 적은 셸, 개인 플러그인의 코드.
"""
import os
import tomllib

KINDS = ("console", "pc", "pc>mirror", "home>mirror", "console>copy", "secret")
PLUGIN_FILE = "homefiles.toml"

SIDES = {
    # 모두가 읽는 것 — 작업자에는 다리가 사본을 놓는다
    "files": "console>copy",
    "owner.json": "console>copy",
    "pcrun-off": "console>copy",
    "site.toml": "console>copy",
    "subagent-brake.json": "console>copy",
    "tracker.db": "console>copy",
    # 세션과 머지가 도는 PC 마다의 것
    ".site.installed": "console",
    ".site.toml.new.*": "console",
    "cache": "pc",
    "code-inbox": "pc>mirror",
    "diff-report": "pc",
    "issueload-far.json": "console",
    "issueload-low.json": "pc",
    "merge-deploy.lock": "pc",
    "merge-deploy.stamp": "pc",
    "batch-gate": "home>mirror",
    "merge-gate": "home>mirror",
    "merge-worker.*.lock": "pc",
    "merge-worker.lock": "pc",
    "merge-worker.log": "pc",
    "no-repo": "pc",
    "pcrun-out": "pc",
    "pcrun-slots": "pc",
    "plugin-held.json": "pc",
    "repo-job.*.lock": "pc",
    "repo-job.log": "pc",
    "restart-slot-*.log": "pc",
    "retention": "pc",
    "retention-state.json": "pc",
    "run": "pc",
    "session-ctl": "pc>mirror",
    "spk-venv": "pc",
    "subagent-model-fills.jsonl": "pc",
    "test-slots": "pc",
    "tmp-sweep.jsonl": "pc",
    "tmp-sweep.lock": "pc",
    "worktree-archive": "pc",
    # 비밀값
    "discord-webhook": "secret",
    "executor": "secret",
    "executor.toml": "secret",
    "firebase-key.json": "secret",
    "github-login-secret": "secret",
    "mobile-signing.properties": "secret",
    "secret-in": "secret",
    "service-token": "secret",
    "team-token": "secret",
    "tls": "secret",
    "token": "secret",
    "watchdog-mobile.jks": "secret",
    "webpush-token": "secret",
    # 관제소 PC 에서만 — 콘솔, 배치, 5분 점검, 색인, 발행
    "acct-room-log.jsonl": "console",
    "acct-room.json": "console",
    "acct-switch.jsonl": "console",
    "agents-state.json": "console",
    "app-console-id": "console",
    "askdraft": "console",
    "claude-merge.jsonl": "console",
    "code-cache": "console",
    "code-preview": "console",
    "console-copy": "console",
    "docs-stale": "console",
    "heavyline": "console",
    "google": "console",
    "herask": "console",
    "install.json": "console",
    "issue-close-stop.log": "console",
    "issue-triage.lock": "console",
    "issue-triage.log": "console",
    "limit-card.json": "console",
    "limit-wake.json": "console",
    "main-check.json": "console",
    "markbatch": "console",
    "meetings": "console",
    "mirror": "console",
    "nightly": "console",
    "once-*.log": "console",
    "ops.log": "console",
    "pace-log.jsonl": "console",
    "pcs.json": "console",
    "people.json": "console",
    "plugins": "console",
    "project-files": "console",
    "publish-last": "console",
    "push-state.json": "console",
    "quick": "console",
    "remote-view": "console",
    "reports": "console",
    "search": "console",
    "selfcheck-state.json": "console",
    "selfcheck.json": "console",
    "serve-python.hold": "console",
    "serve-python.json": "console",
    "sweep-keep": "console",
    "sweep-state.json": "console",
    "talk": "console",
    "timerless.lock": "console",
    "timerless.log": "console",
    "timers-cache.json": "console",
    "timers-off.json": "console",
    "tracker.db.*.lock": "console",
    "update": "console",
    "usage.db": "console",
    "usage.db.lock": "console",
    "viewing.json": "console",
    "voice": "console",
    "voice-prune-state.json": "console",
}


def plugin_table(folder):
    """플러그인 폴더 `folder` 의 표(`sides` 와, 그물만 읽는 `unread`). 파일이 없으면 `{}`."""
    try:
        with open(os.path.join(folder, PLUGIN_FILE), "rb") as f:
            return tomllib.load(f)
    except FileNotFoundError:
        return {}
