import { useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { Link } from 'react-router-dom';
import { RefreshCw } from 'lucide-react';
import { apiRequest } from '../api';
import { useAnnounce } from '../announce';
import {
  EmptyState,
  ErrorNote,
  RunStateBadge,
  criterionLabel,
  decisionLabel,
  formatTime,
  pendingActionLabel,
} from '../components';
import { runNarrative } from '../runCopy';
import { useSession } from '../session';
import type {
  DemoDeliveryResponse,
  RunListResponse,
  RunSummary,
} from '../types';

const STATE_FILTERS = [
  { value: '', label: 'All states' },
  { value: 'completed', label: 'Completed' },
  { value: 'review', label: 'Review' },
  { value: 'repair_required', label: 'Partial failure' },
  { value: 'reconcile', label: 'Unknown outcome' },
  { value: 'auth_blocked', label: 'Auth blocked' },
  { value: 'retry_wait', label: 'Safe retry due' },
  { value: 'skipped', label: 'Skipped' },
  { value: 'failed', label: 'Failed' },
];

const DEMO_SCENARIOS: { value: string; label: string; expected: string; fault: string }[] = [
  { value: 'critical', label: 'Critical data loss', expected: 'Completed', fault: '' },
  { value: 'outage', label: 'Complete outage', expected: 'Completed', fault: '' },
  { value: 'feature_request', label: 'Feature request', expected: 'Skipped', fault: '' },
  { value: 'ambiguous', label: 'Ambiguous report', expected: 'Review', fault: '' },
  { value: 'malicious', label: 'Prompt-injection report', expected: 'Review', fault: '' },
  {
    value: 'repair',
    label: 'Discord rejection after Linear success',
    expected: 'Partial failure — review message fix',
    fault: 'discord_reject',
  },
  {
    value: 'lost_reply',
    label: 'Lost reply after committed Discord POST',
    expected: 'Unknown outcome — reconcile',
    fault: 'discord_lost_reply',
  },
  {
    value: 'auth_blocked',
    label: 'Discord authentication denied',
    expected: 'Auth blocked',
    fault: 'discord_auth',
  },
  {
    value: 'rate_limited',
    label: 'Discord rate limited',
    expected: 'Safe retry due, then retries / fails',
    fault: 'discord_rate_limit',
  },
];

const FAULT_OPTIONS = [
  { value: '', label: 'No injected fault' },
  { value: 'discord_reject', label: 'discord_reject (known pre-dispatch rejection)' },
  { value: 'discord_lost_reply', label: 'discord_lost_reply (ambiguous outcome)' },
  { value: 'discord_auth', label: 'discord_auth (blocked credentials)' },
  { value: 'discord_rate_limit', label: 'discord_rate_limit (safe retry due)' },
];

function RunCard({ run }: { run: RunSummary }) {
  const decisionText = run.decision
    ? `${decisionLabel(run.decision.decision)}${
        run.decision.criterion ? ` · ${criterionLabel(run.decision.criterion)}` : ''
      }`
    : 'Not classified yet';

  return (
    <li className="run-card">
      <Link to={`/runs/${run.id}`} className="run-link">
        <div className="run-card-head">
          <div>
            <p className="run-title">
              {run.issue_title || 'Untitled GitHub issue'}{' '}
              {run.issue_number != null && <span className="subtle">#{run.issue_number}</span>}
            </p>
            <p className="subtle small">
              Updated {formatTime(run.updated_at)} · Verdict: {decisionText}
            </p>
          </div>
          <RunStateBadge state={run.state} />
        </div>
        <p className="run-narrative">
          {runNarrative(run.state, { hasVerifiedTask: run.verified_steps > 0 })}
        </p>
        <div className="run-card-foot">
          <span className="chip">
            {run.verified_steps}/{run.total_steps} steps verified
          </span>
          {run.synthetic_fault && <span className="badge badge-warning">Fixture fault: {run.fault}</span>}
          {run.partial_completed && <span className="badge badge-warning">Partial completion</span>}
          <span className="pending-action">
            {pendingActionLabel(run.state)} →
          </span>
        </div>
      </Link>
    </li>
  );
}

export function RunsPage() {
  const session = useSession();
  const announce = useAnnounce();
  const queryClient = useQueryClient();
  const [stateFilter, setStateFilter] = useState('');
  const [scenario, setScenario] = useState('critical');
  const [fault, setFault] = useState('');
  const [deliveryId, setDeliveryId] = useState('');
  const [deliveryResult, setDeliveryResult] = useState<DemoDeliveryResponse | null>(null);
  const [deliveryError, setDeliveryError] = useState<unknown>(null);

  const runsQuery = useQuery({
    queryKey: ['runs', stateFilter],
    queryFn: () => {
      const suffix = stateFilter ? `?state=${encodeURIComponent(stateFilter)}` : '';
      return apiRequest<RunListResponse>(`/api/runs${suffix}`);
    },
    refetchInterval: 3000,
  });

  const deliverMutation = useMutation({
    mutationFn: () =>
      apiRequest<DemoDeliveryResponse>('/api/demo/deliver', {
        method: 'POST',
        body: {
          scenario,
          ...(deliveryId.trim() ? { delivery_id: deliveryId.trim() } : {}),
          ...(fault ? { fault } : {}),
        },
      }),
    onSuccess: (data) => {
      setDeliveryResult(data);
      setDeliveryError(null);
      announce(
        `Fixture event ${data.scenario} delivered with status ${data.status ?? String(data.http_status)}.`,
      );
      void queryClient.invalidateQueries({ queryKey: ['runs'] });
    },
    onError: (err) => {
      setDeliveryError(err);
      announce('Fixture event delivery failed.');
    },
  });

  function handleScenarioChange(value: string) {
    setScenario(value);
    const preset = DEMO_SCENARIOS.find((item) => item.value === value);
    setFault(preset?.fault ?? '');
  }

  const runs = runsQuery.data?.items ?? [];
  const selectedScenario = DEMO_SCENARIOS.find((item) => item.value === scenario);

  return (
    <div className="page-stack">
      <div className="page-header">
        <div>
          <p className="eyebrow">Runs</p>
          <h1>Runs and recovery</h1>
          <p className="lede">Inspect every verdict, step receipt, and pending recovery action.</p>
        </div>
        <div className="actions">
          <button
            type="button"
            className="secondary"
            onClick={() => void runsQuery.refetch()}
            disabled={runsQuery.isFetching}
          >
            <RefreshCw size={16} aria-hidden="true" />
            {runsQuery.isFetching ? 'Refreshing…' : 'Refresh runs'}
          </button>
        </div>
      </div>

      <div className="runs-layout">
        <section className="panel stack" aria-labelledby="runs-list-heading">
          <div className="row-between">
            <div>
              <h2 id="runs-list-heading">Recent runs</h2>
              <p className="subtle small">
                {runsQuery.data ? `${runsQuery.data.total} run(s) in workspace ${runsQuery.data.workspace}` : 'Newest updates first'}
              </p>
            </div>
            <div className="field inline-field">
              <label htmlFor="state-filter">Filter by state</label>
              <select
                id="state-filter"
                value={stateFilter}
                onChange={(event) => setStateFilter(event.target.value)}
              >
                {STATE_FILTERS.map((filter) => (
                  <option key={filter.value} value={filter.value}>
                    {filter.label}
                  </option>
                ))}
              </select>
            </div>
          </div>

          {runsQuery.isLoading && <p className="subtle">Loading runs…</p>}
          {runsQuery.error && <ErrorNote error={runsQuery.error} />}
          {!runsQuery.isLoading && !runsQuery.error && runs.length === 0 && (
            <EmptyState title="No runs yet">
              Activate a workflow in the <Link to="/">Builder</Link>
              {session.mode === 'fixture' ? ' and deliver a fixture event below.' : ' to start processing signed GitHub deliveries.'}
            </EmptyState>
          )}
          {runs.length > 0 && (
            <ul className="run-list">
              {runs.map((run) => (
                <RunCard key={run.id} run={run} />
              ))}
            </ul>
          )}
        </section>

        <aside className="stack" aria-label="Run side panels">
          {session.mode === 'fixture' && (
            <section className="panel stack" aria-labelledby="demo-heading">
              <div>
                <h2 id="demo-heading">Fixture demo events</h2>
                <p className="subtle small">
                  Delivers a signed synthetic GitHub <code>issues.opened</code> event through the real ingestion
                  path. Available only in the isolated fixture workspace.
                </p>
              </div>
              <div className="field">
                <label htmlFor="demo-scenario">Scenario</label>
                <select
                  id="demo-scenario"
                  value={scenario}
                  onChange={(event) => handleScenarioChange(event.target.value)}
                >
                  {DEMO_SCENARIOS.map((item) => (
                    <option key={item.value} value={item.value}>
                      {item.label}
                    </option>
                  ))}
                </select>
                {selectedScenario && (
                  <p className="subtle small">Expected state: {selectedScenario.expected}</p>
                )}
              </div>
              <div className="field">
                <label htmlFor="demo-fault">Labeled test fault</label>
                <select id="demo-fault" value={fault} onChange={(event) => setFault(event.target.value)}>
                  {FAULT_OPTIONS.map((option) => (
                    <option key={option.value} value={option.value}>
                      {option.label}
                    </option>
                  ))}
                </select>
                <p className="subtle small">
                  Test faults require <code>ENABLE_TEST_FAULTS=true</code> on the API server; otherwise the fault
                  header is ignored.
                </p>
              </div>
              <div className="field">
                <label htmlFor="demo-delivery">Delivery ID (optional)</label>
                <input
                  id="demo-delivery"
                  type="text"
                  value={deliveryId}
                  onChange={(event) => setDeliveryId(event.target.value)}
                  placeholder="Leave blank to generate a fresh delivery ID"
                />
                <p className="subtle small">
                  Reuse the same delivery ID to redeliver a duplicate; the existing run is returned.
                </p>
              </div>
              <div className="actions">
                <button
                  type="button"
                  className="primary"
                  onClick={() => deliverMutation.mutate()}
                  disabled={deliverMutation.isPending}
                >
                  {deliverMutation.isPending ? 'Delivering…' : 'Deliver fixture event'}
                </button>
              </div>
              {deliveryError ? <ErrorNote error={deliveryError} /> : null}
              {deliveryResult && (
                <div className="notice success stack-tight" role="status">
                  <p>
                    <strong>{deliveryResult.scenario}</strong> delivered: HTTP {deliveryResult.http_status} ·{' '}
                    {deliveryResult.status ?? 'accepted'}
                  </p>
                  <p className="small mono wrap">Delivery ID: {deliveryResult.delivery_id}</p>
                  {deliveryResult.message && <p className="small">{deliveryResult.message}</p>}
                  {deliveryResult.run_id && (
                    <p className="small">
                      <Link to={`/runs/${deliveryResult.run_id}`}>Open run {deliveryResult.run_id}</Link>
                    </p>
                  )}
                  <div className="actions">
                    <button
                      type="button"
                      className="secondary small"
                      onClick={() => setDeliveryId(deliveryResult.delivery_id)}
                    >
                      Reuse delivery ID for duplicate test
                    </button>
                  </div>
                </div>
              )}
            </section>
          )}

          <section className="panel stack" aria-labelledby="legend-heading">
            <h2 id="legend-heading">Recovery states</h2>
            <ul className="legend-list">
              <li>
                <RunStateBadge state="review" /> Accept or dismiss before any write.
              </li>
              <li>
                <RunStateBadge state="repair_required" /> Linear receipt is preserved; approve one bounded message
                repair to resume Discord only.
              </li>
              <li>
                <RunStateBadge state="retry_wait" /> Worker retries after the safe delay; no manual blind resend.
              </li>
              <li>
                <RunStateBadge state="reconcile" /> Verify an existing provider record ID; never repeats a POST.
              </li>
              <li>
                <RunStateBadge state="auth_blocked" /> Recheck access, then resume blocked steps.
              </li>
              <li>
                <RunStateBadge state="completed" /> Task and notification read-back verified.
              </li>
            </ul>
          </section>
        </aside>
      </div>
    </div>
  );
}
