import '../css/lens.css'

import App from '@lens/App.vue'
import { listenToHistory } from '@lens/router'
import { createApp } from 'vue'

listenToHistory()
createApp(App).mount('#app')
