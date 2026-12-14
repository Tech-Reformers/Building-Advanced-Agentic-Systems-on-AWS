"""
Prompt Caching demo.

Consolidated from the code samples on:
https://strandsagents.com/docs/user-guide/concepts/model-providers/amazon-bedrock/
(the "Prompt Caching" section of the Bedrock model provider page)

RUN:
    cd Projects/Building-Advanced-Agentic-Systems-on-AWS/Cache
    uv run python cache.py

One process, one terminal. Asks several questions back to back and, after
each one, prints how many tokens were WRITTEN to the cache and how many
were READ from it, so you can watch a cache get written and then reused.

Pattern: Bedrock can cache parts of a prompt (system prompt, tool
definitions, conversation history) so repeated requests that share that
content don't pay full price or full latency for it every time.
  - cache WRITE: Bedrock sees a block of content for the first time and
    stores it. Costs a little MORE than normal input tokens.
  - cache READ:  a later request repeats the exact same content, so Bedrock
    reuses it. Costs much LESS than normal input tokens.

Three ways to use it, all shown below:
  Part 1: System prompt - you place a cache point by hand
  Part 2: Tool definitions - CacheConfig(tools_ttl=True)
  Part 3: Conversation history - CacheConfig(strategy="auto") places the
          cache points for you as the conversation grows

Two rules to remember: content must be BYTE-FOR-BYTE identical to produce
a read (one changed character = a new write), and a cache expires after 5
minutes without use.

HOW TO READ THE OUTPUT
One question can trigger SEVERAL requests to the model. When the model
calls a tool, the agent sends a second request with the tool's result so
the model can write its final answer. So after each question you'll see one
line per model request when there is more than one, then a total for the
question.
"""

import logging
import math
import uuid
from datetime import datetime, timezone

from strands import Agent, tool
from strands.models import BedrockModel, CacheConfig
from strands.types.content import SystemContentBlock

# Keep logging quiet - the point of this demo is the printed cache
# metrics, not framework internals. Same choice made in state.py.
logging.getLogger("strands").setLevel(logging.WARNING)
logging.basicConfig(
    format="%(levelname)s | %(name)s | %(message)s",
    handlers=[logging.StreamHandler()]
)

# ADDED: a random ID mixed into the cached content of every part. Caches
# last 5 minutes, so without it, running the demo twice in a row makes the
# FIRST question of the second run read a cache left over from the first
# run, which looks like a bug in front of a class. A new ID means new
# content, so every run starts with a clean cache WRITE.
RUN_ID = uuid.uuid4().hex[:8]

# Every call below goes through this helper, which also records one row for
# the summary table printed at the very end.
SUMMARY_ROWS: list[tuple[str, str, int, int]] = []


def show_cache_usage(part: str, question: str, what_is_cached: str, response) -> None:
    """Print a short answer snippet plus cache write/read tokens for THIS
    question only.

    ADDED: replaces the earlier version that printed
    response.metrics.accumulated_usage. That value is a RUNNING TOTAL for
    the agent's whole life, so Call 2 appeared to repeat Call 1's cache
    write. agent_invocations[-1] covers only the question just asked, and
    its .cycles list has one entry per request sent to the model.
    .get(..., 0) is used because the key is absent when nothing was cached.
    """
    invocation = response.metrics.agent_invocations[-1]

    answer = " ".join(str(response).split())
    print(f"\nQ: {question}")
    print(f"A: {answer[:90]}{'...' if len(answer) > 90 else ''}")

    # One line per model request, only when there is more than one.
    if len(invocation.cycles) > 1:
        for number, cycle in enumerate(invocation.cycles, start=1):
            written = cycle.usage.get("cacheWriteInputTokens", 0)
            read = cycle.usage.get("cacheReadInputTokens", 0)
            print(f"   model request {number}: wrote {written:>6}, read {read:>6}")

    written = invocation.usage.get("cacheWriteInputTokens", 0)
    read = invocation.usage.get("cacheReadInputTokens", 0)
    verdict = []
    if written:
        verdict.append(f"wrote {written} to the cache")
    if read:
        verdict.append(f"read {read} from the cache (cheaper than normal input)")
    verdict = " and ".join(verdict) or "nothing cached"
    print(f"   TOTAL for this question: wrote {written}, read {read}  ->  {verdict}")
    print(f"   (cached content: {what_is_cached})")

    SUMMARY_ROWS.append((part, question, written, read))


