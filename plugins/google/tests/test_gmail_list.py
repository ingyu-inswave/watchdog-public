"""gmail.py 목록 배치 FETCH 파서 — N+1(20통 실측 9.2초, 2026-08-14)을 한 번의
FETCH 로 바꾼 판의 회귀 그물. 출력 형식 자체는 '구형식 불변 계약'이라
assist.parse_mail 쪽 테스트가 지키고, 여기는 배치 응답 해석만 잰다."""
import os
import sys
import time

sys.path.insert(0, os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "gapi"))
import gmail


def test_batch_parse_maps_sequence_numbers():
    data = [
        (b"1 (FLAGS (\\Seen) BODY[HEADER.FIELDS (FROM)] {7}", b"From: a"),
        b")",
        (b"3 (FLAGS () BODY[HEADER.FIELDS (FROM)] {7}", b"From: b"),
        b")",
    ]
    out = gmail._parse_fetch_batch(data)
    assert set(out) == {1, 3}
    assert out[1][0] == b"From: a"
    assert out[3][0] == b"From: b"


def test_batch_parse_joins_trailing_attrs_to_previous_message():
    """Gmail 은 FLAGS 를 리터럴 앞뒤 어느 쪽에도 놓는다 — 뒤에 온 속성
    bytes 를 직전 메시지 메타에 이어야 안읽음 판정이 안 무너진다."""
    data = [
        (b"1 (BODY[HEADER.FIELDS (FROM)] {7}", b"From: a"),
        b" FLAGS (\\Seen))",
        (b"2 (BODY[HEADER.FIELDS (FROM)] {7}", b"From: b"),
        b" FLAGS ())",
    ]
    out = gmail._parse_fetch_batch(data)
    assert b"FLAGS (\\Seen)" in out[1][1]
    assert b"\\Seen" not in out[2][1]


def test_batch_parse_prefix_attrs_kept():
    data = [(b"5 (FLAGS (\\Seen) BODY[HEADER.FIELDS (FROM)] {7}", b"From: a")]
    out = gmail._parse_fetch_batch(data)
    assert b"FLAGS (\\Seen)" in out[5][1]


def test_batch_parse_tolerates_junk():
    """빈 응답·형식 밖 원소는 조용히 건너뛴다 — 파서가 여기서 던지면 메일 카드가
    통째로 실패 alert 가 된다."""
    assert gmail._parse_fetch_batch(None) == {}
    assert gmail._parse_fetch_batch([b")", b"garbage"]) == {}
    out = gmail._parse_fetch_batch([(b"abc (BODY...", b"x"), b")"])
    assert out == {}


# ── INTERNALDATE(이슈 #363) ─────────────────────────────────────────────

def test_internal_date_is_local_time_converted_to_utc(monkeypatch):
    """`Internaldate2tuple` 이 돌려주는 struct_time 은 UTC 가 아니라 로컬시각이다
    — UTC 로 못박으면 서울에서 9시간 어긋난 값이 나가고, 체류시간 판정이 하루
    가까이 밀린다. 같은 순간을 가리키는 두 표기는 같은 값이어야 한다.

    **TZ 를 테스트가 고정한다** — 머신 시간대에 기대면 `TZ=UTC` 인 CI·컨테이너에서
    `time.mktime` → `calendar.timegm` 변이가 통과한다(독립 리뷰가 실측했다)."""
    try:
        with monkeypatch.context() as mp:
            mp.setenv("TZ", "Asia/Seoul")
            time.tzset()
            a = gmail._internal_date(b'1 (INTERNALDATE "22-Sep-2026 01:23:45 +0900")')
            b = gmail._internal_date(b'1 (INTERNALDATE "21-Sep-2026 16:23:45 +0000")')
            assert a == b == "2026-09-21T16:23:45+00:00"
    finally:
        time.tzset()


def test_internal_date_missing_is_empty_not_an_exception():
    """초안 목록 한 통이 이상해도 목록 전체가 죽으면 안 된다."""
    assert gmail._internal_date(b"1 (FLAGS ())") == ""
    assert gmail._internal_date(None) == ""
    assert gmail._internal_date(b"") == ""


