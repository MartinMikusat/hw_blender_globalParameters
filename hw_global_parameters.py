bl_info = {
    "name": "hw_globalParameters",
    "author": "Hal Wayland",
    "version": (0, 1, 0),
    "blender": (5, 1, 0),
    "location": "3D Viewport > Sidebar > Project Params",
    "description": "Fusion-style project-level named parameters with driver-based binding",
    "support": "COMMUNITY",
    "category": "3D View",
}

import ast
import math
import re

import bpy
from bpy.props import BoolProperty, CollectionProperty, EnumProperty, FloatProperty, IntProperty, PointerProperty, StringProperty
from bpy.types import Operator, Panel, PropertyGroup, UIList


ADDON_ID = __package__ if __package__ else __name__

PARAM_PREFIX = "pp_"
NAME_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")

_is_updating = False

UNIT_ITEMS = [
    ("NONE", "None", "Plain unitless value"),
    ("LENGTH_MM", "mm", "Length in millimetres"),
    ("LENGTH_CM", "cm", "Length in centimetres"),
    ("LENGTH_M", "m", "Length in metres"),
    ("ANGLE_DEG", "\u00b0", "Angle in degrees"),
    ("ANGLE_RAD", "rad", "Angle in radians"),
]

ALLOWED_FUNCTIONS = {
    "sqrt": math.sqrt,
    "sin": math.sin,
    "cos": math.cos,
    "tan": math.tan,
    "radians": math.radians,
    "degrees": math.degrees,
    "abs": abs,
    "min": min,
    "max": max,
    "round": round,
}

ALLOWED_NODES = {
    ast.Expression,
    ast.Num,
    ast.Constant,
    ast.BinOp,
    ast.UnaryOp,
    ast.Add,
    ast.Sub,
    ast.Mult,
    ast.Div,
    ast.Pow,
    ast.USub,
    ast.UAdd,
    ast.Name,
    ast.Call,
}


def _validate_parameter_name(name):
    return bool(NAME_RE.match(name))


class ProjectParameterItem(PropertyGroup):
    name: StringProperty(
        name="Name",
        default="",
        update=lambda self, ctx: _on_param_changed(ctx),
    )
    value: FloatProperty(
        name="Base Value",
        default=0.0,
        update=lambda self, ctx: _on_param_changed(ctx),
    )
    expression: StringProperty(
        name="Expression",
        default="",
        update=lambda self, ctx: _on_param_changed(ctx),
    )
    evaluated_value: FloatProperty(
        name="Evaluated",
        default=0.0,
    )
    unit: EnumProperty(
        name="Unit",
        items=UNIT_ITEMS,
        default="NONE",
    )
    description: StringProperty(
        name="Description",
        default="",
    )
    enabled: BoolProperty(
        name="Enabled",
        default=True,
        update=lambda self, ctx: _on_param_changed(ctx),
    )
    error: StringProperty(
        name="Error",
        default="",
    )


class ProjectParameterSettings(PropertyGroup):
    pass


class SafeExpressionEvaluator:
    def __init__(self, param_values):
        self._param_values = param_values

    def evaluate(self, expression_text):
        if not expression_text.strip():
            return None
        try:
            tree = ast.parse(expression_text, mode="eval")
        except SyntaxError as e:
            raise ValueError(f"Syntax error: {e}")
        return self._eval_node(tree.body)

    def _eval_node(self, node):
        node_type = type(node)
        if node_type not in ALLOWED_NODES:
            raise ValueError(f"Unsupported expression node: {node_type.__name__}")
        if isinstance(node, ast.Constant):
            if isinstance(node.value, (int, float)):
                return node.value
            raise ValueError(f"Unsupported constant type: {type(node.value).__name__}")
        if isinstance(node, ast.Num):
            return node.n
        if isinstance(node, ast.BinOp):
            left = self._eval_node(node.left)
            right = self._eval_node(node.right)
            op = type(node.op)
            if op is ast.Add:
                return left + right
            if op is ast.Sub:
                return left - right
            if op is ast.Mult:
                return left * right
            if op is ast.Div:
                if right == 0.0:
                    raise ValueError("Division by zero")
                return left / right
            if op is ast.Pow:
                return left ** right
            raise ValueError(f"Unsupported binary operator: {op.__name__}")
        if isinstance(node, ast.UnaryOp):
            operand = self._eval_node(node.operand)
            op = type(node.op)
            if op is ast.USub:
                return -operand
            if op is ast.UAdd:
                return +operand
            raise ValueError(f"Unsupported unary operator: {op.__name__}")
        if isinstance(node, ast.Name):
            name = node.id
            if name in self._param_values:
                return self._param_values[name]
            if name in ALLOWED_FUNCTIONS:
                return ALLOWED_FUNCTIONS[name]
            raise ValueError(f"Unknown parameter: {name}")
        if isinstance(node, ast.Call):
            func_name = node.func.id if isinstance(node.func, ast.Name) else None
            if func_name in ALLOWED_FUNCTIONS:
                args = [self._eval_node(arg) for arg in node.args]
                return ALLOWED_FUNCTIONS[func_name](*args)
            raise ValueError(f"Unknown function: {func_name}")
        raise ValueError(f"Unsupported expression node: {node_type.__name__}")


