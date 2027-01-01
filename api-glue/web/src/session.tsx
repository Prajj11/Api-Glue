import { createContext, useCallback, useContext, useEffect, useState, type ReactNode } from 'react';
import { ApiError, apiRequest, setAuthToken } from './api';
import type { CapabilitiesResponse, HealthResponse, LocalSessionResponse } from './types';

const TOKEN_KEY = 'api-glue.operator-token';

export type SessionStatus = 'loading' | 'ready' | 'token_required' | 'error';

export interface SessionValue {
  status: SessionStatus;
  health: HealthResponse | null;
  mode: 'fixture' | 'live';
  workspace: string;
  tokenRequiredMessage: string | null;
  bootstrapError: string | null;
  tokenError: string | null;
  submittingToken: boolean;
  submitToken: (token: string) => Promise<void>;
  lock: () => void;
  retryBootstrap: () => void;
}

const SessionContext = createContext<SessionValue | null>(null);

function readStoredToken(): string | null {
  try {
    return sessionStorage.getItem(TOKEN_KEY);
  } catch {
    return null;
  }
}

function storeToken(token: string): void {
  try {
    sessionStorage.setItem(TOKEN_KEY, token);
  } catch {
    // Session storage can be unavailable in hardened browsers; the in-memory token still works.
  }
}

function clearStoredToken(): void {
  try {
    sessionStorage.removeItem(TOKEN_KEY);
  } catch {
    // Ignore storage access failures.
  }
}

export function SessionProvider({ children }: { children: ReactNode }) {
  const [status, setStatus] = useState<SessionStatus>('loading');
  const [health, setHealth] = useState<HealthResponse | null>(null);
  const [tokenRequiredMessage, setTokenRequiredMessage] = useState<string | null>(null);
  const [bootstrapError, setBootstrapError] = useState<string | null>(null);
  const [tokenError, setTokenError] = useState<string | null>(null);
  const [submittingToken, setSubmittingToken] = useState(false);
  const [bootstrapNonce, setBootstrapNonce] = useState(0);

  useEffect(() => {
    let cancelled = false;

    async function bootstrap() {
      setStatus('loading');
      setBootstrapError(null);
      setTokenError(null);
      try {
        const healthData = await apiRequest<HealthResponse>('/health', { token: null });
        if (cancelled) return;
        setHealth(healthData);

        const stored = readStoredToken();
        if (stored) {
          setAuthToken(stored);
          setTokenRequiredMessage(null);
          setStatus('ready');
          return;
        }

        if (healthData.mode === 'fixture') {
          // Hosted fixture demos are intentionally open; local bootstrap is
          // still used when running the API on loopback.
          if (window.location.hostname !== 'localhost' && window.location.hostname !== '127.0.0.1') {
            setAuthToken(null);
            setStatus('ready');
            return;
          }
          try {
            const local = await apiRequest<LocalSessionResponse>('/api/session/local', {
              method: 'POST',
              token: null,
            });
            if (cancelled) return;
            if (local.token) {
              storeToken(local.token);
              setAuthToken(local.token);
              setTokenRequiredMessage(null);
              setStatus('ready');
              return;
            }
          } catch (err) {
            if (cancelled) return;
            if (err instanceof ApiError && err.code === 'local_bootstrap_disabled') {
              setTokenRequiredMessage(
                'An explicit OPERATOR_TOKEN is configured on the server. Enter it to continue.',
              );
            } else if (err instanceof ApiError && err.code === 'loopback_required') {
              setTokenRequiredMessage(
                'Local fixture bootstrap requires a loopback connection. Enter the operator token to continue.',
              );
            } else {
              setTokenRequiredMessage('Fixture bootstrap was unavailable. Enter the operator token to continue.');
            }
          }
        } else {
          setTokenRequiredMessage('Live mode requires the OPERATOR_TOKEN configured on the server.');
        }

        if (cancelled) return;
        setAuthToken(null);
        setStatus('token_required');
      } catch (err) {
        if (cancelled) return;
        setBootstrapError(err instanceof Error ? err.message : 'Could not reach the API server.');
        setStatus('error');
      }
    }

    void bootstrap();
    return () => {
      cancelled = true;
    };
  }, [bootstrapNonce]);

  useEffect(() => {
    function handleUnauthorized() {
      clearStoredToken();
      setAuthToken(null);
      setTokenRequiredMessage('Your operator session was rejected or expired. Enter the operator token.');
      setTokenError(null);
      setStatus('token_required');
    }
    window.addEventListener('api-glue-unauthorized', handleUnauthorized);
    return () => window.removeEventListener('api-glue-unauthorized', handleUnauthorized);
  }, []);

  const submitToken = useCallback(async (token: string) => {
    const trimmed = token.trim();
    if (!trimmed) {
      setTokenError('Enter the operator token.');
      return;
    }
    setSubmittingToken(true);
    setTokenError(null);
    try {
      await apiRequest<CapabilitiesResponse>('/api/capabilities', { token: trimmed });
      storeToken(trimmed);
      setAuthToken(trimmed);
      setTokenRequiredMessage(null);
      setStatus('ready');
    } catch (err) {
      if (err instanceof ApiError && err.status === 401) {
        setTokenError('Operator token was rejected.');
      } else {
        setTokenError(err instanceof Error ? err.message : 'Could not validate the operator token.');
      }
    } finally {
      setSubmittingToken(false);
    }
  }, []);

  const lock = useCallback(() => {
    clearStoredToken();
    setAuthToken(null);
    setBootstrapNonce((value) => value + 1);
  }, []);

  const retryBootstrap = useCallback(() => {
    setBootstrapNonce((value) => value + 1);
  }, []);

  const value: SessionValue = {
    status,
    health,
    mode: health?.mode ?? 'fixture',
    workspace: health?.workspace ?? '',
    tokenRequiredMessage,
    bootstrapError,
    tokenError,
    submittingToken,
    submitToken,
    lock,
    retryBootstrap,
  };

  return <SessionContext.Provider value={value}>{children}</SessionContext.Provider>;
}

export function useSession(): SessionValue {
  const context = useContext(SessionContext);
  if (!context) {
    throw new Error('useSession must be used inside SessionProvider');
  }
  return context;
}
