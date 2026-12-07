# Pants for Birds fork of Backplane_KiCad

CoolNamesAllTaken/Backplane_KiCad is our fork of
[BackplaneWorks/Backplane_KiCad](https://github.com/BackplaneWorks/Backplane_KiCad), the KiCad fork with
headless IPC that Backplane runs. We fix bugs and add features here; we don't file issues or PRs upstream.

| Branch / tag | What |
|---|---|
| `pfb/master` (default) | Our product line: upstream `backplane/master`, plus our commits. |
| `backplane/master`, `main`, … | Upstream's branches as forked; never pushed to. |
| `sync/upstream-<date>-<sha>` | Weekly upstream merges (`pfb-upstream-sync.yml`), one PR each. |
| `backplane-kicad-v<ver>` | A release. `<ver>` = `BACKPLANE_VERSION` = `10.99.0-bp.<n>-pfb.<m>`, where `bp.<n>` is the upstream release our line last merged. Protected; publishing a release never replaces one. |

## Workflows (ours are `pfb-*`; upstream's own stay disabled in this repo)

- `pfb-upstream-sync.yml`: Mondays 06:00 UTC and on demand. Merges upstream `backplane/master` (never a
  rebase) into `sync/upstream-<date>-<sha>`, opens a PR into `pfb/master` and dispatches the Linux build on
  that branch. On a conflict it opens a **draft** PR from `…-conflict` (the upstream tip) naming the
  files; resolve by merging `pfb/master` into that branch. Nothing is merged automatically. The PR lists
  upstream changes to its own build workflow, which `pfb-linux-release.yml` copies.
- `pfb-linux-release.yml`: the Linux x86_64 runtime, built on GitHub-hosted `ubuntu-24.04` in an
  `ubuntu:26.04` container with ccache. A tag `backplane-kicad-v*-pfb.*` publishes the runtime tarball,
  its `-source` tarball (GPL-3.0: the corresponding source), the pinned library sources and `SHA256SUMS`.
  `workflow_dispatch` (input `ref`) builds without publishing. Besides upstream's checks it runs
  `scripts/pfb-pixbuf-check.py`: the bundle's own gdk-pixbuf must decode PNG and SVG with no MIME database
  and no loader environment, or the GTK GUI aborts on a server ("No image loaders are configured";
  bp.13.5 fails it, the glycin-free gdk-pixbuf of upstream #36 passes).
- `pfb-cache-promote.yml`: saves a successful build's compiler cache as the default branch's single
  rolling cache entry, so every branch and tag restores it warm.

## Cutting a release

    git switch pfb/master && git pull
    echo 10.99.0-bp.13.5-pfb.2 > BACKPLANE_VERSION
    git commit -am "release: 10.99.0-bp.13.5-pfb.2" && git push
    git tag -a backplane-kicad-v10.99.0-bp.13.5-pfb.2 -m "Backplane KiCad 10.99.0-bp.13.5-pfb.2" && git push origin backplane-kicad-v10.99.0-bp.13.5-pfb.2

Then pin it in CoolNamesAllTaken/backplane (`native/host/src/kicad/install.rs`, LINUX: version, release,
asset, sha256 from `SHA256SUMS`, size), cut a signed backplane release, and `backplane.py bump` in claud.

Secrets: `PFB_SYNC_TOKEN` (optional, a fine-grained PAT on this repo with Contents, Workflows, Pull
requests and Actions read/write) lets a sync push upstream changes to `.github/workflows` and start PR checks.
