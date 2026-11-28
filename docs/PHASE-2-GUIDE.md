# Phase 2 - FastAPI Backend Development

Everything in this guide was **executed on this machine**, not written from memory.
The outputs you see in section 6 are the real ones.

---

## 0. What Phase 2 delivers

| # | Deliverable | File |
|---|-------------|------|
| 1 | FastAPI application, created by a factory | `backend/app/main.py` |
| 2 | `GET /` service card | `backend/app/api/probes.py` |
| 3 | `GET /health` probe with derived verdict | `backend/app/api/probes.py` + `services/health.py` |
| 4 | One error envelope for 404 / 405 / 422 / 500 | `backend/app/core/errors.py` |
| 5 | Swagger at `/docs`, ReDoc at `/redoc`, schema at `/openapi.json` | `main.py` |
| 6 | First modular router | `backend/app/api/v1/system.py` |
| 7 | Router aggregation | `backend/app/api/v1/router.py` |
| 8 | Pydantic response schemas | `backend/app/schemas/common.py` |
| 9 | Tests: pytest + HTTPX-based TestClient | `backend/tests/` |
| 10 | Verified: **24 tests pass**, plus live server checks | this document |

---

## 1. Concepts, in the order you need them

### 1.1 What is an API?

**API = Application Programming Interface = a menu with fixed rules.**

A restaurant menu does not let you walk into the kitchen. It lists dishes, prices
and what happens when you order. An API is the same: it lists *operations* you may
request, the *data* each needs, and what you get back.

**Real-world example for this project:** the React dashboard wants to show the
readiness score. It does not read the SQLite file. It asks
`GET /api/v1/projects/12/readiness` and receives JSON. The dashboard and the
database never meet; the API is the counter between them.

**ಕನ್ನಡ:** API ಎಂದರೆ ರೆಸ್ಟೋರೆಂಟ್‌ನ ಮೆನು. ನೀವು ಒಳಗೆ ಹೋಗಿ ಅಡುಗೆಮನೆ ಬಳಸಬಾರದು;
ಮೆನುವಿನಲ್ಲಿರುವ ವಿಷಯವನ್ನು ಕೇಳಿ ತೆಗೆದುಕೊಳ್ಳಬೇಕು. Backend ಮತ್ತು frontend ನಡುವಿನ
"ಕೌಂಟರ್" ಅದೇ API.

### 1.2 What is an endpoint?

An endpoint is **one address + one verb** on that menu.

```
GET  /health          -> "what is your status?"
GET  /api/v1/info     -> "what does this API version offer?"
POST /api/v1/projects -> "create a project"      (Phase 5)
```

Same URL with a different verb is a different endpoint: `GET /health` reads,
`POST /health` does not exist here (we return 405 to say exactly that).

### 1.3 What is an HTTP status code?

A three-digit number that tells the client what happened, before it reads the body.

| Code | Family | Meaning | In this project |
|------|--------|---------|-----------------|
| 200 | 2xx success | OK | `/`, `/health` |
| 404 | 4xx client error | No such route | `/nope` |
| 405 | 4xx | Path exists, verb wrong | `POST /health` |
| 422 | 4xx | Request reached us, data invalid | `?include_details=maybe` |
| 500 | 5xx server error | We broke | simulated crash test |
| 503 | 5xx | We are degraded | `/health` when a check fails |

Why this matters for infrastructure: **a load balancer reads the status code, not
the JSON.** Returning `200` with `{"status":"down"}` keeps a broken instance in
rotation. That is why `GET /health` returns 503 when degraded.

**ಕನ್ನಡ:** Status code ಎಂದರೆ "ಏನಾಯಿತು" ಎಂಬ ಮೂರು ಅಂಕಿಯ ಉತ್ತರ. 2xx ಯಶಸ್ಸು,
4xx ನಿಮ್ಮ ತಪ್ಪು, 5xx ನಮ್ಮ ತಪ್ಪು. Load balancer JSON ಓದುವುದಿಲ್ಲ - ಕೇವಲ ಸಂಖ್ಯೆ
ನೋಡುತ್ತದೆ.

