# FDIRT on ERPNext 16

Food Distributor Inventory and Recall Tracker for Guyana Food Distributors, built as an app on ERPNext 16.
It records deliveries, stock at four locations, customer orders and dispatches, and it traces and recalls supplier batches.

## Start it

You need Docker Desktop running and about 6 GB of free disk.

```bash
./setup.sh
```

The first run takes a few minutes, longer if ERPNext still has to download. It makes random passwords in `.env`, installs everything and loads demo records. Running it again is safe.

Open https://127.0.0.1:8003. The old http://localhost:8003 address sends you there. If your browser warns about the certificate, it was made on this computer: choose Advanced, then continue. The password for every demo person is `DEMO_PASSWORD` in `.env`.

| Sign in as | Role | Place |
| --- | --- | --- |
| manager@fdirt.example | Manager | All |
| warehouse@fdirt.example | Warehouse Staff | Georgetown |
| linden@fdirt.example | Warehouse Staff | Linden |
| orders@fdirt.example | Order Staff | All |
| recall@fdirt.example | Recall Officer | All |
| executive@fdirt.example | Executive, view only | All |
| admin@fdirt.example | Administrator | All |

To start without demo records, use `./setup.sh --no-demo` on the first run, then sign in as `Administrator` with `ADMIN_PASSWORD` from `.env`.

## Everyday commands

| Command | What it does |
| --- | --- |
| `docker compose stop` | Stops it and keeps the records |
| `./setup.sh` | Starts it again and applies changes |
| `scripts/backup.sh` | Saves records and files in `backups/` |
| `scripts/restore.sh backups/<date>` | Replaces the current records with a backup |
| `scripts/test.sh` | Runs the automated tests on a separate test site |
| `scripts/screens.sh` | Presses every button in Chrome, on the test site. Needs Node and Chrome |
| `scripts/loadtest.sh` | Checks clashing requests, speed and 70 people at once |

`docker compose down -v` deletes all records. Make a backup first.

If the page says 502 after restarting single containers, run `docker compose restart web`.

## Read more

- [User guide](docs/user-guide.md)
- [Technical notes](docs/technical-notes.md)
- [Requirement coverage and known gaps](docs/coverage.md)
