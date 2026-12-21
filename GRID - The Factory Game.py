import sys
import os
import json
import time
import math
import tempfile
import subprocess
import urllib.request
import zipfile
import webbrowser
import pygame

# ---------- version / updater ----------
GAME_VERSION = "1.0.0"
UPDATE_API_URL = "https://matrix-forge.onrender.com/api/grid_version"
UPDATE_ZIP_URL = "https://matrix-forge.onrender.com/static/downloads/grid_demo.zip"
UPDATE_SITE_URL = "https://matrix-forge.onrender.com"

DIRECTIONS = ["NORTH", "EAST", "SOUTH", "WEST"]
OPPOSITE = {"NORTH": "SOUTH", "SOUTH": "NORTH", "EAST": "WEST", "WEST": "EAST"}
VEC = {"NORTH": (0, -1), "SOUTH": (0, 1), "EAST": (1, 0), "WEST": (-1, 0)}

# ---------- window / map ----------
WIN_W = 960
WIN_H = 650
BAR_H = 50
MAP_SIZE = 1024

# ---------- saving ----------
BASE_DIR = os.path.dirname(os.path.abspath(__file__)) if "__file__" in globals() else os.getcwd()
DEFAULT_SAVE = os.path.join(BASE_DIR, "grid_save.json")
DEFAULT_AUTOSAVE = os.path.join(BASE_DIR, "grid_autosave.json")
AUTOSAVE_DEFAULT_MIN = 15
AUTOSAVE_STEPS = [0, 1, 2, 5, 10, 15, 30, 60]       # minutes, 0 = off
SAVE_VERSION = 1

# ---------- rates (60 ticks = 1 second) ----------
FPS = 60
SELL_PRICE = 4                  # coal, per item
DRILL_CAPACITY = 4
DRILL_PERIOD = 2 * FPS          # 2 s of full power per coal
PIPE_CAPACITY = 40              # item pipes hold 40 coal, liquid pipes hold 40 L
PIPE_PERIOD = 1 * FPS           # pipes pass on 1 unit per second
PORT_PERIOD = FPS // 2          # each output (all its pipes together) pushes up to 2 units per second
PROCESS_TICKS = FPS             # pumps and boilers: 1 litre per second at full power
SLOT_CAP = 12                   # internal buffer of processing machines (litres)
SELL_THRESHOLD = 8              # item truck holds 8 and then sells
LSELL_CAP = 8                   # liquid truck holds 8 L and then sells
SELL_DELAY = 5 * FPS            # a truck is busy "SELLING" for 5 seconds after a sale
STORAGE_CAP = 3000
TANK_CAP = 3000
FLOW_SMOOTH = 0.004             # how smoothly the flow-rate readout updates

# ---------- separator / refinery step times ----------
DIESEL_TICKS = FPS // 2
GAS_TICKS = DIESEL_TICKS + 3 * FPS      # gasoline takes 3 extra seconds compared to diesel
RESIDUE_TICKS = FPS
VENT_TICKS = FPS // 2
SEP_STEPS = [("gas", "gasoline", GAS_TICKS), ("diesel", "low_diesel", DIESEL_TICKS),
             ("gas", "gasoline", GAS_TICKS), ("vent", None, VENT_TICKS),
             ("residue", "residue", RESIDUE_TICKS)]
REF_STEPS = [("diesel", None, DIESEL_TICKS)] * 3 + [("vent", None, VENT_TICKS),
                                                     ("residue", "residue", RESIDUE_TICKS)]

# ---------- hot crude oil ----------
HOT_TEMP = 1200.0
CRUDE_TEMP = 20.0
COOL_SECONDS_PER_L = 60.0
COOL_TICKS_PER_L = COOL_SECONDS_PER_L * FPS
COOL_RANGE = HOT_TEMP - CRUDE_TEMP

# ---------- fluids ----------
FLUID_NAMES = {"crude": "Crude Oil", "burning": "Hot Crude Oil", "gasoline": "Gasoline",
               "low_diesel": "Low-Grade Diesel", "diesel": "Diesel",
               "high_diesel": "High-Grade Diesel", "residue": "Residue", "coal": "Coal"}
FLUID_PRICE = {"crude": 2, "burning": 2, "gasoline": 10, "low_diesel": 4,
               "diesel": 7, "high_diesel": 10, "residue": -3}
FLUID_TEMP = {"crude": CRUDE_TEMP, "gasoline": 110.0, "low_diesel": 180.0,
              "diesel": 90.0, "high_diesel": 60.0, "residue": 250.0, "coal": 20.0}
FLUID_COLORS = {"crude": (120, 85, 40), "burning": (255, 87, 34), "gasoline": (255, 193, 7),
                "low_diesel": (139, 195, 74), "diesel": (76, 175, 80),
                "high_diesel": (0, 150, 136), "residue": (121, 85, 72)}
DROP_COLORS = {"crude": FLUID_COLORS["crude"], "burning": FLUID_COLORS["burning"],
               "gasoline": FLUID_COLORS["gasoline"], "low_diesel": (0, 0, 0),
               "diesel": (0, 0, 0), "high_diesel": (0, 0, 0), "residue": (0, 0, 0)}

# ---------- pipes: kind -> (medium, shape) ----------
PIPE_INFO = {
    "conveyor": ("item", "pipe"), "turn": ("item", "turn"), "junction": ("item", "junction"),
    "fjunction": ("item", "cross"),
    "lpipe": ("liquid", "pipe"), "lturn": ("liquid", "turn"), "ljunction": ("liquid", "junction"),
    "lfjunction": ("liquid", "cross"),
}

# ---------- machines ----------
SPECS = {
    "generator": {"size": (1, 1)},
    "plant": {"size": (3, 3)},
    "drill": {"size": (1, 2), "power": 40,
              "ports": [("out", "out", "item", "front", [0], "coal")]},
    "pump": {"size": (2, 6), "power": 50,
             "ports": [("out", "out", "liquid", "front", [0], "crude")]},
    "boiler": {"size": (4, 6), "power": 250000,
               "ports": [("in", "in", "liquid", "back", [1, 2], None),
                         ("out", "out", "liquid", "front", [1, 2], "burning")]},
    "separator": {"size": (6, 6), "power": 500000,
                  "ports": [("in", "in", "liquid", "back", [2, 3], None),
                            ("gas", "out", "liquid", "front", [0], "gasoline"),
                            ("diesel", "out", "liquid", "front", [2, 3], "low_diesel"),
                            ("residue", "out", "liquid", "front", [5], "residue")]},
    "refinery": {"size": (6, 6), "power": 750000,
                 "ports": [("in", "in", "liquid", "back", [2, 3], None),
                           ("diesel", "out", "liquid", "front", [0, 1, 2], "diesel"),
                           ("residue", "out", "liquid", "front", [3, 4, 5], "residue")]},
    "seller": {"size": (6, 2), "ports": [("in", "in", "item", "front", [2, 3], None)]},
    "lseller": {"size": (6, 2), "ports": [("in", "in", "liquid", "front", [2, 3], None)]},
    "storage": {"size": (4, 4), "ports": [("in", "in", "item", "back", [1, 2], None),
                                          ("out", "out", "item", "front", [1, 2], "coal")]},
    "tank": {"size": (4, 4), "ports": [("in", "in", "liquid", "back", [1, 2], None),
                                       ("out", "out", "liquid", "front", [1, 2], None)]},
}
POWER_GEN = {"generator": 60, "plant": 1500000}
POWER_USE = {k: s["power"] for k, s in SPECS.items() if "power" in s}
SLOT_NAMES = {"pump": ["out"], "boiler": ["in", "out"], "separator": ["in", "gas", "diesel", "residue"],
              "refinery": ["in", "diesel", "residue"], "lseller": ["in"], "tank": ["in"]}
SLOT_LABELS = {"in": "Input", "out": "Output", "gas": "Gasoline out", "diesel": "Diesel out", "residue": "Residue out"}
ACCEPTS = {"boiler": {"crude"}, "separator": {"burning"}, "refinery": {"low_diesel", "diesel"}}

ROTATABLE = set(PIPE_INFO) | {k for k in SPECS if k not in POWER_GEN}

# ---------- economy ----------
START_MONEY = 1000
REFUND_RATE = 0.6
COSTS = {
    "drill": 60, "pump": 300, "generator": 100, "plant": 600,
    "conveyor": 10, "turn": 10, "junction": 20, "fjunction": 35,
    "lpipe": 15, "lturn": 15, "ljunction": 30, "lfjunction": 50,
    "boiler": 500, "separator": 800, "refinery": 800,
    "seller": 100, "lseller": 250, "storage": 200, "tank": 400,
}
BUILD_TOOLS = set(COSTS)
NAMES = {
    "drill": "Coal Drill", "pump": "Oil Pump", "generator": "Generator", "plant": "Power Plant",
    "conveyor": "Item Pipe", "turn": "Item Pipe Turn", "junction": "Item Pipe Junction",
    "fjunction": "Item Pipe 4-Way Junction",
    "lpipe": "Liquid Pipe", "lturn": "Liquid Pipe Turn", "ljunction": "Liquid Pipe Junction",
    "lfjunction": "Liquid Pipe 4-Way Junction",
    "boiler": "Boiler", "separator": "Crude Oil Separator", "refinery": "Diesel Refinery",
    "seller": "Item Truck", "lseller": "Liquid Truck",
    "storage": "Item Storage", "tank": "Liquid Tank",
}
LABELS = {"pump": "OIL PUMP", "boiler": "BOILER", "separator": "SEPARATOR", "refinery": "REFINERY",
          "seller": "SELL", "lseller": "SELL (L)", "storage": "STORAGE", "tank": "TANK"}

# ---------- recipe book ----------
BOOK_ORDER = ["coal", "crude", "burning", "gasoline", "low_diesel", "diesel", "high_diesel", "residue"]
BOOK_HOW = {
    "coal": "Dug up by a Coal Drill (40 kW), one lump every 2 seconds at full power. Carry it "
            "through Item Pipes to an Item Truck. Trucks take 8 at a time.",
    "crude": "Pumped out of the ground by an Oil Pump (50 kW), 1 litre per second. Send it down "
             "Liquid Pipes into a Boiler.",
    "burning": "Crude oil heated in a Boiler (250 MW). It leaves the boiler at 1200.0°C and slowly cools "
               "while it sits in pipes. The more of it a pipe holds, the slower it cools. Once it reaches "
               "20.0°C it turns back into ordinary crude oil, which a Separator will not accept.",
    "gasoline": "Made by the Crude Oil Separator (500 MW). Every 5 L of hot crude oil gives 2 L of gasoline. "
                "It is the slowest product: each litre takes 3 seconds longer than diesel.",
    "low_diesel": "Made by the Crude Oil Separator. It is made quickly, but you only get 1 L for every 5 L of "
                  "hot crude oil. Put it through a Diesel Refinery to upgrade it.",
    "diesel": "Low-grade diesel run through a Diesel Refinery (750 MW). Refining is quick, but 2 L of every "
              "5 L processed are lost as residue and steam.",
    "high_diesel": "Diesel run through the Diesel Refinery a second time. The best fuel you can make.",
    "residue": "Waste from the Separator and the Refinery. It is worthless and costs money to sell. If a "
               "machine's residue fills up, all of its production stops until you clear it.",
}


def book_price(key):
    if key == "coal":
        return f"${SELL_PRICE} per item", False
    p = FLUID_PRICE[key]
    if p < 0:
        return f"-${abs(p)} per litre (it costs you money)", True
    return f"${p} per litre", False


def book_temp(key):
    if key == "burning":
        return f"{HOT_TEMP:.1f}°C leaving the boiler, cooling to {CRUDE_TEMP:.1f}°C"
    return f"{FLUID_TEMP[key]:.1f}°C"


def pshape(kind):
    return PIPE_INFO[kind][1] if kind in PIPE_INFO else None


def fmt_power(kw):
    if abs(kw) >= 1000:
        return f"{kw / 1000:.1f} MW"
    return f"{kw:.1f} kW"


def fluid_color(f, temp=None):
    base = FLUID_COLORS.get(f, (200, 200, 200))
    if f == "burning" and temp is not None:
        k = max(0.0, min(1.0, (temp - CRUDE_TEMP) / COOL_RANGE))
        c0, c1 = FLUID_COLORS["crude"], (255, 60, 20)
        return tuple(int(c0[i] + (c1[i] - c0[i]) * k) for i in range(3))
    return base


def draw_droplet(surf, cx, cy, r, color):
    for rr, col in ((r + 2, (170, 180, 195)), (r, color)):
        top = (cx, cy - int(rr * 1.7))
        pygame.draw.polygon(surf, col, [top, (cx + int(rr * 0.9), cy + int(rr * 0.1)),
                                        (cx - int(rr * 0.9), cy + int(rr * 0.1))])
        pygame.draw.circle(surf, col, (cx, cy + int(rr * 0.35)), rr)


