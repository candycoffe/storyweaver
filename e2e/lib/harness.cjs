/**
 * E2E 共享骨架：起临时后端、断言、API 直连、浏览器选择。
 *
 * 为什么要有这一层：之前 13 个脚本散在 D:/tmp 下，各自写一份 `check` 和
 * `api`，端口写死，靠人肉「先起个后端再说」。换台机器就全跑不起来——方案
 * §9.4 要求「每阶段将可重复的回归脚本放入仓库」，可重复的前提是**脚本自己
 * 负责环境**，而不是依赖操作者记得先做哪几步。
 *
 * 三条设计约束：
 *   1. **端口不写死**：并行跑两个 spec 或本机已有服务时，写死端口就撞车。
 *      默认让内核分配空闲端口，只把结果告诉调用方。
 *   2. **数据不落地到仓库**：临时库与 uploads 都放系统临时目录，跑完删掉。
 *      写进 backend/data/ 会污染开发库，也可能被 .gitignore 之外的路径捞走。
 *   3. **失败要说人话**：断言失败要能看出「期望什么、实际什么」，而不是
 *      只抛一个 TimeoutError 让人去猜。
 */

'use strict'

const { spawn, spawnSync } = require('node:child_process')
const fs = require('node:fs')
const net = require('node:net')
const os = require('node:os')
const path = require('node:path')

const REPO_ROOT = path.resolve(__dirname, '..', '..')
const BACKEND_DIR = path.join(REPO_ROOT, 'backend')
const DIST_INDEX = path.join(REPO_ROOT, 'frontend', 'dist', 'index.html')

/** 结果收集器：每个 spec 一个，跑完统一汇总。 */
function createChecks() {
  const results = []
  return {
    results,
    check(name, ok, detail = '') {
      results.push({ name, ok: Boolean(ok), detail: String(detail || '') })
      const suffix = detail ? ` :: ${detail}` : ''
      console.log(`${ok ? 'PASS' : 'FAIL'}  ${name}${suffix}`)
    },
    /** 打印汇总；有失败则设置退出码。 */
    summarize() {
      const failed = results.filter((item) => !item.ok)
      console.log(`\n${results.length - failed.length}/${results.length} 通过`)
      if (failed.length > 0) {
        console.log('失败项：')
        for (const item of failed) {
          console.log(` - ${item.name}${item.detail ? ' :: ' + item.detail : ''}`)
        }
        process.exitCode = 1
      }
      return failed.length === 0
    },
  }
}

/** 让内核分配一个空闲端口再放开——比固定端口稳，也不会占着不放。 */
function freePort() {
  return new Promise((resolve, reject) => {
    const server = net.createServer()
    server.unref()
    server.on('error', reject)
    server.listen(0, '127.0.0.1', () => {
      const { port } = server.address()
      server.close(() => resolve(port))
    })
  })
}

function assertDistBuilt() {
  if (fs.existsSync(DIST_INDEX)) return
  console.error(
    [
      '找不到 frontend/dist/index.html。',
      'E2E 走的是「后端托管已构建前端」的单端口模式，需要先构建：',
      '',
      '    cd frontend && pnpm build',
      '',
      '不在这里自动跑构建：一次要几十秒，且在失败时会把「构建坏了」和',
      '「功能坏了」混成同一个错误，反而更难定位。',
    ].join('\n'),
  )
  process.exit(2)
}

/** 轮询健康检查，直到后端就绪或超时。 */
async function waitForHealth(base, timeoutMs = 60000) {
  const deadline = Date.now() + timeoutMs
  let lastError = null
  while (Date.now() < deadline) {
    try {
      const response = await fetch(`${base}/api/v1/health`)
      if (response.ok) return
      lastError = new Error(`health ${response.status}`)
    } catch (error) {
      lastError = error
    }
    await new Promise((resolve) => setTimeout(resolve, 250))
  }
  throw new Error(`后端在 ${timeoutMs}ms 内没就绪：${lastError?.message || '未知原因'}`)
}

