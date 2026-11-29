"""Aurora voice satellite, puck v1 (2026-11-17): a plain smart-speaker disc, no camera.

Top: speaker grille in the middle, the LED ring right under the top around it (0.6 mm skin), two mic holes,
one button. Inside: speaker facing up under the ring, ESP32 standing at the back (pins and dupont plugs point
to the middle, under the speaker), perfboard flat at the front, amplifier on the right. One cable: the ESP32's
COM USB-C port, reachable through one opening at the right back, powers everything (the board's IN-OUT pad is
bridged so its 5V pin carries USB 5 V to the amplifier) and is used for programming.

Parts (all print without supports):
  shell  : top + side wall, printed upside down (top on the bed: the LED skin and the grille are the first layers)
  base   : bottom plate with the 45-degree foot chamfer, the electronics holders; 3 screws into the shell
  holder : under the LED ring: ring retainer + speaker lip and collar, 3 screws into posts under the top
  shim   : 1 mm plate between the ring and the holder (stops rattling; or a diffuser sheet)
  button : cap through the top, flange inside, presses a 6x6 tact switch
  bridge : small flat plate carrying the switch, 2 screws into two posts under the top
Coordinates: z up, z = 0 under the base, front = -Y. Sizes of the modules: hardware/BOM.md.
"""
import math

from build123d import *

# ---------------- outline ----------------
D = 110.0
RP = D / 2               # 55
WALL = 2.4
R_IN = RP - WALL         # 52.6
BASE_T = 3.0             # base plate (with the bottom chamfer), shell sits on it
HP = 62.5                # total height
CHT = 6.0                # top 45-degree chamfer
TOP_T = 2.4              # top plate
SKIN = 0.6               # LED skin
CLR = 0.3
Z_TOP_IN = HP - TOP_T    # 60.1: underside of the top plate

# ---------------- top stack (from the top down) ----------------
RING_OD, RING_ID, RING_H = 50.0, 36.0, 3.4
LED_IN, LED_OUT = 17.6, 25.4         # LED pocket under the skin
SHIM_T = 1.0
RET_T = 2.0                          # holder: ring retainer
SOUND_D = 37.0
LIP_ID, LIP_T = 46.0, 2.5
SPK_D, SPK_H = 50.0, 20.0
COLLAR_L, COLLAR_W = 10.0, 1.6
SEAT_D = RING_OD + 2 * CLR           # 50.6
z_ring_top = HP - SKIN - 0.1         # LED tops just under the skin
z_ring_bot = z_ring_top - RING_H     # 58.4
z_ret_top = z_ring_bot - SHIM_T      # 57.4
z_ret_bot = z_ret_top - RET_T        # 55.4
z_spk_top = z_ret_bot - LIP_T        # 52.9
z_spk_bot = z_spk_top - SPK_H        # 32.9
POST_R, POST_D = 31.0, 7.0
POST_ANG = (30, 150, 270)
GRILLE_R, HOLE_D, PITCH = 15.5, 2.0, 3.0

# ---------------- mics, button ----------------
MICS = ((-32.0, -16.5), (32.0, -16.5))   # front left / front right, 64 mm apart
MIC_POCKET, MIC_PIN_Y = 14.4, 3.7
BTN = (0.0, 38.0)                        # back (its cradle clears the speaker holder)
BTN_D = 10.0
SW = 6.0                                 # tact switch 6x6x4.3

# ---------------- electronics (references, positions) ----------------
PCB_L, PCB_TOTAL, PCB_W, PCB_T = 57.15, 63.4, 27.94, 1.6
ESP_Y = 36.4             # back face of the ESP32 PCB (pins and plugs point to -Y from here)
ESP_Z0 = BASE_T + 1.0    # bottom edge of the standing board
AMP = (18.0, 19.0)
AMP_C = (37.0, 1.0)      # between the mic plugs (front) and the ESP32 plugs (back)
AMP_Z = 31.5             # amp board underside (pins and plugs below it)
PERF = (49.0, 34.0)      # measured by the user: 4.9 x 3.4 cm
PERF_C = (0.0, -27.0)    # corners stay inside the base lip (r 50.7)
PERF_Z = BASE_T + 1.5
PLUG = 25.0              # header + dupont housing + wire bend, mm

# ---------------- joints ----------------
BOSS_R, BOSS_D, BOSS_H = 49.6, 7.0, 12.0
BOSS_ANG = (90, 210, 330)
PILOT, SCREW = 2.5, 3.3


