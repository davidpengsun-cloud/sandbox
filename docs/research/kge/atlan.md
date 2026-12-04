# Atlan evidence

Supporting evidence for the [comparison](comparison.md): the Atlan-led column of the fifty rows, with dated public sources, the Atlan-led stack layer by layer, and the open gaps.

| | |
|---|---|
| Sources | Public pages only, listed in [Sources](#sources) |
| Retrieved | 4 Dec 2026, for every source |
| Re-read at source | 4 Dec 2026, from `docs.atlan.com`, `atlan.com`, `techcrunch.com`, `vendr.com` and `ossie.apache.org` |
| Starting point | The Dec 3 research (issue #771, owner comment of 2026-12-03) and a first pass of search-engine excerpts on 4 Dec 2026 |

## How to read this file

- **How the pages were read.** Each page marked "Read at source" was downloaded on 4 Dec 2026 with `curl` through this session's network proxy, answered HTTP 200, and was searched for the text cited. WebFetch could not resolve these hosts from this session and was not used; no web-fetch agent was used. Search-engine excerpts appear only where a row says "(excerpt), to verify". The figures that differ from the first pass (Vendr's purchase counts, ranges and medians) are the pages' figures on 4 Dec 2026; the first pass had read older search-engine snapshots and a third-party write-up.
- **Read at source** means the page itself was opened on 4 Dec 2026 and says what is cited. **Corrected** means the page contradicted the first pass and the claim was changed. **(excerpt), to verify** means the page could not be read in full, and the claim rests on a search-engine excerpt or an earlier pass.
- **Vendor-claimed** means Atlan says it and nothing independent confirms it. **Vendor-reported** analyst standing means the analyst report itself was not read.
- Release stages use Atlan's own terms. Its [feature maturity matrix](https://docs.atlan.com/get-started/references/feature-maturity-matrix) calls itself "the single source of truth for Atlan feature availability" and says: "Never treat a preview or roadmap row as shipped." This file follows that rule.
- Customers are described generically, from the first pass's excerpts of Atlan's customer pages ((excerpt), to verify). Atlan publishes many logos, among them technology, retail, manufacturing, healthcare and public-sector organisations and several financial-services firms (banks, an insurer, asset managers, a payments network and an exchange). None was independently confirmed.

## What the re-read settled

| Question from the first pass | Settled at source | Source |
|---|---|---|
| Hosted MCP server: Private preview, or on every tenant? | **GA**, "available to all tenants; admins control access in Labs; OAuth 2.0 + API key" (matrix row dated 2026-11-05). The setup page agrees: "hosted by Atlan and available to all tenants" | A1, A2 |
| Context Engineering Studio stage | **GA** in the matrix (2026-09-09), "not self-serve: enablement goes through your Atlan account team", behind a Labs toggle. Deploys to Snowflake Cortex Analyst and Databricks only | A1, A23, A24 |
| GCS storage on GCP tenants | **Yes, today**: the Metadata Lakehouse uses an Atlan-managed bucket, "GCP tenants → Google Cloud Storage (GCS)", in Atlan's GCP account. The FAQ that listed it as roadmap now returns 404 | A6, A7 |
| Customer-managed keys | Confirmed: Private preview, "for AWS-hosted tenants"; "CMK doesn't work for Azure-hosted or GCP-hosted tenants"; covers stored secrets such as connection credentials | A9 |
| Model providers behind Atlan AI | **Corrected**: Anthropic (Claude, accessed through Microsoft Azure), OpenAI and open-source models hosted by Atlan. Gemini is not listed. Customer-selectable LLM endpoints are **Roadmap** | A8, A1 |
| Vector retrieval | **Corrected** from Unverified: TurboPuffer is the vector store for semantic search over metadata, one CMEK-encrypted namespace per tenant; embeddings by Cloudflare Workers AI; "only metadata is embedded" | A5, A8 |
| Document access in knowledge sources | **Corrected**: a connected source's access boundary is one read-only credential per connection, for every agent in the workspace; "no end user is asked to sign in to a source". Only knowledge files already inside Atlan follow folder permissions | A17 |
| Answer evaluation | **Corrected**: Context Engineering Studio builds and deploys the semantic model; testing agents on real questions is in Atlan Trident, a separate product set up separately. Trident's release stage was not found | A25 |
| Conversational AI stage | **Corrected** to GA: listed among the GA core catalogue primitives, and available by default in the new UI | A1, A27 |
| Attribution of MCP calls | **Corrected**: with OAuth "each person signs in with their own Atlan account, so tools run with their own permissions and their actions are attributed to them" | A2 |
| ISO 42001 | **Corrected** to confirmed: Atlan's compliance page lists ISO/IEC 42001:2023 as certified, with ISO 27001, ISO 27701 and SOC 2 Type II | A33 |
| Third-party price | **Corrected**: Vendr's median is $50,420 a year from 44 purchases, range $30,078 to $177,847 | A40 |
| Unstructured-source ingestion | New: the matrix lists unstructured-source ingestion (PDF, Confluence, SharePoint, knowledge folders) as "Roadmap / experimental", while the knowledge-sources page lists SharePoint as available in Private Preview | A1, A17 |

## The target client profile

| Profile point | What Atlan documents | Source | Read |
|---|---|---|---|
| SharePoint documents | A SharePoint **knowledge source** (Private Preview): agents read document libraries live at run time, through Microsoft Graph (an Entra app with `Sites.Selected`, a grant per site) or OneLake shortcuts. Nothing is indexed as assets. Citations link back to the SharePoint file on the Graph route only | A17, A18 | Read at source |
| SharePoint permissions | Not mirrored per user: the connection's one read-only credential is the boundary for every agent | A17 | Read at source |
| On-premises structured sources | Metadata only: the metadata-extractor tool for on-premises databases ("no direct connection required"), or the Self-Deployed Runtime (Docker Compose or Helm) that reaches VPC-locked and on-premises sources. Atlan does not move data into BigQuery | A19, A20, A5 | Read at source |
| BigQuery | Crawls projects, datasets, tables, views and columns with a service-account key or Workload Identity Federation; mines query history for lineage, two weeks back; Private Service Connect for a GCP-hosted tenant | A21, A22, A11 | Read at source |
| Entra ID and Google identity | SAML 2.0 SSO with Azure AD (Entra ID), Google and others; SCIM for Okta and Azure AD only. Data queried inside Atlan uses one shared connection credential unless bring-your-own-credentials is enabled | A12, A13 | Read at source |
| Deployment in the client's project | No: the tenant runs in Atlan's GCP account; only the Self-Deployed Runtime runs in the client's environment | A5, A6 | Read at source |

## Per-row evidence

The status vocabulary is the comparison's: Yes, Partial, Preview, Planned, Via integration, Unverified, No, N/A. Source ids refer to [Sources](#sources); every source was retrieved on 4 Dec 2026.

| Id | Status | Finding | Sources |
|---:|---|---|---|
| <a id="a1-1"></a>1.1 | No | The tenant runs in Atlan's cloud account; for GCP, GKE in Atlan's GCP account. The client hosts only the optional Self-Deployed Runtime | A5, A6, A20 |
| <a id="a1-2"></a>1.2 | Yes | "Cloud-first, single-tenant SaaS": each tenant has its own compute and storage, isolated within Kubernetes | A5 |
| <a id="a1-3"></a>1.3 | Partial | AWS, Azure and GCP hosting; tenant data "processed and stored in the region closest to the tenant (the United States, EU, or APAC)". No public list of GCP regions was found; the first pass's US-only GCP regions are (excerpt), to verify | A5, A8, A10 |
| <a id="a1-4"></a>1.4 | Partial | Private Service Connect to BigQuery: Atlan creates the endpoint in its own VPC, and the client's side is IAM and, where it runs one, its VPC Service Controls perimeter. The UI and MCP are SaaS endpoints; the tenant does not join the client's perimeter | A11, A10 |
| <a id="a1-5"></a>1.5 | Partial | SAML SSO with Entra ID, Google and others, and SCIM for Okta and Entra ID. Customer-managed keys are Private preview, AWS tenants only, not GCP, and cover stored secrets | A12, A9 |
| <a id="a2-1"></a>2.1 | Via integration | Atlan is not a warehouse; it crawls BigQuery metadata, and the client keeps BigQuery for data and computation | A21 |
| <a id="a2-2"></a>2.2 | Partial | A vendor-managed metadata graph: an Apache Atlas metastore on Cassandra and Elasticsearch, plus an Iceberg lakehouse. Not documented as a client domain graph with a query language | A5, A6 |
| <a id="a2-3"></a>2.3 | Partial | TurboPuffer vector and full-text search over metadata and user-directory records only; "Atlan doesn't embed the data held in your source systems" | A5, A8 |
| <a id="a2-4"></a>2.4 | Partial | One Atlan-managed bucket per tenant (GCS for GCP tenants), encrypted with the storage service's default encryption; not the client's bucket | A6 |
| <a id="a2-5"></a>2.5 | Partial | An Atlan-run gateway routes to Anthropic (through Azure), OpenAI and Atlan-hosted open-source models; customer-selectable LLM endpoints are Roadmap | A8, A1 |
| <a id="a3-1"></a>3.1 | Yes | Glossary terms with certificates (draft, verified, deprecated), owners and categories are GA core primitives. Synonym relations were not confirmed | A1 |
| <a id="a3-2"></a>3.2 | Via integration | Derived metrics live in Context Engineering Studio repositories; they execute only once deployed to Snowflake Cortex Analyst or Databricks, or rendered to dbt MetricFlow or Ossie for another engine. No BigQuery or Looker target | A24, A26 |
| <a id="a3-3"></a>3.3 | Partial | Repositories hold dimensions and time dimensions; what a fiscal quarter means goes into custom instructions written as text. As-reported against current values is not documented | A26 |
| <a id="a3-4"></a>3.4 | Partial | Repositories hold relationships ("how tables join"), deployed to Snowflake or Databricks only; on GCP they travel as an Ossie or MetricFlow file | A26, A24 |
| <a id="a3-5"></a>3.5 | Partial | A repository references its linked assets and is regenerated when they change; an Activity tab shows upstream changes. Versioning, diff, rollback and promotion appear only on a marketing page: (excerpt), to verify | A25, A26, A42 |
| <a id="a4-1"></a>4.1 | Yes | BigQuery crawler and miner, on-premises database metadata through the extractor, the Self-Deployed Runtime for private sources. The marketing count of 108 connectors is (excerpt), to verify: the page renders it in the browser | A21, A22, A19, A20, A34 |
| <a id="a4-2"></a>4.2 | Preview | SharePoint, GitHub, Confluence (through Rovo MCP) and custom MCP servers as knowledge sources, Private Preview, read at run time and not indexed. The matrix lists unstructured-source ingestion as Roadmap | A17, A18, A1 |
| <a id="a4-3"></a>4.3 | Partial | Scheduled crawls with incremental updates, the BigQuery miner's two-week lookback, tag propagation through lineage; OpenLineage intake and lakehouse freshness are (excerpt), to verify. Event-driven change detection on BigQuery was not found | A22, A28, A34 |
| <a id="a4-4"></a>4.4 | Partial | MCP returns asset metadata, definitions and lineage. Document passages only through Private Preview knowledge sources, with citations to the SharePoint file on the Graph route | A4, A18 |
| <a id="a4-5"></a>4.5 | Yes | REST API and SDKs (GA); the hosted MCP server is GA on all tenants with OAuth or API key, 41 tools in nine categories, write tools proposing a change for approval first | A1, A2, A4 |
| <a id="a5-1"></a>5.1 | Partial | MCP OAuth runs each call as the signed-in user against Atlan's metadata permissions. Data queried in Atlan uses a shared credential by default; per-user credentials are opt-in (BigQuery through SSO credentials: (excerpt), to verify). An external agent's warehouse access is outside Atlan | A3, A13, A14 |
| <a id="a5-2"></a>5.2 | Partial | Data policies mask columns (first four, last four, hash, redact) inside Atlan's own query and preview. The matrix notes "Atlan doesn't enforce dynamic masking at query time"; no row filter was found; BigQuery policies stay native | A15, A1 |
| <a id="a5-3"></a>5.3 | Preview | Knowledge sources (Private Preview) are read through one shared credential per connection; SharePoint permissions are not applied per user | A17 |
| <a id="a5-4"></a>5.4 | Partial | Tag propagation through hierarchy and lineage, off by default; combined with purposes it protects downstream copies. Automatic PII detection: the sources conflict, (excerpt), to verify | A28, A43 |
| <a id="a5-5"></a>5.5 | Partial | Four audit surfaces: asset audit search, authentication event streaming, workflow run history and tenant log export. Prompts and traces need an LLM observability tool or Atlan Trident | A29, A30 |
| <a id="a6-1"></a>6.1 | Partial | Conversational AI (GA) over the catalogue, lineage and glossary. It is not a governed-figure engine; talk-to-data runs on Cortex Analyst, Genie or a custom agent | A1, A27, A37 |
| <a id="a6-2"></a>6.2 | Yes | Catalogue search and browse, data products and marketplace (GA) | A1 |
| <a id="a6-3"></a>6.3 | Yes | Governance workflows with templates and approvals; they fire only for changes made in the Atlan UI, not through API, bulk upload or import | A16 |
| <a id="a6-4"></a>6.4 | Partial | Context Engineering Studio (GA, by account-team enablement) and Context Agents Studio enrichment agents (GA) for authoring; tracing agent answers is in Atlan Trident, stage not found | A1, A23, A25 |
| <a id="a6-5"></a>6.5 | Yes | Personas, purposes and domains shape access and landing pages; admins set custom AI instructions | A1, A15 |
| <a id="a7-1"></a>7.1 | Partial | Certified definitions: yes. Certified figures need an external execution engine | A1, A37 |
| <a id="a7-2"></a>7.2 | Unverified | No clarification behaviour documented; repository instructions may say "when to escalate rather than answer" as text | A26 |
| <a id="a7-3"></a>7.3 | Via integration | Computed by Cortex Analyst, Genie, the warehouse or a custom engine, not by Atlan | A24, A37 |
| <a id="a7-4"></a>7.4 | Via integration | Atlan links the assets and definitions used; the SQL that ran comes from the executing engine. MCP can run SQL against a connection, outside a governed definition | A2, A37 |
| <a id="a7-5"></a>7.5 | Unverified | Not documented | — |
| <a id="a8-1"></a>8.1 | Unverified | Evaluation of talk-to-data agents is in Atlan Trident's Metric Studio and evals, set up separately; Trident's release stage was not found | A25 |
| <a id="a8-2"></a>8.2 | Partial | No-code approval workflows (GA), which fire only for changes made in the Atlan UI; API, bulk upload and import bypass them | A16, A1 |
| <a id="a8-3"></a>8.3 | Unverified | Evals in Atlan Trident (vendor-described); held-out sets and release gating are not documented | A25 |
| <a id="a8-4"></a>8.4 | Unverified | Rollback and promotion are vendor-claimed on a marketing page; the documentation describes regeneration only | A26, A42 |
| <a id="a8-5"></a>8.5 | Unverified | Fixes are made on the linked asset and pulled in by regenerating; improvement from traces is Trident's, stage not found | A25 |
| <a id="a9-1"></a>9.1 | Unverified | No answer latency published; "relationships are traversable at depth in under 100ms" is a vendor claim with no workload | A35 |
| <a id="a9-2"></a>9.2 | Partial | Insights: 8 concurrent queries per user, "benchmarked to perform optimally with up to 200 users querying simultaneously", 50 concurrent scheduled queries; a 400-requests-a-minute API limit | A32, A31 |
| <a id="a9-3"></a>9.3 | Unverified | "Millions-to-billions of assets", not "guaranteed to be always fast or available"; no benchmark | A31 |
| <a id="a9-4"></a>9.4 | Unverified | Vendor-claimed: Context Agents bootstrap context "in 2 weeks vs. 1+ year manually"; no release-cycle figure | A36 |
| <a id="a9-5"></a>9.5 | Partial | Atlan operates the SaaS; tenant log export to the client's bucket. SLA, RPO and RTO are not public | A29 |
| <a id="a10-1"></a>10.1 | Unverified | No list price. Vendr: median $50,420 a year, range $30,078 to $177,847 (44 purchases). The calculation layer and services are extra | A40 |
| <a id="a10-2"></a>10.2 | Unverified | Vendor timelines only; governed figures on GCP also need a calculation layer and an answering agent | A36 |
| <a id="a10-3"></a>10.3 | Partial | Atlan operates the platform; the client owns connector set-up, the Self-Deployed Runtime, the calculation layer, the answering agent, evaluation content and warehouse policies | A5, A20 |
| <a id="a10-4"></a>10.4 | Yes | More than $206 million raised, Series C of $105 million at a $750 million valuation (May 2024); ISO 27001, ISO 27701, ISO 42001 and SOC 2 Type II; Gartner Leader placements vendor-reported | A38, A39, A33, A45 |
| <a id="a10-5"></a>10.5 | Partial | REST API and SDKs, Iceberg lakehouse tables, an Ossie export checked with the Ossie project's validator (commit 89e2e17). Data processing agreement terms on return or deletion: (excerpt), to verify; the MSA exit window is not public | A6, A24, A41 |

## Atlan-led stack, layer by layer

What a client assembles for governed answers on GCP with Atlan at the centre. Vendor-provided capability is kept apart from assembly work.

| Layer | Included with Atlan | Client keeps | Needs integration or custom work |
|---|---|---|---|
| Cloud foundation | The tenant on GKE and GCS in Atlan's GCP account; upgrades and operation | The client's GCP organisation and projects, IAM, VPC Service Controls perimeter, KMS (Atlan's CMK is not available on GCP) | Private Service Connect to BigQuery; the Self-Deployed Runtime in the client's network for on-premises sources; a decision on a SaaS tenant outside the client's perimeter |
| Data and AI services | Atlan's AI gateway for Atlan AI features (Anthropic through Azure, OpenAI, Atlan-hosted open models) | BigQuery data, computation and native row and column policies; Vertex AI for the answering agent; the pipelines that bring on-premises data into BigQuery | Approval of the model providers behind Atlan AI |
| Context: structured | Catalogue, glossary, lineage from the BigQuery miner (Looker, dbt and OpenLineage connectors: (excerpt), to verify); Context Agents; Context Engineering Studio; MCP (41 tools); the Metadata Lakehouse | — | On-premises metadata through the extractor or the Self-Deployed Runtime |
| Context: documents | Knowledge sources, Private Preview: SharePoint read live through Graph or OneLake | SharePoint and its permissions | Per-user SharePoint permissions for citations are not provided; a document index with permission mirroring is not provided |
| Calculation | **Not included.** Studio deploys only to Snowflake and Databricks | The choice of calculation layer | One of: the dbt Semantic Layer from the MetricFlow render, Looker, or a custom governed-execution service (such as FDE KGE) reading Atlan over MCP or Ossie; calendars, as-reported logic and refusal rules |
| Product | Catalogue UI, conversational AI, governance workflows | The analyst-facing answer product | An answering agent (Gemini Enterprise, Looker conversational analytics or a custom agent) calling Atlan MCP for context and the calculation layer for figures; clarification, citations and refusal built into it |
| Operations | Governance workflows (GA), asset audit, tenant log export; Atlan Trident evaluations (stage not found) | Golden and held-out answer suites, the release gate, BigQuery audit logs, incident response for the agent and calculation layer | One record of who asked, what ran and what was shown, joining Atlan audit, BigQuery audit logs and agent traces |

On GCP, Atlan replaces the catalogue, connector, lineage and stewardship layers and supplies context over MCP. It does not supply governed calculation, an answer product with figures, an answer-level release gate, or per-user document permissions for SharePoint. An Atlan-led governed-answer stack on GCP is therefore at least three products: Atlan, a calculation layer, and an answering agent.

## Open gaps

1. Atlan's list of GCP tenant regions, and whether an EU GCP region exists.
2. Whether the tenant can sit inside a client's VPC Service Controls perimeter, and when CMK reaches GCP tenants.
3. Row-level policies, and any write-back of policies or tags to BigQuery.
4. SKOS, FIBO and ontology import; synonym relations; as-reported semantics.
5. Atlan Trident's release stage, its evaluation gate, and versioned rollback of a repository.
6. Per-user SharePoint permissions for knowledge sources, and a date for general availability.
7. An answer latency or graph benchmark with a stated workload (the under-100 ms figure is a vendor claim).
8. A price quote, the MSA exit terms, SLA, RPO and RTO.

## Sources

All retrieved 4 Dec 2026. "Read" says how the page was read on that date.

| Id | Source | Published or updated | Read |
|---|---|---|---|
| A1 | [Feature maturity matrix](https://docs.atlan.com/get-started/references/feature-maturity-matrix) | Rows dated 2026-07-08 to 2026-11-05 | Read at source |
| A2 | [Set up Atlan MCP](https://docs.atlan.com/product/capabilities/atlan-ai/how-tos/remote-mcp-overview) | Undated | Read at source |
| A3 | [Atlan MCP security](https://docs.atlan.com/product/capabilities/atlan-ai/references/mcp-security) | Undated | Read at source |
| A4 | [Atlan MCP tools](https://docs.atlan.com/product/capabilities/atlan-ai/references/mcp-tools) | Updated 1 Dec 2026 | Read at source |
| A5 | [Atlan architecture](https://docs.atlan.com/platform/references/atlan-architecture) | Undated | Read at source |
| A6 | [Lakehouse architecture](https://docs.atlan.com/platform/lakehouse/concepts/architecture) | Undated | Read at source |
| A7 | [Lakehouse FAQ](https://docs.atlan.com/platform/lakehouse/faq/comprehensive-faq) | — | Returns 404; its earlier roadmap claim is withdrawn |
| A8 | [Atlan AI security](https://docs.atlan.com/product/capabilities/atlan-ai/concepts/security) | Undated | Read at source |
| A9 | [Set up customer managed keys](https://docs.atlan.com/product/administration/how-tos/set-up-customer-managed-keys) | Undated | Read at source |
| A10 | [How Atlan and your systems connect](https://docs.atlan.com/platform/concepts/atlan-network-details) | Undated | Read at source |
| A11 | [Google Cloud private connectivity](https://docs.atlan.com/platform/concepts/private-connectivity/gcp-private-service-connect) | Undated | Read at source |
| A12 | [Set up single sign-on](https://docs.atlan.com/product/integrations/identity-management/sso) | Updated 10 Aug 2026 | Read at source |
| A13 | [Query without shared credentials](https://docs.atlan.com/product/capabilities/insights/how-tos/query-without-shared-credentials) | Undated | Read at source |
| A14 | [Authenticate SSO credentials to query data](https://docs.atlan.com/product/integrations/identity-management/sso/how-tos/authenticate-sso-credentials-to-query-data) | Undated | (excerpt), to verify |
| A15 | [Data policy](https://docs.atlan.com/product/capabilities/governance/access-control/data-policy) | Undated | Read at source |
| A16 | [Create governance workflows](https://docs.atlan.com/product/capabilities/governance/stewardship/how-tos/create-governance-workflows) | Undated | Read at source |
| A17 | [Knowledge sources](https://docs.atlan.com/apps/knowledge-sources) | Undated | Read at source |
| A18 | [Connect SharePoint as knowledge source](https://docs.atlan.com/apps/knowledge-sources/sharepoint) | Undated | Read at source |
| A19 | [On-premises databases](https://docs.atlan.com/llms/connectors/on-premises-databases/llms.txt) | Undated | Read at source |
| A20 | [Self-deployed runtime deployment options](https://docs.atlan.com/product/connections/self-deployed-runtime/concepts/deployment-options.md) | Undated | Read at source |
| A21 | [Set up Google BigQuery](https://docs.atlan.com/apps/connectors/data-warehouses/google-bigquery/how-tos/set-up-google-bigquery) | Undated | Read at source |
| A22 | [Mine Google BigQuery](https://docs.atlan.com/apps/connectors/data-warehouses/google-bigquery/how-tos/mine-google-bigquery) | Undated | Read at source |
| A23 | [Enable Context Engineering Studio](https://docs.atlan.com/product/capabilities/governance/context-engineering-studio/how-tos/get-started) | Undated | Read at source |
| A24 | [Portability targets](https://docs.atlan.com/product/capabilities/governance/context-engineering-studio/references/portability-targets) | Undated | Read at source |
| A25 | [What is Context Engineering Studio?](https://docs.atlan.com/llms/platform/context-engineering-studio/what-is-context-engineering-studio/llms.txt) | Undated | Read at source |
| A26 | [What's in a context repository](https://docs.atlan.com/llms/platform/context-engineering-studio/whats-in-a-context-repository/llms.txt) | Undated | Read at source |
| A27 | [Set up conversational AI](https://docs.atlan.com/product/capabilities/atlan-ai/how-tos/setup-conversational-ai) | Modified 13 Nov 2026 | Read at source |
| A28 | [Tag propagation](https://docs.atlan.com/product/integrations/automation/always-on/references/tag-propagation) | Undated | Read at source |
| A29 | [API audit usage](https://docs.atlan.com/platform/references/api-audit-usage) | Undated | Read at source |
| A30 | [Monitor your AI agents with Atlan](https://docs.atlan.com/agents/how-tos/monitor-your-ai-agents-with-atlan) | Undated | Read at source |
| A31 | [API limits and automation](https://docs.atlan.com/product/capabilities/build-apps/references/api-limits-and-automation) | Undated | Read at source |
| A32 | [Concurrent queries limit](https://docs.atlan.com/product/capabilities/insights/faq/concurrent-queries-limit) | Updated 4 Aug 2026 | Read at source |
| A33 | [Compliance standards and assessments](https://docs.atlan.com/platform/references/compliance-standards-and-assessments) | Undated | Read at source |
| A34 | [atlan.com connectors](https://atlan.com/connectors/) | Undated | Page read; the connector count renders in the browser, so the figure 108 is (excerpt), to verify |
| A35 | [Context Lakehouse](https://atlan.com/context-lakehouse/) | Undated | Read at source (vendor claim) |
| A36 | [Snowflake Summit 2026 announcements](https://atlan.com/snowflake-summit-2026-announcements/) | June 2026 | Read at source (vendor claim) |
| A37 | [Text-to-SQL for the enterprise](https://atlan.com/know/ai-agent/data-for-ai/text-to-sql-for-enterprise/) | Undated | Read at source: "Atlan does not generate SQL" |
| A38 | [Atlan raises $105M](https://atlan.com/atlan-raises-105m-funding/) | 8 May 2024 | Read at source |
| A39 | [TechCrunch, Series C](https://techcrunch.com/2024/05/08/atlan-scores-105m-for-data-control-plane-just-as-llms-increase-importance-of-data/) | 8 May 2024 | Read at source |
| A40 | [Vendr, Atlan pricing](https://www.vendr.com/marketplace/atlan) | Undated, 2026 | Read at source (third-party transaction data) |
| A41 | [Data Processing Agreement](https://atlan.com/data-processing-agreement/) | Undated | The page links a PDF that was not read: (excerpt), to verify |
| A42 | [What is ContextOps](https://atlan.com/know/ai-agent/context-engineering/what-is-contextops/) | Undated | (excerpt), to verify |
| A43 | [Automated PII classification](https://atlan.com/know/data-governance/automated-pii-classification/) | Undated | (excerpt), to verify |
| A44 | [Apache Ossie update](https://ossie.apache.org/updates/ossie-enters-apache-incubator/) | 10 Jul 2026 | Read at source |
| A45 | [Gartner Magic Quadrant claims](https://atlan.com/gartner-magic-quadrant-metadata-management-solutions-2025/) | 2025 | (excerpt), to verify; vendor-reported |
