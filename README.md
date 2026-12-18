# Shared GitHub workflows

## Release workflow

`.github/workflows/release.yml` validates `Bump X.Y.Z` pull requests and publishes
GitHub Releases when those PRs merge. It operates on the **calling repository**,
using its PR event and `GITHUB_TOKEN`; no personal access token is required.

Add this caller to `.github/workflows/release.yml` in each repository:

```yaml
name: Release

on:
  pull_request:
    branches: [jazzy]
    types: [opened, synchronize, edited, reopened, ready_for_review, closed]

permissions:
  contents: read

jobs:
  release:
    permissions:
      contents: write
    uses: ROBOTIS-GIT/github-workflows/.github/workflows/release.yml@main
    with:
      source_branch: main
      target_branch: jazzy
```

The branch inputs default to `main` and `jazzy`. When changing `target_branch`,
also update the caller's `pull_request.branches` filter. Keep all event types so
changes to PR titles, descriptions, and commits trigger validation.

Every same-repository PR from `source_branch` to `target_branch` is validated,
regardless of its title. Validation requires a strict `Bump X.Y.Z` title, a version greater than the latest
published release, no existing tag or release for that version, and a description
containing more than whitespace or HTML comments. A missing or malformed title
fails validation instead of skipping it. PRs from other branch pairs or forks pass without creating
a release. Versions are stable three-part numbers; prerelease suffixes are not
supported. The latest release tag may have a `v` prefix, but new tags use `X.Y.Z`.

On merge, validation runs again before publishing a release at the PR's merge
commit, with the PR description as its release notes. Existing releases are not
overwritten; rerunning after publication fails duplicate/version validation.
The validation job has read-only permissions; only publication has write access.
This publishes GitHub Releases, not ROS packages.

## Rollout and updates

1. Publish this reusable workflow to this repository's `main` branch first.
2. Ensure repository/organization Actions settings permit callers to use it. If
   this repository is private, configure its Actions access policy and confirm
   the caller is eligible to access private reusable workflows.
3. Add the caller workflow to each consuming repository and its target branch.
4. After its first run, select the reusable workflow's validation check in the
   target branch's required status checks. Its displayed name may include the
   caller job prefix; replace any previous standalone validation check selection.

Callers reference `@main`, so updates merged here apply to their **subsequent
workflow runs** without editing every repository. Updating this repository does
not itself trigger releases in callers. Review and test central changes before
merging because all callers share this reference. Pinning a commit SHA is an
alternative when a repository needs fixed behavior instead of automatic updates.

## Docker Hub publishing workflow

`.github/workflows/docker-publish.yml` builds the calling repository on native
AMD64 (`ubuntu-24.04`) and ARM64 (`ubuntu-24.04-arm`) runners. It pushes
`amd64-X.Y.Z` and `arm64-X.Y.Z`, then combines the exact build digests into
`X.Y.Z`. Both builds must succeed before the shared version tag is published.
It verifies that the resulting index contains both Linux architectures.

