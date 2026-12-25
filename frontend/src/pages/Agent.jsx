import { useEffect, useState } from "react";
import { api } from "../api/client.js";

// Phase 5: run the daily agent on demand + inspect every run (steps, tool args/results, tokens, latency).
// Phase 6 adds a chat box with live step-by-step streaming above this.
export default function Agent() {
  const [runs, setRuns] = useState(null);
  const [openId, setOpenId] = useState(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  const load = () => api("/agent/runs").then(setRuns).catch((e) => setError(e.message));
  useEffect(() => {
    load();
  }, []);

  async function runDaily() {
    setBusy(true);
    setError("");
    try {
      const run = await api("/agent/daily", { method: "POST" });
      await load();
      setOpenId(run.id);
    } catch (e) {
      setError(e.message);
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="stack wide">
      <div className="card agent-intro">
        <div>
          <h3>Daily agent</h3>
          <p className="muted small">
            Searches today's jobs, opens the full posting of promising ones, re-scores them, drafts applications for
            the best 2 and queues them for your review. Runs automatically once a day; nothing is ever submitted.
          </p>
        </div>
        <button className="btn primary" onClick={runDaily} disabled={busy}>
          {busy ? "Running… (1–2 min)" : "Run daily agent now"}
        </button>
      </div>
      {error && <div className="error">{error}</div>}

      <h3 className="section-title">Run log</h3>
      {!runs ? (
        <div className="muted">Loading…</div>
      ) : runs.length === 0 ? (
        <div className="card muted">No runs yet.</div>
      ) : (
        runs.map((r) => (
          <RunRow key={r.id} run={r} open={openId === r.id} onToggle={() => setOpenId(openId === r.id ? null : r.id)} />
        ))
      )}
    </div>
  );
}

function RunRow({ run, open, onToggle }) {
  const [detail, setDetail] = useState(null);

  useEffect(() => {
    if (open && !detail) api(`/agent/runs/${run.id}`).then(setDetail);
  }, [open]);

  return (
    <div className="card run">
      <button className="run-head" onClick={onToggle}>
        <span className={`status-dot ${run.status}`} />
        <span className="run-title">
          #{run.id} · {run.kind === "daily" ? "Daily run" : truncate(run.prompt, 60)}
        </span>
        <span className="muted small run-meta">
          {run.mode === "claude" ? run.model : "keyword mode"} · {run.tool_calls} tool calls ·{" "}
          {fmtTokens(run.input_tokens + run.output_tokens)} tokens · {(run.latency_ms / 1000).toFixed(1)}s ·{" "}
          {new Date(run.started_at).toLocaleString()}
        </span>
      </button>

      {open && (
        <div className="run-body">
          {!detail ? (
            <div className="muted small">Loading steps…</div>
          ) : (
            <>
              <ol className="steps">
                {detail.steps.map((s) => (
                  <Step key={s.index} step={s} />
                ))}
              </ol>
              <div className={`final ${run.status}`}>
                <div className="muted small">
                  {run.status === "done" ? "Final answer" : run.status === "max_steps" ? "Stopped at step limit" : "Error"}
                </div>
                <pre>{run.final_text || run.error}</pre>
              </div>
            </>
          )}
        </div>
      )}
    </div>
  );
}

function Step({ step }) {
  const [show, setShow] = useState(false);
  if (step.type === "model") {
    return (
      <li className="step model-step">
        <span className="step-kind">Claude</span>
        <span className="step-text">{step.text || <i className="muted">(chose tools)</i>}</span>
        <span className="muted small">
          {step.input_tokens}+{step.output_tokens} tok · {step.latency_ms} ms
        </span>
      </li>
    );
  }
  return (
    <li className={`step tool-step ${step.is_error ? "err" : ""}`}>
      <button className="step-line" onClick={() => setShow((s) => !s)}>
        <span className="step-kind tool">{step.tool_name}</span>
        <code className="args">{JSON.stringify(step.arguments)}</code>
        <span className="muted small">
          {step.is_error ? "error · " : ""}
          {step.latency_ms} ms
        </span>
      </button>
      {show && <pre className="result">{pretty(step.result)}</pre>}
    </li>
  );
}

const truncate = (s, n) => (s.length > n ? s.slice(0, n) + "…" : s);
const fmtTokens = (n) => (n >= 1000 ? `${(n / 1000).toFixed(1)}k` : n);
function pretty(text) {
  try {
    return JSON.stringify(JSON.parse(text), null, 2);
  } catch {
    return text;
  }
}
