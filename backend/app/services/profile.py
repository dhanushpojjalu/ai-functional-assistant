from sqlalchemy import text

from app.access_models import Permission
from app.profile_models import OwnProfile
from app.services import access

_DETAILS = ("name", "phone_number", "designation", "department")
_VISIBLE = """p.id=:actor AND p.status='APPROVED' AND EXISTS (
    SELECT 1 FROM auth.users u WHERE u.id=p.id AND u.email_confirmed_at IS NOT NULL AND u.email IS NOT NULL
)"""


def details(connection, actor, changes=None):
    access.require_permission(actor, Permission.PROJECT_READ)
    fields = changes.model_dump(exclude_unset=True) if changes is not None else {}
    params = {"actor": actor.id, **fields}
    if changes is not None:
        assignment = ", ".join(f"{key}=:{key}" for key in _DETAILS if key in fields)
        operation = text(f"""
            UPDATE afa.profiles p SET {assignment}, updated_at=clock_timestamp()
            WHERE {_VISIBLE} RETURNING p.*
        """)
    else:
        operation = text(f"SELECT p.* FROM afa.profiles p WHERE {_VISIBLE}")
    row = connection.execute(operation, params).mappings().one_or_none()
    if row is None:
        raise access.AccessDenied("An approved account is required.")
    return OwnProfile.model_validate(row)
