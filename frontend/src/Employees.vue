<script setup>
import { computed, onMounted, ref } from 'vue'
import { ElIcon, ElMessage, ElMessageBox, ElTabPane, ElTabs } from 'element-plus'
import { Plus, Search, Tickets } from '@element-plus/icons-vue'
import EmployeeNotes from './EmployeeNotes.vue'
import OrderTrial from './OrderTrial.vue'
import { api, post } from './api'

const labels = { draft: '草稿', active: '已启用', disabled: '已停用' }
const templatePath = '/agents/templates/order-processing'
const agents = ref([])
const keyword = ref('')
const status = ref('')
const draft = ref(null)
const selectedId = ref(null)
const profileTab = ref('profile')
const templatesOpen = ref(false)
const loadingTemplate = ref(false)
const loading = ref(true)
const saving = ref(false)
const error = ref('')
const formError = ref('')
const templateError = ref('')
const isOrder = row => row?.workflow === 'order_processing'
const filters = computed(() => [
  { key: '', label: '全部', count: agents.value.length },
  ...Object.entries(labels).map(([key, label]) => ({
    key, label, count: agents.value.filter(row => row.status === key).length
  }))
])
const visible = computed(() => {
  const term = keyword.value.trim().toLowerCase()
  return agents.value.filter(row => (!status.value || status.value === row.status) &&
    [row.name, row.role, row.owner].some(value => value.toLowerCase().includes(term)))
})
const dialogOpen = computed({ get: () => !!draft.value, set: value => { if (!value) draft.value = null } })
const profileOpen = computed({ get: () => selectedId.value !== null, set: value => { if (!value) selectedId.value = null } })
const selected = computed(() => agents.value.find(row => row.id === selectedId.value))
const valid = computed(() => draft.value && ['name', 'role', 'owner'].every(field => draft.value[field].trim()))

async function refresh() {
  try { agents.value = await api('/agents'); error.value = '' }
  catch (e) { error.value = e.message }
  finally { loading.value = false }
}
onMounted(refresh)

function view(row, tab = 'profile') {
  profileTab.value = tab
  selectedId.value = row.id
}

function edit(row) {
  draft.value = row ? { ...row } : { name: '', role: '', owner: '', instructions: '' }
  formError.value = ''
}

async function useOrderTemplate() {
  loadingTemplate.value = true
  templateError.value = ''
  try {
    const values = await api(templatePath)
    edit({ ...values, workflow: 'order_processing', creation_key: crypto.randomUUID() })
    templatesOpen.value = false
  } catch (e) { templateError.value = e.message }
  finally { loadingTemplate.value = false }
}

async function save(enabled = false) {
  if (saving.value || !valid.value) return
  const payload = { ...draft.value }
  saving.value = true
  formError.value = ''
  try {
    let employee
    if (payload.id) employee = await post('/agents/' + payload.id, payload, 'PUT')
    else if (isOrder(payload)) employee = await post(templatePath, { ...payload, enabled })
    else employee = await post('/agents', payload)
    const index = agents.value.findIndex(row => row.id === employee.id)
    if (index === -1) agents.value.unshift(employee)
    else agents.value[index] = employee
    draft.value = null
    view(employee)
    await refresh()
    ElMessage.success(enabled ? '员工已创建并启用' : '已保存员工配置')
  } catch (e) { formError.value = e.message }
  finally { saving.value = false }
}

async function toggle(row) {
  if (saving.value) return
  const next = row.status === 'active' ? 'disabled' : 'active'
  if (next === 'disabled') {
    try {
      await ElMessageBox.confirm('停用后，此员工将停止接收新任务。', '停用 ' + row.name,
        { confirmButtonText: '停用', cancelButtonText: '取消' })
    } catch { return }
  }
  saving.value = true
  try {
    const employee = await post('/agents/' + row.id, { ...row, status: next }, 'PUT')
    agents.value = agents.value.map(item => item.id === employee.id ? employee : item)
    ElMessage.success(labels[next])
  } catch (e) { ElMessage.error(e.message); await refresh() }
  finally { saving.value = false }
}
</script>

