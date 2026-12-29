#!/usr/bin/env python3
"""
Tests for PdfToSpeech.
"""

import logging
import sys
from pathlib import Path
from unittest.mock import call, patch

import pytest
from pypdf import PdfWriter
from pypdf.errors import PdfReadError
from pypdf.generic import ContentStream, DictionaryObject, NameObject

from pdf_to_speech import __version__, extract_pdf_text, main


@pytest.fixture
def pdf_file(tmp_path):
    """Create a temporary PDF file."""
    pdf_path = tmp_path / "test.pdf"
    output_path = tmp_path / "test.mp3"
    writer = PdfWriter()
    writer.add_blank_page(width=72, height=72)
    with open(pdf_path, "wb") as f:
        writer.write(f)
    return pdf_path, output_path


def test_version() -> None:
    """Test version format."""
    try:
        import tomllib  # Python 3.11+
    except ModuleNotFoundError:
        try:
            import tomli as tomllib
        except ModuleNotFoundError:
            expected = "0.0.0"
        else:
            pyproject = Path(__file__).resolve().parents[1] / "pyproject.toml"
            expected = tomllib.loads(pyproject.read_text())["project"]["version"]
    else:
        pyproject = Path(__file__).resolve().parents[1] / "pyproject.toml"
        expected = tomllib.loads(pyproject.read_text())["project"]["version"]
    assert __version__ == expected


def test_extract_pdf_text(pdf_file) -> None:
    """Test extracting text from a PDF."""
    pdf_path, _ = pdf_file
    text = extract_pdf_text(str(pdf_path))
    assert text == ""


def test_extract_pdf_text_invalid_file() -> None:
    """Test extracting text from an invalid PDF."""
    with pytest.raises(FileNotFoundError):
        extract_pdf_text("nonexistent.pdf")


@pytest.fixture
def text_pdf(tmp_path: Path) -> Path:
    """Put the text on page two so extraction must continue past a blank page."""
    writer = PdfWriter()
    writer.add_blank_page(width=144, height=72)
    page = writer.add_blank_page(width=144, height=72)
    font = DictionaryObject(
        {
            NameObject("/Type"): NameObject("/Font"),
            NameObject("/Subtype"): NameObject("/Type1"),
            NameObject("/BaseFont"): NameObject("/Helvetica"),
        }
    )
    page["/Resources"][NameObject("/Font")] = DictionaryObject({NameObject("/F1"): font})
    content = ContentStream(None, writer)
    content.set_data(b"BT /F1 12 Tf 10 45 Td (First line) Tj 0 -16 Td (Second line) Tj ET")
    page.replace_contents(content)
    path = tmp_path / "two pages.pdf"
    writer.write(path)
    return path


@pytest.fixture
def engines():
    """Keep both network requests and native speech drivers out of the tests."""
    with patch("pdf_to_speech.gTTS") as google, patch("pdf_to_speech.pyttsx3.init") as local:
        yield google, local


@pytest.fixture
def run_cli(monkeypatch, tmp_path):
    """Run the real argument parser and keep all log files in the test directory."""
    monkeypatch.chdir(tmp_path)

    def run(source, output, *options):
        monkeypatch.setattr(sys, "argv", ["pdf_to_speech.py", str(source), str(output), *options])
        # pytest's handlers would otherwise make logging.basicConfig a no-op.
        with patch("logging.root", logging.RootLogger(logging.WARNING)) as root:
            try:
                return main()
            finally:
                for handler in root.handlers:
                    handler.close()

    return run


def test_default_engine_receives_clean_text(text_pdf, engines, run_cli, tmp_path) -> None:
    google, local = engines
    assert run_cli(text_pdf, "out.MP3", "--verbose", "--logfile", "custom.log") == 0
    log = (tmp_path / "custom.log").read_text()
    assert "DEBUG - Extracted text length: 22 characters" in log
    assert "MP3 file written: out.MP3" in log
    google.assert_called_once_with("First line Second line", lang="en")
    google.return_value.save.assert_called_once_with("out.MP3")
    local.assert_not_called()


def test_offline_engine_finishes_before_stopping(text_pdf, engines, run_cli) -> None:
    google, local = engines
    assert run_cli(text_pdf, "out.mp3", "--engine", "pyttsx3") == 0
    google.assert_not_called()
    local.assert_called_once_with()
    assert local.return_value.method_calls == [
        call.save_to_file("First line Second line", "out.mp3"),
        call.runAndWait(),
        call.stop(),
    ]


def test_corrupt_pdf_reports_extraction_error(tmp_path, caplog) -> None:
    source = tmp_path / "broken.pdf"
    source.write_bytes(b"%PDF-1.4\n")
    with pytest.raises(PdfReadError):
        extract_pdf_text(str(source))
    assert "Error extracting text from PDF" in caplog.text


def test_unreadable_pdf_reports_the_input_path(caplog) -> None:
    with patch("pdf_to_speech.open", side_effect=PermissionError("denied")):
        with pytest.raises(PermissionError):
            extract_pdf_text("private.pdf")
    assert "Cannot read input file private.pdf" in caplog.text


def test_invalid_output_skips_speech(text_pdf, engines, run_cli, capsys) -> None:
    google, local = engines
    assert run_cli(text_pdf, "out.wav") == 1
    assert "Output file must have .mp3 extension" in capsys.readouterr().err
    google.assert_not_called()
    local.assert_not_called()


@pytest.mark.parametrize(
    ("missing", "message"), [(False, "No text extracted from PDF"), (True, "Input file not found")]
)
def test_unusable_input_skips_speech(pdf_file, engines, run_cli, capsys, missing, message) -> None:
    source, output = pdf_file
    if missing:
        source = source.with_name("missing.pdf")
    google, local = engines
    assert run_cli(source, output) == 1
    assert message in capsys.readouterr().err
    google.assert_not_called()
    local.assert_not_called()
    assert not output.exists()


@pytest.mark.parametrize("engine", ["gtts", "pyttsx3"])
@pytest.mark.parametrize("error_type", [PermissionError, RuntimeError])
def test_conversion_errors_reach_the_cli(
    text_pdf, engines, run_cli, capsys, engine, error_type
) -> None:
    google, local = engines
    error = error_type("test failure")
    if engine == "gtts":
        google.return_value.save.side_effect = error
    else:
        local.return_value.runAndWait.side_effect = error
    assert run_cli(text_pdf, "out.mp3", "--engine", engine) == 1
    stderr = capsys.readouterr().err
    if error_type is PermissionError:
        assert "Cannot write to output file out.mp3: test failure" in stderr
    else:
        name = "gTTS" if engine == "gtts" else "pyttsx3"
        assert f"{name} conversion failed: test failure" in stderr
