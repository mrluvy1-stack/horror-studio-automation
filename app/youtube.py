"""YouTube upload adapter. Requires owner OAuth consent and private token storage."""
from pathlib import Path
from google_auth_oauthlib.flow import InstalledAppFlow
from googleapiclient.discovery import build
from googleapiclient.http import MediaFileUpload

SCOPES = ["https://www.googleapis.com/auth/youtube.upload"]

def authorize(client_secrets: str, token_file: str):
    token = Path(token_file)
    creds = None
    if token.exists():
        from google.oauth2.credentials import Credentials
        creds = Credentials.from_authorized_user_file(str(token), SCOPES)
    if not creds or not creds.valid:
        flow = InstalledAppFlow.from_client_secrets_file(client_secrets, SCOPES)
        creds = flow.run_console()
        token.parent.mkdir(parents=True, exist_ok=True)
        token.write_text(creds.to_json())
    return build("youtube", "v3", credentials=creds)

def upload_video(youtube, video_path: str, title: str, description: str, tags: list[str], privacy: str = "private"):
    body = {"snippet":{"title":title,"description":description,"tags":tags,"categoryId":"24"},
            "status":{"privacyStatus":privacy,"selfDeclaredMadeForKids":False}}
    media = MediaFileUpload(video_path, chunksize=-1, resumable=True)
    return youtube.videos().insert(part="snippet,status", body=body, media_body=media).execute()
