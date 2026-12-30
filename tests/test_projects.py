"""프로젝트 맥락관리(이슈 #26) — tracker 저장층 + projects 화면·핸들러."""
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import tracker  # noqa: E402
import projects  # noqa: E402


def _conn(tmp_path):
    return tracker.connect(str(tmp_path / "t.db"))


# ---------------------------------------------------------------- tracker 층

def test_project_create_and_get(tmp_path):
    c = _conn(tmp_path)
    pid = tracker.project_create(c, "esq-mcp", "ESQ MCP 트랙")
    assert pid is not None
    row = tracker.project_get(c, "esq-mcp")
    assert row["id"] == pid
    assert row["name"] == "ESQ MCP 트랙"
    assert row["state"] == "active"
    assert row["brief"] == ""
    # id 로도 같은 행이 나온다(내부 호출 편의).
    assert tracker.project_get(c, pid)["id"] == pid


def test_project_key_validation(tmp_path):
    """key 는 CLI·URL 식별자 — 소문자·숫자·하이픈 2~32자만."""
    c = _conn(tmp_path)
    for bad in ("", "A", "한글", "a b", "x", "-lead", "a" * 33, "a_b"):
        assert tracker.project_create(c, bad, "이름") is None, bad
    assert tracker.project_create(c, "ok-2", "이름") is not None


def test_project_key_unique(tmp_path):
    c = _conn(tmp_path)
    assert tracker.project_create(c, "dup", "하나") is not None
    assert tracker.project_create(c, "dup", "둘") is None


def test_project_blank_name_rejected(tmp_path):
    c = _conn(tmp_path)
    assert tracker.project_create(c, "kk", "") is None
    assert tracker.project_create(c, "kk", "  ") is None


def test_brief_set_appends_rev(tmp_path):
    c = _conn(tmp_path)
    pid = tracker.project_create(c, "pj", "프젝")
    assert tracker.brief_set(c, pid, "v1 본문", "첫 판", "web") is True
    assert tracker.brief_set(c, pid, "v2 본문", "갱신", "cli") is True
    assert tracker.project_get(c, pid)["brief"] == "v2 본문"
    revs = tracker.project_revs(c, pid)
    assert [r["brief"] for r in revs] == ["v2 본문", "v1 본문"]  # 최신 먼저
    assert revs[0]["author"] == "cli"
    assert revs[1]["note"] == "첫 판"


def test_brief_set_same_content_noop(tmp_path):
    """세션이 갱신 없이 재제출해도 이력이 오염되지 않는다."""
    c = _conn(tmp_path)
    pid = tracker.project_create(c, "pj", "프젝")
    tracker.brief_set(c, pid, "같은 본문", "", "cli")
    assert tracker.brief_set(c, pid, "같은 본문", "재제출", "cli") is False
    assert len(tracker.project_revs(c, pid)) == 1


def test_brief_set_over_limit_rejected(tmp_path):
    """상한 초과는 저장 자체를 거부 — 발사 프롬프트에 전문이 실리는 본문이다."""
    c = _conn(tmp_path)
    pid = tracker.project_create(c, "pj", "프젝")
    assert tracker.brief_set(c, pid, "x" * (tracker.MAX_BRIEF_CHARS + 1),
                             "", "cli") is False
    assert tracker.project_get(c, pid)["brief"] == ""
    assert tracker.project_revs(c, pid) == []


def test_brief_set_missing_project(tmp_path):
    c = _conn(tmp_path)
    assert tracker.brief_set(c, 999, "본문", "", "cli") is False


def test_project_update_state_whitelist(tmp_path):
    c = _conn(tmp_path)
    pid = tracker.project_create(c, "pj", "프젝")
    assert tracker.project_update(c, pid, state="paused") is True
    assert tracker.project_get(c, pid)["state"] == "paused"
    assert tracker.project_update(c, pid, state="deleted") is False
    assert tracker.project_get(c, pid)["state"] == "paused"
    # 빈 이름은 그 키만 버린다(issue.update 와 같은 계약).
    assert tracker.project_update(c, pid, name="", state="active") is True
    row = tracker.project_get(c, pid)
    assert row["name"] == "프젝"
    assert row["state"] == "active"


def test_project_list_open_counts(tmp_path):
    c = _conn(tmp_path)
    pid = tracker.project_create(c, "pj", "프젝")
    other = tracker.project_create(c, "etc", "딴것")
    i1 = tracker.create(c, "열린 것", size="M")
    i2 = tracker.create(c, "끝난 것", size="M")
    tracker.set_issue_projects(c, i1, [pid])
    tracker.set_issue_projects(c, i2, [pid])
    tracker.update(c, i2, state="done")
    rows = {r["key"]: r for r in tracker.project_list(c)}
    assert rows["pj"]["open_count"] == 1
    assert rows["etc"]["open_count"] == 0
    assert other is not None


def test_set_issue_projects_replace_all(tmp_path):
    """다중지정은 전체 교체 — 비십진·없는 pid 하나라도 있으면 통째 거부."""
    c = _conn(tmp_path)
    p1 = tracker.project_create(c, "pj-one", "하나")
    p2 = tracker.project_create(c, "pj-two", "둘")
    iid = tracker.create(c, "이슈", size="M")
    assert tracker.set_issue_projects(c, iid, [str(p1), p2]) is True
    assert [p["id"] for p in tracker.projects_of_issue(c, iid)] == \
        sorted([p1, p2], key=lambda x: {p1: "하나", p2: "둘"}[x])
    assert tracker.set_issue_projects(c, iid, [p1]) is True
    assert [p["id"] for p in tracker.projects_of_issue(c, iid)] == [p1]
    assert tracker.set_issue_projects(c, iid, []) is True          # 전체 해제
    assert tracker.projects_of_issue(c, iid) == []
    assert tracker.set_issue_projects(c, iid, ["abc"]) is False
    assert tracker.set_issue_projects(c, iid, [999]) is False
    assert tracker.set_issue_projects(c, iid, [p1, "1; DROP"]) is False
    assert tracker.projects_of_issue(c, iid) == []                 # 부분 적용 없음


def test_issues_of_project(tmp_path):
    c = _conn(tmp_path)
    pid = tracker.project_create(c, "pj", "프젝")
    iid = tracker.create(c, "안", size="M")
    tracker.create(c, "밖", size="M")
    tracker.set_issue_projects(c, iid, [pid])
    got = tracker.issues_of_project(c, pid)
    assert [r["id"] for r in got] == [iid]


def test_migration_idempotent_on_old_db(tmp_path):
    """구판 DB(프로젝트 컬럼·테이블 없음)에 재접속 2회 — 멱등."""
    import sqlite3
    p = str(tmp_path / "old.db")
    raw = sqlite3.connect(p)
    raw.execute("CREATE TABLE issue (id INTEGER PRIMARY KEY AUTOINCREMENT,"
                " title TEXT NOT NULL, body TEXT NOT NULL DEFAULT '',"
                " state TEXT NOT NULL DEFAULT 'open',"
                " prio TEXT NOT NULL DEFAULT 'normal',"
                " tags TEXT NOT NULL DEFAULT '', due TEXT, today_on TEXT,"
                " source TEXT NOT NULL DEFAULT '',"
                " source_url TEXT NOT NULL DEFAULT '',"
                " created TEXT NOT NULL, updated TEXT NOT NULL, done_at TEXT)")
    raw.execute("INSERT INTO issue(title,created,updated) VALUES('기존','t','t')")
    raw.commit()
    raw.close()
    for _ in range(2):
        c = tracker.connect(p)
        assert tracker.get(c, 1)["project_id"] is None
        assert tracker.project_list(c) == []
        c.close()


# ------------------------------------------------------------- 화면·핸들러 층

def test_render_projects_page_smoke(tmp_path, monkeypatch):
    monkeypatch.setattr(tracker, "DB_PATH", str(tmp_path / "t.db"))
    c = tracker.connect()
    pid = tracker.project_create(c, "esq-mcp", "ESQ MCP <트랙>")
    tracker.brief_set(c, pid, "현재 상태: T10 대기", "", "web")
    c.close()
    html = projects.render_projects_page("tok")
    assert "ESQ MCP &lt;트랙&gt;" in html          # esc
    assert "현재 상태: T10 대기" not in html        # 브리프는 상세가 보인다
    assert 'name="token"' in html                  # 새 프로젝트 폼 CSRF


