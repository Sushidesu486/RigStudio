import bpy
import math
import os
import sys
# Blender on e3 does not enable the user site directory by default.
sys.path.append("/home/shouss/.local/lib/python3.13/site-packages")
from mathutils import Vector

OUT_DIR = os.environ.get('RIGSTUDIO_ASSET_OUT', '/home/shouss/workspaces/tripletail/frontend/public/models')
os.makedirs(OUT_DIR, exist_ok=True)

# Blender scene coordinates use x=case length, y=case width, z=height.

def clear_scene():
    bpy.ops.object.select_all(action='SELECT')
    bpy.ops.object.delete(use_global=False)
    for datablocks in (bpy.data.meshes, bpy.data.curves, bpy.data.materials, bpy.data.cameras, bpy.data.lights):
        # Keep materials until explicitly recreated to avoid stale users from causing export noise.
        pass


def make_mat(name, color, metallic=0.0, roughness=0.45, emission=None, emission_strength=0.0):
    mat = bpy.data.materials.get(name) or bpy.data.materials.new(name)
    mat.use_nodes = True
    bsdf = mat.node_tree.nodes.get('Principled BSDF')
    bsdf.inputs['Base Color'].default_value = (*color, 1.0)
    bsdf.inputs['Metallic'].default_value = metallic
    bsdf.inputs['Roughness'].default_value = roughness
    if emission:
        bsdf.inputs['Emission Color'].default_value = (*emission, 1.0)
        bsdf.inputs['Emission Strength'].default_value = emission_strength
    return mat


def apply_bevel(obj, width=0.001, segments=3):
    if width <= 0:
        return
    mod = obj.modifiers.new('small edge radius', 'BEVEL')
    mod.width = width
    mod.segments = segments
    mod.limit_method = 'ANGLE'
    bpy.context.view_layer.objects.active = obj
    bpy.ops.object.modifier_apply(modifier=mod.name)


def cube(name, loc, dims, mat, bevel=0.0):
    bpy.ops.mesh.primitive_cube_add(location=loc)
    obj = bpy.context.object
    obj.name = name
    obj.dimensions = dims
    bpy.ops.object.transform_apply(location=False, rotation=False, scale=True)
    if mat:
        obj.data.materials.append(mat)
    apply_bevel(obj, bevel, 3)
    return obj


def cyl(name, loc, radius, depth, mat, axis='Z', vertices=48, bevel=0.0):
    bpy.ops.mesh.primitive_cylinder_add(vertices=vertices, radius=radius, depth=depth, location=loc)
    obj = bpy.context.object
    obj.name = name
    if axis == 'X':
        obj.rotation_euler[1] = math.pi / 2
    elif axis == 'Y':
        obj.rotation_euler[0] = math.pi / 2
    bpy.ops.object.transform_apply(location=False, rotation=True, scale=False)
    if mat:
        obj.data.materials.append(mat)
    apply_bevel(obj, bevel, 2)
    return obj


def torus(name, loc, major, minor, mat, rotation=(0, 0, 0)):
    bpy.ops.mesh.primitive_torus_add(major_radius=major, minor_radius=minor, major_segments=64, minor_segments=12, location=loc, rotation=rotation)
    obj = bpy.context.object
    obj.name = name
    if mat:
        obj.data.materials.append(mat)
    return obj


