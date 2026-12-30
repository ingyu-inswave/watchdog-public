"""bin/deploy-console 의 발행 트리 인자(이슈 #1165, 팀 콘솔 P7 A2) — `--site`·`--published-sha`, 루프백 평문의 TLS 검사 생략.
(팀 모드의 `/login` 확인 갈래는 팀 모드와 함께 걷었다, 이슈 #2294.)

다른 deploy 시험은 표식 사이 블록을 떼어 돌리지만, 이 시험은 **스크립트 전체를 샌드박스에서 끝까지 돌린다**: 단계 목록이 곧 시험 대상이기
때문이다. 샌드박스는 임시 HOME 과 임시 트리 사본이고, `PATH` 맨 앞의 가짜 `systemctl`·`curl`·`claude` 가 부른 인자를 기록하고
정해 둔 답을 낸다 — 진짜 사용자 systemd 와 네트워크에는 닿지 않는다. 값은 문서용 대역 192.0.2.0/24 만 쓴다.

`test_no_args_unchanged` 는 개인 모드(인자 없음)의 단계 목록 — 찍은 글, 부른 `systemctl`·`curl`, 놓인 자리 — 을 옛 스크립트(A2 전,
커밋 68a497878)에서 한 번 뜬 금 값(`GOLDEN`)과 맞춘다. 단계가 바뀌면 이 시험이 빨개지고, 바꾼 것이 뜻이면 금 값을 고친다.
"""
import json
import os
import re
import shutil
import subprocess

import sys

import pytest

import runtime_paths

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SCRIPT = os.path.join(HERE, "bin", "deploy-console")
with open(SCRIPT, encoding="utf-8") as _f:
    SCRIPT_TEXT = _f.read()

SHA = "0123456789abcdef0123456789abcdef01234567"

# 배포 한 번에 20번쯤 뜬다 — `-IS` 로 site 를 안 실어 가볍게 띄운다(이슈 #20816)
FAKE_CURL = f'#!{sys.executable} -IS' + r'''
import json, os, sys
a = sys.argv[1:]
out, fmt, url = None, "", a[-1]
i = 0
while i < len(a) - 1:
    if a[i] == "-o":
        out = a[i + 1]; i += 2
    elif a[i] == "-w":
        fmt = a[i + 1]; i += 2
    elif a[i] in ("--max-time", "--retry", "--retry-delay"):
        i += 2
    else:
        i += 1
with open(os.environ["FAKE_LOG"], "a") as f:
    f.write("curl " + url + "\n")
rules = json.load(open(os.environ["FAKE_RULES"]))
rule = rules.get(url)
if rule is None:
    rule = [200, "", ""] if "/assets/" in url else [0, "", ""]
code, body, redirect = rule
if out and out != "/dev/null":
    with open(out, "w") as f:
        f.write(body)
sys.stdout.write(fmt.replace("%{http_code}", "%03d" % code).replace("%{redirect_url}", redirect))
sys.exit(0 if code else 7)
'''
FAKE_SYSTEMCTL = '''#!/bin/sh
echo "systemctl $*" >> "$FAKE_LOG"
case "$*" in *NeedDaemonReload*) echo no ;; esac
exit 0
'''
FAKE_CLAUDE = "#!/bin/sh\nexit 1\n"     # 세션 쪽 플러그인 등록은 이 시험의 몫이 아니다 — 주의만 찍고 지나간다


@pytest.fixture(scope="session")
def wd_template(tmp_path_factory):
    """관제소 트리 사본 한 벌(시험·증적·계획은 뺀다). 샌드박스마다 이것을 다시 복사한다."""
    dst = tmp_path_factory.mktemp("wdtree") / "watchdog"
    # `.git`·`.claude`·`.worktrees`(메인 체크아웃의 워크트리들) 도 뺀다 — 관제소가 제 레포 뿌리라(이슈 #2294 판 A) 사본에 저장소 표지가 딸려 온다. 메인 체크아웃이면 사본이
    # 실제 이력의 저장소가 되고, 워크트리면 `.git` 파일이 사본을 워크트리로 보이게 해 배포가 워크트리 가드에 선다.
    shutil.copytree(HERE, dst, symlinks=True, ignore=shutil.ignore_patterns(
        ".git", ".claude", ".worktrees", "tests", "evidence", "plans", "specs", "__pycache__", ".pytest_cache", "node_modules", "*.pyc"))
    return str(dst)


class Box:
    """샌드박스 한 개 — `kind` 가 `repo` 면 저장소 꼴(`tools/watchdog`·`tools/watchdog-personal`),
    `published` 면 발행 트리 꼴(관제소 디렉터리만, 형제 없음). `sibling=False` 면 저장소 꼴이되 개인 형제가 없다."""

    def __init__(self, tmp_path, template, kind, *, script_text=None, dst_exists=True, sibling=True):
        self.root = tmp_path / "box"
        self.home = self.root / "home"
        self.dst = self.home / "deploy"
        self.home.mkdir(parents=True)
        if dst_exists:
            self.dst.mkdir()
        if kind == "repo":
            tools = self.root / "repo" / "tools"
            self.wd = tools / "watchdog"
            shutil.copytree(template, self.wd, symlinks=True)
            self.personal = tools / "watchdog-personal"
            if sibling:
                self.personal.mkdir()
        else:
            self.wd = self.root / "pub" / "watchdog"
            shutil.copytree(template, self.wd, symlinks=True)
            self.personal = None
        self.script = self.wd / "bin" / "deploy-console"
        if script_text is not None:
            self.script.write_text(script_text, encoding="utf-8")
            self.script.chmod(0o755)
        self.fake = self.root / "fake"
        self.fake.mkdir()
        for name, body in (("systemctl", FAKE_SYSTEMCTL), ("curl", FAKE_CURL), ("claude", FAKE_CLAUDE)):
            (self.fake / name).write_text(body)
            (self.fake / name).chmod(0o755)
        self.log = self.root / "calls.log"
        self.log.write_text("")
        self.rules_path = self.root / "rules.json"

    def site_text(self, *, bind, port=8097, mode=None, tls=None, url=None):
        lines = ["[console]", f'bind = "{bind}"', f"port = {port}"]
        if mode:
            lines.append(f'mode = "{mode}"')
        if url:
            lines.append(f'url = "{url}"')
        if tls:
            lines += ["[tls]", f'cert = "{tls["cert"]}"', f'key = "{tls["key"]}"']
        lines += ["[claude]", 'run_ssh = "remote.example"',      # 발사 타깃이 원격 — 유닛 설치본·~/bin 대조를 건너뛴다
                  "[paths]", f'deploy_dir = "{self.dst}"', f'cli_bin = "{self.wd / "bin"}"']
        return "\n".join(lines) + "\n"

    def rules(self, base, *, plain=False):
        """건강한 콘솔이 낼 답 표(주소 → [코드, 본문, 리다이렉트])."""
        r = {f"{base}/infra/check": [200, 'data-infra-fold="screens"', ""],
             f"{base}/infra": [200, "", ""],              # 되돌린 뒤의 도달 확인(`rollback`)은 현황 첫 탭의 200 만 본다
             f"{base}/": [302, "", f"{base}/issues"]}       # 들머리는 첫 화면으로 302 다(#20145 판 2)
        if not plain:
            host = base.split("://", 1)[1]
            r[f"http://{host}/infra"] = [308, "", f"{base}/infra"]
            r[f"https://{host.split(':')[0]}:8100/"] = [404, "", ""]
        return r

    def run(self, *argv, rules, env_extra=None):
        """스크립트를 끝까지 돌린다."""
        self.rules_path.write_text(json.dumps(rules))
        env = {k: v for k, v in os.environ.items() if not k.startswith(("WATCHDOG_", "OPS_SVC_", "GIT_", "PYTEST_"))}
        env.update(env_extra or {})
        env.update(HOME=str(self.home), PATH=f"{self.fake}:{os.environ['PATH']}", FAKE_LOG=str(self.log),
                   FAKE_RULES=str(self.rules_path), GIT_CEILING_DIRECTORIES=str(self.root), PYTHONDONTWRITEBYTECODE="1")
        return subprocess.run([str(self.script), *argv], cwd=str(self.root), env=env,
                              capture_output=True, text=True, timeout=300)

    def calls(self):
        return self.log.read_text().splitlines()


