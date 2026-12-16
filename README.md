# EventSync – Live Workshop Check-In

A full-stack, real-time workshop registration, token-based validation, and live attendance tracking web application built with **Python Flask**, **SQLite**, **Flask-SQLAlchemy**, **Bootstrap 5**, and **Pytest**, configured for persistent production deployment on **Render**.

---

## 1. Problem Statement
Manual workshop attendance using paper sheets or static spreadsheets causes:
- Slow check-in queues at venue entrances
- Duplicate check-ins or proxy entries
- Overcrowding beyond room capacity
- Zero real-time visibility into session occupancy for organizers
- Lack of verifiable audit trails for accepted and rejected check-in attempts

## 2. Objectives
- Digitize workshop creation, multi-session scheduling, and participant registration.
- Issue unique participant registration codes and short-lived, single-use check-in tokens.
- Enforce atomic, race-condition-free capacity and duplicate check-in rules at both application and database levels.
- Provide a live-polling organizer dashboard (3.5s interval) with connection status and last-updated indicators.
- Maintain an immutable audit history of all state transitions and check-in decisions.

## 3. Technology Stack
- **Backend:** Python 3.12, Flask 3.1, Flask-Login, Flask-WTF (CSRF), Werkzeug Security
- **Database & ORM:** SQLite (WAL mode + foreign keys + busy timeout), Flask-SQLAlchemy
- **Frontend:** Jinja2 Templates, HTML5, CSS3, Bootstrap 5.3, Bootstrap Icons, Vanilla JS
- **Testing:** Pytest 8.3
- **Production Server & Hosting:** Gunicorn 23.0, Render Web Service with Persistent Disk

## 4. Key Features & User Roles

### Organizer
- Secure login & profile management
- Create, edit, search, filter, and safely delete workshop events
- Manage sessions (speaker, room, time validation, capacity limits, check-in gate toggle)
- Register walk-in participants & search directory
- Monitor Live Dashboard (total events, registrations, attendance count, available seats, occupancy %, recent check-ins)
- Export CSV Attendance Reports & inspect Audit History

### Participant
- Self-registration & secure login
- Browse and register for active/upcoming workshops
- Receive unique participant code (e.g., `EVT-ROH-101`)
- Generate short-lived, single-use check-in tokens (`EVS-XXXX-XXXX-XXXX`) with live countdown timer
- View real-time session check-in status

### Volunteer / Checker
- Secure login to Check-In Desk
- Select Event & Session with real-time seat availability
- Validate participant tokens with instant Accept/Reject feedback
- Automatic rejection of invalid, revoked, used, or expired tokens, and full sessions

## 5. Folder Structure
```text
EventSync/
├── app/
│   ├── __init__.py              # Flask app factory, error handlers, security headers
│   ├── extensions.py            # SQLAlchemy, LoginManager, CSRFProtect, SQLite PRAGMAs
│   ├── models.py                # Normalized DB models & constraints
│   ├── seed.py                  # Non-destructive synthetic seed data
│   ├── utils.py                 # RBAC decorators, token hashing, audit logger
│   ├── routes/
│   │   ├── auth.py              # Landing, login, register, logout, profile, /health
│   │   ├── events.py            # Event CRUD & search
│   │   ├── sessions.py          # Session CRUD & gate toggles
│   │   ├── participants.py      # Participant portal, registration & token generation
│   │   ├── checkins.py          # Atomic volunteer check-in engine
│   │   ├── dashboard.py         # Organizer dashboard & JSON live polling API
│   │   └── reports.py           # Attendance reports, CSV export & audit log
│   ├── static/
│   │   ├── css/style.css        # Navy-blue & white responsive SaaS theme
│   │   └── js/
│   │       ├── app.js           # CSRF fetch helper, toast notifications, loading spinners
│   │       ├── dashboard.js     # 3.5s live polling & connection status indicator
│   │       └── checkin.js       # Dynamic session filter & AJAX check-in UI
│   └── templates/               # Reusable Jinja2 templates (14+ views)
├── docs/
│   └── PROJECT_REPORT_AND_VIVA.md
├── instance/                    # Local SQLite database directory (git-ignored)
├── tests/
│   ├── conftest.py              # Isolated temp-DB test fixtures
│   └── test_eventsync.py        # Functional, security & concurrency test suite
├── config.py                    # Development, Testing & Production configs
├── run.py                       # WSGI entry point
├── render.yaml                  # Render Blueprint with persistent SQLite disk
├── requirements.txt
├── .env.example
└── .gitignore
```

