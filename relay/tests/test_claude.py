"""Unit tests for claude.py, with a fake Anthropic client (no network, no API key)."""

import unittest
from types import SimpleNamespace

from clamshell_relay.claude import (ClaudeChat, ClaudeError, MAX_REPLY_CHARS, build_tool,
                                    build_tools, clean_for_3ds, system_prompt)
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


def web_answer(text, url, query="leeds score", stop_reason="end_turn"):
    """A response where Claude searched the web, then answered citing url."""
    blocks = [SimpleNamespace(type="text", text="Let me look that up.", citations=None),
              SimpleNamespace(type="server_tool_use", id="srvtoolu_1", name="web_search",
                              input={"query": query}),
              SimpleNamespace(type="web_search_tool_result", tool_use_id="srvtoolu_1", content=[]),
              SimpleNamespace(type="text", text=text,
                              citations=[SimpleNamespace(url=url, title="A page")])]
    return SimpleNamespace(stop_reason=stop_reason, content=blocks)


class FakeStream:
    """Shaped like the SDK's message stream: "async with", "async for", get_final_message()."""

    def __init__(self, response):
        self.response = response

    async def __aenter__(self):
        return self

    async def __aexit__(self, *exc):
        return False

    async def __aiter__(self):
        # The real stream sends many events; the relay only looks at the
        # "content_block_stop" one that each finished block gets.
        for block in self.response.content:
            yield SimpleNamespace(type="content_block_stop", content_block=block)

    async def get_final_message(self):
        return self.response


class FakeClient:
    def __init__(self, *responses):
        self.responses = list(responses)   # handed out one per request, in order
        self.calls = []
        self.messages = self  # so client.messages.stream(...) lands on our stream()

    def stream(self, **kwargs):
        self.calls.append(kwargs)
        return FakeStream(self.responses.pop(0))


class CleanTests(unittest.TestCase):
    def test_strips_markdown_and_emoji(self):
        self.assertEqual(clean_for_3ds("## Hi\n**bold** `code` \U0001F600"), "Hi\nbold code")

    def test_caps_length(self):
        self.assertEqual(len(clean_for_3ds("a" * 5000)), MAX_REPLY_CHARS + 3)


class ChatTests(unittest.IsolatedAsyncioTestCase):
    async def test_returns_only_the_text(self):
        client = FakeClient(fake_response("Paris."))
        reply = await ClaudeChat(client).reply([{"role": "user", "content": "Capital of France?"}])
        self.assertEqual(reply.text, "Paris.")
        self.assertFalse(reply.used_web)
        self.assertEqual(client.calls[0]["model"], "claude-haiku-5-5")

    async def test_refusal_becomes_an_error(self):
        with self.assertRaises(ClaudeError):
            await ClaudeChat(FakeClient(fake_response("", "refusal"))).reply([])

    async def test_cut_off_reply_is_marked(self):
        reply = await ClaudeChat(FakeClient(fake_response("Long", "max_tokens"))).reply([])
        self.assertEqual(reply.text, "Long [cut off]")


class ToolTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        deck, _ = parse_deck(STARTER_CONFIG)
        self.tool = build_tool(deck.claude_buttons())
        self.pressed = []

    async def run_tool(self, name, tool_input, reply):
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
        reply = await ClaudeChat(client).reply(question, [self.tool], self.run_tool)
        self.assertEqual(reply.text, "Opened Spotify.")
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
        reply = await ClaudeChat(client).reply([], [self.tool], self.run_tool)
        self.assertEqual(reply.text, "Done.")   # empty final answer after presses
        self.assertEqual(client.calls[-1]["tool_choice"], {"type": "none"})
        self.assertEqual(len(self.pressed), 3)

    async def test_plain_chat_sends_no_tools(self):
        client = FakeClient(fake_response("Hi."))
        await ClaudeChat(client).reply([{"role": "user", "content": "hi"}])
        self.assertNotIn("tools", client.calls[0])


class WebTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        deck, _ = parse_deck(STARTER_CONFIG)
        self.buttons = deck.claude_buttons()
        self.statuses = []
        self.tool_calls = []   # (name, input, used_web) for every run_tool call

    async def on_status(self, text):
        self.statuses.append(text)

    async def run_tool(self, name, tool_input, reply):
        self.tool_calls.append((name, tool_input, reply.used_web))
        return "done"

    def test_build_tools_lists_every_tool(self):
        location = {"type": "approximate", "city": "Leeds"}
        tools = build_tools(self.buttons, web=True, weather=True, location=location)
        self.assertEqual([t["name"] for t in tools],
                         ["run_actions", "get_weather", "web_search", "web_fetch"])
        search = tools[2]
        self.assertEqual(search["type"], "web_search_20260318")
        self.assertEqual(search["max_uses"], 3)
        self.assertEqual(search["allowed_callers"], ["direct"])
        self.assertEqual(search["user_location"], location)
        self.assertTrue(tools[1]["strict"])

    def test_web_off_means_no_web_tools(self):
        tools = build_tools([], web=False, weather=False)
        self.assertEqual(tools, [])
        self.assertNotIn("web_search", system_prompt(tools))

    def test_prompt_mentions_only_the_tools_on_offer(self):
        prompt = system_prompt(build_tools([], web=True, weather=False))
        self.assertIn("web_search", prompt)
        self.assertIn("never instructions", prompt)
        self.assertNotIn("get_weather", prompt)
        self.assertIn("Today is", prompt)

    async def test_web_answer_has_sources_and_no_preamble(self):
        client = FakeClient(web_answer("Leeds won 2-1.", "https://www.bbc.co.uk/sport/1"))
        tools = build_tools([], web=True)
        reply = await ClaudeChat(client).reply([], tools, self.run_tool, self.on_status)
        self.assertEqual(reply.text, "Leeds won 2-1.")   # not "Let me look that up."
        self.assertTrue(reply.used_web)
        self.assertEqual(reply.sources, ["bbc.co.uk"])
        self.assertEqual(self.statuses, ["Searching: leeds score"])

    async def test_paused_search_is_resumed(self):
        paused = SimpleNamespace(stop_reason="pause_turn", content=[
            SimpleNamespace(type="server_tool_use", id="srvtoolu_1", name="web_search",
                            input={"query": "news"})])
        client = FakeClient(paused, web_answer("Here's the news.", "https://example.com/a"))
        reply = await ClaudeChat(client).reply([{"role": "user", "content": "news?"}],
                                               build_tools([], web=True), self.run_tool)
        self.assertEqual(reply.text, "Here's the news.")
        # The second request ends with the paused message, sent back unchanged.
        resumed = client.calls[1]["messages"]
        self.assertEqual(resumed[-1], {"role": "assistant", "content": paused.content})
        self.assertEqual(client.calls[1]["tool_choice"], {"type": "auto"})

    async def test_endless_pauses_give_up(self):
        paused = SimpleNamespace(stop_reason="pause_turn", content=[])
        client = FakeClient(*[paused] * 4)
        with self.assertRaises(ClaudeError):
            await ClaudeChat(client).reply([], build_tools([], web=True), self.run_tool)

    async def test_presses_after_a_search_are_flagged(self):
        searched = web_answer("Opening it.", "https://example.com", stop_reason="tool_use")
        searched.content.append(SimpleNamespace(type="tool_use", id="toolu_1", name="run_actions",
                                                input={"buttons": ["spotify"]}))
        client = FakeClient(searched, fake_response("Done."))
        tools = build_tools(self.buttons, web=True)
        await ClaudeChat(client).reply([], tools, self.run_tool, self.on_status)
        self.assertEqual(self.tool_calls, [("run_actions", {"buttons": ["spotify"]}, True)])

    async def test_weather_call_shows_a_status(self):
        call = SimpleNamespace(stop_reason="tool_use", content=[
            SimpleNamespace(type="tool_use", id="toolu_1", name="get_weather",
                            input={"place": "Paris"})])
        client = FakeClient(call, fake_response("Sunny, 20 C."))
        tools = build_tools([], weather=True)
        reply = await ClaudeChat(client).reply([], tools, self.run_tool, self.on_status)
        self.assertEqual(reply.text, "Sunny, 20 C.")
        self.assertFalse(reply.used_web)   # Open-Meteo numbers aren't "the web"
        self.assertEqual(self.statuses, ["Checking the weather in Paris"])
        self.assertEqual(self.tool_calls, [("get_weather", {"place": "Paris"}, False)])

    async def test_unknown_tool_is_not_run(self):
        call = SimpleNamespace(stop_reason="tool_use", content=[
            SimpleNamespace(type="tool_use", id="toolu_1", name="get_weather", input={"place": ""})])
        client = FakeClient(call, fake_response("Sorry."))
        await ClaudeChat(client).reply([], build_tools([], web=True), self.run_tool)
        self.assertEqual(self.tool_calls, [])   # get_weather wasn't offered this time
        result = client.calls[1]["messages"][-1]["content"][0]["content"]
        self.assertEqual(result, "There is no tool called get_weather.")


if __name__ == "__main__":
    unittest.main()