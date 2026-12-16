<div align="center">

# 💸 Personal Ledger — Who Owes Me What

### Track money lent to and repaid by family & friends — rupees and dollars kept separate, Google Sheets as the store, an AI assistant to log entries.

[![Live Demo](https://img.shields.io/badge/▶_Live_Demo-Try_it_now-FF4B4B?style=for-the-badge&logo=streamlit&logoColor=white)](https://family-financialledger.streamlit.app/)

![Python](https://img.shields.io/badge/Python-3776AB?style=flat-square&logo=python&logoColor=white)
![Streamlit](https://img.shields.io/badge/Streamlit-FF4B4B?style=flat-square&logo=streamlit&logoColor=white)
![Google Sheets](https://img.shields.io/badge/Google_Sheets-34A853?style=flat-square&logo=googlesheets&logoColor=white)
![Google OAuth](https://img.shields.io/badge/Google_OAuth-4285F4?style=flat-square&logo=google&logoColor=white)
![pytest](https://img.shields.io/badge/pytest-0A9EDC?style=flat-square&logo=pytest&logoColor=white)

**👉 [family-financialledger.streamlit.app](https://family-financialledger.streamlit.app/)**

</div>

---

A ledger for money lent to and repaid by people you know — family, friends. It
answers one question: **who owes me what.**

Streamlit app, Google Sheet as the store, with **rupees and dollars in separate tabs**.

![demo mode](https://img.shields.io/badge/no%20setup-runs%20in%20demo%20mode-blue)

## Run it

```bash
python3 -m venv .venv && .venv/bin/pip install -r requirements.txt
.venv/bin/streamlit run app.py
```

That is the whole setup. With no credentials it opens in **demo mode** against
sample data and says so — that is how you look at it before deciding whether to
connect a sheet. `requirements.txt` floors Streamlit at 1.66, because the
stylesheet targets that version's widget markup.

## Connect your own sheet

1. Create a Google Cloud **service account** and download its JSON key.
2. `cp .streamlit/secrets.toml.example .streamlit/secrets.toml` and paste the
   JSON fields in, plus your sheet's URL.
3. **Share the sheet with the service account's `client_email`** — this is the
   step people miss; without it the app sees a permission error and falls back
   to demo data.

The sheet needs one header row:

```
date | person | ledger | direction | amount | currency | note | attachment | source
```

An empty sheet gets that header written the first time you save. `attachment`
and `source` are filled in by the app — where an uploaded file lives, and
whether the row was typed, dictated to the assistant, or read out of a
document.

## Two currencies, never mixed

The dashboard has a tab for **🇮🇳 Indian Rupees** and one for **🇺🇸 US Dollars**.
Each is a complete, independent view: its own totals, its own people filter, its
own chart.

They are never added together. ₹40,000 plus $1,000 is not a number without an
exchange rate that changes every day, so the app declines to invent one —
`totals()` raises on a mixed list rather than printing something plausible and
wrong.

Currency is part of a ledger's identity. Lending your brother rupees at home and
dollars abroad is two arrangements, tracked separately, even if you give them the
same name.

## The model

- A **ledger** is one running arrangement with one person — a bike loan, a rent
  float. A person can have several; they are tracked separately and summed
  together.
- An **entry** is one movement: `given` (money out to them) or `received`
  (money back).
- **Net owed = given − received.** Positive means they owe you, negative means
  you owe them, and it is allowed to go negative because that is a real state.
- Each entry carries its **currency**. A sheet written before currency existed
  reads as rupees, so nothing breaks when you add the column.
- A ledger is **open** while its net is non-zero. Pay it off and it stops being
  counted, with no status column to maintain.

Amounts are always positive; `direction` carries the sign. A negative amount is
rejected rather than quietly double-negating into a repayment.

## Money

Everything internal is **integer minor units** (paise, cents). Floats never touch a total, including
at the sheet boundary — `0.1 + 0.2` is not `0.3` in binary floating point, and a
ledger that drifts is worthless.

Rupees use Indian grouping — **₹6,76,800.00**, not ₹676,800.00. Dollars use the
Western convention, **$676,800.00**. Each tab formats with its own.

## Reading a messy sheet

Real sheets are filled in by hand, so reads tolerate:

- header case and stray spaces (`  Date `, `PERSON`)
- several date formats (`2026-01-24`, `24/01/2026`, `24 Jan 2026`)
- the words people actually type for direction — `gave`, `got`, `repaid`, `lent`
- blank spacer rows
- amounts written `1,200`, `₹1200`, `Rs 1200`, `$600`
- currency written `INR`, `usd`, `₹`, `$`, `Rs` — or left blank, meaning rupees

A row that still cannot be read is reported **by row number** rather than taking
the rest of the sheet down with it.

Google answers a perfectly good request with `503 Service Unavailable` often
enough to matter, so every call is retried — four attempts inside four seconds,
and never on a 4xx, which will not pass on the fourth try either. A dropped
connection is retried only for a read: the reply to a lost write may already
have been applied, and sending it again would append the same entry twice.

If the sheet is still unreachable after that, the app says so and shows
**nothing**. It does not fall back to sample data — figures under a heading
that says "your ledger" would carry other people's names and other people's
amounts, and there is no way to read that screen which is true.

## The pages

| Page | What it is for |
|---|---|
| **Ledger** | Totals, per-person balances, a pie of who the money went to, and the entries themselves: filter by direction, month and attachment, sort by date or amount, and download exactly those rows as Excel or PDF. Filter the page by period, people and balance; the interest line follows the people chosen |
| **Add entry** | The form. Clears itself after a save, ready for the next one |
| **Edit entries** | Find a row by person, ledger, year or free text, then change or remove it |
| Anywhere entries are listed | Tick several rows and delete them in one confirmed step. The confirmation lists every one by name and figure, and each is archived to **Deleted** before it goes |
| **Assistant** | Say what happened, or upload a statement, and approve what it drafts |
| **Interest** | What each person owes in interest, kept out of the ledger totals. Copy a whole month forward rather than retyping it |
| **Spending** / **Add spending** | General expenses, deliberately kept out of the lending totals |
| **Debt clearance** | Money handed over to clear somebody's old debt, filed under the name it was given under, with a photo of the receipt if you have one. Filter by either name, year or free text; edit or delete any row, and a deleted one goes to **Deleted** like everything else. A record only — it is added to no total anywhere |
| **History** | Every change, by day and month, with who made it and an Undo for each |
| **Deleted** | Every removed row — ledger, interest or debt clearance — with what it said and when it went, and a way to put it back |
| **Download** | Excel, PDF, or a summary to send by WhatsApp or email |

## The look

The app is drawn as a ruled ledger page in two inks: blue-black for the
interface, with red and green kept only for which way money moved. Tables are
ruled HTML rather than `st.dataframe`, so they use the page's type and fit a
phone, where each row stays one compact line instead of stacking into seven.
`design.md` is the locked system and `ledger/styles/` holds the CSS.
`tests/test_theme.py` fails if the colours in `.streamlit/config.toml` drift
from it.

## Optional, and off until configured

Each of these is absent-means-off, so the app runs without any of them exactly
as it did before they existed. A section that is present but half-filled stops
the app with a message rather than running it open. All go in `.streamlit/secrets.toml` —
`.streamlit/secrets.toml.example` carries the shape and the URLs to generate
each credential.

| Add | And you get |
|---|---|
| `[notify]` | An email whenever anything is added, edited or deleted, naming which fields changed and what they changed from and to. Needs a Gmail App Password |
| `[auth]` | Google sign-in. Stores no password anywhere; the app only checks the address against your `allowed` list |
| `[accounts] cookie_secret` | Optional. Signs the cookie that keeps you signed in across a refresh. Without it one is derived from the service-account key, so this only needs setting if you want to invalidate every session at will — changing it signs everybody out |
| `[accounts] enabled = true` | Name/password accounts in a `users` tab instead, with sign-up and a reset. Weaker than `[auth]` — the hashes live in the workbook, so anyone who can *edit* the sheet is effectively an administrator. With `[notify]` set, sign-up emails a six-digit code to the typed address and writes no account until it is entered; without it, notices mark the signer *(unverified)* |
| `NVIDIA_API_KEY` | The Assistant page |

Verify the email setup without showing anybody the password:

```bash
.venv/bin/python -m ledger.notify --test
```

## Weekly interest email

Every other Monday at 10:00 IST, GitHub Actions emails the interest still due, the
same figures as the Interest page, to the `[notify]` address and one more.
Streamlit Cloud cannot run anything on a schedule, so this runs on GitHub
instead. Add two secrets under the repo's **Settings → Secrets and variables →
Actions**:

| Secret | Value |
|---|---|
| `LEDGER_SECRETS_TOML` | The app's whole secrets file, including `[notify]` with `to` and `password` |
| `WEEKLY_EXTRA_TO` | The second address (optional) |

Test it from **Actions → Weekly interest email → Run workflow**, or from the
app's **Weekly email** page, which also shows what the email will say and the
last few runs. The page needs a `[github]` section in the app's secrets with a
`token` that can run Actions on this repository. The log says only whether it
was sent.

## Security

A security audit in November 2026 led to these fixes, tested in
`tests/test_security_fixes.py`:

- Text starting `=`, `+`, `-` or `@` is written to the sheet as text, so a note
  cannot become a formula. This was checked on a real sheet.
- Markdown in notes and model answers is shown as plain text, so it cannot load
  an outside image.
- Failed sign-ins and emailed codes earn a growing wait per address and client
  IP. It is a wait, not a lock, so a stranger cannot lock the owner out.
- A remembered sign-in ends when the password changes or the account row is
  removed.
- Uploads are capped at 10 MB. Photos are shrunk, and a stored attachment stays
  under 2 MB.

One known limit: Sheets turns number-shaped text into a number, so a note of
`007` reads back as `7`, `2.50` as `2.5`, and `+91…` loses its plus.

## Layout

```
app.py            router only — st.set_page_config lives here and nowhere else
views/            one file per page, listed above
ledger/
  money.py        paise <-> ₹, Indian grouping, lakh/crore
  models.py       Entry, validation, direction
  compute.py      every aggregate the UI shows
  store.py        the entries tab: read, append, edit, delete, retries
  spend.py        the transactions tab
  attach.py       the attachments tab — files, base64, across cells
  assistant.py    NVIDIA endpoint; drafts entries, never writes them
  docs.py         an upload turned into text or a right-sized image
  invest.py       compounding — the "Invested instead" page it feeds is off the router
  interest.py     the interest tab, never summed into the ledger
  clearance.py    the clearances tab: old debts cleared, summed into nothing
  people.py       the people tab: who rolls up under whom
  facts.py        answers the arithmetic questions in code, before the model
  archive.py      the deleted tab: what was removed, and restoring it
  auth.py         the sign-in gate — Google OIDC, or name/password
  accounts.py     the users tab: registration, hashing, password reset
  notify.py       emails what changed, to whom, whenever the sheet is written
  settle.py       clearing a balance to zero
  export.py       xlsx, PDF, shareable summary
  demo.py         deterministic sample data
  ui.py           shared Streamlit pieces
  styles/         tokens.css, base.css, ledger.css: the look
design.md         the locked visual system
```

`compute.py` holds all the arithmetic; the UI formats but never sums, so the
tests cover exactly what is on screen. `invest.py` and `settle.py` follow the
same rule.

## Where things are stored

One Google Sheets workbook is the whole database — no SQL:

| Tab | Holds |
|---|---|
| `entries` | The lending ledger |
| `transactions` | General spending, never summed into the ledger |
| `clearances` | Old debts cleared between people, summed into nothing |
| `attachments` | Uploaded files, base64 across cells |
| `interest` | Monthly interest charges, never summed into the ledger |
| `people` | Who rolls up under whom |
| `deleted` | Every removed row, and how to put it back |
| `users` | Name/password accounts, when `[accounts]` is on |

Attachments live in the sheet rather than Drive because a service account has
no Drive storage quota of its own, and sharing a folder with it does not help —
the file would be owned by the account. Google's answer is a Shared Drive or
OAuth delegation, both of which need paid Workspace. That is a wall, not a
missing setting.

## Tests

```bash
.venv/bin/python -m pytest
```

912 tests, run by CI on every pull request and every push to `main`. They
cover the security fixes, every page rendered through Streamlit's `AppTest`,
the theme colours, round trips per operation, money parsing and Indian
formatting, entry validation, the
aggregates, filter consistency, messy-sheet tolerance, HTML escaping, the
retry and its idempotency guard, compounding and settlement arithmetic, and an
end-to-end load → append → reload over an in-memory sheet — plus the currency
split: a dollar entry never moves a rupee total, and a mixed total raises.

Fifteen modules also carry a `demo()` self-check for the behaviour that is
awkward to unit-test — file round-trips, compounding, JSON parsing:

```bash
.venv/bin/python -m ledger.invest
```

---

<div align="center">

**Built by [Sai Satya Jagannadh Doddipatla (DJ)](https://saisatyajagannadh.github.io/PersonalPortfolio/)** · ⭐ Star the repo if it helped

</div>
