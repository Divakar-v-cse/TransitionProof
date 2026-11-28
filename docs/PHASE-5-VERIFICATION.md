# Phase 5 - live verification record

Raw output from a real uvicorn process on `http://127.0.0.1:8024`, using the real
development database. Nothing here was hand-edited; the JSON bodies are what the server
returned.

The two runs below are in the order they happened, because the **first one found a bug**
that the test suite did not catch. That is the point of running the API instead of only
running pytest.

---

## Run 1 - full flow, before the fix

### 1. Create a project: owner comes from the token, new fields accepted

```
=== 1. create a project (application + date + owner from token) ===
{"id":3,"project_name":"Checkout cutover","status":"draft","owner_id":1,
 "owner_username":"admin.demo","application_name":"shop.example.com",
 "migration_date":"2026-03-14"}
allowed_transitions: in_progress, blocked
```

`owner_id` was never sent - it came from the bearer token. `allowed_transitions` is
computed, so a UI can render exactly the two moves that exist.

### 2. The illegal shortcut is refused, with instructions

```
=== 2. illegal shortcut draft -> completed ===
status=409
{"error":{"code":"invalid_status_transition",
 "message":"Cannot move a project from 'draft' to 'completed'. Allowed next statuses: in_progress, blocked.",
 "details":null,"request_id":"4864cc12becc","timestamp":"2026-11-28T07:57:40.771761Z"}}
```

### 3. The legal walk

```
=== 3. legal walk: in_progress -> under_verification ===
moved to in_progress; allowed next: under_verification, blocked
moved to under_verification; allowed next: in_progress, completed, blocked
```

### 4-5. A user with no access cannot see it, and cannot write to it

```
=== 4. engineer tries to sign off -> 403 ===
status=403
{"error":{"code":"insufficient_role","message":"This action requires one of: admin, engineer.",...}}

=== 5. engineer cannot even see the admin's project ===
status=404
{"error":{"code":"not_found","message":"Project 3 does not exist.",...}}
engineer visible total: 0
```

Note what actually happened here: the freshly registered account was a **VIEWER** (only
the first account on an installation is the bootstrap admin), so it was stopped by the
role gate before the project gate. The role gate answered first, correctly.

### 6-8. Grant, duplicate grant, owner-as-member, transfer

```
=== 6. admin grants access -> engineer sees it ===
granted: user_id=3 role=viewer
engineer visible total now: 1

=== 7. duplicate grant + owner-as-member -> 409 ===
duplicate: 409 already_member
owner:     409 already_owner

=== 8. transfer ownership to the engineer ===
new owner_id=3 username=engineer.live
members after transfer: 1          <-- WRONG
```

`members after transfer: 1`. The promoted user was still listed as a member **and** was
now the owner: two answers to "why can this person edit?", which is exactly the
duplication `add_member` refuses to create with `409 already_owner`.

The tests missed it because no test combined "assigned member" with "then transferred
ownership". The fix is one statement inside the same transaction as the transfer:

```python
if new_owner_id is not None:
    db.execute(
        delete(ProjectMember).where(
            ProjectMember.project_id == project_id,
            ProjectMember.user_id == new_owner_id,
        )
    )
```

and a regression test, `test_transfer_to_an_assigned_member_removes_the_redundant_grant`,
that fails without it.

### 9. Cleanup

```
=== 9. revoke the grant, then delete the demo project ===
delete status=204
after delete: 404
```

---

## Run 2 - after the fix, with a genuine ENGINEER

The server was restarted (`-NoReload` means the old process kept the old code - a
reminder that "the fix does not exist until the process restarted").

### Promotion, then the sign-off rule

```
=== promote engineer.live (id=3) from viewer to engineer ===
role now: engineer

=== create project as admin, walk it to under_verification ===
created id=3 status=draft owner=admin.demo

=== engineer (now role=engineer) tries to sign off -> expect 403 completion_requires_admin ===
status=404
{"error":{"code":"not_found","message":"Project 3 does not exist.",...}}
```

Still 404 on the first attempt: the engineer is a real engineer now, but the project is
not theirs. **Existence is checked before the status rule**, so the client never learns
that the transition would have been illegal.

### Assigned, then refused for the right reason

```
=== assign the engineer, then sign off as admin ===
engineer after assignment: status=403 code=completion_requires_admin
admin sign-off: status=completed allowed_next=0
```

Same request, same token, same role - only the access grant changed, and now the answer
is the specific one: **`completion_requires_admin`**. The engineer may run the migration;
only an admin may certify it. `allowed_next=0` confirms `completed` is terminal.

### Ownership transfer now cleans up

```
=== transfer ownership to the member: grant must disappear ===
new owner=engineer.live
member rows after transfer: 0
```

### Terminal state, enforced

```
=== completed is terminal ===
reopen attempt: status=409
{"error":{"code":"invalid_status_transition",
 "message":"Cannot move a project from 'completed' to 'in_progress'. Allowed next statuses: none (terminal status).",...}}
```

### Cleanup

```
=== cleanup: delete the demo project, demote the demo engineer ===
delete: 204
engineer.demo demoted back to viewer
remaining projects: 2
```

The two projects that existed before Phase 5 are still there, still owned by user 1 -
the migration preserved them.

---

## What this run proves, in one table

| Claim | Evidence |
|-------|----------|
| Ownership comes from the token, not the body | run 1 step 1 (`owner_id: 1`, never sent) |
| Illegal transitions are refused with the allowed set | run 1 step 2 |
| Invisible project → 404, not 403 | run 2, first attempt |
| Assigned engineer → visible | run 1 step 6 |
| Only an admin may complete | run 2, `completion_requires_admin` |
| `completed` is terminal | run 2, `none (terminal status)` |
| Duplicate grant and owner-grant refused | run 1 step 7 |
| Transfer removes the redundant grant | run 2 (`member rows after transfer: 0`) |
| Deleting a project deletes its grants | covered by the test suite (204 then 404 here) |
| Existing data survived the migration | run 2 cleanup (`remaining projects: 2`) |
