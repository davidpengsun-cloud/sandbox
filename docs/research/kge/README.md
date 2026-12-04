# KGE competitive analysis

A feature-by-feature comparison of FDE KGE on Google Cloud with an Atlan-led and a Glean-led stack, for the owner and the delivery team deciding what to build, buy or prove next (issue #771). The comparison table is the deliverable; the other documents are its evidence, and the recommendation is kept apart from it.

| | |
|---|---|
| FDE KGE baseline | `develop` at `d839b98` (2 Dec 2026), KGE kit `kge-kit-v0.14.93` |
| Vendor sources | Public pages, retrieved and re-read at source on 4 Dec 2026 |
| Date | 4 Dec 2026 |
| Starting point | The Dec 3 research (issue #771, owner comment of 2026-12-03) |
| Target client profile | Google Cloud; documents in SharePoint under Microsoft Entra ID; structured data on premises, with BigQuery as the warehouse |
| Out of scope | AtScale (owner, 2026-12-04) |

## Documents

| Document | Role |
|---|---|
| [Comparison](comparison.md) | **The deliverable.** The fit to the target profile, then fifty feature rows across three stacks, each cell a status and a one-line reason linked to its evidence, then the lifecycle summary. No verdict, scores or counts |
| [KGE evidence](kge.md) | Each row's repository source at `d839b98`, the workflow trace, context versus answering, the four proof cases, the performance evidence and the corrections to the Dec 3 research |
| [Atlan evidence](atlan.md) | Each row's dated source, what the re-read at source settled, and the Atlan-led stack layer by layer |
| [Glean evidence](glean.md) | Each row's dated source, what the re-read at source settled, and the Glean-led stack layer by layer |
| [Recommendation](recommendation.md) | Separate from the comparison: where KGE is strong and weak, what it does next, and retain, buy or investigate per capability |

## How to read the statuses

Every cell carries one status: **Yes**, **Partial**, **Preview**, **Planned**, **Via integration**, **Unverified**, **No** or **N/A**. The [comparison](comparison.md#how-to-read-it) defines each.

- FDE KGE claims cite `path:line` at `d839b98`, or an issue or pull request, and say whether the claim is **Implemented**, **Configured for pilot** or **Observed in a run**. Every run is agent-reported and independently unverified.
- Vendor claims cite a public source with its retrieval date. A claim that could not be read at source says "(excerpt), to verify". Preview, beta, vendor-claimed and unverified entries say so.
- Costs and times are planning estimates with a basis, measured figures with a source, or "needs quote" or "needs proof of concept" with no number.
