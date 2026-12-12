<template>
  <a
    class="uv-repo-badge"
    :href="repoUrl"
    target="_blank"
    rel="noopener noreferrer"
    :aria-label="`${repoName} on GitHub`"
  >
    <svg class="uv-repo-icon" viewBox="0 0 24 24" aria-hidden="true">
      <path
        fill="currentColor"
        d="M21.007 8.222A3.738 3.738 0 0 0 15.045 5.2a3.737 3.737 0 0 0 1.156 6.583 2.988 2.988 0 0 1-2.668 1.67h-2.99a4.456 4.456 0 0 0-2.989 1.165V7.4a3.737 3.737 0 1 0-1.494 0v9.117a3.776 3.776 0 1 0 1.816.099 2.99 2.99 0 0 1 2.668-1.667h2.99a4.484 4.484 0 0 0 4.223-3.039 3.736 3.736 0 0 0 3.25-3.688ZM4.565 3.738a2.242 2.242 0 1 1 4.484 0 2.242 2.242 0 0 1-4.484 0Zm4.484 16.441a2.242 2.242 0 1 1-4.484 0 2.242 2.242 0 0 1 4.484 0Zm8.221-9.715a2.242 2.242 0 1 1 0-4.485 2.242 2.242 0 0 1 0 4.485Z"
      />
    </svg>
    <span class="uv-repo-meta">
      <span class="uv-repo-name">{{ repoName }}</span>
      <span class="uv-repo-stats">
        <span v-if="version" class="uv-stat">
          <svg viewBox="0 0 16 16" aria-hidden="true">
            <path
              fill="currentColor"
              d="M1 7.775V2.75C1 1.784 1.784 1 2.75 1h5.025c.464 0 .91.184 1.238.513l6.25 6.25a1.75 1.75 0 0 1 0 2.474l-5.026 5.026a1.75 1.75 0 0 1-2.474 0l-6.25-6.25A1.752 1.752 0 0 1 1 7.775Zm1.5 0c0 .066.026.13.073.177l6.25 6.25a.25.25 0 0 0 .354 0l5.025-5.025a.25.25 0 0 0 0-.354l-6.25-6.25a.25.25 0 0 0-.177-.073H2.75a.25.25 0 0 0-.25.25ZM6 5a1 1 0 1 1 0 2 1 1 0 0 1 0-2Z"
            />
          </svg>
          {{ version }}
        </span>
        <span v-if="stars !== null" class="uv-stat">
          <svg viewBox="0 0 16 16" aria-hidden="true">
            <path
              fill="currentColor"
              d="M8 .25a.75.75 0 0 1 .673.418l1.882 3.815 4.21.612a.75.75 0 0 1 .416 1.279l-3.046 2.97.719 4.192a.751.751 0 0 1-1.088.791L8 12.347l-3.766 1.98a.75.75 0 0 1-1.088-.79l.72-4.194L.818 6.374a.75.75 0 0 1 .416-1.28l4.21-.611L7.327.668A.75.75 0 0 1 8 .25Z"
            />
          </svg>
          {{ formatCount(stars) }}
        </span>
        <span v-if="forks !== null" class="uv-stat">
          <svg viewBox="0 0 16 16" aria-hidden="true">
            <path
              fill="currentColor"
              d="M5 5.372v.878c0 .414.336.75.75.75h4.5a.75.75 0 0 0 .75-.75v-.878a2.25 2.25 0 1 1 1.5 0v.878a2.25 2.25 0 0 1-2.25 2.25h-1.5v2.128a2.251 2.251 0 1 1-1.5 0V8.5h-1.5A2.25 2.25 0 0 1 3.5 6.25v-.878a2.25 2.25 0 1 1 1.5 0ZM5 3.25a.75.75 0 1 0-1.5 0 .75.75 0 0 0 1.5 0Zm6.75.75a.75.75 0 1 0 0-1.5.75.75 0 0 0 0 1.5Zm-3 8.75a.75.75 0 1 0-1.5 0 .75.75 0 0 0 1.5 0Z"
            />
          </svg>
          {{ formatCount(forks) }}
        </span>
      </span>
    </span>
  </a>
</template>

<script setup lang="ts">
import { onMounted, ref } from 'vue'

const owner = 'BijectiveLabs'
const repoName = 'bitra'
const repoUrl = `https://github.com/${owner}/${repoName}`
const cacheKey = `gh-repo-widget:${owner}/${repoName}`

const version = ref('0.14.1')
const stars = ref<number | null>(55)
const forks = ref<number | null>(15)

function formatCount(n: number): string {
  if (n >= 1000) {
    const k = n / 1000
    return k >= 10 ? `${Math.round(k)}k` : `${k.toFixed(1).replace(/\.0$/, '')}k`
  }
  return String(n)
}

onMounted(async () => {
  try {
    const cached = sessionStorage.getItem(cacheKey)
    if (cached) {
      const parsed = JSON.parse(cached)
      if (Date.now() - parsed.ts < 600_000) {
        if (parsed.version) version.value = parsed.version
        if (typeof parsed.stars === 'number') stars.value = parsed.stars
        if (typeof parsed.forks === 'number') forks.value = parsed.forks
        return
      }
    }
    const [repoRes, relRes] = await Promise.all([
      fetch(`https://api.github.com/repos/${owner}/${repoName}`),
      fetch(`https://api.github.com/repos/${owner}/${repoName}/releases/latest`)
    ])
    if (repoRes.ok) {
      const data = await repoRes.json()
      if (typeof data.stargazers_count === 'number') stars.value = data.stargazers_count
      if (typeof data.forks_count === 'number') forks.value = data.forks_count
    }
    if (relRes.ok) {
      const rel = await relRes.json()
      if (typeof rel.tag_name === 'string') {
        version.value = rel.tag_name.replace(/^v/, '')
      }
    }
    sessionStorage.setItem(
      cacheKey,
      JSON.stringify({ ts: Date.now(), version: version.value, stars: stars.value, forks: forks.value })
    )
  } catch {
    // Keep fallback figures when offline or rate-limited.
  }
})
</script>

<style scoped>
.uv-repo-badge {
  display: inline-flex;
  align-items: center;
  gap: 8px;
  padding: 4px 10px;
  margin-left: 12px;
  color: var(--vp-c-text-1);
  text-decoration: none;
  line-height: 1.2;
  transition: opacity 0.2s ease;
}

.uv-repo-badge:hover {
  opacity: 0.78;
}

.uv-repo-icon {
  width: 22px;
  height: 22px;
  flex-shrink: 0;
  color: var(--vp-c-text-1);
}

.uv-repo-meta {
  display: flex;
  flex-direction: column;
  gap: 2px;
}

.uv-repo-name {
  font-size: 13px;
  font-weight: 600;
  color: var(--vp-c-text-1);
}

.uv-repo-stats {
  display: inline-flex;
  align-items: center;
  gap: 8px;
  font-size: 11px;
  color: var(--vp-c-text-2);
}

.uv-stat {
  display: inline-flex;
  align-items: center;
  gap: 3px;
}

.uv-stat svg {
  width: 12px;
  height: 12px;
}

@media (max-width: 767px) {
  .uv-repo-badge {
    display: none;
  }
}
</style>
