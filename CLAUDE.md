# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## Commands

```bash
.venv/bin/python -m pytest -q                     # all tests (~910)
.venv/bin/python -m pytest tests/test_money.py -q  # one file
.venv/bin/python -m pytest -q -k "settle"          # one pattern
.venv/bin/python -m ledger.invest                  # one module's self-check
```

Several `ledger/` modules carry a `demo()` self-check runnable as
`python -m ledger.<module>`: `assistant`, `attach`, `docs`, `export`, `invest`,
`accounts`, `archive`, `auth`, `clearance`, `facts`, `interest`, `notify`,
`people`, `settle`, `spend`, `weekly`, `history`. These assert the behaviour that is awkward to unit-test
(file round-trips, compounding maths, JSON parsing) and run in CI-adjacent
fashion — keep them passing.

Run the app against the real sheet:

```bash
cp ~/Downloads/ledger_secrets.toml .streamlit/secrets.toml   # gitignored
.venv/bin/python -m streamlit run app.py --server.port 8899 --server.headless true
rm -f .streamlit/secrets.toml                                 # afterwards
```

CI (`.github/workflows/ci.yml`) runs pytest on 3.11 and then boots the app
headlessly and curls it. That curl only renders the *default* page, so
`tests/test_pages.py` runs every view through Streamlit's `AppTest` — a module
shadowed by a local variable crashed one page while its own unit tests passed.

**A fake worksheet must copy what gspread does, not what would be convenient.**
This is the most repeated mistake in the repo — four shipped bugs, every one of
them green in CI the whole time:

| The fake did | So the suite missed |
|---|---|
| `append_rows` = `self.rows.append(row)` | `values.append` defaulting to OVERWRITE, which destroys rows below a gap |
| `update(self, cell, values)` — gspread 5's order | The header write passing `"A1"` as the *values*, on every new sheet |
| `get_all_records()` with no `expected_headers` | gspread refusing a 20-column tab whose spare headings are blank — every sign-in said "email or password is wrong" |
| `update()` ignoring `range_name` | `set_password` writing to the header row, so a password change that never happened reported success |

A fifth was not a fake at all but a test that monkeypatched `load()`, so a
write was asserted and the read-back never exercised. When a double and
production disagree, the double wins in CI and loses in front of a person.
Copy the real signature, including the arguments you are not using.

## Architecture

**One Google Sheets workbook is the entire database.** Nine tabs, nine
modules, no SQL:

| Tab | Module | Holds |
|---|---|---|
| `entries` | `ledger/store.py` | The lending ledger — who owes what |
| `transactions` | `ledger/spend.py` | General spending, deliberately never summed into the ledger |
| `attachments` | `ledger/attach.py` | Uploaded files, base64 across cells |
| `interest` | `ledger/interest.py` | Monthly interest charges, **never** summed into the ledger |
| `clearances` | `ledger/clearance.py` | Old debts cleared between people — a record, summed into **nothing** |
| `people` | `ledger/people.py` | Who rolls up under whom |
| `deleted` | `ledger/archive.py` | Every removed row, and how to put it back |
| `users` | `ledger/accounts.py` | Name/password accounts, when `[accounts]` is on |
| `history` | `ledger/history.py` | Every change to the four money tabs, before and after, for undo |

`store._open_worksheet(secrets, tab)` is the single door to the workbook; it
creates a missing tab rather than raising.

**Read a tab with `store.records(sheet, COLUMNS)`, never a bare
`get_all_records()`.** gspread refuses a header row containing duplicates, and
blank headings are duplicates of each other — so *every tab this app creates
for itself* is refused, because `_open_worksheet` makes them 20 columns wide
and the modules write four or five headings in. `records()` passes
`expected_headers`, which skips that check, and falls back to reading by
position if the header is unreadable for any other reason. This shipped broken:
`accounts.load` caught the refusal, reported no accounts, and every sign-in
answered "email or password is wrong" without ever comparing a password.

**Money is integer minor units (paise/cents) everywhere.** `ledger/money.py`
owns parsing and formatting; a float must never reach the persistence
boundary. `Entry.to_row` renders the amount with `divmod`, not `/ 100`, for
exactly this reason.

**`ledger/compute.py` holds every aggregate the UI shows.** Views format but
never sum, so the tests cover what is actually on screen. `ledger/invest.py`
(what-if compounding) and `ledger/settle.py` (clearing a balance to zero)
follow the same rule.

**Currencies are never mixed.** Rupees and dollars are separate arrangements
throughout — `Entry.key` includes currency, and no code path adds them, because
that would require inventing an exchange rate.

### Writing to the sheet

