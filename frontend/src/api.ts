export interface User {
  id: string;
  username: string;
  is_admin: boolean;
}

export interface Providers {
  password: boolean;
  oidc: { name: string } | null;
}

export interface Profile {
  username: string;
  has_password: boolean;
  password_login: boolean;
  identities: { id: string; provider: string; created_at: string }[];
  can_connect: boolean;
}

export type OidcPurpose = "login" | "register" | "connect";

export type Role = "manager" | "viewer";

export interface FilmSet {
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

export type ActionType = "cinema_program" | "activity" | "track_list" | "track_dynamic_list";
export type CompareWith = "watchlist" | "watched";
export type ActivityType = "diary" | "review" | "watchlist" | "like" | "rating";
export type ListSort =
  | "film_name"
  | "release_latest"
  | "release_earliest"
  | "rating_high"
  | "rating_low"
  | "duration_longest"
  | "duration_shortest"
  | "popularity"
  | "popularity_week"
  | "popularity_month"
  | "popularity_year";

export interface LetterboxdList {
  id: string; // Letterboxd id
  name: string;
  owner_username: string;
  owner_display_name: string;
  film_count: number;
}

/** Settings that do not belong to the action's type are null. */
export interface Action {
  id: string;
  type: ActionType;
  enabled: boolean;
  compare_with: CompareWith[] | null; // cinema_program
  min_rating: number | null; // cinema_program: stars a watched film needs; null: any
  cinema: Cinema | null; // cinema_program
  activity_types: ActivityType[] | null; // activity
  list: LetterboxdList | null; // track_list
  track_next_unwatched: boolean | null; // track_list, track_dynamic_list
  show_rank: boolean | null; // track_list, track_dynamic_list
  sort: ListSort | null; // track_dynamic_list
  limit: number | null; // track_dynamic_list
  letterboxd_users: LetterboxdUser[] | null; // null: all users of the set
  last_attempt_at: string | null; // the latest run; null: none yet
  last_ok: boolean | null;
  last_error: string | null;
}

/** What a new action needs: the cinema or list for the types that have one. */
export interface ActionCreate {
  type: ActionType;
  cinema_id?: string;
  list_id?: string;
}

export interface ActionChanges {
  enabled?: boolean;
  letterboxd_user_ids?: string[] | null; // null: all users of the set
  compare_with?: CompareWith[];
  min_rating?: number | null; // null: no minimum
  activity_types?: ActivityType[];
  track_next_unwatched?: boolean;
  show_rank?: boolean;
  sort?: ListSort;
  limit?: number;
}

export interface CinemaSearch {
  q?: string;
  place?: { latitude: number; longitude: number };
  radiusKm?: number;
}

export type TaskStatus = "pending" | "running" | "done" | "failed";

export interface AdminUser {
  id: string;
  username: string;
  is_admin: boolean;
  is_active: boolean;
  created_at: string;
}

export interface InviteCreated {
  url: string;
  expires_at: string;
  is_admin: boolean;
}

export interface AdminTask {
  id: string;
  queue: string;
  type: string;
  status: TaskStatus;
  attempts: number;
  max_attempts: number;
  created_at: string;
  run_at: string;
  started_at: string | null;
  finished_at: string | null;
  error: string | null;
}

export interface WorkerStatus {
  alive: boolean;
  started_at: string;
  last_seen: string;
  current_task: string | null;
}

export interface TaskSummary {
  counts: Record<TaskStatus, number>;
  queues: string[];
  worker: WorkerStatus | null; // null: never started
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
  set_count: number;
}

export interface CachedLetterboxdList extends LetterboxdList {
  fetched_at: string;
  stale: boolean;
  set_count: number;
}

export interface CachedCinema extends Omit<Cinema, "distance_km"> {
  fetched_at: string;
  stale: boolean;
  set_count: number;
}

export interface CachedEntry {
  key: string;
  summary: string;
  fetched_at: string;
  stale: boolean;
  set_count: number | null; // null: not applicable
}

/** The data of a `next_unwatched` message (docs/spec/channels.md#message-types). */
export interface NextUnwatched {
  user: LetterboxdUser;
  source: {
    kind: "list" | "dynamic_list";
    url: string;
    name?: string; // lists
    sort?: ListSort; // dynamic lists
    limit?: number; // dynamic lists
  };
  film?: ActivityMessage["film"]; // as in activity messages; older messages lack directors
  rank?: number;
}

/** The data of a `cinema_match` message (docs/spec/channels.md#message-types). */
export interface CinemaMatch {
  when: string;
  user: LetterboxdUser;
  film: ActivityMessage["film"];
  source?: "watchlist" | "watched"; // older messages lack it: watchlist
  rating?: number; // watched: the user's stars, if rated
  cinemas: {
    name: string;
    city: string;
    url: string; // the film's page at Kinoheld
    next_show: string; // with the cinema's UTC offset
    dates: string[]; // days with showtimes (cinema's local dates), ascending
    show_count?: number; // upcoming showtimes in this cinema; older messages lack it
    new: boolean;
  }[];
}

/** The data of an `activity` message (docs/spec/channels.md#message-types). */
export interface ActivityMessage {
  kind: "diary" | "review" | "watchlist" | "like" | "rating";
  when: string;
  user: LetterboxdUser;
  pronoun?: { subject?: string; possessive?: string }; // as chosen on Letterboxd
  film: {
    id: string;
    name: string;
    year?: number;
    poster_url?: string;
    url: string;
    directors: string[];
    rating?: number; // average
    watches?: number;
    likes?: number;
    reviews?: number;
    histogram?: number[]; // per half star
  };
  rating?: number; // the user's stars
  liked: boolean;
  rewatch: boolean;
  tags: string[];
  review?: { text: string; html?: string; spoilers: boolean }; // html: with safe formatting; older messages lack it
  ranks: { source: NextUnwatched["source"]; rank: number }[];
}

export interface Channel {
  id: string;
  type: "telegram";
  title: string; // Telegram: the group's title or the person's name
  chat_type: string | null; // Telegram: private, group or supergroup
  last_attempt_at: string | null; // the latest attempt to send something; null: none yet
  last_ok: boolean | null;
  last_error: string | null;
  enabled: boolean;
  language: "en" | "de" | null; // the language of its messages; null: the channel has no choice
  letterboxd_users: LetterboxdUser[] | null; // null: all users of the set
}

export interface ChannelChanges {
  enabled?: boolean;
  language?: "en" | "de";
  letterboxd_user_ids?: string[] | null; // null: all users of the set
}

export interface Channels {
  telegram_configured: boolean; // false: no bot token, Telegram channels cannot be added
  items: Channel[];
}

export interface TelegramPairing {
  id: string;
  chat: "private" | "group";
  bot_username: string; // without "@"
  url: string; // opens Telegram
  command: string; // what to send manually
  expires_at: string;
}

export interface PairingStatus {
  status: "waiting" | "done" | "expired";
  error: string | null; // why the chat could not be connected yet
  channel: Channel | null;
  expires_at: string;
}

export interface FeedMessage {
  id: string;
  type: string;
  version: number;
  payload: unknown;
  test: boolean; // from a test run of an action
  created_at: string;
}

export interface Feed {
  items: FeedMessage[];
  next_cursor: string | null;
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

