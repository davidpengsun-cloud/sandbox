# The pilot, planned and applied against stand-in providers: no account, no network, nothing created.
#
#   terraform init -backend=false && terraform test -var-file=example.tfvars
#
# example.tfvars gives the placeholders every run starts from; a run's own variables override them. A stand-in makes up
# what Google would compute; where the provider checks a value's form (an IAM member, a service account's name), the
# stand-in gives one of that form.

mock_provider "google-beta" {
  mock_resource "google_project_service_identity" {
    defaults = {
      email  = "service-0@gcp-sa-aiplatform.iam.gserviceaccount.com"
      member = "serviceAccount:service-0@gcp-sa-aiplatform.iam.gserviceaccount.com"
    }
  }
}

mock_provider "google" {
  mock_data "google_project" {
    defaults = {
      number = "0"
    }
  }
  mock_resource "google_service_account" {
    defaults = {
      email  = "stand-in@your-pilot-project-id.iam.gserviceaccount.com"
      member = "serviceAccount:stand-in@your-pilot-project-id.iam.gserviceaccount.com"
      name   = "projects/your-pilot-project-id/serviceAccounts/stand-in@your-pilot-project-id.iam.gserviceaccount.com"
    }
  }
}

run "the_pilot_deploys_kge_portal_and_one_job_for_meridian" {
  assert {
    condition     = module.run["meridian"].scaling.min_instance_count == 1 && module.run["meridian"].scaling.max_instance_count == 10
    error_message = "The BigQuery Knowledge API defaults to one warm instance and at most ten."
  }
  assert {
    condition     = module.run["meridian"].secret_versions.SESSION_SECRET == "1" && module.run["meridian"].secret_versions.SIGNIN_PASSWORDS == "latest"
    error_message = "The session key is pinned; the password source keeps its live version."
  }
  assert {
    condition = toset(keys(module.portal["meridian"].env)) == toset([
      "PROFILE", "PORTAL_BACKEND", "KGE_URL", "KGE_AUDIENCE", "KGE_CALLER_AUDIENCE", "BIGQUERY_PROJECT", "BIGQUERY_DATASET_PREFIX",
      "PORTAL_TABLE_QUERY", "PORTAL_TABLE_PREVIEW", "PORTAL_DQ_FILTERS", "PORTAL_ASK_GUIDE", "PORTAL_USE_CASE_EXPORT", "PORTAL_ASK_PROVIDER", "PORTAL_ASK_MODEL", "PORTAL_ASK_MODEL_PROVIDER", "PORTAL_LOGO_TITLE", "PORTAL_CLIENT_NAME", "PORTAL_PRODUCT_NAME", "PORTAL_PRODUCT_LONG_NAME", "PORTAL_PRODUCT_SUBTITLE", "PORTAL_CONTEXT_ASK_TITLE", "PORTAL_CONTEXT_ASK_SUBTITLE", "PORTAL_KNOWLEDGE_HOME", "PORTAL_APP_CERTIFY", "PORTAL_APP_CONTEXT", "PORTAL_APP_DISCOVER", "PORTAL_APP_CEREBRO", "PORTAL_CEREBRO_NAME", "PORTAL_CONVERSATIONS_URL", "PORTAL_ASK_TIMEOUT", "PORTAL_KGE_TIMEOUT", "PORTAL_SEARCH_TIMEOUT", "TRACING", "TRACE_CLIENT_ID", "TRACE_PROPAGATE_TO",
      "LANGSMITH_TRACING", "LANGSMITH_TRACING_V2", "LANGCHAIN_TRACING", "LANGCHAIN_TRACING_V2", "LANGSMITH_OTEL_ENABLED", "LANGCHAIN_OTEL_ENABLED", "LANGSMITH_GATEWAY", "DO_NOT_TRACK"
    ]) && module.run["meridian"].env.CLIENT_NAME == "Client" && module.run["meridian"].env.PRODUCT_NAME == "ALTA" && module.portal["meridian"].env.PORTAL_PRODUCT_NAME == "ALTA" && module.portal["meridian"].env.PORTAL_PRODUCT_LONG_NAME == "ALTA: AI-powered Library for Trusted Assets" && module.portal["meridian"].env.PORTAL_PRODUCT_SUBTITLE == "Search curated data assets, see how fresh and trustworthy each one is, and request access from the people who own it." && module.portal["meridian"].env.PORTAL_CONTEXT_ASK_TITLE == "Ask a governed question" && module.portal["meridian"].env.PORTAL_CONTEXT_ASK_SUBTITLE == "Certified definitions and figures, answered only from data you may read." && module.portal["meridian"].env.PORTAL_TABLE_QUERY == "off" && module.portal["meridian"].env.PORTAL_TABLE_PREVIEW == "off" && module.portal["meridian"].env.PORTAL_DQ_FILTERS == "on" && module.portal["meridian"].env.PORTAL_ASK_GUIDE == "on" && module.portal["meridian"].env.PORTAL_USE_CASE_EXPORT == "on" && module.portal["meridian"].env.PORTAL_ASK_PROVIDER == "kge" && module.portal["meridian"].env.PORTAL_ASK_MODEL == "" && module.portal["meridian"].env.PORTAL_ASK_MODEL_PROVIDER == "vertex" && module.portal["meridian"].env.PORTAL_LOGO_TITLE == "off" && module.portal["meridian"].env.PORTAL_CLIENT_NAME == "Client" && alltrue([for name in ["PORTAL_KNOWLEDGE_HOME", "PORTAL_APP_CERTIFY", "PORTAL_APP_CONTEXT", "PORTAL_APP_DISCOVER", "PORTAL_APP_CEREBRO"] : module.portal["meridian"].env[name] == "on"]) && module.portal["meridian"].env.PORTAL_CEREBRO_NAME == "Cerebro" && module.portal["meridian"].env.LANGSMITH_TRACING == "false"
    error_message = "The ALTA home and all apps, Cerebro too, default to on, the product is named ALTA, Cerebro is named Cerebro; an unset Certify URL is not passed."
  }
  assert {
    condition     = keys(module.run) == ["meridian"]
    error_message = "One client by default, meridian: got ${jsonencode(keys(module.run))}."
  }
  assert {
    condition     = module.run["meridian"].service_name == "kge-meridian" && module.run["meridian"].job_name == "kge-meridian"
    error_message = "Meridian's service and job are kge-meridian."
  }

  assert {
    condition     = module.portal["meridian"].service_name == "kge-portal-meridian" && module.portal["meridian"].service_account == module.identity.service_accounts["meridian"].service && module.portal["meridian"].container_port == 8080
    error_message = "Meridian's portal is a separate service on port 8080, running as the client's KGE service account."
  }

  assert {
    condition     = module.portal["meridian"].env.PORTAL_BACKEND == "bigquery" && module.portal["meridian"].env.KGE_URL == module.run["meridian"].service_uri && module.portal["meridian"].env.KGE_AUDIENCE == module.run["meridian"].service_uri && module.portal["meridian"].env.BIGQUERY_DATASET_PREFIX == "kge" && length(module.portal["meridian"].kge_invoker) == 0
    error_message = "The portal uses the client's warehouse dataset and reaches KGE server to server."
  }
  assert {
    condition     = module.run["meridian"].env.TRUSTED_CALLER_EMAIL == module.identity.service_accounts["meridian"].service && module.run["meridian"].env.TRUSTED_CALLER_AUDIENCE == format("%s://kge-meridian-%s.europe-west2.run.app", "https", module.project.number) && module.portal["meridian"].env.KGE_CALLER_AUDIENCE == module.run["meridian"].env.TRUSTED_CALLER_AUDIENCE && !contains(keys(module.run["meridian"].job_env), "TRUSTED_CALLER_EMAIL")
    error_message = "KGE trusts the portal's service account's ID token for its own address, the audience the portal mints its caller token for; the job trusts no caller: ${jsonencode([module.run["meridian"].env, module.portal["meridian"].env])}."
  }
  assert {
    condition     = module.run["meridian"].profile == "meridian" && module.run["meridian"].env.PROFILE == "meridian" && module.run["meridian"].job_env.PROFILE == "meridian"
    error_message = "The service and the job serve the meridian profile, the client's id."
  }
  assert {
    condition     = module.run["meridian"].env.STORE_URL == "gs://your-pilot-project-id-kge-store" && module.run["meridian"].env.SIGNIN == "passwords" && !contains(keys(module.run["meridian"].env), "LANDING_URL")
    error_message = "The service reads the store, signs people in with passwords, and never reads the landing: ${jsonencode(module.run["meridian"].env)}."
  }
  assert {
    condition     = module.run["meridian"].job_env.STORE_URL == "gs://your-pilot-project-id-kge-store" && module.run["meridian"].job_env.LANDING_URL == "gs://your-pilot-project-id-kge-meridian-landing" && !contains(keys(module.run["meridian"].job_env), "SIGNIN")
    error_message = "The job reads and writes the store and meridian's landing bucket: ${jsonencode(module.run["meridian"].job_env)}."
  }
  assert {
    condition     = toset(keys(module.run["meridian"].env)) == toset(concat(["PROFILE", "CLIENT_NAME", "PRODUCT_NAME", "SIGNIN", "STORE_URL", "TRACING", "TMP_URL", "EGRESS_ALLOWED", "TRUSTED_CALLER_EMAIL", "TRUSTED_CALLER_AUDIENCE", "VERTEX_PROJECT", "VERTEX_REGION", "RUN_REGION", "BIGQUERY_PROJECT", "BIGQUERY_DATASET_PREFIX", "MODEL_TIMEOUT", "MODEL_TOTAL_TIMEOUT", "MODEL_REQUEST_TIMEOUT", "QUESTION_RUN_TIMEOUT", "QUESTION_POLL_SECONDS", "QUESTION_START_WAIT", "ONBOARD_REJECT"], ["MODEL_PROVIDER", "MODEL_NAME", "MODEL_HIGH_PROVIDER", "MODEL_HIGH_NAME", "MODEL_MEDIUM_PROVIDER", "MODEL_MEDIUM_NAME", "MODEL_LOW_PROVIDER", "MODEL_LOW_NAME", "TAGGER_PROVIDER", "TAGGER_MODEL_TIER", "EMBEDDING_PROVIDER", "VERTEX_EMBEDDING_MODEL", "EMBEDDING_DIM", "WAREHOUSE_BACKEND", "RETRIEVAL_BACKEND", "APP_STATE_BACKEND", "GRAPH_STORE", "DOCUMENT_READER"])) && toset(keys(module.run["meridian"].job_env)) == toset(concat(["PROFILE", "STORE_URL", "LANDING_URL", "TRACING", "TMP_URL", "EGRESS_ALLOWED", "VERTEX_PROJECT", "VERTEX_REGION", "RUN_REGION", "BIGQUERY_PROJECT", "BIGQUERY_DATASET_PREFIX", "MODEL_TIMEOUT", "MODEL_TOTAL_TIMEOUT", "MODEL_REQUEST_TIMEOUT"], ["MODEL_PROVIDER", "MODEL_NAME", "MODEL_HIGH_PROVIDER", "MODEL_HIGH_NAME", "MODEL_MEDIUM_PROVIDER", "MODEL_MEDIUM_NAME", "MODEL_LOW_PROVIDER", "MODEL_LOW_NAME", "TAGGER_PROVIDER", "TAGGER_MODEL_TIER", "EMBEDDING_PROVIDER", "VERTEX_EMBEDDING_MODEL", "EMBEDDING_DIM", "WAREHOUSE_BACKEND", "RETRIEVAL_BACKEND", "APP_STATE_BACKEND", "GRAPH_STORE", "DOCUMENT_READER"]))
    error_message = "The service's and the job's settings are these and the pilot's GCP-native ones, and no others (beside the service's secrets)."
  }
  assert {
    condition     = module.run["meridian"].env.TMP_URL == "gs://your-pilot-project-id-kge-tmp" && module.run["meridian"].job_env.TMP_URL == "gs://your-pilot-project-id-kge-tmp"
    error_message = "The service and the job write scratch files to the tmp bucket: ${jsonencode([module.run["meridian"].env, module.run["meridian"].job_env])}."
  }
  assert {
    condition     = tolist(module.run["meridian"].job_args) == tolist(["onboard-request"])
    error_message = "The job always validates and runs the request in the store."
  }
  assert {
    condition     = tolist(module.run["meridian"].invokers) == tolist(["allUsers"]) && module.run["meridian"].env.SIGNIN == "passwords"
    error_message = "The pilot's page is public by default, reached by anyone and signed in to by its own usernames and passwords."
  }
  assert {
    condition     = tolist(module.observability.uptime_accepts["meridian"]) == tolist(["STATUS_CLASS_2XX"])
    error_message = "A public page is up when it serves: a 2xx alone."
  }
  assert {
    condition     = module.observability.uptime_paths["meridian"] == "/health"
    error_message = "The uptime check uses the service's liveness endpoint."
  }
  assert {
    condition     = module.bigquery.default_table_expiration_ms["kge_meridian_candidates"] == 7 * 24 * 60 * 60 * 1000 && module.bigquery.default_table_expiration_ms["kge_meridian_graph"] == null && module.bigquery.default_table_expiration_ms["kge_meridian_warehouses"] == null
    error_message = "A table in the candidates dataset expires after 7 days, the backstop for an improvement run that crashes before it drops its candidate; the graph and the warehouses never expire."
  }
  assert {
    condition     = module.bigquery.descriptions == { kge_meridian_warehouses = "meridian's warehouses.", kge_meridian_graph = "meridian's graph and chunk vectors.", kge_meridian_candidates = "meridian's candidates: a candidate's graph and chunks, which nothing serves." }
    error_message = "Each dataset's description names its own kind: the candidates dataset is never described as warehouses."
  }
}

