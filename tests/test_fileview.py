"""`/f/<자리>/<경로>` 파일 보기(이슈 #1409 T7, 설계 4.7·9.3, UX 결정 39).

허용 자리 밖을 가리키는 것(`..`, 인코딩한 `..`, 심볼릭 링크)은 403, 모르는 자리·팀 모드는 404, 팀 모드는 로그인 게이트
안이다. 진짜 소켓의 콘솔을 지나가며 잰다 — 렌더 함수만 부르면 `do_GET` 의 경로 해석을 한 줄도 안 지난다.
"""
import os
import socket

import pytest

import config
import fileview
from helpers import LiveConsole


@pytest.fixture
def place(tmp_path, monkeypatch):
    """허용 자리 `p` 하나와 그 밖의 비밀 파일. 자리 안에는 글 파일·이진·영상과 밖을 가리키는 링크 둘."""
    root = tmp_path / "place"
    out = tmp_path / "outside"
    (root / "sub").mkdir(parents=True)
    out.mkdir()
    (out / "secret.txt").write_text("SECRET-OUTSIDE\n", encoding="utf-8")
    (root / "note.md").write_text("# 제목\n둘째 줄 <b>굵게</b>\n", encoding="utf-8")
    (root / "sub" / "a.py").write_text("def f():\n    return 1\n", encoding="utf-8")
    (root / "blob.bin").write_bytes(b"\x00\x01\x02binary")
    (root / "clip.mp4").write_bytes(b"\x00\x00\x00\x18ftypmp42")
    (root / "link-out.txt").symlink_to(out / "secret.txt")
    (root / "dir-out").symlink_to(out)
    (root / "link-in.txt").symlink_to(root / "note.md")
    monkeypatch.setattr(config, "SEARCH_PLACES", {"p": str(root)})
    return root


def _get(lc, path):
    status, headers, body = lc.request("GET", path)
    return status, headers, body


# ── 403: 허용 자리 밖 ───────────────────────────────────────────────────────

def test_dotdot_is_403(place):
    with LiveConsole() as lc:
        for path in ("/f/p/../outside/secret.txt", "/f/p/sub/../../outside/secret.txt",
                     "/f/p/sub/../note.md", "/f/p/./note.md", "/f/p/sub//a.py"):
            status, _h, body = _get(lc, path)
            assert status == 403, path
            assert "SECRET-OUTSIDE" not in body, path


def test_encoded_traversal_is_403(place):
    with LiveConsole() as lc:
        for path in ("/f/p/%2e%2e/outside/secret.txt", "/f/p/%2E%2E%2Foutside%2Fsecret.txt",
                     "/f/p/sub/..%2f..%2foutside/secret.txt", "/f/p/%2e/note.md"):
            status, _h, body = _get(lc, path)
            assert status == 403, path
            assert "SECRET-OUTSIDE" not in body, path


def test_symlink_out_of_place_is_403(place):
    with LiveConsole() as lc:
        for path in ("/f/p/link-out.txt", "/f/p/dir-out/secret.txt",
                     # 자리 안을 가리키는 링크도 막는다 — 경로의 어느 조각도 링크가 아니어야 한다
                     "/f/p/link-in.txt"):
            status, _h, body = _get(lc, path)
            assert status == 403, path
            assert "SECRET-OUTSIDE" not in body, path


def test_place_root_symlink_is_followed_once(tmp_path, monkeypatch):
    """자리 자체가 링크인 것(`~/Documents` → 다른 디스크)은 그 자리의 뜻이다 — 뿌리는 풀고 그 아래만 잰다."""
    real = tmp_path / "real"
    real.mkdir()
    (real / "x.txt").write_text("hello\n", encoding="utf-8")
    (tmp_path / "alias").symlink_to(real)
    monkeypatch.setattr(config, "SEARCH_PLACES", {"p": str(tmp_path / "alias")})
    assert fileview.resolve("p", "x.txt") == (200, os.path.join(str(real), "x.txt"))


