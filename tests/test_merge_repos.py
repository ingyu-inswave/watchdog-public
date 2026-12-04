"""머지 큐 저장소 레지스트리(이슈 #170) — `config.MERGE_REPOS` · `merge_repo()`.

이 판 이전엔 워커가 EdgeSquare 하나만 알아서 claude-home 브랜치 등록이 **항상**
"브랜치가 없다"로 내려갔다(큐 37 `i167-console-rail`, 2026-08-25). 그래서 사람이
손으로 머지했고 — 그 우회가 곧 워크트리 백업 누락이다.

그물의 축: ① 모르는 키가 기본값으로 눕지 않는가(fail-closed) ② 레지스트리 항목이
소비처가 읽는 키를 빠짐없이 들고 있는가 ③ 받은 spec 을 만져도 다음 호출에 안 새는가.
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import pytest

import config

# spec 소비처가 실제로 읽는 키 — 하나라도 빠지면 워커는 KeyError 로 죽거나(gate)
# 조용히 엉뚱한 기본값으로 돈다(slots). 새 저장소를 등재할 때 여기 걸린다.
REQUIRED = ("label", "path", "base", "gate", "gate_cwd", "gate_marks", "slots")


@pytest.mark.parametrize("key", ["nope", "EDGE", "edge ", "", None, "develop"])
def test_merge_repo_unknown_key_is_none(key):
    """모르는 키에 기본값을 주면 오타 하나가 claude-home 브랜치를 EdgeSquare
    `develop` 로 민다 — 큐에서 되돌릴 수 없는 쪽이 정확히 그 방향이다.
    대소문자·공백이 다른 키도 '모르는 키'다(관대하게 받아주면 DB 에 두 표기가
    쌓여 저장소별 정지가 갈린다)."""
    assert config.merge_repo(key) is None


def test_merge_repo_returns_known_specs():
    """양 상태 매트릭스 — 거절만 보면 '항상 None' 회귀(큐가 통째로 멈춤)를
    못 잡는다."""
    for key in config.MERGE_REPOS:
        spec = config.merge_repo(key)
        assert spec is not None, key
        assert spec == config.MERGE_REPOS[key]


def test_default_repo_is_registered():
    """기본값이 목록 밖이면 무인자 등록 경로가 전부 fail-closed 로 떨어진다."""
    assert config.MERGE_REPO_DEFAULT in config.MERGE_REPOS


def test_registry_entries_have_required_keys():
    for key, spec in config.MERGE_REPOS.items():
        missing = [k for k in REQUIRED if k not in spec]
        assert not missing, f"{key} 에 {missing} 가 없다"
        assert spec["path"] and os.path.isabs(spec["path"]), \
            f"{key}: path 는 절대경로여야 한다(워커가 cwd 없이 `git -C` 로 간다)"
        assert spec["base"], f"{key}: base 가 비었다"
        assert spec["gate"] and all(isinstance(a, str) for a in spec["gate"]), \
            f"{key}: gate 는 argv 리스트다(subprocess.run 이 그대로 받는다)"
        assert isinstance(spec["gate_marks"], tuple), \
            (f"{key}: gate_marks 는 튜플이다 — 문자열로 두면 파이썬이 글자 하나씩"
             " 순회해 아무 출력이나 초록으로 만든다")
        assert isinstance(spec["slots"], bool), f"{key}: slots 는 bool 이다"


def test_registry_paths_are_distinct():
    """두 키가 같은 경로를 가리키면 저장소별 정지·중복 검사가 무의미해진다."""
    paths = [s["path"] for s in config.MERGE_REPOS.values()]
    assert len(set(paths)) == len(paths)


def test_merge_repo_returns_a_copy():
    """워커는 한 프로세스에서 여러 행을 연달아 처리한다 — 받은 spec 을 한 번
    손대면 그 뒤 모든 행이 오염된 채 돈다. 중첩 리스트(`gate`)까지 갈라지는지
    본다(얕은 사본이면 여기서 샌다)."""
    spec = config.merge_repo("edge")
    spec["base"] = "master"
    spec["gate"].append("--tests=*")
    again = config.merge_repo("edge")
    assert again["base"] == "develop"
    assert again["gate"] == ["bin/esq-test"]
    assert config.MERGE_REPOS["edge"]["base"] == "develop"
    assert config.MERGE_REPOS["edge"]["gate"] == ["bin/esq-test"]


# ── 기본 저장소(이슈 #1050 → P2 #1155 Task 11: 머지 행은 등록 표만) ─────────────────────────────

def test_merge_default_falls_back_to_first_registered(tmp_path):
    """`merge.default_repo` 가 없으면 켜진 등록 행의 첫 키(이름 순이 아니라 등록 순), 등록이 0 이면 빈 값
    (fail-closed). 행은 이 테스트의 임시 DB 에 등록한 둘이고, 별도 프로세스가 그 DB 를 읽는다."""
    import json
    import subprocess
    import tracker
    from test_config_repos import _register
    wd = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    for sub, key in (("z", "zrow"), ("a", "arow")):
        (tmp_path / sub).mkdir()
        _register(tmp_path / sub, key=key)
    code = ("import json, config\n"
            "print(json.dumps([config.MERGE_REPO_DEFAULT, list(config.MERGE_REPOS),"
            " config.merge_repo(config.MERGE_REPO_DEFAULT) is None]))\n")

    def run(site_text, **extra):
        site = tmp_path / "site.toml"
        if site_text is None:
            site.unlink(missing_ok=True)
        else:
            site.write_text(site_text, encoding="utf-8")
        env = {k: v for k, v in os.environ.items() if not k.startswith(("WATCHDOG_", "PYTEST_"))}
        env.update(HOME=str(tmp_path), WATCHDOG_SITE=str(site), WATCHDOG_PLUGINS="",
                   WATCHDOG_TRACKER_DB=str(tracker.DB_PATH))
        env.update(extra)
        p = subprocess.run([sys.executable, "-c", code], cwd=wd, env=env,
                           capture_output=True, text=True, timeout=120)
        assert p.returncode == 0, p.stderr[-3000:]
        return json.loads(p.stdout.strip().splitlines()[-1])

    default, keys, none = run(None)
    assert keys == ["zrow", "arow"]                 # 등록 순
    assert default == keys[0] == "zrow" and none is False
    default, _keys, _none = run('[merge]\ndefault_repo = "arow"\n')
    assert default == "arow"
    default, keys, none = run(None, WATCHDOG_TRACKER_DB=str(tmp_path / "없음.db"))
    assert keys == [] and default == "" and none is True