run "five_to_ten_instances_share_the_pinned_key_version" {
  variables {
    min_instances       = 5
    max_instances       = 10
    session_key_version = "7"
  }
  assert {
    condition     = module.run["meridian"].scaling.min_instance_count == 5 && module.run["meridian"].scaling.max_instance_count == 10 && module.run["meridian"].secret_versions.SESSION_SECRET == "7"
    error_message = "The installer's minimum and explicit key version reach the 5–10 instance API."
  }
}

run "a_moving_session_key_version_is_refused" {
  command = plan
  variables {
    session_key_version = "latest"
  }
  expect_failures = [var.session_key_version]
}

# Issue #69: an organisation whose domain-restricted sharing (constraints/iam.allowedPolicyMemberDomains) refuses allUsers
# keeps the page private and names who may invoke it.
run "the_pilot_is_gcp_native_by_default" {
  assert {
    condition = alltrue([for env in [module.run["meridian"].env, module.run["meridian"].job_env] : (
      env.VERTEX_REGION == "global" &&
      env.MODEL_PROVIDER == "vertex-gemini" && env.MODEL_NAME == "gemini-3.8-flash" &&
      env.MODEL_HIGH_PROVIDER == "vertex-gemini" && env.MODEL_HIGH_NAME == "gemini-3.1-pro-preview" &&
      env.MODEL_MEDIUM_PROVIDER == "vertex-gemini" && env.MODEL_MEDIUM_NAME == "gemini-3.8-flash" &&
      env.MODEL_LOW_PROVIDER == "vertex-gemini" && env.MODEL_LOW_NAME == "gemini-3.5-flash-lite" &&
      env.TAGGER_PROVIDER == "model" && env.TAGGER_MODEL_TIER == "medium" &&
      env.EMBEDDING_PROVIDER == "vertex" && env.VERTEX_EMBEDDING_MODEL == "gemini-embedding-001" && env.EMBEDDING_DIM == "768" &&
      env.WAREHOUSE_BACKEND == "bigquery" && env.RETRIEVAL_BACKEND == "bigquery" && env.APP_STATE_BACKEND == "bigquery" &&
      env.GRAPH_STORE == "bigquery" && env.DOCUMENT_READER == "gemini"
    )])
    error_message = "The service and the job run the validated GCP-native configuration by default (issue #95)."
  }
}

run "app_env_overrides_one_pilot_setting_and_keeps_the_rest" {
  variables {
    app_env = { MODEL_NAME = "another-model" }
  }
  assert {
    condition     = module.run["meridian"].env.MODEL_NAME == "another-model" && module.run["meridian"].job_env.MODEL_NAME == "another-model" && module.run["meridian"].env.WAREHOUSE_BACKEND == "bigquery"
    error_message = "app_env wins over pilot_env setting by setting, and the others stay."
  }
}

run "tracing_is_stored_by_default_on_the_service_and_the_portal_and_never_on_the_job" {
  command = plan
  assert {
    condition     = alltrue([for c, r in module.run : r.env.TRACING == "store" && r.job_env.TRACING == "off" && module.portal[c].env.TRACING == "store" && !contains(keys(r.env), "TRACE_PROPAGATE_TO") && !contains(keys(r.job_env), "TRACE_PROPAGATE_TO") && module.portal[c].env.TRACE_CLIENT_ID == c && module.portal[c].env.TRACE_PROPAGATE_TO == module.portal[c].env.KGE_URL])
    error_message = "By default each client's service and portal keep traces (TRACING = store), and the job has TRACING = off; the portal sends trace context to its own KGE alone (TRACE_PROPAGATE_TO = KGE_URL) and KGE to nobody: ${jsonencode([module.run["meridian"].env, module.run["meridian"].job_env, module.portal["meridian"].env])}."
  }
}

run "tracing_mode_off_disables_tracing_on_service_and_portal" {
  command = plan
  variables {
    tracing_mode = "off"
  }
  assert {
    condition     = alltrue([for c, r in module.run : r.env.TRACING == "off" && module.portal[c].env.TRACING == "off" && r.job_env.TRACING == "off"])
    error_message = "Setting tracing_mode = off disables tracing on the service and portal while jobs remain untraced."
  }
}

run "tracing_modes_cannot_be_mistyped" {
  command = plan
  variables {
    tracing_mode = "stored"
  }
  expect_failures = [var.tracing_mode]
}

run "tracing_true_sends_the_service_and_the_portal_to_cloud_trace" {
  command = plan
  variables {
    clients = ["meridian", "thornbury"]
    tracing = true
  }
  assert {
    condition     = keys(module.run) == ["meridian", "thornbury"] && alltrue([for c, r in module.run : r.env.TRACING == "cloudtrace" && r.job_env.TRACING == "off" && module.portal[c].env.TRACING == "cloudtrace"])
    error_message = "With tracing = true each client's service and portal export to Cloud Trace (TRACING = cloudtrace), and the job is not traced: ${jsonencode([module.run["meridian"].env, module.run["meridian"].job_env, module.portal["meridian"].env])}."
  }
}

run "each_client_account_may_write_traces_and_the_pilot_enables_cloud_trace" {
  assert {
    condition     = contains(module.identity.client_project_grants["meridian"].service, "roles/cloudtrace.agent") && contains(module.identity.client_project_grants["meridian"].job, "roles/cloudtrace.agent")
    error_message = "Each client's service account, which the portal runs as too, and its job account hold roles/cloudtrace.agent: ${jsonencode(module.identity.client_project_grants)}."
  }
  assert {
    condition     = contains(module.project.services, "cloudtrace.googleapis.com") && contains(module.project.services, "telemetry.googleapis.com")
    error_message = "The pilot enables Cloud Trace and the Telemetry API, whose OTLP endpoint takes the traces: ${jsonencode(module.project.services)}."
  }
}

run "an_empty_pilot_env_leaves_only_the_shared_settings" {
  variables {
    pilot_env = {}
  }
  assert {
    condition     = toset(keys(module.run["meridian"].env)) == toset(["PROFILE", "CLIENT_NAME", "PRODUCT_NAME", "SIGNIN", "STORE_URL", "TRACING", "TMP_URL", "EGRESS_ALLOWED", "TRUSTED_CALLER_EMAIL", "TRUSTED_CALLER_AUDIENCE", "VERTEX_PROJECT", "VERTEX_REGION", "RUN_REGION", "BIGQUERY_PROJECT", "BIGQUERY_DATASET_PREFIX", "MODEL_TIMEOUT", "MODEL_TOTAL_TIMEOUT", "MODEL_REQUEST_TIMEOUT", "QUESTION_RUN_TIMEOUT", "QUESTION_POLL_SECONDS", "QUESTION_START_WAIT", "ONBOARD_REJECT"]) && toset(keys(module.run["meridian"].job_env)) == toset(["PROFILE", "STORE_URL", "LANDING_URL", "TRACING", "TMP_URL", "EGRESS_ALLOWED", "VERTEX_PROJECT", "VERTEX_REGION", "RUN_REGION", "BIGQUERY_PROJECT", "BIGQUERY_DATASET_PREFIX", "MODEL_TIMEOUT", "MODEL_TOTAL_TIMEOUT", "MODEL_REQUEST_TIMEOUT"])
    error_message = "With pilot_env = {} the image runs on its own defaults, given only the shared settings and the time limits, at the image's own values."
  }
}

