import base64, json
from email.message import EmailMessage
from pathlib import Path
from google.auth.transport.requests import Request
from google.oauth2.credentials import Credentials
from google_auth_oauthlib.flow import InstalledAppFlow
from googleapiclient.discovery import build
from ..config import BASE_DIR, load_accounts

SCOPES=["https://www.googleapis.com/auth/gmail.modify"]

def account_cfg(key):
    for x in load_accounts().get("gmail",[]):
        if x.get("key")==key:
            return x
    raise KeyError(f"Gmail account '{key}' not found")

def _credentials(key, interactive=True):
    cfg=account_cfg(key)
    token=BASE_DIR/cfg["token_path"]
    token.parent.mkdir(parents=True,exist_ok=True)
    creds=None
    if token.exists():
        creds=Credentials.from_authorized_user_file(str(token),SCOPES)
    if creds and creds.expired and creds.refresh_token:
        creds.refresh(Request())
    if (not creds or not creds.valid) and interactive:
        cp=BASE_DIR/"credentials.json"
        if not cp.exists():
            raise FileNotFoundError("credentials.json not found in project root")
        flow=InstalledAppFlow.from_client_secrets_file(str(cp),SCOPES)
        creds=flow.run_local_server(port=0)
    if not creds or not creds.valid:
        raise RuntimeError("Gmail is not authorized")
    token.write_text(creds.to_json(),encoding="utf-8")
    return creds

def connect_account(key):
    creds=_credentials(key,interactive=True)
    service=build("gmail","v1",credentials=creds)
    profile=service.users().getProfile(userId="me").execute()
    print("Gmail connected:", profile.get("emailAddress"))

def send(key, to_email, subject, body, thread_id=None, in_reply_to=None):
    creds=_credentials(key,interactive=False)
    service=build("gmail","v1",credentials=creds)
    msg=EmailMessage()
    msg["To"]=to_email
    msg["Subject"]=subject
    if in_reply_to:
        msg["In-Reply-To"]=in_reply_to
        msg["References"]=in_reply_to
    msg.set_content(body)
    raw=base64.urlsafe_b64encode(msg.as_bytes()).decode()
    payload={"raw":raw}
    if thread_id: payload["threadId"]=thread_id
    res=service.users().messages().send(userId="me",body=payload).execute()
    return res.get("id")
