<script setup>
import { computed, onMounted, ref } from 'vue'
import { ElMessage } from 'element-plus'
import { api, post } from './api'

const protocols = {
  openai_chat: 'OpenAI 兼容 Chat Completions',
  openai_responses: 'OpenAI Responses',
  anthropic: 'Anthropic Messages',
  ollama: 'Ollama'
}
const presets = [
  { label: 'Anthropic 官方 · Claude', name: 'Anthropic', protocol: 'anthropic', base_url: 'https://api.anthropic.com/v1', hint: '在模型注册表填写 Anthropic 账号有权调用的 Claude 模型 ID。' },
  { label: 'OpenAI 官方 · GPT / Codex', name: 'OpenAI', protocol: 'openai_responses', base_url: 'https://api.openai.com/v1', hint: '使用 OpenAI API Key 和账号可用的 API 模型 ID。' },
  { label: 'DeepSeek 官方', name: 'DeepSeek', protocol: 'openai_chat', base_url: 'https://api.deepseek.com', hint: '注册时填写 DeepSeek API 提供的模型 ID。' },
  { label: '阿里云百炼 · Qwen', name: '阿里云百炼', protocol: 'openai_chat', base_url: 'https://dashscope.aliyuncs.com/compatible-mode/v1', hint: '将 Base URL 替换为 API Key 所属地域或工作空间的兼容地址。' },
  { label: '自定义中转站', name: '', protocol: 'openai_chat', base_url: '', hint: '填写中转站提供的 Base URL、协议和 API Key，模型 ID 以中转站公布的名称为准。' }
]
const sections = { models: '模型注册表', providers: '供应商', trial: '模型试跑' }
const section = ref('models')
const providers = ref([])
const models = ref([])
const probes = ref({})
const pending = ref(new Set())
const checking = ref(false)
const loading = ref(false)
const requestError = ref('')
const editor = ref('')
const providerForm = ref(null)
const modelForm = ref(null)
const template = ref(4)
const saveError = ref('')
const saving = ref(false)
const trialModel = ref('')
const prompt = ref('')
const maxTokens = ref(1024)
const trialError = ref('')
const running = ref(false)
const result = ref(null)
const enabledModels = computed(() => models.value.filter(row => row.enabled && row.provider_enabled))
const trialModels = computed(() => enabledModels.value.filter(row => row.id !== 'ollama-embedding'))

async function load() {
  loading.value = true
  requestError.value = ''
  try {
    const [connections, registry] = await Promise.all([api('/model-providers'), api('/models')])
    providers.value = connections
    models.value = registry
    if (!trialModels.value.some(row => row.id === trialModel.value)) {
      trialModel.value = trialModels.value[0]?.id || ''
    }
  } catch (e) { requestError.value = e.message }
  finally { loading.value = false }
}
onMounted(load)

function openProvider(row) {
  saveError.value = ''
  template.value = 4
  providerForm.value = row ? { ...row, api_key: '', clear_key: false } :
    { name: '', protocol: 'openai_chat', base_url: '', chat_token_field: 'max_tokens', api_key: '', clear_key: false, enabled: true }
  editor.value = 'provider'
}

function applyPreset() {
  const { name, protocol, base_url } = presets[template.value]
  Object.assign(providerForm.value, { name, protocol, base_url, chat_token_field: 'max_tokens', api_key: '' })
}

function openModel(row, providerId) {
  saveError.value = ''
  modelForm.value = row ? { ...row } :
    { provider_id: providerId || providers.value[0]?.id, model_id: '', name: '', enabled: true }
  editor.value = 'model'
}

async function save() {
  if (saving.value) return
  saving.value = true
  saveError.value = ''
  try {
    if (editor.value === 'provider') {
      const { id, name, base_url, protocol, chat_token_field, api_key, clear_key, enabled } = providerForm.value
      await post(id ? '/model-providers/' + id : '/model-providers',
        { name, base_url, protocol, chat_token_field, api_key: api_key || null, clear_key, enabled: !!enabled },
        id ? 'PUT' : 'POST')
      for (const row of models.value.filter(row => row.provider_id === id)) delete probes.value[row.id]
      section.value = 'providers'
    } else {
      const { id, provider_id, model_id, name, enabled } = modelForm.value
      const row = await post(id ? '/models/' + id : '/models',
        { provider_id, model_id, name: name.trim() || model_id.trim().slice(0, 100), enabled: !!enabled }, id ? 'PUT' : 'POST')
      delete probes.value[row.id]
      section.value = 'models'
    }
    editor.value = ''
    providerForm.value = null
    modelForm.value = null
    await load()
    ElMessage.success('配置已保存')
  } catch (e) { saveError.value = e.message }
  finally { saving.value = false }
}

async function check(row) {
  if (pending.value.has(row.id)) return
  pending.value.add(row.id)
  try { probes.value[row.id] = await api('/models/' + row.id + '/check', { method: 'POST' }) }
  catch (e) { probes.value[row.id] = { status: '探测失败', detail: e.message } }
  finally { pending.value.delete(row.id) }
}

