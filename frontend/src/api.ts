export interface User {
  id: string;
  username: string;
  is_admin: boolean;
}

export type Role = "manager" | "viewer";

export interface Workspace {
  id: string;
  name: string;
  role: Role; // the current user's role
}

export interface Member {
  user_id: string;
  username: string;
  role: Role;
}

export interface LetterboxdUser {
  id: string; // Letterboxd id
  username: string;
  display_name: string;
  avatar_url: string | null;
}

export interface Cinema {
  id: string; // Kinoheld id
  name: string;
  street: string;
  postcode: string;
  city: string;
  image_url: string | null; // small square picture, if the cinema has one
  distance_km: number | null; // only in proximity search results
}

export interface Place {
  id: string;
  name: string;
  latitude: number;
  longitude: number;
}

export type ActionType = "cinema_program";
export type CompareWith = "watchlist";

export interface Action {
  id: string;
  type: ActionType;
  name: string;
  enabled: boolean;
  compare_with: CompareWith[];
  cinemas: Cinema[];
}

export interface CinemaSearch {
  q?: string;
  place?: { latitude: number; longitude: number };
  radiusKm?: number;
}

export interface CacheKind {
  kind: string;
  label: string;
  count: number;
  ttl_seconds: number;
}

export interface CachedLetterboxdUser extends LetterboxdUser {
  fetched_at: string;
  stale: boolean;
  workspace_count: number;
}

export interface CachedCinema extends Omit<Cinema, "distance_km"> {
  fetched_at: string;
  stale: boolean;
  workspace_count: number;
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

  workspaces: () => request<Workspace[]>("GET", "/api/workspaces"),
  createWorkspace: (name: string) => request<Workspace>("POST", "/api/workspaces", { name }),
  workspace: (id: string) => request<Workspace>("GET", `/api/workspaces/${id}`),
  renameWorkspace: (id: string, name: string) =>
    request<Workspace>("PATCH", `/api/workspaces/${id}`, { name }),
  deleteWorkspace: (id: string) => request<void>("DELETE", `/api/workspaces/${id}`),
  members: (id: string) => request<Member[]>("GET", `/api/workspaces/${id}/members`),
  addMember: (id: string, username: string, role: Role) =>
    request<Member>("POST", `/api/workspaces/${id}/members`, { username, role }),
  setMemberRole: (id: string, userId: string, role: Role) =>
    request<void>("PATCH", `/api/workspaces/${id}/members/${userId}`, { role }),
  removeMember: (id: string, userId: string) =>
    request<void>("DELETE", `/api/workspaces/${id}/members/${userId}`),

  letterboxdUsers: (id: string) =>
    request<LetterboxdUser[]>("GET", `/api/workspaces/${id}/letterboxd-users`),
  searchLetterboxdUsers: (id: string, q: string) =>
    request<LetterboxdUser[]>(
      "GET",
      `/api/workspaces/${id}/letterboxd-users/search?q=${encodeURIComponent(q)}`,
    ),
  resolveLetterboxdUser: (id: string, url: string) =>
    request<LetterboxdUser>("POST", `/api/workspaces/${id}/letterboxd-users/resolve`, { url }),
  addLetterboxdUser: (id: string, letterboxdId: string) =>
    request<LetterboxdUser>("POST", `/api/workspaces/${id}/letterboxd-users`, {
      letterboxd_id: letterboxdId,
    }),
  removeLetterboxdUser: (id: string, letterboxdId: string) =>
    request<void>("DELETE", `/api/workspaces/${id}/letterboxd-users/${letterboxdId}`),

  actions: (id: string) => request<Action[]>("GET", `/api/workspaces/${id}/actions`),
  createAction: (id: string, type: ActionType, name: string) =>
    request<Action>("POST", `/api/workspaces/${id}/actions`, { type, name }),
  updateAction: (
    id: string,
    actionId: string,
    changes: { name?: string; enabled?: boolean; compare_with?: CompareWith[]; cinema_ids?: string[] },
  ) => request<Action>("PATCH", `/api/workspaces/${id}/actions/${actionId}`, changes),
  deleteAction: (id: string, actionId: string) =>
    request<void>("DELETE", `/api/workspaces/${id}/actions/${actionId}`),
  searchCinemas: (id: string, s: CinemaSearch) => {
    const params = new URLSearchParams();
    if (s.q) params.set("q", s.q);
    if (s.place) {
      params.set("latitude", String(s.place.latitude));
      params.set("longitude", String(s.place.longitude));
      params.set("radius_km", String(s.radiusKm ?? 15));
    }
    return request<Cinema[]>("GET", `/api/workspaces/${id}/cinemas/search?${params}`);
  },
  searchPlaces: (id: string, q: string) =>
    request<Place[]>("GET", `/api/workspaces/${id}/cinemas/places?q=${encodeURIComponent(q)}`),

  adminCacheKinds: () => request<CacheKind[]>("GET", "/api/admin/cache"),
  adminCachedLetterboxdUsers: (q: string, limit: number, offset: number) =>
    request<{ total: number; items: CachedLetterboxdUser[] }>(
      "GET",
      `/api/admin/cache/letterboxd-users?q=${encodeURIComponent(q)}&limit=${limit}&offset=${offset}`,
    ),
  adminCachedCinemas: (q: string, limit: number, offset: number) =>
    request<{ total: number; items: CachedCinema[] }>(
      "GET",
      `/api/admin/cache/kinoheld-cinemas?q=${encodeURIComponent(q)}&limit=${limit}&offset=${offset}`,
    ),
};