### 1.4 How do frontend and backend communicate?

```
Browser (React, port 5173)
   |
   |  1. fetch("/api/v1/info")            <- HTTP request, JSON body optional
   v
Vite dev proxy  ->  FastAPI (port 8000)
   |
   |  2. router matches, handler runs, Pydantic serialises the model
   v
   |  3. HTTP/1.1 200 OK
   |     Content-Type: application/json
   |     X-Request-ID: 838b7327aff1
   |     {"name":"TransitionProof", ...}
   v
React parses JSON with JSON.parse (fetch does it for you via response.json())
```

Three rules that make this reliable:

1. **The contract is the schema**, not the handler code. Both sides read
   `/openapi.json`.
2. **Errors have one shape**, so the frontend writes one error handler.
3. **Every response carries `X-Request-ID`**, so a user's screenshot can be traced
   to one log line.

### 1.5 What is FastAPI, and why this and not Flask?

FastAPI is a Python web framework that builds an HTTP server out of plain
functions:

```python
@router.get("/health", response_model=HealthReport)
def health(response: Response) -> HealthReport:
    ...
```

You get, for free:

- **Validation** - query/path/body parameters are checked against type hints; a
  bad `?include_details=maybe` becomes a clean 422 instead of a crash.
- **Serialisation** - returning a Pydantic model produces correct JSON, with
  datetimes in ISO 8601.
- **Documentation** - `/docs` (Swagger) and `/openapi.json` are generated from the
  same declarations, so they cannot drift.
- **Async** - `async def` handlers scale on I/O without threads.

Flask would need a separate library for each of those. Django would bring an ORM,
admin and template engine we do not need.

**ಕನ್ನಡ:** FastAPI ಎಂದರೆ ಸಣ್ಣ Python function ಬರೆದರೆ ಸಾಕು - ಅದು HTTP endpoint
ಆಗುತ್ತದೆ. Type hints ಇದ್ದರೆ validation, JSON conversion, ಮತ್ತು /docs ಎಲ್ಲವೂ
ತಾನಾಗಿಯೇ ಸಿಗುತ್ತದೆ.

### 1.6 Uvicorn: the thing that actually listens

FastAPI defines *what* to answer. **Uvicorn** is the ASGI server that owns the
socket and calls your app.

```
uvicorn app.main:app --reload
         ^     ^    ^
         |     |    +-- auto-restart on file save (development only)
         |     +------- the object created by create_app()
         +------------- module path: backend/app/main.py
```

In production, gunicorn manages several uvicorn workers instead of `--reload`
(Phase 14).

### 1.7 Request lifecycle in this project

```
1. Client sends GET /health
2. RequestContextMiddleware   -> request_id, start timer
3. Router match               -> probes.health()
4. Handler                    -> build_health_report()
5. Health service             -> 4 checks -> verdict "ok"/"degraded"
6. response_model=HealthReport-> Pydantic validates + serialises to JSON
7. Status override            -> 503 if degraded
8. Middleware adds X-Request-ID, logs one line with duration
9. Client receives status + JSON + headers
```

---

## 2. File map: what each file does and why it exists

| File | Why it exists | Key idea |
|------|---------------|----------|
| `app/main.py` | Single entry point; assembles the app | Factory + lifespan |
| `app/api/probes.py` | Unversioned `/` and `/health` for infrastructure | Probes never version |
| `app/api/v1/system.py` | First versioned router | Modular by concept |
| `app/api/v1/router.py` | Assembles v1 | `main.py` includes one object |
| `app/api/responses.py` | Reusable error declarations | Docs match reality |
| `app/schemas/common.py` | Response contracts | One schema = serialise + validate + document |
| `app/services/health.py` | Collects facts, derives verdict | Logic out of the router |
| `app/core/errors.py` | One error envelope + 4 handlers | No internal leaks |
| `app/core/middleware.py` | Request id, timing, one log line | Observability from day one |
| `tests/conftest.py` | Shared client fixture | `with TestClient` runs lifespan |
| `tests/test_probes.py` | `/` and `/health` behaviour | 7 tests |
| `tests/test_api_v1.py` | First router | 5 tests |
| `tests/test_errors.py` | 404/405/422/500 + pure logic | 9 tests |
| `tests/test_docs.py` | Docs cannot rot | 4 tests |

