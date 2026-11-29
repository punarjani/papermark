import { keepPreviousData, useQuery } from '@tanstack/react-query'
import { BookOpenCheck, Plus, Search } from 'lucide-react'
import { useState } from 'react'
import { Link, useNavigate } from 'react-router'

import { examsApi, type ExamStatus } from '../../api/exams'
import { Alert } from '../../components/ui/Alert'
import { Button } from '../../components/ui/Button'
import { EmptyState, PageHeader, Pagination, Spinner } from '../../components/ui/misc'
import type { ApiError } from '../../lib/api'
import { formatMarks } from '../../lib/marks'
import { useDebounced } from '../../lib/useDebounced'
import { ExamFormDialog } from './ExamFormDialog'
import { ExamStatusBadge } from './ExamStatusBadge'

const PAGE_SIZE = 25
const STATUSES: Array<{ value: '' | ExamStatus; label: string }> = [
  { value: '', label: 'All statuses' },
  { value: 'draft', label: 'Draft' },
  { value: 'published', label: 'Published' },
  { value: 'evaluating', label: 'Evaluating' },
  { value: 'under_review', label: 'Under review' },
  { value: 'completed', label: 'Completed' },
  { value: 'archived', label: 'Archived' },
]

const selectClass =
  'rounded-md border-0 py-2 pl-3 pr-8 text-sm ring-1 ring-inset ring-slate-300 focus:ring-2 focus:ring-indigo-600'

export function ExamsPage() {
  const navigate = useNavigate()
  const [search, setSearch] = useState('')
  const [status, setStatus] = useState<'' | ExamStatus>('')
  const [year, setYear] = useState('')
  const [sort, setSort] = useState('-created_at')
  const [page, setPage] = useState(1)
  const [creating, setCreating] = useState(false)
  const q = useDebounced(search.trim())
  const yearFilter = /^\d{4}-\d{2}$/.test(year.trim()) ? year.trim() : undefined

  const query = useQuery({
    queryKey: ['exams', 'list', { q, status, yearFilter, sort, page }],
    queryFn: () =>
      examsApi.list({
        q: q || undefined,
        status: status || undefined,
        academic_year: yearFilter,
        sort,
        page,
        page_size: PAGE_SIZE,
      }),
    placeholderData: keepPreviousData,
  })
  const data = query.data
  const filtered = Boolean(q || status || yearFilter)

  return (
    <div>
      <PageHeader
        title="Exams"
        description="Create examinations, define their questions and marking schemes, and manage their status."
        actions={
          <Button onClick={() => setCreating(true)} icon={<Plus aria-hidden className="h-4 w-4" />}>
            New exam
          </Button>
        }
      />
      <div className="mb-4 flex flex-wrap items-end gap-3">
        <div className="relative min-w-64 flex-1">
          <label htmlFor="exam-search" className="sr-only">
            Search exams
          </label>
          <Search aria-hidden className="pointer-events-none absolute left-3 top-2.5 h-4 w-4 text-slate-400" />
          <input
            id="exam-search"
            type="search"
            placeholder="Search by code, title or course"
            value={search}
            onChange={(e) => {
              setSearch(e.target.value)
              setPage(1)
            }}
            className="block w-full rounded-md border-0 py-2 pl-9 pr-3 text-sm shadow-sm ring-1 ring-inset ring-slate-300 focus:ring-2 focus:ring-indigo-600"
          />
        </div>
        <label className="text-sm text-slate-700">
          <span className="mb-1 block">Status</span>
          <select
            className={selectClass}
            value={status}
            onChange={(e) => {
              setStatus(e.target.value as '' | ExamStatus)
              setPage(1)
            }}
          >
            {STATUSES.map((s) => (
              <option key={s.value} value={s.value}>
                {s.label}
              </option>
            ))}
          </select>
        </label>
        <label className="text-sm text-slate-700">
          <span className="mb-1 block">Academic year</span>
          <input
            value={year}
            placeholder="2026-27"
            onChange={(e) => {
              setYear(e.target.value)
              setPage(1)
            }}
            className="w-28 rounded-md border-0 px-3 py-2 text-sm ring-1 ring-inset ring-slate-300 focus:ring-2 focus:ring-indigo-600"
          />
        </label>
        <label className="text-sm text-slate-700">
          <span className="mb-1 block">Sort by</span>
          <select className={selectClass} value={sort} onChange={(e) => setSort(e.target.value)}>
            <option value="-created_at">Newest first</option>
            <option value="-exam_date">Exam date (latest)</option>
            <option value="exam_date">Exam date (earliest)</option>
            <option value="code">Code</option>
            <option value="title">Title</option>
          </select>
        </label>
      </div>

      {query.isError && <Alert tone="error">{(query.error as ApiError).message}</Alert>}
      {query.isPending ? (
        <Spinner label="Loading exams…" />
      ) : data && data.total === 0 ? (
        <EmptyState
          icon={<BookOpenCheck aria-hidden className="h-10 w-10" />}
          title={filtered ? 'No exams match these filters' : 'No exams yet'}
          action={
            !filtered && (
              <Button onClick={() => setCreating(true)} icon={<Plus aria-hidden className="h-4 w-4" />}>
                Create the first exam
              </Button>
            )
          }
        />
      ) : (
        data && (
          <div className="overflow-hidden rounded-lg bg-white shadow-sm ring-1 ring-slate-200">
            <div className="overflow-x-auto">
              <table className="min-w-full divide-y divide-slate-200 text-sm">
                <thead className="bg-slate-50 text-left text-slate-600">
                  <tr>
                    <th scope="col" className="px-4 py-3 font-medium">Exam</th>
                    <th scope="col" className="px-4 py-3 font-medium">Course</th>
                    <th scope="col" className="px-4 py-3 font-medium">Year</th>
                    <th scope="col" className="px-4 py-3 font-medium">Date</th>
                    <th scope="col" className="px-4 py-3 text-right font-medium">Max marks</th>
                    <th scope="col" className="px-4 py-3 font-medium">Status</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-100">
                  {data.items.map((exam) => (
                    <tr key={exam.id} className="hover:bg-slate-50">
                      <td className="px-4 py-3">
                        <Link to={`/admin/exams/${exam.id}`} className="font-medium text-indigo-700 hover:underline">
                          {exam.title}
                        </Link>
                        <p className="text-slate-500">{exam.code}</p>
                      </td>
                      <td className="px-4 py-3">
                        {exam.course_code} · {exam.course_name}
                        {exam.class_name && <p className="text-slate-500">{exam.class_name}</p>}
                      </td>
                      <td className="px-4 py-3">{exam.academic_year}</td>
                      <td className="px-4 py-3">{exam.exam_date ?? '—'}</td>
                      <td className="px-4 py-3 text-right tabular-nums">{formatMarks(exam.total_max_marks)}</td>
                      <td className="px-4 py-3">
                        <ExamStatusBadge status={exam.status} />
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
            <Pagination page={data.page} pageSize={data.page_size} total={data.total} onPage={setPage} />
          </div>
        )
      )}

      {creating && (
        <ExamFormDialog
          onClose={() => setCreating(false)}
          onSaved={(exam) => {
            setCreating(false)
            void navigate(`/admin/exams/${exam.id}/structure`)
          }}
        />
      )}
    </div>
  )
}
