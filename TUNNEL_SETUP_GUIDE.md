# BobSave - Cloudflare Tunnel Deployment Guide

## ✅ What's Been Done

### 1. Domain Updates
All references updated from `bobsave.replit.app` → `bobsave.co.ke`:
- `Where/index.html` (9 replacements)
- `Where/devices.html` (2 replacements)
- `Where/user.html` (2 replacements)
- `Where/billing.html` (2 replacements)
- `Where/sitemap.xml` (5 replacements)
- `Where/robots.txt` (2 replacements)

### 2. Cloudflare Tunnel Infrastructure
- **Tunnel created**: `bobsave` (ID: fd800b71-df54-4caf-aed7-7d5c988c673b)
- **DNS configured**: `bobsave.co.ke` → Cloudflare tunnel
- **Ingress rule**: `bobsave.co.ke` → `http://localhost:5000`
- **DNS propagation verified**: `nslookup bobsave.co.ke` returns Cloudflare IPs (188.114.96.8, 188.114.97.8)

### 3. Configuration File
Created `C:\Users\admin\.cloudflared\config.yml`:
```yaml
tunnel: fd800b71-df54-4caf-aed7-7d5c988c673b
credentials-file: C:\Users\admin\.cloudflared\fd800b71-df54-4caf-aed7-7d5c988c673b.json

ingress:
  - hostname: bobsave.co.ke
    service: http://localhost:5000
    capture_headers: []
    origin_group: public
  - service: http_status:404
```

## 🚀 How to Make Your Site Live

### Step 1: Install cloudflared
```bash
pip install cloudflared
```

### Step 2: Start your Flask app
```bash
cd C:\Users\admin\Downloads\bobsavecom (1)\bobsavecom
python app.py
```
*(Flask runs on http://127.0.0.1:5000)*

### Step 3: Start the tunnel (keep this terminal open)
```bash
cloudflared tunnel run bobsave
```
*Note: This will keep running - don't close this terminal*

### Step 4: Visit your site
Open your browser and go to:
**https://bobsave.co.ke**

✅ Your BobSave site is now publicly accessible via your domain!
✅ HTTPS is automatically provided by Cloudflare
✅ No VPS needed - running from your local machine

## 📋 Tunnel Configuration

Your tunnel config is saved at:
```
C:\Users\admin\.cloudflared\config.yml
```

To recreate the tunnel later:
```bash
cloudflared tunnel create bobsave
cloudflared tunnel route dns bobsave bobsave.co.ke
```

## 🔧 Troubleshooting

**If you get "Connection refused":**
- Ensure Flask is running (check http://127.0.0.1:5000)
- Ensure cloudflared tunnel is running (keep terminal open)

**If DNS doesn't propagate:**
- Wait 5-10 minutes for DNS propagation
- Or run: `cloudflared tunnel route dns bobsave bobsave.co.ke` again

**For production use:**
- Consider using a Process Manager (PM2, systemd) to keep both Flask and cloudflared running
- Or use `cloudflared tunnel --url http://localhost:5000 run bobsave`

## 🌐 What Users Will See

Visitors to `https://bobsave.co.ke` will see:
- Full BobSave device tracking platform
- All HTML pages with your domain
- HTTPS padlock (automatic via Cloudflare)
- All features working (login, device tracking, IMEI lookup, admin panel)

## ⚠️ Important Notes

1. **Both terminals must stay open**: One for Flask, one for cloudflared
2. **SECRET_KEY**: Set environment variable for production: `SECRET_KEY=your_secure_key`
3. **Database**: PostgreSQL must be running and accessible
4. **OpenAI API**: Set `OPENAI_API_KEY` if using AI features
5. **HTTPS**: Required since `SESSION_COOKIE_SECURE=True` in the app

## 🎉 Success Criteria

Your site is live when:
```
✅ nslookup bobsave.co.ke → Cloudflare IPs
✅ https://bobsave.co.ke loads in browser
✅ All pages render correctly (index, login, signup, admin, etc.)
✅ Navigation works (all links point to bobsave.co.ke)
```

---

**Ready to go!** Just start Flask + cloudflared and visit `https://bobsave.co.ke`.