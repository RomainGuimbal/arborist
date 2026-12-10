"""Tests for the node-editor helpers, mostly pushing trees to python files."""

import bpy
import pytest

from arborist import utils
from arborist.props import props


def _tree(name: str) -> bpy.types.NodeTree:
    tree = bpy.data.node_groups.new(name, "GeometryNodeTree")
    tree.interface.new_socket(
        "Geometry", in_out="OUTPUT", socket_type="NodeSocketGeometry"
    )
    return tree


def _cube_tree(name: str) -> bpy.types.NodeTree:
    tree = _tree(name)
    output = tree.nodes.new("NodeGroupOutput")
    cube = tree.nodes.new("GeometryNodeMeshCube")
    tree.links.new(cube.outputs["Mesh"], output.inputs[0])
    return tree


def _group_tree(name: str, group: bpy.types.NodeTree) -> bpy.types.NodeTree:
    tree = _tree(name)
    output = tree.nodes.new("NodeGroupOutput")
    node = tree.nodes.new("GeometryNodeGroup")
    node.node_tree = group
    tree.links.new(node.outputs[0], output.inputs[0])
    return tree


def _lib(tmp_path, name: str):
    lib = tmp_path / name
    lib.mkdir()
    return lib


def test_helper_trees_are_found_once_each():
    inner = _cube_tree("Inner")
    root = _group_tree("Root", inner)
    other = _group_tree("Other", inner)
    node = root.nodes.new("GeometryNodeGroup")
    node.node_tree = other

    assert [tree.name for tree in utils.group_trees(root)] == ["Inner", "Other"]

    for existing in root.nodes:
        existing.select = False
    assert utils.group_trees(root, selected_only=True) == []

    node.select = True
    assert [tree.name for tree in utils.group_trees(root, selected_only=True)] == [
        "Other"
    ]


def test_push_writes_a_file_per_group(tmp_path):
    lib = _lib(tmp_path, "nodes_a")
    inner = _cube_tree("Inner")
    outer = _group_tree("Outer", inner)

    path = utils.push_node_to_py(outer, lib, True, props())

    assert path == lib / "Outer.py"
    assert sorted(f.name for f in lib.rglob("*.py")) == ["Inner.py", "Outer.py"]


def test_pushed_files_are_valid_python_that_reference_nested_groups(tmp_path):
    lib = _lib(tmp_path, "nodes_b")
    inner = _cube_tree("Inner")
    outer = _group_tree("Outer", inner)
    utils.push_node_to_py(outer, lib, True, props())

    outer_src = (lib / "Outer.py").read_text()
    inner_src = (lib / "Inner.py").read_text()

    compile(outer_src, str(lib / "Outer.py"), "exec")
    compile(inner_src, str(lib / "Inner.py"), "exec")
    # The nested group lives in its own file, so the parent imports it
    # instead of writing a second copy of its class.
    assert f"from {lib.name}.Inner import Inner" in outer_src
    assert "class Inner" not in outer_src
    assert 'class Inner(CustomGeometryGroup):' in inner_src


def test_push_without_overwrite_keeps_the_existing_file(tmp_path):
    lib = _lib(tmp_path, "nodes_c")
    outer = _group_tree("Outer", _cube_tree("Inner"))
    existing = lib / "Outer.py"
    existing.write_text("# written by hand\n")

    path = utils.push_node_to_py(outer, lib, False, props())

    assert path == existing
    assert existing.read_text() == "# written by hand\n"


def test_push_reuses_a_file_found_in_a_subfolder(tmp_path):
    lib = _lib(tmp_path, "nodes_d")
    nested = lib / "archive"
    nested.mkdir()
    existing = nested / "Outer.py"
    existing.write_text("# keep me\n")
    outer = _group_tree("Outer", _cube_tree("Inner"))

    assert utils.push_node_to_py(outer, lib, False, props()) == existing
    assert existing.read_text() == "# keep me\n"
    # Nothing new appears at the top level.
    assert not (lib / "Outer.py").exists()


def test_push_defaults_to_the_scene_properties(tmp_path):
    lib = _lib(tmp_path, "nodes_e")
    outer = _cube_tree("Lone")

    path = utils.push_node_to_py(outer, lib)

    assert path == lib / "Lone.py"
    assert "class Lone" in path.read_text()


def test_pull_rebuilds_the_tree_from_its_file(tmp_path):
    lib = _lib(tmp_path, "nodes_f")
    inner = _cube_tree("Inner")
    outer = _group_tree("Outer", inner)
    utils.push_node_to_py(outer, lib, True, props())

    bpy.data.node_groups.remove(outer)
    bpy.data.node_groups.remove(inner)
    placeholder = bpy.data.node_groups.new("Outer", "GeometryNodeTree")
    before = placeholder.as_pointer()

    path = utils.pull_node_from_py(placeholder, lib, True)

    assert path == lib / "Outer.py"
    # pull rebuilds by name: the old tree is replaced, not refilled in place.
    rebuilt = bpy.data.node_groups["Outer"]
    assert rebuilt.as_pointer() != before
    assert "GeometryNodeGroup" in {node.bl_idname for node in rebuilt.nodes}
    assert "Inner" in {tree.name for tree in bpy.data.node_groups}


def test_pull_without_overwrite_leaves_an_existing_tree_alone(tmp_path):
    lib = _lib(tmp_path, "nodes_g")
    outer = _cube_tree("Outer")
    utils.push_node_to_py(outer, lib, True, props())
    existing = bpy.data.node_groups["Outer"]

    assert utils.pull_node_from_py(existing, lib, False) == lib / "Outer.py"
    assert len(existing.nodes) == 2


def test_pull_reports_a_missing_file(tmp_path):
    lib = _lib(tmp_path, "nodes_h")
    tree = bpy.data.node_groups.new("Nowhere", "GeometryNodeTree")

    with pytest.raises(FileNotFoundError, match="Nowhere.py"):
        utils.pull_node_from_py(tree, lib)
