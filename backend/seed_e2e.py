from backend.database import engine
from backend.seed_demo import seed_accounts

E2E_PASSWORD = "playwright-test-only"


def main():
    if engine.url.database != "supportdesk_e2e":
        raise RuntimeError("E2E accounts can only be seeded in supportdesk_e2e.")

    seed_accounts(E2E_PASSWORD)


if __name__ == "__main__":
    main()
