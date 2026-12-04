import { Link } from 'react-router-dom'

import { Button } from '@/components/ui/button'

export function NotFoundPage() {
  return (
    <main className="mx-auto flex min-h-full w-full max-w-[1440px] flex-col items-center justify-center gap-4 px-6 py-20 text-center">
      <p className="font-serif text-3xl text-muted-foreground/40">404</p>
      <h1 className="text-lg font-semibold">页面不存在</h1>
      <Button asChild variant="outline">
        <Link to="/">返回项目列表</Link>
      </Button>
    </main>
  )
}