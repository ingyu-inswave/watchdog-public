"""규칙 화면 그리기(이슈 #20293 판 1) — 손으로 지은 결과 사전(`rules.measure` 의 꼴, constraints.md 「자료 꼴」)으로 잰다.

재기는 `tests/test_rules.py` 가 본다. 여기서는 그 결과를 어떤 글과 행 꼴로 옮기는지만 본다."""
import re

import codeopen
import rules
import rules_page
import ui


def _row(**o):
    r = {"path": "~/git/aa/CLAUDE.md", "real": None, "name": "CLAUDE.md", "kind": "repo", "chars": 11755, "unit": "cp",
         "limit": 12000, "pct": 98, "st": "look", "lines": None, "changed": "2026-12-11T10:22", "dirty": False,
         "owner": "aa", "owner_name": "에이", "code": "/code/aa/main/blob/CLAUDE.md", "tag": None, "same": False,
         "broken": [], "lost": [], "error": None, "src": None}
    r.update(o)
    return r


def _part(key="aa", name="에이", layers=(), problems=(), error=None):
    ps = list(problems)
    return {"key": key, "name": name, "layers": list(layers), "problems": ps, "error": error,
            "fix": sum(p["st"] == "fix" for p in ps), "look": sum(p["st"] == "look" for p in ps)}


def _got(repo=None, common=None, repos=None, skills=None, scope="aa"):
    return {"at": "2026-12-11T13:44", "scope": scope, "common": common or _part("", "공통"),
            "repo": repo, "repos": repos, "skills": skills}


def _layer(lid, rows, title="저장소 규칙", when="매 세션", **extra):
    return {"id": lid, "title": title, "when": when, "rows": rows, "note": None, **extra}


LINK = {"id": "link:~/git/aa/docs/d.md:79", "kind": "link", "st": "fix", "title": "규칙의 링크가 없는 파일을 가리킨다",
        "sub": "79행 · c3/minors.md · diff-report/CLAUDE.md", "path": "~/git/aa/docs/d.md", "line": 79, "target": "../x/minors.md"}

SKILLS = _layer("skills", [], title="스킬·에이전트", when="이름·설명은 매 세션, 본문은 부를 때",
                skills={"user": 14, "project": 10, "plugin": {"watchdog": 3, "superpowers": 15, "hookify": 0}},
                agents={"user": 2, "project": 0, "plugin": {"watchdog": 1}})


def _keys(body):
    return re.findall(r'data-key="([^"]*)"', body)


def test_head_counts_are_problem_lines():
    body = rules_page.render_body(_got(repo=_part(problems=[LINK, dict(LINK, id="link:2", line=709)])))
    assert "고칠 것 2 · 살필 것 0 (문제 줄 수)" in body
    assert "12-11 13:44 에 잰 값" in body


def test_problem_row_opens_sheet_and_goes_nowhere_on_tap():
    body = rules_page.render_body(_got(repo=_part(problems=[LINK])))
    row = re.search(r'<div class="rp-row[^"]*"[^>]*data-key="p-link[^"]*"[^>]*>', body).group(0)
    assert "data-rp-full" in row
    assert "data-rp-go" not in body.split('data-key="p-link')[1].split('data-key=')[0]


def test_file_row_tap_goes_to_code():
    layer = {"id": "repo", "title": "저장소 규칙", "when": "매 세션", "rows": [_row()], "note": None}
    body = rules_page.render_body(_got(repo=_part(layers=[layer])))
    assert "data-rp-go" in body and "/code/aa/main/blob/CLAUDE.md" in body
    assert "11,755 / 12,000자" in body and "12-11 바뀜" in body
    assert 'data-title="CLAUDE.md ~/git/aa/CLAUDE.md"' in body


def test_zero_problems_says_all_six_ok():
    body = rules_page.render_body(_got(repo=_part()))
    assert "에이 몫은 잰 여섯 가지가 모두 기준 안이다" in body and "check_circle_outline" in body


def test_repo_error_keeps_common():
    common = _part("", "공통", layers=[{"id": "global", "title": "글로벌", "when": "매 세션", "rows": [_row(kind="global")], "note": None}])
    body = rules_page.render_body(_got(common=common, repo=_part(error={"kind": "nopath", "text": "등록 경로가 없다 — ~/x"})))
    assert "등록 경로가 없다 — ~/x" in body and "저장소 화면에서 경로 보기" in body and "/repos#repo-aa" in body
    assert "글로벌" in body


def test_all_scope_rows_peek_and_error():
    repos = [{"key": "aa", "name": "에이", "fix": 2, "look": 0, "changed": "2026-12-11T10:00", "error": None},
             {"key": "bb", "name": "비비", "fix": 0, "look": 0, "changed": None, "error": {"kind": "git", "text": "git 이 실패했다 — x"}}]
    body = rules_page.render_body(_got(repos=repos, scope=None))
    assert "/rules?repo=aa" in body and "고칠 것 2 · 살필 것 0" in body
    assert "재지 못함 — git 이 실패했다 — x" in body


def test_refreshing_root_refetches_and_has_no_style_first():
    body = rules_page.render_body(_got(repo=_part()), refreshing=True)
    assert body.startswith('<div class="ru"') and "data-refetch=" in body and "다시 재는 중" in body


def test_fix_ui_only_with_owner_and_no_mark_without_issue():
    """판 2 — 주인을 모르는 문제(줄이 없는 끊긴 링크)에는 맡기기 폼이 없고, 「맡김」은 표지가 있을 때만 선다."""
    body = rules_page.render_body(_got(repo=_part(problems=[LINK])))
    seg = body.split('data-key="p-link')[1].split('data-key=')[0]
    assert "data-ru-fix" not in seg and "등록 밖 저장소 — 보기만 한다" in seg
    assert "ru-mark" not in body


# ── 결정 R5 — 위 시험이 닿지 않던 갈래 ──────────────────────────────────

