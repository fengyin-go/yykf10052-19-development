<template>
  <section class="page candidate-page" data-view="candidates">
    <header class="page-head">
      <div>
        <h2>轮换候选筛选</h2>
        <p class="page-desc">
          为交割申请筛选可用于轮换的候选证书：仅已确认证书可交割，按证书类型、批准用途过滤，
          按有效期排序并按证书编号去重；选用后提交轮换时会按候选凭据再次核验。
        </p>
      </div>
      <div class="page-actions">
        <RouterLink class="btn" to="/certificate">返回证书管理</RouterLink>
      </div>
    </header>

    <div class="stat-row">
      <article class="stat-card">
        <span class="stat-label">可交割候选总数（去重）</span>
        <strong class="stat-value" data-testid="candidate-total">{{ total }}</strong>
      </article>
      <article class="stat-card">
        <span class="stat-label">本页候选</span>
        <strong class="stat-value">{{ rows.length }}</strong>
      </article>
      <article class="stat-card">
        <span class="stat-label">轮换待审</span>
        <strong class="stat-value" data-testid="pending-total">{{ pendingTotal }}</strong>
      </article>
    </div>

    <form class="filter-bar" @submit.prevent="search(1)">
      <label class="filter-item">
        <span>证书类型</span>
        <input
          v-model="filters.certType"
          data-testid="candidate-filter-type"
          placeholder="如 SM2同型"
        />
      </label>
      <label class="filter-item">
        <span>批准用途</span>
        <input
          v-model="filters.usage"
          data-testid="candidate-filter-usage"
          placeholder="如 交割"
        />
      </label>
      <label class="filter-item">
        <span>有效期排序</span>
        <select v-model="filters.order" data-testid="candidate-order">
          <option value="asc">有效期从近到远（升序）</option>
          <option value="desc">有效期从远到近（降序）</option>
        </select>
      </label>
      <button class="btn primary" data-testid="candidate-query" type="submit">查询候选</button>
      <button class="btn ghost" data-testid="candidate-reset" type="button" @click="resetFilters">
        重置条件
      </button>
    </form>

    <p v-if="message" class="notice" :class="messageKind" data-testid="candidate-message">
      {{ message }}
    </p>

    <div class="table-scroll">
      <table class="data-table">
        <thead>
          <tr>
            <th>候选编号</th>
            <th>证书类型</th>
            <th>批准用途</th>
            <th>有效期至</th>
            <th>候选凭据</th>
            <th>登记来源</th>
            <th>归并记录</th>
            <th>操作</th>
          </tr>
        </thead>
        <tbody>
          <tr
            v-for="row in rows"
            :key="String(row['候选编号'])"
            data-testid="candidate-row"
            :data-candidate-no="String(row['候选编号'])"
          >
            <td>{{ row['候选编号'] ?? '—' }}</td>
            <td>{{ row['证书类型'] ?? '—' }}</td>
            <td>{{ row['批准用途'] ?? '—' }}</td>
            <td>{{ row['有效期至'] ?? '—' }}</td>
            <td class="credential-cell">{{ row['候选凭据'] ?? '—' }}</td>
            <td>{{ row['来源'] ?? '—' }}</td>
            <td>{{ row['候选记录数'] ?? 1 }}</td>
            <td class="row-actions">
              <button
                class="link"
                type="button"
                :data-testid="`select-${row['候选编号']}`"
                @click="openSelect(row)"
              >
                选用为轮换候选
              </button>
            </td>
          </tr>
          <tr v-if="!rows.length">
            <td colspan="8" class="empty-state">没有符合条件的可交割候选；草稿证书不会进入候选。</td>
          </tr>
        </tbody>
      </table>
    </div>

    <div class="pager">
      <button class="btn" type="button" data-testid="candidate-prev" :disabled="page <= 1 || loading" @click="turnPage(-1)">
        上一页
      </button>
      <span class="pager-info" data-testid="candidate-page-info">
        第 {{ page }} 页 / 共 {{ totalPages }} 页 · 每页 {{ size }} 条 · 总数 {{ total }}
      </span>
      <button class="btn" type="button" data-testid="candidate-next" :disabled="page >= totalPages || loading" @click="turnPage(1)">
        下一页
      </button>
    </div>

    <section class="pending-section">
      <h3>轮换待审清单</h3>
      <p class="page-desc">
        提交后的轮换在此核验候选凭据；候选资格失效时保留退回重查理由，失效候选不会落为已切换。
      </p>
      <div class="table-scroll">
        <table class="data-table">
          <thead>
            <tr>
              <th>轮换编号</th>
              <th>旧证书号</th>
              <th>新证书号</th>
              <th>当前状态</th>
              <th>核验结果</th>
              <th>退回重查理由</th>
              <th>操作</th>
            </tr>
          </thead>
          <tbody>
            <tr
              v-for="row in pendingRows"
              :key="String(row.id)"
              :data-testid="`pending-row-${row.id}`"
              :data-status="String(row.status)"
            >
              <td>{{ row['轮换编号'] ?? '—' }}</td>
              <td>{{ row['旧证书号'] ?? '—' }}</td>
              <td>{{ row['新证书号'] ?? '—' }}</td>
              <td>{{ row.status }}</td>
              <td>
                <span :class="['verify-badge', row['候选核验']?.ok ? 'ok' : 'bad']">
                  {{ row['核验结果'] || (row['候选核验']?.ok ? '候选有效' : '待核验') }}
                </span>
              </td>
              <td class="reason-cell">{{ row['退回原因'] || row['候选核验']?.reason || '—' }}</td>
              <td class="row-actions">
                <button class="link" type="button" :data-testid="`pending-submit-${row.id}`" @click="applyRotationAction(row, '提交确认')">
                  提交确认
                </button>
                <button class="link" type="button" :data-testid="`pending-confirm-${row.id}`" @click="applyRotationAction(row, '轮换确认')">
                  轮换确认
                </button>
                <button class="link" type="button" :data-testid="`pending-return-${row.id}`" @click="applyRotationAction(row, '退回重查')">
                  退回重查
                </button>
              </td>
            </tr>
            <tr v-if="!pendingRows.length">
              <td colspan="7" class="empty-state">暂无待审轮换。</td>
            </tr>
          </tbody>
        </table>
      </div>
    </section>

    <div v-if="showSelect" class="modal-backdrop" data-testid="select-modal">
      <form class="modal" @submit.prevent="submitSelection">
        <h3>选用候选 {{ selected?.['候选编号'] }} 替换旧证书</h3>
        <p class="page-desc">
          已钉选候选凭据「{{ selected?.['候选凭据'] }}」与有效期至
          「{{ selected?.['有效期至'] }}」；轮换提交时将按该凭据核验实际可用证书。
        </p>
        <label class="create-field">
          <span>轮换编号</span>
          <input v-model="selectForm.rotationNo" data-testid="select-rotation-no" required />
        </label>
        <label class="create-field">
          <span>旧证书号（被替换）</span>
          <input v-model="selectForm.oldCertNo" data-testid="select-old-cert-no" placeholder="C1" required />
        </label>
        <label class="create-field">
          <span>负责人</span>
          <input v-model="selectForm.owner" data-testid="select-owner" placeholder="轮换员" />
        </label>
        <div class="page-actions">
          <button class="btn" type="button" @click="showSelect = false">取消</button>
          <button class="btn primary" data-testid="submit-selection" type="submit" :disabled="submitting">
            {{ submitting ? '提交中…' : '按所选 C2 提交轮换' }}
          </button>
        </div>
      </form>
    </div>
  </section>