def test_render_project_detail_diff_and_revert(tmp_path, monkeypatch):
    monkeypatch.setattr(tracker, "DB_PATH", str(tmp_path / "t.db"))
    c = tracker.connect()
    pid = tracker.project_create(c, "pj", "프젝")
    tracker.brief_set(c, pid, "옛 줄\n공통", "", "web")
    tracker.brief_set(c, pid, "새 줄\n공통", "", "cli")
    revs = tracker.project_revs(c, pid)
    c.close()
    html = projects.render_project_detail("tok", "pj", rev=revs[0]["id"])
    assert "-옛 줄" in html and "+새 줄" in html   # 직전 판과의 diff
    html_old = projects.render_project_detail("tok", "pj", rev=revs[1]["id"])
    assert "되돌리기" in html_old                  # 옛 판에만 되돌리기 버튼
    assert projects.render_project_detail("tok", "없는키") is None


def test_handle_revert_appends_new_rev(tmp_path, monkeypatch):
    monkeypatch.setattr(tracker, "DB_PATH", str(tmp_path / "t.db"))
    c = tracker.connect()
    pid = tracker.project_create(c, "pj", "프젝")
    tracker.brief_set(c, pid, "v1", "", "web")
    tracker.brief_set(c, pid, "v2", "", "cli")
    rev1 = tracker.project_revs(c, pid)[-1]["id"]
    c.close()
    code, _body, loc = projects.handle_revert("pj", {"rev": [str(rev1)]})
    assert code == 200 and loc == "/projects/pj"
    c = tracker.connect()
    assert tracker.project_get(c, pid)["brief"] == "v1"
    assert len(tracker.project_revs(c, pid)) == 3   # 이력 파괴 없음
    c.close()


def test_handle_brief_raw_set(tmp_path, monkeypatch):
    """CLI 경로 — 저장 성공 시 (200, URL 한 줄)."""
    monkeypatch.setattr(tracker, "DB_PATH", str(tmp_path / "t.db"))
    c = tracker.connect()
    tracker.project_create(c, "pj", "프젝")
    c.close()
    code, text = projects.handle_brief_raw("pj", "새 브리프".encode(),
                                           note="세션 갱신")
    assert code == 200 and "/projects/pj" in text
    code, _ = projects.handle_brief_raw("없는키", b"x")
    assert code == 404
    code, text = projects.handle_brief_raw(
        "pj", ("y" * (tracker.MAX_BRIEF_CHARS + 1)).encode())
    assert code == 413
    # no-op(같은 본문)도 200 — CLI 재실행이 실패로 보이면 안 된다.
    code, _ = projects.handle_brief_raw("pj", "새 브리프".encode())
    assert code == 200


def test_brief_text_endpoint(tmp_path, monkeypatch):
    monkeypatch.setattr(tracker, "DB_PATH", str(tmp_path / "t.db"))
    c = tracker.connect()
    pid = tracker.project_create(c, "pj", "프젝")
    tracker.brief_set(c, pid, "본문 전문", "", "web")
    c.close()
    code, text = projects.brief_text("pj")
    assert (code, text) == (200, "본문 전문")
    assert projects.brief_text("없는키")[0] == 404


def test_projects_index_text(tmp_path, monkeypatch):
    monkeypatch.setattr(tracker, "DB_PATH", str(tmp_path / "t.db"))
    c = tracker.connect()
    tracker.project_create(c, "pj", "프젝")
    c.close()
    code, text = projects.index_text()
    assert code == 200
    assert "pj\t프젝\tactive" in text


# ------------------------------------------------- 발사 프롬프트 주입(issues)

import config  # noqa: E402
import issues  # noqa: E402


def test_session_prompt_without_project_unchanged(tmp_path, monkeypatch):
    """프로젝트 없는 이슈의 발사 프롬프트는 종전과 **바이트 동일** — 기존
    발사 경로 무회귀 계약."""
    monkeypatch.setattr(tracker, "DB_PATH", str(tmp_path / "t.db"))
    c = tracker.connect()
    iid = tracker.create(c, "그냥 이슈", body="본문", size="M")
    row = tracker.get(c, iid)
    c.close()
    p = issues.session_prompt(row)
    assert p.startswith(f"관제소 이슈 #{iid} 「그냥 이슈」 처리.")
    assert "프로젝트" not in p
    assert "브리프" not in p


def test_session_prompt_with_project_injects_context(tmp_path, monkeypatch):
    monkeypatch.setattr(tracker, "DB_PATH", str(tmp_path / "t.db"))
    c = tracker.connect()
    pid = tracker.project_create(c, "esq-mcp", "ESQ MCP 트랙")
    tracker.brief_set(c, pid, "현재: T10 대기\n다음: 카탈로그 갱신", "", "web")
    iid = tracker.create(c, "이번 일", size="M")
    sib = tracker.create(c, "형제 일", size="M")
    done = tracker.create(c, "끝난 일", size="M")
    for x in (iid, sib, done):
        tracker.set_issue_projects(c, x, [pid])
    tracker.update(c, done, state="done")
    row = tracker.get(c, iid)
    c.close()
    p = issues.session_prompt(row)
    assert p.startswith("프로젝트 「ESQ MCP 트랙」")     # 맥락이 맨 앞
    assert "현재: T10 대기" in p                        # 브리프 전문
    assert f"- #{sib} 형제 일" in p                     # 열린 형제만
    assert f"#{done}" not in p                          # done 제외
    assert f"관제소 이슈 #{iid} 「이번 일」 처리." in p  # 기존 본문 유지
    assert "project-brief set esq-mcp" in p             # 갱신 지침 꼬리
    assert "/projects/esq-mcp" in p                     # 프로젝트 URL


def test_session_prompt_project_empty_brief_placeholder(tmp_path, monkeypatch):
    monkeypatch.setattr(tracker, "DB_PATH", str(tmp_path / "t.db"))
    c = tracker.connect()
    pid = tracker.project_create(c, "pj", "프젝")
    iid = tracker.create(c, "일", size="M")
    tracker.set_issue_projects(c, iid, [pid])
    row = tracker.get(c, iid)
    c.close()
    assert "(브리프 없음 — 마무리 때 처음 채워라)" in issues.session_prompt(row)


def test_projects_reachable_from_issues_group():
    import ui
    assert ui.GROUP.get("/projects") == "/issues"


def test_session_prompt_without_project_byte_identical(tmp_path, monkeypatch):
    """base 문구 자체를 전문 등가로 고정 — startswith 는 주입 회귀만 잡고 base
    변형은 놓친다(리뷰 I3). 이 기대문은 spec 템플릿의 사본이다: 문구를 일부러
    바꾸면 여기도 같이 바꾸는 것이 계약이다."""
    from config import OPS_SVC_BASE
    monkeypatch.setattr(tracker, "DB_PATH", str(tmp_path / "t.db"))
    c = tracker.connect()
    iid = tracker.create(c, "그냥 이슈", body="본문 한 줄", size="M")
    row = tracker.get(c, iid)
    c.close()
    expected = (
        f'관제소 이슈 #{iid} 「그냥 이슈」 처리.\n'
        '\n'
        '본문 한 줄\n'
        '\n'
        '부류: 일반 / 태그: - / 마감: - / 약속일: -\n'
        f'이슈: {OPS_SVC_BASE}/issues/{iid}\n'
        '\n'
        '## 지침\n'
        '위 이슈를 처리하고, 마지막에 결과 요약과 남은 일을 보고하라.\n'
        '- 착수: 손대기 전에 비교 기준(전 상태)을 찍어 둬라 — 방법은 watchdog:session-report 스킬 ⓪.\n'
        '- 합격선: 이번 판 합격선을 사용자에게 승인받았으면 그 자리에서 '
        f'`{config.CLI_BIN}/issue-scope {iid} "<합격선>" --out "<~는 밖>"` '
        '로 기록하라 — 그 경계가 있어야 합격선 안 잔여가 새 번호를 따지 않고 이 이슈에 다음 회차로 이어붙는다.\n'
        '- 고객 문서·고객 샘플·설계 판이면 합격선 제안에 「고객 실행 조건」(어느 에이전트·SDK·환경에서 쓰나)과 '
        '「피하고 싶은 방식」 두 칸을 채워라. 이슈 본문으로 못 채운 칸은 합격선 승인 전에 따로 묻고, '
        '승인되면 `--run "<조건>" --avoid "<방식>"` 로 함께 기록하라.\n'
        '- 리포트: 판을 닫았으면 결과 리포트(HTML)를 diff-report 로 만들어 이슈에 붙여라 — '
        f'`{config.CLI_BIN}/issue-report {iid} <리포트.html> "<회차 제목>"`(절차는 watchdog:session-report 스킬).\n'
        '- 닫기: 다 끝냈으면(남은 일이 인계뿐인 상태 포함) '
        f'`{config.CLI_BIN}/issue-close {iid} "<한 줄 요약>" --end <완료|절단|인계>` 로 이슈를 닫고 이 세션을 정리하라. '
        '--end 는 필수다 — 완료=합격선 안을 다 닫았다 · 절단=합격선 안이지만 여기서 그만두기로 했다(미완이 아니다) · '
        '인계=후속으로 넘겼다.\n'
        '- 리포트가 한 건도 없으면 닫히지 않는다 — 리포트가 어울리지 않는 작은 작업만 `--no-report "<사유>"` 로 닫는다.\n'
        '- 중간에 막혔거나 사용자 결정을 기다리는 상태면 닫지 말고 그대로 두어라.')
    import prompt_pieces   # 세션이 받는 꼴 — 실행기가 채운다(이슈 #1153)
    assert prompt_pieces.fill_machine(issues.session_prompt(row)) == expected


