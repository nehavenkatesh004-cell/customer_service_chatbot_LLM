"""Role-based access control with an audit trail.

Tokens map to users and roles (config: security.tokens). Every check, allowed
or denied, is written to the audit log so unauthorised attempts are visible in
monitoring.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime

from ..config import Settings, get_settings


class AccessDenied(PermissionError):
    pass


@dataclass
class Principal:
    user: str
    role: str

    @property
    def is_anonymous(self) -> bool:
        return self.role == "anonymous"


ANONYMOUS = Principal("anonymous", "anonymous")


@dataclass
class AccessController:
    settings: Settings = field(default_factory=get_settings)
    audit_log: list[dict] = field(default_factory=list)
    monitor: object | None = None

    def authenticate(self, token: str | None) -> Principal:
        if not token:
            return ANONYMOUS
        entry = (self.settings.get("security.tokens") or {}).get(token)
        if not entry:
            self._audit("authenticate", "unknown-token", False, "invalid token")
            raise AccessDenied("Invalid or expired token")
        return Principal(entry["user"], entry["role"])

    def permissions(self, principal: Principal) -> set[str]:
        return set((self.settings.get("security.roles") or {}).get(principal.role, []))

    def allowed_access_levels(self, principal: Principal) -> set[str]:
        levels = self.settings.get("security.access_levels") or {}
        return set(levels.get(principal.role, levels.get("anonymous", ["public"])))

    def can(self, principal: Principal, permission: str) -> bool:
        return permission in self.permissions(principal)

    def require(self, principal: Principal | str | None, permission: str) -> Principal:
        if not isinstance(principal, Principal):
            principal = self.authenticate(principal)
        ok = self.can(principal, permission)
        self._audit(permission, principal.user, ok, "" if ok else f"role '{principal.role}' lacks {permission}")
        if not ok:
            if self.monitor is not None:
                self.monitor.record_event("unauthorised_access", {"user": principal.user, "permission": permission})
            raise AccessDenied(f"{principal.user} is not allowed to perform {permission}")
        return principal

    def _audit(self, action: str, user: str, allowed: bool, reason: str) -> None:
        self.audit_log.append({
            "time": datetime.now().isoformat(timespec="seconds"),
            "action": action, "user": user, "allowed": allowed, "reason": reason,
        })
