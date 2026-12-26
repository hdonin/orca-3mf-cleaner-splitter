# Orca 3MF Cleaner & Color Splitter v2.1.1

100% offline **3MF Sanitizer, Cross-Platform Mesh Auto-Repair, Multi-Format Converter (OBJ/PLY/GLB/STL → 3MF), Color/Shell Splitter, Auto-Nester, and 3D Defect Inspector** for OrcaSlicer 2.5+.

## Highlights

- **3MF Sanitizer:** Removes foreign MakerWorld/Bambu printer & process overrides while preserving clean multicolor geometry and extruder assignments.
- **Cross-Platform Mesh Auto-Repair:** Stitches open holes, fixes inverted normals, and audits non-manifold edges on Windows, macOS, and Linux.
- **Multi-Format Converter:** Imports `.obj`, `.ply` (ASCII & Binary), `.glb` (glTF 2.0), and `.stl` with automatic Y-up → Z-up and scale normalization.
- **Color & Shell Splitter + Auto-Nest:** Exports one clean file per color (`.zip` bundle) or separates disconnected shells grounded at `Z = 0` and nested via `built-in MaxRects-BSSF`.
- **UX 2.0 Quick Actions:** One-click *Auto-Repair + Ground Z=0*, *Split Shells + Auto-Nest*, and built-in *Try MakerWorld 3MF* demo.

## What's New in v2.1.1

- Added UX 2.0 Quick Actions bar for faster one-click repair, shell splitting, and testing.
- Improved `.3mf` export compatibility with explicit identity transforms and dynamic assembly IDs.
- Polished Light & Dark theme contrast across the Quick Actions bar and cards.
- Smooth, zero-popup offline `.3mf` / `.stl` / `.zip` exports.

## License & Support

- **License:** MIT License — SevenLabs 3D ([github.com/hdonin](https://github.com/hdonin))
- Free & open-source (MIT) — if this plugin saved you time, you can support future updates on [Ko-fi](https://ko-fi.com/sevenlabs3d).
