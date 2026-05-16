#!/usr/bin/env python3

import argparse
import csv
import io
import pathlib
import re
import sys
import urllib.error
import urllib.parse
import urllib.request
import tempfile
import time

from pypdf import PdfReader


DEFAULT_TAIL_BYTES = 262144
MAX_REDIRECTS = 5
DEFAULT_URL_COLUMN = "url"
DEFAULT_USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) "
    "Chrome/125.0.0.0 Safari/537.36"
)
DEFAULT_ACCEPT_HEADER = (
    "text/html,application/pdf,application/octet-stream;q=0.9,*/*;q=0.8"
)
USER_AGENT = DEFAULT_USER_AGENT
DEFAULT_TIMEOUT = 60
DEFAULT_RETRIES = 2
DEFAULT_STREAM_THRESHOLD = 5_000_000


def is_url(value: str) -> bool:
    return value.lower().startswith(("http://", "https://"))


def build_opener() -> urllib.request.OpenerDirector:
    return urllib.request.build_opener()


def build_headers(headers: dict | None = None) -> dict:
    merged = {
        "User-Agent": USER_AGENT,
        "Accept": DEFAULT_ACCEPT_HEADER,
    }
    if headers:
        merged.update(headers)
    return merged


def fetch(url: str, method: str = "GET", headers: dict | None = None, timeout: int | None = None) -> tuple[bytes, dict, str]:
    opener = build_opener()
    current_url = url
    request_headers = build_headers(headers)
    use_timeout = timeout or DEFAULT_TIMEOUT

    for _ in range(MAX_REDIRECTS + 1):
        request = urllib.request.Request(current_url, method=method, headers=request_headers)
        try:
            with opener.open(request, timeout=use_timeout) as response:
                final_url = response.geturl()
                response_headers = dict(response.info().items())
                body = response.read()
                return body, response_headers, final_url
        except urllib.error.HTTPError as exc:
            if 300 <= exc.code < 400 and exc.headers.get("Location"):
                current_url = urllib.parse.urljoin(current_url, exc.headers["Location"])
                continue
            raise

    raise RuntimeError("Too many redirects")


def download_pdf(url: str, timeout: int = DEFAULT_TIMEOUT, retries: int = DEFAULT_RETRIES, headers: dict | None = None, stream_threshold: int = DEFAULT_STREAM_THRESHOLD) -> bytes:
    """Download a PDF and return its bytes. Retries on transient errors with backoff."""
    backoff = 1.0
    last_exc = None
    for attempt in range(retries + 1):
        try:
            data, resp_headers, final_url = fetch(url, method="GET", headers=headers, timeout=timeout)
            # If server indicated a content-length and it's larger than threshold, stream via temp file
            content_length = resp_headers.get("Content-Length")
            if content_length and content_length.isdigit() and int(content_length) > stream_threshold:
                # re-download streaming to temp file to avoid large memory spikes
                opener = build_opener()
                req = urllib.request.Request(final_url, method="GET", headers=build_headers(headers))
                with opener.open(req, timeout=timeout) as resp:
                    with tempfile.NamedTemporaryFile(delete=False) as tmp:
                        while True:
                            chunk = resp.read(8192)
                            if not chunk:
                                break
                            tmp.write(chunk)
                        tmp_path = tmp.name
                with open(tmp_path, "rb") as f:
                    return f.read()
            return data
        except Exception as exc:
            last_exc = exc
            if attempt < retries:
                time.sleep(backoff)
                backoff *= 2
                continue
            raise


def extract_page_count_from_text(text: str) -> int | None:
    patterns = [
        re.compile(r"/Type\s*/Pages\b[\s\S]{0,400}?/Count\s+(\d+)"),
        re.compile(r"/Count\s+(\d+)[\s\S]{0,400}?/Type\s*/Pages\b"),
    ]

    max_count = 0
    for pattern in patterns:
        for match in pattern.finditer(text):
            value = int(match.group(1))
            if value > max_count:
                max_count = value

    if max_count > 0:
        return max_count

    page_objects = re.findall(r"/Type\s*/Page\b", text)
    if page_objects:
        return len(page_objects)

    return None


def extract_page_count_from_bytes(raw: bytes) -> int | None:
    return extract_page_count_from_text(raw.decode("latin-1", errors="ignore"))


def extract_page_count_with_pypdf(raw: bytes) -> int:
    reader = PdfReader(io.BytesIO(raw))
    return len(reader.pages)


def get_remote_page_count(url: str) -> tuple[int, str]:
    """Download full PDF, try pypdf first, fallback to heuristics. Returns (count, method)."""
    # attempt download
    raw = download_pdf(url, timeout=DEFAULT_TIMEOUT, retries=DEFAULT_RETRIES, headers=None, stream_threshold=DEFAULT_STREAM_THRESHOLD)

    # try pypdf first
    try:
        count = extract_page_count_with_pypdf(raw)
        return count, "pypdf"
    except Exception:
        # fallback to heuristics
        heuristic = extract_page_count_from_bytes(raw)
        if heuristic is not None:
            return heuristic, "heuristic"
        # if still unknown, raise parse error
        raise RuntimeError("Unable to determine page count (parse error)")