</template>

<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'

import {
  listCandidates,
  listPendingReview,
  runAction as applyAction,
  submitRotationSelection,
} from '@/api/backend-service'
import type { EntryRow } from '@/data/types'

type CandidateRow = EntryRow & {
  候选编号?: string
  候选凭据?: string
  候选记录数?: number
}

type PendingRow = EntryRow & {
  轮换编号?: string
  旧证书号?: string
  新证书号?: string
  核验结果?: string
  退回原因?: string
  候选核验?: { ok: boolean; code?: string; reason?: string }
}

const filters = ref({ certType: '', usage: '交割', order: 'asc' })
const rows = ref<CandidateRow[]>([])
const total = ref(0)
const page = ref(1)
const size = ref(10)
const loading = ref(false)
const message = ref('')
const messageKind = ref<'ok' | 'error'>('ok')

const pendingRows = ref<PendingRow[]>([])
const pendingTotal = ref(0)

const showSelect = ref(false)
const submitting = ref(false)
const selected = ref<CandidateRow | null>(null)
const selectForm = ref({ rotationNo: '', oldCertNo: 'C1', owner: '轮换员' })

const totalPages = computed(() => Math.max(1, Math.ceil(total.value / size.value)))

let requestNumber = 0

function notify(text: string, kind: 'ok' | 'error' = 'ok') {
  message.value = text
  messageKind.value = kind
}

