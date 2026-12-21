# Contributing

Issues and pull requests are welcome, especially reports of where a tool gave a wrong "passed".

```bash
pip install -e .
python -m unittest discover -s tests
```

- Keep the package free of runtime dependencies.
- Every behaviour change needs a test. Tests must not use the network beyond localhost.
- A check that cannot run must fail or say so; it must never report success.
