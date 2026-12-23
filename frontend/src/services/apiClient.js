/**
 * Centralized API client for the RepoMind AI FastAPI backend.
 * Uses exact backend endpoint paths and request/response schemas.
 */

const rawBaseUrl =
  typeof import.meta !== 'undefined' && import.meta.env?.VITE_API_BASE_URL
    ? import.meta.env.VITE_API_BASE_URL
    : ''

export function getApiBaseUrl(overrideBaseUrl) {
  const base = overrideBaseUrl !== undefined ? overrideBaseUrl : rawBaseUrl
  return (base || '').trim().replace(/\/+$/, '')
}

export class ApiError extends Error {
  constructor(message, { status = 0, detail = null, retryAfter = null } = {}) {
    super(message)
    this.name = 'ApiError'
    this.status = status
    this.detail = detail
    this.retryAfter = retryAfter
  }
}

function formatErrorDetail(detail, status) {
  if (typeof detail === 'string' && detail.trim()) {
    return detail.trim()
  }
  if (detail && typeof detail === 'object') {
    if (typeof detail.message === 'string' && detail.message.trim()) {
      return detail.message.trim()
    }
    if (Array.isArray(detail) && detail.length > 0 && detail[0]?.msg) {
      return detail[0].msg
    }
  }
  if (status === 429) {
    return 'Rate limit exceeded. Please wait and try again.'
  }
  if (status === 503) {
    return 'Service temporarily unavailable. Check backend configuration.'
  }
  if (status === 0) {
    return 'Could not reach the RepoMind backend API. Ensure FastAPI is running.'
  }
  return `Request failed with HTTP ${status}.`
}

const DEFAULT_TIMEOUT_MS = 30000
const INDEX_TIMEOUT_MS = 180000

async function requestJson(
  path,
  { method = 'GET', body, baseUrl, fetchImpl, timeoutMs = DEFAULT_TIMEOUT_MS } = {},
) {
  const fetcher = fetchImpl || globalThis.fetch
  const url = `${getApiBaseUrl(baseUrl)}${path}`
  const headers = { Accept: 'application/json' }
  const controller = typeof AbortController !== 'undefined' ? new AbortController() : null
  const options = { method, headers }

  if (controller) {
    options.signal = controller.signal
  }

  if (body !== undefined) {
    headers['Content-Type'] = 'application/json'
    options.body = JSON.stringify(body)
  }

  let timeoutId = null
  if (controller && timeoutMs > 0) {
    timeoutId = setTimeout(() => controller.abort(), timeoutMs)
  }

  let response
  try {
    response = await fetcher(url, options)
  } catch (err) {
    if (err?.name === 'AbortError') {
      throw new ApiError('Request timed out. Please try again.', { status: 408 })
    }
    throw new ApiError(formatErrorDetail(null, 0), { status: 0 })
  } finally {
    if (timeoutId !== null) {
      clearTimeout(timeoutId)
    }
  }

  const retryAfter = response.headers?.get?.('retry-after') || null
  let payload = null
  try {
    payload = await response.json()
  } catch {
    payload = null
  }

  if (!response.ok) {
    const detail = payload?.detail ?? null
    throw new ApiError(formatErrorDetail(detail, response.status), {
      status: response.status,
      detail,
      retryAfter,
    })
  }

  return payload
}

/** POST /api/repository/index */
export function indexRepository(url, commitShaOrOptions, maybeOptions) {
  const isStringCommit = typeof commitShaOrOptions === 'string'
  const commitSha = isStringCommit ? commitShaOrOptions.trim() : null
  const options = isStringCommit ? maybeOptions : commitShaOrOptions
  const body = commitSha ? { url, commit_sha: commitSha } : { url }
  return requestJson('/api/repository/index', {
    method: 'POST',
    body,
    timeoutMs: INDEX_TIMEOUT_MS,
    ...options,
  })
}

/** GET /api/repository/snapshots */
export function listSnapshots(repository, options) {
  const query = repository
    ? `?repository=${encodeURIComponent(repository)}`
    : ''
  return requestJson(`/api/repository/snapshots${query}`, {
    method: 'GET',
    ...options,
  })
}

/** GET /api/repository/dependencies */
export function getRepositoryDependencies(repository, commitSha, options) {
  const params = new URLSearchParams({
    repository,
    commit_sha: commitSha,
  })
  return requestJson(`/api/repository/dependencies?${params.toString()}`, {
    method: 'GET',
    ...options,
  })
}

/** POST /api/query/search */
export function searchCode(params, options) {
  return requestJson('/api/query/search', {
    method: 'POST',
    body: params,
    ...options,
  })
}

/** POST /api/query/ask */
export function askRepository(params, options) {
  return requestJson('/api/query/ask', {
    method: 'POST',
    body: params,
    ...options,
  })
}