def test_update_ignores_legacy_project_id_field(tmp_path):
    """project_id 는 죽은 컬럼 — update 화이트리스트에서 빠져 폼이 보내도
    무시된다(다른 필드는 저장)."""
    c = _conn(tmp_path)
    iid = tracker.create(c, "이슈", size="M")
    assert tracker.update(c, iid, project_id="1", title="새 제목") is True
    assert tracker.get(c, iid)["title"] == "새 제목"
    assert tracker.get(c, iid)["project_id"] is None


def test_activity_survives_one_broken_query(tmp_path):
    """활동 카드의 조회 하나가 죽어도 나머지는 나온다(리뷰 I2 — 카드 격리)."""
    c = _conn(tmp_path)
    pid = tracker.project_create(c, "pj", "프젝")
    iid = tracker.create(c, "일", size="M")
    tracker.update(c, iid, project_id=pid)
    tracker.add_log(c, iid, "결정 하나")
    c.execute("DROP TABLE issue_report")   # 리포트 조회만 부러뜨린다
    c.commit()
    items = projects._activity(c, [iid])
    assert any("결정 하나" in text for _at, _iid, text in items)


# ------------------------------------------------- 라이브 서버 왕복(do_POST)

import socket  # noqa: E402
import threading  # noqa: E402
import urllib.error  # noqa: E402
import urllib.request  # noqa: E402

import pytest  # noqa: E402
import console  # noqa: E402


@pytest.fixture
def live(tmp_path, monkeypatch):
    """실제 do_GET/do_POST 를 통과하는 서버 — 핸들러 단위 테스트가 못 닿는
    라우팅·헤더 토큰·짧은 읽기 분기(리뷰 I1)를 여기서 잰다."""
    monkeypatch.setattr(console, "_read_token", lambda: "tok")
    monkeypatch.setattr(console, "OPS_LOG", str(tmp_path / "ops.log"))
    srv = console.ThreadingHTTPServer(("127.0.0.1", 0), console.Handler)
    t = threading.Thread(target=srv.serve_forever, daemon=True)
    t.start()
    yield f"http://127.0.0.1:{srv.server_address[1]}"
    srv.shutdown()


def _seed_project(brief=""):
    c = tracker.connect()
    pid = tracker.project_create(c, "pj", "프젝")
    if brief:
        tracker.brief_set(c, pid, brief, "", "web")
    c.close()
    return pid


def _post_brief(base, body, token=None):
    headers = {"Content-Type": "text/plain; charset=utf-8"}
    if token:
        headers["X-Watchdog-Token"] = token
    req = urllib.request.Request(f"{base}/projects/pj/brief", data=body,
                                 method="POST", headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=5) as resp:
            return resp.status, resp.read().decode()
    except urllib.error.HTTPError as e:
        return e.code, e.read().decode()


def test_live_raw_brief_no_token_403_and_unchanged(live):
    _seed_project("원본")
    code, _ = _post_brief(live, "탈취 시도".encode())
    assert code == 403
    c = tracker.connect()
    assert tracker.project_get(c, "pj")["brief"] == "원본"
    c.close()


def test_live_raw_brief_roundtrip_saves_rev(live):
    pid = _seed_project()
    code, text = _post_brief(live, "새 브리프".encode(), token="tok")
    assert code == 200 and "/projects/pj" in text
    c = tracker.connect()
    assert tracker.project_get(c, "pj")["brief"] == "새 브리프"
    assert tracker.project_revs(c, pid)[0]["author"] == "cli"
    c.close()


def test_live_raw_brief_short_read_400_not_saved(live):
    """전송 중 끊긴 반쪽 브리프가 정본으로 저장되면 안 된다 — do_POST 의
    len(data) != length 분기(리뷰 I1: 유일하게 테스트가 안 닿던 신규 로직)."""
    _seed_project("원본")
    host, port = live.replace("http://", "").split(":")
    s = socket.create_connection((host, int(port)), timeout=5)
    body = "잘린 브리프".encode()
    s.sendall(b"POST /projects/pj/brief HTTP/1.1\r\n"
              b"Host: x\r\nX-Watchdog-Token: tok\r\n"
              b"Content-Length: " + str(len(body) + 100).encode() + b"\r\n\r\n"
              + body)
    s.shutdown(socket.SHUT_WR)          # 본문을 다 안 보내고 끊는다
    chunks = []
    while True:                          # 응답은 recv 한 번에 다 안 올 수 있다
        b = s.recv(65536)
        if not b:
            break
        chunks.append(b)
    resp = b"".join(chunks).decode("utf-8", "replace")
    s.close()
    assert " 400 " in resp.splitlines()[0]
    assert "저장되지 않았다" in resp
    c = tracker.connect()
    assert tracker.project_get(c, "pj")["brief"] == "원본"
    c.close()


def test_live_raw_brief_empty_body_400_keeps_brief(live):
    """빈 raw 본문이 기존 브리프를 소리 없이 지우면 안 된다(리뷰 Minor)."""
    _seed_project("원본")
    code, text = _post_brief(live, b"", token="tok")
    assert code == 400 and "빈 본문" in text
    c = tracker.connect()
    assert tracker.project_get(c, "pj")["brief"] == "원본"
    c.close()


def test_live_brief_get_is_plain_nosniff(live):
    """브리프는 남이 쓴 본문 — text/html 로 새면 콘솔 오리진에서 마크업이
    실행된다. 타입 선언과 nosniff 둘 다 잰다."""
    _seed_project("<script>alert(1)</script> 본문")
    with urllib.request.urlopen(f"{live}/projects/pj/brief", timeout=5) as r:
        assert r.headers["Content-Type"].startswith("text/plain")
        assert r.headers["X-Content-Type-Options"] == "nosniff"
        assert "<script>" in r.read().decode()   # 내용은 그대로(타입이 방벽)


# ------------------------------------------------- 2차: appId·일정·담당·다중

def test_uppercase_key_allowed(tmp_path):
    """2차 요건: 프로젝트 id 대문자 입력 — 대소문자는 구분되는 별개 key."""
    c = _conn(tmp_path)
    assert tracker.project_create(c, "ESQ-MCP", "MCP 트랙") is not None
    assert tracker.project_get(c, "ESQ-MCP")["name"] == "MCP 트랙"
    assert projects.parse_project_path("/projects/ESQ-MCP") == ("ESQ-MCP", "")
    assert projects.parse_project_path("/projects/ESQ-MCP/brief") == \
        ("ESQ-MCP", "brief")


def test_app_id_saved_and_injected(tmp_path, monkeypatch):
    monkeypatch.setattr(tracker, "DB_PATH", str(tmp_path / "t.db"))
    c = tracker.connect()
    pid = tracker.project_create(c, "site-a", "알파은행")
    assert tracker.project_update(c, pid, app_id="site-a") is True
    assert tracker.project_get(c, pid)["app_id"] == "site-a"
    iid = tracker.create(c, "일", size="M")
    tracker.set_issue_projects(c, iid, [pid])
    row = tracker.get(c, iid)
    c.close()
    assert "appId: site-a" in issues.session_prompt(row)


