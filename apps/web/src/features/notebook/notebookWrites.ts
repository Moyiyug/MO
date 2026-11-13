import { MOError } from '@/api/client'

export function notebookWriteUnconfirmed(error: unknown): boolean {
  return error instanceof TypeError || error instanceof SyntaxError ||
    (error instanceof MOError && (error.status === 0 || error.errorCode === 'unexpected_status'))
}
