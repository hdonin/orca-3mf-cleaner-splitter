# Changelog — Orca 3MF Cleaner & Color Splitter

## v1.0.0
- **MakerWorld / Bambu `.3MF` Sanitizer (`lxml` C-XML Engine)**: Parses large multi-part `.3MF` files with `lxml` (`huge_tree=True`, `recover=True`, `no_network=True`) and strips `Metadata/project_settings.config`, foreign printer profiles, and ZIP bloat while preserving exact geometry, names, and `<m:colorgroup>` colors (zero `G92 E0` errors).
- **Split by Color / Extruder**: Groups all parts by extruder/color (supports 20+ colors) and exports any single color or all colors as a ready-to-print `.ZIP` bundle (ideal for single-nozzle printing).
- **Auto-Nest Plate (`rectpack`)**: 1-click 2D build-plate packing with 90° XY rotation, selectable gap (`2 / 4 / 6 / 10 mm`), automatic `Z = 0` grounding, and XY centering.
- **Disconnected Shell Splitter**: Pure-NumPy Union-Find splits multi-shell `.STL` and `.3MF` files with optional auto `Z = 0` grounding and XY centering.
- **Mesh Health Auditor**: Reports exact dimensions, volume (`cm³`), estimated PLA weight (`g`), open boundary edges, and brush-painted surface warnings (`paint_color`).
- 7 languages (`EN, PT, ES, DE, FR, ZH, JA`), 100% offline, strictly **Low risk**, zero audit popups.
