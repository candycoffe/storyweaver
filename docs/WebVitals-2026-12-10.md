# Web Vitals 基线（2026-12-10）

## 结果

| 页面 | LCP | CLS | 长任务 | DCL | Load | JS 传输 | console / 失败请求 |
|---|---:|---:|---:|---:|---:|---:|---:|
| 作品库 `/` | 616 ms | 0.000 | 0 次 | 191 ms | 191 ms | 627.7 kB | 0 / 0 |
| 故事树 `/projects/:id/tree`（10 节点） | 592 ms | 0.001 | 1 次 / 70 ms | 64 ms | 64 ms | 950.0 kB | 0 / 0 |

读法：

- **LCP < 1 s**：本地回环、无网络延迟，属于「前端本身」的上限；线上还叠加网络与 TLS。
- **CLS ≈ 0**：路由级拆包的 Suspense 占位没有把内容顶动。
- **树页只有一次 70 ms 长任务**：React Flow + dagre 首次布局；没有连续掉帧。
- **JS 传输 627.7 / 950.0 kB 是未压缩值**：本地 uvicorn 静态服务不发 gzip；线上 nginx 开了 gzip，首屏实际约 101 kB（gzip），树页 chunk 另约 95 kB。

## 复现

```bash
cd frontend && pnpm build        # 必须是默认 base，不能用 --mode loom
cd .. && node e2e/perf-vitals.cjs
```

脚本用 e2e harness 起临时后端（fake provider），在真实 Chromium 里用 PerformanceObserver 采集 LCP / CLS / longtask，并统计 JS transferSize。原始数据：`docs/perf/vitals-2026-12-10.json`。

## 局限

- 本地回环，不含真实网络、CDN、nginx 与 TLS 开销。
- 未压 CPU/网络；低端机上的 LCP 会明显更差。
- 只测了作品库与故事树两个页面；正文页（长文本）未测。
- 未采集 INP：需要真实交互事件，脚本目前只做加载期指标。