def _normalize(box, text):
    t = text.replace(str(box.home), "<H>").replace(str(box.root), "<R>")
    t = re.sub(r"버전 \S+\)", "버전 <V>)", t)
    t = re.sub(r"(?m)((?:^갱신: .*\n)+)", "갱신: *\n", t)       # 갱신 줄은 트리 파일 수에 따라 늘고 준다
    t = re.sub(r"모듈 \d+개", "모듈 <N>개", t)
    t = re.sub(r"\.[0-9a-f]{12}\.", ".<HASH>.", t)                # 내용주소 셸 자산 이름
    return [ln for ln in t.splitlines() if ln]


def _tree_listing(box):
    """배포가 놓은 자리 — 배포 사본의 최상위 디렉터리, 홈 아래 사이트 설정·심링크. 배포 사본 안 파일 수는 트리와 함께 늘고 준다."""
    out = []
    for dp, dns, fns in os.walk(box.dst):
        out += [os.path.relpath(os.path.join(dp, d), box.root) + "/" for d in sorted(dns) if d != "__pycache__"]
        dns[:] = []
    for base in (box.home / ".watchdog", box.home / ".local", box.home / "bin"):
        for dp, dns, fns in os.walk(base):
            out += [os.path.relpath(os.path.join(dp, f), box.root) for f in fns]
    return sorted(out)


def _snapshot(box, r):
    calls = [_normalize(box, c)[0] for c in box.calls()]
    # 켠 플러그인이 싣는 전 화면 스크립트(`ui.PAGE_SCRIPT_URLS`)는 설치마다 다르다 — 핵심 셋만 센다
    calls = [c for c in calls if "/assets/" not in c or re.search(r"/assets/(shell\.|manifest\.|msr|console-icon)", c)]
    return {"rc": r.returncode, "stdout": _normalize(box, r.stdout), "stderr": _normalize(box, r.stderr),
            "calls": calls, "tree": _tree_listing(box)}


# ── 개인 모드: 인자 없이 치면 단계가 같다 ──────────────────────────────────────────

def _personal_box(tmp_path, wd_template, tls_pki, script_text=None):
    box = Box(tmp_path, wd_template, "repo", script_text=script_text)
    (box.personal / "site.toml").write_text(
        box.site_text(bind="192.0.2.8", tls={"cert": tls_pki["cert"], "key": tls_pki["key"]}), encoding="utf-8")
    return box


def test_no_args_unchanged(tmp_path, wd_template, tls_pki):
    box = _personal_box(tmp_path, wd_template, tls_pki)
    r = box.run(rules=box.rules("https://192.0.2.8:8097"))
    got = _snapshot(box, r)
    if os.environ.get("DUMP_GOLDEN"):
        print("GOLDEN" + json.dumps(got, ensure_ascii=False, indent=1))
    assert got["rc"] == 0, r.stderr
    assert got == GOLDEN


# 옛 스크립트(68a497878)를 같은 샌드박스(`_personal_box`)에서 돌려 뜬 단계 목록 — 정규화 규칙은 `_normalize`·`_snapshot`.
GOLDEN = {
    "rc": 0,
    "stdout": [
        "깔았다: <H>/.watchdog/site.toml",
        "깔았다: <H>/.local/bin/watchdog → <R>/repo/tools/watchdog/bin/watchdog",
        "갱신: *",
        "UPDATE-STEP restart",                   # 「지금 업데이트」 실행기가 읽는 표식(이슈 #20311) — 재시작 바로 앞
        "확인: / → 첫 화면 /issues",              # 들머리 게이트(#20145 판 2) — `/` 는 첫 화면으로 302 다
        "배포 완료 — 모듈 <N>개+assets, console.service 재시작·화면 마커·고정 자산·셸 자산 확인 · 옛 링크 308 · 미리보기 TLS",
    ],
    "stderr": [
        "주의: 마켓 등록 실패 — 확인: claude plugin marketplace add <H>/deploy",
        "주의: 발사 타깃이 원격(remote.example) — launcher 드리프트를 여기서 못 잰다",
    ],
    "calls": [
        "systemctl --user show -p NeedDaemonReload --value console.service",
        "systemctl --user restart console.service",
        "systemctl --user is-active --quiet console.service",
        "curl https://192.0.2.8:8097/infra/check",
        "curl https://192.0.2.8:8097/",
        "curl https://192.0.2.8:8097/assets/msr.woff2",
        "curl https://192.0.2.8:8097/assets/console-icon.svg",
        "curl https://192.0.2.8:8097/assets/console-icon-192.png",
        "curl https://192.0.2.8:8097/assets/console-icon-512.png",
        "curl https://192.0.2.8:8097/assets/console-icon-team.svg",
        "curl https://192.0.2.8:8097/assets/console-icon-team-192.png",
        "curl https://192.0.2.8:8097/assets/console-icon-team-512.png",
        "curl https://192.0.2.8:8097/assets/shell.<HASH>.css",
        "curl https://192.0.2.8:8097/assets/shell.<HASH>.js",
        "curl https://192.0.2.8:8097/assets/manifest.<HASH>.webmanifest",
        "curl http://192.0.2.8:8097/infra",
        "curl https://192.0.2.8:8100/",
    ],
    "tree": [
        "home/.local/bin/watchdog",
        "home/.watchdog/merge-deploy.lock",     # 손 배포도 배포 락을 잡고 세대 표식을 올린다(이슈 #20167)
        "home/.watchdog/merge-deploy.stamp",
        "home/.watchdog/site.toml",
        "home/.watchdog/tracker.db",            # 들머리 게이트가 첫 화면을 읽으려 내 메뉴를 데운다(#20145 판 2)
        "home/deploy/.claude-plugin/",
        "home/deploy/assets/",
        "home/deploy/bin/",                      # pc-ssh 하나(이슈 #20797)
        "home/deploy/claude-plugin/",
        "home/deploy/diff-report/",
        "home/deploy/docs/",
        "home/deploy/plugins/",
        "home/deploy/prompts/",
        "home/deploy/secret-scrub/",
        "home/deploy/web/",
    ],
}


# ── 발행 트리 + 팀 site ────────────────────────────────────────────────────────────

TEAM_BASE = "http://127.0.0.1:8097"


def _team_box(tmp_path, wd_template, *, mode=None, bind="127.0.0.1", decoys=False):
    """발행 트리 꼴 샌드박스 + 트리 밖의 팀 site 파일. 배포 자리는 아직 없다(첫 배포)."""
    box = Box(tmp_path, wd_template, "published", dst_exists=False)
    if decoys:      # 형제 자리가 있어도 `--site` 면 찾지 않는다 — 깨진 site.toml 과 빈 lib
        (box.wd.parent / "watchdog-personal").mkdir()
        (box.wd.parent / "watchdog-personal" / "site.toml").write_text("[console\nbroken", encoding="utf-8")
        (box.wd.parent / "lib").mkdir()
    box.site_file = box.root / "team-site.toml"
    box.site_file.write_text(box.site_text(bind=bind, mode=mode), encoding="utf-8")
    return box


