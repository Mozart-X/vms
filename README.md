# Bhotekoshi Group — Vehicle & Document Management System

A Django application for tracking vehicles, their documents (tax, insurance,
permit, jach pass, pollution), tyres, drivers and renewal history — with
automatic SMS reminders before documents expire and one-click Excel export.

The screen design is the same one you already had; the data now lives in a real
database instead of the browser, so it is shared between users and machines and
never lost when the browser cache is cleared.

---

## 1. First-time setup

```bash
pip install -r requirements.txt
```

```bash
python manage.py migrate
```

## 1b. Checking it moved across correctly

After copying or extracting this folder onto another computer, double-click
**`check-setup.bat`**. It confirms every file arrived intact, that Python and
the three packages are installed, that the database is readable and seeded, and
that the dashboard actually renders — then prints one of three results:

| Result | Meaning |
|---|---|
| **ALL OK** | Nothing left to do — start the system |
| **ALMOST THERE** | Files are fine, one command left (usually `python manage.py migrate`) |
| **PROBLEMS FOUND** | Lists exactly what is missing or broken, with the fix |

It changes none of your fleet data and sends no SMS. Run it any time you suspect
something is off, not just after a move.

## 2. Starting it every day

Double-click **`start-vms.bat`** — it opens the system at
<http://127.0.0.1:8000> in your browser. Leave the black window open while you
work; press `Ctrl+C` in it to stop.

From the command line the equivalent is:

```bash
python manage.py runserver
```

**Login:** `saroj` / `planet` — the same as before. Change it right away from
**Manage Users** (passwords are now stored encrypted, so they can no longer be
read back from the table — you set a new one instead of viewing the old one).

To let other computers in the office use the same data, start it with

```bash
python manage.py runserver 0.0.0.0:8000
```

and have them open `http://<this-computer's-IP>:8000`.

---

## 3. What each screen does

### Fleet Inventory (main table)
* One row per vehicle, with the driver's name and phone under the vehicle
  number and the number of fitted tyres.
* Expiry dates turn **amber** within the warning window and **red** once
  expired; hover a date to see how many days are left.
* Clicking the four dashboard cards filters the table. The search box matches
  vehicle number, model, chassis, engine, driver name, driver phone **and tyre
  serial number**.

### Row buttons
| Button | What it does |
|---|---|
| 👁 View | Full details: documents, tyres, photos, renewal history, change history |
| 🔄 Renew | Records a renewal — old expiry → new expiry, amount, note. Use this rather than editing when a document is renewed |
| ✏️ Edit | Change any field. Every change is written to the vehicle's history |
| 🗑 Delete | Removes the vehicle. Its history is kept |

### Add / Edit Vehicle
* **Hardware Details** — vehicle number, model, chassis, engine.
* **Add Tyre Numbers** — one row per tyre: position, serial number, brand,
  size, fitted date, fitted km, removed date, removed km, price, notes. Run-km
  is calculated for you. Status is Fitted / Spare / Removed.
* **Driver Details** — name, phone, licence number, licence expiry, odometer,
  owner, remarks.
* **Document Validities** — renewal + expiry date per document. "More details"
  on each card adds document number, issuing office, amount paid and notes.
* **Attachments** — photos are compressed automatically before upload; PDFs are
  stored as-is.
* **Reason For This Update** (edit only) — free text saved alongside the change
  history so you can see *why* something changed.

### Change history — the "details keeper"
Every save records what changed, from what, to what, by whom and when. Renewals
additionally get their own row in **Renewal History** showing the previous
expiry next to the new one. You can also add a plain note to a vehicle's
timeline from the View screen.

Nothing is silently lost: deleting a vehicle keeps its history, and a full
Excel export includes the history of deleted vehicles too.

---

## 4. SMS expiry reminders

Open **Notifications** in the sidebar (administrators only).

### Adding your API token
1. Paste the token from your SMS provider into **API Token**.
2. Set **Provider** to *Sparrow SMS* (or *Generic HTTP gateway*).
3. Check the **Gateway URL** and **Sender ID**.
4. Tick **Send expiry reminders automatically**.
5. Press **Save Settings**.

Until a token is saved the system stays in **log-only mode**: reminders are
worked out and written to the message log, but nothing is actually sent. That
lets you test the whole flow safely. The dot next to *Notifications* in the
sidebar shows the state — grey = off, amber = on but no token, green = live.

The token is write-only. After saving, the field shows only the last four
characters; leaving it empty on the next save keeps the stored token, and the
eraser button removes it.

If your provider expects different parameter names, open **Advanced parameter
names** and set them. Defaults match Sparrow SMS:

```
POST http://api.sparrowsms.com/v2/sms/
token=<your token>&from=<sender>&to=<number>&text=<message>
```

### Adding phone numbers
Under **Notification Phone Numbers** type a name (optional) and the number,
then press **Add Number**. Each number can be set to receive *expiring*
warnings, *expired* warnings, or both, and can be paused with the Active
checkbox. Tick **Also send to the vehicle's own driver number** to include the
driver saved on the vehicle.

