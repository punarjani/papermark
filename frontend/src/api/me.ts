import { api, toApiError } from '../lib/api'
import type { Me } from './types'

export async function getMe(): Promise<Me> {
  try {
    return (await api().get<Me>('/me')).data
  } catch (err) {
    throw toApiError(err)
  }
}

export interface MeUpdate {
  full_name?: string
  phone?: string | null
}

export async function updateMe(body: MeUpdate): Promise<Me> {
  try {
    return (await api().patch<Me>('/me', body)).data
  } catch (err) {
    throw toApiError(err)
  }
}
