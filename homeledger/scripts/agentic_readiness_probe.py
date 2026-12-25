"""
Probes a retailer's public website for the signals an AI shopping agent can
read without a partnership, and scores them out of 55. The other 45 points in
the rubric (docs/agentic-readiness.md) need a person: whether the site exposes
model-number fit data, what checkout path it offers an agent, and how it
treats agent identity.

Usage:
    python3 scripts/agentic_readiness_probe.py example.com
    python3 scripts/agentic_readiness_probe.py example.com --product-url https://example.com/p/123
    python3 scripts/agentic_readiness_probe.py example.com --json

What it does, and only this: up to five ordinary GET requests per site
(robots.txt, llms.txt, /.well-known/ucp, the sitemap, and the one product page
you give it). It identifies itself in the User-Agent, does not log in, does not
follow redirects off the site's own host, and does not retry.
Run it only against sites whose terms you've read and are comfortable with.

What it does not do: validate a UCP manifest against the spec (it checks that
one is served and parses as JSON), test checkout, or prove an agent can buy
anything. A high score means the front door is open and the catalog is
legible, nothing more.

Standard library only.
"""

import argparse
import json
import sys
import urllib.error
import urllib.parse
import urllib.request
from urllib.robotparser import RobotFileParser

USER_AGENT = "AgenticReadinessProbe/1.0 (research script; one-off check of public agent-facing signals)"
TIMEOUT_SECONDS = 15

# Crawler and agent user-agent tokens that retailers most often name in robots.txt.
AGENT_TOKENS = [
    "GPTBot",
    "OAI-SearchBot",
    "ChatGPT-User",
    "ClaudeBot",
    "Claude-User",
    "PerplexityBot",
    "Google-Extended",
]

POINTS = {
    "agents_allowed": 20,
    "llms_txt": 5,
    "ucp_manifest": 10,
    "sitemap": 5,
    "product_type": 4,
    "product_price": 5,
    "product_availability": 3,
    "product_identifier": 3,
}
MAX_POINTS = sum(POINTS.values())  # 55


class _SameHostRedirects(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        if urllib.parse.urlparse(newurl).netloc != urllib.parse.urlparse(req.full_url).netloc:
            return None
        return super().redirect_request(req, fp, code, msg, headers, newurl)


_OPENER = urllib.request.build_opener(_SameHostRedirects)


def fetch(url: str) -> tuple[int | None, str]:
    """Returns (status, body). status is None when the request itself failed."""
    request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT, "Accept": "*/*"})
    try:
        with _OPENER.open(request, timeout=TIMEOUT_SECONDS) as response:
            return response.status, response.read(2_000_000).decode("utf-8", errors="replace")
    except urllib.error.HTTPError as exc:
        return exc.code, ""
    except (urllib.error.URLError, TimeoutError, OSError):
        return None, ""


def check_robots(base: str, robots_body: str | None, sample_path: str) -> dict:
    if robots_body is None:
        # No robots.txt means nothing is disallowed.
        return {"allowed": list(AGENT_TOKENS), "blocked": [], "note": "no robots.txt served"}
    parser = RobotFileParser()
    parser.parse(robots_body.splitlines())
    allowed, blocked = [], []
    for token in AGENT_TOKENS:
        ok = parser.can_fetch(token, base + "/") and parser.can_fetch(token, base + sample_path)
        (allowed if ok else blocked).append(token)
    return {"allowed": allowed, "blocked": blocked, "note": ""}


def _walk_json_ld(node):
    if isinstance(node, list):
        for item in node:
            yield from _walk_json_ld(item)
    elif isinstance(node, dict):
        yield node
        for value in node.values():
            if isinstance(value, (dict, list)):
                yield from _walk_json_ld(value)


def extract_json_ld(html: str) -> list[dict]:
    blocks, marker = [], 'application/ld+json'
    lowered = html.lower()
    position = 0
    while True:
        start = lowered.find(marker, position)
        if start == -1:
            break
        open_end = lowered.find(">", start)
        close = lowered.find("</script>", open_end)
        if open_end == -1 or close == -1:
            break
        raw = html[open_end + 1 : close].strip()
        position = close
        try:
            blocks.append(json.loads(raw))
        except json.JSONDecodeError:
            continue
    return blocks


def check_product_page(html: str) -> dict:
    result = {"type": False, "price": False, "availability": False, "identifier": False}
    for block in extract_json_ld(html):
        for node in _walk_json_ld(block):
            node_type = node.get("@type")
            types = node_type if isinstance(node_type, list) else [node_type]
            if "Product" in types:
                result["type"] = True
                if any(node.get(key) for key in ("gtin", "gtin12", "gtin13", "gtin14", "mpn", "sku")):
                    result["identifier"] = True
            if "Offer" in types or "AggregateOffer" in types:
                if (node.get("price") or node.get("lowPrice")) and node.get("priceCurrency"):
                    result["price"] = True
                if node.get("availability"):
                    result["availability"] = True
    return result


