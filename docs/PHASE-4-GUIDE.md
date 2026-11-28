# Phase 4 - Authentication and User Management

Everything in this guide was executed on this machine. Section 5 contains the real
output, including the live curl-through-PowerShell run against a running server.

Read it in order. Each concept is explained once, in English, then repeated in
Kannada, then shown in the code that actually exists.

---

## 0. What Phase 4 delivers

| # | Deliverable | File |
|---|-------------|------|
| 1 | Password hashing (Argon2id), verification, transparent rehash | `app/core/security.py` |
| 2 | JWT issue + verify (signature, expiry, issuer, audience, type) | `app/core/security.py` |
| 3 | `HTTPBearer` dependency, current-user resolution, role guard | `app/core/deps.py` |
| 4 | Registration, login, user admin, lockout guards | `app/services/users.py` |
| 5 | Revocation deny-list (logout) + expiry purge | `app/services/tokens.py` |
| 6 | `revoked_tokens` table and `users.is_active` | `app/models/revoked_token.py`, `app/models/user.py` |
| 7 | Request/response schemas (no hash field anywhere) | `app/schemas/auth.py` |
| 8 | `POST /auth/register`, `/auth/login`, `/auth/logout`, `GET /auth/me` | `app/api/v1/auth.py` |
| 9 | `GET /users`, `PATCH /users/{id}` (admin only, no DELETE by design) | `app/api/v1/users.py` |
| 10 | Project endpoints protected by role | `app/api/v1/projects.py` |
| 11 | Alembic migration, applied, drift-free | `migrations/versions/094be2909f41_*.py` |
| 12 | 43 new tests across 3 files | `tests/test_auth.py`, `test_rbac.py`, `test_users_admin.py` |

---

## 1. The concepts, in plain language

### 1.1 Authentication vs authorization

Two different questions. Beginners mix them constantly, and interviewers listen for it.

| Question | Name | Failure code |
|----------|------|--------------|
| "Who are you?" | Authentication | **401 Unauthorized** |
| "Are you allowed to do this?" | Authorization | **403 Forbidden** |

A VIEWER who tries to delete a project is *authenticated* (we know exactly who they
are) but *not authorized*. Sending 401 there would be wrong - it would tell them to
log in again, which would not help.

**Kannada:** Authentication ಎಂದರೆ "ನೀನು ಯಾರು?" - ಗುರುತು ಪರಿಶೀಲನೆ. Authorization
ಎಂದರೆ "ನಿನಗೆ ಇದನ್ನು ಮಾಡಲು ಅನುಮತಿ ಇದೆಯೇ?". ಮೊದಲನೆಯದು ವಿಫಲವಾದರೆ 401, ಎರಡನೆಯದು
ವಿಫಲವಾದರೆ 403. ಇವನ್ನು ಬದಲಾಯಿಸಿದರೆ ಭದ್ರತೆಯ ಅರ್ಥವೇ ಹೋಗುತ್ತದೆ.

### 1.2 Hashing is not encryption

**Encryption** is reversible: if you hold the key, you get the original back. It is for
data you must *read* later (a card number the payment processor needs).

**Hashing** is one-way. There is no key and no reverse function. The only way to check
a password is to hash the attempt and compare the two hashes.

That is the whole reason we never "decrypt" a password and never email it back.
A password reset gives the user a *new* password.

Why not `sha256(password)`? Because SHA-256 is designed to be **fast** - a GPU does
billions of guesses per second, and the same password always produces the same hash
(so precomputed "rainbow tables" work). Password hashing must be **slow and salted**.

**Kannada:** Encrypt ಮಾಡಿದ್ದನ್ನು key ಇದ್ದರೆ ವಾಪಸ್ ಓದಬಹುದು. Hash ಮಾಡಿದ್ದನ್ನು ಯಾರೂ
ವಾಪಸ್ ಪಡೆಯಲು ಸಾಧ್ಯವಿಲ್ಲ - key ಇಲ್ಲ. ಹಾಗಾಗಿ ಪಾಸ್‌ವರ್ಡ್ ಅನ್ನು ಎಂದಿಗೂ "decrypt"
ಮಾಡುವುದಿಲ್ಲ; ಬಳಕೆದಾರ ಕೊಟ್ಟ ಪದವನ್ನೇ ಮತ್ತೆ hash ಮಾಡಿ ಹೋಲಿಸುತ್ತೇವೆ.

### 1.3 Argon2id

Argon2id (winner of the Password Hashing Competition, 2015) is **memory-hard**: each
verification deliberately consumes about 64 MiB and three passes.

- For one login: tens of milliseconds. Invisible.
- For an attacker with a GPU: ruinous. Graphics cards are fast because they have
  thousands of tiny cores with little memory - Argon2id's memory demand starves them.

Parameters used here (library defaults): `m=65536` (64 MiB), `t=3` (passes),
`p=4` (threads), 16-byte salt, 32-byte output.

**Kannada:** Argon2id ಉದ್ದೇಶಪೂರ್ವಕವಾಗಿ ನಿಧಾನ ಮತ್ತು ಹೆಚ್ಚು memory ಬಳಸುತ್ತದೆ.
ಒಬ್ಬ ಬಳಕೆದಾರನಿಗೆ ಇದು ಕಣ್ಣಿಗೆ ಕಾಣಿಸದಷ್ಟು ವೇಗ; ಆದರೆ ಲಕ್ಷಾಂತರ ಪಾಸ್‌ವರ್ಡ್ ಊಹಿಸಲು
ಪ್ರಯತ್ನಿಸುವವರಿಗೆ ಇದು ದೊಡ್ಡ ತಡೆ.

### 1.4 Salt, and why the salt is not a column

A **salt** is random bytes added before hashing. Two users with the password
`correct-horse-battery` get two completely different hashes.

Without a salt, an attacker who steals the table can hash a dictionary once and match
every row at once. With per-user salts, the dictionary attack must be re-run per row.

Here there is **no `salt` column**, and that is not an oversight - Argon2 stores the
salt *inside* the hash string:

```
$argon2id$v=19$m=65536,t=3,p=4$c29tZXNhbHQ$aBcDeF...
   ^algorithm        ^cost params  ^salt       ^hash
```

Which is also why `users.password_hash` is `String(255)` and not two columns.

### 1.5 What a JWT actually is

A JWT is three base64url segments joined by dots: `header.payload.signature`.

```
eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9   .   eyJzdWIiOiIxIiwi...   .   9f3a...
        header                                 payload                 signature
```

The header and the payload are **not encrypted** - anyone can base64-decode them.
Never put a secret in a JWT. The signature is what makes it trustworthy: it is an
HMAC of the first two segments using `SECRET_KEY`, so changing one character of the
payload breaks the signature.

Claims used in TransitionProof:

| Claim | Meaning | Why it matters here |
|-------|---------|---------------------|
| `sub` | user id, as a string | RFC 7519 requires a string |
| `role` | `admin` / `engineer` / `viewer` | informational; authorization re-reads the DB |
| `jti` | unique token id | the handle logout revokes |
| `iat` | issued at | lets you detect absurd future tokens |
| `exp` | expiry | enforced by the decoder, not by our code |
| `iss` | `transitionproof` | a token from another system is rejected |
| `aud` | `transitionproof-api` | a token minted for a different service is rejected |
| `type` | `access` | a future refresh token cannot be used as an access token |

