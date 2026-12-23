# Technical notes

## Shape

ERPNext 16.63 and Frappe 16.66 are used unchanged. Everything of ours is in `app/fdirt`. Six containers: MariaDB 11.8, Redis, backend, worker, websocket, web (nginx).

ERPNext's own documents are the records: Item, Supplier, Customer, Batch, Purchase Receipt, Stock Entry, Sales Order, Stock Reservation Entry and Delivery Note. We add Batch Issue, Recall Reversal, Investigation Note, Recall Report, Stock Hold, Stock Adjustment, Transfer Discrepancy, Location Assignment, Audit Entry, Denied Request and Processed Request.

| File | Job |
| --- | --- |
| `access.py` | Which role may do what, and where |
| `stock.py` | On hand, held, reserved, available; batch status; the lock |
| `services.py` | Receive, transfer, hold, adjust, remove |
| `orders.py` | Reserve, reallocate, dispatch, return |
| `recall.py` | Flag, decide, reverse, trace, report, PDF |
| `guards.py` | Refuses stock changes made any other way |
| `audit.py` | History and refused requests |
| `api.py`, `reports.py` | What screens and reports read |
| `setup/install.py` | Settings, fields, roles, locations. Safe to run again |

## Rules worth knowing

- **One way in.** Stock changes only through `services.py` and `orders.py`. `guards.py` blocks ERPNext's forms and API, for administrators too. A person with the database password is outside these rules, though triggers still block edits to the history.
- **One lock.** `stock.lock()` is taken before anything is saved. Separate locks per product froze requests for up to 40 seconds under load, because of circular waits.
- **READ COMMITTED.** The database runs in this mode so a request sees fresh numbers after waiting. Don't change it.
- **Sent twice, recorded once.** Each change carries a `request_id`, remembered in Processed Request.
- **Batch identity** is supplier + product + exact code, stored as a hash with a unique index.
- **Reports are snapshots.** Confirming compares the snapshot with the records now, and refuses if they differ.

## Choices where the design documents disagree or are silent

| Question | What this build does |
| --- | --- |
| Order line larger than stock | Refused if there is none, otherwise reserves what exists |
| Missing expiry date | Saved and held |
| Same batch code again | Adds a receipt to the same batch |
| Adjustments | Staff request, a manager applies |
| Where a flag holds | Everywhere. Damage holds can be for one location |
| Reversing a recall | Managers only |
| Executives | View only |
| Returned goods | Quarantined |

## Changing it

Edit files in `app/`, then:

```bash
docker compose restart backend worker web
```

After changing hooks, settings or fields, run `./setup.sh`. Then run `scripts/test.sh`.

## Before real use

This build is for one computer: it listens only on localhost and uses plain HTTP. For real use, put it behind HTTPS, schedule `scripts/backup.sh`, copy backups to another machine, and replace the demo accounts. Backups contain the site's encryption key, so keep them private.
