import { expect, test, type Page } from '@playwright/test'

import { API, cspViolations, json, signIn, syntheticPdf } from './fixtures'

/**
 * Phase 5 drawing test (docs/05): real PDF.js rendering and Fabric.js input in a browser,
 * API mocked. Verifies that strokes and stamps are stored in normalized coordinates, survive a
 * zoom change in the same place, sync in idempotent batches, undo, and come back after reload.
 */

const teacher = { id: '00000000-0000-4000-8000-0000000000t1', email: 'synthetic.teacher@example.test', full_name: 'Synthetic Teacher', role: 'teacher' as const }
const Q1 = '00000000-0000-4000-8000-0000000000a1'

interface Stored {
  id: string
  page_number: number
  type: string
  z_index: number
  data: Record<string, unknown>
}

function sessionBundle(version: number, annotations: Stored[]) {
  return {
    session: {
      id: 's1', assignment_id: 'as1', submission_id: 'sub1', teacher_id: teacher.id, status: 'in_progress',
      version, last_page: 1, computed_total: null, started_at: '2026-11-29T00:00:00Z', last_saved_at: null, submitted_at: null,
    },
    file_url: 'https://e2eproject.supabase.co/storage/v1/object/sign/answer-scripts/originals/e1/sub1.pdf?token=synthetic',
    file_url_expires_in: 300,
    register_number: 'SYN-2026-001',
    exam_id: 'e1',
    exam_title: 'Synthetic Physics Midterm',
    marks_step: '0.50',
    pages: [1, 2].map((n) => ({ page_number: n, width_pt: '595.00', height_pt: '842.00', rotation: 0 })),
    structure: {
      exam_id: 'e1', status: 'evaluating', editable: false, total_max_marks: '10.00', sections_total: '10.00',
      problems: [], ready_to_publish: true,
      sections: [{
        id: 'sA', label: 'A', title: null, display_order: 0, choice_rule: 'best_n', required_answers: null, max_marks: '10.00',
        questions: [{ id: Q1, number: '1', question_text: null, max_marks: '10.00', is_optional: false, display_order: 0, has_active_scheme: false, children: [] }],
      }],
    },
    marks: { session_id: 's1', version, marks: [], totals: { sections: [], overall: '0.00', max: '10.00' }, unmarked_question_ids: [Q1] },
    annotations,
    read_only: false,
  }
}

async function mockServer(page: Page) {
  const state = { version: 1, annotations: new Map<string, Stored>(), batches: [] as Array<{ upserts: Stored[]; deletes: string[] }> }
  await signIn(page, teacher)
  await page.route('https://e2eproject.supabase.co/storage/v1/object/sign/answer-scripts/originals/e1/sub1.pdf?token=synthetic', (r) =>
    r.fulfill({ body: syntheticPdf(2), contentType: 'application/pdf' }),
  )
  await page.route(`${API}/assignments/as1/session`, (r) =>
    json(r, sessionBundle(state.version, [...state.annotations.values()])),
  )
  await page.route(`${API}/sessions/s1`, (r) => json(r, sessionBundle(state.version, []).session))
  await page.route(`${API}/sessions/s1/annotations:batch`, (r) => {
    const ifMatch = Number(r.request().headers()['if-match'])
    if (ifMatch !== state.version) return json(r, { error: { code: 'VERSION_CONFLICT', message: 'conflict' } }, 409)
    const body = r.request().postDataJSON() as { upserts: Stored[]; deletes: string[] }
    state.batches.push(body)
    for (const a of body.upserts) state.annotations.set(a.id, a)
    for (const id of body.deletes) state.annotations.delete(id)
    state.version++
    return json(r, { version: state.version, applied: body.upserts.length + body.deletes.length })
  })
  return state
}