run "a_private_page_is_invoked_by_the_members_named_alone" {
  variables {
    public   = false
    invokers = ["domain:example.com", "group:pilot@example.com"]
  }
  assert {
    condition     = toset(module.run["meridian"].invokers) == toset(["domain:example.com", "group:pilot@example.com"])
    error_message = "A private page grants roles/run.invoker to the invokers named, never allUsers: got ${jsonencode(module.run["meridian"].invokers)}."
  }
  assert {
    condition     = module.run["meridian"].env.SIGNIN == "passwords"
    error_message = "Behind Cloud Run's IAM the page still signs people in itself."
  }
  assert {
    condition     = toset(module.observability.uptime_accepts["meridian"]) == toset(["STATUS_CLASS_2XX", "STATUS_CLASS_4XX"])
    error_message = "Google's uptime checkers are not invokers: a private page's 403 to them counts as up, not as the page down."
  }
}

run "a_private_page_with_no_invokers_grants_no_one" {
  command = plan
  variables {
    public = false
  }
  assert {
    condition     = module.portal["meridian"].kge_invoker == [{ service = "kge-meridian", role = "roles/run.invoker", member = "serviceAccount:${module.identity.service_accounts["meridian"].service}" }]
    error_message = "With a private page the portal, as the client's service account, may invoke its paired KGE service alone."
  }
  assert {
    condition     = length(module.run["meridian"].invokers) == 0
    error_message = "No invoker named, no one is granted roles/run.invoker on the service."
  }
}

run "an_invoker_that_is_not_an_iam_member_is_refused" {
  command = plan
  variables {
    public   = false
    invokers = ["allUsers"]
  }
  expect_failures = [var.invokers]
}

run "all_authenticated_users_is_refused_as_an_invoker" {
  command = plan
  variables {
    public   = false
    invokers = ["allAuthenticatedUsers"]
  }
  expect_failures = [var.invokers]
}

run "a_principal_invoker_is_granted" {
  variables {
    public   = false
    invokers = ["principal://agents.global.org-<ORG_ID>.system.id.goog/resources/aiplatform/projects/<PROJECT_NUMBER>/locations/global/agents/<AGENT_ID>"]
  }
  assert {
    condition     = tolist(module.run["meridian"].invokers) == tolist(["principal://agents.global.org-<ORG_ID>.system.id.goog/resources/aiplatform/projects/<PROJECT_NUMBER>/locations/global/agents/<AGENT_ID>"])
    error_message = "A private page grants roles/run.invoker to a principal:// invoker: got ${jsonencode(module.run["meridian"].invokers)}."
  }
}

run "a_principal_set_invoker_is_granted" {
  variables {
    public   = false
    invokers = ["principalSet://iam.googleapis.com/locations/global/workforcePools/example/group/example"]
  }
  assert {
    condition     = tolist(module.run["meridian"].invokers) == tolist(["principalSet://iam.googleapis.com/locations/global/workforcePools/example/group/example"])
    error_message = "A private page grants roles/run.invoker to a principalSet:// invoker: got ${jsonencode(module.run["meridian"].invokers)}."
  }
}

run "a_principal_without_the_url_form_is_refused" {
  command = plan
  variables {
    public   = false
    invokers = ["principal:not-a-url"]
  }
  expect_failures = [var.invokers]
}

run "invokers_on_a_public_page_are_refused" {
  command = plan
  variables {
    invokers = ["domain:example.com"]
  }
  expect_failures = [var.invokers]
}

run "the_pilot_declares_two_services_and_one_job" {
  command = plan
  module {
    source = "../tests/declared"
  }
  variables {
    config = "pilot"
  }
  assert {
    condition     = output.declarations["google_cloud_run_v2_service"] == 2 && output.declarations["google_cloud_run_v2_job"] == 1
    error_message = "KGE and portal Cloud Run services and one KGE job are declared once per client."
  }
}

run "service_session_state_is_client_scoped" {
  assert {
    condition     = module.storage.grants["store/meridian-service-session"].role == "roles/storage.objectUser" && module.storage.grants["store/meridian-service-session"].member == module.identity.service_accounts["meridian"].service_member && module.storage.grants["store/meridian-service-session"].conditions[0].expression == "resource.name == \"projects/_/buckets/your-pilot-project-id-kge-store/objects/access/meridian/identity/session-state.json\""
    error_message = "The service may merge only its client's session-state object."
  }
}

run "no_bucket_is_public" {
  assert {
    condition     = module.storage.store_bucket == "your-pilot-project-id-kge-store" && module.storage.landing_buckets["meridian"] == "your-pilot-project-id-kge-meridian-landing" && module.storage.tmp_bucket == "your-pilot-project-id-kge-tmp" && output.tmp_bucket == module.storage.tmp_bucket
    error_message = "Three buckets: the store, meridian's landing bucket and the tmp bucket."
  }
  assert {
    condition     = length(module.storage.public_access_prevention) == 3 && alltrue([for b, p in module.storage.public_access_prevention : p == "enforced"])
    error_message = "Every bucket, the store, meridian's landing bucket and the tmp bucket, enforces public access prevention."
  }
  assert {
    condition     = alltrue(values(module.storage.uniform_bucket_level_access))
    error_message = "Every bucket is IAM only: no object ACL can open an object to the public."
  }
  assert {
    condition     = length(setintersection(toset(module.storage.members), ["allUsers", "allAuthenticatedUsers"])) == 0
    error_message = "No bucket grants anything to allUsers or allAuthenticatedUsers."
  }
  assert {
    condition     = module.storage.grants["store/meridian-service-pack"].role == "roles/storage.objectUser" && module.storage.grants["store/meridian-service-pack"].conditions[0].expression == "resource.name.startsWith(\"projects/_/buckets/your-pilot-project-id-kge-store/objects/clients/meridian/units/\") || resource.name.startsWith(\"projects/_/buckets/your-pilot-project-id-kge-store/objects/clients/meridian/onboard/\")"
    error_message = "Meridian's service may overwrite only its unit drafts and onboarding markers."
  }
  assert {
    condition     = module.storage.grants["store/meridian-job"].role == "roles/storage.objectAdmin" && length(module.storage.grants["store/meridian-job"].conditions) == 0 && !contains(keys(module.storage.grants), "store/meridian-job-registry")
    error_message = "The job retains one unconditional, store-wide objectAdmin grant."
  }
  assert {
    condition     = module.run["meridian"].job_executor.role == "roles/run.invoker" && module.run["meridian"].job_executor.name == module.run["meridian"].job_name
    error_message = "Meridian's service may invoke only Meridian's job, without overrides."
  }
  assert {
    condition     = length(setintersection(toset(module.identity.client_project_grants["meridian"].service), ["roles/storage.objectUser", "roles/run.invoker"])) == 0
    error_message = "Neither scoped service grant is made at project level."
  }
}

run "the_tmp_bucket_deletes_after_seven_days_and_each_client_reaches_its_own_prefix_alone" {
  assert {
    condition     = module.storage.public_access_prevention["your-pilot-project-id-kge-tmp"] == "enforced" && module.storage.uniform_bucket_level_access["your-pilot-project-id-kge-tmp"]
    error_message = "The tmp bucket enforces public access prevention and is IAM only, with no ACLs."
  }
  assert {
    condition     = length(module.storage.lifecycle_rules["your-pilot-project-id-kge-tmp"]) == 1 && module.storage.lifecycle_rules["your-pilot-project-id-kge-tmp"][0].action == "Delete" && module.storage.lifecycle_rules["your-pilot-project-id-kge-tmp"][0].age == 7 && module.storage.lifecycle_rules["your-pilot-project-id-kge-tmp"][0].days_since_noncurrent_time == null && !module.storage.versioning["your-pilot-project-id-kge-tmp"]
    error_message = "The tmp bucket deletes each object 7 days after it was made, and keeps no versions: ${jsonencode(module.storage.lifecycle_rules)}."
  }
  assert {
    condition     = module.storage.versioning["your-pilot-project-id-kge-store"] && length(module.storage.lifecycle_rules["your-pilot-project-id-kge-store"]) == 3 && length([for r in module.storage.lifecycle_rules["your-pilot-project-id-kge-store"] : r if r.days_since_noncurrent_time == 30 && r.age == null]) == 1 && toset([for r in module.storage.lifecycle_rules["your-pilot-project-id-kge-store"] : r.with_state if r.age == 7 && try(toset(r.matches_prefix), toset([])) == toset(["traces/"])]) == toset(["LIVE", "ARCHIVED"])
    error_message = "The store retains non-trace versions for 30 days and expires both live and archived trace generations after seven days."
  }
  assert {
    condition     = toset([for k, g in module.storage.grants : k if g.bucket == "your-pilot-project-id-kge-tmp"]) == toset(["_tmp/meridian-service", "_tmp/meridian-job", "_tmp/meridian-service-bucket-viewer", "_tmp/meridian-job-bucket-viewer", "_tmp/model-reader"])
    error_message = "Only meridian's service and job, and Vertex AI's service agent for the document reader, hold a grant on the tmp bucket: ${jsonencode(module.storage.grants)}."
  }
  assert {
    condition     = toset([for k, g in module.storage.grants : { role = g.role, member = g.member, conditioned = length(g.conditions) > 0 } if g.bucket == "your-pilot-project-id-kge-tmp"]) == toset(concat(flatten([for who in ["service", "job"] : [{ role = "roles/storage.objectUser", member = module.storage.grants["_tmp/meridian-${who}"].member, conditioned = true }, { role = "roles/storage.bucketViewer", member = module.storage.grants["_tmp/meridian-${who}"].member, conditioned = false }]]), [{ role = "roles/storage.objectViewer", member = google_project_service_identity.aiplatform.member, conditioned = true }]))
    error_message = "The tmp bucket's grants are, for each of meridian's service and job, objectUser conditioned and bucketViewer unconditioned, and Vertex AI's service agent's objectViewer conditioned on tmp/, and nothing else: never a custom role, a conditioned bucketViewer, or an unconditioned role that lists its objects (legacyBucketReader, objectViewer): ${jsonencode(module.storage.grants)}."
  }
  assert {
    condition     = module.storage.grants["_tmp/model-reader"].member == google_project_service_identity.aiplatform.member && google_project_service_identity.aiplatform.service == "aiplatform.googleapis.com" && google_project_service_identity.aiplatform.member == "serviceAccount:service-0@gcp-sa-aiplatform.iam.gserviceaccount.com" && module.storage.grants["_tmp/model-reader"].conditions == [{ title = "model-reader-tmp", expression = "resource.name.startsWith(\"projects/_/buckets/your-pilot-project-id-kge-tmp/objects/tmp/\")" }]
    error_message = "Vertex AI's service agent, made by google-beta's service identity, reads objects under tmp/ alone, so the Gemini reader can send a large file by its gs:// address."
  }
  assert {
    condition     = alltrue([for who in ["service", "job"] : module.storage.grants["_tmp/meridian-${who}"].role == "roles/storage.objectUser" && module.storage.grants["_tmp/meridian-${who}"].conditions == [{ title = "meridian-${who}-tmp", expression = "resource.name.startsWith(\"projects/_/buckets/your-pilot-project-id-kge-tmp/objects/tmp/meridian/\")" }]])
    error_message = "Meridian's service and job hold objectUser on tmp/meridian/ alone."
  }
  assert {
    condition     = module.storage.grants["_tmp/meridian-service"].member == module.identity.service_accounts["meridian"].service_member && module.storage.grants["_tmp/meridian-job"].member == module.identity.service_accounts["meridian"].job_member
    error_message = "The tmp grants are meridian's service's and job's own accounts."
  }
}

