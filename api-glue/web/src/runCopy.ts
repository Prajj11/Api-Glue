export function runNarrative(
  state: string,
  options: { taskId?: string | null; hasVerifiedTask?: boolean } = {},
): string {
  const taskId = options.taskId;
  switch (state) {
    case 'review':
      return 'The report is ambiguous under the enabled criteria. Review the evidence before any write.';
    case 'repair_required':
      if (taskId) return `Linear ${taskId} exists. Discord rejected the message.`;
      if (options.hasVerifiedTask) {
        return 'A verified Linear task is preserved. Discord rejected the message.';
      }
      return 'Discord rejected the message. The Linear task is not verified.';
    case 'retry_wait':
      return 'Discord asked us to wait. Your task is saved.';
    case 'reconcile':
      return 'Discord may have posted the message. Check the channel first.';
    case 'auth_blocked':
      return 'A provider denied access. Recheck the connection before resuming.';
    case 'completed':
      return 'Task and notification verified.';
    case 'skipped':
      return 'The report did not qualify under the enabled criteria. No external writes were performed.';
    case 'failed':
      return 'Retry limit reached. Inspect the step errors before choosing an operator action.';
    case 'paused':
      return 'Workflow is paused. Pending work is held at a safe boundary; verified receipts are preserved.';
    case 'queued':
      return 'Queued for the worker. Refresh to see progress.';
    case 'running':
      return 'The worker is processing this run. Refresh to see progress.';
    default:
      return 'Inspect the timeline for the current state and available actions.';
  }
}
