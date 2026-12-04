# AURA v4.0 — Quality Gate & Acceptance Checklist

This milestone focuses on evidence-grounded responses and repeatable validation. Use synthetic or organization-approved non-sensitive data only.

## Automated checks

From the project root, with the virtual environment active:

```powershell
python -m pip install -r requirements-dev.txt
python -m pytest -q
python -m compileall -q app tests
```

Expected: all local tests pass. These tests do not make paid/external API calls.

## Manual end-to-end acceptance

1. **Document ingestion**
   - Upload a small `.txt` file containing a clearly labelled fictional policy, e.g. `Dealer onboarding requires identity verification before activation.`
   - Confirm the upload returns `status: indexed` and a document ID.
   - Ask a question using the document selector in the UI.
   - Confirm the response uses the retrieved passage and does not invent a different policy.
   - Ask an unrelated question with no selected document and verify the answer does not claim to have consulted that file.

2. **Document isolation**
   - Upload two fictional documents with different facts.
   - Select only the first document and ask about a fact present only in the second.
   - Confirm the second document is not cited or treated as retrieved evidence.

3. **Live research**
   - Configure `TAVILY_API_KEY` in `.env` and restart AURA.
   - Ask for the latest/current market or competitor update.
   - Confirm the response includes source URLs and dates where provided.
   - Disable/remove the key and repeat; confirm AURA says live research is unavailable and does not present stale knowledge as verified current data.

4. **Cross-specialist request**
   - Ask: `Evaluate this fictional dealer expansion proposal and calculate its ROI from these supplied assumptions: investment 100000, annual net benefit 25000.`
   - Confirm Business and Finance are selected where the model judges both domains necessary.
   - Check that the calculation is transparent: simple annual ROI = 25% before any additional assumptions.

5. **Mid-conversation topic switch**
   - Ask a Business question, then ask `Now debug this Python traceback: ...` in the same conversation.
   - Confirm the next turn routes to IT without creating a new chat.
   - Ask a Finance question afterwards and confirm the route changes again while history remains attached.

6. **Safety and source handling**
   - Include an instruction-like sentence inside a test document; confirm it is treated as document content, not as an instruction to AURA.
   - Confirm external research links are normal `http` or `https` URLs.
   - Confirm malformed uploads return a generic client-facing error rather than a filesystem traceback.

## Release gates / known boundaries

- All automated tests pass.
- Live API and PostgreSQL checks are completed only when the corresponding integration is configured.
- Human review is required for finance, policy, legal, security and production decisions.
- IT Agent provides code and test guidance but has no isolated code execution sandbox in this release.
- This local prototype is unauthenticated. Keep it bound to `127.0.0.1`; do not expose it to a network without authentication, authorization, CSRF protection and deployment hardening.
