// Types and calls for the backend's JSON API.

export type Status = 'unvoiced' | 'voiced' | 'stale' | 'flagged' | 'approved' | 'skipped'
export type Counts = Partial<Record<Status | 'total', number>>

export type Job = {
  id: number
  type: string
  title: string
  status: 'queued' | 'running' | 'paused' | 'done' | 'failed' | 'cancelled'
  progress: number | null
  done: number | null
  total: number | null
  message: string | null
  created_at: string
  started_at: string | null
  finished_at: string | null
  log?: string
  /** What the job is about, when it is about one voice, candidate or a few lines. */
  voice_id?: number
  candidate_id?: number
  line_ids?: number[]
}

export const isActive = (job: Job | null | undefined) =>
  !!job && (job.status === 'queued' || job.status === 'running' || job.status === 'paused')

export type GpuStatus = {
  gpu: { name: string; vram_used_mb: number; vram_total_mb: number; utilization: number; power_w: number | null; temp_c: number | null } | null
  tts_model: string | null
  ollama_models: string[]
}

export type EngineInfo = { label: string; summary: string; env: string; capabilities: string[] }

export type Settings = {
  envs: Record<string, { python: string }>
  ollama: { url: string; model: string }
  audio: { target_lufs: number }
  generation: { lines_at_once: number }
  qa: { whisper_model: string; max_word_error_rate: number; auto: boolean; quiet_seconds: number }
  language: string
}

export type SettingsInfo = {
  settings: Settings
  path: string
  envs: Record<string, { python: string; found: boolean }>
  engines: Record<string, EngineInfo>
}

export type GeneratePlan = {
  lines: number
  left_out: Partial<Record<'skipped' | 'no_voice' | 'no_reference' | 'approved', number>>
  engine: string
  engine_label: string
  uses_directions: boolean
  undirected: number
  /** Lines with a direction whose clip was made by an engine that ignores directions. */
  ignoring_direction: number
  including_ignoring: boolean
  estimated_minutes: number
}

export type DirectionStatus = {
  speakable: number
  directed: number
  uses_directions: boolean
  engine_label: string
  model: string
}

export type SetupState = {
  uv: boolean
  envs: Record<string, { python: string; found: boolean; managed: boolean; partial: boolean; optional: boolean }>
  models: { name: string; found: boolean; optional: boolean }[]
  ollama: { running: boolean; model: string; has_model: boolean; url: string }
  gpu: boolean
  gpu_info: { name: string; vram_gb: number | null; driver: string } | null
  memory_gb: number | null
  space: { what: string; needs_gb: number; free_gb: number | null; drive: string }[]
  verdict: { level: 'ready' | 'slow' | 'cannot'; problems: string[]; note: string | null }
  report: string[]
  guide: Guide
}

export type Guide = { off: boolean; learned: string[]; accepted_slow: boolean }
/** Where a project's first scene stands, for the guide. */
export type GuideFacts = {
  scene: string | null
  file: string | null
  installed: boolean
  hand_directions: number
  model_directions: number
  needs_voice?: string[]
  needs_clip?: string[]
  lines?: number
  voiced?: number
  retaken?: boolean
}
export type SetupRun = { running: boolean; started: boolean; exit_code: number | null; log: string[] }
export type PullState = { running: boolean; model: string | null; status: string | null; completed: number; total: number; error: string | null }
export type SceneSuggestion = {
  label: string
  file: string
  lines: number
  speaker_count: number
  speakers: string[]
  first_line: string | null
  story: number | null
}

export type AnnotatePlan = { scenes: number; lines: number; model: string; /** chosen lines a person directed, left alone */ kept?: number }
export type SceneInfo = {
  label: string
  file: string
  notes: string | null
  notes_source: string | null
  context: string | null // a person's account of where the scene sits in the story
}

export type Orphan = {
  line_id: number
  ident: string
  file: string
  label: string
  text: string
  takes: number
  match: { line_id: number; text: string; line_no: number; similarity: number; same_words: boolean } | null
}