def fan_blade(name, loc, radius, thickness, mat, angle, axis='Z'):
    """Create a shallow swept fan blade instead of a radial rectangular bar."""
    inner = radius * 0.18
    outer = radius * 0.86
    samples = (
        (inner, angle - 0.24),
        (outer * 0.68, angle + 0.02),
        (outer, angle + 0.16),
        (outer * 0.92, angle + 0.34),
        (inner * 1.05, angle + 0.08),
    )
    points = [(r * math.cos(a), r * math.sin(a)) for r, a in samples]
    half = max(thickness * 0.18, 0.00025)
    vertices = [(x, y, -half) for x, y in points] + [(x, y, half) for x, y in points]
    count = len(points)
    faces = [tuple(range(count)), tuple(range(count, count * 2))]
    faces.extend((i, (i + 1) % count, (i + 1) % count + count, i + count) for i in range(count))
    mesh = bpy.data.meshes.new(f'{name}_mesh')
    mesh.from_pydata(vertices, [], faces)
    mesh.update()
    obj = bpy.data.objects.new(name, mesh)
    bpy.context.collection.objects.link(obj)
    obj.location = loc
    if axis == 'Y':
        obj.rotation_euler[0] = math.pi / 2
    elif axis == 'X':
        obj.rotation_euler[1] = math.pi / 2
    if mat:
        obj.data.materials.append(mat)
    bevel = obj.modifiers.new('blade edge radius', 'BEVEL')
    bevel.width = min(thickness * 0.18, 0.00035)
    bevel.segments = 2
    bpy.context.view_layer.objects.active = obj
    obj.select_set(True)
    bpy.ops.object.modifier_apply(modifier=bevel.name)
    obj.select_set(False)
    return obj


def fan(name, loc, radius, thickness, mat_frame, mat_blade, axis='Z', blades=9):
    # A real fan reads as an outer ring, four spokes, a hub and swept blades.
    rotation = (0, 0, 0)
    if axis == 'Y':
        rotation = (math.pi / 2, 0, 0)
    elif axis == 'X':
        rotation = (0, math.pi / 2, 0)
    torus(f'{name}_frame_ring', loc, radius * 0.90, max(thickness * 0.48, 0.0008), mat_frame, rotation=rotation)
    for i in range(4):
        angle = i * math.pi / 2
        x = loc[0] + math.cos(angle) * radius * 0.44
        y = loc[1] + math.sin(angle) * radius * 0.44
        z = loc[2]
        brace = cube(f'{name}_frame_spoke_{i:02d}', (x, y, z), (radius * 0.74, max(thickness * 0.45, 0.001), max(thickness * 0.45, 0.001)), mat_frame, bevel=0.0003)
        brace.rotation_euler[2] = angle
        if axis == 'Y':
            brace.rotation_euler[0] = math.pi / 2
        elif axis == 'X':
            brace.rotation_euler[1] = math.pi / 2
    # Swept blades are individual shallow meshes arranged around the hub.
    for i in range(blades):
        a = i * 2 * math.pi / blades
        fan_blade(f'{name}_blade_{i:02d}', loc, radius, thickness, mat_blade, a, axis=axis)
    cyl(f'{name}_hub', loc, radius * 0.17, thickness * 1.3, mat_blade, axis=axis, vertices=32, bevel=0.0005)


def text_mesh(body, loc, size, mat, extrude=0.0004, align='CENTER'):
    curve = bpy.data.curves.new(f'{body}_curve', type='FONT')
    curve.body = body
    curve.align_x = align
    curve.align_y = 'CENTER'
    curve.size = size
    curve.extrude = extrude
    obj = bpy.data.objects.new(body, curve)
    bpy.context.collection.objects.link(obj)
    obj.location = loc
    if mat:
        obj.data.materials.append(mat)
    bpy.context.view_layer.objects.active = obj
    obj.select_set(True)
    bpy.ops.object.convert(target='MESH')
    obj.select_set(False)
    return obj


def finish_and_export(filename):
    # Apply transforms and modifiers before export, then export all mesh objects.
    for obj in list(bpy.context.scene.objects):
        if obj.type == 'MESH':
            bpy.context.view_layer.objects.active = obj
            obj.select_set(True)
            # Bake every object transform into the mesh before glTF export. This keeps
            # the asset origin and dimensions deterministic in Three.js, independent
            # of exporter node-matrix updates.
            bpy.ops.object.transform_apply(location=True, rotation=True, scale=True)
            obj.select_set(False)
    bpy.ops.object.select_all(action='SELECT')
    bpy.context.view_layer.objects.active = bpy.context.selected_objects[0] if bpy.context.selected_objects else None
    path = os.path.join(OUT_DIR, filename)
    bpy.ops.export_scene.gltf(filepath=path, export_format='GLB', export_apply=True, export_materials='EXPORT', export_cameras=False, export_lights=False)
    bpy.ops.object.select_all(action='DESELECT')
    print(f'exported {path}')


