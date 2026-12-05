export interface User {
  id: string;
  username: string;
  is_admin: boolean;
}

export class ApiError extends Error {
  constructor(
    public status: number,
    message: string,
  ) {
    super(message);
  }
}

async function request<T>(method: string, path: string, body?: unknown): Promise<T> {
  const res = await fetch(path, {
    method,
    credentials: "same-origin",
    // The backend requires this header on every state-changing request (CSRF protection).
    headers: { "X-Mate-CSRF": "1", ...(body ? { "Content-Type": "application/json" } : {}) },
    body: body ? JSON.stringify(body) : undefined,
  });
  if (res.status === 204) return undefined as T;
  const data = await res.json().catch(() => ({}));
  if (!res.ok) {
    const detail = data?.detail;
    // FastAPI validation errors are arrays; show something readable for those.
    const msg = typeof detail === "string" ? detail : "Request failed";
    throw new ApiError(res.status, msg);
  }
  return data as T;
}

export const api = {
  me: () => request<User>("GET", "/api/auth/me"),
  login: (username: string, password: string) =>
    request<User>("POST", "/api/auth/login", { username, password }),
  logout: () => request<void>("POST", "/api/auth/logout"),
  inviteValid: (token: string) =>
    request<{ valid: boolean }>("GET", `/api/auth/invites/${encodeURIComponent(token)}`),
  register: (token: string, username: string, password: string) =>
    request<User>("POST", "/api/auth/register", { token, username, password }),
};
