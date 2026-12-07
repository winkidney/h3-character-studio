import { defineConfig } from 'vite';
import { fileURLToPath, URL } from 'node:url';
import tailwindcss from '@tailwindcss/vite';

export default defineConfig({
  base: './',
  plugins: [tailwindcss()],
  resolve: {alias: {'@': fileURLToPath(new URL('./ui', import.meta.url))}},
});
