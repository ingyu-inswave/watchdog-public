import io
import sinks


class _Resp(io.BytesIO):
    status = 204

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


def test_discord_send_posts_json_content_to_webhook():
    seen = {}

    def fake_urlopen(req, timeout):
        seen["url"] = req.full_url
        seen["body"] = req.data.decode()
        return _Resp()

    ok = sinks.discord_send({"kind": "other", "title": "제목", "body": "본문", "url": "https://x/1",
                             "prio": 4, "tags": []}, urlopen=fake_urlopen, webhook="https://hook/1")
    assert ok is True
    assert seen["url"] == "https://hook/1"
    assert "제목" in seen["body"] and "https://x/1" in seen["body"]


def test_discord_send_without_webhook_file_returns_false(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(sinks, "WEBHOOK_PATH", str(tmp_path / "none"))
    assert sinks.discord_send({"title": "t", "prio": 3}, urlopen=lambda *a, **k: _Resp()) is False
    assert "웹훅 파일이 없다" in capsys.readouterr().err


def test_discord_send_swallows_transport_error():
    def boom(req, timeout):
        raise OSError("429")
    assert sinks.discord_send({"title": "t", "prio": 3}, urlopen=boom, webhook="https://hook/1") is False


def test_format_note_caps_length_and_marks_priority():
    text = sinks.format_note({"title": "t", "body": "x" * 5000, "url": "", "prio": 5})
    assert text.startswith("🔴 **t**") and len(text) <= 1900
