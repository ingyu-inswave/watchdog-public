"""메일 접수 승계(이슈 #1556 4단계) — 같은 Gmail 스레드의 메일은 같은 요건에 단다.

`gmail.py list --with-meta` 가 끝줄에 `Thread-Id:` 를 내고(IMAP X-GM-THRID), `assist.parse_mail` 이 읽고, 폼의
숨은 칸 `thread` 가 `handle_mail_to_issue` 로 와서 `requirement.req_of_thread` 가 달 요건을 정한다."""
import console  # noqa: F401 — 플러그인 디렉터리를 sys.path 에 얹는다
import assist
import requirement
import tracker
import ui


def _form(uid, msgid, thread=None, subject="자료 요청"):
    f = {"uid": [uid], "msgid": [msgid], "subject": [subject], "frm": ["김책임 <kim@example.com>"],
         "when": ["Tue"], "token": ["t"]}
    if thread is not None:
        f["thread"] = [thread]
    return f


def _by_source(conn, source):
    return conn.execute("SELECT * FROM issue WHERE source=?", (source,)).fetchone()


def test_parse_mail_reads_thread_id():
    raw = ("[UID:7] Tue, 3 Nov 2026 10:00:00 +0900\n  From: a <a@x>\n  Subject: 첫 메일\n"
           "  Message-ID: <m1@x>\n  Unread: yes\n  Internal-Date: 2026-11-03T01:00:00+00:00\n"
           "  Thread-Id: 1881145056616080985\n\n")
    (row,) = assist.parse_mail(raw)
    assert row["thread"] == "1881145056616080985"
    assert row["msgid"] == "<m1@x>" and row["internal"].startswith("2026-11-03")


def test_parse_mail_old_output_has_empty_thread():
    """Thread-Id 줄이 없는 구 출력(옛 gmail.py·--with-meta 없음)도 읽힌다 — 빈 값이다."""
    raw = "[UID:7] Tue\n  From: a <a@x>\n  Subject: 첫 메일\n\n"
    (row,) = assist.parse_mail(raw)
    assert row["thread"] == ""


def test_req_of_thread_follows_latest_issue_of_the_thread(conn):
    req = tracker.create(conn, "요건", size="M", is_req=1)
    a = tracker.create(conn, "첫 메일", size="M", req_id=req, mail_thread="T1")
    assert requirement.req_of_thread(conn, "T1") == req
    # 최신 이슈가 요건에서 떨어졌으면 그 스레드는 더 이상 그 요건을 잇지 않는다
    requirement.detach(conn, a)
    assert requirement.req_of_thread(conn, "T1") is None
    # 스레드 첫 이슈가 요건 자신이면 그 번호다
    r2 = tracker.create(conn, "요건 둘", size="M", is_req=1, mail_thread="T2")
    assert requirement.req_of_thread(conn, "T2") == r2


def test_req_of_thread_empty_or_unknown_is_none(conn):
    req = tracker.create(conn, "요건", size="M", is_req=1)
    tracker.create(conn, "빈 스레드 이슈", size="M", req_id=req, mail_thread="")
    assert requirement.req_of_thread(conn, "") is None
    assert requirement.req_of_thread(conn, "   ") is None
    assert requirement.req_of_thread(conn, None) is None
    assert requirement.req_of_thread(conn, "없는 스레드") is None


def test_mail_to_issue_inherits_same_thread(conn):
    req = tracker.create(conn, "요건", size="M", is_req=1)
    tracker.create(conn, "첫 메일", size="M", req_id=req, mail_thread="T1")
    status, _body, loc = assist.handle_mail_to_issue(_form("2", "<m2@x>", thread="T1", subject="답장"))
    assert (status, loc) == (200, "/assist")
    row = _by_source(conn, "mail:<m2@x>")
    assert row["req_id"] == req
    assert row["mail_thread"] == "T1"


def test_mail_to_issue_other_thread_stays_empty(conn):
    req = tracker.create(conn, "요건", size="M", is_req=1)
    tracker.create(conn, "첫 메일", size="M", req_id=req, mail_thread="T1")
    assist.handle_mail_to_issue(_form("3", "<m3@x>", thread="T9"))
    row = _by_source(conn, "mail:<m3@x>")
    assert row["req_id"] is None and row["mail_thread"] == "T9"


def test_mail_to_issue_without_thread_stays_empty(conn):
    """스레드 칸이 없는 폼(구 화면·구 gmail.py)은 아무것도 잇지 않는다 — 빈 스레드끼리 묶이면 안 된다."""
    req = tracker.create(conn, "요건", size="M", is_req=1)
    tracker.create(conn, "빈 스레드 이슈", size="M", req_id=req, mail_thread="")
    assist.handle_mail_to_issue(_form("4", "<m4@x>"))
    row = _by_source(conn, "mail:<m4@x>")
    assert row["req_id"] is None and row["mail_thread"] == ""


def test_parse_read_reads_thread_id():
    raw = ("From: a <a@x>\nTo: b\nDate: Tue\nSubject: s\nMessage-ID: <m@x>\nThread-Id: 42\n"
           + "-" * 60 + "\n본문\n")
    assert assist.parse_read(raw)["thread"] == "42"
    old = "From: a <a@x>\nSubject: s\n" + "-" * 60 + "\n본문\n"
    assert assist.parse_read(old)["thread"] == ""


def test_list_forms_carry_thread_hidden_field():
    row = {"uid": "9", "msgid": "<m@x>", "subject": "s", "frm": "a", "when": "", "unread": False,
           "thread": "T77"}
    html = assist._mail_rows([row], {}, "tok")
    assert ui.hidden("thread", "T77") in html
