"""Transport and fail-closed interpretation of a Gatekeeper access decision."""

import logging
import queue
import threading
import time

import cv2
import requests

from device_registration import GATEKEEPER_DEVICE_PREFIX, RegistrationError, normalize_api_url

SCAN_CONNECT_TIMEOUT_SECONDS = 30
SCAN_READ_TIMEOUT_SECONDS = 120
DENIAL_AUDIT_TIMEOUT = (3, 5)
LOGGER = logging.getLogger("smart_gatekeeper")


DENIAL_MESSAGES = {
    "face_service_busy": "ระบบตรวจใบหน้ากำลังให้บริการ กรุณาลองใหม่สักครู่",
    "camera_unavailable": "สิทธิ์ของกล้องถูกเปลี่ยน กรุณาติดต่อผู้ดูแล",
    "guest_approval_required": "บัญชี Guest ยังไม่ได้รับการอนุมัติจาก Admin",
    "account_inactive": "บัญชีนี้ถูกปิดใช้งาน กรุณาติดต่อผู้ดูแล",
    "user_banned": "บัญชีนี้ถูกแบนอยู่ ยังเข้าใช้งาน Lab ไม่ได้",
    "booking_required": "ไม่มีรายการจอง Lab นี้ในช่วงเวลาปัจจุบัน",
    "lab_unavailable": "Lab นี้ยังไม่เปิดให้เข้าใช้งาน กรุณาติดต่อผู้ดูแล",
    "liveness_no_motion": "กรุณาขยับศีรษะเล็กน้อยแล้วลองใหม่",
    "liveness_insufficient_samples": "เก็บภาพใบหน้าได้ไม่ครบ กรุณาอยู่ในกรอบและมองกล้องจนตรวจเสร็จ",
    "liveness_face_changed": "ใบหน้าเคลื่อนออกจากกรอบระหว่างตรวจ กรุณาอยู่ในกรอบแล้วลองใหม่",
    "liveness_failed": "ไม่ผ่านการตรวจว่าเป็นบุคคลจริง",
    "invalid_liveness_score": "ผลตรวจคนจริงไม่ถูกต้อง กรุณาลองใหม่",
    "face_not_recognized": "ไม่พบใบหน้าที่ตรงกับผู้ใช้ที่ลงทะเบียน",
    "face_match_ambiguous": "ยังยืนยันใบหน้าไม่ได้ กรุณามองตรงและสแกนอีกครั้งในที่มีแสงเพียงพอ",
    "face_not_detected": "ตรวจไม่พบใบหน้า กรุณาหันหน้าเข้ากล้องแล้วลองใหม่",
    "face_too_small": "ใบหน้าเล็กเกินไป กรุณาขยับเข้าใกล้กล้องแล้วลองใหม่",
    "exactly_one_face_required": "กรุณาสแกนใบหน้าทีละคน",
    "invalid_face_image": "ภาพใบหน้าไม่ถูกต้อง กรุณาลองใหม่",
    "face_image_too_large": "ภาพใบหน้ามีขนาดใหญ่เกินกำหนด",
    "face_service_unavailable": "ระบบจับคู่ใบหน้าไม่พร้อมใช้งาน กรุณาลองใหม่",
    "face_detector_unavailable": "ตัวตรวจใบหน้าของกล้องขัดข้องชั่วคราว กรุณาลองใหม่",
    "scan_history_unavailable": "บันทึกประวัติการสแกนไม่ได้ กรุณาติดต่อผู้ดูแล",
    "legacy_scan_disabled": "กรุณาอัปเดตโปรแกรม Gatekeeper",
}


class ScanDetail(str):
    """Keep the existing text interface while carrying a safe UI category."""
    def __new__(cls, text, code, scan_id=None):
        result = super().__new__(cls, text)
        result.code = code
        result.scan_id = scan_id if type(scan_id) is int and scan_id > 0 else None
        return result


