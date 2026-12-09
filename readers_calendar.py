#!/usr/bin/env python3
"""Reader's Calendar — a black-and-white, text-only desktop calendar on CalDAV
(Infomaniak, Nextcloud, Radicale…). The landscape design of the Android app: month grid and
navigation on the left, agenda / week grid / event page on the right. PyQt5 + requests +
python-dateutil, one file. MIT licence."""

import json
from collections import namedtuple
import re
import os
import shutil
import signal
import subprocess
import sys
import tempfile
import threading
import unicodedata
import uuid
from datetime import date, datetime, timedelta
from urllib.parse import urljoin

from PyQt5 import QtCore, QtGui, QtNetwork, QtWidgets

# macOS and Windows: trust the certificates the system trusts (a Nextcloud or Radicale under a
# private authority added to the Keychain), not only the list requests carries. Before requests is
# imported, since it prepares its TLS context at import. Linux already reads the system's list;
# without truststore (a distribution's Python) everything stays as it was.
if sys.platform in ("darwin", "win32"):
    try:
        import truststore
        truststore.inject_into_ssl()
    except Exception:
        pass

# the module next to this file first; the installed copy only as a fallback
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.append("/usr/lib/readers-calendar")
import caldav_events as ce  # noqa: E402
import google_calendar as gc  # noqa: E402
import assistant as ai  # noqa: E402


APP = "readers-calendar"
VERSION = "1.21.0"


def _config_dir():
    """The settings folder, one place per desktop. Linux keeps the XDG folder it has always
    used; Windows and macOS take the per-user folder of the system, the one place where a
    password stays out of another account's reach."""
    if sys.platform == "win32":
        return os.path.join(os.environ.get("APPDATA") or os.path.expanduser("~"), "Readers Calendar")
    if sys.platform == "darwin":
        return os.path.expanduser("~/Library/Application Support/" + APP)
    return os.path.join(os.environ.get("XDG_CONFIG_HOME", os.path.expanduser("~/.config")), APP)


CONFIG_DIR = _config_dir()
CONFIG_FILE = os.path.join(CONFIG_DIR, "config.json")
SYNC_MINUTES = 5
LOCAL = ce.LOCAL


# ------------------------------------------------------------------------------------------
# Six languages, the English text as the key (the launcher's languages: en, fr, de, es, pt, ru)
# ------------------------------------------------------------------------------------------

_TR = {
 "fr": {"show more calendars": "afficher plus d'agendas", "Google account": "compte Google", "client ID": "ID client", "client secret": "secret client", "connect the Google account": "connecter le compte Google", "forget the Google account": "oublier le compte Google", "waiting for the browser…": "en attente du navigateur…", "Google account connected": "compte Google connecté", "Google: %1": "Google : %1", "workdays": "jours ouvrés", "opens on": "s'ouvre sur", "today · ": "aujourd'hui · ", "tomorrow · ": "demain · ", "all day": "toute la journée", "cancel": "annuler", "ok": "ok", "date": "date", "does not repeat": "ne se répète pas", "every day": "chaque jour", "every week": "chaque semaine", "every month": "chaque mois", "every year": "chaque année",
        "no reminder": "pas de rappel", "at the time of the event": "à l'heure de l'événement", "%1 minutes before": "%1 minutes avant", "%1 hours before": "%1 heures avant", "%1 days before": "%1 jours avant",
        "agenda": "agenda", "day": "jour", "week": "semaine", "+ new event": "+ nouvel événement", "server": "serveur", "username": "identifiant", "app password": "mot de passe d'application", "feeds": "flux", "connect": "se connecter",
        "not connected — Ctrl+, to set up": "non connecté — Ctrl+, pour configurer", "connecting…": "connexion…", "  (read only)": "  (lecture seule)", "syncing…": "synchronisation…", "synced %1": "synchronisé %1", "nothing planned": "rien de prévu", "show more days": "afficher plus de jours", "today": "aujourd'hui",
        "repeats": "se répète", "repeats (custom rule)": "se répète (règle personnalisée)", " · read-only": " · lecture seule", "next": "suivant", "← back": "← retour", "edit": "modifier", "delete": "supprimer", " the whole series": " toute la série", "move the whole series": "déplacer toute la série", "move this and the following events": "déplacer celui-ci et les suivants", "edit this and the following events": "modifier celui-ci et les suivants", "delete this and the following events": "supprimer celui-ci et les suivants", "delete the whole series": "supprimer toute la série", "deleting…": "suppression…", "this event comes from a read-only feed": "cet événement vient d'un flux en lecture seule", "no writable calendar": "aucun agenda modifiable", "%1 copied": "%1 copié", "%1 feeds": "%1 flux", "accounts": "comptes", "at set times": "à heures fixes", "black on white": "noir sur blanc", "white on black": "blanc sur noir", "colours": "couleurs", "default calendar": "agenda par défaut", "default reminder": "rappel par défaut", "ends another day": "se termine un autre jour", "first day of the week": "premier jour de la semaine", "look": "apparence", "monday": "lundi", "sunday": "dimanche", "month": "mois", "no event found": "aucun événement trouvé", "past": "passés", "upcoming": "à venir", "read only": "lecture seule", "search": "chercher", "search events: title, place, notes": "chercher un événement : titre, lieu, notes", "searching further…": "recherche plus loin…", "settings": "réglages", "sync now": "synchroniser", "text size": "taille du texte", "time": "heure", "← cancel": "← annuler", "Google: the event changed elsewhere — shown again as it is now": "Google : l'événement a changé ailleurs — le voici tel qu'il est maintenant", "change the length of only this event": "changer la durée de cet événement seulement", "change the length of this and the following events": "changer la durée de celui-ci et des suivants", "change the length of the whole series": "changer la durée de toute la série", "move only this event": "déplacer seulement cet événement", "edit only this event": "modifier seulement cet événement", "edit the whole series": "modifier toute la série", "delete only this event": "supprimer seulement cet événement", "part of a series": "fait partie d'une série", "this calendar is read-only": "cet agenda est en lecture seule", "Google: connect the account again (Ctrl+,) to edit its events": "Google : reconnectez le compte (Ctrl+,) pour modifier ses événements", "connected read-only — forget, then connect again to edit": "connecté en lecture seule — oubliez, puis reconnectez pour modifier", "Google Calendar, read and write, with your own OAuth client: console.cloud.google.com › new project › APIs & Services › enable the\nGoogle Calendar API › OAuth consent screen (external, yourself as test user, then Publish app: in Testing, Google asks you to connect\nagain every 7 days) › Credentials › OAuth client ID, type Desktop app. Copy the ID and the secret here, then connect: the browser\nopens on Google (\"Google hasn't verified this app\": Advanced › continue — it is your own client) and comes back by itself.": "Google Agenda, lecture et écriture, avec votre propre client OAuth : console.cloud.google.com › nouveau projet › API et services › activer\nl'API Google Calendar › écran de consentement OAuth (externe, vous-même comme testeur, puis Publier l'application : en mode Test, Google\ndemande de reconnecter tous les 7 jours) › Identifiants › ID client OAuth, type Application de bureau. Copiez l'ID et le secret ici, puis\nconnectez : le navigateur s'ouvre sur Google (« Google n'a pas validé cette application » : Paramètres avancés › continuer — c'est votre\npropre client) et revient tout seul.",
        "title": "titre", "all day: ": "toute la journée : ", "on": "oui", "off": "non", "starts": "début", "start time": "heure de début", "ends": "fin", "end time": "heure de fin", "calendar": "agenda", "reminder": "rappel", "repeat": "répétition", "location": "lieu", "description": "description",
        "save": "enregistrer", "the end is before the start": "la fin est avant le début", "saving…": "enregistrement…", "start time (hh:mm)": "heure de début (hh:mm)", "end time (hh:mm)": "heure de fin (hh:mm)",
        "CalDAV calendars. Infomaniak: https://sync.infomaniak.com, username like AB12345,\nan application password if two-factor authentication is on. Nextcloud, Radicale… work too.": "Agendas CalDAV. Infomaniak : https://sync.infomaniak.com, identifiant du type AB12345,\nun mot de passe d'application si la double authentification est active. Nextcloud, Radicale… fonctionnent aussi.",
        "Read-only feeds, one per line as  name | address  (.ics or webcal). Google Calendar: the calendar's\nsettings › Integrate calendar › Secret address in iCal format. They show alongside the CalDAV calendars.": "Flux en lecture seule, un par ligne sous la forme  nom | adresse  (.ics ou webcal). Google Agenda : paramètres de\nl'agenda › Intégrer l'agenda › Adresse secrète au format iCal. Ils s'affichent à côté des agendas CalDAV.",
        "Pierre Gallaz · developed with Claude Code": "Pierre Gallaz · développé avec Claude Code"},
 "de": {"show more calendars": "weitere Kalender anzeigen", "Google account": "Google-Konto", "client ID": "Client-ID", "client secret": "Client-Geheimnis", "connect the Google account": "Google-Konto verbinden", "forget the Google account": "Google-Konto vergessen", "waiting for the browser…": "warte auf den Browser…", "Google account connected": "Google-Konto verbunden", "Google: %1": "Google: %1", "workdays": "Werktage", "opens on": "öffnet mit", "today · ": "heute · ", "tomorrow · ": "morgen · ", "all day": "ganztägig", "cancel": "abbrechen", "ok": "ok", "date": "Datum", "does not repeat": "einmalig", "every day": "täglich", "every week": "wöchentlich", "every month": "monatlich", "every year": "jährlich",
        "no reminder": "keine Erinnerung", "at the time of the event": "zum Zeitpunkt des Termins", "%1 minutes before": "%1 Minuten vorher", "%1 hours before": "%1 Stunden vorher", "%1 days before": "%1 Tage vorher",
        "agenda": "Agenda", "day": "Tag", "week": "Woche", "+ new event": "+ neuer Termin", "server": "Server", "username": "Benutzername", "app password": "App-Passwort", "feeds": "Feeds", "connect": "verbinden",
        "not connected — Ctrl+, to set up": "nicht verbunden — Strg+, zum Einrichten", "connecting…": "verbinde…", "  (read only)": "  (nur lesen)", "syncing…": "synchronisiere…", "synced %1": "synchronisiert %1", "nothing planned": "nichts geplant", "show more days": "mehr Tage zeigen", "today": "heute",
        "repeats": "wiederholt sich", "repeats (custom rule)": "wiederholt sich (eigene Regel)", " · read-only": " · schreibgeschützt", "next": "nächster", "← back": "← zurück", "edit": "bearbeiten", "delete": "löschen", " the whole series": " die ganze Serie", "move the whole series": "die ganze Serie verschieben", "move this and the following events": "diesen und die folgenden verschieben", "edit this and the following events": "diesen und die folgenden bearbeiten", "delete this and the following events": "diesen und die folgenden löschen", "delete the whole series": "die ganze Serie löschen", "deleting…": "lösche…", "this event comes from a read-only feed": "dieser Termin stammt aus einem Nur-Lese-Feed", "no writable calendar": "kein beschreibbarer Kalender", "%1 copied": "%1 kopiert", "%1 feeds": "%1 Feeds", "accounts": "Konten", "at set times": "mit Uhrzeit", "black on white": "Schwarz auf Weiß", "white on black": "Weiß auf Schwarz", "colours": "Farben", "default calendar": "Standardkalender", "default reminder": "Standarderinnerung", "ends another day": "endet an einem anderen Tag", "first day of the week": "erster Tag der Woche", "look": "Aussehen", "monday": "Montag", "sunday": "Sonntag", "month": "Monat", "no event found": "kein Termin gefunden", "past": "vergangen", "upcoming": "bevorstehend", "read only": "schreibgeschützt", "search": "suchen", "search events: title, place, notes": "Termine suchen: Titel, Ort, Notizen", "searching further…": "suche weiter…", "settings": "Einstellungen", "sync now": "jetzt synchronisieren", "text size": "Textgröße", "time": "Uhrzeit", "← cancel": "← abbrechen", "Google: the event changed elsewhere — shown again as it is now": "Google: der Termin wurde anderswo geändert — hier sein aktueller Stand", "change the length of only this event": "nur die Dauer dieses Termins ändern", "change the length of this and the following events": "die Dauer dieses und der folgenden ändern", "change the length of the whole series": "die Dauer der ganzen Serie ändern", "move only this event": "nur diesen Termin verschieben", "edit only this event": "nur diesen Termin bearbeiten", "edit the whole series": "die ganze Serie bearbeiten", "delete only this event": "nur diesen Termin löschen", "part of a series": "Teil einer Serie", "this calendar is read-only": "dieser Kalender ist schreibgeschützt", "Google: connect the account again (Ctrl+,) to edit its events": "Google: Konto erneut verbinden (Strg+,), um Termine zu bearbeiten", "connected read-only — forget, then connect again to edit": "nur lesend verbunden — vergessen, dann erneut verbinden, um zu bearbeiten", "Google Calendar, read and write, with your own OAuth client: console.cloud.google.com › new project › APIs & Services › enable the\nGoogle Calendar API › OAuth consent screen (external, yourself as test user, then Publish app: in Testing, Google asks you to connect\nagain every 7 days) › Credentials › OAuth client ID, type Desktop app. Copy the ID and the secret here, then connect: the browser\nopens on Google (\"Google hasn't verified this app\": Advanced › continue — it is your own client) and comes back by itself.": "Google Kalender, lesen und schreiben, mit eigenem OAuth-Client: console.cloud.google.com › neues Projekt › APIs & Dienste › Google Calendar API\naktivieren › OAuth-Zustimmungsbildschirm (extern, Sie selbst als Tester, dann App veröffentlichen: im Testmodus verlangt Google alle 7 Tage\neine neue Verbindung) › Anmeldedaten › OAuth-Client-ID, Typ Desktop-App. ID und Geheimnis hier eintragen, dann verbinden: der Browser öffnet\nGoogle („Google hat diese App nicht überprüft“: Erweitert › weiter — es ist Ihr eigener Client) und kommt von selbst zurück.",
        "title": "Titel", "all day: ": "ganztägig: ", "on": "an", "off": "aus", "starts": "beginnt", "start time": "Beginn", "ends": "endet", "end time": "Ende", "calendar": "Kalender", "reminder": "Erinnerung", "repeat": "Wiederholung", "location": "Ort", "description": "Beschreibung",
        "save": "speichern", "the end is before the start": "das Ende liegt vor dem Beginn", "saving…": "speichere…", "start time (hh:mm)": "Beginn (hh:mm)", "end time (hh:mm)": "Ende (hh:mm)",
        "CalDAV calendars. Infomaniak: https://sync.infomaniak.com, username like AB12345,\nan application password if two-factor authentication is on. Nextcloud, Radicale… work too.": "CalDAV-Kalender. Infomaniak: https://sync.infomaniak.com, Benutzername wie AB12345,\nein App-Passwort bei Zwei-Faktor-Anmeldung. Nextcloud, Radicale… gehen ebenso.",
        "Read-only feeds, one per line as  name | address  (.ics or webcal). Google Calendar: the calendar's\nsettings › Integrate calendar › Secret address in iCal format. They show alongside the CalDAV calendars.": "Nur-Lese-Feeds, je Zeile  Name | Adresse  (.ics oder webcal). Google Kalender: Einstellungen des\nKalenders › Kalender integrieren › Privatadresse im iCal-Format. Sie erscheinen neben den CalDAV-Kalendern.",
        "Pierre Gallaz · developed with Claude Code": "Pierre Gallaz · entwickelt mit Claude Code"},
 "es": {"show more calendars": "mostrar más calendarios", "Google account": "cuenta de Google", "client ID": "ID de cliente", "client secret": "secreto de cliente", "connect the Google account": "conectar la cuenta de Google", "forget the Google account": "olvidar la cuenta de Google", "waiting for the browser…": "esperando al navegador…", "Google account connected": "cuenta de Google conectada", "Google: %1": "Google: %1", "workdays": "días laborables", "opens on": "se abre en", "today · ": "hoy · ", "tomorrow · ": "mañana · ", "all day": "todo el día", "cancel": "cancelar", "ok": "ok", "date": "fecha", "does not repeat": "no se repite", "every day": "cada día", "every week": "cada semana", "every month": "cada mes", "every year": "cada año",
        "no reminder": "sin recordatorio", "at the time of the event": "a la hora del evento", "%1 minutes before": "%1 minutos antes", "%1 hours before": "%1 horas antes", "%1 days before": "%1 días antes",
        "agenda": "agenda", "day": "día", "week": "semana", "+ new event": "+ nuevo evento", "server": "servidor", "username": "usuario", "app password": "contraseña de aplicación", "feeds": "feeds", "connect": "conectar",
        "not connected — Ctrl+, to set up": "sin conexión — Ctrl+, para configurar", "connecting…": "conectando…", "  (read only)": "  (solo lectura)", "syncing…": "sincronizando…", "synced %1": "sincronizado %1", "nothing planned": "nada previsto", "show more days": "mostrar más días", "today": "hoy",
        "repeats": "se repite", "repeats (custom rule)": "se repite (regla personalizada)", " · read-only": " · solo lectura", "next": "siguiente", "← back": "← volver", "edit": "editar", "delete": "eliminar", " the whole series": " toda la serie", "move the whole series": "mover toda la serie", "move this and the following events": "mover este y los siguientes", "edit this and the following events": "editar este y los siguientes", "delete this and the following events": "eliminar este y los siguientes", "delete the whole series": "eliminar toda la serie", "deleting…": "eliminando…", "this event comes from a read-only feed": "este evento viene de un feed de solo lectura", "no writable calendar": "ningún calendario editable", "%1 copied": "%1 copiado", "%1 feeds": "%1 feeds", "accounts": "cuentas", "at set times": "con hora", "black on white": "negro sobre blanco", "white on black": "blanco sobre negro", "colours": "colores", "default calendar": "calendario predeterminado", "default reminder": "recordatorio predeterminado", "ends another day": "termina otro día", "first day of the week": "primer día de la semana", "look": "aspecto", "monday": "lunes", "sunday": "domingo", "month": "mes", "no event found": "ningún evento encontrado", "past": "pasados", "upcoming": "próximos", "read only": "solo lectura", "search": "buscar", "search events: title, place, notes": "buscar eventos: título, lugar, notas", "searching further…": "buscando más lejos…", "settings": "ajustes", "sync now": "sincronizar ahora", "text size": "tamaño del texto", "time": "hora", "← cancel": "← cancelar", "Google: the event changed elsewhere — shown again as it is now": "Google: el evento cambió en otro lugar — se muestra tal como está ahora", "change the length of only this event": "cambiar la duración solo de este evento", "change the length of this and the following events": "cambiar la duración de este y los siguientes", "change the length of the whole series": "cambiar la duración de toda la serie", "move only this event": "mover solo este evento", "edit only this event": "editar solo este evento", "edit the whole series": "editar toda la serie", "delete only this event": "eliminar solo este evento", "part of a series": "parte de una serie", "this calendar is read-only": "este calendario es de solo lectura", "Google: connect the account again (Ctrl+,) to edit its events": "Google: vuelva a conectar la cuenta (Ctrl+,) para editar sus eventos", "connected read-only — forget, then connect again to edit": "conectada en solo lectura — olvídela y vuelva a conectarla para editar", "Google Calendar, read and write, with your own OAuth client: console.cloud.google.com › new project › APIs & Services › enable the\nGoogle Calendar API › OAuth consent screen (external, yourself as test user, then Publish app: in Testing, Google asks you to connect\nagain every 7 days) › Credentials › OAuth client ID, type Desktop app. Copy the ID and the secret here, then connect: the browser\nopens on Google (\"Google hasn't verified this app\": Advanced › continue — it is your own client) and comes back by itself.": "Google Calendar, lectura y escritura, con su propio cliente OAuth: console.cloud.google.com › proyecto nuevo › APIs y servicios › activar la\nAPI de Google Calendar › pantalla de consentimiento OAuth (externa, usted como probador, luego Publicar la app: en pruebas, Google pide\nreconectar cada 7 días) › Credenciales › ID de cliente OAuth, tipo Aplicación de escritorio. Copie el ID y el secreto aquí y conecte: el\nnavegador abre Google («Google no ha verificado esta app»: Avanzado › continuar — es su propio cliente) y vuelve solo.",
        "title": "título", "all day: ": "todo el día: ", "on": "sí", "off": "no", "starts": "empieza", "start time": "hora de inicio", "ends": "termina", "end time": "hora de fin", "calendar": "calendario", "reminder": "recordatorio", "repeat": "repetición", "location": "lugar", "description": "descripción",
        "save": "guardar", "the end is before the start": "el fin es anterior al inicio", "saving…": "guardando…", "start time (hh:mm)": "hora de inicio (hh:mm)", "end time (hh:mm)": "hora de fin (hh:mm)",
        "CalDAV calendars. Infomaniak: https://sync.infomaniak.com, username like AB12345,\nan application password if two-factor authentication is on. Nextcloud, Radicale… work too.": "Calendarios CalDAV. Infomaniak: https://sync.infomaniak.com, usuario tipo AB12345,\nuna contraseña de aplicación si tiene la verificación en dos pasos. Nextcloud, Radicale… también funcionan.",
        "Read-only feeds, one per line as  name | address  (.ics or webcal). Google Calendar: the calendar's\nsettings › Integrate calendar › Secret address in iCal format. They show alongside the CalDAV calendars.": "Feeds de solo lectura, uno por línea como  nombre | dirección  (.ics o webcal). Google Calendar: ajustes del\ncalendario › Integrar el calendario › Dirección secreta en formato iCal. Se muestran junto a los calendarios CalDAV.",
        "Pierre Gallaz · developed with Claude Code": "Pierre Gallaz · desarrollado con Claude Code"},
 "pt": {"show more calendars": "mostrar mais calendários", "Google account": "conta Google", "client ID": "ID de cliente", "client secret": "segredo de cliente", "connect the Google account": "ligar a conta Google", "forget the Google account": "esquecer a conta Google", "waiting for the browser…": "à espera do navegador…", "Google account connected": "conta Google ligada", "Google: %1": "Google: %1", "workdays": "dias úteis", "opens on": "abre em", "today · ": "hoje · ", "tomorrow · ": "amanhã · ", "all day": "todo o dia", "cancel": "cancelar", "ok": "ok", "date": "data", "does not repeat": "não se repete", "every day": "todos os dias", "every week": "todas as semanas", "every month": "todos os meses", "every year": "todos os anos",
        "no reminder": "sem lembrete", "at the time of the event": "à hora do evento", "%1 minutes before": "%1 minutos antes", "%1 hours before": "%1 horas antes", "%1 days before": "%1 dias antes",
        "agenda": "agenda", "day": "dia", "week": "semana", "+ new event": "+ novo evento", "server": "servidor", "username": "utilizador", "app password": "palavra-passe de aplicação", "feeds": "feeds", "connect": "ligar",
        "not connected — Ctrl+, to set up": "sem ligação — Ctrl+, para configurar", "connecting…": "a ligar…", "  (read only)": "  (só leitura)", "syncing…": "a sincronizar…", "synced %1": "sincronizado %1", "nothing planned": "nada previsto", "show more days": "mostrar mais dias", "today": "hoje",
        "repeats": "repete-se", "repeats (custom rule)": "repete-se (regra personalizada)", " · read-only": " · só leitura", "next": "seguinte", "← back": "← voltar", "edit": "editar", "delete": "apagar", " the whole series": " toda a série", "move the whole series": "mover toda a série", "move this and the following events": "mover este e os seguintes", "edit this and the following events": "editar este e os seguintes", "delete this and the following events": "apagar este e os seguintes", "delete the whole series": "apagar toda a série", "deleting…": "a apagar…", "this event comes from a read-only feed": "este evento vem de um feed só de leitura", "no writable calendar": "nenhum calendário editável", "%1 copied": "%1 copiado", "%1 feeds": "%1 feeds", "accounts": "contas", "at set times": "com hora", "black on white": "preto sobre branco", "white on black": "branco sobre preto", "colours": "cores", "default calendar": "calendário predefinido", "default reminder": "lembrete predefinido", "ends another day": "termina noutro dia", "first day of the week": "primeiro dia da semana", "look": "aspeto", "monday": "segunda-feira", "sunday": "domingo", "month": "mês", "no event found": "nenhum evento encontrado", "past": "passados", "upcoming": "próximos", "read only": "só leitura", "search": "procurar", "search events: title, place, notes": "procurar eventos: título, local, notas", "searching further…": "a procurar mais longe…", "settings": "definições", "sync now": "sincronizar agora", "text size": "tamanho do texto", "time": "hora", "← cancel": "← cancelar", "Google: the event changed elsewhere — shown again as it is now": "Google: o evento mudou noutro lado — mostrado tal como está agora", "change the length of only this event": "alterar a duração só deste evento", "change the length of this and the following events": "alterar a duração deste e dos seguintes", "change the length of the whole series": "alterar a duração de toda a série", "move only this event": "mover só este evento", "edit only this event": "editar só este evento", "edit the whole series": "editar toda a série", "delete only this event": "apagar só este evento", "part of a series": "parte de uma série", "this calendar is read-only": "este calendário é só de leitura", "Google: connect the account again (Ctrl+,) to edit its events": "Google: ligue a conta de novo (Ctrl+,) para editar os eventos", "connected read-only — forget, then connect again to edit": "ligada só de leitura — esqueça e ligue de novo para editar", "Google Calendar, read and write, with your own OAuth client: console.cloud.google.com › new project › APIs & Services › enable the\nGoogle Calendar API › OAuth consent screen (external, yourself as test user, then Publish app: in Testing, Google asks you to connect\nagain every 7 days) › Credentials › OAuth client ID, type Desktop app. Copy the ID and the secret here, then connect: the browser\nopens on Google (\"Google hasn't verified this app\": Advanced › continue — it is your own client) and comes back by itself.": "Google Calendar, leitura e escrita, com o seu próprio cliente OAuth: console.cloud.google.com › novo projeto › APIs e serviços › ativar a\nAPI Google Calendar › ecrã de consentimento OAuth (externo, você como testador, depois Publicar a app: em teste, o Google pede nova\nligação a cada 7 dias) › Credenciais › ID de cliente OAuth, tipo Aplicação de computador. Copie o ID e o segredo aqui e ligue: o navegador\nabre o Google («A Google não validou esta app»: Avançadas › continuar — é o seu próprio cliente) e volta sozinho.",
        "title": "título", "all day: ": "todo o dia: ", "on": "sim", "off": "não", "starts": "começa", "start time": "hora de início", "ends": "termina", "end time": "hora de fim", "calendar": "calendário", "reminder": "lembrete", "repeat": "repetição", "location": "local", "description": "descrição",
        "save": "guardar", "the end is before the start": "o fim é anterior ao início", "saving…": "a guardar…", "start time (hh:mm)": "hora de início (hh:mm)", "end time (hh:mm)": "hora de fim (hh:mm)",
        "CalDAV calendars. Infomaniak: https://sync.infomaniak.com, username like AB12345,\nan application password if two-factor authentication is on. Nextcloud, Radicale… work too.": "Calendários CalDAV. Infomaniak: https://sync.infomaniak.com, utilizador tipo AB12345,\numa palavra-passe de aplicação se tiver a verificação em dois passos. Nextcloud, Radicale… também funcionam.",
        "Read-only feeds, one per line as  name | address  (.ics or webcal). Google Calendar: the calendar's\nsettings › Integrate calendar › Secret address in iCal format. They show alongside the CalDAV calendars.": "Feeds só de leitura, um por linha como  nome | endereço  (.ics ou webcal). Google Calendar: definições do\ncalendário › Integrar o calendário › Endereço secreto em formato iCal. Aparecem ao lado dos calendários CalDAV.",
        "Pierre Gallaz · developed with Claude Code": "Pierre Gallaz · desenvolvido com Claude Code"},
 "ru": {"show more calendars": "показать другие календари", "Google account": "аккаунт Google", "client ID": "ID клиента", "client secret": "секрет клиента", "connect the Google account": "подключить аккаунт Google", "forget the Google account": "забыть аккаунт Google", "waiting for the browser…": "ожидание браузера…", "Google account connected": "аккаунт Google подключён", "Google: %1": "Google: %1", "workdays": "будни", "opens on": "открывается на", "today · ": "сегодня · ", "tomorrow · ": "завтра · ", "all day": "весь день", "cancel": "отмена", "ok": "ок", "date": "дата", "does not repeat": "не повторяется", "every day": "каждый день", "every week": "каждую неделю", "every month": "каждый месяц", "every year": "каждый год",
        "no reminder": "без напоминания", "at the time of the event": "в момент события", "%1 minutes before": "за %1 мин", "%1 hours before": "за %1 ч", "%1 days before": "за %1 дн",
        "agenda": "расписание", "day": "день", "week": "неделя", "+ new event": "+ новое событие", "server": "сервер", "username": "имя пользователя", "app password": "пароль приложения", "feeds": "ленты", "connect": "подключиться",
        "not connected — Ctrl+, to set up": "нет подключения — Ctrl+, для настройки", "connecting…": "подключение…", "  (read only)": "  (только чтение)", "syncing…": "синхронизация…", "synced %1": "синхронизировано %1", "nothing planned": "ничего не запланировано", "show more days": "показать больше дней", "today": "сегодня",
        "repeats": "повторяется", "repeats (custom rule)": "повторяется (своё правило)", " · read-only": " · только чтение", "next": "следующее", "← back": "← назад", "edit": "изменить", "delete": "удалить", " the whole series": " всю серию", "move the whole series": "перенести всю серию", "move this and the following events": "перенести это и следующие", "edit this and the following events": "изменить это и следующие", "delete this and the following events": "удалить это и следующие", "delete the whole series": "удалить всю серию", "deleting…": "удаление…", "this event comes from a read-only feed": "это событие из ленты только для чтения", "no writable calendar": "нет календаря для записи", "%1 copied": "%1 скопирован", "%1 feeds": "лент: %1", "accounts": "аккаунты", "at set times": "по времени", "black on white": "чёрным по белому", "white on black": "белым по чёрному", "colours": "цвета", "default calendar": "календарь по умолчанию", "default reminder": "напоминание по умолчанию", "ends another day": "заканчивается в другой день", "first day of the week": "первый день недели", "look": "вид", "monday": "понедельник", "sunday": "воскресенье", "month": "месяц", "no event found": "событий не найдено", "past": "прошедшие", "upcoming": "предстоящие", "read only": "только чтение", "search": "поиск", "search events: title, place, notes": "поиск событий: название, место, заметки", "searching further…": "ищу дальше…", "settings": "настройки", "sync now": "синхронизировать", "text size": "размер текста", "time": "время", "← cancel": "← отмена", "Google: the event changed elsewhere — shown again as it is now": "Google: событие изменено в другом месте — показано в текущем виде", "change the length of only this event": "изменить длительность только этого события", "change the length of this and the following events": "изменить длительность этого и следующих", "change the length of the whole series": "изменить длительность всей серии", "move only this event": "перенести только это событие", "edit only this event": "изменить только это событие", "edit the whole series": "изменить всю серию", "delete only this event": "удалить только это событие", "part of a series": "часть серии", "this calendar is read-only": "этот календарь только для чтения", "Google: connect the account again (Ctrl+,) to edit its events": "Google: подключите аккаунт заново (Ctrl+,), чтобы изменять события", "connected read-only — forget, then connect again to edit": "подключён только для чтения — забудьте и подключите заново, чтобы изменять", "Google Calendar, read and write, with your own OAuth client: console.cloud.google.com › new project › APIs & Services › enable the\nGoogle Calendar API › OAuth consent screen (external, yourself as test user, then Publish app: in Testing, Google asks you to connect\nagain every 7 days) › Credentials › OAuth client ID, type Desktop app. Copy the ID and the secret here, then connect: the browser\nopens on Google (\"Google hasn't verified this app\": Advanced › continue — it is your own client) and comes back by itself.": "Google Календарь, чтение и запись, со своим OAuth-клиентом: console.cloud.google.com › новый проект › API и сервисы › включить\nGoogle Calendar API › экран согласия OAuth (внешний, вы как тестировщик, затем «Опубликовать приложение»: в режиме тестирования Google\nпросит подключаться заново каждые 7 дней) › Учётные данные › идентификатор клиента OAuth, тип «Компьютерное приложение». Вставьте ID и\nсекрет сюда и подключите: браузер откроет Google («Google не проверил это приложение»: Дополнительно › продолжить — это ваш собственный\nклиент) и вернётся сам.",
        "title": "название", "all day: ": "весь день: ", "on": "вкл", "off": "выкл", "starts": "начало", "start time": "время начала", "ends": "конец", "end time": "время окончания", "calendar": "календарь", "reminder": "напоминание", "repeat": "повтор", "location": "место", "description": "описание",
        "save": "сохранить", "the end is before the start": "конец раньше начала", "saving…": "сохранение…", "start time (hh:mm)": "время начала (чч:мм)", "end time (hh:mm)": "время окончания (чч:мм)",
        "CalDAV calendars. Infomaniak: https://sync.infomaniak.com, username like AB12345,\nan application password if two-factor authentication is on. Nextcloud, Radicale… work too.": "Календари CalDAV. Infomaniak: https://sync.infomaniak.com, имя вида AB12345,\nпароль приложения при двухфакторной аутентификации. Nextcloud, Radicale… тоже подходят.",
        "Read-only feeds, one per line as  name | address  (.ics or webcal). Google Calendar: the calendar's\nsettings › Integrate calendar › Secret address in iCal format. They show alongside the CalDAV calendars.": "Ленты только для чтения, по одной в строке:  имя | адрес  (.ics или webcal). Google Календарь: настройки\nкалендаря › Интеграция календаря › Закрытый адрес в формате iCal. Показываются рядом с календарями CalDAV.",
        "Pierre Gallaz · developed with Claude Code": "Pierre Gallaz · разработано с Claude Code"},
}