def build_s300():
    clear_scene()
    black = make_mat('S300 graphite', (0.025, 0.035, 0.050), metallic=0.72, roughness=0.28)
    edge = make_mat('S300 frame', (0.16, 0.27, 0.40), metallic=0.75, roughness=0.23, emission=(0.015, 0.035, 0.055), emission_strength=0.3)
    mesh = make_mat('S300 mesh', (0.055, 0.09, 0.13), metallic=0.48, roughness=0.34)
    silver = make_mat('S300 I/O metal', (0.32, 0.38, 0.44), metallic=0.78, roughness=0.25)
    rubber = make_mat('S300 feet', (0.012, 0.016, 0.02), metallic=0.05, roughness=0.65)
    led = make_mat('S300 indicator', (0.05, 0.45, 0.92), metallic=0.15, roughness=0.28, emission=(0.03, 0.35, 1.0), emission_strength=2.0)
    # S300 Pro nominal body envelope.  The handle and feet intentionally sit
    # just outside this envelope because they are detachable external parts.
    L, W, H = 0.310, 0.134, 0.205
    rail = 0.003
    # Structural frame and front/back solid panels.
    for x in (rail / 2, L - rail / 2):
        for y in (rail / 2, W - rail / 2):
            cube('vertical frame rail', (x, y, H / 2), (rail, rail, H), edge, 0.0007)
    for z in (rail / 2, H - rail / 2):
        for y in (rail / 2, W - rail / 2):
            cube('length frame rail', (L / 2, y, z), (L, rail, rail), edge, 0.0007)
        for x in (rail / 2, L - rail / 2):
            cube('width frame rail', (x, W / 2, z), (rail, W, rail), edge, 0.0007)
    cube('front solid panel', (rail/2, W/2, H/2), (rail, W-0.008, H-0.008), black, 0.001)
    cube('rear io plate', (L-rail/2, W/2, H/2), (rail, W-0.008, H-0.008), mesh, 0.0007)
    # Side and top/bottom perforated mesh. Thin crossing strips read as real perforation at this scale.
    for y in (rail, W-rail):
        for z in [0.009 + i*0.006 for i in range(29)]:
            cube('side horizontal mesh', (L/2, y, z), (L-0.012, 0.0013, 0.0015), mesh)
        for x in [0.009 + i*0.008 for i in range(38)]:
            cube('side vertical mesh', (x, y, H/2), (0.0015, 0.0013, H-0.012), mesh)
    for z in (rail, H-rail):
        for y in [0.009 + i*0.006 for i in range(20)]:
            cube('top horizontal mesh', (L/2, y, z), (L-0.012, 0.0013, 0.0015), mesh)
        for x in [0.009 + i*0.008 for i in range(38)]:
            cube('top vertical mesh', (x, W/2, z), (0.0015, W-0.012, 0.0013), mesh)
    # Bottom/top rails and a removable side panel lip.
    for x in (L/2,):
        cube('top front lip', (x, rail, H-0.002), (L-0.008, 0.004, 0.004), edge, 0.0008)
        cube('top rear lip', (x, W-rail, H-0.002), (L-0.008, 0.004, 0.004), edge, 0.0008)
    # Carry handle with two uprights and a soft rounded bar.
    for x in (0.075, 0.237):
        cube('handle mount', (x, W/2, H+0.006), (0.012, 0.025, 0.012), edge, 0.002)
    cube('handle grip', (L/2, W/2, H+0.022), (0.19, 0.021, 0.015), rubber, 0.006)
    # Front I/O cluster, power button and status LED.
    cube('usb a', (0.002, W*0.34, H*0.67), (0.002, 0.012, 0.006), silver, 0.0008)
    cube('usb c', (0.002, W*0.58, H*0.67), (0.002, 0.009, 0.004), silver, 0.0008)
    cyl('power button', (0.002, W*0.79, H*0.67), 0.0045, 0.002, edge, axis='X', vertices=32, bevel=0.0007)
    cyl('status led', (0.003, W*0.88, H*0.67), 0.0017, 0.002, led, axis='X', vertices=24)
    # Four low-profile feet and subtle branding.
    for x in (0.022, L-0.022):
        for y in (0.022, W-0.022):
            cyl('rubber foot', (x, y, -0.004), 0.010, 0.008, rubber, vertices=32, bevel=0.001)
    text_mesh('S300 PRO', (0.006, W/2, H*0.42), 0.009, edge, extrude=0.0002)
    finish_and_export('s300-pro.glb')


