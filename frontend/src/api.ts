import type {
  AgentMode,
  Attachment,
  CommandApproval,
  DecisionType,
  DiffProposal,
  FileTreeEntry,
  Project,
  ReasoningEffort,
  Session,
  SessionDetail,
  Telemetry,
} from './types';

const API_BASE = (import.meta.env.VITE_API_BASE as string | undefined)?.replace(/\/$/, '') ?? '';

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const resp = await fetch(`${API_BASE}${path}`, init);
  if (!resp.ok) {
    let msg = `HTTP ${resp.status}`;
    try {
      const data = (await resp.json()) as { detail?: string };
      if (data.detail) msg = data.detail;
    } catch {
      // Ignore a non-JSON response body
    }
    throw new Error(msg);
  }
  return (await resp.json()) as T;
}

export function buildSessionWsUrl(sessionId: string): string {
  if (API_BASE) {
    const wsBase = API_BASE.replace(/^http/i, 'ws');
    return `${wsBase}/ws/sessions/${sessionId}`;
  }
  const proto = window.location.protocol === 'https:' ? 'wss:' : 'ws:';
  return `${proto}//${window.location.host}/ws/sessions/${sessionId}`;
}

export const api = {
  getTelemetry: () => request<Telemetry>('/api/telemetry'),

  browseDirectory: (path?: string) => {
    const qs = path ? `?path=${encodeURIComponent(path)}` : '';
    return request<{
      current_path: string;
      parent_path: string | null;
      drives: string[];
      quick_paths: Array<{ label: string; path: string }>;
      directories: Array<{ name: string; path: string }>;
    }>(`/api/system/browse${qs}`);
  },

  listProjects: () => request<Project[]>('/api/projects'),

  openProject: (rootPath: string, name?: string) =>
    request<Project>('/api/projects', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ root_path: rootPath, name }),
    }),

  getProjectTree: (projectId: string) =>
    request<{ project_id: string; entries: FileTreeEntry[] }>(
      `/api/projects/${projectId}/tree?max_depth=4`,
    ),

  readProjectFile: (projectId: string, path: string) =>
    request<{ path: string; content: string }>(
      `/api/projects/${projectId}/file?path=${encodeURIComponent(path)}`,
    ),

  listSessions: (projectId: string) => request<Session[]>(`/api/projects/${projectId}/sessions`),

  createSession: (
    projectId: string,
    payload: { title?: string; mode?: AgentMode; reasoning_effort?: ReasoningEffort },
  ) =>
    request<Session>(`/api/projects/${projectId}/sessions`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload),
    }),

  getSessionDetail: (sessionId: string) => request<SessionDetail>(`/api/sessions/${sessionId}`),

  cancelSession: (sessionId: string) =>
    request<{ ok: boolean; cancelled: boolean }>(`/api/sessions/${sessionId}/cancel`, {
      method: 'POST',
    }),

  decideDiff: (diffId: string, decision: DecisionType) =>
    request<{ ok: boolean; resolved_live: boolean; decision?: DecisionType; diff?: DiffProposal }>(
      `/api/diffs/${diffId}/decision`,
      {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ decision }),
      },
    ),

  revertDiff: (diffId: string) =>
    request<{ ok: boolean; diff: DiffProposal }>(`/api/diffs/${diffId}/revert`, {
      method: 'POST',
    }),

  decideCommand: (approvalId: string, decision: DecisionType) =>
    request<{
      ok: boolean;
      resolved_live: boolean;
      decision?: DecisionType;
      approval?: CommandApproval;
    }>(
      `/api/approvals/${approvalId}/decision`,
      {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ decision }),
      },
    ),

  uploadMedia: (
    projectId: string,
    file: File,
    options?: { keepOriginal?: boolean; fps?: number; maxFrames?: number },
  ) => {
    const form = new FormData();
    form.append('project_id', projectId);
    form.append('file', file);
    form.append('keep_original', String(Boolean(options?.keepOriginal)));
    form.append('fps', String(options?.fps ?? 1.0));
    form.append('max_frames', String(options?.maxFrames ?? 12));
    return request<Attachment>('/api/uploads/media', {
      method: 'POST',
      body: form,
    });
  },
};
