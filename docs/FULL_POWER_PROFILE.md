# Full Power execution profile

The owner can enable **Full Power** in Settings > Local resources using the explicit confirmation checkbox. Default is **Balanced**. It is persisted to the existing owner-local SQLite settings table and survives restarting the app. It is an execution admission preference, not a tool permission grant. Switching back takes effect immediately for new admissions without stopping existing work. Full reset removes the preference; encrypted backup restore starts in Balanced and stopped mode rather than replaying the source opt-in.

For a new isolated data directory only, the alternative launch seed is:

```powershell
$env:PERSONAL_AGENT_RESOURCE_PROFILE = 'full_power'
.\desktop\Start_Personal_Agent.cmd
```

Use the separate candidate launcher/data directory for testing; do not replace an existing installation. Seed applies only before the preference is first created; dashboard changes take precedence over stale environment variables. Candidate launch forwards only the validated setting, not unrelated agent configuration. Existing optional model download, checksums, model-specific RAM budgets, image model gates, and loopback binding are unchanged.

| Available physical memory | Balanced | Full Power |
|---|---|---|
| Unknown or below 512 MiB | 1 bounded worker, no new model/child | Same |
| 512 MiB to below 2 GiB | 1 bounded worker or 1 configured model | Up to 2 bounded workers, eligible 1 owned child; one configured model exclusively |
| 2 GiB or more | Up to 2 shared admissions incl. at most 1 model; eligible 1 child | Same |

The scheduler queues deferred worker jobs. A newly claimed child rechecks admission just before launch; if resource eligibility changes, the same durable occurrence is released for later retry, not marked completed or duplicated. Running work is not killed merely because memory falls or the owner changes profile. STOP retains its existing owned-work cancellation and approval controls. Unrelated applications, files, process memory, and credentials are not touched.

Owner-authenticated GET /api/resources and GET /api/resources/profile expose actual resource samples, selected profile, bounded worker admission, isolated_worker_allowed and exclusive_model. PUT /api/resources/profile requires `{"profile":"full_power","confirm":true}` or the same explicit request for balanced. The profile does not bypass STOP, enable unsupported tools, install models, change GPU settings or guarantee OS resources. No automatic GPU/model loading/unloading, remote execution or unrestricted agent concurrency is added by this patch.

Tests cover low-memory admission fixtures (not actual machine measurements), default and persisted preference, access authorization and strict confirmation, cross-origin rejection, real independent child-process receipt, no child launch after a critical memory sample, durable retry of the same occurrence, backup safety and preview-launch environment allowlisting. The actual child process is not mocked in completion cases.


## Windows acceptance evidence

A disposable owner-authenticated HTTP server measured **977,551,360 bytes** available via Windows GlobalMemoryStatusEx (low tier). Balanced reported one shared slot and Full Power reported two. An actual independent child process (PID 17804) completed one synthetic checklist occurrence in approximately 0.782 seconds, with exact readback, independent process verification, exit code 0, and one attempt. The checklist receipt does not claim the items themselves were performed. The disposable backend was stopped and restarted: the persisted Full Power preference and the exact completed occurrence remained, with no duplicate. The profile was changed back to Balanced. No installed application, configured model, or personal data was altered.