def get_local_page_count(path: str) -> tuple[int, str]:
    raw = pathlib.Path(path).read_bytes()
    # try pypdf first
    try:
        count = extract_page_count_with_pypdf(raw)
        return count, "pypdf"
    except Exception:
        heuristic = extract_page_count_from_bytes(raw)
        if heuristic is not None:
            return heuristic, "heuristic"
        raise


def count_target(target: str) -> tuple[int, str]:
    if is_url(target):
        return get_remote_page_count(target)
    return get_local_page_count(target)


def load_targets_from_text_file(path: str) -> list[str]:
    targets = []
    for line in pathlib.Path(path).read_text(encoding="utf-8").splitlines():
        candidate = line.strip()
        if candidate:
            targets.append(candidate)
    return targets


def load_targets_from_csv(path: str, url_column: str) -> list[str]:
    targets = []
    with open(path, "r", encoding="utf-8-sig", newline="") as handle:
        reader = csv.DictReader(handle)
        if not reader.fieldnames:
            raise RuntimeError("CSV input is missing a header row")
        if url_column not in reader.fieldnames:
            raise RuntimeError(f"CSV input must include a '{url_column}' column")
        for row in reader:
            candidate = (row.get(url_column) or "").strip()
            if candidate:
                targets.append(candidate)
    return targets


def write_results_csv(path: str, rows: list[dict[str, str]]) -> None:
    with open(path, "w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=["url", "count", "status", "method", "error_detail"])
        writer.writeheader()
        writer.writerows(rows)


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Extract total page count from a PDF URL or local PDF file."
    )
    parser.add_argument("targets", nargs="*", help="PDF URLs or local file paths")
    parser.add_argument(
        "--input-file",
        help="Text file with one PDF URL or path per line",
    )
    parser.add_argument(
        "--input-csv",
        help="CSV file containing a URL column",
    )
    parser.add_argument(
        "--url-column",
        default=DEFAULT_URL_COLUMN,
        help="Column name to read from CSV input (default: url)",
    )
    parser.add_argument(
        "--output-csv",
        help="Write results to a CSV file with columns url,count,status",
    )
    parser.add_argument(
        "--user-agent",
        help="Custom User-Agent header to send with remote requests",
    )
    parser.add_argument(
        "--timeout",
        type=int,
        default=DEFAULT_TIMEOUT,
        help=f"Request timeout in seconds (default: {DEFAULT_TIMEOUT})",
    )
    parser.add_argument(
        "--retries",
        type=int,
        default=DEFAULT_RETRIES,
        help=f"Number of retries for transient errors (default: {DEFAULT_RETRIES})",
    )
    parser.add_argument(
        "--stream-threshold",
        type=int,
        default=DEFAULT_STREAM_THRESHOLD,
        help=f"Stream-to-disk threshold in bytes (default: {DEFAULT_STREAM_THRESHOLD})",
    )
    return parser.parse_args()


def load_targets(args: argparse.Namespace) -> list[str]:
    targets = list(args.targets)
    if args.input_file:
        targets.extend(load_targets_from_text_file(args.input_file))
    if args.input_csv:
        targets.extend(load_targets_from_csv(args.input_csv, args.url_column))
    return targets


def main() -> int:
    args = parse_args()
    global USER_AGENT
    if args.user_agent:
        USER_AGENT = args.user_agent
    global DEFAULT_TIMEOUT, DEFAULT_RETRIES, DEFAULT_STREAM_THRESHOLD
    DEFAULT_TIMEOUT = args.timeout
    DEFAULT_RETRIES = args.retries
    DEFAULT_STREAM_THRESHOLD = args.stream_threshold
    targets = load_targets(args)
    if not targets:
        print("Usage: python pdf_page_count.py <pdf-url-or-local-path> [more targets...]", file=sys.stderr)
        return 1

    has_multiple = len(targets) > 1
    had_error = False
    result_rows = []

    for target in targets:
        try:
            count, method = count_target(target)
            result_rows.append(
                {"url": target, "count": str(count), "status": "passed", "method": method, "error_detail": ""}
            )
            if has_multiple:
                print(f"{count}\t{target}")
            else:
                print(count)
        except Exception as exc:
            had_error = True
            err = str(exc)
            result_rows.append(
                {"url": target, "count": "", "status": f"failed", "method": "", "error_detail": err}
            )
            if has_multiple:
                print(f"ERROR\t{target}\t{exc}", file=sys.stderr)
            else:
                print(str(exc), file=sys.stderr)
                if args.output_csv:
                    write_results_csv(args.output_csv, result_rows)
                return 2

    if args.output_csv:
        write_results_csv(args.output_csv, result_rows)

    return 2 if had_error else 0


if __name__ == "__main__":
    raise SystemExit(main())
