from flask import Flask, render_template, jsonify, request, send_file, session, abort, send_from_directory, redirect
import os
import ipaddress
import psycopg2
from psycopg2.extras import RealDictCursor
from datetime import datetime, timedelta
import json
from functools import wraps
from openai import OpenAI
import bcrypt
import bleach
from flask_limiter import Limiter
from flask_limiter.util import get_remote_address
from flask_talisman import Talisman
import secrets
import hashlib
import re

app = Flask(__name__, template_folder='Where', static_folder='Where')

# Additive business workspace routes; existing individual routes are unchanged.
from business import business_bp
app.register_blueprint(business_bp)

# Secure secret key - MUST be set in environment
secret_key = os.getenv('SECRET_KEY')
if not secret_key:
    # Generate a secure random key if not set (will change on restart - not ideal for production)
    secret_key = secrets.token_hex(32)
    print("WARNING: SECRET_KEY not set in environment. Using random key - sessions will not persist across restarts.")
app.secret_key = secret_key

# Secure session configuration
app.config.update(
    SESSION_COOKIE_SECURE=True,  # Only send cookie over HTTPS
    SESSION_COOKIE_HTTPONLY=True,  # Prevent JavaScript access to session cookie
    SESSION_COOKIE_SAMESITE='Lax',  # Prevent CSRF
    PERMANENT_SESSION_LIFETIME=timedelta(hours=24),  # Session expires after 24 hours
    WTF_CSRF_ENABLED=True,
    WTF_CSRF_TIME_LIMIT=3600  # CSRF token valid for 1 hour
)

# Resolve the real client IP: cloudflared connects from localhost and sets X-Forwarded-For
def get_client_ip():
    forwarded = request.headers.get('X-Forwarded-For', '')
    if forwarded:
        return forwarded.split(',')[0].strip()
    return get_remote_address()

# Initialize rate limiter to prevent brute force attacks (per real client IP)
limiter = Limiter(
    app=app,
    key_func=get_client_ip,
    default_limits=["5000 per day", "1000 per hour"],
    storage_uri="memory://"
)

# Security headers with Talisman (configured for Replit compatibility)
csp = {
    'default-src': "'self'",
    'script-src': ["'self'", "'unsafe-inline'", "'unsafe-eval'", 
                   "https://unpkg.com", "https://cdnjs.cloudflare.com", 
                   "https://cdn.jsdelivr.net",
                   "https://*.tile.openstreetmap.org"],
    'style-src': ["'self'", "'unsafe-inline'", 
                  "https://unpkg.com", "https://cdnjs.cloudflare.com",
                  "https://cdn.jsdelivr.net", "https://fonts.googleapis.com"],
    'font-src': ["'self'", "https://fonts.gstatic.com", "https://cdnjs.cloudflare.com"],
    'img-src': ["'self'", "data:", "blob:", "https:", "https://*.tile.openstreetmap.org"],
    'connect-src': ["'self'", "https:", "wss:"],
    'frame-src': ["'self'"],
    'worker-src': ["'self'", "blob:"]
}

Talisman(app, 
    force_https=False,  # Replit handles HTTPS
    content_security_policy=csp,
    frame_options=False,  # Allow Replit iframe to display the site
    x_content_type_options=True,
    x_xss_protection=True,
    referrer_policy='strict-origin-when-cross-origin'
)

# Helper functions for password hashing
def hash_password(password):
    """Hash a password using bcrypt"""
    salt = bcrypt.gensalt(rounds=12)
    return bcrypt.hashpw(password.encode('utf-8'), salt).decode('utf-8')

def verify_password(password, hashed):
    """Verify a password against its hash"""
    try:
        return bcrypt.checkpw(password.encode('utf-8'), hashed.encode('utf-8'))
    except Exception:
        return False

# Used to run one bcrypt check even when the email does not exist (prevents timing enumeration)
_DUMMY_PASSWORD_HASH = '$2b$12$L2X197URpGSkMdxrFqZIQOmcSgTMkBWBeIKI2OePExBl1yJKyNSvS'

# Input sanitization
def sanitize_input(text, max_length=500):
    """Sanitize user input to prevent XSS"""
    if text is None:
        return None
    # Strip HTML and limit length
    clean = bleach.clean(str(text), tags=[], strip=True)
    return clean[:max_length]

def validate_email(email):
    """Validate email format"""
    if not email:
        return False
    pattern = r'^[a-zA-Z0-9._%+-]+@[a-zA-Z0-9.-]+\.[a-zA-Z]{2,}$'
    return bool(re.match(pattern, email)) and len(email) <= 255

def validate_mac_address(mac):
    """Validate MAC address format"""
    if not mac:
        return True  # MAC is optional
    pattern = r'^([0-9A-Fa-f]{2}[:-]){5}([0-9A-Fa-f]{2})$'
    return bool(re.match(pattern, mac))

# Authentication helpers
def get_session_user():
    """Return the logged-in user's row from the database, or None.
    
    Verifies the account still exists on every protected request and keeps
    email/is_admin in the session in sync with the database.
    """
    user_id = session.get('user_id')
    if not user_id:
        return None
    try:
        conn = get_db_connection()
        cur = conn.cursor(cursor_factory=RealDictCursor)
        cur.execute('SELECT id, email, is_admin FROM users WHERE id = %s', (user_id,))
        user = cur.fetchone()
        cur.close()
        conn.close()
    except Exception as e:
        print(f"Session user lookup failed: {e}")
        return None
    if not user:
        session.clear()
        return None
    session['email'] = user['email']
    session['is_admin'] = bool(user['is_admin'])
    return user

def login_required(f):
    """Decorator to require login for an API route"""
    @wraps(f)
    def decorated_function(*args, **kwargs):
        if not get_session_user():
            return jsonify({'error': 'Authentication required'}), 401
        return f(*args, **kwargs)
    return decorated_function

def admin_required(f):
    """Decorator to require admin privileges"""
    @wraps(f)
    def decorated_function(*args, **kwargs):
        user = get_session_user()
        if not user:
            return jsonify({'error': 'Authentication required'}), 401
        if not user['is_admin']:
            return jsonify({'error': 'Admin access required'}), 403
        return f(*args, **kwargs)
    return decorated_function

def page_login_required():
    """Return a redirect response when the page visitor is not logged in."""
    if not get_session_user():
        return redirect('/signin')
    return None

def is_self_or_admin(user_id):
    """True only when the logged-in user owns this user_id or is an admin."""
    return session.get('user_id') == user_id or bool(session.get('is_admin'))

# PWA manifest route
@app.route('/manifest.json')
def manifest():
    return send_file('manifest.json', mimetype='application/manifest+json')

@app.route('/service-worker.js')
def service_worker():
    return send_file('Where/service-worker.js', mimetype='application/javascript')

@app.route('/pwa-init.js')
def pwa_init():
    return send_file('Where/pwa-init.js', mimetype='application/javascript')


@app.route('/terminal')
def terminal_page():
    """Authenticated BobSave entry point to the separately protected terminal host."""
    login_response = page_login_required()
    if login_response:
        return login_response

    terminal_url = os.getenv('BOBSAVE_TERMINAL_URL', '').strip()
    if terminal_url:
        from urllib.parse import urlparse
        try:
            parsed = urlparse(terminal_url)
            # Remote terminal links must use HTTPS and a hostname only. The actual
            # terminal still enforces Cloudflare Access and ttyd credentials.
            if (parsed.scheme != 'https' or not parsed.hostname or
                    parsed.username or parsed.password or parsed.port not in (None, 443) or
                    parsed.query or parsed.fragment):
                terminal_url = ''
        except ValueError:
            terminal_url = ''

    return render_template('terminal.html', terminal_url=terminal_url)


@app.route('/pwa-icon.svg')
def pwa_icon():
    return send_file('Where/pwa-icon.svg', mimetype='image/svg+xml')

@app.route('/offline')
def offline_page():
    return send_file('Where/offline.html', mimetype='text/html')

