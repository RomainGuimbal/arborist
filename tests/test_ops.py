"""Push/pull operators driven through a real node editor area."""

import bpy
import pytest

from arborist import utils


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


def _group_node(tree: bpy.types.NodeTree, group: bpy.types.NodeTree):
    node = tree.nodes.new("GeometryNodeGroup")
    node.node_tree = group
    return node


@pytest.fixture
def repository(tmp_path):
    bpy.context.scene.arborist.repository = str(tmp_path)
    return tmp_path


@pytest.fixture
def editor():
    """A node editor area showing ``GeometryNodeTree``, restored afterwards."""
    area = next(a for a in bpy.context.window.screen.areas if a.type == "VIEW_3D")
    original = area.type
    area.type = "NODE_EDITOR"
    space = area.spaces.active
    space.tree_type = "GeometryNodeTree"
    space.pin = True
    try:
        yield area, space
    finally:
        area.type = original


def _run(area, space, idname: str):
    with bpy.context.temp_override(area=area, space_data=space):
        return getattr(bpy.ops.node, idname)()


def test_poll_needs_repository():
    bpy.context.scene.arborist.repository = ""
    assert not bpy.ops.node.arborist_push.poll()
    assert not bpy.ops.node.arborist_pull.poll()


def test_poll_with_repository(repository):
    assert bpy.ops.node.arborist_push.poll()
    assert bpy.ops.node.arborist_pull.poll()


def test_push_without_node_editor_cancels(repository):
    assert bpy.ops.node.arborist_push() == {"CANCELLED"}


def test_pull_without_node_editor_cancels(repository):
    assert bpy.ops.node.arborist_pull() == {"CANCELLED"}


def test_push_operator_writes_the_selected_groups(repository, editor):
    area, space = editor
    root = _tree("Root")
    space.node_tree = root
    _group_node(root, _cube_tree("Inner"))
    _group_node(root, _cube_tree("Skipped")).select = False
    for node in root.nodes:
        if node.node_tree is not None and node.node_tree.name == "Inner":
            node.select = True

    assert _run(area, space, "arborist_push") == {"FINISHED"}

    assert sorted(f.name for f in repository.rglob("*.py")) == ["Inner.py"]


def test_push_operator_reports_an_empty_selection(repository, editor):
    area, space = editor
    root = _tree("Root")
    space.node_tree = root
    _group_node(root, _cube_tree("Inner")).select = False

    assert _run(area, space, "arborist_push") == {"CANCELLED"}


def test_push_operator_reports_an_unwritable_repository(repository, editor):
    area, space = editor
    root = _tree("Root")
    space.node_tree = root
    _group_node(root, _cube_tree("Inner")).select = True
    # A file where the library folder should be makes the write fail.
    blocker = repository / "blocked"
    blocker.write_text("")

    bpy.context.scene.arborist.repository = str(blocker)

    # An ERROR report surfaces as RuntimeError when the operator is called
    # from Python.
    with pytest.raises(RuntimeError, match="Push failed"):
        _run(area, space, "arborist_push")


def test_pull_operator_rebuilds_the_selected_groups(repository, editor):
    area, space = editor
    inner = _cube_tree("Inner")
    outer = _tree("Outer")
    _group_node(outer, inner)
    utils.push_node_to_py(outer, repository, True, bpy.context.scene.arborist)
    bpy.data.node_groups.remove(outer)
    bpy.data.node_groups.remove(inner)

    root = _tree("Root")
    space.node_tree = root
    _group_node(root, _tree("Outer")).select = True

    assert _run(area, space, "arborist_pull") == {"FINISHED"}

    rebuilt = bpy.data.node_groups["Outer"]
    assert "GeometryNodeGroup" in {node.bl_idname for node in rebuilt.nodes}
    assert "Inner" in {tree.name for tree in bpy.data.node_groups}


def test_pull_operator_reports_a_missing_file(repository, editor):
    area, space = editor
    root = _tree("Root")
    space.node_tree = root
    _group_node(root, _tree("Nowhere")).select = True

    with pytest.raises(RuntimeError, match="Nowhere.py"):
        _run(area, space, "arborist_pull")