  providers: () => request<Providers>("GET", "/api/auth/providers"),
  profile: () => request<Profile>("GET", "/api/auth/profile"),
  changePassword: (current_password: string | null, new_password: string) =>
    request<void>("PUT", "/api/auth/password", { current_password, new_password }),
  removeIdentity: (id: string) => request<void>("DELETE", `/api/auth/identities/${id}`),
  /** Begins an OIDC round trip and sends the browser to the provider. */
  oidcStart: async (purpose: OidcPurpose, opts: { inviteToken?: string; next?: string } = {}) => {
    const { url } = await request<{ url: string }>("POST", "/api/auth/oidc/start", {
      purpose,
      invite_token: opts.inviteToken ?? null,
      next: opts.next ?? null,
    });
    window.location.assign(url);
  },

  sets: () => request<FilmSet[]>("GET", "/api/sets"),
  createSet: (name: string) => request<FilmSet>("POST", "/api/sets", { name }),
  set: (id: string) => request<FilmSet>("GET", `/api/sets/${id}`),
  renameSet: (id: string, name: string) =>
    request<FilmSet>("PATCH", `/api/sets/${id}`, { name }),
  deleteTestMessages: (id: string) => request<void>("DELETE", `/api/sets/${id}/messages/test`),
  deleteSet: (id: string) => request<void>("DELETE", `/api/sets/${id}`),
  members: (id: string) => request<Member[]>("GET", `/api/sets/${id}/members`),
  addMember: (id: string, username: string, role: Role) =>
    request<Member>("POST", `/api/sets/${id}/members`, { username, role }),
  setMemberRole: (id: string, userId: string, role: Role) =>
    request<void>("PATCH", `/api/sets/${id}/members/${userId}`, { role }),
  removeMember: (id: string, userId: string) =>
    request<void>("DELETE", `/api/sets/${id}/members/${userId}`),

  letterboxdUsers: (id: string) =>
    request<LetterboxdUser[]>("GET", `/api/sets/${id}/letterboxd-users`),
  searchLetterboxdUsers: (id: string, q: string) =>
    request<LetterboxdUser[]>(
      "GET",
      `/api/sets/${id}/letterboxd-users/search?q=${encodeURIComponent(q)}`,
    ),
  resolveLetterboxdUser: (id: string, url: string) =>
    request<LetterboxdUser>("POST", `/api/sets/${id}/letterboxd-users/resolve`, { url }),
  addLetterboxdUser: (id: string, letterboxdId: string) =>
    request<LetterboxdUser>("POST", `/api/sets/${id}/letterboxd-users`, {
      letterboxd_id: letterboxdId,
    }),
  removeLetterboxdUser: (id: string, letterboxdId: string) =>
    request<void>("DELETE", `/api/sets/${id}/letterboxd-users/${letterboxdId}`),

