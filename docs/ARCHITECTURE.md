# Local-first architecture

```
Windows launcher / optional Tauri shell -> responsive Next.js static UI
                      | localhost API + generated access token
                  FastAPI local engine
               typed deterministic task router
                     |              |
       encrypted SQLite task/memory   private note workspace
              durable reminder scheduler -> activity
                   
Android standalone native Compose app
    -> Android Keystore / Room / WorkManager
    -> local tasks and notes, permitted listener/Telecom modules
    -> manual approval / emergency stop
```

No mandatory external API, remote server, paid subscription, app account or billing credential. Android and desktop currently have separate local stores. Creating a task on desktop does not silently transfer it to the phone. When model inference is available, the model is an advice capability; it cannot bypass the deterministic task allowlist or approvals. A language model response is not an action completion.

## Security boundaries

- Desktop API binds only to 127.0.0.1 by default. Random token file belongs to a dedicated local directory and is never committed. Browser holds its token in volatile memory. No outbound or purchasing tools are enabled in the core.
- SQLite protects task, event and memory content using authenticated encrypted fields. Key is stored locally; metadata and deliberate exported note files are not encrypted. This is not full-disk encryption, secure erase, or a multiuser cloud security claim. Windows ACL inherits local user profile permissions.
- Android services are subject to system roles/permissions. Do not claim personal WhatsApp or SIM audio access, permission bypass, hidden recording, automatic dialing, or actual message delivery from a RemoteInput dispatch.
- All external content is untrusted; no arbitrary shell executor or browser injection, no credential retrieval, no real outbound sending. A broad browser/computer operator is not yet enabled.
- Explicitly controlled deletion, stop switch, bounded tasks, no paid network paths; CI check tests before releasing.

## Release lanes

Cloud build/tests: source, compiled Android APK, static web export, synthetic local API tests and browser workflow evidence. Physical Android/Windows device validation is separate; test real device behavior before relying on it. Neither a code registry nor a built APK establishes an integration works live.
