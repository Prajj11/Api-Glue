export type AppMode = 'fixture' | 'live';

export interface HealthResponse {
  status: string;
  service: string;
  mode: AppMode;
  workspace: string;
}

export interface LocalSessionResponse {
  token: string;
  mode: AppMode;
  workspace: string;
  expires: string;
}

export interface StepConfig {
  key: string;
  operation: 'linear_create' | 'discord_send';
  team_alias?: string | null;
  channel_alias?: string | null;
  title_template?: string | null;
  depends_on?: string | null;
  include?: string[];
}

export interface WorkflowPlan {
  schema_version: number;
  source: {
    provider: string;
    repo_alias: string;
    event: string;
    action: string;
  };
  criteria: string[];
  ambiguous: string;
  steps: StepConfig[];
}

export interface PreviewProjectedStep {
  step_key: string;
  operation: string;
  destination_alias: string;
  transport: string;
  projected_effect: string;
  allowed_fields: string[];
  title_template?: string;
  depends_on?: string | null;
}

export interface PreviewCore {
  decision: 'qualify' | 'skip' | 'review' | string;
  criterion: string | null;
  evidence: string | null;
  explanation: string;
  projected_steps: PreviewProjectedStep[];
  warnings: string[];
  synthetic_issue: {
    title: string;
    body: string;
    repository_alias: string;
    issue_number: number;
  };
  writes_performed: number;
  model_mode: string;
  evaluated_at: string;
}

export interface PreviewResponse extends PreviewCore {
  plan_id: string;
  plan_hash: string;
  workspace: string;
  mode: string;
}

export interface PlanResponse {
  id: string;
  plan_id: string;
  integration_id: string;
  version: number;
  prompt: string;
  plan: WorkflowPlan;
  plan_hash: string;
  previewed: boolean;
  previewed_at: string | null;
  preview: PreviewCore | null;
  approved: boolean;
  approved_at: string | null;
  approval_scope: {
    workspace: string;
    mode: string;
    plan_hash: string;
    actor: string;
    approved_at: string;
  } | null;
  workspace: string;
  mode: string;
  created_at: string;
}

export interface IntegrationItem extends PlanResponse {
  integration_name?: string | null;
  enabled: boolean;
  active_version_id: string | null;
  selected_version: boolean;
  active: boolean;
  paused: boolean;
}

export interface IntegrationsResponse {
  items: IntegrationItem[];
  workspace: string;
  mode: string;
}

export interface ActivateResponse {
  plan_id: string;
  integration_id: string;
  plan_hash: string;
  workspace: string;
  active: boolean;
  already_active: boolean;
  approved_at: string;
}

export interface CapabilityRow {
  id?: number;
  provider: string;
  operation: string;
  label?: string;
  transport: string;
  status: string;
  allowed_account_alias: string | null;
  required_permission: string | null;
  last_probe_at?: string;
  duration_ms: number | null;
  response_class: string | null;
  capability_id: string | null;
  sanitized_receipt?: Record<string, unknown>;
  detail: string;
  next_action: string | null;
}

export interface CapabilitiesResponse {
  mode: AppMode;
  workspace: string;
  model: {
    provider: string;
    available: boolean;
    fixture_planner: boolean;
    live_model_note: string;
  };
  transport_policy: {
    github_trigger: string;
    github_read: string;
    linear: string;
    discord: string;
    note: string;
  };
  supported_capabilities: {
    trigger: string;
    criteria: string[];
    operations: string[];
    repair_types: string[];
    ambiguity_policy: string;
  };
  latest_probes: CapabilityRow[];
  checked: boolean;
  produck_configured: boolean;
}

export interface ConnectionsCheckResponse {
  mode: AppMode;
  workspace: string;
  checked_at: string;
  transport_policy: Record<string, string>;
  providers: CapabilityRow[];
  produck_mcp: Record<string, unknown>;
}

export interface DecisionSummary {
  decision: string | null;
  criterion: string | null;
  evidence: string | null;
  explanation: string | null;
}

export interface RunSummary {
  id: string;
  state: string;
  mode: string;
  workspace: string;
  integration_id: string;
  integration_name: string | null;
  version_id: string;
  plan_hash: string | null;
  issue_number: number | null;
  issue_title: string | null;
  issue_url: string | null;
  decision: DecisionSummary | null;
  review_resolution: string | null;
  verified_steps: number;
  total_steps: number;
  partial_completed: boolean;
  fault: string | null;
  synthetic_fault: boolean;
  error_code: string | null;
  error_detail: string | null;
  created_at: string;
  updated_at: string;
  version: number;
  transport: string;
}

export interface RunListResponse {
  items: RunSummary[];
  total: number;
  limit: number;
  offset: number;
  workspace: string;
}

export interface StepReceipt {
  operation: string | null;
  transport: string | null;
  provider_id: string | null;
  provider_url: string | null;
  raw_response: Record<string, unknown>;
  verified_at: string | null;
}

