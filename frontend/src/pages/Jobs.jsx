import { useEffect, useState } from "react";
import { api } from "../api/client.js";
import AddJob from "../components/AddJob.jsx";

export default function Jobs({ applications, onChanged }) {
  const [jobs, setJobs] = useState(null);
  const [filtered, setFiltered] = useState([]);
  const [stats, setStats] = useState(null);
  const [showFiltered, setShowFiltered] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [isAdding, setIsAdding] = useState(false);
  const [added, setAdded] = useState(null);
  const listed = new Map((applications ?? []).map((a) => [a.job_id, a]));

  async function load() {
    // Sequential on purpose: /top scores jobs on first visit, /filtered reads those scores.
    const top = await api("/jobs/top?limit=10");
    const hidden = await api("/jobs/filtered");
    setJobs(top);
    setFiltered(hidden);
  }

  async function refresh() {
    setBusy(true);
    setError("");
    try {
      setStats(await api("/jobs/refresh", { method: "POST" }));
      await load();
    } catch (e) {
      setError(e.message);
    } finally {
      setBusy(false);
    }
  }

  useEffect(() => {
    load().catch((e) => setError(e.message));
  }, []);

  if (error) return <div className="card error">{error}</div>;
  if (!jobs) return <div className="muted">Scoring jobs…</div>;

  return (
    <div className="stack wide">
      <div className="toolbar">
        <div className="muted small">
          {stats
            ? `${stats.jobs_scanned} jobs checked: ${stats.matches} match your filters, ${stats.filtered} are hidden.`
            : `Your best ${jobs.length} matches. Your filters hide ${filtered.length} jobs.`}
          {stats?.source_note && <div className="notice">{stats.source_note}</div>}
        </div>
        <div className="row">
          <button className="btn ghost" onClick={refresh} disabled={busy}>{busy ? "Looking…" : "Look for new jobs"}</button>
          <button className="btn primary" onClick={() => setIsAdding(true)}>Add a job</button>
        </div>
      </div>
      {isAdding && <AddJob onClose={() => setIsAdding(false)} onAdded={(job) => { setIsAdding(false); setAdded(job); load(); }} />}
      {added && <JobCard job={added} application={listed.get(added.id)} onChanged={onChanged} />}

      {jobs.length === 0 && (
        <div className="card muted">No jobs match your filters. Try lowering minimum CTC or adding locations.</div>
      )}
      {jobs.filter((job) => job.id !== added?.id).map((job) => (
        <JobCard key={job.id} job={job} application={listed.get(job.id)} onChanged={onChanged} />
      ))}

      <SourceCredit jobs={jobs} />

      {filtered.length > 0 && (
        <div>
          <button className="btn link" onClick={() => setShowFiltered((s) => !s)}>
            {showFiltered ? "Hide" : "Show"} {filtered.length} jobs hidden by your filters
          </button>
          {showFiltered && (
            <div className="card filtered-list">
              {filtered.map((j) => (
                <div key={j.id} className="filtered-row">
                  <span>
                    <b>{j.title}</b> <span className="muted">at {j.company}</span>
                  </span>
                  <span className="muted small">{j.filter_reason}</span>
                </div>
              ))}
            </div>
          )}
        </div>
      )}
    </div>
  );
}

