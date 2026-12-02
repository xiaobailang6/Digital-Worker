<script setup>
import { ref } from 'vue'
import { post } from './api'

const props = defineProps({
  review: { type: Object, required: true },
  runId: { type: Number, required: true }
})
const summary = ref(null)
const counting = ref(false)
const summaryError = ref('')

const labels = { passed: '通过校验', review: '待复核', retry: '建议重试' }

async function countIssues() {
  if (counting.value) return
  summary.value = null
  summaryError.value = ''
  counting.value = true
  try { summary.value = (await post('/runs/' + props.runId + '/order-summary', {})).issues }
  catch (e) { summaryError.value = e.message }
  finally { counting.value = false }
}

function downloadReport() {
  const rows = [
    ['CSV 行', '结果', '原因', '处理建议'],
    ...props.review.rows.map(row => [row.line, labels[row.status], row.issues.join('、'), row.action])
  ]
  const csv = rows.map(row => row.map(value => '"' + String(value).replaceAll('"', '""') + '"').join(',')).join('\r\n')
  const url = URL.createObjectURL(new Blob(['\uFEFF', csv], { type: 'text/csv;charset=utf-8' }))
  const link = document.createElement('a')
  link.href = url
  link.download = '订单校验报告.csv'
  link.click()
  setTimeout(() => URL.revokeObjectURL(url), 1000)
}
</script>

<template>
  <div class="order-review-result">
    <dl class="order-review-counts" aria-label="订单校验统计">
      <div><dt>影响条数</dt><dd>{{ review.total }}</dd></div>
      <div v-for="(label, key) in labels" :key="key"><dt>{{ label }}</dt><dd>{{ review.counts[key] }}</dd></div>
    </dl>
    <div class="order-report-actions">
      <el-button size="small" :loading="counting" @click="countIssues">统计异常</el-button>
      <el-button size="small" @click="downloadReport">下载 CSV 报告</el-button>
    </div>
    <el-alert v-if="summaryError" type="error" :closable="false" :title="summaryError" />
    <div v-if="summary" class="order-issue-summary" aria-live="polite">
      <strong>批次异常统计</strong>
      <ul v-if="summary.length">
        <li v-for="item in summary" :key="item.name">{{ item.name }} · {{ item.count }} 条</li>
      </ul>
      <p v-else>本批未发现异常。</p>
    </div>
    <el-table :data="review.rows" max-height="380" aria-label="逐条校验结果">
      <el-table-column prop="line" label="CSV 行" width="76" />
      <el-table-column label="结果" min-width="100">
        <template #default="{ row }"><span class="status" :class="{ succeeded: row.status === 'passed' }">{{ labels[row.status] }}</span></template>
      </el-table-column>
      <el-table-column label="原因与处理建议" min-width="188">
        <template #default="{ row }">
          <ul v-if="row.issues.length" class="order-issues"><li v-for="issue in row.issues" :key="issue">{{ issue }}</li></ul>
          <span>{{ row.action }}</span>
        </template>
      </el-table-column>
    </el-table>
  </div>
</template>

<style scoped>
.order-review-counts { display: grid; grid-template-columns: repeat(4, minmax(0, 1fr)); padding: 10px 0; margin: 0 0 12px; background: #fffbf7; border: 1px solid #e5cabb; border-radius: 10px; }
.order-review-counts div { padding: 3px 9px; }
.order-review-counts div + div { border-left: 1px dashed #deb49e; }
.order-review-counts dt { color: var(--muted); font-size: 12px; }
.order-review-counts dd { margin: 5px 0 0; color: var(--ink); font: 600 21px Consolas, monospace; }
.order-report-actions { display: flex; justify-content: flex-end; margin: 0 0 8px; }
.order-issue-summary { padding: 10px 12px; margin: 0 0 8px; border: 1px solid var(--line); border-radius: 8px; }
.order-issue-summary ul, .order-issue-summary p { margin: 6px 0 0; }
.order-issues { margin: 0 0 4px; padding-left: 18px; }
</style>
