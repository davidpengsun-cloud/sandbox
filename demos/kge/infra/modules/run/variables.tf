variable "project_id" {
  description = "The project (the project module's output)."
  type        = string
}

variable "location" {
  description = "The region the service and the job run in."
  type        = string
}

variable "name" {
  description = "The service's name, and the default job name: kge-<client>."
  type        = string
}

variable "job_name" {
  description = "Optional job name; unset keeps the service's name. The service receives it as RUN_JOB."
  type        = string
  default     = null
}

variable "profile" {
  description = "The profile both serve (PROFILE), in the store's deploy/profiles.yaml."
  type        = string
}

variable "client" {
  description = "The profile's client, whose landing bucket the job reads and writes (LANDING_URL)."
  type        = string
}

variable "client_name" {
  description = "The client's display name for KGE's pages (CLIENT_NAME), supplied from the portal's display name."
  type        = string
  default     = "Client"
  nullable    = false
}

variable "product_name" {
  description = "The product's short name for KGE's pages (PRODUCT_NAME), as in <client> ALTA, supplied from the portal's short name."
  type        = string
  default     = "ALTA"
  nullable    = false
}

variable "image" {
  description = "The service's first image, until a deployment replaces it: Google's public sample."
  type        = string
  default     = "us-docker.pkg.dev/cloudrun/container/hello"
  nullable    = false
}

variable "job_image" {
  description = "The job's first image, until a deployment replaces it: Google's public sample."
  type        = string
  default     = "us-docker.pkg.dev/cloudrun/container/job"
  nullable    = false
}

variable "service_account" {
  description = "The account the service runs as (the identity module's)."
  type        = string
}

variable "job_service_account" {
  description = "The account the job runs as (the identity module's)."
  type        = string
}

variable "store_bucket" {
  description = "The store bucket both read (STORE_URL): the job writes it, and the service fetches the release it serves from it."
  type        = string
}

variable "landing_bucket" {
  description = "The client's landing bucket, the job's alone (LANDING_URL)."
  type        = string
}

variable "tmp_bucket" {
  description = "The tmp bucket both write scratch files to (TMP_URL), under tmp/<client>/, or null for none: then the image keeps its scratch files in a local folder."
  type        = string
  default     = null
}

variable "env" {
  description = "More of the image's settings, beside PROFILE, STORE_URL, the service's SIGNIN and the job's LANDING_URL: the model's, say."
  type        = map(string)
  default     = {}
}

variable "time_limits" {
  description = "The image's time limits, in seconds, each passed only where given (null or absent: unset, so the image's own default holds): MODEL_TIMEOUT, MODEL_TOTAL_TIMEOUT, MODEL_REQUEST_TIMEOUT and BIGQUERY_JOB_TIMEOUT to the service and the job, QUESTION_RUN_TIMEOUT, QUESTION_POLL_SECONDS and QUESTION_START_WAIT to the service alone, which alone runs questions in the background. var.env, where it names one, wins. The image checks each range and refuses to start on one out of it."
  type = object({
    model_timeout         = optional(number)
    model_total_timeout   = optional(number)
    model_request_timeout = optional(number)
    bigquery_job_timeout  = optional(number)
    question_run_timeout  = optional(number)
    question_poll_seconds = optional(number)
    question_start_wait   = optional(number)
  })
  default  = {}
  nullable = false
}

variable "onboard_reject" {
  description = "Whether the service offers a reviewer's reject of an improvement proposal, and approval of a shape proposal's drafts, on the page (ONBOARD_REJECT): on or off, given to the service alone. null passes nothing, so the image's default, off, holds."
  type        = string
  default     = null
  validation {
    condition     = contains(["on", "off"], coalesce(var.onboard_reject, "off"))
    error_message = "onboard_reject must be on or off."
  }
}

