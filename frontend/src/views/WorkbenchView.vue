<template>
  <section class="page" :data-module="meta.key">
    <header class="page-head">
      <div>
        <h2>{{ meta.name }}</h2>
        <p class="page-desc">{{ meta.desc }}</p>
      </div>
      <div class="page-actions">
        <button
          v-if="meta.key === 'light'"
          class="btn primary"
          data-testid="light-import-open"
          type="button"
          @click="openImport"
        >
          导入现场灯检表格
        </button>
        <button
          v-if="meta.key === 'light_book'"
          class="btn primary"
          data-testid="book-process-all"
          type="button"
          @click="processAllBook"
        >
          按收入册办理合格/返检
        </button>
        <button class="btn primary" data-testid="open-create" type="button" @click="openCreate">
          登记{{ meta.entity }}
        </button>
        <button class="btn" data-testid="export" type="button" @click="exportRows">
          导出{{ meta.name }}清单
        </button>
      </div>
    </header>

    <div class="stat-row">
      <article v-for="item in stats" :key="item.label" class="stat-card">
        <span class="stat-label">{{ item.label }}</span>
        <strong class="stat-value">{{ item.value }}</strong>
      </article>
    </div>

    <p class="status-legend">
      <span v-for="item in statusSummary" :key="item.status" class="legend-item">
        {{ item.status }}：{{ item.count }}
      </span>
    </p>

    <form class="filter-bar" @submit.prevent="reload">
      <label v-for="field in filterFields" :key="field" class="filter-item">
        <span>{{ field }}</span>
        <input v-model="filters[field]" :data-testid="`filter-${field}`" :placeholder="`按${field}检索`" />
      </label>
      <button class="btn" data-testid="query" type="submit">查询</button>
      <button class="btn ghost" data-testid="reset" type="button" @click="resetFilters">重置条件</button>
    </form>

    <div class="table-scroll"><table class="data-table">
      <thead>
        <tr>
          <th v-for="column in meta.fields" :key="column">{{ column }}</th>
          <th>当前状态</th>
          <th>可执行动作</th>
        </tr>
      </thead>
      <tbody>
        <tr v-for="row in rows" :key="String(row.id)" :data-testid="`row-${row.id}`" :data-status="String(row.status)">
          <td v-for="column in meta.fields" :key="column">{{ row[column] ?? '—' }}</td>
          <td>{{ row.status }}</td>
          <td class="row-actions">
            <button
              v-for="action in meta.actions"
              :key="action"
              class="link"
              type="button"
              :data-testid="`action-${row.id}-${action}`"
              @click="runAction(action, row)"
            >
              {{ action }}
            </button>
          </td>
        </tr>
        <tr v-if="!rows.length">
          <td :colspan="meta.fields.length + 2" class="empty-state">
            暂无{{ meta.name }}数据，可先登记{{ meta.entity }}
          </td>
        </tr>
      </tbody>
    </table></div>

    <div v-if="showCreate" class="modal-backdrop" data-testid="create-modal">
      <form class="modal" @submit.prevent="submitCreate">
        <h3>登记{{ meta.entity }}</h3>
        <label v-for="field in meta.fields" :key="field" class="create-field">
          <span>{{ field }}</span>
          <input v-model="createValues[field]" :data-testid="`create-${field}`" :required="meta.fields.slice(0, 3).includes(field)" />
        </label>
        <div class="page-actions">
          <button class="btn" type="button" @click="showCreate = false">取消</button>
          <button class="btn primary" data-testid="submit-create" type="submit" :disabled="creating">
            {{ creating ? '提交中…' : '确认登记' }}
          </button>
        </div>
      </form>
    </div>

    <div v-if="showImport" class="modal-backdrop" data-testid="light-import-modal">
      <div class="modal modal-wide">
        <h3>按航标导入现场灯检表格</h3>
        <p class="modal-hint">
          上传 CSV/TSV/JSON 表格，或直接粘贴表格内容。表头支持「航标编号、采样编号、光强读数、灯器型号、检测日期」等写法；
          导入结果逐行注明原读数与航标所用型号，形成航标灯检验收入册。同一采样重复导入只保留一项有效验收。
        </p>
        <label class="create-field">
          <span>表格文件（CSV / TSV / JSON）</span>
          <input type="file" accept=".csv,.tsv,.txt,.json" data-testid="light-import-file" @change="onImportFileChange" />
        </label>
        <label class="create-field">
          <span>或粘贴表格内容（首行为表头）</span>
          <textarea
            v-model="importText"
            class="import-textarea"
            rows="5"
            data-testid="light-import-text"
            placeholder="航标编号,采样编号,检测日期,光强读数,灯器型号&#10;B9,L22,2026-12-02,80,A&#10;B8,L23,2026-12-02,60,A"
          ></textarea>
        </label>
        <label class="create-field">
          <span>批次号（可选，留空自动生成）</span>
          <input v-model="importBatch" data-testid="light-import-batch" placeholder="例如 BATCH-S11-LIGHT" />
        </label>
        <p v-if="importError" class="error-text" data-testid="light-import-error">{{ importError }}</p>

        <div v-if="importResult" class="import-result" data-testid="light-import-result">
          <h4>导入结果 · 收入册 {{ importResult.book_no }}</h4>
          <p class="import-summary">{{ importResult.message }}</p>
          <div class="table-scroll import-table-scroll">
            <table class="data-table">
              <thead>
                <tr>
                  <th>采样编号</th>
                  <th>航标编号</th>
                  <th>原读数</th>
                  <th>源文件型号</th>
                  <th>航标所用型号</th>
                  <th>型号核验</th>
                  <th>结论建议</th>
                  <th>导入处理</th>
                </tr>
              </thead>
              <tbody>
                <tr
                  v-for="(item, index) in importResult.items"
                  :key="index"
                  :data-testid="`light-import-row-${item['采样编号'] ?? index}`"
                >
                  <td>{{ item['采样编号'] ?? '—' }}</td>
                  <td>{{ item['航标编号'] ?? '—' }}</td>
                  <td>{{ item['原读数'] ?? '—' }}</td>
                  <td>{{ item['源文件型号'] ?? '—' }}</td>
                  <td>{{ item['航标所用型号'] ?? '—' }}</td>
                  <td>{{ item['型号核验'] ?? '—' }}</td>
                  <td>{{ item['结论建议'] ?? '—' }}</td>
                  <td>
                    <span v-if="item.duplicate" class="tag tag-dup">重复·保留原验收</span>
                    <span v-else-if="item.created" class="tag tag-new">新增有效验收</span>
                    <span v-else class="tag tag-bad">未登记</span>
                  </td>
                </tr>
              </tbody>
            </table>
          </div>
          <div class="page-actions import-links">
            <RouterLink class="btn" to="/light_book" data-testid="goto-intake-book">查看灯检收入册</RouterLink>
            <RouterLink class="btn primary" to="/recheck" data-testid="goto-recheck">打开关联航标的返检单</RouterLink>
          </div>
        </div>

        <div class="page-actions">
          <button class="btn" type="button" @click="showImport = false">关闭</button>
          <button class="btn primary" data-testid="light-import-submit" type="button" :disabled="importing" @click="submitImport">
            {{ importing ? '导入中…' : '导入并生成收入册' }}
          </button>
        </div>
      </div>
    </div>

    <footer class="page-foot">
      <span>共 {{ total }} 条{{ meta.name }}记录</span>
      <span v-if="noticeMessage" class="notice-text" data-testid="workbench-notice">{{ noticeMessage }}</span>
      <span v-if="errorMessage" class="error-text">{{ errorMessage }}</span>
    </footer>
  </section>
