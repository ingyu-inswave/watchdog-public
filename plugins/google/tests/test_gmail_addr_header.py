"""gmail.py 받는 사람 헤더 인코딩(이슈 #2116) — 한글 이름 든 To/Cc 를 통째로 encoded-word 로
감싸 주소가 깨지던 구멍의 그물. 빌드한 메시지를 bytes 로 내고 다시 파싱해 이름·주소 짝이 그대로인지
잰다. 실제 메일 계정에는 붙지 않는다."""
import email
import email.policy
import email.utils
import os
import sys

import pytest

sys.path.insert(0, os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "gapi"))
import gmail

CFG = {"email": "me@example.com"}
TO = "홍길동 <a@example.com>"
# 긴 값은 접히니 받는 사람을 여럿 넣어 접힘까지 잰다. 따옴표 이름·점 든 주소·ASCII 이름도 섞는다.
CC = ('김철수 <b@example.com>, "0.팀" <c@example.com>, 이영희 <yhlee@example.com>, '
      '박민수 <park.minsu@example.com>, 최지훈 <jihoon@example.com>, '
      'Plain Name <p@example.com>, bare@example.com')


def _reparse(msg):
    return email.message_from_bytes(msg.as_bytes(), policy=email.policy.default)


def _pairs(value):
    return email.utils.getaddresses([str(value)])


@pytest.mark.parametrize("with_attach", [False, True])
def test_to_cc_pairs_survive_roundtrip(tmp_path, with_attach):
    attach = None
    if with_attach:  # MIMEMultipart 경로도 같은 헤더 자리를 쓴다
        f = tmp_path / "a.txt"
        f.write_text("x")
        attach = [str(f)]
    msg = gmail.build_message(CFG, TO, "t", "x", cc=CC, attachments=attach)
    raw = msg.as_bytes()
    head = raw.split(b"\n\n", 1)[0]
    head.decode("ascii")  # 헤더는 ASCII 여야 한다(8비트 날것 금지)
    p = _reparse(msg)
    assert _pairs(p["To"]) == email.utils.getaddresses([TO])
    assert _pairs(p["Cc"]) == email.utils.getaddresses([CC])


def test_address_itself_is_not_encoded():
    h = gmail.encode_addr_header(TO)
    assert h.endswith("<a@example.com>")
    assert "=?utf-8?" in h  # 이름은 감싼다


def test_ascii_value_unchanged_shape():
    assert gmail.encode_addr_header("a@example.com, B <b@example.com>") == \
        "a@example.com, B <b@example.com>"


def test_already_encoded_name_is_not_double_encoded():
    # 답장 원본 From 처럼 이미 encoded-word 인 값
    src = gmail.encode_addr_header("정수진 <sjjung@example.com>")
    again = gmail.encode_addr_header(src)
    msg = gmail.build_message(CFG, again, "t", "x")
    assert _pairs(_reparse(msg)["To"]) == [("정수진", "sjjung@example.com")]


def test_unparseable_value_is_refused():
    with pytest.raises(ValueError):
        gmail.encode_addr_header("홍길동")
