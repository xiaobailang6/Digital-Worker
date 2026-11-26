<script setup>
defineProps({ review: { type: Object, required: true } })

const labels = { passed: '通过校验', review: '待复核', retry: '建议重试' }
</script>

<template>
  <div class="order-review-result">
    <dl class="order-review-counts" aria-label="订单校验统计">
      <div><dt>影响条数</dt><dd>{{ review.total }}</dd></div>
      <div v-for="(label, key) in labels" :key="key"><dt>{{ label }}</dt><dd>{{ review.counts[key] }}</dd></div>
    </dl>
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
.order-issues { margin: 0 0 4px; padding-left: 18px; }
</style>
