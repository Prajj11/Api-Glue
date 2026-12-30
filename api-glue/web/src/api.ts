export interface ApiErrorBody {
  code?: string;
  message?: string;
  suggested_action?: string;
  correlation_id?: string;
  allowed?: string[];
  missing?: string[];
  supported?: boolean;
  limitation?: string;
  supported_capabilities?: string[];
  fields?: { location: string; message: string; type: string }[];
  [key: string]: unknown;
}

export class ApiError extends Error {
  status: number;
  code: string;
  suggestedAction: string;
  correlationId: string | null;
  details: ApiErrorBody;

  constructor(status: number, body: ApiErrorBody, fallbackMessage = 'The request failed.') {
    super(body.message || fallbackMessage);
    this.name = 'ApiError';
    this.status = status;
    this.code = body.code || (status === 401 ? 'unauthorized' : 'request_failed');
    this.suggestedAction = body.suggested_action || '';
    this.correlationId = body.correlation_id || null;
    this.details = body;
  }
}

let authToken: string | null = null;

export function setAuthToken(token: string | null): void {
  authToken = token;
}

export function getAuthToken(): string | null {
  return authToken;
}

export interface RequestOptions {
  method?: 'GET' | 'POST';
  body?: unknown;
  /** Pass null to omit Authorization explicitly, or a string to override the session token. */
  token?: string | null;
}

async function parseError(response: Response): Promise<ApiError> {
  let body: ApiErrorBody = {};
  try {
    const contentType = response.headers.get('content-type') || '';
    if (contentType.includes('application/json')) {
      const parsed = (await response.json()) as { error?: ApiErrorBody } | ApiErrorBody;
      const candidate = (parsed as { error?: ApiErrorBody }).error ?? (parsed as ApiErrorBody);
      if (candidate && typeof candidate === 'object') {
        body = candidate;
      }
    } else {
      const text = await response.text();
      if (text) body = { message: text.slice(0, 300) };
    }
  } catch {
    body = {};
  }
  if (response.status === 401 && typeof window !== 'undefined') {
    window.dispatchEvent(new CustomEvent('api-glue-unauthorized'));
  }
  return new ApiError(response.status, body, `Request failed with HTTP ${response.status}.`);
}

export async function apiRequest<T>(path: string, options: RequestOptions = {}): Promise<T> {
  const headers: Record<string, string> = { Accept: 'application/json' };
  const token = options.token === undefined ? authToken : options.token;
  if (token) {
    headers.Authorization = `Bearer ${token}`;
  }
  let body: string | undefined;
  if (options.body !== undefined) {
    headers['Content-Type'] = 'application/json';
    body = JSON.stringify(options.body);
  }
  let response: Response;
  try {
    response = await fetch(path, { method: options.method ?? 'GET', headers, body });
  } catch {
    throw new ApiError(0, {
      code: 'network_error',
      message: 'The API server could not be reached.',
      suggested_action: 'Confirm the API is running on the configured local port and retry.',
    });
  }
  if (!response.ok) {
    throw await parseError(response);
  }
  const contentType = response.headers.get('content-type') || '';
  if (response.status === 204 || !contentType.includes('application/json')) {
    return undefined as T;
  }
  return (await response.json()) as T;
}

export interface ExportDownload {
  blob: Blob;
  filename: string;
}

export async function downloadPlanExport(planId: string): Promise<ExportDownload> {
  const headers: Record<string, string> = {};
  if (authToken) {
    headers.Authorization = `Bearer ${authToken}`;
  }
  let response: Response;
  try {
    response = await fetch(`/api/plans/${encodeURIComponent(planId)}/export`, { headers });
  } catch {
    throw new ApiError(0, {
      code: 'network_error',
      message: 'The API server could not be reached.',
      suggested_action: 'Confirm the API is running and retry the export.',
    });
  }
  if (!response.ok) {
    throw await parseError(response);
  }
  const disposition = response.headers.get('content-disposition') || '';
  const match = /filename="([^"]+)"/.exec(disposition);
  const filename = match?.[1] || `api-glue-plan-${planId}.zip`;
  const blob = await response.blob();
  return { blob, filename };
}