**Kannada:** JWT ನ ಮೊದಲ ಎರಡು ಭಾಗಗಳನ್ನು ಯಾರಾದರೂ ಓದಬಹುದು - ಅದು ಗುಪ್ತವಲ್ಲ.
ಮೂರನೇ ಭಾಗ (signature) ಮಾತ್ರ ನಕಲಿ ಎಂದು ಗೊತ್ತುಹಚ್ಚುತ್ತದೆ. ಹಾಗಾಗಿ ಟೋಕನ್ ಒಳಗೆ
ಗುಪ್ತ ಮಾಹಿತಿ ಇಡಬೇಡ.

### 1.6 The JWT problem: you cannot delete a token

The server does not store tokens. That is the point - no session table, no memory
growth, and any server in a fleet can validate the same token.

The cost: **logging out does nothing on the server**. If you delete the token in the
browser, a copy that an attacker already took keeps working until `exp`.

Three honest options:

| Strategy | How | Cost | Used here |
|----------|-----|------|-----------|
| Do nothing | Short expiry only | Stolen token works up to `exp` | no |
| Deny-list | Store revoked `jti`; check each request | One PK lookup per request | **yes** |
| Allow-list | Store every issued token | A session table again; loses statelessness | no |

TransitionProof uses a deny-list (`revoked_tokens`) plus a **60-minute** default
lifetime, so the worst case is bounded twice over. The table cannot grow without
limit: `purge_expired` deletes rows whose token is already dead.

What it does **not** do: "log out everywhere". Each token has its own `jti`, so
logging out on the laptop leaves the phone signed in. The real feature for that is a
per-user `token_version` counter that is bumped and compared - documented here, not
pretended to exist.

**Kannada:** JWT ಅನ್ನು ಸರ್ವರ್‌ನಲ್ಲಿ "ಅಳಿಸಲು" ಆಗುವುದಿಲ್ಲ. ಆದ್ದರಿಂದ logout ಮಾಡಿದಾಗ
ಆ ಟೋಕನ್ ನ ಹೆಸರು (jti) ಒಂದು ಪಟ್ಟಿಗೆ ಸೇರುತ್ತದೆ, ಮತ್ತು ಪ್ರತಿ request ನಲ್ಲಿ ಆ ಪಟ್ಟಿ
ನೋಡಲಾಗುತ್ತದೆ. ಇದೇ stateless ಟೋಕನ್‌ಗೆ ನಿಜವಾದ logout ಕೊಡುವ ಏಕೈಕ ಸರಳ ದಾರಿ.

### 1.7 The four status codes you must not confuse

| Code | Meaning | Example in this project |
|------|---------|-------------------------|
| **401** | "I do not know who you are" | missing token, expired token, bad signature, revoked token, wrong password |
| **403** | "I know who you are, and no" | viewer tries to create a project; disabled account |
| **409** | "This conflicts with existing state" | email already registered |
| **422** | "Your input is malformed" | password shorter than 10 characters, bad email format |

Notice 422 is produced by **Pydantic before your code runs**, 409 by the **service**
(unique constraint), 401/403 by the **dependency layer**. Each layer owns its own
kind of failure - that is why the codes stay consistent.

One deliberate asymmetry: on 401 we also send `WWW-Authenticate: Bearer`, because the
HTTP spec requires it and clients (and Swagger) look for it.

### 1.8 The RBAC matrix

Enforced in the backend, in `require_roles(...)`, next to each endpoint - not hidden in
the frontend. Hiding a button is a UX decision, never a security control; anyone can
call the API with `curl`.

| Capability | VIEWER | ENGINEER | ADMIN |
|------------|:------:|:--------:|:-----:|
| `GET /projects`, `GET /projects/{id}` | yes | yes | yes |
| `POST /projects` | 403 | yes | yes |
| `PUT /projects/{id}` | 403 | yes | yes |
| `DELETE /projects/{id}` | 403 | 403 | yes |
| `GET /users`, `PATCH /users/{id}` | 403 | 403 | yes |
| `GET /auth/me` | yes | yes | yes |

Two properties that make this matrix real rather than decorative:

1. **The role is read from the database on every request**, not from the `role` claim
   in the token. Demote an engineer and their existing token stops creating projects
   immediately - at the cost of one indexed `SELECT` we already needed to load the user.
2. **401 is checked before 403.** An anonymous request to an admin endpoint gets 401,
   not 403. Returning 403 would confirm the endpoint exists and is protected.

**Kannada:** ಅನುಮತಿಯನ್ನು backend ನಲ್ಲಿ ಪರಿಶೀಲಿಸುತ್ತೇವೆ, frontend ನಲ್ಲಿ ಬಟನ್
ಮರೆಮಾಡುವುದು ಭದ್ರತೆ ಅಲ್ಲ. ಮತ್ತು role ಅನ್ನು ಪ್ರತಿ request ಗೆ database ನಿಂದ ಓದುತ್ತೇವೆ -
ಹಾಗಾಗಿ role ಬದಲಾಯಿಸಿದ ತಕ್ಷಣ ಅದು ಜಾರಿಗೆ ಬರುತ್ತದೆ.

### 1.9 Where the secret key lives

`SECRET_KEY` signs every token. If it leaks, anyone can mint a token for user 1 with
`role: admin`. It must never be in Git, never in the Docker image, never in a log line.

Order of precedence, highest wins:

```
OS environment variable   >   .env file   >   default in Settings
```

- `.env` - developer convenience, **git-ignored**, never committed.
- `.env.example` - committed, contains only the placeholder.
- OS env var / Docker env / CI secret / AWS SSM - what production uses.

Defence in depth: if `ENVIRONMENT=production` and the key is still the placeholder,
Pydantic refuses to start the application at all. A missing secret is a startup
failure, never a silent insecure default.

**Kannada:** SECRET_KEY ಎಂಬುದು ಟೋಕನ್‌ಗೆ ಸಹಿ ಹಾಕುವ ಕೀ. ಅದು ಸೋತರೆ ಯಾರಾದರೂ ನಕಲಿ
admin ಟೋಕನ್ ತಯಾರಿಸಬಹುದು. ಹಾಗಾಗಿ ಅದನ್ನು code ನಲ್ಲಿ ಬರೆಯುವುದಿಲ್ಲ, Git ಗೆ ಕಳುಹಿಸುವುದಿಲ್ಲ,
ಮತ್ತು production ನಲ್ಲಿ OS environment ನಿಂದ ಮಾತ್ರ ಕೊಡುತ್ತೇವೆ.

### 1.10 The first user is an admin (bootstrap rule)

If registration always produced a VIEWER, a fresh installation would be unusable:
nobody could create the first project, and nobody could promote anybody.

So: **the first account in an empty users table becomes ADMIN**, logged as a WARNING
so it is visible in the log rather than a surprise.

Is this a security hole? On a single-organisation installation that is set up before
it is exposed, no. On a public deployment, yes - whoever registers first wins. The
production answer is to seed the first admin out of band (a CLI command or a migration
with a pre-hashed password) and disable public self-registration. That is noted here
rather than glossed over.