def test_outside_scope_shows_common_and_skills_only():
    common = _part("", "공통", layers=[_layer("global", [_row(kind="global", path="~/.claude/CLAUDE.md", owner="cc",
                                                              owner_name="씨씨")], title="글로벌")])
    body = rules_page.render_body(_got(common=common, skills=SKILLS, scope="-"))
    assert "저장소 밖에서 뜬 세션에는 글로벌과 팀 규칙만 실린다" in body
    assert "문제 · 공통 몫" in body and "스킬·에이전트" in body and "글로벌" in body
    for head in ("저장소 규칙", "프로젝트 메모리", "하위 폴더 규칙", "머지 게이트", "공통 몫 — 모든 저장소에 같다"):
        assert head not in body, head


def test_skills_row_counts_by_source():
    body = rules_page.render_body(_got(common=_part("", "공통"), skills=SKILLS, scope=""))
    assert "스킬 42 · 에이전트 3" in body
    assert "사용자 14 · 저장소 10 · watchdog 3 · superpowers 15" in body
    assert "hookify" not in body                                         # 0 인 출처는 안 적는다
    assert "사용자 2 · watchdog 1" in body


def test_near_group_expands_to_its_file_rows():
    r1, r2 = _row(path="~/git/aa/ui/CLAUDE.md", name="ui/CLAUDE.md", kind="sub"), _row(path="~/git/aa/x/CLAUDE.md",
                                                                                       name="x/CLAUDE.md", kind="sub", pct=91)
    near = {"id": "near:aa", "kind": "near", "st": "look", "title": "상한 90% 이상 2개 파일", "sub": "ui/CLAUDE.md 98% · x/CLAUDE.md 91%",
            "path": None, "ratio": 90, "paths": [r1["path"], r2["path"]]}
    sub = _layer("sub", [r1, r2], title="하위 폴더 규칙", when="그 폴더 파일을 다룰 때")
    body = rules_page.render_body(_got(repo=_part(layers=[sub], problems=[near])))
    grp = body.split('<details class="ru-grp">')[1].split("</details>")[0]
    assert '<summary data-nav-item data-key="near-aa">' in grp and "warning" in grp
    assert "기준 — 상한의 90% 이상(설정 「상한 가까움 경고」). 아직 다 실린다" in grp
    assert 'data-key="n-~/git/aa/ui/CLAUDE.md"' in grp and 'data-key="n-~/git/aa/x/CLAUDE.md"' in grp
    assert 'data-key="f-sub-~/git/aa/ui/CLAUDE.md"' in body                  # 겹 구획의 같은 줄과 열쇠가 겹치지 않는다
    assert "고칠 것 0 · 살필 것 1 (문제 줄 수)" in body                         # 묶음 줄은 한 줄로 센다


def test_orphan_group_lists_folder_and_names():
    orphan = {"id": "orphan:~/.claude/projects/p/memory", "kind": "orphan", "st": "look", "title": "목차에 없는 메모리 2개",
              "sub": "프로젝트 메모리 2 / 9개", "path": None, "dir": "~/.claude/projects/p/memory", "orphans": ["a.md", "<b>.md"], "where": "프로젝트 메모리"}
    body = rules_page.render_body(_got(repo=_part(problems=[orphan])))
    grp = body.split('<details class="ru-grp">')[1].split("</details>")[0]
    assert 'data-key="orphan-~/.claude/projects/p/memory"' in grp
    assert "~/.claude/projects/p/memory" in grp and '<ul class="ru-names">' in grp
    assert "<li>a.md</li>" in grp and "<li>&lt;b&gt;.md</li>" in grp          # 사람 파일 이름은 이스케이프


def test_memidx_shows_lost_lines_as_evidence():
    lost = [{"line": 201, "partial": True, "text": "멈춤 <x>"}, {"line": 202, "partial": False, "text": "끝 줄"}]
    mem = _row(path="~/.claude/projects/p/memory/MEMORY.md", name="MEMORY.md", kind="mem", unit="u16", limit=25000,
               chars=25320, pct=101, st="fix", lines=202, lost=lost, owner="cc", owner_name="씨씨")
    p = {"id": f"memidx:{mem['path']}", "kind": "memidx", "st": "fix", "title": "메모리 목차가 읽기 한도를 넘었다",
         "sub": "202줄 · 25,320 / 25,000자 · 끝 2줄이 안 실린다", "path": mem["path"], "lost": lost}
    body = rules_page.render_body(_got(repo=_part(layers=[_layer("mem", [mem], title="프로젝트 메모리")], problems=[p])))
    prob = body.split(f'data-key="p-{p["id"]}"')[1].split("data-key=")[0]
    assert "201행(일부) · 멈춤 &lt;x&gt;" in prob and "202행 · 끝 줄" in prob
    assert "Claude Code 가 읽기 한도를 세는 방식(UTF-16)으로 센 글자 수" in prob
    assert "--danger" not in prob and 'class="ru-lost"' in prob                # 바탕색은 CSS(`--danger-bg`) 몫
    assert prob.count("201행") == 1                                            # 증거에 한 번 — 파일 칸에 다시 싣지 않는다
    assert "주인 <b>씨씨</b> — 고치면 씨씨 에 커밋한다" in prob