---

## 3. Code walkthrough

### 3.1 `app/main.py` - the assembly point

```python
@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    configure_logging()
    settings.ensure_directories()
    logger.info("startup service=%s version=%s ...")
    try:
        yield
    finally:
        logger.info("shutdown service=%s", settings.app_name)
```

- `lifespan` is a context manager: code **before** `yield` runs at startup, code
  **after** runs at shutdown, even if the process is interrupted.
- It is not executed at import. Importing a module must not create folders or open
  files - that is a side effect, and side effects at import break tests.

```python
def create_app() -> FastAPI:
    app = FastAPI(title=..., version=..., lifespan=lifespan,
                  docs_url="/docs", redoc_url="/redoc", openapi_url="/openapi.json")
    register_exception_handlers(app)      # 1. errors first
    app.add_middleware(RequestContextMiddleware)  # 2. request id + timing
    app.include_router(probes_router)     # 3. GET /  GET /health
    app.include_router(api_router, prefix=settings.api_v1_prefix)  # 4. /api/v1/*
    return app

app = create_app()
```

Order matters in one place: handlers are registered before routers, so nothing can
be raised during startup before a handler exists. Middleware wraps everything
added after it, which is why it is added before the routers here.

`app = create_app()` at the bottom is what `uvicorn app.main:app` imports.

**ಕನ್ನಡ:** `lifespan` = ಸರ್ವರ್ ಶುರುವಾಗುವ ಮತ್ತು ನಿಲ್ಲುವ ಸಮಯದ ಕೆಲಸ. `create_app()`
= ಹೊಸ app ಕಟ್ಟುವ ಫ್ಯಾಕ್ಟರಿ. ಕೆಳಗಿನ `app = create_app()` ಸಾಲು uvicorn ಹುಡುಕುವ
ವಸ್ತು.

### 3.2 `app/api/probes.py` - `/` and `/health`

```python
@router.get("/health", response_model=HealthReport, responses={503: {"model": HealthReport}})
def health(response: Response) -> HealthReport:
    report = build_health_report()
    if report.status != "ok":
        response.status_code = status.HTTP_503_SERVICE_UNAVAILABLE
    return report
```

Line by line:

- `response_model=HealthReport` - the return value is validated and serialised
  against the schema; a missing field is a server-side error you see in tests,
  not a silent hole in the UI.
- `responses={503: ...}` - documents the degraded case in Swagger. Without it the
  docs would claim the endpoint only ever returns 200.
- `response: Response` - injecting the response object is how a *sync* handler
  changes its status code while still returning a model.
- `if report.status != "ok"` - the router does **not** decide health. It only
  translates a verdict into a status code. The verdict comes from the service.

Why probes are unversioned: the ALB health check path is configured in Terraform
(Phase 15). If health lived under `/api/v1`, a future v2 would break the load
balancer. Infrastructure paths must outlive API versions.

**ಕನ್ನಡ:** Router ಕೇವಲ "ತೀರ್ಮಾನವನ್ನು status code ಆಗಿ ಬದಲಿಸುತ್ತದೆ". ಆರೋಗ್ಯವನ್ನು
ನಿರ್ಧರಿಸುವುದು service. `/health` version ಇಲ್ಲದೆ ಇರುವುದು ಉದ್ದೇಶಪೂರ್ವಕ -
load balancer ಎಂದಿಗೂ ಮುರಿಯಬಾರದು.

### 3.3 `app/services/health.py` - facts, then a verdict

```python
_STARTED_AT = time.monotonic()

def uptime_seconds() -> float:
    return round(time.monotonic() - _STARTED_AT, 3)
```

