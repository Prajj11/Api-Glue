import { useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { RefreshCw, Settings } from 'lucide-react';
import { apiRequest } from '../api';
import { useAnnounce } from '../announce';
import {
  CapabilityStatusBadge,
  EmptyState,
  ErrorNote,
  Modal,
  TransportBadge,
  capabilityStatusLabel,
  formatTime,
} from '../components';
import { useSession } from '../session';
import type {
  CapabilitiesResponse,
  CapabilityRow,
  ConnectionsCheckResponse,
  ProduckChainResponse,
  ProduckExecuteResponse,
  ProduckLiveProbeResponse,
  ProduckSearchResponse,
} from '../types';

const OPERATION_LABELS: Record<string, string> = {
  'github.issues.opened': 'GitHub issue trigger',
  'github.read_issue': 'GitHub issue read',
  'linear.create_issue': 'Linear create issue',
  'linear.read_issue': 'Linear read-back verification',
  'discord.send_message': 'Discord post notification',
  'discord.read_message': 'Discord read-back verification',
  'model.plan_and_classify': 'Planner and classifier',
  'produck.search': 'Produck discovery (search)',
  'produck.execute': 'Produck runtime execution (execute)',
};

const SETUP_GROUPS = [
  {
    provider: 'GitHub',
    env: ['GITHUB_REPOSITORY', 'GITHUB_REPOSITORY_ID', 'GITHUB_WEBHOOK_SECRET', 'GITHUB_READ_TOKEN'],
    scope: 'Repository metadata and issues read; webhook signature verification happens locally on raw bytes.',
    reconnect:
      'Update the named variables in local .env, restart the API, then run Check connections. GitHub triggers always use the local signed ingress (transport: internal).',
  },
  {
    provider: 'Linear',
    env: ['LINEAR_API_KEY', 'LINEAR_TEAM_ID', 'LINEAR_TEAM_ALIAS'],
    scope: 'Create and read issues inside the configured test team only.',
    reconnect:
      'Update local .env, restart the API, and re-run Check connections. Linear always uses the direct GraphQL adapter because Produck discovery exposes no Linear routes.',
  },
  {
    provider: 'Discord',
    env: ['DISCORD_WEBHOOK_URL', 'DISCORD_CHANNEL_ALIAS'],
    scope: 'Send and read messages through a dedicated test-channel incoming webhook. The full webhook URL stays server-side and is never rendered in the console or export.',
    reconnect:
      'Rotate or replace the webhook URL in local .env, restart the API, and re-run Check connections. Live execution uses the configured Produck or direct adapter without silent fallback.',
  },
  {
    provider: 'Model',
    env: ['MODEL_PROVIDER', 'MODEL_ID', 'MODEL_API_KEY', 'MODEL_MAX_CALLS'],
    scope: 'Optional OpenRouter (via Produck MCP) or Anthropic Messages API access for plan drafting and issue classification within MODEL_MAX_CALLS.',
    reconnect:
      'Fixture mode is network-free and always uses the deterministic fixture planner/classifier even if model variables are set. For live model use set MODEL_PROVIDER=produck_openrouter (with OpenRouter connected in Produck Dashboard -> Connections) or MODEL_PROVIDER=anthropic plus MODEL_ID and MODEL_API_KEY, restart, and monitor the call budget.',
  },
  {
    provider: 'Produck',
    env: ['PRODUCK_MCP_URL', 'PRODUCK_MCP_TOKEN', 'PRODUCK_EXECUTION_ENABLED'],
    scope: 'Hosted MCP discovery (search) and, when authorized, runtime execute with connected GitHub/Discord accounts in Produck Connections. Launcher credentials stay outside the app and export.',
    reconnect:
      'Set the hosted MCP URL and bearer token in local .env, authorize execute in Produck, connect the required provider accounts, restart the API, then run Check connections.',
  },
];

function capabilityLabel(row: CapabilityRow): string {
  return row.label || OPERATION_LABELS[row.operation] || row.operation;
}

function verificationLevelNote(row: CapabilityRow): string | null {
  switch (row.status) {
    case 'fixture_only':
      return 'Fixture only — no live provider call was made.';
    case 'probe_passed':
      if (row.operation.includes('read')) return 'Read verified, write untested.';
      if (row.operation.includes('send') || row.operation.includes('create')) {
        return 'Endpoint reachable; write behavior not exercised by this read-only probe.';
      }
      return 'Read-only probe passed.';
    case 'configured_untested':
      return 'Configured; provider behavior not tested yet.';
    case 'permission_missing':
    case 'auth_blocked':
      return 'Permission missing; the live action is unavailable until access is restored.';
    case 'not_configured':
      return 'Disconnected or not configured.';
    case 'unsupported':
      return 'Unsupported by the configured transport; no fallback is attempted.';
    case 'unavailable':
      return 'Provider endpoint or runtime is currently unavailable.';
    default:
      return null;
  }
}

function CapabilityCard({
  row,
  onCheck,
  checking,
}: {
  row: CapabilityRow;
  onCheck: () => void;
  checking: boolean;
}) {
  const note = verificationLevelNote(row);
  return (
    <article className="capability-card">
      <div className="capability-head">
        <div>
          <h3>{capabilityLabel(row)}</h3>
          <p className="subtle mono small wrap">{row.operation}</p>
        </div>
        <CapabilityStatusBadge status={row.status} />
      </div>
      <dl className="meta-grid">
        <div>
          <dt>Account alias</dt>
          <dd>{row.allowed_account_alias || '—'}</dd>
        </div>
        <div>
          <dt>Requested permission</dt>
          <dd>{row.required_permission || 'Not recorded'}</dd>
        </div>
        <div>
          <dt>Transport</dt>
          <dd>
            <TransportBadge transport={row.transport} />
          </dd>
        </div>
        <div>
          <dt>Last checked</dt>
          <dd>{formatTime(row.last_probe_at)}</dd>
        </div>
        {row.duration_ms != null && (
          <div>
            <dt>Duration</dt>
            <dd>{row.duration_ms} ms</dd>
          </div>
        )}
        {row.capability_id && (
          <div>
            <dt>Capability ID</dt>
            <dd className="mono wrap">{row.capability_id}</dd>
          </div>
        )}
      </dl>
      <p>{row.detail}</p>
      {note && <p className="verification-note small">{note}</p>}
      {row.next_action && (
        <p className="subtle small">
          <strong>Next step:</strong> {row.next_action}
        </p>
      )}
      <div className="actions">
        <button type="button" className="secondary small" onClick={onCheck} disabled={checking}>
          {checking ? 'Checking…' : 'Run safe check'}
        </button>
      </div>
    </article>
  );
}

export function ConnectionsPage() {
  const session = useSession();
  const announce = useAnnounce();
  const queryClient = useQueryClient();
  const [setupOpen, setSetupOpen] = useState(false);
  const [lastReport, setLastReport] = useState<ConnectionsCheckResponse | null>(null);
  const [liveProbe, setLiveProbe] = useState<ProduckLiveProbeResponse | null>(null);
  const [chainCity, setChainCity] = useState('Bengaluru');
  const [chainBase, setChainBase] = useState('USD');
  const [chainQuote, setChainQuote] = useState('INR');
  const [chainResult, setChainResult] = useState<ProduckChainResponse | null>(null);
  const [searchQuery, setSearchQuery] = useState('exchange rate');
  const [searchProvider, setSearchProvider] = useState('frankfurter');
  const [searchResult, setSearchResult] = useState<ProduckSearchResponse | null>(null);
  const [executeResult, setExecuteResult] = useState<ProduckExecuteResponse | null>(null);

  const capabilitiesQuery = useQuery({
    queryKey: ['capabilities'],
    queryFn: () => apiRequest<CapabilitiesResponse>('/api/capabilities'),
  });

  const checkMutation = useMutation({
    mutationFn: () => apiRequest<ConnectionsCheckResponse>('/api/connections/check', { method: 'POST' }),
    onSuccess: (data) => {
      setLastReport(data);
      announce(`Connection check complete: ${data.providers.length} capabilities recorded.`);
      void queryClient.invalidateQueries({ queryKey: ['capabilities'] });
    },
    onError: (err) => {
      announce('Connection check failed. Inspect the error details.');
      void err;
    },
  });

  const liveProbeMutation = useMutation({
    mutationFn: () => apiRequest<ProduckLiveProbeResponse>('/api/produck/live-probe', { method: 'POST' }),
    onSuccess: (data) => {
      setLiveProbe(data);
      announce(
        data.reachable
          ? `Live Produck MCP probe succeeded (${data.tools.join(', ')}).`
          : 'Live Produck MCP probe completed: router not reachable or not configured.',
      );
    },
    onError: (err) => {
      announce('Live Produck MCP probe failed.');
      void err;
    },
  });

  const chainMutation = useMutation({
    mutationFn: () =>
      apiRequest<ProduckChainResponse>('/api/produck/chain-demo', {
        method: 'POST',
        body: { city: chainCity, base: chainBase, quote: chainQuote },
      }),
    onSuccess: (data) => {
      setChainResult(data);
      announce(
        data.ok
          ? `3-API Produck chain succeeded (${data.steps.length} steps).`
          : '3-API Produck chain completed with warnings or errors.',
      );
    },
  });

  const searchMutation = useMutation({
    mutationFn: () =>
      apiRequest<ProduckSearchResponse>('/api/produck/search', {
        method: 'POST',
        body: { query: searchQuery, provider: searchProvider.trim() || null, limit: 5 },
      }),
    onSuccess: (data) => {
      setSearchResult(data);
      setExecuteResult(null);
      announce(`Produck search returned ${data.candidates.length || data.providers.length} matches.`);
    },
  });

  const executeMutation = useMutation({
    mutationFn: (routeId: string) =>
      apiRequest<ProduckExecuteResponse>('/api/produck/execute', {
        method: 'POST',
        body: { route_id: routeId },
      }),
    onSuccess: (data) => {
      setExecuteResult(data);
      announce(`Produck execute finished for ${data.route_id ?? 'route'}.`);
    },
  });

  const capabilities = capabilitiesQuery.data;
  const rows: CapabilityRow[] = lastReport?.providers ?? capabilities?.latest_probes ?? [];
  const mode = capabilities?.mode ?? session.mode;
  const workspace = capabilities?.workspace ?? session.workspace;
  const checking = checkMutation.isPending;

  return (
    <div className="page-stack">
      <div className="page-header">
        <div>
          <h1>Connections and capabilities</h1>
          <p className="lede">
            Inspect each provider capability with its actual transport, permission, and verified scope.
          </p>
        </div>
        <div className="actions">
          <button
            type="button"
            className="secondary"
            onClick={() => setSetupOpen(true)}
          >
            <Settings size={16} aria-hidden="true" />
            Setup guide
          </button>
          <button
            type="button"
            className="secondary"
            onClick={() => liveProbeMutation.mutate()}
            disabled={liveProbeMutation.isPending || capabilitiesQuery.isLoading}
          >
            {liveProbeMutation.isPending ? 'Probing Produck…' : 'Test live Produck MCP'}
          </button>
          <button
            type="button"
            className="primary"
            onClick={() => checkMutation.mutate()}
            disabled={checking || capabilitiesQuery.isLoading}
          >
            <RefreshCw size={16} aria-hidden="true" />
            {checking ? 'Checking connections…' : 'Check connections'}
          </button>
        </div>
      </div>

      {capabilitiesQuery.isLoading && <p className="subtle">Loading capabilities…</p>}
      {capabilitiesQuery.error && (
        <div className="panel stack">
          <ErrorNote error={capabilitiesQuery.error} />
          <div>
            <button type="button" className="secondary" onClick={() => void capabilitiesQuery.refetch()}>
              Retry capabilities
            </button>
          </div>
        </div>
      )}
      {checkMutation.error && <ErrorNote error={checkMutation.error} />}
      {liveProbeMutation.error && <ErrorNote error={liveProbeMutation.error} />}

      {capabilities && (
        <section className="panel workspace-panel stack" aria-labelledby="workspace-heading">
          <div className="row-between wrap-gap">
            <div>
              <h2 id="workspace-heading">Workspace</h2>
              <p className="subtle small">
                {mode === 'fixture'
                  ? 'Fixture mode is network-free and never calls live providers or the model.'
                  : 'Live mode uses configured provider credentials and requires explicit operator authentication.'}
              </p>
            </div>
            <span className={`mode-pill mode-${mode}`}>
              {mode === 'fixture' ? 'Fixture mode' : 'Live mode'}
            </span>
          </div>
          <dl className="stat-strip">
            <div>
              <dt>Workspace</dt>
              <dd>{workspace}</dd>
            </div>
            <div>
              <dt>Model</dt>
              <dd>
                {capabilities.model.provider} ·{' '}
                {capabilities.model.available ? 'live model configured' : 'deterministic fixture planner'}
              </dd>
            </div>
            <div>
              <dt>Produck</dt>
              <dd>{capabilities.produck_configured ? 'Configured' : 'Not configured'}</dd>
            </div>
            <div>
              <dt>Last recorded check</dt>
              <dd>{capabilities.checked ? 'Recorded' : 'No checks yet'}</dd>
            </div>
          </dl>
          <div className="workspace-footer">
            <div className="stack-tight">
              <p className="label">Transport policy</p>
              <div className="chip-row">
                <span className="chip">
                  GitHub trigger: <strong>{capabilities.transport_policy.github_trigger}</strong>
                </span>
                <span className="chip">
                  GitHub read: <strong>{capabilities.transport_policy.github_read}</strong>
                </span>
                <span className="chip">
                  Linear: <strong>{capabilities.transport_policy.linear}</strong>
                </span>
                <span className="chip">
                  Discord: <strong>{capabilities.transport_policy.discord}</strong>
                </span>
              </div>
            </div>
            <p className="subtle small">{capabilities.transport_policy.note}</p>
            <p className="subtle small">
              {capabilities.model.live_model_note} Switch back to the isolated fixture workspace anytime with{' '}
              <code>APP_MODE=fixture</code> and <code>DATABASE_PATH=./var/fixture.sqlite3</code> in local{' '}
              <code>.env</code>, then restart the API.
            </p>
          </div>
        </section>
      )}

      {liveProbe && (
        <section className="panel stack" aria-labelledby="produck-live-heading">
          <div className="row-between wrap-gap">
            <div>
              <h2 id="produck-live-heading">Live Produck MCP probe</h2>
              <p className="subtle small">
                {liveProbe.checked_at
                  ? `Checked ${formatTime(liveProbe.checked_at)} · read-only discovery & public route test`
                  : 'Read-only discovery & public route test'}
              </p>
            </div>
            <TransportBadge transport="produck" />
          </div>
          <dl className="meta-grid">
            <div>
              <dt>Server</dt>
              <dd className="mono">
                {liveProbe.server_info.name || '—'}
                {liveProbe.server_info.version ? ` v${liveProbe.server_info.version}` : ''}
              </dd>
            </div>
            <div>
              <dt>Reachable</dt>
              <dd>{liveProbe.reachable ? 'Yes' : 'No'}</dd>
            </div>
            <div>
              <dt>Tools</dt>
              <dd className="mono">{liveProbe.tools.length ? liveProbe.tools.join(', ') : '—'}</dd>
            </div>
            <div>
              <dt>Services indexed</dt>
              <dd>{liveProbe.discovery.result?.total ?? '—'}</dd>
            </div>
            <div>
              <dt>Execution status</dt>
              <dd className="mono">{liveProbe.execution.status}</dd>
            </div>
            {liveProbe.latency_ms != null && (
              <div>
                <dt>Total latency</dt>
                <dd>{liveProbe.latency_ms} ms</dd>
              </div>
            )}
          </dl>
          {liveProbe.error && <p className="verification-note small">{liveProbe.error}</p>}
          {liveProbe.live_route_demo && (
            <div className="stack">
              <p className="label">Public OpenRouter route test</p>
              {liveProbe.live_route_demo.ok ? (
                <dl className="meta-grid">
                  <div>
                    <dt>Route</dt>
                    <dd className="mono wrap">{liveProbe.live_route_demo.route_id}</dd>
                  </div>
                  <div>
                    <dt>HTTP status</dt>
                    <dd>{liveProbe.live_route_demo.status ?? '—'}</dd>
                  </div>
                  <div>
                    <dt>Models returned</dt>
                    <dd>{liveProbe.live_route_demo.model_count ?? '—'}</dd>
                  </div>
                  <div>
                    <dt>Sample model</dt>
                    <dd className="mono wrap">{liveProbe.live_route_demo.sample_model || '—'}</dd>
                  </div>
                  {liveProbe.live_route_demo.latency_ms != null && (
                    <div>
                      <dt>Route latency</dt>
                      <dd>{liveProbe.live_route_demo.latency_ms} ms</dd>
                    </div>
                  )}
                </dl>
              ) : (
                <p className="verification-note small">
                  Live route check failed: {liveProbe.live_route_demo.error || 'unknown error'}
                </p>
              )}
            </div>
          )}
        </section>
      )}

      <section className="section-block stack" aria-labelledby="produck-explorer-heading">
        <div className="section-head row-between wrap-gap">
          <div>
            <h2 id="produck-explorer-heading">Live Produck MCP Explorer</h2>
            <p className="subtle small">
              Discover and run real public APIs dynamically through Produck MCP <code>search</code> and{' '}
              <code>execute</code> (read-only GET routes only; zero OAuth needed).
            </p>
          </div>
          <TransportBadge transport="produck" />
        </div>

        <div className="explorer-grid">
          <div className="panel explorer-pane stack">
            <div>
              <h3>3-API multi-service chain</h3>
              <p className="subtle small">Geocoding → weather forecast → exchange rate</p>
            </div>
            <div className="explorer-form">
              <label className="field" htmlFor="chain-city">
                <span>City</span>
                <input
                  id="chain-city"
                  name="chainCity"
                  type="text"
                  value={chainCity}
                  onChange={(e) => setChainCity(e.target.value)}
                  aria-label="Chain city"
                />
              </label>
              <label className="field input-short" htmlFor="chain-base">
                <span>Base</span>
                <input
                  id="chain-base"
                  name="chainBase"
                  type="text"
                  value={chainBase}
                  onChange={(e) => setChainBase(e.target.value)}
                  aria-label="Chain base currency"
                />
              </label>
              <label className="field input-short" htmlFor="chain-quote">
                <span>Quote</span>
                <input
                  id="chain-quote"
                  name="chainQuote"
                  type="text"
                  value={chainQuote}
                  onChange={(e) => setChainQuote(e.target.value)}
                  aria-label="Chain quote currency"
                />
              </label>
            </div>
            <div className="actions">
              <button
                type="button"
                className="primary"
                onClick={() => chainMutation.mutate()}
                disabled={chainMutation.isPending}
              >
                {chainMutation.isPending ? 'Running 3-API chain…' : 'Run 3-API Produck chain'}
              </button>
            </div>
            {chainMutation.error && <ErrorNote error={chainMutation.error} />}
            {chainResult && (
              <div className="stack-tight">
                {chainResult.error && <p className="verification-note small">{chainResult.error}</p>}
                {chainResult.steps.length > 0 && (
                  <ol className="chain-steps">
                    {chainResult.steps.map((item, idx) => (
                      <li key={item.step} className="chain-step-card">
                        <span className="sequence-index" aria-hidden="true">
                          {idx + 1}
                        </span>
                        <div className="chain-step-body">
                          <div className="row-between wrap-gap">
                            <strong>{item.step}</strong>
                            <span
                              className={`badge ${item.status === 200 ? 'badge-success' : 'badge-warning'}`}
                            >
                              HTTP {item.status ?? '—'}
                              {item.latency_ms != null ? ` · ${item.latency_ms} ms` : ''}
                            </span>
                          </div>
                          <code className="chain-route">{item.route_id}</code>
                          <p className="subtle small">{item.summary}</p>
                        </div>
                      </li>
                    ))}
                  </ol>
                )}
              </div>
            )}
          </div>

          <div className="panel explorer-pane stack">
            <div>
              <h3>Dynamic search → execute</h3>
              <p className="subtle small">Query Produck’s 55-service index and invoke public GET routes</p>
            </div>
            <div className="explorer-form">
              <label className="field" htmlFor="produck-query">
                <span>Query</span>
                <input
                  id="produck-query"
                  name="produckQuery"
                  type="text"
                  value={searchQuery}
                  onChange={(e) => setSearchQuery(e.target.value)}
                  aria-label="Produck search query"
                />
              </label>
              <label className="field" htmlFor="produck-provider">
                <span>Provider (optional)</span>
                <input
                  id="produck-provider"
                  name="produckProvider"
                  type="text"
                  value={searchProvider}
                  onChange={(e) => setSearchProvider(e.target.value)}
                  aria-label="Produck search provider"
                  placeholder="frankfurter"
                />
              </label>
            </div>
            <div className="actions">
              <button
                type="button"
                className="secondary"
                onClick={() => searchMutation.mutate()}
                disabled={searchMutation.isPending || !searchQuery.trim()}
              >
                {searchMutation.isPending ? 'Searching Produck…' : 'Search Produck routes'}
              </button>
            </div>
            {searchMutation.error && <ErrorNote error={searchMutation.error} />}
            {searchResult && (
              <div className="stack-tight">
                {searchResult.error && <p className="verification-note small">{searchResult.error}</p>}
                {searchResult.providers.length > 0 && (
                  <ul className="route-result-list">
                    {searchResult.providers.map((p) => (
                      <li key={p.id} className="route-result-row">
                        <div className="stack-tight">
                          <strong>
                            {p.name} <code>({p.id})</code>
                          </strong>
                          <span className="subtle small">
                            {p.route_count ?? '—'} routes{p.category ? ` · ${p.category}` : ''}
                          </span>
                        </div>
                      </li>
                    ))}
                  </ul>
                )}
                {searchResult.candidates.length > 0 && (
                  <ul className="route-result-list">
                    {searchResult.candidates.map((c) => {
                      const canRun =
                        c.method.toUpperCase() === 'GET' &&
                        c.auth_status === 'public' &&
                        c.required_params.length === 0;
                      return (
                        <li key={c.routeId} className="route-result-row">
                          <div className="route-result-main">
                            <div className="badge-row">
                              <code className="route-id">{c.routeId}</code>
                              <span
                                className={`badge ${c.auth_status === 'public' ? 'badge-success' : 'badge-neutral'}`}
                              >
                                {c.auth_status || c.auth_policy || 'unknown'}
                              </span>
                            </div>
                            {c.summary && <p className="subtle small">{c.summary}</p>}
                          </div>
                          {canRun && (
                            <button
                              type="button"
                              className="secondary small"
                              onClick={() => executeMutation.mutate(c.routeId)}
                              disabled={executeMutation.isPending}
                            >
                              {executeMutation.isPending ? 'Running…' : 'Run via execute'}
                            </button>
                          )}
                        </li>
                      );
                    })}
                  </ul>
                )}
              </div>
            )}
            {executeMutation.error && <ErrorNote error={executeMutation.error} />}
            {executeResult && (
              <div className="stack-tight">
                <p className="label">
                  Execute result · <code>{executeResult.route_id}</code> · HTTP {executeResult.status ?? '—'}
                  {executeResult.latency_ms != null ? ` (${executeResult.latency_ms} ms)` : ''}
                </p>
                {executeResult.error && <p className="verification-note small">{executeResult.error}</p>}
                {executeResult.body_preview && (
                  <pre className="code-surface wrap">{executeResult.body_preview}</pre>
                )}
              </div>
            )}
          </div>
        </div>
      </section>

      <section className="stack" aria-labelledby="capabilities-heading">
        <div className="row-between wrap-gap">
          <div>
            <h2 id="capabilities-heading">Provider capabilities</h2>
            <p className="subtle small">
              {lastReport
                ? `Last safe check: ${formatTime(lastReport.checked_at)} · ${rows.length} capabilities`
                : capabilities?.checked
                  ? `Showing latest persisted probes (${rows.length})`
                  : 'No capability checks recorded yet'}
            </p>
          </div>
        </div>

        {!capabilitiesQuery.isLoading && !capabilitiesQuery.error && rows.length === 0 && (
          <div className="panel">
            <EmptyState title="No capability checks recorded yet">
              Select Check connections to run safe, read-only probes for GitHub, Linear, Discord, the model, and
              Produck. Probes never perform downstream writes.
            </EmptyState>
          </div>
        )}

        <div className="capability-grid">
          {rows.map((row, index) => (
            <CapabilityCard
              key={`${row.provider}-${row.operation}-${index}`}
              row={row}
              onCheck={() => checkMutation.mutate()}
              checking={checking}
            />
          ))}
        </div>
      </section>

      {lastReport && (
        <details className="panel">
          <summary>Produck MCP and transport report</summary>
          <p className="subtle small">
            Checked {formatTime(lastReport.checked_at)} in workspace {lastReport.workspace}. Only sanitized
            transport metadata is shown.
          </p>
          <pre className="wrap">{JSON.stringify(lastReport.produck_mcp, null, 2)}</pre>
          <p className="label">Provider status summary</p>
          <ul className="compact-list">
            {lastReport.providers.map((row) => (
              <li key={row.operation}>
                <code>{row.operation}</code>: {capabilityStatusLabel(row.status)}{' '}
                <TransportBadge transport={row.transport} />
              </li>
            ))}
          </ul>
        </details>
      )}

      <Modal
        open={setupOpen}
        title="Connection setup guide"
        onClose={() => setSetupOpen(false)}
        variant="drawer"
        footer={
          <button type="button" className="primary" onClick={() => setSetupOpen(false)}>
            Close
          </button>
        }
      >
        <div className="stack">
          <p className="subtle">
            Environment variable names and expected scope are listed below. Values stay in your local{' '}
            <code>.env</code> and are never entered in the browser, exported, or logged.
          </p>
          {SETUP_GROUPS.map((group) => (
            <section key={group.provider} className="setup-group">
              <h3>{group.provider}</h3>
              <p className="label">Environment variables</p>
              <ul className="env-list">
                {group.env.map((name) => (
                  <li key={name}>
                    <code>{name}</code>
                  </li>
                ))}
              </ul>
              <p className="label">Expected scope</p>
              <p className="small">{group.scope}</p>
              <p className="label">How to reconnect</p>
              <p className="small">{group.reconnect}</p>
            </section>
          ))}
          <section className="setup-group">
            <h3>Fixture workspace and exported copies</h3>
            <p className="small">
              Set <code>APP_MODE=fixture</code> and <code>DATABASE_PATH=./var/fixture.sqlite3</code>, then
              restart the API to use the isolated fixture workspace. An exported Python project has its own
              execution database and receiver; configure fresh local credentials and an HTTPS receiver for it.
              Do not operate two receivers against the same workflow without shared deduplication.
            </p>
          </section>
        </div>
      </Modal>
    </div>
  );
}