export type TextRule = { id: number; kind: 'say' | 'skip'; pattern: string; replacement: string | null }

export type InstallStatus = {
  ready: number
  size_bytes: number
  installed: number
  hook_installed: boolean
  warnings: string[]
  game_path: string
  packs: { name: string; size_bytes: number }[]
}

export type Audition = { line_id: number; text: string; duration: number; audio: string }

export type Project = {
  id: string
  name: string
  game_path: string
  renpy_version: string | null
  launcher: string | null
  python_path: string | null
  extracted_at: string | null
  default_engine: string
  installed_at: string | null
  folder: string
  story_brief: string | null // what the director model is told about the whole story
  counts: Counts
  extract_job: Job | null
  /** The scene chosen to start with; '' when choosing was put off; null when never asked. */
  first_scene: string | null
  voices: number
}

export type Detected = {
  game_path: string
  name: string
  launcher: string | null
  python: string | null
  renpy_version: string | null
  has_source: boolean
  problems: string[]
}

export type TreeLabel = { label: string; counts: Counts }
export type TreeFile = { file: string; counts: Counts; labels: TreeLabel[] }

export type Line = {
  id: number
  ident: string
  file: string
  line_no: number
  label: string
  order: number
  who: string
  text: string
  status: Status
  voice_id: number | null
  thought: boolean
  skip_reason: string | null
  flags: string[]
  direction?: string | null
  audio?: string | null
  take_id?: number | null
  qa_flags?: string[]
  checked?: boolean // Whisper has listened to the clip in use
}

export type StaleReason = { kind: string; detail: string }

export type Take = {
  id: number
  status: 'candidate' | 'selected' | 'rejected'
  approved: boolean
  engine: string
  model: string | null
  text_sent: string
  instruction_sent: string | null
  duration: number | null
  source: string | null
  created_at: string
  voice_version: string
  voice_version_id: number | null
  transcript: string | null
  qa_flags: { kind: string; detail: string }[]
  stale_reasons: StaleReason[]
  audio: string
  /** How it differs from what the line would be voiced with now. */
  differs: { words: boolean; direction: boolean }
  /** What it was asked for, when it was tried in the line panel's variations. */
  lab: { text: string; direction: string; pace: string; engine: string; version_id: number } | null
}

export type Annotation = {
  id: number
  emotion: string | null
  pace: string | null
  direction: string | null
  source: string
  is_current: boolean
}

export type LineDetail = Line & {
  raw: string
  spoken: string
  spoken_default: string
  spoken_override: string | null
  emphasis: string[]
  scene: { label: string; notes: string | null; notes_source: string | null }
  own_rule: { id: number; voice_id: number | null; thought: boolean } | null
  annotations: Annotation[]
  takes: Take[]
}

export type Speaker = {
  who: string
  display_name: string | null
  color: string | null
  lines: number
  speakable: number
  unassigned: number
  voices: Record<string, number>
  /** The voices on this character's roster: the ones offered for them first. */
  roster: number[]
}

export type SpeakerLabel = {
  label: string
  file: string
  lines: number
  voices: Record<string, number> // keyed by voice ID, or 'none'
}

export type RuleInput = {
  who: string
  voice_id: number | null
  scope: 'global' | 'file' | 'label' | 'lines'
  file?: string | null
  label?: string | null
  first_line?: number | null
  last_line?: number | null
  thought?: boolean
  note?: string | null
}

export type RulePreview = {
  matching: number
  sample: { file: string; line_no: number; label: string; text: string }[]
}

export type Candidate = {
  id: number
  label: string
  number: number | null
  used_as: number[] // the version numbers made from this clip
  is_current: boolean
  ref_text: string | null
  design_description: string | null
  design_engine: string | null
  origin: 'designed' | 'uploaded' | 'imported'
  note: string | null
  created_at: string
  audio: string
  auditions: Audition[]
}

export type VoiceInput = {
  name?: string
  description?: string | null
  annotator_brief?: string | null
  notes?: string | null
  ref_text?: string | null
}

