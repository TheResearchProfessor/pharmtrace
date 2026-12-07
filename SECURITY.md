# Security

## Reporting a vulnerability

Report privately through GitHub's **Security → Report a vulnerability** form on
this repository, which opens a private advisory. Please do not open a public
issue for anything exploitable.

Include what you did, what happened, and what you expected. A proof of concept
against a local checkout is ideal. Expect an acknowledgement within a week; this
is research software maintained by a small number of people, not a product with
an on-call rotation, and saying so plainly is more useful than promising a
response time that will not be met.

Only the latest released version receives fixes.

## Threat model

PharmTrace is a library and command-line tool that reads from public scientific
databases. It stores no credentials of its own, has no user accounts, and
writes only to a working directory you name. The realistic risks are therefore
about **inputs you did not author** and **services you do not control**.

### What is defended against

| Concern | Mitigation |
|---|---|
| A PDB entry ID or ligand ID reaching a filesystem path | Validated against a strict pattern (`contracts.normalize_pdb_id`, `normalize_component_id`) before use, and the resulting path is re-checked to be inside the working directory (`contracts.resolve_within`) |
| A SMILES string carrying a newline or NUL into a line-parsed file | Character-class validation (`contracts.validate_smiles_syntax`) |
| An upstream response large enough to exhaust memory | Responses are streamed with a 32 MB ceiling and abandoned past it (`clients.http.MAX_RESPONSE_BYTES`) |
| A redirect chain walking to an unintended host | Redirects capped at 3 hops |
| A `Retry-After` header used to stall the process | Capped at 30 s |
| Header injection through `PHARMTRACE_USER_AGENT` | Non-printable characters stripped |
| An upstream error body echoed to an unauthenticated HTTP caller, where it may contain a request URL and therefore an API key | The FastAPI adapter logs the detail and returns a fixed message |
| A dependency with a published advisory | `pip-audit` runs in CI weekly and on every push, failing on any published advisory |
| A leftover GitHub token reachable by a later CI step | `persist-credentials: false` on every checkout |

Each of these has a test in `tests/test_security.py`. A change that loosens one
should fail there with an explanation.

### What is *not* defended against, by design

- **The FastAPI adapter does not authenticate or rate-limit.** Every request to
  it becomes a request to NCBI, UniProt or RCSB from your IP and under your API
  key. Deployed on a public address without an authenticating, rate-limiting
  reverse proxy in front of it, it is an open proxy onto services that will
  throttle *you*. It is intended for localhost and for private networks.
- **`--vina` executes the program you point it at.** That is the feature. Do
  not accept the value from an untrusted source. The call is made with a fixed
  argument vector and no shell, so there is no injection path, but the
  executable itself is whatever you named.
- **Open Babel, RDKit and Meeko parse the structure files you give them.** They
  are large C++ libraries with their own history of parser bugs. Treat a PDB
  file from an unknown source the way you would treat any untrusted binary
  input, and keep them updated.
- **TLS verification is on and must stay on.** PharmTrace does not expose a
  switch to disable certificate verification, and adding one would be a
  regression.

## Handling of secrets

PharmTrace reads three optional environment variables and stores none of them:

| Variable | Used for |
|---|---|
| `NCBI_EMAIL` | Identification to NCBI E-utilities, as NCBI requests |
| `NCBI_API_KEY` | Raises the NCBI rate limit from 3 to 10 requests/second |
| `PHARMTRACE_USER_AGENT` | Client identification sent to every service |

`NCBI_API_KEY` is sent as a URL query parameter, because that is the only
mechanism E-utilities offers. It therefore appears in NCBI's server logs and in
any intermediate proxy log. It is a rate-limit key, not an authentication
credential, but do not reuse a secret from elsewhere as its value.

`.env` is git-ignored. `.env.example` contains no values. Verify with
`git check-ignore -v .env` before your first commit.

## Data handling

PharmTrace queries public databases. **Do not put confidential information in a
query.** A compound name, a sequence or an unpublished target sent to PubChem,
UniProt, RCSB or NCBI is disclosed to that service and recorded in its logs. For
unpublished chemistry or a confidential target, this is a disclosure event, and
no setting in this tool changes that.
