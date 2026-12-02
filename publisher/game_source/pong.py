"""Two-player Pong demo. Use W/S and arrow keys."""
import pygame

WIDTH, HEIGHT = 750, 450
BACKGROUND = "#14233a"
WHITE = "#eaf3fc"
ACCENT = "#8bd9bf"


def main():
    pygame.init()
    try:
        play()
    finally:
        pygame.quit()


def play():
    screen = pygame.display.set_mode((WIDTH, HEIGHT))
    pygame.display.set_caption("SecurePlay Pong")
    timer = pygame.time.Clock()
    font = pygame.font.Font(None, 36)
    paddles = [pygame.Rect(34, 184, 14, 82), pygame.Rect(WIDTH - 48, 184, 14, 82)]
    arena = screen.get_rect()
    ball = pygame.Rect(0, 0, 15, 15)
    ball.center = arena.center
    velocity = pygame.Vector2(5, 3)
    score = [0, 0]
    while True:
        for event in pygame.event.get():
            if event.type == pygame.QUIT or event.type == pygame.KEYDOWN and event.key == pygame.K_ESCAPE:
                return
        keys = pygame.key.get_pressed()
        for paddle, (up, down) in zip(paddles, [(pygame.K_w, pygame.K_s), (pygame.K_UP, pygame.K_DOWN)]):
            paddle.y += 6 * (keys[down] - keys[up])
            paddle.clamp_ip(arena)

        ball.move_ip(velocity)
        if ball.top <= 0 or ball.bottom >= HEIGHT:
            ball.clamp_ip(arena)
            velocity.y *= -1
        paddle = paddles[0 if velocity.x < 0 else 1]
        if ball.colliderect(paddle):
            if velocity.x < 0:
                ball.left = paddle.right
            else:
                ball.right = paddle.left
            velocity.x *= -1
        if ball.right < 0 or ball.left > WIDTH:
            score[0 if ball.left > WIDTH else 1] += 1
            ball.center = arena.center
            velocity.x *= -1

        screen.fill(BACKGROUND)
        for y in range(8, HEIGHT, 20):
            pygame.draw.rect(screen, "#50647c", (WIDTH // 2 - 1, y, 2, 9))
        for paddle in paddles:
            pygame.draw.rect(screen, ACCENT, paddle, border_radius=4)
        pygame.draw.ellipse(screen, WHITE, ball)
        label = font.render(f"{score[0]}      {score[1]}", True, WHITE)
        screen.blit(label, label.get_rect(midtop=(WIDTH // 2, 15)))
        pygame.display.flip()
        timer.tick(60)


if __name__ == "__main__":
    main()
