# Credential vault and real GitHub metadata connector (v0.5)
## Public read: no account or API token needed
In the local dashboard Settings > Credential vault, choose Public repository metadata (no credential), enter the exact owner and repository, then preview and approve one GET. The selected repository must be public, with a valid matching response. A nonmatching, redirected or private response is denied. The verified test read shandilyaa349-cmd/personal-agent- and returned main as default branch.

## Optional private/credential-backed read
GitHub's [Get a repository](https://docs.github.com/en/rest/repos/repos#get-a-repository) supports public unauthenticated metadata and fine-grained tokens with repository Metadata: read access. Create a fine-grained token only for your chosen repository, no write access. Do not put it in a chat, screenshot, argument, environment variable, browser form, source, or log.

Windows, same local user and **same candidate-specific private data directory** as the running service. In an interactive terminal with the candidate's Python dependencies:
```powershell
python -m local_agent.vault_cli --data-dir "<candidate-private-data>" grant
```
Choose github, exact repository owner/name, scope github.read, then type APPROVE and paste the credential into the hidden prompt. This only stores local DPAPI ciphertext; it does not contact GitHub or verify account identity. The token is decrypted only in the local adapter after a fresh read approval. Refresh the local dashboard, select the local grant, fill the same exact owner/repo, preview and approve. The raw token never enters the browser or model.

List: `python -m local_agent.vault_cli --data-dir "<candidate-private-data>" list`. Revoke via dashboard or CLI `... revoke <grant_id>` with interactive REVOKE; separately revoke/delete the token at GitHub if no longer needed. Unsupported platforms fail closed for credential-backed operation; credential-free public read remains available. No write endpoints or general REST request tool.

## Verification limits
Windows DPAPI actual local tests passed. Exact credential scope binding, revocation, no redirects, unauthorized/no-store HTTP boundary, malformed requests, UI preview/approval and public-no-credential mode were tested. Real public GitHub read passed. Actual authenticated GitHub credentials were not provisioned, and no private account was accessed. Other connector providers are not implemented.
