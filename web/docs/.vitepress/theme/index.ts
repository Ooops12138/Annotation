import { createPinia } from 'pinia'
import DefaultTheme from 'vitepress/theme'
import type { Theme } from 'vitepress'
import LearningDocumentPage from '../../../src/components/domain/LearningDocumentPage.vue'
import '../../../src/style.css'
import './custom.css'

export default {
  extends: DefaultTheme,
  enhanceApp({ app }) {
    app.use(createPinia())
    app.component('LearningDocumentPage', LearningDocumentPage)
  },
} satisfies Theme
