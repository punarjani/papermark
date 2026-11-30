import { useOutletContext } from 'react-router'

import type { Exam } from '../../api/exams'

export interface ExamContext {
  exam: Exam
}

/** The exam loaded by ExamLayout, for its tab pages. */
export function useExam(): Exam {
  return useOutletContext<ExamContext>().exam
}
