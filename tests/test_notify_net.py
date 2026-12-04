"""이 판의 핵심 그물 — 알림이 원장을 우회하는 길을 소스 수준에서 막는다.

접근 2(`publish.publish()` 내부 매립)를 버리고 파사드를 고른 대가가 '호출부가
잊으면 뚫린다'였다. 그 대가를 여기서 되산다."""
import ast
import os
import re
import sys

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
# home 의 subexec.py 는 **알림이 아니라 회신**이다 — 폰에서 방금 보낸 명령의 ack 라,
# 게이트를 태우면 조용시간에 명령을 보냈을 때 ack 가 안 와 명령 채널이 깨진다
# (사람이 그 자리에서 기다리는 응답이다). 원장에 쌓을 값어치도 없다.
# 면제는 여기 한 줄로만 늘려라 — 늘릴 때마다 사유를 적는다.
# 면제는 **ROOT 기준 상대경로**로만 한다(파일 이름만 같다고 통과시키지 않는다).
# `sinks.py` 는 핵심 Discord 발송처, `plugins/ntfy/publish.py` 는 ntfy 발송처 자신이다. subexec 의 회신은
# ntfy 발송처 함수(`notify.sink("ntfy")`)를 직접 부르고, 명령 토픽 구독(`urlopen`)도 그 파일에 산다.
ALLOWED = {"notify.py", "sinks.py", "plugins/ntfy/publish.py", os.path.join("watchdog-personal", "home", "subexec.py")}


# 스캔에서 뺄 디렉터리 — 테스트 자신과 빌드 산물.
SKIP_DIRS = {"tests", "__pycache__", ".git", ".claude", "evidence", "specs", "plans",
             "docs"}


# 개인 플러그인(판 B) — 관제소 루트 밖(개인 묶음 `config.PERSONAL_SRC`, 이슈 #2294 판 A 부터 claude-home)이지만 같은
# 콘솔 프로세스에서 돈다. 면제 키는 `watchdog-personal/<이름>/<파일>` 꼴이다(위 ALLOWED 와 같은 「상대경로만」 규칙) —
# 개인 묶음 디렉터리 이름이 무엇이든 그 머리로 적는다(`_walk` 의 `head`).


def _sources():
    """최상위만 보지 않는다 — `bin/`·`spk/` 아래 새 발신자가 그물을 통과하던
    사각이었다(2026-08-21 독립 리뷰). 확장자 없는 실행 스크립트도 shebang 이
    python 이면 본다. 개인 플러그인 트리도 본다(판 B 에서 mangru 가 처음 옮겨 갔다)."""
    from helpers import personal_root
    yield from _walk(ROOT, ROOT)
    personal = personal_root()
    if personal is not None:
        yield from _walk(str(personal), str(personal), head="watchdog-personal")


def _walk(top, base, head=""):
    for dirpath, dirnames, filenames in os.walk(top):
        dirnames[:] = [d for d in dirnames if d not in SKIP_DIRS]
        for fn in sorted(filenames):
            rel = os.path.join(head, os.path.relpath(os.path.join(dirpath, fn), base))
            if rel in ALLOWED:
                continue
            path = os.path.join(dirpath, fn)
            if not fn.endswith(".py"):
                try:
                    with open(path, "rb") as f:
                        if b"python" not in f.readline():
                            continue
                except OSError:
                    continue
            try:
                with open(path, encoding="utf-8") as f:
                    yield rel, f.read()
            except (OSError, UnicodeDecodeError):
                continue



def test_sources_include_the_personal_plugin_tree():
    """개인 플러그인의 생산 코드도 그물 안이다 — 루트 걷기만으로는 형제 트리를 못 본다. 개인 트리가 없는
    사본은 건너뛴다(4단계 판 A)."""
    from helpers import skip_without_personal
    skip_without_personal("mangru", "ai_sessions.py")
    names = {name for name, _src in _sources()}
    assert os.path.join("watchdog-personal", "mangru", "ai_sessions.py") in names
    assert not any(n.startswith(os.path.join("watchdog-personal", "mangru", "tests")) for n in names)

