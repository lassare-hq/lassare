# Lassare Public Documentation

**Last Updated**: 2026-03-06
**Status**: Current

---

**Public-facing documentation for Lassare Gateway end users**

---

## Overview

This directory contains the **public documentation** for Lassare Gateway, designed for:
- AI agent developers integrating Lassare
- End users building HITL workflows
- SDK users (Python/JavaScript)

---

## Documentation Structure

```
docs/
├── index.md                    # Home page
├── getting-started/
│   └── quickstart.md          # 30-minute integration guide
├── api/
│   ├── overview.md            # API overview
│   └── reference.md           # Complete API reference
├── sdks/
│   ├── python.md              # Python SDK documentation
│   └── javascript.md          # JavaScript SDK documentation
└── guides/
    ├── webhooks.md            # Webhook integration guide
    └── troubleshooting.md     # Common issues and solutions
```

---

## Building the Documentation

### Prerequisites

Install MkDocs and dependencies:

```bash
pip install mkdocs-material mkdocs-minify-plugin
```

### Local Development

Start a local development server with live reload:

```bash
mkdocs serve
```

Then open [http://127.0.0.1:8000](http://127.0.0.1:8000) in your browser.

**Live Reload**: Edit any `.md` file in `docs/` and changes appear automatically.

---

### Build Static Site

Generate a static HTML site:

```bash
mkdocs build
```

Output: `site/` directory with static HTML, CSS, JS

---

## Deployment Options

### Option 1: GitHub Pages (Recommended)

**Deploy to GitHub Pages**:

```bash
# First-time setup
mkdocs gh-deploy --force

# Subsequent deployments
mkdocs gh-deploy
```

**Result**: Documentation available at `https://stooj.github.io/lassare/`

**Custom Domain**: Create `docs/CNAME` file:
```
docs.lassare.com
```

Then configure DNS:
```
CNAME  docs.lassare.com  stooj.github.io
```

---

### Option 2: Netlify

1. **Connect GitHub repository** to Netlify
2. **Build settings**:
   - Build command: `mkdocs build`
   - Publish directory: `site`
3. **Deploy**

**Custom Domain**: Configure in Netlify dashboard

---

### Option 3: AWS S3 + CloudFront

```bash
# Build site
mkdocs build

# Sync to S3
aws s3 sync site/ s3://docs.lassare.com --delete

# Invalidate CloudFront cache
aws cloudfront create-invalidation \
  --distribution-id E1234567890 \
  --paths "/*"
```

---

### Option 4: Vercel

```bash
# Install Vercel CLI
npm install -g vercel

# Deploy
vercel --prod
```

---

## Customization

### Theme Configuration

Edit `mkdocs.yml`:

```yaml
theme:
  name: material
  palette:
    primary: indigo
    accent: indigo
  features:
    - navigation.tabs
    - navigation.instant
    - search.suggest
```

See [Material for MkDocs](https://squidfunk.github.io/mkdocs-material/) for all options.

---

### Custom CSS

Create `docs/stylesheets/extra.css`:

```css
:root {
  --md-primary-fg-color: #3B48CC;
  --md-accent-fg-color: #FF9900;
}
```

---

### Custom JavaScript

Create `docs/javascripts/extra.js`:

```javascript
document.addEventListener('DOMContentLoaded', function() {
  // Custom JavaScript here
});
```

---

## Adding New Pages

1. **Create Markdown file**:
   ```bash
   echo "# New Page" > docs/guides/new-page.md
   ```

2. **Add to navigation** in `mkdocs.yml`:
   ```yaml
   nav:
     - Guides:
       - Webhooks: guides/webhooks.md
       - New Page: guides/new-page.md
   ```

3. **Preview**:
   ```bash
   mkdocs serve
   ```

---

## Writing Tips

### Use Admonitions

```markdown
!!! note "Pro Tip"
    Use webhooks for real-time notifications instead of polling.

!!! warning "Important"
    Always verify HMAC signatures to prevent webhook spoofing.

!!! danger "Security"
    Never hardcode secrets in your code.
```

Renders as styled callout boxes.

---

### Use Code Tabs

```markdown
=== "Python"
    ```python
    client = LassareClient(api_key="lsk_...")
    ```

=== "JavaScript"
    ```javascript
    const client = new LassareClient({ apiKey: 'lsk_...' });
    ```
```

Renders as tabbed code blocks.

---

### Use Mermaid Diagrams

```markdown
```mermaid
graph LR
    Agent --> API
    API --> Slack
    Slack --> Human
```
```

Renders as interactive diagrams.

---

## CI/CD Integration

### GitHub Actions

Create `.github/workflows/docs.yml`:

```yaml
name: Deploy Docs

on:
  push:
    branches: [main]
    paths:
      - 'docs/**'
      - 'mkdocs.yml'

jobs:
  deploy:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v3
      - uses: actions/setup-python@v4
        with:
          python-version: 3.x
      - run: pip install mkdocs-material mkdocs-minify-plugin
      - run: mkdocs gh-deploy --force
```

**Result**: Docs automatically deploy on every push to `main`.

---

## Maintenance

### Update Dependencies

```bash
pip install --upgrade mkdocs-material mkdocs-minify-plugin
```

### Check for Broken Links

```bash
mkdocs build --strict
```

Fails if any internal links are broken.

---

### Preview Before Deployment

```bash
# Build and serve locally
mkdocs build
python -m http.server 8000 --directory site/
```

Open [http://localhost:8000](http://localhost:8000) to preview exactly what users will see.

---

## Support

For documentation issues:
- **Email**: [support@lassare.com](mailto:support@lassare.com)
- **GitHub Issues**: [github.com/lassare-hq/docs/issues](https://github.com/lassare-hq/docs/issues)

---

## License

Documentation content is licensed under [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/).