def _lang():
    for var in ("LC_ALL", "LC_MESSAGES", "LANG"):
        v = os.environ.get(var)
        if v:
            return v[:2].lower()
    try:                    # Windows, and macOS opened from the Finder: no LANG at all
        return QtCore.QLocale.system().name()[:2].lower()
    except Exception:
        return "en"


_LANG = _lang()


def _(key, *args):
    s = _TR.get(_LANG, {}).get(key, key)
    for i, a in enumerate(args):
        s = s.replace("%" + str(i + 1), str(a))
    if sys.platform == "darwin":       # Qt reads Ctrl as the Command key on a Mac: say so
        s = s.replace("Ctrl+,", "⌘,").replace("Strg+,", "⌘,")
    return s


_DATE_LOCALE = None


def _date_locale():
    """The locale the names of days and months come from: the system's when it speaks the
    interface's language (its region kept), otherwise that language itself."""
    global _DATE_LOCALE
    if _DATE_LOCALE is None:
        sys_loc = QtCore.QLocale.system()
        _DATE_LOCALE = sys_loc if sys_loc.name()[:2].lower() == _LANG else QtCore.QLocale(_LANG)
    return _DATE_LOCALE


def _c_dates_match():
    """True where the C library already names days and months in the interface's language: Linux
    with LANG set, where Qt has called setlocale. A Mac opened from the Finder has no LANG, so its
    C library says "Monday" under a French interface; Windows does not know %-d at all."""
    if not sys.platform.startswith("linux"):
        return False
    import locale
    try:
        return locale.setlocale(locale.LC_TIME)[:2].lower() == _LANG
    except locale.Error:
        return False


_DATE_CODE = re.compile(r"%-?[aAbBdY]")


def fmt_date(d, fmt):
    """d.strftime(fmt) for %A %a %B %b %-d %Y, the names always in the interface's language."""
    if _c_dates_match():
        return d.strftime(fmt)
    loc = _date_locale()
    names = {"%A": lambda: loc.dayName(d.isoweekday(), QtCore.QLocale.LongFormat),
             "%a": lambda: loc.dayName(d.isoweekday(), QtCore.QLocale.ShortFormat),
             "%B": lambda: loc.monthName(d.month, QtCore.QLocale.LongFormat),
             "%b": lambda: loc.monthName(d.month, QtCore.QLocale.ShortFormat),
             "%-d": lambda: str(d.day), "%d": lambda: "%02d" % d.day, "%Y": lambda: str(d.year)}
    return _DATE_CODE.sub(lambda m: names[m.group(0)](), fmt)


def load_config():
    try:
        with open(CONFIG_FILE) as f:
            return json.load(f)
    except (OSError, ValueError):
        return {}


def save_config(cfg):
    os.makedirs(CONFIG_DIR, mode=0o700, exist_ok=True)
    tmp = CONFIG_FILE + ".tmp"
    with open(tmp, "w") as f:
        json.dump(cfg, f, indent=2)
    os.chmod(tmp, 0o600)
    os.replace(tmp, CONFIG_FILE)

# ------------------------------------------------------------------------------------------
# The colour themes shared by the Reader's apps: the two inks, then the Plume palettes in order
# ------------------------------------------------------------------------------------------

# A theme: the surface and the text, the accent and its text, then the three roles of the cards
# (the "key" colour of a tile, a second one, the pressed/hovered one). The two inks have no cards:
# their tile colours are the surface, and "tiles" is False — they stay text on the page.
Theme = namedtuple("Theme", "bg fg accent on_accent tile tile2 press tiles")
PALETTES = [  # (key, background, text, accent, text on the accent, tile, tile2, press)
    ("DARK", "#000000", "#ffffff", "#ffffff", "#000000", "#000000", "#000000", "#000000"),
    ("LIGHT", "#ffffff", "#000000", "#000000", "#ffffff", "#ffffff", "#ffffff", "#ffffff"),
    ("LAVANDE", "#1f1a2e", "#f4efff", "#b8a4ff", "#1f1a2e", "#3B3352", "#2B2540", "#5A4F78"),
    ("SAUGE", "#d9e0d4", "#1e2a21", "#4c7a5b", "#ffffff", "#F7F9F4", "#B5C2B2", "#B5C2B2"),
    ("NORDIQUE", "#2e3440", "#eceff4", "#88c0d0", "#2e3440", "#3B4252", "#353B4A", "#4C566A"),
    ("TERRACOTTA", "#e6d9cc", "#2b211b", "#c25e38", "#ffffff", "#FCF7F1", "#C8B6A5", "#C8B6A5"),
    ("COQUETTE", "#f3d9dc", "#4a1f2b", "#d2455e", "#ffffff", "#FFF7F5", "#E7BFC6", "#E7BFC6"),
    ("MILITANTE", "#f2eee4", "#121212", "#e8412e", "#ffffff", "#FFFFFF", "#D8D3C6", "#D8D3C6"),
    ("TORRIDE", "#1e0d13", "#f8e9e6", "#e02a50", "#fff4f2", "#561A2C", "#34121D", "#7A2A42"),
    ("NATURE", "#2b2a24", "#f2efe4", "#d19a4e", "#2b2a24", "#3A4733", "#2F3A2B", "#566650"),
]
INKS = ("DARK", "LIGHT")
THEME_NAMES = {"DARK": "white on black", "LIGHT": "black on white", "LAVANDE": "lavender", "SAUGE": "sage", "NORDIQUE": "nordic",
               "TERRACOTTA": "terracotta", "COQUETTE": "coquette", "MILITANTE": "activist", "TORRIDE": "sultry", "NATURE": "nature"}
_THEME_TR = {"fr": ["lavande", "sauge", "nordique", "terracotta", "coquette", "militante", "torride", "nature"],
             "de": ["Lavendel", "Salbei", "nordisch", "Terrakotta", "kokett", "kämpferisch", "glühend", "Natur"],
             "es": ["lavanda", "salvia", "nórdico", "terracota", "coqueta", "militante", "tórrido", "naturaleza"],
             "pt": ["lavanda", "sálvia", "nórdico", "terracota", "coquete", "militante", "tórrido", "natureza"],
             "ru": ["лаванда", "шалфей", "северный", "терракота", "кокетка", "активистка", "знойный", "природа"]}
for _l, _names in _THEME_TR.items():
    _TR[_l].update(zip(list(THEME_NAMES.values())[2:], _names))


def palette(key):
    """The Theme of a name — background, text, accent, text on the accent, tile, tile2, press and
    whether the clickable things are cards; an unknown name is the default."""
    p = next((p for p in PALETTES if p[0] == key), PALETTES[1])
    return Theme(*p[1:], p[0] not in INKS)


def next_theme(key):
    """The theme after this one, round and round: the two inks, then the palettes."""
    keys = [p[0] for p in PALETTES]
    return keys[(keys.index(key) + 1) % len(keys)] if key in keys else keys[0]


def theme_of(cfg):
    """The theme a config names; an older config only says dark: true or false."""
    key = cfg.get("theme")
    return key if any(p[0] == key for p in PALETTES) else ("DARK" if cfg.get("dark") else "LIGHT")


def theme_name(key):
    return _(THEME_NAMES.get(key, THEME_NAMES["LIGHT"]))


def is_dark(bg):
    """A dark background: the hover tints and the dark flag of older settings follow it."""
    c = QtGui.QColor(bg)
    return 0.2126 * c.redF() + 0.7152 * c.greenF() + 0.0722 * c.blueF() < 0.5


def rgba(color, alpha):
    """The style-sheet form of a colour at an opacity: the dims and rules of the text colour."""
    c = QtGui.QColor(color)
    return "rgba(%d,%d,%d,%s)" % (c.red(), c.green(), c.blue(), alpha)


CREDENTIAL_KEYS = ('url', 'username', 'password', 'subscriptions', 'google', 'anthropic_key')
CREDENTIAL_FALLBACK = {}   # when this app's section is absent: another app's section, these keys only


# ------------------------------------------------------------------------------------------
# Credentials file: the accounts of every Reader's desktop app in one JSON file, to set up a new
# computer in one step. One section per app; exporting adds or replaces this app's section and
# keeps the others, so Calendar, Tasks and Notes can share the same file. It holds passwords
# and tokens in clear: it is written readable by its owner only.
# ------------------------------------------------------------------------------------------

CREDENTIALS_FORMAT = "readers-credentials"

_CRED_TR = {
 "fr": {"import credentials…": "importer les identifiants…", "export credentials…": "exporter les identifiants…", "Reader's credentials (*.json)": "Identifiants Reader's (*.json)",
        "credentials exported to %1 — the file holds your passwords: keep it private": "identifiants exportés dans %1 — le fichier contient vos mots de passe : gardez-le privé",
        "credentials imported": "identifiants importés", "server and login taken from %1": "serveur et identifiants repris de %1", "not a Reader's credentials file": "ce n'est pas un fichier d'identifiants Reader's", "this file holds nothing for %1": "ce fichier ne contient rien pour %1"},
 "de": {"import credentials…": "Zugangsdaten importieren…", "export credentials…": "Zugangsdaten exportieren…", "Reader's credentials (*.json)": "Reader's-Zugangsdaten (*.json)",
        "credentials exported to %1 — the file holds your passwords: keep it private": "Zugangsdaten nach %1 exportiert — die Datei enthält Ihre Passwörter: halten Sie sie privat",
        "credentials imported": "Zugangsdaten importiert", "server and login taken from %1": "Server und Anmeldung aus %1 übernommen", "not a Reader's credentials file": "keine Reader's-Zugangsdatendatei", "this file holds nothing for %1": "diese Datei enthält nichts für %1"},
 "es": {"import credentials…": "importar credenciales…", "export credentials…": "exportar credenciales…", "Reader's credentials (*.json)": "Credenciales Reader's (*.json)",
        "credentials exported to %1 — the file holds your passwords: keep it private": "credenciales exportadas a %1 — el archivo contiene sus contraseñas: manténgalo privado",
        "credentials imported": "credenciales importadas", "server and login taken from %1": "servidor y usuario tomados de %1", "not a Reader's credentials file": "no es un archivo de credenciales Reader's", "this file holds nothing for %1": "este archivo no contiene nada para %1"},
 "pt": {"import credentials…": "importar credenciais…", "export credentials…": "exportar credenciais…", "Reader's credentials (*.json)": "Credenciais Reader's (*.json)",
        "credentials exported to %1 — the file holds your passwords: keep it private": "credenciais exportadas para %1 — o ficheiro contém as suas palavras-passe: mantenha-o privado",
        "credentials imported": "credenciais importadas", "server and login taken from %1": "servidor e utilizador retirados de %1", "not a Reader's credentials file": "não é um ficheiro de credenciais Reader's", "this file holds nothing for %1": "este ficheiro não contém nada para %1"},
 "ru": {"import credentials…": "импортировать учётные данные…", "export credentials…": "экспортировать учётные данные…", "Reader's credentials (*.json)": "Учётные данные Reader's (*.json)",
        "credentials exported to %1 — the file holds your passwords: keep it private": "учётные данные экспортированы в %1 — файл содержит ваши пароли: храните его в тайне",
        "credentials imported": "учётные данные импортированы", "server and login taken from %1": "сервер и логин взяты из %1", "not a Reader's credentials file": "это не файл учётных данных Reader's", "this file holds nothing for %1": "в этом файле нет ничего для %1"},
}
_COLOUR_TR = {
 "fr": {"events": "événements", "plain, with a colour dot": "sobres, avec une pastille", "in their calendar's colour": "dans la couleur de leur agenda"},
 "de": {"events": "Termine", "plain, with a colour dot": "schlicht, mit Farbpunkt", "in their calendar's colour": "in der Farbe ihres Kalenders"},
 "es": {"events": "eventos", "plain, with a colour dot": "sobrios, con un punto de color", "in their calendar's colour": "con el color de su calendario"},
 "pt": {"events": "eventos", "plain, with a colour dot": "sóbrios, com um ponto de cor", "in their calendar's colour": "na cor do seu calendário"},
 "ru": {"events": "события", "plain, with a colour dot": "без заливки, с цветной точкой", "in their calendar's colour": "цветом своего календаря"},
}
_FILE_TR = {
 "fr": {"calendar file": "fichier d'agenda", "add to my calendar": "ajouter à mon agenda", "add them all to a calendar": "tout ajouter à un agenda", "no event could be read in this file": "aucun événement lisible dans ce fichier", "already in %1": "déjà dans %1"},
 "de": {"calendar file": "Kalenderdatei", "add to my calendar": "zu meinem Kalender hinzufügen", "add them all to a calendar": "alle zu einem Kalender hinzufügen", "no event could be read in this file": "in dieser Datei ist kein Termin lesbar", "already in %1": "bereits in %1"},
 "es": {"calendar file": "archivo de calendario", "add to my calendar": "añadir a mi calendario", "add them all to a calendar": "añadirlos todos a un calendario", "no event could be read in this file": "no se pudo leer ningún evento en este archivo", "already in %1": "ya está en %1"},
 "pt": {"calendar file": "ficheiro de calendário", "add to my calendar": "adicionar ao meu calendário", "add them all to a calendar": "adicionar todos a um calendário", "no event could be read in this file": "nenhum evento legível neste ficheiro", "already in %1": "já está em %1"},
 "ru": {"calendar file": "файл календаря", "add to my calendar": "добавить в мой календарь", "add them all to a calendar": "добавить все в календарь", "no event could be read in this file": "в этом файле не удалось прочитать ни одного события", "already in %1": "уже в «%1»"},
}
for _l, _d in _FILE_TR.items():
    _TR.setdefault(_l, {}).update(_d)
for _l, _d in _COLOUR_TR.items():
    _TR.setdefault(_l, {}).update(_d)
for _l, _d in _CRED_TR.items():
    _TR.setdefault(_l, {}).update(_d)

# Messages raised in caldav_events / google_calendar (which have no _() of their own), translated when
# shown; err_text() also rewords the ones that carry a number or a server's own words.
_ERR_TR = {
 "fr": {"wrong username or app password": "identifiant ou mot de passe d'application incorrect", "no calendar found at this address": "aucun agenda à cette adresse",
        "no client id": "aucun ID client", "the browser did not come back": "le navigateur n'est pas revenu",
        "the answer in the browser did not match this request — try again": "la réponse du navigateur ne correspond pas à cette demande — réessayez",
        "access was refused in the browser": "l'accès a été refusé dans le navigateur", "Google sent no authorisation code": "Google n'a envoyé aucun code d'autorisation",
        "Google refused access: %1": "Google a refusé l'accès : %1",
        "Google did not grant lasting access — remove this app from your Google account's connections, then connect again": "Google n'a pas accordé d'accès durable — retirez cette app des connexions de votre compte Google, puis connectez-vous à nouveau",
        "feed: HTTP %1": "flux : erreur HTTP %1", "the server refused the request (HTTP %1)": "le serveur a refusé la demande (HTTP %1)",
        "Google refused the connection (HTTP %1): %2": "Google a refusé la connexion (HTTP %1) : %2", "Google: HTTP %1 — connect the account again": "Google : HTTP %1 — reconnectez le compte",
        "Google answered with an error (HTTP %1): %2": "Google a répondu par une erreur (HTTP %1) : %2",
        "the server did not answer in time": "le serveur n'a pas répondu à temps", "this server address is not valid": "cette adresse de serveur n'est pas valable",
        "cannot reach the server": "serveur injoignable", "network error — %1": "erreur réseau — %1", "the server sent an unreadable answer": "le serveur a envoyé une réponse illisible",
        "the server's certificate is not trusted — check the address, or have the system trust your own certificate authority": "le certificat du serveur n'est pas reconnu — vérifiez l'adresse, ou faites reconnaître votre propre autorité de certification par le système",
        "error — %1": "erreur — %1", "cannot use this file — %1": "impossible d'utiliser ce fichier — %1",
        "Reader's Calendar is connected. You can close this tab.": "Reader's Calendar est connecté. Vous pouvez fermer cet onglet.",
        "Something went wrong. Close this tab and try again.": "Quelque chose n'a pas fonctionné. Fermez cet onglet et réessayez."},
 "de": {"wrong username or app password": "falscher Benutzername oder falsches App-Passwort", "no calendar found at this address": "kein Kalender unter dieser Adresse",
        "no client id": "keine Client-ID", "the browser did not come back": "der Browser ist nicht zurückgekommen",
        "the answer in the browser did not match this request — try again": "die Antwort im Browser passt nicht zu dieser Anfrage — bitte erneut versuchen",
        "access was refused in the browser": "der Zugriff wurde im Browser abgelehnt", "Google sent no authorisation code": "Google hat keinen Autorisierungscode gesendet",
        "Google refused access: %1": "Google hat den Zugriff abgelehnt: %1",
        "Google did not grant lasting access — remove this app from your Google account's connections, then connect again": "Google hat keinen dauerhaften Zugriff gewährt — entfernen Sie diese App aus den Verbindungen Ihres Google-Kontos und verbinden Sie sie dann erneut",
        "feed: HTTP %1": "Feed: HTTP-Fehler %1", "the server refused the request (HTTP %1)": "der Server hat die Anfrage abgelehnt (HTTP %1)",
        "Google refused the connection (HTTP %1): %2": "Google hat die Verbindung abgelehnt (HTTP %1): %2", "Google: HTTP %1 — connect the account again": "Google: HTTP %1 — Konto erneut verbinden",
        "Google answered with an error (HTTP %1): %2": "Google hat mit einem Fehler geantwortet (HTTP %1): %2",
        "the server did not answer in time": "der Server hat nicht rechtzeitig geantwortet", "this server address is not valid": "diese Serveradresse ist ungültig",
        "cannot reach the server": "Server nicht erreichbar", "network error — %1": "Netzwerkfehler — %1", "the server sent an unreadable answer": "der Server hat eine unlesbare Antwort gesendet",
        "the server's certificate is not trusted — check the address, or have the system trust your own certificate authority": "das Zertifikat des Servers ist nicht vertrauenswürdig — prüfen Sie die Adresse, oder lassen Sie das System Ihrer eigenen Zertifizierungsstelle vertrauen",
        "error — %1": "Fehler — %1", "cannot use this file — %1": "diese Datei kann nicht verwendet werden — %1",
        "Reader's Calendar is connected. You can close this tab.": "Reader's Calendar ist verbunden. Sie können diesen Tab schließen.",
        "Something went wrong. Close this tab and try again.": "Etwas ist schiefgegangen. Schließen Sie diesen Tab und versuchen Sie es erneut."},
 "es": {"wrong username or app password": "usuario o contraseña de aplicación incorrectos", "no calendar found at this address": "no hay ningún calendario en esta dirección",
        "no client id": "falta el ID de cliente", "the browser did not come back": "el navegador no ha vuelto",
        "the answer in the browser did not match this request — try again": "la respuesta del navegador no corresponde a esta solicitud — inténtelo de nuevo",
        "access was refused in the browser": "se denegó el acceso en el navegador", "Google sent no authorisation code": "Google no ha enviado ningún código de autorización",
        "Google refused access: %1": "Google ha denegado el acceso: %1",
        "Google did not grant lasting access — remove this app from your Google account's connections, then connect again": "Google no ha concedido un acceso duradero — quite esta app de las conexiones de su cuenta de Google y vuelva a conectar",
        "feed: HTTP %1": "feed: error HTTP %1", "the server refused the request (HTTP %1)": "el servidor ha rechazado la solicitud (HTTP %1)",
        "Google refused the connection (HTTP %1): %2": "Google ha rechazado la conexión (HTTP %1): %2", "Google: HTTP %1 — connect the account again": "Google: HTTP %1 — vuelva a conectar la cuenta",
        "Google answered with an error (HTTP %1): %2": "Google ha respondido con un error (HTTP %1): %2",
        "the server did not answer in time": "el servidor no ha respondido a tiempo", "this server address is not valid": "esta dirección de servidor no es válida",
        "cannot reach the server": "no se puede contactar con el servidor", "network error — %1": "error de red — %1", "the server sent an unreadable answer": "el servidor ha enviado una respuesta ilegible",
        "the server's certificate is not trusted — check the address, or have the system trust your own certificate authority": "el certificado del servidor no es de confianza — compruebe la dirección, o haga que el sistema confíe en su propia autoridad de certificación",
        "error — %1": "error — %1", "cannot use this file — %1": "no se puede usar este archivo — %1",
        "Reader's Calendar is connected. You can close this tab.": "Reader's Calendar está conectado. Puede cerrar esta pestaña.",
        "Something went wrong. Close this tab and try again.": "Algo ha fallado. Cierre esta pestaña e inténtelo de nuevo."},
 "pt": {"wrong username or app password": "utilizador ou palavra-passe de aplicação incorretos", "no calendar found at this address": "nenhum calendário neste endereço",
        "no client id": "falta o ID de cliente", "the browser did not come back": "o navegador não voltou",
        "the answer in the browser did not match this request — try again": "a resposta do navegador não corresponde a este pedido — tente novamente",
        "access was refused in the browser": "o acesso foi recusado no navegador", "Google sent no authorisation code": "a Google não enviou nenhum código de autorização",
        "Google refused access: %1": "a Google recusou o acesso: %1",
        "Google did not grant lasting access — remove this app from your Google account's connections, then connect again": "a Google não concedeu acesso duradouro — retire esta app das ligações da sua conta Google e volte a ligar",
        "feed: HTTP %1": "feed: erro HTTP %1", "the server refused the request (HTTP %1)": "o servidor recusou o pedido (HTTP %1)",
        "Google refused the connection (HTTP %1): %2": "a Google recusou a ligação (HTTP %1): %2", "Google: HTTP %1 — connect the account again": "Google: HTTP %1 — volte a ligar a conta",
        "Google answered with an error (HTTP %1): %2": "a Google respondeu com um erro (HTTP %1): %2",
        "the server did not answer in time": "o servidor não respondeu a tempo", "this server address is not valid": "este endereço de servidor não é válido",
        "cannot reach the server": "não é possível contactar o servidor", "network error — %1": "erro de rede — %1", "the server sent an unreadable answer": "o servidor enviou uma resposta ilegível",
        "the server's certificate is not trusted — check the address, or have the system trust your own certificate authority": "o certificado do servidor não é de confiança — verifique o endereço, ou faça o sistema confiar na sua própria autoridade de certificação",
        "error — %1": "erro — %1", "cannot use this file — %1": "não é possível usar este ficheiro — %1",
        "Reader's Calendar is connected. You can close this tab.": "O Reader's Calendar está ligado. Pode fechar este separador.",
        "Something went wrong. Close this tab and try again.": "Algo correu mal. Feche este separador e tente novamente."},
 "ru": {"wrong username or app password": "неверное имя пользователя или пароль приложения", "no calendar found at this address": "по этому адресу нет календарей",
        "no client id": "нет ID клиента", "the browser did not come back": "браузер не вернулся",
        "the answer in the browser did not match this request — try again": "ответ в браузере не соответствует этому запросу — попробуйте ещё раз",
        "access was refused in the browser": "доступ отклонён в браузере", "Google sent no authorisation code": "Google не прислал код авторизации",
        "Google refused access: %1": "Google отказал в доступе: %1",
        "Google did not grant lasting access — remove this app from your Google account's connections, then connect again": "Google не дал постоянного доступа — удалите это приложение из подключений аккаунта Google и подключитесь снова",
        "feed: HTTP %1": "лента: ошибка HTTP %1", "the server refused the request (HTTP %1)": "сервер отклонил запрос (HTTP %1)",
        "Google refused the connection (HTTP %1): %2": "Google отклонил подключение (HTTP %1): %2", "Google: HTTP %1 — connect the account again": "Google: HTTP %1 — подключите аккаунт снова",
        "Google answered with an error (HTTP %1): %2": "Google ответил ошибкой (HTTP %1): %2",
        "the server did not answer in time": "сервер не ответил вовремя", "this server address is not valid": "неверный адрес сервера",
        "cannot reach the server": "сервер недоступен", "network error — %1": "ошибка сети — %1", "the server sent an unreadable answer": "сервер прислал нечитаемый ответ",
        "the server's certificate is not trusted — check the address, or have the system trust your own certificate authority": "сертификат сервера не считается доверенным — проверьте адрес или добавьте свой центр сертификации в доверенные в системе",
        "error — %1": "ошибка — %1", "cannot use this file — %1": "не удаётся использовать этот файл — %1",
        "Reader's Calendar is connected. You can close this tab.": "Reader's Calendar подключён. Эту вкладку можно закрыть.",
        "Something went wrong. Close this tab and try again.": "Что-то пошло не так. Закройте эту вкладку и попробуйте ещё раз."},
}
for _l, _d in _ERR_TR.items():
    _TR.setdefault(_l, {}).update(_d)