**Every append goes through `store.append_rows`**, which sets
`insert_data_option="INSERT_ROWS"`. Google's `values.append` defaults to
OVERWRITE: it ends the table at the first wholly blank row and writes there,
over whatever it finds. A one-row append survives that by luck — the gap is at
least one row wide. `attach.put` writes one row per 40,000 characters of
base64, and would have eaten the rows below a gap. Do not call `append_row` at
a call site, for the same reason retrying does not belong at one.

**A repayment is a second row, never an edit of the first.** The edit dialog
offers "Add as a new entry" beside "Save changes", and leads with it when the
Direction is what changed: flipping a "gave" row into a "got back" row erases
the fact that the money was ever lent, so the ledger no longer holds both
halves to reconcile.

**A deletion is archived before the row goes, and a failed archive stops it**
(`ledger/archive.py`). This is the exact opposite of how `notify` is treated,
and deliberately: a notification that fails costs a message, a deletion that
fails to archive costs the record. The `deleted` tab keeps the original cells
as JSON in one column — the three source tabs (`entries`, `interest`,
`clearances`) have different shapes and all gain columns, and a restore needs the row as it was rather than an interpretation of
it. `archive.restore` rebuilds through the same `from_row` a sheet row goes
through, then **appends**: everything below moved up when the row went, so the
old row number means nothing. `views/deleted.py` is the dashboard.

**Deleting several rows goes highest row number first** (`store.delete_many`,
behind the tick boxes in `ui.entry_table`). Deleting row 5 moves row 6 up into
5, so in ascending order every row number after the first is stale the moment it
is used; downwards, everything still to be deleted sits *above* the row that
just went, and nothing above a deleted row moves. `store.delete`'s guard turns
the ascending version into a refusal rather than a disaster — but only because
the rows happened to differ, and that is not a defence to build on.
`tests/test_delete_many.py` uses a fake worksheet that **actually shifts its
rows**, because one that merely records the numbers it was handed passes on any
ordering at all. A failure in the middle of a selection does not stop the rest:
each delete re-checks its own row, and every one that could not go is named.

A tick is remembered by row number, so `ui.forget_picks()` clears every one
after *any* deletion — the row a tick was put on is not the row that number
means afterwards. The boxes are drawn **before** the bar that acts on them
(filled into an `st.container()` held open above the list): Streamlit resets the
state of any widget a run did not reach, so arming the confirmation with
`st.rerun()` ahead of the loop unticked the whole selection and then asked about
it.

`store.delete` / `store.update` and their `spend` equivalents **re-read the row
and confirm it still holds the expected entry before touching it.** Rows shift
when anything above them is removed, and a stale row number would otherwise
mutate a stranger's record.

The amount in that check is compared **numerically, not as text**: Sheets
returns `42` for what was written as `42.00`, so a string comparison passes
against a test fake and fails against the real sheet.

The guard also compares currency and note when the row has those cells (a
narrower, older row is judged on what it has). `interest.set_for_month` refuses
to write when the tab could not be read, keeps `moved_to`, `attachment` and
`rate_percent` from the existing charge when the caller gives none, and
`archive.restore` refuses an interest charge for a person and month that
already has one.

### Speed: it is round trips, not rate limits

Every operation is a run of **sequential** HTTPS calls to Google, and the count
is the wait a person sees. A delete used to cost eight, and most of them bought
nothing:

| Was paid for, every time | Why it was waste |
|---|---|
| `book.worksheet("entries")` | gspread's `open_by_key` is free, but `.worksheet()` calls `fetch_sheet_metadata` — a round trip — on **every** call. Which tab is `entries` does not change while the app runs |
| `sheet.row_values(1)` before each write | Eight modules each asked "does this tab have a header yet?" on every write. Once it is yes it stays yes |
| A full tab read per keystroke | Streamlit re-runs the whole script on every widget change, and `interest.load()` / `people.load()` were uncached — so typing in a filter re-read the tab letter by letter |

So there are three caches, all in `store.py`: `_SHEETS` (tab handles),
`_HEADERS` (headers known present) and `_ROWS` (tab contents, for
`READ_SECONDS`). A tab read costs **2 trips cold and 0 warm**, an append 3 and
1, a delete 7 and 4 — the warm four being the guard read, the archive, a second
guard read right before the removal (another session can shift rows during the
archive write), and the removal, none of which can go. `tests/test_round_trips.py` counts these with a
fake that charges for a metadata fetch exactly where gspread does, and fails if
an operation starts costing more than it did — the regression that is otherwise
invisible, because everything still works, just slower, for ever.

