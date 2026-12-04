"""gmail.py delete-draft — 가짜 Gmail IMAP 으로 함정 ⑤(COPY 가 곧 이동이라 순번이
그 자리에서 밀린다)를 재현하고, UID 처방이 지우려던 초안만 지우는지 잰다.
실제 메일 계정에는 붙지 않는다."""
import os
import sys
from email.header import Header

import pytest

sys.path.insert(0, os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "gapi"))
import gmail

DRAFTS = "[Gmail]/&x4TC3Lz0rQDVaA-"
TRASH = "[Gmail]/&1zTJwNG1-"


class FakeGmail:
    """Gmail IMAP 의 임시보관함 동작만 흉내 낸다 — Drafts 에서 COPY 하면 라벨이
    즉시 떨어져(이동) 뒤 메시지 순번이 당겨진다. UID 는 안 바뀐다."""

    def __init__(self, subjects, copy_status="OK"):
        self.drafts = [[100 + i, s, False] for i, s in enumerate(subjects)]
        self.trash = []
        self.copy_status = copy_status
        self.selected = None

    def list(self):
        return "OK", [
            f'(\\HasNoChildren \\Drafts) "/" "{DRAFTS}"'.encode(),
            f'(\\HasNoChildren \\Trash) "/" "{TRASH}"'.encode(),
        ]

    def select(self, name):
        self.selected = name.strip('"')
        return "OK", [str(len(self.drafts)).encode()]

    def _move(self, msg, folder):
        if folder.strip('"') != TRASH:
            return "NO", [b"[TRYCREATE] no folder"]
        if self.copy_status != "OK":
            return self.copy_status, [b"refused"]
        self.drafts.remove(msg)
        self.trash.append(msg[:2])
        return "OK", [b"done"]

    # 순번 명령 — 옛 처방이 쓰던 길
    def fetch(self, seqset, items):
        out = []
        for s in str(seqset).split(","):
            n = int(s)
            if 1 <= n <= len(self.drafts):
                uid, subj, _ = self.drafts[n - 1]
                # Gmail 은 비ASCII 제목을 RFC 2047 로 싸서 준다
                hdr = f"Subject: {Header(subj, 'utf-8').encode()}\r\n\r\n".encode()
                out.append((f"{n} (UID {uid} BODY[HEADER.FIELDS (SUBJECT)] "
                            f"{{{len(hdr)}}}".encode(), hdr))
                out.append(b")")
        return "OK", out

    def copy(self, seq, folder):
        return self._move(self.drafts[int(seq) - 1], folder)

    def store(self, seq, op, flag):
        self.drafts[int(seq) - 1][2] = True
        return "OK", [b""]

    # UID 명령
    def uid(self, cmd, *args):
        by_uid = {str(m[0]).encode(): m for m in self.drafts}
        if cmd == "SEARCH":
            return "OK", [b" ".join(str(m[0]).encode() for m in self.drafts)]
        uid = args[0] if isinstance(args[0], bytes) else str(args[0]).encode()
        msg = by_uid.get(uid)
        if cmd == "COPY":
            return self._move(msg, args[1]) if msg else ("OK", [b""])
        if cmd == "STORE":
            if msg:
                msg[2] = True
            return "OK", [b""]
        raise AssertionError(cmd)

    def expunge(self):
        self.drafts = [m for m in self.drafts if not m[2]]
        return "OK", [b""]

    def subjects(self):
        return [m[1] for m in self.drafts]


# 2026-10-22 사고 모양: 옛판 둘 사이사이에 지킬 초안이 끼어 있다(순번 2·4 를 지운다)
INCIDENT = ["다른 초안", "중계 v1 인계 옛판", "중계 v1 인계 최신판",
            "중계 v1 인계 옛판", "AI 업무 혁신 주간보고 31회차"]


def _old_recipe(imap, seqs):
    """옛 함정 ⑤ 처방 — 순번 내림차순으로 copy(n) 뒤 같은 n 에 store."""
    imap.select(DRAFTS)
    for n in sorted(seqs, reverse=True):
        imap.copy(n, TRASH)
        imap.store(n, "+FLAGS", "\\Deleted")
    imap.expunge()


def test_old_descending_recipe_loses_the_neighbours():
    """옛 처방이 왜 틀렸는지의 증거 — 한 건 안에서 copy 와 store 가 같은 순번을
    가리키면 store 가 당겨진 다음 메시지에 붙는다."""
    imap = FakeGmail(INCIDENT)
    _old_recipe(imap, [2, 4])
    assert imap.subjects() == ["다른 초안"]           # 2건 지우려다 4건이 사라졌다


def test_delete_drafts_removes_only_targets():
    imap = FakeGmail(INCIDENT)
    gone = gmail.delete_drafts(imap, ["4", "2"], "중계 v1 인계 옛판",
                               execute=True, out=lambda *_: None,
                               expect_uids=["101", "103"])
    assert gone == [b"101", b"103"]
    assert imap.subjects() == ["다른 초안", "중계 v1 인계 최신판",
                               "AI 업무 혁신 주간보고 31회차"]
    assert [s for _, s in imap.trash] == ["중계 v1 인계 옛판"] * 2