### When messages go out
* Once a document reaches the warning window (**15 days** by default, editable).
* Again on and after the expiry date, if *Also send once a document has already
  expired* is ticked.
* Repeated every 3 days (editable) while it stays unrenewed.

A message is never sent twice for the same document, expiry date and reminder
window, so running the job more than once a day is harmless.

Message template placeholders:
`{veh_no}` `{model}` `{document}` `{expiry}` `{renewal}` `{days}` `{state}`
`{driver}` `{driver_phone}` `{today}`

### Testing
* **Send Test** — one message to a number you type.
* **Preview Due** — lists exactly what would be sent right now, sending nothing.
* **Run Now** — sends immediately.

### Automatic daily reminders
The reminders need a daily job. On Windows:

1. Open **Task Scheduler** → *Create Basic Task*.
2. Name: `VMS expiry reminders`. Trigger: **Daily**, e.g. 08:00.
3. Action: *Start a program* → Program/script: the full path to
   **`send-alerts.bat`** in this folder.
4. Finish. Tick *Run whether user is logged on or not* if the office PC is
   shared.

Output is appended to `alerts.log`. To try it by hand:

```bash
python manage.py send_expiry_alerts --dry-run
```

Other flags: `--force` (ignore the on/off switch), `--date 2026-09-01`
(pretend it is that day, for testing).

---

## 5. Excel export

**Export Excel** (sidebar or the button above the table) downloads a workbook
of whatever you are currently looking at — the active filter and search term
are applied. Six sheets:

| Sheet | Contents |
|---|---|
| Fleet Summary | One row per vehicle, every document expiry as a column, colour-coded |
| Documents | Full document register with days left and amounts |
| Expiry Report | Only expiring/expired documents, most urgent first, with driver phone |
| Tyres | Tyre register including run-km |
| Change History | Who changed what, when |
| Renewals | Every renewal with previous and new expiry |

---

## 6. Adding a new document type

You are not limited to the five documents. Go to
<http://127.0.0.1:8000/admin/fleet/documenttype/> → **Add document type**:

* **Code** — short id, e.g. `fitness`
* **Name** — label on the form, e.g. `Fitness Certificate`
* **Short name** — table column header
* **Order** — where it appears
* **Show in table** — whether it gets a column on the main table
* **Alert days** — its own warning window

It appears immediately on the Add/Edit form, the View screen, the Excel export
and the SMS reminders. No code change needed.

---

## 7. Bringing across your old data

The previous version kept everything in the browser's localStorage. To move it:

1. Open the **old** dashboard, press `F12` → **Console**.
2. Run `copy(localStorage.getItem('vms_fleet_data'))`
3. Paste into a file, e.g. `old_fleet.json`.
4. Then run:

```bash
python manage.py import_legacy old_fleet.json
```

Vehicles, document dates and base64 photos are imported. The old free-text tyre
blob is copied into the vehicle's Remarks so you can retype it as proper tyre
rows. Re-running updates rather than duplicates.

---

## 8. Users & access

**Manage Users** (administrators only) adds accounts and resets passwords.
Administrators can manage users and notification settings; staff users can do
everything else. You cannot delete your own account or remove your own
administrator rights, and the last administrator cannot be deleted.

---

## 9. Backups

Everything lives in two places — copy both:

* `db.sqlite3` — all vehicles, documents, tyres, history, settings
* `media/` — uploaded photos and PDFs

Since this folder is inside OneDrive it is already being synced, but keep a
separate copy of `db.sqlite3` somewhere too.

---

## 10. Layout of the code

```
manage.py               Django entry point
start-vms.bat           double-click launcher
check-setup.bat         post-move installation check
check_setup.py            (the checks it runs)
send-alerts.bat         daily reminder job for Task Scheduler
vms/settings.py         configuration (timezone, upload limits, alert window)
fleet/models.py         Vehicle, VehicleDocument, Tyre, ActivityLog, SMSSettings ...
fleet/services.py       expiry logic, change tracking, serialisation
fleet/api.py            JSON endpoints used by the dashboard
fleet/views.py          login + dashboard pages
fleet/sms.py            SMS gateway and reminder dispatch
fleet/exports.py        Excel workbook builder
fleet/templates/fleet/  index.html, login.html
fleet/static/fleet/     style.css, app.js
legacy/                 the original browser-only version, kept for reference
```

## 11. Before putting it on a real server

The defaults are tuned for running on the office PC. If it is ever exposed
beyond the local network, set these environment variables:

```
VMS_SECRET_KEY=<a long random string>
VMS_DEBUG=0
VMS_ALLOWED_HOSTS=vms.yourdomain.com
VMS_CSRF_TRUSTED_ORIGINS=https://vms.yourdomain.com
```

and serve it behind a real web server (nginx/IIS + waitress or gunicorn) rather
than `runserver`.
