# Which retailers are ready for an agent to buy from, and how to measure it

HomeLedger's shopping flow needs a merchant to do three things for it: answer "which part, and does it fit this exact model?", quote a price and availability, and let the owner finish the purchase. This page is my read of which home-improvement and parts sellers are closer to that, and a way to measure it instead of arguing about it.

**How sure I am.** This is a desk review from late December 2026. I did not probe any retailer's site. The evidence is announcements, trade press and vendor pages, and several sources disagree on dates and details. Treat every rating below as a hypothesis the probe and the job test (further down) should confirm or overturn.

## The short answer

1. **For HomeLedger's job, the appliance-parts specialists matter more than the big boxes.** The hard part of a DIY repair purchase is fit: confirming this part works with this model number. PartSelect and RepairClinic both build their sites around model-number lookup, and neither shows any public developer or agent program in my search. Great data, unknown access.
2. **The big retailers are moving, but mostly toward their own assistants.** Home Depot and Lowe's both appear on OpenAI's list of retailers integrated with its Agentic Commerce Protocol, and both are building on Google's agent tools. Walmart ended its ChatGPT checkout pilot and put its own assistant inside ChatGPT and Gemini instead. The pattern is "come shop with our agent", not "let yours buy from us".
3. **Shopify-hosted merchants are the most ready in structure.** Shopify turns on agent channels for a store from its admin, and the protocol plumbing is standardized. They tend to be specialists with small catalogs, so fit data depends on each merchant.
4. **Amazon is the clearest "no" for third-party agents.** It is reported to block dozens of named AI agents and runs its own buying agent.
5. **The market moved under the checkout step.** In March 2026 OpenAI scaled back Instant Checkout, and purchases now complete on merchant-owned sites and apps. Of the pieces in HomeLedger's flow, an agent completing checkout is the one least likely to be available. Fit checking and hand-off are the ones to build for.

## What I found, retailer by retailer

| Seller | What the sources say | Fit for HomeLedger's job | Confidence |
| --- | --- | --- | --- |
| **Home Depot** | In January 2026 it announced an expanded Google Cloud deal for agentic tools, with shopping in Google's AI Mode and the Gemini app "in the coming months". OpenAI lists it among retailers integrated with its protocol. It has an agent for pros that builds materials lists. I found nothing on MCP. | Strong catalog depth for generic parts (fuses, filters, alarms). Whether model-number fit is exposed to an agent is unknown. | Medium: announcements, not tests |
| **Lowe's** | An early adopter of Google's Business Agent, with its Mylow assistant on Google's customer-experience stack. Also on OpenAI's list. Not among the launch partners I found for Google's protocol. | Same as Home Depot. | Medium |
| **Walmart** | Ended its ChatGPT Instant Checkout pilot and embedded its own assistant, Sparky, in ChatGPT and Gemini. Co-developed Google's protocol. A 2025 review found no bot blocking in its robots.txt. | Broad, but weak on repair-part depth in my view. The most mature agent strategy. | Medium |
| **Wayfair** | Co-developed Google's protocol and uses Gemini for catalog enrichment and shopping. On OpenAI's list. | Furniture and decor, not repair parts. Useful as a signal, not as a supplier. | Medium |
| **Shopify-hosted merchants** | Agentic Storefronts expose a store's catalog to ChatGPT, Copilot, Google AI Mode and Gemini from one admin screen. Where checkout happens differs by channel. | Most ready in structure. Fit data varies by merchant. | Medium: mostly Shopify's own pages |
| **PartSelect, RepairClinic** | Model-number search and compatible-part lists are their core product. PartSelect sells OEM parts only. No public API or agent program found. | Best fit data on the open web. Access needs a partner or affiliate conversation. | Low on readiness, high on data |
| **Amazon** | Reported to bar dozens of named AI agents in robots.txt and to run its own Buy for Me agent. In litigation with Perplexity over agent access. Sources disagree on the case's status. | Not integrable as a third-party agent. | Medium |
| **Ace, Menards, Floor & Decor** | I found nothing either way. | Unknown, which is different from not ready. | None |

## How to measure it

Two measures, because a site can look ready and still fail the job.

### 1. Readiness rubric (100 points, weights are mine)

| Dimension | Points | How it's measured |
| --- | --- | --- |
| **The door is open**: robots.txt doesn't shut out named AI agents | 20 | Automated by the probe |
| **The catalog is legible**: product pages carry structured data with price, currency, availability and an identifier (GTIN, MPN or SKU), and a sitemap exists | 20 | Automated by the probe (up to 20) |
| **Discovery files**: `llms.txt` and a manifest at `/.well-known/ucp` | 15 | Automated by the probe (the manifest is checked for presence and valid JSON, not validated against the spec) |
| **Fit data**: the site answers "does this part fit model X?" in a form a program can read | 20 | By hand |
| **Checkout path for an agent**: a merchant-owned checkout the owner can be handed to, a cart link, or an agent checkout through a protocol | 15 | By hand |
| **Trust and support**: agent identity (for example Web Bot Auth), order status and returns reachable without a person | 10 | By hand |

