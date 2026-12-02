import { request } from './client'
import { moduleMeta } from '@/data/modules'
import type { ActionResult, EntryRow, OverviewResult, PageResult } from '@/data/types'

export { moduleMeta }

export async function listEntries(
  key: string,
  filters: Record<string, string> = {},
): Promise<PageResult> {
  const query = new URLSearchParams(filters)
  query.set('size', '200')
  const items: EntryRow[] = []
  for (let page = 1; ; page++) {
    query.set('page', String(page))
    const response = await request(`/api/${key}?${query}`)
    if (!response.ok) throw new Error('业务数据读取失败')
    const result: PageResult = await response.json()
    items.push(...result.items)
    if (!result.items.length || items.length >= result.total) {
      return { ...result, items, total: items.length }
    }
  }
}

export async function createEntry(
  key: string,
  values: Record<string, string>,
): Promise<ActionResult> {
  const response = await request(`/api/${key}`, {
    method: 'POST',
    body: JSON.stringify({ values }),
  })
  return await response.json()
}

export async function runAction(
  key: string,
  id: number,
  action: string,
): Promise<ActionResult> {
  const response = await request(`/api/${key}/${id}/actions`, {
    method: 'POST',
    body: JSON.stringify({ action }),
  })
  return await response.json()
}

export async function downloadEntries(
  key: string,
  filters: Record<string, string> = {},
): Promise<void> {
  const query = new URLSearchParams(filters).toString()
  const response = await request(`/api/${key}/export?${query}`)
  if (!response.ok) throw new Error('业务数据导出失败')
  const url = URL.createObjectURL(await response.blob())
  const anchor = document.createElement('a')
  anchor.href = url
  anchor.download = `${key}.csv`
  document.body.appendChild(anchor)
  anchor.click()
  document.body.removeChild(anchor)
  URL.revokeObjectURL(url)
}

export async function loadOverview(): Promise<OverviewResult> {
  const response = await request('/api/overview')
  if (!response.ok) throw new Error('运营概览读取失败')
  return await response.json()
}

// ---- 现场灯检表格导入 / 收入册 / 型号更正 / 返检委托 ----

export type LightImportItem = {
  采样编号?: string | null
  航标编号?: string | null
  原读数?: number | string | null
  光强读数?: number | string | null
  源文件型号?: string | null
  原灯型?: string | null
  航标所用型号?: string | null
  航标当前型号?: string | null
  型号核验?: string
  结论建议?: string
  ok?: boolean
  duplicate?: boolean
  created?: boolean
  light_id?: number
  book_id?: number
  收入册号?: string
  message?: string
  [key: string]: unknown
}

export type LightImportResult = {
  ok: boolean
  message: string
  batch_id: string
  book_no: string
  source_file: string
  total: number
  created: number
  duplicated: number
  failed: number
  items: LightImportItem[]
  book: Record<string, unknown>
}

export async function importLightTable(form: FormData): Promise<LightImportResult> {
  // FormData 由浏览器自动带 multipart boundary，不能手动设置 Content-Type。
  const response = await request('/api/light/import', { method: 'POST', body: form, headers: {} })
  if (!response.ok) {
    let detail = `接口返回 ${response.status}`
    try {
      const data = (await response.json()) as { detail?: string }
      if (data.detail) detail = data.detail
    } catch {
      // 非 JSON 错误体时保留状态码提示
    }
    throw new Error(detail)
  }
  return (await response.json()) as LightImportResult
}

export async function processIntakeBook(body: Record<string, unknown> = {}): Promise<Record<string, unknown>> {
  const response = await request('/api/light/intake-book/process', {
    method: 'POST',
    body: JSON.stringify(body),
  })
  const data = (await response.json().catch(() => ({}))) as { detail?: string; message?: string }
  if (!response.ok) throw new Error(data.detail || data.message || '收入册办理失败')
  return data as Record<string, unknown>
}

export async function correctBeaconModel(
  id: number,
  body: Record<string, unknown>,
): Promise<{ ok: boolean; message: string; entry?: EntryRow }> {
  const response = await request(`/api/beacon/${id}/model-correction`, {
    method: 'POST',
    body: JSON.stringify(body),
  })
  return (await response.json()) as { ok: boolean; message: string; entry?: EntryRow }
}

export async function createRecheckOrder(
  body: Record<string, unknown>,
): Promise<Record<string, unknown>> {
  const response = await request('/api/recheck/orders', {
    method: 'POST',
    body: JSON.stringify(body),
  })
  const data = (await response.json().catch(() => ({}))) as { detail?: string; message?: string }
  if (!response.ok) throw new Error(data.detail || data.message || '返检委托发出失败')
  return data as Record<string, unknown>
}
