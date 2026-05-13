# hw_globalParameters

`hw_globalParameters` is a Blender 5.1+ extension that implements a Fusion-style **Project Parameters** system. Create named numeric parameters, reference them in expressions, and bind them to any driver-supported Blender property.

## How It Works

Parameters are stored in a table on the current Scene. Evaluated values are mirrored to Scene custom properties prefixed with `pp_`. Drivers read these Scene custom properties directly.

```text
Scene
├── project_parameters: CollectionProperty[ProjectParameterItem]
├── project_parameters_index: IntProperty
└── raw custom properties:
    ├── ["pp_marble_diameter"] = 12.0
    ├── ["pp_clearance"] = 0.6
    └── ["pp_track_width"] = 12.6
```

Driver setup:

```
ID Type: Scene
ID: current scene
Data Path: ["pp_track_width"]
Expression: p
```

## Features

- Named numeric parameters with expressions and dependency resolution
- Safe expression evaluator using `ast` parsing (no unrestricted `eval`)
- Parameters saved in the `.blend` file
- One-click driver binding to object Location, Rotation, and Scale
- Add driven Value nodes to materials
- Driver setup info shown in the panel

## Usage

1. Open the **3D Viewport > Sidebar > Project Params** tab.
2. Add parameters and set base values.
3. Optionally write expressions referencing other parameters (e.g. `marble_diameter + clearance`).
4. Click **Refresh** to re-evaluate.
5. Use the driver info or binding buttons to connect parameters to properties.

## Installation

### Blender 5.1 Extension Install

1. Build the extension zip:

   ```sh
   mkdir -p dist
   zip -j dist/hw_global_parameters-0.1.0.zip blender_manifest.toml __init__.py hw_global_parameters.py README.md
   ```

2. In Blender, open **Edit > Preferences > Extensions**.
3. Use **Install from Disk...** and select `dist/hw_global_parameters-0.1.0.zip`.
4. Enable **hw_globalParameters**.

## Development

`hw_global_parameters.py` contains the add-on implementation. `__init__.py` and `blender_manifest.toml` provide the Blender 5 extension package entry point.

Generated extension zips belong in `dist/`, which is ignored by git.

For future agent work, see `../AGENTS.md` for project context, validation commands, and implementation constraints.
