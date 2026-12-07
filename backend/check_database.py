from sqlalchemy import text

from backend.database import engine


def main():
    with engine.connect() as connection:
        result = connection.execute(text("SELECT current_database(), current_user"))

        print(result.one())


if __name__ == "__main__":
    main()
