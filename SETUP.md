# Setup notes

## Desktop app (Electron)

You need Python 3.12 or newer, since Electron starts the Flask server for you. Installers don't include Python.

```bash
pip install -r requirements.txt
npm install
npm run electron
```

If you use a virtual environment, call it `.venv` or `venv` in this folder and it gets found. For a Python somewhere else, set `PGSTOCK_PYTHON` to its path.

Run this way, it uses the same `data/` folder as `python app.py`. An installed copy keeps its data in your user folder instead (`%APPDATA%`, `~/Library/Application Support` or `~/.config`, under `pg-stock-analysis`). Use Backup and Restore in the settings to move data between them.

`npm run dist:win`, `npm run dist:mac` and `npm run dist:linux` build installers. They aren't signed, so Windows and macOS will warn about them.

`Ctrl+Shift+T` shows or hides the window. So does clicking the tray icon. Closing the window keeps it in the tray.

## Hosting

The `Procfile` runs gunicorn with two workers. Set these first:

- `APP_PASSWORD`, or anyone with the link can read and change your data
- `DATABASE_URL` for Postgres, since most free hosts wipe local files

Tables and new columns are created on startup, and databases from older versions keep working. Only one worker checks alerts at a time. `GET /api/health` is the health check.

The phone widget and scripts can't use the login page, so they send `Authorization: Bearer <your password>`.

If it's behind a proxy that changes the `Host` header, saving will fail with "came from another website". Make the proxy pass the original host.

## AI summaries

Set `ANTHROPIC_API_KEY` to turn these on. Calls cost money, but answers are short and most are saved in the database. Token counts go in the log. Without a key the app hides these features.

## Upgrading from the version before `pgstock/`

- It only listens on your own computer now. Set `HOST=0.0.0.0` to get the old behavior back
- Webhooks have to be `https://` and on the public internet
- Signals can differ a little from before, because the live ones now use as much history as the backtest
