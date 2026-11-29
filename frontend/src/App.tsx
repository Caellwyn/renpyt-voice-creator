import { useSyncExternalStore } from 'react'
import './App.css'
import ProjectPage from './pages/ProjectPage'
import { TABS } from './tabs'
import type { Tab } from './tabs'
import ProjectsPage from './pages/ProjectsPage'

// Routes live in the URL hash, so the backend only ever serves index.html:
//   #/                 the list of projects
//   #/p/<id>           a project's script browser
//   #/p/<id>/<tab>     another of its screens (see tabs.ts)
//   #/p/<id>/lab/<n>   (an old link) the script, open on line n
// Links to screens that were merged into others still land somewhere sensible.
const MOVED: Record<string, Tab> = { voices: 'cast', review: 'script', lab: 'script' }

function useHash(): string {
  return useSyncExternalStore(
    (notify) => {
      window.addEventListener('hashchange', notify)
      return () => window.removeEventListener('hashchange', notify)
    },
    () => window.location.hash,
  )
}

export default function App() {
  const parts = useHash().replace(/^#\/?/, '').split('/').filter(Boolean).map(decodeURIComponent)
  if (parts[0] === 'p' && parts[1]) {
    const tab = MOVED[parts[2]] ?? parts[2]
    return <ProjectPage key={parts[1]} projectId={parts[1]} tab={TABS.includes(tab as Tab) ? tab as Tab : 'script'}
      arg={parts[3] ?? null} />
  }
  return <ProjectsPage />
}