def rev(pts):
    with BuildPart() as p:
        with BuildSketch(Plane.XZ):
            with BuildLine():
                Polyline(*pts, close=True)
            make_face()
        revolve(axis=Axis.Z)
    return p.part


def cz(r, h, x, y, z0):
    """Vertical cylinder from z0 up by h."""
    return Cylinder(r, h, align=(Align.CENTER, Align.CENTER, Align.MIN)).moved(Location((x, y, z0)))


def box(sx, sy, sz, x, y, z0):
    return Box(sx, sy, sz, align=(Align.CENTER, Align.CENTER, Align.MIN)).moved(Location((x, y, z0)))


def polar(r, a):
    return r * math.cos(math.radians(a)), r * math.sin(math.radians(a))


# ======================= shell =======================
outer = rev([(0, BASE_T), (RP, BASE_T), (RP, HP - CHT), (RP - CHT, HP), (0, HP)])
CH_OFF = WALL * math.sqrt(2)
z1 = HP - CHT + RP - CH_OFF - R_IN                       # where the inner 45-degree chamfer starts
inner = rev([(0, BASE_T - 1), (R_IN, BASE_T - 1), (R_IN, z1),
             (RP - CH_OFF - (Z_TOP_IN - (HP - CHT)), Z_TOP_IN), (0, Z_TOP_IN)])
shell = outer - inner

# LED pocket from inside (skin left on top), centring wall around the ring with a wire notch
shell -= cz(LED_OUT, TOP_T - SKIN, 0, 0, Z_TOP_IN - 0.01) - cz(LED_IN, TOP_T + 2, 0, 0, Z_TOP_IN - 1)
ring_wall = cz(LED_OUT + 1.6, Z_TOP_IN - z_ring_bot, 0, 0, z_ring_bot) - cz(LED_OUT, 20, 0, 0, z_ring_bot - 1)
ring_wall -= box(10, 20, 20, 0, SEAT_D / 2, z_ring_bot - 1)                # wires out to the back
shell += ring_wall
# grille
for j in range(-8, 9):
    for i in range(-8, 9):
        gx, gy = i * PITCH + (j % 2) * PITCH / 2, j * PITCH * 0.866
        if math.hypot(gx, gy) <= GRILLE_R:
            shell -= cz(HOLE_D / 2, TOP_T + 2, gx, gy, Z_TOP_IN - 1)
# holder posts (M2.5 self-tapping)
for a in POST_ANG:
    x, y = polar(POST_R, a)
    shell += cz(POST_D / 2, Z_TOP_IN - z_ret_top, x, y, z_ret_top) - cz(1.0, 8, x, y, z_ret_top - 1)
# mics: seat 1 mm into the top, 3 mm port, slots for the trimmed pin ends, a cup around
for mx, my in MICS:
    shell += cz(MIC_POCKET / 2 + 1.6, 2.4, mx, my, Z_TOP_IN - 2.4) - cz(MIC_POCKET / 2, 5, mx, my, Z_TOP_IN - 4)
    shell -= cz(MIC_POCKET / 2, 1.0, mx, my, Z_TOP_IN - 0.01)
    shell -= cz(1.5, TOP_T + 2, mx, my, Z_TOP_IN - 1)
    for s in (-1, 1):
        shell -= box(7.6, 3.2, 1.0, mx, my + s * MIC_PIN_Y, Z_TOP_IN + 0.99)
# button: hole, cradle for the switch (open to -X to slide it in, slots for its legs)
bx, by = BTN
shell -= cz(BTN_D / 2 + 0.25, TOP_T + 2, bx, by, Z_TOP_IN - 1)
FL_T = 1.2                                      # cap flange under the top
z_sw_top = Z_TOP_IN - FL_T - 0.4                # switch actuator top
z_sw_floor = z_sw_top - 4.3                     # switch body bottom
# two posts down from the top; a separate flat "button bridge" carrying the switch screws onto them
BR_X, BR_T = 12.0, 2.0                          # posts at bx +- 12 (clear of the 15.4 mm flange)
for s in (-1, 1):
    shell += cz(3.0, Z_TOP_IN - z_sw_floor + 0.01, bx + s * BR_X, by, z_sw_floor) - cz(1.0, 8, bx + s * BR_X, by, z_sw_floor - 1)
# screw bosses for the base, top end chamfered 45 degrees (prints upside down without support)
for a in BOSS_ANG:
    x, y = polar(BOSS_R, a)
    b = cz(BOSS_D / 2, HP - BASE_T, x, y, BASE_T) - cz(PILOT / 2, BOSS_H, x, y, BASE_T - 0.1)
    shell += b & outer
