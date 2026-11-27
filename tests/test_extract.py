import json
from unittest.mock import patch

from desk.extract import extract


MESSAGE = {
    "id": "mail-1", "thread": "thread-1", "sender": "Ada <ada@example.test>",
    "order_ref": "BSP-123", "subject": "Damaged item", "body": "The fitting arrived cracked.",
    "received_at": "2026-11-27T10:00:00Z",
    "attachments": [{"id": "photo-1", "name": "crack.jpg", "mime": "image/jpeg", "data": "/9j/AA=="}],
}


def test_offline_uses_saved_observations_and_preserves_evidence():
    message = {**MESSAGE, "saved": {"observations": [
        {"field": "reason", "value": "damage", "source_id": "mail-1", "source_type": "email"},
        {"field": "damage_photo", "value": True, "source_id": "photo-1", "source_type": "attachment"},
    ], "issues": []}}
    assert extract(message, "offline") == {"observations": message["saved"]["observations"], "issues": [], "mode": "offline"}


def test_offline_without_saved_data_never_claims_a_live_extraction():
    result = extract(MESSAGE, "offline")
    assert result["observations"] == []
    assert result["mode"] == "offline"
    assert any("saved" in issue.lower() for issue in result["issues"])


def test_rejects_unknown_fields_and_untraceable_sources():
    message = {**MESSAGE, "saved": {"observations": [
        {"field": "reason", "value": "damage", "source_id": "mail-1", "source_type": "email"},
        {"field": "refund_approved", "value": True, "source_id": "mail-1", "source_type": "email"},
        {"field": "damage_photo", "value": True, "source_id": "photo-2", "source_type": "attachment"},
        {"field": "reason", "value": "mystery", "source_id": "mail-1", "source_type": "email"},
    ]}}
    result = extract(message, "offline")
    assert result["observations"] == [message["saved"]["observations"][0]]
    assert len(result["issues"]) == 3


def test_live_without_api_key_reports_unavailable_and_does_not_use_saved_data():
    message = {**MESSAGE, "saved": {"observations": [
        {"field": "reason", "value": "damage", "source_id": "mail-1", "source_type": "email"}
    ]}}
    with patch.dict("os.environ", {}, clear=True):
        result = extract(message, "live")
    assert result["observations"] == []
    assert result["mode"] == "live"
    assert any("api key" in issue.lower() for issue in result["issues"])


def test_live_sends_email_and_image_and_validates_model_result():
    class Response:
        def __enter__(self): return self
        def __exit__(self, *_): return False
        def read(self):
            payload = {"choices": [{"message": {"content": json.dumps({"observations": [
                {"field": "reason", "value": "damage", "source_id": "mail-1", "source_type": "email"},
                {"field": "damage_photo", "value": True, "source_id": "photo-1", "source_type": "attachment"},
            ], "issues": []})}}]}
            return json.dumps(payload).encode()

    def fake_urlopen(request, timeout):
        body = json.loads(request.data)
        content = body["messages"][1]["content"]
        assert "mail-1" in content[0]["text"]
        assert any(part.get("image_url", {}).get("url", "").startswith("data:image/jpeg;base64,") for part in content)
        assert timeout > 0
        return Response()

    with patch.dict("os.environ", {"OPENAI_API_KEY": "test-key"}), patch("urllib.request.urlopen", side_effect=fake_urlopen):
        result = extract(MESSAGE, "live")
    assert result == {"observations": [
        {"field": "reason", "value": "damage", "source_id": "mail-1", "source_type": "email"},
        {"field": "damage_photo", "value": True, "source_id": "photo-1", "source_type": "attachment"},
    ], "issues": [], "mode": "live"}


def test_malformed_model_observation_is_reported_instead_of_crashing():
    message = {**MESSAGE, "saved": {"observations": [
        {"field": ["reason"], "value": "damage", "source_id": "mail-1", "source_type": "email"},
        {"field": "reason", "value": ["damage"], "source_id": "mail-1", "source_type": "email"},
    ]}}
    result = extract(message, "offline")
    assert result["observations"] == []
    assert len(result["issues"]) == 2


def test_unsupported_live_attachment_is_flagged_for_review():
    message = {**MESSAGE, "attachments": [{"id": "file-1", "name": "note.pdf", "mime": "application/pdf", "data": "JVBERg=="}]}

    class Response:
        def __enter__(self): return self
        def __exit__(self, *_): return False
        def read(self): return b'{"choices":[{"message":{"content":"{\\"observations\\":[],\\"issues\\":[]}"}}]}'

    def fake_urlopen(request, timeout):
        content = json.loads(request.data)["messages"][1]["content"]
        assert len(content) == 1
        return Response()

    with patch.dict("os.environ", {"OPENAI_API_KEY": "test-key"}), patch("urllib.request.urlopen", side_effect=fake_urlopen):
        result = extract(message, "live")
    assert result["observations"] == []
    assert any("file-1" in issue and "review" in issue for issue in result["issues"])
