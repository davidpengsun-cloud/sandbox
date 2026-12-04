# KGE recommendation

What to retain, buy or investigate, drawn from the [comparison](comparison.md) and its evidence, and judged against the [target client profile](comparison.md#target-client-profile): Google Cloud, documents in SharePoint under Microsoft Entra ID, structured data on premises with BigQuery as the warehouse. The comparison states facts and gives no verdict; the judgements are here.

| | |
|---|---|
| Baseline | FDE KGE at `develop` `d839b98` (2 Dec 2026); vendor sources retrieved 4 Dec 2026 |
| Starting point | The Dec 3 research (issue #771, owner comment of 2026-12-03): "keep building FDE KGE, narrowly" |
| Date | 4 Dec 2026 |
| Figures | Planning estimates unless a source is named. Engineering cost uses the day rates of $2,200 – $2,800 in the document-tagging proposal; effort in engineer-days is a judgement from the scope named, not a measurement |

## The starting point, confirmed and revised

The Dec 3 verdict was to keep building FDE KGE as the governed-answer layer (certified definitions, query semantics, a steward gate and golden-set evaluation, deployed in the client's own GCP project), to stop building catalogue and connector breadth, and to prove vendors before the pilot scales. The new evidence confirms the core and revises the deployment claim and the order of work.

| Dec 3 position | Now | Evidence |
|---|---|---|
| Keep building the certified-answer pipeline, steward workflow and golden-set release gate | **Confirmed.** Neither vendor stack supplies a governed figure on BigQuery: Atlan's semantic models deploy only to Snowflake and Databricks, and Glean computes nothing itself, relying on Looker or Google's Conversational Analytics API | Rows 3.2, 7.1, 8.1–8.4; [fit: BigQuery](comparison.md#fit-to-the-profile) |
| Keep deployment inside the client's GCP project with VPC Service Controls, CMEK and workforce identity | **Revised.** These are written in PROD Terraform but never applied; the pilot has none of them. Glean's Customer Hosted model also runs in the client's project. This is a gap to close, not a strength today | Rows 1.4, 1.5; [Dec 3 corrections](kge.md#corrections-to-the-dec-3-summary) |
| Buy or integrate connectors and lineage | **Confirmed, and sharpened for the profile.** The connector that matters is SharePoint with its permissions, and only Glean provides it generally available | Rows 4.1, 4.2, 5.3 |
| Glean is workplace search, not a governed metric layer, so it does not replace KGE | **Confirmed.** BigQuery is a tools-only connector in Glean, with no metric layer | Rows 2.1, 3.2 |
| Proofs of concept with Atlan as the context source and AtScale as the metric engine | **Revised.** AtScale is out of scope (owner, 2026-12-04). For this profile a Glean proof of concept for SharePoint documents ranks beside the Atlan one | [Next steps](#next-steps-proposals) |
| Ossie export | Unchanged: still not built, and Atlan now exports Ossie files checked against the project's validator | Row 10.5 |
| Not in the Dec 3 research | **New.** Entra ID sign-in and SharePoint permission mirroring are the profile's largest KGE gaps | [Fit to the profile](comparison.md#fit-to-the-profile) |

## Where KGE is strong and where it is weak

Each line names the capability, the comparison rows that show it, why against the Atlan-led and Glean-led stacks, and the evidence kind as [KGE evidence](kge.md#how-to-read-the-evidence) uses it.

### Strong

| Capability | Rows | Why, against Atlan-led and Glean-led | Evidence kind |
|---|---|---|---|
| Governed figures on BigQuery | 3.2, 3.4, 7.1, 7.4 | KGE compiles a figure from certified definitions and checks it with the SQL gate and a dry run. Atlan supplies definitions with no BigQuery target; Glean's SQL comes from Google's service or the user unless Looker is added | Observed in a run (#574, #601) |
| Query semantics: calendars, periods, families, joins | 3.1, 3.3, 3.4, 3.5 | Fiscal calendars, as-reported versus current and declared joins are executable in the pack. Atlan holds time dimensions with fiscal rules as text; Glean holds none | Implemented; Observed in a run |
| Evaluation and release gate | 8.1, 8.2, 8.3, 8.4 | A margin gate with golden and held-out sets on every candidate, separation of duties, a two-release ledger (live rollback not yet observed; stand-in only). Atlan's evaluations are in Trident, stage not found; Glean's agent evals are in private beta and gate agents, not figures | Observed in a run (#729, #737) |
| Refusal without leakage | 7.5 | Cross-unit requests are blocked before any warehouse query. Neither vendor documents refusal for unsupported figure requests | Observed in a run (#574) |
| Privacy and certification before embedding | 5.4, 4.4 | Documents are certified on raw text and masked; a prohibited chunk has no vector. Atlan's PII detection sources conflict; Glean's Protect+ scans indexed content and is a separate licence | Implemented |
| Per-answer audit | 5.5 | A role-audit entry, run trace and sealed receipt per answer. Atlan points to external tracing; Glean's audit logs cover admin actions only | Observed in a run (#574) |
| Runs in the client's project on the client's models | 1.1, 1.2, 2.4, 2.5 | The kit deploys into a project the installer names, applied once on a pilot project with invented data; every component, Vertex AI included, sits in that project. Atlan runs in its own GCP account with its own model gateway; Glean's Customer Hosted is in the client's project but operated by Glean | Configured for pilot |

### Weak

| Capability | Rows | Why, against Atlan-led and Glean-led | Evidence kind |
|---|---|---|---|
| SharePoint ingestion and permission mirroring | 4.2, 5.3, 4.3 | No SharePoint connector; document access follows pack units, not SharePoint permissions. Glean indexes SharePoint and enforces its permissions at query time (GA); Atlan reads it in Private Preview through one shared credential | Implemented (PROD Terraform, unapplied) |
| Entra ID sign-in and end-user identity to BigQuery | 5.1, 1.5 | KGE passwords; queries run as a service account. Glean uses Entra for documents and the user's Google OAuth for BigQuery; Atlan runs metadata calls as the user | Implemented (PROD Terraform, unapplied) |
| Production controls in the client's perimeter | 1.4, 1.5, 10.2 | VPC Service Controls, CMEK, IAP and workforce federation are written but unapplied and need an organisation. Glean's Customer Hosted accepts the client's VPC Service Controls; Atlan stays outside the perimeter | Implemented (PROD Terraform, unapplied) |
| Row-level permissions | 5.2 | Unit-level access and restricted columns only. Glean inherits BigQuery or Looker row policies under the user's identity; Atlan has none | Implemented |
| Live clarification and model-path reliability | 7.2, 7.3 | Implemented, but live 0 of 40 rewordings were clarified and 3 of 40 gave wrong figures (0.14.14). Neither vendor documents clarification, so the comparison is open, but KGE's own target is unmet | Observed in a run (#574) |
| Catalogue breadth and on-premises metadata | 4.1, 6.2 | KGE catalogues only its pack. Atlan catalogues BigQuery and on-premises databases, with lineage mined from BigQuery query history | Implemented |
| Feedback into improvement | 8.5 | Feedback is captured but unused. Glean exposes feedback and insights | Implemented |
| Independent performance evidence | 9.1, 9.2, 9.3, 9.4 | Every figure is agent-reported; no interactive load test; onboarding is over its 10-minute target. The vendors publish no comparable figures, but they operate their platforms | Observed in a run (agent-reported) |
| Ownership, support and exit | 10.3, 10.4, 10.5 | One maintainer account and agents, no SLA, no Ossie export. Both vendors are funded, certified and operate their platforms | n/a (commercial) |

## What KGE does next

Ranked by impact on governed answers and on deployment in the client's estate, for the target profile. Each step follows from the Weak table.

| Rank | Step | Rows | Why (the evidence) | Build, buy or integrate | Size (planning estimate) | What closes it |
|---:|---|---|---|---|---|---|
| 1 | SharePoint ingestion with permission mirroring | 4.2, 5.3, 4.3 | The profile's documents are in SharePoint; KGE has no connector and ignores SharePoint permissions, while Glean provides both | Build a Microsoft Graph reader into the landing zone that captures each item's permitted Entra principals and applies them in the retrieval filter; investigate integrating Glean instead where the client already licenses it (proposal 1) | 25–45 engineer-days, $55,000 – $126,000. Basis: the landing zone, certification gate and retrieval filter exist; new are the Graph reader, Entra group sync, a per-document principal set and tests; the Graph patterns are already researched (`docs/use-cases/kge/ai-readiness-certification.md`, §4.3.1) | A test: two users with different SharePoint access ask the same question and get different citations; a revoked permission disappears within the sync interval; [proof case 2](kge.md#case-2-a-certified-figure-with-eligible-document-citations) passes |
| 2 | Entra ID sign-in, and the person's identity carried to BigQuery | 5.1, 1.5 | Glean carries Entra and Google identities end to end; KGE uses its own passwords and a service account | Build OIDC sign-in mapping Entra groups to KGE roles; integrate workforce identity federation so BigQuery can see the end user where the client requires it | 15–30 engineer-days, $33,000 – $84,000. Basis: a workforce pool with an OIDC provider is written (`infra/prod/organization.tf:86-110`); the role matrix and access table exist; new are the sign-in adapter, group mapping and tests | A run: an Entra user signs in, gets a role from a group, and the role audit and the BigQuery audit log both show that person |
| 3 | Apply the written production controls | 1.4, 1.5, 10.2 | KGE's in-perimeter claim rests on Terraform that has never been applied | Build (apply and fix): VPC Service Controls, CMEK, IAP and workforce federation in a QA project under an organisation | 10–20 engineer-days, $22,000 – $56,000, plus access to a Google Cloud organisation. Basis: the Terraform is written and tested against stand-ins; the work is apply, fix and verify | A QA apply: VPC Service Controls enforced with no violations; disabling the key makes the data unreadable; IAP refuses a non-member; a live rollback runs (row 8.4) |
| 4 | Row-level permissions | 5.2 | Glean inherits BigQuery row policies under the user; KGE has unit-level access only | Integrate BigQuery's native row access policies once queries can run as the user (step 2); otherwise build role-scoped row selectors in the pack | 10–20 engineer-days, $22,000 – $56,000. Basis: row selectors and restricted columns already exist in the SQL gate; new is the per-user predicate and its tests | A test: two users ask the same question and get figures over different rows; [proof case 3](kge.md#case-3-a-denied-request) passes for a row the user may not see |
| 5 | Live clarification and the model path | 7.2, 7.3 | 0 of 40 rewordings clarified live and 3 wrong figures on 0.14.14; the open-items work (#707) has had no live run | Build: re-run the rewordings on the current kit and fix what fails | 10–25 engineer-days, $22,000 – $70,000. Basis: the open-items service and reading rules exist; the range depends on how many failures remain | A live run of the 40 rewordings against a clarify and accuracy threshold the owner sets before the run; [proof case 1](kge.md#case-1-an-ambiguous-retail-nna-request-with-its-period-preserved) passes |
| 6 | The path from the client's pipelines | 4.1, 4.3 | No stack loads on-premises data into BigQuery; KGE should start from where the client's pipelines land data, without an operator | Integrate: apply the written event-driven onboarding, and trigger a candidate when the client's pipeline lands changed tables | 5–15 engineer-days, $11,000 – $42,000. Basis: the Pub/Sub, Eventarc and Workflows Terraform exists (`infra/prod/events.tf:30-71`); new is the BigQuery-side trigger | A run: a pipeline load produces a candidate, its checks and a steward queue item with no operator step |
| 7 | Independent performance figures | 9.1, 9.2, 9.3, 9.4 | Every KGE figure is agent-reported; there is no interactive load test | Build: a benchmark on a clean runner at pilot size and at ten times | 5–10 engineer-days, $11,000 – $28,000. Basis: the evaluation harness and batch runs exist (#763) | A published report stating workload, runtime, version, concurrency and stage, reproduced by someone other than its author |
| 8 | Feedback into improvement | 8.5 | Feedback is stored and never read | Build: the improvement job reads feedback verdicts, held-out still excluded | 5–10 engineer-days, $11,000 – $28,000. Basis: feedback storage and the improvement job exist | A run in which a negative verdict produces a proposal that passes the margin gate |
| 9 | Ossie export | 10.5 | Interchange with Atlan and other semantic tools; Atlan already exports Ossie | Build | 5–10 engineer-days, $11,000 – $28,000. Basis: Ossie import exists (`kge/estate/semantic.py:466`) | A pack exported, validated with the Ossie project's validator, and re-imported with no loss |

### What KGE stops doing or does not build

| Do not build | Rows | Why |
|---|---|---|
| Catalogue, lineage and connector breadth | 4.1, 6.2 | Atlan catalogues BigQuery and on-premises databases, with lineage mined from BigQuery query history. KGE keeps its pack catalogue and reads a vendor catalogue over MCP or Ossie where a client has one |
| On-premises connectors | 4.1, [fit: on-premises](comparison.md#fit-to-the-profile) | No stack moves on-premises data into BigQuery; that is the client's pipelines' job. KGE starts from BigQuery (step 6) |
| Enterprise search and an assistant for every employee | 4.2, 6.2, 6.5 | Glean provides permission-aware search, an assistant and agents, generally available. KGE stays a governed-figure tool such an assistant calls over MCP |
| A general agent builder | 6.4 | Glean's Agent Builder and the client's own assistants cover it; KGE's knowledge-engineering tools stay specific to packs |
| Graph algorithms and community detection | 2.2 | Nothing in the comparison needs them; the graph serves governed context |
| More model providers | 2.5 | Already configurable; the pilot's egress admits Google APIs only |

## Retain, buy or investigate, per capability

| Capability | Rows | Call | Evidence | What would change it |
|---|---|---|---|---|
| Governed figure execution: compiler, SQL gate, dry run | 3.2, 3.4, 7.1, 7.4 | Retain | Neither vendor executes governed figures on BigQuery | A Looker semantic layer behind Glean, or an Atlan-fed engine, matching KGE on the golden and held-out sets in a proof of concept; or Atlan adding a BigQuery deploy target |
| Semantic packs, certification and steward workflow | 3.1, 3.3, 3.5, 6.3, 8.2 | Retain | Executable calendars and periods; Atlan's equivalent is text, Glean has none | Atlan documenting executable fiscal calendars and versioned rollback, generally available |
| Evaluation and release gate | 8.1, 8.3, 8.4 | Retain; the suites are deliverables | No vendor gate over figures with held-out sets | A vendor gate with held-out sets, generally available, that blocks a release |
| SharePoint documents with permissions | 4.2, 5.3 | Investigate: build (step 1) against integrating Glean | Glean provides it GA; KGE's certification gate is what Glean lacks | A Glean proof of concept showing KGE can apply its AI-readiness certification to Glean-served passages, or that the client accepts Glean's verification instead |
| Catalogue and lineage | 4.1, 6.2 | Buy (Atlan, or the client's existing catalogue) where a client wants one; do not build | Atlan's connectors and lineage are GA | A client with no catalogue budget and only the pack's own units |
| Enterprise search and assistant | 6.1, 6.2 | Buy, or use the client's own; KGE is a tool behind it | Glean's search and assistant are GA | A client that wants analysts only, in Cerebro |
| Identity: Entra sign-in | 5.1, 1.5 | Build (step 2) | No vendor can sign people in to KGE | — |
| Perimeter and keys | 1.4, 1.5 | Retain and apply (step 3) | The strongest deployment claim, unproven until applied | A client accepting a vendor tenant outside its perimeter |
| Row-level security | 5.2 | Integrate BigQuery's native policies (step 4) | Glean shows the pattern: enforcement in the warehouse under the user | — |
| Moving on-premises data | 4.1 | Not KGE's: the client's pipelines | No stack does it | — |
| Model runtime | 2.5 | Retain Vertex AI in the client's project | Atlan's gateway is vendor-run; Glean's is configurable | — |
| Graph store | 2.2, 9.3 | Retain BigQuery's property graph; investigate scale (step 7) | About 4,000 node rows observed | A benchmark at ten times that shows unacceptable latency |

## Next steps: proposals

Proposals for the owner to accept or reject; none is started. Each proof of concept is sized as two weeks for one to two engineers, the shape the Dec 3 research proposed, which is 10–20 engineer-days or $22,000 – $56,000 at the day rates above (planning estimate).

| # | Proposal | Settles | Time and cost (planning estimate) |
|---:|---|---|---|
| 1 | Glean for SharePoint documents, with KGE as a governed-figure tool over MCP: the same questions through Glean and through Cerebro, with users of different SharePoint access | Step 1's build-or-integrate choice; rows 4.2, 5.3; proof case 2 | 2 weeks; $22,000 – $56,000, plus a Glean trial: needs quote |
| 2 | Atlan as the context source: Atlan metadata and glossary over MCP or Ossie feeding KGE, scored on the golden and held-out sets | Whether Atlan replaces pack authoring; rows 3.1, 3.5, 4.1 | 2 weeks; $22,000 – $56,000, plus an Atlan trial: needs quote |
| 3 | Independent benchmark (step 7) | Rows 9.1–9.4 | 1–2 weeks; $11,000 – $28,000 |
| 4 | Apply PROD controls in a QA organisation (step 3) | Rows 1.4, 1.5, 8.4 | 2–4 weeks; $22,000 – $56,000, plus organisation access |
| 5 | Price quotes from Atlan and Glean, and Looker where Glean-led | Rows 10.1, 10.5 | Needs quote |
| 6 | One measured month of pilot billing | KGE's run cost in row 10.1 | 1 month elapsed; GCP consumption needs proof of concept |
