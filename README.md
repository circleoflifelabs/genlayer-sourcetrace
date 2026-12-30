# SourceTrace v2 - GenLayer Intelligent Contract

An append-only claim-provenance registry. Anyone registers a factual claim
together with 1-5 source URLs; the contract then fetches every source,
judges it under GenLayer's equivalence principle, and scores it with a
fixed rubric applied deterministically in-contract. Every verification
attempt is preserved - history is never overwritten.

This v2 was written specifically to fix the weaknesses of a naive
single-result verifier: no input validation, results overwritten on each
call, and free-text LLM output trusted without a rubric.

## How it works

1. `register_claim(claim_text, category, source_urls_csv)` -> `ST-<n>`
   - claim must be 20-600 chars; category in
     `news|science|crypto|sports|other`
   - 1-5 unique, well-formed http(s) URLs (duplicates rejected)
   - stored immutably with author address, status `PENDING`
2. `verify_claim(claim_id)`
   - for each source: `gl.nondet.web.render(url, mode="text")`, then an LLM
     judge that must answer strict JSON: verdict
     (`SUPPORTED|PARTIAL|CONTRADICTED|NOT_FOUND`), `quote_present` (only
     counted with an exact quote of >=10 chars), `is_primary`,
     `date_present`
   - wrapped in `gl.eq_principle.prompt_comparative`: validators must agree
     on every verdict and flag; quote wording may differ
   - unreachable/invalid pages and unparseable LLM output degrade safely to
     `NOT_FOUND` instead of aborting the transaction
3. Deterministic rubric (validators never vote on the score itself):

   | Signal | Points |
   |---|---|
   | SUPPORTED / PARTIAL / CONTRADICTED / NOT_FOUND | 40 / 20 / 0 / 0 |
   | exact quote present | +25 |
   | primary source | +20 |
   | publication date present | +15 |

   Average across sources: `>=70 VERIFIED`, `>=40 PARTIAL`, else
   `UNVERIFIED`. Any `CONTRADICTED` source caps the score at 39, so a
   contradicted claim can never be VERIFIED. A VERIFIED claim is final and
   cannot be re-verified.
4. Views: `get_claim`, `get_attempt(claim_id, n)`, `get_attempt_count`,
   `get_claims_by_author`, `get_total_claims`.

## Example

```
register_claim(
  "GenLayer is a blockchain protocol for AI-native applications",
  "crypto",
  "https://www.genlayer.com")
# -> "ST-1"  (status PENDING)
verify_claim("ST-1")
# -> "VERIFIED score=85 attempt=1"   (illustrative)
get_attempt("ST-1", 1)   # full per-source verdicts, quotes, points
```

## Deploy (GenLayer Studio, Clarke testnet)

1. Open https://studio.genlayer.com and connect a testnet wallet.
2. Create a contract file and paste `source_trace.py` from this repo
   (it pins the `py-genlayer` dependency in the header comment).
3. Run/deploy with no constructor arguments, then call
   `register_claim` and `verify_claim` as above.

Status: source published 2026-12-30; on-chain deployment address to be
added here once deployed from Studio. No mainnet funds are involved.

## Why GenLayer

Source checking is inherently non-deterministic: pages change and judges
phrase quotes differently. The equivalence principle lets validators agree
on the *judgement* (verdict + flags) while the contract keeps scoring,
validation, contradiction handling and history fully deterministic - the
combination a normal EVM contract cannot express.
