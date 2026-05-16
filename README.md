# PDF Page Count Tool

Small Python tool to extract the total page count from a PDF URL or a local PDF file.

## How It Works

- Downloads the full PDF first for remote URLs.
- Uses `pypdf` (`PdfReader`) as the primary page count method.
- Falls back to text heuristics only if `pypdf` cannot parse the PDF.
- Reports both the count and the method used in the output.

## Install

```bash
pip install -r requirements.txt
```

> On Windows, use `py -3.12` if your default `python` is not Python 3.12.

## Usage

Single URL:

```bash
python pdf_page_count.py "https://example.com/report.pdf"
```

Local file:

```bash
python pdf_page_count.py "C:\path\to\file.pdf"
```

Batch run from a text file with one target per line:

```bash
python pdf_page_count.py --input-file urls.txt
```

Batch run from a CSV file with a `url` column and write results to a CSV file:

```bash
python pdf_page_count.py --input-csv test_urls.csv --output-csv test_results.csv
```

### Optional CLI flags

```bash
python pdf_page_count.py --input-csv test_urls.csv --output-csv test_results.csv \
  --user-agent "Mozilla/5.0 (...)" \
  --timeout 120 \
  --retries 2 \
  --stream-threshold 5000000
```

- `--user-agent`: custom User-Agent header for remote requests
- `--timeout`: request timeout in seconds
- `--retries`: number of retries for transient network errors
- `--stream-threshold`: stream large downloads to disk above this size in bytes

## Output

- Single target: prints only the page count
- Multiple targets: prints one line per target in the format `count<TAB>target`
- `--output-csv`: writes a CSV with columns `url`, `count`, `status`, `method`, and `error_detail`

The CSV now captures whether the count came from `pypdf` or the fallback heuristic, and includes a detailed failure reason when a target cannot be resolved.

## Included Files

- `pdf_page_count.py`: main tool
- `test_urls.csv`: sample CSV batch input

## Known Limitations

- Some servers block scripted access and return `403 Forbidden`
- Some hosts may time out or close the connection before the PDF can be downloaded
- `pypdf` improves page-count accuracy, but it cannot bypass network or access restrictions

## Recommended command

```bash
cd "c:\Users\GoreMethi\Data Science Projects\pdf-page-count-extractor"
py -3.12 pdf_page_count.py --input-csv test_urls.csv --output-csv test_results.csv \
  --user-agent "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/125.0.0.0 Safari/537.36" \
  --timeout 120 \
  --retries 2 \
  --stream-threshold 5000000
```