`time.monotonic()` never goes backwards. `datetime.now()` can jump (NTP, DST), so
it is wrong for measuring durations and right for timestamps. We use both, each
for its purpose.

```python
def _check_configuration() -> HealthCheckItem:
    placeholder = settings.secret_key == _PLACEHOLDER_SECRET
    if placeholder and settings.is_production:
        return HealthCheckItem(name="configuration", status="degraded", detail=...)
```

The same value is acceptable in development and a security failure in production.
Encoding that rule here means it is tested once instead of remembered forever.

```python
def _check_database() -> HealthCheckItem:
    return HealthCheckItem(name="database", status="not_configured", detail="...")
```

This is the product philosophy in one function: **say "not checked", never "fine".**
A hard-coded `{"database": "ok"}` would be a lie that a real user would act on.

```python
healthy = all(check.status != "degraded" for check in checks)
return HealthReport(status="ok" if healthy else "degraded", ...)
```

`not_configured` does not degrade the service (it is information), but any
`degraded` check does. That single line is why the tests can force a degraded
check and watch the verdict flip.

### 3.4 `app/schemas/common.py` - the contract

```python
class ErrorResponse(BaseModel):
    error: ErrorBody
```

One envelope for every failure. The frontend writes:

```ts
if (!response.ok) { const { error } = await response.json(); showToast(error.message, error.request_id) }
```

and it works for 404, 405, 422 and 500 without a single `if` per status code.

```python
uptime_seconds: float = Field(ge=0, examples=[12.4])
```

`ge=0` is validation on the *output*: if a bug ever produced a negative uptime, the
response fails loudly instead of shipping nonsense.

### 3.5 `app/core/errors.py` - four handlers, one shape

```python
@app.exception_handler(AppError)
```
Expected, deliberate failures (`NotFoundError`, `ConflictError`). Logged at
warning, no stack trace - a 404 is not a bug.

```python
@app.exception_handler(StarletteHTTPException)
```
Framework-raised: unknown path (404), wrong verb (405). We map the numeric code to
a stable string via `_STATUS_CODES`, because `"not_found"` is friendlier to code
than `404`.

```python
@app.exception_handler(RequestValidationError)
```
422 from Pydantic. We flatten `loc` into `"query.include_details"` - a UI can
highlight that exact field.

```python
@app.exception_handler(Exception)
async def handle_unexpected(request, exc):
    logger.exception("unhandled_exception path=%s", request.url.path)
    return error_response(..., code="internal_error", message="An unexpected error occurred...")
```
The bug goes to the log with a full trace; the client gets a generic sentence and
a request id. **This is the line that stops your database password appearing in a
browser.** There is a test (`test_unhandled_exception_returns_500_without_leaking_internals`)
that asserts a fake secret in the exception message never reaches the response.

### 3.6 `app/core/middleware.py` - the request id

```python
request_id = request.headers.get(REQUEST_ID_HEADER) or uuid.uuid4().hex[:12]
request.state.request_id = request_id
```

Reusing an incoming `X-Request-ID` keeps a trace intact across a gateway. Storing
it on `request.state` is how the error handlers can reach it later - they receive
the same `Request` object.

```python
log = logger.debug if request.url.path in ("/health", "/api/v1/health") else logger.info
```

A load balancer calls `/health` every few seconds. Logging every call at INFO
would bury real events. This is the difference between logs you can use and logs
you mute.

### 3.7 `app/api/responses.py` - documentation that cannot lie

By default FastAPI documents 422 as its internal `HTTPValidationError`. We reshape
422 into our envelope, so the default documentation would be **wrong**. Declaring
`ERROR_RESPONSES` once and passing it to `APIRouter(responses=...)` fixes the docs
*and* publishes `ErrorResponse` in `/openapi.json` so the Phase 11 frontend can
generate a TypeScript type from it.

---

## 4. Exact Windows PowerShell commands

