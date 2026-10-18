const OPAQUE_ID = /^[0-9a-f]{24,64}$/i

export function isOpaqueId(value: string): boolean {
  return OPAQUE_ID.test(value.trim())
}
