"""이슈 #579 태스크 1 — 발사 프리플라이트 오탐 수정.

세 갈래 오탐을 겨눈다: ① 한글 조사·산문 한 단어가 SSH 호스트로 뽑히는 것
(유니코드 `\\w`, 옛 정규식이 줄 전체를 삼키는 것) ② SSH 별칭이 실제로는
ProxyCommand 를 타는데 별칭 자체로 TCP 를 두드려 거짓 실패를 내는 것 ③
아직 없는 경로(부모만 있거나 다른 머신 홈)를 전부 "경로 없음" 으로 접는
것. 세 갈래 다 **틀린 검사가 발사를 막는** 방향의 결함이고, 이슈 #579 자신의
등록이 그 첫 피해자였다.

컨트롤러 룰링(R1~R5, task-1-brief.md)이 설계 본문보다 우선한다. 특히 R4 —
이 파일의 어떤 테스트도 진짜 ssh 를 실행하거나 소켓을 열지 않는다
(`preflight.subprocess.run`·`preflight.socket.create_connection` 을 매
probe 테스트마다 monkeypatch 한다. tracker DB 격리는 conftest 가 이미 한다).
"""
import os
import subprocess
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import pytest

import preflight


class _FakeCompleted:
    """`subprocess.run` 의 반환값 흉내 — `.returncode`·`.stdout` 만 쓴다."""

    def __init__(self, returncode, stdout):
        self.returncode = returncode
        self.stdout = stdout


class _FakeSocket:
    """`with socket.create_connection(...):` 흉내 — 진짜 소켓 없이."""

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


def _capturing_connect(seen):
    """호출 인자를 `seen["addr"]` 에 담고 성공한 것처럼 돌려준다."""
    def _connect(addr, timeout=None):
        seen["addr"] = addr
        return _FakeSocket()
    return _connect


# ── SSH 추출: 토큰 파서(R1·R2) ───────────────────────────────────────────

def test_ssh_extract_korean_particle_no_host():
    """"ssh 를 끊어도" 의 "를" 이 호스트로 뽑히면 안 된다(유니코드 `\\w` 오탐 —
    이슈 #579 자신을 막았던 그 문장). kind 로만 보면 안 된다 — 옛 코드는
    ssh 매치를 전부 kind "tcp" 로 냈으니 "ssh 종류가 없다" 는 옛 코드에서도
    항상 참이라 오탐을 못 잡는다. 아무 자원도 안 뽑혀야 진짜 회귀 검증이다."""
    res = preflight.extract_resources("본문에서 ssh 를 끊어도 된다고 적으면.")
    assert res == []


def test_ssh_extract_second_occurrence_on_same_line():
    """R1: 한 줄에 ssh 가 두 번(산문 설명 + 실제 명령) 나오면 lookahead 라
    첫 매치가 공백만 삼키고, 둘째 매치에서 진짜 대상을 본다."""
    res = preflight.extract_resources(
        "ssh 별칭 esq-laptop 은 ProxyCommand 별칭이다. ssh esq-laptop 로 접속한다.")
    assert [r["host"] for r in res if r["kind"] == "ssh"] == ["esq-laptop"]


def test_ssh_extract_dash_o_space_form():
    res = preflight.extract_resources("ssh -o BatchMode=yes esq-laptop 로 접속")
    assert [r["host"] for r in res if r["kind"] == "ssh"] == ["esq-laptop"]


def test_ssh_extract_dash_o_bundled_form():
    res = preflight.extract_resources("ssh -oBatchMode=yes esq-laptop 로 접속")
    assert [r["host"] for r in res if r["kind"] == "ssh"] == ["esq-laptop"]


def test_ssh_extract_argv_word_dropped():
    """"argv" 같은 산문 한 단어는 옛 오탐이었다 — 순수 알파벳 한 단어는
    버린다(R2, fail-open). kind 가 아니라 결과 자체를 본다 — 옛 코드는 ssh
    매치를 전부 kind "tcp" 로 냈다."""
    res = preflight.extract_resources("ssh argv 로 부르면 실패한다")
    assert res == []