# openings: USB-C power (left, low) and the ESP32's two USB ports (right back)
esp_end_x = PCB_TOTAL / 2
usb_y = ESP_Y + PCB_T + 1.6
def usb_hole(zc, w=12.5, h=8.0, flat=4.0):
    # rectangle whose lower corners (model) are cut at 45 degrees: printed upside down only a 4 mm bridge is left
    k = (w - flat) / 2
    with BuildPart() as p:
        with BuildSketch(Plane.YZ):
            Polygon((-w / 2, h / 2), (w / 2, h / 2), (w / 2, -h / 2), (flat / 2, -h / 2 - k), (-flat / 2, -h / 2 - k),
                    (-w / 2, -h / 2), align=None)
        extrude(amount=8, both=True)
    return p.part.moved(Location((esp_end_x + 6, usb_y, zc)))


COM_Z = ESP_Z0 + 8.0      # COM port: ~19.9 mm from the 3V3 edge (on top), ~8 mm above the bottom edge
shell -= usb_hole(COM_Z)

# ======================= base =======================
base = rev([(0, 0), (RP - 3, 0), (RP, 3), (0, 3)])
# centring lip inside the shell, notched at the bosses
lip = cz(R_IN - CLR, 3, 0, 0, BASE_T) - cz(R_IN - CLR - 1.6, 4, 0, 0, BASE_T - 0.5)
for a in BOSS_ANG:
    x, y = polar(BOSS_R, a)
    lip -= cz(BOSS_D / 2 + 0.6, 5, x, y, BASE_T - 1)
lip -= box(70, 24, 10, 0, ESP_Y + 8, BASE_T - 1)                            # the ESP32's corners reach the wall
base += lip
for a in BOSS_ANG:
    x, y = polar(BOSS_R, a)
    base -= cz(SCREW / 2, 10, x, y, -1)
    base -= Cone(3.2, SCREW / 2, 1.8, align=(Align.CENTER, Align.CENTER, Align.MIN)).moved(Location((x, y, -0.01)))
# ESP32: two pads under its bottom edge, a back stop for its upper part, a clip for the module end
for px in (-18.0, 18.0):
    base += box(6, PCB_T + 2, ESP_Z0 - BASE_T, px, ESP_Y + PCB_T / 2, BASE_T)
    base += box(6, 2, 10, px, ESP_Y + PCB_T + 1.0 + 3.4, BASE_T)         # behind the board (component side)
clip = box(5, PCB_T + 3.2 + 4, 12, -PCB_TOTAL / 2 + 3, ESP_Y + (PCB_T + 3.2) / 2, BASE_T)
clip -= box(6, PCB_T + 3.2 + 0.4, 20, -PCB_TOTAL / 2 + 3, ESP_Y + (PCB_T + 3.2) / 2, ESP_Z0)
base += clip
# amplifier: two posts under its terminal edge (the pin edge hangs over the plugs)
for dx in (-6, 6):
    base += cz(2.5, AMP_Z - BASE_T, AMP_C[0] + dx, AMP_C[1] + AMP[1] / 2 - 3, BASE_T)
# perfboard: four corner posts with a lip
for sx in (-1, 1):
    for sy in (-1, 1):
        px, py = PERF_C[0] + sx * (PERF[0] / 2 - 2), PERF_C[1] + sy * (PERF[1] / 2 - 2)
        base += box(5, 5, PERF_Z - BASE_T, px, py, BASE_T)
        base += box(5, 5, 2.0, px + sx * 2.4, py + sy * 2.4, BASE_T) - box(PERF[0] + 0.4, PERF[1] + 0.4, 9, *PERF_C, BASE_T)
# nothing on the base may reach into the shell wall
base = (base & (rev([(0, 0), (RP - 3, 0), (RP, 3), (0, 3)]) + cz(R_IN - CLR, HP, 0, 0, 0)))

# ======================= holder =======================
yb = 0
holder = cz(SEAT_D / 2 + 2.0, RET_T, 0, 0, z_ret_bot)
for a in POST_ANG:                                           # ears to the posts
    x, y = polar(POST_R, a)
    ear = cz(POST_D / 2, RET_T, x, y, z_ret_bot)
    ear += Box(POST_R, POST_D, RET_T, align=(Align.MIN, Align.CENTER, Align.MIN)).rotate(Axis.Z, a).moved(
        Location((0, 0, z_ret_bot)))
    holder += ear
    holder -= cz(1.4, 10, x, y, z_ret_bot - 1)
