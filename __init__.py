"""Blender extension entry point for HW Global Parameters."""

from . import hw_global_parameters as _addon


bl_info = _addon.bl_info


def register():
    _addon.register()


def unregister():
    _addon.unregister()
