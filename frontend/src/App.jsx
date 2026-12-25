import { useEffect, useState } from "react";
import { api, clearToken, getToken } from "./api/client.js";
import Login from "./pages/Login.jsx";
import Dashboard from "./pages/Dashboard.jsx";

export default function App() {
  const [user, setUser] = useState(null);
  const [checking, setChecking] = useState(!!getToken());

  // On load, if we have a saved token, ask the backend who we are.
  useEffect(() => {
    if (!getToken()) return;
    api("/auth/me")
      .then(setUser)
      .catch(() => clearToken())
      .finally(() => setChecking(false));
  }, []);

  const logout = () => {
    clearToken();
    setUser(null);
  };

  if (checking) return <div className="center muted">Loading…</div>;
  if (!user) return <Login onLoggedIn={setUser} />;
  return <Dashboard user={user} onLogout={logout} />;
}
