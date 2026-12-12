"""「/」 목록의 받는 세션 스킬·명령(`slashcmds`, 이슈 #20099) — 출처·이름·설명 한 줄·빼기·같은 이름·캐시·깨진 파일.

설정 자리·홈·프로젝트는 모두 `tmp_path` 의 가짜 나무다 — 실제 `~/.claude` 를 읽지 않는다."""
import json
import os

import pytest

import slashcmds


@pytest.fixture(autouse=True)
def _fresh():
    slashcmds.invalidate()
    yield
    slashcmds.invalidate()


def _w(path, text):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        f.write(text)


def _skill(root, name, desc="설명", extra=""):
    _w(os.path.join(root, name, "SKILL.md"), f"---\nname: {name}\ndescription: {desc}\n{extra}---\n\n본문\n")


@pytest.fixture
def tree(tmp_path):
    """가짜 홈 — cfg(`<home>/.claude`), 사용자 스킬·명령, 플러그인 하나(켠 것)·꺼진 것 하나, 프로젝트 `<home>/git/p/sub`."""
    home = str(tmp_path / "home")
    cfg = os.path.join(home, ".claude")
    _skill(os.path.join(cfg, "skills"), "grilling", "Grill the user. Use when asked.")
    os.makedirs(os.path.join(cfg, "skills", "nofile"))                     # SKILL.md 없는 폴더는 건너뛴다
    _w(os.path.join(cfg, "commands", "sync.md"), "# claude-home 동기화\n\n본문\n")
    _w(os.path.join(cfg, "commands", "team", "deploy.md"), "---\ndescription: 배포한다\n---\n본문\n")
    plug = str(tmp_path / "plugins" / "hk")
    _skill(os.path.join(plug, "skills"), "writing-rules", "규칙 쓰기")
    _w(os.path.join(plug, "commands", "list.md"), "---\ndescription: 규칙 목록\n---\n")
    _w(os.path.join(plug, "commands", "deep", "no.md"), "---\ndescription: 깊은 것은 안 든다\n---\n")
    offp = str(tmp_path / "plugins" / "off")
    _skill(os.path.join(offp, "skills"), "hidden", "꺼진 플러그인")
    _w(os.path.join(cfg, "settings.json"), json.dumps({"enabledPlugins": {"hookify@mk": True, "off@mk": False}}))
    _w(os.path.join(cfg, "plugins", "installed_plugins.json"), json.dumps(
        {"version": 2, "plugins": {"hookify@mk": [{"installPath": plug}], "off@mk": [{"installPath": offp}]}}))
    proj = os.path.join(home, "git", "p")
    _skill(os.path.join(proj, ".claude", "skills"), "proj-skill", "프로젝트 스킬")
    _w(os.path.join(proj, "sub", ".claude", "commands", "here.md"), "---\ndescription: 아래 층 명령\n---\n")
    return {"home": home, "cfg": cfg, "cwd": os.path.join(proj, "sub"), "plug": plug}


def _bump(d):
    """폴더 mtime 을 앞으로 민다 — 파일 시스템 시각 눈금(수 ms) 안에 두 번 바뀌어도 시험이 서명 변화를 확실히 본다."""
    st = os.stat(d)
    os.utime(d, ns=(st.st_atime_ns, st.st_mtime_ns + 10**9))


def _cmds(tree, cwd="__cwd__", **kw):
    cwd = tree["cwd"] if cwd == "__cwd__" else cwd
    return [x["cmd"] for x in slashcmds.listing(cwd, cfg=tree["cfg"], home=tree["home"], **kw)]


def test_sources_names_and_order(tree):
    assert _cmds(tree) == ["grilling", "sync", "team:deploy",          # 사용자(가나다)
                           "here", "proj-skill",                        # 프로젝트(가나다)
                           "hookify:list", "hookify:writing-rules"]     # 플러그인(가나다), 꺼진 플러그인·깊은 명령 없음
    items = slashcmds.listing(tree["cwd"], cfg=tree["cfg"], home=tree["home"])
    assert all(x["text"] == "/" + x["cmd"] + " " for x in items)


