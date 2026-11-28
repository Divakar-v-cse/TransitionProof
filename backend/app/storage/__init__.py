"""Secure evidence file storage (Phase 6).

Rules enforced here:
  * uploaded files are stored under a generated UUID name, never the user name;
  * the original filename is kept only as database metadata;
  * files are never executed or imported - only read as bytes/text;
  * every access is checked against the caller's project role.
"""
