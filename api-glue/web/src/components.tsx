import { useEffect, useId, useRef, type ReactNode } from 'react';
import { X } from 'lucide-react';
import { ApiError } from './api';

export const CRITERION_LABELS: Record<string, string> = {
  permanent_data_loss: 'Saved records lost',
  complete_outage: 'Complete outage',
};

export function criterionLabel(value: string | null | undefined): string {
  if (!value) return 'None';
  return CRITERION_LABELS[value] ?? value.replaceAll('_', ' ');
}

export function operationLabel(operation: string): string {
  if (operation === 'linear_create') return 'Linear / create issue';
  if (operation === 'discord_send') return 'Discord / post task link';
  return operation;
}

export function decisionLabel(decision: string | null | undefined): string {
  if (decision === 'qualify') return 'Qualify';
  if (decision === 'review') return 'Needs review';
  if (decision === 'skip') return 'Skip';
  return decision ? decision : 'No verdict yet';
}

export function pendingActionLabel(state: string): string {
  switch (state) {
    case 'review':
      return 'Review evidence';
    case 'repair_required':
      return 'Review message fix';
    case 'retry_wait':
      return 'View next attempt';
    case 'reconcile':
      return 'Reconcile';
    case 'auth_blocked':
      return 'Recheck connection';
    case 'completed':
      return 'Open task';
    case 'skipped':
      return 'Inspect decision';
    case 'failed':
      return 'Operator action required';
    case 'paused':
      return 'Workflow paused';
    case 'queued':
      return 'Queued for worker';
    case 'running':
      return 'In progress';
    default:
      return 'Inspect run';
  }
}

const STATE_LABELS: Record<string, string> = {
  queued: 'Queued',
  running: 'Running',
  review: 'Review',
  retry_wait: 'Safe retry due',
  auth_blocked: 'Auth blocked',
  repair_required: 'Partial failure',
  reconcile: 'Unknown outcome',
  paused: 'Paused',
  skipped: 'Skipped',
  completed: 'Completed',
  failed: 'Failed',
  pending: 'Pending',
  in_flight: 'In flight',
  received: 'Received',
  verified: 'Verified',
  blocked: 'Blocked',
  unknown: 'Unknown',
};

const STATE_TONES: Record<string, string> = {
  completed: 'success',
  verified: 'success',
  review: 'warning',
  retry_wait: 'warning',
  auth_blocked: 'warning',
  repair_required: 'warning',
  reconcile: 'warning',
  blocked: 'warning',
  unknown: 'warning',
  failed: 'danger',
  skipped: 'neutral',
  paused: 'neutral',
  pending: 'neutral',
  in_flight: 'info',
  received: 'info',
  queued: 'info',
  running: 'info',
};

export function RunStateBadge({ state }: { state: string }) {
  const label = STATE_LABELS[state] ?? state.replaceAll('_', ' ');
  const tone = STATE_TONES[state] ?? 'neutral';
  return <span className={`badge badge-${tone}`}>{label}</span>;
}

export function TransportBadge({ transport }: { transport: string }) {
  return <span className="badge transport-badge">Transport: {transport}</span>;
}

const CAPABILITY_LABELS: Record<string, string> = {
  fixture_only: 'Fixture only',
  probe_passed: 'Probe passed',
  configured_untested: 'Configured, untested',
  not_configured: 'Disconnected',
  permission_missing: 'Permission missing',
  auth_blocked: 'Auth blocked',
  unsupported: 'Unsupported',
  unavailable: 'Unavailable',
  available: 'Available',
  read_tested: 'Read tested',
  write_tested: 'Write tested',
  verified: 'Verified',
  unknown: 'Unknown',
};

const CAPABILITY_TONES: Record<string, string> = {
  probe_passed: 'success',
  verified: 'success',
  fixture_only: 'warning',
  configured_untested: 'warning',
  permission_missing: 'warning',
  auth_blocked: 'danger',
  unsupported: 'danger',
  unavailable: 'danger',
  not_configured: 'neutral',
  unknown: 'neutral',
};

export function capabilityStatusLabel(status: string): string {
  return CAPABILITY_LABELS[status] ?? status.replaceAll('_', ' ');
}

export function CapabilityStatusBadge({ status }: { status: string }) {
  const tone = CAPABILITY_TONES[status] ?? 'neutral';
  return <span className={`badge badge-${tone}`}>{capabilityStatusLabel(status)}</span>;
}