**Every write goes through one of three doors**: `append_rows`, `write_cells`
and `delete_row`. That is not tidiness — each one calls `forget_rows()`, so
held rows can never outlive a change, and a call site that has to remember is
one that will not. Do not call `worksheet.update` or `worksheet.delete_rows`
directly; the tests check the doors, not the call sites. `append_rows` and `write_cells`
also prefix free text starting `=`, `+`, `-` or `@` (not plain numbers) with an
apostrophe under `USER_ENTERED`, so Sheets stores it as text. The retrying HTTP
client clears them too, on any non-GET, which catches anything that slips past.

`store.ON_WRITE` carries the same news to `ui._cached_load`, registered by `ui`
rather than imported by `store` — so a row somebody just saved is on the screen
they land on instead of up to a minute later.

The cache is keyed by `_tab_identity`, which stamps an id onto anything that is
not a real `Worksheet` — **never `id(sheet)`**, because CPython reuses the id of
a collected object and one test's rows were served to the next. The guards that
protect money do not read through any of this: `delete` and `update` re-read
their row with `row_values`, which is never cached.

### Google's 503s

Sheets answers a perfectly good request with `[503]: The service is currently
unavailable` at random. It says nothing about the sheet, the key or the data,
and the same call succeeds a second later.

`store._retrying_http_client()` subclasses gspread's `HTTPClient` and retries
inside `request`. **Every read and write in the app — all five tabs — goes
out through that one method**, so this is the only place
retrying belongs; do not add it at a call site. 408/429/5xx are retried,
4xx never (a revoked key will not pass on the fourth try). A dropped
connection is retried **only for GET**: the reply to a lost POST may already
have been applied, and repeating it would append the entry twice.

Waits are `(0.4, 1.0, 2.5)` — four attempts, under four seconds. gspread ships
its own `BackOffHTTPClient`; it is not used because it starts at two seconds
and doubles to 128, which nobody watching a web page will sit through.

`store._client()` caches the authorised client per service account. Building
one exchanges the key for an OAuth token over the network, and doing that per
operation added a call, and so another chance of a 503, to every read.

**An unreachable sheet shows nothing, never demo data.** Sample entries under
a heading that says "your ledger" carry other people's names and figures;
there is no way to read that screen which is true. `LoadResult.unreachable`
says so, `ui.demo_banner` renders the reason with a Try again button and
calls `st.stop()`, and `ui.load_ledger` drops the failure from the cache so
the next view retries instead of repeating a stale error for a minute.
`store._status_of` digs the HTTP status out however gspread wrapped it —
`APIError.code`, a `SpreadsheetNotFound` holding a raw response, or a bare
builtin `PermissionError` for 403.

### Interest and grouping

**Interest is not a debt.** `ledger/interest.py` has its own tab and is never
added into ledger totals — the ledger says how much of your money is out
there, interest says what it earned while it was, and once merged the two
cannot be told apart. `interest.suggest()` offers a figure (a month of the
rate on what is *still owed*, not on what was first handed over) and the page
lets it be overridden before saving, because the rate is usually an
understanding rather than a contract.

**Carrying a month forward** (`interest.clone_month`) writes last month's
people and figures into a new month, because the arrangement rarely changes and
retyping every name monthly is how a digit goes wrong. It returns what *would*
be written and leaves saving to the caller, the same shape as
`settle.balancing_entries`. Three fields deliberately do not carry: `moved_to`
(a copy has been handed to nobody, and carrying it would drop the charge from
the interest total while claiming a ledger row that does not exist — counted in
neither place), `attachment` (August's receipt is not September's) and `kind`,
which starts as still-due. Anyone who already has a charge that month is
skipped and named — `set_for_month` is an upsert, so copying over a corrected
figure would silently undo the correction.

**A part-payment is a `paid` figure on the charge, not a second row.**
₹3,000 given of ₹5,000 is one August charge with `paid` = 3,000, shown as
"₹2,000 still due"; `kind` is derived from it in `__post_init__` so the two
cannot disagree. A row written before the column existed reads `paid` as all of
it when it said "given" *or* had been handed on — the edit dialog once let
"Still due" be saved beside "someone else took it", so Vihar's ledger entry
went in while the charge it came from still read due. Handing on is now only
offered once something has been given, and only what was given reaches the
ledger; what is still owed stays interest.

The one opt-in route from interest into the ledger goes through
`interest.sync_ledger_entry()`, and the row it may correct is identified by the
**trail it writes into the note** (`trail_note`), never by shape. Matching on
person + ledger + currency + date + direction also matched an ordinary loan
handed over on the same day, and the next save overwrote that loan with the
interest figure — the money actually lent simply vanished from the sheet.