The `version` must identify an existing, published, non-prerelease GitHub Release
in the calling repository. `latest` is updated only when that version is still
the repository's latest GitHub Release at publication time. Set `publish_latest:
false` to publish only the version tags. Failed builds may leave architecture
tags in Docker Hub, but do not update the shared version or `latest` tags.

### Inputs and credentials

| Input | Default | Purpose |
| --- | --- | --- |
| `image` | Required | Docker Hub `namespace/repository`, without a tag |
| `version` | Required | Published release tag, strictly `X.Y.Z` |
| `checkout_ref` | `jazzy` | Branch, tag, or commit of the calling repository |
| `context` | `.` | Build context relative to checkout |
| `dockerfile` | `Dockerfile` | Dockerfile relative to checkout, not context |
| `dockerfile_amd64` | Empty | Optional override for AMD64 |
| `dockerfile_arm64` | Empty | Optional override for ARM64 |
| `build_args` | Empty | Newline-separated non-secret build arguments |
| `no_cache` | `true` | Disable build layer cache |
| `publish_latest` | `true` | Allow latest-tag publication |

Pass `DOCKERHUB_USERNAME` and `DOCKERHUB_TOKEN` explicitly as workflow secrets.
The token needs push access to the requested Docker Hub repository. Organization
secrets must be made available to each calling repository; storing secrets only
in this shared-workflows repository does not make them available to callers.
The caller needs only `contents: read` for Docker publishing.

The checkout ref is resolved once and reused by both build jobs. Dockerfiles
that clone branches internally retain their existing behavior. No ORIN, SSH
credentials, QEMU, or GitHub personal access token is required.

### Manual caller for an existing release

For `robotis_applications`, save this as a workflow in the calling repository
and run it with a published version. It also provides a way to retry Docker
publishing without rerunning release creation.

```yaml
name: Publish Docker image
on:
  workflow_dispatch:
    inputs:
      version:
        description: Existing release version (X.Y.Z)
        required: true
        type: string
permissions:
  contents: read
jobs:
  docker-publish:
    uses: ROBOTIS-GIT/github-workflows/.github/workflows/docker-publish.yml@main
    with:
      image: robotis/robotis-applications
      version: ${{ inputs.version }}
      checkout_ref: jazzy
      context: ./docker
      dockerfile: ./docker/Dockerfile
    secrets:
      DOCKERHUB_USERNAME: ${{ secrets.DOCKERHUB_USERNAME }}
      DOCKERHUB_TOKEN: ${{ secrets.DOCKERHUB_TOKEN }}
```

### Automatic release integration

The shared `release.yml` exposes `published` and `version` outputs only after
successful release creation. Skipped publication leaves both outputs empty.
Add the Docker caller job to the same caller workflow with `needs: release`, a condition of
`needs.release.outputs.published == 'true'`, and version from
`needs.release.outputs.version`. Do not rely on `release: published` to chain
from releases created with `GITHUB_TOKEN`.

Publication is serialized per image within the calling repository. GitHub
concurrency retains at most one running and one pending run; a newer queued
run can replace an older pending one. Use the manual caller to recover skipped
versions. Assign each Docker Hub image to one calling repository because this
lock does not coordinate different repositories. Reruns can overwrite image tags.
`latest` selection follows GitHub's latest-release designation, not a separate
Docker Hub version comparison.

Setting `no_cache: false` permits builder-local cache use but does not configure
persistent caching across hosted runner jobs. Initial builds should verify disk
usage and duration against hosted runner limits. Live builds and Docker Hub
publishing require running this workflow in a configured calling repository.

## Discord release notifications

`.github/workflows/discord-notify.yml` posts an existing GitHub Release's notes
and link to a Discord channel through an incoming webhook. The card title
includes the calling repository's name so multiple repositories can share a
channel. Draft releases are rejected. No checkout, Discord bot, or PAT is needed.

Create a Discord incoming webhook for the destination channel, then configure
`DISCORD_WEBHOOK_URL` as an Actions repository secret or organization secret
available to each calling repository. Secrets stored only in this shared-workflows
repository are not available to callers. Treat the webhook URL as a credential.

### Automatic release integration

Publish this reusable workflow to this repository's `main` branch before adding
callers. In each repository's existing release caller, add this job alongside
`jobs.release` (the release caller example above uses that job ID):

```yaml
  discord-notify:
    needs: release
    if: needs.release.outputs.published == 'true'
    permissions:
      contents: read
    uses: ROBOTIS-GIT/github-workflows/.github/workflows/discord-notify.yml@main
    with:
      version: ${{ needs.release.outputs.version }}
    secrets:
      DISCORD_WEBHOOK_URL: ${{ secrets.DISCORD_WEBHOOK_URL }}
