# Glean evidence

Supporting evidence for the [comparison](comparison.md): the Glean-led column of the fifty rows, with dated public sources, the Glean-led stack layer by layer, and the open gaps.

| | |
|---|---|
| Sources | Public pages only, listed in [Sources](#sources) |
| Retrieved | 4 Dec 2026, for every source |
| Re-read at source | 4 Dec 2026, from `docs.glean.com`, `help.glean.com`, `www.glean.com`, `sacra.com`, `vendr.com` and `techcrunch.com`; GitHub pages were read directly in the first pass |
| Starting point | The Dec 3 research (issue #771, owner comment of 2026-12-03) and a first pass of search-engine excerpts on 4 Dec 2026 |

## How to read this file

- **How the pages were read.** Each page marked "Read at source" was downloaded on 4 Dec 2026 with `curl` through this session's network proxy, answered HTTP 200, and was searched for the text cited. WebFetch could not resolve these hosts from this session and was not used; no web-fetch agent was used. Search-engine excerpts appear only where a row says "(excerpt), to verify". The figures that differ from the first pass (Vendr's purchase counts, ranges and medians) are the pages' figures on 4 Dec 2026; the first pass had read older search-engine snapshots and a third-party write-up.
- **Read at source** means the page itself was opened on 4 Dec 2026 and says what is cited. **Corrected** means the page contradicted the first pass and the claim was changed. **(excerpt), to verify** means the page could not be read in full, and the claim rests on a search-engine excerpt.
- **Vendor-claimed** means Glean says it and nothing independent confirms it. **Company-reported** applies to revenue. **Estimate** marks third-party figures.
- Customers are described generically, from the first pass's excerpts of Glean's customer pages ((excerpt), to verify). Glean publishes stories from technology, retail and travel companies and from several financial-services firms (a bank, fintechs and a payments business); two financial-services firms' venture arms are among its investors. None was independently confirmed, and no public story describes governed figures over warehouse data.

## What the re-read settled

| Question from the first pass | Settled at source | Source |
|---|---|---|
| EU regions | **Settled: offered.** The validated EMEA list includes `europe-west1` (Belgium), `europe-west2` (London), `europe-west3` (Frankfurt), `europe-west4` (Netherlands) and `europe-central2` (Warsaw). In `europe-west4` Cloud Tasks runs in `europe-west1`; Cloud Scheduler falls back to `europe-west1` where a region lacks it. The default for Glean-hosted tenants is `us-central1` | G5 |
| Customer-managed encryption keys | **Not documented.** No CMEK or encryption-key page exists in Glean's documentation index; "BYOK" in Glean's documents means a customer key for an LLM provider. Stays Unverified | G7, G41 |
| Vertex AI with a customer key on a Glean-hosted tenant | **Corrected**: with a Customer Key, Google Vertex AI is available on GCP-based deployments, which "includes Glean Hosted and Customer Hosted on GCP" | G7 |
| Writes blocked on BigQuery | **Corrected**: Glean's Google Cloud tools page says write and DDL statements are blocked by the `bigquery.readonly` OAuth scope | G15 |
| Conversational Analytics tools | Confirmed: the Gemini tools that use Google's Conversational Analytics API are labelled Public Preview | G15 |
| BigQuery connector | New: BigQuery is "a tools-only connector"; Glean does not crawl or index BigQuery tables, and every request is a live query | G13 |
| Customer-hosted operation | Confirmed and refined: Glean deploys "as a managed service" in the client's GCP project and is "responsible for infrastructure and application management"; the client can apply VPC Service Controls and organisation policies; Glean keeps a maintenance service account that cannot be revoked | G1, G4 |
| Third-party price | **Corrected**: Vendr's median is $99,080 a year from 175 purchases, range $30,240 to $209,265 | G34 |
| Sacra estimate | Confirmed: "typical initial contract values ranging from $100K to $500K annually" for 500-plus-employee companies; Sacra also estimates revenue reached $300 million ARR in May 2026 | G33 |
| Certifications | Confirmed on Glean's security page: ISO 42001, HIPAA, TX-RAMP Level 2, SOC 2 Type II, ISO 27001, GDPR | G30 |
| Agent evaluations | Confirmed: built-in agent evals are "now in private beta" | G28 |
| Waldo latency | Confirmed as vendor-claimed: about 250 ms against about 3 s per LLM call, and about 50% lower end-to-end latency in Glean's harness | G29 |

## The target client profile

| Profile point | What Glean documents | Source | Read |
|---|---|---|---|
| SharePoint documents | A native SharePoint connector indexes sites, pages, document libraries, files and lists, with real-time search and read and write tools; "always scoped to each user's permissions" | G20 | Read at source |
| SharePoint permissions | Mirrored: the Microsoft 365 identity app syncs Entra users and groups (`User.Read.All`, `GroupMember.Read.All`); permissions are "identity-aware, enforced at query time" | G20, G21, G22 | Read at source |
| On-premises structured sources | No on-premises database connector was found. For private sources Glean runs a proxy VM and connects over Shared VPC, VPC peering, a standalone proxy or site-to-site VPN; the on-premises connectors listed are applications (for example Confluence and Jira Data Center). Data reaches BigQuery through the client's pipelines | G6 | Read at source |
| BigQuery | Live read-only queries through Google's BigQuery MCP server, natural language or SQL, under each user's Google identity; results cite the BigQuery resource used | G13, G14, G15 | Read at source |
| Entra ID and Google identity | SSO through OIDC or SAML with Entra ID, Okta or Google; SharePoint permissions mapped through the Entra identity app; BigQuery queried under the user's Google OAuth | G23, G22, G15 | Read at source |
| Deployment in the client's project | Customer Hosted on GCP: in the client's project, operated by Glean through time-bound impersonation, with VPC Service Controls and organisation policies available to the client | G1, G2, G3 | Read at source |

## Per-row evidence

The status vocabulary is the comparison's: Yes, Partial, Preview, Planned, Via integration, Unverified, No, N/A. Source ids refer to [Sources](#sources); every source was retrieved on 4 Dec 2026.

| Id | Status | Finding | Sources |
|---:|---|---|---|
| <a id="g1-1"></a>1.1 | Partial | Customer Hosted runs in the client's GCP project, but Glean operates it as a managed service and keeps a maintenance account; Glean Hosted runs in Glean's own tenant | G1, G4 |
| <a id="g1-2"></a>1.2 | Yes | Single-tenant in both models; in Customer Hosted, isolated within the client's cloud environment | G1 |
| <a id="g1-3"></a>1.3 | Partial | Validated GCP regions across AMER, APAC and EMEA, EU regions included; some services fall back to `europe-west1`; model inference location follows the key and provider chosen | G5, G7 |
| <a id="g1-4"></a>1.4 | Partial | Private paths to sources (Shared VPC, peering, proxy, VPN); in Customer Hosted the client may apply VPC Service Controls and organisation policies, while Glean operates in an isolated VPC it controls | G1, G6 |
| <a id="g1-5"></a>1.5 | Partial | Customer IdP over OIDC or SAML, Entra ID included; per-user OAuth to sources. No documented customer-managed encryption keys | G23, G7, G41 |
| <a id="g2-1"></a>2.1 | Via integration | No warehouse included; Glean queries the client's BigQuery live as a tools-only connector, or Snowflake | G13, G16 |
| <a id="g2-2"></a>2.2 | Partial | Glean's Knowledge Graph connects content, people and activity for ranking; it is not customer-modelled, queryable with a graph language or exportable | G8 |
| <a id="g2-3"></a>2.3 | Yes | A tenant-scoped search index of documents, metadata and permissions, combined with targeted live retrieval ("hybrid access"), managed by Glean | G18 |
| <a id="g2-4"></a>2.4 | Yes | Included and managed by Glean inside the tenant; not exposed as a client store | G1 |
| <a id="g2-5"></a>2.5 | Yes | Model Hub: OpenAI, Azure OpenAI, Vertex AI Gemini and Claude, Bedrock (AWS only) and Anthropic direct; Glean's Universal Model Key or a Customer Key, with Vertex AI on GCP-based deployments | G7 |
| <a id="g3-1"></a>3.1 | Partial | Curated Answers and document verification (their help pages opened, but only navigation rendered: content (excerpt), to verify); no governed glossary. Glossary terms can be pushed in from Atlan (stage (excerpt), to verify) | G36, G37 |
| <a id="g3-2"></a>3.2 | Via integration | No metric definitions in Glean; they live in Looker LookML (Glean's managed Looker integration: 13 read-only tools; the Gemini Looker tools are Public Preview) or Snowflake semantic views, or come as Conversational Analytics context (Public Preview) | G15, G16, G17 |
| <a id="g3-3"></a>3.3 | Via integration | No fiscal calendar or dimension model in Glean; the semantic layer behind it supplies them | G15, G17 |
| <a id="g3-4"></a>3.4 | Via integration | No join model in Glean; LookML Explores or Snowflake semantic views supply joins | G16, G17 |
| <a id="g3-5"></a>3.5 | Via integration | Glean versions agents, not semantics; semantic versions are the semantic layer's, for example LookML in git | G27, G17 |
| <a id="g4-1"></a>4.1 | Partial | BigQuery (tools only, no crawl), Snowflake and Looker; no metadata harvesting or lineage; no on-premises database connector; over 100 native connectors overall | G13, G16, G17, G8 |
| <a id="g4-2"></a>4.2 | Yes | Native SharePoint indexing with real-time search; over 100 connectors; push connectors through the Indexing API | G20, G8, G18 |
| <a id="g4-3"></a>4.3 | Yes | Connector crawls with configurable frequency, plus real-time search for content that must be live | G8, G20 |
| <a id="g4-4"></a>4.4 | Yes | Answers cite permission-filtered source documents; a document a user cannot open is never cited | G19 |
| <a id="g4-5"></a>4.5 | Yes | Client, Indexing and Agents APIs; a remote MCP server with OAuth 2.1 and API tokens; SDKs in four languages | G9, G10, G11, G12 |
| <a id="g5-1"></a>5.1 | Yes | Query-time permission checks for documents under the signed-in user; per-user Google OAuth for BigQuery; Entra users and groups mapped for SharePoint | G19, G15, G22 |
| <a id="g5-2"></a>5.2 | Via integration | No row or column policy engine; BigQuery IAM and policies or Looker access grants apply when queries run as the user | G15, G17 |
| <a id="g5-3"></a>5.3 | Yes | SharePoint permissions mapped and enforced at query time; "Glean never grants broader access than the source system provides" | G21, G19 |
| <a id="g5-4"></a>5.4 | Partial | Protect+ (a separately licensed add-on) scans connected sources for sensitive content; redaction before embedding was not found | G24 |
| <a id="g5-5"></a>5.5 | Partial | Admin audit logs with CSV export cover administrative actions only, not end-user activity; a per-answer record of what ran and was shown is not documented | G25 |
| <a id="g6-1"></a>6.1 | Yes | The assistant queries BigQuery in natural language or read-only SQL and shows results with citations; the governing semantics come from the tools behind it | G14 |
| <a id="g6-2"></a>6.2 | Yes | Enterprise search over documents, people and Looker content | G8, G17 |
| <a id="g6-3"></a>6.3 | Partial | Document verification and agent publish approval; no certification queue for terms or figures | G26, G36 |
| <a id="g6-4"></a>6.4 | Partial | Agent Builder and agent versioning; no authoring of semantics or ontology | G26, G27 |
| <a id="g6-5"></a>6.5 | Yes | Personalisation from Knowledge Graph and activity signals; department-specific agents are (excerpt), to verify | G8 |
| <a id="g7-1"></a>7.1 | Via integration | Glean verifies documents, not figures; a certified figure needs a governed semantic layer such as Looker | G17, G36 |
| <a id="g7-2"></a>7.2 | Unverified | No documented clarification policy for metric requests | — |
| <a id="g7-3"></a>7.3 | Via integration | Computed by BigQuery, Looker or Snowflake through their tools | G14, G16, G17 |
| <a id="g7-4"></a>7.4 | Yes | SQL can be shown for BigQuery queries, and documents and BigQuery resources are cited | G14, G15 |
| <a id="g7-5"></a>7.5 | Unverified | Permission errors return when access is denied; no documented refusal for ungoverned metric questions | G15 |
| <a id="g8-1"></a>8.1 | Preview | Built-in agent evals, private beta | G28 |
| <a id="g8-2"></a>8.2 | Partial | Moderator approval before an agent change publishes; agents only, not definitions | G26 |
| <a id="g8-3"></a>8.3 | Preview | Evaluation sets are part of the private-beta agent evals; no documented gate that blocks a release | G28 |
| <a id="g8-4"></a>8.4 | Partial | Published agent versions are snapshots that can be rolled back; semantics and figures are outside Glean | G27 |
| <a id="g8-5"></a>8.5 | Yes | Feedback API, usage insights and agent analytics | G11 |
| <a id="g9-1"></a>9.1 | Unverified | Only per-component vendor claims (Waldo about 250 ms per LLM call); no end-to-end figure | G29 |
| <a id="g9-2"></a>9.2 | Unverified | No published concurrency limits | — |
| <a id="g9-3"></a>9.3 | Unverified | No published scale benchmark; a vendor claim of crawling "hundreds of millions of documents every day" is (excerpt), to verify | G42 |
| <a id="g9-4"></a>9.4 | Unverified | No published deployment-to-production timing | — |
| <a id="g9-5"></a>9.5 | Partial | Glean is responsible for upgrades, patching and monitoring in both models; impersonated access appears in the client's GCP audit logs. No public SLA, RPO or RTO | G1, G3 |
| <a id="g10-1"></a>10.1 | Unverified | No public prices. Vendr median $99,080 a year (range $30,240 to $209,265); Sacra's typical initial contract estimate is $100,000 to $500,000 a year; plus GCP infrastructure if customer-hosted | G34, G33, G5 |
| <a id="g10-2"></a>10.2 | Unverified | No public timing | — |
| <a id="g10-3"></a>10.3 | Partial | Glean operates the platform in both models; the client keeps the semantic layer, the warehouse, identity and the sources | G1 |
| <a id="g10-4"></a>10.4 | Yes | Series F of $150 million at a $7.2 billion valuation (June 2025); $610 million raised since early 2024; $300 million ARR (Sacra estimate; the company report is (excerpt), to verify); SOC 2 Type II, ISO 27001 and ISO 42001 | G31, G32, G33, G35, G30 |
| <a id="g10-5"></a>10.5 | Partial | APIs export chats, Answers, collections and agents; the index and graph have no documented export. Contract length, renewal and data return terms are (excerpt), to verify | G11, G38 |

## Glean-led stack, layer by layer

What a client assembles for governed answers on GCP with Glean at the centre. Vendor-provided capability is kept apart from assembly work.

| Layer | Included with Glean | Client keeps or supplies | Needs integration or custom work |
|---|---|---|---|
| Cloud foundation | Glean Hosted, or Customer Hosted operated by Glean in the client's project | The project, organisation policies, network paths to sources, the VPC Service Controls perimeter, the IdP | Agreeing impersonation and perimeter limits with Glean; CMEK is not documented |
| Managed services: data | — | BigQuery, its data, IAM and policies; the pipelines that bring on-premises data into BigQuery | BigQuery MCP and Conversational Analytics enablement, an OAuth client, per-user IAM roles |
| Managed services: AI | Universal Model Key, or routing to the client's own provider key | A Vertex AI key and quota if the client brings its own | Model choice per region |
| Context: documents | Connectors (SharePoint included), crawling, permission mirroring with Entra users and groups, index plus live retrieval, Knowledge Graph | SharePoint and its permissions | Push connectors for internal systems through the Indexing API |
| Context: governed metrics and SQL | **Not included** | A semantic layer: Looker (LookML) on BigQuery, Snowflake semantic views, or an in-house engine such as FDE KGE served as an MCP tool | Wiring the engine into Glean as a tool; routing metric questions to it rather than to free SQL; the Gemini Looker tools are in Public Preview |
| Context: glossary and catalogue | Answers and document verification | A catalogue (Google's Knowledge Catalog, or Atlan) | Atlan glossary sync or a custom push |
| Governance | Document permission enforcement, SSO, admin audit logs; Protect+ at extra cost | Row and column policies in BigQuery or Looker, SIEM, per-answer audit retention | Proving that per-user identity reaches every structured tool; a per-answer audit record |
| Product | Search, assistant, agents, MCP for other AI tools | Agent design and ownership | Refusal and clarification behaviour for figures |
| Operations | Agent versioning, publish approval, agent evals (private beta) | Golden question sets and their owners | A regression gate over figures and definitions in the semantic layer's CI, or reused from FDE KGE |

Glean supplies the permission-aware document and people layer, an assistant and agents, and an MCP surface for other AI tools. It does not supply a governed answer for a figure: that needs a second product with authorised definitions, calendars, join paths, SQL compiled from them, enforcement under the caller's identity, certification and a regression gate. On GCP that second product is Looker or a retained FDE KGE exposed to Glean as a tool.

## Open gaps

1. Customer-managed encryption keys for Glean Hosted and Customer Hosted on GCP.
2. A per-answer audit record a client can export: who asked, what ran and what was shown.
3. Clarification and refusal behaviour for figures, and a regression gate that blocks a release.
4. End-to-end answer latency and concurrency with a stated workload.
5. The contract's length, renewal and data-return terms, read from the published agreement.
6. A price quote, SLA, RPO and RTO.

## Sources

All retrieved 4 Dec 2026. "Read" says how the page was read on that date.

| Id | Source | Published or updated | Read |
|---|---|---|---|
| G1 | [Glean deployment models](https://docs.glean.com/get-started/prepare/about-deployment.md) | Undated | Read at source |
| G2 | [About customer-hosted GCP](https://docs.glean.com/security/cloud-prem/gcp/) | Updated 2 Dec 2026 | Read at source |
| G3 | [Elevated access via impersonation](https://docs.glean.com/security/cloud-prem/gcp/elevated-access) | Undated | Read at source |
| G4 | [Customer-hosted GCP FAQ](https://docs.glean.com/security/cloud-prem/gcp/faq) | Undated | Read at source |
| G5 | [Supported GCP regions](https://docs.glean.com/get-started/prepare/self-hosted-deployment/gcp/supported-gcp-regions) | Updated 3 Nov 2026 | Read at source |
| G6 | [Connecting Glean to on-premises connectors](https://docs.glean.com/security/cloud-prem/gcp/connecting-to-onprem-connectors) | Undated | Read at source |
| G7 | [Supported LLMs](https://docs.glean.com/administration/llms) | Undated | Read at source |
| G8 | [Knowledge Graph](https://docs.glean.com/security/knowledge-graph) | Undated | Read at source |
| G9 | [Glean MCP](https://docs.glean.com/administration/platform/mcp/about) | Undated | Read at source |
| G10 | [gleanwork/remote-mcp-server](https://github.com/gleanwork/remote-mcp-server) | Undated | Read directly in the first pass (GA badge) |
| G11 | [gleanwork/open-api](https://github.com/gleanwork/open-api), version 0.9.0 | Updated 3 Dec 2026 | Read directly in the first pass |
| G12 | [gleanwork repositories](https://github.com/orgs/gleanwork/repositories) | Live | Read directly in the first pass: 45 public, 5 archived |
| G13 | [BigQuery connector](https://docs.glean.com/connectors/native/bigquery) | Undated | Read at source |
| G14 | [Connect BigQuery to Glean Assistant](https://docs.glean.com/administration/assistant/warehouse-data/connect-bigquery-to-glean-assistant) | Undated | Read at source |
| G15 | [Google Cloud tools](https://docs.glean.com/tools/connector/googlecloud) | Undated | Read at source |
| G16 | [Connect Snowflake to Glean Assistant](https://docs.glean.com/administration/assistant/warehouse-data/connect-snowflake-to-glean-assistant) | Undated | Read at source |
| G17 | [Looker in Glean Assistant](https://docs.glean.com/connectors/native/looker/assistant) | Undated | Read at source |
| G18 | [Connector key terms](https://docs.glean.com/connectors/key-terms) | Undated | Read at source |
| G19 | [Core security principles](https://docs.glean.com/security/security-principles) | Undated | Read at source |
| G20 | [SharePoint connector](https://docs.glean.com/connectors/native/sharepoint) | Undated | Read at source |
| G21 | [SharePoint permissions](https://docs.glean.com/connectors/native/sharepoint/security/permissions) | Undated | Read at source |
| G22 | [Microsoft 365 connector](https://docs.glean.com/connectors/native/microsoft365/about) | Undated | Read at source |
| G23 | [About Glean SSO](https://docs.glean.com/administration/identity/sso/about) | Undated | Read at source |
| G24 | [Protect and Protect+](https://docs.glean.com/administration/protect/overview) | Undated | Read at source |
| G25 | [Admin audit logs](https://docs.glean.com/administration/management/audit-logs/admin-audit-logs) | Undated | Read at source |
| G26 | [Review and publish agents](https://docs.glean.com/administration/managing-agents/review-and-publish-agents) | Undated | Read at source |
| G27 | [Drafts, versions and rollbacks](https://docs.glean.com/agents/agent-development-lifecycle/manage-drafts-versions-and-rollbacks) | Undated | Read at source |
| G28 | [Glean Agents at Glean:GO 2026](https://www.glean.com/blog/glean-agents-go-2026) | Aug 2026 | Read at source |
| G29 | [Glean Waldo](https://www.glean.com/blog/waldo-launch) | Updated 28 Apr 2026 | Read at source (vendor claim) |
| G30 | [Glean security](https://www.glean.com/security) | Undated | Read at source (vendor-reported) |
| G31 | [Glean raises Series F](https://www.glean.com/press/glean-raises-150m-series-f-at-7-2b-valuation-to-accelerate-enterprise-ai-agent-innovation-globally) | 10 Jun 2025 | Read at source |
| G32 | [TechCrunch, Series F](https://techcrunch.com/2025/06/10/enterprise-ai-startup-glean-lands-a-7-2b-valuation/) | 10 Jun 2025 | Read at source |
| G33 | [Sacra, Glean](https://sacra.com/c/glean/) | Undated | Read at source (third-party estimates) |
| G34 | [Vendr, Glean pricing](https://www.vendr.com/marketplace/glean) | Undated, 2026 | Read at source (third-party transaction data) |
| G35 | Business Wire, Glean $300 million ARR announcement | 28 May 2026 | (excerpt), to verify: the host reset the connection |
| G36 | [What are Answers](https://help.glean.com/en/articles/4292702-what-are-answers-and-how-do-they-work) | Undated | (excerpt), to verify: the page's text did not render |
| G37 | [Atlan's Glean connector](https://docs.atlan.com/apps/connectors/knowledge-management/glean.md) | Undated | Read at source; its release stage is (excerpt), to verify |
| G38 | Glean terms, privacy policy and a Fortune interview on contract length | 2025 | (excerpt), to verify |
| G39 | Gartner placements announced by Glean | 2025, 2026 | (excerpt), to verify; vendor-reported |
| G40 | [Glean customer stories](https://www.glean.com/resources/customer-stories) | 2026 | (excerpt), to verify; described generically |
| G41 | [Glean documentation index](https://docs.glean.com/llms.txt) | Live | Read at source: no customer-managed encryption key page |
| G42 | [Glean blog, unified search for AI context](https://www.glean.com/blog/unified-search-for-ai-context) | 2025 to 2026 | (excerpt), to verify |