The probe covers 55 of the 100 points. There is no industry standard for this score. Several vendors publish checkers with different weights, so scores from different tools can't be compared, and mine is a starting point, not a benchmark.

Run it from your own machine (it makes at most five ordinary page requests per site, identifies itself, and reads only public files):

```
python3 homeledger/scripts/agentic_readiness_probe.py example.com --product-url https://example.com/p/123
```

It is tested against local stub sites in `verify_wiring.py`. I have not run it against any real retailer. Read each site's terms before you do.

### 2. The job test (what actually matters)

The full plan is in [the job test](agentic-job-test.md). In short: take ten real repairs, each with a symptom, a real appliance model and the part that fits it, verified against the manufacturer's own documents. (The demo home can't supply them, because its brands are invented.) For each retailer, a person records what the site makes available to a program, scored on:

| Metric | What it tells you |
| --- | --- |
| **Fit coverage**: share of the ten where the site gives a machine-readable yes or no on fit | Whether fit is available to an agent at all |
| **Fit accuracy**: share of those answers that match the manufacturer's own parts diagram | Whether the answer can be trusted. A confident wrong fit is worse than no answer |
| **Price parity**: share where the price in the structured data matches the price on the page | Whether an agent quotes what the owner will pay |
| **Stock freshness**: share of observations where the stock status in the structured data agrees with what the cart actually does, at the start and an hour later | Whether the owner is promised something the shelf can't deliver |
| **Hand-off success**: share where the owner can reach a filled cart or checkout in two steps or fewer | Whether the last step works without an agent buying anything |

I'd rank retailers on fit accuracy first. A site with open access and legible pages but wrong fit answers would be a bad partner for a product whose promise is "we checked that it fits".

## What this changes in HomeLedger

- **Design for hand-off, not agent checkout.** The mocked checkout in the repo is the right shape for a protocol that may or may not be offered. The real integration most likely to exist first is: HomeLedger finds the part and confirms fit, then sends the owner to the merchant's own checkout with the cart filled. The "agent proposes, owner decides" rule survives unchanged.
- **First real integration: a Shopify-hosted parts merchant**, because the protocol work is already done on their side. **Second: a conversation with a parts specialist** about model-number fit data, which is the one thing HomeLedger can't generate itself.
- **Big boxes for the generic items** (thermal fuses, water filters, smoke alarms), once their agent programs open up.

## What would change my mind

A parts specialist publishing a developer or agent program. A big box exposing fit data to agents. Fit-accuracy numbers from the job test that put a surprising retailer on top. Any of these would reorder this page.

## Sources

- [Digital Commerce 360: Home Depot and Walmart expand agentic AI with Google Cloud](https://www.digitalcommerce360.com/2026/01/12/home-depot-walmart-google-cloud-agentic-ai/)
- [Retail Dive: Walmart, Sparky and ChatGPT Instant Checkout](https://www.retaildive.com/news/walmart-sparky-chatgpt-instant-checkout/)
- [Digiday: Lowe's wants to do more with AI shopping in 2026](https://digiday.com/marketing/lowes-wants-to-do-more-with-ai-shopping-in-2026)
- [Google: new tools and protocol for retailers in the agentic shopping era](https://blog.google/products/ads-commerce/agentic-commerce-ai-tools-protocol-retailers-platforms)
- [Shopify: AI commerce at scale](https://www.shopify.com/news/ai-commerce-at-scale)
- [Digital Commerce 360: OpenAI shifts its checkout plans](https://www.digitalcommerce360.com/2026/03/06/openai-shifts-checkout-plans-agentic-commerce-strategy/)
- [Forrester: what it means that the leader in agentic commerce just pulled back](https://www.forrester.com/blogs/what-it-means-that-the-leader-in-agentic-commerce-just-pulled-back/)
- [Modern Retail: Amazon expands its fight to keep AI bots off its site](https://www.modernretail.co/technology/amazon-expands-its-fight-to-keep-ai-bots-off-its-e-commerce-site/) (also the 2025 review of Walmart's and eBay's robots.txt)
- [Retail Dive: Home Depot and Wayfair on agentic AI](https://www.retaildive.com/news/home-depot-wayfair-agentic-ai-customer-experience/809510/)
- [eMarketer: Amazon moves to shut out ChatGPT bots](https://www.emarketer.com/content/amazon-shuts-out-chatgpt-bots-agentic-shopping)
- [Digital Commerce 360: Wayfair and agentic AI commerce](https://www.digitalcommerce360.com/2026/05/05/wayfair-agentic-ai-commerce/)
- [PartSelect: model number FAQs](https://www.partselect.com/model-number-faq/) and [RepairClinic: shop for parts](https://www.repairclinic.com/Shop-For-Parts)
- Readiness-checker vendors, for the range of scoring approaches: [Cosmic.js](https://www.cosmicjs.com/agent-readiness), [Alhena](https://alhena.ai/agent-readiness), [Mastercard's developer playbook](https://developer.mastercard.com/merchant-cloud/documentation/tutorials-and-guides/agentic-commerce-guide/)
