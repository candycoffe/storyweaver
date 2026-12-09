import { createBrowserRouter, Navigate } from 'react-router-dom'

import { ROUTER_BASENAME } from '@/lib/base-path'

import { AppShell } from './app-shell'
import { GuardedLayout } from './guarded-layout'
import {
  AdminPage,
  BiblePage,
  ExportPage,
  LedgerPage,
  LoginPage,
  ManuscriptPage,
  NotFoundPage,
  OutlinePage,
  Page,
  ProjectListPage,
  SearchPage,
  SetupPage,
  ShotsPage,
  StorylinePage,
  TreePage,
} from './lazy-pages'

export const router = createBrowserRouter(
  [
    {
      path: '/login',
      element: (
        <Page>
          <LoginPage />
        </Page>
      ),
    },
    {
      element: <GuardedLayout />,
      children: [
        {
          path: '/',
          element: (
            <Page>
              <ProjectListPage />
            </Page>
          ),
        },
        {
          path: '/projects/:projectId',
          element: <AppShell />,
          children: [
            { index: true, element: <Navigate to="setup" replace /> },
            {
              path: 'setup',
              element: (
                <Page>
                  <SetupPage />
                </Page>
              ),
            },
            {
              path: 'outline',
              element: (
                <Page>
                  <OutlinePage />
                </Page>
              ),
            },
            {
              path: 'tree',
              element: (
                <Page>
                  <TreePage />
                </Page>
              ),
            },
            {
              path: 'manuscript',
              element: (
                <Page>
                  <ManuscriptPage />
                </Page>
              ),
            },
            {
              path: 'ledger',
              element: (
                <Page>
                  <LedgerPage />
                </Page>
              ),
            },
            {
              path: 'search',
              element: (
                <Page>
                  <SearchPage />
                </Page>
              ),
            },
            {
              path: 'storyline',
              element: (
                <Page>
                  <StorylinePage />
                </Page>
              ),
            },
            {
              path: 'bible',
              element: (
                <Page>
                  <BiblePage />
                </Page>
              ),
            },
            {
              path: 'shots',
              element: (
                <Page>
                  <ShotsPage />
                </Page>
              ),
            },
            {
              path: 'export',
              element: (
                <Page>
                  <ExportPage />
                </Page>
              ),
            },
          ],
        },
        {
          path: '/admin',
          element: (
            <Page>
              <AdminPage />
            </Page>
          ),
        },
        {
          path: '*',
          element: (
            <Page>
              <NotFoundPage />
            </Page>
          ),
        },
      ],
    },
  ],
  { basename: ROUTER_BASENAME || '/' },
)
