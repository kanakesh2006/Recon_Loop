import { Component, type ReactNode } from "react";

/** Without this, React removes the whole page when any component throws. */
export default class ErrorBoundary extends Component<{ children: ReactNode }, { failed: boolean }> {
  state = { failed: false };

  static getDerivedStateFromError() {
    return { failed: true };
  }

  render() {
    if (!this.state.failed) return this.props.children;
    return (
      <div role="alert" className="card mx-auto mt-16 max-w-md space-y-4">
        <h1 className="text-xl font-bold">This page stopped working</h1>
        <p className="text-sm text-muted">Your data is safe on the server. Reload to continue.</p>
        <button type="button" className="btn-primary" onClick={() => window.location.reload()}>
          Reload
        </button>
      </div>
    );
  }
}
