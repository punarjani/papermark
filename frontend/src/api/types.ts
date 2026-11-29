/** Shapes returned by the PaperMark API (docs/03-api-specification.md). */

export type UserRole = 'admin' | 'teacher'

export interface Profile {
  id: string
  email: string
  full_name: string
  role: UserRole
  employee_code: string | null
  department: string | null
  phone: string | null
  is_active: boolean
  last_login_at: string | null
  created_at: string
}

export interface Me extends Profile {
  permissions: string[]
}

export interface Page<T> {
  items: T[]
  page: number
  page_size: number
  total: number
}
