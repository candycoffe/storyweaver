import { createBrowserRouter, Navigate } from 'react-router-dom'

import { ROUTER_BASENAME } from '@/lib/base-path'
import { AdminPage } from '@/pages/admin-page'
import { BiblePage } from '@/pages/bible-page'
import { ExportPage } from '@/pages/export-page'
import { LedgerPage } from '@/pages/ledger-page'
import { LoginPage } from '@/pages/login-page'
import { ManuscriptPage } from '@/pages/manuscript-page'
import { NotFoundPage } from '@/pages/not-found-page'
import { OutlinePage } from '@/pages/outline-page'
import { ProjectListPage } from '@/pages/project-list-page'
import { SearchPage } from '@/pages/search-page'
import { SetupPage } from '@/pages/setup-page'
import { ShotsPage } from '@/pages/shots-page'
import { StorylinePage } from '@/pages/storyline-page'
import { TreePage } from '@/pages/tree-page'

import { AppShell } from './app-shell'
import { GuardedLayout } from './guarded-layout'

export const router = createBrowserRouter(
  [
    { path: '/login', element: <LoginPage /> },
    {
      element: <GuardedLayout />,
      children: [
        { path: '/', element: <ProjectListPage /> },
        {
          path: '/projects/:projectId',
          element: <AppShell />,
          children: [
            { index: true, element: <Navigate to="setup" replace /> },
            { path: 'setup', element: <SetupPage /> },
            { path: 'outline', element: <OutlinePage /> },
            { path: 'tree', element: <TreePage /> },
            { path: 'manuscript', element: <ManuscriptPage /> },
            { path: 'ledger', element: <LedgerPage /> },
            { path: 'search', element: <SearchPage /> },
            { path: 'storyline', element: <StorylinePage /> },
            { path: 'bible', element: <BiblePage /> },
            { path: 'shots', element: <ShotsPage /> },
            { path: 'export', element: <ExportPage /> },
          ],
        },
        { path: '/admin', element: <AdminPage /> },
        { path: '*', element: <NotFoundPage /> },
      ],
    },
  ],
  { basename: ROUTER_BASENAME || '/' },
)