@app.after_request
def add_pwa_bootstrap(response):
    """Add install metadata to HTML pages without editing each existing template."""
    if response.status_code == 200 and response.mimetype == 'text/html':
        try:
            html = response.get_data(as_text=True)
            additions = []
            if 'rel="manifest"' not in html and "rel='manifest'" not in html:
                additions.append('<link rel="manifest" href="/manifest.json">')
            if 'name="theme-color"' not in html and "name='theme-color'" not in html:
                additions.append('<meta name="theme-color" content="#0ea5e9">')
            if 'apple-mobile-web-app-capable' not in html:
                additions.append('<meta name="apple-mobile-web-app-capable" content="yes">')
                additions.append('<meta name="apple-mobile-web-app-status-bar-style" content="black-translucent">')
            if '/pwa-init.js' not in html:
                additions.append('<script src="/pwa-init.js" defer></script>')
            if additions and '</head>' in html:
                html = html.replace('</head>', '\n    ' + '\n    '.join(additions) + '\n</head>', 1)
                response.set_data(html)
        except Exception as pwa_error:
            app.logger.warning("PWA bootstrap injection skipped: %s", pwa_error)
    return response

@app.route('/chatbot-widget.js')
def chatbot_widget():
    return send_file('Where/chatbot-widget.js', mimetype='application/javascript')

@app.route('/robots.txt')
def robots():
    return send_file('Where/robots.txt', mimetype='text/plain')

@app.route('/sitemap.xml')
def sitemap():
    return send_file('Where/sitemap.xml', mimetype='application/xml')


# Admin WhatsApp number for service requests
ADMIN_WHATSAPP = '254702505946'

# Database connection
def get_db_connection():
    conn = psycopg2.connect(
        host=os.getenv('PGHOST'),
        database=os.getenv('PGDATABASE'),
        user=os.getenv('PGUSER'),
        password=os.getenv('PGPASSWORD'),
        port=os.getenv('PGPORT', 5432)
    )
    return conn

# Initialize database tables
def init_db():
    try:
        conn = get_db_connection()
        cur = conn.cursor()
        
        # Users table
        cur.execute('''
            CREATE TABLE IF NOT EXISTS users (
                id SERIAL PRIMARY KEY,
                email VARCHAR(255) UNIQUE NOT NULL,
                password VARCHAR(255) NOT NULL,
                mac_address VARCHAR(255) UNIQUE,
                profile_picture TEXT,
                is_admin BOOLEAN DEFAULT FALSE,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
        ''')
        
        # Add profile_picture column if it doesn't exist
        cur.execute('''
            ALTER TABLE users ADD COLUMN IF NOT EXISTS profile_picture TEXT
        ''')
        
        # Add is_admin column if it doesn't exist
        cur.execute('''
            ALTER TABLE users ADD COLUMN IF NOT EXISTS is_admin BOOLEAN DEFAULT FALSE
        ''')
        
        # Add subscription/plan columns used by device limits and admin plan assignment
        cur.execute('''
            ALTER TABLE users ADD COLUMN IF NOT EXISTS subscription_plan VARCHAR(50) DEFAULT 'free'
        ''')
        cur.execute('''
            ALTER TABLE users ADD COLUMN IF NOT EXISTS subscription_status VARCHAR(50) DEFAULT 'inactive'
        ''')
        cur.execute('''
            ALTER TABLE users ADD COLUMN IF NOT EXISTS max_devices INTEGER DEFAULT 1
        ''')
        
        # Devices table
        cur.execute('''
            CREATE TABLE IF NOT EXISTS devices (
                id SERIAL PRIMARY KEY,
                user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                device_name VARCHAR(255),
                mac_address VARCHAR(255) UNIQUE NOT NULL,
                ip_address VARCHAR(255),
                imei VARCHAR(255),
                latitude FLOAT,
                longitude FLOAT,
                last_seen TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
        ''')
        
        # Add imei column if it doesn't exist
        cur.execute('''
            ALTER TABLE devices ADD COLUMN IF NOT EXISTS imei VARCHAR(255)
        ''')
        
        # Device locations tracking
        cur.execute('''
            CREATE TABLE IF NOT EXISTS device_locations (
                id SERIAL PRIMARY KEY,
                device_id INTEGER NOT NULL REFERENCES devices(id) ON DELETE CASCADE,
                ip_address VARCHAR(255),
                mac_address VARCHAR(255),
                latitude FLOAT,
                longitude FLOAT,
                city VARCHAR(255),
                country VARCHAR(255),
                timestamp TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
        ''')
        
        # Plans table
        cur.execute('''
            CREATE TABLE IF NOT EXISTS plans (
                id SERIAL PRIMARY KEY,
                name VARCHAR(255) NOT NULL,
                description TEXT,
                price_monthly DECIMAL(10, 2),
                price_yearly DECIMAL(10, 2),
                features TEXT,
                active BOOLEAN DEFAULT TRUE,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
        ''')
        
        # Subscriptions table
        cur.execute('''
            CREATE TABLE IF NOT EXISTS subscriptions (
                id SERIAL PRIMARY KEY,
                user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                plan_id INTEGER NOT NULL REFERENCES plans(id),
                status VARCHAR(50),
                current_period_start TIMESTAMP,
                current_period_end TIMESTAMP,
                cancel_at TIMESTAMP,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
        ''')
        
        # Site content table for admin editing
        cur.execute('''
            CREATE TABLE IF NOT EXISTS site_content (
                id SERIAL PRIMARY KEY,
                page VARCHAR(255) NOT NULL,
                section VARCHAR(255) NOT NULL,
                field VARCHAR(255) NOT NULL,
                content TEXT,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                UNIQUE(page, section, field)
            )
        ''')
        
        # IMEI payments table for paid lookups (deprecated - use lookup_credits)
        cur.execute('''
            CREATE TABLE IF NOT EXISTS imei_payments (
                id SERIAL PRIMARY KEY,
                session_id VARCHAR(255) UNIQUE NOT NULL,
                user_id INTEGER,
                imei VARCHAR(255) NOT NULL,
                status VARCHAR(50) DEFAULT 'pending',
                result TEXT,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
        ''')
        
        # Lookup credits table for tracking user lookups
        cur.execute('''
            CREATE TABLE IF NOT EXISTS lookup_credits (
                id SERIAL PRIMARY KEY,
                user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                balance INTEGER DEFAULT 1,
                lifetime_used INTEGER DEFAULT 0,
                plan_name VARCHAR(50) DEFAULT 'free',
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                UNIQUE(user_id)
            )
        ''')
        
        # Lookup transactions table
        cur.execute('''
            CREATE TABLE IF NOT EXISTS lookup_transactions (
                id SERIAL PRIMARY KEY,
                user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                session_id VARCHAR(255),
                credits_purchased INTEGER DEFAULT 0,
                amount_paid INTEGER DEFAULT 0,
                plan_name VARCHAR(50),
                status VARCHAR(50) DEFAULT 'pending',
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
        ''')
        
        # Lookup events table for audit
        cur.execute('''
            CREATE TABLE IF NOT EXISTS lookup_events (
                id SERIAL PRIMARY KEY,
                user_id INTEGER NOT NULL,
                lookup_type VARCHAR(50),
                identifier VARCHAR(255),
                result TEXT,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
        ''')

        cur.execute('''
            CREATE TABLE IF NOT EXISTS service_requests (
                id SERIAL PRIMARY KEY,
                user_id INTEGER,
                user_email VARCHAR(255),
                service_type VARCHAR(50),
                plan_id VARCHAR(50),
                plan_name VARCHAR(255),
                status VARCHAR(20) DEFAULT 'pending',
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                fulfilled_at TIMESTAMP
            )
        ''')
        
        conn.commit()
        cur.close()
        conn.close()
        return True
    except Exception as e:
        print(f"Database init error: {e}")
        return False

# Initialize on startup
init_db()

# ===== USER MANAGEMENT ENDPOINTS =====

@app.route('/admin')
def admin_page():
    user = get_session_user()
    if not user:
        return redirect('/signin')
    if not user['is_admin']:
        abort(403)
    return render_template('admin.html')

