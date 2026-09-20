import json
from dataclasses import dataclass
from typing import Callable, Optional

from sqlalchemy.orm import Session

from app.claude_client import create_message
from app.config import settings
from app.models import AgentLogEntry


@dataclass
class Tool:
    """A single tool an agent can call, paired with the Python handler that
    actually executes it. `handler` is isolated from the Claude API so it can
    be exercised directly (see execute_tool) without a live model call."""

    name: str
    description: str
    input_schema: dict
    handler: Callable[..., dict]

    def to_schema(self) -> dict:
        return {"name": self.name, "description": self.description, "input_schema": self.input_schema}


def _log(db: Session, home_id: int, agent_name: str, tick: int, entry_type: str, content) -> AgentLogEntry:
    entry = AgentLogEntry(home_id=home_id, agent_name=agent_name, tick=tick, entry_type=entry_type, content=content)
    db.add(entry)
    db.commit()
    db.refresh(entry)
    return entry


def execute_tool(tool: Tool, db: Session, home_id: int, tool_input: dict) -> dict:
    """Runs a single tool's handler directly. Kept separate from the Claude
    round-trip so the tool-execution + ledger-write wiring can be verified
    end to end without needing a live ANTHROPIC_API_KEY."""
    return tool.handler(db=db, home_id=home_id, **tool_input)


def run_agent_loop(
    db: Session,
    home_id: int,
    agent_name: str,
    tick: int,
    system_prompt: str,
    perception: dict,
    tools: list[Tool],
    max_iterations: Optional[int] = None,
) -> dict:
    """Real perceive -> plan (Claude tool-calling) -> act -> observe loop,
    shared by every agent. Every step is written to AgentLogEntry so the
    dashboard's activity feed shows exactly what each agent saw, decided,
    and did.

    Returns {"final_text": str, "actions": [...], "stop_reason": str} where
    actions is the list of tool calls actually executed this tick and
    stop_reason is the API's reason for ending the final turn (e.g.
    "end_turn", "max_tokens") -- included because an empty final_text is
    ambiguous on its own: it could mean "the model decided there was
    nothing to say" or "the response got cut off before saying anything,"
    and only stop_reason tells you which.
    """
    max_iterations = max_iterations or settings.MAX_AGENT_ITERATIONS

    _log(db, home_id, agent_name, tick, "perceive", perception)

    tools_by_name = {t.name: t for t in tools}
    tool_schemas = [t.to_schema() for t in tools]

    messages = [{"role": "user", "content": json.dumps(perception, default=str)}]
    actions_taken = []

    for _ in range(max_iterations):
        response = create_message(system=system_prompt, messages=messages, tools=tool_schemas)

        content_blocks = [block.model_dump() for block in response.content]
        _log(db, home_id, agent_name, tick, "plan", {"stop_reason": response.stop_reason, "content": content_blocks})

        messages.append({"role": "assistant", "content": response.content})

        if response.stop_reason != "tool_use":
            final_text = "".join(b.get("text", "") for b in content_blocks if b.get("type") == "text")
            return {"final_text": final_text, "actions": actions_taken, "stop_reason": response.stop_reason}

        tool_results = []
        for block in response.content:
            if block.type != "tool_use":
                continue
            tool = tools_by_name.get(block.name)
            _log(db, home_id, agent_name, tick, "tool_call", {"tool": block.name, "input": block.input})
            if tool is None:
                # A hallucinated/unregistered tool name -- surfaced the same
                # way a real tool call is (logged + recorded in actions)
                # rather than silently dropped, so this failure mode is
                # visible in both the activity feed and any eval detail
                # instead of leaving a model's final turn looking like it
                # did nothing at all.
                result = {"error": f"unknown tool {block.name}"}
            else:
                result = execute_tool(tool, db, home_id, block.input)
            _log(db, home_id, agent_name, tick, "tool_result", {"tool": block.name, "result": result})
            actions_taken.append({"tool": block.name, "input": block.input, "result": result})
            tool_results.append(
                {
                    "type": "tool_result",
                    "tool_use_id": block.id,
                    "content": json.dumps(result, default=str),
                }
            )
        messages.append({"role": "user", "content": tool_results})

    return {"final_text": "(max iterations reached without a final answer)", "actions": actions_taken, "stop_reason": "max_iterations"}
