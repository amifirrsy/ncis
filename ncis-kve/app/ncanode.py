"""Адаптер NCANode (https://github.com/ncanode-kz/NCANode) для НЦИС-КВЭ.

NCANode — кроссплатформенный REST-сервис для работы с ЭЦП РК (CMS/PKCS#7, CAdES,
X.509, OCSP/CRL, TSP). В демо-стенде используется два его вызова:

* ``POST /cms/verify`` — серверная проверка CMS-подписи (подпись, цепочка до
  доверенного корня, срок действия сертификата, при необходимости OCSP/CRL);
* ``POST /cms/sign`` — ТОЛЬКО демо-режим: подпись signing intent тестовым
  ключом стенда (``app/demo_keys/demo_signer.p12``), чтобы показать полный
  цикл «подпись → CMS → проверка» без установленного NCALayer.

В промышленной эксплуатации закрытые ключи пользователей на сервере не
хранятся: подпись выполняет устройство подписанта (NCALayer / eGov Mobile),
а сервер только проверяет полученную CMS через ``/cms/verify``.

Настройки (переменные окружения):
  NCANODE_URL                — базовый URL сервиса (по умолчанию http://127.0.0.1:14579)
  NCANODE_TIMEOUT            — таймаут API в секундах (по умолчанию 15)
  NCANODE_DEMO_KEY           — путь к тестовому PKCS#12 (по умолчанию app/demo_keys/demo_signer.p12)
  NCANODE_DEMO_KEY_PASSWORD  — пароль тестового PKCS#12 (по умолчанию ncis-kve-demo)
  NCANODE_DEMO_KEY_ALIAS     — alias ключа в PKCS#12 (по умолчанию ncis-kve-demo)
"""
from __future__ import annotations

import base64
import http.client
import json
import os
import time
import urllib.error
import urllib.request
from pathlib import Path

APP_DIR = Path(__file__).resolve().parent
DEFAULT_URL = "http://127.0.0.1:14579"
DEFAULT_TIMEOUT = 15.0
HEALTH_TIMEOUT = 2.0
DEFAULT_DEMO_KEY_PASSWORD = "ncis-kve-demo"
DEFAULT_DEMO_KEY_ALIAS = "ncis-kve-demo"
MAX_CMS_BYTES = 2 * 1024 * 1024
REVOCATION_CHECKS = ("OCSP", "CRL")


class NcanodeError(RuntimeError):
    """Ошибка обращения к NCANode (недоступность, таймаут, отказ API, невалидный ответ)."""

    def __init__(self, message: str, http_status: int | None = None):
        super().__init__(message)
        self.http_status = http_status


def base_url() -> str:
    return (os.environ.get("NCANODE_URL") or DEFAULT_URL).strip().rstrip("/")


def api_timeout() -> float:
    try:
        return max(0.5, float(os.environ.get("NCANODE_TIMEOUT") or DEFAULT_TIMEOUT))
    except ValueError:
        return DEFAULT_TIMEOUT


def demo_key_path() -> Path:
    raw = (os.environ.get("NCANODE_DEMO_KEY") or "").strip()
    return Path(raw) if raw else APP_DIR / "demo_keys" / "demo_signer.p12"


def demo_ca_path() -> Path:
    return demo_key_path().parent / "demo_ca.crt"


def demo_key_password() -> str:
    return os.environ.get("NCANODE_DEMO_KEY_PASSWORD") or DEFAULT_DEMO_KEY_PASSWORD


def demo_key_alias() -> str:
    return os.environ.get("NCANODE_DEMO_KEY_ALIAS") or DEFAULT_DEMO_KEY_ALIAS


def demo_key_available() -> bool:
    return demo_key_path().is_file()


def demo_key_display() -> str:
    """Путь к демо-ключу для UI (относительно корня проекта, если возможно)."""
    path = demo_key_path()
    try:
        return str(path.resolve().relative_to(APP_DIR.parent))
    except Exception:
        return str(path)