```powershell
# 0. go to the project
cd "C:\Users\divakar v\AccioWork\2026-11-28-11-45-36-186-eb7dc846\transitionproof"

# 1. activate the existing Phase 1 environment
cd backend
.\.venv\Scripts\Activate.ps1

# 2. install the two new dev dependencies (httpx2 for the test client)
python -m pip install -r requirements-dev.txt

# 3. run the whole test suite
python -m pytest -q

# 4. start the server (from the project root, in a second terminal)
cd ..
powershell -ExecutionPolicy Bypass -File .\scripts\run-backend.ps1
#    or manually:  cd backend; uvicorn app.main:app --reload

# 5. call the endpoints (third terminal)
Invoke-WebRequest http://127.0.0.1:8000/                    | Select-Object -Expand Content
Invoke-WebRequest http://127.0.0.1:8000/health             | Select-Object -Expand Content
Invoke-WebRequest http://127.0.0.1:8000/api/v1/info        | Select-Object -Expand Content
Invoke-WebRequest http://127.0.0.1:8000/docs               | Select-Object StatusCode
```

Then open `http://127.0.0.1:8000/docs` in a browser: Swagger UI lists all four
endpoints, with the response schemas and the 422/500 error contracts.

To stop the server: `Ctrl + C` in its terminal.

---

## 5. Expected output (captured from the real server in this session)

`GET /` → **200**

```json
{"service":"TransitionProof","version":"0.1.0","environment":"development","status":"ok",
 "api_prefix":"/api/v1","docs_url":"/docs","health_url":"/health",
 "timestamp":"2026-11-28T06:41:02.626204Z"}
```

`GET /health` → **200**

```json
{"status":"ok","service":"TransitionProof","version":"0.1.0","environment":"development",
 "uptime_seconds":2.375,
 "checks":[
   {"name":"application","status":"ok","detail":"TransitionProof is serving requests"},
   {"name":"configuration","status":"ok","detail":"settings loaded from environment"},
   {"name":"storage","status":"ok","detail":"evidence directory is writable"},
   {"name":"database","status":"not_configured","detail":"database layer is added in Phase 3"}],
 "timestamp":"2026-11-28T06:41:02.648531Z"}
```

`GET /nope` → **404**

```json
{"error":{"code":"not_found","message":"Not Found","details":null,
 "request_id":"80772c004228","timestamp":"2026-11-28T06:41:08.243545Z"}}
```

`POST /health` → **405**

```json
{"error":{"code":"method_not_allowed","message":"Method Not Allowed","details":null,
 "request_id":"e710b25ca5ce","timestamp":"2026-11-28T06:41:08.294192Z"}}
```

`GET /api/v1/health?include_details=maybe` → **422**

```json
{"error":{"code":"validation_error","message":"Request validation failed.",
 "details":[{"field":"query.include_details",
             "message":"Input should be a valid boolean, unable to interpret input",
             "type":"bool_parsing"}],
 "request_id":"6000b0453fb1","timestamp":"2026-11-28T06:41:08.299891Z"}}
```

`GET /openapi.json` → **200**, paths: `/`, `/health`, `/api/v1/info`, `/api/v1/health`

Test suite:

```
........................                                                 [100%]
24 passed in 0.34s
```

---

## 6. The tests, and why each one exists

