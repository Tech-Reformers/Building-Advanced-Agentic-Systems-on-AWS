"""
Memory demo.

Consolidated from the code samples on:
https://strandsagents.com/docs/user-guide/concepts/memory/overview/

RUN:
    cd Projects/Building-Advanced-Agentic-Systems-on-AWS/Memory
    uv run python memory.py

Two parts, with a pause between them:
  Part 1: ADD memory   - an agent is told two preferences and saves them
  Part 2: CALL memory  - a brand new agent, with an EMPTY conversation,
                         is asked about them and answers from memory

Pattern: a Strands agent normally starts every conversation from zero. A
MemoryManager attaches a "store" (here TestMemoryStore, a local JSON file)
so memories outlive the conversation. Once a store is attached, the agent
can search it with a tool, and relevant memories are also injected into
the prompt automatically. Letting the agent SAVE memories is opt-in via
add_tool_config=True.
"""

import json
import logging
from pathlib import Path

from strands import Agent
from strands.memory import MemoryManager
from strands.models import BedrockModel
from strands.vended_memory_stores.test_memory_store import TestMemoryStore

# Pinned model, same reason as every other demo here: Agent()'s built-in
# default model is flagged "Legacy" by AWS.
model = BedrockModel(model_id="us.anthropic.claude-sonnet-5", region_name="us-east-1")

# Only warnings and errors from the SDK, so the console stays readable.
# Change WARNING to DEBUG to see the SDK internals.
logging.getLogger("strands").setLevel(logging.WARNING)
logging.basicConfig(format="%(levelname)s | %(name)s | %(message)s")

# The memory lives in a JSON file next to this script (git-ignored).
MEMORY_FILE = Path(__file__).parent / "demo_memory.json"
store = TestMemoryStore(name="notes", persist=True, path=str(MEMORY_FILE))


def new_agent() -> Agent:
    # add_tool_config=True lets the agent SAVE memories with an add_memory
    # tool. Without it the agent could only read them.
    # callback_handler=None stops the SDK streaming the answer to the
    # console, because we print it ourselves.
    return Agent(
        model=model,
        system_prompt=(
            "You are a helpful assistant with long-term memory. When the user "
            "tells you a preference or fact worth remembering, save it with "
            "the add_memory tool. Keep answers to one sentence."
        ),
        memory_manager=MemoryManager(stores=[store], add_tool_config=True),
        callback_handler=None,
    )


if __name__ == "__main__":
    MEMORY_FILE.unlink(missing_ok=True)  # always start with empty memory

    print("PART 1: ADD memory\n")
    agent_one = new_agent()
    question = "Remember that I prefer window seats when flying, and my favorite programming language is Python."
    print(f"You:   {question}")
    print(f"Agent: {agent_one(question)}")

    # Read the file the agent just wrote, to prove it is really saved.
    print(f"\nSaved in {MEMORY_FILE.name}:")
    for entry in json.loads(MEMORY_FILE.read_text()):
        print(f"  - {entry['content']}")

    input("\n>>> Press Enter for Part 2 (call memory)...\n")

    print("PART 2: CALL memory\n")
    # A NEW agent: empty conversation, it was never told anything. The only
    # thing it shares with the first agent is the memory store.
    agent_two = new_agent()
    # NOTE: TestMemoryStore finds memories by SHARED WORDS (no meaning-based
    # search), so this question reuses the words "seats", "flying" and
    # "programming language" from what was saved. A real store such as a
    # Bedrock Knowledge Base matches by meaning, so any phrasing would work.
    question = "What seats do I prefer when flying, and what is my favorite programming language?"
    print(f"You:   {question}")
    print(f"Agent: {agent_two(question)}")
