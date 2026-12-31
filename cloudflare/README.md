# Private Cloudflare cache

The [Worker](cache.mjs) provides authenticated object storage and a small embedding endpoint. Use one deployment per trusted library. Everyone with the cache token can read and write the entire library.

1. Create a Workers KV namespace. Bind it as `CACHE` to a new Worker. Add a Workers AI binding called `AI` if you want semantic search.
2. Generate a separate long random cache token locally. Keep the token private. Deploy `cache.mjs` as an ES module and set the Worker secret `TOKEN_HASH` to the lowercase SHA-256 hex digest of the token, with no trailing newline in the input.
3. Put the Worker origin in `EXTRACT_CACHE_URL` and the original token in `EXTRACT_CACHE_TOKEN` in the local, ignored `.env` file. Leave `EXTRACT_API_KEY` set to a different random secret. Use plain `NAME=value` lines without quotes. Restart the API.
4. Requests to the Worker without authorization should return HTTP 401. Keep its credentials on the server. Do not put them in browser code or agent prompts.

To generate a token and display only the digest for the Worker, run this once from the repository root with an existing private `.env` file.

```sh
python - <<'PY'
from pathlib import Path
import hashlib, secrets
env = Path('.env')
if 'EXTRACT_CACHE_TOKEN=' in env.read_text():
    raise SystemExit('A token is already configured')
token = secrets.token_urlsafe(40)
with env.open('a') as f:
    f.write('\nEXTRACT_CACHE_TOKEN=' + token + '\n')
print(hashlib.sha256(token.encode()).hexdigest())
PY
```

## Populate and verify

After the [local batch](../README.md#build-a-library) completes, run the following from the repository root. Use the same target count as the capture batch.

```sh
python -m service.sync page --target 105
python -m service.sync design --target 105
python -m service.catalog --cloud
python -m service.audit --check-sync
```

Sync writes chunks of at most 12 MiB and publishes the digest manifest last. It checks each new upload by downloading the bytes again, then records the digest locally. A cold client restores the private index and downloads pages and design packs on demand. A stale record or digest mismatch is a cache miss. Expiry is seven days from capture for pages and their matching section packs. Re-run the batch and sync commands to renew the library.

With Cloudflare configured, successful query-free API captures and section packs can be uploaded in the background. Query URLs and source-only results stay local. The library indexes only the selected seed batch. `--cloud` sends short site and section descriptions, including titles and excerpts, to [BGE Small](https://developers.cloudflare.com/workers-ai/models/bge-small-en-v1.5/) through Workers AI. Semantic text search sends the query to the same model. Semantic search by example reuses stored vectors. Style ranking uses only stored visual features and runs locally. Ranking runs inside FastAPI. No separate vector database is required.

For local-only operation omit the cache configuration and use `python -m service.catalog` without `--cloud`. That builds a keyword index. Workers KV writes and Workers AI requests may incur usage on your account.
