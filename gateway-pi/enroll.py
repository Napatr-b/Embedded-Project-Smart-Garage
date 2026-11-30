"""Enroll a person: capture their face from the webcam and save the average SFace embedding.
Usage: python3 gateway-pi/enroll.py <name>"""
import os
import sys
import cv2
import numpy as np

DET_MODEL = "gateway-pi/models/face_detection_yunet_2023mar.onnx"
REC_MODEL = "gateway-pi/models/face_recognition_sface_2021dec.onnx"
SAMPLES = 20
DETECT_W, DETECT_H = 320, 180    # detect on a small copy (same as face_detect_check.py)
SCALE = 1280 / DETECT_W          # map the face back to the 720p frame

if len(sys.argv) != 2:
    raise SystemExit("Usage: python3 gateway-pi/enroll.py <name>")
name = sys.argv[1]

cap = cv2.VideoCapture(0, cv2.CAP_V4L2)
cap.set(cv2.CAP_PROP_FOURCC, cv2.VideoWriter_fourcc(*"MJPG"))
cap.set(cv2.CAP_PROP_FRAME_WIDTH, 1280)
cap.set(cv2.CAP_PROP_FRAME_HEIGHT, 720)
if not cap.isOpened():
    raise SystemExit("Could not open /dev/video0")

detector = cv2.FaceDetectorYN.create(DET_MODEL, "", (DETECT_W, DETECT_H), score_threshold=0.8)
recognizer = cv2.FaceRecognizerSF.create(REC_MODEL, "")

print(f"Enrolling '{name}': look at the camera, turn your head slightly left/right...")
feats, tries = [], 0
while len(feats) < SAMPLES:
    ok, frame = cap.read()
    tries += 1
    if not ok or frame is None:
        reason = "frame read failed"
    else:
        _, faces = detector.detect(cv2.resize(frame, (DETECT_W, DETECT_H)))
        n = 0 if faces is None else len(faces)
        if n == 1:
            face = faces[0].copy()
            face[:14] *= SCALE   # box + 5 landmarks back to full-resolution coordinates
            # SFace aligns the face with the 5 landmarks, then turns it into 128 numbers
            feats.append(recognizer.feature(recognizer.alignCrop(frame, face)))
            print(f"  sample {len(feats)}/{SAMPLES}")
            continue
        reason = "no face" if n == 0 else f"{n} faces in view"
    if tries % 25 == 0:   # status about once a second, so it never looks frozen
        print(f"  waiting... ({reason})")
cap.release()

# Average all samples and normalise, so matching is a simple dot product (cosine similarity)
os.makedirs("gateway-pi/faces", exist_ok=True)
mean = np.mean(feats, axis=0)
np.save(f"gateway-pi/faces/{name}.npy", mean / np.linalg.norm(mean))
print(f"Saved gateway-pi/faces/{name}.npy")