export type TransportType = 'fixture' | 'native_http' | 'produck_mcp';

export interface ProviderStatus {
  provider: string;
  alias: string | null;
  mode: 'fixture' | 'live_test' | 'unavailable';
  transport: TransportType;
  ready: boolean;
  detail: string;
}

export interface ConnectionsResponse {
  providers: ProviderStatus[];
  produck_capability: {
    discovery_available: boolean;
    services_indexed: number;
    github_in_catalog: boolean;
    discord_in_catalog: boolean;
    linear_in_catalog: boolean;
    local_daemon_connected: boolean;
    note: string;
  };
}

export interface WorkflowPlan {
  id: string;
  version: number;
  name: string;
  prompt: string;
  trigger: string;
  severity_keywords: string[];
  ambiguous_keywords: string[];
  title_template: string;
  linear_team_alias: string;
  discord_channel_alias: string;
  ambiguity_policy: string;
  approved: boolean;
  enabled: boolean;
  created_at: string;
}

export interface RunStepRecord {
  id: string;
  run_id: string;
  step_index: number;
  step_name: 'create_linear_issue' | 'post_discord_message';
  status: 'pending' | 'succeeded' | 'failed' | 'ambiguous_timeout';
  transport: TransportType;
  idempotency_key: string;
  external_id: string | null;
  external_url: string | null;
  read_back_verified: boolean;
  error_message: string | null;
  receipt: Record<string, unknown>;
  updated_at: string;
}

export interface RunRecord {
  id: string;
  workflow_id: string;
  plan_version: number;
  delivery_id: string;
  issue_number: number;
  issue_title: string;
  issue_url: string;
  classification: string;
  classification_reason: string;
  status: string;
  next_consequence: string;
  steps: RunStepRecord[];
  created_at: string;
  updated_at: string;
}

async function req<T>(url: string, init?: RequestInit): Promise<T> {
  const res = await fetch(url, {
    headers: { 'Content-Type': 'application/json' },
    ...init,
  });
  const data = await res.json().catch(() => ({}));
  if (!res.ok) {
    const detail = data?.detail;
    const msg =
      typeof detail === 'string'
        ? detail
        : detail?.limitation
          ? `${detail.limitation} Supported: ${(detail.supported_capabilities || []).join(' | ')}`
          : `HTTP ${res.status}`;
    throw new Error(msg);
  }
  return data as T;
}

export interface DiscoveredRoute {
  route_id: string;
  provider: string;
  method: string;
  path: string;
  summary: string;
  auth_policy: string;
  auth_status: string;
  required_params: string[];
}

export interface DiscoverResponse {
  query: string;
  source: string;
  live: boolean;
  routes: DiscoveredRoute[];
  unsupported_notes: string[];
}

export interface EndpointTestResult {
  route_id: string;
  mode: string;
  status_code: number;
  ok: boolean;
  error: string | null;
  response: Record<string, unknown> | null;
  history_id?: string;
}

export interface CodegenFile {
  path: string;
  content: string;
}

export const api = {
  getConnections: () => req<ConnectionsResponse>('/api/connections'),
  listWorkflows: () => req<WorkflowPlan[]>('/api/workflows'),
  createPlan: (prompt: string) =>
    req<WorkflowPlan>('/api/workflows/plan', { method: 'POST', body: JSON.stringify({ prompt }) }),
  approveWorkflow: (id: string) =>
    req<WorkflowPlan>(`/api/workflows/${id}/approve`, { method: 'POST' }),
  listRuns: () => req<RunRecord[]>('/api/runs'),
  testDeliver: (scenario: string, workflowId?: string) =>
    req<{ status: string; delivery_id?: string; run?: RunRecord }>('/api/test/deliver', {
      method: 'POST',
      body: JSON.stringify({ scenario, workflow_id: workflowId }),
    }),
  approveReview: (runId: string) =>
    req<RunRecord>(`/api/runs/${runId}/approve-review`, { method: 'POST' }),
  dismissRun: (runId: string) =>
    req<RunRecord>(`/api/runs/${runId}/dismiss`, { method: 'POST' }),
  resumeRun: (runId: string) =>
    req<RunRecord>(`/api/runs/${runId}/resume`, { method: 'POST' }),
  reconcileRun: (runId: string, action: 'confirm' | 'retry') =>
    req<RunRecord>(`/api/runs/${runId}/reconcile`, {
      method: 'POST',
      body: JSON.stringify({ action }),
    }),
  restartWorker: () =>
    req<{ status: string; worker_generation: number }>('/api/worker/restart', { method: 'POST' }),
  discover: (query: string) =>
    req<DiscoverResponse>('/api/discover', { method: 'POST', body: JSON.stringify({ query }) }),
  testEndpoint: (route_id: string, params: Record<string, unknown>) =>
    req<EndpointTestResult>('/api/test/endpoint', {
      method: 'POST',
      body: JSON.stringify({ route_id, params }),
    }),
  testHistory: () => req<Array<Record<string, unknown>>>('/api/test/history'),
  runDemo: (demo: 'weather_fahrenheit' | 'product_price_currency', extra?: Record<string, string>) =>
    req<{ demo: string; steps: Array<{ step: string; route_id?: string; mode: string; output: unknown }> }>('/api/demos/run', {
      method: 'POST',
      body: JSON.stringify({ demo, ...(extra || {}) }),
    }),
  generateCode: (language: 'python' | 'nodejs', template: 'github_linear_discord' | 'weather_fahrenheit' | 'product_price_currency') =>
    req<{ language: string; template: string; files: CodegenFile[]; verified: boolean }>('/api/codegen', {
      method: 'POST',
      body: JSON.stringify({ language, template }),
    }),
};