def test_resolve_under_blocks_escape(place, tmp_path):
    """임의 뿌리 판(`resolve_under`, 이슈 #20059 판 2 — `/show/` 가 쓴다)도 같은 세 겹이다."""
    (place / "sub" / "a.env").write_text("SECRET=1\n", encoding="utf-8")
    root = str(place)
    assert fileview.resolve_under(root, ["..", "outside", "secret.txt"])[0] == 403
    assert fileview.resolve_under(root, ["dir-out", "secret.txt"]) == (403, None)
    assert fileview.resolve_under(root, ["link-in.txt"]) == (403, None)
    assert fileview.resolve_under(root, ["sub", "a.env"]) == (404, None)
    assert fileview.resolve_under(root, []) == (404, None)
    assert fileview.resolve_under(root, ["sub", "a.py"]) == (200, os.path.join(os.path.realpath(root), "sub", "a.py"))


# ── 404: 모르는 자리·없는 것·팀 모드 ─────────────────────────────────────────

def test_unknown_place_404(place):
    with LiveConsole() as lc:
        for path in ("/f/nope/note.md", "/f/p/missing.txt", "/f/p/sub", "/f/p/", "/f/p", "/f/"):
            assert _get(lc, path)[0] == 404, path
        # 자리 이름에 `..` 를 넣어도 자리 표 밖 이름이라 404 다(경로가 아니라 표의 열쇠다)
        assert _get(lc, "/f/../etc/passwd")[0] in (403, 404)


def test_fifo_is_not_opened(place):
    """정규 파일이 아니면 열지 않는다 — FIFO 를 열면 요청 스레드가 영영 선다."""
    os.mkfifo(place / "pipe")
    assert fileview.resolve("p", "pipe")[0] == 404


# ── 200: 글은 뷰어, 그 밖은 내려받기 ──────────────────────────────────────────

def test_text_renders_binary_downloads(place):
    with LiveConsole() as lc:
        status, h, body = _get(lc, "/f/p/note.md")
        assert status == 200 and h["content-type"].startswith("text/html")
        assert 'id="L2"' in body and "&lt;b&gt;" in body and "<b>굵게" not in body
        assert "note.md" in body

        status, h, body = _get(lc, "/f/p/sub/a.py")
        assert status == 200 and 'id="L1"' in body

        status, h, _body = _get(lc, "/f/p/blob.bin")
        assert status == 200
        assert h["content-type"] == "application/octet-stream"
        assert h["content-disposition"].startswith("attachment;")
        assert h["x-content-type-options"] == "nosniff"

        status, h, _body = _get(lc, "/f/p/clip.mp4")
        assert status == 200 and h["content-type"] == "video/mp4"
        assert h["content-disposition"].startswith("inline")

        # 글 파일도 `?dl=1` 이면 내려받는다
        status, h, body = _get(lc, "/f/p/note.md?dl=1")
        assert status == 200 and h["content-disposition"].startswith("attachment;")
        assert body.startswith("# 제목")


def test_big_text_downloads_instead_of_rendering(place, monkeypatch):
    monkeypatch.setattr(fileview, "TEXT_MAX_BYTES", 16)
    (place / "big.txt").write_text("x" * 64, encoding="utf-8")
    with LiveConsole() as lc:
        status, h, _body = _get(lc, "/f/p/big.txt")
    assert status == 200 and h["content-disposition"].startswith("attachment;")


def test_svg_is_not_served_inline(place):
    """SVG 는 같은 오리진에서 스크립트를 돌린다 — 그림이어도 inline 으로 내지 않는다."""
    (place / "x.svg").write_bytes(b"\x00<svg xmlns='http://www.w3.org/2000/svg'><script>1</script></svg>")
    with LiveConsole() as lc:
        status, h, _body = _get(lc, "/f/p/x.svg")
    assert status == 200 and h["content-disposition"].startswith("attachment;")


# ── 비밀 그물(#1409 머지 전 리뷰 2) ──────────────────────────────────────────

_WD_SECRETS = ("tls/console.key", "tls/console.crt", "token", "executor.toml", "executor/session-tokens/abcd1234",
               "site.toml", "google/gcal_token.json", "jira-cred", "service-token", "github-login-secret",
               "app-secret.txt", "prod.env", ".env", "id.pem", "x.key", "iptime_pw", "claude-accounts/edge01/cred.json",
               # 관제소 DB·사람 설정(#1642) — 0644 라 이름 꼴만 잡는다
               "tracker.db", "tracker.db-wal", "tracker.db-shm", "issues.db", "Ops.DB", "tracker.db.bak-i146", "tracker.db.before-restore",
               "backup/2026-09-13/tracker.db", "search/search.db-journal", "people.json")
