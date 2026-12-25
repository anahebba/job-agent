"""
Fallback agent for when there's no Anthropic key: a fixed plan instead of an LLM planner.
It reads a few intents from the request with regexes, then calls the SAME MCP tools through
the SAME client and logger, so runs look identical in the logs (mode = "keyword").

Understood:  "remote" | "above/over 20 LPA" | role words (backend, java, full stack, python...)
             "prep/prepare (the) top 2" | daily runs (search + prep top 2 + queue)
"""
import json
import re
import time

from mcp import Client

from app.agent.loop import RunLogger, result_text

ROLE_WORDS = ["backend", "java", "python", "full stack", "full-stack", "fullstack", "frontend", "sde", "platform"]


def parse_request(prompt: str, kind: str) -> dict:
    p = prompt.lower()
    lpa = re.search(r"(\d+(?:\.\d+)?)\s*(?:\+)?\s*lpa", p)
    top = re.search(r"top\s*(\d+)", p)
    words = [w for w in ROLE_WORDS if w in p]
    query = " ".join("full stack" if w in ("full-stack", "fullstack") else w for w in words[:1])
    return {
        "query": query,
        "remote_only": "remote" in p,
        "min_salary_lpa": float(lpa.group(1)) if lpa else None,
        "prepare": kind == "daily" or bool(re.search(r"\bprep|prepare|draft|cover letter", p)),
        "top_n": 2 if kind == "daily" or not top else min(int(top.group(1)), 5),
        "queue": kind == "daily" or "queue" in p,
    }


async def run_keyword_agent(mcp: Client, prompt: str, kind: str, logger: RunLogger, max_steps: int):
    plan = parse_request(prompt, kind)
    steps = 0

    async def call(name: str, args: dict) -> tuple[dict | None, bool]:
        nonlocal steps
        steps += 1
        await logger.tool_start(name, args)
        t = time.perf_counter()
        r = await mcp.call_tool(name, args)
        text = result_text(r)
        await logger.tool_call(name, args, text, bool(r.is_error), int((time.perf_counter() - t) * 1000))
        try:
            return (r.structured_content or json.loads(text)), bool(r.is_error)
        except ValueError:
            return None, bool(r.is_error)

    search_args = {"query": plan["query"], "remote_only": plan["remote_only"], "limit": 10,
                   "refresh": kind == "daily"}
    if plan["min_salary_lpa"] is not None:
        search_args["min_salary_lpa"] = plan["min_salary_lpa"]
    found, err = await call("search_jobs", search_args)
    jobs = (found or {}).get("jobs", []) if not err else []

    lines = ["Keyword mode (no AI key): used a fixed plan.", ""]
    if not jobs:
        lines.append("No matching jobs found. Try fewer filters.")
        return await logger.finish("done", final_text="\n".join(lines))

    lines.append(f"Top matches ({len(jobs)} shown):")
    for j in jobs[:5]:
        lines.append(f"- {j['title']} at {j['company']}: score {j['score']}, salary {j['salary']}")

    if plan["prepare"]:
        lines.append("")
        for j in jobs[: plan["top_n"]]:
            if steps + 2 > max_steps:
                break
            draft, err = await call("prepare_application", {"job_id": j["job_id"]})
            if err:
                lines.append(f"Couldn't prepare {j['title']}: see the run log.")
                continue
            msg = f"Prepared a template draft for {j['title']} at {j['company']}"
            if plan["queue"]:
                _, qerr = await call("add_to_approval_queue", {"job_id": j["job_id"]})
                msg += "" if qerr else " and queued it for your review"
            lines.append(msg + ".")
        lines.append("Template drafts are generic; edit them before using. Nothing was submitted.")

    return await logger.finish("done", final_text="\n".join(lines))
