import { AlertTriangle, Inbox, Loader2, RotateCw } from "lucide-react";

export function LoadingState({ label = "Loading…" }) {
  return (
    <div className="state" role="status" aria-live="polite">
      <Loader2 className="spin" size={22} aria-hidden="true" />
      <span>{label}</span>
    </div>
  );
}

export function EmptyState({ title = "Nothing here yet", children, action }) {
  return (
    <div className="state empty">
      <Inbox size={26} aria-hidden="true" />
      <strong>{title}</strong>
      {children && <p>{children}</p>}
      {action}
    </div>
  );
}

export function ErrorState({ error, onRetry }) {
  return (
    <div className="state error" role="alert">
      <AlertTriangle size={22} aria-hidden="true" />
      <strong>Something went wrong</strong>
      <p>{error?.message || String(error)}</p>
      {onRetry && (
        <button type="button" className="btn secondary" onClick={onRetry}>
          <RotateCw size={15} aria-hidden="true" /> Retry
        </button>
      )}
    </div>
  );
}

export function InlineError({ error }) {
  if (!error) return null;
  return (
    <p className="inline-error" role="alert">
      {error.message || String(error)}
    </p>
  );
}
