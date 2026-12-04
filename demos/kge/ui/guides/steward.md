# Steward

You review accepted work, certify it and sign off a checked candidate. A knowledge engineer then releases it, and restores the previous release when needed: you sign off, you do not release. You cannot certify your own acceptance. Your assigned permissions determine the actions available to you.

## 1. Review and certify

Sign in, choose Context from the app switcher, and open Onboard. Select the accepted business area or improvement proposal. Read its terms, mappings, ontology, industry standards, data policies, documents, restrictions and proposed removals. Choose Certify all only for work accepted by a different person and ready for checks.

## 2. Review the checked candidate

Ask a knowledge engineer with permission to choose Run checks after certification. When the job finishes, review the candidate gate, What changed and eval pre report. Do not sign off a missing or failed gate. Changes to the candidate require fresh checks and sign-off.

## 3. Sign off

Choose Sign off after the checks pass and you understand the candidate's changes. Wait for the job to finish and read its result before continuing.

## 4. Hand over for release

Tell the knowledge engineer the candidate is signed off; they choose Release. Read the release's automatic eval post report in Versions. When recovery is needed, ask the knowledge engineer to roll back to the previous release.

## Shape disagreements

The API docs at `/docs` list `GET /shapes/disagreements` and `POST /shapes/disagreements/{id}`. As a certifying steward, you can review evidence for units you can read and record that the graph is right, the coded planner is right, both are wrong, or the case needs a test. The observation contains plans and span positions. For a case that needs a test, write your own reproduction.