# The assistant's words (see assistant.py and the Assistant window).
_AI_KEYS = (
    "assistant", "new conversation", "an instruction: “dentist Thursday at 2 pm”, “what do I have next week?”, “move the dentist to Friday”…",
    "dictate", "send", "stop", "thinking…", "reading the calendar…", "waiting for your answer…",
    "Type or dictate what to do with your calendar: find, read, create, move, change, delete. The assistant shows every change or deletion here and waits for your yes. What you ask, and the events read to answer it, go to Claude (Anthropic).",
    "API key", "No Anthropic API key: enter one in the settings (Ctrl+,), under « assistant ».",
    "The assistant is Claude. Either install Claude Code (claude.com/claude-code) and sign in with your Claude plan — open a terminal, type claude, follow what it says — or enter an Anthropic API key in the settings (Ctrl+,), under « assistant ».",
    "stopped", "The claude command was not found.", "Claude declined this request.",
    "Claude Code's sign-in has expired: open a terminal, type claude, sign in again (/login), then ask again.",
    "The API key was refused: check it in the settings (Ctrl+,).", "The assistant is not available: %1",
    "confirmed", "refused", "yes", "yes to all of it", "no", "nothing was heard",
    "Dictation writes your voice down on this computer with Whisper, and none was found. It needs the Python module faster-whisper (pip install faster-whisper, or the one Reader's Writer installs).",
    "download the Whisper model « %1 » (about %2 MB)", "It is fetched once, at the first dictation, and kept on this computer.",
    "No microphone could be opened.", "listening…", "writing down…", "The dictation could not be written down: %1", "language heard: %1",
    "created", "changed", "deleted", "Claude Code, else an API key", "Claude Code (your Claude plan)", "an API key (paid by use)",
    "Claude Code is on this computer", "Claude Code was not found on this computer", "answers through",
    "Anthropic API key (platform.claude.com)", "Anthropic API key", "model", "dictation, written down on this computer",
    "instructions typed or dictated, carried out by Claude (Anthropic)", "turned on", "turned off",
)
_AI_TR = {
 "fr": ("assistant", "nouvelle conversation", "une instruction : « dentiste jeudi à 14 h », « qu'ai-je la semaine prochaine ? », « déplace le dentiste à vendredi »…",
        "dicter", "envoyer", "arrêter", "réflexion…", "lecture de l'agenda…", "en attente de votre réponse…",
        "Tapez ou dictez ce qu'il faut faire de votre agenda : chercher, lire, créer, déplacer, modifier, supprimer. L'assistant montre ici chaque modification ou suppression et attend votre oui. Ce que vous demandez, et les événements lus pour y répondre, partent chez Claude (Anthropic).",
        "clé d'API", "Pas de clé d'API Anthropic : saisissez-en une dans les réglages (Ctrl+,), sous « assistant ».",
        "L'assistant est Claude. Installez Claude Code (claude.com/claude-code) et connectez-vous avec votre abonnement Claude — ouvrez un terminal, tapez claude, suivez ce qu'il dit —, ou saisissez une clé d'API Anthropic dans les réglages (Ctrl+,), sous « assistant ».",
        "arrêté", "La commande claude est introuvable.", "Claude a décliné cette demande.",
        "La connexion de Claude Code a expiré : ouvrez un terminal, tapez claude, reconnectez-vous (/login), puis redemandez.",
        "La clé d'API a été refusée : vérifiez-la dans les réglages (Ctrl+,).", "L'assistant n'est pas disponible : %1",
        "confirmé", "refusé", "oui", "oui à tout", "non", "rien n'a été entendu",
        "La dictée met votre voix par écrit sur cet ordinateur avec Whisper, et aucun n'a été trouvé. Il faut le module Python faster-whisper (pip install faster-whisper, ou celui qu'installe Reader's Writer).",
        "télécharger le modèle Whisper « %1 » (environ %2 Mo)", "Il est téléchargé une fois, à la première dictée, et gardé sur cet ordinateur.",
        "Aucun micro n'a pu être ouvert.", "écoute…", "mise par écrit…", "La dictée n'a pas pu être mise par écrit : %1", "langue entendue : %1",
        "créé", "modifié", "supprimé", "Claude Code, sinon une clé d'API", "Claude Code (votre abonnement Claude)", "une clé d'API (payée à l'usage)",
        "Claude Code est sur cet ordinateur", "Claude Code est introuvable sur cet ordinateur", "répond par",
        "clé d'API Anthropic (platform.claude.com)", "clé d'API Anthropic", "modèle", "dictée, mise par écrit sur cet ordinateur",
        "instructions tapées ou dictées, exécutées par Claude (Anthropic)", "activé", "désactivé"),
 "de": ("Assistent", "neues Gespräch", "eine Anweisung: „Zahnarzt Donnerstag um 14 Uhr“, „Was habe ich nächste Woche?“, „Verschiebe den Zahnarzt auf Freitag“…",
        "diktieren", "senden", "stoppen", "denkt nach…", "Kalender wird gelesen…", "wartet auf Ihre Antwort…",
        "Tippen oder diktieren Sie, was mit Ihrem Kalender geschehen soll: suchen, lesen, anlegen, verschieben, ändern, löschen. Der Assistent zeigt hier jede Änderung oder Löschung und wartet auf Ihr Ja. Was Sie fragen und die dafür gelesenen Termine gehen an Claude (Anthropic).",
        "API-Schlüssel", "Kein Anthropic-API-Schlüssel: Geben Sie einen in den Einstellungen (Strg+,) unter „Assistent“ ein.",
        "Der Assistent ist Claude. Installieren Sie Claude Code (claude.com/claude-code) und melden Sie sich mit Ihrem Claude-Abo an — Terminal öffnen, claude eingeben, den Hinweisen folgen —, oder geben Sie in den Einstellungen (Strg+,) unter „Assistent“ einen Anthropic-API-Schlüssel ein.",
        "gestoppt", "Der Befehl claude wurde nicht gefunden.", "Claude hat diese Anfrage abgelehnt.",
        "Die Anmeldung von Claude Code ist abgelaufen: Terminal öffnen, claude eingeben, neu anmelden (/login), dann erneut fragen.",
        "Der API-Schlüssel wurde abgelehnt: Prüfen Sie ihn in den Einstellungen (Strg+,).", "Der Assistent ist nicht verfügbar: %1",
        "bestätigt", "abgelehnt", "ja", "ja zu allem", "nein", "nichts gehört",
        "Das Diktat schreibt Ihre Stimme auf diesem Computer mit Whisper nieder, und es wurde keines gefunden. Nötig ist das Python-Modul faster-whisper (pip install faster-whisper, oder das von Reader's Writer installierte).",
        "das Whisper-Modell „%1“ herunterladen (etwa %2 MB)", "Es wird einmal, beim ersten Diktat, geladen und auf diesem Computer behalten.",
        "Es konnte kein Mikrofon geöffnet werden.", "hört zu…", "wird niedergeschrieben…", "Das Diktat konnte nicht niedergeschrieben werden: %1", "gehörte Sprache: %1",
        "angelegt", "geändert", "gelöscht", "Claude Code, sonst ein API-Schlüssel", "Claude Code (Ihr Claude-Abo)", "ein API-Schlüssel (nach Verbrauch bezahlt)",
        "Claude Code ist auf diesem Computer", "Claude Code wurde auf diesem Computer nicht gefunden", "antwortet über",
        "Anthropic-API-Schlüssel (platform.claude.com)", "Anthropic-API-Schlüssel", "Modell", "Diktat, auf diesem Computer niedergeschrieben",
        "getippte oder diktierte Anweisungen, von Claude (Anthropic) ausgeführt", "eingeschaltet", "ausgeschaltet"),
 "es": ("asistente", "nueva conversación", "una instrucción: «dentista el jueves a las 14 h», «¿qué tengo la semana que viene?», «pasa el dentista al viernes»…",
        "dictar", "enviar", "detener", "pensando…", "leyendo el calendario…", "esperando su respuesta…",
        "Escriba o dicte qué hacer con su calendario: buscar, leer, crear, mover, cambiar, eliminar. El asistente muestra aquí cada cambio o eliminación y espera su sí. Lo que pide, y los eventos leídos para responder, van a Claude (Anthropic).",
        "clave de API", "No hay clave de API de Anthropic: introduzca una en los ajustes (Ctrl+,), en «asistente».",
        "El asistente es Claude. Instale Claude Code (claude.com/claude-code) e inicie sesión con su plan de Claude — abra un terminal, escriba claude, siga lo que indica —, o introduzca una clave de API de Anthropic en los ajustes (Ctrl+,), en «asistente».",
        "detenido", "No se encontró el comando claude.", "Claude ha rechazado esta petición.",
        "La sesión de Claude Code ha caducado: abra un terminal, escriba claude, vuelva a iniciar sesión (/login) y pregunte de nuevo.",
        "La clave de API fue rechazada: compruébela en los ajustes (Ctrl+,).", "El asistente no está disponible: %1",
        "confirmado", "rechazado", "sí", "sí a todo", "no", "no se oyó nada",
        "El dictado pone su voz por escrito en este ordenador con Whisper, y no se encontró ninguno. Hace falta el módulo de Python faster-whisper (pip install faster-whisper, o el que instala Reader's Writer).",
        "descargar el modelo Whisper «%1» (unos %2 MB)", "Se descarga una vez, en el primer dictado, y se guarda en este ordenador.",
        "No se pudo abrir ningún micrófono.", "escuchando…", "poniendo por escrito…", "El dictado no se pudo poner por escrito: %1", "idioma oído: %1",
        "creado", "cambiado", "eliminado", "Claude Code, si no una clave de API", "Claude Code (su plan de Claude)", "una clave de API (de pago por uso)",
        "Claude Code está en este ordenador", "No se encontró Claude Code en este ordenador", "responde mediante",
        "clave de API de Anthropic (platform.claude.com)", "clave de API de Anthropic", "modelo", "dictado, puesto por escrito en este ordenador",
        "instrucciones escritas o dictadas, ejecutadas por Claude (Anthropic)", "activado", "desactivado"),
 "pt": ("assistente", "nova conversa", "uma instrução: «dentista quinta às 14 h», «o que tenho na próxima semana?», «passa o dentista para sexta»…",
        "ditar", "enviar", "parar", "a pensar…", "a ler o calendário…", "à espera da sua resposta…",
        "Escreva ou dite o que fazer com o seu calendário: procurar, ler, criar, mover, alterar, eliminar. O assistente mostra aqui cada alteração ou eliminação e espera pelo seu sim. O que pede, e os eventos lidos para responder, vão para o Claude (Anthropic).",
        "chave de API", "Sem chave de API da Anthropic: introduza uma nas definições (Ctrl+,), em «assistente».",
        "O assistente é o Claude. Instale o Claude Code (claude.com/claude-code) e inicie sessão com o seu plano Claude — abra um terminal, escreva claude, siga o que ele indica —, ou introduza uma chave de API da Anthropic nas definições (Ctrl+,), em «assistente».",
        "parado", "O comando claude não foi encontrado.", "O Claude recusou este pedido.",
        "A sessão do Claude Code expirou: abra um terminal, escreva claude, inicie sessão de novo (/login) e volte a pedir.",
        "A chave de API foi recusada: verifique-a nas definições (Ctrl+,).", "O assistente não está disponível: %1",
        "confirmado", "recusado", "sim", "sim a tudo", "não", "nada foi ouvido",
        "O ditado passa a sua voz a escrito neste computador com o Whisper, e nenhum foi encontrado. É preciso o módulo Python faster-whisper (pip install faster-whisper, ou o que o Reader's Writer instala).",
        "descarregar o modelo Whisper «%1» (cerca de %2 MB)", "É descarregado uma vez, no primeiro ditado, e fica neste computador.",
        "Não foi possível abrir nenhum microfone.", "a ouvir…", "a passar a escrito…", "Não foi possível passar o ditado a escrito: %1", "língua ouvida: %1",
        "criado", "alterado", "eliminado", "Claude Code, senão uma chave de API", "Claude Code (o seu plano Claude)", "uma chave de API (paga pelo uso)",
        "O Claude Code está neste computador", "O Claude Code não foi encontrado neste computador", "responde através de",
        "chave de API da Anthropic (platform.claude.com)", "chave de API da Anthropic", "modelo", "ditado, passado a escrito neste computador",
        "instruções escritas ou ditadas, executadas por Claude (Anthropic)", "ativado", "desativado"),
 "ru": ("ассистент", "новый разговор", "указание: «стоматолог в четверг в 14:00», «что у меня на следующей неделе?», «перенеси стоматолога на пятницу»…",
        "диктовать", "отправить", "остановить", "думает…", "чтение календаря…", "ждёт вашего ответа…",
        "Напишите или продиктуйте, что сделать с календарём: найти, прочитать, создать, перенести, изменить, удалить. Ассистент показывает здесь каждое изменение или удаление и ждёт вашего «да». Ваш запрос и события, прочитанные для ответа, отправляются Claude (Anthropic).",
        "ключ API", "Нет ключа API Anthropic: введите его в настройках (Ctrl+,), в разделе «ассистент».",
        "Ассистент — это Claude. Установите Claude Code (claude.com/claude-code) и войдите со своей подпиской Claude — откройте терминал, введите claude, следуйте подсказкам — либо введите ключ API Anthropic в настройках (Ctrl+,), в разделе «ассистент».",
        "остановлено", "Команда claude не найдена.", "Claude отклонил этот запрос.",
        "Вход в Claude Code истёк: откройте терминал, введите claude, войдите снова (/login) и повторите запрос.",
        "Ключ API отклонён: проверьте его в настройках (Ctrl+,).", "Ассистент недоступен: %1",
        "подтверждено", "отклонено", "да", "да для всего", "нет", "ничего не услышано",
        "Диктовка записывает ваш голос текстом на этом компьютере с помощью Whisper, а он не найден. Нужен модуль Python faster-whisper (pip install faster-whisper или тот, что устанавливает Reader's Writer).",
        "загрузить модель Whisper «%1» (около %2 МБ)", "Она загружается один раз, при первой диктовке, и остаётся на этом компьютере.",
        "Не удалось открыть микрофон.", "слушаю…", "запись текстом…", "Не удалось записать диктовку текстом: %1", "услышанный язык: %1",
        "создано", "изменено", "удалено", "Claude Code, иначе ключ API", "Claude Code (ваша подписка Claude)", "ключ API (оплата по использованию)",
        "Claude Code есть на этом компьютере", "Claude Code не найден на этом компьютере", "отвечает через",
        "ключ API Anthropic (platform.claude.com)", "ключ API Anthropic", "модель", "диктовка, записывается текстом на этом компьютере",
        "набранные или продиктованные указания, которые выполняет Claude (Anthropic)", "включён", "выключен"),
}
for _l, _words in _AI_TR.items():
    assert len(_words) == len(_AI_KEYS), _l
    _TR.setdefault(_l, {}).update(zip(_AI_KEYS, _words))
gc.tr = _      # the page the browser shows after the Google consent

# Raised word for word by the data modules: looked up as they are.
DATA_MESSAGES = ("wrong username or app password", "no calendar found at this address", "no client id", "the browser did not come back",
                 "the answer in the browser did not match this request — try again", "access was refused in the browser",
                 "Google sent no authorisation code", "Google: the event changed elsewhere — shown again as it is now",
                 "Google did not grant lasting access — remove this app from your Google account's connections, then connect again",
                 "Reader's Calendar is connected. You can close this tab.", "Something went wrong. Close this tab and try again.")
_ERR_PATTERNS = (
    (re.compile(r"feed: HTTP (\d+)$"), lambda m: _("feed: HTTP %1", m[1])),
    (re.compile(r"[A-Z]+ \S+: HTTP (\d+)$"), lambda m: _("the server refused the request (HTTP %1)", m[1])),
    (re.compile(r"token: HTTP (\d+) (.*)$", re.S), lambda m: _("Google refused the connection (HTTP %1): %2", m[1], m[2])),
    (re.compile(r"Google: HTTP (\d+) — connect the account again$"), lambda m: _("Google: HTTP %1 — connect the account again", m[1])),
    (re.compile(r"Google: HTTP (\d+) (.*)$", re.S), lambda m: _("Google answered with an error (HTTP %1): %2", m[1], m[2])),
    (re.compile(r"Google refused access: (.*)$", re.S), lambda m: _("Google refused access: %1", m[1])),
)


def err_text(e):
    """What a failed background job says in the status line, in the interface's language: the data
    modules' own messages looked up, a number or a server's words kept inside a translated phrase,
    and a library's English only after a translated lead."""
    import requests
    import xml.etree.ElementTree as ET
    msg = str(e)
    if msg in DATA_MESSAGES:
        return _(msg)
    if isinstance(e, (ce.CalDAVError, gc.GoogleError)):
        for rx, fn in _ERR_PATTERNS:
            m = rx.match(msg)
            if m:
                return fn(m)
        return _(msg)
    if isinstance(e, requests.exceptions.Timeout):
        return _("the server did not answer in time")
    if isinstance(e, (requests.exceptions.MissingSchema, requests.exceptions.InvalidSchema, requests.exceptions.InvalidURL)):
        return _("this server address is not valid")
    if isinstance(e, requests.exceptions.SSLError):     # a ConnectionError too, but the server did answer
        return _("the server's certificate is not trusted — check the address, or have the system trust your own certificate authority")
    if isinstance(e, requests.exceptions.ConnectionError):
        return _("cannot reach the server")
    if isinstance(e, requests.exceptions.RequestException):
        return _("network error — %1", msg)
    if isinstance(e, ET.ParseError):
        return _("the server sent an unreadable answer")
    if _(msg) != msg:              # a message the app raised already translated, or a known key
        return _(msg)
    return _("error — %1", msg or type(e).__name__)


def export_credentials(cfg, path):
    """Write this app's accounts into the file at path (created, or merged into an existing
    credentials file)."""
    path = os.path.expanduser(path)
    data = {}
    if os.path.exists(path) and os.path.getsize(path) > 0:
        with open(path, encoding="utf-8") as f:
            try:
                data = json.load(f)
            except ValueError:
                raise ValueError(_("not a Reader's credentials file"))
        if not isinstance(data, dict) or data.get("format") != CREDENTIALS_FORMAT:
            raise ValueError(_("not a Reader's credentials file"))
    data.update({"format": CREDENTIALS_FORMAT, "version": 1})
    data[APP] = {k: cfg[k] for k in CREDENTIAL_KEYS if cfg.get(k) not in (None, "", [], {})}
    tmp = path + ".tmp"
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2, ensure_ascii=False)
    os.chmod(tmp, 0o600)
    os.replace(tmp, path)
    return path


def import_credentials(cfg, path):
    """Take this app's accounts from a credentials file into cfg (the look and the rest stay)."""
    with open(os.path.expanduser(path), encoding="utf-8") as f:
        try:
            data = json.load(f)
        except ValueError:
            raise ValueError(_("not a Reader's credentials file"))
    if not isinstance(data, dict) or data.get("format") != CREDENTIALS_FORMAT:
        raise ValueError(_("not a Reader's credentials file"))
    section = data.get(APP)
    message = _("credentials imported")
    keys = CREDENTIAL_KEYS
    if not isinstance(section, dict) or not section:
        other = next((name for name in CREDENTIAL_FALLBACK if isinstance(data.get(name), dict) and data[name]), None)
        if other is None:
            raise ValueError(_("this file holds nothing for %1", APP))
        section, keys = data[other], CREDENTIAL_FALLBACK[other]
        message = _("server and login taken from %1", "Reader's " + other.split("-", 1)[1].capitalize())
    for k in keys:
        if k in section:
            cfg[k] = section[k]
    return message


def credentials_cli(argv):
    """readers-… --export-credentials FILE / --import-credentials FILE, without opening a window."""
    for flag in ("--export-credentials", "--import-credentials"):
        if flag in argv:
            i = argv.index(flag)
            if i + 1 >= len(argv):
                print(f"{flag} FILE", file=sys.stderr); sys.exit(2)
            path = argv[i + 1]
            cfg = load_config()
            try:
                if flag == "--export-credentials":
                    print(_("credentials exported to %1 — the file holds your passwords: keep it private", export_credentials(cfg, path)))
                else:
                    message = import_credentials(cfg, path); save_config(cfg); print(message)
            except (OSError, ValueError) as e:
                print(str(e), file=sys.stderr); sys.exit(1)
            sys.exit(0)


def credentials_dialog(parent, export, cfg):
    """The file picker for export (merging) or import. Returns (ok, message)."""
    title = _("export credentials…") if export else _("import credentials…")
    start = os.path.expanduser("~/readers-calendar-credentials.json")
    if export:
        path, _f = QtWidgets.QFileDialog.getSaveFileName(parent, title, start, _("Reader's credentials (*.json)"), options=QtWidgets.QFileDialog.DontConfirmOverwrite)
    else:
        path, _f = QtWidgets.QFileDialog.getOpenFileName(parent, title, os.path.dirname(start), _("Reader's credentials (*.json)"))
    if not path:
        return False, ""
    try:
        if export:
            return True, _("credentials exported to %1 — the file holds your passwords: keep it private", export_credentials(cfg, path))
        return True, import_credentials(cfg, path)
    except ValueError as e:
        return False, str(e)
    except OSError as e:
        return False, _("cannot use this file — %1", e.strerror or str(e))


def month_year(d):
    """ "september 2026": the month's standalone name (Russian "сентябрь", not the "сентября" of a date)."""
    return f"{_date_locale().standaloneMonthName(d.month)} {d.year}"


def add_months(d, n):
    y, m = divmod(d.month - 1 + n, 12)
    return date(d.year + y, m + 1, 1)


def urlhost(url):
    from urllib.parse import urlparse
    return urlparse(url).netloc or url


def day_label(d, today):
    base = fmt_date(d, "%A %-d %B").lower()
    if d == today:
        return _("today · ") + base
    if d == today + timedelta(days=1):
        return _("tomorrow · ") + base
    return base if d.year == today.year else base + f" {d.year}"


class MoreLine(QtWidgets.QLabel):
    """A line of a menu that acts without closing it (a click on an ordinary line closes the menu)."""
    clicked = QtCore.pyqtSignal()

    def mousePressEvent(self, e): e.accept()

    def mouseReleaseEvent(self, e):
        e.accept()
        if self.rect().contains(e.pos()): self.clicked.emit()


class Dot(QtWidgets.QWidget):
    """The calendar's colour, small: filled when the calendar is shown, a ring when hidden."""
    def __init__(self, color, filled=True, size=10):
        super().__init__(); self.color, self.filled = QtGui.QColor(color), filled; self.setFixedSize(size + 2, size + 2)

    def paintEvent(self, e):
        p = QtGui.QPainter(self); p.setRenderHint(QtGui.QPainter.Antialiasing)
        r = QtCore.QRectF(1, 1, self.width() - 2, self.height() - 2)
        if self.filled:
            p.setPen(QtCore.Qt.NoPen); p.setBrush(self.color)
        else:
            p.setPen(QtGui.QPen(self.color, 1.5)); p.setBrush(QtCore.Qt.NoBrush); r.adjust(1, 1, -1, -1)
        p.drawEllipse(r)


def block_look(event, fg, bg, coloured):
    """An event block's fill, its text colour, and whether it wears the calendar's dot: black
    (white on the dark theme) with a dot by default; with the "in their calendar's colour"
    setting, the colour itself and black or white text, whichever contrasts more with it."""
    if not coloured:
        return QtGui.QColor(fg), QtGui.QColor(bg), True
    fill = QtGui.QColor(ce.color_of(getattr(event, "cal_url", "")))
    lin = lambda c: c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4
    lum = 0.2126 * lin(fill.redF()) + 0.7152 * lin(fill.greenF()) + 0.0722 * lin(fill.blueF())
    ink = QtGui.QColor("#000") if (lum + 0.05) / 0.05 >= 1.05 / (lum + 0.05) else QtGui.QColor("#fff")
    return fill, ink, False


def faded(color, alpha):
    c = QtGui.QColor(color); c.setAlphaF(alpha); return c


def paint_dot(p, center, event, block_color):
    """A discreet dot of the calendar's colour in a corner of an event block, ringed with the
    page colour so it reads on a black block as on a white one."""
    p.save(); p.setRenderHint(QtGui.QPainter.Antialiasing)
    ring = QtGui.QColor(block_color); ring = QtGui.QColor(255 - ring.red(), 255 - ring.green(), 255 - ring.blue())
    p.setPen(QtGui.QPen(ring, 1.2)); p.setBrush(QtGui.QColor(ce.color_of(getattr(event, "cal_url", ""))))
    p.drawEllipse(center, 3.6, 3.6)
    p.restore()


# The faces of the phone first, then what a Linux, a Windows and a Mac actually carry.
FAMILIES = {"sans": ["Roboto", "Inter", "Noto Sans", "Open Sans", "Lato", "Fira Sans", "DejaVu Sans",
                     "Segoe UI", "Helvetica Neue"],
            "serif": ["Literata", "Noto Serif", "Source Serif 4", "EB Garamond", "DejaVu Serif",
                      "Georgia", "Palatino"],
            "mono": ["Roboto Mono", "Noto Sans Mono", "Fira Mono", "DejaVu Sans Mono",
                     "Consolas", "Menlo"]}


def pick_family(choice):
    """The first installed face of the choice: Roboto Light as on the phone when it is there."""
    db = QtGui.QFontDatabase(); have = set(db.families()); names = [f for f in FAMILIES.get(choice, FAMILIES["sans"]) if f in have]
    if choice not in ("serif", "mono"):
        # the phone's text is a Light face: prefer a family that has one
        light = [f for f in names if any(st in ("Light", "Light Regular") for st in db.styles(f))]
        names = light + names
    return names[0] if names else {"serif": "serif", "mono": "monospace"}.get(choice, "sans-serif")


def fold(text):
    """Lower case without accents, for search: "reunion" finds "Réunion"."""
    return "".join(c for c in unicodedata.normalize("NFKD", text or "") if not unicodedata.combining(c)).lower()


class Magnifier(QtWidgets.QWidget):
    """A loupe drawn in the text colour: a ring and its handle."""
    def __init__(self, size=18):
        super().__init__(); self.setFixedSize(size, size)

    def paintEvent(self, e):
        p = QtGui.QPainter(self); p.setRenderHint(QtGui.QPainter.Antialiasing)
        c = self.palette().color(QtGui.QPalette.WindowText); s = self.width()
        p.setPen(QtGui.QPen(c, max(1.6, s / 10), cap=QtCore.Qt.RoundCap)); p.setBrush(QtCore.Qt.NoBrush)
        r = s * 0.62; p.drawEllipse(QtCore.QRectF(1.5, 1.5, r, r))
        p.drawLine(QtCore.QPointF(1.5 + r * 0.86, 1.5 + r * 0.86), QtCore.QPointF(s - 2, s - 2))


def void(fn):
    """Call fn for its effect: an event handler returning a value makes PyQt complain."""
    fn()


def page_header(title_widgets, right_widgets=()):
    """The top of a page, as on the phone: quiet words on the left, actions on the right, a
    hairline under them."""
    w = QtWidgets.QWidget(); v = QtWidgets.QVBoxLayout(w); v.setContentsMargins(0, 0, 0, 14); v.setSpacing(12)
    h = QtWidgets.QHBoxLayout(); h.setSpacing(26)
    for x in title_widgets: h.addWidget(x)
    h.addStretch(1)
    for x in right_widgets: h.addWidget(x)
    v.addLayout(h)
    sep = QtWidgets.QFrame(); sep.setObjectName("sep"); sep.setFixedHeight(1); v.addWidget(sep)
    return w


def link(text, fn, obj=None, tip=None):
    l = QtWidgets.QLabel(text); l.setCursor(QtCore.Qt.PointingHandCursor); l.mousePressEvent = lambda e: void(fn)
    if obj: l.setObjectName(obj)
    if tip: l.setToolTip(tip)
    return l


def column(max_width=720):
    """A reading column: content no wider than a page of text, left-aligned in the space."""
    host = QtWidgets.QWidget(); host.setMaximumWidth(max_width)
    lay = QtWidgets.QVBoxLayout(host); lay.setContentsMargins(0, 0, 0, 0); lay.setSpacing(0)
    return host, lay


def with_label(widget, label):
    """A widget with the dim word underneath that a row would have."""
    box = QtWidgets.QWidget(); v = QtWidgets.QVBoxLayout(box); v.setContentsMargins(0, 7, 0, 7); v.setSpacing(1)
    v.addWidget(widget)
    small = QtWidgets.QLabel(label); small.setObjectName("dim"); small.setProperty("role", "small"); v.addWidget(small)
    return box


def rule_line(top=10, bottom=10):
    box = QtWidgets.QWidget(); v = QtWidgets.QVBoxLayout(box); v.setContentsMargins(0, top, 0, bottom)
    sep = QtWidgets.QFrame(); sep.setObjectName("sep"); sep.setFixedHeight(1); v.addWidget(sep)
    return box


# ------------------------------------------------------------------------------------------
# Live text: what an event's place and notes hold that can be acted on. The same rules as the
# Android app — a run of 7 to 15 digits is a phone number, a date is not.
# ------------------------------------------------------------------------------------------

EMAIL_RE = re.compile(r"[A-Za-z0-9._%+\-]{1,64}@[A-Za-z0-9\-]+(?:\.[A-Za-z0-9\-]+)+")
WEB_RE = re.compile(r"(?:https?://|www\.)[^\s<>\"']+", re.I)
PHONE_RE = re.compile(r"(?<![\w@])\(?\+?\d[\d\u00a0 ()./\-]{4,}\d(?![\w])")
DATE_RE = re.compile(r"\d{1,4}[./\-]\d{1,2}[./\-]\d{2,4}$")


def find_links(text):
    """[(start, end, uri)] for the phone numbers, mail and web addresses of a text."""
    found = []
    def add(start, end, uri):
        if not any(start < e and s0 < end for s0, e, _ in found):
            found.append((start, end, uri))
    for m in EMAIL_RE.finditer(text or ""):
        add(m.start(), m.end(), "mailto:" + m.group())
    for m in WEB_RE.finditer(text or ""):
        value = m.group().rstrip(".,;:)!?")
        if "." not in value:
            continue
        add(m.start(), m.start() + len(value), value if "://" in value else "https://" + value)
    for m in PHONE_RE.finditer(text or ""):
        value = m.group().strip().rstrip(".,;-/")
        digits = sum(c.isdigit() for c in value)
        if not 7 <= digits <= 15 or DATE_RE.match(value):
            continue
        add(m.start(), m.start() + len(value), "tel:" + value.replace(" ", "").replace("\u00a0", ""))
    return sorted(found)


def linked_html(text, whole_as=None):
    """The text as HTML with what can be acted on underlined and clickable."""
    from html import escape
    links = find_links(text)
    if not links and whole_as:
        return f'<a href="{escape(whole_as, quote=True)}">{escape(text)}</a>'
    out, at = [], 0
    for start, end, uri in links:
        out.append(escape(text[at:start]))
        out.append(f'<a href="{escape(uri, quote=True)}">{escape(text[start:end])}</a>')
        at = end
    out.append(escape(text[at:]))
    return "".join(out).replace("\n", "<br>")


def map_url(place):
    return "https://www.openstreetmap.org/search?query=" + QtCore.QUrl.toPercentEncoding(place).data().decode()


def live_label(text, whole_as=None, on_phone=None, role="body"):
    """A label whose links open: mail and web in their app, a phone number handed to on_phone
    (Linux has no dialer, so the number is copied instead)."""
    lab = QtWidgets.QLabel(linked_html(text, whole_as))
    lab.setTextFormat(QtCore.Qt.RichText); lab.setWordWrap(True); lab.setOpenExternalLinks(False)
    lab.setTextInteractionFlags(QtCore.Qt.TextSelectableByMouse | QtCore.Qt.LinksAccessibleByMouse)
    lab.setProperty("role", role)
    def opened(uri):
        if uri.startswith("tel:") and on_phone is not None:
            on_phone(uri[4:])
        else:
            QtGui.QDesktopServices.openUrl(QtCore.QUrl(uri))
    lab.linkActivated.connect(opened)
    return lab


def led_row(lead, content, top=None):
    """A row led by a small widget in its margin: a calendar's dot on the first line (top = its
    offset), the loupe centred. A clickable row hands its card and its click to the whole line, so
    the lead is inside the card and answers the click too."""
    line = QtWidgets.QWidget(); hl = QtWidgets.QHBoxLayout(line); hl.setContentsMargins(0, 0, 0, 0); hl.setSpacing(12)
    l, t, r, b = content.layout().getContentsMargins()
    if content.objectName() == "card":
        content.setObjectName(""); card(line); line.setCursor(content.cursor()); line.mousePressEvent = content.mousePressEvent
        content.setProperty("row", "inner"); line.setProperty("row", "line")
        hl.setContentsMargins(l, 0, 0, 0); content.layout().setContentsMargins(0, t, r, b)
    if top is None:
        hl.addWidget(lead, 0, QtCore.Qt.AlignVCenter)
    else:
        holder = QtWidgets.QWidget(); holder.setProperty("row", "lead"); holder.setProperty("top", top)
        hv = QtWidgets.QVBoxLayout(holder); hv.setContentsMargins(0, top + t - 7, 0, 0); hv.setSpacing(0); hv.addWidget(lead); hv.addStretch(1)
        hl.addWidget(holder, 0)
    hl.addWidget(content, 1)
    return line


def dotted_row(color, content):
    """A row with its calendar's dot in the margin, on the first line."""
    return led_row(Dot(color, size=9), content, top=16)


def is_google(ev):
    return getattr(ev, "google", None) is not None


def fmt_time(dt):
    return dt.strftime("%H:%M")


def series_master(ev):
    """The repeating CalDAV event an occurrence belongs to — itself, or the series a changed
    occurrence was taken from; None for an event that does not repeat (and for Google's)."""
    if is_google(ev): return None
    if getattr(ev, "master", None) is not None: return ev.master
    return ev if getattr(ev, "rrule", "") else None


def as_datetime(d):
    return d if isinstance(d, datetime) else datetime(d.year, d.month, d.day, tzinfo=LOCAL)


def kept_lines(ev, exdates=True):
    names = ("CREATED", "SEQUENCE", "CLASS", "STATUS", "TRANSP", "CATEGORIES") + (("EXDATE",) if exdates else ())
    return [l for l in ce.top_level(ev.lines) if l.split(":", 1)[0].split(";", 1)[0].upper() in names]


class Occ:
    """One occurrence shown in lists: event + its start/end datetimes."""
    def __init__(self, event, cal_name, start, end):
        self.event, self.cal_name, self.start, self.end = event, cal_name, start, end

    @property
    def date(self):
        return self.start.date()

    def when(self):
        if self.event.all_day:
            return _("all day")
        if self.end.date() == self.start.date():
            return f"{fmt_time(self.start)} – {fmt_time(self.end)}"
        return f"{fmt_time(self.start)} – {fmt_date(self.end, '%-d %b')} {fmt_time(self.end)}"


# ------------------------------------------------------------------------------------------
# Threads
# ------------------------------------------------------------------------------------------

class Worker(QtCore.QObject):
    done = QtCore.pyqtSignal(object)
    failed = QtCore.pyqtSignal(str)

    def __init__(self, fn):
        super().__init__()
        self.fn = fn

    def run(self):
        try:
            self.done.emit(self.fn())
        except Exception as e:
            self.failed.emit(err_text(e))


# ------------------------------------------------------------------------------------------
# Month grid (the left column, also the date picker)
# ------------------------------------------------------------------------------------------

class MonthGrid(QtWidgets.QWidget):
    day_clicked = QtCore.pyqtSignal(object)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.month = date.today().replace(day=1)
        self.marked = set()
        self.selected = None
        self.fg = QtGui.QColor("#000"); self.bg = QtGui.QColor("#fff"); self.accent = QtGui.QColor("#000"); self.on_accent = QtGui.QColor("#fff")
        self.week_monday = True
        self.setSizePolicy(QtWidgets.QSizePolicy.Preferred, QtWidgets.QSizePolicy.Fixed)
        self.setCursor(QtCore.Qt.PointingHandCursor)
        self._cells = []

    def sizeHint(self):
        # seven rows of numbers: as tall as the font asks (250 px with the usual 13 pt Roboto),
        # so a bigger text size or a scaled screen never overflows the cells
        return QtCore.QSize(330, max(220, round(QtGui.QFontMetrics(self.font()).height() * 10.9)))

    def minimumSizeHint(self):
        return self.sizeHint()

    def set_colors(self, fg, bg, accent=None, on_accent=None):
        self.fg, self.bg = QtGui.QColor(fg), QtGui.QColor(bg)
        self.accent, self.on_accent = QtGui.QColor(accent or fg), QtGui.QColor(on_accent or bg); self.update()

    def set_month(self, month):
        self.month = month.replace(day=1); self.update()

    def paintEvent(self, e):
        p = QtGui.QPainter(self)
        p.setRenderHint(QtGui.QPainter.Antialiasing)
        w, h = self.width(), self.height()
        cols, rows = 7, 7
        cw, ch = w / cols, h / rows
        dim = QtGui.QColor(self.fg); dim.setAlphaF(0.55)
        rule = QtGui.QColor(self.fg); rule.setAlphaF(0.25)
        small = QtGui.QFont(self.font()); small.setPointSizeF(self.font().pointSizeF() * 0.8)
        first = 0 if self.week_monday else 6
        # header
        p.setFont(small); p.setPen(dim)
        for i in range(7):
            name = fmt_date(date(2024, 1, 1) + timedelta(days=(first + i) % 7), "%a")[:1].lower()   # 2024-01-01: a Monday
            p.drawText(QtCore.QRectF(i * cw, 0, cw, ch), QtCore.Qt.AlignCenter, name)
        # days
        self._cells = []
        start = self.month - timedelta(days=(self.month.weekday() - first) % 7)
        today = date.today()
        d = start
        for r in range(1, rows):
            for c in range(cols):
                rect = QtCore.QRectF(c * cw, r * ch, cw, ch).adjusted(3, 3, -3, -3)
                self._cells.append((rect, d))
                in_month = d.month == self.month.month and d.year == self.month.year
                if d == today:
                    p.fillRect(rect, self.accent); p.setPen(self.on_accent)
                else:
                    if d == self.selected:
                        p.setPen(QtGui.QPen(self.fg, 1)); p.drawRect(rect)
                    p.setPen(self.fg if in_month else rule)
                p.setFont(self.font())
                p.drawText(rect.adjusted(0, 0, 0, -ch * 0.28), QtCore.Qt.AlignCenter, str(d.day))
                if d in self.marked:
                    p.setFont(small)
                    p.drawText(rect.adjusted(0, ch * 0.45, 0, 0), QtCore.Qt.AlignCenter, "•")
                d += timedelta(days=1)

    def mousePressEvent(self, e):
        for rect, d in self._cells:
            if rect.contains(e.pos()):
                self.day_clicked.emit(d); return


