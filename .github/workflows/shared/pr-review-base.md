---
# Base configuration for pull request code review workflows.
# Bundles: pr-code-review-config + standard PR review tools.
# Ours: removed github-guard-policy (gh-aw's cookie/community approval labels).
#
# Usage:
#   imports:
#     - uses: shared/pr-review-base.md
#       with:
#         min-integrity: approved   # optional

import-schema:
  min-integrity:
    type: string
    default: "approved"
    description: "Minimum integrity level required for tool access"

imports:
  - shared/pr-code-review-config.md

permissions:
  contents: read
  pull-requests: read

tools:
  cli-proxy: true
  github:
    min-integrity: ${{ github.aw.import-inputs.min-integrity }}
    toolsets: [pull_requests, repos]

safe-outputs:
  noop:
---
