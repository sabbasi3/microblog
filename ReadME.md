# Microblog

A multilingual, full-featured microblogging web application built with Flask, SQLAlchemy, HTML, JavaScript, and Elasticsearch.

Check it out at: 
Prod: https://blog.prod.safanabbasi.com
Prod2: https://blog.safanabbasi.com 

prod2 is hosted on AWS Lightsail andis not running elasticsearch so the search bar will not work

---

## Features

- User registration, login, and profile management
- Password reset via email
- Follow/unfollow users and see posts from followed users
- Edit your own posts and confirm permanent deletion from Home, Explore, profiles, or search
- Full-text search powered by Elasticsearch
- Multilingual support (English, Spanish, Urdu)
- Post translation using Microsoft Translator API
- Responsive Bootstrap 5 UI
- Background task processing with Redis and RQ
- Email notifications for admins and users
- Error logging and reporting
- REST API endpoints
- Docker support for deployment

---

## Project Structure

```
.
├── app/
│   ├── api/            # REST API blueprint
│   ├── auth/           # Authentication blueprint
│   ├── errors/         # Error handlers blueprint
│   ├── main/           # Main application blueprint
│   ├── static/         # Static files
│   ├── templates/      # Jinja2 templates
│   ├── translations/   # Babel translations
│   ├── __init__.py     # App factory and extensions
│   ├── cli.py          # CLI commands for translations
│   ├── email.py        # Email sending utilities
│   ├── models.py       # SQLAlchemy models
│   ├── search.py       # Elasticsearch integration
│   ├── tasks.py        # Background task definitions
│   └── translate.py    # Microsoft Translator integration
├── config.py           # Configuration
├── microblog.py        # App entry point
├── reindex_posts.py    # Script to reindex posts in Elasticsearch
├── send_email.py       # Script to send a test email
├── tests.py            # Unit tests
├── .env                # Environment variables
├── .flaskenv           # Flask environment variables
├── .gitignore
├── app.db              # SQLite database
├── logs/               # Log files
├── migrations/         # Database migrations
├── safanvenv/          # Virtual environment (Windows)
├── safanvenv_wsl/      # Virtual environment (WSL/Linux)
└── requirements.txt    # Python dependencies
```

### About Blueprints

A **Flask blueprint** is a way to organize a group of related routes, templates, and static files.  
Blueprints make it easier to structure large applications by splitting functionality into reusable, modular components (such as authentication, API, error handling, etc.).  
Each blueprint can be developed independently and then registered with the main application.

In this project, you’ll find blueprints for:
- `main/` – main site routes
- `auth/` – authentication (login, register, etc.)
- `api/` – REST API endpoints
- `errors/` – custom error pages

