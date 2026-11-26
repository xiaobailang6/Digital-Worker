<script setup>
import { computed, onMounted, ref } from 'vue'
import { ElMessage, ElMessageBox } from 'element-plus'
import { api, post } from './api'

const labels = { draft: '草稿', active: '已启用', disabled: '已停用' }
const agents = ref([])
const keyword = ref('')
const status = ref('')
const draft = ref(null)
const saving = ref(false)
const error = ref('')
const formError = ref('')
const visible = computed(() => {
  const term = keyword.value.trim().toLowerCase()
  return agents.value.filter(row => (!status.value || status.value === row.status) &&
    [row.name, row.role, row.owner].some(value => value.toLowerCase().includes(term)))
})
const dialogOpen = computed({ get: () => !!draft.value, set: value => { if (!value) draft.value = null } })

async function refresh() {
  try { agents.value = await api('/agents'); error.value = '' }
  catch (e) { error.value = e.message }
}
onMounted(refresh)

function edit(row) {
  draft.value = row ? { ...row } : { name: '', role: '', owner: '', instructions: '' }
  formError.value = ''
}

async function save() {
  if (saving.value) return
  const payload = { ...draft.value }
  saving.value = true
  formError.value = ''
  try {
    if (payload.id) await post('/agents/' + payload.id, payload, 'PUT')
    else await post('/agents', payload)
    draft.value = null
    await refresh()
    ElMessage.success('已保存员工配置')
  } catch (e) { formError.value = e.message }
  finally { saving.value = false }
}

async function toggle(row) {
  const next = row.status === 'active' ? 'disabled' : 'active'
  if (next === 'disabled') {
    try {
      await ElMessageBox.confirm('停用后将停止分派新问答，并阻止后续能力调用。', '停用 ' + row.name,
        { confirmButtonText: '停用', cancelButtonText: '取消' })
    } catch { return }
  }
  saving.value = true
  try {
    await post('/agents/' + row.id, { ...row, status: next }, 'PUT')
    await refresh()
    ElMessage.success(labels[next])
  } catch (e) { ElMessage.error(e.message); await refresh() }
  finally { saving.value = false }
}
</script>

<template>
  <section>
    <header><h2>员工目录</h2><el-button type="primary" @click="edit()">新建员工</el-button></header>
    <el-alert v-if="error" :title="error" type="error" :closable="false" />
    <div class="filters">
      <el-input v-model="keyword" clearable aria-label="搜索员工" placeholder="搜索姓名、职责或负责人" />
      <select v-model="status" aria-label="按员工状态筛选">
        <option value="">全部状态</option>
        <option v-for="(label, key) in labels" :key="key" :value="key">{{ label }}</option>
      </select>
    </div>
    <el-table :data="visible" :empty-text="agents.length ? '暂无匹配员工' : '创建并启用员工后，可以指派知识问答'">
      <el-table-column prop="name" label="员工姓名" min-width="100" />
      <el-table-column prop="role" label="业务角色" min-width="130" />
      <el-table-column prop="owner" label="负责人" min-width="100" />
      <el-table-column label="状态" min-width="105"><template #default="{ row }">
        <span class="status" :class="row.status">{{ labels[row.status] }}</span>
      </template></el-table-column>
      <el-table-column label="操作" min-width="160"><template #default="{ row }">
        <el-button link type="primary" @click="edit(row)">配置</el-button>
        <a :href="'#/whitelist?agent=' + row.id">白名单</a>
        <el-button link :type="row.status === 'active' ? 'danger' : 'primary'" :disabled="saving" @click="toggle(row)">
          {{ row.status === 'active' ? '停用' : '启用' }}
        </el-button>
      </template></el-table-column>
    </el-table>
  </section>
  <el-dialog v-model="dialogOpen" :title="draft?.id ? '编辑员工配置' : '新建员工'" width="min(90vw, 520px)">
    <el-form v-if="draft" label-position="top" @submit.prevent="save">
      <el-alert v-if="formError" :title="formError" type="error" :closable="false" />
      <el-form-item label="姓名"><el-input v-model="draft.name" maxlength="60" /></el-form-item>
      <el-form-item label="业务角色"><el-input v-model="draft.role" maxlength="120" /></el-form-item>
      <el-form-item label="负责人"><el-input v-model="draft.owner" maxlength="60" /></el-form-item>
      <el-form-item label="答复要求"><el-input v-model="draft.instructions" type="textarea" :rows="3" maxlength="2000"
        placeholder="例如，先给结论，再列出处理步骤。" /></el-form-item>
      <el-button native-type="submit" type="primary" :loading="saving"
        :disabled="!draft.name.trim() || !draft.role.trim() || !draft.owner.trim()">保存配置</el-button>
    </el-form>
  </el-dialog>
</template>