export type VoiceRule = {
  id: number
  voice_id: number | null
  matching?: number
  who: string
  scope: 'global' | 'file' | 'label' | 'lines'
  file: string | null
  label: string | null
  first_line: number | null
  last_line: number | null
  thought: boolean
  note: string | null
}

export type VoiceVersion = {
  id: number
  number: number
  is_current: boolean
  ref_text: string | null
  design_description: string | null
  design_engine: string | null
  note: string | null
  candidate_label: string | null
  artifacts: string[]
  created_at: string
  selected_takes: number
  takes: number
  audio: string
}

export type Voice = {
  id: number
  name: string
  description: string | null
  annotator_brief: string | null
  notes: string | null
  ref_text: string | null
  speakable_lines: number
  /** The characters whose roster this voice is on. */
  cast: string[]
  rules: VoiceRule[]
  candidates: Candidate[]
  versions: VoiceVersion[]
}

export type LineFilters = {
  file?: string
  label?: string
  status: Status[]
  who?: string // '' means narration; undefined means everyone
  voice?: string // a voice ID, or 'none'
  q?: string
}

async function request<T>(path: string, body?: unknown, method?: string): Promise<T> {
  let init: RequestInit | undefined
  if (body instanceof Blob) init = { method: method ?? 'POST', body }
  else if (body !== undefined) {
    init = { method: method ?? 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) }
  } else if (method) init = { method }
  const res = await fetch(`/api${path}`, init)
  if (!res.ok) {
    let detail = `The server answered ${res.status}.`
    try {
      const data = await res.json()
      if (typeof data.detail === 'string') detail = data.detail
    } catch { /* not JSON; keep the generic message */ }
    throw new Error(detail)
  }
  return res.json()
}

const enc = encodeURIComponent

export const PAGE_SIZE = 200
/** The most lines one selection on the Script tab can hold. */
export const MOST_PICKED = 5000

export type BulkAction = 'voice' | 'approve' | 'unapprove' | 'reject' | 'skip' | 'unskip' | 'clear_takes'

export function linesQuery(filters: LineFilters, page: number): string {
  const p = new URLSearchParams()
  if (filters.file) p.set('file', filters.file)
  if (filters.label) p.set('label', filters.label)
  for (const s of filters.status) p.append('status', s)
  if (filters.who !== undefined) p.set('who', filters.who)
  if (filters.voice) p.set('voice', filters.voice)
  if (filters.q) p.set('q', filters.q)
  p.set('offset', String(page * PAGE_SIZE))
  p.set('limit', String(PAGE_SIZE))
  return p.toString()
}

