<script setup>
import { computed, onMounted, ref } from 'vue'
import { ElMessage, ElMessageBox } from 'element-plus'
import { api, post } from './api'

const props = defineProps({
  view: { type: String, required: true },
  employee: { type: [Number, String], default: '' }
})

const kinds = ['技能', 'MCP', '工具', '模型', '记忆', '搜索', '插件']
const statuses = { succeeded: '成功', failed: '执行失败', pending: '待审批', running: '执行中', denied: '白名单拒绝',
  blocked: '策略阻断', rejected: '已驳回', interrupted: '已中断', dependency: '依赖被拦截' }
const adapters = { catalog: '仅登记', knowledge: '员工问答', order_review: '订单试跑', qa_skill: '问答技能', mcp: '工具发现', mcp_tool: '审批调用', admin: '工作台操作' }
const kind = ref('技能')
const rows = ref([])
const agents = ref([])
const docs = ref([])
const data = ref({ changes: [], grants: [], calls: [], approvals: [], counts: {}, limits: {} })
const subject = ref(props.employee)
const selectedCap = ref(null)
const scope = ref('')
const qaSource = ref('')
const busy = ref(false)
const ready = ref(false)
const error = ref('')
const form = ref(null)
const tool = ref(null)
const argsText = ref('{}')
const toolResult = ref(null)
const reviewing = ref(null)
const reviewRisk = ref(4)
const dialogError = ref('')
const visible = computed(() => rows.value.filter(row => row.kind === kind.value))
const grants = computed(() => data.value.grants.filter(g => g.agent_id === null || g.agent_id === subject.value))
const capability = computed(() => rows.value.find(c => c.id === selectedCap.value))
const catalogById = computed(() => new Map(rows.value.map(row => [row.id, row])))
const success = computed(() => {
  const ok = data.value.counts.succeeded || 0
  const n = ok + (data.value.counts.failed || 0)
  return n ? (100 * ok / n).toFixed(1) + '%' : '—'
})

async function refresh() {
  const needsCatalog = props.view === 'capabilities' || props.view === 'whitelist'
  const [catalog, management, employees, documents] = await Promise.all([
    needsCatalog ? api('/capabilities') : [],
    api('/capabilities/management'),
    needsCatalog ? api('/agents') : [],
    props.view === 'whitelist' ? api('/knowledge/documents') : []
  ])
  rows.value = catalog
  data.value = management
  agents.value = employees
  docs.value = documents
  ready.value = true
}

async function perform(fn, message, destination) {
  if (busy.value) return
  const sourcePage = location.hash
  busy.value = true
  error.value = ''
  dialogError.value = ''
  try {
    if (fn) await fn()
    if (destination) {
      if (location.hash === sourcePage) location.hash = destination
    }
    else await refresh()
    if (message) ElMessage.success(message)
  } catch (e) {
    error.value = e.message
    dialogError.value = e.message
  } finally { busy.value = false }
}
onMounted(() => perform())

