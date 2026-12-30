# v1.0 first hosted CI run 52812000498

Exact pushed source 671335f0d0c772b6947c672e04bf41a12c2a40c1: core, browser-lab, web, Android build and actual Android emulator all passed. Windows-unit reported two errors before generated-tool test setup. Hosted Windows temp path used a noncanonical alias and maintenance intentionally refused it. Corrected only test paths to resolve existing disposable temporary directory before adding child. Keep production canonical path checks unchanged. Local real Windows generated tools test previously passed, new exact rerun required. No claim first run 6/6.
