"""The assistant: its tools on the calendars (read, create, change, delete — a change or a
deletion only after the user's yes), the bridge Claude Code reaches them through, and the two
ways to Claude (the claude command, an API key), each played by a stand-in.

Runs the real window off screen against a stand-in server:
  QT_QPA_PLATFORM=offscreen python3 tests/test_assistant.py"""
import http.server, json, os, stat, subprocess, sys, tempfile, threading, time, uuid
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
# never the real config: Linux reads XDG_CONFIG_HOME, macOS ~/Library under HOME, Windows APPDATA
TMP = tempfile.mkdtemp(prefix="readers-calendar-test-")
REAL_HOME = os.path.expanduser("~")
for var in ("HOME", "XDG_CONFIG_HOME", "APPDATA"):
    os.environ[var] = TMP
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, ".."))
from datetime import date, datetime, timedelta
from urllib.parse import urljoin
from PyQt5 import QtWidgets
import caldav_events as ce
import assistant as ai
import readers_calendar as rc
rc.CONFIG_DIR = os.path.join(TMP, "readers-calendar"); rc.CONFIG_FILE = os.path.join(rc.CONFIG_DIR, "config.json")

TODAY = date.today()
D1, D2, D3 = (TODAY + timedelta(days=n) for n in (1, 2, 3))
A, B = "https://example.invalid/perso/", "https://example.invalid/famille/"
STORE = {}


class Server:
    """A CalDAV server kept in a dict: what is put is what is read."""
    def __init__(self, *a): pass

    def calendars(self):
        return [("perso", A, True), ("famille", B, True)]

    def events(self, url, ws, we):
        return [ce.Event(h, "e", ics) for h, ics in list(STORE.items()) if h.startswith(url)]

    def put(self, url, ics, etag=None, create=False):
        STORE[url] = ics

    def create(self, cal_url, **kw):
        uid = str(uuid.uuid4()); self.put(urljoin(cal_url, uid + ".ics"), ce.build_ics(uid, **kw), create=True); return uid

    def delete(self, url):
        del STORE[url]


def at(d, h, m=0):
    return datetime(d.year, d.month, d.day, h, m, tzinfo=ce.LOCAL)


seed = Server()
seed.create(A, summary="Dentiste", start=at(D1, 14), end=at(D1, 15), all_day=False, location="Lausanne", reminder=30)
seed.create(A, summary="Yoga", start=at(D1, 18), end=at(D1, 19), all_day=False, rrule="FREQ=DAILY;COUNT=5")
seed.create(B, summary="Repas de famille", start=at(D2, 12), end=at(D2, 14), all_day=False)

rc.ce.CalDAV = Server
rc.save_config({"url": "https://example.invalid/", "username": "u", "password": "p", "default_view": "week"})
app = QtWidgets.QApplication(sys.argv)
w = rc.Main(); w.resize(1180, 760); w.show()


def settle(seconds=8):
    end = time.time() + seconds
    while time.time() < end:
        app.processEvents(); time.sleep(0.01)
        if not w.threads and getattr(w, "_sync_shown", 0) == getattr(w, "_sync_no", 0) and w.calendars:
            app.processEvents(); return
    raise SystemExit("the window never settled")


def pump(until, seconds=20):
    end = time.time() + seconds
    while time.time() < end and not until():
        app.processEvents(); time.sleep(0.01)
    return until()


def check(what, ok):
    print(("ok   " if ok else "FAIL ") + what)
    if not ok: check.failed = True
check.failed = False

asked = []; ANSWER = [True]
w.assistant.confirm = lambda heading, lines, answered: (asked.append((heading, lines)), answered(ANSWER[0]))


def call(name, **args):
    box = []
    w.assistant_tool(name, args, lambda text, is_error=False: box.append((text, is_error)))
    if not pump(lambda: box): raise SystemExit("%s never answered" % name)
    settle()
    return box[0]


def found(query, first=TODAY, last=TODAY + timedelta(days=10)):
    text, err = call("find_events", start=first.isoformat(), end=last.isoformat(), query=query)
    return json.loads(text)["events"]


def stored(title):
    return [ce.Event(h, "e", ics) for h, ics in STORE.items() if ("SUMMARY:" + title) in ics]


settle()

