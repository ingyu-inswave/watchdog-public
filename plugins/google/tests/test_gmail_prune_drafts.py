"""gmail.py prune-drafts(이슈 #2138) — 저장한 지 N일 넘은 초안을 휴지통으로. 가짜 Gmail IMAP 으로 잰다.

지키는 불변식: ① 기준보다 새 초안은 안 건드린다 ② 미리보기는 아무것도 바꾸지 않는다 ③ 수신시각을 못 읽은
초안은 나이를 모르니 남긴다 — 한 통도 못 읽으면 「옮길 것 없음」이 아니라 멈춤이다 ④ 옮기는 길은 UID 로만이고
사라진 UID 가 고른 UID 와 같은지 대조한다. 실제 메일 계정에는 붙지 않는다."""
import datetime
import email
import imaplib
import json
import os
import sys
from email.header import Header

import pytest

sys.path.insert(0, os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "gapi"))
import gmail

DRAFTS = "[Gmail]/&x4TC3Lz0rQDVaA-"
TRASH = "[Gmail]/&1zTJwNG1-"
UTC = datetime.timezone.utc
# 지금 시각에 묶는다 — CLI 는 실제 시계로 돌고, 절대 날짜 픽스처는 날이 지나면 경계를 넘는다.
NOW = datetime.datetime.now(UTC).replace(microsecond=0)


def _days_ago(days, hours=0):
    return NOW - datetime.timedelta(days=days, hours=hours)


class FakeGmail:
    """임시보관함 = [uid, 제목, 수신시각(datetime|None), 지움 표시]. COPY 는 이동(라벨이 떨어진다).
    trailing=True 면 INTERNALDATE 를 리터럴 **뒤** 조각으로 준다(Gmail 이 속성을 앞뒤 어디에나 놓는다)."""

    def __init__(self, drafts, trailing=False, copy_status="OK", bare=(), empty_fetch=False):
        self.drafts = [[300 + i, s, at, False] for i, (s, at) in enumerate(drafts)]
        self.bare = set(bare)            # 이 UID 들은 리터럴 없이 한 줄로 답한다
        self.empty_fetch = empty_fetch   # FETCH 가 OK 인데 행이 하나도 없다
        self.trash = []
        self.trailing = trailing
        self.copy_status = copy_status
        self.fetches = []

    def list(self):
        return "OK", [f'(\\HasNoChildren \\Drafts) "/" "{DRAFTS}"'.encode(),
                      f'(\\HasNoChildren \\Trash) "/" "{TRASH}"'.encode()]

    def select(self, name):
        return "OK", [str(len(self.drafts)).encode()]

    def uid(self, cmd, *args):
        if cmd == "SEARCH":
            return "OK", [b" ".join(str(m[0]).encode() for m in self.drafts)]
        if cmd == "FETCH":
            self.fetches.append(args)
            assert args[0] == "1:*"
            out = []
            if self.empty_fetch:
                return "OK", [None]
            for n, (uid, subj, at, _) in enumerate(self.drafts, 1):
                hdr = f"Subject: {Header(subj, 'utf-8').encode()}\r\n\r\n".encode()
                idate = (f" INTERNALDATE {imaplib.Time2Internaldate(at)}" if at else "")
                if uid in self.bare:
                    out.append(f'{n} (UID {uid}{idate} BODY[HEADER.FIELDS (SUBJECT)] "")'.encode())
                elif self.trailing:
                    out.append((f"{n} (UID {uid} BODY[HEADER.FIELDS (SUBJECT)] "
                                f"{{{len(hdr)}}}".encode(), hdr))
                    out.append(f"{idate})".encode())
                else:
                    out.append((f"{n} (UID {uid}{idate} BODY[HEADER.FIELDS (SUBJECT)] "
                                f"{{{len(hdr)}}}".encode(), hdr))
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
                msg[3] = True
            return "OK", [b""]
        raise AssertionError(cmd)

    def expunge(self):
        self.drafts = [m for m in self.drafts if not m[3]]
        return "OK", [b""]

    def subjects(self):
        return [m[1] for m in self.drafts]