def test_no_cwd_gives_user_and_plugins_only(tree):
    assert _cmds(tree, cwd=None) == ["grilling", "sync", "team:deploy", "hookify:list", "hookify:writing-rules"]
    assert _cmds(tree, cwd="relative/path") == _cmds(tree, cwd=None)


def test_descriptions(tree):
    by = {x["cmd"]: x["desc"] for x in slashcmds.listing(tree["cwd"], cfg=tree["cfg"], home=tree["home"])}
    assert by["grilling"] == "Grill the user."                     # 첫 문장
    assert by["sync"] == "claude-home 동기화"                       # 머리글 없는 명령 — 첫 줄의 「#」 를 벗긴다
    assert by["team:deploy"] == "배포한다"


def test_yaml_block_and_quoted_descriptions():
    meta, body = slashcmds.front("---\nname: a\ndescription: |\n  첫 줄 설명\n  둘째 줄\nother: 'it''s'\n---\n본문\n")
    assert meta["description"] == "첫 줄 설명\n둘째 줄" and meta["other"] == "it's" and body == ["본문"]
    meta, _ = slashcmds.front("---\ndescription: >-\n  접힌\n  설명이다.  뒤 문장\n---\n")
    assert meta["description"] == "접힌 설명이다.  뒤 문장"
    assert slashcmds.one_line(meta["description"]) == "접힌 설명이다."
    meta, _ = slashcmds.front('---\ndescription: "따옴표: 안"\n---\n')
    assert meta["description"] == "따옴표: 안"
    meta, _ = slashcmds.front("---\ndescription:\n  다음 줄에\n  이어진다\n---\n")
    assert meta["description"] == "다음 줄에 이어진다"
    assert slashcmds.front("머리글 없음\n") == ({}, ["머리글 없음"])
    assert slashcmds.front("---\nname: 안 닫힘\n") == ({}, ["---", "name: 안 닫힘"])
    long = "가" * 200
    assert slashcmds.one_line(long) == "가" * 119 + "…" and len(slashcmds.one_line(long)) == slashcmds.DESC_MAX
    assert slashcmds.one_line("  a   b\n c ") == "a b"


def test_exclusions(tree):
    sk = os.path.join(tree["cfg"], "skills")
    _skill(sk, "manual", extra="disable-model-invocation: true\n")
    _skill(sk, "hidden-user", extra="user-invocable: false\n")
    _skill(sk, "turned-off")
    _skill(sk, "user-only")
    _skill(sk, "kept", extra="disable-model-invocation: false\n")
    _w(os.path.join(tree["cfg"], "settings.json"), json.dumps({
        "enabledPlugins": {"hookify@mk": True},
        "skillOverrides": {"turned-off": "off", "user-only": "user-invocable-only", "hookify:list": "off", "kept": "on"}}))
    got = _cmds(tree, cwd=None)
    assert "kept" in got
    assert not {"manual", "hidden-user", "turned-off", "user-only", "hookify:list"} & set(got)


def test_dedupe_first_wins(tree):
    _skill(os.path.join(tree["cwd"], ".claude", "skills"), "grilling", "프로젝트 쪽")
    items = slashcmds.listing(tree["cwd"], cfg=tree["cfg"], home=tree["home"])
    assert [x["cmd"] for x in items].count("grilling") == 1
    assert next(x for x in items if x["cmd"] == "grilling")["desc"] == "Grill the user."


def test_broken_files_are_skipped(tree):
    sk = os.path.join(tree["cfg"], "skills")
    os.makedirs(os.path.join(sk, "dir-as-file", "SKILL.md"))                 # 파일 자리에 폴더 — 못 읽는다
    with open(os.path.join(tree["cfg"], "commands", "bin.md"), "wb") as f:
        f.write(b"\xff\xfe\x00garbage")
    _w(os.path.join(tree["cfg"], "plugins", "installed_plugins.json"), "{깨진 json")
    got = _cmds(tree, cwd=None)
    assert "dir-as-file" not in got and "bin" in got and not [c for c in got if c.startswith("hookify:")]
    _w(os.path.join(tree["cfg"], "settings.json"), "[]")
    slashcmds.invalidate()
    assert _cmds(tree, cwd=None)[:2] == ["bin", "grilling"]