def local_denial_detail(reason):
    code = {
        "no_motion": "liveness_no_motion",
        "insufficient_samples": "liveness_insufficient_samples",
        "face_changed": "liveness_face_changed",
        "multiple_faces": "exactly_one_face_required",
    }.get(reason, "liveness_failed")
    return ScanDetail(DENIAL_MESSAGES[code], code)


def denial_title(detail):
    code = getattr(detail, "code", "")
    if code in {
        "face_service_busy", "face_service_unavailable", "scan_history_unavailable",
        "connection_failed", "backend_timeout", "face_detector_unavailable",
    }:
        return "SYSTEM UNAVAILABLE"
    if code in {"liveness_no_motion", "liveness_insufficient_samples", "liveness_face_changed",
                "face_not_detected", "face_too_small", "face_not_recognized", "face_match_ambiguous"}:
        return "PLEASE TRY AGAIN"
    return "ACCESS DENIED ✗"


class ScanClient:
    """Serialize access to one persistent Session, including shutdown."""

    def __init__(self):
        self.session = requests.Session()
        adapter = requests.adapters.HTTPAdapter(
            pool_connections=1, pool_maxsize=1, max_retries=0, pool_block=True,
        )
        self.session.mount("https://", adapter)
        self.session.mount("http://", adapter)
        self._lock = threading.Lock()
        self._closed = False

    def verify(self, *args, stop_event=None, is_current=None, **kwargs):
        with self._lock:
            if self._closed or (stop_event is not None and stop_event.is_set()):
                return False, "โปรแกรมกำลังปิดการทำงาน"
            if is_current is not None and not is_current():
                return False, ScanDetail("ยกเลิกรอบสแกนแล้ว", "scan_cancelled")
            return verify_scan(*args, client=self.session, **kwargs)

    def close(self):
        with self._lock:
            if not self._closed:
                self._closed = True
                self.session.close()


class DenialAuditor:
    """Send local denials from a bounded queue using a separate connection."""

    def __init__(self, stop_event, api_url, lab_code):
        self._stop_event = stop_event
        self._api_url = api_url
        self._lab_code = lab_code
        self._pending = queue.Queue(maxsize=8)

    def submit(self, attempt_number, registration, score, reason):
        if self._stop_event.is_set():
            return
        try:
            self._pending.put_nowait((attempt_number, dict(registration or {}), score, reason))
        except queue.Full:
            LOGGER.warning("scan=%d stage=denial_audit outcome=queue_full", attempt_number)

    def run(self):
        client = ScanClient()
        try:
            while not self._stop_event.is_set():
                try:
                    number, registration, score, reason = self._pending.get(timeout=0.1)
                except queue.Empty:
                    continue
                started = time.monotonic()
                try:
                    _, detail = client.verify(
                        registration.get("api_url") or self._api_url, registration, None, score,
                        stop_event=self._stop_event, liveness_passed=False,
                        liveness_reason=reason, lab_code=self._lab_code,
                    )
                    saved = isinstance(detail, ScanDetail) and detail.scan_id is not None
                    LOGGER.log(
                        logging.INFO if saved else logging.WARNING,
                        "scan=%d stage=denial_audit outcome=%s elapsed_ms=%.0f",
                        number, "saved" if saved else "unconfirmed", (time.monotonic() - started) * 1000,
                    )
                except Exception as error:
                    LOGGER.warning("scan=%d stage=denial_audit error=%s", number, type(error).__name__)
        finally:
            if not self._pending.empty():
                LOGGER.warning("stage=denial_audit outcome=shutdown_pending count=%d", self._pending.qsize())
            client.close()


