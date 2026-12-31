import { useEffect, useRef, useState } from "react";
import { api } from "../api/client.js";
import TagInput from "../components/TagInput.jsx";

const LEVELS = ["entry", "mid", "senior", "lead"];
const WORK_MODES = ["Remote", "Hybrid", "Onsite"];
const COMPANY_TYPES = ["Product", "MNC", "Startup"];
const PROFILE_FIELDS = [
  "full_name", "headline", "location", "total_experience_years", "experience_level",
  "skills", "job_titles", "preferred_roles", "summary",
];

export default function Profile() {
  const [profile, setProfile] = useState(null);
  const [prefs, setPrefs] = useState(null);
  const [error, setError] = useState("");

  useEffect(() => {
    Promise.all([api("/profile"), api("/preferences")])
      .then(([p, pr]) => {
        setProfile(p);
        setPrefs(pr);
      })
      .catch((e) => setError(e.message));
  }, []);

  if (error) return <div className="card error">{error}</div>;
  if (!profile || !prefs) return <div className="muted">Loading…</div>;

  return (
    <div className="stack">
      <ResumeUpload profile={profile} onParsed={setProfile} />
      <ProfileForm profile={profile} onSaved={setProfile} />
      <PreferencesForm prefs={prefs} onSaved={setPrefs} />
    </div>
  );
}

// ---------------------------------------------------------------- Upload

