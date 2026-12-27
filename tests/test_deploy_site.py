"""배포의 사이트 설정 깔기(이슈 #1050, 3단계 판 A Task 8) — `bin/deploy-console` 의 site-install 블록.

사용자 값의 정본은 claude-home 의 개인 쪽 `tools/watchdog-personal/site.toml` 이다. 배포가 그것을
`~/.watchdog/site.toml` 로 깐다 — 없으면 깔고, 다르면 덮기 전에 `diff -u` 를 찍고, 깨졌으면 콘솔이
기동 거부로 재시작 고리에 빠지기 전에 멈춘다. 개인 쪽에 site.toml 이 없으면(팀 설치) 아무것도 안 한다.

스크립트 전체는 돌리지 않는다(배포 사본을 건드리고 상주 콘솔을 재시작한다) — `test_deploy_plugins.py`
처럼 표식 사이 블록을 떼어 임시 HOME 에서 돌린다. 값은 문서용 대역 192.0.2.0/24 만 쓴다.
"""
import os
import stat
import subprocess

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SCRIPT = os.path.join(HERE, "bin", "deploy-console")

GOOD = '[console]\nbind = "192.0.2.8"\nport = 8097\n'
OTHER = '[console]\nbind = "192.0.2.9"\nport = 8097\n'


def _lines():
    with open(SCRIPT, encoding="utf-8") as f:
        return f.read().splitlines()


def _block():
    """`# >>> site-install` 와 `# <<< site-install` 사이(표식 줄 제외)."""
    lines = _lines()
    begin = [i for i, s in enumerate(lines) if s.startswith("# >>> site-install")]
    end = [i for i, s in enumerate(lines) if s.startswith("# <<< site-install")]
    assert len(begin) == 1 and len(end) == 1 and begin[0] < end[0], \
        "site-install 블록의 표식이 한 쌍이어야 테스트가 그 블록을 뗀다"
    return "\n".join(lines[begin[0] + 1:end[0]])


def _run(tmp_path, personal_text=None):
    """임시 HOME 과 임시 개인 원본으로 블록을 돌린다. cwd 는 이 저장소의 관제소(sitecfg 가 있다)."""
    home = tmp_path / "home"
    home.mkdir(exist_ok=True)
    personal = tmp_path / "watchdog-personal"
    personal.mkdir(exist_ok=True)
    if personal_text is not None:
        (personal / "site.toml").write_text(personal_text, encoding="utf-8")
    env = {k: v for k, v in os.environ.items() if not k.startswith("WATCHDOG_")}
    env.update(HOME=str(home), PERSONAL_SRC=str(personal))
    script = "set -euo pipefail\n" + _block() + '\necho "site_dirty=$site_dirty"\n'
    r = subprocess.run(["bash", "-c", script], cwd=HERE, env=env,
                       capture_output=True, text=True, timeout=60)
    return r, home / ".watchdog" / "site.toml"


def test_block_sits_before_the_cert_gate_and_the_drift_count():
    """콘솔의 인증서 게이트(`config.TLS_CERT`)와 헬스체크가 site.toml 을 읽으므로 그보다 앞이다.
    차이가 났다는 것은 재시작으로 이어져야 한다(`changed` 에 더한다)."""
    lines = _lines()
    first = lambda pred: next(i for i, s in enumerate(lines) if pred(s))  # noqa: E731
    begin = first(lambda s: s.startswith("# >>> site-install"))
    assert first(lambda s: s == 'cd "$SRC"') < begin < first(lambda s: s == "changed=0")
    assert begin < first(lambda s: "tlsserve.cert_problem" in s and not s.lstrip().startswith("#"))
    body = "\n".join(s for s in lines if not s.lstrip().startswith("#"))
    assert '[ "$site_dirty" -eq 0 ] || changed=1' in body
    assert body.index("changed=0") < body.index('[ "$site_dirty" -eq 0 ] || changed=1') \
        < body.index('if [ "$changed" -eq 0 ]')
    # 개인 사본 비교와 복사는 site.toml 을 걷는다(개인 플러그인 배포 사본에는 안 간다).
    assert "-x site.toml" in body
    assert 'swap_dir "$PERSONAL_SRC" "$PERSONAL_DST" conftest.py site.toml' in body


def test_deploy_installs_site_toml_when_missing(tmp_path):
    r, dst = _run(tmp_path, GOOD)
    assert r.returncode == 0, r.stderr
    assert dst.read_text(encoding="utf-8") == GOOD
    assert stat.S_IMODE(dst.stat().st_mode) == 0o600
    assert "깔았다" in r.stdout and "site_dirty=1" in r.stdout