# ── 스레드 id(이슈 #1556) ─────────────────────────────────────────────────

def test_thread_id_reads_x_gm_thrid_from_meta():
    meta = b"1 (X-GM-THRID 1881145056616080985 FLAGS (\\Seen) UID 13981"
    assert gmail._thread_id(meta) == "1881145056616080985"
    assert gmail._thread_id(b"1 (FLAGS ())") == ""
    assert gmail._thread_id(None) == ""


def test_thread_id_survives_batch_parse_trailing_attrs():
    """Gmail 은 속성을 리터럴 뒤에도 놓는다 — 뒤에 붙은 X-GM-THRID 도 메타에 이어져야 한다."""
    data = [(b"2 (BODY[HEADER.FIELDS (FROM)] {7}", b"From: a"), b" FLAGS () X-GM-THRID 55)"]
    assert gmail._thread_id(gmail._parse_fetch_batch(data)[2][1]) == "55"


class _FakeImap:
    def __init__(self, status, data):
        self.status, self.data, self.asked = status, data, None

    def fetch(self, seq, items):
        self.asked = (seq, items)
        return self.status, self.data


def test_fetch_thread_id_for_read():
    imap = _FakeImap("OK", [b"3 (X-GM-THRID 777)"])
    assert gmail._fetch_thread_id(imap, "3") == "777"
    assert imap.asked == (b"3", "(X-GM-THRID)")      # RFC822 가 아니라 속성만 받는다(읽음 표시 불변)
    assert gmail._fetch_thread_id(_FakeImap("NO", []), "3") == ""
    assert gmail._fetch_thread_id(_FakeImap("OK", [None]), "3") == ""


# ── 한글 검색어(이슈 #1702) ─────────────────────────────────────────────

class _AsciiCommandImap:
    """imaplib 처럼 명령 인자를 ASCII 로 인코딩하는 대역 — 진짜 IMAP4 는 str 인자를
    `bytes(arg, 'ascii')` 로 바꿔 한글에서 UnicodeEncodeError 로 죽는다. literal 은
    bytes 그대로 실린다(imaplib `_command` 와 같은 갈래)."""

    def __init__(self):
        self.literal = None
        self.searches = []

    def select(self, *_a):
        return "OK", [b"0"]

    def search(self, charset, *criteria):
        for arg in (charset, *criteria):
            if arg is not None:
                arg.encode("ascii")
        self.searches.append((charset, criteria, self.literal))
        self.literal = None
        return "OK", [b""]

    def logout(self):
        pass


def _run_list(monkeypatch, query):
    fake = _AsciiCommandImap()
    monkeypatch.setattr(gmail, "load_config", lambda: {})
    monkeypatch.setattr(gmail, "connect_imap", lambda _c: fake)
    args = gmail.argparse.Namespace(query=query, unread=False, folder="INBOX",
                                    limit=10, with_meta=False)
    gmail.cmd_list(args)
    return fake


def test_list_query_korean_goes_as_utf8_literal(monkeypatch, capsys):
    """한글 검색어는 명령 문자열이 아니라 UTF-8 literal 로 실려야 ASCII 인코딩을 피한다."""
    fake = _run_list(monkeypatch, "저축은행중앙회 통합단말")
    (charset, criteria, literal), = fake.searches
    assert charset == "UTF-8"
    assert criteria == ("X-GM-RAW",)
    assert literal.decode("utf-8") == "저축은행중앙회 통합단말"
    assert "메일이 없습니다" in capsys.readouterr().out


def test_list_query_ascii_keeps_query_text(monkeypatch):
    """ASCII 검색어도 같은 길로 가되 검색어 글자는 그대로다 — 큰따옴표가 섞여도 깨지지 않는다."""
    fake = _run_list(monkeypatch, 'from:noreply subject:"spam report"')
    (_, _, literal), = fake.searches
    assert literal == b'from:noreply subject:"spam report"'
