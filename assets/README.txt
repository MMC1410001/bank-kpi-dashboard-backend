Server-side asset directory.

REQUIRED FILE
-------------
    ipro_Incentive Structure.pdf

Committed to this repo, so a `git pull` is all a deployment needs.

The name must stay EXACTLY that - the space, and the capital I and S, all
matter. app/routers/structure.py compares it character-for-character and
serves nothing on a mismatch, because the client's ESS app keys its download
restriction on that precise name. Serving a differently-named file would
silently defeat it.

PUBLISHING A NEW VERSION
------------------------
Replace the file keeping the same name, then commit. No restart needed - it is
read per request.

SYMPTOM IF MISSING OR RENAMED
-----------------------------
    GET /api/incentive-structure/file  ->  503
    dashboard shows "Document is not available right now."
    backend log: WARNING '<name>' not found in <dir>, present=[...]

The WARNING lists the PDFs it did find, which distinguishes a rename from an
absence.

NOTE
----
This is internal ACMEBANK material and is tracked only because the repository is
PRIVATE. Other PDFs remain gitignored; the exception in .gitignore names this
one file. If the repo is ever made public, or the document becomes
environment-specific, remove the exception and copy the file per environment
instead.