function ResumeUpload({ profile, onParsed }) {
  const inputRef = useRef(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [drag, setDrag] = useState(false);

  async function upload(file) {
    if (!file) return;
    setError("");
    setBusy(true);
    try {
      const form = new FormData();
      form.append("file", file);
      onParsed(await api("/profile/resume", { method: "POST", body: form }));
    } catch (e) {
      setError(e.message);
    } finally {
      setBusy(false);
      if (inputRef.current) inputRef.current.value = "";
    }
  }

  return (
    <section className="card">
      <div className="section-head">
        <h2>Resume</h2>
        {profile.parsed_with && (
          <span className={`badge ${profile.parsed_with !== "keyword" ? "accent-badge" : ""}`}>
            Read {{ nexus: "through Nexus", claude: "by Claude" }[profile.parsed_with] ?? "by keywords"}
          </span>
        )}
      </div>
      <div
        className={`dropzone ${drag ? "drag" : ""}`}
        onClick={() => !busy && inputRef.current?.click()}
        onDragOver={(e) => {
          e.preventDefault();
          setDrag(true);
        }}
        onDragLeave={() => setDrag(false)}
        onDrop={(e) => {
          e.preventDefault();
          setDrag(false);
          upload(e.dataTransfer.files[0]);
        }}
      >
        {busy ? (
          <span>Reading your resume, about 10 seconds…</span>
        ) : profile.has_resume ? (
          <span>
            <b>{profile.resume_filename}</b> uploaded. Drop a new PDF/DOCX or click to replace.
          </span>
        ) : (
          <span>Drop your resume here or click to upload (PDF or DOCX, max 5 MB)</span>
        )}
      </div>
      <input
        ref={inputRef}
        type="file"
        accept=".pdf,.docx"
        hidden
        onChange={(e) => upload(e.target.files[0])}
      />
      {profile.parsed_with === "keyword" && profile.fallback_reason && (
        <div className="notice">
          The AI was not used: {profile.fallback_reason}. Fields were filled by the keyword parser; fix the issue
          and re-upload, or edit below.
        </div>
      )}
      {error && <div className="error">{error}</div>}
    </section>
  );
}

// ---------------------------------------------------------------- Profile

function ProfileForm({ profile, onSaved }) {
  const [form, setForm] = useState(profile);
  const [status, setStatus] = useState("");

  useEffect(() => setForm(profile), [profile]); // refresh after a new upload

  const set = (key) => (value) => {
    setForm((f) => ({ ...f, [key]: value }));
    setStatus("");
  };
  const onText = (key) => (e) => set(key)(e.target.value);

  async function save(e) {
    e.preventDefault();
    setStatus("Saving…");
    try {
      const body = Object.fromEntries(PROFILE_FIELDS.map((k) => [k, form[k]]));
      body.total_experience_years = Number(body.total_experience_years) || 0;
      body.location = body.location || null;
      body.full_name = body.full_name || null;
      onSaved(await api("/profile", { method: "PUT", body }));
      setStatus("Saved");
    } catch (err) {
      setStatus(err.message);
    }
  }

  return (
    <form className="card form-grid" onSubmit={save}>
      <div className="section-head span-2">
        <h2>Profile</h2>
        <span className="muted small">Review what was extracted and fix anything wrong.</span>
      </div>

      <label>
        Full name
        <input value={form.full_name || ""} onChange={onText("full_name")} />
      </label>
      <label>
        Location
        <input value={form.location || ""} onChange={onText("location")} />
      </label>
      <label className="span-2">
        Headline
        <input value={form.headline || ""} onChange={onText("headline")} />
      </label>
      <label>
        Experience (years)
        <input
          type="number"
          step="0.1"
          min="0"
          value={form.total_experience_years ?? 0}
          onChange={onText("total_experience_years")}
        />
      </label>
      <label>
        Level
        <select value={form.experience_level || "entry"} onChange={onText("experience_level")}>
          {LEVELS.map((l) => (
            <option key={l}>{l}</option>
          ))}
        </select>
      </label>
      <label className="span-2">
        Skills
        <TagInput value={form.skills || []} onChange={set("skills")} placeholder="e.g. Java, Spring Boot" />
      </label>
      <label className="span-2">
        Job titles held
        <TagInput value={form.job_titles || []} onChange={set("job_titles")} />
      </label>
      <label className="span-2">
        Roles you fit
        <TagInput value={form.preferred_roles || []} onChange={set("preferred_roles")} />
      </label>
      <label className="span-2">
        Summary
        <textarea rows={3} value={form.summary || ""} onChange={onText("summary")} />
      </label>

      <div className="span-2 actions">
        <span className="muted small">{status}</span>
        <button className="btn primary">Save profile</button>
      </div>
    </form>
  );
}

// ---------------------------------------------------------------- Preferences

function PreferencesForm({ prefs, onSaved }) {
  const [form, setForm] = useState(prefs);
  const [status, setStatus] = useState("");

  const set = (key) => (value) => {
    setForm((f) => ({ ...f, [key]: value }));
    setStatus("");
  };
  const toggle = (key, item) =>
    set(key)(form[key].includes(item) ? form[key].filter((x) => x !== item) : [...form[key], item]);

  async function save(e) {
    e.preventDefault();
    setStatus("Saving…");
    try {
      const body = {
        ...form,
        exp_min: Number(form.exp_min),
        exp_max: Number(form.exp_max),
        min_ctc_lpa: Number(form.min_ctc_lpa) || 0,
      };
      onSaved(await api("/preferences", { method: "PUT", body }));
      setStatus("Saved");
    } catch (err) {
      setStatus(err.message);
    }
  }

  return (
    <form className="card form-grid" onSubmit={save}>
      <div className="section-head span-2">
        <h2>Job preferences</h2>
        <span className="muted small">Used to search, filter and rank jobs.</span>
      </div>

      <label className="span-2">
        Role keywords
        <TagInput value={form.role_keywords} onChange={set("role_keywords")} />
      </label>
      <label>
        Experience range (years)
        <div className="row">
          <input type="number" min="0" value={form.exp_min} onChange={(e) => set("exp_min")(e.target.value)} />
          <span className="muted">to</span>
          <input type="number" min="0" value={form.exp_max} onChange={(e) => set("exp_max")(e.target.value)} />
        </div>
      </label>
      <label>
        Minimum CTC (LPA)
        <input
          type="number"
          min="0"
          step="0.5"
          value={form.min_ctc_lpa}
          onChange={(e) => set("min_ctc_lpa")(e.target.value)}
        />
      </label>
      <label className="span-2">
        Locations
        <TagInput value={form.locations} onChange={set("locations")} />
      </label>
      <fieldset>
        <legend>Work mode</legend>
        <Checks options={WORK_MODES} selected={form.work_modes} onToggle={(o) => toggle("work_modes", o)} />
      </fieldset>
      <fieldset>
        <legend>Company type</legend>
        <Checks options={COMPANY_TYPES} selected={form.company_types} onToggle={(o) => toggle("company_types", o)} />
      </fieldset>

      <div className="span-2 actions">
        <span className="muted small">{status}</span>
        <button className="btn primary">Save preferences</button>
      </div>
    </form>
  );
}

function Checks({ options, selected, onToggle }) {
  return (
    <div className="checks">
      {options.map((o) => (
        <button
          type="button"
          key={o}
          className={`chip ${selected.includes(o) ? "on" : ""}`}
          onClick={() => onToggle(o)}
        >
          {o}
        </button>
      ))}
    </div>
  );
}