def test_missing_and_drift_panels():
    sub = _layer("sub", [_row(path="~/git/aa/ui/CLAUDE.md", name="ui/CLAUDE.md", st="ok", pct=10)], title="하위 폴더 규칙")
    missing = {"id": "missing", "kind": "missing", "st": "look", "title": "저장소 규칙 파일이 없다", "sub": "하위 폴더 규칙 1개만 있다",
               "path": None}
    team = _row(path="/srv/deploy/claude-plugin/rules/team-rules.md", name="team-rules.md", kind="team", limit=8000, chars=3644,
                pct=46, st="ok", tag="배포본과 다르다", owner="wd", owner_name="관제소")
    drift = {"id": "drift", "kind": "drift", "st": "look", "title": "팀 규칙 배포본이 저장소 원문과 다르다", "sub": "team-rules.md",
             "path": team["path"]}
    common = _part("", "공통", layers=[_layer("team", [team], title="관제소 팀 규칙")], problems=[drift])
    body = rules_page.render_body(_got(common=common, repo=_part(layers=[_layer("repo", []), sub], problems=[missing])))
    mp = body.split('data-key="p-missing"')[1].split("data-key=")[0]
    assert "이 저장소에는 최상위 저장소 규칙이 없다" in mp and "하위 폴더 규칙 1개는 그 폴더 파일을 다룰 때만 실린다" in mp
    assert "data-rp-full" in body.split('data-key="p-missing"')[1][:80]
    dp = body.split('data-key="p-drift"')[1].split("data-key=")[0]
    assert "배포 자리의 팀 규칙이 관제소 저장소 원문과 글자가 다르다" in dp and "배포본과 다르다" in dp
    # 빈 저장소 규칙 겹도 머리 아래 같은 말을 한다(판단 9절 표)
    assert body.count("이 저장소에는 최상위 저장소 규칙이 없다") == 2


def test_stale_value_chip_when_refresh_failed():
    body = rules_page.render_body(_got(repo=_part()), err="TimeoutError: git")
    assert "다시 재지 못했다 — 아래는 12-11 13:44 에 잰 값이다" in body and 'class="stalechip' in body
    assert "TimeoutError: git" in body and "data-refetch" not in body


def test_common_share_is_folded_in_a_repo_view():
    near = {"id": "near:common", "kind": "near", "st": "look", "title": "상한 90% 이상 1개 파일", "sub": "CLAUDE.md 98%",
            "path": None, "paths": ["~/.claude/CLAUDE.md"]}
    g = _row(path="~/.claude/CLAUDE.md", kind="global", owner="cc", owner_name="씨씨")
    common = _part("", "공통", layers=[_layer("global", [g], title="글로벌")], problems=[near])
    body = rules_page.render_body(_got(common=common, repo=_part()))
    fold = body.split('<details class="ru-common">')[1]
    assert fold.startswith('<summary data-nav-item data-key="common">')
    assert "공통 몫 — 모든 저장소에 같다" in fold and "살필 것 1" in fold.split("</summary>")[0]
    assert '<details class="ru-common" open' not in body                       # 저장소 보기에서는 접혀 있다
    assert 'data-key="near-common"' in fold
    assert "에이 몫은 잰 여섯 가지가 모두 기준 안이다" in body                    # 저장소 몫 0 은 공통 몫과 따로 센다
    assert "<b>글로벌</b> · 매 세션 · 모든 저장소 · 1개" in body


def test_common_fold_tail_names_fix_when_any():
    common = _part("", "공통", problems=[dict(LINK, path="~/.claude/x.md", id="link:~/.claude/x.md:3:y"),
                                        {"id": "drift", "kind": "drift", "st": "look", "title": "t", "sub": "s", "path": None}])
    body = rules_page.render_body(_got(common=common, repo=_part()))
    assert "고칠 것 1 · 살필 것 1" in body.split('<details class="ru-common">')[1].split("</summary>")[0]


# ── 결정 R6 — 파일 줄 열쇠, 「글로벌과 같은 파일」 ─────────────────────────

def test_same_file_row_is_shown_with_tag_and_layer_keys_differ():
    g = _row(path="~/.claude/CLAUDE.md", kind="global", owner="cc", owner_name="씨씨")
    same = dict(g, kind="repo", same=True, tag="글로벌과 같은 파일", path="~/git/cc/CLAUDE.md", name="CLAUDE.md")
    common = _part("", "공통", layers=[_layer("global", [g], title="글로벌")])
    body = rules_page.render_body(_got(common=common, repo=_part("cc", "씨씨", layers=[_layer("repo", [same])])))
    assert 'data-key="f-global-~/.claude/CLAUDE.md"' in body and 'data-key="f-repo-~/git/cc/CLAUDE.md"' in body
    assert "글로벌과 같은 파일" in body
    assert "씨씨 몫은 잰 여섯 가지가 모두 기준 안이다" in body                    # 셈은 공통 몫에서만(재기가 뺐다)


def test_duplicate_problem_ids_get_unique_keys():
    twice = dict(LINK, id="link:~/git/aa/docs/d.md:79:../x/minors.md")
    body = rules_page.render_body(_got(repo=_part(problems=[twice, dict(twice)])))
    keys = _keys(body)
    assert len(keys) == len(set(keys))
    assert f"p-{twice['id']}" in keys and f"p-{twice['id']}~2" in keys


def test_sub_layer_folds_rows_within_limits():
    bad = _row(path="~/git/aa/a/CLAUDE.md", name="a/CLAUDE.md", kind="sub")
    ok1 = _row(path="~/git/aa/b/CLAUDE.md", name="b/CLAUDE.md", kind="sub", st="ok", pct=20)
    ok2 = _row(path="~/git/aa/c/CLAUDE.md", name="c/CLAUDE.md", kind="sub", st="ok", pct=30)
    body = rules_page.render_body(_got(repo=_part(layers=[_layer("sub", [bad, ok1, ok2], title="하위 폴더 규칙")])))
    rest = body.split('<details class="ru-rest">')[1].split("</details>")[0]
    assert "나머지 2개 — 기준 안" in rest and "b/CLAUDE.md" in rest and "c/CLAUDE.md" in rest
    assert "a/CLAUDE.md" not in rest and 'data-key="f-sub-~/git/aa/a/CLAUDE.md"' in body


