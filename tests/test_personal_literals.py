"""개인 리터럴 그물(이슈 #1050, 3단계 판 A — 판 E 가 0 으로 닫는다).

대상은 발행 트리다 — 관제소 디렉터리에서 발행 제외 자리(`pubgate.PUBLISH_EXCLUDE` — 기록, 라이브 캡처
문서, 라이브 하네스)와 산출물·캐시를 뺀 전부(tests, docs 포함). 프로젝트 플러그인은 제 레포로 발행되므로
여기서 같이 잰다. 형제 개인 디렉터리는 트리 밖이라 안 본다. 규칙의 정본은 `pubgate.RULES` 다(4단계 판 B —
공개 게이트와 같은 글자).

- 일반 셋: 절대 홈 경로, 사설 IP(10/8, 172.16/12, 192.168/16 — 점 자리의 정규식 이스케이프도 잡는다.
  문서용 대역 192.0.2.0/24 와 루프백은 허용), 예시 도메인이 아닌 메일(`git@<호스트>` ssh URL 은 뺀다).
  예시 도메인은 `example.com/org/net` 과 RFC 2606·6761 의 예약 TLD(`.test`, `.example`, `.invalid`, `.localhost`)다.
- 위치 둘: 자기 위치(저장소 안 관제소 경로)와 배포 위치(홈 아래 배포 사본) — 판 C, D 가 0 으로 만든다.
- 로컬 신원: 테스트를 돌리는 머신의 홈, 사용자 이름, 호스트명, git 메일을 **그때 읽어** 대조한다.
  값은 레포에 적지 않는다. 비었거나 3글자 미만이면 뺀다. 값들을 긴 것부터 이은 정규식 하나라 한
  위치를 한 번만 센다(사용자 이름이 홈 경로 안에 있어도 머신마다 횟수가 같다). 앞뒤가 글자가 아닐 때만
  맞는다(단어 경계). **작업 체크아웃에서만 돈다**(`helpers.in_work_checkout`) — CI 러너·팀원 사본의
  사용자 이름은 흔한 낱말이라(4단계 판 B 재측정 6) 일반 규칙만 잰다.

팀 공용 값(결정 1049.4)은 플러그인이 `plugin.py` 에 `TEAM_LITERALS = frozenset({...})` 로 선언하면 그
플러그인 디렉터리 안에서만 받는다(그 글자가 덮는 자리의 일치는 안 센다).

동결(결정 1049.3)은 판 A 가 세워 판마다 줄였고 판 E(이슈 #1054)가 0 으로 닫았다 — 이제 일치가 하나라도
있으면 빨강이다. 걸린 자리를 모아 보는 명령: `python3 tests/test_personal_literals.py --dump`. 이 파일도 발행 트리라
규칙에 걸리는 글자를 그대로 적지 않는다(패턴과 테스트 값은 조각을 이어 짓는다).
"""
import collections
import os
import socket
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)          # `--dump` 스크립트로 돌 때도 관제소 모듈(`pubgate`)을 싣는다
import pubgate  # noqa: E402
from pubgate import LOCAL, RULES, local_values, team_literals  # noqa: E402,F401 — 다른 테스트가 여기서 싣는다
from helpers import in_work_checkout  # noqa: E402

# 걷기에서 빼는 자리(관제소 디렉터리 기준) — 발행 제외 목록과 diff-report `serve` 의 산출물 자리(이슈 #1052).
# 산출물은 이름이 아니라 자리로 거른다 — 이름으로 거르면 다른 곳에 생긴 같은 이름의 디렉터리까지 빠진다.
NET_EXCLUDE = pubgate.PUBLISH_EXCLUDE + pubgate.ARTIFACT_PATHS


def skip_dir(parent, name):
    """`os.walk` 가 `parent` 아래에서 만난 디렉터리 `name` 을 그물 밖으로 둘지."""
    rel = os.path.relpath(os.path.join(parent, name), ROOT).replace(os.sep, "/") + "/"
    return name in pubgate.SKIP_NAMES or rel in NET_EXCLUDE


def hits(root=ROOT, local=None, team=None):
    """[(상대경로, 규칙, 줄 번호)] — 일치 하나에 한 줄. `local` 이 None 이면 작업 체크아웃에서만 이 머신의
    신원 값을 읽는다."""
    if local is None:
        local = local_values(root) if in_work_checkout() else []
    team = team_literals(root) if team is None else team
    return [(h.path, h.rule, h.line)
            for h in pubgate.literal_hits(root, local=local, team=team, exclude=NET_EXCLUDE)]


def scan(root=ROOT, local=None, team=None):
    """{(상대경로, 규칙): 횟수}."""
    return collections.Counter((rel, name) for rel, name, _line in hits(root, local, team))


def dump(counter):
    rows = sorted(counter.items())
    lines = ["FROZEN_LITERALS = {"]
    lines += [f"    ({rel!r}, {rule!r}): {n}," for (rel, rule), n in rows]
    lines.append("}")
    lines.append(f"FROZEN_CEILING = {sum(counter.values())}")
    return "\n".join(lines)


