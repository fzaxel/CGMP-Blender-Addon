# CGMP
#
# ====================
#
# Overview
# --------
CGMP (CG Modeling Pipeline) is a Blender add-on that provides a lightweight workflow for authoring, managing and exporting game-ready assets inside Blender. It builds upon two previous iterations of streamlining my modelling uproach, but now focusing on generalization for all types of assets and removing limitations on file structures (such as predefined collection structures and naming conventions).
It implements an asset-vault model where assets live in a dedicated "vault" scene and proxies in the working scene represent those assets. Each instance can be dynamically transformed into the source assets, enabling local and seemless modification to the source assets. The add-on uses Geometry Nodes-backed proxy modifiers to switch between proxy instances and full asset geometry, supports hierarchical proxy chains, and automates common asset pipeline tasks (naming, material and UV standards, spawn/export, masking and morph baking).

Key concepts:
- Asset Collections (vault): Organized collections holding the canonical asset geometry and metadata.
- Proxies: Lightweight objects with Geometry Node modifiers that reference Asset Collections. Proxies can be deployed to reveal full assets, transmuted between collections or set to different proxy modes (base/high/low).
- Geometry Node groups: Generated node trees are used for proxy instancing, material overrides, virtual UV generation and slicing/export.
- Virtual UVs & Material Overrides: Per-proxy systems to remap and pack UVs and to replace asset materials at instance time.
- Save Stack: Per-object lightweight snapshot/backup system to duplicate and recall safe states.
- Utilities: Helper operators (origin to bounding box, unify dimension, move to/from cursor, auto-smooth, set draw/display types) to speed up common modeling tasks.
- Handlers: Scene/depsgraph handlers keep proxies, attributes and collection colors in sync.

+ Note: any proxy instance in the scene can be "deployed" — this shows the actual source asset geometry at the instance's transform. That lets you work directly on the original asset while seeing it positioned, rotated and scaled exactly as the instance.

Features
--------
- Asset / Proxy management
  - Convert objects into asset collections and create proxy objects that reference those collections.
  - Create and manage proxy modes (Base / High / Low / Custom) and transmute proxies between collections or modes.
  - Deploy / Undeploy proxies to instantly switch between lightweight proxies and full asset geometry in the scene.
  - Deploy any instance in-place: edit the source asset while it displays at the instance transform — enables fast, non-destructive editing of instances without breaking links to the vault.
  - Support for nested/sub-proxies with recursive mode application.

- Material overrides
  - Detect asset materials and expose per-proxy override slots.
  - Build node-based material override graphs via Geometry Nodes so proxies can present substituted materials without changing source assets.

- Virtual UVs
  - Per-proxy virtual UV mapping: map asset UV channels into proxy-side UV sets, optionally repack islands per virtual UV.
  - Automatic slot syncing and node-tree rebuilding when UV maps or assets change.

- Save Stack (object backups)
  - Create, spawn and recall safe-state backups for mesh objects (lightweight duplicate backups kept per-object).
  - Configurable stack size per-object.

- Morph / Export tooling
  - Bake evaluated proxy geometry to create morph targets and spawn/export assets using a node-based slicing workflow.
  - Raw spawn utility to place exports in a grid for quick previews.

- Utilities & viewport helpers
  - Origin to bounding box (multiple pivot options), move active to cursor, offset by cursor, unify dimensions, auto-smooth and set draw/display types.
  - Color tagging and scene handlers to visually distinguish asset collections, deployed collections, proxies, sub-proxies and objects with shear.

- UI
  - Sidebar panels (CGMP Tools), context menus and a pie menu expose the primary workflows and operators.
  - Dialogs and compact operator menus for interactive settings.

- Robustness & sync
  - Depsgraph handler keeps proxy node inputs, attribute masks, virtual UV slots and collection colors synchronized across scene changes.
  - Automatic checks for node-group uniqueness and repair of missing attributes / UV mappings.

# Requirements
# -----------
# - Blender 3.6.5
#
# Installation
# ------------
# Manual (recommended for development):
# 1. Copy the `CGMP` folder into Blender's addons directory (or keep it in a development folder).
# 2. In Blender: Edit → Preferences → Add-ons → Install... → select the ZIP file (if zipped) or enable the add-on from the list.
# Notes:
# - The package folder name is `CGMP` (the add-on registers panels under "CGMP Tools" in the 3D View).
# - Compiled (.pyc / __pycache__) files were previously committed, remove them from Git and rely on .gitignore.
#
# License
# -------
# See the `LICENSE` file for details.
