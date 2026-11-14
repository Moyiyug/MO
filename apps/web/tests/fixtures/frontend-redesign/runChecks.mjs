// Optional acceptance runner: reuses an already installed Playwright package and browser.
// It never installs packages, downloads browsers, or falls back to a real backend.
import { createRequire } from 'node:module'
import { mkdir, writeFile } from 'node:fs/promises'
import { resolve, basename } from 'node:path'
import { pathToFileURL } from 'node:url'
import installOffline from './installOffline.mjs'

const args = process.argv.slice(2)
const option = name => { const index = args.indexOf(name); return index < 0 ? undefined : args[index + 1] }
const packagePath = option('--playwright-package')
const executablePath = option('--browser-executable')
const caseName = option('--case')
if (!packagePath || !executablePath || !caseName || !/^[a-z][a-z0-9-]+$/.test(caseName)) {
  throw new Error('Provide --playwright-package <existing package.json>, --browser-executable <existing browser>, and --case <check name>. No installation is performed.')
}
const { chromium } = createRequire(resolve(packagePath))('playwright')
const root = resolve(import.meta.dirname, '../../../../..')
const casePath = resolve(import.meta.dirname, 'checks', `${caseName}.mjs`)
const name = basename(casePath, '.mjs')
const output = resolve(root, option('--output-dir') ?? 'output/playwright/frontend-s2-s3')
await mkdir(output, { recursive: true })
const browser = await chromium.launch({ headless: true, executablePath: resolve(executablePath) })
const touch = args.includes('--touch')
const context = await browser.newContext({ viewport: { width: 1440, height: 900 }, ...(touch ? { hasTouch: true, isMobile: true } : {}) })
const page = await context.newPage()
const pageErrors = []
page.on('pageerror', error => pageErrors.push(error.message))
page.setDefaultTimeout(10000)
try {
  await installOffline(page, { baseURL: option('--base-url') ?? 'http://127.0.0.1:5176' })
  page.__frontendAcceptance.controls.approvalItems = []
  const { default: run } = await import(pathToFileURL(casePath).href)
  const result = await run(page, { root, output })
  const unmatched = [...new Set(page.__frontendAcceptance.unmatched)]
  const record = { passed: pageErrors.length === 0 && unmatched.length === 0, generatedAtUTC: new Date().toISOString(), sourceRevision: option('--source-revision') ?? null, browser: browser.version(), name, touchEmulation: touch, result, pageErrors, writes: page.__frontendAcceptance.writes, unmatched }
  await writeFile(resolve(output, `${name}.json`), JSON.stringify(record, null, 2))
  console.log(JSON.stringify({ browser: record.browser, name, resultFile: resolve(output, `${name}.json`), pageErrors, writes: record.writes.length, unmatched: record.unmatched }))
  if (pageErrors.length || record.unmatched.length) process.exitCode = 1
} catch (error) {
  await writeFile(resolve(output, `${name}.json`), JSON.stringify({ passed: false, generatedAtUTC: new Date().toISOString(), sourceRevision: option('--source-revision') ?? null, browser: browser.version(), name, touchEmulation: touch, error: error.message, pageErrors, writes: page.__frontendAcceptance?.writes ?? [], unmatched: page.__frontendAcceptance?.unmatched ?? [] }, null, 2))
  await page.screenshot({ path: resolve(output, `${name}-failure.png`), scale: 'css', animations: 'disabled' }).catch(() => {})
  await writeFile(resolve(output, `${name}-failure.txt`), `${error.stack}\n\n${JSON.stringify({ pageErrors, writes: page.__frontendAcceptance?.writes, unmatched: page.__frontendAcceptance?.unmatched, diagnostics: page.__frontendAcceptance?.diagnostics }, null, 2)}\n\n${await page.locator('body').innerText().catch(() => '')}`)
  console.error(error.stack)
  process.exitCode = 1
} finally {
  await browser.close()
}