# ── 동결(판 E 가 0 으로 닫았다 — 다시 늘리지 않는다) ──────────────────────────────
# >>> frozen
FROZEN_LITERALS = {}
FROZEN_CEILING = 0
# <<< frozen


# ── 테스트 ─────────────────────────────────────────────────────────────────

def test_publish_tree_has_no_personal_literal():
    now = hits()
    if now:
        msg = "\n".join(f"{rel}:{line} [{name}]" for rel, name, line in now[:60])
        raise AssertionError(f"발행 트리에 개인 리터럴이 {len(now)}개 있다(값을 site.toml 이나 플러그인 설정으로"
                             " 옮기고, 테스트 값은 192.0.2.0/24·tmp_path·example.com 으로):\n" + msg)


def test_frozen_literals_only_shrink():
    """동결은 판 E 에서 0 으로 닫혔다. 목록을 되살려 새 리터럴을 받아 주는 길을 막는다."""
    assert FROZEN_LITERALS == {} and FROZEN_CEILING == 0


def test_team_literals_stay_in_their_plugin(tmp_path):
    ip = ".".join(("10", "20", "30", "40"))
    root = tmp_path / "wd"
    for name in ("teamy", "other"):
        (root / "plugins" / name).mkdir(parents=True)
    (root / "plugins" / "teamy" / "plugin.py").write_text(
        f"TEAM_LITERALS = frozenset({{{ip!r}}})\n\ndef register(reg):\n    pass\n", encoding="utf-8")
    (root / "plugins" / "teamy" / "svc.py").write_text(f'URL = "http://{ip}:8096/"\n', encoding="utf-8")
    (root / "plugins" / "other" / "plugin.py").write_text(f'HOST = "{ip}"\n', encoding="utf-8")
    (root / "core.py").write_text(f'HOST = "{ip}"\n', encoding="utf-8")
    team = team_literals(str(root))
    assert team == {str(root / "plugins" / "teamy"): frozenset({ip})}
    got = scan(str(root), local=[], team=team)
    assert got == {(os.path.join("plugins", "other", "plugin.py"), "priv_ip"): 1,
                   ("core.py", "priv_ip"): 1}


def test_email_rule_allows_reserved_domains():
    rx = RULES["email"]
    for ok in ("a@example.com", "t@x.test", "live@example.invalid", "u@host.localhost",
               "b@corp.example", "git@github.com"):
        assert not rx.search(ok), ok
    for bad in ("kim@" + "x.co", "u@" + "corp.test.io", "a@" + "corp" + ".io"):
        assert rx.search(bad), bad


def test_priv_ip_rule_sees_escaped_dots():
    """주소를 정규식으로 적은 자리(`10\\.x`, 따옴표 문자열 안의 `10\\\\.x`)도 잡는다 — 문서용 대역과
    루프백은 이스케이프해도 허용이다."""
    rx = RULES["priv_ip"]
    bs = "\\"
    a, b, c = "10", "20", "30"
    for bad in (".".join((a, b, c, "40")), (bs + ".").join((a, b, c, "40")),
                (bs * 2 + ".").join((a, b, c, "40")), "/" + (bs + ".").join((a, b, c, "4")) + "|:1/",
                (bs + ".").join(("192", "168", "1", "2")), (bs + ".").join(("172", "16", "0", "1"))):
        assert rx.search(bad), bad
    for ok in ((bs + ".").join(("192", "0", "2", "8")), (bs + ".").join(("127", "0", "0", "1")),
               ".".join(("192", "0", "2", "8")), "1" + bs + "." + (bs + ".").join((a, b, c, "40"))):
        assert not rx.search(ok), ok


def test_local_identity_rule_skips_short_values(tmp_path, monkeypatch):
    name = "zq" + "user"
    home = "/" + "/".join(("srv", "people", name))
    monkeypatch.setenv("HOME", home)
    monkeypatch.setenv("USER", "zq")                  # 2글자 — 뺀다
    monkeypatch.setattr(socket, "gethostname", lambda: "")
    monkeypatch.setattr(pubgate, "_git_email", lambda root: name + "@corp.invalid")
    vals = local_values(str(tmp_path))
    assert vals == [home, name + "@corp.invalid"]
    monkeypatch.setenv("USER", name)
    vals = local_values(str(tmp_path))
    assert vals == [home, name, name + "@corp.invalid"]
    root = tmp_path / "wd"
    root.mkdir()
    # 홈 경로 안의 사용자 이름, 메일 안의 사용자 이름은 한 번만 센다 — 위치 셋, 셋 다 한 번씩.
    (root / "a.txt").write_text(f"{home}/x\n{name}\n{name}@corp.invalid\n", encoding="utf-8")
    got = scan(str(root), local=vals, team={})
    assert got[("a.txt", LOCAL)] == 3
    assert scan(str(root), local=[], team={}).get(("a.txt", LOCAL), 0) == 0


if __name__ == "__main__":
    if sys.argv[1:] == ["--dump"]:
        print(dump(scan()))
        sys.exit(0)
    print("사용법: python3 tests/test_personal_literals.py --dump", file=sys.stderr)
    sys.exit(2)
