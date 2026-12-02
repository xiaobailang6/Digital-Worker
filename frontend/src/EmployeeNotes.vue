<script setup>
import { onMounted, ref } from 'vue'
import { api, post } from './api'

const props = defineProps({
  employeeId: { type: Number, required: true },
  orderWorkflow: { type: Boolean, default: false }
})
const notes = ref('')
const saved = ref(null)
const busy = ref(false)
const error = ref('')
const feedback = ref('')
const path = '/agents/' + props.employeeId + '/notes'

async function load() {
  busy.value = true
  error.value = ''
  feedback.value = ''
  try {
    saved.value = await api(path)
    notes.value = saved.value.notes
  } catch (e) { error.value = e.message }
  finally { busy.value = false }
}

async function save() {
  if (!saved.value || busy.value) return
  busy.value = true
  error.value = ''
  feedback.value = ''
  try {
    saved.value = await post(path, { notes: notes.value, version: saved.value.version }, 'PUT')
    notes.value = saved.value.notes
    feedback.value = '已保存作业备忘。'
  } catch (e) { error.value = e.message }
  finally { busy.value = false }
}

onMounted(load)
</script>

<template>
  <div class="employee-notes">
    <div v-if="orderWorkflow" class="memory-session">
      <h3>短期记忆</h3>
      <p>同一订单试跑会话保留上一成功批次的数量摘要，有效期为 30 分钟。下次成功校验时可查看上批摘要。</p>
    </div>
    <form @submit.prevent="save">
      <h3>长期作业备忘</h3>
      <p>记录这名员工的 SOP 或复核口径，供已授权的知识问答参考。</p>
      <el-alert v-if="error" type="error" :closable="false" :title="error" />
      <el-input v-if="saved" v-model="notes" aria-label="长期作业备忘" type="textarea" :rows="5"
        maxlength="2000" show-word-limit :disabled="busy" />
      <div class="actions">
        <el-button v-if="saved" native-type="submit" type="primary" :loading="busy"
          :disabled="notes.trim() === saved.notes">保存备忘</el-button>
        <el-button v-if="error" :disabled="busy" @click="load">重新读取</el-button>
        <small v-if="saved?.updated_at">更新于 {{ saved.updated_at.replace('T', ' ') }}</small>
      </div>
      <p v-if="feedback" role="status">{{ feedback }}</p>
    </form>
  </div>
</template>

<style scoped>
.employee-notes { display: grid; gap: 16px; }
.employee-notes h3 { font-size: 16px; margin: 0 0 6px; }
.employee-notes p { margin: 0 0 12px; line-height: 1.6; color: var(--muted); }
.employee-notes .memory-session { padding: 14px; border: 1px solid var(--line); border-radius: 8px; background: var(--wash); }
.memory-session p { margin-bottom: 0; }
.employee-notes .el-alert { margin-bottom: 8px; }
</style>
