# v0.2 extension: actual work, not chatbot-only

Continue the independent Personal Agent OS project. Keep v0.1 release intact and retain its tested local model and communication architecture. This development pass implements additional executable capabilities rather than claiming parity with proprietary cloud agents.

## Prioritized functional requirements
- Durable bounded multi-step workflow: user supplies instruction/steps, sees exact preview, approves once, each step executed and recorded with real result; stop/cancel prevents remaining work. A model may suggest a plan but cannot dispatch arbitrary tools. Explicit input validation.
- Document and email draft: actually create app-owned Office documents and standard EML draft, verify output; display downloadable artifacts, no real outgoing mail.
- Read-only public web research: explicitly approved HTTPS public URL, bounded text extraction with source link, strict no private-network targets or credentials. No browser session, arbitrary webpage actions or form submit.
- Supported laptop/phone actions: user-approved small allowlists of native app/dialer/settings or browser handoffs, no arbitrary shell/remote control, no hidden microphone/recording, no permission bypass. Platform dispatch is not outcome verification.
- Daily briefing: durable scheduled task produces local activity while backend runs, no automatic external messaging. Android local checklist/reminder and supported platform handoffs remain local.
- Existing zero-cost deterministic and optional authenticated local model lanes stay separate; all user-provided data stays local unless they explicitly approve an external read.
- Existing local memory and approvals stay encrypted for content, key protected by local OS, no full-disk encryption or credentials/OTP collection claims. A separate Android device test is required.

## Verification
Real generated files, API and workflow state, test cancellation/restart/idempotence, safe target validation, browser UI on actual local backend, accepted build and lint. Actual Windows launches and Android platform permission handoffs require physical devices; fixture/mocked calls are not successful integrations. Don't claim automatic email sending, web form submission, device-level autonomous screen control, full Muse/Dot feature parity or cross-device sync.