# ---- reading
cals = json.loads(call("list_calendars")[0])["calendars"]
check("the calendars, the default one marked", [c["name"] for c in cals] == ["perso", "famille"] and cals[0].get("default") and cals[0]["id"] == "c1")
events = json.loads(call("find_events", start=TODAY.isoformat(), end=D3.isoformat())[0])["events"]
check("the events of a range, each occurrence of a series", [e["title"] for e in events] == ["Dentiste", "Yoga", "Repas de famille", "Yoga", "Yoga"])
check("an event says its day, its hours and its weekday", events[0]["start"] == D1.isoformat() + "T14:00" and events[0]["end"] == D1.isoformat() + "T15:00" and events[0]["weekday"] == rc._A_DAYS[D1.weekday()])
check("a series is told apart", events[1].get("repeats") is True and "repeats" not in events[0])
check("a query ignores case and accents", [e["title"] for e in found("DENTISTE lausanne")] == ["Dentiste"] and found("zzz") == [])
full = json.loads(call("get_event", event=found("dentiste")[0]["id"])[0])
check("one event in full", full["reminder_minutes"] == 30 and full["location"] == "Lausanne")
check("an unknown id is refused", call("get_event", event="e999")[1] is True)
check("a range that makes no sense is refused", call("find_events", start="tomorrow", end=D1.isoformat())[1] and call("find_events", start=D2.isoformat(), end=D1.isoformat())[1])
line = w.assistant_context()
check("the instruction is dated, weekday given", TODAY.isoformat() + " (today)" in line and rc._A_DAYS[TODAY.weekday()] in line)

# ---- creating
n_asked = len(asked)
text, err = call("create_event", title="Coiffeur", start=D2.isoformat() + "T09:30")
ev = stored("Coiffeur")
check("an event at set hours is created, one hour long, without a question", not err and len(ev) == 1 and ev[0].start == at(D2, 9, 30) and ev[0].end == at(D2, 10, 30) and len(asked) == n_asked)
check("it goes to the default calendar with the usual reminder", ev[0].href.startswith(A) and ev[0].reminder == 10)
call("create_event", title="Vacances", start=D2.isoformat(), end=D3.isoformat())
ev = stored("Vacances")
check("a day alone makes a whole-day event, its last day included", len(ev) == 1 and ev[0].all_day and ev[0].start == D2 and ev[0].end == D3 + timedelta(days=1))
call("create_event", title="Piano", start=D1.isoformat() + "T17:00", end=D1.isoformat() + "T17:45", calendar="c2", repeat="RRULE:FREQ=WEEKLY", reminder_minutes=-1, location="Morges", description="avec Anna")
ev = stored("Piano")
check("calendar, rule, no reminder, place and notes as asked", len(ev) == 1 and ev[0].href.startswith(B) and ev[0].rrule == "FREQ=WEEKLY" and ev[0].reminder is None and ev[0].location == "Morges" and ev[0].description == "avec Anna" and ev[0].end == at(D1, 17, 45))
check("a rule that is none is refused", call("create_event", title="X", start=D1.isoformat() + "T10:00", repeat="every tuesday")[1] and not stored("X"))
check("an end before the start is refused", call("create_event", title="X", start=D1.isoformat() + "T10:00", end=D1.isoformat() + "T09:00")[1] and not stored("X"))
check("an unknown calendar is refused", call("create_event", title="X", start=D1.isoformat() + "T10:00", calendar="c9")[1] and not stored("X"))

# ---- changing: shown first, written on a yes
ANSWER[0] = False; n_asked = len(asked)
text, err = call("update_event", event=found("dentiste")[0]["id"], start=D3.isoformat())
check("a change is shown to the user first", len(asked) == n_asked + 1 and "Dentiste" in asked[-1][1][0] and any("→" in l for l in asked[-1][1][1:]))
check("refused: nothing is written, and the assistant is told", err and "refused" in text and stored("Dentiste")[0].start == at(D1, 14))
ANSWER[0] = True
text, err = call("update_event", event=found("dentiste")[0]["id"], start=D3.isoformat())
ev = stored("Dentiste")[0]
check("a day alone moves the event, same hours, same length", not err and ev.start == at(D3, 14) and ev.end == at(D3, 15))
check("what was not named stays", ev.location == "Lausanne" and ev.reminder == 30)
call("update_event", event=found("dentiste")[0]["id"], title="Dentiste Dr Favre", start=D3.isoformat() + "T16:00", end=D3.isoformat() + "T16:30", calendar="c2")
ev = stored("Dentiste Dr Favre")
check("title, hours and calendar changed at once", len(ev) == 1 and ev[0].start == at(D3, 16) and ev[0].end == at(D3, 16, 30) and ev[0].href.startswith(B) and len(stored("Dentiste")) == 1)
n_asked = len(asked)
check("nothing to change is said so, without a question", "nothing to change" in call("update_event", event=found("favre")[0]["id"], title="Dentiste Dr Favre")[0] and len(asked) == n_asked)