def _team_run(box, *extra, rules=None, site=True):
    argv = (["--site", str(box.site_file)] if site else []) + list(extra)
    return box.run(*argv, rules=box.rules(TEAM_BASE, plain=True) if rules is None else rules)


def test_site_arg_skips_personal_and_lib(tmp_path, wd_template):
    box = _team_box(tmp_path, wd_template, decoys=True)
    r = _team_run(box)
    assert r.returncode == 0, r.stderr
    # 사이트 설정은 --site 파일이 `~/.watchdog/site.toml` 이 된다
    assert (box.home / ".watchdog" / "site.toml").read_text(encoding="utf-8") == box.site_file.read_text(encoding="utf-8")
    assert "깔았다:" in r.stdout and "watchdog-personal" not in r.stdout + r.stderr
    # 개인 사본도 lib 도 배포 사본에 가지 않는다
    assert not (box.home / "deploy-personal").exists()
    assert not (box.home / "deploy" / "lib").exists()
    assert (box.home / "deploy" / "console.py").is_file() and (box.home / "deploy" / "plugins").is_dir()
    # 첫 배포라 배포 자리가 없었다 — 스크립트가 만든다
    assert "console.service" in " ".join(box.calls())


def test_site_arg_same_file_as_installed_is_left_alone(tmp_path, wd_template):
    """`--site ~/.watchdog/site.toml`(143 에서 치는 꼴) — 내용이 같으면 깔지도 덮지도 않는다."""
    box = _team_box(tmp_path, wd_template)
    installed = box.home / ".watchdog" / "site.toml"
    installed.parent.mkdir(parents=True)
    installed.write_text(box.site_file.read_text(encoding="utf-8"), encoding="utf-8")
    r = box.run("--site", str(installed), rules=box.rules(TEAM_BASE, plain=True))
    assert r.returncode == 0, r.stderr
    assert "깔았다: " + str(installed) not in r.stdout and "갱신: " + str(installed) not in r.stdout


def test_site_arg_missing_file_stops_before_writing(tmp_path, wd_template):
    box = _team_box(tmp_path, wd_template)
    r = box.run("--site", str(box.root / "none.toml"), rules={})
    assert r.returncode == 1 and "--site" in r.stderr and "none.toml" in r.stderr, r.stderr
    assert not (box.home / ".watchdog").exists() and not (box.home / "deploy").exists() and box.calls() == []


def test_unknown_or_incomplete_args_are_refused(tmp_path, wd_template):
    box = _team_box(tmp_path, wd_template)
    for argv in (["--nope"], ["--site"], ["--published-sha"], ["--published-sha", "a b"],
                 ["--published-sha", ""], ["stray"]):
        r = box.run(*argv, rules={})
        assert r.returncode == 2, (argv, r.stderr)
        assert not (box.home / ".watchdog").exists() and box.calls() == [], argv


def test_loopback_plain_skips_tls_checks(tmp_path, wd_template):
    box = _team_box(tmp_path, wd_template)
    r = _team_run(box)
    assert r.returncode == 0, r.stderr
    lines = r.stdout.splitlines()
    for what in ("TLS 인증서 검사", "옛 링크 308 확인", "미리보기 TLS 확인"):
        assert sum(1 for ln in lines if ln.startswith("건너뜀:") and what in ln) == 1, (what, r.stdout)
    calls = box.calls()
    assert all(c.startswith(("systemctl", f"curl {TEAM_BASE}/")) for c in calls), calls    # 평문 루프백 한 곳만 부른다
    assert not any(":8100" in c for c in calls), calls
    assert sum(1 for c in calls if c.endswith("/infra/check")) == 1, calls   # 도달 확인 한 번뿐
    assert not any(c.endswith("/infra") for c in calls), calls             # 옛 링크 308 확인은 건너뛴다


def test_loopback_with_cert_still_checks_tls(tmp_path, wd_template, tls_pki):
    """루프백이어도 인증서 파일이 있으면 콘솔은 TLS 로 뜬다 — 검사를 건너뛰지 않는다(`tlsserve.plain_bind`)."""
    box = _personal_box(tmp_path, wd_template, tls_pki)
    (box.personal / "site.toml").write_text(
        box.site_text(bind="127.0.0.1", tls={"cert": tls_pki["cert"], "key": tls_pki["key"]}), encoding="utf-8")
    r = box.run(rules=box.rules("https://127.0.0.1:8097"))
    assert r.returncode == 0, r.stderr
    assert "건너뜀" not in r.stdout
    calls = box.calls()
    assert "curl http://127.0.0.1:8097/infra" in calls and "curl https://127.0.0.1:8100/" in calls, calls


def test_non_loopback_without_cert_still_fails_the_cert_gate(tmp_path, wd_template):
    box = _personal_box(tmp_path, wd_template, {"cert": "/nonexistent.crt", "key": "/nonexistent.key"})
    r = box.run(rules={})
    assert r.returncode == 1 and "실패: TLS 인증서" in r.stderr, r.stderr
    assert box.calls() == [] or not any("restart" in c for c in box.calls())


def test_site_arg_without_team_mode_still_checks_infra(tmp_path, wd_template):
    """로그인 화면이 있는 쪽은 `--site` 가 아니라 사이트 설정의 모드다 — personal 이면 `/infra` 와 `/` 를 그대로 본다."""
    box = _team_box(tmp_path, wd_template, mode="personal")
    rules = box.rules(TEAM_BASE, plain=True)
    r = _team_run(box, rules=rules)
    assert r.returncode == 0, r.stderr
    calls = box.calls()
    assert f"curl {TEAM_BASE}/infra/check" in calls and f"curl {TEAM_BASE}/" in calls and f"curl {TEAM_BASE}/login" not in calls


def test_writes_published_sha(tmp_path, wd_template):
    box = _team_box(tmp_path, wd_template)
    sha_file = box.home / "deploy" / "PUBLISHED_SHA"
    r = _team_run(box, "--published-sha", SHA)
    assert r.returncode == 0, r.stderr
    assert sha_file.read_text(encoding="utf-8") == SHA + "\n"
    # 코드가 그대로인 두 번째 배포 — 변경 없음으로 끝나도 같은 값이 남는다
    r = _team_run(box, "--published-sha", SHA)
    assert r.returncode == 0 and "변경 없음" in r.stdout, r.stdout
    assert sha_file.read_text(encoding="utf-8") == SHA + "\n"
    # 새 sha 는 코드가 그대로여도 덮는다
    other = "f" * 40
    r = _team_run(box, "--published-sha", other)
    assert r.returncode == 0 and "변경 없음" in r.stdout, r.stdout
    assert sha_file.read_text(encoding="utf-8") == other + "\n"
    # 값이 없으면 파일을 건드리지 않는다
    r = _team_run(box)
    assert r.returncode == 0 and sha_file.read_text(encoding="utf-8") == other + "\n"


def test_no_args_second_run_is_a_noop_without_sha_file(tmp_path, wd_template, tls_pki):
    box = _personal_box(tmp_path, wd_template, tls_pki)
    rules = box.rules("https://192.0.2.8:8097")
    assert box.run(rules=rules).returncode == 0
    before = len(box.calls())
    r = box.run(rules=rules)
    assert r.returncode == 0 and "변경 없음 — 복사·재시작 생략" in r.stdout, r.stdout
    assert not any("restart" in c for c in box.calls()[before:])
    assert not (box.dst / "PUBLISHED_SHA").exists()


def _named_box(tmp_path, wd_template, *, name="pub", port=8098):
    """발행 트리 + 이름 있는 벌의 site 파일(이슈 #20204 판 2). 벌 뿌리와 배포 자리는 임시 홈 아래 `.watchdog-<이름>`·`watchdog-<이름>`."""
    box = Box(tmp_path, wd_template, "published", dst_exists=False)
    box.dst = box.home / f"watchdog-{name}"
    box.wd_home = box.home / f".watchdog-{name}"
    box.site_file = box.root / f"site-{name}.toml"
    box.site_file.write_text(f'[instance]\nname = "{name}"\n' + box.site_text(bind="127.0.0.1", port=port),
                             encoding="utf-8")
    return box