/**
 * 起一个隔离的后端：临时 SQLite + 临时 uploads + fake provider。
 *
 * 用 fake provider 不是偷懒：E2E 要验的是「选区外有没有变」「覆盖前有没有
 * 备份」这类确定性约束，真模型每次输出不同，反而没法断言。
 *
 * 环境变量必须带 `STORYWEAVER_` 前缀。settings 用的是
 * `env_prefix="STORYWEAVER_"`，写成 `LLM_PROVIDER=fake` 会被静默忽略——
 * 而 `backend/.env` 里正好把 provider 设成了 deepseek，于是测试会**真的
 * 调真实模型**：慢、花钱、输出不可复现，且 key 失效时会伪装成功能故障。
 * 这条已经踩过一次，所以这里显式覆盖所有相关键。
 */
async function startServer(options = {}) {
  assertDistBuilt()
  const port = options.port || (await freePort())
  const base = `http://127.0.0.1:${port}`
  const dataDir = fs.mkdtempSync(path.join(os.tmpdir(), 'sw-e2e-'))
  const env = {
    ...process.env,
    // 个别 spec 需要非默认配置（例如多用户模式）；后写的优先。
    ...(options.env || {}),
    STORYWEAVER_DATABASE_URL: `sqlite:///${path.join(dataDir, 'e2e.db').replace(/\\/g, '/')}`,
    STORYWEAVER_UPLOAD_DIR: path.join(dataDir, 'uploads'),
    STORYWEAVER_LLM_PROVIDER: 'fake',
    PYTHONDONTWRITEBYTECODE: '1',
    // 清掉可能从 .env 漏进来的 key，避免「以为在用 fake，其实在花钱」。
    STORYWEAVER_DEEPSEEK_API_KEY: '',
    STORYWEAVER_MINIMAX_API_KEY: '',
    // 后台任务在请求内同步执行，避免「等一下再看」这类不确定等待。
    STORYWEAVER_LEDGER_SYNC_INLINE: 'true',
    STORYWEAVER_AGENT_INLINE: 'true',
    // C2 的后台摘要刷新：开着时，正文一保存就会在后台重算摘要，
    // 「正文变了 → 显示已过期」这个状态在浏览器里根本停不住（内联模式下
    // 甚至是同步完成的）。E2E 要验的是那个状态本身，所以关掉；自动刷新
    // 由 backend/tests/test_summary_refresh.py 覆盖。
    STORYWEAVER_SUMMARY_REFRESH_ENABLED: 'false',
  }

  // 不用 shell：`shell: true` 时 child.pid 是 cmd.exe 的，杀掉它不会带走
  // uvicorn；残留的 python 进程会握着 stdout 管道，让上层 `| tail` 永远等
  // 不到 EOF（表现是整个 run-all 卡住然后被 SIGTERM）。直接 spawn uv 的
  // 可执行文件，pid 才是真正的父进程。
  const child = spawn(
    process.env.SW_E2E_PYTHON || (process.platform === 'win32' ? 'uv.exe' : 'uv'),
    [...(process.env.SW_E2E_PYTHON ? ['-m', 'uvicorn'] : ['run', '--frozen', 'uvicorn']),
      'app.main:app', '--host', '127.0.0.1', '--port', String(port)],
    {
      cwd: BACKEND_DIR,
      env,
      stdio: ['ignore', 'pipe', 'pipe'],
      windowsHide: true,
      // POSIX 上必须让子进程自成进程组：killTree 用负 pid 杀整组，
      // 否则只能杀掉 uv，uvicorn 的 python 会变成孤儿并继续握着管道，
      // 表现为「测试全过了但命令不返回」。Windows 用 taskkill /T，不需要。
      detached: process.platform !== 'win32',
    },
  )

  const logLines = []
  const collect = (chunk) => {
    logLines.push(chunk.toString())
    if (logLines.length > 400) logLines.shift()
  }
  child.stdout.on('data', collect)
  child.stderr.on('data', collect)

  let exited = false
  child.on('exit', () => {
    exited = true
  })
  // 子进程退出后必须显式关掉管道。uvicorn 的 python 被单独杀掉了、uv 也退了，
  // 但 Node 侧的 socket 还开着时，上层的 `| tail` 会一直等 EOF——看起来就是
  // 「测试全过了但命令不返回」。这里把两个流都销毁掉。
  child.on('close', () => {
    child.stdout.destroy()
    child.stderr.destroy()
  })

  /**
   * 杀掉整棵进程树。
   *
   * `uv run` 会再 fork 一个 python 进程跑 uvicorn：只 kill uv，python 会变成
   * 孤儿继续监听端口并握着 stdout。Windows 用 `taskkill /T` 按树杀，POSIX
   * 用负 pid 杀进程组。
   */
  const killTree = (signal) => {
    if (process.platform === 'win32') {
      spawnSync('taskkill', ['/pid', String(child.pid), '/T', '/F'], {
        stdio: 'ignore',
        windowsHide: true,
      })
      return
    }
    try {
      // detached 时子进程自成进程组，负 pid 即整组。
      process.kill(-child.pid, signal)
    } catch {
      try {
        child.kill(signal)
      } catch {
        // 已经退出了
      }
    }
  }

  const stop = async () => {
    if (!exited) {
      killTree('SIGTERM')
      // 给 uvicorn 一点时间收尾；不退就强杀，别让脚本挂住。
      for (let i = 0; i < 20 && !exited; i += 1) {
        await new Promise((resolve) => setTimeout(resolve, 100))
      }
      if (!exited) killTree('SIGKILL')
    }
    child.stdout.destroy()
    child.stderr.destroy()
    // 临时目录可能还被刚杀的进程短暂握着；重试几次再放弃，避免留下垃圾。
    for (let attempt = 0; attempt < 3; attempt += 1) {
      try {
        fs.rmSync(dataDir, { recursive: true, force: true })
        return
      } catch {
        await new Promise((resolve) => setTimeout(resolve, 200))
      }
    }
  }

  try {
    await waitForHealth(base)
    // 自检：确认真的在用 fake。必须放在这里而不是只依赖环境变量——环境变量
    // 写错名字时 FastAPI 照常启动，测试照常「通过」，只是账单是真的。
    // 用 /config 而不是 /health：后者只回 status，看不到 provider。
    const config = await fetch(`${base}/api/v1/config`).then((r) => r.json())
    if (config?.llm_provider !== 'fake') {
      throw new Error(
        `E2E 必须以 fake provider 运行，实际是 ${config?.llm_provider ?? '(未知)'}。` +
          '检查 backend/.env 是否覆盖了 STORYWEAVER_LLM_PROVIDER。',
      )
    }
  } catch (error) {
    await stop()
    const tail = logLines.join('').split('\n').slice(-25).join('\n')
    throw new Error(`${error.message}\n--- 后端日志尾部 ---\n${tail}`)
  }

  return { base, port, dataDir, stop, logs: () => logLines.join('') }
}

