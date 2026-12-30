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

class SourceTrace(gl.Contract):
    owner: Address
    claim_count: u256
    claims: TreeMap[str, str]
    history: TreeMap[str, str]
    attempts: TreeMap[str, str]
    by_author: TreeMap[str, str]

    def __init__(self):
        self.owner = gl.message.sender_address
        self.claim_count = u256(0)

    def _check_url(self, url):
        u = url.strip()
        if not (u.startswith("https://") or u.startswith("http://")):
            raise gl.vm.UserError("source must be an http(s) URL")
        host = u.split("://", 1)[1].split("/")[0]
        if "." not in host or " " in u or len(u) > 500:
            raise gl.vm.UserError("malformed source URL")
        return u

    def _load(self, claim_id):
        if claim_id not in self.claims:
            raise gl.vm.UserError("unknown claim_id")
        return json.loads(self.claims[claim_id])

    @gl.public.write
    def register_claim(self, claim_text: str, category: str, source_urls_csv: str) -> str:
        text = claim_text.strip()
        if len(text) < 20 or len(text) > 600:
            raise gl.vm.UserError("claim_text must be 20-600 characters")
        cat = category.strip().lower()
        if cat not in ("news", "science", "crypto", "sports", "other"):
            raise gl.vm.UserError("category must be news|science|crypto|sports|other")
        urls = []
        for part in source_urls_csv.split(","):
            if part.strip():
                checked = self._check_url(part)
                if checked in urls:
                    raise gl.vm.UserError("duplicate source URLs are not allowed")
                urls.append(checked)
        if len(urls) < 1 or len(urls) > 5:
            raise gl.vm.UserError("provide 1-5 source URLs, comma separated")
        self.claim_count = u256(int(self.claim_count) + 1)
        claim_id = "ST-" + str(int(self.claim_count))
        author = str(gl.message.sender_address)
        record = {"claim_id": claim_id, "claim": text, "category": cat,
                  "sources": urls, "author": author, "status": "PENDING",
                  "score": 0, "verdicts": []}
        self.claims[claim_id] = json.dumps(record)
        self.attempts[claim_id] = "0"
        if author in self.by_author:
            self.by_author[author] = self.by_author[author] + "," + claim_id
        else:
            self.by_author[author] = claim_id
        return claim_id

    @gl.public.write
    def verify_claim(self, claim_id: str) -> str:
        record = self._load(claim_id)
        if record["status"] == "VERIFIED":
            raise gl.vm.UserError("claim already VERIFIED; history is final")
        claim = record["claim"]
        sources = record["sources"]

        def evaluate():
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
                if verdict not in ("SUPPORTED", "PARTIAL", "CONTRADICTED", "NOT_FOUND"):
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
        per_source = []
        contradicted = False
        total = 0
        for v in verdicts:
            if v["verdict"] == "SUPPORTED":
                pts = 40
            elif v["verdict"] == "PARTIAL":
                pts = 20
            else:
                pts = 0
            if v["quote_present"]:
                pts += 25
            if v["is_primary"]:
                pts += 20
            if v["date_present"]:
                pts += 15
            if v["verdict"] == "CONTRADICTED":
                contradicted = True
            total += pts
            per_source.append({"url": v["url"], "verdict": v["verdict"],
                               "quote_present": v["quote_present"],
                               "is_primary": v["is_primary"],
                               "date_present": v["date_present"],
                               "quote": v["quote"], "points": pts})
        score = total // max(len(per_source), 1)
        if contradicted and score > 39:
            score = 39
        if score >= 70:
            status = "VERIFIED"
        elif score >= 40:
            status = "PARTIAL"
        else:
            status = "UNVERIFIED"
        n = int(self.attempts[claim_id]) + 1
        self.attempts[claim_id] = str(n)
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
        if claim_id in self.claims:
            return self.claims[claim_id]
        return "{}"

    @gl.public.view
    def get_attempt(self, claim_id: str, attempt: u256) -> str:
        key = claim_id + "#" + str(int(attempt))
        if key in self.history:
            return self.history[key]
        return "{}"

    @gl.public.view
    def get_attempt_count(self, claim_id: str) -> u256:
        if claim_id in self.attempts:
            return u256(int(self.attempts[claim_id]))
        return u256(0)

    @gl.public.view
    def get_claims_by_author(self, author: str) -> str:
        if author in self.by_author:
            return self.by_author[author]
        return ""

    @gl.public.view
    def get_total_claims(self) -> u256:
        return self.claim_count
