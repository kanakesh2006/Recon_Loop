/**
 * The API's shared access token, if it has one. Kept for this browser tab only.
 * `locked` turns true when the API answers 401, and the app then asks for the token.
 */
const KEY = "access-token";
const listeners = new Set<() => void>();
let locked = false;

function setLocked(value: boolean) {
  locked = value;
  for (const notify of listeners) notify();
}

export const getAccessToken = () => sessionStorage.getItem(KEY) ?? "";

export const isLocked = () => locked;

export function subscribeToAccess(listener: () => void) {
  listeners.add(listener);
  return () => {
    listeners.delete(listener);
  };
}

export const lockAccess = () => setLocked(true);

export function unlockAccess(token: string) {
  sessionStorage.setItem(KEY, token);
  setLocked(false);
}