/** 轻量 API 客户端：E2E 里大量「造数据 / 查结果」不值得走浏览器。 */
function createApi(base) {
  async function api(pathname, init = {}) {
    const headers = { 'Content-Type': 'application/json', ...(init.headers || {}) }
    const response = await fetch(`${base}/api/v1${pathname}`, { ...init, headers })
    const text = await response.text()
    let body = null
    try {
      body = text ? JSON.parse(text) : null
    } catch {
      body = text
    }
    return { status: response.status, body }
  }
  api.json = (pathname, method, payload) =>
    api(pathname, {
      method,
      body: payload === undefined ? undefined : JSON.stringify(payload),
    })
  return api
}

/**
 * 挑一个能用的浏览器。
 *
 * 默认 chromium；本机没下载 chromium 时退回系统 Edge/Chrome——否则每个
 * 想跑 E2E 的人都得先执行一次 `playwright install`（几百 MB）。用
 * `SW_E2E_BROWSER=edge|chrome|chromium` 可以强制指定。
 */
async function launchBrowser() {
  const { chromium } = requirePlaywright()
  const wanted = (process.env.SW_E2E_BROWSER || '').toLowerCase()
  const attempts =
    wanted === 'chromium'
      ? [{ headless: true }]
      : wanted
        ? [{ channel: wanted, headless: true }]
        : [{ headless: true }, { channel: 'msedge', headless: true }, { channel: 'chrome', headless: true }]

  const failures = []
  for (const options of attempts) {
    try {
      return await chromium.launch(options)
    } catch (error) {
      failures.push(`${JSON.stringify(options)}: ${String(error.message).split('\n')[0]}`)
    }
  }
  throw new Error(
    [
      '没有可用的浏览器。试过：',
      ...failures.map((line) => `  - ${line}`),
      '',
      '装一个浏览器内核：npx playwright install chromium',
      '或指定已有的：SW_E2E_BROWSER=msedge node e2e/run-all.cjs',
    ].join('\n'),
  )
}

