import { defineConfig } from 'vitepress'

export default defineConfig({
  title: 'Annotation',
  description: '教材驱动的在线学习文档',
  lang: 'zh-CN',
  cleanUrls: true,
  themeConfig: {
    nav: [{ text: '学习文档', link: '/' }],
    sidebar: {
      '/': [
        {
          text: '本章学习路径',
          items: [{ text: '实数系与复数系', link: '/' }],
        },
      ],
    },
    outline: { level: [2, 3] },
    search: { provider: 'local' },
  },
  vite: {
    // JSXGraph 1.13 ships ESM source behind a package export that Node's SSR
    // loader otherwise externalizes as CommonJS. Bundle it with Vite instead.
    ssr: { noExternal: ['jsxgraph'] },
  },
})