**A grouping is a fact about a person, not about a row.** `ledger/people.py`
maps person → parent in the `people` tab, so Chaitu moving out of Vihar's
group is one edit rather than twenty. `group_of()` walks to the top of the
chain and **stops on a cycle** — the sheet is hand-editable, so a loop is a
question of when, not if — and `would_cycle()` refuses one before it is saved.
`compute.by_group()` rolls the totals up; it never changes them.

**Moving money inside a group writes two entries, not one**
(`people.transfer_entries`). When Chaitu takes from what was handed to Vihar,
Vihar is recorded as having returned it and Chaitu as having taken it. A
single "given" row under Chaitu would say more money left the house than
actually did.

### Cleared old debts (`ledger/clearance.py`)

**A cleared old debt is a record, not a transaction.** `ledger/clearance.py`
holds money handed over to clear somebody's old debt — one that predates the
app, or was settled in cash, or was never a ledger row. There is nothing to net
it against, so writing it into `entries` would invent a loan that was never
made, and adding it to any total would move a figure that describes other rows.
It is therefore summed into **nothing**: not the ledger, not spending, not
interest, and `compute.py` does not import it.
`tests/test_clearance.py::test_nothing_else_in_the_app_sums_these_rows` fails
if anything but its own page starts reading it. A row carries two names —
`payer` (who handed it over) and `under` (whose old debt it clears) — and
`by_under()` files them under the second, sorted by name rather than by size,
because the question is "what is filed under Vihar" and not "who is the
largest". The two may be the same person; clearing your own old debt is a
legitimate thing to write down, so it is not refused.

**An edit is not archived, and a deletion is** (`clearance.replace_row` against
`clearance.remove`). An edit keeps the row and changes what it says, so there
is no moment where the record is absent from the sheet — which is the thing the
archive exists to survive. Both re-read the row and confirm it still holds that
record first. `replace_row` writes the **whole** width of `COLUMNS`, not the
cells that changed: a short range leaves the tail of the old row in place, so
clearing a note would not clear it. Unlike the ledger's dialog there is no "add
as a new entry" beside Save — a clearance has no second half to reconcile, so
money that moved twice is two records rather than an edit of one.

**A deletion here is archived first, exactly like the ledger's.** A clearance
is often the only record that the money moved at all — there is no second row
anywhere to reconcile it against — so `clearance.remove` writes
`archive.CLEARANCE` before `delete_rows` and a failed archive stops the
deletion. `archive.rebuild` knows its shape and `archive.restore` puts it back
through `clearance.add`; `views/deleted.py` lists it beside the other two.

**`attachment` is appended last in `COLUMNS`, not slotted in beside
`currency`** where it would read better. A row written before the column
existed is seven cells long, and if the header is ever unreadable
`store.records` falls back to reading by *position* — where an inserted column
would have shifted `source` and `note` one place along and quietly relabelled
them. A column added at the end can only ever be missing, which reads as `""`.
The photo matters here more than elsewhere for the same reason the archive
does: it is often the only proof of a handover that was never a ledger row.

### Answering questions (`ledger/facts.py`)

**The model is asked only what code cannot answer.** `views/assistant.py` runs
`facts.answer()` first; it returns `None` when the question is not one it
recognises, and only then is the endpoint called. What Ravi owes, who owes the
most, how much has gone out in total — all arithmetic, all already in
`compute.py`, so it is exact and instant instead of a second and a half of a
model that can be confidently wrong about a sum.

**There are no embeddings here, and that is deliberate.** Retrieval finds the
relevant part of a corpus too large for the context window; this corpus is a
few dozen rows, roughly 700 tokens against 128,000. A vector store would add a
round trip and then ask the model to add up the rows it got back — the exact
arithmetic this module exists to avoid. Do not add one.

### The assistant (`ledger/assistant.py`)

NVIDIA's OpenAI-compatible endpoint over plain HTTP — no vendor SDK.

- **The model proposes; it never writes.** Output is validated through
  `Entry.from_row` — the same door a sheet row goes through — and a human
  clicks Save. A misread "5,000" as "50,000" must not be able to land.
- It may answer `{"entries": …}`, `{"question": …}` or `{"answer": …}`.
  Answers are grounded in `summarise()`, computed in code — the model is never
  asked to work out a total.
- **Names are canonicalised deterministically** (`canonical()`), not left to
  the prompt: "ravi" becomes "RAVI KUMAR" when exactly one known name extends
  it, and an ambiguous abbreviation is left alone.
- **Currency comes from the user's words** (`currency_hint()`), not the model.
  Every candidate model tested read "gave amma $250" as rupees.
- `_post` converts *every* network failure into `AssistantError` and retries
  transient ones. Nothing network-shaped may escape the module — the view
  catching only `AssistantError` was how a timeout became a red traceback.