def build_cpu():
    clear_scene()
    dark = make_mat('cooler shroud', (0.055, 0.075, 0.095), metallic=0.55, roughness=0.3)
    metal = make_mat('cooler aluminum', (0.43, 0.50, 0.56), metallic=0.78, roughness=0.27)
    copper = make_mat('heatpipe copper', (0.58, 0.20, 0.07), metallic=0.88, roughness=0.22)
    blue = make_mat('cooler accent', (0.03, 0.35, 0.68), metallic=0.35, roughness=0.28, emission=(0.02, 0.15, 0.5), emission_strength=0.55)
    # Thermalright AXP90-X53 with its 92 mm fan is approximately
    # 94.5 x 95 x 53 mm overall. Keep the full cooler envelope here so
    # layout clearances and the rendered asset use the same dimensions.
    L=0.0945; W=0.095; H=0.053
    cube('cpu cold plate', (L/2, W/2, 0.003), (L, W, 0.004), copper, 0.001)
    # Low-profile fin stack with visible gaps.
    for i in range(54):
        x = 0.006 + i * ((L-0.012)/53)
        cube('cpu fin', (x, W/2, 0.021), (0.0008, W-0.012, 0.034), metal, 0.0002)
    # Four heatpipes crossing the fin stack.
    for y in (0.018, 0.038, 0.058, 0.078):
        cyl('cpu heatpipe', (L/2, y, 0.040), 0.0015, L-0.012, copper, axis='X', vertices=24)
    cube('cpu fan frame', (L/2, W/2, H-0.003), (L, W, 0.006), dark, 0.002)
    # Noctua NF-A9x14 / AXP90-X53 envelope uses a 92 mm low-profile fan.
    fan('cpu fan', (L/2, W/2, H-0.0015), 0.046, 0.003, dark, blue, axis='Z', blades=9)
    for x in (0.006, L-0.006):
        for y in (0.006, W-0.006):
            cyl('cpu mount', (x, y, H-0.003), 0.0016, 0.007, dark, vertices=20)
    text_mesh('AXP90-X53', (L/2, W/2, 0.052), 0.0055, blue, extrude=0.00012)
    finish_and_export('cpu.glb')


