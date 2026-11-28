"""ИИ мобов 1.2.0 (без зависимости от остальной игры, кроме настроек).

* Flock — коллективный разум преследователей. В комнате среди всех преследователей случайно
  выбирается один «талисман». Каждые полсекунды талисман узнаёт, где игрок, и строит короткий путь
  (поле расстояний в обход препятствий), которым пользуются все преследователи. Кроме того,
  преследователи не лезут гурьбой, а занимают места по кругу — окружают игрока, а затем сжимают кольцо.
* lead_point — упреждающий прицел турелей и рывков: цель сдвигается чуть вперёд по направлению
  движения игрока; если игрок стоит, прицел прямой (как раньше).
"""
import math
import random
from collections import deque

import pygame

from ..settings import ROOM_X, ROOM_Y, ROOM_W, ROOM_H

CELL = 16
COLS, ROWS = ROOM_W // CELL, ROOM_H // CELL
SENSE_TIME = 0.5       # как часто талисман узнаёт положение игрока
RING_RADIUS = 58.0     # радиус кольца окружения
SLOT_TOLERANCE = 24.0  # насколько близко к своему месту надо быть, чтобы считаться «на позиции»
READY_SHARE = 0.7      # какая доля стаи должна встать на места, чтобы начать сжатие кольца
SURROUND_MAX = 3.5     # дольше этого стая окружает, даже если кто-то застрял
SQUEEZE_TIME = 1.6     # сколько длится бросок на игрока
LIVE_SIGHT = 48.0      # ближе этого расстояния моб видит игрока сам, не дожидаясь талисмана

MOVE_EPS = 8.0         # медленнее этого игрок считается стоящим на месте
LEAD_FACTOR = 0.8      # «чуть вперёд»: берём долю точного упреждения
MAX_LEAD = 64.0        # и не дальше этого расстояния


# --------------------------------------------------------------------------- упреждение
def velocity_of(player):
    v = getattr(player, "cur_vel", None)
    return pygame.Vector2(v) if v is not None else pygame.Vector2()


def sample_velocity(player):
    """«Подсчёт»: в какую сторону идёт игрок. None — игрок стоит на месте."""
    v = velocity_of(player)
    return v if v.length() > MOVE_EPS else None


def lead_point(origin, target_pos, sampled_vel, proj_speed, factor=LEAD_FACTOR, max_lead=MAX_LEAD):
    """Точка, куда целиться. sampled_vel=None (игрок стоял) — просто положение игрока."""
    target = pygame.Vector2(target_pos)
    if sampled_vel is None:
        return target
    dist = (target - pygame.Vector2(origin)).length()
    lead = pygame.Vector2(sampled_vel) * (dist / max(proj_speed, 1.0)) * factor
    if lead.length() > max_lead:
        lead.scale_to_length(max_lead)
    return target + lead


# --------------------------------------------------------------------------- стая
def is_chaser(e):
    """Преследователь — обычный враг с поведением chase (боссы и мини-боссы думают сами)."""
    if e.dead or e.spawn_t > 0 or getattr(e, "is_boss", False) or getattr(e, "is_miniboss", False):
        return False
    if getattr(e, "frozen_t", 0.0) > 0:
        return False
    return type(e).__name__ == "Enemy" and e.data["behavior"] == "chase"