<template>
  <div class="employee-team" aria-label="员工目录">
    <div class="employee-toolbar">
      <div class="employee-filters" aria-label="按员工状态筛选">
        <button v-for="filter in filters" :key="filter.key" type="button" :aria-pressed="status === filter.key"
          @click="status = filter.key">{{ filter.label }} <span>{{ loading ? '—' : filter.count }}</span></button>
      </div>
      <div class="toolbar-actions">
        <el-button @click="templateError = ''; templatesOpen = true">从模板创建</el-button>
        <el-button type="primary" :icon="Plus" @click="edit()">新建数字员工</el-button>
      </div>
    </div>
    <el-alert v-if="error" :title="error" type="error" :closable="false" />
    <el-input v-model="keyword" :prefix-icon="Search" class="employee-search" clearable
      aria-label="搜索员工" placeholder="搜索姓名、角色或负责人" />
    <div v-if="loading" class="employee-empty" aria-live="polite">正在读取员工目录…</div>
    <div v-else-if="visible.length" class="employee-grid">
      <article v-for="row in visible" :key="row.id" class="employee-card" :class="{ 'employee-card-order': isOrder(row) }">
        <div class="employee-card-head">
          <span class="employee-avatar" aria-hidden="true">{{ isOrder(row) ? '单' : Array.from(row.name)[0] }}</span>
          <div class="employee-name"><h2>{{ row.name }}</h2><p>{{ row.role }}</p></div>
          <span class="status" :class="row.status">{{ labels[row.status] }}</span>
        </div>
        <p class="employee-summary">{{ isOrder(row) ? '校验订单与面单，检查重复运单与打单异常，生成复核及重试建议。' : (row.instructions || '暂无答复要求') }}</p>
        <div class="employee-meta"><span>{{ isOrder(row) ? '订单校验 · 只读' : '知识问答' }}</span><span>{{ row.owner }}</span></div>
        <div class="employee-card-actions">
          <el-button @click="view(row)">查看画像</el-button>
          <el-button @click="edit(row)">配置</el-button>
          <el-button v-if="isOrder(row)" type="primary" @click="view(row, 'trial')">订单试跑</el-button>
        </div>
      </article>
    </div>
    <div v-else class="employee-empty">
      <p>{{ error ? '员工目录暂不可用' : (agents.length ? '暂无匹配员工' : '还没有数字员工') }}</p>
      <el-button v-if="error" @click="refresh">重新加载</el-button>
      <el-button v-else-if="keyword || status" @click="keyword = ''; status = ''">清除筛选</el-button>
      <el-button v-else @click="templateError = ''; templatesOpen = true">查看可用模板</el-button>
    </div>
  </div>

  <el-dialog v-model="templatesOpen" title="从模板创建" width="min(calc(100vw - 24px), 520px)">
    <el-alert v-if="templateError" :title="templateError" type="error" :closable="false" />
    <div class="order-template">
      <el-icon class="employee-avatar" aria-hidden="true"><Tickets /></el-icon>
      <div><h3>订单处理专员</h3><p>预设订单与面单校验、批量影响统计、打单失败复核和人工重试建议。</p></div>
    </div>
    <template #footer><el-button type="primary" :loading="loadingTemplate" @click="useOrderTemplate">使用模板</el-button></template>
  </el-dialog>

  <el-drawer v-model="profileOpen" :title="selected ? selected.name + ' · ' + selected.role : '员工画像'"
    size="min(100vw, 680px)" class="employee-drawer" destroy-on-close>
    <template #header="{ titleId }">
      <div v-if="selected" class="profile-heading" :class="{ 'profile-heading-order': isOrder(selected) }">
        <span class="employee-avatar" aria-hidden="true">{{ isOrder(selected) ? '单' : Array.from(selected.name)[0] }}</span>
        <div><h2 :id="titleId">{{ selected.name }}</h2><p>{{ selected.role }}</p></div>
      </div>
    </template>
    <template v-if="selected">
      <div class="profile-summary">
        <span class="status" :class="selected.status">{{ labels[selected.status] }}</span>
        <span>员工 #{{ selected.id }}</span><span>配置 v{{ selected.version }}</span>
      </div>
      <el-tabs v-model="profileTab">
        <el-tab-pane label="员工画像" name="profile">
          <dl class="profile-facts">
            <div><dt>负责人</dt><dd>{{ selected.owner }}</dd></div>
            <div><dt>执行方式</dt><dd>{{ isOrder(selected) ? 'LangGraph 订单校验规则' : '知识库引用问答' }}</dd></div>
            <div v-if="isOrder(selected)"><dt>处理范围</dt><dd>读取本次提交的 CSV，生成逐条校验和复核建议。</dd></div>
          </dl>
          <h3 class="profile-label">{{ isOrder(selected) ? '岗位说明' : '答复要求' }}</h3>
          <p class="profile-instructions">{{ selected.instructions || '暂无答复要求' }}</p>
          <p v-if="isOrder(selected)" class="profile-note">批量导入、实际重打及删除由人工处理。运行记录只保留行号、问题类型和处理建议。</p>
        </el-tab-pane>
        <el-tab-pane label="作业记忆" name="notes" lazy>
          <EmployeeNotes :key="selected.id" :employee-id="selected.id" :order-workflow="isOrder(selected)" />
        </el-tab-pane>
        <el-tab-pane v-if="isOrder(selected)" label="订单试跑" name="trial" lazy>
          <OrderTrial :key="selected.id" :employee="selected" />
        </el-tab-pane>
      </el-tabs>
    </template>
    <template v-if="selected" #footer>
      <div class="profile-actions">
        <a :href="'#/whitelist?agent=' + selected.id">管理技能与工具</a>
        <a v-if="selected.status === 'active'" :href="'#/knowledge?agent=' + selected.id">知识问答</a>
        <el-button @click="edit(selected)">编辑配置</el-button>
        <el-button :type="selected.status === 'active' ? 'danger' : 'primary'" :loading="saving" @click="toggle(selected)">
          {{ selected.status === 'active' ? '停用' : '启用' }}
        </el-button>
      </div>
    </template>
  </el-drawer>

  <el-dialog v-model="dialogOpen" :title="draft?.id ? '编辑员工配置' : '新建数字员工'" width="min(calc(100vw - 24px), 560px)"
    :show-close="!saving" :close-on-click-modal="!saving" :close-on-press-escape="!saving">
    <el-form v-if="draft" label-position="top" @submit.prevent="save()">
      <el-alert v-if="formError" :title="formError" type="error" :closable="false" />
      <el-form-item label="姓名"><el-input v-model="draft.name" maxlength="60" /></el-form-item>
      <el-form-item label="业务角色"><el-input v-model="draft.role" maxlength="120" /></el-form-item>
      <el-form-item label="负责人"><el-input v-model="draft.owner" maxlength="60" /></el-form-item>
      <el-form-item :label="isOrder(draft) ? '岗位说明' : '答复要求'">
        <el-input v-model="draft.instructions" type="textarea" :rows="4" maxlength="2000" show-word-limit />
      </el-form-item>
      <p v-if="isOrder(draft)" class="profile-note">订单试跑使用固定校验规则。模板授予「订单与面单校验」能力。</p>
      <div class="actions">
        <el-button v-if="!draft.id && isOrder(draft)" type="primary" :loading="saving" :disabled="!valid" @click="save(true)">创建并启用</el-button>
        <el-button native-type="submit" :type="draft.id || !isOrder(draft) ? 'primary' : 'default'" :loading="saving" :disabled="!valid">
          {{ draft.id ? '保存配置' : '创建草稿' }}
        </el-button>
      </div>
    </el-form>
  </el-dialog>
