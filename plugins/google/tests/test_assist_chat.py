"""비서 「채팅」 절(#2348 판 2 Task 4, 판단 31·33·57~61) — 활동 순 위 여섯 방을 행 → 판 부품(#2308)으로 낸다.

가짜는 `chat._run` 하나다(`test_chat_console.py` 꼴) — argv 에 `spaces` 가 있으면 공간 jsonl, `messages` 면 그 방의
메시지 jsonl 을 `--limit` 값만큼 낸다. 네트워크는 타지 않는다. cache 는 루트 conftest 가 시험마다 격리한다."""
import datetime
import json
import re

import pytest

import ghelpers  # noqa: F401 — 플러그인·관제소 루트·핵심 tests 를 sys.path 에 얹는다

import chat  # noqa: E402
import tracker  # noqa: E402

fragment = ghelpers.fragment

# 받은 순서는 섞고 활동 시각은 S7 이 가장 최근 — 활동 순은 S7, S6, …, S0 이다
_ORDER = [3, 0, 7, 5, 1, 6, 2, 4]


@pytest.fixture(autouse=True)
def _tmp_db(tmp_path, monkeypatch):
    monkeypatch.setattr(tracker, "DB_PATH", str(tmp_path / "t.db"))


def _jsonl(rows):
    return "".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows)


class FakeChat:
    def __init__(self):
        self.limits, self.fail, self.label, self.text = [], "", "", ""
        self.spaces_calls = 0
        now = datetime.datetime.now(chat.KST)
        self.active = {i: (now - datetime.timedelta(hours=10 - i)).isoformat(timespec="seconds")
                       for i in range(8)}

    def __call__(self, argv):
        if "spaces" in argv:
            self.spaces_calls += 1
            return _jsonl([{"name": f"spaces/S{i}", "type": "SPACE",
                            "label": self.label or f"방 {i}", "last_active": self.active[i]}
                           for i in _ORDER])
        space = argv[argv.index("messages") + 1]
        limit = int(argv[argv.index("--limit") + 1])
        self.limits.append(limit)
        if self.fail in (space, "*"):                 # "*" — 모든 방이 실패
            raise RuntimeError("권한 없음")
        now = datetime.datetime.now(chat.KST)
        return _jsonl([{"name": f"{space}/messages/{n}",
                        "at": (now - datetime.timedelta(minutes=limit - n)).isoformat(timespec="seconds"),
                        "sender_id": "users/1", "sender": "홍길동 <h@example.com>",
                        "text": self.text or f"메시지 {n}", "attachments": 0}
                       for n in range(limit)])


@pytest.fixture
def fake_chat(monkeypatch):
    fake = FakeChat()
    monkeypatch.setattr(chat, "_run", fake)
    return fake


def test_six_rooms_by_activity(fake_chat):
    html = chat.render_assist_chat_fragment()
    keys = re.findall(r'data-key="chat-(spaces/S\d)"', html)
    assert keys == ["spaces/S7", "spaces/S6", "spaces/S5", "spaces/S4", "spaces/S3", "spaces/S2"]  # 픽스처의 활동 순


def test_row_panel_lines_and_primary(fake_chat):
    html = chat.render_assist_chat_fragment()
    row = html[html.index('data-key="chat-spaces/S7"'):]
    room = "/assist/chat?space=spaces/S7&amp;label="
    assert "메시지 골라 이슈에 붙이기" in row and "이 방을 이슈에 구독" in row
    assert re.search(r'data-rp-primary><a class="mi" href="' + re.escape(room), row) and "방 전체 열기" in row


def test_row_lines_both_open_the_room(fake_chat):
    """판의 줄 둘도 주 동작과 같은 방 주소로 간다(판단 30) — 고르기·구독은 방 화면에서 한다."""
    html = chat.render_assist_chat_fragment()
    row = html[html.index('data-key="chat-spaces/S7"'):html.index('data-key="chat-spaces/S6"')]
    assert row.count('href="/assist/chat?space=spaces/S7&amp;label=') == 3
    assert "rp-list" in html


def test_panel_shows_five_latest_messages(fake_chat):
    html = chat.render_assist_chat_fragment()
    assert fake_chat.limits == [5] * 6                 # 방마다 --limit 5
    info = html[html.index('class="rp-info"'):]
    assert info.count("메시지 ") >= 5


def test_panel_message_line_has_sender_and_time(fake_chat):
    html = chat.render_assist_chat_fragment()
    row = html[html.index('data-key="chat-spaces/S7"'):html.index('data-key="chat-spaces/S6"')]
    info = row[row.index('class="rp-info"'):]
    assert "홍길동" in info and "h@example.com" not in info
    assert re.search(r"\d\d:\d\d", info)


def test_room_list_door_and_title(fake_chat):
    html = chat.render_assist_chat_fragment()
    assert 'href="/assist/chat">' in html and "방 모두 보기" in html and "채팅" in html and "대화" not in html


