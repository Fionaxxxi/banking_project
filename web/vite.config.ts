import { defineConfig } from 'vite'
import { nitro } from 'nitro/vite'
import vue from '@vitejs/plugin-vue'
import vueRouter from 'vue-router/vite'
import vueLayouts from 'vite-plugin-vue-layouts'
import vueDevtools from 'vite-plugin-vue-devtools'
import ui from '@nuxt/ui/vite'

// https://vitejs.dev/config/
export default defineConfig({
  plugins: [
    vueRouter({
      dts: 'src/route-map.d.ts'
    }),
    vueLayouts(),
    vue(),

    ui({
      prose: true,
      ui: {
        colors: {
          primary: 'amber',
          neutral: 'stone'
        }
      }
    }),
    nitro({
      serverDir: './server',
      rollupConfig: {
        output: {
          chunkFileNames: chunk => `_chunks/${chunk.name.replace(/[\[\]]/g, '_')}-[hash].mjs`
        }
      }
    })
  ],
  server: {
    host: '0.0.0.0',
    port: 3000
  },
  build: {
    // The remaining largest route chunk is ~543 kB before gzip (~172 kB gzip).
    // Heavy charting and syntax-highlighting runtimes have already been removed.
    chunkSizeWarningLimit: 600,
    rollupOptions: {
      output: {
        chunkFileNames: 'assets/[name]-[hash].js',
        entryFileNames: 'assets/[name]-[hash].js',
        assetFileNames: 'assets/[name]-[hash][extname]'
      }
    }
  }
})