def test_ssh_extract_port_option_space_form_drops_prose_host():
    """R2: `ssh -p 2222 host` 는 "host" 가 순수 알파벳 한 단어라 버려진다 —
    예전엔 옵션 값 2222 를 호스트로 오인했지만, 지금은 그 자리에 진짜 산문이
    와도 fail-open 이다(틀린 검사 < 없는 검사)."""
    assert preflight.extract_resources("ssh -p 2222 host 로 접속") == []


def test_ssh_extract_port_option_bundled_dotted_host():
    res = preflight.extract_resources("ssh -p2222 my-host.")
    assert [r["host"] for r in res if r["kind"] == "ssh"] == ["my-host"]


def test_ssh_extract_port_option_bundled_alpha_host_dropped():
    """R2 명시 사례 — `ssh -p2222 host.` 는 아무것도 안 뽑는다("host" 가
    순수 알파벳 한 단어)."""
    assert preflight.extract_resources("ssh -p2222 host.") == []


def test_ssh_extract_ipv4_host():
    res = preflight.extract_resources("ssh 192.0.2.43 로 접속")
    assert "ssh 192.0.2.43 (22)" in [r["label"] for r in res]


def test_ssh_extract_user_at_host():
    res = preflight.extract_resources("빌드 서버 ssh esq@192.0.2.43 로 접속")
    assert [r["host"] for r in res if r["kind"] == "ssh"] == ["192.0.2.43"]


def test_ssh_extract_localhost_and_loopback_still_skipped():
    """kind 가 아니라 결과 자체를 본다 — 옛 코드는 ssh 매치를 전부 kind
    "tcp" 로 냈다."""
    res = preflight.extract_resources("ssh localhost 확인, ssh 127.0.0.1 확인")
    assert res == []


def test_ssh_extract_label_and_kind_for_real_host():
    """레이블 형식(`test_issue107.py` 단언)과 kind("ssh", "tcp" 아님)를
    같이 확인한다 — kind 가 바뀌었는데 `probe` 의 `elif` 가 없으면 SSH
    자원이 경로 검사로 떨어져 전부 "경로 없음" 이 된다."""
    res = preflight.extract_resources("ssh esq-laptop 로 접속")
    assert res == [{"kind": "ssh", "label": "ssh esq-laptop (22)",
                    "host": "esq-laptop", "port": 22}]


# ── URL 추출: re.ASCII(태스크 1 항목 1) ──────────────────────────────────

def test_url_extract_ascii_stops_at_korean_particle():
    """`http://example.com에서` 의 "에서" 가 호스트에 안 묻어야 한다 — SSH
    와 같은 유니코드 `\\w` 병."""
    res = preflight.extract_resources("문서는 http://example.com에서 확인")
    labels = [r["label"] for r in res]
    assert "example.com:80" in labels
    assert not any("에서" in x for x in labels)


# ── 경로 추출: +·@ 허용, glob 꼬리 잘림(태스크 1 항목 4) ──────────────────

def test_path_extract_keeps_plus_in_label():
    """옛 정규식은 "+" 에서 멈춰 "jdk-17.0.20" 까지만 남기고 "+8/bin/java"
    를 통째로 잃었다(#151)."""
    res = preflight.extract_resources("자바는 `~/.jdks/jdk-17.0.20+8/bin/java` 다")
    assert "~/.jdks/jdk-17.0.20+8/bin/java" in [r["label"] for r in res]


def test_path_extract_truncates_glob_tail_to_directory():
    """glob 꼬리(#219 `*`) 앞은 실재 파일이 아니다 — 마지막 "/" 까지 잘라
    디렉터리만 남긴다."""
    res = preflight.extract_resources("결과는 ~/.watchdog/reports/file*.json 다")
    assert [r["label"] for r in res if r["kind"] == "path"] == [
        "~/.watchdog/reports/"]


def test_path_extract_drops_bare_tilde_after_truncation():
    """잘라내고 남은 게 "~/" 뿐이면 자원이 아니다(자리표시자)."""
    res = preflight.extract_resources("패턴은 ~/x*.log 다")
    assert not any(r["kind"] == "path" for r in res)


