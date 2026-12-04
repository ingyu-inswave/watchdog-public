"""gmail.py send/reply --draft 의 옛판 정리(이슈 #2137) — 가짜 Gmail IMAP 으로 잰다.

임시보관함이 271건까지 쌓였다(2026-11-27 실측: 같은 제목 옛판 30, 매주 새로 저장되는 업무보고
108). 새 판을 넣으면 같은 갈래(기본=제목)의 옛판을 휴지통으로 옮긴다. 지키는 불변식:
① 새 판은 남는다 ② 다른 갈래·표지 없는 초안(사람이 웹에서 고친 판)은 안 건드린다
③ 정리가 실패해도 저장은 이미 사실이다. 실제 메일 계정에는 붙지 않는다."""
import email
import os
import sys
from email.header import Header

import pytest

sys.path.insert(0, os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "gapi"))
import gmail

DRAFTS = "[Gmail]/&x4TC3Lz0rQDVaA-"
TRASH = "[Gmail]/&1zTJwNG1-"
CONFIG = {"email": "me@example.com"}


def _raw(subject, family=None):
    hdr = f"Subject: {Header(subject, 'utf-8').encode()}\r\n"
    if family is not None:
        hdr += f"X-Draft-Family: {Header(family, 'utf-8').encode()}\r\n"
    return (hdr + "\r\nbody").encode()


class FakeGmail:
    """임시보관함 = [uid, 원문 바이트, 지움 표시]. COPY 는 이동(라벨이 떨어진다)."""

    def __init__(self, drafts, appenduid=True, copy_status="OK"):
        self.drafts = [[200 + i, raw, False] for i, raw in enumerate(drafts)]
        self.trash = []
        self.next_uid = 900
        self.appenduid = appenduid
        self.copy_status = copy_status

    def list(self):
        return "OK", [f'(\\HasNoChildren \\Drafts) "/" "{DRAFTS}"'.encode(),
                      f'(\\HasNoChildren \\Trash) "/" "{TRASH}"'.encode()]

    def append(self, folder, flags, date, raw):
        assert folder.strip('"') == DRAFTS
        uid = self.next_uid
        self.next_uid += 1
        self.drafts.append([uid, raw, False])
        tail = f"[APPENDUID 6 {uid}] (Success)" if self.appenduid else "(Success)"
        return "OK", [tail.encode()]

    def select(self, name):
        return "OK", [str(len(self.drafts)).encode()]

    def uid(self, cmd, *args):
        if cmd == "SEARCH":
            return "OK", [b" ".join(str(m[0]).encode() for m in self.drafts)]
        if cmd == "FETCH":
            assert args[0] == "1:*"
            out = []
            for n, (uid, raw, _) in enumerate(self.drafts, 1):
                msg = email.message_from_bytes(raw)
                hdr = "".join(f"{k}: {v}\r\n" for k, v in msg.items()
                              if k.lower() in ("subject", "x-draft-family"))
                b = (hdr + "\r\n").encode()
                out.append((f"{n} (UID {uid} BODY[HEADER.FIELDS] {{{len(b)}}}".encode(), b))
                out.append(b")")
            return "OK", out
        by_uid = {str(m[0]).encode(): m for m in self.drafts}
        msg = by_uid.get(args[0])
        if cmd == "COPY":
            if args[1].strip('"') != TRASH or self.copy_status != "OK":
                return "NO", [b"refused"]
            if msg:
                self.drafts.remove(msg)
                self.trash.append(msg)
            return "OK", [b""]
        if cmd == "STORE":
            if msg:
                msg[2] = True
            return "OK", [b""]
        raise AssertionError(cmd)

    def expunge(self):
        self.drafts = [m for m in self.drafts if not m[2]]
        return "OK", [b""]

    def subjects(self):
        return [gmail.decode_mime_header(email.message_from_bytes(m[1])["Subject"])
                for m in self.drafts]


def _msg(subject):
    return gmail.build_message(CONFIG, "", subject, "새 본문")


def test_same_subject_old_copies_go_to_trash_new_one_stays():
    imap = FakeGmail([_raw("[KB] 설치 파일 전달", "[KB] 설치 파일 전달"),
                      _raw("다른 초안", "다른 초안"),
                      _raw("[KB] 설치 파일 전달", "[KB] 설치 파일 전달")])
    lines = []
    gone = gmail.save_draft(imap, _msg("[KB] 설치 파일 전달"), "[KB] 설치 파일 전달",
                            out=lines.append)
    assert gone == [b"200", b"202"]
    assert [m[0] for m in imap.drafts] == [201, 900]
    assert lines[1] == '할 일 주소: gmail:in:drafts subject:"[KB] 설치 파일 전달"'
    assert "옛판 2건" in lines[2]


