const DEFAULT_BASE_URL = (import.meta.env.VITE_API_BASE_URL || "").replace(/\/+$/, "");

export function getApiUrl(baseUrl, path) {
  const cleanBase = (baseUrl || DEFAULT_BASE_URL || "").replace(/\/+$/, "");
  return `${cleanBase}${path}`;
}

export async function checkHealth(baseUrl) {
  const res = await fetch(getApiUrl(baseUrl, "/healthz"));
  if (!res.ok) {
    throw new Error(`Health check failed (${res.status})`);
  }
  return res.json();
}

export async function askQuestion({ baseUrl, secret, question, signal }) {
  const headers = { "Content-Type": "application/json" };
  if (secret) {
    headers["X-Webhook-Secret"] = secret;
  }

  const res = await fetch(getApiUrl(baseUrl, "/ask"), {
    method: "POST",
    headers,
    body: JSON.stringify({ question }),
    signal,
  });

  if (!res.ok) {
    let detail = `Request failed (${res.status})`;
    try {
      const body = await res.json();
      if (body && body.detail) detail = body.detail;
    } catch {
      // ignore non-JSON error bodies
    }
    throw new Error(detail);
  }

  return res.json();
}