def wrap_text(font, text, width):
    lines, cur = [], ""
    for w in text.split():
        t = (cur + " " + w).strip()
        if font.size(t)[0] <= width:
            cur = t
        else:
            lines.append(cur)
            cur = w
    if cur:
        lines.append(cur)
    return lines


def fit_text(font, text, width):
    """Shortens text from the front ('...end of the path') until it fits."""
    if font.size(text)[0] <= width:
        return text
    n = len(text)
    while n > 3:
        n -= 1
        t = "..." + text[-n:]
        if font.size(t)[0] <= width:
            return t
    return "..."


def size_tiles(mtype, direction):
    w, h = SPECS.get(mtype, {}).get("size", (1, 1))
    return (w, h) if direction in ("NORTH", "SOUTH") else (h, w)


def footprint(x, y, mtype, direction):
    w, h = size_tiles(mtype, direction)
    return [(x + i, y + j) for j in range(h) for i in range(w)]


def ports_for(x, y, mtype, direction):
    spec = SPECS.get(mtype)
    out = []
    if not spec:
        return out
    w, h = spec["size"]
    k = DIRECTIONS.index(direction)
    for name, io, med, side, offs, _fl in spec.get("ports", []):
        edge = direction if side == "front" else OPPOSITE[direction]
        for o in offs:
            lx, ly = o, (0 if side == "front" else h - 1)
            cw, ch = w, h
            for _ in range(k):
                lx, ly = ch - 1 - ly, lx
                cw, ch = ch, cw
            out.append((f"{name}:{o}", io, med, edge, (x + lx, y + ly)))
    return out


def default_junction_modes(direction):
    modes = {}
    for s in DIRECTIONS:
        if s == direction:
            continue
        modes[s] = "in" if s == OPPOSITE[direction] else "out"
    return modes


def default_cross_modes(direction):
    return {s: ("in" if s == OPPOSITE[direction] else "out") for s in DIRECTIONS}


def default_modes_for(shape, direction):
    return default_cross_modes(direction) if shape == "cross" else default_junction_modes(direction)


def default_turn_in(direction):
    return DIRECTIONS[(DIRECTIONS.index(direction) - 1) % 4]


# ---------- save-file key helpers (JSON can't have tuple keys) ----------
def _k2s(k):
    if isinstance(k[0], tuple):
        return f"{k[0][0]},{k[0][1]}|{k[1]}"
    return f"{k[0]},{k[1]}"


def _s2k(s):
    if "|" in s:
        a, p = s.split("|", 1)
        x, y = a.split(",")
        return ((int(x), int(y)), p)
    x, y = s.split(",")
    return (int(x), int(y))


SAVE_DICTS = ("junction_modes", "turn_in", "rr", "prr", "ores", "pfluid", "ptemp", "stemp",
              "slots", "timers", "cycle", "status", "ptimers", "sell_t")


