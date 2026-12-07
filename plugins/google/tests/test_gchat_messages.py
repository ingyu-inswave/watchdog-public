"""gchat 메시지 조회 조합 — 대화 창의 「이전 50건 더 보기」와 원문 맥락 점프가 기대는 필터·정렬(#605).

gchat 은 google 플러그인의 gapi 디렉터리에 살고 런타임이 google 전용 venv 라서, 머지 게이트가 도는 시스템 python 은 구글
라이브러리를 못 가져온다. 관제소 쪽 테스트(`test_chat_console.py`)는 CLI 호출을 가짜로 바꿔 끼우므로
이 조합을 한 줄도 재지 않는다. 그래서 구글 모듈을 가짜로 세워 두고 순수한 조합만 잰다.
"""
import argparse
import importlib
import json
import os
import sys
import types

import pytest

# 경로는 이 파일 기준 상대다 — `~` 로 박으면 워크트리에서 돌려도 본 체크아웃의 모듈을 물어 고친 코드를
# 한 줄도 안 잰다(이슈 #354 실측: 필터를 넣었는데 RED 가 안 떴다).
GAPI_DIR = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "gapi")

_FAKE_GOOGLE = {
    "google": (), "google.auth": (), "google.auth.transport": (),
    "google.auth.transport.requests": ("Request",),
    "google.oauth2": (), "google.oauth2.credentials": ("Credentials",),
    "google_auth_oauthlib": (), "google_auth_oauthlib.flow": ("InstalledAppFlow",),
    "googleapiclient": (), "googleapiclient.discovery": ("build",),
    "googleapiclient.errors": ("HttpError",),
}


@pytest.fixture
def gchat(monkeypatch):
    # gchat 은 구글 라이브러리가 없으면 venv python 으로 os.execv 한다. 가짜가 어긋나도 pytest
    # 프로세스가 갈아치워지지 않게 재실행 표식을 먼저 세운다(그러면 ImportError 로 멈춘다).
    monkeypatch.setenv("GCHAT_REEXEC", "1")
    for name, attrs in _FAKE_GOOGLE.items():
        mod = types.ModuleType(name)
        for attr in attrs:
            setattr(mod, attr, type(attr, (Exception,) if attr == "HttpError" else (object,), {}))
        monkeypatch.setitem(sys.modules, name, mod)
    monkeypatch.syspath_prepend(GAPI_DIR)
    monkeypatch.delitem(sys.modules, "gchat", raising=False)
    mod = importlib.import_module("gchat")
    assert os.path.dirname(os.path.abspath(mod.__file__)) == GAPI_DIR
    yield mod
    sys.modules.pop("gchat", None)


class _Service:
    """`service.spaces().messages().list(pageToken=…, **kw).execute()` 모양만 흉내 낸다.
    받은 인자를 적어 두고 `pages` 를 차례로 돌려준다."""

    def __init__(self, pages):
        self.pages, self.calls = list(pages), []

    def spaces(self):
        return self

    def messages(self):
        return self

    def list(self, **kw):
        self.calls.append(kw)
        page = self.pages.pop(0)
        return types.SimpleNamespace(execute=lambda: page)


def _page(*names, token=None):
    page = {"messages": [{"name": n} for n in names]}
    if token:
        page["nextPageToken"] = token
    return page


# ── list_messages ───────────────────────────────────────────────────────

@pytest.mark.parametrize("since, before, want_filter, want_order", [
    (None, None, None, "createTime DESC"),                                  # 최신 모드
    ("S", None, 'createTime > "S"', "createTime ASC"),                     # 점프의 뒤쪽
    (None, "B", 'createTime < "B"', "createTime DESC"),                    # 이전 더 보기·점프의 앞쪽
    ("S", "B", 'createTime > "S" AND createTime < "B"', "createTime DESC"),  # 구간 안 최신
])
def test_list_messages_filter_and_order(gchat, since, before, want_filter, want_order):
    svc = _Service([_page("m1", "m2")])
    gchat.list_messages(svc, "spaces/X", since=since, limit=50, before=before)
    (kw,) = svc.calls
    assert kw.get("filter") == want_filter
    assert kw["orderBy"] == want_order
    assert kw["parent"] == "spaces/X" and kw["pageSize"] == 50