# 일부러 오래된 순이 아니다 — 후보가 오래된 순으로 정렬되는지 재려면 픽스처가 그 순서면 안 된다.
MIXED = [("이번 주 업무 현황", _days_ago(2)),
         ("시험 초안", _days_ago(31)),
         ("납품 안내 초안", _days_ago(25)),
         ("Re: 고객 회신 v3", _days_ago(45))]


def _quiet(*_):
    pass


def test_preview_picks_only_the_old_ones_and_changes_nothing():
    imap = FakeGmail(MIXED)
    lines = []
    res = gmail.prune_drafts(imap, 30, now=NOW, out=lines.append)
    assert [c["subject"] for c in res["candidates"]] == ["Re: 고객 회신 v3", "시험 초안"], \
        "오래된 순으로, 30일 넘은 둘만"
    assert res["moved"] == 0 and res["total"] == 4 and res["left"] == 4
    assert imap.subjects() == [s for s, _ in MIXED] and imap.trash == []
    assert len(lines) == 3 and "미리보기" in lines[-1] and "2건" in lines[-1]


def test_yes_moves_only_the_old_ones_to_trash():
    imap = FakeGmail(MIXED)
    res = gmail.prune_drafts(imap, 30, execute=True, now=NOW, out=_quiet)
    assert res["moved"] == 2 and res["left"] == 2
    assert imap.subjects() == ["이번 주 업무 현황", "납품 안내 초안"]
    assert imap.trash and all(m[2] < _days_ago(30) for m in imap.trash)
    assert sorted(m[1] for m in imap.trash) == ["Re: 고객 회신 v3", "시험 초안"]


def test_boundary_is_strictly_older_than():
    imap = FakeGmail([("29일 23시간", _days_ago(29, 23)), ("30일 1시간", _days_ago(30, 1))])
    res = gmail.prune_drafts(imap, 30, now=NOW, out=_quiet)
    assert [c["subject"] for c in res["candidates"]] == ["30일 1시간"]


def test_attribute_after_the_literal_is_read():
    """Gmail 은 INTERNALDATE 를 리터럴 뒤 조각에 줄 수도 있다 — 그걸 못 읽으면 전건 「시각 없음」으로 멈춘다."""
    imap = FakeGmail(MIXED, trailing=True)
    res = gmail.prune_drafts(imap, 30, execute=True, now=NOW, out=_quiet)
    assert res["moved"] == 2 and res["unmeasured"] == 0


def test_unreadable_internal_date_is_left_alone_and_counted():
    imap = FakeGmail([("시각 없음", None), ("오래됨", _days_ago(40))])
    lines = []
    res = gmail.prune_drafts(imap, 30, execute=True, now=NOW, out=lines.append)
    assert imap.subjects() == ["시각 없음"]
    assert res["unmeasured"] == 1 and "못 읽어 둔 것 1통" in lines[-1]


def test_no_readable_internal_date_at_all_stops():
    imap = FakeGmail([("a", None), ("b", None)])
    with pytest.raises(gmail.DraftDeleteError, match="한 통도 못 읽었다"):
        gmail.prune_drafts(imap, 30, execute=True, now=NOW, out=_quiet)
    assert imap.subjects() == ["a", "b"]


def test_empty_drafts_folder_does_not_fetch():
    imap = FakeGmail([])
    res = gmail.prune_drafts(imap, 30, execute=True, now=NOW, out=_quiet)
    assert res == {"older_than": 30, "total": 0, "unmeasured": 0, "candidates": [],
                   "moved": 0, "left": 0}
    assert imap.fetches == []


@pytest.mark.parametrize("days", [0, -5])
def test_older_than_below_one_is_refused(days):
    imap = FakeGmail(MIXED)
    with pytest.raises(gmail.DraftDeleteError, match="1 이상"):
        gmail.prune_drafts(imap, days, execute=True, now=NOW, out=_quiet)
    assert len(imap.subjects()) == 4


def test_copy_refused_stops_loudly():
    imap = FakeGmail(MIXED, copy_status="NO")
    with pytest.raises(gmail.DraftDeleteError, match="COPY 실패"):
        gmail.prune_drafts(imap, 30, execute=True, now=NOW, out=_quiet)


