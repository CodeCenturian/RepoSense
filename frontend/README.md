# RepoSense frontend

Run the FastAPI backend first using the [root README](../README.md), then start
Next.js from this directory.

```bash
npm ci
npm run dev
```

Open http://localhost:3000. The default API URL is http://localhost:8000.
Set `NEXT_PUBLIC_API_URL` in `.env.local` to use a different API. Production
builds export static files to `out`.

```bash
npm run lint
npm run build
```

See the [root README](../README.md) for Cloudflare Pages deployment settings.
