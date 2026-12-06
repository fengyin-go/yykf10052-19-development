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

/** 轮换候选筛选：按证书类型、批准用途过滤，按有效期排序，服务端去重分页。 */
export async function listCandidates(
  params: Record<string, string | number | undefined>,
): Promise<PageResult> {
  const query = new URLSearchParams()
  for (const [key, value] of Object.entries(params)) {
    if (value !== undefined && value !== '') query.set(key, String(value))
  }
  const response = await request(`/api/certificate/candidates?${query.toString()}`)
  if (!response.ok) throw new Error('轮换候选查询失败')
  return (await response.json()) as PageResult
}

/** 轮换待审清单：含候选凭据核验结果与退回重查理由。 */
export async function listPendingReview(
  params: Record<string, string | number | undefined> = {},
): Promise<PageResult> {
  const query = new URLSearchParams()
  for (const [key, value] of Object.entries(params)) {
    if (value !== undefined && value !== '') query.set(key, String(value))
  }
  const response = await request(`/api/rotate/pending-review?${query.toString()}`)
  if (!response.ok) throw new Error('轮换待审清单读取失败')
  return (await response.json()) as PageResult
}

/** 值班员选定候选 C2 替换 C1 后，轮换员按所选候选一次性登记并提交。 */
export async function submitRotationSelection(
  values: Record<string, string>,
): Promise<ActionResult> {
  const response = await request('/api/rotate/submit-selection', {
    method: 'POST',
    body: JSON.stringify({ values }),
  })
  return (await response.json()) as ActionResult
}
