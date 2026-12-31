import { useEffect, useState } from 'react';
import {
  api,
  CodegenFile,
  ConnectionsResponse,
  DiscoverResponse,
  EndpointTestResult,
  RunRecord,
  WorkflowPlan,
} from './api';

const INITIAL_PROMPT =
  'When someone opens a GitHub issue describing data loss or a complete outage, create a Linear issue for the Engineering team and post its link in the bugs channel on Discord. Send ambiguous reports to me for review.';

const SECURITY_PROMPT =
  'When someone opens a GitHub issue about a security vulnerability or auth bypass, create a Linear issue for the Engineering team and post its link in the bugs channel on Discord. Send ambiguous reports to me for review.';

const UNSUPPORTED_PROMPT =
  'When someone opens a GitHub issue, create a Jira ticket and notify the team in Slack.';

type Tab = 'builder' | 'discovery' | 'runs' | 'codegen';

function statusBadgeClass(status: string): string {
  if (status === 'succeeded' || status === 'public') return 'badge ok';
  if (
    status === 'failed' ||
    status === 'failed_recoverable' ||
    status === 'needs_reconciliation' ||
    status === 'ambiguous_timeout'
  ) {
    return 'badge err';
  }
  if (status === 'needs_review' || status === 'connect_required') return 'badge warn';
  return 'badge';
}

