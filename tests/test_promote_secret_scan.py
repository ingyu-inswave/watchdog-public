"""팀으로 올리기 비밀값 훑기의 오탐 막이(이슈 #20303) — HTML 이스케이프 자리표시와 바이너리 첨부를 세지 않는다.

비밀번호 꼴은 쪼개 이어 붙인다 — 커밋 scrub 이 같은 패턴으로 시험 글을 가린다."""
import migrate
import teampromote

RULES = teampromote._secret_rules(values=[])
KEY = "ESQ_ADMIN_" + "PWD="                    # 쪼개 두어야 커밋 scrub 이 가리지 않는다
VAL = "hunter2" + "xyz"


def _hits(tmp_path, name, data):
    p = tmp_path / name
    p.write_bytes(data)
    return teampromote._blob_hits(str(p), RULES)


def test_escaped_placeholder_in_html_report_is_not_secret(tmp_path):
    body = f"<pre>export {KEY}&" + "lt;비밀번호&gt;\nexport " + KEY + "&" + "lt;그 계정의 비밀번호&gt;</pre>"
    assert _hits(tmp_path, "1.html", body.encode()) == (0, True)


def test_real_password_in_html_report_is_counted(tmp_path):
    n, whole = _hits(tmp_path, "2.html", f"<pre>export {KEY}{VAL}</pre>".encode())
    assert n >= 1 and whole


def test_jpeg_with_accidental_password_bytes_is_skipped(tmp_path):
    data = b"\xff\xd8\xff\xe0" + b"JFIF" + b"\x7f" * 64 + f" {KEY}{VAL} ".encode() + b"\x7f" * 64
    assert _hits(tmp_path, "3", data) == (0, True)


def test_nul_bytes_mean_binary(tmp_path):
    data = b"\x01\x02junk\x00\x00more " + f"{KEY}{VAL}".encode() + b" tail"
    assert _hits(tmp_path, "4", data) == (0, True)


def test_plain_attachment_password_still_counted(tmp_path):
    n, whole = _hits(tmp_path, "5", f"DB_{KEY}{VAL}\n".encode())
    assert n >= 1 and whole


def test_jpeg_magic_alone_without_nul_is_binary(tmp_path):
    """NUL 이 없어도 이미지 머리면 건너뛴다(#20287 의 JPG 는 앞 8KB 안에 NUL 이 있어도 머리로 먼저 갈린다)."""
    assert teampromote._is_binary(b"\xff\xd8\xff\xe1" + b"x" * 100)
    assert not teampromote._is_binary(f"{KEY}{VAL}".encode())


def test_log_text_quoting_escaped_placeholder_is_not_secret():
    """리포트의 이스케이프 자리표시를 인용한 로그·결정 글도 자리표시로 읽는다(#20287 실측: 로그 두 줄이 걸렸다)."""
    text = f"리포트 2000308 의 `{KEY}&" + "lt;…&gt;` 자리표시 두 곳은 오탐이다"
    assert migrate._text_hits("로그 #1", text, RULES) == []
    assert migrate._text_hits("로그 #2", f"{KEY}{VAL}", RULES)
