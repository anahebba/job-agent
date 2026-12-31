// Tiny fetch wrapper: adds the JWT, parses JSON, turns errors into readable messages.
const TOKEN_KEY = "jobagent_token";

export const getToken = () => localStorage.getItem(TOKEN_KEY);
export const setToken = (t) => localStorage.setItem(TOKEN_KEY, t);
export const clearToken = () => localStorage.removeItem(TOKEN_KEY);

export async function api(path, { method = "GET", body } = {}) {
  const isForm = body instanceof FormData; // file uploads: browser sets the multipart header itself
  const headers = isForm ? {} : { "Content-Type": "application/json" };
  const token = getToken();
  if (token) headers.Authorization = `Bearer ${token}`;

  const res = await fetch(`/api${path}`, {
    method,
    headers,
    body: body ? (isForm ? body : JSON.stringify(body)) : undefined,
  });
  const data = await res.json().catch(() => null);

  if (!res.ok) {
    // The login is over, so show the login page again
    if (res.status === 401 && token) {
      clearToken();
      window.location.reload();
    }
    const detail = data?.detail;
    const msg = Array.isArray(detail)
      ? detail.map((d) => d.msg).join(", ") // FastAPI validation errors
      : detail || `Request failed (${res.status})`;
    throw new Error(msg);
  }
  return data;
}