export interface RunStep {
  id: string;
  key: string;
  operation: string;
  state: string;
  attempts: number;
  destination_alias: string | null;
  effect_key: string | null;
  transport: string;
  intent: Record<string, unknown> | null;
  receipt: StepReceipt | null;
  last_error_code: string | null;
  last_error_detail: string | null;
  next_attempt_at: string | null;
  updated_at: string;
}

export interface RepairProposal {
  id: string;
  step_id: string;
  run_id: string;
  repair_type: string;
  explanation: string;
  before: { content: string };
  after: { content: string };
  proposed_patch: { content: string };
  diff: string[];
  before_hash: string;
  after_hash: string;
  patch_hash: string;
  outcome: string;
  approved_by: string | null;
  generated_by: string;
  model_generated: boolean;
  writes_performed: number;
  created_at: string;
}

export interface AuditEntry {
  id: number;
  step_id: string | null;
  event_type: string;
  transport: string;
  safe_metadata: Record<string, unknown>;
  created_at: string;
}

export interface ReconcileCandidate {
  id: string;
  provider: string;
  marker: string;
  url: string | null;
  created_at: string;
}

export interface RunDetail extends RunSummary {
  facts: Record<string, unknown>;
  plan: WorkflowPlan;
  prompt: string | null;
  steps: RunStep[];
  audit: AuditEntry[];
  repairs: RepairProposal[];
  pending_repair: RepairProposal | null;
  reconcile_candidates: ReconcileCandidate[];
  lease_until: string | null;
  next_attempt_at: string | null;
}

export interface DemoDeliveryResponse {
  http_status: number;
  delivery_id: string;
  scenario: string;
  fault: string | null;
  status?: string;
  run_id?: string;
  event_id?: string;
  duplicate?: boolean;
  message?: string;
}

export interface ProduckLiveProbeResponse {
  mode?: AppMode;
  workspace?: string;
  checked_at?: string;
  configured: boolean;
  reachable: boolean;
  tools: string[];
  server_info: { name?: string; version?: string };
  discovery: {
    available: boolean;
    result?: {
      total?: number;
      providers?: { id: string; route_count: number; route_auth_counts?: Record<string, number> }[];
    };
    latency_ms?: number;
  };
  execution: {
    available: boolean;
    status: string;
    detail?: string;
    latency_ms?: number;
  };
  live_route_demo?: {
    ok: boolean;
    route_id?: string;
    status?: number;
    model_count?: number;
    sample_model?: string | null;
    latency_ms?: number | null;
    error?: string;
  };
  latency_ms?: number;
  error?: string;
}

export interface ProduckSearchProvider {
  id: string;
  name: string;
  category: string | null;
  route_count: number | null;
  auth_mode: string | null;
}

export interface ProduckSearchCandidate {
  routeId: string;
  providerId: string;
  method: string;
  path: string;
  summary: string;
  auth_policy: string | null;
  auth_status: string | null;
  required_params: string[];
}

export interface ProduckSearchResponse {
  configured: boolean;
  ok: boolean;
  transport?: string;
  checked_at?: string;
  mode: string;
  query: string;
  provider: string | null;
  latency_ms?: number | null;
  providers: ProduckSearchProvider[];
  candidates: ProduckSearchCandidate[];
  error?: string;
}

export interface ProduckExecuteResponse {
  configured: boolean;
  ok: boolean;
  transport?: string;
  checked_at?: string;
  route_id?: string;
  status?: number | null;
  latency_ms?: number | null;
  body_preview?: string;
  error?: string | null;
  errors?: unknown;
}

export interface ProduckChainStep {
  step: string;
  provider: string;
  route_id: string;
  status: number | null;
  latency_ms: number | null;
  summary: string;
  data: Record<string, unknown>;
}

export interface ProduckChainResponse {
  configured: boolean;
  ok: boolean;
  transport?: string;
  checked_at?: string;
  city: string;
  pair: string;
  steps: ProduckChainStep[];
  latency_ms?: number | null;
  error?: string;
}

export interface ActionMessageResponse {
  message?: string;
  state?: string;
  version?: number;
  enabled?: boolean;
  requeued_runs?: number;
}

export interface AgentDiscoveredRoute {
  provider_id: string;
  route_id: string;
  method: string;
  path: string;
  summary: string;
  auth_policy: string | null;
}

export interface AgentTestResult {
  route_id: string;
  provider_id: string;
  ok: boolean;
  status: number | null;
  latency_ms: number | null;
  error: string | null;
  body_preview: string;
}

export interface AgentGenerateResponse {
  ok: boolean;
  configured: boolean;
  transport: string;
  checked_at: string;
  prompt: string;
  queries: string[];
  discovered_routes: AgentDiscoveredRoute[];
  test_results: AgentTestResult[];
  python_code: string;
  nodejs_code: string;
  note?: string | null;
  error?: string | null;
}
