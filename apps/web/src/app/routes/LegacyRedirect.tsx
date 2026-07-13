import {
  redirect,
  type LoaderFunction,
  type Params,
} from 'react-router-dom'

type LegacyRedirectTarget = (params: Params<string>) => string

export function createLegacyRedirect(
  resolveTarget: LegacyRedirectTarget,
): LoaderFunction {
  return ({ params }) => redirect(resolveTarget(params))
}

export function requireRouteParam(
  params: Params<string>,
  name: string,
): string {
  const value = params[name]
  if (!value) {
    throw new Response('Route not found', { status: 404 })
  }
  return value
}
