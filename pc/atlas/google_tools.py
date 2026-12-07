"""Atlas et le compte Google de son créateur : Gmail, Google Agenda, Google Drive.

Ces outils sont réservés à l'administrateur. Ils ne marchent qu'une fois le compte
Google connecté (bouton Google dans l'interface, sur le PC).
"""

import base64
import datetime
import functools
import html
import io
import mimetypes
import re
import secrets
from email.message import EmailMessage
from pathlib import Path

from . import attachments
from .accounts import GoogleNotConnected, google_credentials
from .config import OUTPUT_DIR, UPLOAD_DIR
from .tools import ToolOutput, tool

NOT_CONNECTED = ("Erreur : le compte Google n'est pas connecté (ou l'accès a expiré). Sur le PC, "
                 "clique sur ta photo / le bouton Google en haut d'Atlas pour le connecter.")


def _service(api: str, version: str):
    from googleapiclient.discovery import build
    return build(api, version, credentials=google_credentials(), cache_discovery=False)


def needs_google(func):
    """Transforme les erreurs Google en messages clairs pour l'IA."""
    @functools.wraps(func)
    def wrapper(*args, **kwargs):
        try:
            return func(*args, **kwargs)
        except GoogleNotConnected:
            return NOT_CONNECTED
        except Exception as e:
            status = getattr(getattr(e, "resp", None), "status", None)
            if status in (401, 403):
                return (f"Erreur : Google refuse l'accès ({status}). Vérifie que l'API est activée "
                        "dans Google Cloud et reconnecte le compte Google dans Atlas.")
            if status == 404:
                return "Erreur : élément introuvable (identifiant incorrect ?)."
            raise
    return wrapper


# =========================================================================== #
#  Gmail
# =========================================================================== #
def _headers(msg: dict) -> dict:
    return {h["name"].lower(): h["value"] for h in msg.get("payload", {}).get("headers", [])}


@tool("gmail_search",
      "Cherche dans les e-mails Gmail de l'utilisateur. Utilise la syntaxe de recherche Gmail : "
      "'is:unread', 'from:paul', 'subject:facture', 'newer_than:2d', 'has:attachment'... "
      "Sans requête : les derniers e-mails de la boîte de réception.",
      {"query": {"type": "string"},
       "max_results": {"type": "integer", "description": "1 à 25, 10 par défaut"}})
@needs_google
def gmail_search(query: str = "", max_results: int = 10):
    svc = _service("gmail", "v1")
    res = svc.users().messages().list(userId="me", q=query or "in:inbox",
                                      maxResults=max(1, min(max_results, 25))).execute()
    ids = [m["id"] for m in res.get("messages", [])]
    if not ids:
        return "Aucun e-mail trouvé."
    lines = []
    for mid in ids:
        m = svc.users().messages().get(userId="me", id=mid, format="metadata",
                                       metadataHeaders=["From", "Subject", "Date"]).execute()
        h = _headers(m)
        unread = " [NON LU]" if "UNREAD" in m.get("labelIds", []) else ""
        lines.append(f"- id={mid}{unread} | {h.get('date', '')} | De : {h.get('from', '?')} | "
                     f"Objet : {h.get('subject', '(sans objet)')} | {html.unescape(m.get('snippet', ''))}")
    return "\n".join(lines)


def _walk(part: dict, texts: list, htmls: list, files: list):
    mime = part.get("mimeType", "")
    data = part.get("body", {}).get("data")
    if part.get("filename"):
        files.append(part["filename"])
    elif data and mime == "text/plain":
        texts.append(base64.urlsafe_b64decode(data).decode("utf-8", "replace"))
    elif data and mime == "text/html":
        htmls.append(base64.urlsafe_b64decode(data).decode("utf-8", "replace"))
    for p in part.get("parts", []) or []:
        _walk(p, texts, htmls, files)


def _html_to_text(h: str) -> str:
    h = re.sub(r"(?is)<(script|style).*?</\1>", " ", h)
    h = re.sub(r"(?i)<br\s*/?>|</p>|</div>|</tr>|</h\d>", "\n", h)
    return html.unescape(re.sub(r"<[^>]+>", " ", h))


@tool("gmail_read", "Lit un e-mail complet (avec son identifiant donné par gmail_search).",
      {"message_id": {"type": "string"}}, required=("message_id",))
