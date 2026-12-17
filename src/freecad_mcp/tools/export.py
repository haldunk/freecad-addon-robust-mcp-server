"""Export tools for FreeCAD Robust MCP Server.

This module provides tools for exporting FreeCAD documents and objects
to various file formats: STEP, STL, 3MF, OBJ, IGES, and FreeCAD native, and
importing STEP, STL, IGES, OBJ, SVG, and DXF files.
"""

from collections.abc import Awaitable, Callable
from typing import Any

from freecad_mcp.bridge.file_review import file_review_new_document
from freecad_mcp.tools._registration import file_tool


def _build_object_selection_code(object_names: list[str] | None) -> str:
    """Generate Python code for GUI-aware object selection.

    This helper eliminates code duplication across export functions by
    generating the common object selection logic that handles both GUI
    and headless modes appropriately.

    Args:
        object_names: Optional list of specific object names to select.

    Returns:
        Python code string for object selection logic.
    """
    return f"""
# Get objects to export
if {object_names!r} is not None:
    objects = [doc.getObject(n) for n in {object_names!r}]
elif FreeCAD.GuiUp:
    # GUI mode: export visible objects with shapes
    objects = [
        obj for obj in doc.Objects
        if hasattr(obj, 'Shape') and obj.ViewObject and obj.ViewObject.Visibility
    ]
else:
    # Headless mode: export all objects with shapes
    objects = [obj for obj in doc.Objects if hasattr(obj, 'Shape')]
objects = [obj for obj in objects if obj is not None and hasattr(obj, 'Shape')]

if not objects:
    raise ValueError("No exportable objects found")
"""


_DXF_IMPORT_MODES = {"draft": 0, "primitives": 1, "shapes": 2, "fused": 3}


def _build_import_code(file_path: str, doc_name: str | None, import_lines: str) -> str:
    """Generate Python code that imports a file into a document.

    The generated code resolves the destination document the same way as the
    other import tools, runs ``import_lines``, recomputes, and reports the
    objects that were added.

    Args:
        file_path: Path to the file to import.
        doc_name: Document to import into. A new document is created if None
            and there is no active document.
        import_lines: Python statements that perform the import. They can use
            ``doc`` (the destination document) and ``FreeCAD``.

    Returns:
        Python code string that sets ``_result_``.
    """
    return f"""
import os

if not os.path.exists({file_path!r}):
    raise FileNotFoundError("File not found: " + repr({file_path!r}))

doc = None if {file_review_new_document.get()!r} else (FreeCAD.getDocument({doc_name!r}) if {bool(doc_name)!r} else FreeCAD.ActiveDocument)
if doc is None:
    doc = FreeCAD.newDocument("Imported")

before_names = {{obj.Name for obj in doc.Objects}}
{import_lines}
doc.recompute()

new_objects = [obj.Name for obj in doc.Objects if obj.Name not in before_names]
_result_ = {{
    "success": True,
    "document": doc.Name,
    "objects": new_objects,
}}
"""