def test_cache_does_not_touch_disk_within_recheck(tree, monkeypatch):
    first = _cmds(tree, now=100.0)

    def boom(*_a, **_k):
        raise AssertionError("디스크를 봤다")
    import builtins
    with monkeypatch.context() as m:        # 시험 뒤(정리 단계)는 디스크를 써야 하니 이 안에서만 막는다
        m.setattr(os, "stat", boom)
        m.setattr(os, "scandir", boom)
        m.setattr(builtins, "open", boom)
        got = _cmds(tree, now=100.0 + slashcmds.RECHECK_S - 0.5)
    assert got == first


def test_recheck_rebuilds_only_when_signature_changes(tree, monkeypatch):
    first = _cmds(tree, now=100.0)
    scans = []
    real = slashcmds._scan
    monkeypatch.setattr(slashcmds, "_scan", lambda *a: scans.append(a) or real(*a))
    assert _cmds(tree, now=100.0 + slashcmds.RECHECK_S + 1) == first and scans == []     # 서명 같음 — 다시 안 훑는다
    _skill(os.path.join(tree["cfg"], "skills"), "brand-new", "새 스킬")
    _bump(os.path.join(tree["cfg"], "skills"))
    assert "brand-new" not in _cmds(tree, now=100.0 + slashcmds.RECHECK_S + 2)          # 확인 30초 안 — 아직 옛 목록
    assert "brand-new" in _cmds(tree, now=100.0 + 2 * slashcmds.RECHECK_S + 5) and len(scans) == 1
    # 없던 뿌리가 생겨도 잡는다(없음 표시) — 프로젝트 cwd 층에 `.claude/skills` 가 새로 선다
    _skill(os.path.join(tree["cwd"], ".claude", "skills"), "late", "늦게 선 스킬")
    assert "late" in _cmds(tree, now=100.0 + 4 * slashcmds.RECHECK_S) and len(scans) == 2


def test_items_are_copies(tree):
    a = slashcmds.listing(None, cfg=tree["cfg"], home=tree["home"], now=1.0)
    a[0]["cmd"] = "망가뜨림"
    assert slashcmds.listing(None, cfg=tree["cfg"], home=tree["home"], now=2.0)[0]["cmd"] == "grilling"


def test_console_routes_talk_slash_path():
    """`GET /issues/<id>/talk/slash` 가 이슈 경로 해석의 4조각 예외를 지난다 — 빠지면 라우트 갈래가 있어도 404 다(사본 실측)."""
    import console
    assert console.parse_issue_path("/issues/20099/talk/slash") == (20099, "talk/slash")


def test_project_settings_lie_over_user_settings_key_by_key(tree):
    """설정은 사용자 < 프로젝트 settings.json < settings.local.json, 바깥 층 < 안쪽 층 — 키마다 덮는다(합집합이 아니다)."""
    proj = os.path.dirname(tree["cwd"])
    _w(os.path.join(tree["cfg"], "settings.json"), json.dumps(
        {"enabledPlugins": {"hookify@mk": True, "off@mk": False}, "skillOverrides": {"grilling": "off", "sync": "off"}}))
    _w(os.path.join(proj, ".claude", "settings.json"), json.dumps(
        {"enabledPlugins": {"off@mk": True}, "skillOverrides": {"grilling": "on", "proj-skill": "off", "here": "off"}}))
    _w(os.path.join(proj, ".claude", "settings.local.json"), json.dumps({"enabledPlugins": {"hookify@mk": False}}))
    _w(os.path.join(tree["cwd"], ".claude", "settings.local.json"), json.dumps({"skillOverrides": {"here": "on"}}))
    assert _cmds(tree) == ["grilling", "team:deploy", "here", "off:hidden"]
    assert _cmds(tree, cwd=None) == ["team:deploy", "hookify:list", "hookify:writing-rules"]      # 프로젝트 밖은 사용자 설정 그대로