/** Alpha of the drawing layer at a CSS point of page 1 (0 = nothing drawn there). */
async function inkAt(page: Page, x: number, y: number): Promise<number> {
  return page.evaluate(
    ([px, py]) => {
      const lower = document.querySelector('[data-page="1"] canvas.lower-canvas') as HTMLCanvasElement | null
      if (!lower) return -1
      const ratio = lower.width / lower.getBoundingClientRect().width
      const ctx = lower.getContext('2d')!
      let max = 0
      for (let dx = -3; dx <= 3; dx++)
        for (let dy = -3; dy <= 3; dy++)
          max = Math.max(max, ctx.getImageData(Math.round((px + dx) * ratio), Math.round((py + dy) * ratio), 1, 1).data[3] ?? 0)
      return max
    },
    [x, y] as const,
  )
}

test('draws, stamps, zooms, undoes and reloads annotations in normalized coordinates', async ({ page }) => {
  const csp = cspViolations(page)
  const server = await mockServer(page)
  const response = await page.goto('/teacher/scripts/as1')
  // The app runs under the production Content-Security-Policy (vite preview serves it).
  expect(response?.headers()['content-security-policy']).toContain("script-src 'self';")
  await expect(page.getByRole('heading', { name: 'Script SYN-2026-001' })).toBeVisible()

  const page1 = page.locator('[data-page="1"]')
  await expect(page1.locator('canvas.upper-canvas')).toBeVisible()
  await expect(page.getByText('Loading pages…')).toHaveCount(0)
  const box = (await page1.boundingBox())!
  // At 100 % an A4 page (595 pt) is 793 CSS px wide.
  expect(Math.round(box.width)).toBe(793)

  // Pen stroke from (100, 120) to (300, 220) in page pixels.
  await page.getByRole('button', { name: 'Pen (P)' }).click()
  await page.mouse.move(box.x + 100, box.y + 120)
  await page.mouse.down()
  for (let i = 1; i <= 20; i++) await page.mouse.move(box.x + 100 + i * 10, box.y + 120 + i * 5)
  await page.mouse.up()

  await expect.poll(() => server.batches.length, { timeout: 15_000 }).toBeGreaterThan(0)
  const stroke = server.batches[0]!.upserts[0]!
  expect(stroke.type).toBe('pen')
  const pts = stroke.data.points as Array<[number, number]>
  expect(pts[0]![0]).toBeCloseTo(100 / 793, 2)
  expect(pts[0]![1]).toBeCloseTo(120 / 1123, 2)
  expect(pts.at(-1)![0]).toBeCloseTo(300 / 793, 2)
  for (const [x, y] of pts) {
    expect(x).toBeGreaterThanOrEqual(0)
    expect(y).toBeLessThanOrEqual(1)
  }
  expect(await inkAt(page, 200, 170)).toBeGreaterThan(0)

  // Tick stamp.
  await page.getByRole('button', { name: 'Tick (T)' }).click()
  await page.mouse.click(box.x + 500, box.y + 400)
  await expect.poll(() => [...server.annotations.values()].some((a) => a.type === 'tick'), { timeout: 15_000 }).toBe(true)
  const tick = [...server.annotations.values()].find((a) => a.type === 'tick')!
  expect(tick.data.x as number).toBeCloseTo(500 / 793, 2)
  expect(tick.data.y as number).toBeCloseTo(400 / 1123, 2)

  // Zoom to 150 %: the stroke is redrawn at 1.5x the position.
  await page.getByRole('button', { name: 'Zoom in' }).click()
  await page.getByRole('button', { name: 'Zoom in' }).click()
  await expect(page.getByText('150%')).toBeVisible()
  await expect.poll(() => inkAt(page, 300, 255)).toBeGreaterThan(0)
  expect(await inkAt(page, 200, 170)).toBe(0)

  // Undo removes the tick on the server too (soft delete by client id).
  await page.keyboard.press('Control+z')
  await expect.poll(() => [...server.annotations.values()].some((a) => a.type === 'tick'), { timeout: 15_000 }).toBe(false)
  await expect(page.getByRole('status')).toHaveText('All changes saved', { timeout: 15_000 })

  // Reload: the stroke comes back from the server, in the same place.
  await page.reload()
  await expect(page.locator('[data-page="1"] canvas.upper-canvas')).toBeVisible()
  await expect.poll(() => inkAt(page, 200, 170), { timeout: 15_000 }).toBeGreaterThan(0)
  expect(server.annotations.size).toBe(1)
  expect(csp).toEqual([])
})
