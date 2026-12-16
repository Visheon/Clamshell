"""Unit tests for claude.py, with a fake Anthropic client (no network, no API key)."""

import unittest
from types import SimpleNamespace

from clamshell_relay.claude import ClaudeChat, ClaudeError, MAX_REPLY_CHARS, clean_for_3ds


def fake_response(text, stop_reason="end_turn"):
    """Shaped like the SDK's Message: a stop_reason and a list of content blocks."""
    blocks = [SimpleNamespace(type="thinking", thinking=""),
              SimpleNamespace(type="text", text=text)]
    return SimpleNamespace(stop_reason=stop_reason, content=blocks)


class FakeClient:
    def __init__(self, response):
        self.response = response
        self.calls = []
        self.messages = self  # so client.messages.create(...) lands on our create()

    async def create(self, **kwargs):
        self.calls.append(kwargs)
        return self.response


class CleanTests(unittest.TestCase):
    def test_strips_markdown_and_emoji(self):
        self.assertEqual(clean_for_3ds("## Hi\n**bold** `code` \U0001F600"), "Hi\nbold code")

    def test_caps_length(self):
        self.assertEqual(len(clean_for_3ds("a" * 5000)), MAX_REPLY_CHARS + 3)


class ChatTests(unittest.IsolatedAsyncioTestCase):
    async def test_returns_only_the_text(self):
        client = FakeClient(fake_response("Paris."))
        reply = await ClaudeChat(client).reply([{"role": "user", "content": "Capital of France?"}])
        self.assertEqual(reply, "Paris.")
        self.assertEqual(client.calls[0]["model"], "claude-haiku-5-5")

    async def test_refusal_becomes_an_error(self):
        with self.assertRaises(ClaudeError):
            await ClaudeChat(FakeClient(fake_response("", "refusal"))).reply([])

    async def test_cut_off_reply_is_marked(self):
        reply = await ClaudeChat(FakeClient(fake_response("Long", "max_tokens"))).reply([])
        self.assertEqual(reply, "Long [cut off]")


if __name__ == "__main__":
    unittest.main()