def test_named_instance_deploy(tmp_path, wd_template):
    """이름 있는 벌의 배포 — 접미 유닛을 재시작하고 벌 목록에 적고 `watchdog-<이름>` 명령 파일을 깐다. 기본 벌의 site·링크·
    세션 쪽 플러그인 등록·`~/bin` wrapper 는 건드리지 않고, 배포 락은 기본 뿌리에 그대로 둔다."""
    box = _named_box(tmp_path, wd_template)
    base = "http://127.0.0.1:8098"
    env = {"WATCHDOG_HOME": str(box.wd_home)}
    r = box.run("--site", str(box.site_file), rules=box.rules(base, plain=True), env_extra=env)
    assert r.returncode == 0, (r.stdout, r.stderr)
    assert (box.wd_home / "site.toml").read_text(encoding="utf-8") == box.site_file.read_text(encoding="utf-8")
    assert not (box.home / ".watchdog" / "site.toml").exists()
    assert (box.home / ".watchdog" / "merge-deploy.lock").exists()          # 기계 자원은 기본 뿌리(판 1 결정)
    assert (box.dst / "console.py").is_file()
    calls = box.calls()
    assert "systemctl --user restart console-pub.service" in calls, calls
    assert not any(c.startswith("systemctl") and " console.service" in c for c in calls), calls
    assert f"curl {base}/infra/check" in calls
    lst = (box.home / ".config" / "watchdog" / "instances.toml").read_text(encoding="utf-8")
    assert "[pub]" in lst and f'root = "{box.wd_home}"' in lst and f'deploy_dir = "{box.dst}"' in lst and "port = 8098" in lst
    cmd = box.home / ".local" / "bin" / "watchdog-pub"
    assert cmd.is_file() and not cmd.is_symlink() and f"WATCHDOG_HOME={box.wd_home}" in cmd.read_text(encoding="utf-8")
    assert not os.path.lexists(box.home / ".local" / "bin" / "watchdog")
    assert not (box.home / "bin").exists()
    assert "건너뜀: 세션 쪽 플러그인 등록" in r.stdout and "건너뜀: ~/bin 발사 wrapper" in r.stdout
    assert "console-pub.service 재시작" in r.stdout

    r = box.run("--site", str(box.site_file), rules=box.rules(base, plain=True), env_extra=env)   # 두 번째 — 변경 없음
    assert r.returncode == 0 and "변경 없음" in r.stdout, (r.stdout, r.stderr)
    assert (box.home / ".config" / "watchdog" / "instances.toml").read_text(encoding="utf-8") == lst
    assert "벌 목록 — 이미 같다: pub" in r.stdout


def test_named_instance_site_name_mismatch_stops(tmp_path, wd_template):
    """깐 site 의 `[instance] name` 이 이 배포의 벌과 다르면 site-install 뒤에 멈춘다(rc 1) — 개인 쪽 site.toml 에 이름이 있는
    기본 뿌리 배포가 그 길이다(머리 가드는 `--site` 만 미리 읽는다). 재시작도 벌 목록 쓰기도 없다."""
    box = Box(tmp_path, wd_template, "repo")
    (box.personal / "site.toml").write_text('[instance]\nname = "pub"\n' + box.site_text(bind="127.0.0.1"),
                                            encoding="utf-8")
    r = box.run(rules=box.rules(TEAM_BASE, plain=True))
    assert r.returncode == 1, (r.stdout, r.stderr)
    assert "[instance] name" in r.stderr
    assert not any("restart" in c for c in box.calls())
    assert not (box.home / ".config" / "watchdog" / "instances.toml").exists()


def test_plain_bind_rule(tmp_path):
    """콘솔이 평문으로 뜨는 조건과 배포가 TLS 검사를 건너뛰는 조건은 같은 함수다(`tlsserve.context_for_bind` 도 이것을 쓴다)."""
    import tlsserve
    cert = tmp_path / "c.crt"
    assert tlsserve.plain_bind("127.0.0.1", str(cert)) is True
    assert tlsserve.plain_bind("localhost", str(cert)) is True
    assert tlsserve.plain_bind("192.0.2.8", str(cert)) is False       # 루프백이 아니면 인증서가 필수다
    cert.write_text("x")
    assert tlsserve.plain_bind("127.0.0.1", str(cert)) is False       # 인증서가 있으면 TLS 로 뜬다
    assert tlsserve.context_for_bind("127.0.0.1", str(tmp_path / "none.crt"), "k", "t") is None


# ── 배포 표 DEPLOYED_FROM(이슈 #2298) ───────────────────────────────────────────────

def _box_git(box, *args):
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    p = subprocess.run(["git", "-c", "user.email=t@t", "-c", "user.name=t", "-C", str(box.repo), *args],
                       capture_output=True, text=True, timeout=120, env=env)
    assert p.returncode == 0, p.stderr
    return p.stdout.strip()


def _git_box(tmp_path, wd_template, tls_pki):
    """개인 모드 샌드박스를 git 저장소로 — 저장소 뿌리는 `repo/`(관제소 디렉터리는 `repo/tools/watchdog`)."""
    box = _personal_box(tmp_path, wd_template, tls_pki)
    box.repo = box.root / "repo"
    _box_git(box, "init", "-q", "-b", "main")
    _box_git(box, "add", "-A")
    _box_git(box, "commit", "-q", "-m", "c1")
    return box


def _mark(box):
    return json.loads((box.dst / "DEPLOYED_FROM").read_text(encoding="utf-8"))


def test_deployed_from_written_on_success_and_on_unchanged(tmp_path, wd_template, tls_pki):
    import datetime
    box = _git_box(tmp_path, wd_template, tls_pki)
    rules = box.rules("https://192.0.2.8:8097")
    head = _box_git(box, "rev-parse", "HEAD")
    r = box.run(rules=rules)
    assert r.returncode == 0, r.stderr
    m = _mark(box)
    assert m["sha"] == head and m["dirty"] is False, m
    assert datetime.datetime.fromisoformat(m["at"]).tzinfo is not None
    assert f"기록: {box.dst}/DEPLOYED_FROM ({head[:9]})" in r.stdout
    assert r.stdout.splitlines()[-1].startswith("배포 완료")
    assert not list(box.dst.glob("DEPLOYED_FROM.new.*"))
    # 배포 집합 밖만 바뀐 새 커밋 — 「변경 없음」으로 끝나도 그 HEAD 가 놓인 것이라 표가 따라간다
    (box.repo / "notes.txt").write_text("x\n", encoding="utf-8")
    _box_git(box, "add", "notes.txt")
    _box_git(box, "commit", "-q", "-m", "c2")
    head2 = _box_git(box, "rev-parse", "HEAD")
    r = box.run(rules=rules)
    assert r.returncode == 0 and "변경 없음 — 복사·재시작 생략" in r.stdout, r.stdout + r.stderr
    assert _mark(box)["sha"] == head2 and _mark(box)["dirty"] is False


