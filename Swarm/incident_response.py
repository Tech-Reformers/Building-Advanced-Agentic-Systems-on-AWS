"""
Optional interactive Swarm demo: an incident-response team.

RUN:
    cd Projects/Building-Advanced-Agentic-Systems-on-AWS/Swarm
    uv run python incident_response.py

This is a chat version of the Swarm pattern. The user talks to an incident
commander, who can consult application, database, and infrastructure
specialists in whatever order the evidence requires. There is no fixed
research -> analysis -> report pipeline and no prescribed specialist order.

NO LOG COPYING REQUIRED:
    The specialists have read-only tools backed by a small simulated
    production environment. They can look up deployments, logs, metrics,
    database status, and network health themselves. Only Amazon Bedrock
    model calls leave the process; no real infrastructure is accessed.

QUICK CLASS RUN:
    1. Press Enter at the first prompt to investigate the built-in incident.
    2. Watch the handoff path and final assessment.
    3. Ask a short follow-up, for example:
         What evidence rules out database CPU saturation?
         Could this be a network problem?
         What is the safest next check?
    4. Type quit, exit, or q to stop.
"""

import logging

from strands import Agent, tool
from strands.models import BedrockModel
from strands.multiagent import Swarm

# Keep the classroom output focused on the chat. The printed handoff path
# after each turn provides the useful orchestration detail without DEBUG
# framework logs or duplicated streaming responses.
logging.getLogger("strands").setLevel(logging.WARNING)
logging.basicConfig(
    format="%(levelname)s | %(name)s | %(message)s",
    handlers=[logging.StreamHandler()],
)

# Keep the same pinned model convention as the other demos. Verify active
# models for your account/region with:
#   aws bedrock list-inference-profiles --region us-east-1
model = BedrockModel(
    model_id="us.anthropic.claude-sonnet-5",
    region_name="us-east-1",
)

DEFAULT_INCIDENT = (
    "Checkout latency increased sharply after deploy 1842. "
    "Please investigate and tell me the leading hypothesis."
)


# ---------------------------------------------------------------------------
# Simulated, read-only production tools
# ---------------------------------------------------------------------------
# These are ordinary Strands function tools. In a real system they might call
# CloudWatch, a deployment API, or a log store. Local data keeps the optional
# demo deterministic, fast to explain, and safe to run repeatedly.
@tool
def get_recent_deployments() -> str:
    """Get recent production deployments and their configuration changes."""
    return """
deploy 1842 | service=checkout | status=completed | instances=10
  config change: DB_POOL_SIZE 10 -> 100
deploy 1841 | service=frontend | status=completed
  config change: none
""".strip()


@tool
def get_service_metrics(service: str) -> str:
    """Get latency, errors, CPU, and memory for a service.

    Args:
        service: Service name: checkout, database, or frontend.
    """
    metrics = {
        "checkout": (
            "checkout: p95_latency=4200ms; error_rate=8.1%; cpu=45%; "
            "memory=62%; healthy_instances=10/10"
        ),
        "database": (
            "database: cpu=28%; connections=950/1000; read_latency=3ms; "
            "write_latency=5ms; blocking_locks=0"
        ),
        "frontend": (
            "frontend: p95_latency=180ms; error_rate=0.2%; cpu=31%; "
            "memory=48%; healthy_instances=6/6"
        ),
    }
    aliases = {
        "checkout": "checkout",
        "checkout-service": "checkout",
        "database": "database",
        "db": "database",
        "frontend": "frontend",
    }
    key = aliases.get(service.strip().lower())
    if key is None:
        return "Unknown service. Available services: checkout, database, frontend."
    return metrics[key]


@tool
def search_application_logs(service: str, contains: str = "") -> str:
    """Search recent application logs, optionally filtering by text.

    Args:
        service: Service name: checkout, database, or frontend.
        contains: Optional case-insensitive text to find in each log line.
    """
    logs = {
        "checkout": [
            "ERROR checkout request_id=8f21 timeout waiting for database connection "
            "from pool (pool_size=100, active=100, waiting=47)",
            "WARN checkout request_id=8f22 database connection acquisition exceeded 3000ms",
            "INFO checkout deploy=1842 started with DB_POOL_SIZE=100",
        ],
        "database": [
            "INFO database connections=950 max_connections=1000",
            "INFO database no blocking locks detected",
            "INFO database query latency within normal range",
        ],
        "frontend": [
            "INFO frontend upstream checkout p95 latency increased",
            "INFO frontend no frontend exception spike detected",
        ],
    }
    key = service.strip().lower()
    if key not in logs:
        return "Unknown service. Available services: checkout, database, frontend."

    matches = [
        line for line in logs[key]
        if not contains or contains.lower() in line.lower()
    ]
    if not matches:
        return f"No {key} log lines contained {contains!r}."
    return "\n".join(matches)


