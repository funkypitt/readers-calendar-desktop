"""A calendar file (.ics) given to the app opens in it: one event shows as an event's page, several
as a list; each is added to a calendar through the usual form, or all of them at once; an event
a calendar already holds says so. Hours of a zone the file describes itself (Outlook) are read.

Runs the real window off screen against a stand-in server:
  QT_QPA_PLATFORM=offscreen python3 tests/test_file.py [shot-one.png shot-list.png]"""
import os, sys, tempfile, time
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
# never the real config: Linux reads XDG_CONFIG_HOME, macOS ~/Library under HOME, Windows APPDATA
TMP = tempfile.mkdtemp(prefix="readers-calendar-test-")
for var in ("HOME", "XDG_CONFIG_HOME", "APPDATA"):
    os.environ[var] = TMP
os.environ["TZ"] = "Europe/Zurich"
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
from datetime import date, datetime, timedelta
from PyQt5 import QtWidgets
import caldav_events as ce
import readers_calendar as rc
rc.CONFIG_DIR = os.path.join(TMP, "readers-calendar"); rc.CONFIG_FILE = os.path.join(rc.CONFIG_DIR, "config.json")
rc.SERVER = "readers-calendar-test-%d" % os.getpid()      # never the name a real window listens on

D = date.today() + timedelta(days=3)
day = D.strftime("%Y%m%d")
A, B = "https://example.invalid/a/", "https://example.invalid/b/"

OUTLOOK = ("BEGIN:VCALENDAR\r\nVERSION:2.0\r\nMETHOD:REQUEST\r\nBEGIN:VTIMEZONE\r\nTZID:Eastern Standard Time\r\n"
           "BEGIN:STANDARD\r\nDTSTART:16011104T020000\r\nRRULE:FREQ=YEARLY;BYDAY=1SU;BYMONTH=11\r\nTZOFFSETFROM:-0400\r\nTZOFFSETTO:-0500\r\nEND:STANDARD\r\n"
           "BEGIN:DAYLIGHT\r\nDTSTART:16010311T020000\r\nRRULE:FREQ=YEARLY;BYDAY=2SU;BYMONTH=3\r\nTZOFFSETFROM:-0500\r\nTZOFFSETTO:-0400\r\nEND:DAYLIGHT\r\nEND:VTIMEZONE\r\n"
           "BEGIN:VEVENT\r\nUID:inv@test\r\nSUMMARY:Quarterly review\\, with the team\r\nLOCATION:Rue du Lac 3\\, Vevey\r\nDESCRIPTION:Bring the fig\r\n ures.\r\n"
           "DTSTART;TZID=Eastern Standard Time:20260706T090000\r\nDTEND;TZID=Eastern Standard Time:20260706T103000\r\n"
           "BEGIN:VALARM\r\nACTION:DISPLAY\r\nTRIGGER:-PT30M\r\nEND:VALARM\r\nEND:VEVENT\r\nEND:VCALENDAR\r\n")
SEVERAL = ("BEGIN:VCALENDAR\r\nVERSION:2.0\r\n"
           "BEGIN:VEVENT\r\nUID:y\r\nSUMMARY:yoga\r\nDTSTART:%sT180000\r\nDTEND:%sT190000\r\nRRULE:FREQ=WEEKLY;COUNT=6\r\nEXDATE:%sT180000\r\nEND:VEVENT\r\n"
           "BEGIN:VEVENT\r\nUID:h\r\nSUMMARY:holiday\r\nDTSTART;VALUE=DATE:%s\r\nDTEND;VALUE=DATE:%s\r\nEND:VEVENT\r\n"
           "BEGIN:VEVENT\r\nUID:d\r\nSUMMARY:dentist\r\nDTSTART:%sT100000\r\nDTEND:%sT110000\r\nEND:VEVENT\r\n"
           "BEGIN:VEVENT\r\nUID:c\r\nSUMMARY:called off\r\nSTATUS:CANCELLED\r\nDTSTART:%sT120000\r\nEND:VEVENT\r\n"
           "END:VCALENDAR\r\n" % (day, day, (D + timedelta(days=7)).strftime("%Y%m%d"), day, (D + timedelta(days=2)).strftime("%Y%m%d"), day, day, day))


def write(name, text):
    path = os.path.join(TMP, name)
    with open(path, "w", newline="") as f: f.write(text)
    return path


STORE = {A: [("dentist", ce.build_ics("d0", "dentist", datetime(D.year, D.month, D.day, 10, tzinfo=ce.LOCAL), datetime(D.year, D.month, D.day, 11, tzinfo=ce.LOCAL), False))], B: []}


class Server:
    def __init__(self, *a): pass

    def calendars(self):
        return [("mine", A, True), ("family", B, True)]

    def events(self, url, ws, we):
        out = []
        for n, text in STORE[url]:
            ev = ce.Event(url + n + ".ics", "e", text)
            if ev.occurrences(ws, we): out.append(ev)
        return out

    def create(self, cal_url, **kw):
        STORE[cal_url].append((kw["summary"], ce.build_ics("new-%d" % len(STORE[cal_url]), **kw)))