## 6. Database Design
Normalized relational tables in SQLite:
1. **`users`**: Accounts (`id`, `full_name`, `email` UNIQUE, `password_hash`, `role`, `organization`, `is_active_account`, timestamps)
2. **`events`**: Workshops (`id`, `title`, `code` UNIQUE, `category`, `description`, `venue`, `event_date`, `status`, `organizer_id` FK)
3. **`sessions`**: Workshop sessions (`id`, `event_id` FK, `title`, `speaker`, `room`, `start_time`, `end_time`, `capacity` CHECK > 0, `is_checkin_open`, UNIQUE `(event_id, title)`)
4. **`participants`**: Event registrations (`id`, `user_id` FK, `event_id` FK, `participant_code` UNIQUE, `full_name`, `email`, `department`, `status`, UNIQUE `(event_id, email)`)
5. **`checkin_tokens`**: SHA-256 hashed short-lived tokens (`id`, `participant_id` FK, `session_id` FK, `token_hash` UNIQUE, `token_hint`, `expires_at`, `used_at`, `revoked_at`)
6. **`checkins`**: Verified attendance (`id`, `event_id` FK, `session_id` FK, `participant_id` FK, `checked_in_by` FK, `token_id` FK, `status`, `checked_in_at`, UNIQUE `(participant_id, session_id)`)
7. **`audit_entries`**: Immutable audit trail (`id`, `actor_id` FK, `actor_email`, `actor_role`, `action_type`, `entity_type`, `entity_id`, `previous_state`, `new_state`, `result`, `reason`, `ip_address`, `created_at`)

## 7. Local Installation & Running

```bash
# 1. Clone the repository and enter project directory
git clone <your-repo-url>
cd EventSync

# 2. Create and activate virtual environment
python -m venv venv
# Windows PowerShell:
.\venv\Scripts\Activate.ps1
# macOS / Linux:
source venv/bin/activate

# 3. Install dependencies
pip install -r requirements.txt

# 4. Configure environment (optional for local dev)
cp .env.example .env

# 5. Run the application
python run.py
```

Open `http://127.0.0.1:5000` in your browser.

### Synthetic Demo Accounts (Pre-seeded on empty DB)
| Role | Email | Password |
| :--- | :--- | :--- |
| Organizer | `organizer@eventsync.demo` | `Organizer@123` |
| Volunteer | `volunteer@eventsync.demo` | `Volunteer@123` |
| Participant | `participant@eventsync.demo` | `Participant@123` |

## 8. Running Automated Tests
```bash
pytest -v
```
All tests run against an isolated temporary SQLite database and verify authentication, RBAC, CSRF protection, event/session validation, duplicate registration prevention, token expiration/revocation, capacity limits, concurrent check-in race conditions, live dashboard metrics, and audit logging.

## 9. Environment Variables
| Variable | Description | Default / Production Value |
| :--- | :--- | :--- |
| `FLASK_ENV` | Environment mode (`development`, `testing`, `production`) | `production` on Render |
| `SECRET_KEY` | Cryptographic session/CSRF secret | Auto-generated on Render |
| `SQLITE_DB_PATH` | Absolute path to SQLite file | `/var/data/eventsync.db` on Render |
| `CHECKIN_TOKEN_TTL_SECONDS` | Token validity duration in seconds | `300` (5 minutes) |
| `AUTO_SEED` | Seed synthetic demo data only if `users` is empty | `true` |
| `SESSION_COOKIE_SECURE` | Enforce HTTPS-only cookies | `true` in production |

## 10. GitHub Setup
```bash
git status
git remote add origin https://github.com/<your-username>/eventsync-live-checkin.git
git branch -M main
git push -u origin main
```

## 11. Render Deployment (Persistent SQLite)
This repository includes a production-ready `render.yaml` Blueprint:
- **Runtime:** Python 3.12 (`gunicorn --workers 2 --threads 4 --bind 0.0.0.0:$PORT --timeout 60 "run:app"`)
- **Health Check:** `/health`
- **Persistent Disk:** Mounted at `/var/data` (`1 GB`), storing SQLite at `/var/data/eventsync.db` so workshop data persists across restarts and redeployments without destructive re-initialization.

Steps on Render:
1. Push repository to GitHub.
2. Open [Render Dashboard](https://dashboard.render.com) -> **New +** -> **Blueprint** (or **Web Service**).
3. Connect your GitHub repository. Render automatically reads `render.yaml`, provisions the `/var/data` persistent disk, generates `SECRET_KEY`, builds dependencies, and starts Gunicorn.
4. Verify `/health` returns `{"status": "ok", "database": "connected"}`.

## 12. Application Screenshots
*(Add screenshots after deploying or running locally:)*
- Landing Page & Live Counters
- Organizer Live Dashboard (3.5s Polling)
- Participant Portal & Live Token Generator
- Volunteer Check-In Desk (Accept / Reject Feedback)
- Attendance Reports & Audit History

## 13. Future Enhancements
- QR code scanning via device camera (`html5-qrcode`) on the Volunteer Check-In page
- Automated email confirmations and PDF participation certificates
- Multi-campus / multi-tenant organizer teams
- Optional PostgreSQL migration for multi-region horizontal scaling

---
See [docs/PROJECT_REPORT_AND_VIVA.md](docs/PROJECT_REPORT_AND_VIVA.md) for the complete **Project Report Outline** and **Viva Questions & Answers**.
#   e v e n t s y n c - l i v e - c h e c k i n  
 #   e v e n t s y n c - l i v e - c h e c k i n  
 #   e v e n t s y n c - l i v e - c h e c k i n  
 #   e v e n t s y n c - l i v e - c h e c k i n  
 