def test_changed_project_settings_are_seen_after_recheck(tree):
    assert "proj-skill" in _cmds(tree, now=0)
    _w(os.path.join(os.path.dirname(tree["cwd"]), ".claude", "settings.local.json"),
       json.dumps({"skillOverrides": {"proj-skill": "off"}}))
    assert "proj-skill" not in _cmds(tree, now=slashcmds.RECHECK_S + 1)


def test_plugin_row_of_another_project_is_not_used(tree, tmp_path):
    other, mine = str(tmp_path / "plugins" / "other"), str(tmp_path / "plugins" / "mine")
    _skill(os.path.join(other, "skills"), "from-other")
    _skill(os.path.join(mine, "skills"), "from-mine")
    rows = [{"scope": "project", "projectPath": "/elsewhere", "installPath": other},
            {"scope": "user", "installPath": tree["plug"]},
            {"scope": "project", "projectPath": os.path.dirname(tree["cwd"]), "installPath": mine}]
    p = os.path.join(tree["cfg"], "plugins", "installed_plugins.json")
    _w(p, json.dumps({"plugins": {"hookify@mk": rows}}))
    assert [c for c in _cmds(tree) if c.startswith("hookify:")] == ["hookify:from-mine"]
    assert [c for c in _cmds(tree, cwd=None) if c.startswith("hookify:")] == ["hookify:list", "hookify:writing-rules"]
    _w(p, json.dumps({"plugins": {"hookify@mk": rows[:1]}}))
    slashcmds.invalidate()
    assert not [c for c in _cmds(tree) if c.startswith("hookify:")]


def test_comments_quotes_tilde_big_settings_and_cache_cap(tree):
    sk = os.path.join(tree["cfg"], "skills")
    _skill(sk, "manual", extra="disable-model-invocation: true  # 손으로만\n")
    _w(os.path.join(tree["cfg"], "settings.json"), json.dumps(
        {"pad": "x" * 100_000, "enabledPlugins": {"hookify@mk": True}}))                  # 65,536자를 넘는 설정도 통째로 읽는다
    got = _cmds(tree)
    assert "manual" not in got and "hookify:list" in got
    assert slashcmds.front('---\ndescription: "첫 줄\n  둘째 줄"\n---\n')[0]["description"] == "첫 줄 둘째 줄"
    assert _cmds(tree, cwd="~/git/p/sub") == got
    for i in range(slashcmds._CACHE_MAX + 5):
        _cmds(tree, cwd=f"/none/{i}", now=i)
    assert len(slashcmds._cache) == slashcmds._CACHE_MAX


def test_items_carry_source_and_path(tree):
    by = {x["cmd"]: x for x in slashcmds.listing(tree["cwd"], cfg=tree["cfg"], home=tree["home"])}
    assert by["grilling"]["src"] == "user"
    assert by["grilling"]["path"] == os.path.join(tree["cfg"], "skills", "grilling", "SKILL.md")
    assert by["team:deploy"]["path"] == os.path.join(tree["cfg"], "commands", "team", "deploy.md")
    assert by["proj-skill"]["src"] == "project" and by["here"]["src"] == "project"
    assert by["hookify:writing-rules"]["src"] == "plugin"
    assert by["hookify:writing-rules"]["path"] == os.path.join(tree["plug"], "skills", "writing-rules", "SKILL.md")


def test_plugin_roots_are_enabled_install_paths(tree):
    assert slashcmds.plugin_roots(tree["cwd"], cfg=tree["cfg"], home=tree["home"]) == [("hookify", tree["plug"])]
    assert slashcmds.plugin_roots(None, cfg=tree["cfg"], home=tree["home"]) == [("hookify", tree["plug"])]