rc.ce.CalDAV = Server
rc.save_config({"url": "https://example.invalid/", "username": "u", "password": "p", "default_view": "week", "default_calendar": B})
app = rc.App(sys.argv)
w = rc.Main(open_file=write("invitation.ics", OUTLOOK)); w.resize(1180, 760); w.show()
server = rc.listen(w)


def settle(seconds=6):
    end = time.time() + seconds
    while time.time() < end:
        app.processEvents(); time.sleep(0.01)
        if not w.threads and getattr(w, "_sync_shown", 0) == getattr(w, "_sync_no", 0) and w.calendars:
            app.processEvents(); return
    raise SystemExit("the window never settled")


def check(what, ok):
    print(("ok   " if ok else "FAIL ") + what)
    if not ok: check.failed = True
check.failed = False


def page():
    return [l.text() for l in w.pages.currentWidget().findChildren(QtWidgets.QLabel) if l.isVisibleTo(w)]


def stored(url, name):
    return [t for n, t in STORE[url] if n == name]


# ---- one event: the file the app was started with -----------------------------------------
settle()
ev = w._event.event
check("the file given at start shows as an event's page", w.pages.currentIndex() == 2 and ev.summary == "Quarterly review, with the team")
check("hours of a zone the file describes itself are brought here (New York 9:00 in July = 15:00)",
      (ev.start.hour, ev.start.minute, ev.end.hour, ev.end.minute) == (15, 0, 16, 30))
check("its place, its notes (a folded line) and its reminder are read", ev.location == "Rue du Lac 3, Vevey" and ev.description == "Bring the figures." and ev.reminder == 30)
check("the page names the file and offers to add it — not to edit or delete it",
      "invitation.ics" in page() and rc._("add to my calendar") in page() and rc._("edit") not in page() and rc._("delete") not in page())
if len(sys.argv) > 1: w.grab().save(sys.argv[1])
w.add_from_file(ev); settle()
st = w._edit_state
check("« add » opens the usual form, filled, as a new event in the usual calendar",
      w.pages.currentIndex() == 3 and st["summary"] == ev.summary and st["href"] is None and st["cal"] == B and st["reminder"] == 30)
w.save_event(); settle()
text = (stored(B, ev.summary) or [""])[0]
check("saved in that calendar, at the hours of here", "DTSTART;TZID=Europe/Zurich:20260706T150000" in text and "DTEND;TZID=Europe/Zurich:20260706T163000" in text and "TRIGGER:-PT30M" in text)
check("the form closes on the view, at the event's day", w.pages.currentIndex() == 1)
w.open_file(os.path.join(TMP, "invitation.ics")); settle()
check("opened again, the page says which calendar already holds it", any(rc._("already in %1", "family") in t for t in page()))

# ---- several events ------------------------------------------------------------------------
path = write("several.ics", SEVERAL)
check("a second launch hands its file to the window that is open", rc.hand_over(path))
settle(); settle()
lines = page()
check("several events show as a list, the cancelled one left out",
      w.pages.currentIndex() == 2 and w._listing and [t for t in lines if t in ("yoga", "holiday", "dentist", "called off")] == ["holiday", "dentist", "yoga"])
check("the one a calendar already holds says so", any(rc._("already in %1", "mine") in t for t in lines))
check("the list offers to add them all", rc._("add them all to a calendar") in lines)
if len(sys.argv) > 2: w.grab().save(sys.argv[2])
yoga = next(e for e in w._file["events"] if e.summary == "yoga")
w._open_from_file(w.file_occ(yoga)); settle()
check("one of them opens as a page", w._event.event.summary == "yoga" and rc._("add to my calendar") in page())
w.escape(); settle()
check("back returns to the list", w.pages.currentIndex() == 2 and w._listing)
w.pick_calendar = lambda current=None: A
w.add_all_from_file(); settle()
check("« add them all » writes those no calendar holds: the dentist is not written twice",
      len(stored(A, "yoga")) == 1 and len(stored(A, "holiday")) == 1 and len(stored(A, "dentist")) == 1)
y = (stored(A, "yoga") or [""])[0]
check("a series keeps its rule and the date it skips",
      "RRULE:FREQ=WEEKLY;COUNT=6" in y and "EXDATE;TZID=Europe/Zurich:%sT180000" % (D + timedelta(days=7)).strftime("%Y%m%d") in y)
h = (stored(A, "holiday") or [""])[0]
check("a whole day keeps its days", "DTSTART;VALUE=DATE:%s" % day in h and "DTEND;VALUE=DATE:%s" % (D + timedelta(days=2)).strftime("%Y%m%d") in h)
check("and the view comes back", w.pages.currentIndex() == 1)
w.open_file(path); settle()
check("opened again, nothing is left to add", rc._("add them all to a calendar") not in page())

# ---- what is no calendar ------------------------------------------------------------------
w.open_file(write("notes.ics", "not a calendar")); settle()
check("a file with no event says so", rc._("no event could be read in this file") in page())
check("the file on the command line is found, options and missing files are not",
      rc.file_argument(["app", "--x", path]) == path and rc.file_argument(["app", "file://" + path]) == path and rc.file_argument(["app", "/nowhere.ics"]) is None)

print("FAILED" if check.failed else "all good")
sys.stdout.flush()
os._exit(1 if check.failed else 0)