def test_path_extract_drops_bare_home_after_truncation():
    res = preflight.extract_resources("패턴은 /home/X*.log 다")
    assert not any(r["kind"] == "path" for r in res)


# ── 최종 리뷰 I1: 글롭 꼬리 방아쇠 — 본문 끝은 안 자르고 "…" 는 자른다 ──────

def test_path_extract_not_truncated_when_match_ends_at_text_end():
    """빈 문자열은 모든 문자열의 부분 문자열이라 `"" in "*?[{…"` 가 파이썬에서
    True 로 나온다 — 매치가 본문 끝에서 끝나면 다음 글자가 아예 없는데(빈
    슬라이스) 옛 코드는 그걸 글롭 꼬리로 오인해 잘랐다(최종 리뷰 I1(a)).
    본문 끝 경로는 파일 그대로 남아야 한다."""
    res = preflight.extract_resources("자바는 ~/.jdks/jdk-17.0.20+8/bin/java")
    assert [r["label"] for r in res if r["kind"] == "path"] == [
        "~/.jdks/jdk-17.0.20+8/bin/java"]


def test_probe_path_at_text_end_still_fails_when_parent_missing(
        tmp_path, monkeypatch):
    """"본문 끝은 안 자른다"가 "본문 끝은 무조건 통과"로 잘못 구현되지
    않았는지 판별력 있게 잰다 — 두 단계 깊이(`a` 는 있고 `a/b` 는 없다)라
    부모(`a/b`)가 실제로 없으면 여전히 차단해야 한다."""
    monkeypatch.setenv("HOME", str(tmp_path))
    (tmp_path / "a").mkdir()
    res = preflight.extract_resources("경로는 ~/a/b/c.jar")
    paths = [r for r in res if r["kind"] == "path"]
    assert paths == [{"kind": "path", "label": "~/a/b/c.jar",
                      "path": "~/a/b/c.jar"}]
    results = preflight.probe(paths)
    assert results == [{"label": "~/a/b/c.jar", "ok": False,
                        "detail": "경로 없음"}]


def test_path_extract_ellipsis_tail_truncates_to_directory():
    """설계 A-4·task-1-brief 원문은 "매치 바로 뒤 글자가 `*?[{…` 중 하나면"
    이다 — 구현이 `…` 를 상수에서 빠뜨렸다(최종 리뷰 I1(b), 보고 안 된 이탈).
    `…` 뒤도 글롭 꼬리로 보고 마지막 "/" 까지 잘라야 한다."""
    res = preflight.extract_resources(
        "누락: `~/.claude/projects/"
        "-home-user-git-EdgeSquare--worktrees-zz-no-such-579/"
        "50e03c7b-….jsonl`")
    assert [r["label"] for r in res if r["kind"] == "path"] == [
        "~/.claude/projects/"
        "-home-user-git-EdgeSquare--worktrees-zz-no-such-579/"]


def test_probe_path_ellipsis_tail_passes_via_parent_rule(
        tmp_path, monkeypatch):
    """`…` 로 잘린 디렉터리 자체는 없어도 그 부모(실존 디렉터리)가 있으면
    통과한다 — 최종 리뷰 I1(b) 가 든 예시(`<uuid 앞부분>….jsonl` 형)를
    그대로 재현: 이 모양이 ORIGINAL_579 자신의 차단 줄이었다."""
    monkeypatch.setenv("HOME", str(tmp_path))
    (tmp_path / "existing").mkdir()
    res = preflight.extract_resources("경로: `~/existing/missing/abc-….jsonl`")
    paths = [r for r in res if r["kind"] == "path"]
    assert paths == [{"kind": "path", "label": "~/existing/missing/",
                      "path": "~/existing/missing/"}]
    results = preflight.probe(paths)
    assert results == [{"label": "~/existing/missing/", "ok": True,
                        "detail": "없음 — 부모 있음(작업이 만들 자리)"}]


