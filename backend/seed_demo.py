from getpass import getpass

from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.database import engine
from backend.models import Organisation, User
from backend.security import hash_password

DEMO_ACCOUNTS = {
    "Demo Organisation A": [
        ("customer1.a@example.com", "customer"),
        ("customer2.a@example.com", "customer"),
        ("agent.a@example.com", "agent"),
        ("admin.a@example.com", "admin"),
    ],
    "Demo Organisation B": [
        ("customer.b@example.com", "customer"),
        ("agent.b@example.com", "agent"),
    ],
}


def seed_accounts(password: str):

    if len(password) < 12:
        raise ValueError("Use a demo password of at least 12 characters.")

    created_organisations = 0
    created_users = 0

    with Session(engine) as session:
        with session.begin():
            for organisation_name, accounts in DEMO_ACCOUNTS.items():
                organisation = session.execute(
                    select(Organisation).where(Organisation.name == organisation_name)
                ).scalar_one_or_none()

                if organisation is None:
                    organisation = Organisation(name=organisation_name)
                    session.add(organisation)
                    session.flush()
                    created_organisations += 1

                for email, role in accounts:
                    existing_user = session.execute(
                        select(User).where(User.email == email)
                    ).scalar_one_or_none()

                    if existing_user is not None:
                        if (
                            existing_user.organisation_id != organisation.id
                            or existing_user.role != role
                        ):
                            raise ValueError(
                                f"Existing account has unexpected settings: {email}"
                            )

                        continue

                    session.add(
                        User(
                            organisation_id=organisation.id,
                            email=email,
                            password_hash=hash_password(password),
                            role=role,
                        )
                    )
                    created_users += 1

    print(f"Created organisations: {created_organisations}")
    print(f"Created users: {created_users}")

    print("\nAvailable demo accounts:")
    for organisation_name, accounts in DEMO_ACCOUNTS.items():
        print(f"\n{organisation_name}")
        for email, role in accounts:
            print(f"  {email} — {role}")

    print("\nExisting accounts and passwords were left unchanged.")


def main():
    password = getpass("Password for new local demo accounts: ")
    seed_accounts(password)


if __name__ == "__main__":
    main()
