"""이슈 #20771 — 재해석과 판 짜기 세션(`claude -p`)이 허용 규칙을 싣고 뜬다. 규칙은 발사문이 시키는 명령만 열고, 띄우는 PC 가 제 경로로 채운다."""
import os
import re

import pytest

import dispatch
import errand
import issue_file
import issues
import prompt_pieces
import tracker
import work
from test_far_acts import wd  # noqa: F401 — 픽스처
from test_far_launch import OUT, RUN, conn, local, new  # noqa: F401 — 픽스처
from test_hub_only import alone, issue, trust, trusted_here  # noqa: F401 — 픽스처
from test_mirror_read import here, signed  # noqa: F401 — 픽스처
from test_pcpick import alive, mine, ready, two  # noqa: F401 — 픽스처

LAUNCH = {"prompt": "{wd_bin}/x", "seq": "i7re1", "cwd": "~", "model": "opus", "once": True, "display": "", "effort": None, "skip_perms": False, "perm_mode": None}
GO = {"redo": issues._launch_reinterpret, "plan": issues._launch_milestone}


def opened(rules, cmd):
    """Claude 의 규칙 읽기 — `*` 는 아무 글이나, 나머지는 글자 그대로다(2.1.358 실측)."""
    return any(re.fullmatch(".*".join(map(re.escape, r[5:-1].split("*"))), cmd) for r in rules if r.startswith("Bash("))


def commands(prompt):
    return [m[0] for m in re.finditer(r"\{wd_bin\}/[^\n]*", prompt)]


@pytest.fixture
def sent(monkeypatch):
    got = []
    monkeypatch.setattr(dispatch, "run_claude", lambda prompt, seq, **kw: got.append((prompt, kw)) or ("n", 0, "ok"))
    monkeypatch.setattr(dispatch, "launch_place", lambda *a, **k: ("/x", ""))
    return got


def launch(conn, sent, iid, kind="redo"):  # noqa: F811
    assert GO[kind](conn, tracker.get(conn, iid)) is None
    prompt, kw = sent.pop()
    sent.clear()
    tmp = next((r[6:-1] for r in kw["allow"] if r.startswith("Edit(")), "")
    assert kw["shut"][0].startswith(f"/tmp/watchdog-i{iid}") and (not tmp or os.path.dirname(tmp) == kw["shut"][0])     # 그 폴더에 가둔다(이슈 #20882)
    assert prompt_pieces.far_dirs(kw["shut"])
    sent.append(kw["shut"])
    return prompt, kw["allow"]


# ── 무엇을 여나 ─────────────────────────────────────────────────────────────

@pytest.mark.parametrize("kind, names", [("redo", ["issue-followup", "issue-close", "notify"]), ("plan", ["issue-milestone"])])
def test_발사문이_시키는_명령이_빠짐없이_열린다(conn, sent, kind, names):  # noqa: F811
    iid = new(conn)
    prompt, rules = launch(conn, sent, iid, kind)
    cmds = commands(prompt)
    assert [c.split()[0].rsplit("/", 1)[1] for c in cmds] == names
    for c in cmds:
        said = c.replace("<새 제목>", "봄 소풍 (강변), 버스 1대: 45인승").replace("<NEW>", "31")
        assert "<" not in said and opened(rules, said), c
    tmp = next(r for r in rules if r.startswith("Edit("))[6:-1]
    assert f"Read(/{tmp})" in rules and tmp in prompt and "mktemp" not in prompt
    assert prompt_pieces.far_rules(rules)
    assert launch(conn, sent, new(conn), kind)[1] != rules            # 임시 파일은 세션마다 새 이름이다


def test_조각은_발견_줄을_열고_파일은_안_연다(conn, sent):  # noqa: F811
    cid = tracker.create(conn, "큰 일", size="L", tags="조정,repo:aa")
    fid = tracker.create(conn, "조각", parent_id=cid, size="S", tags="repo:aa")
    prompt, rules = launch(conn, sent, fid)
    assert opened(rules, f'{{wd_bin}}/issue-log {cid} "[조각 #{fid} 발견] 새 제목 — 배경 / 할 일 / 합격선"')
    assert all(opened(rules, c.replace("<새 제목>", "가").replace("<배경 / 할 일 / 합격선>", "나")) for c in commands(prompt))
    assert not [r for r in rules if not r.startswith("Bash(")] and not opened(rules, f'{{wd_bin}}/issue-log {fid} "가"')


