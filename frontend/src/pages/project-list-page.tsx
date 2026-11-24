import { BookOpen } from 'lucide-react'

import { Card, CardDescription, CardHeader, CardTitle } from '@/components/ui/card'

/** 项目列表入口；列表与新建流程在第 5 轮接入。 */
export function ProjectListPage() {
  return (
    <div className="min-h-full bg-muted/30">
      <header className="border-b bg-card">
        <div className="mx-auto flex w-full max-w-[1400px] items-center gap-3 px-4 py-6">
          <BookOpen aria-hidden="true" className="size-6" />
          <div>
            <h1 className="text-xl font-semibold">故事编织机</h1>
            <p className="text-sm text-muted-foreground">本地工作台 · 数据存在本机 SQLite</p>
          </div>
        </div>
      </header>

      <main className="mx-auto w-full max-w-[1400px] px-4 py-6">
        <Card className="border-dashed">
          <CardHeader>
            <CardTitle>项目列表</CardTitle>
            <CardDescription>项目卡片、新建项目与空状态将在第 5 轮接入。</CardDescription>
          </CardHeader>
        </Card>
      </main>
    </div>
  )
}