# ---- a series: one occurrence, from one on, all of it
yoga = found("yoga")
text, err = call("update_event", event=yoga[1]["id"], start=yoga[1]["start"][:10] + "T19:00")
check("a series asks which occurrences", err and "scope" in text and len(asked) == n_asked)
call("update_event", event=yoga[1]["id"], scope="this", start=yoga[1]["start"][:10] + "T19:00")
master = stored("Yoga")[0]
check("this occurrence only: an exception of its series", len(master.overrides) == 1 and master.overrides[0].start == at(D2, 19) and master.rrule == "FREQ=DAILY;COUNT=5" and master.start == at(D1, 18))
yoga = found("yoga")
call("update_event", event=yoga[0]["id"], scope="series", title="Yoga doux")
master = stored("Yoga doux")[0]
check("the whole series renamed, its rule kept", master.rrule == "FREQ=DAILY;COUNT=5" and master.start == at(D1, 18))
yoga = found("yoga doux")
last = [e for e in yoga if e["start"].startswith((D1 + timedelta(days=4)).isoformat())][0]
ANSWER[0] = False
check("a deletion refused deletes nothing", call("delete_event", event=last["id"], scope="this")[1] and len(found("yoga")) == 5)
ANSWER[0] = True
call("delete_event", event=last["id"], scope="this")
check("one occurrence deleted, the others stay", len(found("yoga")) == 4)
yoga = found("yoga")
third = [e for e in yoga if e["start"].startswith(D3.isoformat())][0]
call("delete_event", event=third["id"], scope="following")
check("this one and the following ones deleted", [e["start"][:10] for e in found("yoga")] == [D1.isoformat(), D2.isoformat()])
call("delete_event", event=found("yoga")[0]["id"], scope="series")
check("the whole series deleted", found("yoga") == [] and not stored("Yoga doux"))
call("delete_event", event=found("coiffeur")[0]["id"])
check("an event that does not repeat is deleted without a scope", not stored("Coiffeur") and "delete" in asked[-1][0].lower() or not stored("Coiffeur"))

# ---- showing
call("show_calendar", date=(TODAY + timedelta(days=30)).isoformat(), view="month")
check("a month shown in the main window", w.pages.currentIndex() == 6 and w.board.month == (TODAY + timedelta(days=30)).replace(day=1))
call("show_calendar", date=D1.isoformat(), view="day")
check("a day shown in the main window", w.pages.currentIndex() == 1 and w.week.ndays == 1 and w.week.start == D1)