```

This posts only after successful release creation and runs independently of
Docker publishing. Do not use a separate `release: published` event to chain
from the current release workflow: releases created with `GITHUB_TOKEN` do not
trigger it. Notification failure fails the notification job; the published
GitHub Release remains available.

### Manual posting or retry

For an existing release, save this caller as a separate workflow on the calling
repository's default branch, then run it with the release tag. This retries
notification without recreating the release (rerunning release creation fails
its duplicate/version validation).

```yaml
name: Notify Discord
on:
  workflow_dispatch:
    inputs:
      version:
        description: Existing published release tag
        required: true
        type: string
permissions:
  contents: read
jobs:
  discord-notify:
    uses: ROBOTIS-GIT/github-workflows/.github/workflows/discord-notify.yml@main
    with:
      version: ${{ inputs.version }}
    secrets:
      DISCORD_WEBHOOK_URL: ${{ secrets.DISCORD_WEBHOOK_URL }}
```

Long notes are truncated to 1,900 characters plus a link reminder; the title
is limited to 120 characters. These conservative limits accommodate emoji
within Discord embed limits. Empty notes show a link reminder. Mentions are
disabled. Repeated calls post new messages, so check the channel before retrying
a request whose result is uncertain. The workflow does not retry automatically.

Local payload checks: `python3 -m unittest discover -s tests -v` (requires
Python 3, PyYAML, and jq). Live delivery requires a configured calling repository.

## ROS bloom releases

`.github/workflows/bloom-release.yml` is a reusable workflow for repositories
already onboarded to bloom. It releases the **calling repository's published
`X.Y.Z` tag** into existing distro tracks, then creates PRs against
`ros/rosdistro`. It does not merge those PRs or wait for build farm / apt sync.
The shared GitHub Release workflow remains independent; callers opt into bloom.

Tracks run sequentially, with `humble jazzy lyrical rolling` as the default.
If `distros` includes `kilted`, the workflow emits an end-of-life warning,
skips that track, and continues with any other selected tracks.
The workflow temporarily pins each track's `version` and `release_tag` to the
requested release, then restores those settings while preserving bloom's release
revision. Track upstream URLs must identify the calling repository. All source
`package.xml` versions must match the tag. Initial tracks and rosdistro release
entries must already exist. First-time onboarding is
manual. The same source tag must support every selected ROS distribution;
this workflow does not establish compatibility or replace distro build tests.

### Inputs and credentials

| Input | Default | Purpose |
| --- | --- | --- |
| `repository` | Required | Repository key in rosdistro, e.g. `dynamixel_sdk` |
| `release_repository` | Required | Existing GitHub `owner/repository`, e.g. `ros2-gbp/dynamixel_sdk-release` |
| `version` | Required | Published stable release tag, strictly `X.Y.Z` |
| `distros` | `humble jazzy lyrical rolling` | Whitespace-separated existing track names |
| `git_user_name` | Required | Git committer name and DCO identity |
| `git_user_email` | Required | Verified email associated with the signing key |
| `signing_key_fingerprint` | Required | Full 40-character GPG fingerprint registered on GitHub |
| `tools_ref` | `main` | Ref for the helper in `ROBOTIS-GIT/github_workflows` |

Configure these Actions secrets in each caller, or organization secrets available
to it, and pass them explicitly:

- `BLOOM_GITHUB_TOKEN`: a user PAT with push access to the release repository,
  access to the source repository, and permission to push a personal `rosdistro`
  fork and open PRs against `ros/rosdistro`. For a classic token, bloom documents
  `public_repo` and `workflow` scopes for public repositories; private repositories
  need appropriate `repo` access. The caller's `GITHUB_TOKEN` is insufficient.
- `BLOOM_GPG_PRIVATE_KEY`: an ASCII-armored private signing key registered to the
  token owner's GitHub account. Supply it from your existing secure key storage.
- `BLOOM_GPG_PASSPHRASE`: its passphrase; optional for an unencrypted key.

Set Actions variables `BLOOM_GIT_NAME`, `BLOOM_GIT_EMAIL`, and
`BLOOM_GPG_FINGERPRINT` to the intended user's configured Git identity and signing
key fingerprint. New commits receive DCO sign-offs and cryptographic signatures.
Before the first run, create a personal fork of `ros/rosdistro` named `rosdistro`
under the token owner's account. This avoids bloom's interactive fork prompt.
GitHub pushes are guarded by local signature/DCO checks, then GitHub verification
is checked after publication. A signing or verification failure fails the job;
there is no unsigned fallback. A post-push verification failure may leave signed
commits published and needs investigation before retrying.

The workflow uses GitHub-hosted Ubuntu runners and pinned bloom/rosdep versions.
It imports the key into a temporary GPG directory and removes the key, passphrase,
Git configuration, and bloom credentials in an `always()` cleanup step.
Release repositories and their bloom actions must be trusted: bloom executes
track commands with the credentials provided to the job.

### Run automatically after a GitHub Release

Add this job alongside the existing `release` caller job in the consuming
repository. For DynamixelSDK:

```yaml
  bloom-release:
    needs: release
    if: needs.release.outputs.published == 'true'
    permissions:
      contents: read
    uses: ROBOTIS-GIT/github_workflows/.github/workflows/bloom-release.yml@main
    with:
      repository: dynamixel_sdk
      release_repository: ros2-gbp/dynamixel_sdk-release
      version: ${{ needs.release.outputs.version }}
      git_user_name: ${{ vars.BLOOM_GIT_NAME }}
      git_user_email: ${{ vars.BLOOM_GIT_EMAIL }}
      signing_key_fingerprint: ${{ vars.BLOOM_GPG_FINGERPRINT }}
    secrets:
      BLOOM_GITHUB_TOKEN: ${{ secrets.BLOOM_GITHUB_TOKEN }}
      BLOOM_GPG_PRIVATE_KEY: ${{ secrets.BLOOM_GPG_PRIVATE_KEY }}
      BLOOM_GPG_PASSPHRASE: ${{ secrets.BLOOM_GPG_PASSPHRASE }}
