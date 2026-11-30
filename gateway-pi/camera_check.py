"""Webcam check: open the USB webcam, report resolution and FPS, save one frame."""
import time
import cv2

DEVICE = 0               # /dev/video0 (USB webcam)
WIDTH, HEIGHT = 1280, 720

cap = cv2.VideoCapture(DEVICE, cv2.CAP_V4L2)
# MJPG lets most USB webcams reach 720p at full frame rate (raw YUYV is often limited to ~10 FPS)
cap.set(cv2.CAP_PROP_FOURCC, cv2.VideoWriter_fourcc(*"MJPG"))
cap.set(cv2.CAP_PROP_FRAME_WIDTH, WIDTH)
cap.set(cv2.CAP_PROP_FRAME_HEIGHT, HEIGHT)

if not cap.isOpened():
    raise SystemExit("Could not open /dev/video0")

# Skip the first frames: auto-exposure needs a moment to settle
for _ in range(10):
    cap.read()

start, frames = time.time(), 0
while frames < 60:
    ok, frame = cap.read()
    if not ok:
        raise SystemExit("Frame read failed")
    frames += 1
fps = frames / (time.time() - start)

h, w = frame.shape[:2]
cv2.imwrite("gateway-pi/test_frame.jpg", frame)
print(f"Resolution: {w}x{h}, measured FPS: {fps:.1f}")
print("Saved gateway-pi/test_frame.jpg")
cap.release()