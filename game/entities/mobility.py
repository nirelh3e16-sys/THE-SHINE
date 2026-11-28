"""Подвижность боссов 1.2.0 «как у Шайна»: держат дистанцию и кружат, уворачиваются от снарядов,
делают рывки (по логике упреждающего прицела турелей) и прыгают на игрока, приземляясь на метку.

Миксин ставится ПЕРЕД Enemy:  class Chaos(Evasive, Enemy).  Босс сам решает, когда начать рывок или прыжок
(состояния "dive_up"/"dive_air" ведёт leap_step), а при приземлении вызывается его собственный _land().
"""
import math
import random

import pygame

from . import ai

LEAP_RISE = 46.0          # на сколько пикселей взлетает босс
LEAP_UP_TIME = 0.55
LEAP_AIR_TIME = 1.0
LEAP_LOCK = 0.45          # за столько секунд до приземления метка перестаёт следовать за игроком
DODGE_SPEED = 330.0
DODGE_TIME = 0.22
CHARGE_SPEED = 235.0
CHARGE_LOCK = 0.35        # за столько секунд до рывка направление фиксируется


class Evasive:
    def init_mobility(self, speed=80.0):
        self.airborne = False
        self.rise = 0.0
        self.target = pygame.Vector2()
        self.dodge_t = self.dodge_cd = self.flip_cd = self.corner_t = 0.0
        self.dodge_vec = pygame.Vector2()
        self.circle_dir = random.choice((-1, 1))
        self.cornered = False
        self.mob_speed = speed

    # --- уязвимость: в воздухе неуязвим и безопасен ---
    @property
    def harmful(self):
        return self.spawn_t <= 0 and not self.dead and not self.airborne

    def take_damage(self, dmg, direction=None, knockback=0.0):
        if self.airborne:
            return False
        return super().take_damage(dmg, direction, knockback)

    # --- каждый кадр ---
    def mobility_tick(self, dt):
        self.dodge_cd = max(0.0, self.dodge_cd - dt)
        self.flip_cd = max(0.0, self.flip_cd - dt)
        if self.dodge_t > 0:   # короткий рывок в сторону от летящего снаряда
            self.dodge_t -= dt
            self.pos += self.dodge_vec * DODGE_SPEED * dt

    def wander(self, dt, d, dist, near=210.0, far=300.0, speed=None):
        """Держит дистанцию: отступает, если игрок близко, подтягивается, если далеко, иначе кружит."""
        speed = self.mob_speed if speed is None else speed
        perp = pygame.Vector2(-d.y, d.x) * self.circle_dir
        if dist < near:
            desired = -d * 0.85 + perp * 0.45
        elif dist > far:
            desired = d * 0.6
        else:
            desired = perp * 0.5
        self.pos += desired * speed * dt

    def corner_tick(self, dt):
        """Загнали в угол: меняем направление кружения, а через секунду просим прыжок. True — пора прыгать."""
        if not self.cornered:
            self.corner_t = max(0.0, self.corner_t - dt)
            return False
        self.corner_t += dt
        if self.corner_t > 0.35 and self.flip_cd <= 0:
            self.circle_dir, self.flip_cd = -self.circle_dir, 0.8
        if self.corner_t > 1.0:
            self.corner_t = 0.0
            return True
        return False

    def try_dodge(self, room, chance=0.45):
        """Иногда уворачивается от снаряда игрока, летящего прямо в него."""
        if self.dodge_cd > 0 or self.dodge_t > 0:
            return False
        for pr in getattr(room, "player_shots", ()):
            if pr.dead or pr.kind == "swing" or getattr(pr, "_mob_seen_by", None) is self:
                continue
            speed = pr.vel.length()
            rel = self.pos - pr.pos
            if speed <= 0 or rel.length() > 150:
                continue
            fwd = pr.vel / speed
            if rel.dot(fwd) <= 0:
                continue
            perp = pygame.Vector2(-fwd.y, fwd.x)
            lateral = rel.dot(perp)
            if abs(lateral) > self.radius + pr.radius + 6:
                continue
            pr._mob_seen_by = self            # решение принимается один раз для каждого снаряда
            if random.random() < chance:
                self.dodge_vec = perp * (1 if lateral >= 0 else -1)
                self.dodge_t = DODGE_TIME
                self.dodge_cd = random.uniform(1.6, 2.8)
                return True
        return False

    # --- рывок: направление по логике турелей ---
    def charge_aim(self, player, fallback, speed=CHARGE_SPEED):
        """Вектор рывка: чуть вперёд по ходу игрока (стоит — прямо на него)."""
        point = ai.lead_point(self.pos, player.pos, ai.sample_velocity(player), speed)
        aim = point - self.pos
        return aim.normalize() if aim.length_squared() > 0 else pygame.Vector2(fallback)

    # --- прыжок на игрока ---
    def start_leap(self, player):
        self.airborne = True
        self.target = pygame.Vector2(player.pos)
        self.state, self.timer = "dive_up", LEAP_UP_TIME

    def leap_step(self, dt, player):
        """Продвигает прыжок. True — босс должен приземлиться прямо сейчас (вызовите _land)."""
        if self.state == "dive_up":
            self.rise = min(LEAP_RISE, self.rise + 130 * dt)
            self.target = pygame.Vector2(player.pos)
            if self.timer <= 0:
                self.state, self.timer = "dive_air", LEAP_AIR_TIME
        elif self.state == "dive_air":
            if self.timer > LEAP_LOCK:   # метка следует за игроком, в конце фиксируется
                self.target = pygame.Vector2(player.pos)
            if self.timer <= 0:
                return True
        return False

    def touch_down(self):
        self.pos = pygame.Vector2(self.target)
        self.airborne, self.rise = False, 0.0

    def cancel_leap(self):
        self.airborne, self.rise = False, 0.0

    def draw_leap_marker(self, surf, off, blink):
        """Тень под боссом и метка приземления (последние 0.45 с — красная и неподвижная)."""
        if not self.airborne:
            return
        shadow = pygame.Rect(0, 0, 38, 12)
        shadow.center = (int(self.pos.x + off.x), int(self.pos.y + off.y) + int(self.radius))
        pygame.draw.ellipse(surf, (20, 10, 30), shadow)
        locked = self.state == "dive_air" and self.timer <= LEAP_LOCK
        mx, my = int(self.target.x + off.x), int(self.target.y + off.y)
        if locked or blink:
            pygame.draw.circle(surf, (255, 60, 60) if locked else (255, 200, 80), (mx, my), 42, 3 if locked else 1)

    def draw_dodge_trail(self, surf, img, cx, cy):
        if self.dodge_t > 0:
            ghost = img.copy()
            ghost.set_alpha(110)
            surf.blit(ghost, ghost.get_rect(center=(cx - int(self.dodge_vec.x * 14), cy - int(self.dodge_vec.y * 14))))
