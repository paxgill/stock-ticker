// The one place that talks to the server

export class ApiError extends Error {
  constructor(message, { status = 0, code = 'unknown' } = {}) {
    super(message);
    this.status = status;
    this.code = code;
  }
}

const FALLBACK = {
  offline: 'The server did not answer. Check that the app is running and that you are online.',
  timeout: 'The server took too long to answer. Try again in a moment.',
  bad_json: 'The server sent something this page could not read.',
  rate_limited: 'Yahoo Finance is limiting requests right now. Wait a few minutes and try again.',
  provider_down: 'The price provider is not answering. Try again later.',
  auth_required: 'Sign in to continue.',
};

const listeners = { auth: new Set(), provider: new Set() };
export const onAuthRequired = (fn) => listeners.auth.add(fn);
export const onProviderProblem = (fn) => listeners.provider.add(fn);

async function request(method, url, { body, timeout = 90000, raw = false } = {}) {
  const ctl = new AbortController();
  const timer = setTimeout(() => ctl.abort(), timeout);
  const headers = { 'X-Requested-With': 'pgstock' };
  if (body !== undefined) headers['Content-Type'] = 'application/json';
  try {
    let res;
    try {
      // theme.js already asked for a few of these. Each is used once.
      const early = method === 'GET' && window.early?.[url];
      if (early) delete window.early[url];
      // They have no time limit of their own
      const late = early && new Promise((_, no) => { ctl.signal.addEventListener('abort', no); });
      res = (early && await Promise.race([early, late])) || await fetch(url, {
        method, headers, signal: ctl.signal, credentials: 'same-origin',
        body: body === undefined ? undefined : JSON.stringify(body),
      });
    } catch {
      const code = ctl.signal.aborted ? 'timeout' : 'offline';
      throw new ApiError(FALLBACK[code], { code });
    }
    if (raw && res.ok) return res;
    let data = null;
    let readable = true;
    try { data = await res.json(); } catch { readable = false; }
    if (!res.ok) {
      const code = data?.code || (res.status === 401 ? 'auth_required' : `http_${res.status}`);
      const message = (typeof data?.error === 'string' && data.error)
        || FALLBACK[code] || `The server answered with an error (${res.status}).`;
      if (code === 'auth_required' && url !== '/api/login') listeners.auth.forEach((f) => f());
      if (code === 'rate_limited' || code === 'provider_down') listeners.provider.forEach((f) => f(code, message));
      throw new ApiError(message, { status: res.status, code });
    }
    if (!readable) throw new ApiError(FALLBACK.bad_json, { status: res.status, code: 'bad_json' });
    // A few old routes answer 200 with an error field
    if (data && !Array.isArray(data) && typeof data.error === 'string' && data.ok === undefined) {
      throw new ApiError(data.error, { status: res.status, code: data.code || 'unknown' });
    }
    return data;
  } finally { clearTimeout(timer); }
}

export const api = {
  get: (url, o) => request('GET', url, o),
  post: (url, body = {}, o) => request('POST', url, { body, ...o }),
  put: (url, body = {}, o) => request('PUT', url, { body, ...o }),
  del: (url, o) => request('DELETE', url, o),
};

export const seg = encodeURIComponent;

export async function download(url, filename) {
  const res = await request('GET', url, { raw: true });
  const a = document.createElement('a');
  a.href = URL.createObjectURL(await res.blob());
  a.download = filename;
  document.body.append(a);
  a.click();
  a.remove();
  setTimeout(() => URL.revokeObjectURL(a.href), 2000);
}