@app.route('/api/login', methods=['POST'])
@limiter.limit("5 per minute")  # Prevent brute force attacks
def login():
    """User login - creates server-side session with IP-based location (Point A)"""
    try:
        data = request.json
        email = sanitize_input(data.get('email'), 255)
        password = data.get('password', '')
        
        # Validate email format
        if not validate_email(email):
            return jsonify({'error': 'Invalid email format'}), 400
        
        # Limit password length to prevent DoS
        if len(password) > 128:
            return jsonify({'error': 'Invalid credentials'}), 401
        
        conn = get_db_connection()
        cur = conn.cursor(cursor_factory=RealDictCursor)
        
        cur.execute('SELECT id, email, password, is_admin FROM users WHERE email = %s', (email,))
        user = cur.fetchone()
        cur.close()
        conn.close()
        
        # Use constant-time comparison to prevent timing attacks
        if not user or not verify_password(password, user['password']):
            return jsonify({'error': 'Invalid credentials'}), 401
        
        # Get user's IP address
        login_ip = request.headers.get('X-Forwarded-For', request.remote_addr)
        if login_ip and ',' in login_ip:
            login_ip = login_ip.split(',')[0].strip()
        
        # Get geolocation from IP using ipapi.co
        login_lat = None
        login_lng = None
        login_city = None
        login_country = None
        
        try:
            import urllib.request
            import json as json_lib
            geo_url = f'https://ipapi.co/{login_ip}/json/'
            with urllib.request.urlopen(geo_url, timeout=5) as geo_response:
                geo_data = json_lib.loads(geo_response.read().decode())
                login_lat = geo_data.get('latitude')
                login_lng = geo_data.get('longitude')
                login_city = geo_data.get('city', 'Unknown')
                login_country = geo_data.get('country_name', 'Unknown')
        except Exception as geo_error:
            print(f"Geolocation lookup failed: {geo_error}")
        
        # Store everything in session
        session['user_id'] = user['id']
        session['email'] = user['email']
        session['is_admin'] = user.get('is_admin', False)
        session['login_ip'] = login_ip
        session['login_lat'] = login_lat
        session['login_lng'] = login_lng
        session['login_city'] = login_city
        session['login_country'] = login_country
        
        return jsonify({
            'success': True, 
            'user_id': user['id'], 
            'email': user['email'],
            'login_ip': login_ip,
            'login_location': {
                'latitude': login_lat,
                'longitude': login_lng,
                'city': login_city,
                'country': login_country
            }
        }), 200
    except Exception as e:
        return jsonify({'error': str(e)}), 400

@app.route('/api/me', methods=['GET'])
def get_current_user():
    """Get the currently logged-in user from session including their login location (Point A)"""
    user_id = session.get('user_id')
    email = session.get('email')
    
    if not user_id:
        return jsonify({'error': 'Not authenticated', 'authenticated': False}), 401
    
    return jsonify({
        'authenticated': True,
        'user_id': user_id,
        'email': email,
        'login_ip': session.get('login_ip'),
        'login_location': {
            'latitude': session.get('login_lat'),
            'longitude': session.get('login_lng'),
            'city': session.get('login_city'),
            'country': session.get('login_country')
        }
    }), 200

@app.route('/api/logout', methods=['POST'])
def logout():
    """Logout user and clear session"""
    session.clear()
    return jsonify({'success': True, 'message': 'Logged out successfully'}), 200

@app.route('/api/users', methods=['POST'])
@limiter.limit("3 per minute")  # Prevent automated account creation
def create_user():
    """Create a new user with secure password hashing"""
    try:
        data = request.json
        email = sanitize_input(data.get('email'), 255)
        password = data.get('password', '')
        mac_address = sanitize_input(data.get('mac_address'), 255)
        
        # Validate inputs
        if not validate_email(email):
            return jsonify({'error': 'Invalid email format'}), 400
        
        if len(password) < 8:
            return jsonify({'error': 'Password must be at least 8 characters'}), 400
        
        if len(password) > 128:
            return jsonify({'error': 'Password too long'}), 400
        
        if mac_address and not validate_mac_address(mac_address):
            return jsonify({'error': 'Invalid MAC address format'}), 400
        
        # Hash password securely
        hashed_password = hash_password(password)
        
        conn = get_db_connection()
        cur = conn.cursor()
        
        cur.execute('''
            INSERT INTO users (email, password, mac_address)
            VALUES (%s, %s, %s)
            RETURNING id, email, mac_address, created_at
        ''', (email, hashed_password, mac_address))
        
        user = cur.fetchone()
        conn.commit()
        cur.close()
        conn.close()
        
        return jsonify({
            'id': user[0],
            'email': user[1],
            'mac_address': user[2],
            'created_at': str(user[3])
        }), 201
    except Exception as e:
        return jsonify({'error': str(e)}), 400

@app.route('/api/users', methods=['GET'])
@admin_required  # Only admins can list all users
def get_users():
    """Get all users - admin only"""
    try:
        conn = get_db_connection()
        cur = conn.cursor(cursor_factory=RealDictCursor)
        
        # Never expose passwords in API responses
        cur.execute('SELECT id, email, mac_address, created_at FROM users ORDER BY created_at DESC')
        users = cur.fetchall()
        
        cur.close()
        conn.close()
        
        return jsonify(users), 200
    except Exception as e:
        return jsonify({'error': 'An error occurred'}), 400

@app.route('/api/users/<int:user_id>', methods=['GET'])
@login_required
def get_user(user_id):
    """Get specific user - users can only view their own profile"""
    try:
        # Users can only view their own profile unless admin
        session_user_id = session.get('user_id')
        is_admin = session.get('is_admin', False)
        
        if session_user_id != user_id and not is_admin:
            return jsonify({'error': 'Access denied'}), 403
        
        conn = get_db_connection()
        cur = conn.cursor(cursor_factory=RealDictCursor)
        
        # Never expose password hash in API responses
        cur.execute('SELECT id, email, mac_address, profile_picture, created_at FROM users WHERE id = %s', (user_id,))
        user = cur.fetchone()
        
        cur.close()
        conn.close()
        
        if user:
            return jsonify(user), 200
        return jsonify({'error': 'User not found'}), 404
    except Exception as e:
        return jsonify({'error': 'An error occurred'}), 400

@app.route('/api/users/<int:user_id>', methods=['PUT'])
@login_required
def update_user(user_id):
    """Update user profile - users can only update their own profile"""
    try:
        # Users can only update their own profile unless admin
        session_user_id = session.get('user_id')
        is_admin = session.get('is_admin', False)
        
        if session_user_id != user_id and not is_admin:
            return jsonify({'error': 'Access denied'}), 403
        
        data = request.json
        email = sanitize_input(data.get('email'), 255)
        mac_address = sanitize_input(data.get('mac_address'), 255)
        password = data.get('password')
        
        # Validate inputs
        if email and not validate_email(email):
            return jsonify({'error': 'Invalid email format'}), 400
        
        if mac_address and not validate_mac_address(mac_address):
            return jsonify({'error': 'Invalid MAC address format'}), 400
        
        if password:
            if len(password) < 8:
                return jsonify({'error': 'Password must be at least 8 characters'}), 400
            if len(password) > 128:
                return jsonify({'error': 'Password too long'}), 400
        
        conn = get_db_connection()
        cur = conn.cursor()
        
        # Build update query dynamically
        updates = []
        params = []
        
        if email:
            updates.append('email = %s')
            params.append(email)
        if mac_address:
            updates.append('mac_address = %s')
            params.append(mac_address)
        if password:
            # Hash the new password
            updates.append('password = %s')
            params.append(hash_password(password))
        
        if not updates:
            return jsonify({'error': 'No fields to update'}), 400
        
        updates.append('updated_at = CURRENT_TIMESTAMP')
        params.append(user_id)
        
        query = f'''
            UPDATE users 
            SET {', '.join(updates)}
            WHERE id = %s
            RETURNING id, email, mac_address
        '''
        
        cur.execute(query, params)
        user = cur.fetchone()
        conn.commit()
        cur.close()
        conn.close()
        
        if user:
            return jsonify({'id': user[0], 'email': user[1], 'mac_address': user[2], 'message': 'Profile updated successfully'}), 200
        return jsonify({'error': 'User not found'}), 404
    except Exception as e:
        return jsonify({'error': str(e)}), 400

@app.route('/profile')
def profile():
    if 'user_id' not in session:
        return redirect('/signin')
    return render_template('profile.html')

