# BobSave Quick Start - Cloudflare Tunnel

## 🎯 Goal: Launch bobsave.co.ke without a VPS

Using Cloudflare Tunnel (cloudflared) to make your local Flask app publicly accessible.

---

## ✅ Completed Setup

### Domain Updates Done
All 22+ references updated from `bobsave.replit.app` → `bobsave.co.ke`

### Tunnel Configuration Created
`C:\Users\admin\.cloudflared\config.yml` set up to forward `bobsave.co.ke` → `localhost:5000`

### DNS Propagation Verified
`bobsave.co.ke` resolves to Cloudflare's network (188.114.96.8, 188.114.97.8)

---

## 🚀 Two-Step Launch

### Step 1: Start Flask App
```cmd
cd C:\Users\admin\Downloads\bobsavecom (1)\bobsavecom
python -c "import os; os.environ['OPENAI_API_KEY']='test'; os.environ['SECRET_KEY']='test_key'; exec(open('app.py').read())"
```
*Flask starts on http://127.0.0.1:5000*

### Step 2: Start Cloudflare Tunnel
```cmd
cloudflared tunnel run bobsave
```
*Keep this terminal open - it creates the public URL*

### Step 3: Visit Your Site
Open browser and go to:
**https://bobsave.co.ke**

---

## 📁 Key Files

| File | Purpose |
|------|---------|
| `bobsavecom/TUNNEL_SETUP_GUIDE.md` | Full setup instructions |
| `bobsavecom/QUICK_START.md` | This file - quick reference |
| `bobsavecom\Where\index.html` | Main page (domain updated) |
| `bobsavecom\bobsavecom\app.py` | Flask backend |
| `C:\Users\admin\.cloudflared\config.yml` | Tunnel config |

---

## 🔧 Environment Variables (Optional but Recommended)

Set these before running Flask:

```cmd
set SECRET_KEY=your_very_secure_random_key_here
set PGHOST=your_postgresql_host
set PGDATABASE=bobsave_db
set PGUSER=your_db_user
set PGPASSWORD=your_db_password
set OPENAI_API_KEY=your_openai_key  # if using AI features
```

---

## ❓ Need Help?

**Common issues:**
- "Connection refused" → Make sure Flask is running first
- DNS not propagating → Wait 5-10 minutes, or re-run `cloudflared tunnel route dns bobsave bobsave.co.ke`
- 404 errors → Ensure tunnel is running (stay in that terminal!)

**Success:** Visit `https://bobsave.co.ke` and see your BobSave site live!

---

**Done by:** Cloudflare tunnel setup + domain updates
**Domain:** bobsave.co.ke
**Method:** No VPS needed - local tunnel