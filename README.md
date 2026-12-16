# uls-plugins
Official ULS Plugin Repo

See the [future plugin roadmap](ROADMAP.md) for planned ideas, provider investigations, priorities and acceptance criteria. Proposed plugins are not installable until published in the official catalogs. For Core development, see the [current ULS roadmap](https://github.com/mcangeli/universal-led-scoreboard/blob/main/docs/ROADMAP.md).

## Plugin-owned previews

Each official plugin includes a **preview.png** (64×32 noninterlaced 8-bit RGB PNG,
no ancillary chunks, at most 9,000 bytes) and **preview.json** with its
`category`, plugin `version` and short sample `label`. Use synthetic data
only; never include user settings, credentials or actual board snapshots.
The image must represent the stated plugin version. Keep both files in the
plugin directory and update them with any visual/version change.

Add the plugin to the existing `catalog.json` for older ULS versions, then run
`python3 scripts/build-catalog.py` and commit `catalog-v2.json` along with the
plugin. The generated catalog carries bounded base64 preview bytes, allowing
ULS to fetch/cache the entire catalog in one request. Older ULS installations
continue using the unchanged schema-v1 catalog. No Core release is necessary
to list a new official preview on a preview-capable installation.

Run `python3 scripts/build-catalog.py --check` and
`python3 -m unittest discover -s tests` before publication.