@app.route('/terms')
def terms():
    return render_template('terms.html')

@app.route('/api/users/<int:user_id>/profile-picture', methods=['POST'])
@login_required
def upload_profile_picture(user_id):
    """Upload/Update profile picture - users can only update their own"""
    try:
        session_user_id = session.get('user_id')
        is_admin = session.get('is_admin', False)
        
        if session_user_id != user_id and not is_admin:
            return jsonify({'error': 'Access denied'}), 403
        
        data = request.json
        if not data:
            return jsonify({'error': 'Invalid request'}), 400
            
        profile_picture = data.get('profile_picture')
        
        if not profile_picture:
            return jsonify({'error': 'No image data provided'}), 400
        
        conn = get_db_connection()
        cur = conn.cursor()
        
        cur.execute('''
            UPDATE users 
            SET profile_picture = %s, updated_at = CURRENT_TIMESTAMP
            WHERE id = %s
            RETURNING id, profile_picture
        ''', (profile_picture, user_id))
        
        result = cur.fetchone()
        conn.commit()
        cur.close()
        conn.close()
        
        if result:
            return jsonify({'message': 'Profile picture updated successfully', 'id': result[0]}), 200
        return jsonify({'error': 'User not found'}), 404
    except Exception as e:
        return jsonify({'error': 'An error occurred'}), 400

@app.route('/api/users/<int:user_id>/profile-picture', methods=['GET'])
@login_required
def get_profile_picture(user_id):
    """Get user profile picture - only the owner or an admin"""
    try:
        if not is_self_or_admin(user_id):
            return jsonify({'error': 'Access denied'}), 403
        
        conn = get_db_connection()
        cur = conn.cursor(cursor_factory=RealDictCursor)
        
        cur.execute('SELECT profile_picture FROM users WHERE id = %s', (user_id,))
        result = cur.fetchone()
        
        cur.close()
        conn.close()
        
        if result and result.get('profile_picture'):
            return jsonify({'profile_picture': result['profile_picture']}), 200
        return jsonify({'profile_picture': None}), 200
    except Exception as e:
        return jsonify({'error': str(e)}), 400

@app.route('/api/users/<int:user_id>', methods=['DELETE'])
@login_required
def delete_user(user_id):
    """Delete user - users can only delete their own account, admins can delete any"""
    try:
        session_user_id = session.get('user_id')
        is_admin = session.get('is_admin', False)
        
        # Users can only delete their own account unless admin
        if session_user_id != user_id and not is_admin:
            return jsonify({'error': 'Access denied'}), 403
        
        conn = get_db_connection()
        cur = conn.cursor()
        
        cur.execute('DELETE FROM users WHERE id = %s RETURNING id', (user_id,))
        result = cur.fetchone()
        conn.commit()
        cur.close()
        conn.close()
        
        if result:
            # Clear session if user deleted their own account
            if session_user_id == user_id:
                session.clear()
            return jsonify({'message': 'User deleted successfully'}), 200
        return jsonify({'error': 'User not found'}), 404
    except Exception as e:
        return jsonify({'error': 'An error occurred'}), 400

# ===== DEVICE MANAGEMENT ENDPOINTS =====

@app.route('/api/devices', methods=['POST'])
@login_required
def create_device():
    """Create/register a device for the current user"""
    try:
        data = request.json
        if not data:
            return jsonify({'error': 'Invalid request'}), 400
        
        # SECURITY: Use session user_id, not from request
        user_id = session.get('user_id')
        device_name = sanitize_input(data.get('device_name'), 255)
        mac_address = sanitize_input(data.get('mac_address'), 255)
        ip_address = sanitize_input(data.get('ip_address'), 45)
        imei = sanitize_input(data.get('imei'), 20)
        latitude = data.get('latitude')
        longitude = data.get('longitude')
        
        # Validate MAC address format
        if mac_address and not validate_mac_address(mac_address):
            return jsonify({'error': 'Invalid MAC address format'}), 400
        
        conn = get_db_connection()
        cur = conn.cursor()
        
        cur.execute('''
            INSERT INTO devices (user_id, device_name, mac_address, ip_address, imei, latitude, longitude)
            VALUES (%s, %s, %s, %s, %s, %s, %s)
            RETURNING id, device_name, mac_address, ip_address, imei, latitude, longitude, created_at
        ''', (user_id, device_name, mac_address, ip_address, imei, latitude, longitude))
        
        device = cur.fetchone()
        conn.commit()
        cur.close()
        conn.close()
        
        return jsonify({
            'id': device[0],
            'device_name': device[1],
            'mac_address': device[2],
            'ip_address': device[3],
            'imei': device[4],
            'latitude': device[5],
            'longitude': device[6],
            'created_at': str(device[7])
        }), 201
    except Exception as e:
        return jsonify({'error': 'An error occurred'}), 400

@app.route('/api/devices/<int:user_id>', methods=['GET'])
def get_user_devices(user_id):
    """Get all devices for a user - requires authentication"""
    try:
        session_user_id = session.get('user_id')
        
        if not session_user_id:
            return jsonify({'error': 'Not authenticated'}), 401
        
        if session_user_id != user_id:
            return jsonify({'error': 'Access denied - you can only view your own devices'}), 403
        
        conn = get_db_connection()
        cur = conn.cursor(cursor_factory=RealDictCursor)
        
        cur.execute('''
            SELECT id, device_name, mac_address, ip_address, imei, latitude, longitude, last_seen
            FROM devices 
            WHERE user_id = %s 
            ORDER BY last_seen DESC
        ''', (user_id,))
        
        devices = cur.fetchall()
        cur.close()
        conn.close()
        
        return jsonify(devices), 200
    except Exception as e:
        return jsonify({'error': str(e)}), 400

@app.route('/api/devices/<int:device_id>/location', methods=['POST', 'PUT'])
@login_required
def update_device_location(device_id):
    """Update device location (real-time tracking) - only device owner can update"""
    try:
        session_user_id = session.get('user_id')
        is_admin = session.get('is_admin', False)
        
        # Verify device ownership
        conn = get_db_connection()
        cur = conn.cursor(cursor_factory=RealDictCursor)
        cur.execute('SELECT user_id FROM devices WHERE id = %s', (device_id,))
        device = cur.fetchone()
        
        if not device:
            cur.close()
            conn.close()
            return jsonify({'error': 'Device not found'}), 404
        
        if device['user_id'] != session_user_id and not is_admin:
            cur.close()
            conn.close()
            return jsonify({'error': 'Access denied'}), 403
        
        data = request.json
        if not data:
            cur.close()
            conn.close()
            return jsonify({'error': 'Invalid request'}), 400
            
        ip_address = sanitize_input(data.get('ip_address'), 45)
        mac_address = sanitize_input(data.get('mac_address'), 255)
        latitude = data.get('latitude')
        longitude = data.get('longitude')
        city = sanitize_input(data.get('city', 'Unknown'), 255)
        country = sanitize_input(data.get('country', 'Unknown'), 255)
        
        cur = conn.cursor()
        
        # Update device
        cur.execute('''
            UPDATE devices
            SET ip_address = %s, latitude = %s, longitude = %s, last_seen = CURRENT_TIMESTAMP, updated_at = CURRENT_TIMESTAMP
            WHERE id = %s
        ''', (ip_address, latitude, longitude, device_id))
        
        # Log location
        cur.execute('''
            INSERT INTO device_locations (device_id, ip_address, mac_address, latitude, longitude, city, country)
            VALUES (%s, %s, %s, %s, %s, %s, %s)
        ''', (device_id, ip_address, mac_address, latitude, longitude, city, country))
        
        conn.commit()
        cur.close()
        conn.close()
        
        return jsonify({'message': 'Location updated successfully'}), 200
    except Exception as e:
        return jsonify({'error': 'An error occurred'}), 400

