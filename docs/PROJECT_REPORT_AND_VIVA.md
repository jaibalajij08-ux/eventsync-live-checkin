# EventSync – Live Workshop Check-In
## College Mini-Project Report Outline & Viva Guide

---

## Part A: Project Report Outline

### Chapter 1: Introduction
1.1 Background & Motivation  
1.2 Problem Statement  
1.3 Project Objectives & Scope  
1.4 Key Users & Roles (Organizer, Participant, Volunteer)

### Chapter 2: Literature / Existing System Analysis
2.1 Limitations of Paper-Based & Spreadsheet Attendance  
2.2 Limitations of Static QR / Unvalidated Check-In Forms  
2.3 Proposed Solution Architecture (EventSync)

### Chapter 3: System Requirements Specification
3.1 Functional Requirements (Event CRUD, Sessions, Registration, Tokens, Check-In, Live Polling, Audit Logs)  
3.2 Non-Functional Requirements (Concurrency Safety, Security, Responsiveness, Persistent Storage)  
3.3 Hardware & Software Requirements

### Chapter 4: System Architecture & Database Design
4.1 Application Architecture (Flask Blueprints, Application Factory Pattern)  
4.2 ER Diagram & Normalized Schema (`users`, `events`, `sessions`, `participants`, `checkin_tokens`, `checkins`, `audit_entries`)  
4.3 Integrity Constraints & Atomic Transaction Design (`UNIQUE(participant_id, session_id)`, row-level write lock)

### Chapter 5: Security & Reliability Implementation
5.1 Password Hashing (`Werkzeug` PBKDF2/scrypt) & Session Protection  
5.2 Role-Based Access Control (`@roles_required`)  
5.3 CSRF Protection (`Flask-WTF` for Forms and AJAX JSON)  
5.4 Cryptographic Single-Use Short-Lived Token Hashing (`SHA-256`)

### Chapter 6: Implementation & User Interface
6.1 Public Landing & Authentication Views  
6.2 Organizer Live Dashboard (3.5s Polling)  
6.3 Participant Portal & Token Countdown  
6.4 Volunteer Check-In Desk & Reports/Audit Views

### Chapter 7: Testing & Deployment
7.1 Automated Pytest Suite (11 test cases including concurrent check-in race tests)  
7.2 Production Deployment on Render with Gunicorn & Persistent Disk (`/var/data`)

### Chapter 8: Conclusion & Future Scope
8.1 Summary of Achievements  
8.2 Future Enhancements (Camera QR scanning, PDF certificates, PostgreSQL scaling)

---

## Part B: Important Viva Questions & Answers

**Q1. Why did you use Flask Blueprints and an Application Factory (`create_app`)?**  
A: The Application Factory pattern lets us instantiate EventSync cleanly with different configurations (`development`, `testing`, `production`) without global state side effects. Blueprints modularize routes (`auth`, `events`, `sessions`, `participants`, `checkins`, `dashboard`, `reports`) for maintainability.

**Q2. How does EventSync prevent duplicate check-ins even if two volunteers scan the same participant simultaneously?**  
A: We enforce a database-level `UniqueConstraint('participant_id', 'session_id', name='uq_checkin_participant_session')` on the `checkins` table, AND inside `perform_checkin()` we update the `sessions` row first to acquire a write lock before counting accepted check-ins and inserting the record atomically.

**Q3. How do you ensure session capacity is never exceeded during concurrent requests?**  
A: In `perform_checkin()`, before reading the current accepted count, the transaction executes an `UPDATE` on the `sessions` row. In SQLite (with WAL mode and `busy_timeout=5000`), this serializes concurrent writers so the second request waits for the first to commit and then observes the updated attendance count, rejecting check-ins once `accepted >= capacity`.

**Q4. Why do you store `token_hash` (SHA-256) in `checkin_tokens` instead of the plaintext token?**  
A: Storing only the cryptographic SHA-256 hash means that even if database backups or audit records are inspected, raw check-in tokens cannot be reconstructed or misused. When a volunteer submits a token, EventSync hashes the input and matches the digest.

**Q5. How are short-lived tokens invalidated?**  
A: A token becomes unusable if: (1) current UTC time `>= expires_at` (5-minute TTL), (2) `used_at` is already set (single-use), or (3) `revoked_at` is set because the participant generated a newer token.

**Q6. How does CSRF protection work for both HTML forms and JavaScript `fetch()` requests?**  
A: Flask-WTF `CSRFProtect` validates a hidden `csrf_token` field in HTML POST forms and reads the `X-CSRFToken` header on JSON AJAX requests (`EventSync.postJson`), injected from a `<meta name="csrf-token">` tag in `base.html`.

**Q7. Why does Render require a Persistent Disk for SQLite?**  
A: Render's default container filesystem is ephemeral and resets on every deploy or service restart. Mounting a persistent disk at `/var/data` and setting `SQLITE_DB_PATH=/var/data/eventsync.db` ensures workshop records survive restarts and redeployments.

**Q8. How do you prevent redeployment from wiping existing production records?**  
A: `db.create_all()` only creates missing tables without dropping existing ones, and `seed_database_if_empty()` checks `User.query.first() is not None` so it never inserts or overwrites data once the database is initialized.

**Q9. What is the purpose of the `audit_entries` table?**  
A: It provides an immutable log capturing who performed an action, their role, timestamp, previous state, new state, whether the action was `accepted` or `rejected`, and the reason—essential for workshop accountability and debugging rejected check-ins.

**Q10. How does the Organizer Live Dashboard update automatically?**  
A: `dashboard.js` polls `/api/dashboard/stats` every 3.5 seconds via `fetch()`, updates KPI counters, session progress bars, and recent check-ins in the DOM, displays the UTC `last_updated` timestamp, and toggles the `Live Connected` / `Disconnected` status indicator.
