import { useEffect, useState } from "react";
import { api } from "../api/client.js";

export default function Jobs() {
  const [jobs, setJobs] = useState(null);
  const [filtered, setFiltered] = useState([]);
  const [stats, setStats] = useState(null);
  const [showFiltered, setShowFiltered] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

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
            ? `${stats.jobs_scanned} jobs scanned · ${stats.matches} match your filters · ${stats.filtered} hidden`
            : `Top ${jobs.length} matches · ${filtered.length} hidden by your filters`}
          {" · "}scored against your profile and preferences
          {stats?.source_note && <div className="notice">{stats.source_note}</div>}
        </div>
        <button className="btn ghost" onClick={refresh} disabled={busy}>
          {busy ? "Refreshing…" : "Refresh & rescore"}
        </button>
      </div>

      {jobs.length === 0 && (
        <div className="card muted">No jobs match your filters. Try lowering minimum CTC or adding locations.</div>
      )}
      {jobs.map((job, i) => (
        <JobCard key={job.id} job={job} rank={i + 1} />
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
                    <b>{j.title}</b> <span className="muted">· {j.company}</span>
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

function JobCard({ job, rank }) {
  const [open, setOpen] = useState(false);
  return (
    <article className="card job">
      <div className={`score ${scoreClass(job.score)}`} title={breakdownText(job.breakdown)}>
        {job.score}
      </div>
      <div className="job-body">
        <div className="job-head">
          <div>
            <h3>
              <span className="muted rank">#{rank}</span> {job.title}
            </h3>
            <div className="meta">
              <span>{job.company}</span>
              {job.company_type && <span className="badge">{job.company_type}</span>}
              {job.source === "sample" && <span className="badge sample-badge" title="Fictional job for testing">Sample</span>}
              <span>· {job.location}</span>
              {job.work_mode && <span>· {job.work_mode}</span>}
              <span>· {salaryText(job)}</span>
              {job.posted_at && <span>· {ago(job.posted_at)}</span>}
              {job.exp_min != null && <span>· {expText(job)}</span>}
            </div>
          </div>
          {job.url && (
            <a className="btn ghost small-btn" href={job.url} target="_blank" rel="noreferrer">
              View job ↗
            </a>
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

        <button className="btn link small" onClick={() => setOpen((o) => !o)}>
          {open ? "Hide details" : "Details"}
        </button>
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

const scoreClass = (s) => (s >= 80 ? "high" : s >= 60 ? "mid" : "low");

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
