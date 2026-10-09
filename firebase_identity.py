import json
import os
from typing import Any

import firebase_admin
from firebase_admin import auth, credentials


class FirebaseConfigurationError(RuntimeError):
    pass


class FirebaseTokenError(ValueError):
    pass


class FirebaseVerificationUnavailable(RuntimeError):
    pass


def _firebase_app() -> firebase_admin.App:
    try:
        return firebase_admin.get_app()
    except ValueError:
        pass

    service_account_json = os.getenv("FIREBASE_SERVICE_ACCOUNT_JSON", "").strip()
    if not service_account_json:
        raise FirebaseConfigurationError(
            "Firebase Authentication is not configured on this server."
        )
    try:
        service_account = json.loads(service_account_json)
    except json.JSONDecodeError as exc:
        raise FirebaseConfigurationError(
            "FIREBASE_SERVICE_ACCOUNT_JSON must contain valid service-account JSON."
        ) from exc
    if not isinstance(service_account, dict) or not service_account.get("project_id"):
        raise FirebaseConfigurationError(
            "Firebase service-account JSON must include a project_id."
        )

    try:
        return firebase_admin.initialize_app(
            credentials.Certificate(service_account),
            {"projectId": service_account["project_id"]},
        )
    except (ValueError, firebase_admin.exceptions.FirebaseError) as exc:
        raise FirebaseConfigurationError(
            "Firebase Authentication server credentials are invalid."
        ) from exc


def verify_firebase_id_token(token: str) -> dict[str, Any]:
    try:
        return auth.verify_id_token(token, app=_firebase_app(), check_revoked=True)
    except (ValueError, auth.InvalidIdTokenError) as exc:
        raise FirebaseTokenError("Firebase ID token is invalid or expired.") from exc
    except firebase_admin.exceptions.FirebaseError as exc:
        raise FirebaseVerificationUnavailable(
            "Firebase token verification is temporarily unavailable."
        ) from exc
