# FDE KGE evidence

Supporting evidence for the [comparison](comparison.md): the FDE KGE column of the fifty rows, the workflow trace, context versus answering, the four proof cases, the performance evidence and the corrections to the Dec 3 research.

| | |
|---|---|
| Baseline | `develop` at `d839b98` (`d839b98454bb9d1bfbabfc6c613c75bbcac06e5a`, 2 Dec 2026); KGE kit `kge-kit-v0.14.93` |
| Reviewed | 4 Dec 2026; `origin/develop` was still `d839b98` |
| Paths | Relative to `demos/kge/` unless they start with `docs/` |
| Issues and pull requests | Numbers in the source repository's tracker |
| Starting point | The Dec 3 research (issue #771, owner comment of 2026-12-03) |

## How to read the evidence

Every KGE claim carries one of three evidence kinds.

| Kind | Meaning |
|---|---|
| Implemented | Code or Terraform at `d839b98` does it; proven by tests or stand-ins only |
| Configured for pilot | Set in `infra/pilot/` or the kit. The pilot configuration is the only Terraform applied, by the owner, first from kit 0.5.0 (#69; `infra/README.md:5`) |
| Observed in a run | A live pilot run reported in an issue or pull request. All such reports are agent-reported and independently unverified |

`infra/prod/` (QA and PROD) is written and tested against stand-in providers but has no applied run in the evidence reviewed. PROD refuses to apply without a Google Cloud organisation (`infra/prod/variables.tf:15-16`). Anything that exists only there is Implemented (Terraform), not Configured for pilot.

## The target client profile

The comparison reads the rows for a typical client: Google Cloud as the cloud, documents in SharePoint (Microsoft 365) under Microsoft Entra ID, and structured data in on-premises data centres with BigQuery as the warehouse. The KGE facts that matter for that profile, checked against the code at `d839b98`:

| Profile point | What KGE does at `d839b98` | Evidence | Kind |
|---|---|---|---|
| SharePoint documents | No SharePoint connector. Documents arrive as files in the client's landing bucket: on the pilot an operator uploads them. The QA/PROD design has Power Automate copy a release from the client's SharePoint into the landing bucket, which raises the onboarding event; that Terraform was never applied | `infra/prod/events.tf:1-5`; `infra/prod/outputs.tf:22`; `kge/pipeline/uploads.py:59-67`; `README.md:1220` | Implemented (PROD Terraform, unapplied) |
| SharePoint permissions | Not mirrored. A document's readers are decided by the pack unit it belongs to: a caller reads a document of no unit, or of a unit the caller may read. SharePoint access lists are never read | `kge/services/ask/service.py:563-566`; `kge/pipeline/access.py:42-56` | Implemented |
| On-premises structured sources | No on-premises connector. KGE reads warehouses through BigQuery: its own dataset `<prefix>_<client>_warehouses`, or a registered runtime naming a client's BigQuery dataset. Data reaches BigQuery through the client's own pipelines, or as DDL and CSV files uploaded for onboarding. The pilot's egress list admits Google APIs only | `README.md:979-981`; `docs/use-cases/kge/platform/pack-contract.md:528`; `kge/adapters/warehouse/runtimes.py:415-442`; `kit/INSTALL.md:1250` | Implemented; Configured for pilot |
| Microsoft Entra ID | Not used for sign-in. People sign in to KGE with a password or a 15-minute bearer. A workforce identity pool with an OIDC provider for the client's identity provider exists only in unapplied PROD Terraform, and KGE does not read that identity | `kge/services/identity/routes.py:31`, `:108`; `infra/prod/organization.tf:86-110`; `infra/modules/run/main.tf:36` | Implemented (PROD Terraform, unapplied) |
| BigQuery as the warehouse | Every figure is compiled by deterministic code, passed through the SQL gate and a BigQuery dry run, then run on BigQuery as a service account | `kge/services/ask/engine/core.py:845-870`; `kge/pipeline/sqlguard.py:684`, `:1398`; `kge/adapters/warehouse/bigquery.py:315-330` | Observed in a run (#574, #601) |

## Per-row evidence

The status vocabulary is the comparison's: Yes, Partial, Preview, Planned, Via integration, Unverified, No, N/A. Each id is the anchor the comparison links to.

### 1. Hosting and control

| Id | Status | Evidence | Kind | Citation |
|---:|---|---|---|---|
| <a id="k1-1"></a>1.1 | Yes | The Terraform kit deploys into a project the installer names; nothing runs in a vendor project | Configured for pilot | `infra/pilot/main.tf:61`; `README.md:1220`; #69 |
| <a id="k1-2"></a>1.2 | Yes | Single-tenant and client-hosted: one service, job and landing bucket per client in the client's project | Configured for pilot | `infra/pilot/variables.tf:56-60` |
| <a id="k1-3"></a>1.3 | Partial | A region variable places the runtime and data, but the Vertex AI `model_location` defaults to `global`; no residency test exists | Configured for pilot | `infra/pilot/variables.tf:15`, `:135-139`; `infra/modules/bigquery/main.tf:31-53` |
| <a id="k1-4"></a>1.4 | Partial | Pilot egress is allowlisted Google APIs only, through private DNS and Private Google Access. Ingress is `INGRESS_TRAFFIC_ALL` and `public=true` by default. VPC Service Controls exist only in unapplied PROD Terraform, dry run first, and need an organisation | Configured for pilot; Implemented (PROD) | `infra/modules/network/main.tf:5-127`; `infra/pilot/variables.tf:74-79`, `:427`; `infra/modules/run/main.tf:44`; `infra/prod/organization.tf:37` |
| <a id="k1-5"></a>1.5 | Partial | CMEK and workforce identity federation exist only in unapplied PROD Terraform. The pilot uses Google-managed keys and KGE's own password sign-in; Entra ID identity is not mapped to KGE principals | Implemented (PROD Terraform) | `infra/prod/cmek.tf:6-24`; `infra/prod/organization.tf:86-110`; `infra/modules/run/main.tf:36` |

### 2. Data and AI infrastructure

| Id | Status | Evidence | Kind | Citation |
|---:|---|---|---|---|
| <a id="k2-1"></a>2.1 | Yes | BigQuery behind the warehouse ports; DuckDB locally. External runtimes are DuckDB or BigQuery only, so on-premises warehouses are reached only once their data is in BigQuery | Observed in a run | `kge/ports.py:124`, `:370`; `kge/adapters/warehouse/runtimes.py:446-463`; #601 |
| <a id="k2-2"></a>2.2 | Yes | BigQuery property graph queried with GQL (`GRAPH_TABLE`); Ladybug (a Kuzu fork) locally. No graph algorithms | Observed in a run | `infra/pilot/variables.tf:161`; `kge/adapters/graphstore/gql.py:13`; #143, #729 |
| <a id="k2-3"></a>2.3 | Yes | BigQuery `VECTOR_SEARCH` over masked, gate-allowed chunks; 768-dimension `gemini-embedding-001` | Observed in a run | `kge/adapters/retrieval/bigquery.py:320`; `infra/pilot/variables.tf:155-157`; #193 |
| <a id="k2-4"></a>2.4 | Yes | Cloud Storage behind the ObjectStore port; a versioned store bucket in the client's project | Configured for pilot | `kge/adapters/objstore/gcs.py`; `infra/modules/storage/main.tf:60-81` |
| <a id="k2-5"></a>2.5 | Yes | Gemini tiers on Vertex AI in the client's project; the high tier is a preview model, `gemini-3.1-pro-preview` (`infra/pilot/variables.tf:148`). Providers also include the Gemini API, Anthropic, Vertex Claude, OpenAI and Ollama; the pilot's egress list admits Google APIs only | Observed in a run | `kge/adapters/model/providers.py:123-125`; `infra/pilot/variables.tf:145-152`; #574 |

### 3. Semantics and computation

| Id | Status | Evidence | Kind | Citation |
|---:|---|---|---|---|
| <a id="k3-1"></a>3.1 | Yes | Glossary terms, aliases (check S11), term families with declared defaults, `BROADER` and `IS_A` edges | Observed in a run | `README.md:179-231`; `meta-model.yaml:639`; #574 |
| <a id="k3-2"></a>3.2 | Yes | A measure is one read-only aggregate over its own table (check S08), compiled and gated | Observed in a run | `README.md:121`; #601 (golden 20 at 20/20 Certified) |
| <a id="k3-3"></a>3.3 | Yes | Calendars, period bindings (S09), time policies (S28), fiscal quarters, as-reported versus current readings, release calendar | Implemented | `README.md:121`, `:706-713`; `kge/services/ask/engine/openitems.py:630` |
| <a id="k3-4"></a>3.4 | Yes | Declared and certified joins (S23, S27) enforced by the SQL gate; cross-warehouse joins blocked without access | Observed in a run | `kge/pipeline/sqlguard.py:380`; `README.md:375-379`; #286 acceptance test |
| <a id="k3-5"></a>3.5 | Yes | Versioned pack, meta-model and lock; hash-addressed artifact; lock change list; sign-off and release; a two-release ledger | Observed in a run | `clients/meridian/pack.yaml:38`; `kge/compiler/lock.py:190`; `kge/graph/release.py:512`; #729 |

### 4. Data and integration

| Id | Status | Evidence | Kind | Citation |
|---:|---|---|---|---|
| <a id="k4-1"></a>4.1 | Partial | Two warehouse engines (BigQuery, DuckDB). Semantic-file import from dbt, LookML, data dictionary, Apache Ossie (OSI 0.2.0.dev0) and Markdown. No catalogue connectors and no on-premises connectors. The portal exports ODCS and ODPS | Implemented | `kge/estate/semantic.py:372-599`; `portal/server/src/exports/` |
| <a id="k4-2"></a>4.2 | Partial | Files uploaded to a landing bucket: md, txt, csv, tsv and html, plus PDF and images through the Gemini reader. No SharePoint or other source-system connector; the Power Automate copy from SharePoint is designed in unapplied PROD Terraform only | Observed in a run (files) | `kge/adapters/docreader/gemini.py:15`; `kge/adapters/docreader/text.py:134`; `infra/prod/events.tf:1-5`; #729 |
| <a id="k4-3"></a>4.3 | Partial | Digest-compared uploads, lock drift and reload of changed rows or documents. Event-driven refresh exists only in unapplied QA/PROD; on the pilot an operator runs it | Implemented | `kge/pipeline/uploads.py:59-67`; `kge/compiler/lock.py:144`; `infra/prod/events.tf:30-71`; `README.md:1220` |
| <a id="k4-4"></a>4.4 | Yes | Citations by tier; bounded passages with document ids, tier, owner and dates; readable documents only | Observed in a run | `kge/services/ask/service.py:370`; `README.md:575`; #574 |
| <a id="k4-5"></a>4.5 | Yes | REST, ten MCP mounts with bearer authentication, an OpenAPI tool spec | Observed in a run | `README.md:310-345`; `kit/openapi/kge-tools.openapi.yaml`; #143, #574 |

### 5. Governance

| Id | Status | Evidence | Kind | Citation |
|---:|---|---|---|---|
| <a id="k5-1"></a>5.1 | Partial | The person's KGE identity reaches every access check and audit entry. Warehouse jobs run as a service account, not as the end user. The person's Entra ID or Google identity is not used | Implemented | `portal/server/src/cerebro/tools.js:1-5`; `kge/adapters/warehouse/runtimes.py:421-438`; `kge/adapters/bigquery.py:55-62` |
| <a id="k5-2"></a>5.2 | Partial | Unit-level read access and restricted columns in the SQL gate. No per-user row filter was found | Implemented | `kge/pipeline/sqlguard.py:577-603`; `README.md:375-379` |
| <a id="k5-3"></a>5.3 | Partial | Retrieval is filtered by readable units, purpose, AI readiness and tier, and a prohibited chunk has no vector. Document permission follows the pack unit, not the SharePoint access list, which is not mirrored | Observed in a run (no leakage, #574) | `kge/services/ask/service.py:563-566`; `README.md:237` |
| <a id="k5-4"></a>5.4 | Yes | Rule-based PII detection on raw text at certification; masking before embedding; restricted-data policies. No recall evaluation reviewed | Implemented | `kge/pipeline/privacy.py:47-114`; `kge/estate/certify.py:252`; `README.md:239` |
| <a id="k5-5"></a>5.5 | Yes | A role-audit entry per checked call, access audit, run trace, sealed receipts, shadow log and telemetry | Observed in a run | `kge/adapters/roleaudit/`; `kge/services/ask/service.py:142-180`; #574 (`/access/role-audit`) |

### 6. User workflows

| Id | Status | Evidence | Kind | Citation |
|---:|---|---|---|---|
| <a id="k6-1"></a>6.1 | Yes | Cerebro chat and Context Ask | Observed in a run | `portal/server/src/cerebro/agent.js`; #574 |
| <a id="k6-2"></a>6.2 | Yes | Discover portal, catalogue search, Cerebro graph view; limited to the pack's own catalogue | Observed in a run | `kge/services/search/mcp.py:13`; `portal/ui/src/pages/Cerebro/graph/GraphView.js`; #285 |
| <a id="k6-3"></a>6.3 | Yes | Steward queue, decide, Curate, certify, sign-off | Observed in a run | `kge/services/steward/service.py:24-53`; #574 |
| <a id="k6-4"></a>6.4 | Yes | Onboarding page and MCP drafting, checks, improve, and engineer-only plan, SQL and trace | Observed in a run | `kge/services/onboard/routes.py:351-415`; #574 |
| <a id="k6-5"></a>6.5 | Yes | Four Cerebro roles from the pack's processes; compact replies for non-engineers | Observed in a run | `kge/pipeline/access.py:42-52`; #574 |

### 7. Governed answer quality

| Id | Status | Evidence | Kind | Citation |
|---:|---|---|---|---|
| <a id="k7-1"></a>7.1 | Yes | A Certified versus AI-Generated label on every figure | Observed in a run | #574 (112/112 golden phrasings Certified), #601 (20/20) |
| <a id="k7-2"></a>7.2 | Partial | Open items, family defaults and clarify options are implemented. Live on 0.14.14, 0 of 40 rewordings were clarified and model `clarify` replies became declines; no live run after the open-items work | Implemented; Observed in a run (gap) | `kge/services/ask/engine/openitems.py:383-662`; #574; #707 |
| <a id="k7-3"></a>7.3 | Partial | Certified for rules-read shapes. Rewordings on the model path: 29 of 40 same figures, 3 wrong, 5 declined (Ask alone, 0.14.14) | Observed in a run | `kge/services/ask/engine/planshapes.py`; #574 |
| <a id="k7-4"></a>7.4 | Yes | Answered SQL (`sql_certified`) to anyone who may ask; plan and trace to engineers; tiered citations | Observed in a run | `docs/use-cases/kge/platform/cerebro.md:548`; #574 |
| <a id="k7-5"></a>7.5 | Yes | `blocked_access`, `refuse` for restricted data, and abstain. No warehouse is queried on a cross-unit denial | Observed in a run | `README.md:375`; #574 (3 of 3 refusals, no leakage) |

### 8. Evaluation and change

| Id | Status | Evidence | Kind | Citation |
|---:|---|---|---|---|
| <a id="k8-1"></a>8.1 | Yes | Margin gate V01–V07 on every candidate before sign-off | Observed in a run | `kge/eval/margin.py:557`; #729, #737 |
| <a id="k8-2"></a>8.2 | Yes | Business acceptance, steward certification and sign-off, with separation of duties | Observed in a run | `kge/graph/release.py:231`; `kge/services/onboard/routes.py:375-381`; #737 |
| <a id="k8-3"></a>8.3 | Yes | Golden v2 (45), held-out v1 (16), golden 20 (112 phrasings), parity; held-out records dropped before improvement reads anything | Observed in a run | `kge/improve/gather.py:3`; `README.md:439`; #601 |
| <a id="k8-4"></a>8.4 | Partial | Two-release ledger, `release PREVIOUS=yes`, and the service follows the release. Rollback has been shown by stand-in only (#193); a live rollback has not yet been observed | Implemented; release Observed in a run; rollback stand-in only | `kge/graph/release.py:347-417`; #729, #193 |
| <a id="k8-5"></a>8.5 | Partial | Feedback is captured per release but not read by the improvement job; a scheduled improvement run exists only in QA/PROD | Implemented | `kge/improve/gather.py:1`; `infra/prod/events.tf:172` |

### 9. Scale and reliability

| Id | Status | Evidence | Kind | Citation |
|---:|---|---|---|---|
| <a id="k9-1"></a>9.1 | Partial | Rules-only Certified median 3.21 s (sequential, pinned runtime); Cerebro end to end about 60 s median at 4 workers; no agreed threshold ([performance](#performance-evidence)) | Observed in a run | #601, #574 |
| <a id="k9-2"></a>9.2 | Partial | 1 to 10 Cloud Run instances, 80 requests per instance, 4 calls in flight per person. Evaluation throughput is flat beyond 8 threads. No interactive load test | Configured for pilot; Observed in a run | `infra/pilot/variables.tf:36-54`, `:393`; `kge/services/http.py:43`; #763 |
| <a id="k9-3"></a>9.3 | Partial | Live graph of about 4,000 node rows and 5,900 edge rows; a 5,000-row vector load. The README disclaims behaviour at scale | Observed in a run | #729, #193; `README.md:1252` |
| <a id="k9-4"></a>9.4 | Partial | About 183 min, then 105 min, then "roughly halved" on 0.14.80 (owner report); still over the 10-minute target | Observed in a run | #729, #737 |
| <a id="k9-5"></a>9.5 | Partial | Uptime check and page-down alert, budget alert, optional Cloud Trace, versioned store, rollback. No SLOs | Configured for pilot | `infra/modules/observability/main.tf:15-44`; `infra/modules/project/main.tf:20` |

### 10. Cost and ownership

| Id | Status | Evidence | Kind | Citation |
|---:|---|---|---|---|
| <a id="k10-1"></a>10.1 | Unverified | No three-year cost exists in the repository; the drivers are listed in [commercial facts](#commercial-facts) | Commercial fact, outside the implemented, configured and observed scheme | [commercial facts](#commercial-facts) |
| <a id="k10-2"></a>10.2 | Unverified | A pilot on invented data since kit 0.5.0 (#69, 18 Oct 2026). No production deployment; PROD Terraform unapplied | Measured (repository) | `infra/README.md:5`; `infra/prod/variables.tf:15` |
| <a id="k10-3"></a>10.3 | Partial | The team keeps everything: code, Terraform, kit, model operations and evaluation. The client's platform team installs from the kit | Commercial fact, outside the implemented, configured and observed scheme | `kit/INSTALL.md`; `README.md:1228` |
| <a id="k10-4"></a>10.4 | No | No vendor: one human maintainer account plus AI coding agents; no SLA, certifications or named customers | Measured (repository) | `git shortlog` at `d839b98` |
| <a id="k10-5"></a>10.5 | Partial | Data and packs stay in the client's project and store. A proprietary pilot licence. Ossie import only, no Ossie export. ODCS and ODPS export from the portal | Measured (repository) | `LICENSE:1-10`; `kge/estate/semantic.py:466`; `portal/server/src/exports/odcs.js` |

## Workflow trace

One row per KGE workflow step (issue requirement 2). Per stack, who does the step: the **vendor**, **configuration**, **integration work**, a **custom build**, or **not available**. For FDE KGE the team's own code is the custom build, so the cell says whether it is in place at `d839b98`. The vendor cells rest on [Atlan evidence](atlan.md) and [Glean evidence](glean.md).

| Step | FDE KGE on GCP | Atlan-led | Glean-led |
|---|---|---|---|
| Source registration and change detection | Custom build, in place: upload, digest compare, lock drift. Event-driven refresh in unapplied PROD only | Vendor: crawlers, the BigQuery query-history miner, schedules; on-premises databases through the metadata extractor or the Self-Deployed Runtime (metadata only). Configuration per source | Vendor for documents (crawl plus real-time search, SharePoint included). Not available for warehouse schemas: BigQuery is a tools-only connector |
| Semantic modelling | Custom build, in place: packs on meta-model 1.7.0 | Vendor: glossary (GA) and Context Engineering Studio (GA, enabled by the account team). Integration work to make it executable on GCP: no BigQuery deploy target | Not available in Glean. Integration work: definitions live in Looker (LookML) or Snowflake semantic views |
| Document certification and indexing | Custom build, in place: certification on raw text, masking, gated embedding | Vendor, Private Preview: knowledge sources read documents at run time and index nothing. Document certification is not available | Vendor: indexing, Document Verification. AI-readiness certification is not available; sensitive-content scanning is the Protect+ add-on |
| Candidate build | Custom build, in place: ten onboarding steps, a new graph generation | Vendor: Context Engineering Studio regenerates a repository from its linked assets | Not available for semantics; agent drafts only |
| Caller identity and access | Custom build, partly in place: KGE passwords and bearers, role matrix, readable units. No Entra ID or Google identity | Vendor for metadata: SAML SSO, per-user MCP OAuth. Integration work for data: a shared connection credential by default | Vendor: SSO, mirrored source permissions, per-user Google OAuth to BigQuery |
| Question resolution and clarification | Custom build, in place; live clarification not yet shown (#574) | Custom build: the answering agent, outside Atlan | Vendor assistant; a governed clarification policy for figures is not documented, so custom build |
| Context and evidence assembly | Custom build, in place | Vendor: MCP context (41 tools); document passages in Private Preview | Vendor: permission-aware search with citations |
| Governed execution | Custom build, in place: compiler, SQL gate, dry run | Integration work: a calculation engine (none deployable from Atlan on GCP) | Integration work: Looker, or BigQuery's Conversational Analytics API (public preview) |
| Evaluation | Custom build, in place: margin gate, golden and held-out sets | Vendor: evaluations in Atlan Trident, release stage not found | Vendor for agents (agent evals, private beta). Custom build for figures |
| Sign-off | Custom build, in place: accept, certify, sign off | Vendor: governance workflows (GA), for changes made in the Atlan UI only | Vendor for agents only (publish approval). Integration work for definitions |
| Release and rollback | Custom build, in place; live rollback not observed | Unverified: versioning and rollback appear only on a marketing page | Vendor for agents (versions and rollback). Integration work for semantics, for example LookML in git |
| Feedback | Custom build, partly in place: captured, not read by improvement | Unverified | Vendor: feedback API and insights |

The detail behind the FDE KGE column:

| Step | What KGE does | Where | Kind |
|---|---|---|---|
| Source registration and change detection | A unit is registered from DDL, CSV rows or semantic files (dbt, LookML, data dictionary, Ossie, Markdown). On the pilot an operator uploads the input folder to `uploads/<client>/<UTC id>/` and runs `onboard FROM=`. An unchanged input gives `onboard: current already` | `kge/services/onboard/routes.py:351-369`; `kge/estate/semantic.py:372-599`; `kge/pipeline/uploads.py:59-67`; `kge/cli/__init__.py:557-562`; `kge/compiler/lock.py:144`, `:190`; `infra/prod/events.tf:30-71` | Implemented; Observed in a run (#729, #737) |
| Semantic modelling | A per-client pack: terms, aliases, families with defaults, measures, calendars, period bindings, declared joins, filters, contexts, restricted columns, roles and ontology mappings. Checked against meta-model 1.7.0 (36 node types, 57 edge types) with rules S00–S39 and compiled deterministically | `meta-model.yaml:66`, `:639`; `clients/meridian/pack.yaml:36-38`; `kge/compiler/checks.py:85`; `kge/compiler/compile.py:121`; `standards/preload.yaml:50` | Implemented; Observed in a run (#729, #737) |
| Document certification and indexing | Certification on raw text, landing, about 420-character chunks, masking, tags, fail-closed AI readiness. Only gate-allowed chunks are embedded | `kge/estate/certify.py:252-299`, `:368`; `kge/pipeline/chunking.py:55`; `kge/pipeline/privacy.py:75`; `kge/pipeline/tagger.py:219`; `kge/pipeline/run.py:134` | Implemented; Configured for pilot (`infra/pilot/variables.tf:153`, `:162`); Observed in a run (#729, #193) |
| Candidate build | Inputs, sweep, check, fixture, units, certify, lock, compile, load and margin. On BigQuery each load creates a graph generation of about 80 tables and a property graph | `kge/cli/__init__.py:557-660`; `kge/graph/load.py:529`; `kge/compiler/emit.py:146`; `README.md:1206-1212` | Implemented; Observed in a run (#737) |
| Caller identity and access | Password sign-in or a 15-minute bearer; the portal proves itself with a Google ID token. Each route and MCP tool applies the role matrix and readable units and writes a role-audit entry. Warehouse jobs run as a service account | `kge/services/identity/routes.py:31`, `:108`, `:119`, `:165`; `kge/adapters/caller/google_idtoken.py:21-30`; `kge/pipeline/access.py:42-56`; `kge/adapters/warehouse/runtimes.py:421-438` | Implemented; Observed in a run (#574, #143) |
| Question resolution and clarification | The rules reader binds spans to terms, periods, filters, groupings and comparisons. `get_context` with `open_items: true` lists items to settle. A model may propose a typed `query-plan-v1` plan that never contains SQL | `kge/services/ask/engine/openitems.py:383-662`; `kge/semantics/readingrules.py`; `kge/services/ask/engine/planner.py:527-617`; `portal/server/src/cerebro/beforeAsk.js:181` | Implemented; Observed in a run with a gap (#574) |
| Context and evidence assembly | A fixed LangGraph `StateGraph` with no model call. Retrieval filtered by readable units, purpose, tier and in-force window; passages capped at 4,000 characters each and 20 per response | `kge/services/ask/engine/context.py:88`; `kge/services/ask/service.py:347`, `:370`, `:563`; `kge/adapters/retrieval/bigquery.py:320` | Implemented; Observed in a run (#574) |
| Governed execution | Plan check, deterministic compiler, SQL gate (allowlist, declared joins, fan-out, restricted columns, period rules), BigQuery dry run, partition policy, execution. `query_data` runs caller SQL through the same gate and is not a certified figure | `kge/services/ask/engine/planner.py:30-80`; `kge/services/ask/engine/core.py:845-870`; `kge/pipeline/sqlguard.py:684`, `:1398`; `kge/services/data/engine/service.py:152-171` | Observed in a run (#574, #601) |
| Evaluation | The margin gate (V01–V07) runs an A/B of graph on versus off on the pack's sets, with no-fall checks against a baseline. Release runs `eval_post` and re-records the baseline | `kge/eval/margin.py:557-597`; `kge/eval/stages.py:181`, `:240`; `entrypoint.sh:163`, `:262-274` | Observed in a run (#729, #737, #763) |
| Sign-off | `/accept` and `/certify` are separate. Sign-off needs a loaded candidate whose post-load check passed and a principal granted certification | `kge/services/onboard/routes.py:375`, `:381`, `:403`; `kge/graph/release.py:214-245` | Observed in a run (#729, #737, #574) |
| Release and rollback | A release identity is the release id, model hash, graph generation, chunks table and warehouse versions; `release PREVIOUS=yes` restores the earlier one | `kge/graph/release.py:347-417`, `:512`, `:809`; `kge/services/onboard/jobs.py:202` | Implemented; release Observed in a run (#737); rollback by stand-in only (#193) |
| Feedback | Feedback on an answer's receipt is stored per release; the improvement job reads A/B misses, unmatched questions and the steward queue, not feedback verdicts | `kge/services/ask/routes.py:123`; `kge/services/ask/service.py:180`; `kge/improve/flow.py:1-10`; `kge/improve/gather.py:1-3` | Implemented (partly); Observed in a run (#574) |

## Context versus answering

Issue requirement 3: who supplies meanings, mappings, constraints and evidence, and who validates and executes a calculation. Shown for the portal's agent, Cerebro, and for an external agent using the public MCP tools.

### Who supplies context and who answers, per stack

| Responsibility | FDE KGE on GCP | Atlan-led | Glean-led |
|---|---|---|---|
| Meanings (terms, definitions, families) | The pack, accepted by the business and certified by a steward | Atlan glossary and Context Engineering Studio repositories | Glean has none; Looker LookML or another semantic layer supplies them; Glean adds curated Answers and verified documents |
| Mappings (column to term, ontology) | Drafted at onboarding, certified by a steward, held to the lock and the standards preload | Atlan term-to-asset links, Context Agents drafts | The semantic layer behind Glean |
| Constraints (joins, restricted columns, periods, access) | The pack and the live access table, enforced by KGE's SQL gate | Declared in Context Engineering Studio; enforced by the executing engine and the warehouse | Enforced by Looker and BigQuery IAM under the user's OAuth |
| Evidence (passages, citations) | KGE retrieval over certified, AI-ready chunks the caller may read | Knowledge sources (Private Preview) through one shared credential | Glean's index, filtered by mirrored source permissions |
| Validating and executing a calculation | KGE alone: plan check, compiler, SQL gate, dry run, execution as a service account | Not Atlan: a calculation engine the client adds | Not Glean: Looker, BigQuery's Conversational Analytics API, or SQL the user writes |

### Cerebro and an external MCP agent, on FDE KGE

| Aspect | Cerebro (portal agent) | External agent on the public MCP tools |
|---|---|---|
| Model | LangGraph.js agent in the portal server; model calls go through KGE's model gateway (`POST /model/chat`) | The agent's own model |
| Credential | Per turn, the portal exchanges the person's session for a short-lived KGE bearer (`POST /session/bearer`, trusted caller only), never sent to the browser or the model | The person exchanges a username and password at `POST /session/token` for a 15-minute bearer; on a private Cloud Run service the agent also sends a Google ID token |
| Tools | `ask`, `get_context`, `read_graph`, `explore`, `explore_question`, `search`, `map_term` for every role; `retrieve` and `assist` for engineers | Ten MCP mounts, among them `/mcp` (`get_context`, `retrieve`, `map_term`), `/mcp/answer` (`ask`, `feedback`) and `/mcp/data` (`preview_data`, `export_data`, `query_data`); an OpenAPI tool spec for agents such as Agent Builder |
| Who answers a figure | KGE `ask`. Cerebro is told to show `answer_text` as given and never compute or change a figure | KGE `ask`. Server instructions say: call `get_context` with `open_items` first, settle items, pass figures on as given. `query_data` lets the agent run its own gated SQL, which is not certified |
| Access | The role matrix and readable units of the person behind the bearer; compact replies for non-engineers | The same checks; four calls in flight per person per process |
| Where | `portal/server/src/cerebro/tools.js:1-37`; `portal/server/src/cerebro/agent.js:116`; `portal/server/src/kge.js:66-103`; `kge/services/modelgateway/routes.py:217` | `kge/services/ask/mcp.py:71`, `:83`, `:90`, `:142`, `:181`; `kge/services/data/mcp.py:37`; `kge/services/http.py:43`, `:647`; `kit/openapi/kge-tools.openapi.yaml` |
| Observed | 152 turns: the question passed verbatim to `ask` on the first call 152 times of 152; golden phrasings stayed 112 of 112 Certified (#574, 0.14.14) | MCP over Cloud Run with a bearer (#143, 0.9.5). No external-agent accuracy run in the reviewed issues |

On the vendor stacks the same split holds with different owners. An agent using Atlan's MCP server gets meanings, lineage and policies under the user's Atlan permissions, and must call a separate engine for the figure ([Atlan evidence](atlan.md#atlan-led-stack-layer-by-layer)). An agent using Glean's MCP server gets permission-filtered documents and Glean agents, and reaches figures through BigQuery or Looker tools ([Glean evidence](glean.md#glean-led-stack-layer-by-layer)).

## Proof cases

Issue requirement 4. For each case, the pass criteria, then per stack the expected outcome and the control that produces it. "Expected" for a vendor stack is what its documentation implies; none of the vendor outcomes has been run, so each is a proof-of-concept candidate.

### Case 1: an ambiguous retail NNA request, with its period preserved

Pass criteria: asked for retail NNA in a stated fiscal period with no further qualifier, the stack either asks which NNA definition is meant or applies the declared default and says which; the answer and its SQL keep the stated period and calendar; no figure comes from an undeclared definition.

| Stack | Expected outcome | Control |
|---|---|---|
| FDE KGE on GCP | The family default (Certified NNA) is applied and named, or the open item is offered for the person to settle; the period binding is kept in the compiled SQL. Live, 0 of 40 rewordings were clarified on 0.14.14, and no run after the open-items work has been reviewed | Term families and open items (`kge/services/ask/engine/openitems.py:383-662`), reading rules, the deterministic compiler; Implemented; Observed in a run with a gap (#574, #707) |
| Atlan-led | The definitions and a fiscal-quarter instruction come from a Context Engineering Studio repository; clarification and period handling belong to the answering agent and the engine that runs the SQL | Client-built answering agent and calculation layer; Atlan supplies context over MCP. Needs proof of concept |
| Glean-led | The assistant routes the question to Looker or BigQuery's Conversational Analytics API; Glean documents no clarification policy for figures | LookML or Conversational Analytics context; Unverified, needs proof of concept |

### Case 2: a certified figure with eligible document citations

Pass criteria: the figure is labelled certified only when it is computed from a steward-certified definition; its SQL is shown; every cited passage is one the caller may read, and no passage from an ineligible or prohibited document appears.

| Stack | Expected outcome | Control |
|---|---|---|
| FDE KGE on GCP | A Certified label, `sql_certified` shown, citations by tier from readable, AI-ready chunks | Compiler, SQL gate and retrieval filter (`kge/services/ask/service.py:370`, `:563`); Observed in a run (#574: 112 of 112 Certified; no leakage) |
| Atlan-led | A certified definition from Atlan, the figure from the external engine; SharePoint passages only through the Private Preview knowledge source, whose eligibility is one shared credential, not the caller's SharePoint permissions | Atlan certificates plus the client's engine and agent; needs proof of concept |
| Glean-led | A figure from Looker or BigQuery; document citations filtered by the caller's mirrored SharePoint permissions. "Certified" applies to verified documents, not figures | Looker for the figure; Glean's query-time permission check for citations; needs proof of concept |

### Case 3: a denied request

Pass criteria: a caller asks for a figure from data they may not read; no figure and no partial result is returned, no query reaches the warehouse on their behalf, the refusal says why and what to do next, and the attempt is audited.

| Stack | Expected outcome | Control |
|---|---|---|
| FDE KGE on GCP | `blocked_access` with the readable units offered; no warehouse queried; a role-audit entry | Access check before planning (`kge/pipeline/access.py:42-56`); Observed in a run (#574: 3 of 3 refusals, no leakage) |
| Atlan-led | Metadata is filtered by the user's personas; the data denial comes from the warehouse or engine the agent calls | Atlan personas for metadata; BigQuery IAM for data; needs proof of concept |
| Glean-led | BigQuery or Looker returns a permission error under the user's own OAuth identity | Source permissions under per-user OAuth; needs proof of concept |

### Case 4: a steward-approved change that passes regression checks and can be rolled back

Pass criteria: a definition change is approved by the business and certified by a steward; the candidate passes golden and held-out checks with no fall against the baseline before release; after release the previous version can be restored, and answers revert.

| Stack | Expected outcome | Control |
|---|---|---|
| FDE KGE on GCP | Accept, certify, margin gate, sign-off, release; `release PREVIOUS=yes` restores the previous release. Live release observed; live rollback not observed | `kge/graph/release.py:214-245`, `:347-417`; `kge/eval/margin.py:557-597`; Observed in a run (#729, #737) for release |
| Atlan-led | Governance workflows approve the term change (UI changes only); the repository is regenerated; regression checks run in Atlan Trident, release stage not found; rollback is vendor-claimed | Atlan workflows plus a client-built regression gate; needs proof of concept |
| Glean-led | The definition lives in LookML; approval, regression and rollback are the semantic layer's and the client's CI; Glean versions and rolls back agents only | Client-built gate around LookML in git; needs proof of concept |

## Performance evidence

Every figure below is **agent-reported and independently unverified**; the #286 figures were reported by a reviewer agent. Rendering, query latency, end-to-end answers and onboarding are kept apart. No figure here is comparable with a vendor's, because no vendor publishes an end-to-end figure with a stated workload.

### Graph rendering

| Workload | Runtime | Version or kit | Concurrency | Stage | Figure | Source |
|---|---|---|---|---|---|---|
| 1,000 nodes, 2,500 links, pan and zoom in Chromium | `portal/ui/scripts/graph-benchmark.mjs` | PR #505 (kit 0.13.5) | 1 | Frame time | No published result. The script is not in the Makefile or CI; its header calls its figures planning estimates until run on the named laptop | PR #505; `docs/use-cases/kge/platform/cerebro.md:516-522` |

### Graph and warehouse query latency

| Workload | Runtime | Version or kit | Concurrency | Stage | Figure | Source |
|---|---|---|---|---|---|---|
| `whoami` doing 28 sequential GQL queries | Live Cloud Run and BigQuery, us-central1 | 0.9.5 | 1 request, sequential queries | Graph reads | About 0.55 s per query, derived from 14.2–15.9 s for 28 queries | #143 |
| Cloud Run cold start, 0 to 1 instance | Live | 0.9.5 | 1 | Startup | About 12 s | #143 |
| Search and Ask on the live portal | Live | Before 0.10.17 | Concurrent clicks | Per click | 3–12 s; 34 or more BigQuery jobs per request; retrieval 1.5–2.5 s of serial BigQuery | #285 |
| `eval_post` cold start | Live Cloud Run job, 2 vCPU, 4 GiB | 0.14.93 | 24 threads | Cache fill | 24–25 identical `GRAPH_TABLE` reads; 95 `INFORMATION_SCHEMA.COLUMNS` reads (24.3 s) | #763 |
| Warehouse jobs within `eval_post` | Live | 0.14.93 | 8 and 24 threads | Server time | Largest job 841 ms; 301 warehouse jobs total 28.4 s (8 threads) and 50.5 s (24 threads). "About 95% GIL" is the agent's inference, not a profile | #763 |

### End-to-end answers

| Workload | Runtime | Version or kit | Concurrency | Stage | Figure | Source |
|---|---|---|---|---|---|---|
| `make margin` graph-on arm, rules | Single box, local stores | PR #286 head versus `develop` | Harness default | Per question | Median 496.6 → 377.0 ms; p95 1,034.5 → 817.4 ms | PR #286 |
| 16 parallel asks, 4 principals | Local `make serve` | PR #286 | 16 | Batch | All 200 OK in 0.37 s (`develop` 0.46 s) | PR #286 |
| Cerebro, golden S06, Gemini 2.5 Flash | Live, through a local proxy | 0.14.5 | 1 | First part / end | 0.86–1.14 s / 5.25–6.11 s | #574 |
| Cerebro, 112 golden phrasings, Gemini 3.1 Pro preview | Live | 0.14.14 | 1 turn per fresh chat | First event / end | Median 11.5 s / 18.9 s (p90 17.2 / 25.7 s) | #574 |
| Cerebro, 40 rewordings | Live | 0.14.14 | 1 | First event / end | Median 14.3 s / 25.6 s | #574 |
| Context Ask, Certified, golden 20, no model calls | Live browser | 0.14.14 | 1 | Browser / backend trace | Median 22.2 s / 12.2 s | #574 |
| Rules-only Certified, golden 20 | Live | 0.14.68 | 4 workers | Per question | Median 11.53 s | #601 |
| Rules-only Certified, golden 20 | Live | 0.14.69, unpinned runtime | 4 workers | Per question | Median 10.92 s | #601 |
| Rules-only Certified, golden 20 | Live | 0.14.69, unpinned runtime | 1 (sequential) | Per question | Median 4.46 s | #601 |
| Rules-only Certified, golden 20 | Live | 0.14.69, pinned runtime | 1 (sequential) | Per question | Median 3.21 s; 1 warehouse read per question | #601 |
| Cerebro, golden 20 | Live | 0.14.68 → 0.14.69 | 4 workers | Turn total | Median 61.45 → 60.23 s; p95 90.85 → 77.17 s | #601 |
| Batch evaluation, 422 questions, rules | Live job, 2 vCPU, 4 GiB | 0.14.93 | 8 threads | Per question | p50 4.5 s, p95 38.0 s, max 71.5 s | #763 |
| Batch evaluation, 422 questions, rules | Live job | 0.14.93 | 24 threads | Per question | p50 9.5–12.1 s, p95 89.2–99.8 s, max over 270 s (timeout) | #763 |

### Onboarding and release timing

| Workload | Runtime | Version or kit | Concurrency | Stage | Figure | Source |
|---|---|---|---|---|---|---|
| 5,000 rows of 768-dimension embeddings, a GCS-staged load (synthetic table) | Live BigQuery, us-central1 | 0.9.32 | 1 load job | Load only | 28.56 s, 30.72 MB | #193 |
| A 3-line pack change: upload, sign-off, release | Live Cloud Run and BigQuery | Before 0.14.71 | `EVAL_CONCURRENCY` default | End to end | About 183 min | #729 |
| The same flow after #730 | Live | 0.14.71 | 8 | End to end | 105 min 21 s; graph load 2 min 53 s, pipeline 20 min 08 s, margin 12 min 38 s, sign-off 3 min 48 s, `eval_post` 20 min 40 s, baseline 30 min 07 s | #737 |
| The same flow after #744 | Live | 0.14.80 | Not stated | End to end | "Roughly halved", still over the 10-minute target; no stage timings (owner report; stage timings pending) | #737 |
| `eval_post` and baseline | Live job | 0.14.93 | 24 | Release | `eval_post` 13 min 21 s for 422 questions; baseline 15 min 21 s → 11 min 59 s | #763 |

Graph size behind these runs: about 4,000 node rows and 5,900 edge rows from about 92 CSV files (#729). A generation is 80 tables plus a property graph (#193). The local estate is 45,293 rows in 48 tables (`README.md:1252`).

## GCP services in use, and exit effort

"Port" means a protocol in `kge/ports.py` (listed at `kge/ports.py:1-24`) with more than one adapter. No port has an adapter for another cloud today.

| Service | Use | Behind a port? | Exit effort |
|---|---|---|---|
| Cloud Run (service, job, portal) | Runtime | No; the container images are portable | Rework: the page starts jobs through the Cloud Run Admin API (`kge/services/onboard/service.py:406-441`) |
| BigQuery warehouses | Client data and candidate versions | Yes (`kge/ports.py:124`, `:370`) | A new adapter per target warehouse; SQL dialect through sqlglot |
| BigQuery property graph (GQL) | Knowledge graph | Yes (`kge/ports.py:1234`); Ladybug alternative | A new adapter, for example Neo4j, Neptune or Spanner Graph |
| BigQuery `VECTOR_SEARCH` | Passage retrieval | Yes (`kge/ports.py:1199`) | A new adapter; re-embedding if the model changes |
| BigQuery app and session state, question runs | Access table, sessions, runs | Yes (`kge/ports.py:112`, `:516`, `:613`) | A new adapter or the file-store adapters |
| Cloud Storage | Packs, releases, uploads, staging | Yes (`kge/ports.py:662`) | Small for the store; load staging follows the warehouse |
| Vertex AI Gemini and embeddings | Plans, tagger, reader, Cerebro, vectors | Yes (`kge/ports.py:79`, `:1075`, `:1180`) | Configuration for other model APIs; re-embedding |
| Secret Manager | Password hashes, session key | No (`kge/adapters/signin/manager.py:16`) | Small rework |
| IAM, impersonation, Google ID tokens | Identity | Trusted caller only (`kge/ports.py:1361`) | Rework |
| VPC, Cloud DNS, Private Google Access | Egress boundary | No | Infrastructure rework |
| Cloud Monitoring, Logging, Trace | Alerts, telemetry | Telemetry reader is a port, but its adapter calls Cloud Trace and Monitoring (`kge/adapters/telemetry/cloud.py:18-19`) | Rework of the reader and alerts |
| QA/PROD only, not applied: Pub/Sub, Eventarc, Workflows, Cloud Scheduler, IAP, Cloud KMS, VPC Service Controls, Organisation Policy, Workforce Identity Federation | Events, perimeter, keys, IdP | No | Full infrastructure rework |

Spanner is absent from the Terraform and the code; it appears only in a comment (`kge/graph/schema.py:14`), the README (`README.md:123`) and design documents.

## Commercial facts

| Item | Value | Source |
|---|---|---|
| Production code | 155,360 physical lines in 732 files (Python, JavaScript, Terraform, CSS, shell, HTML and SQL), excluding tests, vendored and generated files | Measured with `git ls-files` at `d839b98` |
| Test code | 219,347 lines in 886 files | Same |
| Team | One human maintainer account and AI coding agents | `git shortlog` at `d839b98` |
| Change rate | 246 `kge-kit-v*` tags reachable from `d839b98`, from 17 Oct 2026 (#59) to 2 Dec 2026 (0.14.93) | Tags |
| Licence | A proprietary pilot licence; no licence fee in the repository | `LICENSE:1-10` |
| GCP run cost | No measured bill or run-cost figure for the pilot | — |
| Pilot budget alert | 100 a month in the billing account's currency, an alert threshold, not a cost estimate | `infra/pilot/variables.tf:117-121` |

The drivers of a three-year cost, with no numbers invented: engineering labour to sustain the code; Cloud Run instances (default minimum 1, raised to 5 minimum and 10 maximum by the kit's shared sign-in procedure, `README.md:1228`); BigQuery on demand or an opt-in reservation of 0–50 slots (`infra/pilot/variables.tf:123-133`); BigQuery storage of about 80 tables per graph generation, two releases kept; Vertex AI calls for plans, tagging and grading (before #737's fixes, about 585 grading calls per evaluation stage); embeddings; evaluation compute per release; Cloud Storage, Secret Manager, Cloud DNS, egress and Monitoring.

The only priced figures in the repository belong to a different, narrower scope: the document-tagging proposal's fee of $159,200 – $241,500 for 6 weeks at day rates of $2,200 – $2,800, and its post-pilot run rate of about $60,000 a year, which includes Spanner that the KGE pilot does not use (`docs/proposals/kge/agent-ready-document-tagging.md:11`, `:253-273`, `:313-318`). They are planning estimates for that engagement, not KGE's cost.

## Corrections to the Dec 3 summary

The Dec 3 research (issue #771, owner comment of 2026-12-03) is the starting point. Checked against the code at `d839b98`:

| Dec 3 claim | At `d839b98` | Detail |
|---|---|---|
| Live graph store is BigQuery's property graph with GQL (`infra/pilot/variables.tf:161`) | Confirmed | Line 161 exact |
| Spanner Graph design-only | Confirmed | No Terraform resource, no DDL |
| Ladybug local only | Confirmed | `README.md:123`, `:1222` |
| No community detection; no graph algorithms for auto-tagging | Confirmed | "community" is a catalogue attribute (`kge/compiler/catalogue.py:38`); tagging is rule or model based |
| Taxonomy as `BROADER` edges; `PARENT_OF` only in design documents | Confirmed | `meta-model.yaml:639` |
| 1,000 nodes is a drawing budget; live graph about 4,000 node rows and 5,900 edge rows | Confirmed | `docs/use-cases/kge/platform/cerebro.md:516-522`; #729 |
| "23 FIBO/BIAN/SKOS-mapped concepts" | **Corrected** | 23 preloaded concepts across 8 standards: FIBO 11, DCMI Terms 3, schema.org 2, DPV 2, PROV-O 2, DCAT 1, SKOS 1, BIAN 1 (`standards/preload.yaml:50`; `README.md:233`) |
| GCP services in use include Workflows, Scheduler, Eventarc, Pub/Sub, IAP, VPC-SC and KMS | **Corrected** | Those exist only in unapplied QA/PROD Terraform; the pilot has none of them (`README.md:1220`). The list omitted Artifact Registry, VPC and Cloud DNS, billing budgets, Workload Identity Federation for the deployer, optional Cloud Trace and Dialogflow |
| Only the graph store and model provider sit behind ports | **Corrected** | Warehouse, retrieval, app and session state, question runs, object store, embeddings, document reader and trusted caller are also ports (`kge/ports.py:1-24`); none has a non-GCP cloud adapter |
| Keep building deployment with VPC-SC, CMEK and workforce identity | **Corrected** | Written in PROD Terraform only, unapplied and needing an organisation; KGE does not consume IdP identity |
| Ossie export | Not built | Ossie import only (`kge/estate/semantic.py:466`) |
| "About 310k code lines" | **Corrected (definition)** | Production code is 155,360 lines; with tests, 374,707; Python and JavaScript non-blank lines, 314,996 |
| #601: Certified median 11.53 s to 3.21 s on 0.14.69 | **Corrected** | 11.53 s is 0.14.68 at 4 workers; 3.21 s is 0.14.69, sequential, pinned. Like for like at 4 workers: 11.53 → 10.92 s |
| #729/#737: graph load 2 min 53 s | Confirmed, with scope | The `kge.graph.load` sub-stage on 0.14.71; the load step also held the pipeline (20 min 08 s) |
| #763: p50/p95 4.5/38.0 s; about 95% GIL | Confirmed, with scope | At 8 threads; "95% GIL" is inferred, not profiled |
| #193: 5,000 chunks loaded in 28.56 s | Confirmed, with scope | A synthetic load of 5,000 embedded rows, not an onboarding |
| Onboarding under 10 minutes on 0.14.80 is an owner report | **Corrected** | #737 records that 0.14.80 "roughly halved" the time and still exceeded the 10-minute target |
| The Dec 3 binary count of 50 rows | Not comparable | The Dec 3 table used different rows; this comparison gives no counts (owner decision 4) |
| FDE KGE has no certifications, named customers, analyst standing or funding | Confirmed | Row 10.4 |
