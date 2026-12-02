<script setup>
import { computed, onMounted, ref, watch } from 'vue'
import { api } from './api'
import OrderReviewResult from './OrderReviewResult.vue'
import References from './References.vue'

const props = defineProps({ routeHash: { type: String, required: true } })
const statuses = { running: '运行中', succeeded: '已完成', failed: '失败' }
const types = { knowledge: '知识问答', order_review: '订单校验' }
const callStatuses = {
  ...statuses, pending: '待审批', denied: '未授权', blocked: '已拦截',
  dependency: '依赖被拦截', interrupted: '已中断', rejected: '已驳回', unknown: '结果待核实'
}
const pageSize = 20
const rows = ref([])
const agents = ref([])
const statusCounts = ref({})
const total = ref(0)
const page = ref(1)
const status = ref('')
const runType = ref('')
const agent = ref('')
const searchInput = ref('')
const keyword = ref('')
const listLoading = ref(false)
const listError = ref('')
const agentsError = ref('')
const detail = ref(null)
const detailLoading = ref(false)
const detailError = ref('')
let listRequest = 0
let detailRequest = 0

const tabs = computed(() => [
  { value: '', label: '全部', count: Object.values(statusCounts.value).reduce((sum, count) => sum + count, 0) },
  ...Object.entries(statuses).map(([value, label]) => ({ value, label, count: statusCounts.value[value] || 0 }))
])
const selectedId = computed(() => new URLSearchParams(props.routeHash.split('?')[1]).get('id'))
const hasFilters = computed(() => Boolean(status.value || runType.value || agent.value || keyword.value))
const formatTime = value => value.replace('T', ' ')
const formatElapsed = value => value == null ? '—' : value + ' ms'

async function loadAgents() {
  agentsError.value = ''
  try { agents.value = await api('/agents') }
  catch (e) { agentsError.value = e.message }
}

async function loadPage(requestedPage = page.value) {
  const request = ++listRequest
  const params = new URLSearchParams({ page: requestedPage, page_size: pageSize })
  if (status.value) params.set('status', status.value)
  if (runType.value) params.set('run_type', runType.value)
  if (agent.value) params.set('agent_id', agent.value)
  if (keyword.value) params.set('q', keyword.value)
  listLoading.value = true
  listError.value = ''
  try {
    const result = await api('/runs/tasks?' + params)
    if (request !== listRequest) return
    rows.value = result.items
    statusCounts.value = result.status_counts
    total.value = result.total
    page.value = result.page
  } catch (e) {
    if (request !== listRequest) return
    rows.value = []
    statusCounts.value = {}
    total.value = 0
    listError.value = e.message
  } finally {
    if (request === listRequest) listLoading.value = false
  }
}

function refresh() {
  if (agentsError.value) loadAgents()
  loadPage()
}

function search() {
  const next = searchInput.value.trim()
  if (next === keyword.value) loadPage(1)
  else keyword.value = next
}

function clearFilters() {
  searchInput.value = ''
  keyword.value = ''
  status.value = ''
  runType.value = ''
  agent.value = ''
}

async function loadDetail(id) {
  const request = ++detailRequest
  detail.value = null
  detailError.value = ''
  detailLoading.value = Boolean(id)
  if (!id) return
  try {
    const result = await api('/runs/' + encodeURIComponent(id))
    if (request === detailRequest) detail.value = result
  } catch (e) {
    if (request === detailRequest) detailError.value = e.message
  } finally {
    if (request === detailRequest) detailLoading.value = false
  }
}

function closeDetail(open) {
  if (!open) location.hash = '#/runs'
}

watch([status, runType, agent, keyword], () => loadPage(1))
watch(selectedId, loadDetail, { immediate: true })
onMounted(() => {
  loadAgents()
  loadPage()
})
</script>

