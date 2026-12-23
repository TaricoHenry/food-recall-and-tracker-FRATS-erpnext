"""Real sign-ins over the network against the test site. Started by scripts/loadtest.sh.

1. Sign-in and permission rules   2. Clashing requests   3. 100 timed requests   4. Many people at once
"""
import json, os, random, ssl, statistics, sys, threading, time, urllib.error, urllib.parse, urllib.request
from http.cookiejar import CookieJar

BASE, SITE, PW = os.environ["BASE"], "fdirt-test.localhost", os.environ["LOAD_PASSWORD"]
PEOPLE, SECONDS, THINK = int(os.environ.get("PEOPLE", 70)), int(os.environ.get("SECONDS", 45)), float(os.environ.get("THINK", 2))
# The certificate is made for 127.0.0.1, and here the web server is called by its container name.
TLS = ssl.create_default_context()
TLS.check_hostname, TLS.verify_mode = False, ssl.CERT_NONE
D = json.loads(open(sys.argv[1]).read())
bad = []


def check(name, ok, detail=""):
    print(("ok    " if ok else "FAIL  ") + name, detail)
    if not ok:
        bad.append(name)


class Client:
    def __init__(self, user=None, ip=None, base=BASE):
        self.base = base
        self.ip = ip or f"10.0.{random.randrange(250)}.{random.randrange(1, 250)}"
        self.jar = CookieJar()
        self.open = urllib.request.build_opener(urllib.request.HTTPSHandler(context=TLS), urllib.request.HTTPCookieProcessor(self.jar)).open
        self.user = user
        if user:
            code, body, _ = self.call("login", {"usr": user, "pwd": PW})
            assert code == 200, (user, code, body[:200])

    def raw(self, path, data=None, method=None, js=False):
        head = {"Host": SITE, "Accept": "application/json", "X-Forwarded-For": self.ip}
        if data is not None:
            data = json.dumps(data).encode() if js else urllib.parse.urlencode(data).encode()
            if js:
                head["Content-Type"] = "application/json"
        start = time.monotonic()
        try:
            with self.open(urllib.request.Request(self.base + path, data=data, headers=head, method=method), timeout=60) as r:
                code, body, headers = r.status, r.read().decode("utf-8", "replace"), r.headers
        except urllib.error.HTTPError as e:
            code, body, headers = e.code, e.read().decode("utf-8", "replace"), e.headers
        except Exception as e:
            code, body, headers = 0, repr(e), {}
        self.took = time.monotonic() - start
        return code, body, headers

    def call(self, method, data=None):
        return self.raw("/api/method/" + method, data)

    def get(self, method, **q):
        return self.raw(f"/api/method/{method}?{urllib.parse.urlencode(q)}")


def together(jobs):
    out, gate = [None] * len(jobs), threading.Barrier(len(jobs))

    def go(i):
        gate.wait()
        out[i] = jobs[i]()
    ts = [threading.Thread(target=go, args=(i,)) for i in range(len(jobs))]
    [t.start() for t in ts]
    [t.join() for t in ts]
    return out


def msg(body):
    return json.loads(body)["message"]


people = {}
for p in D["people"]:
    people.setdefault(p["role"], []).append(p["user"])
W, O, R, M = (people[f"GFD {r}"] for r in ("Warehouse Staff", "Order Staff", "Recall Officer", "Manager"))
P = D["place"]
rid = lambda: f"load-{random.getrandbits(60):x}"

