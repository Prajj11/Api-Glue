import { afterEach, describe, expect, it, vi } from 'vitest';
import { screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { errorResponse, installFetchMock, jsonResponse, renderApp } from './test-utils';
import { makeRunDetail, sampleRunSummary } from './fixtures';
import type { CapabilitiesResponse, RepairProposal, RunDetail } from './types';

afterEach(() => {
  vi.unstubAllGlobals();
});

const healthFixture = { status: 'ok', service: 'api-glue', mode: 'fixture', workspace: 'fixture' };
const localSession = {
  token: 'local-ephemeral-token',
  mode: 'fixture',
  workspace: 'fixture',
  expires: '2026-12-31T18:00:00Z',
};

const baseRoutes = [
  { path: '/health', respond: () => jsonResponse(healthFixture) },
  { method: 'POST', path: '/api/session/local', respond: () => jsonResponse(localSession) },
];

const verifiedLinearStep = {
  id: 'step-linear',
  key: 'create_task',
  operation: 'linear_create',
  state: 'verified',
  attempts: 1,
  destination_alias: 'engineering',
  effect_key: 'linear:ENG-101',
  transport: 'fixture',
  intent: { title: '[GitHub #101] Saving removes every line permanently' },
  receipt: {
    operation: 'linear.create_issue',
    transport: 'fixture',
    provider_id: 'ENG-101',
    provider_url: 'https://linear.app/acme/issue/ENG-101',
    raw_response: { id: 'ENG-101' },
    verified_at: '2026-12-31T10:01:00Z',
  },
  last_error_code: null,
  last_error_detail: null,
  next_attempt_at: null,
  updated_at: '2026-12-31T10:01:00Z',
};

const discordFailedStep = {
  id: 'step-discord',
  key: 'notify_discord',
  operation: 'discord_send',
  state: 'failed',
  attempts: 1,
  destination_alias: 'bugs',
  effect_key: 'discord:msg-fixture-1',
  transport: 'fixture',
  intent: { content: 'A very long message' },
  receipt: null,
  last_error_code: 'discord_message_rejected',
  last_error_detail: 'Discord rejected the message (fixture).',
  next_attempt_at: null,
  updated_at: '2026-12-31T10:02:00Z',
};

const pendingRepair: RepairProposal = {
  id: 'repair-1',
  step_id: 'step-discord',
  run_id: 'run-1',
  repair_type: 'discord_message_shorten',
  explanation: 'Shortened the optional title to fit the channel formatting constraints.',
  before: { content: 'A very long message' },
  after: { content: 'A shorter message' },
  proposed_patch: { content: 'A shorter message' },
  diff: ['- A very long message', '+ A shorter message'],
  before_hash: 'before-hash',
  after_hash: 'after-hash',
  patch_hash: 'patch-hash-1',
  outcome: 'proposed',
  approved_by: null,
  generated_by: 'fixture',
  model_generated: false,
  writes_performed: 0,
  created_at: '2026-12-31T10:03:00Z',
};

describe('RunDetailPage recovery actions', () => {
  it('disables Resume Discord only when no verified earlier Linear receipt exists', async () => {
    const run = makeRunDetail({
      ...sampleRunSummary,
      state: 'repair_required',
      partial_completed: true,
      verified_steps: 0,
      total_steps: 2,
      steps: [
        {
          ...verifiedLinearStep,
          state: 'failed',
          receipt: null,
          last_error_code: 'not_run',
        },
        discordFailedStep,
      ],
      pending_repair: pendingRepair,
      repairs: [pendingRepair],
      facts: { repository_alias: 'acme-billing', url: 'https://github.com/acme/billing/issues/101' },
    });

    installFetchMock([
      ...baseRoutes,
      { path: '/api/runs/run-1', respond: () => jsonResponse(run) },
    ]);

    renderApp('/runs/run-1');

    expect(await screen.findByRole('heading', { name: 'Review message fix' })).toBeInTheDocument();
    expect(screen.getByText(/no verified Linear task record ID is available/)).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Resume Discord only' })).toBeDisabled();
    expect(screen.getByText(/Partial completion: 0 of 2 steps are verified/)).toBeInTheDocument();
    expect(screen.getByText('A shorter message')).toBeInTheDocument();
    expect(screen.getAllByText(/A shorter message/).length).toBeGreaterThanOrEqual(1);
  });

  it('resumes only Discord with the approved patch hash and preserves the verified task receipt', async () => {
    const user = userEvent.setup();
    const resumeBodies: unknown[] = [];
    const run = makeRunDetail({
      ...sampleRunSummary,
      state: 'repair_required',
      partial_completed: true,
      verified_steps: 1,
      total_steps: 2,
      steps: [verifiedLinearStep, discordFailedStep],
      pending_repair: pendingRepair,
      repairs: [pendingRepair],
    });

    installFetchMock([
      ...baseRoutes,
      { path: '/api/runs/run-1', respond: () => jsonResponse(run) },
      {
        method: 'POST',
        path: '/api/runs/run-1/resume',
        respond: ({ body }) => {
          resumeBodies.push(body);
          return jsonResponse({ message: 'Run resumed for the failed Discord step only.', state: 'queued', version: 2 });
        },
      },
    ]);

    renderApp('/runs/run-1');

    expect(await screen.findByRole('heading', { name: 'Review message fix' })).toBeInTheDocument();
    const actions = screen.getByRole('complementary', { name: 'Run actions' });
    expect(within(actions).getByRole('link', { name: /ENG-101/ })).toHaveAttribute(
      'href',
      'https://linear.app/acme/issue/ENG-101',
    );
    expect(screen.getByText(/Linear create\s+\(already verified\) will not run again/)).toBeInTheDocument();
    const resumeButton = screen.getByRole('button', { name: 'Resume Discord only' });
    expect(resumeButton).toBeEnabled();

    await user.click(resumeButton);
    await waitFor(() => expect(resumeBodies).toHaveLength(1));
    expect(resumeBodies[0]).toMatchObject({
      actor: 'operator',
      version: 1,
      patch_hash: 'patch-hash-1',
    });
    expect(
      (await screen.findAllByText(/Run resumed for the failed Discord step only/)).length,
    ).toBeGreaterThan(0);
  });

  it('reconciles an ambiguous Discord send using a candidate ID without repeating the POST', async () => {
    const user = userEvent.setup();
    const reconcileBodies: unknown[] = [];
    const run: RunDetail = makeRunDetail({
      ...sampleRunSummary,
      state: 'reconcile',
      verified_steps: 1,
      total_steps: 2,
      facts: { repository_alias: 'acme-billing', url: 'https://github.com/acme/billing/issues/101' },
      steps: [
        verifiedLinearStep,
        {
          ...discordFailedStep,
          state: 'unknown',
          last_error_code: 'discord_reply_lost',
          last_error_detail: 'No reply received after dispatch; outcome unknown.',
        },
      ],
      reconcile_candidates: [
        {
          id: 'msg-fixture-1',
          provider: 'discord',
          marker: 'api-glue/github/1/issue/101/opened',
          url: 'https://discord.com/channels/1/2/3',
          created_at: '2026-12-31T10:02:00Z',
        },
      ],
    });

    installFetchMock([
      ...baseRoutes,
      { path: '/api/runs/run-1', respond: () => jsonResponse(run) },
      {
        method: 'POST',
        path: '/api/runs/run-1/reconcile',
        respond: ({ body }) => {
          reconcileBodies.push(body);
          return jsonResponse({ message: 'Candidate verified and linked without a provider write.', state: 'completed' });
        },
      },
    ]);

    renderApp('/runs/run-1');

    expect(await screen.findByRole('heading', { name: 'Reconcile unknown outcome' })).toBeInTheDocument();
    expect(screen.getByText(/never repeats the provider write/)).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Verify and link' })).toBeDisabled();

    await user.click(screen.getByRole('button', { name: 'Use msg-fixture-1' }));
    expect(screen.getByLabelText('Candidate message or issue ID')).toHaveValue('msg-fixture-1');
    await user.click(screen.getByRole('button', { name: 'Verify and link' }));

    await waitFor(() => expect(reconcileBodies).toHaveLength(1));
    expect(reconcileBodies[0]).toMatchObject({
      candidate_id: 'msg-fixture-1',
      actor: 'operator',
      version: 1,
    });
    expect(await screen.findAllByText(/Candidate verified and linked/)).not.toHaveLength(0);
  });

  it('shows completed verified receipts and an Open task link to the Linear issue', async () => {
    const run: RunDetail = makeRunDetail({
      steps: [
        verifiedLinearStep,
        {
          ...discordFailedStep,
          state: 'verified',
          attempts: 1,
          receipt: {
            operation: 'discord.send_message',
            transport: 'fixture',
            provider_id: 'msg-fixture-1',
            provider_url: null,
            raw_response: { id: 'msg-fixture-1' },
            verified_at: '2026-12-31T10:01:30Z',
          },
          last_error_code: null,
          last_error_detail: null,
        },
      ],
    });

    installFetchMock([
      ...baseRoutes,
      { path: '/api/runs/run-1', respond: () => jsonResponse(run) },
    ]);

    renderApp('/runs/run-1');

    expect(await screen.findByRole('heading', { name: 'Completed' })).toBeInTheDocument();
    expect(screen.getByText('Task and notification verified.')).toBeInTheDocument();
    const openTask = screen.getByRole('link', { name: /Open task/ });
    expect(openTask).toHaveAttribute('href', 'https://linear.app/acme/issue/ENG-101');
    expect(openTask).toHaveAttribute('target', '_blank');
    expect(screen.getAllByText('msg-fixture-1').length).toBeGreaterThan(0);
  });

  it('shows auth_blocked recheck and resume controls and reports connection results', async () => {
    const user = userEvent.setup();
    const resumeBodies: unknown[] = [];
    const capabilities: CapabilitiesResponse = {
      mode: 'fixture',
      workspace: 'fixture',
      model: { provider: 'fixture', available: false, fixture_planner: true, live_model_note: 'Fixture planner.' },
      transport_policy: {
        github_trigger: 'internal',
        github_read: 'direct',
        linear: 'direct',
        discord: 'produck',
        note: 'Linear is direct.',
      },
      supported_capabilities: {
        trigger: 'github.issues.opened',
        criteria: ['permanent_data_loss', 'complete_outage'],
        operations: ['linear_create', 'discord_send'],
        repair_types: ['discord_message_shorten'],
        ambiguity_policy: 'review',
      },
      latest_probes: [],
      checked: false,
      produck_configured: false,
    };
    const run = makeRunDetail({
      state: 'auth_blocked',
      partial_completed: true,
      verified_steps: 1,
      total_steps: 2,
      error_code: 'auth_denied',
      steps: [
        verifiedLinearStep,
        { ...discordFailedStep, state: 'blocked', last_error_code: 'auth_denied' },
      ],
    });

    installFetchMock([
      ...baseRoutes,
      { path: '/api/runs/run-1', respond: () => jsonResponse(run) },
      {
        method: 'POST',
        path: '/api/connections/check',
        respond: () =>
          jsonResponse({
            mode: 'fixture',
            workspace: 'fixture',
            checked_at: '2026-12-31T10:10:00Z',
            transport_policy: capabilities.transport_policy,
            produck_mcp: { configured: false },
            providers: [
              {
                provider: 'discord',
                operation: 'discord.send_message',
                label: 'Discord post notification',
                transport: 'fixture',
                status: 'fixture_only',
                allowed_account_alias: 'bugs',
                required_permission: 'channel:write',
                last_probe_at: '2026-12-31T10:10:00Z',
                duration_ms: 2,
                response_class: 'ok',
                capability_id: 'cap-discord',
                sanitized_receipt: {},
                detail: 'Fixture transport.',
                next_action: null,
              },
            ],
          }),
      },
      {
        method: 'POST',
        path: '/api/runs/run-1/resume',
        respond: ({ body }) => {
          resumeBodies.push(body);
          return jsonResponse({ message: 'Blocked steps reset and requeued.', state: 'queued', version: 2 });
        },
      },
    ]);

    renderApp('/runs/run-1');

    expect(await screen.findByRole('heading', { name: 'Auth blocked' })).toBeInTheDocument();
    await user.click(screen.getByRole('button', { name: 'Recheck connection' }));
    expect(await screen.findByText('Discord post notification')).toBeInTheDocument();
    expect(
      (await screen.findAllByText(/Connection check complete: 1 capabilities recorded/)).length,
    ).toBeGreaterThan(0);
    await user.click(screen.getByRole('button', { name: 'Resume after reconnect' }));
    await waitFor(() => expect(resumeBodies).toHaveLength(1));
    expect(resumeBodies[0]).toMatchObject({ actor: 'operator', version: 1 });
  });

  it('handles a missing run with an error note and retry', async () => {
    installFetchMock([
      ...baseRoutes,
      {
        path: '/api/runs/missing',
        respond: () => errorResponse(404, { code: 'run_not_found', message: 'Run was not found.' }),
      },
    ]);

    renderApp('/runs/missing');

    expect(await screen.findByText(/run_not_found/)).toBeInTheDocument();
    expect(screen.getByText('Run was not found.')).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Retry' })).toBeInTheDocument();
  });
});
