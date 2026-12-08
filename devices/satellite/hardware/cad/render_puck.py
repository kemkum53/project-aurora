"""A product render of the puck from its STL files: Blender as a Python module (pip install bpy==4.2.*, Python 3.11)
and Cycles on the GPU. Run: python render_puck.py [out.png] [samples]; ../../images/puck_render.webp is a crop of it."""
import math
import pathlib
import sys

import bpy
from mathutils import Vector

STL = str(pathlib.Path(__file__).with_name("stl")) + "/"
OUT = sys.argv[1] if len(sys.argv) > 1 else str(pathlib.Path(__file__).with_name("puck_render.png"))
SAMPLES = int(sys.argv[2]) if len(sys.argv) > 2 else 256
HP = 62.5          # total height (mm)
LED_IN, LED_OUT = 17.6, 25.4
BTN = (0.0, 38.0)

bpy.ops.wm.read_factory_settings(use_empty=True)
sc = bpy.context.scene


def imp(name):
    bpy.ops.wm.stl_import(filepath=STL + name)
    o = bpy.context.selected_objects[0]
    bpy.ops.object.transform_apply(location=False, rotation=True, scale=True)
    return o


def bbox(o):
    pts = [o.matrix_world @ Vector(c) for c in o.bound_box]
    return Vector([min(p[i] for p in pts) for i in range(3)]), Vector([max(p[i] for p in pts) for i in range(3)])


def place(o, cx=0.0, cy=0.0, zmin=None, zmax=None):
    bpy.context.view_layer.update()
    lo, hi = bbox(o)
    o.location.x += cx - (lo.x + hi.x) / 2
    o.location.y += cy - (lo.y + hi.y) / 2
    if zmin is not None:
        o.location.z += zmin - lo.z
    if zmax is not None:
        o.location.z += zmax - hi.z
    bpy.context.view_layer.update()


def mat(name, color, rough=0.45, metal=0.0, coat=0.0, emit=None, strength=0.0, sss=0.0):
    m = bpy.data.materials.new(name)
    m.use_nodes = True
    b = m.node_tree.nodes["Principled BSDF"]
    b.inputs["Base Color"].default_value = (*color, 1)
    b.inputs["Roughness"].default_value = rough
    b.inputs["Metallic"].default_value = metal
    b.inputs["Coat Weight"].default_value = coat
    if sss:
        b.inputs["Subsurface Weight"].default_value = sss
        b.inputs["Subsurface Radius"].default_value = (2.0, 1.2, 2.5)
    if emit:
        b.inputs["Emission Color"].default_value = (*emit, 1)
        b.inputs["Emission Strength"].default_value = strength
    return m


# ---------------- the puck ----------------
shell = imp("1_shell_top_down.stl")
shell.rotation_euler.x = math.pi          # printed top down: flip
bpy.ops.object.select_all(action="DESELECT"); shell.select_set(True)
bpy.context.view_layer.objects.active = shell
bpy.ops.object.transform_apply(rotation=True)
place(shell, zmax=HP)
base = imp("2_base.stl")
place(base, zmin=0)
button = imp("5_button.stl")
place(button, *BTN, zmax=HP + 1.2)

for o in (shell, base, button):
    bpy.context.view_layer.objects.active = o
    o.select_set(True)
    bpy.ops.object.shade_auto_smooth(angle=math.radians(30))
    o.select_set(False)

shell.data.materials.append(mat("shell", (0.045, 0.042, 0.055), rough=0.4, coat=0.4))
base.data.materials.append(mat("base", (0.02, 0.018, 0.025), rough=0.55))
button.data.materials.append(mat("button", (0.55, 0.35, 0.95), rough=0.3, emit=(0.45, 0.2, 1.0), strength=1.2))

# LED ring: the light shows through the 0.6 mm skin; an emissive annulus just above the top
bpy.ops.mesh.primitive_circle_add(vertices=128, radius=LED_OUT - 0.4, fill_type="NOTHING", location=(0, 0, HP + 0.06))
ring = bpy.context.active_object
bpy.ops.object.mode_set(mode="EDIT")
bpy.ops.mesh.select_all(action="SELECT")
bpy.ops.mesh.extrude_region_shrink_fatten(TRANSFORM_OT_shrink_fatten={"value": -(LED_OUT - LED_IN - 0.8)})
bpy.ops.object.mode_set(mode="OBJECT")
rm = bpy.data.materials.new("led")
rm.use_nodes = True
nt = rm.node_tree
nt.nodes.clear()
outn = nt.nodes.new("ShaderNodeOutputMaterial")
em = nt.nodes.new("ShaderNodeEmission")
mix = nt.nodes.new("ShaderNodeMixShader")
tr = nt.nodes.new("ShaderNodeBsdfTransparent")
grad = nt.nodes.new("ShaderNodeTexGradient"); grad.gradient_type = "RADIAL"
tc = nt.nodes.new("ShaderNodeTexCoord")
nt.links.new(tc.outputs["Object"], grad.inputs["Vector"])
ramp = nt.nodes.new("ShaderNodeValToRGB")
ramp.color_ramp.elements[0].color = (0.35, 0.08, 1.0, 1)
ramp.color_ramp.elements[1].color = (0.35, 0.08, 1.0, 1)
el = ramp.color_ramp.elements.new(0.5); el.color = (0.05, 0.35, 1.0, 1)
el2 = ramp.color_ramp.elements.new(0.25); el2.color = (0.9, 0.15, 0.9, 1)
nt.links.new(grad.outputs["Fac"], ramp.inputs["Fac"])
nt.links.new(ramp.outputs["Color"], em.inputs["Color"])
em.inputs["Strength"].default_value = 2.4
mix.inputs["Fac"].default_value = 1.0
nt.links.new(tr.outputs[0], mix.inputs[1])
nt.links.new(em.outputs[0], mix.inputs[2])
nt.links.new(mix.outputs[0], outn.inputs["Surface"])
ring.data.materials.append(rm)