def test_milestone_validation_and_order(tmp_path):
    c = _conn(tmp_path)
    pid = tracker.project_create(c, "pj", "프젝")
    assert tracker.milestone_add(c, pid, "", "2026-09-01") is None       # 라벨 필수
    assert tracker.milestone_add(c, pid, "개발", "") is None             # due 필수
    assert tracker.milestone_add(c, pid, "개발", "9월말") is None        # 날짜 형식
    assert tracker.milestone_add(c, pid, "개발", "2026-09-15",
                                 start="어제") is None                   # start 형식
    assert tracker.milestone_add(c, 999, "개발", "2026-09-15") is None   # 없는 프젝
    m2 = tracker.milestone_add(c, pid, "오픈", "2026-10-15")
    m1 = tracker.milestone_add(c, pid, "개발", "2026-09-15",
                               start="2026-08-01")
    got = tracker.milestones(c, pid)
    assert [m["label"] for m in got] == ["개발", "오픈"]   # due 순
    assert got[0]["start"] == "2026-08-01"
    assert tracker.milestone_delete(c, pid, m1) is True
    assert tracker.milestone_delete(c, pid, m1) is False   # 멱등 아님(이미 없음)
    assert m2 is not None


def test_person_add_delete_roundtrip(tmp_path):
    c = _conn(tmp_path)
    pid = tracker.project_create(c, "pj", "프젝")
    assert tracker.person_add(c, pid, "", "PO") is None
    assert tracker.person_add(c, 999, "누구", "") is None
    rid = tracker.person_add(c, pid, "정민호", "PO")
    got = tracker.persons(c, pid)
    assert [(p["name"], p["role"]) for p in got] == [("정민호", "PO")]
    assert tracker.person_delete(c, pid, rid) is True
    assert tracker.persons(c, pid) == []


def test_promised_rollup_order_and_done_excluded(tmp_path):
    c = _conn(tmp_path)
    pid = tracker.project_create(c, "pj", "프젝")
    late = tracker.create(c, "늦은 약속", promised="2026-12-01", size="M")
    soon = tracker.create(c, "이른 약속", promised="2026-09-01", size="M")
    done = tracker.create(c, "끝난 약속", promised="2026-08-20", size="M")
    none = tracker.create(c, "약속 없음", size="M")
    for x in (late, soon, done, none):
        tracker.set_issue_projects(c, x, [pid])
    tracker.update(c, done, state="done")
    got = tracker.promised_issues_of_project(c, pid)
    assert [r["id"] for r in got] == [soon, late]


def test_prompt_multi_project_all_blocks(tmp_path, monkeypatch):
    """다중지정 이슈의 발사 프롬프트엔 연결 프로젝트 **전부**의 블록과 key 별
    갱신 지침이 실린다(사용자 결정)."""
    monkeypatch.setattr(tracker, "DB_PATH", str(tmp_path / "t.db"))
    c = tracker.connect()
    p1 = tracker.project_create(c, "alpha", "알파")
    p2 = tracker.project_create(c, "beta", "베타")
    tracker.brief_set(c, p1, "알파 브리프", "", "web")
    tracker.brief_set(c, p2, "베타 브리프", "", "web")
    tracker.milestone_add(c, p2, "오픈", "2026-10-15")
    tracker.person_add(c, p1, "정민호", "PO")
    iid = tracker.create(c, "겹치는 일", size="M")
    tracker.set_issue_projects(c, iid, [p1, p2])
    row = tracker.get(c, iid)
    c.close()
    p = issues.session_prompt(row)
    assert "「알파」" in p and "알파 브리프" in p
    assert "「베타」" in p and "베타 브리프" in p
    assert "담당·이해관계자: 정민호(PO)" in p
    assert "일정: 오픈 ~2026-10-15" in p
    assert "project-brief set alpha" in p
    assert "project-brief set beta" in p
    assert p.index("「알파」") < p.index("관제소 이슈 #")   # 맥락이 앞


def test_migration_single_to_join_once(tmp_path):
    """1차판 issue.project_id → join 이관은 1회만 — 이관 후 연결을 풀어도
    재접속이 연결을 부활시키면 안 된다."""
    import sqlite3
    p = str(tmp_path / "v1.db")
    c = tracker.connect(p)          # 최신 스키마 생성
    pid = tracker.project_create(c, "pj", "프젝")
    iid = tracker.create(c, "이슈", size="M")
    # 1차판 상태 재현: 단일 컬럼에만 연결이 있고 join 은 빈 상태
    c.execute("UPDATE issue SET project_id=? WHERE id=?", (pid, iid))
    c.execute("DELETE FROM issue_project")
    c.commit()
    c.close()
    c = tracker.connect(p)          # 이관 발화
    assert [x["id"] for x in tracker.projects_of_issue(c, iid)] == [pid]
    assert c.execute("SELECT project_id FROM issue WHERE id=?",
                     (iid,)).fetchone()[0] is None      # 원본 소거(멱등의 핵심)
    tracker.set_issue_projects(c, iid, [])              # 사용자가 연결 해제
    c.close()
    c = tracker.connect(p)
    assert tracker.projects_of_issue(c, iid) == []      # 부활하지 않는다
    c.close()


def test_dday_pill_past_today_future(monkeypatch):
    monkeypatch.setattr(tracker, "today_str", lambda: "2026-08-14")
    assert "지남 2일" in projects._dday_pill("2026-08-12")
    assert "D-day" in projects._dday_pill("2026-08-14")
    assert "D-3" in projects._dday_pill("2026-08-17")
    assert projects._dday_pill("이상한값") == ""


def test_detail_renders_new_cards(tmp_path, monkeypatch):
    monkeypatch.setattr(tracker, "DB_PATH", str(tmp_path / "t.db"))
    c = tracker.connect()
    pid = tracker.project_create(c, "pj", "프젝")
    tracker.project_update(c, pid, app_id="inswave")
    # 2099 — 멀지만 tracker.norm_iso_date 의 연도 상한(MAX_YEAR=2100) 안(이슈
    # #780 태스크 8, milestone_add 가 milestone_dates_error 로 같은 상한을
    # 타면서 2999 는 이제 형식 오류로 거절돼 이 테스트가 원래 재려던 렌더를
    # 못 재게 됐다 — 그물이 통과하는 이유가 바뀌지 않게 날짜만 옮긴다).
    tracker.milestone_add(c, pid, "오픈", "2099-10-15")
    tracker.person_add(c, pid, "정민호", "PO")
    iid = tracker.create(c, "약속 일", promised="2999-09-01", size="M")
    tracker.set_issue_projects(c, iid, [pid])
    c.close()
    html = projects.render_project_detail("tok", "pj")
    assert "일정" in html and "오픈" in html
    assert "담당·이해관계자" in html and "정민호" in html
    assert "약속" in html and "약속 일" in html
    assert 'value="inswave"' in html


def test_new_form_pattern_derived_from_server_regex(tmp_path, monkeypatch):
    """폼 pattern 은 PROJECT_KEY_RE 파생 — 따로 적으면 서버만 넓히고 폼이
    제출을 막는 '초록인데 안 되는' 형태가 된다(2차 리뷰 C1, 대문자 key 실사고)."""
    monkeypatch.setattr(tracker, "DB_PATH", str(tmp_path / "t.db"))
    html = projects.render_projects_page("tok")
    assert f'pattern="{tracker.PROJECT_KEY_RE.pattern.strip("^$")}"' in html
    assert 'pattern="[a-z0-9]' not in html


