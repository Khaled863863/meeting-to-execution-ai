// All backend calls go through here: same-origin (proxied), cookies included, CSRF header on writes.
export class ApiError extends Error {
  status: number;
  constructor(status: number, message: string) {
    super(message);
    this.status = status;
  }
}

function csrfToken(): string {
  if (typeof document === "undefined") return "";
  const m = document.cookie.match(/(?:^|;\s*)m2e_csrf=([^;]+)/);
  return m ? decodeURIComponent(m[1]) : "";
}

async function request<T>(method: string, path: string, body?: unknown, isForm = false): Promise<T> {
  const headers: Record<string, string> = {};
  if (method !== "GET") headers["x-csrf-token"] = csrfToken();
  if (body !== undefined && !isForm) headers["content-type"] = "application/json";
  const res = await fetch(`/api${path}`, {
    method,
    credentials: "same-origin",
    headers,
    body: body === undefined ? undefined : isForm ? (body as FormData) : JSON.stringify(body),
  });
  if (res.status === 401 && typeof window !== "undefined" && !path.startsWith("/auth/")) {
    window.location.href = "/login";
  }
  const text = await res.text();
  let data: unknown = null;
  try {
    data = text ? JSON.parse(text) : null;
  } catch {
    data = text;
  }
  if (!res.ok) {
    const d = data as { detail?: unknown } | null;
    let msg = `Request failed (${res.status})`;
    if (d && typeof d.detail === "string") msg = d.detail;
    else if (d && Array.isArray(d.detail)) msg = d.detail.map((x: { msg?: string }) => x.msg).join("; ");
    throw new ApiError(res.status, msg);
  }
  return data as T;
}

export const api = {
  get: <T = any>(p: string) => request<T>("GET", p), // eslint-disable-line @typescript-eslint/no-explicit-any
  post: <T = any>(p: string, b?: unknown) => request<T>("POST", p, b ?? {}), // eslint-disable-line @typescript-eslint/no-explicit-any
  put: <T = any>(p: string, b?: unknown) => request<T>("PUT", p, b ?? {}), // eslint-disable-line @typescript-eslint/no-explicit-any
  patch: <T = any>(p: string, b?: unknown) => request<T>("PATCH", p, b ?? {}), // eslint-disable-line @typescript-eslint/no-explicit-any
  del: <T = any>(p: string) => request<T>("DELETE", p), // eslint-disable-line @typescript-eslint/no-explicit-any
  form: <T = any>(p: string, f: FormData) => request<T>("POST", p, f, true), // eslint-disable-line @typescript-eslint/no-explicit-any
};
