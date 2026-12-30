# { "Depends": "py-genlayer:1jb45aa8ynh2a9c9xn3b7qqh8sm5q93hwfp7jqmwsfhh8jpz09h6" }
from genlayer import *
import json

# SourceTrace v2 - append-only claim-provenance registry.
# Register a claim (PENDING, immutable), then verify_claim() fetches each
# cited source inside the equivalence principle and scores it with a fixed
# rubric applied deterministically in-contract:
#   SUPPORTED=40 PARTIAL=20 CONTRADICTED/NOT_FOUND=0
#   +25 exact quote, +20 primary source, +15 date present
#   >=70 VERIFIED, >=40 PARTIAL, else UNVERIFIED.
# Any CONTRADICTED source caps the score at 39. Every attempt is kept.

VERDICTS = ("SUPPORTED", "PARTIAL", "CONTRADICTED", "NOT_FOUND")
BASE_POINTS = {"SUPPORTED": 40, "PARTIAL": 20, "CONTRADICTED": 0, "NOT_FOUND": 0}
MAX_SOURCES = 5

class SourceTrace(gl.Contract):
    owner: Address
    claim_count: u256
    claims: TreeMap[str, str]
    history: TreeMap[str, str]
    attempts: TreeMap[str, u256]
    by_author: TreeMap[str, str]

    def __init__(self):
        self.owner = gl.message.sender_address
        self.claim_count = u256(0)

    def _check_url(self, url: str) -> str:
        u = url.strip()
        if not (u.startswith("https://") or u.startswith("http://")):
            raise gl.vm.UserError("source must be an http(s) URL")
        host = u.split("://", 1)[1].split("/")[0]
        if "." not in host or " " in u or len(u) > 500:
            raise gl.vm.UserError("malformed source URL")
        return u

    def _load(self, claim_id: str) -> dict:
        raw = self.claims.get(claim_id)
        if raw is None:
            raise gl.vm.UserError("unknown claim_id")
        return json.loads(raw)

    @gl.public.write
    def register_claim(self, claim_text: str, category: str, source_urls_csv: str) -> str:
        text = claim_text.strip()
        if len(text) < 20 or len(text) > 600:
            raise gl.vm.UserError("claim_text must be 20-600 characters")
        cat = category.strip().lower()
        if cat not in ("news", "science", "crypto", "sports", "other"):
            raise gl.vm.UserError("category must be news|science|crypto|sports|other")
        urls = [self._check_url(u) for u in source_urls_csv.split(",") if u.strip()]
        if len(urls) < 1 or len(urls) > MAX_SOURCES:
            raise gl.vm.UserError("provide 1-5 source URLs, comma separated")
        if len(set(urls)) != len(urls):
            raise gl.vm.UserError("duplicate source URLs are not allowed")
        self.claim_count = u256(int(self.claim_count) + 1)
        claim_id = "ST-" + str(int(self.claim_count))
        author = str(gl.message.sender_address)
        record = {"claim_id": claim_id, "claim": text, "category": cat,
                  "sources": urls, "author": author, "status": "PENDING",
                  "score": 0, "verdicts": []}
        self.claims[claim_id] = json.dumps(record)
        self.attempts[claim_id] = u256(0)
        prev = self.by_author.get(author)
        self.by_author[author] = claim_id if prev is None else prev + "," + claim_id
        return claim_id

    @gl.public.write
    def verify_claim(self, claim_id: str) -> str:
        record = self._load(claim_id)
        if record["status"] == "VERIFIED":
            raise gl.vm.UserError("claim already VERIFIED; history is final")
        claim, sources = record["claim"], record["sources"]

        def evaluate() -> str:
            results = []
            for url in sources:
                try:
                    page = gl.nondet.web.render(url, mode="text")[:6000]
                except Exception:
                    results.append({"url": url, "verdict": "NOT_FOUND", "quote_present": False, "is_primary": False, "date_present": False, "quote": ""})
                    continue
                prompt = (
                    "You are a strict source-checking judge.\n"
                    "CLAIM: " + claim + "\nSOURCE URL: " + url + "\n"
                    "SOURCE TEXT (truncated):\n" + page + "\n\n"
                    "Decide ONLY from the source text above:\n"
                    "- verdict: SUPPORTED if the text directly states the claim, PARTIAL if it supports part of it or is ambiguous, CONTRADICTED if it states the opposite, NOT_FOUND if not addressed.\n"
                    "- quote_present: true only if you can copy a short exact quote bearing on the claim.\n"
                    "- is_primary: true if this page is the original publisher (official site, paper, filing), false for aggregators/reposts.\n"
                    "- date_present: true if the text shows a publication/update date.\n"
                    'Reply ONLY with JSON: {"verdict": "...", "quote_present": true, "is_primary": true, "date_present": true, "quote": "<exact quote max 200 chars or empty>"}'
                )
                raw = gl.nondet.exec_prompt(prompt)
                try:
                    data = json.loads(raw[raw.find("{"):raw.rfind("}") + 1])
                except Exception:
                    data = {}
                verdict = str(data.get("verdict", "NOT_FOUND")).upper()
                if verdict not in VERDICTS:
                    verdict = "NOT_FOUND"
                quote = str(data.get("quote", ""))[:200]
                results.append({"url": url, "verdict": verdict,
                                "quote_present": bool(data.get("quote_present")) and len(quote) >= 10,
                                "is_primary": bool(data.get("is_primary")),
                                "date_present": bool(data.get("date_present")),
                                "quote": quote})
            return json.dumps(results, sort_keys=True)

        judged = gl.eq_principle.prompt_comparative(
            evaluate,
            "Equivalent if every source has the same verdict and the same quote_present/is_primary/date_present flags. Quote wording may differ.")
        verdicts = json.loads(judged)
        per_source, contradicted = [], False
        for v in verdicts:
            pts = BASE_POINTS[v["verdict"]]
            if v["quote_present"]:
                pts += 25
            if v["is_primary"]:
                pts += 20
            if v["date_present"]:
                pts += 15
            if v["verdict"] == "CONTRADICTED":
                contradicted = True
            entry = dict(v)
            entry["points"] = pts
            per_source.append(entry)
        score = sum(p["points"] for p in per_source) // max(len(per_source), 1)
        if contradicted:
            score = min(score, 39)
        status = "VERIFIED" if score >= 70 else "PARTIAL" if score >= 40 else "UNVERIFIED"
        n = int(self.attempts.get(claim_id, u256(0))) + 1
        self.attempts[claim_id] = u256(n)
        self.history[claim_id + "#" + str(n)] = json.dumps(
            {"attempt": n, "status": status, "score": score, "contradicted": contradicted,
             "per_source": per_source, "verifier": str(gl.message.sender_address)})
        record["status"] = status
        record["score"] = score
        record["verdicts"] = per_source
        self.claims[claim_id] = json.dumps(record)
        return status + " score=" + str(score) + " attempt=" + str(n)

    @gl.public.view
    def get_claim(self, claim_id: str) -> str:
        return self.claims.get(claim_id, "{}")

    @gl.public.view
    def get_attempt(self, claim_id: str, attempt: u256) -> str:
        return self.history.get(claim_id + "#" + str(int(attempt)), "{}")

    @gl.public.view
    def get_attempt_count(self, claim_id: str) -> u256:
        return self.attempts.get(claim_id, u256(0))

    @gl.public.view
    def get_claims_by_author(self, author: str) -> str:
        return self.by_author.get(author, "")

    @gl.public.view
    def get_total_claims(self) -> u256:
        return self.claim_count