  actions: (id: string) => request<Action[]>("GET", `/api/sets/${id}/actions`),
  createAction: (id: string, body: ActionCreate) =>
    request<Action>("POST", `/api/sets/${id}/actions`, body),
  updateAction: (
    id: string,
    actionId: string,
    changes: ActionChanges,
  ) => request<Action>("PATCH", `/api/sets/${id}/actions/${actionId}`, changes),
  testAction: (id: string, actionId: string) =>
    request<void>("POST", `/api/sets/${id}/actions/${actionId}/test`),
  deleteAction: (id: string, actionId: string) =>
    request<void>("DELETE", `/api/sets/${id}/actions/${actionId}`),
  searchCinemas: (id: string, s: CinemaSearch) => {
    const params = new URLSearchParams();
    if (s.q) params.set("q", s.q);
    if (s.place) {
      params.set("latitude", String(s.place.latitude));
      params.set("longitude", String(s.place.longitude));
      params.set("radius_km", String(s.radiusKm ?? 15));
    }
    return request<Cinema[]>("GET", `/api/sets/${id}/cinemas/search?${params}`);
  },
  searchPlaces: (id: string, q: string) =>
    request<Place[]>("GET", `/api/sets/${id}/cinemas/places?q=${encodeURIComponent(q)}`),

  searchLetterboxdLists: (id: string, q: string) =>
    request<LetterboxdList[]>(
      "GET",
      `/api/sets/${id}/letterboxd-lists/search?q=${encodeURIComponent(q)}`,
    ),
  resolveLetterboxdList: (id: string, url: string) =>
    request<LetterboxdList>("POST", `/api/sets/${id}/letterboxd-lists/resolve`, { url }),

  adminCacheKinds: () => request<CacheKind[]>("GET", "/api/admin/cache"),
  adminCachedLetterboxdUsers: (q: string, limit: number, offset: number) =>
    request<{ total: number; items: CachedLetterboxdUser[] }>(
      "GET",
      `/api/admin/cache/letterboxd-users?q=${encodeURIComponent(q)}&limit=${limit}&offset=${offset}`,
    ),
  adminCachedLetterboxdLists: (q: string, limit: number, offset: number) =>
    request<{ total: number; items: CachedLetterboxdList[] }>(
      "GET",
      `/api/admin/cache/letterboxd-lists?q=${encodeURIComponent(q)}&limit=${limit}&offset=${offset}`,
    ),
  adminCachedCinemas: (q: string, limit: number, offset: number) =>
    request<{ total: number; items: CachedCinema[] }>(
      "GET",
      `/api/admin/cache/kinoheld-cinemas?q=${encodeURIComponent(q)}&limit=${limit}&offset=${offset}`,
    ),
  adminCachedEntries: (kind: string, q: string, limit: number, offset: number) =>
    request<{ total: number; items: CachedEntry[] }>(
      "GET",
      `/api/admin/cache/${kind}?q=${encodeURIComponent(q)}&limit=${limit}&offset=${offset}`,
    ),
  channels: (id: string) => request<Channels>("GET", `/api/sets/${id}/channels`),
  createTelegramPairing: (id: string, chat: "private" | "group") =>
    request<TelegramPairing>("POST", `/api/sets/${id}/channels/telegram/pairings`, { chat }),
  telegramPairing: (id: string, pairingId: string) =>
    request<PairingStatus>("GET", `/api/sets/${id}/channels/telegram/pairings/${pairingId}`),
  testChannel: (id: string, channelId: string) =>
    request<void>("POST", `/api/sets/${id}/channels/${channelId}/test`),
  updateChannel: (id: string, channelId: string, changes: ChannelChanges) =>
    request<Channel>("PATCH", `/api/sets/${id}/channels/${channelId}`, changes),
  deleteChannel: (id: string, channelId: string) =>
    request<void>("DELETE", `/api/sets/${id}/channels/${channelId}`),
  feed: (setId: string, limit: number, before?: string | null) =>
    request<Feed>(
      "GET",
      `/api/sets/${setId}/messages?limit=${limit}${before ? `&before=${encodeURIComponent(before)}` : ""}`,
    ),
  adminUsers: () => request<AdminUser[]>("GET", "/api/admin/users"),
  adminCreateInvite: (b: { note: string | null; hours: number | null; is_admin: boolean }) =>
    request<InviteCreated>("POST", "/api/admin/invites", b),
  adminTaskSummary: () => request<TaskSummary>("GET", "/api/admin/tasks/summary"),
  adminTasks: (f: { status: string; queue: string; type: string }, limit: number, offset: number) => {
    const params = new URLSearchParams({ type: f.type, limit: String(limit), offset: String(offset) });
    if (f.status) params.set("status", f.status);
    if (f.queue) params.set("queue", f.queue);
    return request<{ total: number; items: AdminTask[] }>("GET", `/api/admin/tasks?${params}`);
  },
};
