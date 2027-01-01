interface ErrorBannerProps {
  message: string
  onRetry: () => void
  retrying: boolean
}

export function ErrorBanner({ message, onRetry, retrying }: ErrorBannerProps) {
  return (
    <div
      role="alert"
      className="flex flex-col justify-between gap-4 rounded-xl border border-rose-500/40 bg-rose-950/40 p-5 text-rose-100 sm:flex-row sm:items-center"
    >
      <div>
        <h2 className="text-sm font-semibold text-rose-200">Backend unreachable or error returned</h2>
        <p className="mt-1 text-sm text-rose-200/80">{message}</p>
      </div>
      <button
        type="button"
        onClick={onRetry}
        disabled={retrying}
        className="shrink-0 rounded-lg border border-rose-400/50 bg-rose-500/20 px-4 py-2 text-sm font-medium text-rose-100 transition hover:bg-rose-500/30 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-rose-400 disabled:cursor-not-allowed disabled:opacity-60"
      >
        {retrying ? 'Checking...' : 'Retry'}
      </button>
    </div>
  )
}
