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

**유닛의 쪽**(판 8, 설계서 11.3절): 핵심은 `UNITS`, 플러그인은 제 `homefiles.toml` 의 `[units]`. `hub` 는 관제소를 따라가고, `pc` 는 그 PC 의 자료나
장치에 묶여 남는다. 옮기는 쪽(`seat`)은 안 적힌 유닛을 안 건드리고 말한다.
"""
import fnmatch
import os
import tomllib

KINDS = ("console", "pc", "pc>mirror", "home>mirror", "console>copy", "secret")
PLUGIN_FILE = "homefiles.toml"
UNIT_KINDS = ("hub", "pc")
# 타이머가 먼저다 — 멈춘 서비스를 다시 띄우지 않게(`ownerask` 와 `seat` 이 이 차례로 멈춘다)
UNITS = dict.fromkeys(("batch.timer", "watchdog.timer", "merge-worker.timer", "talk-index.timer", "issue-remind.timer", "backup-state.timer",
                       "batch.service", "watchdog.service", "merge-worker.service", "talk-index.service", "issue-remind.service",
                       "backup-state.service", "console.service"), "hub")

SIDES = {
    # 모두가 읽는 것 — 작업자에는 다리가 사본을 놓는다
    "files": "console>copy",
    "owner.json": "console>copy",
    "pcrun-off": "console>copy",
    "site.local.toml": "console>copy",  # 이 PC 만의 값 — 비밀값과 함께 사본 PC 에만 간다. 작업자의 자리에는 안 놓는다(이슈 #20676 판 8)
    "site.toml": "console>copy",
    "subagent-brake.json": "console>copy",
    "tracker.db": "console>copy",
    # 세션과 머지가 도는 PC 마다의 것
    ".site.installed": "console",
    ".site.local.toml.new.*": "console",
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
    "move": "pc",                       # 옮기기의 장부와 점검의 답(이슈 #20676 판 8)
    "was-console": "pc",                # 관제소를 넘긴 뒤 옮겨 둔 것(`seat`). 번호마다 폴더 하나다
    "was-seat": "pc",                   # 앉았다 내려온 자리에서 쓰던 것
    "was-worker": "pc",                 # 관제소가 되면서 옮겨 둔 작업자 때의 것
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
    "tmp-sweep.jsonl": "pc",
    "tmp-sweep.lock": "pc",
    "worktree-archive": "pc",
    # 비밀값
    "discord-webhook": "secret",
    "executor": "secret",
    "executor.toml": "secret",
    "firebase-key.json": "secret",
    "app-push-key.pem": "secret",
    "github-login-secret": "secret",
    "jira-cred": "secret",
    "mobile-signing.properties": "secret",
    "secret-in": "secret",
    "service-token": "secret",
    "team-token": "secret",
    "term-devices.json": "secret",      # 터미널을 허락한 기기의 열쇠(이슈 #20898, `termkeys`)
    "term-devices.json.bad-*": "secret",        # 깨져서 곁에 옮겨 둔 것 — 열쇠가 그대로 들었을 수 있다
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
    "askdraft": "pc",                   # 저장소의 임시 워크트리 — 없으면 다음 초안이 다시 만든다
    "claude-merge.jsonl": "console",
    "code-cache": "console",
    "code-preview": "console",
    "console-copy": "console",
    "copy-of": "console",               # 사본에서 세운 자리의 표지 — 바깥 서버에 안 잇는다(`teamapi.is_copy`)
    "docs-stale": "console",
    "google": "console",
    "herask": "console",
    "install.json": "console",
    "issue-close-stop.log": "console",
    "issue-triage.lock": "console",
    "issue-triage.log": "console",
    "limit-card.json": "console",
    "limit-wake.json": "console",
    "main-check.json": "console",
    "map-names.lock": "console",
    "map-names.log": "console",
    "markbatch": "console",
    "meetings": "console",
    "mirror": "console",
    "nightly": "console",
    "once-*.log": "console",
    "ops.log": "console",
    "pace-log.jsonl": "console",
    "pc-addr.json": "console",
    "pcs-net.json": "console",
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
    "proof-ask": "console",             # 상자가 청한 독립 확인 — 항목표, 발사 기록, 확인자의 판정과 캡처(`proofask`)
    "side-run": "console",              # 일꾼의 보고 — 관제소 PC 에서만 부른다(`siderun`)
    "sweep-keep": "console",
    "sweep-state.json": "console",
    "talk": "console",
    "talk-draft": "console",            # 대화 글 칸에 쓰던 글과 첨부(이슈 #20783)
    "term-devices.json.lock": "console",
    "timerless.lock": "console",
    "timerless.log": "console",
    "timers-cache.json": "console",
    "timers-off.json": "console",
    "tracker.db.*.lock": "console",
    "update": "console",
    "quick": "console",                 # 바로 녹음 — 플러그인 훅(`session-issue-context.py`)도 읽는다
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


# 관제소의 것이지만 새 자리로 안 나른다(이슈 #20676 판 8) — 그 PC 만의 값이거나, 새 자리가 다시 재거나 받는다
FRESH = frozenset({"talk-draft", "owner.json", "copy-of", "site.local.toml", ".site.installed", ".site.local.toml.new.*", ".site.toml.new.*", "mirror", "code-cache", "console-copy",
                   "pcs.json", "pc-addr.json", "viewing.json", "timers-cache.json", "serve-python.json", "serve-python.hold", "issueload-far.json", "timerless.lock",
                   "issue-triage.lock", "map-names.lock", "term-devices.json.lock", "tracker.db.*.lock", "usage.db.lock"})
STAY = frozenset({"files", "reports", "usage.db", "usage.db.lock", "owner.json"})        # 관제소를 넘긴 PC 에 그대로 둔다 — 되돌릴 때 바뀐 것만 온다
DB_TAILS = ("-wal", "-shm", "-journal")


def db_of(name):
    """SQLite 가 곁에 두는 파일이면 그 DB 의 이름, 아니면 그대로."""
    return next((name[:-len(t)] for t in DB_TAILS if name.endswith(".db" + t)), name)


def named(name, names):
    """`names`(`*` 이 든 것도 있다)에 드나."""
    return name in names or any("*" in n and fnmatch.fnmatchcase(name, n) for n in names)


def tables(folders):
    """핵심과 플러그인 폴더들의 표를 합친 `(이름의 쪽, 유닛의 쪽)`. 꺼진 플러그인의 것도 넘기면 든다."""
    sides, units = dict(SIDES), dict(UNITS)
    for d in folders:
        got = plugin_table(d)
        sides.update(got.get("sides", {}))
        units.update(got.get("units", {}))
    return sides, units


def side_of(name, sides):
    """상태 뿌리 아래 이름의 쪽, 안 적혀 있으면 빈 글. DB 곁의 파일은 그 DB 의 쪽이다."""
    name = db_of(name)
    return sides.get(name) or next((v for k, v in sides.items() if "*" in k and fnmatch.fnmatchcase(name, k)), "")
