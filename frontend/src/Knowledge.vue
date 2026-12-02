<script setup>
import { computed, onMounted, ref, watch } from 'vue'
import { api, post } from './api'
import References from './References.vue'

const props = defineProps({ employee: { type: [Number, String], default: '' } })
const docs = ref([])
const agents = ref([])
const question = ref('')
const topK = ref(3)
const source = ref('')
const selectedAgent = ref(props.employee)
const selectedSkill = ref('')
const skills = ref([])
const result = ref(null)
const uploads = ref([])
const uploading = ref(false)
const running = ref('')
const error = ref('')
const uploadError = ref('')
const activeAgents = computed(() => agents.value.filter(row => row.status === 'active'))
const uploadProgress = computed(() => uploads.value.filter(row => !['等待', '处理中'].includes(row.status)).length)

watch(() => props.employee, employee => {
  selectedAgent.value = employee
  selectedSkill.value = ''
})

async function refreshDocs() { docs.value = await api('/knowledge/documents') }
onMounted(async () => {
  try { await Promise.all([refreshDocs(), api('/agents').then(rows => { agents.value = rows }),
    api('/capabilities').then(rows => { skills.value = rows.filter(c => c.adapter === 'qa_skill') })]) }
  catch (e) { error.value = e.message }
})

async function upload(event) {
  const files = Array.from(event.target.files)
  event.target.value = ''
  if (!files.length || uploading.value) return
  uploading.value = true
  uploadError.value = ''
  uploads.value = files.map(file => ({ name: file.name, status: '等待', detail: '' }))
  try {
    for (const [i, file] of files.entries()) {
      const row = uploads.value[i]
      row.status = '处理中'
      const form = new FormData()
      form.append('file', file)
      try {
        const item = await api('/knowledge/documents', { method: 'POST', body: form })
        row.status = item.status
        row.detail = item.chunks + ' 个片段'
      } catch (e) { row.status = '失败'; row.detail = e.message }
    }
    await refreshDocs()
  } catch (e) { uploadError.value = e.message }
  finally { uploading.value = false }
}

async function run(mode) {
  if (running.value || !question.value.trim()) return
  running.value = mode
  result.value = null
  error.value = ''
  const payload = { question: question.value, top_k: topK.value || 3, source: source.value || null }
  if (mode === 'ask' && selectedAgent.value) {
    payload.agent_id = selectedAgent.value
    if (selectedSkill.value) payload.skill = selectedSkill.value
  }
  try { result.value = await post('/knowledge/' + mode, payload) }
  catch (e) { error.value = e.message }
  finally { running.value = '' }
}
</script>

<template>
  <section>
    <header><h2>知识文档</h2><label class="upload">{{ uploading ? '正在导入…' : '导入文档' }}
      <input type="file" aria-label="导入文档" accept=".pdf,.md,.txt" multiple :disabled="uploading" @change="upload">
    </label></header>
    <p>支持批量选择 PDF、Markdown 或 UTF-8 文本，每个文件最多 8 MiB。</p>
    <el-alert v-if="uploadError" :title="uploadError" type="error" :closable="false" />
    <div v-if="uploads.length" class="import-report" aria-live="polite">
      <strong>本批已处理 {{ uploadProgress }} / {{ uploads.length }} 个文件</strong>
      <ul><li v-for="(item, i) in uploads" :key="i">
        <span>{{ item.name }}</span><span :class="{ 'text-error': item.status === '失败' }">{{ item.status }}
          <small v-if="item.detail">{{ item.detail }}</small></span>
      </li></ul>
    </div>
    <el-table :data="docs" empty-text="导入文档后，可在下方测试召回">
      <el-table-column prop="source" label="文件名" min-width="120" show-overflow-tooltip />
      <el-table-column prop="parser" label="解析器" min-width="68" />
      <el-table-column prop="chunks" label="片段数" min-width="64" />
    </el-table>
  </section>
  <section class="question-panel">
    <h2>检索与问答</h2>
    <el-alert v-if="error" :title="error" type="error" :closable="false" />
    <el-input v-model="question" type="textarea" :rows="3" maxlength="2000"
      placeholder="输入需要从文档中查找的问题" aria-label="检索问题" />
    <div class="filters query-options">
      <label>检索范围<select v-model="source" :disabled="!!running">
        <option value="">全部文档</option><option v-for="doc in docs" :key="doc.source">{{ doc.source }}</option>
      </select></label>
      <label>执行员工<select v-model="selectedAgent" :disabled="!!running">
        <option value="">管理员直接问答</option>
        <option v-for="row in activeAgents" :key="row.id" :value="row.id">{{ row.name }}</option>
      </select></label>
      <label>Top K<el-input-number v-model="topK" :min="1" :max="10" size="small" /></label>
      <label v-if="selectedAgent && skills.length">问答技能<select v-model="selectedSkill" :disabled="!!running">
        <option value="">引用问答</option><option v-for="s in skills" :key="s.id" :value="s.cap_key">{{ s.name }}</option>
      </select></label>
    </div>
    <div class="actions">
      <el-button :loading="running === 'search'" :disabled="!question.trim() || !!running" @click="run('search')">管理员测试召回</el-button>
      <el-button type="primary" :loading="running === 'ask'" :disabled="!question.trim() || !!running" @click="run('ask')">
        {{ selectedAgent ? '指派员工问答' : '引用问答' }}
      </el-button>
      <a v-if="!activeAgents.length" href="#/agents">配置执行员工</a>
    </div>
    <div v-if="result" class="query-result" aria-live="polite">
      <header><strong>{{ result.hits.length ? result.hits.length + ' 条命中' : '未找到相关片段' }} · {{ result.elapsed_ms }} ms</strong>
        <a v-if="result.run_id" :href="'#/runs?id=' + result.run_id">查看任务详情</a></header>
      <p v-if="result.answer" class="answer">{{ result.answer }}</p>
      <References :hits="result.hits" />
    </div>
  </section>
</template>