async function checkAll() {
  checking.value = true
  try { for (const row of enabledModels.value) await check(row) }
  finally { checking.value = false }
}

function openTrial(id) {
  trialModel.value = id
  section.value = 'trial'
}

async function runTrial() {
  if (running.value || !prompt.value.trim() || !trialModel.value) return
  running.value = true
  trialError.value = ''
  result.value = null
  try { result.value = await post('/models/' + trialModel.value + '/trial', { prompt: prompt.value, max_tokens: maxTokens.value || 1024 }) }
  catch (e) { trialError.value = e.message }
  finally { running.value = false }
}

const dialogOpen = computed({ get: () => !!editor.value, set: visible => {
  if (!visible) {
    editor.value = ''
    providerForm.value = null
    modelForm.value = null
  }
} })
</script>

<template>
  <div class="model-tabs" role="group" aria-label="模型配置视图">
    <button v-for="(label, key) in sections" :key="key" type="button"
      :aria-pressed="section === key" @click="section = key">{{ label }}</button>
  </div>
  <el-alert v-if="requestError" :title="requestError" type="error" :closable="false" />
  <section v-if="section === 'models'" class="model-section">
    <header>
      <div><h2>模型注册表</h2><p>本地模型和已接入的供应商模型。</p></div>
      <div class="toolbar-actions">
        <el-button :loading="checking" :disabled="loading || !enabledModels.length" @click="checkAll">检查全部</el-button>
        <el-button type="primary" @click="providers.length ? openModel() : openProvider()">{{ providers.length ? '添加模型' : '接入供应商' }}</el-button>
      </div>
    </header>
    <el-table :data="models" row-key="id">
      <el-table-column label="模型 / ID" min-width="190">
        <template #default="{ row }"><strong>{{ row.name }}</strong><code v-if="row.name !== row.model_id" class="cell-note">{{ row.model_id }}</code>
          <small v-else class="cell-note">{{ row.purpose }}</small></template>
      </el-table-column>
      <el-table-column prop="provider" label="供应商" min-width="115" />
      <el-table-column label="可用性" min-width="165">
        <template #default="{ row }">
          <template v-if="row.enabled && row.provider_enabled">
            <span class="status" :class="{ succeeded: probes[row.id]?.status === '正常', failed: probes[row.id]?.status === '探测失败' }">
              {{ pending.has(row.id) ? '检查中' : probes[row.id]?.status || '待检查' }}
            </span>
            <small v-if="probes[row.id]?.detail" class="cell-note">{{ probes[row.id].detail }}</small>
            <small v-else-if="probes[row.id]" class="cell-note">{{ probes[row.id].elapsed_ms }} ms</small>
          </template>
          <span v-else class="status">{{ row.provider_enabled ? '已停用' : '供应商已停用' }}</span>
        </template>
      </el-table-column>
      <el-table-column label="操作" min-width="171">
        <template #default="{ row }">
          <el-button link type="primary" :disabled="!row.enabled || !row.provider_enabled || checking"
            :loading="pending.has(row.id)" @click="check(row)">检查</el-button>
          <el-button v-if="row.id !== 'ollama-embedding'" link type="primary" :disabled="!row.enabled || !row.provider_enabled"
            @click="openTrial(row.id)">试跑</el-button>
          <el-button v-if="row.provider_id" link type="primary" @click="openModel(row)">编辑</el-button>
        </template>
      </el-table-column>
    </el-table>
  </section>

  <section v-if="section === 'providers'" class="model-section">
    <header>
      <div><h2>供应商与凭据</h2><p>选择官方接口或填写中转站连接。已保存的 API Key 只显示配置状态。</p></div>
      <el-button type="primary" @click="openProvider()">接入供应商</el-button>
    </header>
    <el-table :data="providers" row-key="id" empty-text="接入供应商后，即可注册并试跑该供应商的模型。">
      <el-table-column label="供应商 / Base URL" min-width="230" show-overflow-tooltip>
        <template #default="{ row }"><strong>{{ row.name }}</strong><code class="cell-note">{{ row.base_url }}</code></template>
      </el-table-column>
      <el-table-column label="协议与凭据" min-width="180">
        <template #default="{ row }">{{ protocols[row.protocol] }}<small class="cell-note">{{ row.has_key ? 'API Key 已配置' : '未配置 API Key' }}</small></template>
      </el-table-column>
      <el-table-column prop="model_count" label="模型数" min-width="75" />
      <el-table-column label="状态" min-width="85"><template #default="{ row }">
        <span class="status" :class="{ active: row.enabled }">{{ row.enabled ? '已启用' : '已停用' }}</span>
      </template></el-table-column>
      <el-table-column label="操作" min-width="135"><template #default="{ row }">
        <el-button link type="primary" @click="openModel(null, row.id)">添加模型</el-button>
        <el-button link type="primary" @click="openProvider(row)">编辑</el-button>
      </template></el-table-column>
    </el-table>
  </section>

  <section v-if="section === 'trial'" class="model-section">
    <header><div><h2>模型试跑</h2><p>本次请求仅使用下面选择的模型和输入文本。</p></div></header>
    <el-alert v-if="trialError" :title="trialError" type="error" :closable="false" />
    <form class="trial-form" @submit.prevent="runTrial">
      <div class="filters model-fields">
        <label>执行模型<select v-model="trialModel" :disabled="running">
          <option :value="''" disabled>请选择模型</option>
          <option v-for="row in trialModels" :key="row.id" :value="row.id">{{ row.provider }} · {{ row.name }}</option>
        </select></label>
        <label>输出上限（Token）<el-input-number v-model="maxTokens" :min="32" :max="8192" :step="32" :disabled="running" /></label>
      </div>
      <el-input v-model="prompt" type="textarea" :rows="5" maxlength="12000" :disabled="running"
        aria-label="试跑输入" placeholder="输入一段用于验证模型的文本或指令" />
      <div class="actions"><el-button type="primary" native-type="submit" :loading="running"
        :disabled="!prompt.trim() || !trialModel">开始试跑</el-button></div>
    </form>
    <div v-if="result" class="query-result" aria-live="polite">
      <header><strong>{{ result.model }}</strong><small>{{ result.elapsed_ms }} ms · 输入 {{ result.input_tokens ?? '—' }} · 输出 {{ result.output_tokens ?? '—' }} Token</small></header>
      <p class="answer">{{ result.answer }}</p>
    </div>
  </section>

  <el-dialog v-model="dialogOpen" :title="editor === 'provider' ? (providerForm?.id ? '编辑供应商' : '接入供应商') : (modelForm?.id ? '编辑模型' : '添加模型')"
    width="min(94vw, 580px)" :close-on-click-modal="!saving" :close-on-press-escape="!saving" :show-close="!saving">
    <el-alert v-if="saveError" :title="saveError" type="error" :closable="false" />
    <form v-if="editor === 'provider' && providerForm" class="model-dialog-fields" @submit.prevent="save">
      <label v-if="!providerForm.id">接入预设<select v-model="template" @change="applyPreset">
        <option v-for="(item, index) in presets" :key="item.label" :value="index">{{ item.label }}</option>
      </select><small>{{ presets[template].hint }}</small></label>
      <label>供应商名称<el-input v-model="providerForm.name" maxlength="80" aria-label="供应商名称" /></label>
      <label>接口协议<select v-model="providerForm.protocol">
        <option v-for="kind in ['openai_chat', 'openai_responses', 'anthropic']" :key="kind" :value="kind">{{ protocols[kind] }}</option>
      </select></label>
      <label>Base URL<el-input v-model="providerForm.base_url" maxlength="512" aria-label="Base URL"
        placeholder="https://gateway.example/v1" /><small>填写接口前缀，路径由接口协议自动补齐。</small></label>
      <label v-if="providerForm.protocol === 'openai_chat'">输出上限参数<select v-model="providerForm.chat_token_field">
        <option value="max_tokens">max_tokens</option><option value="max_completion_tokens">max_completion_tokens</option>
      </select></label>
      <label>API Key<el-input v-model="providerForm.api_key" type="password" autocomplete="new-password"
        :disabled="providerForm.clear_key" aria-label="API Key" :placeholder="providerForm.has_key ? '已配置，留空沿用现有密钥' : '按供应商要求填写'" /></label>
      <label v-if="providerForm.has_key" class="check-line"><input v-model="providerForm.clear_key" type="checkbox" @change="providerForm.api_key = ''"> 清除已保存的 API Key</label>
      <label class="check-line"><input v-model="providerForm.enabled" type="checkbox" :true-value="true" :false-value="false"> 启用供应商</label>
      <el-button type="primary" native-type="submit" :loading="saving"
        :disabled="!providerForm.name.trim() || !providerForm.base_url.trim()">保存供应商</el-button>
    </form>
    <form v-else-if="editor === 'model' && modelForm" class="model-dialog-fields" @submit.prevent="save">
      <label>供应商<select v-model="modelForm.provider_id">
        <option v-for="row in providers" :key="row.id" :value="row.id">{{ row.name }}</option>
      </select></label>
      <label>模型 ID<el-input v-model="modelForm.model_id" maxlength="200" aria-label="模型 ID"
        placeholder="填写供应商控制台或中转站提供的模型 ID" /></label>
      <label>显示名称<el-input v-model="modelForm.name" maxlength="100" aria-label="显示名称" placeholder="留空时使用模型 ID" /></label>
      <label class="check-line"><input v-model="modelForm.enabled" type="checkbox" :true-value="true" :false-value="false"> 启用模型</label>
      <el-button type="primary" native-type="submit" :loading="saving"
        :disabled="!modelForm.provider_id || !modelForm.model_id.trim()">保存模型</el-button>
    </form>
  </el-dialog>
</template>