/**
 * 解析 playwright-core。它在 e2e/node_modules 里，也可能只在别的工程里，
 * 所以允许用 SW_E2E_PLAYWRIGHT 指到具体目录。
 */
function requirePlaywright() {
  const candidates = [
    'playwright-core',
    process.env.SW_E2E_PLAYWRIGHT,
    'playwright',
  ].filter(Boolean)
  const errors = []
  for (const candidate of candidates) {
    try {
      return require(candidate)
    } catch (error) {
      errors.push(`${candidate}: ${error.code || error.message}`)
    }
  }
  throw new Error(
    [
      '找不到 playwright-core。在 e2e 目录下装一次：',
      '',
      '    cd e2e && npm install',
      '',
      `试过的位置：${errors.join(' | ')}`,
    ].join('\n'),
  )
}

/**
 * 打开一个新页面，顺手收集 console 错误与失败请求。
 *
 * `target` 可以是 Browser，也可以是 BrowserContext（两者都有 `newPage()`）。
 * 草稿恢复要验「浏览器重启后还能恢复」，那需要持久化上下文——它不是
 * `browser.newPage()` 给的，所以把入口放宽，避免 spec 自己再抄一份
 * console / 失败请求的收集逻辑。
 */
async function openPage(target, options = {}) {
  const page = await target.newPage(options)
  const consoleErrors = []
  const failedRequests = []
  page.on('console', (message) => {
    if (message.type() === 'error') consoleErrors.push(message.text())
  })
  page.on('requestfailed', (request) => {
    const url = request.url()
    const reason = request.failure()?.errorText || ''
    // ERR_ABORTED 通常是脚本自己用 goto 打断了未完成的请求，不是产品缺陷；
    // favicon 在单页应用里找不到属正常。两类都不计入失败。
    if (url.includes('favicon')) return
    if (reason.includes('ERR_ABORTED')) return
    failedRequests.push(`${url} :: ${reason}`)
  })
  return {
    page,
    consoleErrors,
    failedRequests,
    /** 过滤掉静态资源 404 这类与功能无关的噪声。 */
    unexpectedConsole() {
      return consoleErrors.filter(
        (text) => !text.includes('Failed to load resource') && !text.includes('502'),
      )
    },
  }
}

/** 运行一个 spec 的 main，负责收尾（关浏览器、停后端）与崩溃上报。 */
async function runSpec(name, main, options = {}) {
  const checks = createChecks()
  let server = null
  let browser = null
  const started = Date.now()
  try {
    const infra = await startServer(options)
    server = infra
    const api = createApi(infra.base)
    browser = await launchBrowser()
    await main({ base: infra.base, api, browser, checks })
    console.log(`\n[${name}] 用时 ${Math.round((Date.now() - started) / 1000)}s`)
  } catch (error) {
    console.error(`\n[${name}] 崩溃：`, error)
    process.exitCode = 1
  } finally {
    if (browser) await browser.close().catch(() => {})
    if (server) await server.stop()
    if (process.exitCode !== 1) checks.summarize()
  }
}

module.exports = {
  REPO_ROOT,
  BACKEND_DIR,
  assertDistBuilt,
  createApi,
  createChecks,
  freePort,
  launchBrowser,
  openPage,
  runSpec,
  startServer,
  waitForHealth,
}
