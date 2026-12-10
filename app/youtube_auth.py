"""One-time interactive YouTube OAuth setup command.

Run inside the publisher container with the owner's OAuth client file mounted.
The resulting refresh token is stored with owner-only permissions in /data.
"""
from app.config import settings
from app.youtube import authorize


def main():
    authorize(settings.youtube_client_secrets_file, settings.youtube_token_file)
    print("YouTube authorization completed. The publisher can now schedule uploads.")


if __name__ == "__main__":
    main()
