"""
The agent loop: Claude (planner) + our MCP server (tools) + a hard step limit + full logging.

    user goal ─▶ Claude ──tool_use──▶ MCP client ──JSON-RPC/stdio──▶ MCP server (our 8 tools)
                   ▲                                                     │
                   └──────────────── tool_result ◀───────────────────────┘
    ...repeat until Claude answers without tools, or the step limit is hit.

Design points
  - Tools are DISCOVERED from the MCP server at runtime (list_tools), not hard-coded here.
  - The MCP server is launched as a subprocess with JOBAGENT_USER_ID from the logged-in
    session, so whose data the agent touches is fixed before the model says anything.
  - Hard cap on tool calls (AGENT_MAX_STEPS, default 15) so a confused model can't loop forever.
  - Every model turn and tool call is stored (AgentStep) with tokens + latency; totals on AgentRun.
  - Tool errors go back to Claude as is_error results so it can correct itself.
  - No API key -> keyword agent (keyword_agent.py) drives the same MCP tools, same logs.
"""
import json
import logging
import os
import sys
import time
from collections.abc import Awaitable, Callable
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Any

from mcp import Client
from mcp.client.stdio import StdioServerParameters

from app.config import settings
from app.db import SessionLocal

session_factory = SessionLocal  # tests swap this for the test DB
from app.models import AgentRun, AgentStep, Profile

log = logging.getLogger(__name__)

RUN_MCP = Path(__file__).resolve().parents[2] / "run_mcp.py"
MAX_RESULT_CHARS = 8000  # what we send back to the model per tool call
MAX_LOG_CHARS = 20000  # what we keep in the DB per tool call

EventFn = Callable[[dict], Awaitable[None]]

SYSTEM = """You are a job-search agent working for {name}, a software engineer in India. Today is {today}.
You act ONLY through the provided tools.
Rules:
- Nothing is ever submitted. The furthest you can go is add_to_approval_queue; the user approves in the app. Never say you applied.
- Use job_id values from tool results. Never invent jobs, companies, salaries or links.
- Be efficient: at most {max_steps} tool calls in total. Don't repeat an identical call.
- Salaries are in LPA. If a salary isn't listed, say "not listed".
- If a tool returns an error, adjust (different arguments or another tool) instead of retrying the same call.
- Finish with a short plain-text summary: the best jobs (title, company, score, one-line why), anything you
  prepared or queued, and what the user should check. No tool calls in your final message."""


# ------------------------------------------------------------------ MCP connection


def mcp_server_params(user_id: int) -> StdioServerParameters:
    """Launch our MCP server for THIS user. Identity is set here, from the session, not by the model."""
    env = {k: v for k, v in os.environ.items() if k != "JOBAGENT_USER_EMAIL"}
    env["JOBAGENT_USER_ID"] = str(user_id)
    return StdioServerParameters(command=sys.executable, args=[str(RUN_MCP)], env=env)


def to_claude_tools(mcp_tools) -> list[dict]:
    """MCP tool definitions -> Anthropic Messages API tool definitions (same JSON schema)."""
    return [{"name": t.name, "description": t.description or "", "input_schema": t.input_schema}
            for t in mcp_tools]


def result_text(result) -> str:
    parts = [c.text for c in (result.content or []) if getattr(c, "type", None) == "text"]
    if parts:
        return "\n".join(parts)
    return json.dumps(result.structured_content or {}, default=str)


# ------------------------------------------------------------------ logging helpers


class RunLogger:
    """Writes the run + steps to the DB and forwards events to an optional listener (Phase 6 streaming)."""

    def __init__(self, user_id: int, prompt: str, kind: str, mode: str, on_event: EventFn | None):
        self.db = session_factory()
        self.on_event = on_event
        self.run = AgentRun(user_id=user_id, prompt=prompt, kind=kind, mode=mode, status="running",
                            model=settings.anthropic_model if mode == "claude" else None,
                            tool_calls=0, llm_calls=0, input_tokens=0, output_tokens=0, latency_ms=0)
        self.db.add(self.run)
        self.db.commit()
        self.index = 0
        self.t0 = time.perf_counter()

    async def emit(self, event: dict) -> None:
        if self.on_event:
            try:
                await self.on_event({"run_id": self.run.id, **event})
            except Exception:  # a broken listener must never break the run
                log.exception("agent event listener failed")

    async def model_turn(self, text: str, in_tok: int, out_tok: int, ms: int) -> None:
        self.index += 1
        self.run.llm_calls += 1
        self.run.input_tokens += in_tok
        self.run.output_tokens += out_tok
        self.db.add(AgentStep(run_id=self.run.id, index=self.index, type="model", text=text or None,
                              input_tokens=in_tok, output_tokens=out_tok, latency_ms=ms))
        self.db.commit()
        await self.emit({"type": "model", "index": self.index, "text": text, "input_tokens": in_tok,
                         "output_tokens": out_tok, "latency_ms": ms})

    async def tool_start(self, name: str, args: dict) -> None:
        await self.emit({"type": "tool_start", "index": self.index + 1, "tool": name, "arguments": args})

    async def tool_call(self, name: str, args: dict, text: str, is_error: bool, ms: int) -> None:
        self.index += 1
        self.run.tool_calls += 1
        self.db.add(AgentStep(run_id=self.run.id, index=self.index, type="tool", tool_name=name,
                              arguments=args, result=text[:MAX_LOG_CHARS], is_error=is_error, latency_ms=ms))
        self.db.commit()
        await self.emit({"type": "tool", "index": self.index, "tool": name, "arguments": args,
                         "result": text[:2000], "is_error": is_error, "latency_ms": ms})

    async def finish(self, status: str, final_text: str | None = None, error: str | None = None) -> AgentRun:
        self.run.status, self.run.final_text, self.run.error = status, final_text, error
        self.run.latency_ms = int((time.perf_counter() - self.t0) * 1000)
        self.run.finished_at = datetime.now(timezone.utc)
        self.db.commit()
        await self.emit({"type": "done", "status": status, "final_text": final_text, "error": error,
                         "tool_calls": self.run.tool_calls, "input_tokens": self.run.input_tokens,
                         "output_tokens": self.run.output_tokens, "latency_ms": self.run.latency_ms})
        run_id = self.run.id
        self.db.close()
        db = session_factory()  # hand back a detached, fully-loaded copy
        run = db.get(AgentRun, run_id)
        db.expunge(run)
        db.close()
        return run


