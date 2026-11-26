<script setup>
import { onMounted, ref } from 'vue'
import { api } from './api'
import OrderReviewResult from './OrderReviewResult.vue'
import References from './References.vue'

const labels = { running: '运行中', succeeded: '已完成', failed: '失败' }
const rows = ref([])
const detail = ref(null)
const error = ref('')
const loading = ref(false)
let requestId = 0

async function refresh() {
  loading.value = true
  error.value = ''
  try { rows.value = await api('/runs') }
  catch (e) { error.value = e.message }
  finally { loading.value = false }
}
async function open(id) {
  const current = ++requestId
  error.value = ''
  try {
    const result = await api('/runs/' + id)
    if (current === requestId) detail.value = result
  } catch (e) { if (current === requestId) error.value = e.message }
}
onMounted(() => {
  refresh()
  const id = new URLSearchParams(location.hash.split('?')[1]).get('id')
  if (id) open(id)
})
</script>
<template>
  <section>
    <header><h2>最近 50 次员工运行</h2><el-button :loading="loading" @click="refresh">刷新记录</el-button></header>
    <el-alert v-if="error" :title="error" type="error" :closable="false" />
    <el-table :data="rows" empty-text="执行知识问答或订单试跑后，可在这里查看结果">
      <el-table-column prop="question" label="任务" min-width="220" show-overflow-tooltip />
      <el-table-column prop="agent_name" label="执行员工" min-width="120" />
      <el-table-column label="状态" min-width="95"><template #default="{ row }">
        <span class="status" :class="row.status">{{ labels[row.status] }}</span>
      </template></el-table-column>
      <el-table-column label="耗时" min-width="90"><template #default="{ row }">{{ row.elapsed_ms == null ? '—' : row.elapsed_ms + ' ms' }}</template></el-table-column>
      <el-table-column label="操作" min-width="100"><template #default="{ row }">
        <el-button link type="primary" @click="open(row.id)">查看详情</el-button>
      </template></el-table-column>
    </el-table>
  </section>
  <section v-if="detail" aria-live="polite">
    <header><h2>运行 #{{ detail.id }}</h2><el-button link @click="detail = null">收起详情</el-button></header>
    <small>{{ detail.agent_name }} · 配置 v{{ detail.profile_version }} · {{ detail.model }} · {{ labels[detail.status] }} · {{ detail.created_at.replace('T', ' ') }}</small>
    <p><strong>{{ detail.question }}</strong></p>
    <p v-if="detail.source">检索范围：{{ detail.source }}</p>
    <el-alert v-if="detail.error" :title="detail.error" type="error" :closable="false" />
    <OrderReviewResult v-if="detail.result?.order_review" :review="detail.result.order_review" />
    <template v-else-if="detail.result">
      <p class="answer">{{ detail.result.answer }}</p>
      <References :hits="detail.result.hits" />
    </template>
  </section>
</template>
