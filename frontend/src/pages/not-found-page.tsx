import { Link } from 'react-router-dom'

import { Button } from '@/components/ui/button'

export function NotFoundPage() {
  return (
    <main className="mx-auto flex min-h-full w-full max-w-[1400px] flex-col items-center justify-center gap-4 px-4 py-16 text-center">
      <h1 className="text-2xl font-semibold">页面不存在</h1>
      <p className="text-sm text-muted-foreground">请检查地址，或回到项目列表。</p>
      <Button asChild>
        <Link to="/">返回项目列表</Link>
      </Button>
    </main>
  )
}