def test_live_milestone_person_roundtrip(live):
    """신규 POST 라우트 4종의 배선(action 문자열·인자 순서)을 do_POST 경유로
    잰다(2차 리뷰 I2 — tracker 레벨 테스트만으론 라우팅 오타가 그물 밖)."""
    _seed_project()
    def post(path, **fields):
        data = urllib.parse.urlencode({"token": "tok", **fields}).encode()
        req = urllib.request.Request(f"{live}{path}", data=data, method="POST")
        try:
            with urllib.request.urlopen(req, timeout=5) as r:
                return r.status
        except urllib.error.HTTPError as e:
            return e.code
    # urllib 은 302 를 추적해 최종 200 이 온다 — 성공 판정은 DB 상태로 한다.
    # 2099(MAX_YEAR=2100 안) — 이슈 #780 태스크 8, 위 test_detail_renders_new_cards
    # 와 같은 이유로 2999 를 옮겼다.
    assert post("/projects/pj/milestone", label="오픈", due="2099-10-15") == 200
    assert post("/projects/pj/person", name="정민호", role="PO") == 200
    c = tracker.connect()
    pid = tracker.project_get(c, "pj")["id"]
    ms = tracker.milestones(c, pid)
    ppl = tracker.persons(c, pid)
    c.close()
    assert [m["label"] for m in ms] == ["오픈"]
    assert [(p["name"], p["role"]) for p in ppl] == [("정민호", "PO")]
    assert post("/projects/pj/milestone/delete", mid=str(ms[0]["id"])) == 200
    assert post("/projects/pj/person/delete", pid=str(ppl[0]["id"])) == 200
    c = tracker.connect()
    assert tracker.milestones(c, pid) == [] and tracker.persons(c, pid) == []
    c.close()


def test_handle_update_project_ids_replace_and_clear(tmp_path, monkeypatch):
    """편집 폼의 project_ids 배선 — 교체·전체 해제(체크 0개=그룹 부재)가
    핸들러를 통해 실제로 join 에 닿는다(2차 리뷰 I2)."""
    monkeypatch.setattr(tracker, "DB_PATH", str(tmp_path / "t.db"))
    c = tracker.connect()
    p1 = tracker.project_create(c, "pj-a", "가")
    p2 = tracker.project_create(c, "pj-b", "나")
    iid = tracker.create(c, "일", size="M")
    tracker.set_issue_projects(c, iid, [p1])
    c.close()
    base = {"title": ["일"], "body": [""], "state": ["open"], "prio": ["normal"],
            "tags": [""], "due": [""], "today_on": [""], "kind": ["normal"],
            "requester": [""], "channel": [""], "promised": [""], "size": [""]}
    code, _b, loc = issues.handle_update(
        iid, {**base, "project_ids": [str(p1), str(p2)]})
    assert (code, loc) == (200, "/issues")
    c = tracker.connect()
    assert {p["id"] for p in tracker.projects_of_issue(c, iid)} == {p1, p2}
    c.close()
    code, _b, loc = issues.handle_update(iid, base)      # 체크 전부 해제
    assert (code, loc) == (200, "/issues")
    c = tracker.connect()
    assert tracker.projects_of_issue(c, iid) == []
    c.close()
    # 조작 폼은 302 가 아니라 경고 화면(연결은 그대로)
    code, body, loc = issues.handle_update(
        iid, {**base, "project_ids": ["999"]})
    assert code == 200 and loc == "" and "프로젝트 연결" in body


def test_connect_is_readonly_after_migration_settles(tmp_path):
    """정착 상태의 connect 는 이관문을 실행하지 않는다(2차 리뷰 I1) — 가드를
    지우면 매 connect 가 writer 가 되어 다른 쓰기 트랜잭션과 부딪힌다."""
    import sqlite3 as _sq
    p = str(tmp_path / "t.db")
    c = tracker.connect(p)
    c.close()
    blocker = _sq.connect(p)
    blocker.execute("BEGIN IMMEDIATE")            # write lock 을 쥔다
    old = tracker.BUSY_TIMEOUT_SEC
    tracker.BUSY_TIMEOUT_SEC = 1
    try:
        c = tracker.connect(p)                    # 읽기 전용이면 성공해야 한다
        c.close()
    finally:
        tracker.BUSY_TIMEOUT_SEC = old
        blocker.rollback()
        blocker.close()


# ------------------------------------------------- 3차: 프로젝트 삭제

def test_project_delete_cascades_but_keeps_issues(tmp_path):
    """삭제는 판본·일정·담당자·연결까지, **이슈 행은 남는다**."""
    c = _conn(tmp_path)
    pid = tracker.project_create(c, "pj", "프젝")
    other = tracker.project_create(c, "keep", "남는 쪽")
    tracker.brief_set(c, pid, "브리프", "", "web")
    # 2099(MAX_YEAR=2100 안) — 이슈 #780 태스크 8, test_detail_renders_new_cards
    # 와 같은 이유로 2999 를 옮겼다.
    tracker.milestone_add(c, pid, "오픈", "2099-01-01")
    tracker.person_add(c, pid, "누구", "PO")
    iid = tracker.create(c, "이슈", size="M")
    tracker.set_issue_projects(c, iid, [pid, other])
    assert tracker.project_delete(c, pid) is True
    assert tracker.project_get(c, "pj") is None
    assert tracker.get(c, iid)["title"] == "이슈"                 # 이슈는 남음
    assert [p["key"] for p in tracker.projects_of_issue(c, iid)] == ["keep"]
    for table in ("project_rev", "project_milestone", "project_person"):
        assert c.execute(f"SELECT COUNT(*) FROM {table} WHERE project_id=?",
                         (pid,)).fetchone()[0] == 0
    assert tracker.project_delete(c, pid) is False                # 이미 없음


def test_live_project_delete_roundtrip(live):
    """do_POST 경유 — 라우팅·토큰·confirm 이후 실제 삭제. 무토큰은 403 에
    아무것도 안 지워진다."""
    _seed_project("지울 브리프")
    data = urllib.parse.urlencode({}).encode()
    req = urllib.request.Request(f"{live}/projects/pj/delete", data=data,
                                 method="POST")
    try:
        urllib.request.urlopen(req, timeout=5)
        code = 200
    except urllib.error.HTTPError as e:
        code = e.code
    assert code == 403
    c = tracker.connect()
    assert tracker.project_get(c, "pj") is not None
    c.close()
    data = urllib.parse.urlencode({"token": "tok"}).encode()
    req = urllib.request.Request(f"{live}/projects/pj/delete", data=data,
                                 method="POST")
    with urllib.request.urlopen(req, timeout=5) as r:
        assert r.status == 200            # 302 → /projects 추적
    c = tracker.connect()
    assert tracker.project_get(c, "pj") is None
    c.close()


def test_detail_has_delete_form(tmp_path, monkeypatch):
    monkeypatch.setattr(tracker, "DB_PATH", str(tmp_path / "t.db"))
    c = tracker.connect()
    tracker.project_create(c, "pj", "프젝")
    c.close()
    html = projects.render_project_detail("tok", "pj")
    assert '/projects/pj/delete' in html
    assert "되돌릴 수 없습니다" in html


def test_first_line_is_plain_text():
    """발사 프롬프트에 싣는 브리프 한 줄에 `**`·백틱이 원문 그대로 보였다(이슈 #695 E). 첫 물리 줄이지 문단이 아니다."""
    assert projects._first_line("# 2026-08-18\n- **ESQ** `mcp` [문서](http://x) 트랙\n둘째 줄") == "ESQ mcp 문서 트랙"
    assert projects._first_line("평범한 줄") == "평범한 줄"


# ── 목록의 두 줄 행과 마지막 활동 순(이슈 #2309 판단 13) ──────────────────

@pytest.fixture
def db(tmp_path, monkeypatch):
    monkeypatch.setattr(tracker, "DB_PATH", str(tmp_path / "t.db"))
    c = tracker.connect()
    yield c
    c.close()


def _log_at(c, iid, at):
    """이슈 기록을 `at` 한 줄로 — 만들 때 선 기록이 시험 날짜를 덮지 않게 걷는다."""
    c.execute("DELETE FROM issue_log WHERE issue_id=?", (iid,))
    c.execute("INSERT INTO issue_log(issue_id,at,text) VALUES(?,?,'기록')", (iid, at))
    c.commit()


def _proj(c, key, created="2026-01-02T09:00:00", log="", rev="", name="", **kw):
    """프로젝트 하나 — 만든 때, 달린 이슈 기록 때, 브리프 고친 때를 준 대로 세운다."""
    pid = tracker.project_create(c, key, name or f"이름 {key}")
    if rev:
        assert tracker.brief_set(c, pid, "브리프")
        c.execute("UPDATE project_rev SET at=? WHERE project_id=?", (rev, pid))
    if log:
        iid = tracker.create(c, f"{key} 일", size="M")
        assert tracker.set_issue_projects(c, iid, [pid])
        _log_at(c, iid, log)
    if kw:
        assert tracker.project_update(c, pid, **kw)
    c.execute("UPDATE project SET created=? WHERE id=?", (created, pid))
    c.commit()
    return pid


