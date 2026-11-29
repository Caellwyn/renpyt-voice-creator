// The screens inside a project, in the order they appear in the header.
export const TABS = ['script', 'cast', 'lab', 'review', 'jobs', 'install', 'settings'] as const
export type Tab = typeof TABS[number]
export const TAB_LABEL: Record<Tab, string> = {
  script: 'Script', cast: 'Cast', lab: 'Lab', review: 'Review', jobs: 'Jobs',
  install: 'Install', settings: 'Settings',
}
