/**
 * Web Vitals 基线：LCP / CLS / 长任务 / 资源体积。
 *
 * 走 e2e harness 的临时后端（fake provider）与本地构建的 dist，
 * 在真实 Chromium 里量两个最关键页面：作品库与故事树。
 *
 * 用法：node e2e/perf-vitals.cjs
 */
'use strict'

const fs = require('node:fs')
const path = require('node:path')

const {
  REPO_ROOT,
  startServer,
  launchBrowser,
  openPage,
  createApi,
} = require('./lib/harness.cjs')

const INIT = `
window.__vitals = { lcp: 0, cls: 0, longTasks: 0, longTaskMs: 0 };
try {
  new PerformanceObserver((list) => {
    for (const entry of list.getEntries()) {
      window.__vitals.lcp = Math.max(window.__vitals.lcp, entry.startTime + entry.duration);
    }
  }).observe({ type: 'largest-contentful-paint', buffered: true });
  new PerformanceObserver((list) => {
    for (const entry of list.getEntries()) {
      if (!entry.hadRecentInput) window.__vitals.cls += entry.value;
    }
  }).observe({ type: 'layout-shift', buffered: true });
  new PerformanceObserver((list) => {
    for (const entry of list.getEntries()) {
      window.__vitals.longTasks += 1;
      window.__vitals.longTaskMs += entry.duration;
    }
  }).observe({ type: 'longtask', buffered: true });
} catch (error) {
  window.__vitals.error = String(error);
}
`

async function seed(api) {
  const project = await api.json('/projects', 'POST', { title: '性能基线项目' })
  const projectId = project.body.id
  let parentId = null
  for (let i = 1; i <= 10; i += 1) {
    const node = await api.json(`/projects/${projectId}/nodes`, 'POST', {
      title: `第 ${i} 章`,
      summary: `第 ${i} 章的事件摘要，用于让画布节点有真实文字。`,
      parent_id: parentId,
    })
    if (!node.body || !node.body.id) throw new Error('建节点失败：' + JSON.stringify(node))
    parentId = node.body.id
  }
  return projectId
}

async function measure(browser, url, readySelector) {
  const view = await openPage(browser)
  await view.page.addInitScript(INIT)
  await view.page.goto(url)
  try {
    await view.page.waitForSelector(readySelector, { timeout: 20000 })
  } catch (error) {
    console.log('未就绪 URL=' + (await view.page.url()))
    console.log('正文片段=' + (await view.page.locator('body').innerText()).slice(0, 300))
    throw error
  }
  // LCP/CLS 需要一点时间稳定下来；不是等接口。
  await view.page.waitForTimeout(1500)
  const data = await view.page.evaluate(() => {
    const nav = performance.getEntriesByType('navigation')[0] || {}
    const resources = performance.getEntriesByType('resource')
    const js = resources.filter((item) => item.name.endsWith('.js'))
    const transfer = js.reduce((sum, item) => sum + (item.transferSize || 0), 0)
    return {
      ...window.__vitals,
      dcl: nav.domContentLoadedEventEnd || null,
      load: nav.loadEventEnd || null,
      jsBytes: transfer,
      jsFiles: js.length,
    }
  })
  await view.page.close()
  return {
    ...data,
    consoleErrors: view.unexpectedConsole().length,
    failedRequests: view.failedRequests.length,
  }
}

async function main() {
  let server = null
  let browser = null
  try {
    server = await startServer()
    const api = createApi(server.base)
    const projectId = await seed(api)
    browser = await launchBrowser()

    const rows = []
    rows.push({ page: '作品库 /', ...(await measure(browser, server.base + '/', 'text=新建项目')) })
    rows.push({
      page: '故事树 /tree',
      ...(await measure(browser, server.base + '/projects/' + projectId + '/tree', '.react-flow')),
    })

    const fmt = (value, digits = 0) => (value === null || value === undefined ? '—' : Number(value).toFixed(digits))
    console.log('| 页面 | LCP | CLS | 长任务 | DCL | Load | JS 传输 | console/失败请求 |')
    console.log('|---|---:|---:|---:|---:|---:|---:|---:|')
    for (const row of rows) {
      console.log(
        '| ' + row.page + ' | ' + fmt(row.lcp) + ' ms | ' + fmt(row.cls, 3) +
        ' | ' + row.longTasks + ' 次 / ' + fmt(row.longTaskMs) + ' ms | ' +
        fmt(row.dcl) + ' ms | ' + fmt(row.load) + ' ms | ' +
        fmt(row.jsBytes / 1024, 1) + ' kB | ' + row.consoleErrors + ' / ' + row.failedRequests + ' |'
      )
    }

    const outDir = path.join(REPO_ROOT, 'docs', 'perf')
    fs.mkdirSync(outDir, { recursive: true })
    const out = path.join(outDir, 'vitals-2026-12-10.json')
    fs.writeFileSync(out, JSON.stringify({ generatedAt: new Date().toISOString(), rows }, null, 2) + '\n')
    console.log('\n已写入 ' + out)
    if (rows.some((row) => row.consoleErrors > 0 || row.failedRequests > 0)) process.exitCode = 1
  } finally {
    if (browser) await browser.close().catch(() => {})
    if (server) await server.stop()
  }
}

main().catch((error) => {
  console.error(error)
  process.exitCode = 1
})
