/**
 * FORMA Studio — Typed Same-Origin Local API Client (spec.md §5).
 * Never calls remote endpoints or raw engine ports.
 */

export interface EngineDescriptor {
  id: string;
  display_name?: string;
  tier?: string;
  provider: string;
  version: string;
  capabilities: string[];
  license_status: string;
  availability:
    | "not_started"
    | "starting"
    | "ready"
    | "busy"
    | "degraded"
    | "unavailable"
    | "incompatible"
    | "blocked_security"
    | "disconnected";
  reason_code: string | null;
  reason_message: string | null;
  alternatives: string[];
}

export interface EngineSettings {
  blender_bin: string;
  llama_server_bin: string;
  vlm_model_path: string;
  vlm_mmproj_path: string;
  llama_compute_mode: "auto" | "cpu_only";
  colmap_bin: string;
  mcp_port: number;
  uxp_pairing_active: boolean;
}

export interface CapabilitiesResponse {
  schema_version: number;
  offline_policy: string;
  host: { os: string; release: string; arch: string };
  engines: EngineDescriptor[];
}

export interface ProjectSummary {
  id: string;
  title: string;
  kind: "packaging" | "product" | "scan";
  active_model_revision_id: string | null;
  archived_at: string | null;
  created_at: string;
  updated_at: string;
}

export interface AssetRecord {
  id: string;
  project_id: string;
  kind: string;
  relpath: string;
  sha256: string;
  mime: string;
  bytes: number;
  width: number | null;
  height: number | null;
  created_at: string;
}

export interface RevisionRecord {
  id: string;
  project_id: string;
  parent_id: string | null;
  engine_id: string;
  spec_json: string;
  blend_asset_id: string;
  glb_asset_id: string;
  qc_json: string;
  created_at: string;
}

export interface JobRecord {
  id: string;
  project_id: string;
  type: string;
  state: string;
  progress?: { stage?: string; message?: string; completed_units?: number; total_units?: number };
  error?: { code: string; message: string; retryable: boolean } | null;
  artifacts?: Array<{ asset_id: string; role: string; status: string }>;
  created_at: string;
  updated_at: string;
}

export interface ProjectDetail extends ProjectSummary {
  assets: AssetRecord[];
  revisions: RevisionRecord[];
  photo_views: Array<{ id: string; asset_id: string; role: string; mask_asset_id: string | null; qc_json: string }>;
  scenes: Array<{ id: string; model_revision_id: string; spec_json: string; created_at: string }>;
  renders: Array<{ id: string; scene_id: string; camera_id: string; beauty_asset_id: string | null; created_at: string }>;
  mockups: Array<{
    id: string;
    psd_asset_id: string | null;
    preview_asset_id: string | null;
    recipe_asset_id: string | null;
    fidelity_actual: string;
    created_at: string;
  }>;
  jobs: JobRecord[];
}

let csrfToken = "";

export async function ensureSession(): Promise<void> {
  const res = await fetch("/api/v1/auth/session", {
    method: "POST",
    credentials: "same-origin",
  });
  if (!res.ok) throw new Error(`Session bootstrap failed (${res.status})`);
  const data = (await res.json()) as { csrf_token: string };
  csrfToken = data.csrf_token;
}

async function apiFetch<T>(path: string, init: RequestInit = {}): Promise<T> {
  const headers = new Headers(init.headers);
  if (init.method && init.method !== "GET") {
    if (!csrfToken) await ensureSession();
    headers.set("x-forma-csrf", csrfToken);
  }
  const res = await fetch(path, { ...init, headers, credentials: "same-origin" });
  const text = await res.text();
  let body: Record<string, unknown> = {};
  if (text) {
    try {
      body = JSON.parse(text) as Record<string, unknown>;
    } catch {
      body = { message: text.slice(0, 200) };
    }
  }
  if (!res.ok) {
    const detail = (body.detail as Record<string, unknown> | undefined) || body;
    const msg = String(detail?.message || `HTTP ${res.status}`);
    const code = detail?.code ? `[${String(detail.code)}] ` : "";
    throw new Error(`${code}${msg}`);
  }
  return body as T;
}

