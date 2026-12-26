# Study session prep

Checklist for usability-study session days on the Azure deployment (the **test** environment). Claude can run every command here except "Once", step 1, which copies the password: run that one yourself.

- The seed: `backend_api_server/scripts/seed.py`, the only seed, for both the local and the test environment. Its header lists the posts, their ages and the accounts. Every seeded post, the T8 sentences and the T8 files are written mostly in Igbo or Yoruba (author, 2026-12-06).
- VM setup and operations: [deploy-backend-azure-vm-and-connect-vercel-frontend.md](deploy-backend-azure-vm-and-connect-vercel-frontend.md)

## Fixed values

| Item | Value |
|---|---|
| Dashboard | https://hateguard.vercel.app |
| API | https://hateguard-d7bcc6.mexicocentral.cloudapp.azure.com |
| Organizations | 1 HateGuard Study Forum (study); 2 Lagos Community Media (playground, platform admin only) |
| Accounts | `user1@test.com`: every participant (org 1 only). The platform admin: the email in `PLATFORM_ADMIN_EMAILS` (all organizations). Password for both: `SEED_PASSWORD`. Both values are in `.env` only, never in the repository. |
| Model set | Original. Never switch to Merged during the study: the seed posts were checked against Original only. |
| VM start command | `backend_api_server/azure-deployment/start_vm.txt` (gitignored) |
| VM auto-deallocation | Every night at 05:00 UTC: 01:00 Halifax in winter, 02:00 in summer |
| Backups | On the VM in `/opt/hateguard/backups/`; on the Mac in `~/hateguard-backups/` |

Shell helper on the Mac. Paste it once per terminal; the commands below use it.

```bash
vm() { ssh -i ~/.ssh/hateguard_azure -o IdentitiesOnly=yes azureuser@hateguard-d7bcc6.mexicocentral.cloudapp.azure.com "$@"; }
```

## Once, after the final redeploy

1. **Point the VM's `.env` at the test environment (run this yourself, from `thesis_hasoc/`).** It removes the old admin lines, then copies `PLATFORM_ADMIN_EMAILS`, `API_KEY_ADMIN_EMAILS` and `SEED_PASSWORD` from your local `.env` to the VM's, without showing them, and adds `HATEGUARD_ENV=test`:

   ```bash
   vm "cd / && sudo -u hateguard sed -i -e '/^HATEGUARD_ENV=/d' -e '/^PLATFORM_ADMIN_EMAILS=/d' -e '/^API_KEY_ADMIN_EMAILS=/d' -e '/^INVITE_ADMIN_EMAILS=/d' -e '/^SEED_PASSWORD=/d' /opt/hateguard/app/backend_api_server/.env"
   { echo HATEGUARD_ENV=test; grep -E '^(PLATFORM_ADMIN_EMAILS|API_KEY_ADMIN_EMAILS|SEED_PASSWORD)=' backend_api_server/.env; } | vm "cd / && sudo -u hateguard tee -a /opt/hateguard/app/backend_api_server/.env > /dev/null"
   vm "sudo systemctl restart hateguard-api"
   ```

2. **Back up the database and run the seed** (session-day steps 3a and 3b). The first run on the VM computes 56 explanations, which takes about 10–20 minutes; later runs reuse them.
3. **Check the answers once:** sign in as `user1@test.com` (only HateGuard Study Forum is visible) and as the platform admin (both organizations). On Classify Posts, run both T8 sentences and both T8 files: Igbo Hate 99%, Yoruba Hate 98%, 2 Hate per file.

## Session day

**One command before each participant (author, 2026-12-25):** `./prepare_session.sh` from `thesis_hasoc/`. It runs steps 1–3 below and every check: it starts the VM if it is off, checks `/health`, backs up the database (VM and `~/hateguard-backups/`, integrity checked), runs the seed and checks all its expected lines (log in `~/hateguard-backups/seed-*.log`), checks the dashboard, and prints READY with the two T3 dates. It stops with "NOT READY: …" at the first failure; then use the steps below and "If something fails". If the Azure sign-in has expired, it prints the `az login` command to run first.

**Switching the VM off and on by hand (author, 2026-12-25):** `./vm.sh off` after the last session of the day (deallocates; compute billing stops), `./vm.sh on` to start it without reseeding (e.g., for screenshots), `./vm.sh status` to check. `prepare_session.sh` starts it anyway. The 05:00 UTC auto-shutdown stays on as a safety net.

1. **Start the VM** with the command in `start_vm.txt`.
2. **Check the API.** About 2 minutes after the start, run:

   ```bash
   curl -s https://hateguard-d7bcc6.mexicocentral.cloudapp.azure.com/health
   ```

   The response must show `"status":"ok"`, `"model_set":"original"`, `"use_openai_moderation":false` and `"temperatures"` of about `1.64` for `igbo` and `2.27` for `yoruba`.