run "each_client_reaches_its_own_tmp_prefix_and_no_other" {
  command = plan
  variables {
    clients = ["thornbury", "meridian"]
  }
  assert {
    condition     = toset([for k, g in module.storage.grants : k if g.bucket == "your-pilot-project-id-kge-tmp"]) == toset(concat(flatten([for c in ["meridian", "thornbury"] : [for who in ["service", "job"] : ["_tmp/${c}-${who}", "_tmp/${c}-${who}-bucket-viewer"]]]), ["_tmp/model-reader"]))
    error_message = "Each client's service and job, and Vertex AI's service agent, and no one else, hold a grant on the tmp bucket."
  }
  assert {
    condition     = toset([for k, g in module.storage.grants : { grant = k, role = g.role, conditioned = length(g.conditions) > 0 } if g.bucket == "your-pilot-project-id-kge-tmp"]) == toset(concat(flatten([for c in ["meridian", "thornbury"] : [for who in ["service", "job"] : [{ grant = "_tmp/${c}-${who}", role = "roles/storage.objectUser", conditioned = true }, { grant = "_tmp/${c}-${who}-bucket-viewer", role = "roles/storage.bucketViewer", conditioned = false }]]]), [{ grant = "_tmp/model-reader", role = "roles/storage.objectViewer", conditioned = true }]))
    error_message = "Each client's service and job hold objectUser conditioned and bucketViewer unconditioned on the tmp bucket, Vertex AI's service agent objectViewer conditioned, and no other role there."
  }
  assert {
    condition     = alltrue(flatten([for c in ["meridian", "thornbury"] : [for who in ["service", "job"] : module.storage.grants["_tmp/${c}-${who}"].role == "roles/storage.objectUser" && length(module.storage.grants["_tmp/${c}-${who}"].conditions) == 1 && module.storage.grants["_tmp/${c}-${who}"].conditions[0].expression == "resource.name.startsWith(\"projects/_/buckets/your-pilot-project-id-kge-tmp/objects/tmp/${c}/\")"]]))
    error_message = "Each client's grant is conditioned on its own tmp/<client>/ prefix alone."
  }
  assert {
    condition     = module.run["thornbury"].env.TMP_URL == module.run["meridian"].env.TMP_URL && module.run["thornbury"].job_env.TMP_URL == "gs://your-pilot-project-id-kge-tmp"
    error_message = "One tmp bucket for every client, as the store is."
  }
}

run "no_bucket_is_public_whatever_the_variables" {
  command = plan
  module {
    source = "../tests/declared"
  }
  variables {
    config = "pilot"
  }
  assert {
    condition     = length([for t in output.resource_types : t if can(regex("^google_storage_(.*_acl|.*_access_control)$", t))]) == 0
    error_message = "No bucket or object ACL is declared: bucket access is IAM, granted in the storage module alone."
  }
  assert {
    condition     = contains(keys(output.declared_in), "google_storage_bucket_iam_member") && alltrue([for t, files in output.declared_in : toset(files) == toset(["modules/storage/main.tf"]) if can(regex("^google_storage_bucket_iam_", t))])
    error_message = "Bucket IAM is declared in the storage module alone, whose members the run above checks."
  }
  assert {
    condition     = !contains(output.resource_types, "google_project_iam_custom_role")
    error_message = "The pilot declares no custom role: one made in the same apply is not yet known to Cloud Storage when a bucket grant names it, so the tmp bucket's grants use predefined roles."
  }
}

run "the_pilot_has_no_pubsub_eventarc_scheduler_or_iap" {
  command = plan
  module {
    source = "../tests/declared"
  }
  variables {
    config = "pilot"
  }
  assert {
    condition     = length([for t in output.resource_types : t if can(regex("^google_(pubsub|eventarc|cloud_scheduler|workflows|iap)_", t))]) == 0
    error_message = "The pilot and its modules declare no Pub/Sub, Eventarc, Cloud Scheduler, Workflows or IAP resource."
  }
  assert {
    condition     = !output.iap_switched_on
    error_message = "Nothing in the pilot or its modules switches IAP on."
  }
  assert {
    condition     = contains(output.resource_types, "google_cloud_run_v2_service") && length(output.files) > 20
    error_message = "The modules the pilot calls were read, not the pilot's own files alone."
  }
}

run "the_pilot_enables_no_pubsub_eventarc_scheduler_or_iap" {
  command = plan
  assert {
    condition     = length([for s in module.project.services : s if contains(["pubsub.googleapis.com", "eventarc.googleapis.com", "cloudscheduler.googleapis.com", "workflows.googleapis.com", "iap.googleapis.com"], s)]) == 0
    error_message = "The pilot enables none of their APIs: ${jsonencode(module.project.services)}."
  }
  assert {
    condition     = alltrue([for id, r in module.run : !r.iap_enabled])
    error_message = "IAP is off on every service."
  }
}

run "no_file_is_read_from_outside_its_folder" {
  command = plan
  module {
    source = "../tests/declared"
  }
  variables {
    config = "pilot"
  }
  assert {
    condition     = length(output.reads_outside) == 0
    error_message = "The pilot and its modules read no file outside their own folders: ${jsonencode(output.reads_outside)}."
  }
}

run "a_client_that_is_not_a_slug_is_refused" {
  command = plan
  variables {
    clients = ["meridian", "Not_A_Slug"]
  }
  expect_failures = [var.clients]
}

run "a_sixteen_character_client_is_accepted" {
  command = plan
  variables {
    clients = ["abbbbbbbbbbbbbbb"]
  }
}

run "a_seventeen_character_client_is_refused_at_the_root" {
  command = plan
  variables {
    clients = ["abbbbbbbbbbbbbbbb"]
  }
  expect_failures = [var.clients]
}

run "a_client_named_twice_is_refused" {
  command = plan
  variables {
    clients = ["meridian", "meridian"]
  }
  expect_failures = [var.clients]
}

run "each_client_named_has_its_own_service_job_and_landing_bucket" {
  command = plan
  variables {
    clients = ["thornbury", "meridian"]
  }
  assert {
    condition     = keys(module.run) == ["meridian", "thornbury"] && module.run["thornbury"].env.PROFILE == "thornbury" && module.run["thornbury"].job_env.LANDING_URL == "gs://your-pilot-project-id-kge-thornbury-landing"
    error_message = "Each client named is deployed as its own service and job, its profile the client's id, with its own landing bucket."
  }
  assert {
    condition     = length(module.storage.public_access_prevention) == 4 && module.run["thornbury"].env.STORE_URL == module.run["meridian"].env.STORE_URL
    error_message = "One store bucket and one tmp bucket for every client, and a landing bucket each."
  }
  assert {
    condition     = module.storage.grants["store/thornbury-service-pack"].conditions[0].expression == "resource.name.startsWith(\"projects/_/buckets/your-pilot-project-id-kge-store/objects/clients/thornbury/units/\") || resource.name.startsWith(\"projects/_/buckets/your-pilot-project-id-kge-store/objects/clients/thornbury/onboard/\")" && module.storage.grants["store/meridian-service-pack"].conditions[0].expression == "resource.name.startsWith(\"projects/_/buckets/your-pilot-project-id-kge-store/objects/clients/meridian/units/\") || resource.name.startsWith(\"projects/_/buckets/your-pilot-project-id-kge-store/objects/clients/meridian/onboard/\")" && module.run["thornbury"].job_executor.name == "kge-thornbury" && module.run["meridian"].job_executor.name == "kge-meridian"
    error_message = "Each service's pack and job grants are scoped to that same client."
  }
}

# Issue #192: Cloud Run never retries a failed task of the job. A retried onboard builds a new graph generation and embeds
# every chunk again; a failed command is fixed and run again by a person. The pilot's job is the run module's, which
# this run applies on its own, as the pilot calls it.
run "the_job_never_retries_a_failed_task" {
  module {
    source = "../modules/run"
  }
  variables {
    project_id          = "your-pilot-project-id"
    location            = "europe-west2"
    name                = "kge-meridian"
    profile             = "meridian"
    client              = "meridian"
    service_account     = "stand-in@your-pilot-project-id.iam.gserviceaccount.com"
    job_service_account = "stand-in@your-pilot-project-id.iam.gserviceaccount.com"
    store_bucket        = "your-pilot-project-id-kge-store"
    landing_bucket      = "your-pilot-project-id-kge-meridian-landing"
    tmp_bucket          = "your-pilot-project-id-kge-tmp"
    public              = true
    iap_enabled         = false
    deletion_protection = false
  }
  assert {
    condition     = google_cloud_run_v2_job.this.template[0].template[0].max_retries == 0
    error_message = "The job's tasks are never retried: max_retries is 0, got ${google_cloud_run_v2_job.this.template[0].template[0].max_retries}."
  }
}

