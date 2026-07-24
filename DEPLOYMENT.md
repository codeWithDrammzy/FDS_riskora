# Deployment Guide

## Local Development

```bash
git clone <repo-url> && cd FDS
python -m venv venv
venv\Scripts\activate          # Windows
# source venv/bin/activate    # Linux/Mac
pip install -r requirements.txt
cp .env.example .env           # then edit .env with real values
python manage.py migrate
python manage.py createsuperuser
python manage.py runserver
```

## Environment Variables

All secrets and environment-specific settings live in `.env` (never committed).

| Variable | Description |
|---|---|
| `DEBUG` | `True` for local, `False` for production |
| `SECRET_KEY` | Django secret key (50+ chars, random) |
| `ALLOWED_HOSTS` | Comma-separated hostnames |
| `CSRF_TRUSTED_ORIGINS` | Comma-separated origins with scheme (`https://...`) |
| `VAPID_PRIVATE_KEY` | Web push VAPID private key |
| `VAPID_PUBLIC_KEY` | Web push VAPID public key |
| `VAPID_CLAIM_EMAIL` | Contact email for VAPID (`mailto:...`) |

Copy `.env.example` to `.env` and fill in production values before deploying.

## Deploying to PythonAnywhere

1. Open a Bash console on PythonAnywhere and clone your repo:
   ```bash
   git clone <repo-url> ~/FDS && cd ~/FDS
   ```

2. Create and activate a virtualenv:
   ```bash
   python3.12 -m venv ~/venvs/fds
   source ~/venvs/fds/bin/activate
   ```

3. Install dependencies:
   ```bash
   pip install -r requirements.txt
   ```

4. Create `.env` with production values:
   ```bash
   cp .env.example .env
   ```
   Edit `.env` and set:
   - `DEBUG=False`
   - `SECRET_KEY=<random 50+ char string>`
   - `ALLOWED_HOSTS=<your-username>.pythonanywhere.com`
   - `CSRF_TRUSTED_ORIGINS=https://<your-username>.pythonanywhere.com`
   - Real VAPID keys

5. Run migrations and collectstatic:
   ```bash
   python manage.py migrate
   python manage.py collectstatic --noinput
   ```

6. Create a superuser:
   ```bash
   python manage.py createsuperuser
   ```

7. In the PythonAnywhere **Web** tab:
   - Set the **Working directory** to `/home/<username>/FDS`
   - Set the **Source code** to `/home/<username>/FDS`
   - In the **WSGI configuration file**, replace the contents with:
     ```python
     import sys
     project_home = '/home/<username>/FDS'
     if project_home not in sys.path:
         sys.path.insert(0, project_home)
     from config.wsgi import application
     ```
   - Set the **Virtualenv** to `/home/<username>/venvs/fds`

8. Click **Reload** on the Web tab.

## Running Tests

```bash
python manage.py test
```

## collectstatic

`collectstatic` copies all app static files into `staticfiles/`. PythonAnywhere
serves this directory via the Web tab static files configuration. Run it after
every deployment or static file change:

```bash
python manage.py collectstatic --noinput
```