# 반대 상태 — DB·사람 설정과 낱말만 닮은 보통 파일은 그대로 연다
_WD_NORMAL = ("ops.log", "cache/state.json", "reports/r.md", "db-notes.md", "reports/db-tracker.md", "people.json.md",
              "batch-gate/2026-10-06-180207/summary.json")
# 콘솔이 주인 전용(0600)으로 쓰는 보통 파일 — 권한 규칙은 자리 바로 아래만 잰다(결정 이력 67, B10)
_WD_DEEP_OWNER_ONLY = ("reports/r.md", "batch-gate/2026-10-06-180207/summary.json")
_DL_NORMAL = ("patch/com/x/executor/RunExecutor.java", "patch/com/x/TokenService.java", "patch/tls/readme.txt")


@pytest.fixture
def wd(tmp_path, monkeypatch):
    """관제소 홈을 흉내 낸 허용 자리 `w`(`~/.watchdog`)와 보통 자리 `dl`. 비밀 파일은 대개 0644 로 둬 이름 규칙을 재고,
    `iptime_pw`·`claude-accounts/` 만 주인 전용(0600·0700)으로 둬 권한 규칙을 잰다."""
    home = tmp_path / "home"
    w = home / ".watchdog"
    dl = home / "Downloads"
    monkeypatch.setenv("HOME", str(home))
    for rel in _WD_SECRETS + _WD_NORMAL:
        p = w / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(f"SECRET-{rel}\n" if rel in _WD_SECRETS else f"plain {rel}\n", encoding="utf-8")
        os.chmod(p, 0o644)
    os.chmod(w / "iptime_pw", 0o600)
    for rel in _WD_DEEP_OWNER_ONLY:
        os.chmod(w / rel, 0o600)
    os.chmod(w / "claude-accounts", 0o700)
    os.chmod(w / "claude-accounts" / "edge01", 0o755)
    for rel in _DL_NORMAL:
        p = dl / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(f"plain {rel}\n", encoding="utf-8")
    monkeypatch.setattr(config, "TLS_KEY", str(w / "tls" / "console.key"))
    monkeypatch.setattr(config, "TLS_CERT", str(w / "tls" / "console.crt"))
    monkeypatch.setattr(config, "TOKEN_PATH", str(w / "token"))
    monkeypatch.setattr(config, "EXECUTOR_CONF_PATH", str(w / "executor.toml"))
    monkeypatch.setattr(config, "SESSION_TOKEN_DIR", str(w / "executor" / "session-tokens"))
    monkeypatch.setattr(config, "GITHUB_LOGIN", {"client_id": "", "secret_file": str(w / "github-login-secret")})
    monkeypatch.setenv("WATCHDOG_SITE", str(w / "site.toml"))
    monkeypatch.setattr(config, "SEARCH_PLACES", {"w": str(w), "dl": str(dl)})
    return w


def test_secret_files_never_enter_the_name_index(wd):
    import namesrc
    got, _cut = namesrc.place_items(fileview.places())
    rels = {it.key.split(":", 2)[2] for it in got if it.key.startswith("x:w:")}
    assert rels == set(_WD_NORMAL)
    # 반대 상태 — 다른 자리의 같은 낱말(`executor/`·`Token…`·`tls/`)은 그대로 걷는다
    assert {it.key.split(":", 2)[2] for it in got if it.key.startswith("x:dl:")} == set(_DL_NORMAL)


def test_secret_files_are_refused_by_f_route(wd):
    with LiveConsole() as lc:
        for rel in _WD_SECRETS:
            status, _h, body = _get(lc, "/f/w/" + rel)
            assert status in (403, 404), rel
            assert "SECRET-" not in body, rel
        for rel in _WD_NORMAL:
            status, _h, body = _get(lc, "/f/w/" + rel)
            assert status == 200 and 'id="L1"' in body, rel       # 줄 번호 뷰어(json 은 강조 칸으로 글자를 쪼갠다)
        for rel in _DL_NORMAL:
            status, _h, body = _get(lc, "/f/dl/" + rel)
            assert status == 200 and 'id="L1"' in body, rel