class GameGrid:
    def __init__(self, width=MAP_SIZE, height=MAP_SIZE):
        self.width = width
        self.height = height
        self.world_map = {}
        self.power_lines = []
        self.links = {}
        self.junction_modes = {}
        self.turn_in = {}
        self.rr = {}
        self.prr = {}
        self.ores = {}
        self.pfluid = {}
        self.ptemp = {}
        self.stemp = {}
        self.slots = {}
        self.timers = {}
        self.cycle = {}
        self.status = {}
        self.ptimers = {}
        self.sell_t = {}
        self.recv = {}
        self.power_used = {}
        self.gen_consumers = {}
        self.flow_in = {}
        self.flow_out = {}
        self._cin = {}
        self._cout = {}
        self.first_pos = None
        self.money = START_MONEY
        self.notice = ""
        self.notice_timer = 0

    def _notify(self, text):
        print(text)
        self.notice = text
        self.notice_timer = 2 * FPS

    # ---------- saving / loading ----------
    def to_dict(self):
        machines = [{"x": a[0], "y": a[1], "type": v["type"], "direction": v["direction"]}
                    for a, v in self.world_map.items() if not v["is_child"]]
        data = {
            "version": SAVE_VERSION,
            "money": self.money,
            "first_pos": list(self.first_pos) if self.first_pos else None,
            "machines": machines,
            "power_lines": [[list(a), list(b)] for a, b in self.power_lines],
            "links": {_k2s(k): [list(t) for t in l] for k, l in self.links.items()},
        }
        for name in SAVE_DICTS:
            data[name] = {_k2s(k): v for k, v in getattr(self, name).items()}
        return data

    def load_dict(self, data):
        """Rebuilds the factory from a saved dictionary. Raises on a bad file."""
        self.world_map = {}
        for m in data["machines"]:
            if m["type"] not in COSTS or m["direction"] not in DIRECTIONS:
                continue
            self._write_machine(int(m["x"]), int(m["y"]), m["type"], m["direction"], m["type"] in POWER_GEN)
        self.money = data.get("money", START_MONEY)
        fp = data.get("first_pos")
        self.first_pos = tuple(fp) if fp else None
        self.power_lines = [(tuple(a), tuple(b)) for a, b in data.get("power_lines", [])]
        self.links = {_s2k(k): [tuple(t) for t in l] for k, l in data.get("links", {}).items()}
        for name in SAVE_DICTS:
            setattr(self, name, {_s2k(k): v for k, v in data.get(name, {}).items()})
        for a, v in self.world_map.items():
            if v["is_child"]:
                continue
            kind = v["type"]
            self.ores.setdefault(a, 0)
            self.timers.setdefault(a, 0)
            self.status.setdefault(a, "Idle")
            if kind in SLOT_NAMES:
                sl = self.slots.setdefault(a, {})
                for n in SLOT_NAMES[kind]:
                    sl.setdefault(n, [None, 0])
            sh = pshape(kind)
            if sh in ("junction", "cross"):
                self.junction_modes.setdefault(a, default_modes_for(sh, v["direction"]))
            elif sh == "turn":
                self.turn_in.setdefault(a, default_turn_in(v["direction"]))
        self.recv, self.power_used, self.gen_consumers = {}, {}, {}
        self.flow_in, self.flow_out, self._cin, self._cout = {}, {}, {}, {}
        self.notice, self.notice_timer = "", 0

    # ---------- building ----------
    def _tiles_free(self, tiles, ignore=()):
        for tx, ty in tiles:
            if not (0 <= tx < self.width and 0 <= ty < self.height):
                self._notify("Out of bounds!")
                return False
            if (tx, ty) in self.world_map and (tx, ty) not in ignore:
                self._notify(f"Tile ({tx}, {ty}) is occupied!")
                return False
        return True

    def _write_machine(self, x, y, mtype, direction, has_power):
        tiles = footprint(x, y, mtype, direction)
        pm = {t: (n, io, m, e) for n, io, m, e, t in ports_for(x, y, mtype, direction)}
        for i, t in enumerate(tiles):
            self.world_map[t] = {
                "type": mtype if i == 0 else mtype + "_child",
                "direction": direction, "is_child": i != 0, "has_power": has_power,
                "parent": (x, y), "port": pm.get(t),
            }

    def place_machine(self, x, y, mtype, direction="NORTH"):
        if mtype in POWER_GEN:
            direction = "NORTH"
        tiles = footprint(x, y, mtype, direction)
        if not self._tiles_free(tiles):
            return False
        cost = COSTS.get(mtype, 0)
        if self.money < cost:
            self._notify(f"Not enough money for {NAMES.get(mtype, mtype)} (${cost})")
            return False
        self.money -= cost
        self._write_machine(x, y, mtype, direction, mtype in POWER_GEN)
        a = (x, y)
        if self.first_pos is None:
            w, h = size_tiles(mtype, direction)
            self.first_pos = (x + w / 2, y + h / 2)
        self.ores[a] = 0
        self.timers[a] = 0
        self.status[a] = "Idle"
        if mtype in SLOT_NAMES:
            self.slots[a] = {n: [None, 0] for n in SLOT_NAMES[mtype]}
        sh = pshape(mtype)
        if sh in ("junction", "cross"):
            self.junction_modes[a] = default_modes_for(sh, direction)
        elif sh == "turn":
            self.turn_in[a] = default_turn_in(direction)
        return True

    def _strip_targets(self, tiles):
        new = {}
        for k, l in self.links.items():
            l = [t for t in l if t not in tiles]
            if l:
                new[k] = l
        self.links = new

    def rotate_machine(self, x, y):
        tile = self.world_map.get((x, y))
        if not tile:
            return None
        px, py = tile["parent"]
        root = self.world_map[(px, py)]
        mtype = root["type"]
        if mtype not in ROTATABLE:
            return None
        new_dir = DIRECTIONS[(DIRECTIONS.index(root["direction"]) + 1) % 4]
        old_tiles = [k for k, v in self.world_map.items() if v["parent"] == (px, py)]
        if not self._tiles_free(footprint(px, py, mtype, new_dir), ignore=old_tiles):
            self._notify("Not enough room to rotate here.")
            return None
        for k in old_tiles:
            self.world_map.pop(k)
        self._write_machine(px, py, mtype, new_dir, root["has_power"])
        sh = pshape(mtype)
        if sh in ("pipe", "turn"):
            self.links.pop(((px, py), ""), None)
            if sh == "turn":
                old_in = self.turn_in.get((px, py), default_turn_in(root["direction"]))
                self.turn_in[(px, py)] = DIRECTIONS[(DIRECTIONS.index(old_in) + 1) % 4]
        elif sh in ("junction", "cross"):
            self.junction_modes[(px, py)] = default_modes_for(sh, new_dir)
        else:
            self._strip_targets(set(old_tiles))
        return new_dir

    def remove_machine(self, x, y):
        if (x, y) not in self.world_map:
            return False
        a = self.world_map[(x, y)]["parent"]
        mtype = self.world_map[a]["type"]
        self.power_lines = [l for l in self.power_lines if l[0] != a and l[1] != a]
        removed = {k for k, v in self.world_map.items() if v["parent"] == a}
        for k in removed:
            self.world_map.pop(k)
        self.links = {k: l for k, l in self.links.items() if k[0] != a}
        self._strip_targets(removed)
        self.ptimers = {k: v for k, v in self.ptimers.items() if k[0] != a}
        self.prr = {k: v for k, v in self.prr.items() if k[0] != a}
        self.stemp = {k: v for k, v in self.stemp.items() if k[0] != a}
        for d in (self.ores, self.pfluid, self.ptemp, self.slots, self.timers, self.cycle, self.status,
                  self.junction_modes, self.turn_in, self.rr, self.flow_in, self.flow_out, self.sell_t):
            d.pop(a, None)
        refund = int(COSTS.get(mtype, 0) * REFUND_RATE)
        if refund > 0:
            self.money += refund
            self._notify(f"Dismantled {NAMES.get(mtype, mtype)}: +${refund}")
        return True

    # ---------- electricity ----------
    def add_power_line(self, start, end):
        s, e = self.world_map.get(start), self.world_map.get(end)
        if not s or not e or start == end:
            return False
        if s["type"] not in POWER_GEN:
            self._notify("Wires must start at a power OUT sign (generator or power plant).")
            return False
        if e["type"] not in POWER_USE:
            self._notify("Wires must end at a machine with an IN sign.")
            return False
        if (start, end) in self.power_lines:
            self.power_lines.remove((start, end))
            self._notify("Wire removed.")
            return True
        self.power_lines.append((start, end))
        return True

    def update_power(self):
        for v in self.world_map.values():
            v["has_power"] = v["type"] in POWER_GEN
        self.recv = {}
        self.power_used = {}
        self.gen_consumers = {}
        targets = {}
        for a, b in self.power_lines:
            if a in self.world_map and b in self.world_map:
                targets.setdefault(a, []).append(b)
        for gen, lst in targets.items():
            out = POWER_GEN[self.world_map[gen]["type"]]
            remaining = out
            order = sorted(lst, key=lambda b: POWER_USE[self.world_map[b]["type"]])
            for i, b in enumerate(order):
                need = POWER_USE[self.world_map[b]["type"]]
                share = min(need, remaining / (len(order) - i))
                remaining -= share
                self.recv[b] = self.recv.get(b, 0) + share
            self.power_used[gen] = out - remaining
            self.gen_consumers[gen] = len(lst)
        for b, kw in self.recv.items():
            if kw > 0:
                self.world_map[b]["has_power"] = True

    def sat(self, a, kind):
        need = POWER_USE.get(kind)
        return min(1.0, self.recv.get(a, 0) / need) if need else 0.0

    # ---------- plumbing ----------
    def _dir_toward(self, src, dst):
        dx, dy = dst[0] - src[0], dst[1] - src[1]
        if abs(dx) >= abs(dy):
            return "EAST" if dx > 0 else "WEST"
        return "SOUTH" if dy > 0 else "NORTH"

    def port_first(self, anchor, name):
        d = self.world_map[anchor]
        for n, io, m, e, t in ports_for(anchor[0], anchor[1], d["type"], d["direction"]):
            if n == name:
                return t
        return anchor

    def _straight_ahead(self, src, dst, d):
        dx, dy = dst[0] - src[0], dst[1] - src[1]
        v = VEC[d]
        if d in ("NORTH", "SOUTH"):
            return dx == 0 and dy * v[1] > 0
        return dy == 0 and dx * v[0] > 0

    def _entry_ok(self, target_root, src_pos):
        t = self.world_map[target_root]
        sh = pshape(t["type"])
        entry = self._dir_toward(target_root, src_pos)
        if sh == "junction":
            return entry != t["direction"]
        if sh == "turn":
            return entry in (self.turn_in.get(target_root), t["direction"])
        return True

    def _faces(self, pipe_tile, other):
        t = self.world_map.get(pipe_tile)
        if not t or pshape(t["type"]) not in ("pipe", "turn"):
            return False
        v = VEC[t["direction"]]
        return (pipe_tile[0] + v[0], pipe_tile[1] + v[1]) == other

    def set_pipe_link(self, src_tile, dst_tile):
        s, d = self.world_map.get(src_tile), self.world_map.get(dst_tile)
        if not s:
            return False
        src = s["parent"]
        root = self.world_map[src]
        kind = root["type"]
        if kind in PIPE_INFO:
            key, src_med, src_pos = (src, ""), PIPE_INFO[kind][0], src
        else:
            outs = [p for p in ports_for(src[0], src[1], kind, root["direction"]) if p[1] == "out"]
            if not outs:
                self._notify("This machine has no output to link from.")
                return False
            if len(outs) == 1:
                port = outs[0]
            else:
                p = s.get("port")
                if not p or p[1] != "out":
                    self._notify("Start the drag on one of the machine's output tiles.")
                    return False
                port = next(o for o in outs if o[0] == p[0])
            key, src_med, src_pos = (src, port[0]), port[2], port[4]
        if not d:
            self._notify("Drag onto a pipe or a machine input.")
            return False
        if d["parent"] == src:
            return False
        if d["type"] in PIPE_INFO:
            dst, dmed = d["parent"], PIPE_INFO[d["type"]][0]
        elif d.get("port") and d["port"][1] == "in":
            dst, dmed = dst_tile, d["port"][2]
        else:
            self._notify("Links must end at a pipe or a machine input.")
            return False
        if dmed != src_med:
            self._notify("Item lines and liquid lines can't be connected.")
            return False

        existing = self.links.get(key, [])
        if dst in existing:
            existing.remove(dst)
            if not existing:
                del self.links[key]
            self._notify("Plumbing link removed.")
            return True

        sh = pshape(kind)
        facing = root["direction"]
        if sh == "pipe" and not self._straight_ahead(src, dst, facing):
            self._notify("Pipes only go straight. Use a Turn Pipe to change direction.")
            return False
        if sh == "turn":
            if not (self._straight_ahead(src, dst, facing) or
                    self._straight_ahead(src, dst, self.turn_in.get(src))):
                self._notify("A turn pipe can only send out of one of its two open sides.")
                return False
        if d["type"] in PIPE_INFO and pshape(d["type"]) in ("junction", "turn") \
                and not self._entry_ok(dst, src_pos):
            self._notify("That side is closed, so nothing can enter there.")
            return False
        if sh in ("junction", "cross"):
            self.links.setdefault(key, []).append(dst)
        else:
            self.links[key] = [dst]
        return True

    def plumb_click(self, tile, world_px, tile_size):
        t = self.world_map.get(tile)
        if not t:
            return False
        root = t["parent"]
        sh = pshape(self.world_map[root]["type"])
        if sh == "turn":
            self.turn_in[root] = OPPOSITE[self.turn_in[root]]
            return True
        if sh not in ("junction", "cross"):
            return False
        cx = root[0] * tile_size + tile_size / 2
        cy = root[1] * tile_size + tile_size / 2
        dx, dy = world_px[0] - cx, world_px[1] - cy
        if abs(dx) > abs(dy):
            side = "EAST" if dx > 0 else "WEST"
        else:
            side = "SOUTH" if dy > 0 else "NORTH"
        modes = self.junction_modes[root]
        if side not in modes:
            self._notify("That side of the junction is closed.")
            return False
        modes[side] = "out" if modes[side] == "in" else "in"
        return True

    # ---------- slots ----------
    def _room(self, a, slot, fluid, cap=SLOT_CAP):
        f, n = self.slots[a][slot]
        return n < cap and (n == 0 or f == fluid)

    def _slot_add(self, a, slot, fluid, n=1, temp=None):
        s = self.slots[a][slot]
        if fluid == "burning" and self.world_map[a]["type"] in ("boiler", "tank"):
            t = HOT_TEMP if temp is None else temp
            k = (a, slot)
            if s[1] > 0 and s[0] == "burning" and k in self.stemp:
                self.stemp[k] = (s[1] * self.stemp[k] + t * n) / (s[1] + n)
            else:
                self.stemp[k] = t
        s[0] = fluid
        s[1] += n

    def _slot_take(self, a, slot, n=1):
        s = self.slots[a][slot]
        s[1] -= n
        if s[1] <= 0:
            s[1] = 0
            s[0] = None

    # ---------- delivery ----------
    def _node_receive(self, coord, fluid, temp=None):
        amt = self.ores.get(coord, 0)
        if fluid == "burning":
            t = HOT_TEMP if temp is None else temp
            if amt > 0 and coord in self.ptemp:
                self.ptemp[coord] = (amt * self.ptemp[coord] + t) / (amt + 1)
            else:
                self.ptemp[coord] = t
        if amt == 0:
            self.timers[coord] = PIPE_PERIOD
        self.ores[coord] = amt + 1
        if fluid != "coal":
            self.pfluid[coord] = fluid

    def _machine_accept(self, a, kind, fluid, temp=None):
        if kind == "seller":
            if self.sell_t.get(a, 0) > 0:
                return False
            if fluid != "coal" or self.ores.get(a, 0) >= SELL_THRESHOLD:
                return False
            self.ores[a] += 1
            if self.ores[a] >= SELL_THRESHOLD:
                self.ores[a] = 0
                self.money += SELL_THRESHOLD * SELL_PRICE
                self.sell_t[a] = SELL_DELAY
                self._notify(f"Sold {SELL_THRESHOLD} coal for ${SELL_THRESHOLD * SELL_PRICE}")
            return True
        if kind == "storage":
            if fluid != "coal" or self.ores.get(a, 0) >= STORAGE_CAP:
                return False
            self.ores[a] += 1
            return True
        if fluid == "coal":
            return False
        if kind == "lseller":
            if self.sell_t.get(a, 0) > 0:
                return False
            if not self._room(a, "in", fluid, LSELL_CAP):
                return False
            self._slot_add(a, "in", fluid)
            if self.slots[a]["in"][1] >= LSELL_CAP:
                total = FLUID_PRICE[fluid] * LSELL_CAP
                self.money += total
                self.slots[a]["in"] = [None, 0]
                self.sell_t[a] = SELL_DELAY
                sign = "+" if total >= 0 else "-"
                self._notify(f"Truck took {LSELL_CAP} L of {FLUID_NAMES[fluid]}: {sign}${abs(total)}")
            return True
        if kind == "tank":
            if not self._room(a, "in", fluid, TANK_CAP):
                return False
            self._slot_add(a, "in", fluid, 1, temp)
            return True
        if kind in ACCEPTS and fluid in ACCEPTS[kind] and self._room(a, "in", fluid):
            self._slot_add(a, "in", fluid, 1, temp)
            return True
        return False

    def _deliver_inner(self, target, src_pos, fluid, temp):
        t = self.world_map.get(target)
        if not t or not fluid:
            return False
        root = t["parent"]
        kind = self.world_map[root]["type"]
        if kind in PIPE_INFO:
            med = PIPE_INFO[kind][0]
            if (med == "item") != (fluid == "coal"):
                return False
            amt = self.ores.get(root, 0)
            if amt >= PIPE_CAPACITY:
                return False
            if med == "liquid" and amt > 0 and self.pfluid.get(root) != fluid:
                return False
            if not self._entry_ok(root, src_pos):
                return False
            self._node_receive(root, fluid, temp)
            return True
        port = t.get("port")
        if port and port[1] == "in":
            return self._machine_accept(root, kind, fluid, temp)
        return False

    def _try_deliver(self, target, src_pos, fluid, temp=None):
        ok = self._deliver_inner(target, src_pos, fluid, temp)
        if ok:
            r = self.world_map[target]["parent"]
            self._cin[r] = self._cin.get(r, 0) + 1
        return ok

    def _auto_target(self, coord, side, medium):
        v = VEC[side]
        target = (coord[0] + v[0], coord[1] + v[1])
        t = self.world_map.get(target)
        if t and t["type"] in PIPE_INFO and PIPE_INFO[t["type"]][0] == medium:
            return target
        return None

    def _out_slot(self, kind, slot):
        return "in" if kind == "tank" else slot

    def _out_available(self, a, kind, slot):
        if kind in ("drill", "storage"):
            return "coal", self.ores.get(a, 0)
        f, n = self.slots[a][self._out_slot(kind, slot)]
        return f, n

    def _out_take(self, a, kind, slot):
        if kind in ("drill", "storage"):
            self.ores[a] -= 1
        else:
            self._slot_take(a, self._out_slot(kind, slot))

    def _push_outputs(self, a, kind):
        d = self.world_map[a]["direction"]
        groups = {}
        for pname, io, med, edge, tile in ports_for(a[0], a[1], kind, d):
            if io == "out":
                groups.setdefault(pname.split(":")[0], []).append((pname, tile))
        for slot, plist in groups.items():
            tkey = (a, slot)
            linked = [(pn, t) for pn, t in plist if self.links.get((a, pn))]
            if not linked:
                continue
            if self.ptimers.get(tkey, 0) > 0:
                self.ptimers[tkey] -= 1
                continue
            fluid, amt = self._out_available(a, kind, slot)
            if not fluid or amt <= 0:
                continue
            temp = self.stemp.get((a, self._out_slot(kind, slot))) if fluid == "burning" else None
            start = self.prr.get(tkey, 0) % len(linked)
            done = False
            for k in range(len(linked)):
                idx = (start + k) % len(linked)
                pn, src = linked[idx]
                for tgt in self.links[(a, pn)]:
                    if self._try_deliver(tgt, src, fluid, temp):
                        self._out_take(a, kind, slot)
                        self._cout[a] = self._cout.get(a, 0) + 1
                        self.ptimers[tkey] = PORT_PERIOD
                        self.prr[tkey] = (idx + 1) % len(linked)
                        done = True
                        break
                if done:
                    break

    # ---------- machines ----------
    def _advance(self, a, sat, need=PROCESS_TICKS):
        if sat <= 0:
            self.status[a] = "No power"
            return False
        self.status[a] = "Running"
        self.timers[a] = self.timers.get(a, 0) + sat
        if self.timers[a] >= need:
            self.timers[a] -= need
            return True
        return False

    def _run_steps(self, a, steps, sat, outf=None):
        step = self.cycle.get(a, 0) % len(steps)
        slot, fl, need = steps[step]
        if slot == "diesel" and outf:
            fl = outf
        if not self._room(a, "residue", "residue"):
            self.status[a] = "STOPPED: residue full"
        elif slot != "vent" and not self._room(a, slot, fl):
            self.status[a] = "Output full"
        elif self._advance(a, sat, need):
            self._slot_take(a, "in")
            if slot != "vent":
                self._slot_add(a, slot, fl)
            self.cycle[a] = step + 1

    def _machine_tick(self, a, kind):
        sat = self.sat(a, kind)
        if kind == "drill":
            if self.ores.get(a, 0) >= DRILL_CAPACITY:
                self.timers[a] = 0
                self.status[a] = "Full - needs a plumbing link"
            elif sat <= 0:
                self.status[a] = "No power"
            else:
                self.status[a] = "Running"
                self.timers[a] = self.timers.get(a, 0) + sat
                if self.timers[a] >= DRILL_PERIOD:
                    self.timers[a] -= DRILL_PERIOD
                    self.ores[a] = self.ores.get(a, 0) + 1
        elif kind == "pump":
            if not self._room(a, "out", "crude"):
                self.status[a] = "Output full"
            elif self._advance(a, sat):
                self._slot_add(a, "out", "crude")
        elif kind == "boiler":
            if self.slots[a]["in"][1] == 0:
                self.status[a] = "Waiting for crude oil"
            elif not self._room(a, "out", "burning"):
                self.status[a] = "Output full"
            elif self._advance(a, sat):
                self._slot_take(a, "in")
                self._slot_add(a, "out", "burning", 1, HOT_TEMP)
        elif kind == "separator":
            if self.slots[a]["in"][1] == 0:
                self.status[a] = "Waiting for hot crude oil"
            else:
                self._run_steps(a, SEP_STEPS, sat)
        elif kind == "refinery":
            fin, ain = self.slots[a]["in"]
            if ain == 0:
                self.status[a] = "Waiting for diesel"
            else:
                self._run_steps(a, REF_STEPS, sat, "diesel" if fin == "low_diesel" else "high_diesel")
        elif kind in ("seller", "lseller"):
            if self.sell_t.get(a, 0) > 0:
                self.sell_t[a] -= 1
        if SPECS[kind].get("ports"):
            self._push_outputs(a, kind)

    # ---------- cooling and flow rates ----------
    def _cool(self):
        for c in list(self.ptemp):
            amt = self.ores.get(c, 0)
            if amt <= 0 or self.pfluid.get(c) != "burning":
                self.ptemp.pop(c, None)
                continue
            self.ptemp[c] -= COOL_RANGE / (COOL_TICKS_PER_L * amt)
            if self.ptemp[c] <= CRUDE_TEMP:
                self.pfluid[c] = "crude"
                self.ptemp.pop(c, None)
        for k in list(self.stemp):
            a, slot = k
            s = self.slots.get(a, {}).get(slot)
            if not s or s[1] <= 0 or s[0] != "burning":
                self.stemp.pop(k, None)
                continue
            self.stemp[k] -= COOL_RANGE / (COOL_TICKS_PER_L * s[1])
            if self.stemp[k] <= CRUDE_TEMP:
                s[0] = "crude"
                self.stemp.pop(k, None)

    def _update_flows(self):
        keys = set(self.flow_in) | set(self.flow_out) | set(self._cin) | set(self._cout)
        for k in keys:
            for rate, cnt in ((self.flow_in, self._cin), (self.flow_out, self._cout)):
                c = cnt.get(k, 0)
                r = rate.get(k, 0.0)
                r += (c * FPS - r) * FLOW_SMOOTH
                if r < 0.005 and c == 0:
                    rate.pop(k, None)
                else:
                    rate[k] = r
        self._cin = {}
        self._cout = {}

    def tick(self):
        if self.notice_timer > 0:
            self.notice_timer -= 1
        self.update_power()
        self._cool()
        items = list(self.world_map.items())

        for a, data in items:
            kind = data["type"]
            if kind in SPECS:
                self._machine_tick(a, kind)

        for coord, tile in items:
            kind = tile["type"]
            if kind not in PIPE_INFO or self.ores.get(coord, 0) <= 0:
                continue
            if self.timers.get(coord, 0) > 0:
                self.timers[coord] -= 1
                continue
            med, sh = PIPE_INFO[kind]
            fluid = "coal" if med == "item" else self.pfluid.get(coord)
            temp = self.ptemp.get(coord) if fluid == "burning" else None
            key = (coord, "")
            moved = False
            if sh in ("pipe", "turn"):
                link = self.links.get(key)
                if link:
                    moved = self._try_deliver(link[0], coord, fluid, temp)
                else:
                    tgt = self._auto_target(coord, tile["direction"], med)
                    if tgt:
                        moved = self._try_deliver(tgt, coord, fluid, temp)
            else:
                cands = []
                for s in DIRECTIONS:
                    if self.junction_modes[coord].get(s) == "out":
                        tgt = self._auto_target(coord, s, med)
                        if tgt and not self._faces(tgt, coord):
                            cands.append(tgt)
                cands += self.links.get(key, [])
                if cands:
                    start = self.rr.get(coord, 0) % len(cands)
                    for k in range(len(cands)):
                        idx = (start + k) % len(cands)
                        if self._try_deliver(cands[idx], coord, fluid, temp):
                            moved = True
                            self.rr[coord] = (idx + 1) % len(cands)
                            break
            if moved:
                self.ores[coord] -= 1
                self.timers[coord] = PIPE_PERIOD
                self._cout[coord] = self._cout.get(coord, 0) + 1
                if med == "liquid" and self.ores[coord] <= 0:
                    self.pfluid.pop(coord, None)
                    self.ptemp.pop(coord, None)

        self._update_flows()