def test_preview_changes_nothing():
    imap = FakeGmail(INCIDENT)
    lines = []
    assert gmail.delete_drafts(imap, ["2", "4"], "중계 v1 인계 옛판",
                               out=lines.append) == []
    assert imap.subjects() == INCIDENT and imap.trash == []
    assert "5건 → 3건" in lines[-2]
    assert "실행은 --yes --expect-uid 101 103" in lines[-2]
    assert lines[-1].endswith("delete-draft 2 4 --subject '중계 v1 인계 옛판' "
                              "--yes --expect-uid 101 103")


def test_subject_mismatch_stops_before_any_change():
    imap = FakeGmail(INCIDENT)
    with pytest.raises(gmail.DraftDeleteError, match="제목이 다른"):
        gmail.delete_drafts(imap, ["2", "3"], "중계 v1 인계 옛판",
                            execute=True, out=lambda *_: None)
    assert imap.subjects() == INCIDENT


def test_missing_sequence_stops():
    imap = FakeGmail(INCIDENT)
    with pytest.raises(gmail.DraftDeleteError, match="없는 순번"):
        gmail.delete_drafts(imap, ["9"], "x", execute=True, out=lambda *_: None)


def test_copy_failure_stops_before_store():
    """함정 ④ — COPY 가 NO 인데 STORE·EXPUNGE 로 넘어가면 「지웠다」로 보인다."""
    imap = FakeGmail(INCIDENT, copy_status="NO")
    with pytest.raises(gmail.DraftDeleteError, match="COPY 실패"):
        gmail.delete_drafts(imap, ["2"], "중계 v1 인계 옛판",
                            execute=True, out=lambda *_: None,
                            expect_uids=["101"])
    assert imap.subjects() == INCIDENT
    assert not any(m[2] for m in imap.drafts)


def test_count_check_catches_extra_loss(monkeypatch):
    """사라진 UID 집합이 지우려던 집합과 다르면 실패로 끝난다 — 개수 대조 그물."""
    imap = FakeGmail(INCIDENT)
    real_expunge = imap.expunge

    def greedy_expunge():
        imap.drafts[-1][2] = True                      # 엉뚱한 한 건이 같이 사라진다
        return real_expunge()

    monkeypatch.setattr(imap, "expunge", greedy_expunge)
    with pytest.raises(gmail.DraftDeleteError, match="건수 대조 실패"):
        gmail.delete_drafts(imap, ["2"], "중계 v1 인계 옛판",
                            execute=True, out=lambda *_: None,
                            expect_uids=["101"])


def _resave(imap, seq, new_uid):
    """사람이 Gmail 에서 초안을 열어 다시 저장했다 — 옛 UID 가 사라지고 새 UID 가
    그 순번 자리에 온다(#2017 13:51 사고 모양)."""
    _, subj, _ = imap.drafts.pop(seq - 1)
    imap.drafts.insert(seq - 1, [new_uid, subj, False])


SHIFT = ["다른 초안", "KB 반입 메일", "끝 초안"]


def test_shifted_sequence_stops_before_any_change():
    """#2017 — 미리보기 뒤 순번이 같은 제목의 새 판을 가리키면 지우지 않고 멈춘다."""
    imap = FakeGmail(SHIFT)
    lines = []
    gmail.delete_drafts(imap, ["2"], "KB 반입 메일", out=lines.append)
    assert "--expect-uid 101" in lines[-1]
    _resave(imap, 2, 200)
    with pytest.raises(gmail.DraftDeleteError, match="미리보기와 다르다.*101.*200"):
        gmail.delete_drafts(imap, ["2"], "KB 반입 메일", execute=True,
                            out=lambda *_: None, expect_uids=["101"])
    assert [m[0] for m in imap.drafts] == [100, 200, 102] and imap.trash == []
    assert not any(m[2] for m in imap.drafts)


def test_yes_without_expect_uid_refuses():
    imap = FakeGmail(SHIFT)
    with pytest.raises(gmail.DraftDeleteError, match="--expect-uid 가 필요"):
        gmail.delete_drafts(imap, ["2"], "KB 반입 메일", execute=True,
                            out=lambda *_: None)
    assert imap.subjects() == SHIFT and imap.trash == []


def test_yes_prints_deleted_uids():
    imap = FakeGmail(SHIFT)
    lines = []
    assert gmail.delete_drafts(imap, ["2"], "KB 반입 메일", execute=True,
                               out=lines.append, expect_uids=["101"]) == [b"101"]
    assert lines[-1].startswith("지웠다: 1건 UID 101(")


def test_cli_passes_expect_uid(monkeypatch):
    """argparse 에서 delete_drafts 까지 --expect-uid 가 닿는다."""
    seen = {}
    monkeypatch.setattr(gmail, "load_config", lambda: {})
    monkeypatch.setattr(gmail, "connect_imap", lambda c: FakeGmail(SHIFT))
    monkeypatch.setattr(gmail, "delete_drafts",
                        lambda imap, seq, subj, execute, expect_uids: seen.update(
                            seq=seq, execute=execute, expect=expect_uids))
    monkeypatch.setattr(FakeGmail, "logout", lambda self: None, raising=False)
    monkeypatch.setattr(sys, "argv", ["gmail.py", "delete-draft", "2", "--subject", "x",
                                      "--yes", "--expect-uid", "101"])
    gmail.main()
    assert seen == {"seq": ["2"], "execute": True, "expect": ["101"]}