function JobCard({ job, application, onChanged }) {
  const [open, setOpen] = useState(false);
  return (
    <article className="card job">
      <div className="score" style={{ "--score": job.score }} title={breakdownText(job.breakdown)}>
        <span>{job.score}</span>
      </div>
      <div className="job-body">
        <div className="job-head">
          <div>
            <h2>{job.title}</h2>
            <div className="meta">
              <span>{job.company}</span>
              {job.company_type && <span className="badge">{job.company_type}</span>}
              {job.source === "sample" && <span className="badge sample-badge" title="Fictional job for testing">Sample</span>}
              <span>{job.location}</span>
              {job.work_mode && <span>{job.work_mode}</span>}
              <span>{salaryText(job)}</span>
              {job.posted_at && <span>{ago(job.posted_at)}</span>}
              {job.exp_min != null && <span>{expText(job)}</span>}
            </div>
          </div>
          {job.url && (
            <a className="btn link" href={job.url} target="_blank" rel="noreferrer">Open job</a>
          )}
        </div>

        <ul className="reasons">
          {job.reasons.map((r) => (
            <li key={r} className={r.startsWith("Stretch") || r.startsWith("Title suggests") ? "warn" : ""}>
              {r}
            </li>
          ))}
        </ul>

        {job.missing_skills.length > 0 && (
          <div className="missing">
            <span className="muted small">Missing:</span>
            {job.missing_skills.map((s) => (
              <span className="tag missing-tag" key={s}>
                {s}
              </span>
            ))}
          </div>
        )}

        <div className="job-actions">
          <JobActions job={job} application={application} onChanged={onChanged} />
          <button className="btn link" onClick={() => setOpen((o) => !o)}>{open ? "Hide details" : "Details"}</button>
        </div>
        {open && (
          <div className="details">
            <p>{job.description}</p>
            <p className="muted small">Score breakdown: {breakdownText(job.breakdown)}</p>
          </div>
        )}
      </div>
    </article>
  );
}

function JobActions({ job, application, onChanged }) {
  const [busy, setBusy] = useState("");
  const [message, setMessage] = useState("");

  async function run(name, action) {
    setBusy(name);
    setMessage("");
    try {
      await action();
    } catch (e) {
      setMessage(e.message);
    } finally {
      setBusy("");
    }
  }
  const save = () => run("save", async () => onChanged(await api(`/applications/${job.id}/save`, { method: "POST" })));
  const write = () => run("write", async () => {
    const result = await api(`/applications/${job.id}/draft`, { method: "POST", body: {} });
    onChanged(result.application);
    if (result.problem) setMessage(`A template was used. ${result.problem}`);
  });

  if (application?.queue_state === "pending") return <><a className="btn primary" href="#/review">Review the letter</a>{message && <span className="error">{message}</span>}</>;
  if (application && application.status !== "Saved") return <a className="btn ghost" href="#/tracker">{application.status}</a>;
  return (
    <>
      <button className="btn primary" onClick={write} disabled={!!busy}>{busy === "write" ? "Writing…" : "Write a letter"}</button>
      {application ? <span className="muted">Saved</span> : <button className="btn ghost" onClick={save} disabled={!!busy}>Save</button>}
      {message && <span className="error" role="alert">{message}</span>}
    </>
  );
}

function SourceCredit({ jobs }) {
  if (jobs.some((j) => j.source === "adzuna")) {
    return (
      <div className="muted small credit">
        Jobs by{" "}
        <a href="https://www.adzuna.in" target="_blank" rel="noreferrer">
          Adzuna
        </a>
        . Salaries shown only when the employer listed them.
      </div>
    );
  }
  if (jobs.some((j) => j.source === "sample")) {
    return <div className="muted small credit">Showing fictional sample jobs. Add Adzuna keys in .env for real listings.</div>;
  }
  return null;
}

function salaryText(j) {
  if (!j.salary_max_lpa) return "Salary not listed";
  return j.salary_min_lpa ? `₹${j.salary_min_lpa}–${j.salary_max_lpa} LPA` : `up to ₹${j.salary_max_lpa} LPA`;
}

function expText(j) {
  return j.exp_max != null ? `${j.exp_min}–${j.exp_max} yrs` : `${j.exp_min}+ yrs`;
}

function ago(dateStr) {
  const days = Math.floor((Date.now() - new Date(dateStr + "T00:00:00")) / 86400000);
  return days <= 0 ? "today" : days === 1 ? "1 day ago" : `${days} days ago`;
}

function breakdownText(b = {}) {
  return Object.entries(b)
    .map(([k, v]) => `${k} ${v}`)
    .join(" · ");
}