@tool
def get_database_status() -> str:
    """Get database connections, resource use, locks, and query health."""
    return (
        "connections=950/1000; cpu=28%; read_latency=3ms; write_latency=5ms; "
        "slow_queries=0; blocking_locks=0; query_latency=normal"
    )


@tool
def get_infrastructure_status() -> str:
    """Get load balancer, network, DNS, and host health."""
    return (
        "load_balancer=healthy; healthy_targets=10/10; packet_loss=0%; "
        "dns=normal; network_errors=0; host_cpu=normal; host_memory=normal"
    )


# ---------------------------------------------------------------------------
# Agents
# ---------------------------------------------------------------------------
TEAM_RULES = """
You are investigating a simulated production incident. Use the read-only
tools to gather evidence rather than asking the user to paste logs or metrics.
There is no required order of specialists and no need to consult everyone.
Base claims on tool results or user statements, and separate evidence from
hypotheses. Keep contributions under 120 words. Do not claim to have changed
any system; recommend only read-only checks or changes for human review.
""".strip()

incident_commander = Agent(
    model=model,
    name="incident_commander",
    description=(
        "Leads incident triage, chooses which specialist should investigate "
        "next, and synthesizes evidence into a concise assessment"
    ),
    system_prompt=(
        f"{TEAM_RULES}\n\n"
        "You lead the response but cannot inspect logs or metrics directly. "
        "Ask the appropriate specialist to gather evidence. Choose specialists "
        "from the current symptoms and findings, not from a fixed sequence. "
        "If user input is necessary, ask one short question. When the evidence "
        "is sufficient, stop without handing off and respond with the leading "
        "hypothesis, the evidence for it, and one read-only check that would "
        "confirm or falsify it. Do not recommend configuration changes or "
        "rollbacks unless the user asks. Acknowledge uncertainty rather "
        "than claiming a proven root cause."
    ),
    callback_handler=None,
)

application_specialist = Agent(
    model=model,
    name="application_specialist",
    description=(
        "Investigates application errors, connection pools, dependencies, "
        "deployments, and code-level behavior"
    ),
    system_prompt=(
        f"{TEAM_RULES}\n\n"
        "Your specialty is application behavior. Inspect relevant logs, "
        "metrics, and deployments. Report concrete findings to the team. If "
        "database or infrastructure expertise is needed, hand off with a "
        "specific question; otherwise return your findings to the incident "
        "commander. Do not write the final incident summary yourself."
    ),
    tools=[
        search_application_logs,
        get_service_metrics,
        get_recent_deployments,
    ],
    callback_handler=None,
)

database_specialist = Agent(
    model=model,
    name="database_specialist",
    description=(
        "Investigates database connections, locks, slow queries, replication, "
        "and database resource health"
    ),
    system_prompt=(
        f"{TEAM_RULES}\n\n"
        "Your specialty is database behavior. Check connection limits, locks, "
        "query health, and resource use. Distinguish a database engine problem "
        "from application-side connection acquisition problems. If application "
        "or infrastructure expertise is needed, hand off with a specific "
        "question; otherwise call handoff_to_agent with "
        "agent_name=\"incident_commander\" and a concise summary of your "
        "findings. You must hand off rather than ending your turn with "
        "a final response."
    ),
    tools=[get_database_status, get_service_metrics],
    callback_handler=None,
)

infrastructure_specialist = Agent(
    model=model,
    name="infrastructure_specialist",
    description=(
        "Investigates deployments, load balancers, networking, DNS, hosts, "
        "and infrastructure resource health"
    ),
    system_prompt=(
        f"{TEAM_RULES}\n\n"
        "Your specialty is infrastructure. Check deployments, load balancers, "
        "network and DNS health, and host resources. Report concrete findings "
        "to the team. If application or database expertise is needed, hand off "
        "with a specific question; otherwise return your findings to the "
        "incident commander. Do not write the final incident summary yourself."
    ),
    tools=[
        get_recent_deployments,
        get_service_metrics,
        get_infrastructure_status,
    ],
    callback_handler=None,
)

