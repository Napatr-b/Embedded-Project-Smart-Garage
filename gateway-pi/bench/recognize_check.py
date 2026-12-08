"""Recognition check: match live faces against everyone enrolled in gateway-pi/faces/."""
import glob
import os
import time
import cv2
import numpy as np

DET_MODEL = "gateway-pi/models/face_detection_yunet_2023mar.onnx"
REC_MODEL = "gateway-pi/models/face_recognition_sface_2021dec.onnx"
THRESHOLD = 0.37                # OpenCV's recommended cosine threshold for SFace; tune with your tests
DETECT_W, DETECT_H = 320, 180    # same detection settings as enroll.py
SCALE = 1280 / DETECT_W
FRAMES = 50

known = {os.path.basename(p)[:-4]: np.load(p).flatten() for p in glob.glob("gateway-pi/faces/*.npy")}
if not known:
    raise SystemExit("No one enrolled yet: run enroll.py first")

cap = cv2.VideoCapture(0, cv2.CAP_V4L2)
cap.set(cv2.CAP_PROP_FOURCC, cv2.VideoWriter_fourcc(*"MJPG"))
cap.set(cv2.CAP_PROP_FRAME_WIDTH, 1280)
cap.set(cv2.CAP_PROP_FRAME_HEIGHT, 720)
if not cap.isOpened():
    raise SystemExit("Could not open /dev/video0")

detector = cv2.FaceDetectorYN.create(DET_MODEL, "", (DETECT_W, DETECT_H), score_threshold=0.8)
recognizer = cv2.FaceRecognizerSF.create(REC_MODEL, "")

print(f"Enrolled: {', '.join(known)}. Testing {FRAMES} frames...")
start, frames, results, scores = time.time(), 0, {}, []
while frames < FRAMES:
    ok, frame = cap.read()
    if not ok or frame is None:
        continue
    frames += 1
    _, faces = detector.detect(cv2.resize(frame, (DETECT_W, DETECT_H)))
    if faces is None:
        results["no face"] = results.get("no face", 0) + 1
        continue
    face = faces[0].copy()
    face[:14] *= SCALE
    feat = recognizer.feature(recognizer.alignCrop(frame, face)).flatten()
    feat /= np.linalg.norm(feat)
    # Cosine similarity with every enrolled person; the best match wins if it passes the threshold
    name, score = max(((n, float(feat @ e)) for n, e in known.items()), key=lambda x: x[1])
    label = name if score >= THRESHOLD else "UNKNOWN"
    results[label] = results.get(label, 0) + 1
    scores.append(score)
    print(f"  {label:10s} score={score:.3f}")
cap.release()

fps = frames / (time.time() - start)
print(f"\nResult: {results}  ({fps:.1f} FPS)")
if scores:
    print(f"Best-match score: min {min(scores):.3f}, mean {np.mean(scores):.3f}, max {max(scores):.3f}")