def _get_preferences(context):
    addon = context.preferences.addons.get(ADDON_ID)
    if addon is None:
        return None
    return addon.preferences


def _on_param_changed(context):
    global _is_updating
    if _is_updating:
        return
    _is_updating = True
    try:
        evaluate_all_parameters(context.scene)
    finally:
        _is_updating = False


def evaluate_all_parameters(scene):
    params = scene.project_parameters
    known = {}
    for p in params:
        if p.enabled and _validate_parameter_name(p.name):
            known[p.name] = None

    resolved = set()
    for p in params:
        if p.enabled and _validate_parameter_name(p.name):
            if not p.expression.strip():
                known[p.name] = p.value
                resolved.add(p.name)
                p.evaluated_value = p.value
                p.error = ""
        else:
            if not p.enabled:
                p.evaluated_value = 0.0
                p.error = ""
            elif not _validate_parameter_name(p.name):
                p.evaluated_value = 0.0
                p.error = "Invalid name"

    evaluator = SafeExpressionEvaluator(known)
    for p in params:
        if p.enabled and _validate_parameter_name(p.name) and p.expression.strip():
            if p.name not in resolved:
                p.evaluated_value = 0.0
                p.error = "Unresolved (may depend on missing/disabled/cyclic parameter)"

    changed = True
    while changed:
        changed = False
        for p in params:
            if not p.enabled or not _validate_parameter_name(p.name) or not p.expression.strip():
                continue
            if p.name in resolved:
                continue
            try:
                val = evaluator.evaluate(p.expression)
            except ValueError as e:
                p.error = str(e)
                continue
            known[p.name] = val
            p.evaluated_value = val
            resolved.add(p.name)
            p.error = ""
            changed = True
            evaluator._param_values = known

    _mirror_to_scene(scene)


def _mirror_to_scene(scene):
    managed = set()
    for p in scene.project_parameters:
        if p.enabled and not p.error and _validate_parameter_name(p.name):
            key = f"{PARAM_PREFIX}{p.name}"
            scene[key] = p.evaluated_value
            managed.add(key)
    stale = [k for k in list(scene.keys()) if k.startswith(PARAM_PREFIX) and k not in managed]
    for k in stale:
        del scene[k]


class PROJECTPARAMS_UL_parameters(UIList):
    def draw_item(self, context, layout, data, item, icon, active_data, active_propname, index):
        if self.layout_type in {"DEFAULT", "COMPACT"}:
            row = layout.row(align=True)
            row.prop(item, "name", text="", emboss=False)
            row.prop(item, "value", text="", emboss=False)
            row.prop(item, "expression", text="", emboss=False)
            row.label(text=f"{item.evaluated_value:.4g}")
            if item.error:
                row.label(text="", icon="ERROR")
            else:
                row.label(text="", icon="CHECKBOX_HLT" if item.enabled else "CHECKBOX_DEHLT")
        elif self.layout_type == "GRID":
            layout.alignment = "CENTER"
            layout.label(text=item.name)


