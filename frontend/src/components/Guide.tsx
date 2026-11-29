import { useEffect } from 'react'
import { STEPS, useGuide, useMachineGuide } from '../guide'
import { TAB_LABEL } from '../tabs'
import type { Tab } from '../tabs'

/** The guide's card for a project: the next step, on the tab where it's done,
 *  or a pointer to that tab. The control it means is outlined wherever it is. */
export default function GuideCard({ projectId, tab }: { projectId: string; tab: Tab }) {
  const g = useGuide(projectId)
  const { facts, flags, learn } = g

  // A step the project shows done is learned on this machine, so the next
  // project skips it.
  useEffect(() => {
    if (!g.guided || !facts || !flags) return
    const done = STEPS.filter((s) => s.done(facts, flags) && !flags.learned.includes(s.id)).map((s) => s.id)
    if (done.length) learn(...done)
  }, [g.guided, facts, flags, learn])

  if (!g.step) return null
  const step = g.step
  const here = step.tab === tab
  const href = `#/p/${encodeURIComponent(projectId)}${step.tab === 'script' ? '' : `/${step.tab}`}`
  return (
    <section className="card guide" aria-label="Guide">
      {here && step.target && <style>{`[data-guide="${step.target}"] { outline: 2px solid var(--accent); outline-offset: 2px; }`}</style>}
      <p className="guide-head">
        <span className="guide-n">{g.index + 1} of {g.total}</span> <strong>{step.title}</strong>
      </p>
      {here
        ? <p>{facts && step.text(facts)}</p>
        : <p>Next, on the <a href={href}>{TAB_LABEL[step.tab]} tab</a>: {step.title.toLowerCase()}.</p>}
      <div className="actions">
        <button className="link" onClick={() => learn(step.id)}>{step.id === 'next' ? 'Done' : 'I know this; skip it'}</button>
        <button className="link" onClick={() => g.change({ off: true })}>Skip the guide</button>
      </div>
    </section>
  )
}

/** A one-time note: what a place in the app is for, the first time someone gets there. */
export function FirstTimeNote({ id, children }: { id: string; children: React.ReactNode }) {
  const { flags, learn } = useMachineGuide()
  if (!flags || flags.off || flags.learned.includes(id)) return null
  return (
    <div className="card guide guide-note">
      {children}
      <div className="actions"><button className="link" onClick={() => learn(id)}>Got it</button></div>
    </div>
  )
}
