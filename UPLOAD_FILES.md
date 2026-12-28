# How to Upload Files to Your Safeguard Tech Project

## Method 1: Using Replit's File Uploader (Easiest)

1. **Open your Replit project**
2. **Look at the left sidebar** - you'll see the "Files" panel with a folder tree
3. **Right-click on the `Where/` folder** (where your HTML files are stored)
4. **Select "Upload file"** or look for an upload icon
5. **Choose the file(s) from your computer** and they'll be automatically added to your project

## Method 2: Drag and Drop

1. Open Replit and navigate to the Files panel
2. Locate the `Where/` folder
3. **Drag your HTML/CSS/JS files directly into the folder** in the Files panel
4. Your files will upload automatically

## Method 3: Using Terminal Commands

If you have files on your machine, you can use Replit's command line:

```bash
# This shows how to move files (you can use after uploading via other means)
cp /path/to/file.html Where/
```

## File Structure

Your files should go into the **`Where/`** folder:

```
Where/
├── login.html          ✓
├── signUp.html         ✓
├── user.html           ✓
├── devices.html        ✓
├── activity.html       ✓
├── pricing.html        ✓
├── billing.html        ✓
├── admin.html          ✓
└── (your custom pages here)
```

## Supported File Types

- **HTML**: `.html`, `.htm`
- **CSS**: `.css` (can be embedded in HTML or separate)
- **JavaScript**: `.js` (can be embedded in HTML or separate)
- **Images**: `.png`, `.jpg`, `.jpeg`, `.gif`, `.svg`
- **Fonts**: `.woff`, `.woff2`, `.ttf`

## After Uploading

Once you've uploaded your files to the `Where/` folder, they'll automatically be served by your Flask app! 

- Access them at URLs like: `/filename` (without the .html extension in many cases)
- Or directly: `/filename.html`

## Example

If you upload `contact.html` to the `Where/` folder:
- It will be accessible at: `https://your-domain/contact`
- The app will automatically route it through Flask's template renderer

---

**Questions?** All your pages are already integrated with the backend API, so they'll automatically work with your device tracking, payments, and user management system! 🚀