```

Other repositories change `repository` and `release_repository`; override
`distros` when their supported tracks differ. Publish the reusable workflow and
helper to `main` before adding callers. When pinning the workflow to a commit,
set `tools_ref` to the **same commit SHA** so its Python helper is pinned too.
The source repository does not need to contain any helper scripts.

Do not use a separate `release: published` event to chain from the existing
release job: releases created with `GITHUB_TOKEN` do not trigger that workflow.
Use its `published`/`version` outputs as above.

### Manual execution and retry

Add a separate caller on the source repository's default branch:

```yaml
name: Release ROS packages
on:
  workflow_dispatch:
    inputs:
      version:
        description: Existing GitHub Release tag (X.Y.Z)
        required: true
        type: string
      distros:
        description: Tracks to release or retry
        default: humble jazzy lyrical rolling
        required: true
        type: string
permissions:
  contents: read
jobs:
  bloom-release:
    uses: ROBOTIS-GIT/github_workflows/.github/workflows/bloom-release.yml@main
    with:
      repository: dynamixel_sdk
      release_repository: ros2-gbp/dynamixel_sdk-release
      version: ${{ inputs.version }}
      distros: ${{ inputs.distros }}
      git_user_name: ${{ vars.BLOOM_GIT_NAME }}
      git_user_email: ${{ vars.BLOOM_GIT_EMAIL }}
      signing_key_fingerprint: ${{ vars.BLOOM_GPG_FINGERPRINT }}
    secrets:
      BLOOM_GITHUB_TOKEN: ${{ secrets.BLOOM_GITHUB_TOKEN }}
      BLOOM_GPG_PRIVATE_KEY: ${{ secrets.BLOOM_GPG_PRIVATE_KEY }}
      BLOOM_GPG_PASSPHRASE: ${{ secrets.BLOOM_GPG_PASSPHRASE }}