def test_layer_order_and_linked_merged_once():
    lk = _row(path="~/git/aa/docs/d.md", name="docs/d.md", kind="linked", limit=None, pct=None, st="ok")
    common = _part("", "공통", layers=[_layer("global", [_row(kind="global", path="~/.claude/CLAUDE.md")], title="글로벌"),
                                     _layer("team", [], title="관제소 팀 규칙"),
                                     _layer("linked", [lk], title="연결 문서", when="필요할 때")])
    repo = _part(layers=[_layer("repo", [_row()]), _layer("mem", [], title="프로젝트 메모리"),
                         _layer("sub", [], title="하위 폴더 규칙"), _layer("linked", [lk], title="연결 문서", when="필요할 때"),
                         SKILLS, _layer("gate", [_row(path="~/git/aa/.watchdog/repo.toml", name=".watchdog/repo.toml",
                                                      kind="gate", limit=None, pct=None, st="ok")], title="머지 게이트",
                                        when="세션이 아니라 머지 큐가 읽는다")])
    repo["layers"][1]["note"] = "이 저장소에서 뜬 세션이 교훈을 적으면 생긴다"
    body = rules_page.render_body(_got(common=common, repo=repo))
    heads = re.findall(r'<h3 class="ru-lh"><b>([^<]*)</b>', body)
    assert heads == ["글로벌", "저장소 규칙", "프로젝트 메모리", "연결 문서", "스킬·에이전트", "머지 게이트"]
    assert body.count('data-key="f-linked-~/git/aa/docs/d.md"') == 1            # 경로로 한 번만
    assert "이 저장소에서 뜬 세션이 교훈을 적으면 생긴다" in body
    assert "11,755자" in body                                                  # 상한 없는 줄은 「n자」


def test_file_tail_owner_only_when_other_repo_and_dirty():
    other = _row(path="~/.claude/x/CLAUDE.md", owner="cc", owner_name="씨씨", dirty=True)
    body = rules_page.render_body(_got(repo=_part(layers=[_layer("repo", [_row(), other])])))
    own = body.split('data-key="f-repo-~/git/aa/CLAUDE.md"')[1].split("data-key=")[0]
    oth = body.split('data-key="f-repo-~/.claude/x/CLAUDE.md"')[1].split("data-key=")[0]
    assert "주인 에이" not in own.split('class="rp-info"')[0]
    assert "주인 씨씨" in oth.split('class="rp-info"')[0] and "12-11 바뀜 · 커밋 안 됨" in oth


def test_row_error_and_unowned_file():
    bad = _row(error="PermissionError", owner=None, owner_name="등록 밖 저장소", code=None)
    body = rules_page.render_body(_got(repo=_part(layers=[_layer("repo", [bad])])))
    assert "읽지 못했다 — PermissionError" in body and "등록 밖 저장소 — 보기만 한다" in body
    assert "data-rp-go" not in body                                            # 보기 링크가 없으면 누름도 시트다


# ── 결정 R10 — code-server 줄은 재기 홈으로 편 실제 폴더 ─────────────────────

def test_code_server_line_uses_rules_home(monkeypatch):
    monkeypatch.setenv("WATCHDOG_RULES_HOME", "/srv/h")
    monkeypatch.setattr(codeopen, "local_base", lambda: "https://cs.example")
    r = _row(path="~/git/aa/CLAUDE.md", real="~/git/real/CLAUDE.md")
    body = rules_page.render_body(_got(repo=_part(layers=[_layer("repo", [r])])))
    assert rules.paths()["home"] == "/srv/h"
    assert "https://cs.example/?folder=%2Fsrv%2Fh%2Fgit%2Freal" in body and "code-server 에서 열기" in body


def test_no_code_server_line_without_base(monkeypatch):
    monkeypatch.setattr(codeopen, "local_base", lambda: "")
    body = rules_page.render_body(_got(repo=_part(layers=[_layer("repo", [_row()])])))
    assert "code-server 에서 열기" not in body


# ── 조각·화면 ───────────────────────────────────────────────────────

def test_fragment_failure_is_an_alert_in_the_same_root(monkeypatch):
    def boom(scope_key, fresh=False):
        raise OSError("디스크")
    monkeypatch.setattr(rules, "cached", boom)
    body = rules_page.render_list_fragment("tok")
    assert body.startswith('<div class="ru" data-ru-list>') and "규칙을 재지 못했다" in body and "OSError: 디스크" in body


def test_fragment_passes_shown_scope_and_fresh(monkeypatch):
    seen = {}

    def fake(scope_key, fresh=False):
        seen.update(scope=scope_key, fresh=fresh)
        return _got(repo=_part()), 3.0, None, True
    monkeypatch.setattr(rules, "cached", fake)
    monkeypatch.setattr(ui, "shown_scope", lambda: "aa")
    body = rules_page.render_list_fragment("tok", fresh=True)
    assert seen == {"scope": "aa", "fresh": True}
    assert 'data-refetch="/rules/list"' in body


def test_page_inlines_css_then_body(monkeypatch):
    monkeypatch.setattr(rules, "cached", lambda scope_key, fresh=False: (_got(repo=_part()), None, None, False))
    html = rules_page.render_page("tok")
    css, bar, root = (html.index(f"<style>{ui.RULES_CSS}</style>"), html.index('<div class="ru-bar">'),
                      html.index('<div class="ru" data-ru-list>'))
    assert css < bar < root                                     # 도구 줄은 뿌리 밖 — 조각을 다시 끼워도 남는다
    tail = html[root:]
    assert tail.index(ui.SWIPE_JS) < tail.index(ui.ROWPANEL_JS) < tail.index(ui.FILTERBOX_JS) < tail.index(ui.RULES_JS)
    assert "에이 몫은 잰 여섯 가지가 모두 기준 안이다" in html and "<title>" in html


def test_css_uses_shell_tokens_only():
    css = ui.RULES_CSS
    body = re.sub(r"/\*.*?\*/", "", css, flags=re.S)
    assert not re.search(r"#[0-9a-fA-F]{3,8}\b", body) and ":root" not in body
    assert "max-width:1179px" in body and ".ru-path" in body and "tabular-nums" in body


