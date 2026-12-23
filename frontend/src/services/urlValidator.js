const GITHUB_REPO_PATTERN =
  /^https?:\/\/github\.com\/([A-Za-z0-9_.-]+)\/([A-Za-z0-9_.-]+)\/?$/

/**
 * Pure client-side validator mirroring the backend's public GitHub URL rules.
 * Does not perform any network or API calls.
 */
export function validateGitHubRepoUrl(rawUrl) {
  const trimmed = (rawUrl || '').trim()
  const match = GITHUB_REPO_PATTERN.exec(trimmed)
  if (!match) {
    return { valid: false, repo: null }
  }
  const owner = match[1]
  const repo = match[2].replace(/\.git$/, '')
  if (
    !owner ||
    !repo ||
    owner === '.' ||
    owner === '..' ||
    repo === '.' ||
    repo === '..'
  ) {
    return { valid: false, repo: null }
  }
  return { valid: true, repo: `${owner}/${repo}` }
}