`ledger/docs.py` turns an upload into either text (PDF/XLSX/CSV → the text
model, which reads a table far better than a vision model reads a picture of
one) or a right-sized image. Photos within the 10 MB upload limit (`server.maxUploadSize`) are **shrunk, never refused**; larger files never reach the app. Stored attachments keep their own 2 MB cap.

### Streamlit specifics that will bite

- `app.py` is only a router. `st.set_page_config` lives there and nowhere else;
  views call `styles()` instead. Pages are declared via `st.navigation` so each
  gets a real name — Streamlit otherwise names the entry page after its file.
- **Clearing a form needs new widget keys, not a cleared value.** Popping a
  key makes the app forget the value while the browser keeps displaying it.
  `views/add_entry.py` carries a round number in every key (`field()`); saving
  increments it, making the widgets new and therefore blank.
- **Anything interpolated into `unsafe_allow_html` must go through
  `ui.esc()`**, and any URL through `ui.safe_href()` (http/https only). Notes
  are free text and are also written by the model from uploaded documents.
- **`AppTest` follows Streamlit's internals, which move.** In 1.66 it lost
  `session_state.filtered_state`, so tests read state with `key in at.session_state`
  and `at.session_state[key]`. The error for a page link outside the router also
  changed its wording, so `HARNESS_GAP` in `tests/test_pages.py` matches the new one.
  Five tests went red on `main` for these reasons alone.
- **Open an edit dialog with `ui.open_edit()` and key its inputs with `ui.fk()`.**
  Closing a dialog with its X does not rerun the app, so its inputs keep what was
  typed. The next record opened showed that typing wherever the two agreed (an
  empty note, the same date), and Save wrote it into the wrong row. `open_edit`
  starts a new round, so every input is new. `tests/test_edit_dialogs.py` fails
  on an unkeyed input in any of the four dialogs.

### The look (`design.md`, `ledger/styles/`)

**`design.md` is the locked system; read it before changing how anything looks.**
`ledger/styles/` holds `tokens.css`, `base.css` and `ledger.css`, read once at import
and injected by `ui.styles()` through `st.html`, which takes no room on the page when it
holds only a style tag. Streamlit draws its own widgets from `.streamlit/config.toml` and
cannot read a CSS variable, so the colours live in both places, as hex, and
`tests/test_theme.py` fails if they drift. It also fails if a chart series borrows the red
or green of money. Faces were chosen for the rupee: check any replacement has a real `₹`
glyph and equal-width digits, because several popular ones have no `₹` at all.

**The stylesheet addresses `data-testid` and ARIA roles, and they change.** The radios
became `stRadioOption` / `data-selected` somewhere after 1.49, which is why
`requirements.txt` now floors Streamlit at 1.66. Anything unmatched just stops being
styled, with no error, so look at the page after a Streamlit upgrade.

**`stMarkdownContainer` has `margin-bottom: -1rem`.** It cancels the bottom margin of the
paragraph Streamlit expects inside. Markup with no paragraph in it (a heading, a cell of
a row) is then 16px shorter than what it holds, and the next thing lands on top of it:
that was a rule through the descenders of every title. `ledger.css` zeroes it for
headings and rows; a new keyed row container needs the same.

**On a phone Streamlit stacks every column to full width**, so one entry became seven
lines with its amount on the third. Each kind of row is laid out by its column's place
in the row, under the `khata-rows-entry` / `-spend` / `-clear` / `-charge` / `-line` container keys.
Adding or reordering a column in a row means changing that grid as well.

**`ui.ruled_table` replaced `st.dataframe` wherever a person reads a table.** A dataframe
is drawn on a canvas: it cannot take the page's type and scrolls sideways on a phone with
the figures out of sight. The cost is its click-to-sort and CSV button. Every cell goes
through `esc()` inside `table_html`, which is pure and tested.

**To see what demo mode hides, number the rows.** Demo entries have `row=None`, so they
never draw Edit, Delete or a tick box; a screenshot of demo mode says nothing about them.

### Attachments live in the sheet, not Drive

A service account has no Drive storage quota, and sharing a folder with it does
not help — the file would be owned by the account. Google's answer is a Shared
Drive or OAuth delegation, both of which need paid Workspace. This is a wall,
not a bug to route around, so files are base64'd into the `attachments` tab and
capped at 2 MB. `attach.get` reads only column A to find the id, then just the
matching rows: reading the whole tab would pull every stored file to serve one.

## Configuration