```

Retry with the same version and only failed distros if desired. Already-generated
versions reuse their existing release revision and run only the PR phase. Open
PRs from the token owner and versions already registered in rosdistro are skipped.
Downgrades and missing package release tags fail instead of silently rebuilding.
If another track has advanced the shared upstream branch to a newer version,
an older PR-only retry fails rather than proposing the wrong package metadata;
recover that PR manually. Normal same-version multi-distro retries are supported.
Branches and tags are pushed atomically. Only bloom's shared `upstream/<version>`
and `<track-name>/<version>` import tags may be replaced, with explicit leases
against their original SHA; package release tags are not force-updated.
Repositories which disallow this or
require manual approval of generated branch updates need their policy configured
before enabling automation. One distro failure does not prevent the remaining
selected distros from running; the final job fails and reports per-distro results.

Concurrency is scoped to the caller. Designate **one calling repository per
release repository**, and do not run manual bloom releases concurrently with it.
GitHub concurrency may replace a pending run with a newer run; use the manual
caller to recover a skipped version.

Local checks: `python3 -m unittest discover -s tests -v` (PyYAML and jq required).
These verify planning, YAML/shell structure and push guards; live bloom generation,
GitHub credential access, and build farm publication require a configured caller.

## ROS lint

`.github/workflows/ros-lint.yml` runs a single `Code Quality` job. The
`packages` input accepts space-separated ROS package names and defaults to
`*` for all packages.

The job always runs copyright after package selection succeeds. It runs each
of the other checks when at least one selected package has a matching file.

| Files | Checks |
| --- | --- |
| `.c`, `.cc`, `.cpp`, `.cxx`, `.h`, `.hh`, `.hpp`, `.hxx` | cppcheck, cpplint, uncrustify |
| `.py` | flake8, pep257 |
| `CMakeLists.txt`, `.cmake`, `.cmake.in` | lint_cmake |
| `.xml`, including `package.xml` | xmllint |

An interface package with only message definitions, `CMakeLists.txt` and
`package.xml` runs lint_cmake, xmllint and copyright.

## clang-tidy

### Use the existing ROS CI build

If a job already runs `ros-tooling/action-ros-ci`, add the composite action
to that job. It reads the compilation database and generated headers from the
build. It installs clang-tidy if needed and runs no checkout, rosdep or build
commands. A failed check fails the ROS CI job. If that job is already required
on `main`, its existing merge rule covers clang-tidy too.

For example, keep the current DHI job's setup steps and update its last steps
as shown below. Give the build step an `id`, append
`-DCMAKE_EXPORT_COMPILE_COMMANDS=ON` to any existing `extra-cmake-args`, and
pass the workspace output to the action.

```yaml
      - name: Build and Test
        id: ros_ci
        uses: ros-tooling/action-ros-ci@v0.4
        with:
          target-ros2-distro: ${{ matrix.ros_distribution }}
          vcs-repo-file-url: https://raw.githubusercontent.com/ROBOTIS-GIT/dynamixel_hardware_interface/main/dynamixel_hardware_interface_ci.repos
          package-name: dynamixel_hardware_interface
          extra-cmake-args: -DCMAKE_EXPORT_COMPILE_COMMANDS=ON

      - name: Check C++ changes
        if: github.event_name == 'pull_request' && github.base_ref == 'main' && matrix.ros_distribution == 'jazzy'
        uses: ROBOTIS-GIT/github_workflows/clang-tidy@main
        with:
          workspace: ${{ steps.ros_ci.outputs.ros-workspace-directory-name }}
