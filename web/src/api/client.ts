export interface AuthUser {
  id: string;
  username: string;
  display_name: string;
  role: "admin" | "editor" | "viewer" | string;
  tenant_id: string;
}

export interface AuthStatus {
  auth_required: boolean;
  authenticated: boolean;
  multi_user_enabled?: boolean;
  user?: AuthUser | null;
}

export interface TaskItem {
  id: string;
  title: string;
  host: string;
  workdir: string;
  priority: number;
  status: "queued" | "running" | "succeeded" | "failed" | "canceled";
  final_output?: string | null;
  error?: string | null;
  created_at?: number;
  started_at?: number;
  finished_at?: number;
  attempts?: number;
  config_text?: string;
}

export interface ShotSpec {
  index: number;
  kind: "clip" | "image" | "comfy";
  asset: string;
  exists: boolean;
  motion: string;
  duration?: number | null;
  cast: string[];
  dialogue: string;
  subtitle: string;
  prompt: string;
}

export interface StoryboardParseResult {
  title: string;
  engine: string;
  style: string;
  shots: ShotSpec[];
}

export interface StoryboardGenerateResult {
  title: string;
  model: string;
  config_file: string;
  yaml: string;
  flow_prompts: string;
  parsed: StoryboardParseResult;
}

export class UnauthorizedError extends Error {}

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const res = await fetch(path, { credentials: "same-origin", ...init });
  const data = await res.json().catch(() => ({}));
  if (res.status === 401) {
    throw new UnauthorizedError(data.error || "请先登录");
  }
  if (!res.ok) {
    throw new Error(data.error || `HTTP ${res.status}`);
  }
  return data as T;
}

export const api = {
  authStatus: () => request<AuthStatus>("/api/auth/status"),
  login: (password: string, username = "") =>
    request<{ ok: boolean; user?: AuthUser }>("/api/login", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ password, username }),
    }),
  logout: () =>
    request<{ ok: boolean }>("/api/logout", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: "{}",
    }),
  listTasks: () => request<{ tasks: TaskItem[] }>("/api/tasks"),
  getTask: (id: string) => request<TaskItem>(`/api/task?id=${encodeURIComponent(id)}`),
  submitTask: (payload: { config_text: string; host: string; priority: number }) =>
    request<{ task?: TaskItem; tasks?: TaskItem[]; failed?: Array<{ title?: string; error: string }> }>(
      "/api/tasks",
      {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(payload),
      }
    ),
  actionTask: (id: string, action: "cancel" | "retry" | "delete") =>
    request<{ ok?: boolean }>(`/api/${action}?id=${encodeURIComponent(id)}`, {
      method: action === "delete" ? "DELETE" : "POST",
    }),
  listConfigs: () => request<{ files: string[] }>("/api/configs"),
  getConfig: (file: string) =>
    request<{ file: string; title: string; content: string }>(
      `/api/configs?file=${encodeURIComponent(file)}`
    ),
  saveConfig: (config_text: string) =>
    request<{ file: string }>("/api/configs/save", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ config_text }),
    }),
  generateStoryboard: (payload: {
    title: string;
    story_text: string;
    aspect: string;
    shots: number;
    engine: string;
  }) =>
    request<StoryboardGenerateResult>("/api/storyboard/generate", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    }),
  parseStoryboard: (yaml: string) =>
    request<StoryboardParseResult>("/api/storyboard/parse", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ yaml }),
    }),
  uploadAsset: async (title: string, filename: string, file: File) => {
    const form = new FormData();
    form.append("file", file, filename);
    const res = await fetch(
      `/api/assets/upload?title=${encodeURIComponent(title)}&filename=${encodeURIComponent(filename)}`,
      { method: "POST", credentials: "same-origin", body: form }
    );
    const data = await res.json().catch(() => ({}));
    if (res.status === 401) throw new UnauthorizedError(data.error || "请先登录");
    if (!res.ok) throw new Error(data.error || `HTTP ${res.status}`);
    return data as { path: string; root_path: string; url: string; size: number };
  },
};
