/**
 * Single source of truth for turning any thrown/rejected value into a
 * human-readable error string (P1-7).
 *
 * Catch blocks across the app previously read `err.detail || res.statusText` or
 * `err.message` ad-hoc. Those render "undefined" whenever the rejection is a
 * plain object/string (the Rust `invoke_backend` proxy rejects with a String,
 * and the Response-like proxy carries no statusText), or when `res.json()` has
 * already swallowed the body. This helper normalises every shape so the UI
 * never shows a bare "undefined".
 *
 * Accepts: Error instances, strings, FastAPI `{ detail }` envelopes, our
 * Response-like `{ statusText, status }` proxies, and arbitrary objects.
 */
export function extractErrorMessage(err, fallback = 'Unknown error') {
  if (err instanceof Error) {
    const message = typeof err.message === 'string' ? err.message.trim() : '';
    return message || fallback;
  }
  if (typeof err === 'string') {
    return err.trim() || fallback;
  }
  if (err && typeof err === 'object') {
    const detail = typeof err.detail === 'string' ? err.detail.trim() : '';
    if (detail) return detail;
    const message = typeof err.message === 'string' ? err.message.trim() : '';
    if (message) return message;
    const error = typeof err.error === 'string' ? err.error.trim() : '';
    if (error) return error;
    const statusText = typeof err.statusText === 'string' ? err.statusText.trim() : '';
    if (statusText) return statusText;
    if (typeof err.status === 'number' && err.status >= 400) return `HTTP ${err.status}`;
    // Object with no readable fields: don't surface "[object Object]".
    const s = String(err);
    if (s && s !== '[object Object]' && s !== 'undefined' && s !== 'null') return s;
  }
  if (err !== null && err !== undefined) {
    const s = String(err);
    if (s && s !== '[object Object]' && s !== 'undefined' && s !== 'null') return s;
  }
  return fallback;
}
