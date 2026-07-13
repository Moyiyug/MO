import { screen } from '@testing-library/react'
import { describe, expect, it } from 'vitest'
import { renderWithProviders } from './renderWithProviders'

describe('renderWithProviders', () => {
  it('renders children under an isolated query client', () => {
    renderWithProviders(<p>MO test surface</p>)
    expect(screen.getByText('MO test surface')).toBeInTheDocument()
  })
})