def test_no_module_calls_publish_directly():
    """별칭까지 따라간다 — `import publish as pub` 꼴도 잡는다(판 C 전의 subexec 가 그 꼴이었다)."""
    offenders = []
    for name, src in _sources():
        # `from publish import publish` 는 별칭 없이 이름만 들여온다 —
        # 정규식이 못 잡던 사각이었다(2026-08-21 독립 리뷰).
        if re.search(r"^from\s+publish\s+import\s+[^\n]*\bpublish\b", src,
                     re.M):
            offenders.append(f"{name}:from publish import publish")
        aliases = set(re.findall(r"^import\s+publish\s+as\s+(\w+)", src, re.M))
        if re.search(r"^import\s+publish\s*(?:#.*)?$", src, re.M):
            aliases.add("publish")
        for alias in aliases:
            if re.search(rf"\b{re.escape(alias)}\.publish\s*\(", src):
                offenders.append(f"{name}:{alias}.publish(")
    assert offenders == [], (
        f"원장을 우회하는 직접 발행: {offenders} — notify.emit() 을 써라")


def test_emit_kind_literals_are_all_known():
    """오타난 종류는 런타임이 아니라 그물이 잡는다(런타임은 other 로 살린다)."""
    import notify
    used = set()
    for _name, src in _sources():
        used |= set(re.findall(r"emit\(\s*[\"'](\w+)[\"']", src))
        used |= set(re.findall(r"emit\(\s*kind=[\"'](\w+)[\"']", src))
    assert used - set(notify.KINDS) == set()
    assert used, "emit 호출을 하나도 못 찾았다 — 정규식이 썩었다"


def test_no_module_shadows_the_notify_name():
    """지역 변수 `notify` 는 같은 함수의 `notify.emit()` 을 죽인다.

    2026-08-21 실측: `issues._auto_launch` 안의 `notify = 1 if ...` 이
    모듈을 가려 `notify.emit(...)` 이 UnboundLocalError 로 떨어졌고,
    감싸고 있던 `except Exception: pass` 가 그것을 통째로 삼켜 **재발사 차단
    알림이 조용히 사라졌다**. 컴파일도 통과하고 화면도 멀쩡했다 — 사람이 못 본다.

    정규식이 아니라 ast 로 본다 — `notify=notify_flag` 같은 **키워드 인자**를
    대입으로 오탐하면 그물이 못 쓰게 된다(첫 판에서 실제로 그랬다)."""
    offenders = []
    for name, src in _sources():
        if not re.search(r"^import\s+notify\b", src, re.M):
            continue
        tree = ast.parse(src, filename=name)
        for node in ast.walk(tree):
            if isinstance(node, ast.Name) and isinstance(node.ctx, ast.Store) \
                    and node.id == "notify":
                offenders.append(f"{name}:{node.lineno}")
            elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                args = node.args
                for a in (list(args.args) + list(args.kwonlyargs)
                          + list(args.posonlyargs)):
                    if a.arg == "notify":
                        offenders.append(f"{name}:{a.lineno}(인자)")
    assert offenders == [], (
        f"모듈 `notify` 를 가리는 지역 이름: {offenders} — notify_flag 처럼 갈라라")


def test_the_net_actually_scans_the_tree():
    """스캐너가 망가지면 위 두 그물이 **조용히 전부 통과한다**.

    '증거 없음'은 통과가 아니다 — 스캔 대상이 실제로 넓은지 여기서 잰다."""
    names = [n for n, _ in _sources()]
    assert len(names) > 40, f"스캔 파일이 너무 적다({len(names)}) — 스캐너 확인"
    assert any("/" in n for n in names), "하위 디렉터리를 한 개도 안 봤다"
    assert not set(names) & ALLOWED, "면제 파일이 스캔에 들어왔다 — 면제 비교가 깨졌다"
    assert any(n.endswith("merge_worker.py") for n in names), "핵심 파일 누락"


_DIRECT_CALL = "import publish\n\npublish.publish({})\n"


def test_basename_exemption_is_gone(tmp_path, monkeypatch):
    """면제는 **상대경로** 하나하나다 — 파일 이름만 같다고 통과시키지 않는다.

    옛 그물은 `os.path.basename(rel) in ALLOWED` 로 봐서, 아무 디렉터리에 `publish.py`
    를 만들어 직접 발행해도 이름 때문에 지나갔다. 임시 트리에 `plugins/x/publish.py` 를
    두고(저장소엔 파일을 남기지 않는다) 그물이 그것을 잡는지 본다."""
    for rel in ("plugins/x/publish.py", "plugins/ntfy/publish.py"):
        f = tmp_path / rel
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text(_DIRECT_CALL, encoding="utf-8")
    monkeypatch.setattr(sys.modules[__name__], "ROOT", str(tmp_path))
    with pytest.raises(AssertionError) as e:
        test_no_module_calls_publish_directly()
    msg = str(e.value)
    assert "plugins/x/publish.py:publish.publish(" in msg
    assert "plugins/ntfy/publish.py" not in msg     # 이름 아닌 경로로 면제된 쪽은 그대로 지나간다