def test_family_spans_different_subjects_weekly_report():
    """주간보고는 주마다 제목(기간)이 바뀐다 — 갈래 이름으로 지난 주 판을 치운다.
    같은 주의 다른 갈래(요약본)는 남는다."""
    imap = FakeGmail([_raw("[업무보고] 이인규 — 11-16 ~ 11-20", "주간 업무보고 상세"),
                      _raw("[업무보고] 이인규 — 11-16 ~ 11-20 (요약)", "주간 업무보고 요약"),
                      _raw("[업무보고] 이인규 — 11-23 ~ 11-27 (요약)", "주간 업무보고 요약")])
    gmail.save_draft(imap, _msg("[업무보고] 이인규 — 11-23 ~ 11-27"), "주간 업무보고 상세",
                     out=lambda *_: None)
    assert imap.subjects() == ["[업무보고] 이인규 — 11-16 ~ 11-20 (요약)",
                               "[업무보고] 이인규 — 11-23 ~ 11-27 (요약)",
                               "[업무보고] 이인규 — 11-23 ~ 11-27"]


def test_untagged_same_subject_is_kept_and_reported():
    """표지 없는 초안 = 도구 밖에서 생긴 판(사람이 웹에서 고친 판, 이 기능 전의 판)."""
    imap = FakeGmail([_raw("Re: CORS 문의")])
    lines = []
    assert gmail.save_draft(imap, _msg("Re: CORS 문의"), "Re: CORS 문의",
                            out=lines.append) == []
    assert len(imap.drafts) == 2 and imap.trash == []
    assert "표지 없는 초안 1건은 남겼습니다" in lines[-1]


def test_keep_old_stamps_family_but_deletes_nothing():
    imap = FakeGmail([_raw("제목", "제목")])
    assert gmail.save_draft(imap, _msg("제목"), "제목", keep_old=True,
                            out=lambda *_: None) == []
    assert len(imap.drafts) == 2
    new = email.message_from_bytes(imap.drafts[-1][1])
    assert gmail.decode_mime_header(new["X-Draft-Family"]) == "제목"


def test_korean_family_round_trips_through_header():
    imap = FakeGmail([_raw("a", "관제소 주간 업무 현황")])
    gone = gmail.save_draft(imap, _msg("b"), "관제소 주간 업무 현황", out=lambda *_: None)
    assert gone == [b"200"]


def test_no_appenduid_saves_but_skips_cleanup():
    imap = FakeGmail([_raw("제목", "제목")], appenduid=False)
    with pytest.raises(gmail.DraftDeleteError, match="APPENDUID"):
        gmail.save_draft(imap, _msg("제목"), "제목", out=lambda *_: None)
    assert len(imap.drafts) == 2 and imap.trash == []      # 새 판은 들어갔다


def test_copy_refused_keeps_new_draft():
    imap = FakeGmail([_raw("제목", "제목")], copy_status="NO")
    with pytest.raises(gmail.DraftDeleteError, match="COPY 실패"):
        gmail.save_draft(imap, _msg("제목"), "제목", out=lambda *_: None)
    assert 900 in [m[0] for m in imap.drafts]


def test_cli_cleanup_failure_is_warning_not_exit_code(monkeypatch, capsys):
    """주간 현황 잡은 종료코드로 '초안 실패' 알림을 낸다 — 새 판이 들어갔으면 0 이어야 한다."""
    imap = FakeGmail([_raw("제목", "제목")], appenduid=False)
    imap.logout = lambda: None
    monkeypatch.setattr(gmail, "connect_imap", lambda cfg: imap)
    args = type("A", (), {"family": None, "keep_old": False})()
    gmail._save_draft_cli(CONFIG, _msg("제목"), args)      # SystemExit 없음
    assert "경고: 옛판 정리 못 함" in capsys.readouterr().err


def test_draft_place_is_subject_search_without_inner_quotes():
    """리포트 「당신이 할 일」에 붙일 처리 자리(관제소 이슈 #2154) — 제목 안 따옴표는 검색 구를 끊으니 뺀다."""
    assert gmail.draft_place(_msg('Re: "회신" 초안')) == 'gmail:in:drafts subject:"Re:  회신  초안"'