Secrets are Streamlit's encrypted store (`.streamlit/secrets.toml` locally,
gitignored). `ledger/ui.py::home_button()` is drawn by the router, so it is on every page
and no page can forget it. It sits **in the strip above the page**, beside the sidebar,
so it can never lie on top of a row while the page scrolls under it. Its z-index matches
Streamlit's opaque header (`999990`), which comes first in the DOM and so paints
underneath, and stays one below the sidebar, which covers it when opened on a phone.
It avoids the right-hand edge because Streamlit Cloud draws its own toolbar there.
Clicking it drops the cached
sheet read and `switch_page`s to the Ledger — fresh figures without reloading
the *page*, which is the distinction that matters, because a browser refresh is
the thing that used to end the session.

`ledger/ui.py::api_key()` searches **every section** for the NVIDIA
key, because a key pasted at the bottom of the box lands inside the last
`[section]` and a top-level lookup misses it.

Without credentials the app runs in demo mode against `ledger/demo.py` and says
so. Demo mode is a supported path, not an error — `store` refuses writes there
rather than pretending.

### Who is signed in (`ledger/auth.py`)

Streamlit's own OIDC login (`st.login` / `st.user`, 1.42+), gated in `app.py`
before `st.navigation` — the router is the only way in, so a page cannot forget
to check. **No passwords are stored anywhere.** A `users` tab was rejected
deliberately: the workbook *is* the database, so hashes would sit where every
shared viewer can read them and anyone who can edit the sheet could add
themselves a row.

```toml
[auth]
redirect_uri = "https://<app>.streamlit.app/oauth2callback"
cookie_secret = "<a long random string>"
client_id = "<from Google Cloud console>"
client_secret = "<from Google Cloud console>"
server_metadata_url = "https://accounts.google.com/.well-known/openid-configuration"
allowed = ["you@gmail.com", "someone@gmail.com"]   # empty list = anyone Google verifies
```

**Absent `[auth]` means the app runs open, exactly as before; present but unusable locks.** A half-filled `[auth]`, a non-table `[auth]`/`[accounts]`, a wrong-case `Enabled` key, or a blank `allowed` (`""`, `[""]`, `{}`) stops the page with a message (`auth._unusable_config`, `allowed_emails` returning None). Only an absent key or an explicit `allowed = []` is unrestricted. `st.user` raises
without that section, so `auth.configured()` is checked first and every helper
answers "nobody" rather than throwing — which is what keeps demo mode and
`tests/test_pages.py` (which run views directly, not through the router)
working untouched.

`auth.current_user()` is called from the write paths, where there may be no
Streamlit runtime at all, so it swallows everything and returns `""`.
Attribution is worth having; it is not worth failing a save for.

**The second way in is `ledger/accounts.py`** — name, email and password in a
`users` tab, behind `[accounts] enabled = true`. `gate()` prefers OIDC when
both are set up. PBKDF2-HMAC-SHA256 at 600,000 iterations, a fresh salt per
user, `hmac.compare_digest` for the comparison, and one message for both
"no such address" and "wrong password" (telling them apart reveals who has an
account). An unknown address still costs a hash so the two answers take the
same time.

**Sign-up proves the address when `[notify]` is set**: the same six-digit code
(`reset_code`, fifteen minutes, five guesses, session state only) is mailed to the
typed address and no row is written until it is right. Without `[notify]` sign-up
is as before, and change notices and the archive's `by` mark a password signer
`(unverified)` (`accounts.attribution`). Mailed codes are limited per address
plus client IP (`accounts.mail_allowed`), with a separate ceiling of
`MAIL_CEILING` per address, so a stranger's repeats do not stop the real holder.

**Forgotten passwords** go through a third tab on the same gate. A six-digit
code is emailed to *the address on the account* — never one typed into the form
— reusing the `[notify]` SMTP settings, so it needs no config of its own. The
code lives in session state and dies with the browser tab; it never reaches the
sheet. Fifteen minutes, five guesses, `compare_digest`. Failed sign-ins earn a growing wait keyed by address **plus client IP** (`st.context.ip_address`, passed into `accounts.authenticate`); with no IP it falls back to the address alone. An unknown address reaches the
same code screen as a real one (with a code nobody holds), a send failure shows a
fixed message, and requests and wrong codes count per normalised address in the
process-wide wait table, so a new browser session does not reset them. With no `[notify]` the
shared `signup_code` is accepted instead, which is weaker (everyone who can
register knows it) but is the difference between a locked-out household and a
sheet edit. With neither, the page says to delete the row from the `users` tab.
`accounts.set_password` re-reads the row and confirms it still holds that
address before writing, the same guard the ledger uses.

**A refresh no longer signs anybody out.** A Streamlit session lives inside one
websocket connection, so reloading the page started an empty one and the gate
concluded nobody was signed in — every single time. A signed token now goes
into a `ledger_session` cookie and `auth._restore()` puts it back before the
gate decides. Three things about it are load-bearing:

