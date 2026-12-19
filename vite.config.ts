import tailwindcss from '@tailwindcss/vite'
import vue from '@vitejs/plugin-vue'
import { fileURLToPath, URL } from 'node:url'
import { defineConfig } from 'vite'

const lens = (path: string) =>
    fileURLToPath(new URL(`./src/fastapi_startkit_lens/${path}`, import.meta.url))

export default defineConfig({
    publicDir: false,
    resolve: {
        alias: {
            '@lens': lens('resources/js'),
        },
    },
    plugins: [vue(), tailwindcss()],
    build: {
        outDir: lens('public'),
        emptyOutDir: true,
        rolldownOptions: {
            input: lens('resources/js/app.ts'),
            output: {
                entryFileNames: 'lens.js',
                assetFileNames: 'lens[extname]',
            },
        },
    },
})
