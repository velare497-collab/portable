#!/usr/bin/env python3
"""Car Games 3D - Python / pygame версія.

Псевдо-3D аркадна гонка: збирай монети, об'їжджай бочки.
Запуск:  pip install pygame   ->   python car_game.py

Керування: A/D або ← → - кермо, ENTER - старт, ← → / C у меню - колір фургона,
           P - пауза, R - спочатку, M - звук, F11 - повний екран, ESC - меню/вихід.

Параметри для тестів: --autoplay[=dumb] --frames N --shot файл.png --seed N --start --lives N --paint N
"""
import math
import os
import random
import sys
import time

# Вшиті бібліотеки: якщо поруч є папка libs (pip install pygame --target libs), беремо pygame звідти.
_LIBS = os.path.join(os.path.dirname(os.path.abspath(__file__)), "libs")
if os.path.isdir(_LIBS) and _LIBS not in sys.path:
    sys.path.insert(0, _LIBS)

import pygame

W, H = 900, 600
DT = 1.0 / 60.0

HORIZON_Y = 255
CAM_K = 7.0
ROAD_HALF_PX = 520.0
Z_FAR = 140.0
PLAYER_Z = 2.0
LANE_X = (-0.70, -0.35, 0.0, 0.35, 0.70)
NUM_LANES = len(LANE_X)

PLAYER_MAX_X = 0.88
STEER_ACC = 9.5
STEER_DAMP = 5.0
CAR_HALF_W = 0.20
DRUM_HALF_W = 0.10
COIN_HALF_W = 0.13
HIT_Z = 1.0
START_LIVES = 3
MAX_LIVES = 5
NUM_FRAMES = 5
COIN_FRAMES = 8

PAINT_FILES = ("car_orange.png", "car_blue.png", "car_sand.png", "car_green.png")
PAINT_NAMES = ("Помаранчевий", "Синій", "Пісочний", "Зелений")
NUM_PAINTS = len(PAINT_FILES)
NUM_DRUMS = 4

MENU, PLAYING, PAUSED, GAMEOVER = range(4)

WHITE = (255, 255, 255)
GOLD = (255, 224, 90)


def clampf(v, lo, hi):
    return max(lo, min(hi, v))


def asset_dir():
    here = os.path.dirname(os.path.abspath(__file__))
    for base in (here, os.getcwd()):
        d = os.path.join(base, "assets")
        if os.path.exists(os.path.join(d, "car_orange.png")):
            return d
    raise SystemExit("Папку assets/ не знайдено. Поклади її поруч із car_game.py.")


def save_path():
    base = os.environ.get("APPDATA") or os.path.join(os.path.expanduser("~"), ".config")
    d = os.path.join(base, "CarGames3D")
    try:
        os.makedirs(d, exist_ok=True)
    except OSError:
        return "savegame.txt"
    return os.path.join(d, "savegame.txt")


class Entity:
    __slots__ = ("coin", "x", "z", "variant", "phase", "alive")

    def __init__(self, coin, x, z, variant=0, phase=0.0):
        self.coin = coin
        self.x = x
        self.z = z
        self.variant = variant
        self.phase = phase
        self.alive = True


