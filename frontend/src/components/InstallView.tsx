import { useQuery } from '@tanstack/react-query'
import { api } from '../api'
import { useActiveJob, useProjectMutation } from '../hooks'
import { ErrorNote, JobProgress } from './bits'

function megabytes(bytes: number): string {
  return bytes < 1024 * 1024 ? `${Math.max(1, Math.round(bytes / 1024))} KB` : `${(bytes / 1024 / 1024).toFixed(1)} MB`
}

export default function InstallView({ projectId }: { projectId: string }) {
  const status = useQuery({ queryKey: ['p', projectId, 'install'], queryFn: () => api.installStatus(projectId) })
  const install = useProjectMutation(projectId, () => api.install(projectId))
  const uninstall = useProjectMutation(projectId, () => api.uninstall(projectId))
  const exportPack = useProjectMutation(projectId, () => api.exportPack(projectId))
  const job = useActiveJob(projectId, (j) => j.type === 'install' || j.type === 'export')
  const s = status.data
  if (status.isError) return <div className="pad"><ErrorNote error={status.error} /></div>
  if (!s) return <p className="muted pad">Loading…</p>
  return (
    <div className="install-page">
      <section className="card">
        <h2>Install into the game</h2>
        <p>
          <strong>{s.ready.toLocaleString()}</strong> lines have audio ready ({megabytes(s.size_bytes)}).
          {' '}{s.installed > 0
            ? <>{s.installed.toLocaleString()} clips are installed in the game now.</>
            : <>Nothing is installed in the game yet.</>}
        </p>
        <p>
          Installing only adds files, and <strong>Remove from the game</strong> takes every one of them out again,
          so try it whenever you like: install a scene, play it in the game, come back and change it.
        </p>
        <p className="muted small">
          It copies each line's chosen clip to <code>game/voice/</code> in {s.game_path} and adds one small script,
          <code>rvc_voice_hook.rpy</code>, that plays them. The game's own scripts are not edited. Lines with no clip
          stay silent.
        </p>
        {s.warnings.map((w) => <p key={w} className="warn">{w}</p>)}
        {job ? <JobProgress job={job} /> : (
          <div className="actions">
            <button className="primary" data-guide="install" onClick={() => install.mutate(undefined)} disabled={s.ready === 0 || install.isPending}>
              {s.installed > 0 ? 'Update the installed audio' : 'Install'}
            </button>
            {(s.installed > 0 || s.hook_installed) && (
              <button onClick={() => uninstall.mutate(undefined)} disabled={uninstall.isPending}>Remove from the game</button>
            )}
          </div>
        )}
        {uninstall.data && <p className="muted">Removed {uninstall.data.removed.toLocaleString()} clips.</p>}
        {(install.isError || uninstall.isError) && <ErrorNote error={install.error ?? uninstall.error} />}
      </section>

      <section className="card">
        <h2>Voice pack</h2>
        <p>
          A zip of the same clips and script, for someone else's copy of the game. They unpack it into the game's folder.
        </p>
        <div className="actions">
          <button onClick={() => exportPack.mutate(undefined)} disabled={s.ready === 0 || exportPack.isPending || !!job}>
            Build a voice pack
          </button>
          <span className="muted small">About {megabytes(s.size_bytes)}.</span>
        </div>
        {s.packs.length > 0 && (
          <ul className="packs">
            {s.packs.map((p) => (
              <li key={p.name}>
                <a href={`/api/projects/${encodeURIComponent(projectId)}/exports/${encodeURIComponent(p.name)}`}>{p.name}</a>
                <span className="muted small"> {megabytes(p.size_bytes)}</span>
              </li>
            ))}
          </ul>
        )}
        {exportPack.isError && <ErrorNote error={exportPack.error} />}
      </section>

      <section className="card">
        <h2>Model licences</h2>
        <p className="muted small">Check these before sharing audio made with a model.</p>
        <ul>
          <li><strong>Qwen3-TTS</strong> (Base, VoiceDesign, CustomVoice): Apache 2.0. Commercial use is allowed.</li>
        </ul>
      </section>
    </div>
  )
}