run "portal_flags_and_certify_address_reach_the_container" {
  variables {
    portal_client_name          = "Meridian"
    portal_product_name         = "Beacon"
    portal_product_long_name    = "Beacon: the data library"
    portal_product_subtitle     = "Find trusted assets."
    portal_context_ask_title    = "Ask Meridian"
    portal_context_ask_subtitle = "Answers from certified figures."
    portal_logo_title           = "on"
    portal_knowledge_home       = "off"
    portal_app_certify          = "on"
    portal_app_context          = "off"
    portal_app_discover         = "off"
    portal_app_cerebro          = "off"
    portal_cerebro_name         = "Graph"
    portal_certify_url          = "https://example.com/certify"
  }
  assert {
    condition     = module.run["meridian"].env.CLIENT_NAME == "Meridian" && module.portal["meridian"].env.PORTAL_CLIENT_NAME == "Meridian" && module.run["meridian"].env.PRODUCT_NAME == "Beacon" && module.portal["meridian"].env.PORTAL_PRODUCT_NAME == "Beacon" && module.portal["meridian"].env.PORTAL_PRODUCT_LONG_NAME == "Beacon: the data library" && module.portal["meridian"].env.PORTAL_PRODUCT_SUBTITLE == "Find trusted assets." && module.portal["meridian"].env.PORTAL_CONTEXT_ASK_TITLE == "Ask Meridian" && module.portal["meridian"].env.PORTAL_CONTEXT_ASK_SUBTITLE == "Answers from certified figures." && module.portal["meridian"].env.PORTAL_LOGO_TITLE == "on" && module.portal["meridian"].env.PORTAL_KNOWLEDGE_HOME == "off" && module.portal["meridian"].env.PORTAL_APP_CERTIFY == "on" && module.portal["meridian"].env.PORTAL_APP_CONTEXT == "off" && module.portal["meridian"].env.PORTAL_APP_DISCOVER == "off" && module.portal["meridian"].env.PORTAL_APP_CEREBRO == "off" && module.portal["meridian"].env.PORTAL_CEREBRO_NAME == "Graph" && module.portal["meridian"].env.PORTAL_CERTIFY_URL == "https://example.com/certify"
    error_message = "An install can run Certify alone with its own external address, without rebuilding the image."
  }
}

run "portal_can_disable_certify_and_omit_an_empty_address" {
  variables {
    portal_app_certify = "off"
    portal_certify_url = ""
  }
  assert {
    condition     = module.portal["meridian"].env.PORTAL_APP_CERTIFY == "off" && !contains(keys(module.portal["meridian"].env), "PORTAL_CERTIFY_URL")
    error_message = "Certify can be switched off and an empty address is not passed."
  }
}

# Issue #625: Cerebro keeps each person's conversations in the store, under its client's portal/<client>/conversations/,
# which the portal, running as the client's service account, may create, rewrite and delete there and nowhere else.
run "cerebro_keeps_conversations_under_its_clients_own_store_prefix" {
  variables {
    clients = ["thornbury", "meridian"]
  }
  assert {
    condition     = alltrue([for c in ["meridian", "thornbury"] : module.portal[c].env.PORTAL_CONVERSATIONS_URL == "gs://your-pilot-project-id-kge-store/portal/${c}/conversations" && module.portal[c].service_account == module.identity.service_accounts[c].service])
    error_message = "Each client's portal keeps its conversations at gs://<store bucket>/portal/<client>/conversations, running as the client's service account."
  }
  assert {
    condition     = alltrue([for c in ["meridian", "thornbury"] : module.storage.grants["store/${c}-service-conversations"].bucket == "your-pilot-project-id-kge-store" && module.storage.grants["store/${c}-service-conversations"].role == "roles/storage.objectAdmin" && module.storage.grants["store/${c}-service-conversations"].member == module.identity.service_accounts[c].service_member && length(module.storage.grants["store/${c}-service-conversations"].conditions) == 1 && module.storage.grants["store/${c}-service-conversations"].conditions[0].expression == "resource.name.startsWith(\"projects/_/buckets/your-pilot-project-id-kge-store/objects/portal/${c}/conversations/\")"])
    error_message = "Each client's service account holds objectAdmin on the store conditioned on its own portal/<client>/conversations/ alone."
  }
  assert {
    condition     = length([for k, g in module.storage.grants : k if startswith(k, "store/") && strcontains(k, "-service") && g.role == "roles/storage.objectAdmin" && length(g.conditions) == 0]) == 0
    error_message = "No client's service account holds an unconditioned objectAdmin on the store."
  }
}

run "the_portal_module_passes_no_conversations_setting_unless_given_one" {
  module {
    source = "../modules/portal"
  }
  variables {
    project_id          = "your-pilot-project-id"
    location            = "europe-west2"
    name                = "kge-portal-meridian"
    client              = "meridian"
    profile             = "meridian"
    service_account     = "stand-in@your-pilot-project-id.iam.gserviceaccount.com"
    kge_url             = "https://example.com/kge"
    kge_service_name    = "kge-meridian"
    kge_caller_audience = "https://example.com/kge"
    dataset_prefix      = "kge"
    public              = true
  }
  assert {
    condition     = !contains(keys(output.env), "PORTAL_CONVERSATIONS_URL")
    error_message = "Unset, the portal module passes no PORTAL_CONVERSATIONS_URL."
  }
}

run "the_portal_module_refuses_a_conversations_store_it_cannot_open" {
  command = plan
  module {
    source = "../modules/portal"
  }
  variables {
    project_id               = "your-pilot-project-id"
    location                 = "europe-west2"
    name                     = "kge-portal-meridian"
    client                   = "meridian"
    profile                  = "meridian"
    service_account          = "stand-in@your-pilot-project-id.iam.gserviceaccount.com"
    kge_url                  = "https://example.com/kge"
    kge_service_name         = "kge-meridian"
    kge_caller_audience      = "https://example.com/kge"
    dataset_prefix           = "kge"
    public                   = true
    portal_conversations_url = "s3://a-bucket/portal/meridian/conversations"
  }
  expect_failures = [var.portal_conversations_url]
}

run "the_portal_module_refuses_a_bucket_alone_as_its_conversations_store" {
  command = plan
  module {
    source = "../modules/portal"
  }
  variables {
    project_id               = "your-pilot-project-id"
    location                 = "europe-west2"
    name                     = "kge-portal-meridian"
    client                   = "meridian"
    profile                  = "meridian"
    service_account          = "stand-in@your-pilot-project-id.iam.gserviceaccount.com"
    kge_url                  = "https://example.com/kge"
    kge_service_name         = "kge-meridian"
    kge_caller_audience      = "https://example.com/kge"
    dataset_prefix           = "kge"
    public                   = true
    portal_conversations_url = "gs://a-bucket"
  }
  expect_failures = [var.portal_conversations_url]
}

run "portal_refuses_a_non_http_certify_address_at_plan_time" {
  command = plan
  variables {
    portal_certify_url = "javascript:alert(1)"
  }
  expect_failures = [var.portal_certify_url]
}

run "portal_module_refuses_a_non_http_certify_address_at_plan_time" {
  command = plan
  module {
    source = "../modules/portal"
  }
  variables {
    project_id          = "your-pilot-project-id"
    location            = "europe-west2"
    name                = "kge-portal-meridian"
    client              = "meridian"
    profile             = "meridian"
    service_account     = "stand-in@your-pilot-project-id.iam.gserviceaccount.com"
    kge_url             = "https://example.com/kge"
    kge_service_name    = "kge-meridian"
    kge_caller_audience = "https://example.com/kge"
    dataset_prefix      = "kge"
    public              = true
    portal_certify_url  = "ftp://example.com/certify"
  }
  expect_failures = [var.portal_certify_url]
}

run "portal_refuses_a_certify_address_with_no_host_at_plan_time" {
  command = plan
  variables {
    portal_certify_url = "https://"
  }
  expect_failures = [var.portal_certify_url]
}

run "portal_accepts_an_upper_case_certify_scheme" {
  command = plan
  variables {
    portal_certify_url = "HTTPS://example.com/certify"
  }
  assert {
    condition     = module.portal["meridian"].env.PORTAL_CERTIFY_URL == "HTTPS://example.com/certify"
    error_message = "Certify accepts an upper-case scheme, as the portal does."
  }
}

run "portal_accepts_an_http_certify_address" {
  command = plan
  variables {
    portal_certify_url = "http://example.com/certify?tenantId=sample"
  }
  assert {
    condition     = module.portal["meridian"].env.PORTAL_CERTIFY_URL == "http://example.com/certify?tenantId=sample"
    error_message = "Certify accepts http addresses and preserves their query."
  }
}

run "portal_can_enable_table_queries" {
  variables {
    portal_table_query = "on"
  }
  assert {
    condition     = module.portal["meridian"].env.PORTAL_TABLE_QUERY == "on"
    error_message = "The portal must receive the table query opt-in without rebuilding the image."
  }
}

run "portal_refuses_an_invalid_logo_title_flag" {
  command = plan
  variables {
    portal_logo_title = "true"
  }
  expect_failures = [var.portal_logo_title]
}

run "portal_refuses_an_invalid_table_query_flag" {
  command = plan
  variables {
    portal_table_query = "true"
  }
  expect_failures = [var.portal_table_query]
}

run "portal_can_enable_table_previews" {
  variables {
    portal_table_preview = "on"
  }
  assert {
    condition     = module.portal["meridian"].env.PORTAL_TABLE_PREVIEW == "on"
    error_message = "The portal must receive the table preview opt-in without rebuilding the image."
  }
}

run "portal_refuses_an_invalid_table_preview_flag" {
  command = plan
  variables {
    portal_table_preview = "true"
  }
  expect_failures = [var.portal_table_preview]
}

run "default_job_name_needs_no_override" {
  assert {
    condition     = module.run["meridian"].job_name == module.run["meridian"].service_name && !contains(keys(module.run["meridian"].env), "RUN_JOB")
    error_message = "Existing installs retain the service-named job."
  }
}