@needs_google
def gmail_read(message_id: str):
    m = _service("gmail", "v1").users().messages().get(userId="me", id=message_id,
                                                      format="full").execute()
    h = _headers(m)
    texts, htmls, files = [], [], []
    _walk(m.get("payload", {}), texts, htmls, files)
    body = "\n".join(texts) if texts else _html_to_text("\n".join(htmls))
    body = re.sub(r"\n\s*\n\s*\n+", "\n\n", body).strip()
    if len(body) > 15000:
        body = body[:15000] + "\n[… suite coupée]"
    out = (f"De : {h.get('from', '')}\nÀ : {h.get('to', '')}\nDate : {h.get('date', '')}\n"
           f"Objet : {h.get('subject', '')}\n")
    if files:
        out += "Pièces jointes : " + ", ".join(files) + "\n"
    return out + "\n" + body


@tool("gmail_send",
      "Envoie un e-mail depuis le compte Gmail de l'utilisateur (il confirmera avant l'envoi). "
      "Pour répondre à un e-mail, donne reply_to_message_id. Tu peux joindre des fichiers créés "
      "par Atlas (noms de fichiers de Documents/Atlas).",
      {"to": {"type": "string", "description": "Adresse(s) e-mail, séparées par des virgules"},
       "subject": {"type": "string"},
       "body": {"type": "string", "description": "Texte de l'e-mail"},
       "reply_to_message_id": {"type": "string"},
       "attach_files": {"type": "array", "items": {"type": "string"}}},
      required=("to", "subject", "body"), sensitive=True)
@needs_google
def gmail_send(to: str, subject: str, body: str, reply_to_message_id: str = "",
               attach_files: list | None = None):
    svc = _service("gmail", "v1")
    msg = EmailMessage()
    msg["To"] = to
    msg["Subject"] = subject
    thread_id = None
    if reply_to_message_id:
        orig = svc.users().messages().get(userId="me", id=reply_to_message_id, format="metadata",
                                          metadataHeaders=["Message-ID", "Subject"]).execute()
        h = _headers(orig)
        thread_id = orig.get("threadId")
        if h.get("message-id"):
            msg["In-Reply-To"] = h["message-id"]
            msg["References"] = h["message-id"]
    msg.set_content(body)
    for name in attach_files or []:
        p = OUTPUT_DIR / Path(name).name
        if not p.is_file():
            return f"Erreur : fichier à joindre introuvable dans Documents/Atlas : {name}"
        ctype = mimetypes.guess_type(p.name)[0] or "application/octet-stream"
        main, sub = ctype.split("/", 1)
        msg.add_attachment(p.read_bytes(), maintype=main, subtype=sub, filename=p.name)
    raw = base64.urlsafe_b64encode(msg.as_bytes()).decode()
    svc.users().messages().send(userId="me", body={"raw": raw, **({"threadId": thread_id} if thread_id else {})}).execute()
    return f"E-mail envoyé à {to}."


# =========================================================================== #
#  Google Agenda
# =========================================================================== #
def _calendar_tz(svc) -> str:
    try:
        return svc.calendars().get(calendarId="primary").execute().get("timeZone", "Europe/Paris")
    except Exception:
        return "Europe/Paris"


JOURS = ["lun.", "mar.", "mer.", "jeu.", "ven.", "sam.", "dim."]


def _fmt_event(e: dict) -> str:
    start = e.get("start", {})
    when = start.get("dateTime", start.get("date", ""))
    try:
        if "dateTime" in start:
            d = datetime.datetime.fromisoformat(when)
            when = f"{JOURS[d.weekday()]} {d:%d/%m %H:%M}"
        else:
            d = datetime.date.fromisoformat(when)
            when = f"{JOURS[d.weekday()]} {d:%d/%m} (journée)"
    except ValueError:
        pass
    place = f" @ {e['location']}" if e.get("location") else ""
    return f"- {when} : {e.get('summary', '(sans titre)')}{place} (id={e['id']})"


@tool("calendar_events",
      "Liste les rendez-vous de Google Agenda à venir.",
      {"days": {"type": "integer", "description": "Nombre de jours à regarder (7 par défaut)"},
       "query": {"type": "string", "description": "Mot à chercher dans les événements"}})