class PROJECTPARAMS_PT_panel(Panel):
    bl_label = "Project Parameters"
    bl_idname = "PROJECTPARAMS_PT_panel"
    bl_space_type = "VIEW_3D"
    bl_region_type = "UI"
    bl_category = "Project Params"

    @classmethod
    def poll(cls, context):
        return context.space_data.type == "VIEW_3D"

    def draw(self, context):
        layout = self.layout
        scene = context.scene
        params = scene.project_parameters
        idx = scene.project_parameters_index

        row = layout.row(align=True)
        row.operator("project_params.add_parameter", text="Add", icon="ADD")
        row.operator("project_params.remove_parameter", text="Remove", icon="REMOVE")
        row.operator("project_params.refresh", text="Refresh", icon="FILE_REFRESH")

        layout.prop(scene, "project_parameters_index", text="")
        layout.template_list(
            "PROJECTPARAMS_UL_parameters",
            "",
            scene,
            "project_parameters",
            scene,
            "project_parameters_index",
            rows=6,
        )

        if 0 <= idx < len(params):
            item = params[idx]
            box = layout.box()
            box.prop(item, "name")
            box.prop(item, "value")
            box.prop(item, "expression")
            row = box.row()
            row.prop(item, "evaluated_value")
            row.enabled = False
            box.prop(item, "unit")
            box.prop(item, "description")
            box.prop(item, "enabled")
            if item.error:
                box.label(text=f"Error: {item.error}", icon="ERROR")

            box = layout.box()
            box.label(text="Driver Setup", icon="DRIVER")
            box.label(text=f'Data Path: ["{PARAM_PREFIX}{item.name}"]')
            box.label(text="ID Type: Scene")
            box.label(text="ID: current scene")
            box.label(text="Expression: p")
            box.separator()
            op = box.operator("project_params.copy_driver_setup", text="Copy Driver Setup")
            op.param_name = item.name

            box = layout.box()
            box.label(text="Bind to Active Object", icon="OBJECT_DATA")
            col = box.column(align=True)
            col.operator("project_params.bind_location_x", text="Bind to Location X")
            col.operator("project_params.bind_location_y", text="Bind to Location Y")
            col.operator("project_params.bind_location_z", text="Bind to Location Z")
            col.separator()
            col.operator("project_params.bind_scale_x", text="Bind to Scale X")
            col.operator("project_params.bind_scale_y", text="Bind to Scale Y")
            col.operator("project_params.bind_scale_z", text="Bind to Scale Z")
            col.separator()
            col.operator("project_params.bind_rotation_x", text="Bind to Rotation X")
            col.operator("project_params.bind_rotation_y", text="Bind to Rotation Y")
            col.operator("project_params.bind_rotation_z", text="Bind to Rotation Z")
            col.separator()
            col.operator("project_params.add_driven_shader_node", text="Add Driven Shader Value Node")


class PROJECTPARAMS_OT_add_parameter(Operator):
    bl_idname = "project_params.add_parameter"
    bl_label = "Add Parameter"
    bl_description = "Add a new project parameter"
    bl_options = {"REGISTER", "UNDO"}

    def execute(self, context):
        scene = context.scene
        item = scene.project_parameters.add()
        item.name = "new_parameter"
        idx = len(scene.project_parameters) - 1
        # Find unique name
        existing = {p.name for p in scene.project_parameters}
        base = "new_parameter"
        counter = 1
        while item.name in existing:
            item.name = f"{base}_{counter}"
            counter += 1
        scene.project_parameters_index = idx
        _on_param_changed(context)
        return {"FINISHED"}


class PROJECTPARAMS_OT_remove_parameter(Operator):
    bl_idname = "project_params.remove_parameter"
    bl_label = "Remove Parameter"
    bl_description = "Remove the selected project parameter"
    bl_options = {"REGISTER", "UNDO"}

    @classmethod
    def poll(cls, context):
        scene = context.scene
        return 0 <= scene.project_parameters_index < len(scene.project_parameters)

    def execute(self, context):
        scene = context.scene
        idx = scene.project_parameters_index
        if 0 <= idx < len(scene.project_parameters):
            scene.project_parameters.remove(idx)
            scene.project_parameters_index = min(idx, len(scene.project_parameters) - 1)
            _on_param_changed(context)
        return {"FINISHED"}


