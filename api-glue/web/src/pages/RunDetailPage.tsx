import { useEffect, useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { Link, useParams } from 'react-router-dom';
import { ExternalLink, RefreshCw } from 'lucide-react';
import { apiRequest } from '../api';
import { useAnnounce } from '../announce';
import {
  CapabilityStatusBadge,
  ErrorNote,
  RunStateBadge,
  TransportBadge,
  criterionLabel,
  decisionLabel,
  formatTime,
  operationLabel,
} from '../components';
import { runNarrative } from '../runCopy';
import { useSession } from '../session';
import type {
  ActionMessageResponse,
  AuditEntry,
  ConnectionsCheckResponse,
  RepairProposal,
  RunDetail,
  RunStep,
} from '../types';

function isSafeHttpUrl(value: string | null | undefined): value is string {
  if (!value) return false;
  try {
    const url = new URL(value);
    return url.protocol === 'https:' || url.protocol === 'http:';
  } catch {
    return false;
  }
}

function ReceiptLink({
  providerId,
  providerUrl,
  label = 'Verified record',
}: {
  providerId: string;
  providerUrl?: string | null;
  label?: string;
}) {
  return (
    <span>
      {label}:{' '}
      {isSafeHttpUrl(providerUrl) ? (
        <a href={providerUrl} target="_blank" rel="noreferrer" className="receipt-link">
          {providerId} <ExternalLink size={13} aria-hidden="true" />
        </a>
      ) : (
        <code className="wrap">{providerId}</code>
      )}
    </span>
  );
}

function StepCard({ step, index }: { step: RunStep; index: number }) {
  const receipt = step.receipt;
  return (
    <li className="timeline-step">
      <span className="sequence-index" aria-hidden="true">
        {index + 1}
      </span>
      <div className="stack-tight timeline-step-body">
        <div className="row-between">
          <div>
            <h3>{operationLabel(step.operation)}</h3>
            <p className="subtle small">
              Destination alias: <code>{step.destination_alias ?? 'unknown'}</code>
            </p>
          </div>
          <RunStateBadge state={step.state} />
        </div>
        <dl className="meta-grid">
          <div>
            <dt>Attempts</dt>
            <dd>{step.attempts}</dd>
          </div>
          <div>
            <dt>Transport</dt>
            <dd>
              <TransportBadge transport={step.transport} />
            </dd>
          </div>
          <div>
            <dt>Last updated</dt>
            <dd>{formatTime(step.updated_at)}</dd>
          </div>
          {receipt?.verified_at && (
            <div>
              <dt>Verified</dt>
              <dd>{formatTime(receipt.verified_at)}</dd>
            </div>
          )}
          {step.next_attempt_at && (
            <div>
              <dt>Next attempt</dt>
              <dd>{formatTime(step.next_attempt_at)}</dd>
            </div>
          )}
        </dl>
        {receipt && receipt.provider_id && (
          <p className="receipt-line">
            <ReceiptLink providerId={receipt.provider_id} providerUrl={receipt.provider_url} />{' '}
            <span className="subtle small">via {receipt.transport ?? step.transport}</span>
          </p>
        )}
        {step.last_error_code && (
          <p className="error-line">
            Safe error code: <code>{step.last_error_code}</code>
            {step.last_error_detail ? ` — ${step.last_error_detail}` : ''}
          </p>
        )}
        <details className="technical-details">
          <summary>Redacted technical details</summary>
          <dl className="meta-grid">
            <div>
              <dt>Step ID</dt>
              <dd className="mono wrap">{step.id}</dd>
            </div>
            <div>
              <dt>Effect key</dt>
              <dd className="mono wrap">{step.effect_key ?? '—'}</dd>
            </div>
          </dl>
          <p className="label">Stored intent</p>
          <pre className="wrap">{JSON.stringify(step.intent ?? {}, null, 2)}</pre>
          {receipt && (
            <>
              <p className="label">Verified receipt response</p>
              <pre className="wrap">{JSON.stringify(receipt.raw_response, null, 2)}</pre>
            </>
          )}
          {step.last_error_detail && (
            <>
              <p className="label">Last error detail</p>
              <p className="small wrap">{step.last_error_detail}</p>
            </>
          )}
        </details>
      </div>
    </li>
  );
}

function AuditList({ audit }: { audit: AuditEntry[] }) {
  if (audit.length === 0) {
    return <p className="subtle">No audit entries recorded.</p>;
  }
  return (
    <ul className="audit-list">
      {audit.map((entry) => (
        <li key={entry.id} className="audit-item">
          <div className="row-between">
            <strong>{entry.event_type}</strong>
            <TransportBadge transport={entry.transport} />
          </div>
          <p className="subtle small">{formatTime(entry.created_at)}</p>
          {Object.keys(entry.safe_metadata).length > 0 && (
            <pre className="wrap small">{JSON.stringify(entry.safe_metadata)}</pre>
          )}
        </li>
      ))}
    </ul>
  );
}

export function RunDetailPage() {
  const { runId = '' } = useParams();
  const session = useSession();
  const announce = useAnnounce();
  const queryClient = useQueryClient();

  const [actor, setActor] = useState('operator');
  const [criterion, setCriterion] = useState('');
  const [candidateId, setCandidateId] = useState('');
  const [actionError, setActionError] = useState<unknown>(null);
  const [actionNotice, setActionNotice] = useState<string | null>(null);
  const [checkSummary, setCheckSummary] = useState<ConnectionsCheckResponse | null>(null);

  const runQuery = useQuery({
    queryKey: ['run', runId],
    queryFn: () => apiRequest<RunDetail>(`/api/runs/${encodeURIComponent(runId)}`),
    enabled: Boolean(runId),
    refetchInterval: (query) => {
      const state = query.state.data?.state;
      return state && ['queued', 'running', 'retry_wait'].includes(state) ? 2000 : false;
    },
  });
  const run = runQuery.data;

  useEffect(() => {
    if (!run) return;
    setCriterion((previous) => {
      if (run.plan.criteria.includes(previous)) return previous;
      if (run.decision?.criterion && run.plan.criteria.includes(run.decision.criterion)) {
        return run.decision.criterion;
      }
      return run.plan.criteria[0] ?? '';
    });
  }, [run]);

  function invalidateRun() {
    void queryClient.invalidateQueries({ queryKey: ['run', runId] });
    void queryClient.invalidateQueries({ queryKey: ['runs'] });
    void queryClient.invalidateQueries({ queryKey: ['integrations'] });
  }

  function beginAction() {
    setActionError(null);
    setActionNotice(null);
  }

  function failAction(err: unknown, fallbackMessage: string) {
    setActionError(err);
    announce(fallbackMessage);
  }

  function succeedAction(message: string) {
    setActionError(null);
    setActionNotice(message);
    announce(message);
    invalidateRun();
  }

  const decisionMutation = useMutation({
    mutationFn: (decision: 'accept' | 'dismiss') => {
      if (!run) throw new Error('Run is not loaded.');
      return apiRequest<ActionMessageResponse>(`/api/runs/${encodeURIComponent(runId)}/decision`, {
        method: 'POST',
        body: {
          decision,
          actor: actor.trim(),
          version: run.version,
          ...(decision === 'accept' && criterion ? { criterion } : {}),
        },
      });
    },
    onSuccess: (data, decision) => {
      if (decision === 'accept') {
        succeedAction(`Review accepted. The run is queued again and will execute the approved workflow.`);
        void data;
      } else {
        succeedAction('Review dismissed. The run is skipped with zero external writes.');
      }
    },
    onError: (err) => failAction(err, 'Review decision failed. Reload the run and try again.'),
  });

  const repairMutation = useMutation({
    mutationFn: () => {
      if (!run) throw new Error('Run is not loaded.');
      return apiRequest<RepairProposal>(`/api/runs/${encodeURIComponent(runId)}/repair`, {
        method: 'POST',
        body: {},
      });
    },
    onSuccess: () => {
      succeedAction('Repair proposal generated. Zero provider writes were performed; review the diff before approving.');
    },
    onError: (err) => failAction(err, 'Repair preview failed. No provider writes were performed.'),
  });

  const resumeMutation = useMutation({
    mutationFn: () => {
      if (!run) throw new Error('Run is not loaded.');
      const payload: Record<string, unknown> = { actor: actor.trim(), version: run.version };
      if (run.state === 'repair_required' && run.pending_repair) {
        payload.patch_hash = run.pending_repair.patch_hash;
      }
      return apiRequest<ActionMessageResponse>(`/api/runs/${encodeURIComponent(runId)}/resume`, {
        method: 'POST',
        body: payload,
      });
    },
    onSuccess: (data) => {
      succeedAction(data.message ?? 'Run resumed. Verified receipts are preserved; only the failed step will retry.');
    },
    onError: (err) => failAction(err, 'Resume failed. Reload the run and inspect its latest state.'),
  });

  const reconcileMutation = useMutation({
    mutationFn: () => {
      if (!run) throw new Error('Run is not loaded.');
      return apiRequest<ActionMessageResponse>(`/api/runs/${encodeURIComponent(runId)}/reconcile`, {
        method: 'POST',
        body: { candidate_id: candidateId.trim(), actor: actor.trim(), version: run.version },
      });
    },
    onSuccess: (data) => {
      setCandidateId('');
      succeedAction(data.message ?? 'Candidate record verified and linked without repeating the provider write.');
    },
    onError: (err) => failAction(err, 'Reconciliation failed. No provider write was attempted.'),
  });

  const checkMutation = useMutation({
    mutationFn: () => apiRequest<ConnectionsCheckResponse>('/api/connections/check', { method: 'POST' }),
    onSuccess: (data) => {
      setCheckSummary(data);
      const message = `Connection check complete: ${data.providers.length} capabilities recorded.`;
      setActionError(null);
      setActionNotice(message);
      announce(message);
      void queryClient.invalidateQueries({ queryKey: ['capabilities'] });
    },
    onError: (err) => failAction(err, 'Connection check failed.'),
  });

  const resumeWorkflowMutation = useMutation({
    mutationFn: () => {
      if (!run) throw new Error('Run is not loaded.');
      return apiRequest<ActionMessageResponse>(
        `/api/integrations/${encodeURIComponent(run.integration_id)}/resume`,
        { method: 'POST', body: { actor: actor.trim() } },
      );
    },
    onSuccess: (data) => {
      succeedAction(data.message ?? 'Workflow resumed. Paused runs are requeued with verified receipts preserved.');
    },
    onError: (err) => failAction(err, 'Workflow resume failed. Reload and inspect the integration.'),
  });

  if (!runId) {
    return (
      <div className="page-stack">
        <p>No run selected.</p>
        <Link to="/runs">Back to runs</Link>
      </div>
    );
  }

  if (runQuery.isLoading) {
    return (
      <div className="page-stack">
        <p className="subtle">Loading run…</p>
      </div>
    );
  }

  if (runQuery.error || !run) {
    return (
      <div className="page-stack">
        <Link to="/runs" className="link-button">
          ← Back to runs
        </Link>
        <ErrorNote error={runQuery.error ?? new Error('Run was not found.')} />
        <div>
          <button type="button" className="secondary" onClick={() => void runQuery.refetch()}>
            Retry
          </button>
        </div>
      </div>
    );
  }

  const linearStep = run.steps.find((step) => step.operation === 'linear_create') ?? null;
  const discordStep = run.steps.find((step) => step.operation === 'discord_send') ?? null;
  const verifiedLinearReceipt =
    linearStep?.state === 'verified' && linearStep.receipt?.provider_id ? linearStep.receipt : null;
  const taskId = verifiedLinearReceipt?.provider_id ?? null;
  const pendingRepair = run.pending_repair;
  const issueUrl = typeof run.facts.url === 'string' ? run.facts.url : null;
  const busy =
    decisionMutation.isPending ||
    repairMutation.isPending ||
    resumeMutation.isPending ||
    reconcileMutation.isPending ||
    resumeWorkflowMutation.isPending;

  return (
    <div className="page-stack">
      <Link to="/runs" className="link-button">
        ← Back to runs
      </Link>

      <div className="page-header">
        <div>
          <p className="eyebrow">Run detail</p>
          <h1>{run.issue_title || 'Untitled GitHub issue'}</h1>
          <div className="badge-row">
            <RunStateBadge state={run.state} />
            {run.decision && (
              <span
                className={`badge ${
                  run.decision.decision === 'qualify'
                    ? 'badge-success'
                    : run.decision.decision === 'review'
                      ? 'badge-warning'
                      : 'badge-neutral'
                }`}
              >
                {decisionLabel(run.decision.decision)}
              </span>
            )}
            {run.partial_completed && <span className="badge badge-warning">Partial completion</span>}
            {run.synthetic_fault && (
              <span className="badge badge-warning">Labeled fixture fault: {run.fault}</span>
            )}
          </div>
          <p className="narrative">{runNarrative(run.state, { taskId })}</p>
        </div>
        <div className="actions">
          <button
            type="button"
            className="secondary"
            onClick={() => void runQuery.refetch()}
            disabled={runQuery.isFetching}
          >
            <RefreshCw size={16} aria-hidden="true" />
            {runQuery.isFetching ? 'Refreshing…' : 'Refresh run'}
          </button>
        </div>
      </div>

      {run.partial_completed && (
        <p className="notice warning" role="status">
          Partial completion: {run.verified_steps} of {run.total_steps} steps are verified. Earlier verified
          receipts are preserved and will not be repeated.
        </p>
      )}

      <div className="detail-grid">
        <div className="stack">
          <section className="panel stack" aria-labelledby="facts-heading">
            <h2 id="facts-heading">Source and version</h2>
            <dl className="meta-grid">
              <div>
                <dt>Repository</dt>
                <dd>
                  <code>{String(run.facts.repository_alias ?? run.workspace)}</code>
                </dd>
              </div>
              <div>
                <dt>GitHub issue</dt>
                <dd>
                  {isSafeHttpUrl(issueUrl) ? (
                    <a href={issueUrl} target="_blank" rel="noreferrer">
                      #{run.issue_number} <ExternalLink size={13} aria-hidden="true" />
                    </a>
                  ) : (
                    `#${run.issue_number ?? '—'}`
                  )}
                </dd>
              </div>
              <div>
                <dt>Mode / workspace</dt>
                <dd>
                  {run.mode} / {run.workspace}
                </dd>
              </div>
              <div>
                <dt>Plan hash</dt>
                <dd className="mono wrap">{run.plan_hash ?? '—'}</dd>
              </div>
              <div>
                <dt>Created</dt>
                <dd>{formatTime(run.created_at)}</dd>
              </div>
              <div>
                <dt>Updated</dt>
                <dd>{formatTime(run.updated_at)}</dd>
              </div>
              <div>
                <dt>Run ID</dt>
                <dd className="mono wrap">{run.id}</dd>
              </div>
              <div>
                <dt>Run version</dt>
                <dd>{run.version}</dd>
              </div>
            </dl>
            {run.decision && (
              <div className="verdict-box">
                <p className="label">Recorded verdict</p>
                <p>
                  <strong>{decisionLabel(run.decision.decision)}</strong>{' '}
                  {run.decision.criterion ? (
                    <>
                      · {criterionLabel(run.decision.criterion)} <code>{run.decision.criterion}</code>
                    </>
                  ) : null}
                </p>
                {run.decision.evidence && (
                  <blockquote className="evidence-quote">{run.decision.evidence}</blockquote>
                )}
                {run.decision.explanation && <p className="subtle">{run.decision.explanation}</p>}
              </div>
            )}
          </section>

          <section className="panel stack" aria-labelledby="timeline-heading">
            <div>
              <h2 id="timeline-heading">Step timeline</h2>
              <p className="subtle small">
                Attempts, transports, timestamps, and verified receipts for this frozen workflow version.
              </p>
            </div>
            {run.steps.length === 0 ? (
              <p className="subtle">No execution steps were recorded.</p>
            ) : (
              <ol className="timeline">
                {run.steps.map((step, index) => (
                  <StepCard key={step.id} step={step} index={index} />
                ))}
              </ol>
            )}
          </section>

          <details className="panel">
            <summary>Audit log ({run.audit.length})</summary>
            <AuditList audit={run.audit} />
          </details>

          <details className="panel">
            <summary>Frozen plan and prompt</summary>
            {run.prompt && (
              <>
                <p className="label">Prompt</p>
                <p>{run.prompt}</p>
              </>
            )}
            <p className="label">Approved plan</p>
            <pre className="wrap">{JSON.stringify(run.plan, null, 2)}</pre>
          </details>
        </div>

        <aside className="stack" aria-label="Run actions">
          <section className="panel stack action-panel" aria-labelledby="action-heading">
            {actionNotice && (
              <p className="notice success" role="status">
                {actionNotice}
              </p>
            )}
            {actionError ? <ErrorNote error={actionError} /> : null}

            {run.state === 'review' && (
              <>
                <h2 id="action-heading">Review evidence</h2>
                <p>
                  The report needs operator confirmation before any write. Accept to queue the approved workflow,
                  or dismiss to skip with zero external writes.
                </p>
                {run.decision?.evidence && (
                  <blockquote className="evidence-quote">{run.decision.evidence}</blockquote>
                )}
                {run.decision?.explanation && <p className="subtle">{run.decision.explanation}</p>}
                <div className="field">
                  <label htmlFor="review-criterion">Qualifying criterion</label>
                  <select
                    id="review-criterion"
                    value={criterion}
                    onChange={(event) => setCriterion(event.target.value)}
                  >
                    {run.plan.criteria.map((value) => (
                      <option key={value} value={value}>
                        {criterionLabel(value)} ({value})
                      </option>
                    ))}
                  </select>
                </div>
                <div className="field">
                  <label htmlFor="run-actor">Operator name</label>
                  <input
                    id="run-actor"
                    type="text"
                    value={actor}
                    onChange={(event) => setActor(event.target.value)}
                    autoComplete="off"
                  />
                </div>
                <div className="actions">
                  <button
                    type="button"
                    className="primary"
                    onClick={() => {
                      beginAction();
                      decisionMutation.mutate('accept');
                    }}
                    disabled={busy || !actor.trim() || !criterion}
                  >
                    {decisionMutation.isPending ? 'Accepting…' : 'Accept and run'}
                  </button>
                  <button
                    type="button"
                    className="secondary"
                    onClick={() => {
                      beginAction();
                      decisionMutation.mutate('dismiss');
                    }}
                    disabled={busy || !actor.trim()}
                  >
                    Dismiss (skip)
                  </button>
                </div>
              </>
            )}

            {run.state === 'repair_required' && (
              <>
                <h2 id="action-heading">Review message fix</h2>
                <p>
                  Review the constrained formatting correction for the rejected Discord message. Only optional
                  text is shortened; the destination, verified Linear link, and source marker stay intact.
                </p>
                {verifiedLinearReceipt && (
                  <p className="receipt-line">
                    <ReceiptLink
                      providerId={verifiedLinearReceipt.provider_id ?? 'unknown'}
                      providerUrl={verifiedLinearReceipt.provider_url}
                      label="Preserved verified task"
                    />
                  </p>
                )}
                <p className="subtle small">
                  Approved destination channel:{' '}
                  <code>#{discordStep?.destination_alias ?? 'bugs'}</code>. Skipped operations: Linear create
                  (already verified) will not run again; no other provider operation is repeated.
                </p>
                {!pendingRepair ? (
                  <div className="actions">
                    <button
                      type="button"
                      className="primary"
                      onClick={() => {
                        beginAction();
                        repairMutation.mutate();
                      }}
                      disabled={busy}
                    >
                      {repairMutation.isPending ? 'Preparing repair…' : 'Preview repair'}
                    </button>
                  </div>
                ) : (
                  <div className="stack">
                    <p>{pendingRepair.explanation}</p>
                    <div className="diff-grid">
                      <div>
                        <h3>Before</h3>
                        <pre className="wrap message-preview">{pendingRepair.before.content}</pre>
                      </div>
                      <div>
                        <h3>After</h3>
                        <pre className="wrap message-preview">{pendingRepair.after.content}</pre>
                      </div>
                    </div>
                    <div>
                      <h3>Unified diff</h3>
                      <pre className="diff-lines wrap">{pendingRepair.diff.join('\n')}</pre>
                    </div>
                    <p className="mono wrap small">Patch hash: {pendingRepair.patch_hash}</p>
                    <p className="subtle small">
                      Repair type: <code>{pendingRepair.repair_type}</code> · generated by{' '}
                      <code>{pendingRepair.generated_by}</code> · zero writes performed
                    </p>
                    <div className="field">
                      <label htmlFor="run-actor">Operator name</label>
                      <input
                        id="run-actor"
                        type="text"
                        value={actor}
                        onChange={(event) => setActor(event.target.value)}
                        autoComplete="off"
                      />
                    </div>
                    {!verifiedLinearReceipt && (
                      <p className="notice warning" role="note">
                        Resume is disabled because no verified Linear task record ID is available. Approving a
                        resend without a verified earlier receipt is not allowed; reconcile instead.
                      </p>
                    )}
                    <div className="actions">
                      <button
                        type="button"
                        className="primary"
                        onClick={() => {
                          beginAction();
                          resumeMutation.mutate();
                        }}
                        disabled={busy || !actor.trim() || !verifiedLinearReceipt}
                      >
                        {resumeMutation.isPending ? 'Resuming…' : 'Resume Discord only'}
                      </button>
                    </div>
                  </div>
                )}
              </>
            )}

            {run.state === 'auth_blocked' && (
              <>
                <h2 id="action-heading">Auth blocked</h2>
                <p>
                  A provider denied access to the configured destination. Recheck the configured test connection,
                  restore authorization, then resume. Verified receipts are preserved.
                </p>
                <div className="actions">
                  <button
                    type="button"
                    className="secondary"
                    onClick={() => {
                      beginAction();
                      checkMutation.mutate();
                    }}
                    disabled={checkMutation.isPending || busy}
                  >
                    {checkMutation.isPending ? 'Checking…' : 'Recheck connection'}
                  </button>
                </div>
                {checkSummary && (
                  <ul className="check-summary">
                    {checkSummary.providers.map((row) => (
                      <li key={row.operation} className="row-between">
                        <span className="small">
                          {row.label ?? row.operation}{' '}
                          <TransportBadge transport={row.transport} />
                        </span>
                        <CapabilityStatusBadge status={row.status} />
                      </li>
                    ))}
                  </ul>
                )}
                <div className="field">
                  <label htmlFor="run-actor">Operator name</label>
                  <input
                    id="run-actor"
                    type="text"
                    value={actor}
                    onChange={(event) => setActor(event.target.value)}
                    autoComplete="off"
                  />
                </div>
                <div className="actions">
                  <button
                    type="button"
                    className="primary"
                    onClick={() => {
                      beginAction();
                      resumeMutation.mutate();
                    }}
                    disabled={busy || !actor.trim()}
                  >
                    {resumeMutation.isPending ? 'Resuming…' : 'Resume after reconnect'}
                  </button>
                </div>
              </>
            )}

            {run.state === 'reconcile' && (
              <>
                <h2 id="action-heading">Reconcile unknown outcome</h2>
                <p>
                  Discord may have posted the message. Check the channel first. Verify an existing provider record
                  ID below; reconciliation only reads the record and never repeats the provider write.
                </p>
                {run.reconcile_candidates.length > 0 && (
                  <div className="stack-tight">
                    <p className="label">Labeled fixture candidates</p>
                    <div className="chip-row">
                      {run.reconcile_candidates.map((candidate) => (
                        <button
                          key={candidate.id}
                          type="button"
                          className="secondary small"
                          onClick={() => setCandidateId(candidate.id)}
                        >
                          Use {candidate.id}
                        </button>
                      ))}
                    </div>
                  </div>
                )}
                <div className="field">
                  <label htmlFor="candidate-id">Candidate message or issue ID</label>
                  <input
                    id="candidate-id"
                    type="text"
                    value={candidateId}
                    onChange={(event) => setCandidateId(event.target.value)}
                    placeholder="Provider record ID observed in the destination account"
                  />
                </div>
                <div className="field">
                  <label htmlFor="run-actor">Operator name</label>
                  <input
                    id="run-actor"
                    type="text"
                    value={actor}
                    onChange={(event) => setActor(event.target.value)}
                    autoComplete="off"
                  />
                </div>
                <div className="actions">
                  <button
                    type="button"
                    className="primary"
                    onClick={() => {
                      beginAction();
                      reconcileMutation.mutate();
                    }}
                    disabled={busy || !actor.trim() || !candidateId.trim()}
                  >
                    {reconcileMutation.isPending ? 'Verifying…' : 'Verify and link'}
                  </button>
                </div>
              </>
            )}

            {run.state === 'retry_wait' && (
              <>
                <h2 id="action-heading">Safe retry due</h2>
                <p>
                  Discord asked us to wait. Your task is saved. The worker will retry at the scheduled time
                  without creating another Linear issue.
                </p>
                <dl className="meta-grid">
                  <div>
                    <dt>Next attempt</dt>
                    <dd>{formatTime(run.next_attempt_at ?? discordStep?.next_attempt_at)}</dd>
                  </div>
                  <div>
                    <dt>Safe error code</dt>
                    <dd>
                      <code>{run.error_code ?? 'rate_limited'}</code>
                    </dd>
                  </div>
                  <div>
                    <dt>Discord attempts</dt>
                    <dd>{discordStep?.attempts ?? 0}</dd>
                  </div>
                  <div>
                    <dt>Preserved task</dt>
                    <dd>
                      {verifiedLinearReceipt?.provider_id ? (
                        <ReceiptLink
                          providerId={verifiedLinearReceipt.provider_id}
                          providerUrl={verifiedLinearReceipt.provider_url}
                        />
                      ) : (
                        'Not verified yet'
                      )}
                    </dd>
                  </div>
                </dl>
                <div className="actions">
                  <button
                    type="button"
                    className="secondary"
                    onClick={() => void runQuery.refetch()}
                    disabled={runQuery.isFetching}
                  >
                    {runQuery.isFetching ? 'Refreshing…' : 'View next attempt'}
                  </button>
                </div>
              </>
            )}

            {run.state === 'completed' && (
              <>
                <h2 id="action-heading">Completed</h2>
                <p>Task and notification verified by read-back.</p>
                <ul className="receipt-list">
                  {linearStep?.receipt?.provider_id && (
                    <li>
                      <ReceiptLink
                        providerId={linearStep?.receipt?.provider_id ?? ''}
                        providerUrl={linearStep?.receipt?.provider_url ?? null}
                        label="Linear task"
                      />
                    </li>
                  )}
                  {discordStep?.receipt?.provider_id && (
                    <li>
                      <ReceiptLink
                        providerId={discordStep?.receipt?.provider_id ?? ''}
                        providerUrl={discordStep?.receipt?.provider_url ?? null}
                        label="Discord message"
                      />
                    </li>
                  )}
                </ul>
                {verifiedLinearReceipt?.provider_url && isSafeHttpUrl(verifiedLinearReceipt.provider_url) && (
                  <div className="actions">
                    <a
                      className="button primary"
                      href={verifiedLinearReceipt.provider_url}
                      target="_blank"
                      rel="noreferrer"
                    >
                      Open task <ExternalLink size={15} aria-hidden="true" />
                    </a>
                  </div>
                )}
              </>
            )}

            {run.state === 'skipped' && (
              <>
                <h2 id="action-heading">Inspect decision</h2>
                <p>The report did not qualify under the enabled criteria, so no external writes were performed.</p>
                {run.decision?.evidence && (
                  <blockquote className="evidence-quote">{run.decision.evidence}</blockquote>
                )}
                {run.decision?.explanation && <p>{run.decision.explanation}</p>}
                <p className="subtle small">
                  Verdict: {decisionLabel(run.decision?.decision)}
                  {run.review_resolution ? ` (${run.review_resolution})` : ''}
                </p>
              </>
            )}

            {run.state === 'failed' && (
              <>
                <h2 id="action-heading">Retry limit reached</h2>
                <p>
                  No automatic retries remain for this run. Inspect the safe error code and step timeline before
                  choosing an operator action; no blind resend is issued.
                </p>
                {run.error_code && (
                  <p className="error-line">
                    Safe error code: <code>{run.error_code}</code>
                  </p>
                )}
                {run.error_detail && <p className="wrap small">{run.error_detail}</p>}
                <div className="actions">
                  <button
                    type="button"
                    className="secondary"
                    onClick={() => void runQuery.refetch()}
                    disabled={runQuery.isFetching}
                  >
                    Refresh run
                  </button>
                </div>
              </>
            )}

            {run.state === 'paused' && (
              <>
                <h2 id="action-heading">Workflow paused</h2>
                <p>
                  Pending work is held at a safe boundary until the workflow is resumed. Verified receipts and
                  history are preserved.
                </p>
                <div className="field">
                  <label htmlFor="run-actor">Operator name</label>
                  <input
                    id="run-actor"
                    type="text"
                    value={actor}
                    onChange={(event) => setActor(event.target.value)}
                    autoComplete="off"
                  />
                </div>
                <div className="actions">
                  <button
                    type="button"
                    className="primary"
                    onClick={() => {
                      beginAction();
                      resumeWorkflowMutation.mutate();
                    }}
                    disabled={busy || !actor.trim()}
                  >
                    {resumeWorkflowMutation.isPending ? 'Resuming…' : 'Resume workflow'}
                  </button>
                </div>
              </>
            )}

            {(run.state === 'queued' || run.state === 'running') && (
              <>
                <h2 id="action-heading">In progress</h2>
                <p>
                  The durable worker is processing this run. This page refreshes automatically while the run is
                  active.
                </p>
                <div className="actions">
                  <button
                    type="button"
                    className="secondary"
                    onClick={() => void runQuery.refetch()}
                    disabled={runQuery.isFetching}
                  >
                    {runQuery.isFetching ? 'Refreshing…' : 'Refresh run'}
                  </button>
                </div>
              </>
            )}

            <p className="subtle small">
              Workspace: {session.workspace} · synthetic faults are labeled exactly as injected.
            </p>
          </section>

          {run.repairs.length > 0 && (
            <section className="panel stack" aria-labelledby="repair-history-heading">
              <h2 id="repair-history-heading">Repair history</h2>
              <ul className="recent-list">
                {run.repairs.map((repair) => (
                  <li key={repair.id} className="recent-item">
                    <div>
                      <p className="small">
                        <strong>{repair.repair_type}</strong>{' '}
                        <span className="badge badge-neutral">{repair.outcome}</span>
                      </p>
                      <p className="subtle small">
                        {formatTime(repair.created_at)}
                        {repair.approved_by ? ` · approved by ${repair.approved_by}` : ''}
                      </p>
                      <p className="mono small wrap">Patch hash: {repair.patch_hash}</p>
                    </div>
                  </li>
                ))}
              </ul>
            </section>
          )}
        </aside>
      </div>
    </div>
  );
}