variable "tracing_mode" {
  description = "When Cloud Trace is not enabled, store keeps the service's question traces or off disables tracing."
  type        = string
  default     = "store"
  validation {
    condition     = contains(["store", "off"], var.tracing_mode)
    error_message = "tracing_mode must be store or off."
  }
}

variable "tracing" {
  description = "Whether the service exports its traces to Cloud Trace, as the runtime's service account (TRACING = cloudtrace), or uses tracing_mode (store by default, or off). The job is not traced."
  type        = bool
  default     = false
  nullable    = false
}

variable "trusted_caller" {
  description = "Who may name the address a sign-in came from, or null for no one: the service account whose Google ID token, for KGE's own address (audience), KGE verifies itself, and so counts sign-in's per-address limit by the browser's address that caller names (the discovery portal's). The service's TRUSTED_CALLER_EMAIL and TRUSTED_CALLER_AUDIENCE."
  type = object({
    email    = string
    audience = string
  })
  default = null
}

variable "secret_env" {
  description = "Settings the service reads from Secret Manager, at their latest version: {name => secret id}."
  type        = map(string)
  default     = {}
}

variable "session_key_version" {
  description = "The numeric session-key secret version shared by every service instance; change only with a deployment."
  type        = string
  default     = "1"
  nullable    = false
  validation {
    condition     = can(regex("^[1-9][0-9]*$", var.session_key_version))
    error_message = "session_key_version must be an explicit positive numeric secret version, never latest."
  }
}

variable "public" {
  description = "Whether anyone may reach the service (the pilot, which signs people in itself)."
  type        = bool
}

variable "invokers" {
  description = "Who may invoke the service when it is not public (roles/run.invoker): IAM members, such as domain:example.com, or a principal:// or principalSet:// identity. None on QA and PROD, where IAP's own agent invokes it."
  type        = list(string)
  default     = []
  nullable    = false
}

variable "service_agent_invokers" {
  description = "Service agents granted roles/run.invoker when the service is not public, keyed by static name so their members may be resolved at apply time (google_project_service_identity)."
  type        = map(string)
  default     = {}
  nullable    = false
}

variable "iap_enabled" {
  description = "Whether IAP stands in front of the service (QA and PROD)."
  type        = bool
}

variable "min_instances" {
  description = "The fewest instances the service keeps warm."
  type        = number
  default     = 0
}

variable "max_instances" {
  description = "The most instances the service scales to."
  type        = number
  default     = 1
}

variable "cpu" {
  description = "The CPU limit of each service instance."
  type        = string
  default     = "1"
}

variable "memory" {
  description = "The memory limit of each service instance."
  type        = string
  default     = "2Gi"
}

variable "job_timeout" {
  description = "How long one job execution may run: three hours, so onboard and test-drive on a full pack, three repeats of the margin on live models, finish."
  type        = string
  default     = "10800s"
}

variable "kms_key_name" {
  description = "The Cloud KMS key the service's and the job's revisions are encrypted with (CMEK), or null for Google's."
  type        = string
  default     = null
}

variable "deletion_protection" {
  description = "Whether Terraform refuses to destroy the service or the job."
  type        = bool
}

variable "labels" {
  description = "Labels on the service and the job."
  type        = map(string)
  default     = {}
}

variable "requests_per_instance" {
  description = "Maximum concurrent requests per Knowledge API instance; background Ask polls release their worker between requests."
  type        = number
  default     = 80
  validation {
    condition     = var.requests_per_instance >= 1 && var.requests_per_instance <= 1000 && floor(var.requests_per_instance) == var.requests_per_instance
    error_message = "requests_per_instance must be a whole number from 1 to 1000."
  }
}

variable "egress" {
  description = "The network the service and the job send all their outbound traffic through (direct VPC egress), and the Google API host names it resolves (EGRESS_ALLOWED), or null for Cloud Run's own egress (QA and PROD)."
  type = object({
    network    = string
    subnetwork = string
    allowed    = list(string)
  })
  default = null
}
