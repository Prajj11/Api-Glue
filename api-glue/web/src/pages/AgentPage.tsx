import { useState, type FormEvent } from 'react';
import { useMutation } from '@tanstack/react-query';
import { Check, Copy, Play, Sparkles } from 'lucide-react';
import { apiRequest } from '../api';
import { useAnnounce } from '../announce';
import { ErrorNote, TransportBadge } from '../components';
import type { AgentGenerateResponse } from '../types';

const EXAMPLE_PROMPTS = [
  'fetch weather + currency rates',
  'get GitHub repository info + country metadata',
  'fetch weather forecast for Bengaluru',
];

export function AgentPage() {
  const announce = useAnnounce();
  const [prompt, setPrompt] = useState('fetch weather + currency rates');
  const [maxApis, setMaxApis] = useState(3);
  const [codeTab, setCodeTab] = useState<'python' | 'nodejs'>('python');
  const [copied, setCopied] = useState(false);

  const generateMutation = useMutation({
    mutationFn: () =>
      apiRequest<AgentGenerateResponse>('/api/agent/generate', {
        method: 'POST',
        body: { prompt, max_apis: maxApis },
      }),
    onSuccess: (data) => {
      announce(
        `Discovered ${data.discovered_routes.length} routes and generated Python and Node.js integration code.`
      );
    },
  });

  function onSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setCopied(false);
    generateMutation.mutate();
  }

  async function onCopyCode() {
    const data = generateMutation.data;
    if (!data) return;
    const text = codeTab === 'python' ? data.python_code : data.nodejs_code;
    if (!text) return;
    try {
      await navigator.clipboard.writeText(text);
      setCopied(true);
      announce(`Copied ${codeTab === 'python' ? 'Python' : 'Node.js'} code to clipboard.`);
      setTimeout(() => setCopied(false), 2000);
    } catch {
      announce('Could not access clipboard.');
    }
  }

  const result = generateMutation.data;
  const activeCode = result ? (codeTab === 'python' ? result.python_code : result.nodejs_code) : '';

  return (
    <div className="stack">
      <header className="page-header">
        <div>
          <h1>Integration Agent</h1>
          <p className="subtle">
            Describe what you want to connect. The agent searches Produck for matching APIs, tests
            them via Produck execute, and generates Python &amp; Node.js code with retries and error
            handling.
          </p>
        </div>
      </header>

      <section className="panel stack" aria-labelledby="agent-prompt-heading">
        <div className="row-between">
          <h2 id="agent-prompt-heading">1. Describe your integration</h2>
          <div className="actions">
            {EXAMPLE_PROMPTS.map((example) => (
              <button
                key={example}
                type="button"
                className="small"
                onClick={() => setPrompt(example)}
              >
                {example}
              </button>
            ))}
          </div>
        </div>

        <form className="stack" onSubmit={onSubmit}>
          <div className="field">
            <label htmlFor="agent-prompt-input">What APIs do you want to connect?</label>
            <textarea
              id="agent-prompt-input"
              rows={2}
              value={prompt}
              onChange={(event) => setPrompt(event.target.value)}
              placeholder='e.g., "fetch weather + currency rates"'
              required
            />
          </div>

          <div className="row-between">
            <div className="field" style={{ maxWidth: '12rem' }}>
              <label htmlFor="agent-max-apis">Max APIs</label>
              <select
                id="agent-max-apis"
                value={maxApis}
                onChange={(event) => setMaxApis(Number(event.target.value))}
              >
                <option value={1}>1 API</option>
                <option value={2}>2 APIs</option>
                <option value={3}>3 APIs</option>
                <option value={4}>4 APIs</option>
              </select>
            </div>

            <button
              type="submit"
              className="primary"
              disabled={generateMutation.isPending || prompt.trim().length < 3}
            >
              <Sparkles size={16} aria-hidden="true" />
              {generateMutation.isPending ? 'Searching & testing APIs…' : 'Search, Test & Generate Code'}
            </button>
          </div>
        </form>

        {generateMutation.isError && <ErrorNote error={generateMutation.error} />}
      </section>

      {result && (
        <>
          {result.note && <p className="notice warning">{result.note}</p>}
          {result.error && <p className="error-note">{result.error}</p>}

          <section className="panel stack" aria-labelledby="agent-discovery-heading">
            <div className="row-between">
              <h2 id="agent-discovery-heading">2. Discovered &amp; Tested APIs</h2>
              <TransportBadge transport={result.transport} />
            </div>

            {result.queries.length > 0 && (
              <p className="subtle small">
                Search queries: <code>{result.queries.join(' · ')}</code>
              </p>
            )}

            <div className="stack">
              {result.discovered_routes.map((route) => {
                const test = result.test_results.find((t) => t.route_id === route.route_id);
                return (
                  <div key={route.route_id} className="panel stack" style={{ padding: '0.85rem' }}>
                    <div className="row-between">
                      <div>
                        <strong>{route.provider_id}</strong>{' '}
                        <code className="small">
                          {route.method} {route.path}
                        </code>
                        <p className="subtle small">{route.summary}</p>
                      </div>
                      {test && (
                        <span className={`badge ${test.ok ? 'badge-success' : 'badge-danger'}`}>
                          <Play size={12} aria-hidden="true" />{' '}
                          {test.ok
                            ? `HTTP ${test.status ?? 200}${test.latency_ms != null ? ` · ${test.latency_ms}ms` : ''}`
                            : test.error || 'Test failed'}
                        </span>
                      )}
                    </div>
                    {test?.body_preview && (
                      <pre className="code-block small" style={{ maxHeight: '10rem', overflow: 'auto' }}>
                        {test.body_preview}
                      </pre>
                    )}
                  </div>
                );
              })}
            </div>
          </section>

          <section className="panel stack" aria-labelledby="agent-code-heading">
            <div className="row-between">
              <h2 id="agent-code-heading">3. Generated Integration Code (with Retries &amp; Error Handling)</h2>
              <div className="actions">
                <button
                  type="button"
                  className={codeTab === 'python' ? 'primary small' : 'small'}
                  onClick={() => {
                    setCodeTab('python');
                    setCopied(false);
                  }}
                >
                  Python (httpx)
                </button>
                <button
                  type="button"
                  className={codeTab === 'nodejs' ? 'primary small' : 'small'}
                  onClick={() => {
                    setCodeTab('nodejs');
                    setCopied(false);
                  }}
                >
                  Node.js (fetch)
                </button>
                <button type="button" className="small" onClick={() => void onCopyCode()}>
                  {copied ? <Check size={14} aria-hidden="true" /> : <Copy size={14} aria-hidden="true" />}
                  {copied ? 'Copied' : 'Copy code'}
                </button>
              </div>
            </div>

            <pre className="code-block" style={{ overflowX: 'auto' }}>
              <code>{activeCode}</code>
            </pre>
          </section>
        </>
      )}
    </div>
  );
}
