# Setup notes

## Desktop app (Electron)

You need Python and the packages in `requirements.txt` installed, since Electron starts the Flask server for you.

```bash
npm install
npm run electron
```

`npm run dist:win` and `npm run dist:mac` build installers. Put icons in `electron/assets/` first: `icon.ico`, `icon.icns` and `tray-icon.png`.

`Ctrl+Shift+T` shows or hides the window. So does clicking the tray icon.

## Deploying

The `Procfile` runs gunicorn if you want to host it. Set `DATABASE_URL` to a Postgres URL. Tables and new columns are created on startup. `GET /api/health` is the health check.

## AI summaries

Set `ANTHROPIC_API_KEY` to turn these on. Calls cost money, but replies are capped at a few hundred tokens and most are cached in the database. Token counts are printed to the log. Without a key the app hides these features.