def _http(method: str, path: str, payload: dict | None = None, timeout: float | None = None) -> dict:
    url = base_url() + path
    body = None
    headers = {"Accept": "application/json"}
    if payload is not None:
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        headers["Content-Type"] = "application/json"
    req = urllib.request.Request(url, data=body, headers=headers, method=method)
    t = api_timeout() if timeout is None else timeout
    try:
        with urllib.request.urlopen(req, timeout=t) as resp:
            raw = resp.read()
    except urllib.error.HTTPError as exc:
        detail = ""
        try:
            raw_err = exc.read().decode("utf-8", "replace")
            parsed = json.loads(raw_err)
            detail = str(parsed.get("message") or parsed.get("error") or raw_err)
        except Exception:
            detail = str(exc.reason or "")
        detail = " ".join(detail.split())[:300]
        raise NcanodeError(f"NCANode отклонил запрос (HTTP {exc.code}): {detail or 'без описания'}",
                           http_status=exc.code) from exc
    except (urllib.error.URLError, TimeoutError, OSError, http.client.HTTPException) as exc:
        reason = getattr(exc, "reason", None) or exc
        raise NcanodeError(f"Сервис NCANode недоступен по адресу {base_url()} ({reason}). "
                           "Проверьте, что он запущен (./run_ncanode.sh), или выберите другой способ.") from exc
    try:
        data = json.loads(raw.decode("utf-8"))
    except Exception as exc:
        raise NcanodeError("NCANode вернул некорректный ответ (не JSON).") from exc
    if not isinstance(data, dict):
        raise NcanodeError("NCANode вернул неожиданный формат ответа.")
    return data


# ---------------------------------------------------------------------------
# Health / статус интеграции
# ---------------------------------------------------------------------------

def health(timeout: float | None = None) -> dict:
    """Проверить доступность NCANode. Никогда не бросает исключение."""
    started = time.monotonic()
    out: dict = {
        "available": False, "url": base_url(), "status": None, "components": {},
        "error": None, "latency_ms": None,
    }
    try:
        data = _http("GET", "/actuator/health", timeout=HEALTH_TIMEOUT if timeout is None else timeout)
    except NcanodeError as exc:
        out["error"] = str(exc)
        out["latency_ms"] = int((time.monotonic() - started) * 1000)
        return out
    out["latency_ms"] = int((time.monotonic() - started) * 1000)
    out["status"] = data.get("status")
    out["available"] = str(data.get("status") or "").upper() == "UP"
    comps = data.get("components") or {}
    if isinstance(comps, dict):
        for name, comp in comps.items():
            out["components"][name] = comp.get("status") if isinstance(comp, dict) else str(comp)
    if not out["available"]:
        out["error"] = f"NCANode сообщает статус {out['status'] or 'UNKNOWN'}"
    return out


# ---------------------------------------------------------------------------
# Проверка CMS
# ---------------------------------------------------------------------------

def _cert_summary(cert: dict) -> dict:
    subject = cert.get("subject") if isinstance(cert.get("subject"), dict) else {}
    issuer = cert.get("issuer") if isinstance(cert.get("issuer"), dict) else {}
    revocations = []
    for r in cert.get("revocations") or []:
        if isinstance(r, dict):
            revocations.append({
                "by": r.get("by"),
                "revoked": bool(r.get("revoked")),
                "revocation_time": r.get("revocationTime"),
                "reason": r.get("reason"),
            })
    return {
        "serial": cert.get("serialNumber") or "",
        "subject": subject.get("commonName") or subject.get("dn") or "",
        "subject_dn": subject.get("dn") or "",
        "organization": subject.get("organization") or "",
        "issuer": issuer.get("commonName") or issuer.get("dn") or "",
        "issuer_dn": issuer.get("dn") or "",
        "not_before": cert.get("notBefore"),
        "not_after": cert.get("notAfter"),
        "key_usage": cert.get("keyUsage"),
        "sign_alg": cert.get("signAlg"),
        "valid": cert.get("valid"),
        "revocations": revocations,
    }


def normalize_verification(result: dict) -> dict:
    """Привести ответ /cms/verify к компактному виду для БД, аудита и UI."""
    signers = []
    for s in result.get("signers") or []:
        if not isinstance(s, dict):
            continue
        tsp = s.get("tsp") if isinstance(s.get("tsp"), dict) else None
        signers.append({
            "status": s.get("status"),
            "sub_indication": s.get("subIndication"),
            "message": s.get("message") or "",
            "ades_level": s.get("adesLevel"),
            "best_signature_time": s.get("bestSignatureTime"),
            "tsp": ({
                "gen_time": tsp.get("genTime"),
                "tsa": tsp.get("tsa"),
                "serial": tsp.get("serialNumber"),
                "policy": tsp.get("policy"),
            } if tsp else None),
            "certificates": [_cert_summary(c) for c in (s.get("certificates") or []) if isinstance(c, dict)],
        })
    return {
        "status": result.get("status"),
        "message": result.get("message") or "",
        "valid": bool(result.get("valid")),
        "signers": signers,
    }