@pytest.mark.parametrize("where", ["tools/watchdog/scratch.txt", "tools/watchdog-personal/x.txt"])
def test_deployed_from_marks_dirty_source(tmp_path, wd_template, tls_pki, where):
    """배포 집합의 원본 자리(관제소 디렉터리·개인 쪽)에 커밋 안 된 것이 있으면 dirty — 밖(저장소 뿌리)은 아니다."""
    box = _git_box(tmp_path, wd_template, tls_pki)
    rules = box.rules("https://192.0.2.8:8097")
    (box.repo / "outside.txt").write_text("x\n", encoding="utf-8")
    assert box.run(rules=rules).returncode == 0
    assert _mark(box)["dirty"] is False
    (box.repo / where).write_text("# 고침\n", encoding="utf-8")
    r = box.run(rules=rules)
    assert r.returncode == 0, r.stderr
    assert _mark(box)["dirty"] is True and "커밋 안 된 변경 포함" in r.stdout


def test_deployed_from_dirty_ignores_show_untracked_setting(tmp_path, wd_template, tls_pki):
    """사용자 설정 `status.showUntrackedFiles=no` 여도 추적 안 된 파일은 dirty 다(`--untracked-files=normal`)."""
    box = _git_box(tmp_path, wd_template, tls_pki)
    _box_git(box, "config", "status.showUntrackedFiles", "no")
    (box.repo / "tools/watchdog/scratch.txt").write_text("x\n", encoding="utf-8")
    r = box.run(rules=box.rules("https://192.0.2.8:8097"))
    assert r.returncode == 0, r.stderr
    assert _mark(box)["dirty"] is True


def test_deployed_from_not_written_when_health_check_fails(tmp_path, wd_template, tls_pki):
    box = _git_box(tmp_path, wd_template, tls_pki)
    rules = box.rules("https://192.0.2.8:8097")
    rules["https://192.0.2.8:8097/infra/check"] = [500, "조회 실패", ""]
    r = box.run(rules=rules)
    assert r.returncode == 1 and "/infra/check 가 500" in r.stderr, r.stderr
    assert any("restart" in c for c in box.calls())       # 복사·재시작까지 갔다
    assert not (box.dst / "DEPLOYED_FROM").exists()
    assert not list(box.dst.glob("DEPLOYED_FROM.new.*"))


def _restarts(box):
    return sum(1 for c in box.calls() if c.startswith("systemctl --user restart"))


def test_failed_deploy_rerun_redoes_restart_and_checks(tmp_path, wd_template, tls_pki):
    """복사·재시작 뒤 헬스체크가 실패한 배포를 다시 치면 — 파일은 같아도 「변경 없음」으로 빠지지 않고 재시작·확인을 다시
    탄다(미완 표식). 여전히 실패면 표가 없고, 통과해야 표가 서고 표식이 걷힌다."""
    box = _git_box(tmp_path, wd_template, tls_pki)
    bad = box.rules("https://192.0.2.8:8097")
    bad["https://192.0.2.8:8097/infra/check"] = [500, "조회 실패", ""]
    pending = box.dst / "DEPLOYED_FROM.pending"
    r = box.run(rules=bad)
    assert r.returncode == 1 and _restarts(box) == 1
    assert pending.exists() and not (box.dst / "DEPLOYED_FROM").exists()
    # 다시 친다 — 여전히 실패: 재시작이 한 번 더 일고, 「변경 없음」 종료도 표도 없다
    r = box.run(rules=bad)
    assert r.returncode == 1, r.stdout + r.stderr
    assert "변경 없음" not in r.stdout and "다시: 앞 배포가 끝까지 못 갔다" in r.stdout
    assert _restarts(box) == 2
    assert pending.exists() and not (box.dst / "DEPLOYED_FROM").exists()
    # 고쳐진 뒤 다시 친다 — 재시작·확인을 지나 표가 서고 표식이 걷힌다
    r = box.run(rules=box.rules("https://192.0.2.8:8097"))
    assert r.returncode == 0, r.stderr
    assert _restarts(box) == 3 and r.stdout.splitlines()[-1].startswith("배포 완료")
    assert _mark(box)["sha"] == _box_git(box, "rev-parse", "HEAD") and not pending.exists()


def test_successful_deploy_rerun_stays_unchanged(tmp_path, wd_template, tls_pki):
    """양 상태의 다른 쪽 — 끝까지 지난 배포 뒤 다시 치면 표식이 없어 그대로 「변경 없음」(재시작 없음)이고 표는 선다."""
    box = _git_box(tmp_path, wd_template, tls_pki)
    rules = box.rules("https://192.0.2.8:8097")
    assert box.run(rules=rules).returncode == 0
    assert _restarts(box) == 1 and not (box.dst / "DEPLOYED_FROM.pending").exists()
    (box.dst / "DEPLOYED_FROM").unlink()
    r = box.run(rules=rules)
    assert r.returncode == 0 and "변경 없음 — 복사·재시작 생략" in r.stdout and "다시:" not in r.stdout
    assert _restarts(box) == 1
    assert _mark(box)["sha"] == _box_git(box, "rev-parse", "HEAD")


def test_pending_marker_is_not_residue():
    """미완 표식은 배포 사본 맨 위의 파일이다 — 잔재 검사(최상위 *.py·assets·diff-report·secret-scrub, 옛 lib/)의 그물에 안 걸리는 이름이다."""
    assert re.search(r'^deploy_pending="\$DST/DEPLOYED_FROM\.pending"$', SCRIPT_TEXT, re.M)
    scan = SCRIPT_TEXT[SCRIPT_TEXT.index("# >>> residue-scan"):SCRIPT_TEXT.index("# <<< residue-scan")]
    globs = [g for line in re.findall(r"^for g in (.+); do$", scan, re.M) for g in re.findall(r'"\$DST"/(\S+)', line)]
    assert globs == ["*.py", "assets/*", "diff-report/*.py", "diff-report/*.mjs", "secret-scrub/*"], globs


def test_deployed_from_not_written_outside_git(tmp_path, wd_template, tls_pki):
    """git 밖 설치(발행 트리 사본 등) — rev-parse 가 실패하면 표를 안 적는다(다른 시험의 샌드박스가 다 이 꼴이다)."""
    box = _personal_box(tmp_path, wd_template, tls_pki)
    r = box.run(rules=box.rules("https://192.0.2.8:8097"))
    assert r.returncode == 0, r.stderr
    assert not (box.dst / "DEPLOYED_FROM").exists() and "DEPLOYED_FROM" not in r.stdout + r.stderr


def test_deployed_from_code_is_outside_install_fences():
    """`bin/install` 은 울타리(`# >>> 이름` … `# <<< 이름`)만 떼어 싣는다 — 배포 표는 사용자 머신 배포 몫이라 그 밖에 둔다."""
    depth, inside = 0, []
    for ln in SCRIPT_TEXT.splitlines():
        s = ln.strip()
        if s.startswith("# >>> "):
            depth += 1
        elif s.startswith("# <<< "):
            depth -= 1
        elif depth and any(w in ln for w in ("deploy_head", "deploy_dirty", "deploy_pending", "DEPLOYED_FROM",
                                             "write_deployed_from")):
            inside.append(ln)
    assert depth == 0 and inside == []


def test_docs_status_file_is_written_after_core_copy_fence_only():
    """`docs/.status.json`(이슈 #1621) — 코어 복사의 `rm -rf "$DST/docs"` 뒤, 울타리 **밖**에서 쓴다(팀 설치 `bin/install` 은
    core-copy 만 싣고 이 파일은 안 만든다 — 허브 칸은 빈칸). 변경 판정의 `diff -rq` 는 그 파일을 뺀다."""
    lines = SCRIPT_TEXT.splitlines()
    end = next(i for i, ln in enumerate(lines) if ln.strip() == "# <<< core-copy")
    start = next(i for i, ln in enumerate(lines) if ln.strip().startswith("# >>> core-copy"))
    uses = [i for i, ln in enumerate(lines) if "docs-status" in ln and not ln.lstrip().startswith("#")]
    assert uses and all(i > end for i in uses), uses                         # 울타리 밖·뒤
    assert not any("status.json" in ln or "docs-status" in ln for ln in lines[start:end + 1])
    rm_docs = next(i for i, ln in enumerate(lines) if 'rm -rf "$DST/docs"' in ln and i > start)
    assert rm_docs < min(uses)                                                # 지운 뒤에 쓴다
    diffs = [ln for ln in lines if re.search(r'diff -rq .*\bdocs "\$DST/docs"', ln)]
    assert len(diffs) == 1 and "-x .status.json" in diffs[0], diffs