print("\n1. Sign-in and permissions")
guest, w, o, m = Client(), Client(W[0]), Client(O[0]), Client(M[0])
check("a stranger can not read stock", guest.get("fdirt.api.stock_board")[0] in (401, 403))
check("a stranger can not read batches", guest.raw("/api/resource/Batch")[0] in (401, 403))
check("warehouse staff can not list customers", w.raw("/api/resource/Customer")[0] == 403)
check("warehouse staff can not approve an adjustment", w.call("fdirt.services.decide_adjustment", {"adjustment": "x", "approve": 1, "request_id": rid()})[0] == 403)
check("order staff can not receive stock", o.call("fdirt.services.receive_delivery", {"request_id": rid()})[0] == 403)
batch = D["items"][0]["batches"][0]
check("a manager can not edit a batch status directly", m.raw(f"/api/resource/Batch/{batch}", {"fdirt_status": "Recalled"}, "PUT", True)[0] >= 400)
check("a manager can not write a stock entry directly", m.raw("/api/resource/Stock%20Entry", {"stock_entry_type": "Material Receipt", "company": "Guyana Food Distributors", "items": [{"item_code": D["items"][0]["item"], "qty": 5, "t_warehouse": P}]}, "POST", True)[0] >= 400)
code, body, _ = m.raw("/api/resource/Denied%20Request?limit=100&fields=" + urllib.parse.quote('["user"]'))
check("refused requests are logged", code == 200 and W[0] in body, code)
h = Client().call("login", {"usr": W[1], "pwd": PW})[2]
cookie = next((c for c in h.get_all("Set-Cookie") if c.startswith("sid=")), "")
check("the sign-in cookie is hidden from scripts", "httponly" in cookie.lower() and "samesite=lax" in cookie.lower())
# ERPNext also locks the address after five wrong passwords, and the web server does not believe an address we make up.
# So this check goes round it, to show that the account itself is locked, whatever address the next try comes from.
x = Client(base="http://backend:8000")
codes = [x.call("login", {"usr": R[-1], "pwd": "wrong"})[0] for _ in range(5)]
code, body, _ = Client(base="http://backend:8000").call("login", {"usr": R[-1], "pwd": PW})
check("the right password is refused after five wrong ones, from another address too", code != 200, f"{codes} then {code}")
R = R[:-1]

print("\n2. Clashing requests")
orders = [Client(u) for u in (O * 2)[:20]]
res = together([lambda c=c, n=n: c.raw(f"/api/resource/Sales%20Order/{n}?run_method=submit", {}, "POST") for c, n in zip(orders, D["clash"])])
won = [n for n in D["clash"] if json.loads(o.raw(f"/api/resource/Sales%20Order/{n}")[1])["data"]["docstatus"] == 1]
check("20 orders for the last 10 cases: exactly one gets them", len(won) == 1, f"{len(won)} won, answers {sorted({r[0] for r in res})}")
if won:
    line = json.loads(o.raw(f"/api/resource/Sales%20Order/{won[0]}")[1])["data"]["items"][0]["name"]
    same = {"order": won[0], "request_id": rid(), "lines": json.dumps([{"line": line, "batch": D["last"], "warehouse": P, "qty": 10}])}
    res = together([lambda c=c: c.call("fdirt.orders.dispatch_order", same) for c in orders])
    n = json.loads(o.raw("/api/resource/Delivery%20Note?limit=50&filters=" + urllib.parse.quote(json.dumps([["Delivery Note Item", "against_sales_order", "=", won[0]]])))[1])["data"]
    check("the same dispatch pressed 20 times is recorded once", len(n) == 1, f"{len(n)} recorded, answers {sorted({r[0] for r in res})}")
    left = [r for r in msg(w.get("fdirt.api.stock_board", text=D["last"])[1])["rows"] if r["on_hand"]]
    check("no stock is left and none is below zero", not left)
wh = [Client(u) for u in W[:10]]
spare = D["items"].pop()
b = spare["batches"][0]
res = together([lambda c=c: c.call("fdirt.services.send_transfer", {"batch": b, "from_warehouse": P, "to_warehouse": "Linden - GFD", "qty": 1000, "request_id": rid()}) for c in wh])
check("ten transfers of 1000 from 5000: exactly five go", sum(r[0] == 200 for r in res) == 5, sorted(r[0] for r in res))

print("\n3. 100 requests, one at a time")
times = []
for i in range(100):
    k = i % 5
    if k == 0: r = m.get("fdirt.api.dashboard")
    elif k == 1: r = m.get("fdirt.api.stock_board")
    elif k == 2: r = m.get("fdirt.recall.trace", batch=batch)
    elif k == 3: r = m.get("fdirt.recall.search_batches", text=random.choice(D["items"])["item"])
    else: r = w.call("fdirt.services.receive_delivery", {"supplier": D["supplier"], "item": D["items"][1]["item"], "supplier_batch_code": f"T{i}", "qty": 5, "warehouse": P, "received_date": time.strftime("%Y-%m-%d"), "delivery_reference": f"T{i}-{rid()}", "uom": "Case", "expiry_date": "2030-01-01", "request_id": rid()})
    if r[0] != 200: check(f"request {i}", False, r[1][:300])
    times.append((m if k < 4 else w).took)