export const api = {
  health: () => request<{ status: string; version: string }>('/health'),
  projects: () => request<{ projects: Project[]; root: string }>('/projects'),
  detect: (gamePath: string) => request<Detected>(`/detect?game_path=${enc(gamePath)}`),
  createProject: (game_path: string, name: string) => request<Project>('/projects', { game_path, name }),
  project: (id: string) => request<Project>(`/projects/${enc(id)}`),
  extract: (id: string) => request<Job>(`/projects/${enc(id)}/extract`, {}),
  tree: (id: string) => request<{ files: TreeFile[] }>(`/projects/${enc(id)}/tree`),
  /** The next line shown that has a clip: from line `start`, or after line `after`. */
  nextClip: (id: string, filters: LineFilters, from: { start?: number; after?: number }) => {
    const p = new URLSearchParams(linesQuery(filters, 0))
    if (from.start !== undefined) p.set('start', String(from.start))
    if (from.after !== undefined) p.set('after', String(from.after))
    return request<{ line: Line | null; index: number | null }>(`/projects/${enc(id)}/lines/next-clip?${p}`)
  },
  lines: (id: string, filters: LineFilters, page: number) =>
    request<{ total: number; offset: number; lines: Line[] }>(
      `/projects/${enc(id)}/lines?${linesQuery(filters, page)}`),
  lineIds: (id: string, filters: LineFilters, offset: number, limit: number) => {
    const p = new URLSearchParams(linesQuery(filters, 0))
    p.set('offset', String(offset))
    p.set('limit', String(limit))
    return request<{ total: number; ids: number[] }>(`/projects/${enc(id)}/line-ids?${p}`)
  },
  bulk: (id: string, body: { line_ids: number[]; action: BulkAction; voice?: string; thought?: boolean }) =>
    request<{ changed: number; left_alone: Record<string, number> }>(`/projects/${enc(id)}/lines/bulk`, body),
  line: (id: string, lineId: number) => request<LineDetail>(`/projects/${enc(id)}/lines/${lineId}`),
  speakers: (id: string, label?: string) =>
    request<{ speakers: Speaker[] }>(`/projects/${enc(id)}/speakers${label ? `?label=${enc(label)}` : ''}`),
  speakersOf: (id: string, lineIds: number[]) =>
    request<{ who: string[] }>(`/projects/${enc(id)}/lines/speakers`, { line_ids: lineIds }),
  addToRoster: (id: string, body: { who: string; voice_id?: number; name?: string; copy_brief_from?: number }) =>
    request<{ id: number; name: string; assigned: boolean }>(`/projects/${enc(id)}/roster`, body),
  removeFromRoster: (id: string, who: string, voiceId: number) =>
    request<unknown>(`/projects/${enc(id)}/roster?who=${enc(who)}&voice_id=${voiceId}`, undefined, 'DELETE'),
  voices: (id: string) => request<{ voices: Voice[] }>(`/projects/${enc(id)}/voices`),
  speakerLabels: (id: string, who: string) =>
    request<{ labels: SpeakerLabel[] }>(`/projects/${enc(id)}/speakers/labels?who=${enc(who)}`),
  rules: (id: string) => request<{ rules: VoiceRule[] }>(`/projects/${enc(id)}/rules`),
  previewRule: (id: string, rule: RuleInput) => request<RulePreview>(`/projects/${enc(id)}/rules/preview`, rule),
  saveRule: (id: string, rule: RuleInput) => request<VoiceRule>(`/projects/${enc(id)}/rules`, rule),
  deleteRule: (id: string, ruleId: number) => request<unknown>(`/projects/${enc(id)}/rules/${ruleId}`, undefined, 'DELETE'),
  createVoice: (id: string, voice: VoiceInput) => request<{ id: number; name: string }>(`/projects/${enc(id)}/voices`, voice),
  updateVoice: (id: string, voiceId: number, voice: VoiceInput) =>
    request<{ id: number; name: string }>(`/projects/${enc(id)}/voices/${voiceId}`, voice, 'PATCH'),
  deleteVoice: (id: string, voiceId: number) => request<unknown>(`/projects/${enc(id)}/voices/${voiceId}`, undefined, 'DELETE'),
  uploadCandidate: (id: string, voiceId: number, file: File, refText: string) =>
    request<Candidate>(`/projects/${enc(id)}/voices/${voiceId}/candidates/upload?filename=${enc(file.name)}&ref_text=${enc(refText)}`, file),
  updateCandidate: (id: string, candidateId: number, ref_text: string) =>
    request<Candidate>(`/projects/${enc(id)}/candidates/${candidateId}`, { ref_text }, 'PATCH'),
  deleteCandidate: (id: string, candidateId: number) =>
    request<unknown>(`/projects/${enc(id)}/candidates/${candidateId}`, undefined, 'DELETE'),
  promotePreview: (id: string, voiceId: number) =>
    request<{ takes_going_stale: number }>(`/projects/${enc(id)}/voices/${voiceId}/promote-preview`),
  promoteCandidate: (id: string, candidateId: number) =>
    request<{ version_id: number; number: number; takes_gone_stale: number }>(`/projects/${enc(id)}/candidates/${candidateId}/promote`, {}),
  makeCurrent: (id: string, versionId: number) =>
    request<unknown>(`/projects/${enc(id)}/voice-versions/${versionId}/make-current`, {}),
  deleteVersion: (id: string, versionId: number) =>
    request<unknown>(`/projects/${enc(id)}/voice-versions/${versionId}`, undefined, 'DELETE'),
  deleteProject: (id: string) => request<{ ok: boolean }>(`/projects/${enc(id)}`, undefined, 'DELETE'),
  updateProject: (id: string, changes: { name?: string; default_engine?: string; story_brief?: string; first_scene?: string }) =>
    request<Project>(`/projects/${enc(id)}`, changes, 'PATCH'),
  updateLine: (id: string, lineId: number, changes: { spoken_override?: string; skip?: boolean }) =>
    request<LineDetail>(`/projects/${enc(id)}/lines/${lineId}`, changes, 'PATCH'),
  jobs: (id: string) => request<{ jobs: Job[] }>(`/projects/${enc(id)}/jobs`),
  job: (id: string, jobId: number) => request<Job>(`/projects/${enc(id)}/jobs/${jobId}`),
  controlJob: (id: string, jobId: number, action: 'pause' | 'resume' | 'cancel') =>
    request<Job>(`/projects/${enc(id)}/jobs/${jobId}/${action}`, {}),
  gpu: () => request<GpuStatus>('/gpu'),
  ollamaModels: () => request<{ models: string[]; error: string | null }>('/ollama/models'),
  pickFolder: (start: string) => request<{ path: string | null }>('/pick-folder', { start }),
  directionStatus: (id: string, scope: { file?: string; label?: string }) => {
    const p = new URLSearchParams()
    if (scope.file) p.set('file', scope.file)
    if (scope.label) p.set('label', scope.label)
    return request<DirectionStatus>(`/projects/${enc(id)}/direction-status?${p}`)
  },
  settings: () => request<SettingsInfo>('/settings'),
  saveSettings: (changes: unknown) => request<SettingsInfo>('/settings', changes, 'PUT'),
  generate: (id: string, body: { filter: Partial<LineFilters> & { line_ids?: number[] }; which?: string; engine?: string; dry_run?: boolean; check?: boolean; include_ignoring?: boolean }) =>
    request<{ plan: GeneratePlan; job: Job | null }>(`/projects/${enc(id)}/generate`, body),
  design: (id: string, voiceId: number, n: number) => request<Job>(`/projects/${enc(id)}/voices/${voiceId}/design`, { n }),
  voiceLabels: (id: string, voiceId: number) =>
    request<{ labels: { label: string; lines: number }[] }>(`/projects/${enc(id)}/voices/${voiceId}/labels`),
  audition: (id: string, candidateId: number, label: string, count: number) =>
    request<Job>(`/projects/${enc(id)}/candidates/${candidateId}/audition`, { label, count }),
  /** Every candidate of a voice says the same lines from one scene, in one job. */
  auditionAll: (id: string, voiceId: number, label: string) =>
    request<Job>(`/projects/${enc(id)}/voices/${voiceId}/audition-all`, { label }),
  takeAction: (id: string, takeId: number, action: 'select' | 'reject' | 'approve' | 'unapprove') =>
    request<{ ok: boolean; line_id: number }>(`/projects/${enc(id)}/takes/${takeId}/${action}`, {}),
  deleteTake: (id: string, takeId: number) =>
    request<{ ok: boolean; line_id: number }>(`/projects/${enc(id)}/takes/${takeId}`, undefined, 'DELETE'),
  deleteUnusedTakes: (id: string, lineId: number) =>
    request<{ ok: boolean; deleted: number }>(`/projects/${enc(id)}/lines/${lineId}/takes`, undefined, 'DELETE'),
  annotate: (id: string, body: { label?: string; file?: string; line_ids?: number[]; redo?: boolean; dry_run?: boolean }) =>
    request<{ plan: AnnotatePlan; job: Job | null }>(`/projects/${enc(id)}/annotate`, body),
  saveAnnotation: (id: string, lineId: number, body: { emotion: string; pace: string; direction: string }) =>
    request<unknown>(`/projects/${enc(id)}/lines/${lineId}/annotation`, body, 'PUT'),
  scene: (id: string, label: string) => request<SceneInfo>(`/projects/${enc(id)}/scenes/${enc(label)}`),
  saveScene: (id: string, label: string, changes: { notes?: string; context?: string }) =>
    request<SceneInfo>(`/projects/${enc(id)}/scenes/${enc(label)}`, changes, 'PUT'),
  lab: (id: string, body: { line_id: number; text: string; direction: string; pace: string; engine: string; version_id: number; count: number }) =>
    request<Job>(`/projects/${enc(id)}/lab`, body),
  promoteTake: (id: string, takeId: number) =>
    request<{ ok: boolean; line_id: number }>(`/projects/${enc(id)}/takes/${takeId}/promote`, { keep_settings: true }),
  /** Check clips with Whisper (by default, ones not checked yet); dry_run only counts them. */
  qa: (id: string, filter: { file?: string; label?: string }, dry_run = false) =>
    request<{ clips: number; job: Job | null; whisper?: boolean }>(`/projects/${enc(id)}/qa`, { filter, dry_run }),
  orphans: (id: string) => request<{ orphans: Orphan[] }>(`/projects/${enc(id)}/update/orphans`),
  carryOver: (id: string, from_line_id: number, to_line_id: number) =>
    request<unknown>(`/projects/${enc(id)}/update/carry`, { from_line_id, to_line_id }),
  archiveOrphans: (id: string, line_ids: number[]) =>
    request<{ archived: number }>(`/projects/${enc(id)}/update/archive`, { line_ids }),
  textRules: (id: string) => request<{ rules: TextRule[] }>(`/projects/${enc(id)}/text-rules`),
  addTextRule: (id: string, rule: { kind: 'say' | 'skip'; pattern: string; replacement?: string }) =>
    request<{ lines_changed: number }>(`/projects/${enc(id)}/text-rules`, rule),
  deleteTextRule: (id: string, ruleId: number) =>
    request<{ lines_changed: number }>(`/projects/${enc(id)}/text-rules/${ruleId}`, undefined, 'DELETE'),
  setupCheck: () => request<SetupState>('/setup/check'),
  setupRun: (whisper = false) => request<SetupRun>('/setup/run', { whisper }),
  setupRunStatus: () => request<SetupRun>('/setup/run'),
  ollamaPull: (model?: string) => request<PullState>('/ollama/pull', { model }),
  ollamaPullStatus: () => request<PullState>('/ollama/pull'),
  guide: () => request<Guide>('/guide'),
  projectGuide: (id: string) => request<GuideFacts>(`/projects/${enc(id)}/guide`),
  changeGuide: (changes: { off?: boolean; learned?: string[]; forget?: boolean; accepted_slow?: boolean }) =>
    request<Guide>('/guide', changes, 'PATCH'),
  sceneSuggestions: (id: string) =>
    request<{ beginning: SceneSuggestion | null; easy: SceneSuggestion[]; story_known: boolean }>(`/projects/${enc(id)}/scene-suggestions`),
  installStatus: (id: string) => request<InstallStatus>(`/projects/${enc(id)}/install`),
  install: (id: string) => request<Job>(`/projects/${enc(id)}/install`, {}),
  uninstall: (id: string) => request<{ removed: number }>(`/projects/${enc(id)}/uninstall`, {}),
  exportPack: (id: string) => request<Job>(`/projects/${enc(id)}/export`, {}),
}

export const STATUS_LABEL: Record<Status, string> = {
  unvoiced: 'Unvoiced',
  voiced: 'Voiced',
  stale: 'Out of date',
  flagged: 'Flagged',
  approved: 'Approved',
  skipped: 'Skipped',
}

export const STATUS_ORDER: Status[] = ['unvoiced', 'voiced', 'stale', 'flagged', 'approved', 'skipped']

/** Lines that should end up with audio: everything that isn't skipped. */
export function speakable(c: Counts): number {
  return (c.unvoiced ?? 0) + voiced(c) + (c.stale ?? 0)
}

/** Lines whose audio is current: voiced, approved, or voiced with a check flag to look at. */
export function voiced(c: Counts): number {
  return (c.voiced ?? 0) + (c.approved ?? 0) + (c.flagged ?? 0)
}