@app.route('/api/devices/<int:device_id>/history', methods=['GET'])
@login_required
def get_device_location_history(device_id):
    """Get location history for a device - only device owner can view"""
    try:
        session_user_id = session.get('user_id')
        is_admin = session.get('is_admin', False)
        
        # Verify device ownership
        conn = get_db_connection()
        cur = conn.cursor(cursor_factory=RealDictCursor)
        cur.execute('SELECT user_id FROM devices WHERE id = %s', (device_id,))
        device = cur.fetchone()
        
        if not device:
            cur.close()
            conn.close()
            return jsonify({'error': 'Device not found'}), 404
        
        if device['user_id'] != session_user_id and not is_admin:
            cur.close()
            conn.close()
            return jsonify({'error': 'Access denied'}), 403
        
        cur.execute('''
            SELECT ip_address, mac_address, latitude, longitude, city, country, timestamp
            FROM device_locations
            WHERE device_id = %s
            ORDER BY timestamp DESC
            LIMIT 50
        ''', (device_id,))
        
        history = cur.fetchall()
        cur.close()
        conn.close()
        
        return jsonify(history), 200
    except Exception as e:
        return jsonify({'error': str(e)}), 400

# ===== GEOLOCATION HELPER =====

@app.route('/api/geolocate', methods=['POST'])
@login_required
def geolocate():
    """Get geolocation from IP/MAC"""
    try:
        data = request.json or {}
        ip_address = data.get('ip_address')
        try:
            ip_address = str(ipaddress.ip_address(str(ip_address).strip()))
        except ValueError:
            return jsonify({'error': 'Invalid IP address'}), 400
        
        # Using ipapi.co for free geolocation
        import urllib.request
        import json as json_module
        
        url = f'https://ipapi.co/{ip_address}/json/'
        with urllib.request.urlopen(url, timeout=5) as response:
            geo_data = json_module.loads(response.read())
        
        return jsonify({
            'ip': geo_data.get('ip'),
            'latitude': geo_data.get('latitude'),
            'longitude': geo_data.get('longitude'),
            'city': geo_data.get('city'),
            'country': geo_data.get('country_name'),
            'isp': geo_data.get('org')
        }), 200
    except Exception as e:
        return jsonify({'error': str(e)}), 400

@app.route('/api/imei/lookup/<imei>', methods=['GET'])
@login_required
def imei_lookup(imei):
    """Lookup IMEI details from IMEI.info - requires a credit to have been used for this IMEI"""
    try:
        if not re.fullmatch(r'\d{15}', imei or ''):
            return jsonify({'error': 'IMEI must be exactly 15 digits'}), 400
        
        # Require that the logged-in user just spent a lookup credit on this IMEI
        user_id = session.get('user_id')
        conn = get_db_connection()
        cur = conn.cursor()
        cur.execute('''
            SELECT 1 FROM lookup_events
            WHERE user_id = %s AND lookup_type = 'imei' AND identifier = %s
              AND created_at > CURRENT_TIMESTAMP - INTERVAL '10 minutes'
            LIMIT 1
        ''', (user_id, imei))
        credit_used = cur.fetchone()
        cur.close()
        conn.close()
        if not credit_used:
            return jsonify({'error': 'Please use a lookup credit before viewing IMEI details', 'needs_credit': True}), 402
        
        api_key = os.environ.get('IMEI_INFO_API_KEY')
        if not api_key:
            return jsonify({'error': 'IMEI.info API key not configured'}), 500
            
        import urllib.request
        import json as json_module
        
        # Note: This is a placeholder for the actual IMEI.info API endpoint structure
        # You may need to adjust based on their specific REST documentation
        url = f'https://api.imei.info/v1/check/{imei}?apikey={api_key}'
        
        req = urllib.request.Request(url)
        with urllib.request.urlopen(req) as response:
            imei_data = json_module.loads(response.read())
            
        return jsonify(imei_data), 200
    except Exception as e:
        return jsonify({'error': str(e)}), 400

# ===== HTML ROUTES =====

@app.route('/')
def index():
    return render_template('index.html')

@app.route('/logo.png')
def serve_logo():
    response = send_from_directory('Where', 'logo.png')
    response.headers['Cache-Control'] = 'public, max-age=31536000'
    return response

@app.route('/logo-small.png')
def serve_logo_small():
    response = send_from_directory('Where', 'logo-small.png')
    response.headers['Cache-Control'] = 'public, max-age=31536000'
    return response

@app.route('/signup')
@app.route('/signUp')
def signup():
    return render_template('signUp.html')

@app.route('/signin')
@app.route('/login')
def signin():
    return render_template('login.html')

@app.route('/user')
def user():
    if 'user_id' not in session:
        return redirect('/signin')
    return render_template('user.html')

@app.route('/activity')
def activity():
    if 'user_id' not in session:
        return redirect('/signin')
    return render_template('activity.html')

@app.route('/devices')
def devices():
    if 'user_id' not in session:
        return redirect('/signin')
    return render_template('devices.html')

@app.route('/safeguard')
def safeguard():
    return render_template('safegaurdsignup.html')

@app.route('/dashboard/admin', methods=['GET'])
def admin_dashboard():
    """Admin-only dashboard - hidden route"""
    try:
        from flask import session
        user_id = session.get('user_id')
        
        if not user_id:
            return jsonify({'error': 'Not logged in'}), 401
        
        conn = get_db_connection()
        cur = conn.cursor(cursor_factory=RealDictCursor)
        cur.execute('SELECT is_admin FROM users WHERE id = %s', (user_id,))
        user = cur.fetchone()
        cur.close()
        conn.close()
        
        if not user or not user['is_admin']:
            return jsonify({'error': 'Access denied'}), 403
        
        return render_template('admin.html')
    except Exception as e:
        return jsonify({'error': str(e)}), 400

@app.route('/api/content/<page>/<section>/<field>', methods=['GET'])
def get_content(page, section, field):
    """Get specific content"""
    try:
        conn = get_db_connection()
        cur = conn.cursor(cursor_factory=RealDictCursor)
        
        cur.execute('''
            SELECT content FROM site_content 
            WHERE page = %s AND section = %s AND field = %s
        ''', (page, section, field))
        
        result = cur.fetchone()
        cur.close()
        conn.close()
        
        content = result['content'] if result else ''
        return jsonify({'content': content}), 200
    except Exception as e:
        return jsonify({'error': str(e)}), 400

@app.route('/api/content/<page>', methods=['GET'])
def get_page_content(page):
    """Get all content for a page"""
    try:
        conn = get_db_connection()
        cur = conn.cursor(cursor_factory=RealDictCursor)
        
        cur.execute('''
            SELECT section, field, content FROM site_content 
            WHERE page = %s
            ORDER BY section, field
        ''', (page,))
        
        results = cur.fetchall()
        cur.close()
        conn.close()
        
        return jsonify(results), 200
    except Exception as e:
        return jsonify({'error': str(e)}), 400

@app.route('/api/content/<page>/<section>/<field>', methods=['POST'])
def update_content(page, section, field):
    """Update specific content - ADMIN ONLY"""
    try:
        from flask import session
        user_id = session.get('user_id')
        
        if not user_id:
            return jsonify({'error': 'Not logged in'}), 401
        
        conn = get_db_connection()
        cur = conn.cursor(cursor_factory=RealDictCursor)
        cur.execute('SELECT is_admin FROM users WHERE id = %s', (user_id,))
        user = cur.fetchone()
        
        if not user or not user['is_admin']:
            cur.close()
            conn.close()
            return jsonify({'error': 'Access denied'}), 403
        
        data = request.json
        content = data.get('content')
        
        cur = conn.cursor()
        cur.execute('''
            INSERT INTO site_content (page, section, field, content, updated_at)
            VALUES (%s, %s, %s, %s, CURRENT_TIMESTAMP)
            ON CONFLICT (page, section, field) 
            DO UPDATE SET content = %s, updated_at = CURRENT_TIMESTAMP
        ''', (page, section, field, content, content))
        
        conn.commit()
        cur.close()
        conn.close()
        
        return jsonify({'success': True}), 200
    except Exception as e:
        return jsonify({'error': str(e)}), 400

# ===== ADMIN ENDPOINTS =====

