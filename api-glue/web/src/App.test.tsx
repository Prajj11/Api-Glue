import { afterEach, describe, expect, it, vi } from 'vitest';
import { screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { errorResponse, installFetchMock, jsonResponse, renderApp } from './test-utils';
import { sampleCapabilities, samplePreview, samplePlanResponse } from './fixtures';
import type { ActivateResponse, IntegrationsResponse, PreviewResponse, PlanResponse } from './types';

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

const emptyIntegrations: IntegrationsResponse = { items: [], workspace: 'fixture', mode: 'fixture' };

describe('session handling', () => {
  it('requires the operator token in live mode and unlocks after a valid token', async () => {
    const user = userEvent.setup();
    const fetchMock = installFetchMock([
      { path: '/health', respond: () => jsonResponse({ ...healthFixture, mode: 'live', workspace: 'live-test' }) },
      {
        path: '/api/capabilities',
        respond: ({ headers }) => {
          if (headers.get('Authorization') === 'Bearer good-token') {
            return jsonResponse({ ...sampleCapabilities, mode: 'live', workspace: 'live-test' });
          }
          return errorResponse(401, { code: 'unauthorized', message: 'Operator token required.' });
        },
      },
      { path: '/api/integrations', respond: () => jsonResponse({ items: [], workspace: 'live-test', mode: 'live' }) },
    ]);

    renderApp();

    expect(await screen.findByText(/Live mode requires the OPERATOR_TOKEN/)).toBeInTheDocument();
    expect(screen.getByLabelText('Operator token')).toBeInTheDocument();

    await user.type(screen.getByLabelText('Operator token'), 'wrong-token');
    await user.click(screen.getByRole('button', { name: 'Unlock console' }));
    expect(await screen.findByText('Operator token was rejected.')).toBeInTheDocument();

    await user.clear(screen.getByLabelText('Operator token'));
    await user.type(screen.getByLabelText('Operator token'), 'good-token');
    await user.click(screen.getByRole('button', { name: 'Unlock console' }));

    expect(await screen.findByRole('heading', { name: 'Describe the integration' })).toBeInTheDocument();
    expect(screen.getAllByText(/Live mode/).length).toBeGreaterThan(0);
    expect(screen.getAllByText(/Workspace: live-test/).length).toBeGreaterThan(0);

    const capabilityCall = fetchMock.mock.calls.find(([url]) => url === '/api/capabilities');
    expect(capabilityCall).toBeTruthy();
    expect(fetchMock.mock.calls.some(([url]) => url === '/api/session/local')).toBe(false);
  });

  it('auto-bootstraps a fixture session over loopback and sends the bearer token', async () => {
    const fetchMock = installFetchMock([
      { path: '/health', respond: () => jsonResponse(healthFixture) },
      { method: 'POST', path: '/api/session/local', respond: () => jsonResponse(localSession) },
      {
        path: '/api/integrations',
        respond: ({ headers }) => {
          if (headers.get('Authorization') !== 'Bearer local-ephemeral-token') {
            return errorResponse(401, { code: 'unauthorized', message: 'Authentication required.' });
          }
          return jsonResponse(emptyIntegrations);
        },
      },
    ]);

    renderApp();

    expect(await screen.findByRole('heading', { name: 'Describe the integration' })).toBeInTheDocument();
    expect(screen.getAllByText('Fixture mode').length).toBeGreaterThan(0);
    expect(screen.getAllByText(/Workspace: fixture/).length).toBeGreaterThan(0);
    const integrationsCall = fetchMock.mock.calls.find(([url]) => url === '/api/integrations');
    expect(integrationsCall?.[1]?.headers).toMatchObject({
      Authorization: 'Bearer local-ephemeral-token',
    });
  });

  it('shows a token gate when explicit operator auth disables local bootstrap', async () => {
    installFetchMock([
      { path: '/health', respond: () => jsonResponse(healthFixture) },
      {
        method: 'POST',
        path: '/api/session/local',
        respond: () => errorResponse(403, { code: 'local_bootstrap_disabled', message: 'Disabled.' }),
      },
    ]);

    renderApp();
    expect(
      await screen.findByText(/An explicit OPERATOR_TOKEN is configured on the server/),
    ).toBeInTheDocument();
  });
});

describe('Builder flow', () => {
  it('generates a plan, previews with zero writes, gates export, and activates only after review', async () => {
    const user = userEvent.setup();
    const activateBodies: unknown[] = [];
    const previewRequests: { body: unknown }[] = [];
    const planBodies: unknown[] = [];
    let planApproved = false;
    const currentPlan = (): PlanResponse => ({
      ...samplePlanResponse,
      approved: planApproved,
      approved_at: planApproved ? '2026-12-31T10:20:00Z' : null,
      previewed: true,
      previewed_at: '2026-12-31T10:05:00Z',
      preview: samplePreview,
    });

    installFetchMock([
      { path: '/health', respond: () => jsonResponse(healthFixture) },
      { method: 'POST', path: '/api/session/local', respond: () => jsonResponse(localSession) },
      { path: '/api/integrations', respond: () => jsonResponse(emptyIntegrations) },
      {
        method: 'POST',
        path: '/api/plans',
        respond: ({ body }) => {
          planBodies.push(body);
          return jsonResponse(currentPlan());
        },
      },
      {
        method: 'POST',
        path: '/api/plans/plan-1/preview',
        respond: ({ body }) => {
          previewRequests.push({ body });
          return jsonResponse(samplePreview);
        },
      },
      {
        method: 'POST',
        path: '/api/plans/plan-1/activate',
        respond: ({ body }) => {
          activateBodies.push(body);
          planApproved = true;
          const response: ActivateResponse = {
            plan_id: 'plan-1',
            integration_id: 'integration-1',
            plan_hash: 'hash-abc-123',
            workspace: 'fixture',
            active: true,
            already_active: false,
            approved_at: '2026-12-31T10:20:00Z',
          };
          return jsonResponse(response);
        },
      },
    ]);

    renderApp();
    await screen.findByRole('heading', { name: 'Describe the integration' });

    await user.click(screen.getByRole('button', { name: 'Use example prompt' }));
    const promptValue = (screen.getByLabelText('Integration prompt') as HTMLTextAreaElement).value;
    expect(promptValue).toContain('permanent data loss');

    // Toggle criteria before generating; the request carries the selected criteria.
    await user.click(screen.getByLabelText(/Complete outage/));
    await user.click(screen.getByRole('button', { name: 'Generate plan' }));

    expect(await screen.findByText('hash-abc-123')).toBeInTheDocument();
    expect(planBodies[0]).toMatchObject({
      prompt: promptValue,
      criteria: ['permanent_data_loss'],
    });
    expect(screen.getByText('Draft version')).toBeInTheDocument();
    expect(screen.getByText(/GitHub \/ issue opened/)).toBeInTheDocument();
    expect(screen.getAllByText('acme-billing').length).toBeGreaterThan(0);

    // Without a dry test, activation and export remain locked.
    expect(screen.getByRole('button', { name: 'Review activation' })).toBeDisabled();
    expect(screen.getByRole('button', { name: 'Download Python project' })).toBeDisabled();

    await user.click(screen.getByRole('button', { name: 'Run dry test' }));

    expect(await screen.findByText('every invoice line disappears permanently')).toBeInTheDocument();
    expect(screen.getByText('0 provider writes')).toBeInTheDocument();
    expect(previewRequests).toHaveLength(1);
    expect(previewRequests[0].body).toMatchObject({
      title: 'Saving removes every line permanently',
    });
    expect(screen.getAllByText('Transport: fixture').length).toBeGreaterThan(0);
    expect(screen.getByText(/placeholder filled only after the Linear issue is read back and verified/)).toBeInTheDocument();

    expect(screen.getByRole('button', { name: 'Download Python project' })).toBeEnabled();
    expect(screen.getByRole('button', { name: 'Review activation' })).toBeEnabled();

    // Opening the activation dialog and cancelling preserves the draft and does not activate.
    await user.click(screen.getByRole('button', { name: 'Review activation' }));
    const dialog = await screen.findByRole('dialog', { name: 'Review activation' });
    expect(within(dialog).getByText(/Fixture mode/)).toBeInTheDocument();
    expect(within(dialog).getByText(/Watch signed GitHub/)).toBeInTheDocument();
    await user.click(within(dialog).getByRole('button', { name: 'Cancel' }));
    await waitFor(() => expect(screen.queryByRole('dialog')).not.toBeInTheDocument());
    expect(activateBodies).toHaveLength(0);
    expect(screen.getByText('hash-abc-123')).toBeInTheDocument();

    // Approve and activate.
    await user.click(screen.getByRole('button', { name: 'Review activation' }));
    const secondDialog = await screen.findByRole('dialog', { name: 'Review activation' });
    await user.click(within(secondDialog).getByRole('button', { name: 'Approve and activate' }));

    await waitFor(() => expect(activateBodies).toHaveLength(1));
    expect(activateBodies[0]).toMatchObject({
      plan_hash: 'hash-abc-123',
      workspace: 'fixture',
      actor: 'operator',
    });
    expect(await screen.findByText(/Activated version 1 in workspace fixture/)).toBeInTheDocument();
    expect(screen.getByText('Approved')).toBeInTheDocument();
  });

  it('invalidates preview and export when the prompt is edited after a dry test', async () => {
    const user = userEvent.setup();
    installFetchMock([
      { path: '/health', respond: () => jsonResponse(healthFixture) },
      { method: 'POST', path: '/api/session/local', respond: () => jsonResponse(localSession) },
      { path: '/api/integrations', respond: () => jsonResponse(emptyIntegrations) },
      { method: 'POST', path: '/api/plans', respond: () => jsonResponse(samplePlanResponse) },
      {
        method: 'POST',
        path: '/api/plans/plan-1/preview',
        respond: () => {
          const preview: PreviewResponse = samplePreview;
          return jsonResponse(preview);
        },
      },
    ]);

    renderApp();
    await screen.findByRole('heading', { name: 'Describe the integration' });
    await user.click(screen.getByRole('button', { name: 'Use example prompt' }));
    await user.click(screen.getByRole('button', { name: 'Generate plan' }));
    await user.click(await screen.findByRole('button', { name: 'Run dry test' }));
    expect(await screen.findByText('0 provider writes')).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Download Python project' })).toBeEnabled();

    const prompt = screen.getByLabelText('Integration prompt');
    await user.type(prompt, ' Also notify on weekends.');

    expect(screen.getByText(/Draft changed/)).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Download Python project' })).toBeDisabled();
    expect(screen.getByRole('button', { name: 'Review activation' })).toBeDisabled();
    expect(screen.queryByText('every invoice line disappears permanently')).not.toBeInTheDocument();
  });

  it('downloads the export ZIP only after a valid preview', async () => {
    const user = userEvent.setup();
    const exportRequests: RequestInit[] = [];
    const createObjectURL = vi.fn(() => 'blob:export');
    const revokeObjectURL = vi.fn();
    vi.stubGlobal('URL', {
      ...URL,
      createObjectURL,
      revokeObjectURL,
    });
    const clickSpy = vi.spyOn(HTMLAnchorElement.prototype, 'click').mockImplementation(() => {});

    installFetchMock([
      { path: '/health', respond: () => jsonResponse(healthFixture) },
      { method: 'POST', path: '/api/session/local', respond: () => jsonResponse(localSession) },
      { path: '/api/integrations', respond: () => jsonResponse(emptyIntegrations) },
      { method: 'POST', path: '/api/plans', respond: () => jsonResponse(samplePlanResponse) },
      { method: 'POST', path: '/api/plans/plan-1/preview', respond: () => jsonResponse(samplePreview) },
      {
        path: '/api/plans/plan-1/export',
        respond: ({ headers }) => {
          exportRequests.push({ headers: Object.fromEntries(headers.entries()) });
          return new Response(new Blob(['zip-bytes'], { type: 'application/zip' }), {
            status: 200,
            headers: {
              'Content-Type': 'application/zip',
              'Content-Disposition': 'attachment; filename="api-glue-plan-1.zip"',
            },
          });
        },
      },
    ]);

    renderApp();
    await screen.findByRole('heading', { name: 'Describe the integration' });
    await user.click(screen.getByRole('button', { name: 'Use example prompt' }));
    await user.click(screen.getByRole('button', { name: 'Generate plan' }));
    await user.click(await screen.findByRole('button', { name: 'Run dry test' }));
    await screen.findByText('0 provider writes');

    await user.click(screen.getByRole('button', { name: 'Download Python project' }));
    expect(await screen.findAllByText(/Export downloaded: api-glue-plan-1\.zip/)).not.toHaveLength(0);
    expect(exportRequests).toHaveLength(1);
    expect(exportRequests[0].headers).toMatchObject({
      authorization: 'Bearer local-ephemeral-token',
    });
    expect(createObjectURL).toHaveBeenCalledTimes(1);
    expect(clickSpy).toHaveBeenCalledTimes(1);
    expect(revokeObjectURL).toHaveBeenCalledWith('blob:export');
    clickSpy.mockRestore();
  });
});
