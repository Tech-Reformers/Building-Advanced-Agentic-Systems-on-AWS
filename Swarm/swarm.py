"""
Swarm demo.

Consolidated from the code samples on:
https://strandsagents.com/docs/user-guide/concepts/multi-agent/swarm/

RUN:
    cd Projects/Building-Advanced-Agentic-Systems-on-AWS/Swarm
    uv run python swarm.py

One process, one terminal, one task. There is no fixed handoff order in
the Python code or in the agent prompts: agents call handoff_to_agent when
they decide another specialist is needed. Watch the DEBUG log for
"handing off from agent to agent" lines.

For a version with an interactive command-line chat and simulated incident
tools, see incident_response.py in this folder.
"""

import logging
from strands import Agent
from strands.multiagent import Swarm
# ADDED: BedrockModel import. Without an explicit model, Agent() falls back
# to the SDK's built-in default model, which AWS has flagged "Legacy" and
# now rejects with ResourceNotFoundException. Same fix as workflow.py/graph.py.
from strands.models import BedrockModel

# Enable debug logs and print them to stderr
logging.getLogger("strands.multiagent").setLevel(logging.DEBUG)
logging.basicConfig(
    format="%(levelname)s | %(name)s | %(message)s",
    handlers=[logging.StreamHandler()]
)

# ADDED: explicit model pinned to a currently active Bedrock model.
# Verify active models for your account/region with:
#   aws bedrock list-inference-profiles --region us-east-1
model = BedrockModel(
    model_id="us.anthropic.claude-sonnet-5",
    region_name="us-east-1",
)

# Create specialized agents.
#
# CHANGED: these prompts no longer encode a relay race such as
# researcher -> architect -> coder -> reviewer. That made the Swarm look
# autonomous at the SDK level while still prescribing the route in prose.
# Now every agent gets the same collaboration rules, and each role prompt
# describes only that agent's expertise. The team chooses who, if anyone,
# should go next based on the work in front of it.
#
# `description` tells OTHER agents when this specialist is useful.
# `system_prompt` tells THIS agent how to do its own job. Both matter in a
# swarm, and they're saying different things to different audiences.
TEAM_RULES = """
You are one specialist on a self-organizing team. There is no required
handoff order, and there is no expectation that every specialist participates.
Work from the shared task and the contributions already made. Stay within your
specialty instead of repeating another agent's work. Keep responses concise
and scoped to the request: unless you are writing requested code, use at most
250 words, and do not add optional production concerns unless the user asks.
If another specialist is needed, hand off to the best-suited teammate with a
specific request and the relevant context. You may choose any teammate,
including one who has already contributed.
If the task is complete, or you can answer the user directly, do not hand off;
return the final response instead. Do not hand off merely to follow a sequence.
""".strip()

researcher = Agent(
    model=model,
    name="researcher",
    description="Researches requirements, prior art, constraints, and best practices",
    system_prompt=(
        f"{TEAM_RULES}\n\n"
        "Your specialty is research and requirements. Establish what the task "
        "actually requires: constraints, prior art, relevant best practices, "
        "and important unknowns. Be concrete and give the team findings it "
        "can act on. Use your existing knowledge; do not add disclaimers "
        "about lacking live browsing access."
    ),
)
coder = Agent(
    model=model,
    name="coder",
    description="Writes implementation code based on requirements and designs",
    system_prompt=(
        f"{TEAM_RULES}\n\n"
        "Your specialty is implementation. When code is requested, provide "
        "complete, working code rather than pseudocode or an outline. Include "
        "the imports and error handling a reader needs to run it. If the "
        "requirements or design are insufficient, identify the gap instead "
        "of silently guessing."
    ),
)
reviewer = Agent(
    model=model,
    name="reviewer",
    description="Reviews designs and code for correctness, security, and clarity",
    system_prompt=(
        f"{TEAM_RULES}\n\n"
        "Your specialty is review. Check the work for correctness bugs, "
        "security issues, and clarity problems. Be specific: name the line, "
        "function, or design decision and say what should change. Do not "
        "invent concerns just to have something to report."
    ),
)
architect = Agent(
    model=model,
    name="architect",
    description="Designs system structure, APIs, and data models",
    system_prompt=(
        f"{TEAM_RULES}\n\n"
        "Your specialty is system architecture. Turn the available "
        "requirements into concrete interfaces, data models, and component "
        "boundaries. State important assumptions. If a requirements gap "
        "blocks a sound design, identify it rather than designing around "
        "an unstated guess."
    ),
)

# Create a swarm with these agents, starting with the researcher
swarm = Swarm(
    [coder, researcher, reviewer, architect],
    entry_point=researcher,  # Start with the researcher
    max_handoffs=20,
    max_iterations=20,
    execution_timeout=900.0,  # 15 minutes
    node_timeout=300.0,       # 5 minutes per agent
    repetitive_handoff_detection_window=8,  # There must be >= 3 unique agents in the last 8 handoffs
    repetitive_handoff_min_unique_agents=3
)

# ADDED: the __main__ guard. Everything below used to run at module level,
# so merely importing this file would kick off a full multi-agent Bedrock
# run. Guarding it means `import swarm` is now free, and
# `uv run python swarm.py` behaves exactly as before. Same pattern as
# every other demo in this repo.
def extract_response_text(node_result) -> str:
    """Pull the assistant's text out of a NodeResult for clean display."""
    agent_result = getattr(node_result, "result", None)
    message = getattr(agent_result, "message", None)
    if isinstance(message, dict):
        text_blocks = [
            block.get("text", "")
            for block in message.get("content", [])
            if isinstance(block, dict) and block.get("text")
        ]
        if text_blocks:
            return "\n".join(text_blocks).strip()
    return str(node_result)


if __name__ == "__main__":
    # Execute the swarm on a task
    result = swarm(
        "Design and implement a minimal in-memory todo REST API with only "
        "create, list, and get endpoints. Keep the design brief and do not "
        "add a database, authentication, or other production extras."
    )
    # Or use invoke_async for async execution: result = await swarm.invoke_async(...)

    # Access the final result
    print(f"\nStatus: {result.status}")
    print(f"Node history: {[node.node_id for node in result.node_history]}")

    # ADDED: print the work the swarm actually produced. The two lines
    # above only prove it RAN - they show the status enum and which agents
    # took turns, but throw away the REST API that got designed and
    # implemented, which is the whole point of the task.
    #
    # result.results is a dict keyed by node_id (same shape as graph.py).
    # node_history is ordered, so the last entry is whichever agent finished
    # the run. There is deliberately no assumption that it was the reviewer.
    if result.node_history:
        last_node_id = result.node_history[-1].node_id
        print("\n" + "=" * 60)
        print(f"FINAL OUTPUT (from '{last_node_id}', the agent that finished last)")
        print("=" * 60)
        print(f"\n{extract_response_text(result.results[last_node_id])}")

        # Each agent's individual contribution is available too. Uncomment
        # to show the class the full trail - useful for pointing out that a
        # swarm accumulates work across handoffs rather than one agent
        # doing everything:
        #
        # for node_id, node_result in result.results.items():
        #     print(f"\n{'=' * 60}\n{node_id}\n{'=' * 60}\n{node_result}")