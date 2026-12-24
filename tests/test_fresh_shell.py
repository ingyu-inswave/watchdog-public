"""셸 `<body>` 의 신선도 속성(이슈 #20004 설계 2.2-4·2.3) — 그릴 때의 기동 id·변경 번호와 화면이 보는 낱말."""
import re

import changes
import ui


def _body(h):
    return re.search(r"<body[^>]*>", h).group(0)


def test_every_page_carries_boot_and_seq(monkeypatch):
    monkeypatch.setattr(changes, "_W", None)
    stamp = f'data-fresh-seq="0" data-fresh-boot="{changes.BOOT}"'
    assert _body(ui.page("x", "", chrome=True)) == f'<body {stamp} data-codewin="mid" data-linkwin="mid">'
    assert _body(ui.page("x", "", chrome=False)) == f'<body class="nochrome" {stamp} data-codewin="mid" data-linkwin="mid">'


def test_fresh_words_follow_the_stamp(monkeypatch):
    monkeypatch.setattr(changes, "_W", None)
    h = ui.page("x", "", chrome=True, fresh="issues decisions")
    assert _body(h) == f'<body data-fresh-seq="0" data-fresh-boot="{changes.BOOT}" data-fresh="issues decisions" data-codewin="mid" data-linkwin="mid">'


def test_stamp_comes_from_the_running_watcher(monkeypatch):
    class W:
        def stamp(self, sync=False):
            assert sync is True             # 그리기 직전 한 번 잰다 — 자기 쓰기 뒤 깜빡임 막기
            return "abcd1234", 7
    monkeypatch.setattr(changes, "_W", W())
    assert 'data-fresh-seq="7" data-fresh-boot="abcd1234"' in _body(ui.page("x", ""))


def test_page_uses_the_stamp_taken_at_request_start(tmp_path, monkeypatch):
    """들머리 뒤·그리기 앞에 커밋된 쓰기는 번호 밖이다 — 첫 긴 대기가 곧바로 민다(최종 리뷰 I1)."""
    import tracker
    p = str(tmp_path / "t.db")
    c = tracker.connect(p)
    iid = tracker.create(c, "가", size="S")
    w = changes.Watcher(p, boot="b0")
    w.poll()
    monkeypatch.setattr(changes, "_W", w)
    tracker.update(c, iid, state="doing")          # 앞선 POST 의 자기 쓰기 — 들머리 sync 가 잡는다
    changes.begin()
    try:
        assert changes.stamp() == ("b0", 1)
        tracker.update(c, iid, state="open")       # 그리는 사이에 다른 연결이 커밋
        assert 'data-fresh-seq="1" data-fresh-boot="b0"' in _body(ui.page("x", ""))
    finally:
        changes.end()
    assert changes.stamp() == ("b0", 2)            # 그 쓰기는 다음 번호 — 긴 대기가 받는다
    assert w.since(1, "b0")["kinds"] == ["issues"]
    c.close()


def test_begin_without_watcher_opens_no_file(monkeypatch):
    monkeypatch.setattr(changes, "_W", None)
    changes.begin()
    try:
        assert _body(ui.page("x", "")) == f'<body data-fresh-seq="0" data-fresh-boot="{changes.BOOT}" data-codewin="mid" data-linkwin="mid">'
    finally:
        changes.end()
    assert getattr(changes._REQ, "held", None) is None