async function loadCandidates() {
  const current = ++requestNumber
  loading.value = true
  try {
    const result = await listCandidates({
      证书类型: filters.value.certType.trim(),
      批准用途: filters.value.usage.trim(),
      order: filters.value.order,
      page: page.value,
      size: size.value,
    })
    if (current !== requestNumber) return
    rows.value = result.items as CandidateRow[]
    total.value = result.total
  } catch (error) {
    if (current === requestNumber) {
      rows.value = []
      total.value = 0
      notify(error instanceof Error ? error.message : '候选查询失败', 'error')
    }
  } finally {
    if (current === requestNumber) loading.value = false
  }
}

async function loadPending() {
  try {
    const result = await listPendingReview({ page: 1, size: 50 })
    pendingRows.value = result.items as PendingRow[]
    pendingTotal.value = result.total
  } catch (error) {
    notify(error instanceof Error ? error.message : '待审清单读取失败', 'error')
  }
}

function search(targetPage = 1) {
  page.value = targetPage
  void loadCandidates()
}

function resetFilters() {
  filters.value = { certType: '', usage: '交割', order: 'asc' }
  page.value = 1
  void loadCandidates()
}

function turnPage(delta: number) {
  const next = page.value + delta
  if (next < 1 || next > totalPages.value) return
  page.value = next
  void loadCandidates()
}

function openSelect(row: CandidateRow) {
  selected.value = row
  selectForm.value = {
    rotationNo: `ROTA-${Date.now()}`,
    oldCertNo: 'C1',
    owner: '轮换员',
  }
  showSelect.value = true
}

async function submitSelection() {
  if (!selected.value) return
  submitting.value = true
  message.value = ''
  try {
    const result = await submitRotationSelection({
      轮换编号: selectForm.value.rotationNo.trim(),
      旧证书号: selectForm.value.oldCertNo.trim(),
      新证书号: String(selected.value['候选编号'] ?? selected.value['证书编号'] ?? ''),
      负责人: selectForm.value.owner.trim(),
      批准用途: filters.value.usage.trim() || String(selected.value['批准用途'] ?? '交割'),
      候选凭据: String(selected.value['候选凭据'] ?? ''),
      候选有效期至: String(selected.value['有效期至'] ?? ''),
      切换时间: new Date().toISOString().slice(0, 10),
    })
    if (!result.ok) throw new Error(result.message)
    showSelect.value = false
    notify(result.message || '轮换已按所选候选提交，可在下方待审清单查看核验结果')
    await Promise.all([loadPending(), loadCandidates()])
  } catch (error) {
    notify(error instanceof Error ? error.message : '轮换提交失败', 'error')
  } finally {
    submitting.value = false
  }
}

async function applyRotationAction(row: PendingRow, action: string) {
  message.value = ''
  try {
    const result = await applyAction('rotate', Number(row.id), action)
    if (!result.ok) {
      notify(result.message || `动作「${action}」未通过候选核验`, 'error')
    } else {
      notify(result.message || `已执行「${action}」`, 'ok')
    }
    await loadPending()
  } catch (error) {
    notify(error instanceof Error ? error.message : '轮换动作失败', 'error')
    await loadPending()
  }
}

onMounted(() => {
  void loadCandidates()
  void loadPending()
})
</script>

<style scoped>
.candidate-page .notice {
  padding: 10px 12px;
  border-radius: 8px;
  font-size: 13px;
  margin: 0 0 12px;
  border: 1px solid var(--border);
  background: #fff;
}
.candidate-page .notice.ok { color: #17613a; border-color: #b7d8c2; background: #f0f8f3; }
.candidate-page .notice.error { color: #b42318; border-color: #f0c4bf; background: #fdf3f2; }
.candidate-page select {
  font: inherit;
  border: 1px solid #9eafa4;
  border-radius: 6px;
  padding: 8px;
  background: #fff;
  min-height: 40px;
}
.credential-cell { font-family: 'IBM Plex Mono', monospace; font-size: 12px; word-break: break-all; }
.reason-cell { max-width: 320px; color: #8a3b2e; font-size: 12px; }
.verify-badge { display: inline-block; padding: 2px 8px; border-radius: 999px; font-size: 12px; white-space: nowrap; }
.verify-badge.ok { background: #e6f4ea; color: #17613a; }
.verify-badge.bad { background: #fdecea; color: #b42318; }
.pager { display: flex; align-items: center; gap: 12px; margin: 12px 0 24px; flex-wrap: wrap; }
.pager-info { font-size: 13px; color: var(--muted); }
.pending-section h3 { margin: 8px 0 4px; font-size: 18px; }
</style>
