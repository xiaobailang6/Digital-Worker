<script setup>
import { computed, onMounted, onUnmounted, ref } from 'vue'
import { CircleCheck, Clock, Collection, Document, Grid, Histogram, House, List, Lock, Setting, User } from '@element-plus/icons-vue'
import Employees from './Employees.vue'
import Capabilities from './Capabilities.vue'
import Knowledge from './Knowledge.vue'
import ModelSettings from './ModelSettings.vue'
import Runs from './Runs.vue'
import WorkspaceNav from './WorkspaceNav.vue'
import { api } from './api'

const pages = {
  overview: { title: '指挥中心', icon: House, subtitle: '查看工作区的员工与知识资产，发起业务问答。' },
  agents: { title: '员工团队', icon: User, subtitle: '构建数字员工，维护岗位配置、能力白名单与启停状态。' },
  knowledge: { title: '知识库 · RAG', icon: Collection, subtitle: '导入业务文档，检查召回片段和回答依据。' },
  runs: { title: '任务列表', icon: Clock, subtitle: '查询员工的知识问答和订单校验，查看结果、调用记录与失败原因。' },
  capabilities: { title: '能力中心', icon: Grid, subtitle: '查看七类能力，登记和维护能力版本。' },
  models: { title: '模型配置', icon: Setting, subtitle: '连接官方 API 或中转站，注册并试跑模型。' },
  whitelist: { title: '白名单', icon: Lock, subtitle: '配置员工可使用的能力、资源范围和风险上限。' },
  approvals: { title: '审批', icon: CircleCheck, subtitle: '审核待发布的能力版本与待执行的工具调用。' },
  'call-logs': { title: '调用记录', icon: List, subtitle: '查看员工的能力调用结果与拦截原因。' }
}
const groups = [
  { label: '工作台', links: ['overview', 'agents', 'knowledge', 'runs'] },
  { label: '配置', links: ['capabilities', 'models'] },
  { label: '治理与维护', links: ['whitelist', 'approvals', 'call-logs'] }
]
const capabilityViews = ['capabilities', 'whitelist', 'approvals', 'call-logs']
const workflow = [
  { route: 'agents', title: '配置并启用员工', description: '设置业务角色与答复要求' },
  { route: 'knowledge', title: '导入业务文档', description: '支持 PDF、TXT 和 Markdown' },
  { route: 'knowledge', title: '指派员工问答', description: '选择执行员工与检索范围' },
  { route: 'runs', title: '查看任务列表', description: '核对答案与引用片段' }
]
const route = ref('overview')
const routeHash = ref('')
const selectedEmployee = computed(() => Number(new URLSearchParams(routeHash.value.split('?')[1]).get('agent')) || '')
const health = ref('checking')
const menuOpen = ref(false)
const main = ref(null)
const overviewReady = ref(false)
const agents = ref([])
const docs = ref([])
const failure = ref('')
const current = computed(() => pages[route.value])
const breadcrumb = computed(() => capabilityViews.includes(route.value) && route.value !== 'capabilities'
  ? '治理与维护' : '工作区')
const metrics = computed(() => [
  { label: '已启用员工', value: agents.value.filter(row => row.status === 'active').length, route: 'agents', icon: User },
  { label: '已入库文档', value: docs.value.length, route: 'knowledge', icon: Document },
  { label: '有效知识片段', value: docs.value.reduce((n, doc) => n + doc.chunks, 0), route: 'knowledge', icon: Histogram }
])