# ── 실제 재기 결과로 한 번 — 손으로 지은 사전과 꼴이 어긋나지 않나 ─────────────

from test_rules import LIM, world, _git, _repo  # noqa: E402,F401 — `world` fixture 를 빌린다


def test_renders_real_measure_results_for_every_scope(world):
    import repos
    for key in ("aa", "bb", "cc", None, repos.NO_REPO, ""):
        got = rules.measure(key, lim=LIM)
        body = rules_page.render_body(got)
        assert body.startswith('<div class="ru" data-ru-list>'), key
        keys = _keys(body)
        assert len(keys) == len(set(keys)), (key, sorted(k for k in keys if keys.count(k) > 1))
    aa = rules_page.render_body(rules.measure("aa", lim=LIM))
    assert "규칙의 링크가 없는 파일을 가리킨다" in aa and "<b>머지 게이트</b>" in aa and "<b>연결 문서</b>" in aa
    every = rules_page.render_body(rules.measure(None, lim=LIM))
    assert "/rules?repo=aa" in every and "/rules?repo=bb" in every


# ── 콘솔 배선(작업 7) — 라우트를 지나가며 잰다 ─────────────────────────────

from helpers import LiveConsole  # noqa: E402


def test_route_page_and_fragment(world):
    """쿠키도 `?repo=` 도 없으면 「전체」다 — 가짜 등록(`MERGE_REPOS` setitem)은 DB 등록 표에 없어 잠시 보기 낱말로는 못 고른다."""
    with LiveConsole() as c:
        st, html = c.get("/rules")
        assert st == 200 and 'data-ru-list' in html and "/rules?repo=aa" in html
        assert 'data-pact="refresh"' in html and 'data-pact="filter"' in html and "data-ptr-go" in html
        assert "이 화면은 저장소를 가리지 않는다" not in html          # 줄은 모든 화면에서 걷었다(이슈 #20485 4-1)
        st2, frag = c.get("/rules/list")
        assert st2 == 200 and frag.startswith('<div class="ru"')


def test_rules_is_in_system_menu_after_repos():
    items = [p for p, _l, _i in ui.SUBNAV["/infra"]]
    assert items.index("/repos") < items.index("/rules") < items.index("/settings")   # 사이에 Git 플러그인 칸이 든다
    assert ui.HOTKEY_DEFAULTS["/rules"] == "" and "/rules" in ui.SCOPE_FOLLOW


def test_route_keeps_filter_text_from_the_address(world):
    """친 글은 주소 `q` 에 남는다(web/filterbox.js) — 새로 고침·뒤로 가기에도 칸이 그 글로 서고, 다시 읽기 링크와 당기기 주소가 그 글을 잇는다."""
    with LiveConsole() as c:
        st, html = c.get("/rules?q=foo%20bar")
    assert st == 200
    bar = html[html.index('<div class="ru-bar">'):html.index('<div class="ru" data-ru-list')]
    assert 'data-wd-filter' in bar and 'value="foo bar"' in bar
    assert 'href="/rules?fresh=1&amp;q=foo%20bar" data-keepq data-pact="refresh"' in bar
    assert 'data-ptr-go="/rules?fresh=1&amp;q=foo%20bar"' in html
    assert html.index("data-wd-fzero") > html.index('<div class="ru" data-ru-list')    # 0건 줄은 칸 뒤 뿌리 안(zeroNear 가 찾는다)


def test_refresh_address_is_one_for_link_and_pull(monkeypatch):
    monkeypatch.setattr(rules, "cached", lambda scope_key, fresh=False: (_got(repo=_part()), None, None, False))
    html = rules_page.render_page("tok")
    assert 'href="/rules?fresh=1" data-keepq' in html and 'data-ptr-go="/rules?fresh=1"' in html and 'value=""' in html


def test_lost_line_evidence_drops_list_marker_only():
    lost = [{"line": 145, "partial": True, "text": "- [✅ #2460] a.md — 닫음"}, {"line": 146, "partial": False, "text": "끝 - 줄"}]
    html = rules_page._lost_html(lost)
    assert "145행(일부) · [✅ #2460] a.md — 닫음" in html and "· - [" not in html
    assert "146행 · 끝 - 줄" in html                                           # 줄 머리 표지만 뺀다


def test_broken_link_chip_names_links_even_when_near_limit():
    r = _row(st="look", pct=93, broken=[{"line": 79, "target": "x.md"}])
    assert "끊긴 링크 1" in rules_page._chip(r) and "93%" not in rules_page._chip(r)
    assert "102%" in rules_page._chip(_row(st="fix", pct=102, chars=12345, broken=[{"line": 1, "target": "y.md"}]))


def test_unreadable_rule_problem_says_it_does_not_load():
    r = _row(error="읽지 못했다 — No such file or directory", st="ok", chars=0, pct=None)
    p = {"id": f"unread:{r['path']}", "kind": "missing", "st": "fix", "title": "규칙 파일을 읽지 못한다",
         "sub": "CLAUDE.md · 읽지 못했다", "path": r["path"]}
    body = rules_page.render_body(_got(repo=_part(layers=[_layer("repo", [r])], problems=[p])))
    pp = body.split(f'data-key="p-{p["id"]}"')[1].split("data-key=")[0]
    assert "읽지 못해 세션에 안 실린다" in pp and "최상위 저장소 규칙이 없다" not in pp


def test_filtered_rows_really_hide():
    """거르기(web/filterbox.js)는 줄에 hidden 을 단다 — 줄 꼴의 display 가 그것을 이기면 걸러도 다 보인다(독립 확인 1회차)."""
    import pathlib
    css = (pathlib.Path(rules_page.__file__).parent / "web" / "rules.css").read_text(encoding="utf-8")
    assert ".ru [data-title][hidden]{display:none}" in css


