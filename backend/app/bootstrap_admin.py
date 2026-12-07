"""Bootstrap the first approved administrator from a verified Supabase user."""

import argparse
from uuid import UUID

from sqlalchemy.exc import SQLAlchemyError

from app.config import Settings
from app.database import create_database_engine
from app.services.access import AccessConflict, AccessDenied, bootstrap_admin


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--user-id", type=UUID, required=True, help="Verified Auth user ID from the Supabase dashboard.")
    parser.add_argument("--confirm", type=UUID, required=True, help="Repeat the target user ID to confirm.")
    args = parser.parse_args()
    if args.user_id != args.confirm:
        parser.error("The confirmation must exactly match the target user ID.")

    engine = None
    try:
        engine = create_database_engine(Settings())
        with engine.begin() as connection:
            bootstrap_admin(connection, args.user_id)
    except (AccessDenied, AccessConflict) as error:
        print(error)
        return 1
    except (SQLAlchemyError, ValueError):
        print("Bootstrap failed. Check database configuration and the Alembic revision.")
        return 1
    finally:
        if engine is not None:
            engine.dispose()
    print("The selected account is an approved administrator.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
