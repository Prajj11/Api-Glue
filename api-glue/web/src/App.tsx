import { useState, type FormEvent } from 'react';
import { NavLink, Navigate, Route, Routes } from 'react-router-dom';
import { Cable, Hammer, ListChecks, Lock, Sparkles } from 'lucide-react';
import { AnnouncerProvider } from './announce';
import { BrandMark, ErrorNote } from './components';
import { SessionProvider, useSession } from './session';
import { AgentPage } from './pages/AgentPage';
import { BuilderPage } from './pages/BuilderPage';
import { ConnectionsPage } from './pages/ConnectionsPage';
import { RunDetailPage } from './pages/RunDetailPage';
import { RunsPage } from './pages/RunsPage';

function TokenGate() {
  const { tokenRequiredMessage, tokenError, submitToken, submittingToken } = useSession();
  const [token, setToken] = useState('');

  function onSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    void submitToken(token);
  }

  return (
    <div className="gate-wrap">
      <div className="panel gate-card stack">
        <div className="brand">
          <BrandMark />
          <h1>API-Glue Operator Console</h1>
        </div>
        {tokenRequiredMessage && <p className="notice warning">{tokenRequiredMessage}</p>}
        <form className="stack" onSubmit={onSubmit}>
          <div className="field">
            <label htmlFor="operator-token">Operator token</label>
            <input
              id="operator-token"
              type="password"
              value={token}
              onChange={(event) => setToken(event.target.value)}
              autoComplete="off"
              required
            />
            <p className="subtle small">
              The token is kept in this browser session only and sent as a Bearer credential to the local API.
            </p>
          </div>
          {tokenError && (
            <p className="error-note" role="alert">
              {tokenError}
            </p>
          )}
          <div className="actions">
            <button type="submit" className="primary" disabled={submittingToken}>
              {submittingToken ? 'Checking token…' : 'Unlock console'}
            </button>
          </div>
        </form>
      </div>
    </div>
  );
}

function AppContent() {
  const { status, bootstrapError, retryBootstrap, lock, mode, workspace } = useSession();

  if (status === 'loading') {
    return (
      <div className="gate-wrap">
        <p role="status">Starting operator console…</p>
      </div>
    );
  }

  if (status === 'error') {
    return (
      <div className="gate-wrap">
        <div className="panel gate-card stack">
          <div className="brand">
            <BrandMark />
            <h1>API-Glue</h1>
          </div>
          <ErrorNote error={bootstrapError} />
          <p className="subtle">
            The operator console needs the API-Glue server and worker to run workflows. On Vercel,
            the web interface is hosted here, but the API and worker still need a persistent host.
          </p>
          <div className="actions">
            <button type="button" className="primary" onClick={retryBootstrap}>
              Retry connection
            </button>
          </div>
        </div>
      </div>
    );
  }

  if (status === 'token_required') {
    return <TokenGate />;
  }

  return (
    <div className="app-shell">
      <aside className="sidebar">
        <div className="brand">
          <BrandMark />
          <div className="brand-text">
            <span>API-Glue</span>
            <span className="brand-sub">Produck MCP Console</span>
          </div>
        </div>
        <nav aria-label="Main navigation" className="main-nav">
          <NavLink to="/" end className={({ isActive }) => `nav-link${isActive ? ' active' : ''}`}>
            <Hammer size={18} aria-hidden="true" />
            <span>Builder</span>
          </NavLink>
          <NavLink to="/agent" className={({ isActive }) => `nav-link${isActive ? ' active' : ''}`}>
            <Sparkles size={18} aria-hidden="true" />
            <span>Codegen Agent</span>
          </NavLink>
          <NavLink to="/runs" className={({ isActive }) => `nav-link${isActive ? ' active' : ''}`}>
            <ListChecks size={18} aria-hidden="true" />
            <span>Runs</span>
          </NavLink>
          <NavLink
            to="/connections"
            className={({ isActive }) => `nav-link${isActive ? ' active' : ''}`}
          >
            <Cable size={18} aria-hidden="true" />
            <span>Connections</span>
          </NavLink>
        </nav>
        <div className="sidebar-footer">
          <span className={`mode-pill mode-${mode}`}>
            <span className="status-dot" aria-hidden="true" />
            {mode === 'fixture' ? 'Fixture mode' : 'Live mode'}
          </span>
          <span className="workspace-label">Workspace: {workspace}</span>
          <button type="button" className="link-button small" onClick={lock}>
            <Lock size={14} aria-hidden="true" />
            Lock session
          </button>
        </div>
      </aside>
      <main className="main-content">
        <Routes>
          <Route path="/" element={<BuilderPage />} />
          <Route path="/agent" element={<AgentPage />} />
          <Route path="/runs" element={<RunsPage />} />
          <Route path="/runs/:runId" element={<RunDetailPage />} />
          <Route path="/connections" element={<ConnectionsPage />} />
          <Route path="*" element={<Navigate to="/" replace />} />
        </Routes>
      </main>
    </div>
  );
}

export function App() {
  return (
    <AnnouncerProvider>
      <SessionProvider>
        <AppContent />
      </SessionProvider>
    </AnnouncerProvider>
  );
}
