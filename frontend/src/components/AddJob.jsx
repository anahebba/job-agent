import { useState } from "react";
import { api } from "../api/client.js";

export default function AddJob({ onAdded, onClose }) {
  const [isPasting, setIsPasting] = useState(false);
  const [form, setForm] = useState({ url: "", title: "", company: "", description: "" });
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const field = (name) => ({ value: form[name], onChange: (e) => setForm({ ...form, [name]: e.target.value }) });

  async function submit(e) {
    e.preventDefault();
    setBusy(true);
    setError("");
    try {
      const body = isPasting ? { ...form, url: form.url || null } : { url: form.url };
      onAdded(await api(isPasting ? "/jobs/add-text" : "/jobs/add-link", { method: "POST", body }));
    } catch (err) {
      setError(err.message);
      setBusy(false);
    }
  }

  return (
    <form className="card form-grid" onSubmit={submit}>
      <div className="section-head span-2">
        <h2>Add a job you found</h2>
        <button type="button" className="btn link" onClick={() => setIsPasting(!isPasting)}>{isPasting ? "Use a link" : "Paste the text instead"}</button>
      </div>
      <label className="span-2">Link{isPasting && ", if you have one"}<input type="url" required={!isPasting} placeholder="https://" {...field("url")} /></label>
      {isPasting && (
        <>
          <label>Job title<input required minLength={2} {...field("title")} /></label>
          <label>Company<input required {...field("company")} /></label>
          <label className="span-2">Job description<textarea rows={6} required minLength={50} {...field("description")} /></label>
        </>
      )}
      {!isPasting && <p className="muted small span-2">LinkedIn and Naukri block programs. For those, paste the text.</p>}
      {error && <div className="error span-2" role="alert">{error}</div>}
      <div className="actions span-2">
        <button type="button" className="btn ghost" onClick={onClose}>Cancel</button>
        <button className="btn primary" disabled={busy}>{busy ? "Reading the job…" : "Add job"}</button>
      </div>
    </form>
  );
}
