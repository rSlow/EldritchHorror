import {defineConfig} from 'vite'
import react from '@vitejs/plugin-react'
import path from 'path'

export default defineConfig({
    plugins: [react()],
    resolve: {
        alias: {
            '@': path.resolve(import.meta.dirname, './src'),
            '@components': path.resolve(import.meta.dirname, './src/components'),
            '@features': path.resolve(import.meta.dirname, './src/features'),
            '@shared': path.resolve(import.meta.dirname, './src/shared'),
            '@services': path.resolve(import.meta.dirname, './src/services'),
            '@hooks': path.resolve(import.meta.dirname, './src/hooks'),
            '@types': path.resolve(import.meta.dirname, './src/types'),
        },
    },
    server: {
        host: true,
        port: 5173,
        strictPort: true,
    },
    css: {
        preprocessorOptions: {
            scss: {
                // Глобальные переменные/миксины будут доступны во всех .scss файлах
                additionalData: `@use "@/styles/variables.scss" as *;`
            }
        }
    }
})