</template>

<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'

import {
  createEntry,
  downloadEntries,
  importLightTable,
  listEntries,
  moduleMeta,
  processIntakeBook,
  runAction as applyAction,
} from '@/api/backend-service'
import type { LightImportResult } from '@/api/backend-service'
import type { EntryRow } from '@/data/types'

const props = defineProps<{ moduleKey: string }>()
const meta = moduleMeta(props.moduleKey)
const rows = ref<EntryRow[]>([])
const total = ref(0)
const errorMessage = ref('')
const noticeMessage = ref('')
const filters = ref<Record<string, string>>({})
const filterFields = meta.fields.slice(0, 3)
const showCreate = ref(false)
const creating = ref(false)
const createValues = ref<Record<string, string>>({})

// 灯光检测：按航标表格导入现场灯检
const showImport = ref(false)
const importing = ref(false)
const importText = ref('')
const importBatch = ref('')
const importFile = ref<File | null>(null)
const importResult = ref<LightImportResult | null>(null)
const importError = ref('')
const stats = computed(() => [
  { label: meta.metrics[0], value: total.value },
  { label: meta.metrics[1], value: rows.value.filter((row) => row.status === meta.statuses[1]).length },
  {
    label: meta.metrics[2],
    value: rows.value.filter((row) => row.status === (meta.statuses.includes('已确认') ? '已确认' : meta.statuses[meta.statuses.length - 1])).length,
  },
])
const statusSummary = computed(() =>
  meta.statuses.map((status) => ({
    status,
    count: rows.value.filter((row) => String(row.status) === status).length,
  })),
)