def probe(domain: str, product_url: str | None) -> dict:
    base = "https://" + domain.strip().removeprefix("https://").removeprefix("http://").rstrip("/")
    return _probe_base(base, product_url)


def _probe_base(base: str, product_url: str | None) -> dict:
    findings, score = {}, 0

    status, robots_body = fetch(base + "/robots.txt")
    robots_text = robots_body if status == 200 else None
    sample_path = urllib.parse.urlparse(product_url).path if product_url else "/"
    robots = check_robots(base, robots_text, sample_path or "/")
    findings["robots"] = {"status": status, **robots}
    agents_points = round(POINTS["agents_allowed"] * len(robots["allowed"]) / len(AGENT_TOKENS))
    score += agents_points
    findings["robots"]["points"] = agents_points

    status, body = fetch(base + "/llms.txt")
    found = status == 200 and bool(body.strip()) and "<html" not in body[:200].lower()
    findings["llms_txt"] = {"status": status, "found": found, "points": POINTS["llms_txt"] if found else 0}
    score += findings["llms_txt"]["points"]

    status, body = fetch(base + "/.well-known/ucp")
    parsed = False
    if status == 200:
        try:
            parsed = isinstance(json.loads(body), dict)
        except json.JSONDecodeError:
            parsed = False
    findings["ucp_manifest"] = {
        "status": status,
        "found": parsed,
        "note": "served and parses as JSON; not validated against the spec",
        "points": POINTS["ucp_manifest"] if parsed else 0,
    }
    score += findings["ucp_manifest"]["points"]

    sitemap_url = base + "/sitemap.xml"
    for line in (robots_text or "").splitlines():
        if line.lower().startswith("sitemap:"):
            sitemap_url = line.split(":", 1)[1].strip()
            break
    if urllib.parse.urlparse(sitemap_url).netloc == urllib.parse.urlparse(base).netloc:
        status, body = fetch(sitemap_url)
    else:
        status, body = None, ""
    has_sitemap = status == 200 and ("<urlset" in body or "<sitemapindex" in body)
    findings["sitemap"] = {"status": status, "found": bool(has_sitemap), "points": POINTS["sitemap"] if has_sitemap else 0}
    score += findings["sitemap"]["points"]

    if product_url:
        if urllib.parse.urlparse(product_url).netloc != urllib.parse.urlparse(base).netloc:
            findings["product_page"] = {"error": "the product URL must be on the same host as the domain"}
        else:
            status, html = fetch(product_url)
            page = check_product_page(html) if status == 200 else {}
            points = 0
            for key, label in (("type", "product_type"), ("price", "product_price"), ("availability", "product_availability"), ("identifier", "product_identifier")):
                if page.get(key):
                    points += POINTS[label]
            findings["product_page"] = {"status": status, **page, "points": points}
            score += points
    else:
        findings["product_page"] = {"skipped": "pass --product-url to score product data (up to 15 points)"}

    return {"domain": base, "automated_score": score, "automated_max": MAX_POINTS, "findings": findings}


def render(report: dict) -> str:
    f = report["findings"]
    lines = [f"{report['domain']}: {report['automated_score']} / {report['automated_max']} automated points", ""]
    robots = f["robots"]
    lines.append(f"Agent access (robots.txt, {robots['points']}/{POINTS['agents_allowed']}): allowed {len(robots['allowed'])} of {len(AGENT_TOKENS)}")
    if robots["blocked"]:
        lines.append("    blocked: " + ", ".join(robots["blocked"]))
    if robots["note"]:
        lines.append("    " + robots["note"])
    lines.append(f"llms.txt ({f['llms_txt']['points']}/{POINTS['llms_txt']}): {'found' if f['llms_txt']['found'] else 'not found'}")
    lines.append(f"/.well-known/ucp ({f['ucp_manifest']['points']}/{POINTS['ucp_manifest']}): {'found' if f['ucp_manifest']['found'] else 'not found'}")
    lines.append(f"sitemap ({f['sitemap']['points']}/{POINTS['sitemap']}): {'found' if f['sitemap']['found'] else 'not found'}")
    page = f["product_page"]
    if "skipped" in page or "error" in page:
        lines.append("product page: " + (page.get("skipped") or page["error"]))
    else:
        lines.append(
            f"product page ({page['points']}/15): "
            + ", ".join(f"{name} {'yes' if page.get(name) else 'no'}" for name in ("type", "price", "availability", "identifier"))
        )
    lines += ["", "Not measured here (45 points, needs a person): model-number fit data, the checkout path offered to an agent, agent identity and order support."]
    return "\n".join(lines)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("domain", help="e.g. example.com")
    parser.add_argument("--product-url", help="one product page on the same host, to score its structured data")
    parser.add_argument("--json", action="store_true", help="print the raw findings as JSON")
    args = parser.parse_args()
    report = probe(args.domain, args.product_url)
    print(json.dumps(report, indent=2) if args.json else render(report))
    return 0


if __name__ == "__main__":
    sys.exit(main())
