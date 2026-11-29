import type { TeacherInput } from '../../api/teachers'

export type Fields = Required<{ [K in keyof TeacherInput]: string }>
export type FieldErrors = Partial<Record<keyof Fields, string>>

/** Mirrors the backend rules for quick feedback; the API validates again. */
export function validateTeacher(f: Fields, isEdit: boolean): FieldErrors {
  const errors: FieldErrors = {}
  if (!isEdit && !/^[^@\s]+@[^@\s]+\.[^@\s]{2,}$/.test(f.email.trim())) {
    errors.email = 'Enter a valid email address.'
  }
  if (!f.full_name.trim()) errors.full_name = 'Full name is required.'
  if (f.phone.trim() && !/^[0-9+\-() ]{1,30}$/.test(f.phone.trim())) {
    errors.phone = 'Use digits, spaces and + - ( ) only.'
  }
  return errors
}