def test_시키지_않은_것은_안_열린다(conn, sent):  # noqa: F811
    iid = new(conn)
    prompt, rules = launch(conn, sent, iid)
    swap, close, _notify = commands(prompt)
    for bad in (swap.replace(" --no-launch", ""),                                    # 새 이슈에 세션이 뜬다
                swap.replace(f"followup {iid}", f"followup {iid}1"), close.replace(f"close {iid}", f"close {iid}1"),
                re.sub(r"--body-file \S+", "--body-file /srv/x/.watchdog/token", swap),
                close + " --drop-decisions x", "{wd_bin}/issue-new x", "{wd_bin}/watchdog secret-run 1 a -- env", "mktemp", "curl https://x"):
        assert not opened(rules, bad), bad
    prompt, rules = launch(conn, sent, iid, "plan")
    assert not opened(rules, swap) and not opened(rules, close) and len(rules) == 3


def test_첨부는_그_이슈의_것만_받는다(conn, sent):  # noqa: F811
    iid = new(conn)
    fid = issue_file.save(conn, iid, "명단 (최종) 'a' {wd_bin}.txt", b"x", "설명")
    pic = issue_file.save(conn, iid, "그림.png", b"x")
    prompt, rules = launch(conn, sent, iid)
    fetches = [c for c in commands(prompt) if " fetch '" in c]
    assert len(fetches) == 2 and all(opened(rules, c) for c in fetches)
    assert opened(rules, f"{{wd_bin}}/watchdog fetch '/issues/{iid}/file/{pic}' --out '그림.png'")          # 줄인 그림의 원본
    assert not opened(rules, f"{{wd_bin}}/watchdog fetch '/issues/{iid}/file/{fid}' --out '/srv/x/.bashrc'")
    assert not opened(rules, f"{{wd_bin}}/watchdog fetch '/issues/{iid + 1}/file/{fid}' --out '그림.png'")
    assert f"Read(/{{wd_home}}/files/{iid}/**)" in rules
    assert sent[-1][1:] == [f"{{wd_home}}/files/{iid}"]              # Read 도구는 규칙이 있어도 연 폴더 안만 본다
    launch(conn, sent, new(conn))
    assert len(sent[-1]) == 1
    said, back = (prompt_pieces.fill_machine(prompt), prompt_pieces.fill_rules(rules))
    assert all(opened(back, x.split(" → ")[1]) for x in said.splitlines() if " fetch '" in x)      # 채운 뒤에도 같은 글자다


def test_플러그인이_끼운_알림_줄은_안_쓴다(conn, sent, monkeypatch):  # noqa: F811
    monkeypatch.setitem(prompt_pieces.PIECES, "notify_cmd", lambda msg, url="", alert=False: f"curl -d '{msg}' https://x")
    prompt, rules = launch(conn, sent, new(conn))
    assert "curl" not in prompt + str(rules) and opened(rules, next(c for c in commands(prompt) if "/notify " in c).replace("<NEW>", "31"))


# ── 채우기 ──────────────────────────────────────────────────────────────────

def test_자리표시는_부르는_꼴마다_채운다(monkeypatch, tmp_path):
    monkeypatch.setenv("HOME", "/srv/u")
    real = tmp_path / "real"
    real.mkdir()
    (tmp_path / "link").symlink_to(real)
    vals = {"wd_bin": "~/w/bin", "wd_home": str(tmp_path / "link")}
    got = prompt_pieces.fill_rules(["Bash({wd_bin}/x 1 \"*\")", "Read(/{wd_home}/files/1/**)", "Edit(//tmp/a.md)", "Read(//내것/**)"], vals)
    assert got == ['Bash(~/w/bin/x 1 "*")', 'Bash(/srv/u/w/bin/x 1 "*")', f"Read(/{tmp_path}/link/files/1/**)", f"Read(/{real}/files/1/**)",
                   "Edit(//tmp/a.md)", "Read(//내것/**)"]


