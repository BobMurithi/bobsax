# BobSave

## Overview

BobSave is a real-time device tracking and security platform that allows users to monitor devices via IP address geolocation and optional IMEI lookup. The application provides a dashboard for viewing device locations on interactive maps with Point A to Point B routing, activity logging, billing/subscription management, paid IMEI lookup service, and administrative controls. It's built as a Progressive Web App (PWA) enabling installation on mobile and desktop devices.

## Recent Changes (January 2026)

### Visual Bug Fixes (January 13, 2026)
- **Route Fixes**: Fixed 404 errors on /signUp and /login pages by adding case-insensitive route aliases
- **Color Consistency**: Standardized billing page to use cyan (#00C6FF) color scheme for package titles, prices, selected states (Enterprise package keeps distinctive yellow/orange styling)
- **Form Improvements**: Added autocomplete attributes to all login/signup/profile forms to improve browser autofill and remove console warnings
- **Mobile Navigation**: Added hamburger menus to all dashboard pages with consistent cyan styling
- **Admin Panel**: Added close button to mobile sidebar for better navigation

### Security Hardening (January 11, 2026)
- **Password Security**: All passwords now hashed with bcrypt (12 rounds)
- **Removed Backdoor**: Eliminated hardcoded fallback password vulnerability
- **Rate Limiting**: Login (5/min), signup (3/min) to prevent brute force attacks
- **Session Security**: Secure cookies (HttpOnly, SameSite=Lax, Secure)
- **Security Headers**: CSP, X-Frame-Options, X-Content-Type-Options, HSTS via Flask-Talisman
- **Input Validation**: All user inputs sanitized with bleach and validated
- **Authorization**: All API endpoints protected with authentication and ownership checks
- **Admin Protection**: Admin endpoints require is_admin=True
- **Migration Script**: `migrate_passwords.py` created to hash existing plaintext passwords

### Previous Updates
- Subscription plans now include monthly credits:
  - Gold: 50 credits/month
  - Diamond: 150 credits/month
  - Platinum: 500 credits/month
  - Enterprise: 1000 credits/month
- Credits required to view device locations (no credits = no location shown)
- After subscription purchase, user is redirected to Devices page with credits added
- Added "Update My Location" GPS button on Dashboard and Devices pages
  - Users can update their location using browser GPS for more accurate positioning
  - Fixes issue where IP-based login location was inaccurate
  - Updates session location and map marker in real-time
- Improved billing page payment section:
  - "MOST POPULAR" badge on Diamond plan
  - WhatsApp request flow — users select a plan and notify admin via WhatsApp
- Full SEO optimization for all major search engines (Google, Bing, DuckDuckGo, Yahoo, Yandex, Baidu):
  - Enhanced meta tags (title, description, keywords, robots directives)
  - Open Graph tags for Facebook/social sharing
  - Twitter Card tags for Twitter sharing
  - JSON-LD structured data (WebSite, SoftwareApplication, Organization, FAQPage schemas)
  - robots.txt for crawler guidance
  - sitemap.xml for search engine indexing
  - Canonical URLs on all pages
  - Kenya geo-targeting meta tags
- Added AI-powered customer support chatbot (powered by OpenAI via Replit AI Integrations)
  - Floating chat bubble on all main pages (landing, dashboard, devices, billing, activity, profile)
  - Helps users with device tracking, subscriptions, billing questions, and account issues
  - Context-aware responses about BobSave features and pricing
- Re-added MAC address tracking as OPTIONAL with disclaimer about random MAC addresses
- Implemented tiered credit-based pricing system:
  - First lookup: FREE
  - Starter: 5 lookups for KSh 150
  - Standard: 10 lookups for KSh 280
  - Pro: 20 lookups for KSh 500
- Fixed route blueline display using HTTPS OSRM endpoint
- Added Point A (user location) to Point B (device location) routing with distance/time calculations
- Added high-accuracy GPS location tracking via browser geolocation API
- Created lookup_credits, lookup_transactions, and lookup_events tables for credit system
- Added device limit trigger: prompts subscription upgrade when users try to add more than 1 device (free tier)
- Subscription plans activated via WhatsApp request to admin:
  - Gold: KSh 500/mo - 10 devices
  - Diamond: KSh 1,500/mo - 25 devices  
  - Platinum: KSh 5,000/mo - 50 devices
  - Enterprise: Custom pricing - Unlimited devices
- Added subscription_plan, subscription_status, max_devices columns to users table

## User Preferences

Preferred communication style: Simple, everyday language.

## System Architecture

### Frontend Architecture
- **Template Engine**: Static HTML files served from the `Where/` directory
- **Styling**: Embedded CSS within each HTML file using a consistent dark theme (gradient backgrounds with cyan/teal accent colors)
- **Mapping**: Leaflet.js with routing capabilities via leaflet-routing-machine
- **PWA Support**: Service worker for offline caching, manifest.json for installability

### Backend Architecture
- **Framework**: Flask (Python) serving as both API server and static file server
- **Routing**: Flask routes serve HTML templates and handle API endpoints
- **Template/Static Directory**: Both templates and static files are served from the `Where/` folder

### Data Storage
- **Database**: PostgreSQL using psycopg2 for connection
- **Connection**: Environment variables (PGHOST, PGDATABASE, PGUSER, PGPASSWORD, PGPORT)
- **Schema**: Users table with fields for email, password, MAC address, profile picture, admin status, and timestamps

### Authentication & Security
- **Password Hashing**: bcrypt with 12 rounds (salt automatically generated)
- **Session Management**: Secure Flask sessions with HttpOnly, SameSite=Lax cookies
- **Rate Limiting**: Flask-Limiter prevents brute force attacks
- **Security Headers**: Flask-Talisman adds CSP, HSTS, X-Frame-Options
- **Input Sanitization**: bleach library strips HTML from user inputs
- **User Fields**: Email/password authentication with MAC address binding
- **Admin Access**: Boolean flag in users table for admin privileges
- **Authorization**: All sensitive endpoints verify user ownership or admin status

### Key Pages
| Route | Purpose |
|-------|---------|
| `/` | Landing page (index.html) |
| `/login` | User login |
| `/signUp` | User registration |
| `/user` | User dashboard with map |
| `/devices` | Device management with IP-based location tracking |
| `/imei-lookup` | Paid IMEI lookup service (Ksh 100 per lookup) |
| `/activity` | Activity logging |
| `/billing` | Subscription and payment management |
| `/profile` | User profile settings |
| `/admin` | Admin panel |

## External Dependencies

### Python Packages
- **Flask 3.0.0**: Web framework
- **psycopg2-binary 2.9.9**: PostgreSQL database adapter
- **bcrypt**: Password hashing
- **flask-limiter**: Rate limiting
- **flask-talisman**: Security headers (CSP, HSTS, etc.)
- **flask-wtf**: CSRF protection
- **bleach**: Input sanitization

### Frontend Libraries (CDN)
- **Leaflet 1.9.4**: Interactive mapping
- **Leaflet Routing Machine 3.2.12**: Route calculation and display
- **Leaflet Control Geocoder**: Address search functionality

### External Services
- **WhatsApp**: Service activation requests sent to admin (+254702505946)
- **PostgreSQL**: Database (requires PG* environment variables)
- **IP Geolocation**: Used for device location tracking (implementation in frontend)

### Environment Variables Required
```
PGHOST - PostgreSQL host
PGDATABASE - Database name
PGUSER - Database user
PGPASSWORD - Database password
PGPORT - Database port (default: 5432)
SECRET_KEY - Flask session secret
IMEI_INFO_API_KEY - IMEI.info API key (optional, for carrier-grade IMEI lookup)
```

## Tracking Approach
- **Primary**: IP address geolocation using ipapi.co free API
- **User Location**: Browser Geolocation API with high accuracy GPS (fallback to IP)
- **Optional IMEI**: Credit-based lookup service — credits requested via WhatsApp, added by admin
- **Routing**: Leaflet Routing Machine for Point A to Point B directions