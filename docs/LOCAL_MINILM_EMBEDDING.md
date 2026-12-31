# Optional verified local MiniLM semantic retrieval

The app can use the existing explicitly configured Ollama embedding provider.
When no Ollama embedding model is configured and the pinned local MiniLM assets
are installed, explicit **semantic** project retrieval uses an independent
Windows x64 local embedding worker. There is no cloud/HTTP inference outside
the machine, no fabricated vectors, and no silent lexical fallback.

The model is a 25,282,528-byte Q8_0 GGUF conversion of all-MiniLM-L6-v2
from [Mozilla's pinned release](https://huggingface.co/Mozilla/all-MiniLM-L6-v2-GGUF/tree/d5af1fc4fa1fd5d247bde5b55610174c9586e4cd)
(Apache-2.0; original sentence-transformers model, English). Its exact SHA-256
is `ff33740b2eebbd62607d00b92b5b2d72bcff62cdc742bcd506ca0e574bb8e1c3`.
The official existing llama.cpp CPU release
[llama b13815](https://github.com/ggml-org/llama.cpp/releases/tag/b13815)
archive must have SHA-256
`2c92dcb51639d40a952dacadcb2b14f92a65e2521663626fe9dc83024a391f71`
and size 27,823,951 bytes.

## Owner installation

Install only the two checksum-matched public assets in the exact sibling
directory `PersonalAgentOS-semantic-model` of the application's data root.
For a normal portable candidate with data rooted under LOCALAPPDATA this is
`%LOCALAPPDATA%\PersonalAgentOS-semantic-model`. This public-model cache is
outside the resettable app data / encrypted backup; existing user workspace
data, private credentials and any running chat-model server stay untouched.

- `all-MiniLM-L6-v2-Q8_0.gguf` from the exact pinned revision linked above.
- `llama-b13815-bin-win-cpu-x64.zip` copied from the existing checksum-pinned
  model installer cache, or downloaded directly from the official release.

Do not commit the model/archive to Git or package a user's private workspace.
The model is optional; if either asset is absent, malformed, has a changed
hash, or the machine lacks at least 1 GiB available RAM, semantic retrieval
reports unavailable. Existing lexical retrieval remains usable separately.

For every semantic request the system copies and hashes the two bounded
public assets into a temporary worker folder, validates the archive's exact
layout, launches a private loopback-only embedding process with a random
transient authentication secret, enforces a one-process Windows Job Object
with 256 MiB process memory, and uses a fixed English 384-dimensional model.
It validates alias, vector shape, indices, finite values, source model hash,
and proves the owned process exits before returning results. Exact source
associations and digest/chunk readback are rechecked by the existing project
retrieval engine. Only selected project's indexed chunks are sent over the
authenticated local loopback; no queries are placed in command line flags
or file logs, no vector cache or independent personal data copy is kept.

Run the actual optional Windows acceptance with
`PERSONAL_AGENT_NATIVE_MINILM_DIR` pointing to a directory containing the two
checksum-matched public files and `python -m unittest local_agent.tests.test_minilm_embedding -v`.
Without this explicit test fixture directory, the real model acceptance is
skipped while digest/output/platform safety tests run. Do not treat a skipped
native model test as success.
