# /// script
# requires-python = ">=3.12"
# dependencies = ["pygame==2.6.1"]
# ///
"""An offline keyboard arcade game with a procedural display."""

from dataclasses import dataclass
import math

import pygame

TITLE = "Brick Breaker"
WIDTH, HEIGHT = 480, 576
COURT = pygame.Rect(18, 77, 444, 446)
PADDLE_Y = 493
RADIUS = 6
BASE_SPEED = 265
INK = "#0c1428"
PANEL = "#131e38"
WHITE = "#f1f5ff"
MUTED = "#aab8d6"
MINT = "#76efd4"
COLORS = ("#ac98ff", "#ed91c2", "#ffac8d", "#ffce79", "#8ee1c9", "#86bff9")


@dataclass
class Brick:
    box: pygame.Rect
    color: str
    points: int


@dataclass
class Spark:
    position: pygame.Vector2
    velocity: pygame.Vector2
    color: str
    remaining: float


class Game:
    def __init__(self):
        self.best = 0
        self.reset()
        self.state = "title"

    def reset(self):
        self.score = 0
        self.lives = 3
        self.round = 1
        self.sparks = []
        self.build_board()

    def build_board(self):
        self.bricks = [
            Brick(pygame.Rect(29 + column * 53, 100 + row * 25, 49, 18),
                  COLORS[(row + self.round - 1) % len(COLORS)], (6 - row) * 10)
            for row in range(6) for column in range(8)
        ]
        self.align_ball()

    def align_ball(self):
        self.paddle_x = float(COURT.centerx)
        self.paddle = pygame.Rect(0, PADDLE_Y, 88, 13)
        self.paddle.centerx = round(self.paddle_x)
        self.ball = pygame.Vector2(self.paddle_x, PADDLE_Y - RADIUS - 2)
        self.velocity = pygame.Vector2()
        self.trail = []
        self.state = "serve"

    def input(self, key):
        if self.state == "title" and key in (pygame.K_RETURN, pygame.K_SPACE):
            self.state = "serve"
        elif self.state == "lost" and key in (pygame.K_r, pygame.K_RETURN):
            self.reset()
        elif self.state == "serve" and key in (pygame.K_SPACE, pygame.K_RETURN):
            direction = 1 if (self.lives + self.round) % 2 == 0 else -1
            speed = min(BASE_SPEED + (self.round - 1) * 18, 400)
            self.velocity = pygame.Vector2(0.43 * direction, -0.9).normalize() * speed
            self.state = "playing"

    def burst(self, center, color):
        for index in range(10):
            angle = index * math.tau / 10
            speed = 35 + 12 * (index % 4)
            self.sparks.append(Spark(pygame.Vector2(center),
                                     pygame.Vector2(math.cos(angle), math.sin(angle)) * speed,
                                     color, 0.28 + 0.025 * (index % 5)))

    def move_paddle(self, elapsed, direction):
        half = self.paddle.width / 2
        self.paddle_x = max(COURT.left + half, min(COURT.right - half,
                            self.paddle_x + direction * 370 * elapsed))
        self.paddle.centerx = round(self.paddle_x)

    def bounce_walls(self):
        left, right = COURT.left + RADIUS, COURT.right - RADIUS
        if self.ball.x < left:
            self.ball.x = left
            self.velocity.x = abs(self.velocity.x)
        elif self.ball.x > right:
            self.ball.x = right
            self.velocity.x = -abs(self.velocity.x)
        if self.ball.y < COURT.top + RADIUS:
            self.ball.y = COURT.top + RADIUS
            self.velocity.y = abs(self.velocity.y)

    def bounce_paddle(self, previous):
        crossed = previous.y + RADIUS <= self.paddle.top < self.ball.y + RADIUS
        if self.velocity.y <= 0 or not crossed:
            return
        if not self.paddle.left - RADIUS <= self.ball.x <= self.paddle.right + RADIUS:
            return
        offset = (self.ball.x - self.paddle.centerx) / (self.paddle.width / 2)
        angle = max(-1, min(1, offset)) * math.radians(64)
        if abs(angle) < 0.14:
            angle = math.copysign(0.14, angle or self.velocity.x)
        speed = min(self.velocity.length() + 8, 475)
        self.velocity = pygame.Vector2(math.sin(angle), -math.cos(angle)) * speed
        self.ball.y = self.paddle.top - RADIUS
        self.burst((self.ball.x, self.paddle.top), MINT)

    def hit_brick(self, previous):
        for brick in self.bricks:
            box = brick.box
            closest_x = max(box.left, min(self.ball.x, box.right))
            closest_y = max(box.top, min(self.ball.y, box.bottom))
            if math.hypot(self.ball.x - closest_x, self.ball.y - closest_y) > RADIUS:
                continue

            # Reflect off the face crossed this step. At a corner, use the
            # smaller overlap to separate the ball from the brick.
            sides = [
                (self.ball.x - box.left + RADIUS, previous.x <= box.left - RADIUS,
                 "x", box.left - RADIUS, -1),
                (box.right + RADIUS - self.ball.x, previous.x >= box.right + RADIUS,
                 "x", box.right + RADIUS, 1),
                (self.ball.y - box.top + RADIUS, previous.y <= box.top - RADIUS,
                 "y", box.top - RADIUS, -1),
                (box.bottom + RADIUS - self.ball.y, previous.y >= box.bottom + RADIUS,
                 "y", box.bottom + RADIUS, 1),
            ]
            crossed = [side for side in sides if side[1]]
            _, _, axis, boundary, direction = min(crossed or sides, key=lambda side: side[0])
            setattr(self.ball, axis, boundary)
            setattr(self.velocity, axis, abs(getattr(self.velocity, axis)) * direction)
            self.bricks.remove(brick)
            self.score += brick.points
            self.best = max(self.best, self.score)
            self.burst(box.center, brick.color)
            return

    def update(self, elapsed, direction):
        for spark in self.sparks:
            spark.remaining -= elapsed
            spark.position += spark.velocity * elapsed
        self.sparks = [spark for spark in self.sparks if spark.remaining > 0]

        if self.state not in ("serve", "playing"):
            return
        self.move_paddle(elapsed, direction)
        if self.state == "serve":
            self.ball.x = self.paddle_x
            return

        self.trail = [self.ball.copy(), *self.trail[:7]]
        steps = max(1, math.ceil(self.velocity.length() * elapsed / 3))
        for _ in range(steps):
            previous = self.ball.copy()
            self.ball += self.velocity * (elapsed / steps)
            self.bounce_walls()
            self.bounce_paddle(previous)
            self.hit_brick(previous)
            if not self.bricks:
                self.round += 1
                self.build_board()
                break
            if self.ball.y - RADIUS > COURT.bottom:
                self.lives -= 1
                if self.lives == 0:
                    self.state = "lost"
                else:
                    self.align_ball()
                break


