import { useEffect, useState } from "react";
import { api } from "../api/client.js";
import Profile from "./Profile.jsx";
import Jobs from "./Jobs.jsx";
import Agent from "./Agent.jsx";

// Sections get filled in by later phases.
const TABS = [
  { id: "jobs", label: "Top Jobs", phase: 3 },
  { id: "profile", label: "Profile", phase: 2 },
  { id: "agent", label: "Agent", phase: 6 },
  { id: "queue", label: "Approval Queue", phase: 7 },
  { id: "tracker", label: "Tracker", phase: 7 },
];

export default function Dashboard({ user, onLogout }) {
  const [tab, setTab] = useState("jobs");
  const [health, setHealth] = useState(null);

  useEffect(() => {
    api("/health").then(setHealth).catch(() => setHealth({ status: "down" }));
  }, []);

  const current = TABS.find((t) => t.id === tab);

  return (
    <div className="layout">
      <aside className="sidebar">
        <div className="brand">
          Job Hunt <span className="accent">Agent</span>
        </div>
        <nav>
          {TABS.map((t) => (
            <button key={t.id} className={`nav-item ${t.id === tab ? "active" : ""}`} onClick={() => setTab(t.id)}>
              {t.label}
            </button>
          ))}
        </nav>
        <div className="sidebar-footer">
          <div className="muted small">{user.email}</div>
          <button className="btn ghost" onClick={onLogout}>
            Log out
          </button>
        </div>
      </aside>

      <main className="content">
        <header className="topbar">
          <h2>{current.label}</h2>
          {health && (
            <div className="status">
              <span className={`dot ${health.status === "ok" ? "ok" : "bad"}`} />
              API {health.status}
              {health.status === "ok" && (
                <span className="muted"> · AI {health.ai_enabled ? "on" : "off (keyword mode)"}</span>
              )}
            </div>
          )}
        </header>
        {tab === "profile" ? (
          <Profile />
        ) : tab === "jobs" ? (
          <Jobs />
        ) : tab === "agent" ? (
          <Agent />
        ) : (
          <div className="card placeholder">
            <p className="muted">Coming in Phase {current.phase}.</p>
          </div>
        )}
      </main>
    </div>
  );
}
