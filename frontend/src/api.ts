const BASE = '';

export async function apiGet<T = any>(path: string): Promise<T> {
  const res = await fetch(BASE + path);
  if (!res.ok) {
    let msg = `${res.status} ${res.statusText}`;
    try {
      const j = await res.json();
      msg = j.error || j.message || msg;
    } catch {
      // ignore
    }
    throw new Error(msg);
  }
  return res.json() as Promise<T>;
}

export async function apiPost<T = any>(path: string, body: any): Promise<T> {
  const res = await fetch(BASE + path, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(body),
  });
  const text = await res.text();
  let data: any;
  try {
    data = JSON.parse(text);
  } catch {
    throw new Error(`HTTP ${res.status}: ${text.slice(0, 160)}`);
  }
  if (!res.ok) {
    const err = new Error(data.error || data.message || `HTTP ${res.status}`) as any;
    err.payload = data;
    err.status = res.status;
    throw err;
  }
  return data as T;
}

export async function fetchBinary(url: string): Promise<ArrayBuffer> {
  const res = await fetch(url);
  if (!res.ok) {
    throw new Error(`下载失败 ${res.status}: ${url}`);
  }
  return res.arrayBuffer();
}