export const api = {
  getCapabilities: () => apiFetch<CapabilitiesResponse>("/api/v1/capabilities"),
  getEngineSettings: () => apiFetch<EngineSettings>("/api/v1/settings/engines"),
  updateEngineSettings: (patch: Partial<EngineSettings>) =>
    apiFetch<{ saved: boolean; settings: EngineSettings; capabilities: CapabilitiesResponse }>(
      "/api/v1/settings/engines",
      {
        method: "PUT",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(patch),
      }
    ),
  pairUxpBridge: () =>
    apiFetch<{ pairing_token: string; scope: string[]; note: string }>("/api/v1/bridge/pair", { method: "POST" }),
  revokeUxpBridge: () => apiFetch<{ revoked: boolean }>("/api/v1/bridge/pair", { method: "DELETE" }),
  listProjects: () => apiFetch<{ items: ProjectSummary[] }>("/api/v1/projects"),
  createProject: (title: string, kind: "packaging" | "product" | "scan" = "packaging") =>
    apiFetch<ProjectSummary>("/api/v1/projects", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ title, kind }),
    }),
  getProject: (id: string) => apiFetch<ProjectDetail>(`/api/v1/projects/${id}`),
  uploadAsset: async (projectId: string, file: File, kind: "photo" | "artwork") => {
    if (!csrfToken) await ensureSession();
    const form = new FormData();
    form.append("kind", kind);
    form.append("file", file);
    const res = await fetch(`/api/v1/projects/${projectId}/assets`, {
      method: "POST",
      headers: { "x-forma-csrf": csrfToken },
      body: form,
      credentials: "same-origin",
    });
    const body = await res.json();
    if (!res.ok) throw new Error(body.detail?.message || `Upload failed (${res.status})`);
    return body as AssetRecord;
  },
  startAnalysis: (projectId: string, photoAssetIds: string[]) =>
    apiFetch<{ job_id: string }>(`/api/v1/projects/${projectId}/analysis`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ photo_asset_ids: photoAssetIds, idempotency_key: crypto.randomUUID() }),
    }),
  startReconstruction: (projectId: string, payload: Record<string, unknown>) =>
    apiFetch<{ job_id: string }>(`/api/v1/projects/${projectId}/reconstructions`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ ...payload, idempotency_key: crypto.randomUUID() }),
    }),
  createScene: (projectId: string, payload: Record<string, unknown>) =>
    apiFetch<{ id: string }>(`/api/v1/projects/${projectId}/scenes`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ ...payload, idempotency_key: crypto.randomUUID() }),
    }),
  startRender: (sceneId: string, payload: Record<string, unknown>) =>
    apiFetch<{ job_id: string }>(`/api/v1/scenes/${sceneId}/renders`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ ...payload, idempotency_key: crypto.randomUUID() }),
    }),
  startMockup: (projectId: string, payload: Record<string, unknown>) =>
    apiFetch<{ job_id: string }>(`/api/v1/projects/${projectId}/mockups`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ ...payload, idempotency_key: crypto.randomUUID() }),
    }),
  getJob: (jobId: string) => apiFetch<JobRecord>(`/api/v1/jobs/${jobId}`),
  cancelJob: (jobId: string) => apiFetch<{ job_id: string; state: string }>(`/api/v1/jobs/${jobId}/cancel`, { method: "POST" }),
  openReferencesInBlender: (projectId: string) =>
    apiFetch<{ opened: boolean; blender_version: string; reference_count: number; scene_relpath: string; note: string }>(
      `/api/v1/projects/${projectId}/open-references-in-blender`,
      { method: "POST" }
    ),
  openInBlender: (revisionId: string) =>
    apiFetch<{ opened: boolean; blender_version: string; working_copy_relpath: string; note: string }>(
      `/api/v1/revisions/${revisionId}/open-in-blender`,
      { method: "POST" }
    ),
  revealInFinder: (revisionId: string) =>
    apiFetch<{ revealed: boolean; relpath: string }>(`/api/v1/revisions/${revisionId}/reveal-in-finder`, {
      method: "POST",
    }),
  sendAssistantMessage: (projectId: string, text: string) =>
    apiFetch<{ message: string; runtime_availability: string; plan_id: string | null }>(
      `/api/v1/projects/${projectId}/assistant/messages`,
      {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ text, asset_ids: [] }),
      }
    ),
};
