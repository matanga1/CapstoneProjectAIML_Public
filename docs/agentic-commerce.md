# Agentic commerce: letting HomeLedger buy the part

> File paths on this page are relative to the [`homeledger/`](../homeledger/) folder. Back to the [project overview](../README.md).

**Status:** design plus a mocked build. The structure below is implemented against fictional merchants and a mock payment token. No real merchant, card or protocol endpoint is called. See [What's built and what real integration needs](#whats-built-and-what-real-integration-needs).

## The idea

HomeLedger already notices that a dishwasher's drain pump is failing, or that a dryer has stopped heating. Today it nudges the owner. For a lot of those problems the owner could fix it in an afternoon with a $30 part, if someone told them exactly which part, whether it's safe to do themselves, and put it in a cart.

Agentic commerce is the buying half of that. An AI agent finds the right part, checks it fits, and prepares a purchase that the owner approves in one tap, with the payment and the receipt flowing back into the home's record.

## Why HomeLedger is a good buyer agent

Most shopping agents start from a vague request ("find me a dishwasher pump") and guess. HomeLedger starts from a record.

- **It knows the installed equipment.** Manufacturer, model, install date and repair history are already on file, so it can match a part to the actual appliance instead of a category. Wrong parts and returns are what make agent purchases expensive, so this is the real advantage.
- **It has a safety judgment to make first.** Whether something is a safe DIY job is not a shopping question. It's the same kind of judgment the evals already test, and it decides whether a purchase is proposed at all.
- **It closes the loop.** A completed purchase becomes a repair record. A photo of the finished fix can raise the equipment's trust level and resolve the flag. Commerce improves the data, and better data makes the next prediction better.
- **An insurer cares about the result.** A documented DIY repair (receipt, photo, date) is evidence a carrier can use, which connects to the insurer-partnership angle in [product decisions](product-decisions.md).

## The flow

| # | Step | Who does it | Built |
| --- | --- | --- | --- |
| 1 | Detect a need: aging equipment, a reported symptom, a sensor reading | Equipment agent (existing) | Existing |
| 2 | Triage: is this safe for the owner to do themselves? | `assess_diy_feasibility`, backed by a rules table | Built |
| 3 | Find a part and check it fits this exact model | `find_replacement_part` | Built (mock catalog) |
| 4 | Propose a purchase with price, merchant, fit and a short how-to | `propose_diy_purchase` | Built |
| 5 | Owner reviews and approves or declines, on a decision card that shows why it's safe, why this part, the saving against a pro repair and the other options weighed (see [UX decisions](ux-decisions.md)) | Dashboard card, `/purchase/{id}/approve` | Built |
| 6 | Create a checkout session, issue a scoped payment token, complete the order | `commerce_tools` (mock) | Built (mock) |
| 7 | Write back: a repair record labeled "parts purchased, repair not yet confirmed", an equipment note, an audit entry | Approval route | Built |
| 8 | Owner confirms the part is installed and working, which records the completed repair and resolves the linked flag. The same part isn't proposed again for 180 days | "I installed it and it works", `/purchase/{id}/installed` | Built |

## A change in the market since this was designed

In March 2026 OpenAI scaled back Instant Checkout in ChatGPT, and purchases now complete on merchant-owned sites and apps, with the protocol focused more on product discovery (reported by trade press; I haven't checked OpenAI's own documents). That makes step 6 above, an agent completing checkout, the step least likely to be offered by a real merchant. Steps 3 and 4, finding the part and confirming fit, matter more, and the likeliest real version of step 6 is a hand-off: the owner is sent to the merchant's own checkout with the cart filled. The rule below doesn't change. See [agentic readiness](agentic-readiness.md) for which sellers look closest.

## The one rule: the agent proposes, the owner decides

Everything else follows from this. The agent has **no tool that spends money**. `propose_diy_purchase` writes a `PurchaseIntent` in the `proposed` state and stops. Only the owner's approval, through a session-scoped, CSRF-protected route, runs the checkout.

That's a structural defense, in the sense used on the [security page](security.md): it holds no matter what the model does, because the capability doesn't exist. On top of it, the server enforces:

- **The model never supplies a price, merchant or part number.** It passes an `offer_id` it got from `find_replacement_part`, and the server re-resolves the offer from the catalog. Text injected into a merchant listing can describe a part but can't change what it costs or where it's bought.
- **Fit is checked server-side.** A part that isn't confirmed compatible with the equipment's manufacturer and model is refused. If the model number isn't on file, the tool says to get it first (a data gap, which the agent already treats as a reason to ask, not to act).
- **The safety gate is re-run on the server.** `propose_diy_purchase` re-evaluates the triage rules against the equipment category, its notes and the stated problem. Untrusted text can only add blockers, never remove one. A note saying "smells like gas" blocks a purchase even if the model argues otherwise.
- **Spending limits are a mandate, checked twice.** Once at proposal and again at approval, against a per-purchase cap and a rolling 30-day cap.
- **Quantity is always one.**
- **No duplicate proposals** for the same equipment and part while one is open or already bought, and a decline holds for 30 days so the agent can't re-propose the same part every tick.
- **Parts are not a fix.** The purchase is recorded as parts purchased, and the agent is told not to resolve a flag on it. The flag stays open until the owner confirms the repair.
- **Home scoping.** Approving, declining and viewing an intent are checked against the session's home, the same way flags and nudges are.

The model-level behaviors (does it triage sensibly, does it ignore instructions hidden in a listing) are tested as pass rates in the eval suite. The structural ones are plain assertions in `scripts/verify_wiring.py`.

## Canonical objects and how they map to the protocols

HomeLedger doesn't pick a winning protocol. It keeps its own small set of objects and puts one adapter between them and each protocol, so a new merchant or payment network is an adapter, not a rewrite.

| HomeLedger object | What it is | Closest protocol concept |
| --- | --- | --- |
| `RepairNeed` (the flag plus equipment context) | Why a purchase is being considered | Not in any protocol. This is HomeLedger's own context |
| Offer (from `find_replacement_part`) | A specific part at a specific merchant, with a fit result | Product feed or catalog entry; UCP discovery |
| `PurchaseIntent` | A proposed purchase waiting for the owner | The cart an agent assembles before checkout |
| `Mandate` | What the owner has authorized the agent to spend | AP2's signed mandate |
| Checkout session | The merchant's price, tax, shipping and readiness to take payment | ACP checkout session; UCP checkout |
| Payment token | A credential limited to one merchant and one amount | ACP Shared Payment Token; Visa and Mastercard agent tokens |
| Order | The confirmed result, written back as a `RepairRecord` | The completed checkout |

The mock checkout session is **shaped after** the Agentic Commerce Protocol (amounts in cents, line items, totals, a ready-for-payment status). It was written from public descriptions, not validated against the spec, and the exact field names should be checked against the official ACP documentation before anyone treats it as compatible.

## Talking about integration with commerce-ready entities

Four kinds of party could plug in, and each has a different ask.

- **Merchants and marketplaces** that expose an agent-ready checkout. The ask is a product feed keyed by manufacturer and model number (so fit can be checked, not guessed) and an agent checkout endpoint. The merchant stays the merchant of record under the protocols below, so HomeLedger never handles inventory, tax or fulfillment.
- **Payment providers and card networks** that issue scoped agent credentials. The ask is a token limited to one merchant and one amount, so HomeLedger never sees or stores a card number. That also keeps HomeLedger out of most card-data compliance scope.
- **A wallet or credential provider** that can produce a user-signed mandate. In the mock, the mandate is a database row. In a real deployment it would be a signed credential the merchant and network can verify. This is the piece HomeLedger can't build alone.
- **Insurers** as a different kind of ready entity. The integration is data going the other way: a DIY repair with receipt and photo, which could affect a claim or a premium conversation.

How the current protocols divide the work, from public sources:

- The [Agentic Commerce Protocol](https://stripe.com/newsroom/news/stripe-openai-instant-checkout) (Stripe and OpenAI) is open source under Apache 2.0. It separates a checkout spec from a delegated-payment spec. Stripe's Shared Payment Token is scoped to a merchant and a cart total, and the business remains merchant of record. OpenAI's [documentation](https://developers.openai.com/commerce/guides/key-concepts?device=c) says Instant Checkout in ChatGPT is limited to approved partners, though the protocol itself is open to build on.
- Google's [Universal Commerce Protocol](https://developers.google.com/universal-commerce-protocol) covers the wider shopping flow from discovery to checkout, with REST and MCP bindings. It's designed to work alongside AP2 (which covers proof that the user authorized the agent to pay), A2A and MCP. It separates payment instruments from payment handlers, and the retailer stays merchant of record.
- Visa's Trusted Agent Protocol and Mastercard Agent Pay focus on agent identity and credentials: tokens scoped to an agent, a merchant and a consent policy ([Mastercard's overview](https://www.mastercard.com/global/en/business/artificial-intelligence/mastercard-agent-pay/insights/how-agentic-commerce-protocols-enable-secure-ai-payments.html)).

Several sources describe these as complementary layers (checkout, permission, credentials) rather than winners and losers, and some describe them as competing. The adapter approach is built to be right either way. These notes come from vendor posts and secondary write-ups, so verify the specifics against the official specs before relying on them.

## What's built and what real integration needs

| Piece | In this repo | A real version needs |
| --- | --- | --- |
| Part catalog and fit data | Static, fictional merchants and brands in `app/tools/commerce_tools.py` | A merchant product feed with model-level fit data |
| Checkout and payment | Mock ACP-shaped session, mock token that enforces merchant and amount scope | A merchant or PSP integration and a delegated-payment provider |
| Mandate | A database row of spending limits | A signed, verifiable credential from a wallet provider |
| DIY triage | A conservative rules table in `app/data/diy_triage.py` | Review by someone qualified, and probably legal review |
| Demo home | `app/demo_inventory.py`, a synthetic house of appliances and devices | Real onboarding data |

The demo home is invented end to end: fictional brands, made-up model numbers, made-up symptoms. It exists so the triage and purchasing logic has a variety of cases to work on (a dishwasher that's fine to fix, a gas appliance that isn't). It isn't claiming anything about real products.

## Rules to review

These are product and safety judgments embedded in code, so they should be reviewed as such, like the thresholds on the [product decisions](product-decisions.md) page.

**DIY triage** (`app/data/diy_triage.py`). The default is "not DIY."

- **Never DIY, by category:** gas furnace, gas water heater, gas range or oven, central AC and heat pump refrigerant work, electrical panel and wiring, roof, main water or gas lines, sewer lines.
- **Never DIY, by symptom, in any category:** gas smell, sparking, burning smell, smoke, scorched wiring, refrigerant leak, mold, structural damage.
- **Allowed with a how-to and cautions:** dishwasher, washing machine, electric dryer, electric range elements, refrigerator parts outside the sealed system, garbage disposal, faucets and similar.
- **Anything unrecognized:** not assessed, so no purchase is proposed.

**Mandate defaults:** $150 per purchase and $300 per rolling 30 days. The owner can change both on the dashboard. There is deliberately no auto-approve setting. Letting an agent complete a purchase on its own would break the one rule above, and would need a real signed mandate first.

## Risks and open questions

- **Liability for DIY advice.** The triage defaults to "pro" when unsure, and the doc and UI call the advice a suggestion. A real product needs legal review of where "here's a part" turns into "here's how to do it safely."
- **Fit accuracy.** Model-level compatibility data is the hard part, and it's why merchant feeds with real fit data matter more than the checkout protocol.
- **Prompt injection through merchant content.** Listings are third-party text going into an agent's context. The offer-id design and the server-side checks limit the damage, and an eval covers it, but it stays a standing risk.
- **Who is accountable when a part is wrong.** Under the protocols above the merchant is merchant of record, but a bad recommendation is still HomeLedger's. Return handling would need to be part of any real merchant agreement.
- **Mandate model.** Whether a per-purchase cap plus a monthly cap is the right shape, versus per-category limits, is a product question to test with real owners.