| Test | What could break without it |
|------|-----------------------------|
| `test_root_returns_service_card` | A refactor returns a bare dict, frontend field names drift |
| `test_root_sets_request_id_header` | Middleware silently removed; every error becomes untraceable |
| `test_request_id_is_reused_when_supplied` | Correlation breaks across a gateway |
| `test_health_returns_200_and_ok` | Health always 500 after some deploy |
| `test_health_lists_every_check` | A check is deleted; nobody notices a missing signal |
| `test_health_reports_database_as_not_configured` | Someone "fixes" health by lying about the DB |
| `test_health_storage_check_is_ok` | Storage path regression (the Phase 1 bug returns) |
| `test_api_info_describes_the_api` | Versioned router not mounted |
| `test_api_health_compact_mode_omits_checks` | Query parameter ignored |
| `test_api_health_rejects_invalid_query_value` | Validation errors escape the envelope |
| `test_versioned_probe_is_not_the_unversioned_one` | One probe accidentally shadows the other |
| `test_unknown_path_returns_404_envelope` | Duplicate 404 shapes for the frontend |
| `test_wrong_method_returns_405` | 405 downgraded to 404, hiding real mistakes |
| `test_error_request_id_matches_response_header` | Error body and headers disagree |
| `test_validation_error_names_the_field` | UI cannot highlight the bad field |
| `test_unhandled_exception_returns_500_without_leaking_internals` | **Secret leak in a 500 response** |
| `test_app_error_carries_its_own_status_and_code` | Custom errors ignored by the handler |
| `test_a_degraded_check_makes_the_report_degraded` | Verdict hard-coded instead of derived |
| `test_not_configured_does_not_degrade_the_report` | Product rule "not checked ≠ failed" silently broken |
| `test_openapi_schema_is_served` | Swagger disabled by accident |
| `test_openapi_contains_every_public_path` | A route exists but is undocumented |
| `test_swagger_ui_is_available` | `/docs` 500s in production |
| `test_schemas_are_published` | Frontend codegen gets no types |

The 500 test is the important one. It creates an app with a route that raises
`RuntimeError("internal detail: password=supersecret ...")` and asserts that
neither `supersecret` nor the IP appears in the response body. Security tests that
only exist in a document are not tests.

---

## 7. Common errors and fixes

| Symptom | Cause | Fix |
|---------|-------|-----|
| `ModuleNotFoundError: No module named 'app'` | Started uvicorn outside `backend/` | `cd backend` first (uvicorn resolves `app.main` from the CWD) |
| `Error loading ASGI app. Could not import module "main"` | Wrote `uvicorn main:app` | Correct form: `uvicorn app.main:app` |
| `Address already in use` (10048) | Old server still running | `Get-NetTCPConnection -LocalPort 8000` → `Stop-Process -Id <pid>` |
| `/docs` blank page | No internet (Swagger UI loads JS from a CDN) | Use `/openapi.json`, or install a self-hosted UI later |
| `AttributeError: 'Response' object has no attribute ...` | Wrong import in the endpoint | `from fastapi import Response` |
| 422 instead of the expected 200 | A query param type does not match | Read `details[].field` in the error body - it names the parameter |
| 500 with `{"code":"internal_error"}` | A bug | Read the traceback in `backend/logs/transitionproof.log`; the request id matches |
| `assert "ErrorResponse" in components` fails | Error model not declared on a router | Pass `responses=ERROR_RESPONSES` to `APIRouter` |
| Tests pass with `TestClient` but the real server 404s | Route added to the wrong router | Check which router `main.py` includes, and its prefix |
| `SyntaxWarning: invalid escape sequence` | Windows path inside a normal docstring | Prefix the docstring with `r"""` |

---

## 8. Exercises (safe: no production file is edited)

1. **Add an endpoint.** Create `GET /api/v1/version` returning `{"version": ...}`.
   Where does it go: `probes.py` or `v1/system.py`? Why? (Answer: versioned API →
   `v1/system.py`, because a client calls it, not a load balancer.)
2. **Break it on purpose.** Delete `response_model=HealthReport` from `/health`
   and open `/docs`. What disappears? Restore it with `git restore` or `Ctrl+Z`.
3. **Make health fail honestly.** Temporarily rename the `storage` folder to
   `storage_moved`, call `/health`, note the 503 and the `degraded` detail, then
   rename it back. This is the first time you see the probe answer 503.
4. **Prove the error envelope.** Call `/api/v1/health?include_details=banana` and
   explain why the response is 422 and not 500.
5. **Read the log.** Run the server, call `/nope`, then open
   `backend/logs/transitionproof.log` and match the `request_id` from the JSON to
   the log line.
6. **Write one test.** Add `test_api_version_endpoint` for exercise 1 using the
   existing `client` fixture. Run `python -m pytest -q`.