def test_descending_pages_are_cut_at_limit_and_flipped_oldest_first(gchat):
    """before 가 있으면 API 가 최신부터 준다 — limit 에서 끊고 뒤집어야 결과가 오래된 순이 되고,
    대화 창이 조각을 그대로 위에 붙일 수 있다."""
    svc = _Service([_page("m9", "m8", token="p2"), _page("m7", "m6")])
    out = gchat.list_messages(svc, "spaces/X", limit=3, before="B")
    assert [m["name"] for m in out] == ["m7", "m8", "m9"]
    assert [c["pageToken"] for c in svc.calls] == [None, "p2"]


def test_since_only_keeps_ascending_order(gchat):
    svc = _Service([_page("m1", "m2", "m3")])
    out = gchat.list_messages(svc, "spaces/X", since="S", limit=2)
    assert [m["name"] for m in out] == ["m1", "m2"]


def test_since_with_newest_takes_latest_and_flips(gchat):
    """search 는 since 를 줘도 그 뒤 최신 limit 건을 훑어야 한다 — ASC 로 받으면 날짜 바로 뒤 가장
    오래된 limit 건만 보고 최근 메시지를 놓친다(#1703)."""
    svc = _Service([_page("m9", "m8", "m7")])
    out = gchat.list_messages(svc, "spaces/X", since="S", limit=2, newest=True)
    (kw,) = svc.calls
    assert kw["filter"] == 'createTime > "S"' and kw["orderBy"] == "createTime DESC"
    assert [m["name"] for m in out] == ["m8", "m9"]


# ── cmd_search ──────────────────────────────────────────────────────────

def test_cmd_search_scans_newest_and_prints_scanned_span(gchat, monkeypatch, capsys):
    """머리말은 훑은 첫·끝 시각을 찍고, limit 를 다 채운 공간은 그 앞을 안 훑었다고 알린다."""
    monkeypatch.setattr(gchat, "get_service", lambda: object())
    spaces = [{"name": "spaces/A", "displayName": "가"}, {"name": "spaces/B", "displayName": "나"}]
    monkeypatch.setattr(gchat, "list_spaces", lambda service: spaces)
    monkeypatch.setattr(gchat, "member_names", lambda service, space, **kw: {})
    data = {
        "spaces/A": [{"name": "a1", "createTime": "2026-11-05T01:00:00Z", "text": "배포 함"},
                     {"name": "a2", "createTime": "2026-11-11T02:00:00Z", "text": "배포 끝"}],
        "spaces/B": [{"name": "b1", "createTime": "2026-11-10T00:00:00Z", "text": "다른 말"}],
    }
    seen = []

    def fake_list(service, space, since=None, limit=None, before=None, newest=False):
        seen.append((space, since, limit, newest))
        return data[space]
    monkeypatch.setattr(gchat, "list_messages", fake_list)
    gchat.cmd_search(argparse.Namespace(query="배포", since="2026-11-01", limit_per_space=2))
    out, err = capsys.readouterr()
    assert all(newest for *_, newest in seen)
    assert seen[0][1] == "2026-11-01T00:00:00+09:00"
    assert "# 가 (spaces/A) — 2건 / 훑은 2건 11-05 10:00 ~ 11-11 11:00 · 그 앞은 안 훑음" in out
    assert "나" not in out
    assert "총 2건" in err and "그 앞을 안 훑은 공간 1곳" in err
    assert "앞은 안 훑음(늘리려면 --limit-per-space): 가 11-05 10:00~" in err


def test_cmd_search_names_cut_space_without_hits(gchat, monkeypatch, capsys):
    """걸린 메시지가 없는 공간은 머리말이 안 찍힌다 — 잘렸으면 끝 줄에 이름이 나와야 빠진 구간이 보인다."""
    monkeypatch.setattr(gchat, "get_service", lambda: object())
    monkeypatch.setattr(gchat, "list_spaces", lambda service: [{"name": "spaces/B", "displayName": "부산"}])
    monkeypatch.setattr(gchat, "member_names", lambda service, space, **kw: {})
    msgs = [{"name": "b1", "createTime": "2026-11-10T00:00:00Z", "text": "다른 말"},
            {"name": "b2", "createTime": "2026-11-11T00:00:00Z", "text": "또 다른 말"}]
    monkeypatch.setattr(gchat, "list_messages", lambda *a, **kw: msgs)
    gchat.cmd_search(argparse.Namespace(query="배포", since="2026-11-01", limit_per_space=2))
    out, err = capsys.readouterr()
    assert out == ""
    assert "총 0건" in err and "부산 11-10 09:00~" in err