def _rows(html):
    """{키: 행 안쪽} — 행은 통째로 상세 링크 하나다. 차례는 화면 차례."""
    return dict(re.findall(r'<a class="row" href="/projects/([^"]+)">(.*?)</a>', html, re.S))


def _tail(html, key):
    return re.search(r'<div class="row-detail"[^>]*>([^<]*)</div>', _rows(html)[key]).group(1)


def test_overview_orders_by_last_activity(db):
    """활동은 이슈 기록과 브리프 고침 가운데 늦은 것, 둘 다 없으면 만든 때다."""
    _proj(db, "made", created="2026-03-05T09:00:00")
    _proj(db, "log-late", log="2026-03-07T09:00:00", rev="2026-03-01T09:00:00")
    _proj(db, "rev-late", log="2026-03-02T09:00:00", rev="2026-03-06T09:00:00")
    _proj(db, "log-only", log="2026-03-04T09:00:00")
    _proj(db, "rev-only", rev="2026-03-03T09:00:00")
    _proj(db, "paused", log="2026-03-08T09:00:00", state="paused")      # 쉬는 중도 활동 순에 섞인다
    assert [(r["key"], r["active_at"][5:10]) for r in tracker.project_overview(db)] == [
        ("paused", "03-08"), ("log-late", "03-07"), ("rev-late", "03-06"), ("made", "03-05"),
        ("log-only", "03-04"), ("rev-only", "03-03")]
    html = projects.render_projects_page("tok")
    assert list(_rows(html)) == ["paused", "log-late", "rev-late", "made", "log-only", "rev-only"]
    assert _tail(html, "rev-late") == "rev-late · 이슈 1 · 열린 1 · 활동 03-06"


def test_overview_counts_like_project_list(db):
    """조각은 이슈 수에도 활동에도 안 든다. 이슈와 브리프 판이 여럿이어도 서로 곱해지지 않는다."""
    pid = _proj(db, "pj", rev="2026-03-01T09:00:00")
    assert tracker.brief_set(db, pid, "둘째 판")
    db.execute("UPDATE project_rev SET at='2026-03-01T09:00:00'")
    ids = [tracker.create(db, f"일 {n}", size="M") for n in range(3)]
    idea = tracker.create(db, "조각", kind="idea")
    for i in (*ids, idea):
        assert tracker.set_issue_projects(db, i, [pid])
        _log_at(db, i, "2026-03-02T09:00:00")
    tracker.update(db, ids[0], state="done")
    _log_at(db, ids[0], "2026-03-04T09:00:00")      # 끝난 이슈의 기록도 활동이다
    _log_at(db, idea, "2026-03-09T09:00:00")
    row, = tracker.project_overview(db)
    assert (row["issue_count"], row["open_count"], row["active_at"]) == (3, 2, "2026-03-04T09:00:00")
    assert row["open_count"] == tracker.project_list(db)[0]["open_count"]


def test_overview_is_one_statement_that_reads_logs_by_index(db):
    """기록 표는 크다 — 훑지 않고 달린 이슈마다 색인으로 찾는다."""
    seen = []
    db.set_trace_callback(seen.append)
    tracker.project_overview(db)
    db.set_trace_callback(None)
    assert len(seen) == 1
    plan = [r["detail"] for r in db.execute("EXPLAIN QUERY PLAN " + seen[0])]
    assert any("idx_log_issue" in d for d in plan), plan
    assert not any(re.search(r"SCAN (l|issue_log|i|issue)\b", d) for d in plan), plan


def test_row_tail_parts(db, monkeypatch):
    monkeypatch.setattr(tracker, "today_str", lambda: "2026-03-10")
    bare = _proj(db, "bare", created="2026-03-01T09:00:00")
    full = _proj(db, "full", log="2026-03-09T09:00:00", rev="2026-03-01T09:00:00", app_id="app-x", branch="develop")
    shut = _proj(db, "shut", log="2026-03-08T09:00:00", rev="2026-03-01T09:00:00")
    db.execute("UPDATE issue SET state='done' WHERE id IN (SELECT issue_id FROM issue_project WHERE project_id=?)", (shut,))
    db.commit()
    for pid, label, due in ((full, "지난 것", "2026-03-01"), (full, "나중", "2026-04-20"), (full, "오픈", "2026-03-20"),
                            (bare, "지난 것", "2026-03-01")):
        assert tracker.milestone_add(db, pid, label, due)
    html = projects.render_projects_page("tok")
    assert _tail(html, "full") == "full · 이슈 1 · 열린 1 · 활동 03-09 · 오픈 03-20 D-10"
    assert _tail(html, "bare") == "bare · 이슈 0 · 활동 03-01 · 브리프 없음"      # 열린 0 과 지난 일정은 안 쓴다
    assert _tail(html, "shut") == "shut · 이슈 1 · 활동 03-08"
    assert "app-x" not in html and "⎇" not in html


def test_row_state_only_when_not_active(db):
    _proj(db, "on-1", log="2026-03-09T09:00:00")
    _proj(db, "rest", log="2026-03-08T09:00:00", state="paused", maint=1, name="쉬는 <것>")
    rows = _rows(projects.render_projects_page("tok"))
    assert "pill" not in rows["on-1"] and "folder_open" in rows["on-1"]
    assert "쉬는 중" in rows["rest"] and "유지보수" in rows["rest"] and "쉬는 &lt;것&gt;" in rows["rest"]


def _new_fold(html):
    i = html.index('<details class="pj-new"')
    return html[i:html.index("</details>", i)]


def test_list_head_holds_the_new_form(db):
    """「새 프로젝트」는 카드 머리 단추다 — 누르면 행 위에 폼이 펴진다. 프로젝트가 없어도 선다."""
    html = projects.render_projects_page("tok")
    fold = _new_fold(html)
    assert html.index(fold) < html.index("아직 프로젝트가 없다")
    assert re.search(r'^<details [^>]*><summary class="btn sm ghost"', fold)
    assert not re.search(r"^<details[^>]* open\b", fold)
    assert all(x in fold for x in ('action="/projects/new"', 'name="key"', 'name="name"', 'name="token"'))
    assert html.count('action="/projects/new"') == 1
    _proj(db, "pj", log="2026-03-09T09:00:00")
    _proj(db, "p2", log="2026-03-08T09:00:00")
    _proj(db, "gone", log="2026-03-07T09:00:00", state="done")
    html = projects.render_projects_page("tok")
    assert '<span class="card-title">프로젝트 2 · 마지막 활동 순</span>' in html
    assert html.index(_new_fold(html)) < html.index('href="/projects/pj"')
    closed = html[html.index('<details class="card pj-list" data-keep-tab="closed">'):]
    assert "종결 1건" in closed and list(_rows(closed)) == ["gone"]
    assert _tail(closed, "gone") == "gone · 이슈 1 · 열린 1 · 활동 03-07 · 브리프 없음"
    assert "종결" in _rows(closed)["gone"]


def test_create_error_returns_the_list_with_the_form_open(db):
    """못 만들면 까닭과 함께 친 글이 든 폼이 펴진 목록으로 돌아온다 — 접힌 폼을 다시 펴서 처음부터 치지 않게."""
    _proj(db, "dup", log="2026-03-09T09:00:00")
    code, html, loc = projects.handle_create({"token": ["tok"], "key": ["dup"], "name": ['새 "것"']})
    assert (code, loc) == (200, "") and "만들지 못했다" in html
    fold = _new_fold(html)
    assert re.search(r"^<details[^>]* open\b", fold)
    assert 'value="dup"' in fold and 'value="새 &quot;것&quot;"' in fold and 'value="tok"' in fold
    assert list(_rows(html)) == ["dup"]
    assert projects.handle_create({"key": ["new-1"], "name": ["새 것"]})[2] == "/projects/new-1"


# ── 상세의 빈 절은 한 줄 접이(이슈 #2309 판단 12) ─────────────────────────

_ACTIONS = {"ms": "/projects/pj/milestone", "pp": "/projects/pj/person", "file": "/projects/pj/file"}