@needs_google
def calendar_events(days: int = 7, query: str = ""):
    svc = _service("calendar", "v3")
    now = datetime.datetime.now().astimezone()
    res = svc.events().list(calendarId="primary", timeMin=now.isoformat(),
                            timeMax=(now + datetime.timedelta(days=max(1, days))).isoformat(),
                            singleEvents=True, orderBy="startTime", maxResults=50,
                            **({"q": query} if query else {})).execute()
    items = res.get("items", [])
    if not items:
        return f"Aucun rendez-vous dans les {days} prochains jours."
    return "\n".join(_fmt_event(e) for e in items)


def _times(start: str, end: str, all_day: bool, tz: str) -> tuple[dict, dict]:
    if all_day:
        d = datetime.date.fromisoformat(start[:10])
        e = datetime.date.fromisoformat(end[:10]) if end else d
        return {"date": d.isoformat()}, {"date": (e + datetime.timedelta(days=1)).isoformat()}
    s = datetime.datetime.fromisoformat(start)
    e = datetime.datetime.fromisoformat(end) if end else s + datetime.timedelta(hours=1)
    return ({"dateTime": s.replace(tzinfo=None).isoformat(), "timeZone": tz},
            {"dateTime": e.replace(tzinfo=None).isoformat(), "timeZone": tz})


@tool("calendar_create_event",
      "Ajoute un rendez-vous dans Google Agenda. Dates au format AAAA-MM-JJTHH:MM (heure locale).",
      {"title": {"type": "string"},
       "start": {"type": "string", "description": "ex : 2026-12-08T14:30"},
       "end": {"type": "string", "description": "Optionnel (1 h après le début par défaut)"},
       "all_day": {"type": "boolean"},
       "location": {"type": "string"},
       "description": {"type": "string"}},
      required=("title", "start"))
@needs_google
def calendar_create_event(title: str, start: str, end: str = "", all_day: bool = False,
                          location: str = "", description: str = ""):
    svc = _service("calendar", "v3")
    s, e = _times(start, end, all_day, _calendar_tz(svc))
    body = {"summary": title, "start": s, "end": e}
    if location:
        body["location"] = location
    if description:
        body["description"] = description
    ev = svc.events().insert(calendarId="primary", body=body).execute()
    return "Rendez-vous ajouté : " + _fmt_event(ev)[2:]


@tool("calendar_update_event",
      "Modifie un rendez-vous (titre, horaires, lieu...). Si seul le début change, la durée est gardée.",
      {"event_id": {"type": "string"}, "title": {"type": "string"},
       "start": {"type": "string"}, "end": {"type": "string"},
       "location": {"type": "string"}, "description": {"type": "string"}},
      required=("event_id",))
@needs_google
def calendar_update_event(event_id: str, title: str = "", start: str = "", end: str = "",
                          location: str = "", description: str = ""):
    svc = _service("calendar", "v3")
    ev = svc.events().get(calendarId="primary", eventId=event_id).execute()
    patch = {}
    if title:
        patch["summary"] = title
    if location:
        patch["location"] = location
    if description:
        patch["description"] = description
    if start or end:
        tz = _calendar_tz(svc)
        all_day = "date" in ev.get("start", {})
        if start and not end and not all_day:  # on garde la durée
            old_s = datetime.datetime.fromisoformat(ev["start"]["dateTime"])
            old_e = datetime.datetime.fromisoformat(ev["end"]["dateTime"])
            end = (datetime.datetime.fromisoformat(start) + (old_e - old_s)).isoformat()
        s, e = _times(start or ev["start"].get("dateTime", ev["start"].get("date")),
                      end, all_day, tz)
        patch["start"], patch["end"] = s, e
    ev = svc.events().patch(calendarId="primary", eventId=event_id, body=patch).execute()
    return "Rendez-vous modifié : " + _fmt_event(ev)[2:]


@tool("calendar_delete_event", "Supprime un rendez-vous de Google Agenda.",
      {"event_id": {"type": "string"}, "title": {"type": "string", "description": "Pour la confirmation"}},
      required=("event_id",), sensitive=True)
@needs_google
def calendar_delete_event(event_id: str, title: str = ""):
    _service("calendar", "v3").events().delete(calendarId="primary", eventId=event_id).execute()
    return f"Rendez-vous supprimé{(' : ' + title) if title else ''}."