let generation = 0
async function navigate() {
  let key = location.hash.replace('#/', '').split('?')[0]
  const query = location.hash.split('?')[1]
  if (key === 'capabilities' && new URLSearchParams(query).has('agent')) {
    key = 'whitelist'
    history.replaceState(history.state, '', '#/whitelist?' + query)
  }
  routeHash.value = location.hash
  const target = Object.hasOwn(pages, key) ? key : 'overview'
  const moved = target !== route.value
  route.value = target
  menuOpen.value = false
  if (moved) window.scrollTo(0, 0)
  const requestId = ++generation
  failure.value = ''
  try {
    await api('/health')
    if (requestId !== generation) return
    health.value = 'online'
  } catch (e) {
    if (requestId === generation) {
      failure.value = e.message
      health.value = 'offline'
    }
    return
  }
  try {
    if (target === 'overview') {
      const data = await Promise.all([api('/agents'), api('/knowledge/documents')])
      if (requestId === generation) {
        [agents.value, docs.value] = data
        overviewReady.value = true
      }
    }
  } catch (e) {
    if (requestId === generation) failure.value = e.message
  }
}

const desktop = window.matchMedia('(min-width: 761px)')
const closeOnDesktop = ({ matches }) => { if (matches) menuOpen.value = false }
onMounted(() => {
  window.addEventListener('hashchange', navigate)
  desktop.addEventListener('change', closeOnDesktop)
  navigate()
})
onUnmounted(() => {
  window.removeEventListener('hashchange', navigate)
  desktop.removeEventListener('change', closeOnDesktop)
})
</script>

<template>
  <div class="shell">
    <aside class="desktop-sidebar">
      <WorkspaceNav :groups="groups" :pages="pages" :current="route" :health="health" />
    </aside>
    <el-drawer v-model="menuOpen" class="mobile-nav" title="工作区菜单" direction="ltr"
      size="min(19rem, 88vw)" :with-header="false" destroy-on-close>
      <WorkspaceNav :groups="groups" :pages="pages" :current="route" :health="health"
        dismissible @select="menuOpen = false" />
    </el-drawer>
    <div class="workspace">
      <header class="workspace-bar">
        <button class="icon-button menu-toggle" type="button" aria-label="打开左侧菜单"
          aria-haspopup="dialog" :aria-expanded="menuOpen" @click="menuOpen = true">
          <span class="menu-lines" aria-hidden="true"></span>
        </button>
        <div class="breadcrumb"><span>{{ breadcrumb }}</span><span aria-hidden="true">/</span><strong>{{ current.title }}</strong></div>
        <button class="skip-content" type="button" @click="main.focus()">跳到内容</button>
      </header>

      <main ref="main" class="main-content" tabindex="-1">
        <div class="page-heading">
          <h1>{{ current.title }}</h1>
          <p>{{ current.subtitle }}</p>
        </div>
        <el-alert v-if="failure" :title="failure" type="error" :closable="false" />
        <template v-if="route === 'overview'">
          <div class="metrics" aria-label="工作区概览">
            <a v-for="metric in metrics" :key="metric.label" :href="'#/' + metric.route">
              <span><component :is="metric.icon" aria-hidden="true" />{{ metric.label }}</span>
              <strong>{{ overviewReady && !failure ? metric.value : '—' }}</strong>
            </a>
          </div>
          <section class="workflow">
            <header><div><h2>发起一次员工问答</h2><p>从业务文档获取可核对的回答。</p></div>
              <a href="#/knowledge" class="primary-link">打开知识库</a>
            </header>
            <ol class="workflow-steps">
              <li v-for="(step, index) in workflow" :key="step.title">
                <a :href="'#/' + step.route">
                  <span class="step-index">{{ index + 1 }}</span>
                  <span><strong>{{ step.title }}</strong><small>{{ step.description }}</small></span>
                </a>
              </li>
            </ol>
          </section>
        </template>

        <Employees v-if="route === 'agents'" />
        <Knowledge v-if="route === 'knowledge'" :employee="selectedEmployee" />
        <Runs v-if="route === 'runs'" :route-hash="routeHash" />

        <Capabilities v-if="capabilityViews.includes(route)" :key="routeHash" :view="route" :employee="selectedEmployee" />
        <ModelSettings v-if="route === 'models'" />
      </main>
    </div>
  </div>
</template>
