"""
Standalone test: confirm gamepad input is readable before wiring to
robot control. No movement — just prints stick/button state.
"""
import pygame

pygame.init()
pygame.joystick.init()

if pygame.joystick.get_count() == 0:
    print("No gamepad detected.")
    exit(1)

joy = pygame.joystick.Joystick(0)
joy.init()
print(f"Detected: {joy.get_name()}")
print(f"Axes: {joy.get_numaxes()}, Buttons: {joy.get_numbuttons()}")

clock = pygame.time.Clock()
try:
    while True:
        pygame.event.pump()
        axes = [round(joy.get_axis(i), 2) for i in range(joy.get_numaxes())]
        buttons = [joy.get_button(i) for i in range(joy.get_numbuttons())]
        print(f"Axes: {axes}  Buttons: {buttons}", end="\r")
        clock.tick(10)
except KeyboardInterrupt:
    print("\nStopped.")