# ------------------------------------------------------------------------------------------
# Week grid (the time grid, painted)
# ------------------------------------------------------------------------------------------

def place_lanes(items):
    """Google-Calendar style lanes: overlapping events share the column side by side.
    items: [(start_min, end_min, occ)] -> [(start_min, end_min, occ, lane, lanes)]."""
    out = []; cluster = []; lane_ends = []; cluster_end = -1
    def flush():
        for row in cluster: row[4] = len(lane_ends)
        out.extend(cluster); cluster.clear(); lane_ends.clear()
    for s, e, o in sorted(items, key=lambda x: (x[0], -x[1])):
        if cluster and s >= cluster_end: flush()
        lane = next((i for i, le in enumerate(lane_ends) if le <= s), -1)
        if lane < 0: lane_ends.append(e); lane = len(lane_ends) - 1
        else: lane_ends[lane] = e
        cluster.append([s, e, o, lane, 1]); cluster_end = max(cluster_end, e)
    flush()
    return out


STRIP_W = 28   # the folded weekend, in the workdays view


def week_columns(start, ndays, workdays, x0, total_w):
    """[(date, x, width)]: equal columns; in the workdays view only Monday to Friday, the
    weekend folded into a strip of STRIP_W at the right (see weekend_strip)."""
    days = [start + timedelta(days=i) for i in range(ndays)]
    if workdays:
        days = [d for d in days if d.weekday() < 5]; total_w -= STRIP_W
    unit = total_w / max(1, len(days))
    return [(d, x0 + i * unit, unit) for i, d in enumerate(days)]


def weekend_strip(x0, total_w):
    """The strip's x and width."""
    return x0 + total_w - STRIP_W, STRIP_W


