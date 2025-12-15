# Claude Development Notes

## Important: Workspace Location

**NEVER work in `/vagrant`!**

- `/vagrant` is a separate workspace on a different branch
- The Python environment imports from `/vagrant` (due to editable install)
- Work in `/home/vagrant/workspace/homework-stackai-*` instead
- Tests run locally may fail due to path conflicts, but CI tests will use the correct code from GitHub
- Always verify changes are committed and pushed to your branch - the CI will test the correct code

## Development Workflow

1. Work in the current workspace: `/home/vagrant/workspace/homework-stackai-*`
2. Make changes and commit to your branch
3. Push to GitHub for PR
4. CI will test the correct code from GitHub (not from `/vagrant`)
5. Don't worry if local pytest fails due to import path issues - focus on the PR

## Why This Matters

The local Python environment has an editable install pointing to `/vagrant`, which means:
- `python -c "import vectordb; print(vectordb.__file__)"` shows `/vagrant/src/...`
- Local tests import from `/vagrant`, not your workspace
- This is a local environment quirk, not a code issue
- GitHub CI tests use the actual PR code and work correctly
