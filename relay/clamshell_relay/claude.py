"""Asks Claude a question and turns the answer into text the 3DS can show."""

import logging
import re

import anthropic

log = logging.getLogger("claude")

DEFAULT_MODEL = "claude-haiku-5-5"
MAX_TOKENS = 2048        # room for a short answer plus a little thinking
MAX_REPLY_CHARS = 3000   # the 3DS screen is small; longer replies get cut

SYSTEM_PROMPT = (
    "You are Claude, chatting through Clamshell, a homebrew app on a Nintendo 3DS. "
    "Your reply is shown on a 400 x 240 pixel screen, so keep it short: a few sentences, "
    "under 120 words unless the user asks for more. Write plain text only: no Markdown "
    "(no **bold**, # headings, tables or code blocks) and no emoji, because the 3DS shows "
    "those as raw symbols or empty boxes. Simple dashes for lists are fine."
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


class ClaudeChat:
    def __init__(self, client, model: str = DEFAULT_MODEL):
        self.client = client  # an anthropic.AsyncAnthropic (or a fake one in tests)
        self.model = model

    async def reply(self, messages: list[dict]) -> str:
        """Send the conversation so far and return Claude's answer as clean text."""
        try:
            response = await self.client.messages.create(
                model=self.model,
                max_tokens=MAX_TOKENS,
                system=SYSTEM_PROMPT,
                output_config={"effort": "low"},  # quick answers for a chat on a handheld
                messages=messages,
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

        # The reply is a list of blocks; only "text" blocks are the answer itself.
        text = "".join(block.text for block in response.content if block.type == "text")
        if response.stop_reason == "max_tokens":
            text += " [cut off]"
        text = clean_for_3ds(text)
        if not text:
            raise ClaudeError("Claude sent an empty reply. Try asking again.")
        return text