# soft violet light spill on the top from the ring
bpy.ops.object.light_add(type="POINT", location=(0, 0, HP + 4))
spill = bpy.context.active_object
spill.data.energy = 0.0; spill.data.color = (0.6, 0.35, 1.0); spill.data.shadow_soft_size = 0.02

# ---------------- floor, world, lights ----------------
bpy.ops.mesh.primitive_plane_add(size=4000, location=(0, 0, 0))
floor = bpy.context.active_object
fm = mat("floor", (0.02, 0.016, 0.03), rough=0.22)
floor.data.materials.append(fm)

w = bpy.data.worlds.new("w"); sc.world = w; w.use_nodes = True
w.node_tree.nodes["Background"].inputs["Color"].default_value = (0.008, 0.005, 0.015, 1)
w.node_tree.nodes["Background"].inputs["Strength"].default_value = 1.0


def area(name, loc, energy, color, size, target=(0, 0, 25)):
    bpy.ops.object.light_add(type="AREA", location=loc)
    l = bpy.context.active_object
    l.name = name; l.data.energy = energy; l.data.color = color; l.data.size = size
    d = Vector(target) - Vector(loc)
    l.rotation_euler = d.to_track_quat("-Z", "Y").to_euler()
    return l


area("key", (-260, -220, 300), 1.8, (1.0, 0.96, 0.98), 180)
area("rim_violet", (240, 200, 120), 6.0, (0.55, 0.25, 1.0), 120)
area("rim_blue", (-260, 180, 90), 3.5, (0.2, 0.45, 1.0), 120)
area("fill", (200, -300, 60), 0.6, (0.9, 0.85, 1.0), 200)

# ---------------- camera ----------------
bpy.ops.object.camera_add(location=(0, -430, 250))
cam = bpy.context.active_object
cam.data.lens = 70
cam.data.clip_start = 1; cam.data.clip_end = 10000
d = Vector((0, 0, 24)) - cam.location
cam.rotation_euler = d.to_track_quat("-Z", "Y").to_euler()
cam.data.dof.use_dof = True
cam.data.dof.aperture_fstop = 2.8
sc.camera = cam

# mm -> m: parent everything to one empty scaled by 0.001
bpy.ops.object.empty_add(location=(0, 0, 0))
root = bpy.context.active_object
for o in list(sc.objects):
    if o is not root:
        o.parent = root
root.scale = (0.001, 0.001, 0.001)
bpy.context.view_layer.update()
for o in sc.objects:
    if o.type == "LIGHT" and o.data.type == "AREA":
        o.data.size *= 0.001
    if o.type == "LIGHT" and o.data.type == "POINT":
        o.data.shadow_soft_size *= 0.001
cam.data.clip_start = 0.01; cam.data.clip_end = 100
bpy.ops.object.empty_add(location=(0, 0, 0.026))
cam.data.dof.focus_object = bpy.context.active_object

# ---------------- render ----------------
sc.render.engine = "CYCLES"
prefs = bpy.context.preferences.addons["cycles"].preferences
for kind in ("OPTIX", "CUDA"):
    try:
        prefs.compute_device_type = kind
        prefs.get_devices()
        if any(dv.type == kind for dv in prefs.devices):
            break
    except TypeError:
        continue
for dv in prefs.devices:
    dv.use = dv.type != "CPU"
sc.cycles.device = "GPU"
sc.cycles.samples = SAMPLES
sc.cycles.use_denoising = True
sc.render.resolution_x, sc.render.resolution_y = 1600, 1200
sc.render.film_transparent = False
sc.view_settings.view_transform = "AgX"
sc.view_settings.look = "AgX - Punchy"

# bloom via the compositor
sc.use_nodes = True
ct = sc.node_tree
ct.nodes.clear()
rl = ct.nodes.new("CompositorNodeRLayers")
gl = ct.nodes.new("CompositorNodeGlare")
gl.glare_type = "FOG_GLOW"; gl.quality = "HIGH"; gl.threshold = 1.0; gl.size = 7; gl.mix = -0.7
comp = ct.nodes.new("CompositorNodeComposite")
ct.links.new(rl.outputs["Image"], gl.inputs["Image"])
ct.links.new(gl.outputs["Image"], comp.inputs["Image"])

sc.render.filepath = OUT
bpy.ops.render.render(write_still=True)
print("devices:", [(dv.name, dv.type, dv.use) for dv in prefs.devices])
print("wrote", OUT)