def _detail(db, *filled):
    pid = tracker.project_create(db, "pj", "프젝")
    if "ms" in filled:
        tracker.milestone_add(db, pid, "오픈", "2099-10-15")
    if "pp" in filled:
        tracker.person_add(db, pid, "정민호", "PO")
    if "file" in filled:
        tracker.add_project_file(db, pid, "안.pdf", 10, "")
    return projects.render_project_detail("tok", "pj")


def _folds(html):
    """{펼침 이름: 접이 조각} — 세 절의 폼 접이."""
    return {m.group(1): m.group(0) for m in re.finditer(
        r'<details[^>]* data-keep-tab="((?:ms|pp|file)-[^"]+)"[^>]*>.*?</form></details>', html, re.S)}


def _label(fold):
    """접이 머리의 보이는 글(아이콘 이름은 뺀다)."""
    head = re.sub(r'<span class="msr[^>]*>[^<]*</span>', "", fold[:fold.index("</summary>")])
    return " ".join(re.sub(r"<[^>]+>", "", head).split())


def test_empty_sections_are_lines_in_one_card(db):
    html = _detail(db)
    i = html.index('<div class="card nolist">')
    folds = _folds(html[i:html.index('<div class="card', i + 5)])
    assert {k: _label(f) for k, f in folds.items()} == {
        "ms-none": "일정 없음 · 추가", "pp-none": "담당·이해관계자 없음 · 추가", "file-none": "첨부 없음 · 추가"}
    assert list(folds) == ["ms-none", "pp-none", "file-none"]
    for (k, action), ic in zip(_ACTIONS.items(), ("event", "people", "attach_file")):
        f = folds[f"{k}-none"]
        assert f.count(f'action="{action}"') == 1 and 'name="token"' in f and f">{ic}</span>" in f
        assert not re.search(r"^<details[^>]* open\b", f)
        assert html.count(f'action="{action}"') == 1
    assert "data-rows" not in html.split("<body", 1)[1].split("<script", 1)[0]


@pytest.mark.parametrize("filled, cards", [
    (("ms",), [["pp-none", "file-none"]]),
    (("pp",), [["ms-none"], ["file-none"]]),
    (("ms", "file"), [["pp-none"]]),
    (("ms", "pp", "file"), []),
])
def test_neighbouring_empty_sections_share_a_card(db, filled, cards):
    """찬 절은 제 카드에 행과 접힌 추가 폼을 갖고, 빈 절은 이웃끼리만 모인다. 절의 차례는 그대로다."""
    html = _detail(db, *filled)
    assert [re.findall(r'data-keep-tab="([^"]+)"', part) for part in re.split(r'(?=<div class="card)', html)
            if part.startswith('<div class="card nolist">')] == cards
    folds = _folds(html)
    assert list(folds) == [f"{k}-add" if k in filled else f"{k}-none" for k in _ACTIONS]
    for k in filled:
        f = folds[f"{k}-add"]
        assert f.startswith('<details class="fold-inline"') and f'action="{_ACTIONS[k]}"' in f
        assert _label(f) == {"ms": "일정 추가", "pp": "담당 추가", "file": "파일 올리기"}[k]
        assert not re.search(r"^<details[^>]* open\b", f)
    assert ('<div class="card" data-rows>' in html) == ("ms" in filled)


def test_first_item_moves_the_form_to_another_keep_name(db):
    """빈 접이를 펴서 첫 항목을 넣고 돌아오면 추가 폼은 다른 이름이라 접힌 채 선다."""
    before = set(_folds(_detail(db)))
    tracker.milestone_add(db, tracker.project_get(db, "pj")["id"], "오픈", "2099-10-15")
    after = set(_folds(projects.render_project_detail("tok", "pj")))
    assert before - after == {"ms-none"} and after - before == {"ms-add"}


# ── 브리프의 이슈 참조 링크(이슈 #715 작업 6) ───────────────────────────
#
# 프로젝트 브리프는 「#N 는 닫았다」 류가 가장 많이 사는 자유 문장이다.
# **편집 textarea 안은 건드리지 않는다** — 거기에 앵커를 넣으면 다음 저장이
# 마크업째 브리프에 박힌다.

def test_brief_view_links_existing_refs(tmp_path, monkeypatch):
    monkeypatch.setattr(tracker, "DB_PATH", str(tmp_path / "t.db"))
    c = tracker.connect()
    iid = tracker.create(c, "기준", size="M")
    gone = iid + 9999
    pid = tracker.project_create(c, "proj-a", "프로젝트 가")
    tracker.brief_set(c, pid, f"- #{iid} 는 닫았다\n- #{gone} 는 없다\n",
                      note=f"#{iid} 반영", author="t")
    c.commit()
    c.close()
    html = projects.render_project_detail("tok", "proj-a")
    assert f'<a href="/issues/{iid}">#{iid}</a>' in html
    assert f"/issues/{gone}" not in html


def test_brief_textarea_keeps_raw_text(tmp_path, monkeypatch):
    """편집 칸은 원문 그대로 — 앵커가 들어가면 저장이 마크업을 굳힌다."""
    monkeypatch.setattr(tracker, "DB_PATH", str(tmp_path / "t.db"))
    c = tracker.connect()
    iid = tracker.create(c, "기준", size="M")
    pid = tracker.project_create(c, "proj-a", "프로젝트 가")
    tracker.brief_set(c, pid, f"- #{iid} 는 닫았다\n", note="", author="t")
    c.commit()
    c.close()
    html = projects.render_project_detail("tok", "proj-a")
    ta = html[html.index('<textarea name="brief"'):]
    ta = ta[:ta.index("</textarea>")]
    assert "<a href=" not in ta
    assert f"#{iid}" in ta


# ── 「고객과 프로젝트」 목록, 상세의 고객, 편집 폼(이슈 #20796) ──────────────────────

import customer
import customer_log
import plugin_registry


class _Sites:
    """납품 제공자 대역."""

    def __init__(self, *got):
        self.got = [{"site": site, "key": at, "at": at, "tag": "v1", "title": "판", "sent": True, "withdrawn": False, "url": "/x"}
                    for site, at in got]

    def rows(self):
        return self.got


@pytest.fixture
def bare(monkeypatch):
    for name in ("meeting_sheet", "customer_mail", "customer_event", "deliveries"):
        monkeypatch.delitem(plugin_registry.PROVIDERS, name, raising=False)


def _card(html, title):
    """그 머리를 단 카드 하나의 글."""
    cards = re.findall(r'<(?:div|details) class="card[^"]*".*?(?=<(?:div|details) class="card|\Z)', html, re.S)
    return next((c for c in cards if title in c.split("</summary>")[0].split('<div class="rows">')[0]), "")


def test_list_without_names_is_the_old_list_under_one_sentence(db, bare):
    _proj(db, "gaon-wms", name="가온물산 창고 단말")
    html = projects.render_projects_page("tok")
    assert "고객 이름을 적으면 그 이름이 든 회의록, 이슈, 메일이 한 화면에 모인다." in html and "고객 더하기" in html
    assert "프로젝트 1 · 마지막 활동 순" in html and list(_rows(html)) == ["gaon-wms"]
    assert "고객이 없는 프로젝트" not in html and 'data-cu-site="' not in html
    assert re.search(r"<title>[^<]*고객과 프로젝트", html)


def test_list_puts_customers_first_then_sites_projects_closed(db, bare, monkeypatch):
    cid = customer.save(db, 0, "가온물산", ["가온"])
    customer.save(db, 0, "마루운수", [])
    _proj(db, "gaon-wms", name="가온물산 창고 단말")
    _proj(db, "shell", name="현장 단말 공통 틀")
    _proj(db, "maru-old", name="마루운수 옛 배차", state="done")
    iid = tracker.create(db, "가온물산 수량표", size="S")
    monkeypatch.setitem(plugin_registry.PROVIDERS, "deliveries", _Sites(("srn-app", "2026-01-03"), ("srn-app", "2026-01-09")))
    html = projects.render_projects_page("tok")
    assert html.index(f'href="/customers/{cid}"') < html.index("고객을 안 정한 납품 사이트 <span data-cu-left>1</span>") < html.index("고객이 없는 프로젝트")
    assert list(_rows(html)) == ["shell", "maru-old"] and "종결 1건" in html
    assert re.search(rf'href="/customers/{cid}".*?안 끝났다 1', html, re.S) and iid
    assert 'data-cu-site="srn-app"' in html and "납품 2건 · 마지막 " in html and "1월 9일" in html
    assert 'data-kind="site" data-key="srn-app"' in html
    assert "없다</" not in _card(html, ">고객<")