</template>

<style scoped>
.employee-toolbar, .employee-filters, .employee-card-head, .employee-card-actions, .profile-summary, .profile-actions {
  display: flex;
  align-items: center;
  gap: 8px;
  flex-wrap: wrap;
}
.employee-toolbar { justify-content: space-between; gap: 14px; margin-bottom: 14px; }
.employee-filters button { border: 1px solid var(--line); background: #fff; border-radius: 24px; padding: 6px 11px; color: var(--muted); cursor: pointer; }
.employee-filters button[aria-pressed='true'] { background: var(--wash); border-color: #cedbd1; color: var(--ink); font-weight: 650; }
.employee-filters span { margin-left: 4px; font: 12px Consolas, monospace; }
.employee-search { max-width: 340px; margin-bottom: 18px; }
.employee-grid { display: grid; grid-template-columns: repeat(auto-fit, minmax(min(100%, 330px), 1fr)); gap: 16px; }
.employee-card { position: relative; display: flex; flex-direction: column; min-width: 0; background: #fff; border: 1px solid var(--line); border-radius: 14px; padding: 19px; }
.employee-card-order { border-color: #e5cabb; background: #fffbf7; }
.employee-card-head { flex-wrap: nowrap; align-items: flex-start; gap: 12px; }
.employee-avatar { display: grid; flex: none; place-items: center; width: 44px; height: 44px; border-radius: 12px; background: var(--wash); color: var(--accent); font-size: 21px; font-weight: 700; }
.employee-card-order .employee-avatar, .order-template .employee-avatar, .profile-heading-order .employee-avatar { color: #fff; background: #a74424; }
.employee-name { flex: 1; min-width: 0; }
.employee-name h2 { margin: 0 0 3px; font-size: 19px; line-height: 1.2; overflow-wrap: anywhere; }
.employee-name p, .employee-summary { margin: 0; color: var(--muted); font-size: 14px; line-height: 1.6; overflow-wrap: anywhere; }
.employee-summary { margin: 15px 0; display: -webkit-box; -webkit-box-orient: vertical; -webkit-line-clamp: 2; overflow: hidden; }
.employee-card-head .status { flex: none; }
.employee-meta { display: flex; flex-wrap: wrap; gap: 6px 12px; margin: auto -19px 0; padding: 12px 19px; border-top: 1px solid var(--line); color: var(--muted); font-size: 13px; overflow-wrap: anywhere; }
.employee-card-order .employee-meta { border-top: 1px dashed #deb49e; }
.employee-card-actions .el-button + .el-button, .profile-actions .el-button + .el-button { margin-left: 0; }
.employee-empty { padding: 22px; text-align: center; border: 1px dashed var(--line); border-radius: 12px; color: var(--muted); }
.order-template { display: flex; gap: 13px; padding: 16px; border: 1px solid #e5cabb; border-radius: 12px; background: #fffbf7; }
.order-template h3 { margin: 0 0 5px; }
.order-template p, .profile-note { margin: 0; color: var(--muted); line-height: 1.6; font-size: 14px; }
.employee-drawer :deep(.el-drawer__header) { margin-bottom: 0; padding-bottom: 16px; border-bottom: 1px solid var(--line); }
.profile-heading { display: flex; align-items: center; min-width: 0; gap: 12px; }
.profile-heading h2 { margin: 0; color: var(--ink); font-size: 22px; line-height: 1.25; overflow-wrap: anywhere; }
.profile-heading p { margin: 3px 0 0; color: var(--muted); font-size: 14px; overflow-wrap: anywhere; }
.profile-summary { gap: 12px; color: var(--muted); font: 13px Consolas, "Microsoft YaHei UI", monospace; margin-bottom: 16px; }
.profile-facts { margin: 0 0 20px; }
.profile-facts div { display: grid; grid-template-columns: 96px minmax(0, 1fr); gap: 10px; padding: 12px 0; border-bottom: 1px solid var(--line); font-size: 14px; }
.profile-facts dt { color: var(--muted); }
.profile-facts dd { margin: 0; overflow-wrap: anywhere; }
.profile-label { font-size: 15px; margin: 0 0 8px; }
.profile-instructions { margin: 0 0 15px; padding: 14px; background: var(--sidebar); border-radius: 8px; line-height: 1.7; white-space: pre-wrap; overflow-wrap: anywhere; }
.profile-actions { justify-content: flex-end; }
.profile-actions a { margin-right: auto; font-size: 14px; text-decoration: underline; text-underline-offset: 3px; }
</style>