def test_deploy_prints_diff_before_overwrite(tmp_path):
    dst = tmp_path / "home" / ".watchdog" / "site.toml"
    dst.parent.mkdir(parents=True)
    dst.write_text(OTHER, encoding="utf-8")
    r, dst = _run(tmp_path, GOOD)
    assert r.returncode == 0, r.stderr
    assert dst.read_text(encoding="utf-8") == GOOD
    assert '-bind = "192.0.2.9"' in r.stdout and '+bind = "192.0.2.8"' in r.stdout
    assert "site_dirty=1" in r.stdout
    # 같으면 말없이 지나간다.
    r, _ = _run(tmp_path, GOOD)
    assert r.returncode == 0, r.stderr
    assert r.stdout.strip() == "site_dirty=0"


def test_deploy_refuses_broken_site_toml(tmp_path):
    dst = tmp_path / "home" / ".watchdog" / "site.toml"
    dst.parent.mkdir(parents=True)
    dst.write_text(OTHER, encoding="utf-8")
    r, dst = _run(tmp_path, "[console\nbind = \n")
    assert r.returncode != 0
    assert "site.toml" in r.stderr and "깨졌다" in r.stderr
    assert dst.read_text(encoding="utf-8") == OTHER, "깨진 파일로 덮으면 안 된다"


def test_deploy_keeps_the_values_of_this_pc(tmp_path):
    """`site.local.toml`(이슈 #20676) — 덮지도 지우지도 않고, 검사는 덮은 뒤의 값으로 한다."""
    root = tmp_path / "home" / ".watchdog"
    root.mkdir(parents=True)
    top = root / "site.local.toml"
    top.write_text('[console]\nbind = "127.0.0.1"\nredirect = "https://192.0.2.8:8097"\n', encoding="utf-8")
    was = top.read_bytes(), top.stat().st_mtime_ns
    for text in (GOOD, OTHER):
        r, dst = _run(tmp_path, text)
        assert r.returncode == 0 and "site_dirty=1" in r.stdout and str(top) in r.stdout, r.stderr
        assert dst.read_text(encoding="utf-8") == text and (top.read_bytes(), top.stat().st_mtime_ns) == was
    r, _dst = _run(tmp_path, OTHER)
    assert "site_dirty=0" in r.stdout


def test_deploy_stops_when_the_merged_setting_would_not_start(tmp_path):
    root = tmp_path / "home" / ".watchdog"
    root.mkdir(parents=True)
    top = root / "site.local.toml"
    for bad in ("[console\n", '[console]\nredirect = "http://192.0.2.8"\n', None):
        top.unlink(missing_ok=True)
        top.write_text(bad, encoding="utf-8") if bad else top.symlink_to("nowhere")
        r, dst = _run(tmp_path, GOOD)
        assert r.returncode == 1 and "site.local.toml" in r.stderr and not dst.exists() and os.path.lexists(top)


def test_deploy_skips_without_personal_site(tmp_path):
    r, dst = _run(tmp_path, None)
    assert r.returncode == 0, r.stderr
    assert not dst.exists()
    assert r.stdout.strip() == "site_dirty=0"


def test_deploy_refuses_site_toml_that_config_rejects(tmp_path):
    """TOML 은 멀쩡해도 `config` 가 값의 꼴로 거절하는 파일(예: 빈칸 든 `[paths] cli_bin`)은 깔지 않는다 —
    깔면 다음 재시작에서 콘솔이 기동 거부로 재시작 고리에 빠진다(머지 전 리뷰)."""
    dst = tmp_path / "home" / ".watchdog" / "site.toml"
    dst.parent.mkdir(parents=True)
    dst.write_text(OTHER, encoding="utf-8")
    r, dst = _run(tmp_path, GOOD + '[paths]\ncli_bin = "~/my tools/bin"\n')
    assert r.returncode != 0
    assert "깨졌다" in r.stderr and "cli_bin" in r.stderr
    assert dst.read_text(encoding="utf-8") == OTHER


BAD_LINKS = ('[[links]]\nid = "ok"\nlabel = "멀쩡"\nurl = "https://192.0.2.1/"\n'
             '[[links]]\nid = "x"\nlabel = "엑스"\nurl = "javascript:alert(1)?token=abc"\n')


def test_deploy_warns_about_dropped_links_but_never_blocks(tmp_path):
    """틀린 `[[links]]` 줄은 기동을 막지 않고 메뉴에서만 빠진다 — 배포는 가고, 한 줄로 알린다(이슈 #20434). 주소는 싣지 않는다."""
    r, dst = _run(tmp_path, GOOD + BAD_LINKS)
    assert r.returncode == 0, r.stderr
    assert dst.read_text(encoding="utf-8") == GOOD + BAD_LINKS and "site_dirty=1" in r.stdout
    [note] = [s for s in r.stderr.splitlines() if s.startswith("주의: 사이트 설정의 메뉴 링크")]
    assert "1줄이 틀려" in note and "2번째 줄 엑스:" in note and "abc" not in note
    r, _ = _run(tmp_path, GOOD)
    assert "메뉴 링크" not in r.stderr