run "explicit_service_name_needs_no_override" {
  variables {
    job_names = { meridian = "kge-meridian" }
  }
  assert {
    condition     = module.run["meridian"].job_name == "kge-meridian" && !contains(keys(module.run["meridian"].env), "RUN_JOB")
    error_message = "An explicitly equal job name retains the service-named job."
  }
}

run "independent_job_name_and_invoker_follow_the_job" {
  variables {
    job_names = { meridian = "context-onboard-meridian" }
  }
  assert {
    condition     = module.run["meridian"].service_name == "kge-meridian" && module.run["meridian"].job_name == "context-onboard-meridian" && module.run["meridian"].env.RUN_JOB == "context-onboard-meridian" && module.run["meridian"].job_executor.name == "context-onboard-meridian" && !contains(keys(module.run["meridian"].job_env), "RUN_JOB")
    error_message = "Only the service gets RUN_JOB; its invocation grant follows the independent job name."
  }
}

run "background_questions_have_explicit_request_capacity_and_time" {
  variables {
    requests_per_instance = 120
    min_instances         = 5
    max_instances         = 10
  }
  assert {
    condition     = module.run["meridian"].requests_per_instance == 120 && module.run["meridian"].scaling.min_instance_count == 5 && module.run["meridian"].scaling.max_instance_count == 10
    error_message = "The installer's request capacity and instance range reach the API."
  }
  assert {
    condition     = module.run["meridian"].request_timeout == "1200s" && module.portal["meridian"].request_timeout == "1200s"
    error_message = "API and Context limits must cover the 900-second question lifetime."
  }
  assert {
    condition     = module.storage.grants["store/meridian-service-questions"].role == "roles/storage.objectUser" && module.storage.grants["store/meridian-service-questions"].conditions[0].expression == "resource.name.startsWith(\"projects/_/buckets/your-pilot-project-id-kge-store/objects/questions/meridian/runs/\")"
    error_message = "Run writes are confined to this client's question prefix."
  }
  assert {
    condition     = module.storage.grants["store/meridian-service-feedback"].role == "roles/storage.objectCreator" && module.storage.grants["store/meridian-service-feedback"].member == module.identity.service_accounts["meridian"].service_member && module.storage.grants["store/meridian-service-feedback"].conditions[0].expression == "resource.name.startsWith(\"projects/_/buckets/your-pilot-project-id-kge-store/objects/feedback/\")"
    error_message = "The service may only add feedback records under feedback/ (objectCreator), never change or delete one."
  }
  assert {
    condition     = module.storage.grants["store/meridian-service-role-audit"].role == "roles/storage.objectCreator" && module.storage.grants["store/meridian-service-role-audit"].member == module.identity.service_accounts["meridian"].service_member && length(module.storage.grants["store/meridian-service-role-audit"].conditions) == 1 && module.storage.grants["store/meridian-service-role-audit"].conditions[0].expression == "resource.name.startsWith(\"projects/_/buckets/your-pilot-project-id-kge-store/objects/access/meridian/role-audit/\")"
    error_message = "The service may only add role-audit entries under access/meridian/role-audit/ (objectCreator), never change or delete one."
  }
  assert {
    condition     = alltrue([for c in var.clients : module.storage.grants["store/${c}-service-model-quota"].role == "roles/storage.objectUser" && module.storage.grants["store/${c}-service-model-quota"].member == module.identity.service_accounts[c].service_member && length(module.storage.grants["store/${c}-service-model-quota"].conditions) == 1 && module.storage.grants["store/${c}-service-model-quota"].conditions[0].expression == "resource.name.startsWith(\"projects/_/buckets/${var.project_id}-kge-store/objects/model-quotas/${c}/\")"])
    error_message = "Each service may update only model quota counters under its own client prefix."
  }
  assert {
    condition     = module.storage.grants["store/meridian-service-shadow-log"].role == "roles/storage.objectCreator" && module.storage.grants["store/meridian-service-shadow-log"].member == module.identity.service_accounts["meridian"].service_member && length(module.storage.grants["store/meridian-service-shadow-log"].conditions) == 1 && module.storage.grants["store/meridian-service-shadow-log"].conditions[0].expression == "resource.name.startsWith(\"projects/_/buckets/your-pilot-project-id-kge-store/objects/shadow/meridian/\")"
    error_message = "The service may only add shadow-log observations under shadow/<client>/ (objectCreator), never change or delete one."
  }
  assert {
    condition     = module.storage.grants["store/meridian-service-proposals"].role == "roles/storage.objectUser" && module.storage.grants["store/meridian-service-proposals"].member == module.identity.service_accounts["meridian"].service_member && length(module.storage.grants["store/meridian-service-proposals"].conditions) == 1 && module.storage.grants["store/meridian-service-proposals"].conditions[0].expression == "resource.name.startsWith(\"projects/_/buckets/your-pilot-project-id-kge-store/objects/clients/meridian/proposals/\") || resource.name == \"projects/_/buckets/your-pilot-project-id-kge-store/objects/clients/meridian/pack.yaml\" || resource.name == \"projects/_/buckets/your-pilot-project-id-kge-store/objects/clients/meridian/review-upgrade.json\""
    error_message = "The service may change only its proposals under clients/meridian/proposals/ and the two objects clients/meridian/pack.yaml and clients/meridian/review-upgrade.json, for its proposal reviews."
  }
}

run "invalid_request_capacity_is_refused" {
  command = plan
  variables {
    requests_per_instance = 0
  }
  expect_failures = [var.requests_per_instance]
}

run "reservation_is_off_by_default" {
  assert {
    condition     = module.bigquery.reservation == null && !contains(keys(module.bigquery.deletion_policies), "kge")
    error_message = "The default pilot must create no reservation or assignment."
  }
}

run "reservation_is_an_explicit_billing_choice" {
  variables {
    bigquery_create_reservation = true
  }
  assert {
    condition     = module.bigquery.reservation != null && contains(keys(module.bigquery.deletion_policies), "kge")
    error_message = "An explicit opt-in creates the Enterprise reservation."
  }
}

run "bigquery_module_defaults_to_no_reservation" {
  module {
    source = "../modules/bigquery"
  }
  variables {
    project_id          = "your-pilot-project-id"
    name                = "kge"
    location            = "europe-west2"
    clients             = ["meridian"]
    max_slots           = 50
    deletion_protection = false
  }
  assert {
    condition     = output.reservation == null && length(output.deletion_policies) == 2
    error_message = "The shared module defaults to datasets only, without billed capacity."
  }
}

run "portal_passes_dq_and_ask_settings" {
  variables {
    portal_dq_filters         = "off"
    portal_ask_guide          = "off"
    portal_use_case_export    = "off"
    portal_ask_provider       = "none"
    portal_ask_model          = "catalogue-test-model"
    portal_ask_model_provider = "mock"
  }
  assert {
    condition     = module.portal["meridian"].env.PORTAL_DQ_FILTERS == "off" && module.portal["meridian"].env.PORTAL_ASK_GUIDE == "off" && module.portal["meridian"].env.PORTAL_USE_CASE_EXPORT == "off" && module.portal["meridian"].env.PORTAL_ASK_PROVIDER == "none" && module.portal["meridian"].env.PORTAL_ASK_MODEL == "catalogue-test-model" && module.portal["meridian"].env.PORTAL_ASK_MODEL_PROVIDER == "mock"
    error_message = "The portal must receive its DQ and Ask settings without rebuilding the image."
  }
}

# Issue #759: an invalid value for the homepage use case cards' Export as ODCS is refused at plan, naming the variable.
run "portal_use_case_export_cannot_be_mistyped" {
  command = plan
  variables {
    portal_use_case_export = "false"
  }
  expect_failures = [var.portal_use_case_export]
}