function register() {
  dialogError.value = ''
  form.value = { kind: kind.value, name: '', key: '', version: '1', provider: '', action: 'use', risk: 1, url: '', instructions: '' }
}
function submit() {
  perform(async () => {
    const payload = { ...form.value }
    if (payload.kind !== '技能') payload.instructions = ''
    if (payload.instructions.trim()) Object.assign(payload, { action: 'ask', risk: 1 })
    await post('/capabilities/registrations', payload)
    form.value = null
  }, '已提交版本审核', '#/approvals')
}
async function confirmed(message, action) {
  try { await ElMessageBox.confirm(message, '确认权限变更', { confirmButtonText: '确认', cancelButtonText: '取消' }) }
  catch { return }
  await perform(action, '已更新')
}
function allow() {
  const who = agents.value.find(a => a.id === subject.value)?.name || '全部员工（含以后创建的员工）'
  const resource = capability.value?.cap_key === 'search.knowledge' ? scope.value || null : null
  const payload = { cap_id: selectedCap.value, agent_id: subject.value || null, resource }
  confirmed('授予' + who + '使用「' + capability.value.name + ' / ' + capability.value.action + '」' +
    (resource ? '，限文档 ' + resource : '，不限资源范围') + '？', () => post('/capabilities/grants', payload))
}
function grantQA() {
  const id = subject.value
  const resource = qaSource.value || null
  const employee = agents.value.find(a => a.id === id)?.name
  const range = resource ? '「' + resource + '」的检索权限' : '全部文档的检索权限'
  confirmed('为' + employee + '开通引用问答、嵌入和本地聊天模型，并添加' + range + '？',
    () => post('/capabilities/agents/' + id + '/knowledge-grants', { resource }))
}
function changeRisk(event) {
  const id = subject.value
  const limit = Number(event.target.value)
  event.target.value = data.value.limits[id] ?? 1
  confirmed('将该员工的风险上限调整为 L' + limit + '？', () => post('/capabilities/agents/' + id + '/risk', { max_risk: limit }, 'PUT'))
}
function openReview(row) {
  reviewing.value = row
  reviewRisk.value = row.risk
  dialogError.value = ''
}
function review(approve) {
  const row = reviewing.value
  perform(async () => {
    await post('/capabilities/registrations/' + row.id + '/review',
      { approve, risk: row.adapter === 'mcp_tool' ? reviewRisk.value : null })
    reviewing.value = null
  }, approve ? '版本已发布' : '已驳回')
}
function openTool(row) {
  tool.value = row
  argsText.value = '{}'
  dialogError.value = ''
}