def test_spaces_failure_keeps_room_list_door(monkeypatch):
    monkeypatch.setattr(chat, "_run", lambda argv: (_ for _ in ()).throw(RuntimeError("auth 만료")))
    html = chat.render_assist_chat_fragment()
    assert "auth 만료" in html and 'href="/assist/chat">' in html


def test_one_room_failure_does_not_drop_the_row(fake_chat):
    fake_chat.fail = "spaces/S7"
    html = chat.render_assist_chat_fragment()
    assert 'data-key="chat-spaces/S7"' in html and "메시지를 못 가져왔다" in html


def test_all_rooms_failing_refresh_keeps_cached_previews(fake_chat):
    """방이 다 실패한 새로고침은 실패다 — 캐시를 덮지 않고 낡은 미리보기 위에 「갱신 실패」를 단다(캐시 계약
    「실패는 캐시에 남기지 않는다」). 다음 캐시 조회도 옛 미리보기를 낸다."""
    chat.render_assist_chat_fragment()
    fake_chat.fail = "*"
    html = chat.render_assist_chat_fragment(fresh=True)
    assert "갱신 실패(권한 없음)" in html and "메시지 4" in html and "메시지를 못 가져왔다" not in html
    again = chat.render_assist_chat_fragment()
    assert "메시지 4" in again and "메시지를 못 가져왔다" not in again


def test_some_rooms_failing_refresh_keeps_their_cached_previews(fake_chat):
    """방 일부만 실패한 새로고침은 성공이지만, 실패한 방은 캐시에 있던 미리보기를 잇는다 — 실패 판으로 좋은 값을
    10분 덮지 않는다(위 「모두 실패」의 작은 꼴, 리뷰 Minor 1). 캐시에 없던 방만 사유를 낸다."""
    chat.render_assist_chat_fragment()
    fake_chat.fail = "spaces/S6"
    fake_chat.text = "새 글"
    for _ in range(2):                                   # 같은 방이 거듭 실패해도 사유가 지워지지 않는다(재리뷰 Important)
        html = chat.render_assist_chat_fragment(fresh=True)
        s6 = html.split('data-key="chat-spaces/S6"', 1)[1].split('data-key="chat-spaces/S5"', 1)[0]
        assert "메시지 4" in s6 and "메시지를 못 가져왔다" not in s6
        assert "갱신 실패 — 권한 없음" in s6
        assert "새 글" in html                           # 나머지 방은 새 값이다
    again = chat.render_assist_chat_fragment()           # 캐시에서 읽어도 사유가 남는다
    assert "갱신 실패 — 권한 없음" in again


def test_room_messages_are_fetched_in_parallel(fake_chat, monkeypatch):
    """방 메시지는 동시에 받는다 — 순차면 새로고침이 방 수만큼 gchat 왕복을 기다린다(사본 콘솔 실측 22.7초).
    공간 목록은 먼저 혼자 받는다(그 호출이 토큰을 갱신해 두어 병렬 호출이 토큰 파일을 함께 쓰지 않는다)."""
    import threading
    import time
    seen, lock, peak = [0], threading.Lock(), [0]
    orig = fake_chat.__call__

    def slow(argv):
        if "messages" in argv:
            with lock:
                seen[0] += 1
                peak[0] = max(peak[0], seen[0])
            time.sleep(0.05)
            with lock:
                seen[0] -= 1
        return orig(argv)
    monkeypatch.setattr(chat, "_run", slow)
    chat.fetch_room_previews()
    assert peak[0] > 1


def test_empty_room_says_so(fake_chat, monkeypatch):
    real = fake_chat.__call__
    monkeypatch.setattr(chat, "_run", lambda argv: "" if "messages" in argv else real(argv))
    html = chat.render_assist_chat_fragment()
    assert "메시지가 없다." in html


def test_labels_and_messages_are_escaped(fake_chat):
    fake_chat.label = "<b>방</b>"; fake_chat.text = "<script>x</script>"
    html = chat.render_assist_chat_fragment()
    assert "<b>방</b>" not in html and "<script>x" not in html


def test_rooms_are_cached_and_fresh_skips_cache(fake_chat):
    """일정·메일 조각과 같은 SWR 계약 — 두 번째 그리기는 캐시(`assist-chat`)에서, `fresh` 는 다시 받는다."""
    chat.render_assist_chat_fragment()
    chat.render_assist_chat_fragment()
    assert fake_chat.spaces_calls == 1
    chat.render_assist_chat_fragment(fresh=True)
    assert fake_chat.spaces_calls == 2


def test_fragment_route(fake_chat):
    code, body = fragment("assist-chat", {}, False)
    assert code == 200 and 'data-key="chat-spaces/S7"' in body and "<html" not in body
    code, body = fragment("assist-chat", {"fresh": ["1"]}, False)
    assert code == 200 and fake_chat.spaces_calls == 2


def test_assist_page_order_mail_then_chat_then_memo():
    import assist
    html = assist.render_assist_page("tok")
    assert html.index("/fragment/assist-mail") < html.index("/fragment/assist-chat") < html.index("인박스에 조각으로 담긴다")
