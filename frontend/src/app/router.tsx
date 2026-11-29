import { createBrowserRouter, Outlet, type RouteObject } from 'react-router'

import { ForgotPasswordPage } from '../features/auth/ForgotPasswordPage'
import {
  HomeRedirect,
  RedirectIfSignedIn,
  RequireAuth,
  RequireRole,
} from '../features/auth/guards'
import { LoginPage } from '../features/auth/LoginPage'
import { SetPasswordPage } from '../features/auth/SetPasswordPage'
import { SystemStatusPage } from '../features/system-status/SystemStatusPage'
import { AppLayout } from './AppLayout'
import { AppShell } from './AppShell'
import { NotFoundPage } from './NotFoundPage'
import { RouteError } from './RouteError'

/**
 * Route guards only decide what the UI shows. Every API call is authorized again by the
 * backend (role guard, object checks) and by Postgres RLS.
 *
 * Signed-in areas are loaded on demand so the sign-in page stays small.
 */
export const routes: RouteObject[] = [
  {
    element: <Outlet />,
    errorElement: <RouteError />,
    children: [
      { index: true, element: <HomeRedirect /> },
      {
        path: 'login',
        element: (
          <RedirectIfSignedIn>
            <LoginPage />
          </RedirectIfSignedIn>
        ),
      },
      { path: 'forgot-password', element: <ForgotPasswordPage /> },
      { path: 'auth/set-password', element: <SetPasswordPage /> },
      {
        path: 'status',
        element: <AppLayout />,
        children: [{ index: true, element: <SystemStatusPage /> }],
      },
      {
        element: <RequireAuth />,
        children: [
          {
            element: <AppShell />,
            children: [
              {
                path: 'account',
                lazy: () =>
                  import('../features/account/AccountPage').then((m) => ({ Component: m.AccountPage })),
              },
              {
                path: 'admin',
                element: <RequireRole role="admin" />,
                children: [
                  {
                    index: true,
                    lazy: () =>
                      import('../features/dashboard/AdminHomePage').then((m) => ({
                        Component: m.AdminHomePage,
                      })),
                  },
                  {
                    path: 'teachers',
                    lazy: () =>
                      import('../features/teachers/TeachersPage').then((m) => ({
                        Component: m.TeachersPage,
                      })),
                  },
                  {
                    path: 'audit',
                    lazy: () => import('../features/admin/AuditLogPage').then((m) => ({ Component: m.AuditLogPage })),
                  },
                  {
                    path: 'settings',
                    lazy: () => import('../features/admin/SettingsPage').then((m) => ({ Component: m.SettingsPage })),
                  },
                  {
                    path: 'integrations',
                    lazy: () =>
                      import('../features/integrations/IntegrationsPage').then((m) => ({ Component: m.IntegrationsPage })),
                  },
                  {
                    path: 'ai',
                    lazy: () => import('../features/ai/AISettingsPage').then((m) => ({ Component: m.AISettingsPage })),
                  },
                  {
                    path: 'jobs',
                    lazy: () => import('../features/jobs/JobsPage').then((m) => ({ Component: m.JobsPage })),
                  },
                  {
                    path: 'results/:resultId',
                    lazy: () =>
                      import('../features/results/ResultReviewPage').then((m) => ({
                        Component: m.ResultReviewPage,
                      })),
                  },
                  {
                    path: 'exams',
                    lazy: () =>
                      import('../features/exams/ExamsPage').then((m) => ({ Component: m.ExamsPage })),
                  },
                  {
                    path: 'exams/:examId',
                    lazy: () =>
                      import('../features/exams/ExamLayout').then((m) => ({
                        Component: m.ExamLayout,
                      })),
                    children: [
                      {
                        index: true,
                        lazy: () =>
                          import('../features/exams/ExamDetailsTab').then((m) => ({
                            Component: m.ExamDetailsTab,
                          })),
                      },
                      {
                        path: 'structure',
                        lazy: () =>
                          import('../features/exams/StructureTab').then((m) => ({
                            Component: m.StructureTab,
                          })),
                      },
                      {
                        path: 'schemes',
                        lazy: () =>
                          import('../features/exams/SchemesTab').then((m) => ({
                            Component: m.SchemesTab,
                          })),
                      },
                      {
                        path: 'scripts',
                        lazy: () =>
                          import('../features/submissions/SubmissionsTab').then((m) => ({
                            Component: m.SubmissionsTab,
                          })),
                      },
                      {
                        path: 'allocation',
                        lazy: () =>
                          import('../features/allocation/AllocationTab').then((m) => ({
                            Component: m.AllocationTab,
                          })),
                      },
                      {
                        path: 'reports',
                        lazy: () =>
                          import('../features/reports/ReportsTab').then((m) => ({
                            Component: m.ReportsTab,
                          })),
                      },
                      {
                        path: 'results',
                        lazy: () =>
                          import('../features/results/ResultsTab').then((m) => ({
                            Component: m.ResultsTab,
                          })),
                      },
                    ],
                  },
                ],
              },
              {
                path: 'teacher',
                element: <RequireRole role="teacher" />,
                children: [
                  {
                    index: true,
                    lazy: () =>
                      import('../features/dashboard/TeacherHomePage').then((m) => ({
                        Component: m.TeacherHomePage,
                      })),
                  },
                  {
                    path: 'bundles/:bundleId',
                    lazy: () =>
                      import('../features/dashboard/TeacherBundlePage').then((m) => ({
                        Component: m.TeacherBundlePage,
                      })),
                  },
                  {
                    path: 'scripts/:assignmentId',
                    lazy: () =>
                      import('../features/workspace/WorkspacePage').then((m) => ({
                        Component: m.WorkspacePage,
                      })),
                  },
                ],
              },
            ],
          },
        ],
      },
      { path: '*', element: <NotFoundPage /> },
    ],
  },
]

export const router = createBrowserRouter(routes)
