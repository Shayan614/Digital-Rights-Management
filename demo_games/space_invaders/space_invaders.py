# /// script
# requires-python = ">=3.12"
# dependencies = ["pygame==2.6.1"]
# ///
"""Orbital Defense, a compact arcade formation shooter."""

from dataclasses import dataclass
from math import cos, pi, sin

import pygame

TITLE = "Space Invaders: Orbital Defense"
WIDTH, HEIGHT = 432, 544
HUD = 64
SHIP_Y = 477
BREACH_LINE = 432
TURQUOISE = "#62F3DD"
AMBER = "#FFD17C"
VIOLET = "#B89AFE"
PINK = "#FF759F"
INK = "#071120"
TEXT = "#F0F6FF"
MUTED = "#9BABC7"
ROW_COLORS = (AMBER, PINK, VIOLET, TURQUOISE)
STARS = tuple(((i * 137 + 23) % WIDTH, (i * 83 + 17) % HEIGHT, 1 + i % 3) for i in range(56))


@dataclass
class Drone:
    row: int
    column: int
    box: pygame.Rect


@dataclass
class Shot:
    x: float
    y: float
    vx: float
    vy: float
    friendly: bool

    @property
    def box(self):
        return pygame.Rect(round(self.x) - 2, round(self.y) - 5, 4, 10)


@dataclass
class Spark:
    x: float
    y: float
    vx: float
    vy: float
    color: str
    life: float


