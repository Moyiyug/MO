import { render } from '@testing-library/react'
import { describe, expect, it } from 'vitest'

import { WelcomeStaticBackdrop } from './WelcomeStaticBackdrop'

describe('WelcomeStaticBackdrop', () => {
  it('keeps a structural CSS fallback without duplicating raster artwork', () => {
    const { container } = render(<WelcomeStaticBackdrop />)

    expect(container.querySelectorAll('img')).toHaveLength(0)
    expect(container.querySelector('[data-testid="welcome-static-backdrop"]')).toBe(
      container.firstElementChild,
    )
  })
})
