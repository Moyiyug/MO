import { describe, expect, it } from 'vitest'

import { activateWorkspacePanel, closeWorkspacePanel, resolveWorkspaceLayout } from './workspaceLayout'

const initial = { active: 'main', preferred: 'left', left: true, right: true } as const

function layout(width: number, available: number, selection = initial, reader = false, note = false) {
  return resolveWorkspaceLayout(width, available, selection, reader, note)
}

describe('workspace panel budget', () => {
  it('uses one panel below 1024 and when the actual container cannot fit a pair', () => {
    const source = activateWorkspacePanel(initial, 'left')
    expect(resolveWorkspaceLayout(900, 810, source, false, false).panels).toEqual(['left'])
    expect(resolveWorkspaceLayout(1200, 855, source, false, false).panels).toEqual(['left'])
    expect(layout(390, 358).panels).toEqual(['main'])
  })

  it('allows one side beside 520 pixels of chat in the middle width range', () => {
    expect(layout(1024, 896)).toMatchObject({ panels: ['left', 'main'], leftWidth: 320 })
    const studio = activateWorkspacePanel(initial, 'right')
    expect(resolveWorkspaceLayout(1024, 896, studio, true, true)).toMatchObject({
      panels: ['main', 'right'], rightWidth: 360,
    })
    expect(studio.left).toBe(true)
  })

  it('restores both selected sides when there is room for both open documents', () => {
    const studio = activateWorkspacePanel(initial, 'right')
    expect(resolveWorkspaceLayout(1440, 1312, studio, true, true).panels).toEqual(['main', 'right'])
    expect(resolveWorkspaceLayout(1920, 1792, studio, true, true)).toMatchObject({
      panels: ['left', 'main', 'right'], leftWidth: 400, rightWidth: 440,
    })
    expect(layout(1440, 1312).panels).toEqual(['left', 'main', 'right'])
  })
})

describe('workspace panel selection', () => {
  it.each([[1200, 860], [1600, 920]])('keeps both open documents reachable by switching at %ipx', (viewport, available) => {
    const studio = activateWorkspacePanel(initial, 'right')
    expect(resolveWorkspaceLayout(viewport, available, studio, true, true)).toMatchObject({ compact: true, panels: ['right'] })
    const sources = activateWorkspacePanel(studio, 'left')
    expect(resolveWorkspaceLayout(viewport, available, sources, true, true)).toMatchObject({ compact: true, panels: ['left'] })
    const main = activateWorkspacePanel(sources, 'main')
    expect(resolveWorkspaceLayout(viewport, available, main, true, true).panels).toEqual(['main'])
  })

  it('keeps the active side reachable even when only the other side can fit beside chat', () => {
    const studio = activateWorkspacePanel(initial, 'right')
    expect(resolveWorkspaceLayout(1600, 1000, studio, true, true)).toMatchObject({ compact: true, panels: ['right'] })
    const main = activateWorkspacePanel(studio, 'main')
    expect(resolveWorkspaceLayout(1600, 1000, main, true, true).panels).toEqual(['left', 'main'])
  })

  it('keeps the other side selected when closing and gives the reopened side priority', () => {
    const studio = activateWorkspacePanel(initial, 'right')
    const closed = closeWorkspacePanel(studio, 'right')
    expect(resolveWorkspaceLayout(1200, 960, closed, true, true).panels).toEqual(['left', 'main'])
    const reopened = activateWorkspacePanel(closed, 'right')
    expect(resolveWorkspaceLayout(1200, 960, reopened, true, true).panels).toEqual(['main', 'right'])
  })
})