```

The caller controls which events, branches and matrix entries run this step.
Use the same job so the absolute paths in the database still resolve. The
action reads `<workspace>/package.repo` from action-ros-ci v0.3 or v0.4 to
locate the caller under `src/`. For a custom colcon or CMake build, pass
`source_dir` explicitly. For example, use `workspace: .` and `source_dir: .`
when building a checkout at the workspace root with `cmake -S . -B build`.

| Action input | Default | Purpose |
| --- | --- | --- |
| `workspace` | Required | Directory containing `build/compile_commands.json`, relative to `GITHUB_WORKSPACE` |
| `source_dir` | From `package.repo` | Path to the caller's checkout relative to `workspace` |
| `checks` | See `clang-tidy/action.yml` | Comma-separated check patterns |
| `changed_lines_only` | `true` | On PRs, check added and modified lines since the merge base. The checkout needs both commits and their common history |
| `warnings_as_errors` | `*` | Fail on matching checks. Set to `''` for a warning report |

### Build and check in a standalone workflow

Use the reusable workflow when the repository needs a separate build. It
calls the same composite action at the workflow's revision. Choose one of
these two approaches per build to avoid running it twice.

By default, the shared workflow checks C++ on ROS 2 Jazzy when a pull request
targeting `main` opens, receives new commits, or reopens. Add this caller to the
consuming repository once the shared workflow reaches `main`.

```yaml
name: C++ checks
on:
  pull_request:
    branches: [main]
    types: [opened, synchronize, reopened]

permissions:
  contents: read

jobs:
  clang-tidy:
    uses: ROBOTIS-GIT/github_workflows/.github/workflows/clang-tidy.yml@main
```

After the first run, mark the clang-tidy check as required in the target
branch's ruleset to block merges when it fails. The default caller skips
closed PRs, including merges.

To run only after a merge, set `merge_only: true` and change the caller's
event types to `[closed]`. The shared job skips PRs closed without merging.

For `dynamixel_hardware_interface`, add the following inputs to the caller job
to import the SDK and message packages.

```yaml
    with:
      repos_file: dynamixel_hardware_interface_ci.repos
      packages: dynamixel_hardware_interface
```

The selected ROS image supplies its distribution's default clang-tidy version.
To check another branch, change both `branches` in the caller and `target_branch`.
An explicit `workflow_dispatch` caller can run a full check manually. Keep
permissions read-only and pass no secrets. The job runs the caller's build
scripts in a container.

| Input | Default | Purpose |
| --- | --- | --- |
| `ros_distro` | `jazzy` | Select `humble`, `jazzy` or `lyrical` for colcon |
| `target_branch` | `main` | Match the PR's base branch |
| `merge_only` | `false` | Set to `true` to check merged PRs only |
| `build_system` | `colcon` | Choose ROS 2 or standalone `cmake` on Ubuntu 24.04 |
| `repos_file` | Empty | Import public dependencies from a caller-relative vcstool manifest before rosdep runs |
| `packages` | All | Space-separated package names for `colcon build --packages-up-to` |
| `setup_script` | Empty | Bash script relative to the caller's root, e.g. `scripts/install_onnxruntime.sh` for AI Sapiens |
| `checks` | See workflow | Select Clang analyzer, bugprone, performance, ownership and member initialization checks |
| `changed_lines_only` | `true` | Set to `false` to check all selected targets on PRs |
| `warnings_as_errors` | `*` | Fail on matching checks. Use `''` to report warnings or `cppcoreguidelines-owning-memory` to enforce ownership checks alone |

Omit `repos_file` and `packages` for standalone CMake. The setup script runs
before dependency resolution and the build, with the caller's root as its
working directory. For ROS, rosdep resolves the whole source workspace even
when `packages` limits the build.

### File selection in both modes

The action reads `build/compile_commands.json` and selects the caller's C++ source
files. It skips imported packages, build output and source directories named
`third_party`, `third-party`, `vendor`, `external`, `build`, `install` or `_deps`.
Source-only PRs analyze the changed translation units. A changed header triggers
analysis of all selected translation units so the compiler sees it in context.
Only headers included by those targets can produce diagnostics.

The PR filter uses line locations. It can miss a new problem reported on an
unchanged line. Run a full check periodically to cover those cases. Clang's
warning count includes suppressed diagnostics, so use the displayed findings
and job status to evaluate the result.
