"""Blender version shims. Every use of an API that Blender has deprecated goes through here, so a Blender upgrade
changes one file. See docs/notes/blender53_api.md.
"""
from __future__ import annotations

import bpy

__all__ = ['comp_tree', 'new_material']


def comp_tree(sc, tree=None):
    """The scene's compositor node group; with `tree`, set it first.

    `Scene.compositing_node_group` is deprecated in Blender 5.3 (removal planned for 6.0; the successor entry point is
    `Scene.compositor_effects`). This is the only place in blender2dkits that reads or writes it."""
    if tree is not None:
        sc.compositing_node_group = tree
    return sc.compositing_node_group


def new_material(name):
    """A new material with a node tree. `Material.use_nodes` is deprecated in 5.x (materials always use nodes), so it
    is only set on older versions."""
    mat = bpy.data.materials.new(name)
    if bpy.app.version < (5, 0, 0):
        mat.use_nodes = True
    return mat
