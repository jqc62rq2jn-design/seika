# GitHub Actions supply-chain policy

- Remote actions and reusable workflows must use a full 40-character commit SHA. Keep the
  reviewed release as an inline version comment, for example `# v4.3.1`.
- Docker actions must use a `sha256` digest. Repository-local actions under `./` are allowed.
- `scripts/check_github_action_pins.py` enforces these rules in CI.
- Dependabot checks GitHub Actions weekly. Its PRs must be reviewed by the CODEOWNER; do not
  auto-merge them. Confirm the new SHA matches the named release in the action's official
  repository and review the release notes before approval.
- Keep workflow token permissions read-only unless a narrowly scoped job documents why a write
  permission is required. Checkout credentials must not persist when no later step pushes.
- Python dependency manifests live in `requirements*.in`; generated `requirements*.txt` files
  pin every direct and transitive dependency plus every accepted distribution SHA-256. CI and
  VM bootstrap installs must use `--require-hashes` and must not resolve from the input files.
- Regenerate locks only with the reviewed uv version in `requirements-lock-tools.txt`. The CI
  drift check reruns the generator without upgrades, so manifest-only changes fail closed.
- Dependabot proposes Python updates for review. The scheduled dependency-security workflow
  audits every supported Python 3.10+ marker branch and publishes CycloneDX JSON SBOMs.
