import settingsLateSave from './settings-late-save.mjs'

export default async function settingsLostSave(page, options) {
  return settingsLateSave(page, { ...options, lostResponse: true })
}
