# PartScribe Agent & LLM Guide

This repository contains **PartScribe**, a procedural solid modeling and mesh art workbench for FreeCAD.

If you are an AI assistant or coding agent asked to generate or modify Python scripts for PartScribe, refer to:
- **Comprehensive API & Generation Rules**: [llms.txt](llms.txt)
- **Core Engine Implementation**: [partscribe/core.py](partscribe/core.py)
- **CAD Primitives**: [partscribe/primitives.py](partscribe/primitives.py)
- **Mesh Art & Solidification**: [partscribe/mesh_art.py](partscribe/mesh_art.py)
- **Model Decompiler**: [partscribe/decompiler.py](partscribe/decompiler.py)
- **Preset Scripts**: [gui/editor_dock.py](gui/editor_dock.py) (lines 1268-1420)

## Quick Invariants for Agents
1. Every script starts with `from partscribe import *`.
2. Visible parts must conclude with `.show("ObjectName")` (e.g., `part.color(0.2, 0.6, 0.9).show("Mount")`).
3. Use operator overloading for CSG booleans (`-` for cut, `+` for union, `&` for intersection).
4. Use method chaining for transforms (`.at(x, y, z)`, `.rotate_z(deg)`, `.fillet(r)`, `.shell(...)`).
5. Units are millimeters (`mm`) and angles are degrees (`°`).
6. Do NOT generate raw OpenCASCADE / standard FreeCAD boilerplate (`Part.makeBox`, `App.Placement`, `doc.addObject`).
7. OpenSCAD scripts (`.scad`) are also natively supported and auto-transpiled into FreeCAD solids.
