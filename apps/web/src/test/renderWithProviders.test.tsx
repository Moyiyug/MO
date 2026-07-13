import { useQueryClient, type QueryClient } from '@tanstack/react-query'
import { screen } from '@testing-library/react'
import { describe, expect, it } from 'vitest'
import { renderWithProviders } from './renderWithProviders'

function QueryClientProbe({
  label,
  onClient,
}: {
  label: string
  onClient: (queryClient: QueryClient) => void
}) {
  const queryClient = useQueryClient()
  onClient(queryClient)
  return <p>{label}</p>
}

describe('renderWithProviders', () => {
  it('renders children under an isolated query client', () => {
    let firstContextClient: QueryClient | undefined
    let secondContextClient: QueryClient | undefined

    const firstRender = renderWithProviders(
      <QueryClientProbe
        label="First MO test surface"
        onClient={(queryClient) => {
          firstContextClient = queryClient
        }}
      />,
    )
    const secondRender = renderWithProviders(
      <QueryClientProbe
        label="Second MO test surface"
        onClient={(queryClient) => {
          secondContextClient = queryClient
        }}
      />,
    )

    expect(screen.getByText('First MO test surface')).toBeInTheDocument()
    expect(screen.getByText('Second MO test surface')).toBeInTheDocument()
    expect(firstContextClient).toBe(firstRender.queryClient)
    expect(secondContextClient).toBe(secondRender.queryClient)
    expect(firstRender.queryClient).not.toBe(secondRender.queryClient)
  })
})
