# Automation Foundation v1

The Python service owns candidate validation, eligibility, persistence and review
transitions. An external orchestrator may call the internal API but must not
calculate or override match status. No product catalog integration or publishing
is included in v1.

## Configuration and trust boundary

Set a strong, unique `AUTOMATION_API_SECRET` in the service environment. If it is
unset, all internal endpoints return HTTP 401. Send it in
`X-Automation-Secret`. Send the owner of the job in `X-Actor-User-Id`. The
internal caller is trusted to assert this identity; the API checks it against
the persisted job owner. Do not expose this API or the secret to browsers or
untrusted clients. A future web app needs its own end-user authentication before
it can delegate a review decision to this internal boundary.

## Endpoints

All routes use `/internal/v1` and require both headers above.

| Method | Route | Result |
| --- | --- | --- |
| GET | `/jobs/{job_id}` | Job metadata, status and `media_available`; no local filesystem paths. |
| PUT | `/jobs/{job_id}/candidates/{candidate_id}` | Insert or replace an unreviewed candidate. The URL and body IDs must match. |
| GET | `/jobs/{job_id}/candidates` | Candidates sorted by relevance, confidence, then ID. |
| PUT | `/jobs/{job_id}/candidates/{candidate_id}/review` | Record an approved or rejected human decision. |
| GET | `/jobs/{job_id}/analysis` | Read structured content analysis and status. |
| PUT | `/jobs/{job_id}/analysis` | Submit or retry a validated analysis state. |

Unknown or foreign jobs return 404. Candidate submission requires a `trimmed`
or `grid_ready` job; otherwise it returns 409. A reviewed candidate cannot be
changed. Identical candidate PUT retries return the stored representation.
Different content for an unreviewed candidate ID replaces that candidate.

Candidate request example:

```json
{
  "candidate_id": "sku-123",
  "platform": "shopee",
  "source": "manual-import",
  "external_product_id": "123",
  "product_name": "Sepatu lari",
  "product_url": "https://example.com/product/123",
  "content_keywords": ["sepatu", "lari", "olahraga"],
  "product_keywords": ["olahraga"],
  "commission_pct": 4.5
}
```

`platform` is an extensible lowercase identifier (`tiktok`, `shopee`, etc.);
`source` identifies where the candidate came from. The caller supplies
candidate facts and content keywords. Python tokenizes them, compares them
with product name/keywords, and calculates relevance, confidence and match
reasons. The v1 lexical baseline is intentionally conservative: relevance is
matched content terms divided by content terms; confidence starts at 0.30,
adds 0.15 per matched term, and is capped at 0.85. Missing matches yield zero
confidence. Neither score nor match status is accepted from the caller.
Semantic analysis and independent verification of upstream keywords are future
work. If completed structured analysis exists, matching uses its `category`,
`keywords`, `objects`, `attributes`, and `contexts` in Python. Explicit
`content_keywords` remain supported for older clients. Without completed
analysis, omitting them returns 409 `analysis_not_ready`. Matching confidence
is capped by the confidence of the structured analysis.

## Content analysis v1

Example `PUT /jobs/{job_id}/analysis` payload:

```json
{
  "analysis_status": "completed",
  "provider": "manual",
  "provider_model": null,
  "category": "fashion_pria",
  "subcategories": ["tshirt"],
  "objects": ["kaos"],
  "attributes": ["hitam", "oversized", "casual"],
  "contexts": ["streetwear"],
  "keywords": ["kaos pria", "kaos oversized", "kaos hitam"],
  "summary": "Pria mengenakan kaos hitam oversized bergaya casual streetwear.",
  "confidence": 0.91
}
```

`pending` needs `analysis_status` and `provider`; `failed` also needs
`failure_reason`. Neither accepts content fields. `completed` requires
category, summary, confidence (0–1), and keywords or objects. GET returns
`job_id`, status, provider, provider_model, content fields, confidence,
failure_reason, created_at and updated_at. Unknown analysis returns 404
`analysis_not_found` while media exists. Without media and without analysis,
GET/PUT return 409 `media_unavailable`. An in-flight pending analysis can
still be marked failed after media disappears.

Allowed transitions: `pending → completed/failed`, `failed → pending` for
retry. The first submission can be pending, completed or failed while media
exists. A completed result cannot be overwritten. An identical PUT returns
the stored row and timestamps, including after media expires.

`ContentAnalysisProvider` in `app/affiliate/content_analysis.py` defines
`analyze(job_id, media_path) -> ContentAnalysisInput` for future adapters.
`ManualContentAnalysisProvider` makes no network calls. Future AI adapters
can produce a validated result for the same API and storage contract. No AI
provider call, model installation or provider key is included in v1.

Python assigns `eligible` only when relevance is at least 0.70 **and** confidence
is at least 0.75. Otherwise it assigns `needs_review`, irrespective of
commission. Neither status chooses a product or publishes content. Every
candidate starts with `review_state=pending`.

Review request example:

```json
{
  "decision": "approved",
  "idempotency_key": "human-review-123",
  "reason": "Relevan dengan video"
}
```

Only `pending -> approved` or `pending -> rejected` is accepted. Approval sets
`match_status=matched`; rejection sets `match_status=rejected`. Repeating the
same key, decision and reason returns the existing result. Another decision or
key after review returns 409. `pending` as a submitted decision returns 409.
The caller must collect actual human input before invoking review: possession
of the internal secret alone does not prove a human acted.

## Storage and lifecycle

`product_candidates` is an additive SQLite table keyed by `(job_id,
candidate_id)`. It stores owner, source/platform, product metadata, numeric
scores, reasons as JSON, derived status, review state, retry key, and timestamps.
Existing `jobs` and `affiliate_content` rows remain in place. New
`content_analysis` stores one row per job, with owner, provider, status,
structured fields (lists as JSON), retry comparison input and timestamps.

Media files and job metadata have independent retention settings:

| Environment variable | Default | Effect |
| --- | --- | --- |
| `MEDIA_TTL_MINUTES` | 30 (if unset, uses legacy `JOB_TTL_MINUTES`, default 30) | Remove tracked rendered files and temporary download directories after the job's last update. |
| `METADATA_RETENTION_DAYS` | 90 | Remove old jobs, candidates and analysis only after media is gone and no related metadata has recent activity. |

Media cleanup clears `jobs.result_path` and `jobs.work_dir` without deleting
the job, candidate, matching result or review. An absent file is also treated
as unavailable before cleanup runs. `GET /jobs/{job_id}` returns
`media_available=false` and the legacy `result_available=false` when the file
is gone. The job status still describes processing history (`grid_ready` can
coexist with unavailable media). API clients should check media availability
before attempting a download or another operation requiring the file.

Metadata retention is a separate policy. It deletes a job, its candidates and analysis
after 90 days of inactivity only once its media paths have been cleared; recent
candidate, analysis or affiliate draft activity postpones deletion. Affiliate draft rows
are not deleted by this policy. Set a longer retention period before using
long-lived manual queues. The cleanup loop runs once per minute.

The legacy Telegram draft approval now checks the owner and only allows a
`draft` row to transition once. No Telegram menu or media processing changes
are part of this foundation.