def test_list_says_what_it_could_not_read(db, bare, monkeypatch):
    customer.save(db, 0, "가온물산", [])

    class Broke:
        def titles(self):
            raise OSError("x")

        def rows(self):
            raise RuntimeError("edge 저장소를 못 읽는다")
    monkeypatch.setitem(plugin_registry.PROVIDERS, "meeting_sheet", Broke())
    monkeypatch.setitem(plugin_registry.PROVIDERS, "deliveries", Broke())
    html = projects.render_projects_page("tok")
    assert "회의록을 못 읽었다" in html and "납품 기록을 못 읽었다" in html and "고객을 안 정한 납품 사이트" not in html


def test_list_survives_a_broken_name_table(db, bare, monkeypatch):
    _proj(db, "shell")

    def boom(*a, **k):
        raise sqlite3.OperationalError("no such table")
    monkeypatch.setattr(customer_log, "overview", boom)
    html = projects.render_projects_page("tok")
    assert "고객 기록을 못 읽었다" in html and list(_rows(html)) == ["shell"]


def _sel(html):
    body = re.search(r'<select name="customer">(.*?)</select>', html, re.S)
    return body and re.findall(r'<option value="([^"]*)"( selected)?>([^<]*)</option>', body[1])


def test_detail_links_its_customer_and_edit_form_picks_one(db, bare):
    gaon = customer.save(db, 0, "가온물산", [])
    maru = customer.save(db, 0, "마루운수", [])
    _proj(db, "gaon-wms", name="가온물산 창고 단말")
    _proj(db, "both", name="가온물산 마루운수 공용")
    html = projects.render_project_detail("tok", "gaon-wms")
    assert re.search(rf'고객 <a[^>]*href="/customers/{gaon}">가온물산</a>', html)
    assert _sel(html) == [("", " selected", "이름으로 정함(가온물산)"), ("0", "", "고객이 없다"),
                          (str(gaon), "", "가온물산"), (str(maru), "", "마루운수")]
    both = projects.render_project_detail("tok", "both")
    assert "/customers/" not in both and _sel(both)[0][2] == "이름으로 정함"


def test_edit_form_has_no_customer_field_without_names(db, bare):
    _proj(db, "shell")
    assert _sel(projects.render_project_detail("tok", "shell")) is None


def _save_form(key, **over):
    return {k: [v] for k, v in {"name": "가온물산 창고 단말", "state": "active", "brief": "", "token": "tok", **over}.items()}


def _fix(db):
    return [tuple(r) for r in db.execute("SELECT key, customer_id, was FROM customer_fix WHERE kind='project'")]


def test_edit_saves_the_picked_customer(db, bare):
    gaon = customer.save(db, 0, "가온물산", [])
    maru = customer.save(db, 0, "마루운수", [])
    _proj(db, "gaon-wms", name="가온물산 창고 단말")
    assert projects.handle_edit("gaon-wms", _save_form("gaon-wms", customer=""))[2] and _fix(db) == []
    projects.handle_edit("gaon-wms", _save_form("gaon-wms", customer=str(maru)))
    assert _fix(db) == [("gaon-wms", maru, 0)]
    projects.handle_edit("gaon-wms", _save_form("gaon-wms", customer=""))
    assert _fix(db) == []
    projects.handle_edit("gaon-wms", _save_form("gaon-wms", customer="0"))
    assert _fix(db) == [("gaon-wms", 0, gaon)]                              # 빠진 고객의 「뺀 기록」에 선다
    projects.handle_edit("gaon-wms", _save_form("gaon-wms", customer="0"))
    assert _fix(db) == [("gaon-wms", 0, gaon)]                              # 같은 값을 다시 저장해도 빠진 고객이 남는다
    projects.handle_edit("gaon-wms", _save_form("gaon-wms"))               # 칸이 없는 저장(고객이 없던 화면)은 그대로 둔다
    assert _fix(db) == [("gaon-wms", 0, gaon)]
    projects.handle_edit("gaon-wms", _save_form("gaon-wms", customer="999"))
    assert _fix(db) == [("gaon-wms", 0, gaon)]


def test_refused_edit_keeps_the_picked_customer_and_writes_nothing(db, bare):
    customer.save(db, 0, "가온물산", [])
    maru = customer.save(db, 0, "마루운수", [])
    _proj(db, "gaon-wms", name="가온물산 창고 단말")
    code, html, _go = projects.handle_edit("gaon-wms", _save_form("gaon-wms", customer=str(maru), support_url="ftp://x"))
    assert code == 200 and (str(maru), " selected", "마루운수") in _sel(html) and _fix(db) == []


def test_edit_leaves_an_untouched_customer_alone_when_it_changed_meanwhile(db, bare):
    gaon = customer.save(db, 0, "가온물산", [])
    maru = customer.save(db, 0, "마루운수", [])
    _proj(db, "gaon-wms", name="가온물산 창고 단말")
    html = projects.render_project_detail("tok", "gaon-wms")
    assert 'name="customer_was" value=""' in html
    customer.fix(db, "project", "gaon-wms", maru)                           # 폼을 그린 뒤 고객 화면에서 옮겼다
    projects.handle_edit("gaon-wms", _save_form("gaon-wms", customer="", customer_was=""))
    assert _fix(db) == [("gaon-wms", maru, 0)]
    projects.handle_edit("gaon-wms", _save_form("gaon-wms", customer=str(gaon), customer_was=""))
    assert _fix(db) == []                                                   # 사람이 바꾼 것은 적는다(이름이 정하는 고객)


@pytest.mark.parametrize("over", [{"support_url": "ftp://x"}, {"brief": "가" * (tracker.MAX_BRIEF_CHARS + 1)}])
def test_refused_edit_carries_what_the_form_was_drawn_with(db, bare, over):
    customer.save(db, 0, "가온물산", [])
    maru = customer.save(db, 0, "마루운수", [])
    _proj(db, "gaon-wms", name="가온물산 창고 단말")
    html = projects.handle_edit("gaon-wms", _save_form("gaon-wms", customer=str(maru), customer_was="", **over))[1]
    assert (str(maru), " selected", "마루운수") in _sel(html) and 'name="customer_was" value=""' in html
    customer.fix(db, "project", "gaon-wms", maru)                           # 안 바꾼 거절은 지금 값을 다시 싣는다
    customer.fix(db, "project", "gaon-wms", 0)
    html = projects.handle_edit("gaon-wms", _save_form("gaon-wms", customer="", customer_was="", **over))[1]
    assert ("0", " selected", "고객이 없다") in _sel(html) and 'name="customer_was" value="0"' in html


def test_list_does_not_call_an_unreadable_mail_row_a_failed_fetch(db, bare, monkeypatch):
    cid = customer.save(db, 0, "가온물산", [])
    with db:
        db.execute("INSERT INTO customer_mail (customer_id, at, err, names, days, rows) VALUES (?,?,?,?,?,?)",
                   (cid, "2026-12-29T10:00:00", "", "[]", 90, "{깨짐"))

    class Mail:
        def available(self):
            return True
    monkeypatch.setitem(plugin_registry.PROVIDERS, "customer_mail", Mail())
    html = projects.render_projects_page("tok")
    assert "메일을 확인하지 못했다" in html and "메일을 못 받았다" not in html


def test_add_customer_is_the_shared_name_form(db, bare):
    """「고객 더하기」는 고객 화면의 이름 폼 하나다 — 이름표가 비어도, 지난번 이야기가 있어도 이 화면에서 더한다."""
    html = projects.render_projects_page("tok")
    assert html.count("data-pm-name data-draft=") == 1 and 'name="cid" value="0"' in html and "wdNameForm" in html
    assert 'data-fab-pact="pj-cust"' in html and "/assist/meet?tab=names" not in html


def test_brief_and_index_text_do_not_name_the_customer(db, bare):
    customer.save(db, 0, "가온물산", [])
    _proj(db, "gaon-wms", name="창고 단말")
    customer.fix(db, "project", "gaon-wms", 1)
    assert "가온물산" not in projects.index_text()[1] and "가온물산" not in projects.brief_text("gaon-wms")[1]
