import { render, type RenderOptions } from '@testing-library/react';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { MemoryRouter } from 'react-router-dom';
import type { ReactNode } from 'react';
import { vi } from 'vitest';
import { App } from './App';

export interface MockRoute {
  method?: string;
  path: string | RegExp;
  respond: (request: { url: string; method: string; body: unknown; headers: Headers }) => Response | Promise<Response>;
  /** Optional status code, default 200. */
  status?: number;
}

export function jsonResponse(data: unknown, status = 200, headers: Record<string, string> = {}): Response {
  return new Response(JSON.stringify(data), {
    status,
    headers: { 'Content-Type': 'application/json', ...headers },
  });
}

export function errorResponse(status: number, body: Record<string, unknown>): Response {
  return jsonResponse({ error: body }, status);
}

export function installFetchMock(routes: MockRoute[]): ReturnType<typeof vi.fn> {
  const mock = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
    const url = typeof input === 'string' ? input : input.toString();
    const method = (init?.method ?? 'GET').toUpperCase();
    const headers = new Headers(init?.headers ?? {});
    let body: unknown = undefined;
    if (typeof init?.body === 'string' && init.body.length > 0) {
      try {
        body = JSON.parse(init.body);
      } catch {
        body = init.body;
      }
    }
    const route = routes.find((candidate) => {
      const methodMatches = (candidate.method ?? 'GET').toUpperCase() === method;
      const pathMatches =
        typeof candidate.path === 'string'
          ? candidate.path === url
          : candidate.path.test(url);
      return methodMatches && pathMatches;
    });
    if (!route) {
      throw new Error(`Unhandled API request in test: ${method} ${url}`);
    }
    return route.respond({ url, method, body, headers });
  });
  vi.stubGlobal('fetch', mock);
  return mock;
}

export function renderApp(initialPath = '/'): ReturnType<typeof render> {
  const queryClient = new QueryClient({
    defaultOptions: { queries: { retry: false }, mutations: { retry: false } },
  });
  function Wrapper({ children }: { children: ReactNode }) {
    return (
      <QueryClientProvider client={queryClient}>
        <MemoryRouter
          initialEntries={[initialPath]}
          future={{ v7_startTransition: true, v7_relativeSplatPath: true }}
        >
          {children}
        </MemoryRouter>
      </QueryClientProvider>
    );
  }
  return render(<App />, { wrapper: Wrapper } satisfies RenderOptions);
}
