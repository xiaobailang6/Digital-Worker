<script setup>
import { ref } from 'vue'
import OrderReviewResult from './OrderReviewResult.vue'
import { post } from './api'

const props = defineProps({ employee: { type: Object, required: true } })
const sample = `订单号,面单订单号,运单号,打单状态
DD-1001,DD-1001,YD-1001,未打单
DD-1002,DD-1002,YD-1002,失败
DD-1003,DD-1099,YD-1003,成功`
const sessionId = crypto.randomUUID()
const csv = ref('')
const error = ref('')
const result = ref(null)
const busy = ref(false)
const reading = ref(false)

function setCsv(value) {
  csv.value = value
  error.value = ''
  result.value = null
}

async function loadFile(event) {
  const file = event.target.files[0]
  event.target.value = ''
  if (!file) return
  reading.value = true
  error.value = ''
  try {
    if (file.size > 400_000) throw new Error('请将 CSV 拆分为每批最多 200 条。')
    const text = new TextDecoder('utf-8', { fatal: true }).decode(await file.arrayBuffer())
    if (text.length > 100_000) throw new Error('CSV 内容超过 100,000 字符，请分批提交。')
    setCsv(text)
  } catch (e) { error.value = e instanceof TypeError ? '请上传 UTF-8 编码的 CSV。' : e.message }
  finally { reading.value = false }
}

async function run() {
  if (busy.value || reading.value || !csv.value.trim() || props.employee.status !== 'active') return
  busy.value = true
  error.value = ''
  result.value = null
  try { result.value = await post('/runs/order-review', { agent_id: props.employee.id, csv: csv.value, session_id: sessionId }) }
  catch (e) { error.value = e.message }
  finally { busy.value = false }
}
</script>

<template>
  <form @submit.prevent="run">
    <el-alert v-if="employee.status !== 'active'" title="请在画像底部启用员工后再试跑。" type="info" :closable="false" />
    <el-alert v-if="error" :title="error" type="error" :closable="false" />
    <p class="order-help">粘贴或上传 UTF-8 CSV，每批最多 200 条。仅需订单号、面单订单号、运单号和打单状态。</p>
    <el-input :model-value="csv" type="textarea" :rows="6" maxlength="100000" aria-label="订单 CSV"
      placeholder="订单号,面单订单号,运单号,打单状态" :disabled="busy || reading" @update:model-value="setCsv" />
    <div class="actions order-trial-actions">
      <label class="order-upload">上传 CSV<input type="file" accept=".csv,text/csv" aria-label="上传订单 CSV"
        :disabled="busy || reading" @change="loadFile" /></label>
      <el-button :disabled="busy || reading" @click="setCsv(sample)">填入示例</el-button>
      <el-button native-type="submit" type="primary" :loading="busy" :disabled="!csv.trim() || reading || employee.status !== 'active'">开始校验</el-button>
    </div>
  </form>
  <div v-if="result" class="order-trial-result" aria-live="polite">
    <div class="order-result-head"><strong>校验结果</strong><a :href="'#/runs?id=' + result.run_id">查看任务详情</a></div>
    <p v-if="result.previous_batch" class="order-help">
      同一会话的上批
      <a :href="'#/runs?id=' + result.previous_batch.run_id">#{{ result.previous_batch.run_id }}</a>
      共 {{ result.previous_batch.total }} 条，通过 {{ result.previous_batch.counts.passed }} 条，
      待复核 {{ result.previous_batch.counts.review }} 条，建议重试 {{ result.previous_batch.counts.retry }} 条。
    </p>
    <OrderReviewResult :key="result.run_id" :run-id="result.run_id" :review="result.order_review" />
  </div>
</template>

<style scoped>
.order-help { color: var(--muted); font-size: 14px; line-height: 1.65; margin: 0 0 12px; }
.order-trial-actions { margin-top: 10px; gap: 8px; }
.order-trial-actions .el-button:last-child { margin-left: auto; }
.order-upload { position: relative; display: inline-flex; align-items: center; padding: 0 12px; height: 32px; border: 1px solid var(--el-border-color); border-radius: 8px; color: var(--el-text-color-regular); font-size: 14px; cursor: pointer; overflow: hidden; }
.order-upload:hover { background: var(--sidebar); }
.order-upload:focus-within { outline: 2px solid var(--accent); outline-offset: 3px; }
.order-upload input { position: absolute; inset: 0; width: 100%; opacity: 0; cursor: inherit; }
.order-upload:has(input:disabled) { opacity: .65; cursor: wait; }
.order-trial-result { margin-top: 20px; }
.order-result-head { display: flex; flex-wrap: wrap; justify-content: space-between; gap: 6px; margin-bottom: 10px; }
.order-result-head a { font-size: 14px; text-decoration: underline; text-underline-offset: 3px; }
</style>
