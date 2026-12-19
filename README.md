# Orca 3MF Cleaner & Color Splitter v2.0.0

**100% offline all-in-one `.3MF` Sanitizer, Cross-Platform Mesh Auto-Repair (macOS / Linux / Windows), Multi-Format Converter (`OBJ / PLY / GLB / STL -> 3MF`), Color/Part Splitter & Auto-Nester for OrcaSlicer 2.5+.**

100% offline 3MF Sanitizer, Cross-Platform Mesh Auto-Repair (macOS/Linux/Win), Multi-Format Converter (OBJ/PLY/GLB/STL to 3MF), Color Splitter & Auto-Nester for OrcaSlicer 2.5+: repairs holes/normals/non-manifold edges, converts OBJ/PLY/GLB with colors, strips MakerWorld bloat, and previews 3D defects in auto Light/Dark mode.

## What's New in v2.0.0
- **Cross-Platform Mesh Auto-Repair (macOS / Linux / Win):** Stitch open holes (planar ear-clipping + centroid-fan fallback), fix inverted normals & inconsistent winding (BFS + signed volume), weld floating-point vertex cracks, prune non-manifold fins, and verify `0` open / `0` non-manifold edges (`WATERTIGHT`).
- **Multi-Format Converter (`OBJ / PLY / GLB / STL -> Clean 3MF`):**
  - **`.OBJ`:** Multi-object/group (`o`/`g`) and `usemtl` material color mapping, quads, N-gons, negative indices.
  - **`.PLY`:** ASCII, `binary_little_endian`, and `binary_big_endian` with per-vertex RGB color extraction.
  - **`.GLB` (glTF 2.0):** Full node hierarchy transforms, PBR `baseColorFactor` colors mapped to AMS/MMU slots, automatic **Y-Up -> Z-Up** rotation, and automatic **Meters -> mm (`x1000`)** scaling.
- **Interactive 3D Defect Inspector & 2D Plate Map:** Drag-to-orbit 3D viewport highlighting open boundary edges in red before repair.
- **Adaptive Auto Light / Dark Theme:** Automatically follows OrcaSlicer's active Light or Dark mode, plus a manual `Auto / Light / Dark` switch.

## Core Tools
- **MakerWorld / Bambu `.3MF` Sanitizer (`lxml` C-XML):** Strips foreign `Metadata/project_settings.config`, printer overrides, and `G92 E0` bloat while preserving exact `<m:colorgroup>` colors and part names.
- **20+ Color / Extruder Splitter:** Click any color chip to export a single color, or export all colors as a `.ZIP` bundle for single-nozzle printing.
- **Auto-Nest Plate (`rectpack`):** 1-click 2D build-plate packing with 90-degree rotation, `2 / 4 / 6 / 10 mm` gap, `Z = 0` grounding, and XY centering.
- **Disconnected Shell Splitter:** Pure-NumPy Union-Find separates multi-shell models into individual parts.
- **7 Languages & Strictly Low-Risk:** `EN, PT, ES, DE, FR, ZH, JA` · 100% offline · `numpy` + `lxml` + `rectpack` · zero network calls · zero file-open audit popups.
