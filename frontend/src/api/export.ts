import { useQuery } from '@tanstack/react-query'

import { API_PREFIX } from '@/lib/base-path'

import { apiFetch } from './http'
import type { ExportCheck } from './types'

export const exportCheckKey = (projectId: string) =>
  ['projects', projectId, 'export-check'] as const
export const exportPreviewKey = (projectId: string) =>
  ['projects', projectId, 'export-preview'] as const

export type ExportFormat = 'md' | 'json' | 'zip'

export function useExportCheck(projectId: string) {
  return useQuery({
    queryKey: exportCheckKey(projectId),
    queryFn: () => apiFetch<ExportCheck>(`/projects/${projectId}/export/check`),
    retry: false,
  })
}

async function fetchPreview(projectId: string): Promise<string> {
  const response = await fetch(`${API_PREFIX}/projects/${projectId}/export/preview`)
  if (!response.ok) {
    throw new Error(`Markdown 预览失败（HTTP ${response.status}）`)
  }
  return response.text()
}

export function useExportPreview(projectId: string) {
  return useQuery({
    queryKey: exportPreviewKey(projectId),
    queryFn: () => fetchPreview(projectId),
    retry: false,
  })
}

export function exportDownloadUrl(projectId: string, format: ExportFormat): string {
  return `${API_PREFIX}/projects/${projectId}/export?format=${format}`
}