def test_scanned_span_without_cut(gchat):
    msgs = [{"createTime": "2026-11-05T01:00:00Z"}]
    assert gchat.scanned_span(msgs, 200) == "훑은 1건 11-05 10:00 ~ 11-05 10:00"
    assert gchat.scanned_span([], 200) == "훑은 0건"


# ── message_json ────────────────────────────────────────────────────────

def test_message_json_mine_needs_my_id(gchat):
    """내 ID 를 못 구했으면(me="") 발신자가 빈 메시지도 내 것이 아니다. `"" == ""` 로 참이 되면
    카드·첨부만 있는 메시지가 오른쪽에 붙는다."""
    def mine(m, me):
        return gchat.message_json(m, {}, me)["mine"]
    by_1 = {"name": "m1", "sender": {"name": "users/1"}}
    assert mine(by_1, "users/1") is True
    assert mine(by_1, "users/2") is False
    assert mine(by_1, "") is False
    assert mine({"name": "m2"}, "") is False


def test_message_json_keeps_old_fields_and_adds_thread_reply(gchat):
    m = {"name": "m1", "createTime": "2026-09-15T01:00:00Z", "sender": {"name": "users/1"},
         "text": "", "formattedText": "f", "threadReply": True, "attachment": [{}, {}]}
    got = gchat.message_json(m, {"users/1": "시험 사용자 <t@example.com>"}, "users/9")
    assert got == {"name": "m1", "at": "2026-09-15T01:00:00Z", "sender_id": "users/1",
                   "sender": "시험 사용자 <t@example.com>", "text": "f", "attachments": 2,
                   "mine": False, "thread_reply": True}
    assert gchat.message_json({"name": "m2"}, {}, "")["thread_reply"] is False


# ── cmd_messages ────────────────────────────────────────────────────────

def _wire(gchat, monkeypatch, msgs, my_uid):
    seen = {}
    monkeypatch.setattr(gchat, "get_service", lambda: object())
    monkeypatch.setattr(gchat, "resolve_space", lambda service, space: space)

    def fake_list(service, space, since=None, limit=None, before=None):
        seen.update(space=space, since=since, limit=limit, before=before)
        return msgs
    monkeypatch.setattr(gchat, "list_messages", fake_list)
    monkeypatch.setattr(gchat, "member_names", lambda service, space, **kw: {})
    monkeypatch.setattr(gchat, "_my_uid", my_uid)
    return seen


def _args(**kw):
    base = dict(space="spaces/X", since=None, before=None, limit=50, json=True)
    base.update(kw)
    return argparse.Namespace(**base)


def _json_lines(capsys):
    return [json.loads(line) for line in capsys.readouterr().out.splitlines() if line.strip()]


def test_cmd_messages_folds_my_id_failure_and_passes_before(gchat, monkeypatch, capsys):
    """내 ID 조회가 예외를 내면 `mine` 만 전부 거짓이 되고 조회는 산다 — 대화 창이 통째로 실패하면
    안 된다. `--before` 는 parse_since(KST 기준)를 거쳐 list_messages 로 간다."""
    def boom(service=None):
        raise RuntimeError("members 403")
    seen = _wire(gchat, monkeypatch, [{"name": "m1", "sender": {"name": "users/1"}}], boom)
    gchat.cmd_messages(_args(before="2026-09-15T10:00:00"))
    assert [(j["name"], j["mine"]) for j in _json_lines(capsys)] == [("m1", False)]
    assert seen["before"] == "2026-09-15T10:00:00+09:00" and seen["since"] is None


def test_cmd_messages_marks_mine_with_my_id(gchat, monkeypatch, capsys):
    msgs = [{"name": "m1", "sender": {"name": "users/1"}}, {"name": "m2", "sender": {"name": "users/2"}}]
    _wire(gchat, monkeypatch, msgs, lambda service=None: "users/2")
    gchat.cmd_messages(_args())
    assert [(j["name"], j["mine"]) for j in _json_lines(capsys)] == [("m1", False), ("m2", True)]