holder -= cz(SOUND_D / 2, 10, 0, 0, z_ret_bot - 1)
holder += cz(SEAT_D / 2 + COLLAR_W, LIP_T + COLLAR_L, 0, 0, z_ret_bot - LIP_T - COLLAR_L) - \
    cz(SEAT_D / 2, LIP_T + COLLAR_L + 1, 0, 0, z_ret_bot - LIP_T - COLLAR_L - 0.5)
holder += cz(SEAT_D / 2 + 0.01, LIP_T, 0, 0, z_ret_bot - LIP_T) - cz(LIP_ID / 2, LIP_T + 1, 0, 0, z_ret_bot - LIP_T - 0.5)
holder -= box(10, 14, 40, 0, SEAT_D / 2 + 2, z_spk_bot - 5)        # LED ring wires: one vertical slot at the back (seal with hot glue)
holder &= cz(R_IN - 1, HP, 0, 0, 0)

# ======================= shim, button =======================
shim = cz(SEAT_D / 2 - 0.2, SHIM_T, 0, 0, z_ret_top) - cz(SOUND_D / 2, 3, 0, 0, z_ret_top - 1)
shim -= box(10, 12, 3, 0, SEAT_D / 2, z_ret_top - 1)
# button bridge: printed flat; switch sits on it, legs through 4 holes, 2 x M2.5 into the posts
bridge = box(2 * BR_X + 7, 9, BR_T, bx, by, z_sw_floor - BR_T)
bridge = fillet(bridge.edges().filter_by(Axis.Z), 2.5)
for s in (-1, 1):
    bridge -= cz(1.4, 5, bx + s * BR_X, by, z_sw_floor - BR_T - 1)
bridge -= box(SW + 0.4, SW + 0.4, 0.6, bx, by, z_sw_floor - 0.6)              # shallow seat for the switch body
for lx in (-3.25, 3.25):
    for ly in (-2.25, 2.25):
        bridge -= cz(0.7, 5, bx + lx, by + ly, z_sw_floor - BR_T - 1)       # 6x6 tact switch legs (6.5 x 4.5)
button = cz(BTN_D / 2, TOP_T, bx, by, Z_TOP_IN)                     # flush with the top
button += cz(7.7, FL_T, bx, by, Z_TOP_IN - FL_T)                     # flange (15.4)

# ======================= references (not printed) =======================
ring = cz(RING_OD / 2, RING_H, 0, 0, z_ring_bot) - cz(RING_ID / 2, RING_H + 1, 0, 0, z_ring_bot - 0.5)
speaker = cz(SPK_D / 2, SPK_H, 0, 0, z_spk_bot)
esp = box(PCB_TOTAL, PCB_T + 3.2, PCB_W, 0, ESP_Y + (PCB_T + 3.2) / 2, ESP_Z0)          # board + parts
esp_plugs = box(55.0, PLUG, PCB_W, 3.5, ESP_Y - PLUG / 2, ESP_Z0)       # pin rows (not under the module end) + dupont + bend
amp = box(AMP[0], AMP[1], 12, AMP_C[0], AMP_C[1], AMP_Z)                                  # board + terminal block
amp_plugs = box(AMP[0], 4, AMP_Z - BASE_T, AMP_C[0], AMP_C[1] - AMP[1] / 2 + 2, BASE_T)  # pin edge, plugs down
perf = box(*PERF, 1.6, *PERF_C, PERF_Z)
perf_plugs = box(PERF[0] - 6, PERF[1] - 6, PLUG, *PERF_C, PERF_Z + 1.6)
mics = Part()
mic_plugs = Part()
for mx, my in MICS:
    mics += cz(7.0, 1.0, mx, my, Z_TOP_IN)
    mic_plugs += cz(7.0, PLUG, mx, my, Z_TOP_IN - PLUG)
switch = box(SW, SW, 4.3, bx, by, z_sw_floor)

show(shell, "shell")
show(base, "base")
show(holder, "holder")
show(shim, "shim")
show(button, "button")
show(bridge, "button_bridge")
for n, s in (("ring", ring), ("speaker", speaker), ("esp", esp), ("esp_plugs", esp_plugs), ("amp", amp),
             ("amp_plugs", amp_plugs), ("perf", perf), ("perf_plugs", perf_plugs), ("mics", mics),
             ("mic_plugs", mic_plugs), ("switch", switch)):
    show(s, "ref_" + n)