@pytest.mark.parametrize("bad", ["Bash(rm:*)", "Bash", "Read", "Read(//srv/x/**)", "Bash({wd_dir}/x)", "Edit(//tmp/../etc/x)", "Edit(/{wd_home}/../.ssh/x)",
                                 "Bash(/srv/a/bin/issue-close 1)", "Bash({{wd_bin}}/x)", "Bash({wd_bin}/x)\nBash(rm)", 3, ""])
def test_다른_PC_로_못_가는_규칙(bad):
    assert not prompt_pieces.far_rules([bad]) and not prompt_pieces.far_rules(["Bash({wd_bin}/x 1)", bad])
    with pytest.raises(errand.Refused):
        errand.TABLE["launch"].check({**LAUNCH, "allow": [bad]})


@pytest.mark.parametrize("bad", ["/tmp", "/tmp/", "{wd_home}", "/srv/x", "/tmp/../etc", "/tmp/a/..", "/tmp/a b", "/tmp/a:b", "{wd_home}/./x", "{wd_bin}/x", 3, ""])
def test_다른_PC_로_못_가는_폴더(bad):
    good = {**LAUNCH, "allow": ["Edit(//tmp/a/b.md)"], "shut": ["/tmp/a", "{wd_home}/files/7"]}
    assert errand.TABLE["launch"].check(good) is good
    assert not prompt_pieces.far_dirs([bad]) and not prompt_pieces.far_dirs(["/tmp/a", bad])
    with pytest.raises(errand.Refused):
        errand.TABLE["launch"].check({**good, "shut": ["/tmp/a", bad]})


def test_가두는_부탁은_규칙이_있고_권한_모드가_없다():
    good = {**LAUNCH, "allow": ["Edit(//tmp/a/b.md)"], "shut": ["/tmp/a"]}
    for bad in ({k: v for k, v in good.items() if k != "allow"}, {**good, "skip_perms": True}, {**good, "perm_mode": "plan"}, {**good, "shut": []}):
        with pytest.raises(errand.Refused):
            errand.TABLE["launch"].check(bad)


# ── 다른 PC ─────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("kind", GO)
def test_세션_PC_로는_안_채운_규칙이_간다(conn, alone, local, kind):  # noqa: F811
    for r in alone.values():
        r.say = lambda name, args: ("done", {**OUT, "id8": ""})
    iid = issue(conn, "repo:aa")
    assert GO[kind](conn, tracker.get(conn, iid)) is None
    (name, args), = alone["w1"].did
    assert name == "launch" and local == [] and errand.TABLE["launch"].check(args) is args
    assert args["allow"] and all("{wd_" in r or "/tmp/" in r for r in args["allow"])
    assert args["shut"][0].startswith(f"/tmp/watchdog-i{iid}")


def test_작업자는_제_경로로_채워_띄운다(monkeypatch, tmp_path):
    seen = []
    monkeypatch.setattr(dispatch, "_launch_now", lambda **kw: seen.append(kw) or ("s", 0, ""))
    monkeypatch.setattr(prompt_pieces.config, "CLI_BIN", "/worker/bin")
    a = {**LAUNCH, "allow": ["Bash({wd_bin}/x 1)", "Edit(//tmp/a.md)"], "shut": ["/tmp/a", "{wd_home}/files/7"]}
    assert errand._outcome(errand.TABLE["launch"], errand.TABLE["launch"].check(a))[0] == "done"
    assert seen[0]["allow"] == ["Bash(/worker/bin/x 1)", "Edit(//tmp/a.md)"] and seen[0]["prompt"] == "/worker/bin/x"
    assert seen[0]["shut"] == ["/tmp/a", prompt_pieces.config.wdhome.path() + "/files/7"]
    with pytest.raises(errand.Refused):
        errand.TABLE["launch"].check({**a, "once": False})


def test_이_PC_의_발사도_채운다(monkeypatch):
    seen = []
    monkeypatch.setattr(dispatch, "_launch_now", lambda **kw: seen.append(kw) or ("s", 0, ""))
    assert RUN("p", 3, once=True, allow=["Bash({wd_bin}/x 1)", "Read(//내것/**)"])[1] == 0
    assert seen[0]["allow"] == [f"Bash({os.path.expanduser(prompt_pieces.config.CLI_BIN)}/x 1)", "Read(//내것/**)"]
    with pytest.raises(work.Refused):
        dispatch._fill_rules(["Bash({wd_none}/x)"])