def verify_cms(cms_b64: str, data_b64: str | None = None,
               revocation_check: tuple | list = ()) -> dict:
    """POST /cms/verify. revocation_check — подмножество {'OCSP', 'CRL'}."""
    cms_b64 = (cms_b64 or "").strip()
    if not cms_b64:
        raise NcanodeError("Не передана CMS-подпись (base64).")
    if len(cms_b64) > MAX_CMS_BYTES:
        raise NcanodeError("CMS-подпись слишком большая для проверки (лимит 2 МБ base64).")
    checks = [c for c in REVOCATION_CHECKS if c in {str(x).upper() for x in (revocation_check or [])}]
    payload: dict = {"cms": cms_b64, "revocationCheck": checks}
    if data_b64:
        payload["data"] = data_b64
    result = _http("POST", "/cms/verify", payload, timeout=max(api_timeout(), 20.0))
    if "valid" not in result or "signers" not in result:
        raise NcanodeError("NCANode вернул неожиданный ответ при проверке CMS: "
                           + str(result.get("message") or "нет полей valid/signers"))
    return normalize_verification(result)


def verify_and_normalize(cms_b64: str, data_b64: str | None = None,
                         revocation_check: tuple | list = ()) -> dict:
    return verify_cms(cms_b64, data_b64, revocation_check)


# ---------------------------------------------------------------------------
# Демо-подпись через NCANode (ТОЛЬКО демо-стенд, тестовый ключ)
# ---------------------------------------------------------------------------

def sign_cms(data: bytes, *, key_path: Path | None = None, password: str | None = None,
             alias: str | None = None, detached: bool = False, with_tsp: bool = False,
             cades_level: str | None = "B", timeout: float | None = None) -> str:
    """POST /cms/sign — сформировать CMS-подпись ключом из PKCS#12 (base64 → CMS base64)."""
    kp = Path(key_path) if key_path else demo_key_path()
    if not kp.is_file():
        raise NcanodeError(f"Тестовый ключ NCANode не найден: {kp}. "
                           "Запустите app/demo_keys/gen_demo_key.sh или укажите NCANODE_DEMO_KEY.")
    try:
        key_b64 = base64.b64encode(kp.read_bytes()).decode("ascii")
    except OSError as exc:
        raise NcanodeError(f"Не удалось прочитать тестовый ключ NCANode: {exc}") from exc
    signer = {
        "key": key_b64,
        "password": password if password is not None else demo_key_password(),
    }
    used_alias = alias if alias is not None else demo_key_alias()
    if used_alias:
        signer["keyAlias"] = used_alias
    payload: dict = {
        "signers": [signer],
        "data": base64.b64encode(data).decode("ascii"),
        "detached": bool(detached),
        "withTsp": bool(with_tsp),
    }
    if cades_level:
        payload["cadesLevel"] = cades_level
    resp = _http("POST", "/cms/sign", payload, timeout=timeout or max(api_timeout(), 30.0))
    cms = resp.get("cms")
    if not cms:
        raise NcanodeError("NCANode не вернул CMS-подпись: " + str(resp.get("message") or "пустой ответ"))
    return str(cms)


def sign_demo_intent(intent: str) -> dict:
    """Демо-режим: подписать signing intent тестовым ключом и проверить CMS через NCANode.

    Возвращает {'cms', 'cert_serial', 'verification_status', 'details'} либо
    бросает NcanodeError с понятной причиной. Ключ — тестовый, только для стенда.
    """
    cms = sign_cms(intent.encode("utf-8"), detached=False, cades_level="B")
    report = verify_and_normalize(cms, None, revocation_check=())
    signer = report["signers"][0] if report["signers"] else {}
    cert = signer["certificates"][0] if signer.get("certificates") else {}
    if not report["valid"]:
        reason = signer.get("message") or report.get("message") or "причина не указана"
        status = signer.get("status") or "INVALID"
        sub = signer.get("sub_indication")
        raise NcanodeError(f"NCANode не подтвердил CMS-подпись: {status}"
                           + (f" / {sub}" if sub else "") + f" — {reason}")
    serial = str(cert.get("serial") or "")
    details = {
        "provider": "ncanode",
        "url": base_url(),
        "valid": True,
        "demo_key": True,
        "ades_level": signer.get("ades_level"),
        "signer_status": signer.get("status"),
        "signer_message": signer.get("message") or "",
        "best_signature_time": signer.get("best_signature_time"),
        "cert_serial": serial,
        "cert_subject": cert.get("subject") or "",
        "cert_issuer": cert.get("issuer") or "",
        "cert_not_before": cert.get("not_before"),
        "cert_not_after": cert.get("not_after"),
        "revocation_check": [],
        "intent": intent,
    }
    return {"cms": cms, "cert_serial": serial, "verification_status": "valid", "details": details}
