from dataclasses import dataclass, field

from fastapi import Depends, HTTPException, status

from app.db.models import User


@dataclass
class CurrentUser:
    id: int
    email: str
    role: str
    # {(schema, table)}; table "*" = whole schema
    grants: set[tuple[str, str]] = field(default_factory=set)

    def can_access(self, schema: str, table: str) -> bool:
        return (schema, "*") in self.grants or (schema, table) in self.grants

    def allowed_schemas(self) -> set[str]:
        return {s for s, _ in self.grants}


def to_current_user(user: User) -> CurrentUser:
    return CurrentUser(
        id=user.id,
        email=user.email,
        role=user.role.name,
        grants={(p.schema_name, p.table_name) for p in user.role.permissions},
    )


def require_roles(*roles: str):
    """Dependency factory: restrict an endpoint to the given roles."""
    from app.api.deps import get_current_user  # local import avoids cycle

    async def checker(user: CurrentUser = Depends(get_current_user)) -> CurrentUser:
        if user.role not in roles:
            raise HTTPException(status.HTTP_403_FORBIDDEN, "Insufficient role")
        return user

    return checker