export function formatTime(value: string | null | undefined): string {
  if (!value) return '—';
  const parsed = new Date(value);
  if (Number.isNaN(parsed.getTime())) return value;
  return `${parsed.toISOString().slice(0, 19).replace('T', ' ')} UTC`;
}

export function ErrorNote({ error }: { error: unknown }) {
  if (!error) return null;
  const apiError = error instanceof ApiError ? error : null;
  const message = apiError?.message ?? (error instanceof Error ? error.message : 'Something went wrong.');
  const code = apiError?.code;
  const suggested = apiError?.suggestedAction;
  const allowed = apiError?.details.allowed;
  const missing = apiError?.details.missing;
  const correlationId = apiError?.correlationId;

  return (
    <div className="error-note" role="alert">
      {code && <p className="error-code">Error: {code}</p>}
      <p>{message}</p>
      {suggested && <p className="error-next">Next step: {suggested}</p>}
      {missing && missing.length > 0 && (
        <p className="error-next">Missing: {missing.join(', ')}</p>
      )}
      {allowed && allowed.length > 0 && (
        <div className="allowed-options">
          <p className="error-next">Allowed choices:</p>
          <ul>
            {allowed.map((item) => (
              <li key={item}>
                <code>{item}</code>
              </li>
            ))}
          </ul>
        </div>
      )}
      {correlationId && <p className="subtle mono small">Correlation ID: {correlationId}</p>}
    </div>
  );
}

export function EmptyState({ title, children }: { title: string; children?: ReactNode }) {
  return (
    <div className="empty-state">
      <p className="empty-title">{title}</p>
      {children && <div className="subtle">{children}</div>}
    </div>
  );
}

interface ModalProps {
  open: boolean;
  title: string;
  onClose: () => void;
  children: ReactNode;
  footer?: ReactNode;
  variant?: 'center' | 'drawer';
}

export function Modal({ open, title, onClose, children, footer, variant = 'center' }: ModalProps) {
  const titleId = useId();
  const dialogRef = useRef<HTMLDivElement>(null);
  const onCloseRef = useRef(onClose);
  useEffect(() => {
    onCloseRef.current = onClose;
  });

  useEffect(() => {
    if (!open) return;
    const previouslyFocused = document.activeElement instanceof HTMLElement ? document.activeElement : null;

    function focusableItems(): HTMLElement[] {
      const dialog = dialogRef.current;
      if (!dialog) return [];
      const selector =
        'button:not([disabled]), [href], input:not([disabled]), select:not([disabled]), textarea:not([disabled]), [tabindex]:not([tabindex="-1"])';
      return Array.from(dialog.querySelectorAll<HTMLElement>(selector)).filter(
        (element) => !element.hasAttribute('aria-hidden') && element.getAttribute('aria-hidden') !== 'true',
      );
    }

    const initial = focusableItems()[0] ?? dialogRef.current;
    initial?.focus();

    function onKeyDown(event: KeyboardEvent) {
      if (event.key === 'Escape') {
        event.preventDefault();
        onCloseRef.current();
        return;
      }
      if (event.key !== 'Tab') return;
      const items = focusableItems();
      if (items.length === 0) {
        event.preventDefault();
        dialogRef.current?.focus();
        return;
      }
      const currentIndex = items.indexOf(document.activeElement as HTMLElement);
      if (event.shiftKey) {
        if (currentIndex <= 0) {
          event.preventDefault();
          items[items.length - 1]?.focus();
        }
      } else if (currentIndex === -1 || currentIndex === items.length - 1) {
        event.preventDefault();
        items[0]?.focus();
      }
    }

    document.addEventListener('keydown', onKeyDown);
    return () => {
      document.removeEventListener('keydown', onKeyDown);
      if (previouslyFocused && document.contains(previouslyFocused)) {
        previouslyFocused.focus();
      }
    };
  }, [open]);

  if (!open) return null;

  return (
    <div
      className={`modal-backdrop modal-${variant}`}
      onMouseDown={(event) => {
        if (event.target === event.currentTarget) onClose();
      }}
    >
      <div
        className={`modal-panel modal-panel-${variant}`}
        role="dialog"
        aria-modal="true"
        aria-labelledby={titleId}
        ref={dialogRef}
        tabIndex={-1}
      >
        <div className="modal-header">
          <h2 id={titleId}>{title}</h2>
          <button type="button" className="icon-button" onClick={onClose} aria-label="Close dialog">
            <X size={18} aria-hidden="true" />
          </button>
        </div>
        <div className="modal-body">{children}</div>
        {footer && <div className="modal-footer">{footer}</div>}
      </div>
    </div>
  );
}
