import { afterEach, describe, expect, it, vi } from 'vitest';
import { screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { installFetchMock, jsonResponse, renderApp } from './test-utils';
import { sampleRunSummary } from './fixtures';
import type { DemoDeliveryResponse, RunListResponse } from './types';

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

const runList: RunListResponse = {
  items: [
    sampleRunSummary,
    {
      ...sampleRunSummary,
      id: 'run-2',
      state: 'repair_required',
      partial_completed: true,
      verified_steps: 1,
      issue_number: 102,
      issue_title: 'Discord rejected the message preview',
      fault: 'discord_reject',
      synthetic_fault: true,
    },
  ],
  total: 2,
  limit: 50,
  offset: 0,
  workspace: 'fixture',
};

describe('RunsPage', () => {
  it('lists runs with state-specific narratives and filter requests', async () => {
    const user = userEvent.setup();
    const runRequests: string[] = [];

    installFetchMock([
      { path: '/health', respond: () => jsonResponse(healthFixture) },
      { method: 'POST', path: '/api/session/local', respond: () => jsonResponse(localSession) },
      {
        path: /^\/api\/runs(\?.*)?$/,
        respond: ({ url }) => {
          runRequests.push(url);
          return jsonResponse(runList);
        },
      },
    ]);

    renderApp('/runs');

    expect(await screen.findByRole('heading', { name: 'Runs and recovery' })).toBeInTheDocument();
    expect(await screen.findByText(/Saving removes every line permanently/)).toBeInTheDocument();
    expect(screen.getByText('Task and notification verified.')).toBeInTheDocument();
    expect(screen.getByText(/A verified Linear task is preserved\. Discord rejected the message\./)).toBeInTheDocument();
    expect(screen.getByText('Fixture fault: discord_reject')).toBeInTheDocument();
    expect(screen.getByText('Partial completion')).toBeInTheDocument();
    expect(screen.getByText('1/2 steps verified')).toBeInTheDocument();

    await user.selectOptions(screen.getByLabelText('Filter by state'), 'repair_required');
    await waitFor(() => expect(runRequests).toContain('/api/runs?state=repair_required'));
  });

  it('delivers a labeled repair fault scenario and shows duplicate delivery controls', async () => {
    const user = userEvent.setup();
    const deliveryBodies: unknown[] = [];

    installFetchMock([
      { path: '/health', respond: () => jsonResponse(healthFixture) },
      { method: 'POST', path: '/api/session/local', respond: () => jsonResponse(localSession) },
      { path: /^\/api\/runs(\?.*)?$/, respond: () => jsonResponse(runList) },
      {
        method: 'POST',
        path: '/api/demo/deliver',
        respond: ({ body }) => {
          deliveryBodies.push(body);
          const response: DemoDeliveryResponse = {
            http_status: 202,
            delivery_id: 'delivery-repair-1',
            scenario: 'repair',
            fault: 'discord_reject',
            status: 'accepted',
            run_id: 'run-3',
            message: 'Fixture event accepted for processing.',
          };
          return jsonResponse(response);
        },
      },
    ]);

    renderApp('/runs');
    expect(await screen.findByRole('heading', { name: 'Fixture demo events' })).toBeInTheDocument();
    expect(screen.getByText(/Test faults require/)).toBeInTheDocument();
    expect(screen.getByText(/ENABLE_TEST_FAULTS=true/).textContent).toBeTruthy();

    await user.selectOptions(
      screen.getByLabelText('Scenario'),
      'repair',
    );
    expect(screen.getByText(/Expected state: Partial failure/)).toBeInTheDocument();
    expect(screen.getByLabelText('Labeled test fault')).toHaveValue('discord_reject');

    await user.type(screen.getByLabelText('Delivery ID (optional)'), 'delivery-repair-1');
    await user.click(screen.getByRole('button', { name: 'Deliver fixture event' }));

    await waitFor(() => expect(deliveryBodies).toHaveLength(1));
    expect(deliveryBodies[0]).toMatchObject({
      scenario: 'repair',
      fault: 'discord_reject',
      delivery_id: 'delivery-repair-1',
    });
    expect(await screen.findByText(/HTTP 202/)).toBeInTheDocument();
    expect(screen.getByRole('link', { name: /Open run run-3/ })).toBeInTheDocument();
    expect(
      screen.getByRole('button', { name: 'Reuse delivery ID for duplicate test' }),
    ).toBeInTheDocument();
  });

  it('shows an empty state and links back to the Builder', async () => {
    installFetchMock([
      { path: '/health', respond: () => jsonResponse(healthFixture) },
      { method: 'POST', path: '/api/session/local', respond: () => jsonResponse(localSession) },
      {
        path: /^\/api\/runs(\?.*)?$/,
        respond: () => jsonResponse({ items: [], total: 0, limit: 50, offset: 0, workspace: 'fixture' }),
      },
    ]);

    renderApp('/runs');
    expect(await screen.findByText('No runs yet')).toBeInTheDocument();
    const main = screen.getByRole('main');
    expect(within(main).getByRole('link', { name: 'Builder' })).toBeInTheDocument();
  });
});