def verify_scan(
    api_url, registration, frame, liveness_score, *,
    liveness_passed=True, liveness_reason=None, lab_code=None, client=requests,
):
    """A grant requires local liveness AND the server's persisted decision."""
    registration = registration or {}
    if (
        not str(registration.get("device_id") or "").startswith(GATEKEEPER_DEVICE_PREFIX)
        or not registration.get("device_token")
    ):
        return False, "ต้องลงทะเบียนกล้องก่อนใช้งาน กรุณาติดต่อผู้ดูแล"
    try:
        backend_url = normalize_api_url(api_url)
    except RegistrationError:
        return False, "Backend URL ไม่ถูกต้อง กรุณาตรวจสอบการลงทะเบียนกล้อง"

    data = {
        "lab_code": registration.get("lab_code") or lab_code,
        "device_id": registration["device_id"],
        "device_token": registration["device_token"],
        "liveness_score": f"{liveness_score:.6f}",
        "liveness_passed": "true" if liveness_passed else "false",
    }
    if liveness_reason:
        data["liveness_reason"] = liveness_reason
    request = {
        "data": data,
        "timeout": (SCAN_CONNECT_TIMEOUT_SECONDS, SCAN_READ_TIMEOUT_SECONDS)
        if liveness_passed else DENIAL_AUDIT_TIMEOUT,
    }
    if liveness_passed:
        if frame is None:
            return False, DENIAL_MESSAGES["invalid_face_image"]
        try:
            encoded_ok, encoded = cv2.imencode(".jpg", frame, [cv2.IMWRITE_JPEG_QUALITY, 85])
        except cv2.error:
            return False, DENIAL_MESSAGES["invalid_face_image"]
        if not encoded_ok:
            return False, DENIAL_MESSAGES["invalid_face_image"]
        request["files"] = {"face_image": ("gatekeeper.jpg", encoded.tobytes(), "image/jpeg")}

    try:
        response = client.post(f"{backend_url}/gatekeeper/identify", **request)
    except requests.ConnectTimeout:
        return False, ScanDetail("เชื่อมต่อ Backend ไม่ได้ — ยืนยันการบันทึกประวัติไม่ได้", "connection_failed")
    except requests.Timeout:
        return False, ScanDetail(
            "Backend ตอบกลับช้า จึงยังยืนยันผลการสแกนไม่ได้ กรุณาลองอีกครั้ง",
            "backend_timeout",
        )
    except requests.RequestException:
        return False, ScanDetail("เชื่อมต่อ Backend ไม่ได้ — ยืนยันการบันทึกประวัติไม่ได้", "connection_failed")
    try:
        payload = response.json()
    except ValueError:
        payload = None
    if not isinstance(payload, dict):
        return False, f"Backend ตอบกลับผิดรูปแบบ ({response.status_code})"

    scan_id = payload.get("scan_id")
    user_name = payload.get("user_name")
    if (
        response.status_code == 200
        and liveness_passed is True
        and payload.get("access_granted") is True
        and type(scan_id) is int and scan_id > 0
        and isinstance(user_name, str) and user_name.strip()
    ):
        return True, user_name
    if response.ok:
        # Old Backends return 200 after identity matching without access checks.
        return False, "Backend ยังไม่ยืนยันสิทธิ์เข้าห้องพร้อมประวัติ กรุณาอัปเดตระบบ"

    detail = payload.get("detail")
    if isinstance(detail, dict):
        code = detail.get("code") if isinstance(detail.get("code"), str) else None
        message = DENIAL_MESSAGES.get(code, "ระบบไม่อนุญาตให้เข้าห้อง กรุณาติดต่อผู้ดูแล")
        matched_user_name = detail.get("matched_user_name")
        if isinstance(matched_user_name, str) and matched_user_name.strip():
            safe_name = " ".join(matched_user_name.split())[:80]
            message = f"{message} · ตรวจพบเป็นบัญชี: {safe_name}"
        return False, ScanDetail(message, code, scan_id=detail.get("scan_id"))
    if isinstance(detail, str) and detail.strip():
        return False, detail[:250]
    return False, "ระบบไม่อนุญาตให้เข้าห้อง กรุณาติดต่อผู้ดูแล"