3. **Before each participant**, run steps a and b, between 10:00 and 19:00 Halifax time on the session day.

   a. **Back up the database.** The seed deletes the previous participant's flags, relabels and T8 uploads, so back up first.

   ```bash
   NAME=backup-$(date -u +%Y%m%d-%H%M).db
   vm "cd / && sudo -u hateguard /opt/hateguard/venv/bin/python -c 'import sqlite3; sqlite3.connect(\"/opt/hateguard/data/dashboard.db\").backup(sqlite3.connect(\"/opt/hateguard/backups/$NAME\"))'"
   vm "sudo cat /opt/hateguard/backups/$NAME" > ~/hateguard-backups/$NAME
   python3 -c "import sqlite3, sys; print(sqlite3.connect(sys.argv[1]).execute('pragma integrity_check').fetchone())" ~/hateguard-backups/$NAME
   ```

   The last command must print `('ok',)`.

   b. **Run the seed.** The same command for every participant, in either language:

   ```bash
   vm "cd / && sudo -u hateguard -H bash -c 'cd /opt/hateguard/app/backend_api_server && /opt/hateguard/venv/bin/python scripts/seed.py'"
   ```

   It takes about 1 minute once the explanations are cached. Its output must include:
   - `Environment: test; database: SQLite /opt/hateguard/data/dashboard.db`
   - `igbo: revision 21390bab, temperature 1.6416` and `yoruba: revision bd3f382f, temperature 2.2699`
   - `All 12 study posts match their labels and P(Hate) bounds.`
   - `org 1: HateGuard Study Forum, user1@test.com, 12 posts`
   - `org 2: Lagos Community Media, the platform admin, 20 posts`
   - `All explanations are cached. Seed complete.`

   The seed also rebuilds the accounts, so everyone, including you, signs in again afterwards.

4. **Give each participant a fresh private browser window.** A normal window remembers the last range tab and the Custom dates (localStorage key `hateguard-volume-selection`).

## Answer key (per language, right after the seed)

Read the final answer from the dashboard at task time.

| Range tab | Normal | Abuse | Hate | Total |
|---|---|---|---|---|
| 24h | 0 | 0 | 1 | 1 |
| 7d | 1 | 0 | 1 | 2 |
| 1m | 2 | 1 | 2 | 5 |
| 3m | 2 | 2 | 2 | 6 |
| All | 2 | 2 | 2 | 6 |
| Custom (opens on the last 7 days) | 1 | 0 | 1 | 2 |

- **T2:** (a) 1 Hate post in the last 7 days, out of 2 posts. (b) The busiest day in the last month is 9 days ago, with 2 posts; every other day has 1.
- **T3:** every Hate post has P(Hate) ≥ 0.92 and every other post ≤ 0.05, so the count is the number of Hate posts in the range. The Hate posts are 3 hours and 9 days old. With the protocol's range (14 to 2 days before the session) the answer is 1.
- **Post IDs:** the seed restarts the ids, so the study posts are always `pred_1`–`pred_12`. [POST-A] (T4) is Igbo `pred_7`, Yoruba `pred_8`; [POST-B] (T5 and T6) is Igbo `pred_11`, Yoruba `pred_12`.
- **T4:** Igbo `pred_7` shows Hate 1.2%, Yoruba `pred_8` 3.2%. P(Hate) of each study post: Igbo `dev_igbo_00479` 0.992, `test_igbo_00601` 0.992 (Hate); `test_igbo_00334` 0.005, `test_igbo_00308` 0.008 (Normal); `test_igbo_00540` 0.012, `test_igbo_00221` 0.016 (Abuse). Yoruba `train_yoruba_01918` 0.979, `test_yoruba_00042` 0.923 (Hate); `test_yoruba_00061` 0.028, `test_yoruba_00325` 0.033 (Normal); `test_yoruba_00427` 0.032, `test_yoruba_00409` 0.032 (Abuse).
- **T6:** every Abuse and Hate study post shows at least one cultural context note.
- **T7:** (c) rose, by about 98 points in Igbo and 95 in Yoruba: the drift view compares today (the 3-hour Hate post) with the oldest day in the window (the 27-day Normal post). Calculated from the seed's probabilities on 2026-12-06, after the posts were replaced; confirm on screen after the next local seed.
- **T8:** Igbo Hate 99%, Yoruba Hate 98% (both "Very sure"); 2 Hate posts in each T8 file.
- **Alerts:** none at the start of a session (no Hate post is newer than an hour). T8 creates new ones; no task uses them.

## After the last session of the day

1. Back up the database (step 3a).
2. Deallocate the VM, or let the 05:00 UTC timer do it. Use the `start_vm.txt` command with `deallocate` instead of `start`. Never use `az vm stop`: a stopped VM is still billed.

## Rules

- `scripts/seed.py` is the only seed. It deletes all accounts, organizations and posts, so back up first.
- Survey, questionnaire and interview answers stay in Canada. Never put them on the VM, on Vercel or in any non-Canadian service.
- OpenAI Moderation stays off. `/health` must show `"use_openai_moderation":false`.

## If something fails

| Symptom | Action |
|---|---|
| `/health` doesn't answer 3 minutes after the start | `vm "sudo systemctl restart hateguard-api"`, wait 1 minute, check again. For logs: `vm "sudo journalctl -u hateguard-api -n 50 --no-pager"` |
| Seed prints `set HATEGUARD_ENV` | The VM's `.env` lacks `HATEGUARD_ENV=test`: run "Once", step 1. |
| Seed prints `would be ... admin`, `PLATFORM_ADMIN_EMAILS` or `SEED_PASSWORD` | The VM's `.env` lines are missing or changed: run "Once", step 1. |
| Seed prints `no longer match the seed` | Nothing was written. Check the model revisions and calibration on `/health`. |
| A study post's explanation takes over 25 s | Run the seed again. It recomputes any missing explanation. |
