import { useCallback } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { api } from './api'
import type { Guide, GuideFacts } from './api'
import type { Tab } from './tabs'

/** The guide walks a new user through one scene, start to finish, then lets
 *  go. Each step says what to do next and why, on the tab where it's done,
 *  and is done when the project shows it (counted by the server), or when the
 *  person says they know it. What they've learned is kept per machine, so a
 *  second project skips it. It guides only a project with a first scene
 *  chosen; directions stay out of sight until their chapter. */
export type Step = {
  id: string
  tab: Tab
  title: string
  text: (f: GuideFacts) => string
  /** The control to point at: an element with a matching data-guide attribute. */
  target?: string
  done: (f: GuideFacts, m: Guide) => boolean
}

const names = (list: string[]) =>
  list.length <= 2 ? list.join(' and ') : `${list.slice(0, -1).join(', ')} and ${list[list.length - 1]}`

export const STEPS: Step[] = [
  {
    id: 'cast', tab: 'cast', title: 'Give each character a voice', target: 'new-voice',
    text: (f) => `${names(f.needs_voice ?? [])} ${(f.needs_voice ?? []).length === 1 ? 'needs' : 'need'} a voice for “${f.scene}”. `
      + 'Pick a character on the left and press New voice for …. Their first voice speaks all of their lines; '
      + 'later you can give them a different voice for one scene, or one line.',
    done: (f) => (f.needs_voice ?? []).length === 0,
  },
  {
    id: 'voices', tab: 'cast', title: 'Give each voice its reference clip', target: 'design',
    text: (f) => `${names(f.needs_clip ?? [])} ${(f.needs_clip ?? []).length === 1 ? 'has' : 'have'} no reference clip yet. `
      + 'The clip decides how the character sounds in every line, so this is the step to take time over. '
      + 'Describe how the voice sounds, write a reference sentence they would say in their usual mood, then Design candidates: '
      + 'make four or more, since each comes out different. Try them all on lines from this scene, and press Use as the voice on '
      + 'the one that fits. A character who later needs another sound gets a second voice of their own.',
    done: (f) => (f.needs_voice ?? []).length === 0 && (f.needs_clip ?? []).length === 0,
  },
  {
    id: 'voice-scene', tab: 'script', title: 'Voice the scene', target: 'voice-missing',
    text: (f) => `With “${f.scene}” chosen in the tree, press Voice what's missing. You're told how many lines and roughly how long; `
      + 'the voicing runs in the background, and the Jobs tab follows it.',
    done: (f) => (f.voiced ?? 0) > 0,
  },
  {
    id: 'listen', tab: 'script', title: 'Listen, and retake what sounds wrong', target: 'play',
    text: () => 'Press Play to hear the scene through. When a line sounds wrong, click it and press Make another take (or R): '
      + 'each take comes out a little different. Use this one on the best, and Approve it (A) to lock it.',
    done: (f, m) => !!f.retaken && m.learned.includes('played'),
  },
  {
    id: 'direct-one', tab: 'script', title: 'Tell a line how to be said', target: 'direction',
    text: () => 'Still not the delivery you want? Give the line a direction: in its panel, Write a direction, one sentence an actor '
      + 'could act on, such as “Quietly, holding back tears”. Then Make another take and compare. Try it on a second line too.',
    done: (f) => f.hand_directions >= 2,
  },
  {
    id: 'auto-director', tab: 'script', title: 'Let the director draft the rest', target: 'direct',
    text: () => 'Directing every line by hand takes a while. The director, a language model, can draft them: Direct this scene… '
      + 'reads the whole scene first, then directs each line, in a few minutes, and keeps the directions you wrote. '
      + 'It sees only one scene, so open What the director is told and say what the story is and where this scene sits. '
      + 'Then Voice what’s missing redoes the lines whose directions changed.',
    done: (f) => f.model_directions > 0,
  },
  {
    id: 'install', tab: 'install', title: 'Hear it in the game', target: 'install',
    text: () => 'Install copies the clips into the game and adds one small script that plays them. Remove from the game takes all '
      + 'of it out again, so try it whenever you like: play the scene in the game, come back, and change what you want.',
    done: (f) => f.installed,
  },
  {
    id: 'next', tab: 'script', title: 'One scene, start to finish',
    text: () => 'That’s the whole round: voices, voicing, listening, directing, and hearing it in the game. Choose the next scene '
      + 'in the tree; the steps are the same. Selecting several lines (Shift-click, Ctrl-click) changes them all at once. '
      + 'For long runs you won’t listen to straight away, Whisper can check clips for the wrong words (Check … unchecked '
      + 'clips, in the Voice step); it only catches clips that are badly broken. '
      + 'The guide steps back now; Settings can bring it back.',
    done: (_f, m) => m.learned.includes('next'),
  },
]

const DIRECTING = STEPS.findIndex((s) => s.id === 'direct-one')

/** The machine's guide flags, and a way to record a step as learned. */
export function useMachineGuide() {
  const queryClient = useQueryClient()
  const flags = useQuery({ queryKey: ['guide'], queryFn: api.guide, staleTime: 30_000 })
  const change = useMutation({
    mutationFn: api.changeGuide,
    onSuccess: (g) => queryClient.setQueryData(['guide'], g),
  })
  const { mutate } = change
  const learned = flags.data?.learned
  const learn = useCallback((...ids: string[]) => {
    const fresh = ids.filter((id) => !(learned ?? []).includes(id))
    if (flags.data && fresh.length) mutate({ learned: fresh })
  }, [flags.data, learned, mutate])
  return { flags: flags.data, learn, change: mutate }
}

/** Where a project stands in the guide: its current step, if any, and whether
 *  directing is in sight yet. */
export function useGuide(projectId: string) {
  const machine = useMachineGuide()
  const facts = useQuery({ queryKey: ['p', projectId, 'guide'], queryFn: () => api.projectGuide(projectId) })
  const m = machine.flags
  const f = facts.data
  const guided = !!m && !!f && !m.off && !!f.scene
  const index = guided ? STEPS.findIndex((s) => !s.done(f, m) && !m.learned.includes(s.id)) : -1
  const step = index >= 0 ? STEPS[index] : null
  // Directing waits for its chapter in a guided project. Anyone who skipped the
  // guide, has directed before, or isn't being guided sees it all along.
  const directions = !guided || f.hand_directions > 0 || f.model_directions > 0
    || m.learned.includes('direct-one') || index === -1 || index >= DIRECTING
  return { ...machine, facts: f, guided, step, index, total: STEPS.length, directions }
}
