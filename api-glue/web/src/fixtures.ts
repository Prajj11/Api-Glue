import type {
  CapabilitiesResponse,
  CapabilityRow,
  IntegrationItem,
  PlanResponse,
  PreviewResponse,
  RunDetail,
  RunSummary,
  WorkflowPlan,
} from './types';

export const samplePlan: WorkflowPlan = {
  schema_version: 1,
  source: { provider: 'github', repo_alias: 'acme-billing', event: 'issues', action: 'opened' },
  criteria: ['permanent_data_loss', 'complete_outage'],
  ambiguous: 'review',
  steps: [
    {
      key: 'create_task',
      operation: 'linear_create',
      team_alias: 'engineering',
      title_template: '[GitHub #{number}] {title}',
    },
    {
      key: 'notify_discord',
      operation: 'discord_send',
      channel_alias: 'bugs',
      depends_on: 'create_task',
      include: ['title', 'task_url', 'marker'],
    },
  ],
};

export const samplePrompt =
  'When a newly opened GitHub issue reports permanent data loss or a complete outage, create a Linear issue for the Engineering team and post its link in #bugs on Discord.';

export const samplePlanResponse: PlanResponse = {
  id: 'plan-1',
  plan_id: 'plan-1',
  integration_id: 'integration-1',
  version: 1,
  prompt: samplePrompt,
  plan: samplePlan,
  plan_hash: 'hash-abc-123',
  previewed: false,
  previewed_at: null,
  preview: null,
  approved: false,
  approved_at: null,
  approval_scope: null,
  workspace: 'fixture',
  mode: 'fixture',
  created_at: '2026-12-31T10:00:00Z',
};

export const samplePreview: PreviewResponse = {
  plan_id: 'plan-1',
  plan_hash: 'hash-abc-123',
  workspace: 'fixture',
  mode: 'fixture',
  decision: 'qualify',
  criterion: 'permanent_data_loss',
  evidence: 'every invoice line disappears permanently',
  explanation: 'The synthetic issue explicitly reports permanent loss of saved records.',
  projected_steps: [
    {
      step_key: 'create_task',
      operation: 'linear_create',
      destination_alias: 'engineering',
      transport: 'fixture',
      projected_effect: 'Create one Linear issue in team engineering.',
      allowed_fields: ['title', 'description', 'team'],
    },
    {
      step_key: 'notify_discord',
      operation: 'discord_send',
      destination_alias: 'bugs',
      transport: 'fixture',
      projected_effect: 'Post one message to #bugs with the verified task link.',
      allowed_fields: ['title', 'task_url', 'marker'],
    },
  ],
  warnings: [],
  synthetic_issue: {
    title: 'Saving removes every line permanently',
    body: 'After saving, every invoice line disappears permanently for all staff.',
    repository_alias: 'acme-billing',
    issue_number: 101,
  },
  writes_performed: 0,
  model_mode: 'fixture',
  evaluated_at: '2026-12-31T10:05:00Z',
};

export const sampleIntegrationItem: IntegrationItem = {
  ...samplePlanResponse,
  previewed: true,
  previewed_at: '2026-12-31T10:05:00Z',
  preview: samplePreview,
  approved: true,
  approved_at: '2026-12-31T10:10:00Z',
  integration_name: 'GitHub to Linear to Discord',
  enabled: true,
  active_version_id: 'plan-1',
  selected_version: true,
  active: true,
  paused: false,
};

export function makeCapabilityRow(overrides: Partial<CapabilityRow>): CapabilityRow {
  return {
    provider: 'github',
    operation: 'github.read_issue',
    transport: 'fixture',
    status: 'fixture_only',
    allowed_account_alias: 'acme-billing',
    required_permission: 'issues:read',
    last_probe_at: '2026-12-31T10:00:00Z',
    duration_ms: 4,
    response_class: 'ok',
    capability_id: 'cap-1',
    sanitized_receipt: {},
    detail: 'Fixture adapter returned a synthetic issue.',
    next_action: null,
    ...overrides,
  };
}

export const sampleCapabilities: CapabilitiesResponse = {
  mode: 'fixture',
  workspace: 'fixture',
  model: {
    provider: 'fixture',
    available: false,
    fixture_planner: true,
    live_model_note: 'Fixture mode is network-free; the deterministic fixture planner is always used.',
  },
  transport_policy: {
    github_trigger: 'internal',
    github_read: 'direct',
    linear: 'direct',
    discord: 'produck',
    note: 'Linear always uses direct GraphQL because Produck discovery exposes no Linear routes.',
  },
  supported_capabilities: {
    trigger: 'github.issues.opened',
    criteria: ['permanent_data_loss', 'complete_outage'],
    operations: ['linear_create', 'discord_send'],
    repair_types: ['discord_message_shorten'],
    ambiguity_policy: 'review',
  },
  latest_probes: [
    makeCapabilityRow({ provider: 'linear', operation: 'linear.read_issue', status: 'fixture_only' }),
    makeCapabilityRow({
      provider: 'discord',
      operation: 'discord.send_message',
      status: 'fixture_only',
      allowed_account_alias: 'bugs',
      required_permission: 'channel:write',
    }),
  ],
  checked: true,
  produck_configured: false,
};

export const sampleRunSummary: RunSummary = {
  id: 'run-1',
  state: 'completed',
  mode: 'fixture',
  workspace: 'fixture',
  integration_id: 'integration-1',
  integration_name: 'GitHub to Linear to Discord',
  version_id: 'plan-1',
  plan_hash: 'hash-abc-123',
  issue_number: 101,
  issue_title: 'Saving removes every line permanently',
  issue_url: 'https://github.com/acme/billing/issues/101',
  decision: {
    decision: 'qualify',
    criterion: 'permanent_data_loss',
    evidence: 'every invoice line disappears permanently',
    explanation: 'Explicit permanent data loss.',
  },
  review_resolution: null,
  verified_steps: 2,
  total_steps: 2,
  partial_completed: false,
  fault: null,
  synthetic_fault: false,
  error_code: null,
  error_detail: null,
  created_at: '2026-12-31T10:00:00Z',
  updated_at: '2026-12-31T10:01:00Z',
  version: 1,
  transport: 'fixture',
};

export function makeRunDetail(overrides: Partial<RunDetail>): RunDetail {
  return {
    ...sampleRunSummary,
    facts: {
      repository_alias: 'acme-billing',
      url: 'https://github.com/acme/billing/issues/101',
    },
    plan: samplePlan,
    prompt: samplePrompt,
    steps: [],
    audit: [],
    repairs: [],
    pending_repair: null,
    reconcile_candidates: [],
    lease_until: null,
    next_attempt_at: null,
    ...overrides,
  };
}