function resetFilters() {
  filters.value = {}
  void reload()
}

async function exportRows() {
  errorMessage.value = ''
  try {
    await downloadEntries(meta.key, filters.value)
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : '导出失败'
  }
}

function openCreate() {
  createValues.value = Object.fromEntries(meta.fields.map((field) => [field, '']))
  errorMessage.value = ''
  showCreate.value = true
}

async function submitCreate() {
  creating.value = true
  errorMessage.value = ''
  try {
    const result = await createEntry(meta.key, createValues.value)
    if (!result.ok) throw new Error(result.message)
    showCreate.value = false
    await reload()
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : '登记失败'
  } finally {
    creating.value = false
  }
}

async function runAction(action: string, row: EntryRow) {
  errorMessage.value = ''
  noticeMessage.value = ''
  try {
    const result = await applyAction(meta.key, Number(row.id), action)
    if (!result.ok) throw new Error(result.message)
    noticeMessage.value = `${row['采样编号'] ?? row['登记编号'] ?? row.id}：${result.message}`
    await reload()
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : '操作失败'
  }
}

function openImport() {
  importText.value = ''
  importBatch.value = ''
  importFile.value = null
  importResult.value = null
  importError.value = ''
  showImport.value = true
}

function onImportFileChange(event: Event) {
  const target = event.target as HTMLInputElement
  importFile.value = target.files && target.files.length > 0 ? target.files[0] : null
  importError.value = ''
}

async function submitImport() {
  importError.value = ''
  importing.value = true
  try {
    const form = new FormData()
    const batch = importBatch.value.trim()
    if (batch) form.append('batch_id', batch)
    if (importFile.value) {
      form.append('file', importFile.value, importFile.value.name)
    } else if (importText.value.trim()) {
      const blob = new Blob([importText.value], { type: 'text/csv;charset=utf-8' })
      form.append('file', blob, '粘贴现场灯检表.csv')
    } else {
      throw new Error('请选择表格文件，或在文本框中粘贴表格内容')
    }
    const result = await importLightTable(form)
    importResult.value = result
    noticeMessage.value = result.message
    await reload()
  } catch (error) {
    importError.value = error instanceof Error ? error.message : '导入失败'
  } finally {
    importing.value = false
  }
}

async function processAllBook() {
  errorMessage.value = ''
  noticeMessage.value = ''
  try {
    const result = await processIntakeBook({})
    noticeMessage.value = String(result.message ?? '收入册已办理')
    await reload()
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : '收入册办理失败'
  }
}

let requestNumber = 0
async function reload() {
  const current = ++requestNumber
  errorMessage.value = ''
  try {
    const payload = await listEntries(meta.key, filters.value)
    if (current !== requestNumber) return
    rows.value = payload.items
    total.value = payload.total
  } catch (error) {
    if (current === requestNumber) errorMessage.value = error instanceof Error ? error.message : '业务列表读取失败'
  }
}

onMounted(reload)
</script>
