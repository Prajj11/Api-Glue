import { afterEach, describe, expect, it, vi } from 'vitest';
import { screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { installFetchMock, jsonResponse, renderApp } from './test-utils';
import type { AgentGenerateResponse } from './types';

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

describe('AgentPage', () => {
  it('searches, tests, and displays Python and Node.js integration code', async () => {
    const user = userEvent.setup();

    installFetchMock([
      { path: '/health', respond: () => jsonResponse(healthFixture) },
      { method: 'POST', path: '/api/session/local', respond: () => jsonResponse(localSession) },
      {
        method: 'POST',
        path: '/api/agent/generate',
        respond: () => {
          const payload: AgentGenerateResponse = {
            ok: true,
            configured: false,
            transport: 'fixture',
            checked_at: '2027-01-01T00:00:00Z',
            prompt: 'fetch weather + currency rates',
            queries: ['weather', 'currency'],
            discovered_routes: [
              {
                provider_id: 'open-meteo',
                route_id: 'open-meteo:get:/v1/forecast',
                method: 'GET',
                path: '/v1/forecast',
                summary: 'Fetch current weather and forecast by coordinates',
                auth_policy: 'public',
              },
              {
                provider_id: 'frankfurter',
                route_id: 'frankfurter:get:/rate/{base}/{quote}',
                method: 'GET',
                path: '/rate/{base}/{quote}',
                summary: 'Get latest foreign exchange rate between two currencies',
                auth_policy: 'public',
              },
            ],
            test_results: [
              {
                route_id: 'open-meteo:get:/v1/forecast',
                provider_id: 'open-meteo',
                ok: true,
                status: 200,
                latency_ms: 42,
                error: null,
                body_preview: '{"current_weather": {"temperature": 26.4}}',
              },
              {
                route_id: 'frankfurter:get:/rate/{base}/{quote}',
                provider_id: 'frankfurter',
                ok: true,
                status: 200,
                latency_ms: 61,
                error: null,
                body_preview: '{"rates": {"INR": 85.42}}',
              },
            ],
            python_code: 'def fetch_with_retry():\n    pass',
            nodejs_code: 'async function fetchWithRetry() {}',
            note: 'Running in offline fixture mode because PRODUCK_MCP_TOKEN is not set.',
          };
          return jsonResponse(payload);
        },
      },
    ]);

    renderApp('/agent');

    expect(await screen.findByRole('heading', { name: 'Integration Agent' })).toBeInTheDocument();

    await user.click(screen.getByRole('button', { name: /Search, Test & Generate Code/i }));

    expect(await screen.findByText('open-meteo')).toBeInTheDocument();
    expect(screen.getByText('frankfurter')).toBeInTheDocument();
    expect(screen.getByText(/def fetch_with_retry/)).toBeInTheDocument();

    await user.click(screen.getByRole('button', { name: 'Node.js (fetch)' }));
    expect(screen.getByText(/async function fetchWithRetry/)).toBeInTheDocument();
  });
});
