export async function api(path, options) {
  const res = await fetch('/api/v1' + path, options)
  if (!res.ok) {
    const body = await res.json().catch(() => ({}))
    throw new Error(typeof body.detail === 'string' ? body.detail : '请求失败（HTTP ' + res.status + '）')
  }
  return res.json()
}

export function post(path, payload, method = 'POST') {
  return api(path, { method, headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(payload) })
}
