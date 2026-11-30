import { defineConfig } from '@playwright/test';

export default defineConfig({testDir: './tests', workers: 1, timeout: 120_000, expect: {timeout: 25_000}});