- **No secret, no remembering.** `_remember_key()` prefers
  `[accounts].cookie_secret` and otherwise derives one from the service-account
  private key through HMAC with a purpose string — already high-entropy,
  already in the file, never shown to anyone using the app, and not reversible
  into the key Google trusts. With neither, nothing is issued and nothing is
  accepted: an unsigned token is one anybody can forge into "I am you".
- **Streamlit cannot set a cookie**, so the token rides out on a one-line
  script in a `components.html` iframe — `srcdoc`, sandboxed with
  `allow-same-origin`, so it shares the app's origin. It is rendered at
  `height=1`: a component with **no size is never mounted**, so the script
  never runs and the cookie silently never appears. It is also written on the
  run *after* the sign-in, because `st.rerun()` throws away everything the
  current run has drawn — the script included.
- **A sign-out must win over the cookie.** `st.context.cookies` holds what the
  page was *loaded* with, so the token is still readable for the rest of that
  run; `_sign_out` sets the `_RESTORED` latch so `_restore` cannot put it back
  before the browser has been told to drop it.

The token carries an HMAC claim over the account's current password hash
(`claim_for`). `_restore` checks it with one `users` read, for a new session only:
a password change or a removed row ends the remembered sign-in, and a token with
no claim is refused. If the tab cannot be read the person stays signed in, since a
503 must not sign anyone out; a revoked token therefore still works during an outage.

When a saved sign-in is present but refused, `_restore` keeps the reason in
`_WHY` (no key, expired or wrong key, password claim mismatch) and the sign-in
tab says it, never the token. A refresh that signs somebody out then explains
itself instead of looking like the app forgot.

Failed sign-ins (per normalised address) and sign-up words (once) earn a growing
wait in process-wide state (`accounts.authenticate`, `check_signup_word`), checked
before any hash. It is a wait, not a lock, so a stranger cannot lock the owner out.

Its ceiling: the cookie is not `HttpOnly` — it cannot be, since JavaScript is
what sets it — so anything that achieves script execution on the page can read
it. That is why every interpolation still goes through `ui.esc()`.

**Being signed in is a fact about the session, never a question for the sheet.**
`auth.signed_in_email()` reads session state and nothing else. Re-reading the
`users` tab on every rerun to answer it put a network call in front of every
page render, and `accounts.load` answers a 503 with "no accounts" — so a random
Google failure meant `find` returned None and the person was thrown back to the
sign-in form mid-action. Confirming a delete was the reliable way to trigger it:
archive, delete and notify all go out, and this was the very next read. The
display name is stored beside the address at sign-in for the same reason.
Nothing is trusted that was not already trusted — only a verified sign-in sets
that key — and the cost is that removing somebody from the sheet does not end a
session they already hold in an open tab (a remembered sign-in is checked once, in `_restore`). `tests/test_auth_gate.py` fails if a sheet read
creeps back in.

**The gate is the whole screen while it is up** (`auth._auth_chrome`). It hides
the sidebar, because `st.stop()` runs *before* `st.navigation` and Streamlit
therefore leaves the previous run's page list on screen — somebody who had just
signed out was still being shown Ledger, Add entry, Interest and the rest beside
the login form. Signing out lands on its own "you are signed out" screen with
one way back, rather than dumping somebody onto the form they were just told to
fill in.

It is **one card, and `.block-container` is the card** — everything Streamlit
renders on this screen lands inside it, so a border drawn around only the form
left the tabs floating above an unrelated rectangle. The phone is the case that
breaks: the card is `min(25rem, calc(100vw - 2rem))` (against the *viewport* —
`100%` of a full-bleed parent is a card flush to both edges), the type is
`clamp()`ed, buttons are full width and 46px tall, and the tab labels are short
("Sign in / Create account / Forgot?") because the long ones ran off a 320px
screen and a tab scrolled out of sight is the forgotten-password route nobody
finds. `.stMain` centres with `align-items: safe center`, so a form taller than
the screen scrolls from its top instead of having it cut off. Streamlit's own
widgets are addressed by `data-testid` and ARIA role, never by the generated
`st-emotion-cache-*` classes, which change between releases.

**Its ceiling is structural and is not fixable here:** the hashes sit in the
workbook, so anyone who can *edit* the sheet can add a user row or paste over a
hash and sign in as somebody else. Sheet access is administrator access. That
is why OIDC is preferred, and why the module says so at the top rather than
leaving it to be discovered.

### Change emails (`ledger/notify.py`)

Every write to `entries` and `interest` emails a note saying what changed.
**Off unless `[notify]` names both a recipient and a password** — that absence
is what keeps the whole test suite and every demo run off the network, so do
not give `settings()` a default that is truthy.