def test_docs_status_file_failure_does_not_stop_deploy():
    """못 만들어도 배포는 계속이다(경고만) — 만드는 줄이 `if` 조건 안이라 `set -e` 에 안 걸리고, 반쯤 쓴 임시 파일은 치운다."""
    m = re.search(r'(_ds_tmp="[^\n]*\nif .*?\nfi\n)', SCRIPT_TEXT, re.S)
    assert m, "상태 파일 블록을 못 찾음"
    block = m.group(1)
    assert "bin/docs-status" in block and "--json" in block
    assert 'mv -f -- "$_ds_tmp" "$DST/docs/.status.json"' in block
    assert 'rm -f -- "$_ds_tmp"' in block and "주의:" in block and ">&2" in block


def test_deploy_writes_status_file_and_rerun_is_still_noop(tmp_path, wd_template, tls_pki):
    """배포 사본에 상태 파일이 놓이고(git 밖 샌드박스라 고친 날은 빈칸), 둘째 배포는 그 파일 때문에 「갱신: docs/」가 되지 않는다."""
    box = _personal_box(tmp_path, wd_template, tls_pki)
    rules = box.rules("https://192.0.2.8:8097")
    r = box.run(rules=rules)
    assert r.returncode == 0, r.stderr
    data = json.loads((box.dst / "docs" / ".status.json").read_text(encoding="utf-8"))
    assert "generated" in data and "components.md" in data["docs"]
    assert not list((box.dst / "docs").glob(".status.json.new.*"))
    r = box.run(rules=rules)
    assert r.returncode == 0 and "변경 없음 — 복사·재시작 생략" in r.stdout and "갱신: docs/" not in r.stdout, r.stdout


# ── 개인 묶음 자리(이슈 #2294 판 A) — `config.personal_src` 규칙 ──────────────────────────────

def test_old_lib_dir_is_removed_once(tmp_path, wd_template, tls_pki):
    """배포 사본에 남은 옛 `lib/`(형제 tools/lib 의 사본)는 배포가 한 번 지운다 — 다음 배포는 「변경 없음」."""
    box = _personal_box(tmp_path, wd_template, tls_pki)
    rules = box.rules("https://192.0.2.8:8097")
    assert box.run(rules=rules).returncode == 0
    (box.dst / "lib").mkdir()
    (box.dst / "lib" / "html2text.py").write_text("# 옛 사본\n", encoding="utf-8")
    r = box.run(rules=rules)
    assert r.returncode == 0, r.stderr
    assert "치움: lib/" in r.stdout and not (box.dst / "lib").exists()
    r = box.run(rules=rules)
    assert r.returncode == 0 and "변경 없음 — 복사·재시작 생략" in r.stdout, r.stdout


def test_personal_src_from_site_without_sibling(tmp_path, wd_template, tls_pki):
    """형제가 없고 깔린 사이트 설정의 `[paths] personal_src` 가 개인 묶음을 가리킨다 — 그 자리가 원본이다."""
    box = Box(tmp_path, wd_template, "repo", sibling=False)
    elsewhere = box.root / "elsewhere" / "watchdog-personal"
    elsewhere.mkdir(parents=True)
    (elsewhere / "marker.txt").write_text("site\n", encoding="utf-8")
    text = box.site_text(bind="192.0.2.8", tls={"cert": tls_pki["cert"], "key": tls_pki["key"]})
    text = text.replace("[paths]\n", f'[paths]\npersonal_src = "{elsewhere}"\n')
    (elsewhere / "site.toml").write_text(text, encoding="utf-8")
    installed = box.home / ".watchdog" / "site.toml"
    installed.parent.mkdir(parents=True)
    installed.write_text(text, encoding="utf-8")
    r = box.run(rules=box.rules("https://192.0.2.8:8097"))
    assert r.returncode == 0, r.stderr
    assert not box.personal.exists()
    assert (box.home / "deploy-personal" / "marker.txt").read_text(encoding="utf-8") == "site\n"
    assert "건너뜀: 개인 묶음" not in r.stdout


def test_personal_src_env_first(tmp_path, wd_template, tls_pki):
    """env `WATCHDOG_PERSONAL_SRC` 가 형제보다 먼저다 — 형제에 있는 것은 배포되지 않는다."""
    box = _personal_box(tmp_path, wd_template, tls_pki)
    (box.personal / "sibling.txt").write_text("형제\n", encoding="utf-8")
    envp = box.root / "envp"
    envp.mkdir()
    (envp / "site.toml").write_text((box.personal / "site.toml").read_text(encoding="utf-8"), encoding="utf-8")
    (envp / "marker.txt").write_text("env\n", encoding="utf-8")
    r = box.run(rules=box.rules("https://192.0.2.8:8097"), env_extra={"WATCHDOG_PERSONAL_SRC": str(envp)})
    assert r.returncode == 0, r.stderr
    assert (box.home / "deploy-personal" / "marker.txt").is_file()
    assert not (box.home / "deploy-personal" / "sibling.txt").exists()


def test_personal_src_empty_skips_personal_side(tmp_path, wd_template, tls_pki):
    """개인 묶음이 없는 체크아웃 — 배포는 깨지지 않고 「건너뜀」 줄을 찍고, 개인 사본을 만들지 않는다."""
    box = Box(tmp_path, wd_template, "repo", sibling=False)
    installed = box.home / ".watchdog" / "site.toml"
    installed.parent.mkdir(parents=True)
    installed.write_text(box.site_text(bind="192.0.2.8", tls={"cert": tls_pki["cert"], "key": tls_pki["key"]}),
                         encoding="utf-8")
    r = box.run(rules=box.rules("https://192.0.2.8:8097"))
    assert r.returncode == 0, r.stderr
    assert sum(1 for ln in r.stdout.splitlines() if ln.startswith("건너뜀: 개인 묶음")) == 1, r.stdout
    assert not (box.home / "deploy-personal").exists()
    assert r.stdout.splitlines()[-1].startswith("배포 완료")


def test_bad_installed_site_is_replaced_and_deploy_completes(tmp_path, wd_template, tls_pki):
    """깔린 사이트 설정이 config 의 값 검사에 걸려도(`ctx_cmd = 3`) 개인 쪽의 성한 site.toml 로 덮고 배포가 끝까지 간다
    (리뷰 Important 1 — 개인 자리를 찾느라 깔린 설정 전체를 싣지 않는다)."""
    box = _personal_box(tmp_path, wd_template, tls_pki)
    installed = box.home / ".watchdog" / "site.toml"
    installed.parent.mkdir(parents=True)
    installed.write_text("[paths]\nctx_cmd = 3\n", encoding="utf-8")
    r = box.run(rules=box.rules("https://192.0.2.8:8097"))
    assert r.returncode == 0, r.stderr
    assert f"갱신: {installed}" in r.stdout and "Traceback" not in r.stderr
    assert installed.read_text(encoding="utf-8") == (box.personal / "site.toml").read_text(encoding="utf-8")
    assert r.stdout.splitlines()[-1].startswith("배포 완료")


# ── 코드가 경로로 읽는 파일(이슈 #20019) ──────────────────────────────────────────────

