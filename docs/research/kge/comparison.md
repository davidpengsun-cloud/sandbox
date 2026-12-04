# KGE competitive comparison

Fifty features, compared across three ways of delivering governed answers on Google Cloud: FDE KGE on GCP, an Atlan-led stack and a Glean-led stack. Each cell gives a status and a one-line reason, linked to its evidence. A short lifecycle summary follows. The comparison states facts; it gives no verdict, score or count. The [recommendation](recommendation.md) is a separate document.

| | |
|---|---|
| FDE KGE baseline | `develop` at `d839b98` (2 Dec 2026), kit `kge-kit-v0.14.93`: [KGE evidence](kge.md) |
| Vendor evidence | Public sources retrieved and re-read on 4 Dec 2026: [Atlan evidence](atlan.md), [Glean evidence](glean.md) |
| Date | 4 Dec 2026 |
| Starting point | The Dec 3 research (issue #771, owner comment of 2026-12-03), referenced here and not cited row by row |
| Out of scope | AtScale (owner, 2026-12-04) |

## How to read it

| Status | Meaning |
|---|---|
| Yes | Provided, documented and generally available, for this stack as described |
| Partial | Provided in part; the reason says which part is missing |
| Preview | Provided only in a vendor preview or beta stage |
| Planned | On a published roadmap, not yet available |
| Via integration | Not provided by the stack's core product; needs another product or assembly work |
| Unverified | Claimed but not confirmed, or not documented either way |
| No | Not provided |
| N/A | Does not apply |

- **FDE KGE** evidence is labelled Implemented, Configured for pilot or Observed in a run in [KGE evidence](kge.md). Every reported run is agent-reported and independently unverified.
- **Vendor** evidence is a dated public source. "Vendor-claimed" marks what only the vendor says; "(excerpt), to verify" marks what could not be read at source. Vendor-provided capability is kept apart from assembly work: assembly is "Via integration".
- **Atlan-led** means Atlan as the context platform, with the calculation layer and answering agent the client adds. **Glean-led** means Glean as the search, assistant and agent layer, with the semantic layer behind it the client adds.

## Target client profile

The rows are read for a typical client:

| Profile point | The client's estate |
|---|---|
| Cloud | Google Cloud |
| Documents | SharePoint in Microsoft 365, so document identity is Microsoft Entra ID |
| Structured data | On-premises data centres, with BigQuery on Google Cloud as the warehouse |

## Fit to the profile

| Profile point | FDE KGE on GCP | Atlan-led | Glean-led |
|---|---|---|---|
| SharePoint document ingestion, and whether SharePoint permissions are mirrored into citations | **No**: no SharePoint connector; a Power Automate copy into the landing bucket is designed in unapplied PROD Terraform; document access follows pack units, not SharePoint permissions ([evidence](kge.md#the-target-client-profile)) | **Preview**: SharePoint is a Private Preview knowledge source read live through Microsoft Graph or OneLake; one shared credential per connection, so permissions are not applied per user ([evidence](atlan.md#the-target-client-profile)) | **Yes**: a native SharePoint connector indexes and searches live; Entra users and groups are synced and permissions enforced at query time ([evidence](glean.md#the-target-client-profile)) |
| The path from on-premises structured sources to BigQuery | **Via integration**: no on-premises connector; KGE reads data once the client's own pipelines have put it in BigQuery, or from uploaded DDL and CSV files ([evidence](kge.md#the-target-client-profile)) | **Via integration**: on-premises databases are catalogued for metadata through the extractor or the Self-Deployed Runtime; moving data into BigQuery stays with the client's pipelines ([evidence](atlan.md#the-target-client-profile)) | **Via integration**: no on-premises database connector found; Glean queries BigQuery after the client's pipelines have loaded it ([evidence](glean.md#the-target-client-profile)) |
| BigQuery as the governed warehouse | **Yes**: figures compiled from certified definitions, checked by the SQL gate and a dry run, run on BigQuery ([evidence](kge.md#the-target-client-profile)) | **Via integration**: Atlan crawls and mines BigQuery metadata; it has no BigQuery deploy target for its semantic models, so a calculation layer is added ([evidence](atlan.md#a3-2)) | **Via integration**: live read-only queries under the user's Google identity; SQL comes from Google's Conversational Analytics API or the user unless Looker supplies governed definitions ([evidence](glean.md#g2-1)) |
| Entra ID together with Google identity | **No**: KGE password sign-in; an OIDC workforce provider exists only in unapplied PROD Terraform; warehouse queries run as a service account ([evidence](kge.md#the-target-client-profile)) | **Partial**: SAML SSO with Entra ID and SCIM; MCP calls run as the user; data queries use a shared credential by default ([evidence](atlan.md#the-target-client-profile)) | **Yes**: SSO with Entra ID; SharePoint permissions through Entra; BigQuery under the user's Google OAuth ([evidence](glean.md#the-target-client-profile)) |
| Deployment inside the client's GCP project and perimeter | **Partial**: the kit deploys into a project the installer names; applied once on a pilot project with invented data; VPC Service Controls, CMEK and IAP are written but unapplied ([evidence](kge.md#k1-4)) | **No**: the tenant runs in Atlan's GCP account; only the Self-Deployed Runtime runs in the client's network ([evidence](atlan.md#a1-1)) | **Partial**: Customer Hosted runs in the client's project, operated by Glean; the client may apply VPC Service Controls; CMEK is not documented ([evidence](glean.md#g1-1)) |

## Feature comparison

### 1. Hosting and control

| Id | Feature | FDE KGE on GCP | Atlan-led | Glean-led |
|---:|---|---|---|---|
| 1.1 | Project ownership | **Yes**: the kit deploys into the client's own project ([e](kge.md#k1-1)) | **No**: the tenant runs in Atlan's GCP account ([e](atlan.md#a1-1)) | **Partial**: Customer Hosted is in the client's project but operated by Glean ([e](glean.md#g1-1)) |
| 1.2 | Tenancy | **Yes**: single-tenant, client-hosted ([e](kge.md#k1-2)) | **Yes**: single-tenant SaaS ([e](atlan.md#a1-2)) | **Yes**: single-tenant in both models ([e](glean.md#g1-2)) |
| 1.3 | Data residency | **Partial**: a region variable, but models default to the `global` location; no residency test ([e](kge.md#k1-3)) | **Partial**: US, EU and APAC processing; no public GCP region list ([e](atlan.md#a1-3)) | **Partial**: EU and other GCP regions validated; some services fall back to another region ([e](glean.md#g1-3)) |
| 1.4 | Network boundary | **Partial**: Google-APIs-only egress on the pilot; VPC Service Controls written, unapplied ([e](kge.md#k1-4)) | **Partial**: Private Service Connect to BigQuery; the tenant stays outside the client's perimeter ([e](atlan.md#a1-4)) | **Partial**: private paths to sources; client may apply VPC Service Controls to a Customer Hosted project ([e](glean.md#g1-4)) |
| 1.5 | Identity and key ownership | **Partial**: no Entra ID sign-in; CMEK and workforce federation unapplied ([e](kge.md#k1-5)) | **Partial**: Entra ID SSO and SCIM; CMK Private preview, AWS only ([e](atlan.md#a1-5)) | **Partial**: Entra ID SSO; no documented CMEK ([e](glean.md#g1-5)) |

### 2. Data and AI infrastructure

| Id | Feature | FDE KGE on GCP | Atlan-led | Glean-led |
|---:|---|---|---|---|
| 2.1 | Warehouse | **Yes**: BigQuery, once on-premises data is loaded there ([e](kge.md#k2-1)) | **Via integration**: the client's BigQuery; Atlan reads its metadata ([e](atlan.md#a2-1)) | **Via integration**: the client's BigQuery, queried live ([e](glean.md#g2-1)) |
| 2.2 | Graph engine | **Yes**: BigQuery property graph with GQL ([e](kge.md#k2-2)) | **Partial**: a vendor-managed metadata graph, not a client domain graph ([e](atlan.md#a2-2)) | **Partial**: an inferred Knowledge Graph for ranking, not queryable ([e](glean.md#g2-2)) |
| 2.3 | Vector retrieval | **Yes**: BigQuery `VECTOR_SEARCH` over gate-allowed chunks ([e](kge.md#k2-3)) | **Partial**: vector search over metadata only ([e](atlan.md#a2-3)) | **Yes**: a tenant index combined with live retrieval ([e](glean.md#g2-3)) |
| 2.4 | Object storage | **Yes**: Cloud Storage in the client's project ([e](kge.md#k2-4)) | **Partial**: an Atlan-managed GCS bucket ([e](atlan.md#a2-4)) | **Yes**: managed by Glean inside the tenant ([e](glean.md#g2-4)) |
| 2.5 | Model runtime | **Yes**: Gemini on Vertex AI in the client's project, the high tier a preview model; other providers configurable ([e](kge.md#k2-5)) | **Partial**: an Atlan-run gateway; customer endpoints on the roadmap ([e](atlan.md#a2-5)) | **Yes**: Model Hub with Vertex AI under a customer key ([e](glean.md#g2-5)) |

### 3. Semantics and computation

| Id | Feature | FDE KGE on GCP | Atlan-led | Glean-led |
|---:|---|---|---|---|
| 3.1 | Terms and aliases | **Yes**: glossary, aliases, term families with defaults ([e](kge.md#k3-1)) | **Yes**: certified glossary terms; synonyms unconfirmed ([e](atlan.md#a3-1)) | **Partial**: curated Answers and verified documents; no governed glossary ([e](glean.md#g3-1)) |
| 3.2 | Metric definitions | **Yes**: compiled, gated measures ([e](kge.md#k3-2)) | **Via integration**: executable only on Snowflake or Databricks; none on BigQuery ([e](atlan.md#a3-2)) | **Via integration**: in Looker or another semantic layer ([e](glean.md#g3-2)) |
| 3.3 | Calendars and dimensions | **Yes**: calendars, period bindings, as-reported versus current ([e](kge.md#k3-3)) | **Partial**: time dimensions; fiscal rules as written instructions ([e](atlan.md#a3-3)) | **Via integration**: from the semantic layer ([e](glean.md#g3-3)) |
| 3.4 | Declared join paths | **Yes**: certified joins enforced by the SQL gate ([e](kge.md#k3-4)) | **Partial**: declared relationships, deployed to Snowflake or Databricks only ([e](atlan.md#a3-4)) | **Via integration**: LookML Explores or semantic views ([e](glean.md#g3-4)) |
| 3.5 | Versioned semantic packs | **Yes**: versioned pack, lock and two-release ledger ([e](kge.md#k3-5)) | **Partial**: regenerated repositories; rollback vendor-claimed ([e](atlan.md#a3-5)) | **Via integration**: the semantic layer's versions ([e](glean.md#g3-5)) |

### 4. Data and integration

| Id | Feature | FDE KGE on GCP | Atlan-led | Glean-led |
|---:|---|---|---|---|
| 4.1 | Warehouse and catalogue connectors | **Partial**: BigQuery and semantic-file import; no catalogue or on-premises connectors ([e](kge.md#k4-1)) | **Yes**: BigQuery crawler and miner; on-premises metadata through the extractor ([e](atlan.md#a4-1)) | **Partial**: BigQuery, Snowflake and Looker tools; no metadata harvesting or on-premises database connector ([e](glean.md#g4-1)) |
| 4.2 | Document ingestion | **Partial**: files uploaded to a bucket; no SharePoint connector ([e](kge.md#k4-2)) | **Preview**: SharePoint read live as a Private Preview knowledge source ([e](atlan.md#a4-2)) | **Yes**: native SharePoint indexing and real-time search ([e](glean.md#g4-2)) |
| 4.3 | Source change handling | **Partial**: digest-compared uploads; event-driven refresh unapplied ([e](kge.md#k4-3)) | **Partial**: scheduled crawls and query-history mining; no event-driven BigQuery detection ([e](atlan.md#a4-3)) | **Yes**: crawls plus real-time search ([e](glean.md#g4-3)) |
| 4.4 | Evidence retrieval | **Yes**: tiered citations from readable, certified chunks ([e](kge.md#k4-4)) | **Partial**: metadata over MCP; passages only from Preview knowledge sources ([e](atlan.md#a4-4)) | **Yes**: permission-filtered document citations ([e](glean.md#g4-4)) |
| 4.5 | Reusable APIs and MCP | **Yes**: REST, ten MCP mounts, OpenAPI ([e](kge.md#k4-5)) | **Yes**: REST, SDKs, hosted MCP GA on all tenants ([e](atlan.md#a4-5)) | **Yes**: APIs, SDKs, remote MCP server ([e](glean.md#g4-5)) |

### 5. Governance

| Id | Feature | FDE KGE on GCP | Atlan-led | Glean-led |
|---:|---|---|---|---|
| 5.1 | Caller identity propagation | **Partial**: KGE identity reaches every check; Entra or Google identity does not reach BigQuery ([e](kge.md#k5-1)) | **Partial**: per-user for metadata; shared credential for data by default ([e](atlan.md#a5-1)) | **Yes**: Entra for SharePoint, Google OAuth for BigQuery ([e](glean.md#g5-1)) |
| 5.2 | Row and column permissions | **Partial**: unit access and restricted columns; no per-user row filter ([e](kge.md#k5-2)) | **Partial**: column masking inside Atlan only; no row filter ([e](atlan.md#a5-2)) | **Via integration**: BigQuery or Looker policies under the user ([e](glean.md#g5-2)) |
| 5.3 | Document and citation permissions | **Partial**: by pack unit, purpose and tier; SharePoint permissions not mirrored ([e](kge.md#k5-3)) | **Preview**: one shared credential per knowledge source ([e](atlan.md#a5-3)) | **Yes**: SharePoint permissions enforced at query time ([e](glean.md#g5-3)) |
| 5.4 | Privacy | **Yes**: PII detection and masking before embedding ([e](kge.md#k5-4)) | **Partial**: tag propagation; PII detection sources conflict ([e](atlan.md#a5-4)) | **Partial**: Protect+ add-on scanning; no redaction before embedding found ([e](glean.md#g5-4)) |
| 5.5 | Auditability | **Yes**: role audit, run trace, sealed receipts ([e](kge.md#k5-5)) | **Partial**: asset and sign-in audit; agent traces elsewhere ([e](atlan.md#a5-5)) | **Partial**: admin actions only; no per-answer record documented ([e](glean.md#g5-5)) |

### 6. User workflows

| Id | Feature | FDE KGE on GCP | Atlan-led | Glean-led |
|---:|---|---|---|---|
| 6.1 | Analyst chat | **Yes**: Cerebro and Context Ask ([e](kge.md#k6-1)) | **Partial**: chat over the catalogue; figures from another engine ([e](atlan.md#a6-1)) | **Yes**: assistant with live BigQuery queries ([e](glean.md#g6-1)) |
| 6.2 | Discovery | **Yes**: the pack's own catalogue only ([e](kge.md#k6-2)) | **Yes**: catalogue search and marketplace ([e](atlan.md#a6-2)) | **Yes**: enterprise search over documents and people ([e](glean.md#g6-2)) |
| 6.3 | Stewardship | **Yes**: steward queue, certify, sign-off ([e](kge.md#k6-3)) | **Yes**: governance workflows, UI changes only ([e](atlan.md#a6-3)) | **Partial**: document verification and agent approval ([e](glean.md#g6-3)) |
| 6.4 | Knowledge engineering | **Yes**: onboarding drafts, checks, plan and trace ([e](kge.md#k6-4)) | **Partial**: Context Engineering Studio authoring; tracing in Trident, stage not found ([e](atlan.md#a6-4)) | **Partial**: Agent Builder; no semantic authoring ([e](glean.md#g6-4)) |
| 6.5 | Role-specific experiences | **Yes**: four roles from the pack ([e](kge.md#k6-5)) | **Yes**: personas, purposes, domains ([e](atlan.md#a6-5)) | **Yes**: personalisation from Knowledge Graph signals ([e](glean.md#g6-5)) |

### 7. Governed answer quality

| Id | Feature | FDE KGE on GCP | Atlan-led | Glean-led |
|---:|---|---|---|---|
| 7.1 | Certified figures and definitions | **Yes**: Certified label on compiled figures ([e](kge.md#k7-1)) | **Partial**: certified definitions; figures from another engine ([e](atlan.md#a7-1)) | **Via integration**: certified figures need Looker or similar ([e](glean.md#g7-1)) |
| 7.2 | Ambiguity clarification | **Partial**: implemented; 0 of 40 rewordings clarified live ([e](kge.md#k7-2)) | **Unverified**: not documented ([e](atlan.md#a7-2)) | **Unverified**: not documented ([e](glean.md#g7-2)) |
| 7.3 | Comparisons and breakdowns | **Partial**: certified for rules-read shapes; model path less reliable ([e](kge.md#k7-3)) | **Via integration**: computed by the engine ([e](atlan.md#a7-3)) | **Via integration**: computed by BigQuery or Looker ([e](glean.md#g7-3)) |
| 7.4 | SQL and citations shown | **Yes**: certified SQL and tiered citations ([e](kge.md#k7-4)) | **Via integration**: SQL from the engine ([e](atlan.md#a7-4)) | **Yes**: BigQuery SQL and citations shown ([e](glean.md#g7-4)) |
| 7.5 | Refusal for unsupported requests | **Yes**: blocked, refused or abstained, with no leakage ([e](kge.md#k7-5)) | **Unverified**: not documented ([e](atlan.md#a7-5)) | **Unverified**: permission errors only ([e](glean.md#g7-5)) |

### 8. Evaluation and change

| Id | Feature | FDE KGE on GCP | Atlan-led | Glean-led |
|---:|---|---|---|---|
| 8.1 | Candidate evaluation | **Yes**: margin gate on every candidate ([e](kge.md#k8-1)) | **Unverified**: Trident evals, stage not found ([e](atlan.md#a8-1)) | **Preview**: agent evals, private beta ([e](glean.md#g8-1)) |
| 8.2 | Business and steward approval | **Yes**: accept, certify, sign off ([e](kge.md#k8-2)) | **Partial**: approval workflows fire only for changes made in the UI ([e](atlan.md#a8-2)) | **Partial**: agent publish approval only ([e](glean.md#g8-2)) |
| 8.3 | Golden and held-out regression checks | **Yes**: golden, held-out and parity sets ([e](kge.md#k8-3)) | **Unverified**: no held-out sets or gate documented ([e](atlan.md#a8-3)) | **Preview**: evaluation sets in private beta; no gate ([e](glean.md#g8-3)) |
| 8.4 | Release and rollback | **Partial**: two-release ledger; live rollback not yet observed, stand-in only ([e](kge.md#k8-4)) | **Unverified**: rollback vendor-claimed ([e](atlan.md#a8-4)) | **Partial**: agent versions and rollback only ([e](glean.md#g8-4)) |
| 8.5 | Feedback and improvement | **Partial**: feedback captured, not used by improvement ([e](kge.md#k8-5)) | **Unverified**: improvement through Trident, stage not found ([e](atlan.md#a8-5)) | **Yes**: feedback API and insights ([e](glean.md#g8-5)) |

### 9. Scale and reliability

| Id | Feature | FDE KGE on GCP | Atlan-led | Glean-led |
|---:|---|---|---|---|
| 9.1 | Answer latency | **Partial**: agent-reported medians, no agreed threshold ([e](kge.md#k9-1)) | **Unverified**: none published ([e](atlan.md#a9-1)) | **Unverified**: component claims only ([e](glean.md#g9-1)) |
| 9.2 | Concurrency | **Partial**: configured limits; no interactive load test ([e](kge.md#k9-2)) | **Partial**: published per-user and API limits ([e](atlan.md#a9-2)) | **Unverified**: none published ([e](glean.md#g9-2)) |
| 9.3 | Graph and retrieval scale | **Partial**: about 4,000 node rows on the pilot ([e](kge.md#k9-3)) | **Unverified**: vendor claim, no benchmark ([e](atlan.md#a9-3)) | **Unverified**: vendor claim, no benchmark ([e](glean.md#g9-3)) |
| 9.4 | Onboarding-to-release time | **Partial**: 105 min observed, over the 10-minute target ([e](kge.md#k9-4)) | **Unverified**: vendor timelines only ([e](atlan.md#a9-4)) | **Unverified**: none published ([e](glean.md#g9-4)) |
| 9.5 | Monitoring and recovery | **Partial**: uptime and budget alerts; no SLOs ([e](kge.md#k9-5)) | **Partial**: vendor-operated; no public SLA ([e](atlan.md#a9-5)) | **Partial**: vendor-operated; no public SLA ([e](glean.md#g9-5)) |

### 10. Cost and ownership

| Id | Feature | FDE KGE on GCP | Atlan-led | Glean-led |
|---:|---|---|---|---|
| 10.1 | Three-year cost | **Unverified**: no measured run cost or labour figure ([e](kge.md#k10-1)) | **Unverified**: third-party prices only ([e](atlan.md#a10-1)) | **Unverified**: third-party prices only ([e](glean.md#g10-1)) |
| 10.2 | Time to production | **Unverified**: pilot only; PROD unapplied ([e](kge.md#k10-2)) | **Unverified**: vendor timelines only ([e](atlan.md#a10-2)) | **Unverified**: none published ([e](glean.md#g10-2)) |
| 10.3 | Ongoing ownership | **Partial**: the team keeps everything ([e](kge.md#k10-3)) | **Partial**: Atlan runs the platform; the client runs the rest of the stack ([e](atlan.md#a10-3)) | **Partial**: Glean runs the platform; the client keeps the semantic layer, warehouse and identity ([e](glean.md#g10-3)) |
| 10.4 | Vendor maturity and support | **No**: no vendor, SLA or certifications ([e](kge.md#k10-4)) | **Yes**: funded, certified, vendor-reported analyst standing ([e](atlan.md#a10-4)) | **Yes**: funded, certified ([e](glean.md#g10-4)) |
| 10.5 | Export and exit terms | **Partial**: data in the client's project; no Ossie export ([e](kge.md#k10-5)) | **Partial**: APIs, Iceberg tables, Ossie export; terms to verify ([e](atlan.md#a10-5)) | **Partial**: agents and Answers export; index and graph do not ([e](glean.md#g10-5)) |

## Lifecycle summary

Nine dimensions, per stack: who does it, the effort and time, and the cost. Figures are planning estimates with their basis, or measured figures with their source; where there is no basis the cell says "needs quote" or "needs proof of concept" and gives no number. The bases are in [Basis of the estimates](#basis-of-the-estimates).

### Who does it

| Dimension | FDE KGE on GCP | Atlan-led | Glean-led |
|---|---|---|---|
| Platform | The FDE team builds and keeps the code, Terraform and kit | Atlan runs the tenant; the client adds a calculation layer and an answering agent | Glean runs the platform; the client adds a semantic layer such as Looker |
| Provisioning | The client's platform team applies the kit in its own project | Atlan provisions the tenant; the client sets up Private Service Connect and any Self-Deployed Runtime | Glean deploys, in its tenant or the client's project |
| Integration | The client's pipelines load BigQuery; documents are uploaded or copied from SharePoint by a flow the client runs | Connectors configured by the client; the calculation layer and agent built and wired by the client or an integrator | Connectors configured by the client; the semantic layer wired in as a tool |
| Use-case onboarding | Knowledge engineer drafts a unit; business accepts, steward certifies | Atlan Context Agents draft; stewards certify in Atlan; the engine's model is built separately | Semantic layer authors model the metrics; Glean agents are built per department |
| Adoption | Analysts in Cerebro; agents through MCP | Data teams in Atlan; analysts in the answering agent | Every employee in Glean search and assistant |
| Maintenance | The FDE team: code, dependencies, model changes, evaluation | Atlan for the platform; the client for the engine, agent and evaluation | Glean for the platform; the client for the semantic layer and its tests |
| Scaling | The client's GCP quotas, operated by the kit's owner | Atlan for the tenant; the client for the engine | Glean for the platform; BigQuery and Looker for queries |
| Support | The FDE team; no SLA | Atlan support; SLA not public | Glean support; SLA not public |
| Exit | Data and packs stay in the client's project; the code licence is a pilot licence | APIs, Iceberg tables and Ossie files; terms to verify | Agents and Answers export; the index does not |

### Effort and time

| Dimension | FDE KGE on GCP | Atlan-led | Glean-led |
|---|---|---|---|
| Platform | Measured: 246 kit tags at `d839b98`, from 17 Oct to 2 Dec 2026, by one maintainer and agents; sustaining effort needs proof of concept | Needs proof of concept | Needs proof of concept |
| Provisioning | Observed: the pilot was applied from kit 0.5.0 (#69); elapsed time not recorded, so needs proof of concept for a client project | Needs proof of concept | Needs quote |
| Integration | SharePoint copy flow and IdP sign-in not built: planning estimates in the [recommendation](recommendation.md#what-kge-does-next) | Calculation layer and answering agent on GCP: needs proof of concept | Looker semantic layer and tool wiring: needs proof of concept |
| Use-case onboarding | Observed: 105 min per pack change end to end (0.14.71), then roughly halved (owner report, 0.14.80) | Vendor-claimed: a 2-week context bootstrap; needs proof of concept | Needs proof of concept |
| Adoption | Needs proof of concept | Needs proof of concept | Needs proof of concept |
| Maintenance | Needs proof of concept | Needs proof of concept | Needs proof of concept |
| Scaling | Observed: evaluation throughput flat beyond 8 threads (#763); interactive load untested | Needs proof of concept | Needs proof of concept |
| Support | Not applicable: no support organisation | Needs quote | Needs quote |
| Exit | Measured: every GCP service listed with its port and rework ([exit effort](kge.md#gcp-services-in-use-and-exit-effort)) | Needs quote | Needs quote |

### Cost

| Dimension | FDE KGE on GCP | Atlan-led | Glean-led |
|---|---|---|---|
| Platform | No licence fee; engineering labour needs proof of concept | Planning estimate, licence only: $90,234 – $533,541 over three years | Planning estimate, licence only: $90,720 – $627,795 over three years |
| Provisioning | Needs proof of concept | Needs quote | Needs quote |
| Integration | Planning estimates per step in the [recommendation](recommendation.md#what-kge-does-next) | Calculation layer, agent and services: needs quote | Looker or another semantic layer, and services: needs quote |
| Use-case onboarding | Needs proof of concept | Needs quote | Needs quote |
| Adoption | No per-user fee | Per active user; needs quote | Per seat; needs quote |
| Maintenance | Needs proof of concept | Included in the licence for the platform; the rest needs quote | Included in the licence for the platform; the rest needs quote |
| Scaling | GCP consumption: needs proof of concept (no measured bill) | Needs quote | Customer Hosted adds GCP infrastructure, varying by region: needs quote |
| Support | Not applicable | Needs quote | Needs quote |
| Exit | Needs proof of concept | Needs quote | Needs quote |

### Basis of the estimates

| Figure | Basis | Label |
|---|---|---|
| Atlan licence, $90,234 – $533,541 over three years | Vendr's page, opened at source on 4 Dec 2026: purchase range, $30,078 to $177,847 a year across 44 purchases, times three years ([A40](atlan.md#sources)); the median, $50,420 a year, gives $151,260 | Planning estimate; licence only; not a quote |
| Glean licence, $90,720 – $627,795 over three years | Vendr's page, opened at source on 4 Dec 2026: purchase range, $30,240 to $209,265 a year across 175 purchases, times three years ([G34](glean.md#sources)); the median, $99,080 a year, gives $297,240. Sacra's typical initial contract, $100,000 to $500,000 a year, is higher at the top | Planning estimate; licence only; not a quote |
| KGE onboarding time | #729 and #737, agent-reported and unverified ([performance](kge.md#onboarding-and-release-timing)) | Observed in a run |
| KGE change rate | 246 `kge-kit-v*` tags reachable from `d839b98` ([commercial facts](kge.md#commercial-facts)) | Measured |