function sendTool() {
  perform(async () => {
    await post('/capabilities/tools/' + tool.value.cap_key + '/requests',
      {agent_id: subject.value, arguments: JSON.parse(argsText.value)})
    tool.value = null
  }, '已提交调用', '#/approvals')
}
function decideCall(row, approve) {
  confirmed(approve ? '按所列参数执行本次调用？执行前将复核权限。' : '驳回本次调用？', async () => {
    const result = await post('/capabilities/calls/' + row.id + '/review', { approve })
    if (result.reason && approve) ElMessage.warning(result.reason)
    if (result.result) toolResult.value = result.result
  })
}
</script>
<template>
  <el-alert v-if="error" type="error" :title="error" :closable="false" />
  <el-button v-if="!ready" :loading="busy" @click="perform()">{{ busy ? '加载中' : '重新加载' }}</el-button>
  <template v-else>
    <section v-if="view === 'capabilities'">
      <header><div><h2>能力目录 · {{ rows.length }}</h2><p>近 24 小时成功率 {{ success }} · 白名单拒绝 {{ data.counts.denied || 0 }} 次</p></div>
        <el-button type="primary" @click="register">登记能力</el-button></header>
      <div class="model-tabs"><button v-for="k in kinds" :key="k" :aria-pressed="kind === k" @click="kind=k">{{ k }} ({{ rows.filter(r => r.kind === k).length }})</button></div>
      <a v-if="kind === '模型'" href="#/models">打开模型配置</a>
      <el-table :data="visible" empty-text="该类别暂无已发布版本">
        <el-table-column label="能力" min-width="180"><template #default="{ row }">{{ row.name }}<small class="cell-note">{{ row.cap_key }}</small></template></el-table-column>
        <el-table-column prop="version" label="版本" /><el-table-column prop="provider" label="来源" />
        <el-table-column prop="action" label="动作" /><el-table-column label="风险"><template #default="{ row }">L{{ row.risk }}</template></el-table-column>
        <el-table-column label="接入方式"><template #default="{ row }">{{ adapters[row.adapter] }}</template></el-table-column>
        <el-table-column label="操作"><template #default="{ row }"><el-button v-if="row.adapter === 'mcp_tool'" link
          @click="openTool(row)">指派员工</el-button>
          <el-button v-if="!['admin','knowledge','order_review'].includes(row.adapter)" link type="danger" :disabled="busy"
            @click="confirmed('下线此版本及其所属工具？相关授权将失效。', () => post('/capabilities/versions/' + row.id + '/retire', {}))">下线</el-button>
        </template></el-table-column>
      </el-table>
    </section>
    <section v-if="view === 'whitelist'">
      <header><h2>员工能力授权</h2></header>
      <div class="model-dialog-fields">
        <label>授权对象<select v-model="subject" @change="qaSource=''"><option value="">全部员工</option><option v-for="a in agents" :value="a.id" :key="a.id">{{ a.name }}</option></select></label>
        <label v-if="subject">员工风险上限<select :value="data.limits[subject] ?? 1" @change="changeRisk"><option v-for="n in 5" :value="n-1">L{{ n-1 }}</option></select></label>
        <label>能力与动作<select v-model="selectedCap" @change="scope=''"><option :value="null" disabled>选择已发布版本</option>
          <option v-for="c in rows" :key="c.id" :value="c.id">{{ c.kind }} · {{ c.name }} / {{ c.action }} · L{{ c.risk }}</option></select></label>
        <label v-if="capability?.cap_key === 'search.knowledge'">检索范围<select v-model="scope"><option value="">全部文档</option><option v-for="d in docs" :key="d.source">{{ d.source }}</option></select></label>
        <div><el-button type="primary" :disabled="busy || !capability" @click="allow">添加授权</el-button></div>
      </div>
      <div v-if="subject" class="filters query-options">
        <label>问答授权范围<select v-model="qaSource">
          <option value="">全部文档</option>
          <option v-for="d in docs" :key="d.source" :value="d.source">{{ d.source }}</option>
        </select></label>
        <el-button :disabled="busy" @click="grantQA">授予只读问答组合</el-button>
      </div>
      <p v-if="subject && !rows.some(row => row.adapter === 'mcp_tool')">暂无已发布的 MCP 工具。<a href="#/capabilities">打开能力中心</a></p>
      <p>默认风险上限 L1。L0–L1 在白名单内放行，L2 逐次审批，L3–L4 在单用户模式下阻断。</p>
      <el-table :data="grants" empty-text="当前对象没有授权"><el-table-column label="适用员工"><template #default="{ row }">{{ row.employee || '全部员工' }}</template></el-table-column>
        <el-table-column prop="name" label="能力" /><el-table-column prop="action" label="动作" /><el-table-column prop="version" label="版本" />
        <el-table-column label="范围"><template #default="{ row }">{{ row.resource || '全部' }}</template></el-table-column>
        <el-table-column label="操作" min-width="135"><template #default="{ row }">
          <el-button v-if="subject && catalogById.get(row.cap_id)?.adapter === 'mcp_tool'" link
            :disabled="busy" @click="openTool(catalogById.get(row.cap_id))">指派调用</el-button>
          <el-button link type="danger" :disabled="busy" @click="confirmed('撤销' + (row.employee || '全部员工') + '的此项授权？', () => api('/capabilities/grants/' + row.id, { method: 'DELETE' }))">撤销</el-button>
        </template></el-table-column>
      </el-table>
    </section>
    <template v-if="view === 'approvals'">
      <section><h2>待发布版本 · {{ data.changes.length }}</h2><el-table :data="data.changes" empty-text="没有待发布版本"><el-table-column prop="kind" label="类别" />
        <el-table-column prop="name" label="名称" /><el-table-column prop="version" label="版本" />
        <el-table-column label="操作"><template #default="{ row }"><el-button link @click="openReview(row)">查看并审核</el-button></template></el-table-column></el-table></section>
      <section><h2>待执行调用 · {{ data.approvals.length }}</h2><el-table :data="data.approvals" empty-text="没有待审批调用"><el-table-column prop="employee" label="员工" />
        <el-table-column prop="name" label="工具" /><el-table-column prop="version" label="版本" /><el-table-column prop="request_data" label="执行参数" />
        <el-table-column label="操作"><template #default="{row}"><el-button link :disabled="busy" @click="decideCall(row,true)">批准执行</el-button>
          <el-button link :disabled="busy" @click="decideCall(row,false)">驳回</el-button></template></el-table-column></el-table></section>
    </template>
    <section v-if="view === 'call-logs'"><header><h2>最近 100 次调用</h2><el-button :loading="busy" @click="perform()">刷新</el-button></header>
      <el-table :data="data.calls" empty-text="暂无员工调用"><el-table-column prop="created_at" label="时间" min-width="155"/>
        <el-table-column prop="employee" label="员工"/><el-table-column prop="cap_key" label="能力" min-width="150"/>
        <el-table-column label="结果"><template #default="{row}">{{ statuses[row.status] }}</template></el-table-column><el-table-column prop="reason" label="原因"/>
        <el-table-column label="问答运行"><template #default="{row}"><a v-if="row.run_id" :href="'#/runs?id='+row.run_id">#{{ row.run_id }}</a></template></el-table-column></el-table></section>
  </template>
  <el-dialog :model-value="!!form" title="登记能力版本" width="min(92vw, 540px)" @close="form=null">
    <form v-if="form" class="model-dialog-fields" @submit.prevent="submit">
      <el-alert v-if="dialogError" type="error" :title="dialogError" />
      <label>类别<select v-model="form.kind"><option v-for="k in kinds">{{ k }}</option></select></label>
      <label>名称<el-input v-model="form.name" required maxlength="120"/></label>
      <label>稳定标识<el-input v-model="form.key" required placeholder="例如 ops.inventory" pattern="[a-z][a-z0-9_.\-]{1,79}"/></label>
      <label>版本<el-input v-model="form.version" required maxlength="80"/></label>
      <label>来源或提供方<el-input v-model="form.provider" required maxlength="180"/></label>
      <label v-if="form.kind === '技能'">问答技能指令（可选）<el-input v-model="form.instructions" type="textarea" maxlength="2000" placeholder="例如，先列库存差异，再给出引用。"/></label>
      <small v-if="form.kind === '技能' && form.instructions.trim()">动作 ask · L1 · 员工还需获得只读问答组合授权。</small>
      <template v-else><label>动作标识<el-input v-model="form.action" required maxlength="64"/></label>
        <label>风险等级<select v-model="form.risk"><option v-for="n in 5" :value="n-1">L{{ n-1 }}</option></select></label></template>
      <label v-if="form.kind === 'MCP'">Streamable HTTP 地址<el-input v-model="form.url" required placeholder="http://127.0.0.1:端口/mcp"/></label>
      <small v-if="form.kind === 'MCP'">提交时验证连接并读取工具清单，发布服务后逐项审核工具。</small>
      <small v-else-if="form.kind !== '技能' || !form.instructions.trim()">此版本用于目录登记。供应商模型可在模型配置页接入。</small>
      <el-button native-type="submit" type="primary" :loading="busy">提交审核</el-button>
    </form></el-dialog>
  <el-dialog :model-value="!!reviewing" title="审核能力版本" width="min(92vw, 600px)" @close="reviewing=null">
    <div v-if="reviewing" class="model-dialog-fields"><el-alert v-if="dialogError" type="error" :title="dialogError" />
      <strong>{{ reviewing.name }} · {{ reviewing.version }}</strong><span>{{ reviewing.cap_key }} / {{ reviewing.action }} · {{ reviewing.provider }} · L{{ reviewing.risk }}</span>
      <pre v-if="Object.keys(reviewing.settings).length">{{ JSON.stringify(reviewing.settings, null, 2) }}</pre>
      <label v-if="reviewing.adapter === 'mcp_tool'">工具风险<select v-model="reviewRisk"><option v-for="n in [2,3,4]" :value="n">L{{ n }}</option></select></label>
      <div><el-button type="primary" :disabled="busy" @click="review(true)">发布版本</el-button><el-button :disabled="busy" @click="review(false)">驳回</el-button></div>
    </div></el-dialog>
  <el-dialog :model-value="!!toolResult" title="工具执行结果" width="min(92vw, 600px)" @close="toolResult=null"><pre>{{ JSON.stringify(toolResult,null,2) }}</pre></el-dialog>
  <el-dialog :model-value="!!tool" title="指派工具调用" width="min(92vw, 540px)" @close="tool=null"><div v-if="tool" class="model-dialog-fields">
    <el-alert v-if="dialogError" type="error" :title="dialogError" /><strong>{{ tool.name }}</strong>
    <label>员工<select v-model="subject"><option value="" disabled>选择员工</option><option v-for="a in agents.filter(a=>a.status==='active')" :value="a.id">{{ a.name }}</option></select></label>
    <label>调用参数（JSON 对象）<el-input v-model="argsText" type="textarea" :rows="4"/></label>
    <el-button type="primary" :disabled="!subject || busy" @click="sendTool">提交调用</el-button>
  </div></el-dialog>
</template>
<style scoped>
pre { white-space: pre-wrap; overflow-wrap: anywhere; max-height: 18rem; overflow: auto; }
</style>
