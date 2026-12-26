# Changelog

## v2.1.1 (2026-12-25)
- **Security Dependency Update:** Pinned `lxml>=6.2.1` to include the latest XML parser security fixes for untrusted `.3mf` files.
- **Workflow Standardization:** Updated the Orca Cloud OIDC workflow (`publish-orca-cloud.yml`) to stay synced with pinned dependencies.

## v2.1.0 (2026-12-22)
- Added UX 2.0 Quick Actions bar (*Auto-Repair + Ground Z=0*, *Split Shells + Auto-Nest*, *Try MakerWorld 3MF*).
- Added explicit identity build-plate transforms and dynamic assembly IDs in clean `.3mf` exports.
- Polished Light & Dark theme contrast for the Quick Actions bar.
- Eliminated runtime permission pop-ups on offline `.3mf`, `.stl`, and `.zip` exports.

# Changelog — Orca 3MF Cleaner & Color Splitter

## v2.0.0 (2026-12-19)
- **Cross-Platform Mesh Auto-Repair (macOS / Linux / Windows):** Pure-NumPy repair engine with zero Windows-only dependencies. Performs spatial vertex welding (configurable tolerance), degenerate & duplicate face removal, `>2`-face non-manifold fin pruning, BFS winding consistency + signed-volume outward normal orientation, and directed boundary-loop hole-filling (planar ear-clipping with centroid-fan fallback), displaying exact Before -> After manifold metrics (`0` open / `0` non-manifold -> `WATERTIGHT`).
- **Multi-Format Converter (`OBJ / PLY / GLB / STL -> Clean 3MF`):** Native in-memory parsers preserving multi-object and multi-material colors:
  - **Wavefront `.OBJ`:** Supports `o`/`g` groups, `usemtl` material-to-extruder color mapping, negative indices, quads, and N-gons.
  - **Stanford `.PLY`:** Supports ASCII, `binary_little_endian`, and `binary_big_endian` with per-vertex RGB color preservation.
  - **glTF 2.0 Binary `.GLB`:** Full scene-graph node transform traversal (`matrix` and TRS quaternions), `POSITION` + `indices` accessors, PBR `baseColorFactor` hex color extraction, automatic **Y-Up -> Z-Up** axis conversion, and automatic **Meters -> mm (`x1000`)** scaling.
- **Interactive 3D Defect Inspector + 2D Plate Map:** Pure-Canvas drag-to-orbit 3D viewport highlighting open boundary edges in red before repair, paired with the 2D XY plate map.
- **Adaptive Auto Light / Dark Theme:** Automatically matches OrcaSlicer / OS Light or Dark mode live, with a manual `Theme: Auto / Light / Dark` override saved in `localStorage`.
- **1-Click Broken Mesh Demo:** Instant built-in broken mesh with open holes, inverted normals, and degenerate faces to test Auto-Repair in one click.

## v1.0.0 (2026-12-12)
- **MakerWorld / Bambu `.3MF` Sanitizer (`lxml` C-XML Engine):** Strips `Metadata/project_settings.config`, foreign printer profiles, and ZIP bloat while preserving exact geometry, names, and `<m:colorgroup>` colors (zero `G92 E0` errors).
- **Split by Color / Extruder:** Groups all parts by extruder/color (20+ colors) and exports any single color or all colors as a ready-to-print `.ZIP` bundle.
- **Auto-Nest Plate (`rectpack`):** 1-click 2D build-plate packing with 90-degree XY rotation, selectable gap (`2 / 4 / 6 / 10 mm`), automatic `Z = 0` grounding, and XY centering.
- **Disconnected Shell Splitter & Mesh Health Auditor:** Pure-NumPy Union-Find shell splitter plus bounding box, volume (`cm3`), PLA weight (`g`), open-edge audit, and 7 languages (`EN, PT, ES, DE, FR, ZH, JA`).
