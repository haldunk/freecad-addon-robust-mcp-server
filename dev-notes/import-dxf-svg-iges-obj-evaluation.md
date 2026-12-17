# Evaluation: DXF, SVG, IGES and OBJ import tools

Branch: `import-dxf-svg-iges-obj` (from `main` at c45da61, 0.8.1).
No upstream issue or PR mentions DXF or generic open/import (checked 2026-12-17).

## Current state

- `open_document` is `.FCStd`-only by documentation; the bridges call
  `FreeCAD.openDocument(path)` with no format handling.
- Only `import_step` (`Part.insert`) and `import_stl` (`Mesh.insert`) exist
  (`src/freecad_mcp/tools/export.py`), registered with
  `@file_tool(mcp, get_bridge=get_bridge, allow_new_document=True)`.
- File review is classified by tool name in `_FILE_TARGETS`
  (`tools/_registration.py`). A tool missing from it is NOT reviewed.
- The workbench side (`freecad/RobustMCPBridge/.../file_review.py`) is generic
  (action + path from the server): no per-tool workbench change is needed.

## FreeCAD 1.1 import entry points (read from the installed Mod/ tree)

| Format | Module / call | Result | Notes |
| ------ | ------------- | ------ | ----- |
| IGES | `Part.insert(path, docname)` (registered for `*.iges *.igs`) | Part shapes | Same call as `import_step`; trivial. |
| OBJ | `Mesh.insert(path, docname)` (registered for `*.obj`) | `Mesh::Feature` | Same call as `import_stl`; trivial. Alternative `importers.importOBJ.insert` (BIM) builds a group and per-object meshes with materials; BIM module may be absent. |
| SVG | `importSVG.insert(path, docname)` (Draft) | Draft/Part wires, ends with `doc.recompute()` | Needs Draft module; docname missing -> creates doc. Returns None. |
| DXF | `importDXF.insert(path, docname)` (Draft) | depends on mode (Draft / primitives / shapes / fused) | **See dialog problem.** Returns None; stats printed to console. |

## Key risk: DXF import dialog blocks the bridge

`importDXF._import_dxf_file` (`importDXF.py:2850`): when the GUI is up, the
modern importer is used and param `User parameter:BaseApp/Preferences/Mod/Draft`
`dxfShowDialog` is true (default), it runs `DxfImportDialog(...).exec_()`, a
modal dialog. An MCP call executed on the GUI thread will wait for a human and
time out. This is the likely cause of failing DXF opens through the MCP tools.

Options:

1. Set `dxfShowDialog=False` and `DxfImportMode` from the tool for the call,
   restoring both afterwards (try/finally). Expose `import_mode`
   (`draft|primitives|shapes|fused` -> 0..3; default `shapes` = FreeCAD default 2).
2. Bypass `importDXF.insert` and call `ImportGui`/`Import.readDXF` directly.
   More invasive; relies on private API.
Recommend 1. Changing user preferences temporarily is an outward side effect:
document it, restore in `finally`.

## Proposed implementation (follows existing style)

Add to `tools/export.py` (module docstring update) next to `import_stl`:

- `import_iges(file_path, doc_name=None)`: copy of `import_step` using `Part.insert`.
- `import_obj(file_path, doc_name=None)`: copy of `import_stl` using `Mesh.insert`;
  return `objects` list (OBJ may hold several meshes) rather than the last object.
- `import_svg(file_path, doc_name=None)`: `importSVG.insert`; return new objects.
- `import_dxf(file_path, doc_name=None, import_mode="shapes")`: as above with the
  dialog suppression; validate `import_mode` before building code.

Shared pieces to factor: the common "resolve document / count before / list new
objects" code block (currently duplicated in both tools) into a helper like
`_build_import_code(module_call, ...)`, in the manner of
`_build_object_selection_code`.

Touch points (same set as `import_stl`):

- `tools/_registration.py` `_FILE_TARGETS`: four entries `("file_path","read","path")`.
- `tests/unit/test_tools_export.py`: one test per tool.
- `tests/unit/test_file_tool_review.py`: add to the `import_without_initial_document`
  parametrization (module names `Part`, `Mesh`, `importSVG`, `importDXF`) and the
  review-target parametrization (~line 574).
- `tests/unit/test_mcp_protocol.py`: add to `file_tools` set (~line 195).
- `resources/freecad.py` (~1586) capabilities list; `prompts/freecad.py`
  `import_guide` format_info and the tool bullet list (~358), docstring "(STEP, STL)".
- Docs: `README.md` (~575), `docs/guide/tools.md` (~420), `docs/MCP_TOOLS_REFERENCE.md`
  (~862), `AGENTS.md` (~2072), `docs/development/bridge-security-design.md` (~239).
- `CHANGELOG.md`.
- Integration test: a small DXF/SVG fixture in `tests/fixtures`, GUI-mode test for
  the dialog suppression (`tests/integration/test_gui_mode.py` style).

## Open questions

1. Generic `open_document` for foreign formats vs. per-format tools: per-format
   matches the existing style and keeps review classification explicit; a generic
   dispatcher would need extension allow-listing. Recommend per-format.
2. OBJ: `Mesh.insert` (always available) vs BIM importer. Recommend Mesh.
3. IGES/OBJ/DXF/SVG on headless (`FreeCADCmd`): Draft imports need `Draft` loaded;
   verify `import importSVG` works headless (it imports PySide, which may fail).
4. Not yet verified at runtime: the running FreeCAD must not be touched (see
   workspace rules); verify with a separate `FreeCADCmd` process or the unit mocks.