def build_motherboard():
    """Build a Mini-ITX board with the mounting and clearance features used by the S300 Pro.

    The board is authored in its normal desktop orientation.  SceneView rotates
    it into the S300 Pro's vertical sandwich plane beside the GPU riser.
    """
    clear_scene()
    pcb = make_mat('ITX PCB', (0.018, 0.11, 0.075), metallic=0.12, roughness=0.38)
    pcb_edge = make_mat('ITX edge', (0.055, 0.28, 0.18), metallic=0.25, roughness=0.34)
    black = make_mat('ITX socket', (0.018, 0.022, 0.028), metallic=0.25, roughness=0.32)
    heatsink = make_mat('ITX heatsink', (0.30, 0.36, 0.42), metallic=0.78, roughness=0.24)
    silver = make_mat('ITX contacts', (0.64, 0.68, 0.72), metallic=0.85, roughness=0.2)
    gold = make_mat('ITX gold', (0.75, 0.42, 0.08), metallic=0.8, roughness=0.22)
    blue = make_mat('ITX accent', (0.03, 0.28, 0.62), metallic=0.35, roughness=0.3, emission=(0.01, 0.08, 0.25), emission_strength=0.35)

    L, W, T = 0.170, 0.170, 0.0018
    cube('mini itx pcb', (L / 2, W / 2, T / 2), (L, W, T), pcb, 0.001)
    # Board edge plating and four standard Mini-ITX mounting holes.
    cube('pcb edge long', (L / 2, 0.0012, T / 2), (L - 0.008, 0.0024, T + 0.0004), pcb_edge, 0.0003)
    cube('pcb edge short', (0.0012, W / 2, T / 2), (0.0024, W - 0.008, T + 0.0004), pcb_edge, 0.0003)
    for x, y in ((0.010, 0.010), (0.160, 0.010), (0.010, 0.160), (0.160, 0.160)):
        cyl('motherboard standoff hole', (x, y, -0.0002), 0.0032, 0.0024, gold, vertices=24)

    # LGA socket and retention bracket.  This is the physical CPU reference
    # used to place the AXP90 cooler in the vertical tray.
    cube('cpu socket', (0.072, 0.090, 0.004), (0.046, 0.046, 0.004), black, 0.001)
    cube('cpu retention frame', (0.072, 0.090, 0.0068), (0.052, 0.052, 0.002), silver, 0.0008)
    cube('vrm heatsink left', (0.030, 0.112, 0.006), (0.022, 0.045, 0.008), heatsink, 0.001)
    cube('vrm heatsink top', (0.060, 0.145, 0.006), (0.055, 0.018, 0.008), heatsink, 0.001)

    # Two DIMM slots and their latches.
    for x in (0.126, 0.147):
        cube('dimm slot', (x, 0.083, 0.005), (0.007, 0.128, 0.004), black, 0.0005)
        cube('dimm latch near', (x, 0.018, 0.007), (0.009, 0.006, 0.008), silver, 0.0005)
        cube('dimm latch far', (x, 0.148, 0.007), (0.009, 0.006, 0.008), silver, 0.0005)

    # PCIe x16 slot, M.2 heatsink and chipset area.
    cube('pcie x16 slot', (0.019, 0.103, 0.006), (0.140, 0.008, 0.005), black, 0.0005)
    cube('pcie slot contacts', (0.024, 0.104, 0.008), (0.126, 0.0015, 0.002), gold, 0.0002)
    cube('m2 heatsink', (0.100, 0.043, 0.006), (0.051, 0.024, 0.006), heatsink, 0.001)
    cube('chipset heatsink', (0.125, 0.132, 0.006), (0.026, 0.026, 0.007), blue, 0.001)

    # Rear I/O stack along the board edge that meets the S300 Pro rear plate.
    cube('rear io shield', (0.166, 0.085, 0.010), (0.003, 0.145, 0.024), silver, 0.0005)
    for y, height in ((0.026, 0.010), (0.050, 0.014), (0.077, 0.008), (0.101, 0.014), (0.128, 0.010)):
        cube('rear io port', (0.169, y, 0.011), (0.004, 0.015, height), black, 0.0004)
    # Front-panel, USB and fan headers are represented as small serviceable
    # blocks so the cable routing has a physical target in the layout view.
    for x, y in ((0.024, 0.035), (0.024, 0.054), (0.024, 0.137), (0.083, 0.018), (0.104, 0.018)):
        cube('board header', (x, y, 0.006), (0.012, 0.006, 0.006), black, 0.0004)
    text_mesh('ROG STRIX B760-I', (0.102, 0.073, 0.008), 0.0058, pcb_edge, extrude=0.00015)
    text_mesh('LGA1700', (0.072, 0.090, 0.008), 0.0045, blue, extrude=0.0001)
    finish_and_export('motherboard.glb')


