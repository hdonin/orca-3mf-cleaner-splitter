# Orca 3MF Cleaner & Color Splitter

**100% offline all-in-one 3MF Sanitizer, Cross-Platform Mesh Auto-Repair, Multi-Format Converter (OBJ / PLY / GLB / STL → Clean 3MF), Color/Part Splitter, and Auto-Nester for OrcaSlicer 2.5+.**

Stop MakerWorld and Bambu Studio `.3mf` files from overwriting your printer, filament, or process profiles — and repair non-manifold meshes directly inside OrcaSlicer on Windows, macOS, and Linux.

## Key Features

- **3MF Sanitizer (Zero Foreign Overrides):** Strips embedded printer, process, and filament configs (`Metadata/project_settings.config`, G92 E0 overrides, profile bloat) while preserving clean geometry, part names, and multi-extruder color assignments.
- **Cross-Platform Mesh Auto-Repair:** Pure-NumPy watertight hole stitching (3D ear-clipping), inverted normal correction, and strict directed half-edge non-manifold auditing — works identically on Windows, macOS, and Linux without Windows-only repair services.
- **Multi-Format Converter (OBJ / PLY / GLB / STL → 3MF):** Converts multi-material `.obj`, ASCII/Binary `.ply`, and glTF 2.0 `.glb` files into print-ready `.3mf` with automatic Y-up → Z-up rotation, meter-to-millimeter scaling, and PBR/vertex color preservation.
- **Color & Disconnected Shell Splitter:** Splits multicolor `.3mf` assemblies into one clean file per color (bundled as a ready-to-slice `.zip` for single-extruder printers) or separates disconnected `.stl`/`.3mf` shells with automatic `Z = 0` grounding.
- **Auto-Nest Plate Engine & 3D Defect Inspector:** Packs split parts onto your build plate with `built-in MaxRects-BSSF` and highlights open boundary edges and mesh health in an interactive 2D/3D viewport.
- **UX 2.0 Quick Actions Bar:** One-click shortcuts for *Auto-Repair + Ground Z=0*, *Split Shells + Auto-Nest*, and a built-in *Try MakerWorld 3MF* demo.

## What's New in v2.1.1

- **UX 2.0 Quick Actions Bar:** Faster one-click workflows for mesh repair, shell splitting, and instant demo inspection.
- **Cleaner Multi-Part 3MF Export:** Explicit identity build-plate transforms and dynamic assembly IDs for seamless OrcaSlicer import across large assemblies.
- **Refined Light & Dark Themes:** High-contrast semantic styling across all controls, badges, and quick-action buttons.
- **Zero-Popup Offline Exports:** Smooth `.3mf`, `.stl`, and `.zip` exports with zero external network calls.

## Source & Support

- **Open Source (MIT):** [github.com/hdonin](https://github.com/hdonin) by SevenLabs 3D
- Free & open-source (MIT) — if this plugin saved you time, you can support future updates on [Ko-fi](https://ko-fi.com/sevenlabs3d).