def _py_in(box, code):
    """배포 사본을 작업 디렉터리로 파이썬 한 줄 — 원본 트리가 `sys.path` 에 없다."""
    env = {k: v for k, v in os.environ.items() if not k.startswith(("WATCHDOG_", "OPS_SVC_", "PYTHONPATH"))}
    env.update(HOME=str(box.home), PYTHONDONTWRITEBYTECODE="1")
    return subprocess.run([sys.executable, "-c", code], cwd=str(box.dst), env=env, capture_output=True, text=True, timeout=120)


def test_deployed_copy_has_every_file_read_by_path(tmp_path, wd_template, tls_pki):
    """배포 사본의 코드가 제 트리에서 경로로 읽는 파일이 모두 실린다. 비밀 거름 규칙이 빠져 「팀으로 올리기」 카드가 안
    그려졌고, 화면 마킹이 부르는 `capture` 도 빠져 있었다. `bin` 폴더 자체는 뺀다 — 사용자 머신은 `[paths] cli_bin` 이 저장소다."""
    box = _personal_box(tmp_path, wd_template, tls_pki)
    r = box.run(rules=box.rules("https://192.0.2.8:8097"))
    assert r.returncode == 0, r.stderr
    assert runtime_paths.missing(str(box.wd), str(box.dst), skip=("bin",)) == []
    r = _py_in(box, "import os, pubgate, migrate; print(os.path.realpath(pubgate.scrub_module().__file__));"
                    " print(sum(n.startswith('secret') for n, _ in migrate.text_rules(identity=[], personal=[])))")
    assert r.returncode == 0, r.stderr
    path, n = r.stdout.split()
    assert path == os.path.realpath(box.dst / "secret-scrub" / "scrub.py") and int(n) > 0
    r = _py_in(box, "import subprocess, sys, sessionchat;"
                    " sys.exit(subprocess.run([sys.executable, sessionchat.CAPTURE, 'shot', '--help']).returncode)")
    assert r.returncode == 0 and "--trust-spki" in r.stdout, r.stderr
    assert sorted(os.listdir(box.dst / "secret-scrub")) == ["scrub.py"]      # 시험과 문서는 싣지 않는다
    r = _py_in(box, "import os, config; print(config.PC_SSH_BIN, os.access(config.PC_SSH_BIN, os.X_OK))")
    assert r.returncode == 0 and r.stdout.split() == [str(box.dst / "bin" / "pc-ssh"), "True"], r.stdout + r.stderr      # 등록 PC 로 가는 길(이슈 #20797)
    assert os.listdir(box.dst / "bin") == ["pc-ssh"]


def test_path_file_drift_and_residue(tmp_path, wd_template, tls_pki):
    """경로로 읽는 파일 하나만 바뀌거나 빠져도 「변경 없음」으로 끝나지 않고, 원본에 없으면 배포가 쓰기 전에 선다."""
    box = _personal_box(tmp_path, wd_template, tls_pki)
    rules = box.rules("https://192.0.2.8:8097")
    assert box.run(rules=rules).returncode == 0
    for rel in ("secret-scrub/scrub.py", "diff-report/capture", "diff-report/capture.mjs", "diff-report/look.mjs"):
        want = (box.wd / rel).read_bytes()
        (box.dst / rel).unlink()
        r = box.run(rules=rules)
        assert r.returncode == 0 and f"갱신: {rel}" in r.stdout, (rel, r.stdout, r.stderr)
        assert (box.dst / rel).read_bytes() == want
    r = box.run(rules=rules)
    assert r.returncode == 0 and "변경 없음 — 복사·재시작 생략" in r.stdout, r.stdout
    (box.wd / "secret-scrub" / "scrub.py").unlink()
    r = box.run(rules=rules)
    assert r.returncode == 1 and "secret-scrub/scrub.py" in r.stderr
    assert (box.dst / "secret-scrub" / "scrub.py").is_file()


# ── 배포 락(이슈 #20167) — 손 배포도 머지 워커의 자동 배포와 같은 `merge-deploy.lock` 안에서 돈다 ──────────────

LOCK_REL = os.path.join(".watchdog", "merge-deploy.lock")
STAMP_REL = os.path.join(".watchdog", "merge-deploy.stamp")
# 재시작 때 배포 락이 잡혀 있었는지 적는 가짜 systemctl — 새로 연 파일로 잡아 보므로 스크립트가 쥐고 있으면 못 잡는다.
FAKE_SYSTEMCTL_LOCKSPY = '''#!/bin/sh
echo "systemctl $*" >> "$FAKE_LOG"
case "$*" in
  *restart*) if flock -n -s "$HOME/.watchdog/merge-deploy.lock" true; then echo "lock free" >> "$FAKE_LOG"; else echo "lock held" >> "$FAKE_LOG"; fi ;;
esac
case "$*" in *NeedDaemonReload*) echo no ;; esac
exit 0
'''


def _hold_deploy_lock(box):
    """이 시험 프로세스가 배포 락을 EX 로 쥔다 → 열린 파일(닫으면 풀린다). 스크립트의 **조상**이 쥔 꼴 — 머지 워커가 쥔 채 부른 배포다."""
    import fcntl
    path = box.home / LOCK_REL
    path.parent.mkdir(parents=True, exist_ok=True)
    f = open(path, "a")
    fcntl.flock(f, fcntl.LOCK_EX)
    return f


def _hold_deploy_lock_elsewhere(box, secs):
    """다른 프로세스(스크립트의 조상이 아니다)가 배포 락을 `secs` 초 쥔다 — 머지 워커의 배포 도중에 손으로 친 꼴."""
    path = box.home / LOCK_REL
    path.parent.mkdir(parents=True, exist_ok=True)
    p = subprocess.Popen([sys.executable, "-c",
                          "import fcntl, sys, time; f = open(sys.argv[1], 'a'); fcntl.flock(f, fcntl.LOCK_EX);"
                          " print('ok', flush=True); time.sleep(float(sys.argv[2]))", str(path), str(secs)],
                         stdout=subprocess.PIPE, text=True)
    assert p.stdout.readline().strip() == "ok"
    return p


def _spy_box(tmp_path, wd_template, tls_pki):
    box = _personal_box(tmp_path, wd_template, tls_pki)
    (box.fake / "systemctl").write_text(FAKE_SYSTEMCTL_LOCKSPY)
    return box


def _lock_seen(box):
    return {c for c in box.calls() if c.startswith("lock ")}


def test_manual_deploy_holds_the_deploy_lock_and_bumps_the_stamp(tmp_path, wd_template, tls_pki):
    """손 배포는 재시작하는 동안 배포 락을 쥐고, 세대 표식을 올린다 — 도는 워커가 패스를 접고 새 코드로 다시 뜬다."""
    box = _spy_box(tmp_path, wd_template, tls_pki)
    r = box.run(rules=box.rules("https://192.0.2.8:8097"))
    assert r.returncode == 0, r.stderr
    assert _lock_seen(box) == {"lock held"}, box.calls()
    assert (box.home / STAMP_REL).read_text(encoding="utf-8").strip()


def test_manual_deploy_waits_while_the_worker_deploys_then_gives_up(tmp_path, wd_template, tls_pki):
    """머지 워커가 배포 중이면(남이 락을 쥐었으면) 그렇다고 알리고 기다린다 — 시한 안에 안 풀리면 아무것도 쓰지 않고 끝낸다."""
    box = _spy_box(tmp_path, wd_template, tls_pki)
    holder = _hold_deploy_lock_elsewhere(box, 30)
    try:
        r = box.run(rules=box.rules("https://192.0.2.8:8097"), env_extra={"WATCHDOG_DEPLOY_LOCK_WAIT": "1"})
    finally:
        holder.kill()
        holder.wait()
    assert r.returncode == 1, (r.stdout, r.stderr)
    assert "머지 워커가 배포 중" in r.stdout, r.stdout
    assert "배포하지 않았다" in r.stderr, r.stderr
    assert box.calls() == [] and not (box.home / ".watchdog" / "site.toml").exists()
    assert not (box.home / STAMP_REL).exists()