def test_cli_json_is_one_line_the_job_can_read(monkeypatch, capsys):
    imap = FakeGmail(MIXED)
    imap.logout = lambda: None
    monkeypatch.setattr(gmail, "load_config", lambda: {})
    monkeypatch.setattr(gmail, "connect_imap", lambda cfg: imap)
    monkeypatch.setattr(sys, "argv", ["gmail.py", "prune-drafts", "--older-than", "30",
                                      "--yes", "--json"])
    gmail.main()
    out = capsys.readouterr().out.strip().splitlines()
    assert len(out) == 1, "사람용 줄이 섞이면 잡이 마지막 줄을 못 읽는다"
    res = json.loads(out[0])
    assert res["moved"] == 2 and res["older_than"] == 30


def test_cli_preview_without_yes_changes_nothing(monkeypatch, capsys):
    imap = FakeGmail(MIXED)
    imap.logout = lambda: None
    monkeypatch.setattr(gmail, "load_config", lambda: {})
    monkeypatch.setattr(gmail, "connect_imap", lambda cfg: imap)
    monkeypatch.setattr(sys, "argv", ["gmail.py", "prune-drafts", "--older-than", "30"])
    gmail.main()
    assert len(imap.subjects()) == 4
    assert "실행은 --yes" in capsys.readouterr().out


def test_reply_without_literal_does_not_lend_its_age_to_the_previous_draft():
    """리뷰 재현(#2138): 2일 된 초안 뒤에 60일 된 초안이 리터럴 없이 한 줄로 오면, 그 줄을 앞 행에 잇는 순간
    탐욕 매치가 60일을 앞 초안 나이로 읽어 **새 초안이 휴지통으로 가고 오래된 초안은 남았다**."""
    imap = FakeGmail([("새 초안", _days_ago(2)), ("", _days_ago(60))], bare={301})
    res = gmail.prune_drafts(imap, 30, execute=True, now=NOW, out=_quiet)
    assert [c["uid"] for c in res["candidates"]] == ["301"]
    assert imap.subjects() == ["새 초안"]


def test_two_internal_dates_in_one_row_are_not_trusted():
    """한 행에 수신시각이 둘이면 어느 메시지 것인지 모른다 — 나이를 모르는 것으로 두고 옮기지 않는다."""
    imap = FakeGmail([("a", _days_ago(2)), ("b", _days_ago(60)), ("c", _days_ago(50))],
                     trailing=True)
    real = imap.uid

    def glued(cmd, *args):
        st, out = real(cmd, *args)
        if cmd == "FETCH":   # 첫 메시지 꼬리에 둘째 메시지의 수신시각이 함께 붙어 온 모양
            out[1] = out[1][:-1] + out[3][:-1] + b")"
        return st, out
    imap.uid = glued
    res = gmail.prune_drafts(imap, 30, now=NOW, out=_quiet)
    assert "300" not in [c["uid"] for c in res["candidates"]]
    assert res["unmeasured"] >= 1


def test_fetch_with_no_rows_is_a_stop_not_zero():
    """초안이 있는데 FETCH 가 행을 안 주면 「옮길 것 없음」 초록이 아니라 멈춤이다."""
    imap = FakeGmail(MIXED, empty_fetch=True)
    with pytest.raises(gmail.DraftDeleteError, match="한 통도 못 읽었다"):
        gmail.prune_drafts(imap, 30, execute=True, now=NOW, out=_quiet)


def test_cli_json_survives_a_logout_failure(monkeypatch, capsys):
    """옮긴 뒤 logout 이 깨져도 결과 줄은 나간다 — 안 나가면 잡이 실패로 읽고 건수 알림이 사라진다."""
    imap = FakeGmail(MIXED)

    def broken():
        raise OSError("socket closed")
    imap.logout = broken
    monkeypatch.setattr(gmail, "load_config", lambda: {})
    monkeypatch.setattr(gmail, "connect_imap", lambda cfg: imap)
    monkeypatch.setattr(sys, "argv", ["gmail.py", "prune-drafts", "--older-than", "30",
                                      "--yes", "--json"])
    gmail.main()
    assert json.loads(capsys.readouterr().out.strip().splitlines()[-1])["moved"] == 2
