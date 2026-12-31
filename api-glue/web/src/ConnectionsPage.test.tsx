import { afterEach, describe, expect, it, vi } from 'vitest';
import { screen, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { errorResponse, installFetchMock, jsonResponse, renderApp } from './test-utils';
import { makeCapabilityRow, sampleCapabilities } from './fixtures';
import type { ConnectionsCheckResponse } from './types';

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

describe('ConnectionsPage', () => {
  it('renders capability rows with transport, permission, verification wording, and setup drawer', async () => {
    const user = userEvent.setup();

    installFetchMock([
      { path: '/health', respond: () => jsonResponse(healthFixture) },
      { method: 'POST', path: '/api/session/local', respond: () => jsonResponse(localSession) },
      { path: '/api/capabilities', respond: () => jsonResponse(sampleCapabilities) },
      {
        method: 'POST',
        path: '/api/connections/check',
        respond: () => {
          const report: ConnectionsCheckResponse = {
            mode: 'fixture',
            workspace: 'fixture',
            checked_at: '2026-12-31T11:00:00Z',
            transport_policy: { github_trigger: 'internal', linear: 'direct', discord: 'produck' },
            produck_mcp: { configured: false, note: 'Not configured in fixture mode.' },
            providers: [
              makeCapabilityRow({
                provider: 'linear',
                operation: 'linear.read_issue',
                status: 'probe_passed',
                transport: 'direct',
                required_permission: 'read',
                allowed_account_alias: 'engineering',
                detail: 'Read-only issue query succeeded.',
                next_action: 'Write behavior has not been exercised in this workspace.',
              }),
              makeCapabilityRow({
                provider: 'discord',
                operation: 'discord.send_message',
                status: 'permission_missing',
                transport: 'produck',
                required_permission: 'channel:write',
                allowed_account_alias: 'bugs',
                detail: 'Produck denied channel access.',
                next_action: 'Reconnect Discord in Produck Connections with send permission.',
              }),
            ],
          };
          return jsonResponse(report);
        },
      },
    ]);

    renderApp('/connections');

    expect(await screen.findByRole('heading', { name: 'Connections and capabilities' })).toBeInTheDocument();
    expect(await screen.findByText('Linear read-back verification')).toBeInTheDocument();
    expect(screen.getAllByText('Fixture only — no live provider call was made.').length).toBeGreaterThan(0);
    expect(screen.getAllByText('Transport: fixture').length).toBeGreaterThan(0);
    expect(screen.getByText('channel:write')).toBeInTheDocument();
    expect(screen.getByText(/Fixture mode is network-free and never calls live providers/)).toBeInTheDocument();

    await user.click(screen.getByRole('button', { name: 'Check connections' }));

    expect(await screen.findByText('Read verified, write untested.')).toBeInTheDocument();
    expect(screen.getAllByText('Permission missing').length).toBeGreaterThan(0);
    expect(screen.getByText('Produck denied channel access.')).toBeInTheDocument();
    expect(
      screen.getByText('Reconnect Discord in Produck Connections with send permission.'),
    ).toBeInTheDocument();
    expect(screen.getByText(/Last safe check:/)).toBeInTheDocument();
    expect(screen.getAllByText('Transport: direct').length).toBeGreaterThan(0);
    expect(screen.getAllByText('Transport: produck').length).toBeGreaterThan(0);
    expect(screen.getByText('engineering')).toBeInTheDocument();

    await user.click(screen.getByRole('button', { name: 'Setup guide' }));
    const drawer = await screen.findByRole('dialog', { name: 'Connection setup guide' });
    expect(within(drawer).getByText('GITHUB_WEBHOOK_SECRET')).toBeInTheDocument();
    expect(within(drawer).getByText('LINEAR_TEAM_ID')).toBeInTheDocument();
    expect(within(drawer).getByText('DISCORD_WEBHOOK_URL')).toBeInTheDocument();
    expect(within(drawer).getByText('MODEL_API_KEY')).toBeInTheDocument();
    expect(within(drawer).getByText('PRODUCK_MCP_TOKEN')).toBeInTheDocument();
    expect(within(drawer).getByText(/Values stay in your local/)).toBeInTheDocument();

    await user.keyboard('{Escape}');
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument();
  });

  it('shows an empty capability state and surfaces check errors', async () => {
    const user = userEvent.setup();

    installFetchMock([
      { path: '/health', respond: () => jsonResponse(healthFixture) },
      { method: 'POST', path: '/api/session/local', respond: () => jsonResponse(localSession) },
      {
        path: '/api/capabilities',
        respond: () => jsonResponse({ ...sampleCapabilities, latest_probes: [], checked: false }),
      },
      {
        method: 'POST',
        path: '/api/connections/check',
        respond: () =>
          errorResponse(400, {
            code: 'fixture_check_failed',
            message: 'Fixture connection check failed.',
            suggested_action: 'Inspect the workspace and retry.',
          }),
      },
    ]);

    renderApp('/connections');

    expect(await screen.findByText('No capability checks recorded yet')).toBeInTheDocument();
    await user.click(screen.getByRole('button', { name: 'Check connections' }));

    expect(await screen.findByText(/fixture_check_failed/)).toBeInTheDocument();
    expect(screen.getByText('Fixture connection check failed.')).toBeInTheDocument();
    expect(screen.getByText(/Next step: Inspect the workspace and retry/)).toBeInTheDocument();
  });

  it('renders a 403 bootstrap-disabled gate error path without crashing', async () => {
    installFetchMock([
      { path: '/health', respond: () => jsonResponse(healthFixture) },
      {
        method: 'POST',
        path: '/api/session/local',
        respond: () => errorResponse(403, { code: 'loopback_required', message: 'Loopback required.' }),
      },
    ]);

    renderApp('/connections');
    expect(await screen.findByText(/Local fixture bootstrap requires a loopback connection/)).toBeInTheDocument();
  });

  it('runs the live Produck MCP probe and renders server and OpenRouter route details', async () => {
    const user = userEvent.setup();

    installFetchMock([
      { path: '/health', respond: () => jsonResponse(healthFixture) },
      { method: 'POST', path: '/api/session/local', respond: () => jsonResponse(localSession) },
      { path: '/api/capabilities', respond: () => jsonResponse(sampleCapabilities) },
      {
        method: 'POST',
        path: '/api/produck/live-probe',
        respond: () =>
          jsonResponse({
            mode: 'fixture',
            workspace: 'fixture',
            checked_at: '2026-12-31T10:00:00Z',
            configured: true,
            reachable: true,
            tools: ['search', 'execute'],
            server_info: { name: 'produck-api-router', version: '0.2.0' },
            discovery: { available: true, result: { total: 55, providers: [] }, latency_ms: 11 },
            execution: { available: true, status: 'tested', latency_ms: 19 },
            live_route_demo: {
              ok: true,
              route_id: 'openrouter:get:/audio/transcriptions/models',
              status: 200,
              model_count: 12,
              sample_model: 'inworld/inworld-stt-1.5',
              latency_ms: 148,
            },
            latency_ms: 210,
          }),
      },
    ]);

    renderApp('/connections');
    expect(await screen.findByRole('heading', { name: 'Connections and capabilities' })).toBeInTheDocument();
    await user.click(screen.getByRole('button', { name: 'Test live Produck MCP' }));

    expect(await screen.findByRole('heading', { name: 'Live Produck MCP probe' })).toBeInTheDocument();
    expect(screen.getByText(/produck-api-router/)).toBeInTheDocument();
    expect(screen.getByText('55')).toBeInTheDocument();
    expect(screen.getByText('tested')).toBeInTheDocument();
    expect(screen.getByText('openrouter:get:/audio/transcriptions/models')).toBeInTheDocument();
  });
});
