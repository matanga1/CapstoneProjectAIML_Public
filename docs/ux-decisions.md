# UX decisions: onboarding, the dashboard and the shopping flow

This page records the choices I made in the screens a homeowner touches, and the alternatives I turned down. Most of the product's value is in the agents, but a person only trusts an agent through the screen it talks to them on, so these choices are product choices, not decoration.

None of this has been tested with real users. It is judgment, written down so it can be argued with. The last section says how I'd test it.

![The repair decision card for a drain pump, with the reasons laid out and the price on the button](img/decision-card.png)

## The shopping flow

The agent has already decided what to recommend by the time the owner sees it. The screen's job is to let a person check that decision quickly and say yes or no.

| Decision | Why | What I turned down |
| --- | --- | --- |
| **One recommendation, not a catalog.** Other options sit behind "Other options I weighed". | The owner didn't come to shop. They came because something broke. A grid of parts hands the work back to them. | A product grid, a comparison table, "sponsored" ranking. |
| **Safety comes first.** The first block on the card is why this is safe to do yourself, followed by the safety step. | Trust has to be settled before price matters. It also shows the agent said no to the risky jobs and yes to this one for a reason. | Leading with the saving. |
| **The price is on the button.** "Order for $38.00 from HomeParts Hub". | The number and the merchant are the last thing read before the click, and the button says what it does. | A generic "Approve". |
| **The server computes every fact.** Fit, alternatives, savings and delivery come from the catalog and the equipment record. The model contributes only the plain-language explanation. | A card that can only say what the data says can't be talked into overclaiming, by the model or by a merchant's listing text. | Letting the model write the comparison. |
| **Savings are a range, labeled as an estimate, and shown only when positive.** | A single "You save $X" number implies a quote I don't have. A range is honest about what's known. | A precise savings figure, or one shown when DIY costs more. |
| **"Not now" says what it does.** The page states that a no holds for 30 days. | A refusal should be cheap and the consequence should be visible, not discovered later. | A bare "Decline" with a hidden cooldown. |
| **An order is not a fix.** After ordering, the owner gets "I installed it and it works", and that step closes the issue. | Parts that arrive aren't parts that are installed. Closing on purchase would put a wrong "repaired" mark on the home's record. | Auto-closing the issue when the order goes through. |
| **No pressure and no extras.** No countdown timers, no bundles, no upsell, quantity is always one, and there is no auto-approve setting. | An agent spending someone's money is only acceptable if it can't be rushed or nudged into more. | Anything a checkout page does to lift conversion. |

## The dashboard

| Decision | Why |
| --- | --- |
| **Decisions first.** "Needs Attention" is at the top, and the repair decision card is the first thing in it. | In July the page opened with edit forms beside a raw log. The first thing a homeowner should see is what needs them. |
| **Activity before inventory.** The feed comes before the equipment list. | What changed is more useful than what's on file. |
| **A compact equipment list with chips.** One line per item, with "Fixable at home" or "Pro job", and whether a professional confirmed it. | With a full home loaded the old cards ran to over a thousand pixels. The chips also teach the idea behind the product: some jobs are yours, some aren't. |
| **Spending limits are collapsed.** | It is a setting, not a daily task. The summary line still shows the current limits. |
| **Days, not ticks.** The button reads "Advance one day". | "Tick" is an engineering word. One tick is one day in the product, so I say that. The engineering column keeps the raw trace. |
| **The phone gets the decision above the fold.** The stats collapse to two columns, the header stacks and the timing details are hidden. | On a phone the decision used to sit more than a screen down, below four stacked numbers. |

## Onboarding

| Decision | Why |
| --- | --- |
| **Say what's about to happen.** The page above the chat lists the three things I'll ask for and how long it takes. | The chat opens with a question. A person should know the shape of the conversation before they start it. |
| **Optional means optional.** Email and the policy number are marked as skippable. | The agent was already told not to push. The page now says the same thing to the person. |
| **A way in without the chat.** "Explore a sample home" builds a clearly labeled sample home with fifteen invented appliances and makes no model call. | Someone looking around shouldn't have to invent an address first. The sample is named as a sample so it can't be mistaken for a real record. |
| **A "Start here" card on an empty dashboard.** It lists three steps and disappears after the first run. | The first screen after setup used to be mostly empty. |

## What I'd still fix

- The "Behind the Scenes" column is built for demos and is very long on a phone. It should collapse by default.
- The onboarding chat needs a live model call to open. If it's unavailable the page shows an error. A scripted fallback opener would be kinder.
- Nudges are simulated, not emailed. A real notification channel changes the whole flow.
- I haven't audited accessibility: contrast, keyboard use or screen-reader labels.
- There's no favicon.

## How I'd test it

Five short sessions with homeowners who aren't technical, using the sample home:

1. Give them a pending repair and ask them to decide. Measure time to decision, and ask them to say in their own words why the agent chose this part.
2. Ask what happens if they press "Not now", and what happens after they order. If they don't expect the 30-day hold or the install step, the copy isn't working.
3. Ask them to find where they'd change the spending limit.

The result I'd care about most is whether people can explain the safety reason back to me. If they can, the card is doing its job.