<template>
  <section class="task-list" aria-label="任务查询">
    <div class="task-status-bar">
      <div class="task-status-tabs" role="group" aria-label="运行状态">
        <button v-for="tab in tabs" :key="tab.value" type="button" :aria-pressed="status === tab.value"
          @click="status = tab.value">
          {{ tab.label }} <span>{{ tab.count }}</span>
        </button>
      </div>
      <el-button :loading="listLoading" @click="refresh">刷新</el-button>
    </div>
    <form class="filters task-filters" @submit.prevent="search">
      <label class="task-search">
        <span>任务搜索</span>
        <el-input v-model="searchInput" maxlength="200" placeholder="输入任务编号或关键词" clearable @clear="search" />
      </label>
      <label>
        <span>执行员工</span>
        <select v-model="agent">
          <option value="">全部员工</option>
          <option v-for="employee in agents" :key="employee.id" :value="employee.id">{{ employee.name }}</option>
        </select>
      </label>
      <label>
        <span>任务类型</span>
        <select v-model="runType">
          <option value="">全部类型</option>
          <option v-for="(label, value) in types" :key="value" :value="value">{{ label }}</option>
        </select>
      </label>
      <el-button native-type="submit" type="primary">搜索</el-button>
      <el-button v-if="hasFilters || searchInput" text @click="clearFilters">清除筛选</el-button>
    </form>
    <el-alert v-if="agentsError" :title="'员工选项加载失败。' + agentsError" type="warning" :closable="false" />
    <el-alert v-if="listError" :title="'任务加载失败。' + listError" type="error" :closable="false" />
    <el-table v-loading="listLoading" :data="rows" row-key="id" aria-label="员工任务"
      :empty-text="listError ? '请刷新后重试。' : hasFilters ? '没有符合筛选条件的任务。' : '执行员工问答或订单校验后，可在这里查看结果。'">
      <el-table-column label="任务" min-width="240" show-overflow-tooltip>
        <template #default="{ row }">
          <a class="task-link" :href="'#/runs?id=' + row.id">{{ row.question }}</a>
          <span class="task-number">#{{ row.id }}</span>
        </template>
      </el-table-column>
      <el-table-column prop="agent_name" label="执行员工" min-width="125" show-overflow-tooltip />
      <el-table-column label="任务类型" width="110">
        <template #default="{ row }">{{ types[row.run_type] }}</template>
      </el-table-column>
      <el-table-column label="状态" width="100">
        <template #default="{ row }"><span class="status" :class="row.status">{{ statuses[row.status] }}</span></template>
      </el-table-column>
      <el-table-column label="耗时" width="100">
        <template #default="{ row }">{{ formatElapsed(row.elapsed_ms) }}</template>
      </el-table-column>
      <el-table-column label="开始时间" width="180">
        <template #default="{ row }">{{ formatTime(row.created_at) }}</template>
      </el-table-column>
    </el-table>
    <div class="task-pagination">
      <span aria-live="polite">共 {{ total }} 条任务</span>
      <el-pagination v-if="total > pageSize" layout="prev, pager, next" :current-page="page"
        :page-size="pageSize" :total="total" :pager-count="5" :disabled="listLoading"
        @update:current-page="loadPage" />
    </div>
  </section>

  <el-drawer :model-value="Boolean(selectedId)" title="任务详情" size="min(100vw, 42rem)"
    destroy-on-close @update:model-value="closeDetail">
    <el-skeleton v-if="detailLoading" :rows="5" animated aria-label="正在加载任务详情" />
    <template v-else-if="detailError">
      <el-alert :title="detailError" type="error" :closable="false" />
      <el-button class="task-retry" @click="loadDetail(selectedId)">重新加载</el-button>
    </template>
    <div v-else-if="detail" class="task-detail">
      <div class="task-detail-summary">
        <span class="task-number">#{{ detail.id }}</span>
        <span class="status" :class="detail.status">{{ statuses[detail.status] }}</span>
        <h2>{{ detail.question }}</h2>
        <dl class="task-meta">
          <div><dt>执行员工</dt><dd>{{ detail.agent_name }}</dd></div>
          <div><dt>任务类型</dt><dd>{{ types[detail.run_type] }}</dd></div>
          <div><dt>开始时间</dt><dd>{{ formatTime(detail.created_at) }}</dd></div>
          <div><dt>耗时</dt><dd>{{ formatElapsed(detail.elapsed_ms) }}</dd></div>
          <div><dt>员工配置版本</dt><dd>v{{ detail.profile_version }}</dd></div>
          <div><dt>{{ detail.run_type === 'order_review' ? '规则版本' : '模型' }}</dt><dd>{{ detail.model }}</dd></div>
          <div v-if="detail.source"><dt>检索范围</dt><dd>{{ detail.source }}</dd></div>
        </dl>
      </div>
      <section v-if="detail.error || detail.result" class="task-detail-section">
        <h3>{{ detail.error ? '失败原因' : '执行结果' }}</h3>
        <el-alert v-if="detail.error" :title="detail.error" type="error" :closable="false" />
        <OrderReviewResult v-else-if="detail.result.order_review" :key="detail.id" :run-id="detail.id"
          :review="detail.result.order_review" />
        <template v-else>
          <p class="answer">{{ detail.result.answer }}</p>
          <References :hits="detail.result.hits || []" />
        </template>
      </section>
      <section class="task-detail-section">
        <h3>能力调用记录</h3>
        <p v-if="!detail.calls.length">暂无与本次任务关联的调用记录。</p>
        <ol v-else class="task-calls">
          <li v-for="call in detail.calls" :key="call.id">
            <div class="task-call-heading">
              <strong>{{ call.name }}</strong>
              <span class="status" :class="call.status">{{ callStatuses[call.status] || call.status }}</span>
            </div>
            <small>{{ formatTime(call.created_at) }}</small>
            <p v-if="call.reason">{{ call.reason }}</p>
          </li>
        </ol>
      </section>
    </div>
  </el-drawer>
