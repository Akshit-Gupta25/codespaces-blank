import json

from app.history import build_history_window, response_to_text


def test_structured_answers_become_plain_text():
    answer = {"summary": "Use binary search.", "sections": [
        {"heading": "Fix", "style": "actions", "items": [{"title": "Sort first", "detail": "O(n log n)"}]},
        {"heading": "Example", "style": "code", "text": "bisect(a, x)"},
    ]}
    text = response_to_text(answer)
    assert "{" not in text
    assert "Use binary search." in text and "- Sort first: O(n log n)" in text and "bisect(a, x)" in text


def test_json_strings_from_old_clients_are_flattened():
    window = build_history_window([{"role": "assistant", "content": json.dumps({"summary": "Old answer", "findings": ["F1"]})}], 1000)
    assert window == "AURA: Old answer - F1"


def test_window_keeps_newest_messages_within_budget_in_order():
    messages = [{"role": "user" if i % 2 == 0 else "assistant", "content": f"message {i} " + "x" * 80} for i in range(20)]
    window = build_history_window(messages, 500)
    lines = window.split("\n")
    assert len(window) <= 500
    assert lines[-1].startswith("AURA: message 19")
    assert [line.split()[2] for line in lines] == ["15", "16", "17", "18", "19"]


def test_long_messages_are_truncated_and_secrets_redacted():
    window = build_history_window([{"role": "user", "content": "password=hunter2 " + "y" * 5000}], 10000, per_message_chars=200)
    assert "hunter2" not in window
    assert len(window) <= 210 and window.endswith("...")