def _cell_of(pos):
    cx = int((pos.x - ROOM_X) // CELL)
    cy = int((pos.y - ROOM_Y) // CELL)
    return max(0, min(COLS - 1, cx)), max(0, min(ROWS - 1, cy))


def _center_of(cell):
    return pygame.Vector2(ROOM_X + cell[0] * CELL + CELL / 2, ROOM_Y + cell[1] * CELL + CELL / 2)


def segment_blocked(a, b, obstacles, pad=6):
    """Пересекает ли отрезок a-b какое-нибудь препятствие (с запасом на размер моба)."""
    for o in obstacles:
        if o.inflate(pad * 2, pad * 2).clipline((a.x, a.y), (b.x, b.y)):
            return True
    return False


class Flock:
    def __init__(self, rng=None):
        self.rng = rng or random
        self.talisman = None
        self.sense_t = 0.0
        self.target = None          # то, что талисман знает о положении игрока
        self.dist = None            # поле расстояний до игрока по клеткам
        self.blocked = set()
        self.members = []
        self.slots = {}             # id врага -> угол места в кольце
        self.mode, self.mode_t = "surround", 0.0
        self.senses = 0             # сколько раз талисман узнавал положение (для логов и тестов)
        self.on_event = None        # колбэк (текст) — для лога игры

    def _log(self, text):
        if self.on_event:
            self.on_event(text)

    # --- обновление: один раз за кадр ---
    def update(self, dt, room, player):
        members = [e for e in room.enemies if is_chaser(e)]
        self.members = members
        for e in members:
            e.talisman = False
            e.flock = self
        if not members:
            self.talisman = None
            return
        if self.talisman not in members:
            self.talisman = self.rng.choice(members)
            self.sense_t = 0.0
            self._log(f"flock talisman: {self.talisman.kind} ({len(members)} chasers)")
        self.talisman.talisman = True
        self.sense_t -= dt
        if self.sense_t <= 0:
            self.sense_t = SENSE_TIME
            self.sense(room, player)
        self._assign_slots()
        self._tick_mode(dt)

    def sense(self, room, player):
        """Талисман узнаёт положение игрока и сообщает всем кратчайший путь к нему."""
        self.target = pygame.Vector2(player.pos)
        self.senses += 1
        self._build_field(room)

    def _build_field(self, room):
        blocked = set()
        for cy in range(ROWS):
            for cx in range(COLS):
                rect = pygame.Rect(ROOM_X + cx * CELL, ROOM_Y + cy * CELL, CELL, CELL)
                if any(rect.colliderect(o.inflate(10, 10)) for o in room.obstacles):
                    blocked.add((cx, cy))
        self.blocked = blocked
        start = _cell_of(self.target)
        dist = {start: 0}
        queue = deque([start])
        while queue:
            cx, cy = queue.popleft()
            for dx, dy in ((1, 0), (-1, 0), (0, 1), (0, -1), (1, 1), (1, -1), (-1, 1), (-1, -1)):
                n = (cx + dx, cy + dy)
                if n in dist or not (0 <= n[0] < COLS and 0 <= n[1] < ROWS) or n in blocked:
                    continue
                if dx and dy and ((cx + dx, cy) in blocked or (cx, cy + dy) in blocked):
                    continue   # по диагонали сквозь угол не ходим
                dist[n] = dist[(cx, cy)] + (1.414 if dx and dy else 1.0)
                queue.append(n)
        self.dist = dist

    def _assign_slots(self):
        """Места по кругу: по порядку обхода вокруг игрока, чтобы мобы не пересекали друг другу путь."""
        if self.target is None:
            return
        n = len(self.members)
        if n < 2:
            self.slots = {}
            return
        order = sorted(self.members, key=lambda e: math.atan2(e.pos.y - self.target.y, e.pos.x - self.target.x))
        step = math.tau / n
        sx = sy = 0.0
        for k, e in enumerate(order):   # поворот кольца — среднее смещение, чтобы всем идти поближе
            diff = math.atan2(e.pos.y - self.target.y, e.pos.x - self.target.x) - k * step
            sx, sy = sx + math.cos(diff), sy + math.sin(diff)
        base = math.atan2(sy, sx)
        self.slots = {id(e): base + k * step for k, e in enumerate(order)}

    def _tick_mode(self, dt):
        self.mode_t += dt
        if self.mode == "surround":
            if self.target is None or len(self.members) < 2:
                self.mode_t = 0.0
                return
            ready = sum(1 for e in self.members if e.pos.distance_to(self._slot_point(e)) <= SLOT_TOLERANCE)
            if ready >= max(2, math.ceil(READY_SHARE * len(self.members))) or self.mode_t >= SURROUND_MAX:
                self.mode, self.mode_t = "squeeze", 0.0
                self._log("flock tightens the ring")
        elif self.mode_t >= SQUEEZE_TIME:
            self.mode, self.mode_t = "surround", 0.0

    def _slot_point(self, e):
        ang = self.slots.get(id(e))
        if ang is None or self.target is None:
            return pygame.Vector2(self.target) if self.target is not None else pygame.Vector2(e.pos)
        return self.target + pygame.Vector2(math.cos(ang), math.sin(ang)) * RING_RADIUS

    # --- управление отдельным мобом ---
    def goal_for(self, e, player):
        """Куда моб хочет прийти: на своё место в кольце или (при сжатии/в одиночку) прямо к игроку."""
        known = self.target if self.target is not None else pygame.Vector2(player.pos)
        if e.pos.distance_to(player.pos) < LIVE_SIGHT:
            known = pygame.Vector2(player.pos)
        if self.mode == "squeeze" or id(e) not in self.slots:
            return known
        return self._slot_point(e)

    def direction_for(self, e, player, obstacles):
        goal = self.goal_for(e, player)
        to_goal = goal - e.pos
        if to_goal.length_squared() < 1:
            return pygame.Vector2()
        if self.dist is None or not segment_blocked(e.pos, goal, obstacles):
            return to_goal.normalize()
        # стена на пути: идём по полю расстояний к игроку, которое раздал талисман
        here = _cell_of(e.pos)
        best, best_d = None, self.dist.get(here, math.inf)
        for dx, dy in ((1, 0), (-1, 0), (0, 1), (0, -1), (1, 1), (1, -1), (-1, 1), (-1, -1)):
            n = (here[0] + dx, here[1] + dy)
            d = self.dist.get(n)
            if d is not None and d < best_d:
                best, best_d = n, d
        if best is None:
            return to_goal.normalize()
        step = _center_of(best) - e.pos
        return step.normalize() if step.length_squared() > 0 else to_goal.normalize()


def update_flock(room, player, dt, rng=None, on_event=None):
    """Вызывается PlayState один раз за кадр до обновления врагов."""
    flock = getattr(room, "flock", None)
    if flock is None:
        flock = room.flock = Flock(rng)
        flock.on_event = on_event
    flock.update(dt, room, player)
    return flock