class Game:
    def __init__(self, opt):
        self.opt = opt
        self.rng = random.Random(opt["seed"] if opt["seed"] else None)
        self.assets = asset_dir()
        self.save_file = save_path()

        pygame.init()
        self.audio_ok = False
        try:
            pygame.mixer.pre_init(44100, -16, 2, 1024)
            pygame.mixer.init()
            pygame.mixer.set_num_channels(8)
            pygame.mixer.set_reserved(1)
            self.audio_ok = True
        except pygame.error as e:
            print("Аудіо вимкнено:", e)

        try:
            pygame.display.set_icon(pygame.image.load(os.path.join(self.assets, "icon.png")))
        except (pygame.error, FileNotFoundError):
            pass
        try:
            self.screen = pygame.display.set_mode((W, H), pygame.SCALED | pygame.RESIZABLE)
        except pygame.error:
            self.screen = pygame.display.set_mode((W, H))
        pygame.display.set_caption("Car Games 3D")
        self.canvas = pygame.Surface((W, H)).convert()
        self.clock = pygame.time.Clock()

        self.load_assets()

        self.muted = False
        self.fullscreen = False
        self.cache = {}
        self.text_cache = {}
        self.overlay_cache = {}

        self.state = MENU
        self.entities = []
        self.trees = []
        self.particles = []
        self.x = self.vx = 0.0
        self.speed = 24.0
        self.dist = 0.0
        self.time = 0.0
        self.curvature = 0.0
        self.sky_scroll = 0.0
        self.next_spawn = 0.0
        self.next_tree = 0.0
        self.invuln = self.shake = self.flash = self.toast_t = 0.0
        self.toast = ""
        self.coins = 0
        self.best = 0
        self.lives = START_LIVES
        self.paint = 0
        self.frame = 0
        self.load_save()
        if opt["paint"] >= 0:
            self.paint = opt["paint"] % NUM_PAINTS

        # заготовка "димки" біля горизонту
        self.haze = pygame.Surface((W, 38), pygame.SRCALPHA)
        for i in range(0, 38, 2):
            k = 1.0 - i / 38.0
            self.haze.fill((205, 228, 246, int(150 * k)), (0, i, W, 2))

    # ------------------------------------------------------------------ ресурси
    def img(self, name, alpha=True):
        p = os.path.join(self.assets, name)
        s = pygame.image.load(p)
        return s.convert_alpha() if alpha else s.convert()

    def load_assets(self):
        self.cars = [self.img(f) for f in PAINT_FILES]
        self.glow = self.img("car_glow.png", alpha=False)
        self.shadow = self.img("shadow.png")
        self.coin_img = self.img("coin.png")
        self.sky = self.img("sky.png")
        self.tree = self.img("tree.png")
        self.tree_flip = pygame.transform.flip(self.tree, True, False)
        self.title = self.img("title.png")
        self.drums = [self.img("obstacle%d.png" % i) for i in range(NUM_DRUMS)]

        fdir = os.path.join(self.assets, "fonts")
        regular = os.path.join(fdir, "DejaVuSans.ttf")
        bold = os.path.join(fdir, "DejaVuSans-Bold.ttf")
        try:
            self.fonts = [pygame.font.Font(regular, 19), pygame.font.Font(bold, 26), pygame.font.Font(bold, 54)]
        except (pygame.error, FileNotFoundError):
            self.fonts = [pygame.font.SysFont("arial", 19), pygame.font.SysFont("arial", 26, bold=True),
                          pygame.font.SysFont("arial", 54, bold=True)]

        self.snd = {}
        if self.audio_ok:
            for n in ("coin", "hit", "gameover", "start", "engine"):
                try:
                    self.snd[n] = pygame.mixer.Sound(os.path.join(self.assets, "sounds", n + ".wav"))
                except (pygame.error, FileNotFoundError):
                    pass
            if "engine" in self.snd:
                self.snd["engine"].set_volume(0.2)
            self.engine_ch = pygame.mixer.Channel(0)

    def play(self, name):
        if self.audio_ok and name in self.snd:
            ch = pygame.mixer.find_channel()
            if ch:
                ch.play(self.snd[name])

    def set_mute(self, m):
        self.muted = m
        if not self.audio_ok:
            return
        for n, s in self.snd.items():
            s.set_volume(0.0 if m else (0.2 if n == "engine" else 1.0))

    def load_save(self):
        try:
            with open(self.save_file, encoding="utf8") as f:
                vals = f.read().split()
            self.best = max(0, int(vals[0]))
            self.paint = max(0, min(NUM_PAINTS - 1, int(vals[1])))
        except (OSError, ValueError, IndexError):
            pass

    def save_best(self):
        try:
            with open(self.save_file, "w", encoding="utf8") as f:
                f.write("%d\n%d\n" % (self.best, self.paint))
        except OSError:
            pass

    # ------------------------------------------------------------------ допоміжне
    def scaled(self, key, surf, w, h):
        w, h = max(1, int(round(w))), max(1, int(round(h)))
        k = (key, w, h)
        s = self.cache.get(k)
        if s is None:
            if len(self.cache) > 900:
                self.cache.clear()
            s = pygame.transform.smoothscale(surf, (w, h))
            self.cache[k] = s
        return s

    def frame_of(self, sheet, i, n):
        fw = sheet.get_width() // n
        return sheet.subsurface((i * fw, 0, fw, sheet.get_height()))

    def sprite(self, surf, key, img, cx, bottom, w, h, alpha=255):
        if w < 1.0 or h < 1.0:
            return
        s = self.scaled(key, img, w, h)
        s.set_alpha(alpha)
        surf.blit(s, (int(round(cx - s.get_width() * 0.5)), int(round(bottom - s.get_height()))))

    def fill_a(self, surf, x, y, w, h, r, g, b, a):
        k = (w, h, r, g, b, a)
        o = self.overlay_cache.get(k)
        if o is None:
            o = pygame.Surface((w, h), pygame.SRCALPHA)
            o.fill((r, g, b, a))
            self.overlay_cache[k] = o
        surf.blit(o, (x, y))

    def text(self, surf, s, x, y, font, color, align=0, alpha=255):
        if not s:
            return
        key = (font, s, color)
        t = self.text_cache.get(key)
        if t is None:
            if len(self.text_cache) > 300:
                self.text_cache.clear()
            t = (self.fonts[font].render(s, True, color), self.fonts[font].render(s, True, (0, 0, 0)))
            self.text_cache[key] = t
        main, shadow = t
        dx = x - main.get_width() // 2 if align == 1 else (x - main.get_width() if align == 2 else x)
        shadow.set_alpha(int(alpha * 0.65))
        surf.blit(shadow, (dx + 2, y + 2))
        main.set_alpha(alpha)
        surf.blit(main, (dx, y))

    def rand_int(self, lo, hi):
        return self.rng.randint(lo, hi)

    @property
    def level(self):
        return 1 + self.coins // 10

    @staticmethod
    def scale_at(z):
        return CAM_K / (z + CAM_K)

    def y_at(self, z):
        return HORIZON_Y + (H - HORIZON_Y) * self.scale_at(z)

    def curve_x(self, z):
        zc = min(z, Z_FAR)
        return self.curvature * 0.0128 * zc * zc

    def screen_x(self, road_x, z):
        return W * 0.5 + self.curve_x(z) + road_x * ROAD_HALF_PX * self.scale_at(z)

    # ------------------------------------------------------------------ логіка
    def update_curvature(self):
        t = self.time
        self.curvature = 0.8 * (0.9 * math.sin(t * 0.21) + 0.5 * math.sin(t * 0.07 + 1.3))

    def occupied(self, x, z, dz):
        return any(e.alive and abs(e.x - x) < 0.2 and abs(e.z - z) < dz for e in self.entities)

    def spawn_coin(self, lane, z):
        if self.occupied(LANE_X[lane], z, 3.0):
            return
        self.entities.append(Entity(True, LANE_X[lane], z, phase=self.rng.random() * 8.0))

    def spawn_drum(self, lane, z):
        e = Entity(False, LANE_X[lane], z, variant=self.rand_int(0, NUM_DRUMS - 1))
        self.entities = [o for o in self.entities
                         if not (o.coin and abs(o.x - e.x) < 0.2 and abs(o.z - z) < 3.0)]
        self.entities.append(e)

    def spawn_pattern(self, z0):
        r = self.rng.random()
        lane = self.rand_int(0, NUM_LANES - 1)
        if r < 0.55:
            for i in range(self.rand_int(3, 5)):
                self.spawn_coin(lane, z0 + i * 4.5)
        elif r < 0.90:
            self.spawn_drum(lane, z0)
        else:
            l = self.rand_int(0, NUM_LANES - 2)
            self.spawn_drum(l, z0)
            self.spawn_drum(l + 1, z0)

    def burst(self, x, y, color, n, power):
        for _ in range(n):
            a = self.rng.random() * 6.2831853
            v = power * (0.3 + self.rng.random())
            life = 0.45 + self.rng.random() * 0.4
            self.particles.append([x, y, math.cos(a) * v, math.sin(a) * v - power * 0.6,
                                   life, life, 3.0 + self.rng.random() * 4.0, color])

    def start_game(self):
        self.state = PLAYING
        self.entities = []
        self.trees = []
        self.particles = []
        self.coins = 0
        self.lives = self.opt["lives"]
        self.x = self.vx = 0.0
        self.speed = 24.0
        self.dist = 0.0
        self.invuln = self.shake = self.flash = self.toast_t = 0.0
        self.next_spawn = self.next_tree = 0.0
        z = 40.0
        while z < Z_FAR:
            self.spawn_pattern(z + self.rng.random() * 6.0)
            z += 22.0
        z = 6.0
        while z < Z_FAR:
            self.trees.append([1.45 + self.rng.random() * 0.9, z + self.rng.random() * 3.0, self.rng.random() < 0.5])
            self.trees.append([-(1.45 + self.rng.random() * 0.9), z + 4.0 + self.rng.random() * 3.0, self.rng.random() < 0.5])
            z += 9.0
        self.play("start")
        if self.audio_ok and "engine" in self.snd:
            self.engine_ch.play(self.snd["engine"], loops=-1)

    def end_game(self):
        self.state = GAMEOVER
        self.best = max(self.best, self.coins)
        self.save_best()
        if self.audio_ok:
            self.engine_ch.stop()
        self.play("gameover")

    def bot_steer(self, dumb):
        best_cost, best_x = 1e9, 0.0
        for lx in LANE_X:
            cost = abs(lx - self.x) * 3.0
            for e in self.entities:
                if not e.alive or e.z < 0.5 or e.z > 45.0 or abs(e.x - lx) > 0.2:
                    continue
                urgency = 60.0 / (e.z + 3.0)
                if not e.coin and not dumb:
                    cost += 40.0 * urgency
                if e.coin:
                    cost -= 4.0 * urgency
            if cost < best_cost:
                best_cost, best_x = cost, lx
        return clampf((best_x - self.x) * 7.0 - self.vx * 1.2, -1.0, 1.0)

    def step_world(self, steer):
        dt = DT
        self.time += dt
        self.update_curvature()
        target = min(62.0, 26.0 + 3.0 * (self.level - 1))
        self.speed += (target - self.speed) * min(1.0, dt * 1.5)
        self.dist += self.speed * dt
        self.sky_scroll += self.curvature * self.speed * 0.35 * dt

        drift = -self.curvature * 0.9 * (self.speed / 30.0)
        self.vx += (steer * STEER_ACC - STEER_DAMP * self.vx + drift) * dt
        self.x += self.vx * dt
        if self.x > PLAYER_MAX_X:
            self.x, self.vx = PLAYER_MAX_X, self.vx * -0.3
        if self.x < -PLAYER_MAX_X:
            self.x, self.vx = -PLAYER_MAX_X, self.vx * -0.3

        self.invuln = max(0.0, self.invuln - dt)
        self.shake = max(0.0, self.shake - dt)
        self.flash = max(0.0, self.flash - dt)
        self.toast_t = max(0.0, self.toast_t - dt)

        for e in self.entities:
            if not e.alive:
                continue
            e.z -= self.speed * dt
            if e.z < -2.0:
                e.alive = False
                continue
            half = COIN_HALF_W if e.coin else DRUM_HALF_W
            if abs(e.z - PLAYER_Z) >= HIT_Z or abs(e.x - self.x) >= CAR_HALF_W + half:
                continue
            sx = self.screen_x(e.x, e.z)
            sy = self.y_at(e.z) - 40.0
            if e.coin:
                e.alive = False
                self.coins += 1
                self.best = max(self.best, self.coins)
                self.burst(sx, sy, (255, 215, 40), 12, 150.0)
                self.play("coin")
                if self.coins % 25 == 0 and self.lives < MAX_LIVES:
                    self.lives += 1
                    self.toast, self.toast_t = "+1 життя!", 1.8
                elif self.coins % 10 == 0:
                    self.toast, self.toast_t = "Рівень %d!" % self.level, 1.5
            elif self.invuln <= 0.0:
                e.alive = False
                self.lives -= 1
                self.invuln, self.shake, self.flash = 1.5, 0.35, 0.6
                self.burst(sx, sy, (170, 170, 170), 22, 260.0)
                self.burst(sx, sy, (255, 140, 30), 10, 200.0)
                self.play("hit")
                if self.lives <= 0:
                    self.end_game()
                    break
        self.entities = [e for e in self.entities if e.alive]

        self.next_spawn -= self.speed * dt
        if self.next_spawn <= 0.0:
            self.spawn_pattern(Z_FAR)
            gap = max(self.speed * 0.5, 24.0 - 1.6 * (self.level - 1))
            self.next_spawn += gap * (0.85 + 0.3 * self.rng.random())

        for t in self.trees:
            t[1] -= self.speed * dt
        self.trees = [t for t in self.trees if t[1] >= -3.0]
        self.next_tree -= self.speed * dt
        while self.next_tree <= 0.0:
            side = -1.0 if self.rng.random() < 0.5 else 1.0
            self.trees.append([side * (1.45 + self.rng.random() * 0.9), Z_FAR, self.rng.random() < 0.5])
            self.next_tree += 3.0 + self.rng.random() * 6.0

    def update(self):
        self.frame += 1
        for p in self.particles:
            p[4] -= DT
            p[0] += p[2] * DT
            p[1] += p[3] * DT
            p[3] += 520.0 * DT
        self.particles = [p for p in self.particles if p[4] > 0]

        if self.state == MENU:
            self.time += DT
            self.update_curvature()
            self.dist += 16.0 * DT
            self.sky_scroll += self.curvature * 6.0 * DT
        elif self.state == PLAYING:
            steer = 0.0
            if self.opt["autoplay"]:
                steer = self.bot_steer(self.opt["dumb"])
            else:
                ks = pygame.key.get_pressed()
                if ks[pygame.K_LEFT] or ks[pygame.K_a]:
                    steer -= 1.0
                if ks[pygame.K_RIGHT] or ks[pygame.K_d]:
                    steer += 1.0
            self.step_world(steer)
        elif self.state == GAMEOVER:
            self.time += DT
            self.speed *= 0.97
            self.dist += self.speed * DT
            self.vx *= 0.9
            self.shake = max(0.0, self.shake - DT)
            self.flash = max(0.0, self.flash - DT)
            self.update_curvature()
            for e in self.entities:
                e.z -= self.speed * DT
            for t in self.trees:
                t[1] -= self.speed * DT

    def on_key(self, key):
        """Повертає False, якщо треба вийти."""
        if key == pygame.K_ESCAPE:
            if self.state == MENU:
                return False
            if self.state in (PLAYING, PAUSED):
                self.best = max(self.best, self.coins)
                self.save_best()
            if self.audio_ok:
                self.engine_ch.stop()
            self.state = MENU
            self.speed = 24.0
            self.entities, self.trees = [], []
        elif key in (pygame.K_RETURN, pygame.K_KP_ENTER, pygame.K_SPACE):
            if self.state in (MENU, GAMEOVER):
                self.start_game()
        elif key == pygame.K_r:
            if self.state in (GAMEOVER, PAUSED):
                self.start_game()
        elif key == pygame.K_p:
            if self.state == PLAYING:
                self.state = PAUSED
                if self.audio_ok:
                    self.engine_ch.pause()
            elif self.state == PAUSED:
                self.state = PLAYING
                if self.audio_ok:
                    self.engine_ch.unpause()
        elif key == pygame.K_m:
            self.set_mute(not self.muted)
        elif key == pygame.K_F11:
            pygame.display.toggle_fullscreen()
        elif self.state == MENU and key in (pygame.K_c, pygame.K_RIGHT, pygame.K_d):
            self.paint = (self.paint + 1) % NUM_PAINTS
            self.save_best()
        elif self.state == MENU and key in (pygame.K_LEFT, pygame.K_a):
            self.paint = (self.paint + NUM_PAINTS - 1) % NUM_PAINTS
            self.save_best()
        return True

    # ------------------------------------------------------------------ малювання
    def draw_sky(self, s):
        s.fill((110, 170, 230), (0, 0, W, HORIZON_Y + 10))
        w = self.sky.get_width()
        off = self.sky_scroll % w
        y = HORIZON_Y - self.sky.get_height() + 14
        for i in (-1, 0, 1):
            x = int(round(-off + i * w))
            if x + w < -10 or x > W + 10:
                continue
            s.blit(self.sky, (x, y))

    def draw_road(self, s):
        top = HORIZON_Y
        span = float(H - top)
        s.fill((49, 134, 57), (0, top, W, H - top))
        band = 6.0
        fill = s.fill
        for y in range(top, H, 2):
            sc = (y + 1 - top) / span
            if sc < 0.004:
                continue
            z = CAM_K / sc - CAM_K
            cx = W * 0.5 + self.curve_x(z)
            rw = ROAD_HALF_PX * sc
            bands = span * CAM_K / ((z + CAM_K) * (z + CAM_K)) * band > 3.0
            ph = int(math.floor((z + self.dist) / band)) & 1

            if bands:
                fill((44, 124, 52) if ph else (54, 142, 62), (0, y, W, 2))
                rumble = (205, 45, 45) if ph else (236, 236, 236)
            else:
                rumble = (220, 140, 140)
            rb = max(1, int(rw * 0.09 + 0.5))
            fill(rumble, (int(cx - rw) - rb, y, rb, 2))
            fill(rumble, (int(cx + rw), y, rb, 2))
            fill((78, 78, 84) if (bands and ph) else (85, 85, 91), (int(cx - rw), y, max(1, int(rw * 2.0)), 2))

            if bands and (int(math.floor((z + self.dist) / 4.0)) & 1) == 0:
                lw = max(1, int(rw * 0.022))
                for bx in (-0.525, -0.175, 0.175, 0.525):
                    fill((235, 235, 235), (int(cx + bx * rw - lw * 0.5), y, lw, 2))
        s.blit(self.haze, (0, top - 8))

    def draw_car(self, s, w_px, cx, bottom, menu_preview):
        sheet = self.cars[self.paint]
        fw = sheet.get_width() // NUM_FRAMES
        h_px = w_px * sheet.get_height() / fw
        vmax = STEER_ACC / STEER_DAMP
        steer = 0.0 if menu_preview else clampf(self.vx / vmax, -1.0, 1.0)
        frame = max(0, min(NUM_FRAMES - 1, int(round(steer * 2.0)) + 2))
        bob = 0.0 if menu_preview else math.sin(self.time * 23.0) * 0.8 * (self.speed / 40.0)

        self.sprite(s, "shadow", self.shadow, cx, bottom + h_px * 0.07, w_px * 1.1,
                    w_px * 1.1 * self.shadow.get_height() / self.shadow.get_width(), 200)
        if not menu_preview and self.invuln > 0.0 and (int(self.invuln * 12.0) & 1):
            return
        self.sprite(s, ("car", self.paint, frame), self.frame_of(sheet, frame, NUM_FRAMES), cx, bottom + bob, w_px, h_px)

        # світіння задніх ліхтарів (адитивне)
        k = clampf(0.55 + self.flash * 2.0, 0.0, 1.0)
        lvl = int(k * 8) * 32 if k < 1.0 else 255
        gw, gh = int(round(w_px)), int(round(h_px))
        gk = ("glow", frame, gw, gh, lvl)
        g = self.cache.get(gk)
        if g is None:
            g = pygame.transform.smoothscale(self.frame_of(self.glow, frame, NUM_FRAMES), (gw, gh))
            g.fill((lvl, lvl, lvl), special_flags=pygame.BLEND_RGB_MULT)
            self.cache[gk] = g
        s.blit(g, (int(round(cx - gw * 0.5)), int(round(bottom + bob - gh))), special_flags=pygame.BLEND_RGB_ADD)

    def draw_world(self, s):
        items = [(t[1], 0, t) for t in self.trees]
        items += [(e.z, 1 if e.coin else 2, e) for e in self.entities]
        items.sort(key=lambda it: -it[0])

        car_drawn = False
        car_w = 0.46 * ROAD_HALF_PX * self.scale_at(PLAYER_Z)

        def draw_player():
            self.draw_car(s, car_w, self.screen_x(self.x, PLAYER_Z), self.y_at(PLAYER_Z) + 10.0, False)

        for z, typ, o in items:
            if not car_drawn and z < PLAYER_Z and self.state != MENU:
                draw_player()
                car_drawn = True
            if z < 0.15:
                continue
            sc = self.scale_at(z)
            gy = self.y_at(z)
            fade = 255 if z <= 105.0 else int(255.0 * clampf((Z_FAR - z) / 35.0, 0.0, 1.0))
            if typ == 0:
                cx0 = self.screen_x(o[0], z)
                w = 0.42 * ROAD_HALF_PX * sc
                self.sprite(s, ("tree", o[2]), self.tree_flip if o[2] else self.tree, cx0, gy, w, w * 2.0, fade)
            elif typ == 1:
                cx0 = self.screen_x(o.x, z)
                f = int(self.time * 10.0 + o.phase) % COIN_FRAMES
                w = 0.26 * ROAD_HALF_PX * sc
                self.sprite(s, ("coin", f), self.frame_of(self.coin_img, f, COIN_FRAMES), cx0, gy - w * 0.12, w, w, fade)
            else:
                cx0 = self.screen_x(o.x, z)
                w = 0.26 * ROAD_HALF_PX * sc
                d = self.drums[o.variant]
                self.sprite(s, "shadow", self.shadow, cx0, gy + w * 0.08, w * 0.95, w * 0.30, int(fade * 0.7))
                self.sprite(s, ("drum", o.variant), d, cx0, gy + w * 0.06, w, w * d.get_height() / d.get_width(), fade)
        if not car_drawn and self.state != MENU:
            draw_player()

    def draw_particles(self, s):
        for x, y, _, _, life, maxlife, size, col in self.particles:
            k = clampf(life / maxlife, 0.0, 1.0)
            sz = max(1, int(size * k + 1.0))
            s.fill(col, (int(x - sz * 0.5), int(y - sz * 0.5), sz, sz))

    def draw_hud(self, s):
        self.fill_a(s, 10, 10, 262, 96, 0, 0, 0, 120)
        self.text(s, "Монети: %d" % self.coins, 22, 14, 1, GOLD)
        self.text(s, "Рекорд: %d" % self.best, 22, 50, 0, WHITE)
        self.text(s, "Рівень %d  ·  %d км/год" % (self.level, int(round(self.speed * 3.5))), 22, 74, 0, (200, 230, 255))

        sheet = self.cars[self.paint]
        fw = sheet.get_width() // NUM_FRAMES
        iw = 50.0
        ih = iw * sheet.get_height() / fw
        icon = self.frame_of(sheet, 2, NUM_FRAMES)
        for i in range(MAX_LIVES):
            if i >= max(START_LIVES, self.lives) and i >= self.lives:
                continue
            cx = W - 36.0 - i * 56.0
            if i < self.lives:
                self.sprite(s, ("icon", self.paint), icon, cx, 12.0 + ih, iw, ih, 255)
            else:
                k = ("icondim", self.paint)
                if k not in self.cache:
                    d = self.scaled(("icon", self.paint), icon, iw, ih).copy()
                    d.fill((0, 0, 0), special_flags=pygame.BLEND_RGB_MULT)
                    self.cache[k] = d
                d = self.cache[k]
                d.set_alpha(90)
                s.blit(d, (int(round(cx - d.get_width() * 0.5)), int(round(12.0 + ih - d.get_height()))))
        if self.toast_t > 0.0:
            self.text(s, self.toast, W // 2, 120, 1, WHITE, 1, int(255 * clampf(self.toast_t * 2.0, 0.0, 1.0)))

    def draw_menu(self, s):
        self.fill_a(s, 0, 0, W, H, 6, 14, 30, 150)
        s.blit(self.scaled("title", self.title, 410, 410), (26, 100))
        self.fill_a(s, 480, 120, 390, 340, 0, 0, 0, 110)
        sheet = self.cars[self.paint]
        fw = sheet.get_width() // NUM_FRAMES
        self.draw_car(s, fw * 0.92, 675.0, 360.0, True)
        self.text(s, "◄", 505, 400, 2, WHITE)
        self.text(s, "►", 845, 400, 2, WHITE, 2)
        self.text(s, PAINT_NAMES[self.paint], 675, 407, 1, (255, 210, 80), 1)
        self.text(s, "Колір фургона: ← → або C", 675, 440, 0, (210, 220, 235), 1)
        self.text(s, "CAR GAMES 3D", W // 2, 18, 2, WHITE, 1)
        pulse = int(170 + 85 * math.sin(self.time * 4.0))
        self.text(s, "Натисни ENTER, щоб почати", W // 2, 520, 1, WHITE, 1, pulse)
        self.text(s, "Збирай монети, об'їжджай бочки · A/D або ← → кермо · P пауза · M звук · F11 екран",
                  W // 2, 562, 0, (200, 215, 235), 1)
        self.text(s, "Рекорд: %d" % self.best, 26, 520, 1, GOLD)

    def draw_pause_or_over(self, s):
        self.fill_a(s, 0, 0, W, H, 0, 0, 0, 130)
        self.fill_a(s, 220, 170, 460, 230, 10, 18, 34, 220)
        if self.state == PAUSED:
            self.text(s, "ПАУЗА", W // 2, 200, 2, WHITE, 1)
            self.text(s, "P - продовжити · R - спочатку · ESC - меню", W // 2, 320, 0, (210, 225, 240), 1)
        else:
            self.text(s, "Гру закінчено", W // 2, 195, 2, (255, 120, 100), 1)
            self.text(s, "Монет зібрано: %d" % self.coins, W // 2, 290, 1, GOLD, 1)
            self.text(s, "Рекорд: %d" % self.best, W // 2, 326, 0, WHITE, 1)
            self.text(s, "R або ENTER - ще раз · ESC - меню", W // 2, 358, 0, (210, 225, 240), 1)

    def render(self):
        c = self.canvas
        self.draw_sky(c)
        self.draw_road(c)
        self.draw_world(c)
        self.draw_particles(c)

        ox = oy = 0
        if self.shake > 0.0:
            a = self.shake * 22.0
            ox = int(round(math.sin(self.time * 90.0) * a))
            oy = int(round(math.cos(self.time * 77.0) * a * 0.6))
        scr = self.screen
        if ox or oy:
            scr.fill((12, 20, 12))
        scr.blit(c, (ox, oy))

        if self.state == MENU:
            self.draw_menu(scr)
        else:
            self.draw_hud(scr)
            if self.state in (PAUSED, GAMEOVER):
                self.draw_pause_or_over(scr)
        pygame.display.flip()

    # ------------------------------------------------------------------ головний цикл
    def run(self):
        opt = self.opt
        running = True
        acc = 0.0
        frames = 0
        last = time.perf_counter()
        if opt["autoplay"] or opt["start"]:
            self.start_game()
        while running:
            for e in pygame.event.get():
                if e.type == pygame.QUIT:
                    running = False
                elif e.type == pygame.KEYDOWN:
                    if not self.on_key(e.key):
                        running = False
            now = time.perf_counter()
            dt = min(0.25, now - last)
            last = now
            if opt["frames"] > 0:
                self.update()
            else:
                acc += dt
                steps = 0
                while acc >= DT and steps < 5:
                    self.update()
                    acc -= DT
                    steps += 1
                if steps == 5:
                    acc = 0.0
            frames += 1
            self.render()
            if opt["frames"] > 0 and frames >= opt["frames"]:
                if opt["shot"]:
                    pygame.image.save(self.screen, opt["shot"])
                running = False
            if opt["frames"] == 0:
                self.clock.tick(60)
            if opt["autoplay"] and self.state == GAMEOVER and opt["frames"] == 0:
                self.start_game()
        self.best = max(self.best, self.coins)
        self.save_best()
        pygame.quit()


def parse_args(argv):
    opt = dict(autoplay=False, dumb=False, start=False, frames=0, seed=0, lives=START_LIVES, paint=-1, shot="")
    i = 1
    while i < len(argv):
        a = argv[i]
        nxt = argv[i + 1] if i + 1 < len(argv) else None
        if a == "--autoplay":
            opt["autoplay"] = True
        elif a == "--autoplay=dumb":
            opt["autoplay"] = opt["dumb"] = True
        elif a == "--start":
            opt["start"] = True
        elif a in ("--frames", "--seed", "--lives", "--paint") and nxt is not None:
            opt[a[2:]] = int(nxt)
            i += 1
        elif a == "--shot" and nxt is not None:
            opt["shot"] = nxt
            i += 1
        else:
            print(__doc__)
            raise SystemExit(0 if a in ("-h", "--help") else 2)
        i += 1
    return opt


if __name__ == "__main__":
    Game(parse_args(sys.argv)).run()