# ── 경로 두드리기: 4단 판정(태스크 1 항목 4, R3) ──────────────────────────

def test_probe_path_tier1_exists(tmp_path):
    f = tmp_path / "real.txt"
    f.write_text("x")
    res = preflight.probe([{"kind": "path", "label": str(f), "path": str(f)}])
    assert res == [{"label": str(f), "ok": True, "detail": "있음"}]


def test_probe_path_tier2_parent_exists_strips_trailing_slash_first(
        tmp_path, monkeypatch):
    """R3: 부모는 `os.path.dirname(expanded.rstrip("/"))` 다 — 안 그러면
    "~/.watchdog/jdbc/" 의 부모가 "jdbc" 자기 자신으로 잘못 나온다."""
    monkeypatch.setenv("HOME", str(tmp_path))
    (tmp_path / ".watchdog").mkdir()
    res = preflight.probe([{"kind": "path", "label": "~/.watchdog/jdbc/",
                            "path": "~/.watchdog/jdbc/"}])
    assert res == [{"label": "~/.watchdog/jdbc/", "ok": True,
                    "detail": "없음 — 부모 있음(작업이 만들 자리)"}]


def test_probe_path_tier3_home_missing_on_this_machine():
    """다른 머신 홈(`/home/<u>`)이 이 머신에 없으면 "못 잼" 으로 통과시킨다
    — 이 머신에 그 사용자 홈은 없다(대문자 이름은 리눅스 사용자 이름 꼴이 아니다)."""
    res = preflight.probe([{"kind": "path",
                            "label": "/home/NO_SUCH_USER_579/a",
                            "path": "/home/NO_SUCH_USER_579/a"}])
    assert res == [{"label": "/home/NO_SUCH_USER_579/a", "ok": True,
                    "detail": "이 머신에 없는 홈 — 못 잼"}]


def test_probe_path_tier4_bogus_path_on_real_home_fails(tmp_path, monkeypatch):
    """같은 머신인데 부모조차 없는 순수 오타 경로는 여전히 막는다 —
    fail-open 이 전부를 통과시키는 게 아니다."""
    monkeypatch.setenv("HOME", str(tmp_path))
    res = preflight.probe([{"kind": "path", "label": "~/nope/deep/path",
                            "path": "~/nope/deep/path"}])
    assert res == [{"label": "~/nope/deep/path", "ok": False,
                    "detail": "경로 없음"}]


# ── SSH 두드리기: `ssh -G` 해석 세 갈래 + rc≠0(태스크 1 항목 3, R4) ───────

def test_probe_ssh_proxy_skips_tcp_check(monkeypatch):
    """ProxyCommand 가 있으면 TCP 를 두드리지 않는다 — 부르면 즉시 테스트를
    실패시켜 "안 불렀다"를 증명한다."""
    def fake_run(argv, **kw):
        assert argv == ["ssh", "-G", "esq-laptop"]
        return _FakeCompleted(
            0, "hostname esq-laptop\nproxycommand nc -X connect esq-vpn 22\n")
    monkeypatch.setattr(preflight.subprocess, "run", fake_run)

    def fake_connect(*a, **kw):
        pytest.fail("프록시 경유인데 TCP 를 두드렸다")
    monkeypatch.setattr(preflight.socket, "create_connection", fake_connect)

    res = preflight.probe([{"kind": "ssh", "label": "ssh esq-laptop (22)",
                            "host": "esq-laptop", "port": 22}])
    assert res == [{"label": "ssh esq-laptop (22)", "ok": True,
                    "detail": "프록시 경유 — 못 잼"}]


def test_probe_ssh_resolves_hostname_and_port(monkeypatch):
    """프록시가 없으면 `ssh -G` 가 돌려준 HostName·Port 로 두드린다 — 별칭이
    아니라 실제 대상이어야 한다."""
    def fake_run(argv, **kw):
        return _FakeCompleted(0, "hostname 192.0.2.43\nport 2222\n")
    monkeypatch.setattr(preflight.subprocess, "run", fake_run)
    seen = {}
    monkeypatch.setattr(preflight.socket, "create_connection",
                        _capturing_connect(seen))

    res = preflight.probe([{"kind": "ssh", "label": "ssh esq-laptop (22)",
                            "host": "esq-laptop", "port": 22}])
    assert seen["addr"] == ("192.0.2.43", 2222)
    assert res == [{"label": "ssh esq-laptop (22)", "ok": True, "detail": "도달"}]