# ---- the bridge Claude Code starts: MCP over stdio, every call through the window's door
door = w.assistant.door
env = dict(os.environ, READERS_CALENDAR_DOOR="%d:%s" % (door.port, door.token))
out = []
def talk(env):
    p = subprocess.run([sys.executable, os.path.join(HERE, "..", "assistant.py"), "--bridge"], env=env, capture_output=True, text=True, timeout=30, input="\n".join(json.dumps(m) for m in (
        {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocolVersion": "2025-06-18", "capabilities": {}}},
        {"jsonrpc": "2.0", "method": "notifications/initialized"},
        {"jsonrpc": "2.0", "id": 2, "method": "tools/list"},
        {"jsonrpc": "2.0", "id": 3, "method": "tools/call", "params": {"name": "list_calendars", "arguments": {}}},
        {"jsonrpc": "2.0", "id": 4, "method": "tools/call", "params": {"name": "format_disk", "arguments": {}}})) + "\n")
    out.append([json.loads(l) for l in p.stdout.splitlines() if l.strip()])
t = threading.Thread(target=talk, args=(env,)); t.start(); pump(lambda: not t.is_alive()); t.join()
r = {m["id"]: m for m in out[0]}
check("the bridge introduces itself and lists the tools", r[1]["result"]["protocolVersion"] == "2025-06-18" and [x["name"] for x in r[2]["result"]["tools"]] == ai.TOOL_NAMES and "inputSchema" in r[2]["result"]["tools"][0])
check("a call through the bridge reaches the window", "perso" in r[3]["result"]["content"][0]["text"] and r[3]["result"]["isError"] is False)
check("a tool that does not exist is an error", r[4]["result"]["isError"] is True)
out.clear()
t = threading.Thread(target=talk, args=(dict(env, READERS_CALENDAR_DOOR="%d:wrong" % door.port),)); t.start(); pump(lambda: not t.is_alive()); t.join()
check("without the door's token nothing answers", {m["id"]: m for m in out[0]}[3]["result"]["isError"] is True)

# ---- the window, with a stand-in for the claude command
a = w.assistant
ARGS = os.path.join(TMP, "args.jsonl")
fake = os.path.join(TMP, "claude")
with open(fake, "w") as f:
    f.write("""#!%s
import json, sys
open(%r, "a").write(json.dumps({"argv": sys.argv[1:], "prompt": sys.stdin.read()}) + "\\n")
if "--resume" in sys.argv and sys.argv[sys.argv.index("--resume") + 1] == "gone":
    sys.stderr.write("No conversation found with session ID: gone\\n"); sys.exit(1)
def say(text):
    print(json.dumps({"type": "stream_event", "event": {"type": "content_block_delta", "delta": {"type": "text_delta", "text": text}}}), flush=True)
say("Demain : "); say("Dentiste à 14 h.")
print(json.dumps({"type": "result", "subtype": "success", "is_error": False, "result": "Demain : Dentiste à 14 h."}), flush=True)
""" % (sys.executable, ARGS))
os.chmod(fake, os.stat(fake).st_mode | stat.S_IXUSR)
os.environ["READERS_CALENDAR_CLAUDE_BIN"] = fake


def labels():
    return [l.text() for l in a.findChildren(QtWidgets.QLabel)]


def ask(text):
    a.input.setPlainText(text); a.send()
    if not pump(lambda: a.thread is None): raise SystemExit("the assistant never answered")
    app.processEvents()


# an option: off until the settings turn it on
w.show(); app.processEvents()
w.show_assistant()
check("off by default: no line in the column, no window", not w.nav_assistant.isVisible() and not a.isVisible())
w.render_settings()
check("off: the settings say so", any(l.text() == rc._("turned off") for l in w.page_settings[0].findChildren(QtWidgets.QLabel)))
check("off: the settings show neither engine nor key", not any("API" in l.text() for l in w.page_settings[0].findChildren(QtWidgets.QLabel)))
w.cfg["assistant"] = True; w.nav_assistant.setVisible(True); w.render_settings()
check("on: the settings show the engine and the key", any("API" in l.text() for l in w.page_settings[0].findChildren(QtWidgets.QLabel)))
check("on: the line is in the column", w.nav_assistant.isVisible())
w.show_assistant()
ask("qu'est-ce que j'ai demain ?")
runs = [json.loads(l) for l in open(ARGS)]
check("the instruction goes to the claude command, dated", runs[0]["prompt"].startswith("[now: ") and runs[0]["prompt"].endswith("qu'est-ce que j'ai demain ?"))
argv = runs[0]["argv"]
check("only the calendar's tools are offered, no file, no command, no web", argv[argv.index("--tools") + 1] == "" and argv[argv.index("--allowedTools") + 1].split(",") == ["mcp__calendar__" + n for n in ai.TOOL_NAMES] and "--strict-mcp-config" in argv)
check("the answer is shown, the instruction above it", "› qu'est-ce que j'ai demain ?" in labels() and "Demain : Dentiste à 14 h." in labels())
ask("et après-demain ?")
runs = [json.loads(l) for l in open(ARGS)]
check("the next instruction resumes the same conversation", "--session-id" in runs[0]["argv"] and "--resume" in runs[1]["argv"] and runs[1]["argv"][runs[1]["argv"].index("--resume") + 1] == runs[0]["argv"][runs[0]["argv"].index("--session-id") + 1])
a.session = "gone"
ask("et vendredi ?")
runs = [json.loads(l) for l in open(ARGS)]
check("a conversation that is gone is asked again as a new one", len(runs) == 4 and "--session-id" in runs[3]["argv"] and a.session != "gone" and labels().count("Demain : Dentiste à 14 h.") == 3)
a.new_conversation()
check("a new conversation starts empty", a.session is None and "Demain : Dentiste à 14 h." not in [l.text() for l in a.findChildren(QtWidgets.QLabel) if not l.isHidden()])
os.environ["READERS_CALENDAR_CLAUDE_BIN"] = ""
ask("bonjour")
check("without Claude Code and without a key, the window says what to do", any("claude.com/claude-code" in t for t in labels()))

# ---- the API with a key: the loop is run here, the tools are the same
SEEN = []
SCRIPT = [
    {"content": [{"type": "thinking", "thinking": "", "signature": "s"}, {"type": "text", "text": "Je crée cela."},
                 {"type": "tool_use", "id": "t1", "name": "create_event", "input": {"title": "Garage", "start": D3.isoformat() + "T08:00"}}], "stop_reason": "tool_use"},
    {"content": [{"type": "text", "text": "C'est fait : Garage à 8 h."}], "stop_reason": "end_turn"},
    {"content": [{"type": "tool_use", "id": "t2", "name": "delete_event", "input": {"event": "nope"}}], "stop_reason": "tool_use"},
    {"content": [{"type": "text", "text": "Je ne le trouve pas."}], "stop_reason": "end_turn"},
]


class Api(http.server.BaseHTTPRequestHandler):
    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["content-length"])))
        SEEN.append((dict(self.headers), body))
        if self.headers["x-api-key"] != "sk-test":
            data = json.dumps({"type": "error", "error": {"type": "authentication_error", "message": "invalid x-api-key"}}).encode(); self.send_response(401)
        else:
            data = json.dumps(dict(SCRIPT[len([s for s in SEEN if s[0]["x-api-key"] == "sk-test"]) - 1], type="message", role="assistant")).encode(); self.send_response(200)
        self.send_header("content-type", "application/json"); self.send_header("content-length", str(len(data))); self.end_headers(); self.wfile.write(data)

    def log_message(self, *a): pass


srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Api); threading.Thread(target=srv.serve_forever, daemon=True).start()
ai.API_URL = "http://127.0.0.1:%d/v1/messages" % srv.server_address[1]
w.cfg.update(assistant_engine="api", anthropic_key="sk-test", assistant_model="sonnet")
a.new_conversation()
ask("garage dans trois jours à 8 h")
settle()
headers, body = SEEN[0]
check("the request names the model, the tools and the API version", body["model"] == "claude-sonnet-5-5" and [t["name"] for t in body["tools"]] == ai.TOOL_NAMES and headers["anthropic-version"] == ai.API_VERSION and body["system"] == ai.SYSTEM)
check("the tool asked for is run on the calendar", len(stored("Garage")) == 1 and stored("Garage")[0].start == at(D3, 8))
sent = SEEN[1][1]["messages"]
check("its result goes back with what Claude said, unchanged", sent[1]["content"] == SCRIPT[0]["content"] and sent[2]["content"][0]["type"] == "tool_result" and sent[2]["content"][0]["tool_use_id"] == "t1" and sent[2]["content"][0]["is_error"] is False)
check("both pieces of the answer are shown", any(t.startswith("Je crée cela.") and t.endswith("C'est fait : Garage à 8 h.") for t in labels()))
ask("supprime-le")
check("a tool's error goes back as an error, the conversation goes on", SEEN[3][1]["messages"][-1]["content"][0]["is_error"] is True and len(SEEN[3][1]["messages"]) == 7 and "Je ne le trouve pas." in labels())
w.cfg["anthropic_key"] = "sk-wrong"; n = len(a.messages)
ask("encore")
check("a refused key is said, and the conversation is left as it was", any("sk-" not in t and "invalid x-api-key" in t for t in labels()) and len(a.messages) == n)

w.close()
print("all good" if not check.failed else "FAILED")
sys.exit(1 if check.failed else 0)
