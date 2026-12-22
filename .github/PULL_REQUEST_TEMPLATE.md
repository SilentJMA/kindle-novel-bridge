# Pull request

## Summary

<!-- What changed and why? -->

## Verification

- [ ] `python -m pytest tests/ -q` (170 passed)
- [ ] `bash scripts/smoke-web-ui.sh`
- [ ] `node --check ui/app.js` when the UI changed
- [ ] Screenshots updated for visible UI changes

## Checklist

- [ ] No credentials, PATs, private IPs, hostnames, personal paths, or library
      files are included.
- [ ] Existing behavior, labels, confirmation prompts, and smoke markers are
      preserved.
- [ ] Documentation and the license/third-party notices are still accurate.
- [ ] The change is GPL-3.0-or-later compatible.
