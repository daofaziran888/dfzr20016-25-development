import { fileURLToPath, URL } from 'node:url'
import { defineConfig, type Plugin } from 'vite'
import vue from '@vitejs/plugin-vue'

// 后端地址默认取本文件里写的端口，起服务时可以用 VITE_PROXY_TARGET 覆盖，
// 这样换端口调试或做启动探针时前端不用改代码。
const proxyTarget = process.env.VITE_PROXY_TARGET ?? 'http://127.0.0.1:8000'

// public/desk 是独立的「首页反馈」静态页（/desk/index.html）。
// Vite 不会为目录路径自动返回其中的 index.html，这里把 /desk 与 /desk/
// 归一到 /desk/index.html，避免从目录地址打开时落到 Vue 外壳。
function rewriteDeskPath(req: { url?: string }, next: () => void): void {
  const rawUrl = req.url || ""
  const pathname = rawUrl.split("?")[0]
  if (pathname === "/desk" || pathname === "/desk/") {
    const query = rawUrl.includes("?") ? `?${rawUrl.split("?")[1]}` : ""
    req.url = `/desk/index.html${query}`
  }
  next()
}

function deskEntry(): Plugin {
  return {
    name: "desk-entry",
    configureServer(server) {
      server.middlewares.use((req, _res, next) => rewriteDeskPath(req, next))
    },
    configurePreviewServer(server) {
      server.middlewares.use((req, _res, next) => rewriteDeskPath(req, next))
    },
  }
}

export default defineConfig({
  plugins: [vue(), deskEntry()],
  resolve: {
    alias: {
      '@': fileURLToPath(new URL('./src', import.meta.url)),
    },
  },
  server: {
    host: '127.0.0.1',
    port: 5173,
    // 关掉自动打开页面：起服务时只打印地址，不拉起浏览器
    open: false,
    strictPort: false,
    proxy: {
      '/api': {
        target: proxyTarget,
        changeOrigin: true,
      },
    },
  },
  preview: {
    host: '127.0.0.1',
    port: 4173,
    proxy: {
      '/api': {
        target: proxyTarget,
        changeOrigin: true,
      },
    },
  },
  build: {
    outDir: 'dist',
    sourcemap: false,
  },
})
