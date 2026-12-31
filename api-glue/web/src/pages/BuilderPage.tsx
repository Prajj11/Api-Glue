import { useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { Download, Play, RefreshCw, ShieldCheck } from 'lucide-react';
import { downloadPlanExport, apiRequest } from '../api';
import { useAnnounce } from '../announce';
import {
  CRITERION_LABELS,
  EmptyState,
  ErrorNote,
  Modal,
  TransportBadge,
  criterionLabel,
  decisionLabel,
  formatTime,
  operationLabel,
} from '../components';
import { useSession } from '../session';
import type {
  ActionMessageResponse,
  ActivateResponse,
  IntegrationItem,
  IntegrationsResponse,
  PlanResponse,
  PreviewCore,
  PreviewResponse,
  WorkflowPlan,
} from '../types';

const EXAMPLE_PROMPT =
  'When a newly opened GitHub issue reports permanent data loss or a complete outage, create a Linear issue for the Engineering team and post its link in #bugs on Discord. Send ambiguous reports to review.';

const EXAMPLE_TITLE = 'Saving removes every line permanently';
const EXAMPLE_BODY = 'After saving, every invoice line disappears permanently for all staff.';

const DISCORD_FIELD_LABELS: Record<string, string> = {
  title: 'issue title',
  task_url: 'verified Linear task URL',
  marker: 'stable source marker',
  issue_number: 'GitHub issue number',
};

const TEMPLATE_FIELD_LABELS: Record<string, string> = {
  number: 'GitHub issue number',
  title: 'issue title',
  repo_alias: 'repository alias',
};

function hydratePreview(item: PlanResponse): PreviewResponse | null {
  if (!item.preview) return null;
  return {
    ...item.preview,
    plan_id: item.id,
    plan_hash: item.plan_hash,
    workspace: item.workspace,
    mode: item.mode,
  };
}

function templatePlaceholders(template: string): string[] {
  const matches = template.matchAll(/\{([a-zA-Z_]+)\}/g);
  return Array.from(new Set(Array.from(matches, (match) => match[1]))).filter(Boolean);
}

function renderTitleTemplate(template: string, title: string, issueNumber: number, repoAlias: string): string {
  return template
    .replaceAll('{number}', String(issueNumber))
    .replaceAll('{title}', title)
    .replaceAll('{repo_alias}', repoAlias)
    .replace(/\s+/g, ' ')
    .trim();
}

function sameCriteria(left: string[], right: string[]): boolean {
  return [...left].sort().join(',') === [...right].sort().join(',');
}

function PlanSequence({ plan }: { plan: WorkflowPlan }) {
  const linear = plan.steps.find((step) => step.operation === 'linear_create');
  const discord = plan.steps.find((step) => step.operation === 'discord_send');
  const linearTemplate = linear?.title_template || '[GitHub #{number}] {title}';
  const placeholders = templatePlaceholders(linearTemplate);
  const discordInclude = discord?.include ?? [];
  const leavingFields: string[] = [];
  if (linear) {
    leavingFields.push(
      `Linear issue title from template "${linearTemplate}"${
        placeholders.length
          ? ` (${placeholders.map((field) => TEMPLATE_FIELD_LABELS[field] ?? field).join(', ')})`
          : ''
      }`,
    );
    leavingFields.push('GitHub issue link and stable source marker in the Linear description');
  }
  if (discord) {
    leavingFields.push(
      `Discord message fields: ${
        discordInclude.length
          ? discordInclude.map((field) => DISCORD_FIELD_LABELS[field] ?? field).join(', ')
          : 'none configured'
      }`,
    );
  }

  return (
    <div className="stack">
      <ol className="sequence" aria-label="Workflow sequence">
        <li>
          <span className="sequence-index" aria-hidden="true">
            1
          </span>
          <div>
            <h3>GitHub / issue opened</h3>
            <p className="subtle">
              Trigger <code>issues.opened</code> for repository alias <code>{plan.source.repo_alias}</code>.
              Signatures are verified against the raw payload before queueing; close, edit, and comment events
              are ignored.
            </p>
          </div>
        </li>
        <li>
          <span className="sequence-index" aria-hidden="true">
            2
          </span>
          <div>
            <h3>Evaluate impact</h3>
            <ul className="criteria-list">
              {plan.criteria.map((criterion) => (
                <li key={criterion}>
                  <span className="check-mark" aria-hidden="true">
                    ✓
                  </span>
                  {criterionLabel(criterion)} <code>{criterion}</code>
                </li>
              ))}
            </ul>
            <p className="subtle">
              Ambiguous reports route to operator review. Other impact is not enabled and produces no automatic
              writes.
            </p>
          </div>
        </li>
        {linear && (
          <li>
            <span className="sequence-index" aria-hidden="true">
              3
            </span>
            <div>
              <h3>{operationLabel(linear.operation)}</h3>
              <p className="subtle">
                Destination team: <strong>{linear.team_alias}</strong> <code>{linear.team_alias}</code>. Title
                template <code>{linearTemplate}</code>. Description carries the GitHub link and stable source
                marker.
              </p>
            </div>
          </li>
        )}
        {discord && (
          <li>
            <span className="sequence-index" aria-hidden="true">
              {linear ? 4 : 3}
            </span>
            <div>
              <h3>{operationLabel(discord.operation)}</h3>
              <p className="subtle">
                Destination channel: <strong>#{discord.channel_alias}</strong>{' '}
                <code>{discord.channel_alias}</code>. Depends on <code>{discord.depends_on ?? 'task'}</code>; the
                message is built only after the Linear issue is read back and verified.
              </p>
              <p className="subtle">
                Included fields:{' '}
                {discordInclude.length
                  ? discordInclude.map((field) => (
                      <span key={field} className="chip">
                        {DISCORD_FIELD_LABELS[field] ?? field}
                      </span>
                    ))
                  : 'none configured'}
              </p>
            </div>
          </li>
        )}
      </ol>
      <div className="fields-box">
        <h3>Fields leaving the repository</h3>
        <ul>
          {leavingFields.map((field) => (
            <li key={field}>{field}</li>
          ))}
        </ul>
        <p className="subtle small">
          Provider tokens, webhook URLs, and credentials never leave the local server and are never sent to the
          planner model.
        </p>
      </div>
    </div>
  );
}

function ProposedRecords({
  plan,
  preview,
}: {
  plan: WorkflowPlan;
  preview: PreviewCore;
}) {
  const linear = plan.steps.find((step) => step.operation === 'linear_create');
  const discord = plan.steps.find((step) => step.operation === 'discord_send');
  const template = linear?.title_template || '[GitHub #{number}] {title}';
  const proposedTitle = renderTitleTemplate(
    template,
    preview.synthetic_issue.title,
    preview.synthetic_issue.issue_number,
    plan.source.repo_alias,
  );
  const include = discord?.include ?? ['title', 'task_url', 'marker'];
  const messageLines: string[] = [];
  if (include.includes('title')) messageLines.push(proposedTitle);
  if (include.includes('issue_number')) {
    messageLines.push(`GitHub issue #${preview.synthetic_issue.issue_number}`);
  }
  if (include.includes('task_url')) {
    messageLines.push('Linear task: {{task_url}} — placeholder filled only after the Linear issue is read back and verified');
  }
  if (include.includes('marker')) {
    messageLines.push('Marker: stable source marker (added from the verified issue identity)');
  }

  return (
    <div className="proposed-grid">
      <div className="proposed-card">
        <h3>Proposed Linear task</h3>
        <p className="mono wrap">{proposedTitle}</p>
        <p className="subtle small">
          Destination: {linear?.team_alias ?? 'engineering'} · Description includes the GitHub issue link and
          stable source marker.
        </p>
      </div>
      <div className="proposed-card">
        <h3>Proposed Discord message</h3>
        <pre className="message-preview wrap">{messageLines.join('\n')}</pre>
        <p className="subtle small">Destination: #{discord?.channel_alias ?? 'bugs'}</p>
      </div>
    </div>
  );
}

function PreviewDetails({
  plan,
  preview,
}: {
  plan: WorkflowPlan;
  preview: PreviewResponse;
}) {
  return (
    <div className="stack preview-details" aria-label="Dry test result">
      <div className="preview-heading">
        <h3>Evidence and expected writes</h3>
        <div className="badge-row">
          <span
            className={`badge ${
              preview.decision === 'qualify'
                ? 'badge-success'
                : preview.decision === 'review'
                  ? 'badge-warning'
                  : 'badge-neutral'
            }`}
          >
            {decisionLabel(preview.decision)}
          </span>
          <span className="badge badge-success">{preview.writes_performed} provider writes</span>
        </div>
      </div>
      <div>
        <p className="label">Matched evidence phrase</p>
        {preview.evidence ? (
          <blockquote className="evidence-quote">{preview.evidence}</blockquote>
        ) : (
          <p className="subtle">No qualifying evidence phrase was found in the synthetic example.</p>
        )}
        <p className="subtle">
          Criterion: <strong>{criterionLabel(preview.criterion)}</strong>
          {preview.criterion ? <code> {preview.criterion}</code> : null}
        </p>
        <p>{preview.explanation}</p>
      </div>
      <div>
        <p className="label">Projected writes for a qualifying issue</p>
        {preview.projected_steps.length === 0 ? (
          <p className="subtle">
            No writes are projected for this example. The workflow only writes after a qualifying verdict or an
            accepted operator review.
          </p>
        ) : (
          <ul className="projected-list">
            {preview.projected_steps.map((step) => (
              <li key={step.step_key} className="projected-step">
                <div className="row-between">
                  <strong>{operationLabel(step.operation)}</strong>
                  <TransportBadge transport={step.transport} />
                </div>
                <p className="subtle">
                  Destination alias: <code>{step.destination_alias}</code>
                </p>
                <p>{step.projected_effect}</p>
                <p className="subtle small">
                  Allowed fields:{' '}
                  {step.allowed_fields.map((field) => (
                    <span key={field} className="chip">
                      {field}
                    </span>
                  ))}
                </p>
              </li>
            ))}
          </ul>
        )}
      </div>
      <ProposedRecords plan={plan} preview={preview} />
      {preview.warnings.length > 0 && (
        <ul className="warning-list">
          {preview.warnings.map((warning) => (
            <li key={warning}>{warning}</li>
          ))}
        </ul>
      )}
      <p className="subtle small">
        Evaluated {formatTime(preview.evaluated_at)} · Model mode: {preview.model_mode} · Synthetic example:{' '}
        {preview.synthetic_issue.title}
      </p>
    </div>
  );
}

export function BuilderPage() {
  const session = useSession();
  const announce = useAnnounce();
  const queryClient = useQueryClient();

  const [prompt, setPrompt] = useState('');
  const [selectedCriteria, setSelectedCriteria] = useState<string[]>([
    'permanent_data_loss',
    'complete_outage',
  ]);
  const [plan, setPlan] = useState<PlanResponse | null>(null);
  const [preview, setPreview] = useState<PreviewResponse | null>(null);
  const [promptDirty, setPromptDirty] = useState(false);
  const [criteriaDirty, setCriteriaDirty] = useState(false);
  const [exampleTitle, setExampleTitle] = useState(EXAMPLE_TITLE);
  const [exampleBody, setExampleBody] = useState(EXAMPLE_BODY);
  const [actor, setActor] = useState('operator');
  const [dialogOpen, setDialogOpen] = useState(false);
  const [activationResult, setActivationResult] = useState<ActivateResponse | null>(null);
  const [error, setError] = useState<unknown>(null);
  const [exportError, setExportError] = useState<unknown>(null);
  const [workflowError, setWorkflowError] = useState<unknown>(null);
  const [localMessage, setLocalMessage] = useState<string | null>(null);
  const [workflowMessage, setWorkflowMessage] = useState<string | null>(null);
  const [exporting, setExporting] = useState(false);

  const draftDirty = promptDirty || criteriaDirty;

  const integrationsQuery = useQuery({
    queryKey: ['integrations'],
    queryFn: () => apiRequest<IntegrationsResponse>('/api/integrations'),
  });
  const items: IntegrationItem[] = integrationsQuery.data?.items ?? [];
  const activeWorkflow = items.find((item) => item.active) ?? null;
  const pausedWorkflow = items.find((item) => item.paused) ?? null;
  const managedWorkflow = activeWorkflow ?? pausedWorkflow;

  const generateMutation = useMutation({
    mutationFn: () =>
      apiRequest<PlanResponse>('/api/plans', {
        method: 'POST',
        body: { prompt, criteria: selectedCriteria },
      }),
    onSuccess: (data) => {
      setPlan(data);
      setPreview(null);
      setPromptDirty(false);
      setCriteriaDirty(false);
      setActivationResult(null);
      setError(null);
      setExportError(null);
      setLocalMessage(null);
      announce('Plan draft generated. Review the sequence, then run a dry test with zero writes.');
      void queryClient.invalidateQueries({ queryKey: ['integrations'] });
    },
    onError: (err) => {
      setError(err);
      setLocalMessage(null);
      announce('Plan generation failed. Your prompt was preserved.');
    },
  });

  const previewMutation = useMutation({
    mutationFn: () => {
      if (!plan) throw new Error('No plan draft is loaded.');
      return apiRequest<PreviewResponse>(`/api/plans/${encodeURIComponent(plan.id)}/preview`, {
        method: 'POST',
        body: { title: exampleTitle, body: exampleBody },
      });
    },
    onSuccess: (data) => {
      setPreview(data);
      setError(null);
      setExportError(null);
      announce(`Dry test complete: ${decisionLabel(data.decision)} with zero provider writes.`);
      void queryClient.invalidateQueries({ queryKey: ['integrations'] });
    },
    onError: (err) => {
      setError(err);
      announce('Dry test failed. No provider writes were performed.');
    },
  });

  const activateMutation = useMutation({
    mutationFn: () => {
      if (!plan) throw new Error('No plan draft is loaded.');
      return apiRequest<ActivateResponse>(`/api/plans/${encodeURIComponent(plan.id)}/activate`, {
        method: 'POST',
        body: {
          plan_hash: plan.plan_hash,
          workspace: session.workspace,
          actor: actor.trim(),
        },
      });
    },
    onSuccess: (data) => {
      setDialogOpen(false);
      setActivationResult(data);
      setPlan((previous) =>
        previous
          ? {
              ...previous,
              approved: true,
              approved_at: data.approved_at,
              approval_scope: {
                workspace: data.workspace,
                mode: session.mode,
                plan_hash: data.plan_hash,
                actor: actor.trim(),
                approved_at: data.approved_at,
              },
            }
          : previous,
      );
      setError(null);
      const message = data.already_active
        ? 'This workflow version was already active. No changes were made.'
        : `Workflow version ${plan?.version ?? 1} activated in the ${data.workspace} workspace.`;
      setLocalMessage(message);
      announce(message);
      void queryClient.invalidateQueries({ queryKey: ['integrations'] });
    },
    onError: (err) => {
      setError(err);
      announce('Activation failed. The draft remains unapproved.');
    },
  });

  const pauseMutation = useMutation({
    mutationFn: (integrationId: string) =>
      apiRequest<ActionMessageResponse>(`/api/integrations/${encodeURIComponent(integrationId)}/pause`, {
        method: 'POST',
        body: { actor: actor.trim() },
      }),
    onSuccess: (data) => {
      const message = data.message ?? 'Workflow paused. Pending runs hold at the next safe boundary.';
      setWorkflowMessage(message);
      setWorkflowError(null);
      announce(message);
      void queryClient.invalidateQueries({ queryKey: ['integrations'] });
      void queryClient.invalidateQueries({ queryKey: ['runs'] });
    },
    onError: (err) => {
      setWorkflowError(err);
      announce('Pausing the workflow failed.');
    },
  });

  const resumeWorkflowMutation = useMutation({
    mutationFn: (integrationId: string) =>
      apiRequest<ActionMessageResponse>(`/api/integrations/${encodeURIComponent(integrationId)}/resume`, {
        method: 'POST',
        body: { actor: actor.trim() },
      }),
    onSuccess: (data) => {
      const message = data.message ?? 'Workflow resumed. Verified receipts are preserved.';
      setWorkflowMessage(message);
      setWorkflowError(null);
      announce(message);
      void queryClient.invalidateQueries({ queryKey: ['integrations'] });
      void queryClient.invalidateQueries({ queryKey: ['runs'] });
    },
    onError: (err) => {
      setWorkflowError(err);
      announce('Resuming the workflow failed.');
    },
  });

  const canDryTest = Boolean(plan && !draftDirty && !plan.approved);
  const canExport = Boolean(plan && preview && !draftDirty && preview.plan_id === plan.id);
  const canActivate = Boolean(canExport && plan && !plan.approved && actor.trim());

  function handlePromptChange(value: string) {
    setPrompt(value);
    if (plan) {
      const changed = value.trim() !== plan.prompt.trim();
      setPromptDirty(changed);
      if (changed) {
        setPreview(null);
        setActivationResult(null);
      }
    }
  }

  function handleCriterionToggle(value: string) {
    const next = selectedCriteria.includes(value)
      ? selectedCriteria.filter((item) => item !== value)
      : [...selectedCriteria, value];
    setSelectedCriteria(next);
    if (plan) {
      const changed = !sameCriteria(next, plan.plan.criteria);
      setCriteriaDirty(changed);
      if (changed) {
        setPreview(null);
        setActivationResult(null);
      }
    }
  }

  function handleExampleChange(setter: (value: string) => void, value: string) {
    setter(value);
    if (preview) {
      setPreview(null);
      setActivationResult(null);
    }
  }

  function openRecent(item: IntegrationItem) {
    setPlan(item);
    setPrompt(item.prompt);
    setSelectedCriteria(item.plan.criteria);
    setPromptDirty(false);
    setCriteriaDirty(false);
    setPreview(hydratePreview(item));
    setActivationResult(null);
    setError(null);
    setExportError(null);
    setLocalMessage(null);
    announce(`Opened workflow version ${item.version} from recent drafts.`);
  }

  async function handleExport() {
    if (!plan || !canExport) return;
    setExporting(true);
    setExportError(null);
    try {
      const { blob, filename } = await downloadPlanExport(plan.id);
      if (typeof URL.createObjectURL !== 'function') {
        throw new Error('File downloads are not supported in this browser session.');
      }
      const url = URL.createObjectURL(blob);
      const link = document.createElement('a');
      link.href = url;
      link.download = filename;
      link.rel = 'noopener';
      document.body.appendChild(link);
      link.click();
      link.remove();
      URL.revokeObjectURL(url);
      setLocalMessage(`Export downloaded: ${filename}`);
      announce(`Export downloaded: ${filename}`);
    } catch (err) {
      setExportError(err);
      announce('Export failed. No file was downloaded.');
    } finally {
      setExporting(false);
    }
  }

  const verificationLevel =
    session.mode === 'fixture'
      ? 'Fixture verification only — dry run performed with zero provider writes; live services were not called.'
      : 'Live workspace — activation requires passing connection checks for each configured provider.';

  return (
    <div className="page-stack">
      <div className="page-header">
        <div>
          <h1>Describe the integration</h1>
          <p className="lede">
            Turn a plain-language requirement into a reviewed, portable GitHub → Linear → Discord workflow.
          </p>
        </div>
        <div className="mode-summary panel-compact">
          <span className={`mode-pill mode-${session.mode}`}>
            {session.mode === 'fixture' ? 'Fixture mode' : 'Live mode'}
          </span>
          <span className="subtle small">Workspace: {session.workspace}</span>
          <span className="subtle small">{verificationLevel}</span>
        </div>
      </div>

      <div className="builder-grid">
        <section className="panel stack" aria-labelledby="draft-heading">
          <div>
            <h2 id="draft-heading">Draft workflow</h2>
            <p className="subtle">Prompt-driven plan with validated aliases and immutable review versions.</p>
          </div>

          <div className="field">
            <div className="row-between">
              <label htmlFor="prompt">Integration prompt</label>
              <button
                type="button"
                className="link-button small"
                onClick={() => handlePromptChange(EXAMPLE_PROMPT)}
              >
                Use example prompt
              </button>
            </div>
            <textarea
              id="prompt"
              rows={4}
              value={prompt}
              onChange={(event) => handlePromptChange(event.target.value)}
              placeholder="When a newly opened GitHub issue reports permanent data loss, create a Linear task for Engineering and post the link in #bugs on Discord."
            />
          </div>

          <fieldset className="field criteria-fieldset">
            <legend>Severity criteria</legend>
            {Object.entries(CRITERION_LABELS).map(([value, label]) => (
              <label key={value} className="checkbox-row" htmlFor={`criterion-${value}`}>
                <input
                  id={`criterion-${value}`}
                  type="checkbox"
                  checked={selectedCriteria.includes(value)}
                  onChange={() => handleCriterionToggle(value)}
                />
                <span>
                  <strong>{label}</strong> <code>{value}</code>
                </span>
              </label>
            ))}
            <p className="subtle small">
              Other impact is unsupported and always routes to operator review. Changing criteria creates a new
              immutable draft.
            </p>
          </fieldset>

          {draftDirty && plan && (
            <p className="notice warning" role="status">
              Draft changed. Generate a new plan to create an immutable version; the previous dry test and
              activation are invalidated.
            </p>
          )}

          <div className="actions">
            <button
              type="button"
              className="primary"
              onClick={() => generateMutation.mutate()}
              disabled={generateMutation.isPending}
            >
              {generateMutation.isPending ? 'Generating…' : 'Generate plan'}
            </button>
          </div>

          {error ? <ErrorNote error={error} /> : null}
          {localMessage && (
            <p className="notice success" role="status">
              {localMessage}
            </p>
          )}

          {plan && (
            <div className="draft-meta">
              <div>
                <span className="label">Draft version</span>
                <span className="mono">v{plan.version}</span>
              </div>
              <div>
                <span className="label">Plan hash</span>
                <code className="wrap">{plan.plan_hash}</code>
              </div>
              <div>
                <span className="label">Status</span>
                {plan.approved ? (
                  <span className="badge badge-success">Approved</span>
                ) : (
                  <span className="badge badge-neutral">Draft</span>
                )}
              </div>
            </div>
          )}

          {plan && (
            <div className="subpanel stack">
              <div>
                <h3>Dry test with a synthetic issue</h3>
                <p className="subtle small">
                  Run a preview example. It performs zero provider writes and records the verification evidence.
                </p>
              </div>
              <div className="field">
                <label htmlFor="example-title">Synthetic issue title</label>
                <input
                  id="example-title"
                  type="text"
                  value={exampleTitle}
                  onChange={(event) => handleExampleChange(setExampleTitle, event.target.value)}
                  disabled={plan.approved}
                />
              </div>
              <div className="field">
                <label htmlFor="example-body">Synthetic issue body</label>
                <textarea
                  id="example-body"
                  rows={2}
                  value={exampleBody}
                  onChange={(event) => handleExampleChange(setExampleBody, event.target.value)}
                  disabled={plan.approved}
                />
              </div>
              <div className="actions">
                <button
                  type="button"
                  className="secondary"
                  onClick={() => previewMutation.mutate()}
                  disabled={!canDryTest || previewMutation.isPending}
                >
                  <Play size={16} aria-hidden="true" />
                  {previewMutation.isPending ? 'Running dry test…' : 'Run dry test'}
                </button>
                <button
                  type="button"
                  className="primary"
                  onClick={() => setDialogOpen(true)}
                  disabled={!canActivate || activateMutation.isPending}
                >
                  <ShieldCheck size={16} aria-hidden="true" />
                  Review activation
                </button>
              </div>
              {plan.approved && (
                <p className="notice success" role="status">
                  This version is approved and immutable. Edit the prompt or criteria and generate a new plan to
                  change it.
                </p>
              )}
              {draftDirty && (
                <p className="subtle small">Generate a new plan to enable the dry test and activation.</p>
              )}
              {!draftDirty && plan && !preview && !plan.approved && (
                <p className="subtle small">A successful dry test is required before activation.</p>
              )}
              {activationResult && (
                <p className="notice success" role="status">
                  Activated version {plan.version} in workspace {activationResult.workspace}.
                </p>
              )}
            </div>
          )}

          {plan && (
            <div className="subpanel stack">
              <div>
                <h3>Portable Python export</h3>
                <p className="subtle small">{verificationLevel}</p>
              </div>
              <div className="actions">
                <button
                  type="button"
                  className="secondary"
                  onClick={() => void handleExport()}
                  disabled={!canExport || exporting}
                >
                  <Download size={16} aria-hidden="true" />
                  {exporting ? 'Preparing ZIP…' : 'Download Python project'}
                </button>
              </div>
              {!canExport && (
                <p className="subtle small">
                  Export unlocks after a successful dry test for the current, unedited plan.
                </p>
              )}
              {exportError ? <ErrorNote error={exportError} /> : null}
            </div>
          )}

        </section>

        <div className="stack">
          <section className="panel stack" aria-labelledby="preview-heading">
            <div>
              <h2 id="preview-heading">Workflow preview</h2>
              <p className="subtle">Readable sequence of what the approved version will do.</p>
            </div>
            {!plan ? (
              <EmptyState title="No plan draft yet">
                Describe the integration on the left and generate a plan to inspect the trigger, criteria,
                destinations, and allowed fields.
              </EmptyState>
            ) : (
              <>
                <PlanSequence plan={plan.plan} />
                <details className="json-details">
                  <summary>View plan JSON</summary>
                  <pre className="wrap">{JSON.stringify(plan.plan, null, 2)}</pre>
                </details>
              </>
            )}

            {plan && preview && <PreviewDetails plan={plan.plan} preview={preview} />}
            {plan && !preview && (
              <EmptyState title="Evidence and expected writes">
                Run a dry test with a synthetic issue to see the matched evidence phrase and the proposed task and
                Discord message. No records are created during preview.
              </EmptyState>
            )}
          </section>

          <section className="panel stack" aria-labelledby="active-workflow-heading">
            <div className="row-between">
              <h2 id="active-workflow-heading">Active workflow</h2>
              {managedWorkflow && (
                <span className={`badge ${managedWorkflow.active ? 'badge-success' : 'badge-warning'}`}>
                  {managedWorkflow.active ? 'Active' : 'Paused'}
                </span>
              )}
            </div>
            <div className="field">
              <label htmlFor="builder-actor">Operator name for actions</label>
              <input
                id="builder-actor"
                type="text"
                value={actor}
                onChange={(event) => setActor(event.target.value)}
                autoComplete="off"
              />
            </div>
            {integrationsQuery.isLoading && <p className="subtle">Loading workflows…</p>}
            {integrationsQuery.error && <ErrorNote error={integrationsQuery.error} />}
            {!integrationsQuery.isLoading && !managedWorkflow && (
              <p className="subtle">
                No active workflow yet. Preview a draft and approve it to activate the workflow.
              </p>
            )}
            {managedWorkflow && (
              <div className="stack-tight">
                <p>
                  <strong>{managedWorkflow.integration_name || `Workflow v${managedWorkflow.version}`}</strong>
                </p>
                <p className="subtle small">
                  Version {managedWorkflow.version} · plan hash{' '}
                  <code className="wrap">{managedWorkflow.plan_hash}</code>
                  {managedWorkflow.approved_at
                    ? ` · approved ${formatTime(managedWorkflow.approved_at)}`
                    : ''}
                </p>
                <div className="actions">
                  {managedWorkflow.active ? (
                    <button
                      type="button"
                      className="secondary"
                      onClick={() => pauseMutation.mutate(managedWorkflow.integration_id)}
                      disabled={pauseMutation.isPending || !actor.trim()}
                    >
                      <RefreshCw size={16} aria-hidden="true" />
                      {pauseMutation.isPending ? 'Pausing…' : 'Pause workflow'}
                    </button>
                  ) : (
                    <button
                      type="button"
                      className="primary"
                      onClick={() => resumeWorkflowMutation.mutate(managedWorkflow.integration_id)}
                      disabled={resumeWorkflowMutation.isPending || !actor.trim()}
                    >
                      <Play size={16} aria-hidden="true" />
                      {resumeWorkflowMutation.isPending ? 'Resuming…' : 'Resume workflow'}
                    </button>
                  )}
                </div>
                <p className="subtle small">
                  Pausing stops new events and holds pending runs at the next safe boundary. Verified receipts
                  are always preserved.
                </p>
              </div>
            )}
            {workflowError ? <ErrorNote error={workflowError} /> : null}
            {workflowMessage && (
              <p className="notice success" role="status">
                {workflowMessage}
              </p>
            )}
          </section>

          {items.length > 0 && (
            <section className="panel stack" aria-labelledby="recent-versions-heading">
              <h2 id="recent-versions-heading">Recent workflow versions</h2>
              <ul className="recent-list">
                {items.slice(0, 5).map((item) => (
                  <li key={item.id} className="recent-item">
                    <div>
                      <p className="small">
                        <strong>v{item.version}</strong>{' '}
                        {item.active ? (
                          <span className="badge badge-success">Active</span>
                        ) : item.paused ? (
                          <span className="badge badge-warning">Paused</span>
                        ) : item.approved ? (
                          <span className="badge badge-neutral">Approved</span>
                        ) : (
                          <span className="badge badge-neutral">Draft</span>
                        )}
                      </p>
                      <p className="subtle small clamp">{item.prompt}</p>
                    </div>
                    <button type="button" className="secondary small" onClick={() => openRecent(item)}>
                      Open
                    </button>
                  </li>
                ))}
              </ul>
            </section>
          )}
        </div>
      </div>

      <Modal
        open={dialogOpen}
        title="Review activation"
        onClose={() => setDialogOpen(false)}
        footer={
          <>
            <button type="button" className="secondary" onClick={() => setDialogOpen(false)}>
              Cancel
            </button>
            <button
              type="button"
              className="primary"
              onClick={() => activateMutation.mutate()}
              disabled={!canActivate || activateMutation.isPending}
            >
              {activateMutation.isPending ? 'Activating…' : 'Approve and activate'}
            </button>
          </>
        }
      >
        {plan && (
          <div className="stack">
            <p>
              Approving freezes this exact reviewed version. Future qualifying GitHub issues will execute the
              listed side effects automatically until you pause the workflow.
            </p>
            <dl className="meta-grid">
              <div>
                <dt>Selected mode</dt>
                <dd>
                  {session.mode === 'fixture' ? 'Fixture mode' : 'Live mode'} ({session.mode})
                </dd>
              </div>
              <div>
                <dt>Workspace</dt>
                <dd>{session.workspace}</dd>
              </div>
              <div>
                <dt>Version</dt>
                <dd>v{plan.version}</dd>
              </div>
              <div>
                <dt>Plan hash</dt>
                <dd className="mono wrap">{plan.plan_hash}</dd>
              </div>
            </dl>
            <div>
              <h3>Exact side effects</h3>
              <ol className="side-effect-list">
                <li>
                  Watch signed GitHub <code>issues.opened</code> deliveries for repository alias{' '}
                  <code>{plan.plan.source.repo_alias}</code>. Only opened issues trigger work.
                </li>
                <li>
                  For issues matching {plan.plan.criteria.map((criterion) => criterionLabel(criterion)).join(' or ')}
                  , create one Linear issue in team <strong>{plan.plan.steps[0]?.team_alias ?? 'engineering'}</strong>{' '}
                  and read it back to verify the title, team, and source marker.
                </li>
                <li>
                  Post one Discord message to channel{' '}
                  <strong>#{plan.plan.steps[1]?.channel_alias ?? 'bugs'}</strong> containing the verified Linear
                  task link and marker, then read the message back to verify it.
                </li>
                <li>Ambiguous reports wait for operator review; feature requests are skipped with zero writes.</li>
              </ol>
            </div>
            <p className="subtle small">{verificationLevel}</p>
            <div className="field">
              <label htmlFor="activation-actor">Approving operator</label>
              <input
                id="activation-actor"
                type="text"
                value={actor}
                onChange={(event) => setActor(event.target.value)}
                autoComplete="off"
              />
            </div>
            {error ? <ErrorNote error={error} /> : null}
          </div>
        )}
      </Modal>
    </div>
  );
}
