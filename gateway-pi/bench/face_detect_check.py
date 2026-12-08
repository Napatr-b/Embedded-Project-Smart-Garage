"""Face detection check: run YuNet on the webcam and save an annotated frame."""
import time
import cv2

MODEL = "gateway-pi/models/face_detection_yunet_2023mar.onnx"
DETECT_W, DETECT_H = 320, 180   # detect on a small copy: much faster, still finds faces at door distance

cap = cv2.VideoCapture(0, cv2.CAP_V4L2)
cap.set(cv2.CAP_PROP_FOURCC, cv2.VideoWriter_fourcc(*"MJPG"))
cap.set(cv2.CAP_PROP_FRAME_WIDTH, 1280)
cap.set(cv2.CAP_PROP_FRAME_HEIGHT, 720)

detector = cv2.FaceDetectorYN.create(MODEL, "", (DETECT_W, DETECT_H), score_threshold=0.8)
scale = 1280 / DETECT_W         # map boxes from the small frame back to 720p

print("Look at the camera... (100 frames)")
start, frames, hits, last = time.time(), 0, 0, None
while frames < 100:
    ok, frame = cap.read()
    if not ok:
        raise SystemExit("Frame read failed")
    _, faces = detector.detect(cv2.resize(frame, (DETECT_W, DETECT_H)))
    frames += 1
    if faces is not None:
        hits += 1
        last = frame.copy()
        for f in faces:
            x, y, w, h = (f[:4] * scale).astype(int)
            cv2.rectangle(last, (x, y), (x + w, y + h), (0, 255, 0), 2)
            cv2.putText(last, f"{f[-1]:.2f}", (x, y - 8), cv2.FONT_HERSHEY_SIMPLEX, 0.8, (0, 255, 0), 2)
fps = frames / (time.time() - start)
cap.release()

print(f"Face found in {hits}/{frames} frames, {fps:.1f} FPS")
if last is not None:
    cv2.imwrite("gateway-pi/test_face.jpg", last)
    print("Saved gateway-pi/test_face.jpg")