def test_zero_subfolder_line_is_not_drawn():
    missing = {"id": "missing", "kind": "missing", "st": "look", "title": "저장소 규칙 파일이 없다",
               "sub": "규칙 파일이 하나도 없다", "path": None, "fixpath": "~/git/aa/CLAUDE.md"}
    empty = {"id": "repo", "title": "저장소 규칙", "when": "매 세션", "rows": [], "note": None}
    sub = {"id": "sub", "title": "하위 폴더 규칙", "when": "그 폴더 파일을 다룰 때", "rows": [], "note": None}
    body = rules_page.render_body(_got(repo=_part(problems=[missing], layers=[empty, sub])))
    assert "하위 폴더 규칙 0개" not in body and "최상위 저장소 규칙이 없다" in body


def test_group_reads_ratio_and_dir_fields_not_text():
    near = {"id": "near:aa", "kind": "near", "st": "look", "title": "아무 제목", "sub": "", "path": None,
            "fixpath": None, "ratio": 95, "paths": []}
    orphan = {"id": "orphan:x", "kind": "orphan", "st": "look", "title": "목차에 없는 메모리 1개", "sub": "",
              "path": None, "fixpath": "~/m", "dir": "~/m", "where": "프로젝트 메모리", "orphans": ["a.md"]}
    body = rules_page.render_body(_got(repo=_part(problems=[near, orphan])))
    assert "상한의 95% 이상" in body and '<p class="ru-crit">~/m</p>' in body


# ── 판 2 — 맡기기 폼·입구 줄·도구 줄·「맡김」(작업 8) ────────────────────

import rules_fix  # noqa: E402

LINK_P = dict(LINK, fixpath=LINK["path"])                 # 판 1 LINK(~/git/aa/docs/d.md 79행)에 판 2 칸
D_ROW = _row(path=LINK["path"], name="docs/d.md", st="ok", pct=10, chars=100)


def _form_of(body, key):
    seg = body.split(f'data-key="{key}')[1].split('data-key=')[0]
    return seg


def test_problem_row_has_fix_form_with_prefill():
    body = rules_page.render_body(_got(repo=_part(problems=[LINK_P], layers=[_layer("linked", [D_ROW])])), token="tok")
    seg = _form_of(body, "p-link")
    assert "data-rp-primary" in seg and 'action="/rules/fix"' in seg and 'name="kind" value="fix"' in seg
    assert 'name="path" value="~/git/aa/docs/d.md"' in seg and 'name="problem" value="link"' in seg
    assert "행 링크" in seg and "data-ru-go" in seg and "disabled" not in seg.split("data-ru-go")[1].split(">")[0]
    assert "에 이슈 「규칙 고치기:" in seg and "Ctrl+Enter" in seg


def test_empty_prefill_disables_button():
    near_file = _row(path="~/git/aa/web/CLAUDE.md", name="web/CLAUDE.md")
    body = rules_page.render_body(_got(repo=_part(layers=[_layer("repo", [near_file])])), token="tok")
    seg = _form_of(body, "f-repo")
    assert "data-ru-go disabled" in seg and "글을 적으면 켜진다" in seg


def test_outside_owner_file_has_no_form():
    body = rules_page.render_body(_got(repo=_part(layers=[_layer("repo", [_row(owner=None, owner_name="등록 밖 저장소")])])))
    assert "data-ru-fix" not in _form_of(body, "f-repo")


def test_mark_shows_on_matching_problem_only():
    other = dict(LINK_P, id="link:b", fixpath="~/git/aa/other.md")
    marks = {"open": {(LINK["path"], "link"): 41}, "done": {(LINK["path"], "link"): [12]}}
    body = rules_page.render_body(_got(repo=_part(problems=[LINK_P, other], layers=[_layer("linked", [D_ROW])])),
                                  token="tok", marks=marks)
    assert "맡김" in _form_of(body, "p-link:") and "#41 에 맡겨 두었다" in _form_of(body, "p-link:")
    assert "같은 문제를 고친 이슈" in _form_of(body, "p-link:") and "맡김" not in _form_of(body, "p-link:b")


def test_entries_exist_in_every_scope():
    for got in (_got(repo=_part()), _got(repos=[], scope=None), _got(scope="none")):
        body = rules_page.render_body(got, token="tok")
        assert 'data-key="entry-add"' in body and 'data-key="entry-audit"' in body
    outside = rules_page.render_body(_got(scope="none"), token="tok")
    assert 'value="sub"' not in outside and 'value="auto"' in outside and 'value="global"' in outside


def test_bar_and_acts_have_add_and_audit():
    assert [a[0] for a in rules_page.ACTS[:4]] == ["refresh", "filter", "add", "audit"] and len(rules_page.ACTS) == 5
    bar = rules_page._bar()
    assert 'data-pact="add"' in bar and 'data-pact="audit"' in bar and "fact_check" in bar


# 위 brief 시험 밖 갈래 — 짝 열쇠·차례·숨은 줄·설정

def _cc_global():
    g = _row(path="~/.claude/CLAUDE.md", kind="global", name="CLAUDE.md", owner="cc", owner_name="씨씨", st="ok")
    return _part("", "공통", layers=[_layer("global", [g], title="글로벌")])


def test_problem_panel_order_evidence_marks_then_file_fold():
    marks = {"open": {(LINK["path"], "link"): 41}, "done": {(LINK["path"], "link"): [3, 7, 12, 20]}}
    body = rules_page.render_body(_got(repo=_part(problems=[LINK_P], layers=[_layer("linked", [D_ROW])])),
                                  token="tok", marks=marks)
    seg = _form_of(body, "p-link")
    info = seg.split('class="rp-info"')[1]
    assert info.index("행 링크") < info.index("#41 에 맡겨 두었다") < info.index("같은 문제를 고친 이슈") \
        < info.index('<details class="ru-fi"><summary>파일 정보</summary>')
    done = re.sub(r"<[^>]+>", "", info.split("같은 문제를 고친 이슈")[1].split("</p>")[0])
    assert done == " — #20 · #12 · #7"                                       # 최근 셋, 번호마다 이슈 링크
    assert 'href="/issues/41?back=/rules"' in info
    tail = seg.split('class="rp-tail"')[1].split("</div>")[0]
    assert tail.index('<span class="ru-mark">맡김</span>') < tail.index('class="ru-sub"')         # 꼬리 앞(승인 시안)