class GameRenderer:
    def __init__(self, grid, tile_size=40):
        pygame.init()
        self.grid = grid
        self.tile_size = tile_size
        self.width = WIN_W
        self.height = WIN_H
        self.view_h = WIN_H - BAR_H
        self.view_rect = pygame.Rect(0, BAR_H, self.width, self.view_h)
        self.screen = pygame.display.set_mode((self.width, self.height))
        pygame.display.set_caption("GRID - The Factory Game")

        self.font = pygame.font.SysFont("Arial", 16)
        self.font_small = pygame.font.SysFont("Arial", 13, bold=True)
        self.font_large = pygame.font.SysFont("Arial", 22, bold=True)
        self.font_money = pygame.font.SysFont("Arial", 20, bold=True)

        self.cam = [grid.width * tile_size // 2 - self.width // 2,
                    grid.height * tile_size // 2 - self.view_h // 2]
        self.panning = False
        self.selected_item = "hand"
        self.current_direction = "NORTH"
        self.menu_open = False
        self.book_open = False
        self.save_open = False
        self.book_search = ""
        self.book_sel = "coal"
        self.expanded = set()
        self.wire_start_node = None
        self.drag_start = None
        self.info_target = None

        # saving
        self.save_path = None
        self.autosave_min = AUTOSAVE_DEFAULT_MIN
        self.next_auto = time.monotonic() + self.autosave_min * 60
        self.last_saved = None

        self.COLOR_BG = (10, 24, 47)
        self.COLOR_GRID_MAIN = (56, 114, 185)
        self.COLOR_GRID_SUB = (24, 52, 92)
        self.COLOR_WHITE = (240, 245, 255)
        self.COLOR_DRILL_ACCENT = (0, 230, 118)
        self.COLOR_BELT_ACCENT = (0, 176, 255)
        self.COLOR_LIQ = (255, 171, 64)
        self.COLOR_PLUMB = (30, 144, 255)
        self.COLOR_SELL_ACCENT = (255, 152, 0)
        self.COLOR_WIRE_ACCENT = (255, 235, 59)     # yellow: inputs
        self.COLOR_OUT = (186, 104, 255)            # purple: outputs
        self.COLOR_DELETE_ACCENT = (255, 75, 75)
        self.COLOR_COAL = (0, 0, 0)
        self.COLOR_COAL_RING = (150, 160, 175)
        self.COLOR_MENU_BG = (15, 32, 67)
        self.COLOR_BUTTON_HOVER = (40, 80, 140)
        self.COLOR_MONEY_BG = (255, 255, 255)
        self.COLOR_MONEY_TEXT = (0, 170, 60)
        self.MED_COLOR = {"item": self.COLOR_BELT_ACCENT, "liquid": self.COLOR_LIQ}

        self.btn_hand = pygame.Rect(10, 8, 40, 34)
        self.btn_menu = pygame.Rect(58, 8, 150, 34)
        self.btn_home = pygame.Rect(216, 8, 40, 34)
        self.btn_book = pygame.Rect(264, 8, 40, 34)
        self.btn_save = pygame.Rect(312, 8, 40, 34)
        self.money_bar = pygame.Rect(self.width - 200, 8, 190, 34)

        self.menu_panel = pygame.Rect(50, 60, 340, 200)
        self.btn_close = pygame.Rect(365, 65, 20, 20)
        self.btn_delete_tool = pygame.Rect(332, 63, 28, 28)

        def lab(key, tag):
            return (key, f"[{tag}] {NAMES[key]}  ${COSTS[key]}")

        self.categories = [
            ("Drills", [lab("drill", " ") + (self.COLOR_DRILL_ACCENT,), lab("pump", "P") + (self.COLOR_LIQ,)]),
            ("Electricity", [lab("generator", "G") + (self.COLOR_WIRE_ACCENT,),
                             lab("plant", "G") + (self.COLOR_WIRE_ACCENT,),
                             ("wire", "[~] Electrical Tool", self.COLOR_WIRE_ACCENT)]),
            ("Pipes", [lab("conveyor", "=") + (self.COLOR_BELT_ACCENT,),
                       lab("turn", "L") + (self.COLOR_BELT_ACCENT,),
                       lab("junction", "Y") + (self.COLOR_BELT_ACCENT,),
                       lab("fjunction", "+") + (self.COLOR_BELT_ACCENT,),
                       lab("lpipe", "=") + (self.COLOR_LIQ,),
                       lab("lturn", "L") + (self.COLOR_LIQ,),
                       lab("ljunction", "Y") + (self.COLOR_LIQ,),
                       lab("lfjunction", "+") + (self.COLOR_LIQ,),
                       ("plumb", "[>] Plumbing Tool", self.COLOR_PLUMB)]),
            ("Factories", [lab("boiler", "B") + (self.COLOR_LIQ,),
                           lab("separator", "S") + (self.COLOR_LIQ,),
                           lab("refinery", "R") + (self.COLOR_LIQ,)]),
            ("Utility", [lab("seller", "$") + (self.COLOR_SELL_ACCENT,),
                         lab("lseller", "$") + (self.COLOR_LIQ,),
                         lab("storage", "#") + (self.COLOR_BELT_ACCENT,),
                         lab("tank", "#") + (self.COLOR_LIQ,)]),
        ]

    # ---------- saving / loading ----------
    def _ask_path(self, save):
        """Opens the system file explorer. Returns a path, None if cancelled,
        or False if no file window is available on this computer."""
        try:
            import tkinter as tk
            from tkinter import filedialog
            root = tk.Tk()
            root.withdraw()
            try:
                root.attributes("-topmost", True)
            except Exception:
                pass
            types = [("GRID save", "*.json"), ("All files", "*.*")]
            if save:
                p = filedialog.asksaveasfilename(title="Save game", defaultextension=".json",
                                                 initialfile="grid_save.json", filetypes=types,
                                                 initialdir=BASE_DIR)
            else:
                p = filedialog.askopenfilename(title="Load game", filetypes=types, initialdir=BASE_DIR)
            root.destroy()
        except Exception:
            return False
        finally:
            self.panning = False
            self.drag_start = None
        return p or None

    def _write_save(self, path):
        data = self.grid.to_dict()
        data["camera"] = list(self.cam)
        data["settings"] = {"autosave_minutes": self.autosave_min}
        try:
            tmp = path + ".tmp"
            with open(tmp, "w") as f:
                json.dump(data, f)
            os.replace(tmp, path)
        except OSError as e:
            self.grid._notify(f"Save failed: {e.strerror or e}")
            return False
        self.last_saved = time.strftime("%H:%M:%S")
        self.next_auto = time.monotonic() + self.autosave_min * 60
        return True

    def do_save(self, save_as=False):
        path = self.save_path
        fallback = False
        if save_as or not path:
            p = self._ask_path(True)
            if p is None:
                return
            if p is False:
                p, fallback = DEFAULT_SAVE, True
            path = p
        if self._write_save(path):
            self.save_path = path
            name = os.path.basename(path)
            self.grid._notify(f"Saved to {name}" + (" (no file window available)" if fallback else ""))

    def do_autosave(self):
        self.next_auto = time.monotonic() + max(1, self.autosave_min) * 60
        path = self.save_path or DEFAULT_AUTOSAVE
        if self._write_save(path):
            self.grid._notify(f"Auto saved to {os.path.basename(path)}")

    def update_autosave(self):
        if self.autosave_min > 0 and time.monotonic() >= self.next_auto:
            self.do_autosave()

    def do_load(self):
        path = self._ask_path(False)
        if path is None:
            return
        if path is False:
            path = self.save_path or DEFAULT_SAVE
            if not os.path.exists(path):
                self.grid._notify("No file window available and no save found.")
                return
        try:
            with open(path) as f:
                data = json.load(f)
            new = GameGrid(self.grid.width, self.grid.height)
            new.load_dict(data)
        except Exception:
            self.grid._notify("Couldn't load that file.")
            return
        self.grid = new
        cam = data.get("camera")
        if cam and len(cam) == 2:
            self.cam = [int(cam[0]), int(cam[1])]
            self._clamp_cam()
        mins = data.get("settings", {}).get("autosave_minutes")
        if isinstance(mins, int) and mins >= 0:
            self.autosave_min = mins
        self.next_auto = time.monotonic() + self.autosave_min * 60
        self.info_target = None
        self._reset_tool_state()
        self.save_path = path
        self.last_saved = time.strftime("%H:%M:%S")
        self.grid._notify(f"Loaded {os.path.basename(path)}")

    def _step_autosave(self, delta):
        steps = AUTOSAVE_STEPS
        i = min(range(len(steps)), key=lambda k: abs(steps[k] - self.autosave_min))
        i = max(0, min(len(steps) - 1, i + delta))
        self.autosave_min = steps[i]
        self.next_auto = time.monotonic() + self.autosave_min * 60
        self.grid._notify("Auto save is off" if self.autosave_min == 0
                          else f"Auto save every {self.autosave_min} min")

    def _save_layout(self):
        pr = pygame.Rect(200, 60, 430, 330)
        return {
            "panel": pr,
            "close": pygame.Rect(pr.right - 36, pr.y + 8, 26, 26),
            "save": pygame.Rect(pr.x + 16, pr.y + 108, 120, 34),
            "saveas": pygame.Rect(pr.x + 146, pr.y + 108, 130, 34),
            "load": pygame.Rect(pr.x + 286, pr.y + 108, 128, 34),
            "minus": pygame.Rect(pr.x + 200, pr.y + 200, 34, 34),
            "plus": pygame.Rect(pr.x + 346, pr.y + 200, 34, 34),
            "value": pygame.Rect(pr.x + 238, pr.y + 200, 104, 34),
        }

    def _draw_btn(self, rect, label, mx, my):
        col = self.COLOR_BUTTON_HOVER if rect.collidepoint(mx, my) else self.COLOR_BG
        pygame.draw.rect(self.screen, col, rect)
        pygame.draw.rect(self.screen, self.COLOR_WHITE, rect, 1)
        t = self.font.render(label, True, self.COLOR_WHITE)
        self.screen.blit(t, (rect.centerx - t.get_width() // 2, rect.centery - t.get_height() // 2))

    def _draw_save_panel(self, mx, my):
        W, G = self.COLOR_WHITE, (170, 180, 195)
        L = self._save_layout()
        pr = L["panel"]
        pygame.draw.rect(self.screen, self.COLOR_MENU_BG, pr)
        pygame.draw.rect(self.screen, W, pr, 2)
        self.screen.blit(self.font_large.render("Save & Load", True, W), (pr.x + 16, pr.y + 10))
        cc = (255, 100, 100) if L["close"].collidepoint(mx, my) else W
        pygame.draw.rect(self.screen, cc, L["close"], 1)
        self.screen.blit(self.font.render("X", True, cc), (L["close"].x + 8, L["close"].y + 4))

        inner = pr.width - 32
        self.screen.blit(self.font.render("Current file:", True, G), (pr.x + 16, pr.y + 48))
        if self.save_path:
            self.screen.blit(self.font.render(fit_text(self.font, self.save_path, inner), True, W),
                             (pr.x + 16, pr.y + 70))
        else:
            self.screen.blit(self.font.render("None yet - Save will ask where to put it", True, W),
                             (pr.x + 16, pr.y + 70))

        self._draw_btn(L["save"], "Save", mx, my)
        self._draw_btn(L["saveas"], "Save As...", mx, my)
        self._draw_btn(L["load"], "Load...", mx, my)

        self.screen.blit(self.font.render("Auto save every:", True, G), (pr.x + 16, pr.y + 172))
        self._draw_btn(L["minus"], "-", mx, my)
        self._draw_btn(L["plus"], "+", mx, my)
        pygame.draw.rect(self.screen, self.COLOR_MONEY_BG, L["value"])
        pygame.draw.rect(self.screen, self.COLOR_GRID_MAIN, L["value"], 2)
        vt = "Off" if self.autosave_min == 0 else f"{self.autosave_min} min"
        v = self.font_large.render(vt, True, (20, 30, 50))
        self.screen.blit(v, (L["value"].centerx - v.get_width() // 2, L["value"].centery - v.get_height() // 2))

        self.screen.blit(self.font.render(
            f"Last saved: {self.last_saved or 'not yet'}", True, W), (pr.x + 16, pr.y + 252))
        if self.autosave_min == 0:
            nxt = "Auto save is off"
        else:
            left = max(0, int(self.next_auto - time.monotonic()))
            nxt = f"Next auto save in {left // 60}:{left % 60:02d}"
            if not self.save_path:
                nxt += f"  ({os.path.basename(DEFAULT_AUTOSAVE)})"
        self.screen.blit(self.font.render(nxt, True, W), (pr.x + 16, pr.y + 274))
        self.screen.blit(self.font.render("Ctrl+S saves quickly.", True, G), (pr.x + 16, pr.y + 298))

    # ---------- menu ----------
    def _menu_rows(self):
        rows = []
        y = 110
        for title, items in self.categories:
            rows.append(("head", title, pygame.Rect(70, y, 300, 32), title, self.COLOR_WHITE))
            y += 36
            if title in self.expanded:
                for key, label, color in items:
                    rows.append(("item", key, pygame.Rect(90, y, 280, 32), label, color))
                    y += 36
        self.menu_panel = pygame.Rect(50, 60, 340, y - 60 + 10)
        return rows

    # ---------- recipe book ----------
    def _book_layout(self):
        pr = pygame.Rect(20, 58, 920, 584)
        close = pygame.Rect(pr.right - 36, pr.y + 8, 26, 26)
        search = pygame.Rect(pr.x + 16, pr.y + 46, 300, 30)
        q = self.book_search.strip().lower()
        rows = []
        y = pr.y + 88
        for key in BOOK_ORDER:
            if q and q not in FLUID_NAMES[key].lower():
                continue
            rows.append((key, pygame.Rect(pr.x + 16, y, 300, 38)))
            y += 42
        return pr, close, search, rows

    def _draw_item_icon(self, cx, cy, key, r):
        if key == "coal":
            pygame.draw.circle(self.screen, self.COLOR_COAL_RING, (cx, cy), r + 2)
            pygame.draw.circle(self.screen, self.COLOR_COAL, (cx, cy), r)
        else:
            draw_droplet(self.screen, cx, cy, r, DROP_COLORS[key])

    def _draw_book(self, mx, my):
        W = self.COLOR_WHITE
        pr, close, search, rows = self._book_layout()
        pygame.draw.rect(self.screen, self.COLOR_MENU_BG, pr)
        pygame.draw.rect(self.screen, W, pr, 2)
        self.screen.blit(self.font_large.render("Recipe Book", True, W), (pr.x + 16, pr.y + 10))
        cc = (255, 100, 100) if close.collidepoint(mx, my) else W
        pygame.draw.rect(self.screen, cc, close, 1)
        self.screen.blit(self.font.render("X", True, cc), (close.x + 8, close.y + 4))

        pygame.draw.rect(self.screen, self.COLOR_MONEY_BG, search)
        pygame.draw.rect(self.screen, self.COLOR_GRID_MAIN, search, 2)
        shown = (self.book_search + "|") if self.book_search else "Type to search..."
        col = (20, 30, 50) if self.book_search else (130, 140, 160)
        self.screen.blit(self.font.render(shown, True, col), (search.x + 8, search.y + 5))

        for key, rect in rows:
            bc = self.COLOR_BUTTON_HOVER if (rect.collidepoint(mx, my) or key == self.book_sel) else self.COLOR_BG
            pygame.draw.rect(self.screen, bc, rect)
            pygame.draw.rect(self.screen, W, rect, 1)
            self._draw_item_icon(rect.x + 22, rect.centery - 2, key, 8)
            self.screen.blit(self.font.render(FLUID_NAMES[key], True, W), (rect.x + 46, rect.y + 10))
        if not rows:
            self.screen.blit(self.font.render("No matches.", True, W), (pr.x + 20, pr.y + 96))

        key = self.book_sel
        dx = pr.x + 336
        box = pygame.Rect(dx, pr.y + 50, 200, 200)
        pygame.draw.rect(self.screen, self.COLOR_BG, box)
        pygame.draw.rect(self.screen, W, box, 1)
        self._draw_item_icon(box.centerx, box.centery - 4, key, 50)
        self.screen.blit(self.font_large.render(FLUID_NAMES[key], True, W), (dx + 220, pr.y + 56))
        price, neg = book_price(key)
        self.screen.blit(self.font.render("Sells for:", True, (170, 180, 195)), (dx + 220, pr.y + 100))
        self.screen.blit(self.font_large.render(price, True,
                                                self.COLOR_DELETE_ACCENT if neg else self.COLOR_MONEY_TEXT),
                         (dx + 220, pr.y + 120))
        self.screen.blit(self.font.render("Kept at:", True, (170, 180, 195)), (dx + 220, pr.y + 160))
        self.screen.blit(self.font_large.render(book_temp(key), True, W), (dx + 220, pr.y + 180))
        self.screen.blit(self.font_large.render("How it's made", True, self.COLOR_WIRE_ACCENT), (dx, pr.y + 272))
        y = pr.y + 306
        for line in wrap_text(self.font, BOOK_HOW[key], pr.right - 20 - dx):
            self.screen.blit(self.font.render(line, True, W), (dx, y))
            y += 24

    # ---------- camera ----------
    def _clamp_cam(self):
        self.cam[0] = max(0, min(self.cam[0], self.grid.width * self.tile_size - self.width))
        self.cam[1] = max(0, min(self.cam[1], self.grid.height * self.tile_size - self.view_h))

    def _go_home(self):
        g, ts = self.grid, self.tile_size
        tx, ty = g.first_pos if g.first_pos else (g.width / 2, g.height / 2)
        self.cam = [int(tx * ts - self.width / 2), int(ty * ts - self.view_h / 2)]
        self._clamp_cam()

    def _offset(self):
        return (-self.cam[0], BAR_H - self.cam[1])

    def _to_tile(self, mx, my):
        wx, wy = mx + self.cam[0], my - BAR_H + self.cam[1]
        return (wx // self.tile_size, wy // self.tile_size), (wx, wy)

    def _machine_rect(self, gx, gy, mtype, direction):
        ts = self.tile_size
        ox, oy = self._offset()
        w, h = size_tiles(mtype, direction)
        return pygame.Rect(gx * ts + 2 + ox, gy * ts + 2 + oy, w * ts - 4, h * ts - 4)

    def _machine_center(self, coord):
        d = self.grid.world_map[coord]
        return self._machine_rect(coord[0], coord[1], d["type"], d["direction"]).center

    def _tile_center(self, coord):
        ts = self.tile_size
        ox, oy = self._offset()
        return (coord[0] * ts + ts // 2 + ox, coord[1] * ts + ts // 2 + oy)

    def _link_src_pos(self, key):
        anchor, port = key
        if port == "":
            return self._machine_center(anchor)
        return self._tile_center(self.grid.port_first(anchor, port))

    def _reset_tool_state(self):
        self.wire_start_node = None
        self.drag_start = None

    # ---------- input ----------
    def handle_events(self, grid):
        for event in pygame.event.get():
            grid = self.grid        # a Load can swap the grid mid-loop
            if event.type == pygame.QUIT:
                return False

            if event.type == pygame.KEYDOWN and event.key == pygame.K_s and (event.mod & pygame.KMOD_CTRL):
                self.do_save()
                continue

            if event.type == pygame.KEYDOWN and self.save_open:
                if event.key == pygame.K_ESCAPE:
                    self.save_open = False
                continue

            if event.type == pygame.KEYDOWN and self.book_open:
                if event.key == pygame.K_ESCAPE:
                    self.book_open = False
                elif event.key == pygame.K_BACKSPACE:
                    self.book_search = self.book_search[:-1]
                elif event.unicode and event.unicode.isprintable() and len(self.book_search) < 24:
                    self.book_search += event.unicode
                continue

            if event.type == pygame.KEYDOWN and event.key == pygame.K_r:
                mx, my = pygame.mouse.get_pos()
                if self.selected_item in BUILD_TOOLS and not self.menu_open and my >= BAR_H:
                    tile, _ = self._to_tile(mx, my)
                    if tile in grid.world_map:
                        nd = grid.rotate_machine(*tile)
                        if nd:
                            self.current_direction = nd
                    else:
                        self.current_direction = DIRECTIONS[(DIRECTIONS.index(self.current_direction) + 1) % 4]

            if event.type == pygame.MOUSEMOTION and self.panning:
                self.cam[0] -= event.rel[0]
                self.cam[1] -= event.rel[1]
                self._clamp_cam()

            if event.type == pygame.MOUSEBUTTONUP:
                if event.button == 3:
                    self.panning = False
                elif event.button == 1:
                    if self.selected_item == "plumb" and self.drag_start is not None \
                            and not self.menu_open and not self.book_open and not self.save_open:
                        mx, my = event.pos
                        end, world_px = self._to_tile(mx, my)
                        if end == self.drag_start:
                            grid.plumb_click(end, world_px, self.tile_size)
                        elif my >= BAR_H:
                            grid.set_pipe_link(self.drag_start, end)
                    self.drag_start = None

            if event.type == pygame.MOUSEBUTTONDOWN:
                mx, my = pygame.mouse.get_pos()
                if event.button == 3:
                    self.panning = True
                    continue
                if event.button == 1:
                    if self.save_open:
                        L = self._save_layout()
                        if L["close"].collidepoint(mx, my):
                            self.save_open = False
                            continue
                        if L["save"].collidepoint(mx, my):
                            self.do_save()
                            continue
                        if L["saveas"].collidepoint(mx, my):
                            self.do_save(save_as=True)
                            continue
                        if L["load"].collidepoint(mx, my):
                            self.do_load()
                            continue
                        if L["minus"].collidepoint(mx, my):
                            self._step_autosave(-1)
                            continue
                        if L["plus"].collidepoint(mx, my):
                            self._step_autosave(1)
                            continue
                        if L["panel"].collidepoint(mx, my):
                            continue

                    if self.book_open:
                        pr, close, search, rows = self._book_layout()
                        if close.collidepoint(mx, my):
                            self.book_open = False
                            continue
                        hit = False
                        for key, rect in rows:
                            if rect.collidepoint(mx, my):
                                self.book_sel = key
                                hit = True
                                break
                        if hit or pr.collidepoint(mx, my):
                            continue

                    if self.menu_open:
                        if self.btn_close.collidepoint(mx, my):
                            self.menu_open = False
                            continue
                        if self.btn_delete_tool.collidepoint(mx, my):
                            self.selected_item = "delete"
                            self.menu_open = False
                            self._reset_tool_state()
                            continue
                        handled = False
                        for kind, key, rect, _, _ in self._menu_rows():
                            if rect.collidepoint(mx, my):
                                if kind == "head":
                                    self.expanded = set() if key in self.expanded else {key}
                                else:
                                    self.selected_item = key
                                    self.menu_open = False
                                    self._reset_tool_state()
                                handled = True
                                break
                        if handled or self.menu_panel.collidepoint(mx, my):
                            continue

                    if self.btn_hand.collidepoint(mx, my):
                        self.selected_item = "hand"
                        self.menu_open = False
                        self.book_open = False
                        self.save_open = False
                        self._reset_tool_state()
                        continue
                    if self.btn_menu.collidepoint(mx, my):
                        self.menu_open = True
                        self.book_open = False
                        self.save_open = False
                        continue
                    if self.btn_home.collidepoint(mx, my):
                        self._go_home()
                        continue
                    if self.btn_book.collidepoint(mx, my):
                        self.book_open = not self.book_open
                        self.menu_open = False
                        self.save_open = False
                        continue
                    if self.btn_save.collidepoint(mx, my):
                        self.save_open = not self.save_open
                        self.menu_open = False
                        self.book_open = False
                        continue
                    if my < BAR_H or self.book_open or self.save_open:
                        continue

                    tile, _ = self._to_tile(mx, my)
                    gx, gy = tile
                    sel = self.selected_item
                    if sel == "hand":
                        self.info_target = grid.world_map[tile]["parent"] if tile in grid.world_map else None
                    elif sel == "delete":
                        grid.remove_machine(gx, gy)
                    elif sel == "wire":
                        if tile in grid.world_map:
                            root = grid.world_map[tile]["parent"]
                            if self.wire_start_node is None:
                                if grid.world_map[root]["type"] in POWER_GEN:
                                    self.wire_start_node = root
                                else:
                                    grid._notify("Start the wire at a power OUT sign.")
                            else:
                                grid.add_power_line(self.wire_start_node, root)
                                self.wire_start_node = None
                        else:
                            self.wire_start_node = None
                    elif sel == "plumb":
                        self.drag_start = tile if tile in grid.world_map else None
                    else:
                        grid.place_machine(gx, gy, sel, self.current_direction)
        return True

    # ---------- drawing helpers ----------
    def _tri(self, center, vec, size, color, width=0):
        vx, vy = vec
        px, py = -vy, vx
        tip = (center[0] + vx * size, center[1] + vy * size)
        b1 = (center[0] - vx * size + px * size, center[1] - vy * size + py * size)
        b2 = (center[0] - vx * size - px * size, center[1] - vy * size - py * size)
        pygame.draw.polygon(self.screen, color, [tip, b1, b2], width)

    def _draw_curved_wire(self, a, b):
        pts = []
        mx_, my_ = (a[0] + b[0]) / 2, (a[1] + b[1]) / 2 + 25
        for t in range(21):
            p = t / 20
            x = (1 - p) ** 2 * a[0] + 2 * (1 - p) * p * mx_ + p ** 2 * b[0]
            y = (1 - p) ** 2 * a[1] + 2 * (1 - p) * p * my_ + p ** 2 * b[1]
            pts.append((int(x), int(y)))
        pygame.draw.lines(self.screen, self.COLOR_WIRE_ACCENT, False, pts, 1)

    def _draw_plumb_link(self, p1, p2):
        dx, dy = p2[0] - p1[0], p2[1] - p1[1]
        length = math.hypot(dx, dy)
        if length < 1:
            return
        ux, uy = dx / length, dy / length
        head = (p2[0] - ux * 10, p2[1] - uy * 10)
        pygame.draw.line(self.screen, self.COLOR_PLUMB, p1, head, 2)
        self._tri(head, (ux, uy), 7, self.COLOR_PLUMB, 0)

    def _draw_direction_arrow(self, rect, direction, color, padding=8):
        if direction == "NORTH":
            pts = [(rect.centerx, rect.top + padding), (rect.left + padding, rect.bottom - padding), (rect.right - padding, rect.bottom - padding)]
        elif direction == "SOUTH":
            pts = [(rect.centerx, rect.bottom - padding), (rect.left + padding, rect.top + padding), (rect.right - padding, rect.top + padding)]
        elif direction == "EAST":
            pts = [(rect.right - padding, rect.centery), (rect.left + padding, rect.top + padding), (rect.left + padding, rect.bottom - padding)]
        else:
            pts = [(rect.left + padding, rect.centery), (rect.right - padding, rect.top + padding), (rect.right - padding, rect.bottom - padding)]
        pygame.draw.polygon(self.screen, color, pts, 1)

    def _draw_coal(self, pos, radius=3):
        pygame.draw.circle(self.screen, self.COLOR_COAL_RING, pos, radius + 1)
        pygame.draw.circle(self.screen, self.COLOR_COAL, pos, radius)

    def _draw_junction(self, rect, direction, modes, color_body):
        pygame.draw.rect(self.screen, color_body, rect, 1)
        for side in DIRECTIONS:
            v = VEC[side]
            if side == direction:
                if side == "NORTH":   a, b = rect.topleft, rect.topright
                elif side == "SOUTH": a, b = rect.bottomleft, rect.bottomright
                elif side == "EAST":  a, b = rect.topright, rect.bottomright
                else:                 a, b = rect.topleft, rect.bottomleft
                pygame.draw.line(self.screen, color_body, a, b, 4)
                continue
            c = (rect.centerx + v[0] * (rect.width // 2 - 8), rect.centery + v[1] * (rect.height // 2 - 8))
            if modes.get(side) == "out":
                self._tri(c, v, 5, self.COLOR_OUT, 0)
            else:
                self._tri(c, (-v[0], -v[1]), 5, self.COLOR_WIRE_ACCENT, 0)

    def _draw_turn(self, rect, out_dir, in_side, color_body, line_color):
        pygame.draw.rect(self.screen, color_body, rect, 1)
        cx, cy = rect.center
        vi, vo = VEC[in_side], VEC[out_dir]
        rx, ry = rect.width // 2 - 2, rect.height // 2 - 2
        pygame.draw.lines(self.screen, line_color, False,
                          [(cx + vi[0] * rx, cy + vi[1] * ry), (cx, cy), (cx + vo[0] * rx, cy + vo[1] * ry)], 2)
        self._tri((cx + vi[0] * (rx - 6), cy + vi[1] * (ry - 6)), (-vi[0], -vi[1]), 5, self.COLOR_WIRE_ACCENT, 0)
        self._tri((cx + vo[0] * (rx - 6), cy + vo[1] * (ry - 6)), vo, 5, self.COLOR_OUT, 0)

    def _draw_pipe_any(self, rect, kind, d, coord, body, accent):
        g = self.grid
        med, sh = PIPE_INFO[kind]
        amt = g.ores.get(coord, 0) if coord else 0
        if med == "liquid" and amt > 0:
            col = fluid_color(g.pfluid.get(coord), g.ptemp.get(coord))
            h = max(1, int((rect.height - 2) * amt / PIPE_CAPACITY))
            pygame.draw.rect(self.screen, col, (rect.x + 1, rect.bottom - 1 - h, rect.width - 2, h))
        if sh == "pipe":
            pygame.draw.rect(self.screen, body, rect, 1)
            self._draw_direction_arrow(rect, d, accent)
        elif sh == "turn":
            tin = g.turn_in.get(coord, default_turn_in(d)) if coord else default_turn_in(d)
            self._draw_turn(rect, d, tin, body, accent)
        elif sh == "cross":
            modes = g.junction_modes.get(coord, default_cross_modes(d)) if coord else default_cross_modes(d)
            self._draw_junction(rect, None, modes, body)
        else:
            modes = g.junction_modes.get(coord, default_junction_modes(d)) if coord else default_junction_modes(d)
            self._draw_junction(rect, d, modes, body)
        if med == "item" and amt:
            dots = min(6, math.ceil(amt * 6 / PIPE_CAPACITY))
            for k in range(dots):
                if sh == "pipe":
                    self._draw_coal((rect.left + 8 + (k % 3) * 10, rect.centery - 5 + (k // 3) * 10))
                else:
                    self._draw_coal((rect.centerx - 8 + (k % 3) * 8, rect.centery - 4 + (k // 3) * 8), 2)

    def _draw_ports(self, gx, gy, mtype, d):
        ts = self.tile_size
        ox, oy = self._offset()
        for name, io, med, edge, tile in ports_for(gx, gy, mtype, d):
            px, py = tile[0] * ts + ox, tile[1] * ts + oy
            col = self.COLOR_WIRE_ACCENT if io == "in" else self.COLOR_OUT
            if edge in ("NORTH", "SOUTH"):
                r = pygame.Rect(px + 8, py + 1 if edge == "NORTH" else py + ts - 6, ts - 16, 5)
            else:
                r = pygame.Rect(px + ts - 6 if edge == "EAST" else px + 1, py + 8, 5, ts - 16)
            pygame.draw.rect(self.screen, col, r)
            v = VEC[edge]
            c = (px + ts // 2 + v[0] * (ts // 2 - 13), py + ts // 2 + v[1] * (ts // 2 - 13))
            if io == "out":
                self._tri(c, v, 4, col, 0)
            else:
                self._tri(c, (-v[0], -v[1]), 4, col, 0)

    def _draw_drill(self, rect, direction, color_body, accent, ores=None):
        pygame.draw.rect(self.screen, color_body, rect, 1)
        pygame.draw.line(self.screen, accent, rect.topleft, rect.bottomright, 1)
        pygame.draw.line(self.screen, accent, rect.topright, rect.bottomleft, 1)
        if ores is not None:
            vf = VEC[direction]
            lbl = self.font_small.render(f"{ores}/{DRILL_CAPACITY}", True, self.COLOR_WHITE)
            bg = pygame.Rect(0, 0, lbl.get_width() + 4, lbl.get_height())
            bg.center = (rect.centerx + vf[0] * 14, rect.centery + vf[1] * 14)
            pygame.draw.rect(self.screen, self.COLOR_BG, bg)
            self.screen.blit(lbl, (bg.x + 2, bg.y))

    def _draw_generator(self, mtype, rect, color, used=None):
        pygame.draw.rect(self.screen, self.COLOR_WHITE, rect, 1)
        cx, cy = rect.center
        if mtype == "generator":
            by = cy + 7
            bolt = [(cx + 3, by - 8), (cx - 5, by), (cx, by), (cx - 3, by + 8), (cx + 5, by - 2), (cx, by - 2)]
        else:
            by = cy + 8
            bolt = [(cx + 6, by - 22), (cx - 10, by), (cx, by), (cx - 6, by + 16), (cx + 10, by - 4), (cx, by - 4)]
        pygame.draw.polygon(self.screen, color, bolt, 1)
        if mtype == "plant":
            lbl = self.font_small.render("POWER PLANT", True, color)
            self.screen.blit(lbl, (rect.centerx - lbl.get_width() // 2, rect.top + 4))
            if used is not None:
                lbl = self.font_small.render(fmt_power(used), True, color)
                self.screen.blit(lbl, (rect.centerx - lbl.get_width() // 2, rect.bottom - lbl.get_height() - 3))

    def _draw_machine(self, anchor, gx, gy, mtype, d, body):
        g = self.grid
        rect = self._machine_rect(gx, gy, mtype, d)
        if mtype == "tank" and anchor:
            f, n = g.slots[anchor]["in"]
            if n > 0:
                h = max(1, int((rect.height - 2) * n / TANK_CAP))
                pygame.draw.rect(self.screen, fluid_color(f, g.stemp.get((anchor, "in"))),
                                 (rect.x + 1, rect.bottom - 1 - h, rect.width - 2, h))
        pygame.draw.rect(self.screen, body, rect, 1)
        text = LABELS[mtype]
        if anchor and mtype in ("seller", "lseller") and g.sell_t.get(anchor, 0) > 0:
            text = "(SELLING)"
        label = self.font_small.render(text, True, body)
        self.screen.blit(label, (rect.centerx - label.get_width() // 2, rect.centery - label.get_height()))
        extra, ecol = None, self.COLOR_WHITE
        if anchor:
            if mtype == "seller":
                extra = f"{g.ores.get(anchor, 0)}/{SELL_THRESHOLD}"
            elif mtype == "storage":
                extra = f"{g.ores.get(anchor, 0)}/{STORAGE_CAP}"
            elif mtype == "tank":
                extra = f"{g.slots[anchor]['in'][1]:.1f}/{TANK_CAP} L"
            elif mtype == "lseller":
                extra = f"{g.slots[anchor]['in'][1]:.1f}/{LSELL_CAP} L"
            elif g.status.get(anchor, "").startswith("STOPPED"):
                extra, ecol = "STOPPED", self.COLOR_DELETE_ACCENT
        if extra:
            lbl = self.font_small.render(extra, True, ecol)
            bg = pygame.Rect(0, 0, lbl.get_width() + 4, lbl.get_height())
            bg.midtop = (rect.centerx, rect.centery + 2)
            pygame.draw.rect(self.screen, self.COLOR_BG, bg)
            self.screen.blit(lbl, (bg.x + 2, bg.y))
        self._draw_ports(gx, gy, mtype, d)

    # ---------- power signs (drawn INSIDE the machine) ----------
    def _sign_rect(self, rect, mtype, direction):
        r = pygame.Rect(0, 0, 28, 14)
        if mtype in POWER_GEN:
            r.center = (rect.centerx, rect.top + (9 if mtype == "generator" else 30))
            return r
        right = DIRECTIONS[(DIRECTIONS.index(direction) + 1) % 4]
        back = OPPOSITE[direction]
        vr, vb = VEC[right], VEC[back]
        half_r = (rect.width if vr[0] else rect.height) // 2
        half_b = (rect.width if vb[0] else rect.height) // 2
        if mtype == "drill":
            off_r, off_b = 0, 14
        else:
            off_r, off_b = half_r - 18, half_b - 24
        r.center = (rect.centerx + vr[0] * off_r + vb[0] * off_b,
                    rect.centery + vr[1] * off_r + vb[1] * off_b)
        return r

    def _draw_sign(self, r, text, color):
        pygame.draw.rect(self.screen, self.COLOR_BG, r)
        pygame.draw.rect(self.screen, color, r, 1)
        lbl = self.font_small.render(text, True, color)
        self.screen.blit(lbl, (r.centerx - lbl.get_width() // 2, r.centery - lbl.get_height() // 2))

    def _power_port(self, coord):
        d = self.grid.world_map[coord]
        rect = self._machine_rect(coord[0], coord[1], d["type"], d["direction"])
        return self._sign_rect(rect, d["type"], d["direction"]).center

    # ---------- top bar ----------
    def _draw_hand_icon(self, rect, color):
        cx, cy = rect.center
        pygame.draw.rect(self.screen, color, (cx - 7, cy - 1, 14, 11), 1, border_radius=3)
        for i in range(4):
            top = cy - 11 if i in (1, 2) else cy - 8
            pygame.draw.rect(self.screen, color, (cx - 7 + i * 4, top, 3, cy - top), 1)
        pygame.draw.line(self.screen, color, (cx - 7, cy + 4), (cx - 11, cy - 2), 2)

    def _draw_home_icon(self, rect, color):
        cx, cy = rect.center
        pygame.draw.polygon(self.screen, color, [(cx - 11, cy - 1), (cx, cy - 11), (cx + 11, cy - 1)], 1)
        pygame.draw.rect(self.screen, color, (cx - 7, cy - 1, 14, 11), 1)
        pygame.draw.rect(self.screen, color, (cx - 2, cy + 3, 4, 7), 1)

    def _draw_book_icon(self, rect, color):
        cx, cy = rect.center
        pygame.draw.rect(self.screen, color, (cx - 13, cy - 10, 26, 20), 1)
        pygame.draw.line(self.screen, color, (cx, cy - 10), (cx, cy + 10), 1)
        for side in (-1, 1):
            for k in range(3):
                y0 = cy - 5 + k * 5
                pts = [(cx + side * (3 + i * 2), y0 + (-1 if i % 2 else 1)) for i in range(5)]
                pygame.draw.lines(self.screen, color, False, pts, 1)

    def _draw_save_icon(self, rect, color):
        """Floppy disk."""
        cx, cy = rect.center
        pygame.draw.rect(self.screen, color, (cx - 10, cy - 10, 20, 20), 1)
        pygame.draw.rect(self.screen, color, (cx - 6, cy - 10, 12, 7), 1)
        pygame.draw.rect(self.screen, color, (cx - 6, cy + 1, 12, 9), 1)
        pygame.draw.line(self.screen, color, (cx + 2, cy - 9), (cx + 2, cy - 4), 1)

    def _draw_trash_icon(self, rect, color):
        x, y = rect.x, rect.y
        pygame.draw.line(self.screen, color, (x + 4, y + 8), (x + 24, y + 8), 2)
        pygame.draw.rect(self.screen, color, (x + 11, y + 4, 6, 4), 1)
        pygame.draw.polygon(self.screen, color, [(x + 6, y + 10), (x + 22, y + 10), (x + 20, y + 25), (x + 8, y + 25)], 1)
        for dx in (11, 14, 17):
            pygame.draw.line(self.screen, color, (x + dx, y + 13), (x + dx, y + 22), 1)

    def _draw_money_bar(self):
        pygame.draw.rect(self.screen, self.COLOR_MONEY_BG, self.money_bar)
        pygame.draw.rect(self.screen, self.COLOR_GRID_MAIN, self.money_bar, 2)
        m = self.grid.money
        color = self.COLOR_MONEY_TEXT if m >= 0 else self.COLOR_DELETE_ACCENT
        txt = self.font_money.render(f"$ {m:,}", True, color)
        self.screen.blit(txt, (self.money_bar.right - txt.get_width() - 10,
                               self.money_bar.centery - txt.get_height() // 2))

    def _top_button(self, rect, mx, my, active=False):
        col = self.COLOR_BUTTON_HOVER if (active or rect.collidepoint(mx, my)) else self.COLOR_MENU_BG
        pygame.draw.rect(self.screen, col, rect)
        pygame.draw.rect(self.screen, self.COLOR_WHITE, rect, 1)

    def _draw_top_bar(self, mx, my):
        pygame.draw.rect(self.screen, self.COLOR_BG, (0, 0, self.width, BAR_H))
        pygame.draw.line(self.screen, self.COLOR_GRID_MAIN, (0, BAR_H - 1), (self.width, BAR_H - 1), 2)
        self._top_button(self.btn_hand, mx, my, self.selected_item == "hand")
        self._draw_hand_icon(self.btn_hand, self.COLOR_WHITE)
        self._top_button(self.btn_menu, mx, my)
        names = {"wire": "Electrical Tool", "plumb": "Plumbing Tool", "delete": "Dismantle"}
        lbl = self.font.render(names.get(self.selected_item, "Build Menu"), True, self.COLOR_WHITE)
        self.screen.blit(lbl, (self.btn_menu.centerx - lbl.get_width() // 2,
                               self.btn_menu.centery - lbl.get_height() // 2))
        self._top_button(self.btn_home, mx, my)
        self._draw_home_icon(self.btn_home, self.COLOR_WHITE)
        self._top_button(self.btn_book, mx, my, self.book_open)
        self._draw_book_icon(self.btn_book, self.COLOR_WHITE)
        self._top_button(self.btn_save, mx, my, self.save_open)
        self._draw_save_icon(self.btn_save, self.COLOR_WHITE)
        self._draw_money_bar()

    # ---------- info panel ----------
    def _info_lines(self):
        g, c = self.grid, self.info_target
        if c is None or c not in g.world_map:
            return None
        kind = g.world_map[c]["type"]
        W, Y, R = self.COLOR_WHITE, self.COLOR_WIRE_ACCENT, self.COLOR_DELETE_ACCENT
        lines = [(NAMES[kind], W)]
        fin, fout = g.flow_in.get(c, 0.0), g.flow_out.get(c, 0.0)

        if kind in PIPE_INFO:
            med = PIPE_INFO[kind][0]
            amt = g.ores.get(c, 0)
            if med == "item":
                lines.append((f"Holds: {amt} / {PIPE_CAPACITY} coal", W))
                if amt:
                    lines.append((f"Temp: {FLUID_TEMP['coal']:.1f}°C  (Coal)", W))
                lines += [(f"Flow in: {fin:.1f} coal / s", W),
                          (f"Flow out: {fout:.1f} coal / s  (max 1.0)", W)]
            else:
                f = g.pfluid.get(c)
                name = f"  {FLUID_NAMES[f]}" if f else ""
                lines.append((f"Holds: {amt:.1f} / {PIPE_CAPACITY:.1f} L{name}", W, f if (f and amt) else None))
                if f and amt:
                    t = g.ptemp.get(c, HOT_TEMP) if f == "burning" else FLUID_TEMP[f]
                    lines.append((f"Temp: {t:.1f}°C", W))
                lines += [(f"Flow in: {fin:.1f} L / s", W),
                          (f"Flow out: {fout:.1f} L / s  (max 1.0)", W)]
            return lines

        if kind in POWER_GEN:
            lines += [(f"Power out: {fmt_power(g.power_used.get(c, 0))} / {fmt_power(POWER_GEN[kind])}", Y),
                      (f"Wired consumers: {g.gen_consumers.get(c, 0)}", W)]
            return lines

        if kind == "seller":
            lines.append((f"Holds: {g.ores.get(c, 0)} / {SELL_THRESHOLD} coal", W))
            return lines
        if kind == "lseller":
            f, n = g.slots[c]["in"]
            name = f"  {FLUID_NAMES[f]}" if f else ""
            lines.append((f"Holds: {n:.1f} / {LSELL_CAP:.1f} L{name}", W, f if (f and n) else None))
            return lines

        if kind in POWER_USE:
            need, got = POWER_USE[kind], g.recv.get(c, 0)
            lines.append((f"Power in: {fmt_power(got)} / {fmt_power(need)}  ({got / need * 100:.1f}%)", Y))
        if kind not in ("storage", "tank"):
            st = g.status.get(c, "Idle")
            lines.append((f"Status: {st}", R if st.startswith("STOPPED") else W))

        coal = g.ores.get(c, 0)
        if kind == "drill":
            sat = g.sat(c, kind)
            rate = 0 if coal >= DRILL_CAPACITY else (FPS / DRILL_PERIOD) * sat
            lines += [(f"Coal made: {rate:.1f} / s  (max {FPS / DRILL_PERIOD:.1f})", W),
                      (f"Stored: {coal} / {DRILL_CAPACITY}", W)]
        elif kind == "storage":
            lines.append((f"Stored: {coal} / {STORAGE_CAP} coal", W))
        for sname in SLOT_NAMES.get(kind, []):
            f, n = g.slots[c][sname]
            cap = TANK_CAP if kind == "tank" else SLOT_CAP
            lines.append((f"{SLOT_LABELS[sname]}: {n:.1f} / {cap:.1f} L" + (f"  {FLUID_NAMES[f]}" if f else ""),
                          W, f if (f and n) else None))

        d = g.world_map[c]["direction"]
        ports = ports_for(c[0], c[1], kind, d)
        outs = [p for p in ports if p[1] == "out"]
        if outs:
            linked = sum(1 for p in outs if g.links.get((c, p[0])))
            lines.append((f"Output pipes linked: {linked} / {len(outs)}", self.COLOR_PLUMB))
        if ports:
            unit = "coal" if ports[0][2] == "item" else "L"
            if any(p[1] == "in" for p in ports):
                lines.append((f"Flow in: {fin:.1f} {unit} / s", W))
            if outs:
                lines.append((f"Flow out: {fout:.1f} {unit} / s", W))
        return lines

    def _draw_info_panel(self):
        lines = self._info_lines()
        if not lines:
            return
        w = 520
        h = 14 + len(lines) * 22
        box = pygame.Rect(10, self.height - h - 10, w, h)
        pygame.draw.rect(self.screen, self.COLOR_MENU_BG, box)
        pygame.draw.rect(self.screen, self.COLOR_WHITE, box, 1)
        for i, line in enumerate(lines):
            text, color, *rest = line
            fl = rest[0] if rest else None
            f = self.font_large if i == 0 else self.font
            x, y = box.x + 10, box.y + 6 + i * 22
            if fl:
                draw_droplet(self.screen, x + 7, y + 8, 5, DROP_COLORS.get(fl, (200, 200, 200)))
                x += 22
            self.screen.blit(f.render(text, True, color), (x, y))

    # ---------- frame ----------
    def render_frame(self):
        g = self.grid
        self.screen.fill(self.COLOR_BG)
        mx, my = pygame.mouse.get_pos()
        ts = self.tile_size
        ox, oy = self._offset()
        wire_mode = self.selected_item == "wire"
        plumb_mode = self.selected_item == "plumb"
        self.screen.set_clip(self.view_rect)

        first_col, last_col = self.cam[0] // ts, (self.cam[0] + self.width) // ts + 1
        first_row, last_row = self.cam[1] // ts, (self.cam[1] + self.view_h) // ts + 1
        for i in range(first_col, last_col + 1):
            x = i * ts + ox
            pygame.draw.line(self.screen, self.COLOR_GRID_MAIN if i % 5 == 0 else self.COLOR_GRID_SUB, (x, BAR_H), (x, self.height), 1)
        for j in range(first_row, last_row + 1):
            y = j * ts + oy
            pygame.draw.line(self.screen, self.COLOR_GRID_MAIN if j % 5 == 0 else self.COLOR_GRID_SUB, (0, y), (self.width, y), 1)

        for (gx, gy), data in g.world_map.items():
            if data.get("is_child"):
                continue
            mtype, d = data["type"], data["direction"]
            rect = self._machine_rect(gx, gy, mtype, d)
            if not rect.inflate(60, 60).colliderect(self.view_rect):
                continue
            if data.get("has_power"):
                pygame.draw.rect(self.screen, self.COLOR_WIRE_ACCENT, rect.inflate(4, 4), 1)
            if mtype in PIPE_INFO:
                acc = self.MED_COLOR[PIPE_INFO[mtype][0]]
                self._draw_pipe_any(rect, mtype, d, (gx, gy), self.COLOR_WHITE, acc)
            elif mtype == "drill":
                self._draw_drill(rect, d, self.COLOR_WHITE, self.COLOR_DRILL_ACCENT, g.ores.get((gx, gy), 0))
                self._draw_ports(gx, gy, mtype, d)
            elif mtype in POWER_GEN:
                self._draw_generator(mtype, rect, self.COLOR_WIRE_ACCENT, g.power_used.get((gx, gy), 0))
            else:
                self._draw_machine((gx, gy), gx, gy, mtype, d, self.COLOR_WHITE)
            if mtype in POWER_GEN:
                self._draw_sign(self._sign_rect(rect, mtype, d), "OUT", self.COLOR_OUT)
            elif mtype in POWER_USE:
                self._draw_sign(self._sign_rect(rect, mtype, d), "IN", self.COLOR_WIRE_ACCENT)

        if self.selected_item == "hand" and self.info_target in g.world_map:
            t = g.world_map[self.info_target]
            r = self._machine_rect(self.info_target[0], self.info_target[1], t["type"], t["direction"])
            pygame.draw.rect(self.screen, self.COLOR_WHITE, r.inflate(8, 8), 2)

        if wire_mode:
            for a, b in g.power_lines:
                if a in g.world_map and b in g.world_map:
                    self._draw_curved_wire(self._power_port(a), self._power_port(b))
            if self.wire_start_node in g.world_map:
                self._draw_curved_wire(self._power_port(self.wire_start_node), (mx, my))

        if plumb_mode:
            for key, targets in g.links.items():
                if key[0] not in g.world_map:
                    continue
                for dst in targets:
                    if dst in g.world_map:
                        self._draw_plumb_link(self._link_src_pos(key), self._tile_center(dst))
            if self.drag_start in g.world_map:
                root = g.world_map[self.drag_start]["parent"]
                kind = g.world_map[root]["type"]
                src = self._machine_center(root)
                p = g.world_map[self.drag_start].get("port")
                if kind not in PIPE_INFO and p and p[1] == "out":
                    src = self._tile_center(self.drag_start)
                self._draw_plumb_link(src, (mx, my))

        # placement preview
        (gx, gy), _ = self._to_tile(mx, my)
        if (not self.menu_open and not self.book_open and not self.save_open and my >= BAR_H
                and 0 <= gx < g.width and 0 <= gy < g.height and (gx, gy) not in g.world_map):
            sel = self.selected_item
            d = self.current_direction
            pr = pygame.Rect(gx * ts + 2 + ox, gy * ts + 2 + oy, ts - 4, ts - 4)
            if sel == "delete":
                pygame.draw.rect(self.screen, self.COLOR_DELETE_ACCENT, pr, 1)
                pygame.draw.line(self.screen, self.COLOR_DELETE_ACCENT, pr.topleft, pr.bottomright, 2)
            elif sel in PIPE_INFO:
                acc = self.MED_COLOR[PIPE_INFO[sel][0]]
                self._draw_pipe_any(pr, sel, d, None, acc, acc)
            elif sel == "drill":
                r = self._machine_rect(gx, gy, sel, d)
                self._draw_drill(r, d, self.COLOR_DRILL_ACCENT, self.COLOR_DRILL_ACCENT)
                self._draw_ports(gx, gy, sel, d)
                self._draw_sign(self._sign_rect(r, sel, d), "IN", self.COLOR_WIRE_ACCENT)
            elif sel in POWER_GEN:
                r = self._machine_rect(gx, gy, sel, "NORTH")
                self._draw_generator(sel, r, self.COLOR_WIRE_ACCENT)
                self._draw_sign(self._sign_rect(r, sel, "NORTH"), "OUT", self.COLOR_OUT)
            elif sel in SPECS:
                r = self._machine_rect(gx, gy, sel, d)
                self._draw_machine(None, gx, gy, sel, d, self.MED_COLOR.get(
                    SPECS[sel]["ports"][0][2], self.COLOR_WHITE))
                if sel in POWER_USE:
                    self._draw_sign(self._sign_rect(r, sel, d), "IN", self.COLOR_WIRE_ACCENT)

        self.screen.set_clip(None)

        self._draw_top_bar(mx, my)
        if self.selected_item == "hand" and not self.book_open and not self.save_open:
            self._draw_info_panel()

        if g.notice_timer > 0 and g.notice:
            msg = self.font.render(g.notice, True, self.COLOR_WHITE)
            box = pygame.Rect(0, 0, msg.get_width() + 20, msg.get_height() + 10)
            box.midbottom = (self.width // 2 + 100, self.height - 10)
            pygame.draw.rect(self.screen, self.COLOR_MENU_BG, box)
            pygame.draw.rect(self.screen, self.COLOR_WHITE, box, 1)
            self.screen.blit(msg, (box.x + 10, box.y + 5))

        if self.menu_open:
            rows = self._menu_rows()
            pygame.draw.rect(self.screen, self.COLOR_MENU_BG, self.menu_panel)
            pygame.draw.rect(self.screen, self.COLOR_WHITE, self.menu_panel, 2)
            cc = (255, 100, 100) if self.btn_close.collidepoint(mx, my) else self.COLOR_WHITE
            pygame.draw.rect(self.screen, cc, self.btn_close, 1)
            self.screen.blit(self.font.render("X", True, cc), (371, 66))
            dc = self.COLOR_DELETE_ACCENT if self.btn_delete_tool.collidepoint(mx, my) else self.COLOR_WHITE
            pygame.draw.rect(self.screen, dc, self.btn_delete_tool, 1)
            self._draw_trash_icon(self.btn_delete_tool, dc)
            self.screen.blit(self.font_large.render("Select Component", True, self.COLOR_WHITE), (70, 75))
            for kind, key, rect, label, color in rows:
                bc = self.COLOR_BUTTON_HOVER if rect.collidepoint(mx, my) else self.COLOR_BG
                pygame.draw.rect(self.screen, bc, rect)
                pygame.draw.rect(self.screen, self.COLOR_WHITE, rect, 1)
                if kind == "head":
                    arrow = "[-]" if key in self.expanded else "[+]"
                    self.screen.blit(self.font_large.render(f"{arrow} {label}", True, color), (rect.x + 10, rect.y + 4))
                else:
                    self.screen.blit(self.font.render(label, True, color), (rect.x + 12, rect.y + 7))

        if self.book_open:
            self._draw_book(mx, my)
        if self.save_open:
            self._draw_save_panel(mx, my)

        pygame.display.flip()


# ---------- startup self-updater ----------
def _fetch_latest_version():
    """Returns the server's latest_version string, or None if offline / timed out / bad reply."""
    try:
        req = urllib.request.Request(UPDATE_API_URL, headers={"User-Agent": "GRID-Updater"})
        with urllib.request.urlopen(req, timeout=5) as r:
            data = json.loads(r.read().decode("utf-8"))
        v = str(data.get("latest_version", "")).strip()
        return v or None
    except Exception:
        return None


def run_update_screen(latest):
    """Shows the UPDATE AVAILABLE screen. Returns only if the game should continue to launch
    (the unfrozen .py case, after opening the website). Closing the window quits."""
    pygame.init()
    screen = pygame.display.set_mode((WIN_W, WIN_H))
    pygame.display.set_caption("GRID - Update Available")
    clock = pygame.time.Clock()

    BG, TXT, GREEN = (10, 24, 47), (240, 245, 255), (0, 230, 118)
    RED = (255, 75, 75)
    f_title = pygame.font.SysFont("Arial", 44, bold=True)
    f_big = pygame.font.SysFont("Arial", 24, bold=True)
    f_txt = pygame.font.SysFont("Arial", 18)

    cx = WIN_W // 2
    btn_update = pygame.Rect(0, 0, 260, 52)
    btn_update.center = (cx, 360)
    btn_site = pygame.Rect(0, 0, 260, 44)
    btn_site.center = (cx, 430)
    state = {"msg": "", "color": TXT}

    def center(text, font, color, y):
        s = font.render(text, True, color)
        screen.blit(s, (cx - s.get_width() // 2, y))

    def draw(mx=-1, my=-1, busy=False):
        screen.fill(BG)
        center("UPDATE AVAILABLE", f_title, GREEN, 150)
        center(f"Current version: {GAME_VERSION}", f_big, TXT, 235)
        center(f"New version: {latest}", f_big, GREEN, 270)
        if not busy:
            hov = btn_update.collidepoint(mx, my)
            pygame.draw.rect(screen, (60, 255, 150) if hov else GREEN, btn_update, border_radius=6)
            t = f_big.render("Update Now", True, BG)
            screen.blit(t, (btn_update.centerx - t.get_width() // 2, btn_update.centery - t.get_height() // 2))
            pygame.draw.rect(screen, GREEN if btn_site.collidepoint(mx, my) else TXT, btn_site, 2, border_radius=6)
            t = f_txt.render("Open Website", True, TXT)
            screen.blit(t, (btn_site.centerx - t.get_width() // 2, btn_site.centery - t.get_height() // 2))
        if state["msg"]:
            center(state["msg"], f_big if busy else f_txt, state["color"], 500 if not busy else 380)
        pygame.display.flip()

    def status(msg, color=TXT):
        """Draws a status message and pumps events so the window stays responsive."""
        state["msg"], state["color"] = msg, color
        for e in pygame.event.get():
            if e.type == pygame.QUIT:
                pygame.quit()
                sys.exit(0)
        draw(busy=True)

    def do_update():
        # not a compiled exe: just send the player to the website
        if not getattr(sys, "frozen", False):
            webbrowser.open(UPDATE_SITE_URL)
            return True
        tmp = tempfile.gettempdir()
        zip_path = os.path.join(tmp, "grid_demo.zip")
        status("Downloading update...")
        req = urllib.request.Request(UPDATE_ZIP_URL, headers={"User-Agent": "GRID-Updater"})
        with urllib.request.urlopen(req, timeout=30) as r, open(zip_path, "wb") as out:
            total = int(r.headers.get("Content-Length") or 0)
            got = 0
            while True:
                chunk = r.read(65536)
                if not chunk:
                    break
                out.write(chunk)
                got += len(chunk)
                pct = f"  {got * 100 // total}%" if total else ""
                status("Downloading update..." + pct)
        status("Installing update...")
        folder = os.path.join(tmp, "grid_update")
        os.makedirs(folder, exist_ok=True)
        new_exe = os.path.join(folder, "GRID.exe")
        with zipfile.ZipFile(zip_path) as zf:
            member = next((n for n in zf.namelist() if os.path.basename(n).lower() == "grid.exe"), None)
            if member is None:
                raise RuntimeError("GRID.exe not found in the download")
            with zf.open(member) as src, open(new_exe, "wb") as dst:
                dst.write(src.read())
        bat = os.path.join(tmp, "grid_update.bat")
        cur = sys.executable
        with open(bat, "w") as f:
            f.write("@echo off\r\n"
                    "timeout /t 2 /nobreak >nul\r\n"
                    f'move /y "{new_exe}" "{cur}"\r\n'
                    f'start "" "{cur}"\r\n'
                    'del "%~f0"\r\n')
        subprocess.Popen(["cmd", "/c", bat], creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        pygame.quit()
        sys.exit(0)

    while True:
        mx, my = pygame.mouse.get_pos()
        for e in pygame.event.get():
            if e.type == pygame.QUIT:
                pygame.quit()
                sys.exit(0)
            if e.type == pygame.MOUSEBUTTONDOWN and e.button == 1:
                if btn_update.collidepoint(e.pos):
                    try:
                        if do_update():
                            return          # unfrozen .py: website opened, carry on into the game
                    except SystemExit:
                        raise
                    except Exception as ex:
                        state["msg"], state["color"] = f"Update failed: {ex}", RED
                elif btn_site.collidepoint(e.pos):
                    webbrowser.open(UPDATE_SITE_URL)
        draw(mx, my)
        clock.tick(60)


def main():
    latest = _fetch_latest_version()                 # 5 s timeout; any failure returns None
    if latest and latest != GAME_VERSION:
        run_update_screen(latest)
    grid = GameGrid(width=MAP_SIZE, height=MAP_SIZE)
    renderer = GameRenderer(grid, tile_size=40)
    clock = pygame.time.Clock()
    running = True
    while running:
        running = renderer.handle_events(renderer.grid)
        renderer.grid.tick()
        renderer.update_autosave()
        renderer.render_frame()
        clock.tick(FPS)
    pygame.quit()
    sys.exit()


if __name__ == "__main__":
    main()q