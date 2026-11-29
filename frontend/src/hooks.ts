import { useCallback, useEffect, useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { api, isActive } from './api'
import type { Job } from './api'

/** A change to a project. When it succeeds, everything read from that project
 *  is refetched: one rule or version can change the status of thousands of lines. */
export function useProjectMutation<TArgs, TResult>(projectId: string, fn: (args: TArgs) => Promise<TResult>) {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: fn,
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ['p', projectId] })
      queryClient.invalidateQueries({ queryKey: ['project', projectId] })
    },
  })
}

/** Follow a project's server-sent events: job progress goes straight into the
 *  jobs list, and anything that changes lines or voices triggers a refetch,
 *  at most once a second however fast a job is finishing lines. */
export function useProjectEvents(projectId: string) {
  const queryClient = useQueryClient()
  useEffect(() => {
    const source = new EventSource(`/api/projects/${encodeURIComponent(projectId)}/events`)
    let timer: ReturnType<typeof setTimeout> | null = null
    const refreshSoon = () => {
      if (timer) return
      timer = setTimeout(() => {
        timer = null
        queryClient.invalidateQueries({ queryKey: ['p', projectId] })
        queryClient.invalidateQueries({ queryKey: ['project', projectId] })
      }, 1000)
    }
    source.onmessage = (e) => {
      const event = JSON.parse(e.data) as { job?: Job; lines?: number[]; refresh?: boolean }
      if (event.job) {
        const job = event.job
        queryClient.setQueryData<{ jobs: Job[] }>(['jobs', projectId], (old) => {
          if (!old) return old
          const known = old.jobs.some((j) => j.id === job.id)
          return { jobs: known ? old.jobs.map((j) => (j.id === job.id ? job : j)) : [job, ...old.jobs] }
        })
      }
      if (event.lines || event.refresh) refreshSoon()
    }
    return () => {
      source.close()
      if (timer) clearTimeout(timer)
    }
  }, [projectId, queryClient])
}

/** The recent jobs of a project, kept current by useProjectEvents. */
export function useJobs(projectId: string) {
  return useQuery({ queryKey: ['jobs', projectId], queryFn: () => api.jobs(projectId) })
}

/** The newest job of a kind that is still going, such as a design run for one voice. */
export function useActiveJob(projectId: string, match: (job: Job) => boolean): Job | undefined {
  return useJobs(projectId).data?.jobs.find((j) => isActive(j) && match(j))
}

// What each screen was showing, kept while the app is open so that leaving a
// tab and coming back (or reloading the page) puts you where you were.
const memory = new Map<string, unknown>()

export function recall<T>(key: string, fallback: T): T {
  if (memory.has(key)) return memory.get(key) as T
  try {
    const raw = sessionStorage.getItem(key)
    if (raw !== null) return JSON.parse(raw) as T
  } catch { /* storage is blocked or holds something unreadable; start fresh */ }
  return fallback
}

export function remember(key: string, value: unknown) {
  memory.set(key, value)
  try {
    sessionStorage.setItem(key, JSON.stringify(value))
  } catch { /* storage is blocked or full; the in-memory copy still works */ }
}

/** Whether the speech engine can be used here, from the machine's setup check.
 *  Until it has been checked, assume it can. */
export function useSpeechReady(): boolean {
  const check = useQuery({ queryKey: ['setup-check'], queryFn: api.setupCheck, staleTime: 60_000 })
  const d = check.data
  if (!d?.verdict) return true             // not checked yet, or by a backend that doesn't say
  return d.verdict.level !== 'cannot' && !!d.envs.qwen?.found && d.models.filter((m) => m.name.startsWith('Qwen/')).every((m) => m.found)
}

/** Go to the Cast tab, open on one character with one of their voices selected. */
export function openInCast(projectId: string, who: string, voiceId: number) {
  remember(`cast:${projectId}:selected`, who)
  remember(`cast:${projectId}:voice`, voiceId)
  remember(`cast:${projectId}:unused`, null)
  window.location.hash = `#/p/${encodeURIComponent(projectId)}/cast`
}

/** useState that survives the component being taken off screen. */
export function useStored<T>(key: string, initial: T): [T, (value: T) => void] {
  const [value, setValue] = useState<T>(() => recall(key, initial))
  const set = useCallback((next: T) => {
    remember(key, next)
    setValue(next)
  }, [key])
  return [value, set]
}