# =========================================================================== #
#  Google Drive
# =========================================================================== #
EXPORTS = {
    "application/vnd.google-apps.document": "text/plain",
    "application/vnd.google-apps.spreadsheet": "text/csv",
    "application/vnd.google-apps.presentation": "text/plain",
}


@tool("drive_search",
      "Cherche des fichiers dans Google Drive (par nom ou contenu). Sans requête : les fichiers "
      "modifiés récemment.",
      {"query": {"type": "string"}, "max_results": {"type": "integer"}})
@needs_google
def drive_search(query: str = "", max_results: int = 10):
    svc = _service("drive", "v3")
    params = {"pageSize": max(1, min(max_results, 30)),
              "fields": "files(id,name,mimeType,modifiedTime,webViewLink)"}
    if query:
        q = query.replace("\\", "\\\\").replace("'", "\\'")
        params["q"] = f"(name contains '{q}' or fullText contains '{q}') and trashed = false"
    else:
        params["q"] = "trashed = false"
        params["orderBy"] = "modifiedTime desc"
    files = svc.files().list(**params).execute().get("files", [])
    if not files:
        return "Aucun fichier trouvé dans Drive."
    return "\n".join(f"- {f['name']} | id={f['id']} | {f['mimeType'].split('.')[-1]} | "
                     f"modifié {f.get('modifiedTime', '')[:10]} | {f.get('webViewLink', '')}"
                     for f in files)


@tool("drive_read", "Lit le contenu d'un fichier Google Drive (Docs, Sheets, PDF, Word, image...).",
      {"file_id": {"type": "string"}}, required=("file_id",))
@needs_google
def drive_read(file_id: str):
    from googleapiclient.http import MediaIoBaseDownload
    svc = _service("drive", "v3")
    meta = svc.files().get(fileId=file_id, fields="name,mimeType,size").execute()
    mime, name = meta["mimeType"], meta["name"]
    if mime in EXPORTS:
        data = svc.files().export(fileId=file_id, mimeType=EXPORTS[mime]).execute()
        text = data.decode("utf-8", "replace") if isinstance(data, bytes) else str(data)
        return f"Contenu de « {name} » :\n" + text[:20000]
    if mime.startswith("application/vnd.google-apps"):
        return f"« {name} » est un fichier Google ({mime.split('.')[-1]}) qui ne se lit pas en texte."
    if int(meta.get("size", 0)) > 30 * 1024 * 1024:
        return f"« {name} » est trop gros pour être lu (plus de 30 Mo)."
    buf = io.BytesIO()
    dl = MediaIoBaseDownload(buf, svc.files().get_media(fileId=file_id))
    done = False
    while not done:
        _, done = dl.next_chunk()
    path = UPLOAD_DIR / f"{secrets.token_hex(5)}_{Path(name).name}"
    path.write_bytes(buf.getvalue())
    if attachments.kind_of(path) == "image":
        return ToolOutput(f"Voici l'image « {name} » de Drive.", image=path)
    return f"Contenu de « {name} » :\n" + attachments.extract_text(path, 20000)


@tool("drive_upload",
      "Enregistre dans Google Drive (dossier « Atlas ») un fichier créé par Atlas.",
      {"filename": {"type": "string", "description": "Nom du fichier dans Documents/Atlas"}},
      required=("filename",))
@needs_google
def drive_upload(filename: str):
    from googleapiclient.http import MediaFileUpload
    p = OUTPUT_DIR / Path(filename).name
    if not p.is_file():
        return f"Erreur : fichier introuvable dans Documents/Atlas : {filename}"
    svc = _service("drive", "v3")
    found = svc.files().list(q="name = 'Atlas' and mimeType = 'application/vnd.google-apps.folder' "
                               "and trashed = false", fields="files(id)").execute().get("files", [])
    folder = found[0]["id"] if found else svc.files().create(
        body={"name": "Atlas", "mimeType": "application/vnd.google-apps.folder"}, fields="id").execute()["id"]
    f = svc.files().create(body={"name": p.name, "parents": [folder]},
                           media_body=MediaFileUpload(str(p), mimetype=mimetypes.guess_type(p.name)[0]),
                           fields="id,webViewLink").execute()
    return f"« {p.name} » enregistré dans Google Drive (dossier Atlas) : {f.get('webViewLink', '')}"