def make_model(**extra) -> BedrockModel:
    # ADDED: model_id pinned explicitly. Without a BedrockModel, Agent()
    # uses the SDK's default model, which AWS has flagged "Legacy". Same
    # fix as every other demo in this project. Verify active models for
    # your account/region with:
    #   aws bedrock list-inference-profiles --region us-east-1
    return BedrockModel(
        model_id="us.anthropic.claude-sonnet-5",
        region_name="us-east-1",
        **extra,
    )


# ---------------------------------------------------------------------------
# Part 1: System Prompt Caching (cache point placed by hand)
# ---------------------------------------------------------------------------
def part1_system_prompt_caching() -> None:
    print("=" * 60)
    print("PART 1: System prompt caching (cache point placed by hand)")
    print("Expect: question 1 WRITES, question 2 READS the same tokens.")
    print("=" * 60)

    # Prompt caching has a MINIMUM TOKEN requirement per model (about
    # 1,024 tokens for Claude Sonnet) - content below that never gets
    # cached at all. The "* 1600" repetition pushes this short sentence over
    # the minimum so caching actually kicks in. Real system prompts are
    # usually long enough on their own (instructions, examples, reference
    # docs).
    system_content = [
        SystemContentBlock(text=f"Session {RUN_ID}. " + "You are a helpful assistant..." * 1600),
        # cachePoint marks "everything before this point is cacheable."
        SystemContentBlock(cachePoint={"type": "default"}),
    ]

    agent = Agent(model=make_model(), system_prompt=system_content, callback_handler=None)

    # Question 1: Bedrock has never seen this system prompt -> cache WRITE.
    response = agent("Tell me about Python in two sentences.")
    show_cache_usage("1 System prompt", "Tell me about Python", "system prompt", response)

    # Question 2: identical system prompt -> cache READ, nothing new to write.
    response = agent("Tell me about JavaScript in two sentences.")
    show_cache_usage("1 System prompt", "Tell me about JavaScript", "system prompt", response)


# ---------------------------------------------------------------------------
# Part 2: Tool Caching
# ---------------------------------------------------------------------------
# ADDED: replaces the strands_tools calculator and current_time tools, which
# are deprecated (calculator is removed in strands-agents-tools 0.9.0).
#
# WHY THE LONG DESCRIPTIONS: the tool definitions (name, description, input
# schema) are what gets cached, and they must reach the same minimum token
# count as any other cached content. Two short tools would be far too small
# and the demo would show "nothing cached". The old calculator tool only
# cached because its docstring is very long. The repeated usage notes below
# do the same job. Real tools with detailed descriptions get big naturally.
_USAGE_NOTES = (
    f" Session {RUN_ID}. Usage notes: call this tool whenever the user asks for this "
    "information, never guess or answer from memory, pass arguments exactly "
    "as described, and report the result to the user in plain language."
) * 25


@tool(description="Return the current date and time in UTC." + _USAGE_NOTES)
def get_current_time() -> str:
    return datetime.now(timezone.utc).strftime("%H:%M:%S UTC on %B %d, %Y")


@tool(description="Return the square root of a non-negative number." + _USAGE_NOTES)
def square_root(number: float) -> str:
    return str(math.sqrt(number))


def part2_tool_caching() -> None:
    print("\n" + "=" * 60)
    print("PART 2: Tool caching")
    print("Expect: tool definitions are WRITTEN once, then READ every time")
    print("they are sent again - including by the second model request")
    print("inside the very same question.")
    print("=" * 60)

    # tools_ttl=True caches the TOOL DEFINITIONS that are sent to the model
    # on every request. The other two switches are off so that ONLY the
    # tools are cached in this part, which makes the numbers easy to read.
    #
    # CHANGED FROM DOCS/OLD VERSION: this replaces BedrockModel(
    # cache_tools="default"), which is deprecated in favor of CacheConfig.
    model = make_model(
        cache_config=CacheConfig(
            strategy="auto",
            tools_ttl=True,
            system_prompt_ttl=False,
            messages_ttl=False,
        )
    )
    agent = Agent(model=model, tools=[get_current_time, square_root], callback_handler=None)

    # Each question needs a tool, so each makes two model requests. In
    # question 1, request 1 writes the tool definitions and request 2
    # (which carries the tool result) reads them straight back.
    response = agent("What time is it?")
    show_cache_usage("2 Tools", "What time is it?", "tool definitions", response)

    # Question 2: same tools, different question -> both requests read.
    response = agent("What is the square root of 1764?")
    show_cache_usage("2 Tools", "Square root of 1764?", "tool definitions", response)