def register_export_tools(mcp: Any, get_bridge: Callable[[], Awaitable[Any]]) -> None:
    """Register export-related tools with the Robust MCP Server.

    Args:
        mcp: The MCPServer instance (Any to keep registration modules decoupled).
        get_bridge: Async function returning the active bridge connection.
    """

    @file_tool(mcp, get_bridge=get_bridge)
    async def export_step(
        file_path: str,
        object_names: list[str] | None = None,
        doc_name: str | None = None,
    ) -> dict[str, Any]:
        """Export objects to STEP format.

        STEP (Standard for the Exchange of Product Data) is an ISO standard
        for CAD data exchange, widely supported by CAD software.

        Args:
            file_path: Path for the output .step file.
            object_names: List of object names to export. Exports all visible if None.
            doc_name: Document to export from. Uses active document if None.

        Returns:
            Dictionary with export result:
                - success: Whether export was successful
                - path: Path to exported file
                - object_count: Number of objects exported
        """
        bridge = await get_bridge()

        code = f"""
import Part

doc = FreeCAD.ActiveDocument if {doc_name!r} is None else FreeCAD.getDocument({doc_name!r})
if doc is None:
    raise ValueError("No document found")
{_build_object_selection_code(object_names)}
# Combine shapes
if len(objects) == 1:
    shape = objects[0].Shape
else:
    shape = Part.makeCompound([obj.Shape for obj in objects])

shape.exportStep({file_path!r})

_result_ = {{
    "success": True,
    "path": {file_path!r},
    "object_count": len(objects),
}}
"""
        result = await bridge.execute_python(code)
        if result.success:
            return result.result
        raise ValueError(result.error_traceback or "STEP export failed")

    @file_tool(mcp, get_bridge=get_bridge)
    async def export_stl(
        file_path: str,
        object_names: list[str] | None = None,
        doc_name: str | None = None,
        mesh_tolerance: float = 0.1,
    ) -> dict[str, Any]:
        """Export objects to STL format.

        STL (Stereolithography) is commonly used for 3D printing and
        rapid prototyping. It represents surfaces as triangular meshes.

        Args:
            file_path: Path for the output .stl file.
            object_names: List of object names to export. Exports all visible if None.
            doc_name: Document to export from. Uses active document if None.
            mesh_tolerance: Mesh approximation tolerance. Lower = finer mesh.

        Returns:
            Dictionary with export result:
                - success: Whether export was successful
                - path: Path to exported file
                - object_count: Number of objects exported
        """
        bridge = await get_bridge()

        code = f"""
import Mesh
import MeshPart
import Part

doc = FreeCAD.ActiveDocument if {doc_name!r} is None else FreeCAD.getDocument({doc_name!r})
if doc is None:
    raise ValueError("No document found")
{_build_object_selection_code(object_names)}
# Create mesh from shapes using MeshPart (more reliable than manual tessellation)
meshes = []
for obj in objects:
    mesh = MeshPart.meshFromShape(obj.Shape, LinearDeflection={mesh_tolerance})
    meshes.append(mesh)

# Combine meshes
if len(meshes) == 1:
    final_mesh = meshes[0]
else:
    final_mesh = Mesh.Mesh()
    for m in meshes:
        final_mesh.addMesh(m)

final_mesh.write({file_path!r})

_result_ = {{
    "success": True,
    "path": {file_path!r},
    "object_count": len(objects),
}}
"""
        result = await bridge.execute_python(code)
        if result.success:
            return result.result
        raise ValueError(result.error_traceback or "STL export failed")

    @file_tool(mcp, get_bridge=get_bridge)
    async def export_3mf(
        file_path: str,
        object_names: list[str] | None = None,
        doc_name: str | None = None,
        mesh_tolerance: float = 0.1,
    ) -> dict[str, Any]:
        """Export objects to 3MF format.

        3MF (3D Manufacturing Format) is a modern 3D printing format that
        supports richer data than STL, including colors, materials, and
        print settings. It is increasingly preferred over STL for 3D printing.

        Args:
            file_path: Path for the output .3mf file.
            object_names: List of object names to export. Exports all visible if None.
            doc_name: Document to export from. Uses active document if None.
            mesh_tolerance: Mesh approximation tolerance. Lower = finer mesh.

        Returns:
            Dictionary with export result:
                - success: Whether export was successful
                - path: Path to exported file
                - object_count: Number of objects exported
        """
        bridge = await get_bridge()

        code = f"""
import Mesh
import MeshPart
import Part

doc = FreeCAD.ActiveDocument if {doc_name!r} is None else FreeCAD.getDocument({doc_name!r})
if doc is None:
    raise ValueError("No document found")
{_build_object_selection_code(object_names)}
# Create mesh from shapes using MeshPart (more reliable than manual tessellation)
meshes = []
for obj in objects:
    mesh = MeshPart.meshFromShape(obj.Shape, LinearDeflection={mesh_tolerance})
    meshes.append(mesh)

# Combine meshes
if len(meshes) == 1:
    final_mesh = meshes[0]
else:
    final_mesh = Mesh.Mesh()
    for m in meshes:
        final_mesh.addMesh(m)

# Export to 3MF format
final_mesh.write({file_path!r})

_result_ = {{
    "success": True,
    "path": {file_path!r},
    "object_count": len(objects),
}}
"""
        result = await bridge.execute_python(code)
        if result.success:
            return result.result
        raise ValueError(result.error_traceback or "3MF export failed")

    @file_tool(mcp, get_bridge=get_bridge)
    async def export_obj(
        file_path: str,
        object_names: list[str] | None = None,
        doc_name: str | None = None,
        mesh_tolerance: float = 0.1,
    ) -> dict[str, Any]:
        """Export objects to OBJ format.

        OBJ (Wavefront) is a common 3D model format supported by many
        3D graphics applications and game engines.

        Args:
            file_path: Path for the output .obj file.
            object_names: List of object names to export. Exports all visible if None.
            doc_name: Document to export from. Uses active document if None.
            mesh_tolerance: Mesh approximation tolerance. Lower = finer mesh.

        Returns:
            Dictionary with export result:
                - success: Whether export was successful
                - path: Path to exported file
                - object_count: Number of objects exported
        """
        bridge = await get_bridge()

        code = f"""
import Mesh
import MeshPart

doc = FreeCAD.ActiveDocument if {doc_name!r} is None else FreeCAD.getDocument({doc_name!r})
if doc is None:
    raise ValueError("No document found")
{_build_object_selection_code(object_names)}
# Create mesh from shapes using MeshPart (more reliable than manual tessellation)
meshes = []
for obj in objects:
    mesh = MeshPart.meshFromShape(obj.Shape, LinearDeflection={mesh_tolerance})
    meshes.append(mesh)

# Combine meshes
if len(meshes) == 1:
    final_mesh = meshes[0]
else:
    final_mesh = Mesh.Mesh()
    for m in meshes:
        final_mesh.addMesh(m)

final_mesh.write({file_path!r})

_result_ = {{
    "success": True,
    "path": {file_path!r},
    "object_count": len(objects),
}}
"""
        result = await bridge.execute_python(code)
        if result.success:
            return result.result
        raise ValueError(result.error_traceback or "OBJ export failed")

    @file_tool(mcp, get_bridge=get_bridge)
    async def export_iges(
        file_path: str,
        object_names: list[str] | None = None,
        doc_name: str | None = None,
    ) -> dict[str, Any]:
        """Export objects to IGES format.

        IGES (Initial Graphics Exchange Specification) is an older but still
        widely supported CAD data exchange format.

        Args:
            file_path: Path for the output .iges file.
            object_names: List of object names to export. Exports all visible if None.
            doc_name: Document to export from. Uses active document if None.

        Returns:
            Dictionary with export result:
                - success: Whether export was successful
                - path: Path to exported file
                - object_count: Number of objects exported
        """
        bridge = await get_bridge()

        code = f"""
import Part

doc = FreeCAD.ActiveDocument if {doc_name!r} is None else FreeCAD.getDocument({doc_name!r})
if doc is None:
    raise ValueError("No document found")
{_build_object_selection_code(object_names)}
# Combine shapes
if len(objects) == 1:
    shape = objects[0].Shape
else:
    shape = Part.makeCompound([obj.Shape for obj in objects])

shape.exportIges({file_path!r})

_result_ = {{
    "success": True,
    "path": {file_path!r},
    "object_count": len(objects),
}}
"""
        result = await bridge.execute_python(code)
        if result.success:
            return result.result
        raise ValueError(result.error_traceback or "IGES export failed")

    @file_tool(mcp, get_bridge=get_bridge, allow_new_document=True)
    async def import_step(
        file_path: str,
        doc_name: str | None = None,
    ) -> dict[str, Any]:
        """Import a STEP file into FreeCAD.

        Args:
            file_path: Path to the .step file to import.
            doc_name: Document to import into. Creates new if None.

        Returns:
            Dictionary with import result:
                - success: Whether import was successful
                - document: Name of document containing imported objects
                - objects: List of imported object names
        """
        bridge = await get_bridge()

        code = f"""
import Part
import os

if not os.path.exists({file_path!r}):
    raise FileNotFoundError("File not found: " + repr({file_path!r}))

doc = None if {file_review_new_document.get()!r} else (FreeCAD.getDocument({doc_name!r}) if {bool(doc_name)!r} else FreeCAD.ActiveDocument)
if doc is None:
    doc = FreeCAD.newDocument("Imported")

# Get object count before import
before_count = len(doc.Objects)

Part.insert({file_path!r}, doc.Name)
doc.recompute()

# Get new objects
new_objects = [obj.Name for obj in doc.Objects[before_count:]]

_result_ = {{
    "success": True,
    "document": doc.Name,
    "objects": new_objects,
}}
"""
        result = await bridge.execute_python(code)
        if result.success:
            return result.result
        raise ValueError(result.error_traceback or "STEP import failed")

    @file_tool(mcp, get_bridge=get_bridge, allow_new_document=True)
    async def import_stl(
        file_path: str,
        doc_name: str | None = None,
    ) -> dict[str, Any]:
        """Import an STL file into FreeCAD.

        Args:
            file_path: Path to the .stl file to import.
            doc_name: Document to import into. Creates new if None.

        Returns:
            Dictionary with import result:
                - success: Whether import was successful
                - document: Name of document containing imported object
                - object: Name of imported mesh object
        """
        bridge = await get_bridge()

        code = f"""
import Mesh
import os

if not os.path.exists({file_path!r}):
    raise FileNotFoundError("File not found: " + repr({file_path!r}))

doc = None if {file_review_new_document.get()!r} else (FreeCAD.getDocument({doc_name!r}) if {bool(doc_name)!r} else FreeCAD.ActiveDocument)
if doc is None:
    doc = FreeCAD.newDocument("Imported")

Mesh.insert({file_path!r}, doc.Name)
doc.recompute()

# Get the last added object (the imported mesh)
mesh_obj = doc.Objects[-1]

_result_ = {{
    "success": True,
    "document": doc.Name,
    "object": mesh_obj.Name,
}}
"""
        result = await bridge.execute_python(code)
        if result.success:
            return result.result
        raise ValueError(result.error_traceback or "STL import failed")

    @file_tool(mcp, get_bridge=get_bridge, allow_new_document=True)
    async def import_iges(
        file_path: str,
        doc_name: str | None = None,
    ) -> dict[str, Any]:
        """Import an IGES file into FreeCAD.

        Args:
            file_path: Path to the .iges or .igs file to import.
            doc_name: Document to import into. Creates new if None.

        Returns:
            Dictionary with import result:
                - success: Whether import was successful
                - document: Name of document containing imported objects
                - objects: List of imported object names
        """
        bridge = await get_bridge()

        code = _build_import_code(
            file_path,
            doc_name,
            f"import Part\nPart.insert({file_path!r}, doc.Name)",
        )
        result = await bridge.execute_python(code)
        if result.success:
            return result.result
        raise ValueError(result.error_traceback or "IGES import failed")

    @file_tool(mcp, get_bridge=get_bridge, allow_new_document=True)
    async def import_obj(
        file_path: str,
        doc_name: str | None = None,
    ) -> dict[str, Any]:
        """Import a Wavefront OBJ file into FreeCAD as mesh objects.

        Args:
            file_path: Path to the .obj file to import.
            doc_name: Document to import into. Creates new if None.

        Returns:
            Dictionary with import result:
                - success: Whether import was successful
                - document: Name of document containing imported objects
                - objects: List of imported mesh object names
        """
        bridge = await get_bridge()

        code = _build_import_code(
            file_path,
            doc_name,
            f"import Mesh\nMesh.insert({file_path!r}, doc.Name)",
        )
        result = await bridge.execute_python(code)
        if result.success:
            return result.result
        raise ValueError(result.error_traceback or "OBJ import failed")

    @file_tool(mcp, get_bridge=get_bridge, allow_new_document=True)
    async def import_svg(
        file_path: str,
        doc_name: str | None = None,
    ) -> dict[str, Any]:
        """Import an SVG file into FreeCAD as Draft geometry.

        Requires the Draft workbench modules, which ship with FreeCAD.

        Args:
            file_path: Path to the .svg file to import.
            doc_name: Document to import into. Creates new if None.

        Returns:
            Dictionary with import result:
                - success: Whether import was successful
                - document: Name of document containing imported objects
                - objects: List of imported object names
        """
        bridge = await get_bridge()

        code = _build_import_code(
            file_path,
            doc_name,
            f"import importSVG\nimportSVG.insert({file_path!r}, doc.Name)",
        )
        result = await bridge.execute_python(code)
        if result.success:
            return result.result
        raise ValueError(result.error_traceback or "SVG import failed")

    @file_tool(mcp, get_bridge=get_bridge, allow_new_document=True)
    async def import_dxf(
        file_path: str,
        doc_name: str | None = None,
        import_mode: str = "shapes",
    ) -> dict[str, Any]:
        """Import a DXF file into FreeCAD.

        The DXF import dialog is suppressed for this call so that an unattended
        import cannot block waiting for a person. The previous dialog and mode
        preferences are restored afterwards.

        Args:
            file_path: Path to the .dxf file to import.
            doc_name: Document to import into. Creates new if None.
            import_mode: How to create objects: "draft" (Draft objects),
                "primitives" (Part primitives), "shapes" (plain shapes, the
                FreeCAD default) or "fused" (shapes fused per layer).

        Returns:
            Dictionary with import result:
                - success: Whether import was successful
                - document: Name of document containing imported objects
                - objects: List of imported object names
                - import_mode: The import mode that was used
        """
        mode = import_mode.lower()
        if mode not in _DXF_IMPORT_MODES:
            raise ValueError(
                f"Invalid import_mode {import_mode!r}. "
                f"Use one of: {', '.join(_DXF_IMPORT_MODES)}"
            )
        bridge = await get_bridge()

        code = _build_import_code(
            file_path,
            doc_name,
            f"""import importDXF

draft_params = FreeCAD.ParamGet("User parameter:BaseApp/Preferences/Mod/Draft")
saved_show_dialog = draft_params.GetBool("dxfShowDialog", True)
saved_mode = draft_params.GetInt("DxfImportMode", 2)
draft_params.SetBool("dxfShowDialog", False)
draft_params.SetInt("DxfImportMode", {_DXF_IMPORT_MODES[mode]})
try:
    importDXF.insert({file_path!r}, doc.Name)
finally:
    draft_params.SetBool("dxfShowDialog", saved_show_dialog)
    draft_params.SetInt("DxfImportMode", saved_mode)""",
        )
        result = await bridge.execute_python(code)
        if result.success:
            return {**result.result, "import_mode": mode}
        raise ValueError(result.error_traceback or "DXF import failed")