def test_probe_ssh_missing_binary_falls_back_to_raw_host(monkeypatch):
    """ssh 가 없으면(OSError) 종전처럼 원본 (host, 22) 로 두드린다."""
    def fake_run(argv, **kw):
        raise FileNotFoundError("ssh 없음")
    monkeypatch.setattr(preflight.subprocess, "run", fake_run)
    seen = {}
    monkeypatch.setattr(preflight.socket, "create_connection",
                        _capturing_connect(seen))

    res = preflight.probe([{"kind": "ssh", "label": "ssh esq-tower (22)",
                            "host": "esq-tower", "port": 22}])
    assert seen["addr"] == ("esq-tower", 22)
    assert res == [{"label": "ssh esq-tower (22)", "ok": True, "detail": "도달"}]


def test_probe_ssh_timeout_falls_back_to_raw_host(monkeypatch):
    """`ssh -G` 가 시간을 넘기면(TimeoutExpired) 종전처럼 원본 (host, 22)."""
    def fake_run(argv, **kw):
        raise subprocess.TimeoutExpired(cmd=argv, timeout=kw.get("timeout", 2))
    monkeypatch.setattr(preflight.subprocess, "run", fake_run)
    seen = {}
    monkeypatch.setattr(preflight.socket, "create_connection",
                        _capturing_connect(seen))

    res = preflight.probe([{"kind": "ssh", "label": "ssh esq-tower (22)",
                            "host": "esq-tower", "port": 22}])
    assert seen["addr"] == ("esq-tower", 22)
    assert res == [{"label": "ssh esq-tower (22)", "ok": True, "detail": "도달"}]


def test_probe_ssh_nonzero_rc_falls_back_to_raw_host(monkeypatch):
    """`ssh -G` 가 rc≠0 이면(알 수 없는 옵션 등) 종전처럼 원본 (host, 22) —
    이번엔 그 접속마저 실패하는 갈래도 같이 본다."""
    def fake_run(argv, **kw):
        return _FakeCompleted(255, "")
    monkeypatch.setattr(preflight.subprocess, "run", fake_run)

    def fake_connect(addr, timeout=None):
        raise ConnectionRefusedError("Connection refused")
    monkeypatch.setattr(preflight.socket, "create_connection", fake_connect)

    res = preflight.probe([{"kind": "ssh", "label": "ssh esq-tower (22)",
                            "host": "esq-tower", "port": 22}])
    assert res[0]["ok"] is False
    assert res[0]["label"] == "ssh esq-tower (22)"


# ── 최종 리뷰 I2: 명령줄 프록시(-J·-o ProxyJump·-o ProxyCommand) ──────────
# 옛 구현은 `-J` 값을 옵션으로 정확히 건너뛰기만 하고 그 사실을 버려,
# `_probe_ssh` 가 실제 목적지로 `ssh -G` 를 불렀다 — 설정 파일엔 그 대상의
# alias 가 없어 프록시를 못 읽고 그대로 TCP 를 두드려 거짓 차단을 냈다.

def test_ssh_extract_command_line_dash_j_space_form_marks_proxied(
        monkeypatch):
    res = preflight.extract_resources(
        "ssh -J esq-laptop user@192.0.2.45 로 VM 에 들어간다")
    ssh = [r for r in res if r["kind"] == "ssh"]
    assert ssh == [{"kind": "ssh", "label": "ssh 192.0.2.45 (22)",
                    "host": "192.0.2.45", "port": 22, "proxied": True}]

    def fail_run(argv, **kw):
        pytest.fail("프록시 경유인데 ssh -G 를 불렀다")
    monkeypatch.setattr(preflight.subprocess, "run", fail_run)

    def fail_connect(*a, **kw):
        pytest.fail("프록시 경유인데 TCP 를 두드렸다")
    monkeypatch.setattr(preflight.socket, "create_connection", fail_connect)

    assert preflight.probe(ssh) == [
        {"label": "ssh 192.0.2.45 (22)", "ok": True,
         "detail": "프록시 경유 — 못 잼"}]


