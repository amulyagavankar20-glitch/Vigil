import { Component, type ErrorInfo, type ReactNode } from "react";

interface State {
  error: Error | null;
}

export default class ErrorBoundary extends Component<{ children: ReactNode }, State> {
  state: State = { error: null };

  static getDerivedStateFromError(error: Error): State {
    return { error };
  }

  componentDidCatch(error: Error, info: ErrorInfo) {
    console.error("UI error", error, info.componentStack);
  }

  render() {
    if (!this.state.error) return this.props.children;
    return (
      <div role="alert" className="mx-auto mt-20 max-w-md space-y-3 rounded-lg border border-red-200 bg-red-50 p-6 text-sm text-red-900 dark:border-red-900 dark:bg-red-950/40 dark:text-red-200">
        <h1 className="text-base font-semibold">Something went wrong</h1>
        <p>The page hit an unexpected error. Reloading usually fixes it.</p>
        <button onClick={() => location.reload()} className="rounded-md bg-red-700 px-3 py-1.5 text-white hover:bg-red-800">
          Reload
        </button>
      </div>
    );
  }
}
