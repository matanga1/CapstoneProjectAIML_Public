# How the product has changed since July

The earliest commit in this repository's history is from 12 July 2026. This page shows where the product started and where it is now, using screenshots from the code at each point rather than a description.

## The same screen, July and December

**12 July: an engineer's console.** The first screen was a set of edit forms and a raw activity feed. Everything was visible and nothing was prioritized.

![The dashboard as of 12 July: contact form, equipment edit forms and an empty activity feed](img/dashboard-july.png)

**25 December: decisions first.** The same home concept, now with a sample home loaded. What needs the owner is at the top, with the reasoning laid out.

![The dashboard today: a repair decision card at the top, the homeowner view and the behind-the-scenes view below](img/dashboard.png)

On a phone:

![The dashboard on a phone, with the header stacked and the stats in two columns](img/dashboard-mobile.png)

## What changed, in order

| When | What changed for the person using it | What changed underneath |
| --- | --- | --- |
| **July** | The dashboard split into a **Homeowner View** and a **Behind the Scenes** view (20 July), with Mark Addressed and Snooze controls and photo evidence (21 July). | The eval suite grew to 32 scenarios, the orchestrator's ownership gap was closed, and the Coverage agent gained a gap-finding and savings mode. |
| **September** | Photos of spec plates and repairs are read by a real vision call. | Eval assertions are mutation-tested, with run history and cost-per-signal tracking. A full sweep of 43 scenarios passed 42. |
| **October** | Homeowners can report renovations. Repair and rebuild costs are grounded in reference data. | Production hardening: indexes, an injection fix, CSRF protection, rate limiting, log retention, object storage, and a tick that doesn't block the page. |
| **November** | Flag rules were reviewed as product decisions, and the day now advances on a schedule instead of by hand. | |
| **December** | A one-screen front page, a product decisions page and a workflow that syncs a public showcase copy. **Agentic shopping**: a repair becomes a decision card, an order, and a confirmed fix. Onboarding explains itself and offers a sample home. | A mocked marketplace and checkout shaped like the real agent-commerce protocols, with spending limits checked twice. The suite is now 53 scenarios. |

## What stayed the same

The trust model. From the first week the record has separated what a professional confirmed from what the owner said, and every later feature, including the shopping flow, respects it. A part purchase doesn't mark anything repaired until the owner confirms the install.

## Where the thinking is written down

- [UX decisions](ux-decisions.md): the choices in onboarding, the dashboard and shopping, and what I turned down
- [Product decisions](product-decisions.md): who it serves, what's mocked, what comes next
- [Agentic commerce](agentic-commerce.md): the structure behind the shopping flow
- [Standards alignment](standards-alignment.md): how it sits against emerging AI standards