def test_ssh_extract_command_line_dash_o_proxyjump_marks_proxied(
        monkeypatch):
    res = preflight.extract_resources(
        "ssh -o ProxyJump=esq-laptop host-a.example 로 접속")
    ssh = [r for r in res if r["kind"] == "ssh"]
    assert ssh == [{"kind": "ssh", "label": "ssh host-a.example (22)",
                    "host": "host-a.example", "port": 22, "proxied": True}]

    def fail_run(argv, **kw):
        pytest.fail("프록시 경유인데 ssh -G 를 불렀다")
    monkeypatch.setattr(preflight.subprocess, "run", fail_run)

    def fail_connect(*a, **kw):
        pytest.fail("프록시 경유인데 TCP 를 두드렸다")
    monkeypatch.setattr(preflight.socket, "create_connection", fail_connect)

    assert preflight.probe(ssh) == [
        {"label": "ssh host-a.example (22)", "ok": True,
         "detail": "프록시 경유 — 못 잼"}]


def test_ssh_extract_command_line_dash_o_bundled_proxyjump_marks_proxied():
    """붙여 쓴 `-oProxyJump=` 형(컨트롤러 룰링 명시 사례)."""
    res = preflight.extract_resources(
        "ssh -oProxyJump=esq-laptop host-a.example 로 접속")
    ssh = [r for r in res if r["kind"] == "ssh"]
    assert ssh[0].get("proxied") is True
    assert ssh[0]["host"] == "host-a.example"


def test_ssh_extract_command_line_proxy_option_name_case_insensitive():
    res = preflight.extract_resources(
        "ssh -o proxyjump=esq-laptop host-a.example 로 접속")
    ssh = [r for r in res if r["kind"] == "ssh"]
    assert ssh[0].get("proxied") is True


def test_ssh_extract_command_line_dash_j_bundled_form_marks_proxied():
    res = preflight.extract_resources(
        "ssh -Jesq-laptop user@192.0.2.45 로 접속")
    ssh = [r for r in res if r["kind"] == "ssh"]
    assert ssh[0]["host"] == "192.0.2.45"
    assert ssh[0].get("proxied") is True


def test_ssh_extract_command_line_proxycommand_none_is_not_proxied():
    """값이 "none"(대소문자 무관)이면 프록시가 아니다 — `ProxyCommand none`
    은 오히려 프록시를 끄는 관용구다."""
    res = preflight.extract_resources(
        "ssh -o ProxyCommand=none host-b.example 로 접속")
    ssh = [r for r in res if r["kind"] == "ssh"]
    assert ssh == [{"kind": "ssh", "label": "ssh host-b.example (22)",
                    "host": "host-b.example", "port": 22}]
    assert "proxied" not in ssh[0]


# ── 이월 minor #6(strip 순서) — I2 와 함께만 고친다(단독 수정은 fail-open) ─
# strip 순서만 고치고 I2(프록시 표식)가 없으면 이 표본은 `ssh 192.0.2.45
# (22)` 를 뽑아 실제로 `ssh -G` 를 부르고 TCP 를 두드려 거짓 차단을 낸다
# (최종 리뷰 I2 본문 — #480 형 회귀). 프록시 표식과 같은 웨이브에서만 안전.

