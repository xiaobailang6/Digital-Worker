<script setup>
import { Close } from '@element-plus/icons-vue'

defineProps({
  groups: { type: Array, required: true },
  pages: { type: Object, required: true },
  current: { type: String, required: true },
  health: { type: String, required: true },
  dismissible: Boolean
})
defineEmits(['select'])
</script>

<template>
  <div class="nav-content">
    <div class="nav-heading">
      <a href="#/overview" class="brand" @click="$emit('select')">
        <span class="brand-symbol" aria-hidden="true"></span>
        Digital-Worker
      </a>
      <button v-if="dismissible" class="icon-button" type="button" aria-label="关闭菜单" @click="$emit('select')">
        <Close aria-hidden="true" />
      </button>
    </div>
    <nav class="workspace-nav" aria-label="工作区导航">
      <div v-for="group in groups" :key="group.label" class="nav-group">
        <p>{{ group.label }}</p>
        <a v-for="key in group.links" :key="key" :href="'#/' + key"
          :aria-current="current === key ? 'page' : undefined" @click="$emit('select')">
          <component :is="pages[key].icon" aria-hidden="true" />
          {{ pages[key].title }}
        </a>
      </div>
    </nav>
    <div class="nav-footer">
      <span class="connection-dot" :class="health" aria-hidden="true"></span>
      <div><strong>本地工作区</strong>
        <small role="status">{{ { online: 'API 已连接', offline: 'API 连接异常', checking: '正在连接 API' }[health] }}</small>
      </div>
    </div>
  </div>
</template>