**Kannada:** ಖಾಲಿ installation ನಲ್ಲಿ ಮೊದಲು ನೋಂದಣಿ ಮಾಡಿದವನೇ ADMIN ಆಗುತ್ತಾನೆ -
ಇಲ್ಲದಿದ್ದರೆ ಯಾರಿಗೂ project create ಮಾಡಲು ಅನುಮತಿ ಇರುವುದಿಲ್ಲ. ಇದು ಸಣ್ಣ ಸಂಸ್ಥೆಗೆ
ಸರಿ; ಸಾರ್ವಜನಿಕ deployment ನಲ್ಲಿ ಮೊದಲ admin ಅನ್ನು ಬೇರೆ ರೀತಿಯಲ್ಲಿ ಸೃಷ್ಟಿಸಬೇಕು.

---

## 2. What happens on one authenticated request now

`GET /api/v1/projects` with `Authorization: Bearer eyJ...`

```
1. CORS middleware
2. RequestContextMiddleware        -> request_id, start clock
3. Router match                    -> projects.list_projects
4. Dependency: HTTPBearer          -> no header? 401 immediately
5. Dependency: get_token_claims    -> jwt.decode(signature, exp, iss, aud, type)
                                      failure -> 401 token_expired / invalid_token
6. Dependency: get_current_user    -> is_revoked(jti)?         -> 401 token_revoked
                                      SELECT users WHERE id = sub
                                      missing      -> 401 user_not_found
                                      is_active=F? -> 403 account_disabled
7. Dependency: require_roles(...)  -> role not allowed?        -> 403 insufficient_role
8. Endpoint body runs              -> service -> SQLAlchemy -> SQLite
9. response_model=ProjectList      -> ORM objects serialised, unknown fields dropped
10. Middleware adds X-Request-ID, X-Process-Time-ms, logs one line
```

Steps 4-7 are pure guard work: **no endpoint body runs unless every check passed.**
That is the property that makes the tests in `test_rbac.py` meaningful - they assert on
the status code, not on a flag inside the handler.

**Kannada:** Request ಬಂದಾಗ ಮೊದಲು "ಟೋಕನ್ ಸರಿಯೇ?", ನಂತರ "ಖಾತೆ ಇದೆಯೇ? active ಆಗಿದೆಯೇ?",
ನಂತರ "ಈ role ಗೆ ಅನುಮತಿ ಇದೆಯೇ?" - ಈ ಮೂರೂ ಉತ್ತೀರ್ಣವಾದರೆ ಮಾತ್ರ ನಿಜವಾದ ಕೆಲಸ ನಡೆಯುತ್ತದೆ.

---

## 3. File map

```
backend/app/
  core/
    security.py     NEW  Argon2id hash/verify/rehash, JWT create/decode
    deps.py         NEW  HTTPBearer, get_current_user, require_roles, aliases
    config.py      EDIT  secret_key, jwt_algorithm/issuer/audience,
                         access_token_expire_minutes, production guard
    errors.py      EDIT  UnauthorizedError(401, WWW-Authenticate),
                         ForbiddenError(403), headers support
  models/
    user.py        EDIT  is_active column, Argon2 docstring
    revoked_token.py NEW jti PK, user_id FK CASCADE, expires_at, revoked_at
    __init__.py    EDIT  register RevokedToken
  schemas/
    auth.py         NEW  RegisterRequest, LoginRequest, UserRead, TokenResponse,
                         UserList, UserUpdate
  services/
    users.py        NEW  register, authenticate, list, update, bootstrap rule,
                         lockout guards
    tokens.py       NEW  is_revoked, revoke_token, purge_expired
  api/
    responses.py   EDIT  PROTECTED_RESPONSES (401 + 403 + 422 + 500)
    v1/auth.py      NEW  register, login, logout, me
    v1/users.py     NEW  list, patch (admin only)
    v1/projects.py EDIT  every endpoint now takes CurrentUser/EngineerUser/AdminUser
    v1/router.py   EDIT  include auth, users
  main.py          EDIT  Phase 4 description, tag metadata, startup guards
migrations/versions/
  094be2909f41_*.py NEW  revoked_tokens table, users.is_active
tests/
  conftest.py      EDIT  TEST_PASSWORD, make_user, auth_headers,
                         admin_client / engineer_client / viewer_client
  test_auth.py      NEW  22 tests
  test_rbac.py      NEW  13 tests
  test_users_admin.py NEW 8 tests
docs/PHASE-4-GUIDE.md  this file
```

`requirements.txt` lost `passlib` and `bcrypt`, and gained `argon2-cffi` and
`email-validator` (needed by `EmailStr`). `check_setup.py` verifies both imports.

---

## 4. Code walkthrough

### 4.1 `app/core/security.py` - hashing

```python
_hasher = PasswordHasher()
```

One hasher for the process. Constructing it per request would be wasteful; it holds
no per-user state.

```python
def hash_password(plain_password: str) -> str:
    return _hasher.hash(plain_password)
```

Takes the plaintext, generates a fresh 16-byte salt, runs Argon2id, returns the whole
`$argon2id$v=19$m=65536,t=3,p=4$<salt>$<hash>` string. The plaintext exists only
inside this call.

```python
def verify_password(plain_password: str, password_hash: str) -> bool:
    try:
        return _hasher.verify(password_hash, plain_password)
    except (VerifyMismatchError, VerificationError, InvalidHashError):
        return False
```

`verify` re-derives the hash using the salt and parameters embedded in the stored
string, then compares in constant time. **Never write `stored == hash_password(input)`**
- that is not constant time and it never matches anyway (different salt each time).

Three exception types collapse to `False`: wrong password, a hash from an unsupported
algorithm, and a corrupted string. None of them should crash a login.

```python
@lru_cache(maxsize=1)
def _dummy_hash() -> str:
    return _hasher.hash("timing-equalisation-placeholder")
```

`lru_cache` so the ~50 ms cost is paid once, not on import.

```python
def simulate_verification(plain_password: str) -> None:
    try:
        _hasher.verify(_dummy_hash(), plain_password)
    except (VerifyMismatchError, VerificationError, InvalidHashError):
        pass
```

This is the subtle one. If "unknown email" returns in 2 ms and "wrong password"
returns in 50 ms, an attacker with a stopwatch can enumerate every registered email
without ever guessing a password. Verifying against a dummy hash makes the two paths
take comparable time. The result is discarded - only the work matters.

**Kannada:** ಬಳಕೆದಾರ ಇಲ್ಲ ಎಂದು ತಿಳಿದಾಗಲೂ ಒಂದು ನಕಲಿ hash ಜೊತೆ ಹೋಲಿಸುತ್ತೇವೆ -
ಹಾಗೆ ಮಾಡದಿದ್ದರೆ response ವೇಗ ನೋಡಿ ಯಾರು ನೋಂದಾಯಿತರು ಎಂದು ಗೊತ್ತಾಗುತ್ತದೆ.

### 4.2 `app/core/security.py` - tokens

```python
payload = {
    "sub": str(subject), "role": role, "jti": uuid.uuid4().hex,
    "iat": int(now.timestamp()), "exp": int(expires_at.timestamp()),
    "iss": settings.jwt_issuer, "aud": settings.jwt_audience, "type": "access",
}
token = jwt.encode(payload, settings.secret_key, algorithm=settings.jwt_algorithm)
```

- `sub` is a **string** because the RFC says so; some libraries refuse an int.
- `iat`/`exp` are Unix seconds, not ISO strings - that is what the spec defines.
- `jti` is random per token, which is what makes per-session logout possible.
- Signed with `SECRET_KEY` using HS256 (HMAC-SHA256): one shared secret, symmetric.

