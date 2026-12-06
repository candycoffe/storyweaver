/**
 * 跑 e2e/specs 下的全部（或指定）spec。
 *
 * 串行执行而不是并行：每个 spec 会起一个 uvicorn，并行时几个 Python 进程
 * 抢 CPU 会让 Playwright 的等待超时变得不稳定——E2E 的假失败比慢更烦人。
 *
 * 用法：
 *   node e2e/run-all.cjs                 # 全部
 *   node e2e/run-all.cjs backup-restore  # 只跑名字里含该串的
 */
'use strict'

const { spawnSync } = require('node:child_process')
const fs = require('node:fs')
const path = require('node:path')

const SPEC_DIR = path.join(__dirname, 'specs')
const filter = process.argv[2] || ''

const specs = fs
  .readdirSync(SPEC_DIR)
  .filter((name) => name.endsWith('.cjs'))
  .filter((name) => !filter || name.includes(filter))
  .sort()

if (specs.length === 0) {
  console.error(`没有匹配的 spec（过滤词：${filter || '(空)'}）`)
  process.exit(2)
}

console.log(`准备跑 ${specs.length} 个 spec：${specs.join(', ')}\n`)

const failures = []
for (const spec of specs) {
  const label = spec.replace(/\.cjs$/, '')
  console.log(`\n${'='.repeat(60)}\n${label}\n${'='.repeat(60)}`)
  const started = Date.now()
  // 用 sync 串行：父进程阻塞住，保证同一时刻只有一个后端 + 一个浏览器。
  const result = spawnSync(process.execPath, [path.join(SPEC_DIR, spec)], {
    stdio: 'inherit',
    cwd: path.join(__dirname, '..'),
  })
  const seconds = Math.round((Date.now() - started) / 1000)
  if (result.status !== 0) {
    failures.push({ label, status: result.status, seconds })
  } else {
    console.log(`\n[${label}] 通过，用时 ${seconds}s`)
  }
}

console.log(`\n${'='.repeat(60)}`)
if (failures.length === 0) {
  console.log(`全部 ${specs.length} 个 spec 通过`)
} else {
  console.log(`${failures.length}/${specs.length} 个 spec 失败：`)
  for (const item of failures) {
    console.log(` - ${item.label}（退出码 ${item.status}，${item.seconds}s）`)
  }
  process.exitCode = 1
}