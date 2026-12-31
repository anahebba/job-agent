import { useState } from "react";
import { api } from "../api/client.js";

const STAGES = ["Saved", "Approved", "Applied", "Interview", "Offer", "Rejected"];

export default function Tracker({ applications, onChanged, reload }) {
  const [openId, setOpenId] = useState(null);
  if (!applications) return <p className="muted">Loading…</p>;
  if (applications.length === 0) {
    return <div className="card empty"><p>You saved no jobs yet.</p><a className="btn primary" href="#/jobs">Look at jobs</a></div>;
  }
  const open = applications.find((a) => a.job_id === openId);
  const applied = applications.filter((a) => ["Applied", "Interview", "Offer"].includes(a.status) || a.history.some((h) => h.status === "Applied")).length;
  const answered = applications.filter((a) => a.history.some((h) => ["Interview", "Offer"].includes(h.status))).length;

  return (
    <div className="stack full">
      <p className="lead">
        {applied === 0 ? "You have not applied anywhere yet." : <>You applied to <b>{applied}</b> {applied === 1 ? "job" : "jobs"}, and <b>{answered}</b> led to an interview.</>}
      </p>
      <div className="board">
        {STAGES.map((stage) => {
          const here = applications.filter((a) => a.status === stage);
          return (
            <section key={stage} className={`stage ${stage.toLowerCase()}`} aria-label={stage}>
              <h3>{stage}<span>{here.length}</span></h3>
              {here.map((a) => (
                <button key={a.job_id} className={`ticket ${a.job_id === openId ? "open" : ""}`} onClick={() => setOpenId(a.job_id === openId ? null : a.job_id)}>
                  <b>{a.job.title}</b>
                  <span>{a.job.company}</span>
                  {a.score != null && <span className="small">{a.score}% match</span>}
                </button>
              ))}
            </section>
          );
        })}
      </div>
      {open && <Details key={open.job_id} application={open} onChanged={onChanged} onRemoved={() => { setOpenId(null); reload(); }} />}
    </div>
  );
}

function Details({ application, onChanged, onRemoved }) {
  const { job, job_id: jobId, interview_questions: questions } = application;
  const [notes, setNotes] = useState(application.notes ?? "");
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState("");

  async function run(action) {
    setBusy(true);
    setMessage("");
    try {
      await action();
    } catch (e) {
      setMessage(e.message);
    } finally {
      setBusy(false);
    }
  }
  const send = (path, method, body) => run(async () => onChanged(await api(`/applications/${jobId}${path}`, { method, body })));

  return (
    <article className="card details-card">
      <header className="section-head">
        <div><h2>{job.title}</h2><div className="muted">{job.company}{job.location && `, ${job.location}`}</div></div>
        <div className="row">
          {job.url && <a className="btn ghost" href={job.url} target="_blank" rel="noreferrer">Open job</a>}
          <button className="btn danger" disabled={busy} onClick={() => window.confirm(`Remove ${job.title} with its letter and notes?`) && run(async () => { await api(`/applications/${jobId}`, { method: "DELETE" }); onRemoved(); })}>Remove</button>
        </div>
      </header>
      {message && <div className="error" role="alert">{message}</div>}
      <div className="two">
        <div className="stack">
          <label>
            Where it stands
            <select value={application.status} disabled={busy} onChange={(e) => send("/status", "POST", { status: e.target.value })}>
              {STAGES.map((s) => <option key={s}>{s}</option>)}
            </select>
          </label>
          <label>
            Notes
            <textarea rows={4} value={notes} onChange={(e) => setNotes(e.target.value)} placeholder="Name of the recruiter, next date" />
          </label>
          <button className="btn ghost start" disabled={busy || notes === (application.notes ?? "")} onClick={() => send("", "PUT", { notes })}>Save notes</button>
          <ol className="history">
            {application.history.map((h, i) => <li key={i}><b>{h.status}</b> <span className="muted small">{new Date(h.at).toLocaleDateString([], { dateStyle: "medium" })}</span></li>)}
          </ol>
        </div>
        <div>
          <div className="section-head">
            <h3>Practice for the interview</h3>
            <button className="btn ghost" disabled={busy} onClick={() => send("/interview-prep", "POST")}>{busy ? "Please wait…" : questions.length ? "Write again" : "Write questions"}</button>
          </div>
          {questions.length === 0 && <p className="muted">The AI compares this job with your skills and writes questions you may get.</p>}
          {questions.map((q) => (
            <details key={q.question} className="question">
              <summary>{q.question}</summary>
              <p className="muted">{q.hint}</p>
            </details>
          ))}
        </div>
      </div>
    </article>
  );
}