def test_file_row_mark_and_form_use_row_fixpath_pairing():
    team = _row(path="~/.claude/rules/team.md", src="~/git/wd/team/CLAUDE.md", kind="team", name="team.md", owner="wd",
                owner_name="관제소", st="ok")
    common = _part("", "공통", layers=[_layer("team", [team], title="팀 규칙")])
    marks = {"open": {("~/git/wd/team/CLAUDE.md", ""): 9}, "done": {}}
    body = rules_page.render_body(_got(common=common, repo=_part()), token="tok", marks=marks)
    seg = _form_of(body, "f-team")
    assert 'name="path" value="~/git/wd/team/CLAUDE.md"' in seg and 'name="problem" value=""' in seg
    assert '<span class="ru-mark">맡김</span>' in seg and "#9 에 맡겨 두었다" in seg


def test_near_group_file_rows_send_problem_near_and_pair_with_near():
    r1 = _row(path="~/git/aa/ui/CLAUDE.md", name="ui/CLAUDE.md", kind="sub", pct=95)
    near = {"id": "near:aa", "kind": "near", "st": "look", "title": "상한 90% 이상 1개 파일", "sub": "ui/CLAUDE.md 95%",
            "path": None, "fixpath": None, "ratio": 90, "paths": [r1["path"]]}
    sub = _layer("sub", [r1], title="하위 폴더 규칙", when="그 폴더 파일을 다룰 때")
    marks = {"open": {(r1["path"], "near"): 5}, "done": {}}
    body = rules_page.render_body(_got(repo=_part(layers=[sub], problems=[near])), token="tok", marks=marks)
    inner = _form_of(body, "n-~/git/aa/ui/CLAUDE.md")
    assert 'name="problem" value="near"' in inner and "ru-mark" in inner
    outer = _form_of(body, "f-sub-~/git/aa/ui/CLAUDE.md")
    assert 'name="problem" value=""' in outer and "ru-mark" not in outer      # 묶음 밖 같은 줄은 (경로, "") 짝
    head = body.split('data-key="near-aa"')[1].split("data-key=")[0]
    assert "data-ru-fix" not in head                                         # 묶음 머리는 맡기지 않는다


def test_same_as_global_row_has_no_form():
    g = _row(path="~/.claude/CLAUDE.md", kind="global", owner="cc", owner_name="씨씨")
    same = dict(g, kind="repo", same=True, tag="글로벌과 같은 파일", path="~/git/cc/CLAUDE.md", name="CLAUDE.md")
    common = _part("", "공통", layers=[_layer("global", [g], title="글로벌")])
    body = rules_page.render_body(_got(common=common, repo=_part("cc", "씨씨", layers=[_layer("repo", [same])])), token="tok")
    assert "data-ru-fix" not in _form_of(body, "f-repo-~/git/cc/CLAUDE.md")
    assert "data-ru-fix" in _form_of(body, "f-global-")


def test_orphan_group_opens_its_hidden_entry():
    orphan = {"id": "orphan:~/.claude/projects/p/memory", "kind": "orphan", "st": "look", "title": "목차에 없는 메모리 2개",
              "sub": "프로젝트 메모리 2 / 9개", "path": None, "fixpath": "~/.claude/projects/p/memory",
              "dir": "~/.claude/projects/p/memory", "orphans": ["a.md", "b.md"], "where": "프로젝트 메모리"}
    body = rules_page.render_body(_got(common=_cc_global(), repo=_part(problems=[orphan])), token="tok")
    grp = body.split('<details class="ru-grp">')[1].split("</details>")[0]
    ekey = re.search(r'data-ru-open="(entry-orphan-[0-9a-f]+)"', grp).group(1)
    assert 'class="btn sm"' in grp
    entry = _form_of(body, ekey)
    assert 'name="problem" value="orphan"' in entry and "- a.md" in entry
    assert re.search(rf'<div class="rp-row[^"]*ru-entry[^"]*"[^>]*data-key="{ekey}"[^>]*\bhidden\b', body)


def test_entry_rows_are_hidden_full_and_keyless_for_filter():
    body = rules_page.render_body(_got(common=_cc_global(), repo=_part()), token="tok")
    for key in ("entry-add", "entry-audit"):
        tag = re.search(r'<div class="rp-row[^"]*"[^>]*data-key="%s"[^>]*>' % key, body).group(0)
        assert " hidden" in tag and "data-rp-full" in tag and "data-title" not in tag      # 거르기가 숨김을 풀지 않는다
    audit = _form_of(body, "entry-audit")
    assert 'name="kind" value="audit"' in audit and "에이 에서 뜬 세션에 실리는 규칙 파일" in audit
    assert "규칙 점검: 에이" in audit