def test_ssh_extract_backtick_comma_destination_is_proxied(monkeypatch):
    """백틱으로 감싸고 바로 쉼표가 붙은 목적지 토큰(이슈 #480 형 마크다운
    서식) — strip 순서가 옛 순서(따옴표 strip 먼저, 구두점 rstrip 나중)면
    끝 백틱이 안 벗겨져 fullmatch 가 실패해 자원이 아예 안 뽑혔다. 순서를
    뒤집으면 뽑히고, 이번 웨이브에선 `-J` 프록시 표식도 같이 실려 `ssh -G`
    없이 통과한다."""
    res = preflight.extract_resources(
        "`ssh -J esq-laptop user@192.0.2.45`, 로 VM 에 들어간다")
    ssh = [r for r in res if r["kind"] == "ssh"]
    assert ssh == [{"kind": "ssh", "label": "ssh 192.0.2.45 (22)",
                    "host": "192.0.2.45", "port": 22, "proxied": True}]

    def fail_run(argv, **kw):
        pytest.fail("프록시 경유인데 ssh -G 를 불렀다")
    monkeypatch.setattr(preflight.subprocess, "run", fail_run)

    def fail_connect(*a, **kw):
        pytest.fail("프록시 경유인데 TCP 를 두드렸다")
    monkeypatch.setattr(preflight.socket, "create_connection", fail_connect)

    assert preflight.probe(ssh) == [
        {"label": "ssh 192.0.2.45 (22)", "ok": True,
         "detail": "프록시 경유 — 못 잼"}]


# ── 회귀: 차단 로그에서 복원한 원래 표기(컨트롤러 룰링) ────────────────────

ORIGINAL_579 = (
    "- 한글 호스트: 본문에서 ssh 를 끊어도 된다고 적으면 조사가 호스트로 뽑힌다.\n"
    "- SSH 별칭: ssh 별칭 esq-laptop 은 ProxyCommand 별칭이다. ssh esq-laptop 로 접속한다.\n"
    "- 열린 #533·#549 는 ssh 로 넘기면 막힌다.\n"
    "- 경로: `~/.jdks/jdk-17.0.20+8/bin/java` · "
    "`~/.claude/projects/-home-user-git-EdgeSquare/50e03c7b-….jsonl` · 작업이 만들 `~/.watchdog/jdbc/`\n")


def test_original_579_body_ssh_extraction_regression():
    """R1 회귀: 첫 ssh(산문 설명)의 한글 조사는 안 뽑히고, 둘째 ssh(진짜
    명령)의 esq-laptop 만 kind "ssh" 로 뽑힌다. 세째 줄("ssh 로 넘기면")은
    산문 명사라 아무것도 안 뽑는다."""
    res = preflight.extract_resources(ORIGINAL_579)
    ssh = [r for r in res if r["kind"] == "ssh"]
    assert len(ssh) == 1
    assert ssh[0]["host"] == "esq-laptop"
    assert ssh[0]["host"].isascii()
    assert ssh[0]["label"] == "ssh esq-laptop (22)"


def test_original_579_body_paths_probe_ok_when_parents_exist(tmp_path, monkeypatch):
    """본문의 세 경로는 전부 "아직 없지만 부모(작업 중인 자리)는 있다" 실사용
    형태다 — 부모를 만들어 두면 전부 통과해야 한다(옛 판은 전부 "경로 없음"
    으로 막았다, 실측 42회 중 12회가 이 갈래)."""
    monkeypatch.setenv("HOME", str(tmp_path))
    (tmp_path / ".jdks" / "jdk-17.0.20+8" / "bin").mkdir(parents=True)
    (tmp_path / ".claude" / "projects" /
     "-home-user-git-EdgeSquare").mkdir(parents=True)
    (tmp_path / ".watchdog").mkdir()

    res = preflight.extract_resources(ORIGINAL_579)
    paths = [r for r in res if r["kind"] == "path"]
    assert len(paths) == 3

    results = preflight.probe(paths)
    assert all(r["ok"] for r in results), results


# ── console: `/favicon.ico` 200 (이슈 #579 태스크 3) ─────────────────────
# 브라우저가 페이지마다 자동으로 두드리는 요청이 지금은 404(text/html)라
# 콘솔 접근 로그가 그 잡음으로 덮인다.

def test_favicon_returns_200_svg():
    from helpers import LiveConsole
    with LiveConsole() as c:
        code, body = c.get("/favicon.ico")
    assert (code, "<svg" in body) == (200, True)