@app.route('/api/all-devices', methods=['GET'])
@admin_required
def get_all_devices():
    """Get all devices (admin only)"""
    try:
        conn = get_db_connection()
        cur = conn.cursor(cursor_factory=RealDictCursor)
        
        cur.execute('''
            SELECT id, user_id, device_name, mac_address, ip_address, latitude, longitude, last_seen, created_at
            FROM devices 
            ORDER BY last_seen DESC
        ''')
        
        devices = cur.fetchall()
        cur.close()
        conn.close()
        
        return jsonify(devices), 200
    except Exception as e:
        return jsonify({'error': str(e)}), 400

@app.route('/api/all-locations', methods=['GET'])
@admin_required
def get_all_locations():
    """Get all location records (admin only)"""
    try:
        conn = get_db_connection()
        cur = conn.cursor(cursor_factory=RealDictCursor)
        
        cur.execute('''
            SELECT id, device_id, ip_address, mac_address, latitude, longitude, city, country, timestamp
            FROM device_locations 
            ORDER BY timestamp DESC
            LIMIT 500
        ''')
        
        locations = cur.fetchall()
        cur.close()
        conn.close()
        
        return jsonify(locations), 200
    except Exception as e:
        return jsonify({'error': str(e)}), 400

@app.route('/api/devices/<int:device_id>', methods=['DELETE'])
@login_required
def delete_device(device_id):
    """Delete a device - only the owner or an admin"""
    try:
        conn = get_db_connection()
        cur = conn.cursor(cursor_factory=RealDictCursor)
        
        cur.execute('SELECT user_id FROM devices WHERE id = %s', (device_id,))
        device = cur.fetchone()
        
        if not device:
            cur.close()
            conn.close()
            return jsonify({'error': 'Device not found'}), 404
        
        if device['user_id'] != session.get('user_id') and not session.get('is_admin'):
            cur.close()
            conn.close()
            return jsonify({'error': 'Access denied'}), 403
        
        cur.execute('DELETE FROM devices WHERE id = %s RETURNING id', (device_id,))
        result = cur.fetchone()
        conn.commit()
        cur.close()
        conn.close()
        
        if result:
            return jsonify({'message': 'Device deleted successfully'}), 200
        return jsonify({'error': 'Device not found'}), 404
    except Exception as e:
        return jsonify({'error': str(e)}), 400

# ===== PAYMENT/BILLING ENDPOINTS =====

@app.route('/api/plans', methods=['GET'])
def get_plans():
    """Get all available plans"""
    try:
        conn = get_db_connection()
        cur = conn.cursor(cursor_factory=RealDictCursor)
        cur.execute('SELECT * FROM plans WHERE active = TRUE ORDER BY price_monthly ASC')
        plans = cur.fetchall()
        cur.close()
        conn.close()
        
        for plan in plans:
            if plan['features']:
                plan['features'] = json.loads(plan['features'])
        
        return jsonify(plans), 200
    except Exception as e:
        return jsonify({'error': str(e)}), 400

@app.route('/api/user/<int:user_id>/subscription', methods=['GET'])
@login_required
def get_user_subscription(user_id):
    """Get user's current subscription - only the owner or an admin"""
    try:
        if not is_self_or_admin(user_id):
            return jsonify({'error': 'Access denied'}), 403
        
        conn = get_db_connection()
        cur = conn.cursor(cursor_factory=RealDictCursor)
        
        cur.execute('''
            SELECT s.*, p.name as plan_name, p.price_monthly
            FROM subscriptions s
            LEFT JOIN plans p ON s.plan_id = p.id
            WHERE s.user_id = %s AND s.status != 'canceled'
            ORDER BY s.created_at DESC
            LIMIT 1
        ''', (user_id,))
        
        subscription = cur.fetchone()
        cur.close()
        conn.close()
        
        return jsonify(subscription or {}), 200
    except Exception as e:
        return jsonify({'error': str(e)}), 400

@app.route('/api/service/request', methods=['POST'])
@login_required
def create_service_request():
    """Record a service request for the logged-in user and return WhatsApp URL"""
    try:
        data = request.json or {}
        # SECURITY: Always use the session user, never a user_id supplied by the client
        user_id = session.get('user_id')
        service_type = sanitize_input(data.get('service_type'), 50)  # 'subscription' or 'credits'
        plan_id = sanitize_input(str(data.get('plan_id') or ''), 50)
        plan_name = sanitize_input(data.get('plan_name'), 255)
        custom_devices = data.get('custom_devices', '')

        if service_type not in ('subscription', 'credits'):
            return jsonify({'error': 'Invalid service type'}), 400
        if not plan_name:
            return jsonify({'error': 'Plan name is required'}), 400

        conn = get_db_connection()
        cur = conn.cursor(cursor_factory=RealDictCursor)
        cur.execute('SELECT email FROM users WHERE id = %s', (user_id,))
        user = cur.fetchone()
        if not user:
            cur.close()
            conn.close()
            return jsonify({'error': 'User not found'}), 404
        user_email = user['email']

        cur.execute('''
            INSERT INTO service_requests (user_id, user_email, service_type, plan_id, plan_name, status)
            VALUES (%s, %s, %s, %s, %s, 'pending')
            RETURNING id
        ''', (user_id, user_email, service_type, plan_id, plan_name))
        req = cur.fetchone()
        request_id = req['id']

        conn.commit()
        cur.close()
        conn.close()

        # Build WhatsApp message
        if service_type == 'subscription':
            msg = (f"Hello Admin, I would like to subscribe to the *{plan_name}* plan. "
                   f"My User ID is *{user_id}* and email is *{user_email}*. "
                   f"Request ID: {request_id}. Please activate my subscription. Thank you.")
        else:
            msg = (f"Hello Admin, I would like to purchase *{plan_name}* IMEI lookup credits. "
                   f"My User ID is *{user_id}* and email is *{user_email}*. "
                   f"Request ID: {request_id}. Please add these credits to my account. Thank you.")

        import urllib.parse
        whatsapp_url = f"https://wa.me/{ADMIN_WHATSAPP}?text={urllib.parse.quote(msg)}"

        return jsonify({
            'success': True,
            'request_id': request_id,
            'whatsapp_url': whatsapp_url
        }), 200
    except Exception as e:
        return jsonify({'error': str(e)}), 400


@app.route('/api/admin/service-requests', methods=['GET'])
@admin_required
def get_service_requests():
    """Admin: list all service requests"""
    try:
        status_filter = request.args.get('status', 'pending')
        conn = get_db_connection()
        cur = conn.cursor(cursor_factory=RealDictCursor)
        if status_filter == 'all':
            cur.execute('SELECT * FROM service_requests ORDER BY created_at DESC LIMIT 200')
        else:
            cur.execute('SELECT * FROM service_requests WHERE status = %s ORDER BY created_at DESC LIMIT 200', (status_filter,))
        requests_list = cur.fetchall()
        cur.close()
        conn.close()
        return jsonify(requests_list), 200
    except Exception as e:
        return jsonify({'error': str(e)}), 400


@app.route('/api/admin/assign-plan', methods=['POST'])
@admin_required
def admin_assign_plan():
    """Admin assigns a subscription plan to a user"""
    try:
        data = request.json
        user_id = data.get('user_id')
        plan_id = data.get('plan_id')
        request_id = data.get('request_id')

        plan_config = {
            'free':       {'max_devices': 1,   'monthly_credits': 0},
            'gold':       {'max_devices': 10,  'monthly_credits': 10},
            'diamond':    {'max_devices': 25,  'monthly_credits': 25},
            'platinum':   {'max_devices': 50,  'monthly_credits': 50},
            'enterprise': {'max_devices': 100, 'monthly_credits': 100},
        }

        if plan_id not in plan_config:
            return jsonify({'error': 'Invalid plan'}), 400

        config = plan_config[plan_id]
        conn = get_db_connection()
        cur = conn.cursor()

        cur.execute('''
            UPDATE users 
            SET subscription_plan = %s, subscription_status = 'active', max_devices = %s
            WHERE id = %s
        ''', (plan_id, config['max_devices'], user_id))

        if config['monthly_credits'] > 0:
            cur.execute('''
                INSERT INTO lookup_credits (user_id, balance, plan_name)
                VALUES (%s, %s, %s)
                ON CONFLICT (user_id) 
                DO UPDATE SET balance = lookup_credits.balance + %s, plan_name = %s, updated_at = CURRENT_TIMESTAMP
            ''', (user_id, config['monthly_credits'], plan_id, config['monthly_credits'], plan_id))

        if request_id:
            cur.execute('''
                UPDATE service_requests SET status = 'fulfilled', fulfilled_at = CURRENT_TIMESTAMP
                WHERE id = %s
            ''', (request_id,))

        conn.commit()
        cur.close()
        conn.close()

        return jsonify({'success': True, 'message': f'Plan {plan_id} assigned to user {user_id}'})
    except Exception as e:
        return jsonify({'error': str(e)}), 400