For more details, see the [Flask documentation on blueprints](https://flask.palletsprojects.com/en/latest/blueprints/).
---

## Setup

### 1. Clone the repository

```sh
git clone <your-repo-url>
cd microblog
```

### 2. Create a virtual environment

#### **On Linux/macOS (recommended):**
```sh
python3 -m venv venv
source venv/bin/activate
```

#### **On Windows (Command Prompt):**
```sh
python -m venv venv
venv\Scripts\activate
```

#### **On WSL2:**
```sh
python3 -m venv venv
source venv/bin/activate
```

### 3. Install dependencies

```sh
pip install -r requirements.txt
```

### 4. Set environment variables

Create a `.env` file in the project root with the following content (edit values as needed):

```
SECRET_KEY=your-secret-key
MAIL_SERVER=smtp.sendgrid.net
MAIL_PORT=587
MAIL_USE_TLS=True
MAIL_USERNAME=apikey
MAIL_PASSWORD=your-sendgrid-api-key
MAIL_DEFAULT_SENDER=contact@yourdomain.com
ADMINS=your-email@example.com
POSTS_PER_PAGE=5
LANGUAGES=en,es,ur_PK
MS_TRANSLATOR_KEY=your-microsoft-translator-key
ELASTICSEARCH_URL=http://localhost:9200
DATABASE_URL=sqlite:///absolute/path/to/app.db
REDIS_URL=redis://
```

> **Tip:** For SQLite, use an absolute path for `DATABASE_URL` that matches your OS (e.g., `sqlite:////home/username/microblog/app.db` on Linux/WSL2).

### 5. Initialize the database

```sh
flask init  # Only needed the first time to set up migrations
flask db migrate -m "Initial migration"
flask db upgrade
```

### 6. Update the database after model changes

Whenever you make changes to your models (add, remove, or modify fields), run:

```sh
flask db migrate -m "Describe your change"
flask db upgrade
```

This will generate a new migration script and apply it to your database.

---

### 7. (Optional) Reindex existing posts for search

```sh
python reindex_posts.py
```

### 8. Run Redis server (for background tasks)

```sh
redis-server
```

### 9. Start the RQ worker (in a new terminal)

```sh
source venv/bin/activate  # or safanvenv_wsl/bin/activate
rq worker microblog-tasks
```

### 10. Run the application

```sh
flask run
```

---

### 11. Deploy the application

There are several ways to deploy the Flask app, depending on needs and resources:

1. **Self-host on a home server:**  
    Run the app on your own hardware and expost it to the inernet using port forwarding or a secure tunneling service like Cloudflare Tunnel. This gives you full control and is suitable for production if you secure your server properly.
2. **Cloud platforms (Fly.io, Render):**  
    Use Fly.io or Render (but no ElasticSearch)
    Both Fly.io and Render offer easy deployment for Flask apps with free tiers. Note that managed Elasticsearch is not available on these free plans, but they are great for most other features and background tasks.
3. **Run on Docker Containers:**
   Package your app and its dependencies using Docker. You can then deploy it to any cloud provider, VPS, or even your local machine. This approach is portable and production-friendly.
4. **Heroku:**  
    Heroku is beginner-friendly and supports Flask out of the box. However, background workers or add-ons may costs more.

> **Tip:** For production deployments, always use HTTPS, configure environment variables securely, and consider using a managed database and Redis service.

## Testing

Run the unit tests with:

```sh
python tests.py
```

The test harness uses in-memory SQLite, disables Elasticsearch, and refuses
schema creation/deletion on file-backed or remote engines. Regression tests
verify that a disposable application database remains untouched. Route tests use
real CSRF tokens and mock search hooks; Redis, email, and translation services
are not required.

To run only post-management tests:

```sh
python -m unittest tests.PostManagementCase
```

Post editing preserves the author and creation timestamp, refreshes the detected
language, and accepts the same nonblank 1-140 character content as creation.
Edit and Delete controls appear only on your posts; server-side ownership checks
also protect both pages and submissions. Cancel leaves the post unchanged, and
successful changes return to your profile. Concurrent edits use the last
successful write, without edit history or an edited badge.

Deletion is immediate and permanent after confirmation: there is no undo,
retention, or audit trail. It removes the database row from feeds, profiles, and
future exports, but cannot recall previously exported or emailed copies. No
post-management API or database migration is included.

Search updates use the existing ORM hooks **after** the database commits. If
Elasticsearch fails, the error remains observable and no success message is
shown, but the edit/deletion can already be committed while search remains stale.
There is no automatic retry or atomic database/search transaction. Tests cover
this failure with mocks; deployments using Elasticsearch should additionally
smoke-test edits/deletions and search refresh against their live service.

---

## Search & Translation

- **Search:** Requires a running Elasticsearch instance (e.g., via Docker).
- **Translation:** Requires a valid Microsoft Translator API key.

---

**Note:**  
- For translation/localization commands, see [`app/cli.py`](app/cli.py).
- For more details on configuration, see [`config.py`](config.py).

## Technologies Used

**Languages & Frameworks**
- Python 3
- Flask (web framework)
- Jinja2 (templating)
- JavaScript (frontend interactivity)
- HTML5, CSS3 (Bootstrap 5 UI)

**Database & ORM**
- SQLite (development)
- MySQL (production option)
- SQLAlchemy (ORM)
- Flask-SQLAlchemy

**Authentication & Security**
- Flask-Login (user sessions)
- Flask-WTF (forms & CSRF protection)
- Werkzeug (password hashing)
- Flask-HTTPAuth (API authentication)
- JWT (password reset tokens)

**Internationalization & Localization**
- Flask-Babel (translations)
- Babel (message extraction/compilation)
- Microsoft Translator API (post translation)
- Langdetect (language detection)

**Background Tasks & Messaging**
- Redis (message broker)
- RQ (background task queue)
- Flask-Mail (email sending)
- SendGrid (transactional email)

**Search**
- Elasticsearch (full-text search)
- elasticsearch-py (Python client)

**API**
- REST API (Flask blueprints)

**Testing & Utilities**
- unittest (Python standard library)
- Flask-Migrate (database migrations)
- Alembic (migration engine)
- python-dotenv (environment variables)
- requests (HTTP client)

**Deployment & DevOps**
- Docker (containerization)
- Gunicorn (production WSGI server)
- Bash (automation scripts)
- Nginx (reverse proxy, if used)
- AWS Lightsail (production hosting)
- Let's Encrypt (SSL certificates)

**Other**
- Bootstrap 5 (responsive UI)
- Gravatar (user avatars)
- Logging (RotatingFileHandler, SMTPHandler)
- Git & GitHub (version control)


---
## License

This project is licensed under the MIT License.
