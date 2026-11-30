"""Bounded collection of fresh, single-person camera samples."""

from dataclasses import dataclass, replace
import time

import cv2

from face_capture import (
    crop_face, face_motion_score, face_position_issue, identity_frame_quality, same_face_track,
)
from liveness_policy import LivenessDecision, evaluate_liveness


CAPTURE_TIMEOUT_SECONDS = 5.0


@dataclass(frozen=True)
class CaptureResult:
    decision: LivenessDecision
    identity_frame: object


def collect_liveness(*, snapshot, detect, predict, is_current, stop_event,
                     generation, threshold=0.72, sample_count=5, required_passes=4,
                     interval=0.12, timeout=CAPTURE_TIMEOUT_SECONDS, min_motion=2.0,
                     crop_scale=2.7, on_motion_needed=None, clock=time.monotonic):
    deadline = clock() + timeout
    scores, motions = [], []
    first_frame = first_face = identity_frame = None
    best_quality = -1.0
    motion_prompted = False
    last_sequence = None
    failure = None
    while clock() < deadline:
        if not is_current(generation):
            return None
        packet = snapshot()
        if (packet is not None and packet.generation == generation
                and packet.sequence != last_sequence and 0 <= clock() - packet.captured_at <= 1.0):
            last_sequence = packet.sequence
            faces = detect(packet.frame)
            if len(faces) > 1:
                failure = "multiple_faces"
                break
            if len(faces) == 1 and (
                first_frame is not None or face_position_issue(packet.frame.shape, faces[0]) is None
            ):
                face = faces[0]
                if first_face is not None and not same_face_track(first_face, face):
                    failure = "face_changed"
                    break
                if first_frame is None:
                    first_frame, first_face = packet.frame, face
                else:
                    motions.append(face_motion_score(first_frame, packet.frame, first_face))
                if len(scores) < sample_count:
                    crop = crop_face(packet.frame, face, crop_scale)
                    if crop.size:
                        score = float(predict(cv2.resize(crop, (80, 80))))
                        scores.append(score)
                        if threshold <= score <= 1.0:
                            quality = identity_frame_quality(packet.frame, face)
                            if quality > best_quality:
                                best_quality = quality
                                identity_frame = packet.frame
                # Keep the first five scores: never discard weak predictions
                # until a lucky series passes. Extra frames only allow motion.
                decision = evaluate_liveness(
                    scores, motions, threshold=threshold, required_samples=sample_count,
                    required_passes=required_passes, min_motion_score=min_motion,
                    required_motion_samples=2,
                )
                if len(scores) >= sample_count:
                    if decision.reason != "no_motion":
                        return CaptureResult(decision, identity_frame if decision.accepted else None)
                    if on_motion_needed is not None and not motion_prompted:
                        motion_prompted = True
                        on_motion_needed()
        if stop_event.wait(interval):
            return None
    if not is_current(generation):
        return None
    decision = evaluate_liveness(
        scores, motions, threshold=threshold, required_samples=sample_count,
        required_passes=required_passes, min_motion_score=min_motion, required_motion_samples=2,
    )
    if failure:
        decision = replace(decision, accepted=False, reason=failure)
    return CaptureResult(decision, identity_frame if decision.accepted else None)
