import { useState, useSyncExternalStore, type ReactNode } from "react";
import { getAccessToken, isLocked, subscribeToAccess, unlockAccess } from "../access";

/** Asks for the access token when the API requires one; otherwise shows the page. */
export default function AccessGate({ children }: { children: ReactNode }) {
  const locked = useSyncExternalStore(subscribeToAccess, isLocked);
  const [token, setToken] = useState("");

  if (!locked) return children;

  return (
    <form
      className="card mx-auto mt-16 max-w-md space-y-4"
      onSubmit={(event) => {
        event.preventDefault();
        unlockAccess(token.trim());
        setToken("");
      }}
    >
      <h1 className="text-xl font-bold">Access token required</h1>
      <p className="text-sm text-muted">
        This server is protected. Enter the token its administrator set.
      </p>
      {getAccessToken() && (
        <p role="alert" className="text-sm text-danger">
          The last token was not accepted.
        </p>
      )}
      <input
        type="password"
        className="field w-full"
        aria-label="Access token"
        autoComplete="current-password"
        pattern="[ -~]+"
        title="Plain letters, digits and symbols only"
        required
        value={token}
        onChange={(event) => setToken(event.target.value)}
      />
      <button type="submit" className="btn-primary w-full">
        Continue
      </button>
    </form>
  );
}
