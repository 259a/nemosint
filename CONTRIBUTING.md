# Contributing

For a bug report, include your nemOSINT version, OS, Python version, and a minimal reproduction. Use a public topic and redact credentials and private session details.

Create a branch from `main`, keep each pull request focused, and describe how you verified it. Link relevant issues and document changes to CLI flags, report formats, or setup. For a terminal interface change, include a screenshot with a sample topic.

```sh
python -m pip install -e ".[dev]"
python -m pytest -q
nemosint --help
```

The test suite uses fixtures and test doubles for requests. Keep tests runnable without an NVIDIA API key or live DuckDuckGo access. Before merging, review the diff, verify the PR checks, and record user-facing changes in the changelog.

Git tags use `vMAJOR.MINOR.PATCH`. Update the package metadata and package version together in a release PR. Tag the merged commit and publish the corresponding changelog entry in GitHub Releases. See the [roadmap](ROADMAP.md) for versioning and milestones.
