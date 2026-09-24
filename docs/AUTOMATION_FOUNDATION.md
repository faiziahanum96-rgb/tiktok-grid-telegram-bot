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
| GET | `/jobs/{job_id}` | Job metadata and status; no local filesystem paths. |
| PUT | `/jobs/{job_id}/candidates/{candidate_id}` | Insert or replace an unreviewed candidate. The URL and body IDs must match. |
| GET | `/jobs/{job_id}/candidates` | Candidates sorted by relevance, confidence, then ID. |
| PUT | `/jobs/{job_id}/candidates/{candidate_id}/review` | Record an approved or rejected human decision. |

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
work.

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
Existing `jobs` and `affiliate_content` rows remain in place. Candidates are
removed with expired jobs by the existing cleanup loop; the configured default
job TTL is 30 minutes. Longer analysis or manual queues will require an
explicit retention policy before production orchestration uses them.

The legacy Telegram draft approval now checks the owner and only allows a
`draft` row to transition once. No Telegram menu or media processing changes
are part of this foundation.