def build_gpu():
    clear_scene()
    shroud = make_mat('gpu shroud', (0.045, 0.055, 0.07), metallic=0.62, roughness=0.28)
    backplate = make_mat('gpu backplate', (0.18, 0.22, 0.28), metallic=0.72, roughness=0.25)
    finmat = make_mat('gpu heatsink', (0.40, 0.46, 0.52), metallic=0.82, roughness=0.25)
    accent = make_mat('gpu accent', (0.34, 0.10, 0.72), metallic=0.3, roughness=0.3, emission=(0.18, 0.02, 0.55), emission_strength=0.35)
    silver = make_mat('gpu bracket', (0.52, 0.57, 0.62), metallic=0.85, roughness=0.22)
    # Palit GeForce RTX 4060 Ti Dual OC 8GB, product NE6406TT19P1-1060D.
    # The remaining PCB and fin details are constrained to the manufacturer's
    # 249.9 x 123.5 x 40.1 mm envelope.
    L,W,H = 0.2499, 0.1235, 0.0401
    cube('gpu main shroud', (L/2, W/2, H/2), (L-0.004, W-0.004, H-0.006), shroud, 0.003)
    cube('gpu backplate', (L/2, W/2, H-0.002), (L-0.012, W-0.012, 0.002), backplate, 0.001)
    # Heatsink fins and side rails.
    for i in range(28):
        x=0.014 + i*((L-0.028)/27)
        cube('gpu fin', (x, W/2, 0.025), (0.0012, W-0.024, 0.030), finmat, 0.00025)
    for y in (0.006, W-0.006):
        cube('gpu side rail', (L/2, y, H/2), (L-0.012, 0.003, H-0.008), accent, 0.0008)
    # Two large fans on the visible broad face.
    fan('gpu fan left', (L*0.29, W/2, H+0.002), 0.041, 0.004, shroud, accent, axis='Z', blades=9)
    fan('gpu fan right', (L*0.71, W/2, H+0.002), 0.041, 0.004, shroud, accent, axis='Z', blades=9)
    # I/O bracket and power connector.
    cube('gpu io bracket', (0.002, W/2, H/2), (0.003, W-0.01, H-0.004), silver, 0.0006)
    for y in (0.026, 0.050, 0.074, 0.098):
        cube('gpu io opening', (0.004, y, 0.024), (0.004, 0.014, 0.006), shroud, 0.0005)
    cube('gpu power socket', (L-0.012, W/2, H+0.004), (0.015, 0.022, 0.007), shroud, 0.001)
    text_mesh('PALIT RTX 4060 Ti', (L*0.52, W/2, H+0.006), 0.0045, accent, extrude=0.00015)
    finish_and_export('gpu.glb')


def build_psu():
    clear_scene()
    body = make_mat('psu body', (0.035, 0.045, 0.055), metallic=0.65, roughness=0.34)
    grille = make_mat('psu grille', (0.20, 0.24, 0.28), metallic=0.75, roughness=0.25)
    orange = make_mat('psu fan accent', (0.76, 0.28, 0.06), metallic=0.3, roughness=0.28, emission=(0.35,0.05,0.01), emission_strength=0.25)
    silver = make_mat('psu label', (0.55,0.58,0.60), metallic=0.6, roughness=0.3)
    L,W,H=0.125,0.100,0.063
    cube('psu body', (L/2,W/2,H/2), (L-0.003,W-0.003,H-0.003), body, 0.003)
    fan('psu fan', (L/2, 0.002, H/2), 0.020, 0.003, grille, orange, axis='Y', blades=9)
    for i in range(16):
        x=0.010+i*0.007
        cube('psu grille bar', (x,0.005,H/2), (0.002,0.004,0.050), grille, 0.0004)
    cube('psu outlet', (L-0.003,W*0.5,H*0.5), (0.004,0.030,0.020), grille, 0.001)
    text_mesh('SFX-L 600W', (L/2,W+0.002,H/2), 0.006, silver, extrude=0.00015)
    finish_and_export('psu.glb')


if __name__ == '__main__':
    build_s300()
    build_motherboard()
    build_cpu()
    build_gpu()
    build_psu()