class MonthBoard(QtWidgets.QWidget):
    """The month as the phone draws it: six weeks, each day a cell with its number and the lines
    of its events (a dot of the calendar's colour, the time when there is room, the title); an
    all-day event is a solid bar. Click a line: the event; click a day: that day's grid; double
    click: a new event that day; drag a line to another day to move the event."""
    coloured = False     # events in their calendar's colour instead of black with a dot
    day_clicked = QtCore.pyqtSignal(object)
    new_on_day = QtCore.pyqtSignal(object)
    event_clicked = QtCore.pyqtSignal(object)
    event_moved = QtCore.pyqtSignal(object, int, int)
    HEAD = 30

    def __init__(self, parent=None):
        super().__init__(parent)
        self.month = date.today().replace(day=1); self.occs = []; self.week_monday = True
        self.fg = QtGui.QColor("#000"); self.bg = QtGui.QColor("#fff"); self.accent = QtGui.QColor("#000"); self.on_accent = QtGui.QColor("#fff")
        self._lines = []; self._cells = []; self._press = None; self._target = None
        self.setMinimumHeight(420)

    def set_colors(self, fg, bg, accent=None, on_accent=None):
        self.fg, self.bg = QtGui.QColor(fg), QtGui.QColor(bg)
        self.accent, self.on_accent = QtGui.QColor(accent or fg), QtGui.QColor(on_accent or bg); self.update()

    def set_data(self, month, occs, week_monday=True):
        self.month, self.occs, self.week_monday = month.replace(day=1), occs, week_monday; self.update()

    def first_day(self):
        first = 0 if self.week_monday else 6
        return self.month - timedelta(days=(self.month.weekday() - first) % 7)

    @staticmethod
    def on_day(o, d):
        last = (o.end - timedelta(seconds=1)).date() if o.end > o.start else o.start.date()
        return o.start.date() <= d <= last

    def paintEvent(self, e):
        p = QtGui.QPainter(self); p.setRenderHint(QtGui.QPainter.Antialiasing)
        w, h = self.width(), self.height(); head = self.HEAD
        cw = w / 7; ch = (h - head) / 6
        dim = QtGui.QColor(self.fg); dim.setAlphaF(0.55)
        rule = QtGui.QColor(self.fg); rule.setAlphaF(0.18)
        base = QtGui.QFont(self.font())
        small = QtGui.QFont(base); small.setPointSizeF(base.pointSizeF() * 0.82)
        fm, fs = QtGui.QFontMetrics(base), QtGui.QFontMetrics(small)
        start = self.first_day(); today = date.today()
        self._lines = []; self._cells = []
        p.setFont(small); p.setPen(dim)
        for i in range(7):
            p.drawText(QtCore.QRectF(i * cw + 8, 0, cw - 16, head), QtCore.Qt.AlignLeft | QtCore.Qt.AlignVCenter, fmt_date(start + timedelta(days=i), "%a").lower())
        p.setPen(QtGui.QPen(rule, 1))
        for r in range(7):
            y = head + r * ch; p.drawLine(QtCore.QPointF(0, y), QtCore.QPointF(w, y))
        for c in range(1, 7):
            p.drawLine(QtCore.QPointF(c * cw, head), QtCore.QPointF(c * cw, h))
        lh = fs.height() + 3
        for r in range(6):
            for c in range(7):
                d = start + timedelta(days=r * 7 + c)
                cell = QtCore.QRectF(c * cw, head + r * ch, cw, ch)
                self._cells.append((cell, d))
                num = QtCore.QRectF(cell.left() + 6, cell.top() + 5, fm.horizontalAdvance("00") + 10, fm.height() + 2)
                p.setFont(base)
                if d == today:
                    p.fillRect(num, self.accent); p.setPen(self.on_accent)
                else:
                    p.setPen(self.fg if d.month == self.month.month else dim)
                p.drawText(num, QtCore.Qt.AlignCenter, str(d.day))
                if self._target is not None and self._target == d:
                    p.setPen(QtGui.QPen(self.fg, 1.5)); p.setBrush(QtCore.Qt.NoBrush); p.drawRect(cell.adjusted(1.5, 1.5, -1.5, -1.5))
                items = sorted((o for o in self.occs if self.on_day(o, d)), key=lambda o: (not o.event.all_day, o.start))
                top = num.bottom() + 4; room = int((cell.bottom() - top - 2) // lh)
                shown = items if len(items) <= room else items[:max(0, room - 1)]
                p.setFont(small)
                wide = cw >= 150
                for k, o in enumerate(shown):
                    line = QtCore.QRectF(cell.left() + 4, top + k * lh, cw - 8, lh - 1)
                    lifted = self._press is not None and self._press[0] is o and self._target is not None
                    if self.coloured:
                        fill, ink, _dot = block_look(o.event, self.fg, self.bg, True)
                        p.fillRect(line, faded(fill, 0.45) if lifted else fill); p.setPen(ink)
                        text_rect = line.adjusted(4, 0, -3, 0)
                    elif o.event.all_day:
                        p.fillRect(line, dim if lifted else self.fg); p.setPen(self.bg)
                        paint_dot(p, QtCore.QPointF(line.left() + 7, line.center().y()), o.event, self.fg)
                        text_rect = line.adjusted(15, 0, -3, 0)
                    else:
                        p.save(); p.setRenderHint(QtGui.QPainter.Antialiasing); p.setPen(QtCore.Qt.NoPen)
                        p.setBrush(QtGui.QColor(ce.color_of(getattr(o.event, "cal_url", "")))); p.drawEllipse(QtCore.QPointF(line.left() + 5, line.center().y()), 3.2, 3.2); p.restore()
                        p.setPen(dim if lifted else self.fg)
                        text_rect = line.adjusted(13, 0, 0, 0)
                    p.setFont(small)
                    label = (fmt_time(o.start) + "  " if wide and not o.event.all_day and o.start.date() == d else "") + o.event.summary
                    p.drawText(text_rect, QtCore.Qt.AlignVCenter | QtCore.Qt.AlignLeft, fs.elidedText(label, QtCore.Qt.ElideRight, int(text_rect.width())))
                    self._lines.append((line, o, d))
                if len(shown) < len(items):
                    p.setPen(dim)
                    p.drawText(QtCore.QRectF(cell.left() + 17, top + len(shown) * lh, cw - 20, lh), QtCore.Qt.AlignVCenter | QtCore.Qt.AlignLeft, f"+{len(items) - len(shown)}")

    def _cell_at(self, pos):
        return next((d for rect, d in self._cells if rect.contains(QtCore.QPointF(pos))), None)

    def mousePressEvent(self, e):
        hit = next(((o, d) for rect, o, d in reversed(self._lines) if rect.contains(QtCore.QPointF(e.pos()))), None)
        self._press = (hit[0], hit[1], e.pos()) if hit else (None, self._cell_at(e.pos()), e.pos())

    def mouseMoveEvent(self, e):
        if self._press and self._press[0] is not None and (e.pos() - self._press[2]).manhattanLength() > 6:
            self._target = self._cell_at(e.pos()); self.setCursor(QtCore.Qt.ClosedHandCursor); self.update()

    def mouseReleaseEvent(self, e):
        press, target = self._press, self._target
        self._press = None; self._target = None; self.unsetCursor(); self.update()
        if not press:
            return
        o, d, _ = press
        if o is not None and target is not None:
            if target != d:
                self.event_moved.emit(o, (target - d).days, 0)
        elif o is not None:
            self.event_clicked.emit(o)
        elif d is not None:
            self.day_clicked.emit(d)

    def mouseDoubleClickEvent(self, e):
        d = self._cell_at(e.pos())
        if d is not None and not any(rect.contains(QtCore.QPointF(e.pos())) for rect, _, _ in self._lines):
            self.new_on_day.emit(d)


class WeekHead(QtWidgets.QWidget):
    """Day headers and the all-day strip: stays put while the time grid scrolls."""
    coloured = False     # events in their calendar's colour instead of black with a dot
    event_clicked = QtCore.pyqtSignal(object)
    GUTTER = 48

    def __init__(self, parent=None):
        super().__init__(parent)
        self.start = date.today(); self.ndays = 7; self.workdays = False
        self.occs = []
        self.fg = QtGui.QColor("#000"); self.bg = QtGui.QColor("#fff"); self.accent = QtGui.QColor("#000"); self.on_accent = QtGui.QColor("#fff")
        self._boxes = []
        self.setFixedHeight(64)

    def set_colors(self, fg, bg, accent=None, on_accent=None):
        self.fg, self.bg = QtGui.QColor(fg), QtGui.QColor(bg)
        self.accent, self.on_accent = QtGui.QColor(accent or fg), QtGui.QColor(on_accent or bg); self.update()

    weekend_clicked = QtCore.pyqtSignal()

    def set_data(self, start, ndays, occs, workdays=False):
        self.start = start; self.ndays = ndays; self.workdays = workdays
        self.all_occs = list(occs)
        self.occs = [o for o in occs if o.event.all_day]
        rows = max((sum(1 for o in self.occs if o.start.date() <= start + timedelta(days=i) < o.end.date()) for i in range(ndays)), default=0)
        self.setFixedHeight((56 if ndays > 1 else 4) + rows * 22 + 4)
        self.update()

    def paintEvent(self, e):
        p = QtGui.QPainter(self)
        p.setRenderHint(QtGui.QPainter.Antialiasing)
        w = self.width(); gutter, header = self.GUTTER, (56 if self.ndays > 1 else 4)
        cols = week_columns(self.start, self.ndays, self.workdays, gutter, w - gutter - 8)
        dim = QtGui.QColor(self.fg); dim.setAlphaF(0.55)
        small = QtGui.QFont(self.font()); small.setPointSizeF(self.font().pointSizeF() * 0.78)
        today = date.today()
        self._boxes = []; self._heads = []
        for d, x, colw in (cols if self.ndays > 1 else []):
            narrow = colw < 70
            rect = QtCore.QRectF(x, 0, colw, header).adjusted(2, 4, -2, -4)
            if not narrow:
                rect = QtCore.QRectF(rect.center().x() - 30, rect.top(), 60, rect.height())
            self._heads.append((rect, d))
            if d == today:
                p.fillRect(rect, self.accent); p.setPen(self.on_accent)
            else:
                p.setPen(dim)
            label = fmt_date(d, "%a").lower()[:1 if narrow else 3]
            p.setFont(small); p.drawText(rect.adjusted(0, 4, 0, -rect.height() / 2), QtCore.Qt.AlignCenter, label)
            p.setPen(self.on_accent if d == today else self.fg); p.setFont(small if narrow else self.font())
            p.drawText(rect.adjusted(0, rect.height() / 2 - 4, 0, 0), QtCore.Qt.AlignCenter, str(d.day))
        self._strip = None
        if self.workdays and self.ndays > 1:
            sx, sw = weekend_strip(gutter, w - gutter - 8)
            self._strip = QtCore.QRectF(sx, 0, sw, self.height())
            busy = {o.start.date() for o in self.all_occs}
            p.setFont(small)
            for i, d in enumerate([self.start + timedelta(days=k) for k in range(self.ndays) if (self.start + timedelta(days=k)).weekday() >= 5]):
                p.setPen(self.fg if d == today else dim)
                p.drawText(QtCore.QRectF(sx, 8 + i * 22, sw, 20), QtCore.Qt.AlignCenter, fmt_date(d, "%a").lower()[:2] + ("·" if d in busy else ""))
        for d, x, colw in cols:
            y = header
            for o in self.occs:
                if o.start.date() <= d < o.end.date():
                    rect = QtCore.QRectF(x, y, colw, 20).adjusted(2, 0, -2, 0)
                    fill, ink, dot = block_look(o.event, self.fg, self.bg, self.coloured)
                    p.fillRect(rect, fill); p.setPen(ink); p.setFont(small)
                    dot = dot and rect.width() >= 30
                    p.drawText(rect.adjusted(4, 0, -16 if dot else -4, 0), QtCore.Qt.AlignVCenter | QtCore.Qt.AlignLeft, p.fontMetrics().elidedText(o.event.summary, QtCore.Qt.ElideRight, int(rect.width()) - (20 if dot else 8)))
                    if dot:
                        paint_dot(p, QtCore.QPointF(rect.right() - 8, rect.center().y()), o.event, self.fg)
                        p.setFont(small)
                    self._boxes.append((rect, o)); y += 22

    day_clicked = QtCore.pyqtSignal(object)

    def mousePressEvent(self, e):
        for rect, o in self._boxes:
            if rect.contains(e.pos()):
                self.event_clicked.emit(o); return
        if getattr(self, "_strip", None) is not None and self._strip.contains(e.pos()):
            self.weekend_clicked.emit(); return
        if self.ndays > 1:
            for rect, d in self._heads:
                if rect.contains(e.pos()):
                    self.day_clicked.emit(d); return


# The question asked of a repeating event, by what is being done to it.
SCOPE_LABELS = {
    "move": ("move only this event", "move this and the following events", "move the whole series"),
    "resize": ("change the length of only this event", "change the length of this and the following events", "change the length of the whole series"),
    "edit": ("edit only this event", "edit this and the following events", "edit the whole series"),
    "delete": ("delete only this event", "delete this and the following events", "delete the whole series"),
}


class WeekGrid(QtWidgets.QWidget):
    """The 24-hour time grid of one week (scrolls). A block dragged with the mouse moves by
    quarter hours and whole columns; event_moved carries the shift on release. Its lower edge,
    dragged the same way, stretches or shortens it by quarter hours, the start staying put;
    event_resized carries the minutes the end moved."""
    coloured = False     # events in their calendar's colour instead of black with a dot
    event_clicked = QtCore.pyqtSignal(object)
    event_moved = QtCore.pyqtSignal(object, int, int)   # (occ, days, minutes)
    event_resized = QtCore.pyqtSignal(object, int)      # (occ, minutes the end moved)
    slot_clicked = QtCore.pyqtSignal(object, int)   # (date, hour)
    weekend_clicked = QtCore.pyqtSignal()
    HOUR = 48
    TOP = 8
    EDGE = 6      # the lower edge of a block that the mouse can take, in pixels

    def __init__(self, parent=None):
        super().__init__(parent)
        self.start = date.today(); self.ndays = 7; self.workdays = False
        self.occs = []
        self.fg = QtGui.QColor("#000"); self.bg = QtGui.QColor("#fff"); self.accent = QtGui.QColor("#000"); self.on_accent = QtGui.QColor("#fff")
        self.setMinimumHeight(24 * self.HOUR + 2 * self.TOP)
        self._boxes = []
        self._press = None    # (occ, column index, start minute, end minute, press point, real end minute or None) while the mouse is down on a block;
                              # the real end is given when the lower edge was taken
        self._drag = None     # (occ, days shift, new start minute[, new end minute]) while it is dragged or stretched
        self.setMouseTracking(True)   # the cursor says where the lower edge can be taken
        self._settled = None  # the last drop, kept in place until the events come back refreshed

    def set_occs(self, occs):
        self.occs = occs; self._settled = None; self.update()

    def set_colors(self, fg, bg, accent=None, on_accent=None):
        self.fg, self.bg = QtGui.QColor(fg), QtGui.QColor(bg)
        self.accent, self.on_accent = QtGui.QColor(accent or fg), QtGui.QColor(on_accent or bg); self.update()

    def paintEvent(self, e):
        p = QtGui.QPainter(self)
        p.setRenderHint(QtGui.QPainter.Antialiasing)
        w = self.width(); gutter, top = WeekHead.GUTTER, self.TOP
        cols = week_columns(self.start, self.ndays, self.workdays, gutter, w - gutter - 8)
        dim = QtGui.QColor(self.fg); dim.setAlphaF(0.55)
        rule = QtGui.QColor(self.fg); rule.setAlphaF(0.25)
        dimbg = QtGui.QColor(self.bg); dimbg.setAlphaF(0.7)
        small = QtGui.QFont(self.font()); small.setPointSizeF(self.font().pointSizeF() * 0.78)
        today = date.today()
        self._boxes = []
        p.setPen(rule)
        for hh in range(25):
            y = top + hh * self.HOUR
            p.drawLine(QtCore.QPointF(gutter, y), QtCore.QPointF(w - 8, y))
        edges = [c[1] for c in cols] + ([weekend_strip(gutter, w - gutter - 8)[0]] if self.workdays else []) + [w - 8]
        for x in edges:
            p.drawLine(QtCore.QPointF(x, top), QtCore.QPointF(x, top + 24 * self.HOUR))
        p.setPen(dim); p.setFont(small)
        for hh in range(24):
            p.drawText(QtCore.QRectF(0, top + hh * self.HOUR - 8, gutter - 6, 16), QtCore.Qt.AlignRight | QtCore.Qt.AlignVCenter, f"{hh:02d}")
        fm_small = QtGui.QFontMetrics(small)
        ghost = self._drag or self._settled
        lifted = None   # the dragged block, painted last so that it sits over the others
        for ci, (d, cx, colw) in enumerate(cols):
            items = []
            for o in self.occs:
                if o.event.all_day or o.start.date() != d:
                    continue
                s = o.start.hour * 60 + o.start.minute
                e_end = o.end if o.end.date() == d else datetime.combine(d, datetime.max.time(), tzinfo=o.start.tzinfo)
                e = max(e_end.hour * 60 + e_end.minute, s + 25)
                items.append((s, e, o))
            for s, e, o, lane, lanes in place_lanes(items):
                lane_w = (colw - 4) / lanes
                x0 = cx + 2 + lane * lane_w
                if ghost and ghost[0] is o:
                    # where it was lifted from: the column and time it was dropped on, whole width
                    tci = max(0, min(len(cols) - 1, ci + ghost[1])); ns = ghost[2]
                    ne = ghost[3] if len(ghost) > 3 else None     # stretched by its lower edge
                    lifted = (o, cols[tci][1], cols[tci][2], ns, max(ne, ns + 25) if ne else ns + e - s, lane_w, lane, lanes, ci, s, e, ne)
                    continue
                self._paint_block(p, o, cx, colw, lane_w, lane, lanes, s, e, fm_small, small, dimbg, label=fmt_time(o.start))
        for d, cx, colw in cols:
            if d != today:
                continue
            now = datetime.now()
            y = top + (now.hour + now.minute / 60) * self.HOUR
            p.setPen(QtGui.QPen(self.bg, 4)); p.drawLine(QtCore.QPointF(cx, y), QtCore.QPointF(cx + colw, y))
            p.setPen(QtGui.QPen(self.fg, 2)); p.drawLine(QtCore.QPointF(cx, y), QtCore.QPointF(cx + colw, y))
            p.setBrush(self.bg); p.setPen(QtCore.Qt.NoPen); p.drawEllipse(QtCore.QPointF(cx, y), 5, 5)
            p.setBrush(self.fg); p.drawEllipse(QtCore.QPointF(cx, y), 3, 3)
        if lifted:
            o, cx, colw, s, e, lane_w, lane, lanes, ci, s0, e0, ne = lifted
            self._boxes.append((QtCore.QRectF(cols[ci][1] + 2 + lane * lane_w, top + s0 / 60 * self.HOUR, lane_w, (e0 - s0) / 60 * self.HOUR), o))
            le = ne if ne else e
            label = f"{s // 60:02d}:{s % 60:02d} – {(le // 60) % 24:02d}:{le % 60:02d}"
            self._paint_block(p, o, cx, colw, colw - 4, 0, 1, s, e, fm_small, small, dimbg, label=label, frame=True)

    def _paint_block(self, p, o, cx, colw, lane_w, lane, lanes, s, e, fm_small, small, dimbg, label, frame=False):
        top = self.TOP
        x0 = cx + 2 + lane * lane_w
        y0 = top + s / 60 * self.HOUR; y1 = top + e / 60 * self.HOUR
        # solid blocks: the white between them is the free time
        rect = QtCore.QRectF(x0, y0, lane_w - (1 if lane < lanes - 1 else 0), y1 - y0 - 1)
        fill, ink, dot = block_look(o.event, self.fg, self.bg, self.coloured)
        p.fillRect(rect, fill)
        dot = dot and rect.width() >= 22 and rect.height() >= 14
        if dot:
            paint_dot(p, QtCore.QPointF(rect.right() - 7, rect.top() + 7), o.event, self.fg)
        if frame:
            p.setPen(QtGui.QPen(self.bg, 1)); p.setBrush(QtCore.Qt.NoBrush); p.drawRect(rect.adjusted(1, 1, -1, -1))
        show_time = rect.height() >= fm_small.height() * 2 + 8
        inner = rect.adjusted(4, 2, -14 if dot else -4, -(fm_small.height() + 3) if show_time else -2)
        whole = int(inner.height() // fm_small.lineSpacing()) * fm_small.lineSpacing()
        inner.setHeight(max(whole, fm_small.lineSpacing()))
        p.save(); p.setClipRect(rect.adjusted(2, 1, -2, -1))
        p.setFont(small); p.setPen(ink)
        flags = QtCore.Qt.AlignTop | QtCore.Qt.AlignLeft | (QtCore.Qt.TextWordWrap if lane_w >= 44 else 0)
        p.drawText(inner, flags, o.event.summary)
        if show_time:
            p.setPen(faded(ink, 0.75) if self.coloured else dimbg)
            if not frame and self.ndays == 1 and o.event.location:
                label += " · " + o.event.location
            p.drawText(rect.adjusted(4, 0, -4, -3), QtCore.Qt.AlignBottom | QtCore.Qt.AlignLeft, label)
        p.restore()
        if not frame:
            self._boxes.append((rect, o))

    def _columns(self):
        gutter = WeekHead.GUTTER
        return week_columns(self.start, self.ndays, self.workdays, gutter, self.width() - gutter - 8)

    def _edge_end(self, rect, o, pos):
        """The real end minute of the block when pos is on its lower edge, else None. An event
        running past midnight has its end in another column, and is not stretched here."""
        if o.event.all_day or o.end.date() != o.start.date() or rect.height() < 12:
            return None
        if not (rect.left() <= pos.x() <= rect.right() and rect.bottom() - self.EDGE <= pos.y() <= rect.bottom() + 2):
            return None
        return o.end.hour * 60 + o.end.minute

    def mousePressEvent(self, e):
        for rect, o in reversed(self._boxes):
            if rect.contains(e.pos()) or self._edge_end(rect, o, e.pos()) is not None:
                # a click opens the event on release; a move first lifts it (or, from its lower edge, stretches it)
                ci = next((i for i, (d, cx, colw) in enumerate(self._columns()) if cx <= rect.center().x() < cx + colw), 0)
                s = int(round((rect.top() - self.TOP) / self.HOUR * 60)); en = int(round((rect.bottom() + 1 - self.TOP) / self.HOUR * 60))
                self._press = (o, ci, s, en, e.pos(), self._edge_end(rect, o, e.pos())); return
        gutter = WeekHead.GUTTER
        if self.workdays:
            sx, sw = weekend_strip(gutter, self.width() - gutter - 8)
            if sx <= e.pos().x() < sx + sw:
                self.weekend_clicked.emit(); return
        if self.TOP <= e.pos().y() < self.TOP + 24 * self.HOUR:
            for d, cx, colw in self._columns():
                if cx <= e.pos().x() < cx + colw:
                    self.slot_clicked.emit(d, int((e.pos().y() - self.TOP) / self.HOUR)); return

    def mouseMoveEvent(self, e):
        if not self._press:
            on_edge = any(self._edge_end(rect, o, e.pos()) is not None for rect, o in self._boxes)
            if on_edge: self.setCursor(QtCore.Qt.SizeVerCursor)
            else: self.unsetCursor()
            return
        o, ci, s, en, at, real_end = self._press
        dx, dy = e.pos().x() - at.x(), e.pos().y() - at.y()
        if not self._drag and abs(dx) < 6 and abs(dy) < 6:
            return
        if real_end is not None:
            raw = dy / self.HOUR * 60
            ne = real_end if abs(raw) < 5 else max(s + 15, min(1440, int(round((real_end + raw) / 15)) * 15))
            self._drag = (o, 0, s, ne); self.update(); return
        cols = self._columns()
        days = max(-ci, min(len(cols) - 1 - ci, int(round(dx / cols[0][2]))))
        raw = dy / self.HOUR * 60
        ns = s if abs(raw) < 5 else max(0, min(1440 - min(en - s, 1440), int(round((s + raw) / 15)) * 15))
        self._drag = (o, days, ns); self.update()

    def mouseReleaseEvent(self, e):
        press, drag = self._press, self._drag
        self._press = self._drag = None
        if not press:
            return
        o, ci, s, en, at, real_end = press
        if drag is None:
            self.event_clicked.emit(o); return
        if real_end is not None:
            if drag[3] != real_end:
                self._settled = drag
                self.event_resized.emit(o, drag[3] - real_end)
            self.update(); return
        _, days, ns = drag
        if days or ns != s:
            self._settled = drag
            self.event_moved.emit(o, days, ns - s)
        self.update()


# ------------------------------------------------------------------------------------------
# Small helpers: text rows, prompts
# ------------------------------------------------------------------------------------------

# With a colour theme everything that can be clicked is a rounded card on the surface: the rows,
# the buttons, the fields; the two inks stay text on the page. Set by Main.apply_style.
LOOK = {"tiles": False}
CARD_PAD = (12, 1)      # the inset of a card's text from its edge, sideways and above the row's own 7 px (3 px for a calendar line)


def row_margins(kind="row"):
    """The inner margins of a row ("row": a text row, "cal": a calendar's line of the left column):
    with tiles, the padding of its card; in the inks, the row as it always was."""
    top, pad = (7, CARD_PAD[1]) if kind == "row" else (3, 2)
    return (CARD_PAD[0], top + pad, CARD_PAD[0], top + pad) if LOOK["tiles"] else (0, top, 0, top)


def card(w):
    """The widget is a card with a colour theme (the style sheet paints QWidget#card); in the
    inks nothing is painted and it stays a plain row."""
    w.setObjectName("card"); w.setAttribute(QtCore.Qt.WA_StyledBackground, True)
    return w


def remargin(root):
    """After a theme change, the rows already on screen take the padding of a card or lose it;
    the pages are redrawn anyway, this is for the left column."""
    for w in root.findChildren(QtWidgets.QWidget):
        kind = w.property("row")
        if not kind or w.layout() is None: continue
        l, t, r, b = row_margins("cal" if kind == "cal" else "row")
        if kind in ("pad", "cal"): w.layout().setContentsMargins(l, t, r, b)
        elif kind == "line": w.layout().setContentsMargins(l, 0, 0, 0)
        elif kind == "inner": w.layout().setContentsMargins(0, t, r, b)
        elif kind == "lead": w.layout().setContentsMargins(0, int(w.property("top")) + t - 7, 0, 0)


def row(text, secondary=None, size=None, dim_secondary=True, click=None, obj=None, role=None, pad=False):
    """A line of text and, under it, a dim smaller line: the Reader's row. role "tile" is the
    Android row size, "big" a page title; without it, the title size of the menus. A row with a
    click is a card with a colour theme; pad gives a flat row the same inset as the cards around it."""
    w = QtWidgets.QWidget()
    lay = QtWidgets.QVBoxLayout(w); lay.setSpacing(1)
    if click or pad:
        lay.setContentsMargins(*row_margins()); w.setProperty("row", "pad")
    else:
        lay.setContentsMargins(0, 7, 0, 7)
    t = QtWidgets.QLabel(text); t.setWordWrap(True)
    if role or size:
        t.setProperty("role", role or "tile")
    if obj:
        t.setObjectName(obj)
    lay.addWidget(t)
    if secondary:
        s = QtWidgets.QLabel(secondary); s.setObjectName("dim"); s.setProperty("role", "small"); s.setWordWrap(True); lay.addWidget(s)
    if click:
        card(w); w.setCursor(QtCore.Qt.PointingHandCursor); w.mousePressEvent = lambda e: void(click)
    return w


class TimeMask:
    """A time typed as digits around a ":" that is always there: "1830", "18.30", "18,30",
    "18h30", "9h15", "930" all read as hours and minutes. A separator typed by hand fixes where
    the hour ends; otherwise it is guessed ("18" → 18:, "9" → 9:, "230" → 2:30, "1830" → 18:30).
    Backspace over the ":" removes the hour's last digit, so the separator never goes away."""
    SEPS = ":.,hH"

    def __init__(self, initial=""):
        self.digits = "".join(c for c in initial if c.isdigit())[:4]
        self.cut = None   # the hour's length when the user typed a separator, else guessed

    def hour_len(self):
        d = self.digits
        if self.cut is not None:
            return min(self.cut, len(d))
        if len(d) <= 1: return len(d)
        if len(d) == 2: return 2 if int(d) <= 23 else 1
        if len(d) == 3: return 1 if int(d[1:]) <= 59 else 2
        return 2

    @property
    def text(self):
        h = self.hour_len()
        return self.digits[:h] + ":" + self.digits[h:]

    def apply(self, typed):
        """What the field should show after a keystroke that left it as `typed`."""
        nd = "".join(c for c in typed if c.isdigit())
        seps = sum(1 for c in typed if c in self.SEPS)
        if nd == self.digits:
            if seps == 0 and self.digits:          # the ":" was deleted: the hour loses a digit
                h = self.hour_len(); self.digits = self.digits[:h - 1] + self.digits[h:]; self.cut = None
            elif seps > 1 and self.digits:         # a separator typed: the hour ends here
                self.cut = min(len(self.digits), 2)
        else:
            if not nd.startswith(self.digits):     # replaced, not extended: guess again
                self.cut = None
            self.digits = nd[:4 if self.cut is None else self.cut + 2]
            if self.cut is not None and len(self.digits) < self.cut:
                self.cut = None
        return self.text

    @staticmethod
    def parse(text):
        """(hour, minute) of a masked text, or None. A lone minute digit is tens: 18:3 → 18:30."""
        if ":" not in text:
            return None
        h, m = text.split(":", 1)
        if not h.isdigit() or (m and not m.isdigit()):
            return None
        hh, mm = int(h), (int(m.ljust(2, "0")) if m else 0)
        return (hh, mm) if 0 <= hh <= 23 and 0 <= mm <= 59 else None


def scrolling_page(window):
    """The widget a window's content is laid on. It scrolls when the screen is too small for it."""
    area = QtWidgets.QScrollArea()
    area.setWidgetResizable(True)
    area.setFrameShape(QtWidgets.QFrame.NoFrame)
    page = QtWidgets.QWidget()
    area.setWidget(page)
    box = QtWidgets.QVBoxLayout(window)
    box.setContentsMargins(0, 0, 0, 0)
    box.addWidget(area)
    return page


class Fit(QtCore.QObject):
    """A window as tall as its content asks for at its width, now and when a message comes.
    Left to itself Qt counts a wrapped text for fewer lines than it takes, and a height given
    in pixels squeezes the fields once the text is larger or longer than the day it was chosen.
    The width is in characters, so it follows the text size; the screen is the limit."""

    def __init__(self, window, chars, page=None):
        super().__init__(window)
        self.window, self.chars, self.page = window, chars, page or window
        window.installEventFilter(self)
        self.page.installEventFilter(self)
        self.fit()

    def eventFilter(self, obj, event):
        kind = event.type()
        if obj is self.window and kind == QtCore.QEvent.Show:
            self.fit()
        elif obj is self.page and kind == QtCore.QEvent.LayoutRequest and self.window.isVisible():
            self.fit()          # a text changed: Qt has refreshed the layout's sizes before telling
        return False

    def fit(self):
        w, lay = self.window, self.page.layout()
        w.ensurePolished()
        for child in w.findChildren(QtWidgets.QWidget):
            child.ensurePolished()      # the sizes of the style sheet, known before the first show
        shown = w.isVisible()
        if not shown:
            lay.invalidate()    # sizes cached before the style sheet was applied. Qt answers with a
            # LayoutRequest once the window is shown; fitting again on it would invalidate again,
            # and the window would fit itself without end (the main thread spinning, and on GNOME
            # Wayland the GTK file dialog never getting its turn to draw: an invisible window).
        screen = QtWidgets.QApplication.screenAt(w.geometry().center()) if shown else None
        room = (screen or QtWidgets.QApplication.primaryScreen()).availableGeometry().size() - QtCore.QSize(40, 80)
        width = max(self.chars * w.fontMetrics().averageCharWidth(), lay.totalMinimumSize().width(), w.width() if shown else 0)
        need = lay.totalHeightForWidth(width) if lay.hasHeightForWidth() else lay.totalSizeHint().height()
        height = min(need, max(room.height(), 240))
        area = w.findChild(QtWidgets.QScrollArea)
        if need > height and area and not shown:
            width += area.verticalScrollBar().sizeHint().width()      # the page keeps its width beside the scroll bar
        width = min(width, max(room.width(), 320))
        if not shown:
            w.setMinimumSize(width, height)
            w.resize(width, height)
        elif height > w.height():
            w.setMinimumHeight(height)
            w.resize(w.width(), height)


class TextPrompt(QtWidgets.QDialog):
    """A line (or a box) of text to type. With select_all the suggestion opens selected, so the
    first key replaces it instead of landing after its last character; time_mask keeps a ":"
    in the field whatever is typed (see TimeMask)."""
    def __init__(self, title, initial="", multiline=False, parent=None, select_all=False, time_mask=False):
        super().__init__(parent)
        self.setWindowTitle(title)
        lay = QtWidgets.QVBoxLayout(self)
        lab = QtWidgets.QLabel(title); lab.setObjectName("dim"); lay.addWidget(lab)
        if multiline:
            self.edit = QtWidgets.QPlainTextEdit(initial)
        else:
            self.edit = QtWidgets.QLineEdit(initial); self.edit.returnPressed.connect(self.accept)
            if time_mask:
                self.mask = TimeMask(initial); self.edit.setText(self.mask.text)
                self.edit.textEdited.connect(self._masked)
            if select_all:
                self.edit.selectAll()
        lay.addWidget(self.edit)
        btns = QtWidgets.QHBoxLayout(); btns.addStretch(1)
        c = QtWidgets.QPushButton(_("cancel")); c.clicked.connect(self.reject); btns.addWidget(c)
        ok = QtWidgets.QPushButton(_("ok")); ok.setDefault(True); ok.clicked.connect(self.accept); btns.addWidget(ok)
        lay.addLayout(btns)
        Fit(self, 58)

    def _masked(self, typed):
        self.edit.setText(self.mask.apply(typed)); self.edit.setCursorPosition(len(self.edit.text()))

    def value(self):
        return self.edit.toPlainText() if isinstance(self.edit, QtWidgets.QPlainTextEdit) else self.edit.text()


class DatePick(QtWidgets.QDialog):
    def __init__(self, initial, fg, bg, parent=None, accent=None, on_accent=None):
        super().__init__(parent)
        self.setWindowTitle(_("date"))
        self.value = initial
        lay = QtWidgets.QVBoxLayout(self)
        nav = QtWidgets.QHBoxLayout()
        prev = QtWidgets.QLabel("‹"); nxt = QtWidgets.QLabel("›"); self.title = QtWidgets.QLabel(); self.title.setObjectName("dim")
        prev.setObjectName("arrow"); nxt.setObjectName("arrow")
        QtWidgets.QShortcut(QtGui.QKeySequence("Left"), self, lambda: self._move(-1)); QtWidgets.QShortcut(QtGui.QKeySequence("Right"), self, lambda: self._move(1))
        for l in (prev, nxt):
            l.setCursor(QtCore.Qt.PointingHandCursor)
        nav.addWidget(prev); nav.addWidget(self.title, 1, QtCore.Qt.AlignCenter); nav.addWidget(nxt)
        lay.addLayout(nav)
        self.grid = MonthGrid(); self.grid.set_colors(fg, bg, accent, on_accent); self.grid.set_month(initial); self.grid.selected = initial
        self.grid.setMinimumSize(320, 260)
        self.grid.day_clicked.connect(self._pick)
        lay.addWidget(self.grid)
        prev.mousePressEvent = lambda e: self._move(-1)
        nxt.mousePressEvent = lambda e: self._move(1)
        self._refresh()

    def _refresh(self):
        self.title.setText(month_year(self.grid.month).lower())

    def _move(self, delta):
        m = self.grid.month
        y, mo = m.year, m.month + delta
        if mo == 0: y, mo = y - 1, 12
        if mo == 13: y, mo = y + 1, 1
        self.grid.set_month(date(y, mo, 1)); self._refresh()

    def _pick(self, d):
        self.value = d; self.accept()


# ------------------------------------------------------------------------------------------
# Main window
# ------------------------------------------------------------------------------------------

REMINDERS = [None, 0, 10, 30, 60, 120, 1440]
REPEATS = [("", _("does not repeat")), ("FREQ=DAILY", _("every day")), ("FREQ=WEEKLY", _("every week")), ("FREQ=MONTHLY", _("every month")), ("FREQ=YEARLY", _("every year"))]


def reminder_label(m):
    if m is None: return _("no reminder")
    if m == 0: return _("at the time of the event")
    if m < 60: return _("%1 minutes before", m)
    if m < 1440: return _("%1 hours before", m // 60)
    return _("%1 days before", m // 1440)


# ------------------------------------------------------------------------------------------
# The assistant: an instruction typed or dictated, carried out on the calendars (see assistant.py)
# ------------------------------------------------------------------------------------------

_A_WHEN = re.compile(r"(\d{4})-(\d{1,2})-(\d{1,2})(?:[T ](\d{1,2}):(\d{2})(?::\d{2})?)?$")
_A_DAYS = ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday")
A_ROWS = 200          # occurrences handed over by one find_events
A_SPAN = 1100         # days one find_events may cover


class ToolError(Exception):
    """What a tool answers when it cannot do what was asked: said to the assistant, in English."""


def a_when(text):
    """A day or a moment as the assistant writes it → (datetime in local time, True when a day alone)."""
    m = _A_WHEN.match(str(text or "").strip())
    if not m:
        raise ToolError("'%s' is not a date: write YYYY-MM-DD or YYYY-MM-DDTHH:MM" % text)
    y, mo, d, h, mi = m.groups()
    try:
        return datetime(int(y), int(mo), int(d), int(h or 0), int(mi or 0), tzinfo=LOCAL), h is None
    except ValueError as e:
        raise ToolError("'%s' is not a date: %s" % (text, e))


def when_text(start, end, all_day):
    """When an event is, in the user's words; for a whole day, end is its last day."""
    day = lambda d: fmt_date(d, "%a %-d %b %Y").lower()
    if all_day:
        return day(start) + (" – " + day(end) if end.date() != start.date() else "") + " · " + _("all day")
    if end.date() == start.date():
        return "%s · %s – %s" % (day(start), fmt_time(start), fmt_time(end))
    return "%s %s – %s %s" % (day(start), fmt_time(start), day(end), fmt_time(end))


class AssistantTools:
    """What the assistant can do, as methods of the main window: each takes the tool's input and
    a `reply(text, is_error=False)` it calls when the work is done. Reading is done at once;
    a change or a deletion is first shown to the user in the assistant's window, and written
    only on their yes. The writing itself is the form's (edit_state, save_state)."""

    def assistant_tool(self, name, args, reply):
        fn = getattr(self, "_a_" + name, None) if name in ai.TOOL_NAMES else None
        if fn is None:
            reply("no such tool: %s" % name, True); return
        try:
            fn(args, reply)
        except ToolError as e:
            reply(str(e), True)
        except Exception as e:
            reply("the app could not do this: %s" % err_text(e), True)

    def assistant_context(self):
        """The line every instruction starts with: the present moment and the coming days with
        their weekday — a model left to count weekdays by itself gets some wrong."""
        now = datetime.now(LOCAL); today = now.date()
        days = ", ".join("%s %s%s" % (_A_DAYS[(today + timedelta(days=i)).weekday()][:3], (today + timedelta(days=i)).isoformat(), " (today)" if i == 0 else "") for i in range(15))
        zone = getattr(LOCAL, "key", None) or now.strftime("UTC%z")
        return "[now: %s %s; time zone: %s; the week starts on %s; coming days: %s]" % (
            _A_DAYS[today.weekday()], now.strftime("%Y-%m-%d %H:%M"), zone, "Monday" if self.cfg.get("week_monday", True) else "Sunday", days)

    # ---- what the assistant is told about calendars and events

    def _a_calendars(self):
        """[(id, name, url, writable)]: the ids hold for as long as the list of calendars does."""
        return [("c%d" % (i + 1), n, u, w) for i, (n, u, w) in enumerate(self.calendars)]

    def _a_calendar(self, cid):
        for i, n, u, w in self._a_calendars():
            if cid in (i, n):
                if not w: raise ToolError("the calendar '%s' is read-only" % n)
                return u
        raise ToolError("no calendar with the id '%s': see list_calendars" % cid)

    def _a_default_calendar(self):
        writable = self.writable_calendars()
        if not writable:
            raise ToolError("none of the user's calendars can be written to")
        default = self.cfg.get("default_calendar")
        return default if default in [u for _n, u in writable] else writable[0][1]

    def _a_occ(self, ref):
        o = getattr(self, "_a_refs", {}).get(str(ref))
        if o is None:
            raise ToolError("no event with the id '%s': call find_events and use an id it returns" % ref)
        return o

    def _a_repeats(self, ev):
        return bool(ev.google.get("recurring")) if is_google(ev) else series_master(ev) is not None

    def _a_brief(self, o, full=False):
        if not hasattr(self, "_a_refs"): self._a_refs = {}; self._a_no = 0
        self._a_no += 1; ref = "e%d" % self._a_no; self._a_refs[ref] = o
        ev = o.event
        d = {"id": ref, "title": ev.summary}
        if ev.all_day:
            d.update(start=o.start.date().isoformat(), end=(o.end - timedelta(days=1)).date().isoformat(), all_day=True)
        else:
            d.update(start=o.start.strftime("%Y-%m-%dT%H:%M"), end=o.end.strftime("%Y-%m-%dT%H:%M"))
        d["weekday"] = _A_DAYS[o.start.weekday()]
        d["calendar"] = o.cal_name
        if ev.location: d["location"] = ev.location
        if self._a_repeats(ev): d["repeats"] = True
        if not ev.writable: d["read_only"] = True
        if full:
            d["description"] = ev.description
            d["reminder_minutes"] = -1 if ev.reminder is None else ev.reminder
            rule = ev.rrule or getattr(ev, "series_rule", "")
            if rule: d["repeat"] = rule
            d["account"] = self.account_of(getattr(ev, "cal_url", ""))
        elif ev.description:
            d["description"] = ev.description if len(ev.description) <= 240 else ev.description[:240] + "… (get_event has all of it)"
        return d

    # ---- reading

    def _a_list_calendars(self, args, reply):
        hidden = set(self.cfg.get("hidden_calendars", []))
        try: default = self._a_default_calendar()
        except ToolError: default = None
        reply(json.dumps({"calendars": [dict({"id": i, "name": n, "account": self.account_of(u), "writable": bool(w), "shown": u not in hidden},
                                             **({"default": True} if u == default else {})) for i, n, u, w in self._a_calendars()]}, ensure_ascii=False))

    def _a_find_events(self, args, reply):
        first, _d = a_when(args.get("start")); last, _d = a_when(args.get("end"))
        first = first.replace(hour=0, minute=0); last = last.replace(hour=0, minute=0)
        if last < first:
            raise ToolError("end is before start")
        if (last - first).days > A_SPAN:
            raise ToolError("more than three years: ask for a shorter range")
        if not self.calendars:
            raise ToolError("no calendar is connected yet")
        words = fold(str(args.get("query") or "")).split()
        ws, we = first, last + timedelta(days=1)

        def found(occs):
            out = []
            for o in occs:
                if o.end <= ws or o.start >= we:
                    continue
                ev = o.event
                if words and not all(w in fold(" ".join((ev.summary, ev.location, ev.description, o.cal_name))) for w in words):
                    continue
                out.append(o)
            answer = {"events": [self._a_brief(o) for o in out[:A_ROWS]]}
            if len(out) > A_ROWS:
                answer["more"] = "%d more not listed: ask for a shorter range or add a query" % (len(out) - A_ROWS)
            reply(json.dumps(answer, ensure_ascii=False))
        self.run(self.fetcher(ws, we), found, lambda msg: reply("the calendars could not be read: %s" % msg, True))

    def _a_get_event(self, args, reply):
        reply(json.dumps(self._a_brief(self._a_occ(args.get("event")), full=True), ensure_ascii=False))

    def _a_show_calendar(self, args, reply):
        d = a_when(args.get("date"))[0].date()
        view = args.get("view") or "week"
        {"day": self.show_day_grid, "month": self.show_month, "agenda": self.show_day}.get(view, self.show_week)(d)
        reply("shown")

    # ---- writing

    def _a_fill(self, st, args, new):
        """The tool's fields laid over a form state. Returns the calendar's name when it changes."""
        if "title" in args: st["summary"] = str(args["title"])
        length = st["end"] - st["start"]
        if args.get("start"):
            start, day_only = a_when(args["start"])
            if "all_day" in args: st["all_day"] = bool(args["all_day"])
            elif new: st["all_day"] = day_only
            if day_only and not st["all_day"]:
                # a day alone for an event at set hours: that day, the same hours
                if new: raise ToolError("an event at set hours needs its start time: YYYY-MM-DDTHH:MM")
                start = start.replace(hour=st["start"].hour, minute=st["start"].minute)
            st["start"] = start.replace(hour=0, minute=0) if st["all_day"] else start
            st["end"] = st["start"] + (length if not new else timedelta(0) if st["all_day"] else timedelta(hours=1))
        elif "all_day" in args and bool(args["all_day"]) != st["all_day"]:
            st["all_day"] = bool(args["all_day"])
            if st["all_day"]:
                st["start"] = st["start"].replace(hour=0, minute=0); st["end"] = st["end"].replace(hour=0, minute=0)
            else:
                raise ToolError("to give a whole-day event set hours, give start (and end) with their time")
        if args.get("end"):
            end, day_only = a_when(args["end"])
            if st["all_day"]: end = end.replace(hour=0, minute=0)
            elif day_only: end = end.replace(hour=st["end"].hour, minute=st["end"].minute)
            st["end"] = end
        if "location" in args: st["location"] = str(args["location"] or "")
        if "description" in args: st["description"] = str(args["description"] or "")
        if "reminder_minutes" in args:
            try: m = int(args["reminder_minutes"])
            except (TypeError, ValueError): raise ToolError("reminder_minutes is a number of minutes")
            st["reminder"] = None if m < 0 else m
        if "repeat" in args:
            rule = re.sub(r"(?i)^RRULE:", "", str(args["repeat"] or "").strip())
            if rule:
                try:
                    from dateutil.rrule import rrulestr
                    rrulestr(ce.local_until(rule), dtstart=st["start"].replace(tzinfo=None))
                except Exception as e:
                    raise ToolError("'%s' is not a valid RRULE: %s" % (rule, e))
            if st.get("scope") == "this" and rule:
                raise ToolError("one occurrence cannot repeat by itself: use scope 'following' or 'series' to change the rule")
            if st.get("scope") != "this": st["rrule"] = rule
        if args.get("calendar"):
            url = self._a_calendar(str(args["calendar"]))
            if url != st["cal"]:
                if st.get("scope") in ("this", "following"):
                    raise ToolError("one occurrence stays in its series' calendar: use scope 'series' to move it to another calendar")
                st["cal"] = url
        problem = self.state_problem(st)
        if problem:
            raise ToolError("a title is needed" if problem == _("title") else "the end is before the start")

    def _a_lines(self, st):
        """A state as the lines shown to the user: [(label, text)]."""
        cal = next((n for n, u, _w in self.calendars if u == st["cal"]), "")
        rule = st.get("rrule") or ""
        return [(_("title"), st["summary"]), (_("day"), when_text(st["start"], st["end"], st["all_day"])), (_("calendar"), cal),
                (_("location"), st["location"]), (_("description"), st["description"]), (_("reminder"), reminder_label(st["reminder"])),
                (_("repeat"), dict(REPEATS).get(rule, rule))]

    def _a_done(self, st, verb):
        return "%s: \"%s\", %s %s, calendar %s. Its id has changed: find it again before changing it further." % (
            verb, st["summary"], _A_DAYS[st["start"].weekday()],
            st["start"].date().isoformat() + (" (whole day)" if st["all_day"] else st["start"].strftime(" %H:%M") + st["end"].strftime("–%H:%M")),
            next((n for n, u, _w in self.calendars if u == st["cal"]), "?"))

    def _a_create_event(self, args, reply):
        if not self.writable_calendars():
            raise ToolError("none of the user's calendars can be written to")
        st = self.edit_state(None)
        st["cal"] = self._a_default_calendar()
        if not args.get("start"):
            raise ToolError("start is needed")
        self._a_fill(st, args, new=True)
        day = st["start"].date()

        def written(_day):
            self.sync()
            self.assistant.did(_("created"), st["summary"], when_text(st["start"], st["end"], st["all_day"]), lambda: self.show_day_grid(day))
            reply(self._a_done(st, "created"))
        self.save_state(st, written, lambda msg: reply("not created: %s" % msg, True))

    def _a_scope(self, o, args):
        """The scope asked for, checked against what the event is: None for one that does not repeat."""
        ev = o.event
        if not ev.writable:
            raise ToolError("this event cannot be changed: " + ("its calendar is read-only" if is_google(ev) else "it comes from a read-only calendar"))
        scope = args.get("scope")
        if not self._a_repeats(ev):
            return None
        if scope not in ("this", "following", "series"):
            raise ToolError("this event repeats: call again with scope 'this' (this occurrence only), 'following' (this one and the next ones) "
                            "or 'series' (all of them). If the user's words do not say which, ask them.")
        if is_google(ev):
            if scope == "following":
                raise ToolError("in a Google calendar the app changes one occurrence ('this') or the whole series ('series'), not 'following'")
            return scope
        master = series_master(ev)
        if scope == "following" and ev.master is None and o.start == as_datetime(master.start):
            return "series"       # from the first occurrence on: all of them
        return scope

    def _a_update_event(self, args, reply):
        o = self._a_occ(args.get("event")); ev = o.event
        scope = self._a_scope(o, args)
        if not any(k in args for k in ("title", "start", "end", "all_day", "calendar", "location", "description", "reminder_minutes", "repeat")):
            raise ToolError("nothing to change was given")

        def with_source(source):
            try:
                st = self.edit_state(o, source, scope)
                before = self._a_lines(st)
                self._a_fill(st, args, new=False)
            except ToolError as e:
                reply(str(e), True); return
            changes = [(label, old, new) for (label, old), (_l, new) in zip(before, self._a_lines(st)) if old != new]
            if not changes:
                reply("nothing to change: the event is already like that"); return
            heading = _(SCOPE_LABELS["edit"][("this", "following", "series").index(scope)]) if scope else _("edit")
            lines = ["%s : %s → %s" % (label, old or "—", new or "—") for label, old, new in changes]

            def answered(yes):
                if not yes:
                    reply("the user refused this change: nothing was written", True); return
                day = st["start"].date()

                def written(_day):
                    self.sync()
                    self.assistant.did(_("changed"), st["summary"], when_text(st["start"], st["end"], st["all_day"]), lambda: self.show_day_grid(day))
                    reply(self._a_done(st, "changed"))
                self.save_state(st, written, lambda msg: (self.sync(), reply("not changed: %s" % _(msg), True)))
            self.assistant.confirm(heading, [ev.summary + " · " + when_text(o.start, o.end - timedelta(days=1) if ev.all_day else o.end, ev.all_day)] + lines, answered)

        if scope is None:
            with_source(None)
        elif is_google(ev):
            if scope == "this": with_source(ev)
            else:
                google = self.google_client()
                self.run(lambda: google.master(ev), with_source, lambda msg: reply("the series could not be read: %s" % msg, True))
        else:
            with_source(ev if scope == "this" else series_master(ev))

    def _a_delete_event(self, args, reply):
        o = self._a_occ(args.get("event")); ev = o.event
        scope = self._a_scope(o, args)
        heading = _(SCOPE_LABELS["delete"][("this", "following", "series").index(scope)]) if scope else _("delete")
        what = when_text(o.start, o.end - timedelta(days=1) if ev.all_day else o.end, ev.all_day)

        def answered(yes):
            if not yes:
                reply("the user refused this deletion: nothing was deleted", True); return

            def gone(_r=None):
                self.sync()
                self.assistant.did(_("deleted"), ev.summary, what, None)
                reply("deleted: \"%s\"" % ev.summary)
            failed = lambda msg: (self.sync(), reply("not deleted: %s" % _(msg), True))
            if is_google(ev):
                self._do_delete(o, series=scope == "series", done=gone, failed=failed)
            elif scope in ("this", "following"):
                self._series_write(o, scope, delete=True, done=gone, failed=failed)
            else:
                self._do_delete(o, done=gone, failed=failed)
        self.assistant.confirm(heading, [ev.summary + " · " + what, _("calendar") + " : " + o.cal_name], answered)


class Recorder:
    """The microphone, recorded to a WAV file for Whisper: Qt's own audio input where it is
    installed, otherwise the system's recorder (PipeWire's or ALSA's)."""

    def __init__(self):
        self.audio = None; self.buffer = None; self.format = None; self.proc = None; self.path = None

    def start(self):
        """True when it records."""
        self.path = os.path.join(tempfile.gettempdir(), "readers-calendar-%s.wav" % uuid.uuid4().hex)
        try:
            from PyQt5 import QtMultimedia as qm
            device = qm.QAudioDeviceInfo.defaultInputDevice()
            if not device.isNull():
                f = qm.QAudioFormat(); f.setSampleRate(16000); f.setChannelCount(1); f.setSampleSize(16); f.setCodec("audio/pcm")
                f.setByteOrder(qm.QAudioFormat.LittleEndian); f.setSampleType(qm.QAudioFormat.SignedInt)
                if not device.isFormatSupported(f):
                    f = device.nearestFormat(f)
                if f.sampleType() == qm.QAudioFormat.SignedInt and f.sampleSize() in (16, 32) and f.byteOrder() == qm.QAudioFormat.LittleEndian:
                    self.buffer = QtCore.QBuffer(); self.buffer.open(QtCore.QIODevice.ReadWrite)
                    self.audio = qm.QAudioInput(device, f); self.format = f
                    self.audio.start(self.buffer)
                    if self.audio.error() == qm.QAudio.NoError:
                        return True
                    self.audio = None
        except Exception:
            self.audio = None
        for cmd in (["pw-record", "--rate", "16000", "--channels", "1", "--format", "s16", self.path], ["arecord", "-q", "-f", "S16_LE", "-r", "16000", "-c", "1", self.path]):
            if shutil.which(cmd[0]):
                try:
                    self.proc = subprocess.Popen(cmd, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
                    return True
                except OSError:
                    self.proc = None
        return False

    def stop(self):
        """The file recorded, or None when nothing was."""
        if self.audio is not None:
            self.audio.stop()
            data = bytes(self.buffer.data()); f = self.format
            self.audio = None; self.buffer = None
            if len(data) < 2000:
                return None
            import wave
            with wave.open(self.path, "wb") as w:
                w.setnchannels(f.channelCount()); w.setsampwidth(f.sampleSize() // 8); w.setframerate(f.sampleRate()); w.writeframes(data)
            return self.path
        if self.proc is not None:
            p, self.proc = self.proc, None
            try:
                p.send_signal(signal.SIGINT); p.wait(5)
            except Exception:
                p.kill()
            return self.path if os.path.exists(self.path) and os.path.getsize(self.path) > 2000 else None
        return None


WHISPER_MB = {"small": 460, "medium": 1500, "large-v3-turbo": 1600}


class Assistant(QtWidgets.QWidget):
    """The assistant's window, beside the calendar: what was asked and answered above, the
    instruction typed or dictated below. A change or a deletion waits here for a yes."""
    told = QtCore.pyqtSignal(str, object)               # from the thread that talks to Claude
    called = QtCore.pyqtSignal(str, object, object)     # a tool call, from the door's thread
    heard = QtCore.pyqtSignal(object)                   # a dictation written down, or why not

    def __init__(self, main):
        super().__init__(main, QtCore.Qt.Window)
        self.main = main
        self.setWindowTitle(_("assistant") + " · reader's calendar")
        self.resize(520, 700)
        self.thread = None; self.session = None; self.resume = False; self.messages = []
        self.pending = []; self.yes_to_all = False; self.answer = None; self.retried = False; self.last_prompt = ""
        self.recorder = None; self.listening = False
        self.door = ai.ToolDoor(lambda name, args, reply: self.called.emit(name, args, reply))
        self.told.connect(self._event); self.called.connect(self._called); self.heard.connect(self._heard)

        lay = QtWidgets.QVBoxLayout(self); lay.setContentsMargins(24, 16, 24, 16); lay.setSpacing(8)
        self.via = QtWidgets.QLabel(""); self.via.setObjectName("dim"); self.via.setProperty("role", "small")
        lay.addWidget(page_header([QtWidgets.QLabel(_("assistant")), self.via], [link(_("new conversation"), self.new_conversation)]))
        self.scroll = QtWidgets.QScrollArea(); self.scroll.setWidgetResizable(True); self.scroll.setFrameShape(QtWidgets.QFrame.NoFrame)
        host = QtWidgets.QWidget(); self.log = QtWidgets.QVBoxLayout(host); self.log.setContentsMargins(0, 0, 8, 0); self.log.setSpacing(10); self.log.addStretch(1)
        self.scroll.setWidget(host); lay.addWidget(self.scroll, 1)
        self.scroll.verticalScrollBar().rangeChanged.connect(lambda _a, b: self.scroll.verticalScrollBar().setValue(b))
        self.input = QtWidgets.QPlainTextEdit(); self.input.setObjectName("field")
        self.input.setPlaceholderText(_("an instruction: “dentist Thursday at 2 pm”, “what do I have next week?”, “move the dentist to Friday”…"))
        self.input.setFixedHeight(max(84, main.font_size * 7)); self.input.installEventFilter(self); lay.addWidget(self.input)
        bottom = QtWidgets.QHBoxLayout(); bottom.setSpacing(26)
        self.mic = link(_("dictate"), self.dictate); bottom.addWidget(self.mic)
        self.state = QtWidgets.QLabel(""); self.state.setObjectName("dim"); self.state.setProperty("role", "small"); bottom.addWidget(self.state, 1)
        self.go = link(_("send"), self.send_or_stop, "primary", "Enter"); bottom.addWidget(self.go)
        lay.addLayout(bottom)
        self.hello()

    # ---- the transcript

    def _add(self, widget):
        self.log.insertWidget(self.log.count() - 1, widget)
        return widget

    def say(self, text, kind="answer"):
        """kind: "you" (the instruction), "answer", "note" (dim, small: the app speaking)."""
        l = QtWidgets.QLabel(("› " if kind == "you" else "") + text); l.setWordWrap(True)
        l.setTextInteractionFlags(QtCore.Qt.TextSelectableByMouse); l.setTextFormat(QtCore.Qt.PlainText)
        if kind != "answer": l.setObjectName("dim")
        if kind == "note": l.setProperty("role", "small")
        return self._add(l)

    def did(self, verb, title, when, show):
        """A line for what was written to the calendar; a click shows its day."""
        self._add(row("✓ %s : %s" % (verb, title), when, click=show))

    def hello(self):
        self.say(_("Type or dictate what to do with your calendar: find, read, create, move, change, delete. The assistant shows every change or deletion here and waits for your yes. What you ask, and the events read to answer it, go to Claude (Anthropic)."), "note")
        self.show_engine()

    def show_engine(self):
        e = self.engine()
        self.via.setText({"claude": "Claude Code", "api": _("API key")}.get(e, ""))

    def engine(self):
        """"claude" (the claude command, on the user's plan), "api" (a key), or None."""
        want = self.main.cfg.get("assistant_engine", "auto"); key = self.main.cfg.get("anthropic_key")
        if want == "api":
            return "api" if key else None
        if ai.find_claude():
            return "claude"
        return "api" if key and want == "auto" else None

    def new_conversation(self):
        self.stop()
        self.session = None; self.resume = False; self.messages = []
        self.main._a_refs = {}; self.main._a_no = 0
        Main._clear(self.log)
        self.hello(); self.input.setFocus()

    # ---- asking

    def eventFilter(self, obj, e):
        if obj is self.input and e.type() == QtCore.QEvent.KeyPress and e.key() in (QtCore.Qt.Key_Return, QtCore.Qt.Key_Enter) \
                and not e.modifiers() & (QtCore.Qt.ShiftModifier | QtCore.Qt.ControlModifier):
            self.send(); return True
        return super().eventFilter(obj, e)

    def send_or_stop(self):
        self.stop() if self.thread else self.send()

    def send(self):
        text = self.input.toPlainText().strip()
        if not text or self.thread:
            return
        engine = self.engine()
        self.show_engine()
        if engine is None:
            want = self.main.cfg.get("assistant_engine", "auto")
            self.say(_("No Anthropic API key: enter one in the settings (Ctrl+,), under « assistant ».") if want == "api" else
                     _("The assistant is Claude. Either install Claude Code (claude.com/claude-code) and sign in with your Claude plan — open a terminal, type claude, follow what it says — or enter an Anthropic API key in the settings (Ctrl+,), under « assistant »."), "note")
            return
        self.input.clear()
        self.say(text, "you")
        self.retried = False
        self._ask(self.main.assistant_context() + "\n" + text, engine)

    def _ask(self, prompt, engine):
        self.last_prompt = prompt; self.yes_to_all = False; self.answer = None
        on = lambda kind, value: self.told.emit(kind, value)
        model = self.main.cfg.get("assistant_model", "opus")
        if engine == "claude":
            self.session = self.session or str(uuid.uuid4())
            self.thread = ai.ClaudeCode(prompt, self.door, on, model, self.session, self.resume, os.path.join(CONFIG_DIR, "assistant"))
        else:
            self.thread = ai.ClaudeApi(prompt, self.door, on, self.main.cfg.get("anthropic_key", ""), model, self.messages)
        self.go.setText(_("stop")); self.state.setText(_("thinking…"))
        self.thread.start()

    def stop(self):
        if self.thread:
            self.thread.cancel()
        self.refuse_pending()

    def _called(self, name, args, reply):
        self.state.setText({"find_events": _("reading the calendar…"), "list_calendars": _("reading the calendar…"), "get_event": _("reading the calendar…"),
                            "create_event": _("saving…"), "update_event": _("waiting for your answer…"), "delete_event": _("waiting for your answer…")}.get(name, ""))
        def answered(text, is_error=False):
            if self.thread: self.state.setText(_("thinking…"))
            reply(text, is_error)
        self.main.assistant_tool(name, args, answered)

    def _event(self, kind, value):
        if kind == "text":
            if self.answer is None:
                self.answer = self.say("")
            self.answer.setText(self.answer.text() + value)
            return
        engine = "claude" if isinstance(self.thread, ai.ClaudeCode) else "api"
        self.thread = None; self.go.setText(_("send")); self.state.setText("")
        self.refuse_pending()
        if kind == "done":
            if self.answer is None and value: self.say(value)
            elif self.answer is not None: self.answer.setText(self.answer.text().strip())
            self.resume = True
            return
        message, why = value
        if engine == "claude" and why == "lost" and not self.retried:
            # the conversation's session is gone (another computer, a cleaned folder): asked again, as a new one
            self.retried = True; self.session = None; self.resume = False
            self._ask(self.last_prompt, engine); return
        if engine == "claude" and not self.resume:
            self.session = None           # a first request that failed may have left its session behind
        self.say({"stopped": _("stopped"),
                  "no-claude": _("The claude command was not found."),
                  "no-key": _("No Anthropic API key: enter one in the settings (Ctrl+,), under « assistant »."),
                  "refusal": _("Claude declined this request.")}.get(message) or (
                 _("Claude Code's sign-in has expired: open a terminal, type claude, sign in again (/login), then ask again.") if why == "login" and engine == "claude" else
                 _("The API key was refused: check it in the settings (Ctrl+,).") + " " + message if why == "login" else
                 _("The assistant is not available: %1", message)), "note")

    # ---- a change waits for a yes

    def confirm(self, heading, lines, answered):
        """Shows what is about to be written and calls answered(True or False)."""
        if self.yes_to_all:
            self.say("%s — %s" % (heading, lines[0]), "note"); answered(True); return
        box = card(QtWidgets.QWidget()); v = QtWidgets.QVBoxLayout(box); v.setContentsMargins(*row_margins()); v.setSpacing(4); box.setProperty("row", "pad")
        h = QtWidgets.QLabel(heading + " ?"); h.setWordWrap(True); v.addWidget(h)
        for text in lines:
            l = QtWidgets.QLabel(text); l.setWordWrap(True); l.setObjectName("dim"); l.setTextFormat(QtCore.Qt.PlainText); v.addWidget(l)
        buttons = QtWidgets.QWidget(); b = QtWidgets.QHBoxLayout(buttons); b.setContentsMargins(0, 8, 0, 0); b.setSpacing(10)
        entry = {"box": box, "buttons": buttons, "answered": answered, "v": v}

        def choose(yes, all_of_them=False):
            if entry not in self.pending:
                return
            self.pending.remove(entry)
            if all_of_them: self.yes_to_all = True
            buttons.hide()
            said = QtWidgets.QLabel(_("confirmed") if yes else _("refused")); said.setObjectName("dim"); said.setProperty("role", "small"); v.addWidget(said)
            answered(yes)
        entry["choose"] = choose
        yes = QtWidgets.QPushButton(_("yes")); yes.clicked.connect(lambda: choose(True)); b.addWidget(yes)
        every = QtWidgets.QPushButton(_("yes to all of it")); every.setObjectName("quiet"); every.clicked.connect(lambda: choose(True, True)); b.addWidget(every)
        b.addStretch(1)
        no = QtWidgets.QPushButton(_("no")); no.clicked.connect(lambda: choose(False)); b.addWidget(no)
        v.addWidget(buttons)
        self.pending.append(entry); self._add(box)
        self.show(); self.raise_(); yes.setFocus()

    def refuse_pending(self):
        for entry in list(self.pending):
            entry["choose"](False)

    # ---- dictation

    def dictate(self):
        if self.listening:
            self.listening = False; self.mic.setText(_("dictate"))
            path = self.recorder.stop() if self.recorder else None
            if not path:
                self.state.setText(_("nothing was heard")); return
            self._write_down(path); return
        whisper = ai.find_whisper()
        if not whisper:
            self.say(_("Dictation writes your voice down on this computer with Whisper, and none was found. It needs the Python module faster-whisper (pip install faster-whisper, or the one Reader's Writer installs)."), "note"); return
        size = self.main.cfg.get("whisper_model", "small")
        if not ai.whisper_model_dir(size) and not self.main.cfg.get("whisper_fetch_" + size):
            def answered(yes):
                if yes:
                    self.main.cfg["whisper_fetch_" + size] = True; save_config(self.main.cfg); self.dictate()
            self.confirm(_("download the Whisper model « %1 » (about %2 MB)", size, WHISPER_MB.get(size, 500)),
                         [_("It is fetched once, at the first dictation, and kept on this computer.")], answered)
            return
        self.recorder = Recorder()
        if not self.recorder.start():
            self.say(_("No microphone could be opened."), "note"); return
        self.listening = True; self.mic.setText("■ " + _("stop")); self.state.setText(_("listening…"))

    def _write_down(self, path):
        self.state.setText(_("writing down…"))
        size = self.main.cfg.get("whisper_model", "small")
        def work():
            try:
                self.heard.emit(ai.transcribe(path, size))
            except Exception as e:
                self.heard.emit(e)
            finally:
                try: os.unlink(path)
                except OSError: pass
        threading.Thread(target=work, daemon=True).start()

    def _heard(self, result):
        if isinstance(result, Exception):
            self.state.setText(""); self.say(_("The dictation could not be written down: %1", str(result)[-300:]), "note"); return
        text, lang = result
        if not text:
            self.state.setText(_("nothing was heard")); return
        self.state.setText(_("language heard: %1", QtCore.QLocale(lang).nativeLanguageName() or lang) if lang else "")
        self.input.setPlainText((self.input.toPlainText().rstrip() + " " + text).strip())
        self.input.moveCursor(QtGui.QTextCursor.End); self.input.setFocus()

    def closeEvent(self, e):
        self.stop()
        if self.listening:
            self.listening = False; self.mic.setText(_("dictate")); self.recorder.stop()
        super().closeEvent(e)

    def shut(self):
        self.stop(); self.door.close()


class Main(QtWidgets.QMainWindow, AssistantTools):
    def __init__(self, open_file=None):
        """open_file: a calendar file (.ics) the app was started with — its events show at once."""
        super().__init__()
        self._file = None; self._listing = False
        self.setAcceptDrops(True)
        self.cfg = load_config()
        self.client = None
        self.calendars = []          # [(name, url, writable)]
        self.events = []             # masters of the loaded window
        self.occs = []               # expanded occurrences of the loaded window
        self.threads = []
        self.font_size = int(self.cfg.get("font_size", 13))
        self.theme = theme_of(self.cfg)
        self.window_days = 60; self.back_days = 45   # the range read from the servers, around today
        self._sync_no = 0; self._sync_shown = 0       # a late answer never replaces a newer one
        self.setWindowTitle("reader's calendar")
        self.resize(1180, 760)

        central = QtWidgets.QWidget(); self.setCentralWidget(central)
        outer = QtWidgets.QHBoxLayout(central); outer.setContentsMargins(0, 0, 0, 0); outer.setSpacing(0)

        # ---- left column: month grid + navigation
        left = QtWidgets.QWidget(); left.setObjectName("left"); left.setFixedWidth(330)
        ll = QtWidgets.QVBoxLayout(left); ll.setContentsMargins(20, 18, 20, 12); ll.setSpacing(6)
        mnav = QtWidgets.QHBoxLayout()
        self.m_prev = QtWidgets.QLabel("‹"); self.m_next = QtWidgets.QLabel("›"); self.m_title = QtWidgets.QLabel(); self.m_title.setObjectName("dim")
        self.m_prev.setObjectName("arrow"); self.m_next.setObjectName("arrow")
        for l in (self.m_prev, self.m_next, self.m_title): l.setCursor(QtCore.Qt.PointingHandCursor)
        mnav.addWidget(self.m_prev); mnav.addWidget(self.m_title, 1, QtCore.Qt.AlignCenter); mnav.addWidget(self.m_next)
        ll.addLayout(mnav)
        self.grid = MonthGrid(); ll.addWidget(self.grid)   # its height follows the font (sizeHint)
        ll.addSpacing(10)
        self.nav_agenda = row(_("agenda"), click=lambda: self.show_agenda()); ll.addWidget(self.nav_agenda)
        self.nav_day = row(_("day"), click=lambda: self.show_day_grid(date.today())); ll.addWidget(self.nav_day)
        self.nav_week = row(_("week"), click=lambda: self.show_week(date.today())); ll.addWidget(self.nav_week)
        self.nav_workdays = row(_("workdays"), click=lambda: self.show_week(date.today(), workdays=True)); ll.addWidget(self.nav_workdays)
        self.nav_month = row(_("month"), click=lambda: self.show_month(date.today())); ll.addWidget(self.nav_month)
        self.nav_search = led_row(Magnifier(16), row(_("search"), click=self.show_search)); ll.addWidget(self.nav_search)
        self.nav_new = row(_("+ new event"), click=lambda: self.edit_event(None)); ll.addWidget(self.nav_new)
        self.nav_assistant = row(_("assistant"), click=self.show_assistant); self.nav_assistant.setToolTip("Ctrl+I"); ll.addWidget(self.nav_assistant)
        self.nav_assistant.setVisible(bool(self.cfg.get("assistant")))      # an option: off until the settings turn it on
        self._assistant = None
        ll.addSpacing(8)
        # the calendars: as many as the account has, scrolling when the column is full
        cal_host = QtWidgets.QWidget(); self.cal_box = QtWidgets.QVBoxLayout(cal_host); self.cal_box.setContentsMargins(0, 0, 0, 0); self.cal_box.setSpacing(2)
        self.cal_box.addStretch(1)
        self.cal_scroll = QtWidgets.QScrollArea(); self.cal_scroll.setWidgetResizable(True); self.cal_scroll.setFrameShape(QtWidgets.QFrame.NoFrame)
        self.cal_scroll.setHorizontalScrollBarPolicy(QtCore.Qt.ScrollBarAlwaysOff); self.cal_scroll.setWidget(cal_host)
        ll.addWidget(self.cal_scroll, 1)
        self.status = QtWidgets.QLabel(""); self.status.setObjectName("dim"); self.status.setProperty("role", "small"); self.status.setWordWrap(True)
        bottom = QtWidgets.QHBoxLayout(); bottom.addWidget(self.status, 1)
        gear = QtWidgets.QLabel("⚙"); gear.setObjectName("dim"); gear.setCursor(QtCore.Qt.PointingHandCursor); gear.setToolTip(_("settings")); gear.mousePressEvent = lambda e: self.show_settings(); bottom.addWidget(gear, 0)
        ll.addLayout(bottom)
        outer.addWidget(left)
        sep = QtWidgets.QFrame(); sep.setObjectName("sep"); sep.setFixedWidth(1); outer.addWidget(sep)

        # ---- right: stacked pages
        self.pages = QtWidgets.QStackedWidget(); outer.addWidget(self.pages, 1)
        self.page_agenda = self._page_scroll(); self.pages.addWidget(self.page_agenda[0])
        self.page_week = QtWidgets.QWidget(); wl = QtWidgets.QVBoxLayout(self.page_week); wl.setContentsMargins(24, 18, 24, 12)
        wnav = QtWidgets.QHBoxLayout()
        self.w_prev = QtWidgets.QLabel("‹"); self.w_next = QtWidgets.QLabel("›"); self.w_title = QtWidgets.QLabel(); self.w_title.setObjectName("dim"); self.w_today = QtWidgets.QLabel(_("today"))
        self.w_prev.setObjectName("arrow"); self.w_next.setObjectName("arrow"); self.w_prev.setToolTip("←"); self.w_next.setToolTip("→")
        for l in (self.w_prev, self.w_next, self.w_today): l.setCursor(QtCore.Qt.PointingHandCursor)
        wnav.setSpacing(18)
        wnav.addWidget(self.w_prev); wnav.addWidget(self.w_title, 1, QtCore.Qt.AlignLeft); wnav.addWidget(self.w_today); wnav.addWidget(self.w_next)
        wl.addLayout(wnav)
        self.week_head = WeekHead(); self.week_head.event_clicked.connect(self.show_event); self.week_head.day_clicked.connect(self.show_day_grid); wl.addWidget(self.week_head)
        self.week = WeekGrid(); self.week.event_clicked.connect(self.show_event); self.week.slot_clicked.connect(self.new_at); self.week.event_moved.connect(self.move_event); self.week.event_resized.connect(self.resize_event)
        self.week.weekend_clicked.connect(lambda: self.show_week(self.week.start)); self.week_head.weekend_clicked.connect(lambda: self.show_week(self.week.start))
        wscroll = QtWidgets.QScrollArea(); wscroll.setWidgetResizable(True); wscroll.setFrameShape(QtWidgets.QFrame.NoFrame); wscroll.setWidget(self.week)
        self.week_scroll = wscroll; wl.addWidget(wscroll, 1)
        self.pages.addWidget(self.page_week)
        self.page_event = self._page_scroll(); self.pages.addWidget(self.page_event[0])
        self.page_edit = self._page_scroll(); self.pages.addWidget(self.page_edit[0])
        self.page_settings = self._page_scroll(); self.pages.addWidget(self.page_settings[0])      # 4
        # 5: search — the field stays, the results below it are redrawn
        self.page_search = QtWidgets.QWidget(); sl = QtWidgets.QVBoxLayout(self.page_search); sl.setContentsMargins(28, 18, 28, 0); sl.setSpacing(4)
        self.search_edit = QtWidgets.QLineEdit(); self.search_edit.setObjectName("search"); self.search_edit.setPlaceholderText(_("search events: title, place, notes"))
        self.search_edit.textChanged.connect(lambda _t: self.search_timer.start())
        sline = QtWidgets.QHBoxLayout(); sline.setSpacing(14); sline.addWidget(Magnifier(22), 0, QtCore.Qt.AlignVCenter); sline.addWidget(self.search_edit, 1); sl.addLayout(sline)
        self.search_results = self._page_scroll(); self.search_results[1].setContentsMargins(0, 6, 0, 18); sl.addWidget(self.search_results[0], 1)
        self.pages.addWidget(self.page_search)
        self.search_timer = QtCore.QTimer(self, singleShot=True, interval=200, timeout=self.render_search)
        self._wide = None; self._wide_loading = False; self._back = None; self._view = None
        # 6: month board
        self.page_month = QtWidgets.QWidget(); ml = QtWidgets.QVBoxLayout(self.page_month); ml.setContentsMargins(24, 18, 24, 16); ml.setSpacing(8)
        mh = QtWidgets.QHBoxLayout(); mh.setSpacing(18)
        self.mo_title = QtWidgets.QLabel(); self.mo_title.setObjectName("dim")
        mh.addWidget(link("‹", lambda: self.step(-1), "arrow", "←")); mh.addWidget(self.mo_title, 1)
        mh.addWidget(link(_("today"), lambda: self.show_month(date.today()))); mh.addWidget(link("›", lambda: self.step(1), "arrow", "→"))
        ml.addLayout(mh)
        self.board = MonthBoard(); ml.addWidget(self.board, 1)
        self.board.event_clicked.connect(self.show_event); self.board.day_clicked.connect(self.show_day_grid)
        self.board.new_on_day.connect(lambda d: self.new_at(d, 9)); self.board.event_moved.connect(self.move_event)
        self.pages.addWidget(self.page_month)

        self.m_prev.mousePressEvent = lambda e: self.move_month(-1)
        self.m_next.mousePressEvent = lambda e: self.move_month(1)
        self.m_title.mousePressEvent = lambda e: self.go_today()
        self.grid.day_clicked.connect(self.show_day)
        self.w_prev.mousePressEvent = lambda e: self.step_grid(-1)
        self.w_next.mousePressEvent = lambda e: self.step_grid(1)
        self.w_today.mousePressEvent = lambda e: (self.show_week(date.today(), workdays=self.week.workdays) if self.week.ndays > 1 else self.show_day_grid(date.today()))

        for seq, fn in (("Ctrl+T", self.next_theme), ("F5", self.sync), ("Ctrl+R", self.sync), ("Ctrl+N", lambda: self.edit_event(None)),
                        ("Ctrl+=", lambda: self.zoom(1)), ("Ctrl++", lambda: self.zoom(1)), ("Ctrl+-", lambda: self.zoom(-1)),
                        ("Ctrl+,", self.show_settings), ("Ctrl+F", self.show_search), ("Ctrl+I", self.show_assistant), ("Ctrl+M", lambda: self.show_month(date.today())), ("Ctrl+S", lambda: self.pages.currentIndex() == 3 and self.save_event()), ("Ctrl+Return", lambda: self.pages.currentIndex() == 3 and self.save_event()), ("Ctrl+Q", self.close), ("Escape", self.escape), ("Ctrl+W", lambda: self.show_week(date.today())), ("Ctrl+Shift+W", lambda: self.show_week(date.today(), workdays=True)), ("Ctrl+D", self.go_today), ("Ctrl+J", lambda: self.show_day_grid(date.today())),
                        ("Left", lambda: self.step(-1)), ("Right", lambda: self.step(1))):
            QtWidgets.QShortcut(QtGui.QKeySequence(seq), self, fn)
        self.timer = QtCore.QTimer(self); self.timer.timeout.connect(self.sync); self.timer.start(SYNC_MINUTES * 60 * 1000)
        self.apply_style()
        self.refresh_month_title()
        self.show_default()
        if self.cfg.get("url") or self.cfg.get("subscriptions") or self.google_ready():
            self.connect_client()
        else:
            QtCore.QTimer.singleShot(0, self.setup)
        if open_file:
            QtCore.QTimer.singleShot(0, lambda: self.open_file(open_file))

    # ---- the assistant's window ------------------------------------------------------------

    @property
    def assistant(self):
        if self._assistant is None:
            self._assistant = Assistant(self)
        return self._assistant

    def show_assistant(self):
        if not self.cfg.get("assistant"):
            return
        a = self.assistant
        if not a.isVisible():
            # beside the calendar when the screen has the room, so that the views stay in sight
            screen = (QtWidgets.QApplication.screenAt(self.geometry().center()) or QtWidgets.QApplication.primaryScreen()).availableGeometry()
            x = self.geometry().right() + 12
            if x + a.width() <= screen.right():
                a.move(x, self.geometry().top())
        a.show_engine(); a.show(); a.raise_(); a.activateWindow(); a.input.setFocus()

    def closeEvent(self, e):
        if self._assistant is not None:
            self._assistant.shut()
        super().closeEvent(e)

    # ---- a calendar file (.ics) opened from the files, a mail or the command line ------------

    def dragEnterEvent(self, e):
        if any(u.isLocalFile() and u.toLocalFile().lower().endswith(ICS_NAMES) for u in e.mimeData().urls()):
            e.acceptProposedAction()

    def dropEvent(self, e):
        for u in e.mimeData().urls():
            if u.isLocalFile() and u.toLocalFile().lower().endswith(ICS_NAMES):
                e.acceptProposedAction(); self.open_file(u.toLocalFile()); return

    def open_file(self, path):
        """The events of a calendar file: one shows as an event's page, several as a list; from
        there each is added to a calendar through the usual form, or all of them at once."""
        try:
            events = ce.file_events(ce.read_file(path), os.path.basename(path))
        except Exception:
            events = []
        self._file = {"name": os.path.basename(path), "events": events}
        if self.isMinimized(): self.showNormal()
        self.raise_(); self.activateWindow()
        if events:
            # their days are read from the calendars, to say which events are already there —
            # a year of them at most: a file can hold a whole calendar
            first = as_datetime(events[0].start).date()
            self.ensure_window(first, min(as_datetime(events[-1].start).date(), first + timedelta(days=366)))
        self.show_file()

    def file_occ(self, ev):
        """An event of the file as the pages show one: its first occurrence."""
        s, e = as_datetime(ev.start), as_datetime(ev.end)
        return Occ(ev, ev.from_file, s, e)

    def held_in(self, ev, held=None):
        """The calendar that already holds an event of the file — same title, same start —, if
        any: an invitation is often an event a sync has brought already. held: held_by(), when
        many events are asked about at once."""
        return (self.held_by() if held is None else held).get((as_datetime(ev.start), ev.all_day, ev.summary.strip()))

    def held_by(self):
        """(start, all day, title) → calendar name, for every event the calendars show."""
        out = {}
        for o in self.occs:
            out.setdefault((o.start, o.event.all_day, o.event.summary.strip()), o.cal_name)
        return out

    def show_file(self):
        events = self._file["events"] if self._file else []
        self._back = None
        if len(events) == 1:
            self.show_event(self.file_occ(events[0]))
            return
        self._event = None; self._listing = True
        scroll, lay = self.page_event
        self._clear(lay)
        host, col = column(720)
        held = self.held_by()
        left = [e for e in events if self.held_in(e, held) is None]
        right = [link(_("add them all to a calendar"), self.add_all_from_file, "primary")] if left and self.writable_calendars() else []
        col.addWidget(page_header([link(_("← back"), self.return_to_view)], right))
        title = QtWidgets.QLabel(self._file["name"] if self._file else ""); title.setObjectName("big"); title.setWordWrap(True); title.setContentsMargins(0, 10, 0, 6); col.addWidget(title)
        if not events:
            col.addWidget(row(_("no event could be read in this file"), obj="dim"))
        today = date.today()
        for ev in events[:FILE_ROWS]:
            o = self.file_occ(ev)
            there = self.held_in(ev, held)
            sec = " · ".join(x for x in (_("already in %1", there) if there else "", day_label(o.date, today), o.when(), _("repeats") if ev.rrule else "", ev.location) if x)
            col.addWidget(row(ev.summary, sec, role="tile", click=lambda oo=o: self._open_from_file(oo)))
        if len(events) > FILE_ROWS:     # a whole calendar in one file: the first ones are listed, all of them are added
            col.addWidget(row("… + %d" % (len(events) - FILE_ROWS), obj="dim"))
        lay.insertWidget(0, host)
        self.pages.setCurrentIndex(2)

    def _open_from_file(self, o):
        self._back = self.show_file; self.show_event(o)

    def add_from_file(self, ev):
        """The usual form, filled with an event of the file: it is saved to the calendar chosen there."""
        self.edit_event(None, draft=ev)

    def _file_kw(self, ev):
        """An event of the file as the form would write it unchanged: the usual reminder when the file names none."""
        last = ev.end - timedelta(days=1) if ev.all_day else ev.end
        return dict(summary=ev.summary, start=ev.start, end=last, all_day=ev.all_day, location=ev.location, description=ev.description, rrule=ev.rrule,
                    reminder=ev.reminder if ev.reminder is not None else self.cfg.get("default_reminder", 10), keep_lines=ce.exdate_lines(ev))

    def add_all_from_file(self):
        """Every event of the file that no calendar holds yet, written to one calendar."""
        writable = self.writable_calendars()
        if not writable:
            self.status.setText(_("no writable calendar")); return
        default = self.cfg.get("default_calendar")
        cal = self.pick_calendar(default if default in [u for _n, u in writable] else writable[0][1])
        if cal is None:
            return
        held = self.held_by()
        todo = [self._file_kw(e) for e in self._file["events"] if self.held_in(e, held) is None]
        if not todo:
            return
        day = as_datetime(todo[0]["start"]).date()
        target = self.google_client() if cal.startswith(gc.PREFIX) else self.client
        def write():
            for kw in todo: target.create(cal, **kw)
        self.status.setText(_("saving…"))
        self.run(write, lambda _r: (self.return_to_view(day), self.sync()), self.write_failed)

    def _page_scroll(self):
        scroll = QtWidgets.QScrollArea(); scroll.setWidgetResizable(True); scroll.setFrameShape(QtWidgets.QFrame.NoFrame)
        host = QtWidgets.QWidget(); lay = QtWidgets.QVBoxLayout(host); lay.setContentsMargins(28, 18, 28, 18); lay.setSpacing(2); lay.addStretch(1)
        scroll.setWidget(host)
        return scroll, lay

    @staticmethod
    def _clear(lay):
        while lay.count() > 1:
            item = lay.takeAt(0)
            if item.widget(): item.widget().hide(); item.widget().deleteLater()
            elif item.layout():
                sub = item.layout()
                while sub.count():
                    x = sub.takeAt(0)
                    if x.widget(): x.widget().hide(); x.widget().deleteLater()

    # ---- look ------------------------------------------------------------------------

    @property
    def dark(self):
        return is_dark(palette(self.theme).bg)

    def apply_style(self):
        # the accent fills what is painted "text colour as background": in the two inks it is the text colour itself
        th = palette(self.theme); bg, fg, accent, on_accent = th.bg, th.fg, th.accent, th.on_accent
        dim = rgba(fg, 0.55); rule = rgba(fg, 0.25)
        LOOK["tiles"] = th.tiles
        s = self.font_size
        # the Android scale: a row (tile), menus and titles at 0.8, secondary lines at 0.62
        tile = s + 5; title = round(tile * 0.8); small = max(9, round(tile * 0.62)); big = round(tile * 1.45)
        choice = self.cfg.get("font", "sans"); fam = pick_family(choice); weight = 300 if choice == "sans" else 400
        self.family, self.weight = fam, weight
        self.setStyleSheet(f"""
            QMainWindow, QWidget {{ background: {bg}; color: {fg}; font-family: "{fam}"; font-size: {title}pt; font-weight: {weight}; }}
            QLabel#dim {{ color: {dim}; }}
            QLabel[role="tile"] {{ font-size: {tile}pt; }}
            QLabel[role="small"] {{ font-size: {small}pt; }}
            QLabel#big, QLabel[role="big"] {{ font-size: {big}pt; }}
            QLabel#arrow {{ font-size: {tile + 10}pt; padding: 0 12px 4px 12px; }}
            QLabel#heading {{ color: {dim}; font-size: {small}pt; letter-spacing: 1px; padding-top: 16px; }}
            QLineEdit#search {{ border: none; border-bottom: 1px solid {rule}; font-size: {tile}pt; padding: 8px 0; }}
            QLineEdit#titleedit {{ border: none; border-bottom: 1px solid {rule}; font-size: {big}pt; padding: 6px 0 10px 0; }}
            QLineEdit#field, QPlainTextEdit#field {{ border: none; border-bottom: 1px solid {rule}; padding: 6px 0; font-size: {title}pt; }}
            QLabel#primary {{ background: {accent}; color: {on_accent}; padding: 6px 18px; }}
            QLabel[role="body"] {{ font-size: {title}pt; }}
            QFrame#sep {{ background: {rule}; }}
            QScrollArea, QScrollArea > QWidget > QWidget {{ background: {bg}; }}
            QScrollBar:vertical {{ background: {bg}; width: 6px; }} QScrollBar::handle:vertical {{ background: {rule}; min-height: 24px; }} QScrollBar::add-line, QScrollBar::sub-line {{ height: 0; }}
            QMenu {{ background: {bg}; color: {fg}; border: 1px solid {rule}; }} QMenu::item:selected {{ background: {accent}; color: {on_accent}; }}
            QLineEdit, QPlainTextEdit, QComboBox {{ background: {bg}; color: {fg}; border: 1px solid {rule}; padding: 6px; }} QComboBox QAbstractItemView {{ background: {bg}; color: {fg}; selection-background-color: {accent}; selection-color: {on_accent}; }}
            QPushButton {{ background: {bg}; color: {fg}; border: 1px solid {fg}; padding: 6px 18px; }} QPushButton:default {{ background: {accent}; color: {on_accent}; }}
            QPushButton#quiet {{ border: none; color: {dim}; padding: 6px 4px; }}
            QDialog {{ background: {bg}; }} QToolTip {{ background: {bg}; color: {fg}; border: 1px solid {rule}; }}
        """ + (f"""
            QWidget#card {{ background: {th.tile}; border-radius: 12px; margin: 3px 0; }} QWidget#card:hover {{ background: {th.press}; }}
            QWidget#card QWidget {{ background: transparent; }}
            QFrame#sep {{ background: transparent; }}
            QLabel#heading {{ padding-left: {CARD_PAD[0]}px; }}
            QLabel#primary {{ border-radius: 10px; }}
            QLineEdit, QPlainTextEdit, QComboBox, QLineEdit#search, QLineEdit#titleedit, QLineEdit#field, QPlainTextEdit#field {{ background: {th.tile}; border: none; border-radius: 10px; padding: 8px 12px; }}
            QComboBox QAbstractItemView {{ background: {th.tile}; }}
            QPushButton {{ background: {th.tile}; border: none; border-radius: 10px; padding: 8px 18px; }} QPushButton:hover {{ background: {th.press}; }}
            QPushButton:default, QPushButton:default:hover {{ background: {accent}; color: {on_accent}; }}
            QPushButton#quiet, QPushButton#quiet:hover {{ background: transparent; }}
            QMenu {{ background: {th.tile}; border: 1px solid {th.press}; }} QToolTip {{ background: {th.tile}; border: 1px solid {th.press}; }}
            QScrollBar::handle:vertical {{ background: {th.press}; }}
        """ if th.tiles else ""))
        remargin(self)
        for w in (self.grid, self.week, self.week_head, self.board):
            w.set_colors(fg, bg, accent, on_accent)
        for w in (self.week, self.week_head, self.board):
            w.coloured = bool(self.cfg.get("coloured_events", False))
        f = QtGui.QFont(fam); f.setPointSize(s); f.setWeight(QtGui.QFont.Light if weight == 300 else QtGui.QFont.Normal); self.grid.setFont(f); self.week.setFont(f); self.week_head.setFont(f); self.board.setFont(f)
        self.grid.updateGeometry()   # its height follows the font (MonthGrid.sizeHint)
        QtWidgets.QApplication.instance().setFont(f)
        self.render_current()

    def next_theme(self):
        """Ctrl+T and the colours row: the next theme of the cycle. "dark" is still written, for
        an older version of the app reading the same settings."""
        self.theme = next_theme(self.theme); self.cfg["theme"] = self.theme; self.cfg["dark"] = self.dark; save_config(self.cfg); self.apply_style()

    def zoom(self, delta):
        self.font_size = max(9, min(24, self.font_size + delta)); self.cfg["font_size"] = self.font_size; save_config(self.cfg); self.apply_style()

    # ---- network -----------------------------------------------------------------------

    def run(self, fn, on_done, on_failed=None):
        thread = QtCore.QThread(self); worker = Worker(fn); worker.moveToThread(thread)
        thread.started.connect(worker.run); worker.done.connect(on_done); worker.failed.connect(on_failed or self.show_error)
        worker.done.connect(thread.quit); worker.failed.connect(thread.quit)
        pair = (thread, worker); thread.finished.connect(lambda: self.threads.remove(pair) if pair in self.threads else None)
        self.threads.append(pair); thread.start()

    def show_error(self, text):
        self.status.setText(text)

    def setup(self):
        dlg = QtWidgets.QDialog(self); dlg.setWindowTitle("reader's calendar")
        page = scrolling_page(dlg)
        form = QtWidgets.QFormLayout(page); form.setSpacing(12)
        intro = QtWidgets.QLabel(_("CalDAV calendars. Infomaniak: https://sync.infomaniak.com, username like AB12345,\nan application password if two-factor authentication is on. Nextcloud, Radicale… work too.").replace("\n", " "))
        intro.setObjectName("dim"); intro.setWordWrap(True); form.addRow(intro)
        url = QtWidgets.QLineEdit(self.cfg.get("url", "")); user = QtWidgets.QLineEdit(self.cfg.get("username", "")); pw = QtWidgets.QLineEdit(self.cfg.get("password", "")); pw.setEchoMode(QtWidgets.QLineEdit.Password)
        form.addRow(_("server"), url); form.addRow(_("username"), user); form.addRow(_("app password"), pw)
        sub_hint = QtWidgets.QLabel(_("Read-only feeds, one per line as  name | address  (.ics or webcal). Google Calendar: the calendar's\nsettings › Integrate calendar › Secret address in iCal format. They show alongside the CalDAV calendars.").replace("\n", " "))
        sub_hint.setObjectName("dim"); sub_hint.setWordWrap(True); form.addRow(sub_hint)
        subs = QtWidgets.QPlainTextEdit("\n".join(f"{x.get('name', '')} | {x.get('url', '')}" for x in self.cfg.get("subscriptions", [])))
        subs.setPlaceholderText("Google | https://calendar.google.com/calendar/ical/…/private-…/basic.ics"); subs.setFixedHeight(max(90, self.font_size * 7))
        form.addRow(_("feeds"), subs)
        g_hint = QtWidgets.QLabel(_("Google Calendar, read and write, with your own OAuth client: console.cloud.google.com › new project › APIs & Services › enable the\nGoogle Calendar API › OAuth consent screen (external, yourself as test user, then Publish app: in Testing, Google asks you to connect\nagain every 7 days) › Credentials › OAuth client ID, type Desktop app. Copy the ID and the secret here, then connect: the browser\nopens on Google (\"Google hasn't verified this app\": Advanced › continue — it is your own client) and comes back by itself.").replace("\n", " "))
        g_hint.setObjectName("dim"); g_hint.setWordWrap(True); form.addRow(g_hint)
        g = self.cfg.get("google", {})
        g_id = QtWidgets.QLineEdit(g.get("client_id", "")); g_secret = QtWidgets.QLineEdit(g.get("client_secret", "")); g_secret.setEchoMode(QtWidgets.QLineEdit.Password)
        form.addRow(_("client ID"), g_id); form.addRow(_("client secret"), g_secret)
        g_row = QtWidgets.QHBoxLayout(); g_state = QtWidgets.QLabel((_("Google account connected") if gc.can_write(g["tokens"]) else _("connected read-only — forget, then connect again to edit")) if g.get("tokens") else ""); g_state.setObjectName("dim")
        g_connect = QtWidgets.QPushButton(_("forget the Google account") if g.get("tokens") else _("connect the Google account")); g_connect.setAutoDefault(False)
        def google_click():
            cur = self.cfg.get("google", {})
            if cur.get("tokens"):
                cur.pop("tokens", None); self.cfg["google"] = cur; save_config(self.cfg)
                g_state.setText(""); g_connect.setText(_("connect the Google account")); return
            cid, sec = g_id.text().strip(), g_secret.text().strip()
            if not cid: return
            self.cfg["google"] = {"client_id": cid, "client_secret": sec}; save_config(self.cfg)
            g_state.setText(_("waiting for the browser…")); g_connect.setEnabled(False)
            def done(tokens):
                self.cfg["google"]["tokens"] = tokens; save_config(self.cfg)
                g_state.setText(_("Google account connected")); g_connect.setText(_("forget the Google account")); g_connect.setEnabled(True)
            def failed(msg):
                g_state.setText(_("Google: %1", msg)); g_connect.setEnabled(True)
            self.run(lambda: gc.connect(cid, sec), done, failed)
        g_connect.clicked.connect(google_click); g_row.addWidget(g_connect); g_row.addWidget(g_state); g_row.addStretch(1)
        form.addRow(_("Google account"), g_row)
        btns = QtWidgets.QHBoxLayout()
        cred_msg = QtWidgets.QLabel(""); cred_msg.setObjectName("dim"); cred_msg.setWordWrap(True)
        def credentials(export):
            ok, message = credentials_dialog(dlg, export, self.cfg)
            cred_msg.setText(message)
            if ok and not export:
                save_config(self.cfg); dlg.done(2)
        for text, export in ((_("import credentials…"), False), (_("export credentials…"), True)):
            b = QtWidgets.QPushButton(text); b.setObjectName("quiet"); b.setAutoDefault(False)
            b.clicked.connect(lambda _c=False, x=export: credentials(x)); btns.addWidget(b)
        btns.addStretch(1)
        c = QtWidgets.QPushButton(_("cancel")); c.setAutoDefault(False); c.clicked.connect(dlg.reject); btns.addWidget(c)
        ok = QtWidgets.QPushButton(_("connect")); ok.setDefault(True); ok.clicked.connect(dlg.accept); btns.addWidget(ok)
        form.addRow(btns); form.addRow(cred_msg)
        credits = QtWidgets.QLabel(f"reader's calendar {VERSION} · " + _("Pierre Gallaz · developed with Claude Code")); credits.setObjectName("dim"); form.addRow(credits)
        Fit(dlg, 88, page)
        result = dlg.exec_()
        if result == 2:     # credentials imported: the accounts are in cfg already
            self.status.setText(_("credentials imported")); self.connect_client(); return
        if result != QtWidgets.QDialog.Accepted:
            if not self.cfg.get("url") and not self.cfg.get("subscriptions") and not self.google_ready(): self.status.setText(_("not connected — Ctrl+, to set up"))
            return
        parsed = []
        for line in subs.toPlainText().splitlines():
            if "|" in line:
                name, u = line.split("|", 1)
            else:
                name, u = "", line
            u = u.strip()
            if u:
                parsed.append({"name": name.strip() or "feed", "url": u})
        gcfg = dict(self.cfg.get("google", {})); gcfg["client_id"] = g_id.text().strip(); gcfg["client_secret"] = g_secret.text().strip()
        self.cfg.update({"url": url.text().strip(), "username": user.text().strip(), "password": pw.text(), "subscriptions": parsed, "google": gcfg}); save_config(self.cfg)
        self.connect_client()

    def google_ready(self):
        g = self.cfg.get("google", {})
        return bool(g.get("client_id") and g.get("tokens"))

    def google_client(self):
        """The Google account, when one is connected; its renewed tokens are saved as they change."""
        if not self.google_ready():
            return None
        g = self.cfg["google"]
        return gc.Google(g["client_id"], g.get("client_secret", ""), g["tokens"])

    def connect_client(self):
        if not self.cfg.get("url"):
            # feeds and Google only: no CalDAV account
            self.client = None
            self.got_calendars([]); return
        self.client = ce.CalDAV(self.cfg["url"], self.cfg.get("username", ""), self.cfg.get("password", ""))
        self.status.setText(_("connecting…"))
        self.run(self.client.calendars, self.got_calendars)

    def feed_urls(self):
        return {x["url"] for x in self.cfg.get("subscriptions", [])}

    def got_calendars(self, cals):
        # CalDAV calendars first, then the read-only feeds, then the Google account's calendars
        self.calendars = [c for c in cals if c[1] not in self.feed_urls()] + [(x["name"], x["url"], False) for x in self.cfg.get("subscriptions", [])]
        google = self.google_client()
        if google and not any(u.startswith(gc.PREFIX) for _, u, _ in self.calendars):
            self.status.setText(_("connecting…"))
            self.run(google.calendars, lambda gcals: self.got_calendars(self.calendars + gcals)); return
        self._clear_calbox()
        hidden = set(self.cfg.get("hidden_calendars", []))
        for i, (name, url, writable) in enumerate(self.calendars):
            shown = url not in hidden
            line = card(QtWidgets.QWidget()); line.setProperty("row", "cal"); lay = QtWidgets.QHBoxLayout(line); lay.setContentsMargins(*row_margins("cal")); lay.setSpacing(10)
            lay.addWidget(Dot(ce.color_of(url), filled=shown), 0, QtCore.Qt.AlignTop); lay.itemAt(0).widget().setContentsMargins(0, 0, 0, 0)
            text = QtWidgets.QVBoxLayout(); text.setSpacing(0)
            lab = QtWidgets.QLabel(name); lab.setObjectName("" if shown else "dim"); lab.setWordWrap(True); text.addWidget(lab)
            if not writable:
                ro = QtWidgets.QLabel(_("read only")); ro.setObjectName("dim"); ro.setProperty("role", "small"); text.addWidget(ro)
            lay.addLayout(text, 1)
            line.setCursor(QtCore.Qt.PointingHandCursor); line.setToolTip(name)
            line.mousePressEvent = lambda e, u=url: self.toggle_calendar(u)
            self.cal_box.insertWidget(i, line)
        self.sync()

    def _clear_calbox(self):
        while self.cal_box.count() > 1:     # the stretch stays last
            item = self.cal_box.takeAt(0)
            if item.widget(): item.widget().deleteLater()

    def toggle_calendar(self, url):
        hidden = set(self.cfg.get("hidden_calendars", []))
        hidden ^= {url}
        if len(hidden) >= len(self.calendars):
            return
        self.cfg["hidden_calendars"] = sorted(hidden); save_config(self.cfg)
        self.got_calendars(self.calendars)

    def window(self):
        start = datetime.combine(date.today() - timedelta(days=self.back_days), datetime.min.time(), LOCAL)
        return start, start + timedelta(days=self.back_days + self.window_days)

    def sync(self):
        if not self.calendars:
            return
        self.status.setText(_("syncing…"))
        ws, we = self.window()
        self._sync_no += 1; n = self._sync_no
        self.run(self.fetcher(ws, we), lambda occs: self.got_events(occs, n))

    def fetcher(self, ws, we):
        """A function (run off the UI thread) returning every occurrence between ws and we in the
        calendars shown."""
        hidden = set(self.cfg.get("hidden_calendars", []))
        cals = [(n, u) for n, u, _ in self.calendars if u not in hidden]
        feeds = self.feed_urls(); client = self.client; google = self.google_client()

        def fetch():
            out = []
            for name, url in cals:
                if url in feeds: events = ce.parse_feed(ce.fetch_feed(url), name)
                elif url.startswith(gc.PREFIX): events = google.events(url, ws, we) if google else []
                else: events = client.events(url, ws, we) if client else []
                for ev in events:
                    ev.cal_url = url
                    for s, e in ev.occurrences(ws, we):
                        out.append(Occ(ev, name, s, e))
                    # occurrences of a series changed one by one (on the phone, say): each is an
                    # event of its own in the same file, shown in place of the one it replaces
                    for ov in getattr(ev, "overrides", []):
                        if ov.cancelled: continue
                        ov.cal_url = url; ov.writable = ev.writable
                        for s, e in ov.occurrences(ws, we):
                            out.append(Occ(ov, name, s, e))
            out.sort(key=lambda o: (o.start, not o.event.all_day))
            return out
        return fetch

    def got_events(self, occs, n=None):
        if self.google_ready(): save_config(self.cfg)   # the access token may have been renewed
        if n is not None:
            if n < self._sync_shown:
                return             # the answer to an older, narrower request, come after a newer one
            self._sync_shown = n
        self.occs = occs
        self._wide = None          # the search's wider range is read again when next needed
        self.grid.marked = {o.date for o in occs}; self.grid.update()
        self.status.setText(_("synced %1", datetime.now().strftime("%H:%M")))
        if getattr(self, "notice", None):
            self.status.setText(self.notice); self.notice = None
        elif self.google_ready() and not gc.can_write(self.cfg["google"]["tokens"]):
            self.status.setText(_("Google: connect the account again (Ctrl+,) to edit its events"))
        self.render_current()

    # ---- pages -------------------------------------------------------------------------

    def render_current(self):
        idx = self.pages.currentIndex()
        if idx == 0: self.render_agenda()
        elif idx == 1: self.render_week()
        elif idx == 2 and self._listing: self.show_file()
        elif idx == 2 and getattr(self, "_event", None): self.show_event(self._event, refresh=True)
        elif idx == 4: self.render_settings()
        elif idx == 5: self.render_search()
        elif idx == 6: self.render_month()

    def refresh_month_title(self):
        self.m_title.setText(month_year(self.grid.month).lower())

    def move_month(self, delta):
        m = self.grid.month; y, mo = m.year, m.month + delta
        if mo == 0: y, mo = y - 1, 12
        if mo == 13: y, mo = y + 1, 1
        self.grid.set_month(date(y, mo, 1)); self.refresh_month_title()
        self.ensure_window(date(y, mo, 1), date(y, mo, 1) + timedelta(days=31))   # its dots

    def go_today(self):
        self.grid.set_month(date.today()); self.refresh_month_title(); self.show_agenda()

    def show_default(self):
        """The view the window opens on: the week unless configured otherwise."""
        {"week": lambda: self.show_week(date.today()), "workdays": lambda: self.show_week(date.today(), workdays=True), "day": lambda: self.show_day_grid(date.today()), "month": lambda: self.show_month(date.today()), "agenda": self.show_agenda}.get(self.cfg.get("default_view", "week"), lambda: self.show_week(date.today()))()

    def return_to_view(self, focus=None):
        """Back to the view an event was opened, created or edited from — the week stays the week,
        the month the month. focus: the day of the event just saved; when the view shows another
        week, day or month, it moves to the one holding that day."""
        v = self._view or {"kind": "default"}
        k = v["kind"]
        if k == "grid" and v["ndays"] == 1:
            self.show_day_grid(focus or v["start"])
        elif k == "grid":
            days = [v["start"] + timedelta(days=i) for i in range(7)]
            self.show_week(v["start"] if focus is None or focus in days else focus, workdays=v["workdays"])
        elif k == "month":
            self.show_month(focus or v["month"])
        elif k == "agenda":
            self.show_agenda(v["from"])
        elif k == "search":
            self.back_to_search()
        else:
            self.show_default()

    def show_agenda(self, from_date=None):
        self._back = None
        self.pages.setCurrentIndex(0); self._agenda_from = from_date or date.today(); self.render_agenda()
        self._view = {"kind": "agenda", "from": self._agenda_from}

    def show_day(self, d):
        self.grid.selected = d; self.grid.update(); self.show_agenda(d)

    def render_agenda(self):
        scroll, lay = self.page_agenda
        self._clear(lay)
        today = date.today(); start = getattr(self, "_agenda_from", today)
        self.ensure_window(start, start + timedelta(days=30))
        occs = [o for o in self.occs if o.end > datetime.combine(start, datetime.min.time(), LOCAL)]
        i = 0
        if not occs:
            lay.insertWidget(i, row(_("nothing planned"), obj="dim")); i += 1
        cur = None
        for o in occs:
            d = o.date if o.date >= start else start
            if d != cur:
                cur = d
                h = QtWidgets.QLabel(day_label(d, today)); h.setObjectName("" if d == today else "dim"); h.setProperty("role", "small")
                h.setContentsMargins(row_margins()[0], 18, 0, 0); h.setCursor(QtCore.Qt.PointingHandCursor); h.mousePressEvent = lambda e, dd=d: self.show_day_grid(dd)
                lay.insertWidget(i, h); i += 1
            sec = o.when() + (" · " + o.event.location if o.event.location else "")
            lay.insertWidget(i, row(o.event.summary, sec, size=self.font_size + 4, click=lambda oo=o: self.show_event(oo))); i += 1
        more = row(_("show more days"), obj="dim", click=self.more_days); lay.insertWidget(i, more)

    def escape(self):
        if self.pages.currentIndex() == 5 and self.search_edit.text():
            self.search_edit.clear(); return
        (self._back or self.return_to_view)()

    # ---- search ------------------------------------------------------------------------

    def show_search(self):
        self._back = None
        self.pages.setCurrentIndex(5); self.search_edit.setFocus(); self.search_edit.selectAll()
        self._view = {"kind": "search"}
        self.render_search()

    def _open_from_search(self, o):
        self.show_event(o); self._back = self.back_to_search; self.show_event(o)   # redrawn with "← back" to the results

    def back_to_search(self):
        self.pages.setCurrentIndex(5); self._back = None; self.render_search()

    def _ensure_wide(self):
        """One year back and two ahead, read once, so that a search finds more than the weeks shown."""
        if self._wide is not None or self._wide_loading or not self.calendars:
            return
        self._wide_loading = True
        today = datetime.combine(date.today(), datetime.min.time(), LOCAL)
        def done(occs):
            self._wide_loading = False; self._wide = occs
            if self.pages.currentIndex() == 5: self.render_search()
        def failed(msg):
            self._wide_loading = False; self.status.setText(msg)
        self.run(self.fetcher(today - timedelta(days=365), today + timedelta(days=730)), done, failed)

    def render_search(self):
        if self.pages.currentIndex() != 5:
            return
        self._ensure_wide()
        scroll, lay = self.search_results
        self._clear(lay)
        words = fold(self.search_edit.text()).split()
        if not words:
            if self._wide_loading:
                lay.insertWidget(0, row(_("searching further…"), obj="dim"))
            return
        source = self._wide if self._wide is not None else self.occs
        found, seen = [], {}
        now = datetime.now(LOCAL)
        for o in source:
            ev = o.event
            if not all(w in fold(" ".join((ev.summary, ev.location, ev.description, o.cal_name))) for w in words):
                continue
            # a repeating event once: its next occurrence, or its last one if all are past
            key = (getattr(ev, "cal_url", ""), (ev.google.get("recurring") or ev.uid) if is_google(ev) else (ev.uid or ev.href))
            prev = seen.get(key)
            if prev is None or (prev.end < now and o.end >= now) or (prev.end < now and o.end < now and o.start > prev.start):
                seen[key] = o
        found = sorted(seen.values(), key=lambda o: o.start)
        upcoming = [o for o in found if o.end >= now]; past = [o for o in found if o.end < now][::-1]
        i = 0
        if not found:
            lay.insertWidget(i, row(_("searching further…") if self._wide_loading else _("no event found"), obj="dim")); i += 1
        today = date.today()
        for heading, items in ((_("upcoming"), upcoming), (_("past"), past)):
            if not items:
                continue
            h = QtWidgets.QLabel(heading); h.setObjectName("heading"); lay.insertWidget(i, h); i += 1
            for o in items[:150]:
                ev = o.event
                repeats = ev.rrule or getattr(ev, "series_rule", "")
                sec = " · ".join(x for x in (day_label(o.date, today), o.when(), o.cal_name, _("repeats") if repeats else "", ev.location) if x)
                lay.insertWidget(i, dotted_row(ce.color_of(getattr(ev, "cal_url", "")), row(ev.summary, sec, role="tile", click=lambda oo=o: self._open_from_search(oo)))); i += 1

    # ---- settings ----------------------------------------------------------------------

    def show_settings(self):
        self._back = None
        self.pages.setCurrentIndex(4); self.render_settings()

    def _cfg(self, key, value):
        self.cfg[key] = value; save_config(self.cfg); self.render_settings()

    def render_settings(self):
        scroll, lay = self.page_settings
        self._clear(lay)
        host = QtWidgets.QWidget(); host.setMaximumWidth(1000); outer = QtWidgets.QVBoxLayout(host); outer.setContentsMargins(0, 0, 0, 0)
        outer.addWidget(page_header([link(_("← back"), self.return_to_view), QtWidgets.QLabel(_("settings"))]))
        two = QtWidgets.QHBoxLayout(); two.setContentsMargins(0, 0, 0, 0); two.setSpacing(64); outer.addLayout(two)
        left = QtWidgets.QVBoxLayout(); left.setSpacing(0); right = QtWidgets.QVBoxLayout(); right.setSpacing(0)
        def heading(text, box):
            h = QtWidgets.QLabel(text); h.setObjectName("heading"); box.addWidget(h)
        heading(_("look"), left)
        left.addWidget(row(theme_name(self.theme), _("colours"), role="tile", click=lambda: (self.next_theme(), self.render_settings())))
        coloured = bool(self.cfg.get("coloured_events", False))
        left.addWidget(row(_("in their calendar's colour") if coloured else _("plain, with a colour dot"), _("events"), role="tile",
                           click=lambda: (self.cfg.__setitem__("coloured_events", not coloured), save_config(self.cfg), self.apply_style(), self.render_settings())))
        size_host = card(QtWidgets.QWidget()); size_line = QtWidgets.QHBoxLayout(size_host); size_line.setContentsMargins(0, 0, row_margins()[2], 0); size_line.setSpacing(4)
        size_line.addWidget(row(f"{self.font_size} pt", _("text size"), role="tile", pad=True))
        size_line.addSpacing(18)
        size_line.addWidget(link("−", lambda: (self.zoom(-1), self.render_settings()), "arrow", "Ctrl+-"), 0, QtCore.Qt.AlignVCenter)
        size_line.addWidget(link("+", lambda: (self.zoom(1), self.render_settings()), "arrow", "Ctrl+="), 0, QtCore.Qt.AlignVCenter)
        size_line.addStretch(1); left.addWidget(size_host)
        fonts = [("sans", "sans-serif"), ("serif", "serif"), ("mono", "mono")]
        cur = self.cfg.get("font", "sans") if self.cfg.get("font") in dict(fonts) else "sans"
        nxt = fonts[([f for f, _x in fonts].index(cur) + 1) % 3][0]
        left.addWidget(row(dict(fonts)[cur], pick_family(cur), role="tile", click=lambda: (self.cfg.__setitem__("font", nxt), save_config(self.cfg), self.apply_style(), self.render_settings())))
        heading(_("calendar"), left)
        views = [("week", _("week")), ("workdays", _("workdays")), ("month", _("month")), ("day", _("day")), ("agenda", _("agenda"))]
        v = self.cfg.get("default_view", "week"); vi = next((i for i, x in enumerate(views) if x[0] == v), 0)
        left.addWidget(row(views[vi][1], _("opens on"), role="tile", click=lambda: self._cfg("default_view", views[(vi + 1) % len(views)][0])))
        monday = self.cfg.get("week_monday", True)
        left.addWidget(row(_("monday") if monday else _("sunday"), _("first day of the week"), role="tile", click=lambda: (self._cfg("week_monday", not monday), setattr(self.grid, "week_monday", not monday), self.grid.update())))
        left.addWidget(row(reminder_label(self.cfg.get("default_reminder", 10)), _("default reminder"), role="tile",
                           click=lambda: (lambda m: m is not None and self._cfg("default_reminder", None if m == "none" else m))(self._menu_pick([(reminder_label(m), ("none" if m is None else m)) for m in REMINDERS]))))
        writable = self.writable_calendars()
        if writable:
            dc = self.cfg.get("default_calendar"); du = dc if any(u == dc for _x, u in writable) else writable[0][1]
            left.addWidget(dotted_row(ce.color_of(du), row(next(n for n, u in writable if u == du), _("default calendar"), role="tile", click=lambda: (lambda u: u is not None and self._cfg("default_calendar", u))(self.pick_calendar(du)))))
        left.addStretch(1)
        heading(_("accounts"), right)
        right.addWidget(row(urlhost(self.cfg["url"]) if self.cfg.get("url") else "—", "CalDAV", role="tile", click=self.setup))
        g = self.cfg.get("google", {})
        right.addWidget(row(_("Google account connected") if g.get("tokens") else "—", "Google", role="tile", click=self.setup))
        right.addWidget(row(_("%1 feeds", len(self.cfg.get("subscriptions", []))), _("feeds"), role="tile", click=self.setup))
        right.addWidget(row(_("sync now"), self.status.text() or None, role="tile", click=self.sync))
        def cred(export):
            ok, message = credentials_dialog(self, export, self.cfg)
            if message: self.status.setText(message)
            if ok and not export:
                save_config(self.cfg); self.connect_client()
            self.render_settings()
        right.addWidget(row(_("export credentials…"), None, role="tile", click=lambda: cred(True)))
        right.addWidget(row(_("import credentials…"), None, role="tile", click=lambda: cred(False)))
        heading(_("assistant"), right)
        enabled = bool(self.cfg.get("assistant"))
        def toggle():
            self.cfg["assistant"] = not enabled; save_config(self.cfg); self.nav_assistant.setVisible(not enabled)
            if enabled and self._assistant is not None: self._assistant.hide()
            self.render_settings()
        right.addWidget(row(_("turned on") if enabled else _("turned off"), _("instructions typed or dictated, carried out by Claude (Anthropic)"), role="tile", click=toggle))
        if enabled:
            engines = [("auto", _("Claude Code, else an API key")), ("claude", _("Claude Code (your Claude plan)")), ("api", _("an API key (paid by use)"))]
            ei = next((i for i, x in enumerate(engines) if x[0] == self.cfg.get("assistant_engine", "auto")), 0)
            found = _("Claude Code is on this computer") if ai.find_claude() else _("Claude Code was not found on this computer")
            right.addWidget(row(engines[ei][1], _("answers through") + " · " + found, role="tile", click=lambda: self._cfg("assistant_engine", engines[(ei + 1) % len(engines)][0])))
            key = self.cfg.get("anthropic_key", "")
            def set_key():
                dlg = TextPrompt(_("Anthropic API key (platform.claude.com)"), key, False, self, select_all=True)
                if dlg.exec_() == QtWidgets.QDialog.Accepted: self._cfg("anthropic_key", dlg.value().strip())
            right.addWidget(row("…" + key[-4:] if key else "—", _("Anthropic API key"), role="tile", click=set_key))
            model = self.cfg.get("assistant_model", "opus") if self.cfg.get("assistant_model") in ai.MODELS else "opus"
            right.addWidget(row("Claude " + model.capitalize(), _("model"), role="tile", click=lambda: self._cfg("assistant_model", ai.MODELS[(ai.MODELS.index(model) + 1) % len(ai.MODELS)])))
            size = self.cfg.get("whisper_model", "small") if self.cfg.get("whisper_model") in ai.WHISPER_SIZES else "small"
            right.addWidget(row("Whisper " + size, _("dictation, written down on this computer"), role="tile", click=lambda: self._cfg("whisper_model", ai.WHISPER_SIZES[(ai.WHISPER_SIZES.index(size) + 1) % len(ai.WHISPER_SIZES)])))
        credits = QtWidgets.QLabel(f"reader's calendar {VERSION}\n" + _("Pierre Gallaz · developed with Claude Code")); credits.setObjectName("dim"); credits.setProperty("role", "small")
        credits.setContentsMargins(0, 28, 0, 0); right.addWidget(credits)
        right.addStretch(1)
        two.addLayout(left, 1); two.addLayout(right, 1)
        lay.insertWidget(0, host)

    def more_days(self):
        self.window_days += 60; self.sync()

    def show_week(self, d, workdays=False):
        first = 0 if (workdays or self.cfg.get("week_monday", True)) else 6
        start = d - timedelta(days=(d.weekday() - first) % 7)
        self.week.start = start; self.week.ndays = 7; self.week_head.ndays = 7
        self.week.workdays = workdays; self.week_head.workdays = workdays
        self.w_title.setText(fmt_date(start, "%-d %b") + " – " + fmt_date(start + timedelta(days=6), "%-d %b %Y").lower())
        self._open_grid()

    def show_day_grid(self, d):
        """One day as a time grid: the same page, one column wide."""
        self.week.start = d; self.week.ndays = 1; self.week_head.ndays = 1
        self.week.workdays = False; self.week_head.workdays = False
        self.w_title.setText(day_label(d, date.today()))
        self._open_grid()

    def show_month(self, d):
        self._back = None
        self.board.month = d.replace(day=1); self.pages.setCurrentIndex(6); self.render_month()
        self._view = {"kind": "month", "month": self.board.month}
        self.grid.set_month(d); self.refresh_month_title()

    def render_month(self):
        self.board.set_data(self.board.month, self.occs, self.cfg.get("week_monday", True))
        self.mo_title.setText(month_year(self.board.month).lower())
        first = self.board.first_day()
        self.ensure_window(first, first + timedelta(days=42))

    def ensure_window(self, first_day, last_day):
        """The range read from the servers (back_days before today, window_days after) stretched
        to the days a view shows, in the past as in the future — every view calls it, else a week
        or a month beyond the range would look empty. A margin spares a request at every step."""
        ahead = (last_day - date.today()).days + 1; back = (date.today() - first_day).days + 1
        if ahead <= self.window_days and back <= self.back_days:
            return
        if ahead > self.window_days: self.window_days = ahead + 45
        if back > self.back_days: self.back_days = back + 45
        self.sync()

    def step(self, delta):
        """← / →: the previous or next week or day in the grids, the previous or next month elsewhere;
        → on an event's page: the next event."""
        if self.pages.currentIndex() == 1: self.step_grid(delta)
        elif self.pages.currentIndex() == 6: self.show_month(add_months(self.board.month, delta))
        elif self.pages.currentIndex() == 2 and delta > 0: self.next_event()
        elif self.pages.currentIndex() == 0: self.move_month(delta)

    def step_grid(self, delta):
        n = self.week.ndays
        if n > 1: self.show_week(self.week.start + timedelta(days=n * delta), workdays=self.week.workdays)
        else: self.show_day_grid(self.week.start + timedelta(days=delta))

    def _open_grid(self):
        self._back = None
        self.pages.setCurrentIndex(1); self.render_week()
        self._view = {"kind": "grid", "start": self.week.start, "ndays": self.week.ndays, "workdays": self.week.workdays}
        # open an hour before the first thing shown (or now, if today is shown); 08:00 when empty
        days = [self.week.start + timedelta(days=i) for i in range(self.week.ndays)]
        firsts = [o.start.hour for o in self.week.occs if not o.event.all_day and o.start.date() in days]
        if date.today() in days: firsts.append(datetime.now().hour)
        target = max(0, min(18, (min(firsts) if firsts else 8) - 1))
        QtCore.QTimer.singleShot(0, lambda: self.week_scroll.verticalScrollBar().setValue(int(WeekGrid.HOUR * target)))

    def new_at(self, d, hour):
        self.edit_event(None)
        st = self._edit_state
        st["start"] = datetime.combine(d, datetime.min.time(), LOCAL).replace(hour=hour); st["end"] = st["start"] + timedelta(hours=1)
        self.render_edit()

    def render_week(self):
        s = self.week.start; e = s + timedelta(days=self.week.ndays)
        self.ensure_window(s, e)
        self.week.set_occs([o for o in self.occs if o.start.date() < e and o.end.date() >= s])
        self.week_head.set_data(s, self.week.ndays, self.week.occs, self.week.workdays)

    # ---- moving an event by dragging it in the grid ---------------------------------------

    def resize_event(self, o, minutes):
        """A block's lower edge dragged: the end moves by minutes, the start stays."""
        self.move_event(o, 0, 0, end_minutes=minutes)

    def move_event(self, o, days, minutes, end_minutes=None):
        """A block dropped elsewhere: the event shifted by whole days and minutes, nothing else
        touched. end_minutes moves the end apart from the start (a block stretched by its lower
        edge). A series asks first, since every occurrence moves with it."""
        ev = o.event
        if not ev.writable:
            self.status.setText(self.read_only_reason(ev)); self.render_current(); return
        verb = "move" if end_minutes is None else "resize"
        if is_google(ev):
            if ev.google.get("recurring"):
                labels = SCOPE_LABELS[verb]
                m = QtWidgets.QMenu(self)
                m.addAction(_(labels[0]), lambda: self._do_move(o, days, minutes, end_minutes=end_minutes))
                m.addAction(_(labels[2]), lambda: self._do_move(o, days, minutes, series=True, end_minutes=end_minutes))
                if m.exec_(QtGui.QCursor.pos()) is None:
                    self.render_current()
                return
            self._do_move(o, days, minutes, end_minutes=end_minutes); return
        if series_master(ev) is not None:
            delta = timedelta(days=days, minutes=0 if ev.all_day else minutes)
            end_delta = None if end_minutes is None else timedelta(days=days, minutes=end_minutes)
            chosen = self.ask_scope(verb, o, {
                "this": lambda: self._series_write(o, "this", delta=delta, end_delta=end_delta),
                "following": lambda: self._series_write(o, "following", delta=delta, end_delta=end_delta),
                "series": lambda: self._do_move(o, days, minutes, end_minutes=end_minutes)})
            if not chosen:
                self.render_current()   # no choice: the block goes back
            return
        self._do_move(o, days, minutes, end_minutes=end_minutes)

    def _do_move(self, o, days, minutes, series=False, end_minutes=None):
        ev = o.event; delta = timedelta(days=days, minutes=0 if ev.all_day else minutes)
        end_delta = delta if end_minutes is None or ev.all_day else timedelta(days=days, minutes=end_minutes)
        if is_google(ev):
            google = self.google_client()
            self.status.setText(_("saving…"))
            self.run(lambda: google.shift(ev, delta, series, end_delta=end_delta), lambda _: self.sync(), self.write_failed); return
        ev = series_master(ev) or ev     # the whole series, even when a changed occurrence was dragged
        start = ev.start + delta
        end = (ev.end - timedelta(days=1) if ev.all_day else ev.end) + end_delta
        # every date of the series moves with it; occurrences changed one by one no longer match any
        keep = kept_lines(ev, exdates=False) + ce.shifted_exdates(ev, delta)
        kw = dict(summary=ev.summary, start=start, end=end, all_day=ev.all_day, location=ev.location, description=ev.description, rrule=ev.rrule, reminder=ev.reminder, keep_lines=keep)
        if not delta:
            # only the length changed: the occurrences changed one by one still fall where they were
            kw["overrides"] = ev.override_blocks
        self.status.setText(_("saving…"))
        self.run(lambda: self.client.put(ev.href, ce.build_ics(ev.uid, **kw), etag=ev.etag), lambda _: self.sync(), lambda err: (self.status.setText(str(err)), self.render_current()))

    def show_event(self, o, refresh=False):
        self._event = o; self._listing = False
        scroll, lay = self.page_event
        self._clear(lay)
        ev = o.event
        from_file = getattr(ev, "from_file", None)
        right = [link(_("edit"), lambda: self.edit_event(o)), link(_("delete"), lambda: self.delete_event(o))] if ev.writable else []
        # "next", top right: the event that follows this one in the calendars shown. The month
        # after it is read too, so that the last event of the range still has one.
        self.ensure_window(o.date, o.date + timedelta(days=31))
        if from_file:
            # an event read from a calendar file: the one thing to do with it is to add it
            right = [link(_("add to my calendar"), lambda: self.add_from_file(ev), None if self.held_in(ev) else "primary")] if self.writable_calendars() else []
        elif self.next_occ(o) is not None:
            right.append(link(_("next"), self.next_event, tip="→"))
        host, col = column(720)
        col.addWidget(page_header([link(_("← back"), self._back or self.return_to_view)], right))
        title = QtWidgets.QLabel(ev.summary); title.setObjectName("big"); title.setWordWrap(True); title.setContentsMargins(0, 10, 0, 6); col.addWidget(title)
        last = o.end - timedelta(seconds=1)
        if o.start.date() == last.date():
            when = fmt_date(o.start, "%A %-d %B %Y").lower()
        else:
            when = fmt_date(o.start, "%-d %B").lower() + " – " + fmt_date(last, "%-d %B %Y").lower()
        d = QtWidgets.QLabel(when); d.setProperty("role", "tile"); col.addWidget(d)
        t = QtWidgets.QLabel(o.when()); t.setObjectName("dim"); t.setProperty("role", "tile"); col.addWidget(t)
        col.addWidget(rule_line(18, 8))
        if from_file:
            there = self.held_in(ev)
            col.addWidget(row(from_file, _("calendar file") + (" · " + _("already in %1", there) if there else "")))
        else:
            cal = o.cal_name + ("" if ev.writable else _(" · read-only"))
            col.addWidget(dotted_row(ce.color_of(getattr(ev, "cal_url", "")), row(cal, _("calendar") + " · " + self.account_of(getattr(ev, "cal_url", "")))))
        rule = ev.rrule or getattr(ev, "series_rule", "")
        if rule:
            col.addWidget(row(dict(REPEATS).get(rule, _("repeats")), _("repeat")))
        if ev.reminder is not None:
            col.addWidget(row(reminder_label(ev.reminder), _("reminder")))
        # the place and the notes are live text: a mail address or a link opens, a place opens the
        # map, a phone number is copied (a computer has no dialer) — and everything stays selectable
        if ev.location:
            place = live_label(ev.location, whole_as=map_url(ev.location), on_phone=self.copy_number, role="tile")
            col.addWidget(with_label(place, _("location")))
        if ev.description:
            col.addWidget(rule_line(8, 8))
            col.addWidget(live_label(ev.description, on_phone=self.copy_number))
        lay.insertWidget(0, host)
        self.pages.setCurrentIndex(2)

    def next_occ(self, o):
        """The occurrence read after [o] in the calendars shown, in the order of the lists (by
        start, a whole day before the hours). An event that is not among them — found by the
        search far away, or its calendar hidden since — stands at its own start."""
        occs = self.occs
        i = next((k for k, x in enumerate(occs) if x is o), None)
        if i is None:   # the list was read again since the page was drawn
            i = next((k for k, x in enumerate(occs) if x.start == o.start and x.event.uid == o.event.uid and x.event.all_day == o.event.all_day), None)
        if i is not None:
            return occs[i + 1] if i + 1 < len(occs) else None
        key = (o.start, not o.event.all_day)
        return next((x for x in occs if (x.start, not x.event.all_day) > key), None)

    def next_event(self):
        o = self.next_occ(self._event) if getattr(self, "_event", None) else None
        if o is not None: self.show_event(o)

    def delete_event(self, o):
        m = QtWidgets.QMenu(self)
        if is_google(o.event) and o.event.google.get("recurring"):
            m.addAction(_("delete only this event"), lambda: self._do_delete(o))
            m.addAction(_("delete") + _(" the whole series"), lambda: self._do_delete(o, series=True))
        elif series_master(o.event) is not None:
            self.ask_scope("delete", o, {
                "this": lambda: self._series_write(o, "this", delete=True),
                "following": lambda: self._series_write(o, "following", delete=True),
                "series": lambda: self._do_delete(o)})
            return
        else:
            m.addAction(_("delete"), lambda: self._do_delete(o))
        m.exec_(QtGui.QCursor.pos())

    # ---- a series on a CalDAV server: one occurrence, from one on, or all of it -----------------

    def ask_scope(self, verb, o, actions):
        """The question every calendar asks of a repeating event. "From this one on" is left out on
        the first occurrence, where it is the whole series. Returns False when nothing was chosen."""
        master = series_master(o.event)
        first = o.event.master is None and o.start == as_datetime(master.start)
        labels = SCOPE_LABELS[verb]
        m = QtWidgets.QMenu(self)
        m.addAction(_(labels[0]), actions["this"])
        if not first: m.addAction(_(labels[1]), actions["following"])
        m.addAction(_(labels[2]), actions["series"])
        return m.exec_(QtGui.QCursor.pos()) is not None

    def _series_write(self, o, scope, delta=None, delete=False, kw=None, done=None, end_delta=None, failed=None):
        """scope "this": the occurrence becomes (or stops being) an exception of its series.
        scope "following": the series ends just before it and, unless deleting, a new one starts
        there — created first, so that a failure leaves one event too many rather than a hole."""
        ev = o.event; master = series_master(ev)
        rid = ev.recurrence_id if ev.master is not None else (o.start.date() if master.all_day else o.start)
        rid_dt = as_datetime(rid)
        if kw is None and not delete:
            start = o.start + delta
            end = (o.end - timedelta(days=1) if ev.all_day else o.end) + (delta if end_delta is None or ev.all_day else end_delta)
            kw = dict(summary=ev.summary, start=start.date() if ev.all_day else start, end=end.date() if ev.all_day else end, all_day=ev.all_day,
                      location=ev.location, description=ev.description, reminder=ev.reminder)
        client = self.client; cal = getattr(master, "cal_url", None)
        def work():
            if scope == "this":
                ics = ce.ics_without_occurrence(master, rid_dt) if delete else ce.ics_with_override(master, rid_dt, **kw)
                client.put(master.href, ics, etag=master.etag); return
            if not delete:
                rest = dict(kw); rest.setdefault("rrule", ce.rule_for_the_rest(master, rid_dt))
                client.create(cal, **rest)
            client.put(master.href, ce.ics_until(master, rid_dt), etag=master.etag)
        self.status.setText(_("deleting…") if delete else _("saving…"))
        after = done or (lambda _r: self.sync())
        self.run(work, after, failed or (lambda err: (self.status.setText(str(err)), self.render_current())))

    def _do_delete(self, o, series=False, done=None, failed=None):
        self.status.setText(_("deleting…"))
        done = done or (lambda _: (self.return_to_view(), self.sync()))
        if is_google(o.event):
            google = self.google_client()
            self.run(lambda: google.delete(o.event, series), done, failed or self.write_failed); return
        self.run(lambda: self.client.delete(o.event.href), done, failed)

    def copy_number(self, number):
        QtWidgets.QApplication.clipboard().setText(number)
        self.status.setText(_("%1 copied", number))

    def read_only_reason(self, ev):
        if is_google(ev):
            if self.google_ready() and not gc.can_write(self.cfg["google"]["tokens"]):
                return _("Google: connect the account again (Ctrl+,) to edit its events")
            return _("this calendar is read-only")
        return _("this event comes from a read-only feed")

    def write_failed(self, message):
        """A write refused: say why, and show the calendar as it is now (a 412 means it changed)."""
        message = _(message)
        self.notice = message       # kept over the "synced" line that follows
        self.status.setText(message)
        if self.pages.currentIndex() == 3:
            self.return_to_view()
        self.sync()

    # ---- edit --------------------------------------------------------------------------

    def edit_event(self, o, source=None, scope=None, draft=None):
        """source: the Event the form edits (a Google series' master); scope: "this" for one
        occurrence of a Google series, "series" for all of it; draft: an event read from a calendar
        file, the form opens filled with it and saves a new event."""
        if o is not None and not o.event.writable:
            self.status.setText(self.read_only_reason(o.event)); return
        writable = self.writable_calendars()
        if not writable:
            self.status.setText(_("no writable calendar")); return
        if o is not None and scope is None and is_google(o.event) and o.event.google.get("recurring"):
            google = self.google_client()
            m = QtWidgets.QMenu(self)
            m.addAction(_("edit only this event"), lambda: self.edit_event(o, o.event, "this"))
            m.addAction(_("edit the whole series"), lambda: (self.status.setText(_("connecting…")), self.run(lambda: google.master(o.event), lambda master: self.edit_event(o, master, "series"), self.write_failed)))
            m.exec_(QtGui.QCursor.pos())
            return
        if o is not None and scope is None and not is_google(o.event) and series_master(o.event) is not None:
            master = series_master(o.event)
            self.ask_scope("edit", o, {
                "this": lambda: self.edit_event(o, o.event, "this"),
                "following": lambda: self.edit_event(o, master, "following"),
                "series": lambda: self.edit_event(o, master, "series")})
            return
        self._edit_state = self.edit_state(o, source, scope, draft)
        self.render_edit()
        self.pages.setCurrentIndex(3)

    def edit_state(self, o, source=None, scope=None, draft=None):
        """What the form holds for an event (or a new one), and what save_state writes: the form
        fills it by hand, the assistant by instruction."""
        writable = self.writable_calendars()
        ev = source or draft or (o.event if o else None)
        now = datetime.now(LOCAL).replace(minute=0, second=0, microsecond=0) + timedelta(hours=1)
        state = {
            "uid": ev.uid if ev else None, "href": ev.href if ev else None, "etag": ev.etag if ev else None,
            "summary": ev.summary if ev else "", "all_day": ev.all_day if ev else False,
            "start": (ev.start if isinstance(ev.start, datetime) else datetime.combine(ev.start, datetime.min.time(), LOCAL)) if ev else now,
            "end": (ev.end - (timedelta(days=1) if ev.all_day else timedelta(0)) if isinstance(ev.end, datetime) else datetime.combine(ev.end - timedelta(days=1), datetime.min.time(), LOCAL)) if ev else now + timedelta(hours=1),
            "location": ev.location if ev else "", "description": ev.description if ev else "",
            "reminder": ev.reminder if ev else self.cfg.get("default_reminder", 10), "rrule": (ev.rrule or getattr(ev, "series_rule", "")) if ev and scope != "this" else "",
            "gevent": ev if ev is not None and is_google(ev) else None, "scope": scope,
            "occ": o if scope in ("this", "following") and ev is not None and not is_google(ev) else None,
            "src": (series_master(ev) or ev) if ev is not None and not is_google(ev) else None,
            "cal": getattr(ev, "cal_url", None) if ev else (self.cfg.get("default_calendar") or writable[0][1]),
            "from_cal": getattr(ev, "cal_url", None) if ev else None,
        }
        if state["occ"] is not None:
            # one occurrence, or the series from it on: the form opens on THAT day, not on the
            # day the series began
            state["start"] = o.start
            state["end"] = o.end - timedelta(days=1) if ev.all_day else o.end
            if scope == "following":
                state["rrule"] = ce.rule_for_the_rest(ev, o.start)
        if draft is not None:
            # nothing of the file is edited: a new event, in the usual calendar, with the usual
            # reminder when the file names none; the dates its series skips go with it as long
            # as the form leaves its start alone
            state.update(uid=None, href=None, etag=None, gevent=None, occ=None, src=None, from_cal=None, scope=None,
                         cal=self.cfg.get("default_calendar"), cancel=self.show_file, draft=True,
                         keep=ce.exdate_lines(draft), keep_for=(state["start"], state["all_day"]))
            if state["reminder"] is None: state["reminder"] = self.cfg.get("default_reminder", 10)
        if state["cal"] not in [u for _, u in writable]:
            state["cal"] = writable[0][1]
        return state

    def render_edit(self):
        """The form, on one reading column: what the event is and when first, then the quieter
        details. Title, place and notes are typed in place; dates, times and choices are picked."""
        st = self._edit_state
        scroll, lay = self.page_edit
        self._clear(lay)
        save = link(_("save"), self.save_event, "primary", "Ctrl+S")
        host, col = column(640)
        col.addWidget(page_header([link(_("← cancel"), st.get("cancel") or self._back or self.return_to_view)], [save]))
        title = QtWidgets.QLineEdit(st["summary"]); title.setObjectName("titleedit"); title.setPlaceholderText(_("title"))
        title.textChanged.connect(lambda v: st.__setitem__("summary", v)); title.returnPressed.connect(self.save_event)
        col.addWidget(title); self.edit_title = title
        col.addSpacing(10)
        day = fmt_date(st["start"], "%A %-d %B %Y").lower()
        col.addWidget(row(day, _("day"), role="tile", click=lambda: self._pick_date("start")))
        if st["all_day"]:
            col.addWidget(row(_("all day"), None, role="tile", click=lambda: self._set("all_day", False)))
        else:
            col.addWidget(row(f"{fmt_time(st['start'])} – {fmt_time(st['end'])}", _("time"), role="tile", click=self._pick_times))
        other_day = st["end"].date() != st["start"].date()
        links = QtWidgets.QHBoxLayout(); links.setSpacing(26); links.setContentsMargins(0, 2, 0, 4)
        links.addWidget(link(_("at set times") if st["all_day"] else _("all day"), lambda: self._set("all_day", not st["all_day"]), "dim"))
        if not other_day:
            links.addWidget(link(_("ends another day"), lambda: self._pick_date("end"), "dim"))
        links.addStretch(1); col.addLayout(links)
        if other_day:
            col.addWidget(row(fmt_date(st["end"], "%A %-d %B %Y").lower(), _("ends"), role="tile", click=lambda: self._pick_date("end")))
        col.addWidget(rule_line(14, 6))
        cal_name = next((n for n, u, _ in self.calendars if u == st["cal"]), "…")
        # one occurrence (or the series from it on) stays in its series' calendar
        fixed = st.get("scope") in ("this", "following")
        col.addWidget(dotted_row(ce.color_of(st["cal"]), row(cal_name, _("calendar") + " · " + self.account_of(st["cal"]), click=None if fixed else self._pick_calendar, pad=True)))
        col.addWidget(row(reminder_label(st["reminder"]), _("reminder"), click=self._pick_reminder))
        if st.get("scope") == "this":
            col.addWidget(row(_("part of a series"), _("repeat"), pad=True))
        else:
            col.addWidget(row(dict(REPEATS).get(st["rrule"], _("repeats (custom rule)")), _("repeat"), click=self._pick_repeat))
        col.addWidget(rule_line(6, 10))
        place = QtWidgets.QLineEdit(st["location"]); place.setObjectName("field"); place.setPlaceholderText(_("location"))
        place.textChanged.connect(lambda v: st.__setitem__("location", v)); col.addWidget(place)
        col.addSpacing(8)
        notes = QtWidgets.QPlainTextEdit(st["description"]); notes.setObjectName("field"); notes.setPlaceholderText(_("description"))
        notes.setFixedHeight(max(150, self.font_size * 11)); notes.textChanged.connect(lambda: st.__setitem__("description", notes.toPlainText())); col.addWidget(notes)
        bottom = QtWidgets.QHBoxLayout(); bottom.setContentsMargins(0, 22, 0, 0); bottom.setSpacing(26)
        bottom.addWidget(link(_("cancel"), self._back or self.return_to_view)); bottom.addStretch(1); bottom.addWidget(link(_("save"), self.save_event, "primary"))
        col.addLayout(bottom)
        lay.insertWidget(0, host)
        if not st["summary"]:
            QtCore.QTimer.singleShot(0, title.setFocus)

    def _pick_times(self):
        """Start, then end: two prompts in a row, each opening on its value selected."""
        if self._pick_time("start", redraw=False):
            self._pick_time("end", redraw=False)
        self.render_edit()

    def _set(self, key, value):
        self._edit_state[key] = value; self.render_edit()

    def _prompt(self, key, title, multiline=False):
        dlg = TextPrompt(title, self._edit_state[key], multiline, self)
        if dlg.exec_() == QtWidgets.QDialog.Accepted:
            self._set(key, dlg.value().strip())

    def _pick_date(self, key):
        th = palette(self.theme)
        dlg = DatePick(self._edit_state[key].date(), th.fg, th.bg, self, th.accent, th.on_accent)
        if dlg.exec_() == QtWidgets.QDialog.Accepted:
            st = self._edit_state; old = st[key]; new = datetime.combine(dlg.value, old.time(), LOCAL)
            if key == "start":
                st["end"] = st["end"] + (new - old)
            st[key] = new; self.render_edit()

    def _pick_time(self, key, redraw=True):
        dlg = TextPrompt(_("start time") if key == "start" else _("end time"), fmt_time(self._edit_state[key]), False, self, select_all=True, time_mask=True)
        if dlg.exec_() != QtWidgets.QDialog.Accepted:
            return False
        parsed = TimeMask.parse(dlg.value())
        if parsed is None:
            return False
        h, mi = parsed
        st = self._edit_state; old = st[key]; new = old.replace(hour=h, minute=mi)
        if key == "start":
            st["end"] = st["end"] + (new - old)
        st[key] = new
        if redraw: self.render_edit()
        return True

    def _menu_pick(self, options):
        m = QtWidgets.QMenu(self); chosen = []
        for label, value in options:
            m.addAction(label, lambda v=value: chosen.append(v))
        m.exec_(QtGui.QCursor.pos())
        return chosen[0] if chosen else None

    def account_of(self, url):
        """The account a calendar belongs to, in a few words: two "family" calendars, one on the
        CalDAV server and one at Google, must not be taken for each other."""
        if url.startswith(gc.PREFIX):
            return "Google" + (" · " + gc.ACCOUNT if gc.ACCOUNT else "")
        if any(x.get("url") == url for x in self.cfg.get("subscriptions", [])):
            return _("feeds")
        server = self.cfg.get("url", "")
        return " · ".join(x for x in (self.cfg.get("username", ""), urlhost(server)) if x) or "CalDAV"

    def writable_calendars(self):
        """(name, url) of the calendars that take events: the ones shown in the views first — an
        event nearly always goes to one of them —, then the hidden ones, each group in its order."""
        hidden = set(self.cfg.get("hidden_calendars", []))
        return sorted(((n, u) for n, u, w in self.calendars if w), key=lambda c: c[1] in hidden)

    def pick_calendar(self, current=None):
        """The writable calendars shown in the views (and the one in use), each with its account in
        small letters under its name; "show more calendars" unfolds the hidden ones under them."""
        hidden = set(self.cfg.get("hidden_calendars", []))
        m = QtWidgets.QMenu(self); chosen = []; folded = []
        for n, u in self.writable_calendars():
            host = QtWidgets.QWidget(); host.setAttribute(QtCore.Qt.WA_StyledBackground, True); host.setObjectName("pick")
            lay = QtWidgets.QHBoxLayout(host); lay.setContentsMargins(12, 6, 18, 6); lay.setSpacing(10)
            lay.addWidget(Dot(ce.color_of(u)), 0, QtCore.Qt.AlignTop | QtCore.Qt.AlignLeft)
            text = QtWidgets.QVBoxLayout(); text.setSpacing(0); lay.addLayout(text, 1)
            name = QtWidgets.QLabel(n); text.addWidget(name)
            acct = QtWidgets.QLabel(self.account_of(u)); acct.setObjectName("dim"); acct.setProperty("role", "small"); text.addWidget(acct)
            a = QtWidgets.QWidgetAction(m); a.setDefaultWidget(host)
            a.triggered.connect(lambda _c=False, v=u: chosen.append(v)); m.addAction(a)
            if u in hidden and u != current: folded.append(a)
        if folded and len(folded) < len(m.actions()):
            for a in folded: a.setVisible(False)
            rule = m.addSeparator()
            more = MoreLine(_("show more calendars")); more.setObjectName("pick"); more.setContentsMargins(12, 8, 18, 8)
            line = QtWidgets.QWidgetAction(m); line.setDefaultWidget(more); m.addAction(line)

            def unfold():
                # in the menu as it stands: closing it to open a longer one would be one click more to follow
                for a in folded: a.setVisible(True)
                rule.setVisible(False); line.setVisible(False)
                m.adjustSize()
                screen = QtWidgets.QApplication.screenAt(m.pos()) or QtWidgets.QApplication.primaryScreen()
                room = screen.availableGeometry()
                m.move(m.x(), max(room.top(), min(m.y(), room.bottom() - m.height())))
            more.clicked.connect(unfold)
        th = palette(self.theme)
        m.setStyleSheet("QWidget#pick:hover { background: %s; }" % (th.press if th.tiles else rgba(th.fg, 0.14 if self.dark else 0.08)))
        m.exec_(QtGui.QCursor.pos())
        return chosen[0] if chosen else None

    def _pick_calendar(self):
        v = self.pick_calendar(self._edit_state.get("cal"))
        if v is not None: self._set("cal", v)

    def _to_other_calendar(self, st, kw, overrides):
        """The event (or the whole series) written in the calendar chosen in the form, then taken
        out of the one it was in — in that order, so that a failure leaves one too many, never
        none. Within one Google account, Google moves it itself (guests and all)."""
        dest, google = st["cal"], self.google_client()
        if st.get("gevent") is not None:
            if dest.startswith(gc.PREFIX):
                google.update(st["gevent"], **kw); google.move(st["gevent"], dest); return
            self.client.create(dest, **kw)
            google.delete(st["gevent"]); return
        if dest.startswith(gc.PREFIX):
            google.create(dest, **kw)
        else:
            # the same UID, so that invitations and other devices know it for the same event
            self.client.put(urljoin(dest.rstrip("/") + "/", str(uuid.uuid4()) + ".ics"), ce.build_ics(st["uid"], overrides=overrides, **kw), create=True)
        self.client.delete(st["href"])

    def _pick_reminder(self):
        v = self._menu_pick([(reminder_label(m), ("none" if m is None else m)) for m in REMINDERS])
        if v is not None: self._set("reminder", None if v == "none" else v)

    def _pick_repeat(self):
        v = self._menu_pick([(label, rule) for rule, label in REPEATS])
        if v is not None: self._set("rrule", v)

    def save_event(self):
        st = self._edit_state
        problem = self.state_problem(st)
        if problem:
            self.status.setText(problem)
            if problem == _("title") and getattr(self, "edit_title", None): self.edit_title.setFocus()
            return
        new = not st["href"] and st.get("gevent") is None
        # one event of a file that holds several: back to the list, to pick the next one
        after = self.show_file if st.get("draft") and self._file and len(self._file["events"]) > 1 else None
        self.save_state(st, lambda day: ((after() if new and after else self.return_to_view(day)), self.sync()))

    def state_problem(self, st):
        """Why this state cannot be saved, in the user's words; None when it can."""
        if not st["summary"].strip():
            return _("title")
        st["summary"] = st["summary"].strip()
        if st["all_day"]:
            if st["end"].date() < st["start"].date(): return _("the end is before the start")
        elif st["end"] <= st["start"]:
            return _("the end is before the start")
        return None

    def save_state(self, st, done, failed=None):
        """Writes a state that state_problem found sound. done(day) once it is written — the day
        the event starts on; failed(message) when the server refuses (without it, what the form
        does: the reason in the status line)."""
        if st["all_day"]:
            start, end = st["start"].date(), st["end"].date()
        else:
            start, end = st["start"], st["end"]
        keep = []; overrides = None
        day = start.date() if isinstance(start, datetime) else start     # where the view goes back to
        ok = lambda _r=None: done(day)
        if st.get("occ") is not None:
            kw = dict(summary=st["summary"], start=start, end=end, all_day=st["all_day"], location=st["location"], description=st["description"], reminder=st["reminder"])
            if st["scope"] == "following": kw["rrule"] = st["rrule"]
            self._series_write(st["occ"], st["scope"], kw=kw, done=ok, failed=failed)
            return
        if st["href"] and st.get("gevent") is None:
            # the event as it was when the form opened — not looked up again in a list that a
            # sync may have replaced meanwhile
            src = st.get("src")
            if src:
                # the same hours and the same rule: the dates the series skips and the occurrences
                # changed one by one still fit, and are written back. Otherwise the skipped dates
                # move with the start, and the changed occurrences — matching nothing now — go.
                moved = as_datetime(start) - as_datetime(src.start)
                same = not moved and st["rrule"] == src.rrule and st["all_day"] == src.all_day
                keep = kept_lines(src, exdates=same)
                if same: overrides = [ov.lines for ov in src.overrides]
                elif st["all_day"] == src.all_day: keep += ce.shifted_exdates(src, moved)
        if st.get("keep") and st["rrule"] and st.get("keep_for") == (st["start"], st["all_day"]):
            keep = list(st["keep"])
        kw = dict(summary=st["summary"], start=start, end=end, all_day=st["all_day"], location=st["location"], description=st["description"], rrule=st["rrule"], reminder=st["reminder"], keep_lines=keep)
        self.status.setText(_("saving…"))
        if st.get("from_cal") and st["cal"] != st["from_cal"]:
            self.run(lambda: self._to_other_calendar(st, kw, overrides), ok, failed or self.write_failed); return
        if st.get("gevent") is not None:
            google = self.google_client()
            self.run(lambda: google.update(st["gevent"], **kw), ok, failed or self.write_failed); return
        if not st["href"] and st["cal"].startswith(gc.PREFIX):
            google = self.google_client()
            self.run(lambda: google.create(st["cal"], **kw), ok, failed or self.write_failed); return
        if st["href"]:
            fn = lambda: self.client.put(st["href"], ce.build_ics(st["uid"], overrides=overrides, **kw), etag=st["etag"])
        else:
            fn = lambda: self.client.create(st["cal"], **kw)
        self.run(fn, ok, failed)


def _icon():
    """The window icon: beside the script, or inside the Windows and macOS build."""
    here = getattr(sys, "_MEIPASS", os.path.dirname(os.path.abspath(__file__)))
    for name in (APP + ".png", os.path.join("packaging", APP + ".png")):
        path = os.path.join(here, name)
        if os.path.exists(path):
            return QtGui.QIcon(path)
    return QtGui.QIcon()


def bundled_fonts_dir():
    """Where the fonts shipped with the app lie: next to the script (packaging/fonts in the
    source tree, fonts/ once installed) or inside a PyInstaller bundle."""
    here = os.path.dirname(os.path.abspath(__file__))
    for d in (os.path.join(getattr(sys, "_MEIPASS", ""), "fonts"), os.path.join(here, "fonts"), os.path.join(here, "packaging", "fonts")):
        if d and os.path.isdir(d):
            return d
    return None


def load_bundled_fonts():
    """Roboto Light and Regular travel with the app, so that every computer draws the same
    text; the installed fonts were only a recommendation and the fallback differed."""
    d = bundled_fonts_dir()
    if not d:
        return 0
    n = 0
    for name in sorted(os.listdir(d)):
        if name.lower().endswith((".ttf", ".otf")) and QtGui.QFontDatabase.addApplicationFont(os.path.join(d, name)) >= 0:
            n += 1
    return n


FILE_ROWS = 200      # the events of a file listed on its page
ICS_NAMES = (".ics", ".ical", ".ifb", ".icalendar", ".vcs")
SERVER = "readers-calendar-" + re.sub(r"\W", "_", os.environ.get("USER") or os.environ.get("USERNAME") or "user")


def file_argument(argv):
    """The calendar file the app was started with (a double click in the files, an attachment
    opened from a mail), or None. A file:// address is taken as its path."""
    for a in argv[1:]:
        if a.startswith("-"):
            continue
        path = QtCore.QUrl(a).toLocalFile() if a.lower().startswith("file:") else a
        if os.path.isfile(path):
            return os.path.abspath(path)
    return None


def hand_over(path):
    """A file opened while the app is running goes to the window that is open, instead of a
    second window: True when a running app took it."""
    sock = QtNetwork.QLocalSocket()
    sock.connectToServer(SERVER)
    if not sock.waitForConnected(300):
        return False
    sock.write(path.encode("utf-8")); sock.flush(); sock.waitForBytesWritten(1000)
    sock.disconnectFromServer()
    return True


def listen(window):
    """Takes the files other launches hand over (see hand_over)."""
    server = QtNetwork.QLocalServer(window)
    def incoming():
        sock = server.nextPendingConnection()
        if sock is None: return
        def read():
            path = bytes(sock.readAll()).decode("utf-8", "replace").strip()
            if path and os.path.isfile(path): window.open_file(path)
        sock.readyRead.connect(read)
        if sock.bytesAvailable(): read()
    server.newConnection.connect(incoming)
    if not server.listen(SERVER):
        # the name is taken: by another window that is open (it keeps it), or left behind by an
        # app that did not close properly (it is taken over)
        probe = QtNetwork.QLocalSocket(); probe.connectToServer(SERVER)
        if probe.waitForConnected(300): probe.disconnectFromServer()
        else: QtNetwork.QLocalServer.removeServer(SERVER); server.listen(SERVER)
    return server


class App(QtWidgets.QApplication):
    """macOS hands a double-clicked file over as an event, not on the command line."""
    window = None; pending = None

    def event(self, e):
        if e.type() == QtCore.QEvent.FileOpen and e.file():
            if self.window is not None: self.window.open_file(e.file())
            else: self.pending = e.file()
            return True
        return super().event(e)


def main():
    if "--assistant-bridge" in sys.argv:      # started by Claude Code, to reach the window that is open
        sys.exit(ai.bridge_main())
    credentials_cli(sys.argv)
    # Sizes in the layout are pixels and text sizes are points: without this, a scaled screen
    # (125 %, 150 %, 200 %) grows the text and not the boxes around it.
    if hasattr(QtCore.Qt, "HighDpiScaleFactorRoundingPolicy"):
        QtGui.QGuiApplication.setHighDpiScaleFactorRoundingPolicy(QtCore.Qt.HighDpiScaleFactorRoundingPolicy.PassThrough)
    QtWidgets.QApplication.setAttribute(QtCore.Qt.AA_EnableHighDpiScaling, True)
    QtWidgets.QApplication.setAttribute(QtCore.Qt.AA_UseHighDpiPixmaps, True)
    app = App(sys.argv)
    path = file_argument(sys.argv)
    if path and hand_over(path):
        return
    load_bundled_fonts()
    app.setApplicationName("reader's calendar")
    app.setDesktopFileName(APP)
    app.setWindowIcon(_icon())
    w = Main(open_file=path or app.pending); w.show()
    app.window = w
    w._server = listen(w)
    sys.exit(app.exec_())


if __name__ == "__main__":
    main()
