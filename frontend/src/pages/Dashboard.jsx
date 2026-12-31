import { useCallback, useEffect, useState } from "react";
import { api } from "../api/client.js";
import { usePage } from "../usePage.js";
import Agent from "./Agent.jsx";
import Jobs from "./Jobs.jsx";
import Profile from "./Profile.jsx";
import Review from "./Review.jsx";
import Tracker from "./Tracker.jsx";

const PAGES = {
  jobs: ["Jobs", "The best matches for your resume, with the reasons.", Jobs],
  review: ["Letters to review", "Read, change and approve. Nothing is ever sent for you.", Review],
  tracker: ["Tracker", "Every job you saved, from the first look to the offer.", Tracker],
  agent: ["Agent", "Claude uses your tools step by step, and you can check every step.", Agent],
  profile: ["Profile", "Your resume and what you are looking for.", Profile],
};

export default function Dashboard({ user, onLogout }) {
  const hash = usePage();
  const page = hash in PAGES ? hash : "jobs";
  const [title, text, Page] = PAGES[page];
  const [health, setHealth] = useState(null);
  const [applications, setApplications] = useState(null);
  const [error, setError] = useState("");

  const reload = useCallback(
    () => api("/applications").then((all) => { setApplications(all); setError(""); }).catch((e) => setError(e.message)),
    [],
  );
  useEffect(() => {
    reload();
    api("/health").then(setHealth).catch(() => setHealth({ status: "down" }));
  }, [reload, page]);

  // One changed application replaces the old one, so the page does not jump
  const onChanged = (changed) =>
    setApplications((all) => [changed, ...(all ?? []).filter((a) => a.job_id !== changed.job_id)]);
  const waiting = (applications ?? []).filter((a) => a.queue_state === "pending").length;

  return (
    <div className="layout">
      <aside className="sidebar">
        <Logo />
        <nav aria-label="Pages">
          {Object.entries(PAGES).map(([key, [name]]) => (
            <a key={key} href={`#/${key}`} className={`nav-item ${key === page ? "active" : ""}`} aria-current={key === page ? "page" : undefined}>
              {name}
              {key === "review" && waiting > 0 && <span className="count">{waiting}</span>}
            </a>
          ))}
        </nav>
        <div className="sidebar-footer">
          <div>{health && aiText(health)}</div>
          <div className="email">{user.email}</div>
          <button className="btn quiet" onClick={onLogout}>Log out</button>
        </div>
      </aside>

      <main className="content">
        <header className="page-head">
          <h1>{title}</h1>
          <p className="muted">{text}</p>
        </header>
        {error && <div className="error" role="alert">{error}</div>}
        <Page applications={applications} onChanged={onChanged} reload={reload} health={health} />
      </main>
    </div>
  );
}

export function Logo() {
  return (
    <div className="brand">
      <svg viewBox="0 0 32 32" width="28" height="28" aria-hidden="true">
        <circle cx="16" cy="16" r="13" fill="none" stroke="currentColor" strokeWidth="2.5" opacity=".45" />
        <circle cx="16" cy="16" r="7" fill="none" stroke="currentColor" strokeWidth="2.5" />
        <path d="M16 16 27 5" stroke="var(--gold)" strokeWidth="3" strokeLinecap="round" />
        <circle cx="16" cy="16" r="2.5" fill="var(--gold)" />
      </svg>
      Job Hunt Agent
    </div>
  );
}

function aiText(health) {
  if (health.status !== "ok") return "The server does not answer";
  if (health.ai_route === "nexus") return "AI through Nexus";
  return health.ai_route === "claude" ? "AI directly from Claude" : "No AI, simple mode";
}