# ------------------------------------------------------------------ the loop


async def run_agent(
    user_id: int,
    prompt: str,
    kind: str = "chat",
    on_event: EventFn | None = None,
    anthropic_client=None,
    mcp_target: Any = None,
    max_steps: int | None = None,
) -> AgentRun:
    """
    Run one agent task for user_id. `mcp_target` and `anthropic_client` are injectable for tests
    (in-process MCP server, fake Claude). By default: our MCP server over stdio + real Claude.
    """
    max_steps = max_steps or settings.agent_max_steps
    use_claude = bool(settings.anthropic_api_key) or anthropic_client is not None
    logger = RunLogger(user_id, prompt, kind, "claude" if use_claude else "keyword", on_event)
    target = mcp_target if mcp_target is not None else mcp_server_params(user_id)

    try:
        async with Client(target) as mcp:
            tools = (await mcp.list_tools()).tools
            await logger.emit({"type": "start", "mode": logger.run.mode, "tools": [t.name for t in tools]})
            if not use_claude:
                from app.agent.keyword_agent import run_keyword_agent

                return await run_keyword_agent(mcp, prompt, kind, logger, max_steps)
            return await _claude_loop(mcp, tools, user_id, prompt, logger, max_steps, anthropic_client)
    except Exception as exc:  # MCP server failed to start, Claude API down, etc.
        log.exception("agent run failed")
        return await logger.finish("error", error=f"{exc.__class__.__name__}: {exc}"[:1000])


async def _claude_loop(mcp: Client, tools, user_id: int, prompt: str, logger: RunLogger, max_steps: int,
                       client=None) -> AgentRun:
    if client is None:
        import anthropic

        client = anthropic.AsyncAnthropic(api_key=settings.anthropic_api_key, timeout=120, max_retries=2)

    db = session_factory()
    profile = db.query(Profile).filter_by(user_id=user_id).one_or_none()
    name = (profile.full_name if profile and profile.full_name else "the user")
    db.close()

    system = SYSTEM.format(name=name, today=date.today().isoformat(), max_steps=max_steps)
    claude_tools = to_claude_tools(tools)
    messages: list[dict] = [{"role": "user", "content": prompt}]
    tool_calls = 0

    while True:
        t = time.perf_counter()
        response = await client.messages.create(
            model=settings.anthropic_model, max_tokens=4000, system=system, tools=claude_tools, messages=messages,
        )
        ms = int((time.perf_counter() - t) * 1000)
        text = "".join(b.text for b in response.content if b.type == "text").strip()
        usage = response.usage
        await logger.model_turn(text, usage.input_tokens, usage.output_tokens, ms)

        tool_uses = [b for b in response.content if b.type == "tool_use"]
        if response.stop_reason != "tool_use" or not tool_uses:
            return await logger.finish("done", final_text=text or "(no summary)")

        # keep the assistant turn exactly as returned (tool_use ids must match our tool_results)
        messages.append({"role": "assistant", "content": response.content})
        results = []
        for block in tool_uses:
            if tool_calls >= max_steps:
                results.append({"type": "tool_result", "tool_use_id": block.id, "is_error": True,
                                "content": "Step limit reached; this call was not executed."})
                continue
            tool_calls += 1
            args = dict(block.input or {})
            await logger.tool_start(block.name, args)
            t = time.perf_counter()
            try:
                r = await mcp.call_tool(block.name, args)
                out, is_error = result_text(r), bool(r.is_error)
            except Exception as exc:  # transport-level failure
                out, is_error = f"Tool call failed: {exc.__class__.__name__}: {exc}", True
            await logger.tool_call(block.name, args, out, is_error, int((time.perf_counter() - t) * 1000))
            results.append({"type": "tool_result", "tool_use_id": block.id, "is_error": is_error,
                            "content": out[:MAX_RESULT_CHARS]})
        messages.append({"role": "user", "content": results})

        if tool_calls >= max_steps:
            # one last model turn is allowed to summarise what it has; it can't run more tools
            messages.append({"role": "user", "content": (
                f"You have used all {max_steps} tool calls. Write your final summary now without calling tools.")})
            t = time.perf_counter()
            final = await client.messages.create(
                model=settings.anthropic_model, max_tokens=2000, system=system, tools=claude_tools,
                messages=_merge_trailing_user(messages),
            )
            ms = int((time.perf_counter() - t) * 1000)
            text = "".join(b.text for b in final.content if b.type == "text").strip()
            await logger.model_turn(text, final.usage.input_tokens, final.usage.output_tokens, ms)
            return await logger.finish("max_steps", final_text=text or f"Stopped after {max_steps} tool calls.")


def _merge_trailing_user(messages: list[dict]) -> list[dict]:
    """The API wants alternating roles: fold a trailing plain user message into the tool_result turn."""
    if len(messages) >= 2 and messages[-1]["role"] == messages[-2]["role"] == "user":
        prev, last = messages[-2], messages[-1]
        merged = list(prev["content"]) + [{"type": "text", "text": last["content"]}]
        return messages[:-2] + [{"role": "user", "content": merged}]
    return messages