class PROJECTPARAMS_OT_refresh(Operator):
    bl_idname = "project_params.refresh"
    bl_label = "Refresh Parameters"
    bl_description = "Re-evaluate all project parameters and mirror to scene"
    bl_options = {"REGISTER", "UNDO"}

    def execute(self, context):
        evaluate_all_parameters(context.scene)
        return {"FINISHED"}


class PROJECTPARAMS_OT_bind_location_x(Operator):
    bl_idname = "project_params.bind_location_x"
    bl_label = "Bind Location X"
    bl_options = {"REGISTER", "UNDO"}

    @classmethod
    def poll(cls, context):
        return context.object is not None

    def execute(self, context):
        _bind_transform(context, "location", 0)
        return {"FINISHED"}


class PROJECTPARAMS_OT_bind_location_y(Operator):
    bl_idname = "project_params.bind_location_y"
    bl_label = "Bind Location Y"
    bl_options = {"REGISTER", "UNDO"}

    @classmethod
    def poll(cls, context):
        return context.object is not None

    def execute(self, context):
        _bind_transform(context, "location", 1)
        return {"FINISHED"}


class PROJECTPARAMS_OT_bind_location_z(Operator):
    bl_idname = "project_params.bind_location_z"
    bl_label = "Bind Location Z"
    bl_options = {"REGISTER", "UNDO"}

    @classmethod
    def poll(cls, context):
        return context.object is not None

    def execute(self, context):
        _bind_transform(context, "location", 2)
        return {"FINISHED"}


class PROJECTPARAMS_OT_bind_scale_x(Operator):
    bl_idname = "project_params.bind_scale_x"
    bl_label = "Bind Scale X"
    bl_options = {"REGISTER", "UNDO"}

    @classmethod
    def poll(cls, context):
        return context.object is not None

    def execute(self, context):
        _bind_transform(context, "scale", 0)
        return {"FINISHED"}


class PROJECTPARAMS_OT_bind_scale_y(Operator):
    bl_idname = "project_params.bind_scale_y"
    bl_label = "Bind Scale Y"
    bl_options = {"REGISTER", "UNDO"}

    @classmethod
    def poll(cls, context):
        return context.object is not None

    def execute(self, context):
        _bind_transform(context, "scale", 1)
        return {"FINISHED"}


class PROJECTPARAMS_OT_bind_scale_z(Operator):
    bl_idname = "project_params.bind_scale_z"
    bl_label = "Bind Scale Z"
    bl_options = {"REGISTER", "UNDO"}

    @classmethod
    def poll(cls, context):
        return context.object is not None

    def execute(self, context):
        _bind_transform(context, "scale", 2)
        return {"FINISHED"}


class PROJECTPARAMS_OT_bind_rotation_x(Operator):
    bl_idname = "project_params.bind_rotation_x"
    bl_label = "Bind Rotation X"
    bl_options = {"REGISTER", "UNDO"}

    @classmethod
    def poll(cls, context):
        return context.object is not None

    def execute(self, context):
        _bind_transform(context, "rotation_euler", 0)
        return {"FINISHED"}


class PROJECTPARAMS_OT_bind_rotation_y(Operator):
    bl_idname = "project_params.bind_rotation_y"
    bl_label = "Bind Rotation Y"
    bl_options = {"REGISTER", "UNDO"}

    @classmethod
    def poll(cls, context):
        return context.object is not None

    def execute(self, context):
        _bind_transform(context, "rotation_euler", 1)
        return {"FINISHED"}


class PROJECTPARAMS_OT_bind_rotation_z(Operator):
    bl_idname = "project_params.bind_rotation_z"
    bl_label = "Bind Rotation Z"
    bl_options = {"REGISTER", "UNDO"}

    @classmethod
    def poll(cls, context):
        return context.object is not None

    def execute(self, context):
        _bind_transform(context, "rotation_euler", 2)
        return {"FINISHED"}


