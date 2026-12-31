# Job Hunt Agent

An AI job-hunting agent that finds SWE, Full-Stack and Backend roles (about 3 years' experience, Bengaluru or remote India), scores them against your resume and prepares applications for your approval. Its AI core is an **MCP server** plus a **Claude tool-use agent loop**.

> **Nothing is ever submitted automatically.** Approving a job only opens the apply page and copies the cover letter.

## Stack
FastAPI · SQLAlchemy · PostgreSQL (pgvector image) · React + Vite · MCP Python SDK (FastMCP) · Anthropic Claude API

## AI through AI Nexus
With `NEXUS_API_KEY` in `.env`, these jobs go through [AI Nexus](https://github.com/anahebba/ai-nexus-gateway), which picks the prompt and model and guards the budget:

| Job in Nexus | Used for |
| --- | --- |
| `jobs.cover_letter` | the letter and the answers |
| `jobs.page_details` | reading a job from a link |
| `jobs.resume_profile` | reading your resume |
| `jobs.interview_prep` | practice questions in the tracker |

1. Register `job-agent-app` in the Nexus console and copy the key into `.env` as `NEXUS_API_KEY`.
2. Run `dev/add-job-app-ai-jobs.sql` from the Nexus project once.

- **Your email and phone number are removed** before a resume is sent.
- When Nexus refuses or is down, the app uses a template and says why. It does not go to Claude directly, because that would go around the budget.
- **The agent itself still calls Claude directly.** It needs tools, and Nexus does not support them yet.

The web page runs on http://localhost:5175.

## Project layout
```
job-agent/
├── .env.example          # copy to .env (never commit .env)
├── docker-compose.yml    # Postgres 16 + pgvector
├── backend/
│   ├── app/
│   │   ├── main.py       # FastAPI app, CORS, /api/health
│   │   ├── config.py     # settings from .env
│   │   ├── db.py         # engine, session, get_db dependency
│   │   ├── models.py     # SQLAlchemy models (User, Profile, Preferences, Job, JobScore)
│   │   ├── schemas.py    # Pydantic models incl. ResumeProfile (the structured-output contract)
│   │   ├── deps.py       # get_current_user: the only source of user_id
│   │   ├── core/security.py  # bcrypt + JWT
│   │   ├── services/resume_text.py    # PDF/DOCX -> text
│   │   ├── services/resume_parser.py  # Claude structured outputs + keyword fallback
│   │   ├── services/scoring.py        # explainable 0-100 job scoring + hard filters
│   │   ├── services/jobs.py           # refresh / rank workflows (reused by MCP tools later)
│   │   ├── services/job_sources.py    # sample JSON + upsert
│   │   ├── services/adzuna.py         # real jobs: throttled Adzuna client + mapping
│   │   ├── services/company_types.py  # product / MNC / service lookup list
│   │   ├── data/sample_jobs.json      # 30 FICTIONAL sample jobs
│   │   ├── services/applications.py   # save / draft / approval queue / tracker + human-only rules
│   │   ├── services/job_link.py       # add-by-URL: safe fetch (SSRF guard) + JSON-LD + Claude extraction
│   │   ├── mcp_server.py              # MCP server: 8 tools (MCP SDK v2 MCPServer)
│   │   ├── agent/loop.py              # agent loop: Claude + MCP client, 15-step cap, run logging
│   │   ├── agent/keyword_agent.py     # no-API-key fallback planner (same tools, same logs)
│   │   ├── agent/daily.py             # once-a-day run (background task) + CLI
│   │   └── routers/  auth.py, profile.py, jobs.py, agent.py (run, daily, run logs)
│   ├── run_mcp.py        # MCP launcher (stdio) + --print-config for Claude Desktop
│   └── tests/            # auth, parser (fake Claude client), profile API; fixtures/ sample resume
└── frontend/
    ├── vite.config.js    # proxies /api -> :8000
    └── src/ (App, pages/Login|Dashboard|Profile|Jobs|Agent, components/TagInput, api/client, styles.css)
```

## Run locally
Prerequisites: Docker, Python 3.11+ (macOS: `brew install python@3.12`), Node 18+.
The DB runs on host port **5433** so it never clashes with a local Postgres on 5432.

```bash
# 1. Config
cp .env.example .env
python -c "import secrets; print(secrets.token_urlsafe(48))"   # paste into JWT_SECRET in .env

# 2. Database
docker compose up -d db

# 3. Backend  (http://localhost:8000/docs)
cd backend
python -m venv .venv && source .venv/bin/activate    # Windows: .venv\Scripts\activate
pip install -r requirements.txt
uvicorn app.main:app --reload

# 4. Frontend (http://localhost:5173), in a new terminal
cd frontend
npm install
npm run dev
```

## Verify
```bash
curl localhost:8000/api/health        # {"status":"ok","db":"ok","ai_enabled":false}
cd backend && pytest -q               # 77 passed (in-memory SQLite, never calls the real Claude API)
# or test against Postgres:
docker exec jobagent-db createdb -U jobagent jobagent_test
TEST_DATABASE_URL=postgresql+psycopg://jobagent:jobagent@localhost:5433/jobagent_test pytest -q
```
Then in the browser: create an account, reload the page (you should stay logged in), and log out.

## Phases
1. ✅ Project setup, DB, login
2. ✅ Resume parsing and profile (structured output)
3. ✅ Sample jobs, keyword scoring and dashboard
4. ✅ MCP server, tested with MCP Inspector and Claude Desktop
5. ✅ Agent loop, daily run and run logs
6. Agent chat panel
7. Add-by-link, approval queue and tracker
8. RAG (pgvector) and evals

## How resume parsing works (Phase 2)
1. `POST /api/profile/resume`: PDF/DOCX → plain text (`pypdf` / `python-docx`), max 5 MB.
2. **With `ANTHROPIC_API_KEY`:** `client.messages.parse(output_format=ResumeProfile)`. The SDK sends the
   Pydantic model's JSON schema as `output_config.format`, the API constrains Claude to valid JSON for that
   schema, and the SDK parses it back into a `ResumeProfile`.
   (Forcing a tool call with `tool_choice: {"type": "tool"}` was the older approach; newer models reject it.)
3. **Without a key, or if Claude errors or returns invalid data:** a regex/keyword parser fills the profile so
   the app still works, and the UI shows why Claude wasn't used.
4. You review and edit everything on the Profile page. Preferences (roles, years, locations, work mode,
   minimum LPA, company type) default to sensible values until first saved.

## How job scoring works (Phase 3)
`services/scoring.py` is a pure function `score_job(profile, prefs, job)` → score 0–100, up to 3 reasons, matched/missing skills, and a breakdown.

| Part | Points | Rule |
|---|---|---|
| Skills | 40 | share of the job's skills you have (aliases: React.js = React, AWS Lambda counts as AWS) |
| Salary | 20 | 10 at your minimum CTC, up to 20 at 2× it; unlisted salary = 8 |
| Role/title | 15 | title matches your role keywords or roles you fit; off-target titles (SRE, frontend…) get 0 |
| Experience | 15 | in range = 15; slightly under = 8; well under = **−15 with a "Stretch" caveat** |
| Location | 5 | |
| Company type | 5 | Product 5, MNC/Startup 3 |

**Hard filters** (hidden, with the reason shown): needs 6+ years or more than your max; pays below your minimum CTC
(when listed); location, work mode or company type you didn't select. Ties are broken by higher pay, then newest.
Sample jobs are fictional and are hidden automatically once Adzuna keys are set.

## MCP server (Phase 4)
**Tools:** `get_profile`, `search_jobs`, `fetch_job_from_url`, `score_job`, `save_job`, `prepare_application`,
`add_to_approval_queue`, `update_tracker`. There is no submit tool.

**Security:**
- The user is fixed by the launching host via `JOBAGENT_USER_EMAIL` / `JOBAGENT_USER_ID`. No tool takes a `user_id`.
- Every `job_id` is ownership-checked.
- The agent can set Saved / Interview / Offer / Rejected; only the human sets Approved / Applied.
- `fetch_job_from_url` only fetches public http(s) addresses, checked on every redirect (SSRF guard).

**Try it in MCP Inspector** (Docker DB running, from `backend/` with the venv active):
```bash
npx @modelcontextprotocol/inspector -e JOBAGENT_USER_EMAIL=you@example.com "$(pwd)/.venv/bin/python" "$(pwd)/run_mcp.py"
```

**Claude Desktop:**
1. Run `python run_mcp.py --print-config you@example.com`.
2. Paste the output into Claude Desktop → Settings → Developer → Edit Config (`claude_desktop_config.json`).
3. Fully quit and reopen Claude Desktop.

## Real jobs: Adzuna (Phase 4.5)
Set `ADZUNA_APP_ID` / `ADZUNA_APP_KEY` in `.env` and the feed switches from the fictional samples to real listings.
The two are never mixed. Check your keys with: `python -m app.services.adzuna` (uses 1 API call).

- **Queries:** your first 4 role keywords × your locations (Bengaluru → `where=Bangalore`; Remote → `"<role> remote"`). Last 14 days, sorted by date.
- **Budget:** at most one fetch every `ADZUNA_MIN_INTERVAL_HOURS` (6), and at most `ADZUNA_MAX_CALLS_PER_DAY` (30) calls, tracked in `source_runs`. Rescoring is free and happens on every refresh.
- **Honest data:**
  - Adzuna's *estimated* salaries (`salary_is_predicted`) are ignored, so only employer-stated pay can pass the CTC filter.
  - Titles are stripped of `<strong>` tags.
  - Experience and work mode are parsed from the (truncated) description.
  - Company type comes from a small lookup list; unknown = neutral.
- **Scoring for real data:**
  - When a job lists fewer than 3 skills, the skill score is pulled toward neutral.
  - Internship and fresher titles are filtered out.
  - Senior titles with no stated years get a caveat.
- **Attribution:** "Jobs by Adzuna" appears on the dashboard, and links go through Adzuna's `redirect_url`.

## Agent loop (Phase 5)
```
goal ─▶ Claude ──tool_use──▶ MCP client ──stdio──▶ MCP server (8 tools) ──▶ Postgres
          ▲                                              │
          └──────────── tool_result (or is_error) ◀──────┘   ...until a final answer or 15 tool calls
```
- **Tools are discovered at runtime** (`list_tools`) and passed to Claude with their JSON schemas. Nothing is hard-coded in the loop.
- **Identity:** the backend launches `run_mcp.py` with `JOBAGENT_USER_ID` from the logged-in session.
- **Guard rails:**
  - `AGENT_MAX_STEPS` tool calls (15), then one final summary turn without tools.
  - Tool errors are returned with `is_error` so Claude can correct course.
  - There is no submit tool.
- **Logging:** each run is an `agent_runs` row (status, mode, tokens, latency). Each model turn and tool call is an `agent_steps` row (arguments, truncated result, tokens, ms). You can view them in the Agent tab.
- **Daily run:** a background task in the web app runs `DAILY_PROMPT` once a day after `DAILY_RUN_HOUR` for every user with a resume:
  1. search with refresh
  2. open thin listings in full (`fetch_job_from_url`, which enriches the same job)
  3. draft and queue the best 2
  4. summarise

  You can also run it with the Agent tab button or `python -m app.agent.daily --user you@example.com`.
- **No API key:** `keyword_agent.py` runs a fixed plan through the same MCP tools and logging.
