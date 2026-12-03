# Final submission checklist

Use this after the AI-assisted build is finished. Section 6 must be completed by the candidate alone.

1. **Final verification**

   ```bash
   ./verify.sh
   ```

   Expected final line: `PASSED: all 75 checks across A1-A7`.

2. **Confirm the AI tool list**

   Check `ai/completeness-declaration.md`. If any AI tool other than Claude Code was used, export that session into `ai/sessions/`, add a row to `ai/session-index.csv`, and update the declaration. Do not omit a tool because its export is inconvenient.

3. **Stop the running app** (Ctrl-C in the terminal running `./start.sh`).

4. **Refresh the native AI export after the session ends**

   ```bash
   python3 -I scripts/export_ai_session.py
   git add ai/sessions ai/session-index.csv
   git commit -m "chore: refresh AI session export"
   ```

5. **Complete Section 6 without AI**

   Open the assessment PDF, answer all three questions in `written-answers.md` in your own words, and do not ask an AI to draft, outline, translate, rephrase, or proofread them.

   ```bash
   git add written-answers.md
   git commit -m "docs: complete Section 6 written answers"
   ```

6. **Push the final history**

   ```bash
   git push origin main
   git rev-parse HEAD
   ```

   Copy the final commit SHA printed by `git rev-parse HEAD`.

7. **Send the submission**

   Email the repository URL <https://github.com/wsn18381187/InterviewProject> and the final commit SHA to `michael.wang@teohcapital.com`.

## Pre-submission sanity checks

- [ ] `./start.sh` works from a clean clone and serves the app on port 3000.
- [ ] `./verify.sh` passes all 75 checks.
- [ ] README explains A1–A7 reproduction, actor headers, 100,000-row generation, and known defects.
- [ ] `ai/sessions/` contains the complete native JSONL export(s).
- [ ] `ai/session-index.csv` has one row per AI session and lists related commits.
- [ ] `ai/decision-log.md` has at least three material decisions, including one accepted AI suggestion and one rejected/corrected suggestion.
- [ ] `ai/completeness-declaration.md` lists every AI tool and has no unresolved placeholders.
- [ ] `written-answers.md` is complete and was written without AI.
- [ ] Credentials and private third-party data are absent from the repository and exports.