</template>

<style scoped>
.task-status-bar, .task-pagination, .task-call-heading {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
}
.task-status-bar, .task-status-tabs { flex-wrap: wrap; }
.task-status-tabs { display: flex; gap: 6px; }
.task-status-tabs button {
  padding: 7px 10px;
  border: 1px solid var(--line);
  border-radius: 8px;
  background: #fff;
  color: var(--muted);
  cursor: pointer;
}
.task-status-tabs button[aria-pressed="true"] {
  border-color: var(--accent);
  background: var(--wash);
  color: var(--ink);
  font-weight: 650;
}
.task-status-tabs button span, .task-number { font: 12px "IBM Plex Mono", Consolas, monospace; }
.task-status-tabs button span { margin-left: 3px; }
.task-filters { align-items: end; }
.task-filters label { display: grid; gap: 5px; min-width: 0; color: var(--muted); font-size: 13px; }
.task-search { flex: 1 1 14rem; max-width: 23rem; }
.task-filters select { width: 9rem; }
.task-filters .el-button + .el-button { margin-left: 0; }
.task-link { color: var(--ink); font-weight: 650; text-underline-offset: 3px; }
.task-link:hover { color: var(--accent); text-decoration: underline; }
.task-list .task-number { display: block; color: var(--muted); }
.task-pagination { flex-wrap: wrap; margin-top: 16px; color: var(--muted); font-size: 13px; }
.task-retry { margin-top: 12px; }
.task-detail { overflow-wrap: anywhere; }
.task-detail-summary .task-number { margin-right: 8px; color: var(--accent); }
.task-detail h2 { margin: 10px 0 16px; font-size: 21px; line-height: 1.4; }
.task-meta {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 12px;
  margin: 0;
  padding: 14px;
  border: 1px solid var(--line);
  border-radius: 10px;
  background: var(--wash);
}
.task-meta dt { color: var(--muted); font-size: 12px; }
.task-meta dd { margin: 4px 0 0; font-size: 14px; }
.task-detail-section { margin-top: 24px; }
.task-detail-section h3 { margin: 0 0 10px; font-size: 16px; }
.task-detail-section p { margin: 5px 0 0; }
.task-calls { margin: 0 0 0 6px; padding-left: 16px; border-left: 1px solid var(--line); list-style: none; }
.task-calls li { position: relative; padding: 4px 0 14px; }
.task-calls li::before {
  position: absolute;
  inset: 11px auto auto -20px;
  width: 7px;
  height: 7px;
  border-radius: 50%;
  background: var(--accent);
  content: '';
}
.task-call-heading { justify-content: flex-start; flex-wrap: wrap; gap: 6px 10px; }
</style>
