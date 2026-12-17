"""Unit tests for claude.py, with a fake Anthropic client (no network, no API key)."""

import unittest
from types import SimpleNamespace

from clamshell_relay.claude import (ClaudeChat, ClaudeError, MAX_REPLY_CHARS, build_tool,
                                    clean_for_3ds)
from clamshell_relay.config import STARTER_CONFIG, parse_deck


def fake_response(text, stop_reason="end_turn"):
    """Shaped like the SDK's Message: a stop_reason and a list of content blocks."""
    blocks = [SimpleNamespace(type="thinking", thinking=""),
              SimpleNamespace(type="text", text=text)]
    return SimpleNamespace(stop_reason=stop_reason, content=blocks)


def tool_call(ids, call_id="toolu_1"):
    """A response where Claude calls run_actions with these button ids."""
    blocks = [SimpleNamespace(type="text", text="On it."),
              SimpleNamespace(type="tool_use", id=call_id, name="run_actions",
                              input={"buttons": ids})]
    return SimpleNamespace(stop_reason="tool_use", content=blocks)


class FakeClient:
    def __init__(self, *responses):
        self.responses = list(responses)   # handed out one per request, in order
        self.calls = []
        self.messages = self  # so client.messages.create(...) lands on our create()

    async def create(self, **kwargs):
        self.calls.append(kwargs)
        return self.responses.pop(0)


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


class ToolTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        deck, _ = parse_deck(STARTER_CONFIG)
        self.tool = build_tool(deck.claude_buttons())
        self.pressed = []

    async def run_tool(self, tool_input):
        self.pressed.append(tool_input["buttons"])
        return "spotify: done, opened"

    def test_tool_is_strict_with_an_enum_of_ids(self):
        self.assertTrue(self.tool["strict"])
        items = self.tool["input_schema"]["properties"]["buttons"]["items"]
        self.assertIn("spotify", items["enum"])
        self.assertIn("- spotify: Open the Spotify app", self.tool["description"])
        self.assertFalse(self.tool["input_schema"]["additionalProperties"])

    def test_no_buttons_means_no_tool(self):
        self.assertIsNone(build_tool([]))

    async def test_tool_round_trip(self):
        client = FakeClient(tool_call(["spotify"]), fake_response("Opened Spotify."))
        question = [{"role": "user", "content": "open spotify"}]
        reply = await ClaudeChat(client).reply(question, self.tool, self.run_tool)
        self.assertEqual(reply, "Opened Spotify.")
        self.assertEqual(self.pressed, [["spotify"]])
        self.assertEqual(client.calls[0]["tool_choice"], {"type": "auto"})
        # The second request carries Claude's tool call and our result.
        second = client.calls[1]["messages"]
        self.assertEqual(second[1]["role"], "assistant")
        self.assertEqual(second[2]["content"][0]["tool_use_id"], "toolu_1")
        self.assertEqual(second[2]["content"][0]["content"], "spotify: done, opened")
        self.assertEqual(len(question), 1)   # the caller's list was not changed

    async def test_rounds_are_limited(self):
        client = FakeClient(tool_call(["spotify"]), tool_call(["spotify"]),
                            tool_call(["spotify"]), fake_response(""))
        reply = await ClaudeChat(client).reply([], self.tool, self.run_tool)
        self.assertEqual(reply, "Done.")   # empty final answer after presses
        self.assertEqual(client.calls[-1]["tool_choice"], {"type": "none"})
        self.assertEqual(len(self.pressed), 3)

    async def test_plain_chat_sends_no_tools(self):
        client = FakeClient(fake_response("Hi."))
        await ClaudeChat(client).reply([{"role": "user", "content": "hi"}])
        self.assertNotIn("tools", client.calls[0])


if __name__ == "__main__":
    unittest.main()