---

## 9. Interview questions (10) and practical questions (5)

### Beginner technical

**1. What is FastAPI and why did you choose it?**
A Python web framework that turns typed functions into HTTP endpoints. Chosen for
built-in Pydantic validation, automatic OpenAPI/Swagger docs, and ASGI performance -
none of which Flask gives without extra libraries.

**2. What is the difference between an endpoint and a route?**
A route is the URL pattern registered on the app; an endpoint is the handler
function that runs for a specific path + method. `GET /health` and `POST /health`
share a path but are different route entries, and only one exists here.

**3. What does `response_model` do?**
It validates and serialises the return value against a Pydantic schema, filters out
undeclared fields, and generates the OpenAPI response schema. It is the output
contract, enforced.

**4. Why does `/health` return 503 instead of 200 with `status: degraded`?**
Because load balancers act on the status code, not the body. A 200 keeps a broken
instance in rotation; a 503 removes it.

**5. What is the difference between 404, 405 and 422?**
404: no resource at that path. 405: path exists, method not allowed. 422: request
reached the handler but the data failed validation.

**6. What is ASGI and where does uvicorn fit?**
ASGI is the async interface between a Python web app and a server. FastAPI is the
app; uvicorn is the server that owns the socket and calls the app.

**7. Why is configuration read through a settings object instead of `os.getenv`?**
Types, one discoverable list of settings, validation at startup, and the ability to
override values in tests without mutating the process environment.

**8. Why version the API (`/api/v1`) but not the health probe?**
Clients break when business contracts change, so business endpoints are versioned.
Infrastructure probes are referenced by load balancer config and must stay stable
across versions.

**9. What does middleware do, and what does yours do?**
It wraps every request/response. Mine assigns or reuses `X-Request-ID`, times the
request, adds the id to the response headers, and logs one structured line.

**10. How do you make sure internal errors are not leaked to users?**
A catch-all handler logs the traceback with a request id and returns a generic
message plus that id. A test asserts a fake secret in the exception text never
reaches the response body.

### Practical, based on this codebase

**11. Add `GET /api/v1/version`.** Add to `app/api/v1/system.py` with a small
schema or a `dict[str, str]` response model, then a test using the `client`
fixture, then run pytest. No change to `main.py` is required - that is the point of
the router aggregator.

**12. `/health` returns 503 in staging but 200 locally. What do you check first?**
Read the `checks` array - each item names the failing component and gives a detail
string. Then compare `ENVIRONMENT` and `SECRET_KEY` between the two environments,
since the configuration check degrades only in production.

**13. Why is there both `/health` and `/api/v1/health`?**
Different consumers. `/health` is the infrastructure probe (stable path, minimal
contract). `/api/v1/health` is for clients that may want `include_details=false` and
that live inside the versioned contract.

**14. A user reports a 500 at 14:32. How do you find it?**
Ask for the `request_id` from the error body or the `X-Request-ID` response header,
then grep `backend/logs/transitionproof.log` for it. The same id appears on the
request line, the failure line and the stack trace.

**15. Why does `build_health_report()` live in `services/` and not in the router?**
So it can be unit-tested without HTTP (`test_a_degraded_check_makes_the_report_degraded`
monkeypatches a check) and reused later by a CLI or a scheduled job. Routers stay
translation-only.

---

## 10. Phase 2 exit criteria

- [x] `python -m pytest -q` → 24 passed (executed)
- [x] Live server: `/` 200, `/health` 200, `/api/v1/info` 200 (executed)
- [x] Live server: `/nope` 404, `POST /health` 405, bad query 422 (executed)
- [x] `/docs` 200, `/openapi.json` lists all four paths (executed)
- [x] No authentication, no database, no Phase 3 code added
- [ ] You can explain, without notes: why `/health` is unversioned, why 503 matters,
      and why the 500 handler exists
- [ ] Exercises 1 and 3 completed, with the storage folder restored

Nothing in Phase 3 (SQLAlchemy, models, migrations) has been started.