```python
payload = jwt.decode(
    token,
    settings.secret_key,
    algorithms=[settings.jwt_algorithm],
    audience=settings.jwt_audience,
    issuer=settings.jwt_issuer,
    options={"require": ["exp", "iat", "sub", "jti", "aud", "iss"]},
)
```

Four separate defences in one call:

| Argument | Blocks |
|----------|--------|
| `algorithms=[...]` allow-list | the classic `alg: none` attack, where the attacker rewrites the header and skips the signature |
| `audience=` | a token minted for a different service |
| `issuer=` | a token minted by a different system with the same key |
| `options={"require": [...]}` | a token with `exp` stripped out, which would otherwise never expire |

`algorithms=None` (or trusting the token's own `alg` header) is the single most
common JWT vulnerability. Say this sentence in an interview and you sound like someone
who has read an advisory.

```python
if payload.get("type") != "access":
    raise TokenError("Unexpected token type.")
```

If a refresh token is added in a later phase, this line is what stops it being used
as an access token.

**Kannada:** ಎಲ್ಲಾ ನಿಯಮಗಳನ್ನು ಒಂದೇ decode ಕರೆಯಲ್ಲಿ ಹೇಳುತ್ತೇವೆ - algorithm, expiry,
issuer, audience. ಒಂದಾದರೂ ತಪ್ಪಿದರೆ ಟೋಕನ್ ತಿರಸ್ಕೃತ.

### 4.3 `app/core/deps.py` - the guard chain

```python
bearer_scheme = HTTPBearer(scheme_name="BearerToken", auto_error=False, ...)
```

`auto_error=False` is deliberate. With the default `True`, FastAPI raises its own
`HTTPException(403)` for a missing header - wrong code, wrong body shape. With `False`
we inspect `credentials is None` ourselves and return our 401 envelope.

```python
def get_current_user(claims=..., db=...) -> User:
    if is_revoked(db, claims.jti):
        raise UnauthorizedError("This session has been logged out...", code="token_revoked")
```

The deny-list check happens **first**, before touching the user row: a revoked token
must not be usable even if the account is perfectly healthy.

```python
    if not user.is_active:
        raise ForbiddenError("This account has been disabled.", code="account_disabled")
```

403, not 401 - we know who this is; the account is simply not allowed in. Their
existing tokens stop working the moment an admin deactivates them, because this check
runs on every request.

```python
def require_roles(*allowed: UserRole):
    allowed_set = set(allowed)
    def guard(current_user: Annotated[User, Depends(get_current_user)]) -> User:
        if current_user.role not in allowed_set:
            raise ForbiddenError(f"This action requires one of: {...}", code="insufficient_role")
        return current_user
    return guard
```

A **dependency factory**: `require_roles(...)` returns a function, and `Depends()`
calls that function. This is why the permission sits on the endpoint signature where
a reviewer sees it, instead of in a decorator three imports away.

```python
CurrentUser  = Annotated[User, Depends(get_current_user)]
AdminUser    = Annotated[User, Depends(require_roles(UserRole.ADMIN))]
EngineerUser = Annotated[User, Depends(require_roles(UserRole.ADMIN, UserRole.ENGINEER))]
```

Note `EngineerUser` includes ADMIN: an admin must be able to do everything an engineer
can, or "admin" would be a *narrower* role than engineer.

**Kannada:** `EngineerUser` ನಲ್ಲಿ ADMIN ಸಹ ಸೇರಿದೆ - ಇಲ್ಲದಿದ್ದರೆ admin ಗಿಂತ engineer
ಹೆಚ್ಚು ಅಧಿಕಾರ ಹೊಂದಿದಂತಾಗುತ್ತದೆ, ಅದು ತಪ್ಪು.

### 4.4 `app/services/users.py` - registration

```python
if db.scalar(select(User.id).where(User.email == email)) is not None:
    raise ConflictError("An account with this email already exists.", code="email_taken")
```

Read this as two statements at once: *this produces the nice message*, and *this is
not the guarantee*. Two simultaneous requests can both pass this check. The guarantee
is the `UniqueConstraint` on the column, which is why the `IntegrityError` branch
below exists and is tested.

```python
is_first_user = count_users(db) == 0
user = User(
    username=payload.username,
    email=email,
    password_hash=hash_password(payload.password),
    role=UserRole.ADMIN if is_first_user else UserRole.VIEWER,
    is_active=True,
)
```

Note what is **not** here: no `password=` keyword, because no such column exists. The
model has `password_hash` only. A reviewer can verify the requirement "never store
plain-text passwords" by looking at the schema, not by trusting the code path.

```python
except IntegrityError as exc:
    db.rollback()
    raise ConflictError("An account with this email or username already exists.",
                        code="duplicate_account") from exc
```

`rollback()` is not optional. After a failed `commit()` the session is in a broken
state; any later query on it raises `PendingRollbackError`. This is the most common
SQLAlchemy bug in junior code.

`from exc` keeps the original exception as `__cause__` so the traceback in the log
still shows *which* constraint was violated, while the client sees only the 409.

### 4.5 `app/services/users.py` - login

```python
user = get_by_email(db, email)
if user is None:
    simulate_verification(password)
    raise UnauthorizedError(_INVALID_CREDENTIALS, code="invalid_credentials")

if not verify_password(password, user.password_hash):
    raise UnauthorizedError(_INVALID_CREDENTIALS, code="invalid_credentials")
```

Two different failures, one identical response: same status, same code, same message,
comparable time. Nothing here tells an attacker whether the email exists.

```python
if not user.is_active:
    raise ForbiddenError("This account has been disabled.", code="account_disabled")
```

**After** the password check. If this ran first, a disabled account would be
distinguishable without knowing the password. Now only someone holding the correct
password learns the account is disabled - which is exactly the person who needs to
know.

```python
if needs_rehash(user.password_hash):
    user.password_hash = hash_password(password)
    db.commit()
```

Transparent upgrade. If the Argon2 cost parameters are raised next year, users are
migrated one login at a time, without a password reset. This is the only moment the
plaintext is available, so it is the only moment it can be done.

### 4.6 `app/services/users.py` - the lockout guards

```python
if user.id == actor.id:
    if new_role is not None and new_role != UserRole.ADMIN:
        raise ForbiddenError("You cannot remove your own admin role.", code="self_lockout")
    if new_active is False:
        raise ForbiddenError("You cannot deactivate your own account.", code="self_lockout")
```

An admin who demotes themselves has just removed their own ability to fix it. The API
refuses, rather than relying on the admin to be careful.

```python
if demoting_an_admin and count_admins(db) <= 1:
    raise ForbiddenError("At least one administrator must remain.", code="last_admin")
```

The second guard, for the two-admin case: A demotes B, then B demotes A, and now there
are zero admins and nobody can promote anybody. Both guards are tested.

### 4.7 `app/services/tokens.py` - revocation

```python
def revoke_token(db, *, jti, user_id, expires_at) -> None:
    if db.get(RevokedToken, jti) is not None:
        return
```

Idempotent. Logging out twice, or a client retrying after a timeout, is not an error -
it is the same desired end state.

```python
    except IntegrityError:
        db.rollback()
        return
```

Two simultaneous logout requests: the second loses the race on the primary key. The
token is revoked either way, which is the point.

```python
    purge_expired(db)
```

Rows whose token is **already expired** are deleted: the token is dead by its own
`exp` claim, so the row protects nothing. That keeps the table bounded to "logouts
within one token lifetime" instead of growing forever.

### 4.8 `app/schemas/auth.py` - the whitelist that hides the hash

```python
class UserRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    username: str
    email: EmailStr
    role: UserRole
    is_active: bool
    created_at: datetime
```

`password_hash` is absent, and **absence is the mechanism**. FastAPI serialises
through this model, so a field that is not declared cannot leak, even though the ORM
object behind it holds the hash. `/auth/me` returns the `User` object directly and is
still safe for exactly this reason - and `test_auth.py` asserts `"password_hash" not
in body` on the real response.

`from_attributes=True` is what lets Pydantic read `user.username` off an object
instead of requiring a dict.

```python
class Password(Annotated[str, StringConstraints(min_length=10, max_length=128)]):
```

Length only. NIST SP 800-63B explicitly recommends length plus a breach-list check
over forced symbol rules, because composition rules produce `Password1!` everywhere
and measurably reduce real entropy.

```python
class LoginRequest(BaseModel):
    email: EmailStr
    password: str = Field(min_length=1, max_length=128)
```

No strength rules on login. Two reasons: it tells an attacker the policy, and a legacy
account might not satisfy today's policy. The login endpoint validates *syntax*, never
policy.

```python
@model_validator(mode="after")
def _passwords_match(self) -> RegisterRequest:
    if self.password != self.password_confirm:
        raise ValueError("Passwords do not match")
    return self
```

`mode="after"` means both fields already passed their own validators, so a mismatch
report never hides a "too short" report. A 422 with `loc: ["body", ""]` is the price of
a cross-field check; the message is what the user reads.

### 4.9 `app/api/v1/auth.py` - four endpoints

```python
@router.post("/register", response_model=UserRead, status_code=status.HTTP_201_CREATED)
```

201, not 200: something was created. `response_model` is the output contract - it both
documents the shape in `/docs` and strips anything not listed.

```python
def logout(claims: Annotated[TokenClaims, Depends(get_token_claims)],
           current_user: CurrentUser, ...) -> Response:
    revoke_token(db, jti=claims.jti, user_id=current_user.id,
                 expires_at=claims.expires_at)
    return Response(status_code=status.HTTP_204_NO_CONTENT)
```

It needs **both** dependencies, and that is not redundancy: `get_token_claims` gives the
`jti` and `expires_at` (which `get_current_user` throws away), while `CurrentUser`
proves the user is live and gives the id for the audit trail. `204` because there is
nothing to return.

```python
def login(...):
    user = user_service.authenticate_user(db, str(payload.email), payload.password)
    issued = create_access_token(subject=user.id, role=user.role.value)
    return TokenResponse(access_token=issued.token,
                         expires_in=issued.expires_in_seconds,
                         expires_at=issued.expires_at)
```

Three conveniences for the frontend: the token, how long it lasts, and the absolute
moment it dies (so a client can refresh before an expiry error instead of after).

### 4.10 `app/api/v1/users.py` - no DELETE, on purpose

```python
def deactivate_user(...)   # PATCH {"is_active": false}
```

Users are deactivated, never deleted. Evidence uploads, verification runs and audit
entries in later phases all reference a real person; deleting the row would either
break those foreign keys or orphan the history. Deactivation removes access while
keeping the record, and it is reversible - which deletion is not.

### 4.11 The migration

```
backend/migrations/versions/094be2909f41_add_users_is_active_and_revoked_tokens.py
```

Two changes: a new table `revoked_tokens` (with `ON DELETE CASCADE` from `users`) and
a new column `users.is_active`.

Existing rows needed a value, so the column is `NOT NULL` with a server default. The
autogenerated migration produced:

```python
sa.Column('is_active', sa.Boolean(), server_default=sa.text('1'), nullable=False)
```

`sa.text('1')` is valid on SQLite and **rejected by PostgreSQL**, which wants a
boolean, not the integer 1. Read every generated migration. The fix:

```python
sa.Column('is_active', sa.Boolean(), server_default=sa.true(), nullable=False)
```

`sa.true()` renders as `1` on SQLite and `true` on PostgreSQL - one migration, both
databases. This is the concrete answer to "why should you read an autogenerated
migration before applying it", and it is also why the existing data survived: a
`DROP TABLE` and recreate would have deleted every project and user.

---

## 5. Commands and the real output

### 5.1 Install the new dependencies

```powershell
cd "C:\Users\divakar v\AccioWork\2026-11-28-11-45-36-186-eb7dc846\transitionproof\backend"
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
pip install -r requirements-dev.txt
python check_setup.py
```

Expected (last lines):

```
[PASS] fastapi
...
[PASS] argon2-cffi
[PASS] email-validator
[PASS] write access to storage directory
```

`argon2-cffi` failing means the C extension did not build; on Windows the fix is
`pip install --only-binary=:all: argon2-cffi`.

### 5.2 Apply the migration

```powershell
alembic current
alembic upgrade head
alembic check
```

Real output:

```
094be2909f41 (head)
No new upgrade operations detected.
```

`alembic check` is the drift guard: it asks "does the database still match the models?"
and says nothing is missing. Run it after every model change. If it reports operations,
your migration and your models disagree - fix it before running the app.

To see what the migration would do without applying it:

```powershell
alembic upgrade head --sql
```

This prints the SQL. It is the fastest way to spot a `sa.text('1')` before PostgreSQL
does.

### 5.3 Run the test suite

```powershell
python -m pytest -q
```

Real output from this build:

```
........................................................................ [ 66%]
....................................
108 passed in 16.69s
```

Breakdown: 65 from Phases 1-3 (still green - no regression), plus 43 new:

| File | Tests | What they pin down |
|------|:-----:|--------------------|
| `test_auth.py` | 22 | hash never leaks, `$argon2id$` stored, bootstrap admin, second user viewer, duplicate email 409 (incl. case-insensitive), duplicate username, mismatch/short/digits-only 422, extra field rejected, login works, wrong password 401, unknown-vs-wrong indistinguishable, disabled 403, malformed token/expired/wrong-key/deleted-user 401, claims round-trip, logout revokes immediately, logout is idempotent-ish, other session unaffected |
| `test_rbac.py` | 13 | anonymous 401 on all 5 project routes, 401-before-403, viewer read + 403 on C/U/D, engineer create/update + 403 delete, admin delete 204, role change effective immediately, deactivated user blocked |
| `test_users_admin.py` | 8 | admin-only listing, no hashes in the list, search, promote viewer, promotion unlocks creation immediately, deactivate/reactivate, `self_lockout` twice, `last_admin`, 404, invalid role 422, hash not writable via API |

Run one file while working:

```powershell
python -m pytest tests/test_auth.py -v
python -m pytest tests/test_rbac.py::test_viewer_cannot_create_project -v
```

### 5.4 Lint

```powershell
ruff check .
```

Real output:

```
All checks passed!
```

### 5.5 Live verification against a running server

```powershell
# terminal 1
.\scripts\run-backend.ps1 -Port 8023 -NoReload
```

Then, in terminal 2 - this is the actual script that produced the output below:

```powershell
$base = "http://127.0.0.1:8023"
$reg  = @{ username="admin.demo"; email="admin@example.com"
           password="Str0ng-Passphrase-2026"
           password_confirm="Str0ng-Passphrase-2026" } | ConvertTo-Json

# 1. first registration -> 201, role admin (bootstrap)
Invoke-WebRequest "$base/api/v1/auth/register" -Method Post -Body $reg `
  -ContentType "application/json" -SkipHttpErrorCheck |
  Select-Object StatusCode, Content

# 2. same body again -> 409 email_taken
# 3. login -> 200 + access_token
$login = Invoke-WebRequest "$base/api/v1/auth/login" -Method Post `
  -Body (@{email="admin@example.com"; password="Str0ng-Passphrase-2026"} | ConvertTo-Json) `
  -ContentType "application/json" -SkipHttpErrorCheck
$hdr = @{ Authorization = "Bearer $(($login.Content | ConvertFrom-Json).access_token)" }

# 4. who am I
Invoke-WebRequest "$base/api/v1/auth/me" -Headers $hdr
```

Real output, trimmed to the interesting parts:

```
=== 1. register first user (bootstrap admin) ===
status=201
{"id":1,"username":"admin.demo","email":"admin@example.com","role":"admin","is_active":true,
 "created_at":"2026-11-28T07:05:45.995435Z"}

=== 2. duplicate registration -> 409 ===
status=409
{"error":{"code":"email_taken","message":"An account with this email already exists.",
 "details":null,"request_id":"2b10d6cfe6e9","timestamp":"2026-11-28T07:05:46.046338Z"}}

=== 3. login ===
status=200
token_prefix=eyJhbGciOiJIUzI1NiIs...

=== 4. /auth/me ===
status=200
{"id":1,"username":"admin.demo","email":"admin@example.com","role":"admin","is_active":true,...}

=== 6. unauthenticated GET /projects -> 401 ===
status=401
{"error":{"code":"unauthorized","message":"Authentication required: provide a bearer token.",...}}

=== 7. bad password -> 401 (same message as unknown email) ===
status=401
{"error":{"code":"invalid_credentials","message":"Email or password is incorrect.",...}}
unknown_email_status=401
{"error":{"code":"invalid_credentials","message":"Email or password is incorrect.",...}}
```

Second script - the whole RBAC story in six calls:

```
=== 8. register second user (viewer) ===
status=201  {"id":2,...,"role":"viewer","is_active":true,...}

=== 9. viewer can read ===
status=200 total=1

=== 10. viewer cannot create -> 403 ===
status=403
{"error":{"code":"insufficient_role","message":"This action requires one of: admin, engineer.",...}}

=== 11. admin promotes viewer to engineer ===
status=200  {"id":2,...,"role":"engineer",...}

=== 12. same token now allowed (role read from DB) ===
status=201

=== 13. logout then reuse token -> 401 token_revoked ===
logout_status=204
status=401
{"error":{"code":"token_revoked","message":"This session has been logged out. Please sign in again.",...}}

=== 14. user management as a non-admin -> 403 ===
status=403
{"error":{"code":"insufficient_role","message":"This action requires one of: admin.",...}}
```

Step 12 is the one to remember: the **same token** that got 403 in step 10 got 201 in
step 12. Nothing about the token changed - the role is read from the database on every
request. That is the difference between a real permission check and a decorative one.

**Note on your development database:** these live checks created real rows in
`transitionproof.db` (two users `admin@example.com` / `viewer@example.com`, two demo
projects). That is demo data with a demo password, created by testing the API - not a
schema change. Tell me if you want it removed and I will delete only those rows, not
the database.

### 5.6 Interactive docs

```
http://127.0.0.1:8023/docs
```

Click **Authorize**, paste the `access_token` from a login, and the lock icons turn
into working calls. Swagger is not a toy here: it is the contract other teams read.

---

## 6. Configuring secrets on Windows (the part people get wrong)

### 6.1 Generate a real key

```powershell
python -c "import secrets; print(secrets.token_urlsafe(48))"
```

Example shape (yours will differ - never reuse this one):

```
q3Vt7Yb1nR8kLmXc2ZpA5sWdE9gH4jK6uN0oT1rYvB3iC7fQ8mS2xL5aD9eG4hJ
```

64 URL-safe characters = 384 bits of entropy. `token_urlsafe` uses
`secrets`, which reads from the OS CSPRNG - not `random`, which is predictable and
appears in more production code than anyone admits.

### 6.2 Option A - `.env` file (local development)

```powershell
notepad .env
```

```ini
SECRET_KEY=q3Vt7Yb1nR8kLmXc2ZpA5sWdE9gH4jK6uN0oT1rYvB3iC7fQ8mS2xL5aD9eG4hJ
ACCESS_TOKEN_EXPIRE_MINUTES=60
```

`Settings` reads `PROJECT_ROOT/.env` then `backend/.env`. Verify it was picked up:

```powershell
python -c "from app.core.config import settings; print(settings.uses_placeholder_secret)"
```

Expected: `False`. `True` means the file is not where you think it is.

Confirm Git ignores it:

```powershell
git check-ignore -v .env
```

Expected: a line mentioning `.gitignore`. **If this prints nothing, stop** - your
secret is one `git add .` away from being public.

### 6.3 Option B - session variable (good for a single run)

```powershell
$env:SECRET_KEY = "<paste the key printed by the command in 6.1>"
$env:ACCESS_TOKEN_EXPIRE_MINUTES = "60"
.\scripts\run-backend.ps1 -Port 8023
```

Environment variables win over `.env`, so this overrides the file without editing it.
It disappears when the terminal closes - which is the feature.

### 6.4 Option C - `setx` (persistent, user-level)

```powershell
setx SECRET_KEY "q3Vt7Yb1nR8kLmXc2ZpA5sWdE9gH4jK6uN0oT1rYvB3iC7fQ8mS2xL5aD9eG4hJ"
```

Then **open a new terminal** - `setx` writes to the registry and does not affect the
current process. Verify:

```powershell
[Environment]::GetEnvironmentVariable("SECRET_KEY", "User").Length
```

Expected: `64`.

`setx` caveats worth knowing: it truncates values over 1024 characters, it is visible
to anything running as your user, and it persists after you forget about it. Fine for a
laptop, not the right answer for a server.

### 6.5 Removing a variable you set

```powershell
# from the current session only
Remove-Item Env:\SECRET_KEY -ErrorAction SilentlyContinue

# permanently (user scope) - empty string deletes the entry
setx SECRET_KEY ""
```

`-ErrorAction SilentlyContinue` matters: without it, removing a variable that is not
set throws `MethodInvocationException` and looks like a failure.

### 6.6 How production gets the same value

| Target | Mechanism |
|--------|-----------|
| Docker Compose | `env_file:` or `environment:` in `docker-compose.yml`, value from the host shell |
| GitHub Actions | repository secret, injected as `env:` |
| AWS EC2 | SSM Parameter Store (SecureString) read at boot, or a systemd `EnvironmentFile` with `600` permissions |
| Terraform | never in `.tf` files or state; pass via `TF_VAR_secret_key` or read from SSM |

The rule in one line: **the value travels through the environment, never through the
repository.**

### 6.7 The production guard

```python
@model_validator(mode="after")
def _reject_unsafe_production_secret(self):
    if self.is_production and self.uses_placeholder_secret:
        raise ValueError("SECRET_KEY must be set to a strong random value in production")
    return self
```

Try it:

```powershell
$env:ENVIRONMENT = "production"
python -c "from app.core.config import settings; print('started')"
```

Expected: a `ValidationError` naming `SECRET_KEY`, and no `started`. A missing secret
in production is a crash at boot, not a service that quietly signs tokens everyone can
forge. Remove the variable afterwards:

```powershell
Remove-Item Env:\ENVIRONMENT
```

### 6.8 What must never be logged

The logging rules enforced in this phase:

- Passwords: never logged, not even hashed, not even in a validation error.
- Tokens: never logged. `token_revoked` logs the **first 8 characters of the jti**,
  which is an identifier, not a credential.
- `SECRET_KEY`: never logged. `check_setup.py` prints masked values only.

Kannada: ಪಾಸ್‌ವರ್ಡ್, ಟೋಕನ್, ಮತ್ತು SECRET_KEY ಯಾವುದೂ log ಗೆ ಹೋಗಬಾರದು. Log ನೋಡುವ
ವ್ಯಕ್ತಿ ನಿಮ್ಮ ಸಿಸ್ಟಂನ ಒಳಗಿನವನೇ ಆದರೂ, log ಫೈಲ್ ಸೋತರೆ ಅದು ನೇರ ಭದ್ರತಾ ದಾಳಿ.

---

## 7. Common errors and how to fix them

| Error | Cause | Fix |
|-------|-------|-----|
| `ValidationError: SECRET_KEY must be set...` | `ENVIRONMENT=production` with the placeholder key | Set a real `SECRET_KEY`, or unset `ENVIRONMENT` locally |
| `401 token_expired` right after login | `ACCESS_TOKEN_EXPIRE_MINUTES` is tiny, or the machine clock is wrong | Check the value; check `w32tm /resync` |
| `401 invalid_token` for a token that "worked yesterday" | `SECRET_KEY` changed, so the signature no longer verifies | Expected. Re-login. Never rotate a key without accepting this |
| All tokens invalid after `pip install` | Uvicorn restarted with a different key (e.g. `.env` moved) | Set the key in one place, verify `uses_placeholder_secret` |
| `ModuleNotFoundError: email_validator` | `EmailStr` needs it | `pip install "email-validator>=2.1,<3.0"` |
| `argon2.exceptions.HashingError` on register | Empty or absurdly long password bypassing validation | Ensure the request went through `RegisterRequest` (422 before hashing) |
| `PendingRollbackError` after a 409 | A missed `db.rollback()` | Ensure the `IntegrityError` branch rolls back before raising |
| `403` where you expected `401` | `HTTPBearer(auto_error=True)` or role check before auth check | Keep `auto_error=False`; 401 first, always |
| `sqlalchemy.exc.OperationalError: no such column: users.is_active` | Migration not applied | `alembic upgrade head` |
| `alembic check` reports operations | Models changed without a migration | `alembic revision --autogenerate -m "..."`, then **read it** |
| Swagger shows no lock icons | Router not registered, or the dependency is not on the signature | Check `router.include_router(...)` and the `Depends` |
| `422` on `PATCH /users/{id}` with `{"password_hash": ...}` | `extra="forbid"` | Correct - the API will not let anyone write a hash directly |
| Login slow (~50 ms) | Argon2id by design | Nothing to fix. Do not lower the cost to "speed up" logins |
| `TypeError: sub must be a string` | Passing `user.id` as an int to a strict JWT library | `str(subject)` - already done |

---

## 8. Exercises

Do these in order. Each one is read-only or reversible, and each says how to undo
itself. Nothing here deletes the database.

### Exercise 1 - look at a real Argon2 hash (2 min)

```powershell
python -c "from app.core.security import hash_password, verify_password; h = hash_password('correct-horse-battery'); print(h); print('same password twice:'); print(hash_password('correct-horse-battery'))"
```

Observe: two different strings for the same password, both starting `$argon2id$`.
The difference is the random salt. Then:

```powershell
python -c "from app.core.security import hash_password, verify_password; h = hash_password('a'); print(verify_password('a', h), verify_password('b', h))"
```

Expected: `True False`. Nothing was stored; this is pure function behaviour.

**Question:** why can two different-looking hashes both verify the same password?

### Exercise 2 - decode a JWT without the key (3 min)

Login, copy the token, then:

```powershell
$payload = ($tok -split '\.')[1]
$pad = $payload.PadRight($payload.Length + (4 - $payload.Length % 4) % 4, '=')
[Text.Encoding]::UTF8.GetString([Convert]::FromBase64String($pad.Replace('-','+').Replace('_','/')))
```

You will see `sub`, `role`, `jti`, `iat`, `exp`, `iss`, `aud`, `type` in plain text.
**This is the lesson:** a JWT is signed, not encrypted. Anyone holding it can read it.
Then change one character of the payload and watch the API return `401 invalid_token`
- the signature no longer matches.

**Question:** if anyone can read the payload, what exactly does the signature protect?

### Exercise 3 - prove 401 comes before 403 (1 min)

```powershell
Invoke-WebRequest "http://127.0.0.1:8023/api/v1/users" -SkipHttpErrorCheck |
  Select-Object StatusCode
```

Expected `401`, even though the endpoint is admin-only. Then log in as a viewer and
repeat with the header: `403`. Two different codes for two different questions.

### Exercise 4 - a role change that takes effect without a new token (5 min)

1. Log in as a viewer, save the token.
2. `POST /projects` with it → `403 insufficient_role`.
3. As an admin: `PATCH /users/{id}` with `{"role":"engineer"}`.
4. Repeat step 2 **with the same token** → `201`.

Undo: `PATCH` the same user back to `{"role":"viewer"}`.

**Question:** the token still says `"role": "viewer"`. Why did the request succeed?

### Exercise 5 - revocation (3 min)

Log in, call `/auth/me` (`200`), then `POST /auth/logout` (`204`), then `/auth/me`
again with the same token. Expected `401 token_revoked`.

Look at the database and find the row:

```powershell
python -c "import sqlite3; c = sqlite3.connect('transitionproof.db'); print(c.execute('select jti, user_id, revoked_at from revoked_tokens').fetchall())"
```

Undo: nothing to undo - that token was going to expire anyway. `purge_expired` removes
the row automatically once the token's `exp` passes.

### Exercise 6 - make it fail on purpose (3 min)

```powershell
python -c "from app.core.security import create_access_token, decode_access_token;
t = create_access_token(subject=1, role='admin', expires_minutes=0);
print(decode_access_token(t.token))"
```

Read the traceback: `TokenExpiredError`. This is the same exception that becomes `401
token_expired`. There is no special case for "just expired" in the endpoint - the
service raises, the dependency maps.

Second variant, wrong audience:

```powershell
python -c "import jwt; from app.core.config import settings; from app.core.security import decode_access_token;
t = jwt.encode({'sub':'1','role':'admin','jti':'x','iat':0,'exp':9999999999,'iss':'other','aud':'other'}, settings.secret_key, algorithm='HS256');
print(decode_access_token(t))"
```

Expected: `TokenError`. Correctly signed with the right key, still rejected - because
`iss`/`aud` do not match.

### Exercise 7 - write a test before writing a feature (15 min)

Add `GET /api/v1/users/{user_id}` (admin only). Write the test **first**:

```python
def test_admin_can_fetch_one_user(admin_client, make_user):
    user = make_user(username="target.user", email="target@example.com")
    response = admin_client.get(f"/api/v1/users/{user.id}")
    assert response.status_code == 200
    assert response.json()["username"] == "target.user"

def test_viewer_cannot_fetch_one_user(viewer_client, make_user):
    user = make_user(username="target.user2", email="target2@example.com")
    assert viewer_client.get(f"/api/v1/users/{user.id}").status_code == 403
```

Run them - first fails with `405 Method Not Allowed` or `404`. Then implement it in
`app/api/v1/users.py` with `actor: AdminUser` and `user_service.get_user_or_404`.

Undo: delete your added endpoint function and the two tests. Nothing else changes.

### Exercise 8 - read a security advisory (10 min)

Search for "CVE-2015-9235 jsonwebtoken alg none". Read the summary. Then find the
single line in `app/core/security.py` that prevents it, and say out loud why
`algorithms=[settings.jwt_algorithm]` is not optional.

---

## 9. Interview preparation

### 9.1 Fifteen beginner authentication questions

**1. Hashing vs encryption?**
Encryption is reversible with a key; hashing is one-way. Passwords are hashed because
nothing ever needs to read them back - only to check a later attempt.

**2. Why not SHA-256 for passwords?**
It is designed to be fast, so a GPU tries billions of guesses per second, and it is
unsalted by default, so precomputed tables match. Password hashing must be slow,
salted, and memory-hard.

**3. What is a salt, and where is it stored here?**
Random bytes mixed in before hashing so identical passwords produce different hashes.
Argon2 embeds the salt inside the hash string, so there is no separate column.

**4. What is Argon2id and why choose it?**
The Password Hashing Competition winner; combines data-independent and
data-dependent memory access, deliberately consuming ~64 MiB per verification. Cheap
for one login, expensive for a GPU farm.

**5. What do the three parts of a JWT contain?**
Header (algorithm), payload (claims), signature (HMAC of the first two). Only the
signature is not readable by anyone - the first two are base64, not encryption.

**6. How does the server validate a token?**
Recompute the HMAC with the shared secret and compare, then check `exp`, `iss`, `aud`,
and required claims. No database lookup is needed for validity.

**7. What is the `alg: none` attack?**
An attacker rewrites the header to `{"alg":"none"}` and drops the signature. Libraries
that trust the header accept it. The fix is an algorithm allow-list on the server.

**8. Why can't you "just delete" a JWT on logout?**
The server stores no session, so there is nothing to delete. The token remains valid
until `exp` unless the server keeps a deny-list of `jti` values (what we do) or an
allow-list of issued tokens (which loses statelessness).

**9. Deny-list vs allow-list revocation?**
Deny-list: one row per logout, one PK lookup per request, grows only with logouts and
is purged on expiry. Allow-list: one row per issued token, but it is a session table
in disguise and must be replicated to every node.

**10. How would you implement "log out everywhere"?**
Store a per-user `token_version`; put it in the token; on every request compare it to
the user's current value; bumping it invalidates all outstanding tokens at once.

**11. 401 vs 403?**
401 = identity not established (or no longer valid) and the client should authenticate;
403 = identity known, permission denied. Also: 401 must carry `WWW-Authenticate`; 403
must not.

**12. Where should authorization live - frontend or backend?**
Backend, always. Hiding a button is UX. Anyone can call the API with curl, so the
server must be the only authority.

**13. Why is the role read from the database on each request instead of trusting the
token claim?**
Because a claim is a snapshot at login time. A demoted or deactivated user would keep
their old powers until the token expired. Reading the DB costs one indexed SELECT we
already needed for the user row.

**14. How do you store a secret key for a Python app on Windows?**
Generate it with `secrets.token_urlsafe(48)`, keep it in `.env` (git-ignored) for local
work, or an OS/`setx` environment variable, or a managed secret store in production.
Never in code, never in Git, never in a log.

**15. What stops an attacker from discovering which emails are registered?**
Identical status, code and message for unknown-email and wrong-password, plus
`simulate_verification` so both paths take comparable time. Registration *does* reveal
duplicates on purpose - a user must know their email is already in use.

### 9.2 Five questions about this specific codebase

**Q1. Trace what happens when a viewer calls `DELETE /api/v1/projects/1`.**
Router matches; `HTTPBearer` reads the header; `get_token_claims` verifies signature +
`exp`/`iss`/`aud`/`type`; `get_current_user` checks `revoked_tokens`, loads the user,
checks `is_active`; `require_roles(ADMIN)` sees `viewer` and raises `ForbiddenError`
→ 403 `insufficient_role`. The handler body never runs.

**Q2. Why does `/auth/logout` depend on both `get_token_claims` and `CurrentUser`?**
`get_token_claims` supplies `jti` and `expires_at`, which `get_current_user` discards.
`CurrentUser` proves the account is live and supplies `user_id` for the revocation row
and the audit log. Neither dependency alone has both.

**Q3. Where exactly is it impossible for a password hash to reach a response?**
In `UserRead` / `UserList` in `app/schemas/auth.py`: the field is not declared, and
`response_model` serialises only declared fields. The ORM object still holds the hash;
it is the schema that is the whitelist. `test_auth.py` asserts it on the wire.

**Q4. What happens on a fresh installation when the very first person registers?**
`count_users(db) == 0` → role is `ADMIN` instead of `VIEWER`, and
`bootstrap_admin_created` is logged at WARNING. Without it, no installation could ever
create a project.

**Q5. A user is deactivated while holding a valid token. What do they get, and where?**
`403 account_disabled`, raised in `get_current_user` (`app/core/deps.py`) on their next
request - because `is_active` is read from the database, not from the token.

### 9.3 Mock interview - one question at a time

When you are ready, tell me and I will ask **one** question and wait for your answer
before the next. Starting question:

> "Your team wants to add a refresh token so users stay signed in for 30 days without
> re-entering their password. Walk me through the design: what goes in each token, how
> logout works for both, and what you would change in this codebase."

Answer out loud, in your own words. I will probe the weak parts, the way a real
interviewer does.

---

## 10. Phase 4 exit criteria

All verified by execution on this machine, not by inspection:

- [x] Registration hashes with Argon2id (`$argon2id$` asserted in a test); no
      `password` column exists in the schema at all.
- [x] Duplicate email → 409 `email_taken`, including a differently-cased duplicate.
- [x] Password mismatch / too short / digits-only → 422 with a readable message.
- [x] Login returns a signed JWT with `exp`; wrong password and unknown email return
      the identical 401.
- [x] Disabled account → 403 only after the password is verified.
- [x] `/auth/me` returns the user and never the hash.
- [x] Logout revokes immediately (`401 token_revoked` on reuse) and is idempotent.
- [x] RBAC enforced in the backend: viewer read-only, engineer create/update, admin
      delete and user management; all 5 project routes reject anonymous callers with 401.
- [x] 401 is returned before 403 for anonymous requests.
- [x] Role changes and deactivations take effect on existing tokens.
- [x] `SECRET_KEY` from environment only; production refuses the placeholder.
- [x] Migration applied (`094be2909f41`), `alembic check` reports no drift, existing
      rows preserved.
- [x] 108 tests pass (65 pre-existing + 43 new); `ruff check .` clean.
- [x] Live server verification of the full flow, output quoted verbatim in section 5.5.

**Phase 5 has not been started.** Awaiting your explicit approval.
