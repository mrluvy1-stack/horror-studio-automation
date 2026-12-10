from app import notifications


class FakeResponse:
    status = 200
    def __enter__(self):
        return self
    def __exit__(self, *args):
        return False


def test_notifications_are_disabled_without_bot_credentials(monkeypatch):
    monkeypatch.setattr(notifications.settings, "telegram_bot_token", "")
    monkeypatch.setattr(notifications.settings, "telegram_allowed_user_id", "123")
    assert notifications.send_telegram_message("hello") is False


def test_notification_sends_to_owner_chat(monkeypatch):
    monkeypatch.setattr(notifications.settings, "telegram_bot_token", "secret-token")
    monkeypatch.setattr(notifications.settings, "telegram_allowed_user_id", "12345")
    captured = {}
    def fake_urlopen(request, timeout):
        captured["url"] = request.full_url
        captured["body"] = request.data.decode()
        captured["timeout"] = timeout
        return FakeResponse()
    monkeypatch.setattr(notifications, "urlopen", fake_urlopen)
    assert notifications.send_telegram_message("scheduled") is True
    assert captured["url"].endswith("/sendMessage")
    assert '"chat_id": "12345"' in captured["body"]
    assert captured["timeout"] == 12
