"""The complete Snake game. This source stays on the publisher."""
import random

import pygame

COLUMNS, ROWS, CELL, HUD = 26, 18, 23, 48
DIRECTIONS = {
    pygame.K_UP: (0, -1), pygame.K_DOWN: (0, 1),
    pygame.K_LEFT: (-1, 0), pygame.K_RIGHT: (1, 0),
}


def place_food(snake):
    free = [(x, y) for y in range(ROWS) for x in range(COLUMNS) if (x, y) not in snake]
    return random.choice(free) if free else None


def main():
    pygame.init()
    try:
        play()
    finally:
        pygame.quit()


def play():
    width, height = COLUMNS * CELL, ROWS * CELL + HUD
    screen = pygame.display.set_mode((width, height))
    pygame.display.set_caption("SecurePlay • Snake")
    font = pygame.font.Font(None, 30)
    clock = pygame.time.Clock()
    while True:
        snake = [(8, 8), (7, 8), (6, 8)]
        direction = (1, 0)
        food = place_food(snake)
        finished = False
        while True:
            next_direction = direction
            for event in pygame.event.get():
                if event.type == pygame.QUIT or (
                    event.type == pygame.KEYDOWN and event.key == pygame.K_ESCAPE
                ):
                    return
                if event.type == pygame.KEYDOWN:
                    if finished and event.key == pygame.K_r:
                        break
                    candidate = DIRECTIONS.get(event.key)
                    if candidate and candidate != (-direction[0], -direction[1]):
                        next_direction = candidate
            else:
                if not finished:
                    direction = next_direction
                    head = (snake[0][0] + direction[0], snake[0][1] + direction[1])
                    x, y = head
                    grows = head == food
                    body = snake if grows else snake[:-1]
                    finished = not (0 <= x < COLUMNS and 0 <= y < ROWS) or head in body
                    if not finished:
                        snake.insert(0, head)
                        if grows:
                            food = place_food(snake)
                            finished = food is None
                        else:
                            snake.pop()
                screen.fill("#101c30")
                screen.fill("#17253b", (0, 0, width, HUD))
                screen.blit(font.render(f"Snake    Score {len(snake) - 3}", True, "#e8f1ff"), (16, 14))
                if food:
                    pygame.draw.circle(screen, "#f1ae75", (food[0] * CELL + CELL // 2,
                                       food[1] * CELL + HUD + CELL // 2), 8)
                for x, y in snake:
                    pygame.draw.rect(screen, "#7bd5b2", (x * CELL + 1, y * CELL + HUD + 1,
                                     CELL - 2, CELL - 2), border_radius=5)
                if finished:
                    message = "Board cleared" if food is None else "Game over"
                    label = font.render(f"{message}  •  R to restart  •  Esc to quit", True, "#ffffff", "#243752")
                    screen.blit(label, label.get_rect(center=(width // 2, height // 2)))
                pygame.display.flip()
                clock.tick(9)
                continue
            break


if __name__ == "__main__":
    main()
