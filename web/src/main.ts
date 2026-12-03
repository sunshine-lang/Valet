import { createPinia } from 'pinia'
import { createApp } from 'vue'
import App from './App.vue'
import LabApp from './LabApp.vue'
import { directMode } from './lib/agui'
import { router } from './router'
import './style.css'
import 'vue-sonner/style.css'

const app = createApp(directMode ? LabApp : App).use(createPinia())
if (!directMode) app.use(router)
app.mount('#app')
