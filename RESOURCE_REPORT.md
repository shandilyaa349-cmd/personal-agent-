# RESOURCE_REPORT — measured Windows runtime
Sample UTC: 2026-12-30 14:43:00.442466. Source: actual owner-authenticated local v0.6 /api/resources on isolated disposable fresh data; no host identifier or private file content read.

| Metric | Actual measured value |
|---|---|
| OS / architecture | Windows 10, AMD64; OS build 10.0.19045 observed earlier |
| Visible logical CPUs | 4 |
| Total visible physical RAM | 8,401,317,888 bytes (7.82 GiB, approximately 8 GB) |
| Available RAM at sample | 2,220,032,000 bytes (2.07 GiB); earlier reading during development 1,724.75 MiB available |
| Mounted workspace volume total | 255,402,758,144 bytes (237.86 GiB) |
| Mounted volume used/free | 152,314,077,184 bytes used (141.85 GiB); 103,088,680,960 bytes free (96.01 GiB) |
| Disposable app data aggregate | 196,695 bytes (192.08 KiB), 3 regular files, 6 entries inspected, complete bounded metadata scan. This is a fresh synthetic workspace, not the owner's production usage. |
| Measured original isolated source checkout | 1,295,902 bytes / 198 files (including Git metadata, before new dependencies and implementation) at 14:26 UTC |
| Pinned local Qwen 2.5 0.5B Q4_K_M GGUF | 491,400,032 bytes (468.64 MiB); reused existing verified local model, no new provider purchase |
| Per-agent disk or VM quota | UNKNOWN / not separately enforced. Mounted disk size is not a guaranteed app quota. |
| GPU allocation | Not measured or claimed. Actual tested inference CPU local. |
| Toolchain | System Python 3.12.10, FastAPI 0.170.6, httpx 0.29.0, cryptography 50.0.2, uvicorn 0.58.0, Playwright 1.62.0; earlier verified embedded Windows Python runtime used for Qwen live test; Node v26.15.1, Next.js 16.5.3. |

Resource dashboard actual Chromium rendering and refreshed owner sample passed. Returns aggregate counters only, no token, vault, root paths or host identity. App-owned metadata measurement capped at 5,000 entries and 0.5 seconds, skips links/hardlinks and labels partial scans. Windows GlobalMemoryStatusEx actual counters; Unix visible page counters fallback. Default application limits: model stream 128 output tokens / 2,000 text characters / 45 s request deadline; research response 262,144 bytes, bounded deadline and only exact allowed HTTPS. Two bounded local specialists (max 100 job records, 10 occurrences/job, interval 60–86,400s), fixture browser and owned editor bounded lifetime, approval expirations. These are application controls, not OS resource quotas or cloud machine allocation.

No private Muse account inspected. The user-supplied reference does not establish a guaranteed Muse hardware allocation. We do not infer a 150 GB cloud workspace, CPU/RAM guarantee, free service quota or GPU entitlement. This laptop's ~8GB visible RAM motivated CPU-only Qwen and capped concurrency. Recommend more RAM (16 GB+) only if user later needs multiple model/browser workers. Browser and jobs are local; laptop asleep/off means no background execution unless an independently configured always-on worker exists. No paid/cloud API or subscription incurred by this batch.

## v0.7 actual disposable runtime sample
Sample UTC 2026-12-30T15:31:43.435815+00:00. Actual owner-authenticated API aggregate (no private file content):
```json
{
  "sampled_at_utc": "2026-12-30T15:31:43.301638+00:00",
  "runtime": {
    "os": "Windows",
    "release": "10",
    "architecture": "AMD64",
    "logical_cpu_visible": 4,
    "python_version": "3.12.10"
  },
  "memory": {
    "total_bytes": 8401317888,
    "available_bytes": 2230366208,
    "source": "Windows GlobalMemoryStatusEx"
  },
  "workspace_volume": {
    "total_bytes": 255402758144,
    "used_bytes": 153121054720,
    "free_bytes": 102281703424
  },
  "workspace": {
    "bytes_counted": 258135,
    "regular_files_counted": 3,
    "entries_inspected": 6,
    "skipped_or_unsafe_entries": 0,
    "complete": true,
    "entry_limit": 5000,
    "time_budget_seconds": 0.5,
    "scope": "app-owned data directory; metadata only; links and hardlinks excluded"
  },
  "enforced_quota": null,
  "configured_limits": {
    "local_model_stream_max_tokens": 128,
    "stream_output_chars": 2000,
    "stream_timeout_seconds": 45,
    "research_response_bytes": 262144
  },
  "note": "OS-visible resources and mounted volume capacity are not guaranteed per-agent quotas. Configured limits are application boundaries, not VM or GPU allocations. No files were read."
}
```

## v0.8
v0.8 actual owner-only backend RSS/peak, CPU interval, process uptime, model-cache metadata and specialist/typed-run aggregate counters. Actual focused resource tests passed except OS symlink guard. Full native package measurements pending. See PERFORMANCE_REPORT.md.