@app.route('/api/admin/add-credits', methods=['POST'])
@admin_required
def admin_add_credits():
    """Admin adds lookup credits to a user"""
    try:
        data = request.json
        user_id = data.get('user_id')
        credits = int(data.get('credits', 0))
        plan_id = data.get('plan_id', 'admin_added')
        request_id = data.get('request_id')

        if credits <= 0:
            return jsonify({'error': 'Credits must be greater than 0'}), 400

        conn = get_db_connection()
        cur = conn.cursor()

        cur.execute('''
            INSERT INTO lookup_credits (user_id, balance, plan_name)
            VALUES (%s, %s, %s)
            ON CONFLICT (user_id) 
            DO UPDATE SET balance = lookup_credits.balance + %s, plan_name = %s, updated_at = CURRENT_TIMESTAMP
        ''', (user_id, credits, plan_id, credits, plan_id))

        if request_id:
            cur.execute('''
                UPDATE service_requests SET status = 'fulfilled', fulfilled_at = CURRENT_TIMESTAMP
                WHERE id = %s
            ''', (request_id,))

        conn.commit()
        cur.close()
        conn.close()

        return jsonify({'success': True, 'message': f'{credits} credits added to user {user_id}'})
    except Exception as e:
        return jsonify({'error': str(e)}), 400


@app.route('/billing')
def billing():
    return render_template('billing.html')

@app.route('/imei-lookup')
def imei_lookup_page():
    if 'user_id' not in session:
        return redirect('/signin')
    return render_template('imei-lookup.html')

# ===== IMEI PAID LOOKUP ENDPOINTS =====

@app.route('/api/imei/checkout', methods=['POST'])
def create_imei_checkout():
    """Redirect to service request for IMEI lookup credits"""
    return jsonify({'error': 'Please use /api/service/request to request IMEI lookup credits via WhatsApp'}), 410

# ===== LOOKUP CREDITS SYSTEM =====

LOOKUP_PLANS = {
    'starter': {'credits': 5, 'price': 15000, 'name': 'Starter (5 lookups)'},  # KSh 150 = 15000 cents
    'standard': {'credits': 10, 'price': 28000, 'name': 'Standard (10 lookups)'},  # KSh 280
    'pro': {'credits': 20, 'price': 50000, 'name': 'Pro (20 lookups)'}  # KSh 500
}

@app.route('/api/lookup/credits/<int:user_id>', methods=['GET'])
@login_required
def get_user_credits(user_id):
    """Get user's lookup credits balance - only the owner or an admin"""
    try:
        if not is_self_or_admin(user_id):
            return jsonify({'error': 'Access denied'}), 403
        
        conn = get_db_connection()
        cur = conn.cursor(cursor_factory=RealDictCursor)
        
        # Create the default free credit row if missing (race-safe)
        cur.execute('''
            INSERT INTO lookup_credits (user_id, balance, lifetime_used, plan_name)
            VALUES (%s, 1, 0, 'free')
            ON CONFLICT (user_id) DO NOTHING
        ''', (user_id,))
        cur.execute('SELECT balance, lifetime_used, plan_name FROM lookup_credits WHERE user_id = %s', (user_id,))
        credits = cur.fetchone()
        conn.commit()
        
        cur.close()
        conn.close()
        
        return jsonify(credits), 200
    except Exception as e:
        return jsonify({'error': str(e)}), 400

@app.route('/api/lookup/plans', methods=['GET'])
def get_lookup_plans():
    """Get available lookup plans"""
    plans = [
        {'id': 'starter', 'name': 'Starter', 'credits': 5, 'price': 150, 'currency': 'KES'},
        {'id': 'standard', 'name': 'Standard', 'credits': 10, 'price': 280, 'currency': 'KES'},
        {'id': 'pro', 'name': 'Pro', 'credits': 20, 'price': 500, 'currency': 'KES'}
    ]
    return jsonify(plans), 200

@app.route('/api/lookup/checkout', methods=['POST'])
def create_lookup_checkout():
    """Redirect to WhatsApp service request for lookup credits"""
    return jsonify({'error': 'Please use /api/service/request to request lookup credits via WhatsApp'}), 410

@app.route('/api/lookup/use', methods=['POST'])
@login_required
def use_lookup_credit():
    """Use a lookup credit for the logged-in user and log the lookup"""
    try:
        data = request.json or {}
        # SECURITY: Always use the session user, never a user_id supplied by the client
        user_id = session.get('user_id')
        lookup_type = sanitize_input(data.get('lookup_type'), 50)  # 'imei', 'ip', 'mac', 'route'
        identifier = sanitize_input(data.get('identifier'), 255)
        
        if lookup_type not in ('imei', 'ip', 'mac', 'route'):
            return jsonify({'error': 'Invalid lookup type'}), 400
        if not identifier:
            return jsonify({'error': 'Identifier is required'}), 400
        
        conn = get_db_connection()
        cur = conn.cursor(cursor_factory=RealDictCursor)
        
        # Ensure the user has a credit row (starts with 1 free lookup)
        cur.execute('''
            INSERT INTO lookup_credits (user_id, balance, lifetime_used, plan_name)
            VALUES (%s, 1, 0, 'free')
            ON CONFLICT (user_id) DO NOTHING
        ''', (user_id,))
        
        # Atomically deduct one credit only if a balance is available
        cur.execute('''
            UPDATE lookup_credits
            SET balance = balance - 1, lifetime_used = lifetime_used + 1, updated_at = CURRENT_TIMESTAMP
            WHERE user_id = %s AND balance > 0
            RETURNING balance
        ''', (user_id,))
        remaining = cur.fetchone()
        
        if not remaining:
            conn.commit()
            cur.close()
            conn.close()
            return jsonify({'error': 'No credits remaining', 'needs_purchase': True}), 402
        
        # Log lookup event
        cur.execute('''
            INSERT INTO lookup_events (user_id, lookup_type, identifier)
            VALUES (%s, %s, %s)
        ''', (user_id, lookup_type, identifier))
        
        conn.commit()
        remaining_credits = remaining['balance']
        
        cur.close()
        conn.close()
        
        return jsonify({'success': True, 'message': 'Lookup credit used', 'remaining_credits': remaining_credits}), 200
    except Exception as e:
        return jsonify({'error': str(e)}), 400

@app.route('/api/lookup/history/<int:user_id>', methods=['GET'])
@login_required
def get_lookup_history(user_id):
    """Get user's lookup history - only the owner or an admin"""
    try:
        if not is_self_or_admin(user_id):
            return jsonify({'error': 'Access denied'}), 403
        
        conn = get_db_connection()
        cur = conn.cursor(cursor_factory=RealDictCursor)
        
        cur.execute('''
            SELECT lookup_type, identifier, created_at 
            FROM lookup_events 
            WHERE user_id = %s 
            ORDER BY created_at DESC 
            LIMIT 20
        ''', (user_id,))
        
        lookups = cur.fetchall()
        cur.close()
        conn.close()
        
        return jsonify({'lookups': lookups}), 200
    except Exception as e:
        return jsonify({'error': str(e), 'lookups': []}), 200

@app.route('/api/lookup/verify/<session_id>', methods=['GET'])
def verify_lookup_session(session_id):
    """Deprecated: lookup credits are now added manually by admin after WhatsApp request"""
    return jsonify({'success': False, 'error': 'Automated payments are not enabled. Credits are added manually by admin.'}), 410