def test_add_form_places_and_owner_off_when_unknown():
    body = rules_page.render_body(_got(common=_cc_global(), repo=_part()), token="tok")
    add = _form_of(body, "entry-add")
    radios = re.findall(r'<input type="radio" name="place" value="(\w+)"[^>]*>', add)
    assert radios == list(rules_fix.PLACES)
    assert re.search(r'value="auto"[^>]*data-to="[^"]+"[^>]*checked', add)
    assert "data-ru-folder" in add and re.search(r"<[^>]*data-ru-folder[^>]*\bhidden\b", add)
    assert "규칙 추가: …" in add
    off = rules_page.render_body(_got(scope="none"), token="tok")                # 글로벌 줄이 없다 — 주인을 모른다
    seg = _form_of(off, "entry-add")
    assert re.search(r'value="global"[^>]*disabled', seg) and "이슈를 둘 저장소를 몰라 맡길 수 없다" in seg
    assert seg.count("— 주인 저장소를 모른다") == 2                            # 끈 자리마다 귀띔(설계 빈 곳 17)
    audit = _form_of(off, "entry-audit")                                     # 미리 채운 글이 있어도 눌러서 거절받는 단추는 없다
    for f in (seg, audit):
        assert "data-ru-go disabled" in f and re.search(r"<[^>]*data-ru-empty[^>]*\bhidden\b", f)


def test_to_line_follows_launch_setting():
    got = _got(repo=_part(problems=[LINK_P], layers=[_layer("linked", [D_ROW])]))
    assert "가 생긴다 — 세션이 뜬다" in _form_of(rules_page.render_body(got, token="tok"), "p-link")
    quiet = _form_of(rules_page.render_body(got, token="tok", launch=False), "p-link")
    assert "가 생긴다</p>" in quiet and "세션이 뜬다" not in quiet


def test_form_carries_token_and_scope_word():
    body = rules_page.render_body(_got(repo=_part(problems=[LINK_P], layers=[_layer("linked", [D_ROW])])), token="t<k")
    seg = _form_of(body, "p-link")
    assert 'name="token" value="t&lt;k"' in seg and 'name="repo" value="aa"' in seg and 'data-row-key="p-link' in seg
    assert 'textarea name="text"' in seg and "data-wd-compose" in seg


def test_fragment_passes_marks_and_launch(monkeypatch):
    seen = {}
    monkeypatch.setattr(rules, "cached", lambda scope_key, fresh=False: (_got(repo=_part()), 1.0, None, False))
    monkeypatch.setattr(ui, "shown_scope", lambda: "aa")
    monkeypatch.setattr(rules_fix, "marks_safe", lambda: {"open": {}, "done": {}})
    real = rules_page.render_body

    def spy(got, **kw):
        seen.update(kw)
        return real(got, **kw)
    monkeypatch.setattr(rules_page, "render_body", spy)
    rules_page.render_list_fragment("tok")
    assert seen["token"] == "tok" and seen["marks"] == {"open": {}, "done": {}} and seen["launch"] is True


def test_two_links_in_one_file_each_prefill_their_own_link():
    """한 파일에 끊긴 링크 둘 — 줄마다 글 칸이 제 행·대상을 말한다(`find` 의 첫 문제가 아니라 그 줄의 문제로 짓는다)."""
    second = dict(LINK_P, id="link:~/git/aa/docs/d.md:709", line=709, target="../../hr/CLAUDE.md", sub="709행 · hr/CLAUDE.md")
    body = rules_page.render_body(_got(repo=_part(problems=[LINK_P, second], layers=[_layer("linked", [D_ROW])])), token="tok")
    first = _form_of(body, "p-link:~/git/aa/docs/d.md:79").split("<textarea")[1].split("</textarea>")[0]
    other = _form_of(body, "p-link:~/git/aa/docs/d.md:709").split("<textarea")[1].split("</textarea>")[0]
    assert "79행 링크 ../x/minors.md" in first and "709" not in first
    assert "709행 링크 ../../hr/CLAUDE.md" in other and "79행" not in other


def _drafts(problems):
    """문제마다 폼의 (경로, 초안 이름, 줄 열쇠)."""
    body = rules_page.render_body(_got(common=_cc_global(), repo=_part(problems=problems, layers=[_layer("linked", [D_ROW])])))
    out = []
    for f in re.findall(r"<form[^>]*data-ru-fix.*?</form>", body, re.S):
        path = re.search(r'name="path" value="([^"]*)"', f).group(1)
        if path and not re.search(r'name="problem" value=""', f):      # 공통 몫의 파일 줄은 뺀다
            out.append((path, re.search(r'data-draft="([^"]*)"', f).group(1), re.search(r'data-row-key="([^"]*)"', f).group(1)))
    return out


def test_draft_name_follows_the_target_not_its_place():
    """앞 묶음이 풀려 자리가 당겨져도 초안은 제 폴더의 것이다 — 순번으로 지으면 남의 글이 선다(이슈 #20683)."""
    def orphan(d):
        return {"id": f"orphan:{d}", "kind": "orphan", "st": "look", "title": "목차에 없는 메모리 1개", "sub": "", "path": None, "fixpath": d, "dir": d,
                "where": "프로젝트 메모리", "orphans": ["a.md"]}

    def link(line, target):
        return dict(LINK_P, id=f"link:{LINK_P['path']}:{line}:{target}", line=line, target=target)
    deep = "~/" + "긴폴더/" * 60 + "m"
    both, one = _drafts([orphan("~/m1"), orphan("~/m2"), orphan(deep)]), _drafts([orphan("~/m2"), orphan(deep)])
    assert len(both) == 3 and both[1:] == one
    assert len({n for _p, n, _k in both}) == 3 and len({k for _p, _n, k in both}) == 3
    assert all(len(n) < 160 for _p, n, _k in both)
    # 한 파일의 끊긴 링크 둘은 다른 문제고, 위에 줄이 늘어 행이 밀려도 같은 문제다
    two = [n for _p, n, _k in _drafts([link(3, "x.md"), link(9, "y.md")])]
    assert len(set(two)) == 2 and [n for _p, n, _k in _drafts([link(10, "y.md")])] == two[1:]
    # 한 파일이 같은 대상을 두 번 가리켜도 글은 따로다
    again = [n for _p, n, _k in _drafts([link(3, "x.md"), link(9, "x.md"), link(12, "y.md")])]
    assert len(set(again)) == 3 and [again[0], again[2]] == two