# ---------------------------------------------------------------------------
# Part 3: CacheConfig(strategy="auto") - hands-off conversation caching
# ---------------------------------------------------------------------------
def part3_auto_cache_strategy() -> None:
    print("\n" + "=" * 60)
    print('PART 3: Conversation caching, CacheConfig(strategy="auto")')
    print("Expect: every new question READS the conversation so far and")
    print("WRITES only what was added since.")
    print("=" * 60)

    # A plain function tool that returns a long canned result so the
    # conversation grows past the minimum cacheable size quickly.
    # ADDED: the result is now padded (the "* 15" below). Before, the
    # conversation was too short to cache anything on the first question,
    # so the demo never showed a read.
    @tool
    def web_search(query: str) -> str:
        """Search the web for information."""
        return f"Search results for '{query}':\n" + (
            "1. Comprehensive Guide - detailed explanations of async "
            "patterns, error handling, and best practices.\n"
            "2. Research Paper - findings and methodology covering "
            "performance benchmarks across multiple runtimes.\n"
            "3. Stack Overflow - multiple answers and code snippets "
            "discussing tradeoffs between approaches.\n"
        ) * 15

    # strategy="auto" does TWO things automatically (Claude models only):
    #   1. Caches the system prompt (like Part 1, without placing a
    #      SystemContentBlock cachePoint by hand).
    #   2. Places a cache point at the end of the last user message on
    #      every request, so the conversation history so far is cached too.
    # Tools are not cached in this part (tools_ttl is left unset).
    model = make_model(cache_config=CacheConfig(strategy="auto"))
    agent = Agent(model=model, tools=[web_search], callback_handler=None)

    # Question 1: the conversation is brand new. The search result makes it
    # big enough to cache, so only a WRITE can happen.
    response = agent(f"(Session {RUN_ID}) Search for Python async patterns, then compare with error handling. Keep it short.")
    show_cache_usage("3 Conversation", "Search + compare", "conversation so far", response)

    # Question 2: everything from question 1 is repeated verbatim at the
    # start of this request -> READ it, and WRITE only the new turn.
    response = agent("Summarize the key differences in three bullet points.")
    show_cache_usage("3 Conversation", "Summarize differences", "conversation so far", response)

    # Question 3: same pattern, one turn longer. Reads grow, writes stay small.
    response = agent("Which of those matters most for beginners? One sentence.")
    show_cache_usage("3 Conversation", "Matters most for beginners?", "conversation so far", response)


def print_summary() -> None:
    print("\n" + "=" * 60)
    print("SUMMARY (tokens per question)")
    print("=" * 60)
    print(f"{'Part':<16}{'Question':<30}{'Wrote':>7}{'Read':>8}")
    print("-" * 61)
    for part, question, written, read in SUMMARY_ROWS:
        print(f"{part:<16}{question:<30}{written:>7}{read:>8}")
    print("-" * 61)
    print("Wrote = new content stored in the cache (slightly pricier than")
    print("normal input). Read = content reused from the cache (much cheaper).")


# ADDED: entry point + the pause between parts. The docs page shows each
# part as an isolated snippet - this assembles all three into one
# runnable script, and pauses between them so you can talk through one
# part's cache metrics before moving to the next during class.
if __name__ == "__main__":
    part1_system_prompt_caching()
    input("\n>>> Press Enter to continue to Part 2 (Tool caching)...\n")

    part2_tool_caching()
    input("\n>>> Press Enter to continue to Part 3 (Conversation caching)...\n")

    part3_auto_cache_strategy()
    print_summary()
