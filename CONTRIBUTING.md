# Contributing to PdfToSpeech

We welcome contributions! Follow these steps:

1. Fork the repository.
2. Create a feature branch: `git checkout -b feature/your-feature`.
3. Make changes, add tests, and update documentation.
4. Commit changes: `git commit -m "feat: your feature description"`.
5. Push to your fork: `git push origin feature/your-feature`.
6. Open a pull request against `main`.

Ensure code passes `ruff format --check`, `ruff check`, and tests (`pytest`).

## Running the conversion tests

From the repository root, use Python 3.14 and the development dependencies.

```bash
python -m pip install -e ".[dev]"
python -m pytest --cov=pdf_to_speech --cov-report=term-missing
```

The tests generate temporary PDFs and exercise the command line through text extraction.
They mock gTTS and pyttsx3, so they need neither a network connection nor a system speech driver.
They check what each engine receives, without producing or checking actual audio.
