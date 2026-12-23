/**
 * Pure client-side helper to build a safe GitHub blob link for citations.
 */
export function buildGitHubFileUrl(repository, commitSha, filePath, startLine, endLine) {
  if (!repository || !filePath) return null
  const ref = commitSha || 'HEAD'
  const encodedPath = filePath
    .split('/')
    .map((segment) => encodeURIComponent(segment))
    .join('/')
  const lineAnchor =
    startLine && endLine && endLine > startLine
      ? `#L${startLine}-L${endLine}`
      : startLine
        ? `#L${startLine}`
        : ''
  return `https://github.com/${repository}/blob/${encodeURIComponent(ref)}/${encodedPath}${lineAnchor}`
}

export function shortSha(sha) {
  if (!sha) return '—'
  return String(sha).slice(0, 7)
}

export function clampTopK(value, fallback = 5) {
  const parsed = Number(value)
  if (value === '' || value === null || value === undefined || Number.isNaN(parsed)) {
    return fallback
  }
  return Math.min(20, Math.max(1, Math.trunc(parsed)))
}
