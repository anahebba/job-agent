import { useState } from "react";
import { api } from "../api/client.js";

export default function Review({ applications, onChanged }) {
  if (!applications) return <p className="muted">Loading…</p>;
  const waiting = applications.filter((a) => a.queue_state === "pending");
  const approved = applications.filter((a) => a.status === "Approved");
  return (
    <div className="stack wide">
      {waiting.length + approved.length === 0 && (
        <div className="card empty">
          <p>No letters are waiting for you.</p>
          <a className="btn primary" href="#/jobs">Find a job to write for</a>
        </div>
      )}
      {waiting.map((a) => <Letter key={`${a.job_id}-${a.cover_letter}`} application={a} onChanged={onChanged} />)}
      {approved.length > 0 && <h2>Approved, now apply</h2>}
      {approved.map((a) => <ReadyToApply key={a.job_id} application={a} onChanged={onChanged} />)}
    </div>
  );
}

function Letter({ application, onChanged }) {
  const { job, job_id: jobId } = application;
  const [letter, setLetter] = useState(application.cover_letter ?? "");
  const [answers, setAnswers] = useState(application.answers);
  const [wish, setWish] = useState("");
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
  const save = () => api(`/applications/${jobId}`, { method: "PUT", body: { cover_letter: letter, answers } });
  const approve = () => run("approve", async () => {
    await save();
    onChanged(await api(`/applications/${jobId}/approve`, { method: "POST" }));
  });
  const reject = () => run("reject", async () => onChanged(await api(`/applications/${jobId}/reject`, { method: "POST" })));
  const rewrite = () => run("rewrite", async () => {
    const result = await api(`/applications/${jobId}/draft`, { method: "POST", body: { wish } });
    onChanged(result.application);
    if (result.problem) setMessage(`The AI was not used: ${result.problem}`);
  });
  const isEdited = letter !== (application.cover_letter ?? "") || JSON.stringify(answers) !== JSON.stringify(application.answers);

  return (
    <article className="card letter">
      <header className="section-head">
        <div>
          <h2>{job.title}</h2>
          <div className="muted">{job.company}{job.location && `, ${job.location}`}</div>
        </div>
        <span className="badge">{writtenBy(application.drafted_with)}</span>
      </header>
      <label>
        Cover letter
        <textarea className="paper" rows={13} value={letter} onChange={(e) => setLetter(e.target.value)} />
      </label>
      {answers.length > 0 && (
        <details>
          <summary>Answers to {answers.length} common questions</summary>
          {answers.map((qa, i) => (
            <label key={qa.question}>
              {qa.question}
              <textarea rows={4} value={qa.answer} onChange={(e) => setAnswers(answers.map((one, n) => (n === i ? { ...one, answer: e.target.value } : one)))} />
            </label>
          ))}
        </details>
      )}
      {/\[[^\]]+\]/.test(letter) && <p className="notice">Fill in the parts in [brackets] first.</p>}
      {message && <div className="error" role="alert">{message}</div>}
      <div className="letter-actions">
        <button className="btn primary" onClick={approve} disabled={!!busy}>{busy === "approve" ? "Saving…" : "Approve"}</button>
        <button className="btn ghost" onClick={reject} disabled={!!busy}>Not this one</button>
        <form className="rewrite" onSubmit={(e) => { e.preventDefault(); rewrite(); }}>
          <input aria-label="What should be different?" placeholder="Shorter, and more about Kafka" maxLength={300} required value={wish} onChange={(e) => setWish(e.target.value)} />
          <button className="btn ghost" disabled={!!busy}>{busy === "rewrite" ? "Writing…" : "Write again"}</button>
        </form>
      </div>
      {isEdited && <p className="muted small">Your changes are saved when you approve. "Write again" replaces them.</p>}
    </article>
  );
}

function ReadyToApply({ application, onChanged }) {
  const [message, setMessage] = useState("");

  async function copyAndOpen() {
    await navigator.clipboard.writeText(application.cover_letter ?? "");
    setMessage("The letter is copied. Paste it into the form.");
    if (application.job.url) window.open(application.job.url, "_blank", "noopener");
  }
  async function applied() {
    try {
      onChanged(await api(`/applications/${application.job_id}/status`, { method: "POST", body: { status: "Applied" } }));
    } catch (e) {
      setMessage(e.message);
    }
  }
  return (
    <article className="card row-card">
      <div>
        <h3>{application.job.title}</h3>
        <div className="muted">{application.job.company}</div>
        {message && <div className="small" role="status">{message}</div>}
      </div>
      <div className="row">
        <button className="btn ghost" onClick={copyAndOpen}>{application.job.url ? "Copy letter and open job" : "Copy letter"}</button>
        <button className="btn primary" onClick={applied}>I applied</button>
      </div>
    </article>
  );
}

const writtenBy = (who) => ({ nexus: "Written through Nexus", claude: "Written by Claude" })[who] ?? "From a template";