```toml
[notify]
to = "you@example.com"
password = "abcd efgh ijkl mnop"   # a Gmail App Password, not the account one
# user/host/port default to `to`, smtp.gmail.com, 587
```

Three rules hold it together:

- **A failed notice never fails a save.** The row is already in the sheet;
  raising afterwards would show somebody an error about money they successfully
  recorded. `store._announce` / `interest._announce` swallow everything, and
  `notify._send` cannot raise.
- **It sends on a background thread.** Gmail's handshake is 1–3 seconds and Add
  Entry is built for typing, saving and typing the next.
- **Every write to the workbook is announced** — ledger, interest, spending,
  grouping, account created, password changed, and a restore from the archive.
  Fourteen paths; it was six until an audit found the gap, and the two that
  matter most were the account ones, because those grant access rather than
  record money. `accounts` passes `redact=("password_hash",)`: a hash in an
  inbox is a hash somebody can work on offline at their leisure.
- **It names the signer when there is one**, from `auth.current_user()`, and
  says nothing at all when there is not — it never guesses.
  `ui._notify_health` surfaces a failed send, because a notifier that has gone
  quiet is indistinguishable from nothing having changed.

A service account cannot send as you — the Gmail API needs domain-wide
delegation, Workspace-only, the same wall as Drive in `attach.py`. Plain SMTP
with an app password is the one route a personal account has.

**`notify.changed` also feeds the History page** (`history.log`), before it decides
whether to email, so a change is logged even with no `[notify]`. The log is written
on a background thread and never fails a save; `tests/conftest.py` turns it off in
the suite so it cannot race a fake sheet. Undo is a new write through the normal
functions, found by the record's cells, and refuses when the record changed since;
undoing a deletion restores from the archive so the Deleted page cannot do it twice.

Note `set_for_month` writes twice on the hand-it-on path, so that action sends
two notices. Both are true; the second reads `moved_to: — → Vihar`.

## Known state

- The deployed app is **private**: an anonymous request to
  `family-financialledger.streamlit.app` is redirected to
  `share.streamlit.io/-/auth/app`, so viewers must sign in. A second deployment,
  `saijagannadh-personal-ledger.streamlit.app`, answered "no access or does not
  exist" to the owner's Streamlit account on 2026-11-05.
  Authorisation *inside* the app now exists too, but only when `[auth]` is
  configured — see below. Without it the app is still open to anyone who can
  open it, and Streamlit's sharing list is the only gate.
- The **Invested instead** page is off the router: `views/invested.py` and
  `ledger/invest.py` still work and are still tested, but nothing links to the
  page. Put its `st.Page` line back in `app.py` to bring it back.
- `store.upload_attachment` (the Drive multipart POST) has **no callers**.
  Attachments go into the `attachments` tab instead, for the reason above; the
  function is the record of a route that does not work on a personal account.
- `ledger/settle.py` has no caller since the Ledger page's "Mark settled" button was
  removed at the owner's request; it is still tested and self-checked.
- `people.transfer_entries` has no caller either — the rule it encodes is
  right, but no page offers a move-money-inside-a-group action yet.
- PDF exports print `INR`/`USD` rather than `₹` — fpdf's core fonts are
  latin-1 and the glyph raises.
- **The weekly interest email** is `ledger/weekly.py`, run by
  `.github/workflows/weekly-interest.yml` every other Monday at 10:00 IST (it runs
  weekly and `weekly.due_week` skips alternate weeks; GitHub often starts a
  scheduled run hours late), because
  Streamlit Cloud cannot run anything on a schedule. It reads the GitHub secrets
  `LEDGER_SECRETS_TOML` (the app's secrets file) and `WEEKLY_EXTRA_TO`, uses
  `interest.still_due` so it matches the page, and refuses to send "nothing due"
  when the tab could not be read. Its log never names a person or an amount.
  `views/weekly_email.py` previews it and starts the job through GitHub's API with
  the app's `[github] token`. Without a token the page only previews.
- NVIDIA's endpoint has no speech-to-text, so there is no voice input.
- Sheets turns number-shaped text into a number before storing it, so a note of
  `+919876543210`, `007` or `2.50` reads back as `919876543210`, `7` or `2.5`. Checked on
  the real sheet; the row guard still accepts all three.
- The repo is public and indexed at
  [deepwiki.com/SaiSatyaJagannadh/FInancial_Ledger](https://deepwiki.com/SaiSatyaJagannadh/FInancial_Ledger),
  which regenerates from `README.md` and this file on a push. A stale claim in
  either becomes a stale claim in a public wiki, so correct them in the same
  commit as the behaviour they describe.