# This agent is deliberately OUTSIDE the swarm. Swarm decides which
# specialists investigate; this agent only turns their findings into a
# consistent user-facing response. Keeping presentation separate avoids
# relying on the last specialist to remember to hand back to the commander.
response_writer = Agent(
    model=model,
    name="response_writer",
    system_prompt=(
        "You are the user-facing incident communicator. You do not investigate "
        "or call tools. Given the conversation and the specialists' findings, "
        "write a concise response to the latest user message. State the leading "
        "hypothesis, the evidence, any uncertainty, and one useful read-only "
        "next check. Do not claim a proven root cause. If the user asked a "
        "narrow follow-up, answer that question without repeating the whole "
        "incident report. Do not mention internal agent names or handoffs."
    ),
    callback_handler=None,
)

swarm = Swarm(
    [
        incident_commander,
        application_specialist,
        database_specialist,
        infrastructure_specialist,
    ],
    entry_point=incident_commander,
    max_handoffs=8,
    max_iterations=8,
    execution_timeout=300.0,  # 5 minutes per user turn
    node_timeout=90.0,        # 90 seconds per agent
    repetitive_handoff_detection_window=6,
    repetitive_handoff_min_unique_agents=2,
)


def extract_response_text(result) -> str:
    """Pull assistant text from a NodeResult or AgentResult for display."""
    # NodeResult wraps an AgentResult in .result; a direct agent call already
    # returns the AgentResult, so fall back to the object itself.
    agent_result = getattr(result, "result", result)
    message = getattr(agent_result, "message", None)
    if isinstance(message, dict):
        text_blocks = [
            block.get("text", "")
            for block in message.get("content", [])
            if isinstance(block, dict) and block.get("text")
        ]
        if text_blocks:
            return "\n".join(text_blocks).strip()
    return str(result)


def run_swarm_turn(user_message: str, transcript: list[tuple[str, str]]) -> tuple[str, list[str]]:
    """Run one chat turn and return the team's response and handoff path."""
    history = "\n".join(
        f"{speaker}: {text}" for speaker, text in transcript
    ) or "(no previous turns)"

    # A Swarm invocation is one unit of work. The CLI owns the longer chat
    # session, so include the transcript explicitly instead of relying on
    # implicit orchestrator memory across invocations.
    task = f"""
Continue this incident-response conversation.

Conversation so far:
{history}

Latest user message:
{user_message}

Investigate with the tools when evidence is needed, then respond to the
latest user message. Do not repeat work that is already in the transcript.
""".strip()

    result = swarm(task)
    path = [node.node_id for node in result.node_history]

    if not path:
        return "The swarm did not produce a response.", path

    # Collect each specialist's contribution once, in first-appearance order.
    # The response writer is outside the swarm and only handles presentation,
    # so the investigation path remains entirely agent-selected.
    findings = []
    for node_id in dict.fromkeys(path):
        node_result = result.results.get(node_id)
        if node_result is not None:
            findings.append(
                f"{node_id}:\n{extract_response_text(node_result)}"
            )

    findings_text = "\n\n".join(findings)
    synthesis_task = f"""
Conversation so far:
{history}

Latest user message:
{user_message}

Findings from the investigation:
{findings_text}

Write the response to the latest user message using those findings.
""".strip()
    final_result = response_writer(synthesis_task)
    return extract_response_text(final_result), path


def main() -> None:
    print("Interactive incident-response Swarm")
    print("=" * 36)
    print(f"Built-in incident: {DEFAULT_INCIDENT}")
    print("\nPress Enter to start it, or type your own question.")
    print("Try: Could this be a network problem?")

    transcript: list[tuple[str, str]] = []

    try:
        user_message = input("\nYou [Enter=start]: ").strip()
    except (EOFError, KeyboardInterrupt):
        print("\nGoodbye.")
        return

    if user_message.lower() in {"quit", "exit", "q"}:
        print("Goodbye.")
        return
    if not user_message:
        user_message = DEFAULT_INCIDENT

    while True:
        print("\nWorking... specialists are gathering simulated evidence.")
        response, path = run_swarm_turn(user_message, transcript)

        print("\nHandoffs: " + " -> ".join(path))
        print("\nIncident team:")
        print(response)

        transcript.append(("User", user_message))
        transcript.append(("Incident team", response))

        try:
            user_message = input("\nYou: ").strip()
        except (EOFError, KeyboardInterrupt):
            print("\nGoodbye.")
            return

        if user_message.lower() in {"quit", "exit", "q"}:
            print("Goodbye.")
            return
        if not user_message:
            continue


if __name__ == "__main__":
    main()