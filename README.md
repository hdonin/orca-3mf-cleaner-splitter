# Orca 3MF Cleaner & Color Splitter — v1.0.0

Stop fighting bloated MakerWorld / Bambu Studio `.3MF` files that overwrite your printer presets or trigger `G92 E0` errors — split multicolor `.3MF` assemblies by color and auto-nest parts onto the build plate in 1 click!

## Key Features (100% Offline · Low Risk)
- **🧹 1-Click `.3MF` Sanitizer (Fast `lxml` C-Engine)**: Parses large MakerWorld/Bambu `.3MF` archives at native C speed, stripping `Metadata/project_settings.config`, foreign plate metadata, and unused bloat while keeping clean geometry, part names, and `<m:colorgroup>` filament colors.
- **🎨 Split by Color / Extruder (20+ Colors)**: Automatically groups every part by filament/extruder and exports either 1 color at a time or **all colors in one `.ZIP` bundle** grounded at `Z = 0` — ideal for single-nozzle or per-color plate printing.
- **📐 Auto-Nest Plate (`rectpack`)**: Packs split shells and extracted parts onto the build plate with 90° rotation, selectable gap (`2 / 4 / 6 / 10 mm`), automatic `Z = 0` grounding, and XY centering.
- **🧩 Disconnected Shell Splitter (`.STL` & `.3MF`)**: Separates loose shells via vectorized Union-Find, grounds them to `Z = 0`, and lets you extract only the single part you need to reprint.
- **📊 Instant Mesh Auditor**: Shows bounding box (`X×Y×Z`), volume (`cm³`), estimated PLA weight (`g`), open edges, and detects surface-painted (`paint_color`) meshes transparently.

### More Offline Low-Risk Plugins by SevenLabs 3D (`@sevenlabs3d`)
- **Orca AI Optimizer Pro** · **Orca Customizer Studio** · **Orca Mechanical Parts Studio** · **Orca Honeycomb Storage Wall (HSW) Studio** · **Orca Gridfinity Studio** · **Orca Image to 3MF Studio** · **Orca Keycap & Clicker Studio**
