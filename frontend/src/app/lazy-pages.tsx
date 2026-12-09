import { lazy, Suspense } from 'react'
import type { ReactNode } from 'react'

// 路由级拆包：首屏只要作品库/登录，树画布（React Flow）与其余页面按需加载。
// 命名导出不能直接给 lazy，所以每个都包一层 default。
// 单独成文件是为了让 router.tsx 只导出路由对象——组件与非组件混在一个文件
// 会破坏 Fast Refresh（oxlint 的 only-export-components）。
export const LoginPage = lazy(async () => ({
  default: (await import('@/pages/login-page')).LoginPage,
}))
export const ProjectListPage = lazy(async () => ({
  default: (await import('@/pages/project-list-page')).ProjectListPage,
}))
export const SetupPage = lazy(async () => ({
  default: (await import('@/pages/setup-page')).SetupPage,
}))
export const OutlinePage = lazy(async () => ({
  default: (await import('@/pages/outline-page')).OutlinePage,
}))
export const TreePage = lazy(async () => ({
  default: (await import('@/pages/tree-page')).TreePage,
}))
export const ManuscriptPage = lazy(async () => ({
  default: (await import('@/pages/manuscript-page')).ManuscriptPage,
}))
export const LedgerPage = lazy(async () => ({
  default: (await import('@/pages/ledger-page')).LedgerPage,
}))
export const SearchPage = lazy(async () => ({
  default: (await import('@/pages/search-page')).SearchPage,
}))
export const StorylinePage = lazy(async () => ({
  default: (await import('@/pages/storyline-page')).StorylinePage,
}))
export const BiblePage = lazy(async () => ({
  default: (await import('@/pages/bible-page')).BiblePage,
}))
export const ShotsPage = lazy(async () => ({
  default: (await import('@/pages/shots-page')).ShotsPage,
}))
export const ExportPage = lazy(async () => ({
  default: (await import('@/pages/export-page')).ExportPage,
}))
export const AdminPage = lazy(async () => ({
  default: (await import('@/pages/admin-page')).AdminPage,
}))
export const NotFoundPage = lazy(async () => ({
  default: (await import('@/pages/not-found-page')).NotFoundPage,
}))

/** 页面切换时的占位；不写说明文字，避免每次导航闪一句废话。 */
export function Page({ children }: { children: ReactNode }) {
  return (
    <Suspense
      fallback={
        <div className="flex min-h-[40vh] items-center justify-center text-sm text-muted-foreground">
          加载中…
        </div>
      }
    >
      {children}
    </Suspense>
  )
}