class Game:
    def __init__(self):
        self.best = 0
        self.reset()
        self.mode = "ready"

    def reset(self):
        self.mode = "playing"
        self.wave = 1
        self.score = 0
        self.lives = 3
        self.ship = pygame.Rect(0, 0, 30, 19)
        self.ship.midbottom = (WIDTH // 2, SHIP_Y)
        self.ship_x = float(self.ship.centerx)
        self.recharge = 0.0
        self.immunity = 0.0
        self.sparks = []
        self.start_wave()

    def start_wave(self):
        self.drones = [
            Drone(row, column, pygame.Rect(39 + column * 46, 111 + row * 36, 27, 19))
            for row in range(4) for column in range(8)
        ]
        self.shots = []
        self.fleet_x = 0.0
        self.fleet_y = 0
        self.direction = 1
        self.enemy_timer = 1.4
        self.volley = 0
        self.intermission = 0.0

    def hit(self, location, color):
        x, y = location
        self.sparks.extend(
            Spark(x, y, cos(i * pi / 5) * (38 + i * 4), sin(i * pi / 5) * (38 + i * 4),
                  color, 0.35 + i * 0.02)
            for i in range(10)
        )

    def move_fleet(self, dt):
        speed = 43 + min(self.wave * 9, 100) + (32 - len(self.drones)) * 2.2
        next_x = self.fleet_x + self.direction * speed * dt
        left = min(drone.box.left for drone in self.drones)
        right = max(drone.box.right for drone in self.drones)
        settled_x = max(20 - left, min(WIDTH - 20 - right, next_x))
        if settled_x != next_x:
            self.direction *= -1
            self.fleet_y += 13
        self.fleet_x = settled_x

    def enemy_shot(self):
        front = {}
        for drone in self.drones:
            front[drone.column] = drone
        remain = list(front.values())
        origin = self.drone_box(remain[self.volley % len(remain)])
        drift = (self.ship.centerx - origin.centerx) * 0.26 if self.volley % 3 == 2 else 0
        self.shots.append(Shot(origin.centerx, origin.bottom + 8, drift,
                               151 + min(self.wave * 13, 100), False))
        self.volley += 1

    def drone_box(self, drone):
        return drone.box.move(round(self.fleet_x), self.fleet_y)

    def update(self, dt, movement, fire):
        for spark in self.sparks:
            spark.x += spark.vx * dt
            spark.y += spark.vy * dt
            spark.life -= dt
        self.sparks = [spark for spark in self.sparks if spark.life > 0]
        if self.mode != "playing":
            return

        self.ship_x = max(30, min(WIDTH - 30, self.ship_x + movement * 275 * dt))
        self.ship.centerx = round(self.ship_x)
        self.immunity = max(0, self.immunity - dt)
        self.recharge = max(0, self.recharge - dt)

        if not self.drones:
            self.intermission += dt
            if self.intermission >= 1.05:
                self.wave += 1
                self.start_wave()
            return

        if fire and self.recharge == 0:
            self.shots.append(Shot(self.ship.centerx, self.ship.top - 6, 0, -385, True))
            self.recharge = 0.19

        self.move_fleet(dt)
        self.enemy_timer -= dt
        if self.enemy_timer <= 0:
            self.enemy_shot()
            self.enemy_timer = max(0.38, 1.14 - self.wave * 0.09 - (32 - len(self.drones)) * 0.009)

        active = []
        for shot in self.shots:
            shot.x += shot.vx * dt
            shot.y += shot.vy * dt
            if not HUD < shot.y < SHIP_Y + 14 or not 0 < shot.x < WIDTH:
                continue

            if shot.friendly:
                struck = next((drone for drone in reversed(self.drones)
                               if self.drone_box(drone).colliderect(shot.box)), None)
                if struck:
                    self.hit(self.drone_box(struck).center, ROW_COLORS[struck.row])
                    self.score += (4 - struck.row) * 20
                    self.best = max(self.score, self.best)
                    self.drones.remove(struck)
                    continue
            elif self.ship.colliderect(shot.box):
                if self.immunity == 0:
                    self.lives -= 1
                    self.immunity = 1.1
                    self.hit(self.ship.center, TURQUOISE)
                continue
            active.append(shot)
        self.shots = active

        if self.lives == 0 or any(self.drone_box(drone).bottom >= BREACH_LINE for drone in self.drones):
            self.mode = "lost"


class Screen:
    def __init__(self, window):
        self.window = window
        self.frame = pygame.Surface((WIDTH, HEIGHT))
        self.font = pygame.font.Font(None, 19)
        self.small = pygame.font.Font(None, 15)
        self.heading = pygame.font.Font(None, 57)
        self.score_font = pygame.font.Font(None, 29)
        self.sky = pygame.Surface((WIDTH, HEIGHT))
        for y in range(HEIGHT):
            pygame.draw.line(self.sky, (7 + y // 90, 14 + y // 46, 31 + y // 29), (0, y), (WIDTH, y))
        for x in range(-WIDTH, WIDTH * 2, 45):
            pygame.draw.line(self.sky, "#263054", (WIDTH // 2 + (x - WIDTH // 2) // 4, 395),
                             (x, 500))
        for y in (407, 424, 444, 470, 499):
            pygame.draw.line(self.sky, "#263054", (0, y), (WIDTH, y))

    def text(self, value, position, color=TEXT, font=None, center=False):
        label = (font or self.font).render(value, True, color)
        rect = label.get_rect(center=position) if center else label.get_rect(topleft=position)
        self.frame.blit(label, rect)

    def drone(self, box, row):
        x, y = box.topleft
        color = ROW_COLORS[row]
        flank = 4 if row % 2 else 1
        pygame.draw.polygon(self.frame, color, [
            (x + 7, y + 2), (x + 20, y + 2), (x + 23, y + 6), (x + 26 - flank, y + 7),
            (x + 27, y + 15), (x + 20, y + 15), (x + 17, y + 18), (x + 10, y + 18),
            (x + 7, y + 15), (x, y + 15), (x + flank, y + 7), (x + 4, y + 6),
        ])
        pygame.draw.rect(self.frame, INK, (x + 7, y + 7, 13, 6))
        for eye in (9, 16):
            pygame.draw.rect(self.frame, TEXT, (x + eye, y + 9, 2, 2))

    def ship(self, center, flame):
        x, y = center
        pygame.draw.polygon(self.frame, "#55419C", [
            (x - 6, y + 4), (x, y + 12 + flame), (x + 6, y + 4),
        ])
        pygame.draw.polygon(self.frame, TURQUOISE, [
            (x, y - 10), (x + 5, y - 3), (x + 15, y + 5), (x + 15, y + 8),
            (x + 6, y + 5), (x, y + 8), (x - 6, y + 5), (x - 15, y + 8),
            (x - 15, y + 5), (x - 5, y - 3),
        ])
        pygame.draw.polygon(self.frame, TEXT, [(x, y - 5), (x - 2, y + 2), (x + 2, y + 2)])

    def overlay(self, game):
        box = pygame.Rect(45, 174, 342, 190)
        pygame.draw.rect(self.frame, "#080E20", box, border_radius=13)
        pygame.draw.rect(self.frame, "#40577A", box, width=2, border_radius=13)
        pygame.draw.line(self.frame, TURQUOISE, (175, box.top), (257, box.top), 3)
        ready = game.mode == "ready"
        self.text("SPACE INVADERS" if ready else "DEFENSE LOST", (216, 202), AMBER,
                  self.small, center=True)
        self.text("Orbital Defense" if ready else "Game over", (216, 245), TEXT,
                  self.heading, center=True)
        line = "Clear the fleet before it breaches the line." if ready else f"Score {game.score:05d}   /   Wave {game.wave:02d}"
        self.text(line, (216, 282), MUTED, center=True)
        button = pygame.Rect(125, 310, 182, 30)
        pygame.draw.rect(self.frame, "#16384C", button, border_radius=5)
        self.text("ENTER  /  START" if ready else "R  /  TRY AGAIN", button.center, TURQUOISE,
                  self.font, center=True)

    def draw(self, game, elapsed):
        self.frame.blit(self.sky, (0, 0))
        star_colors = ("#334866", "#4B6887", "#A4B3D8")
        for x, y, layer in STARS:
            yy = HUD + round(y + elapsed * (3 + layer * 5)) % (HEIGHT - HUD - 50)
            self.frame.set_at((x, yy), star_colors[layer - 1])

        pygame.draw.rect(self.frame, INK, (0, 0, WIDTH, HUD))
        pygame.draw.line(self.frame, "#344666", (0, HUD), (WIDTH, HUD))
        for x, caption, value in (
            (18, "SCORE", f"{game.score:05d}"), (128, "BEST", f"{game.best:05d}"),
            (239, "WAVE", f"{game.wave:02d}"),
        ):
            self.text(caption, (x, 13), MUTED, self.small)
            self.text(value, (x, 30), TEXT, self.score_font)
        self.text("SHIPS", (321, 13), MUTED, self.small)
        for i in range(3):
            x = 322 + i * 24
            shade = TURQUOISE if i < game.lives else "#344666"
            pygame.draw.polygon(self.frame, shade, [(x, 46), (x + 6, 34), (x + 12, 46), (x + 6, 43)])

        for x in range(20, WIDTH - 20, 12):
            pygame.draw.line(self.frame, "#465978", (x, BREACH_LINE), (x + 4, BREACH_LINE))
        for drone in game.drones:
            self.drone(game.drone_box(drone), drone.row)
        for shot in game.shots:
            color = TURQUOISE if shot.friendly else PINK
            pygame.draw.rect(self.frame, color, shot.box, border_radius=2)
            pygame.draw.circle(self.frame, TEXT, (round(shot.x), round(shot.y)), 1)
        for spark in game.sparks:
            pygame.draw.rect(self.frame, spark.color, (round(spark.x), round(spark.y), 2, 2))
        if game.lives and (game.immunity == 0 or int(game.immunity * 12) % 2 == 0):
            self.ship(game.ship.center, int(elapsed * 20) % 5)

        pygame.draw.rect(self.frame, INK, (0, 505, WIDTH, HEIGHT - 505))
        self.text("ARROWS / A D  MOVE", (18, 520), MUTED, self.small)
        self.text("SPACE  FIRE", (186, 520), MUTED, self.small)
        self.text("ESC  QUIT", (340, 520), MUTED, self.small)

        if game.mode in {"ready", "lost"}:
            self.overlay(game)
        elif not game.drones:
            self.text("SECTOR CLEAR", (WIDTH // 2, 260), AMBER, self.score_font, center=True)

        pygame.transform.scale(self.frame, self.window.get_size(), self.window)
        pygame.display.flip()


def main():
    pygame.display.init()
    pygame.font.init()
    try:
        available_w, available_h = pygame.display.get_desktop_sizes()[0]
        scale = 1.25 if available_w >= 600 and available_h >= 770 else 1
        window = pygame.display.set_mode((int(WIDTH * scale), int(HEIGHT * scale)))
        pygame.display.set_caption(TITLE)
        screen = Screen(window)
        game = Game()
        clock = pygame.time.Clock()
        elapsed = 0.0
        while True:
            dt = min(clock.tick(60) / 1000, 0.035)
            elapsed += dt
            for event in pygame.event.get():
                if event.type == pygame.QUIT or (
                    event.type == pygame.KEYDOWN and event.key == pygame.K_ESCAPE
                ):
                    return
                if event.type == pygame.KEYDOWN and (
                    (game.mode == "ready" and event.key in (pygame.K_RETURN, pygame.K_SPACE))
                    or (game.mode == "lost" and event.key in (pygame.K_r, pygame.K_RETURN))
                ):
                    game.reset()
            keys = pygame.key.get_pressed()
            movement = int(keys[pygame.K_RIGHT] or keys[pygame.K_d]) - int(keys[pygame.K_LEFT] or keys[pygame.K_a])
            game.update(dt, movement, keys[pygame.K_SPACE])
            screen.draw(game, elapsed)
    finally:
        pygame.quit()


if __name__ == "__main__":
    main()
