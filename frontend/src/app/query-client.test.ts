import { QueryObserver } from '@tanstack/react-query'
import { afterEach, expect, it, vi } from 'vitest'

import { queryClient } from './query-client'

afterEach(() => {
  queryClient.clear()
  vi.useRealTimers()
})

it('回收闲置正文和已结束的写入，保留当前项目', async () => {
  vi.useFakeTimers()
  const active = ['projects', 'current', 'tree', 'full']
  const idle = ['projects', 'closed', 'tree', 'full']
  queryClient.setQueryData(active, '编辑中的章节')
  queryClient.setQueryData(idle, '此前的章节')
  const observer = new QueryObserver(queryClient, { queryKey: active, enabled: false })
  const stop = observer.subscribe(() => {})
  try {
    const changes = queryClient.getMutationCache()
    const saving = changes.build(queryClient, {
      mutationFn: () => new Promise<string>((resolve) => {
        setTimeout(() => resolve('保存完成'), 15_000)
      }),
    }).execute(undefined)
    await vi.advanceTimersByTimeAsync(11_000)
    expect(changes.getAll()).toHaveLength(1)
    await vi.advanceTimersByTimeAsync(54_000)
    expect(await saving).toBe('保存完成')
    expect(changes.getAll()).toHaveLength(0)
    expect(queryClient.getQueryData(idle)).toBeUndefined()
    expect(queryClient.getQueryData(active)).toBe('编辑中的章节')
  } finally {
    stop()
  }
})

