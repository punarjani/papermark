import { expect, test } from '@playwright/test'

import { API, cspViolations, json, signIn } from './fixtures'

/** Phase 9: the reports tab renders charts and tables from the API (mocked, synthetic). */
const admin = { id: '00000000-0000-4000-8000-0000000000a9', email: 'synthetic.admin@example.test', full_name: 'Synthetic Admin', role: 'admin' as const }

test('reports tab renders the score distribution and question chart', async ({ page }) => {
  const csp = cspViolations(page)
  await signIn(page, admin)
  await page.route(`${API}/exams/e1`, (r) =>
    json(r, {
      id: 'e1', code: 'SYN1', title: 'Synthetic Physics', course_code: 'PHY', course_name: 'Physics', academic_year: '2026-27',
      semester: null, class_name: null, exam_date: null, duration_minutes: null, total_max_marks: '10.00', pass_marks: '4.00',
      marks_step: '0.50', valuation_mode: 'single', ai_enabled: false, teacher_can_trigger_ai: false, status: 'evaluating',
      instructions: null, created_by: null, created_at: '2026-11-29T00:00:00Z', updated_at: '2026-11-29T00:00:00Z',
    }),
  )
  await page.route(`${API}/exams/e1/structure`, (r) => json(r, { exam_id: 'e1', status: 'evaluating', editable: false, total_max_marks: '10.00', sections_total: '10.00', sections: [], problems: [], ready_to_publish: true }))
  await page.route(`${API}/exams/e1/reports/summary**`, (r) =>
    json(r, {
      exam_id: 'e1', title: 'Synthetic Physics', max_marks: '10.00', pass_marks: '4.00', results: 24, approved: 20, count: 24,
      mean: '6.40', median: '6.50', highest: '9.50', lowest: '2.00', pass_count: 21, pass_rate: '87.50',
      distribution: [0, 0, 1, 2, 3, 5, 6, 4, 2, 1], sections: [],
    }),
  )
  await page.route(`${API}/exams/e1/reports/question-analysis**`, (r) =>
    json(r, ['1', '2a', '2b', '3', '4'].map((n, i) => ({
      question_id: `q${i}`, number: n, max_marks: '2.00', answered: 24, not_attempted: 0, unmarked: 0, mean: '1.20', median: '1.00',
      stdev: '0.40', mean_percent: String(40 + i * 12), full_marks: 3, zero_marks: 1, distribution: [1, 2, 3, 4, 5],
    }))),
  )
  await page.route(`${API}/exams/e1/reports/teacher-summary`, (r) => json(r, []))
  await page.route(`${API}/exams/e1/reports/ai-agreement`, (r) =>
    json(r, { suggestions: 0, failed: 0, accepted: 0, modified: 0, rejected: 0, pending: 0, accept_rate: null, compared: 0, mean_abs_diff: null, exact_rate: null, within_step_rate: null, questions: [] }),
  )
  await page.goto('/admin/exams/e1/reports')
  const chart = page.getByRole('img', { name: /Students per score band/ })
  await expect(chart).toBeVisible()
  await expect(page.getByText('87.5 %')).toBeVisible()
  // Playwright's role engine does not know graphics-symbol; select by its label.
  await page.locator('[role="graphics-symbol"][aria-label^="6 student"]').hover()
  await expect(page.getByRole('tooltip')).toContainText('6 student(s) scored 6–7')
  await page.screenshot({ path: 'test-results/reports.png', fullPage: true })
  expect(csp).toEqual([])
})