def test_secret_files_are_refused_by_search_preview(wd):
    import searchpreview
    for rel in _WD_SECRETS:
        assert searchpreview.render({"key": [f"x:w:{rel}"], "href": [f"/f/w/{rel}"]}) == "", rel
    for rel in _WD_NORMAL:
        assert f"plain {rel}" in searchpreview.render({"key": [f"x:w:{rel}"], "href": [f"/f/w/{rel}"]}), rel


def _raw_get(lc, path):
    """(머리 사전, 본문 바이트) — 연결이 닫힐 때까지 소켓에서 그대로 읽는다(선언보다 더 온 바이트도 잰다)."""
    import urllib.parse
    port = urllib.parse.urlparse(lc.base).port
    with socket.create_connection(("127.0.0.1", port), timeout=10) as s:
        s.sendall(f"GET {path} HTTP/1.0\r\nHost: x\r\n\r\n".encode())
        buf = b""
        while True:
            got = s.recv(65536)
            if not got:
                break
            buf += got
    head, _sep, body = buf.partition(b"\r\n\r\n")
    hdrs = {}
    for line in head.split(b"\r\n")[1:]:
        k, _c, v = line.decode("latin-1").partition(":")
        hdrs[k.strip().lower()] = v.strip()
    return hdrs, body


def test_growing_file_sends_exactly_declared_length(place, monkeypatch):
    """`Content-Length` 는 연 때의 크기다 — 흘려 보내는 사이 자라는 파일(로그)도 그만큼만 보낸다(#1409 리뷰 6, 전에는 EOF 까지
    복사해 선언보다 많은 바이트가 갔다). 반대 상태: 자라지 않는 파일은 전부 간다."""
    big = place / "grow.bin"
    first = b"\x00" + bytes(range(256)) * 40
    big.write_bytes(first)
    real = fileview.handle

    def grow_after_open(raw_path, q=None):
        r = real(raw_path, q)
        if raw_path.endswith("grow.bin"):
            with open(big, "ab") as f:
                f.write(b"\xffEXTRA" * 100)
        return r

    monkeypatch.setattr(fileview, "handle", grow_after_open)
    with LiveConsole() as lc:
        hdrs, body = _raw_get(lc, "/f/p/grow.bin")
        assert int(hdrs["content-length"]) == len(first)
        assert body == first
        hdrs, body = _raw_get(lc, "/f/p/blob.bin")
        assert body == b"\x00\x01\x02binary" and int(hdrs["content-length"]) == len(body)


def test_firebase_key_file_is_a_secret(tmp_path, monkeypatch):
    """팀 서버의 Firebase 키(이슈 #20594) — 기본 이름도, 사이트 `[firebase] key_file` 이 가리키는 다른 이름도 비밀이다."""
    site = tmp_path / "site.toml"
    site.write_text(f'[firebase]\nkey_file = "{tmp_path}/keys/fb-acct.json"\n', encoding="utf-8")
    monkeypatch.setenv("WATCHDOG_SITE", str(site))
    config.sitecfg.reset_for_tests()
    try:
        for p in (tmp_path / "x" / "firebase-key.json", tmp_path / "keys" / "fb-acct.json"):
            assert fileview.is_secret(os.path.realpath(p), None), p
        assert not fileview.is_secret(str(tmp_path / "x" / "notes.json"), None)
    finally:
        config.sitecfg.reset_for_tests()


def test_console_firebase_key_is_a_secret_whatever_its_name(tmp_path, monkeypatch):
    """이 콘솔이 직접 보내는 Firebase 키(`config.FIREBASE_KEY`, 이슈 #20594 판 2)는 환경변수·사이트 값으로 이름을 바꿔도 비밀이다."""
    key = tmp_path / "somewhere" / "push-acct.json"
    monkeypatch.setattr(config, "FIREBASE_KEY", str(key))
    assert fileview.is_secret(os.path.realpath(key), None)
    assert not fileview.is_secret(str(tmp_path / "somewhere" / "other.json"), None)


def test_terminal_device_keys_are_secrets(tmp_path):
    """터미널을 허락한 기기의 열쇠(이슈 #20898)는 어느 자리에서나, 곁에 옮겨 둔 깨진 파일도 비밀이다."""
    for name in ("term-devices.json", "term-devices.json.bad-1800000000"):
        assert fileview.is_secret(str(tmp_path / "deep" / name), None), name
    assert not fileview.is_secret(str(tmp_path / "deep" / "term-devices.md"), None)