export default function App() {
  const [tab, setTab] = useState<Tab>('builder');
  const [connections, setConnections] = useState<ConnectionsResponse | null>(null);
  const [workflows, setWorkflows] = useState<WorkflowPlan[]>([]);
  const [runs, setRuns] = useState<RunRecord[]>([]);
  const [selectedRunId, setSelectedRunId] = useState<string | null>(null);
  const [prompt, setPrompt] = useState(INITIAL_PROMPT);
  const [notice, setNotice] = useState<{ kind: 'info' | 'err' | 'warn'; text: string } | null>(null);
  const [busy, setBusy] = useState(false);

  // Discovery & Endpoint Testing state
  const [discoverQuery, setDiscoverQuery] = useState('github discord weather currency');
  const [discoverData, setDiscoverData] = useState<DiscoverResponse | null>(null);
  const [selectedRouteId, setSelectedRouteId] = useState('open-meteo-geocoding:get:/v1/search');
  const [paramJson, setParamJson] = useState('{"name": "San Francisco"}');
  const [endpointResult, setEndpointResult] = useState<EndpointTestResult | null>(null);
  const [testHistory, setTestHistory] = useState<Array<Record<string, unknown>>>([]);

  // Demo 1 & Demo 2 state
  const [demoResult, setDemoResult] = useState<{
    demo: string;
    steps: Array<{ step: string; route_id?: string; mode: string; output: unknown }>;
  } | null>(null);

  // Codegen state
  const [codeLang, setCodeLang] = useState<'python' | 'nodejs'>('python');
  const [codeTemplate, setCodeTemplate] = useState<'github_linear_discord' | 'weather_fahrenheit' | 'product_price_currency'>('github_linear_discord');
  const [codeFiles, setCodeFiles] = useState<CodegenFile[]>([]);
  const [selectedFile, setSelectedFile] = useState<string>('main.py');

  const activePlan = workflows.find((w) => w.enabled) ?? workflows[0] ?? null;
  const selectedRun = runs.find((r) => r.id === selectedRunId) ?? runs[0] ?? null;

  async function refreshAll() {
    try {
      const [conn, wfs, rns, hist] = await Promise.all([
        api.getConnections(),
        api.listWorkflows(),
        api.listRuns(),
        api.testHistory(),
      ]);
      setConnections(conn);
      setWorkflows(wfs);
      setRuns(rns);
      setTestHistory(hist);
      if (rns.length > 0 && !selectedRunId) {
        setSelectedRunId(rns[0].id);
      }
    } catch (err) {
      setNotice({ kind: 'err', text: (err as Error).message });
    }
  }

  async function refreshDiscovery(q = discoverQuery) {
    try {
      const d = await api.discover(q);
      setDiscoverData(d);
    } catch (err) {
      setNotice({ kind: 'err', text: (err as Error).message });
    }
  }

  async function refreshCodegen(lang = codeLang, tmpl = codeTemplate) {
    try {
      const res = await api.generateCode(lang, tmpl);
      setCodeFiles(res.files);
      if (res.files.length > 0) {
        setSelectedFile(res.files[res.files.length - 2]?.path ?? res.files[0].path);
      }
    } catch (err) {
      setNotice({ kind: 'err', text: (err as Error).message });
    }
  }

  useEffect(() => {
    void refreshAll();
    void refreshDiscovery();
    void refreshCodegen();
  }, []);

  async function handlePlan() {
    setBusy(true);
    setNotice(null);
    try {
      const plan = await api.createPlan(prompt);
      setNotice({ kind: 'info', text: `Generated draft plan "${plan.name}" (v${plan.version}). Review and approve to enable.` });
      await refreshAll();
    } catch (err) {
      setNotice({ kind: 'err', text: (err as Error).message });
    } finally {
      setBusy(false);
    }
  }

  async function handleApprovePlan(id: string) {
    setBusy(true);
    setNotice(null);
    try {
      const plan = await api.approveWorkflow(id);
      setNotice({ kind: 'info', text: `Approved & enabled "${plan.name}" (v${plan.version}).` });
      await refreshAll();
    } catch (err) {
      setNotice({ kind: 'err', text: (err as Error).message });
    } finally {
      setBusy(false);
    }
  }

  async function handleTestScenario(scenario: string) {
    setBusy(true);
    setNotice(null);
    try {
      const res = await api.testDeliver(scenario, activePlan?.id);
      if (res.run) {
        setSelectedRunId(res.run.id);
      }
      setNotice({ kind: 'info', text: `Scenario "${scenario}" -> ${res.status}` });
      await refreshAll();
    } catch (err) {
      setNotice({ kind: 'err', text: (err as Error).message });
    } finally {
      setBusy(false);
    }
  }

  async function handleRunEndpointTest() {
    setBusy(true);
    setNotice(null);
    try {
      const parsed = JSON.parse(paramJson || '{}');
      const res = await api.testEndpoint(selectedRouteId, parsed);
      setEndpointResult(res);
      await refreshAll();
    } catch (err) {
      setNotice({ kind: 'err', text: (err as Error).message });
    } finally {
      setBusy(false);
    }
  }

  async function handleRunDemo(demo: 'weather_fahrenheit' | 'product_price_currency') {
    setBusy(true);
    setNotice(null);
    try {
      const res = await api.runDemo(demo);
      setDemoResult(res);
      setNotice({ kind: 'info', text: `Executed ${demo} workflow.` });
    } catch (err) {
      setNotice({ kind: 'err', text: (err as Error).message });
    } finally {
      setBusy(false);
    }
  }

  async function handleRunAction(fn: () => Promise<RunRecord | { status: string; worker_generation: number }>, label: string) {
    setBusy(true);
    setNotice(null);
    try {
      await fn();
      setNotice({ kind: 'info', text: label });
      await refreshAll();
    } catch (err) {
      setNotice({ kind: 'err', text: (err as Error).message });
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="container">
      <header>
        <div>
          <h1>API-Glue — AI Integration Engineer</h1>
          <div className="subtitle">
            Produck API discovery, durable execution & recovery, and standalone Python / Node.js code generation
          </div>
        </div>
        <div className="row">
          <button
            className={tab === 'builder' ? '' : 'secondary'}
            onClick={() => setTab('builder')}
          >
            Integration Builder
          </button>
          <button
            className={tab === 'discovery' ? '' : 'secondary'}
            onClick={() => setTab('discovery')}
          >
            API Discovery & Testing
          </button>
          <button
            className={tab === 'runs' ? '' : 'secondary'}
            onClick={() => setTab('runs')}
          >
            Runs & Recovery ({runs.length})
          </button>
          <button
            className={tab === 'codegen' ? '' : 'secondary'}
            onClick={() => setTab('codegen')}
          >
            Codegen & Export
          </button>
        </div>
      </header>

      {notice && <div className={`banner ${notice.kind}`}>{notice.text}</div>}

      <section className="card" style={{ marginBottom: 18 }}>
        <div className="between">
          <h2 style={{ margin: 0 }}>Connected Services & Transport</h2>
          <div className="row">
            <button
              className="secondary"
              disabled={busy}
              onClick={() => handleRunAction(() => api.restartWorker(), 'Worker restarted and synced with SQLite.')}
            >
              Restart Worker
            </button>
            {activePlan && (
              <a href={`/api/workflows/${activePlan.id}/export`} download>
                <button className="success">Export Active Plan (.zip)</button>
              </a>
            )}
          </div>
        </div>
        {connections && (
          <>
            <div className="conn-grid" style={{ marginTop: 12 }}>
              {connections.providers.map((p) => (
                <div className="conn-item" key={p.provider}>
                  <div className="between">
                    <strong>{p.provider}</strong>
                    <span className="badge ok">{p.transport}</span>
                  </div>
                  <div className="muted" style={{ marginTop: 4 }}>
                    Alias: <span className="mono">{p.alias}</span> · Mode: {p.mode}
                  </div>
                  <div className="muted" style={{ marginTop: 4 }}>{p.detail}</div>
                </div>
              ))}
            </div>
            <div className="banner info" style={{ margin: 0 }}>
              <strong>Produck MCP:</strong> {connections.produck_capability.note}
            </div>
          </>
        )}
      </section>

      {tab === 'builder' && (
        <div className="grid-main">
          <section className="card">
            <h2>1. Describe Integration</h2>
            <div className="row" style={{ marginBottom: 8 }}>
              <button className="secondary" onClick={() => setPrompt(INITIAL_PROMPT)}>
                GitHub → Linear → Discord
              </button>
              <button className="secondary" onClick={() => setPrompt(SECURITY_PROMPT)}>
                Security Triage
              </button>
              <button className="secondary" onClick={() => setPrompt(UNSUPPORTED_PROMPT)}>
                Unsupported (Jira/Slack)
              </button>
            </div>
            <textarea value={prompt} onChange={(e) => setPrompt(e.target.value)} />
            <div className="row" style={{ marginTop: 10 }}>
              <button disabled={busy} onClick={handlePlan}>
                Generate Plan
              </button>
              {activePlan && !activePlan.approved && (
                <button className="success" disabled={busy} onClick={() => handleApprovePlan(activePlan.id)}>
                  Approve & Enable Plan v{activePlan.version}
                </button>
              )}
            </div>

            {activePlan && (
              <div className="step-card" style={{ marginTop: 14 }}>
                <div className="between">
                  <strong>{activePlan.name}</strong>
                  <span className={activePlan.approved ? 'badge ok' : 'badge warn'}>
                    {activePlan.approved ? `Approved & Enabled (v${activePlan.version})` : `Draft (v${activePlan.version})`}
                  </span>
                </div>
                <div className="muted" style={{ marginTop: 6 }}>
                  Trigger: <span className="mono">{activePlan.trigger}</span> · Title:{' '}
                  <span className="mono">{activePlan.title_template}</span>
                </div>
                <div className="muted" style={{ marginTop: 4 }}>
                  Destinations: Linear <span className="mono">{activePlan.linear_team_alias}</span> → Discord{' '}
                  <span className="mono">#{activePlan.discord_channel_alias}</span>
                </div>
                <div className="muted" style={{ marginTop: 4 }}>
                  Severe criteria: {activePlan.severity_keywords.join(', ')}
                </div>
                <div className="muted" style={{ marginTop: 4 }}>
                  Ambiguity policy: <span className="mono">{activePlan.ambiguity_policy}</span>
                </div>
              </div>
            )}
          </section>

          <section className="card">
            <h2>2. Demonstration Scenarios</h2>
            <div className="muted" style={{ marginBottom: 10 }}>
              Run Demo 1 (Weather → °F), Demo 2 (Product + Price + Currency), or Demo 3 (Failure Recovery on GitHub → Linear → Discord).
            </div>
            <div className="row" style={{ marginBottom: 12 }}>
              <button disabled={busy} onClick={() => handleRunDemo('weather_fahrenheit')}>
                Demo 1: Weather → °F
              </button>
              <button disabled={busy} onClick={() => handleRunDemo('product_price_currency')}>
                Demo 2: Product + Price + FX
              </button>
              <button className="danger" disabled={busy} onClick={() => { void handleTestScenario('discord_fail'); setTab('runs'); }}>
                Demo 3: Failure Recovery
              </button>
            </div>
            <div className="row" style={{ marginBottom: 12 }}>
              <button className="secondary" disabled={busy} onClick={() => { void handleTestScenario('valid_severe'); setTab('runs'); }}>
                Valid Severe Issue
              </button>
              <button className="warn" disabled={busy} onClick={() => { void handleTestScenario('ambiguous'); setTab('runs'); }}>
                Ambiguous Issue
              </button>
              <button className="secondary" disabled={busy} onClick={() => handleTestScenario('duplicate')}>
                Replay Duplicate
              </button>
              <button className="secondary" disabled={busy} onClick={() => handleTestScenario('invalid_signature')}>
                Invalid Signature
              </button>
            </div>

            {demoResult && (
              <div className="step-card">
                <strong>Last Demo Run: {demoResult.demo}</strong>
                {demoResult.steps.map((s) => (
                  <div key={s.step} className="step-card">
                    <div className="between">
                      <strong>{s.step}</strong>
                      <span className="badge ok">{s.mode}</span>
                    </div>
                    {s.route_id && <div className="mono">{s.route_id}</div>}
                    <pre className="mono" style={{ whiteSpace: 'pre-wrap', margin: '6px 0 0 0' }}>
                      {JSON.stringify(s.output, null, 2)}
                    </pre>
                  </div>
                ))}
              </div>
            )}
          </section>
        </div>
      )}

      {tab === 'discovery' && (
        <div className="grid-main">
          <section className="card">
            <h2>Produck API Discovery</h2>
            <div className="row" style={{ marginBottom: 10 }}>
              <input
                style={{ flex: 1, padding: 8, background: '#0f172a', color: '#f3f4f6', border: '1px solid #334155', borderRadius: 6 }}
                value={discoverQuery}
                onChange={(e) => setDiscoverQuery(e.target.value)}
              />
              <button disabled={busy} onClick={() => refreshDiscovery(discoverQuery)}>
                Search Produck
              </button>
            </div>
            {discoverData && (
              <>
                <div className="muted" style={{ marginBottom: 8 }}>
                  Source: <span className="badge">{discoverData.source}</span>
                </div>
                {discoverData.unsupported_notes.map((n) => (
                  <div className="banner warn" key={n}>{n}</div>
                ))}
                {discoverData.routes.map((r) => (
                  <div
                    key={r.route_id}
                    className={`run-item ${selectedRouteId === r.route_id ? 'selected' : ''}`}
                    onClick={() => {
                      setSelectedRouteId(r.route_id);
                      const sample: Record<string, string> = {};
                      r.required_params.forEach((p) => {
                        sample[p] = p === 'name' ? 'San Francisco' : p === 'base' ? 'USD' : p === 'quote' ? 'EUR' : 'demo';
                      });
                      setParamJson(JSON.stringify(sample, null, 2));
                    }}
                  >
                    <div className="between">
                      <strong>{r.provider}</strong>
                      <span className={statusBadgeClass(r.auth_status)}>{r.auth_status}</span>
                    </div>
                    <div className="mono" style={{ marginTop: 4 }}>{r.route_id}</div>
                    <div className="muted" style={{ marginTop: 4 }}>{r.summary}</div>
                    <div className="muted" style={{ marginTop: 4 }}>
                      Required params: <span className="mono">{r.required_params.join(', ')}</span>
                    </div>
                  </div>
                ))}
              </>
            )}
          </section>

          <section className="card">
            <h2>API Testing Dashboard</h2>
            <div className="muted">Selected Route:</div>
            <div className="mono" style={{ marginBottom: 8 }}>{selectedRouteId}</div>
            <textarea value={paramJson} onChange={(e) => setParamJson(e.target.value)} />
            <div className="row" style={{ marginTop: 8, marginBottom: 12 }}>
              <button disabled={busy} onClick={handleRunEndpointTest}>
                Run Endpoint Test
              </button>
            </div>

            {endpointResult && (
              <div className="step-card">
                <div className="between">
                  <strong>HTTP {endpointResult.status_code}</strong>
                  <span className="badge ok">{endpointResult.mode}</span>
                </div>
                {endpointResult.error && <div className="banner err">{endpointResult.error}</div>}
                {endpointResult.response && (
                  <pre className="mono" style={{ whiteSpace: 'pre-wrap', marginTop: 8 }}>
                    {JSON.stringify(endpointResult.response, null, 2)}
                  </pre>
                )}
              </div>
            )}

            <h2 style={{ marginTop: 18 }}>Testing History</h2>
            {testHistory.slice(0, 5).map((h) => (
              <div className="step-card" key={String(h.id)}>
                <div className="between">
                  <span className="mono">{String(h.route_id)}</span>
                  <span className="badge">{String(h.mode)} · {String(h.status_code)}</span>
                </div>
              </div>
            ))}
          </section>
        </div>
      )}

      {tab === 'runs' && (
        <section className="card">
          <h2>Delivery Runs & Failure Recovery</h2>
          {runs.length === 0 ? (
            <div className="muted">No runs yet. Trigger a scenario from the Integration Builder tab.</div>
          ) : (
            <div className="grid-main">
              <div>
                {runs.map((r) => (
                  <div
                    key={r.id}
                    className={`run-item ${selectedRun?.id === r.id ? 'selected' : ''}`}
                    onClick={() => setSelectedRunId(r.id)}
                  >
                    <div className="between">
                      <strong>#{r.issue_number} {r.issue_title}</strong>
                      <span className={statusBadgeClass(r.status)}>{r.status}</span>
                    </div>
                    <div className="muted" style={{ marginTop: 4 }}>
                      Delivery: <span className="mono">{r.delivery_id}</span> · Plan v{r.plan_version}
                    </div>
                  </div>
                ))}
              </div>
              {selectedRun && (
                <div>
                  <div className="between">
                    <strong>Run Detail: {selectedRun.id}</strong>
                    <span className={statusBadgeClass(selectedRun.status)}>{selectedRun.status}</span>
                  </div>
                  <div className="banner info">{selectedRun.next_consequence}</div>

                  {selectedRun.status === 'needs_review' && (
                    <div className="row" style={{ marginBottom: 10 }}>
                      <button
                        className="success"
                        disabled={busy}
                        onClick={() => handleRunAction(() => api.approveReview(selectedRun.id), 'Approved ambiguous report and executed steps.')}
                      >
                        Approve & Run
                      </button>
                      <button
                        className="secondary"
                        disabled={busy}
                        onClick={() => handleRunAction(() => api.dismissRun(selectedRun.id), 'Dismissed run.')}
                      >
                        Dismiss
                      </button>
                    </div>
                  )}

                  {selectedRun.status === 'failed_recoverable' && (
                    <div className="row" style={{ marginBottom: 10 }}>
                      <button
                        className="warn"
                        disabled={busy}
                        onClick={() => handleRunAction(() => api.resumeRun(selectedRun.id), 'Resumed only the failed step; Linear ID preserved.')}
                      >
                        Repair & Resume Failed Step
                      </button>
                    </div>
                  )}

                  {selectedRun.status === 'needs_reconciliation' && (
                    <div className="row" style={{ marginBottom: 10 }}>
                      <button
                        className="success"
                        disabled={busy}
                        onClick={() => handleRunAction(() => api.reconcileRun(selectedRun.id, 'confirm'), 'Marked external write confirmed.')}
                      >
                        Confirm External Write
                      </button>
                      <button
                        className="warn"
                        disabled={busy}
                        onClick={() => handleRunAction(() => api.reconcileRun(selectedRun.id, 'retry'), 'Retried step after manual check.')}
                      >
                        Retry After Manual Check
                      </button>
                    </div>
                  )}

                  {selectedRun.steps.map((s) => (
                    <div className="step-card" key={s.id}>
                      <div className="between">
                        <strong>Step {s.step_index}: {s.step_name}</strong>
                        <div className="row">
                          <span className="badge">{s.transport}</span>
                          <span className={statusBadgeClass(s.status)}>{s.status}</span>
                        </div>
                      </div>
                      <div className="muted" style={{ marginTop: 4 }}>
                        Idempotency: <span className="mono">{s.idempotency_key}</span>
                      </div>
                      {s.external_id && (
                        <div className="muted" style={{ marginTop: 4 }}>
                          External ID: <span className="mono">{s.external_id}</span> · Read-back verified:{' '}
                          <strong>{s.read_back_verified ? 'Yes' : 'No'}</strong>
                        </div>
                      )}
                      {s.external_url && <div className="mono" style={{ marginTop: 2 }}>{s.external_url}</div>}
                      {s.error_message && <div className="banner err" style={{ marginTop: 6 }}>{s.error_message}</div>}
                    </div>
                  ))}
                </div>
              )}
            </div>
          )}
        </section>
      )}

      {tab === 'codegen' && (
        <section className="card">
          <div className="between" style={{ marginBottom: 12 }}>
            <h2 style={{ margin: 0 }}>Code Generation & Project Export</h2>
            <a href={`/api/codegen/export?language=${codeLang}&template=${codeTemplate}`} download>
              <button className="success">Download {codeLang.toUpperCase()} Project (.zip)</button>
            </a>
          </div>
          <div className="row" style={{ marginBottom: 12 }}>
            <button
              className={codeLang === 'python' ? '' : 'secondary'}
              onClick={() => { setCodeLang('python'); void refreshCodegen('python', codeTemplate); }}
            >
              Python
            </button>
            <button
              className={codeLang === 'nodejs' ? '' : 'secondary'}
              onClick={() => { setCodeLang('nodejs'); void refreshCodegen('nodejs', codeTemplate); }}
            >
              Node.js
            </button>
            <button
              className={codeTemplate === 'github_linear_discord' ? '' : 'secondary'}
              onClick={() => { setCodeTemplate('github_linear_discord'); void refreshCodegen(codeLang, 'github_linear_discord'); }}
            >
              GitHub → Linear → Discord
            </button>
            <button
              className={codeTemplate === 'weather_fahrenheit' ? '' : 'secondary'}
              onClick={() => { setCodeTemplate('weather_fahrenheit'); void refreshCodegen(codeLang, 'weather_fahrenheit'); }}
            >
              Demo 1: Weather → °F
            </button>
            <button
              className={codeTemplate === 'product_price_currency' ? '' : 'secondary'}
              onClick={() => { setCodeTemplate('product_price_currency'); void refreshCodegen(codeLang, 'product_price_currency'); }}
            >
              Demo 2: Product + Price + FX
            </button>
          </div>
          <div className="grid-main">
            <div>
              {codeFiles.map((f) => (
                <div
                  key={f.path}
                  className={`run-item ${selectedFile === f.path ? 'selected' : ''}`}
                  onClick={() => setSelectedFile(f.path)}
                >
                  <span className="mono">{f.path}</span>
                </div>
              ))}
            </div>
            <div className="step-card" style={{ marginTop: 0 }}>
              <pre className="mono" style={{ whiteSpace: 'pre-wrap', margin: 0 }}>
                {codeFiles.find((f) => f.path === selectedFile)?.content ?? ''}
              </pre>
            </div>
          </div>
        </section>
      )}
    </div>
  );
}
