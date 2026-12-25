# Where HomeLedger sits against emerging AI standards

I searched job boards and the web (late December 2026) to see which AI standards and practices employers are asking for, then checked each one against what this repo does. The point is an honest map: where HomeLedger follows a standard, where it only borrows the idea, where it goes past what the standard asks, and where it has a gap.

## What the postings ask for

The job-board searches covered the last seven days on Dice. Indeed returned nothing for my query. The counts below are keyword matches, so they are loose.

| Search | Matches | What stood out |
| --- | --- | --- |
| AI agent, MCP, Model Context Protocol | 134 | "Senior Agentic AI Engineer" roles at large enterprises; AI platform roles that mix engineering with governance |
| AI governance, NIST AI RMF, ISO 42001, EU AI Act | 614 | A dedicated "AI Governance Manager" role; an "AI Security Engineer" role that runs AI systems through the NIST RMF authorization process, with red teaming; AI governance engineering at a payments company |
| LLM evaluation, evals, agentic AI | 523 | A bank posting a whole family of roles titled "Agentic AI, Guardrails, Evaluation" |

One false hit is worth naming. A Starbucks role called "Unified Commerce Platform (UCP)" is the company's own internal system. It has nothing to do with Google's Universal Commerce Protocol, which is also abbreviated UCP.

Reports in the same search say demand is rising, but most are from vendors, staffing firms or certification sellers, so I treat the exact growth figures as directional. Dice's own data reports sharp year-over-year growth in agentic AI and AI agent demand, and one report claims governance roles are growing quickly. I found no reliable count of postings that name MCP, A2A or ISO 42001 specifically. The demand for those protocols is the least proven part of this picture.

## The map

| Standard or practice | What employers ask for | HomeLedger today | Verdict |
| --- | --- | --- | --- |
| **Evaluation and guardrails for agents** | Evals, guardrails and evaluation platforms for agentic systems | 53 scenarios with run history, confusion matrices per agent, prompt-injection and outside-service-failure cases, plus plain-code checks for protections that must not depend on the model. See [evals](evals.md). | **Adheres, and goes further.** The eval assertions are themselves mutation-tested: a script deliberately breaks each agent's behavior to confirm the assertion fails. Most eval suites never check that their checks can fail. |
| **Human oversight and limits on agent authority** | Guardrails, "excessive agency" controls, approval steps | The agent proposes, the owner decides. No tool can spend money, approvals are CSRF-protected and home-scoped, spending caps are checked twice, and refusals are final. See [agentic commerce](agentic-commerce.md) and [security](security.md). | **Adheres, and pushes.** The limit is structural (the agent has no spending tool) rather than a prompt instruction. |
| **Agentic commerce protocols** (Agentic Commerce Protocol, AP2, Universal Commerce Protocol, Visa and Mastercard agent programs) | Early, mostly in payments and retail platform roles | Designed against and mocked. The internal objects are shaped like these protocols so each can sit behind an adapter. The field names are not validated against any spec. | **Partial.** Aligned in structure and intent, not implemented. The consent model (a bounded mandate the owner sets) is the part that goes past a plain checkout flow. |
| **Agent tool and interop protocols** (MCP, A2A) | Named in agentic engineering postings | Tools are defined in-process in the model API's own tool format. HomeLedger does not speak MCP or A2A. | **Gap.** The tools are cleanly separated, so wrapping the read-only ones in an MCP server would be a contained piece of work. Nothing is built. |
| **NIST AI Risk Management Framework** (govern, map, measure, manage) | Named in security and governance roles | I have not done a formal assessment. Informally: *measure* is the eval suite and its history; *manage* is the approval gates, caps, log pruning and the DIY safety rules; *map* is the risks sections in [product decisions](product-decisions.md) and [production notes](production-notes.md); *govern* is the list of rules I flagged for the owner's review. | **Informal alignment.** I borrowed the structure, not the paperwork. |
| **ISO/IEC 42001** (AI management systems) | Named in governance roles | None. It certifies an organization's management system, which a one-person capstone can't hold. | **Not applicable yet.** The audit trail and documented controls would be inputs to one. |
| **EU AI Act** | Named in governance and compliance roles | Not assessed by a lawyer, and I'm not claiming a risk tier. The design leans the way the Act leans: people are told when an AI acted, a person approves consequential steps, and every agent action is logged. | **Open question.** A real deployment, especially one a lender or insurer relies on, needs a proper classification. |
| **Data provenance and trust** | No settled standard | Every fact carries a trust level: a professional inspection outweighs a homeowner's note, a photo read by AI is still self-reported, and a live sensor alarm outweighs "it's fine." | **Pushes the boundary.** There is no standard for this yet. It is the idea that would let a buyer, lender or insurer rely on the record. |
| **Audit trail** | Logging and traceability in governance and security roles | Every agent action, proposal, approval and decline is written to a per-home log the owner can read. | **Adheres.** The log is the base for any later compliance work. |

## What I'd claim, and what I wouldn't

I'd claim that HomeLedger treats evaluation, human oversight and agent authority as engineering problems with tests, which is what the strongest job postings in this search describe. I'd also claim that two of its ideas go past current practice: tests for the eval assertions themselves, and a trust-level model for home data.

I would not claim compliance with any named standard. The NIST and EU mappings are informal, there is no ISO certification, and the protocol work is mocked. The clearest next step on this list is an MCP server for the read-only tools, because it is cheap and the demand signal is visible in the postings.

## Sources

- [Dice: AI skills command a premium as talent shortage deepens](https://www.dice.com/career-advice/ai-skills-command-a-premium-as-talent-shortage-deepens)
- [KDnuggets: the AI skills that actually show up in job postings](https://kdnuggets.com/the-ai-skills-that-actually-show-up-in-job-postings-right-now)
- [GSDC: AI risk and compliance jobs report 2026](https://gsdcdata.gsdcouncil.org/gsdc/pdf/GSDC-AI-Risk-Compliance-Jobs-Report-2026.pdf) (from a certification seller)
- [AI standards and interoperability in 2026: MCP, A2A, IEEE, ISO](https://pdpspectra.com/blog/ai-standards-interoperability-mcp-2026) (commentary)
- [Lightcast: emerging skills in AI jobs](https://lightcast.io/blog/emerging-skills-in-ai-jobs)
- Dice job-board search results, last seven days as of the date above