times.sort()
check("95 of 100 finish in under 2 seconds", times[94] < 2, f"95th {times[94]:.2f}s, middle {times[50]:.2f}s, slowest {times[-1]:.2f}s")

print(f"\n4. {PEOPLE} people for {SECONDS} seconds, about {THINK:g} seconds between steps")
log, lock, stop = [], threading.Lock(), time.monotonic() + SECONDS
# Take turns between the roles, so that a small crowd has all of them.
crowd = [(k, us[i]) for i in range(max(map(len, (W, O, R, M)))) for k, us in (("W", W), ("O", O), ("R", R), ("M", M)) if i < len(us)]
crowd = (crowd + crowd)[:PEOPLE]


died = []


def person(kind, user):
    try:
        work(kind, user)
    except Exception as e:
        died.append(f"{user}: {e!r}")


def work(kind, user):
    time.sleep(random.random() * 2 * THINK)
    c = Client(user)
    while time.monotonic() < stop:
        it = random.choice(D["items"])
        bt, roll = random.choice(it["batches"]), random.random()
        if roll < .3: what, r = "stock", c.get("fdirt.api.stock_board", text=it["item"])
        elif roll < .5: what, r = "dashboard", c.get("fdirt.api.dashboard")
        elif roll < .7: what, r = "trace", c.get("fdirt.recall.trace", batch=bt)
        elif kind == "W": what, r = "receive", c.call("fdirt.services.receive_delivery", {"supplier": D["supplier"], "item": it["item"], "supplier_batch_code": rid(), "qty": 5, "warehouse": P, "received_date": time.strftime("%Y-%m-%d"), "delivery_reference": rid(), "uom": "Case", "expiry_date": "2030-01-01", "request_id": rid()})
        elif kind in "OM":
            what, r = "order", c.raw("/api/resource/Sales%20Order", {"customer": D["customer"], "transaction_date": time.strftime("%Y-%m-%d"), "delivery_date": "2030-01-01", "set_warehouse": P, "docstatus": 1, "items": [{"item_code": it["item"], "qty": 3, "warehouse": P}]}, "POST", True)
            if r[0] == 200:
                with lock: log.append((what, r[0], c.took, ""))
                doc = json.loads(r[1])["data"]
                opts = msg(c.get("fdirt.recall.trace", batch=bt)[1]) and bt
                time.sleep(random.random())
                what, r = "dispatch", c.call("fdirt.orders.dispatch_order", {"order": doc["name"], "request_id": rid(), "lines": json.dumps([{"line": doc["items"][0]["name"], "batch": opts, "warehouse": P, "qty": 3}])})
        else: what, r = "search", c.get("fdirt.recall.search_batches", text=it["item"])
        with lock: log.append((what, r[0], c.took, r[1][:300] if r[0] != 200 else ""))
        time.sleep(THINK * (.5 + random.random()))


ts = [threading.Thread(target=person, args=p) for p in crowd]
[t.start() for t in ts]
while time.monotonic() < stop - 1:
    time.sleep(min(600, stop - time.monotonic()))
    with lock:
        print(f"      {time.strftime('%H:%M')}  {len(log)} requests, {sum(x[1] != 200 for x in log)} failed, slowest {max([x[2] for x in log] or [0]):.2f}s")
[t.join() for t in ts]
fails = [x for x in log if x[1] != 200]
for what in sorted({x[0] for x in log}):
    t = sorted(x[2] for x in log if x[0] == what)
    print(f"      {what:10} {len(t):5} requests  middle {statistics.median(t):.2f}s  95th {t[int(len(t) * .95)]:.2f}s  failed {sum(1 for x in fails if x[0] == what)}")
for x in fails[:3]: print("      ", x)
slow = sorted(x[2] for x in log)[int(len(log) * .95)]
check("95 of 100 finish in under 2 seconds with everyone on", slow < 2, f"95th {slow:.2f}s, slowest {max(x[2] for x in log):.2f}s")
if PEOPLE <= 10: check("none takes more than 5 seconds (NFR-P1)", max(x[2] for x in log) < 5)
check("everyone was still working at the end", all(not t.is_alive() for t in ts) and died == [], died[:3])
check("fewer than 1 in 100 fail", len(fails) / max(1, len(log)) < .01, f"{len(fails)} of {len(log)}")
print("\nAll passed." if not bad else "\nFAILED: " + ", ".join(bad))
sys.exit(bool(bad))
