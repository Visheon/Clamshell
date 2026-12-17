"""Asks Claude a question and turns the answer into text the 3DS can show.

From milestone 5 Claude can also press deck buttons, through one tool called
run_actions. The relay decides which buttons the tool offers and checks every
id Claude sends back, so Claude can never reach anything outside config.json.
"""

import logging
import re

import anthropic

log = logging.getLogger("claude")

DEFAULT_MODEL = "claude-haiku-5-5"
MAX_TOKENS = 2048        # room for a short answer plus a little thinking
MAX_REPLY_CHARS = 3000   # the 3DS screen is small; longer replies get cut
MAX_TOOL_ROUNDS = 3      # Claude may press buttons at most this many times per question
TOOL_NAME = "run_actions"

SYSTEM_PROMPT = (
    "You are Claude, chatting through Clamshell, a homebrew app on a Nintendo 3DS. "
    "Your reply is shown on a 400 x 240 pixel screen, so keep it short: a few sentences, "
    "under 120 words unless the user asks for more. Write plain text only: no Markdown "
    "(no **bold**, # headings, tables or code blocks) and no emoji, because the 3DS shows "
    "those as raw symbols or empty boxes. Simple dashes for lists are fine."
)

# Added to the system prompt only when there are buttons Claude may press.
TOOL_PROMPT = (
    "\n\nYou can also press buttons on the user's PC with the run_actions tool. "
    "When the user asks for something a button does, call run_actions with those button ids, "
    "in the order the user asked. Only press buttons the user asked for. If no button fits, "
    "say so; never say you did something unless run_actions reports it was done. "
    "Some buttons need the user to confirm on the 3DS first, and the tool result says if they "
    "said no. After the tool result, reply in one short sentence."
)

# Emoji and pictographs the 3DS system font can't draw, plus the invisible joiners that glue emojis together. 

_EMOJI = re.compile("[\U0001F000-\U0001FAFF\u2600-\u27BF\u2B00-\u2BFF\uFE0F\u200D]")
# Markdown marks that would show up: **bold**, __bold__, `code`, # headings.
_MARKDOWN = re.compile(r"\*\*|__|`|^#{1,6}\s*", re.MULTILINE)


class ClaudeError(Exception):
    """Something went wrong. The message is short enough to show on the 3DS."""


def clean_for_3ds(text: str) -> str:
    """Strip what the 3DS can't show and cap the length."""
    text = _EMOJI.sub("", text)
    text = _MARKDOWN.sub("", text)
    text = text.replace("\r", "").replace("\t", "    ")
    text = re.sub(r"\n{3,}", "\n\n", text).strip()
    if len(text) > MAX_REPLY_CHARS:
        text = text[:MAX_REPLY_CHARS].rstrip() + "..."
    return text


def build_tool(buttons) -> dict | None:
    """The run_actions tool for these buttons, or None if Claude may press none.

    The ids go in an "enum", so with strict mode Claude can only send ids from
    this list. Enum values can't carry a description, so the descriptions go in
    the tool's own description, one line per button.
    """
    if not buttons:
        return None
    lines = [f"- {b.id}: {b.description or b.label}" for b in buttons]
    return {
        "name": TOOL_NAME,
        "description": ("Press buttons on the user's Windows PC, in order. "
                        "The buttons that exist:\n" + "\n".join(lines)),
        "strict": True,
        "input_schema": {
            "type": "object",
            "properties": {
                "buttons": {
                    "type": "array",
                    "description": "Ids of the buttons to press, in order",
                    "items": {"type": "string", "enum": [b.id for b in buttons]},
                },
            },
            "required": ["buttons"],
            "additionalProperties": False,
        },
    }


class ClaudeChat:
    def __init__(self, client, model: str = DEFAULT_MODEL):
        self.client = client  # an anthropic.AsyncAnthropic (or a fake one in tests)
        self.model = model

    async def reply(self, messages: list[dict], tool: dict | None = None, run_tool=None) -> str:
        """Send the conversation so far and return Claude's answer as clean text.

        tool is the run_actions tool from build_tool(), or None for plain chat.
        run_tool is an async function the relay gives us: it takes Claude's
        tool input, presses the buttons and returns a short report. Claude then
        reads the report and writes its answer, so the loop below can go round
        more than once.
        """
        messages = list(messages)   # a copy: the tool rounds must not end up in the chat history
        for round_number in range(MAX_TOOL_ROUNDS + 1):
            # On the last round tool_choice "none" makes Claude answer in words.
            last_round = round_number == MAX_TOOL_ROUNDS
            response = await self.ask(messages, tool, last_round)
            calls = [b for b in response.content if b.type == "tool_use"]
            if response.stop_reason != "tool_use" or not calls or run_tool is None:
                # After a button press, an empty answer is fine: the 3DS shows the presses.
                return self.text_of(response, "Done." if round_number else "")

            # Claude asked to press buttons. Its message goes back unchanged
            # (thinking blocks too), then one tool_result per call, together.
            messages.append({"role": "assistant", "content": response.content})
            results = []
            for call in calls:
                if call.name == TOOL_NAME:
                    report = await run_tool(call.input)
                else:
                    report = f"There is no tool called {call.name}."
                results.append({"type": "tool_result", "tool_use_id": call.id, "content": report})
            messages.append({"role": "user", "content": results})
        raise ClaudeError("Claude kept pressing buttons. Try asking again.")

    async def ask(self, messages: list[dict], tool: dict | None, last_round: bool):
        """One request to the API. Turns SDK errors into short ClaudeErrors."""
        extra = {}
        if tool:
            extra["tools"] = [tool]
            extra["tool_choice"] = {"type": "none" if last_round else "auto"}
        try:
            response = await self.client.messages.create(
                model=self.model,
                max_tokens=MAX_TOKENS,
                system=SYSTEM_PROMPT + (TOOL_PROMPT if tool else ""),
                output_config={"effort": "low"},  # quick answers for a chat on a handheld
                messages=messages,
                **extra,
            )
        except anthropic.AuthenticationError:
            raise ClaudeError("The API key was rejected. Set it again on the PC.")
        except anthropic.PermissionDeniedError:
            raise ClaudeError("This API key can't use that model.")
        except anthropic.RateLimitError:
            raise ClaudeError("Too many requests right now. Try again in a minute.")
        except anthropic.APIConnectionError:
            raise ClaudeError("The PC couldn't reach Claude. Check its internet.")
        except anthropic.APIStatusError as e:
            log.warning("API error %s: %s", e.status_code, e.message)
            raise ClaudeError(f"Claude API error {e.status_code}. Try again.")

        if response.stop_reason == "refusal":
            raise ClaudeError("Claude declined to answer that one.")
        return response

    @staticmethod
    def text_of(response, if_empty: str = "") -> str:
        """The answer in a response, cleaned for the 3DS. if_empty is used when there is none."""
        # The reply is a list of blocks; only "text" blocks are the answer itself.
        text = "".join(block.text for block in response.content if block.type == "text")
        if response.stop_reason == "max_tokens":
            text += " [cut off]"
        text = clean_for_3ds(text) or if_empty
        if not text:
            raise ClaudeError("Claude sent an empty reply. Try asking again.")
        return text