# Issue #478: every client's service, job and portal sends all its outbound traffic through one network that reaches
# the Google APIs egress_allowed names, and each client's KGE and portal, and refuses every other address.
run "egress_reaches_the_listed_google_apis_and_each_client_s_services_and_refuses_the_rest" {
  assert {
    condition     = jsonencode(output.egress_allowed) == jsonencode(["aiplatform.googleapis.com", "bigquery.googleapis.com", "run.googleapis.com", "secretmanager.googleapis.com", "storage.googleapis.com", "www.googleapis.com"])
    error_message = "By default the egress reaches Vertex AI, BigQuery, Cloud Run's API, Secret Manager, Cloud Storage and Google's keys, and no trace endpoint while tracing is off: ${jsonencode(output.egress_allowed)}."
  }
  assert {
    condition = alltrue([for e in concat(module.run["meridian"].egress.service, module.run["meridian"].egress.job, module.portal["meridian"].egress) : (
      e.egress == "ALL_TRAFFIC" && e.network == module.network.network && e.subnetwork == module.network.subnetwork
    )]) && length(module.run["meridian"].egress.service) == 1 && length(module.run["meridian"].egress.job) == 1 && length(module.portal["meridian"].egress) == 1
    error_message = "The service, the job and the portal each send all their traffic, not private ranges alone, through the egress network."
  }
  assert {
    condition     = module.run["meridian"].env.EGRESS_ALLOWED == join(",", output.egress_allowed) && module.run["meridian"].job_env.EGRESS_ALLOWED == join(",", output.egress_allowed)
    error_message = "The service and the job are told the list (EGRESS_ALLOWED), which the test drive reports."
  }
  assert {
    condition     = module.network.private_google_access && module.network.routes.default_routes_deleted && jsonencode(module.network.routes.out) == jsonencode(["199.36.153.8/30"])
    error_message = "The subnet reaches Google's APIs privately, the network has no default internet route, and its one route out leads to private.googleapis.com's range: ${jsonencode(module.network.routes)}."
  }
  assert {
    condition = jsonencode(module.network.firewall) == jsonencode({
      "kge-egress-allow-google-apis" = { direction = "EGRESS", priority = 1000, destinations = ["199.36.153.8/30"], allow = [{ protocol = "tcp", ports = ["443"] }], deny = [], logged = false }
      "kge-egress-deny-all"          = { direction = "EGRESS", priority = 65534, destinations = ["0.0.0.0/0"], allow = [], deny = [{ protocol = "all", ports = [] }], logged = true }
    })
    error_message = "HTTPS to private.googleapis.com's range is allowed; every other destination is denied below it, and logged: ${jsonencode(module.network.firewall)}."
  }
  assert {
    condition = jsonencode(module.network.resolves) == jsonencode(merge(
      { "private.googleapis.com." = ["199.36.153.8", "199.36.153.9", "199.36.153.10", "199.36.153.11"] },
      { for h in output.egress_allowed : "${h}." => ["private.googleapis.com."] },
      { for u in [module.run["meridian"].service_uri, module.portal["meridian"].service_uri] : "${trimprefix(u, format("%s://", "https"))}." => ["199.36.153.8", "199.36.153.9", "199.36.153.10", "199.36.153.11"] },
    ))
    error_message = "Only the listed APIs and meridian's KGE and portal resolve, each to private.googleapis.com's addresses: ${jsonencode(module.network.resolves)}."
  }
  assert {
    condition     = jsonencode(module.network.zones) == jsonencode({ "googleapis.com." = { visibility = "private", networks = [module.network.network] }, "run.app." = { visibility = "private", networks = [module.network.network] } })
    error_message = "googleapis.com and run.app are answered privately, for the egress network alone, so no unlisted name in either resolves."
  }
  assert {
    condition     = contains(module.project.services, "compute.googleapis.com") && contains(module.project.services, "dns.googleapis.com")
    error_message = "The pilot enables Compute Engine's and Cloud DNS's APIs, which the network, its rules and its zones need."
  }
}

run "tracing_adds_cloud_trace_s_endpoint_to_the_egress" {
  command = plan
  variables {
    tracing = true
  }
  assert {
    condition     = contains(output.egress_allowed, "telemetry.googleapis.com") && length(output.egress_allowed) == 7
    error_message = "While tracing is on the egress also reaches Cloud Trace's OTLP endpoint: ${jsonencode(output.egress_allowed)}."
  }
}

run "a_regional_model_location_adds_its_vertex_ai_host_to_the_egress" {
  command = plan
  variables {
    model_location = "europe-west2"
  }
  assert {
    condition     = contains(output.egress_allowed, "europe-west2-aiplatform.googleapis.com") && !contains(output.egress_allowed, "telemetry.googleapis.com")
    error_message = "A model called in a region is reached at that region's Vertex AI host: ${jsonencode(output.egress_allowed)}."
  }
}

run "an_added_destination_is_reached_and_resolved" {
  variables {
    egress_allowed = ["bigquery.googleapis.com", "pubsub.googleapis.com"]
  }
  assert {
    condition     = jsonencode(output.egress_allowed) == jsonencode(["bigquery.googleapis.com", "pubsub.googleapis.com"]) && jsonencode(module.network.resolves["pubsub.googleapis.com."]) == jsonencode(["private.googleapis.com."]) && !contains(keys(module.network.resolves), "storage.googleapis.com.")
    error_message = "The list is the variable's: an added API resolves, one left out does not: ${jsonencode(module.network.resolves)}."
  }
}

run "a_wildcard_destination_is_refused" {
  command = plan
  variables {
    egress_allowed = ["*.googleapis.com"]
  }
  expect_failures = [var.egress_allowed]
}

run "a_destination_outside_googleapis_is_refused" {
  command = plan
  variables {
    egress_allowed = ["bigquery.googleapis.com", "collector.example.com"]
  }
  expect_failures = [var.egress_allowed]
}

run "a_destination_named_twice_is_refused" {
  command = plan
  variables {
    egress_allowed = ["bigquery.googleapis.com", "bigquery.googleapis.com"]
  }
  expect_failures = [var.egress_allowed]
}

run "the_egress_has_no_nat_connector_or_external_address" {
  command = plan
  module {
    source = "../tests/declared"
  }
  variables {
    config = "pilot"
  }
  assert {
    condition     = length([for t in output.resource_types : t if contains(["google_compute_router", "google_compute_router_nat", "google_compute_address", "google_compute_global_address", "google_vpc_access_connector", "google_compute_network_peering"], t)]) == 0
    error_message = "The pilot declares no Cloud Router or NAT, no external address, no connector and no peering: nothing that leads out but Private Google Access."
  }
  assert {
    condition     = output.declarations["google_compute_firewall"] == 2 && output.declarations["google_compute_route"] == 1 && jsonencode(output.declared_in["google_compute_firewall"]) == jsonencode(["modules/network/main.tf"])
    error_message = "The egress network's two rules and one route are declared once, in the network module."
  }
}

# Issue #483: agent_studio (false by default) enables Dialogflow CX and Discovery Engine, provisions the Dialogflow
# service agent, adds dialogflow.googleapis.com and <region>-dialogflow.googleapis.com to egress_allowed, and when
# public = false grants roles/run.invoker on each client's KGE service to the Vertex AI and Dialogflow service agents.
run "agent_studio_is_off_by_default" {
  command = plan
  assert {
    condition     = length(google_project_service_identity.dialogflow) == 0 && !contains(module.project.services, "dialogflow.googleapis.com") && !contains(module.project.services, "discoveryengine.googleapis.com") && !contains(output.egress_allowed, "dialogflow.googleapis.com")
    error_message = "By default agent_studio is off: no Dialogflow or Discovery Engine API, no Dialogflow service identity and no Dialogflow egress host."
  }
}

run "agent_studio_enables_dialogflow_and_discovery_engine_and_adds_egress_and_private_invokers" {
  variables {
    agent_studio = true
    public       = false
    invokers     = ["domain:example.com", "serviceAccount:service-0@gcp-sa-aiplatform.iam.gserviceaccount.com"]
  }
  override_resource {
    target = google_project_service_identity.dialogflow[0]
    values = {
      email  = "service-0@gcp-sa-stand-in.iam.gserviceaccount.com"
      member = "serviceAccount:service-0@gcp-sa-stand-in.iam.gserviceaccount.com"
    }
  }
  assert {
    condition     = contains(module.project.services, "dialogflow.googleapis.com") && contains(module.project.services, "discoveryengine.googleapis.com") && length(google_project_service_identity.dialogflow) == 1 && google_project_service_identity.dialogflow[0].service == "dialogflow.googleapis.com"
    error_message = "With agent_studio = true the pilot enables Dialogflow CX and Discovery Engine and creates the Dialogflow service agent: ${jsonencode(module.project.services)}."
  }
  assert {
    condition     = contains(output.egress_allowed, "dialogflow.googleapis.com") && contains(output.egress_allowed, "europe-west2-dialogflow.googleapis.com")
    error_message = "With agent_studio = true the egress reaches dialogflow.googleapis.com and the regional Dialogflow endpoint: ${jsonencode(output.egress_allowed)}."
  }
  assert {
    condition     = length(module.run["meridian"].invokers) == 3 && toset(module.run["meridian"].invokers) == toset(["domain:example.com", google_project_service_identity.aiplatform.member, google_project_service_identity.dialogflow[0].member])
    error_message = "With agent_studio = true and public = false each client's KGE service admits the Vertex AI and Dialogflow service agents alongside var.invokers without duplicating this project's service-agent bindings: ${jsonencode(module.run["meridian"].invokers)}."
  }
}

# Issue #630: every time limit is a variable with the image's own default, given to the containers that read it: the
# model's and BigQuery's to each client's service and job, the background question's to the service alone, the portal's
# to the portal. bigquery_job_timeout is null by default and then passed to neither.
run "the_time_limits_reach_their_containers_at_the_images_defaults" {
  assert {
    condition     = var.model_timeout == 180 && var.model_total_timeout == 270 && var.model_request_timeout == 270 && var.bigquery_job_timeout == null && var.question_run_timeout == 900 && var.question_poll_seconds == 2 && var.question_start_wait == 5 && var.portal_ask_timeout == 285 && var.portal_kge_timeout == 30 && var.portal_search_timeout == 30
    error_message = "Each time limit's variable defaults to the image's own value, and bigquery_job_timeout to null."
  }
  assert {
    condition = alltrue([for c, r in module.run : alltrue([for env in [r.env, r.job_env] : (
      env.MODEL_TIMEOUT == "180" && env.MODEL_TOTAL_TIMEOUT == "270" && env.MODEL_REQUEST_TIMEOUT == "270" && !contains(keys(env), "BIGQUERY_JOB_TIMEOUT")
    )])])
    error_message = "The service and the job are given the model's limits at the image's defaults, and no BIGQUERY_JOB_TIMEOUT: ${jsonencode([module.run["meridian"].env, module.run["meridian"].job_env])}."
  }
  assert {
    condition     = module.run["meridian"].env.QUESTION_RUN_TIMEOUT == "900" && module.run["meridian"].env.QUESTION_POLL_SECONDS == "2" && module.run["meridian"].env.QUESTION_START_WAIT == "5" && length([for name in ["QUESTION_RUN_TIMEOUT", "QUESTION_POLL_SECONDS", "QUESTION_START_WAIT"] : name if contains(keys(module.run["meridian"].job_env), name)]) == 0
    error_message = "The service alone, which runs questions in the background, is given the question's limits: ${jsonencode([module.run["meridian"].env, module.run["meridian"].job_env])}."
  }
  assert {
    condition     = module.portal["meridian"].env.PORTAL_ASK_TIMEOUT == "285" && module.portal["meridian"].env.PORTAL_KGE_TIMEOUT == "30" && module.portal["meridian"].env.PORTAL_SEARCH_TIMEOUT == "30" && length([for name in ["PORTAL_ASK_TIMEOUT", "PORTAL_KGE_TIMEOUT", "PORTAL_SEARCH_TIMEOUT"] : name if contains(keys(module.run["meridian"].env), name) || contains(keys(module.run["meridian"].job_env), name)]) == 0
    error_message = "The portal, and only the portal, is given its own limits at the image's defaults: ${jsonencode(module.portal["meridian"].env)}."
  }
}

run "time_limits_set_reach_their_containers_and_app_env_still_wins" {
  variables {
    clients               = ["meridian", "thornbury"]
    model_timeout         = 120
    model_total_timeout   = 250
    model_request_timeout = 260
    bigquery_job_timeout  = 600
    question_run_timeout  = 1100
    question_poll_seconds = 3
    question_start_wait   = 0
    portal_ask_timeout    = 280
    portal_kge_timeout    = 20
    portal_search_timeout = 25
    app_env               = { MODEL_REQUEST_TIMEOUT = "240" }
  }
  assert {
    condition = alltrue([for c, r in module.run : alltrue([for env in [r.env, r.job_env] : (
      env.MODEL_TIMEOUT == "120" && env.MODEL_TOTAL_TIMEOUT == "250" && env.MODEL_REQUEST_TIMEOUT == "240" && env.BIGQUERY_JOB_TIMEOUT == "600"
    )])])
    error_message = "Each client's service and job are given the model's and BigQuery's limits set, and app_env's setting wins over its variable: ${jsonencode([module.run["meridian"].env, module.run["meridian"].job_env])}."
  }
  assert {
    condition     = alltrue([for c, r in module.run : r.env.QUESTION_RUN_TIMEOUT == "1100" && r.env.QUESTION_POLL_SECONDS == "3" && r.env.QUESTION_START_WAIT == "0" && !contains(keys(r.job_env), "QUESTION_RUN_TIMEOUT")])
    error_message = "Each client's service is given the question's limits set, 0 included: ${jsonencode(module.run["meridian"].env)}."
  }
  assert {
    condition     = alltrue([for c, p in module.portal : p.env.PORTAL_ASK_TIMEOUT == "280" && p.env.PORTAL_KGE_TIMEOUT == "20" && p.env.PORTAL_SEARCH_TIMEOUT == "25"])
    error_message = "Each client's portal is given its limits set: ${jsonencode(module.portal["meridian"].env)}."
  }
}

run "a_question_run_timeout_of_1200_is_refused" {
  command = plan
  variables {
    question_run_timeout = 1200
  }
  expect_failures = [var.question_run_timeout]
}

run "a_model_total_timeout_of_300_is_refused" {
  command = plan
  variables {
    model_total_timeout = 300
  }
  expect_failures = [var.model_total_timeout]
}

run "a_model_request_timeout_of_0_is_refused" {
  command = plan
  variables {
    model_request_timeout = 0
  }
  expect_failures = [var.model_request_timeout]
}

run "a_model_timeout_of_0_is_refused" {
  command = plan
  variables {
    model_timeout = 0
  }
  expect_failures = [var.model_timeout]
}

run "a_bigquery_job_timeout_of_0_is_refused" {
  command = plan
  variables {
    bigquery_job_timeout = 0
  }
  expect_failures = [var.bigquery_job_timeout]
}

run "a_question_poll_of_60_seconds_is_refused" {
  command = plan
  variables {
    question_poll_seconds = 60
  }
  expect_failures = [var.question_poll_seconds]
}

run "a_negative_question_start_wait_is_refused" {
  command = plan
  variables {
    question_start_wait = -1
  }
  expect_failures = [var.question_start_wait]
}

run "a_portal_ask_timeout_of_300_seconds_is_refused" {
  command = plan
  variables {
    portal_ask_timeout = 300
  }
  expect_failures = [var.portal_ask_timeout]
}

run "a_portal_kge_timeout_that_is_not_whole_is_refused" {
  command = plan
  variables {
    portal_kge_timeout = 2.5
  }
  expect_failures = [var.portal_kge_timeout]
}

run "a_portal_search_timeout_of_0_is_refused" {
  command = plan
  variables {
    portal_search_timeout = 0
  }
  expect_failures = [var.portal_search_timeout]
}

run "each_client_service_can_write_only_its_own_model_quota_prefix" {
  variables {
    clients = ["meridian", "thornbury"]
  }
  assert {
    condition     = alltrue([for c in var.clients : module.storage.grants["store/${c}-service-model-quota"].role == "roles/storage.objectUser" && module.storage.grants["store/${c}-service-model-quota"].member == module.identity.service_accounts[c].service_member && length(module.storage.grants["store/${c}-service-model-quota"].conditions) == 1 && module.storage.grants["store/${c}-service-model-quota"].conditions[0].expression == "resource.name.startsWith(\"projects/_/buckets/${var.project_id}-kge-store/objects/model-quotas/${c}/\")"])
    error_message = "Each service's model quota grant is bound to its own exact client prefix and account."
  }
  assert {
    condition     = alltrue([for c in var.clients : module.storage.grants["store/${c}-service-model-usage"].role == "roles/storage.objectUser" && module.storage.grants["store/${c}-service-model-usage"].member == module.identity.service_accounts[c].service_member && length(module.storage.grants["store/${c}-service-model-usage"].conditions) == 1 && module.storage.grants["store/${c}-service-model-usage"].conditions[0].expression == "resource.name.startsWith(\"projects/_/buckets/${var.project_id}-kge-store/objects/model-usage/${c}/\")"])
    error_message = "Each service's model usage grant is bound to its own exact client prefix and account."
  }
}

run "the_run_module_passes_no_time_limit_unless_given_one" {
  module {
    source = "../modules/run"
  }
  variables {
    project_id          = "your-pilot-project-id"
    location            = "europe-west2"
    name                = "kge-meridian"
    profile             = "meridian"
    client              = "meridian"
    service_account     = "stand-in@your-pilot-project-id.iam.gserviceaccount.com"
    job_service_account = "stand-in@your-pilot-project-id.iam.gserviceaccount.com"
    store_bucket        = "your-pilot-project-id-kge-store"
    landing_bucket      = "your-pilot-project-id-kge-meridian-landing"
    public              = true
    iap_enabled         = false
    deletion_protection = false
  }
  assert {
    condition     = length([for name in ["MODEL_TIMEOUT", "MODEL_TOTAL_TIMEOUT", "MODEL_REQUEST_TIMEOUT", "BIGQUERY_JOB_TIMEOUT", "QUESTION_RUN_TIMEOUT", "QUESTION_POLL_SECONDS", "QUESTION_START_WAIT"] : name if contains(keys(output.env), name) || contains(keys(output.job_env), name)]) == 0
    error_message = "Given no time_limits (QA and PROD), the run module passes none, so the image's own defaults hold: ${jsonencode([output.env, output.job_env])}."
  }
}

# Issue #536: the page's reject of an improvement proposal is off on the pilot unless onboard_reject turns it on; it
# reaches the service alone, never the job, and a mistyped value is refused.
run "onboard_reject_is_off_by_default_and_reaches_the_service_alone" {
  assert {
    condition     = var.onboard_reject == "off" && alltrue([for c, r in module.run : r.env.ONBOARD_REJECT == "off" && !contains(keys(r.job_env), "ONBOARD_REJECT")])
    error_message = "Each service is told ONBOARD_REJECT=off by default, and no job is told it."
  }
}

run "onboard_reject_on_reaches_each_service" {
  variables {
    onboard_reject = "on"
  }
  assert {
    condition     = alltrue([for c, r in module.run : r.env.ONBOARD_REJECT == "on" && !contains(keys(r.job_env), "ONBOARD_REJECT")])
    error_message = "onboard_reject = \"on\" reaches each client's service and no job."
  }
}

run "onboard_reject_cannot_be_mistyped" {
  command = plan
  variables {
    onboard_reject = "true"
  }
  expect_failures = [var.onboard_reject]
}

run "the_run_module_passes_no_onboard_reject_unless_given_one" {
  module {
    source = "../modules/run"
  }
  variables {
    project_id          = "your-pilot-project-id"
    location            = "europe-west2"
    name                = "kge-meridian"
    profile             = "meridian"
    client              = "meridian"
    service_account     = "stand-in@your-pilot-project-id.iam.gserviceaccount.com"
    job_service_account = "stand-in@your-pilot-project-id.iam.gserviceaccount.com"
    store_bucket        = "your-pilot-project-id-kge-store"
    landing_bucket      = "your-pilot-project-id-kge-meridian-landing"
    public              = true
    iap_enabled         = false
    deletion_protection = false
  }
  assert {
    condition     = !contains(keys(output.env), "ONBOARD_REJECT") && !contains(keys(output.job_env), "ONBOARD_REJECT")
    error_message = "Given no onboard_reject (QA and PROD), the run module passes none, so the image's default, off, holds."
  }
}

run "the_model_usage_secret_is_mounted_only_after_bootstrap" {
  variables {
    model_usage_secret_enabled = true
  }
  assert {
    condition     = module.run["meridian"].secret_versions.MODEL_USAGE_KEY == "latest"
    error_message = "After bootstrap the service reads the model usage key from Secret Manager."
  }
}

run "telemetry_store_grants_are_scoped_to_the_client" {
  command = apply
  variables {
    clients = ["meridian", "thornbury"]
  }
  assert {
    condition     = alltrue([for c in var.clients : module.storage.grants["store/${c}-service-traces"].role == "roles/storage.objectUser" && module.storage.grants["store/${c}-service-traces"].member == module.identity.service_accounts[c].service_member && module.storage.grants["store/${c}-service-traces"].conditions[0].expression == "resource.name.startsWith(\"projects/_/buckets/${var.project_id}-kge-store/objects/traces/${c}/\")"])
    error_message = "Each service can write only its own fallback telemetry prefix."
  }
}

run "cloud_telemetry_viewers_are_disabled_by_default" {
  command = apply
  assert {
    condition     = alltrue([for c in var.clients : !contains(module.identity.client_project_grants[c].service, "roles/cloudtrace.user") && !contains(module.identity.client_project_grants[c].service, "roles/monitoring.viewer")])
    error_message = "Project-wide telemetry viewers require explicit operator opt-in."
  }
}

run "cloud_telemetry_viewers_are_explicit_service_only" {
  command = apply
  variables {
    clients              = ["meridian", "thornbury"]
    tracing              = true
    telemetry_cloud_read = true
  }
  assert {
    condition     = alltrue([for c in var.clients : contains(module.identity.client_project_grants[c].service, "roles/cloudtrace.user") && contains(module.identity.client_project_grants[c].service, "roles/monitoring.viewer") && !contains(module.identity.client_project_grants[c].job, "roles/cloudtrace.user") && !contains(module.identity.client_project_grants[c].job, "roles/monitoring.viewer")])
    error_message = "Only client service accounts receive the explicitly enabled project-wide telemetry viewer roles."
  }
  assert {
    condition     = contains(output.egress_allowed, "cloudtrace.googleapis.com") && contains(output.egress_allowed, "monitoring.googleapis.com")
    error_message = "With telemetry reads enabled, the service can reach the two cloud read APIs."
  }
}
