import { render, screen } from '@testing-library/react'
import { describe, expect, it } from 'vitest'

import { BlueprintPanel } from './BlueprintPanel'

describe('BlueprintPanel decorativeLabel default', () => {
  it('hides the chrome label from assistive tech by default', () => {
    render(
      <BlueprintPanel label="DOSSIER" index={1}>
        正文
      </BlueprintPanel>,
    )

    expect(screen.getByText('DOSSIER').parentElement).toHaveAttribute(
      'aria-hidden',
      'true',
    )
  })

  it('exposes the chrome label when decorativeLabel is false', () => {
    render(
      <BlueprintPanel label="DOSSIER" index={1} decorativeLabel={false}>
        正文
      </BlueprintPanel>,
    )

    expect(screen.getByText('DOSSIER').parentElement).not.toHaveAttribute(
      'aria-hidden',
    )
  })
})