class Display:
    def __init__(self, window):
        self.window = window
        self.frame = pygame.Surface((WIDTH, HEIGHT)).convert()
        self.small = pygame.font.Font(None, 18)
        self.number = pygame.font.Font(None, 29)
        self.large = pygame.font.Font(None, 60)
        self.body = pygame.font.Font(None, 22)
        self.background = self.frame.copy()
        for y in range(HEIGHT):
            color = (11 + y // 104, 17 + y // 80, 34 + y // 36)
            pygame.draw.line(self.background, color, (0, y), (WIDTH, y))
        pygame.draw.rect(self.background, INK, COURT, border_radius=10)
        for y in range(COURT.top + 8, COURT.bottom - 5, 17):
            for x in range(COURT.left + 12, COURT.right - 7, 17):
                self.background.set_at((x, y), "#24314e")
        pygame.draw.rect(self.background, "#334467", COURT, width=2, border_radius=10)

    def text(self, value, position, font, color=WHITE, center=False):
        text = font.render(value, True, color)
        rect = text.get_rect(center=position) if center else text.get_rect(topleft=position)
        self.frame.blit(text, rect)

    def status(self, game):
        for x, label, value in ((18, "SCORE", f"{game.score:06d}"),
                                (145, "BEST", f"{game.best:06d}"),
                                (268, "ROUND", f"{game.round:02d}")):
            self.text(label, (x, 16), self.small, MUTED)
            self.text(value, (x, 34), self.number)
        self.text("LIVES", (374, 16), self.small, MUTED)
        for index in range(3):
            x = 374 + index * 25
            pygame.draw.rect(self.frame, MINT if index < game.lives else "#354564",
                             (x, 40, 17, 9), border_radius=3)

    def overlay(self, game):
        title = game.state == "title"
        panel = pygame.Rect(61, 264, 358, 172)
        pygame.draw.rect(self.frame, "#080f22", panel.move(0, 4), border_radius=13)
        pygame.draw.rect(self.frame, PANEL, panel, border_radius=13)
        pygame.draw.rect(self.frame, "#586b98", panel, 1, border_radius=13)
        self.text("Brick Breaker" if title else "Game over", (240, 303), self.large, center=True)
        detail = "Clear the board. Keep the ball in play." if title else f"Score {game.score:,}  /  Round {game.round}"
        self.text(detail, (240, 350), self.body, MUTED, center=True)
        button = pygame.Rect(163, 375, 154, 33)
        pygame.draw.rect(self.frame, "#25534f", button, border_radius=6)
        self.text("ENTER  /  START" if title else "R  /  RESTART", button.center,
                  self.small, MINT, center=True)

    def draw(self, game, time):
        self.frame.blit(self.background, (0, 0))
        self.status(game)
        for brick in game.bricks:
            pygame.draw.rect(self.frame, "#07101f", brick.box.move(0, 3), border_radius=4)
            pygame.draw.rect(self.frame, brick.color, brick.box, border_radius=4)
            pygame.draw.line(self.frame, WHITE, (brick.box.left + 5, brick.box.top + 2),
                             (brick.box.right - 6, brick.box.top + 2))
        for spark in game.sparks:
            pygame.draw.circle(self.frame, spark.color, spark.position, 3 if spark.remaining > 0.2 else 1)
        for index, position in reversed(list(enumerate(game.trail))):
            pygame.draw.circle(self.frame, "#3d8391" if index < 3 else "#284053",
                               position, max(1, 5 - index // 2))
        if game.state != "lost":
            pygame.draw.circle(self.frame, MINT, game.ball, RADIUS)
            pygame.draw.circle(self.frame, WHITE, game.ball - (1, 1), 3)
        pygame.draw.rect(self.frame, "#3e8c93", game.paddle.move(0, 3), border_radius=6)
        pygame.draw.rect(self.frame, MINT, game.paddle, border_radius=6)
        pygame.draw.rect(self.frame, WHITE,
                         (game.paddle.left + 8, game.paddle.top + 2, game.paddle.width - 16, 2),
                         border_radius=1)

        self.text("A / D OR ARROWS   MOVE", (18, 546), self.small, MUTED)
        self.text("SPACE   LAUNCH", (229, 546), self.small, MUTED)
        self.text("ESC   QUIT", (389, 546), self.small, MUTED)
        if game.state in ("title", "lost"):
            self.overlay(game)
        elif game.state == "serve":
            shade = MINT if math.sin(time * 4) >= 0 else WHITE
            self.text("SPACE TO LAUNCH", (240, 440), self.body, shade, center=True)

        pygame.transform.scale(self.frame, self.window.get_size(), self.window)
        pygame.display.flip()


def main():
    pygame.display.init()
    pygame.font.init()
    try:
        desktop_width, desktop_height = pygame.display.get_desktop_sizes()[0]
        scale = min(1.25, (desktop_width - 32) / WIDTH, (desktop_height - 92) / HEIGHT)
        window = pygame.display.set_mode((round(WIDTH * scale), round(HEIGHT * scale)))
        pygame.display.set_caption(TITLE)
        display = Display(window)
        game = Game()
        clock = pygame.time.Clock()
        time = 0.0
        while True:
            elapsed = min(clock.tick(60) / 1000, 0.035)
            time += elapsed
            for event in pygame.event.get():
                if event.type == pygame.QUIT:
                    return
                if event.type == pygame.KEYDOWN:
                    if event.key == pygame.K_ESCAPE:
                        return
                    game.input(event.key)
            keys = pygame.key.get_pressed()
            direction = int(keys[pygame.K_RIGHT] or keys[pygame.K_d]) - int(keys[pygame.K_LEFT] or keys[pygame.K_a])
            game.update(elapsed, direction)
            display.draw(game, time)
    finally:
        pygame.quit()


if __name__ == "__main__":
    main()