def test_manual_deploy_runs_once_the_worker_lets_go(tmp_path, wd_template, tls_pki):
    """기다리는 중에 워커가 락을 놓으면 그 뒤에 배포한다."""
    box = _spy_box(tmp_path, wd_template, tls_pki)
    holder = _hold_deploy_lock_elsewhere(box, 1.5)
    try:
        r = box.run(rules=box.rules("https://192.0.2.8:8097"), env_extra={"WATCHDOG_DEPLOY_LOCK_WAIT": "60"})
    finally:
        holder.wait()
    assert r.returncode == 0, r.stderr
    assert "머지 워커가 배포 중" in r.stdout, r.stdout
    assert _lock_seen(box) == {"lock held"}, box.calls()
    assert (box.home / STAMP_REL).exists()


@pytest.mark.parametrize("via_shell", [False, True])
def test_worker_called_deploy_does_not_wait_for_its_own_lock(tmp_path, wd_template, tls_pki, via_shell):
    """락을 쥔 프로세스가 스크립트의 조상이면(머지 워커가 쥔 채 부른 실행) 제 락을 기다리지 않는다 — 사이에 셸이 끼어도 같다.
    세대 표식은 워커가 올린다. 이 판을 싣는 첫 배포를 부르는 옛 워커도 표지 없이 이 길을 탄다."""
    box = _spy_box(tmp_path, wd_template, tls_pki)
    if via_shell:
        wrapped = box.script.with_name("deploy-console-wrapped")
        wrapped.write_text(f'#!/bin/sh\n"{box.script}" "$@"\nexit $?\n')
        wrapped.chmod(0o755)
        box.script = wrapped
    held = _hold_deploy_lock(box)
    try:
        r = box.run(rules=box.rules("https://192.0.2.8:8097"), env_extra={"WATCHDOG_DEPLOY_LOCK_WAIT": "1"})
    finally:
        held.close()
    assert r.returncode == 0, r.stderr
    assert "머지 워커가 배포 중" not in r.stdout + r.stderr
    assert not (box.home / STAMP_REL).exists()


# `/proc/locks` 에 배포 락 줄이 빠진 채 읽히는 꼴 — 읽는 사이 다른 락이 풀리면 커널 목록이 밀려 줄이 샌다(이슈 #20767). 파이썬의 `open` 을 갈아 만든다.
BLIND_LOCKS = '''import builtins, io
_open = builtins.open
builtins.open = lambda p, *a, **k: io.StringIO("") if p == "/proc/locks" else _open(p, *a, **k)
'''


def test_worker_called_deploy_knows_its_parent_when_the_kernel_lock_list_drops_a_line(tmp_path, wd_template, tls_pki):
    """`/proc/locks` 목록에서 제 부모의 락 줄이 빠져도 부모가 쥔 락을 알아본다 — 못 알아보면 그 락을 600초 기다리다 워커의 시한에 죽는다."""
    box = _spy_box(tmp_path, wd_template, tls_pki)
    blind = tmp_path / "blind"
    blind.mkdir()
    (blind / "sitecustomize.py").write_text(BLIND_LOCKS, encoding="utf-8")
    held = _hold_deploy_lock(box)
    try:
        r = box.run(rules=box.rules("https://192.0.2.8:8097"),
                    env_extra={"WATCHDOG_DEPLOY_LOCK_WAIT": "1", "PYTHONPATH": str(blind)})
    finally:
        held.close()
    assert r.returncode == 0, (r.stdout, r.stderr)
    assert "머지 워커가 배포 중" not in r.stdout + r.stderr


def _hold(box, text='{"why": "관제소를 w1 로 옮기는 중"}'):
    run = box.home / ".watchdog" / "run"
    run.mkdir(parents=True, exist_ok=True)
    (run / "hold.json").write_text(text, encoding="utf-8")


@pytest.mark.parametrize("text,said", [('{"why": "관제소를 w1 로 옮기는 중"}', "w1 로 옮기는 중"), ("{", "못 읽었다")])
def test_a_held_console_is_not_deployed(tmp_path, wd_template, tls_pki, text, said):
    """멈춘 관제소에는 손 배포가 아무것도 안 놓는다. 까닭을 못 읽어도 멈춤이다."""
    box = _spy_box(tmp_path, wd_template, tls_pki)
    _hold(box, text)
    r = box.run(rules=box.rules("https://192.0.2.8:8097"))
    assert r.returncode == 1 and said in r.stderr, r.stderr
    assert not any(box.dst.iterdir()) and not [c for c in box.calls() if "restart" in c]


def test_the_deploy_of_a_merge_already_running_passes_a_hold(tmp_path, wd_template, tls_pki):
    """도는 머지의 뒷일이다 — 멈춤은 그것이 끝나기를 기다린다."""
    box = _spy_box(tmp_path, wd_template, tls_pki)
    _hold(box)
    held = _hold_deploy_lock(box)
    try:
        r = box.run(rules=box.rules("https://192.0.2.8:8097"))
    finally:
        held.close()
    assert r.returncode == 0, r.stderr


def test_named_instance_claim_uses_site_port_not_env(tmp_path, wd_template):
    """벌 목록 줄의 포트는 머리 가드가 잰 `--site` 파일의 포트다 — env `OPS_SVC_PORT` 가 config.CONSOLE_PORT 를 덮어도 그 값을
    적지 않는다(리뷰 Minor 2)."""
    box = _named_box(tmp_path, wd_template)
    rules = {**box.rules("http://127.0.0.1:8098", plain=True), **box.rules("http://127.0.0.1:8123", plain=True)}
    env = {"WATCHDOG_HOME": str(box.wd_home), "OPS_SVC_PORT": "8123"}
    box.run("--site", str(box.site_file), rules=rules, env_extra=env)
    lst = (box.home / ".config" / "watchdog" / "instances.toml").read_text(encoding="utf-8")
    assert "port = 8098" in lst and "8123" not in lst


def test_named_instance_site_without_deploy_dir_names_the_key(tmp_path, wd_template):
    """`--site` 에 `[paths] deploy_dir` 가 없으면 그 키를 말하고 아무것도 쓰기 전에 선다(리뷰 Minor 3)."""
    box = _named_box(tmp_path, wd_template)
    box.site_file.write_text("\n".join(l for l in box.site_file.read_text(encoding="utf-8").splitlines()
                                       if not l.startswith("deploy_dir")) + "\n", encoding="utf-8")
    r = box.run("--site", str(box.site_file), rules={}, env_extra={"WATCHDOG_HOME": str(box.wd_home)})
    assert r.returncode == 2, (r.stdout, r.stderr)
    assert "[paths] deploy_dir 가 없다" in r.stderr and "절대경로" not in r.stderr
    assert not box.wd_home.exists() and not (box.home / ".config").exists() and box.calls() == []


def test_default_root_broken_site_arg_keeps_old_error(tmp_path, wd_template):
    """기본 뿌리의 `--site` 가 깨졌으면 옛 길 그대로 — site-install 의 rc 1 「사이트 설정이 깨졌다」(벌 가드의 rc 2 거절이
    아니다, 리뷰 Minor 1)."""
    box = _team_box(tmp_path, wd_template)
    box.site_file.write_text("[console\nbroken", encoding="utf-8")
    r = _team_run(box)
    assert r.returncode == 1, (r.stdout, r.stderr)
    assert "사이트 설정이 깨졌다" in r.stderr and "거절:" not in r.stderr
    assert not (box.home / ".watchdog" / "site.toml").exists()
