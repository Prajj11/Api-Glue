import { createContext, useCallback, useContext, useState, type ReactNode } from 'react';

type AnnounceFn = (message: string) => void;

const AnnounceContext = createContext<AnnounceFn | null>(null);

export function AnnouncerProvider({ children }: { children: ReactNode }) {
  const [entry, setEntry] = useState({ id: 0, text: '' });
  const announce = useCallback<AnnounceFn>((message: string) => {
    setEntry((previous) => ({ id: previous.id + 1, text: message }));
  }, []);

  return (
    <AnnounceContext.Provider value={announce}>
      {children}
      <div
        role="status"
        aria-live="polite"
        aria-atomic="true"
        className="sr-only"
        data-testid="live-region"
      >
        <span key={entry.id}>{entry.text}</span>
      </div>
    </AnnounceContext.Provider>
  );
}

export function useAnnounce(): AnnounceFn {
  const context = useContext(AnnounceContext);
  if (!context) {
    throw new Error('useAnnounce must be used inside AnnouncerProvider');
  }
  return context;
}
