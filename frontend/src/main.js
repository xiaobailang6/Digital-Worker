import { createApp } from 'vue'
import {
  ElAlert, ElButton, ElDialog, ElDrawer, ElForm, ElFormItem, ElInput, ElInputNumber,
  ElTable, ElTableColumn
} from 'element-plus'
import 'element-plus/dist/index.css'
import './style.css'
import App from './App.vue'

const app = createApp(App)
for (const component of [ElAlert, ElButton, ElDialog, ElDrawer, ElForm, ElFormItem,
  ElInput, ElInputNumber, ElTable, ElTableColumn]) {
  app.use(component)
}
app.mount('#app')