def _bind_transform(context, data_path, index):
    scene = context.scene
    params = scene.project_parameters
    idx = scene.project_parameters_index
    if not (0 <= idx < len(params)):
        return
    item = params[idx]
    if not _validate_parameter_name(item.name):
        return
    obj = context.object
    driver_path = f'["{PARAM_PREFIX}{item.name}"]'
    fcurve = obj.driver_add(data_path, index)
    driver = fcurve.driver
    driver.type = "SCRIPTED"
    driver.expression = "p"
    var = driver.variables.new()
    var.name = "p"
    var.type = "SINGLE_PROP"
    target = var.targets[0]
    target.id_type = "SCENE"
    target.id = scene
    target.data_path = driver_path


class PROJECTPARAMS_OT_add_driven_shader_node(Operator):
    bl_idname = "project_params.add_driven_shader_node"
    bl_label = "Add Driven Shader Value Node"
    bl_description = "Add a driven Value node to the active material"
    bl_options = {"REGISTER", "UNDO"}

    @classmethod
    def poll(cls, context):
        obj = context.object
        return obj and obj.active_material

    def execute(self, context):
        scene = context.scene
        params = scene.project_parameters
        idx = scene.project_parameters_index
        if not (0 <= idx < len(params)):
            return {"CANCELLED"}
        item = params[idx]
        if not _validate_parameter_name(item.name):
            return {"CANCELLED"}

        mat = context.object.active_material
        if mat.node_tree is None:
            mat.use_nodes = True

        node = mat.node_tree.nodes.new("ShaderNodeValue")
        node.name = f"PP_{item.name}"
        node.label = item.name

        driver_path = f'["{PARAM_PREFIX}{item.name}"]'
        fcurve = node.outputs[0].driver_add("default_value")
        driver = fcurve.driver
        driver.type = "SCRIPTED"
        driver.expression = "p"
        var = driver.variables.new()
        var.name = "p"
        var.type = "SINGLE_PROP"
        target = var.targets[0]
        target.id_type = "SCENE"
        target.id = scene
        target.data_path = driver_path

        node.location = (0, 0)
        self.report({"INFO"}, f"Added driven Value node '{item.name}' to {mat.name}")
        return {"FINISHED"}


class PROJECTPARAMS_OT_copy_driver_setup(Operator):
    bl_idname = "project_params.copy_driver_setup"
    bl_label = "Copy Driver Setup"
    bl_description = "Copy the driver data path to the clipboard for manual driver setup"
    bl_options = {"REGISTER", "INTERNAL"}

    param_name: StringProperty(options={"HIDDEN"})

    def execute(self, context):
        data_path = f'["{PARAM_PREFIX}{self.param_name}"]'
        context.window_manager.clipboard = data_path
        self.report({"INFO"}, f"Copied {data_path} to clipboard")
        return {"FINISHED"}


CLASSES = (
    ProjectParameterItem,
    ProjectParameterSettings,
    PROJECTPARAMS_UL_parameters,
    PROJECTPARAMS_PT_panel,
    PROJECTPARAMS_OT_add_parameter,
    PROJECTPARAMS_OT_remove_parameter,
    PROJECTPARAMS_OT_refresh,
    PROJECTPARAMS_OT_copy_driver_setup,
    PROJECTPARAMS_OT_bind_location_x,
    PROJECTPARAMS_OT_bind_location_y,
    PROJECTPARAMS_OT_bind_location_z,
    PROJECTPARAMS_OT_bind_scale_x,
    PROJECTPARAMS_OT_bind_scale_y,
    PROJECTPARAMS_OT_bind_scale_z,
    PROJECTPARAMS_OT_bind_rotation_x,
    PROJECTPARAMS_OT_bind_rotation_y,
    PROJECTPARAMS_OT_bind_rotation_z,
    PROJECTPARAMS_OT_add_driven_shader_node,
)


def register():
    for cls in CLASSES:
        bpy.utils.register_class(cls)

    bpy.types.Scene.project_parameters = CollectionProperty(type=ProjectParameterItem)
    bpy.types.Scene.project_parameters_index = IntProperty(
        name="Index",
        default=0,
        min=0,
    )
    bpy.types.Scene.project_parameter_settings = PointerProperty(type=ProjectParameterSettings)


def unregister():
    del bpy.types.Scene.project_parameters
    del bpy.types.Scene.project_parameters_index
    del bpy.types.Scene.project_parameter_settings

    for cls in reversed(CLASSES):
        bpy.utils.unregister_class(cls)


if __name__ == "__main__":
    register()