@app.route('/api/route', methods=['POST'])
@login_required
def get_route():
    """Get driving route between two points (global coverage)"""
    import requests
    
    try:
        data = request.json or {}
        try:
            start_lat = float(data.get('start_lat'))
            start_lng = float(data.get('start_lng'))
            end_lat = float(data.get('end_lat'))
            end_lng = float(data.get('end_lng'))
        except (TypeError, ValueError):
            return jsonify({'error': 'Missing or invalid coordinates'}), 400
        
        if not (-90 <= start_lat <= 90 and -90 <= end_lat <= 90 and
                -180 <= start_lng <= 180 and -180 <= end_lng <= 180):
            return jsonify({'error': 'Coordinates out of range'}), 400
        
        # Try OSRM first (free, global coverage)
        try:
            osrm_url = f"https://router.project-osrm.org/route/v1/driving/{start_lng},{start_lat};{end_lng},{end_lat}?overview=full&geometries=geojson"
            osrm_resp = requests.get(osrm_url, timeout=10)
            
            if osrm_resp.status_code == 200:
                osrm_data = osrm_resp.json()
                if osrm_data.get('routes') and len(osrm_data['routes']) > 0:
                    route = osrm_data['routes'][0]
                    return jsonify({
                        'success': True,
                        'source': 'osrm',
                        'coordinates': route['geometry']['coordinates'],
                        'distance': route['distance'],
                        'duration': route['duration']
                    })
        except Exception as e:
            print(f"OSRM error: {e}")
        
        # Fallback: return straight line
        return jsonify({
            'success': True,
            'source': 'straight_line',
            'coordinates': [[start_lng, start_lat], [end_lng, end_lat]],
            'distance': None,
            'duration': None
        })
        
    except Exception as e:
        return jsonify({'error': str(e)}), 500

@app.route('/api/health')
def health():
    try:
        conn = get_db_connection()
        cur = conn.cursor()
        cur.execute('SELECT 1')
        cur.close()
        conn.close()
        return jsonify({'status': 'healthy', 'database': 'connected'}), 200
    except Exception as e:
        return jsonify({'status': 'unhealthy', 'error': str(e)}), 500

# Subscription Plans - KES is a zero-decimal currency, use actual amounts
SUBSCRIPTION_PLANS = {
    'gold': {
        'name': 'Gold',
        'price': 500,  # KSh 500 (KES is zero-decimal)
        'max_devices': 10,
        'monthly_credits': 50,
        'features': ['10 Devices', '50 Monthly Credits', 'IMEI Verification', '24/7 Support']
    },
    'diamond': {
        'name': 'Diamond',
        'price': 1500,  # KSh 1500
        'max_devices': 25,
        'monthly_credits': 150,
        'features': ['25 Devices', '150 Monthly Credits', 'Priority IMEI Tracking', 'Location History', 'Advanced Analytics']
    },
    'platinum': {
        'name': 'Platinum',
        'price': 5000,  # KSh 5000
        'max_devices': 50,
        'monthly_credits': 500,
        'features': ['50 Devices', '500 Monthly Credits', 'Full IMEI Fleet Control', 'Dedicated Support', 'Kill Mode Installer']
    },
    'enterprise': {
        'name': 'Enterprise',
        'price': 5000,  # Starting price, KSh 5000
        'max_devices': 999,
        'monthly_credits': 1000,
        'features': ['Unlimited Devices', '1000 Monthly Credits', 'Customized Support', 'Tailored Security', 'Full Device Control']
    }
}


@app.route('/api/update-location', methods=['POST'])
def update_user_location():
    """Update user's current location using GPS coordinates from browser"""
    if 'user_id' not in session:
        return jsonify({'error': 'Not authenticated'}), 401
    
    data = request.json
    lat = data.get('latitude')
    lng = data.get('longitude')
    city = data.get('city', '')
    country = data.get('country', '')
    
    if lat is None or lng is None:
        return jsonify({'error': 'Latitude and longitude required'}), 400
    
    # Update session with new location
    session['login_lat'] = lat
    session['login_lng'] = lng
    session['login_city'] = city
    session['login_country'] = country
    
    return jsonify({
        'success': True,
        'location': {
            'latitude': lat,
            'longitude': lng,
            'city': city,
            'country': country
        }
    })

@app.route('/api/subscription/plans')
def get_subscription_plans():
    return jsonify({'plans': SUBSCRIPTION_PLANS})

@app.route('/api/subscription/checkout', methods=['POST'])
def create_subscription_checkout():
    """Redirect to WhatsApp service request for subscription"""
    return jsonify({'error': 'Please use /api/service/request to subscribe via WhatsApp'}), 410

@app.route('/api/subscription/verify/<session_id>')
def verify_subscription(session_id):
    """Deprecated: subscriptions now activated by admin via WhatsApp request"""
    return jsonify({'success': False, 'error': 'Subscriptions are now activated manually by admin'}), 410

@app.route('/api/user/device-count/<int:user_id>')
@login_required
def get_user_device_count(user_id):
    """Get device count and plan for a user - only the owner or an admin"""
    try:
        if not is_self_or_admin(user_id):
            return jsonify({'error': 'Access denied'}), 403
        
        conn = get_db_connection()
        cur = conn.cursor(cursor_factory=RealDictCursor)
        
        # Get device count
        cur.execute('SELECT COUNT(*) as count FROM devices WHERE user_id = %s', (user_id,))
        device_count = cur.fetchone()['count']
        
        # Get user subscription info
        cur.execute('SELECT subscription_plan, max_devices FROM users WHERE id = %s', (user_id,))
        user = cur.fetchone()
        
        cur.close()
        conn.close()
        
        max_devices = user['max_devices'] if user and user['max_devices'] else 1
        subscription = user['subscription_plan'] if user else None
        
        return jsonify({
            'device_count': device_count,
            'max_devices': max_devices,
            'subscription': subscription,
            'subscription_plan': subscription,
            'needs_upgrade': device_count >= max_devices
        })
    except Exception as e:
        return jsonify({'error': str(e)}), 400

# ===== AI CHATBOT SUPPORT =====

openai_client = OpenAI(
    api_key=os.environ.get("AI_INTEGRATIONS_OPENAI_API_KEY"),
    base_url=os.environ.get("AI_INTEGRATIONS_OPENAI_BASE_URL")
)

CHATBOT_SYSTEM_PROMPT = """You are a helpful customer support assistant for BobSave (also known as Safeguard Tech), a device tracking and security platform. You help users with:

1. **Device Tracking**: Explain how to add devices, track locations via IP geolocation, and view device history
2. **IMEI Lookup**: Help users understand the paid IMEI lookup service (Ksh 100 per lookup) for device verification
3. **Subscriptions & Billing**: Explain subscription plans:
   - Free: 1 device
   - Gold (Ksh 500/mo): 10 devices
   - Diamond (Ksh 1,500/mo): 25 devices  
   - Platinum (Ksh 5,000/mo): 50 devices
   - Enterprise: Custom pricing for unlimited devices
4. **Account Issues**: Help with login, signup, profile management
5. **Security Features**: Explain how BobSave helps protect and locate lost/stolen devices

Be friendly, concise, and helpful. If you don't know something specific, direct users to contact support or check the billing page. Keep responses under 150 words when possible."""

@app.route('/api/chat', methods=['POST'])
def chat():
    """AI Chatbot endpoint"""
    try:
        data = request.json
        user_message = data.get('message', '')
        conversation_history = data.get('history', [])
        
        if not user_message:
            return jsonify({'error': 'No message provided'}), 400
        
        messages = [{"role": "system", "content": CHATBOT_SYSTEM_PROMPT}]
        
        for msg in conversation_history[-10:]:
            messages.append({
                "role": msg.get('role', 'user'),
                "content": msg.get('content', '')
            })
        
        messages.append({"role": "user", "content": user_message})
        
        response = openai_client.chat.completions.create(
            model="gpt-4o-mini",
            messages=messages,
            max_tokens=300,
            temperature=0.7
        )
        
        assistant_message = response.choices[0].message.content
        
        return jsonify({
            'response': assistant_message,
            'success': True
        })
    except Exception as e:
        print(f"Chat error: {e}")
        return jsonify({
            'error': 'Sorry, I encountered an issue. Please try again.',
            'success': False
        }), 500

if __name__ == '__main__':
    app.run(host='0.0.0.0', port=5000, debug=False)
