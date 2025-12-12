import os, json
from fastapi import FastAPI, HTTPException
from fastapi.responses import RedirectResponse
from pydantic import BaseModel
from dateutil.parser import isoparse

import redis
from google_auth_oauthlib.flow import Flow
from google.oauth2.credentials import Credentials
from googleapiclient.discovery import build

app = FastAPI()

SCOPES = ["https://www.googleapis.com/auth/calendar"]
CALENDAR_ID = "primary"

GOOGLE_CLIENT_ID = os.environ["GOOGLE_CLIENT_ID"]
GOOGLE_CLIENT_SECRET = os.environ["GOOGLE_CLIENT_SECRET"]
REDIRECT_URI = os.environ["REDIRECT_URI"]  # es: https://<service>.onrender.com/auth/google/callback
REDIS_URL = os.environ["REDIS_URL"]        # preso da Render Key Value (internal connection string)

rdb = redis.Redis.from_url(REDIS_URL, decode_responses=True)
TOKEN_KEY = "google_calendar_token_json"

def client_config():
    return {
        "web": {
            "client_id": GOOGLE_CLIENT_ID,
            "client_secret": GOOGLE_CLIENT_SECRET,
            "auth_uri": "https://accounts.google.com/o/oauth2/auth",
            "token_uri": "https://oauth2.googleapis.com/token",
        }
    }

def load_creds() -> Credentials:
    raw = rdb.get(TOKEN_KEY)
    if not raw:
        raise HTTPException(401, "Non autorizzato: apri /auth/google una volta per collegare Google.")
    return Credentials.from_authorized_user_info(json.loads(raw), SCOPES)

def save_creds(creds: Credentials):
    rdb.set(TOKEN_KEY, creds.to_json())

def calendar_service():
    creds = load_creds()
    return build("calendar", "v3", credentials=creds)

@app.get("/health")
def health():
    return {"ok": True}

@app.get("/auth/google")
def auth_google():
    flow = Flow.from_client_config(client_config(), scopes=SCOPES, redirect_uri=REDIRECT_URI)
    url, _ = flow.authorization_url(access_type="offline", prompt="consent", include_granted_scopes="true")
    return RedirectResponse(url)

@app.get("/auth/google/callback")
def auth_google_callback(code: str):
    flow = Flow.from_client_config(client_config(), scopes=SCOPES, redirect_uri=REDIRECT_URI)
    flow.fetch_token(code=code)
    save_creds(flow.credentials)
    return {"authorized": True}

@app.get("/calendar/list")
def list_events(time_min: str | None = None, time_max: str | None = None, max_results: int = 10):
    svc = calendar_service()
    if time_min is None:
        from datetime import datetime
        time_min = datetime.now().astimezone().isoformat()
    events = svc.events().list(
        calendarId=CALENDAR_ID,
        timeMin=time_min,
        timeMax=time_max,
        maxResults=max_results,
        singleEvents=True,
        orderBy="startTime",
    ).execute()
    return {"items": events.get("items", [])}

class CreateEvent(BaseModel):
    title: str
    start: str
    end: str
    description: str | None = None
    location: str | None = None

@app.post("/calendar/create")
def create_event(ev: CreateEvent):
    svc = calendar_service()
    # valida ISO
    isoparse(ev.start); isoparse(ev.end)
    body = {
        "summary": ev.title,
        "description": ev.description,
        "location": ev.location,
        "start": {"dateTime": ev.start},
        "end": {"dateTime": ev.end},
    }
    created = svc.events().insert(calendarId=CALENDAR_ID, body=body).execute()
    return {"eventId": created.get("id"), "htmlLink": created.get("htmlLink")}

class DeleteEvent(BaseModel):
    event_id: str

@app.post("/calendar/delete")
def delete_event(req: DeleteEvent):
    svc = calendar_service()
    svc.events().delete(calendarId=CALENDAR_ID, eventId=req.event_id).execute()
    return {"deleted": True, "eventId": req.event_id}
