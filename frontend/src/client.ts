import createClient from 'openapi-fetch'
import type { paths } from './api-schema'

export const api = createClient<paths>({ baseUrl: '' })

export function requestError(error: unknown, fallback: string) {
  if (error && typeof error === 'object' && 'detail' in error) {
    if (typeof error.detail === 'string') return new Error(error.detail)
    if (Array.isArray(error.detail) && typeof error.detail[0]?.msg === 'string') {
      return new Error(error.detail[0].msg.replace(/^Value error, /, ''))
    }
  }
  return new Error(fallback)
}
